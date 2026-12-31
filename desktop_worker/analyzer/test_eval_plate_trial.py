"""Tests for the plate trial (eval/plate_trial.py). Every plate is made up; no model is loaded."""

import contextlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent / 'eval'))
import plate_trial  # noqa: E402


def counts(reading, truth, same=''):
    c = plate_trial.compare(reading, truth, same)
    return c['right'], c['wrong'], c['untold'], c['doubt']


class CompareTests(unittest.TestCase):
    def test_right_wrong_and_doubt(self):
        self.assertEqual(counts('AB12CD', 'AB12CD'), (6, 0, 0, 0))
        self.assertEqual(counts('AB72CD', 'AB12CD'), (5, 1, 0, 0))
        self.assertEqual(counts('AB?2CD', 'AB12CD'), (5, 0, 0, 1))

    def test_an_extra_or_missing_character_does_not_shift_the_rest(self):
        self.assertEqual(counts('XAB12CD', 'AB12CD'), (6, 1, 0, 0))
        self.assertEqual(counts('B12CD', 'AB12CD'), (5, 0, 0, 0))

    def test_what_the_eye_cannot_tell_is_left_out(self):
        self.assertEqual(counts('AB12CD', 'A?12CD'), (5, 0, 1, 0))

    def test_of_two_ways_to_lay_them_the_worse_one_counts(self):
        # Two changes either way: both are wrong, or "A" is missing, "B" is right and "1" is one too many.
        self.assertEqual(counts('B1', 'AB'), (0, 2, 0, 0))

    def test_o_and_0_are_different_unless_asked(self):
        self.assertEqual(counts('O1', '0I'), (0, 2, 0, 0))
        self.assertEqual(counts('O1', '0I', 'O0I1'), (2, 0, 0, 0))


class TallyTests(unittest.TestCase):
    def test_every_kind_of_track(self):
        truth = [{'track': str(n), 'plate': plate, 'vehicle': vehicle} for n, (plate, vehicle) in enumerate(
            (('AB12', 'a'), ('AB12', 'a'), ('CD3?', 'b'), ('', ''), ('none', ''), ('EF45', 'c')))]
        readings = dict(zip('012345', ('AB12', 'AB72', 'CD34', 'GH78', 'JK9?', '')))
        n = plate_trial.tally(readings, truth)
        self.assertEqual((n['right'], n['wrong'], n['untold']), (4 + 3 + 3, 1 + 3, 1))
        self.assertEqual((n['could not be checked'], n['read but unreadable'], n['read on no plate']), (4, 1, 1))
        self.assertEqual((n['vehicles'], n['readable vehicles']), (2, 3))
        self.assertEqual((n['read'], n['readable'], n['shown plates right'], n['whole plates right'],
                          n['whole truth']), (3, 4, 2, 1, 3))

    def test_verdict(self):
        def of(right, wrong, vehicles=8, drives=True):
            return plate_trial.verdict({'right': right, 'wrong': wrong, 'vehicles': vehicles}, drives)
        self.assertEqual(of(95, 5), 'reached')
        self.assertEqual(of(94, 6), 'not reached')
        self.assertEqual(of(49, 0), 'too little to judge')
        self.assertEqual(of(99, 0, vehicles=7), 'too little to judge')
        self.assertEqual(of(19, 1, vehicles=1, drives=False), 'reached')
        self.assertEqual(of(0, 0, drives=False), 'not reached')


class MadeUpTests(unittest.TestCase):
    def test_the_same_seed_draws_the_same_plates(self):
        fonts = plate_trial.load_fonts(60)
        first, again = (list(plate_trial.make_plates(3, 3, fonts)) for _ in range(2))
        for (text, pictures), (other, same) in zip(first, again):
            self.assertEqual(text, other)
            self.assertRegex(text, r'^[A-Z0-9]{5,8}$')
            self.assertTrue(8 <= len(pictures) <= 15)
            self.assertTrue(all(np.array_equal(a, b) for a, b in zip(pictures, same)))
            self.assertTrue(all(20 < picture.shape[1] < 140 for picture in pictures))

    def test_the_two_sets_have_their_own_seed(self):
        self.assertNotEqual(*(random.Random(seed).random() for seed in plate_trial.SEEDS.values()))


class StepTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        (self.data / 'models').mkdir()
        (self.data / 'models' / plate_trial.plate_reader.READER_MODEL).write_bytes(b'model')
        picture = [np.full((20, 60, 3), 90, np.uint8)] * 5
        plate_trial.save_pictures(self.data / 'made-up' / 'test' / '1', picture)
        plate_trial.write_rows(self.data / 'made-up' / 'test.csv', plate_trial.TRUTH_FIELDS,
                               [{'track': 1, 'plate': 'AB12CD', 'vehicle': 1}])
        for part in range(1, 11):
            plate_trial.save_pictures(self.data / 'drives' / 'made-up' / str(part), picture)
        (self.data / 'drives' / 'made-up.json').write_text(json.dumps({
            'tracks': 10, 'too_few_pictures': 2, 'length': 60, 'seconds': 30, 'peak_memory_gb': 1.5,
            'settings': plate_trial.plate_reader.SETTINGS._asdict()}), encoding='utf-8')
        plate_trial.write_rows(self.data / 'tracks.csv', plate_trial.TRACK_FIELDS, [
            {'track': part, 'clip': 'made-up', 'pictures': f'made-up/{part}'} for part in range(1, 11)])
        self.write_truth(['AB12CD'] * 10)

    def write_truth(self, plates):
        plate_trial.write_rows(self.data / 'truth.csv', plate_trial.TRUTH_FIELDS, [
            {'track': n, 'plate': plate, 'vehicle': f'car {n}'} for n, plate in enumerate(plates, 1)])

    def run_step(self, command):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), \
                mock.patch.object(plate_trial.plate_reader, 'Reader', return_value=None), \
                mock.patch.object(plate_trial.plate_reader, 'read_plate', return_value='AB12C?'):
            plate_trial.main([command, '--data', str(self.data)])
        return printed.getvalue()

    def test_lock_measure_and_score(self):
        with self.assertRaisesRegex(SystemExit, 'not locked yet'):
            self.run_step('measure')
        self.run_step('lock')
        self.run_step('measure')
        printed = self.run_step('score')
        self.assertIn('| shown characters that are right | 50 of 50 (100.0%) | 5 of 5 (100.0%) |', printed)
        self.assertIn('| verdict | reached | reached |', printed)
        self.assertIn('on each of the two): reached', printed)
        for secret in ('AB12', 'made-up.', 'car '):
            self.assertNotIn(secret, printed)
        self.assertEqual(self.run_step('score'), printed)
        with self.assertRaisesRegex(SystemExit, 'read once'):
            self.run_step('measure')

    def test_what_changes_after_the_lock_is_refused(self):
        self.run_step('lock')
        with mock.patch.object(plate_trial.plate_reader, 'SETTINGS', plate_trial.plate_reader.Settings(min_reads=9)), \
                self.assertRaisesRegex(SystemExit, 'changed after the lock'):
            self.run_step('measure')
        self.write_truth(['AB12CD'] * 9 + ['none'])
        for step in ('measure', 'score'):
            with self.assertRaisesRegex(SystemExit, 'changed after the lock'):
                self.run_step(step)

    def test_a_truth_that_is_not_complete_is_refused(self):
        for plates in (['AB12CD'] * 9, ['ab 12'] + ['AB12CD'] * 9):
            self.write_truth(plates)
            with self.assertRaisesRegex(SystemExit, 'truth.csv'):
                self.run_step('lock')

    def test_the_sheets_hold_every_track(self):
        plate_trial.draw_sheets(self.data, plate_trial.read_rows(self.data / 'tracks.csv'))
        self.assertEqual(len(list((self.data / 'sheets').iterdir())), 2)

    def test_refuses_a_data_folder_inside_the_repo(self):
        with self.assertRaisesRegex(SystemExit, 'outside the repo'):
            plate_trial.main(['score', '--data', str(Path(__file__).parent / 'plates')])


if __name__ == '__main__':
    unittest.main()
