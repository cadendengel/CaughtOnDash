"""report.pdf: about two printable pages for an insurer, made with Typst.

Unlike the rest of the package this file is meant to be handed on by itself, so
it is built the other way round: every value in it is named here, and nothing
is copied over from the payload. The place and plates are in it only when the
owner ticked them for this download. The title, file name, notes, other party
and photos are never in it, because an owner may have written a place or a
plate there.

Pictures can show a place or a plate as well. The sheets are made smaller unless
both are ticked, which leaves plates and road signs too small to read, and the
top and bottom of every tile, where dashcams write their coordinates, are
covered unless the place is ticked.
"""

from __future__ import annotations

import io
import json
import math
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

PLACE, PLATES = 'place', 'plates'
CHOICES = (PLACE, PLATES)

TEMPLATE = Path(__file__).with_name('report.typ')
DOCUMENT_TITLE = 'Incident report'

COMPILE_TIMEOUT_SECONDS = 30

# What fits on two pages.
MAX_PAGES = 2
MAX_SHOWN_MOMENTS = 3      # with pictures
MAX_OTHER_MOMENTS = 5
MAX_REASONS = 4
MAX_PLATES = 5
MAX_SHOCKS = 10
MAX_TOWNS = 5
MAX_SUMMARY_CHARS = 500
MAX_LINE_CHARS = 120

# How two pages are shared out, in points from the top of a page of 792. More
# parts move to the last page while it ends above LAST_PAGE_ENDS, as long as the
# first one still reaches FIRST_PAGE_ENDS.
LAST_PAGE_ENDS = 160
FIRST_PAGE_ENDS = 500
PARTS = 6   # that report.typ can keep together

# How the analyzer builds its sheets (write_sheet in desktop_worker/analyzer/evidence.py).
TILE_WIDTH = 320
# The analyzer reads overlays in the outer 8%, but real ones reach further in,
# and the time stamp it prints on each tile starts at about 84%.
COVER_SHARE = 0.16
COVER_COLOR = (120, 120, 120)
# Unless both are ticked. Halved, the number on an overhead road sign could still
# be read on one of the trial's 26 drives; at a third nothing could (FAC-1586).
SHRINK = 3
FRAME_MAX_WIDTH = 1600
JPEG_QUALITY = 85

SAME_MOMENT_SECONDS = 0.05   # as the page matches a verdict to its moment
NEAR_MOMENT_SECONDS = 2.5    # as the page matches a picture to its moment

CUSTODY = {
    'verified': 'The analyzed file is the same as the uploaded one.',
    'mismatch': 'The analyzed file is not the same as the uploaded one. Treat what was found with care.',
}
VERDICTS = {'incident': 'This is the incident', 'not_incident': 'Not an incident'}
COPY_HINTS = {'apple_export', 'written_after_recording'}


# --- Values, written as the incident page writes them -----------------------

def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _dicts(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _fixed(number: float, places: int) -> str:
    # JavaScript's toFixed: a tie rounds up, where Python's format rounds to even.
    return str(Decimal(number).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _whole(number: float) -> int:
    return math.floor(number + 0.5)   # Math.round


def _line(value, limit: int = MAX_LINE_CHARS) -> str:
    text = ' '.join(str(value).split()) if value not in (None, '') else ''
    return text if len(text) <= limit else text[:limit - 3].rstrip() + '...'


def _seconds(value) -> str:
    total = float(_fixed(_number(value) or 0.0, 1))   # before splitting, or 59.96 reads 0:60.0
    minutes = math.floor(total / 60)
    return f'{minutes}:{_fixed(total - minutes * 60, 1):0>4}'


def _clock(value) -> str:
    return _line(value).replace('T', ' ')


def _position(lat, lon) -> str:
    lat, lon = _number(lat), _number(lon)
    if lat is None or lon is None:
        return ''
    return (f'{_fixed(abs(lat), 5)}°{"N" if lat >= 0 else "S"} '
            f'{_fixed(abs(lon), 5)}°{"E" if lon >= 0 else "W"}')


def _mph(kmh: float) -> int:
    return _whole(kmh / 1.609344)


def _town(place: dict) -> str:
    country = place.get('country')
    name = ', '.join(_line(part) for part in (
        place.get('town'), place.get('region'), country if country != 'United States' else None) if part)
    distance = _number(place.get('distance_km'))
    return name if distance is None or not name else f'{name} ({_fixed(distance / 1.609344, 1)} mi away)'


def _utc(value) -> str:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return ''
    if moment.tzinfo:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime('%Y-%m-%d %H:%M:%S UTC')


def _facts(*pairs) -> list[list[str]]:
    """Label and value pairs, without those that have no value."""
    return [[label, str(value)] for label, value in pairs if value not in (None, '')]


# --- What the report says ---------------------------------------------------

def _near(items: list[dict], t: float | None, within: float) -> dict | None:
    timed = [(abs(at - t), i) for i, item in enumerate(items)
             if t is not None and (at := _number(item.get('t_seconds'))) is not None and abs(at - t) <= within]
    return items[min(timed)[1]] if timed else None


def _listed(payload: dict) -> list[dict]:
    """Every moment and possible moment, those marked as the incident first."""
    found = _dict(_dict(payload.get('evidence')).get('moments'))
    labels = _dicts(payload.get('moment_labels'))
    listed = []
    for kind, key in (('moment', 'moments'), ('possible', 'possible')):
        for number, moment in enumerate(_dicts(found.get(key)), start=1):
            t = _number(moment.get('t_seconds'))
            if t is None:
                continue
            verdict = (_near(labels, t, SAME_MOMENT_SECONDS) or {}).get('verdict')
            listed.append({'kind': kind, 't': t, 'verdict': verdict, 'moment': moment,
                           'name': f'Moment {number}' if kind == 'moment' else 'Weaker sign'})
    return sorted(listed, key=lambda entry: entry['verdict'] != 'incident')


def _shown(payload: dict) -> list[dict]:
    chosen = [entry for entry in _listed(payload) if entry['kind'] == 'moment'][:MAX_SHOWN_MOMENTS]
    return sorted(chosen, key=lambda entry: entry['t'])


def _moment_facts(entry: dict, include) -> list[list[str]]:
    seen = _dict(entry['moment'].get('overlay'))
    speed = _number(seen.get('speed'))
    closest = _dict(entry['moment'].get('closest_vehicle'))
    share = _number(closest.get('largest_frame_share'))
    return _facts(
        ('Time in the video', _seconds(entry['t'])),
        ('Dashcam clock', _clock(seen.get('clock'))),
        ('Speed', _line(f"{seen['speed']} {seen.get('speed_unit') or ''}") if speed is not None else ''),
        ('Position', _position(seen.get('lat'), seen.get('lon')) if PLACE in include else ''),
        ('Score', _score(entry)),
        ('Closest vehicle', f"fills {_whole(share * 100)}% of the picture at {_seconds(closest.get('t_seconds'))}"
                            + (f" (looks like: {_line(closest['label'])})" if closest.get('label') else '')
         if share is not None else ''),
        ('Owner says', VERDICTS.get(entry['verdict'], '')),
    )


def _score(entry: dict) -> str:
    score = _number(entry['moment'].get('score'))
    return '' if score is None else _fixed(score, 2)


def _reasons(entry: dict) -> list[str]:
    reasons = entry['moment'].get('reasons')
    return [_line(reason) for reason in reasons[:MAX_REASONS] if reason] if isinstance(reasons, list) else []


def _route(route: dict, include) -> dict | None:
    """What the camera stored in the file, as the page's StoredRoute shows it."""
    basis = route.get('time_basis')
    prefix = {'clip': '', 'near_clip': 'about '}.get(basis)
    unsure = 'Unsure: ' if route.get('unsure') else ''

    def time_of(entry: dict) -> str:
        t = _number(entry.get('t_seconds'))
        return _clock(entry.get('at')) if t is None or prefix is None else f'{prefix}{_seconds(t)}'

    shocks = [f"{time_of(shock) or 'time unknown'} ({_fixed(_number(shock.get('g')) or 0.0, 1)} g)"
              for shock in _dicts(route.get('shocks'))[:MAX_SHOCKS]]
    points = _dicts(route.get('points')) if route.get('status') == 'found' else []
    facts, notes, credit = [], [], ''
    if points:
        speeds = [_mph(kmh) for point in points if (kmh := _number(point.get('speed_kmh'))) is not None]
        facts += _facts(
            ('Start', _clock(route.get('started_at'))),
            ('End', _clock(route.get('ended_at'))),
            ('Speed', '–'.join(str(mph) for mph in sorted({min(speeds), max(speeds)})) + ' mph' if speeds else ''))
        if facts:
            notes.append("Clock times are from the camera's GPS clock, which may not be local time.")
    if points and PLACE in include:
        towns = []
        for place in _dicts(route.get('places'))[:MAX_TOWNS]:
            if name := _town(place):
                towns.append(f'{unsure}{name}' + (f' at {time_of(place)}' if time_of(place) else ''))
        placed = _facts(*[(label, unsure + position) for label, point in
                          (('Start position', points[0]), ('End position', points[-1]))
                          if (position := _position(point.get('lat'), point.get('lon')))],
                        ('Nearest towns', '\n'.join(towns)))
        facts += placed
        if unsure and placed:
            notes.append('The positions from this camera may be wrong. Do not rely on them or on the towns.')
        if towns:
            credit = 'Town names: GeoNames (geonames.org), CC BY 4.0.'
    if shocks:
        facts.append(['Hard shocks', ', '.join(shocks)])
        if basis == 'clock':
            notes.append("The file does not say where in the video these times are, so they are shown "
                         "by the camera's clock.")
    return {'facts': facts, 'notes': notes, 'credit': credit} if facts else None


def _plates(payload: dict) -> list[str]:
    lines = []
    for photo in _dicts(payload.get('artifacts')):
        if photo.get('kind') != 'photo':
            continue
        for plate in _dicts(_dict(_dict(photo.get('metadata')).get('text')).get('plates')):
            if not plate.get('text'):
                continue
            doubts = [f"character {int(position) + 1} was read as {_line(doubt.get('read'))}"
                      f" and could be {' or '.join(_line(other) for other in doubt.get('could_be') or [])}"
                      for doubt in _dicts(plate.get('uncertain'))
                      if (position := _number(doubt.get('index'))) is not None and doubt.get('could_be')]
            line = _line(plate['text']) + (f" ({'; '.join(doubts)})" if doubts else '')
            line = _line(line, 2 * MAX_LINE_CHARS)
            if line not in lines:
                lines.append(line)
    return lines


def report_data(payload: dict, summary: str = '', include=frozenset(), now: datetime | None = None) -> dict:
    """Everything the PDF says, as text. Only the fields named here get in."""
    evidence = _dict(payload.get('evidence'))
    provenance = _dict(evidence.get('provenance'))
    size = _number(evidence.get('size_bytes'))
    sha256 = _line(evidence.get('sha256'))
    is_copy = any(hint.get('code') in COPY_HINTS for hint in _dicts(provenance.get('hints')))

    shown = _shown(payload)
    shown_ids = {id(entry['moment']) for entry in shown}
    others = [entry for entry in _listed(payload) if id(entry['moment']) not in shown_ids]
    rows = sorted(others[:MAX_OTHER_MOMENTS], key=lambda entry: entry['t'])
    plates = _plates(payload) if PLATES in include else []
    left_out = [name for choice, name in ((PLACE, 'the place'), (PLATES, 'number plates')) if choice not in include]
    return {
        'title': DOCUMENT_TITLE,
        'generated': _utc((now or datetime.now(timezone.utc)).isoformat()),
        'handover': 'The original video file goes with this report.'
                    + (' Its SHA-256 sum must be the one below.' if sha256 else ''),
        'left_out': f"This report leaves out {' and '.join(left_out)}." if left_out else '',
        'file': _facts(
            ('SHA-256', sha256),
            ('Size', f'{int(size):,} bytes' if size else ''),
            ('Uploaded', _utc(evidence.get('uploaded_at'))),
            ('Check', CUSTODY.get(evidence.get('custody_status'), '')),
            ('Note', 'The uploaded file is a copy that was saved after the recording.' if is_copy else ''),
            ('Dashcam clock at the start', _clock(_dict(_dict(evidence.get('overlay')).get('clock')).get('start')))),
        'summary': _line(summary, MAX_SUMMARY_CHARS),
        'no_moment': bool(_dict(evidence.get('moments')).get('available')) and not shown and not others,
        'moments': [{'name': entry['name'], 'facts': _moment_facts(entry, include), 'reasons': _reasons(entry)}
                    for entry in shown],
        'others': [[_seconds(entry['t']), _score(entry), _line('; '.join(_reasons(entry))),
                    VERDICTS.get(entry['verdict'], '')] for entry in rows],
        'others_more': len(others) - len(rows),
        'route': _route(_dict(provenance.get('route')), include),
        'plates': plates[:MAX_PLATES],
        'plates_more': max(0, len(plates) - MAX_PLATES),
    }


# --- Stills -----------------------------------------------------------------

def _tile_grid(label, width: int, height: int) -> tuple[int, int] | None:
    """(tile height, rows) of a sheet, or None when it cannot be worked out."""
    words = _line(label).split(': ')[-1].split(' frames')
    if len(words) < 2 or not words[0].isdigit() or width % TILE_WIDTH or width < TILE_WIDTH:
        return None
    rows = math.ceil(int(words[0]) / (width // TILE_WIDTH))
    return (height // rows, rows) if rows and height % rows == 0 else None


def _prepare(data: bytes, kind: str, label, include) -> tuple[bytes, int, int] | None:
    """A new JPEG that shows only what was ticked, and its size; None to leave it out."""
    from PIL import Image, ImageDraw

    with Image.open(io.BytesIO(data)) as opened:
        if kind == 'frame':
            opened.draft('RGB', (FRAME_MAX_WIDTH, FRAME_MAX_WIDTH))   # decodes a 4K frame smaller
        image = opened.convert('RGB')
    if kind == 'frame':
        image.thumbnail((FRAME_MAX_WIDTH, FRAME_MAX_WIDTH))
    else:
        if PLACE not in include:
            grid = _tile_grid(label, image.width, image.height)
            if grid is None:
                return None
            tile_height, rows = grid
            band = math.ceil(tile_height * COVER_SHARE)
            draw = ImageDraw.Draw(image)
            for row in range(rows):
                top = row * tile_height
                draw.rectangle((0, top, image.width, top + band - 1), fill=COVER_COLOR)
                draw.rectangle((0, top + tile_height - band, image.width, top + tile_height - 1), fill=COVER_COLOR)
        if not {PLACE, PLATES} <= set(include):
            image = image.resize((max(1, image.width // SHRINK), max(1, image.height // SHRINK)),
                                 Image.Resampling.BOX)
    image.info = {}   # Pillow would copy a comment into the new file
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=JPEG_QUALITY)
    return out.getvalue(), image.width, image.height


class Stills:
    """The pictures for the PDF, picked before the package is built and made
    small as each one passes by, so none is fetched twice or held at full size."""

    def __init__(self, payload: dict, attempt=None, include=frozenset()):
        self.include = include
        self.wanted: dict[str, tuple[str, dict]] = {}
        self.images: dict[str, dict] = {}
        current = [a for a in _dicts(payload.get('artifacts'))
                   if a.get('kind') != 'photo' and (attempt is None or a.get('attempt_number') == attempt)]

        def of_kind(kind):
            return [a for a in current if a.get('kind') == kind and str(a.get('id')) not in self.wanted]

        for place, entry in enumerate(_shown(payload)):
            burst = _near(of_kind('burst'), entry['t'], NEAR_MOMENT_SECONDS)
            if burst:
                self.wanted[str(burst.get('id'))] = (f'burst{place}', burst)
            frame = _near(of_kind('frame'), entry['t'], NEAR_MOMENT_SECONDS) \
                if {PLACE, PLATES} <= set(include) else None
            if frame:
                self.wanted[str(frame.get('id'))] = (f'frame{place}', frame)
        for sheet in of_kind('contact_sheet')[:1]:
            self.wanted[str(sheet.get('id'))] = ('sheet', sheet)

    def take(self, artifact: dict, data: bytes) -> None:
        """Called with each file that matched its fingerprint."""
        slot, wanted = self.wanted.get(str(artifact.get('id')), (None, None))
        if wanted is not artifact:
            return
        try:
            made = _prepare(data, artifact['kind'], artifact.get('label'), self.include)
        except Exception:   # a damaged picture is left out; the report is still good
            return
        if made:
            jpeg, width, height = made
            self.images[slot] = {'data': jpeg, 'width': width, 'height': height, 'caption': self._caption(slot, artifact)}

    @staticmethod
    def _caption(slot: str, artifact: dict) -> str:
        if slot == 'sheet':
            return 'The whole video, from start to end.'
        if slot.startswith('frame'):
            return f"Picture at {_seconds(artifact.get('t_seconds'))}."
        # 'Moment 1: 20 frames, 25.1-27.1s'
        start, dash, end = _line(artifact.get('label')).rsplit(', ', 1)[-1].removesuffix('s').partition('-')
        if dash and _number(start) is not None and _number(end) is not None:
            return f'From {_seconds(start)} to {_seconds(end)}.'
        return f"Around {_seconds(artifact.get('t_seconds'))}."


# --- The PDF ----------------------------------------------------------------

def write_source(root: str, payload: dict, stills: Stills, summary: str = '', now: datetime | None = None) -> None:
    """The template, its values and its pictures, in a folder Typst may read."""
    images = {}
    for slot, image in stills.images.items():
        Path(root, f'{slot}.jpg').write_bytes(image['data'])
        images[slot] = {'path': f'{slot}.jpg', 'ratio': image['width'] / image['height'], 'caption': image['caption']}
    data = {**report_data(payload, summary, stills.include, now), 'images': images}
    # Read by the template as JSON and shown as text, never run as markup.
    Path(root, 'report.json').write_text(json.dumps(data), encoding='utf-8')
    Path(root, 'report.typ').write_bytes(TEMPLATE.read_bytes())


def build_pdf(payload: dict, stills: Stills, summary: str = '', now: datetime | None = None) -> bytes:
    """The PDF. Raises when Typst is missing, fails or takes too long.

    Typst runs in a process of its own: it keeps what it has read in memory,
    which grew this server by 170 MB in 50 reports.
    """
    with tempfile.TemporaryDirectory() as root:
        write_source(root, payload, stills, summary, now)
        subprocess.run([sys.executable, '-I', __file__, root], check=True, capture_output=True,
                       timeout=COMPILE_TIMEOUT_SECONDS)
        return Path(root, 'report.pdf').read_bytes()


def choose_layout(measure) -> tuple[str, int]:
    """The layout and how many parts at the end stay together. measure(layout,
    hold) gives the pages and how far down the first and the last one reach."""
    for layout in ('normal', 'compact'):   # compact: smaller and fewer pictures
        made = measure(layout, 1)
        if made['pages'] <= MAX_PAGES:
            break
    if made['pages'] != 2:
        return layout, 1
    if layout == 'normal' and measure('snug', 1)['pages'] == 1:
        return 'snug', 1   # smaller pictures save the second page
    chosen = 1
    for hold in range(2, PARTS + 1):
        if made['last'] >= LAST_PAGE_ENDS:
            break
        made = measure(layout, hold)
        if made['pages'] != 2 or made['first'] < FIRST_PAGE_ENDS:
            break
        chosen = hold
    return layout, chosen


def compile_folder(root: str) -> dict:
    """Write report.pdf in a folder made by write_source; returns its measures
    and the inputs it was made with."""
    import typst

    fonts = typst.Fonts(include_system_fonts=False)
    source = str(Path(root, 'report.typ'))

    def options(layout: str, hold: int) -> dict:
        return {'root': root, 'font_paths': fonts, 'sys_inputs': {'layout': layout, 'hold': str(hold)}}

    def measure(layout: str, hold: int) -> dict:
        return json.loads(typst.query(source, '<layout>', field='value', one=True, **options(layout, hold)))

    chosen = choose_layout(measure)
    typst.compile(source, output=str(Path(root, 'report.pdf')), **options(*chosen))
    return {**measure(*chosen), 'sys_inputs': options(*chosen)['sys_inputs']}


if __name__ == '__main__':
    compile_folder(sys.argv[1])
