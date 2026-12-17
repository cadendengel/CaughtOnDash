import re

from django.db import IntegrityError, transaction
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse

from apps.accounts.models import AdminUser, Profile
from apps.accounts.public_identity import looks_like_clerk_identifier
from apps.store import (
    MalformedJSON,
    get_identity,
    is_authenticated,
    parse_json_request,
    parse_json_request_strict,
    response_envelope,
)


def _method_not_allowed(*allowed_methods: str) -> JsonResponse:
    return JsonResponse({'detail': 'Method not allowed.', 'allowed': list(allowed_methods)}, status=405)


def _is_id_derived(value: str | None, clerk_user_id: str) -> bool:
    """True when `value` is an id-derived placeholder rather than a real name.

    get_identity falls back to placeholders built from the Clerk id when the
    caller sends no display fields: the display_name becomes the id verbatim
    (e.g. 'user_3Hf...'), and the username becomes the id with separators
    stripped ('user3hf...'). Both must be recognised so an upsert never
    overwrites a good profile with one (QA ISSUE-3).
    """
    if not value:
        return True
    v = str(value).strip().lower()
    cid = str(clerk_user_id).strip().lower()
    if looks_like_clerk_identifier(v):
        return True
    return v == cid or v == re.sub(r'[^a-z0-9]', '', cid)


USERNAME_TAKEN_DETAIL = 'That username is taken. Please try again.'
_USERNAME_MAX_BASE = 40
_USERNAME_MAX_LENGTH = 255  # Profile.username max_length


class UsernameConflict(Exception):
    """A profile write lost a race for a username (unique constraint)."""


def username_conflict_response() -> JsonResponse:
    return JsonResponse({'detail': USERNAME_TAKEN_DETAIL}, status=409)


def _clean_username(candidate: str | None, clerk_user_id: str) -> str:
    """Lowercase, keep a-z 0-9 _ . -, cut to 40 chars; '' if empty or id-derived."""
    cleaned = re.sub(r'[^a-z0-9_.-]', '', str(candidate or '').lower())[:_USERNAME_MAX_BASE]
    if not cleaned or _is_id_derived(cleaned, clerk_user_id):
        return ''
    return cleaned


def unique_username(candidate: str | None, clerk_user_id: str) -> str:
    """Clean a client-sent username and return one no other profile holds.

    On a clash, suffix the last 6 alphanumerics of the Clerk id, then the whole
    stripped id, then _2, _3, ... Deterministic for the same candidate, Clerk id
    and database contents, so repeat sign-ins keep the same handle.
    """
    base = _clean_username(candidate, clerk_user_id) or 'dashuser'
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


def upsert_profile(identity: dict, payload: dict | None = None) -> Profile:
    """Create or update a Profile from Clerk identity and optional payload.

    On create, seed every field from the identity. On update, only accept a new
    username/display_name/email when it is a real value -- never one derived from
    the Clerk id. get_identity falls back to id-derived placeholders when the caller
    supplies no display fields, and a content endpoint (e.g. posting a video)
    that re-upserts must not use those placeholders to overwrite the good name
    the user already has. Overwriting it downgraded every poster's handle to
    their raw Clerk id (QA ISSUE-3).

    The username is cleaned and de-duplicated (unique_username). A unique
    constraint clash that still happens (a concurrent sign-up) raises
    UsernameConflict, which the views turn into a 409.
    """
    cid = identity['clerk_user_id']
    existing = Profile.objects.filter(clerk_user_id=cid).first()
    if existing is None:
        try:
            with transaction.atomic():
                profile, created = Profile.objects.get_or_create(
                    clerk_user_id=cid,
                    defaults={
                        'email': identity.get('email') or '',
                        'username': unique_username(identity.get('username') or '', cid),
                        'display_name': identity.get('display_name') or '',
                        'avatar_url': identity.get('avatar_url') or '',
                        'bio': str((payload or {}).get('bio', '')).strip() if payload is not None else '',
                    },
                )
        except IntegrityError as exc:
            raise UsernameConflict() from exc
        if created:
            return profile
    else:
        profile = existing

    dirty = False
    # Real values only: skip anything derived from the Clerk id, or that cleans
    # down to nothing (a good handle is never replaced by 'dashuser').
    username = identity.get('username')
    if username and not _is_id_derived(username, cid) and _clean_username(username, cid):
        new_username = unique_username(username, cid)
        if new_username != profile.username:
            profile.username = new_username
            dirty = True
    display_name = identity.get('display_name')
    if display_name and not _is_id_derived(display_name, cid) and display_name != profile.display_name:
        profile.display_name = display_name
        dirty = True
    # get_identity's placeholder, sent when the request names no email.
    email = identity.get('email')
    if email and email != f'{cid}@example.com' and email != profile.email:
        profile.email = email
        dirty = True
    avatar_url = identity.get('avatar_url')
    if avatar_url and avatar_url != profile.avatar_url:
        profile.avatar_url = avatar_url
        dirty = True
    if payload is not None and 'bio' in payload:
        profile.bio = str(payload.get('bio', '')).strip()
        dirty = True
    if dirty:
        try:
            with transaction.atomic():
                profile.save()
        except IntegrityError as exc:
            raise UsernameConflict() from exc
    return profile


def get_profile_by_username(username: str) -> Profile | None:
    try:
        return Profile.objects.get(username=username)
    except Profile.DoesNotExist:
        return None


def _profile_summary_from_identity(identity: dict) -> dict:
    profile = Profile.objects.filter(clerk_user_id=identity['clerk_user_id']).first()
    if profile is not None:
        return profile.to_dict()

    return {
        'clerk_user_id': identity['clerk_user_id'],
        'email': identity.get('email', ''),
        'username': identity.get('username', ''),
        'display_name': identity.get('display_name', ''),
        'avatar_url': identity.get('avatar_url', ''),
        'bio': '',
        'created_at': '',
        'updated_at': '',
    }


@csrf_exempt
def bootstrap_view(request):
    # POST /api/auth/bootstrap/ - create or sync the local user after Clerk login.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    try:
        payload = parse_json_request_strict(request)
    except MalformedJSON as exc:
        return JsonResponse({'detail': str(exc)}, status=400)

    identity = get_identity(request, payload)
    if not is_authenticated(identity):
        # Without this, an anonymous caller creates/overwrites one shared
        # blank-id profile that every other anonymous /me reads back (QA ISSUE-1).
        return JsonResponse({'detail': 'Authentication required.'}, status=401)

    try:
        profile = upsert_profile(identity, payload)
    except UsernameConflict:
        return username_conflict_response()
    return JsonResponse(response_envelope('bootstrap', {'profile': profile.to_dict()}), status=200)


def me_view(request):
    # GET /api/auth/me/ - return the current authenticated user and profile summary.
    if request.method != 'GET':
        return _method_not_allowed('GET')

    identity = get_identity(request)
    return JsonResponse(
        response_envelope(
            'me',
            {
                'profile': _profile_summary_from_identity(identity),
                'is_admin': AdminUser.is_admin_for(identity['clerk_user_id']),
            },
        ),
        status=200,
    )


@csrf_exempt
def profile_me_view(request):
    # GET /api/auth/profile/me/ or PATCH /api/auth/profile/me/ - read/update my profile.
    if request.method == 'GET':
        identity = get_identity(request)
        return JsonResponse(response_envelope('profile', {'profile': _profile_summary_from_identity(identity)}), status=200)

    if request.method == 'PATCH':
        payload = parse_json_request(request)
        identity = get_identity(request, payload)
        if not is_authenticated(identity):
            return JsonResponse({'detail': 'Authentication required.'}, status=401)
        try:
            profile = upsert_profile(identity, payload)
        except UsernameConflict:
            return username_conflict_response()
        return JsonResponse(response_envelope('profile', {'profile': profile.to_dict()}), status=200)

    return _method_not_allowed('GET', 'PATCH')


def profile_detail_view(request, username):
    # GET /api/auth/profiles/<username>/ - load a public profile by username.
    if request.method != 'GET':
        return _method_not_allowed('GET')

    profile = get_profile_by_username(username)
    if profile is None:
        return JsonResponse({'detail': f'Profile {username} not found.'}, status=404)

    return JsonResponse(response_envelope('profile', {'profile': profile.to_public_dict()}), status=200)
