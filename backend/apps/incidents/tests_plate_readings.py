"""Plates read from a clip: who may ask, see and delete, and what is left where afterwards."""

import json
from datetime import timedelta
from io import BytesIO
from unittest import mock
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.utils import timezone

from apps import storage
from apps.incidents.crypto import generate_key
from apps.incidents.models import IncidentAccessLog, PlateReading
from apps.incidents.plate_readings import remove_pictures
from apps.incidents.tests_export import _body
from apps.videos.cleanup import delete_video_storage
from apps.videos.models import Video
from apps.videos.tests_visitor_copies import (
    ADMIN,
    ORIGINAL,
    OWNER,
    STRANGER,
    TOKEN,
    CopyTestCase,
    sha256,
)

EVIDENCE = 'incident-evidence'
PLATE = 'AB12CD'
PICTURE = b'\xff\xd8\xffplate picture'
RESULT = {'checked_seconds': 30.0, 'plates': [{'text': PLATE, 't_seconds': 1.2, 'picture': 'plate-1.jpg'},
                                             {'text': 'X?77?Z', 't_seconds': 4, 'picture': 'plate-2.jpg'}]}


@override_settings(INCIDENT_ENCRYPTION_KEYS=[generate_key()])
class PlateTestCase(CopyTestCase):
    def setUp(self):
        super().setUp()
        self._patch(mock.patch.object(storage, 'SUPABASE_EVIDENCE_BUCKET', EVIDENCE))
        self.video = self.upload('public')

    def pictures(self):
        # The evidence bucket is the default of the storage calls, so the fake files it under None.
        return self.storage.paths(None)

    def plates(self, method='post', user=OWNER, video=None):
        headers = {'HTTP_X_CLERK_USER_ID': user} if user else {}
        return getattr(self.client, method)(f'/api/videos/{(video or self.video).id}/incident/plates/', **headers)

    def report(self, user=OWNER):
        return self.client.get(f'/api/videos/{self.video.id}/incident/', HTTP_X_CLERK_USER_ID=user)

    def state(self, user=OWNER):
        return self.report(user).json()['plate_reading']

    def work(self, path, body):
        return self.client.post(f'/api/videos/worker/plates/{path}', data=json.dumps(body),
                                content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {TOKEN}')

    def take(self, worker='pc-1'):
        return self.work('claim/', {'worker_id': worker}).json()['reading']

    def hand_in(self, claim_id, result=RESULT, pictures=(PICTURE, PICTURE), source=ORIGINAL):
        body = {'claim_id': claim_id, 'source_sha256': sha256(source),
                'result': result if isinstance(result, str) else json.dumps(result)}
        body.update({f'picture_{n}': SimpleUploadedFile('p.jpg', data) for n, data in enumerate(pictures, 1)})
        return self.client.post(f'/api/videos/worker/plates/{self.video.id}/', body,
                                HTTP_AUTHORIZATION=f'Bearer {TOKEN}')

    def read(self):
        self.assertEqual(self.plates().status_code, 200)
        response = self.hand_in(self.take()['claim_id'])
        self.assertEqual(response.status_code, 200, response.content)


class OwnerTests(PlateTestCase):
    def test_nothing_is_read_until_the_owner_asks(self):
        self.assertEqual(self.state(), {
            'status': '', 'error': '', 'checked_seconds': None, 'plates': [], 'can_request': True})
        self.assertIsNone(self.take())
        self.assertFalse(PlateReading.objects.exists())

    def test_ask_read_see_and_delete(self):
        answer = self.plates()
        self.assertEqual(answer.json()['plate_reading']['status'], 'pending')
        taken = self.take()
        self.assertIn(self.video.original_object_path, taken['video_url'])
        self.assertEqual(self.state()['status'], 'processing')
        self.assertEqual(self.hand_in(taken['claim_id']).status_code, 200)

        state = self.state()
        self.assertEqual((state['status'], state['checked_seconds'], state['can_request']), ('done', 30.0, False))
        self.assertEqual([(p['text'], p['t_seconds']) for p in state['plates']], [(PLATE, 1.2), ('X?77?Z', 4.0)])
        self.assertTrue(all(f'/signed/{EVIDENCE}/{self.video.id}/plates/' in p['url'] for p in state['plates']))
        self.assertEqual(len(self.pictures()), 2)

        self.assertEqual(self.plates('delete').status_code, 200)
        self.assertEqual((self.pictures(), PlateReading.objects.count()), ([], 0))
        self.assertEqual(self.plates('delete').status_code, 200)
        self.assertTrue(self.state()['can_request'])
        self.assertEqual(self.plates().json()['plate_reading']['status'], 'pending')
        self.assertEqual(
            set(IncidentAccessLog.objects.values_list('action', flat=True)), {'view', 'update', 'delete'})

    def test_asking_twice_waits_and_asking_for_a_finished_one_is_refused(self):
        self.plates()
        self.assertEqual(self.plates().json()['plate_reading']['status'], 'pending')
        self.hand_in(self.take()['claim_id'])
        self.assertEqual(self.plates().status_code, 409)
        self.assertEqual(self.state()['status'], 'done')

    def test_an_admin_sees_and_deletes_but_cannot_ask(self):
        self.assertEqual(self.plates(user=ADMIN).status_code, 403)
        self.read()
        self.assertEqual(self.state(ADMIN)['plates'][0]['text'], PLATE)
        self.assertEqual(self.plates('delete', ADMIN).status_code, 200)
        self.assertFalse(self.state(ADMIN)['can_request'])
        self.assertTrue(IncidentAccessLog.objects.filter(action='delete', as_admin=True).exists())

    def test_an_admin_can_ask_for_their_own_clip(self):
        Video.objects.filter(id=self.video.id).update(owner_clerk_user_id=ADMIN)
        self.assertEqual(self.plates(user=ADMIN).status_code, 200)

    def test_nobody_else_gets_in(self):
        self.read()
        for visibility in ('public', 'unlisted', 'private'):
            Video.objects.filter(id=self.video.id).update(visibility=visibility)
            for method in ('post', 'delete'):
                self.assertEqual(self.plates(method, STRANGER).status_code, 404)
                self.assertEqual(self.plates(method, None).status_code, 401)
            self.assertEqual(self.report(STRANGER).status_code, 404)
        self.assertEqual(len(self.pictures()), 2)
        self.assertEqual(self.plates('get').status_code, 405)

    def test_storage_that_refuses_to_delete_changes_nothing(self):
        self.read()
        self.storage.refuse = {'delete'}
        self.assertEqual(self.plates('delete').status_code, 502)
        self.assertEqual(len(self.state()['plates']), 2)

    def test_a_reading_shows_without_pictures_when_they_cannot_be_signed(self):
        self.read()
        self.storage.refuse = {'sign'}
        self.assertEqual([p['url'] for p in self.state()['plates']], [None, None])

    def test_without_keys_nothing_is_asked_for_or_stored(self):
        with override_settings(INCIDENT_ENCRYPTION_KEYS=[]):
            self.assertEqual(self.plates().status_code, 503)
        self.assertFalse(PlateReading.objects.exists())
        self.plates()
        claim = self.take()['claim_id']
        with override_settings(INCIDENT_ENCRYPTION_KEYS=[]):
            self.assertEqual(self.hand_in(claim).status_code, 503)
        self.assertEqual(self.pictures(), [])


class PrivacyTests(PlateTestCase):
    def test_the_plate_is_in_the_report_and_nowhere_else(self):
        self.make_copy(self.video)
        with self.assertLogs('apps', 'INFO') as logs:
            self.read()
            self.hand_in('', result=RESULT)
        self.assertNotIn(PLATE, '\n'.join(logs.output))
        self.assertIn(PLATE, self.report().content.decode())
        for user in (None, STRANGER, OWNER):
            for where, answer in self.visitor_answers(self.video, user).items():
                self.assertNotIn(PLATE, json.dumps(answer), where)
                self.assertNotIn('plate', json.dumps(answer), where)
        with connection.cursor() as cursor:
            cursor.execute('SELECT * FROM incidents_platereading')
            self.assertNotIn(PLATE, str(cursor.fetchall()))

    def test_the_evidence_package_does_not_hold_it(self):
        self.read()
        response = self.client.get(f'/api/videos/{self.video.id}/incident/export/', {'include': 'place,plates'},
                                   HTTP_X_CLERK_USER_ID=OWNER)
        with ZipFile(BytesIO(_body(response))) as package:
            for name in package.namelist():
                self.assertNotIn('plates/', name)
                content = package.read(name)
                self.assertNotIn(PLATE.encode(), content, name)
                self.assertNotIn(b'plate_reading', content, name)

    def test_a_refused_result_is_not_repeated(self):
        self.plates()
        claim = self.take()['claim_id']
        for result in ('SECRET1', json.dumps({'checked_seconds': 1, 'plates': [{'text': 'SECRET-1', 't_seconds': 1}]}),
                       json.dumps({'checked_seconds': 'SECRET1', 'plates': []})):
            response = self.hand_in(claim, result, [PICTURE])
            self.assertEqual(response.status_code, 409)
            self.assertNotIn('SECRET', response.content.decode())


class WorkerTests(PlateTestCase):
    def test_the_routes_need_the_token(self):
        for path in ('claim/', f'{self.video.id}/', f'{self.video.id}/fail/'):
            self.assertEqual(self.client.post(f'/api/videos/worker/plates/{path}').status_code, 401)

    def test_a_claim_is_given_once_and_again_after_it_ran_out(self):
        self.plates()
        first = self.take()['claim_id']
        self.assertIsNone(self.take('pc-2'))
        PlateReading.objects.update(claimed_at=timezone.now() - timedelta(minutes=31))
        second = self.take('pc-2')['claim_id']
        self.assertEqual(self.hand_in(first).status_code, 409)
        self.assertEqual(self.pictures(), [])
        self.assertEqual(self.hand_in(second).status_code, 200)
        self.assertEqual(self.hand_in(second).status_code, 409)
        self.assertEqual(len(self.pictures()), 2)

    def test_three_failures_end_it_with_a_fixed_code(self):
        self.plates()
        for error, stored, status in (('unreadable', 'unreadable', 'pending'), ('SECRET1', 'failed', 'pending'),
                                      ('too_long', 'too_long', 'failed')):
            response = self.work(f'{self.video.id}/fail/', {'claim_id': self.take()['claim_id'], 'error': error})
            self.assertEqual(response.json()['status'], status)
            self.assertEqual(self.state()['error'], stored)
            self.assertIsNone(self.take(), 'not at once')
            PlateReading.objects.filter(status='pending').update(claimed_at=timezone.now() - timedelta(minutes=11))
        self.assertTrue(self.state()['can_request'])
        self.assertEqual(self.plates().json()['plate_reading']['error'], '')
        self.assertIsNotNone(self.take())

    def test_a_worker_that_never_answers_ends_it_too(self):
        self.plates()
        for _ in range(3):
            self.assertIsNotNone(self.take())
            PlateReading.objects.update(claimed_at=timezone.now() - timedelta(minutes=31))
        self.assertIsNone(self.take())
        self.assertEqual((self.state()['status'], self.state()['error']), ('failed', 'not_finished'))

    def test_an_original_that_cannot_be_signed_costs_no_attempt(self):
        self.plates()
        self.storage.refuse = {'sign'}
        self.assertEqual(self.work('claim/', {'worker_id': 'pc-1'}).status_code, 502)
        self.assertEqual(PlateReading.objects.get().attempts, 0)

    def test_what_does_not_fit_is_refused_and_leaves_no_picture(self):
        self.plates()
        claim = self.take()['claim_id']
        one = {'text': PLATE, 't_seconds': 1}
        for plates, pictures in (
                ([one] * 11, [PICTURE] * 11), ([one], []), ([], [PICTURE]), ([one], [b'GIF89a']),
                ([{**one, 'text': 'ab12'}], [PICTURE]), ([{**one, 'text': 'AB1'}], [PICTURE]),
                ([{**one, 'text': 'AB12CD\n'}], [PICTURE]), ([{**one, 't_seconds': -1}], [PICTURE]),
                ([{**one, 't_seconds': float('nan')}], [PICTURE]), ([one], [PICTURE + b'x' * 1024 * 1024])):
            response = self.hand_in(claim, {'checked_seconds': 1, 'plates': plates}, pictures)
            self.assertIn(response.status_code, (400, 409))
        self.assertEqual(self.hand_in(claim, source=b'other').status_code, 409)
        self.assertEqual((self.pictures(), PlateReading.objects.get().pictures), ([], []))
        self.assertEqual(self.hand_in(claim, {'checked_seconds': 1, 'plates': []}, []).status_code, 200)
        self.assertEqual((self.state()['status'], self.state()['plates']), ('done', []))

    def test_a_clip_read_to_its_end_has_no_checked_length(self):
        for result in ({'plates': []}, {'checked_seconds': None, 'plates': []}):
            self.plates()
            response = self.hand_in(self.take()['claim_id'], result, [])
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual((self.state()['status'], self.state()['checked_seconds']), ('done', None))
            self.plates('delete')

    def test_a_deleted_clip_is_not_given_out_and_takes_no_result(self):
        self.plates()
        claim = self.take()['claim_id']
        Video.objects.update(deleted_at=timezone.now())
        self.assertEqual(self.hand_in(claim).status_code, 409)
        PlateReading.objects.update(status='pending', claimed_at=None)
        self.assertIsNone(self.take())


class LeftBehindTests(PlateTestCase):
    def during_upload(self, action):
        """Run `action` after the first picture is stored, while the result is being handed in."""
        self.plates()
        claim = self.take()['claim_id']
        real, waiting = self.storage.upload_private_bytes, [action]

        def upload(path, data, content_type=None, *, bucket=None):
            real(path, data, content_type, bucket=bucket)
            if bucket is None and waiting:
                waiting.pop()()
        with mock.patch.object(storage, 'upload_private_bytes', upload):
            return self.hand_in(claim)

    def test_a_delete_while_the_result_arrives_leaves_nothing(self):
        response = self.during_upload(lambda: self.assertEqual(self.plates('delete').status_code, 200))
        self.assertEqual(response.status_code, 409)
        self.assertEqual((self.pictures(), PlateReading.objects.count()), ([], 0))

    def test_pictures_that_cannot_be_deleted_stay_noted(self):
        def delete_and_break():
            self.plates('delete')
            self.storage.refuse = {'delete'}
        self.assertEqual(self.during_upload(delete_and_break).status_code, 409)
        reading = PlateReading.objects.get()
        self.assertEqual((reading.status, len(reading.pictures)), ('', 2))
        self.assertTrue(set(self.pictures()) <= set(reading.pictures))
        self.storage.refuse = set()
        self.plates()
        self.assertEqual((self.pictures(), PlateReading.objects.get().pictures), ([], []))

    def test_a_result_stored_during_a_delete_goes_too(self):
        self.plates()
        claim = self.take()['claim_id']
        real, waiting = self.storage.delete_private_objects, [True]

        def delete(paths, *, bucket=None):
            if waiting:
                waiting.pop()
                self.assertEqual(self.hand_in(claim).status_code, 200)
            real(paths, bucket=bucket)
        with mock.patch.object(storage, 'delete_private_objects', delete):
            self.assertEqual(self.plates('delete').status_code, 200)
        self.assertEqual((self.pictures(), PlateReading.objects.count()), ([], 0))

    def test_a_failed_upload_leaves_nothing(self):
        self.plates()
        claim = self.take()['claim_id']
        self.storage.refuse = {'upload'}
        self.assertEqual(self.hand_in(claim).status_code, 502)
        self.assertEqual(PlateReading.objects.get().pictures, [])

    def test_a_new_file_removes_the_reading_and_refuses_a_late_one(self):
        self.read()
        self.upload(video=self.video, data=b'other')
        self.assertEqual((self.pictures(), self.state()['status'], self.state()['plates']), ([], '', []))
        self.plates()
        claim = self.take()['claim_id']
        self.upload(video=self.video, data=ORIGINAL)
        self.assertEqual(self.hand_in(claim).status_code, 409)
        self.assertEqual(self.pictures(), [])

    def test_a_new_file_keeps_the_paths_when_storage_refuses(self):
        self.read()
        self.storage.refuse = {'delete'}
        self.upload(video=self.video, data=b'other')
        reading = PlateReading.objects.get()
        self.assertEqual((reading.status, reading.result, len(reading.pictures)), ('', '', 2))

    def test_a_purge_removes_the_pictures_without_the_key(self):
        self.read()
        with override_settings(INCIDENT_ENCRYPTION_KEYS=[]):
            video = Video.objects.get(id=self.video.id)
            delete_video_storage(video)
            video.delete()
        self.assertEqual((self.pictures(), PlateReading.objects.count()), ([], 0))

    def test_nothing_to_remove_asks_storage_for_nothing(self):
        self.storage.refuse = {'delete'}
        self.assertTrue(remove_pictures(self.video.id, []))
