"""Tests for the road sign trial (eval/road_signs.py). Every place is made up."""

import contextlib
import csv
import gzip
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'eval'))
_spec = importlib.util.spec_from_file_location('road_signs', Path(__file__).parent / 'eval' / 'road_signs.py')
road_signs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(road_signs)


def geonames(name, state, population, code='PPL', kind='P'):
    row = [''] * 19
    row[1], row[2], row[4], row[5], row[6], row[7], row[10], row[14] = (
        name, name, '40.0', '-83.0', kind, code, state, str(population))
    return '\t'.join(row) + '\n'


def samples(*readings):
    return [{'t': t, 'signs': [{'kind': 'place', 'key': key, 'x': t / 100, 'y': 0.3}]} for t, key in readings]


class ListTests(unittest.TestCase):
    def test_keeps_towns_with_people_and_no_parts_of_towns(self):
        towns, names = road_signs.towns_from([geonames('Alphaville', 'OH', 900), geonames('Tiny', 'OH', 3),
                                       geonames('Suburb', 'OH', 900, code='PPLX'),
                                       geonames('Alpha Lake', 'OH', 900, kind='H')])
        self.assertEqual(towns, {'ALPHAVILLE': [['OH', 40.0, -83.0]]})
        self.assertEqual(names, {'ALPHAVILLE': 'Alphaville'})

    def test_a_name_keeps_its_most_common_spelling(self):
        _, names = road_signs.towns_from([geonames('St. Delta', 'OH', 900), geonames('Saint Delta', 'IN', 900),
                                          geonames('Saint Delta', 'TX', 900)])
        self.assertEqual(names, {'SAINTDELTA': 'Saint Delta'})

    def test_route_names_become_keys(self):
        self.assertEqual(road_signs.route_key('I', 'I- 70'), 'I70')
        self.assertEqual(road_signs.route_key('S', 'State Rte 187 N'), 'S187')
        self.assertIsNone(road_signs.route_key('M', 'Alpha Rd'))
        self.assertIsNone(road_signs.route_key('U', 'Old US Hwy 150'))


class ScoreTests(unittest.TestCase):
    ROW = {'t_seconds': '20', 'routes': 'I-70', 'towns': 'Alphaville'}

    def test_right_missed_and_wrong_signs(self):
        kept = [{'key': 'ALPHAVILLE'}, {'key': 'BETATOWN'}]
        read = samples((18, 'ALPHAVILLE'), (19, 'ALPHAVILLE'), (50, 'BETATOWN'), (51, 'BETATOWN'))
        other = {'t_seconds': '90', 'routes': '', 'towns': 'Gammaford'}
        counts = road_signs.score_signs([self.ROW, other], kept, read)
        self.assertEqual((counts['right'], counts['missed'], counts['wrong']), (1, 1, 1))

    def test_a_reading_far_from_the_sign_does_not_count_for_it(self):
        counts = road_signs.score_signs([self.ROW], [{'key': 'ALPHAVILLE'}], samples((70, 'ALPHAVILLE')))
        self.assertEqual((counts['right'], counts['missed'], counts['wrong']), (0, 1, 1))

    def test_a_number_without_its_class_matches(self):
        counts = road_signs.score_signs([self.ROW], [{'key': '?70'}], samples((19, '?70')))
        self.assertEqual(counts['right'], 1)

    def test_the_state_verdict(self):
        self.assertEqual(road_signs.judge('OH', 'OH'), 'right')
        self.assertEqual(road_signs.judge('IN', 'OH+IN'), 'right')
        self.assertEqual(road_signs.judge('OH', ''), 'wrong')   # a drive outside the US
        self.assertEqual(road_signs.judge(None, 'OH'), 'none')

    def test_the_bar_needs_enough_clips_and_states(self):
        self.assertTrue(road_signs.meets_bar(9, 10, 4))
        self.assertFalse(road_signs.meets_bar(8, 10, 4))
        self.assertFalse(road_signs.meets_bar(9, 9, 4))
        self.assertFalse(road_signs.meets_bar(10, 10, 3))

    def test_the_printed_result_names_no_clip_and_no_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / 'measured').mkdir()
            with gzip.open(data / 'places.json.gz', 'wt', encoding='utf-8') as file:
                json.dump({'places': {'ALPHAVILLE': [['OH', 40, -83]], 'BETATOWN': [['OH', 40, -83]]},
                           'routes': {}}, file)
            clip = {'file': 'secret-drive.mp4', 'start': '0', 'seconds': '30', 'states': 'OH', 'set': 'score'}
            with open(data / 'clips.csv', 'w', encoding='utf-8', newline='') as file:
                writer = csv.DictWriter(file, clip)
                writer.writeheader()
                writer.writerow(clip)
            read = samples(*((t, k) for t in (18, 19) for k in ('ALPHAVILLE', 'BETATOWN')))
            road_signs.cache_file(data, clip).write_text(
                json.dumps({'total': 30, 'samples': read, 'seconds': 5}), encoding='utf-8')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                result = road_signs.score(data, 'score')

        self.assertEqual(result['areas']['right'], 1)
        self.assertFalse(result['met'])
        for private in ('secret', 'ALPHAVILLE', 'Alphaville', 'BETATOWN', 'OH'):
            self.assertNotIn(private, out.getvalue())

    def test_a_clip_without_a_list_counts_for_the_state_but_not_for_the_signs(self):
        read = samples(*((t, k) for t in (18, 19) for k in ('ALPHAVILLE', 'BETATOWN')))
        clips = [{'file': f'{name}.mp4', 'start': '0', 'seconds': '30', 'states': 'OH', 'set': name}
                 for name in ('tune', 'score', 'round2')]
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / 'measured').mkdir()
            with gzip.open(data / 'places.json.gz', 'wt', encoding='utf-8') as file:
                json.dump({'places': {'ALPHAVILLE': [['OH', 40, -83]], 'BETATOWN': [['OH', 40, -83]]},
                           'routes': {}}, file)
            with open(data / 'clips.csv', 'w', encoding='utf-8', newline='') as file:
                writer = csv.DictWriter(file, clips[0])
                writer.writeheader()
                writer.writerows(clips)
            for clip in clips:
                road_signs.cache_file(data, clip).write_text(
                    json.dumps({'total': 30, 'samples': read, 'seconds': 5}), encoding='utf-8')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                both = road_signs.score(data)
                new = road_signs.score(data, 'round2')

        self.assertEqual(both['areas']['right'], 2)        # "score" and "round2", not "tune"
        self.assertEqual(both['signs']['wrong'], 2)        # the "score" clip's list is empty
        self.assertEqual(new['areas']['right'], 1)
        self.assertEqual(new['signs']['wrong'], 0)         # no list, so no sign is judged
        self.assertIn('| 1 | 0 | 0 | 0 | 2 |', out.getvalue())
        self.assertIn('| 0 | 0 | 0 | 0 | 0 |', out.getvalue())


if __name__ == '__main__':
    unittest.main()
