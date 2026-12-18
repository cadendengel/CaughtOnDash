"""Collision risk from a learned video model: BADAS-Open over 2 s windows.

moments.py finds candidates from sound and camera jolt only. This module adds
a learned signal: Nexar's BADAS-Open (ViT-L, Apache 2.0), which reads 16
frames -- 2 s at its 8 fps -- and gives the probability that a collision is
coming. A window starts every second, so the clip becomes a risk curve, and
the curve's peaks become events in the shape moments.py uses
({'t_seconds', 'strength', ...}). Peaks are *candidates*: the threshold and
ramp below are first guesses, to be tuned with the evaluation harness (t6).
BADAS anticipates collisions, so a peak can come shortly before the impact.

The model is optional. `import risk` needs only the standard library and
moments.py (which imports no numpy, cv2 or torch at module level): torch and
badas are imported inside load_risk_model only, so CI and CPU or Mac hosts
without requirements-risk.txt are unaffected.

load_risk_model checks, in this order, and stops at the first failure:
1. badas imports (`from badas.inference import BADAS`) -- else 'badas package
   not installed'. Checked first so a host with neither badas nor torch (CI)
   reports the missing package, not CUDA.
2. torch imports and torch.cuda.is_available() -- else 'CUDA not available'.
   Checked before loading because BADAS itself silently falls back to CPU,
   where a ViT-L per window is too slow, and so a CPU host never downloads
   the weights.
3. BADAS.from_pretrained('nexar-ai/BADAS-Open') -- else 'weights could not be
   loaded: <error>' (for example the gated repo's 401 before `hf auth login`).
An OSError while importing counts as not installed: on Windows a DLL blocked
by Application Control raises OSError rather than ImportError.

badas 1.1.3 documents the call the card names. Two additions: the model is
loaded with BADASConfig(quiet=True) and predict_video is called with
quiet=True, because BADAS otherwise prints progress to stdout, and the
analyzer's stdout is its one-JSON-object-per-line protocol with the worker.

predict_video's `stride` counts *sampled* frames at the model's target_fps
(read from the checkpoint; 8 by default), not video frames, so the stride is
RISK_STRIDE_SECONDS * target_fps, falling back to 8 fps when the model has no
usable target_fps. Each prediction's 'timestamp' is the *end* of its window,
and 'probability' is badas's smoothed probability; both are used as given.
"""

from __future__ import annotations

import math

from moments import _ramp

RISK_MODEL_NAME = 'badas-open'
RISK_MODEL_REPO = 'nexar-ai/BADAS-Open'

# BADAS-Open reads 16 frames at 8 fps: a 2 s window. One starts every second.
RISK_WINDOW_SECONDS = 2.0
RISK_STRIDE_SECONDS = 1.0
# The sampling rate badas uses when the checkpoint names none (model_fps).
DEFAULT_MODEL_FPS = 8.0

# A peak counts from this probability; its strength reaches 1 here. The model
# card's own example flags prob > 0.8. To be tuned with the t6 harness.
RISK_MIN_PROB = 0.5
RISK_FULL_PROB = 0.9

# Of two peaks closer than this, only the higher is kept.
RISK_MIN_SEPARATION_SECONDS = 3.0


# --- Pure peak finding ------------------------------------------------------

def risk_peaks(curve: list[dict]) -> list[dict]:
    """Local maxima of a risk curve as events, sorted by time.

    A run of equal values counts as one point, so a flat plateau gives one
    peak at its first sample; the ends of the curve count as lower.
    """
    points = sorted(curve, key=lambda p: p['t_seconds'])
    runs = []  # [first point, prob] for each run of equal probabilities
    for point in points:
        if runs and point['risk_prob'] == runs[-1][1]:
            continue
        runs.append((point, point['risk_prob']))

    found = []
    for i, (point, prob) in enumerate(runs):
        if prob < RISK_MIN_PROB:
            continue
        before = runs[i - 1][1] if i > 0 else -math.inf
        after = runs[i + 1][1] if i + 1 < len(runs) else -math.inf
        if prob > before and prob > after:
            found.append({'t_seconds': float(point['t_seconds']), 'risk_prob': float(prob)})

    peaks = []
    for peak in sorted(found, key=lambda p: (-p['risk_prob'], p['t_seconds'])):
        if any(abs(peak['t_seconds'] - kept['t_seconds']) < RISK_MIN_SEPARATION_SECONDS
               for kept in peaks):
            continue
        peak['strength'] = round(_ramp(peak['risk_prob'], RISK_MIN_PROB, RISK_FULL_PROB), 3)
        peaks.append(peak)
    return sorted(peaks, key=lambda p: p['t_seconds'])


# --- The model's curve ------------------------------------------------------

def _number(value) -> float | None:
    """A finite float, or None for anything else (None, NaN, text, a bool)."""
    if value is None or isinstance(value, (bool, str, bytes)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _stride_frames(model) -> int:
    """RISK_STRIDE_SECONDS in the model's sampled frames (badas's stride unit)."""
    fps = _number(getattr(model, 'target_fps', None))
    if fps is None or fps <= 0:
        fps = DEFAULT_MODEL_FPS
    return max(1, round(RISK_STRIDE_SECONDS * fps))


def risk_curve(model, path: str) -> list[dict]:
    """The model's per-window collision probability over the clip, by time.

    Predictions without a usable timestamp or a probability in [0, 1] are
    skipped. Errors from the model itself propagate; find() catches them.
    """
    curve = []
    for row in model.predict_video(path, stride=_stride_frames(model), quiet=True) or []:
        if not isinstance(row, dict):
            continue
        t = _number(row.get('timestamp'))
        p = _number(row.get('probability'))
        if t is None or p is None or t < 0 or not 0.0 <= p <= 1.0:
            continue
        curve.append({'t_seconds': round(t, 2), 'risk_prob': round(p, 3)})
    return sorted(curve, key=lambda point: point['t_seconds'])


def find(path: str, model) -> tuple[list[dict], list[dict]]:
    """(curve, peaks) for the clip. Never raises: on any error, ([], [])."""
    try:
        curve = risk_curve(model, path)
        return curve, risk_peaks(curve)
    except Exception:  # the caller (analyze.py) logs that risk produced nothing
        return [], []


# --- Loading the model ------------------------------------------------------

def load_risk_model():
    """(model, None) when BADAS-Open loads on CUDA, else (None, reason).

    Never raises. The checks run in the order the module docstring gives.
    """
    try:
        from badas.inference import BADAS, BADASConfig
    except (ImportError, OSError):
        return None, 'badas package not installed'
    try:
        import torch
    except (ImportError, OSError):
        return None, 'CUDA not available'
    try:
        cuda = bool(torch.cuda.is_available())
    except Exception:
        cuda = False
    if not cuda:
        return None, 'CUDA not available'
    try:
        return BADAS.from_pretrained(RISK_MODEL_REPO, config=BADASConfig(quiet=True)), None
    except Exception as exc:
        return None, 'weights could not be loaded: ' + str(exc)
