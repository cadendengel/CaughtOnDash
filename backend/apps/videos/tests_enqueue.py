"""Tests for queueing videos for analysis.

A completed upload was already implicitly claimable, because analysis_status
defaults to 'pending'. What was missing was analysis_requested_at ever being
populated, which left the worker's ordering column permanently NULL. These
tests pin the enqueue behaviour and the ordering, including the NULL handling
that differs between SQLite and Postgres.
"""

import json
from datetime import timedelta
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import AdminUser
from apps.videos.models import AnalysisRun, Video
from apps.videos.worker_services import (
    admin_retry_job,
    decide_approval,
    get_next_pending_job,
    open_analysis_run,
)


def _ready_video(title, *, requested_at=None, created_offset_minutes=0, **kwargs):
    video = Video.objects.create(
        owner_clerk_user_id='user_owner',
        title=title,
        status='ready',
        approval_status='approved',
        analysis_status='pending',
        analysis_requested_at=requested_at,
        **kwargs,
    )
    if created_offset_minutes:
        Video.objects.filter(id=video.id).update(
            created_at=timezone.now() + timedelta(minutes=created_offset_minutes))
        video.refresh_from_db()
    return video


class UploadEnqueuesAnalysisTests(TestCase):
    def _create_video_record(self):
        response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps({'title': 'Clip',
                             'original_filename': 'dash.mp4'}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='user_owner',
        )
        return response.json()['video']['id']

    def _upload_file(self, video_id):
        with patch('apps.videos.views.upload_bytes_to_supabase',
                   return_value='https://cdn.example.com/clip.mp4'):
            return self.client.post('/api/videos/upload/', {
                'video_id': video_id,
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID='user_owner')

    def test_video_is_not_claimable_before_the_file_arrives(self):
        self._create_video_record()
        self.assertIsNone(get_next_pending_job())

    def test_completed_upload_goes_up_for_review_not_into_the_queue(self):
        video_id = self._create_video_record()
        before = timezone.now()
        self.assertEqual(self._upload_file(video_id).status_code, 200)

        video = Video.objects.get(id=video_id)
        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.approval_status, 'pending_review')
        self.assertIsNotNone(video.analysis_requested_at)
        self.assertGreaterEqual(video.analysis_requested_at, before)

        # Nothing is analyzed until someone approves it.
        self.assertIsNone(get_next_pending_job())

    def test_a_poster_frame_sent_with_the_upload_is_stored(self):
        # The browser captures this, because approval happens before analysis:
        # the analyzer cannot supply the thumbnail the decision needs.
        video_id = self._create_video_record()

        with patch('apps.videos.views.upload_bytes_to_supabase') as upload:
            upload.side_effect = [
                'https://cdn.example.com/clip.mp4',
                'https://cdn.example.com/poster.jpg',
            ]
            response = self.client.post('/api/videos/upload/', {
                'video_id': video_id,
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
                'thumbnail': SimpleUploadedFile('poster.jpg', b'jpegbytes', content_type='image/jpeg'),
            }, HTTP_X_CLERK_USER_ID='user_owner')

        self.assertEqual(response.status_code, 200)
        video = Video.objects.get(id=video_id)
        self.assertEqual(video.thumbnail_url, 'https://cdn.example.com/poster.jpg')

    def test_an_upload_without_a_poster_still_succeeds(self):
        video_id = self._create_video_record()
        self._upload_file(video_id)

        video = Video.objects.get(id=video_id)
        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.thumbnail_url, '')

    def test_a_failed_poster_upload_does_not_fail_the_video(self):
        # The video is the point; the thumbnail is a convenience.
        video_id = self._create_video_record()

        with patch('apps.videos.views.upload_bytes_to_supabase') as upload, \
                self.assertLogs('apps.videos.views', level='WARNING') as logs:
            upload.side_effect = [
                'https://cdn.example.com/clip.mp4',
                RuntimeError('storage rejected the image'),
            ]
            response = self.client.post('/api/videos/upload/', {
                'video_id': video_id,
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
                'thumbnail': SimpleUploadedFile('poster.jpg', b'jpegbytes', content_type='image/jpeg'),
            }, HTTP_X_CLERK_USER_ID='user_owner')

        [record] = logs.records
        self.assertEqual(record.levelname, 'WARNING')
        self.assertEqual(record.name, 'apps.videos.views')
        # The formatted output, which includes the traceback.
        self.assertIn(video_id, logs.output[0])
        self.assertIn('storage rejected the image', logs.output[0])
        self.assertNotContains(response, 'storage rejected the image')
        self.assertEqual(response.status_code, 200)
        video = Video.objects.get(id=video_id)
        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.thumbnail_url, '')

    def test_upload_opens_a_first_analysis_run(self):
        video_id = self._create_video_record()
        self._upload_file(video_id)

        runs = AnalysisRun.objects.filter(video_id=video_id)
        self.assertEqual(runs.count(), 1)
        self.assertEqual(runs.first().attempt_number, 1)
        self.assertEqual(runs.first().status, 'awaiting_approval')

    def test_approving_puts_the_upload_in_the_queue(self):
        video_id = self._create_video_record()
        self._upload_file(video_id)

        result = decide_approval(video_id, approve=True, decided_by='user_owner')
        self.assertTrue(result['success'])

        job = get_next_pending_job()
        self.assertIsNotNone(job)
        self.assertEqual(str(job.id), video_id)

    def test_rejecting_keeps_it_out_of_the_queue(self):
        video_id = self._create_video_record()
        self._upload_file(video_id)

        decide_approval(video_id, approve=False, decided_by='user_owner')

        self.assertIsNone(get_next_pending_job())
        video = Video.objects.get(id=video_id)
        self.assertEqual(video.approval_status, 'rejected')
        # Rejection blocks analysis only. The video stays visible.
        self.assertIsNone(video.deleted_at)
        self.assertEqual(video.visibility, 'public')

    def test_failed_storage_upload_does_not_queue_anything(self):
        video_id = self._create_video_record()
        with patch('apps.videos.views.upload_bytes_to_supabase',
                   side_effect=RuntimeError('storage down')):
            response = self.client.post('/api/videos/upload/', {
                'video_id': video_id,
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID='user_owner')

        self.assertEqual(response.status_code, 500)
        video = Video.objects.get(id=video_id)
        self.assertEqual(video.status, 'failed')
        self.assertIsNone(video.analysis_requested_at)
        self.assertIsNone(get_next_pending_job())


class QueueOrderingTests(TestCase):
    def test_queue_is_fifo_by_request_time(self):
        now = timezone.now()
        second = _ready_video('second', requested_at=now)
        _ready_video('first', requested_at=now - timedelta(minutes=5))
        self.assertEqual(get_next_pending_job().title, 'first')
        self.assertNotEqual(get_next_pending_job().id, second.id)

    def test_rows_without_a_request_time_sort_last(self):
        # Legacy rows predating the explicit enqueue have NULL here. SQLite would
        # sort them first and Postgres last; nulls_last pins both to last so the
        # local queue matches production.
        _ready_video('legacy', requested_at=None, created_offset_minutes=-60)
        _ready_video('explicit', requested_at=timezone.now())
        self.assertEqual(get_next_pending_job().title, 'explicit')

    def test_only_legacy_rows_still_fall_back_to_creation_order(self):
        _ready_video('older', requested_at=None, created_offset_minutes=-60)
        _ready_video('newer', requested_at=None)
        self.assertEqual(get_next_pending_job().title, 'older')


class RetryRequeuesTests(TestCase):
    def test_retry_restamps_the_request_time(self):
        original = timezone.now() - timedelta(hours=2)
        video = _ready_video('failed clip', requested_at=original)
        Video.objects.filter(id=video.id).update(analysis_status='failed')

        result = admin_retry_job(video.id)
        self.assertTrue(result['success'])

        video.refresh_from_db()
        self.assertEqual(video.analysis_status, 'pending')
        self.assertEqual(video.analysis_stage, 'queued')
        self.assertGreater(video.analysis_requested_at, original)

    def test_retried_video_does_not_jump_ahead_of_a_newer_upload(self):
        old = _ready_video('repeatedly failing', requested_at=timezone.now() - timedelta(hours=2))
        Video.objects.filter(id=old.id).update(analysis_status='failed')
        _ready_video('fresh upload', requested_at=timezone.now() - timedelta(minutes=1))

        admin_retry_job(old.id)
        self.assertEqual(get_next_pending_job().title, 'fresh upload')


class OwnerRequestAnalysisTests(TestCase):
    def setUp(self):
        self.video = _ready_video('Analysed clip', requested_at=timezone.now())
        Video.objects.filter(id=self.video.id).update(
            analysis_status='complete', analysis_stage='complete', analysis_progress=100,
            ai_summary='old summary', ai_tags=['old'])
        self.video.refresh_from_db()

    def _post(self, clerk_user_id=None):
        headers = {'HTTP_X_CLERK_USER_ID': clerk_user_id} if clerk_user_id else {}
        return self.client.post(f'/api/videos/{self.video.id}/analyze/', **headers)

    def test_reanalysis_returns_the_video_for_review(self):
        response = self._post('user_owner')
        self.assertEqual(response.status_code, 200)

        self.video.refresh_from_db()
        self.assertEqual(self.video.approval_status, 'pending_review')
        self.assertEqual(self.video.analysis_progress, 0)
        # Requesting is not queueing: it needs approving again first.
        self.assertIsNone(get_next_pending_job())

    def test_reanalysis_opens_a_new_attempt(self):
        # The fixture builds the video directly, so give it the first run an
        # upload would have created -- otherwise this proves nothing about
        # incrementing.
        open_analysis_run(self.video, 'user_owner')

        self._post('user_owner')

        runs = AnalysisRun.objects.filter(video=self.video).order_by('attempt_number')
        self.assertEqual([r.attempt_number for r in runs], [1, 2])
        self.assertEqual(runs.last().status, 'awaiting_approval')
        self.assertEqual(runs.last().requested_by, 'user_owner')

    def test_previous_results_survive_until_the_rerun_overwrites_them(self):
        self._post('user_owner')
        self.video.refresh_from_db()
        self.assertEqual(self.video.ai_summary, 'old summary')
        self.assertEqual(self.video.ai_tags, ['old'])

    def test_stale_worker_assignment_is_cleared(self):
        Video.objects.filter(id=self.video.id).update(
            worker_id='old-worker', worker_name='Old Worker')
        self._post('user_owner')
        self.video.refresh_from_db()
        self.assertIsNone(self.video.worker_id)
        self.assertEqual(self.video.worker_name, '')

    def test_stranger_is_refused(self):
        response = self._post('user_stranger')
        self.assertEqual(response.status_code, 403)
        self.video.refresh_from_db()
        self.assertEqual(self.video.analysis_status, 'complete')

    def test_anonymous_is_refused(self):
        self.assertEqual(self._post().status_code, 403)

    def test_admin_is_allowed(self):
        AdminUser.objects.create(clerk_user_id='user_admin')
        self.assertEqual(self._post('user_admin').status_code, 200)

    def test_cannot_requeue_while_a_worker_is_actively_processing(self):
        Video.objects.filter(id=self.video.id).update(
            analysis_status='processing', worker_last_seen_at=timezone.now())
        response = self._post('user_owner')
        self.assertEqual(response.status_code, 409)
        self.video.refresh_from_db()
        self.assertEqual(self.video.analysis_status, 'processing')

    def test_can_requeue_a_processing_job_whose_worker_went_quiet(self):
        # The production case: a worker claimed the job, then every write-back
        # was rejected, leaving the video wedged in 'processing' indefinitely.
        Video.objects.filter(id=self.video.id).update(
            analysis_status='processing',
            worker_id='dead-worker',
            worker_last_seen_at=timezone.now() - timedelta(minutes=30))

        response = self._post('user_owner')
        self.assertEqual(response.status_code, 200)

        self.video.refresh_from_db()
        self.assertEqual(self.video.approval_status, 'pending_review')
        self.assertIsNone(self.video.worker_id)

    def test_can_requeue_a_processing_job_with_no_worker_timestamps(self):
        Video.objects.filter(id=self.video.id).update(
            analysis_status='processing', worker_last_seen_at=None,
            worker_claimed_at=None, analysis_started_at=None)
        self.assertEqual(self._post('user_owner').status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.approval_status, 'pending_review')

    def test_cannot_request_something_already_awaiting_review(self):
        Video.objects.filter(id=self.video.id).update(approval_status='pending_review')
        response = self._post('user_owner')
        self.assertEqual(response.status_code, 409)
        self.assertIn('already waiting for review', response.json()['detail'])

    def test_failed_analysis_can_be_requeued(self):
        Video.objects.filter(id=self.video.id).update(analysis_status='failed',
                                                      analysis_error='boom')
        self.assertEqual(self._post('user_owner').status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.analysis_error, '')

    def test_video_without_a_file_cannot_be_analyzed(self):
        Video.objects.filter(id=self.video.id).update(status='pending')
        self.assertEqual(self._post('user_owner').status_code, 409)

    def test_deleted_video_returns_404(self):
        Video.objects.filter(id=self.video.id).update(deleted_at=timezone.now())
        self.assertEqual(self._post('user_owner').status_code, 404)

    def test_get_is_not_allowed(self):
        response = self.client.get(f'/api/videos/{self.video.id}/analyze/',
                                   HTTP_X_CLERK_USER_ID='user_owner')
        self.assertEqual(response.status_code, 405)
