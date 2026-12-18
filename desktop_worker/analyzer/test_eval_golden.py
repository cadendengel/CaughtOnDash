"""Tests for the golden-set manifest, draft and freeze/verify (eval/golden.py).

Everything runs in temporary folders: the real set under ~/datasets/golden is
never touched.
"""

import contextlib
import csv
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ANALYZER = Path(__file__).parent
_spec = importlib.util.spec_from_file_location('golden', ANALYZER / 'eval' / 'golden.py')
golden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(golden)

HEADER = 'clip_id,path,source,label,event_seconds,dashcam,notes\n'


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _rows(path: Path) -> list[dict]:
    with path.open(newline='', encoding='utf-8') as handle:
        return list(csv.DictReader(handle))


def _quiet(fn, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = fn(*args, **kwargs)
    return result, out.getvalue()


class ReadManifestTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _manifest(self, body: str, header: str = HEADER):
        _write(self.data / 'manifest.csv', header + body)

    def _refused(self, body: str, header: str = HEADER) -> str:
        self._manifest(body, header)
        with self.assertRaises(SystemExit) as cm:
            golden.read_manifest(self.data)
        message = str(cm.exception)
        self.assertIn('manifest.csv', message)
        return message

    def test_a_valid_manifest_reads_with_typed_fields(self):
        absolute = (self.data / 'elsewhere' / 'c.mp4').resolve()
        self._manifest('a,clips/a.mp4,own,collision,22.9,yes,\n'
                       f'b,clips/b.mp4,badas-dca,ordinary,,no,a note\n'
                       f'nexar-00002,{absolute},nexar-negative,ordinary,,yes,\n')

        rows = golden.read_manifest(self.data)

        self.assertEqual([r['clip_id'] for r in rows], ['a', 'b', 'nexar-00002'])
        self.assertEqual(rows[0]['event_seconds'], 22.9)
        self.assertIsInstance(rows[0]['event_seconds'], float)
        self.assertIsNone(rows[1]['event_seconds'])
        self.assertIs(rows[0]['dashcam'], True)
        self.assertIs(rows[1]['dashcam'], False)
        self.assertEqual(rows[0]['path'], (self.data / 'clips' / 'a.mp4').resolve())
        self.assertEqual(rows[2]['path'], absolute)
        self.assertEqual(rows[1]['notes'], 'a note')

    def test_a_byte_order_mark_from_a_spreadsheet_is_accepted(self):
        (self.data / 'manifest.csv').write_text(HEADER + 'a,a.mp4,own,ordinary,,yes,\n', encoding='utf-8-sig')
        self.assertEqual(golden.read_manifest(self.data)[0]['clip_id'], 'a')

    def test_a_missing_column_is_refused(self):
        message = self._refused('a,a.mp4,own,ordinary,,\n', header='clip_id,path,source,label,event_seconds,notes\n')
        self.assertIn('row 1', message)
        self.assertIn('dashcam', message)

    def test_an_unknown_source_is_refused(self):
        message = self._refused('a,a.mp4,youtube,ordinary,,yes,\n')
        self.assertIn('row 2', message)
        self.assertIn('unknown source', message)

    def test_an_unknown_label_is_refused(self):
        message = self._refused('a,a.mp4,own,ordinary,,yes,\nb,b.mp4,own,crash,3,yes,\n')
        self.assertIn('row 3', message)
        self.assertIn("unknown label 'crash'", message)

    def test_an_empty_label_from_an_unfilled_draft_is_refused(self):
        self.assertIn('unknown label', self._refused('a,a.mp4,own,,,,\n'))

    def test_an_event_label_without_event_seconds_is_refused(self):
        message = self._refused('a,a.mp4,own,collision,,yes,\n')
        self.assertIn('row 2', message)
        self.assertIn('missing event_seconds', message)

    def test_a_non_numeric_event_seconds_is_refused(self):
        message = self._refused('a,a.mp4,own,hard_brake,soon,yes,\n')
        self.assertIn('row 2', message)
        self.assertIn('not a number', message)

    def test_event_seconds_on_an_ordinary_row_is_refused(self):
        message = self._refused('a,a.mp4,own,ordinary,4.5,yes,\n')
        self.assertIn('row 2', message)
        self.assertIn('event_seconds must be empty', message)

    def test_a_dashcam_value_other_than_yes_or_no_is_refused(self):
        message = self._refused('a,a.mp4,own,ordinary,,maybe,\n')
        self.assertIn('row 2', message)
        self.assertIn("'maybe'", message)

    def test_a_duplicate_clip_id_is_refused(self):
        message = self._refused('a,a.mp4,own,ordinary,,yes,\na,a2.mp4,own,ordinary,,no,\n')
        self.assertIn('row 3', message)
        self.assertIn('duplicate clip_id', message)

    def test_nexar_may_only_supply_negatives(self):
        message = self._refused('nexar-1,n.mp4,nexar-negative,collision,3.0,yes,\n')
        self.assertIn('row 2', message)
        self.assertIn('nexar-negative', message)

    def test_a_missing_manifest_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            golden.read_manifest(self.data)
        self.assertIn('manifest.csv', str(cm.exception))


class DraftTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.videos = self.root / 'videos'
        for name in ('a.mp4', 'B.MOV', 'notes.txt'):
            _write(self.videos / name, '')
        self.data = self.root / 'set'

    def tearDown(self):
        self._tmp.cleanup()

    def test_lists_every_video_in_a_folder(self):
        _quiet(golden.main, ['draft', '--data', str(self.data), '--videos', str(self.videos)])

        rows = _rows(self.data / 'manifest.csv')
        self.assertEqual([r['clip_id'] for r in rows], ['a', 'B'])
        self.assertEqual({r['source'] for r in rows}, {'own'})
        self.assertEqual({(r['label'], r['event_seconds'], r['dashcam']) for r in rows}, {('', '', '')})
        self.assertEqual(Path(rows[0]['path']), (self.videos / 'a.mp4').resolve())

    def test_keeps_an_existing_manifest_unless_forced(self):
        _quiet(golden.draft, self.data, self.videos)
        before = (self.data / 'manifest.csv').read_bytes()
        _write(self.videos / 'c.mkv', '')

        with self.assertRaises(SystemExit) as cm:
            golden.draft(self.data, self.videos)
        self.assertIn('--force', str(cm.exception))
        self.assertEqual((self.data / 'manifest.csv').read_bytes(), before)

        _quiet(golden.draft, self.data, self.videos, force=True)
        self.assertIn('c', [r['clip_id'] for r in _rows(self.data / 'manifest.csv')])

    def test_the_script_runs_standalone_and_exits_non_zero_on_overwrite(self):
        command = [sys.executable, 'eval/golden.py', 'draft', '--data', str(self.data), '--videos', str(self.videos)]
        first = subprocess.run(command, cwd=ANALYZER, capture_output=True, text=True)
        before = (self.data / 'manifest.csv').read_bytes()
        second = subprocess.run(command, cwd=ANALYZER, capture_output=True, text=True)

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn('already exists', second.stderr)
        self.assertEqual((self.data / 'manifest.csv').read_bytes(), before)

    def test_needs_a_source(self):
        with self.assertRaises(SystemExit):
            golden.draft(self.data)
        self.assertFalse((self.data / 'manifest.csv').exists())

    def test_moment_labels_pre_fill_one_incident_and_list_several(self):
        for name in ('41.mp4', '42.mp4', '43.mp4'):
            _write(self.videos / name, '')
        labels = _write(self.root / 'labels.csv',
                        'video_id,analyzer_version,t_seconds,listed_as,score,verdict,audio_rise_db,'
                        'audio_strength,jolt_z,jolt_strength,labelled_at\n'
                        '41,detect-4.6,22.9,likely,0.9,incident,,,,,2026-12-01T00:00:00+00:00\n'
                        '41,detect-4.6,40.0,possible,0.4,not_incident,,,,,2026-12-01T00:00:00+00:00\n'
                        '42,detect-4.6,30.5,likely,0.9,incident,,,,,2026-12-01T00:00:00+00:00\n'
                        '42,detect-4.6,12.0,possible,0.5,incident,,,,,2026-12-01T00:00:00+00:00\n'
                        '99,detect-4.6,5.0,likely,0.9,incident,,,,,2026-12-01T00:00:00+00:00\n'
                        '98,detect-4.6,6.0,likely,0.9,not_incident,,,,,2026-12-01T00:00:00+00:00\n')

        _, out = _quiet(golden.main, ['draft', '--data', str(self.data), '--videos', str(self.videos),
                                      '--moment-labels', str(labels)])

        rows = {r['clip_id']: r for r in _rows(self.data / 'manifest.csv')}
        self.assertEqual(rows['41']['label'], 'collision')
        self.assertEqual(float(rows['41']['event_seconds']), 22.9)
        self.assertIn('from moment label', rows['41']['notes'])
        self.assertEqual(rows['42']['label'], '')
        self.assertEqual(rows['42']['event_seconds'], '')
        self.assertIn('12.0', rows['42']['notes'])
        self.assertIn('30.5', rows['42']['notes'])
        self.assertEqual((rows['43']['label'], rows['43']['notes']), ('', ''))
        self.assertIn('2 moment-label rows matched no video', out)

    def _nexar(self) -> Path:
        nexar_dir = self.root / 'nexar'
        negative = nexar_dir / 'train' / 'negative'
        _write(negative / 'metadata.csv', 'file_name,time_of_event,time_of_alert\n00002.mp4,,\n00003.mp4,,\n00004.mp4,,\n')
        _write(negative / '00002.mp4', 'x')
        _write(negative / '00003.mp4', 'y')
        _write(nexar_dir / 'train' / 'positive' / 'metadata.csv',
               'file_name,time_of_event,time_of_alert\n00001.mp4,19.5,18.1\n')
        _write(nexar_dir / 'train' / 'positive' / '00001.mp4', 'z')
        return nexar_dir

    def test_nexar_negatives_are_appended_as_ordinary_rows(self):
        nexar_dir = self._nexar()

        _quiet(golden.main, ['draft', '--data', str(self.data), '--videos', str(self.videos),
                             '--nexar', str(nexar_dir), '--nexar-limit', '1'])

        rows = _rows(self.data / 'manifest.csv')
        added = [r for r in rows if r['source'] == 'nexar-negative']
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(added), 1)
        self.assertTrue(added[0]['clip_id'].startswith('nexar-'))
        self.assertEqual(added[0]['clip_id'], 'nexar-00002')
        self.assertEqual((added[0]['label'], added[0]['dashcam'], added[0]['event_seconds']), ('ordinary', 'yes', ''))
        self.assertTrue(Path(added[0]['path']).is_absolute())

    def test_nexar_without_a_limit_skips_clips_not_on_disk_and_positives(self):
        _quiet(golden.draft, self.data, nexar_dir=self._nexar())

        self.assertEqual([r['clip_id'] for r in _rows(self.data / 'manifest.csv')], ['nexar-00002', 'nexar-00003'])
        # A Nexar-only draft is already valid: every row is a labelled negative.
        self.assertEqual(len(golden.read_manifest(self.data)), 2)


class FreezeVerifyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        _write(self.data / 'clips' / 'a.mp4', 'crash footage')
        _write(self.data / 'clips' / 'b.mp4', 'ordinary footage')
        _write(self.data / 'manifest.csv', HEADER + 'a,clips/a.mp4,own,collision,22.9,yes,\n'
                                                  'b,clips/b.mp4,own,ordinary,,yes,\n')
        self.lock = self.data / 'manifest.lock.json'

    def tearDown(self):
        self._tmp.cleanup()

    def _freeze(self):
        _quiet(golden.main, ['freeze', '--data', str(self.data)])

    def _refused(self) -> str:
        before = self.lock.read_bytes()
        with self.assertRaises(SystemExit) as cm:
            golden.verify(self.data)
        self.assertEqual(self.lock.read_bytes(), before, 'verify must not rewrite the lock')
        return str(cm.exception)

    def test_freeze_pins_the_set_and_verify_passes_unchanged(self):
        self._freeze()

        lock = json.loads(self.lock.read_text(encoding='utf-8'))
        self.assertEqual(set(lock), {'manifest_sha256', 'frozen_at', 'clips'})
        self.assertEqual(len(lock['manifest_sha256']), 64)
        self.assertTrue(lock['frozen_at'].endswith('+00:00'))
        self.assertEqual(set(lock['clips']), {'a', 'b'})
        self.assertTrue(all(len(sha) == 64 for sha in lock['clips'].values()))

        before = self.lock.read_bytes()
        self.assertEqual(golden.verify(self.data), lock)
        _, out = _quiet(golden.main, ['verify', '--data', str(self.data)])
        self.assertIn('OK: 2 clips', out)
        self.assertEqual(self.lock.read_bytes(), before)

    def test_freeze_refuses_an_existing_lock_unless_forced(self):
        self._freeze()
        with self.assertRaises(SystemExit):
            golden.freeze(self.data)
        _quiet(golden.freeze, self.data, force=True)

    def test_freeze_refuses_a_missing_clip_and_names_it(self):
        (self.data / 'clips' / 'b.mp4').unlink()
        with self.assertRaises(SystemExit) as cm:
            golden.freeze(self.data)
        self.assertIn('b (', str(cm.exception))
        self.assertFalse(self.lock.exists())

    def test_freeze_refuses_an_invalid_manifest(self):
        _write(self.data / 'manifest.csv', HEADER + 'a,clips/a.mp4,own,,,,\n')
        with self.assertRaises(SystemExit):
            golden.freeze(self.data)
        self.assertFalse(self.lock.exists())

    def test_verify_names_an_edited_clip(self):
        self._freeze()
        _write(self.data / 'clips' / 'a.mp4', 'trimmed footage')
        message = self._refused()
        self.assertIn('clip a changed', message)
        self.assertNotIn('clip b', message)

    def test_verify_says_the_manifest_changed(self):
        self._freeze()
        _write(self.data / 'manifest.csv', HEADER + 'a,clips/a.mp4,own,collision,21.0,yes,\n'
                                                  'b,clips/b.mp4,own,ordinary,,yes,\n')
        self.assertIn('manifest.csv changed', self._refused())

    def test_verify_lists_missing_and_added_clips(self):
        self._freeze()
        _write(self.data / 'clips' / 'c.mp4', 'new')
        _write(self.data / 'manifest.csv', HEADER + 'a,clips/a.mp4,own,collision,22.9,yes,\n'
                                                  'c,clips/c.mp4,own,ordinary,,no,\n')
        message = self._refused()
        self.assertIn('clip b missing', message)
        self.assertIn('clip c added', message)

    def test_verify_reports_a_change_that_also_broke_the_manifest(self):
        self._freeze()
        _write(self.data / 'manifest.csv', HEADER + 'a,clips/a.mp4,own,crash,22.9,yes,\n')
        message = self._refused()
        self.assertIn('manifest.csv changed', message)
        self.assertIn('unknown label', message)

    def test_verify_without_a_lock_says_not_frozen(self):
        with self.assertRaises(SystemExit) as cm:
            golden.verify(self.data)
        self.assertIn('not frozen: run freeze first', str(cm.exception))
        self.assertFalse(self.lock.exists())


if __name__ == '__main__':
    unittest.main()
