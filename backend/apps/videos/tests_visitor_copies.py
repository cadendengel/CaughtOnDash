"""Visitors get a copy made for them, and never an address of the uploaded original.

Storage is a dictionary here, so the tests see which files exist in which
bucket after each step, and not only which calls were made.
"""

import hashlib
import json
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps import storage
from apps.accounts.models import AdminUser
from apps.incidents.models import EvidenceRecord
from apps.videos import visitor_copies
from apps.videos.cleanup import delete_video_storage
from apps.videos.media import relocate_media
from apps.videos.models import Video
from apps.videos.worker_services import cancel_job, fail_job

OWNER, ADMIN, STRANGER = 'user_owner', 'user_admin', 'user_stranger'
TOKEN = 'worker-token'
WORKER = 'pc-1'
BASE = 'http://localhost:9'
PUBLIC, PRIVATE = 'videos', 'private-videos'
ORIGINAL, OLD_POSTER = b'original bytes with GPS', b'\xff\xd8\xffold poster'
COPY, STILL = b'\0\0\0\x18ftypisom copy', b'\xff\xd8\xffstill'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class FakeStorage:
    """apps.storage's object calls on a dictionary {(bucket, path): bytes}."""

    def __init__(self):
        self.files = {}
        self.refuse = set()  # names of the calls that fail

    def _call(self, name):
        if name in self.refuse:
            raise RuntimeError(f'{name} refused')

    def upload_bytes_to_supabase(self, path, data, content_type=None):
        self._call('upload')
        self.files[PUBLIC, path] = data
        return storage.public_object_url(PUBLIC, path)

    def upload_private_bytes(self, path, data, content_type=None, *, bucket=None):
        self._call('upload')
        self.files[bucket, path] = data
        return path

    def signed_object_urls(self, paths, *, bucket, expires_in):
        self._call('sign')
        return {path: f'{BASE}/signed/{bucket}/{path}' for path in paths}

    def move_object(self, source_bucket, source, bucket, path):
        self._call('move')
        self.files[bucket, path] = self.files.pop((source_bucket, source))

    def copy_object(self, source_bucket, source, bucket, path):
        self._call('copy')
        if (bucket, path) in self.files:
            raise RuntimeError('Duplicate')
        self.files[bucket, path] = self.files[source_bucket, source]

    def private_object_sha256(self, path, *, bucket):
        self._call('read')
        return sha256(self.files[bucket, path])

    def delete_public_objects(self, paths):
        self.delete_private_objects(paths, bucket=PUBLIC)

    def delete_private_objects(self, paths, *, bucket=None):
        self._call('delete')
        for path in paths:
            self.files.pop((bucket, path), None)

    def paths(self, bucket):
        return sorted(path for held, path in self.files if held == bucket)


# The site as it behaves with approval switched off; tests_copy_review covers it on.
@override_settings(REQUIRE_COPY_APPROVAL=False)
class CopyTestCase(TestCase):
    def setUp(self):
        self._patch(mock.patch.dict('os.environ', {'WORKER_API_TOKEN': TOKEN}))
        self.storage = FakeStorage()
        for name, value in (('SUPABASE_URL', BASE), ('SUPABASE_BUCKET', PUBLIC),
                            ('SUPABASE_PRIVATE_VIDEO_BUCKET', PRIVATE)):
            self._patch(mock.patch.object(storage, name, value))
        for name in ('upload_bytes_to_supabase', 'upload_private_bytes', 'signed_object_urls', 'move_object',
                     'copy_object', 'private_object_sha256', 'delete_public_objects', 'delete_private_objects'):
            self._patch(mock.patch.object(storage, name, getattr(self.storage, name)))
        self._patch(mock.patch('apps.videos.views.upload_private_bytes', self.storage.upload_private_bytes))
        self._patch(mock.patch('apps.videos.views.SUPABASE_PRIVATE_VIDEO_BUCKET', PRIVATE))
        AdminUser.objects.create(clerk_user_id=ADMIN)

    def _patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    # What the site does ---------------------------------------------------

    def upload(self, visibility='public', video=None, name='dash.mp4', data=ORIGINAL):
        video = video or Video.objects.create(
            owner_clerk_user_id=OWNER, title='Highway', visibility=visibility)
        response = self.client.post('/api/videos/upload/', {
            'video_id': str(video.id),
            'file': SimpleUploadedFile(name, data, content_type='video/mp4'),
            'thumbnail': SimpleUploadedFile('poster.jpg', OLD_POSTER, content_type='image/jpeg'),
        }, HTTP_X_CLERK_USER_ID=OWNER)
        self.assertEqual(response.status_code, 200, response.content)
        video.refresh_from_db()
        return video

    def old_video(self, visibility='public', bucket=PUBLIC, evidence=True):
        """A clip saved before copies existed: its visitor fields name the original."""
        video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Highway old', visibility=visibility, status='ready')
        prefix = 'videos/' if bucket == PRIVATE else ''
        paths = [f'{prefix}{video.id}/{name}' for name in ('old #1.mp4', 'poster.jpg')]
        self.storage.files[bucket, paths[0]] = ORIGINAL
        self.storage.files[bucket, paths[1]] = OLD_POSTER
        if bucket == PRIVATE:
            video.media_bucket = 'private'
            video.video_object_path, video.poster_object_path = paths
        else:
            video.playback_url, video.thumbnail_url = [storage.public_object_url(PUBLIC, path) for path in paths]
        video.save()
        if evidence:
            EvidenceRecord.objects.create(video=video, sha256=sha256(ORIGINAL), size_bytes=len(ORIGINAL))
        return video

    def get(self, path, user=None, **params):
        headers = {'HTTP_X_CLERK_USER_ID': user} if user else {}
        return self.client.get(path, params, HTTP_X_SKIP_VIEW_COUNT='1', **headers)

    def detail(self, video, user=None):
        return self.get(f'/api/videos/{video.id}/', user).json()['video']

    def visitor_answers(self, video, user=None):
        """The clip as each public endpoint sends it, by endpoint."""
        answers = {'detail': self.detail(video, user)}
        if video.visibility == 'public':
            answers['feed'] = self.get('/api/feed/', user).json()['items'][0]
            answers['search'] = self.get('/api/videos/search/', user, q='Highway').json()['items'][0]
        return answers

    def set_visibility(self, video, visibility):
        response = self.client.patch(
            f'/api/videos/{video.id}/manage/', data=json.dumps({'visibility': visibility}),
            content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)
        video.refresh_from_db()
        return response

    # What the worker does -------------------------------------------------

    def worker(self, path, body):
        return self.client.post(
            f'/api/videos/worker/copies/{path}', data=json.dumps(body), content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {TOKEN}')

    def claim(self, worker=WORKER):
        return self.worker('claim/', {'worker_id': worker, 'mutes_voices': True}).json()['copy']

    def send(self, video, worker=WORKER, copy=COPY, still=STILL, **fields):
        body = {
            'worker_id': worker, 'sha256': sha256(copy), 'source_sha256': sha256(ORIGINAL),
            'file': SimpleUploadedFile('copy.mp4', copy), 'poster': SimpleUploadedFile('copy.jpg', still),
            'muted': '[]',
        }
        body.update(fields)
        response = self.client.post(
            f'/api/videos/worker/copies/{video.id}/', body, HTTP_AUTHORIZATION=f'Bearer {TOKEN}')
        video.refresh_from_db()
        return response

    def make_copy(self, video, **fields):
        self.assertEqual(self.claim()['video_id'], str(video.id))
        response = self.send(video, **fields)
        self.assertEqual(response.status_code, 200, response.content)

    def assert_only_copies_are_public(self):
        for path in self.storage.paths(PUBLIC):
            self.assertIn('/copy-', path)


class NewClipTests(CopyTestCase):
    def test_visitors_wait_for_the_copy_and_then_get_only_the_copy(self):
        for visibility in ('public', 'unlisted'):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.upload(visibility)

                for user in (None, STRANGER):
                    for where, answer in self.visitor_answers(video, user).items():
                        self.assertTrue(answer['preparing'], where)
                        self.assertEqual((answer['playback_url'], answer['thumbnail_url']), ('', ''), where)
                        self.assertNotIn('videos/', json.dumps(answer), where)
                self.assertEqual(self.storage.paths(PUBLIC), [])

                self.make_copy(video)

                self.assertEqual(video.copy_status, 'ready')
                for where, answer in self.visitor_answers(video).items():
                    self.assertFalse(answer['preparing'], where)
                    self.assertIn('/copy-', answer['playback_url'], where)
                    self.assertIn('/copy-', answer['thumbnail_url'], where)
                    self.assertNotIn(video.original_object_path, json.dumps(answer), where)
                self.assert_only_copies_are_public()
                self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], ORIGINAL)

    def test_the_owner_and_admins_play_the_original_until_the_copy_is_there(self):
        video = self.upload()
        for user in (OWNER, ADMIN):
            self.assertIn(video.original_object_path, self.detail(video, user)['playback_url'])
        self.assertEqual(self.visitor_answers(video, OWNER)['feed']['playback_url'], '')

        self.make_copy(video)

        self.assertIn('/copy-', self.detail(video, OWNER)['playback_url'])

    def test_only_the_owner_and_admins_get_the_original(self):
        for visibility in ('public', 'unlisted', 'private'):
            video = self.upload(visibility)
            with self.subTest(visibility):
                for user in (OWNER, ADMIN):
                    response = self.get(f'/api/videos/{video.id}/original/', user)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(video.original_object_path, response.json()['url'])
                    self.assertEqual(response['Cache-Control'], 'no-store')
                for user in (STRANGER, None):
                    response = self.get(f'/api/videos/{video.id}/original/', user)
                    self.assertEqual(response.status_code, 404)
                    self.assertNotIn('url', response.json())

    def test_the_original_answers_502_when_it_cannot_be_signed_and_404_when_deleted(self):
        video = self.upload()
        self.storage.refuse = {'sign'}
        self.assertEqual(self.get(f'/api/videos/{video.id}/original/', OWNER).status_code, 502)
        Video.objects.filter(id=video.id).update(deleted_at=timezone.now())
        self.assertEqual(self.get(f'/api/videos/{video.id}/original/', OWNER).status_code, 404)

    def test_a_private_clip_gets_no_copy(self):
        video = self.upload('private')
        self.assertIsNone(self.claim())
        self.assertFalse(self.detail(video, OWNER)['preparing'])
        self.assertIn(video.original_object_path, self.detail(video, OWNER)['playback_url'])

    def test_analysis_and_its_tables_use_the_original_after_the_copy(self):
        video = self.upload()
        self.make_copy(video)
        Video.objects.filter(id=video.id).update(approval_status='approved', analysis_status='pending')
        auth = {'HTTP_AUTHORIZATION': f'Bearer {TOKEN}'}
        job = self.client.get('/api/videos/worker/jobs/next/', **auth).json()['job']
        row = self.client.get('/api/videos/worker/jobs/board/', **auth).json()['queued'][0]
        for entry in (job, row):
            self.assertIn(video.original_object_path, entry['video_url'])
        self.assertIn(video.original_poster_path, row['thumbnail_url'])

    def test_a_failed_or_cancelled_analysis_does_not_publish_the_address_of_the_original(self):
        for finish in (fail_job, cancel_job):
            with self.subTest(finish.__name__):
                Video.objects.all().delete()
                video = self.upload()
                Video.objects.filter(id=video.id).update(analysis_status='processing', worker_id=WORKER)
                finish(video.id, WORKER,
                       f'Could not download (500) from {BASE}/signed/{video.original_object_path}?token=t')
                body = json.dumps(self.visitor_answers(video))
                self.assertIn('Could not download (500)', body)
                self.assertNotIn(video.original_object_path, body)

    def test_replacing_the_upload_drops_the_old_copy(self):
        video = self.upload()
        self.make_copy(video)

        self.upload(video=video, name='other.mp4', data=b'other')

        self.assertEqual(self.storage.paths(PUBLIC), [])
        self.assertEqual((video.playback_url, video.copy_status), ('', 'pending'))
        self.assertTrue(video.original_object_path.endswith('other.mp4'))
        self.claim()
        self.assertEqual(self.send(video).status_code, 409)  # made from the replaced file


class HandOverTests(CopyTestCase):
    def test_the_worker_routes_need_the_token(self):
        video = self.upload()
        for path in ('claim/', f'{video.id}/', f'{video.id}/fail/'):
            self.assertEqual(self.client.post(f'/api/videos/worker/copies/{path}').status_code, 401)

    def test_a_clip_is_given_to_one_worker_and_again_after_the_claim_ran_out(self):
        video = self.upload()
        self.assertEqual(self.claim()['video_id'], str(video.id))
        self.assertIsNone(self.claim('pc-2'))
        Video.objects.filter(id=video.id).update(copy_claimed_at=timezone.now() - timedelta(minutes=31))
        self.assertEqual(self.claim('pc-2')['video_id'], str(video.id))
        self.assertEqual(self.send(video).status_code, 409)
        self.assertEqual(self.send(video, worker='pc-2').status_code, 200)

    def test_clips_nobody_can_watch_yet_come_first(self):
        old = self.old_video()
        visitor_copies.queue_old_video(old)
        new = self.upload()
        self.assertEqual(self.claim()['video_id'], str(new.id))
        self.assertEqual(self.claim()['video_id'], str(old.id))

    def test_three_failures_end_it_and_leave_the_clip_preparing(self):
        video = self.upload()
        for attempt, state in ((1, 'pending'), (2, 'pending'), (3, 'failed')):
            self.assertIsNotNone(self.claim())
            response = self.worker(f'{video.id}/fail/', {'worker_id': WORKER, 'error': 'SECRET path'})
            self.assertEqual(response.json()['copy_status'], state)
            self.assertIsNone(self.claim(), 'not at once')
            Video.objects.filter(id=video.id).update(copy_claimed_at=timezone.now() - timedelta(minutes=11))
        self.assertIsNone(self.claim())
        answer = self.detail(video)
        self.assertTrue(answer['preparing'])
        self.assertNotIn('SECRET', json.dumps(self.detail(video, OWNER)))

    def test_a_worker_that_vanishes_three_times_ends_it_too(self):
        video = self.upload()
        for _ in range(3):
            self.assertIsNotNone(self.claim())
            Video.objects.filter(id=video.id).update(copy_claimed_at=timezone.now() - timedelta(hours=1))
        self.assertIsNone(self.claim())
        video.refresh_from_db()
        self.assertEqual(video.copy_status, 'failed')

    def test_storage_being_down_does_not_use_up_an_attempt(self):
        video = self.upload()
        self.storage.refuse = {'sign'}
        self.assertEqual(self.worker('claim/', {'worker_id': WORKER, 'mutes_voices': True}).status_code, 502)
        video.refresh_from_db()
        self.assertEqual((video.copy_status, video.copy_attempts), ('pending', 0))

    def test_wrong_files_are_refused_and_nothing_is_stored(self):
        video = self.upload()
        self.claim()
        cases = {
            'not an MP4': dict(copy=b'<html></html>'),
            'not a JPEG': dict(still=b'GIF89a'),
            'damaged on the way': dict(sha256='0' * 64),
            'made from another file': dict(source_sha256='0' * 64),
            'no source': dict(source_sha256=''),
            'another worker': dict(worker='pc-2'),
            'no worker': dict(worker=''),
        }
        before = dict(self.storage.files)
        for name, fields in cases.items():
            with self.subTest(name):
                self.assertEqual(self.send(video, **fields).status_code, 409)
        with override_settings(MAX_UPLOAD_BYTES=5):
            self.assertEqual(self.send(video).status_code, 413)
        self.assertEqual(self.storage.files, before)
        self.assertEqual(video.copy_status, 'processing')

    def test_a_storage_failure_leaves_the_clip_as_it_was(self):
        video = self.upload()
        self.claim()
        self.storage.refuse = {'upload'}
        response = self.send(video)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('refused', response.json()['error'])
        self.assertEqual((video.playback_url, video.copy_status), ('', 'processing'))

    def test_a_clip_that_changes_meanwhile_keeps_neither_the_copy_nor_its_files(self):
        def make_private(video):
            self.set_visibility(video, 'private')

        def delete(video):
            Video.objects.filter(id=video.id).update(deleted_at=timezone.now())

        def replace(video):
            Video.objects.filter(id=video.id).update(original_object_path='videos/new.mp4')

        for change in (make_private, delete, replace):
            with self.subTest(change.__name__):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.upload()
                self.claim()
                real = self.storage.upload_bytes_to_supabase

                def upload_then_change(path, data, content_type=None):
                    if path.endswith('.jpg'):
                        change(video)
                    return real(path, data, content_type)

                with mock.patch.object(storage, 'upload_bytes_to_supabase', upload_then_change):
                    self.assertEqual(self.send(video).status_code, 409)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertEqual(video.playback_url, '')


class VisibilityTests(CopyTestCase):
    def test_a_copy_moves_with_the_visibility_and_the_original_never_does(self):
        video = self.upload()
        self.make_copy(video)
        for visibility in ('unlisted', 'private', 'public', 'private', 'unlisted', 'public'):
            with self.subTest(visibility):
                self.assertEqual(self.set_visibility(video, visibility).status_code, 200)
                self.assertEqual(video.copy_status, 'ready')
                self.assertEqual(len(self.storage.paths(PUBLIC)), 2 if visibility == 'public' else 0)
                self.assert_only_copies_are_public()
                self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], ORIGINAL)

    def test_a_private_clip_is_queued_when_it_is_shown_and_not_when_it_is_hidden_again(self):
        for start in ('new', 'old'):
            for visibility in ('public', 'unlisted'):
                with self.subTest(start=start, visibility=visibility):
                    video = self.upload('private') if start == 'new' else self.old_video('private', PRIVATE)
                    self.assertEqual(self.set_visibility(video, visibility).status_code, 200)
                    self.assertEqual(video.copy_status, 'pending')
                    self.assertTrue(self.detail(video)['preparing'])
                    self.assertEqual(self.detail(video)['playback_url'], '')
                    self.assertEqual(self.storage.paths(PUBLIC), [])

                    self.set_visibility(video, 'private')
                    self.assertEqual(video.copy_status, '')
                    self.assertIn(video.original_object_path, self.detail(video, OWNER)['playback_url'])

    def test_an_old_public_clip_made_unlisted_no_longer_gives_out_its_original(self):
        video = self.old_video()
        self.set_visibility(video, 'unlisted')
        self.assertEqual(self.detail(video)['playback_url'], '')
        self.assertEqual(self.storage.paths(PUBLIC), [])
        self.make_copy(video)
        self.assertIn('/copy-', self.detail(video)['playback_url'])

    def test_relocate_refuses_to_publish_an_original(self):
        video = self.old_video('private', PRIVATE)
        with self.assertRaises(ValueError):
            relocate_media(video, to_private=False)


class MutedVoicesTests(CopyTestCase):
    FOUND = [[5.0, 19.2], [30.0, 31.5]]

    def choose(self, video, user=OWNER, **voices):
        response = self.client.patch(
            f'/api/videos/{video.id}/manage/', data=json.dumps({'voices': voices}),
            content_type='application/json', HTTP_X_CLERK_USER_ID=user)
        video.refresh_from_db()
        return response

    def part(self, start, end, muted=True):
        return {'start': start, 'end': end, 'muted': muted}

    def muted_clip(self, visibility='public'):
        video = self.upload(visibility)
        self.make_copy(video, muted=json.dumps(self.FOUND))
        return video

    def test_the_worker_finds_the_voices_of_a_new_clip_and_the_page_gets_the_times(self):
        video = self.upload()
        self.assertEqual(self.detail(video, OWNER)['voices'], {'choice': None, 'muted': None, 'state': 'waiting'})
        self.assertIsNone(self.detail(video)['voices'])
        self.assertEqual(self.claim()['voices'], {'find': True})
        self.assertEqual(self.send(video, muted=json.dumps(self.FOUND)).status_code, 200)

        for user in (None, STRANGER):
            answers = self.visitor_answers(video, user)
            self.assertEqual(answers['detail']['voices'], {'muted': self.FOUND})
            for where in ('feed', 'search'):
                self.assertNotIn('voices', answers[where])
                self.assertNotIn('19.2', json.dumps(answers[where]))
        for user in (OWNER, ADMIN):
            self.assertEqual(self.detail(video, user)['voices'], {
                'choice': {'off': False, 'parts': [self.part(5.0, 19.2), self.part(30.0, 31.5)]},
                'muted': self.FOUND, 'state': 'ready'})

    def test_a_clip_without_voices_says_nothing_to_visitors(self):
        video = self.upload()
        self.make_copy(video)
        self.assertIsNone(self.detail(video)['voices'])
        self.assertEqual(self.detail(video, OWNER)['voices']['muted'], [])

    def test_a_worker_that_cannot_mute_gets_no_work(self):
        video = self.upload()
        for body in ({}, {'mutes_voices': False}, {'mutes_voices': 'true'}):
            answer = self.worker('claim/', {'worker_id': WORKER, **body})
            self.assertEqual((answer.status_code, answer.json()), (200, {'copy': None}))
        video.refresh_from_db()
        self.assertEqual((video.copy_status, video.copy_attempts), ('pending', 0))

    def test_a_changed_part_gives_a_new_copy_and_the_old_one_is_deleted(self):
        for visibility, bucket in (('public', PUBLIC), ('unlisted', PRIVATE)):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.muted_clip(visibility)
                old = [path for path in self.storage.paths(bucket) if '/copy-' in path]
                parts = [self.part(30, 31.5), self.part(5, 19.2, False), self.part(10, 12)]

                answer = self.choose(video, off=False, parts=parts)

                self.assertEqual(answer.status_code, 200)
                self.assertEqual(answer.json()['video']['voices']['state'], 'waiting')
                self.assertEqual(self.detail(video)['voices'], {'muted': self.FOUND}, 'the old copy still plays')
                self.assertIn(old[1], self.detail(video)['playback_url'])

                self.assertEqual(self.claim()['voices'], {'mute': [[10.0, 12.0], [30.0, 31.5]]})
                self.assertEqual(self.send(video, muted='[[10, 12], [30, 31.5]]').status_code, 200)

                left = [path for path in self.storage.paths(bucket) if '/copy-' in path]
                self.assertEqual(len(left), 2)
                self.assertFalse(set(left) & set(old))
                self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], ORIGINAL)
                self.assertEqual(self.detail(video)['voices'], {'muted': [[10, 12], [30, 31.5]]})
                self.assertEqual(len(video.voice_choice['parts']), 3, 'the unmuted part can be muted again')
                self.assertIsNone(video.replaced_public_paths)

    def test_an_old_copy_that_storage_does_not_delete_stays_noted(self):
        video = self.muted_clip()
        old = self.storage.paths(PUBLIC)
        self.choose(video, off=True, parts=None)
        self.claim()
        self.storage.refuse = {'delete'}
        self.assertEqual(self.send(video).json()['copy_status'], 'ready')
        self.assertEqual(sorted(video.replaced_public_paths), old)

        self.storage.refuse = set()
        call_command('queue_visitor_copies', '--apply', stdout=StringIO())
        self.assertFalse(set(self.storage.paths(PUBLIC)) & set(old))
        self.assertEqual(len(self.storage.paths(PUBLIC)), 2)

    def test_off_and_on_again(self):
        video = self.muted_clip()
        parts = video.voice_choice['parts']
        self.choose(video, off=True, parts=parts)
        self.assertEqual(self.claim()['voices'], {'mute': []})
        self.send(video)
        self.assertIsNone(self.detail(video)['voices'])
        self.choose(video, off=False, parts=parts)
        self.assertEqual(self.claim()['voices'], {'mute': self.FOUND})

    def test_a_choice_taken_back_needs_no_new_copy(self):
        video = self.muted_clip()
        parts = video.voice_choice['parts']
        self.choose(video, off=True, parts=parts)
        self.choose(video, off=False, parts=parts)
        self.assertEqual(video.copy_status, 'ready')
        self.assertIsNone(self.claim())

    def test_a_copy_under_way_is_refused_when_the_owner_changes_the_parts(self):
        video = self.muted_clip()
        self.choose(video, off=True, parts=None)
        self.claim()
        self.choose(video, off=False, parts=[self.part(1, 2)])
        self.assertEqual(self.send(video).status_code, 409)
        self.claim()
        for muted in ('[]', '[[1, 3]]', '', 'x', '{}', '[1]', '[[2, 1]]', '[[NaN, 2]]', '[["1", 2]]'):
            with self.subTest(muted):
                self.assertEqual(self.send(video, muted=muted).status_code, 409)
        self.assertEqual(video.copy_muted, self.FOUND)
        self.assertEqual(len(self.storage.paths(PUBLIC)), 2)
        self.assertEqual(self.send(video, muted='[[1, 2]]').status_code, 200)

    def test_only_the_owner_changes_them_and_nonsense_saves_nothing(self):
        video = self.muted_clip()
        before = video.voice_choice
        for user in (STRANGER, ADMIN):
            self.assertEqual(self.choose(video, user=user, off=True, parts=None).status_code, 403)
        good = self.part(1, 2)
        bad = [{}, {'off': 1}, {'off': False, 'parts': 'x'}, {'off': False, 'parts': [good] * 201}] + [
            {'off': False, 'parts': [part]} for part in (
                1, {}, {**good, 'muted': 1}, {**good, 'start': 2}, {**good, 'start': -1}, {**good, 'end': '2'},
                {**good, 'end': True}, {**good, 'end': 10 ** 400}, {**good, 'end': float('nan')},
                {**good, 'end': float('inf')}, {**good, 'start': None})]
        for voices in bad:
            with self.subTest(str(voices)[:80]):
                self.assertEqual(self.choose(video, **voices).status_code, 400)
        response = self.client.patch(
            f'/api/videos/{video.id}/manage/', data=json.dumps({'voices': None, 'visibility': 'private'}),
            content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)
        self.assertEqual(response.status_code, 400)
        video.refresh_from_db()
        self.assertEqual((video.voice_choice, video.visibility, video.copy_status), (before, 'public', 'ready'))

    def test_a_change_while_the_clip_is_private_counts_when_it_is_shown_again(self):
        video = self.muted_clip()
        self.set_visibility(video, 'private')
        self.choose(video, off=False, parts=[self.part(1, 2)])
        self.assertEqual((video.copy_status, video.copy_muted), ('', None))
        self.assertFalse([path for _, path in self.storage.files if '/copy-' in path])
        self.assertIsNone(self.claim())
        self.set_visibility(video, 'public')
        self.assertTrue(self.detail(video)['preparing'])
        self.assertEqual(self.claim()['voices'], {'mute': [[1, 2]]})

    def test_a_new_file_starts_without_the_old_choice(self):
        video = self.muted_clip()
        self.upload(video=video, name='other.mp4')
        self.assertEqual((video.voice_choice, video.copy_muted), (None, None))
        self.assertEqual(self.claim()['voices'], {'find': True})

    def test_a_copy_from_before_this_stays_until_the_owner_turns_muting_on(self):
        video = self.muted_clip()
        Video.objects.filter(id=video.id).update(voice_choice=None, copy_muted=None)
        self.assertIsNone(self.detail(video)['voices'])
        self.assertIsNone(self.claim())
        self.choose(video, off=False, parts=None)
        self.assertEqual(self.claim()['voices'], {'find': True})

    def test_an_old_clip_keeps_its_original_when_the_choice_changes(self):
        for visibility, bucket in (('public', PUBLIC), ('unlisted', PRIVATE), ('private', PRIVATE)):
            with self.subTest(visibility):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.old_video(visibility, bucket)
                before = dict(self.storage.files)
                self.assertEqual(self.choose(video, off=False, parts=None).status_code, 200)
                self.assertEqual(self.storage.files, before)
                self.assertEqual(video.copy_status, '' if visibility == 'private' else 'pending')
                if visibility != 'private':
                    self.make_copy(video, muted='[[1, 2]]')
                    self.assertEqual(self.storage.files[PRIVATE, video.original_object_path], ORIGINAL)
                    self.assert_only_copies_are_public()

    def test_old_files_still_to_delete_are_not_forgotten(self):
        video = self.old_video()
        visitor_copies.queue_old_video(video)
        self.claim()
        self.storage.refuse = {'delete'}
        self.send(video)
        self.assertEqual(video.copy_status, 'cleanup')
        self.choose(video, off=False, parts=[self.part(1, 2)])
        self.assertIn(f'{video.id}/old #1.mp4', video.replaced_public_paths)
        self.storage.refuse = set()
        self.make_copy(video, muted='[[1, 2]]')
        self.assert_only_copies_are_public()
        self.assertEqual(len(self.storage.paths(PUBLIC)), 2)

    def test_a_file_outside_our_storage_answers_409(self):
        video = Video.objects.create(
            owner_clerk_user_id=OWNER, status='ready', playback_url='http://localhost/x.mp4')
        self.assertEqual(self.choose(video, off=True, parts=None).status_code, 409)
        self.assertIsNone(video.voice_choice)

    def test_changed_copies_come_after_clips_nobody_can_watch_and_before_old_ones(self):
        old = self.old_video()
        visitor_copies.queue_old_video(old)
        changed = self.upload()
        Video.objects.filter(id=old.id).update(copy_status='')
        self.make_copy(changed)
        visitor_copies.queue_old_video(Video.objects.get(id=old.id))
        self.choose(changed, off=False, parts=[self.part(1, 2)])
        new = self.upload()
        self.assertEqual([self.claim()['video_id'] for _ in range(3)], [str(v.id) for v in (new, changed, old)])


class OldClipTests(CopyTestCase):
    def queue(self, *args):
        out = StringIO()
        call_command('queue_visitor_copies', *args, stdout=out)
        return out.getvalue()

    def test_the_command_only_counts_without_apply(self):
        self.old_video()
        self.old_video('unlisted', PRIVATE, evidence=False)
        self.old_video('private', PRIVATE)
        Video.objects.create(owner_clerk_user_id=OWNER, status='ready', playback_url='http://localhost/x.mp4')
        self.upload()
        before = list(Video.objects.order_by('id').values())

        out = self.queue()

        self.assertIn('2 old clip(s) need a copy: 1 public, 1 unlisted.', out)
        self.assertIn('for 1 clip(s), unknown for 1.', out)
        self.assertIn('1 old clip(s) skipped', out)
        self.assertIn('In progress: 1. Done: 0. Failed: 0.', out)
        self.assertIn('Nothing was changed.', out)
        self.assertEqual(list(Video.objects.order_by('id').values()), before)

    def test_an_old_public_clip_plays_throughout_and_then_loses_its_public_files(self):
        video = self.old_video()
        old_url = video.playback_url
        self.assertIn('1 clip(s) queued.', self.queue('--apply'))
        self.assertEqual(self.detail(video)['playback_url'], old_url)
        self.assertEqual(self.claim()['video_url'], old_url)
        self.assertEqual(self.detail(video)['playback_url'], old_url)

        self.assertEqual(self.send(video).json(), {'success': True, 'copy_status': 'ready'})

        self.assertIn('/copy-', self.detail(video)['playback_url'])
        self.assert_only_copies_are_public()
        self.assertEqual(self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'], ORIGINAL)
        self.assertEqual(self.storage.files[PRIVATE, f'videos/{video.id}/poster.jpg'], OLD_POSTER)
        self.assertIn('0 clip(s) queued.', self.queue('--apply'))

    def test_an_old_unlisted_clip_gets_its_copy_and_keeps_its_original(self):
        video = self.old_video('unlisted', PRIVATE)
        self.queue('--apply')
        self.make_copy(video)
        self.assertIn('/copy-', self.detail(video)['playback_url'])
        self.assertEqual(self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'], ORIGINAL)
        self.assertEqual(self.storage.paths(PUBLIC), [])

    def test_an_original_that_does_not_arrive_whole_is_not_deleted(self):
        video = self.old_video()
        self.queue('--apply')
        self.claim()
        self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'] = b'half'
        old_url = video.playback_url

        self.assertEqual(self.send(video).status_code, 502)

        self.assertEqual(video.playback_url, old_url)
        self.assertEqual(self.storage.files[PUBLIC, f'{video.id}/old #1.mp4'], ORIGINAL)
        self.assertEqual(len(self.storage.paths(PUBLIC)), 2)

    def test_an_original_already_copied_by_a_stopped_attempt_is_accepted(self):
        video = self.old_video()
        self.queue('--apply')
        self.claim()
        self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'] = ORIGINAL
        self.assertEqual(self.send(video).status_code, 200)

    def test_public_files_that_cannot_be_deleted_are_removed_by_the_next_run(self):
        video = self.old_video()
        self.queue('--apply')
        self.claim()
        self.storage.refuse = {'delete'}
        self.assertEqual(self.send(video).json()['copy_status'], 'cleanup')
        self.assertIn('/copy-', self.detail(video)['playback_url'])
        with self.assertRaises(CommandError):
            self.queue('--apply')

        self.storage.refuse = set()
        self.assertIn('1 clip(s) cleaned up.', self.queue('--apply'))

        video.refresh_from_db()
        self.assertEqual(video.copy_status, 'ready')
        self.assert_only_copies_are_public()

    def test_replacing_an_old_file_while_storage_refuses_the_delete_is_cleaned_up_later(self):
        def old():
            return self.old_video()

        def cleanup():
            video = self.old_video()
            visitor_copies.queue_old_video(video)
            self.claim()
            self.storage.refuse = {'delete'}
            self.send(video)
            self.assertEqual(video.copy_status, 'cleanup')
            return video

        for state in (old, cleanup):
            with self.subTest(state.__name__):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = state()
                old_path = f'{video.id}/old #1.mp4'
                self.storage.refuse = {'delete'}
                self.upload(video=video, name='new.mp4')
                self.upload(video=video, name='newer.mp4')  # a second one keeps the note
                self.assertIn((PUBLIC, old_path), self.storage.files)
                self.assertNotIn(old_path, json.dumps(self.detail(video, OWNER)))

                self.storage.refuse = set()
                self.make_copy(video)
                self.assertEqual(video.copy_status, 'ready')
                self.assertIn('Clips with old public files still to remove: 1.', self.queue())
                self.assertIn((PUBLIC, old_path), self.storage.files)
                self.assertIn('1 clip(s) cleaned up.', self.queue('--apply'))

                self.assert_only_copies_are_public()
                self.assertEqual(len(self.storage.paths(PUBLIC)), 2)
                self.assertIn('/copy-', self.detail(video)['playback_url'])
                self.assertIn('Clips with old public files still to remove: 0.', self.queue())

    def test_a_stop_before_the_delete_of_a_replaced_file_is_cleaned_up_later(self):
        video = self.old_video()
        with mock.patch('apps.videos.views.remove_replaced', side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.upload(video=video, name='new.mp4')
        self.assertEqual(len(self.storage.paths(PUBLIC)), 2)
        self.queue('--apply')
        self.assertEqual(self.storage.paths(PUBLIC), [])

    def test_files_added_while_others_are_deleted_stay_noted(self):
        video = self.old_video()
        video.replaced_public_paths = ['a.mp4']
        video.save()
        Video.objects.filter(id=video.id).update(replaced_public_paths=['a.mp4', 'b.mp4'])
        self.assertTrue(visitor_copies.remove_old_public_files(video))
        video.refresh_from_db()
        self.assertEqual(video.replaced_public_paths, ['b.mp4'])

    def test_limit_and_retry_failed(self):
        first, second = self.old_video(), self.old_video()
        self.assertIn('1 clip(s) queued.', self.queue('--apply', '--limit', '1'))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.copy_status, second.copy_status), ('pending', ''))
        Video.objects.filter(id=first.id).update(copy_status='failed', copy_attempts=3)
        self.queue('--apply')
        first.refresh_from_db()
        self.assertEqual(first.copy_status, 'failed')
        self.queue('--apply', '--retry-failed')
        first.refresh_from_db()
        self.assertEqual((first.copy_status, first.copy_attempts), ('pending', 0))
        with self.assertRaises(CommandError):
            self.queue('--limit', '0')


    def failed_video(self, *args):
        video = self.old_video(*args)
        Video.objects.filter(id=video.id).update(copy_status='failed', copy_attempts=3)
        video.refresh_from_db()
        return video

    def test_hide_failed_takes_the_original_from_visitors_and_keeps_it(self):
        for args in (('public', PUBLIC), ('unlisted', PRIVATE)):
            with self.subTest(args):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = self.failed_video(*args)
                self.assertIn('old #1.mp4', self.detail(video)['playback_url'])
                out = self.queue('--hide-failed')
                self.assertIn('1 of the failed clip(s) still give visitors the uploaded file.', out)
                self.assertIn('Nothing was changed.', out)
                self.queue('--apply')
                self.assertIn('old #1.mp4', self.detail(video)['playback_url'])

                self.assertIn('1 failed clip(s) no longer play', self.queue('--apply', '--hide-failed'))

                for where, answer in self.visitor_answers(video).items():
                    self.assertEqual((answer['playback_url'], answer['thumbnail_url']), ('', ''), where)
                    self.assertTrue(answer['preparing'], where)
                self.assertEqual(self.storage.paths(PUBLIC), [])
                self.assertEqual(self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'], ORIGINAL)
                self.assertIn('old #1.mp4', self.detail(video, OWNER)['playback_url'])
                self.assertNotIn('still give visitors', self.queue())

                self.queue('--apply', '--retry-failed')
                self.make_copy(video)
                self.assertEqual(video.copy_status, 'ready')
                self.assertIn('/copy-', self.detail(video)['playback_url'])

    def test_hide_failed_deletes_nothing_until_the_original_is_safe(self):
        video = self.failed_video()
        private = (PRIVATE, f'videos/{video.id}/old #1.mp4')
        self.storage.files[private] = b'half'
        with self.assertRaises(CommandError), self.assertLogs('apps.videos', 'ERROR'):
            self.queue('--apply', '--hide-failed')
        self.assertEqual(len(self.storage.paths(PUBLIC)), 2)
        self.assertIn('old #1.mp4', self.detail(video)['playback_url'])

        self.storage.files[private] = ORIGINAL  # left there by a stopped attempt
        self.storage.refuse = {'delete'}
        with self.assertRaises(CommandError):
            self.queue('--apply', '--hide-failed')
        self.assertEqual(self.detail(video)['playback_url'], '')
        self.storage.refuse = set()
        self.queue('--apply')
        self.assertEqual(self.storage.paths(PUBLIC), [])

    def test_hide_and_retry_together(self):
        video = self.failed_video()
        self.queue('--apply', '--hide-failed', '--retry-failed')
        self.assertEqual(self.detail(video)['playback_url'], '')
        self.make_copy(video)
        self.assert_only_copies_are_public()


class DeleteTests(CopyTestCase):
    def test_deleting_a_clip_removes_every_file_in_every_state(self):
        def new():
            return self.upload()

        def copied():
            video = self.upload()
            self.make_copy(video)
            return video

        def unlisted():
            video = self.upload('unlisted')
            self.make_copy(video)
            return video

        def old():
            return self.old_video()

        def old_half_done():
            video = self.old_video()
            visitor_copies.queue_old_video(video)
            self.claim()
            self.storage.files[PRIVATE, f'videos/{video.id}/old #1.mp4'] = ORIGINAL
            return video

        def cleanup():
            video = self.old_video()
            visitor_copies.queue_old_video(video)
            self.claim()
            self.storage.refuse = {'delete'}
            self.send(video)
            self.storage.refuse = set()
            return video

        def replaced():
            video = self.old_video()
            self.storage.refuse = {'delete'}
            self.upload(video=video, name='old #1.mp4')
            self.storage.refuse = set()
            self.assertEqual(len(self.storage.paths(PUBLIC)), 2)
            return video

        for state in (new, copied, unlisted, old, old_half_done, cleanup, replaced):
            with self.subTest(state.__name__):
                Video.objects.all().delete()
                self.storage.files.clear()
                video = state()
                video.refresh_from_db()
                self.assertTrue(self.storage.files)
                delete_video_storage(video)
                self.assertEqual(self.storage.files, {})
