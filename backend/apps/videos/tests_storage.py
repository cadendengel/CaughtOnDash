"""Timeouts on the calls apps/storage.py makes to Supabase. requests.post is always mocked."""
from __future__ import annotations

from unittest.mock import patch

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
