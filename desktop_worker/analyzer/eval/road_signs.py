"""Measure how well signs.py reads road signs, and how often the state is right.

Three steps:

    python eval/road_signs.py build-list   # GeoNames towns + Census roads -> places.json.gz
    python eval/road_signs.py measure      # reads every clip once, cached
    python eval/road_signs.py score        # states given and right; signs right, wrong, missed

Everything lives in one folder outside the repo (default ~/datasets/signs), and
the results printed here are numbers only: no clip, place or plate is named.

    sources/US.zip            download.geonames.org/export/dump/US.zip (CC BY 4.0)
    sources/roads/*.zip       TIGER/Line PRISECROADS, one zip per state (US Census Bureau)
    clips.csv                 file, start, seconds, states, set
    signs.csv                 file, start, t_seconds, routes, towns   (what a person can read)

`states` holds the true state, or both when the clip crosses a border, joined
with "+"; it is empty for a drive outside the US. It is written before the
reader sees the clip. `set` is "tune" for the clips the rule was settled on,
"score" for the clips of round 1 and "round2" for those of round 2; the last two
count towards the bar.

`signs.csv` is the hand-made list: one row per physical sign with at least one
route number or town on it, written before `measure` is run on those clips. A
clip needs no list to count for the state. The signs read right, wrong and
missed are counted only for clips with a list: every "score" clip has one (it
may be empty), and any other clip has one when it has rows.
"""

from __future__ import annotations

import argparse
import csv
import glob
import gzip
import hashlib
import json
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import signs  # noqa: E402  (the analyzer folder is on the path above)

DEFAULT_DATA = Path.home() / 'datasets' / 'signs'
MIN_POPULATION = 200
TOWN_CODES = {'PPL', 'PPLA', 'PPLA2', 'PPLA3', 'PPLA4', 'PPLC', 'PPLL'}
ROUTE_CELL = 5                # points per degree kept along a route, about 20 km apart
STATE_BY_FIPS = dict(zip(
    '01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 '
    '35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split(),
    'AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ '
    'NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split()))
ROUTE_KINDS = {'I', 'U', 'S'}
ROUTE_NUMBER = re.compile(r'(?<!\d)(\d{1,3})(?!\d)')
MATCH_SECONDS = 12.0          # a sign is read from this long before its row's time...
MATCH_AFTER_SECONDS = 4.0     # ...to this long after it

COUNTED_SETS = ('score', 'round2')
BAR = 0.9
BAR_MIN_GIVEN = 10
BAR_MIN_STATES = 4


# --- The place list ---------------------------------------------------------

def towns_from(lines) -> tuple[dict[str, list], dict[str, str]]:
    """From GeoNames' tab-separated rows: squashed name -> [[state, lat, lon]], and -> its usual spelling."""
    towns, spellings = defaultdict(list), defaultdict(Counter)
    for line in lines:
        row = line.rstrip('\n').split('\t')
        if len(row) < 15 or row[6] != 'P' or row[7] not in TOWN_CODES or int(row[14] or 0) < MIN_POPULATION:
            continue
        name = row[2] or row[1]
        key = signs.squash(name)
        if len(key) >= 4 and row[10] in signs.STATE_CODES:
            towns[key].append([row[10], round(float(row[4]), 2), round(float(row[5]), 2)])
            spellings[key][name] += 1
    return dict(towns), {key: min(found, key=lambda name: (-found[name], name)) for key, found in spellings.items()}


def route_key(kind: str, name: str) -> str | None:
    number = ROUTE_NUMBER.search(name) if kind in ROUTE_KINDS else None
    return f'{kind}{int(number[1])}' if number and not name.startswith('Old ') else None


def build_list(data: Path) -> None:
    import shapefile

    with zipfile.ZipFile(data / 'sources' / 'US.zip') as archive, archive.open('US.txt') as rows:
        towns, names = towns_from(line.decode('utf-8') for line in rows)
    routes = defaultdict(lambda: defaultdict(set))
    for path in sorted(glob.glob(str(data / 'sources' / 'roads' / '*.zip'))):
        state = STATE_BY_FIPS.get(Path(path).name.split('_')[2])
        if state is None:
            continue
        with shapefile.Reader(path) as reader:
            for item in reader.iterShapeRecords():
                key = route_key(item.record['RTTYP'], item.record['FULLNAME'] or '')
                if key:
                    routes[key][state].update((round(lat * ROUTE_CELL) / ROUTE_CELL, round(lon * ROUTE_CELL) / ROUTE_CELL)
                                              for lon, lat in item.shape.points)
    result = {'places': towns, 'names': names, 'routes': {k: {s: sorted(p) for s, p in v.items()} for k, v in routes.items()}}
    # The analysis reads its own copy, sign_places.json.gz in the analyzer folder.
    target = data / 'places.json.gz'
    with gzip.open(target, 'wt', encoding='utf-8') as file:
        json.dump(result, file, separators=(',', ':'), sort_keys=True)
    print(f'{len(towns)} town names, {len(routes)} routes, {target.stat().st_size / 1e6:.1f} MB')


# --- Clips and hand-made rows -----------------------------------------------

def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding='utf-8-sig', newline='') as file:
        return list(csv.DictReader(file))


def clip_key(row: dict) -> tuple[str, float]:
    return row['file'], float(row['start'] or 0)


def cache_file(data: Path, row: dict) -> Path:
    name = hashlib.sha256(f"{row['file']}|{float(row['start'] or 0)}|{row['seconds']}".encode()).hexdigest()[:16]
    return data / 'measured' / f'{name}.json'


def named_on(row: dict) -> set[str]:
    """The keys of one hand-made row: routes like "I70" or "?70", towns as written."""
    routes = {part.strip().upper().replace('-', '').replace(' ', '') for part in (row['routes'] or '').split(';')}
    return {r for r in routes if r} | {signs.squash(t) for t in (row['towns'] or '').split(';') if t.strip()}


# --- Measure ----------------------------------------------------------------

def measure(data: Path, only: str | None, part: tuple[int, int], threads: int) -> None:
    import cv2

    import frames

    place_list = signs.load_place_list(data / 'places.json.gz')
    read = signs.load_reader(threads)
    (data / 'measured').mkdir(exist_ok=True)
    rows = [row for row in read_rows(data / 'clips.csv') if only in (None, row['set'])]
    for number, row in enumerate(rows):
        target = cache_file(data, row)
        if target.exists() or number % part[1] != part[0]:
            continue
        capture = cv2.VideoCapture(str(data / 'clips' / row['file']))
        rate = capture.get(cv2.CAP_PROP_FPS) or 30.0
        sampler = signs.SignSampler(read, place_list, rate, int(float(row['seconds']) * rate))
        capture.set(cv2.CAP_PROP_POS_MSEC, float(row['start'] or 0) * 1000)
        started = time.monotonic()
        try:
            frames.feed(capture, [_Until(sampler, int(float(row['seconds']) * rate))])
        finally:
            capture.release()
        target.write_text(json.dumps({'total': sampler.total, 'samples': sampler.samples,
                                      'seconds': round(time.monotonic() - started, 1)}), encoding='utf-8')
        print(f'  clip {number + 1} of {len(rows)}: {sampler.total} samples', flush=True)


class _Until:
    """Stops the pass at the end of a clip that is part of a longer file."""

    def __init__(self, sampler, frame_count: int):
        self._sampler = sampler
        self.last_index = min(sampler.last_index, frame_count)
        self.wants, self.take = sampler.wants, sampler.take


# --- Score ------------------------------------------------------------------

def _same(read: str, written: str) -> bool:
    """A number without its road class matches the same number with one."""
    return read == written or ('?' in (read[0], written[0]) and read[1:] == written[1:])


def score_signs(rows: list[dict], kept: list[dict], samples: list[dict]) -> Counter:
    """right, wrong, missed and stray for one clip.

    A sign is right when something on it was kept, missed when nothing was.
    Kept text that is on no sign near its time is wrong, and counted once.
    """
    keys = {s['key'] for s in kept}
    times = defaultdict(set)
    for sample in samples:
        for sign in sample['signs']:
            # A bare number may have been merged into its named route.
            for key in keys:
                if _same(sign['key'], key):
                    times[key].add(sample['t'])
    counts = Counter()
    explained = set()
    for row in rows:
        at, written = float(row['t_seconds']), named_on(row)
        hits = {key for key in keys if any(_same(key, w) for w in written)
                and any(at - MATCH_SECONDS <= t <= at + MATCH_AFTER_SECONDS for t in times[key])}
        counts['right' if hits else 'missed'] += 1
        explained |= hits
    counts['wrong'] = len(keys - explained)
    return counts


def judge(state: str | None, truth: str) -> str:
    if state is None:
        return 'none'
    return 'right' if state in truth.split('+') else 'wrong'


def meets_bar(right: int, given: int, states: int) -> bool:
    return given >= BAR_MIN_GIVEN and states >= BAR_MIN_STATES and right / given >= BAR


def score(data: Path, which: str | None = None) -> dict:
    place_list = signs.load_place_list(data / 'places.json.gz')
    by_clip = defaultdict(list)
    for row in read_rows(data / 'signs.csv'):
        by_clip[clip_key(row)].append(row)
    wanted = (which,) if which else COUNTED_SETS
    areas, read, clips, listed, states, seconds, missing = Counter(), Counter(), 0, 0, set(), [], 0
    true_states = set()
    for row in read_rows(data / 'clips.csv'):
        if row['set'] not in wanted:
            continue
        path = cache_file(data, row)
        if not path.exists():
            missing += 1
            continue
        record = json.loads(path.read_text(encoding='utf-8'))
        result = signs.summarize(record['samples'], record['total'], place_list)
        clips += 1
        true_states.update(filter(None, row['states'].split('+')))
        seconds.append(record['seconds'])
        verdict = judge(result['state'], row['states'])
        areas[verdict] += 1
        if verdict == 'right':
            states.add(result['state'])
        rows = by_clip.get(clip_key(row), [])
        if rows or row['set'] == 'score':
            listed += 1
            read += score_signs(rows, result['signs'], record['samples'])
    given = areas['right'] + areas['wrong']
    names = ' and '.join(f'"{name}"' for name in wanted)
    print(f'Set {names}: {clips} clips from {len(true_states)} states, {missing} not measured')
    print(f"| clips with a hand-made list | signs a person can read | read right | missed | kept text on no sign |\n"
          f"|---|---|---|---|---|\n| {listed} | {read['right'] + read['missed']} | {read['right']} | "
          f"{read['missed']} | {read['wrong']} |\n")
    print(f"| state given | right | wrong | no state named | true states among the right ones |\n|---|---|---|---|---|\n"
          f"| {given} | {areas['right']} | {areas['wrong']} | {areas['none']} | {len(states)} |\n")
    met = meets_bar(areas['right'], given, len(states))
    print(f"Bar (right in {BAR:.0%} of at least {BAR_MIN_GIVEN} clips, {BAR_MIN_STATES} states): "
          f"{'met' if met else 'missed'}")
    if seconds:
        print(f'Reading time per clip: at most {max(seconds):.0f} s')
    return {'signs': read, 'areas': areas, 'met': met}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('command', choices=('build-list', 'measure', 'score'))
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA)
    parser.add_argument('--set', choices=('tune', *COUNTED_SETS),
                        help='only these clips; score without it takes "score" and "round2"')
    parser.add_argument('--part', default='0/1', help='measure: k/n, to run n processes side by side')
    parser.add_argument('--threads', type=int, default=4)
    args = parser.parse_args(argv)
    if args.command == 'build-list':
        build_list(args.data)
    elif args.command == 'measure':
        k, n = args.part.split('/')
        measure(args.data, args.set, (int(k), int(n)), args.threads)
    else:
        score(args.data, args.set)


if __name__ == '__main__':
    main()
