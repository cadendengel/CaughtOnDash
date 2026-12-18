"""A worker POST whose body is not a JSON object answers 400, never 500.

Every worker POST view parses its body through one helper, so a list, null, a
number or a string is refused the same way everywhere, and refused requests
write nothing.
"""

import json
from unittest import mock

from django.test import Client, TestCase

from apps.videos.models import Video

WORKER_TOKEN = 'test-worker-token'
NOT_AN_OBJECT = {'error': 'JSON body must be an object'}


@mock.patch.dict('os.environ', {'WORKER_API_TOKEN': WORKER_TOKEN})
class WorkerJsonBodyTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.auth = {'HTTP_AUTHORIZATION': f'Bearer {WORKER_TOKEN}'}
        self.video = Video.objects.create(
            owner_clerk_user_id='user_owner',
            title='Clip',
            status='ready',
            visibility='public',
            approval_status='pending_review',
            analysis_status='pending',
        )
        self.base = '/api/videos/worker/'
        self.job = f'{self.base}jobs/{self.video.id}/'

    def _post_raw(self, path, raw):
        return self.client.post(path, data=raw, content_type='application/json', **self.auth)

    def _post(self, path, body):
        return self._post_raw(path, json.dumps(body))

    def _snapshot(self):
        return list(Video.objects.order_by('id').values())

    # The three views that used to answer 500.

    def test_array_body_is_400_on_the_three_formerly_crashing_endpoints(self):
        paths = [
            f'{self.base}jobs/reorder/',
            f'{self.job}approval/',
            f'{self.base}jobs/requeue-stale/',
        ]
        before = self._snapshot()
        for path in paths:
            with self.subTest(path=path):
                response = self._post(path, [1, 2])
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), NOT_AN_OBJECT)
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(Video.objects.get().approval_status, 'pending_review')

    def test_null_number_and_string_bodies_are_400(self):
        paths = [
            f'{self.base}jobs/reorder/',
            f'{self.job}approval/',
            f'{self.base}jobs/requeue-stale/',
        ]
        before = self._snapshot()
        for path in paths:
            for body in (None, 5, 'x', True):
                with self.subTest(path=path, body=body):
                    response = self._post(path, body)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json(), NOT_AN_OBJECT)
        self.assertEqual(self._snapshot(), before)

    # The views a serializer already protected now use the helper's answer.

    def test_array_body_is_400_on_every_other_worker_post(self):
        paths = [
            f'{self.base}heartbeat/',
            f'{self.job}claim/',
            f'{self.job}progress/',
            f'{self.job}complete/',
            f'{self.job}fail/',
            f'{self.job}cancel/',
        ]
        before = self._snapshot()
        for path in paths:
            with self.subTest(path=path):
                response = self._post(path, [1, 2])
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), NOT_AN_OBJECT)
        self.assertEqual(self._snapshot(), before)

    # Unparsable and empty bodies.

    def test_malformed_json_is_invalid_json_on_every_worker_post(self):
        paths = [
            f'{self.base}heartbeat/',
            f'{self.base}jobs/reorder/',
            f'{self.base}jobs/requeue-stale/',
            f'{self.job}approval/',
            f'{self.job}claim/',
            f'{self.job}progress/',
            f'{self.job}complete/',
            f'{self.job}fail/',
            f'{self.job}cancel/',
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self._post_raw(path, 'not json')
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {'error': 'Invalid JSON'})

    def test_bad_utf8_is_invalid_json(self):
        response = self._post_raw(f'{self.base}jobs/reorder/', b'\xff\xfe{')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'Invalid JSON'})

    def test_empty_body_on_requeue_stale_asks_for_the_version(self):
        response = self._post_raw(f'{self.base}jobs/requeue-stale/', '')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'analyzer_version is required'})

    def test_empty_body_elsewhere_is_still_invalid_json(self):
        response = self._post_raw(f'{self.base}jobs/reorder/', '')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'Invalid JSON'})

    # Valid object bodies are unchanged.

    def test_valid_reorder_is_200(self):
        response = self._post(f'{self.base}jobs/reorder/', {'video_ids': [str(self.video.id)]})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])

    def test_valid_approval_is_200(self):
        response = self._post(f'{self.job}approval/', {'approve': True})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.approval_status, 'approved')

    def test_object_body_missing_fields_keeps_its_own_validation_error(self):
        response = self._post(f'{self.job}approval/', {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'approve must be provided as a boolean'})

        response = self._post(f'{self.base}jobs/requeue-stale/', {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'analyzer_version is required'})

        response = self._post(f'{self.job}claim/', {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'Invalid claim data')

    def test_valid_claim_still_works(self):
        self.video.approval_status = 'approved'
        self.video.save()
        response = self._post(self.job + 'claim/', {'worker_id': 'w1', 'worker_name': 'W'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
