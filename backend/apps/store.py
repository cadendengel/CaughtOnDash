"""Request helpers shared by the views: JSON parsing, the response envelope and
caller identity.
"""

from __future__ import annotations

import json
from typing import Any


class MalformedJSON(Exception):
    """A non-empty request body that is not valid JSON."""


def parse_json_request(request) -> dict[str, Any]:
    if not request.body:
        return {}

    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, ValueError):
        return {}

    return data if isinstance(data, dict) else {}


def parse_json_request_strict(request) -> dict[str, Any]:
    """Like parse_json_request, but a non-empty unparseable body raises
    MalformedJSON instead of being silently treated as empty. Use on write
    endpoints so a broken client gets a 400 rather than a surprising success
    (QA ISSUE-8)."""
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, ValueError):
        raise MalformedJSON('Request body is not valid JSON.')
    return data if isinstance(data, dict) else {}


def is_authenticated(identity: dict[str, Any]) -> bool:
    """True when a real caller is behind the request. get_identity yields a
    blank clerk_user_id for an unauthenticated caller while REQUIRE_CLERK_JWT is
    on (and a non-blank 'demo-user' when it is off), so this gates writes
    without breaking local development (QA ISSUE-1/ISSUE-7)."""
    return bool(identity.get('clerk_user_id'))


def response_envelope(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {'kind': kind, **payload}


def _header_value(request, *names: str) -> str:
    for name in names:
        value = request.headers.get(name)
        if value:
            return value.strip()
    return ''


def _looks_like_clerk_identifier(value: str | None) -> bool:
    if not value:
        return False

    text = str(value).strip().lower()
    return text.startswith('user_') or text.startswith('org_')


def _derive_username(email: str, display_name: str) -> str:
    email_local_part = email.split('@', 1)[0].strip().lower().replace(' ', '_')
    display_slug = ''.join(character for character in display_name.lower() if character.isalnum())

    if display_slug:
        return display_slug

    if email_local_part and not _looks_like_clerk_identifier(email_local_part):
        return email_local_part

    return 'dashuser'


def current_clerk_user_id(request) -> str:
    """The caller's Clerk id for read-side use, or '' when anonymous.

    Unlike get_identity() this never invents a 'demo-user' fallback, because
    callers use it for personalization (liked flags) and visibility decisions
    where guessing an identity would be wrong -- and, for private videos,
    unsafe.
    """
    from django.conf import settings

    from apps.accounts.jwt_auth import verified_clerk_user_id

    verified = verified_clerk_user_id(request)
    if verified:
        return verified

    if getattr(settings, 'REQUIRE_CLERK_JWT', False):
        return ''

    return _header_value(request, 'X-Clerk-User-Id', 'Clerk-User-Id') or ''


def get_identity(request, payload: dict[str, Any] | None = None) -> dict[str, str]:
    """Resolve the caller's identity.

    The Clerk user id is authorization input and comes from a verified bearer
    token whenever one is present. The unverified X-Clerk-User-Id header is the
    only fallback, and it is only consulted while REQUIRE_CLERK_JWT is off (local
    development and QA). A clerk_user_id in the request body or the query string
    is ignored: neither can name the caller.

    Everything else here (email, display name, username, avatar) is display data
    supplied by the client. It is deliberately NOT treated as trusted, and must
    never be used for an access-control decision.
    """
    from django.conf import settings

    from apps.accounts.jwt_auth import verified_clerk_user_id

    payload = payload or {}

    verified_user_id = verified_clerk_user_id(request)
    require_jwt = getattr(settings, 'REQUIRE_CLERK_JWT', False)

    if verified_user_id:
        clerk_user_id = verified_user_id
    elif require_jwt:
        # No usable token and the header is not trusted: caller is anonymous.
        clerk_user_id = ''
    else:
        clerk_user_id = _header_value(request, 'X-Clerk-User-Id', 'Clerk-User-Id') or 'demo-user'
    email = (
        payload.get('email')
        or request.GET.get('email')
        or _header_value(request, 'X-Clerk-Email', 'Clerk-Email')
        or (f'{clerk_user_id}@example.com' if clerk_user_id else '')
    )
    email_local_part = email.split('@', 1)[0].strip().lower().replace(' ', '_')
    display_name = (
        payload.get('display_name')
        or request.GET.get('display_name')
        or _header_value(request, 'X-Clerk-Name', 'Clerk-Name')
        or email_local_part
        or 'Dash User'
    )

    username_candidate = (
        payload.get('username')
        or request.GET.get('username')
        or _derive_username(email, display_name)
    )
    username = username_candidate if not _looks_like_clerk_identifier(username_candidate) else _derive_username(email, display_name)
    avatar_url = payload.get('avatar_url') or request.GET.get('avatar_url') or ''

    return {
        'clerk_user_id': clerk_user_id,
        'email': email,
        'display_name': display_name,
        'username': username,
        'avatar_url': avatar_url,
    }
