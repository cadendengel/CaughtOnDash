"""Tests for the summary model comparison (eval/summaries.py).

Clips are empty files, or small made-up videos where one is read; the model and
torch are stand-ins. Everything is written to temporary folders, never to the
real eval/SUMMARY_MODELS.md. Test names carry the word (pool, run, sheet, score,
private) that `python -m unittest -k` selects them by.
"""

import contextlib
import csv
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from clip_making import write_clip

ANALYZER = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location('summaries', ANALYZER / 'eval' / 'summaries.py')
summaries = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(summaries)
narrative = summaries.narrative

LIGHTS = ('Normal', 'Bright')
WEATHERS = ('Clear', 'Rain', 'Snow')
SCENES = ('Urban', 'Highway', 'Rural', '')
GIB = 2 ** 30


class SummariesTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / 'summaries'
        self.nexar = self.root / 'nexar'
        self.results = self.root / 'SUMMARY_MODELS.md'
        self.results.write_bytes(f'# Title\r\n\r\n{summaries.START}\r\nold\r\n{summaries.END}\r\ntail\r\n'.encode())

    def make_clips(self, count, *, dark=(), missing=(), video=False):
        """`count` positive clips 00000.mp4 on; `missing` numbers are listed but not on disk."""
        folder = self.nexar / 'test-private' / 'positive'
        folder.mkdir(parents=True)
        lines = ['file_name,time_of_event,light_conditions,weather,scene']
        for i in reversed(range(count)):
            light = 'Dark' if i in dark else LIGHTS[i % 2]
            lines.append(f'{i:05d}.mp4,9.0,{light},{WEATHERS[i % 3]},{SCENES[i % 4]}')
            if i in missing:
                continue
            if video:
                write_clip(folder / f'{i:05d}.mp4', 5)
            else:
                (folder / f'{i:05d}.mp4').write_bytes(b'')
        (folder / 'metadata.csv').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def command(self, *args):
        """(exit code, everything printed); a message given to SystemExit counts as exit 1."""
        out = io.StringIO()
        argv = [*args, '--data', str(self.data), '--nexar', str(self.nexar), '--results', str(self.results)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = summaries.main(argv)
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
                if not isinstance(exc.code, int):
                    print(exc.code)
        return code, out.getvalue()

    def run_model(self, name='qwen3-vl-8b', pool='compare', answer='A wet road. A van turns left.', peak=6 * GIB):
        """`run` with stand-ins; `answer` is a text or a function called per clip."""
        torch = types.ModuleType('torch')
        torch.cuda = types.SimpleNamespace(reset_peak_memory_stats=mock.Mock(), max_memory_reserved=lambda: peak)
        self.describe = mock.Mock(side_effect=answer if callable(answer) else lambda *_: answer)
        self.load = mock.Mock(return_value=(object(), None))
        with mock.patch.object(narrative, 'load_model', self.load), \
                mock.patch.object(narrative, 'describe', self.describe), \
                mock.patch.dict(sys.modules, {'torch': torch}):
            return self.command('run', '--model', name, '--pool', pool)

    def run_detector(self, pool='compare', labels=('car',), weights='detect-2.0.pt'):
        """`detect` with a stand-in that sees one of each label in every frame."""
        result = {'tags': list(labels), 'counts': {label: 5 for label in labels}, 'frames_sampled': 5,
                  'frames_requested': 5, 'partial': False, 'model': weights, 'content_box': None, 'events': []}
        self.detect = mock.Mock(side_effect=lambda *args, **kwargs: dict(result))
        tracks = {'available': True, 'tracks': [
            {'label': label, 'confirmed': True, 'observations': [{'t_seconds': 0.0, 'confidence': 0.9}]}
            for label in labels]}
        import tracking
        with mock.patch.object(summaries.detection, 'load_model', return_value=(object(), 'cpu')), \
                mock.patch.object(summaries.detection, 'detect', self.detect), \
                mock.patch.object(tracking, 'track_clip', return_value=tracks):
            return self.command('detect', '--pool', pool, '--weights', weights)

    def judgements(self, pool='compare'):
        return summaries.read_judgements(self.data / pool / 'judgements.csv')

    def judge(self, verdict, pool='compare', forbidden=lambda row: ''):
        """Fill in the sheet; `verdict` is a value or a function of the row."""
        rows = self.judgements(pool)
        for row in rows:
            row['verdict'] = verdict(row) if callable(verdict) else verdict
            row['forbidden'] = forbidden(row)
        self.write_rows(rows, pool)

    def write_rows(self, rows, pool='compare'):
        with (self.data / pool / 'judgements.csv').open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, summaries.COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def section(self):
        text = self.results.read_bytes().decode('utf-8')
        return text[text.index(summaries.START):text.index(summaries.END) + len(summaries.END)]


class PoolTests(SummariesTestCase):
    def names(self, pool):
        return [clip['name'] for clip in summaries.pick(summaries.pool_clips(self.nexar, pool))]

    def test_pool_picks_are_fixed_and_do_not_overlap(self):
        # 130 listed, 100 on disk: the 30 that are missing all come first by name.
        self.make_clips(130, dark=(47, 101), missing=range(30))
        compare, check = self.names('compare'), self.names('check')
        self.assertEqual((len(set(compare)), len(set(check))), (20, 20))
        self.assertEqual((self.names('compare'), self.names('check')), (compare, check))
        # The halves are of the clips on disk, 30-79 and 80-129.
        self.assertTrue(all('00030.mp4' <= name <= '00079.mp4' for name in compare), compare)
        self.assertTrue(all('00080.mp4' <= name <= '00129.mp4' for name in check), check)
        self.assertIn('00047.mp4', compare)
        self.assertIn('00101.mp4', check)

    def test_pool_picks_are_spread_over_every_label(self):
        self.make_clips(100)
        for pool in summaries.POOLS:
            picked = summaries.pick(summaries.pool_clips(self.nexar, pool))
            for label, values in (('light', 2), ('weather', 3), ('scene', 4)):
                counts = summaries.Counter(clip[label] for clip in picked)
                self.assertEqual(len(counts), values)
                self.assertLessEqual(max(counts.values()) - min(counts.values()), 3, counts)
            self.assertIn('unknown', {clip['scene'] for clip in picked})

    def test_pool_with_an_odd_count_gives_check_the_extra_clip(self):
        self.make_clips(5)
        self.assertEqual((self.names('compare'), self.names('check')),
                         (['00000.mp4', '00001.mp4'], ['00002.mp4', '00003.mp4', '00004.mp4']))

    def test_pool_without_clips_stops_the_command(self):
        code, out = self.run_model()
        self.assertEqual(code, 1)
        self.assertIn('no labelled clips on disk for the compare pool', out)
        self.load.assert_not_called()


class RunTests(SummariesTestCase):
    def test_run_caches_every_clip_and_does_not_repeat_it(self):
        self.make_clips(4, video=True)
        self.assertEqual(self.run_model()[0], 0)
        self.assertEqual(self.describe.call_count, 2)
        self.assertEqual(len(self.describe.call_args.args[1]), 5)  # every frame of a 5-frame clip
        folder = self.data / 'compare' / 'runs' / 'qwen3-vl-8b'
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['00000.json', '00001.json'])
        record = json.loads((folder / '00000.json').read_text(encoding='utf-8'))
        self.assertEqual((record['raw_text'], record['peak_gb']), ('A wet road. A van turns left.', 6.0))
        self.assertGreaterEqual(record['load_seconds'], 0)
        self.assertGreaterEqual(record['generate_seconds'], 0)

        self.assertEqual(self.run_model()[0], 0)
        self.load.assert_not_called()

    def test_run_again_after_the_prompt_changed_or_a_file_was_cut_short(self):
        self.make_clips(4, video=True)
        self.run_model()
        (self.data / 'compare' / 'runs' / 'qwen3-vl-8b' / '00000.json').write_text('{"clip": ', encoding='utf-8')
        self.run_model()
        self.assertEqual(self.describe.call_count, 1)
        with mock.patch.object(narrative, 'PROMPT', 'Something else'):
            self.run_model()
        self.assertEqual(self.describe.call_count, 2)

    def test_run_goes_on_after_a_failed_clip_and_retries_it(self):
        self.make_clips(4, video=True)
        code, out = self.run_model(answer=mock.Mock(side_effect=[RuntimeError('out of memory'), 'A road.']))
        self.assertEqual(code, 1)
        self.assertIn('out of memory', out)
        self.assertEqual(self.run_model()[0], 0)
        self.assertEqual(self.describe.call_count, 1)

    def test_run_reports_a_model_that_cannot_load(self):
        self.make_clips(4)
        with mock.patch.object(narrative, 'load_model', return_value=(None, 'CUDA not available')):
            code, out = self.command('run', '--model', 'qwen3-vl-8b', '--pool', 'compare')
        self.assertEqual(code, 1)
        self.assertIn('CUDA not available', out)
        self.assertFalse(self.data.exists())


class DetectorTests(SummariesTestCase):
    ROW = '| compare | detector | in view | 2 | 2 | 2 | 1 | 1 | 0 | 50.0% | 0 | n/a | n/a | n/a | n/a |'

    def test_detector_run_is_cached_per_clip_and_weights(self):
        self.make_clips(4, video=True)
        self.assertEqual(self.run_detector()[0], 0)
        self.assertEqual(self.detect.call_count, 2)
        record = json.loads((self.data / 'compare' / 'detector' / '00000.json').read_text(encoding='utf-8'))
        self.assertEqual((record['tags'], record['track_counts']), (['car'], {'car': 1}))
        self.run_detector()
        self.detect.assert_not_called()
        self.run_detector(weights='detect-3.0.pt')
        self.assertEqual(self.detect.call_count, 2)

    def test_detector_goes_on_after_a_failed_clip_and_retries_it(self):
        self.make_clips(4)   # empty files: the video cannot be opened
        code, out = self.run_detector()
        self.assertEqual(code, 1)
        self.assertIn('2 of 2 clips failed', out)

    def test_detector_sentences_get_their_own_score_row(self):
        self.make_clips(4, video=True)
        self.run_model(answer='A wet road.')
        self.run_detector()
        self.command('sheet', '--pool', 'compare')
        own = [row for row in self.judgements() if row['model'] == 'detector']
        self.assertEqual([row['statement'] for row in own], ['A car is in view throughout.'] * 2)
        self.judge(lambda row: 'false' if row['model'] == 'detector' and row['clip'] == own[1]['clip'] else 'true')
        self.assertEqual(self.command('score')[0], 0)
        self.assertIn(self.ROW, self.section())
        # A wrong detector sentence is not held against the model.
        self.assertIn('| published | 2 | 2 | 2 | 2 | 0 | 0 | 0.0% | 0 |', self.section())
        self.assertEqual(section_problems(self.results.read_text(encoding='utf-8')), [])
        before = self.results.read_bytes()
        self.assertEqual(self.command('score')[0], 0)
        self.assertEqual(self.results.read_bytes(), before)

    def test_detector_sentence_in_new_words_asks_for_a_new_sheet(self):
        self.make_clips(4, video=True)
        self.run_model(answer='A wet road.')
        self.run_detector()
        self.command('sheet', '--pool', 'compare')
        self.judge('true')
        with mock.patch.object(summaries.detection, 'in_view', return_value='One car.'):
            code, out = self.command('score')
        self.assertEqual(code, 1)
        self.assertIn('run sheet again', out)

    def test_detector_that_saw_nothing_adds_no_statement(self):
        self.make_clips(4, video=True)
        self.run_model(answer='A wet road.')
        self.run_detector(labels=())
        self.command('sheet', '--pool', 'compare')
        self.assertEqual({row['model'] for row in self.judgements()}, {'qwen3-vl-8b'})
        self.judge('true')
        self.assertEqual(self.command('score')[0], 0)
        self.assertIn('| compare | detector | in view | 2 | 0 | 0 | 0 | 0 | 0 | n/a | 0 |', self.section())


class SheetTests(SummariesTestCase):
    def test_sheet_has_one_empty_row_per_statement_and_a_picture_per_clip(self):
        self.make_clips(4, video=True)
        self.run_model(answer='- A wet road.\n2. A van turns left. It stops!\n\n***')
        self.assertEqual(self.command('sheet', '--pool', 'compare')[0], 0)
        rows = self.judgements()
        self.assertEqual([(row['clip'], row['statement_no'], row['statement']) for row in rows[:3]],
                         [('00000.mp4', '1', 'A wet road.'), ('00000.mp4', '2', 'A van turns left.'),
                          ('00000.mp4', '3', 'It stops!')])
        self.assertEqual(len(rows), 6)
        self.assertEqual((rows[0]['light'], rows[0]['weather'], rows[0]['scene']), ('Normal', 'Clear', 'Urban'))
        self.assertEqual({row['verdict'] + row['forbidden'] for row in rows}, {''})
        sheets = self.data / 'compare' / 'sheets'
        self.assertEqual(sorted(path.name for path in sheets.iterdir()), ['00000.jpg', '00001.jpg'])

    def test_sheet_again_keeps_the_verdicts_of_unchanged_statements(self):
        self.make_clips(4, video=True)
        self.run_model()
        self.command('sheet', '--pool', 'compare')
        self.judge(lambda row: 'false' if row['statement_no'] == '2' else 'true',
                   forbidden=lambda row: 'yes' if row['statement_no'] == '2' else '')
        self.run_model('gemma-4-e4b')
        with mock.patch.object(narrative, 'PROMPT', 'Something else'):
            self.run_model(answer='A van turns left. A dry road.')
            code, out = self.command('sheet', '--pool', 'compare')
        self.assertEqual(code, 0)
        self.assertIn('2 earlier judgements were dropped', out)
        self.assertEqual([(row['statement'], row['verdict'], row['forbidden']) for row in self.judgements()],
                         [('A van turns left.', 'false', 'yes'), ('A dry road.', '', '')] * 2)

    def test_sheet_before_any_run_stops(self):
        self.make_clips(4)
        code, out = self.command('sheet', '--pool', 'compare')
        self.assertEqual(code, 1)
        self.assertIn('no answers for the compare pool yet', out)


class ScoreTests(SummariesTestCase):
    def judged(self):
        """Two models on the two compare clips, with a sheet ready to fill in."""
        self.make_clips(4, video=True)
        self.run_model('qwen3-vl-8b', answer='A wet road. A van turns left. It is late.', peak=int(6.5 * GIB))
        self.run_model('gemma-4-e4b', answer='')
        for number, seconds in (('00000', 4.0), ('00001', 7.0)):
            path = self.data / 'compare' / 'runs' / 'qwen3-vl-8b' / f'{number}.json'
            record = json.loads(path.read_text(encoding='utf-8'))
            record.update(load_seconds=20.0, generate_seconds=seconds)
            path.write_text(json.dumps(record), encoding='utf-8')
        self.command('sheet', '--pool', 'compare')

    def refused(self, *words):
        before = self.results.read_bytes()
        code, out = self.command('score')
        self.assertNotEqual(code, 0)
        for word in words:
            self.assertIn(word, out)
        self.assertEqual(self.results.read_bytes(), before)

    def test_score_writes_the_counts_per_model(self):
        self.judged()
        # Per clip: true, FALSE (as a spreadsheet saves it) and forbidden, unsure.
        self.judge(lambda row: ['true', 'FALSE', 'unsure'][int(row['statement_no']) - 1],
                   forbidden=lambda row: 'yes' if row['statement_no'] == '2' else 'no')
        self.assertEqual(self.command('score')[0], 0)
        lines = self.section().split('\r\n')
        self.assertEqual(lines[2], '| pool | model | text | clips | clips with text | statements | true | false | '
                                   'unsure | false % | forbidden | load s | generate s | load + generate s | '
                                   'peak GB |')
        # Unsure counts as false; the rules drop the sentence about the van.
        for line, counts in ((lines[4], 'raw | 2 | 2 | 6 | 2 | 2 | 2 | 66.7% | 2'),
                             (lines[5], 'published | 2 | 2 | 4 | 2 | 0 | 2 | 50.0% | 0')):
            self.assertEqual(line, f'| compare | qwen3-vl-8b | {counts} | 20.0 | 5.5 | 25.5 | 6.5 |')
        for line, text in ((lines[6], 'raw'), (lines[7], 'published')):
            self.assertTrue(line.startswith(f'| compare | gemma-4-e4b | {text} | 2 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | '))
        text = self.results.read_bytes().decode()
        self.assertTrue(text.startswith(f'# Title\r\n\r\n{summaries.START}\r\n'))
        self.assertTrue(text.endswith(f'{summaries.END}\r\ntail\r\n'))
        self.assertNotIn('old', text)
        self.assertNotRegex(text, r'(?<!\r)\n')

    def test_score_published_row_leaves_out_what_the_rules_drop(self):
        self.make_clips(4, video=True)
        # The first clip keeps 2 of 3 sentences, formatting aside; the second keeps none, so no summary.
        answers = mock.Mock(side_effect=['**Summary:** A wet road.\n- 0:05 - A **dark** sky.\nIt hits a wall.',
                                         'A van turns left. A man waits.'])
        self.run_model(answer=answers)
        self.command('sheet', '--pool', 'compare')
        bad = ('hits', 'man')
        self.judge(lambda row: 'false' if any(word in row['statement'] for word in bad) else 'true',
                   forbidden=lambda row: 'yes' if any(word in row['statement'] for word in bad) else '')
        self.assertEqual(self.command('score')[0], 0)
        self.assertIn('| compare | qwen3-vl-8b | raw | 2 | 2 | 5 | 3 | 2 | 0 | 40.0% | 2 |', self.section())
        self.assertIn('| compare | qwen3-vl-8b | published | 2 | 1 | 2 | 2 | 0 | 0 | 0.0% | 0 |', self.section())

    def test_score_counts_the_worse_verdict_of_a_repeated_sentence(self):
        self.make_clips(4, video=True)
        self.run_model(answer='A wet road. A dark sky. A wet road.')
        self.command('sheet', '--pool', 'compare')
        self.judge(lambda row: 'unsure' if row['statement_no'] == '1' else 'true')
        self.assertEqual(self.command('score')[0], 0)
        self.assertIn('| published | 2 | 2 | 4 | 2 | 0 | 2 | 50.0% |', self.section())

    def test_score_refuses_a_published_sentence_nobody_judged(self):
        self.judged()
        self.judge('true')
        with mock.patch.object(summaries.narrative_rules, 'clean', return_value=('A new road. A new van.', [])):
            self.refused('a published sentence matches no judged statement')
            self.assertNotIn('00000', self.command('score')[1])

    def test_score_covers_every_judged_pool(self):
        self.judged()
        self.judge('true')
        self.run_model('qwen3-vl-8b', 'check')
        self.command('sheet', '--pool', 'check')
        self.judge('false', 'check')
        self.assertEqual(self.command('score')[0], 0)
        self.assertEqual(re.findall(r'^\| (compare|check) \| (\S+)', self.section(), re.M),
                         [('compare', 'qwen3-vl-8b')] * 2 + [('compare', 'gemma-4-e4b')] * 2
                         + [('check', 'qwen3-vl-8b')] * 2)

    def test_score_refuses_empty_verdicts_and_counts_them(self):
        self.judged()
        self.judge(lambda row: '' if row['statement_no'] == '3' else 'true')
        self.refused('2 rows have an empty verdict')

    def test_score_refuses_values_it_does_not_know(self):
        self.judged()
        for column, value, message in (('verdict', 'maybe', 'row 2: verdict must be'),
                                       ('forbidden', 'x', 'row 2: forbidden must be'),
                                       ('model', '00000.mp4', 'row 2: unknown model')):
            with self.subTest(column=column):
                self.judge('true')
                rows = self.judgements()
                rows[0][column] = value
                self.write_rows(rows)
                self.refused(message)
                self.command('sheet', '--pool', 'compare')

    def test_score_refuses_rows_that_do_not_match_the_answers(self):
        self.judged()
        self.judge('true')
        rows = self.judgements()
        self.write_rows(rows[1:])
        self.refused('run sheet again')
        rows[0]['statement'] = 'Something else.'
        self.write_rows(rows)
        self.refused('run sheet again')

    def test_score_refuses_a_results_file_without_one_pair_of_markers(self):
        self.judged()
        self.judge('true')
        for text in ('# Title\n', f'{summaries.END}\n{summaries.START}\n',
                     f'{summaries.START}\n{summaries.START}\n{summaries.END}\n'):
            with self.subTest(text=text):
                self.results.write_bytes(text.encode())
                self.refused('fix the markers by hand')

    def test_score_without_a_sheet_stops(self):
        self.refused('run `sheet` first')


def section_problems(text):
    """Every line between the markers that is not on the list of what may be there."""
    lines = text[text.index(summaries.START) + len(summaries.START):text.index(summaries.END)].splitlines()
    models = '|'.join(re.escape(name) for name in narrative.MODELS)
    row = re.compile(rf'\| (compare|check) \| ({models}) \| (raw|published)( \| \d{{1,3}}){{6}} \| (\d+\.\d%|n/a)'
                     r' \| \d{1,3}( \| \d{1,3}\.\d){4} \|')
    detector = re.compile(r'\| (compare|check) \| detector \| in view( \| \d{1,3}){6} \| (\d+\.\d%|n/a)'
                          r' \| \d{1,3}( \| n/a){4} \|')
    allowed = {'', 'No model has been judged yet.', '| ' + ' | '.join(summaries.TABLE_COLUMNS) + ' |',
               '|' + '---|' * len(summaries.TABLE_COLUMNS)}
    return [line for line in lines if line not in allowed and not row.fullmatch(line)
            and not detector.fullmatch(line)]


class PrivateTests(SummariesTestCase):
    def test_private_names_ids_and_paths_stay_out_of_the_results(self):
        self.make_clips(4, video=True)
        for name in narrative.MODELS:
            self.run_model(name, answer='A van passes 00000.mp4.')
        self.run_detector()
        self.command('sheet', '--pool', 'compare')
        self.judge('true')
        self.assertEqual(self.command('score')[0], 0)
        text = self.results.read_text(encoding='utf-8')
        self.assertIn('| compare | qwen3.5-9b | raw | 2 | 2 | 2 |', text)
        self.assertEqual(section_problems(text), [])
        for clip in summaries.nexar.read_labels(self.nexar, 'test-private'):
            self.assertNotIn(clip['id'], text)
            for leak in (clip['id'], Path(clip['path']).name, clip['path'], f"| compare | {clip['id']} | 2 |"):
                self.assertNotIn(leak, text)
                self.assertEqual(section_problems(text.replace(summaries.END, f'{leak}\n{summaries.END}')), [leak])
        for path in (self.root, self.data, self.nexar):
            self.assertNotIn(str(path), text)
            self.assertNotIn(path.as_posix(), text)

    def test_private_committed_results_file_holds_only_the_table(self):
        self.assertEqual(summaries.DEFAULT_RESULTS, ANALYZER / 'eval' / 'SUMMARY_MODELS.md')
        text = summaries.DEFAULT_RESULTS.read_text(encoding='utf-8')
        self.assertEqual((text.count(summaries.START), text.count(summaries.END)), (1, 1))
        self.assertEqual(section_problems(text), [])

    def test_private_data_folder_inside_the_repo_is_refused(self):
        self.make_clips(4)
        inside = ANALYZER / 'eval' / 'summaries-test-data'
        self.assertEqual(summaries.REPO, ANALYZER.parent.parent)
        for folder in (summaries.REPO, inside, ANALYZER / 'eval' / '..' / 'summaries-test-data'):
            self.data = folder
            for args in (('detect', '--pool', 'compare'), ('run', '--model', 'qwen3-vl-8b', '--pool', 'compare'), ('sheet', '--pool', 'compare'),
                         ('score',)):
                with self.subTest(folder=folder, args=args):
                    code, out = self.command(*args)
                    self.assertNotEqual(code, 0)
                    self.assertIn('outside the repo', out)
        self.assertFalse(inside.exists())
        self.assertFalse((ANALYZER / 'summaries-test-data').exists())

    def test_private_refusal_reaches_the_shell_as_a_non_zero_exit(self):
        result = subprocess.run([sys.executable, 'eval/summaries.py', 'score', '--data', 'summaries-test-data'],
                                cwd=ANALYZER, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('outside the repo', result.stderr)


if __name__ == '__main__':
    unittest.main()
