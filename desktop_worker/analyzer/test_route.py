"""Tests for the stored route. ExifTool itself is never called: its output is
written out here in the shape it has, with made-up places."""

import json
import random
import subprocess
import time
import unittest
from unittest import mock

import route

SCRAMBLED = 'GPSLatitude/Longitude encryption is not yet known, so these will be wrong'


def sample(number, **tags):
    return {f'Doc{number}:{name}': value for name, value in tags.items()}


def track(count, step=1.0, **extra):
    """A clip with one fix per `step` seconds, as a camera with a GPS track has it."""
    tags = {'SourceFile': 'x.mp4', 'Main:GPSLatitude': 1.0, 'Main:GPSLongitude': 1.0}
    for i in range(count):
        t = i * step
        tags.update(sample(i + 1, GPSDateTime=f'2026:09:26 10:{int(t) // 60:02d}:{int(t) % 60:02d}.250Z',
                           GPSLatitude=30.5 + i / 10000, GPSLongitude=-97.5, GPSSpeed=36.5 + i,
                           SampleTime=t, SampleDuration=step, **extra))
    return tags


def without(tags, name):
    return {key: value for key, value in tags.items() if not key.endswith(f':{name}')}


class PointTests(unittest.TestCase):
    def test_position_time_and_speed_are_what_exiftool_lists(self):
        record = route.parse(track(3))
        self.assertEqual((record['status'], record['unsure'], record['time_basis']), ('found', False, 'clip'))
        self.assertEqual(record['points'][1], {'t_seconds': 1.0, 'at': '2026-09-26T10:00:01',
                                               'lat': 30.5001, 'lon': -97.5, 'speed_kmh': 37.5})
        self.assertEqual((record['started_at'], record['ended_at']),
                         ('2026-09-26T10:00:00', '2026-09-26T10:00:02'))
        self.assertEqual(record['max_speed_kmh'], 38.5)

    def test_sub_samples_and_the_files_own_position_are_not_points(self):
        tags = {**track(1), 'Doc1-1:GPSLatitude': 31.0, 'Doc1-1:GPSLongitude': -97.0}
        self.assertEqual(len(route.parse(tags)['points']), 1)
        self.assertEqual(route.parse({'Main:GPSLatitude': 1.0, 'Main:GPSLongitude': 1.0})['status'], 'none')

    def test_samples_without_a_fix_are_dropped(self):
        for wrong in ({'GPSMeasureMode': 0}, {'GPSMeasureMode': 1}, {'GPSStatus': 'V'},
                      {'GPSLatitude': 0, 'GPSLongitude': 0}, {'GPSLatitude': 91}, {'GPSLongitude': -181},
                      {'GPSLatitude': 'nan'}, {'GPSLatitude': None}):
            with self.subTest(wrong=wrong):
                self.assertEqual(len(route.parse({**track(3), **sample(2, **wrong)})['points']), 2)
        self.assertEqual(route.parse(track(3, GPSMeasureMode=0))['status'], 'none')

    def test_speed_units(self):
        for unit, expected in (('K', 100.0), ('M', 160.93), ('N', 185.2)):
            with self.subTest(unit=unit):
                tags = {**track(1), **sample(1, GPSSpeed=100, GPSSpeedRef=unit)}
                self.assertEqual(route.parse(tags)['points'][0]['speed_kmh'], expected)

    def test_a_track_without_speed(self):
        record = route.parse(without(track(2), 'GPSSpeed'))
        self.assertEqual((record['status'], record['max_speed_kmh']), ('found', None))

    def test_one_point_a_second_and_at_most_600_with_both_ends(self):
        self.assertEqual(len(route.parse(track(40, step=0.25))['points']), 10)
        points = route.parse(track(1500))['points']
        self.assertEqual(len(points), route.MAX_POINTS)
        self.assertEqual((points[0]['t_seconds'], points[-1]['t_seconds']), (0.0, 1499.0))

    def test_a_clock_that_runs_as_long_as_the_clip_gives_the_time_in_it(self):
        for duration in (57, 60, 62):
            with self.subTest(duration=duration):
                record = route.parse({**without(track(60), 'SampleTime'), 'Main:Duration': duration})
                self.assertEqual(record['time_basis'], 'near_clip')
                self.assertEqual([p['t_seconds'] for p in record['points']], [float(t) for t in range(60)])

    def test_a_late_fix_gives_the_clock_and_no_time_in_the_clip(self):
        # 60 s clip: nothing is listed before the fix at 0:30; a jolt at 0:45.
        tags = without(track(30, Accelerometer='0 0 1'), 'SampleTime')
        tags.update(sample(16, Accelerometer='2 0 1'))
        for name, extra in (('late', {'Main:Duration': 60}), ('no length', {}), ('zero', {'Main:Duration': 0})):
            with self.subTest(name):
                record = route.parse({**tags, **extra})
                self.assertEqual((record['status'], record['time_basis'], len(record['points'])),
                                 ('found', 'clock', 30))
                self.assertEqual({p['t_seconds'] for p in record['points']}, {None})
                self.assertEqual(record['points'][15]['at'], '2026-09-26T10:00:15')
                self.assertEqual(record['shocks'], [{'t_seconds': None, 'at': '2026-09-26T10:00:15', 'g': 2.0}])

    def test_the_clock_before_the_fix_counts(self):
        tags = {**without(track(60, Accelerometer='0 0 1'), 'SampleTime'), 'Main:Duration': 60}
        tags.update(sample(11, Accelerometer='2 0 1'))
        for number in range(1, 31):
            tags.update(sample(number, GPSStatus='V'))
        record = route.parse(tags)
        self.assertEqual((record['time_basis'], record['points'][0]['t_seconds']), ('near_clip', 30.0))
        self.assertEqual([s['t_seconds'] for s in record['shocks']], [10.0])
        without_shocks = route.parse(without(tags, 'Accelerometer'))
        self.assertEqual(without_shocks['points'][0]['t_seconds'], 30.0)

    def test_a_clock_set_during_the_clip_gives_no_time_in_it(self):
        ahead = {**without(track(60), 'SampleTime'), 'Main:Duration': 60}
        ahead.update(sample(1, GPSDateTime='2026:09:26 10:00:20Z'))
        behind = {**ahead, **sample(1, GPSDateTime='2026:09:26 09:59:00Z')}
        for name, tags in (('ahead', ahead), ('behind', behind)):
            with self.subTest(name):
                self.assertEqual(route.parse(tags)['time_basis'], 'clock')

    def test_many_readings_in_one_sample_do_not_collapse_to_one_point(self):
        tags = {key: 0 if key.endswith('SampleTime') else value for key, value in track(20).items()}
        record = route.parse({**tags, 'Main:Duration': 20})
        self.assertEqual((record['time_basis'], len(record['points'])), ('near_clip', 20))

    def test_without_any_time_the_points_stay_and_have_none(self):
        record = route.parse(without(without(track(3), 'SampleTime'), 'GPSDateTime'))
        self.assertEqual((len(record['points']), record['time_basis']), (3, None))
        self.assertIsNone(record['points'][0]['t_seconds'])


class CameraTests(unittest.TestCase):
    def test_a_scrambled_camera_is_unsure(self):
        record = route.parse({**track(2), 'Doc1:Warning': SCRAMBLED})
        self.assertEqual((record['status'], record['unsure']), ('found', True))

    def test_a_scrambled_position_off_the_globe_keeps_time_and_speed(self):
        tags = {**track(2), 'Main:Warning': SCRAMBLED}
        for number in (1, 2):
            tags.update(sample(number, GPSLatitude=13759.1, GPSLongitude=-5000.2))
        point = route.parse(tags)['points'][0]
        self.assertEqual((point['lat'], point['lon'], point['speed_kmh']), (None, None, 36.5))

    def test_locked_only_when_no_point_is_left(self):
        for text in ('Unknown encryption for latitude/longitude', "[minor] Can't yet decrypt EACHPAI timed GPS",
                     'Problem deciphering LIGOGPSINFO'):
            with self.subTest(text=text):
                self.assertEqual(route.parse({'Main:Warning': text})['status'], 'locked')
                self.assertEqual(route.parse({**track(1), 'Main:Warning': text})['status'], 'found')
        self.assertEqual(route.parse({'Main:Warning': 'Truncated mdat'})['status'], 'none')

    def test_an_empty_answer_is_no_route(self):
        self.assertEqual(route.parse({})['status'], 'none')


class ShockTests(unittest.TestCase):
    def clip(self, seconds=20, unit=9.8, spikes=(), rest=(0, 0, 1)):
        """10 readings a second at rest, with (second, g) spikes sideways."""
        tags = {}
        for t in range(seconds):
            readings = [[axis * unit for axis in rest] for _ in range(10)]
            for second, g in spikes:
                if second == t:
                    readings[5][0] += g * unit
            tags.update(sample(t + 1, SampleTime=t, SampleDuration=1,
                               Accelerometer=' '.join(str(x) for reading in readings for x in reading)))
        return tags

    def test_a_shock_has_its_strength_in_g_whatever_the_unit(self):
        for unit in (1, 9.8, 256):
            with self.subTest(unit=unit):
                record = route.parse(self.clip(unit=unit, spikes=[(7, 2.5), (12, 0.8)]))
                self.assertEqual(record['shocks'], [{'t_seconds': 7.5, 'at': None, 'g': 2.5}])
                self.assertEqual(record['status'], 'none')   # shocks alone are no route

    def test_turning_the_camera_is_not_a_shock(self):
        tags = self.clip(seconds=10)
        turned = self.clip(seconds=20, rest=(1, 0, 0))
        tags.update({k: v for k, v in turned.items() if int(k[3:].split(':')[0]) > 10})
        self.assertLessEqual(len(route.parse(tags)['shocks']), 1)   # the turn itself, at most

    def test_one_per_two_seconds_and_the_ten_strongest_in_order_of_time(self):
        self.assertEqual(route.parse(self.clip(spikes=[(5, 2), (6, 3)]))['shocks'], [{'t_seconds': 6.5, 'at': None, 'g': 3.0}])
        shocks = route.parse(self.clip(seconds=60, spikes=[(4 * i, 1.5 + i / 10) for i in range(14)]))['shocks']
        self.assertEqual([s['t_seconds'] for s in shocks], [4 * i + 0.5 for i in range(4, 14)])

    def test_one_reading_a_second_as_most_dashcams_store_it(self):
        tags = track(20, Accelerometer='0.02 -0.01 1.0')
        tags.update(sample(9, Accelerometer='1.8 -0.01 1.0'))
        self.assertEqual(route.parse(tags)['shocks'], [{'t_seconds': 8.0, 'at': '2026-09-26T10:00:08', 'g': 1.8}])

    def test_a_camera_that_leaves_gravity_out_gives_no_shocks(self):
        noise = random.Random(1)
        for name, reading in (('alternating', lambda i: (0.01 * (-1) ** i, 0.01 * (-1) ** i, 0)),
                              ('noise', lambda i: [noise.gauss(0, 0.02) for _ in range(3)])):
            with self.subTest(name):
                tags = {}
                for i in range(60):
                    tags.update(sample(i + 1, SampleTime=i, Accelerometer=' '.join(map(str, reading(i)))))
                self.assertEqual(route.parse(tags)['shocks'], [])

    def test_odd_lists(self):
        self.assertEqual(route._vectors('1 2 3 9'), [(1, 2, 3)])
        for odd in ('1 2', '1 2 3 4 5', '(Binary data 900 bytes)', '1 x 3', '', None, 7):
            with self.subTest(odd=odd):
                self.assertEqual(route._vectors(odd), [])


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.lines = []
        patch = mock.patch.object(route, 'find_exiftool', return_value='exiftool')
        self.find = patch.start()
        self.addCleanup(patch.stop)

    def read(self, *answers):
        with mock.patch.object(route.subprocess, 'run', side_effect=answers) as self.run_:
            return route.read('dürf.mp4', log=self.lines.append)

    @staticmethod
    def answer(tags, code=0):
        return subprocess.CompletedProcess([], code, json.dumps([tags]).encode('utf-8'), b'')

    @staticmethod
    def town(name):
        return ReadTests.answer({'GeolocationCity': name, 'GeolocationRegion': 'Texas',
                                 'GeolocationCountry': 'United States', 'GeolocationDistance': 1.5})

    def test_towns_at_five_points_with_neighbours_merged(self):
        record = self.read(self.answer(track(9)), *map(self.town, ('Añil', 'Añil', 'Brook', 'Añil', 'Añil')))
        self.assertEqual([(p['t_seconds'], p['town']) for p in record['places']],
                         [(0.0, 'Añil'), (4.0, 'Brook'), (6.0, 'Añil')])
        self.assertEqual(record['places'][0]['region'], 'Texas')

    def test_a_town_after_a_late_fix_has_the_clock_only(self):
        late = {**without(track(30), 'SampleTime'), 'Main:Duration': 60}
        place = self.read(self.answer(late), *[self.town('Brook')] * 5)['places'][0]
        self.assertEqual((place['t_seconds'], place['at']), (None, '2026-09-26T10:00:00'))

    def test_the_call_uses_no_config_and_sends_the_path_as_utf8(self):
        self.read(self.answer({}))
        command = self.run_.call_args.args[0]
        self.assertEqual(command[1:3], ['-config', ''])
        self.assertIn('-ee3', command)
        self.assertIn('-b', command)
        self.assertTrue(self.run_.call_args.kwargs['input'].decode('utf-8').endswith('dürf.mp4'))
        self.assertNotIn('shell', self.run_.call_args.kwargs)

    def test_the_log_has_no_position_and_no_town(self):
        self.read(self.answer(track(1)), self.town('Brook'))
        self.assertEqual(self.lines, ['Stored route: found, 1 points, 0 shocks'])

    def test_every_failure_is_a_record(self):
        for name, answer in (('timeout', subprocess.TimeoutExpired('exiftool', 40)),
                             ('cannot start', OSError('blocked')),
                             ('crash', subprocess.CompletedProcess([], 1, b'', b'x')),
                             ('garbage', subprocess.CompletedProcess([], 0, b'<html>', b'')),
                             ('unreadable file', self.answer({'Main:Error': 'File format error'}))):
            with self.subTest(name):
                record = self.read(answer)
                self.assertEqual(record['status'], 'unavailable')
                self.assertTrue(record['reason'])

    def test_a_missing_exiftool_is_reported(self):
        self.find.return_value = None
        self.assertEqual(self.read(), {'status': 'unavailable',
                                       'reason': 'ExifTool is not installed on this worker'})

    def test_a_failing_town_lookup_keeps_the_route(self):
        record = self.read(self.answer(track(3)), subprocess.TimeoutExpired('exiftool', 1))
        self.assertEqual((record['status'], record['places'], len(record['points'])), ('found', [], 3))

    def test_no_lookup_after_the_time_limit(self):
        with mock.patch.object(route, 'nearest_town') as lookup:
            self.assertEqual(route.find_places('exiftool', [{'t_seconds': 0, 'lat': 1.0, 'lon': 1.0}],
                                               time.monotonic() - 1), [])
        lookup.assert_not_called()

    def test_a_line_break_in_the_file_name_never_reaches_exiftool(self):
        with mock.patch.object(route.subprocess, 'run') as run:
            self.assertEqual(route.read('a\n-execute.mp4')['status'], 'unavailable')
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
