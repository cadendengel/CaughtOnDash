"""Measure how much of the faces and plates in the open drives blur_areas.py covers.

Four steps, in this order:

    python eval/blur_trial.py pictures   # takes 9 pictures from each drive by a fixed rule
    (mark every face and plate by hand in marks.csv, and the light in pictures.csv)
    python eval/blur_trial.py draw       # draws the marks on the pictures, to check them
    python eval/blur_trial.py measure    # finds the areas in each drive once, cached
    python eval/blur_trial.py score      # covered, missed and wrong blurs; numbers only

The marks come first. `measure` writes down their checksum before the models
run, and both `measure` and `score` refuse marks that changed afterwards.

Everything lives in one folder outside the repo (default ~/datasets/blur), and
what is printed is numbers only: no clip, place, plate or person is named.

    models/                   the two model files (see the README)
    clips.txt                 the drives to use, one path per line, seen from the --drives folder
    pictures.csv              picture, clip, t_seconds, light      ("day" or "night")
    marks.csv                 picture, kind, x1, y1, x2, y2, readable, who

`kind` is "face" or "plate". `readable` is 1 when a person looking at the picture
can read the plate or could recognize the face, else 0: such a mark does not
count as missed, and a blur on it is not wrong. `who` is any name for the person
or vehicle that is the same in every picture of one clip, to count different ones.

The drives belong to the golden set: they measure the settings, and never tune them.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import blur_areas  # noqa: E402  (the analyzer folder is on the path above)

REPO = Path(__file__).resolve().parents[3]
DEFAULT_DATA = Path.home() / 'datasets' / 'blur'
DEFAULT_DRIVES = Path.home() / 'datasets' / 'golden'

PICTURES_PER_CLIP = 9
MIN_PICTURES = 200
COVERED_SHARE = 0.8           # of a mark's box, inside the areas of that moment
BAR = 0.8
MIN_MARKS = 30                # fewer readable marks are too little to judge
KINDS = ('face', 'plate')
LIGHTS = ('day', 'night')
PICTURE_FIELDS = ('picture', 'clip', 't_seconds', 'light')
MARK_FIELDS = ('picture', 'kind', 'x1', 'y1', 'x2', 'y2', 'readable', 'who')


def check_data(data: Path) -> Path:
    """`data` as an absolute path; refused inside the repo, before anything is written."""
    data = Path(data).expanduser().resolve()
    if data.is_relative_to(REPO):
        raise SystemExit('--data must be a folder outside the repo: pictures and marks are never committed')
    return data


def drives(data: Path, folder: Path) -> list[Path]:
    """The clips that clips.txt names. The list stays outside the repo, as the clips do."""
    listed = data / 'clips.txt'
    if not listed.exists():
        raise SystemExit('clips.txt is missing; see the top of this script')
    clips = [folder / line.strip() for line in listed.read_text(encoding='utf-8').splitlines() if line.strip()]
    if not clips or len({clip.stem for clip in clips}) != len(clips) or not all(clip.is_file() for clip in clips):
        raise SystemExit('clips.txt is empty, names a clip twice or names one that is not in the --drives folder')
    return clips


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f'{path.name} is missing; see the top of this script')
    with open(path, encoding='utf-8-sig', newline='') as file:
        return list(csv.DictReader(file))


def write_rows(path: Path, fields, rows) -> None:
    with open(path, 'w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fields)
        writer.writeheader()
        writer.writerows(rows)


# --- Pictures and marks ---------------------------------------------------------

def picture_frames(count: int, fps: float) -> list[int]:
    """Evenly spread frame numbers, each half way between two that blur_areas looks at.

    So the marks also test what is held between two finds.
    """
    step = blur_areas.AreaSampler(None, fps).step
    chosen = []
    for number in range(PICTURES_PER_CLIP):
        near = int((number + 0.5) / PICTURES_PER_CLIP * count)
        chosen.append(min(near // step * step + step // 2, count - 1))
    return chosen


def pictures(data: Path, folder: Path) -> None:
    import cv2

    if (data / 'pictures.csv').exists():
        raise SystemExit('pictures.csv exists; the pictures are taken once')
    (data / 'pictures').mkdir(parents=True, exist_ok=True)
    rows = []
    for clip in drives(data, folder):
        capture = cv2.VideoCapture(str(clip))
        fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
        wanted = picture_frames(int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), fps)
        index = 0
        # Read forward, as blur_areas does, so that a picture's time means the same in both.
        while index <= wanted[-1] and capture.grab():
            if index in wanted:
                name = f'{clip.stem}-{wanted.index(index) + 1}.png'
                if not cv2.imwrite(str(data / 'pictures' / name), capture.retrieve()[1]):
                    raise SystemExit('a picture could not be written')
                rows.append({'picture': name, 'clip': clip.name, 't_seconds': round(index / fps, 3), 'light': ''})
            index += 1
        capture.release()
    write_rows(data / 'pictures.csv', PICTURE_FIELDS, rows)
    print(f'{len(rows)} pictures')


def load_marks(data: Path) -> tuple[list[dict], list[dict]]:
    """The rows of pictures.csv and marks.csv, checked and with numbers as numbers."""
    shown, marks = read_rows(data / 'pictures.csv'), read_rows(data / 'marks.csv')
    names = {row['picture'] for row in shown}
    if len(shown) < MIN_PICTURES:
        raise SystemExit(f'{len(shown)} pictures; at least {MIN_PICTURES} are needed')
    for number, row in enumerate(shown, 2):
        if row['light'] not in LIGHTS:
            raise SystemExit(f'pictures.csv line {number}: light must be day or night')
        row['t_seconds'] = float(row['t_seconds'])
    for number, row in enumerate(marks, 2):
        row['box'] = tuple(float(row[key]) for key in ('x1', 'y1', 'x2', 'y2'))
        x1, y1, x2, y2 = row['box']
        if row['picture'] not in names or row['kind'] not in KINDS or row['readable'] not in ('0', '1') \
                or x2 <= x1 or y2 <= y1:
            raise SystemExit(f'marks.csv line {number} is not a valid mark')
    return shown, marks


def draw(data: Path) -> None:
    import cv2

    shown, marks = load_marks(data)
    (data / 'drawn').mkdir(exist_ok=True)
    for row in shown:
        picture = cv2.imread(str(data / 'pictures' / row['picture']))
        for mark in marks:
            if mark['picture'] == row['picture']:
                x1, y1, x2, y2 = (round(v) for v in mark['box'])
                colour = (0, 0, 255) if mark['kind'] == 'face' else (0, 255, 0)
                cv2.rectangle(picture, (x1 - 2, y1 - 2), (x2 + 2, y2 + 2), colour, 2 if mark['readable'] == '1' else 1)
        cv2.imwrite(str(data / 'drawn' / row['picture']), picture)
    print(f'{len(shown)} pictures drawn; red is a face, green a plate, a thin line one that cannot be read')


# --- Measure --------------------------------------------------------------------

def checksum(data: Path) -> str:
    total = hashlib.sha256()
    for name in ('pictures.csv', 'marks.csv'):
        total.update((data / name).read_bytes())
    return total.hexdigest()


def settings() -> dict:
    names = ('SAMPLES_PER_SECOND', 'FACE_THRESHOLD', 'FACE_MAX_OVERLAP', 'PLATE_THRESHOLD', 'PLATE_MAX_OVERLAP',
             'TILE', 'TILE_OVERLAP', 'PAD', 'LINK_GROWTH')
    return {name: getattr(blur_areas, name) for name in names}


def check_lock(data: Path) -> None:
    """Stop when the marks or the settings are not those of the first `measure`."""
    lock = data / 'lock.json'
    if not lock.exists():
        raise SystemExit('nothing was measured yet')
    if json.loads(lock.read_text(encoding='utf-8')) != {'marks': checksum(data), 'settings': settings()}:
        raise SystemExit('the marks or the settings changed after the models ran; the numbers would not be fair')


def peak_memory_gb() -> float | None:
    """The most private memory this process has had, on Windows; None elsewhere."""
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in (
                'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage',
                'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]

    counters = Counters(cb=ctypes.sizeof(Counters))
    kernel, psapi = ctypes.WinDLL('kernel32'), ctypes.WinDLL('psapi')
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return round(counters.PeakPagefileUsage / 1024 ** 3, 2)


def measure(data: Path, folder: Path, cuda_libraries: Path | None) -> None:
    import cv2

    shown, _ = load_marks(data)
    clips = [clip for clip in drives(data, folder) if clip.name in {row['clip'] for row in shown}]
    if (data / 'lock.json').exists():
        check_lock(data)
    else:
        (data / 'lock.json').write_text(json.dumps({'marks': checksum(data), 'settings': settings()}),
                                        encoding='utf-8')
    (data / 'measured').mkdir(exist_ok=True)
    started = time.monotonic()
    find = blur_areas.Finder(data / 'models', 'cuda', cuda_libraries)
    print(f'models loaded in {time.monotonic() - started:.1f} s', flush=True)
    for number, clip in enumerate(clips, 1):
        target = data / 'measured' / f'{clip.stem}.json'
        if target.exists():
            continue
        capture = cv2.VideoCapture(str(clip))
        length = capture.get(cv2.CAP_PROP_FRAME_COUNT) / (capture.get(cv2.CAP_PROP_FPS) or 30.0)
        capture.release()
        started = time.monotonic()
        result = blur_areas.find_areas(clip, find)
        result.update(seconds=round(time.monotonic() - started, 1), length=round(length, 1),
                      peak_memory_gb=peak_memory_gb())
        target.write_text(json.dumps(result), encoding='utf-8')
        print(f"  clip {number} of {len(clips)}: {result['length']} s of video in {result['seconds']} s, "
              f"peak {result['peak_memory_gb']} GB so far", flush=True)


# --- Score ----------------------------------------------------------------------

def overlap(a, b) -> tuple[float, float, float, float] | None:
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None


def covered_share(box, areas) -> float:
    """The share of `box` that lies inside the areas taken together."""
    parts = [part for part in (overlap(box, area) for area in areas) if part]
    columns = sorted({x for part in parts for x in (part[0], part[2])})
    total = 0.0
    for left, right in zip(columns, columns[1:]):
        spans = sorted((p[1], p[3]) for p in parts if p[0] <= left and p[2] >= right)
        reached = float('-inf')
        for top, bottom in spans:
            total += max(0.0, bottom - max(top, reached)) * (right - left)
            reached = max(reached, bottom)
    return total / ((box[2] - box[0]) * (box[3] - box[1]))


def active(areas: list[dict], kind: str, t: float) -> list:
    """Boxes of the areas of one kind at one moment; an area counts at both of its ends."""
    return [a['box'] for a in areas if a['kind'] == kind and a['start'] - 1e-3 <= t <= a['end'] + 1e-3]


def count_picture(marks: list[dict], areas: list[dict], kind: str, t: float) -> Counter:
    """readable, covered, partly (covered less than enough) and wrong, for one picture and kind."""
    boxes, counts = active(areas, kind, t), Counter()
    of_kind = [mark for mark in marks if mark['kind'] == kind]
    for mark in of_kind:
        if mark['readable'] == '1':
            share = covered_share(mark['box'], boxes)
            counts['readable'] += 1
            counts['covered'] += share >= COVERED_SHARE
            counts['partly'] += 0 < share < COVERED_SHARE
        else:
            counts['unreadable'] += 1
    counts['wrong'] = sum(not any(overlap(box, mark['box']) for mark in of_kind) for box in boxes)
    return counts


def verdict(covered: int, readable: int) -> str:
    if readable < MIN_MARKS:
        return 'too little to judge'
    return 'reached' if covered / readable >= BAR else 'below 80%'


def score(data: Path) -> dict:
    shown, marks = load_marks(data)
    check_lock(data)
    by_picture, found = defaultdict(list), {}
    for mark in marks:
        by_picture[mark['picture']].append(mark)
    for clip in sorted({row['clip'] for row in shown}):
        path = data / 'measured' / f'{Path(clip).stem}.json'
        if not path.exists():
            raise SystemExit('some drives are not measured yet')
        found[clip] = json.loads(path.read_text(encoding='utf-8'))

    totals, who, clips = defaultdict(Counter), defaultdict(set), defaultdict(set)
    for row in shown:
        for kind in KINDS:
            counts = count_picture(by_picture[row['picture']], found[row['clip']]['areas'], kind, row['t_seconds'])
            for light in (row['light'], 'all'):
                totals[kind, light].update(counts, pictures=1)
                clips[kind, light].add(row['clip'])
                who[kind, light].update((row['clip'], m['who']) for m in by_picture[row['picture']]
                                        if m['kind'] == kind and m['readable'] == '1')

    print(f"{len(shown)} pictures from {len(found)} drives, {len(marks)} marks\n")
    print('| kind | light | drives | pictures | readable marks | different people or vehicles | covered | share | '
          'partly covered | not covered at all | wrong blurs | per picture | marks that cannot be read | verdict |')
    print('|' + '---|' * 14)
    result = {}
    for kind in KINDS:
        for light in (*LIGHTS, 'all'):
            c = totals[kind, light]
            result[kind, light] = verdict(c['covered'], c['readable'])
            share = f"{c['covered'] / c['readable']:.0%}" if c['readable'] else '-'
            each = f"{c['wrong'] / c['pictures']:.2f}" if c['pictures'] else '-'
            print(f"| {kind} | {light} | {len(clips[kind, light])} | {c['pictures']} | {c['readable']} | "
                  f"{len(who[kind, light])} | {c['covered']} | {share} | {c['partly']} | "
                  f"{c['readable'] - c['covered'] - c['partly']} | {c['wrong']} | {each} | {c['unreadable']} | "
                  f"{result[kind, light]} |")
    passed = all(result[kind, 'all'] == 'reached' for kind in KINDS)
    print(f"\nBar ({BAR:.0%} of the readable marks of each kind, all light together): "
          f"{'reached' if passed else 'not reached'}")
    seconds, length = [r['seconds'] for r in found.values()], sum(r['length'] for r in found.values())
    print(f"Time: {min(seconds):.0f} to {max(seconds):.0f} s per clip, {sum(seconds) / length * 60:.0f} s per minute "
          f"of video ({length / 60:.1f} minutes in all)")
    print(f"Peak private memory: {max((r['peak_memory_gb'] or 0) for r in found.values())} GB")
    return result


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('command', choices=('pictures', 'draw', 'measure', 'score'))
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA)
    parser.add_argument('--drives', type=Path, default=DEFAULT_DRIVES, help='the folder that clips.txt starts from')
    parser.add_argument('--cuda-libraries', type=Path, help='measure: as for blur_areas.py')
    args = parser.parse_args(argv)
    data = check_data(args.data)
    if args.command == 'pictures':
        pictures(data, args.drives)
    elif args.command == 'draw':
        draw(data)
    elif args.command == 'measure':
        measure(data, args.drives, args.cuda_libraries)
    else:
        score(data)


if __name__ == '__main__':
    main()
