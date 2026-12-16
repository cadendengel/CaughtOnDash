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
