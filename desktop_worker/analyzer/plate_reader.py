"""Read the license plates in one clip, as a lead for its owner and never as proof.

    python plate_reader.py CLIP --models DIR --output DIR
    python plate_reader.py --check --models DIR      # exit code 0 when it can run

It writes result.json and one picture for each reading into the output folder:

    {"plates": [{"text", "t_seconds", "picture"}]}

When the looking stopped before the end of the clip, "checked_seconds" is there
too and says how far it got.

The clip is looked at five times a second with the plate finder of blur_areas.py.
Finds that belong together are linked, the clearest pictures of each plate are
read one by one, and the reads vote on every character. A character that is not
certain is "?". What is printed is a count: no reading is ever printed, also not
in an error message.

Exits with 1 when the clip cannot be read, and with 3 when a model or a package
is missing or CUDA does not start, so that no clip can be looked at.

The reader is the model cct_s_v2_global of fast-plate-ocr, the one FastALPR uses
(https://github.com/ankandrew/fast-plate-ocr, MIT for code and weights). It is
run directly, because the package brings a second OpenCV. eval/plate_trial.py
measures all of this; the numbers are in eval/RESULTS.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

import blur_areas
import tracking

READER_MODEL = 'cct_s_v2_global.onnx'
ALPHABET = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_'     # the model's own; "_" fills up a short plate
PAD = ALPHABET.index('_')
INPUT_WIDTH, INPUT_HEIGHT = 128, 64

BEST_CROPS = 15               # pictures of one plate that are read
MIN_SURE = 4                  # a reading with fewer certain characters says too little
MAX_PLATES = 10
MAX_LOOKING_SECONDS = 15 * 60
EDGE = 2                      # pixels; a plate this close to the edge of the picture may be cut off
PICTURE_GROWTH = 1.6          # the saved picture shows this much more than the plate
PICTURE_WIDTH = 320


class Settings(NamedTuple):
    """Chosen by eval/plate_trial.py on made-up plates only; never tune them on a drive."""
    min_width: int = 35           # pixels; a smaller picture of a plate is not read
    min_reads: int = 4            # pictures that must agree on the number of characters
    min_probability: float = 0.9  # mean over those reads, for one character
    min_agreement: float = 0.6    # share of all reads that show this character here


SETTINGS = Settings()


# --- Reading --------------------------------------------------------------------

class Reader:
    """The character model. Calling it with BGR crops gives their probabilities, [crop, place, character]."""

    def __init__(self, models: Path):
        path = Path(models) / READER_MODEL
        if not path.is_file():
            raise blur_areas.NotInstalled(f'{READER_MODEL} is not in the models folder; see the README')
        # On the processor: the model is small, and the graphics card is for the finder.
        self._model = blur_areas.start_session(str(path), 'cpu')
        self._input = self._model.get_inputs()[0].name

    def __call__(self, crops):
        import cv2
        import numpy as np

        batch = np.stack([cv2.cvtColor(cv2.resize(crop, (INPUT_WIDTH, INPUT_HEIGHT), interpolation=cv2.INTER_LINEAR),
                                       cv2.COLOR_BGR2RGB) for crop in crops])
        return self._model.run(['plate'], {self._input: batch})[0]


def vote(reads, settings: Settings = SETTINGS) -> str:
    """The text that several reads of one plate agree on, with "?" for each character in doubt.

    `reads` holds probabilities, [read, place, character]. The most common number
    of characters wins, and only reads of that length say which characters they are.
    """
    lengths = []
    for read in reads:
        filled = [place for place, row in enumerate(read) if row.argmax() != PAD]
        lengths.append(filled[-1] + 1 if filled else 0)
    if not lengths:
        return ''
    length, count = max(Counter(lengths).items(), key=lambda item: (item[1], item[0]))
    if count < settings.min_reads:
        return '?' * length
    chosen = [read for read, own in zip(reads, lengths) if own == length]
    text = ''
    for place in range(length):
        mean = sum(read[place] for read in chosen) / count
        best = int(mean.argmax())
        agreeing = sum(int(read[place].argmax()) == best for read in chosen) / len(lengths)
        sure = best != PAD and mean[best] >= settings.min_probability and agreeing >= settings.min_agreement
        text += ALPHABET[best] if sure else '?'
    return text


def sure_characters(text: str) -> int:
    return len(text) - text.count('?')


def settle(reads, widths, settings: Settings = SETTINGS) -> str:
    """The reading of one plate, or '' when too little of it is certain. `widths` are those of its pictures."""
    wide = [read for read, width in zip(reads, widths) if width >= settings.min_width]
    text = vote(wide, settings)
    return text if sure_characters(text) >= MIN_SURE else ''


def read_plate(crops, reader) -> str:
    return settle(reader(crops), [crop.shape[1] for crop in crops])


# --- Looking for plates ---------------------------------------------------------

def cut(frame, box):
    """The part of the frame inside `box`, as a copy."""
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = (round(v) for v in box)
    return frame[max(0, y1):min(height, y2), max(0, x1):min(width, x2)].copy()


class PlateSampler:
    """frames.scan consumer: follows each plate and keeps its clearest pictures."""

    last_index = None

    def __init__(self, find, fps: float, min_width: int = SETTINGS.min_width,
                 max_seconds: float = MAX_LOOKING_SECONDS):
        self._find = find
        self.fps = fps if fps and fps > 0 else 30.0
        self.step = max(1, round(self.fps / blur_areas.SAMPLES_PER_SECOND))
        self.looked = 0               # pictures looked at
        self.stopped_at: float | None = None   # the first time in the clip that was not looked at
        self._min_width = min_width
        self._deadline = time.monotonic() + max_seconds
        self._tracker = tracking.Tracker()
        self._best = defaultdict(list)

    def wants(self, index: int) -> bool:
        if self.stopped_at is not None or index % self.step:
            return False
        if time.monotonic() > self._deadline:
            self.stopped_at = round(index / self.fps, 1)
            return False
        return True

    def take(self, index: int, frame) -> None:
        self.looked += 1
        self._tracker.update(index / self.fps, [(kind, score, blur_areas.scaled(box, blur_areas.LINK_GROWTH))
                                                for kind, score, box in self._find(frame)])
        height, width = frame.shape[:2]
        for number, seen in self._tracker.latest():
            box = x1, y1, x2, y2 = blur_areas.scaled(seen['bbox'], 1 / blur_areas.LINK_GROWTH)
            if x1 < EDGE or y1 < EDGE or x2 > width - EDGE or y2 > height - EDGE:
                continue
            crop = cut(frame, box)
            if crop.shape[1] < self._min_width or not crop.shape[0]:
                continue
            kept = self._best[number]
            clearness = seen['confidence'] * (x2 - x1) * (y2 - y1)
            if len(kept) == BEST_CROPS and clearness <= kept[-1]['clearness']:
                continue
            kept.append({'clearness': clearness, 't_seconds': seen['t_seconds'], 'crop': crop,
                         'picture': cut(frame, blur_areas.scaled(box, PICTURE_GROWTH))})
            kept.sort(key=lambda item: -item['clearness'])
            del kept[BEST_CROPS:]

    def plates(self) -> list[list[dict]]:
        """The pictures of each plate, clearest first."""
        return [kept for _, kept in sorted(self._best.items())]


def follow_plates(clip: Path, find, min_width: int = SETTINGS.min_width) -> tuple[list[list[dict]], float | None]:
    """The pictures of each plate in a clip, and where the looking stopped early, if it did. No plate is read."""
    import cv2

    import frames

    capture = cv2.VideoCapture(str(clip))
    try:
        if not capture.isOpened():
            raise RuntimeError('the clip could not be opened')
        sampler = PlateSampler(find, float(capture.get(cv2.CAP_PROP_FPS) or 0.0), min_width)
        frames.feed(capture, [sampler])
    finally:
        capture.release()
    if not sampler.looked:
        raise RuntimeError('no picture of the clip could be read')
    return sampler.plates(), sampler.stopped_at


def read_clip(clip: Path, find, reader) -> tuple[list[dict], float | None]:
    """The clearest readings of a clip in order of time, and where the looking stopped early, if it did."""
    followed, stopped_at = follow_plates(clip, find)
    readings = []
    for pictures in followed:
        text = read_plate([p['crop'] for p in pictures], reader)
        if text:
            readings.append(dict(pictures[0], text=text))
    readings.sort(key=lambda r: (-sure_characters(r['text']), -r['clearness']))
    return sorted(readings[:MAX_PLATES], key=lambda r: r['t_seconds']), stopped_at


def write_result(folder: Path, readings: list[dict], stopped_at: float | None) -> None:
    import cv2

    folder.mkdir(parents=True, exist_ok=True)
    plates = []
    for number, reading in enumerate(readings, 1):
        picture = reading['picture']
        height, width = picture.shape[:2]
        if width < PICTURE_WIDTH:
            picture = cv2.resize(picture, (PICTURE_WIDTH, max(1, round(height * PICTURE_WIDTH / width))),
                                 interpolation=cv2.INTER_CUBIC)
        name = f'plate-{number}.jpg'
        done, data = cv2.imencode('.jpg', picture, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not done:
            raise RuntimeError('a picture could not be written')
        (folder / name).write_bytes(data.tobytes())
        plates.append({'text': reading['text'], 't_seconds': reading['t_seconds'], 'picture': name})
    result = {'plates': plates}
    if stopped_at is not None:
        result['checked_seconds'] = stopped_at
    (folder / 'result.json').write_text(json.dumps(result) + '\n', encoding='utf-8')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('clip', type=Path, nargs='?')
    parser.add_argument('--check', action='store_true', help='only start the models')
    parser.add_argument('--models', type=Path, required=True, help='folder with the plate finder and the reader')
    parser.add_argument('--output', type=Path, help='the folder to write to')
    parser.add_argument('--device', choices=('cuda', 'cpu'), default='cuda', help='for the finder')
    parser.add_argument('--cuda-libraries', type=Path, help="folder with CUDA 13's libraries, if they are not on PATH")
    args = parser.parse_args(argv)
    if not args.check:
        if not args.clip or not args.output:
            parser.error('a clip and --output are needed')
        if not args.clip.is_file():
            parser.error('the clip does not exist')
        if args.output.exists() and not args.output.is_dir():
            parser.error('--output must be a folder')
    try:
        finder = blur_areas.Finder(args.models, args.device, args.cuda_libraries, faces=False)
        reader = Reader(args.models)
        if args.check:
            return 0
        readings, stopped_at = read_clip(args.clip, finder.plates, reader)
        write_result(args.output, readings, stopped_at)
    except blur_areas.NotInstalled as error:
        print(f'Error: {error}', file=sys.stderr)
        return blur_areas.EXIT_NOT_INSTALLED
    except Exception as error:  # noqa: BLE001  (its text could hold a reading, so only the type is named)
        print(f'Error: the plates could not be read ({type(error).__name__})', file=sys.stderr)
        return 1
    print(f'{len(readings)} readings written')
    return 0


if __name__ == '__main__':
    sys.exit(main())
