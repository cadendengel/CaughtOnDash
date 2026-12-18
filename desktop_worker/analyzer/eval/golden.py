"""Score the analyzer's whole moment output against our own labelled clips.

eval/nexar.py, nina.py and dota.py each measure one signal on a public set, and
Nexar cannot judge BADAS, which was trained on it. This runs analyze.py itself,
exactly as the worker calls it, on every clip in a labels CSV and scores the
fused result: what the installed analyzer lists as `moments` and as `possible`
against the event times we labelled by hand.

Labels CSV, one row per clip:

    file,kind,event_seconds,source
    clip01.mp4,crash,41.5,own
    clip02.mp4,near_miss,12.0,own
    clip03.mp4,ordinary,,own

`kind` is crash, near_miss or ordinary; `event_seconds` is blank for ordinary.
Any row whose source starts with "nexar" and contains "train" is refused:
BADAS was trained on those clips, so they cannot judge it.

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
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ANALYZER = Path(__file__).resolve().parent.parent

DEFAULT_CACHE = Path.home() / 'datasets' / 'golden' / 'cache'
KINDS = ('crash', 'near_miss', 'ordinary')
EVENT_KINDS = ('crash', 'near_miss')
NEXAR_TRAIN_MESSAGE = 'Nexar train clips cannot be used: BADAS was trained on them'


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
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
    if done.returncode != 0:
        raise RuntimeError(f'exit {done.returncode}: {done.stderr.strip()[-300:]}')
    return to_record(parse_result(done.stdout))


def measure(labels: Path, videos: Path, cache: Path) -> None:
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


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('measure', 'score'):
        p = sub.add_parser(name)
        p.add_argument('--labels', type=Path, required=True)
        p.add_argument('--cache', type=Path, default=DEFAULT_CACHE)
        if name == 'measure':
            p.add_argument('--videos', type=Path, required=True)
        else:
            p.add_argument('--window', type=float, default=1.0, help='seconds either side of the event')
    args = parser.parse_args(argv)
    if args.command == 'measure':
        measure(args.labels, args.videos, args.cache)
    else:
        score(args.labels, args.cache, args.window)


if __name__ == '__main__':
    main()
