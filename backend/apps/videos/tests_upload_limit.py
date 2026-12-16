"""The upload size limit (MAX_UPLOAD_BYTES) and the storage-failure message.

A small limit is set with override_settings so no large file is built.
"""

from unittest.mock import patch

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from apps.incidents.models import EvidenceRecord
from apps.videos.models import AnalysisRun, Video

OWNER = 'user_owner'
STRANGER = 'user_stranger'
URL = 'https://cdn.example.com/c.mp4'
UPLOAD = '/api/videos/upload/'
TOO_LARGE = 'This video is too large.'
STORAGE_FAILED = 'Could not store the video. Please try again later.'


class UploadLimitTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='pending', visibility='public')

    def _upload(self, content, caller=OWNER, storage=None, **extra):
        storage = storage or {'return_value': URL}
        with patch('apps.videos.views.upload_bytes_to_supabase', **storage) as store, \
                patch('apps.videos.views.record_upload') as record:
            response = self.client.post(UPLOAD, {
                'video_id': str(self.video.id),
                'file': SimpleUploadedFile('dash.mp4', content, content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID=caller, **extra)
        return response, store, record

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_a_file_over_the_limit_is_refused_and_never_stored(self):
        response, store, record = self._upload(b'x' * 11)

        self.assertEqual(response.status_code, 413)
        self.assertTrue(response.json()['detail'].startswith(TOO_LARGE))
        self.assertEqual(response.json()['max_bytes'], 10)
        store.assert_not_called()
        record.assert_not_called()
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, 'pending')
        self.assertFalse(EvidenceRecord.objects.filter(video=self.video).exists())

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_a_file_at_the_limit_uploads(self):
        response, store, _ = self._upload(b'x' * 10)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['kind'], 'video-uploaded')
        self.assertEqual(response.json()['video']['status'], 'ready')
        store.assert_called_once()

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_a_large_declared_length_is_refused_before_the_body_is_parsed(self):
        # No form fields at all: parsing the body would answer 400
        # 'video_id is required'. A 413 shows it was never parsed.
        with patch('apps.videos.views.upload_bytes_to_supabase') as store:
            response = self.client.post(
                UPLOAD, {}, HTTP_X_CLERK_USER_ID=OWNER,
                CONTENT_LENGTH=str(10 + 5 * 1024 * 1024 + 1))

        self.assertEqual(response.status_code, 413)
        self.assertTrue(response.json()['detail'].startswith(TOO_LARGE))
        self.assertEqual(response.json()['max_bytes'], 10)
        store.assert_not_called()

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_a_missing_or_non_numeric_declared_length_skips_the_early_check(self):
        for value in ('', 'abc'):
            with self.subTest(content_length=value):
                response = self.client.post(
                    UPLOAD, {}, HTTP_X_CLERK_USER_ID=OWNER, CONTENT_LENGTH=value)

                # Django reads such a body as empty: the normal checks answer.
                self.assertEqual(response.status_code, 400)
                self.assertIn('video_id is required', response.json()['detail'])

    def test_the_default_limit_is_50_mib_and_the_detail_names_it(self):
        self.assertEqual(settings.MAX_UPLOAD_BYTES, 52428800)

        with patch('apps.videos.views.upload_bytes_to_supabase') as store:
            response = self.client.post(
                UPLOAD, {}, HTTP_X_CLERK_USER_ID=OWNER,
                CONTENT_LENGTH=str(52428800 + 5 * 1024 * 1024 + 1))

        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json(), {
            'detail': 'This video is too large. The limit is 50 MB.',
            'max_bytes': 52428800,
        })
        store.assert_not_called()

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_a_stranger_still_gets_403_not_413(self):
        response, store, _ = self._upload(b'x' * 11, caller=STRANGER)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()['detail'], 'You can only upload the file for your own video.')
        store.assert_not_called()

    def test_a_storage_failure_answers_a_plain_message_and_logs_the_detail(self):
        error = RuntimeError('Failed uploading ... 413 Payload too large secret-project-ref')

        with self.assertLogs('apps.videos.views', level='ERROR') as logs:
            response, _, record = self._upload(b'bytes', storage={'side_effect': error})

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {'detail': STORAGE_FAILED})
        self.assertNotIn(b'secret-project-ref', response.content)
        self.assertNotIn(b'Payload too large', response.content)
        self.assertIn('secret-project-ref', '\n'.join(logs.output))
        record.assert_not_called()
        # Marked failed since FAC-164; nothing is queued for analysis.
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, 'failed')
        self.assertFalse(AnalysisRun.objects.filter(video=self.video).exists())
