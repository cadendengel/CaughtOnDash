"""Sounds in the clip that can be named, with their time: "possible horn at 0:12".

The model is EfficientAT's mn10_as (sounds_model.py; code MIT, weights from the
same project's release). It scores ten seconds of sound against the 527
AudioSet classes. Only the classes in CLASSES are ever read: the model also
knows speech, a child and other words about people, and those scores are
dropped in `scores` before anything else sees them.

The settings below were fixed before the model was tried on labelled in-car
sounds (eval/nina.py, eval/RESULTS.md). That set may test and never train, so
do not tune them on it.

The model is optional. `import sounds` needs only the standard library and
moments.py; numpy and torch are imported by the functions that use them.
"""

from __future__ import annotations

import math
from pathlib import Path

import moments

MODEL_FILE = 'sounds-mn10-as.pt'

RATE = 32000
WINDOW_SECONDS = 2
STEP_SECONDS = 1
# Every window is padded with silence to this length. Given a bare 2 s, the
# model scores everything near 1.0, even silence.
INPUT_SECONDS = 10
NAMED_SCORE = 0.5
MAX_ITEMS = 50
BATCH = 16

# AudioSet class numbers. A sound's score is the highest of its classes.
CLASSES = {
    'horn': (308, 318),               # vehicle horn; air horn, truck horn
    'skid': (312, 313),               # skidding; tire squeal
    'siren': (396, 323, 324, 325),    # siren; police car, ambulance, fire engine
    'impact': (469,),                 # smash, crash
}


# The sounds that passed the trial; the others are never reported.
NAMED = ('siren',)


# --- Pure naming ------------------------------------------------------------

def named_runs(windows: list, sound: str) -> list[list[tuple[float, float]]]:
    """Runs of neighbouring windows that name `sound`, as [(start, score), ...] each.

    windows is what `scores` returns: [start, {sound: score}] in time order.
    """
    runs, previous = [], None
    for start, scored in windows:
        score = scored.get(sound, 0.0)
        if not score >= NAMED_SCORE:   # also refuses NaN
            continue
        if previous is None or start - previous > STEP_SECONDS:
            runs.append([])
        runs[-1].append((start, score))
        previous = start
    return runs


def name_sounds(windows: list, names, limit: int | None = MAX_ITEMS) -> list[dict]:
    """One item per run, timed at the centre of its strongest window, by time.

    Over the limit, the strongest are kept.
    """
    items = []
    for sound in names:
        for run in named_runs(windows, sound):
            start, score = max(run, key=lambda window: window[1])
            items.append({'sound': sound, 't_seconds': round(start + WINDOW_SECONDS / 2, 2),
                          'score': round(score, 3)})
    items = sorted(items, key=lambda item: -item['score'])[:limit]
    return sorted(items, key=lambda item: item['t_seconds'])


def window_starts(sample_count: int) -> list[int]:
    """Window starts in seconds; the last window reaches the end of the sound."""
    if sample_count <= 0:
        return []
    beyond = sample_count / RATE - WINDOW_SECONDS
    return list(range(0, max(0, math.ceil(beyond / STEP_SECONDS)) + 1, STEP_SECONDS))


# --- The model --------------------------------------------------------------

def load_model():
    """(model, None), or (None, reason). Never downloads: fetch-weights does that."""
    path = Path(__file__).resolve().parent / MODEL_FILE
    if not path.is_file():
        return None, 'sound model not installed'
    try:
        import torch

        import sounds_model
    except (ImportError, OSError):
        return None, 'torch not installed'
    try:
        return sounds_model.load(str(path), 'cuda' if torch.cuda.is_available() else 'cpu'), None
    except Exception as exc:
        return None, 'sound model could not be loaded: ' + (str(exc) or type(exc).__name__)


def scores(model, samples) -> list[list]:
    """[start second, {sound: score}] for each window of mono samples at RATE."""
    import numpy as np
    import torch

    device = next(model.parameters()).device
    starts = window_starts(len(samples))
    windows = []
    for first in range(0, len(starts), BATCH):
        batch = starts[first:first + BATCH]
        waves = np.zeros((len(batch), INPUT_SECONDS * RATE), dtype=np.float32)
        for row, start in enumerate(batch):
            piece = samples[start * RATE:(start + WINDOW_SECONDS) * RATE]
            waves[row, :len(piece)] = piece
        with torch.inference_mode():
            found = torch.sigmoid(model(torch.from_numpy(waves).to(device))).cpu().tolist()
        for start, row in zip(batch, found):
            windows.append([start, {sound: round(max(row[i] for i in numbers), 4)
                                    for sound, numbers in CLASSES.items()}])
    return windows


def find(path: str) -> dict:
    """The private result: {'available': True, 'items': [...]}, or why there is none.

    An error in the model propagates; analyze.sounds_stage reports it.
    """
    model, reason = load_model()
    if model is None:
        return {'available': False, 'reason': reason}
    samples = moments.read_audio(path, RATE)
    if samples is None or not len(samples):
        return {'available': False, 'reason': 'no sound could be read'}
    return {'available': True, 'items': name_sounds(scores(model, samples), NAMED)}
