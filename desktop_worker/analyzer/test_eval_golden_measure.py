"""Tests for `golden.py measure` (eval/golden.py), against a fake analyzer.

The fake is a folder holding an analyze.py that answers --version, prints a
non-JSON log line and a result line (or exits 5 for a named clip), so no torch,
weights or real video is needed. Everything runs in temporary folders.
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clip_making import write_clip

ANALYZER = Path(__file__).parent
_spec = importlib.util.spec_from_file_location('golden', ANALYZER / 'eval' / 'golden.py')
golden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(golden)

HEADER = 'clip_id,path,source,label,event_seconds,dashcam,notes\n'

FAKE = r'''
import json, os, sys
from pathlib import Path

VERSION = %(version)r
FAIL = %(fail)r
SKIP_MOMENTS = %(skip_moments)r
SKIP_CLASSIFICATION = %(skip_classification)r
# What a result reports, when not VERSION: like analyze.py, whose results made
# without the risk model carry the base version while --version prints the full one.
RESULT_VERSION = %(result_version)r
NO_DETECT_VERSION = %(no_detect_version)r
# What --risk-check answers: 'available', 'unavailable: ...', or None for an
# older analyzer that has no such flag (argparse exits 2).
RISK = %(risk)r

if sys.argv[1:] == ['--version']:
    print(VERSION)
    sys.exit(0)
if sys.argv[1:] == ['--risk-check']:
    with open(Path(__file__).parent / 'risk.log', 'a') as log:
        log.write('risk-check\n')
    if RISK is None:
        sys.stderr.write('analyze.py: error: unrecognized arguments: --risk-check\n')
        sys.exit(2)
    print(RISK)
    sys.exit(0 if RISK == 'available' else 1)

clip = Path(sys.argv[1])
out_dir = Path(sys.argv[sys.argv.index('--out-dir') + 1])
(out_dir / 'image.jpg').write_bytes(b'x')
with open(Path(__file__).parent / 'calls.log', 'a') as log:
    log.write(json.dumps({'clip': clip.name, 'args': sys.argv[2:], 'cwd': str(Path.cwd()),
                          'out_dir': str(out_dir), 'signs': os.environ.get('ANALYZER_SIGNS')}) + '\n')
print('Loading model... not json')
if clip.stem in FAIL:
    sys.stderr.write('first line\nboom on ' + clip.stem + '\n')
    sys.exit(5)
reported = VERSION if RESULT_VERSION is None else RESULT_VERSION
if '--no-detect' in sys.argv and NO_DETECT_VERSION:
    reported = NO_DETECT_VERSION
metadata = {'analyzer_version': reported, 'duration_seconds': 12.5}
if clip.stem not in SKIP_CLASSIFICATION:
    metadata['classification'] = {'looks_like_dashcam': True}
private = {}
if clip.stem not in SKIP_MOMENTS:
    private['moments'] = {'available': True, 'moments': [{'t_seconds': 3.0, 'score': VERSION}]}
print(json.dumps({'type': 'progress', 'stage': 'analyzing', 'progress': 50}))
print(json.dumps({'type': 'result', 'metadata': metadata, 'private': private}))
print('trailing log line')
'''


def _quiet(fn, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = fn(*args, **kwargs)
    return result, out.getvalue()


class MeasureTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data = self.root / 'set'
        self.data.mkdir()
        self.clips = ['a', 'b', 'c']
        rows = ''
        for clip in self.clips:
            (self.data / f'{clip}.mp4').write_bytes(f'video {clip}'.encode())
            rows += f'{clip},{clip}.mp4,own,ordinary,,yes,\n'
        (self.data / 'manifest.csv').write_text(HEADER + rows, encoding='utf-8')
        self.fake1 = self._fake('fake-1')

    def tearDown(self):
        self._tmp.cleanup()

    def _fake(self, version, fail=(), skip_moments=(), skip_classification=(), name=None,
              result_version=None, no_detect_version=None, risk='default'):
        if risk == 'default':
            # Like analyze.py: the model runs exactly when results report --version.
            risk = ('available' if result_version is None or result_version == version
                    else 'unavailable: badas package not installed')
        folder = self.root / (name or f'fake-{version}')
        folder.mkdir(exist_ok=True)
        (folder / 'analyze.py').write_text(FAKE % {
            'version': version, 'fail': set(fail), 'skip_moments': set(skip_moments),
            'skip_classification': set(skip_classification), 'result_version': result_version,
            'no_detect_version': no_detect_version, 'risk': risk}, encoding='utf-8')
        return folder

    def _freeze(self):
        _quiet(golden.freeze, self.data)

    def _measure(self, analyzer, **kwargs):
        return _quiet(golden.measure, self.data, analyzer, **kwargs)

    def _calls(self, analyzer):
        log = analyzer / 'calls.log'
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def _record(self, version, clip):
        return json.loads((self.data / 'measured' / version / f'{clip}.json').read_text(encoding='utf-8'))

    def test_fresh_run_caches_every_clip(self):
        self._freeze()
        lock = json.loads((self.data / 'manifest.lock.json').read_text())
        result, out = self._measure(self.fake1)
        self.assertEqual(result['measured'], 3)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        for clip in self.clips:
            record = self._record('fake-1', clip)
            self.assertEqual(set(record), {'clip_id', 'analyzer_version', 'duration_seconds',
                                           'looks_like_dashcam', 'no_detect', 'moments', 'clip_sha256'})
            self.assertEqual(record['clip_id'], clip)
            self.assertEqual(record['analyzer_version'], 'fake-1')
            self.assertEqual(record['duration_seconds'], 12.5)
            self.assertIs(record['looks_like_dashcam'], True)
            self.assertIs(record['no_detect'], False)
            self.assertTrue(record['moments']['available'])
            self.assertEqual(record['clip_sha256'], lock['clips'][clip])
        calls = self._calls(self.fake1)
        self.assertEqual([c['clip'] for c in calls], ['a.mp4', 'b.mp4', 'c.mp4'])
        self.assertEqual(Path(calls[0]['cwd']).resolve(), self.fake1.resolve())
        self.assertFalse(Path(calls[0]['out_dir']).exists())  # temp dir deleted
        self.assertEqual(calls[0]['args'][0], '--out-dir')
        self.assertEqual({call['signs'] for call in calls}, {'0'})   # no road signs on Nexar clips
        self.assertNotIn('--no-detect', calls[0]['args'])

    def test_a_labelled_clip_is_run_without_road_signs(self):
        done = mock.Mock(returncode=0, stdout='{"type": "result"}')
        with mock.patch.object(golden.subprocess, 'run', return_value=done) as run:
            golden.run_analyzer(Path('clip.mp4'))
        self.assertEqual(run.call_args.kwargs['env']['ANALYZER_SIGNS'], '0')

    def test_rerun_measures_nothing(self):
        self._freeze()
        self._measure(self.fake1)
        before = len(self._calls(self.fake1))
        result, out = self._measure(self.fake1)
        self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual(result['measured'], 0)
        self.assertEqual(len(self._calls(self.fake1)), before)

    def test_no_detect_is_passed_and_recorded(self):
        self._freeze()
        self._measure(self.fake1, no_detect=True)
        self.assertIn('--no-detect', self._calls(self.fake1)[0]['args'])
        self.assertIs(self._record('fake-1', 'a')['no_detect'], True)

    def test_second_version_is_kept_beside_the_first(self):
        self._freeze()
        self._measure(self.fake1)
        folder = self.data / 'measured' / 'fake-1'
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        fake2 = self._fake('fake-2')
        result, out = self._measure(fake2)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        for clip in self.clips:
            self.assertEqual(self._record('fake-2', clip)['analyzer_version'], 'fake-2')
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_failing_clip_is_recorded_and_retried(self):
        self._freeze()
        broken = self._fake('fake-1', fail=['b'], name='broken')
        result, out = self._measure(broken)
        self.assertIn('2 measured, 0 cached, 1 failed', out)
        failed = json.loads((self.data / 'measured' / 'fake-1' / 'failed.json').read_text())
        self.assertEqual(list(failed), ['b'])
        self.assertIn('5', failed['b'])
        self.assertIn('boom on b', failed['b'])
        self.assertFalse((self.data / 'measured' / 'fake-1' / 'b.json').exists())
        self.assertTrue((self.data / 'measured' / 'fake-1' / 'a.json').exists())
        self.assertTrue((self.data / 'measured' / 'fake-1' / 'c.json').exists())
        # Next run tries b again, and only b; once it succeeds it leaves failed.json.
        with self.assertRaises(SystemExit):  # the only clip attempted failed again
            self._measure(broken)
        self.assertEqual([c['clip'] for c in self._calls(broken)].count('b.mp4'), 2)
        result, out = self._measure(self.fake1)
        self.assertIn('1 measured, 2 cached, 0 failed', out)
        self.assertTrue((self.data / 'measured' / 'fake-1' / 'b.json').exists())
        failed = json.loads((self.data / 'measured' / 'fake-1' / 'failed.json').read_text())
        self.assertNotIn('b', failed)

    def test_exits_non_zero_only_when_every_attempt_failed(self):
        self._freeze()
        broken = self._fake('fake-9', fail=self.clips, name='allbad')
        with self.assertRaises(SystemExit) as cm:
            self._measure(broken)
        self.assertIn('every clip', str(cm.exception))
        self.assertEqual(len(self._calls(broken)), 3)  # the run continued past each failure
        failed = json.loads((self.data / 'measured' / 'fake-9' / 'failed.json').read_text())
        self.assertEqual(sorted(failed), self.clips)

    def test_main_runs_measure(self):
        self._freeze()
        _, out = _quiet(golden.main, ['measure', '--data', str(self.data), '--analyzer', str(self.fake1)])
        self.assertIn('3 measured, 0 cached, 0 failed', out)

    def test_missing_result_sections_are_stored(self):
        self._freeze()
        fake = self._fake('fake-1', skip_moments=['a'], skip_classification=['b'], name='sparse')
        self._measure(fake)
        self.assertEqual(self._record('fake-1', 'a')['moments'], {'available': False})
        self.assertIsNone(self._record('fake-1', 'b')['looks_like_dashcam'])
        self.assertIs(self._record('fake-1', 'c')['looks_like_dashcam'], True)

    def test_unfrozen_set_runs_nothing(self):
        with self.assertRaises(SystemExit) as cm:
            self._measure(self.fake1)
        self.assertIn('not frozen', str(cm.exception))
        self.assertEqual(self._calls(self.fake1), [])
        self.assertFalse((self.data / 'measured').exists())

    def test_changed_set_runs_nothing(self):
        self._freeze()
        (self.data / 'b.mp4').write_bytes(b'tampered')
        with self.assertRaises(SystemExit) as cm:
            self._measure(self.fake1)
        self.assertIn('clip b changed', str(cm.exception))
        self.assertEqual(self._calls(self.fake1), [])

    def _old_set(self, event):
        """One 10 s collision clip under a lock written by hand, as an older
        freeze left it: freeze itself now refuses a late event."""
        clip = write_clip(self.data / 'a.mp4', 10)
        manifest = self.data / 'manifest.csv'
        manifest.write_text(HEADER + f'a,a.mp4,own,collision,{event},yes,\n', encoding='utf-8')
        lock = {'manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(),
                'frozen_at': '2026-12-01T00:00:00+00:00',
                'clips': {'a': hashlib.sha256(clip.read_bytes()).hexdigest()}}
        (self.data / 'manifest.lock.json').write_text(json.dumps(lock), encoding='utf-8')

    def test_an_old_lock_with_an_event_after_its_clip_runs_nothing(self):
        self._old_set(25)
        with self.assertRaises(SystemExit) as cm:
            self._measure(self.fake1)
        self.assertIn('1 of 1 labelled events are wrong: 1 after the clip ends', str(cm.exception))
        self.assertIn('freeze --force', str(cm.exception))
        self.assertEqual(self._calls(self.fake1), [])
        self.assertFalse((self.data / 'measured').exists())

    def test_an_old_lock_with_its_event_inside_the_clip_is_measured(self):
        self._old_set(5)
        _, out = self._measure(self.fake1)
        self.assertIn('1 measured, 0 cached, 0 failed', out)

    def test_a_changed_cached_clip_is_not_trusted(self):
        self._freeze()
        self._measure(self.fake1)
        record_path = self.data / 'measured' / 'fake-1' / 'a.json'
        record = json.loads(record_path.read_text())
        record['clip_sha256'] = 'old'
        record_path.write_text(json.dumps(record))
        _, out = self._measure(self.fake1)
        self.assertIn('1 measured, 2 cached, 0 failed', out)

    def test_result_is_filed_under_the_version_it_reports(self):
        # --version prints fake-1+model, but this host has no model, so each
        # result reports fake-1: it must not be filed or trusted as fake-1+model.
        self._freeze()
        no_model = self._fake('fake-1+model', result_version='fake-1', name='nomodel')
        _, out = self._measure(no_model)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        self.assertFalse((self.data / 'measured' / 'fake-1+model').exists())
        for clip in self.clips:
            self.assertEqual(self._record('fake-1', clip)['analyzer_version'], 'fake-1')
        # A later run on a host with the model is not blocked by those results.
        with_model = self._fake('fake-1+model', name='withmodel')
        _, out = self._measure(with_model)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        self.assertEqual(len(self._calls(with_model)), 3)
        for clip in self.clips:
            self.assertEqual(self._record('fake-1+model', clip)['analyzer_version'], 'fake-1+model')
        _, out = self._measure(with_model)
        self.assertIn('0 measured, 3 cached, 0 failed', out)

    def test_rerun_without_the_model_measures_nothing(self):
        # --version prints fake-1+model, --risk-check says unavailable and every
        # result reports fake-1: a re-run on that host finds them in fake-1.
        self._freeze()
        no_model = self._fake('fake-1+model', result_version='fake-1', name='nomodel')
        self._measure(no_model)
        folder = self.data / 'measured' / 'fake-1'
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        for _ in range(2):
            _, out = self._measure(no_model)
            self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual(len(self._calls(no_model)), 3)
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)
        _, out = self._measure(no_model, no_detect=True)
        self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual(len(self._calls(no_model)), 3)

    def test_no_detect_rerun_measures_nothing(self):
        self._freeze()
        split = self._fake('fake-1+model', no_detect_version='fake-1', name='split')
        self._measure(split, no_detect=True)
        _, out = self._measure(split, no_detect=True)
        self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual(len(self._calls(split)), 3)
        # A --no-detect run never asks for the model.
        self.assertFalse((split / 'risk.log').exists())
        # The base-version records do not stand in for a full run with the model.
        _, out = self._measure(split)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        self.assertEqual(self._record('fake-1+model', 'a')['analyzer_version'], 'fake-1+model')

    def test_model_failing_at_run_time_is_measured_again(self):
        # --risk-check says available but the model fails on each clip, so the
        # results report fake-1: never trusted as fake-1+model, so tried again.
        self._freeze()
        flaky = self._fake('fake-1+model', result_version='fake-1', risk='available', name='flaky')
        self._measure(flaky)
        _, out = self._measure(flaky)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        self.assertFalse((self.data / 'measured' / 'fake-1+model').exists())

    def test_analyzer_without_risk_check_uses_its_version(self):
        self._freeze()
        old = self._fake('old-1', risk=None, name='old')
        self._measure(old)
        _, out = self._measure(old)
        self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual(len(self._calls(old)), 3)

    def test_every_record_matches_its_folder(self):
        self._freeze()
        split = self._fake('fake-1+model', no_detect_version='fake-1', name='split')
        self._measure(split)
        self._measure(split, no_detect=True)
        for folder in (self.data / 'measured').iterdir():
            for path in folder.glob('*.json'):
                if path.name != 'failed.json':
                    record = json.loads(path.read_text(encoding='utf-8'))
                    self.assertEqual(record['analyzer_version'], folder.name)

    def test_result_without_a_version_fails(self):
        self._freeze()
        fake = self._fake('fake-1', result_version='', name='noversion')
        with self.assertRaises(SystemExit):
            self._measure(fake)
        failed = json.loads((self.data / 'measured' / 'fake-1' / 'failed.json').read_text())
        self.assertEqual(sorted(failed), self.clips)
        self.assertIn('analyzer_version', failed['a'])

    def test_no_detect_run_never_rewrites_full_run_records(self):
        self._freeze()
        self._measure(self.fake1)
        folder = self.data / 'measured' / 'fake-1'
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        calls = len(self._calls(self.fake1))
        _, out = self._measure(self.fake1, no_detect=True)
        self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual(len(self._calls(self.fake1)), calls)
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_no_detect_result_of_another_version_keeps_full_record(self):
        # Like analyze.py: --version prints fake-1+model and a --no-detect result
        # reports fake-1. A full run without the model already filed fake-1 records.
        self._freeze()
        no_model = self._fake('fake-1+model', result_version='fake-1', name='nomodel')
        self._measure(no_model)
        folder = self.data / 'measured' / 'fake-1'
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        _, out = self._measure(no_model, no_detect=True)
        self.assertIn('0 measured, 3 cached, 0 failed', out)
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)
        self.assertFalse((self.data / 'measured' / 'fake-1+model').exists())

    def test_full_run_replaces_a_no_detect_record(self):
        self._freeze()
        self._measure(self.fake1, no_detect=True)
        _, out = self._measure(self.fake1)
        self.assertIn('3 measured, 0 cached, 0 failed', out)
        self.assertIs(self._record('fake-1', 'a')['no_detect'], False)


if __name__ == '__main__':
    unittest.main()
