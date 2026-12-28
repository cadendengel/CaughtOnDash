import unittest

import narrative_rules

FIRST = 'The car drives along a city street.'
LAST = 'Traffic is light and the sky is clear.'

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

KEPT = [
    'The car drives along a 4-lane road.',
    'The road is a 2-lane highway.',
    'A pedestrian waits at the crossing.',
    'A cyclist rides in the bike lane.',
    'A truck appears on the left.',
    'The driver slows for a red light.',
    'Several people stand on the sidewalk.',
    'One person crosses the street.',
    'A white van changes lanes ahead.',
    'The driver in a white car turns right.',
    'The car stops at the intersection.',
    'Rain falls and the wipers are on.',
    'The car turns left at the green light.',
    'A bus is parked beside the curb!',
    'The car drives for 30 seconds on the highway.',
    'The camera faces forward.',
    'The car drives past a red car.',
    'The car drives through a red brick tunnel.',
    'The car passes a stop sign.',
    'A couple of cars are parked on the right.',
    'The light turns yellow.',
    'A yellow truck is parked on the right.',
    'The road has a double yellow line.',
    'A yellow school bus stops ahead.',
    'The traffic light changes from yellow to red.',
    'Older brick buildings line the street.',
    'Young trees grow along the kerb.',
    'A row of younger trees stands behind the fence.',
    'People walk past the young trees.',
    'An older delivery truck passes a driver.',
    'An older school bus waits beside people.',
    'An older group of buildings stands behind the people.',
    'The buildings are older, and people walk past.',
    'People are walking past trees that are young.',
    'The driver is passing older buildings.',
    'An older guard rail runs along the road.',
    'The buildings are older.',
    'The trees are young.',
    'The road is lined with trees that are young.',
    'An older red car turns left.',
    'The street has older houses and young palm trees.',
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


class KeptTests(unittest.TestCase):
    def test_safe_sentences_are_kept_word_for_word(self):
        for sentence in KEPT:
            with self.subTest(sentence=sentence):
                self.assertEqual(narrative_rules.clean(f'{sentence} {LAST}'), (f'{sentence} {LAST}', []))


class LengthTests(unittest.TestCase):
    def test_length_is_capped_at_the_first_four_sentences(self):
        self.assertEqual(narrative_rules.clean(' '.join(KEPT[:6])), (' '.join(KEPT[:4]), []))

    def test_length_counts_only_the_sentences_that_pass(self):
        text = ' '.join(['The vans collide.', *KEPT[:5]])
        self.assertEqual(narrative_rules.clean(text)[0], ' '.join(KEPT[:4]))

    def test_length_below_two_or_bad_input_gives_none(self):
        for text in [FIRST, '', '   \n ', None, 42, 1.5, b'A car. A van.', ['A car.', 'A van.']]:
            with self.subTest(text=text):
                self.assertEqual(narrative_rules.clean(text), (None, []))

    def test_length_drops_an_exact_repeat(self):
        self.assertEqual(narrative_rules.clean(f'{FIRST} {FIRST} {LAST}'),
                         (f'{FIRST} {LAST}', [{'rule': 'repeat', 'sentence': FIRST}]))
        self.assertIsNone(narrative_rules.clean(f'{FIRST} {FIRST}')[0])


class FormattingTests(unittest.TestCase):
    def test_formatting_is_removed(self):
        text = ('## Video summary\n'
                '**Summary:** 0:00 The car drives along a **city** street.\n'
                '\n'
                '- [12.0s] A truck appears on the left.\n'
                '* 0:15 - the car stops at the `intersection`.\n'
                '1. (0:20 - 0:25) Traffic is light and the sky is clear. 0:30 One person crosses\n'
                'the')
        summary, dropped = narrative_rules.clean(text)
        self.assertEqual(summary, f'{FIRST} A truck appears on the left. '
                                  f'The car stops at the intersection. {LAST}')
        self.assertEqual(dropped, [{'rule': 'unfinished', 'sentence': 'One person crosses the'}])

    def test_formatting_of_a_heading_or_label_on_its_own_line_is_removed(self):
        for label in ['Summary:', '**Summary**', '# Description', "Here's a summary of the video:",
                      'Sure! Here is a summary:']:
            with self.subTest(label=label):
                self.assertEqual(narrative_rules.clean(f'{label}\n{FIRST}\n{LAST}'),
                                 (f'{FIRST} {LAST}', []))

    def test_formatting_keeps_a_sentence_written_in_bold(self):
        self.assertEqual(narrative_rules.clean(f'**{FIRST}**\n{LAST}'), (f'{FIRST} {LAST}', []))

    def test_formatting_drops_an_unfinished_only_sentence(self):
        summary, dropped = narrative_rules.clean(f'{FIRST} {LAST} The car then')
        self.assertEqual(summary, f'{FIRST} {LAST}')
        self.assertEqual([d['rule'] for d in dropped], ['unfinished'])


if __name__ == '__main__':
    unittest.main()
