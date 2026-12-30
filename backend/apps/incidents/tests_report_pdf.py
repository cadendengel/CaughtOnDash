"""report.pdf: only named values get in, place and plates only when ticked."""

import copy
import importlib.util
import io
import itertools
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase
from PIL import Image

from apps.incidents import report_pdf

HAS_TYPST = importlib.util.find_spec('typst') is not None
BOTH = frozenset(report_pdf.CHOICES)
NOW = datetime(2026, 9, 27, 8, 0, tzinfo=timezone.utc)
RED, GREEN = (250, 0, 0), (0, 200, 0)


def jpeg(width, height, tile_height=None, comment=b''):
    """A green picture whose tiles have a red strip in the top and bottom 15%."""
    image = Image.new('RGB', (width, height), GREEN)
    if tile_height:
        strip = int(tile_height * 0.15)
        for top in range(0, height, tile_height):
            image.paste(RED, (0, top, width, top + strip))
            image.paste(RED, (0, top + tile_height - strip, width, top + tile_height))
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=95, comment=comment)
    return out.getvalue()


PICTURES = {
    'burst': jpeg(1600, 720, 180, b'N30 W097'), 'sheet': jpeg(1920, 720, 180), 'old': jpeg(1600, 720, 180),
    'frame': jpeg(1920, 1080),
}

PAYLOAD = {
    'video_id': 'v1',
    'evidence': {
        'sha256': 'a' * 64, 'size_bytes': 12345678, 'original_filename': 'Secret-Street.MOV',
        'uploaded_at': '2026-09-26T20:00:00+02:00', 'custody_status': 'verified',
        'provenance': {
            'location': {'latitude': 30.2, 'longitude': -97.6},
            'hints': [{'code': 'apple_export', 'message': 'Secret hint'}],
            'route': {
                'status': 'found', 'unsure': False, 'time_basis': 'clip',
                'started_at': '2026-09-26T17:16:19', 'ended_at': '2026-09-26T17:17:08',
                'points': [{'t_seconds': 0.0, 'lat': 30.221, 'lon': -97.612, 'speed_kmh': 100.0},
                           {'t_seconds': 49.0, 'lat': 30.23, 'lon': -97.62, 'speed_kmh': 128.7}],
                'places': [{'t_seconds': 0.0, 'town': 'Del Valle', 'region': 'Texas', 'country': 'United States',
                            'distance_km': 2.0}],
                'shocks': [{'t_seconds': 26.25, 'at': None, 'g': 1.4}]}},
        'overlay': {'available': True, 'clock': {'start': '2026-09-26T12:16:19'}},
        'moments': {
            'available': True,
            'moments': [{'t_seconds': 26.25, 'score': 0.625, 'reasons': ['sharp sound at 26.2s'],
                         'overlay': {'clock': '2026-09-26T12:16:45', 'speed': 80, 'speed_unit': 'mph',
                                     'lat': 30.228611, 'lon': -97.619722},
                         'closest_vehicle': {'label': 'bus', 't_seconds': 26.1, 'largest_frame_share': 0.405}}],
            'possible': [{'t_seconds': 15.7, 'score': 0.577}]}},
    'report': {'notes': 'Secret notes'},
    'other_party': {'name': 'Secret name', 'vehicle_plate': 'SEC 123'},
    'moment_labels': [{'t_seconds': 26.25, 'verdict': 'incident'}],
    'artifacts': [
        {'id': 'old', 'kind': 'burst', 't_seconds': 26.25, 'attempt_number': 1,
         'label': 'Moment 1: 20 frames, 25.2-27.2s'},
        {'id': 'burst', 'kind': 'burst', 't_seconds': 26.25, 'attempt_number': 2,
         'label': 'Moment 1: 20 frames, 25.2-27.2s'},
        {'id': 'frame', 'kind': 'frame', 't_seconds': 26.25, 'attempt_number': 2, 'label': 'Moment 1, full frame'},
        {'id': 'sheet', 'kind': 'contact_sheet', 't_seconds': None, 'attempt_number': 2, 'label': '24 frames, 6x4'},
        {'id': 'photo', 'kind': 'photo', 'original_filename': 'Secret.HEIC', 'metadata': {
            'exif': {'gps': {'lat': 30.2790167, 'lon': -97.5839472}},
            'text': {'plates': [{'text': 'S39 SCA', 'reads': 11,
                                 'uncertain': [{'index': 3, 'read': 'S', 'could_be': ['5', '8']}]}],
                     'identifiers': [{'kind': 'domain', 'value': 'secret.example'}], 'legible': ['SECRET CO']}}},
    ],
}
PLACES = ('30.2', '97.6', 'Del Valle', 'Texas', 'GeoNames')


def data(include=frozenset(), payload=PAYLOAD, summary='A bus was seen throughout.'):
    return report_pdf.report_data(payload, summary, include, NOW)


def stills(include=frozenset(), payload=PAYLOAD, pictures=PICTURES, attempt=2):
    made = report_pdf.Stills(payload, attempt, include)
    for artifact in payload['artifacts']:
        if artifact['id'] in pictures:
            made.take(artifact, pictures[artifact['id']])
    return made


class ReportDataTests(SimpleTestCase):
    def test_nothing_ticked_leaves_out_place_plates_and_everything_the_owner_wrote(self):
        text = json.dumps(data(), ensure_ascii=False)
        for value in (*PLACES, 'S39', 'ecret', 'SEC', 'v1'):
            self.assertNotIn(value, text)
        self.assertIn('This report leaves out the place and number plates.', text)
        self.assertIn('The original video file goes with this report.', text)
        self.assertIn('is a copy that was saved after the recording', text)

    def test_each_tick_adds_only_its_own(self):
        place = json.dumps(data({'place'}), ensure_ascii=False)
        for value in ('30.22861°N 97.61972°W', '30.22100°N 97.61200°W', 'Del Valle, Texas (1.2 mi away) at 0:00.0',
                      'GeoNames'):
            self.assertIn(value, place)
        self.assertNotIn('S39', place)

        plates = json.dumps(data({'plates'}), ensure_ascii=False)
        self.assertIn('S39 SCA (character 4 was read as S and could be 5 or 8)', plates)
        for value in PLACES:
            self.assertNotIn(value, plates)
        self.assertNotIn('ecret', json.dumps(data(BOTH)))

    def test_values_are_written_as_the_page_writes_them(self):
        report = data()
        facts = dict(report['moments'][0]['facts'])
        # The page rounds ties up: 26.25 s, a score of 0.625 and 40.5%.
        self.assertEqual(facts['Time in the video'], '0:26.3')
        self.assertEqual(facts['Score'], '0.63')
        self.assertIn('41%', facts['Closest vehicle'])
        self.assertEqual(facts['Dashcam clock'], '2026-09-26 12:16:45')
        self.assertEqual(facts['Speed'], '80 mph')
        self.assertEqual(facts['Owner says'], 'This is the incident')
        self.assertEqual(report['others'], [['0:15.7', '0.58', '', '']])
        file = dict(report['file'])
        self.assertEqual((file['SHA-256'], file['Size'], file['Uploaded']),
                         ('a' * 64, '12,345,678 bytes', '2026-09-26 18:00:00 UTC'))
        route = dict(report['route']['facts'])
        self.assertEqual((route['Speed'], route['Hard shocks']), ('62–80 mph', '0:26.3 (1.4 g)'))

    def test_a_time_just_under_a_minute_rounds_up_to_the_minute(self):
        for seconds, shown in ((59.94, '0:59.9'), (59.96, '1:00.0'), (299.96, '5:00.0')):
            self.assertEqual(report_pdf._seconds(seconds), shown)

    def test_route_times_follow_what_they_are_based_on(self):
        payload = copy.deepcopy(PAYLOAD)
        route = payload['evidence']['provenance']['route']
        route['time_basis'] = 'near_clip'
        self.assertIn(['Hard shocks', 'about 0:26.3 (1.4 g)'], data(payload=payload)['route']['facts'])
        route.update(time_basis='clock', unsure=True)
        route['shocks'] = [{'t_seconds': None, 'at': '2026-09-26T17:16:45', 'g': 1.4}]
        report = data({'place'}, payload)['route']
        self.assertIn(['Hard shocks', '2026-09-26 17:16:45 (1.4 g)'], report['facts'])
        self.assertIn(['Start position', 'Unsure: 30.22100°N 97.61200°W'], report['facts'])
        self.assertTrue(any('may be wrong' in note for note in report['notes']))
        self.assertFalse(any('may be wrong' in note for note in data(payload=payload)['route']['notes']))
        for status in ('none', 'locked', 'unavailable'):
            payload['evidence']['provenance']['route'] = {'status': status, 'reason': 'C:/secret'}
            self.assertIsNone(data({'place'}, payload)['route'])

    def test_road_signs_and_the_likely_state_are_never_in_the_report(self):
        payload = copy.deepcopy(PAYLOAD)
        payload['evidence']['provenance']['route'] = {'status': 'none'}
        payload['evidence']['provenance']['signs'] = {
            'status': 'checked', 'state': 'Ohio', 'checked_seconds': None,
            'signs': [{'kind': 'place', 'text': 'Signville', 't_seconds': 14.0}]}
        for include in (frozenset(), {'place'}, BOTH):
            report = str(data(include, payload))
            self.assertNotIn('Ohio', report)
            self.assertNotIn('Signville', report)

    def test_old_and_empty_records_give_empty_parts(self):
        for evidence in (None, {}, {'sha256': '', 'size_bytes': 0, 'uploaded_at': None, 'moments': None,
                                    'overlay': None, 'provenance': None},
                         {'moments': {'moments': None, 'possible': None}, 'provenance': {'route': None, 'hints': None}}):
            report = data(BOTH, {'evidence': evidence, 'artifacts': [
                {'id': 'p', 'kind': 'photo', 'metadata': None}]}, summary=None)
            self.assertEqual((report['file'], report['moments'], report['others'], report['route'], report['plates']),
                             ([], [], [], None, []))
            self.assertEqual(report['handover'], 'The original video file goes with this report.')

    def test_the_incident_comes_first_and_the_rest_is_counted(self):
        payload = copy.deepcopy(PAYLOAD)
        payload['evidence']['moments'] = {
            'moments': [{'t_seconds': float(t)} for t in (10, 20, 30, 40)],
            'possible': [{'t_seconds': float(t)} for t in range(50, 58)]}
        payload['moment_labels'] = [{'t_seconds': 40.0, 'verdict': 'incident'}]
        report = data(payload=payload)
        self.assertEqual([moment['name'] for moment in report['moments']], ['Moment 1', 'Moment 2', 'Moment 4'])
        self.assertEqual(len(report['others']) + report['others_more'], 9)


class StillsTests(SimpleTestCase):
    def _open(self, made, slot):
        return Image.open(io.BytesIO(made.images[slot]['data']))

    def _reddest(self, image):
        return max(red - green for red, green, _ in image.convert('RGB').getdata())

    def test_nothing_ticked_makes_the_sheets_small_and_covers_the_strips(self):
        made = stills()
        self.assertEqual(set(made.images), {'burst0', 'sheet'})   # no full frame
        for slot, size in (('burst0', (533, 240)), ('sheet', (640, 240))):
            image = self._open(made, slot)
            self.assertEqual(image.size, size)
            self.assertLess(self._reddest(image), 40)
            self.assertFalse(image.getexif())
            self.assertNotIn('comment', image.info)
        self.assertEqual(made.images['burst0']['caption'], 'From 0:25.2 to 0:27.2.')

    def test_the_strips_show_only_with_the_place(self):
        self.assertGreater(self._reddest(self._open(stills({'place'}), 'burst0')), 200)
        self.assertEqual(self._open(stills({'place'}), 'burst0').size, (533, 240))
        self.assertLess(self._reddest(self._open(stills({'plates'}), 'burst0')), 40)

    def test_both_ticked_keeps_full_size_and_adds_the_frame(self):
        made = stills(BOTH)
        self.assertEqual(set(made.images), {'burst0', 'frame0', 'sheet'})
        self.assertEqual(self._open(made, 'burst0').size, (1600, 720))
        self.assertLessEqual(self._open(made, 'frame0').width, 1600)
        self.assertNotIn('comment', self._open(made, 'burst0').info)

    def test_only_the_latest_attempt_is_used(self):
        self.assertEqual(set(stills(pictures={'old': PICTURES['old']}).images), set())

    def test_a_sheet_that_cannot_be_covered_is_left_out(self):
        for label in ('', None, 'Moment 1 burst', '7 frames'):
            payload = copy.deepcopy(PAYLOAD)
            payload['artifacts'][1]['label'] = label
            pictures = {'burst': jpeg(1600, 721)}
            self.assertEqual(stills(payload=payload, pictures=pictures).images, {}, label)
        self.assertIn('burst0', stills({'place'}, payload, pictures).images)

    def test_a_damaged_picture_is_left_out(self):
        self.assertEqual(stills(pictures={'burst': b'\xff\xd8\xff broken'}).images, {})


class LayoutTests(SimpleTestCase):
    def _choose(self, **pages):
        """pages: for each layout, (pages, first, last) for one part held, two and so on."""
        def measure(layout, hold):
            made = pages[layout][min(hold, len(pages[layout])) - 1]
            return dict(zip(('pages', 'first', 'last'), made))
        return report_pdf.choose_layout(measure)

    def test_the_layout_follows_how_full_the_pages_are(self):
        long = [(3, 700, 100)]
        two = [(2, 700, 400)]
        self.assertEqual(self._choose(normal=[(1, 600, 650)]), ('normal', 1))
        self.assertEqual(self._choose(normal=two, snug=[(1, 700, 720)]), ('snug', 1))
        self.assertEqual(self._choose(normal=two, snug=two), ('normal', 1))
        self.assertEqual(self._choose(normal=long, compact=two), ('compact', 1))
        # A short last page gets more parts, also past a step that changes nothing.
        short = (2, 690, 100)
        self.assertEqual(self._choose(normal=[short, short, (2, 560, 230)], snug=two), ('normal', 3))
        # But never so many that the first page is left mostly empty.
        self.assertEqual(self._choose(normal=[short, (2, 200, 600)], snug=two), ('normal', 1))


@skipUnless(HAS_TYPST, 'Typst is not installed')
class CompileTests(SimpleTestCase):
    def _pages(self, payload, include=frozenset(), summary='', sheets=PICTURES):
        """The PDF's pages as pictures: one PNG per page."""
        import typst

        with tempfile.TemporaryDirectory() as root:
            report_pdf.write_source(root, payload, stills(include, payload, sheets), summary, NOW)
            made = report_pdf.compile_folder(root)
            self.assertTrue(Path(root, 'report.pdf').read_bytes().startswith(b'%PDF'))
            pictures = typst.compile(str(Path(root, 'report.typ')), root=root, format='png', ppi=72,
                                     sys_inputs=made['sys_inputs'])
        return made['pages'], pictures if isinstance(pictures, list) else [pictures]

    def test_it_is_a_letter_page(self):
        pages, pictures = self._pages(PAYLOAD)
        self.assertLessEqual(pages, 2)
        self.assertEqual(Image.open(io.BytesIO(pictures[0])).size, (612, 792))

    def test_little_data_gives_one_page(self):
        for payload in ({'evidence': None, 'artifacts': []},
                        {'evidence': {'moments': {'available': True}}, 'artifacts': []}):
            self.assertEqual(self._pages(payload)[0], 1)

    def test_one_moment_with_its_pictures_gives_one_page(self):
        self.assertEqual(self._pages(PAYLOAD, summary='A bus was seen.')[0], 1)

    def _ends(self, picture):
        """How far down the text and pictures above the footer reach, in points."""
        page = Image.open(io.BytesIO(picture)).convert('L')
        body = page.crop((0, 0, page.width, page.height - 50)).point(lambda value: 255 if value < 200 else 0)
        return body.getbbox()[3]

    def test_two_pages_are_both_used(self):
        """The first is not left mostly empty, and the note is not alone on the last."""
        burst = PAYLOAD['artifacts'][1]
        # Moments, weaker signs, with the stored route, with the whole-video sheet.
        shapes = ((1, 1, True, True), (1, 3, True, True), (2, 2, True, True), (2, 5, True, False),
                  (3, 1, False, False), (3, 8, False, False))
        two_pages = 0
        for (moments, possible, route, sheet), include in itertools.product(shapes, (frozenset(), BOTH)):
            payload = copy.deepcopy(PAYLOAD)
            found = payload['evidence']['moments']
            found['moments'] = [{**found['moments'][0], 't_seconds': 26.25 + 5 * i} for i in range(moments)]
            found['possible'] = [{'t_seconds': 60.0 + i, 'score': 0.4, 'reasons': ['why']} for i in range(possible)]
            payload['artifacts'] = [{**burst, 'id': f'burst{i}', 't_seconds': 26.25 + 5 * i} for i in range(moments)]
            payload['artifacts'].append(PAYLOAD['artifacts'][4])   # the plate
            if sheet:
                payload['artifacts'].append(PAYLOAD['artifacts'][3])
            if not route:
                del payload['evidence']['provenance']['route']
            sheets = {'sheet': PICTURES['sheet'], **{f'burst{i}': PICTURES['burst'] for i in range(moments)}}
            with self.subTest(shape=(moments, possible, route, sheet), include=sorted(include)):
                pages, pictures = self._pages(payload, include, 'A bus.', sheets)
                self.assertLessEqual(pages, 2)
                if pages == 2:
                    two_pages += 1
                    self.assertGreater(self._ends(pictures[0]), 500)
                    self.assertGreater(self._ends(pictures[1]), 120)   # the note alone ends at about 60
        self.assertGreater(two_pages, 0)

    def test_one_moment_with_everything_ticked_fills_the_first_page(self):
        for summary in ('', 'A bus was seen.'):
            pages, pictures = self._pages(PAYLOAD, BOTH, summary)
            self.assertTrue(pages == 1 or self._ends(pictures[0]) > 500)

    def test_the_most_data_stays_on_two_pages(self):
        payload = copy.deepcopy(PAYLOAD)
        moments = payload['evidence']['moments']
        moments['moments'] = [{**moments['moments'][0], 't_seconds': 26.25 + i, 'reasons': ['why ' * 60] * 9}
                              for i in range(5)]
        moments['possible'] = [{'t_seconds': 60.0 + i, 'score': 0.4, 'reasons': ['why ' * 60]} for i in range(12)]
        burst = payload['artifacts'][1]
        payload['artifacts'] += [{**burst, 'id': f'burst{i}', 't_seconds': 26.25 + i} for i in (1, 2)]
        route = payload['evidence']['provenance']['route']
        route['places'] *= 5
        route['shocks'] *= 10
        payload['artifacts'][4]['metadata']['text']['plates'] = [
            {'text': f'S39 SC{i}', 'uncertain': [{'index': j, 'read': 'S', 'could_be': ['5', '8', '9']}
                                                for j in range(6)]} for i in range(9)]
        PICTURES_MORE = {**PICTURES, 'burst1': PICTURES['burst'], 'burst2': PICTURES['burst']}
        with tempfile.TemporaryDirectory() as root:
            report_pdf.write_source(root, payload, stills(BOTH, payload, PICTURES_MORE), 'Long. ' * 300, NOW)
            self.assertEqual(report_pdf.compile_folder(root)['pages'], 2)

    def test_text_is_never_run_as_markup(self):
        payload = copy.deepcopy(PAYLOAD)
        payload['evidence']['moments']['moments'][0]['reasons'] = ['#panic("x") *b* $x$ é <a> @b [c] \\ `']
        pages, _ = self._pages(payload, summary='#panic("y") = é')
        self.assertLessEqual(pages, 2)

    def test_the_file_data_names_nothing(self):
        pdf = report_pdf.build_pdf(PAYLOAD, stills(), 'A bus was seen.', NOW)
        self.assertIn(b'Incident report', pdf)
        for value in (b'Secret', b'Del Valle', b'S39 SCA', b'Exif', b'/Author', b'N30 W097'):
            self.assertNotIn(value, pdf)
