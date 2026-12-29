"""Tests for naming sounds (sounds.py). No torch: the model is never loaded here."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import moments
import sounds


def windows(*rows):
    """[(start, horn score), ...] as sounds.scores returns them."""
    return [[start, {'horn': score}] for start, score in rows]


class NamingTests(unittest.TestCase):
    def test_neighbouring_windows_are_one_sound_at_the_centre_of_the_strongest(self):
        found = sounds.name_sounds(
            windows((0, 0.1), (10, 0.6), (11, 0.81), (12, 0.5), (13, 0.49), (20, 0.7)), ['horn'])
        self.assertEqual(found, [
            {'sound': 'horn', 't_seconds': 12.0, 'score': 0.81},
            {'sound': 'horn', 't_seconds': 21.0, 'score': 0.7},
        ])

    def test_only_the_sounds_asked_for_are_named(self):
        scored = [[0, {'horn': 0.9, 'siren': 0.9, 'speech': 0.99}]]
        self.assertEqual([item['sound'] for item in sounds.name_sounds(scored, ['siren'])], ['siren'])
        self.assertEqual(sounds.name_sounds(scored, []), [])

    def test_a_score_that_is_not_a_number_names_nothing(self):
        self.assertEqual(sounds.name_sounds(windows((0, float('nan'))), ['horn']), [])

    def test_the_strongest_are_kept_over_the_limit_and_listed_by_time(self):
        rows = [(3 * i, 0.5 + i / 1000) for i in range(sounds.MAX_ITEMS + 5)]
        found = sounds.name_sounds(windows(*rows), ['horn'])
        self.assertEqual(len(found), sounds.MAX_ITEMS)
        self.assertEqual(found[0]['t_seconds'], 3 * 5 + 1)
        self.assertEqual([i['t_seconds'] for i in found], sorted(i['t_seconds'] for i in found))

    def test_no_class_about_a_person_is_read(self):
        # AudioSet numbers its human sounds 0 to 71.
        self.assertTrue(all(number > 71 for numbers in sounds.CLASSES.values() for number in numbers))


class WindowTests(unittest.TestCase):
    def test_windows_reach_the_end_of_the_sound(self):
        rate = sounds.RATE
        self.assertEqual(sounds.window_starts(0), [])
        self.assertEqual(sounds.window_starts(rate // 2), [0])
        self.assertEqual(sounds.window_starts(2 * rate), [0])
        self.assertEqual(sounds.window_starts(5 * rate), [0, 1, 2, 3])
        self.assertEqual(sounds.window_starts(5 * rate + 1), [0, 1, 2, 3, 4])


class LoadTests(unittest.TestCase):
    def test_a_missing_model_file_is_a_reason_and_not_a_download(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(sounds, '__file__', str(Path(tmp) / 'sounds.py')):
            self.assertEqual(sounds.load_model(), (None, 'sound model not installed'))

    def test_importing_sounds_does_not_import_torch(self):
        code = "import sys, sounds; sys.exit('torch' in sys.modules or 'numpy' in sys.modules)"
        self.assertEqual(subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent).returncode, 0)


class FindTests(unittest.TestCase):
    def test_only_sounds_that_passed_the_trial_are_reported(self):
        scored = [[0, dict.fromkeys(sounds.CLASSES, 0.9)]]
        with mock.patch.object(sounds, 'load_model', return_value=(object(), None)), \
                mock.patch.object(moments, 'read_audio', return_value=[0.0]) as read, \
                mock.patch.object(sounds, 'scores', return_value=scored):
            found = sounds.find('clip.mp4')
        read.assert_called_once_with('clip.mp4', sounds.RATE)
        self.assertTrue(found['available'])
        self.assertEqual({item['sound'] for item in found['items']}, set(sounds.NAMED))


class ReadAudioTests(unittest.TestCase):
    def test_the_rate_is_16_khz_unless_asked_for(self):
        done = mock.Mock(returncode=0, stdout=b'\0' * 8)
        with mock.patch.object(moments.shutil, 'which', return_value='ffmpeg'), \
                mock.patch.object(moments.subprocess, 'run', return_value=done) as run:
            moments.read_audio('clip.mp4')
            moments.read_audio('clip.mp4', sounds.RATE)
        rates = [call.args[0][call.args[0].index('-ar') + 1] for call in run.call_args_list]
        self.assertEqual(rates, ['16000', '32000'])


if __name__ == '__main__':
    unittest.main()
