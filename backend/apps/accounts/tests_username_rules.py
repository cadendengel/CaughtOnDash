"""FAC-260: the handle rules in apps/accounts/usernames.py and how sign-in uses them."""

import json
import subprocess
import sys

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase

from apps.accounts.models import Profile
from apps.accounts.usernames import derive_username

CID = 'user_abc123'


class DeriveUsernameTests(SimpleTestCase):
    def test_expected_handle_for_each_kind_of_input(self):
        cases = [
            ('John Smith', 'j@x.com', 'johnsmith'),
            ('', 'Jane.Doe@x.com', 'jane.doe'),
            ('jane.doe', 'jane.doe@x.com', 'jane.doe'),
            (' Jane.Doe ', 'jane.doe@x.com', 'jane.doe'),
            ('李雷', 'lilei@x.com', 'lilei'),
            (CID, f'{CID}@example.com', ''),
            ('', '', ''),
            (None, None, ''),
        ]
        for display_name, email, expected in cases:
            with self.subTest(display_name=display_name, email=email):
                self.assertEqual(derive_username(display_name, email, CID), expected)

    def test_local_ids_without_the_clerk_prefix_are_not_handles(self):
        for cid in ('demo-user', 'dev-qa', 'qa_user_1'):
            with self.subTest(cid=cid):
                self.assertEqual(derive_username(cid, f'{cid}@example.com', cid), '')

    def test_importing_the_store_loads_no_models(self):
        # A fresh interpreter without Django set up: importing a model would raise.
        code = "import sys, apps.store; assert 'apps.accounts.models' not in sys.modules"
        result = subprocess.run(
            [sys.executable, '-c', code], cwd=settings.BASE_DIR, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class SignInUsernameTests(TestCase):
    def setUp(self):
        self.client = Client()

    def _bootstrap(self, cid=CID, **fields):
        r = self.client.post('/api/auth/bootstrap/', data=json.dumps(fields),
                             content_type='application/json', HTTP_X_CLERK_USER_ID=cid)
        self.assertEqual(r.status_code, 200)
        return Profile.objects.get(clerk_user_id=cid).username

    def _saved_jane(self):
        return Profile.objects.create(clerk_user_id=CID, email='jane.doe@x.com',
                                      username='jane.doe', display_name='Jane')

    def test_full_name_becomes_the_handle(self):
        self.assertEqual(self._bootstrap(display_name='John Smith', email='j@x.com'), 'johnsmith')

    def test_second_user_with_the_same_name_keeps_one_suffixed_handle(self):
        fields = {'display_name': 'John Smith', 'email': 'j@x.com'}
        self.assertEqual(self._bootstrap('user_first1', **fields), 'johnsmith')
        self.assertEqual(self._bootstrap('user_second2', **fields), 'johnsmith_econd2')
        self.assertEqual(self._bootstrap('user_second2', **fields), 'johnsmith_econd2')
        self.assertEqual(Profile.objects.get(clerk_user_id='user_first1').username, 'johnsmith')

    def test_email_only_user_keeps_dots_on_every_sign_in(self):
        fields = {'display_name': 'jane.doe', 'email': 'jane.doe@x.com'}
        self.assertEqual(self._bootstrap(**fields), 'jane.doe')
        self.assertEqual(self._bootstrap(**fields), 'jane.doe')

    def test_name_without_latin_letters_uses_the_email(self):
        self.assertEqual(self._bootstrap(display_name='李雷', email='lilei@x.com'), 'lilei')

    def test_id_like_username_falls_back_to_the_display_name(self):
        self.assertEqual(
            self._bootstrap(username=CID, display_name='John Smith', email='j@x.com'), 'johnsmith')

    def test_first_upload_without_a_username(self):
        for cid, fields, expected in [
            ('user_up1', {'display_name': 'John Smith', 'email': 'j@x.com'}, 'johnsmith'),
            ('user_up2', {}, 'dashuser'),
        ]:
            with self.subTest(cid=cid):
                r = self.client.post('/api/videos/upload-url/', data=json.dumps({'title': 'Clip', **fields}),
                                     content_type='application/json', HTTP_X_CLERK_USER_ID=cid)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(Profile.objects.get(clerk_user_id=cid).username, expected)

    def test_request_without_display_fields_keeps_the_saved_handle(self):
        profile = self._saved_jane()
        self.assertEqual(self._bootstrap(), 'jane.doe')
        r = self.client.patch('/api/auth/profile/me/', data=json.dumps({'bio': 'Hi'}),
                              content_type='application/json', HTTP_X_CLERK_USER_ID=CID)
        self.assertEqual(r.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.username, 'jane.doe')
        self.assertEqual(profile.bio, 'Hi')

    def test_caller_without_a_profile_sees_dashuser(self):
        for path in ('/api/auth/me/', '/api/auth/profile/me/'):
            with self.subTest(path=path):
                r = self.client.get(path, HTTP_X_CLERK_USER_ID=CID)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()['profile']['username'], 'dashuser')
        self.assertFalse(Profile.objects.exists())
