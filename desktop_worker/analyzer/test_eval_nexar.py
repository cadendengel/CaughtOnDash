"""Tests for the Nexar evaluation harness (eval/nexar.py).

The scoring is checked on hand-built records; measurement on a small synthetic
clip whose camera pans steadily and is knocked once, at 3 s.
"""

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

_spec = importlib.util.spec_from_file_location('nexar', Path(__file__).parent / 'eval' / 'nexar.py')
nexar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nexar)


def _event(t, z):
    return {'t_seconds': t, 'z': z}


class LabelTests(unittest.TestCase):
    def test_reads_both_classes_and_matches_columns_loosely(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            for label, rows in (('positive', 'file_name,time_of_event,time_of_alert,weather\n00001.mp4,19.5,18.1,Rain\n'),
                                ('negative', 'file_name,time_of_event,time_of_alert,weather\n00002.mp4,,,Clear\n')):
                (data / 'train' / label).mkdir(parents=True)
                (data / 'train' / label / 'metadata.csv').write_text(rows, encoding='utf-8')

            clips = {c['id']: c for c in nexar.read_labels(data)}

        self.assertEqual(clips['00001']['label'], 'positive')
        self.assertEqual(clips['00001']['time_of_event'], 19.5)
        self.assertEqual(clips['00001']['extra'], {'weather': 'Rain'})
        self.assertIsNone(clips['00002']['time_of_event'])

    def test_reads_a_named_split_and_defaults_to_train(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            for split, ids in (('train', ('10', '11')), ('heldout', ('20', '21'))):
                for label, clip in zip(('positive', 'negative'), ids):
                    (data / split / label).mkdir(parents=True)
                    (data / split / label / 'metadata.csv').write_text(
                        f'file_name,time_of_event,time_of_alert\n{clip}.mp4,4.0,3.0\n', encoding='utf-8')

            default = nexar.read_labels(data)
            heldout = nexar.read_labels(data, split='heldout')

        self.assertEqual([c['id'] for c in default], ['10', '11'])
        self.assertEqual({c['split'] for c in default}, {'train'})
        self.assertEqual([c['id'] for c in heldout], ['20', '21'])
        self.assertEqual({c['split'] for c in heldout}, {'heldout'})
        self.assertEqual([c['label'] for c in heldout], ['positive', 'negative'])
        for clip in heldout:
            self.assertEqual(Path(clip['path']).parent, data / 'heldout' / clip['label'])
        self.assertNotIn('split', heldout[0]['extra'])


def _fake_hub(**functions):
    """huggingface_hub is not installed in CI: stand in a module for one test."""
    module = types.ModuleType('huggingface_hub')
    for name, fn in functions.items():
        setattr(module, name, fn)
    return mock.patch.dict(sys.modules, {'huggingface_hub': module})


def _main(argv):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            nexar.main(argv)
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


class HubError(Exception):
    def __init__(self, status):
        super().__init__(f'{status} Client Error')
        self.response = SimpleNamespace(status_code=status)


class GatedRepoError(Exception):
    pass


class SplitsTests(unittest.TestCase):
    FILES = ['train/positive/metadata.csv', 'train/negative/metadata.csv', 'test/positive/metadata.csv',
             'test/negative/metadata.csv', 'test/positive/1.mp4', 'x/positive/metadata.csv']

    def test_lists_folders_holding_both_classes_metadata(self):
        calls = []

        def list_repo_files(repo_id, repo_type=None):
            calls.append((repo_id, repo_type))
            return list(self.FILES)

        with _fake_hub(list_repo_files=list_repo_files):
            code, out, err = _main(['splits'])

        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), ['test', 'train'])
        self.assertEqual(calls, [(nexar.REPO_ID, 'dataset')])

    def test_an_unauthorised_or_gated_repo_explains_how_to_get_access(self):
        for error in (HubError(401), HubError(403), GatedRepoError('gated')):
            def list_repo_files(repo_id, repo_type=None, error=error):
                raise error

            with self.subTest(error=repr(error)), _fake_hub(list_repo_files=list_repo_files):
                code, out, err = _main(['splits'])
                self.assertEqual(code, 1)
                self.assertIn('accept its terms', err)
                self.assertIn('hf auth login', err)
                self.assertIn('huggingface.co/datasets/nexar-ai/nexar_collision_prediction', err)
                self.assertNotIn('Traceback', err)
                self.assertEqual(out, '')

    def test_other_errors_are_not_mistaken_for_gating(self):
        def list_repo_files(repo_id, repo_type=None):
            raise HubError(500)

        with _fake_hub(list_repo_files=list_repo_files), self.assertRaises(HubError):
            _main(['splits'])

    def test_no_complete_split_exits_1(self):
        with _fake_hub(list_repo_files=lambda repo_id, repo_type=None: ['x/positive/metadata.csv']):
            code, out, err = _main(['splits'])
        self.assertEqual((code, out), (1, ''))
        self.assertIn('no split', err)


class FetchTests(unittest.TestCase):
    def _fetch(self, argv):
        downloaded, snapshots = [], []

        def hf_hub_download(repo_id, filename, repo_type=None, local_dir=None):
            downloaded.append(filename)
            label = filename.split('/')[1]
            target = Path(local_dir) / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f'file_name,time_of_event\n{label}1.mp4,5.0\n{label}2.mp4,6.0\n', encoding='utf-8')

        def snapshot_download(repo_id, repo_type=None, local_dir=None, allow_patterns=None, max_workers=None):
            snapshots.append(list(allow_patterns))

        with tempfile.TemporaryDirectory() as tmp, \
                _fake_hub(hf_hub_download=hf_hub_download, snapshot_download=snapshot_download):
            code, _, err = _main(['fetch', '--data', tmp] + argv)
        self.assertEqual(code, 0, err)
        return downloaded, snapshots

    def test_fetch_downloads_the_named_split(self):
        downloaded, snapshots = self._fetch(['--split', 'test', '--limit', '1'])

        self.assertEqual(downloaded, ['test/positive/metadata.csv', 'test/negative/metadata.csv'])
        self.assertEqual(snapshots, [['test/positive/positive1.mp4', 'test/negative/negative1.mp4']])

    def test_fetch_defaults_to_train(self):
        downloaded, snapshots = self._fetch([])

        self.assertEqual(downloaded, ['train/positive/metadata.csv', 'train/negative/metadata.csv'])
        self.assertEqual(len(snapshots[0]), 4)
        self.assertTrue(all(p.startswith('train/') for p in snapshots[0]))


class OutcomeTests(unittest.TestCase):
    POSITIVE = {'label': 'positive', 'time_of_event': 20.0}

    def test_a_jolt_at_the_event_is_a_hit(self):
        outcome = nexar.clip_outcome(self.POSITIVE, [_event(20.4, 9.0)], threshold=8, window=1.0)
        self.assertEqual(outcome, {'hit': True, 'false_alarms': 0, 'offset': 0.4})

    def test_a_jolt_elsewhere_in_a_crash_clip_is_a_false_alarm(self):
        outcome = nexar.clip_outcome(self.POSITIVE, [_event(5.0, 9.0)], threshold=8, window=1.0)
        self.assertEqual((outcome['hit'], outcome['false_alarms']), (False, 1))

    def test_below_the_threshold_nothing_fires(self):
        outcome = nexar.clip_outcome(self.POSITIVE, [_event(20.0, 5.0)], threshold=8, window=1.0)
        self.assertEqual((outcome['hit'], outcome['false_alarms']), (False, 0))

    def test_any_jolt_on_a_negative_is_a_false_alarm(self):
        outcome = nexar.clip_outcome({'label': 'negative'}, [_event(3.0, 12.0), _event(9.0, 4.0)],
                                     threshold=8, window=1.0)
        self.assertEqual((outcome['hit'], outcome['false_alarms']), (None, 1))


def _knocked_clip(path: str, seconds: float = 6.0, fps: float = 30.0, knock_at: float = 3.0):
    """A textured scene panning 1 px per frame, knocked sideways for one frame."""
    import cv2

    rng = np.random.default_rng(1)
    scene = cv2.GaussianBlur(rng.integers(0, 255, (400, 900), dtype=np.uint8), (0, 0), 2)
    scene = cv2.cvtColor(scene, cv2.COLOR_GRAY2BGR)
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), fps, (320, 180))
    knock = round(knock_at * fps)
    for index in range(round(seconds * fps)):
        x = 100 + index + (18 if knock <= index < knock + 3 else 0)
        writer.write(np.ascontiguousarray(scene[100:280, x:x + 320]))
    writer.release()


class MeasureTests(unittest.TestCase):
    def test_a_knock_is_found_at_its_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'knock.mp4')
            _knocked_clip(path)
            record = nexar.measure_one({'id': 'knock', 'label': 'positive', 'path': path,
                                        'time_of_event': 3.0, 'time_of_alert': None, 'extra': {}})

        self.assertNotIn('error', record)
        self.assertFalse(record['has_audio'])
        self.assertAlmostEqual(record['duration'], 6.0, places=1)
        summary = nexar.summarise([record], window=1.0)
        at_four = next(row for row in summary['sweep'] if row['z'] == 4)
        self.assertEqual(at_four['hit_rate'], 1.0)
        self.assertEqual(summary['positive_peak_z']['none'], 0)


if __name__ == '__main__':
    unittest.main()
