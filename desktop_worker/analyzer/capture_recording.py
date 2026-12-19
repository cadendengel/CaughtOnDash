"""A real cv2.VideoCapture wrapped to count its calls, for tests that assert how a clip is read.

Not a test module (no test_ prefix), so unittest discovery does not load it.
"""

from contextlib import contextmanager
from unittest import mock

import cv2

import frames

REAL_CAPTURE = cv2.VideoCapture


class RecordingCapture:
    """A real cv2.VideoCapture that counts set() and grab() calls."""

    def __init__(self, *args, during_scan=False):
        self._capture = REAL_CAPTURE(*args)
        self.during_scan = during_scan
        self.set_calls = 0
        self.grab_calls = 0
        self.retrieve_calls = 0
        self.fail_retrieve = set()   # which retrieve() calls (1-based) report failure

    def retrieve(self, *args):
        self.retrieve_calls += 1
        if self.retrieve_calls in self.fail_retrieve:
            return False, None
        return self._capture.retrieve(*args)

    def set(self, *args):
        self.set_calls += 1
        return self._capture.set(*args)

    def grab(self):
        self.grab_calls += 1
        return self._capture.grab()

    def __getattr__(self, name):
        return getattr(self._capture, name)


@contextmanager
def recording():
    """Patch cv2.VideoCapture; yield every capture made, tagged if frames.scan made it."""
    made = []
    state = {'in_scan': False}
    real_scan = frames.scan

    def factory(*args):
        capture = RecordingCapture(*args, during_scan=state['in_scan'])
        made.append(capture)
        return capture

    def scan(*args, **kwargs):
        state['in_scan'] = True
        try:
            return real_scan(*args, **kwargs)
        finally:
            state['in_scan'] = False

    with mock.patch('cv2.VideoCapture', factory), mock.patch.object(frames, 'scan', scan):
        yield made
