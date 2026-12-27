"""Tests for the written summary step in analyze.py (stand-in models: no torch, no transformers).

narrative.CHOSEN_MODEL, load_model and describe are always patched, so the runs
are the same whichever model is chosen and whatever this host has installed.
"""

import contextlib
import io
import json
import os
import shutil
import tempfile
import time
import unittest
import weakref
from types import SimpleNamespace
from unittest import mock

import numpy as np

import analyze
import detection
import moments
import narrative
import overlay
import risk
from capture_recording import RecordingCapture
from test_analyze import _Run, _smooth_clip

SAFE = ('A wide road runs through open fields. The sky is clear and the light is bright. '
        'Traffic moves steadily in both lanes.')
CRASH = ('A wide road runs through open fields. The two cars collide. '
         'The sky is clear and the light is bright. Traffic moves steadily in both lanes.')
NAME = 'stand-in'
FROM_MODEL = {'source': 'model', 'model': NAME}
FROM_TEMPLATE = {'source': 'template'}
MOMENT = {'t_seconds': 7.3, 'score': 0.93}


class CarModel:
    """Stands in for YOLO: the same car in every frame, so there are tags and events to lose."""

    def predict(self, source, **kwargs):
        car = SimpleNamespace(cls=0, conf=0.9, xyxy=np.array([[40.0, 40.0, 90.0, 80.0]]))
        count = len(source) if isinstance(source, list) else 1
        return [SimpleNamespace(boxes=[car], names={0: 'car'}) for _ in range(count)]


class SummaryRunTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
        self.path = os.path.join(self.directory, 'clip.avi')
        _smooth_clip(self.path)

    def run_main(self, *argv, text=SAFE, chosen=NAME, load=None, describe=None, dashcam=True, patches=()):
        self.captures = []
        self.templates = []
        self.detector = None

        def recording(*args):
            capture = RecordingCapture(*args)
            self.captures.append(capture)
            return capture

        # A plain function, not a Mock: a Mock keeps what it returned alive.
        def load_detector():
            model = CarModel()
            self.detector = weakref.ref(model)
            return model, 'cpu'

        real_summarize = detection.summarize

        def summarize(*args):
            self.templates.append(real_summarize(*args))
            return self.templates[-1]

        self.load = load or mock.Mock(return_value=(narrative.SummaryModel(NAME, None, None), None))
        self.describe = describe or mock.Mock(return_value=text)
        self.sampler = mock.Mock(wraps=narrative.FrameSampler)
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                    (narrative, 'CHOSEN_MODEL', chosen),
                    (narrative, 'load_model', self.load),
                    (narrative, 'describe', self.describe),
                    (narrative, 'FrameSampler', self.sampler),
                    (detection, 'load_model', load_detector),
                    (detection, 'summarize', summarize),
                    (detection, 'classify_footage', mock.Mock(return_value={'looks_like_dashcam': dashcam})),
                    (risk, 'load_risk_model', mock.Mock(return_value=(None, 'CUDA not available'))),
                    (moments, 'read_audio', mock.Mock(return_value=None)),
                    (overlay, 'find_tesseract', mock.Mock(return_value='tesseract')),
                    (overlay, '_ocr', mock.Mock(return_value='')),
                    *patches):
                stack.enter_context(mock.patch.object(target, name, value))
            stack.enter_context(mock.patch('cv2.VideoCapture', recording))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            code = analyze.main([self.path, *argv])
        run = _Run(code, stdout.getvalue(), stderr.getvalue())
        self.assertEqual(run.code, 0, run.stderr)
        return run

    # AC-1
    def test_published_sentences_come_from_the_model(self):
        run = self.run_main()
        result = run.result
        self.assertEqual(result['summary'], SAFE)
        self.assertEqual(result['metadata']['summary'], FROM_MODEL)
        self.assertEqual(set(result), {'type', 'summary', 'tags', 'events', 'metadata', 'private', 'artifacts'})
        stages = [line['progress'] for line in run.lines if line['type'] == 'progress']
        self.assertEqual(stages, sorted(stages))

    def test_published_text_is_made_from_the_model_and_the_frames_only(self):
        self.run_main()
        self.load.assert_called_once_with()
        (model, sampled), kwargs = self.describe.call_args
        self.assertEqual((model.name, kwargs), (NAME, {}))
        self.assertEqual(len(sampled), narrative.MAX_FRAMES)
        for seconds, image in sampled:
            self.assertIsInstance(seconds, float)
            self.assertIsInstance(image, np.ndarray)

    # AC-2
    def assert_fallback(self, run, reason, normal=None):
        """The template, its source and the reason on stderr; nothing else lost against `normal`."""
        result = run.result
        self.assertEqual([result['summary']], self.templates)
        self.assertEqual(result['metadata']['summary'], FROM_TEMPLATE)
        self.assertIn(f'Summary model skipped: {reason}', run.stderr)
        self.assertEqual(result['tags'], ['car'])
        self.assertEqual([event['label'] for event in result['events']], ['car'])
        self.assertTrue(result['private']['moments']['available'])
        if normal is not None:
            for key in ('tags', 'events', 'private', 'artifacts'):
                self.assertEqual(result[key], normal[key], key)

    def test_fallback_when_the_model_fails(self):
        normal = self.run_main(chosen=None).result
        out_of_memory = type('OutOfMemoryError', (RuntimeError,), {})('CUDA out of memory')
        cases = {
            'missing model': (dict(load=mock.Mock(return_value=(None, 'transformers package not installed'))),
                              'transformers package not installed'),
            'load error': (dict(load=mock.Mock(side_effect=OSError('dll blocked'))), 'dll blocked'),
            'generate error': (dict(describe=mock.Mock(side_effect=ValueError('bad shape'))), 'bad shape'),
            'out of memory': (dict(describe=mock.Mock(side_effect=out_of_memory)), 'CUDA out of memory'),
            'one safe sentence': (dict(text='The sky is clear. The two cars collide.'),
                                  'too few sentences passed the rules'),
            'no text': (dict(text=''), 'too few sentences passed the rules'),
        }
        for name, (options, reason) in cases.items():
            with self.subTest(name):
                self.assert_fallback(self.run_main(**options), reason, normal)
                self.load.assert_called_once_with()

    def test_fallback_when_the_sampler_fails(self):
        normal = self.run_main(chosen=None).result
        broken = mock.Mock(side_effect=RuntimeError('resize boom'))
        run = self.run_main(patches=((narrative.FrameSampler, 'take', broken),))
        self.assert_fallback(run, 'resize boom', normal)
        self.load.assert_not_called()

    def test_fallback_on_a_partial_decode(self):
        real_probe = analyze.probe_video

        def probe(path):   # a container that promises five times the frames it holds
            return {**real_probe(path), 'frame_count': 1000, 'duration_seconds': 100.0}

        run = self.run_main(patches=((analyze, 'probe_video', probe),))
        self.assertTrue(run.result['metadata']['detection']['partial'])
        self.assert_fallback(run, 'the video was only partly decoded')
        self.load.assert_not_called()

    def test_fallback_on_footage_that_is_not_dashcam(self):
        run = self.run_main(dashcam=False)
        self.assert_fallback(run, 'the clip does not look like dashcam footage')
        self.load.assert_not_called()

    def test_fallback_when_the_job_has_run_too_long(self):
        run = self.run_main(patches=((analyze, 'SUMMARY_LATEST_START_SECONDS', 0),))
        self.assert_fallback(run, 'the job has already run 0 s')
        self.load.assert_not_called()

    def test_fallback_limit_is_600_seconds(self):
        story = SimpleNamespace(error=None, consumer=SimpleNamespace(frames=[(0.0, None)]))
        logs = []
        with mock.patch.object(narrative, 'load_model', return_value=(object(), None)) as load, \
                mock.patch.object(narrative, 'describe', return_value=SAFE):
            now = time.monotonic()
            self.assertIsNone(analyze.summary_stage(story, {}, now - 600, logs.append))
            load.assert_not_called()
            self.assertEqual(logs, ['Summary model skipped: the job has already run 600 s'])
            self.assertEqual(analyze.summary_stage(story, {}, now - 500, logs.append), SAFE)

    # AC-3
    def test_crash_sentence_is_not_published(self):
        found = mock.Mock(return_value=({'available': True, 'moments': [dict(MOMENT)], 'possible': []}, []))
        run = self.run_main(text=CRASH, patches=((moments, 'find', found),))
        result = run.result
        self.assertEqual(result['private']['moments']['moments'], [MOMENT])
        self.assertEqual(result['summary'], SAFE)
        self.assertEqual(result['metadata']['summary'], FROM_MODEL)
        public = json.dumps([result['summary'], result['metadata']]).lower()
        for word in ('collide', 'crash', 'moment', 'dropped', '7.3'):
            self.assertNotIn(word, public)
        self.assertIn('Summary sentences dropped by rule: crash', run.stderr)
        self.assertNotIn('collide', run.stderr)

    # AC-4
    def test_once_decoded_with_a_chosen_model(self):
        run = self.run_main()
        self.assertEqual(run.result['metadata']['summary'], FROM_MODEL)
        self.assertLessEqual(sum(c.grab_calls for c in self.captures),
                             run.result['metadata']['frame_count'] + 1)

    def test_once_the_summary_model_loads_the_detection_model_is_gone(self):
        # A failed step keeps its error, whose traceback can reach the pass. Raised
        # new each time: a Mock's side_effect would keep that traceback itself.
        def failing(*args):
            raise RuntimeError('boom')

        for name, patches in {
            'all steps ran': (),
            'the overlay failed': ((overlay.OverlaySampler, 'take', failing),),
            'the jolt meter failed': ((moments.ShiftMeter, 'take', failing),),
        }.items():
            with self.subTest(name):
                alive = []

                def load():
                    alive.append(self.detector() is not None)
                    return narrative.SummaryModel(NAME, None, None), None

                run = self.run_main(load=load, patches=patches)
                self.assertEqual(alive, [False])
                self.assertEqual(run.result['metadata']['summary'], FROM_MODEL)

    def test_once_freed_the_cached_graphics_memory_is_released_before_loading(self):
        calls = mock.Mock()
        calls.load.return_value = (None, 'stop here')
        torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True, empty_cache=calls.empty_cache))
        story = SimpleNamespace(error=None, consumer=SimpleNamespace(frames=[(0.0, None)]))
        with mock.patch.dict('sys.modules', {'torch': torch}), \
                mock.patch.object(narrative, 'load_model', calls.load):
            analyze.summary_stage(story, {}, time.monotonic(), lambda message: None)
        self.assertEqual(calls.mock_calls, [mock.call.empty_cache(), mock.call.load()])

    # AC-5
    def test_unchosen_model_gives_todays_template(self):
        run = self.run_main(chosen=None)
        self.assertEqual([run.result['summary']], self.templates)
        self.assertEqual(run.result['metadata']['summary'], FROM_TEMPLATE)
        self.assertNotIn('Summary', run.stderr)
        self.sampler.assert_not_called()
        self.load.assert_not_called()

    def test_unchosen_or_not_no_detect_gives_todays_text(self):
        for chosen in (None, NAME):
            with self.subTest(chosen=chosen):
                run = self.run_main('--no-detect', chosen=chosen)
                self.assertTrue(run.result['summary'].endswith('Object detection was not run.'))
                self.assertEqual(run.result['metadata']['summary'], FROM_TEMPLATE)
                self.sampler.assert_not_called()
                self.load.assert_not_called()


if __name__ == '__main__':
    unittest.main()
