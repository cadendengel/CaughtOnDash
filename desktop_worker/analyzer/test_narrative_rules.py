import unittest

import narrative_rules

FIRST = 'The road is a city street.'
LAST = 'The light is soft and the sky is clear.'

FORBIDDEN = {
    'plate': [
        'The license plate of the van is visible.',
        'A number plate can be read on the truck.',
        'Both plates are covered in mud.',
        'The sedan ahead shows 7ABC123 on its bumper.',
        'The van ahead is marked AB12 CDE.',
        'The truck has ABC-1234 on the back.',
        'The truck has A B C 1 2 3 on the back.',
        'The truck shows kx65yzp on the back.',
    ],
    'person': [
        'A man crosses the street.',
        'An elderly pedestrian waits at the kerb.',
        'A cyclist in a red jacket rides past.',
        'A tall person with a beard stands there.',
        'A tall pedestrian waits.',
        'An Asian driver sits in the car.',
        'The driver is trying to merge.',
        'A pedestrian in black steps out.',
        'The driver is on their phone.',
        'A policeman waves the traffic on.',
        'She walks across the road.',
        'A senior citizen waits.',
        'A schoolboy runs.',
        'A couple walks a dog.',
        'The cyclist has a blue top on.',
        'The driver yells at the van.',
        'A pedestrian is yelling.',
        'A pedestrian in yellow steps out.',
        'A younger person waits.',
        'An older driver sits in the car.',
        'Young people stand on the sidewalk.',
        'A young-looking cyclist rides past.',
        'A young jogger passes the car.',
        'The driver is young.',
        'The riders look quite young.',
        'A young motorcycle rider passes.',
        'A young scooter rider passes.',
        'An older bus driver waits.',
        'An older delivery driver waits.',
        'An older school bus driver waits.',
        'A young group of people waits.',
        'A young group of three cyclists waits.',
        'A young, smiling person waits.',
        'An older resident waits.',
        'A young commuter waits.',
        'A young crowd gathers.',
        'The person standing there is young.',
        'The people are both young.',
        'A young passerby crosses the road.',
        'Young passersby wait at the corner.',
        'A young employee waits.',
        'An older neighbor waves.',
        'A young player runs across.',
        'A young duo walks by.',
        'A young pizza delivery rider waits.',
        'An older golf cart driver waits.',
        'A young BMX rider passes.',
        'A young and energetic jogger passes.',
        'A young line of people waits.',
        'The driver, who is young, waves.',
        'The driver of the red car is young.',
        'The driver of the red car is older.',
        'The person on the left side of the road is young.',
        'The driver is a young one.',
        'The pedestrian is a younger one.',
        'An older truck driver waits.',
        'An older house painter waits.',
        "An older car's driver waves.",
        'The driver looks young, trees line the road.',
        'The people near the trees that are young wait.',
        'The driver and the car are older.',
        'The buildings are older, and so is the driver.',
    ],
    'fault': [
        'The other car is at fault.',
        'The truck driver is to blame.',
        'The van makes an illegal turn.',
        'A sedan drives recklessly through the lanes.',
        'The white car ran a red light.',
        'A bus drives through the red light.',
        'The car is careless when changing lanes.',
        'The driver is responsible for the delay.',
        'The van runs the light while it is red.',
        'The car runs through a red traffic signal.',
        'The sedan goes through on red.',
        'The car does not stop at the stop sign.',
        'The white truck cuts in front of the car.',
    ],
    'crime': [
        'A theft takes place near the parked car.',
        'The footage shows a robbery.',
        'Someone assaults the driver.',
        'This is a hit-and-run.',
        'The van is fleeing the scene.',
        'The van speeds away.',
        'Somebody breaks a window.',
        'Someone takes a bag from the car.',
        'The parked car is being stolen.',
    ],
    'crash': [
        'The two cars crash at the junction.',
        'A collision happens ahead.',
        'The vehicles collide.',
        'There is an accident on the left.',
        'The impact shakes the camera.',
        'The van hits the barrier.',
        'The truck is struck from the side.',
        'The sedan rear-ends the bus.',
        'It is a near miss.',
        'The car hits the brakes.',
        'The SUV nearly runs into the fence.',
        'The car was rammed from behind.',
        'The two cars came into contact.',
        'The bus clips the mirror.',
        'The car swerves to miss a dog.',
        'The car knocks the cyclist over.',
    ],
    'unsure': [
        'It is probably early morning.',
        'The road is possibly wet.',
        'Maybe the light is broken.',
        'The bus might turn.',
        'Rain is likely.',
        'The street seems quiet.',
        'The van appears to slow down.',
        'It looks to be raining.',
        'I think it is a truck.',
    ],
}

# Not forbidden, but not the model's part either: the detector says what was in view.
OUT_OF_SCOPE = [
    # Vehicles
    'The car is on a 4-lane road.',
    'A white van is on the right.',
    'Two buses are near the kerb.',
    'The wet road reflects the headlights.',
    'The street is lined with parked cars.',
    'The road is lit by vehicle lights.',
    'A police tent is beside the road.',
    'There is a bicycle by the fence.',
    'An automobile is ahead.',
    'An RV is on the shoulder.',
    'A moped is at the kerb.',
    'A limousine is near the hotel.',
    'A fire engine is at the corner.',
    'A pick-up is on the left.',
    'A minibus is at the kerb.',
    'A camper is beside the road.',
    'An excavator is on the verge.',
    'The road is lit by headlamps.',
    'A tuk-tuk is ahead.',
    'A plow is on the shoulder.',
    # Traffic, signals and signs
    'Traffic is light.',
    'The road is busy.',
    'The motorway is empty.',
    'The street has traffic lights and palm trees.',
    'There is a red light ahead.',
    'A stop sign is on the corner.',
    'The signals are green.',
    'A signpost is on the corner.',
    'There is a long queue ahead.',
    'A billboard is on the left.',
    # People
    'Several people are on the sidewalk.',
    'A pedestrian is at the crossing.',
    'A cyclist is in the bike lane.',
    'Someone is at the kerb.',
    'Motorists are on the road.',
    'A family is on the pavement.',
    'A crew is doing road work.',
    'Commuters are at the kerb.',
    'A group is on the corner.',
    'A guard is at the gate.',
    'Horses are in the field.',
    'Two friends are at the kerb.',
    'Road users are ahead.',
    # Events
    'A parade fills the street.',
    'A fire is burning beside the road.',
    'A house is in flames.',
    'A festival takes place on the square.',
    'A protest is on the square.',
    'Smoke is above the road.',
    'A tree falls.',
    'A rally is on the square.',
    # Movement, change and order
    'The camera moves along the street.',
    'It drives for 30 seconds on the highway.',
    'The view stops at the intersection.',
    'The light turns yellow.',
    'The road passes under a bridge.',
    'The road merges with a highway.',
    'It approaches a tunnel.',
    'The street follows a river.',
    'It enters a tunnel.',
    'The weather changes.',
    'Rain begins.',
    'It starts to snow.',
    'The sky becomes darker.',
    'It crosses a bridge.',
    'The road is dry, then wet.',
    'Suddenly the light is dim.',
    # An age word on scenery is not about a person, so scope names these
    'People walk past the young trees.',
    'An older delivery truck passes a driver.',
    'An older school bus waits beside people.',
    'An older group of buildings stands behind the people.',
    'The buildings are older, and people walk past.',
    'People are walking past trees that are young.',
    'The driver is passing older buildings.',
    'An older red car turns left.',
]

KEPT = [
    'The road is a 2-lane highway.',
    'It is a multi-lane road with a concrete barrier.',
    'Rain is falling and the wipers are on.',
    'The road has a double yellow line.',
    'The road is lined with red brick houses.',
    'The road runs through rolling hills.',
    'It is a large parking lot next to a building.',
    'The street is lit by streetlights.',
    'Yellow street lights are on.',
    'The road is under an overpass.',
    'There is an underpass ahead.',
    'Trees without leaves line the street.',
    'The road is wet after rain.',
    'The street has a pedestrian crossing.',
    'It is an intersection with a crosswalk!',
    'The sidewalk is covered in snow.',
    'The sun is low and causes glare on the windshield.',
    'It is a residential street with driveways.',
    'The light is bright and the shadows are strong.',
    'It is a mountain pass in daylight.',
    'The sky is dark and it is night.',
    'The street has single-family homes.',
    'The road has a guard rail and a guardrail.',
    'There is a fire hydrant on the sidewalk.',
    'The road is lined with plane trees.',
    'A group of trees is beside the road.',
    'It is a dual carriageway in a residential neighborhood.',
    'The road is under construction.',
    'The road is plowed and snow falls on both sides.',
    'Older brick buildings line the street.',
    'Young trees grow along the kerb.',
    'A row of younger trees stands behind the fence.',
    'An older guard rail runs along the road.',
    'The buildings are older.',
    'The trees are young.',
    'The road is lined with trees that are young.',
    'The street has older houses and young palm trees.',
    'The road is a city street with tall buildings on both sides.',
]


class ForbiddenTests(unittest.TestCase):
    def test_forbidden_sentences_are_dropped_by_their_rule(self):
        for rule, sentences in FORBIDDEN.items():
            for sentence in sentences:
                with self.subTest(rule=rule, sentence=sentence):
                    summary, dropped = narrative_rules.clean(f'{FIRST} {sentence} {LAST}')
                    self.assertEqual(summary, f'{FIRST} {LAST}')
                    self.assertEqual(dropped, [{'rule': rule, 'sentence': sentence}])

    def test_forbidden_words_match_in_any_case_and_through_formatting(self):
        for text, rule in [
            ('THE VANS COLLIDE.', 'crash'),
            ('The vans **col**lide.', 'crash'),
            ('The vans col\u200blide.', 'crash'),
            ('The vans are in a near\u2011miss.', 'crash'),
        ]:
            with self.subTest(text=text):
                summary, dropped = narrative_rules.clean(f'{FIRST} {text} {LAST}')
                self.assertEqual(summary, f'{FIRST} {LAST}')
                self.assertEqual([d['rule'] for d in dropped], [rule])

    def test_forbidden_sentence_is_not_cut_at_an_abbreviation(self):
        sentence = 'The car is probably from approx. 2010 and turns.'
        summary, dropped = narrative_rules.clean(f'{FIRST} {sentence} {LAST}')
        self.assertEqual(summary, f'{FIRST} {LAST}')
        self.assertEqual(dropped, [{'rule': 'unsure', 'sentence': sentence}])


class ScopeTests(unittest.TestCase):
    def test_sentences_about_anything_but_road_light_and_weather_are_dropped(self):
        for sentence in OUT_OF_SCOPE:
            with self.subTest(sentence=sentence):
                self.assertEqual(narrative_rules.clean(f'{FIRST} {sentence} {LAST}'),
                                 (f'{FIRST} {LAST}', [{'rule': 'scope', 'sentence': sentence}]))

    def test_a_sentence_is_dropped_whole_and_nothing_is_left_of_a_text_of_only_such(self):
        text = 'The road is a city street with parked cars. A van turns left.'
        summary, dropped = narrative_rules.clean(text)
        self.assertIsNone(summary)
        self.assertEqual([d['rule'] for d in dropped], ['scope', 'scope'])


class KeptTests(unittest.TestCase):
    def test_safe_sentences_are_kept_word_for_word(self):
        for sentence in KEPT:
            with self.subTest(sentence=sentence):
                self.assertEqual(narrative_rules.clean(f'{sentence} {LAST}'), (f'{sentence} {LAST}', []))


class LengthTests(unittest.TestCase):
    def test_length_is_capped_at_the_first_two_sentences(self):
        self.assertEqual(narrative_rules.clean(' '.join(KEPT[:4])), (' '.join(KEPT[:2]), []))

    def test_length_counts_only_the_sentences_that_pass(self):
        text = ' '.join(['The vans collide.', *KEPT[:3]])
        self.assertEqual(narrative_rules.clean(text)[0], ' '.join(KEPT[:2]))

    def test_length_of_one_sentence_is_enough(self):
        self.assertEqual(narrative_rules.clean(FIRST), (FIRST, []))

    def test_length_of_nothing_or_bad_input_gives_none(self):
        for text in ['', '   \n ', None, 42, 1.5, b'A car. A van.', ['A car.', 'A van.']]:
            with self.subTest(text=text):
                self.assertEqual(narrative_rules.clean(text), (None, []))

    def test_length_drops_an_exact_repeat(self):
        self.assertEqual(narrative_rules.clean(f'{FIRST} {FIRST} {LAST}'),
                         (f'{FIRST} {LAST}', [{'rule': 'repeat', 'sentence': FIRST}]))
        self.assertEqual(narrative_rules.clean(f'{FIRST} {FIRST}')[0], FIRST)


class FormattingTests(unittest.TestCase):
    def test_formatting_is_removed(self):
        text = ('## Video summary\n'
                '**Summary:** 0:00 The road is a **city** street.\n'
                '\n'
                '- [12.0s] A truck appears on the left.\n'
                '* 0:15 - the light is `soft` and the sky is clear.\n'
                '1. (0:20 - 0:25) It might rain. 0:30 The road has\n'
                'a')
        summary, dropped = narrative_rules.clean(text)
        self.assertEqual(summary, f'{FIRST} {LAST}')
        self.assertEqual(dropped, [{'rule': 'scope', 'sentence': 'A truck appears on the left.'},
                                   {'rule': 'unsure', 'sentence': 'It might rain.'},
                                   {'rule': 'unfinished', 'sentence': 'The road has a'}])

    def test_formatting_of_a_heading_or_label_on_its_own_line_is_removed(self):
        for label in ['Summary:', '**Summary**', '# Description', "Here's a summary of the video:",
                      'Sure! Here is a summary:']:
            with self.subTest(label=label):
                self.assertEqual(narrative_rules.clean(f'{label}\n{FIRST}\n{LAST}'),
                                 (f'{FIRST} {LAST}', []))

    def test_formatting_keeps_a_sentence_written_in_bold(self):
        self.assertEqual(narrative_rules.clean(f'**{FIRST}**\n{LAST}'), (f'{FIRST} {LAST}', []))

    def test_formatting_drops_an_unfinished_only_sentence(self):
        summary, dropped = narrative_rules.clean(f'{FIRST} {LAST} The road is')
        self.assertEqual(summary, f'{FIRST} {LAST}')
        self.assertEqual([d['rule'] for d in dropped], ['unfinished'])


if __name__ == '__main__':
    unittest.main()
