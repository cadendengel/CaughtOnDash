"""Read route numbers and town names from road signs, and the state they point to.

analyze.py calls this for a file that holds no route. The result shows where the
uploader drove: it goes into the private result only, and the log gets counts,
never a town, a route or a state. How often the state is right was measured with
the constants and the rule below (eval/road_signs.py): measure again before
changing them.

RapidOCR reads the text on this PC. It reads everything it sees, license plates
and shop fronts included, so whatever is not a route number or the name of a
town in the place list is dropped at once, before anything is kept or written.

The place list, sign_places.json.gz, is built by `eval/road_signs.py build-list`
from GeoNames (towns, CC BY 4.0) and the US Census Bureau's TIGER/Line roads
(which route runs where).
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import time
from collections import defaultdict

SAMPLE_SECONDS = 1.0
MAX_SAMPLES = 300
MIN_CONFIDENCE = 0.8
BOTTOM_BAND = 0.08            # the camera's own text line
STATIC_SHARE = 0.5            # text in one spot this often is printed by the camera
STATIC_MIN_SAMPLES = 8
STATIC_GRID = 0.04            # share of the frame that counts as one spot

MIN_SIGHTINGS = 2             # samples a name or route must be read in
PLACE_REACH_KM = 80.0         # towns on signs of one drive lie this close together
ROUTE_REACH_KM = 25.0
ROUTE_WEIGHT = 0.5
MIN_PLACES = 2
MIN_ROUTES_WITH_ONE_PLACE = 2
MIN_LEAD = 1.0                # one more town than the next state

PLACE_LIST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sign_places.json.gz')
BUDGET_SECONDS = 120.0        # loading the reader and reading, not the steps that share the pass
MAX_STORED_SIGNS = 30
READER_THREADS = 8

DIRECTIONS = {'NORTH', 'SOUTH', 'EAST', 'WEST'}
# Words that stand beside a town on a sign and say nothing about which one.
SIGN_WORDS = DIRECTIONS | {
    'EXIT', 'EXITS', 'MILE', 'MILES', 'MI', 'KM', 'TO', 'VIA', 'JCT', 'NEXT', 'RIGHT', 'LEFT',
    'LANE', 'LANES', 'ONLY', 'CITY', 'LIMIT', 'LIMITS', 'DOWNTOWN', 'POP', 'ELEV', 'BUSINESS',
}
# Ends of a road's name: a number beside one is that road's route number.
ROAD_WORDS = {'RD', 'ROAD', 'AVE', 'AVENUE', 'BLVD', 'PKWY', 'PIKE', 'HWY', 'HIGHWAY', 'DR', 'FREEWAY', 'FWY'}
# Towns whose names are ordinary sign, shop or truck words.
NOT_TOWNS = {
    'CENTER', 'CENTRAL', 'UNION', 'BRIDGE', 'PARK', 'PLAZA', 'ENTERPRISE', 'MOBILE', 'ORANGE',
    'LIBERTY', 'CROSSING', 'MARKET', 'SHELL', 'STAR', 'PENSKE', 'ADVANCE', 'HOSPITAL', 'AIRPORT',
    'UNIVERSITY', 'COLLEGE', 'VISTA', 'EAGLE', 'MARATHON', 'SUNOCO', 'LODGE', 'INDUSTRY',
    'COMMERCE', 'SPEED', 'RAMP', 'EXPRESS', 'NATIONAL', 'VICTORY', 'PEARL', 'SUMMIT', 'POINT',
    'FRONT', 'GRAND', 'PIONEER', 'STERLING', 'GEORGIA', 'VIRGINIA', 'MARYLAND', 'CALIFORNIA',
    'NEVADA', 'ILLINOIS', 'INDIANA', 'DELAWARE', 'WYOMING', 'OREGON', 'TEXAS', 'FLORIDA',
    'MISSOURI', 'OHIO', 'IOWA', 'KANSAS', 'MICHIGAN', 'TENNESSEE', 'COLORADO', 'MONTANA',
    'NEBRASKA', 'LOUISIANA', 'ALABAMA', 'ARIZONA', 'NEWYORK', 'WASHINGTON', 'SOUTH', 'NORTH',
    'ORCHARD', 'TRUCK', 'TRAIL', 'VALLEY', 'SCHOOL', 'MERGE', 'STATION', 'BYPASS', 'DOLLARGENERAL', 'WALGREENS', 'MAIN', 'BROADWAY', 'WELCOME', 'FREEDOM', 'HOME', 'PRICE',
}
STATE_CODES = (
    'AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH '
    'NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY').split()
STATE_NAMES = dict(zip(STATE_CODES, (
    'Alabama,Alaska,Arizona,Arkansas,California,Colorado,Connecticut,Delaware,District of Columbia,Florida,'
    'Georgia,Hawaii,Idaho,Illinois,Indiana,Iowa,Kansas,Kentucky,Louisiana,Maine,Maryland,Massachusetts,'
    'Michigan,Minnesota,Mississippi,Missouri,Montana,Nebraska,Nevada,New Hampshire,New Jersey,New Mexico,'
    'New York,North Carolina,North Dakota,Ohio,Oklahoma,Oregon,Pennsylvania,Rhode Island,South Carolina,'
    'South Dakota,Tennessee,Texas,Utah,Vermont,Virginia,Washington,West Virginia,Wisconsin,Wyoming').split(',')))
ROUTE_TEXT = {'I': 'I-', 'U': 'US ', 'S': 'State route ', '?': 'Route '}
# Letters needed right before the number. "I" is often read as 1 or l, so not that.
NAMED_ROUTE = re.compile(
    r'^(?:(I|INTERSTATE)|(US|U\.S\.|USHWY|USROUTE)|(SR|RT|RTE|ROUTE|HWY|HIGHWAY|STATEROUTE|'
    + '|'.join(STATE_CODES) + r'))[\s.\-]*(\d{1,3})(?:\s*(?:N|S|E|W|NORTH|SOUTH|EAST|WEST))?$')
BARE_NUMBER = re.compile(r'^\d{1,3}$')


# --- Text to signs (pure) ---------------------------------------------------

def squash(text: str) -> str:
    """Letters only, upper case: the reader often loses the spaces."""
    text = re.sub(r'\b(ST|STE)\b\.?', lambda m: 'SAINT' if m[1] == 'ST' else 'SAINTE', text.upper())
    text = re.sub(r'\bMT\b\.?', 'MOUNT', re.sub(r'\bFT\b\.?', 'FORT', text))
    return re.sub(r'[^A-Z]', '', text)


def place_in(text: str, places: dict) -> str | None:
    """The one town a line names, once the usual sign words are taken off."""
    words = [w for w in re.split(r'[\s,;:]+', text.upper()) if w]
    named = [w for w in words if w.strip('.') not in SIGN_WORDS and not re.search(r'\d', w)]
    for candidate in (words, named) if named else ():
        key = squash(' '.join(candidate))
        if len(key) >= 4 and key not in NOT_TOWNS and key in places:
            return key
    return None


def _marks_route(text: str, places: dict) -> bool:
    words = re.split(r'[\s.]+', text.upper().strip())
    return (words[0] in DIRECTIONS | {'INTERSTATE', 'JCT', 'TO'} or words[-1] in ROAD_WORDS
            or place_in(text, places) is not None)


def _beside(number: dict, word: dict) -> bool:
    """Whether a sign word sits right above, left or right of a number, as at a route shield."""
    x0, y0, x1, y1 = number['box']
    wx0, wy0, wx1, wy1 = word['box']
    height = y1 - y0
    above = min(x1, wx1) > max(x0, wx0) and -0.3 * height <= y0 - wy1 <= height
    level = min(y1, wy1) > max(y0, wy0) and -0.3 * height <= max(x0 - wx1, wx0 - x1) <= 1.5 * height
    return above or level


def signs_in(lines: list[dict], places: dict, routes: dict) -> list[dict]:
    """The routes and towns among one frame's lines; every other text is dropped.

    `lines` are {text, box: (x0, y0, x1, y1)} in pixels. A bare number is a route
    only beside a direction, a town or the end of a road's name, because speed limits, exits and distances
    are bare numbers too.
    """
    found = []
    markers = [line for line in lines if _marks_route(line['text'], places)]
    for line in lines:
        text = line['text'].strip()
        named = NAMED_ROUTE.match(text.upper().replace(' ', ''))
        if named:
            kind = 'I' if named[1] else 'U' if named[2] else 'S'
            key = f'{kind}{int(named[4])}'
            if key in routes:
                found.append({'kind': 'route', 'key': key, 'box': line['box']})
            continue
        if BARE_NUMBER.match(text):
            number = str(int(text))
            if any(f'{kind}{number}' in routes for kind in 'IUS') and any(_beside(line, m) for m in markers):
                found.append({'kind': 'route', 'key': f'?{number}', 'box': line['box']})
            continue
        for part in re.split(r'[/&|]|\s-\s', text):
            key = place_in(part, places)
            if key:
                found.append({'kind': 'place', 'key': key, 'box': line['box']})
    return found


def drop_static(samples: list[dict], total: int) -> list[dict]:
    """Without text that stays in one spot: that is printed by the camera."""
    spots = defaultdict(set)
    for sample in samples:
        for sign in sample['signs']:
            spots[_spot(sign)].add(sample['t'])
    fixed = {spot for spot, times in spots.items()
             if len(times) >= STATIC_MIN_SAMPLES and len(times) >= STATIC_SHARE * total}
    return [{**sample, 'signs': [s for s in sample['signs'] if _spot(s) not in fixed]} for sample in samples]


def _spot(sign: dict) -> tuple:
    return (sign['key'], round(sign['x'] / STATIC_GRID), round(sign['y'] / STATIC_GRID))


def seen_often_enough(samples: list[dict]) -> list[dict]:
    """Each route and town once, with the time it was first read."""
    times = defaultdict(list)
    kinds = {}
    for sample in samples:
        for key, kind in {(s['key'], s['kind']) for s in sample['signs']}:
            times[key].append(sample['t'])
            kinds[key] = kind
    # A shield read as "70" and as "I-70" is one route.
    for key in [k for k in times if k[0] == '?']:
        named = [k for k in times if k != key and kinds[k] == 'route' and k[1:] == key[1:]]
        if named:
            times[named[0]] = sorted(times[named[0]] + times.pop(key))
    return sorted(({'kind': kinds[key], 'key': key, 't_seconds': min(found), 'sightings': len(set(found))}
                   for key, found in times.items() if len(set(found)) >= MIN_SIGHTINGS),
                  key=lambda s: (s['t_seconds'], s['key']))


# --- The state (pure) -------------------------------------------------------

def km_between(a, b) -> float:
    (lat1, lon1), (lat2, lon2) = a, b
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371.0 * math.hypot(x, math.radians(lat2 - lat1))


def state_scores(signs: list[dict], place_list: dict) -> dict[str, tuple[float, int, int]]:
    """state -> (score, towns, routes) around the spot that explains the most signs.

    Every spelling of a town exists in many states, so each of its locations is
    tried as the middle of the drive. A state counts only the towns inside it
    and the routes that run there, or a state border would tie.
    """
    names = [s['key'] for s in signs if s['kind'] == 'place']
    numbers = [s['key'] for s in signs if s['kind'] == 'route']
    best: dict[str, tuple[float, int, int]] = {}
    for middle in names:
        for _, lat, lon in place_list['places'][middle]:
            here = (lat, lon)
            towns = defaultdict(set)
            for name in names:
                for state, other_lat, other_lon in place_list['places'][name]:
                    if km_between(here, (other_lat, other_lon)) <= PLACE_REACH_KM:
                        towns[state].add(name)
            for state, found in towns.items():
                near = {n for n in numbers if _route_near(n, state, here, place_list['routes'])}
                score = len(found) + ROUTE_WEIGHT * len(near)
                best[state] = max(best.get(state, (0.0, 0, 0)), (score, len(found), len(near)))
    return best


def _route_near(key: str, state: str, here, routes: dict) -> bool:
    kinds = 'IUS' if key[0] == '?' else key[0]
    return any(km_between(here, point) <= ROUTE_REACH_KM
               for kind in kinds for point in routes.get(kind + key[1:], {}).get(state, ()))


def likely_state(signs: list[dict], place_list: dict) -> str | None:
    """The state the signs point to, or None when they leave any doubt."""
    ranked = sorted(((*score, state) for state, score in state_scores(signs, place_list).items()), reverse=True)
    if not ranked:
        return None
    score, towns, routes, state = ranked[0]
    enough = towns >= MIN_PLACES or (towns == 1 and routes >= MIN_ROUTES_WITH_ONE_PLACE)
    lead = score - (ranked[1][0] if len(ranked) > 1 else 0.0)
    return state if enough and lead >= MIN_LEAD else None


def summarize(samples: list[dict], total: int, place_list: dict) -> dict:
    """The signs kept from all samples and the state, from what the reader found."""
    signs = seen_often_enough(drop_static(samples, total))
    return {'signs': signs, 'state': likely_state(signs, place_list)}


# --- Reading ----------------------------------------------------------------

def load_place_list(path) -> dict:
    with gzip.open(path, 'rt', encoding='utf-8') as file:
        return json.load(file)


def load_reader(threads: int = 4):
    from rapidocr import RapidOCR

    engine = RapidOCR(params={'Global.log_level': 'error', 'Global.use_cls': False,
                              'EngineConfig.onnxruntime.intra_op_num_threads': threads})

    def read(frame) -> list[dict]:
        result = engine(frame)
        if result.boxes is None:
            return []
        return [{'text': text, 'box': (float(min(p[0] for p in box)), float(min(p[1] for p in box)),
                                       float(max(p[0] for p in box)), float(max(p[1] for p in box)))}
                for box, text, confidence in zip(result.boxes, result.txts, result.scores)
                if confidence >= MIN_CONFIDENCE]
    return read


class SignSampler:
    """frames.scan consumer: reads about one frame a second and keeps only the signs.

    With a `budget` in seconds it wants nothing more once reading has taken that
    long; `spent` is what loading took. The other steps' time does not count.
    """

    def __init__(self, read, place_list: dict, frame_rate: float, frame_count: int,
                 budget: float | None = None, spent: float = 0.0):
        self._read, self.place_list = read, place_list
        self._rate = frame_rate if frame_rate and frame_rate > 0 else 30.0
        step = SAMPLE_SECONDS * self._rate
        if frame_count > 0:
            step = max(step, frame_count / MAX_SAMPLES)
        self._step = max(1, math.ceil(step))
        self.last_index = self._step * (MAX_SAMPLES - 1)
        self.samples: list[dict] = []
        self.total = 0
        self._budget, self._spent = budget, spent
        self.stopped_at: float | None = None   # the first time in the clip that was not read

    def wants(self, index: int) -> bool:
        if self.stopped_at is not None or index % self._step:
            return False
        # A shared pass can run on past last_index when the header gives no or a wrong frame count.
        if index > self.last_index or (self._budget is not None and self._spent >= self._budget):
            self.stopped_at = round(index / self._rate, 2)
            return False
        return True

    def take(self, index: int, frame) -> None:
        started = time.monotonic()
        try:
            self._take(index, frame)
        finally:
            self._spent += time.monotonic() - started

    def release(self) -> None:
        """Let go of the reader, which holds up to 1.4 GB."""
        self._read = None

    def _take(self, index: int, frame) -> None:
        height, width = frame.shape[:2]
        kept = signs_in(self._read(frame[:int(height * (1 - BOTTOM_BAND))]),
                        self.place_list['places'], self.place_list['routes'])
        self.total += 1
        if kept:
            self.samples.append({'t': round(index / self._rate, 2), 'signs': [
                {'kind': s['kind'], 'key': s['key'],
                 'x': round((s['box'][0] + s['box'][2]) / 2 / width, 3),
                 'y': round((s['box'][1] + s['box'][3]) / 2 / height, 3)} for s in kept]})


# --- The step in the analysis -----------------------------------------------

class Unavailable(Exception):
    """The signs could not be checked; the text is shown to the owner."""


def sampler_for(metadata: dict) -> SignSampler:
    """The sampler for one video, with its reader loaded. Raises Unavailable."""
    started = time.monotonic()
    try:
        place_list = load_place_list(PLACE_LIST_PATH)
    except Exception as exc:
        raise Unavailable('the list of towns could not be read on this worker') from exc
    try:
        read = load_reader(min(READER_THREADS, os.cpu_count() or 4))
    except ModuleNotFoundError as exc:
        raise Unavailable('the sign reader is not installed on this worker') from exc
    except Exception as exc:   # such as a library that Windows blocks
        raise Unavailable('the sign reader could not start on this worker') from exc
    return SignSampler(read, place_list, metadata.get('fps') or 0.0, metadata.get('frame_count') or 0,
                       BUDGET_SECONDS, time.monotonic() - started)


def unavailable(reason: str) -> dict:
    return {'status': 'unavailable', 'reason': reason}


def finish(sampler: SignSampler | None, error: BaseException | None = None, log=lambda message: None) -> dict:
    """The record for the private result, and the reader is let go. Never raises.

    `error` is what stopped the step, if anything did. Its text can quote the
    file, so only its kind is logged and the record says something plain.
    """
    try:
        if error is None:
            result = summarize(sampler.samples, sampler.total, sampler.place_list)
            if sampler.total:
                signs = [{'kind': sign['kind'], 'text': sign_text(sign, sampler.place_list),
                          't_seconds': sign['t_seconds']} for sign in result['signs']]
                log(f"Road signs: {len(signs)} read, state {'named' if result['state'] else 'not named'}")
                return {'status': 'checked', 'signs': signs[:MAX_STORED_SIGNS],
                        'state': STATE_NAMES[result['state']] if result['state'] else None,
                        'checked_seconds': sampler.stopped_at}
            error = Unavailable('no picture could be read' if sampler.stopped_at is None
                                else 'reading them took too long')
    except Exception as exc:
        error = exc
    finally:
        if sampler is not None:
            sampler.release()
    cause = error.__cause__ or error
    log(f'Road signs skipped: {type(cause).__name__}')
    return unavailable(str(error) if isinstance(error, Unavailable) else 'the sign reader failed')


def sign_text(sign: dict, place_list: dict) -> str:
    key = sign['key']
    if sign['kind'] == 'route':
        return ROUTE_TEXT[key[0]] + key[1:]
    return place_list.get('names', {}).get(key) or key.title()
