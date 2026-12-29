"""Tests for signs.py. Every place here is made up; the reader is a stub."""

import unittest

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
PLACE_LIST = {'places': PLACES, 'routes': ROUTES}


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


if __name__ == '__main__':
    unittest.main()
