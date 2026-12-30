"""Private-bucket video storage helpers and read-time URL signing (FAC-170).

Every test patches apps.storage.requests (or the storage helpers), so no
network call is ever made.
"""
from unittest.mock import MagicMock, patch
from uuid import UUID

from django.test import SimpleTestCase, TestCase, override_settings

from apps import storage
from apps.videos import media
from apps.videos.models import Video

VIDEO_ID = UUID('bbbbbbbb-0000-4000-8000-000000000001')
OTHER_ID = UUID('bbbbbbbb-0000-4000-8000-000000000002')
BASE = 'https://example.supabase.co'
PUBLIC = f'{BASE}/storage/v1/object/public/videos'
PRIVATE_BUCKET = 'private-videos'


def _response(status=200, payload=None):
    resp = MagicMock()
    resp.ok = 200 <= status < 300
    resp.status_code = status
    resp.text = '' if resp.ok else 'boom'
    resp.json.return_value = payload
    return resp


def _signed_payload(paths):
    return [{'path': p, 'signedURL': f'/object/sign/{PRIVATE_BUCKET}/{p}?token=t', 'error': None} for p in paths]


def _signed(path):
    return f'{BASE}/storage/v1/object/sign/{PRIVATE_BUCKET}/{path}?token=t'


class _StoragePatched:
    """Patch the storage module constants and its requests module."""

    def setUp(self):
        super().setUp()
        for name, value in (('SUPABASE_URL', BASE), ('SUPABASE_SERVICE_KEY', 'service-key'),
                            ('SUPABASE_BUCKET', 'videos'), ('SUPABASE_EVIDENCE_BUCKET', 'evidence'),
                            ('SUPABASE_PRIVATE_VIDEO_BUCKET', PRIVATE_BUCKET)):
            setting = patch.object(storage, name, value)
            setting.start()
            self.addCleanup(setting.stop)
        requests_patch = patch.object(storage, 'requests')
        self.requests = requests_patch.start()
        self.addCleanup(requests_patch.stop)

    def sign_answers(self, paths=None, status=200):
        self.requests.post.side_effect = lambda url, **kw: _response(
            status, _signed_payload(kw['json']['paths']) if paths is None else _signed_payload(paths)
        )


def _video(video_id=VIDEO_ID, **fields):
    defaults = {'owner_clerk_user_id': 'owner', 'status': 'ready'}
    defaults.update(fields)
    return Video.objects.create(id=video_id, **defaults)


def _private_video(video_id=VIDEO_ID):
    return _video(
        video_id,
        media_bucket='private',
        video_object_path=f'videos/{video_id}/a.mp4',
        poster_object_path=f'videos/{video_id}/poster.jpg',
    )


class ConstantsTests(SimpleTestCase):
    def test_video_signed_urls_last_an_hour(self):
        self.assertEqual(storage.VIDEO_SIGNED_URL_SECONDS, 3600)

    def test_private_video_bucket_is_set(self):
        self.assertTrue(storage.SUPABASE_PRIVATE_VIDEO_BUCKET)


class SignedObjectUrlsTests(_StoragePatched, SimpleTestCase):
    def test_one_post_signs_every_path(self):
        self.sign_answers()
        result = storage.signed_object_urls(['a/1.mp4', '', 'a/2.jpg'], bucket='bkt', expires_in=60)

        self.requests.post.assert_called_once()
        args, kwargs = self.requests.post.call_args
        self.assertEqual(args[0], f'{BASE}/storage/v1/object/sign/bkt')
        self.assertEqual(kwargs['json'], {'expiresIn': 60, 'paths': ['a/1.mp4', 'a/2.jpg']})
        self.assertEqual(kwargs['timeout'], 30)
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer service-key'})
        self.assertEqual(result, {'a/1.mp4': _signed('a/1.mp4'), 'a/2.jpg': _signed('a/2.jpg')})

    def test_entries_with_an_error_or_no_url_are_left_out(self):
        self.requests.post.return_value = _response(200, [
            {'path': 'ok.mp4', 'signedURL': '/object/sign/b/ok.mp4?token=t', 'error': None},
            {'path': 'gone.mp4', 'signedURL': None, 'error': 'Either the object does not exist'},
            {'path': 'odd.mp4', 'signedURL': '/object/sign/b/odd.mp4', 'error': 'odd'},
        ])
        result = storage.signed_object_urls(['ok.mp4', 'gone.mp4', 'odd.mp4'], bucket='b', expires_in=60)
        self.assertEqual(result, {'ok.mp4': f'{BASE}/storage/v1/object/sign/b/ok.mp4?token=t'})

    def test_no_paths_makes_no_request(self):
        self.assertEqual(storage.signed_object_urls([], bucket='b', expires_in=60), {})
        self.assertEqual(storage.signed_object_urls(['', ''], bucket='b', expires_in=60), {})
        self.requests.post.assert_not_called()

    def test_non_2xx_raises(self):
        self.requests.post.return_value = _response(400)
        with self.assertRaises(RuntimeError):
            storage.signed_object_urls(['a.mp4'], bucket='b', expires_in=60)

    def test_missing_configuration_raises(self):
        for name in ('SUPABASE_URL', 'SUPABASE_SERVICE_KEY'):
            with self.subTest(name=name), patch.object(storage, name, None):
                with self.assertRaises(RuntimeError):
                    storage.signed_object_urls(['a.mp4'], bucket='b', expires_in=60)
        self.requests.post.assert_not_called()


class MoveObjectTests(_StoragePatched, SimpleTestCase):
    def test_sends_a_cross_bucket_move(self):
        self.requests.post.return_value = _response(200)
        storage.move_object('videos', 'a/b.mp4', 'evidence', 'videos/a/b.mp4')

        self.requests.post.assert_called_once()
        args, kwargs = self.requests.post.call_args
        self.assertEqual(args[0], f'{BASE}/storage/v1/object/move')
        self.assertEqual(kwargs['json'], {
            'bucketId': 'videos',
            'sourceKey': 'a/b.mp4',
            'destinationBucket': 'evidence',
            'destinationKey': 'videos/a/b.mp4',
        })
        self.assertEqual(kwargs['timeout'], 120)

    def test_400_raises(self):
        self.requests.post.return_value = _response(400)
        with self.assertRaises(RuntimeError):
            storage.move_object('videos', 'a/b.mp4', 'evidence', 'videos/a/b.mp4')

    def test_missing_configuration_raises(self):
        with patch.object(storage, 'SUPABASE_SERVICE_KEY', None):
            with self.assertRaises(RuntimeError):
                storage.move_object('videos', 'a/b.mp4', 'evidence', 'videos/a/b.mp4')
        self.requests.post.assert_not_called()


class ObjectPathFromPublicUrlTests(SimpleTestCase):
    URL = 'https://x.supabase.co/storage/v1/object/public/videos/1f2e/my%20clip.mp4'

    BASE = 'https://x.supabase.co/storage/v1/object/public/videos/'

    def test_returns_the_path_raw(self):
        for name in ('1f2e/my%20clip.mp4', '1/a%20b #2?.mp4', '1/a b.mp4', '1/c#d.mp4', '1/e?f=g.mp4'):
            with self.subTest(name=name):
                self.assertEqual(storage.object_path_from_public_url(self.BASE + name, 'videos'), name)

    def test_anything_else_is_empty(self):
        self.assertEqual(storage.object_path_from_public_url(self.URL, 'other'), '')
        self.assertEqual(storage.object_path_from_public_url(None, 'videos'), '')
        self.assertEqual(storage.object_path_from_public_url('', 'videos'), '')
        self.assertEqual(storage.object_path_from_public_url(self.URL, ''), '')
        self.assertEqual(storage.object_path_from_public_url('https://example.com/video.mp4', 'videos'), '')

    def test_marker_in_the_query_string_does_not_match(self):
        url = 'https://example.com/x?u=/storage/v1/object/public/videos/a.mp4'
        self.assertEqual(storage.object_path_from_public_url(url, 'videos'), '')

    def test_marker_in_the_fragment_does_not_match(self):
        url = 'https://example.com/x#/storage/v1/object/public/videos/a.mp4'
        self.assertEqual(storage.object_path_from_public_url(url, 'videos'), '')


class EvidenceBucketDefaultTests(_StoragePatched, SimpleTestCase):
    """The new bucket kwarg is optional and defaults to the evidence bucket."""

    def test_defaults_stay_on_the_evidence_bucket(self):
        self.requests.post.return_value = _response(200, {'signedURL': '/object/sign/evidence/p?token=t'})
        self.requests.delete.return_value = _response(200)

        storage.upload_private_bytes('p', b'x', 'image/jpeg')
        self.assertEqual(self.requests.post.call_args.args[0], f'{BASE}/storage/v1/object/evidence/p')
        storage.signed_object_url('p', expires_in=60)
        self.assertEqual(self.requests.post.call_args.args[0], f'{BASE}/storage/v1/object/sign/evidence/p')
        storage.delete_private_objects(['p'])
        self.assertEqual(self.requests.delete.call_args.args[0], f'{BASE}/storage/v1/object/evidence')

    def test_bucket_kwarg_targets_another_bucket(self):
        self.requests.post.return_value = _response(200, {'signedURL': '/object/sign/other/p?token=t'})
        self.requests.delete.return_value = _response(200)

        storage.upload_private_bytes('p', b'x', bucket='other')
        self.assertEqual(self.requests.post.call_args.args[0], f'{BASE}/storage/v1/object/other/p')
        storage.signed_object_url('p', bucket='other')
        self.assertEqual(self.requests.post.call_args.args[0], f'{BASE}/storage/v1/object/sign/other/p')
        storage.delete_private_objects(['p'], bucket='other')
        self.assertEqual(self.requests.delete.call_args.args[0], f'{BASE}/storage/v1/object/other')


class IsPrivateMediaTests(SimpleTestCase):
    def test_only_private_is_private(self):
        self.assertTrue(media.is_private_media({'media_bucket': 'private'}))
        for row in ({}, {'media_bucket': None}, {'media_bucket': ''}, {'media_bucket': 'public'}):
            with self.subTest(row=row):
                self.assertFalse(media.is_private_media(row))


@override_settings(REQUIRE_COPY_APPROVAL=False)
class MediaUrlsTests(_StoragePatched, TestCase):
    def test_private_row_is_signed_in_one_batch_request(self):
        self.sign_answers()
        video = _private_video()

        urls = media.media_urls(video)

        self.requests.post.assert_called_once()
        args, kwargs = self.requests.post.call_args
        self.assertEqual(args[0], f'{BASE}/storage/v1/object/sign/{PRIVATE_BUCKET}')
        self.assertEqual(kwargs['json'], {
            'expiresIn': 3600,
            'paths': [f'videos/{VIDEO_ID}/a.mp4', f'videos/{VIDEO_ID}/poster.jpg'],
        })
        self.assertEqual(urls, {
            'playback_url': _signed(f'videos/{VIDEO_ID}/a.mp4'),
            'thumbnail_url': _signed(f'videos/{VIDEO_ID}/poster.jpg'),
        })

    def test_private_row_without_a_poster_signs_only_the_video(self):
        self.sign_answers()
        video = _video(media_bucket='private', video_object_path='videos/x/a.mp4')

        urls = media.media_urls(video)

        self.assertEqual(self.requests.post.call_args.kwargs['json']['paths'], ['videos/x/a.mp4'])
        self.assertEqual(urls, {'playback_url': _signed('videos/x/a.mp4'), 'thumbnail_url': ''})

    def test_private_row_with_no_paths_makes_no_request(self):
        urls = media.media_urls(_video(media_bucket='private'))
        self.assertEqual(urls, {'playback_url': '', 'thumbnail_url': ''})
        self.requests.post.assert_not_called()

    def test_old_rows_keep_their_public_urls(self):
        values_row = {'id': VIDEO_ID, 'playback_url': f'{PUBLIC}/a.mp4', 'thumbnail_url': None}
        self.assertEqual(media.media_urls(values_row), {'playback_url': f'{PUBLIC}/a.mp4', 'thumbnail_url': ''})
        self.assertEqual(media.media_urls({'id': VIDEO_ID}), {'playback_url': '', 'thumbnail_url': ''})

        for index, bucket in enumerate(('', 'public')):
            with self.subTest(bucket=bucket):
                video = _video(
                    UUID(int=index + 1),
                    media_bucket=bucket,
                    playback_url=f'{PUBLIC}/{index}.mp4',
                    thumbnail_url=f'{PUBLIC}/{index}.jpg',
                    video_object_path='videos/ignored.mp4',
                )
                self.assertEqual(media.media_urls(video), {
                    'playback_url': f'{PUBLIC}/{index}.mp4',
                    'thumbnail_url': f'{PUBLIC}/{index}.jpg',
                })
        self.requests.post.assert_not_called()

    def test_none_thumbnail_on_an_instance_comes_back_empty(self):
        video = Video(id=VIDEO_ID, playback_url=f'{PUBLIC}/a.mp4', thumbnail_url=None)
        self.assertEqual(media.media_urls(video)['thumbnail_url'], '')
        self.requests.post.assert_not_called()

    def test_signing_failure_yields_empty_urls_and_a_warning(self):
        video = _private_video()
        with patch.object(storage, 'signed_object_urls', side_effect=RuntimeError('down')):
            with self.assertLogs('apps.videos.media', level='WARNING'):
                urls = media.media_urls(video)
        self.assertEqual(urls, {'playback_url': '', 'thumbnail_url': ''})

    def test_non_2xx_signing_answer_yields_empty_urls(self):
        self.sign_answers(status=500)
        with self.assertLogs('apps.videos.media', level='WARNING'):
            urls = media.media_urls(_private_video())
        self.assertEqual(urls, {'playback_url': '', 'thumbnail_url': ''})


@override_settings(REQUIRE_COPY_APPROVAL=False)
class MediaUrlsForManyTests(_StoragePatched, TestCase):
    def test_mixed_rows_sign_private_paths_in_one_request(self):
        self.sign_answers()
        private_a = _private_video(VIDEO_ID)
        private_b = _private_video(OTHER_ID)
        public_row = {'id': UUID(int=9), 'media_bucket': 'public',
                      'playback_url': f'{PUBLIC}/p.mp4', 'thumbnail_url': f'{PUBLIC}/p.jpg'}

        result = media.media_urls_for_many([private_a, public_row, private_b])

        self.requests.post.assert_called_once()
        self.assertEqual(self.requests.post.call_args.kwargs['json']['paths'], [
            f'videos/{VIDEO_ID}/a.mp4', f'videos/{VIDEO_ID}/poster.jpg',
            f'videos/{OTHER_ID}/a.mp4', f'videos/{OTHER_ID}/poster.jpg',
        ])
        self.assertEqual(set(result), {str(VIDEO_ID), str(OTHER_ID), str(UUID(int=9))})
        self.assertEqual(result[str(UUID(int=9))], {'playback_url': f'{PUBLIC}/p.mp4', 'thumbnail_url': f'{PUBLIC}/p.jpg'})
        self.assertEqual(result[str(OTHER_ID)], {
            'playback_url': _signed(f'videos/{OTHER_ID}/a.mp4'),
            'thumbnail_url': _signed(f'videos/{OTHER_ID}/poster.jpg'),
        })

    def test_values_dicts_are_accepted(self):
        self.sign_answers()
        _private_video()
        rows = list(Video.objects.values())
        result = media.media_urls_for_many(rows)
        self.assertEqual(result[str(VIDEO_ID)]['playback_url'], _signed(f'videos/{VIDEO_ID}/a.mp4'))

    def test_all_public_rows_make_no_request(self):
        rows = [{'id': UUID(int=1), 'playback_url': 'a'}, {'id': UUID(int=2), 'media_bucket': 'public'}]
        result = media.media_urls_for_many(rows)
        self.assertEqual(result, {
            str(UUID(int=1)): {'playback_url': 'a', 'thumbnail_url': ''},
            str(UUID(int=2)): {'playback_url': '', 'thumbnail_url': ''},
        })
        self.requests.post.assert_not_called()

    def test_signing_failure_empties_every_private_row(self):
        rows = [_private_video(VIDEO_ID), {'id': UUID(int=9), 'playback_url': 'p'}]
        with patch.object(storage, 'signed_object_urls', side_effect=RuntimeError('down')):
            with self.assertLogs('apps.videos.media', level='WARNING'):
                result = media.media_urls_for_many(rows)
        self.assertEqual(result[str(VIDEO_ID)], {'playback_url': '', 'thumbnail_url': ''})
        self.assertEqual(result[str(UUID(int=9))], {'playback_url': 'p', 'thumbnail_url': ''})


@override_settings(REQUIRE_COPY_APPROVAL=False)
class ToDictTests(_StoragePatched, TestCase):
    def test_private_media_is_signed_and_object_paths_stay_hidden(self):
        self.sign_answers()
        data = _private_video().to_dict()

        self.assertEqual(data['playback_url'], _signed(f'videos/{VIDEO_ID}/a.mp4'))
        self.assertEqual(data['thumbnail_url'], _signed(f'videos/{VIDEO_ID}/poster.jpg'))
        for key in ('media_bucket', 'video_object_path', 'poster_object_path'):
            self.assertNotIn(key, data)

    def test_public_media_returns_stored_urls_without_a_request(self):
        data = _video(playback_url=f'{PUBLIC}/a.mp4', thumbnail_url=f'{PUBLIC}/a.jpg').to_dict()
        self.assertEqual(data['playback_url'], f'{PUBLIC}/a.mp4')
        self.assertEqual(data['thumbnail_url'], f'{PUBLIC}/a.jpg')
        self.assertNotIn('media_bucket', data)
        self.requests.post.assert_not_called()


class CopyAndHashTests(_StoragePatched, SimpleTestCase):
    def test_copy_object_names_both_buckets_and_raises_on_refusal(self):
        self.requests.post.side_effect = None
        self.requests.post.return_value = _response(200)
        storage.copy_object('videos', 'a #1.mp4', PRIVATE_BUCKET, 'videos/a #1.mp4')
        call = self.requests.post.call_args
        self.assertEqual(call.args[0], f'{BASE}/storage/v1/object/copy')
        self.assertEqual(call.kwargs['json'], {
            'bucketId': 'videos', 'sourceKey': 'a #1.mp4',
            'destinationBucket': PRIVATE_BUCKET, 'destinationKey': 'videos/a #1.mp4'})
        self.requests.post.return_value = _response(409)
        with self.assertRaises(RuntimeError):
            storage.copy_object('videos', 'a', PRIVATE_BUCKET, 'b')

    def test_private_object_sha256_reads_in_pieces(self):
        response = self.requests.get.return_value.__enter__.return_value
        response.ok = True
        response.iter_content.return_value = [b'ab', b'c']
        self.assertEqual(
            storage.private_object_sha256('videos/a #1.mp4', bucket=PRIVATE_BUCKET),
            'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
        call = self.requests.get.call_args
        self.assertEqual(call.args[0], f'{BASE}/storage/v1/object/{PRIVATE_BUCKET}/videos/a%20%231.mp4')
        self.assertTrue(call.kwargs['stream'])
        response.ok = False
        with self.assertRaises(RuntimeError):
            storage.private_object_sha256('x', bucket=PRIVATE_BUCKET)
