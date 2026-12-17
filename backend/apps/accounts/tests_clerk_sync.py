from io import StringIO
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.accounts.models import Profile


def _clerk_get(users):
    """A requests.get stand-in that answers with the Clerk user named in the URL."""
    def get(url, **_kwargs):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = users[url.rsplit('/', 1)[-1]]
        return response
    return get


@override_settings(CLERK_SECRET_KEY='test-secret')
class ClerkProfileSyncCommandTests(TestCase):
    @patch('apps.accounts.management.commands.sync_profiles_from_clerk.requests.get')
    def test_sync_profiles_from_clerk_updates_bad_rows(self, mock_get):
        Profile.objects.create(
            clerk_user_id='user_abc123',
            email='user_abc123@example.com',
            username='user_abc123',
            display_name='user_abc123',
            avatar_url='',
        )

        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            'id': 'user_abc123',
            'first_name': 'Caden',
            'last_name': 'Dengel',
            'username': 'user_abc123',
            'image_url': 'https://example.com/avatar.png',
            'primary_email_address_id': 'em_1',
            'email_addresses': [
                {'id': 'em_1', 'email_address': 'caden@example.com'},
            ],
        }
        mock_get.return_value = response

        call_command('sync_profiles_from_clerk', '--clerk-user-id', 'user_abc123')

        profile = Profile.objects.get(clerk_user_id='user_abc123')
        self.assertEqual(profile.email, 'caden@example.com')
        self.assertEqual(profile.username, 'cadendengel')
        self.assertEqual(profile.display_name, 'Caden Dengel')
        self.assertEqual(profile.avatar_url, 'https://example.com/avatar.png')

    def test_clerk_user_without_email_keeps_the_saved_email(self):
        Profile.objects.create(clerk_user_id='user_a1', email='jane@x.com', username='jane', display_name='Jane')
        self._sync_all({'user_a1': {'id': 'user_a1', 'email_addresses': []}})
        self.assertEqual(Profile.objects.get(clerk_user_id='user_a1').email, 'jane@x.com')

    def test_clerk_user_without_email_gets_a_placeholder_when_none_is_saved(self):
        Profile.objects.create(clerk_user_id='user_b2', email='', username='bee', display_name='Bee')
        self._sync_all({'user_b2': {'id': 'user_b2', 'email_addresses': []}})
        self.assertEqual(Profile.objects.get(clerk_user_id='user_b2').email, 'user_b2@example.com')

    def test_sync_profiles_requires_argument(self):
        with self.assertRaises(Exception):
            call_command('sync_profiles_from_clerk')

    def _sync_all(self, users):
        out = StringIO()
        with patch('apps.accounts.management.commands.sync_profiles_from_clerk.requests.get',
                   side_effect=_clerk_get(users)):
            call_command('sync_profiles_from_clerk', '--all', stdout=out)
        return out.getvalue()

    def _handle(self, clerk_user_id):
        return Profile.objects.get(clerk_user_id=clerk_user_id).username

    def test_taken_name_gets_a_unique_handle_and_a_second_run_skips_both(self):
        Profile.objects.create(clerk_user_id='user_first1', email='first@example.com',
                               username='johnsmith', display_name='John Smith')
        Profile.objects.create(clerk_user_id='user_second2', email='second@example.com',
                               username='old', display_name='Old')
        users = {
            cid: {'id': cid, 'first_name': 'John', 'last_name': 'Smith',
                  'email_addresses': [{'id': 'em_1', 'email_address': email}]}
            for cid, email in [('user_first1', 'first@example.com'), ('user_second2', 'second@example.com')]
        }

        self._sync_all(users)
        self.assertEqual(self._handle('user_first1'), 'johnsmith')
        self.assertEqual(self._handle('user_second2'), 'johnsmith_econd2')

        output = self._sync_all(users)
        self.assertIn('Updated 0 profile(s).', output)
        self.assertIn('Skipped 2 already-current profile(s).', output)
        self.assertEqual(self._handle('user_first1'), 'johnsmith')
        self.assertEqual(self._handle('user_second2'), 'johnsmith_econd2')

    def test_no_usable_name_keeps_a_good_handle_and_repairs_an_id_like_one(self):
        for cid, username in [('user_good1', 'keep'), ('user_bad2', 'user_bad2'), ('user_blank3', '')]:
            Profile.objects.create(clerk_user_id=cid, email=f'{cid}@example.com',
                                   username=username, display_name='x')

        self._sync_all({cid: {'id': cid} for cid in ('user_good1', 'user_bad2', 'user_blank3')})

        self.assertEqual(self._handle('user_good1'), 'keep')
        self.assertTrue(self._handle('user_bad2').startswith('dashuser'))
        self.assertTrue(self._handle('user_blank3').startswith('dashuser'))

    def test_clerk_username_wins_and_an_email_only_user_keeps_the_dots(self):
        for cid in ('user_named1', 'user_email2'):
            Profile.objects.create(clerk_user_id=cid, email=f'{cid}@example.com',
                                   username=cid, display_name=cid)

        self._sync_all({
            'user_named1': {'username': 'JSmith', 'first_name': 'John', 'last_name': 'Smith'},
            'user_email2': {'email_addresses': [{'id': 'em_1', 'email_address': 'jane.doe@x.com'}]},
        })

        self.assertEqual(self._handle('user_named1'), 'jsmith')
        self.assertEqual(self._handle('user_email2'), 'jane.doe')
