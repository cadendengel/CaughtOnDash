"""Tests for the face and plate trial (eval/blur_trial.py). Every clip, mark and area is made up."""

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clip_making import write_clip

sys.path.insert(0, str(Path(__file__).parent / 'eval'))
_spec = importlib.util.spec_from_file_location('blur_trial', Path(__file__).parent / 'eval' / 'blur_trial.py')
blur_trial = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(blur_trial)


def mark(box, kind='plate', readable='1'):
    return {'kind': kind, 'box': box, 'readable': readable}


def area(box, start=0.0, end=1.0, kind='plate'):
    return {'start': start, 'end': end, 'box': box, 'kind': kind}


class CountTests(unittest.TestCase):
    def count(self, marks, areas, t=0.5):
        c = blur_trial.count_picture(marks, areas, 'plate', t)
        return c['readable'], c['covered'], c['partly'], c['wrong']

    def test_share_of_a_box_under_several_areas(self):
        box = (0, 0, 10, 10)
        self.assertEqual(blur_trial.covered_share(box, []), 0)
        self.assertAlmostEqual(blur_trial.covered_share(box, [(0, 0, 5, 10), (0, 0, 5, 10)]), 0.5)
        self.assertAlmostEqual(blur_trial.covered_share(box, [(0, 0, 6, 10), (4, 0, 10, 5)]), 0.8)
        self.assertAlmostEqual(blur_trial.covered_share(box, [(-5, -5, 20, 20)]), 1)

    def test_covered_from_eighty_percent_of_the_box(self):
        box = (0, 0, 10, 10)
        self.assertEqual(self.count([mark(box)], [area((0, 0, 8, 10))]), (1, 1, 0, 0))
        self.assertEqual(self.count([mark(box)], [area((0, 0, 7, 10))]), (1, 0, 1, 0))
        self.assertEqual(self.count([mark(box)], []), (1, 0, 0, 0))

    def test_an_area_of_the_other_kind_or_another_time_covers_nothing(self):
        box = (0, 0, 10, 10)
        self.assertEqual(self.count([mark(box)], [area(box, kind='face'), area(box, 0.6, 1.0)]), (1, 0, 0, 0))

    def test_the_border_between_two_areas_is_covered(self):
        box = (0, 0, 10, 10)
        areas = [area(box, 0.0, 0.333), area(box, 0.333, 1.0)]
        self.assertEqual(self.count([mark(box)], areas, t=1 / 3), (1, 1, 0, 0))

    def test_a_blur_on_nothing_is_wrong_and_on_an_unreadable_mark_is_not(self):
        marks = [mark((0, 0, 10, 10), readable='0'), mark((50, 50, 60, 60), kind='face')]
        areas = [area((5, 5, 15, 15)), area((50, 50, 60, 60)), area((90, 0, 99, 9))]
        self.assertEqual(self.count(marks, areas), (0, 0, 0, 2))

    def test_verdict(self):
        self.assertEqual(blur_trial.verdict(24, 30), 'reached')
        self.assertEqual(blur_trial.verdict(23, 30), 'below 80%')
        self.assertEqual(blur_trial.verdict(29, 29), 'too little to judge')
        self.assertEqual(blur_trial.verdict(0, 0), 'too little to judge')


class PictureTests(unittest.TestCase):
    def test_pictures_fall_between_the_samples(self):
        chosen = blur_trial.picture_frames(900, 30.0)
        self.assertEqual(len(set(chosen)), 9)
        self.assertEqual({index % 6 for index in chosen}, {3})
        self.assertLess(chosen[-1], 900)


class StepTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data, self.drives = Path(folder.name) / 'data', Path(folder.name) / 'drives'
        names = [f'made-up-{number}.mp4' for number in range(6)]
        for name in names:
            write_clip(self.drives / name, seconds=6, fps=10)
        self.data.mkdir()
        (self.data / 'clips.txt').write_text('\n'.join(names) + '\n', encoding='utf-8')
        patched = mock.patch.object(blur_trial, 'MIN_PICTURES', 54)
        patched.start()
        self.addCleanup(patched.stop)

    def run_step(self, command):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            blur_trial.main([command, '--data', str(self.data), '--drives', str(self.drives)])
        return output.getvalue()

    def write_marks(self, *rows):
        blur_trial.write_rows(self.data / 'marks.csv', blur_trial.MARK_FIELDS,
                              [dict(zip(blur_trial.MARK_FIELDS, row)) for row in rows])

    def test_all_steps_and_marks_that_changed_too_late(self):
        self.run_step('pictures')
        shown = blur_trial.read_rows(self.data / 'pictures.csv')
        self.assertEqual(len(shown), 54)
        blur_trial.write_rows(self.data / 'pictures.csv', blur_trial.PICTURE_FIELDS,
                              [dict(row, light='night' if number == 0 else 'day') for number, row in enumerate(shown)])
        rows = [(row['picture'], 'plate', 10, 10, 20, 20, 1, 'a') for row in shown[:40]]
        self.write_marks(*rows)
        self.run_step('draw')
        self.assertEqual(len(list((self.data / 'drawn').iterdir())), 54)

        with mock.patch.object(blur_trial.blur_areas, 'Finder',
                               return_value=lambda _: [('plate', 0.9, (10, 10, 20, 20))]):
            self.run_step('measure')
        printed = self.run_step('score')
        self.assertIn('| plate | all | 6 | 54 | 40 | 5 | 40 | 100% | 0 | 0 | 14 | 0.26 | 0 | reached |', printed)
        self.assertIn('| plate | night | 1 | 1 | 1 | 1 | 1 | 100% | 0 | 0 | 0 | 0.00 | 0 | too little to judge |',
                      printed)
        self.assertIn('| face | all | 6 | 54 | 0 | 0 | 0 | - | 0 | 0 | 0 | 0.00 | 0 | too little to judge |', printed)
        self.assertIn('all light together): not reached', printed)
        self.assertNotIn('made-up', printed)

        with mock.patch.object(blur_trial.blur_areas, 'PAD', 0.5), self.assertRaisesRegex(SystemExit, 'changed'):
            self.run_step('score')
        self.write_marks(*rows[:39])
        for step in ('score', 'measure'):
            with self.assertRaisesRegex(SystemExit, 'changed after the models ran'):
                self.run_step(step)

    def test_refuses_a_listed_clip_that_is_not_there(self):
        (self.data / 'clips.txt').write_text('gone.mp4\n', encoding='utf-8')
        with self.assertRaisesRegex(SystemExit, 'clips.txt'):
            self.run_step('pictures')

    def test_refuses_a_data_folder_inside_the_repo(self):
        with self.assertRaisesRegex(SystemExit, 'outside the repo'):
            blur_trial.main(['pictures', '--data', str(Path(__file__).parent / 'blur-data')])

    def test_refuses_pictures_without_light_and_broken_marks(self):
        self.run_step('pictures')
        self.write_marks()
        with self.assertRaisesRegex(SystemExit, 'light must be day or night'):
            self.run_step('draw')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_peak_memory_is_read(self):
        self.assertGreater(blur_trial.peak_memory_gb(), 0.005)


if __name__ == '__main__':
    unittest.main()
