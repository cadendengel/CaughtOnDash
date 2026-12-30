"""Tests for tracking.py, on synthetic boxes and clips only (no torch or YOLO)."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np

import detection
import frames
import moments
import risk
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

    def test_latest_names_the_tracks_of_the_last_update_only(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100), _car(500)])
        tracker.update(0.2, [_car(505), _car(900)])
        self.assertEqual([(number, seen['t_seconds'], seen['bbox'][0]) for number, seen in tracker.latest()],
                         [(2, 0.2, _car(505)[2][0]), (3, 0.2, _car(900)[2][0])])
        tracker.update(0.4, [])
        self.assertEqual(tracker.latest(), [])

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
    """Stands in for YOLO: the same car and pedestrian in every frame.

    Takes a list of frames (or one ndarray, like test_detection._FrameModel)
    and returns one prediction per frame; records batch sizes and kwargs.
    """

    def __init__(self):
        self.calls = 0          # predict calls
        self.batches = []       # frames per call
        self.widths = []        # width of every predicted frame
        self.kwargs = []        # keyword arguments per call

    def predict(self, frames, **kwargs):
        if isinstance(frames, np.ndarray):
            frames = [frames]
        self.calls += 1
        self.batches.append(len(frames))
        self.kwargs.append(kwargs)
        self.widths.extend(frame.shape[1] for frame in frames)
        return [self.prediction(frame) for frame in frames]

    def prediction(self, frame):
        return _Prediction([_Box(0, 0.8, (20, 30, 60, 60)), _Box(2, 0.6, (90, 20, 100, 50))])


class _ContentModel(_FakeModel):
    """Boxes that depend on each frame's content: the car moves with the frame's blue."""

    def prediction(self, frame):
        x = 20 + int(frame[60, 80, 0]) // 8
        return _Prediction([_Box(0, 0.5 + float(frame[60, 80, 2]) / 1000, (x, 30, x + 40, 60))])


class _ShortModel(_FakeModel):
    """Answers one prediction fewer than the frames it was given."""

    def predict(self, frames, **kwargs):
        return super().predict(frames, **kwargs)[:-1]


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
        self.assertAlmostEqual(sum(model.batches), 20, delta=1)
        self.assertEqual(result['frames'], sum(model.batches))
        self.assertEqual(result['cuts'], 0)
        self.assertEqual((result['frame_width'], result['frame_height']), (160, 120))
        self.assertEqual(len(_CaptureSpy.instances), 1)
        seeks = [s for s in _CaptureSpy.instances[0].sets if s[0] == cv2.CAP_PROP_POS_FRAMES]
        self.assertEqual(seeks, [])
        self.assertEqual(model.kwargs[0], {'conf': 0.35, 'device': 'cpu', 'half': False, 'verbose': False})
        # One car and one person (aliased from 'pedestrian'), each seen in every sample.
        tracks = result['tracks']
        self.assertEqual([(t['label'], t['confirmed']) for t in tracks], [('car', True), ('person', True)])
        self.assertEqual(len(tracks[0]['observations']), sum(model.batches))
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
        self.assertEqual(sum(model.batches), thinned['frames'])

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

    META = {'fps': 10.0, 'frame_count': 40, 'duration_seconds': 4.0}

    def test_samples_are_predicted_in_batches_of_batch_size(self):
        _write_clip(self.path, [(255, 0, 0)] * 40)
        model = _FakeModel()
        tracking.track_clip(self.path, self.META, model, 'cpu')
        self.assertEqual(model.batches, [16, 4])
        with mock.patch.object(detection, 'BATCH_SIZE', 8):
            patched = _FakeModel()
            tracking.track_clip(self.path, self.META, patched, 'cpu')
        self.assertEqual(patched.batches, [8, 8, 4])
        for kwargs in model.kwargs + patched.kwargs:
            self.assertEqual(kwargs, {'conf': 0.35, 'device': 'cpu', 'half': False, 'verbose': False})

    def test_half_precision_is_used_on_cuda_only(self):
        _write_clip(self.path, [(255, 0, 0)] * 40)
        for device, half in (('cuda', True), ('cpu', False), ('mps', False)):
            with self.subTest(device=device):
                model = _FakeModel()
                tracking.track_clip(self.path, self.META, model, device)
                self.assertTrue(model.kwargs)
                for kwargs in model.kwargs:
                    self.assertEqual(kwargs['device'], device)
                    self.assertIs(kwargs['half'], half)

    def test_every_batch_predicts_at_the_models_imgsz(self):
        _write_clip(self.path, [(255, 0, 0)] * 40)
        model = _FakeModel()
        model._analyzer_imgsz = 1280
        plain = _FakeModel()
        tracks = tracking.track_clip(self.path, self.META, model, 'cpu')
        self.assertEqual(model.batches, [16, 4])
        self.assertTrue(model.kwargs)
        for kwargs in model.kwargs:
            self.assertEqual(kwargs, {'conf': 0.35, 'device': 'cpu', 'half': False,
                                      'verbose': False, 'imgsz': 1280})
        self.assertEqual(tracks, tracking.track_clip(self.path, self.META, plain, 'cpu'))
        self.assertTrue(plain.kwargs)
        for kwargs in plain.kwargs:
            self.assertNotIn('imgsz', kwargs)

    def test_the_sampler_predicts_at_the_models_imgsz(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        for imgsz, expected in ((1280, {'imgsz': 1280}), (None, {})):
            with self.subTest(imgsz=imgsz):
                model = _FakeModel()
                if imgsz:
                    model._analyzer_imgsz = imgsz
                sampler = tracking.TrackSampler(10.0, 5.0, model, 'cpu')
                for index in range(0, 40, 2):
                    sampler.take(index, frame)
                sampler.finish()
                self.assertEqual(model.batches, [16, 4])
                for kwargs in model.kwargs:
                    self.assertEqual(kwargs, {'conf': 0.35, 'device': 'cpu', 'half': False,
                                              'verbose': False, **expected})

    def test_batching_does_not_change_the_tracks(self):
        _write_clip(self.path, [(255, 0, 0)] * 20 + [(0, 0, 255)] * 20)
        batched_model = _ContentModel()
        batched = tracking.track_clip(self.path, self.META, batched_model, 'cpu')
        with mock.patch.object(detection, 'BATCH_SIZE', 1):
            single_model = _ContentModel()
            single = tracking.track_clip(self.path, self.META, single_model, 'cpu')
        self.assertEqual(batched_model.batches, [16, 4])
        self.assertEqual(single_model.batches, [1] * 20)
        self.assertEqual(batched, single)
        self.assertEqual(batched['cuts'], 1)
        cars = [t for t in batched['tracks'] if t['label'] == 'car']
        for car in cars:
            times = [o['t_seconds'] for o in car['observations']]
            self.assertFalse(min(times) < 2.0 <= max(times))
        # The model really saw different content on each side of the cut.
        self.assertGreater(len({tuple(o['bbox']) for car in cars for o in car['observations']}), 1)

    def test_a_cut_inside_a_batch_resets_just_before_its_own_frame(self):
        _write_clip(self.path, [(255, 0, 0)] * 20 + [(0, 0, 255)] * 20)
        model = _FakeModel()
        with mock.patch.object(detection, 'BATCH_SIZE', 20):   # one batch holds the cut
            result = tracking.track_clip(self.path, self.META, model, 'cpu')
        self.assertEqual(model.batches, [20])
        cars = [t for t in result['tracks'] if t['label'] == 'car']
        self.assertEqual([len(c['observations']) for c in cars], [10, 10])
        self.assertEqual(cars[1]['observations'][0]['t_seconds'], 2.0)

    def test_a_short_detector_reply_is_an_error(self):
        _write_clip(self.path, [(255, 0, 0)] * 40)
        with self.assertRaises(RuntimeError) as raised:
            tracking.track_clip(self.path, self.META, _ShortModel(), 'cpu')
        self.assertIn('15', str(raised.exception))
        self.assertIn('16', str(raised.exception))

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


class TrackSamplerTests(unittest.TestCase):
    META = {'fps': 10.0, 'frame_count': 40, 'duration_seconds': 4.0}

    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'clip.avi')

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_one_scan_feeds_the_sampler_and_a_shift_meter(self):
        _write_clip(self.path, [(255, 0, 0)] * 20 + [(0, 0, 255)] * 20)
        expected_tracks = tracking.track_clip(self.path, self.META, _FakeModel(), 'cpu')
        alone = moments.ShiftMeter(10.0, None)
        frames.scan(self.path, [alone])

        sampler = tracking.TrackSampler(10.0, tracking.sample_rate(4.0), _FakeModel(), 'cpu')
        meter = moments.ShiftMeter(10.0, None)
        _CaptureSpy.instances = []
        with mock.patch.object(cv2, 'VideoCapture', _CaptureSpy):
            frames.scan(self.path, [sampler, meter])
        self.assertEqual(len(_CaptureSpy.instances), 1)
        self.assertEqual(sampler.result(), expected_tracks)
        self.assertEqual(expected_tracks['cuts'], 1)
        self.assertEqual(meter.result(), alone.result())
        self.assertEqual(meter.result()[1], alone.cuts)
        self.assertTrue(meter.cuts)

    def test_take_leaves_the_frame_unchanged(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        frame[:] = (255, 0, 0)
        frame[10:50, 20:90] = (0, 128, 255)
        before = frame.copy()
        box = {'x': 10, 'y': 0, 'width': 140, 'height': 120, 'padded_width': 160, 'padded_height': 120}
        for sampler_box in (None, box):
            sampler = tracking.TrackSampler(10.0, 5.0, _FakeModel(), 'cpu', sampler_box)
            self.assertTrue(sampler.wants(0))
            sampler.take(0, frame)
            sampler.take(2, frame)   # a second sample runs the cut test too
            self.assertTrue(np.array_equal(frame, before))
            self.assertEqual(sampler.result()['frames'], 2)

    def test_the_last_partial_batch_is_predicted_by_result(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        frame[:] = (255, 0, 0)
        model = _FakeModel()
        sampler = tracking.TrackSampler(10.0, 5.0, model, 'cpu')
        for index in (0, 2, 4):
            self.assertTrue(sampler.wants(index))
            sampler.take(index, frame)
        self.assertEqual(model.calls, 0)
        result = sampler.result()
        self.assertEqual(model.batches, [3])
        self.assertEqual(result['frames'], 3)
        self.assertEqual(len(result['tracks'][0]['observations']), 3)
        sampler.finish()
        self.assertEqual(sampler.result(), result)
        self.assertEqual(model.batches, [3])

    def test_finish_on_an_empty_queue_does_nothing(self):
        model = _FakeModel()
        tracking.TrackSampler(10.0, 5.0, model, 'cpu').finish()
        self.assertEqual(model.calls, 0)

    def test_result_without_a_frame_raises(self):
        sampler = tracking.TrackSampler(10.0, 5.0, _FakeModel(), 'cpu')
        with self.assertRaises(RuntimeError):
            sampler.result()


def _track(boxes, label='car', track_id=1, confirmed=True, start=0.0, step=0.2):
    """A track with one (x1, y1, x2, y2) box per 5 fps sample from `start`."""
    return {'id': track_id, 'label': label, 'confirmed': confirmed,
            'observations': [{'t_seconds': round(start + i * step, 3), 'bbox': [float(v) for v in box],
                              'confidence': 0.9} for i, box in enumerate(boxes)]}


def _result(*tracks, frames=31, fps=5.0):
    """A 1000x1000 track_clip result; 31 frames at 5 fps end at 6.0 s."""
    return {'available': True, 'fps': fps, 'frames': frames, 'cuts': 0,
            'frame_width': 1000, 'frame_height': 1000, 'tracks': list(tracks)}


def _centred(height, cx=500, top=300, aspect=1.0):
    width = height * aspect
    return (cx - width / 2, top, cx + width / 2, top + height)


class NearMissTests(unittest.TestCase):
    def test_a_fast_growing_car_is_closing_with_a_ttc(self):
        # Steady at 20% of the frame height, then 20% -> 45% over 1.2 s, then steady.
        heights = []
        for i in range(31):
            t = i * 0.2
            heights.append(200 if t <= 3.0 else 450 if t >= 4.2 else 200 + 250 * (t - 3.0) / 1.2)
        events = tracking.near_miss_events(_result(_track([_centred(h) for h in heights])))
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['kind'], 'closing')
        self.assertEqual((event['label'], event['track_id']), ('car', 1))
        self.assertLessEqual(event['ttc_seconds'], tracking.TTC_MAX_SECONDS)
        self.assertGreater(event['strength'], 0)
        self.assertTrue(3.0 < event['t_seconds'] <= 4.4, event)
        self.assertEqual(set(event), {'t_seconds', 'kind', 'label', 'track_id', 'ttc_seconds',
                                      'frame_share', 'strength'})
        self.assertAlmostEqual(event['strength'], round(min(1.0, (2.0 - event['ttc_seconds']) / 1.5), 3), places=2)

    def test_steady_following_is_not_a_near_miss(self):
        # 300 px +-2% jitter for 5 s (26 samples), ending at the clip's sampled end.
        jitter = [0, 6, -6, 3, -3, 6, 0, -6, 4, -4, 6, -2, 2, -6, 5, 0, -5, 6, -6, 3, 0, -3, 6, -6, 2, 0]
        track = _track([_centred(300 + j) for j in jitter])
        self.assertEqual(tracking.near_miss_events(_result(track, frames=26)), [])

    def test_one_noisy_jump_does_not_trigger_closing(self):
        heights = [300] * 26
        heights[12] = 390   # +30% for a single frame
        track = _track([_centred(h) for h in heights])
        events = tracking.near_miss_events(_result(track, frames=26))
        self.assertEqual([e for e in events if e['kind'] == 'closing'], [])

    def test_a_small_box_is_never_closing(self):
        # Doubling every 0.6 s, but under 10% of the frame height throughout.
        track = _track([_centred(8 * 2 ** (i * 0.2 / 0.6)) for i in range(11)])
        self.assertEqual(tracking.near_miss_events(_result(track, frames=11)), [])

    def test_a_cut_in_across_the_lane_is_flagged(self):
        # 20% of the frame wide; centre at 0.1W for 1 s, then to 0.5W within 0.8 s, then held.
        centres = [100] * 5 + [100 + 100 * k for k in range(5)] + [500] * 11
        track = _track([(c - 100, 400, c + 100, 500) for c in centres])
        events = tracking.near_miss_events(_result(track, frames=21))
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['kind'], 'cut_in')
        self.assertNotIn('ttc_seconds', event)
        # The first sample inside the middle third: centre 400 at t = 1.6 s.
        self.assertEqual(event['t_seconds'], 1.6)
        self.assertEqual(event['strength'], 0.25)   # ramp(0.20, 0.15, 0.35)
        self.assertEqual(event['frame_share'], 0.02)

    def test_a_narrow_box_or_one_staying_aside_is_not_a_cut_in(self):
        # 10% of the frame wide: a distant car, whatever it does.
        narrow = _track([(c - 50, 400, c + 50, 500) for c in [100] * 5 + [100 + 100 * k for k in range(5)]
                         + [500] * 11])
        # Wide, moving, but never into the middle third.
        aside = _track([(c - 100, 400, c + 100, 500) for c in [100 + 10 * k for k in range(21)]], track_id=2)
        self.assertEqual(tracking.near_miss_events(_result(narrow, aside, frames=21)), [])

    def test_a_close_car_vanishing_mid_frame_is_flagged(self):
        # 400 x 500 of 1000 x 1000: 20% of the frame, gone at 3.0 s of a 6 s clip.
        track = _track([(300, 300, 700, 800)] * 16)
        events = tracking.near_miss_events(_result(track))
        self.assertEqual(events, [{'t_seconds': 3.0, 'kind': 'vanished_close', 'label': 'car', 'track_id': 1,
                                   'frame_share': 0.2, 'strength': 0.5}])

    def test_a_car_leaving_at_an_edge_is_passing_not_vanishing(self):
        boxes = [(300, 300, 700, 800)] * 15
        right = _track(boxes + [(590, 300, 990, 800)])
        left = _track(boxes + [(15, 300, 415, 800)], track_id=2)
        bottom = _track(boxes + [(300, 485, 700, 985)], track_id=3)
        self.assertEqual(tracking.near_miss_events(_result(right, left, bottom)), [])

    def test_a_track_ending_near_the_clip_end_or_small_is_not_vanished(self):
        late = _track([(300, 300, 700, 800)] * 27)                         # ends at 5.2 s of 6.0
        small = _track([(400, 400, 600, 800)] * 10, track_id=2)            # 8% of the frame
        self.assertEqual(tracking.near_miss_events(_result(late, small)), [])

    def test_without_frames_the_clip_end_is_the_last_observation(self):
        gone = _track([(300, 300, 700, 800)] * 16)
        other = _track([(100, 100, 150, 150)] * 31, track_id=2)            # seen until 6.0 s
        result = _result(gone, other)
        del result['frames'], result['fps']
        self.assertEqual([e['kind'] for e in tracking.near_miss_events(result)], ['vanished_close'])

    def test_each_track_gives_only_its_strongest_event(self):
        # Closes fast (strength ~1) and then vanishes mid-frame at 30% (strength 1): closing wins the tie.
        heights = [200] * 10 + [200 * 1.6 ** k for k in range(1, 4)]
        track = _track([_centred(h, top=100, aspect=1.0) for h in heights])
        events = tracking.near_miss_events(_result(track))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['kind'], 'closing')

    def test_events_from_several_tracks_are_in_time_order(self):
        late = _track([(300, 300, 700, 800)] * 21, track_id=1)             # vanishes at 4.0 s
        early = _track([(320, 300, 720, 800)] * 11, track_id=2, label='truck')   # vanishes at 2.0 s
        events = tracking.near_miss_events(_result(late, early))
        self.assertEqual([(e['t_seconds'], e['track_id'], e['label']) for e in events],
                         [(2.0, 2, 'truck'), (4.0, 1, 'car')])

    def test_unconfirmed_static_and_missing_tracking_give_nothing(self):
        two = _track([(300, 300, 700, 800)] * 2, confirmed=False)
        sign = _track([_centred(100 * 1.5 ** k) for k in range(6)], label='traffic sign', track_id=2)
        self.assertEqual(tracking.near_miss_events(_result(two, sign)), [])
        self.assertEqual(tracking.near_miss_events(None), [])
        self.assertEqual(tracking.near_miss_events({'available': False, 'skipped': True}), [])
        self.assertEqual(tracking.near_miss_events({'available': False, 'reason': 'boom'}), [])

    def test_the_input_is_not_changed(self):
        result = _result(_track([(300, 300, 700, 800)] * 16))
        before = json.dumps(result, sort_keys=True)
        tracking.near_miss_events(result)
        self.assertEqual(json.dumps(result, sort_keys=True), before)


class AnalyzeTrackingTests(unittest.TestCase):
    """analyze.main with the model and tracking's finish mocked; the sampler runs in main's one pass."""

    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'clip.avi')
        _write_clip(self.path, [(255, 0, 0)] * 20)
        from test_analyze import EmptyModel

        self.model = EmptyModel()
        self.tracks = {
            'available': True, 'fps': 5.0, 'frames': 10, 'cuts': 1, 'frame_width': 140, 'frame_height': 120,
            'tracks': [
                {'id': 1, 'label': 'car', 'confirmed': True,
                 'observations': [{'t_seconds': 0.0, 'bbox': [1.0, 2.0, 3.0, 4.0], 'confidence': 0.9}] * 3},
                {'id': 2, 'label': 'car', 'confirmed': False,
                 'observations': [{'t_seconds': 0.2, 'bbox': [5.0, 6.0, 7.0, 8.0], 'confidence': 0.5}]},
            ],
        }

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def _run(self, argv=(), load_model=None, track_finish=None, skipped=None):
        import analyze
        import detection
        import evidence
        import moments
        import overlay
        import signs

        box = {'x': 10, 'y': 0, 'width': 140, 'height': 120, 'padded_width': 160, 'padded_height': 120}
        self.load_model = mock.Mock(side_effect=load_model, return_value=(self.model, 'cpu'))
        self.sampler_for = mock.Mock(wraps=tracking.sampler_for)
        if skipped is not None:
            self.sampler_for.return_value = skipped
        self.track_finish = mock.Mock(side_effect=track_finish, return_value=self.tracks)
        self.find = mock.Mock(return_value=({'available': True}, []))
        stdout = io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                    (detection, 'load_model', self.load_model),
                    (detection, 'content_box', mock.Mock(return_value=box)),
                    (detection, 'summarize', mock.Mock(return_value='A car.')),
                    (detection, 'classify_footage', mock.Mock(return_value={'looks_like_dashcam': True})),
                    (tracking, 'sampler_for', self.sampler_for),
                    (tracking, 'finish', self.track_finish),
                    (evidence, 'collect', mock.Mock(return_value=({}, []))),
                    (moments, 'find', self.find),
                    (risk, 'load_risk_model', mock.Mock(return_value=(None, 'CUDA not available'))),
                    (signs, 'load_reader', mock.Mock(side_effect=ModuleNotFoundError('rapidocr'))),
                    (overlay, 'read', mock.Mock(return_value={'available': False}))):
                stack.enter_context(mock.patch.object(target, name, value))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            code = analyze.main([self.path, *argv])
        lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
        if code == 0:
            self.assertEqual(lines[-1]['type'], 'result')
        return code, lines[-1]

    def test_the_tracking_summary_is_recorded_and_the_model_loaded_once(self):
        code, result = self._run()
        self.assertEqual(code, 0)
        self.assertEqual(result['metadata']['tracking'],
                         {'available': True, 'fps': 5.0, 'frames': 10, 'tracks': 1, 'cuts': 1})
        self.load_model.assert_called_once_with()
        args, kwargs = self.sampler_for.call_args
        self.assertIs(args[1], self.model)
        self.assertEqual(args[3]['width'], 140)
        # The sampler was fed by main's pass: 2 s of 10 fps at 5 fps.
        sampler = self.track_finish.call_args.args[0]
        self.assertIsInstance(sampler, tracking.TrackSampler)
        self.assertEqual(sampler.frames, 10)
        self.assertEqual(sampler.frame_width, 140)
        self.assertIs(self.find.call_args.kwargs['model'], self.model)
        # Published metadata carries counts only, never a track or a box.
        published = json.dumps(result['metadata'])
        self.assertNotIn('bbox', published)
        self.assertNotIn('observations', published)
        self.assertEqual(result['metadata']['analyzer_version'], __import__('analyze').BASE_VERSION)
        # The tracks themselves go to the moments step, for near-miss events.
        self.assertIs(self.find.call_args.kwargs['tracks_result'], self.tracks)

    def test_a_tracking_failure_does_not_fail_the_job(self):
        code, result = self._run(track_finish=RuntimeError('boom'))
        self.assertEqual(code, 0)
        self.assertEqual(result['metadata']['tracking'], {'available': False, 'reason': 'boom'})
        self.assertIs(self.find.call_args.kwargs['model'], self.model)
        self.assertIsNone(self.find.call_args.kwargs['tracks_result'])

    def test_a_short_detector_reply_is_recorded_as_unavailable(self):
        # The batch is predicted when tracking finishes; a short reply raises there.
        message = 'The detector returned 15 results for 16 frames.'
        real_finish = tracking.finish
        with mock.patch.object(tracking.TrackSampler, '_flush', side_effect=RuntimeError(message)):
            code, result = self._run(track_finish=real_finish)
        self.assertEqual(code, 0)
        self.assertEqual(result['metadata']['tracking'], {'available': False, 'reason': message})
        self.assertIsNone(self.find.call_args.kwargs['tracks_result'])

    def test_a_model_that_will_not_load_fails_detection(self):
        # One load serves detection and tracking now, so it is detection's failure (exit 5).
        code, _ = self._run(load_model=RuntimeError('no weights'))
        self.assertEqual(code, 5)
        self.sampler_for.assert_not_called()
        self.find.assert_not_called()

    def test_a_skipped_clip_is_summarised_with_its_reason(self):
        self.tracks = {'available': False, 'skipped': True, 'reason': 'clip longer than 450 s'}
        code, result = self._run(skipped=self.tracks)
        self.track_finish.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(result['metadata']['tracking'],
                         {'available': False, 'reason': 'clip longer than 450 s'})
        # Passed on as it is, so the moments summary can say near-misses were skipped.
        self.assertIs(self.find.call_args.kwargs['tracks_result'], self.tracks)

    def test_no_detect_leaves_out_tracking(self):
        code, result = self._run(argv=['--no-detect'])
        self.assertEqual(code, 0)
        self.assertNotIn('tracking', result['metadata'])
        self.load_model.assert_not_called()
        self.sampler_for.assert_not_called()
        self.assertIsNone(self.find.call_args.kwargs['model'])
        self.assertIsNone(self.find.call_args.kwargs['tracks_result'])


if __name__ == '__main__':
    unittest.main()
