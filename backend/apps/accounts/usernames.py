"""The rules for usernames (handles): cleaning, deriving and de-duplicating them.

apps.store imports this module, so it must not load models at import time.
"""

from __future__ import annotations

import re

from apps.accounts.public_identity import looks_like_clerk_identifier

_USERNAME_MAX_BASE = 40
_USERNAME_MAX_LENGTH = 255  # Profile.username max_length


def is_id_derived(value: str | None, clerk_user_id: str) -> bool:
    """True when `value` is an id-derived placeholder rather than a real name.

    When the caller sends no display fields, get_identity's display_name becomes
    the id verbatim (e.g. 'user_3Hf...'), and a handle slugged from it would be
    the id with separators stripped ('user3hf...'). Both must be recognised so an
    upsert never overwrites a good profile with one (QA ISSUE-3).
    """
    if not value:
        return True
    v = str(value).strip().lower()
    cid = str(clerk_user_id).strip().lower()
    if looks_like_clerk_identifier(v):
        return True
    return v == cid or v == re.sub(r'[^a-z0-9]', '', cid)


def clean_username(candidate: str | None, clerk_user_id: str) -> str:
    """Lowercase, keep a-z 0-9 _ . -, cut to 40 chars; '' if empty or id-derived."""
    cleaned = re.sub(r'[^a-z0-9_.-]', '', str(candidate or '').lower())[:_USERNAME_MAX_BASE]
    if not cleaned or is_id_derived(cleaned, clerk_user_id):
        return ''
    return cleaned


def derive_username(display_name: str | None, email: str | None, clerk_user_id: str) -> str:
    """Derive a handle from a display name and email; '' when neither is usable.

    A display name that is only the email's local part is not a real name, so the
    email form wins and keeps its dots, dashes and underscores (jane.doe).
    Never falls back to 'dashuser': upsert_profile skips an empty username but
    would save 'dashuser' over a good handle. unique_username adds that fallback.
    """
    name = str(display_name or '').strip()
    local = str(email or '').split('@', 1)[0].strip()
    slug = clean_username(re.sub(r'[^a-z0-9]', '', name.lower()), clerk_user_id)
    from_email = clean_username(local, clerk_user_id)
    if name.lower() == local.lower():
        return from_email or slug
    return slug or from_email


def unique_username(candidate: str | None, clerk_user_id: str) -> str:
    """Clean a client-sent username and return one no other profile holds.

    On a clash, suffix the last 6 alphanumerics of the Clerk id, then the whole
    stripped id, then _2, _3, ... Deterministic for the same candidate, Clerk id
    and database contents, so repeat sign-ins keep the same handle.
    """
    from apps.accounts.models import Profile

    base = clean_username(candidate, clerk_user_id) or 'dashuser'
    stripped = re.sub(r'[^a-z0-9]', '', str(clerk_user_id or '').lower())
    # Keep the longest form within the column length.
    stripped = stripped[: _USERNAME_MAX_LENGTH - len(base) - 1 - 12]

    def taken(name: str) -> bool:
        return Profile.objects.filter(username=name).exclude(clerk_user_id=clerk_user_id).exists()

    candidates = [base]
    if stripped:
        candidates += [f'{base}_{stripped[-6:]}', f'{base}_{stripped}']
    for name in candidates:
        if not taken(name):
            return name
    prefix = f'{base}_{stripped}' if stripped else base
    n = 2
    while taken(f'{prefix}_{n}'):
        n += 1
    return f'{prefix}_{n}'
