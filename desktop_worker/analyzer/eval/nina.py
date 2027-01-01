"""Measure the moment detector's audio signal against NINA's labelled car sounds.

eval/nexar.py tested the camera-jolt half of a moment and found it fires
every few seconds on ordinary driving, so the sound is what makes a moment.
NINA (Naturalistic IN-vehicle Audio, github.com/axa-rev-research/NINA-Dataset)
labels crash sounds in 212 YouTube dashcam and phone recordings, alongside the
sounds most likely to be mistaken for one: horns, potholes, doors, screams,
tyre skids, music, talking, sirens, rain and hail, and plain driving.

The full audio of each video is measured rather than NINA's trimmed clips:
audio_rises compares each 100 ms peak to the surrounding 3 s, so it needs the
continuous track to behave as it does on real footage.

The first three steps are each resumable:

    python eval/nina.py fetch     # audio only, via yt-dlp, throttled
    python eval/nina.py measure   # audio_rises per video, cached
    python eval/nina.py score     # per-class rates; with Nexar measured, a combined estimate

Two more try the sound model (sounds.py) on the same recordings. They may test
it and never train it, and its settings are not tuned on them:

    python eval/nina.py tag       # scores per 2 s window, cached; needs the sound model
    python eval/nina.py names     # right, wrong and missed names per sound

With `--drives DIR`, `tag` also scores a folder of unlabelled drives, and
`names` then prints how often each sound was named there, as totals only.

One more measures how much of the labelled talk the voice finder (voices.py)
would mute, and how much of the other labelled sounds by mistake:

    python eval/nina.py voices    # shares of seconds; needs silero-vad and torch

With `--drives DIR` it also prints the share muted there, as information only.

Labels come from a clone of the NINA repository (default ~/datasets/nina).
The audio is YouTube content: it stays local and is never redistributed.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import random
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ANALYZER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ANALYZER))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import youtube  # noqa: E402  (eval/ is on the path above)

DEFAULT_DATA = Path.home() / 'datasets' / 'nina'
DEFAULT_NEXAR = Path.home() / 'datasets' / 'nexar'
# Rise over the local median, in dB. 3 is where moments.py starts counting a
# sound; 8 is full strength.
SWEEP_DB = (3, 4, 5, 6, 8, 10, 12)
# A labelled segment's edges are hand-placed; allow this much either side.
SEGMENT_SLACK_SECONDS = 0.5

# The labels that make each named sound of sounds.py right.
SOUND_LABELS = {
    'horn': {'horn'},
    'skid': {'tire'},
    'siren': {'ambulance', 'firetruck', 'police'},
    'impact': {'crash'},
}
# A sound is kept when this share of its judged names is right, and it can only
# be judged on this many names from this many videos.
MIN_PRECISION = 0.7
MIN_JUDGED = 10
MIN_JUDGED_VIDEOS = 3
# `tag` reads this much of a recording at a time.
TAG_PART_SECONDS = 1800

# The voice finder hears this much of the recording around a label as well.
VOICE_CONTEXT_SECONDS = 10
# Other sounds this close to labelled talk are not counted as other sounds.
TALK_MARGIN_SECONDS = 1.0
# Share of the talking time that must be muted.
MIN_TALK_MUTED = 0.9


# --- Labels -----------------------------------------------------------------

def read_labels(labels_dir: Path) -> dict[str, list[dict]]:
    """video id -> [{start, end, cls}], from Audacity label files.

    Lines starting with a backslash are Audacity's frequency ranges for the
    label above, not labels.
    """
    videos = {}
    for path in sorted(labels_dir.glob('*.txt')):
        segments = []
        for line in path.read_text(encoding='utf-8', errors='replace').replace('\r', '\n').splitlines():
            if not line.strip() or line.startswith('\\'):
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
            try:
                start, end = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            segments.append({'start': start, 'end': end, 'cls': parts[2].lower()})
        if segments:
            videos[path.stem] = segments
    return videos


# --- Fetch ------------------------------------------------------------------

def _audio_file(audio_dir: Path, video_id: str) -> Path | None:
    return youtube.media_file(audio_dir, video_id)


def fetch(data: Path, pause: float) -> None:
    youtube.download_all(list(read_labels(data / 'labels')), data / 'audio', data / 'unavailable.json',
                         fmt='bestaudio/best', pause=pause)


# --- Measure ----------------------------------------------------------------

def rises_at_floor(samples) -> list[dict]:
    """Every rise above 0 dB, so thresholds can be swept afterwards."""
    import moments

    floor = moments.AUDIO_MIN_RISE_DB
    moments.AUDIO_MIN_RISE_DB = 0.0
    try:
        return moments.audio_rises(samples)
    finally:
        moments.AUDIO_MIN_RISE_DB = floor


def measure(data: Path) -> None:
    import moments

    cache = data / 'measured'
    cache.mkdir(parents=True, exist_ok=True)
    videos = read_labels(data / 'labels')
    done = 0
    for video_id in videos:
        target = cache / f'{video_id}.json'
        source = _audio_file(data / 'audio', video_id)
        if target.exists() or source is None:
            continue
        samples = moments.read_audio(str(source))
        if samples is None or not len(samples):
            record = {'id': video_id, 'error': 'no audio decoded'}
        else:
            record = {'id': video_id, 'duration': len(samples) / moments.AUDIO_RATE,
                      'rises': [[e['t_seconds'], e['rise_db']] for e in rises_at_floor(samples)]}
        target.write_text(json.dumps(record), encoding='utf-8')
        done += 1
        if done % 20 == 0:
            print(f'  {done} measured', flush=True)
    print(f'Measured {done} new videos.')


# --- Score ------------------------------------------------------------------

def segment_fires(segment: dict, rises: list[list[float]], threshold: float) -> bool:
    lo = segment['start'] - SEGMENT_SLACK_SECONDS
    hi = segment['end'] + SEGMENT_SLACK_SECONDS
    return any(lo <= t <= hi and rise >= threshold for t, rise in rises)


def rate_in(segments: list[dict], rises_by_video: dict, threshold: float) -> float:
    """Rises per second inside the given (video id, segment) spans."""
    seconds = sum(s['end'] - s['start'] for _, s in segments)
    count = sum(1 for vid, s in segments
                for t, rise in rises_by_video[vid] if s['start'] <= t <= s['end'] and rise >= threshold)
    return count / seconds if seconds else 0.0


def strength(value: float, low: float, high: float) -> float:
    if value <= low:
        return 0.0
    if value >= high:
        return 1.0
    return (value - low) / (high - low)


def combined_estimate(rises_by_video: dict, labels: dict, nexar: Path) -> dict | None:
    """Estimated moments per minute of ordinary driving, and share of crashes found.

    Treats sound and jolt as independent: pairs each jolt Nexar measured on
    ordinary driving with the chance, from NINA's driving segments, that a
    sound strong enough to complete the fusion falls within AGREE_SECONDS.
    For crashes, pairs the jolt Nexar measured at the event with the sound
    NINA measured in the crash segment. Independence is an assumption -- a
    real crash makes both at once -- so this bounds, rather than measures,
    the combined behaviour.
    """
    import moments
    import nexar as nexar_eval

    records = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((nexar / 'measured').glob('*.json'))]
    records = [r for r in records if 'error' not in r]
    if not records:
        return None

    def jolt_strength(z):
        return min(strength(z, moments.JOLT_MIN_Z, moments.JOLT_FULL_Z), moments.SINGLE_SIGNAL_MAX)

    def audio_needed(j):
        """Smallest rise (dB) that, with jolt strength j, reaches MIN_SCORE."""
        # 1 - (1-a)(1-j) >= MIN_SCORE  ->  a >= 1 - (1-MIN_SCORE)/(1-j)
        a = 1 - (1 - moments.MIN_SCORE) / (1 - j) if j < 1 else 0.0
        if a > moments.SINGLE_SIGNAL_MAX:
            return None
        a = max(a, 0.0)
        return moments.AUDIO_MIN_RISE_DB + a * (moments.AUDIO_FULL_RISE_DB - moments.AUDIO_MIN_RISE_DB)

    driving = [(vid, s) for vid, segs in labels.items() if vid in rises_by_video for s in segs if s['cls'] == 'driving']
    window = 2 * moments.AGREE_SECONDS
    # For each agreement-sized stretch of ordinary driving, its loudest rise.
    # Measured directly rather than from a rate: one sound spans several
    # 100 ms windows, and counting each as a separate rise overstated how
    # often a sound lands beside a random jolt.
    stretch_peaks = []
    for vid, segment in driving:
        start = segment['start']
        while start + window <= segment['end']:
            stretch_peaks.append(max((rise for t, rise in rises_by_video[vid]
                                      if start <= t < start + window), default=0.0))
            start += window / 4
    stretch_peaks.sort()

    def chance_of_sound(threshold):
        if not stretch_peaks:
            return 0.0
        return (len(stretch_peaks) - bisect.bisect_left(stretch_peaks, threshold)) / len(stretch_peaks)

    false_moments = 0.0
    negative_seconds = 0.0
    for record in records:
        if record['label'] != 'negative':
            continue
        negative_seconds += record['duration']
        for event in nexar_eval.jolt_events(record):
            need = audio_needed(jolt_strength(event['z']))
            if need is None:
                continue
            false_moments += chance_of_sound(max(need, moments.AUDIO_MIN_RISE_DB))

    crash_peaks = [max((rise for t, rise in rises_by_video[vid]
                        if s['start'] - SEGMENT_SLACK_SECONDS <= t <= s['end'] + SEGMENT_SLACK_SECONDS), default=0.0)
                   for vid, segs in labels.items() if vid in rises_by_video for s in segs if s['cls'] == 'crash']
    found = []
    for record in records:
        if record['label'] != 'positive' or record.get('time_of_event') is None:
            continue
        near = [e['z'] for e in nexar_eval.jolt_events(record)
                if abs(e['t_seconds'] - record['time_of_event']) <= moments.AGREE_SECONDS]
        need = audio_needed(jolt_strength(max(near, default=0.0)))
        if need is None or not crash_peaks:
            found.append(0.0)
            continue
        found.append(sum(1 for peak in crash_peaks if peak >= max(need, moments.AUDIO_MIN_RISE_DB)) / len(crash_peaks))

    return {
        'false_moments_per_hour': 3600 * false_moments / negative_seconds if negative_seconds else None,
        'crashes_found': sum(found) / len(found) if found else None,
        'crash_segments': len(crash_peaks),
        'driving_stretches': len(stretch_peaks),
        'sound_by_chance': {db: chance_of_sound(db) for db in SWEEP_DB},
    }


def score(data: Path, nexar: Path) -> None:
    labels = read_labels(data / 'labels')
    rises_by_video = {}
    for path in sorted((data / 'measured').glob('*.json')):
        record = json.loads(path.read_text(encoding='utf-8'))
        if 'error' not in record:
            rises_by_video[record['id']] = record['rises']
    if not rises_by_video:
        raise SystemExit('Nothing measured yet: run `fetch` and `measure` first.')

    by_class = defaultdict(list)
    for vid, segments in labels.items():
        if vid in rises_by_video:
            for segment in segments:
                by_class[segment['cls']].append((vid, segment))

    classes = sorted(by_class, key=lambda c: (c != 'crash', -len(by_class[c])))
    result = {'videos': len(rises_by_video), 'segments': {c: len(v) for c, v in by_class.items()}, 'sweep': []}
    header = '| rise dB >= | ' + ' | '.join(classes) + ' | driving rises/min |'
    print(f"{len(rises_by_video)} videos measured. Share of labelled segments containing a rise:\n")
    print(header)
    print('|' + '---|' * (len(classes) + 2))
    for threshold in SWEEP_DB:
        shares = {c: sum(segment_fires(s, rises_by_video[v], threshold) for v, s in by_class[c]) / len(by_class[c])
                  for c in classes}
        per_minute = 60 * rate_in(by_class.get('driving', []), rises_by_video, threshold)
        result['sweep'].append({'db': threshold, 'shares': shares, 'driving_rises_per_minute': per_minute})
        print(f'| {threshold} | ' + ' | '.join(f'{100 * shares[c]:.0f}%' for c in classes) + f' | {per_minute:.2f} |')
    print('\nSegments per class: ' + ', '.join(f'{c} {len(by_class[c])}' for c in classes))

    estimate = combined_estimate(rises_by_video, labels, nexar)
    result['combined'] = estimate
    if estimate:
        print(f"\nCombined with Nexar's jolts (assuming the two are independent), at the current thresholds:")
        print(f"  estimated false moments per hour of ordinary driving: {estimate['false_moments_per_hour']:.2f}")
        print(f"  estimated share of crashes that would make a moment:   {100 * estimate['crashes_found']:.1f}% "
              f"(from {estimate['crash_segments']} crash segments)")
        print('  chance a 2 s stretch of ordinary driving holds a sound of at least: ' +
              ', '.join(f"{db} dB {100 * p:.0f}%" for db, p in estimate['sound_by_chance'].items()) +
              f" ({estimate['driving_stretches']} stretches)")
    (data / 'score.json').write_text(json.dumps(result, indent=2), encoding='utf-8')


# --- Named sounds -----------------------------------------------------------

def _scored(model, path: Path) -> tuple[float, list]:
    """(duration, windows) of a recording, read in parts: one of NINA's runs for ten hours.

    Each part is a second longer than the step to the next, so the windows
    continue across parts as they would in one piece.
    """
    import moments
    import sounds

    seconds, windows, offset = 0.0, [], 0
    while True:
        samples = moments.read_audio(str(path), sounds.RATE, start=offset, seconds=TAG_PART_SECONDS + 1)
        # Up to a second is the overlap with the part before, already scored.
        if samples is None or (offset and len(samples) <= sounds.RATE):
            break
        seconds = offset + len(samples) / sounds.RATE
        windows += [[offset + start, scored] for start, scored in sounds.scores(model, samples)]
        if len(samples) < (TAG_PART_SECONDS + 1) * sounds.RATE:
            break
        offset += TAG_PART_SECONDS
    return seconds, windows


def _tag_into(cache: Path, files: dict[str, Path]) -> None:
    """Score each file's windows with the sound model into cache/<name>.json; resumable."""
    import numpy as np

    import sounds

    todo = {name: path for name, path in files.items() if not (cache / f'{name}.json').exists()}
    print(f'{len(files)} files; {len(todo)} to tag.', flush=True)
    if not todo:
        return
    if shutil.which('ffmpeg') is None:
        raise SystemExit('ffmpeg is not on PATH.')
    model, reason = sounds.load_model()
    if model is None:
        raise SystemExit(f'{reason}: run fetch-weights first.')
    # Silence must name nothing; if it does, no other number here means anything.
    if sounds.name_sounds(sounds.scores(model, np.zeros(12 * sounds.RATE, dtype=np.float32)), sounds.CLASSES):
        raise SystemExit('The sound model names sounds in silence; not tagging.')
    cache.mkdir(parents=True, exist_ok=True)
    for name, path in todo.items():
        duration, windows = _scored(model, path)
        record = ({'id': name, 'duration': duration, 'windows': windows} if windows
                  else {'id': name, 'error': 'no audio decoded'})
        (cache / f'{name}.json').write_text(json.dumps(record), encoding='utf-8')
    print(f'Tagged {len(todo)} new files.')


def _drive_files(drives: Path) -> dict[str, Path]:
    """Only finished files (a download still running has another suffix), and
    each once: the same drive can be there under two names."""
    unique = {}
    for path in sorted(drives.iterdir()):
        if path.suffix.lower() in youtube.MEDIA_SUFFIXES:
            with path.open('rb') as file:
                unique.setdefault(hashlib.file_digest(file, 'sha256').digest(), path)
    return {path.stem: path for path in unique.values()}


def tag(data: Path, drives: Path | None) -> None:
    found = {video_id: _audio_file(data / 'audio', video_id) for video_id in read_labels(data / 'labels')}
    _tag_into(data / 'tagged', {name: path for name, path in found.items() if path})
    if drives:
        _tag_into(data / 'tagged-drives', _drive_files(drives))


def _tagged(cache: Path) -> dict[str, dict]:
    records = (json.loads(path.read_text(encoding='utf-8')) for path in sorted(cache.glob('*.json')))
    return {record['id']: record for record in records if 'error' not in record}


def _overlaps(start: float, segment: dict) -> bool:
    import sounds

    return start < segment['end'] and start + sounds.WINDOW_SECONDS > segment['start']


def count_names(sound: str, tagged: dict[str, dict], labels: dict[str, list[dict]]) -> dict:
    """Right, wrong, not judged and missed names of one sound over the labelled videos.

    A name is judged by its strongest window: right when that overlaps a
    matching label, wrong when it overlaps only other labels, and not judged
    where nothing is labelled, because the labels have gaps. A matching label
    is missed when no window naming the sound overlaps it.
    """
    import sounds

    counts = {'right': 0, 'wrong': 0, 'not_judged': 0, 'missed': 0, 'labelled': 0}
    videos = set()
    for video_id, record in tagged.items():
        segments = labels.get(video_id, [])
        matching = [s for s in segments if s['cls'] in SOUND_LABELS[sound]]
        runs = sounds.named_runs(record['windows'], sound)
        for run in runs:
            strongest = max(run, key=lambda window: window[1])[0]
            touched = [s for s in segments if _overlaps(strongest, s)]
            if not touched:
                counts['not_judged'] += 1
                continue
            videos.add(video_id)
            counts['right' if any(s in matching for s in touched) else 'wrong'] += 1
        starts = [start for run in runs for start, _ in run]
        counts['labelled'] += len(matching)
        counts['missed'] += sum(1 for s in matching if not any(_overlaps(start, s) for start in starts))
    return {**counts, 'videos': len(videos)}


def verdict(counts: dict) -> str:
    judged = counts['right'] + counts['wrong']
    if judged < MIN_JUDGED or counts['videos'] < MIN_JUDGED_VIDEOS:
        return 'too few to judge'
    return 'passes' if counts['right'] / judged >= MIN_PRECISION else 'below the bar'


def names(data: Path) -> None:
    import sounds

    tagged = _tagged(data / 'tagged')
    if not tagged:
        raise SystemExit('Nothing tagged yet: run `fetch` and `tag` first.')
    labels = read_labels(data / 'labels')
    print(f'{len(tagged)} videos tagged, a sound is named at {sounds.NAMED_SCORE} or more.\n')
    print('| sound | right | wrong | right share | missed | labelled | not judged | videos judged | result |')
    print('|---|---|---|---|---|---|---|---|---|')
    for sound in sounds.CLASSES:
        c = count_names(sound, tagged, labels)
        judged = c['right'] + c['wrong']
        share = f"{100 * c['right'] / judged:.0f}%" if judged else 'n/a'
        print(f"| {sound} | {c['right']} | {c['wrong']} | {share} | {c['missed']} | {c['labelled']} "
              f"| {c['not_judged']} | {c['videos']} | {verdict(c)} |")

    drives = _tagged(data / 'tagged-drives')
    hours = sum(record['duration'] for record in drives.values()) / 3600
    if hours:
        print(f'\nUnlabelled drives: {len(drives)} files, {hours:.2f} hours. Names, right or not:\n')
        print('| sound | names | per hour | files with one |')
        print('|---|---|---|---|')
        for sound in sounds.CLASSES:
            found = [len(sounds.named_runs(record['windows'], sound)) for record in drives.values()]
            print(f'| {sound} | {sum(found)} | {sum(found) / hours:.1f} | {sum(1 for n in found if n)} |')


# --- Muted voices -----------------------------------------------------------

def _merged(spans, gap: float = 0.0) -> list[list[float]]:
    import voices

    return voices.join_parts(spans, gap, limit=sys.maxsize)


def _seconds_in(spans, parts) -> float:
    """Seconds of `spans` that lie inside `parts`; neither list overlaps itself."""
    return sum(max(0.0, min(end, stop) - max(start, begin)) for start, end in spans for begin, stop in parts)


def split_talk(segments: list[dict]) -> tuple[list, dict[str, list]]:
    """(talk spans, {other class: spans}) of one recording.

    A few labels have a backslash or the next label's time stuck to their
    name, so only the leading letters count.
    """
    spans = defaultdict(list)
    for segment in segments:
        if segment['end'] > segment['start']:
            name = re.match('[a-z]*', segment['cls'])[0]
            spans[name].append([segment['start'], segment['end']])
    talk = _merged(spans.pop('talking', []))
    near = [[start - TALK_MARGIN_SECONDS, end + TALK_MARGIN_SECONDS] for start, end in talk]
    others = {}
    for name, found in spans.items():
        kept = [span for span in found if not _seconds_in([span], near)]
        if kept:
            others[name] = _merged(kept)
    return talk, others


def likely_range(per_video: list[tuple[float, float]], rounds: int = 10_000) -> tuple[float, float]:
    """95% range of the muted share when whole recordings are drawn again; [(muted, labelled), ...]."""
    draw = random.Random(0)
    shares = []
    for _ in range(rounds):
        picked = draw.choices(per_video, k=len(per_video))
        shares.append(sum(muted for muted, _ in picked) / sum(labelled for _, labelled in picked))
    shares.sort()
    return shares[int(rounds * 0.025)], shares[int(rounds * 0.975)]


def _muted_near(path: Path, spans: list, model) -> list | None:
    """What the finder mutes around the spans, or None when the sound cannot be read."""
    import moments
    import voices

    windows = _merged([max(0.0, start - VOICE_CONTEXT_SECONDS), end + VOICE_CONTEXT_SECONDS] for start, end in spans)
    muted = []
    for start, end in windows:
        samples = moments.read_audio(str(path), voices.RATE, start=start, seconds=end - start)
        if samples is None:
            return None
        muted += [[start + begin, start + stop] for begin, stop in voices.find(samples, model)]
    return _merged(muted)


def voices_trial(data: Path, drives: Path | None) -> None:
    import moments
    import voices

    if shutil.which('ffmpeg') is None:
        raise SystemExit('ffmpeg is not on PATH.')
    model = voices.load()
    talk_seen, others_seen, unread = [], defaultdict(list), 0
    for video_id, segments in read_labels(data / 'labels').items():
        path = _audio_file(data / 'audio', video_id)
        if path is None:
            continue
        talk, others = split_talk(segments)
        every = _merged(talk + [span for spans in others.values() for span in spans])
        muted = _muted_near(path, every, model)
        if muted is None:
            unread += 1
            continue
        if talk:
            talk_seen.append((_seconds_in(talk, muted), _seconds_in(talk, talk), len(talk)))
        for name, spans in others.items():
            others_seen[name].append((_seconds_in(spans, muted), _seconds_in(spans, spans), len(spans)))
        if others:
            spans = _merged(span for found in others.values() for span in found)
            others_seen['all other sounds'].append((_seconds_in(spans, muted), _seconds_in(spans, spans), len(spans)))
    if not talk_seen:
        raise SystemExit('No labelled talk could be read: run `fetch` first.')

    print(f'{unread} recordings could not be read.\n')
    print('| labelled sound | recordings | parts | seconds | muted |')
    print('|---|---|---|---|---|')
    for name, rows in [('talk', talk_seen), *sorted(others_seen.items(), key=lambda row: -len(row[1]))]:
        muted, seconds, parts = (sum(column) for column in zip(*rows))
        print(f'| {name} | {len(rows)} | {parts} | {seconds:.0f} | {100 * muted / seconds:.1f}% |')
    share = sum(row[0] for row in talk_seen) / sum(row[1] for row in talk_seen)
    low, high = likely_range([row[:2] for row in talk_seen])
    print(f'\nTalk: likely range {100 * low:.0f}% to {100 * high:.0f}%; '
          f'{sum(1 for row in talk_seen if not row[0])} recordings missed completely; '
          f"{'passes' if share >= MIN_TALK_MUTED else 'below the bar'}.")

    if drives:
        seconds = muted = 0.0
        files = 0
        for path in _drive_files(drives).values():
            samples = moments.read_audio(str(path), voices.RATE)
            if samples is None or not samples.any():
                continue
            files += 1
            seconds += len(samples) / voices.RATE
            muted += sum(end - start for start, end in voices.find(samples, model))
        if seconds:
            print(f'Unlabelled drives with sound: {files} files, {seconds / 3600:.2f} hours, '
                  f'{100 * muted / seconds:.1f}% muted, right or not.')


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('command', choices=('fetch', 'measure', 'score', 'tag', 'names', 'voices'))
    parser.add_argument('--data', type=Path, default=DEFAULT_DATA)
    parser.add_argument('--nexar', type=Path, default=DEFAULT_NEXAR)
    parser.add_argument('--pause', type=float, default=8.0, help='fetch: seconds between downloads')
    parser.add_argument('--drives', type=Path, help='tag, voices: also use the drives in this folder')
    args = parser.parse_args(argv)
    if args.command == 'fetch':
        fetch(args.data, args.pause)
    elif args.command == 'measure':
        measure(args.data)
    elif args.command == 'tag':
        tag(args.data, args.drives)
    elif args.command == 'names':
        names(args.data)
    elif args.command == 'voices':
        voices_trial(args.data, args.drives)
    else:
        score(args.data, args.nexar)


if __name__ == '__main__':
    main()
