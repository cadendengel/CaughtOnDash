"""Every upload lives in the private bucket and is served signed.

A private or unlisted video stored in the public bucket was one guessable URL
away, and a public one gave away what the camera wrote into it. These pin where each upload goes, what the row records, and that every
endpoint returning a video sends signed links for private media -- the detail
page, search, the worker API and its tables -- while the anonymous socket
sends none at all. Storage is mocked throughout.
"""

import json
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import AdminUser
from apps.storage import SUPABASE_PRIVATE_VIDEO_BUCKET
from apps.videos.consumers import publish_analysis_state
from apps.videos.models import Video
from apps.videos.worker_services import open_analysis_run

OWNER = 'user_owner'
ADMIN = 'user_admin'
WORKER_TOKEN = 'test-worker-token'
PUBLIC_URL = 'https://project.supabase.co/storage/v1/object/public/videos'
STORAGE_FIELDS = (
    'media_bucket', 'video_object_path', 'poster_object_path', 'original_object_path', 'original_poster_path',
    'copy_status', 'copy_error')


def _signed(path):
    return f'https://project.supabase.co/storage/v1/object/sign/private/{path}?token=t'


def _sign(paths, *, bucket, expires_in):
    return {path: _signed(path) for path in paths if path}


class _SigningPatched:
    """Patches apps.storage.signed_object_urls, which apps.videos.media calls."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch('apps.storage.signed_object_urls', side_effect=_sign)
        self.sign = patcher.start()
        self.addCleanup(patcher.stop)


def _private_video(title='Private clip', visibility='private', **overrides):
    """A ready video whose files are in the private bucket."""
    fields = dict(
        owner_clerk_user_id=OWNER,
        title=title,
        visibility=visibility,
        status='ready',
        approval_status='approved',
        analysis_status='pending',
        analysis_requested_at=timezone.now(),
        media_bucket='private',
        playback_url='',
        thumbnail_url='',
    )
    fields.update(overrides)
    video = Video.objects.create(**fields)
    if 'video_object_path' not in overrides:
        video.video_object_path = f'videos/{video.id}/dashcam.mp4'
        video.poster_object_path = f'videos/{video.id}/poster.jpg'
        video.save(update_fields=['video_object_path', 'poster_object_path'])
    return video


def _old_public_video(title='Old clip', **overrides):
    """A row saved before the storage fields existed: public, no paths."""
    fields = dict(
        owner_clerk_user_id=OWNER,
        title=title,
        visibility='public',
        status='ready',
        approval_status='approved',
        analysis_status='pending',
        analysis_requested_at=timezone.now(),
        playback_url=f'{PUBLIC_URL}/old.mp4',
        thumbnail_url=f'{PUBLIC_URL}/old.jpg',
    )
    fields.update(overrides)
    return Video.objects.create(**fields)


class _UploadHelpers:
    def _pending_video(self, visibility):
        return Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', visibility=visibility,
            original_filename='dashcam.mp4')

    def _post_upload(self, video, *, poster=True):
        body = {
            'video_id': str(video.id),
            'file': SimpleUploadedFile('dashcam.mp4', b'videobytes', content_type='video/mp4'),
        }
        if poster:
            body['thumbnail'] = SimpleUploadedFile('poster.jpg', b'jpegbytes', content_type='image/jpeg')
        return self.client.post('/api/videos/upload/', body, HTTP_X_CLERK_USER_ID=OWNER)

    def _upload(self, video, *, poster=True, private_side_effect=None):
        with mock.patch('apps.videos.views.upload_private_bytes') as private_upload, \
                mock.patch('apps.storage.upload_bytes_to_supabase') as public_upload:
            private_upload.side_effect = private_side_effect or (lambda path, *a, **k: path)
            response = self._post_upload(video, poster=poster)
        return response, private_upload, public_upload


@override_settings(REQUIRE_COPY_APPROVAL=False)
class PrivateUploadTests(_UploadHelpers, _SigningPatched, TestCase):
    def test_private_upload_goes_to_the_private_bucket(self):
        video = self._pending_video('private')

        response, private_upload, public_upload = self._upload(video)

        self.assertEqual(response.status_code, 200)
        public_upload.assert_not_called()
        self.assertEqual(private_upload.call_count, 2)
        video_call, poster_call = private_upload.call_args_list
        self.assertEqual(video_call.args[0], f'videos/{video.id}/dashcam.mp4')
        self.assertEqual(video_call.args[1], b'videobytes')
        self.assertEqual(video_call.kwargs['bucket'], SUPABASE_PRIVATE_VIDEO_BUCKET)
        self.assertEqual(poster_call.args[0], f'videos/{video.id}/poster.jpg')
        self.assertEqual(poster_call.args[2], 'image/jpeg')
        self.assertEqual(poster_call.kwargs['bucket'], SUPABASE_PRIVATE_VIDEO_BUCKET)

        video.refresh_from_db()
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(video.original_object_path, f'videos/{video.id}/dashcam.mp4')
        self.assertEqual(video.original_poster_path, f'videos/{video.id}/poster.jpg')
        self.assertEqual((video.video_object_path, video.playback_url, video.thumbnail_url), ('', '', ''))
        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.copy_status, '')  # nobody but the owner sees it

    def test_unlisted_upload_goes_to_the_private_bucket_too(self):
        video = self._pending_video('unlisted')

        response, private_upload, public_upload = self._upload(video)

        self.assertEqual(response.status_code, 200)
        public_upload.assert_not_called()
        self.assertEqual(private_upload.call_count, 2)
        video.refresh_from_db()
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(video.playback_url, '')

    def test_upload_with_an_unknown_stored_visibility_goes_to_the_private_bucket(self):
        video = self._pending_video('Private')

        response, private_upload, public_upload = self._upload(video)

        self.assertEqual(response.status_code, 200)
        public_upload.assert_not_called()
        self.assertEqual(private_upload.call_count, 2)
        video.refresh_from_db()
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(video.playback_url, '')

    def test_private_upload_without_a_poster_records_no_poster_path(self):
        video = self._pending_video('private')

        response, private_upload, _ = self._upload(video, poster=False)

        self.assertEqual(response.status_code, 200)
        private_upload.assert_called_once()
        video.refresh_from_db()
        self.assertEqual(video.original_poster_path, '')

    def test_public_upload_goes_to_the_private_bucket_and_waits_for_its_copy(self):
        video = self._pending_video('public')

        response, private_upload, public_upload = self._upload(video)

        self.assertEqual(response.status_code, 200)
        public_upload.assert_not_called()
        self.assertEqual(
            [c.args[0] for c in private_upload.call_args_list],
            [f'videos/{video.id}/dashcam.mp4', f'videos/{video.id}/poster.jpg'])
        video.refresh_from_db()
        self.assertEqual(video.original_object_path, f'videos/{video.id}/dashcam.mp4')
        self.assertEqual((video.playback_url, video.thumbnail_url, video.video_object_path), ('', '', ''))
        self.assertEqual(video.media_bucket, 'public')
        self.assertEqual(video.copy_status, 'pending')

    def test_public_upload_whose_poster_fails_records_no_poster_path(self):
        video = self._pending_video('public')

        with self.assertLogs('apps.videos.views', level='WARNING'):
            response, _, _ = self._upload(
                video, private_side_effect=['path', RuntimeError('rejected')])

        self.assertEqual(response.status_code, 200)
        video.refresh_from_db()
        self.assertEqual(video.original_poster_path, '')
        self.assertEqual(video.original_object_path, f'videos/{video.id}/dashcam.mp4')

    def test_upload_response_carries_signed_urls_and_no_storage_fields(self):
        video = self._pending_video('private')

        response, _, _ = self._upload(video)

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        payload = response.json()['video']
        self.assertEqual(payload['playback_url'], _signed(f'videos/{video.id}/dashcam.mp4'))
        self.assertEqual(payload['thumbnail_url'], _signed(f'videos/{video.id}/poster.jpg'))
        self.assertNotIn('/object/public/', body)
        for field in STORAGE_FIELDS:
            self.assertNotIn(field, body)

    def test_failed_private_video_upload_answers_500_and_is_not_ready(self):
        video = self._pending_video('private')

        response, _, public_upload = self._upload(
            video, private_side_effect=RuntimeError('storage is down'))

        self.assertEqual(response.status_code, 500)
        public_upload.assert_not_called()
        video.refresh_from_db()
        self.assertNotEqual(video.status, 'ready')
        self.assertEqual(video.status, 'failed')
        self.assertEqual(video.media_bucket, 'public')  # the untouched default
        self.assertEqual(video.video_object_path, '')
        self.assertFalse(video.analysis_runs.exists())

    def test_failed_private_poster_upload_still_succeeds(self):
        video = self._pending_video('private')

        with self.assertLogs('apps.videos.views', level='WARNING'):
            response, _, _ = self._upload(
                video, private_side_effect=[f'videos/{video.id}/dashcam.mp4', RuntimeError('rejected')])

        self.assertEqual(response.status_code, 200)
        video.refresh_from_db()
        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(video.original_object_path, f'videos/{video.id}/dashcam.mp4')
        self.assertEqual(video.original_poster_path, '')
        self.assertEqual(response.json()['video']['thumbnail_url'], '')


@override_settings(REQUIRE_COPY_APPROVAL=False)
class DetailAndSearchTests(_SigningPatched, TestCase):
    def _detail(self, video, **headers):
        return self.client.get(f'/api/videos/{video.id}/', HTTP_X_SKIP_VIEW_COUNT='1', **headers)

    def test_owner_detail_carries_signed_urls_and_no_storage_fields(self):
        video = _private_video()

        response = self._detail(video, HTTP_X_CLERK_USER_ID=OWNER)

        self.assertEqual(response.status_code, 200)
        payload = response.json()['video']
        self.assertEqual(payload['playback_url'], _signed(f'videos/{video.id}/dashcam.mp4'))
        self.assertEqual(payload['thumbnail_url'], _signed(f'videos/{video.id}/poster.jpg'))
        body = response.content.decode()
        self.assertNotIn('/object/public/', body)
        for field in STORAGE_FIELDS:
            self.assertNotIn(field, body)
        self.sign.assert_called_once()

    def test_unlisted_link_works_signed_out(self):
        video = _private_video(visibility='unlisted')

        response = self._detail(video)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()['video']['playback_url'], _signed(f'videos/{video.id}/dashcam.mp4'))

    def test_private_video_is_not_found_signed_out(self):
        video = _private_video()

        response = self._detail(video)

        self.assertEqual(response.status_code, 404)
        self.assertNotIn('sign', response.content.decode())
        self.sign.assert_not_called()

    def test_old_row_detail_returns_its_stored_url_without_signing(self):
        video = _old_public_video()

        response = self._detail(video)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['video']['playback_url'], f'{PUBLIC_URL}/old.mp4')
        self.assertEqual(response.json()['video']['thumbnail_url'], f'{PUBLIC_URL}/old.jpg')
        self.sign.assert_not_called()

    def test_old_row_search_returns_its_stored_url_without_signing(self):
        _old_public_video(title='Highway merge')
        _private_video(title='Highway private')

        response = self.client.get('/api/videos/search/', {'q': 'Highway'})

        self.assertEqual(response.status_code, 200)
        items = response.json()['items']
        self.assertEqual([item['title'] for item in items], ['Highway merge'])
        self.assertEqual(items[0]['playback_url'], f'{PUBLIC_URL}/old.mp4')
        for field in STORAGE_FIELDS:
            self.assertNotIn(field, response.content.decode())
        self.sign.assert_not_called()


@mock.patch.dict('os.environ', {'WORKER_API_TOKEN': WORKER_TOKEN})
class WorkerApiTests(_SigningPatched, TestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.auth = {'HTTP_AUTHORIZATION': f'Bearer {WORKER_TOKEN}'}
        AdminUser.objects.create(clerk_user_id=ADMIN)

    def _queued(self, video):
        open_analysis_run(video, OWNER)
        return video

    def test_next_job_returns_a_signed_download_url(self):
        video = self._queued(_private_video())

        response = self.client.get('/api/videos/worker/jobs/next/', **self.auth)

        self.assertEqual(response.status_code, 200)
        job = response.json()['job']
        self.assertEqual(job['video_id'], str(video.id))
        self.assertEqual(job['video_url'], _signed(f'videos/{video.id}/dashcam.mp4'))
        self.sign.assert_called_once()

    def test_next_job_for_an_old_row_returns_its_stored_url(self):
        self._queued(_old_public_video())

        job = self.client.get('/api/videos/worker/jobs/next/', **self.auth).json()['job']

        self.assertEqual(job['video_url'], f'{PUBLIC_URL}/old.mp4')
        self.sign.assert_not_called()

    def test_board_signs_every_private_row_in_one_request(self):
        private = [self._queued(_private_video(f'private {n}')) for n in range(3)]
        waiting = _private_video('waiting', approval_status='pending_review', analysis_status='cancelled')
        self._queued(_old_public_video())

        response = self.client.get('/api/videos/worker/jobs/board/', **self.auth)

        self.assertEqual(response.status_code, 200)
        self.sign.assert_called_once()
        board = response.json()
        rows = {row['video_id']: row for group in ('running', 'queued', 'review', 'failed')
                for row in board[group]}
        for video in private + [waiting]:
            self.assertEqual(rows[str(video.id)]['video_url'], _signed(f'videos/{video.id}/dashcam.mp4'))
            self.assertEqual(rows[str(video.id)]['thumbnail_url'], _signed(f'videos/{video.id}/poster.jpg'))
        for field in STORAGE_FIELDS:
            self.assertNotIn(field, response.content.decode())

    def test_all_videos_signs_once_and_keeps_old_rows_as_they_are(self):
        private = [_private_video(f'private {n}') for n in range(4)]
        old = _old_public_video()
        pending = Video.objects.create(owner_clerk_user_id=OWNER, title='pending upload')

        response = self.client.get('/api/videos/admin/all/', HTTP_X_CLERK_USER_ID=ADMIN)

        self.assertEqual(response.status_code, 200)
        self.sign.assert_called_once()
        rows = {row['video_id']: row for row in response.json()['items']}
        for video in private:
            self.assertEqual(rows[str(video.id)]['video_url'], _signed(f'videos/{video.id}/dashcam.mp4'))
            self.assertEqual(rows[str(video.id)]['thumbnail_url'], _signed(f'videos/{video.id}/poster.jpg'))
        self.assertEqual(rows[str(old.id)]['video_url'], f'{PUBLIC_URL}/old.mp4')
        self.assertEqual(rows[str(old.id)]['thumbnail_url'], f'{PUBLIC_URL}/old.jpg')
        # Strings, never null: the desktop worker's models expect strings.
        self.assertEqual(rows[str(pending.id)]['video_url'], '')
        self.assertEqual(rows[str(pending.id)]['thumbnail_url'], '')

    def test_queue_of_only_old_rows_makes_no_signing_request(self):
        old = self._queued(_old_public_video())

        board = self.client.get('/api/videos/worker/jobs/board/', **self.auth).json()

        self.assertEqual(board['queued'][0]['video_id'], str(old.id))
        self.assertEqual(board['queued'][0]['video_url'], f'{PUBLIC_URL}/old.mp4')
        self.sign.assert_not_called()

    def test_moderation_overview_signs_once_across_its_groups(self):
        review = _private_video('waiting', approval_status='pending_review', analysis_status='cancelled')
        failed = _private_video('broke', analysis_status='failed')

        response = self.client.get('/api/videos/admin/moderation/', HTTP_X_CLERK_USER_ID=ADMIN)

        self.assertEqual(response.status_code, 200)
        self.sign.assert_called_once()
        groups = response.json()['groups']
        rows = {row['video_id']: row for entries in groups.values() for row in entries}
        for video in (review, failed):
            self.assertEqual(rows[str(video.id)]['video_url'], _signed(f'videos/{video.id}/dashcam.mp4'))


@override_settings(REQUIRE_COPY_APPROVAL=False)
class SocketTests(TestCase):
    KEYS = {
        'type', 'video_id', 'approval_status', 'analysis_status',
        'analysis_stage', 'analysis_progress', 'ai_summary', 'ai_tags',
        'tags', 'duration_seconds', 'thumbnail_url', 'state', 'state_label',
    }

    def _publish(self, video):
        with mock.patch('apps.videos.consumers.get_channel_layer') as get_layer, \
                mock.patch('apps.storage.signed_object_urls') as sign:
            layer = mock.MagicMock()
            get_layer.return_value = layer
            publish_analysis_state(video)
        sign.assert_not_called()
        return layer.group_send.call_args[0][1]['payload']

    def test_private_media_video_sends_no_thumbnail(self):
        # A public video whose files are still in the private bucket.
        video = _private_video(visibility='public')

        payload = self._publish(video)

        self.assertIsNone(payload['thumbnail_url'])
        self.assertEqual(set(payload), self.KEYS)
        body = json.dumps(payload)
        self.assertNotIn('videos/', body)
        self.assertNotIn('sign', body)

    def test_public_video_sends_its_stored_thumbnail(self):
        video = _old_public_video()

        payload = self._publish(video)

        self.assertEqual(payload['thumbnail_url'], f'{PUBLIC_URL}/old.jpg')
        self.assertEqual(set(payload), self.KEYS)


class DeleteRemovesPrivateMediaTests(TestCase):
    """Deleting a private-media video removes its file and poster from the private bucket."""

    def setUp(self):
        AdminUser.objects.create(clerk_user_id=ADMIN)
        patcher = mock.patch('apps.storage.delete_private_objects')
        self.delete_private = patcher.start()
        self.addCleanup(patcher.stop)
        public_patcher = mock.patch('apps.storage.delete_public_objects')
        self.delete_public = public_patcher.start()
        self.addCleanup(public_patcher.stop)

    def test_admin_delete_removes_the_private_video_and_poster(self):
        video = _private_video()

        response = self.client.delete(f'/api/videos/admin/videos/{video.id}/', HTTP_X_CLERK_USER_ID=ADMIN)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Video.objects.filter(id=video.id).exists())
        self.delete_private.assert_any_call(
            [f'videos/{video.id}/dashcam.mp4', f'videos/{video.id}/poster.jpg'],
            bucket=SUPABASE_PRIVATE_VIDEO_BUCKET)

    def test_storage_refusing_keeps_the_row(self):
        video = _private_video()

        def refuse_private_media(paths, bucket=None):
            if bucket == SUPABASE_PRIVATE_VIDEO_BUCKET and paths:
                raise RuntimeError('refused')

        self.delete_private.side_effect = refuse_private_media

        response = self.client.delete(f'/api/videos/admin/videos/{video.id}/', HTTP_X_CLERK_USER_ID=ADMIN)

        self.assertEqual(response.status_code, 502)
        self.assertTrue(Video.objects.filter(id=video.id).exists())

    def test_public_video_sends_no_private_media_paths(self):
        video = _old_public_video()

        self.client.delete(f'/api/videos/admin/videos/{video.id}/', HTTP_X_CLERK_USER_ID=ADMIN)

        for call in self.delete_private.call_args_list:
            self.assertEqual(call.args[0], [])
