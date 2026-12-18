"""Environment parsing for settings, kept here so it can be unit tested.

The rule these follow: an unset or malformed variable must fail *closed*. A
missing DEBUG flag should not produce a debug server, and a missing SECRET_KEY
should not silently fall back to a value published in the repository.
"""

from __future__ import annotations

import os

from django.core.exceptions import ImproperlyConfigured

TRUTHY = {'1', 'true', 'yes', 'on'}
FALSEY = {'0', 'false', 'no', 'off', ''}

# Kept only for local development; refused whenever DEBUG is off.
INSECURE_SECRET_KEY = 'django-insecure-change-me'


def get_bool(name: str, default: bool = False, environ: dict | None = None) -> bool:
    """Parse a boolean env var, failing closed on anything unrecognised."""
    environ = os.environ if environ is None else environ
    raw = environ.get(name)

    if raw is None:
        return default

    value = raw.strip().lower()
    if value in TRUTHY:
        return True
    if value in FALSEY:
        return False

    # A typo like DEBUG=Ture must not read as True.
    raise ImproperlyConfigured(
        f'{name} must be a boolean (one of {sorted(TRUTHY | FALSEY - {""})}), got {raw!r}.'
    )


def get_int(name: str, default: int, environ: dict | None = None) -> int:
    """An integer setting, refusing a value that is not one.

    Falling back to the default on a typo would hide the mistake: a
    misconfigured connection lifetime looks like nothing at all until the
    connection pool runs out under load.
    """
    source = environ if environ is not None else os.environ
    raw = source.get(name)
    if raw is None or raw.strip() == '':
        return default

    try:
        return int(raw.strip())
    except ValueError:
        raise ImproperlyConfigured(
            f'{name} must be an integer, got {raw!r}.'
        ) from None


def get_secret_key(debug: bool, environ: dict | None = None) -> str:
    """Return SECRET_KEY, refusing to run with a known value outside DEBUG."""
    environ = os.environ if environ is None else environ
    secret_key = (environ.get('SECRET_KEY') or '').strip()

    if debug:
        return secret_key or INSECURE_SECRET_KEY

    if not secret_key:
        raise ImproperlyConfigured(
            'SECRET_KEY must be set when DEBUG is off. Refusing to start with a '
            'default key, which would make session and password-reset tokens '
            'forgeable by anyone who has read the source.'
        )

    if secret_key == INSECURE_SECRET_KEY:
        raise ImproperlyConfigured(
            'SECRET_KEY is still the development placeholder. Set a real secret '
            'before running with DEBUG off.'
        )

    return secret_key


def get_require_clerk_jwt(
    debug: bool, running_tests: bool, issuer: str, environ: dict | None = None
) -> bool:
    """Whether a verified Clerk token is the only accepted identity.

    Defaults to on whenever DEBUG is off. Outside DEBUG (and the test runner,
    which is exempt exactly as get_secret_key is) the flag cannot be turned off
    and CLERK_ISSUER must be set: with the flag off the forgeable
    X-Clerk-User-Id header is trusted, and without an issuer no token can be
    verified.
    """
    exempt = debug or running_tests
    # Parsed first, so a typo such as 'ture' is refused even with DEBUG on.
    required = get_bool('REQUIRE_CLERK_JWT', default=not exempt, environ=environ)

    if exempt:
        return required

    if not required:
        raise ImproperlyConfigured(
            'REQUIRE_CLERK_JWT is off while DEBUG is off. Set REQUIRE_CLERK_JWT '
            'to true or leave it unset: with it off the forgeable X-Clerk-User-Id '
            'header is trusted, so anyone could act as any user.'
        )

    if not (issuer or '').strip():
        raise ImproperlyConfigured(
            'CLERK_ISSUER must be set when DEBUG is off. Set it to the Clerk '
            'Frontend API origin (e.g. https://<slug>.clerk.accounts.dev); '
            'without it no session token can be verified.'
        )

    return True


def check_worker_api_token(
    debug: bool, running_tests: bool, environ: dict | None = None
) -> None:
    """Refuse to start without WORKER_API_TOKEN unless DEBUG or the test runner.

    Without it every worker API request is answered 503, so a non-debug server
    that lacks the token is misconfigured. worker_auth still reads the variable
    from os.environ per request; this only validates at startup.
    """
    if debug or running_tests:
        return

    environ = os.environ if environ is None else environ
    if not (environ.get('WORKER_API_TOKEN') or '').strip():
        raise ImproperlyConfigured(
            'WORKER_API_TOKEN must be set when DEBUG is off. It is the shared '
            'bearer token of the desktop worker API; without it every worker '
            'request is refused.'
        )


def get_allowed_hosts(debug: bool, environ: dict | None = None) -> list[str]:
    """Hosts Django will serve.

    Falls back to loopback rather than an empty list so local development works
    with DEBUG off, while a real deployment must name its own host explicitly --
    an unset variable then fails closed with a 400 rather than serving anyone.
    """
    environ = os.environ if environ is None else environ
    raw = environ.get('DJANGO_ALLOWED_HOSTS', '')
    hosts = [host.strip() for host in raw.split(',') if host.strip()]

    if hosts:
        return hosts

    return ['localhost', '127.0.0.1', '[::1]']
