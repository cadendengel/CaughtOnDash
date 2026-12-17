from __future__ import annotations

import os
from typing import Any

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Profile
from apps.accounts.public_identity import looks_like_clerk_identifier
from apps.accounts.usernames import clean_username, derive_username, is_id_derived, unique_username


def _full_name(user_data: dict[str, Any]) -> str:
    first_name = str(user_data.get('first_name') or '').strip()
    last_name = str(user_data.get('last_name') or '').strip()
    return ' '.join(part for part in [first_name, last_name] if part)


def _sync_username(profile: Profile, user_data: dict[str, Any], email: str) -> str:
    """The unique handle to save; a good stored one is kept when Clerk has no usable name."""
    clerk_user_id = profile.clerk_user_id
    candidate = clean_username(user_data.get('username'), clerk_user_id) or derive_username(
        _full_name(user_data), email, clerk_user_id
    )
    if candidate or is_id_derived(profile.username, clerk_user_id):
        return unique_username(candidate, clerk_user_id)
    return profile.username


def _extract_email(user_data: dict[str, Any], fallback_email: str) -> str:
    email_addresses = user_data.get('email_addresses') or []
    primary_email_address_id = user_data.get('primary_email_address_id')

    for email_address in email_addresses:
        if not isinstance(email_address, dict):
            continue

        if primary_email_address_id and email_address.get('id') == primary_email_address_id:
            return str(email_address.get('email_address') or fallback_email)

    for email_address in email_addresses:
        if not isinstance(email_address, dict):
            continue

        candidate = str(email_address.get('email_address') or '').strip()
        if candidate:
            return candidate

    return fallback_email


def _extract_display_name(user_data: dict[str, Any], email: str) -> str:
    full_name = _full_name(user_data)
    if full_name:
        return full_name

    username = str(user_data.get('username') or '').strip()
    if username and not looks_like_clerk_identifier(username):
        return username

    email_local_part = email.split('@', 1)[0].strip().replace('.', ' ').replace('_', ' ')
    if email_local_part:
        return email_local_part.title()

    return 'Dash User'


def fetch_clerk_user(clerk_user_id: str, secret_key: str) -> dict[str, Any]:
    response = requests.get(
        f'https://api.clerk.com/v1/users/{clerk_user_id}',
        headers={
            'Authorization': f'Bearer {secret_key}',
            'Content-Type': 'application/json',
        },
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError('Unexpected Clerk response format')
    return payload


class Command(BaseCommand):
    help = 'Backfill Profile rows from Clerk user records.'

    def add_arguments(self, parser):
        parser.add_argument('--clerk-user-id', dest='clerk_user_id', help='Sync a single Clerk user id')
        parser.add_argument('--all', action='store_true', help='Sync all existing profiles')
        parser.add_argument('--force', action='store_true', help='Overwrite profile fields even if they already look valid')

    def handle(self, *args, **options):
        secret_key = getattr(settings, 'CLERK_SECRET_KEY', '') or os.getenv('CLERK_SECRET_KEY')
        if not secret_key:
            raise CommandError('CLERK_SECRET_KEY is required to sync profiles from Clerk.')

        clerk_user_id = options.get('clerk_user_id')
        sync_all = bool(options.get('all'))
        force = bool(options.get('force'))

        if not clerk_user_id and not sync_all:
            raise CommandError('Provide --clerk-user-id or --all.')

        profiles = Profile.objects.all().order_by('id')
        if clerk_user_id:
            profiles = profiles.filter(clerk_user_id=clerk_user_id)

        updated_count = 0
        skipped_count = 0
        errors: list[str] = []

        for profile in profiles:
            try:
                clerk_user = fetch_clerk_user(profile.clerk_user_id, secret_key)
                # Keep a saved email when Clerk has none; the placeholder is for rows with no email.
                fallback_email = profile.email or f'{profile.clerk_user_id}@example.com'
                email = _extract_email(clerk_user, fallback_email)
                display_name = _extract_display_name(clerk_user, email)
                username = _sync_username(profile, clerk_user, email)

                should_update = force
                should_update = should_update or profile.email != email
                should_update = should_update or profile.display_name != display_name
                should_update = should_update or profile.avatar_url != str(clerk_user.get('image_url') or '')
                should_update = should_update or profile.username != username

                if not should_update:
                    skipped_count += 1
                    continue

                profile.email = email
                profile.display_name = display_name
                profile.username = username
                profile.avatar_url = str(clerk_user.get('image_url') or '')
                profile.save(update_fields=['email', 'username', 'display_name', 'avatar_url', 'updated_at'])
                updated_count += 1
            except Exception as exc:  # pragma: no cover - command error path
                errors.append(f'{profile.clerk_user_id}: {exc}')

        self.stdout.write(self.style.SUCCESS(f'Updated {updated_count} profile(s).'))
        if skipped_count:
            self.stdout.write(self.style.NOTICE(f'Skipped {skipped_count} already-current profile(s).'))
        if errors:
            raise CommandError('One or more profiles failed to sync:\n' + '\n'.join(errors))