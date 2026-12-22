from django.core.management.base import BaseCommand, CommandError
from apps.accounts.models import AdminUser


class Command(BaseCommand):
    help = 'Create an AdminUser for a Clerk user id'

    def add_arguments(self, parser):
        parser.add_argument('--clerk-user-id', dest='clerk_user_id', help='Clerk user id (required)')
        parser.add_argument('--email', dest='email', help='Email address (optional)')

    def handle(self, *args, **options):
        clerk_user_id = (options.get('clerk_user_id') or '').strip()
        email = options.get('email')

        if not clerk_user_id:
            raise CommandError('Provide --clerk-user-id: admin rights are matched on it, not on --email')

        if AdminUser.objects.filter(clerk_user_id=clerk_user_id).exists():
            self.stdout.write(self.style.NOTICE('Admin already exists for clerk_user_id'))
            return

        admin = AdminUser.objects.create(clerk_user_id=clerk_user_id, email=email or '')
        self.stdout.write(self.style.SUCCESS(f'Created admin: {admin.clerk_user_id}'))
