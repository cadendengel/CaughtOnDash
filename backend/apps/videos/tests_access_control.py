"""Access-control tests for video visibility, ownership and method handling.

These cover holes that were reachable without authentication: private videos
readable by anyone with the id, edit/delete with no ownership check, and an
unsupported method returning 500 instead of 405.
"""

import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.accounts.models import AdminUser
from apps.incidents.models import EvidenceRecord
from apps.videos.models import Video, VideoComment, VideoCommentLike, VideoLike

OWNER = 'user_owner'
STRANGER = 'user_stranger'
ADMIN = 'user_admin'


class PrivateVideoVisibilityTests(TestCase):
    def setUp(self):
        # View dedupe lives in the cache; keep earlier tests' entries out.
        cache.clear()
        self.private = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Private clip', status='ready', visibility='private')
        self.public = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Public clip', status='ready', visibility='public')
        self.unlisted = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Unlisted clip', status='ready', visibility='unlisted')

    def test_anonymous_cannot_read_private_video(self):
        response = self.client.get(f'/api/videos/{self.private.id}/')
        self.assertEqual(response.status_code, 404)

    def test_stranger_cannot_read_private_video(self):
        response = self.client.get(f'/api/videos/{self.private.id}/', HTTP_X_CLERK_USER_ID=STRANGER)
        self.assertEqual(response.status_code, 404)

    def test_owner_can_read_own_private_video(self):
        response = self.client.get(f'/api/videos/{self.private.id}/', HTTP_X_CLERK_USER_ID=OWNER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['video']['title'], 'Private clip')

    def test_admin_can_read_private_video(self):
        AdminUser.objects.create(clerk_user_id=ADMIN)
        response = self.client.get(f'/api/videos/{self.private.id}/', HTTP_X_CLERK_USER_ID=ADMIN)
        self.assertEqual(response.status_code, 200)

    def test_public_and_unlisted_remain_readable_by_anyone(self):
        # Unlisted is reachable by direct link by design; only private is gated.
        for video in (self.public, self.unlisted):
            with self.subTest(visibility=video.visibility):
                response = self.client.get(f'/api/videos/{video.id}/')
                self.assertEqual(response.status_code, 200)

    def test_an_unknown_stored_visibility_is_treated_as_private(self):
        # Rows written before edits were validated can hold any string.
        AdminUser.objects.create(clerk_user_id=ADMIN)
        url = f'/api/videos/{self.public.id}/'
        for visibility in ('Private', 'Public', 'bogus', ''):
            Video.objects.filter(id=self.public.id).update(visibility=visibility)
            for caller, expected in (('', 404), (STRANGER, 404), (OWNER, 200), (ADMIN, 200)):
                with self.subTest(visibility=visibility, caller=caller):
                    response = self.client.get(url, HTTP_X_CLERK_USER_ID=caller)
                    self.assertEqual(response.status_code, expected)

    def test_blocked_request_does_not_increment_view_count(self):
        self.client.get(f'/api/videos/{self.private.id}/', HTTP_X_CLERK_USER_ID=STRANGER)
        self.private.refresh_from_db()
        self.assertEqual(self.private.views, 0)

    def test_blocked_like_and_view_change_nothing(self):
        for caller, headers in (('anonymous', {}), ('stranger', {'HTTP_X_CLERK_USER_ID': STRANGER})):
            for action in ('like', 'view'):
                with self.subTest(caller=caller, action=action):
                    response = self.client.post(f'/api/videos/{self.private.id}/{action}/', **headers)
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(response.json(), {'detail': 'Video not found.'})
                    self.assertFalse(VideoLike.objects.exists())
                    self.private.refresh_from_db()
                    self.assertEqual(self.private.views, 0)

    @override_settings(REQUIRE_CLERK_JWT=True)
    def test_anonymous_like_on_private_video_is_404_not_401_when_tokens_are_required(self):
        response = self.client.post(f'/api/videos/{self.private.id}/like/')
        self.assertEqual(response.status_code, 404)
        self.assertFalse(VideoLike.objects.exists())

    def test_owner_and_admin_can_like_and_view_private_video(self):
        AdminUser.objects.create(clerk_user_id=ADMIN)
        for views, caller in enumerate((OWNER, ADMIN), start=1):
            with self.subTest(caller=caller):
                like = self.client.post(f'/api/videos/{self.private.id}/like/', HTTP_X_CLERK_USER_ID=caller)
                self.assertEqual(like.status_code, 200)
                self.assertTrue(like.json()['video']['liked'])
                view = self.client.post(f'/api/videos/{self.private.id}/view/', HTTP_X_CLERK_USER_ID=caller)
                self.assertEqual(view.status_code, 200)
                self.assertEqual(view.json()['video']['views'], views)

    def test_public_and_unlisted_likes_and_views_are_unchanged(self):
        for video in (self.public, self.unlisted):
            with self.subTest(visibility=video.visibility):
                self.assertEqual(self.client.post(f'/api/videos/{video.id}/view/').status_code, 200)
                with override_settings(REQUIRE_CLERK_JWT=True):
                    self.assertEqual(self.client.post(f'/api/videos/{video.id}/like/').status_code, 401)
                like = self.client.post(f'/api/videos/{video.id}/like/', HTTP_X_CLERK_USER_ID=STRANGER)
                self.assertEqual(like.status_code, 200)
                self.assertTrue(like.json()['video']['liked'])


class PrivateVideoSideEndpointTests(TestCase):
    """Comments, comment likes and status follow the video's visibility."""

    def setUp(self):
        AdminUser.objects.create(clerk_user_id=ADMIN)
        self.private, self.public, self.unlisted = (
            Video.objects.create(
                owner_clerk_user_id=OWNER, title=f'{visibility} clip', status='ready', visibility=visibility)
            for visibility in ('private', 'public', 'unlisted')
        )
        self.comments = {
            video.id: VideoComment.objects.create(video=video, user_clerk_user_id=OWNER, text='first')
            for video in (self.private, self.public, self.unlisted)
        }

    def _as(self, caller):
        return {'HTTP_X_CLERK_USER_ID': caller} if caller else {}

    def _get_comments(self, video, caller=None):
        return self.client.get(f'/api/videos/{video.id}/comments/', **self._as(caller))

    def _post_comment(self, video, caller=None):
        return self.client.post(
            f'/api/videos/{video.id}/comments/', data=json.dumps({'text': 'hi'}),
            content_type='application/json', **self._as(caller))

    def _like_comment(self, video, caller=None):
        return self.client.post(f'/api/videos/comments/{self.comments[video.id].id}/like/', **self._as(caller))

    def _get_status(self, video, caller=None):
        return self.client.get(f'/api/videos/{video.id}/status/', **self._as(caller))

    def assert_not_found(self, response, detail='Video not found.'):
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'detail': detail})

    def test_anonymous_and_stranger_cannot_read_private_comments(self):
        for caller in (None, STRANGER):
            with self.subTest(caller=caller):
                self.assert_not_found(self._get_comments(self.private, caller))

    def test_anonymous_and_stranger_cannot_comment_on_private_video(self):
        for caller in (None, STRANGER):
            with self.subTest(caller=caller):
                self.assert_not_found(self._post_comment(self.private, caller))
        self.assertEqual(VideoComment.objects.filter(video=self.private).count(), 1)

    def test_anonymous_and_stranger_cannot_like_private_comment(self):
        for caller in (None, STRANGER):
            with self.subTest(caller=caller):
                self.assert_not_found(self._like_comment(self.private, caller), 'Comment not found.')
        self.assertFalse(VideoCommentLike.objects.exists())

    def test_blocked_like_does_not_remove_an_existing_like(self):
        # A like left from when the video was still public.
        VideoCommentLike.objects.create(comment=self.comments[self.private.id], user_clerk_user_id=STRANGER)
        self.assert_not_found(self._like_comment(self.private, STRANGER), 'Comment not found.')
        self.assertEqual(VideoCommentLike.objects.count(), 1)

    def test_anonymous_and_stranger_cannot_read_private_status(self):
        for caller in (None, STRANGER):
            with self.subTest(caller=caller):
                self.assert_not_found(self._get_status(self.private, caller))

    def test_owner_and_admin_keep_full_access(self):
        for caller in (OWNER, ADMIN):
            with self.subTest(caller=caller):
                comments = self._get_comments(self.private, caller)
                self.assertEqual(comments.status_code, 200)
                self.assertIn('first', [item['text'] for item in comments.json()['items']])

                self.assertEqual(self._post_comment(self.private, caller).status_code, 201)

                like = self._like_comment(self.private, caller)
                self.assertEqual(like.status_code, 200)
                self.assertTrue(like.json()['comment']['liked'])

                status = self._get_status(self.private, caller)
                self.assertEqual(status.status_code, 200)
                self.assertEqual(status.json()['video']['status'], 'ready')

    def test_public_and_unlisted_are_unchanged(self):
        for video in (self.public, self.unlisted):
            with self.subTest(visibility=video.visibility):
                self.assertEqual(self._get_comments(video).status_code, 200)
                self.assertEqual(self._get_status(video).status_code, 200)
                self.assertEqual(self._post_comment(video, STRANGER).status_code, 201)
                self.assertEqual(self._like_comment(video, STRANGER).status_code, 200)

    @override_settings(REQUIRE_CLERK_JWT=True)
    def test_anonymous_writes_when_a_token_is_required(self):
        # Production's setting. The private video answers 404 before the sign-in
        # check; the others still ask the caller to sign in.
        self.assert_not_found(self._post_comment(self.private))
        self.assert_not_found(self._like_comment(self.private), 'Comment not found.')
        for video in (self.public, self.unlisted):
            with self.subTest(visibility=video.visibility):
                self.assertEqual(self._post_comment(video).status_code, 401)
                self.assertEqual(self._like_comment(video).status_code, 401)
        self.assertEqual(VideoComment.objects.count(), 3)
        self.assertFalse(VideoCommentLike.objects.exists())


class VideoOwnershipTests(TestCase):
    """The manage endpoint is csrf_exempt and only the owner may PATCH or DELETE.

    These call the view directly, which isolates what the view decides from
    routing and middleware.
    """

    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Original title', status='ready', visibility='public')

    def _patch_as(self, clerk_user_id, payload):
        return self._patch_body_as(clerk_user_id, json.dumps(payload))

    def _patch_body_as(self, clerk_user_id, body):
        from django.test import RequestFactory

        from apps.videos.views import video_update_delete_view

        request = RequestFactory().patch(
            f'/api/videos/{self.video.id}/manage/',
            data=body,
            content_type='application/json',
            HTTP_X_CLERK_USER_ID=clerk_user_id,
        )
        return video_update_delete_view(request, self.video.id)

    def _delete_as(self, clerk_user_id):
        from django.test import RequestFactory

        from apps.videos.views import video_update_delete_view

        request = RequestFactory().delete(
            f'/api/videos/{self.video.id}/manage/', HTTP_X_CLERK_USER_ID=clerk_user_id)
        return video_update_delete_view(request, self.video.id)

    def test_stranger_cannot_edit_video(self):
        response = self._patch_as(STRANGER, {'title': 'PWNED'})
        self.assertEqual(response.status_code, 403)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'Original title')

    def test_stranger_cannot_delete_video(self):
        response = self._delete_as(STRANGER)
        self.assertEqual(response.status_code, 403)
        self.video.refresh_from_db()
        self.assertIsNone(self.video.deleted_at)

    def test_owner_can_edit_video(self):
        response = self._patch_as(OWNER, {'title': 'Renamed by owner'})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'Renamed by owner')

    def test_owner_can_soft_delete_video(self):
        response = self._delete_as(OWNER)
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertIsNotNone(self.video.deleted_at)

    def test_admin_is_not_granted_an_implicit_bypass(self):
        # Admins act through the dedicated admin endpoints, not this one.
        AdminUser.objects.create(clerk_user_id=ADMIN)
        response = self._patch_as(ADMIN, {'title': 'Admin edit'})
        self.assertEqual(response.status_code, 403)

    def test_null_title_and_description_leave_them_unchanged(self):
        Video.objects.filter(id=self.video.id).update(description='Original description')
        for payload in ({'title': None}, {'description': None}, {'title': None, 'description': None}):
            with self.subTest(payload=payload):
                response = self._patch_as(OWNER, payload)
                self.assertEqual(response.status_code, 200)
                self.video.refresh_from_db()
                self.assertEqual(self.video.title, 'Original title')
                self.assertEqual(self.video.description, 'Original description')

    def test_a_null_field_does_not_stop_the_others_being_saved(self):
        self.assertEqual(self._patch_as(OWNER, {'title': None, 'description': 'New'}).status_code, 200)
        self.assertEqual(self._patch_as(OWNER, {'title': 'New', 'description': None}).status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual((self.video.title, self.video.description), ('New', 'New'))

    def test_an_empty_string_clears_the_description_but_not_the_title(self):
        Video.objects.filter(id=self.video.id).update(description='Original description')
        self.assertEqual(self._patch_as(OWNER, {'title': '', 'description': ''}).status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual((self.video.title, self.video.description), ('Original title', ''))

    def test_owner_patch_with_malformed_json_is_rejected(self):
        for body in ('{bad', b'\xff'):
            with self.subTest(body=body):
                response = self._patch_body_as(OWNER, body)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    json.loads(response.content), {'detail': 'Request body is not valid JSON.'})
                self.video.refresh_from_db()
                self.assertEqual(self.video.title, 'Original title')

    def test_owner_patch_with_an_empty_body_changes_nothing(self):
        response = self._patch_body_as(OWNER, '')
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'Original title')

    def test_stranger_with_malformed_json_is_still_forbidden(self):
        response = self._patch_body_as(STRANGER, '{bad')
        self.assertEqual(response.status_code, 403)

    def test_a_rejected_visibility_saves_nothing(self):
        for visibility in ('bogus', 'Public', '  ', '', None):
            with self.subTest(visibility=visibility):
                response = self._patch_as(OWNER, {
                    'visibility': visibility, 'title': 'New', 'description': 'New', 'tags': ['new']})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    json.loads(response.content),
                    {'detail': 'visibility must be public, unlisted or private.'})
                self.video.refresh_from_db()
                self.assertEqual(self.video.visibility, 'public')
                self.assertEqual(self.video.title, 'Original title')
                self.assertEqual(self.video.description, '')
                self.assertEqual(self.video.tags, [])

    def test_valid_visibility_is_saved(self):
        for sent, stored in ((' private ', 'private'), ('unlisted', 'unlisted'), ('public', 'public')):
            with self.subTest(visibility=sent):
                response = self._patch_as(OWNER, {'visibility': sent})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(json.loads(response.content)['video']['visibility'], stored)
                self.video.refresh_from_db()
                self.assertEqual(self.video.visibility, stored)

    def test_a_video_saved_with_an_invalid_visibility_can_still_be_fixed(self):
        Video.objects.filter(id=self.video.id).update(visibility='bogus')
        self.assertEqual(self._patch_as(OWNER, {'title': 'T'}).status_code, 200)
        self.assertEqual(self._patch_as(OWNER, {'visibility': 'private'}).status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'T')
        self.assertEqual(self.video.visibility, 'private')

    def test_owner_tags_are_never_recorded_as_admin_tags(self):
        response = self._patch_as(OWNER, {'tags': [
            'rain', {'text': 'crash', 'source': 'admin'}, {'text': 'car', 'source': 'ai'},
            {'text': 'road', 'source': ' ADMIN '}, {'text': 'night', 'source': 'user'}]})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.tags, [
            {'text': 'rain', 'source': 'user'},
            {'text': 'crash', 'source': 'user'},
            {'text': 'car', 'source': 'ai'},
            {'text': 'road', 'source': 'user'},
            {'text': 'night', 'source': 'user'},
        ])


class CommentsMethodHandlingTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility='public')

    def test_unsupported_method_returns_405_not_500(self):
        response = self.client.put(
            f'/api/videos/{self.video.id}/comments/', data='{}', content_type='application/json')
        self.assertEqual(response.status_code, 405)
        self.assertEqual(sorted(response.json()['allowed']), ['GET', 'POST'])

    def test_get_and_post_still_work(self):
        post = self.client.post(
            f'/api/videos/{self.video.id}/comments/',
            data=json.dumps({'text': 'hello'}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID=OWNER,
        )
        self.assertEqual(post.status_code, 201)

        get = self.client.get(f'/api/videos/{self.video.id}/comments/')
        self.assertEqual(get.status_code, 200)
        self.assertEqual(get.json()['count'], 1)
        self.assertEqual(VideoComment.objects.count(), 1)


class UploadOwnershipTests(TestCase):
    """The file behind a video can be set only by its owner.

    It is fingerprinted as incident evidence, so a stranger replacing it would
    replace the evidence behind someone else's report.
    """

    def setUp(self):
        self.video = Video.objects.create(owner_clerk_user_id=OWNER, title='Clip', status='pending')

    def _upload(self, caller):
        from unittest.mock import patch

        from django.core.files.uploadedfile import SimpleUploadedFile

        with patch('apps.videos.views.upload_bytes_to_supabase', return_value='https://cdn.example.com/c.mp4') as store:
            response = self.client.post('/api/videos/upload/', {
                'video_id': str(self.video.id),
                'file': SimpleUploadedFile('dash.mp4', b'bytes', content_type='video/mp4'),
            }, HTTP_X_CLERK_USER_ID=caller)
        return response, store

    def test_a_stranger_cannot_upload_or_replace_the_file(self):
        response, store = self._upload(STRANGER)
        self.assertEqual(response.status_code, 403)
        store.assert_not_called()
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, 'pending')

    def test_an_admin_cannot_either(self):
        # Admins moderate; they do not supply footage for other people's videos.
        AdminUser.objects.create(clerk_user_id=ADMIN)
        self.assertEqual(self._upload(ADMIN)[0].status_code, 403)

    def test_the_owner_can(self):
        response, store = self._upload(OWNER)
        self.assertEqual(response.status_code, 200)
        store.assert_called_once()

    def test_visibility_is_validated_when_the_record_is_created(self):
        for visibility, expected in (('private', 200), ('unlisted', 200), ('secret', 400)):
            with self.subTest(visibility=visibility):
                response = self.client.post(
                    '/api/videos/upload-url/', data=json.dumps({'title': 'x', 'visibility': visibility}),
                    content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)
                self.assertEqual(response.status_code, expected)
                if expected == 200:
                    self.assertEqual(response.json()['video']['visibility'], visibility)


class CompleteUploadEndpointRemovedTests(TestCase):
    """The old mark-upload-complete endpoint let anyone change a video's status."""

    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility='public')

    def test_post_returns_404_and_leaves_status_unchanged(self):
        for caller, headers in (('anonymous', {}), ('owner', {'HTTP_X_CLERK_USER_ID': OWNER})):
            with self.subTest(caller=caller):
                response = self.client.post(
                    '/api/videos/complete/', data=json.dumps({'video_id': str(self.video.id)}),
                    content_type='application/json', **headers)
                self.assertEqual(response.status_code, 404)
                self.video.refresh_from_db()
                self.assertEqual(self.video.status, 'ready')


class NamedSoundsTests(TestCase):
    """Who gets the list of named sounds, and who may turn it on for visitors."""

    ITEM = {'sound': 'siren', 't_seconds': 12.0, 'score': 0.81}
    CALLERS = ('', STRANGER, OWNER, ADMIN)

    def setUp(self):
        cache.clear()
        AdminUser.objects.create(clerk_user_id=ADMIN)
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility='public',
            approval_status='approved')

    def _record(self, shared=False, items=(ITEM,)):
        return EvidenceRecord.objects.create(
            video=self.video, sounds={'available': True, 'items': list(items)}, sounds_shared=shared)

    def _sounds(self, caller=''):
        response = self.client.get(f'/api/videos/{self.video.id}/', HTTP_X_CLERK_USER_ID=caller)
        self.assertEqual(response.status_code, 200)
        return response.json()['video']['sounds']

    def _patch(self, payload, caller=OWNER):
        return self.client.patch(f'/api/videos/{self.video.id}/manage/', data=json.dumps(payload),
                                 content_type='application/json', HTTP_X_CLERK_USER_ID=caller)

    def test_visitors_get_nothing_until_the_owner_turns_it_on(self):
        self._record()
        full = {'available': True, 'items': [self.ITEM], 'shared': False}
        for visibility in ('public', 'unlisted'):
            Video.objects.filter(id=self.video.id).update(visibility=visibility)
            self.assertEqual([self._sounds(caller) for caller in self.CALLERS], [None, None, full, full])

        self.assertEqual(self._patch({'share_sounds': True}).status_code, 200)
        self.assertEqual(self._sounds(), {'items': [self.ITEM]})
        self.assertEqual(self._sounds(STRANGER), {'items': [self.ITEM]})
        self.assertTrue(self._sounds(OWNER)['shared'])

        self.assertEqual(self._patch({'share_sounds': False}).status_code, 200)
        self.assertIsNone(self._sounds())

    def test_a_shared_list_does_not_open_a_private_video(self):
        self._record(shared=True)
        Video.objects.filter(id=self.video.id).update(visibility='private')
        for caller in ('', STRANGER):
            response = self.client.get(f'/api/videos/{self.video.id}/', HTTP_X_CLERK_USER_ID=caller)
            self.assertEqual(response.status_code, 404)

    def test_no_record_an_empty_list_and_a_damaged_or_old_row(self):
        self.assertEqual([self._sounds(caller) for caller in self.CALLERS], [None] * 4)
        record = self._record(shared=True, items=())
        self.assertIsNone(self._sounds())
        self.assertEqual(self._sounds(OWNER), {'available': True, 'items': [], 'shared': True})
        # The last is a sound, and a word about a person, that is not allowed.
        for stored in ({}, [], 'x', {'available': True, 'items': [{**self.ITEM, 'sound': 'speech'}]}):
            with self.subTest(stored=stored):
                record.sounds = stored
                record.save()
                self.assertIsNone(self._sounds())
                self.assertEqual(self._sounds(OWNER)['items'], [])

    def test_only_the_owner_turns_it_on(self):
        record = self._record()
        for caller in ('', STRANGER, ADMIN):
            self.assertEqual(self._patch({'share_sounds': True}, caller).status_code, 403)
        record.refresh_from_db()
        self.assertFalse(record.sounds_shared)

    def test_a_bad_value_or_a_missing_list_is_refused_and_saves_nothing(self):
        self.assertEqual(self._patch({'share_sounds': True}).status_code, 400)   # no list
        record = self._record()
        with patch('apps.videos.views.relocate_media') as relocate:
            for value in ('true', 1, None, []):
                with self.subTest(value=value):
                    response = self._patch({'share_sounds': value, 'title': 'New', 'visibility': 'private'})
                    self.assertEqual(response.status_code, 400)
        relocate.assert_not_called()
        record.refresh_from_db()
        self.video.refresh_from_db()
        self.assertEqual((record.sounds_shared, self.video.title, self.video.visibility), (False, 'Clip', 'public'))

    def test_the_sounds_are_in_no_other_answer(self):
        self._record(shared=True)
        answers = [self.client.get('/api/feed/', HTTP_X_CLERK_USER_ID=OWNER),
                   self.client.get('/api/videos/search/', {'q': 'Clip'}, HTTP_X_CLERK_USER_ID=OWNER),
                   self._patch({'share_sounds': True})]
        for response in answers:
            self.assertEqual(response.status_code, 200)
            self.assertIn(str(self.video.id), response.content.decode())
            self.assertNotIn('siren', response.content.decode())
