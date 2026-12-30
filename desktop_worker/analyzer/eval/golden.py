"""A held-out, labelled golden set of dashcam clips, pinned so it cannot drift.

Every threshold in moments.py rests on one real collision, and the app's
moment labels only judge moments the analyzer already listed. The golden set
is the project's own clips (plus hand-typed BADAS 3 DCA clips and Nexar
clips), each labelled once by a person, then frozen.

    python eval/golden.py draft  --videos VDIR [--moment-labels CSV]
                                 [--nexar NDIR [--nexar-split SPLIT] --nexar-limit N]
                                 [--suggest [--analyzer ADIR] [--python EXE]]
    python eval/golden.py freeze [--force]   # SHA-256 of manifest.csv and every clip
    python eval/golden.py verify             # refuses a set that changed since freeze
                                             # or has an event outside its clip
    python eval/golden.py measure [--analyzer ADIR] [--python EXE] [--no-detect]
                                             # run analyze.py on each clip, cache moments per version
    python eval/golden.py score  [--window 1.0] [--results PATH]
                                             # per-version recall, precision, false moments/hour
                                             # from DIR/measured/VERSION/CLIP_ID.json: writes
                                             # DIR/score.json and the golden section of eval/RESULTS.md

The clips, manifest.csv and manifest.lock.json live outside the repo (default
~/datasets/golden, or --data DIR). Own uploads and their incident times are
private evidence: never commit a clip, the manifest, the lock or a clip id.

Never tune thresholds on this set. It measures a change once it is made; a
threshold chosen by looking at its results makes every later score on it
meaningless.

Manifest columns: clip_id, path, source, label, event_seconds, dashcam, notes.
source is own, badas-dca, nexar-negative, nexar-heldout or nexar-train;
label is collision, near_miss, hard_brake or ordinary; event_seconds (seconds
into the clip) is required for the three event labels and empty for ordinary;
dashcam is yes or no; path is relative to the data folder or absolute.
event_seconds must be inside the clip (0 or later, and before the clip's
length): draft, freeze, verify, measure and score refuse a set where it is not,
or where the length of a clip with an event cannot be read.
nexar-negative (what --nexar alone drafts: train negatives) must be ordinary.
Nexar may supply positives only as nexar-heldout or nexar-train, which
draft --nexar-split SPLIT writes: k collision rows at Nexar's time_of_event
and k ordinary rows from that split, tagged nexar-train for the train split
and nexar-heldout for any other. If any positive's time_of_event is outside
its clip (test-private's clips end before the crash), the split gives ordinary
rows only. BADAS-Open and BADAS 3 were trained on Nexar's train split, so
nexar-train numbers are not comparable for those models.

Labelling your own drives: `draft --videos VDIR --suggest` runs analyze.py once
per own video and writes its moments, possible moments and dashcam guess into
that row's notes (cached per clip file in DATA/suggested/SHA256.json). It never
fills label, event_seconds or dashcam: a label copied from the analyzer it
judges would prove nothing. Open manifest.csv in a spreadsheet and, per row,
set label (collision, near_miss, hard_brake or ordinary), event_seconds
(seconds into the clip, from the suggestions or your own viewing) and dashcam
(yes or no). One event per clip: trim a drive with two events into two clips
before freezing. Then run freeze. Never commit the file.

Scoring the analyzer on labelled clips (measure and score) is a separate step
with its own, simpler labels CSV (columns file, kind, event_seconds, source):

Labels CSV, one row per clip:

    file,kind,event_seconds,source
    clip01.mp4,crash,41.5,own
    clip02.mp4,near_miss,12.0,own
    clip03.mp4,ordinary,,own

`kind` is crash, near_miss or ordinary; `event_seconds` is blank for ordinary.
In this labels CSV (not the manifest), any row whose source starts with
"nexar" and contains "train" is refused: BADAS was trained on those clips, so
they cannot judge it.

Two steps, each resumable:

    python eval/golden.py measure --labels labels.csv --videos DIR [--cache DIR]
    python eval/golden.py score   --labels labels.csv [--cache DIR] [--window 1.0]

`measure` caches one JSON per clip and analyzer version, so installing another
analyzer and measuring again scores both side by side. `score` is instant.

The frozen set is never committed to the repo: uploads carry other people's
plates and the uploader's location. Clips, labels and the cache live outside
it (default cache ~/datasets/golden/cache).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ANALYZER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ANALYZER))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import nexar  # noqa: E402  (eval/ is on the path above)

DEFAULT_DATA = Path.home() / 'datasets' / 'golden'
DEFAULT_CACHE = DEFAULT_DATA / 'cache'
KINDS = ('crash', 'near_miss', 'ordinary')
EVENT_KINDS = ('crash', 'near_miss')
NEXAR_TRAIN_MESSAGE = 'Nexar train clips cannot be used: BADAS was trained on them'
MANIFEST = 'manifest.csv'
LOCK = 'manifest.lock.json'
SUGGESTED = 'suggested'
COLUMNS = ('clip_id', 'path', 'source', 'label', 'event_seconds', 'dashcam', 'notes')
SOURCES = ('own', 'badas-dca', 'nexar-negative', 'nexar-heldout', 'nexar-train')
LABELS = ('collision', 'near_miss', 'hard_brake', 'ordinary')
EVENT_LABELS = ('collision', 'near_miss', 'hard_brake')
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.mkv', '.avi', '.webm'}


# --- Manifest ---------------------------------------------------------------

def read_manifest(data: Path) -> list[dict]:
    """One dict per manifest row, validated and typed.

    event_seconds is a float or None, dashcam a bool and path a resolved Path.
    Any invalid row raises SystemExit naming the file, the row number (the
    header is row 1, as a spreadsheet shows it) and the reason.
    """
    path = Path(data) / MANIFEST
    if not path.exists():
        raise SystemExit(f'{path}: no manifest: run draft first')
    rows = []
    seen = set()
    # utf-8-sig: a spreadsheet may save the file with a byte-order mark.
    with path.open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        fields = [name.strip() for name in (reader.fieldnames or [])]
        missing = [name for name in COLUMNS if name not in fields]
        if missing:
            raise SystemExit(f'{path}: row 1: missing column(s) {", ".join(missing)}')
        reader.fieldnames = fields
        for number, raw in enumerate(reader, start=2):
            row = {name: (raw.get(name) or '').strip() for name in COLUMNS}

            def fail(reason: str):
                raise SystemExit(f'{path}: row {number}: {reason}')

            if not row['clip_id']:
                fail('empty clip_id')
            if row['source'] not in SOURCES:
                fail(f'unknown source {row["source"]!r} (expected one of {", ".join(SOURCES)})')
            if row['label'] not in LABELS:
                fail(f'unknown label {row["label"]!r} (expected one of {", ".join(LABELS)})')
            if row['source'] == 'nexar-negative' and row['label'] != 'ordinary':
                fail(f'a nexar-negative row must be labelled ordinary, not {row["label"]!r} '
                     '(a nexar-negative row is ordinary-only; draft Nexar positives with --nexar-split)')
            event_seconds = None
            if row['label'] in EVENT_LABELS:
                if not row['event_seconds']:
                    fail(f'missing event_seconds for label {row["label"]}')
                try:
                    event_seconds = float(row['event_seconds'])
                except ValueError:
                    fail(f'event_seconds {row["event_seconds"]!r} is not a number')
            elif row['event_seconds']:
                fail('event_seconds must be empty for an ordinary row')
            if row['dashcam'] not in ('yes', 'no'):
                fail(f'dashcam must be yes or no, not {row["dashcam"]!r}')
            if row['clip_id'] in seen:
                fail(f'duplicate clip_id {row["clip_id"]!r}')
            seen.add(row['clip_id'])
            clip_path = Path(row['path'])
            if not clip_path.is_absolute():
                clip_path = Path(data) / clip_path
            rows.append({
                **row,
                'path': clip_path.resolve(),
                'event_seconds': event_seconds,
                'dashcam': row['dashcam'] == 'yes',
            })
    return rows


# --- Clip length ------------------------------------------------------------

EVENTS_LISTED = 10


def clip_seconds(path: Path) -> float | None:
    """The clip's length as analyze.py works it out (frame count over fps, here
    unrounded), or None when the file does not open or reports no usable length."""
    try:
        import cv2  # imported late: only a set with events needs it
    except ImportError:
        raise SystemExit('OpenCV is needed to read clip lengths: '
                         "install the analyzer's requirements.txt") from None
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            return None
        frame_count = float(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
    finally:
        capture.release()
    if not (math.isfinite(frame_count) and math.isfinite(fps) and frame_count > 0 and fps > 0):
        return None
    return frame_count / fps


def _check_events(rows: list[dict], advice: str = '') -> None:
    """Raise SystemExit unless every labelled event is inside its clip, that is
    0 <= event_seconds < length. Rows without an event are not opened.

    Takes draft rows (strings) or read_manifest rows (typed). The message names
    rows by spreadsheet number, never by clip id or path, so it can be pasted.
    """
    events = 0
    counts = {'after the clip ends': 0, 'before it starts or not a finite number': 0,
              'length could not be read': 0}
    wrong = []
    for number, row in enumerate(rows, start=2):
        # Not a truth test: a typed event at 0.0 s is an event too.
        if row['label'] not in EVENT_LABELS or row['event_seconds'] in (None, ''):
            continue
        events += 1
        event = float(row['event_seconds'])
        length = clip_seconds(row['path'])
        if length is None:
            counts['length could not be read'] += 1
            wrong.append(f'row {number}: clip length could not be read')
            continue
        if not math.isfinite(event) or event < 0:
            counts['before it starts or not a finite number'] += 1
        elif event >= length:
            counts['after the clip ends'] += 1
        else:
            continue
        wrong.append(f'row {number}: event at {event} s, clip is {round(length, 3)} s long')
    if not wrong:
        return
    reasons = ', '.join(f'{count} {reason}' for reason, count in counts.items() if count)
    lines = [f'{len(wrong)} of {events} labelled events are wrong: {reasons}.',
             'An event time may have been counted from a longer original video.']
    if advice:
        lines.append(advice)
    lines += [f'  {line}' for line in wrong[:EVENTS_LISTED]]
    if len(wrong) > EVENTS_LISTED:
        lines.append(f'  and {len(wrong) - EVENTS_LISTED} more')
    raise SystemExit('\n'.join(lines))


# --- Draft ------------------------------------------------------------------

def _video_rows(videos: Path) -> list[dict]:
    if not videos.is_dir():
        raise SystemExit(f'{videos}: not a folder')
    files = sorted((p for p in videos.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS),
                   key=lambda p: (p.name.lower(), p.name))
    return [{'clip_id': p.stem, 'path': str(p.resolve()), 'source': 'own', 'label': '',
             'event_seconds': '', 'dashcam': '', 'notes': ''} for p in files]


def _prefill_from_moment_labels(rows: list[dict], csv_path: Path) -> None:
    """Pre-fill rows from `manage.py export_moment_labels` output, in place.

    The CSV's video_id is the app's video id, so it matches a clip whose file
    is named <video_id>.mp4. One 'incident' verdict gives a collision at that
    time; several are only listed in notes, for the owner to decide.
    """
    if not csv_path.exists():
        raise SystemExit(f'{csv_path}: no such moment-label CSV')
    by_id = {row['clip_id']: row for row in rows}
    incidents: dict[str, list[float]] = {}
    unmatched = 0
    with csv_path.open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        for number, label in enumerate(reader, start=2):
            video_id = (label.get('video_id') or '').strip()
            if video_id not in by_id:
                unmatched += 1
                continue
            if (label.get('verdict') or '').strip() != 'incident':
                continue
            try:
                incidents.setdefault(video_id, []).append(float(label.get('t_seconds') or ''))
            except ValueError:
                raise SystemExit(f'{csv_path}: row {number}: t_seconds {label.get("t_seconds")!r} '
                                 'is not a number') from None
    for video_id, times in incidents.items():
        row = by_id[video_id]
        times = sorted(times)
        if len(times) == 1:
            row.update(label='collision', event_seconds=str(times[0]), notes='from moment label')
        else:
            row['notes'] = 'incident moment labels at ' + ', '.join(str(t) for t in times) + ' s'
    print(f'{unmatched} moment-label rows matched no video')


def _nexar_rows(nexar_dir: Path, limit: int | None) -> list[dict]:
    """Nexar negatives that exist on disk, as ordinary rows (never positives:
    BADAS was trained on Nexar)."""
    clips = [c for c in nexar.read_labels(nexar_dir)
             if c['label'] == 'negative' and Path(c['path']).exists()]
    if limit is not None:
        clips = clips[:limit]
    return [{'clip_id': f'nexar-{c["id"]}', 'path': str(Path(c['path']).resolve()),
             'source': 'nexar-negative', 'label': 'ordinary', 'event_seconds': '', 'dashcam': 'yes',
             'notes': ''} for c in clips]


def _nexar_split_rows(nexar_dir: Path, split: str, limit: int | None) -> list[dict]:
    """k Nexar positives (with their event time) and k negatives from one split,
    k = min(limit, readable timed positives on disk, negatives on disk), each
    class in read_labels order. A split is cut when any readable timed positive
    has its event outside its clip: it gives up to `limit` negatives and no
    positives. Tagged nexar-train for the train split, else nexar-heldout."""
    clips = [c for c in nexar.read_labels(nexar_dir, split) if Path(c['path']).exists()]
    positives = [c for c in clips if c['label'] == 'positive']
    timed = [c for c in positives
             if c['time_of_event'] is not None and math.isfinite(c['time_of_event'])]
    skipped = len(positives) - len(timed)
    negatives = [c for c in clips if c['label'] == 'negative']
    # Every timed positive is checked, not only the first `limit`, so the limit cannot change the answer.
    lengths = [(c, clip_seconds(c['path'])) for c in timed]
    readable = [(c, length) for c, length in lengths if length is not None]
    unread = len(timed) - len(readable)
    if unread:
        print(f'Nexar {split}: {unread} positives left out because their length could not be read')
    outside = sum(1 for c, length in readable if not 0 <= c['time_of_event'] < length)
    # One late time is enough: times counted from a longer video are wrong even where they fit.
    usable = [c for c, _ in readable]
    most = len(negatives) if outside else min(len(usable), len(negatives))
    k = most if limit is None else min(most, limit)
    if k <= 0:
        raise SystemExit(f'{nexar_dir / split}: no labelled Nexar clips on disk (need positives with a '
                         'time_of_event under positive/ and negatives under negative/)')
    source = 'nexar-train' if split == 'train' else 'nexar-heldout'

    def row(clip, label, event_seconds, notes):
        return {'clip_id': f'nexar-{split}-{clip["id"]}', 'path': str(Path(clip['path']).resolve()),
                'source': source, 'label': label, 'event_seconds': event_seconds, 'dashcam': 'yes',
                'notes': notes}

    ordinary = [row(c, 'ordinary', '', '') for c in negatives[:k]]
    if outside:
        print(f'Nexar {split}: ordinary clips only, as {outside} of {len(readable)} positives have an event '
              f'outside their clip; {k} ordinary clips as {source}')
        return ordinary
    rows = [row(c, 'collision', str(c['time_of_event']), 'nexar positive (collision or near-miss)')
            for c in usable[:k]]
    print(f'Nexar {split}: {k} positive and {k} negative clips as {source}; '
          f'{skipped} positives without a time_of_event skipped')
    return rows + ordinary


def _write_manifest(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def _timed(moments: list[dict]) -> str:
    parts = []
    for moment in moments:
        t = _number(moment.get('t_seconds'))
        if t is None:
            continue
        score = _number(moment.get('score'))
        parts.append(f'{t:.1f} s' + (f' ({score:.2f})' if score is not None else ''))
    return ', '.join(parts)


def _suggestion_text(result: dict) -> str:
    """The notes text for one analyzer result: its moments, possible moments
    and dashcam guess, for the owner to confirm or correct."""
    private = result.get('private') if isinstance(result.get('private'), dict) else {}
    full, possible, available = _moments({'moments': private.get('moments')})
    if not available:
        return 'suggested: moments unavailable'
    shown, maybe = _timed(full), _timed(possible)
    if not shown and not maybe:
        return 'suggested: no moments'
    metadata = result.get('metadata') if isinstance(result.get('metadata'), dict) else {}
    classification = metadata.get('classification')
    guess = classification.get('looks_like_dashcam') if isinstance(classification, dict) else None
    parts = ([f'moments {shown}'] if shown else []) + ([f'possible {maybe}'] if maybe else [])
    parts.append('dashcam guess ' + ('yes' if guess is True else 'no' if guess is False else 'unknown'))
    return 'suggested: ' + '; '.join(parts)


def _suggest(data: Path, rows: list[dict], adir: Path | None, python: str | None) -> None:
    """Append the analyzer's suggestion to the notes of every own row, in place.

    Only notes change: label, event_seconds and dashcam stay for the owner, so
    labels are never copied from the analyzer they judge. A suggestion is cached
    in DATA/suggested/SHA256.json (SHA256 of the clip file), so redrafting
    unchanged clips does not run the analyzer again; a failed run is not cached.
    """
    adir = Path(adir or ANALYZER).resolve()
    python = python or sys.executable
    for row in rows:
        if row['source'] != 'own':
            continue
        sha = _sha256(Path(row['path']))
        cache = data / SUGGESTED / f'{sha}.json'
        text = _read_json(cache).get('suggestion')
        if isinstance(text, str) and text.startswith('suggested: '):
            print(f'{row["clip_id"]}: suggestion cached')
        else:
            result, reason = _run_analyzer(python, adir, Path(row['path']), False)
            if result is None:
                text = f'suggested: analyzer failed: {reason}'
                print(f'{row["clip_id"]}: analyzer failed: {reason}')
            else:
                text = _suggestion_text(result)
                _write_json(cache, {'clip_sha256': sha, 'suggestion': text})
                print(f'{row["clip_id"]}: suggested')
        row['notes'] = f'{row["notes"]}; {text}' if row['notes'] else text


def _still_to_fill(rows: list[dict]) -> int:
    """Rows whose label, event_seconds (event labels only) or dashcam is empty."""
    return sum(1 for row in rows
               if not row['label'] or not row['dashcam']
               or (row['label'] in EVENT_LABELS and not row['event_seconds']))


def draft(data: Path, videos: Path | None = None, moment_labels: Path | None = None,
          nexar_dir: Path | None = None, nexar_limit: int | None = None, force: bool = False,
          suggest: bool = False, adir: Path | None = None, python: str | None = None,
          nexar_split: str | None = None) -> list[dict]:
    """Write data/manifest.csv for the owner to fill in, and return its rows.

    One own row per video in `videos` with label, event_seconds and dashcam
    empty; optionally pre-filled from an export_moment_labels CSV, with up to
    `nexar_limit` Nexar negatives appended. With `nexar_split`, the Nexar
    rows are instead up to `nexar_limit` positives and as many negatives from
    that split, or negatives only (see _nexar_split_rows). With `suggest`, analyze.py runs once
    per own video and its moments go into notes (see _suggest). Refuses to
    overwrite an existing manifest unless `force`, and always refuses a
    pre-filled event that is not inside its clip, before the analyzer runs.
    """
    data = Path(data)
    path = data / MANIFEST
    if path.exists() and not force:
        raise SystemExit(f'{path}: already exists; pass --force to overwrite it')
    if videos is None and nexar_dir is None:
        raise SystemExit('draft needs --videos VDIR or --nexar NDIR')
    if nexar_split is not None and nexar_dir is None:
        raise SystemExit('--nexar-split needs --nexar NDIR')
    rows = _video_rows(Path(videos)) if videos is not None else []
    if moment_labels is not None:
        _prefill_from_moment_labels(rows, Path(moment_labels))
    if nexar_dir is not None:
        if nexar_split is not None:
            rows.extend(_nexar_split_rows(Path(nexar_dir), nexar_split, nexar_limit))
        else:
            rows.extend(_nexar_rows(Path(nexar_dir), nexar_limit))
    _check_events(rows)
    if suggest:
        _suggest(data, rows, adir, python)
    _write_manifest(path, rows)
    print(f'{path}: {len(rows)} rows to fill in (label, event_seconds, dashcam)')
    if suggest:
        print(f'{_still_to_fill(rows)} rows still need label, event_seconds and dashcam')
        print('Next: fill them in (open manifest.csv in a spreadsheet), then run freeze')
    return rows


# --- Freeze and verify ------------------------------------------------------

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def freeze(data: Path, force: bool = False) -> dict:
    """Validate the manifest, check every event is inside its clip, and pin the
    manifest and every clip by SHA-256 in the lock."""
    data = Path(data)
    lock_path = data / LOCK
    if lock_path.exists() and not force:
        raise SystemExit(f'{lock_path}: already frozen; pass --force to freeze again')
    rows = read_manifest(data)
    missing = [f'{row["clip_id"]} ({row["path"]})' for row in rows if not row['path'].is_file()]
    if missing:
        raise SystemExit('missing clip file(s):\n  ' + '\n  '.join(missing))
    _check_events(rows)
    lock = {
        'manifest_sha256': _sha256(data / MANIFEST),
        'frozen_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'clips': {row['clip_id']: _sha256(row['path']) for row in rows},
    }
    lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f'{lock_path}: froze {len(rows)} clips')
    return lock


def verify(data: Path) -> dict:
    """The lock, if manifest.csv and every clip still match it; else SystemExit
    listing each difference. A matching set is still refused when an event is
    not inside its clip: it may have been frozen before freeze checked that.
    Never writes the lock."""
    data = Path(data)
    lock_path = data / LOCK
    if not lock_path.exists():
        raise SystemExit(f'{lock_path}: not frozen: run freeze first')
    lock = json.loads(lock_path.read_text(encoding='utf-8'))
    problems = []
    manifest_path = data / MANIFEST
    if not manifest_path.exists():
        raise SystemExit(f'{manifest_path}: missing; the set frozen at {lock.get("frozen_at")} is gone')
    if _sha256(manifest_path) != lock.get('manifest_sha256'):
        problems.append(f'{MANIFEST} changed since freeze')
    try:
        rows = read_manifest(data)
    except SystemExit as error:
        if not problems:
            raise
        raise SystemExit('\n'.join(problems + [str(error)])) from None
    pinned = lock.get('clips') or {}
    listed = set()
    for row in rows:
        clip_id = row['clip_id']
        listed.add(clip_id)
        if clip_id not in pinned:
            problems.append(f'clip {clip_id} added since freeze')
        elif not row['path'].is_file():
            problems.append(f'clip {clip_id} missing ({row["path"]})')
        elif _sha256(row['path']) != pinned[clip_id]:
            problems.append(f'clip {clip_id} changed since freeze')
    for clip_id in sorted(set(pinned) - listed):
        problems.append(f'clip {clip_id} missing from {MANIFEST}')
    if problems:
        raise SystemExit(f'{data}: the golden set does not match {LOCK}:\n  ' + '\n  '.join(problems))
    _check_events(rows, f'Correct {MANIFEST}, then run freeze --force.')
    return lock


# --- Labels -----------------------------------------------------------------

def read_labels(path: Path) -> list[dict]:
    """The labelled clips, refusing the rows this harness must not score.

    Exits 2 on a Nexar train clip or on a crash or near_miss without a time.
    Checks every row before returning, so nothing runs on a bad file.
    """
    with Path(path).open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in ('file', 'kind', 'event_seconds', 'source') if c not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"{path}: missing column(s) {', '.join(missing)}")
        raw = list(reader)

    rows = []
    for row in raw:
        name = (row['file'] or '').strip()
        source = (row['source'] or '').strip()
        lowered = source.lower()
        if lowered.startswith('nexar') and 'train' in lowered:
            print(f'{NEXAR_TRAIN_MESSAGE} ({name})', file=sys.stderr)
            raise SystemExit(2)
        kind = (row['kind'] or '').strip().lower()
        if kind not in KINDS:
            print(f"{name}: kind must be one of {', '.join(KINDS)}, not '{kind}'", file=sys.stderr)
            raise SystemExit(2)
        text = (row['event_seconds'] or '').strip()
        event = None
        if text:
            try:
                event = float(text)
            except ValueError:
                print(f"{name}: event_seconds '{text}' is not a number", file=sys.stderr)
                raise SystemExit(2)
        if kind in EVENT_KINDS and event is None:
            print(f'{name}: a {kind} row needs event_seconds', file=sys.stderr)
            raise SystemExit(2)
        rows.append({'file': name, 'kind': kind, 'event_seconds': event if kind in EVENT_KINDS else None,
                     'source': source})
    return rows


# --- Measure ----------------------------------------------------------------

MEASURED = 'measured'
FAILED = 'failed.json'


def _analyzer_version(python: str, adir: Path) -> str:
    """What `analyze.py --version` prints: the folder the results are cached in."""
    try:
        done = subprocess.run([python, str(adir / 'analyze.py'), '--version'], cwd=adir,
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
    except OSError as error:
        raise SystemExit(f'cannot run {python} {adir / "analyze.py"}: {error}') from None
    version = done.stdout.strip().splitlines()[-1].strip() if done.stdout.strip() else ''
    if done.returncode != 0 or not version:
        last = (done.stderr.strip().splitlines() or ['no output'])[-1]
        raise SystemExit(f'{adir / "analyze.py"} --version failed (exit code {done.returncode}): {last}')
    return version


def _host_version(python: str, adir: Path, version: str, no_detect: bool) -> str:
    """The version this host's results will report, so the cache is looked up there.

    analyze.py stamps a result with --version (BASE+model) only when the risk
    model ran; with --no-detect, or when `analyze.py --risk-check` prints
    'unavailable: ...', it stamps the base version, the part before '+'. An
    analyzer that has no --risk-check (an older checkout) reports --version.
    """
    base = version.split('+', 1)[0]
    if no_detect:
        return base
    try:
        done = subprocess.run([python, str(adir / 'analyze.py'), '--risk-check'], cwd=adir,
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
    except OSError:
        return version
    answer = done.stdout.strip().splitlines()[-1].strip() if done.stdout.strip() else ''
    if done.returncode == 0 and answer == 'available':
        return version
    if answer.startswith('unavailable'):
        print(f'risk model {answer}: this host files results under {base}')
        return base
    return version


def _result_line(stdout: str) -> dict | None:
    """The last stdout line that is a JSON object of type 'result'."""
    for line in reversed(stdout.splitlines()):
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if isinstance(payload, dict) and payload.get('type') == 'result':
            return payload
    return None


def _without_signs() -> dict:
    """The environment with road signs switched off: they are not scored, and never read on Nexar clips.

    Not a flag, because an older analyzer would refuse one it does not know.
    """
    return {**os.environ, 'ANALYZER_SIGNS': '0'}


def _run_analyzer(python: str, adir: Path, clip: Path, no_detect: bool) -> tuple[dict | None, str]:
    """(result, '') on success, else (None, the reason with exit code and last stderr line)."""
    out_dir = tempfile.mkdtemp(prefix='golden-measure-')
    try:
        command = [python, str(adir / 'analyze.py'), str(clip), '--out-dir', out_dir]
        if no_detect:
            command.append('--no-detect')
        try:
            done = subprocess.run(command, cwd=adir, capture_output=True, text=True,
                                  encoding='utf-8', errors='replace', env=_without_signs())
        except OSError as error:
            return None, f'could not start the analyzer: {error}'
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
    last = (done.stderr.strip().splitlines() or [''])[-1]
    if done.returncode != 0:
        return None, f'exit code {done.returncode}: {last}'.rstrip(': ')
    result = _result_line(done.stdout)
    if result is None:
        return None, f'exit code 0 but no result line: {last}'.rstrip(': ')
    return result, ''


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def measure(data: Path, adir: Path | None = None, python: str | None = None,
            no_detect: bool = False) -> dict:
    """Run the analyzer on every golden clip it has not measured yet.

    Moments are cached in DATA/measured/VERSION/CLIP_ID.json, VERSION being the
    analyzer_version the result itself reports, so each version keeps its own
    results. A clip is skipped when the folder of the version this host will
    report (--version where the risk model runs, else the base version, as
    `analyze.py --risk-check` tells) already holds its record; a base-version
    record never stands in for the model version on a host that runs the model.
    Clips that fail go to failed.json in the --version folder and are retried
    next time. Returns {'measured', 'cached', 'failed', 'version'};
    raises SystemExit if the set is not frozen or changed, or if every clip
    attempted failed.
    """
    data = Path(data)
    lock = verify(data)
    rows = read_manifest(data)
    adir = Path(adir or ANALYZER).resolve()
    python = python or sys.executable
    version = _analyzer_version(python, adir)
    expected = _host_version(python, adir, version, no_detect)
    folder = data / MEASURED / version
    failed_path = folder / FAILED
    failures = _read_json(failed_path)

    measured = cached = 0
    attempted_failed = []
    for row in rows:
        clip_id = row['clip_id']
        sha = lock['clips'][clip_id]
        # The record of the version this host will report; a full-run record
        # also answers a --no-detect run, never the other way round.
        candidates = [expected] + ([version] if no_detect and version != expected else [])
        hit = False
        for candidate in candidates:
            old = _read_json(data / MEASURED / candidate / f'{clip_id}.json')
            if (old.get('clip_sha256') == sha and old.get('analyzer_version') == candidate
                    and (old.get('no_detect') is no_detect or (no_detect and old.get('no_detect') is False))):
                hit = True
                break
        if hit:
            failures.pop(clip_id, None)
            cached += 1
            continue
        result, reason = _run_analyzer(python, adir, row['path'], no_detect)
        metadata = (result.get('metadata') if result is not None
                    and isinstance(result.get('metadata'), dict) else {})
        reported = metadata.get('analyzer_version')
        if result is not None and not (isinstance(reported, str) and reported.strip()
                                       and Path(reported).name == reported and reported != '..'):
            result, reason = None, f'the result has no usable metadata.analyzer_version: {reported!r}'
        if result is None:
            failures[clip_id] = reason
            attempted_failed.append(clip_id)
            print(f'{clip_id}: failed: {reason}')
            continue
        # A result is filed under the version it reports, which is not always the
        # one --version prints: analyze.py stamps a result made without the risk
        # model (--no-detect, no CUDA, no badas) with its base version.
        record_path = data / MEASURED / reported / f'{clip_id}.json'
        if reported != version:
            print(f'{clip_id}: the result reports {reported}, not {version}: filed under {reported}')
        kept = _read_json(record_path)
        if no_detect and kept.get('clip_sha256') == sha and kept.get('no_detect') is False:
            # A --no-detect smoke run never replaces a full-run record.
            failures.pop(clip_id, None)
            cached += 1
            print(f'{clip_id}: kept the full-run record in {reported}')
            continue
        classification = metadata.get('classification')
        private = result.get('private') if isinstance(result.get('private'), dict) else {}
        found = private.get('moments')
        _write_json(record_path, {
            'clip_id': clip_id,
            'analyzer_version': reported,
            'duration_seconds': metadata.get('duration_seconds'),
            'looks_like_dashcam': (classification.get('looks_like_dashcam')
                                   if isinstance(classification, dict) else None),
            'no_detect': no_detect,
            'moments': found if found is not None else {'available': False},
            'clip_sha256': sha,
        })
        failures.pop(clip_id, None)
        measured += 1
        print(f'{clip_id}: measured')

    if failures or failed_path.exists():
        _write_json(failed_path, failures)
    summary = f'{measured} measured, {cached} cached, {len(attempted_failed)} failed'
    print(summary)
    if attempted_failed and not measured:
        raise SystemExit(f'every clip attempted failed (analyzer {version}); see {failed_path}')
    return {'measured': measured, 'cached': cached, 'failed': len(attempted_failed), 'version': version}


# --- Measure labelled clips (--labels) --------------------------------------

def installed_version() -> str:
    done = subprocess.run([sys.executable, str(ANALYZER / 'analyze.py'), '--version'],
                          capture_output=True, text=True, timeout=120)
    version = (done.stdout or done.stderr).strip()
    if done.returncode != 0 or not version:
        raise SystemExit(f'Could not read the analyzer version: {version}')
    return version


def cache_path(cache: Path, version: str, name: str) -> Path:
    return Path(cache) / version / f'{name}.json'


def parse_result(stdout: str) -> dict:
    """The one `result` line analyze.py ends with."""
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if payload.get('type') == 'result':
            return payload
    raise ValueError('analyze.py printed no result line')


def to_record(result: dict) -> dict:
    """Only what scoring reads from analyze.py's result."""
    metadata = result.get('metadata') or {}
    found = (result.get('private') or {}).get('moments') or {}
    return {
        'analyzer_version': metadata.get('analyzer_version'),
        'moments': [_trim(m) for m in found.get('moments') or []],
        'possible': [_trim(m) for m in found.get('possible') or []],
        'duration_seconds': metadata.get('duration_seconds') or 0.0,
    }


def _trim(moment: dict) -> dict:
    return {'t_seconds': moment.get('t_seconds'), 'score': moment.get('score')}


def run_analyzer(clip: Path) -> dict:
    with tempfile.TemporaryDirectory() as out_dir:
        done = subprocess.run([sys.executable, str(ANALYZER / 'analyze.py'), str(clip), '--out-dir', out_dir],
                              capture_output=True, text=True, encoding='utf-8', errors='replace',
                              env=_without_signs())
    if done.returncode != 0:
        raise RuntimeError(f'exit {done.returncode}: {done.stderr.strip()[-300:]}')
    return to_record(parse_result(done.stdout))


def measure_labels(labels: Path, videos: Path, cache: Path) -> None:
    rows = read_labels(labels)
    version = installed_version()
    done = failed = 0
    for row in rows:
        target = cache_path(cache, version, row['file'])
        if target.exists():
            continue
        clip = Path(videos) / row['file']
        if not clip.exists():
            print(f"  missing: {clip}", file=sys.stderr)
            failed += 1
            continue
        print(f"  analysing {row['file']} with {version} ...", flush=True)
        try:
            record = run_analyzer(clip)
        except (RuntimeError, ValueError) as exc:
            print(f"  failed: {row['file']}: {exc}", file=sys.stderr)
            failed += 1
            continue
        record['analyzer_version'] = record['analyzer_version'] or version
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record), encoding='utf-8')
        done += 1
    print(f'Measured {done} clip(s) with {version}; {failed} failed or missing.')


# --- Score ------------------------------------------------------------------

def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def _near(entries: list[dict], t: float, window: float) -> bool:
    return any(e.get('t_seconds') is not None and abs(e['t_seconds'] - t) <= window for e in entries)


def summarise(rows: list[dict], results: dict, window: float) -> dict:
    """Metrics per analyzer version.

    `rows` are labels; `results` maps a file name to one result record, or to a
    {version: record} dict when several versions were measured. Clips without a
    result are left out. Division by zero reports None.
    """
    by_version: dict[str, list[tuple[dict, dict]]] = {}
    for row in rows:
        entry = results.get(row['file'])
        if entry is None:
            continue
        records = [entry] if 'moments' in entry or 'possible' in entry else list(entry.values())
        for record in records:
            by_version.setdefault(record.get('analyzer_version') or 'unknown', []).append((row, record))

    summary = {}
    for version, pairs in sorted(by_version.items()):
        events = hit_moment = hit_either = false_moments = 0
        crash_events = near_events = 0
        hours = ordinary_hours = 0.0
        ordinary_possible = 0
        for row, record in pairs:
            moments = record.get('moments') or []
            possible = record.get('possible') or []
            hours += (record.get('duration_seconds') or 0.0) / 3600
            event = row.get('event_seconds')
            if row['kind'] in EVENT_KINDS and event is not None:
                events += 1
                crash_events += row['kind'] == 'crash'
                near_events += row['kind'] == 'near_miss'
                as_moment = _near(moments, event, window)
                hit_moment += as_moment
                hit_either += as_moment or _near(possible, event, window)
                false_moments += sum(1 for m in moments if not _near([m], event, window))
            else:
                false_moments += len(moments)
            if row['kind'] == 'ordinary':
                ordinary_hours += (record.get('duration_seconds') or 0.0) / 3600
                ordinary_possible += len(possible)
        summary[version] = {
            'clips': len(pairs),
            'events': events,
            'crash_events': crash_events,
            'near_miss_events': near_events,
            'ordinary_clips': sum(1 for row, _ in pairs if row['kind'] == 'ordinary'),
            'hours': hours,
            'ordinary_hours': ordinary_hours,
            'recall_moment': _ratio(hit_moment, events),
            'recall_moment_or_possible': _ratio(hit_either, events),
            'false_moments': false_moments,
            'false_moments_per_hour': _ratio(false_moments, hours),
            'possible_per_hour_ordinary': _ratio(ordinary_possible, ordinary_hours),
            'window_seconds': window,
        }
    return summary


def _fmt(value, spec='.2f') -> str:
    return '-' if value is None else format(value, spec)


def load_results(rows: list[dict], cache: Path) -> dict:
    """{file: {version: record}} for every cached clip."""
    results: dict[str, dict] = {}
    root = Path(cache)
    for row in rows:
        for path in sorted(root.glob(f"*/{row['file']}.json")) if root.exists() else []:
            results.setdefault(row['file'], {})[path.parent.name] = json.loads(path.read_text(encoding='utf-8'))
    return results


def score(labels: Path, cache: Path, window: float) -> None:
    rows = read_labels(labels)
    summary = summarise(rows, load_results(rows, cache), window)
    if not summary:
        raise SystemExit('Nothing measured yet: run `measure` first.')
    out = Path(cache) / 'golden-results.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding='utf-8')

    print(f'Window +/-{window}s.\n')
    print('| analyzer | clips | events | recall (moment) | recall (moment or possible) '
          '| false moments / hour | possible / hour (ordinary) |')
    print('|---|---|---|---|---|---|---|')
    for version, s in summary.items():
        print(f"| {version} | {s['clips']} | {s['events']} | {_fmt(s['recall_moment'])} "
              f"| {_fmt(s['recall_moment_or_possible'])} | {_fmt(s['false_moments_per_hour'])} "
              f"| {_fmt(s['possible_per_hour_ordinary'])} |")
    print(f'\nResults written to {out}')


# --- Score the frozen set (score without --labels) -------------------------

MEASURED = 'measured'
FAILED = 'failed.json'
SCORE = 'score.json'
DEFAULT_RESULTS = Path(__file__).resolve().parent / 'RESULTS.md'
START = '[//]: # (golden:start)'
END = '[//]: # (golden:end)'
HELD_OUT = 'Held out: never tune thresholds on this set.'
# 22.9 - 21.9 is 1.0000000000000018 in floats: an exact 1.0 s offset is a hit.
_TOLERANCE = 1e-9


def _load_measured(data: Path, lock: dict, rows: list[dict]) -> dict:
    """{version: {'records': {clip_id: record}, 'stale': n, 'stale_ids': [...]}}
    from data/measured/VERSION/CLIP_ID.json.

    The version is the folder name. failed.json is ignored. A record that is
    unreadable, names a clip not in the manifest, or whose clip_sha256 differs
    from the lock is skipped and counted as stale.
    """
    folder = Path(data) / MEASURED
    if not folder.is_dir():
        return {}
    listed = {row['clip_id'] for row in rows}
    pinned = (lock or {}).get('clips') or {}
    versions = {}
    for version_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
        records, stale_ids = {}, []
        for path in sorted(version_dir.glob('*.json')):
            if path.name == FAILED:
                continue
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                record = None
            if not isinstance(record, dict):
                stale_ids.append(path.stem)
                continue
            clip_id = record.get('clip_id') or path.stem
            if clip_id not in listed or record.get('clip_sha256') != pinned.get(clip_id):
                stale_ids.append(str(clip_id))
                continue
            records[clip_id] = record
        versions[version_dir.name] = {'records': records, 'stale': len(stale_ids), 'stale_ids': stale_ids}
    return versions


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float('inf'), float('-inf')):
        return None
    return float(value)


def _moments(record: dict) -> tuple[list[dict], list[dict], bool]:
    """(full moments, possible moments, available). A missing or non-dict
    moments value, or {'available': false}, is zero moments, unavailable."""
    block = record.get('moments')
    if not isinstance(block, dict) or block.get('available') is False:
        return [], [], False
    full = [m for m in (block.get('moments') or []) if isinstance(m, dict)]
    possible = [m for m in (block.get('possible') or []) if isinstance(m, dict)]
    return full, possible, True


def _moment_near(moment: dict, event: float | None, window: float) -> bool:
    t = _number(moment.get('t_seconds'))
    return event is not None and t is not None and abs(t - event) <= window + _TOLERANCE


def _peak(moments: list[dict]) -> float:
    scores = [_number(m.get('score')) for m in moments]
    return max([s for s in scores if s is not None], default=0.0)


def _duration(record: dict) -> float | None:
    seconds = _number(record.get('duration_seconds'))
    return seconds if seconds is not None and seconds > 0 else None


def _recall(hits: int, clips: int) -> dict:
    return {'hits': hits, 'clips': clips, 'rate': _ratio(hits, clips)}


def summarise_version(rows: list[dict], loaded: dict, window: float) -> dict:
    """Every metric for one version, over the manifest clips it has a record for.

    Recall, precision and rates are None when their denominator is zero.
    """
    records = loaded['records']
    measured = [row for row in rows if row['clip_id'] in records]
    hits = {'collision': [0, 0], 'events': [0, 0], 'any': [0, 0]}
    near_full = all_full = 0
    rate = {True: [0, 0.0], False: [0, 0.0]}  # dashcam -> [full moments, seconds]
    event_peaks, ordinary_peaks, offsets = [], [], []
    no_moments_data = no_duration = no_detect = 0
    no_duration_ids = []
    for row in measured:
        record = records[row['clip_id']]
        full, possible, available = _moments(record)
        if not available:
            no_moments_data += 1
        if record.get('no_detect'):
            no_detect += 1
        duration = _duration(record)
        if duration is None:
            no_duration += 1
            no_duration_ids.append(row['clip_id'])
        all_full += len(full)
        peak = _peak(full + possible)
        if row['label'] in EVENT_LABELS:
            event = row['event_seconds']
            near = [m for m in full if _moment_near(m, event, window)]
            near_full += len(near)
            hit = bool(near)
            hit_any = hit or any(_moment_near(m, event, window) for m in possible)
            for key, counts in hits.items():
                if key == 'collision' and row['label'] != 'collision':
                    continue
                counts[1] += 1
                counts[0] += int(hit_any if key == 'any' else hit)
            if hit:
                best = max(near, key=lambda m: _number(m.get('score')) or 0.0)
                offsets.append(round(_number(best['t_seconds']) - event, 2))
            event_peaks.append(peak)
        else:
            ordinary_peaks.append(peak)
            if duration is not None:
                rate[row['dashcam']][0] += len(full)
                rate[row['dashcam']][1] += duration
    total = len(rows)
    return {
        'measured': len(measured),
        'total': total,
        'partial': len(measured) < total,
        'stale': loaded['stale'],
        'stale_clip_ids': list(loaded.get('stale_ids') or []),
        'recall_collision': _recall(*hits['collision']),
        'recall_events': _recall(*hits['events']),
        'recall_any': _recall(*hits['any']),
        'precision': {'near': near_full, 'full_moments': all_full, 'rate': _ratio(near_full, all_full)},
        'fph_ordinary': {'full_moments': rate[True][0], 'hours': rate[True][1] / 3600,
                         'rate': _ratio(rate[True][0], rate[True][1] / 3600)},
        'fph_not_dashcam': {'full_moments': rate[False][0], 'hours': rate[False][1] / 3600,
                            'rate': _ratio(rate[False][0], rate[False][1] / 3600)},
        'clip_auc': nexar.clip_auc(event_peaks, ordinary_peaks),
        'median_offset': statistics.median(offsets) if offsets else None,
        'hit_offsets': offsets,
        'no_moments_data': no_moments_data,
        'no_duration': no_duration,
        'no_duration_clip_ids': no_duration_ids,
        'no_detect_records': no_detect,
    }


def _share(part: dict, hits_key: str, total_key: str) -> str:
    if part['rate'] is None:
        return 'n/a'
    return f"{100 * part['rate']:.1f}% ({part[hits_key]}/{part[total_key]})"


def _or_na(value, spec: str) -> str:
    return 'n/a' if value is None else format(value, spec)


TABLE_COLUMNS = ('version', 'coverage', 'collision recall', 'event recall', 'moment-or-possible recall',
                 'precision', 'false moments/h ordinary', 'false moments/h not dashcam', 'clip AUC',
                 'median offset', 'no moments data', 'no duration', 'stale')


def _table_row(version: str, s: dict) -> list[str]:
    coverage = f"measured {s['measured']}/{s['total']}" + (' (partial)' if s['partial'] else '')
    offset = 'n/a' if s['median_offset'] is None else f"{s['median_offset']:+.2f}s"
    return [version, coverage,
            _share(s['recall_collision'], 'hits', 'clips'),
            _share(s['recall_events'], 'hits', 'clips'),
            _share(s['recall_any'], 'hits', 'clips'),
            _share(s['precision'], 'near', 'full_moments'),
            _or_na(s['fph_ordinary']['rate'], '.2f'),
            _or_na(s['fph_not_dashcam']['rate'], '.2f'),
            _or_na(s['clip_auc'], '.3f'),
            offset,
            str(s['no_moments_data']), str(s['no_duration']), str(s['stale'])]


SOURCE_TABLE_COLUMNS = ('version', 'source', 'coverage', 'event recall', 'moment-or-possible recall',
                        'false moments/h ordinary')
NOT_COMPARABLE_SOURCE = 'nexar-train (not comparable: BADAS-Open and BADAS 3 were trained on it)'
NEXAR_NO_AUDIO = 'Nexar clips have no audio: their moments can only come from vision and jolt.'


def _headline_rows(rows: list[dict]) -> list[dict]:
    """Rows the headline covers: everything but nexar-train, which BADAS was trained on."""
    return [row for row in rows if row['source'] != 'nexar-train']


def _source_row(version: str, source: str, s: dict) -> list[str]:
    coverage = f"measured {s['measured']}/{s['total']}" + (' (partial)' if s['partial'] else '')
    return [version, NOT_COMPARABLE_SOURCE if source == 'nexar-train' else source, coverage,
            _share(s['recall_events'], 'hits', 'clips'),
            _share(s['recall_any'], 'hits', 'clips'),
            _or_na(s['fph_ordinary']['rate'], '.2f')]


def render_section(lock: dict | None, rows: list[dict], window: float, summaries: dict,
                   groups: dict | None = None) -> list[str]:
    """The lines between the golden markers: aggregate counts and rates only,
    never a clip id, path, video id or event time (own uploads are private
    incident evidence). `groups` is score.json's {version: {source: summary}};
    with summaries, the By source table follows the main one."""
    lines = ['# Golden set results', '',
             'Generated by `python eval/golden.py score`; edit nothing between the golden markers.', '']
    if lock:
        lines.append(f"Set: manifest `{str(lock.get('manifest_sha256') or '')[:12]}`, "
                     f"frozen {lock.get('frozen_at') or 'n/a'}, {len(rows)} clips.")
    else:
        lines.append('No golden set frozen yet.')
    lines.append('')
    if rows:
        lines += ['| source | ' + ' | '.join(LABELS) + ' | total |',
                  '|---|' + '---:|' * (len(LABELS) + 1)]
        for source in SOURCES:
            counts = [sum(1 for r in rows if r['source'] == source and r['label'] == label) for label in LABELS]
            if sum(counts):
                lines.append(f'| {source} | ' + ' | '.join(str(c) for c in counts) + f' | {sum(counts)} |')
        dashcam = sum(1 for r in rows if r['dashcam'])
        lines += ['', f'Dashcam: {dashcam} yes, {len(rows) - dashcam} no.', '']
    lines += [f'Hit = a full moment within +/-{window:g} s of the labelled event. Recall is per clip; '
              'precision = full moments near their clip\'s event / all full moments; false moments '
              'per hour count full moments on ordinary clips by dashcam yes/no; clip AUC ranks each '
              'clip\'s peak score (moments and possible), event clips against ordinary ones.', '']
    if any(r['source'].startswith('nexar-') for r in rows):
        lines += [NEXAR_NO_AUDIO, '']
    if summaries:
        lines += ['| ' + ' | '.join(TABLE_COLUMNS) + ' |', '|' + '---|' * len(TABLE_COLUMNS)]
        for version in sorted(summaries):
            lines.append('| ' + ' | '.join(_table_row(version, summaries[version])) + ' |')
        # One ordinary source alone would repeat the headline row for row, so
        # the By source table appears only when it says something new.
        sources = {r['source'] for r in rows}
        if len(sources) > 1 or 'nexar-train' in sources:
            lines += ['', '### By source', '']
            if 'nexar-train' in sources:
                lines += ['The table above leaves out nexar-train clips; they are scored here only.', '']
            lines += ['| ' + ' | '.join(SOURCE_TABLE_COLUMNS) + ' |', '|' + '---|' * len(SOURCE_TABLE_COLUMNS)]
            for version in sorted(summaries):
                for source in SOURCES:
                    group = (groups.get(version) or {}).get(source) if groups is not None else None
                    if group is not None:
                        lines.append('| ' + ' | '.join(_source_row(version, source, group)) + ' |')
    else:
        lines.append('No analyzer version measured yet.')
    lines += ['', HELD_OUT]
    return lines


def _replace_section(path: Path, lines: list[str]) -> None:
    """Replace the text between START and END in `path`, byte for byte
    leaving the rest; append both markers and the section when absent."""
    path = Path(path)
    if not path.exists():
        path.write_bytes(('\n'.join([START, *lines, END]) + '\n').encode('utf-8'))
        return
    text = path.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in text else '\n'
    starts, ends = text.count(START), text.count(END)
    if starts == 0 and ends == 0:
        lead = '' if not text or text.endswith('\n') else nl
        text = text + lead + nl + nl.join([START, *lines, END]) + nl
    elif starts == 1 and ends == 1 and text.index(START) < text.index(END):
        head = text[:text.index(START) + len(START)]
        tail = text[text.index(END):]
        text = head + nl + nl.join(lines) + nl + tail
    else:
        raise SystemExit(f'{path}: expected one {START} line before one {END} line; fix the markers by hand')
    path.write_bytes(text.encode('utf-8'))


def score_set(data: Path, window: float = 1.0, results: Path = DEFAULT_RESULTS) -> dict:
    """Score every measured version of the frozen set.

    verify() runs first: an unfrozen or changed set stops here, writing
    nothing. Then data/score.json gets the full numbers (it stays in the
    private data folder) and `results` gets the aggregate-only section.
    """
    if window < 0:
        raise SystemExit(f'--window must not be negative, not {window}')
    data = Path(data)
    lock = verify(data)
    rows = read_manifest(data)
    loaded_versions = _load_measured(data, lock, rows)
    headline = _headline_rows(rows)
    summaries = {version: summarise_version(headline, loaded, window)
                 for version, loaded in loaded_versions.items()}
    groups = {version: {source: summarise_version([r for r in rows if r['source'] == source], loaded, window)
                        for source in SOURCES if any(r['source'] == source for r in rows)}
              for version, loaded in loaded_versions.items()}
    result = {
        'window_seconds': window,
        'manifest_sha256': lock.get('manifest_sha256'),
        'frozen_at': lock.get('frozen_at'),
        'clips': len(rows),
        'versions': summaries,
        'groups': groups,
    }
    (data / SCORE).write_text(json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    lines = render_section(lock, rows, window, summaries, groups)
    _replace_section(results, lines)
    print('\n'.join(lines))
    print(f'\nFull numbers written to {data / SCORE}; section written to {results}')
    return result


# --- Command line -----------------------------------------------------------

def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('draft', 'freeze', 'verify', 'measure', 'score'))
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA,
                        help=f'golden set folder, outside the repo (default {DEFAULT_DATA})')
    parser.add_argument('--videos', type=Path, help='draft: folder of own clips, one row per video')
    parser.add_argument('--moment-labels', type=Path, help='draft: CSV from manage.py export_moment_labels')
    parser.add_argument('--nexar', type=Path, help='draft: Nexar data folder (as eval/nexar.py fetch writes it)')
    parser.add_argument('--nexar-limit', type=int,
                        help='draft: at most this many Nexar negatives (with --nexar-split: per class, '
                             'or of ordinary clips alone for a split whose events are outside its clips)')
    parser.add_argument('--nexar-split',
                        help='draft: Nexar split folder to take balanced positives and negatives from, '
                             'or ordinary clips only if an event is outside its clip '
                             '(train is tagged nexar-train, any other nexar-heldout)')
    parser.add_argument('--force', action='store_true', help='draft/freeze: overwrite the manifest or lock')
    parser.add_argument('--suggest', action='store_true',
                        help='draft: run analyze.py on each own video and write its moments into notes')
    parser.add_argument('--analyzer', type=Path,
                        help='measure/draft --suggest: analyzer folder holding analyze.py (default: this checkout; '
                             'point it at an older checkout to score an earlier version)')
    parser.add_argument('--python', help='measure/draft --suggest: Python that runs analyze.py (default: this one)')
    parser.add_argument('--no-detect', action='store_true', help='measure: pass --no-detect to analyze.py')
    parser.add_argument('--labels', type=Path, help='measure/score: labels CSV (file,kind,event_seconds,source)')
    parser.add_argument('--cache', type=Path, default=DEFAULT_CACHE, help='measure/score: results cache')
    parser.add_argument('--window', type=float, default=1.0, help='score: seconds either side of the event')
    parser.add_argument('--results', type=Path, default=DEFAULT_RESULTS,
                        help='score without --labels: file whose golden section is rewritten '
                             f'(default {DEFAULT_RESULTS})')
    args = parser.parse_args(argv)
    if args.command == 'measure' and args.labels is not None and args.videos is None:
        parser.error('measure --labels needs --videos')

    if args.command == 'measure' and args.labels is not None:
        measure_labels(args.labels, args.videos, args.cache)
    elif args.command == 'score' and args.labels is not None:
        score(args.labels, args.cache, args.window)
    elif args.command == 'score':
        score_set(args.data, args.window, args.results)
    elif args.command == 'draft':
        draft(args.data, args.videos, args.moment_labels, args.nexar, args.nexar_limit, args.force,
              args.suggest, args.analyzer, args.python, nexar_split=args.nexar_split)
    elif args.command == 'freeze':
        freeze(args.data, args.force)
    elif args.command == 'measure':
        measure(args.data, args.analyzer, args.python, args.no_detect)
    else:
        lock = verify(args.data)
        print(f'OK: {len(lock["clips"])} clips match the lock frozen at {lock["frozen_at"]}')


if __name__ == '__main__':
    main()
