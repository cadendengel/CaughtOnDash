"""async_file_response: a file sent in blocks under ASGI, always closed."""

import io
import os
import tempfile

from asgiref.sync import async_to_sync
from django.http import StreamingHttpResponse
from django.test import SimpleTestCase

from apps.streaming import BLOCK_SIZE, async_file_response

SIZE = 600 * 1024


async def _chunks(response) -> list[bytes]:
    return [chunk async for chunk in response.streaming_content]


def _file(data: bytes):
    f = tempfile.TemporaryFile()
    f.write(data)
    f.seek(0)
    return f


class AsyncFileResponseTests(SimpleTestCase):
    def setUp(self):
        self.data = os.urandom(SIZE)

    def _response(self, f):
        return async_file_response(f, filename='incident-42-20261218-093000.zip', content_type='application/zip')

    def test_block_size_is_256_kib(self):
        self.assertEqual(BLOCK_SIZE, 256 * 1024)

    def test_headers_and_async_content(self):
        f = _file(self.data)
        response = self._response(f)
        try:
            self.assertIsInstance(response, StreamingHttpResponse)
            self.assertTrue(response.is_async)
            self.assertEqual(response['Content-Type'], 'application/zip')
            self.assertEqual(response['Content-Disposition'], 'attachment; filename="incident-42-20261218-093000.zip"')
            self.assertEqual(response['Content-Length'], str(SIZE))
        finally:
            response.close()

    def test_a_large_file_arrives_in_blocks_byte_for_byte(self):
        f = _file(self.data)
        chunks = async_to_sync(_chunks)(self._response(f))
        self.assertGreaterEqual(len(chunks), 3)
        self.assertTrue(all(len(c) <= BLOCK_SIZE for c in chunks))
        self.assertEqual(b''.join(chunks), self.data)

    def test_content_length_counts_from_the_current_position(self):
        f = _file(self.data)
        f.seek(10)
        response = self._response(f)
        self.assertEqual(response['Content-Length'], str(SIZE - 10))
        self.assertEqual(f.tell(), 10)   # position restored
        self.assertEqual(b''.join(async_to_sync(_chunks)(response)), self.data[10:])

    def test_the_file_is_closed_once_the_body_is_read(self):
        f = _file(self.data)
        async_to_sync(_chunks)(self._response(f))
        self.assertTrue(f.closed)

    def test_the_file_is_closed_when_the_response_is_closed_unread(self):
        f = _file(self.data)
        response = self._response(f)
        self.assertFalse(f.closed)
        response.close()   # what the ASGI handler does when the client goes away
        self.assertTrue(f.closed)
        response.close()   # closing twice is harmless
        self.assertTrue(f.closed)

    def test_the_file_is_closed_when_a_read_fails(self):
        class FailingFile(io.BytesIO):
            def read(self, size=-1):
                raise OSError('disk gone')

        f = FailingFile(self.data)
        response = self._response(f)
        with self.assertRaises(OSError):
            async_to_sync(_chunks)(response)
        self.assertTrue(f.closed)
