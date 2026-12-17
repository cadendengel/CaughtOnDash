"""How a Clerk identity is shown publicly, without leaking the raw Clerk id."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # Type hints only: apps.store imports this module and must not load models.
    from apps.accounts.models import Profile


def looks_like_clerk_identifier(value: str | None) -> bool:
    if not value:
        return False

    text = str(value).strip().lower()
    return text.startswith('user_') or text.startswith('org_')


def public_profile_fields(clerk_user_id: str, profile: Profile | None) -> tuple[str, str, str]:
    fallback_username, fallback_display_name = fallback_identity_display(clerk_user_id)
    if not profile:
        return fallback_username, fallback_display_name, ''

    username_candidate = (profile.username or '').strip()
    display_name_candidate = (profile.display_name or '').strip()
    email_local_part = ((profile.email or '').split('@', 1)[0] if profile.email else '').strip().lower().replace(' ', '_')

    # Treat a value as unusable only when it is effectively the Clerk identifier.
    username_is_identifier = (
        not username_candidate
        or username_candidate.lower() == clerk_user_id.lower()
        or (email_local_part and username_candidate.lower() == email_local_part and looks_like_clerk_identifier(email_local_part))
    )
    display_name_is_identifier = (
        not display_name_candidate
        or display_name_candidate.lower() == clerk_user_id.lower()
        or (email_local_part and display_name_candidate.lower() == email_local_part and looks_like_clerk_identifier(email_local_part))
    )

    username = username_candidate if not username_is_identifier else fallback_username
    display_name = display_name_candidate if not display_name_is_identifier else fallback_display_name
    return username, display_name, profile.avatar_url or ''


def fallback_identity_display(clerk_user_id: str) -> tuple[str, str]:
    # Avoid leaking raw Clerk IDs into public UI when profile records are missing.
    normalized = str(clerk_user_id or '').strip()
    if not normalized:
        return ('dash_user', 'Dash User')

    safe_tail = normalized.split('_')[-1][-6:].lower()
    if not safe_tail:
        return ('dash_user', 'Dash User')

    return (f'dash_{safe_tail}', f'Dash User {safe_tail.upper()}')
