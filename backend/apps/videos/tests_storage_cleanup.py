"""Admin hard delete removes the video's objects from Supabase Storage (FAC-175).

Every test patches apps.storage.requests, so no network call is ever made.
"""
from unittest.mock import MagicMock, patch
from uuid import UUID

from django.test import TestCase

from apps import storage
from apps.accounts.models import AdminUser
from apps.incidents.models import EvidenceArtifact
from apps.videos.cleanup import storage_paths_for_video
from apps.videos.models import Video

VIDEO_ID = UUID('aaaaaaaa-0000-4000-8000-000000000001')
BASE = 'https://example.supabase.co'
PUBLIC = f'{BASE}/storage/v1/object/public/videos'


def _response(status=200):
    resp = MagicMock()
    resp.ok = 200 <= status < 300
    resp.status_code = status
    resp.text = '' if resp.ok else 'boom'
    return resp


class _StoragePatched(TestCase):
    url = BASE
    key = 'service-key'

    def setUp(self):
        # The storage settings are read once at import, so patch the module constants.
        for name, value in (('SUPABASE_URL', self.url), ('SUPABASE_SERVICE_KEY', self.key),
                            ('SUPABASE_BUCKET', 'videos'), ('SUPABASE_EVIDENCE_BUCKET', 'evidence')):
            setting = patch.object(storage, name, value)
            setting.start()
            self.addCleanup(setting.stop)
        requests_patch = patch.object(storage, 'requests')
        self.requests = requests_patch.start()
        self.addCleanup(requests_patch.stop)
        self.requests.delete.return_value = _response(200)

    def _video(self, playback_url='', thumbnail_url=''):
        return Video.objects.create(
            id=VIDEO_ID,
            owner_clerk_user_id='owner',
            status='ready',
            playback_url=playback_url,
            thumbnail_url=thumbnail_url,
        )

    def _artifact(self, video, storage_path, preview_path='', kind='frame'):
        return EvidenceArtifact.objects.create(
            video=video, kind=kind, storage_path=storage_path, preview_path=preview_path, sha256='a' * 64)

    def _delete_calls(self):
        return {call.args[0]: call for call in self.requests.delete.call_args_list}


class AdminDeleteRemovesStorageTests(_StoragePatched):
    def setUp(self):
        super().setUp()
        AdminUser.objects.create(clerk_user_id='admin-user', email='admin@example.com')

    def _admin_delete(self, caller='admin-user', video_id=VIDEO_ID):
        return self.client.delete(f'/api/videos/admin/videos/{video_id}/', HTTP_X_CLERK_USER_ID=caller)

    def test_public_file_and_poster_are_deleted(self):
        self._video(f'{PUBLIC}/{VIDEO_ID}/clip.mp4', f'{PUBLIC}/{VIDEO_ID}/poster.jpg')

        response = self._admin_delete()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {'detail': 'Video deleted.', 'video_id': str(VIDEO_ID)})
        self.assertFalse(Video.objects.filter(id=VIDEO_ID).exists())
        self.requests.delete.assert_called_once()
        call = self.requests.delete.call_args
        self.assertEqual(call.args[0], f'{BASE}/storage/v1/object/videos')
        self.assertEqual(call.kwargs['json'], {'prefixes': [f'{VIDEO_ID}/clip.mp4', f'{VIDEO_ID}/poster.jpg']})
        self.assertEqual(call.kwargs['headers'], {'Authorization': 'Bearer service-key'})
        self.assertEqual(call.kwargs['timeout'], 60)
        for path in call.kwargs['json']['prefixes']:
            self.assertTrue(path.startswith(f'{VIDEO_ID}/'))

    def test_file_name_with_question_mark_is_deleted_whole(self):
        self._video(f'{PUBLIC}/{VIDEO_ID}/what?.mp4', f'{PUBLIC}/{VIDEO_ID}/poster.jpg')

        response = self._admin_delete()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Video.objects.filter(id=VIDEO_ID).exists())
        self.requests.delete.assert_called_once()
        self.assertEqual(
            self.requests.delete.call_args.kwargs['json'],
            {'prefixes': [f'{VIDEO_ID}/what?.mp4', f'{VIDEO_ID}/poster.jpg']},
        )

    def test_evidence_objects_are_deleted(self):
        video = self._video()
        self._artifact(video, f'{VIDEO_ID}/run/one.jpg')
        self._artifact(video, f'{VIDEO_ID}/photos/two.heic', f'{VIDEO_ID}/photos/two.preview.jpg', kind='photo')

        response = self._admin_delete()

        self.assertEqual(response.status_code, 200, response.content)
        self.requests.delete.assert_called_once()
        call = self.requests.delete.call_args
        self.assertEqual(call.args[0], f'{BASE}/storage/v1/object/evidence')
        self.assertEqual(sorted(call.kwargs['json']['prefixes']), sorted([
            f'{VIDEO_ID}/run/one.jpg', f'{VIDEO_ID}/photos/two.heic', f'{VIDEO_ID}/photos/two.preview.jpg']))
        self.assertFalse(EvidenceArtifact.objects.exists())

    def test_both_buckets_are_cleared_for_a_video_with_files_and_evidence(self):
        video = self._video(f'{PUBLIC}/{VIDEO_ID}/clip.mp4', f'{PUBLIC}/{VIDEO_ID}/poster.jpg')
        self._artifact(video, f'{VIDEO_ID}/run/one.jpg')

        response = self._admin_delete()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(set(self._delete_calls()), {
            f'{BASE}/storage/v1/object/videos', f'{BASE}/storage/v1/object/evidence'})

    def test_storage_failure_keeps_the_video_and_its_evidence(self):
        video = self._video(f'{PUBLIC}/{VIDEO_ID}/clip.mp4')
        self._artifact(video, f'{VIDEO_ID}/run/one.jpg')
        self.requests.delete.return_value = _response(500)

        with self.assertLogs('apps.videos.views', level='ERROR'):
            response = self._admin_delete()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {'detail': 'Storage would not delete the video files; nothing was removed.'})
        self.assertTrue(Video.objects.filter(id=VIDEO_ID).exists())
        self.assertEqual(EvidenceArtifact.objects.filter(video_id=VIDEO_ID).count(), 1)

    def test_private_bucket_failure_after_public_success_keeps_the_video(self):
        video = self._video(f'{PUBLIC}/{VIDEO_ID}/clip.mp4')
        self._artifact(video, f'{VIDEO_ID}/run/one.jpg')
        self.requests.delete.side_effect = [_response(200), _response(500)]

        with self.assertLogs('apps.videos.views', level='ERROR'):
            response = self._admin_delete()

        self.assertEqual(response.status_code, 502)
        self.assertTrue(Video.objects.filter(id=VIDEO_ID).exists())

    def test_non_admin_cannot_delete_and_storage_is_untouched(self):
        self._video(f'{PUBLIC}/{VIDEO_ID}/clip.mp4')

        response = self._admin_delete(caller='not-admin')

        self.assertEqual(response.status_code, 403)
        self.assertTrue(Video.objects.filter(id=VIDEO_ID).exists())
        self.requests.delete.assert_not_called()

    def test_unknown_video_is_404_without_storage(self):
        response = self._admin_delete(video_id=UUID('bbbbbbbb-0000-4000-8000-000000000002'))

        self.assertEqual(response.status_code, 404)
        self.requests.delete.assert_not_called()


class NoStoredFilesTests(_StoragePatched):
    """With SUPABASE_URL unset, a video with nothing stored still deletes."""
    url = None
    key = None

    def setUp(self):
        super().setUp()
        AdminUser.objects.create(clerk_user_id='admin-user', email='admin@example.com')

    def _assert_deletes_without_storage(self):
        response = self.client.delete(f'/api/videos/admin/videos/{VIDEO_ID}/', HTTP_X_CLERK_USER_ID='admin-user')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Video.objects.filter(id=VIDEO_ID).exists())
        self.requests.delete.assert_not_called()

    def test_empty_urls_and_no_artifacts(self):
        self._video()
        self._assert_deletes_without_storage()

    def test_legacy_stream_local_url(self):
        self._video(f'https://stream.local/{VIDEO_ID}.m3u8')
        self._assert_deletes_without_storage()


class StoragePathsTests(_StoragePatched):
    def test_parses_raw_stored_names_verbatim(self):
        # public_object_url stores the uploaded name raw, so '?', '#', '%20' and
        # spaces are part of the object key and must reach storage unchanged.
        for name in ('what?.mp4', 'trip #2.mp4', 'a%20b.mp4', 'my clip.mp4'):
            with self.subTest(name=name):
                video = self._video(f'{PUBLIC}/{VIDEO_ID}/{name}', f'{PUBLIC}/{VIDEO_ID}/poster.jpg')
                public, private = storage_paths_for_video(video)
                self.assertEqual(public, [f'{VIDEO_ID}/{name}', f'{VIDEO_ID}/poster.jpg'])
                self.assertEqual(private, [])
                video.delete()

    def test_marker_only_in_query_yields_nothing(self):
        video = self._video(f'https://stream.local/x.m3u8?next=/storage/v1/object/public/videos/{VIDEO_ID}/clip.mp4')
        self.assertEqual(storage_paths_for_video(video), ([], []))

    def test_foreign_and_other_bucket_urls_yield_nothing(self):
        video = self._video(
            f'https://stream.local/{VIDEO_ID}.m3u8',
            f'{BASE}/storage/v1/object/public/other/{VIDEO_ID}/poster.jpg',
        )
        self.assertEqual(storage_paths_for_video(video), ([], []))

    def test_null_urls_from_old_rows_yield_nothing(self):
        video = self._video()
        video.playback_url = None
        video.thumbnail_url = None
        self.assertEqual(storage_paths_for_video(video), ([], []))

    def test_paths_are_de_duplicated(self):
        url = f'{PUBLIC}/{VIDEO_ID}/clip.mp4'
        video = self._video(url, url)
        self._artifact(video, 'v/a.jpg', 'v/a.preview.jpg')
        self._artifact(video, 'v/a.jpg')
        public, private = storage_paths_for_video(video)
        self.assertEqual(public, [f'{VIDEO_ID}/clip.mp4'])
        self.assertEqual(private, ['v/a.jpg', 'v/a.preview.jpg'])

    def test_other_videos_artifacts_are_not_included(self):
        video = self._video()
        other = Video.objects.create(owner_clerk_user_id='owner', status='ready')
        self._artifact(other, 'other/a.jpg')
        self.assertEqual(storage_paths_for_video(video), ([], []))


class DeleteHelpersTests(_StoragePatched):
    def test_empty_lists_make_no_request_even_without_configuration(self):
        with patch.object(storage, 'SUPABASE_URL', None), patch.object(storage, 'SUPABASE_SERVICE_KEY', None):
            storage.delete_private_objects([])
            storage.delete_private_objects(['', ''])
            storage.delete_public_objects([])
            storage.delete_public_objects(['', ''])
        self.requests.delete.assert_not_called()

    def test_missing_configuration_raises_when_there_are_paths(self):
        for func in (storage.delete_public_objects, storage.delete_private_objects):
            with patch.object(storage, 'SUPABASE_URL', None):
                with self.assertRaises(RuntimeError):
                    func(['a/b.jpg'])
            with patch.object(storage, 'SUPABASE_SERVICE_KEY', None):
                with self.assertRaises(RuntimeError):
                    func(['a/b.jpg'])
        self.requests.delete.assert_not_called()

    def test_public_delete_drops_empty_paths_and_raises_on_refusal(self):
        storage.delete_public_objects(['', 'a/b.mp4'])
        self.assertEqual(self.requests.delete.call_args.kwargs['json'], {'prefixes': ['a/b.mp4']})

        self.requests.delete.return_value = _response(400)
        with self.assertRaises(RuntimeError):
            storage.delete_public_objects(['a/b.mp4'])
