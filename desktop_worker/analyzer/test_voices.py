"""Tests for where people talk (voices.py)."""

import importlib.util
import sys
import types
import unittest
from unittest import mock

import numpy as np

import voices

REAL = importlib.util.find_spec('silero_vad') and importlib.util.find_spec('torch')


class JoinTests(unittest.TestCase):
    def test_parts_are_ordered_and_short_gaps_joined(self):
        self.assertEqual(voices.join_parts([[5, 6], [0, 2], [2.5, 3], [1, 1.5], [7, 8]]), [[0, 3], [5, 6], [7, 8]])
        self.assertEqual(voices.join_parts([]), [])

    def test_too_many_parts_are_joined_at_the_nearest_and_none_is_dropped(self):
        parts = [[0, 1], [10, 11], [13, 14], [30, 31], [35, 36]]
        self.assertEqual(voices.join_parts(parts, limit=3), [[0, 1], [10, 14], [30, 36]])
        even = [[10 * n, 10 * n + 1] for n in range(500)]
        joined = voices.join_parts(even)
        self.assertLessEqual(len(joined), voices.MAX_PARTS)
        self.assertTrue(all(any(a <= start and end <= b for a, b in joined) for start, end in even))


class FindTests(unittest.TestCase):
    def test_a_missing_package_is_named(self):
        with mock.patch.dict(sys.modules, {'silero_vad': None}), \
                self.assertRaisesRegex(voices.NoVoiceFinder, 'requirements.txt'):
            voices.load()

    def test_times_are_seconds_rounded_outwards_with_the_fixed_settings(self):
        asked = {}

        def timestamps(samples, model, **settings):
            asked.update(settings)
            return [{'start': 16100, 'end': 32100}, {'start': 40000, 'end': 48000}, {'start': 160000, 'end': 176000}]

        silero = types.SimpleNamespace(get_speech_timestamps=timestamps)
        torch = types.SimpleNamespace(from_numpy=lambda samples: samples)
        with mock.patch.dict(sys.modules, {'silero_vad': silero, 'torch': torch}):
            found = voices.find(np.zeros(10), model=object())
        self.assertEqual(found, [[1.0, 3.0], [10.0, 11.0]])
        self.assertEqual(asked, {'sampling_rate': 16000, 'threshold': 0.3, 'speech_pad_ms': 300})

    @unittest.skipUnless(REAL, 'silero-vad and torch are not installed')
    def test_the_real_model_finds_nobody_in_silence_or_a_tone(self):
        model = voices.load()
        tone = 0.3 * np.sin(2 * np.pi * 440 * np.arange(3 * voices.RATE) / voices.RATE)
        for samples in (np.zeros(3 * voices.RATE), tone, np.zeros(0)):
            self.assertEqual(voices.find(samples, model), [])


if __name__ == '__main__':
    unittest.main()
