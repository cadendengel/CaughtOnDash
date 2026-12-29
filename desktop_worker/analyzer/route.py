"""The route, time, speed and shocks a camera stored inside the video file.

Many dashcams write these next to the picture, in a form of their own. ExifTool
knows those forms and is called as a program, like ffprobe. The nearest towns
come from the list that ships with it, so nothing is sent anywhere.

This is where the uploader drove: it is reported under `private` only, and the
log gets counts and states, never a position or a town. Nothing here can fail a
job: read() always returns a record with a status.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import statistics
import subprocess
import time
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

READ_TIMEOUT_SECONDS = 40
STEP_TIMEOUT_SECONDS = 50     # reading and all town lookups together
MAX_POINTS = 600
CLOCK_SLACK_SECONDS = 3.0     # how far a time in the clip taken from the clock may be off
MAX_PLACES = 5                # start, end and up to three between them

SHOCK_G = 1.0
SHOCK_SPACING_SECONDS = 2.0
SHOCK_WINDOW_SECONDS = 3.0
SHOCK_STEP_SECONDS = 0.5      # how often the surrounding median is taken again
MAX_SHOCKS = 10

WANTED = ('-GPS*', '-SampleTime', '-SampleDuration', '-Accelerometer', '-Duration', '-Warning', '-Error')

# ExifTool's own words. The first is what it says for the Akaso V1 and Redtiger
# F7N, whose positions are scrambled in a way nobody has worked out; the second
# means it had to guess north/south and east/west.
UNSURE_WARNINGS = ('encryption is not yet known', 'GPSQuadrant')
LOCKED_WARNINGS = ('Unknown encryption', "Can't yet decrypt", 'deciphering', 'determine cipher')

# Samples are Doc1, Doc2...; Doc1-1 is one of many readings inside Doc1.
TOP_GROUP = re.compile(r'^Doc(\d+):(\w+)$')
GPS_TIME = re.compile(r'^(\d{4}):(\d\d):(\d\d) (\d\d:\d\d:\d\d)(?:\.(\d+))?')


def find_exiftool() -> str | None:
    configured = os.environ.get('EXIFTOOL_PATH')
    if configured and os.path.isfile(configured):
        return configured
    found = shutil.which('exiftool')
    if found:
        return found
    bundled = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'exiftool', 'exiftool.exe')
    return bundled if os.path.isfile(bundled) else None


def _run(executable: str, arguments: list[str], timeout: float, path: str | None = None):
    # The empty config must come first: ExifTool otherwise runs a Perl file it
    # finds in the home folder. The path goes in on stdin as UTF-8, because on
    # Windows the command line loses letters outside the system's code page.
    command = [executable, '-config', '', *arguments]
    if path is not None:
        command += ['-charset', 'filename=utf8', '-@', '-']
    return subprocess.run(command, input=(path or '').encode('utf-8'), capture_output=True,
                          timeout=timeout, check=False)


def run_exiftool(executable: str, path: str, timeout: float = READ_TIMEOUT_SECONDS) -> dict:
    """ExifTool's tags for the file, keyed 'Doc1:GPSLatitude' and so on."""
    path = os.path.abspath(path)
    if '\n' in path or '\r' in path:   # each line on stdin is an argument
        raise ValueError('unusable file name')
    # -ee3 reads the whole file for samples no track points to; -b keeps long
    # shock lists, which come back as "(Binary data ...)" without it.
    completed = _run(executable, ['-q', '-q', '-ee3', '-n', '-b', '-j', '-G3', '-a', *WANTED],
                     timeout, path)
    tags = json.loads(completed.stdout.decode('utf-8', 'replace') or '[{}]')[0]
    failed = completed.returncode != 0 or any(key.endswith(':Error') for key in tags)
    if failed and not any(TOP_GROUP.match(key) for key in tags):
        raise RuntimeError(f'ExifTool exited {completed.returncode}')
    return tags


def nearest_town(executable: str, lat: float, lon: float, timeout: float) -> dict | None:
    # Without PPLX, its code for a part of a town: a campus is not a town.
    completed = _run(executable, ['-api', f'geolocation={lat:.7f},{lon:.7f}',
                                  '-api', 'GeolocFeature=-PPLX', '-n', '-j'], timeout)
    found = json.loads(completed.stdout.decode('utf-8', 'replace') or '[{}]')[0]
    if not found.get('GeolocationCity'):
        return None
    return {'town': str(found['GeolocationCity']),
            'region': str(found.get('GeolocationRegion') or '') or None,
            'country': str(found.get('GeolocationCountry') or '') or None,
            'distance_km': _number(found.get('GeolocationDistance'))}


# --- Reading ExifTool's output ----------------------------------------------

def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _gps_time(value) -> datetime | None:
    match = GPS_TIME.match(str(value or ''))
    if not match:
        return None
    year, month, day, clock, fraction = match.groups()
    try:
        return datetime.fromisoformat(f'{year}-{month}-{day}T{clock}.{(fraction or "0")[:6]:0<6}')
    except ValueError:
        return None


def _speed_kmh(sample: dict) -> float | None:
    speed = _number(sample.get('GPSSpeed'))
    if speed is None or speed < 0:
        return None
    return round(speed * {'M': 1.609344, 'N': 1.852}.get(str(sample.get('GPSSpeedRef')), 1.0), 2)


def _position(sample: dict, unsure: bool) -> tuple[float | None, float | None] | None:
    """(lat, lon), or None for a sample without a fix."""
    lat, lon = _number(sample.get('GPSLatitude')), _number(sample.get('GPSLongitude'))
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    if _number(sample.get('GPSMeasureMode')) in (0, 1) or sample.get('GPSStatus') == 'V':
        return None
    if abs(lat) > 90 or abs(lon) > 180:
        # A scrambled position: its time and speed are still good.
        return (None, None) if unsure else None
    return round(lat, 7), round(lon, 7)


def _set_times(samples: list[dict], clocks: list[datetime], duration: float | None) -> str | None:
    """Give each sample its `t` in seconds; returns what that is based on.

    Samples found by scanning have no place in the clip, only the camera's
    clock. The same goes for many readings packed in one sample, which all
    carry that sample's time. ExifTool may list nothing for the time before the
    first fix, so the clock gives a time in the clip only when it runs for as
    long as the clip does ('near_clip'). Otherwise ('clock') `t` is good for
    order and spacing only, and must not be shown as a time in the clip.

    `clocks` are all clock readings in the file's order, with or without a fix.
    """
    clip = {int(s['clip_t']) for s in samples if s['clip_t'] is not None}
    clock = {s['at'].replace(microsecond=0) for s in samples if s['at']}
    if clip and len(clip) * 2 >= len(clock):
        for sample in samples:
            sample['t'] = sample['clip_t']
        return 'clip'
    first = min(clocks, default=None)
    for sample in samples:
        sample['t'] = (sample['at'] - first).total_seconds() if sample['at'] else None
    if not clock:
        return None
    span = (max(clocks) - first).total_seconds()
    # A clock that steps back was set during the clip, so its span says nothing.
    steady = all(a <= b for a, b in zip(clocks, clocks[1:]))
    if steady and duration and abs(duration - span) <= CLOCK_SLACK_SECONDS:
        return 'near_clip'
    return 'clock'


def _thin(points: list[dict]) -> list[dict]:
    """One point per second, then evenly down to MAX_POINTS with both ends."""
    seen, kept = set(), []
    for point in points:
        second = None if point['t_seconds'] is None else int(point['t_seconds'])
        if second is None or second not in seen:
            seen.add(second)
            kept.append(point)
    if len(kept) <= MAX_POINTS:
        return kept
    step = (len(kept) - 1) / (MAX_POINTS - 1)
    return [kept[round(i * step)] for i in range(MAX_POINTS)]


def parse(tags: dict) -> dict:
    """The record for one file from ExifTool's tags, without town names. Pure."""
    groups: dict[int, dict] = {}
    for key, value in tags.items():
        match = TOP_GROUP.match(key)
        if match:
            groups.setdefault(int(match.group(1)), {})[match.group(2)] = value
    warnings = ' | '.join(str(value) for key, value in tags.items() if key.split(':')[-1] == 'Warning')
    unsure = any(text in warnings for text in UNSURE_WARNINGS)

    samples, clocks = [], []
    for number in sorted(groups):
        group = groups[number]
        position, vectors = _position(group, unsure), _vectors(group.get('Accelerometer'))
        at = _gps_time(group.get('GPSDateTime'))
        if at:
            clocks.append(at)
        if position or vectors:
            samples.append({'position': position, 'vectors': vectors, 'group': group,
                            'at': at,
                            'clip_t': _number(group.get('SampleTime'))})
    basis = _set_times(samples, clocks, _number(tags.get('Main:Duration')))
    if basis:
        samples = sorted((s for s in samples if s['t'] is not None), key=lambda s: s['t'])

    points = _thin([{
        't_seconds': None if s['t'] is None else round(s['t'], 2),
        'at': s['at'].isoformat(timespec='seconds') if s['at'] else None,
        'lat': s['position'][0], 'lon': s['position'][1],
        'speed_kmh': _speed_kmh(s['group']),
    } for s in samples if s['position']])
    shocks = find_shocks(samples) if basis else []
    if basis == 'clock':
        for entry in points + shocks:
            entry['t_seconds'] = None
    speeds = [p['speed_kmh'] for p in points if p['speed_kmh'] is not None]
    if points:
        status = 'found'
    else:
        status = 'locked' if any(text in warnings for text in LOCKED_WARNINGS) else 'none'
    return {
        'status': status,
        'unsure': unsure,
        'started_at': points[0]['at'] if points else None,
        'ended_at': points[-1]['at'] if points else None,
        'time_basis': basis,
        'points': points,
        'places': [],
        'shocks': shocks,
        # From the kept points, so it can be checked against the list.
        'max_speed_kmh': max(speeds) if speeds else None,
    }


# --- Shocks -----------------------------------------------------------------

def _vectors(value) -> list[tuple[float, float, float]]:
    numbers = [_number(part) for part in str(value if value is not None else '').split()]
    if len(numbers) == 4:
        numbers = numbers[:3]
    if not numbers or len(numbers) % 3 or None in numbers:
        return []
    return list(zip(numbers[::3], numbers[1::3], numbers[2::3]))


def find_shocks(samples: list[dict]) -> list[dict]:
    """The strongest jolts, in g, each measured against the seconds around it.

    Against the whole clip's median, turning the camera reads as a shock. Units
    differ by camera, so 1 g is the clip's median reading: gravity.
    """
    times, vectors, clock = [], [], []
    for sample in samples:
        duration = _number(sample['group'].get('SampleDuration')) or 1.0
        count = len(sample['vectors'])
        for i, vector in enumerate(sample['vectors']):
            times.append(sample['t'] + duration * i / count)
            vectors.append(vector)
            clock.append(sample['at'] and sample['at'] + timedelta(seconds=duration * i / count))
    if len(vectors) < 3:
        return []
    order = sorted(range(len(times)), key=times.__getitem__)
    times, vectors, clock = ([values[i] for i in order] for values in (times, vectors, clock))
    gravity = statistics.median(math.hypot(*v) for v in vectors)
    if gravity <= 0:
        return []

    readings, rests = [], []
    start = 0
    while start < len(times):
        # Every reading in this half second shares one median of the 3 s around it.
        middle = (math.floor(times[start] / SHOCK_STEP_SECONDS) + 0.5) * SHOCK_STEP_SECONDS
        end = max(start + 1, bisect_left(times, middle + SHOCK_STEP_SECONDS / 2, start))
        first = bisect_left(times, middle - SHOCK_WINDOW_SECONDS / 2)
        last = bisect_right(times, middle + SHOCK_WINDOW_SECONDS / 2)
        rest = tuple(statistics.median(axis) for axis in zip(*vectors[first:last]))
        # Four more on each side: at one reading a second, three say nothing.
        wider = vectors[max(0, first - 4):last + 4]
        rests.append(math.hypot(*(sum(axis) / len(wider) for axis in zip(*wider))) / gravity)
        readings += [(math.dist(vectors[i], rest) / gravity, times[i], i) for i in range(start, end)]
        start = end
    if statistics.median(rests) < 0.5:
        return []   # no steady pull: this camera leaves gravity out, so there is no scale

    shocks: list[tuple[float, float, int]] = []
    for g, t, i in sorted((r for r in readings if r[0] >= SHOCK_G), reverse=True):
        if all(abs(t - other) >= SHOCK_SPACING_SECONDS for _, other, _ in shocks):
            shocks.append((g, t, i))
            if len(shocks) == MAX_SHOCKS:
                break
    return [{'t_seconds': round(t, 2), 'at': clock[i].isoformat(timespec='seconds') if clock[i] else None,
             'g': round(g, 1)} for g, t, i in sorted(shocks, key=lambda s: s[1])]


# --- Towns ------------------------------------------------------------------

def find_places(executable: str, points: list[dict], deadline: float) -> list[dict]:
    """The nearest town at the start, the end and up to three points between."""
    points = [p for p in points if p['lat'] is not None]
    if not points:
        return []
    wanted = min(MAX_PLACES, len(points))
    chosen = [points[round(i * (len(points) - 1) / max(1, wanted - 1))] for i in range(wanted)]
    places: list[dict] = []
    for point in chosen:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        town = nearest_town(executable, point['lat'], point['lon'], left)
        if town and not (places and all(places[-1][k] == town[k] for k in ('town', 'region', 'country'))):
            places.append({'t_seconds': point['t_seconds'], 'at': point['at'], **town})
    return places


def _unavailable(reason: str) -> dict:
    return {'status': 'unavailable', 'reason': reason}


def read(path: str, log=lambda message: None) -> dict:
    deadline = time.monotonic() + STEP_TIMEOUT_SECONDS
    try:
        executable = find_exiftool()
        if executable is None:
            return _unavailable('ExifTool is not installed on this worker')
        record = parse(run_exiftool(executable, path))
    except subprocess.TimeoutExpired:
        log('Stored route skipped: ExifTool took too long')
        return _unavailable('reading the file took too long')
    except Exception as exc:  # its text can quote the file, so only the kind is logged
        log(f'Stored route skipped: {type(exc).__name__}')
        return _unavailable('ExifTool could not read the file')
    try:
        record['places'] = find_places(executable, record['points'], deadline)
    except Exception as exc:  # the route is still good without town names
        log(f'Town names skipped: {type(exc).__name__}')
    log(f"Stored route: {record['status']}, {len(record['points'])} points, {len(record['shocks'])} shocks")
    return record
