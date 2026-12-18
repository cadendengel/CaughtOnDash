"""Tests for frames.scan, and for the jolt measurement and contact sheet it feeds.

Synthetic clips only (cv2.VideoWriter); no detector, no ffmpeg.
"""

import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

import cv2
import numpy as np

import evidence
import frames
import moments
from test_eval_nexar import _knocked_clip


def _random_clip(path: str, count: int = 60, fps: float = 10.0, size=(160, 120)):
    """An MJPG clip of independent random frames: every frame differs, seeks are exact."""
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
    rng = np.random.default_rng(3)
    for _ in range(count):
        writer.write(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8))
    writer.release()


def _cut_clip(path: str, fps: float = 30.0, seconds: float = 4.0, cut_at: float = 2.0):
    """Two differently coloured textured scenes, each panning, with a hard cut between."""
    rng = np.random.default_rng(4)
    texture = cv2.GaussianBlur(rng.integers(0, 255, (400, 900), dtype=np.uint8), (0, 0), 2)
    first = np.dstack([texture // 4, texture // 3, texture])          # reddish (BGR)
    second = np.dstack([texture, texture // 2 + 60, texture // 5])    # bluish-green
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), fps, (320, 180))
    cut = round(cut_at * fps)
    for index in range(round(seconds * fps)):
        scene = first if index < cut else second
        x = 100 + index
        writer.write(np.ascontiguousarray(scene[100:280, x:x + 320]))
    writer.release()


def _stutter_clip(path: str, fps: float = 30.0, seconds: float = 4.0):
    """A panning scene where the camera repeats each image for several frames, as a
    dashcam dropping frames does: many 10 fps samples are exact repeats."""
    rng = np.random.default_rng(5)
    scene = cv2.GaussianBlur(rng.integers(0, 255, (400, 900), dtype=np.uint8), (0, 0), 2)
    scene = cv2.cvtColor(scene, cv2.COLOR_GRAY2BGR)
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), fps, (320, 180))
    for index in range(round(seconds * fps)):
        x = 100 + 4 * (index // 7)
        writer.write(np.ascontiguousarray(scene[100:280, x:x + 320]))
    writer.release()


def _old_measure_shifts(capture, fps, box):
    """A verbatim copy of moments.measure_shifts before frames.scan (FAC-453)."""
    import detection
    from moments import CUT_MAX_CORRELATION, DUPLICATE_MAX_DIFF, JOLT_FPS, JOLT_WIDTH

    fps = fps or 30.0
    step = max(1, round(fps / JOLT_FPS))
    capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
    shifts, cuts = [], []
    previous = previous_hist = None
    previous_index = 0
    index = 0
    while True:
        # grab() skips the decode-to-image for frames that are not sampled.
        if not capture.grab():
            break
        if index % step == 0:
            ok, frame = capture.retrieve()
            if ok:
                frame = detection.crop_to_content(frame, box)
                height, width = frame.shape[:2]
                small = cv2.resize(frame, (JOLT_WIDTH, max(1, round(height * JOLT_WIDTH / width))))
                grey = np.float32(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
                hist = cv2.calcHist([cv2.cvtColor(small, cv2.COLOR_BGR2HSV)], [0, 1], None, [16, 16], [0, 180, 0, 256])
                cv2.normalize(hist, hist)
                if previous is not None and previous.shape == grey.shape:
                    if float(np.mean(np.abs(grey - previous))) <= DUPLICATE_MAX_DIFF:
                        index += 1
                        continue   # a repeated frame: wait for the next real one
                    if cv2.compareHist(previous_hist, hist, cv2.HISTCMP_CORREL) < CUT_MAX_CORRELATION:
                        cuts.append(round(index / fps, 2))
                    else:
                        steps = max(1.0, (index - previous_index) / step)
                        (dx, dy), response = cv2.phaseCorrelate(previous, grey)
                        shifts.append((index / fps, float(dx) / steps, float(dy) / steps, float(response)))
                previous, previous_hist, previous_index = grey, hist, index
        index += 1
    return shifts, cuts


class _Collect:
    """A consumer keeping copies of the frames it wants."""

    def __init__(self, wanted=None, last_index=None):
        self.wanted = wanted
        self.last_index = last_index
        self.taken = []

    def wants(self, index):
        return self.wanted is None or index in self.wanted

    def take(self, index, frame):
        self.taken.append((index, frame))


_RealCapture = cv2.VideoCapture


class _RecordingCapture:
    """A real cv2.VideoCapture that counts set() and grab() calls."""

    def __init__(self, *args, during_scan=False):
        self._capture = _RealCapture(*args)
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
def _recording():
    """Patch cv2.VideoCapture; yield every capture made, tagged if frames.scan made it."""
    made = []
    state = {'in_scan': False}
    real_scan = frames.scan

    def factory(*args):
        capture = _RecordingCapture(*args, during_scan=state['in_scan'])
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


class _ClipTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.directory, name)


class ScanTests(_ClipTest):
    def setUp(self):
        super().setUp()
        self.clip = self.path('clip.avi')
        _random_clip(self.clip, count=60)

    def _seeked(self, index):
        capture = _RealCapture(self.clip)
        try:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            self.assertTrue(ok)
            return frame
        finally:
            capture.release()

    def test_delivers_the_frames_a_seek_would_without_seeking(self):  # AC-1
        consumer = _Collect({0, 7, 30, 59}, last_index=59)
        with _recording() as made:
            grabbed = frames.scan(self.clip, [consumer])

        self.assertEqual(len(made), 1)
        self.assertEqual(made[0].set_calls, 0)
        self.assertEqual(grabbed, 60)
        self.assertEqual([i for i, _ in consumer.taken], [0, 7, 30, 59])
        for index, frame in consumer.taken:   # compared after the scan: no buffer reuse
            self.assertTrue(np.array_equal(frame, self._seeked(index)), index)

    def test_retrieves_only_wanted_frames(self):
        consumer = _Collect({3}, last_index=None)
        with _recording() as made:
            self.assertEqual(frames.scan(self.clip, [consumer]), 60)
        self.assertEqual(made[0].retrieve_calls, 1)
        self.assertEqual(made[0].grab_calls, 61)

    def test_every_wanting_consumer_gets_the_frame_in_order(self):
        evens = _Collect({0, 2, 4}, last_index=4)
        threes = _Collect({0, 3}, last_index=3)
        frames.scan(self.clip, [evens, threes])
        self.assertEqual([i for i, _ in evens.taken], [0, 2, 4])
        self.assertEqual([i for i, _ in threes.taken], [0, 3])
        self.assertIs(evens.taken[0][1], threes.taken[0][1])

    def test_stops_early_when_no_consumer_reads_to_the_end(self):  # AC-2
        self.assertLessEqual(frames.scan(self.clip, [_Collect({0, 5}, last_index=5)]), 6)
        self.assertEqual(frames.scan(self.clip, [_Collect({0, 5}, last_index=5), _Collect(set(), None)]), 60)
        self.assertEqual(frames.scan(self.clip, [_Collect(set(), last_index=None)]), 60)

    def test_a_last_index_past_the_end_stops_at_the_end(self):
        consumer = _Collect({10, 500}, last_index=500)
        self.assertEqual(frames.scan(self.clip, [consumer]), 60)
        self.assertEqual([i for i, _ in consumer.taken], [10])

    def test_a_failed_retrieve_is_skipped(self):
        consumer = _Collect({1, 2, 3}, last_index=3)
        capture = _RecordingCapture(self.clip)
        capture.fail_retrieve = {2}
        with mock.patch('cv2.VideoCapture', lambda *args: capture):
            grabbed = frames.scan(self.clip, [consumer])
        self.assertEqual(grabbed, 4)
        self.assertEqual([i for i, _ in consumer.taken], [1, 3])

    def test_progress_is_monotonic_and_ends_at_100(self):
        seen = []
        frames.scan(self.clip, [_Collect({0}, last_index=19)], on_progress=seen.append)
        self.assertEqual(seen, sorted(set(seen)))
        self.assertEqual(seen[-1], 100)

        seen = []
        frames.scan(self.clip, [_Collect(set(), last_index=None)], on_progress=seen.append)
        self.assertEqual(seen, sorted(set(seen)))
        self.assertEqual(seen[-1], 100)

    def test_no_consumers_reads_nothing(self):
        self.assertEqual(frames.scan(self.clip, []), 0)

    def test_a_missing_file_raises_runtime_error(self):  # AC-5
        with self.assertRaises(RuntimeError):
            frames.scan(self.path('missing.mp4'), [_Collect()])


class ShiftTests(_ClipTest):  # AC-3
    def _check_unchanged(self, clip, fps, expect_cuts):
        capture = _RealCapture(clip)
        try:
            expected = _old_measure_shifts(capture, fps, None)
            via_wrapper = moments.measure_shifts(capture, fps, None)
        finally:
            capture.release()
        meter = moments.ShiftMeter(fps, None)
        with _recording() as made:
            frames.scan(clip, [meter])
        self.assertEqual(sum(c.set_calls for c in made), 0)

        self.assertTrue(expected[0])
        self.assertEqual(bool(expected[1]), expect_cuts)
        self.assertEqual(meter.result(), expected)
        self.assertEqual(via_wrapper, expected)

    def test_knocked_clip_shifts_are_unchanged(self):
        clip = self.path('knock.mp4')
        _knocked_clip(clip)
        self._check_unchanged(clip, 30.0, expect_cuts=False)

    def test_hard_cut_clip_shifts_and_cuts_are_unchanged(self):
        clip = self.path('cut.mp4')
        _cut_clip(clip)
        self._check_unchanged(clip, 30.0, expect_cuts=True)

    def test_repeated_frames_shifts_are_unchanged(self):
        clip = self.path('stutter.avi')
        _stutter_clip(clip)
        self._check_unchanged(clip, 30.0, expect_cuts=False)

    def test_unknown_fps_defaults_to_30(self):
        clip = self.path('knock.mp4')
        _knocked_clip(clip)
        capture = _RealCapture(clip)
        try:
            expected = _old_measure_shifts(capture, 0, None)
        finally:
            capture.release()
        meter = moments.ShiftMeter(None, None)
        frames.scan(clip, [meter])
        self.assertEqual(meter.step, 3)
        self.assertEqual(meter.result(), expected)

    def test_measure_shifts_rewinds_a_capture_moved_by_a_seek(self):
        clip = self.path('knock.mp4')
        _knocked_clip(clip)
        capture = _RealCapture(clip)
        try:
            expected = _old_measure_shifts(capture, 30.0, None)
            capture.set(cv2.CAP_PROP_POS_FRAMES, 90)   # as content_box leaves it
            self.assertEqual(moments.measure_shifts(capture, 30.0, None), expected)
        finally:
            capture.release()


class FindTests(_ClipTest):
    def test_find_measures_jolt_through_scan(self):
        clip = self.path('knock.mp4')
        _knocked_clip(clip)
        metadata = {'fps': 30.0, 'frame_count': 180, 'duration_seconds': 6.0}
        with mock.patch.object(moments, 'read_audio', return_value=None), _recording() as made:
            summary, artifacts = moments.find(clip, metadata, None)

        self.assertTrue(summary['available'])
        self.assertEqual(summary['signals']['jolt'], 'measured')
        self.assertTrue(any(abs(m['t_seconds'] - 3.0) <= 0.5 for m in summary['moments'] + summary['possible']))
        scanned = [c for c in made if c.during_scan]
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0].set_calls, 0)
        self.assertEqual(scanned[0].grab_calls, 181)   # 180 frames and the failed grab at the end

    def test_find_on_a_missing_file_is_unavailable(self):  # AC-5
        with mock.patch.object(moments, 'read_audio', return_value=None):
            summary, artifacts = moments.find(self.path('missing.mp4'), {'fps': 30.0}, self.directory)
        self.assertEqual(summary, {'available': False, 'reason': 'video could not be reopened'})
        self.assertEqual(artifacts, [])


class ContactSheetTests(_ClipTest):
    def setUp(self):
        super().setUp()
        self.clip = self.path('clip.avi')
        _random_clip(self.clip, count=100, fps=10.0)   # 10 s at 10 fps
        self.out = self.path('out')

    def test_same_tiles_without_seeks(self):  # AC-4
        with _recording() as made:
            sheet = evidence.contact_sheet(self.clip, {'fps': 10.0, 'frame_count': 100}, self.out)

        n = len(evidence.contact_sheet_indices(100, 10.0))
        columns, rows = evidence.grid_shape(n)
        self.assertEqual(sheet['label'], f'{n} frames, {columns}x{rows}')
        self.assertEqual(sheet['kind'], 'contact_sheet')
        self.assertTrue(os.path.isfile(os.path.join(self.out, 'contact_sheet.jpg')))
        scanned = [c for c in made if c.during_scan]
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0].set_calls, 0)
        # Stops right after the last tile rather than decoding to the end.
        self.assertEqual(scanned[0].grab_calls, max(evidence.contact_sheet_indices(100, 10.0)) + 1)

    def test_tiles_are_the_seeked_frames_with_their_labels(self):
        captured = {}
        real_write = evidence.write_sheet

        def keep(frames_, target, **kwargs):
            captured['frames'] = frames_
            return real_write(frames_, target, **kwargs)

        with mock.patch.object(evidence, 'write_sheet', side_effect=keep):
            evidence.contact_sheet(self.clip, {'fps': 10.0, 'frame_count': 100}, self.out)

        indices = evidence.contact_sheet_indices(100, 10.0)
        self.assertEqual([label for _, label in captured['frames']],
                         [evidence.format_timestamp(i / 10.0) for i in indices])
        capture = _RealCapture(self.clip)
        try:
            for (tile, _), index in zip(captured['frames'], indices):
                capture.set(cv2.CAP_PROP_POS_FRAMES, index)
                ok, frame = capture.read()
                self.assertTrue(ok)
                self.assertTrue(np.array_equal(tile, frame), index)
        finally:
            capture.release()

    def test_an_overstated_frame_count_keeps_the_frames_that_exist(self):  # AC-5
        sheet = evidence.contact_sheet(self.clip, {'fps': 10.0, 'frame_count': 200}, self.out)
        existing = [i for i in evidence.contact_sheet_indices(200, 10.0) if i < 100]
        self.assertTrue(existing)
        self.assertTrue(sheet['label'].startswith(f'{len(existing)} frames, '))

    def test_a_missing_file_gives_no_sheet(self):
        self.assertIsNone(evidence.contact_sheet(self.path('missing.mp4'), {'fps': 10.0, 'frame_count': 100}, self.out))

    def test_no_frames_gives_no_sheet(self):
        self.assertIsNone(evidence.contact_sheet(self.clip, {'fps': 10.0, 'frame_count': 0}, self.out))


if __name__ == '__main__':
    unittest.main()
