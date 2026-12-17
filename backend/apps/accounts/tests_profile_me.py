"""PATCH /api/auth/profile/me/: sign-in is required, and no CSRF token is (FAC-62)."""

import json
from unittest import mock

import jwt
from django.test import Client, TestCase, override_settings

from apps.accounts import jwt_auth
from apps.accounts.models import Profile
from apps.accounts.tests_jwt_auth import ISSUER, _generate_keypair, _jwks_for, _make_token

URL = '/api/auth/profile/me/'


@override_settings(CLERK_ISSUER=ISSUER, REQUIRE_CLERK_JWT=True)
class ProfileMePatchTests(TestCase):
    def setUp(self):
        jwt_auth.reset_jwks_cache()
        self.private_key = _generate_keypair()
        patcher = mock.patch.object(
            jwt.PyJWKClient, 'fetch_data', return_value=_jwks_for(self.private_key))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(jwt_auth.reset_jwks_cache)
        # Behaves like production: CsrfViewMiddleware rejects non-exempt writes.
        self.client = Client(enforce_csrf_checks=True)

    def _patch(self, body, **headers):
        return self.client.patch(
            URL, data=json.dumps(body), content_type='application/json', **headers)

    def test_anonymous_patch_is_401_and_writes_nothing(self):
        response = self._patch({'bio': 'x'})

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Authentication required.'})
        self.assertEqual(Profile.objects.count(), 0)

    def test_token_patch_updates_bio_without_a_csrf_token(self):
        Profile.objects.create(
            clerk_user_id='user_abc123', email='a@example.com',
            username='abc', display_name='Abc')

        response = self._patch(
            {'bio': 'hello'},
            HTTP_AUTHORIZATION=f'Bearer {_make_token(self.private_key)}')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['kind'], 'profile')
        self.assertEqual(response.json()['profile']['bio'], 'hello')
        self.assertEqual(Profile.objects.get(clerk_user_id='user_abc123').bio, 'hello')

    @override_settings(REQUIRE_CLERK_JWT=False)
    def test_demo_user_patch_still_works_while_jwt_is_not_required(self):
        response = self._patch({'bio': 'hello'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['kind'], 'profile')
        self.assertEqual(Profile.objects.get(clerk_user_id='demo-user').bio, 'hello')

    def test_anonymous_get_is_unchanged(self):
        response = self.client.get(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['kind'], 'profile')
        self.assertEqual(Profile.objects.count(), 0)


@override_settings(REQUIRE_CLERK_JWT=False)
class ProfileEmailUpsertTests(TestCase):
    """A request that names no email keeps the saved one (FAC-315)."""

    CALLER = {'HTTP_X_CLERK_USER_ID': 'user_a1'}

    def _create(self):
        Profile.objects.create(
            clerk_user_id='user_a1', email='jane@x.com',
            username='jane', display_name='Jane')

    def _email(self):
        return Profile.objects.get(clerk_user_id='user_a1').email

    def _patch(self, body, **headers):
        response = self.client.patch(
            URL, data=json.dumps(body), content_type='application/json',
            **self.CALLER, **headers)
        self.assertEqual(response.status_code, 200)

    def _bootstrap(self, body):
        response = self.client.post(
            '/api/auth/bootstrap/', data=json.dumps(body),
            content_type='application/json', **self.CALLER)
        self.assertEqual(response.status_code, 200)

    def test_patch_without_an_email_keeps_the_saved_one(self):
        self._create()

        self._patch({'bio': 'Hi'})

        self.assertEqual(self._email(), 'jane@x.com')
        self.assertEqual(Profile.objects.get(clerk_user_id='user_a1').bio, 'Hi')

    def test_bootstrap_without_an_email_keeps_the_saved_one(self):
        self._create()

        for body in ({}, {'email': ''}):
            with self.subTest(body=body):
                self._bootstrap(body)
                self.assertEqual(self._email(), 'jane@x.com')

    def test_a_real_email_in_the_body_or_header_still_updates(self):
        self._create()

        self._patch({'email': 'body@x.com'})
        self.assertEqual(self._email(), 'body@x.com')

        self._patch({}, HTTP_X_CLERK_EMAIL='header@x.com')
        self.assertEqual(self._email(), 'header@x.com')

    def test_new_profile_without_an_email_gets_the_placeholder(self):
        self._bootstrap({})

        self.assertEqual(self._email(), 'user_a1@example.com')
