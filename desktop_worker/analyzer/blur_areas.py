"""Find faces and license plates in a clip and write them as timed areas.

    python blur_areas.py CLIP --models DIR --output areas.json

visitor_copy.py --find-areas runs this on samples of a clip before it makes the
copy for visitors, and eval/blur_trial.py measures it; the analysis does not
call it. It reads the clip and writes nothing but the areas:

    {"width", "height", "fps", "areas": [{"start", "end", "box": [x1, y1, x2, y2], "kind"}]}

`kind` is "face" or "plate", times are seconds and boxes are pixels of the full
frame. An area counts at both of its ends. Times follow the frame rate in the
file's header, as in analyze.py.

The clip is looked at five times a second. Finds that belong together are
linked, and one area covers everything from one find to the next, so nothing
shows in between. The models and where to get them are in the README.

Exits with 1 when the clip cannot be read, and with 3 when a model or a package
is missing or CUDA does not start, so that no clip can be looked at.

The face model is CenterFace (https://github.com/Star-Clouds/CenterFace). Its
decoding in decode_faces() and dynamic_face_model() is adapted from deface
(https://github.com/ORB-HD/deface, deface/centerface.py). Both are under this
license:

MIT License

Copyright (c) 2019 StarClouds
Copyright (c) 2020 Martin Drawitsch

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import tracking

# Settings. They are the models' own defaults or were chosen by reasoning, and
# were committed before the models saw an open drive. Never tune them on the
# golden set, which those drives belong to.
SAMPLES_PER_SECOND = 5.0
FACE_THRESHOLD = 0.2          # deface's default
FACE_MAX_OVERLAP = 0.3        # deface's non-maximum suppression
PLATE_THRESHOLD = 0.4         # the model card's value
PLATE_MAX_OVERLAP = 0.5
TILE = 640                    # the plate model's input, so a tile is seen at full size
TILE_OVERLAP = 160            # wider than nearly every plate, so one tile holds it whole
PAD = 0.15                    # share of the box added on each side; deface's mask is 1.3 times the find
LINK_GROWTH = 3.0             # boxes are linked at this size: a small plate moves further than itself

FACE_MODEL = 'centerface_bnmerged.onnx'
PLATE_MODEL = 'plate_tinylens.onnx'

EXIT_NOT_INSTALLED = 3


class NotInstalled(RuntimeError):
    """A model, a package or CUDA is missing: this fails for every clip."""


# --- The two models -----------------------------------------------------------

def keep_best(boxes, scores, max_overlap: float) -> list[int]:
    """Non-maximum suppression: indexes of the boxes to keep, best score first."""
    kept: list[int] = []
    for index in sorted(range(len(boxes)), key=lambda i: -scores[i]):
        if all(tracking.iou(boxes[index], boxes[other]) < max_overlap for other in kept):
            kept.append(index)
    return kept


def decode_faces(heatmap, scale, offset, size) -> list[tuple]:
    """(score, box) of each face, in pixels of the network's input; `size` is its (width, height)."""
    import numpy as np

    width, height = size
    boxes, scores = [], []
    for row, column in zip(*np.where(heatmap[0, 0] > FACE_THRESHOLD)):
        tall, wide = np.exp(scale[0, :, row, column]) * 4
        down, right = offset[0, :, row, column]
        x1 = min(max(0.0, (column + right + 0.5) * 4 - wide / 2), width)
        y1 = min(max(0.0, (row + down + 0.5) * 4 - tall / 2), height)
        boxes.append((float(x1), float(y1), float(min(x1 + wide, width)), float(min(y1 + tall, height))))
        scores.append(float(heatmap[0, 0, row, column]))
    return [(scores[i], boxes[i]) for i in keep_best(boxes, scores, FACE_MAX_OVERLAP)]


def dynamic_face_model(path: Path) -> bytes:
    """The face model with its fixed input size (and the weights listed as inputs) taken out."""
    import onnx

    model = onnx.load(str(path))
    graph = model.graph
    weights = {item.name for item in graph.initializer}
    inputs = [item for item in graph.input if item.name not in weights]
    del graph.input[:]
    graph.input.extend(inputs)
    del graph.value_info[:]
    for item, names in [(i, ('n', None, 'height', 'width')) for i in graph.input] + \
                       [(o, ('n', None, 'rows', 'columns')) for o in graph.output]:
        for dimension, name in zip(item.type.tensor_type.shape.dim, names):
            if name:
                dimension.dim_param = name
    return model.SerializeToString()


def tiles(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """The whole frame, then overlapping tiles that cover all of it."""
    def starts(length):
        last = max(0, length - TILE)
        count = -(-last // (TILE - TILE_OVERLAP)) + 1
        return [round(last * i / (count - 1)) if count > 1 else 0 for i in range(count)]

    whole = (0, 0, width, height)
    parts = [(x, y, min(x + TILE, width), min(y + TILE, height)) for y in starts(height) for x in starts(width)]
    return [whole] + [part for part in parts if part != whole]


def start_session(source, device: str):
    """One model in onnxruntime, on `device` and nowhere else."""
    import onnxruntime

    wanted = 'CUDAExecutionProvider' if device == 'cuda' else 'CPUExecutionProvider'
    # Grow memory by what is asked for, not by doubling: frame sizes vary per clip.
    options = {'arena_extend_strategy': 'kSameAsRequested'} if device == 'cuda' else {}
    loaded = onnxruntime.InferenceSession(source, providers=[(wanted, options)])
    if loaded.get_providers()[0] != wanted:
        raise NotInstalled('CUDA could not be started for the models. Pass --cuda-libraries with the '
                           'folder of the CUDA 13 libraries, or --device cpu, which is much slower.')
    return loaded


class Finder:
    """Both models. Calling it with a BGR frame gives (kind, score, box) finds.

    With faces=False only plates() works, and neither the face model nor onnx is needed.
    """

    def __init__(self, models: Path, device: str = 'cuda', cuda_libraries: Path | None = None, faces: bool = True):
        for name in (FACE_MODEL, PLATE_MODEL) if faces else (PLATE_MODEL,):
            if not (Path(models) / name).is_file():
                raise NotInstalled(f'{name} is not in the models folder; see the README')
        if cuda_libraries:
            folder = str(Path(cuda_libraries).resolve())
            os.environ['PATH'] = folder + os.pathsep + os.environ.get('PATH', '')
            if hasattr(os, 'add_dll_directory'):
                try:
                    self._libraries = os.add_dll_directory(folder)
                except OSError as error:
                    raise NotInstalled(f'the folder of the CUDA libraries cannot be used: {error}') from error
        try:
            import cv2  # noqa: F401  (used further down; a missing package is found here)
            import numpy  # noqa: F401
            import onnxruntime
            if faces:
                import onnx  # noqa: F401
        except ImportError as error:
            raise NotInstalled(f'a package of requirements-blur.txt is missing: {error}') from error

        onnxruntime.set_default_logger_severity(3)
        if faces:
            self._faces = start_session(dynamic_face_model(Path(models) / FACE_MODEL), device)
            self._face_input = self._faces.get_inputs()[0].name
        self._plates = start_session(str(Path(models) / PLATE_MODEL), device)
        self._plate_input = self._plates.get_inputs()[0].name

    def __call__(self, frame) -> list[tuple]:
        return self.faces(frame) + self.plates(frame)

    def faces(self, frame) -> list[tuple]:
        import cv2

        height, width = frame.shape[:2]
        size = (-(-width // 32) * 32, -(-height // 32) * 32)
        # The network wants RGB from 0 to 255: deface hands it RGB frames unswapped.
        blob = cv2.dnn.blobFromImage(frame, 1.0, size, (0, 0, 0), swapRB=True, crop=False)
        heatmap, scale, offset = self._faces.run(None, {self._face_input: blob})[:3]
        across, down = width / size[0], height / size[1]
        return [('face', score, (x1 * across, y1 * down, x2 * across, y2 * down))
                for score, (x1, y1, x2, y2) in decode_faces(heatmap, scale, offset, size)]

    def plates(self, frame) -> list[tuple]:
        import cv2

        height, width = frame.shape[:2]
        boxes, scores = [], []
        for left, top, right, bottom in tiles(width, height):
            blob = cv2.dnn.blobFromImage(frame[top:bottom, left:right], 1 / 255, (TILE, TILE), (0, 0, 0),
                                         swapRB=True, crop=False)
            found, places = self._plates.run(['scores', 'boxes'], {self._plate_input: blob})
            for score, (x, y, w, h) in zip(found[0, :, 0], places[0]):
                if score > PLATE_THRESHOLD:
                    wide, tall = right - left, bottom - top
                    boxes.append((float(left + (x - w / 2) * wide), float(top + (y - h / 2) * tall),
                                  float(left + (x + w / 2) * wide), float(top + (y + h / 2) * tall)))
                    scores.append(float(score))
        return [('plate', scores[i], boxes[i]) for i in keep_best(boxes, scores, PLATE_MAX_OVERLAP)]


# --- From finds to areas --------------------------------------------------------

def scaled(box, factor: float) -> tuple[float, float, float, float]:
    """`box` made `factor` times as wide and tall around its centre."""
    x1, y1, x2, y2 = box
    x, y, w, h = (x1 + x2) / 2, (y1 + y2) / 2, (x2 - x1) * factor / 2, (y2 - y1) * factor / 2
    return x - w, y - h, x + w, y + h


class AreaSampler:
    """frames.scan consumer: looks for faces and plates five times a second, to the end of the clip."""

    last_index = None

    def __init__(self, find, fps: float):
        self._find = find
        self.fps = fps if fps and fps > 0 else 30.0
        self.step = max(1, round(self.fps / SAMPLES_PER_SECOND))
        self.width = self.height = 0
        self._tracker = tracking.Tracker()

    def wants(self, index: int) -> bool:
        return index % self.step == 0

    def take(self, index: int, frame) -> None:
        self.height, self.width = (int(v) for v in frame.shape[:2])
        self._tracker.update(index / self.fps, [(kind, score, scaled(box, LINK_GROWTH))
                                                for kind, score, box in self._find(frame)])

    def areas(self, seconds: float) -> list[dict]:
        """The areas of a clip that is `seconds` long, in order of time.

        Between two finds the area covers both. The first and last find are
        held for one more step, and a single find is kept: a missed face is
        worse than one blur too many.
        """
        hold = self.step / self.fps
        result = []
        for track in self._tracker.tracks():
            finds = [(o['t_seconds'], scaled(o['bbox'], 1 / LINK_GROWTH)) for o in track['observations']]
            first, last = finds[0], finds[-1]
            finds = [(first[0] - hold, first[1]), *finds, (last[0] + hold, last[1])]
            for (start, before), (end, after) in zip(finds, finds[1:]):
                area = self._area(track['label'], start, end, before, after, seconds)
                if area:
                    result.append(area)
        return sorted(result, key=lambda a: (a['start'], a['end'], a['kind'], a['box']))

    def _area(self, kind, start, end, before, after, seconds) -> dict | None:
        start, end = max(0.0, start), min(seconds, end)
        x1, y1, x2, y2 = scaled((min(before[0], after[0]), min(before[1], after[1]),
                                 max(before[2], after[2]), max(before[3], after[3])), 1 + 2 * PAD)
        box = [round(max(0.0, x1), 1), round(max(0.0, y1), 1),
               round(min(float(self.width), x2), 1), round(min(float(self.height), y2), 1)]
        if end <= start or box[2] <= box[0] or box[3] <= box[1]:
            return None
        return {'start': round(start, 3), 'end': round(end, 3), 'box': box, 'kind': kind}


def find_areas(clip: Path, find) -> dict:
    """The timed areas of one clip; `find` is a Finder. Raises RuntimeError for an unreadable clip."""
    import cv2

    import frames

    capture = cv2.VideoCapture(str(clip))
    try:
        if not capture.isOpened():
            raise RuntimeError('the clip could not be opened')
        sampler = AreaSampler(find, float(capture.get(cv2.CAP_PROP_FPS) or 0.0))
        count = frames.feed(capture, [sampler])
    finally:
        capture.release()
    if not sampler.width:
        raise RuntimeError('no picture of the clip could be read')
    return {'width': sampler.width, 'height': sampler.height, 'fps': round(sampler.fps, 3),
            'areas': sampler.areas(count / sampler.fps)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('clip', type=Path)
    parser.add_argument('--models', type=Path, required=True, help='folder with the two model files')
    parser.add_argument('--output', type=Path, required=True, help='the JSON file to write')
    parser.add_argument('--device', choices=('cuda', 'cpu'), default='cuda')
    parser.add_argument('--cuda-libraries', type=Path, help="folder with CUDA 13's libraries, if they are not on PATH")
    args = parser.parse_args(argv)
    if not args.clip.is_file():
        parser.error('the clip does not exist')
    # samefile also sees through links, and through another spelling of the name.
    if args.output.exists() and args.output.samefile(args.clip):
        parser.error('--output is the clip itself; the original is never written to')
    try:
        result = find_areas(args.clip, Finder(args.models, args.device, args.cuda_libraries))
    except NotInstalled as error:
        print(f'Error: {error}', file=sys.stderr)
        return EXIT_NOT_INSTALLED
    except RuntimeError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    args.output.write_text(json.dumps(result) + '\n', encoding='utf-8')
    print(f"{len(result['areas'])} areas written")
    return 0


if __name__ == '__main__':
    sys.exit(main())
