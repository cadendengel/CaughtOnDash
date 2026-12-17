"""FAC-46: server-side unique usernames, and 409 (not 500) on a clash."""

import json
from unittest import mock

from django.test import Client, TestCase

from apps.accounts.models import Profile
from apps.accounts.views import unique_username
from apps.videos.models import Video

TAKEN = {'detail': 'That username is taken. Please try again.'}
SECOND = 'user_2second9XyZ12'


def _post(client, path, body, caller):
    return client.post(path, data=json.dumps(body), content_type='application/json',
                       HTTP_X_CLERK_USER_ID=caller)


class UniqueUsernameTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.first = Profile.objects.create(
            clerk_user_id='user_firstAAA', email='first@example.com',
            username='johnsmith', display_name='John Smith',
        )

    def _bootstrap(self, cid, **fields):
        return _post(self.client, '/api/auth/bootstrap/', fields, cid)

    # AC-1
    def test_second_user_with_same_name_can_bootstrap(self):
        r = self._bootstrap(SECOND, username='johnsmith')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['profile']['username'], 'johnsmith_9xyz12')
        self.assertEqual(Profile.objects.get(clerk_user_id=SECOND).username, 'johnsmith_9xyz12')
        self.first.refresh_from_db()
        self.assertEqual(self.first.username, 'johnsmith')

    # AC-2
    def test_second_user_can_request_upload_url(self):
        r = _post(self.client, '/api/videos/upload-url/',
                  {'username': 'johnsmith', 'title': 'Clip'}, SECOND)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Video.objects.filter(owner_clerk_user_id=SECOND).count(), 1)
        self.assertEqual(Profile.objects.get(clerk_user_id=SECOND).username, 'johnsmith_9xyz12')
        self.first.refresh_from_db()
        self.assertEqual(self.first.username, 'johnsmith')

    def test_upload_url_never_modifies_an_existing_profile(self):
        Profile.objects.create(clerk_user_id=SECOND, email='s@example.com',
                               username='keepme', display_name='Keep')
        r = _post(self.client, '/api/videos/upload-url/',
                  {'username': 'johnsmith', 'title': 'Clip'}, SECOND)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Profile.objects.get(clerk_user_id=SECOND).username, 'keepme')

    # AC-3
    def test_repeat_sign_ins_keep_the_same_handle(self):
        self._bootstrap(SECOND, username='johnsmith')
        first_value = Profile.objects.get(clerk_user_id=SECOND).username
        r = self._bootstrap(SECOND, username='johnsmith')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Profile.objects.get(clerk_user_id=SECOND).username, first_value)
        self.assertEqual(first_value, 'johnsmith_9xyz12')
        self.first.refresh_from_db()
        self.assertEqual(self.first.username, 'johnsmith')

    # AC-4
    def test_existing_user_renamed_to_taken_name_gets_unique_handle(self):
        Profile.objects.create(clerk_user_id='user_old111', email='o@example.com',
                               username='oldname', display_name='Old')
        r = self._bootstrap('user_old111', username='johnsmith')
        self.assertEqual(r.status_code, 200)
        name = Profile.objects.get(clerk_user_id='user_old111').username
        self.assertTrue(name.startswith('johnsmith_'))
        self.assertNotEqual(name, 'johnsmith')

    def test_suffix_fallbacks_full_id_then_counter(self):
        Profile.objects.create(clerk_user_id='x1', email='a@example.com',
                               username='johnsmith_9xyz12', display_name='x')
        self.assertEqual(unique_username('johnsmith', SECOND), 'johnsmith_user2second9xyz12')
        Profile.objects.create(clerk_user_id='x2', email='b@example.com',
                               username='johnsmith_user2second9xyz12', display_name='x')
        self.assertEqual(unique_username('johnsmith', SECOND), 'johnsmith_user2second9xyz12_2')
        Profile.objects.create(clerk_user_id='x3', email='c@example.com',
                               username='johnsmith_user2second9xyz12_2', display_name='x')
        self.assertEqual(unique_username('johnsmith', SECOND), 'johnsmith_user2second9xyz12_3')

    # AC-5
    def test_client_username_is_cleaned(self):
        r = self._bootstrap('user_clean1', username='John Smith!#b')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Profile.objects.get(clerk_user_id='user_clean1').username, 'johnsmithb')

    def test_long_username_is_truncated(self):
        r = self._bootstrap('user_long1', username='a' * 60)
        self.assertEqual(r.status_code, 200)
        name = Profile.objects.get(clerk_user_id='user_long1').username
        self.assertLessEqual(len(name), 40)
        self.assertEqual(name, 'a' * 40)

    def test_empty_or_id_like_username_falls_back_to_dashuser(self):
        r = self._bootstrap('user_empty1', username='')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Profile.objects.get(clerk_user_id='user_empty1').username.startswith('dashuser'))
        r = self._bootstrap('user_idlike1', username='user_somethingElse')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Profile.objects.get(clerk_user_id='user_idlike1').username.startswith('dashuser'))
        self.assertEqual(unique_username('', 'user_zz'), unique_username('user_abc', 'user_zz'))
        self.assertTrue(unique_username('', 'user_zz').startswith('dashuser'))

    # AC-6
    def test_two_dashuser_fallbacks_both_sign_in(self):
        r1 = self._bootstrap('user_aaa111')
        r2 = self._bootstrap('user_bbb222')
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        a = Profile.objects.get(clerk_user_id='user_aaa111').username
        b = Profile.objects.get(clerk_user_id='user_bbb222').username
        self.assertNotEqual(a, b)
        self.assertEqual(a, 'dashuser')
        self.assertEqual(b, 'dashuser_bbb222')

    # AC-7
    def test_bootstrap_unresolvable_clash_answers_409(self):
        with mock.patch('apps.accounts.views.unique_username', return_value='johnsmith'):
            r = self._bootstrap(SECOND, username='johnsmith')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), TAKEN)
        # The transaction is still usable.
        self.assertFalse(Profile.objects.filter(clerk_user_id=SECOND).exists())
        self.assertEqual(Profile.objects.count(), 1)

    def test_bootstrap_rename_unresolvable_clash_answers_409(self):
        Profile.objects.create(clerk_user_id=SECOND, email='s@example.com',
                               username='oldname', display_name='Old')
        with mock.patch('apps.accounts.views.unique_username', return_value='johnsmith'):
            r = self._bootstrap(SECOND, username='johnsmith')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), TAKEN)
        self.assertEqual(Profile.objects.get(clerk_user_id=SECOND).username, 'oldname')

    def test_profile_patch_unresolvable_clash_answers_409(self):
        Profile.objects.create(clerk_user_id=SECOND, email='s@example.com',
                               username='oldname', display_name='Old')
        with mock.patch('apps.accounts.views.unique_username', return_value='johnsmith'):
            r = self.client.patch(
                '/api/auth/profile/me/',
                data=json.dumps({'username': 'johnsmith'}),
                content_type='application/json',
                HTTP_X_CLERK_USER_ID=SECOND,
            )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), TAKEN)
        self.assertEqual(Profile.objects.get(clerk_user_id=SECOND).username, 'oldname')

    def test_upload_url_unresolvable_clash_answers_409_and_creates_no_video(self):
        with mock.patch('apps.videos.views.unique_username', return_value='johnsmith'):
            r = _post(self.client, '/api/videos/upload-url/',
                      {'username': 'johnsmith', 'title': 'Clip'}, SECOND)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), TAKEN)
        self.assertEqual(Video.objects.count(), 0)
        self.assertFalse(Profile.objects.filter(clerk_user_id=SECOND).exists())

    # AC-8
    def test_existing_handle_is_not_rewritten(self):
        jane = Profile.objects.create(clerk_user_id='user_jane1', email='jane@example.com',
                                      username='jane.doe-1', display_name='Jane Doe')
        before = jane.updated_at
        r = self._bootstrap('user_jane1', username='jane.doe-1',
                            email='jane@example.com', display_name='Jane Doe')
        self.assertEqual(r.status_code, 200)
        jane.refresh_from_db()
        self.assertEqual(jane.username, 'jane.doe-1')
        self.assertEqual(jane.updated_at, before)

    def test_public_profile_still_returns_first_user(self):
        self._bootstrap(SECOND, username='johnsmith')
        r = self.client.get('/api/auth/profiles/johnsmith/')
        self.assertEqual(r.status_code, 200)
        # The public profile carries no Clerk id (FAC-50): tell the first user by display name.
        profile = r.json()['profile']
        self.assertEqual(profile['username'], 'johnsmith')
        self.assertEqual(profile['display_name'], 'John Smith')
        self.assertNotIn('user_firstAAA', r.content.decode())
        self.assertNotIn(SECOND, r.content.decode())
