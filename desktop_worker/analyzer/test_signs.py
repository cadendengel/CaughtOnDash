"""Tests for signs.py. Every place here is made up; the reader is a stub."""

import json
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

import signs

# Two made-up towns close together in one state, a namesake far away, and a border town.
PLACES = {
    'ALPHAVILLE': [['OH', 40.0, -83.0], ['TX', 31.0, -97.0]],
    'BETATOWN': [['OH', 40.2, -83.1]],
    'GAMMAFORD': [['IN', 40.1, -83.2]],
    'SAINTDELTA': [['OH', 40.1, -83.0]],
    'LANE': [['OK', 34.0, -96.0]],
}
ROUTES = {'I70': {'OH': [[40.0, -83.0]]}, 'U40': {'OH': [[40.0, -83.0]]}, 'S187': {'TX': [[31.0, -97.0]]}}
PLACE_LIST = {'places': PLACES, 'routes': ROUTES, 'names': {'SAINTDELTA': 'Saint Delta', 'BETATOWN': 'BetaTown'}}


def line(text, x=100, y=100, width=80, height=20):
    return {'text': text, 'box': (x, y, x + width, y + height)}


def kept(*lines):
    return [(s['kind'], s['key']) for s in signs.signs_in(list(lines), PLACES, ROUTES)]


def sample(t, *keys, x=None):
    # Moving by default, as a real sign does.
    return {'t': t, 'signs': [{'kind': 'place' if len(k) > 4 else 'route', 'key': k,
                               'x': (t % 10) / 10 if x is None else x, 'y': 0.3} for k in keys]}


class FilterTests(unittest.TestCase):
    def test_a_town_is_found_with_sign_words_distances_and_lost_spaces(self):
        for text, key in (('Alphaville', 'ALPHAVILLE'), ('ALPHAVILLE 12', 'ALPHAVILLE'),
                          ('Alphaville City Limit', 'ALPHAVILLE'), ('St. Delta 4 MILES', 'SAINTDELTA')):
            with self.subTest(text):
                self.assertEqual(kept(line(text)), [('place', key)])
        self.assertEqual(kept(line('Alphaville / Betatown')), [('place', 'ALPHAVILLE'), ('place', 'BETATOWN')])

    def test_everything_else_is_dropped(self):
        for text in ('ABC1234', 'ABC 123', 'Alphaville Rd', "Bob's Diner", 'OHIO', 'LANE', 'RIGHT LANE', 'SPEED LIMIT', ''):
            with self.subTest(text):
                self.assertEqual(kept(line(text)), [])

    def test_named_routes_must_be_in_the_list(self):
        self.assertEqual(kept(line('I-70')), [('route', 'I70')])
        self.assertEqual(kept(line('US 40 WEST')), [('route', 'U40')])
        self.assertEqual(kept(line('TX 187')), [('route', 'S187')])
        self.assertEqual(kept(line('I-71')), [])

    def test_a_bare_number_counts_only_beside_a_direction_a_town_or_a_road(self):
        self.assertEqual(kept(line('70')), [])
        self.assertEqual(kept(line('70'), line('SPEED LIMIT', y=78)), [])
        self.assertEqual(kept(line('70'), line('WEST', y=78)), [('route', '?70')])
        self.assertEqual(kept(line('70'), line('Falls Rd', x=185)), [('route', '?70')])
        self.assertEqual(kept(line('70'), line('WEST', y=400)), [])


class SightingTests(unittest.TestCase):
    def test_a_single_reading_is_not_enough(self):
        self.assertEqual(signs.seen_often_enough([sample(1, 'ALPHAVILLE')]), [])
        found = signs.seen_often_enough([sample(1, 'ALPHAVILLE'), sample(2, 'ALPHAVILLE')])
        self.assertEqual([(s['key'], s['t_seconds']) for s in found], [('ALPHAVILLE', 1)])

    def test_a_bare_number_joins_its_named_route(self):
        found = signs.seen_often_enough([sample(1, '?70'), sample(2, 'I70')])
        self.assertEqual([(s['key'], s['sightings']) for s in found], [('I70', 2)])

    def test_text_the_camera_prints_is_dropped_and_a_passing_sign_is_not(self):
        samples = [sample(t, 'BETATOWN', x=0.1) for t in range(20)] + [sample(3, 'ALPHAVILLE')]
        left = signs.drop_static(samples, total=20)
        self.assertEqual({s['key'] for one in left for s in one['signs']}, {'ALPHAVILLE'})


class StateTests(unittest.TestCase):
    def state(self, *keys):
        return signs.summarize([sample(t, *keys) for t in (1, 2)], 100, PLACE_LIST)['state']

    def test_two_towns_close_together_give_their_state(self):
        self.assertEqual(self.state('ALPHAVILLE', 'BETATOWN'), 'OH')

    def test_one_town_needs_two_routes(self):
        self.assertIsNone(self.state('BETATOWN'))
        self.assertIsNone(self.state('BETATOWN', 'I70'))
        self.assertEqual(self.state('BETATOWN', 'I70', 'U40'), 'OH')

    def test_routes_alone_or_nothing_give_no_state(self):
        self.assertIsNone(self.state('I70', 'U40'))
        self.assertIsNone(self.state())

    def test_a_tie_across_a_border_gives_no_state(self):
        self.assertIsNone(self.state('BETATOWN', 'GAMMAFORD'))


class SamplerTests(unittest.TestCase):
    def test_keeps_only_signs_once_a_second_without_the_bottom_band(self):
        shapes = []

        def read(frame):
            shapes.append(frame.shape)
            return [line('ABC1234'), line('Alphaville')]

        sampler = signs.SignSampler(read, PLACE_LIST, 30.0, 90)
        for index in range(90):
            if sampler.wants(index):
                sampler.take(index, np.zeros((200, 400, 3), np.uint8))

        self.assertEqual(shapes, [(184, 400, 3)] * 3)
        self.assertEqual([s['t'] for s in sampler.samples], [0.0, 1.0, 2.0])
        self.assertNotIn('ABC1234', str(sampler.samples))

    def test_a_long_clip_is_spread_over_the_most_samples_allowed(self):
        sampler = signs.SignSampler(lambda frame: [], PLACE_LIST, 30.0, 30 * 3600)
        wanted = [i for i in range(30 * 3600) if sampler.wants(i)]
        self.assertEqual(len(wanted), signs.MAX_SAMPLES)

    def test_a_clip_longer_than_its_header_says_stops_at_the_most_samples_and_says_so(self):
        sampler = signs.SignSampler(lambda frame: [], PLACE_LIST, 30.0, 0)
        wanted = [i for i in range(30 * 400) if sampler.wants(i)]
        self.assertEqual(len(wanted), signs.MAX_SAMPLES)
        self.assertEqual(sampler.stopped_at, 300.0)


class StepTests(unittest.TestCase):
    """sampler_for and finish: a record comes out whatever happens."""

    def setUp(self):
        self.logged = []

    def run_step(self, read, seconds=5, **patches):
        with mock.patch.multiple(signs, load_reader=lambda threads: read,
                                 load_place_list=lambda path: PLACE_LIST, **patches):
            sampler = signs.sampler_for({'fps': 10.0, 'frame_count': seconds * 10})
            for index in range(seconds * 10):
                if sampler.wants(index):
                    sampler.take(index, np.zeros((200, 400, 3), np.uint8))
            record = signs.finish(sampler, log=self.logged.append)
        self.assertIsNone(sampler._read)
        json.dumps(record)
        return record

    def test_signs_and_the_state_are_readable_and_the_log_names_neither(self):
        record = self.run_step(lambda frame: [line('St. Delta'), line('Betatown'), line('I-70'), line('US 40'),
                                              line('ABC1234')])
        self.assertEqual(record['status'], 'checked')
        self.assertEqual(record['state'], 'Ohio')
        self.assertIsNone(record['checked_seconds'])
        self.assertEqual({(s['kind'], s['text'], s['t_seconds']) for s in record['signs']},
                         {('place', 'Saint Delta', 0.0), ('place', 'BetaTown', 0.0),
                          ('route', 'I-70', 0.0), ('route', 'US 40', 0.0)})
        self.assertEqual(self.logged, ['Road signs: 4 read, state named'])

    def test_no_signs_is_a_checked_file(self):
        self.assertEqual(self.run_step(lambda frame: []),
                         {'status': 'checked', 'signs': [], 'state': None, 'checked_seconds': None})

    def test_the_time_limit_keeps_what_was_read_and_says_how_far(self):
        clock = iter(range(0, 1000, 10))   # every look at the clock is 10 s later
        with mock.patch.object(signs.time, 'monotonic', lambda: next(clock)):
            record = self.run_step(lambda frame: [line('Alphaville'), line('Betatown')], BUDGET_SECONDS=30)
        self.assertEqual((record['state'], record['checked_seconds']), ('Ohio', 2.0))   # 10 s went on loading

    def test_no_time_left_after_loading_reads_nothing(self):
        record = self.run_step(lambda frame: self.fail('read'), BUDGET_SECONDS=0)
        self.assertEqual(record, {'status': 'unavailable', 'reason': 'reading them took too long'})

    def test_a_file_without_pictures(self):
        self.assertEqual(self.run_step(lambda frame: [], seconds=0),
                         {'status': 'unavailable', 'reason': 'no picture could be read'})

    def test_only_so_many_signs_are_stored(self):
        record = self.run_step(lambda frame: [line('Alphaville'), line('Betatown')], MAX_STORED_SIGNS=1)
        self.assertEqual((len(record['signs']), record['state']), (1, 'Ohio'))

    def test_what_keeps_the_reader_from_starting_is_said_plainly(self):
        for error, reason in ((ModuleNotFoundError("No module named 'rapidocr'"), 'not installed'),
                              (ImportError('DLL C:/secret blocked'), 'could not start'),
                              (RuntimeError('C:/secret'), 'could not start')):
            with self.subTest(reason=reason), mock.patch.multiple(
                    signs, load_reader=mock.Mock(side_effect=error), load_place_list=lambda path: PLACE_LIST):
                with self.assertRaises(signs.Unavailable) as raised:
                    signs.sampler_for({})
                record = signs.finish(None, raised.exception, self.logged.append)
                self.assertEqual(record['status'], 'unavailable')
                self.assertIn(reason, record['reason'])
                self.assertNotIn('secret', str(self.logged) + str(record))

    def test_a_missing_or_broken_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, 'broken.gz')
            with open(broken, 'wb') as file:
                file.write(b'nothing')
            for path in (broken, os.path.join(tmp, 'missing.gz')):
                with mock.patch.object(signs, 'PLACE_LIST_PATH', path), \
                        self.assertRaisesRegex(signs.Unavailable, 'list of towns'):
                    signs.sampler_for({})

    def test_a_failure_while_reading_or_summing_up(self):
        sampler = signs.SignSampler(lambda frame: [], PLACE_LIST, 30.0, 90)
        failed = {'status': 'unavailable', 'reason': 'the sign reader failed'}
        self.assertEqual(signs.finish(sampler, RuntimeError('C:/secret'), self.logged.append), failed)
        self.assertIsNone(sampler._read)
        with mock.patch.object(signs, 'summarize', side_effect=KeyError('secret')):
            self.assertEqual(signs.finish(sampler, None, self.logged.append), failed)
        self.assertEqual(self.logged, ['Road signs skipped: RuntimeError', 'Road signs skipped: KeyError'])

    def test_route_texts(self):
        self.assertEqual([signs.sign_text({'kind': 'route', 'key': key}, PLACE_LIST)
                          for key in ('I70', 'U40', 'S187', '?70')],
                         ['I-70', 'US 40', 'State route 187', 'Route 70'])
        self.assertEqual(signs.sign_text({'kind': 'place', 'key': 'ALPHAVILLE'}, {}), 'Alphaville')


class ShippedListTests(unittest.TestCase):
    def test_the_list_in_the_repo_names_every_town_and_every_state_has_a_name(self):
        place_list = signs.load_place_list(signs.PLACE_LIST_PATH)
        self.assertGreater(len(place_list['places']), 15000)
        self.assertGreater(len(place_list['routes']), 1000)
        self.assertEqual(set(place_list['names']), set(place_list['places']))
        self.assertTrue({row[0] for rows in place_list['places'].values() for row in rows} <= set(signs.STATE_NAMES))
        self.assertEqual(len(set(signs.STATE_NAMES.values())), 51)
        self.assertEqual([signs.STATE_NAMES[code] for code in ('DC', 'MO', 'NE', 'OH', 'WV', 'WY')],
                         ['District of Columbia', 'Missouri', 'Nebraska', 'Ohio', 'West Virginia', 'Wyoming'])


if __name__ == '__main__':
    unittest.main()
