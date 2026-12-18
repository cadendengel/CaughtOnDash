"""An upload for a soft-deleted video is refused and stores nothing.

The lookup used to ignore deleted_at, so the owner's POST put a file in storage,
created an EvidenceRecord and an AnalysisRun, and made the deleted video 'ready'.
"""

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.incidents.models import EvidenceRecord
from apps.videos.models import AnalysisRun, Video

OWNER = 'user_owner'
URL = 'https://cdn.example.com/c.mp4'
GUARDED = ('status', 'deleted_at', 'playback_url', 'video_object_path', 'updated_at')


class UploadForDeletedVideoTests(TestCase):
    def _video(self, **fields):
        values = dict(owner_clerk_user_id=OWNER, title='Clip', status='pending', visibility='public')
        values.update(fields)
        return Video.objects.create(**values)

    def _upload(self, video):
        with patch('apps.videos.views.upload_bytes_to_supabase', return_value=URL) as public, \
                patch('apps.videos.views.upload_private_bytes') as private:
            response = self.client.post('/api/videos/upload/', {
                'video_id': str(video.id),
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID=OWNER)
        return response, public, private

    def _assert_refused_and_untouched(self, video):
        before = {name: getattr(video, name) for name in GUARDED}

        response, public, private = self._upload(video)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['detail'], 'Video not found.')
        public.assert_not_called()
        private.assert_not_called()
        self.assertEqual(EvidenceRecord.objects.filter(video=video).count(), 0)
        self.assertEqual(AnalysisRun.objects.filter(video=video).count(), 0)
        video.refresh_from_db()
        for name, value in before.items():
            self.assertEqual(getattr(video, name), value, name)

    def test_a_deleted_public_pending_video_is_refused(self):
        video = self._video(deleted_at=timezone.now())

        self._assert_refused_and_untouched(video)

        self.assertEqual(video.status, 'pending')
        self.assertIsNotNone(video.deleted_at)

    def test_a_deleted_private_pending_video_is_refused(self):
        video = self._video(visibility='private', deleted_at=timezone.now())

        self._assert_refused_and_untouched(video)

        self.assertEqual(video.status, 'pending')

    def test_a_deleted_ready_video_stays_as_it_was(self):
        video = self._video(
            status='ready', playback_url=URL, video_object_path='old/dash.mp4',
            deleted_at=timezone.now())

        self._assert_refused_and_untouched(video)

        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.playback_url, URL)

    def test_a_video_that_is_not_deleted_still_uploads(self):
        video = self._video()

        response, public, _ = self._upload(video)

        self.assertEqual(response.status_code, 200)
        public.assert_called_once()
        video.refresh_from_db()
        self.assertEqual(video.status, 'ready')
        self.assertIsNone(video.deleted_at)
        self.assertEqual(EvidenceRecord.objects.filter(video=video).count(), 1)
        self.assertEqual(AnalysisRun.objects.filter(video=video).count(), 1)
