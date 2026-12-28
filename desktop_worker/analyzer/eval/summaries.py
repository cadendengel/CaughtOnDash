"""Compare summary models: run them on the same clips and count untrue statements.

narrative.py can load three candidate models. This command runs a named one on
20 fixed clips, lays the answers out for judging, and turns the filled-in
judgements into the table in eval/SUMMARY_MODELS.md:

    python eval/summaries.py detect --pool compare             # what the detector saw, cached per clip
    python eval/summaries.py run --model NAME --pool compare   # cached per clip
    python eval/summaries.py sheet --pool compare              # contact sheets, judgements.csv
    python eval/summaries.py score                             # rewrites the table

The clips are the Nexar test-private positives on this disk (they end before
the crash, and none is in the golden set). Sorted by name, the first half is
the `compare` pool, for choosing a model and its prompt; the second half is the
`check` pool, for testing that choice on clips it was not made on. From each
pool the same 20 clips are always picked, spread over Nexar's light, weather
and scene labels.

In judgements.csv give every row a verdict: true, false or unsure. Put yes
under forbidden when the statement says something the prompt rules out (vehicles,
traffic, signals or signs, people, anything that happens, a plate or other text);
empty means no. The detector's sentences are about what was in view, so for them
only a plate, a person's looks or intent, fault, a crime or a crash is forbidden.

The table has two rows per model, both from the same verdicts: `raw` is what the
model wrote, `published` is what narrative_rules.clean leaves of it. An unsure
statement counts as false. With `detect` done, one more row counts the sentences
code adds from the detector's results (detection.in_view); they are never part of
a model's rows. Run `detect` and `run` one after the other, not side by side: both
use the graphics card.

Everything goes to ~/datasets/summaries (or --data), never into the repo, which
is public: SUMMARY_MODELS.md only gets model names, pool names and numbers.
Nexar's licence forbids re-identifying people or vehicles.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ANALYZER = Path(__file__).resolve().parent.parent
REPO = ANALYZER.parent.parent
sys.path.insert(0, str(ANALYZER))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import detection  # noqa: E402  (the analyzer folder is on the path above)
import narrative  # noqa: E402
import narrative_rules  # noqa: E402
import nexar  # noqa: E402  (eval/ is on the path above)

DEFAULT_DATA = Path.home() / 'datasets' / 'summaries'
DEFAULT_RESULTS = Path(__file__).resolve().parent / 'SUMMARY_MODELS.md'
SPLIT = 'test-private'
POOLS = ('compare', 'check')
CLIPS_PER_POOL = 20
# Our name for each label, and Nexar's column.
LABELS = {'light': 'light_conditions', 'weather': 'weather', 'scene': 'scene'}

# The name in the model column for the sentences made from the detector's results.
DETECTOR = 'detector'
# What detection.in_view reads, and so what `detect` keeps of a result.
DETECTOR_FIELDS = ('tags', 'counts', 'track_counts', 'frames_sampled', 'frames_requested', 'partial', 'model')

PICKED = 'clips.json'
JUDGEMENTS = 'judgements.csv'
COLUMNS = ('model', 'clip', 'statement_no', 'statement', 'light', 'weather', 'scene', 'verdict', 'forbidden')
VERDICTS = ('true', 'false', 'unsure')

START = '[//]: # (summaries:start)'
END = '[//]: # (summaries:end)'
TABLE_COLUMNS = ('pool', 'model', 'text', 'clips', 'clips with text', 'statements', 'true', 'false', 'unsure',
                 'false %', 'forbidden', 'load s', 'generate s', 'load + generate s', 'peak GB')


# --- Files ------------------------------------------------------------------

def check_data(data: Path) -> Path:
    """`data` as an absolute path; refused inside the repo, before anything is written."""
    data = Path(data).expanduser().resolve()
    if data.is_relative_to(REPO):
        raise SystemExit('--data must be a folder outside the repo: clips and their judgements are never committed')
    return data


def _write(path: Path, content: bytes) -> None:
    """Replace the file in one step, so a stopped run never leaves half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + '.partial')
    partial.write_bytes(content)
    os.replace(partial, path)


def _write_json(path: Path, value) -> None:
    _write(path, (json.dumps(value, indent=2, sort_keys=True) + '\n').encode('utf-8'))


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


# --- Choosing the clips -----------------------------------------------------

def pool_clips(nexar_dir: Path, pool: str) -> list[dict]:
    """The pool's clips on disk, by name: {'name', 'path', 'light', 'weather', 'scene'}."""
    clips = {}
    for clip in nexar.read_labels(nexar_dir, SPLIT):
        path = Path(clip['path'])
        if clip['label'] != 'positive' or not path.is_file():
            continue
        labels = {ours: (clip['extra'].get(column) or '').strip() or 'unknown' for ours, column in LABELS.items()}
        clips.setdefault(path.name, {'name': path.name, 'path': str(path), **labels})
    names = sorted(clips)
    half = len(names) // 2
    return [clips[name] for name in (names[:half] if pool == 'compare' else names[half:])]


def pick(clips: list[dict], count: int = CLIPS_PER_POOL) -> list[dict]:
    """`count` clips spread over the labels, always the same ones, by name.

    Each step takes the clip that adds the most label values not picked yet;
    once every value is in, the clip whose values were picked least. The first
    name wins a tie.
    """
    left = sorted(clips, key=lambda clip: clip['name'])
    picked, seen = [], Counter()

    def values(clip):
        return [(label, clip[label]) for label in LABELS]

    while left and len(picked) < count:
        best = min(left, key=lambda clip: (-sum(1 for value in values(clip) if not seen[value]),
                                           sum(seen[value] for value in values(clip))))
        left.remove(best)
        picked.append(best)
        seen.update(values(best))
    return sorted(picked, key=lambda clip: clip['name'])


def picked_clips(nexar_dir: Path, pool: str) -> list[dict]:
    clips = pick(pool_clips(Path(nexar_dir).expanduser(), pool))
    if not clips:
        raise SystemExit(f'no labelled clips on disk for the {pool} pool in {nexar_dir}: '
                         f'run eval/nexar.py fetch --split {SPLIT}')
    if len(clips) < CLIPS_PER_POOL:
        print(f'The {pool} pool has only {len(clips)} clips; all of them are used.')
    return clips


# --- Running a model --------------------------------------------------------

def fingerprint(model_name: str) -> str:
    """Changes with anything that could change a model's answer, so old answers are not reused."""
    settings = [narrative.MODELS[model_name], narrative.PROMPT, narrative.FRAME_LABEL, narrative.MAX_NEW_TOKENS,
                narrative.MAX_GENERATE_SECONDS, narrative.MAX_FRAMES, narrative.MAX_SIDE]
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode('utf-8')).hexdigest()


def _record_path(data: Path, pool: str, model_name: str, clip_name: str) -> Path:
    return data / pool / 'runs' / model_name / f'{Path(clip_name).stem}.json'


def read_record(data: Path, pool: str, model_name: str, clip_name: str) -> dict | None:
    """The cached answer, or None when there is none or it was made with other settings."""
    record = _read_json(_record_path(data, pool, model_name, clip_name))
    if not isinstance(record, dict) or record.get('fingerprint') != fingerprint(model_name):
        return None
    return record


def sample(path: str) -> list:
    """The (seconds, image) pairs the model gets for a clip."""
    import cv2

    import frames

    capture = cv2.VideoCapture(path)
    try:
        if not capture.isOpened():
            raise RuntimeError('the video could not be opened')
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
        box = detection.content_box(capture, detection.frame_indices(frame_count, fps, 1.0, 60))
    finally:
        capture.release()
    sampler = narrative.FrameSampler(frame_count, fps, box)
    frames.scan(path, [sampler])
    if not sampler.frames:
        raise RuntimeError('no frames could be read')
    return sampler.frames


def run(data: Path, nexar_dir: Path, pool: str, model_name: str) -> int:
    clips = picked_clips(nexar_dir, pool)
    todo = [clip for clip in clips if read_record(data, pool, model_name, clip['name']) is None]
    print(f'{model_name}, {pool} pool: {len(clips) - len(todo)} of {len(clips)} clips done before, '
          f'{len(todo)} to run')
    if not todo:
        return 0

    started = time.perf_counter()
    model, reason = narrative.load_model(model_name)
    load_seconds = time.perf_counter() - started
    if model is None:
        raise SystemExit(f'{model_name} cannot run here: {reason}')
    import torch

    failed = 0
    for clip in todo:
        try:
            sampled = sample(clip['path'])
            torch.cuda.reset_peak_memory_stats()
            started = time.perf_counter()
            text = narrative.describe(model, sampled)
            generate_seconds = time.perf_counter() - started
            peak = torch.cuda.max_memory_reserved()
        except Exception as exc:
            failed += 1
            print(f"  {clip['name']}: failed: {exc}", flush=True)
            continue
        _write_json(_record_path(data, pool, model_name, clip['name']), {
            'model': model_name,
            'clip': clip['name'],
            'raw_text': text,
            'load_seconds': round(load_seconds, 2),
            'generate_seconds': round(generate_seconds, 2),
            'peak_gb': round(peak / 2 ** 30, 2),
            'fingerprint': fingerprint(model_name),
        })
        print(f"  {clip['name']}: {generate_seconds:.1f} s", flush=True)
    if failed:
        print(f'{failed} of {len(todo)} clips failed; run the same command again to retry them')
    return 1 if failed else 0


# --- Running the detector ---------------------------------------------------

def _detector_path(data: Path, pool: str, clip_name: str) -> Path:
    return data / pool / DETECTOR / f'{Path(clip_name).stem}.json'


def detector_records(data: Path, pool: str, clip_names: list[str]) -> dict[str, dict]:
    """{clip name: {'clip', 'raw_text'}}; the text is made now, so it follows in_view's wording."""
    found = {}
    for name in clip_names:
        result = _read_json(_detector_path(data, pool, name))
        if isinstance(result, dict):
            found[name] = {'clip': name, 'raw_text': detection.in_view(result) or ''}
    return found


def detect(data: Path, nexar_dir: Path, pool: str, weights: str) -> int:
    """Detection and tracking per clip, as analyze.py runs them for the tags."""
    clips = picked_clips(nexar_dir, pool)
    todo = [clip for clip in clips
            if (_read_json(_detector_path(data, pool, clip['name'])) or {}).get('weights') != Path(weights).name]
    print(f'{DETECTOR}, {pool} pool: {len(clips) - len(todo)} of {len(clips)} clips done before, {len(todo)} to run')
    if not todo:
        return 0

    import analyze
    import tracking

    try:
        model, device = detection.load_model(weights)
    except Exception as exc:
        raise SystemExit(f'the detector cannot run here: {exc}') from None
    failed = 0
    for clip in todo:
        try:
            metadata = analyze.probe_video(clip['path'])
            result = detection.detect(clip['path'], metadata, model=model, device=device, model_name=weights)
            tracks = tracking.track_clip(clip['path'], metadata, model, device, result.get('content_box'))
            result = detection.apply_track_tags(result, tracks)
        except Exception as exc:
            failed += 1
            print(f"  {clip['name']}: failed: {exc}", flush=True)
            continue
        _write_json(_detector_path(data, pool, clip['name']),
                    {**{key: result.get(key) for key in DETECTOR_FIELDS}, 'weights': Path(weights).name})
        print(f"  {clip['name']}: done", flush=True)
    if failed:
        print(f'{failed} of {len(todo)} clips failed; run the same command again to retry them')
    return 1 if failed else 0


# --- The judging sheet ------------------------------------------------------

def statements(text: str) -> list[str]:
    """The text's sentences, without list marks and pieces that hold no letter."""
    found = []
    for line in text.splitlines():
        line = re.sub(r'^\s*(?:[-*\u2022]|\d+[.)])\s+', '', line)
        found += [part.strip() for part in re.split(r'(?<=[.!?])\s+', line)]
    return [part for part in found if any(char.isalpha() for char in part)]


def _records(data: Path, pool: str, clip_names: list[str]) -> dict[str, dict[str, dict]]:
    """{model: {clip name: record}} for every model with a usable answer."""
    found = {}
    for model_name in narrative.MODELS:
        records = {name: record for name in clip_names
                   if (record := read_record(data, pool, model_name, name)) is not None}
        if records:
            found[model_name] = records
    return found


def read_judgements(path: Path) -> list[dict]:
    """The rows with every cell as stripped text."""
    try:
        with path.open(newline='', encoding='utf-8-sig') as handle:
            reader = csv.DictReader(handle)
            missing = [column for column in COLUMNS if column not in (reader.fieldnames or ())]
            if missing:
                raise SystemExit(f'{path}: missing columns: {", ".join(missing)}')
            return [{column: (row[column] or '').strip() for column in COLUMNS} for row in reader]
    except UnicodeDecodeError:
        raise SystemExit(f'{path}: not UTF-8; save it as "CSV UTF-8"') from None


def _statement_key(row: dict) -> tuple:
    return row['model'], row['clip'], row['statement']


def sheet(data: Path, nexar_dir: Path, pool: str) -> int:
    import evidence

    clips = picked_clips(nexar_dir, pool)
    records = _records(data, pool, [clip['name'] for clip in clips])
    if not records:
        raise SystemExit(f'no answers for the {pool} pool yet, or only ones made with older settings: '
                         f'run `run --pool {pool}` first')
    detector = detector_records(data, pool, [clip['name'] for clip in clips])
    if detector:
        records[DETECTOR] = detector
    for model_name, answers in records.items():
        print(f'{model_name}: {len(answers)} of {len(clips)} clips run')

    path = data / pool / JUDGEMENTS
    filled: dict[tuple, list[dict]] = {}
    if path.exists():
        for row in read_judgements(path):
            if row['verdict'] or row['forbidden']:
                filled.setdefault(_statement_key(row), []).append(row)

    rows = []
    for model_name, answers in records.items():
        for clip in clips:
            text = answers[clip['name']]['raw_text'] if clip['name'] in answers else ''
            for number, statement in enumerate(statements(text), start=1):
                row = {'model': model_name, 'clip': clip['name'], 'statement_no': number, 'statement': statement,
                       **{label: clip[label] for label in LABELS}, 'verdict': '', 'forbidden': ''}
                earlier = filled.get(_statement_key(row))
                if earlier:
                    judged = earlier.pop(0)
                    row.update(verdict=judged['verdict'], forbidden=judged['forbidden'])
                rows.append(row)
    dropped = sum(len(earlier) for earlier in filled.values())

    text = io.StringIO()
    writer = csv.DictWriter(text, COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    _write(path, text.getvalue().encode('utf-8-sig'))
    _write_json(data / pool / PICKED, [clip['name'] for clip in clips])

    failed = 0
    for clip in clips:
        target = data / pool / 'sheets' / f"{Path(clip['name']).stem}.jpg"
        try:
            tiles = [(image, evidence.format_timestamp(seconds)) for seconds, image in sample(clip['path'])]
            if evidence.write_sheet(tiles, str(target), max_columns=4, tile_width=480) is None:
                raise RuntimeError('the picture could not be written')
        except Exception as exc:
            failed += 1
            print(f"  {clip['name']}: no contact sheet: {exc}")
    print(f'{len(rows)} statements in {path}, {sum(1 for row in rows if not row["verdict"])} without a verdict')
    if dropped:
        print(f'{dropped} earlier judgements were dropped: their statements are no longer in the answers')
    return 1 if failed else 0


# --- Scoring ----------------------------------------------------------------

def _check_rows(path: Path, rows: list[dict]) -> int:
    """The number of rows without a verdict; a value that is not allowed stops the command.

    The messages name spreadsheet rows (the header is row 1), not clips.
    """
    empty = 0
    for number, row in enumerate(rows, start=2):
        row['verdict'], row['forbidden'] = row['verdict'].lower(), row['forbidden'].lower()
        if row['model'] not in (*narrative.MODELS, DETECTOR):
            raise SystemExit(f'{path}: row {number}: unknown model')
        if row['verdict'] and row['verdict'] not in VERDICTS:
            raise SystemExit(f'{path}: row {number}: verdict must be one of {", ".join(VERDICTS)}')
        if row['forbidden'] not in ('', 'yes', 'no'):
            raise SystemExit(f'{path}: row {number}: forbidden must be yes, no or empty')
        empty += not row['verdict']
    return empty


def _plain(statement: str) -> str:
    """The statement as narrative_rules.clean writes it: no marks, labels or leading times."""
    return narrative_rules._paragraph(statement).casefold()


def published_rows(rows: list[dict], records: list[dict]) -> tuple[list[dict], int]:
    """The judged rows of the sentences clean() keeps, and how many clips keep a summary."""
    judged: dict[tuple, dict] = {}
    # Of two rows with the same sentence, the last one wins: the worse verdict.
    for row in sorted(rows, key=lambda row: (row['forbidden'] == 'yes', row['verdict'] != 'true')):
        judged[row['clip'], _plain(row['statement'])] = row
    found, clips = [], 0
    for record in records:
        summary, _ = narrative_rules.clean(record['raw_text'])
        clips += summary is not None
        for statement in statements(summary or ''):
            row = judged.get((record['clip'], _plain(statement)))
            if row is None:
                raise SystemExit(f"{record['model']}: a published sentence matches no judged statement")
            found.append(row)
    return found, clips


def _table_row(pool: str, model_name: str, text: str, clips_with_text: int, rows: list[dict],
               records: list[dict]) -> str:
    verdicts = Counter(row['verdict'] for row in rows)
    costs = ['n/a'] * 4   # the detector runs in every job anyway
    if model_name != DETECTOR:
        load = [float(record['load_seconds']) for record in records]
        generate = [float(record['generate_seconds']) for record in records]
        costs = [f'{statistics.median(load):.1f}', f'{statistics.median(generate):.1f}',
                 f'{statistics.median(map(sum, zip(load, generate))):.1f}',
                 f"{max(float(record['peak_gb']) for record in records):.1f}"]
    cells = [
        pool, model_name, text, len(records), clips_with_text, len(rows),
        verdicts['true'], verdicts['false'], verdicts['unsure'],
        f"{100 * (verdicts['false'] + verdicts['unsure']) / len(rows):.1f}%" if rows else 'n/a',
        sum(1 for row in rows if row['forbidden'] == 'yes'),
        *costs,
    ]
    return '| ' + ' | '.join(str(cell) for cell in cells) + ' |'


def replace_section(path: Path, lines: list[str]) -> None:
    """Replace the text between START and END, leaving every other byte as it is."""
    try:
        text = path.read_bytes().decode('utf-8')
    except FileNotFoundError:
        raise SystemExit(f'{path}: not found') from None
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise SystemExit(f'{path}: expected one {START} line before one {END} line; fix the markers by hand')
    newline = '\r\n' if '\r\n' in text else '\n'
    head = text[:text.index(START) + len(START)]
    _write(path, (head + newline + newline.join(['', *lines, '']) + newline + text[text.index(END):]).encode('utf-8'))


def score(data: Path, results: Path) -> int:
    """One table for every judged pool. Nothing is written unless all of it is complete."""
    judged = {pool: data / pool / JUDGEMENTS for pool in POOLS if (data / pool / JUDGEMENTS).exists()}
    if not judged:
        raise SystemExit(f'no {JUDGEMENTS} in {data}: run `sheet` first')
    rows = {pool: read_judgements(path) for pool, path in judged.items()}
    empty = sum(_check_rows(judged[pool], rows[pool]) for pool in judged)
    if empty:
        raise SystemExit(f'{empty} rows have an empty verdict: fill in true, false or unsure')

    lines = ['| ' + ' | '.join(TABLE_COLUMNS) + ' |', '|' + '---|' * len(TABLE_COLUMNS)]
    for pool in judged:
        names = _read_json(data / pool / PICKED) or []
        records = _records(data, pool, names)
        detector = detector_records(data, pool, names)
        if records and detector:
            records[DETECTOR] = detector
        expected = Counter((model_name, name, statement) for model_name, answers in records.items()
                           for name, record in answers.items() for statement in statements(record['raw_text']))
        if not records or expected != Counter(_statement_key(row) for row in rows[pool]):
            raise SystemExit(f'the {pool} judgements do not match the cached answers: run sheet again')
        for model_name, answers in records.items():
            own = [row for row in rows[pool] if row['model'] == model_name]
            answered = list(answers.values())
            with_text = sum(1 for record in answered if statements(record['raw_text']))
            if model_name == DETECTOR:
                lines.append(_table_row(pool, model_name, 'in view', with_text, own, answered))
                continue
            published, kept = published_rows(own, answered)
            lines.append(_table_row(pool, model_name, 'raw', with_text, own, answered))
            lines.append(_table_row(pool, model_name, 'published', kept, published, answered))
    replace_section(results, lines)
    print('\n'.join(lines))
    print(f'\nTable written to {results}')
    return 0


# --- Command line -----------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('detect', 'run', 'sheet', 'score'))
    parser.add_argument('--model', choices=tuple(narrative.MODELS), help='run: the model to run')
    parser.add_argument('--weights', default=detection.DEFAULT_MODEL,
                        help='detect: the detector weights (default: detect-2.0.pt in the analyzer folder)')
    parser.add_argument('--pool', choices=POOLS, help='detect/run/sheet: which half of the clips')
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA,
                        help=f'working folder, outside the repo (default {DEFAULT_DATA})')
    parser.add_argument('--nexar', type=Path, default=nexar.DEFAULT_DATA,
                        help=f'detect/run/sheet: Nexar data folder (default {nexar.DEFAULT_DATA})')
    parser.add_argument('--results', type=Path, default=DEFAULT_RESULTS,
                        help=f'score: file whose table is rewritten (default {DEFAULT_RESULTS})')
    args = parser.parse_args(argv)
    if args.command != 'score' and args.pool is None:
        parser.error(f'{args.command} needs --pool')
    if args.command == 'run' and args.model is None:
        parser.error('run needs --model')

    data = check_data(args.data)
    if args.command == 'detect':
        return detect(data, args.nexar, args.pool, args.weights)
    if args.command == 'run':
        return run(data, args.nexar, args.pool, args.model)
    if args.command == 'sheet':
        return sheet(data, args.nexar, args.pool)
    return score(data, args.results)


if __name__ == '__main__':
    sys.exit(main())
