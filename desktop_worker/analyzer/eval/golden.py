"""A held-out, labelled golden set of dashcam clips, pinned so it cannot drift.

Every threshold in moments.py rests on one real collision, and the app's
moment labels only judge moments the analyzer already listed. The golden set
is the project's own clips (plus hand-typed BADAS 3 DCA clips and Nexar
ordinary-driving negatives), each labelled once by a person, then frozen.

    python eval/golden.py draft  --videos VDIR [--moment-labels CSV] [--nexar NDIR --nexar-limit N]
    python eval/golden.py freeze [--force]   # SHA-256 of manifest.csv and every clip
    python eval/golden.py verify             # refuses a set that changed since freeze

The clips, manifest.csv and manifest.lock.json live outside the repo (default
~/datasets/golden, or --data DIR). Own uploads and their incident times are
private evidence: never commit a clip, the manifest, the lock or a clip id.

Never tune thresholds on this set. It measures a change once it is made; a
threshold chosen by looking at its results makes every later score on it
meaningless.

Manifest columns: clip_id, path, source, label, event_seconds, dashcam, notes.
source is own, badas-dca or nexar-negative; label is collision, near_miss,
hard_brake or ordinary; event_seconds (seconds into the clip) is required for
the three event labels and empty for ordinary; dashcam is yes or no; path is
relative to the data folder or absolute. BADAS was trained on Nexar, so Nexar
clips may only be ordinary negatives.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ANALYZER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ANALYZER))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import nexar  # noqa: E402  (eval/ is on the path above)

DEFAULT_DATA = Path.home() / 'datasets' / 'golden'
MANIFEST = 'manifest.csv'
LOCK = 'manifest.lock.json'
COLUMNS = ('clip_id', 'path', 'source', 'label', 'event_seconds', 'dashcam', 'notes')
SOURCES = ('own', 'badas-dca', 'nexar-negative')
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
                     '(BADAS was trained on Nexar, so Nexar may only supply negatives)')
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


def _write_manifest(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def draft(data: Path, videos: Path | None = None, moment_labels: Path | None = None,
          nexar_dir: Path | None = None, nexar_limit: int | None = None, force: bool = False) -> list[dict]:
    """Write data/manifest.csv for the owner to fill in, and return its rows.

    One own row per video in `videos` with label, event_seconds and dashcam
    empty; optionally pre-filled from an export_moment_labels CSV, with up to
    `nexar_limit` Nexar negatives appended. Refuses to overwrite an existing
    manifest unless `force`.
    """
    data = Path(data)
    path = data / MANIFEST
    if path.exists() and not force:
        raise SystemExit(f'{path}: already exists; pass --force to overwrite it')
    if videos is None and nexar_dir is None:
        raise SystemExit('draft needs --videos VDIR or --nexar NDIR')
    rows = _video_rows(Path(videos)) if videos is not None else []
    if moment_labels is not None:
        _prefill_from_moment_labels(rows, Path(moment_labels))
    if nexar_dir is not None:
        rows.extend(_nexar_rows(Path(nexar_dir), nexar_limit))
    _write_manifest(path, rows)
    print(f'{path}: {len(rows)} rows to fill in (label, event_seconds, dashcam)')
    return rows


# --- Freeze and verify ------------------------------------------------------

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def freeze(data: Path, force: bool = False) -> dict:
    """Validate the manifest and pin it and every clip by SHA-256 in the lock."""
    data = Path(data)
    lock_path = data / LOCK
    if lock_path.exists() and not force:
        raise SystemExit(f'{lock_path}: already frozen; pass --force to freeze again')
    rows = read_manifest(data)
    missing = [f'{row["clip_id"]} ({row["path"]})' for row in rows if not row['path'].is_file()]
    if missing:
        raise SystemExit('missing clip file(s):\n  ' + '\n  '.join(missing))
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
    listing each difference. Never writes the lock."""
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
    return lock


# --- Command line -----------------------------------------------------------

def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('draft', 'freeze', 'verify'))
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA,
                        help=f'golden set folder, outside the repo (default {DEFAULT_DATA})')
    parser.add_argument('--videos', type=Path, help='draft: folder of own clips, one row per video')
    parser.add_argument('--moment-labels', type=Path, help='draft: CSV from manage.py export_moment_labels')
    parser.add_argument('--nexar', type=Path, help='draft: Nexar data folder (as eval/nexar.py fetch writes it)')
    parser.add_argument('--nexar-limit', type=int, help='draft: at most this many Nexar negatives')
    parser.add_argument('--force', action='store_true', help='draft/freeze: overwrite the manifest or lock')
    args = parser.parse_args(argv)

    if args.command == 'draft':
        draft(args.data, args.videos, args.moment_labels, args.nexar, args.nexar_limit, args.force)
    elif args.command == 'freeze':
        freeze(args.data, args.force)
    else:
        lock = verify(args.data)
        print(f'OK: {len(lock["clips"])} clips match the lock frozen at {lock["frozen_at"]}')


if __name__ == '__main__':
    main()
