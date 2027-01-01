"""With REQUIRE_COPY_APPROVAL on, visitors get nothing of a clip until its owner approved the copy.

tests_visitor_copies covers the site with the setting off and stays as it is;
its storage in memory is used here too.
"""

import json
from pathlib import Path
from unittest import mock

from django.conf import settings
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


AREA = {'start': 0.0, 'end': 1.5, 'box': [10.0, 20.0, 110.5, 80.0], 'kind': 'plate'}
FRAME = {'width': 1920, 'height': 1080}


class OwnerTestCase(ReviewTestCase):
    """What the clip's owner asks for, with the setting on."""

    def setUp(self):
        super().setUp()
        self.switch(True)

    def call(self, method, video, path='', user=OWNER, body=None):
        headers = {'HTTP_X_CLERK_USER_ID': user} if user else {}
        data = {} if method == 'get' else {
            'data': body if isinstance(body, str) else json.dumps(body), 'content_type': 'application/json'}
        response = getattr(self.client, method)(f'/api/videos/{video.id}/copy-review/{path}', **data, **headers)
        video.refresh_from_db()
        return response

    def review(self, video):
        response = self.call('get', video)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['copy_review']

    def change(self, video, areas=(AREA,), version=None, user=OWNER, **fields):
        body = {'version': video.blur_version if version is None else version, **FRAME, 'areas': list(areas)}
        return self.call('put', video, user=user, body={**body, **fields})

    def waiting(self, user=OWNER):
        response = self.get('/api/videos/waiting-for-check/', user)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['videos']

    def approve(self, video, copy_id=None, user=OWNER):
        return self.call('post', video, 'approve/', user, {'copy_id': copy_id or self.review(video)['copy_id']})

    def draft(self, visibility='public'):
        video = self.upload(visibility)
        self.make_copy(video)
        return video

    def approved(self, visibility='public'):
        video = self.draft(visibility)
        self.assertEqual(self.approve(video).status_code, 200)
        return video

    def assert_original_untouched(self, video):
        self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], base.ORIGINAL)
        for user, status in ((OWNER, 200), (ADMIN, 200), (STRANGER, 404), (None, 404)):
            self.assertEqual(self.get(f'/api/videos/{video.id}/original/', user).status_code, status)


class ReadTests(OwnerTestCase):
    def test_each_state(self):
        video = self.upload('private')
        self.assertEqual(self.review(video), {
            'state': 'none', 'version': video.blur_version, 'copy_id': '', 'width': None, 'height': None,
            'areas': None, 'approved_at': None, 'playback_url': '', 'thumbnail_url': ''})
        self.set_visibility(video, 'public')
        self.assertEqual(self.review(video)['state'], 'preparing')
        self.make_copy(video)
        response = self.call('get', video)
        self.assertEqual(response['Cache-Control'], 'no-store')
        answer = response.json()['copy_review']
        self.assertEqual(answer['state'], 'to_approve')
        self.assertEqual(len(answer['copy_id']), 32)
        self.assertEqual(answer['playback_url'], f'{base.BASE}/signed/{PRIVATE}/{video.video_object_path}')
        self.assertEqual(answer['thumbnail_url'], f'{base.BASE}/signed/{PRIVATE}/{video.poster_object_path}')
        self.approve(video)
        after = self.review(video)
        self.assertEqual((after['state'], after['copy_id']), ('approved', answer['copy_id']))
        self.assertTrue(after['approved_at'])
        self.assertIn('/public/', after['playback_url'])

    def test_a_failed_copy_and_an_old_clip(self):
        video = self.upload()
        Video.objects.filter(id=video.id).update(copy_status='failed')
        self.assertEqual(self.review(video)['state'], 'failed')
        old = self.old_video('unlisted', PRIVATE)
        answer = self.review(old)
        self.assertEqual((answer['state'], answer['playback_url'], answer['copy_id']), ('none', '', ''))

    def test_a_copy_published_before_the_switch_is_not_a_draft_until_it_is_private(self):
        self.switch(False)
        video = self.draft()
        self.switch(True)
        answer = self.review(video)
        self.assertEqual((answer['state'], answer['playback_url'], answer['copy_id']), ('preparing', '', ''))
        self.assertEqual(self.approve(video, base.visitor_copies.copy_id(video)).status_code, 409)
        self.assert_hidden(video)
        relocate_media(video, to_private=True)
        self.assertEqual(self.review(video)['state'], 'to_approve')
        self.assertEqual(self.approve(video).status_code, 200)
        self.assert_shown(video)

    def test_a_draft_that_cannot_be_signed_answers_502(self):
        video = self.draft()
        self.storage.refuse = {'sign'}
        self.assertEqual(self.call('get', video).status_code, 502)

    def test_nobody_but_the_owner_and_nothing_while_the_setting_is_off(self):
        video = self.draft()
        copy_id = self.review(video)['copy_id']
        before = Video.objects.values().get(id=video.id)

        def all_refused(user):
            for response in (self.call('get', video, user=user), self.change(video, user=user),
                             self.approve(video, copy_id, user)):
                self.assertEqual((response.status_code, response.json()), (404, {'detail': 'Video not found.'}))

        for user in (ADMIN, STRANGER, None):
            with self.subTest(user):
                all_refused(user)
        # A body cannot say who is asking.
        response = self.call('post', video, 'approve/', None, {'copy_id': copy_id, 'clerk_user_id': OWNER})
        self.assertEqual(response.status_code, 404)
        self.switch(False)
        all_refused(OWNER)
        self.switch(True)
        self.assertEqual(Video.objects.values().get(id=video.id), before)
        for gone in ({'deleted_at': timezone.now()}, {'deleted_at': None, 'status': 'pending'}):
            Video.objects.filter(id=video.id).update(**gone)
            all_refused(OWNER)

    def test_only_the_owner_is_told_that_there_is_a_copy_to_check(self):
        video = self.upload()
        self.assertIs(self.detail(video, OWNER)['can_review_copy'], True)  # being made
        self.make_copy(video)
        self.assertIs(self.detail(video, OWNER)['can_review_copy'], True)
        self.approve(video)
        self.assertIs(self.detail(video, OWNER)['can_review_copy'], True)
        for user in (ADMIN, STRANGER, None):
            self.assertNotIn('can_review_copy', self.detail(video, user), user)
        self.switch(False)
        for user in (OWNER, ADMIN, STRANGER, None):
            self.assertNotIn('can_review_copy', self.detail(video, user), user)
        self.switch(True)
        self.assertIs(self.detail(self.upload('private'), OWNER)['can_review_copy'], False)
        failed = self.upload()
        Video.objects.filter(id=failed.id).update(copy_status='failed')
        self.assertIs(self.detail(failed, OWNER)['can_review_copy'], True)

    def test_other_methods_are_refused(self):
        video = self.draft()
        self.assertEqual(self.call('post', video, body={}).status_code, 405)
        self.assertEqual(self.call('get', video, 'approve/').status_code, 405)


class ApproveTests(OwnerTestCase):
    def test_visitors_get_the_approved_copy(self):
        for visibility in ('public', 'unlisted'):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.draft(visibility)
                status = (video.approval_status, video.approval_decided_at)
                self.assertEqual(self.approve(video).json()['copy_review']['state'], 'approved')
                self.assert_shown(video)
                self.assertEqual(len(self.storage.paths(PUBLIC)), 2 if visibility == 'public' else 0)
                self.assert_only_copies_are_public()
                self.assertIn('/copy-', self.detail(video, OWNER)['playback_url'])
                self.assert_original_untouched(video)
                self.assertEqual((video.approval_status, video.approval_decided_at), status)
                if visibility == 'public':
                    self.assertIn('/copy-', self.live_thumbnail(video))

    def test_approving_the_same_copy_again_changes_nothing(self):
        video = self.approved()
        approved_at = video.copy_approved_at
        self.assertEqual(self.approve(video).status_code, 200)
        self.assertEqual(video.copy_approved_at, approved_at)

    def test_only_the_copy_the_owner_saw_can_be_approved(self):
        video = self.draft()
        seen = self.review(video)['copy_id']
        self.change(video)
        self.assertEqual(self.approve(video, seen).status_code, 409)  # nothing there yet
        self.claim()
        self.assertEqual(self.send(video, areas_version=video.blur_version).status_code, 200)
        self.assertNotEqual(self.review(video)['copy_id'], seen)
        self.assertEqual(self.approve(video, seen).status_code, 409)
        self.assertIsNone(video.copy_approved_at)
        self.assert_hidden(video)
        self.assertEqual(self.storage.paths(PUBLIC), [])

    def test_an_old_clip_has_nothing_to_approve(self):
        video = self.old_video('unlisted', PRIVATE)
        path = f'videos/{video.id}/copy-{"a" * 32}.mp4'  # even with a name like a copy's
        Video.objects.filter(id=video.id).update(video_object_path=path)
        self.assertEqual(self.approve(video, 'a' * 32).status_code, 409)
        self.assert_hidden(video)

    def test_a_storage_failure_saves_nothing(self):
        video = self.draft()
        self.storage.refuse = {'move'}
        self.assertEqual(self.approve(video).status_code, 502)
        self.assertIsNone(video.copy_approved_at)
        self.assert_hidden(video)
        self.storage.refuse = set()
        self.assertEqual(self.approve(video).status_code, 200)
        self.assert_shown(video)

    def test_an_approval_that_cannot_be_signed_afterwards_is_still_reported(self):
        video = self.draft('unlisted')
        copy_id = self.review(video)['copy_id']
        self.storage.refuse = {'sign'}
        response = self.approve(video, copy_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['copy_review']['state'], 'approved')

    def test_a_bad_body_is_refused(self):
        video = self.draft()
        for body in ('{', '[]', {}, {'copy_id': ''}, {'copy_id': 5}, {'copy_id': None}):
            with self.subTest(body):
                self.assertEqual(self.call('post', video, 'approve/', OWNER, body).status_code, 400)
        self.assertIsNone(video.copy_approved_at)

    def test_the_approval_stays_when_only_the_visibility_changes(self):
        video = self.approved()
        for visibility in ('private', 'public', 'unlisted', 'public'):
            self.assertEqual(self.set_visibility(video, visibility).status_code, 200)
            self.assertTrue(video.copy_approved_at)
            self.assertEqual(len(self.storage.paths(PUBLIC)), 2 if visibility == 'public' else 0)
            if visibility != 'private':
                self.assert_shown(video)

    def test_a_draft_approved_while_private_is_published_with_the_visibility(self):
        video = self.draft()
        self.set_visibility(video, 'private')
        self.assertEqual(self.approve(video).status_code, 200)
        self.assertEqual(self.storage.paths(PUBLIC), [])
        self.set_visibility(video, 'public')
        self.assert_shown(video)


class ChangeAreasTests(OwnerTestCase):
    def test_new_areas_withdraw_the_approval_and_ask_for_a_new_copy(self):
        for visibility in ('public', 'unlisted'):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.approved(visibility)
                version = video.blur_version

                answer = self.change(video).json()['copy_review']

                self.assertEqual((answer['state'], answer['version']), ('preparing', version + 1))
                self.assertEqual((answer['width'], answer['height'], answer['areas']), (1920, 1080, [AREA]))
                self.assertEqual((video.copy_status, video.copy_approved_at), ('pending', None))
                self.assert_hidden(video)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertEqual(self.storage.paths(PRIVATE), sorted(
                    [video.original_object_path, video.original_poster_path]))
                self.assert_original_untouched(video)
                self.assertIsNotNone(self.claim())

    def test_the_same_areas_again_keep_the_approval(self):
        video = self.draft()
        self.change(video)
        self.claim()
        self.send(video, areas_version=video.blur_version)
        self.approve(video)
        version = video.blur_version
        self.assertEqual(self.change(video, [{**AREA, 'note': 'dropped'}]).status_code, 200)
        self.assertEqual(video.blur_version, version)
        self.assert_shown(video)

    def test_an_old_page_cannot_undo_a_newer_change(self):
        video = self.draft()
        old = video.blur_version
        self.change(video)
        self.assertEqual(self.change(video, [], version=old).status_code, 409)
        self.assertEqual(self.review(video)['areas'], [AREA])

    def test_no_areas_is_not_the_same_as_an_empty_list(self):
        video = self.draft()
        self.assertIsNone(self.review(video)['areas'])
        self.assertEqual(self.change(video, []).json()['copy_review']['areas'], [])
        self.assertEqual(video.copy_status, 'pending')

    def test_a_private_clip_keeps_the_areas_and_gets_its_copy_once_it_is_shown(self):
        video = self.upload('private')
        self.assertEqual(self.change(video).json()['copy_review']['state'], 'none')
        self.assertEqual(video.copy_status, '')
        self.set_visibility(video, 'public')
        self.assertEqual(video.copy_status, 'pending')
        self.assertEqual(self.review(video)['areas'], [AREA])

    def test_the_file_of_an_old_clip_stays(self):
        for args in (('public', PUBLIC), ('unlisted', PRIVATE), ('private', PRIVATE)):
            with self.subTest(args):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.old_video(*args)
                files = dict(self.storage.files)
                fields = ('playback_url', 'thumbnail_url', 'video_object_path', 'poster_object_path', 'media_bucket')
                before = Video.objects.values(*fields).get()
                self.assertEqual(self.change(video).status_code, 200)
                self.assertEqual(self.storage.files, files)
                self.assertEqual(Video.objects.values(*fields).get(), before)
                self.assertEqual(video.copy_status, '' if args[0] == 'private' else 'pending')
                self.assertTrue(self.detail(video, OWNER)['playback_url'])

    def test_a_file_outside_our_storage_is_refused(self):
        video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Highway', status='ready', playback_url='https://cdn.example.com/a.mp4')
        self.assertEqual(self.change(video).status_code, 409)
        self.assertFalse(BlurAreas.objects.exists())

    def test_public_files_that_cannot_be_deleted_are_removed_later(self):
        video = self.approved()
        paths = self.storage.paths(PUBLIC)
        self.storage.refuse = {'delete'}
        self.assertEqual(self.change(video).status_code, 200)
        self.assertEqual(sorted(video.replaced_public_paths), paths)
        self.assert_hidden(video)
        self.storage.refuse = set()
        base.call_command('queue_visitor_copies', '--apply', stdout=base.StringIO())
        self.assertEqual(self.storage.paths(PUBLIC), [])

    def test_wrong_areas_are_refused_and_nothing_changes(self):
        video = self.approved()
        big = 10 ** 400
        cases = {
            'not a list': dict(areas={}), 'null': dict(areas=None), 'not an object': dict(areas=[1]),
            'too many': dict(areas=[AREA] * 20_001),
            'no version': dict(version=None), 'version as text': dict(version='1'), 'version true': dict(version=True),
            'no width': dict(width=None), 'zero': dict(height=0), 'fraction': dict(width=10.5),
            'true': dict(width=True), 'huge': dict(width=big),
            **{f'{name} {value!r:.12}': dict(areas=[{**AREA, name: value}]) for name, value in (
                ('start', -1), ('start', 1.5), ('start', 1.4999), ('start', True), ('start', '0'), ('start', None),
                ('end', big), ('end', float('nan')), ('end', float('inf')),
                ('kind', 'dog'), ('kind', None), ('kind', ['face']),
                ('box', None), ('box', [1, 2, 3]), ('box', [1, 2, 3, '4']), ('box', [1, 2, 3, None]),
                ('box', [5, 5, 5, 9]), ('box', [5, 5, 5.04, 9]), ('box', [9, 5, 5, 9]), ('box', [-1, 0, 5, 5]),
                ('box', [0, 0, 1921, 5]), ('box', [0, 0, 5, 1080.1]))},
        }
        before = Video.objects.values().get(id=video.id)
        for name, fields in cases.items():
            with self.subTest(name):
                body = {'version': video.blur_version, **FRAME, 'areas': [AREA], **fields}
                self.assertEqual(self.call('put', video, body=body).status_code, 400)
        for body in ('{', '[]', ''):
            self.assertEqual(self.call('put', video, body=body).status_code, 400)
        self.assertEqual(Video.objects.values().get(id=video.id), before)
        self.assertFalse(BlurAreas.objects.exists())

    def test_values_are_rounded_as_the_analyzer_does(self):
        video = self.draft()
        area = {'start': 0, 'end': 1.23456, 'box': [0, 1.26, 1920, 1080], 'kind': 'other', 'track': 7}
        self.assertEqual(self.change(video, [area]).json()['copy_review']['areas'], [
            {'start': 0.0, 'end': 1.235, 'box': [0.0, 1.3, 1920.0, 1080.0], 'kind': 'other'}])

    def test_the_longest_list_fits_in_a_request_and_a_longer_one_is_told_so(self):
        video = self.draft()
        area = {'start': 1234.567, 'end': 1234.767, 'box': [3810.5, 2110.5, 3839.5, 2159.5], 'kind': 'plate'}
        self.assertEqual(self.change(video, [area] * 20_000, width=3840, height=2160).status_code, 200)
        self.assertEqual(self.call('put', video, body='"' + 'a' * 2_700_000 + '"').status_code, 413)


class ReplaceTests(OwnerTestCase):
    def test_a_new_file_clears_the_areas_and_the_approval(self):
        for name in ('other.mp4', 'dash.mp4'):  # the second gets the same path as before
            with self.subTest(name):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.draft()
                self.change(video)
                self.claim()
                self.send(video, areas_version=video.blur_version)
                self.approve(video)
                self.assert_shown(video)
                seen, version = self.review(video)['copy_id'], video.blur_version

                self.upload(video=video, name=name, data=b'other')

                answer = self.review(video)
                self.assertEqual((answer['state'], answer['areas'], answer['approved_at']), ('preparing', None, None))
                self.assertGreater(video.blur_version, version)
                self.assert_hidden(video)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], b'other')
                self.assertEqual(self.change(video, version=version).status_code, 409)
                self.assertEqual(self.approve(video, seen).status_code, 409)

                self.claim()
                self.assertEqual(self.send(video, source_sha256=base.sha256(b'other')).status_code, 200)
                self.assert_hidden(video)

    def test_replaced_while_the_setting_is_off(self):
        video = self.approved()
        self.change(video)
        self.switch(False)
        self.upload(video=video)
        self.assertFalse(BlurAreas.objects.exists())
        self.assertIsNone(video.copy_approved_at)


class DeleteTests(OwnerTestCase):
    def test_deleting_a_clip_removes_every_file(self):
        def changed():
            video = self.approved()
            self.change(video)
            return video

        for state in (self.draft, lambda: self.draft('unlisted'), self.approved, changed):
            Video.objects.all().delete()
            self.storage.files.clear()
            video = state()
            self.assertTrue(self.storage.files)
            base.delete_video_storage(video)
            self.assertEqual(self.storage.files, {})
        video.delete()
        self.assertFalse(BlurAreas.objects.exists())


class MutedVoicesReviewTests(OwnerTestCase):
    """Muted voices and the owner's approval together."""

    FOUND = [[10.0, 12.0]]

    def choose(self, video, **voices):
        response = self.client.patch(
            f'/api/videos/{video.id}/manage/', data=json.dumps({'voices': voices}),
            content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)
        video.refresh_from_db()
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['video']['voices']

    def muted_draft(self, visibility='public'):
        video = self.upload(visibility)
        self.make_copy(video, muted=json.dumps(self.FOUND))
        return video

    def test_a_draft_with_the_old_sound_can_no_longer_be_approved(self):
        for visibility in ('public', 'unlisted'):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.muted_draft(visibility)
                old = self.review(video)['copy_id']

                self.choose(video, off=True)

                self.assertEqual(self.review(video)['state'], 'preparing')
                self.assertEqual(self.approve(video, old).status_code, 409)
                self.assertIsNone(video.copy_muted)
                self.assertEqual(self.storage.paths(PRIVATE), sorted(
                    [video.original_object_path, video.original_poster_path]))
                self.assertEqual(self.claim()['voices'], {'mute': []})

    def test_the_approved_copy_plays_until_the_new_one_which_needs_approval(self):
        video = self.approved()
        self.choose(video, off=False, parts=[{'start': 1, 'end': 2, 'muted': True}])
        self.assertEqual(self.review(video)['state'], 'approved')
        self.assert_shown(video)

        self.make_copy(video, muted='[[1, 2]]')

        self.assertIsNone(video.copy_approved_at)
        self.assert_hidden(video)
        self.assertEqual(self.storage.paths(PUBLIC), [])
        self.assertEqual(self.review(video)['state'], 'to_approve')

    def test_the_times_are_told_only_with_a_copy_visitors_may_play(self):
        video = self.muted_draft()
        self.assertIsNone(self.detail(video)['voices'])
        self.assertEqual(self.detail(video, OWNER)['voices']['muted'], self.FOUND)
        self.assertEqual(self.approve(video).status_code, 200)
        self.assertEqual(self.detail(video)['voices'], {'muted': self.FOUND})

    def test_the_owner_is_told_about_the_approval_and_when_the_original_plays(self):
        def told(video):
            data = self.detail(video, OWNER)
            self.assertEqual(video.original_object_path in data['playback_url'], data['playing_original'])
            return data['voices']['state'], data['voices']['approval'], data['playing_original']

        video = self.upload()
        self.assertEqual(told(video), ('waiting', 'preparing', True))
        self.make_copy(video, muted=json.dumps(self.FOUND))
        self.assertEqual(told(video), ('ready', 'to_approve', True))
        self.approve(video)
        self.assertEqual(told(video), ('ready', 'approved', False))

        answer = self.choose(video, off=True)
        self.assertEqual((answer['state'], answer['approval']), ('waiting', 'approved'))
        self.assertEqual(told(video), ('waiting', 'approved', False))
        self.make_copy(video, muted='[]')
        self.assertEqual(told(video), ('ready', 'to_approve', True))

        for user in (ADMIN, STRANGER, None):
            self.assertNotIn('playing_original', self.detail(video, user), user)
        self.switch(False)
        data = self.detail(video, OWNER)
        self.assertNotIn('playing_original', data)
        self.assertNotIn('approval', data['voices'])

    def test_new_areas_keep_the_choice_about_the_voices(self):
        video = self.muted_draft()
        choice = video.voice_choice
        self.change(video)
        self.assertEqual((video.voice_choice, video.copy_muted), (choice, None))
        self.assertEqual(self.claim()['voices'], {'mute': self.FOUND})


class WorkerTests(OwnerTestCase):
    FOUND = {**FRAME, 'fps': 30.0, 'areas': [AREA]}

    def test_the_claim_names_the_areas_and_their_version(self):
        video = self.upload()
        claim = self.claim()
        self.assertEqual((claim['areas'], claim['areas_version']), (None, video.blur_version))
        self.change(video)
        claim = self.claim()
        self.assertEqual((claim['areas'], claim['areas_version']), ({**FRAME, 'areas': [AREA]}, video.blur_version))

    def test_with_the_setting_off_the_claim_is_as_before_unless_areas_are_set(self):
        video = self.upload()
        self.switch(False)
        self.assertEqual(set(self.claim()), {'video_id', 'video_url', 'max_bytes', 'voices'})
        self.switch(True)
        self.change(video)
        self.switch(False)
        self.assertEqual(self.claim()['areas']['areas'], [AREA])

    def test_a_copy_for_other_areas_is_refused_whatever_the_setting_says(self):
        video = self.upload()
        self.change(video)
        old = video.blur_version
        self.change(video, [])
        self.claim()
        files = dict(self.storage.files)
        for on in (True, False):
            self.switch(on)
            for fields in ({}, {'areas_version': ''}, {'areas_version': old}, {'areas_version': 'x'}):
                with self.subTest(on=on, fields=fields):
                    self.assertEqual(self.send(video, **fields).status_code, 409)
        self.assertEqual(self.storage.files, files)
        self.assertEqual(self.send(video, areas_version=video.blur_version).status_code, 200)

    def test_a_version_sent_without_stored_areas_must_match_too(self):
        video = self.upload()
        self.claim()
        self.assertEqual(self.send(video, areas_version=video.blur_version + 1).status_code, 409)
        self.assertEqual(self.send(video, areas_version=video.blur_version).status_code, 200)

    def test_what_the_worker_found_is_stored_with_the_draft(self):
        video = self.upload()
        version = self.claim()['areas_version']
        self.assertEqual(self.send(video, areas_version=version, areas=json.dumps(self.FOUND)).status_code, 200)
        answer = self.review(video)
        self.assertEqual((answer['state'], answer['areas'], answer['version']), ('to_approve', [AREA], version + 1))
        self.assertEqual(self.approve(video).status_code, 200)
        self.assert_shown(video)

    def test_found_areas_never_replace_stored_ones(self):
        video = self.upload()
        self.change(video, [])
        self.claim()
        response = self.send(video, areas_version=video.blur_version, areas=json.dumps(self.FOUND))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.review(video)['areas'], [])

    def test_found_areas_in_a_wrong_format_are_refused(self):
        video = self.upload()
        self.claim()
        for areas in ('', '{', '[]', 'null', json.dumps({**self.FOUND, 'width': 0}),
                      json.dumps({**self.FOUND, 'areas': [{**AREA, 'end': float('nan')}]})):
            with self.subTest(areas):
                self.assertEqual(self.send(video, areas=areas).status_code, 409)
        self.assertFalse(BlurAreas.objects.exists())
        self.assertEqual(video.copy_status, 'processing')

    def test_found_areas_are_ignored_while_the_setting_is_off(self):
        self.switch(False)
        video = self.upload()
        self.claim()
        self.assertEqual(self.send(video, areas='{').status_code, 200)
        self.assertFalse(BlurAreas.objects.exists())
        self.assert_shown(video)

    def test_the_longest_list_fits_in_the_hand_over(self):
        video = self.upload()
        self.claim()
        area = {'start': 1234.567, 'end': 1234.767, 'box': [3810.5, 2110.5, 3839.5, 2159.5], 'kind': 'plate'}
        found = {'width': 3840, 'height': 2160, 'fps': 29.97, 'areas': [area] * 20_000}
        self.assertEqual(self.send(video, areas=json.dumps(found)).status_code, 200)
        self.assertEqual(len(BlurAreas.objects.get().areas), 20_000)

    def test_a_clip_that_changes_while_its_copy_is_stored_does_not_get_it(self):
        def areas_changed(video):
            self.change(video)

        def file_replaced(video):  # the same name, so the same path
            self.upload(video=video)

        for change in (areas_changed, file_replaced):
            with self.subTest(change.__name__):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.upload()
                self.claim()
                real, changed = self.storage.upload_private_bytes, []

                def upload_then_change(path, data, content_type=None, *, bucket=None):
                    if '/copy-' in path and not changed:
                        changed.append(path)
                        change(video)
                        self.assertIsNotNone(self.claim())  # the same worker holds the clip again
                    return real(path, data, content_type, bucket=bucket)

                with mock.patch.object(storage, 'upload_private_bytes', upload_then_change):
                    self.assertEqual(self.send(video).status_code, 409)
                self.assertEqual(video.video_object_path, '')
                self.assertFalse([path for path in self.storage.paths(PRIVATE) if '/copy-' in path])
                self.assert_hidden(video)


class SwitchOnTests(ReviewTestCase):
    """The steps in README.md for a site that already has clips."""

    def test_the_steps_take_down_what_was_public_and_make_it_approvable(self):
        old = self.old_video()
        copied = self.upload()
        self.make_copy(copied)
        self.assertEqual(len(self.storage.paths(PUBLIC)), 4)
        self.switch(True)

        base.call_command('move_private_media', stdout=base.StringIO())
        self.assertEqual(len(self.storage.paths(PUBLIC)), 4)
        base.call_command('move_private_media', '--apply', stdout=base.StringIO())
        self.assertEqual(self.storage.paths(PUBLIC), [])
        base.call_command('queue_visitor_copies', '--apply', stdout=base.StringIO())
        # The old clip gets its first copy, and the one made without blurring is made again.
        claimed = []
        while claim := self.claim():
            video = Video.objects.get(id=claim['video_id'])
            self.assertEqual(self.send(video, areas=json.dumps({**FRAME, 'areas': [AREA]}),
                                       areas_version=str(claim['areas_version'])).status_code, 200)
            claimed.append(video.id)
        self.assertCountEqual(claimed, [old.id, copied.id])

        for video in (old, copied):
            video.refresh_from_db()
            self.assertEqual(base.visitor_copies.review_state(video), 'to_approve')
            self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], base.ORIGINAL)
            base.visitor_copies.approve_copy(video.id, base.visitor_copies.copy_id(video))
        self.assertEqual(len(self.storage.paths(PUBLIC)), 4)
        self.assert_only_copies_are_public()

    def test_a_still_that_cannot_be_moved_does_not_stay_public_for_good(self):
        video = self.upload()
        self.make_copy(video)
        self.switch(True)
        real = self.storage.move_object

        def move(source_bucket, source, bucket, path):
            if source.endswith('.jpg'):
                raise RuntimeError('refused')
            real(source_bucket, source, bucket, path)

        with mock.patch.object(storage, 'move_object', move):
            base.call_command('move_private_media', '--apply', stdout=base.StringIO())
        self.assertEqual(len(self.storage.paths(PUBLIC)), 1)
        base.call_command('queue_visitor_copies', '--apply', stdout=base.StringIO())
        self.assertEqual(self.storage.paths(PUBLIC), [])


class RuleOnByDefaultTests(OwnerTestCase):
    def test_the_rule_is_on_unless_the_environment_says_otherwise(self):
        source = Path(settings.BASE_DIR, 'caughtondash', 'settings.py').read_text(encoding='utf-8')
        self.assertIn("get_bool('REQUIRE_COPY_APPROVAL', default=True)", source)

    def test_an_upload_is_blurred_checked_edited_and_approved_and_the_original_never_changes(self):
        video = self.upload()
        self.assert_hidden(video)
        self.assertEqual(self.waiting(), [])

        claim = self.claim()
        self.assertIsNone(claim['areas'])  # the worker has to look for faces and plates
        found = {**FRAME, 'areas': [AREA]}
        first = self.send(video, areas=json.dumps(found), areas_version=str(claim['areas_version']))
        self.assertEqual(first.status_code, 200, first.content)
        self.assert_hidden(video)
        self.assertEqual(self.waiting(), [{'id': str(video.id), 'title': 'Highway'}])
        self.assertEqual(self.review(video)['areas'], [AREA])

        edited = [AREA, {**AREA, 'kind': 'other', 'start': 4, 'end': 5}]
        self.assertEqual(self.change(video, edited).status_code, 200)
        self.assert_hidden(video)
        self.assertEqual(self.waiting(), [])
        claim = self.claim()
        self.assertEqual(len(claim['areas']['areas']), 2)
        second = base.COPY + b'blurred again'
        sent = self.send(video, copy=second, sha256=base.sha256(second), areas_version=str(claim['areas_version']))
        self.assertEqual(sent.status_code, 200, sent.content)
        self.assert_hidden(video)

        self.assertEqual(self.approve(video).status_code, 200)
        self.assert_shown(video)
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.storage.files[PUBLIC, video.video_object_path], second)
        self.assert_only_copies_are_public()
        self.assert_original_untouched(video)


class WaitingForCheckTests(OwnerTestCase):
    def test_only_the_callers_own_drafts_that_visitors_wait_for(self):
        public = self.draft()
        unlisted = self.draft('unlisted')
        self.approved()
        private = self.draft()
        self.set_visibility(private, 'private')
        deleted = self.draft()
        Video.objects.filter(id=deleted.id).update(deleted_at=timezone.now())
        self.upload()  # no copy yet

        self.assertEqual([item['id'] for item in self.waiting()], [str(unlisted.id), str(public.id)])
        for user in (STRANGER, ADMIN):
            self.assertEqual(self.waiting(user), [])
        self.assertEqual(self.get('/api/videos/waiting-for-check/').status_code, 401)
        self.assertEqual(self.client.post('/api/videos/waiting-for-check/').status_code, 405)

    def test_nothing_waits_while_the_setting_is_off(self):
        self.draft()
        self.switch(False)
        self.assertEqual(self.waiting(), [])


class UncheckedCopyTests(OwnerTestCase):
    """Copies made before the rule was on were never looked over for faces and plates."""

    def published_before_the_switch(self, visibility='public'):
        self.switch(False)
        video = self.draft(visibility)
        self.switch(True)
        return video

    def queue(self, *args):
        out = base.StringIO()
        base.call_command('queue_visitor_copies', *args, stdout=out)
        return out.getvalue()

    def test_an_unchecked_copy_is_removed_and_made_again(self):
        video = self.published_before_the_switch()
        old_copy = video.video_object_path
        base.call_command('move_private_media', '--apply', stdout=base.StringIO())

        self.assertIn('1 unchecked copy(ies) would be removed', self.queue())
        video.refresh_from_db()
        self.assertTrue(video.video_object_path)  # a dry run changes nothing

        self.assertIn('1 unchecked copy(ies) removed', self.queue('--apply'))
        video.refresh_from_db()
        self.assertEqual((video.video_object_path, video.copy_status), ('', 'pending'))
        self.assertIsNone(video.copy_muted)  # it said what was silent in the removed copy
        self.assertFalse([path for _bucket, path in self.storage.files if old_copy.rsplit('/')[-1] in path])
        self.assertIsNone(self.claim()['areas'])
        self.assert_original_untouched(video)

    def test_a_public_one_leaves_the_public_bucket_without_the_move(self):
        video = self.published_before_the_switch()
        self.queue('--apply')
        self.assertEqual(self.storage.paths(PUBLIC), [])
        video.refresh_from_db()
        self.assert_hidden(video)

    def test_a_private_clip_waits_until_it_is_shown(self):
        video = self.published_before_the_switch()
        self.set_visibility(video, 'private')
        self.queue('--apply')
        video.refresh_from_db()
        self.assertEqual((video.video_object_path, video.copy_status), ('', ''))
        self.set_visibility(video, 'public')
        self.assertIsNotNone(self.claim())

    def test_checked_and_approved_copies_stay(self):
        checked = self.upload()
        claim = self.claim()
        self.send(checked, areas=json.dumps({**FRAME, 'areas': []}), areas_version=str(claim['areas_version']))
        approved = self.approved()
        before = [(row.video_object_path, row.copy_status) for row in Video.objects.order_by('id')]
        self.assertNotIn('unchecked', self.queue('--apply'))
        self.assertEqual([(row.video_object_path, row.copy_status) for row in Video.objects.order_by('id')], before)
        self.assertEqual({checked.id, approved.id}, set(Video.objects.values_list('id', flat=True)))

    def test_nothing_is_remade_while_the_setting_is_off(self):
        video = self.published_before_the_switch()
        self.switch(False)
        self.assertNotIn('unchecked', self.queue('--apply'))
        video.refresh_from_db()
        self.assertTrue(video.video_object_path)
