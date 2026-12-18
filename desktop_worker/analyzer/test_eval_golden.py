"""Tests for the golden-set harness (eval/golden.py).

Label refusals are checked on small CSVs; scoring on hand-built results, so no
video or analyzer run is needed.
"""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location('golden', Path(__file__).parent / 'eval' / 'golden.py')
golden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(golden)

HEADER = 'file,kind,event_seconds,source\n'


def _labels(tmp, body):
    path = Path(tmp) / 'labels.csv'
    path.write_text(HEADER + body, encoding='utf-8')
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


if __name__ == '__main__':
    unittest.main()
