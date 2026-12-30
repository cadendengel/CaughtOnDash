"""Measure how many characters plate_reader.py gets right, on made-up plates and in the open drives.

These steps, in this order:

    python eval/plate_trial.py made-up   # draws made-up plates: one set to choose settings, one to test
    python eval/plate_trial.py tune      # tries settings on the first set (then write them in plate_reader.py)
    python eval/plate_trial.py tracks    # finds the plates in the drives and draws sheets; reads nothing
    (write down by eye what each plate says, in truth.csv)
    python eval/plate_trial.py lock      # freezes the truth, the pictures, the model and the settings
    python eval/plate_trial.py measure   # reads the test set and the drives once
    python eval/plate_trial.py score     # right, wrong and in doubt; numbers only

`measure` refuses to run without the lock, and `measure` and `score` refuse
anything that changed after it. The settings are never chosen on a drive.

Everything lives in one folder outside the repo (default ~/datasets/plates), and
what is printed is numbers only: no clip, place, plate or person is named.

    models/                   the plate finder and the reader (see the README)
    clips.txt                 the drives to use, one path per line, seen from the --drives folder
    truth.csv                 track, plate, vehicle

`track` is the number on the sheet. `plate` is what a person can read: "?" for a
character the eye cannot tell, empty for a plate nobody can read, and "none" for
something that is not a plate. `vehicle` is any name that is the same for every
track of one vehicle, to count different ones.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import blur_areas  # noqa: E402  (the analyzer folder is on the path above)
import plate_reader  # noqa: E402
from blur_trial import check_data, drives, peak_memory_gb, read_rows, write_rows  # noqa: E402

DEFAULT_DATA = Path.home() / 'datasets' / 'plates'
DEFAULT_DRIVES = Path.home() / 'datasets' / 'golden'

BAR = 0.95                    # of the characters shown without "?"
MIN_CHARACTERS = 50           # on the drives; fewer that can be checked are too little to judge
MIN_VEHICLES = 8
MADE_UP_PLATES = 400          # in each set
SEEDS = {'tune': 1587, 'test': 7851}
FONTS = ('arialbd.ttf', 'bahnschrift.ttf', 'consolab.ttf', 'tahomabd.ttf', 'calibrib.ttf', 'verdanab.ttf')

# `tune` takes the settings that show the most right characters while at least
# this share of what they show is right: above the bar, as real plates are harder.
TUNE_TARGET = 0.99
TUNE_WIDTHS = (35, 45, 55, 65)
TUNE_READS = (3, 4, 5)
TUNE_PROBABILITIES = (0.7, 0.8, 0.9, 0.95, 0.98)
TUNE_AGREEMENTS = (0.6, 0.7, 0.8, 0.9, 1.0)

SHEET_ROWS, SHEET_PICTURES, SHEET_CELL = 6, 4, (380, 190)
TRACK_FIELDS = ('track', 'clip', 'pictures')
TRUTH_FIELDS = ('track', 'plate', 'vehicle')
PLATE = re.compile(r'[A-Z0-9?]*|none')


# --- Made-up plates -------------------------------------------------------------

def load_fonts(size: int = 200) -> list:
    from PIL import ImageFont

    found = []
    for name in FONTS:
        try:
            found.append(ImageFont.truetype(name, size))
        except OSError:
            continue
    return found or [ImageFont.load_default(size)]


def draw_text(text: str, font, ink, ground, size):
    """`text` drawn edge to edge, squeezed into `size` (width, height), as an RGB picture."""
    from PIL import Image, ImageDraw

    left, top, right, bottom = font.getbbox(text)
    picture = Image.new('RGB', (right - left, bottom - top), ground)
    ImageDraw.Draw(picture).text((-left, -top), text, font=font, fill=ink)
    return picture.resize(size)


def draw_plate(chance: random.Random, fonts):
    """(text, BGR picture 480 wide on a plain car, its box in that picture)."""
    import numpy as np
    from PIL import Image

    text = ''.join(chance.choice(plate_reader.ALPHABET[:-1]) for _ in range(chance.randint(5, 8)))
    ink, ground = chance.choice((((20, 20, 30), (235, 235, 230)), ((20, 20, 30), (235, 235, 230)),
                                 ((20, 25, 70), (225, 228, 235)), ((15, 15, 15), (235, 200, 60)),
                                 ((235, 235, 235), (25, 30, 60))))
    width, height = 480, round(480 / chance.uniform(2.0, 4.7))
    plate = Image.new('RGB', (width, height), ground)
    left, top, bottom = 24, round(height * 0.14), round(height * 0.86)
    if height > 170:                                            # a tall plate has small print on it
        small = ''.join(chance.choice('ABCDEFGHIKLMNORSTU') for _ in range(9))
        plate.paste(draw_text(small, chance.choice(fonts), ink, ground, (200, round(height * 0.12))),
                    (140, round(height * 0.05)))
        top = round(height * 0.24)
    elif chance.random() < 0.4:                                 # a coloured band on the left
        plate.paste((30, 60, 160), (0, 0, 42, height))
        left = 56
    shown = text
    if chance.random() < 0.5:
        place = chance.randint(2, len(text) - 2)
        shown = text[:place] + chance.choice((' ', '-')) + text[place:]
    room = width - left - 24
    wide = min(room, round(len(shown) * (bottom - top) * chance.uniform(0.5, 0.8)))
    plate.paste(draw_text(shown, chance.choice(fonts), ink, ground, (wide, bottom - top)),
                (left + (room - wide) // 2, top))
    around = round(width * 0.25)
    shade = chance.randint(20, 200)
    car = np.full((height + 2 * around, width + 2 * around, 3), shade, np.uint8)
    car[around:around + height, around:around + width] = np.asarray(plate)[:, :, ::-1]
    return text, car, (around, around, around + width, around + height)


def look(car, box, width: float, slant: float, turn: float, chance: random.Random, noise):
    """One small picture of the plate, as a dashcam at a distance would save it."""
    import cv2
    import numpy as np

    scale = width / (box[2] - box[0])
    x1, y1, x2, y2 = (value * scale for value in box)
    size = (round(car.shape[1] * scale), round(car.shape[0] * scale))
    height = y2 - y1
    corners = np.float32([(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])])
    smaller = 1 - abs(turn)                                     # the far side of a plate seen from the side
    near, far = (1.0, smaller) if turn > 0 else (smaller, 1.0)
    middle, lift = (y1 + y2) / 2, slant * (x2 - x1) / 2
    x2 = x1 + (x2 - x1) * (1 - abs(turn) * 0.8)
    seen = np.float32([(x1, middle - lift - height / 2 * near), (x2, middle + lift - height / 2 * far),
                       (x2, middle + lift + height / 2 * far), (x1, middle - lift + height / 2 * near)])
    soft = cv2.GaussianBlur(car, (0, 0), max(0.1, 0.45 / scale))    # what a lens and small pixels take away
    picture = cv2.warpPerspective(soft, cv2.getPerspectiveTransform(corners, seen), size, flags=cv2.INTER_AREA,
                                  borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    drag = max(1, round(chance.uniform(0, 0.05) * width))       # the car moved while the picture was taken
    kernel = np.zeros((drag, drag), np.float32)
    kernel[drag // 2 if chance.random() < 0.7 else slice(None), :] = 1
    picture = cv2.filter2D(picture, -1, kernel / kernel.sum())
    picture = cv2.GaussianBlur(picture, (0, 0), chance.uniform(0.3, 1.1))
    picture = picture * chance.uniform(0.5, 1.1) + chance.uniform(-10, 25) + noise.normal(0, chance.uniform(1, 9),
                                                                                         picture.shape)
    saved = cv2.imencode('.jpg', np.clip(picture, 0, 255).astype(np.uint8),
                         [cv2.IMWRITE_JPEG_QUALITY, chance.randint(30, 85)])[1]
    picture = cv2.imdecode(saved, cv2.IMREAD_COLOR)
    left, right = seen[:, 0].min(), seen[:, 0].max()
    top, bottom = seen[:, 1].min(), seen[:, 1].max()
    loose = [chance.uniform(-0.03, 0.05) for _ in range(4)]     # the finder's box is not exact
    return plate_reader.cut(picture, (left - loose[0] * width, top - loose[1] * height,
                                      right + loose[2] * width, bottom + loose[3] * height))


def make_plates(seed: int, count: int, fonts):
    """`count` times (text, pictures of that plate over time, clearest first)."""
    import numpy as np

    chance, noise = random.Random(seed), np.random.default_rng(seed)
    for _ in range(count):
        text, car, box = draw_plate(chance, fonts)
        width, slant, turn = chance.uniform(35, 120), chance.uniform(-0.12, 0.12), chance.uniform(-0.3, 0.3)
        yield text, [look(car, box, width * (1 - 0.02 * number), slant + chance.uniform(-0.02, 0.02),
                          turn + chance.uniform(-0.03, 0.03), chance, noise)
                     for number in range(chance.randint(8, plate_reader.BEST_CROPS))]


def save_pictures(folder: Path, pictures) -> None:
    import cv2

    folder.mkdir(parents=True)
    for number, picture in enumerate(pictures, 1):
        if not cv2.imwrite(str(folder / f'{number:02}.png'), picture):
            raise SystemExit('a picture could not be written')


def load_pictures(folder: Path) -> list:
    import cv2

    return [cv2.imread(str(path)) for path in sorted(folder.glob('*.png'))]


def made_up(data: Path) -> None:
    if (data / 'made-up').exists():
        raise SystemExit('the made-up plates exist; they are drawn once')
    fonts = load_fonts()
    for name, seed in SEEDS.items():
        rows = []
        for number, (text, pictures) in enumerate(make_plates(seed, MADE_UP_PLATES, fonts), 1):
            save_pictures(data / 'made-up' / name / str(number), pictures)
            rows.append({'track': number, 'plate': text, 'vehicle': number})
        write_rows(data / 'made-up' / f'{name}.csv', TRUTH_FIELDS, rows)
        print(f'{name}: {len(rows)} plates in {len(fonts)} fonts')


# --- Counting -------------------------------------------------------------------

def compare(reading: str, truth: str, same: str = '') -> Counter:
    """right, wrong, untold and doubt: what became of each character of a reading.

    The two are laid side by side with the fewest changes. A shown character
    that is another one or has no place counts as wrong, and between two ways
    to lay them the one with more wrong characters counts. `untold` are shown
    characters where the eye could not tell. Characters in `same` count as equal
    to the one next to them, in pairs ("O0I1").
    """
    pairs = {same[i + 1]: same[i] for i in range(0, len(same), 2)}
    reading, truth = ([pairs.get(c, c) for c in text] for text in (reading, truth))
    # (changes, -wrong, right, untold) of the best way so far; tuples compare in that order.
    row = [(place, 0, 0, 0) for place in range(len(truth) + 1)]
    for shown in reading:
        extra = (1, 0, 0, 0) if shown == '?' else (1, -1, 0, 0)
        new = [_plus(row[0], extra)]
        for place, real in enumerate(truth):
            if shown == '?':
                step = (0, 0, 0, 0)
            elif real == '?':
                step = (0, 0, 0, 1)
            else:
                step = (0, 0, 1, 0) if shown == real else (1, -1, 0, 0)
            new.append(min(_plus(row[place], step), _plus(row[place + 1], extra), _plus(new[place], (1, 0, 0, 0))))
        row = new
    _, wrong, right, untold = row[-1]
    return Counter(right=right, wrong=-wrong, untold=untold, doubt=reading.count('?'))


def _plus(a, b):
    return tuple(x + y for x, y in zip(a, b))


def tally(readings: dict[str, str], truth: list[dict], same: str = '') -> dict:
    """The numbers of one set. `readings` holds a text, or '' for no reading, for each track."""
    c, vehicles, read_vehicles = Counter(), set(), set()
    for row in truth:
        reading, plate = readings[row['track']], row['plate']
        c['tracks'] += 1
        if plate == 'none':
            c['not a plate'] += 1
            c['read on no plate'] += bool(reading)
            c['wrong'] += plate_reader.sure_characters(reading)
            continue
        if not plate.strip('?'):
            c['unreadable'] += 1
            c['read but unreadable'] += bool(reading)
            c['could not be checked'] += plate_reader.sure_characters(reading)
            continue
        c['readable'] += 1
        read_vehicles.add(row['vehicle'])
        c['whole truth'] += '?' not in plate
        c['characters'] += sum(character != '?' for character in plate)
        if not reading:
            continue
        found = compare(reading, plate, same)
        c.update(found)
        c['read'] += 1
        c['shown plates right'] += not found['wrong']
        c['whole plates right'] += not found['wrong'] and '?' not in reading + plate and len(reading) == len(plate)
        if found['right'] + found['wrong']:
            vehicles.add(row['vehicle'])
    return {**c, 'vehicles': len(vehicles), 'readable vehicles': len(read_vehicles)}


def verdict(numbers: dict, drives_too: bool) -> str:
    right, wrong = numbers.get('right', 0), numbers.get('wrong', 0)
    if drives_too and (right + wrong < MIN_CHARACTERS or numbers['vehicles'] < MIN_VEHICLES):
        return 'too little to judge'
    return 'reached' if right + wrong and right / (right + wrong) >= BAR else 'not reached'


# --- Choosing the settings ------------------------------------------------------

def tune(data: Path) -> None:
    truth = read_rows(data / 'made-up' / 'tune.csv')
    reader = plate_reader.Reader(data / 'models')
    plates = []
    for row in truth:
        crops = load_pictures(data / 'made-up' / 'tune' / row['track'])
        plates.append((row['track'], reader(crops), [crop.shape[1] for crop in crops]))
    results = []
    for values in product(TUNE_WIDTHS, TUNE_READS, TUNE_PROBABILITIES, TUNE_AGREEMENTS):
        settings = plate_reader.Settings(*values)
        numbers = tally({track: plate_reader.settle(reads, widths, settings) for track, reads, widths in plates}, truth)
        right, wrong = numbers.get('right', 0), numbers.get('wrong', 0)
        results.append((right / max(1, right + wrong), right, settings))
    good = [result for result in results if result[0] >= TUNE_TARGET]
    print(f'{len(results)} settings tried on {len(truth)} plates; {len(good)} are at least {TUNE_TARGET:.0%} right')
    for share, right, settings in sorted(good, key=lambda r: -r[1])[:5] or sorted(results, reverse=True)[:5]:
        print(f'  {share:.1%} right, {right} right characters shown: {settings}')


# --- The drives -----------------------------------------------------------------

def tracks(data: Path, folder: Path, cuda_libraries: Path | None) -> None:
    """Runs track_drive() on each drive in a process of its own, as memory adds up over picture sizes."""
    clips = drives(data, folder)
    (data / 'drives').mkdir(exist_ok=True)
    for number, clip in enumerate(clips, 1):
        if not (data / 'drives' / f'{clip.stem}.json').exists():
            command = [sys.executable, str(Path(__file__).resolve()), 'track-drive', '--data', str(data),
                       '--clip', str(clip)]
            if cuda_libraries:
                command += ['--cuda-libraries', str(cuda_libraries)]
            subprocess.run(command, check=True)
            print(f'  drive {number} of {len(clips)} done', flush=True)
    rows = []
    for clip in clips:
        for part in range(1, json.loads((data / 'drives' / f'{clip.stem}.json').read_text())['tracks'] + 1):
            rows.append({'track': len(rows) + 1, 'clip': clip.stem, 'pictures': f'{clip.stem}/{part}'})
    write_rows(data / 'tracks.csv', TRACK_FIELDS, rows)
    draw_sheets(data, rows)
    print(f'{len(rows)} tracks from {len(clips)} drives')


def track_drive(data: Path, clip: Path, cuda_libraries: Path | None) -> None:
    import cv2

    target = data / 'drives' / clip.stem
    if target.exists():
        shutil.rmtree(target)                                   # left behind by a run that was stopped
    capture = cv2.VideoCapture(str(clip))
    length = capture.get(cv2.CAP_PROP_FRAME_COUNT) / (capture.get(cv2.CAP_PROP_FPS) or 30.0)
    capture.release()
    find = blur_areas.Finder(data / 'models', 'cuda', cuda_libraries, faces=False)
    started = time.monotonic()
    followed, _ = plate_reader.follow_plates(clip, find.plates)
    # Fewer pictures can never give a reading.
    enough = [plate for plate in followed if len(plate) >= plate_reader.SETTINGS.min_reads]
    for number, plate in enumerate(enough, 1):
        save_pictures(target / str(number), [picture['crop'] for picture in plate])
    (data / 'drives' / f'{clip.stem}.json').write_text(json.dumps({
        'tracks': len(enough), 'too_few_pictures': len(followed) - len(enough), 'length': round(length, 1),
        'seconds': round(time.monotonic() - started, 1), 'peak_memory_gb': peak_memory_gb(),
        'settings': plate_reader.SETTINGS._asdict()}), encoding='utf-8')


def draw_sheets(data: Path, rows: list[dict]) -> None:
    import cv2
    import numpy as np

    sheets = data / 'sheets'
    if sheets.exists():
        shutil.rmtree(sheets)
    sheets.mkdir()
    wide, tall = SHEET_CELL
    for page, start in enumerate(range(0, len(rows), SHEET_ROWS), 1):
        sheet = np.zeros((SHEET_ROWS * tall, 70 + SHEET_PICTURES * wide, 3), np.uint8)
        for line, row in enumerate(rows[start:start + SHEET_ROWS]):
            cv2.putText(sheet, str(row['track']), (4, line * tall + 100), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                        (255, 255, 255), 2)
            for column, crop in enumerate(load_pictures(data / 'drives' / row['pictures'])[:SHEET_PICTURES]):
                scale = min((wide - 8) / crop.shape[1], (tall - 8) / crop.shape[0])
                large = cv2.resize(crop, (max(1, round(crop.shape[1] * scale)), max(1, round(crop.shape[0] * scale))),
                                   interpolation=cv2.INTER_CUBIC)
                y, x = line * tall + 4, 70 + column * wide + 4
                sheet[y:y + large.shape[0], x:x + large.shape[1]] = large
        cv2.imwrite(str(sheets / f'{page:03}.png'), sheet)


# --- Lock, measure and score ----------------------------------------------------

def load_truth(data: Path) -> list[dict]:
    rows = read_rows(data / 'truth.csv')
    if [row['track'] for row in rows] != [row['track'] for row in read_rows(data / 'tracks.csv')]:
        raise SystemExit('truth.csv must have one row for each track of tracks.csv, in the same order')
    for number, row in enumerate(rows, 2):
        if not PLATE.fullmatch(row['plate']) or (row['plate'].strip('?') and row['plate'] != 'none'
                                                 and not row['vehicle']):
            raise SystemExit(f'truth.csv line {number} is not valid')
    return rows


def state(data: Path) -> dict:
    """What must stay the same from the lock on."""
    total = hashlib.sha256()
    files = [data / 'truth.csv', data / 'tracks.csv', data / 'made-up' / 'test.csv',
             data / 'models' / plate_reader.READER_MODEL,
             *sorted((data / 'made-up' / 'test').rglob('*.png')), *sorted((data / 'drives').rglob('*.png'))]
    for path in files:
        total.update(hashlib.sha256(path.read_bytes()).digest())
    return {'files': total.hexdigest(), 'settings': plate_reader.SETTINGS._asdict(),
            'rules': [plate_reader.BEST_CROPS, plate_reader.MIN_SURE, plate_reader.EDGE, BAR, MIN_CHARACTERS,
                      MIN_VEHICLES]}


def lock(data: Path) -> None:
    if (data / 'lock.json').exists():
        raise SystemExit('the trial is locked already')
    load_truth(data)
    now = state(data)
    for path in (data / 'drives').glob('*.json'):
        if json.loads(path.read_text(encoding='utf-8'))['settings'] != now['settings']:
            raise SystemExit('the settings changed after the plates were followed; run `tracks` again')
    (data / 'lock.json').write_text(json.dumps(now), encoding='utf-8')
    print('locked')


def check_lock(data: Path) -> None:
    path = data / 'lock.json'
    if not path.exists():
        raise SystemExit('the trial is not locked yet: write truth.csv, then run `lock`')
    if json.loads(path.read_text(encoding='utf-8')) != state(data):
        raise SystemExit('the truth, a picture, the model or a setting changed after the lock')


def measure(data: Path) -> None:
    check_lock(data)
    if (data / 'readings.json').exists():
        raise SystemExit('the plates were read already; they are read once')
    reader = plate_reader.Reader(data / 'models')
    readings, started = {}, time.monotonic()
    for name, rows, folder in (
            ('test', [(row['track'], row['track']) for row in read_rows(data / 'made-up' / 'test.csv')],
             data / 'made-up' / 'test'),
            ('drives', [(row['track'], row['pictures']) for row in read_rows(data / 'tracks.csv')], data / 'drives')):
        readings[name] = {track: plate_reader.read_plate(load_pictures(folder / place), reader)
                          for track, place in rows}
    readings['seconds'] = round(time.monotonic() - started, 1)
    (data / 'readings.json').write_text(json.dumps(readings), encoding='utf-8')
    print(f"{len(readings['test'])} made-up plates and {len(readings['drives'])} tracks read "
          f"in {readings['seconds']} s")


def share(part: int, whole: int) -> str:
    return f'{part} of {whole} ({part / whole:.1%})' if whole else '-'


def score(data: Path) -> dict:
    truths = {'drives': load_truth(data), 'test': read_rows(data / 'made-up' / 'test.csv')}
    check_lock(data)
    if not (data / 'readings.json').exists():
        raise SystemExit('nothing was measured yet')
    readings = json.loads((data / 'readings.json').read_text(encoding='utf-8'))
    results, table = {}, []
    for name, truth in truths.items():
        n = Counter(tally(readings[name], truth))
        alike = Counter(tally(readings[name], truth, 'O0I1'))
        shown = n['right'] + n['wrong']
        results[name] = verdict(n, name == 'drives')
        table.append((
            ('shown characters that are right', share(n['right'], shown)),
            ('the same, with O as 0 and I as 1', share(alike['right'], alike['right'] + alike['wrong'])),
            ('characters in doubt ("?") in the readings', share(n['doubt'], shown + n['untold'] + n['doubt'])),
            ('readable characters that are shown and right', share(n['right'], n['characters'])),
            ('readings with nothing wrong in them', share(n['shown plates right'], n['read'])),
            ('whole plates read without "?" and right', share(n['whole plates right'], n['whole truth'])),
            ('readable plates that got a reading', share(n['read'], n['readable'])),
            ('different vehicles with a reading that can be checked', n['vehicles']),
            ('shown characters where the eye could not tell', n['untold']),
            ('readings of plates nobody can read (could not be checked)',
             share(n['read but unreadable'], n['unreadable'])),
            ('readings of something that is not a plate', share(n['read on no plate'], n['not a plate'])),
            ('verdict', results[name])))
    print('| | open drives | made-up plates |\n|---|---|---|')
    for (label, on_drives), (_, on_test) in zip(*table):
        print(f'| {label} | {on_drives} | {on_test} |')
    print(f"\nBar ({BAR:.0%} of the shown characters, on each of the two): "
          f"{'reached' if set(results.values()) == {'reached'} else 'not reached'}")
    runs = [json.loads(path.read_text(encoding='utf-8')) for path in (data / 'drives').glob('*.json')]
    print(f"Finding: {sum(r['seconds'] for r in runs) / sum(r['length'] for r in runs) * 60:.0f} s per minute of "
          f"video, at most {max(r['peak_memory_gb'] or 0 for r in runs)} GB of private memory")
    print(f"Reading everything: {readings['seconds']} s. Tracks with too few pictures to read: "
          f"{sum(r['too_few_pictures'] for r in runs)}")
    return results


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('command', choices=('made-up', 'tune', 'tracks', 'track-drive', 'lock', 'measure', 'score'))
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA)
    parser.add_argument('--drives', type=Path, default=DEFAULT_DRIVES, help='the folder that clips.txt starts from')
    parser.add_argument('--clip', type=Path, help='track-drive: the drive; `tracks` runs this by itself')
    parser.add_argument('--cuda-libraries', type=Path, help='tracks: as for plate_reader.py')
    args = parser.parse_args(argv)
    data = check_data(args.data)
    if args.command == 'tracks':
        tracks(data, args.drives, args.cuda_libraries)
    elif args.command == 'track-drive':
        track_drive(data, args.clip, args.cuda_libraries)
    else:
        {'made-up': made_up, 'tune': tune, 'lock': lock, 'measure': measure, 'score': score}[args.command](data)


if __name__ == '__main__':
    main()
