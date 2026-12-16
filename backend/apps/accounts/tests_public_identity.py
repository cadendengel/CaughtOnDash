from django.test import SimpleTestCase

from apps.accounts.models import Profile
from apps.accounts.public_identity import (
    fallback_identity_display,
    looks_like_clerk_identifier,
    public_profile_fields,
)

CLERK_ID = 'user_2abcXYZ123'
FALLBACK = ('dash_xyz123', 'Dash User XYZ123', '')


class LooksLikeClerkIdentifierTests(SimpleTestCase):
    def test_user_and_org_ids(self):
        self.assertTrue(looks_like_clerk_identifier(CLERK_ID))
        self.assertTrue(looks_like_clerk_identifier('org_9'))

    def test_names_and_empty_values(self):
        for value in ('Alice', '', None):
            with self.subTest(value=value):
                self.assertFalse(looks_like_clerk_identifier(value))


class FallbackIdentityDisplayTests(SimpleTestCase):
    def test_uses_the_tail_of_the_id(self):
        self.assertEqual(fallback_identity_display(CLERK_ID), ('dash_xyz123', 'Dash User XYZ123'))

    def test_empty_id(self):
        for value in ('', None):
            with self.subTest(value=value):
                self.assertEqual(fallback_identity_display(value), ('dash_user', 'Dash User'))


class PublicProfileFieldsTests(SimpleTestCase):
    def test_no_profile(self):
        self.assertEqual(public_profile_fields(CLERK_ID, None), FALLBACK)

    def test_clerk_id_stored_as_username_and_display_name_is_hidden(self):
        profile = Profile(clerk_user_id=CLERK_ID, username=CLERK_ID, display_name=CLERK_ID)

        self.assertEqual(public_profile_fields(CLERK_ID, profile), FALLBACK)

    def test_normal_profile(self):
        profile = Profile(
            clerk_user_id=CLERK_ID,
            email='alice@example.com',
            username='alice',
            display_name='Alice',
            avatar_url='https://example.com/alice.png',
        )

        self.assertEqual(
            public_profile_fields(CLERK_ID, profile),
            ('alice', 'Alice', 'https://example.com/alice.png'),
        )
