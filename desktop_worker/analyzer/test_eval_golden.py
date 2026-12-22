"""Tests for the golden-set manifest, draft and freeze/verify (eval/golden.py).

Everything runs in temporary folders: the real set under ~/datasets/golden is
never touched.
"""

import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2

from clip_making import write_clip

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

    def test_nexar_heldout_and_train_rows_may_carry_any_label(self):
        self._manifest('h1,h1.mp4,nexar-heldout,near_miss,4.5,yes,\n'
                       'h2,h2.mp4,nexar-heldout,hard_brake,7,yes,\n'
                       'h3,h3.mp4,nexar-heldout,ordinary,,yes,\n'
                       't1,t1.mp4,nexar-train,collision,19.5,yes,\n')

        rows = golden.read_manifest(self.data)

        self.assertEqual([(r['source'], r['label'], r['event_seconds']) for r in rows],
                         [('nexar-heldout', 'near_miss', 4.5), ('nexar-heldout', 'hard_brake', 7.0),
                          ('nexar-heldout', 'ordinary', None), ('nexar-train', 'collision', 19.5)])

    def test_nexar_heldout_event_rows_still_need_event_seconds(self):
        message = self._refused('h1,h1.mp4,nexar-heldout,collision,,yes,\n')
        self.assertIn('missing event_seconds', message)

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
        write_clip(self.videos / '41.mp4', 60)
        for name in ('42.mp4', '43.mp4'):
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

    def _nexar_split(self, split: str, positives: str, negatives: str, on_disk=None, seconds=60) -> Path:
        """A fake Nexar split: metadata bodies (file_name,time_of_event rows) per
        class; every listed clip is written to disk unless `on_disk` names them.
        Positives are real videos of `seconds`, as their event times are checked."""
        nexar_dir = self.root / 'nexar'
        for label, body in (('positive', positives), ('negative', negatives)):
            folder = nexar_dir / split / label
            _write(folder / 'metadata.csv', 'file_name,time_of_event,time_of_alert\n' + body)
            for line in body.splitlines():
                name = line.split(',')[0]
                if on_disk is not None and name not in on_disk:
                    continue
                if label == 'positive':
                    write_clip(folder / name, seconds)
                else:
                    _write(folder / name, name)
        return nexar_dir

    HELDOUT_POSITIVES = '00042.mp4,19.5,18.0\n00043.mp4,,\n00044.mp4,7.25,6.0\n'
    HELDOUT_NEGATIVES = '00050.mp4,,\n00051.mp4,,\n00052.mp4,,\n00053.mp4,,\n'

    def test_nexar_split_appends_equal_positives_and_negatives_with_event_times(self):
        nexar_dir = self._nexar_split('heldout', self.HELDOUT_POSITIVES, self.HELDOUT_NEGATIVES)

        _, out = _quiet(golden.main, ['draft', '--data', str(self.data), '--videos', str(self.videos),
                                      '--nexar', str(nexar_dir), '--nexar-split', 'heldout'])

        rows = [r for r in _rows(self.data / 'manifest.csv') if r['source'] != 'own']
        self.assertEqual([(r['clip_id'], r['label'], r['event_seconds']) for r in rows],
                         [('nexar-heldout-00042', 'collision', '19.5'),
                          ('nexar-heldout-00044', 'collision', '7.25'),
                          ('nexar-heldout-00050', 'ordinary', ''),
                          ('nexar-heldout-00051', 'ordinary', '')])
        self.assertEqual({r['source'] for r in rows}, {'nexar-heldout'})
        self.assertEqual({r['dashcam'] for r in rows}, {'yes'})
        self.assertEqual({r['notes'] for r in rows[:2]}, {'nexar positive (collision or near-miss)'})
        self.assertTrue(all(Path(r['path']).is_absolute() for r in rows))
        self.assertEqual(Path(rows[0]['path']), (nexar_dir / 'heldout' / 'positive' / '00042.mp4').resolve())
        self.assertIn('1 positives without a time_of_event skipped', out)

    def test_nexar_split_limit_caps_each_class(self):
        nexar_dir = self._nexar_split('heldout', self.HELDOUT_POSITIVES, self.HELDOUT_NEGATIVES)

        _quiet(golden.draft, self.data, nexar_dir=nexar_dir, nexar_limit=1, nexar_split='heldout')

        rows = _rows(self.data / 'manifest.csv')
        self.assertEqual([(r['clip_id'], r['label']) for r in rows],
                         [('nexar-heldout-00042', 'collision'), ('nexar-heldout-00050', 'ordinary')])

    def test_nexar_split_skips_clips_not_on_disk_and_non_finite_times(self):
        nexar_dir = self._nexar_split('heldout', '00042.mp4,19.5,\n00045.mp4,nan,\n00046.mp4,3.0,\n00047.mp4,4.0,\n',
                                      '00050.mp4,,\n00051.mp4,,\n00052.mp4,,\n',
                                      on_disk={'00042.mp4', '00045.mp4', '00047.mp4', '00050.mp4', '00052.mp4'})

        _quiet(golden.draft, self.data, nexar_dir=nexar_dir, nexar_split='heldout')

        self.assertEqual([r['clip_id'] for r in _rows(self.data / 'manifest.csv')],
                         ['nexar-heldout-00042', 'nexar-heldout-00047', 'nexar-heldout-00050', 'nexar-heldout-00052'])

    def test_the_train_split_is_tagged_nexar_train_and_reads_back(self):
        nexar_dir = self._nexar_split('train', '00001.mp4,19.5,18.1\n00002.mp4,3,\n', '00003.mp4,,\n00004.mp4,,\n')

        _quiet(golden.main, ['draft', '--data', str(self.data), '--nexar', str(nexar_dir), '--nexar-split', 'train'])

        rows = golden.read_manifest(self.data)
        self.assertEqual(len(rows), 4)
        self.assertEqual({r['source'] for r in rows}, {'nexar-train'})
        self.assertEqual([r['clip_id'] for r in rows][:2], ['nexar-train-00001', 'nexar-train-00002'])
        collisions = [r['event_seconds'] for r in rows if r['label'] == 'collision']
        self.assertEqual(collisions, [19.5, 3.0])
        self.assertTrue(all(isinstance(t, float) for t in collisions))

    def _refused_split(self, nexar_dir: Path, split: str, **kwargs) -> str:
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            golden.draft(self.data, self.videos, nexar_dir=nexar_dir, nexar_split=split, **kwargs)
        self.assertFalse((self.data / 'manifest.csv').exists())
        return str(cm.exception)

    def test_an_empty_or_missing_split_is_refused(self):
        nexar_dir = self._nexar_split('heldout', self.HELDOUT_POSITIVES, self.HELDOUT_NEGATIVES)

        message = self._refused_split(nexar_dir, 'missing')
        self.assertIn('no labelled Nexar clips on disk', message)
        self.assertIn(str(nexar_dir / 'missing'), message)

        message = self._refused_split(nexar_dir, 'heldout', nexar_limit=0)
        self.assertIn('no labelled Nexar clips on disk', message)
        self.assertIn(str(nexar_dir / 'heldout'), message)

    def test_a_split_with_only_one_class_is_refused(self):
        nexar_dir = self._nexar_split('heldout', self.HELDOUT_POSITIVES, '')
        self.assertIn('no labelled Nexar clips on disk', self._refused_split(nexar_dir, 'heldout'))

    def test_an_empty_split_exits_non_zero_from_the_command_line(self):
        nexar_dir = self._nexar_split('heldout', self.HELDOUT_POSITIVES, self.HELDOUT_NEGATIVES)
        result = subprocess.run([sys.executable, 'eval/golden.py', 'draft', '--data', str(self.data),
                                 '--nexar', str(nexar_dir), '--nexar-split', 'missing'],
                                cwd=ANALYZER, capture_output=True, text=True)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('no labelled Nexar clips on disk', result.stderr)
        self.assertFalse((self.data / 'manifest.csv').exists())

    def test_nexar_split_needs_nexar(self):
        with self.assertRaises(SystemExit) as cm:
            golden.draft(self.data, self.videos, nexar_split='heldout')
        self.assertIn('--nexar', str(cm.exception))
        self.assertFalse((self.data / 'manifest.csv').exists())

    def _ten_second_split(self, *events, negatives=4) -> Path:
        """A held-out split of 10 s positives, one per event time."""
        return self._nexar_split('heldout', ''.join(f'{i:05}.mp4,{event},\n' for i, event in enumerate(events, 1)),
                                 ''.join(f'{i:05}.mp4,,\n' for i in range(50, 50 + negatives)), seconds=10)

    def _draft_split(self, nexar_dir: Path, *args) -> tuple[list[tuple], str]:
        _, out = _quiet(golden.main, ['draft', '--data', str(self.data), '--nexar', str(nexar_dir),
                                      '--nexar-split', 'heldout', *args])
        rows = _rows(self.data / 'manifest.csv')
        return [(r['clip_id'], r['label'], r['event_seconds']) for r in rows], out

    def test_a_cut_split_gives_ordinary_clips_only_and_says_why(self):
        nexar_dir = self._ten_second_split(17, 25, 36)

        rows, out = self._draft_split(nexar_dir)

        self.assertEqual(rows, [(f'nexar-heldout-{i:05}', 'ordinary', '') for i in range(50, 54)])
        written = _rows(self.data / 'manifest.csv')
        self.assertEqual({(r['source'], r['dashcam'], r['notes']) for r in written}, {('nexar-heldout', 'yes', '')})
        line = out.splitlines()[0]
        self.assertEqual(line, 'Nexar heldout: ordinary clips only, as 3 of 3 positives have an event outside '
                               'their clip; 4 ordinary clips as nexar-heldout')

    def test_one_event_outside_its_clip_rules_out_every_positive(self):
        for late in (25, 10, -1):
            with self.subTest(late=late):
                rows, out = self._draft_split(self._ten_second_split(4, late), '--force')

                self.assertEqual({label for _, label, _ in rows}, {'ordinary'})
                self.assertIn('1 of 2 positives', out)

    def test_an_event_at_zero_is_inside_and_does_not_cut_the_split(self):
        rows, _ = self._draft_split(self._ten_second_split(0, negatives=1))

        self.assertEqual([(label, event) for _, label, event in rows], [('collision', '0.0'), ('ordinary', '')])

    def test_a_limit_does_not_hide_a_cut_split(self):
        rows, out = self._draft_split(self._ten_second_split(4, 25), '--nexar-limit', '1')

        self.assertEqual(rows, [('nexar-heldout-00050', 'ordinary', '')])
        self.assertIn('1 of 2 positives', out)
        self.assertIn('1 ordinary clips', out)

    def test_an_unreadable_positive_is_left_out_and_counted(self):
        nexar_dir = self._ten_second_split(25, 4, negatives=2)
        _write(nexar_dir / 'heldout' / 'positive' / '00001.mp4', 'not a video')

        rows, out = self._draft_split(nexar_dir)

        self.assertEqual(rows, [('nexar-heldout-00002', 'collision', '4.0'), ('nexar-heldout-00050', 'ordinary', '')])
        self.assertIn('1 positives left out because their length could not be read', out)
        self.assertNotIn('ordinary clips only', out)

    def test_a_split_with_no_readable_positive_is_refused(self):
        nexar_dir = self._ten_second_split(4)
        _write(nexar_dir / 'heldout' / 'positive' / '00001.mp4', 'not a video')

        self.assertIn('no labelled Nexar clips on disk', self._refused_split(nexar_dir, 'heldout'))

    def test_a_cut_split_with_nothing_to_draft_is_refused(self):
        nexar_dir = self._ten_second_split(25, negatives=0)
        self.assertIn('no labelled Nexar clips on disk', self._refused_split(nexar_dir, 'heldout'))

        nexar_dir = self._ten_second_split(25)
        for limit in (0, -1):
            with self.subTest(limit=limit):
                message = self._refused_split(nexar_dir, 'heldout', nexar_limit=limit)
                self.assertIn('no labelled Nexar clips on disk', message)

    def test_a_drafted_cut_split_can_be_frozen_and_verified(self):
        self._draft_split(self._ten_second_split(17, 25))

        _quiet(golden.main, ['freeze', '--data', str(self.data)])
        _, out = _quiet(golden.main, ['verify', '--data', str(self.data)])

        self.assertIn('OK: 4 clips', out)


class FreezeVerifyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        write_clip(self.data / 'clips' / 'a.mp4', 60)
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


class ClipSecondsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_the_length_is_frames_over_fps_unrounded(self):
        self.assertEqual(golden.clip_seconds(write_clip(self.root / 'a.mp4', 10)), 10.0)
        self.assertAlmostEqual(golden.clip_seconds(write_clip(self.root / 'b.mp4', 10 / 3, fps=3)), 10 / 3, places=6)

    def test_a_file_that_is_not_a_video_or_is_missing_has_no_length(self):
        self.assertIsNone(golden.clip_seconds(_write(self.root / 'a.mp4', 'text')))
        self.assertIsNone(golden.clip_seconds(self.root / 'none.mp4'))

    def test_unusable_container_values_give_none_and_the_capture_is_released(self):
        nan, inf = float('nan'), float('inf')
        for frames, fps in ((0, 30), (-1, 30), (nan, 30), (inf, 30), (300, 0), (300, -1), (300, nan), (300, inf)):
            with self.subTest(frames=frames, fps=fps):
                capture = mock.Mock()
                capture.isOpened.return_value = True
                capture.get.side_effect = {cv2.CAP_PROP_FRAME_COUNT: frames, cv2.CAP_PROP_FPS: fps}.get
                with mock.patch('cv2.VideoCapture', return_value=capture):
                    self.assertIsNone(golden.clip_seconds(self.root / 'a.mp4'))
                capture.release.assert_called_once_with()

    def test_a_capture_that_did_not_open_is_released(self):
        capture = mock.Mock()
        capture.isOpened.return_value = False
        with mock.patch('cv2.VideoCapture', return_value=capture):
            self.assertIsNone(golden.clip_seconds(self.root / 'a.mp4'))
        capture.release.assert_called_once_with()

    def test_without_opencv_it_says_opencv_is_needed(self):
        with mock.patch.dict(sys.modules, {'cv2': None}), self.assertRaises(SystemExit) as cm:
            golden.clip_seconds(self.root / 'a.mp4')
        self.assertIn('OpenCV is needed to read clip lengths', str(cm.exception))


class EventInsideClipTests(unittest.TestCase):
    """draft, freeze and verify refuse an event that is not inside its clip."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data = self.root / 'set'
        self.lock = self.data / 'manifest.lock.json'

    def tearDown(self):
        self._tmp.cleanup()

    def _set(self, *events, label='collision'):
        """A manifest with one 10 s clip per event time, named secret0, secret1..."""
        body = ''
        for index, event in enumerate(events):
            write_clip(self.data / 'clips' / f'secret{index}.mp4', 10)
            body += f'secret{index},clips/secret{index}.mp4,own,{label},{event},yes,\n'
        _write(self.data / 'manifest.csv', HEADER + body)

    def _old_lock(self) -> bytes:
        """The lock an older freeze wrote, which never looked at the events."""
        clips = {row['clip_id']: hashlib.sha256(row['path'].read_bytes()).hexdigest()
                 for row in golden.read_manifest(self.data)}
        manifest = hashlib.sha256((self.data / 'manifest.csv').read_bytes()).hexdigest()
        _write(self.lock, json.dumps({'manifest_sha256': manifest, 'frozen_at': '2026-12-01T00:00:00+00:00',
                                      'clips': clips}))
        return self.lock.read_bytes()

    def _refused(self, fn, *args, **kwargs) -> str:
        with self.assertRaises(SystemExit) as cm:
            _quiet(fn, *args, **kwargs)
        message = str(cm.exception)
        self.assertNotIn('secret', message)
        self.assertNotIn('.mp4', message)
        self.assertNotIn(self.root.name, message)
        return message

    def test_freeze_counts_and_lists_events_after_the_clip_ends(self):
        self._set(5, 17, 36)

        message = self._refused(golden.main, ['freeze', '--data', str(self.data)])

        self.assertEqual(message.splitlines(), [
            '2 of 3 labelled events are wrong: 2 after the clip ends.',
            'An event time may have been counted from a longer original video.',
            '  row 3: event at 17.0 s, clip is 10.0 s long',
            '  row 4: event at 36.0 s, clip is 10.0 s long'])
        self.assertFalse(self.lock.exists())

    def test_a_forced_freeze_that_is_refused_keeps_the_existing_lock(self):
        self._set(5, 17)
        _write(self.lock, 'the old lock')
        self._refused(golden.freeze, self.data, force=True)
        self.assertEqual(self.lock.read_text(encoding='utf-8'), 'the old lock')

    def test_the_edges_of_the_clip(self):
        self._set(0, 9.9)
        _quiet(golden.freeze, self.data)
        self.assertTrue(self.lock.exists())
        self.lock.unlink()

        for event, reason in ((-1, 'before it starts or not a finite number'),
                              ('nan', 'before it starts or not a finite number'),
                              ('inf', 'before it starts or not a finite number'),
                              (10, 'after the clip ends'), (10.5, 'after the clip ends')):
            with self.subTest(event=event):
                self._set(event)
                message = self._refused(golden.freeze, self.data)
                self.assertIn(f'1 of 1 labelled events are wrong: 1 {reason}.', message)
                self.assertIn(f'row 2: event at {float(event)} s, clip is 10.0 s long', message)
                self.assertFalse(self.lock.exists())

    def test_every_event_label_is_checked(self):
        for label in golden.EVENT_LABELS:
            with self.subTest(label=label):
                self._set(12, label=label)
                self.assertIn('1 of 1', self._refused(golden.freeze, self.data))

    def test_an_event_at_zero_is_an_event_as_text_and_as_a_number(self):
        path = _write(self.root / 'secret.mp4', 'not a video')
        for zero in ('0', 0.0):
            with self.subTest(zero=zero):
                rows = [{'label': 'collision', 'event_seconds': zero, 'path': path}]
                self.assertIn('1 of 1', self._refused(golden._check_events, rows))

    def test_a_clip_whose_length_cannot_be_read_is_refused_and_counted_once(self):
        self._set(5, 17, -1)
        for name in ('secret0.mp4', 'secret2.mp4'):
            _write(self.data / 'clips' / name, 'not a video')
        message = self._refused(golden.freeze, self.data)
        self.assertIn('3 of 3 labelled events are wrong: 1 after the clip ends, 2 length could not be read.', message)
        self.assertIn('  row 2: clip length could not be read\n', message)

    def test_clips_without_an_event_are_never_opened(self):
        _write(self.data / 'o.mp4', 'not a video')
        _write(self.data / 'manifest.csv', HEADER + 'o,o.mp4,own,ordinary,,yes,\n')
        with mock.patch.object(golden, 'clip_seconds') as clip_seconds:
            _quiet(golden.freeze, self.data)
            golden.verify(self.data)
        clip_seconds.assert_not_called()

    def test_a_long_list_is_cut_to_ten_rows(self):
        self._set(*[20] * 12)
        lines = self._refused(golden.freeze, self.data).splitlines()
        self.assertTrue(lines[0].startswith('12 of 12 '))
        self.assertEqual([line.split(':')[0] for line in lines[2:-1]], [f'  row {n}' for n in range(2, 12)])
        self.assertEqual(lines[-1], '  and 2 more')

    def test_exactly_ten_wrong_rows_are_all_listed(self):
        self._set(*[20] * 10)
        lines = self._refused(golden.freeze, self.data).splitlines()
        self.assertEqual(lines[-1], '  row 11: event at 20.0 s, clip is 10.0 s long')

    def test_verify_refuses_an_old_lock_with_an_event_outside_its_clip(self):
        self._set(5, 25)
        before = self._old_lock()
        message = self._refused(golden.main, ['verify', '--data', str(self.data)])
        self.assertIn('1 of 2 labelled events are wrong: 1 after the clip ends.', message)
        self.assertIn('Correct manifest.csv, then run freeze --force.', message)
        self.assertEqual(self.lock.read_bytes(), before)

    def test_verify_passes_an_old_lock_whose_events_are_inside(self):
        self._set(0, 5)
        before = self._old_lock()
        _, out = _quiet(golden.main, ['verify', '--data', str(self.data)])
        self.assertIn('OK: 2 clips', out)
        self.assertEqual(self.lock.read_bytes(), before)

    def test_a_changed_unreadable_clip_is_reported_only_as_changed(self):
        self._set(5)
        self._old_lock()
        _write(self.data / 'clips' / 'secret0.mp4', 'not a video')
        with self.assertRaises(SystemExit) as cm:
            golden.verify(self.data)
        self.assertIn('clip secret0 changed since freeze', str(cm.exception))
        self.assertNotIn('labelled events', str(cm.exception))

    def _late_label(self) -> list[str]:
        """draft arguments whose one moment label is at 22.9 s of a 10 s video."""
        write_clip(self.root / 'videos' / 'secret.mp4', 10)
        labels = _write(self.root / 'labels.csv', 'video_id,t_seconds,verdict\nsecret,22.9,incident\n')
        return ['draft', '--data', str(self.data), '--videos', str(self.root / 'videos'),
                '--moment-labels', str(labels)]

    def test_draft_refuses_a_late_moment_label_before_the_analyzer_runs(self):
        adir = self.root / 'fake'
        _write(adir / 'analyze.py', FAKE_SUGGEST)
        _write(adir / 'modes.json', '{}')

        message = self._refused(golden.main, self._late_label() + ['--suggest', '--analyzer', str(adir)])

        self.assertIn('1 of 1 labelled events are wrong: 1 after the clip ends.', message)
        self.assertIn('row 2: event at 22.9 s, clip is 10.0 s long', message)
        self.assertFalse((adir / 'calls.log').exists())
        self.assertFalse(self.data.exists())

    def test_a_forced_draft_that_is_refused_keeps_the_existing_manifest(self):
        manifest = _write(self.data / 'manifest.csv', 'the old manifest')
        self._refused(golden.main, self._late_label() + ['--force'])
        self.assertEqual(manifest.read_text(encoding='utf-8'), 'the old manifest')


LABELS_HEADER = 'file,kind,event_seconds,source\n'


def _labels(tmp, body):
    path = Path(tmp) / 'labels.csv'
    path.write_text(LABELS_HEADER + body, encoding='utf-8')
    return path


def _run(args):
    """Run main(args); return (exit code, stderr text)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        try:
            golden.main(args)
        except SystemExit as exc:
            return exc.code, err.getvalue()
    return None, err.getvalue()


def _moment(t):
    return {'t_seconds': t, 'score': 0.9}


class RefusalTests(unittest.TestCase):
    def test_nexar_train_is_refused_by_both_subcommands(self):
        with tempfile.TemporaryDirectory() as tmp:
            labels = _labels(tmp, 'ok.mp4,ordinary,,own\nclip01.mp4,crash,5.0,Nexar-Train\n')
            for args in (['score', '--labels', str(labels), '--cache', tmp],
                         ['measure', '--labels', str(labels), '--videos', tmp, '--cache', tmp]):
                code, err = _run(args)
                self.assertEqual(code, 2)
                self.assertIn('Nexar train clips cannot be used: BADAS was trained on them (clip01.mp4)', err)

    def test_other_nexar_sources_and_own_train_footage_are_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = golden.read_labels(_labels(tmp, 'a.mp4,crash,5,nexar-test\nb.mp4,ordinary,,own train drive\n'))
        self.assertEqual([r['file'] for r in rows], ['a.mp4', 'b.mp4'])

    def test_an_event_row_without_a_time_is_refused_naming_the_file(self):
        for kind in ('crash', 'near_miss'):
            with tempfile.TemporaryDirectory() as tmp:
                labels = _labels(tmp, f'clip07.mp4,{kind},,own\n')
                code, err = _run(['score', '--labels', str(labels), '--cache', tmp])
            self.assertEqual(code, 2)
            self.assertIn('clip07.mp4', err)


class SummariseTests(unittest.TestCase):
    ROWS = [
        {'file': 'hit.mp4', 'kind': 'crash', 'event_seconds': 20.0},
        {'file': 'miss.mp4', 'kind': 'crash', 'event_seconds': 30.0},
        {'file': 'maybe.mp4', 'kind': 'near_miss', 'event_seconds': 10.0},
        {'file': 'drive.mp4', 'kind': 'ordinary', 'event_seconds': None},
    ]

    def _results(self, version='detect-4.6'):
        def record(moments, possible, seconds):
            return {'analyzer_version': version, 'moments': moments, 'possible': possible,
                    'duration_seconds': seconds}
        return {
            'hit.mp4': record([_moment(20.6)], [], 60),
            'miss.mp4': record([], [], 60),
            'maybe.mp4': record([], [_moment(10.2)], 60),
            'drive.mp4': record([_moment(100), _moment(900)], [_moment(5)], 1800),
        }

    def test_recall_and_false_moments_on_hand_built_results(self):
        summary = golden.summarise(self.ROWS, self._results(), 1.0)
        self.assertEqual(list(summary), ['detect-4.6'])
        s = summary['detect-4.6']
        self.assertEqual((s['clips'], s['events']), (4, 3))
        self.assertAlmostEqual(s['recall_moment'], 1 / 3)
        self.assertAlmostEqual(s['recall_moment_or_possible'], 2 / 3)
        hours = (60 + 60 + 60 + 1800) / 3600
        self.assertAlmostEqual(s['false_moments_per_hour'], 2 / hours)
        self.assertAlmostEqual(s['possible_per_hour_ordinary'], 1 / 0.5)

    def test_a_moment_outside_the_window_of_its_own_event_is_false(self):
        results = self._results()
        results['hit.mp4']['moments'].append(_moment(25.0))
        s = golden.summarise(self.ROWS, results, 1.0)['detect-4.6']
        self.assertEqual(s['false_moments'], 3)

    def test_grouped_by_analyzer_version(self):
        results = {name: {'detect-4.6': rec, 'detect-4.7': {**rec, 'analyzer_version': 'detect-4.7', 'moments': []}}
                   for name, rec in self._results().items()}
        summary = golden.summarise(self.ROWS, results, 1.0)
        self.assertEqual(sorted(summary), ['detect-4.6', 'detect-4.7'])
        self.assertEqual(summary['detect-4.7']['false_moments'], 0)

    def test_no_ordinary_clips_reports_none_not_an_error(self):
        rows = self.ROWS[:2]
        s = golden.summarise(rows, self._results(), 1.0)['detect-4.6']
        self.assertIsNone(s['possible_per_hour_ordinary'])
        self.assertAlmostEqual(s['recall_moment'], 0.5)

    def test_no_events_and_no_hours_report_none(self):
        rows = [self.ROWS[3]]
        results = {'drive.mp4': {'analyzer_version': 'v', 'moments': [], 'possible': [], 'duration_seconds': 0}}
        s = golden.summarise(rows, results, 1.0)['v']
        self.assertIsNone(s['recall_moment'])
        self.assertIsNone(s['recall_moment_or_possible'])
        self.assertIsNone(s['false_moments_per_hour'])


class ScoreCommandTests(unittest.TestCase):
    def test_score_reads_the_cache_and_writes_results_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            labels = _labels(tmp, 'a.mp4,crash,20,own\nb.mp4,ordinary,,own\n')
            cache = Path(tmp) / 'cache'
            (cache / 'detect-4.6').mkdir(parents=True)
            for name, moments in (('a.mp4', [_moment(20.3)]), ('b.mp4', [])):
                record = {'analyzer_version': 'detect-4.6', 'moments': moments, 'possible': [],
                          'duration_seconds': 1800}
                (cache / 'detect-4.6' / f'{name}.json').write_text(json.dumps(record), encoding='utf-8')
            code, _ = _run(['score', '--labels', str(labels), '--cache', str(cache)])
            results = json.loads((cache / 'golden-results.json').read_text(encoding='utf-8'))
        self.assertIsNone(code)
        self.assertEqual(results['detect-4.6']['recall_moment'], 1.0)
        self.assertEqual(results['detect-4.6']['false_moments_per_hour'], 0.0)


class ResultParsingTests(unittest.TestCase):
    def test_reads_the_last_result_line_and_keeps_only_what_scoring_needs(self):
        out = '\n'.join([
            json.dumps({'type': 'progress', 'stage': 'analyzing', 'progress': 45}),
            json.dumps({'type': 'result', 'metadata': {'analyzer_version': 'detect-4.6', 'duration_seconds': 12.5},
                        'private': {'moments': {'moments': [{'t_seconds': 3.0, 'score': 0.8, 'audio': {}}],
                                                'possible': []}}}),
        ])
        record = golden.to_record(golden.parse_result(out))
        self.assertEqual(record, {'analyzer_version': 'detect-4.6', 'duration_seconds': 12.5,
                                  'moments': [{'t_seconds': 3.0, 'score': 0.8}], 'possible': []})

    def test_older_results_with_missing_fields_still_parse(self):
        record = golden.to_record({'type': 'result', 'metadata': {}, 'private': {'moments': {'available': False}}})
        self.assertEqual((record['moments'], record['possible'], record['duration_seconds']), ([], [], 0.0))

    def test_no_result_line_raises(self):
        with self.assertRaises(ValueError):
            golden.parse_result('{"type": "progress"}\n')


# A fake analyze.py: what it answers for a clip is set per clip stem in modes.json.
FAKE_SUGGEST = r'''
import json, sys
from pathlib import Path

here = Path(__file__).parent
clip = Path(sys.argv[1])
with open(here / 'calls.log', 'a') as log:
    log.write(clip.name + '\n')
mode = json.loads((here / 'modes.json').read_text()).get(clip.stem, 'full')
if mode == 'fail':
    sys.stderr.write('Traceback\nboom\n')
    sys.exit(3)
metadata = {'analyzer_version': 'detect-9', 'classification': {'looks_like_dashcam': mode != 'notdashcam'}}
private = {}
if mode in ('full', 'notdashcam'):
    private['moments'] = {'available': True,
                          'moments': [{'t_seconds': 41.53, 'score': 0.821}],
                          'possible': [{'t_seconds': 12.0, 'score': 0.4}]}
elif mode == 'empty':
    private['moments'] = {'available': True, 'moments': [], 'possible': []}
elif mode == 'unavailable':
    private['moments'] = {'available': False}
print('log line, not json')
print(json.dumps({'type': 'result', 'metadata': metadata, 'private': private}))
'''


class SuggestTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.videos = self.root / 'videos'
        self.data = self.root / 'set'
        self.adir = self.root / 'fake'
        _write(self.adir / 'analyze.py', FAKE_SUGGEST)
        self.modes = {}
        for name in ('a', 'b'):
            _write(self.videos / f'{name}.mp4', f'clip {name}')

    def tearDown(self):
        self._tmp.cleanup()

    def _draft(self, **kwargs):
        _write(self.adir / 'modes.json', json.dumps(self.modes))
        kwargs.setdefault('force', True)
        rows, out = _quiet(golden.draft, self.data, self.videos, suggest=True, adir=self.adir, **kwargs)
        return rows, out

    def _calls(self) -> list[str]:
        log = self.adir / 'calls.log'
        return log.read_text().split() if log.exists() else []

    def test_suggestions_land_in_notes_only(self):
        rows, _ = self._draft()

        written = _rows(self.data / 'manifest.csv')
        self.assertEqual(rows[0]['notes'], written[0]['notes'])
        self.assertEqual(written[0]['notes'],
                         'suggested: moments 41.5 s (0.82); possible 12.0 s (0.40); dashcam guess yes')
        self.assertEqual({(r['label'], r['event_seconds'], r['dashcam']) for r in written}, {('', '', '')})

    def test_a_clip_the_classifier_rejects_says_dashcam_guess_no(self):
        self.modes = {'a': 'notdashcam'}
        rows, _ = self._draft()
        self.assertTrue(rows[0]['notes'].endswith('dashcam guess no'))

    def test_missing_empty_and_failed_results_are_said_plainly(self):
        _write(self.videos / 'c.mp4', 'clip c')
        _write(self.videos / 'd.mp4', 'clip d')
        self.modes = {'a': 'nomoments', 'b': 'empty', 'c': 'fail', 'd': 'unavailable'}
        rows, out = self._draft()

        notes = {r['clip_id']: r['notes'] for r in rows}
        self.assertEqual(notes['a'], 'suggested: moments unavailable')
        self.assertEqual(notes['b'], 'suggested: no moments')
        self.assertEqual(notes['c'], 'suggested: analyzer failed: exit code 3: boom')
        self.assertEqual(notes['d'], 'suggested: moments unavailable')
        self.assertEqual(self._calls(), ['a.mp4', 'b.mp4', 'c.mp4', 'd.mp4'])

    def test_a_failure_does_not_stop_the_next_video(self):
        self.modes = {'a': 'fail'}
        rows, _ = self._draft()
        self.assertTrue(rows[0]['notes'].startswith('suggested: analyzer failed: exit code 3'))
        self.assertTrue(rows[1]['notes'].startswith('suggested: moments 41.5 s'))

    def test_moment_label_notes_are_kept(self):
        labels = _write(self.root / 'labels.csv',
                        'video_id,analyzer_version,t_seconds,listed_as,score,verdict,audio_rise_db,'
                        'audio_strength,jolt_z,jolt_strength,labelled_at\n'
                        'a,detect-4.6,22.9,likely,0.9,incident,,,,,2026-12-01T00:00:00+00:00\n'
                        'a,detect-4.6,12.0,possible,0.5,incident,,,,,2026-12-01T00:00:00+00:00\n')
        rows, _ = self._draft(moment_labels=labels)

        self.assertTrue(rows[0]['notes'].startswith('incident moment labels at 12.0, 22.9 s; suggested: moments'))
        self.assertTrue(rows[1]['notes'].startswith('suggested: '))

    def test_redrafting_reuses_the_cache_and_reruns_only_a_changed_file(self):
        first, _ = self._draft()
        self.assertEqual(self._calls(), ['a.mp4', 'b.mp4'])
        self.assertTrue((self.data / 'suggested').is_dir())
        self.assertEqual(len(list((self.data / 'suggested').glob('*.json'))), 2)

        again, _ = self._draft()
        self.assertEqual(self._calls(), ['a.mp4', 'b.mp4'])
        self.assertEqual([r['notes'] for r in again], [r['notes'] for r in first])

        _write(self.videos / 'b.mp4', 'clip b, edited')
        self._draft()
        self.assertEqual(self._calls(), ['a.mp4', 'b.mp4', 'b.mp4'])

    def test_a_failed_run_is_retried_next_time(self):
        self.modes = {'a': 'fail'}
        self._draft()
        self.modes = {}
        rows, _ = self._draft()
        self.assertTrue(rows[0]['notes'].startswith('suggested: moments'))
        self.assertEqual(self._calls(), ['a.mp4', 'b.mp4', 'a.mp4'])

    def test_without_suggest_no_analyzer_runs_and_notes_stay_empty(self):
        _write(self.adir / 'modes.json', '{}')
        rows, out = _quiet(golden.draft, self.data, self.videos, adir=self.adir)
        self.assertEqual(self._calls(), [])
        self.assertEqual({r['notes'] for r in rows}, {''})
        self.assertNotIn('Next:', out)
        self.assertFalse((self.data / 'suggested').exists())

    def test_the_summary_counts_unfilled_rows_and_names_the_next_step(self):
        _, out = self._draft()
        self.assertIn('2 rows still need label, event_seconds and dashcam', out)
        self.assertIn('then run freeze', out)

    def test_an_unconfirmed_suggested_row_cannot_be_frozen(self):
        self._draft()
        with self.assertRaises(SystemExit) as cm:
            golden.freeze(self.data)
        self.assertIn('unknown label', str(cm.exception))
        self.assertIn('row 2', str(cm.exception))

    def test_the_command_line_passes_the_flags_through(self):
        _write(self.adir / 'modes.json', '{}')
        _quiet(golden.main, ['draft', '--data', str(self.data), '--videos', str(self.videos), '--suggest',
                             '--analyzer', str(self.adir), '--python', sys.executable])
        self.assertTrue(_rows(self.data / 'manifest.csv')[0]['notes'].startswith('suggested: moments'))


if __name__ == '__main__':
    unittest.main()
