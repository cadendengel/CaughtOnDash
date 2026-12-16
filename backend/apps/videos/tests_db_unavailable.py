"""A database outage answers a fast JSON 503, not a hang or an HTML 500.

A paused Supabase made each request wait with no limit for a connection,
holding one of the eight ASGI threads, and once it failed every endpoint
answered Django's HTML 500. settings.py now sets a Postgres connect_timeout
and caughtondash.middleware turns OperationalError/InterfaceError into a
JSON 503 with Retry-After.

These live under apps/videos for the same reason as tests_db_pool.py and
tests_health.py: `manage.py test apps` only discovers tests inside apps/.
"""

import json
import os
import subprocess
import sys
from unittest import mock

from django.conf import settings
from django.db import InterfaceError, OperationalError
from django.test import Client, SimpleTestCase

POSTGRES_URL = 'postgresql://u:p@host.pooler.supabase.com:6543/postgres'


class ConnectTimeoutSettingTests(SimpleTestCase):
    """Resolve settings the way production does, with a Postgres DATABASE_URL."""

    def _db_settings(self, extra_env=None):
        env = {
            **os.environ,
            'DEBUG': 'true',
            'SECRET_KEY': 'test-only',
            'DATABASE_URL': POSTGRES_URL,
        }
        env.pop('DB_CONNECT_TIMEOUT', None)
        env.pop('DB_CONN_MAX_AGE', None)
        if extra_env:
            env.update(extra_env)
        code = (
            'import django, json, os; '
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'caughtondash.settings'); "
            'django.setup(); '
            'from django.conf import settings; '
            "db = settings.DATABASES['default']; "
            "print(json.dumps({'connect_timeout': db['OPTIONS'].get('connect_timeout'), "
            "'prepare_threshold': db['OPTIONS'].get('prepare_threshold', 'missing'), "
            "'conn_max_age': db['CONN_MAX_AGE']}))"
        )
        out = subprocess.run(
            [sys.executable, '-c', code], capture_output=True, text=True, timeout=60, env=env,
        )
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_default_connect_timeout_is_five_seconds(self):
        self.assertEqual(self._db_settings()['connect_timeout'], 5)

    def test_env_override_is_respected(self):
        self.assertEqual(self._db_settings({'DB_CONNECT_TIMEOUT': '12'})['connect_timeout'], 12)

    def test_existing_pooler_settings_are_unchanged(self):
        db = self._db_settings()
        self.assertIsNone(db['prepare_threshold'])
        self.assertEqual(db['conn_max_age'], 0)

    def test_sqlite_test_database_has_no_connect_timeout(self):
        # sqlite3.connect() rejects unknown keyword arguments.
        self.assertNotIn('connect_timeout', settings.DATABASES['default'].get('OPTIONS', {}))


class DatabaseUnavailableResponseTests(SimpleTestCase):
    ORIGIN = 'http://localhost:5173'

    def _get_feed(self, error, client=None):
        client = client or self.client
        with mock.patch('apps.feed.views.Video.objects') as objects:
            objects.filter.side_effect = error
            return client.get('/api/feed/', HTTP_ORIGIN=self.ORIGIN)

    def assert_database_unavailable(self, response):
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(response['Retry-After'], '10')
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(
            response.json(),
            {
                'detail': 'Service temporarily unavailable. Please retry shortly.',
                'code': 'database_unavailable',
            },
        )

    def test_operational_error_answers_json_503(self):
        with self.assertLogs('caughtondash.middleware', level='WARNING') as logs:
            response = self._get_feed(OperationalError('connection timeout expired'))

        self.assert_database_unavailable(response)
        self.assertNotIn(b'connection timeout expired', response.content)
        self.assertEqual(len(logs.records), 1)
        self.assertNotIn('connection timeout expired', logs.output[0])

    def test_the_503_carries_cors_headers(self):
        with self.assertLogs('caughtondash.middleware', level='WARNING'):
            response = self._get_feed(OperationalError('connection timeout expired'))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response['Access-Control-Allow-Origin'], self.ORIGIN)

    def test_interface_error_answers_the_same_503(self):
        with self.assertLogs('caughtondash.middleware', level='WARNING'):
            response = self._get_feed(InterfaceError('connection already closed'))

        self.assert_database_unavailable(response)
        self.assertNotIn(b'connection already closed', response.content)

    def test_other_exceptions_keep_the_500(self):
        client = Client(raise_request_exception=False)
        with self.assertLogs('django.request', level='ERROR'):
            response = self._get_feed(ValueError('boom'), client=client)

        self.assertEqual(response.status_code, 500)
        self.assertNotIn(b'database_unavailable', response.content)
