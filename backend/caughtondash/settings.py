"""Django settings for the CaughtOnDash backend.

Configures the apps, middleware, database, static files, transport security,
CORS, the WebSocket channel layer, Clerk verification and incident encryption
keys. The database is SQLite locally and Supabase Postgres when DATABASE_URL is
set (tests always use in-memory SQLite). Secrets fail closed through
caughtondash/env.py: DEBUG defaults off, and with it off a missing or
placeholder SECRET_KEY stops startup.
"""

from pathlib import Path
import sys
import os

from dotenv import load_dotenv
import dj_database_url
from corsheaders.defaults import default_headers

from caughtondash.env import (
    check_worker_api_token,
    get_allowed_hosts,
    get_bool,
    get_int,
    get_require_clerk_jwt,
    get_secret_key,
)

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

# These fail closed: DEBUG defaults off, and with DEBUG off a missing or
# placeholder SECRET_KEY raises rather than falling back to a value that is
# published in this repository. See caughtondash/env.py.
DEBUG = get_bool('DEBUG', default=False)

# The test runner needs a key but must not require a production secret to be
# present, so it is allowed the development placeholder. This only ever applies
# to `manage.py test`, never to a served process.
RUNNING_TESTS = 'test' in sys.argv

SECRET_KEY = get_secret_key(DEBUG or RUNNING_TESTS)
ALLOWED_HOSTS = get_allowed_hosts(DEBUG)

INSTALLED_APPS = [
    # daphne must precede staticfiles: it replaces runserver with an ASGI one,
    # so WebSockets work locally without a separate server.
    'daphne',
    'channels',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    'rest_framework',
    'corsheaders',
    'apps.accounts',
    'apps.videos',
    'apps.feed',
    'apps.incidents',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    # After CORS so its 503 still carries Access-Control-Allow-Origin.
    'caughtondash.middleware.DatabaseUnavailableMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'caughtondash.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'caughtondash.wsgi.application'
ASGI_APPLICATION = 'caughtondash.asgi.application'

# Database configuration: use DATABASE_URL for production (Supabase PostgreSQL, pooler URL),
# otherwise fall back to local sqlite3 for development.
DATABASE_URL = os.getenv('DATABASE_URL')
if DATABASE_URL:
    # conn_max_age=0: close the connection at the end of each request.
    #
    # Persistent connections made sense under gunicorn, where one worker with a
    # few threads held a few connections. Under daphne every sync ORM call runs
    # in asgiref's thread pool -- up to min(32, cpu+4) threads -- and each
    # thread keeps its own connection alive for the full conn_max_age. Against
    # Supabase's session pooler, which allows 15 clients, that exhausts the pool
    # and every request then fails with EMAXCONNSESSION.
    #
    # There is also nothing to gain here: the session pooler *is* the connection
    # pool, so holding Django-side connections open duplicates it while
    # competing for the same 15 slots.
    #
    # ASGI_THREADS caps the pool as a second line of defence, so the worst case
    # is bounded even if something re-enables persistent connections later.
    #
    # This 0 is the intended value -- but for a long time it did NOT take effect:
    # a stale "connection pooling" block further down unconditionally set
    # CONN_MAX_AGE=600 (its guard tested OPTIONS, where CONN_MAX_AGE never
    # lives). So every connection was actually held for ten minutes, and under
    # daphne each in-flight request's connection is held that whole time. Under
    # load they accumulate until the pooler's client cap is hit -- 15 on the
    # session pooler (EMAXCONNSESSION), 200 on the transaction pooler (EMAXCONN)
    # -- and every endpoint 5xxs. That override is now removed (QA ISSUE-6), so
    # this value finally governs. Keep it 0; DB_CONN_MAX_AGE can override it for
    # deliberate experiments on the transaction pooler.
    DATABASES = {
        'default': dj_database_url.parse(
            DATABASE_URL,
            engine='django.db.backends.postgresql',
            conn_max_age=get_int('DB_CONN_MAX_AGE', 0),
        )
    }

    # Settings required by Supabase's transaction pooler (port 6543).
    #
    # The session pooler on 5432 caps clients at 15 -- a hard ceiling shared by
    # the web app, the desktop worker and every browser. Hitting it fails every
    # request with EMAXCONNSESSION, and no amount of connection hygiene raises
    # the limit. The transaction pooler has no such cap, but it hands each
    # statement a different backend, so anything that assumes a persistent
    # server-side session breaks:
    #
    # - prepared statements are cached per session, and psycopg reuses them by
    #   name; on a different backend that name does not exist
    # - server-side cursors live in the session that opened them
    #
    # Harmless on the session pooler too, so they are unconditional rather than
    # keyed off the port -- one behaviour regardless of which URL is configured.
    DATABASES['default'].setdefault('OPTIONS', {})
    DATABASES['default']['OPTIONS']['prepare_threshold'] = None
    # A paused or unreachable database otherwise makes each connection attempt
    # wait with no limit, holding one of the ASGI_THREADS per request. Postgres
    # only: sqlite3 rejects unknown options.
    DATABASES['default']['OPTIONS']['connect_timeout'] = get_int('DB_CONNECT_TIMEOUT', 5)
    DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
            'OPTIONS': {
                # The desktop worker reports progress while the browser is also
                # reading, and SQLite serialises writers. Without these, a job
                # that reports progress every few percent produces a steady
                # trickle of "database is locked" 500s locally. WAL lets readers
                # continue during a write, and the timeout waits for a busy
                # writer instead of failing instantly.
                #
                # Local development only; production uses Postgres.
                'timeout': 20,
                'init_command': 'PRAGMA journal_mode=WAL;',
                # IMMEDIATE takes the write lock at BEGIN. The default defers it,
                # so a transaction that reads and then writes must upgrade its
                # lock mid-flight -- and an upgrade that loses the race fails
                # instantly with SQLITE_BUSY, which 'timeout' cannot wait out.
                # Every worker write (claim, progress, complete) has that shape.
                'transaction_mode': 'IMMEDIATE',
            },
        }
    }

# Keep automated tests isolated from the managed Postgres instance so they do not
# leave behind open sessions or depend on external cleanup behavior.
if 'test' in sys.argv:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': ':memory:',
        }
    }

# NOTE: a block here used to force CONN_MAX_AGE=600 unconditionally -- its guard
# checked OPTIONS, but CONN_MAX_AGE is a top-level key, so the guard was always
# true. That silently overrode the conn_max_age set above and held every
# connection for ten minutes, which is the root cause of the pooler-exhaustion
# outages (QA ISSUE-6). CONN_MAX_AGE is now set once, above, from
# conn_max_age -- do not re-assign it here.

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Transport security. Only applied with DEBUG off so local http:// development
# keeps working; secure cookies over plain http would simply never be sent.
if not DEBUG:
    # Render (and Cloudflare in front of it) terminate TLS and forward over
    # http, so Django needs this header to know the original request was https.
    # Without it, is_secure() is False and any redirect below would loop.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

    # Opt-in, because both can lock you out of a misconfigured deployment:
    # a redirect loop if the proxy header is wrong, and a browser-cached HSTS
    # policy that outlives the mistake. Enable once https is known good.
    SECURE_SSL_REDIRECT = get_bool('SECURE_SSL_REDIRECT', default=False)
    SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '0'))
    if SECURE_HSTS_SECONDS:
        SECURE_HSTS_INCLUDE_SUBDOMAINS = get_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', default=True)
        SECURE_HSTS_PRELOAD = get_bool('SECURE_HSTS_PRELOAD', default=False)

_default_cors_origins = 'http://localhost:5173,https://caught-on-dash.vercel.app'
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv('CORS_ALLOWED_ORIGINS', _default_cors_origins).split(',')
    if origin.strip()
]

# WebSocket delivery of analysis state.
#
# InMemoryChannelLayer works because this runs as a single process: Render's
# free tier is one instance and daphne runs one process. It breaks silently
# across processes, so scaling past one process means moving to Redis.
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels.layers.InMemoryChannelLayer',
    },
}

# Clerk server-side secret, used by the sync_profiles_from_clerk management command.
# Read through settings (not os.getenv directly) so tests can override it.
CLERK_SECRET_KEY = os.getenv('CLERK_SECRET_KEY', '')

# Clerk session-token verification.
# CLERK_ISSUER is the Frontend API origin, e.g. https://<slug>.clerk.accounts.dev
# Its JWKS document is fetched from <issuer>/.well-known/jwks.json.
CLERK_ISSUER = os.getenv('CLERK_ISSUER', '').strip().rstrip('/')

# When True, a verified bearer token is the ONLY accepted identity and the
# X-Clerk-User-Id header is ignored. It defaults to on whenever DEBUG is off, and
# with DEBUG off startup refuses the flag off or an empty CLERK_ISSUER: the header
# is trivially forgeable, so its fallback exists only for DEBUG-on local
# development and QA. `manage.py test` is exempt, as for get_secret_key. See
# caughtondash/env.py.
REQUIRE_CLERK_JWT = get_require_clerk_jwt(DEBUG, RUNNING_TESTS, CLERK_ISSUER)

# With DEBUG off (and outside `manage.py test`) a missing or blank
# WORKER_API_TOKEN refuses to start. worker_auth reads the variable from
# os.environ per request; this only checks it at startup.
check_worker_api_token(DEBUG, RUNNING_TESTS)

# Fernet keys for incident details (other-party names, licence numbers, notes),
# comma-separated, newest first. Unset leaves the rest of the site working and
# refuses to read or store those fields -- see apps/incidents/crypto.py.
INCIDENT_ENCRYPTION_KEYS = [
    key.strip() for key in os.getenv('INCIDENT_ENCRYPTION_KEYS', '').split(',') if key.strip()
]

# Largest video file accepted by POST /api/videos/upload/, in bytes. The default
# is the Supabase free plan's object limit; raise it only with the bucket's.
MAX_UPLOAD_BYTES = get_int('MAX_UPLOAD_BYTES', 50 * 1024 * 1024)

# Visitors get a clip only after its owner approved the finished copy
# (apps.videos.media.visitors_may_play). That hides every older clip until then:
# README.md has the steps. 'false' turns it off, which shows visitors every
# finished copy, approved or not.
REQUIRE_COPY_APPROVAL = get_bool('REQUIRE_COPY_APPROVAL', default=True)

CORS_ALLOW_HEADERS = list(default_headers) + [
    'x-clerk-user-id',
    'x-skip-view-count',
]
# Response headers the frontend (another origin) may read. Browsers hide every
# non-safelisted header from cross-origin code unless it is listed here; the
# feed reads Retry-After on a 503 to time its next retry.
CORS_EXPOSE_HEADERS = ['Retry-After']

REST_FRAMEWORK = {
    # No DRF authentication classes are configured: identity is resolved per
    # view by get_identity in apps/store.py, from a Clerk token verified in
    # apps/accounts/jwt_auth.py (see REQUIRE_CLERK_JWT for the header fallback).
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.AllowAny'],
}
