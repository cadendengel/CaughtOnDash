"""Tests for `golden.py score` on the frozen set (eval/golden.py score_set).

Everything runs on hand-built manifests, locks and measured records in
temporary folders: clips with an event are small made-up videos (their length
is read), the analyzer never runs, and the real eval/RESULTS.md is never
written (every call passes results= a temp file).
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from clip_making import write_clip

ANALYZER = Path(__file__).parent
_spec = importlib.util.spec_from_file_location('golden', ANALYZER / 'eval' / 'golden.py')
golden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(golden)

HEADER = 'clip_id,path,source,label,event_seconds,dashcam,notes\n'


def _quiet(fn, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = fn(*args, **kwargs)
    return result, out.getvalue()


def _moment(t, score=0.5):
    return {'t_seconds': t, 'score': score}


class GoldenSet:
    """A frozen set in a temporary folder, with helpers to write records."""

    def __init__(self, root: Path, rows: list[tuple]):
        # rows: (clip_id, source, label, event_seconds or '', 'yes'|'no')
        self.data = root / 'golden'
        clips = self.data / 'clips'
        clips.mkdir(parents=True)
        lines = []
        for clip_id, source, label, event, dashcam in rows:
            if event:
                write_clip(clips / f'{clip_id}.mp4', 60)
            else:
                (clips / f'{clip_id}.mp4').write_bytes(f'fake video {clip_id}'.encode())
            lines.append(f'{clip_id},clips/{clip_id}.mp4,{source},{label},{event},{dashcam},\n')
        (self.data / 'manifest.csv').write_text(HEADER + ''.join(lines), encoding='utf-8')
        self.lock, _ = _quiet(golden.freeze, self.data)

    def record(self, version, clip_id, full=(), possible=(), duration=1800.0, available=True,
               sha=None, **extra):
        folder = self.data / 'measured' / version
        folder.mkdir(parents=True, exist_ok=True)
        moments = ({'moments': list(full), 'possible': list(possible)} if available
                   else {'available': False})
        record = {'clip_id': clip_id, 'analyzer_version': version, 'duration_seconds': duration,
                  'looks_like_dashcam': True, 'no_detect': False, 'moments': moments,
                  'clip_sha256': sha if sha is not None else self.lock['clips'].get(clip_id, 'x' * 64)}
        record.update(extra)
        (folder / f'{clip_id}.json').write_text(json.dumps(record), encoding='utf-8')


class ScoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.results = self.root / 'RESULTS.md'

    def tearDown(self):
        self._tmp.cleanup()

    def make(self, rows):
        self.set = GoldenSet(self.root, rows)
        return self.set

    def score(self, window=1.0):
        result, _ = _quiet(golden.score_set, self.set.data, window, self.results)
        return result

    def section(self) -> str:
        text = self.results.read_bytes().decode('utf-8')
        return text[text.index(golden.START):text.index(golden.END) + len(golden.END)]

    def data_rows(self) -> list[str]:
        return [line for line in self.section().splitlines()
                if line.startswith('| ') and not line.startswith('| version') and not line.startswith('| source')
                and not line.startswith(('| own', '| badas-dca', '| nexar-negative'))]


class MetricTests(ScoreTestCase):
    def test_a_hit_at_exactly_one_second_and_a_miss_at_1_01_lowering_precision(self):
        self.make([('c1', 'own', 'collision', '22.9', 'yes')])
        self.set.record('v-hit', 'c1', full=[_moment(23.9)])
        self.set.record('v-lower', 'c1', full=[_moment(21.9)])
        self.set.record('v-miss', 'c1', full=[_moment(23.91)])
        self.set.record('v-both', 'c1', full=[_moment(23.9), _moment(23.91)])
        versions = self.score()['versions']

        for version in ('v-hit', 'v-lower'):
            self.assertEqual(versions[version]['recall_collision'], {'hits': 1, 'clips': 1, 'rate': 1.0})
            self.assertEqual(versions[version]['precision']['rate'], 1.0)
        self.assertEqual(versions['v-miss']['recall_collision'], {'hits': 0, 'clips': 1, 'rate': 0.0})
        self.assertEqual(versions['v-miss']['precision'], {'near': 0, 'full_moments': 1, 'rate': 0.0})
        self.assertEqual(versions['v-both']['precision'], {'near': 1, 'full_moments': 2, 'rate': 0.5})

    def test_recall_on_collisions_all_events_and_moment_or_possible(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'),
                   ('c2', 'own', 'collision', '10', 'yes'),
                   ('n1', 'own', 'near_miss', '5', 'yes'),
                   ('h1', 'badas-dca', 'hard_brake', '7', 'no'),
                   ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10.4)])
        self.set.record('v', 'c2', possible=[_moment(9.5)])          # possible only
        self.set.record('v', 'n1', full=[_moment(5.2)])
        self.set.record('v', 'h1', full=[_moment(20.0)])              # far from its event
        self.set.record('v', 'o1', full=[_moment(3.0)])
        s = self.score()['versions']['v']

        self.assertEqual(s['recall_collision'], {'hits': 1, 'clips': 2, 'rate': 0.5})
        self.assertEqual(s['recall_events'], {'hits': 2, 'clips': 4, 'rate': 0.5})
        self.assertEqual(s['recall_any'], {'hits': 3, 'clips': 4, 'rate': 0.75})
        # 2 of the 4 full moments are near their clip's event (the ordinary one never is).
        self.assertEqual(s['precision'], {'near': 2, 'full_moments': 4, 'rate': 0.5})

    def test_false_moments_per_hour_of_ordinary_driving_and_not_dashcam_apart(self):
        self.make([('o1', 'own', 'ordinary', '', 'yes'),
                   ('o2', 'nexar-negative', 'ordinary', '', 'yes'),
                   ('o3', 'own', 'ordinary', '', 'no')])
        self.set.record('v', 'o1', full=[_moment(1), _moment(2)], duration=3600)
        self.set.record('v', 'o2', full=[_moment(3)], duration=3600)
        self.set.record('v', 'o3', full=[_moment(1)] * 4, duration=1800)
        s = self.score()['versions']['v']

        # 3 full moments over 2 h of ordinary dashcam driving.
        self.assertEqual(s['fph_ordinary'], {'full_moments': 3, 'hours': 2.0, 'rate': 1.5})
        # The not-dashcam clip's 4 moments in 0.5 h stay in their own column.
        self.assertEqual(s['fph_not_dashcam'], {'full_moments': 4, 'hours': 0.5, 'rate': 8.0})
        row = self.data_rows()[0].split(' | ')
        self.assertEqual(row[6:8], ['1.50', '8.00'])

    def test_two_half_hour_ordinary_clips_with_three_moments_are_three_per_hour(self):
        # The card's AC-3 example: 2 x 1800 s is one hour, so 3 moments make 3.00/h.
        self.make([('o1', 'own', 'ordinary', '', 'yes'), ('o2', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'o1', full=[_moment(1), _moment(2)], duration=1800)
        self.set.record('v', 'o2', full=[_moment(3)], duration=1800)
        self.assertEqual(self.score()['versions']['v']['fph_ordinary']['rate'], 3.0)

    def test_clip_auc_of_peak_scores_and_median_offset_of_hits(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'),
                   ('c2', 'own', 'collision', '10', 'yes'),
                   ('n1', 'own', 'near_miss', '10', 'yes'),
                   ('h1', 'own', 'hard_brake', '10', 'yes'),
                   ('o1', 'own', 'ordinary', '', 'yes'),
                   ('o2', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10.2, 0.9), _moment(10.9, 0.3)])  # strongest near: +0.2
        self.set.record('v', 'c2', full=[_moment(9.5, 0.8)])                         # -0.5
        self.set.record('v', 'n1', full=[_moment(10.6, 0.7)])                        # +0.6
        self.set.record('v', 'h1', full=[_moment(11.0, 0.95)])                       # +1.0
        self.set.record('v', 'o1', possible=[_moment(4, 0.6)])
        self.set.record('v', 'o2')                                                   # no moments: peak 0
        s = self.score()['versions']['v']

        self.assertEqual(s['clip_auc'], 1.0)
        self.assertEqual(sorted(s['hit_offsets']), [-0.5, 0.2, 0.6, 1.0])
        self.assertAlmostEqual(s['median_offset'], 0.4)  # true median of an even count
        row = self.data_rows()[0].split(' | ')
        self.assertEqual(row[8:10], ['1.000', '+0.40s'])

    def test_clip_auc_uses_possible_scores_and_ties_count_half(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'), ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', possible=[_moment(50, 0.4)])
        self.set.record('v', 'o1', full=[_moment(4, 0.4)])
        self.assertEqual(self.score()['versions']['v']['clip_auc'], 0.5)

    def test_a_moment_without_a_time_or_score_is_counted_but_never_a_hit(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.set.record('v', 'c1', full=[{'t_seconds': None, 'score': None}, {}])
        s = self.score()['versions']['v']
        self.assertEqual(s['recall_collision']['hits'], 0)
        self.assertEqual(s['precision'], {'near': 0, 'full_moments': 2, 'rate': 0.0})


class CoverageTests(ScoreTestCase):
    def test_two_versions_one_row_each_in_name_order_with_their_own_coverage(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'), ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('fake-2', 'c1', full=[_moment(10)])
        self.set.record('fake-1', 'c1', full=[_moment(10)])
        self.set.record('fake-1', 'o1')
        self.score()

        rows = self.data_rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith('| fake-1 | measured 2/2 |'), rows[0])
        self.assertTrue(rows[1].startswith('| fake-2 | measured 1/2 (partial) |'), rows[1])

    def test_partial_coverage(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'), ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)])
        s = self.score()['versions']['v']
        self.assertEqual((s['measured'], s['total'], s['partial']), (1, 2, True))
        self.assertIn('measured 1/2 (partial)', self.section())

    def test_stale_records_are_skipped_and_counted(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'), ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)], sha='0' * 64)       # clip changed since measured
        self.set.record('v', 'gone', full=[_moment(10)])                   # not in the manifest
        self.set.record('v', 'o1', full=[_moment(1)])
        folder = self.set.data / 'measured' / 'v'
        (folder / 'broken.json').write_text('{not json', encoding='utf-8')
        (folder / 'failed.json').write_text(json.dumps({'c1': 'exit 1'}), encoding='utf-8')
        s = self.score()['versions']['v']

        self.assertEqual(s['stale'], 3)
        self.assertEqual(sorted(s['stale_clip_ids']), ['broken', 'c1', 'gone'])
        self.assertEqual(s['measured'], 1)
        self.assertEqual(s['recall_collision']['clips'], 0)
        row = self.data_rows()[0].split(' | ')
        self.assertEqual(row[-1], '3 |')

    def test_unavailable_moments_count_as_zero_moments(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'), ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', available=False)
        self.set.record('v', 'o1', full=[_moment(1)])
        s = self.score()['versions']['v']

        self.assertEqual(s['no_moments_data'], 1)
        self.assertEqual(s['measured'], 2)
        self.assertEqual(s['recall_collision'], {'hits': 0, 'clips': 1, 'rate': 0.0})
        self.assertEqual(s['precision']['full_moments'], 1)

    def test_a_missing_or_non_dict_moments_value_is_unavailable(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'), ('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', moments=None)
        self.set.record('v', 'o1', moments='oops')
        self.assertEqual(self.score()['versions']['v']['no_moments_data'], 2)

    def test_null_or_missing_duration_is_left_out_of_the_rate_and_counted(self):
        self.make([('o1', 'own', 'ordinary', '', 'yes'), ('o2', 'own', 'ordinary', '', 'yes'),
                   ('o3', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'o1', full=[_moment(1)], duration=3600)
        self.set.record('v', 'o2', full=[_moment(1)] * 5, duration=None)
        self.set.record('v', 'o3', full=[_moment(1)] * 5)
        record_path = self.set.data / 'measured' / 'v' / 'o3.json'
        record = json.loads(record_path.read_text(encoding='utf-8'))
        del record['duration_seconds']
        record_path.write_text(json.dumps(record), encoding='utf-8')
        s = self.score()['versions']['v']

        self.assertEqual(s['no_duration'], 2)
        self.assertEqual(s['fph_ordinary'], {'full_moments': 1, 'hours': 1.0, 'rate': 1.0})

    def test_older_records_with_null_fields_score_without_error(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)], analyzer_version=None, looks_like_dashcam=None,
                        no_detect=None)
        self.assertEqual(self.score()['versions']['v']['recall_collision']['hits'], 1)


class NotApplicableTests(ScoreTestCase):
    def test_zero_denominators_show_n_a_not_zero(self):
        # One ordinary clip with no duration and no moments: no collision, event,
        # ordinary hour, not-dashcam hour, full moment, AUC pair or hit.
        self.make([('o1', 'own', 'ordinary', '', 'yes')])
        self.set.record('v', 'o1', duration=None)
        s = self.score()['versions']['v']

        for key in ('recall_collision', 'recall_events', 'recall_any', 'precision', 'fph_ordinary',
                    'fph_not_dashcam'):
            self.assertIsNone(s[key]['rate'], key)
        self.assertIsNone(s['clip_auc'])
        self.assertIsNone(s['median_offset'])
        row = self.data_rows()[0].split(' | ')
        self.assertEqual(row[2:10], ['n/a'] * 8)

    def test_events_without_collisions_show_n_a_collision_recall(self):
        self.make([('n1', 'own', 'near_miss', '10', 'yes')])
        self.set.record('v', 'n1', full=[_moment(10)])
        s = self.score()['versions']['v']
        self.assertIsNone(s['recall_collision']['rate'])
        self.assertEqual(s['recall_events']['rate'], 1.0)
        row = self.data_rows()[0].split(' | ')
        self.assertEqual(row[2:4], ['n/a', '100.0% (1/1)'])


class ResultsFileTests(ScoreTestCase):
    BEFORE = '# Nexar\n\nSome hand-written numbers | 0.53 |\n\n'
    AFTER = '\n# Later section\n\nkept as is\n'

    def _scored_once(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)])

    def _check_outside_unchanged(self, newline: str):
        before = self.BEFORE.replace('\n', newline).encode()
        after = self.AFTER.replace('\n', newline).encode()
        start, end = golden.START.encode(), golden.END.encode()
        old = before + start + newline.encode() + b'old text' + newline.encode() + end + after
        self.results.write_bytes(old)
        self.score()
        new = self.results.read_bytes()
        self.assertTrue(new.startswith(before + start), new[:200])
        self.assertTrue(new.endswith(end + after))
        self.assertNotIn(b'old text', new)
        self.assertIn(golden.HELD_OUT.encode(), new)
        if newline == '\r\n':
            self.assertNotIn(b'\n', new.replace(b'\r\n', b''))
        else:
            self.assertNotIn(b'\r', new)
        return new

    def test_text_outside_the_markers_is_byte_identical_with_lf(self):
        self._scored_once()
        self._check_outside_unchanged('\n')

    def test_text_outside_the_markers_is_byte_identical_with_crlf(self):
        self._scored_once()
        self._check_outside_unchanged('\r\n')

    def test_scoring_twice_gives_the_same_file(self):
        self._scored_once()
        first = self._check_outside_unchanged('\n')
        self.score()
        self.assertEqual(self.results.read_bytes(), first)

    def test_a_file_without_markers_gets_one_section_appended(self):
        self._scored_once()
        original = b'# Nexar\r\n\r\nno trailing newline'
        self.results.write_bytes(original)
        self.score()
        new = self.results.read_bytes()
        self.assertTrue(new.startswith(original + b'\r\n'))
        text = new.decode()
        self.assertEqual(text.count(golden.START), 1)
        self.assertEqual(text.count(golden.END), 1)
        self.assertEqual(text.count('# Golden set results'), 1)
        self.assertTrue(text.endswith(golden.END + '\r\n'))
        self.score()
        self.assertEqual(self.results.read_bytes(), new)

    def test_a_missing_results_file_is_created_with_the_section(self):
        self._scored_once()
        self.score()
        self.assertIn('# Golden set results', self.section())

    def test_a_lone_or_misordered_marker_is_refused_and_the_file_kept(self):
        self._scored_once()
        for text in (f'a\n{golden.START}\nb\n', f'{golden.END}\nx\n{golden.START}\n'):
            self.results.write_bytes(text.encode('utf-8'))
            with self.assertRaises(SystemExit):
                self.score()
            self.assertEqual(self.results.read_bytes().decode('utf-8'), text)

    def test_the_section_holds_no_clip_id_path_or_event_time(self):
        self.make([('clipalpha', 'own', 'collision', '22.37', 'yes'),
                   ('clipbravo', 'own', 'near_miss', '13.71', 'no'),
                   ('nexar-04242', 'nexar-negative', 'ordinary', '', 'yes'),
                   ('nexar-train-04242', 'nexar-train', 'collision', '12.25', 'yes')])
        self.set.record('v', 'clipalpha', full=[_moment(22.47)])
        self.set.record('v', 'clipbravo', full=[_moment(40.0)], duration=None)
        self.set.record('v', 'nexar-04242', full=[_moment(1.0)], sha='0' * 64)
        self.set.record('v', 'nexar-train-04242', full=[_moment(12.25)])
        self.score()
        section = self.section()

        for secret in ('clipalpha', 'clipbravo', 'nexar-04242', '04242', 'clips/', '.mp4',
                       str(self.set.data), self.set.data.name + '/', '22.37', '13.71', '22.47', '40.0'):
            self.assertNotIn(secret, section)
        self.assertIn('| own | 1 | 1 | 0 | 0 | 2 |', section)
        self.assertIn('| nexar-negative | 0 | 0 | 0 | 1 | 1 |', section)
        self.assertIn('| nexar-train | 1 | 0 | 0 | 0 | 1 |', section)

    def test_the_section_states_the_lock_window_and_held_out_line(self):
        self._scored_once()
        self.score(window=0.5)
        section = self.section()
        self.assertIn(self.set.lock['manifest_sha256'][:12], section)
        self.assertNotIn(self.set.lock['manifest_sha256'][:13], section)
        self.assertIn(self.set.lock['frozen_at'], section)
        self.assertIn('+/-0.5 s', section)
        self.assertIn(golden.HELD_OUT, section)

    def test_score_json_has_the_full_numbers(self):
        self._scored_once()
        result = self.score()
        written = json.loads((self.set.data / 'score.json').read_text(encoding='utf-8'))
        self.assertEqual(written, json.loads(json.dumps(result)))
        self.assertEqual(written['manifest_sha256'], self.set.lock['manifest_sha256'])
        self.assertEqual(written['window_seconds'], 1.0)
        self.assertEqual(written['versions']['v']['recall_collision']['rate'], 1.0)


class SourceGroupTests(ScoreTestCase):
    ROWS = [('own-hit', 'own', 'collision', '10', 'yes'),
            ('own-ord', 'own', 'ordinary', '', 'yes'),
            ('nx-ord', 'nexar-train', 'ordinary', '', 'yes')]

    def _scored(self):
        self.make(self.ROWS)
        self.set.record('v', 'own-hit', full=[_moment(10)])
        self.set.record('v', 'own-ord', full=[_moment(3)], duration=3600)
        self.set.record('v', 'nx-ord', full=[_moment(1)] * 5, duration=3600)
        return self.score()

    def test_nexar_train_clips_stay_out_of_the_headline(self):
        v = self._scored()['versions']['v']
        self.assertEqual(v['fph_ordinary'], {'full_moments': 1, 'hours': 1.0, 'rate': 1.0})
        self.assertEqual((v['measured'], v['total']), (2, 2))

    def test_score_json_holds_every_group(self):
        result = self._scored()
        written = json.loads((self.set.data / 'score.json').read_text(encoding='utf-8'))
        groups = written['groups']['v']
        self.assertEqual(sorted(groups), ['nexar-train', 'own'])
        self.assertEqual(groups['nexar-train']['fph_ordinary']['rate'], 5.0)
        self.assertEqual(groups['own']['fph_ordinary']['rate'], 1.0)
        self.assertEqual(written, json.loads(json.dumps(result)))

    def test_by_source_table_marks_nexar_train_not_comparable(self):
        self._scored()
        section = self.section()
        lines = section.splitlines()
        self.assertIn('### By source', lines)
        self.assertTrue(any(l.startswith('| v | own |') for l in lines))
        self.assertTrue(any(l.startswith(
            '| v | nexar-train (not comparable: BADAS-Open and BADAS 3 were trained on it) |')
            for l in lines))
        self.assertIn('Nexar clips have no audio: their moments can only come from vision and jolt.', lines)
        row = next(l for l in lines if l.startswith('| v | own |')).split(' | ')
        self.assertEqual(row[-1], '1.00 |')

    def test_no_nexar_rows_means_no_audio_line_and_no_nexar_train_row(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)])
        result = self.score()
        section = self.section()
        self.assertNotIn('Nexar clips have no audio', section)
        self.assertNotIn('nexar-train', section)
        self.assertEqual(list(result['groups']['v']), ['own'])
        self.assertEqual(result['groups']['v']['own'], result['versions']['v'])
        self.assertNotIn('### By source', section)

    def test_by_source_table_shows_for_two_ordinary_sources(self):
        self.make([('c1', 'own', 'collision', '10', 'yes'),
                   ('o1', 'nexar-negative', 'ordinary', '', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)])
        self.set.record('v', 'o1')
        self.score()
        lines = self.section().splitlines()
        self.assertIn('### By source', lines)
        self.assertTrue(any(l.startswith('| v | own |') for l in lines))
        self.assertTrue(any(l.startswith('| v | nexar-negative |') for l in lines))
        self.assertNotIn('The table above leaves out nexar-train clips; they are scored here only.', lines)

    def test_empty_state_is_unchanged(self):
        self.assertEqual(golden.render_section(None, [], 1.0, {}),
                         golden.render_section(None, [], 1.0, {}, {}))
        self.assertNotIn('By source', '\n'.join(golden.render_section(None, [], 1.0, {})))


class RefusalTests(ScoreTestCase):
    def _assert_nothing_written(self):
        self.assertFalse((self.set.data / 'score.json').exists())
        self.assertEqual(self.results.read_bytes(), b'untouched\n')

    def test_an_unfrozen_set_is_refused_writing_nothing(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)])
        (self.set.data / 'manifest.lock.json').unlink()
        self.results.write_bytes(b'untouched\n')
        with self.assertRaises(SystemExit) as cm:
            self.score()
        self.assertIn('not frozen', str(cm.exception))
        self._assert_nothing_written()

    def test_a_clip_changed_after_freeze_is_refused_with_verifys_message(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.set.record('v', 'c1', full=[_moment(10)])
        (self.set.data / 'clips' / 'c1.mp4').write_bytes(b'edited')
        self.results.write_bytes(b'untouched\n')
        with self.assertRaises(SystemExit) as cm:
            self.score()
        self.assertIn('clip c1 changed since freeze', str(cm.exception))
        self._assert_nothing_written()

    def _old_set(self, event: str):
        """A 10 s collision clip under a lock written by hand, as an older
        freeze left it: freeze itself now refuses a late event."""
        self.make([('c1', 'own', 'ordinary', '', 'yes')])
        clip = write_clip(self.set.data / 'clips' / 'c1.mp4', 10)
        manifest = self.set.data / 'manifest.csv'
        manifest.write_text(HEADER + f'c1,clips/c1.mp4,own,collision,{event},yes,\n', encoding='utf-8')
        self.set.lock = {'manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(),
                         'frozen_at': '2026-12-01T00:00:00+00:00',
                         'clips': {'c1': hashlib.sha256(clip.read_bytes()).hexdigest()}}
        (self.set.data / 'manifest.lock.json').write_text(json.dumps(self.set.lock), encoding='utf-8')

    def test_an_old_lock_with_an_event_after_its_clip_is_refused_writing_nothing(self):
        self._old_set('25')
        self.set.record('v', 'c1', full=[_moment(5)])
        self.results.write_bytes(b'untouched\n')
        with self.assertRaises(SystemExit) as cm:
            self.score()
        self.assertIn('1 of 1 labelled events are wrong: 1 after the clip ends', str(cm.exception))
        self.assertIn('freeze --force', str(cm.exception))
        self._assert_nothing_written()

    def test_an_old_lock_with_its_event_inside_the_clip_scores(self):
        self._old_set('5')
        self.set.record('v', 'c1', full=[_moment(5)])
        self.assertEqual(self.score()['versions']['v']['recall_collision']['hits'], 1)

    def test_a_negative_window_is_refused(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self.results.write_bytes(b'untouched\n')
        with self.assertRaises(SystemExit):
            self.score(window=-1)
        self._assert_nothing_written()


class NothingMeasuredTests(ScoreTestCase):
    def _run_main(self):
        _quiet(golden.main, ['score', '--data', str(self.set.data), '--results', str(self.results)])

    def test_no_measured_folder_writes_the_empty_section_and_exits_0(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        self._run_main()  # returns normally: exit status 0
        section = self.section()
        self.assertIn('No analyzer version measured yet', section)
        self.assertIn(golden.HELD_OUT, section)
        self.assertIn(self.set.lock['manifest_sha256'][:12], section)
        written = json.loads((self.set.data / 'score.json').read_text(encoding='utf-8'))
        self.assertEqual(written['versions'], {})

    def test_an_empty_measured_folder_writes_the_empty_section(self):
        self.make([('c1', 'own', 'collision', '10', 'yes')])
        (self.set.data / 'measured').mkdir()
        (self.set.data / 'measured' / 'stray.txt').write_text('x', encoding='utf-8')
        self._run_main()
        self.assertIn('No analyzer version measured yet', self.section())


class CommandLineTests(unittest.TestCase):
    def test_results_defaults_to_the_analyzer_eval_results_file(self):
        self.assertEqual(golden.DEFAULT_RESULTS, (ANALYZER / 'eval' / 'RESULTS.md').resolve())

    def _committed_section_problems(self, text):
        """What is wrong with a committed RESULTS.md; empty when nothing is."""
        if text.count(golden.START) != 1 or text.count(golden.END) != 1:
            return ['not exactly one golden start and one end marker']
        start, end = text.index(golden.START), text.index(golden.END)
        if start > end:
            return ['the end marker comes before the start marker']
        section = text[start:end]
        problems = []
        if golden.HELD_OUT not in section:
            problems.append('no held-out warning')
        if not re.search(r'^Set: manifest `[0-9a-f]{12}`, frozen \S+, \d+ clips\.', section, re.M):
            problems.append('no frozen set')
        if re.search(r'\.(?:mp4|mov|mkv|avi|webm)\b', section, re.I):
            problems.append('a video name')
        # Any nexar- word but a source name (nexar-train, nexar-heldout) is a clip id.
        words = {word.rstrip('.-') for word in re.findall(r'nexar-[\w.-]+', section, re.I)}
        # An open drive's id is its file name, own-<digits>; the source name alone is fine.
        if words - set(golden.SOURCES) or re.search(r'\bown-\d', section, re.I):
            problems.append('a clip id')
        if re.search(r'https?:|\bwww\.|\b[\w-]+\.(?:com|org|net)\b', section, re.I):
            problems.append('a web address')
        if re.search(r'[A-Za-z]:[\\/]|(?:^|[\s`(])[~/][\w.-]*/', section, re.M):
            problems.append('a local path')
        return problems

    def _drafted_nexar_ids(self):
        """One clip id of every form golden.py drafts from Nexar, made by its own code."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ndir = Path(tmp.name)
        ids = []
        for split in ('train', 'test-private', 'test-public', 'heldout'):
            for label, clip in (('positive', '00001'), ('negative', '00002')):
                folder = ndir / split / label
                folder.mkdir(parents=True)
                (folder / 'metadata.csv').write_text(f'file_name,time_of_event\n{clip}.mp4,1.0\n',
                                                     encoding='utf-8')
                write_clip(folder / f'{clip}.mp4', 10)
            ids += [row['clip_id'] for row in _quiet(golden._nexar_split_rows, ndir, split, None)[0]]
        return ids + [row['clip_id'] for row in _quiet(golden._nexar_rows, ndir, None)[0]]

    def _drafted_own_ids(self):
        """The clip ids golden.py drafts from a folder of open drives, made by its own code."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in ('own-98.mp4', 'own-99.webm'):
            (Path(tmp.name) / name).write_bytes(b'')
        return [row['clip_id'] for row in golden._video_rows(Path(tmp.name))]

    def test_the_committed_results_file_counts_the_open_drives_by_source_and_sound(self):
        """The paragraph on the open drives is added by hand: `golden.py score` drops it."""
        text = (ANALYZER / 'eval' / 'RESULTS.md').read_bytes().decode('utf-8').replace('\r\n', '\n')
        section = text[text.index(golden.START):text.index(golden.END)]
        total = int(re.search(r'^\| own \|.*\| (\d+) \|$', section, re.M).group(1))
        self.assertGreaterEqual(total, 20)
        kinds = re.search(r'^By kind of source: (\d+) from an open media library, '
                          r'(\d+) from a public web archive\.$', section, re.M)
        self.assertIsNotNone(kinds, 'no counts by kind of source')
        self.assertEqual(sum(map(int, kinds.groups())), total)
        sound = re.search(r'^By sound: (\d+) with sound that can be heard, (\d+) without '
                          r'\((\d+) have no sound track, (\d+) a silent one\)\.$', section, re.M)
        self.assertIsNotNone(sound, 'no counts by sound')
        heard, without, no_track, silent = map(int, sound.groups())
        self.assertEqual(heard + without, total)
        self.assertEqual(no_track + silent, without)
        rows = re.findall(r'^\| \S+ \| (with|without) sound \| (\d+) \|', section, re.M)
        self.assertEqual(rows, [('with', str(heard)), ('without', str(without))])

    def test_the_committed_results_file_holds_a_frozen_set_and_only_numbers(self):
        text = (ANALYZER / 'eval' / 'RESULTS.md').read_bytes().decode('utf-8').replace('\r\n', '\n')
        self.assertEqual(self._committed_section_problems(text), [])
        # The check itself catches each thing that must never be committed.
        empty = '\n'.join([golden.START, *golden.render_section(None, [], 1.0, {}), golden.END])
        self.assertEqual(self._committed_section_problems(empty), ['no frozen set'])
        ids = self._drafted_nexar_ids()
        for clip_id in ('nexar-00002', 'nexar-train-00001', 'nexar-test-private-00001'):
            self.assertIn(clip_id, ids)
        own_ids = self._drafted_own_ids()
        self.assertEqual(own_ids, ['own-98', 'own-99'])
        for clip_id in ids + own_ids:
            for leak in (clip_id, f'| {clip_id} | 1 |', f'`{clip_id}`.'):
                leaked = text.replace(golden.END, f'{leak}\n{golden.END}')
                self.assertEqual(self._committed_section_problems(leaked), ['a clip id'], leak)
        for leak, problem in (('00001.mp4', 'a video name'),
                              ('https://example.org/item', 'a web address'),
                              ('www.example.com', 'a web address'),
                              ('C:/Users/someone/clips', 'a local path'),
                              ('~/datasets/golden', 'a local path')):
            leaked = text.replace(golden.END, f'{leak}\n{golden.END}')
            self.assertIn(problem, self._committed_section_problems(leaked), leak)


if __name__ == '__main__':
    unittest.main()
