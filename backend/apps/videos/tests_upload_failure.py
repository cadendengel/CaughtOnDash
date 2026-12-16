"""What a storage failure during the file upload does to the video record.

The record used to stay 'pending' for good, with no file behind it.
"""

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.videos.models import Video

OWNER = 'user_owner'
URL = 'https://cdn.example.com/c.mp4'


class UploadStorageFailureTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='pending', visibility='public')

    def _upload(self, **storage):
        with patch('apps.videos.views.upload_bytes_to_supabase', **storage):
            return self.client.post('/api/videos/upload/', {
                'video_id': str(self.video.id),
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID=OWNER)

    def _feed_ids(self):
        return [item['id'] for item in self.client.get('/api/feed/').json()['items']]

    def test_a_storage_failure_marks_the_video_failed(self):
        before = self.video.updated_at

        response = self._upload(side_effect=Exception('boom'))

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['detail'], 'Could not store the video. Please try again later.')
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, 'failed')
        self.assertGreater(self.video.updated_at, before)

    def test_a_retry_after_a_failure_reaches_the_feed(self):
        self._upload(side_effect=Exception('boom'))

        self.assertEqual(self._upload(return_value=URL).status_code, 200)

        self.video.refresh_from_db()
        self.assertEqual(self.video.status, 'ready')
        self.assertEqual(self._feed_ids(), [str(self.video.id)])

    def test_a_failed_re_upload_leaves_a_ready_video_ready(self):
        # Storage refuses to overwrite an object, so sending the same file
        # twice fails the second time. The first copy is still there.
        self._upload(return_value=URL)

        response = self._upload(side_effect=Exception('Duplicate'))

        self.assertEqual(response.status_code, 500)
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, 'ready')
        self.assertEqual(self._feed_ids(), [str(self.video.id)])
