"""Tests for candidate-moment scoring.

Synthetic audio and shift series, so these need no video, no ffmpeg and no
model. The numbers in the fusion tests are the ones measured on the
2026-09-26 collision clip.
"""

import contextlib
import unittest
from unittest import mock

import numpy as np

import moments

RATE = moments.AUDIO_RATE


def _noise(seconds: float, level: float = 0.1, seed: int = 0):
    return np.random.default_rng(seed).uniform(-level, level, int(seconds * RATE)).astype(np.float32)


def _audio(t: float, rise_db: float, strength: float) -> dict:
    return {'t_seconds': t, 'peak_dbfs': -12.7, 'local_median_dbfs': -12.7 - rise_db,
            'rise_db': rise_db, 'strength': strength}


def _jolt(t: float, z: float, strength: float) -> dict:
    return {'t_seconds': t, 'jerk_px': 1.2, 'z': z, 'strength': strength}


def _vision(t: float, risk_prob: float = 0.9, strength: float = 1.0) -> dict:
    # Built by hand, in the shape risk.risk_peaks returns: no model needed.
    return {'t_seconds': t, 'risk_prob': risk_prob, 'strength': strength}


class AudioTests(unittest.TestCase):
    def test_a_bang_in_steady_noise_is_found_where_it_happened(self):
        samples = _noise(10)
        samples[int(6.0 * RATE):int(6.02 * RATE)] = 0.9
        events = moments.audio_rises(samples)
        strongest = max(events, key=lambda e: e['rise_db'])
        self.assertAlmostEqual(strongest['t_seconds'], 6.0, places=1)
        self.assertGreater(strongest['rise_db'], moments.AUDIO_FULL_RISE_DB)
        self.assertEqual(strongest['strength'], 1.0)

    def test_steady_noise_alone_raises_nothing_strong(self):
        events = moments.audio_rises(_noise(10))
        self.assertTrue(all(e['strength'] < 0.3 for e in events))

    def test_loud_but_steady_audio_is_not_an_event(self):
        # Wind or road roar: loud throughout, so never loud relative to itself.
        events = moments.audio_rises(_noise(10, level=0.8))
        self.assertTrue(all(e['strength'] < 0.3 for e in events))

    def test_silence_is_no_audio_rather_than_no_events(self):
        self.assertEqual(moments.audio_rises(np.zeros(RATE * 5, dtype=np.float32)), [])
        self.assertEqual(moments.audio_rises(np.zeros(10, dtype=np.float32)), [])

    def test_missing_audio_is_unavailable(self):
        self.assertEqual(moments.audio_signal(None), 'unavailable')
        self.assertEqual(moments.audio_signal(np.array([], dtype=np.float32)), 'unavailable')

    def test_a_muted_or_near_silent_track_is_silent(self):
        self.assertEqual(moments.audio_signal(np.zeros(5 * RATE, dtype=np.float32)), 'silent')
        self.assertEqual(moments.audio_signal(_noise(5, level=0.0005)), 'silent')   # about -66 dBFS
        self.assertEqual(moments.audio_signal(np.zeros(10, dtype=np.float32)), 'silent')

    def test_road_noise_is_measured(self):
        self.assertEqual(moments.audio_signal(_noise(5, level=0.1)), 'measured')

    def test_a_silent_track_never_has_audio_rises(self):
        for samples in (np.zeros(5 * RATE, dtype=np.float32), _noise(5, level=0.0005),
                        _noise(5, level=0.0009, seed=3), np.zeros(10, dtype=np.float32)):
            self.assertEqual(moments.audio_signal(samples), 'silent')
            self.assertEqual(moments.audio_rises(samples), [])


class JoltTests(unittest.TestCase):
    def _shifts(self, spikes=(), response=0.5):
        rng = np.random.default_rng(1)
        rows = [(i / 10, float(rng.normal(0, 0.05)), float(rng.normal(0, 0.05)), response) for i in range(300)]
        for index, size in spikes:
            t, dx, dy, r = rows[index]
            rows[index] = (t, dx + size, dy + size, r)
        return rows

    def test_a_sudden_shift_is_found(self):
        events = moments.jolt_scores(self._shifts(spikes=[(150, 1.5)]))
        strongest = max(events, key=lambda e: e['z'])
        # A one-sample spike changes the shift twice -- into it and out of it.
        self.assertLessEqual(abs(strongest['t_seconds'] - 15.0), 0.1 + 1e-9)
        self.assertEqual(strongest['strength'], 1.0)

    def test_smooth_driving_raises_nothing_strong(self):
        self.assertTrue(all(e['strength'] < 0.5 for e in moments.jolt_scores(self._shifts())))

    def test_unreliable_correlations_are_ignored(self):
        # A vehicle filling the frame: large "shifts" nobody should trust.
        self.assertEqual(moments.jolt_scores(self._shifts(spikes=[(150, 5)], response=0.05)), [])


class FusionTests(unittest.TestCase):
    def test_the_collision_agrees_on_both_signals(self):
        found = moments.find_moments([_audio(26.1, 6.6, 0.717)], [_jolt(26.2, 15.2, 1.0)])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['t_seconds'], 26.1)  # the audio locates it more precisely
        self.assertIn('both signals agree within a second', found[0]['reasons'])

    def test_the_car_carrier_pass_is_below_the_bar_but_still_possible(self):
        audio, jolt = [_audio(15.7, 3.5, 0.1)], [_jolt(16.5, 9.2, 0.65)]
        self.assertEqual(moments.find_moments(audio, jolt), [])
        possible = moments.find_moments(audio, jolt, 3, moments.MIN_POSSIBLE_SCORE)
        self.assertEqual([m['t_seconds'] for m in possible], [15.7])

    def test_signals_more_than_a_second_apart_do_not_combine(self):
        self.assertEqual(moments.find_moments([_audio(10.0, 5, 0.4)], [_jolt(12.0, 9, 0.6)]), [])

    def test_one_signal_alone_is_only_possible(self):
        # The production corpus: every jolt-only "moment" was a turn, a bump, a
        # cut or a stutter. The collision's jolt with its sound stripped is
        # still listed -- as worth a glance, not as a moment.
        self.assertEqual(moments.find_moments([], [_jolt(26.2, 15.2, 1.0)]), [])
        possible = moments.find_moments([], [_jolt(26.2, 15.2, 1.0)], 3, moments.MIN_POSSIBLE_SCORE)
        self.assertEqual([(m['t_seconds'], m['score']) for m in possible], [(26.2, 0.7)])
        # And a loud sound alone -- a TikTok end-card jingle -- likewise.
        self.assertEqual(moments.find_moments([_audio(7.6, 10.6, 1.0)], []), [])

    def test_the_collision_still_scores_high(self):
        found = moments.find_moments([_audio(26.1, 6.6, 0.717)], [_jolt(26.2, 15.2, 1.0)])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(26.1, 0.91)])

    def test_nearby_candidates_collapse_to_the_strongest(self):
        # 21.5 is backed by both signals and outscores 20.0, three seconds or
        # less away, which is dropped rather than reported as a second moment.
        audio = [_audio(20.0, 5, 0.5), _audio(21.5, 6, 0.6), _audio(40.0, 8, 0.9)]
        jolt = [_jolt(21.4, 12, 1.0), _jolt(40.2, 12, 1.0)]
        found = moments.find_moments(audio, jolt)
        self.assertEqual([m['t_seconds'] for m in found], [21.5, 40.0])

    def test_possible_list_skips_what_was_already_reported(self):
        audio = [_audio(20.0, 8, 1.0), _audio(21.0, 4, 0.55)]
        jolt = [_jolt(20.1, 12, 1.0)]
        reported = moments.find_moments(audio, jolt)
        possible = moments.find_moments(audio, jolt, 3, moments.MIN_POSSIBLE_SCORE, exclude=reported)
        self.assertEqual(possible, [])

    def test_at_most_max_moments_ordered_by_time(self):
        times = (50.0, 10.0, 30.0)
        found = moments.find_moments([_audio(t, 8, 1.0) for t in times], [_jolt(t, 12, 1.0) for t in times],
                                     max_moments=2)
        self.assertEqual(len(found), 2)
        self.assertEqual(found, sorted(found, key=lambda m: m['t_seconds']))


class RankCandidatesTests(unittest.TestCase):
    def test_the_collision_is_a_moment_on_dashcam_footage_and_only_possible_otherwise(self):
        audio, jolt = [_audio(26.1, 6.6, 0.717)], [_jolt(26.2, 15.2, 1.0)]
        found, possible = moments.rank_candidates(audio, jolt, True)
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(26.1, 0.91)])
        self.assertEqual(possible, [])
        found, possible = moments.rank_candidates(audio, jolt, False)
        self.assertEqual(found, [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in possible], [(26.1, 0.91)])

    def test_dashcam_is_the_default(self):
        audio, jolt = [_audio(26.1, 6.6, 0.717)], [_jolt(26.2, 15.2, 1.0)]
        self.assertEqual(moments.rank_candidates(audio, jolt), moments.rank_candidates(audio, jolt, True))

    def test_a_weak_candidate_is_possible_either_way(self):
        audio, jolt = [_audio(15.7, 3.5, 0.1)], [_jolt(16.5, 9.2, 0.65)]
        on_dashcam = moments.rank_candidates(audio, jolt, True)
        self.assertEqual(on_dashcam[0], [])
        self.assertEqual([m['t_seconds'] for m in on_dashcam[1]], [15.7])
        self.assertEqual(moments.rank_candidates(audio, jolt, False), on_dashcam)

    def test_no_signals_means_nothing_either_way(self):
        self.assertEqual(moments.rank_candidates([], [], True), ([], []))
        self.assertEqual(moments.rank_candidates([], [], False), ([], []))

    def test_demoted_list_is_the_strongest_few(self):
        times = (10.0, 30.0, 50.0, 70.0, 90.0)
        audio = [_audio(t, 8, 1.0) for t in times]
        jolt = [_jolt(t, 12, 1.0) for t in times]
        found, possible = moments.rank_candidates(audio, jolt, False)
        self.assertEqual(found, [])
        self.assertEqual(len(possible), moments.MAX_POSSIBLE)


class VisionFusionTests(unittest.TestCase):
    """The video model's risk peaks as a third signal: agreement is a moment,
    vision alone is only possible."""

    # Every audio/jolt input of the fusion and ranking tests above.
    EXISTING_INPUTS = [
        ([_audio(26.1, 6.6, 0.717)], [_jolt(26.2, 15.2, 1.0)]),
        ([_audio(15.7, 3.5, 0.1)], [_jolt(16.5, 9.2, 0.65)]),
        ([_audio(10.0, 5, 0.4)], [_jolt(12.0, 9, 0.6)]),
        ([], [_jolt(26.2, 15.2, 1.0)]),
        ([_audio(7.6, 10.6, 1.0)], []),
        ([_audio(20.0, 5, 0.5), _audio(21.5, 6, 0.6), _audio(40.0, 8, 0.9)],
         [_jolt(21.4, 12, 1.0), _jolt(40.2, 12, 1.0)]),
        ([_audio(20.0, 8, 1.0), _audio(21.0, 4, 0.55)], [_jolt(20.1, 12, 1.0)]),
        ([_audio(t, 8, 1.0) for t in (50.0, 10.0, 30.0)], [_jolt(t, 12, 1.0) for t in (50.0, 10.0, 30.0)]),
        ([_audio(t, 8, 1.0) for t in (10.0, 30.0, 50.0, 70.0, 90.0)],
         [_jolt(t, 12, 1.0) for t in (10.0, 30.0, 50.0, 70.0, 90.0)]),
        ([], []),
    ]

    def test_no_vision_changes_nothing(self):
        for audio, jolt in self.EXISTING_INPUTS:
            for args in ((), (3, moments.MIN_POSSIBLE_SCORE)):
                omitted = moments.find_moments(audio, jolt, *args)
                self.assertEqual(omitted, moments.find_moments(audio, jolt, *args, vision=()))
                self.assertTrue(all(m['vision'] is None for m in omitted))
                self.assertFalse(any('video model' in r for m in omitted for r in m['reasons']))
            for dashcam in (True, False):
                self.assertEqual(moments.rank_candidates(audio, jolt, dashcam),
                                 moments.rank_candidates(audio, jolt, dashcam, vision=()))

    def test_vision_is_keyword_only(self):
        with self.assertRaises(TypeError):
            moments.find_moments([], [], 2, 0.75, (), [_vision(12.0)])
        with self.assertRaises(TypeError):
            moments.rank_candidates([], [], True, [_vision(12.0)])

    def test_vision_plus_sound_is_a_moment(self):
        found = moments.find_moments([_audio(26.1, 6.6, 0.7)], [], vision=[_vision(27.5)])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(26.1, 0.91)])
        self.assertEqual(found[0]['vision'], _vision(27.5))
        self.assertIsNone(found[0]['jolt'])
        self.assertIn('video model risk 0.90 at 27.5s', found[0]['reasons'])
        self.assertIn('the video model agrees with the sound', found[0]['reasons'])
        self.assertNotIn('both signals agree within a second', found[0]['reasons'])

    def test_vision_plus_jolt_is_a_moment(self):
        found = moments.find_moments([], [_jolt(40.2, 12, 0.7)], vision=[_vision(41.0)])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(40.2, 0.91)])
        self.assertIn('the video model agrees with the camera jolt', found[0]['reasons'])

    def test_all_three_agreeing(self):
        found = moments.find_moments([_audio(26.1, 6.6, 0.7)], [_jolt(26.2, 15.2, 1.0)],
                                     vision=[_vision(25.0, risk_prob=0.8)])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(26.1, 0.973)])
        reasons = found[0]['reasons']
        self.assertIn('video model risk 0.80 at 25.0s', reasons)
        self.assertIn('both signals agree within a second', reasons)
        self.assertIn('the video model agrees with the sound and camera jolt', reasons)
        self.assertNotIn('the video model agrees with the sound', reasons)

    def test_vision_alone_is_only_possible(self):
        self.assertEqual(moments.rank_candidates([], [], True, vision=[_vision(12.0)]),
                         ([], [{'t_seconds': 12.0, 'score': 0.7, 'audio': None, 'jolt': None,
                                'vision': _vision(12.0), 'reasons': ['video model risk 0.90 at 12.0s']}]))

    def test_vision_is_capped_like_the_others(self):
        found = moments.find_moments([], [], 3, moments.MIN_POSSIBLE_SCORE, vision=[_vision(12.0, 0.99, 1.0)])
        self.assertEqual(found[0]['score'], moments.SINGLE_SIGNAL_MAX)

    def test_vision_agrees_within_two_seconds_not_more(self):
        within = moments.find_moments([_audio(10.0, 6, 0.7)], [], vision=[_vision(12.0)])
        self.assertEqual([m['t_seconds'] for m in within], [10.0])
        audio, vision = [_audio(10.0, 6, 0.7)], [_vision(13.1)]
        self.assertEqual(moments.find_moments(audio, [], vision=vision), [])
        found, possible = moments.rank_candidates(audio, [], True, vision=vision)
        self.assertEqual(found, [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in possible], [(10.0, 0.7), (13.1, 0.7)])

    def test_sound_and_jolt_still_agree_within_one_second(self):
        # Vision's wider window does not widen the other two.
        self.assertEqual(moments.find_moments([_audio(10.0, 6, 0.7)], [_jolt(11.5, 12, 0.7)]), [])

    def test_sound_and_jolt_without_vision_are_still_a_moment(self):
        found = moments.find_moments([_audio(26.1, 6.6, 0.717)], [_jolt(26.2, 15.2, 1.0)], vision=[])
        self.assertEqual([(m['t_seconds'], m['score'], m['vision']) for m in found], [(26.1, 0.91, None)])

    def test_not_dashcam_footage_demotes_vision_agreement(self):
        audio, vision = [_audio(26.1, 6.6, 0.7)], [_vision(27.5)]
        found, possible = moments.rank_candidates(audio, [], False, vision=vision)
        self.assertEqual(found, [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in possible], [(26.1, 0.91)])
        self.assertEqual(possible[0]['vision'], _vision(27.5))


def _near(t: float, kind: str = 'closing', strength: float = 1.0, label: str = 'car') -> dict:
    # Built by hand, in the shape tracking.near_miss_events returns.
    event = {'t_seconds': t, 'kind': kind, 'label': label, 'track_id': 7, 'frame_share': 0.2,
             'strength': strength}
    if kind == 'closing':
        event['ttc_seconds'] = 0.9
    return event


class NearMissFusionTests(unittest.TestCase):
    """Near-misses from the tracks as another capped signal: with the sound or
    the jolt they make a moment, alone they are only possible."""

    def test_no_near_miss_changes_nothing(self):
        for audio, jolt in VisionFusionTests.EXISTING_INPUTS:
            for args in ((), (3, moments.MIN_POSSIBLE_SCORE)):
                omitted = moments.find_moments(audio, jolt, *args)
                self.assertEqual(omitted, moments.find_moments(audio, jolt, *args, near_miss=()))
                self.assertEqual(omitted, moments.find_moments(audio, jolt, *args, near_miss=[]))
                self.assertTrue(all('near_miss' not in m for m in omitted))
            for dashcam in (True, False):
                self.assertEqual(moments.rank_candidates(audio, jolt, dashcam),
                                 moments.rank_candidates(audio, jolt, dashcam, near_miss=[]))

    def test_near_miss_is_keyword_only(self):
        with self.assertRaises(TypeError):
            moments.rank_candidates([], [], True, (), [_near(12.0)])

    def test_a_near_miss_alone_is_only_possible(self):
        line = 'car closing fast at 12.0s: time to collision about 0.9 s from how fast it grew'
        self.assertEqual(moments.rank_candidates([], [], near_miss=[_near(12.0)]),
                         ([], [{'t_seconds': 12.0, 'score': 0.7, 'audio': None, 'jolt': None, 'vision': None,
                                'near_miss': _near(12.0), 'reasons': [line]}]))

    def test_a_near_miss_with_a_jolt_is_a_moment(self):
        found, possible = moments.rank_candidates([], [_jolt(12.3, 12, 1.0)], near_miss=[_near(12.0)])
        self.assertEqual(possible, [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(12.3, 0.91)])
        self.assertEqual(found[0]['near_miss'], _near(12.0))
        reasons = found[0]['reasons']
        self.assertIn('car closing fast at 12.0s: time to collision about 0.9 s from how fast it grew', reasons)
        self.assertIn('both signals agree within a second', reasons)

    def test_a_near_miss_with_the_sound_is_a_moment_timed_by_the_sound(self):
        found = moments.find_moments([_audio(20.5, 6, 0.7)], [], near_miss=[_near(20.2, 'vanished_close')])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(20.5, 0.91)])
        self.assertIsNone(found[0]['jolt'])
        self.assertIn('car close ahead vanished abruptly at 20.2s', found[0]['reasons'])
        self.assertIn('both signals agree within a second', found[0]['reasons'])

    def test_a_near_miss_more_than_a_second_away_does_not_agree(self):
        found, possible = moments.rank_candidates([], [_jolt(12.3, 12, 0.7)], near_miss=[_near(13.5)])
        self.assertEqual(found, [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in possible], [(12.3, 0.7)])
        self.assertIsNone(possible[0]['near_miss'])

    def test_all_three_signals_agreeing_say_so(self):
        found = moments.find_moments([_audio(26.1, 6.6, 0.7)], [_jolt(26.2, 15.2, 1.0)],
                                     near_miss=[_near(25.6, 'cut_in', 0.5, 'truck')])
        self.assertEqual([(m['t_seconds'], m['score']) for m in found], [(26.1, 0.955)])
        reasons = found[0]['reasons']
        self.assertIn('truck cut into the lane ahead at 25.6s', reasons)
        self.assertIn('all three signals agree within a second', reasons)
        self.assertNotIn('both signals agree within a second', reasons)

    def test_the_strongest_near_miss_in_reach_is_kept(self):
        found = moments.find_moments([], [_jolt(12.0, 12, 0.7)],
                                     near_miss=[_near(11.5, strength=0.4), _near(12.5, 'cut_in', 0.9)])
        self.assertEqual(found[0]['near_miss']['kind'], 'cut_in')

    def test_not_dashcam_footage_demotes_near_miss_agreement(self):
        found, possible = moments.rank_candidates([], [_jolt(12.3, 12, 1.0)], False, near_miss=[_near(12.0)])
        self.assertEqual(found, [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in possible], [(12.3, 0.91)])

    def test_the_reason_lines(self):
        self.assertEqual(moments.describe_near_miss(_near(12.0)),
                         'car closing fast at 12.0s: time to collision about 0.9 s from how fast it grew')
        self.assertEqual(moments.describe_near_miss(_near(8.4, 'cut_in', label='truck')),
                         'truck cut into the lane ahead at 8.4s')
        self.assertEqual(moments.describe_near_miss(_near(20.2, 'vanished_close')),
                         'car close ahead vanished abruptly at 20.2s')


class CorpusFailureModeTests(unittest.TestCase):
    """The false alarms found reviewing the production corpus, one each."""

    def test_the_first_second_and_last_half_second_are_ignored(self):
        events = [_jolt(t, 12, 1.0) for t in (0.2, 0.4, 0.9, 1.2, 23.4, 23.7)]
        kept = moments.usable_events(events, duration=24.0, cuts=[])
        self.assertEqual([e['t_seconds'] for e in kept], [1.2, 23.4])

    def test_events_beside_a_scene_cut_are_ignored(self):
        events = [_jolt(5.81, 43.7, 1.0), _audio(7.6, 10.6, 1.0), _jolt(12.0, 12, 1.0)]
        kept = moments.usable_events(events, duration=20.0, cuts=[5.9, 7.7])
        self.assertEqual([e['t_seconds'] for e in kept], [12.0])

    def test_no_jerk_is_measured_across_a_gap(self):
        # Steady motion, then a sample dropped (duplicate, cut or unreliable
        # pair), then steady motion in another direction. Compared across the
        # gap that would look like a jolt; it is not measured.
        before = [(i / 10, 1.0, 0.0, 0.5) for i in range(20)]
        after = [(3.0 + i / 10, -3.0, 2.0, 0.5) for i in range(20)]
        self.assertEqual(moments.jolt_scores(before + after), [])

    def test_the_burst_window_shifts_at_the_edges(self):
        self.assertEqual(moments.burst_window(0.3, 24.0), (0.0, 2.0))      # not 0.0 repeated
        self.assertEqual(moments.burst_window(12.0, 24.0), (11.0, 13.0))
        self.assertEqual(moments.burst_window(23.8, 24.0), (22.0, 24.0))
        self.assertEqual(moments.burst_window(0.5, 1.2), (0.0, 1.2))


class _Box:
    def __init__(self, cls, conf, xyxy):
        self.cls, self.conf = cls, conf
        self.xyxy = np.array([xyxy], dtype=float)


class _Prediction:
    names = {0: 'car', 1: 'truck', 2: 'person'}

    def __init__(self, boxes):
        self.boxes = boxes


class _FakeModel:
    """Stands in for YOLO: a truck that grows as the clip goes on, plus a
    person bigger than anything, who must be ignored. Takes a list of frames,
    as closest_approach sends them, and records each call's size and options."""

    def __init__(self):
        self.frames = 0
        self.calls = []   # (number of frames, keyword arguments) per call

    def predict(self, frames, **kwargs):
        self.calls.append((len(frames), kwargs))
        predictions = []
        for frame in frames:
            self.frames += 1
            grow = min(self.frames, 15)
            predictions.append(_Prediction([
                _Box(1, 0.8, (10, 10, 10 + 4 * grow, 10 + 2 * grow)),
                _Box(2, 0.9, (0, 0, frame.shape[1], frame.shape[0])),
            ]))
        return predictions


class ClosestApproachTests(unittest.TestCase):
    def setUp(self):
        import os
        import tempfile

        import cv2

        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, 'clip.avi')
        writer = cv2.VideoWriter(self.path, cv2.VideoWriter_fourcc(*'MJPG'), 10, (160, 120))
        rng = np.random.default_rng(2)
        for _ in range(60):
            writer.write(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8))
        writer.release()
        self.metadata = {'fps': 10.0, 'frame_count': 60}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_largest_vehicle_is_measured_and_cropped_in_file_pixels(self):
        import cv2

        capture = cv2.VideoCapture(self.path)
        try:
            # A 20px letterbox on the left and 10px on top.
            box = {'x': 20, 'y': 10, 'width': 140, 'height': 110}
            result = moments.closest_approach(
                capture, _FakeModel(), 'cpu', {'t_seconds': 3.0}, self.metadata, box)
        finally:
            capture.release()

        observation = result['observation']
        self.assertEqual(observation['label'], 'truck')  # the person is not a vehicle
        x, y, w, h = observation['bbox']
        self.assertEqual((x, y), (30, 20))               # offset back into the file's pixels
        self.assertGreaterEqual(w, 0.8 * 60)             # near the largest it grew to
        self.assertEqual(result['crop'].shape[:2], (h, w))
        self.assertLessEqual(observation['frame_share'], observation['largest_frame_share'])

    def test_a_distant_vehicle_is_not_reported_as_the_closest(self):
        import cv2

        class Tiny:
            def predict(self, frame, **kwargs):
                return [_Prediction([_Box(0, 0.9, (5, 5, 25, 20))])]   # ~1.6% of the frame

        capture = cv2.VideoCapture(self.path)
        try:
            self.assertIsNone(moments.closest_approach(
                capture, Tiny(), 'cpu', {'t_seconds': 3.0}, self.metadata, None))
        finally:
            capture.release()

    def test_no_vehicles_means_no_observation(self):
        import cv2

        class Empty:
            def predict(self, frame, **kwargs):
                return [_Prediction([])]

        capture = cv2.VideoCapture(self.path)
        try:
            self.assertIsNone(moments.closest_approach(
                capture, Empty(), 'cpu', {'t_seconds': 3.0}, self.metadata, None))
        finally:
            capture.release()


class ClosestApproachBatchTests(unittest.TestCase):
    """closest_approach predicts its frames detection.BATCH_SIZE at a time (FAC-454)."""

    setUp = ClosestApproachTests.setUp
    tearDown = ClosestApproachTests.tearDown

    def _approach(self, model, device='cpu'):
        import cv2

        capture = cv2.VideoCapture(self.path)
        try:
            return moments.closest_approach(
                capture, model, device, {'t_seconds': 3.0}, self.metadata,
                {'x': 20, 'y': 10, 'width': 140, 'height': 110})
        finally:
            capture.release()

    def test_one_moment_is_predicted_as_16_and_5_frames(self):
        model = _FakeModel()
        result = self._approach(model)
        self.assertEqual([size for size, _ in model.calls], [16, 5])   # 4 s at 5 fps, both ends
        self.assertEqual(model.frames, 21)
        for _, kwargs in model.calls:
            self.assertIs(kwargs['half'], False)
            self.assertEqual(kwargs['device'], 'cpu')
            self.assertIs(kwargs['verbose'], False)
        self.assertEqual(result['observation']['label'], 'truck')

    def test_half_precision_on_cuda_only(self):
        for device, half in (('cuda', True), ('cpu', False), ('mps', False)):
            with self.subTest(device=device):
                model = _FakeModel()
                self._approach(model, device)
                self.assertTrue(model.calls)
                for _, kwargs in model.calls:
                    self.assertIs(kwargs['half'], half)

    def test_batching_does_not_change_the_observation(self):
        import detection

        batched = self._approach(_FakeModel())
        with mock.patch.object(detection, 'BATCH_SIZE', 1):
            model = _FakeModel()
            single = self._approach(model)
        self.assertEqual([size for size, _ in model.calls], [1] * 21)
        self.assertEqual(batched['observation'], single['observation'])
        self.assertTrue(np.array_equal(batched['crop'], single['crop']))

    def test_every_call_predicts_at_the_models_imgsz(self):
        import detection

        model = _FakeModel()
        model._analyzer_imgsz = 1280
        sized = self._approach(model)
        self.assertEqual([size for size, _ in model.calls], [16, 5])
        for _, kwargs in model.calls:
            self.assertEqual(kwargs, {'conf': detection.DEFAULT_CONFIDENCE, 'device': 'cpu',
                                      'half': False, 'verbose': False, 'imgsz': 1280})
        # The same vehicle and frame are picked as without it.
        plain = self._approach(_FakeModel())
        self.assertEqual(sized['observation'], plain['observation'])
        self.assertTrue(np.array_equal(sized['crop'], plain['crop']))

    def test_a_model_without_an_imgsz_gets_no_imgsz(self):
        model = _FakeModel()
        self._approach(model)
        self.assertTrue(model.calls)
        for _, kwargs in model.calls:
            self.assertNotIn('imgsz', kwargs)


class FindAudioSignalTests(unittest.TestCase):
    """find() on a small synthetic clip, with the audio patched in (no ffmpeg)."""

    setUp = ClosestApproachTests.setUp
    tearDown = ClosestApproachTests.tearDown

    def _find(self, samples):
        messages = []
        with mock.patch.object(moments, 'read_audio', return_value=samples):
            summary, _ = moments.find(self.path, self.metadata, None, model=None, log=messages.append)
        return summary, messages

    def test_a_muted_clip_reports_its_audio_as_silent(self):
        summary, messages = self._find(np.zeros(5 * RATE, dtype=np.float32))
        self.assertIs(summary['available'], True)
        self.assertEqual(summary['signals']['audio'], 'silent')
        self.assertEqual(summary['signals']['jolt'], 'measured')
        self.assertEqual(summary['signals']['closest_vehicle'], 'unavailable')
        self.assertEqual(summary['moments'], [])
        self.assertEqual(messages.count(
            'Audio track is silent (below -60 dBFS throughout); only camera movement was measured.'), 1)

    def test_audible_audio_is_still_measured(self):
        summary, messages = self._find(_noise(5, level=0.1))
        self.assertEqual(summary['signals']['audio'], 'measured')
        self.assertFalse(any('silent' in m for m in messages))

    def test_missing_audio_is_still_unavailable(self):
        summary, messages = self._find(None)
        self.assertEqual(summary['signals']['audio'], 'unavailable')
        self.assertFalse(any('silent' in m for m in messages))


class FindVisionSignalTests(unittest.TestCase):
    """find() on the synthetic clip with vision passed in. Audio and jolt are
    patched to nothing, so only the vision peaks given here can be found."""

    setUp = ClosestApproachTests.setUp
    tearDown = ClosestApproachTests.tearDown

    def _find(self, **kwargs):
        with mock.patch.object(moments, 'read_audio', return_value=None), \
                mock.patch.object(moments, 'jolt_scores', return_value=[]):
            summary, _ = moments.find(self.path, self.metadata, None, model=None, **kwargs)
        return summary

    def test_vision_not_run_is_unavailable_with_its_reason(self):
        summary = self._find(vision=None, vision_reason='CUDA not available')
        self.assertEqual(summary['signals']['vision'], 'unavailable')
        self.assertEqual(summary['signals']['vision_reason'], 'CUDA not available')

    def test_vision_run_with_no_peaks_is_measured(self):
        summary = self._find(vision=[])
        self.assertEqual(summary['signals']['vision'], 'measured')
        self.assertNotIn('vision_reason', summary['signals'])
        self.assertEqual((summary['moments'], summary['possible']), ([], []))

    def test_no_vision_argument_is_unavailable_without_a_reason(self):
        summary = self._find()
        self.assertEqual(summary['signals']['vision'], 'unavailable')
        self.assertNotIn('vision_reason', summary['signals'])

    def test_a_reason_is_ignored_when_vision_was_measured(self):
        summary = self._find(vision=[], vision_reason='CUDA not available')
        self.assertEqual(summary['signals']['vision'], 'measured')
        self.assertNotIn('vision_reason', summary['signals'])

    def test_vision_peaks_at_the_clip_edge_are_dropped(self):
        summary = self._find(vision=[_vision(0.5), _vision(3.0)])
        self.assertEqual(summary['moments'], [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in summary['possible']], [(3.0, 0.7)])

    def test_not_dashcam_footage_counts_vision_candidates_as_demoted(self):
        with mock.patch.object(moments, 'read_audio', return_value=None), \
                mock.patch.object(moments, 'jolt_scores', return_value=[_jolt(3.0, 12, 0.7)]):
            summary, _ = moments.find(self.path, self.metadata, None, model=None,
                                      looks_like_dashcam=False, vision=[_vision(3.5)])
        self.assertEqual(summary['moments'], [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in summary['possible']], [(3.0, 0.91)])
        self.assertEqual(summary['demoted'], {'reason': 'not dashcam footage', 'count': 1})


def _tracks(end_seconds: float = 3.0, available: bool = True) -> dict:
    """A track_clip result for the 6 s test clip: one car covering 30% of the
    frame mid-frame until end_seconds, then gone (a vanished-close near-miss)."""
    count = int(round(end_seconds / 0.2)) + 1
    return {'available': available, 'fps': 5.0, 'frames': 31, 'cuts': 0,
            'frame_width': 1000, 'frame_height': 1000,
            'tracks': [{'id': 1, 'label': 'car', 'confirmed': True,
                        'observations': [{'t_seconds': round(i * 0.2, 3), 'bbox': [250.0, 300.0, 750.0, 900.0],
                                          'confidence': 0.9} for i in range(count)]}]}


class FindNearMissSignalTests(unittest.TestCase):
    """find() on the synthetic clip with tracks passed in. Audio and jolt are
    patched to nothing unless a test gives a jolt."""

    setUp = ClosestApproachTests.setUp
    tearDown = ClosestApproachTests.tearDown

    def _find(self, jolt=(), cuts=None, **kwargs):
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(moments, 'read_audio', return_value=None))
            stack.enter_context(mock.patch.object(moments, 'jolt_scores', return_value=list(jolt)))
            if cuts is not None:
                stack.enter_context(mock.patch.object(moments.ShiftMeter, 'result', return_value=([], cuts)))
            summary, _ = moments.find(self.path, self.metadata, None, model=None, **kwargs)
        return summary

    def test_available_tracks_are_measured_and_their_near_miss_is_possible(self):
        summary = self._find(tracks_result=_tracks())
        self.assertEqual(summary['signals']['near_miss'], 'measured')
        self.assertEqual(summary['moments'], [])
        self.assertEqual([(m['t_seconds'], m['score'], m['near_miss']['kind']) for m in summary['possible']],
                         [(3.0, 0.7, 'vanished_close')])
        self.assertEqual(summary['possible'][0]['reasons'], ['car close ahead vanished abruptly at 3.0s'])

    def test_a_near_miss_with_a_jolt_is_a_moment(self):
        summary = self._find(jolt=[_jolt(3.2, 12, 1.0)], tracks_result=_tracks())
        self.assertEqual([(m['t_seconds'], m['score']) for m in summary['moments']], [(3.2, 0.91)])
        self.assertIn('both signals agree within a second', summary['moments'][0]['reasons'])

    def test_skipped_and_missing_tracking_are_named(self):
        skipped = self._find(tracks_result={'available': False, 'skipped': True, 'reason': 'clip longer than 450 s'})
        self.assertEqual(skipped['signals']['near_miss'], 'skipped')
        self.assertEqual(self._find(tracks_result=None)['signals']['near_miss'], 'unavailable')
        self.assertEqual(self._find()['signals']['near_miss'], 'unavailable')
        failed = self._find(tracks_result={'available': False, 'reason': 'boom'})
        self.assertEqual(failed['signals']['near_miss'], 'unavailable')
        self.assertEqual((failed['moments'], failed['possible']), ([], []))

    def test_without_near_misses_candidates_have_no_near_miss_key(self):
        summary = self._find(jolt=[_jolt(3.2, 12, 1.0)], tracks_result=_tracks(end_seconds=6.0))
        self.assertEqual(summary['signals']['near_miss'], 'measured')
        self.assertEqual([m['t_seconds'] for m in summary['possible']], [3.2])
        self.assertNotIn('near_miss', summary['possible'][0])

    def test_a_track_ending_at_a_scene_cut_is_dropped(self):
        # The tracker closes every track at a cut, so it ends mid-frame there.
        summary = self._find(tracks_result=_tracks(), cuts=[3.1])
        self.assertEqual((summary['moments'], summary['possible']), ([], []))

    def test_a_near_miss_at_the_clip_start_is_dropped(self):
        summary = self._find(tracks_result=_tracks(end_seconds=0.6))
        self.assertEqual((summary['moments'], summary['possible']), ([], []))

    def test_not_dashcam_footage_demotes_near_miss_candidates(self):
        summary = self._find(jolt=[_jolt(3.2, 12, 1.0)], tracks_result=_tracks(), looks_like_dashcam=False)
        self.assertEqual(summary['moments'], [])
        self.assertEqual([(m['t_seconds'], m['score']) for m in summary['possible']], [(3.2, 0.91)])
        self.assertEqual(summary['demoted'], {'reason': 'not dashcam footage', 'count': 1})


if __name__ == '__main__':
    unittest.main()
