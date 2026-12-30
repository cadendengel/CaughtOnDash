"""End-to-end analyzer speed, measured the way the worker runs it.

    python eval/speed.py --make-clip PATH
        # a deterministic 120 s, 1920x1080, 30 fps mp4v clip: a textured scene
        # panning 3 px a frame (no cut, no jolt), the same bytes on every run
    python eval/speed.py VIDEO [VIDEO...] --runs N [--analyzer DIR] [--no-detect]
        # runs DIR/analyze.py VIDEO --out-dir TMP N times per video (DIR defaults
        # to this analyzer) and prints one JSON line per video

Each JSON line: video, analyzer_version, device (metadata.detection.device, or
null with --no-detect), runs, analysis_seconds (the median of the result's own
metadata.analysis_seconds), seconds (every run's), wall_seconds (median, with
Python start-up and imports), tags and looks_like_dashcam.

--analyzer points at another checkout's analyzer folder (a `git worktree` of
the base branch) to time the version before a change on the same clip and
host. The environment passes through, so CUDA_VISIBLE_DEVICES=-1 times the
CPU path. Only road sign reading is switched off (ANALYZER_SIGNS=0): it depends
on what the host has installed, and older versions do not have it.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time

ANALYZER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CLIP_SECONDS = 120
CLIP_SIZE = (1920, 1080)
CLIP_FPS = 30
PAN_PIXELS = 3
SEED = 456


def make_clip(path: str, seconds: float = CLIP_SECONDS, width: int = CLIP_SIZE[0],
              height: int = CLIP_SIZE[1], fps: int = CLIP_FPS, pan: int = PAN_PIXELS,
              seed: int = SEED) -> int:
    """Write the speed clip; returns its frame count.

    A blurred random colour texture wide enough that the window panning across
    it never wraps, so there is no seam, cut or jolt for the moments step.
    """
    import cv2
    import numpy as np

    frames = int(round(seconds * fps))
    rng = np.random.default_rng(seed)
    canvas_width = width + pan * frames
    texture = rng.integers(0, 256, (height // 4, canvas_width // 4 + 1, 3), dtype=np.uint8)
    texture = cv2.GaussianBlur(texture, (0, 0), 1.5)
    texture = cv2.resize(texture, (canvas_width + 4, height), interpolation=cv2.INTER_LINEAR)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError(f'could not write {path}')
    try:
        for index in range(frames):
            x = index * pan
            writer.write(np.ascontiguousarray(texture[:, x:x + width]))
    finally:
        writer.release()
    return frames


def run_once(analyzer: str, video: str, extra: list[str] = ()) -> tuple[dict, float]:
    """(the result line, wall seconds) of one analyze.py run. Raises on a failed run."""
    with tempfile.TemporaryDirectory(prefix='speed-') as out_dir:
        started = time.monotonic()
        completed = subprocess.run(
            [sys.executable, os.path.join(analyzer, 'analyze.py'), os.path.abspath(video),
             '--out-dir', out_dir, *extra],
            cwd=analyzer, capture_output=True, text=True, check=False,
            env={**os.environ, 'ANALYZER_SIGNS': '0'})
        wall = time.monotonic() - started
    if completed.returncode != 0:
        tail = '\n'.join(completed.stderr.strip().splitlines()[-10:])
        raise RuntimeError(f'analyze.py exited {completed.returncode} on {video}:\n{tail}')
    lines = completed.stdout.strip().splitlines()
    result = json.loads(lines[-1]) if lines else {}
    if result.get('type') != 'result':
        raise RuntimeError(f'analyze.py printed no result line for {video}')
    return result, wall


def measure(analyzer: str, video: str, runs: int, extra: list[str] = ()) -> dict:
    """One summary line for `runs` runs of one video."""
    results = []
    walls = []
    for _ in range(runs):
        result, wall = run_once(analyzer, video, extra)
        results.append(result)
        walls.append(wall)
    metadata = results[-1]['metadata']
    seconds = [r['metadata']['analysis_seconds'] for r in results]
    return {
        'video': os.path.basename(video),
        'analyzer_version': metadata.get('analyzer_version'),
        'device': (metadata.get('detection') or {}).get('device'),
        'runs': runs,
        'analysis_seconds': round(statistics.median(seconds), 3),
        'seconds': seconds,
        'wall_seconds': round(statistics.median(walls), 3),
        'tags': results[-1].get('tags'),
        'looks_like_dashcam': (metadata.get('classification') or {}).get('looks_like_dashcam'),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Time the analyzer end to end.')
    parser.add_argument('videos', nargs='*', help='Videos to analyse')
    parser.add_argument('--make-clip', metavar='PATH', help='Write the synthetic speed clip and exit')
    parser.add_argument('--runs', type=int, default=3, help='Runs per video (default 3)')
    parser.add_argument('--analyzer', default=ANALYZER,
                        help='Folder holding the analyze.py to time (default: this analyzer)')
    parser.add_argument('--no-detect', action='store_true', help='Pass --no-detect to analyze.py')
    args = parser.parse_args(argv)

    if args.make_clip:
        frames = make_clip(args.make_clip)
        print(json.dumps({'clip': args.make_clip, 'frames': frames}))
        return 0
    if not args.videos:
        parser.error('give at least one VIDEO, or --make-clip PATH')
    if args.runs < 1:
        parser.error('--runs must be at least 1')

    analyzer = os.path.abspath(args.analyzer)
    extra = ['--no-detect'] if args.no_detect else []
    for video in args.videos:
        try:
            line = measure(analyzer, video, args.runs, extra)
        except RuntimeError as exc:
            sys.stderr.write(f'{exc}\n')
            return 1
        print(json.dumps(line), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
