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

    def test_no_arguments_is_an_error_and_creates_nothing(self):
        with self.assertRaisesMessage(CommandError, 'Provide --clerk-user-id or --email'):
            self._run()

        self.assertFalse(AdminUser.objects.exists())

    def test_email_only_saves_the_email_with_a_blank_clerk_user_id(self):
        output = self._run('--email', 'admin@example.com')

        admin = AdminUser.objects.get()
        self.assertEqual(admin.email, 'admin@example.com')
        self.assertEqual(admin.clerk_user_id, '')
        # The blank id must not make an anonymous caller an admin.
        self.assertFalse(AdminUser.is_admin_for(''))
        self.assertIn('Created admin: admin@example.com', output)
