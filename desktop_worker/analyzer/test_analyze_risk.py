"""Tests for the video risk score wiring in analyze.py (no torch, no badas, no YOLO)."""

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

import analyze
import detection
import evidence
import overlay
import risk
import signs
from test_analyze import EmptyModel

CURVE = [{'t_seconds': 1.0, 'risk_prob': 0.2}, {'t_seconds': 2.0, 'risk_prob': 0.95}]
PEAK = {'t_seconds': 2.0, 'risk_prob': 0.95, 'strength': 1.0}


def _write_clip(path, frames=20, fps=10.0):
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), fps, (160, 120))
    for i in range(frames):
        writer.write(np.full((120, 160, 3), (i * 5) % 255, np.uint8))
    writer.release()


class RiskStageTests(unittest.TestCase):
    def setUp(self):
        self.logs = []

    def _stage(self, load, find=None, enabled=True):
        with mock.patch.object(risk, 'load_risk_model', load), \
                mock.patch.object(risk, 'find', find or mock.Mock(return_value=(CURVE, [PEAK]))):
            return analyze.risk_stage('clip.mp4', enabled, self.logs.append)

    def test_versions(self):
        self.assertEqual(analyze.BASE_VERSION, 'detect-4.8')
        self.assertEqual(analyze.ANALYZER_VERSION, 'detect-4.8+badas-open')

    def test_model_present_passes_peaks_and_the_full_version(self):
        model = object()
        find = mock.Mock(return_value=(CURVE, [PEAK]))
        peaks, reason, private_risk, version = self._stage(mock.Mock(return_value=(model, None)), find)
        find.assert_called_once_with('clip.mp4', model)
        self.assertEqual(peaks, [PEAK])
        self.assertIsNone(reason)
        self.assertEqual(version, 'detect-4.8+badas-open')
        self.assertEqual(private_risk, {'model': 'badas-open', 'window_seconds': 2.0,
                                        'stride_seconds': 1.0, 'curve': CURVE})
        self.assertIn('Video risk score: 1 peak(s) from 2 windows', self.logs)

    def test_model_present_with_no_peaks_still_counts_as_run(self):
        peaks, _, private_risk, version = self._stage(
            mock.Mock(return_value=(object(), None)), mock.Mock(return_value=([], [])))
        self.assertEqual(peaks, [])
        self.assertEqual(version, 'detect-4.8+badas-open')
        self.assertEqual(private_risk['curve'], [])

    def test_model_absent_gives_the_base_version_and_the_reason(self):
        peaks, reason, private_risk, version = self._stage(
            mock.Mock(return_value=(None, 'CUDA not available')))
        self.assertIsNone(peaks)
        self.assertEqual(reason, 'CUDA not available')
        self.assertEqual(version, 'detect-4.8')
        self.assertEqual(private_risk, {'available': False, 'reason': 'CUDA not available'})
        self.assertIn('Video risk score skipped: CUDA not available', self.logs)

    def test_disabled_skips_without_loading(self):
        load = mock.Mock(return_value=(object(), None))
        peaks, reason, private_risk, version = self._stage(load, enabled=False)
        load.assert_not_called()
        self.assertIsNone(peaks)
        self.assertEqual(reason, 'detection disabled')
        self.assertEqual(version, 'detect-4.8')
        self.assertEqual(private_risk, {'available': False, 'reason': 'detection disabled'})

    def test_a_scoring_exception_becomes_unavailable(self):
        peaks, reason, private_risk, version = self._stage(
            mock.Mock(return_value=(object(), None)), mock.Mock(side_effect=RuntimeError('boom')))
        self.assertIsNone(peaks)
        self.assertEqual(reason, 'boom')
        self.assertEqual(version, 'detect-4.8')
        self.assertEqual(private_risk, {'available': False, 'reason': 'boom'})

    def test_a_loading_exception_becomes_unavailable(self):
        _, reason, private_risk, version = self._stage(mock.Mock(side_effect=OSError('dll blocked')))
        self.assertEqual(reason, 'dll blocked')
        self.assertEqual(private_risk['available'], False)
        self.assertEqual(version, 'detect-4.8')


class AnalyzeMainTests(unittest.TestCase):
    PROGRESS_88 = {'type': 'progress', 'stage': 'analyzing', 'progress': 88}

    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'clip.avi')
        _write_clip(self.path)

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def _run(self, argv=(), load=None, find=None, detect=True):
        patches = [
            (risk, 'load_risk_model', load or mock.Mock(return_value=(None, 'CUDA not available'))),
            (risk, 'find', find or mock.Mock(return_value=(CURVE, [PEAK]))),
            (evidence, 'collect', mock.Mock(return_value=({}, []))),
            (overlay, 'read', mock.Mock(return_value={'available': False})),
            (signs, 'load_reader', mock.Mock(side_effect=ModuleNotFoundError('rapidocr'))),
        ]
        if detect:
            patches += [
                (detection, 'load_model', mock.Mock(return_value=(EmptyModel(), 'cpu'))),
                (detection, 'summarize', mock.Mock(return_value='A car.')),
                (detection, 'classify_footage', mock.Mock(return_value={'looks_like_dashcam': True})),
            ]
        stdout = io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, name, value in patches:
                stack.enter_context(mock.patch.object(target, name, value))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            code = analyze.main([self.path, *argv])
        lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
        return code, lines

    def _result(self, lines):
        results = [line for line in lines if line['type'] == 'result']
        self.assertEqual(len(results), 1)
        return results[0]

    def test_no_detect_skips_the_risk_score(self):
        load = mock.Mock(return_value=(object(), None))
        code, lines = self._run(['--no-detect'], load=load, detect=False)
        self.assertEqual(code, 0)
        result = self._result(lines)
        load.assert_not_called()
        self.assertEqual(result['metadata']['analyzer_version'], 'detect-4.8')
        self.assertEqual(result['private']['risk'], {'available': False, 'reason': 'detection disabled'})
        # Only the evidence step reports 88: the risk score did not start.
        self.assertEqual(lines.count(self.PROGRESS_88), 1)

    def test_a_host_without_the_model_still_completes_with_the_reason(self):
        code, lines = self._run()
        self.assertEqual(code, 0)
        result = self._result(lines)
        self.assertEqual(result['metadata']['analyzer_version'], 'detect-4.8')
        self.assertEqual(result['private']['risk'], {'available': False, 'reason': 'CUDA not available'})
        signals = result['private']['moments']['signals']
        self.assertEqual(signals['vision'], 'unavailable')
        self.assertEqual(signals['vision_reason'], 'CUDA not available')
        # Evidence and the risk score each report 88 before they start.
        self.assertEqual(lines.count(self.PROGRESS_88), 2)

    def test_the_model_present_stamps_the_full_version_and_stores_the_curve(self):
        code, lines = self._run(load=mock.Mock(return_value=(object(), None)))
        self.assertEqual(code, 0)
        result = self._result(lines)
        self.assertEqual(result['metadata']['analyzer_version'], 'detect-4.8+badas-open')
        self.assertEqual(result['private']['risk']['curve'], CURVE)
        self.assertEqual(result['private']['moments']['signals']['vision'], 'measured')
        self.assertNotIn('risk', json.dumps(result['metadata']))

    def test_a_crashing_model_does_not_fail_the_job(self):
        code, lines = self._run(load=mock.Mock(return_value=(object(), None)),
                                find=mock.Mock(side_effect=RuntimeError('boom')))
        self.assertEqual(code, 0)
        result = self._result(lines)
        self.assertIn('boom', result['private']['risk']['reason'])
        self.assertEqual(result['metadata']['analyzer_version'], 'detect-4.8')

    def test_a_scoring_error_in_the_real_find_is_not_reported_as_a_run(self):
        model = mock.Mock(target_fps=8)
        model.predict_video.side_effect = RuntimeError('boom')
        # find=risk.find keeps the real function: only the model is fake.
        code, lines = self._run(load=mock.Mock(return_value=(model, None)), find=risk.find)
        self.assertEqual(code, 0)
        model.predict_video.assert_called_once()
        result = self._result(lines)
        self.assertEqual(result['metadata']['analyzer_version'], 'detect-4.8')
        self.assertEqual(result['private']['risk'], {'available': False, 'reason': 'boom'})
        signals = result['private']['moments']['signals']
        self.assertEqual(signals['vision'], 'unavailable')
        self.assertEqual(signals['vision_reason'], 'boom')


class RiskCheckTests(unittest.TestCase):
    def _check(self, load):
        stdout = io.StringIO()
        with mock.patch.object(risk, 'load_risk_model', load), contextlib.redirect_stdout(stdout):
            code = analyze.main(['--risk-check'])
        return code, stdout.getvalue()

    def test_available(self):
        self.assertEqual(self._check(mock.Mock(return_value=(object(), None))), (0, 'available\n'))

    def test_unavailable_says_why(self):
        self.assertEqual(self._check(mock.Mock(return_value=(None, 'CUDA not available'))),
                         (1, 'unavailable: CUDA not available\n'))

    def test_the_video_path_is_still_required_without_it(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            analyze.main([])
        self.assertEqual(raised.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
