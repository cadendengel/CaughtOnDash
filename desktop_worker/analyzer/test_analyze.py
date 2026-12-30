"""End-to-end tests of analyze.main around its one decode pass (no torch, no YOLO).

detection.load_model is patched to a fake model, the video risk model to
'unavailable', and the audio track to none, so the runs are the same on a host
with or without ffmpeg and CUDA. Clips are synthetic (cv2.VideoWriter).
"""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
import weakref
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

import analyze
import detection
import evidence
import moments
import overlay
import risk
import signs
import sounds
import tracking
from test_eval_nexar import _knocked_clip
from capture_recording import RecordingCapture


class EmptyModel:
    """Stands in for YOLO: sees nothing, one result per frame, for batches and single frames."""

    def __init__(self, fail=None):
        self.calls = 0
        self.fail = fail

    def predict(self, source, **kwargs):
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        count = len(source) if isinstance(source, list) else 1
        return [SimpleNamespace(boxes=[], names={0: 'car'}) for _ in range(count)]


def _smooth_clip(path, seconds=20, fps=10.0, size=(160, 120)):
    """An MJPG clip of a gradient brightening slowly: no cut, no jolt, no moment."""
    width, height = size
    ramp = np.tile(np.linspace(40, 160, width, dtype=np.float32), (height, 1))
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
    for i in range(int(seconds * fps)):
        grey = np.clip(ramp + i * 0.2, 0, 255).astype(np.uint8)
        writer.write(cv2.merge([grey, grey, grey]))
    writer.release()


class _Run:
    def __init__(self, code, stdout, stderr):
        self.code = code
        self.lines = [json.loads(line) for line in stdout.splitlines()]
        self.stderr = stderr

    @property
    def result(self):
        results = [line for line in self.lines if line['type'] == 'result']
        assert len(results) == 1 and self.lines[-1] is results[0], self.lines
        return results[0]


class AnalyzeMainTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.out = os.path.join(self.directory, 'out')
        self.path = os.path.join(self.directory, 'clip.avi')
        _smooth_clip(self.path)
        self.model = EmptyModel()
        self.load_model = mock.Mock(side_effect=lambda: (self.model, 'cpu'))
        self.captures = []
        # No host's own ExifTool or sign reader joins in.
        self.route_read = mock.Mock(return_value={'status': 'none'})
        self.load_reader = mock.Mock(side_effect=ModuleNotFoundError("No module named 'rapidocr'"))

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def run_main(self, *argv, path=None, patches=(), tesseract=True):
        def recording(*args):
            capture = RecordingCapture(*args)
            self.captures.append(capture)
            return capture

        self.content_box = mock.Mock(wraps=detection.content_box)
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                    (detection, 'load_model', self.load_model),
                    (detection, 'content_box', self.content_box),
                    (risk, 'load_risk_model', mock.Mock(return_value=(None, 'CUDA not available'))),
                    (moments, 'read_audio', mock.Mock(return_value=None)),
                    (sounds, 'load_model', mock.Mock(return_value=(None, 'sound model not installed'))),
                    (evidence.route, 'read', self.route_read),
                    (signs, 'load_reader', self.load_reader),
                    # A Tesseract that reads nothing: the overlay sampler joins
                    # the pass on any host, and the overlay is 'not found'.
                    (overlay, 'find_tesseract', mock.Mock(return_value='tesseract' if tesseract else None)),
                    (overlay, '_ocr', mock.Mock(return_value='')),
                    *patches):
                stack.enter_context(mock.patch.object(target, name, value))
            stack.enter_context(mock.patch('cv2.VideoCapture', recording))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            code = analyze.main([path or self.path, *argv])
        return _Run(code, stdout.getvalue(), stderr.getvalue())

    # AC-1
    def test_the_video_is_decoded_once(self):
        self.load_reader = mock.Mock(return_value=lambda frame: [])
        run = self.run_main('--out-dir', self.out)
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        frame_count = result['metadata']['frame_count']
        self.assertEqual(frame_count, 200)
        self.assertLessEqual(sum(c.grab_calls for c in self.captures), frame_count + 1)
        self.assertLessEqual(sum(c.set_calls for c in self.captures), 5)
        self.content_box.assert_called_once()
        self.assertEqual(result['private']['moments']['moments'], [])
        # Every step was fed by that pass, tracking and the overlay included.
        self.assertEqual(result['metadata']['detection']['frames_sampled'], 20)
        self.assertEqual(result['metadata']['tracking']['frames'], 100)
        self.assertEqual(result['private']['overlay']['reason'], 'no readable overlay found')
        self.assertEqual(result['private']['provenance']['signs']['status'], 'checked')
        self.assertEqual(result['private']['moments']['signals']['jolt'], 'measured')

    # AC-2
    def test_the_result_line_keeps_its_shape(self):
        run = self.run_main('--out-dir', self.out)
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        self.assertEqual(set(result), {'type', 'summary', 'tags', 'events', 'metadata', 'private', 'artifacts'})
        self.assertEqual(result['metadata']['analyzer_version'], __import__('analyze').BASE_VERSION)
        self.assertEqual(result['metadata']['detection']['batch_size'], 16)
        self.assertEqual(result['metadata']['detection']['device'], 'cpu')
        self.assertIn('looks_like_dashcam', result['metadata']['classification'])
        self.assertTrue({'provenance', 'moments', 'overlay', 'risk', 'sounds'} <= set(result['private']))
        sheets = [a for a in result['artifacts'] if a['kind'] == 'contact_sheet']
        self.assertEqual(len(sheets), 1)
        self.assertEqual(os.path.dirname(os.path.abspath(sheets[0]['path'])), os.path.abspath(self.out))
        self.assertTrue(os.path.isfile(sheets[0]['path']))
        stages = [line['progress'] for line in run.lines if line['type'] == 'progress']
        self.assertEqual(stages, sorted(stages))
        self.assertIn(85, stages)

    # AC-3
    def test_the_model_is_loaded_once_and_shared(self):
        find = mock.Mock(wraps=moments.find)
        sampler_for = mock.Mock(wraps=tracking.sampler_for)
        run = self.run_main(patches=((moments, 'find', find), (tracking, 'sampler_for', sampler_for)))
        self.assertEqual(run.code, 0, run.stderr)
        self.load_model.assert_called_once_with()
        self.assertIs(find.call_args.kwargs['model'], self.model)
        self.assertIs(sampler_for.call_args.args[1], self.model)
        self.assertEqual(run.result['private']['moments']['signals']['closest_vehicle'], 'measured')

    def test_named_sounds_are_private_and_only_counted_in_the_log(self):
        found = {'available': True, 'items': [{'sound': 'siren', 't_seconds': 12.0, 'score': 0.81}]}
        run = self.run_main(patches=((sounds, 'find', mock.Mock(return_value=found)),))
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        self.assertEqual(result['private'].pop('sounds'), found)
        self.assertNotIn('siren', json.dumps(result))
        self.assertIn('Named 1 sound(s)', run.stderr)
        self.assertNotIn('siren', run.stderr)

    def test_sounds_that_cannot_be_named_cost_only_themselves(self):
        with_reason = {
            'sound model not installed': (),
            'no sound could be read': ((sounds, 'load_model', mock.Mock(return_value=(object(), None))),),
            'broken': ((sounds, 'find', mock.Mock(side_effect=RuntimeError('broken'))),),
        }
        for reason, patches in with_reason.items():
            with self.subTest(reason=reason):
                run = self.run_main(patches=patches)
                self.assertEqual(run.code, 0, run.stderr)
                self.assertEqual(run.result['private']['sounds'], {'available': False, 'reason': reason})
                self.assertTrue(run.result['private']['moments']['available'])

    def signs_of(self, *argv, patches=()):
        run = self.run_main(*argv, patches=patches)
        self.assertEqual(run.code, 0, run.stderr)
        self.assertTrue(run.result['private']['moments']['available'])
        self.assertEqual('detection' in run.result['metadata'], '--no-detect' not in argv)
        return run, run.result['private']['provenance'].get('signs')

    def test_road_signs_are_private_and_only_counted_in_the_log(self):
        places = {'ALPHAVILLE': [['OH', 40.0, -83.0]], 'BETATOWN': [['OH', 40.2, -83.1]]}
        self.load_reader = mock.Mock(return_value=lambda frame: [
            {'text': text, 'box': (10, y, 60, y + 10)} for text, y in (('Alphaville', 10), ('Betatown', 30))])
        # Text in one spot all the time would count as printed by the camera.
        run, record = self.signs_of(patches=(
            (signs, 'load_place_list', lambda path: {'places': places, 'routes': {}, 'names': {}}),
            (signs, 'STATIC_MIN_SAMPLES', 1000)))
        self.assertEqual(record, {'status': 'checked', 'state': 'Ohio', 'checked_seconds': None, 'signs': [
            {'kind': 'place', 'text': name, 't_seconds': 0.0} for name in ('Alphaville', 'Betatown')]})
        result = run.result
        self.assertEqual(result['private']['provenance']['route'], {'status': 'none'})
        self.route_read.assert_called_once()
        del result['private']
        for part in ('Alphaville', 'Betatown', 'Ohio', 'signs'):
            self.assertNotIn(part, json.dumps(result))
        self.assertIn('Road signs: 2 read, state named', run.stderr)
        for part in ('Alphaville', 'Betatown', 'Ohio'):
            self.assertNotIn(part, run.stderr)

    def test_road_signs_are_read_only_without_a_stored_route(self):
        self.load_reader = mock.Mock(return_value=lambda frame: [])
        for status in ('none', 'locked', 'unavailable'):
            with self.subTest(status=status):
                self.route_read = mock.Mock(return_value={'status': status})
                self.assertEqual(self.signs_of()[1]['status'], 'checked')
        self.route_read = mock.Mock(side_effect=RuntimeError('boom'))
        run, record = self.signs_of()
        self.assertEqual(record['status'], 'checked')
        self.assertNotIn('route', run.result['private']['provenance'])

        self.load_reader.reset_mock()
        self.route_read = mock.Mock(return_value={'status': 'found', 'unsure': True})
        self.assertIsNone(self.signs_of()[1])
        self.route_read = mock.Mock(return_value={'status': 'none'})
        with mock.patch.dict(os.environ, {'ANALYZER_SIGNS': '0'}):
            self.assertIsNone(self.signs_of()[1])
        self.assertEqual(self.signs_of('--no-detect')[1],
                         {'status': 'unavailable', 'reason': 'detection disabled'})
        self.load_reader.assert_not_called()

    def test_road_signs_that_cannot_be_read_cost_only_themselves(self):
        def broken(frame):
            raise RuntimeError('C:/secret')

        cases = {
            'the sign reader is not installed on this worker': (self.load_reader, ()),
            'the list of towns could not be read on this worker': (
                self.load_reader, ((signs, 'PLACE_LIST_PATH', os.path.join(self.directory, 'missing')),)),
            'the sign reader failed': (mock.Mock(return_value=broken), ()),
            'reading them took too long': (
                mock.Mock(return_value=lambda frame: []), ((signs, 'BUDGET_SECONDS', 0),)),
        }
        for reason, (load_reader, patches) in cases.items():
            with self.subTest(reason=reason):
                self.load_reader = load_reader
                run, record = self.signs_of(patches=patches)
                self.assertEqual(record, {'status': 'unavailable', 'reason': reason})
                self.assertNotIn('secret', run.stderr)

    def test_road_signs_survive_evidence_that_cannot_be_collected(self):
        _, record = self.signs_of(patches=((evidence, 'collect', mock.Mock(side_effect=ImportError('x'))),))
        self.assertEqual(record['status'], 'unavailable')

    def test_the_sign_reader_is_let_go_before_the_risk_model_loads(self):
        class Reader:
            def __init__(self, fail):
                self.fail = fail

            def __call__(self, frame):
                if self.fail:
                    raise RuntimeError('boom')
                return []

        for fail in (False, True):
            alive = []

            def load_reader(threads):
                reader = Reader(fail)
                alive.append(weakref.ref(reader))
                return reader

            def load_risk_model():
                alive.append(alive[0]() is not None)
                return None, 'CUDA not available'

            with self.subTest(fail=fail):
                self.load_reader = load_reader
                self.signs_of(patches=((risk, 'load_risk_model', load_risk_model),))
                self.assertIs(alive[1], False)

    def test_no_detect_names_no_sounds(self):
        find = mock.Mock()
        run = self.run_main('--no-detect', patches=((sounds, 'find', find),))
        find.assert_not_called()
        self.assertFalse(run.result['private']['sounds']['available'])

    def test_no_detect_never_loads_the_model(self):
        run = self.run_main('--no-detect', '--out-dir', self.out)
        self.assertEqual(run.code, 0, run.stderr)
        self.load_model.assert_not_called()
        self.assertEqual(self.model.calls, 0)
        result = run.result
        self.assertNotIn('detection', result['metadata'])
        self.assertNotIn('tracking', result['metadata'])
        self.assertTrue(result['private']['moments']['available'])
        self.assertEqual(result['private']['moments']['signals']['closest_vehicle'], 'unavailable')
        self.assertEqual([a['kind'] for a in result['artifacts']], ['contact_sheet'])
        self.assertLessEqual(sum(c.grab_calls for c in self.captures), result['metadata']['frame_count'] + 1)

    # AC-4
    def test_a_detector_that_fails_exits_5(self):
        self.model = EmptyModel(fail=RuntimeError('predict boom'))
        run = self.run_main('--out-dir', self.out)
        self.assertEqual(run.code, 5)
        self.assertIn('Object detection failed: predict boom', run.stderr)
        self.assertFalse([line for line in run.lines if line['type'] == 'result'])

    def test_a_model_that_will_not_load_exits_5(self):
        self.load_model.side_effect = RuntimeError('no weights')
        run = self.run_main()
        self.assertEqual(run.code, 5)
        self.assertIn('Object detection failed: no weights', run.stderr)

    def test_a_content_box_failure_is_detections_failure(self):
        failing = mock.Mock(side_effect=RuntimeError('box boom'))
        self.assertEqual(self.run_main(patches=((analyze, '_content_box', failing),)).code, 5)
        run = self.run_main('--no-detect', patches=((analyze, '_content_box', failing),))
        self.assertEqual(run.code, 0, run.stderr)
        self.assertTrue(run.result['private']['moments']['available'])

    def test_a_missing_dependency_exits_3(self):
        self.load_model.side_effect = ImportError("No module named 'ultralytics'")
        run = self.run_main()
        self.assertEqual(run.code, 3)
        self.assertIn('Missing Python dependency', run.stderr)

    def test_a_failing_jolt_meter_costs_only_the_moments(self):
        run = self.run_main('--out-dir', self.out,
                            patches=((moments.ShiftMeter, 'take', mock.Mock(side_effect=RuntimeError('shift boom'))),))
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        self.assertEqual(result['private']['moments'], {'available': False, 'reason': 'shift boom'})
        self.assertIn('Moment detection skipped: shift boom', run.stderr)
        self.assertEqual(result['metadata']['detection']['frames_sampled'], 20)
        self.assertTrue(result['metadata']['tracking']['available'])
        self.assertEqual([a['kind'] for a in result['artifacts']], ['contact_sheet'])

    def test_a_failing_contact_sheet_keeps_the_provenance(self):
        run = self.run_main('--out-dir', self.out,
                            patches=((evidence.SheetTiles, 'take', mock.Mock(side_effect=RuntimeError('tile boom'))),))
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        self.assertIn('Contact sheet skipped: tile boom', run.stderr)
        self.assertEqual(result['artifacts'], [])
        self.assertIn('provenance', result['private'])
        self.assertTrue(result['private']['moments']['available'])

    def test_a_failing_overlay_sampler_costs_only_the_overlay(self):
        run = self.run_main(patches=((overlay.OverlaySampler, 'take', mock.Mock(side_effect=RuntimeError('band boom'))),))
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.result['private']['overlay'], {'available': False, 'reason': 'band boom'})
        self.assertTrue(run.result['private']['moments']['available'])

    def test_a_failing_tracker_costs_only_the_tracking(self):
        run = self.run_main(patches=((tracking.TrackSampler, 'take', mock.Mock(side_effect=RuntimeError('track boom'))),))
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        self.assertEqual(result['metadata']['tracking'], {'available': False, 'reason': 'track boom'})
        self.assertEqual(result['private']['moments']['signals']['near_miss'], 'unavailable')
        self.assertEqual(result['metadata']['detection']['frames_sampled'], 20)

    def test_without_tesseract_the_overlay_is_not_in_the_pass(self):
        sampler = mock.Mock(wraps=overlay.OverlaySampler)
        run = self.run_main(tesseract=False, patches=((overlay, 'OverlaySampler', sampler),))
        self.assertEqual(run.code, 0, run.stderr)
        sampler.assert_not_called()
        self.assertEqual(run.result['private']['overlay'],
                         {'available': False, 'reason': 'Tesseract is not installed on this worker'})

    def test_a_missing_file_exits_2(self):
        run = self.run_main(path=os.path.join(self.directory, 'missing.mp4'))
        self.assertEqual(run.code, 2)
        self.load_model.assert_not_called()

    def test_a_clip_without_a_frame_count_gets_the_empty_detection(self):
        real_probe = analyze.probe_video

        def probe(path):
            return {**real_probe(path), 'frame_count': 0, 'duration_seconds': 0.0}

        run = self.run_main(patches=((analyze, 'probe_video', probe),))
        self.assertEqual(run.code, 0, run.stderr)
        result = run.result
        self.assertEqual(result['metadata']['detection']['frames_sampled'], 0)
        self.assertEqual(result['tags'], [])
        self.assertTrue(result['private']['moments']['available'])


class SameAsStandaloneTests(unittest.TestCase):
    """The pass gives each step what its own standalone call reads (detect-4.6's path)."""

    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'knock.mp4')
        _knocked_clip(self.path)

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_moments_and_the_contact_sheet_match_the_standalone_calls(self):
        out = os.path.join(self.directory, 'out')
        stdout = io.StringIO()
        with mock.patch.object(moments, 'read_audio', mock.Mock(return_value=None)), \
                mock.patch.object(overlay, 'find_tesseract', mock.Mock(return_value=None)), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(analyze.main([self.path, '--no-detect', '--out-dir', out]), 0)
            metadata = analyze.probe_video(self.path)
            alone_out = os.path.join(self.directory, 'alone')
            expected_moments, _ = moments.find(self.path, metadata, None, log=lambda message: None,
                                               vision_reason='detection disabled')
            expected_sheet = evidence.contact_sheet(self.path, metadata, alone_out)
        result = json.loads(stdout.getvalue().splitlines()[-1])

        # The knock is found the same way (as a possible moment: jolt alone).
        self.assertEqual(result['private']['moments'], json.loads(json.dumps(expected_moments)))
        self.assertTrue(result['private']['moments']['possible'])
        with open(os.path.join(out, 'contact_sheet.jpg'), 'rb') as ours, \
                open(expected_sheet['path'], 'rb') as theirs:
            self.assertEqual(ours.read(), theirs.read())


class GuardedTests(unittest.TestCase):
    def test_a_failure_is_kept_and_the_step_wants_nothing_more(self):
        inner = SimpleNamespace(last_index=None, wants=lambda index: True,
                                take=mock.Mock(side_effect=ValueError('once')))
        guard = analyze._Guarded(inner)
        self.assertIsNone(guard.last_index)
        self.assertTrue(guard.wants(0))
        guard.take(0, None)
        self.assertIsInstance(guard.error, ValueError)
        self.assertFalse(guard.wants(1))
        guard.take(1, None)
        inner.take.assert_called_once()

    def test_a_consumer_that_cannot_be_made_is_a_failed_step(self):
        guard = analyze._Guarded.make(mock.Mock(side_effect=RuntimeError('cannot')))
        self.assertEqual(str(guard.error), 'cannot')
        self.assertFalse(guard.wants(0))


if __name__ == '__main__':
    unittest.main()
