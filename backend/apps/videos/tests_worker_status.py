import json
import uuid
from datetime import datetime, timezone as dt_timezone
from unittest import mock

from django.test import Client, TestCase

from apps.videos.models import Video, Worker

WORKER_TOKEN = 'test-worker-token'
STATUS_URL = '/api/videos/worker/status/'


@mock.patch.dict('os.environ', {'WORKER_API_TOKEN': WORKER_TOKEN})
class WorkerStatusTests(TestCase):
    """GET /api/videos/worker/status/ answers the stored Worker row."""

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.auth = {'HTTP_AUTHORIZATION': f'Bearer {WORKER_TOKEN}'}

    def test_returns_the_stored_worker_row(self):
        job_id = uuid.UUID('11111111-1111-1111-1111-111111111111')
        seen = datetime(2026, 12, 18, 10, 0, tzinfo=dt_timezone.utc)
        Worker.objects.create(
            id='w1', name='W1', status='processing', current_job=job_id, last_seen_at=seen,
        )

        response = self.client.get(STATUS_URL, {'worker_id': 'w1'}, **self.auth)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            'worker_id': 'w1',
            'status': 'processing',
            'last_seen_at': '2026-12-18T10:00:00+00:00',
            'current_job_id': '11111111-1111-1111-1111-111111111111',
        })

    def test_heartbeat_is_visible_through_the_status_route(self):
        video = Video.objects.create(
            owner_clerk_user_id='local-test-user',
            title='Status heartbeat',
            status='ready',
            approval_status='approved',
            analysis_status='processing',
        )
        beat = self.client.post(
            '/api/videos/worker/heartbeat/',
            data=json.dumps({
                'worker_id': 'w2',
                'worker_name': 'W2',
                'status': 'processing',
                'current_job_id': str(video.id),
            }),
            content_type='application/json',
            **self.auth,
        )
        self.assertEqual(beat.status_code, 200)

        response = self.client.get(STATUS_URL, {'worker_id': 'w2'}, **self.auth)

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['worker_id'], 'w2')
        self.assertEqual(body['status'], 'processing')
        self.assertEqual(body['current_job_id'], str(video.id))
        self.assertIsNotNone(body['last_seen_at'])

    def test_row_without_heartbeat_answers_with_nulls(self):
        Worker.objects.create(id='w3', name='W3')

        response = self.client.get(STATUS_URL, {'worker_id': 'w3'}, **self.auth)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            'worker_id': 'w3',
            'status': 'offline',
            'last_seen_at': None,
            'current_job_id': None,
        })

    def test_missing_blank_and_unknown_worker_id_are_refused_without_creating_a_row(self):
        before = Worker.objects.count()

        missing = self.client.get(STATUS_URL, **self.auth)
        blank = self.client.get(STATUS_URL, {'worker_id': ' '}, **self.auth)
        unknown = self.client.get(STATUS_URL, {'worker_id': 'nope'}, **self.auth)

        self.assertEqual(missing.status_code, 400)
        self.assertIn('error', missing.json())
        self.assertEqual(blank.status_code, 400)
        self.assertIn('error', blank.json())
        self.assertEqual(unknown.status_code, 404)
        self.assertIn('error', unknown.json())
        self.assertEqual(Worker.objects.count(), before)

    def test_requires_the_worker_token(self):
        Worker.objects.create(id='w1', name='W1')

        no_header = self.client.get(STATUS_URL, {'worker_id': 'w1'})
        wrong = self.client.get(
            STATUS_URL, {'worker_id': 'w1'}, HTTP_AUTHORIZATION='Bearer wrong-token',
        )

        self.assertEqual(no_header.status_code, 401)
        self.assertEqual(wrong.status_code, 401)

    def test_only_get_is_allowed(self):
        # The route is not csrf_exempt, so skip CSRF to reach the method check.
        response = Client().post(
            STATUS_URL, data='{}', content_type='application/json', **self.auth,
        )
        self.assertEqual(response.status_code, 405)
