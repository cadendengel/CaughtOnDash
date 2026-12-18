"""A re-upload drops the worker claim, and only a 'processing' job takes worker results.

The old worker used to be able to complete a replaced video with results from
the old bytes, publishing an analysis nobody approved.
"""

import json
from unittest import mock
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.videos.models import Video
from apps.videos.worker_services import (
    claim_job,
    complete_job,
    fail_job,
    open_analysis_run,
    update_job_progress,
)

WORKER_TOKEN = 'test-worker-token'
OWNER = 'user_owner'
URL = 'https://cdn.example.com/c.mp4'


def _ready_approved_video():
    video = Video.objects.create(
        owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility='public',
        approval_status='approved', analysis_status='pending',
        analysis_requested_at=timezone.now(), ai_summary='first summary')
    open_analysis_run(video, OWNER)
    return video


@mock.patch.dict('os.environ', {'WORKER_API_TOKEN': WORKER_TOKEN})
class ReuploadClaimTests(TestCase):
    def setUp(self):
        self.video = _ready_approved_video()
        self.auth = {'HTTP_AUTHORIZATION': f'Bearer {WORKER_TOKEN}'}

    def _reupload(self):
        with patch('apps.videos.views.upload_bytes_to_supabase', return_value=URL):
            return self.client.post('/api/videos/upload/', {
                'video_id': str(self.video.id),
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID=OWNER)

    def _claim_and_reupload(self):
        self.assertTrue(claim_job(self.video.id, 'w1', 'Worker One')['success'])
        response = self._reupload()
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        return response

    def _post(self, path, body):
        return self.client.post(
            f'/api/videos/worker/jobs/{self.video.id}/{path}/',
            data=json.dumps(body), content_type='application/json', **self.auth)

    def _assert_untouched(self, summary='first summary'):
        self.video.refresh_from_db()
        self.assertEqual(self.video.analysis_status, 'not_started')
        self.assertEqual(self.video.approval_status, 'pending_review')
        self.assertEqual(self.video.ai_summary, summary)

    # -- re-upload clears the claim ------------------------------------------

    def test_reupload_clears_the_worker_claim(self):
        response = self._claim_and_reupload()

        self.assertIsNone(self.video.worker_id)
        self.assertEqual(self.video.worker_name, '')
        self.assertIsNone(self.video.worker_claimed_at)
        self.assertIsNone(self.video.worker_last_seen_at)
        self.assertEqual(self.video.analysis_progress, 0)
        self.assertEqual(self.video.analysis_error, '')
        self.assertEqual(self.video.analysis_status, 'not_started')
        self.assertEqual(self.video.approval_status, 'pending_review')
        self.assertIsNone(response.json()['video']['worker_id'])

    def test_old_worker_cannot_complete_a_replaced_video(self):
        self._claim_and_reupload()

        result = complete_job(self.video.id, 'w1', 'old summary', [], [], {})

        self.assertFalse(result['success'])
        self._assert_untouched()

    def test_old_worker_cannot_fail_a_replaced_video(self):
        self._claim_and_reupload()

        result = fail_job(self.video.id, 'w1', 'boom')

        self.assertFalse(result['success'])
        self._assert_untouched()

    def test_old_worker_cannot_report_progress_on_a_replaced_video(self):
        self._claim_and_reupload()

        result = update_job_progress(self.video.id, 'w1', 'analyzing', 50)

        self.assertFalse(result['success'])
        self._assert_untouched()
        self.assertEqual(self.video.analysis_progress, 0)

    # -- state guard over HTTP -----------------------------------------------

    def test_routes_refuse_a_job_that_is_not_processing(self):
        bodies = {
            'progress': {'worker_id': 'w1', 'stage': 'analyzing', 'progress': 40},
            'complete': {'worker_id': 'w1', 'summary': 'x', 'tags': [], 'events': [], 'metadata': {}},
            'fail': {'worker_id': 'w1', 'error': 'boom'},
        }
        for state in ('not_started', 'pending', 'complete', 'failed'):
            Video.objects.filter(id=self.video.id).update(
                worker_id='w1', analysis_status=state, analysis_progress=7,
                ai_summary='kept', analysis_error='')
            for path, body in bodies.items():
                with self.subTest(state=state, route=path):
                    response = self._post(path, body)

                    self.assertEqual(response.status_code, 400)
                    error = response.json()['error']
                    self.assertTrue(error.startswith('Cannot '), error)
                    self.assertTrue(error.endswith(f'in state: {state}'), error)
                    self.video.refresh_from_db()
                    self.assertEqual(self.video.analysis_status, state)
                    self.assertEqual(self.video.analysis_progress, 7)
                    self.assertEqual(self.video.ai_summary, 'kept')
                    self.assertEqual(self.video.analysis_error, '')

    def test_error_texts_name_the_action(self):
        Video.objects.filter(id=self.video.id).update(worker_id='w1', analysis_status='not_started')

        self.assertEqual(
            update_job_progress(self.video.id, 'w1', 's', 1)['error'],
            'Cannot update job in state: not_started')
        self.assertEqual(
            complete_job(self.video.id, 'w1', 's', [], [], {})['error'],
            'Cannot complete job in state: not_started')
        self.assertEqual(
            fail_job(self.video.id, 'w1', 'e')['error'],
            'Cannot fail job in state: not_started')

    def test_a_foreign_worker_still_gets_the_ownership_error(self):
        Video.objects.filter(id=self.video.id).update(worker_id='w1', analysis_status='not_started')

        self.assertEqual(
            complete_job(self.video.id, 'w2', 's', [], [], {})['error'],
            'Worker does not own this job')
        self.assertEqual(
            fail_job(self.video.id, 'w2', 'e')['error'], 'Worker does not own this job')
        self.assertEqual(
            update_job_progress(self.video.id, 'w2', 's', 1)['error'],
            'Worker does not own this job')

    # -- normal lifecycle ----------------------------------------------------

    def test_claim_progress_complete_still_works(self):
        self.assertTrue(claim_job(self.video.id, 'w1', 'Worker One')['success'])

        progress = self._post('progress', {'worker_id': 'w1', 'stage': 'analyzing', 'progress': 40})
        self.assertEqual(progress.status_code, 200)
        done = self._post(
            'complete',
            {'worker_id': 'w1', 'summary': 'new summary', 'tags': [], 'events': [], 'metadata': {}})
        self.assertEqual(done.status_code, 200)

        self.video.refresh_from_db()
        self.assertEqual(self.video.analysis_status, 'complete')
        self.assertEqual(self.video.ai_summary, 'new summary')

    def test_claim_fail_still_works(self):
        self.assertTrue(claim_job(self.video.id, 'w1', 'Worker One')['success'])

        response = self._post('fail', {'worker_id': 'w1', 'error': 'boom'})

        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.analysis_status, 'failed')
