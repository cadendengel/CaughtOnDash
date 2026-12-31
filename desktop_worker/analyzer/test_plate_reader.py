"""Tests for reading plates (plate_reader.py). Every plate and read is made up; no model is loaded."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import blur_areas
import plate_reader
from clip_making import write_clip

SETTINGS = plate_reader.Settings(min_width=35, min_reads=3, min_probability=0.9, min_agreement=0.6)


def read(text, probability=1.0, unsure=()):
    """The model's answer for one picture; places in `unsure` get only 0.5."""
    answer = np.zeros((10, 37), np.float32)
    for place, character in enumerate(text.ljust(10, '_')):
        value = 0.5 if place in unsure else probability
        answer[place] = (1 - value) / 36
        answer[place, plate_reader.ALPHABET.index(character)] = value
    return answer


class VoteTests(unittest.TestCase):
    def vote(self, *reads):
        return plate_reader.vote(np.stack(reads), SETTINGS)

    def test_reads_that_agree_give_the_text(self):
        self.assertEqual(self.vote(*[read('AB12CD')] * 3), 'AB12CD')

    def test_a_character_with_a_low_probability_is_in_doubt(self):
        self.assertEqual(self.vote(*[read('AB12CD', unsure=(2,))] * 3), 'AB?2CD')

    def test_a_character_the_reads_differ_on_is_in_doubt(self):
        self.assertEqual(self.vote(read('AB12CD'), read('AB12CD'), read('A812CD'), read('A812CD')), 'A?12CD')

    def test_the_most_common_length_wins_and_the_others_count_against_it(self):
        self.assertEqual(self.vote(*[read('AB12CD')] * 3, read('B12CD')), 'AB12CD')
        self.assertEqual(self.vote(*[read('AB12CD')] * 3, *[read('B12CD')] * 2, read('AB12')), '??????')

    def test_too_few_reads_show_nothing(self):
        self.assertEqual(self.vote(*[read('AB12CD')] * 2), '??????')
        self.assertEqual(plate_reader.vote([], SETTINGS), '')

    def test_padding_is_never_shown(self):
        self.assertEqual(self.vote(*[read('AB_2CD')] * 3), 'AB?2CD')
        self.assertEqual(self.vote(*[read('')] * 3), '')

    def test_a_reading_needs_four_certain_characters(self):
        def settle(unsure, widths=(50, 50, 50)):
            return plate_reader.settle([read('AB12CD', unsure=unsure)] * 3, widths, SETTINGS)
        self.assertEqual(settle((0, 1)), '??12CD')
        self.assertEqual(settle((0, 1, 2)), '')
        self.assertEqual(settle((), widths=(50, 50, 34)), '')


class FollowTests(unittest.TestCase):
    def sample(self, boxes, **options):
        finds = iter(boxes)
        sampler = plate_reader.PlateSampler(lambda _: next(finds), 30.0, **options)
        for number in range(len(boxes)):
            frame = np.full((720, 1280, 3), number, np.uint8)
            sampler.take(number * sampler.step, frame)
        return sampler.plates()

    def test_two_plates_keep_their_own_pictures(self):
        left, right = ('plate', 0.9, (100, 300, 160, 320)), ('plate', 0.9, (900, 300, 980, 330))
        plates = self.sample([[left, right], [right, left], [left, right]])
        self.assertEqual([{p['crop'].shape[1] for p in plate} for plate in plates], [{60}, {80}])
        self.assertEqual([len(plate) for plate in plates], [3, 3])

    def test_only_the_clearest_pictures_are_kept_clearest_first(self):
        boxes = [[('plate', 0.9, (100, 300, 160 + number, 320))] for number in range(20)]
        [plate] = self.sample(boxes)
        self.assertEqual([p['crop'].shape[1] for p in plate], list(range(79, 64, -1)))
        self.assertEqual(plate[0]['t_seconds'], 3.8)
        self.assertEqual(int(plate[0]['crop'][0, 0, 0]), 19)

    def test_small_plates_and_plates_at_the_edge_are_left_out(self):
        self.assertEqual(self.sample([[('plate', 0.9, (100, 300, 130, 310))]]), [])
        self.assertEqual(self.sample([[('plate', 0.9, (1, 300, 80, 330))]]), [])
        self.assertEqual(self.sample([[('plate', 0.9, (1200, 300, 1279, 330))]]), [])

    def test_it_stops_looking_when_the_time_is_up(self):
        sampler = plate_reader.PlateSampler(lambda _: [], 30.0, max_seconds=-1)
        self.assertFalse(sampler.wants(0))
        self.assertEqual(sampler.stopped_at, 0.0)
        self.assertTrue(plate_reader.PlateSampler(lambda _: [], 30.0).wants(6 * 5000))

    def test_time_that_runs_out_after_the_last_picture_is_not_an_early_stop(self):
        sampler = plate_reader.PlateSampler(lambda _: [], 30.0)
        self.assertTrue(sampler.wants(0))
        sampler._deadline = 0
        self.assertFalse(any(sampler.wants(index) for index in range(1, 6)))
        self.assertIsNone(sampler.stopped_at)
        self.assertFalse(sampler.wants(6))
        self.assertEqual(sampler.stopped_at, 0.2)


class ScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.clip = write_clip(self.folder / 'made-up.mp4', seconds=2, fps=10)
        self.output = self.folder / 'out'

    def run_main(self, reader, *extra):
        finder = mock.Mock(plates=lambda _: [('plate', 0.9, (10, 10, 50, 30))])
        printed = io.StringIO()
        with mock.patch.object(blur_areas, 'Finder', return_value=finder) as made, \
                mock.patch.object(plate_reader, 'Reader', return_value=reader), \
                contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            code = plate_reader.main([str(self.clip), '--models', str(self.folder), '--output', str(self.output),
                                      *extra])
        self.assertIs(made.call_args.kwargs['faces'], False)
        return code, printed.getvalue()

    def test_writes_the_reading_and_its_picture_and_prints_a_count(self):
        code, printed = self.run_main(lambda crops: np.stack([read('AB12CD')] * len(crops)))
        self.assertEqual((code, printed), (0, '1 readings written\n'))
        result = json.loads((self.output / 'result.json').read_text(encoding='utf-8'))
        self.assertEqual(result, {'plates': [
            {'text': 'AB12CD', 't_seconds': 0.0, 'picture': 'plate-1.jpg'}]})
        self.assertEqual((self.output / 'plate-1.jpg').read_bytes()[:2], b'\xff\xd8')

    def test_a_clip_that_was_not_looked_at_to_its_end_says_how_far(self):
        # A picture every 0.2 s: the time is up at the fourth one.
        with mock.patch.object(plate_reader.time, 'monotonic', side_effect=[0, 1, 2, 3, 10 ** 6]):
            code, _ = self.run_main(lambda crops: np.stack([read('AB12CD')] * len(crops)))
        self.assertEqual(code, 0)
        result = json.loads((self.output / 'result.json').read_text(encoding='utf-8'))
        self.assertEqual(result['checked_seconds'], 0.6)

    def test_only_the_ten_clearest_are_returned_in_order_of_time(self):
        def plate(number):
            return [{'clearness': number, 't_seconds': 20.0 - number, 'crop': np.zeros((20, 50, 3), np.uint8),
                     'picture': None}] * plate_reader.SETTINGS.min_reads
        with mock.patch.object(plate_reader, 'follow_plates', return_value=([plate(n) for n in range(12)], None)):
            readings, _ = plate_reader.read_clip(self.clip, None,
                                                 lambda crops: np.stack([read('AB12CD')] * len(crops)))
        self.assertEqual([r['clearness'] for r in readings], list(range(11, 1, -1)))

    def test_an_error_never_prints_what_was_read(self):
        def broken(crops):
            raise ValueError('AB12CD')
        code, printed = self.run_main(broken)
        self.assertEqual(code, 1)
        self.assertIn('ValueError', printed)
        self.assertNotIn('AB12CD', printed)
        self.assertFalse(self.output.exists())

    def test_an_unreadable_clip_is_an_error(self):
        self.clip.write_bytes(b'not a video')
        self.assertEqual(self.run_main(None)[0], 1)

    def test_what_is_missing_has_its_own_exit_code_and_the_face_model_is_not_needed(self):
        command = ['--check', '--models', str(self.folder)]
        for present, named in (((), blur_areas.PLATE_MODEL), ((blur_areas.PLATE_MODEL,), plate_reader.READER_MODEL)):
            for name in present:
                (self.folder / name).touch()
            printed = io.StringIO()
            with mock.patch.dict(sys.modules, {'onnxruntime': mock.MagicMock(), 'onnx': None}), \
                    mock.patch.object(blur_areas, 'start_session'), contextlib.redirect_stderr(printed):
                self.assertEqual(plate_reader.main(command), blur_areas.EXIT_NOT_INSTALLED)
            self.assertIn(named, printed.getvalue())


if __name__ == '__main__':
    unittest.main()
