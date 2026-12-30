"""Tests for eval/speed.py: the synthetic clip and the timing runner.

The runner is pointed at a stub analyzer folder whose analyze.py prints fixed
result lines, so no real analysis runs.
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path

import cv2

ANALYZER = Path(__file__).parent
_spec = importlib.util.spec_from_file_location('speed', ANALYZER / 'eval' / 'speed.py')
speed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(speed)

STUB = textwrap.dedent('''
    import json, os, sys
    # Each run takes the next time from a counter file, so the median is checkable.
    counter = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'count.txt')
    n = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, 'w').write(str(n + 1))
    assert os.environ['ANALYZER_SIGNS'] == '0'
    assert '--out-dir' in sys.argv and os.path.isdir(sys.argv[sys.argv.index('--out-dir') + 1])
    if os.environ.get('STUB_FAIL'):
        sys.stderr.write('boom\\n'); sys.exit(5)
    print(json.dumps({'type': 'progress', 'stage': 'analyzing', 'progress': 10}))
    print(json.dumps({'type': 'result', 'summary': '', 'tags': ['car'], 'events': [],
                      'metadata': {'analyzer_version': 'detect-9.9', 'analysis_seconds': [3.0, 1.0, 2.0][n % 3],
                                   'detection': {'device': 'cuda'},
                                   'classification': {'looks_like_dashcam': True}},
                      'private': {}, 'artifacts': []}))
''')


class MakeClipTests(unittest.TestCase):
    def test_the_clip_is_deterministic_and_has_its_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = os.path.join(tmp, 'a.mp4'), os.path.join(tmp, 'b.mp4')
            self.assertEqual(speed.make_clip(first, seconds=1, width=320, height=180, fps=10), 10)
            speed.make_clip(second, seconds=1, width=320, height=180, fps=10)
            self.assertEqual(Path(first).read_bytes(), Path(second).read_bytes())
            capture = cv2.VideoCapture(first)
            try:
                self.assertEqual(int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), 10)
                self.assertEqual(int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), 320)
                self.assertEqual(int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), 180)
                ok, frame = capture.read()
                self.assertTrue(ok)
                self.assertGreater(float(frame.std()), 5.0)   # textured, not flat
            finally:
                capture.release()

    def test_the_defaults_are_the_cards_clip(self):
        self.assertEqual((speed.CLIP_SECONDS, speed.CLIP_SIZE, speed.CLIP_FPS), (120, (1920, 1080), 30))


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.analyzer = os.path.join(self.tmp.name, 'stub')
        os.makedirs(self.analyzer)
        Path(self.analyzer, 'analyze.py').write_text(STUB)
        self.video = os.path.join(self.tmp.name, 'clip.mp4')
        Path(self.video).write_bytes(b'')

    def tearDown(self):
        os.environ.pop('STUB_FAIL', None)
        self.tmp.cleanup()

    def _main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = speed.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_one_line_per_video_with_the_median(self):
        code, out, _ = self._main(self.video, self.video, '--runs', '3', '--analyzer', self.analyzer)
        self.assertEqual(code, 0)
        lines = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(len(lines), 2)
        line = lines[0]
        self.assertEqual(line['analyzer_version'], 'detect-9.9')
        self.assertEqual(line['device'], 'cuda')
        self.assertEqual(line['runs'], 3)
        self.assertEqual(line['seconds'], [3.0, 1.0, 2.0])
        self.assertEqual(line['analysis_seconds'], 2.0)
        self.assertEqual(line['tags'], ['car'])
        self.assertIs(line['looks_like_dashcam'], True)
        self.assertEqual(line['video'], 'clip.mp4')

    def test_a_failed_run_exits_1_with_its_stderr(self):
        os.environ['STUB_FAIL'] = '1'
        code, out, err = self._main(self.video, '--runs', '1', '--analyzer', self.analyzer)
        self.assertEqual(code, 1)
        self.assertEqual(out, '')
        self.assertIn('exited 5', err)
        self.assertIn('boom', err)


if __name__ == '__main__':
    unittest.main()
