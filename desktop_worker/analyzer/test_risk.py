"""Tests for the BADAS-Open risk curve and its peaks.

A fake model stands in for badas, and fake modules for badas and torch, so
these need no torch, no GPU, no weights and no network.
"""

import os
import subprocess
import sys
import types
import unittest
from unittest import mock

import risk

HERE = os.path.dirname(os.path.abspath(__file__))


def _curve(points):
    return [{'t_seconds': t, 'risk_prob': p} for t, p in points]


def _row(t, p, frame=0):
    """A prediction shaped like badas 1.1.3's predict_video rows."""
    return {'frame_index': frame, 'timestamp': t, 'probability': p,
            'risk_level': 'HIGH' if isinstance(p, float) and p >= 0.5 else 'LOW',
            'smoothed': True}


class FakeModel:
    def __init__(self, rows=None, error=None, target_fps=None):
        self.rows = rows or []
        self.error = error
        self.calls = []
        if target_fps is not None:
            self.target_fps = target_fps

    def predict_video(self, path, stride=1, **kwargs):
        self.calls.append((path, stride, kwargs))
        if self.error:
            raise self.error
        return self.rows


class RiskPeaksTests(unittest.TestCase):
    def test_threshold_separation_and_ramp(self):
        curve = _curve([(1, 0.2), (2, 0.6), (3, 0.4), (4, 0.95), (5, 0.3), (9, 0.55), (10, 0.5)])
        self.assertEqual(risk.risk_peaks(curve), [
            {'t_seconds': 4.0, 'risk_prob': 0.95, 'strength': 1.0},
            {'t_seconds': 9.0, 'risk_prob': 0.55, 'strength': 0.125},
        ])

    def test_peaks_below_the_threshold_are_dropped(self):
        self.assertEqual(risk.risk_peaks(_curve([(1, 0.1), (2, 0.49), (3, 0.2)])), [])

    def test_empty_curve(self):
        self.assertEqual(risk.risk_peaks([]), [])

    def test_plateau_gives_one_peak_at_its_first_sample(self):
        peaks = risk.risk_peaks(_curve([(1, 0.3), (2, 0.7), (3, 0.7), (4, 0.7), (5, 0.3)]))
        self.assertEqual(peaks, [{'t_seconds': 2.0, 'risk_prob': 0.7, 'strength': 0.5}])

    def test_peaks_at_least_the_separation_apart_are_both_kept(self):
        peaks = risk.risk_peaks(_curve([(1, 0.8), (2, 0.2), (4, 0.6), (5, 0.1)]))
        self.assertEqual([p['t_seconds'] for p in peaks], [1.0, 4.0])

    def test_strength_ramp(self):
        for prob, strength in [(0.5, 0.0), (0.7, 0.5), (0.9, 1.0), (0.99, 1.0), (0.6, 0.25)]:
            with self.subTest(prob=prob):
                peaks = risk.risk_peaks(_curve([(0, 0.1), (1, prob), (2, 0.1)]))
                self.assertEqual(peaks, [{'t_seconds': 1.0, 'risk_prob': prob, 'strength': strength}])

    def test_rising_curve_peaks_at_its_last_sample(self):
        peaks = risk.risk_peaks(_curve([(1, 0.2), (2, 0.5), (3, 0.8)]))
        self.assertEqual([p['t_seconds'] for p in peaks], [3.0])

    def test_unsorted_input_is_handled_and_not_changed(self):
        curve = _curve([(3, 0.4), (1, 0.2), (2, 0.6)])
        before = [dict(p) for p in curve]
        self.assertEqual([p['t_seconds'] for p in risk.risk_peaks(curve)], [2.0])
        self.assertEqual(curve, before)


class RiskCurveTests(unittest.TestCase):
    def test_bad_predictions_are_skipped(self):
        model = FakeModel(rows=[
            _row(1.0, None, 8),
            _row(2.0, float('nan'), 16),
            _row(3.0, 1.4, 24),
            _row(4.0, 0.7, 32),
            _row(None, 0.8, 40),
            _row(float('inf'), 0.8, 48),
            _row(5.0, -0.1, 56),
            _row(6.0, '0.9', 64),
            'not a row',
        ])
        self.assertEqual(risk.risk_curve(model, 'clip.mp4'), [{'t_seconds': 4.0, 'risk_prob': 0.7}])

    def test_sorted_and_rounded(self):
        model = FakeModel(rows=[_row(3.004, 0.12345), _row(1.996, 0.9876), _row(2.5, 0)])
        self.assertEqual(risk.risk_curve(model, 'clip.mp4'), [
            {'t_seconds': 2.0, 'risk_prob': 0.988},
            {'t_seconds': 2.5, 'risk_prob': 0.0},
            {'t_seconds': 3.0, 'risk_prob': 0.123},
        ])

    def test_stride_is_one_second_of_sampled_frames(self):
        model = FakeModel()
        risk.risk_curve(model, 'clip.mp4')
        self.assertEqual(model.calls, [('clip.mp4', 8, {'quiet': True})])
        model = FakeModel(target_fps=10)
        risk.risk_curve(model, 'clip.mp4')
        self.assertEqual(model.calls[0][1], 10)
        model = FakeModel(target_fps=0)
        risk.risk_curve(model, 'clip.mp4')
        self.assertEqual(model.calls[0][1], 8)

    def test_no_predictions(self):
        self.assertEqual(risk.risk_curve(FakeModel(rows=[]), 'clip.mp4'), [])


class FindTests(unittest.TestCase):
    def test_model_error_reaches_the_caller(self):
        model = FakeModel(error=RuntimeError('CUDA out of memory'))
        with self.assertRaisesRegex(RuntimeError, 'CUDA out of memory'):
            risk.find('clip.mp4', model)

    def test_returns_curve_and_peaks(self):
        model = FakeModel(rows=[_row(1.0, 0.2), _row(2.0, 0.9), _row(3.0, 0.3)])
        curve, peaks = risk.find('clip.mp4', model)
        self.assertEqual(len(curve), 3)
        self.assertEqual(peaks, [{'t_seconds': 2.0, 'risk_prob': 0.9, 'strength': 1.0}])


def _fake_badas(from_pretrained):
    class BADASConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class BADAS:
        pass

    BADAS.from_pretrained = staticmethod(from_pretrained)
    inference = types.ModuleType('badas.inference')
    inference.BADAS = BADAS
    inference.BADASConfig = BADASConfig
    package = types.ModuleType('badas')
    package.inference = inference
    return {'badas': package, 'badas.inference': inference}


def _fake_torch(cuda: bool):
    torch = types.ModuleType('torch')
    torch.cuda = types.SimpleNamespace(is_available=lambda: cuda)
    return {'torch': torch}


class LoadRiskModelTests(unittest.TestCase):
    def test_badas_not_installed(self):
        with mock.patch.dict(sys.modules, {'badas': None, 'badas.inference': None}):
            self.assertEqual(risk.load_risk_model(), (None, 'badas package not installed'))

    def test_torch_missing(self):
        loader = mock.Mock()
        with mock.patch.dict(sys.modules, {**_fake_badas(loader), 'torch': None}):
            self.assertEqual(risk.load_risk_model(), (None, 'CUDA not available'))
        loader.assert_not_called()

    def test_no_cuda(self):
        loader = mock.Mock()
        with mock.patch.dict(sys.modules, {**_fake_badas(loader), **_fake_torch(False)}):
            self.assertEqual(risk.load_risk_model(), (None, 'CUDA not available'))
        loader.assert_not_called()

    def test_weights_fail(self):
        loader = mock.Mock(side_effect=OSError('401 gated'))
        with mock.patch.dict(sys.modules, {**_fake_badas(loader), **_fake_torch(True)}):
            self.assertEqual(risk.load_risk_model(), (None, 'weights could not be loaded: 401 gated'))

    def test_loads(self):
        model = object()
        loader = mock.Mock(return_value=model)
        with mock.patch.dict(sys.modules, {**_fake_badas(loader), **_fake_torch(True)}):
            self.assertEqual(risk.load_risk_model(), (model, None))
        args, kwargs = loader.call_args
        self.assertEqual(args, ('nexar-ai/BADAS-Open',))
        self.assertEqual(kwargs['config'].kwargs, {'quiet': True})


class ImportTests(unittest.TestCase):
    def test_import_pulls_in_no_model_packages(self):
        code = ("import sys, risk; "
                "heavy = {'torch', 'badas', 'transformers'} & {m.split('.')[0] for m in sys.modules}; "
                "assert not heavy, heavy")
        result = subprocess.run([sys.executable, '-c', code], cwd=HERE, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_constants(self):
        self.assertEqual(risk.RISK_MODEL_NAME, 'badas-open')
        self.assertEqual(risk.RISK_MODEL_REPO, 'nexar-ai/BADAS-Open')
        self.assertEqual((risk.RISK_WINDOW_SECONDS, risk.RISK_STRIDE_SECONDS), (2.0, 1.0))
        self.assertEqual((risk.RISK_MIN_PROB, risk.RISK_FULL_PROB), (0.5, 0.9))
        self.assertEqual(risk.RISK_MIN_SEPARATION_SECONDS, 3.0)


if __name__ == '__main__':
    unittest.main()
