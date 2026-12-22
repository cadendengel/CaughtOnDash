"""Tests for the create_admin management command."""

from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.accounts.models import AdminUser


class CreateAdminCommandTests(TestCase):
    def _run(self, *args):
        out = StringIO()
        call_command('create_admin', *args, stdout=out)
        return out.getvalue()

    def test_clerk_user_id_creates_one_active_admin(self):
        output = self._run('--clerk-user-id', 'user_made_up')

        admin = AdminUser.objects.get()
        self.assertEqual(admin.clerk_user_id, 'user_made_up')
        self.assertTrue(admin.is_active)
        self.assertTrue(AdminUser.is_admin_for('user_made_up'))
        self.assertIn('Created admin: user_made_up', output)

    def test_same_clerk_user_id_twice_keeps_one_row(self):
        self._run('--clerk-user-id', 'user_made_up')

        output = self._run('--clerk-user-id', 'user_made_up')

        self.assertIn('Admin already exists', output)
        self.assertEqual(AdminUser.objects.count(), 1)

    def test_without_a_clerk_user_id_is_an_error_and_creates_nothing(self):
        cases = [
            (),
            ('--email', 'admin@example.com'),
            ('--clerk-user-id', ''),
            ('--clerk-user-id', '   ', '--email', 'admin@example.com'),
        ]
        for args in cases:
            with self.subTest(args=args):
                with self.assertRaisesMessage(CommandError, 'Provide --clerk-user-id'):
                    self._run(*args)

                self.assertFalse(AdminUser.objects.exists())

    def test_email_is_saved_beside_the_clerk_user_id(self):
        self._run('--clerk-user-id', 'user_made_up', '--email', 'admin@example.com')

        admin = AdminUser.objects.get()
        self.assertEqual(admin.email, 'admin@example.com')
        self.assertTrue(AdminUser.is_admin_for('user_made_up'))

    def test_spaces_around_the_clerk_user_id_are_dropped(self):
        self._run('--clerk-user-id', ' user_made_up ')

        self.assertTrue(AdminUser.is_admin_for('user_made_up'))

    def test_an_old_blank_id_row_does_not_block_a_new_admin(self):
        AdminUser.objects.create(clerk_user_id='', email='old@example.com')

        self._run('--clerk-user-id', 'user_made_up')

        self.assertTrue(AdminUser.is_admin_for('user_made_up'))
        self.assertFalse(AdminUser.is_admin_for(''))
