"""Where people talk in a clip, so that the visitor's copy can be silent there.

The finder is Silero VAD (code and model MIT; the model is inside the package,
so nothing is downloaded). It hears that somebody talks, not who or what is
said, and nothing of what it hears is kept but the times.

The settings below were fixed before they were measured on labelled in-car
talk (eval/nina.py voices, eval/RESULTS.md). Do not tune them on that set.

`import voices` needs only the standard library; numpy, torch and silero_vad
are imported by the functions that use them.
"""
from __future__ import annotations

import math

RATE = 16000
# Lower than Silero's own 0.5, with wider edges than its 30 ms: a word that is
# heard is worse than a second of road noise that is missing.
THRESHOLD = 0.3
PAD_MS = 300
JOIN_GAP_SECONDS = 1.0
# The most parts the backend takes for one clip.
MAX_PARTS = 200


class NoVoiceFinder(Exception):
    """silero-vad or torch is not installed, or its model does not load."""


def load():
    """The model, on the CPU: an analysis may be using the GPU."""
    try:
        import silero_vad
        import torch

        torch.set_num_threads(1)
        return silero_vad.load_silero_vad()
    except Exception as exc:
        raise NoVoiceFinder(
            f'the voice finder could not be loaded ({exc}): pip install -r requirements.txt') from exc


def join_parts(parts, gap: float = JOIN_GAP_SECONDS, limit: int = MAX_PARTS) -> list[list[float]]:
    """Parts in order, joined where less than `gap` lies between them.

    Over the limit the nearest ones are joined too: a part is never dropped.
    """
    joined: list[list[float]] = []
    for start, end in sorted(parts):
        if joined and start - joined[-1][1] < gap:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    if len(joined) > limit:
        gaps = sorted(after[0] - before[1] for before, after in zip(joined, joined[1:]))
        # Joins every gap up to this one, so at least as many as needed.
        return join_parts(joined, math.nextafter(gaps[len(joined) - limit - 1], math.inf), limit)
    return joined


def find(samples, model=None) -> list[list[float]]:
    """[[start, end], ...] in seconds where people talk, from mono samples at RATE."""
    import numpy as np

    model = model or load()
    import silero_vad
    import torch

    found = silero_vad.get_speech_timestamps(
        torch.from_numpy(np.array(samples, dtype=np.float32)), model,
        sampling_rate=RATE, threshold=THRESHOLD, speech_pad_ms=PAD_MS)
    parts = join_parts([part['start'] / RATE, part['end'] / RATE] for part in found)
    # Rounded outwards, so that rounding never uncovers a word.
    return [[math.floor(start * 100) / 100, math.ceil(end * 100) / 100] for start, end in parts]
