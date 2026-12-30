"""Tests for finding faces and plates (blur_areas.py). Every find is made up; no model is loaded."""

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import blur_areas
import visitor_copy
from clip_making import write_clip


def frame(width=1280, height=720):
    return np.zeros((height, width, 3), np.uint8)


def areas_of(finds_by_sample, seconds, fps=30.0):
    """The areas when sample number i finds finds_by_sample[i]."""
    finds = iter(finds_by_sample)
    sampler = blur_areas.AreaSampler(lambda _: next(finds), fps)
    for number in range(len(finds_by_sample)):
        sampler.take(number * sampler.step, frame())
    return sampler.areas(seconds)


def plate(x1, y1, x2, y2):
    return 'plate', 0.9, (x1, y1, x2, y2)


def covers(area, box):
    a, b = area['box'], box
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]


class AreaTests(unittest.TestCase):
    def test_a_moving_plate_is_covered_from_one_find_to_the_next(self):
        # It moves by more than its own width, so the bare boxes do not overlap.
        first, second = (100, 300, 140, 312), (150, 300, 190, 312)
        areas = areas_of([[plate(*first)], [plate(*second)]], seconds=1.0)
        self.assertEqual([(a['start'], a['end']) for a in areas], [(0.0, 0.2), (0.2, 0.4)])
        self.assertTrue(covers(areas[0], first) and covers(areas[0], second))
        self.assertTrue(covers(areas[1], second) and not covers(areas[1], first))

    def test_a_gap_of_two_samples_is_held(self):
        box = (100, 300, 140, 312)
        areas = areas_of([[plate(*box)], [], [], [plate(*box)]], seconds=2.0)
        for t in (0.0, 0.1, 0.2, 0.35, 0.5, 0.6, 0.75):
            self.assertTrue(any(a['start'] <= t <= a['end'] and covers(a, box) for a in areas), t)

    def test_a_single_find_is_kept_and_held_on_both_sides(self):
        areas = areas_of([[], [plate(100, 300, 140, 312)], [], [], []], seconds=1.0)
        self.assertEqual((areas[0]['start'], areas[-1]['end']), (0.0, 0.4))
        self.assertEqual({a['kind'] for a in areas}, {'plate'})

    def test_times_and_boxes_stay_inside_the_clip(self):
        areas = areas_of([[plate(-3, 0, 40, 12)], [plate(1250, 700, 1290, 730)]], seconds=0.3)
        for area in areas:
            self.assertGreaterEqual(area['start'], 0)
            self.assertLessEqual(area['end'], 0.3)
            self.assertLess(area['start'], area['end'])
            x1, y1, x2, y2 = area['box']
            self.assertTrue(0 <= x1 < x2 <= 1280 and 0 <= y1 < y2 <= 720)

    def test_a_face_and_a_plate_in_one_place_stay_apart(self):
        box = (100, 100, 140, 140)
        areas = areas_of([[('face', 0.5, box), ('plate', 0.5, box)]] * 2, seconds=0.4)
        self.assertEqual(sorted(a['kind'] for a in areas), ['face', 'face', 'plate', 'plate'])

    def test_nothing_found_gives_no_areas(self):
        self.assertEqual(areas_of([[], []], seconds=1.0), [])

    def test_the_sampler_never_thins_out_a_long_clip(self):
        sampler = blur_areas.AreaSampler(lambda _: [], 30.0)
        self.assertIsNone(sampler.last_index)
        self.assertTrue(sampler.wants(6 * 5000))
        self.assertFalse(sampler.wants(6 * 5000 + 3))
        self.assertEqual(blur_areas.AreaSampler(lambda _: [], 1.0).step, 1)
        self.assertEqual(blur_areas.AreaSampler(lambda _: [], 0.0).step, 6)


class ModelStepTests(unittest.TestCase):
    def test_tiles_cover_the_frame_and_are_full_size(self):
        for width, height in ((1280, 720), (1920, 1080), (2560, 1440), (2592, 1588)):
            whole, *parts = blur_areas.tiles(width, height)
            self.assertEqual(whole, (0, 0, width, height))
            seen = np.zeros((height, width), bool)
            for x1, y1, x2, y2 in parts:
                self.assertEqual((x2 - x1, y2 - y1), (640, 640))
                seen[y1:y2, x1:x2] = True
            self.assertTrue(seen.all())
            columns = sorted({p[0] for p in parts})
            self.assertTrue(all(b - a <= 480 for a, b in zip(columns, columns[1:])))

    def test_a_small_frame_is_looked_at_once(self):
        self.assertEqual(blur_areas.tiles(320, 240), [(0, 0, 320, 240)])

    def test_the_best_of_overlapping_finds_is_kept(self):
        boxes = [(0, 0, 10, 10), (1, 0, 11, 10), (50, 0, 60, 10)]
        self.assertEqual(blur_areas.keep_best(boxes, [0.5, 0.9, 0.4], 0.5), [1, 2])

    def test_a_face_is_decoded_to_input_pixels(self):
        heatmap, scale, offset = np.zeros((1, 1, 8, 16)), np.zeros((1, 2, 8, 16)), np.zeros((1, 2, 8, 16))
        heatmap[0, 0, 4, 10] = 0.8
        scale[0, :, 4, 10] = np.log(3), np.log(2)       # 12 high and 8 wide
        heatmap[0, 0, 0, 0] = 0.19                      # under the threshold
        [(score, box)] = blur_areas.decode_faces(heatmap, scale, offset, (64, 32))
        self.assertAlmostEqual(score, 0.8)
        np.testing.assert_allclose(box, (38, 12, 46, 24))


class ScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.clip = write_clip(self.folder / 'made-up.mp4', seconds=1, fps=10)
        self.before = hashlib.sha256(self.clip.read_bytes()).digest()

    def run_main(self, output, find=lambda _: [('face', 0.9, (10, 10, 20, 20))]):
        with mock.patch.object(blur_areas, 'Finder', return_value=find), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return blur_areas.main([str(self.clip), '--models', str(self.folder), '--output', str(output)])

    def test_writes_the_areas_and_leaves_the_clip_alone(self):
        output = self.folder / 'areas.json'
        self.assertEqual(self.run_main(output), 0)
        result = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual((result['width'], result['height'], result['fps']), (64, 48, 10.0))
        self.assertEqual((result['areas'][0]['start'], result['areas'][-1]['end']), (0.0, 1.0))
        self.assertEqual(set(result['areas'][0]), {'start', 'end', 'box', 'kind'})
        self.assertEqual(hashlib.sha256(self.clip.read_bytes()).digest(), self.before)

    def test_refuses_the_clip_as_its_output(self):
        link = self.folder / 'link.json'
        os.link(self.clip, link)
        for output in (self.clip, self.folder / 'x' / '..' / 'made-up.mp4', link):
            (self.folder / 'x').mkdir(exist_ok=True)
            with self.assertRaises(SystemExit):
                self.run_main(output)
        self.assertEqual(hashlib.sha256(self.clip.read_bytes()).digest(), self.before)

    def test_an_unreadable_clip_is_an_error_and_writes_nothing(self):
        self.clip.write_bytes(b'not a video')
        output = self.folder / 'areas.json'
        self.assertEqual(self.run_main(output), 1)
        self.assertFalse(output.exists())

    def test_missing_models_are_named(self):
        with self.assertRaisesRegex(RuntimeError, 'centerface_bnmerged.onnx is not in the models folder'):
            blur_areas.Finder(self.folder)

    def test_what_is_missing_for_every_clip_has_its_own_exit_code(self):
        output = self.folder / 'areas.json'
        command = [str(self.clip), '--models', str(self.folder), '--output', str(output)]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(blur_areas.main(command), blur_areas.EXIT_NOT_INSTALLED)
            for name in (blur_areas.FACE_MODEL, blur_areas.PLATE_MODEL):
                (self.folder / name).touch()
            with mock.patch.dict(sys.modules, {'onnxruntime': None}):
                self.assertEqual(blur_areas.main(command), blur_areas.EXIT_NOT_INSTALLED)
        self.assertEqual(visitor_copy.FINDER_EXIT_NOT_INSTALLED, blur_areas.EXIT_NOT_INSTALLED)
        self.assertFalse(output.exists())

    def test_importing_it_loads_no_model_library(self):
        import subprocess
        code = 'import sys, blur_areas; sys.exit(any(m in sys.modules for m in ("cv2", "onnx", "onnxruntime")))'
        self.assertEqual(subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent).returncode, 0)


if __name__ == '__main__':
    unittest.main()
