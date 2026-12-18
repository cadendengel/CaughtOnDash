"""Worker API auth: 503 when WORKER_API_TOKEN is not configured, 401 otherwise."""

import os
from unittest import mock

from django.test import Client, SimpleTestCase, TestCase

from apps.videos.worker_auth import is_valid_worker_token, worker_token_configured

URL = '/api/videos/worker/jobs/next/'
TOKEN = 'correct-worker-token'


def _env_without_token():
    env = {k: v for k, v in os.environ.items() if k != 'WORKER_API_TOKEN'}
    return mock.patch.dict(os.environ, env, clear=True)


class WorkerTokenUnsetTests(TestCase):
    def test_bearer_token_answers_503_not_500(self):
        with _env_without_token(), self.assertLogs('apps.videos.worker_auth', 'WARNING') as logs:
            response = Client().get(URL, HTTP_AUTHORIZATION='Bearer anything')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {
            'error': 'Service Unavailable',
            'detail': 'The worker API is not configured on this server.',
        })
        self.assertEqual(len(logs.records), 1)
        self.assertIn('WORKER_API_TOKEN', logs.output[0])
        self.assertNotIn('anything', logs.output[0])

    def test_no_header_answers_503(self):
        with _env_without_token():
            response = Client().get(URL)
        self.assertEqual(response.status_code, 503)

    def test_blank_token_answers_503(self):
        with mock.patch.dict(os.environ, {'WORKER_API_TOKEN': '   '}):
            response = Client().get(URL, HTTP_AUTHORIZATION='Bearer    ')
        self.assertEqual(response.status_code, 503)


class WorkerTokenSetTests(TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {'WORKER_API_TOKEN': TOKEN})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_wrong_token_is_401(self):
        response = Client().get(URL, HTTP_AUTHORIZATION='Bearer wrong')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()['detail'], 'Invalid or missing worker API token.')

    def test_no_header_is_401(self):
        self.assertEqual(Client().get(URL).status_code, 401)

    def test_malformed_header_is_401(self):
        response = Client().get(URL, HTTP_AUTHORIZATION=f'Token {TOKEN}')
        self.assertEqual(response.status_code, 401)

    def test_correct_token_reaches_the_view(self):
        response = Client().get(URL, HTTP_AUTHORIZATION=f'Bearer {TOKEN}')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['job'])


class IsValidWorkerTokenTests(SimpleTestCase):
    def test_never_raises_and_is_false_when_unset(self):
        with _env_without_token():
            self.assertFalse(worker_token_configured())
            self.assertFalse(is_valid_worker_token('anything'))

    def test_true_only_for_the_configured_token(self):
        with mock.patch.dict(os.environ, {'WORKER_API_TOKEN': TOKEN}):
            self.assertTrue(is_valid_worker_token(TOKEN))
            self.assertFalse(is_valid_worker_token(TOKEN + 'x'))
