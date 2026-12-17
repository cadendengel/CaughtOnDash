"""Timeouts, requests and configuration errors of the calls apps/storage.py makes to Supabase.

requests is always mocked."""
from __future__ import annotations

from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from apps import storage

CALLS = (
    lambda: storage.upload_bytes_to_supabase('v/clip.mp4', b'video', 'video/mp4'),
    lambda: storage.upload_private_bytes('v/frame.jpg', b'frame', 'image/jpeg'),
    lambda: storage.signed_object_url('v/frame.jpg'),
)


@patch('apps.storage.SUPABASE_SERVICE_KEY', 'test-key')
@patch('apps.storage.SUPABASE_URL', 'https://project.supabase.test')
@patch('apps.storage.requests.post')
class StorageTimeoutTests(SimpleTestCase):
    def test_uploads_and_signing_pass_their_timeouts(self, post):
        post.return_value.json.return_value = {'signedURL': '/object/sign/evidence/v/frame.jpg?token=t'}
        for call, timeout in zip(CALLS, ((5, 120), (5, 120), (5, 15))):
            post.reset_mock()
            call()
            post.assert_called_once()
            self.assertEqual(post.call_args.kwargs['timeout'], timeout)

    def test_a_timeout_reaches_the_caller(self, post):
        post.side_effect = requests.exceptions.Timeout
        for call in CALLS:
            with self.assertRaises(requests.exceptions.Timeout):
                call()

    def test_uploads_send_the_body_as_a_file_object(self, post):
        # Bytes, or files=, would put the whole upload under the 5s connect timeout.
        for call, payload in zip(CALLS[:2], (b'video', b'frame')):
            post.reset_mock()
            call()
            kwargs = post.call_args.kwargs
            self.assertNotIn('files', kwargs)
            body = kwargs['data'].read()
            boundary = kwargs['headers']['Content-Type'].split('boundary=')[1]
            self.assertTrue(body.startswith(f'--{boundary}\r\n'.encode()))
            self.assertIn(b'name="file"', body)
            self.assertIn(b'\r\n\r\n' + payload + b'\r\n', body)


RAW_PATH = 'v/my clip #1?%20.mp4'
ENCODED_PATH = 'v/my%20clip%20%231%3F%2520.mp4'
HOST = 'https://project.supabase.test'
BASE = f'{HOST}/storage/v1'


def _ok_response():
    response = Mock()
    response.ok = True
    response.content = b'bytes'
    response.json.return_value = {'signedURL': '/object/sign/b/x?token=t'}
    return response


# name -> (call, requests function it uses, whether a missing key is reported before a missing URL)
REQUESTING_HELPERS = {
    'upload_bytes_to_supabase': (
        lambda: storage.upload_bytes_to_supabase(RAW_PATH, b'video', 'video/mp4'), 'post', True),
    'upload_private_bytes': (
        lambda: storage.upload_private_bytes(RAW_PATH, b'frame', 'image/jpeg'), 'post', True),
    'signed_object_url': (lambda: storage.signed_object_url(RAW_PATH), 'post', False),
    'signed_object_urls': (
        lambda: storage.signed_object_urls([RAW_PATH], bucket='evidence', expires_in=60), 'post', False),
    'delete_private_objects': (lambda: storage.delete_private_objects([RAW_PATH]), 'delete', False),
    'delete_public_objects': (lambda: storage.delete_public_objects([RAW_PATH]), 'delete', False),
    'move_object': (lambda: storage.move_object('videos', RAW_PATH, 'evidence', RAW_PATH), 'post', False),
    'download_private_bytes': (lambda: storage.download_private_bytes(RAW_PATH), 'get', False),
}


class StorageRequestTests(SimpleTestCase):
    """The method, URL and Authorization header each helper sends."""

    def setUp(self):
        for name, value in (
            ('SUPABASE_URL', HOST + '/'),
            ('SUPABASE_SERVICE_KEY', 'test-key'),
            ('SUPABASE_BUCKET', 'videos'),
            ('SUPABASE_EVIDENCE_BUCKET', 'evidence'),
        ):
            patcher = patch(f'apps.storage.{name}', value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.requests = {}
        for method in ('post', 'delete', 'get'):
            patcher = patch(f'apps.storage.requests.{method}', return_value=_ok_response())
            self.requests[method] = patcher.start()
            self.addCleanup(patcher.stop)

    def sent(self, method):
        self.requests[method].assert_called_once()
        call = self.requests[method].call_args
        return call.args[0], call.kwargs

    def test_upload_posts_to_the_encoded_url(self):
        url = storage.upload_bytes_to_supabase(RAW_PATH, b'video', 'video/mp4')
        sent_url, kwargs = self.sent('post')
        self.assertEqual(sent_url, f'{BASE}/object/videos/{ENCODED_PATH}')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-key')
        self.assertTrue(kwargs['headers']['Content-Type'].startswith('multipart/form-data; boundary='))
        # The public URL keeps the raw path.
        self.assertEqual(url, f'{BASE}/object/public/videos/{RAW_PATH}')

    def test_private_upload_posts_to_the_encoded_url(self):
        result = storage.upload_private_bytes(RAW_PATH, b'frame', 'image/jpeg')
        sent_url, kwargs = self.sent('post')
        self.assertEqual(sent_url, f'{BASE}/object/evidence/{ENCODED_PATH}')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-key')
        self.assertTrue(kwargs['headers']['Content-Type'].startswith('multipart/form-data; boundary='))
        self.assertEqual(result, RAW_PATH)

    def test_private_upload_to_another_bucket(self):
        storage.upload_private_bytes(RAW_PATH, b'frame', bucket='other')
        self.assertEqual(self.sent('post')[0], f'{BASE}/object/other/{ENCODED_PATH}')

    def test_signed_object_url(self):
        url = storage.signed_object_url(RAW_PATH, 60)
        sent_url, kwargs = self.sent('post')
        self.assertEqual(sent_url, f'{BASE}/object/sign/evidence/{ENCODED_PATH}')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-key'})
        self.assertEqual(kwargs['json'], {'expiresIn': 60})
        self.assertEqual(url, f'{BASE}/object/sign/b/x?token=t')

    def test_signed_object_urls_sends_raw_paths_in_the_body(self):
        self.requests['post'].return_value.json.return_value = [
            {'path': RAW_PATH, 'signedURL': '/object/sign/evidence/x?token=t'},
        ]
        urls = storage.signed_object_urls([RAW_PATH, ''], bucket='evidence', expires_in=60)
        sent_url, kwargs = self.sent('post')
        self.assertEqual(sent_url, f'{BASE}/object/sign/evidence')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-key'})
        self.assertEqual(kwargs['json'], {'expiresIn': 60, 'paths': [RAW_PATH]})
        self.assertEqual(urls, {RAW_PATH: f'{BASE}/object/sign/evidence/x?token=t'})

    def test_delete_private_objects_sends_raw_paths_in_the_body(self):
        storage.delete_private_objects([RAW_PATH, ''])
        sent_url, kwargs = self.sent('delete')
        self.assertEqual(sent_url, f'{BASE}/object/evidence')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-key'})
        self.assertEqual(kwargs['json'], {'prefixes': [RAW_PATH]})

    def test_delete_private_objects_in_another_bucket(self):
        storage.delete_private_objects([RAW_PATH], bucket='other')
        self.assertEqual(self.sent('delete')[0], f'{BASE}/object/other')

    def test_delete_public_objects_sends_raw_paths_in_the_body(self):
        storage.delete_public_objects([RAW_PATH, ''])
        sent_url, kwargs = self.sent('delete')
        self.assertEqual(sent_url, f'{BASE}/object/videos')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-key'})
        self.assertEqual(kwargs['json'], {'prefixes': [RAW_PATH]})

    def test_move_object_sends_raw_paths_in_the_body(self):
        storage.move_object('videos', RAW_PATH, 'evidence', 'w/other #2.mp4')
        sent_url, kwargs = self.sent('post')
        self.assertEqual(sent_url, f'{BASE}/object/move')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-key'})
        self.assertEqual(kwargs['json'], {
            'bucketId': 'videos',
            'sourceKey': RAW_PATH,
            'destinationBucket': 'evidence',
            'destinationKey': 'w/other #2.mp4',
        })

    def test_download_private_bytes(self):
        self.assertEqual(storage.download_private_bytes(RAW_PATH), b'bytes')
        sent_url, kwargs = self.sent('get')
        self.assertEqual(sent_url, f'{BASE}/object/evidence/{ENCODED_PATH}')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-key'})

    def test_public_object_url_keeps_the_raw_path(self):
        self.assertEqual(
            storage.public_object_url('videos', RAW_PATH),
            'https://project.supabase.test/storage/v1/object/public/videos/v/my clip #1?%20.mp4',
        )

    def test_each_request_gets_its_own_headers(self):
        storage.signed_object_url('a.jpg')
        storage.signed_object_url('b.jpg')
        first, second = (call.kwargs['headers'] for call in self.requests['post'].call_args_list)
        self.assertEqual(first, second)
        self.assertIsNot(first, second)

    def test_a_failed_response_still_raises_the_same_errors(self):
        for method in self.requests.values():
            method.return_value.ok = False
            method.return_value.status_code = 500
            method.return_value.text = 'boom'
            method.return_value.raise_for_status.side_effect = requests.HTTPError('500')
        messages = {}
        for name, (call, _method, _key_first) in REQUESTING_HELPERS.items():
            with self.assertRaises(RuntimeError) as caught:
                call()
            messages[name] = str(caught.exception)
        self.assertEqual(messages['upload_bytes_to_supabase'], (
            'Failed uploading to Supabase Storage bucket "videos" for project "": 500 boom'
        ).replace('project ""', 'project "%s"' % storage.SUPABASE_PROJECT_REF))
        self.assertEqual(messages['upload_private_bytes'], 'Failed uploading to private bucket "evidence": 500 boom')
        self.assertEqual(messages['signed_object_url'], f'Could not sign {RAW_PATH}: 500 boom')
        self.assertEqual(messages['signed_object_urls'], 'Could not sign 1 object(s): 500 boom')
        self.assertEqual(messages['delete_private_objects'], 'Could not delete 1 object(s): 500 boom')
        self.assertEqual(messages['delete_public_objects'], 'Could not delete 1 public object(s): 500 boom')
        self.assertEqual(
            messages['move_object'], f'Could not move videos/{RAW_PATH} to evidence/{RAW_PATH}: 500 boom')
        self.assertEqual(messages['download_private_bytes'], f'Could not fetch {RAW_PATH}: 500')


class StorageConfigurationTests(SimpleTestCase):
    """A missing URL or key raises before anything is sent."""

    def setUp(self):
        for method in ('post', 'delete', 'get'):
            patcher = patch(f'apps.storage.requests.{method}')
            setattr(self, method, patcher.start())
            self.addCleanup(patcher.stop)

    def assert_nothing_sent(self):
        for method in (self.post, self.delete, self.get):
            method.assert_not_called()

    def configured(self, url, key):
        return patch.multiple('apps.storage', SUPABASE_URL=url, SUPABASE_SERVICE_KEY=key)

    def test_a_missing_url_is_reported(self):
        for name, (call, _method, _key_first) in REQUESTING_HELPERS.items():
            with self.subTest(name), self.configured(None, 'test-key'):
                with self.assertRaisesMessage(RuntimeError, 'SUPABASE_URL is not configured'):
                    call()
        self.assert_nothing_sent()

    def test_an_empty_url_is_reported(self):
        for name, (call, _method, _key_first) in REQUESTING_HELPERS.items():
            with self.subTest(name), self.configured('', 'test-key'):
                with self.assertRaisesMessage(RuntimeError, 'SUPABASE_URL is not configured'):
                    call()
        self.assert_nothing_sent()

    def test_a_missing_key_is_reported(self):
        for name, (call, _method, _key_first) in REQUESTING_HELPERS.items():
            with self.subTest(name), self.configured(HOST, None):
                with self.assertRaisesMessage(RuntimeError, 'SUPABASE_SERVICE_KEY is not configured'):
                    call()
        self.assert_nothing_sent()

    def test_with_both_missing_the_uploads_name_the_key_and_the_rest_the_url(self):
        for name, (call, _method, key_first) in REQUESTING_HELPERS.items():
            expected = 'SUPABASE_SERVICE_KEY' if key_first else 'SUPABASE_URL'
            with self.subTest(name), self.configured(None, None):
                with self.assertRaisesMessage(RuntimeError, f'{expected} is not configured'):
                    call()
        self.assert_nothing_sent()

    def test_public_object_url_needs_only_the_url(self):
        with self.configured(HOST, None):
            self.assertEqual(
                storage.public_object_url('videos', 'a/b.mp4'), f'{BASE}/object/public/videos/a/b.mp4')
        with self.configured(None, 'test-key'):
            with self.assertRaisesMessage(RuntimeError, 'SUPABASE_URL is not configured'):
                storage.public_object_url('videos', 'a/b.mp4')

    def test_an_empty_key_is_still_a_key(self):
        # Only None counts as missing.
        with self.configured(HOST, ''):
            self.post.return_value.ok = True
            storage.move_object('videos', 'a', 'evidence', 'a')
        self.assertEqual(self.post.call_args.kwargs['headers'], {'Authorization': 'Bearer '})

    def test_empty_path_lists_return_before_any_configuration_check(self):
        with self.configured(None, None):
            for paths in ([], ['']):
                self.assertIsNone(storage.delete_private_objects(paths))
                self.assertIsNone(storage.delete_public_objects(paths))
                self.assertEqual(storage.signed_object_urls(paths, bucket='evidence', expires_in=60), {})
        self.assert_nothing_sent()
