"""With REQUIRE_COPY_APPROVAL on, visitors get nothing of a clip until its owner approved the copy.

tests_visitor_copies covers the site with the setting off and stays as it is;
its storage in memory is used here too.
"""

import json
from unittest import mock

from django.db import connection
from django.test import override_settings
from django.utils import timezone

from apps import storage
from apps.videos import tests_visitor_copies as base
from apps.videos.consumers import publish_analysis_state
from apps.videos.media import is_preparing, media_urls, relocate_media, visitors_may_play
from apps.videos.models import BlurAreas, Video

OWNER, ADMIN, STRANGER = base.OWNER, base.ADMIN, base.STRANGER
PUBLIC, PRIVATE = base.PUBLIC, base.PRIVATE


class ReviewTestCase(base.CopyTestCase):
    def switch(self, on: bool):
        """The setting for the rest of the test."""
        patcher = override_settings(REQUIRE_COPY_APPROVAL=on)
        patcher.enable()
        self.addCleanup(patcher.disable)

    def live_thumbnail(self, video):
        """The still that the live updates send to everyone."""
        layer = mock.Mock(group_send=mock.AsyncMock())
        with mock.patch('apps.videos.consumers.get_channel_layer', return_value=layer):
            publish_analysis_state(video)
        return layer.group_send.call_args.args[1]['payload']['thumbnail_url']

    def assert_hidden(self, video):
        """No visitor gets a video or a still, wherever the clip is shown."""
        for user in (None, STRANGER):
            for where, answer in self.visitor_answers(video, user).items():
                self.assertEqual((answer['playback_url'], answer['thumbnail_url']), ('', ''), where)
                self.assertTrue(answer['preparing'], where)
                for path in (video.video_object_path, video.original_object_path):
                    self.assertFalse(path and path in json.dumps(answer), where)
        if video.visibility == 'public':
            for where in ('feed', 'search'):  # these treat the owner as a visitor
                self.assertEqual(self.visitor_answers(video, OWNER)[where]['playback_url'], '')
            self.assertIsNone(self.live_thumbnail(video))

    def assert_shown(self, video):
        for where, answer in self.visitor_answers(video).items():
            self.assertIn('/copy-', answer['playback_url'], where)
            self.assertIn('/copy-', answer['thumbnail_url'], where)
            self.assertFalse(answer['preparing'], where)


class StoredDataTests(ReviewTestCase):
    def test_a_row_saved_by_the_previous_release_counts_as_not_approved(self):
        """After a rollback the old code inserts rows without naming the new columns."""
        video = Video.objects.create(owner_clerk_user_id=OWNER)
        columns = [field.column for field in Video._meta.concrete_fields
                   if field.name not in ('id', 'blur_version', 'copy_approved_at')]
        names = ', '.join(columns)
        with connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO videos_video (id, {names}) SELECT %s, {names} FROM videos_video", ['0' * 32])
        row = Video.objects.exclude(id=video.id).get()
        self.assertEqual((row.blur_version, row.copy_approved_at), (0, None))
        self.assertFalse(BlurAreas.objects.filter(video=row).exists())


class VisitorRuleTests(ReviewTestCase):
    def test_clips_from_before_the_switch_are_hidden_and_play_for_owner_and_admin(self):
        def old_public():
            return self.old_video()

        def old_unlisted():
            return self.old_video('unlisted', PRIVATE, evidence=False)

        def old_without_a_bucket():
            video = self.old_video()
            Video.objects.filter(id=video.id).update(media_bucket='')
            return video

        def elsewhere():
            return Video.objects.create(
                owner_clerk_user_id=OWNER, title='Highway', status='ready',
                playback_url='https://cdn.example.com/a.mp4', thumbnail_url='https://cdn.example.com/a.jpg')

        def published_copy():
            video = self.upload()
            self.make_copy(video)
            return video

        for state in (old_public, old_unlisted, old_without_a_bucket, elsewhere, published_copy):
            with self.subTest(state.__name__):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = state()
                video.refresh_from_db()
                self.switch(True)
                self.assert_hidden(video)
                for user in (OWNER, ADMIN):
                    self.assertTrue(self.detail(video, user)['playback_url'])
                self.switch(False)
                self.assertTrue(self.detail(video)['playback_url'])
                self.assertFalse(self.detail(video)['preparing'])

    def test_a_dict_row_without_the_new_fields_counts_as_not_approved(self):
        row = {'id': 1, 'visibility': 'public', 'playback_url': 'https://x/a.mp4', 'thumbnail_url': 'https://x/a.jpg'}
        self.assertEqual(media_urls(row)['playback_url'], 'https://x/a.mp4')
        self.assertFalse(is_preparing(row))
        self.switch(True)
        self.assertEqual(media_urls(row), {'playback_url': '', 'thumbnail_url': ''})
        self.assertEqual(media_urls(row, original=True)['playback_url'], 'https://x/a.mp4')
        self.assertFalse(visitors_may_play(row))
        self.assertTrue(is_preparing(row))

    def test_an_approval_without_an_original_does_not_publish_an_old_upload(self):
        video = self.old_video()
        Video.objects.filter(id=video.id).update(copy_approved_at=timezone.now())
        self.switch(True)
        self.assert_hidden(video)

    def test_a_clip_without_any_file_is_not_said_to_be_preparing(self):
        self.switch(True)
        self.assertFalse(is_preparing(Video(visibility='public')))

    def test_relocate_refuses_to_publish_an_unapproved_copy(self):
        video = self.upload('unlisted')
        self.make_copy(video)
        self.switch(True)
        with self.assertRaises(ValueError):
            relocate_media(video, to_private=False)
        self.assertEqual(self.storage.paths(PUBLIC), [])


class DraftTests(ReviewTestCase):
    def setUp(self):
        super().setUp()
        self.switch(True)

    def test_a_finished_copy_stays_private_and_hidden(self):
        for visibility in ('public', 'unlisted'):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.upload(visibility)
                self.assert_hidden(video)
                self.make_copy(video)

                self.assertEqual((video.copy_status, video.copy_approved_at), ('ready', None))
                self.assert_hidden(video)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertEqual(self.storage.files[PRIVATE, video.video_object_path], base.COPY)
                self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], base.ORIGINAL)
                for user in (OWNER, ADMIN):
                    self.assertIn(video.original_object_path, self.detail(video, user)['playback_url'])

    def test_a_draft_stays_private_through_every_change_of_visibility(self):
        video = self.upload()
        self.make_copy(video)
        for visibility in ('unlisted', 'private', 'public', 'private', 'unlisted', 'public'):
            with self.subTest(visibility):
                self.assertEqual(self.set_visibility(video, visibility).status_code, 200)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertTrue(video.video_object_path)
                if visibility != 'private':
                    self.assert_hidden(video)

    def test_an_old_clip_gets_a_private_draft_and_loses_its_public_files(self):
        for args in (('public', PUBLIC), ('unlisted', PRIVATE)):
            with self.subTest(args):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.old_video(*args)
                base.visitor_copies.queue_old_video(video)
                self.make_copy(video)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertEqual(self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'], base.ORIGINAL)
                self.assert_hidden(video)

    def test_a_new_copy_never_inherits_an_approval(self):
        video = self.upload()
        Video.objects.filter(id=video.id).update(copy_approved_at=timezone.now())
        self.make_copy(video)
        self.assertIsNone(video.copy_approved_at)
        self.assert_hidden(video)
        self.assertEqual(self.storage.paths(PUBLIC), [])

    def test_switched_on_while_a_copy_is_stored(self):
        self.switch(False)
        video = self.upload()
        self.claim()
        real = self.storage.upload_bytes_to_supabase

        def upload_then_switch(path, data, content_type=None):
            self.switch(True)
            return real(path, data, content_type)

        with mock.patch.object(storage, 'upload_bytes_to_supabase', upload_then_switch):
            self.assertEqual(self.send(video).status_code, 409)
        self.assertEqual(self.storage.paths(PUBLIC), [])
        self.assert_hidden(video)
