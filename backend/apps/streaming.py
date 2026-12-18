"""Sending a file as a download that streams under ASGI.

Django's StreamingHttpResponse, served over ASGI (daphne), turns a sync
iterator into a list before sending its first byte. An async iterator is sent
as it is read, so the server holds one block at a time.
"""

from __future__ import annotations

import io

from asgiref.sync import sync_to_async
from django.http import StreamingHttpResponse

BLOCK_SIZE = 256 * 1024


class _AsyncFileIterator:
    """Reads file_obj in blocks off the event loop and closes it at the end.

    Only __aiter__/__anext__ on purpose: StreamingHttpResponse tries iter()
    first and treats the content as async only when that fails. close() puts
    it in the response's resource closers, so the file is also closed when the
    response is (after sending, or on a client disconnect).
    """

    def __init__(self, file_obj, block_size: int):
        self._file = file_obj
        self._block_size = block_size
        self._closed = False

    def __aiter__(self):
        return self

    async def __anext__(self) -> bytes:
        if self._closed:
            raise StopAsyncIteration
        try:
            chunk = await sync_to_async(self._file.read)(self._block_size)
        except BaseException:
            self.close()
            raise
        if not chunk:
            self.close()
            raise StopAsyncIteration
        return chunk

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._file.close()


def async_file_response(file_obj, *, filename: str, content_type: str,
                        block_size: int = BLOCK_SIZE) -> StreamingHttpResponse:
    """An attachment response that streams file_obj from its current position."""
    start = file_obj.tell()
    file_obj.seek(0, io.SEEK_END)
    length = file_obj.tell() - start
    file_obj.seek(start)

    response = StreamingHttpResponse(_AsyncFileIterator(file_obj, block_size), content_type=content_type)
    response['Content-Length'] = str(length)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
