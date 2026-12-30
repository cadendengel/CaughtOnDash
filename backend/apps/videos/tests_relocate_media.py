"""A video's files move between buckets when its visibility crosses public versus private.

relocate_media moves the video, then the poster, and saves the row only after
the video move succeeded. The owner PATCH uses it and answers 502 if it fails;
only a visitor's copy ever moves to the public bucket (see tests_visitor_copies).
move_private_media applies it to rows saved before the private bucket existed.
apps.storage.move_object and the signing call are mocked throughout.
"""

import json
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from apps import storage
from apps.videos.media import relocate_media
from apps.videos.models import Video
from apps.videos.views import video_update_delete_view

OWNER = 'user_owner'
BASE = 'https://x.supabase.co'
PRIVATE_BUCKET = 'private-videos'
FAILED_DETAIL = 'Could not move the video files; visibility was not changed.'


def _public_url(path, bucket='videos', base=BASE):
    return f'{base}/storage/v1/object/public/{bucket}/{path}'


class _StoragePatched:
    def setUp(self):
        super().setUp()
        for name, value in (('SUPABASE_URL', BASE), ('SUPABASE_BUCKET', 'videos'),
                            ('SUPABASE_PRIVATE_VIDEO_BUCKET', PRIVATE_BUCKET)):
            patcher = mock.patch.object(storage, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        move = mock.patch.object(storage, 'move_object')
        self.move = move.start()
        self.addCleanup(move.stop)
        sign = mock.patch.object(storage, 'signed_object_urls', return_value={})
        sign.start()
        self.addCleanup(sign.stop)

    def public_video(self, visibility='public', **overrides):
        fields = dict(owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility=visibility)
        fields.update(overrides)
        video = Video.objects.create(**fields)
        if 'playback_url' not in overrides:
            video.playback_url = _public_url(f'{video.id}/a.mp4')
            video.thumbnail_url = _public_url(f'{video.id}/poster.jpg')
            video.save(update_fields=['playback_url', 'thumbnail_url'])
        return video

    def private_video(self, visibility='private'):
        """A video whose copy for visitors is in the private bucket."""
        video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility=visibility,
            media_bucket='private', original_object_path='videos/original.mp4', copy_status='ready')
        video.video_object_path = f'videos/{video.id}/a.mp4'
        video.poster_object_path = f'videos/{video.id}/poster.jpg'
        video.save(update_fields=['video_object_path', 'poster_object_path'])
        return video

    def patch(self, video, payload):
        request = RequestFactory().patch(
            f'/api/videos/{video.id}/manage/', data=json.dumps(payload),
            content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)
        return video_update_delete_view(request, video.id)


@override_settings(REQUIRE_COPY_APPROVAL=False)
class OwnerPatchMovesFilesTests(_StoragePatched, TestCase):
    def test_making_a_public_video_private_moves_its_files(self):
        video = self.public_video()
        response = self.patch(video, {'visibility': 'private'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.move.call_args_list, [
            mock.call('videos', f'{video.id}/a.mp4', PRIVATE_BUCKET, f'videos/{video.id}/a.mp4'),
            mock.call('videos', f'{video.id}/poster.jpg', PRIVATE_BUCKET, f'videos/{video.id}/poster.jpg'),
        ])
        video.refresh_from_db()
        self.assertEqual(video.visibility, 'private')
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(video.original_object_path, f'videos/{video.id}/a.mp4')
        self.assertEqual(video.original_poster_path, f'videos/{video.id}/poster.jpg')
        self.assertEqual(video.playback_url, '')
        self.assertEqual(video.thumbnail_url, '')

    def test_making_a_public_video_unlisted_moves_its_files(self):
        video = self.public_video()
        self.assertEqual(self.patch(video, {'visibility': 'unlisted'}).status_code, 200)
        video.refresh_from_db()
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(self.move.call_count, 2)

    def test_stored_public_paths_are_used_before_the_urls(self):
        video = self.public_video()
        video.video_object_path = f'{video.id}/stored.mp4'
        video.poster_object_path = f'{video.id}/stored.jpg'
        video.save()
        self.patch(video, {'visibility': 'private'})
        self.assertEqual(self.move.call_args_list[0], mock.call(
            'videos', f'{video.id}/stored.mp4', PRIVATE_BUCKET, f'videos/{video.id}/stored.mp4'))
        video.refresh_from_db()
        self.assertEqual(video.original_object_path, f'videos/{video.id}/stored.mp4')

    def test_paths_read_from_urls_keep_hash_question_mark_and_percent_codes(self):
        # public_object_url writes the object path raw, so the URL text after the
        # bucket marker is the stored key, not something to percent-decode.
        for name in ('My clip #2.mp4', 'what?.mp4', 'a%20b.mp4', 'plain name.mp4'):
            with self.subTest(name=name):
                self.move.reset_mock()
                video = self.public_video(playback_url='x')
                video.playback_url = _public_url(f'{video.id}/{name}')
                video.thumbnail_url = _public_url(f'{video.id}/{name}.jpg')
                video.save(update_fields=['playback_url', 'thumbnail_url'])

                self.assertEqual(self.patch(video, {'visibility': 'private'}).status_code, 200)
                self.assertEqual(self.move.call_args_list, [
                    mock.call('videos', f'{video.id}/{name}', PRIVATE_BUCKET, f'videos/{video.id}/{name}'),
                    mock.call('videos', f'{video.id}/{name}.jpg', PRIVATE_BUCKET,
                              f'videos/{video.id}/{name}.jpg'),
                ])
                video.refresh_from_db()
                self.assertEqual(video.original_object_path, f'videos/{video.id}/{name}')
                self.assertEqual(video.original_poster_path, f'videos/{video.id}/{name}.jpg')

    def test_making_a_private_video_public_moves_it_back(self):
        video = self.private_video()
        response = self.patch(video, {'visibility': 'public'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.move.call_args_list, [
            mock.call(PRIVATE_BUCKET, f'videos/{video.id}/a.mp4', 'videos', f'{video.id}/a.mp4'),
            mock.call(PRIVATE_BUCKET, f'videos/{video.id}/poster.jpg', 'videos', f'{video.id}/poster.jpg'),
        ])
        video.refresh_from_db()
        self.assertEqual(video.visibility, 'public')
        self.assertEqual(video.media_bucket, 'public')
        self.assertEqual(video.video_object_path, f'{video.id}/a.mp4')
        self.assertEqual(video.playback_url, storage.public_object_url('videos', f'{video.id}/a.mp4'))
        self.assertEqual(video.thumbnail_url, storage.public_object_url('videos', f'{video.id}/poster.jpg'))
        self.assertEqual(json.loads(response.content)['video']['playback_url'], video.playback_url)

    def test_a_failed_video_move_changes_nothing(self):
        for start, target in (('public', 'private'), ('private', 'public')):
            with self.subTest(start=start):
                video = self.public_video() if start == 'public' else self.private_video()
                before = Video.objects.values().get(id=video.id)
                self.move.reset_mock()
                self.move.side_effect = RuntimeError('storage down')

                response = self.patch(video, {'visibility': target, 'title': 'New title'})

                self.assertEqual(response.status_code, 502)
                self.assertEqual(json.loads(response.content), {'detail': FAILED_DETAIL})
                self.assertEqual(self.move.call_count, 1)
                self.assertEqual(Video.objects.values().get(id=video.id), before)
                self.move.side_effect = None

    def test_a_public_url_longer_than_its_column_moves_nothing(self):
        # A private upload stores no URL, so its file name can be long; once
        # public, the URL must still fit playback_url / thumbnail_url, which
        # PostgreSQL enforces and SQLite does not.
        url_limit = Video._meta.get_field('playback_url').max_length
        self.assertEqual(url_limit, Video._meta.get_field('thumbnail_url').max_length)
        for which in ('video', 'poster'):
            with self.subTest(long=which):
                video = self.private_video()
                prefix_len = len(storage.public_object_url('videos', f'{video.id}/'))
                long_name = 'n' * (url_limit - prefix_len + 1 - len('.mp4')) + '.mp4'
                self.assertEqual(len(storage.public_object_url('videos', f'{video.id}/{long_name}')),
                                 url_limit + 1)
                field = 'video_object_path' if which == 'video' else 'poster_object_path'
                setattr(video, field, f'videos/{video.id}/{long_name}')
                video.save(update_fields=[field])
                before = Video.objects.values().get(id=video.id)
                self.move.reset_mock()

                response = self.patch(video, {'visibility': 'public'})

                self.assertEqual(response.status_code, 502)
                self.assertEqual(json.loads(response.content), {'detail': FAILED_DETAIL})
                self.move.assert_not_called()
                self.assertEqual(Video.objects.values().get(id=video.id), before)

    def test_a_public_url_exactly_at_its_column_limit_moves(self):
        url_limit = Video._meta.get_field('playback_url').max_length
        video = self.private_video()
        prefix_len = len(storage.public_object_url('videos', f'{video.id}/'))
        name = 'n' * (url_limit - prefix_len - len('.mp4')) + '.mp4'
        video.video_object_path = f'videos/{video.id}/{name}'
        video.save(update_fields=['video_object_path'])

        response = self.patch(video, {'visibility': 'public'})

        self.assertEqual(response.status_code, 200)
        video.refresh_from_db()
        self.assertEqual(len(video.playback_url), url_limit)
        self.assertEqual(video.media_bucket, 'public')

    def test_a_failed_poster_move_keeps_the_video_move(self):
        video = self.public_video()
        self.move.side_effect = [None, RuntimeError('poster gone')]
        with self.assertLogs('apps.videos.media', level='WARNING'):
            response = self.patch(video, {'visibility': 'private'})

        self.assertEqual(response.status_code, 200)
        video.refresh_from_db()
        self.assertEqual(video.media_bucket, 'private')
        self.assertEqual(video.original_object_path, f'videos/{video.id}/a.mp4')
        self.assertEqual(video.original_poster_path, '')
        self.assertEqual(video.thumbnail_url, '')

    def test_changes_that_do_not_cross_make_no_storage_call(self):
        cases = (
            (self.private_video, {'visibility': 'unlisted'}),
            (lambda: self.private_video('unlisted'), {'visibility': 'private'}),
            (self.private_video, {'visibility': 'private'}),
            (self.public_video, {'visibility': 'public'}),
            (self.public_video, {'title': 'Only the title'}),
        )
        for make, payload in cases:
            with self.subTest(payload=payload):
                video = make()
                before = Video.objects.values('media_bucket', 'video_object_path', 'playback_url').get(id=video.id)
                self.assertEqual(self.patch(video, payload).status_code, 200)
                self.assertEqual(
                    Video.objects.values('media_bucket', 'video_object_path', 'playback_url').get(id=video.id),
                    before)
        self.move.assert_not_called()

    def test_a_video_without_a_file_only_changes_its_flag(self):
        video = self.public_video(status='pending', playback_url='', thumbnail_url='')
        self.assertEqual(self.patch(video, {'visibility': 'private'}).status_code, 200)
        video.refresh_from_db()
        self.assertEqual((video.visibility, video.media_bucket), ('private', 'private'))

        self.assertEqual(self.patch(video, {'visibility': 'public'}).status_code, 200)
        video.refresh_from_db()
        self.assertEqual((video.visibility, video.media_bucket), ('public', 'public'))
        self.move.assert_not_called()

    def test_a_url_outside_this_projects_public_bucket_is_left_unmoved(self):
        for url in (_public_url('a.mp4', base='https://other.supabase.co'),
                    _public_url('a.mp4', bucket='other-bucket'),
                    'https://cdn.example.com/a.mp4'):
            with self.subTest(url=url):
                video = self.public_video(playback_url=url)
                with self.assertLogs('apps.videos.media', level='WARNING'):
                    relocate_media(video, to_private=True)
                video.refresh_from_db()
                self.assertEqual((video.media_bucket, video.playback_url), ('public', url))
        self.move.assert_not_called()

    def test_a_pre_private_bucket_private_video_made_public_moves_its_original_away(self):
        video = self.public_video(visibility='private')
        self.assertEqual(self.patch(video, {'visibility': 'public'}).status_code, 200)
        self.assertEqual(self.move.call_args_list[0], mock.call(
            'videos', f'{video.id}/a.mp4', PRIVATE_BUCKET, f'videos/{video.id}/a.mp4'))
        video.refresh_from_db()
        self.assertEqual((video.media_bucket, video.playback_url, video.copy_status), ('public', '', 'pending'))


@override_settings(REQUIRE_COPY_APPROVAL=False)
class MovePrivateMediaCommandTests(_StoragePatched, TestCase):
    def setUp(self):
        super().setUp()
        self.private = self.public_video(visibility='private')
        self.unlisted = self.public_video(visibility='unlisted')
        self.public = self.public_video()
        self.already = self.private_video()

    def run_command(self, *args):
        out = StringIO()
        call_command('move_private_media', *args, stdout=out)
        return out.getvalue()

    def test_the_command_is_a_dry_run_by_default(self):
        out = self.run_command()

        self.assertIn(str(self.private.id), out)
        self.assertIn(str(self.unlisted.id), out)
        self.assertNotIn(str(self.public.id), out)
        self.assertNotIn(str(self.already.id), out)
        self.assertIn('2 video(s) would be moved (dry run).', out)
        self.move.assert_not_called()
        self.assertEqual(Video.objects.filter(media_bucket='private').count(), 1)

    def test_apply_moves_both_and_leaves_the_public_one_alone(self):
        out = self.run_command('--apply')

        self.assertEqual(self.move.call_count, 4)
        for video in (self.private, self.unlisted):
            video.refresh_from_db()
            self.assertEqual(video.media_bucket, 'private')
            self.assertEqual(video.playback_url, '')
        public_url = self.public.playback_url
        self.public.refresh_from_db()
        self.assertEqual((self.public.media_bucket, self.public.playback_url), ('public', public_url))
        self.assertIn('2 video(s): 2 moved, 0 failed, 0 skipped.', out)

    @override_settings(REQUIRE_COPY_APPROVAL=True)
    def test_while_approval_is_required_unapproved_public_videos_move_too(self):
        approved = self.public_video(
            original_object_path='videos/original.mp4', copy_approved_at=timezone.now())
        no_file = self.public_video(status='pending', playback_url='')
        out = self.run_command('--apply')

        self.assertIn(f'{self.public.id} public: moved', out)
        self.assertNotIn(str(approved.id), out)
        self.assertNotIn(str(no_file.id), out)
        self.assertIn('3 video(s): 3 moved, 0 failed, 0 skipped.', out)

    def test_soft_deleted_rows_are_included(self):
        Video.objects.filter(id=self.private.id).update(deleted_at=timezone.now(), status='deleted')
        self.assertIn(str(self.private.id), self.run_command())

    def test_the_command_survives_a_failing_video(self):
        first, second = (self.private, self.unlisted)
        failing_src = f'{first.id}/a.mp4'

        def move(src_bucket, src, dest_bucket, dest):
            if src == failing_src:
                raise RuntimeError('storage down')

        self.move.side_effect = move
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command('move_private_media', '--apply', stdout=out)

        self.assertIn(f'{first.id} private: FAILED', out.getvalue())
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.media_bucket, 'public')
        self.assertNotEqual(first.playback_url, '')
        self.assertEqual(second.media_bucket, 'private')
        self.assertIn('2 video(s): 1 moved, 1 failed, 0 skipped.', out.getvalue())

    def test_a_row_outside_this_project_is_skipped_not_failed(self):
        Video.objects.filter(id=self.unlisted.id).update(playback_url='https://cdn.example.com/a.mp4')
        with self.assertLogs('apps.videos.media', level='WARNING'):
            out = self.run_command('--apply')
        self.assertIn(f"{self.unlisted.id} unlisted: skipped (not in this project's public bucket)", out)
        self.assertIn('2 video(s): 1 moved, 0 failed, 1 skipped.', out)
