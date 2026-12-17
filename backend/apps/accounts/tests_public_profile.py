from django.test import TestCase, override_settings

from apps.accounts.models import Profile

PUBLIC_KEYS = {'username', 'display_name', 'avatar_url', 'bio', 'created_at', 'updated_at'}


@override_settings(REQUIRE_CLERK_JWT=False)
class PublicProfileTests(TestCase):
    def setUp(self):
        self.profile = Profile.objects.create(
            clerk_user_id='user_pub1',
            email='pub1@example.com',
            username='pub1',
            display_name='Pub One',
        )

    def assert_public_shape(self, response):
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), {'kind', 'profile'})
        self.assertEqual(body['kind'], 'profile')
        profile = body['profile']
        self.assertEqual(set(profile), PUBLIC_KEYS)
        owner = self.profile.to_dict()
        self.assertEqual(profile, {key: owner[key] for key in PUBLIC_KEYS})
        self.assertNotIn('pub1@example.com', response.content.decode())
        self.assertNotIn('user_pub1', response.content.decode())

    def test_anonymous_gets_no_email_or_clerk_id(self):
        self.assert_public_shape(self.client.get('/api/auth/profiles/pub1/'))

    def test_signed_in_callers_including_owner_get_public_shape(self):
        for caller in ('someone-else', 'user_pub1'):
            with self.subTest(caller=caller):
                self.assert_public_shape(
                    self.client.get('/api/auth/profiles/pub1/', HTTP_X_CLERK_USER_ID=caller)
                )

    def test_row_with_blank_avatar_and_bio(self):
        Profile.objects.create(
            clerk_user_id='user_old',
            email='old@example.com',
            username='oldrow',
            display_name='Old Row',
            avatar_url='',
            bio='',
        )

        response = self.client.get('/api/auth/profiles/oldrow/')

        self.assertEqual(response.status_code, 200)
        profile = response.json()['profile']
        self.assertEqual(profile['avatar_url'], '')
        self.assertEqual(profile['bio'], '')

    def test_null_fields_serialize_as_empty_strings(self):
        # The columns are NOT NULL here, so the nulls are set on an unsaved instance.
        data = Profile(username='nulls', avatar_url=None, bio=None).to_public_dict()

        for key in ('avatar_url', 'bio', 'created_at', 'updated_at'):
            self.assertEqual(data[key], '', key)

    def test_missing_profile_is_404(self):
        response = self.client.get('/api/auth/profiles/nobody/')

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'detail': 'Profile nobody not found.'})

    def test_non_get_is_405(self):
        self.assertEqual(self.client.post('/api/auth/profiles/pub1/').status_code, 405)

    def test_owner_endpoints_keep_email_and_clerk_id(self):
        headers = {'HTTP_X_CLERK_USER_ID': 'user_pub1'}
        responses = {
            'profile/me GET': self.client.get('/api/auth/profile/me/', **headers),
            'me GET': self.client.get('/api/auth/me/', **headers),
            'profile/me PATCH': self.client.patch(
                '/api/auth/profile/me/',
                {'bio': 'hi', 'email': 'pub1@example.com'},
                content_type='application/json',
                **headers,
            ),
            'bootstrap POST': self.client.post(
                '/api/auth/bootstrap/',
                {'email': 'pub1@example.com'},
                content_type='application/json',
                **headers,
            ),
        }

        for endpoint, response in responses.items():
            with self.subTest(endpoint=endpoint):
                self.assertEqual(response.status_code, 200)
                profile = response.json()['profile']
                self.assertEqual(profile['email'], 'pub1@example.com')
                self.assertEqual(profile['clerk_user_id'], 'user_pub1')
