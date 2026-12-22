"""Tests for reading text on the owner's photos.

The pure tests use real Tesseract output from the 2026-09-26 case photo. The
image-reading tests draw made-up images in a temporary folder and stub the
Tesseract program, so no test needs Tesseract or a real photo.
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np
# Imported here because its import can run a program, which the stubbed subprocess.run would catch.
from numpy.testing import assert_allclose
from PIL import Image

import photo_text

CASE_LINES = [
    'Saaeecccomee |', 'pedid', 'UTAH', '12026', 'RENT-A-TRUCK', 'COTRUCKS.COM', '33.4761',
    'COMMERCIAL DUTY', 'eggs', '8 Se DRO ER <p SORE POE,', 'BARCQ', 'SENT-A-TRUCK', 'OMMERCLAL DUTY',
]
CASE_PLATE_READS = ['S39 SCA', 'S99 SCA', '539 SCA', 'S39 SCA', 'G99 OCA', 'G4 OP', 'OO', 'G3 O']


class IdentifierTests(unittest.TestCase):
    def test_the_case_photo(self):
        found = {(i['kind'], i['value']) for i in photo_text.find_identifiers(CASE_LINES)}
        self.assertEqual(found, {('state', 'Utah'), ('domain', 'cotrucks.com')})

    def test_a_domain_starting_its_line_may_be_truncated(self):
        # BARCOTRUCKS.COM came back as COTRUCKS.COM.
        cut, = photo_text.find_identifiers(['COTRUCKS.COM'])
        whole, = photo_text.find_identifiers(['WWW.BARCOTRUCKS.COM'])
        mid, = photo_text.find_identifiers(['VISIT barcotrucks.com'])
        self.assertTrue(cut['may_be_truncated'])
        self.assertFalse(whole['may_be_truncated'])
        self.assertEqual(whole['value'], 'barcotrucks.com')
        self.assertFalse(mid['may_be_truncated'])

    def test_carrier_numbers_link_to_fmcsa(self):
        found = photo_text.find_identifiers(['USDOT 1234567', 'U.S. DOT NO. 7654321', 'MC-123456'])
        by_kind = {(i['kind'], i['value']): i for i in found}
        self.assertIn('USDOT', by_kind[('usdot', '1234567')]['lookup'])
        self.assertIn('query_string=7654321', by_kind[('usdot', '7654321')]['lookup'])
        self.assertIn('MC_MX', by_kind[('mc', '123456')]['lookup'])

    def test_phone_numbers(self):
        found = photo_text.find_identifiers(['1.800.453.4761', '(512) 827-7020'])
        self.assertEqual([i['value'] for i in found if i['kind'] == 'phone'], ['800-453-4761', '512-827-7020'])

    def test_a_partial_number_is_not_a_phone(self):
        self.assertEqual(photo_text.find_identifiers(['33.4761', '4761']), [])

    def test_two_word_states(self):
        self.assertEqual(photo_text.find_identifiers(['NEW MEXICO'])[0]['value'], 'New Mexico')


class LegibleTests(unittest.TestCase):
    def test_signage_is_kept_and_texture_dropped(self):
        kept = photo_text.legible_lines(CASE_LINES)
        for sign in ('UTAH', 'RENT-A-TRUCK', 'COTRUCKS.COM', 'COMMERCIAL DUTY', 'BARCQ'):
            self.assertIn(sign, kept)
        for noise in ('Saaeecccomee', 'pedid', 'eggs', '8 Se DRO ER <p SORE POE,'):
            self.assertNotIn(noise, kept)

    def test_the_same_sign_read_twice_is_kept_once(self):
        kept = photo_text.legible_lines(CASE_LINES)
        self.assertNotIn('SENT-A-TRUCK', kept)
        self.assertNotIn('OMMERCLAL DUTY', kept)


class PlateTests(unittest.TestCase):
    def test_the_case_plate_is_read_with_its_doubt_flagged(self):
        reading = photo_text.plate_consensus(CASE_PLATE_READS)
        # The plate says S39 9CA. Every read agreed on S at position 3, so the
        # vote alone would be confidently wrong; the confusable flag is what
        # puts the 9 in front of a person.
        self.assertEqual(reading['text'], 'S39 SCA')
        position = next(u for u in reading['uncertain'] if u['index'] == 3)
        self.assertIn('9', position['could_be'])

    def test_characters_nobody_confuses_are_not_flagged(self):
        reading = photo_text.plate_consensus(['AHC 3434', 'AHC 3434', 'AHC 3434'])
        self.assertEqual(reading['text'], 'AHC 3434')
        self.assertEqual(reading['uncertain'], [])
        # B-8, 1-I-7 and 2-Z are confusable pairs, so these are all flagged.
        confusable = photo_text.plate_consensus(['ABC 1234'] * 3)
        self.assertEqual([u['index'] for u in confusable['uncertain']], [1, 3, 4])

    def test_disagreement_is_flagged_even_for_unconfusable_characters(self):
        reading = photo_text.plate_consensus(['AHC 3434', 'AHC 3434', 'AXC 3434'])
        position = next(u for u in reading['uncertain'] if u['index'] == 1)
        self.assertEqual(position['could_be'], ['X'])
        self.assertAlmostEqual(position['agreement'], 0.67, places=2)

    def test_one_stray_read_among_many_is_not_a_doubt(self):
        reads = ['AHC 3434'] * 9 + ['AXC 3434']
        self.assertEqual(photo_text.plate_consensus(reads)['uncertain'], [])
        reads = ['AHC 3434'] * 8 + ['AXC 3434'] * 2
        self.assertEqual([u['index'] for u in photo_text.plate_consensus(reads)['uncertain']], [1])

    def test_too_few_plausible_reads_is_no_plate(self):
        self.assertIsNone(photo_text.plate_consensus(['S39 SCA']))
        self.assertIsNone(photo_text.plate_consensus(['CIQROP', 'NEN', 'AE']))   # no digits

    def test_the_same_plate_found_twice_is_one_candidate(self):
        # The plate and its frame, as on the case photo.
        groups = photo_text.group_regions([(1296, 3788, 984, 404), (1408, 3796, 764, 372), (100, 100, 200, 100)])
        self.assertEqual(sorted(len(g) for g in groups), [1, 2])


FAKE_TESSERACT = 'fake-tesseract'
SIGN_OUTPUT = 'EXAMPLE HAULING\n\nUSDOT 1234567\n   \n'
PLATE_OUTPUT = 'KVW 4343\n'
PLATE_BOX = (600, 500, 400, 200)    # x, y, width, height


def drawn_photo(plate: bool = True):
    """A grey 1600 x 1200 image, with a white plate-shaped rectangle if asked."""
    image = np.full((1200, 1600, 3), 128, np.uint8)
    if plate:
        x, y, w, h = PLATE_BOX
        cv2.rectangle(image, (x, y), (x + w - 1, y + h - 1), (255, 255, 255), cv2.FILLED)
    return image


class StubbedTesseractTests(unittest.TestCase):
    """No program is started: each call is recorded and answered by page mode."""

    def setUp(self):
        self.calls = []
        self.output = {'11': SIGN_OUTPUT, '7': PLATE_OUTPUT, '8': PLATE_OUTPUT}
        run = mock.patch.object(photo_text.subprocess, 'run', side_effect=self.fake_run)
        find = mock.patch.object(photo_text.overlay, 'find_tesseract', return_value=FAKE_TESSERACT)
        self.run_stub = run.start()
        self.find_stub = find.start()
        self.addCleanup(mock.patch.stopall)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def fake_run(self, args, **kwargs):
        image = cv2.imdecode(np.frombuffer(kwargs['input'], np.uint8), cv2.IMREAD_UNCHANGED)
        self.calls.append((args, image.shape[:2]))
        output = self.output.get(args[args.index('--psm') + 1], '')
        return subprocess.CompletedProcess(args, 0, stdout=output.encode('utf-8'), stderr=b'')

    def save_photo(self, image) -> str:
        path = os.path.join(self.folder, 'photo.png')
        self.assertTrue(cv2.imwrite(path, image))
        return path


class OcrTests(StubbedTesseractTests):
    def test_the_page_mode_is_passed_and_blank_lines_are_dropped(self):
        lines = photo_text._ocr(FAKE_TESSERACT, drawn_photo(), '11')
        self.assertEqual(lines, ['EXAMPLE HAULING', 'USDOT 1234567'])
        args, _ = self.calls[0]
        self.assertEqual(args, [FAKE_TESSERACT, 'stdin', 'stdout', '--psm', '11'])

    def test_the_whitelist_is_passed_when_given(self):
        photo_text._ocr(FAKE_TESSERACT, drawn_photo(), '7', 'ABC123')
        args, _ = self.calls[0]
        self.assertEqual(args, [FAKE_TESSERACT, 'stdin', 'stdout', '--psm', '7',
                                '-c', 'tessedit_char_whitelist=ABC123'])

    def test_a_wide_image_is_read_in_several_tiles(self):
        lines = photo_text._tiled_lines(FAKE_TESSERACT, np.full((600, 2000, 3), 128, np.uint8))
        # Two tiles at full size, then the whole image at half size.
        self.assertEqual([shape for _, shape in self.calls], [(600, 1400), (600, 900), (300, 1000)])
        self.assertEqual(lines, ['EXAMPLE HAULING', 'USDOT 1234567'] * 3)


class LoadPhotoTests(StubbedTesseractTests):
    def test_a_sideways_jpeg_comes_back_upright_in_bgr_order(self):
        stored = np.full((80, 160, 3), 255, np.uint8)    # RGB, wide
        stored[:32, :32] = (255, 0, 0)                   # red, top left
        exif = Image.Exif()
        exif[0x0112] = 6                                 # Orientation: turn 90 degrees clockwise to view
        path = os.path.join(self.folder, 'sideways.jpg')
        Image.fromarray(stored).save(path, quality=95, subsampling=0, exif=exif)

        image = photo_text.load_photo(path)

        self.assertEqual(image.shape, (160, 80, 3))
        assert_allclose(image[16, 64], (0, 0, 255), atol=10)        # top right, BGR
        assert_allclose(image[16, 16], (255, 255, 255), atol=10)    # top left


class ReadTests(StubbedTesseractTests):
    def assert_near_the_drawn_plate(self, bbox):
        # Regions are found at quarter size, so edges land within a few small pixels.
        assert_allclose(bbox, PLATE_BOX, atol=16)

    def test_the_drawn_plate_shape_is_found(self):
        regions = photo_text.plate_regions(drawn_photo())
        self.assertTrue(regions)
        for region in regions:
            self.assert_near_the_drawn_plate(region)

    def test_a_photo_is_read_from_start_to_finish(self):
        out_dir = os.path.join(self.folder, 'crops')
        messages = []

        findings, artifacts = photo_text.read(self.save_photo(drawn_photo()), out_dir, 'a1', log=messages.append)

        self.assertTrue(findings['available'])
        self.assertEqual(findings['legible'], ['EXAMPLE HAULING', 'USDOT 1234567'])
        self.assertEqual([(i['kind'], i['value']) for i in findings['identifiers']], [('usdot', '1234567')])
        plate, = findings['plates']
        self.assertEqual(plate['text'], 'KVW 4343')
        self.assertEqual(plate['uncertain'], [])
        self.assert_near_the_drawn_plate(plate['bbox'])

        x, y, width, height = plate['bbox']
        target = os.path.join(out_dir, 'photo_a1_plate1.jpg')
        self.assertEqual(artifacts, [{
            'path': target, 'kind': 'plate_crop', 'bbox': [x, y, width, height],
            'label': 'Plate candidate: KVW 4343', 'width': width, 'height': height,
            'source_artifact_id': 'a1',
        }])
        self.assertEqual(cv2.imread(target).shape, (height, width, 3))
        self.assertEqual(messages, ['Photo a1: 2 legible line(s), 1 identifier(s), 1 plate candidate(s)'])
        for args, _ in self.calls:
            self.assertEqual(args[0], FAKE_TESSERACT)
            whitelisted = f'tessedit_char_whitelist={photo_text.PLATE_WHITELIST}' in args
            self.assertEqual(whitelisted, args[args.index('--psm') + 1] in ('7', '8'))

    def test_without_an_out_dir_no_file_is_written(self):
        path = self.save_photo(drawn_photo())
        with mock.patch.object(cv2, 'imwrite') as imwrite:
            findings, artifacts = photo_text.read(path, None, 'a1')
        imwrite.assert_not_called()
        self.assertEqual(artifacts, [])
        self.assertEqual([p['text'] for p in findings['plates']], ['KVW 4343'])

    def test_no_plate_shape_gives_no_plates(self):
        out_dir = os.path.join(self.folder, 'crops')
        findings, artifacts = photo_text.read(self.save_photo(drawn_photo(plate=False)), out_dir, 'a1')
        self.assertEqual(findings['plates'], [])
        self.assertEqual(artifacts, [])
        self.assertFalse(os.path.exists(out_dir))
        self.assertEqual(findings['legible'], ['EXAMPLE HAULING', 'USDOT 1234567'])

    def test_a_plate_shape_that_reads_as_nothing_is_no_plate(self):
        self.output = {}
        findings, artifacts = photo_text.read(self.save_photo(drawn_photo()), self.folder, 'a1')
        self.assertEqual(findings['plates'], [])
        self.assertEqual(artifacts, [])

    def test_tesseract_not_installed(self):
        self.find_stub.return_value = None
        result = photo_text.read(os.path.join(self.folder, 'never-opened.jpg'), self.folder, 'a1')
        self.assertEqual(result, ({'available': False, 'reason': 'Tesseract is not installed on this worker'}, []))
        self.run_stub.assert_not_called()


if __name__ == '__main__':
    unittest.main()
