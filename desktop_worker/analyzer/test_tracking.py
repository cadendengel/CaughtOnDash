"""Tests for tracking.py, on synthetic boxes and clips only (no torch or YOLO)."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np

import tracking


def _car(x, y=50, w=40, h=30, conf=0.9, label='car'):
    return (label, conf, (x, y, x + w, y + h))


class TrackerTests(unittest.TestCase):
    def test_the_same_car_across_frames_is_one_track(self):
        tracker = tracking.Tracker()
        for i in range(5):
            tracker.update(i * 0.2, [_car(100 + 5 * i)])
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]['id'], 1)
        self.assertEqual(tracks[0]['label'], 'car')
        self.assertEqual(len(tracks[0]['observations']), 5)
        self.assertTrue(tracks[0]['confirmed'])
        self.assertEqual(tracks[0]['observations'][1],
                         {'t_seconds': 0.2, 'bbox': [105.0, 50.0, 145.0, 80.0], 'confidence': 0.9})
        self.assertEqual(set(tracks[0]), {'id', 'label', 'observations', 'confirmed'})

    def test_different_labels_never_merge(self):
        tracker = tracking.Tracker()
        for i in range(3):
            tracker.update(i * 0.2, [_car(100), _car(100, label='truck')])
        tracks = tracker.tracks()
        self.assertEqual([t['label'] for t in tracks], ['car', 'truck'])
        self.assertEqual([len(t['observations']) for t in tracks], [3, 3])

    def test_far_apart_boxes_never_merge(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        # Shifted 25 px of 40: IoU = 15*30 / (2*1200 - 450) ~= 0.23, below 0.3.
        self.assertLess(tracking.iou((100, 50, 140, 80), (125, 50, 165, 80)), tracking.TRACK_MIN_IOU)
        tracker.update(0.2, [_car(125)])
        self.assertEqual([t['id'] for t in tracker.tracks()], [1, 2])

    def test_two_cars_in_one_frame_keep_their_own_tracks(self):
        tracker = tracking.Tracker()
        for i in range(4):
            # Listed in swapped order each frame: matching is by overlap, not position.
            frame = [_car(10 + 3 * i), _car(200 - 3 * i)]
            tracker.update(i * 0.2, frame if i % 2 == 0 else frame[::-1])
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 2)
        self.assertEqual([t['observations'][-1]['bbox'][0] for t in tracks], [19.0, 191.0])

    def test_greedy_matching_takes_the_best_overlap_first(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        # Both overlap track 1; the closer one (IoU 0.78) wins, the other starts track 2.
        tracker.update(0.2, [_car(115), _car(105)])
        tracks = tracker.tracks()
        self.assertEqual(tracks[0]['observations'][-1]['bbox'][0], 105.0)
        self.assertEqual(tracks[1]['observations'][0]['bbox'][0], 115.0)

    def test_a_track_survives_two_missed_frames(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        tracker.update(0.2, [])
        tracker.update(0.4, [])
        tracker.update(0.6, [_car(102)])
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 1)
        self.assertEqual([o['t_seconds'] for o in tracks[0]['observations']], [0.0, 0.6])

    def test_a_track_closes_after_the_third_missed_frame(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        for t in (0.2, 0.4, 0.6):
            tracker.update(t, [])
        tracker.update(0.8, [_car(100)])
        self.assertEqual([t['id'] for t in tracker.tracks()], [1, 2])

    def test_a_miss_is_counted_while_other_objects_are_seen(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        for t in (0.2, 0.4, 0.6):
            tracker.update(t, [_car(300, label='person')])
        tracker.update(0.8, [_car(100)])
        self.assertEqual([t['label'] for t in tracker.tracks()], ['car', 'person', 'car'])

    def test_one_or_two_observations_are_not_confirmed(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100), _car(300)])
        tracker.update(0.2, [_car(100)])
        tracks = tracker.tracks()
        self.assertEqual([len(t['observations']) for t in tracks], [2, 1])
        self.assertEqual([t['confirmed'] for t in tracks], [False, False])

    def test_reset_closes_every_open_track(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        tracker.update(0.2, [_car(100)])
        tracker.reset()
        tracker.update(0.4, [_car(100)])
        tracks = tracker.tracks()
        self.assertEqual([t['id'] for t in tracks], [1, 2])
        self.assertEqual([len(t['observations']) for t in tracks], [2, 1])

    def test_iou_of_empty_boxes_is_zero(self):
        self.assertEqual(tracking.iou((5, 5, 5, 5), (5, 5, 5, 5)), 0.0)
        self.assertEqual(tracking.iou((0, 0, 10, 10), (0, 0, 10, 10)), 1.0)


class _Box:
    def __init__(self, cls, conf, xyxy):
        self.cls, self.conf = cls, conf
        self.xyxy = np.array([xyxy], dtype=float)


class _Prediction:
    names = {0: 'car', 1: 'truck', 2: 'pedestrian'}

    def __init__(self, boxes):
        self.boxes = boxes


class _FakeModel:
    """Stands in for YOLO: the same car and pedestrian in every frame."""

    def __init__(self):
        self.calls = 0
        self.widths = []
        self.kwargs = []

    def predict(self, frame, **kwargs):
        self.calls += 1
        self.widths.append(frame.shape[1])
        self.kwargs.append(kwargs)
        return [_Prediction([_Box(0, 0.8, (20, 30, 60, 60)), _Box(2, 0.6, (90, 20, 100, 50))])]


class _CaptureSpy:
    """Wraps a real cv2.VideoCapture and records every set() call."""

    instances = []

    def __init__(self, path):
        self._capture = _REAL_CAPTURE(path)
        self.sets = []
        _CaptureSpy.instances.append(self)

    def set(self, prop, value):
        self.sets.append((prop, value))
        return self._capture.set(prop, value)

    def __getattr__(self, name):
        return getattr(self._capture, name)


_REAL_CAPTURE = cv2.VideoCapture


def _write_clip(path, colours, fps=10, size=(160, 120)):
    """An MJPG clip of near-constant frames, one per entry of `colours` (BGR)."""
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
    for i, colour in enumerate(colours):
        frame = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        frame[:] = colour
        frame[0, 0] = (i % 7) * 4   # near-constant, not identical
        writer.write(frame)
    writer.release()


class TrackClipTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'clip.avi')

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_samples_at_5_fps_in_order_without_seeking(self):
        _write_clip(self.path, [(255, 0, 0)] * 40)   # 4 s at 10 fps
        model = _FakeModel()
        _CaptureSpy.instances = []
        with mock.patch.object(cv2, 'VideoCapture', _CaptureSpy):
            result = tracking.track_clip(self.path, {'fps': 10.0, 'frame_count': 40, 'duration_seconds': 4.0},
                                         model, 'cpu')
        self.assertTrue(result['available'])
        self.assertEqual(result['fps'], 5.0)
        self.assertAlmostEqual(model.calls, 20, delta=1)
        self.assertEqual(result['frames'], model.calls)
        self.assertEqual(result['cuts'], 0)
        self.assertEqual((result['frame_width'], result['frame_height']), (160, 120))
        self.assertEqual(len(_CaptureSpy.instances), 1)
        seeks = [s for s in _CaptureSpy.instances[0].sets if s[0] == cv2.CAP_PROP_POS_FRAMES]
        self.assertEqual(seeks, [])
        self.assertEqual(model.kwargs[0], {'conf': 0.35, 'device': 'cpu', 'verbose': False})
        # One car and one person (aliased from 'pedestrian'), each seen in every sample.
        tracks = result['tracks']
        self.assertEqual([(t['label'], t['confirmed']) for t in tracks], [('car', True), ('person', True)])
        self.assertEqual(len(tracks[0]['observations']), model.calls)
        self.assertEqual(tracks[0]['observations'][1]['t_seconds'], 0.2)
        self.assertEqual(tracks[0]['observations'][0]['bbox'], [20.0, 30.0, 60.0, 60.0])

    def test_duration_falls_back_to_frame_count_and_fps_to_30(self):
        _write_clip(self.path, [(255, 0, 0)] * 40)
        model = _FakeModel()
        # 451 s of frames at the assumed 30 fps: skipped before any decode.
        result = tracking.track_clip(self.path, {'fps': 0, 'frame_count': 451 * 30}, model, 'cpu')
        self.assertFalse(result['available'])
        self.assertEqual(model.calls, 0)

    def test_long_clips_are_thinned_then_skipped(self):
        self.assertEqual(tracking.sample_rate(4.0), 5.0)
        self.assertEqual(tracking.sample_rate(180.0), 5.0)
        self.assertEqual(tracking.sample_rate(300.0), 3.0)
        self.assertEqual(tracking.sample_rate(450.0), 2.0)
        self.assertIsNone(tracking.sample_rate(451.0))

        _write_clip(self.path, [(255, 0, 0)] * 40)
        model = _FakeModel()
        thinned = tracking.track_clip(self.path, {'fps': 10.0, 'frame_count': 40, 'duration_seconds': 300.0},
                                      model, 'cpu')
        self.assertTrue(thinned['available'])
        self.assertEqual(thinned['fps'], 3.0)
        self.assertAlmostEqual(thinned['frames'], 12, delta=1)

        model = _FakeModel()
        skipped = tracking.track_clip(self.path, {'fps': 10.0, 'frame_count': 4510, 'duration_seconds': 451.0},
                                      model, 'cpu')
        self.assertEqual(skipped, {'available': False, 'skipped': True, 'reason': 'clip longer than 450 s'})
        self.assertEqual(model.calls, 0)

    def test_no_track_spans_a_scene_cut(self):
        # Saturated blue, then saturated red: grey shades would share one HSV bin.
        _write_clip(self.path, [(255, 0, 0)] * 20 + [(0, 0, 255)] * 20)
        model = _FakeModel()
        result = tracking.track_clip(self.path, {'fps': 10.0, 'frame_count': 40, 'duration_seconds': 4.0},
                                     model, 'cpu')
        self.assertEqual(result['cuts'], 1)
        cars = [t for t in result['tracks'] if t['label'] == 'car']
        self.assertEqual(len(cars), 2)
        self.assertLess(cars[0]['observations'][-1]['t_seconds'], 2.0)
        self.assertGreaterEqual(cars[1]['observations'][0]['t_seconds'], 2.0)

    def test_padded_video_is_tracked_in_content_pixels(self):
        _write_clip(self.path, [(255, 0, 0)] * 20)
        model = _FakeModel()
        box = {'x': 10, 'y': 0, 'width': 140, 'height': 120, 'padded_width': 160, 'padded_height': 120}
        result = tracking.track_clip(self.path, {'fps': 10.0, 'frame_count': 20, 'duration_seconds': 2.0},
                                     model, 'cpu', box=box)
        self.assertEqual((result['frame_width'], result['frame_height']), (140, 120))
        self.assertTrue(model.widths)
        self.assertEqual(set(model.widths), {140})

    def test_an_unreadable_video_raises(self):
        with open(self.path, 'wb') as handle:
            handle.write(b'not a video')
        with self.assertRaises(RuntimeError):
            tracking.track_clip(self.path, {'fps': 10.0, 'frame_count': 40, 'duration_seconds': 4.0},
                                _FakeModel(), 'cpu')


if __name__ == '__main__':
    unittest.main()
