"""Object detection over sampled video frames.

Kept separate from analyze.py so the metadata path stays usable on a machine
without the ML dependencies installed, and so this module can be imported and
exercised on its own.

Model: yolo26s trained on BDD100K, a real driving dataset (Hugging Face
shravanda/yolo26-bdd100k, saved as detect-2.0.pt). It replaced the
COCO-trained yolov8n, which had two measured failures on our own footage:
it invented non-driving classes (airplane, boat at conf 0.35) and it missed
vehicles in snow badly enough to flip the dashcam verdict -- two winter clips
scored a road-object share of 0.21 and 0.08 and were classified "not dashcam".
The same clips score 0.71 and 0.67 here. The driving vocabulary is also why the
hallucinations cannot recur: there is no airplane class to predict.

Two signals, not one. Detection answers "what is in frame"; egomotion answers
"is the camera moving the way a camera bolted to a car moves". Neither is
sufficient alone -- an empty rural road contains nothing to detect, and a clip
of gridlock barely moves -- so the dashcam verdict takes either.
"""

from __future__ import annotations

import math
import os
import sys
from collections import defaultdict
from typing import Callable, Iterable

# Default model, resolved next to this file rather than by bare name. The COCO
# weights could be a bare filename because ultralytics downloads those on
# demand; these are custom weights that no one can fetch for us, so the path
# has to be real. Absolute, because the worker sets its own working directory
# and a relative name silently resolved against it (that is how a stray
# yolov8n.pt ended up in backend/).
#
# Only the basename of this is recorded in the result metadata: the full path
# is a local detail that differs per host, and it would otherwise be written
# into the stored metadata of every video analysed.
DEFAULT_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'detect-2.0.pt')

# BDD checkpoints abbreviate two class names. Every consumer downstream --
# tags, events, the feed -- has been reading the COCO spellings since milestone
# 3, so the labels are renamed at the boundary: this change swaps the detector,
# not the API. Also mapped: 'pedestrian' -> 'person', which some BDD
# checkpoints use, so re-pointing DEFAULT_MODEL at a different one does not
# silently change the output vocabulary.
CLASS_ALIASES = {
    'motor': 'motorcycle',
    'bike': 'bicycle',
    'pedestrian': 'person',
}

# Below this, detections are more noise than signal on dashcam footage.
# 0.35, down from 0.5.
#
# Measured on a real night-time dashcam clip: at 0.5 the model saw one car in
# four sampled frames and the footage was classified as "not dashcam". The
# cars were there and scoring 0.3-0.5 -- dark, wet road, headlight glare -- so
# a 0.5 gate discarded them. At 0.35 the same clip reports cars, a person and
# a traffic light, and classifies correctly.
#
# Checked against the negative case too: a portrait video of a teddy bear
# stays at zero road objects at 0.35, 0.25 and every density tried, so this
# buys sensitivity without inventing road scenes.
DEFAULT_CONFIDENCE = 0.35

# One frame per second is plenty: dashcam scenes change slowly, and sampling
# every frame would multiply cost ~25x for almost no additional information.
DEFAULT_SAMPLE_FPS = 1.0

# One frame a second leaves a 5-second clip judged on four frames, where a
# single detection moves the road-object share by 25 points and the dashcam
# verdict can turn on one frame. Short clips get sampled densely enough for
# the share to mean something; long ones are unaffected, since they already
# exceed this from duration alone.
MIN_SAMPLED_FRAMES = 8

# Hard ceiling regardless of duration. A 30 minute clip at 1 fps would be 1800
# inferences, which is minutes of work on a CPU-only host. Sampling is spread
# across the whole video rather than truncated, so a long clip is still covered
# end to end, just more coarsely.
DEFAULT_MAX_FRAMES = 300

# A class must appear in at least this share of sampled frames to become a tag.
# Filters out single-frame false positives without losing brief real events.
MIN_FRAME_SHARE = 0.05

# The share of sampled frames that earns a tag 'throughout': an object may be
# missing from at most a tenth of them.
THROUGHOUT_SHARE = 0.9

# Classes that indicate a road scene. 'person' is deliberately excluded: people
# appear in road footage and in everything else, so it carries no signal here.
# 'rider' is excluded for the same reason, and 'train' because a train is rail,
# not road -- footage shot from or of a train is exactly the false positive this
# signal exists to avoid.
#
# 'traffic sign' replaces COCO's 'stop sign' and is doing real work: it is the
# strongest signal on the winter clips, present in 16 of 24 sampled frames on
# winter-kose-2 where cars were visible in only 5.
ROAD_CLASSES = frozenset({
    'car', 'truck', 'bus', 'motorcycle', 'bicycle', 'traffic light', 'traffic sign',
})

# A road object must be present in at least this share of sampled frames. A car
# glimpsed once is a parked car in the background; a car in most frames is the
# road ahead.
DASHCAM_ROAD_SHARE = 0.5

# --- Egomotion -------------------------------------------------------------
#
# What makes footage dashcam footage is not only what it sees but how it moves.
# A camera fixed to a moving vehicle produces a flow field that radiates from a
# focus on the horizon, and that is true of an empty road, which the object
# signal cannot describe at all: two clips in our corpus contain no detectable
# object in any frame and were judged "not dashcam" for the whole of detect-2.0.
#
# The sign is deliberately discarded. A rear-facing camera, and a vehicle
# reversing, produce the same field converging inward instead of outward --
# measured at -0.975 against +0.974 on the same clip played backwards. Scoring
# the signed value would reject every rear-facing dashcam.
EGOMOTION_MIN_RADIALITY = 0.70

# Radial consistency alone is not enough, and this threshold is what does most
# of the work. A slow synthetic zoom scored 0.998 radiality -- higher than any
# real dashcam clip -- on 0.51 pixels per frame, and an aerial drone shot
# scored 0.87 on 1.67, because a drone flying forward is radial in exactly the
# way a car is. What separates them is speed: the two clips that depend on
# egomotion alone (empty roads, no object to count) move 3.7 and 8.9 pixels
# per frame, against 1.67 and 1.73 for the drone and a cycling helmet camera.
#
# 2.5 sits between those, with roughly 40% margin either side. That is a real
# margin but a small sample -- 14 driving clips and 11 others -- so treat this
# as the number to revisit first if either kind of mistake shows up.
EGOMOTION_MIN_PIXELS = 2.5

# Flow is measured between adjacent frames, not between the samples: at road
# speed a second of travel moves features tens of metres and sparse tracking
# loses them entirely.
EGOMOTION_MIN_VECTORS = 10
EGOMOTION_MIN_RADIUS = 30.0     # ignore points near the focus, where direction is noise
EGOMOTION_MIN_VECTOR_PIXELS = 0.4   # and points that did not really move


# Letterbox / pillarbox padding. Two clips in the corpus are 1280x854 with
# roughly 260 black rows and 320 black columns around a smaller image, and the
# padding is not cosmetic: judged whole-frame they read as night footage
# (brightness 59, 54% of pixels near-black) when the actual content is bright
# daylight (brightness 109). The detector also spends part of every inference
# on the bars, and orientation is derived from the padded dimensions.
#
# Padding is identified by being CONSTANT, not by being dark. A night clip is
# 84% near-black pixels, so darkness alone would crop real content; a row of
# real footage changes between frames and a black bar does not.
LETTERBOX_LEVEL = 12          # a pixel this dark is background, not content
LETTERBOX_MAX_SHARE = 0.45    # never crop away more than this much of a side
# Below this, padding is not worth acting on. Real letterboxing here is 30% of
# the frame; the incidental finds were a 2-pixel column and a 16-pixel band,
# where cropping changes nothing and the only effect is a needless difference
# between the frame the detector sees and the file on disk.
LETTERBOX_MIN_SHARE = 0.03


def _constant_dark_edges(frames) -> tuple[int, int, int, int]:
    """Rows and columns of padding, as (top, bottom, left, right)."""
    import numpy as np

    greys = [cv2_grey(frame) for frame in frames]
    height, width = greys[0].shape

    # A band is padding only if it is dark in EVERY sampled frame. The max is
    # used rather than the mean: one headlight in an otherwise black row means
    # the row carries content.
    dark_rows = np.ones(height, dtype=bool)
    dark_cols = np.ones(width, dtype=bool)
    for grey in greys:
        if grey.shape != (height, width):
            return (0, 0, 0, 0)
        dark_rows &= grey.max(axis=1) <= LETTERBOX_LEVEL
        dark_cols &= grey.max(axis=0) <= LETTERBOX_LEVEL

    def leading(mask):
        count = 0
        for value in mask:
            if not value:
                break
            count += 1
        return count

    top = leading(dark_rows)
    bottom = leading(dark_rows[::-1])
    left = leading(dark_cols)
    right = leading(dark_cols[::-1])

    # Only edges count. A dark band in the middle of the frame is content.
    if top + bottom >= height * LETTERBOX_MAX_SHARE:
        top = bottom = 0
    if left + right >= width * LETTERBOX_MAX_SHARE:
        left = right = 0

    # Ignore trims too small to matter.
    if top + bottom < height * LETTERBOX_MIN_SHARE:
        top = bottom = 0
    if left + right < width * LETTERBOX_MIN_SHARE:
        left = right = 0
    return top, bottom, left, right


def cv2_grey(frame):
    import cv2
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def content_box(capture, indices, samples: int = 5) -> dict | None:
    """Where the real image sits inside a padded frame, or None if unpadded.

    Sampled across the clip rather than taken from one frame: a fade-in or a
    tunnel would make a single frame look entirely like padding.
    """
    frames = []
    for index in indices[:: max(1, len(indices) // samples)][:samples]:
        capture.set(1, index)  # cv2.CAP_PROP_POS_FRAMES
        ok, frame = capture.read()
        if ok:
            frames.append(frame)

    if len(frames) < 2:
        return None

    top, bottom, left, right = _constant_dark_edges(frames)
    if not any((top, bottom, left, right)):
        return None

    height, width = frames[0].shape[:2]
    return {
        'x': left,
        'y': top,
        'width': width - left - right,
        'height': height - top - bottom,
        'padded_width': width,
        'padded_height': height,
    }


def crop_to_content(frame, box: dict | None):
    """Trim a frame to its content box. A no-op when there is no padding."""
    if not box:
        return frame
    return frame[box['y']:box['y'] + box['height'], box['x']:box['x'] + box['width']]


# --- Conditions -------------------------------------------------------------
#
# Half the corpus is titled by visibility rather than content -- "Whiteout
# conditions", "Night drive, high beams everywhere", "Low winter sun" -- and the
# analyzer described all of them as "car, traffic sign, truck". These are
# histogram statistics over frames already decoded and already cropped, so they
# cost nothing beyond the arithmetic.
#
# Measured on the 18-clip corpus, brightness separates with a wide margin:
# night clips run 17-51 and daylight clips 85-119, with nothing between. The
# threshold sits in that gap rather than near either group.
LOW_LIGHT_BRIGHTNESS = 65.0

# Dusk (42) and night (17-32) are not separable by brightness alone here -- a
# night clip full of streetlights outscores an overcast dusk -- so both get the
# one label that is true of each rather than a guess about which.
#
# Fog washes contrast out while staying bright. The one clip titled "Whiteout
# conditions" measures 55.8 contrast against 67-80 for every other daylight
# clip. One positive example is thin evidence, so this is deliberately the
# single strongest discriminator rather than a combination tuned to fit it.
#
# It is reported as what it measures -- low contrast -- not as fog. The first
# production run called an overcast highway "fog" at 58.6, 2.8 from the
# whiteout clip's 55.8; a threshold moved between two points would only fit
# them. Fog, falling snow and a flat overcast sky all wash contrast out, and
# the summary says so instead of choosing one.
FOG_MAX_CONTRAST = 62.0
LOW_CONTRAST_MEANING = 'low contrast (fog, snow or an overcast sky)'


def frame_appearance(frame) -> tuple[float, float, float]:
    """Brightness, contrast and saturation for one frame."""
    import cv2
    import numpy as np

    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    saturation = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)[:, :, 1]
    return float(np.mean(grey)), float(np.std(grey)), float(np.mean(saturation))


def summarize_conditions(appearances: Iterable[tuple[float, float, float]]) -> dict:
    """What the footage looked like, as conditions a person would name.

    Medians across the clip: a tunnel, or one frame of oncoming headlights,
    should not decide what the whole video was like.
    """
    import statistics

    rows = list(appearances)
    if not rows:
        return {'conditions': [], 'brightness': 0.0, 'contrast': 0.0, 'saturation': 0.0}

    brightness = statistics.median(row[0] for row in rows)
    contrast = statistics.median(row[1] for row in rows)
    saturation = statistics.median(row[2] for row in rows)

    conditions = []
    if brightness < LOW_LIGHT_BRIGHTNESS:
        conditions.append('low light')
    elif contrast < FOG_MAX_CONTRAST:
        # Only checked in daylight. A dark clip is low-contrast because it is
        # dark, which says nothing about fog.
        conditions.append('low contrast')

    return {
        'conditions': conditions,
        'brightness': round(brightness, 1),
        'contrast': round(contrast, 1),
        'saturation': round(saturation, 1),
    }


def frame_pair_radiality(first, second) -> tuple[float, float] | None:
    """How radial the motion between two adjacent frames is, and how fast.

    Returns (radiality, median pixels moved), or None when the pair carries too
    little trackable texture to say anything -- a blown-out sky or a tunnel
    wall should abstain rather than vote zero.

    Radiality is the median agreement between each motion vector and the
    direction away from the focus, mapped to [0, 1] by absolute value so that
    inward (rear-facing, reversing) and outward (forward) score alike.
    """
    import cv2
    import numpy as np

    grey_first = cv2.cvtColor(first, cv2.COLOR_BGR2GRAY)
    grey_second = cv2.cvtColor(second, cv2.COLOR_BGR2GRAY)

    points = cv2.goodFeaturesToTrack(
        grey_first, maxCorners=300, qualityLevel=0.01, minDistance=8)
    if points is None:
        return None

    moved, status, _ = cv2.calcOpticalFlowPyrLK(grey_first, grey_second, points, None)
    if moved is None:
        return None

    tracked = status.reshape(-1) == 1
    start = points.reshape(-1, 2)[tracked]
    end = moved.reshape(-1, 2)[tracked]
    if len(start) < EGOMOTION_MIN_VECTORS:
        return None

    height, width = grey_first.shape
    # The focus is approximated by the frame centre. Fitting it per clip would
    # be more correct -- a camera mounted off-centre, or a bend in the road,
    # moves it -- but the approximation already separates driving from walking
    # by a wide margin, and a bad fit fails quietly in a way a fixed centre
    # does not.
    focus = np.array([width / 2.0, height / 2.0])

    vectors = end - start
    radial = start - focus
    radius = np.linalg.norm(radial, axis=1)
    speed = np.linalg.norm(vectors, axis=1)

    usable = (radius > EGOMOTION_MIN_RADIUS) & (speed > EGOMOTION_MIN_VECTOR_PIXELS)
    if usable.sum() < EGOMOTION_MIN_VECTORS:
        return None

    alignment = (vectors[usable] * radial[usable]).sum(axis=1) / (
        radius[usable] * speed[usable])
    return abs(float(np.median(alignment))), float(np.median(speed[usable]))


def summarize_egomotion(pairs: Iterable[tuple[float, float]]) -> dict:
    """Reduce per-pair scores to one verdict for the clip.

    The median, not the mean: a few frames of a wiper crossing the lens or a
    car passing close should not drag the clip's score, and they are exactly
    the frames that produce wild values.
    """
    import statistics

    scored = [pair for pair in pairs if pair is not None]
    if not scored:
        return {
            'radiality': 0.0,
            'pixels_per_frame': 0.0,
            'pairs_measured': 0,
            'looks_like_driving': False,
        }

    radiality = statistics.median(value for value, _ in scored)
    pixels = statistics.median(speed for _, speed in scored)
    return {
        'radiality': round(radiality, 3),
        'pixels_per_frame': round(pixels, 2),
        'pairs_measured': len(scored),
        'looks_like_driving': (
            radiality >= EGOMOTION_MIN_RADIALITY and pixels >= EGOMOTION_MIN_PIXELS),
    }


def resolve_device() -> str:
    """Pick the best available accelerator. GPU is a bonus, never a requirement."""
    try:
        import torch
    except ImportError:
        return 'cpu'

    if torch.cuda.is_available():
        return 'cuda'

    # getattr because older torch builds have no mps attribute at all.
    mps = getattr(torch.backends, 'mps', None)
    if mps is not None and mps.is_available():
        return 'mps'

    return 'cpu'


def frame_indices(frame_count: int, fps: float, sample_fps: float, max_frames: int) -> list[int]:
    """Which frame numbers to sample, spread evenly across the video."""
    if frame_count <= 0:
        return []

    if fps <= 0:
        fps = 30.0  # a guess is better than sampling nothing

    wanted = max(1, int(math.ceil((frame_count / fps) * sample_fps)))
    # Floor for short clips; never more frames than the video has.
    wanted = max(wanted, min(MIN_SAMPLED_FRAMES, frame_count))
    wanted = min(wanted, max_frames, frame_count)

    if wanted == 1:
        return [0]

    step = (frame_count - 1) / (wanted - 1)
    return sorted({int(round(i * step)) for i in range(wanted)})


def _frame_seconds(index: int, metadata: dict) -> float:
    """Where a frame sits in the video, in seconds."""
    fps = metadata.get('fps') or 0.0
    if fps <= 0:
        return 0.0
    return round(index / fps, 2)


def build_events(
    kept: dict[str, int],
    appearances: dict[str, list[float]],
    best_confidence: dict[str, float],
    tags: list[str],
) -> list[dict]:
    """One event per detected label, at the moment it was first seen.

    Deliberately first-appearance rather than every sighting. Sampling is
    sparse -- roughly one frame a second -- so a run of appearances is a series
    of guesses about what happened between samples, while "a car was on screen
    at 0:14" is something that was actually observed. One honest marker per
    label beats a dense timeline that implies continuous tracking.

    This is not incident detection. It says what was visible and when, which is
    enough to jump to the relevant part of a clip, and claims nothing about
    whether anything happened.
    """
    events = []
    for label in tags:
        times = appearances.get(label) or []
        if not times:
            continue

        first = min(times)
        events.append({
            'timestamp_seconds': first,
            'label': label,
            'description': f'{label} first seen',
            'confidence': round(best_confidence.get(label, 0.0), 3),
            # How many sampled frames it appeared in, so a viewer can tell a
            # passing glimpse from a constant presence.
            'frames_seen': kept.get(label, len(times)),
            'last_seen_seconds': max(times),
        })

    return sorted(events, key=lambda event: (event['timestamp_seconds'], event['label']))


def load_model(model_name: str = DEFAULT_MODEL):
    """(model, device), refusing to fall back to other weights.

    A missing custom checkpoint is a deployment mistake, not a runtime
    condition to paper over. Falling back to COCO weights here would produce
    plausible-looking results under the detect-2.0 version string, and the
    requeue-outdated pass would mark the corpus current on a model it never
    actually ran.
    """
    from ultralytics import YOLO

    if not os.path.exists(model_name):
        raise RuntimeError(
            f'Detection weights not found: {model_name}. These are custom '
            'weights and are not downloaded automatically -- see the "Model '
            'weights" section of analyzer/README.md.')
    device = resolve_device()
    weights = _tagged(YOLO(model_name), model_name)
    # The size the checkpoint was trained at, read once: the .pt predicts at it
    # through its overrides, but a TensorRT engine does not know it.
    imgsz = _checkpoint_imgsz(weights)
    model = weights
    if device == 'cuda' and os.environ.get('ANALYZER_TENSORRT') == '1':
        try:
            model = _tensorrt_model(YOLO, weights, model_name, imgsz)
        except Exception as error:
            # Never fail a job because the optional engine is unavailable.
            message = ' '.join(str(error).split())
            print(f'TensorRT engine unavailable: {message}; using '
                  f'{os.path.basename(model_name)}', file=sys.stderr)
    _set_imgsz(model, imgsz)
    return model, device


def _tagged(model, path: str):
    """Remember which file `model` was loaded from, for metadata.detection.model."""
    try:
        model._analyzer_weights = os.path.basename(path)
    except Exception:
        pass
    return model


def _checkpoint_imgsz(weights):
    """The training imgsz a loaded .pt records, or None."""
    args = (getattr(weights, 'overrides', None)
            or getattr(getattr(weights, 'model', None), 'args', None) or {})
    return args.get('imgsz') if hasattr(args, 'get') else None


def _set_imgsz(model, imgsz) -> None:
    """Remember the size `model` should predict at, for predict_imgsz."""
    try:
        model._analyzer_imgsz = imgsz
    except Exception:
        pass


def predict_imgsz(model) -> dict:
    """{'imgsz': n} for model.predict when load_model recorded one, else {}.

    A model not made by load_model (a test fake, a caller's own model) keeps
    its current predict arguments.
    """
    imgsz = getattr(model, '_analyzer_imgsz', None)
    return {'imgsz': imgsz} if imgsz else {}


def _tensorrt_model(YOLO, weights, model_name: str, imgsz):
    """A fp16 TensorRT engine for this GPU, built beside the weights on first use.

    Engines belong to one GPU and one TensorRT version, so the name carries
    both and a change of either builds a new file instead of loading a stale one.
    """
    import re

    import tensorrt
    import torch

    slug = re.sub(r'[^a-z0-9]+', '-', torch.cuda.get_device_name(0).lower())
    stem = os.path.splitext(model_name)[0]
    engine = f'{stem}.{slug}.trt{tensorrt.__version__}.engine'

    if not os.path.exists(engine):
        # A build that failed once (it can take minutes to fail, e.g. out of
        # memory) is not retried on every load: the marker records the reason
        # and deleting it allows a new attempt.
        marker = engine + '.failed'
        if os.path.exists(marker):
            try:
                with open(marker, encoding='utf-8') as handle:
                    reason = ' '.join(handle.read().split())
            except (OSError, ValueError):
                reason = ''
            raise RuntimeError(
                f'an earlier build failed ({reason or "unknown"}); '
                f'delete {os.path.basename(marker)} to retry')
        try:
            _build_engine(weights, stem, engine, imgsz)
        except Exception as error:
            try:
                with open(marker, 'w', encoding='utf-8') as handle:
                    handle.write(' '.join(str(error).split()))
            except OSError:
                pass   # the marker is only an optimisation; never fail the job
            raise

    return _tagged(YOLO(engine, task='detect'), engine)


def _build_engine(weights, stem: str, engine: str, imgsz) -> None:
    # Build at the size the checkpoint was trained at: an engine at another
    # size would change what the model sees.
    if not imgsz:
        raise RuntimeError('the checkpoint does not record its training imgsz')
    built = weights.export(
        format='engine', half=True, dynamic=True, batch=BATCH_SIZE, imgsz=imgsz)
    if not isinstance(built, str):
        built = f'{stem}.engine'
    os.replace(built, engine)


# Frames handed to model.predict at once. Per-frame calls left the GPU about 18%
# busy; 16 cropped 1080p frames are about 100 MB, safe on an 8 GB card. Read at
# flush time, so a test can patch it.
BATCH_SIZE = 16


class DetectionSampler:
    """A frames.scan consumer: detection, appearance and egomotion per sample.

    Wants every sampled index and the frame after it. Each sampled frame is
    cropped, measured, paired with its cropped neighbour for egomotion when
    that arrives, and queued; the queue goes to model.predict BATCH_SIZE frames
    at a time, and each result is matched back to its sampled index in order.
    Call finish() after the pass to predict the last partial batch.
    """

    def __init__(self, indices, model, *, confidence: float, device: str,
                 box: dict | None, metadata: dict):
        self._sampled_indices = set(indices)
        self._wanted = self._sampled_indices | {index + 1 for index in indices}
        self.last_index = max(indices) + 1
        self.model = model
        self.confidence = confidence
        self.device = device
        self.half = device == 'cuda'
        self.box = box
        self.metadata = metadata

        # Highest confidence seen per class, and how many sampled frames it appeared in.
        self.frames_with_class: dict[str, int] = defaultdict(int)
        self.best_confidence: dict[str, float] = defaultdict(float)
        # When each label was actually on screen, in seconds.
        self.appearances: dict[str, list[float]] = defaultdict(list)
        # One entry per sampled frame that had a readable neighbour.
        self.egomotion_pairs: list[tuple[float, float] | None] = []
        # Brightness/contrast/saturation per sampled frame, for the conditions.
        self.appearances_seen: list[tuple[float, float, float]] = []
        self.sampled = 0
        self._queue: list[tuple[int, object]] = []
        self._previous: tuple[int, object] | None = None

    def wants(self, index: int) -> bool:
        return index in self._wanted

    def take(self, index: int, frame) -> None:
        cropped = crop_to_content(frame, self.box)

        # The neighbour of the last sample. It has to be the adjacent frame:
        # samples are a second apart, too far at road speed for anything to
        # track between them. Checked before the sample handling below, since
        # on a short clip one frame is both a neighbour and a sample.
        previous, self._previous = self._previous, None
        if previous is not None and previous[0] == index - 1:
            self.egomotion_pairs.append(frame_pair_radiality(previous[1], cropped))

        if index in self._sampled_indices:
            self.appearances_seen.append(frame_appearance(cropped))
            self.sampled += 1
            self._queue.append((index, cropped))
            self._previous = (index, cropped)
            if len(self._queue) >= BATCH_SIZE:
                self._flush()

    def finish(self) -> None:
        """Predict whatever is still queued."""
        if self._queue:
            self._flush()

    def _flush(self) -> None:
        batch, self._queue = self._queue, []
        results = list(self.model.predict(
            [frame for _, frame in batch], conf=self.confidence, device=self.device,
            half=self.half, verbose=False, **predict_imgsz(self.model)))
        if len(results) != len(batch):
            # Zipping a short list would shift every later label onto the wrong time.
            raise RuntimeError(
                f'The detector returned {len(results)} results for {len(batch)} frames.')

        for (index, _), prediction in zip(batch, results):
            seen_in_frame: set[str] = set()
            for box in prediction.boxes:
                raw = prediction.names[int(box.cls)]
                label = CLASS_ALIASES.get(raw, raw)
                score = float(box.conf)
                seen_in_frame.add(label)
                self.best_confidence[label] = max(self.best_confidence[label], score)

            for label in seen_in_frame:
                self.frames_with_class[label] += 1
                self.appearances[label].append(_frame_seconds(index, self.metadata))


def detect(
    video_path: str,
    metadata: dict,
    *,
    model_name: str = DEFAULT_MODEL,
    confidence: float = DEFAULT_CONFIDENCE,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    max_frames: int = DEFAULT_MAX_FRAMES,
    on_progress: Callable[[int], None] | None = None,
    model=None,
    device: str | None = None,
) -> dict:
    """Run detection over sampled frames.

    Returns a dict with `tags`, `counts`, and diagnostic fields. Raises on a
    genuine failure; the caller turns that into an exit code. An already loaded
    `model` is used as given (with `device`, or the best available one);
    otherwise the weights at `model_name` are loaded.
    """
    import cv2

    import frames

    if model is None:
        model, loaded_device = load_model(model_name)
        device = device or loaded_device
    else:
        device = device or resolve_device()

    # The file actually loaded: a TensorRT engine when one was used.
    loaded = getattr(model, '_analyzer_weights', None)
    if isinstance(loaded, str):
        model_name = loaded

    indices = frame_indices(
        metadata.get('frame_count', 0), metadata.get('fps', 0.0), sample_fps, max_frames)
    if not indices:
        return _empty_result(model_name, device, confidence, 0)

    capture = cv2.VideoCapture(video_path)
    if not capture.isOpened():
        raise RuntimeError(f'Could not reopen the video for detection: {video_path}')

    # Padding is found once and applied to every frame: it does not move, and
    # probing it per frame would cost a decode for no information. Everything
    # downstream -- detection, egomotion, orientation -- then sees the image
    # rather than the bars around it. These few seeks are the only ones:
    # the samples themselves are read in one forward pass below.
    try:
        content_area = content_box(capture, indices)
    finally:
        capture.release()

    sampler = DetectionSampler(
        indices, model, confidence=confidence, device=device, box=content_area,
        metadata=metadata)

    # The last batch is predicted after the pass ends, and a truncated file
    # ends the pass early, so the pass reports at most 99 and 100 comes last.
    reported = [-1]

    def report(percent: int) -> None:
        if on_progress is not None and percent > reported[0]:
            reported[0] = percent
            on_progress(percent)

    frames.scan(video_path, [sampler], on_progress=lambda pct: report(min(pct, 99)))
    sampler.finish()
    report(100)

    return result_from(sampler, indices, content_area, model_name=model_name, device=device,
                       confidence=confidence)


def result_from(sampler: DetectionSampler | None, indices: list[int], content_area: dict | None, *,
                model_name: str = DEFAULT_MODEL, device: str, confidence: float = DEFAULT_CONFIDENCE) -> dict:
    """detect()'s result from a sampler that has been fed and finish()ed.

    Shared with analyze.py, which feeds the sampler in its own pass alongside
    the other steps. With no indices (sampler None) it is the empty result.
    Raises when no sampled frame could be read.
    """
    if sampler is None or not indices:
        return _empty_result(model_name, device, confidence, 0)

    sampled = sampler.sampled
    frames_with_class = sampler.frames_with_class
    best_confidence = sampler.best_confidence

    if sampled == 0:
        raise RuntimeError('Could not read any frames from the video for detection.')

    # Keep classes that show up often enough to be believable.
    threshold = max(1, math.ceil(sampled * MIN_FRAME_SHARE))
    kept = {label: count for label, count in frames_with_class.items() if count >= threshold}

    # Most frequent first: the tags a person would lead with.
    tags = sorted(kept, key=lambda label: (-kept[label], label))

    return {
        'tags': tags,
        'events': build_events(kept, sampler.appearances, best_confidence, tags),
        'counts': {label: kept[label] for label in tags},
        'confidence': {label: round(best_confidence[label], 3) for label in tags},
        'discarded': sorted(set(frames_with_class) - set(kept)),
        'egomotion': summarize_egomotion(sampler.egomotion_pairs),
        'appearance': summarize_conditions(sampler.appearances_seen),
        # Present only when the video was padded, so a reader can tell the
        # analyzer looked at a smaller image than the file's dimensions.
        'content_box': content_area,
        'frames_sampled': sampled,
        'frames_requested': len(indices),
        'partial': is_partial(sampled, len(indices)),
        'model': os.path.basename(model_name),
        'device': device,
        'confidence_threshold': confidence,
        'batch_size': BATCH_SIZE,
        'half': device == 'cuda',
    }


def apply_track_tags(result: dict, tracks_result: dict | None) -> dict:
    """A copy of `result` whose tags are the labels with a confirmed track.

    The 5% frame-share rule lets a rare repeated false positive through and
    drops a real but brief vehicle on a long clip. A confirmed track (several
    sightings of one object at 5 fps) is a better test. Without tracking
    (tracks_result missing or not available) the frame-share tags stand and
    tag_basis says so.

    `counts` stays the per-frame counts detect() computed: the dashcam verdict
    was calibrated on those shares and must not move.
    """
    if not isinstance(tracks_result, dict) or tracks_result.get('available') is not True:
        return {**result, 'tag_basis': 'frame_share'}

    confirmed: dict[str, list[dict]] = {}
    for track in tracks_result.get('tracks') or []:
        if track.get('confirmed') and track.get('observations'):
            confirmed.setdefault(str(track['label']), []).append(track)

    tags = sorted(confirmed, key=lambda label: (-len(confirmed[label]), label))
    counts = result.get('counts') or {}
    old_events = {event['label']: event for event in result.get('events') or []
                  if event.get('label')}
    old_confidence = result.get('confidence') or {}

    events = []
    confidence = {}
    for label in tags:
        observations = [o for track in confirmed[label] for o in track['observations']]
        # The label's first confirmed track starts at its earliest observation.
        first_track = min(confirmed[label], key=lambda t: t['observations'][0]['t_seconds'])
        starts = [first_track['observations'][0]['t_seconds']]
        ends = [max(o['t_seconds'] for o in confirmed_track['observations'])
                for confirmed_track in confirmed[label]]
        best = [o.get('confidence') or 0.0 for o in observations]
        old = old_events.get(label)
        if old:
            starts.append(old['timestamp_seconds'])
            ends.append(old.get('last_seen_seconds', old['timestamp_seconds']))
            best.append(old.get('confidence') or 0.0)
        best.append(old_confidence.get(label) or 0.0)
        confidence[label] = round(max(best), 3)
        events.append({
            'timestamp_seconds': min(starts),
            'label': label,
            'description': f'{label} first seen',
            'confidence': confidence[label],
            'frames_seen': counts.get(label, 0),
            'last_seen_seconds': max(ends),
        })

    return {
        **result,
        'tags': tags,
        'events': sorted(events, key=lambda event: (event['timestamp_seconds'], event['label'])),
        'confidence': confidence,
        'track_counts': {label: len(confirmed[label]) for label in tags},
        'tag_basis': 'tracks',
    }


def _empty_result(model_name: str, device: str, confidence: float, sampled: int) -> dict:
    return {
        'tags': [],
        'events': [],
        'counts': {},
        'confidence': {},
        'discarded': [],
        'egomotion': summarize_egomotion([]),
        'appearance': summarize_conditions([]),
        'frames_sampled': sampled,
        'frames_requested': 0,
        'partial': False,
        'model': os.path.basename(model_name),
        'device': device,
        'confidence_threshold': confidence,
    }


def is_partial(frames_sampled, frames_requested) -> bool:
    """True when fewer than half of the requested frames could be decoded.

    A truncated or damaged file decodes only a few of the frames asked for, and
    every share computed against the few that did decode is overstated. None or
    a missing value counts as 0, so a result without frames_requested is never
    partial.
    """
    sampled = frames_sampled or 0
    requested = frames_requested or 0
    return requested > 0 and sampled * 2 < requested


def orientation_of(metadata: dict, detection: dict | None = None) -> str:
    """Landscape or portrait, from the content rather than the container.

    A padded video reports the padded shape, which is not the shape of the
    footage: pillarboxing can make landscape content sit in a squarer frame,
    and orientation is a hard gate on the dashcam verdict.
    """
    box = (detection or {}).get('content_box')
    if box and box.get('width') and box.get('height'):
        width, height = box['width'], box['height']
    else:
        width = metadata.get('width') or 0
        height = metadata.get('height') or 0

    if width <= 0 or height <= 0:
        return 'unknown'
    if width > height:
        return 'landscape'
    if height > width:
        return 'portrait'
    return 'square'


def classify_footage(metadata: dict, detection: dict) -> dict:
    """Does this look like dashcam footage?

    A heuristic, and reported as one: the signals it was derived from are
    returned alongside the verdict so a human can disagree with it. Landscape
    orientation is required -- dashcams are fixed and wide, portrait video is
    almost always a phone held by a person -- and then either of two
    independent pieces of evidence will do:

    - road objects present across most of the video. A mounted camera pointed
      at a road sees vehicles and traffic furniture continuously.
    - forward (or rearward) egomotion. A camera fixed to a moving vehicle
      moves the whole scene in a way a handheld one does not.

    Either, not both, because the two fail in opposite situations and the
    corpus contains both failures. An empty rural road has no object to count
    and scored 0.97 radiality; a clip of gridlock is full of cars and scored
    0.07, because the vehicle is barely moving. Requiring both would have
    rejected each of them, and requiring egomotion alone -- as the original
    plan proposed -- would have broken the gridlock clip, which classifies
    correctly today.

    The cost of `or` is that a false positive on either signal is now enough.
    Measured against 11 non-driving clips (walking, hiking, cycling, panning,
    static), none reach the egomotion threshold; the closest is a cycling
    helmet camera at 0.51 against a threshold of 0.70, which is the case to
    watch.
    """
    counts = detection.get('counts') or {}
    sampled = max(1, detection.get('frames_sampled') or 0)

    road_shares = {
        label: counts[label] / sampled
        for label in counts
        if label in ROAD_CLASSES
    }
    strongest = max(road_shares.values(), default=0.0)
    orientation = orientation_of(metadata, detection)
    egomotion = detection.get('egomotion') or {}

    has_road_scene = strongest >= DASHCAM_ROAD_SHARE
    is_driving = bool(egomotion.get('looks_like_driving'))
    is_landscape = orientation == 'landscape'
    looks_like_dashcam = is_landscape and (has_road_scene or is_driving)

    if looks_like_dashcam and has_road_scene and is_driving:
        reason = 'road objects across most frames and camera moving with the road'
    elif looks_like_dashcam and is_driving:
        # The case the object signal cannot describe, so say so plainly.
        reason = 'camera moving with the road, though few road objects were detected'
    elif looks_like_dashcam:
        reason = 'road objects across most frames, landscape orientation'
    elif not is_landscape:
        # Orientation is the hard gate, so it leads -- but a portrait clip full
        # of cars and one of a living room fail for different reasons, and the
        # reason string is what a human reads when disagreeing with the verdict.
        evidence = ('road objects present' if has_road_scene
                    else 'road objects present intermittently' if road_shares
                    else 'no road objects detected')
        reason = f'{evidence}, but orientation is {orientation}'
    elif not road_shares:
        reason = 'no road objects detected and no consistent camera motion'
    else:
        reason = 'road objects present but only intermittently, and no consistent camera motion'

    return {
        'looks_like_dashcam': looks_like_dashcam,
        'reason': reason,
        'orientation': orientation,
        'road_classes_detected': sorted(road_shares),
        'strongest_road_class_share': round(strongest, 3),
        'egomotion': {
            'radiality': egomotion.get('radiality', 0.0),
            'pixels_per_frame': egomotion.get('pixels_per_frame', 0.0),
            'looks_like_driving': is_driving,
        },
    }


def _partial(detection: dict) -> bool:
    # Results from older code have no 'partial' key: work it out from the counts.
    partial = detection.get('partial')
    if partial is None:
        partial = is_partial(detection.get('frames_sampled'),
                             detection.get('frames_requested'))
    return partial


def _leading(detection: dict) -> list[tuple[str, str]]:
    """The first four tags, each with 'throughout', 'briefly' or ''."""
    counts = detection.get('counts') or {}
    partial = _partial(detection)
    leading = []
    for label in (detection.get('tags') or [])[:4]:
        # A tag chosen from tracks can be missing from the per-frame counts.
        share = counts.get(label, 0) / max(1, detection.get('frames_sampled') or 0)
        # Shares of a partial result are measured against too few frames to
        # support "throughout".
        leading.append((label, 'throughout' if share >= THROUGHOUT_SHARE and not partial
                        else 'briefly' if share < 0.2 else ''))
    return leading


def in_view(detection: dict) -> str | None:
    """One plain sentence on what the detector saw, or None when it saw nothing.

    It follows the summary model's sentences, from the tags and shares summarize
    uses. It says only that something is in view, never what it does. The plural
    needs two confirmed tracks of the label; without track counts it is singular.
    """
    tracks = detection.get('track_counts') or {}
    groups: dict[str, list[tuple[str, bool]]] = {'throughout': [], '': [], 'briefly': []}
    for label, qualifier in _leading(detection):
        many = (tracks.get(label) or 0) >= 2
        if many:
            name = 'people' if label == 'person' else label + ('es' if label.endswith('s') else 's')
        else:
            name = f"{'an' if label[0] in 'aeiou' else 'a'} {label}"
        groups[qualifier].append((name, many))

    parts = []
    for qualifier, items in groups.items():
        if not items:
            continue
        names = _listed([name for name, _ in items])
        if qualifier:
            verb = 'are' if len(items) > 1 or items[0][1] else 'is'
            parts.append(f'{names} {verb} in view {qualifier}')
        else:
            there = f"there {'are' if items[0][1] else 'is'} {names}"
            parts.append(there if parts else f'{there} in view')
    if not parts:
        return None
    sentence = ', and '.join(parts) if len(parts) < 3 else f'{parts[0]}, {parts[1]}, and {parts[2]}'
    return f'{sentence[0].upper()}{sentence[1:]}.'


def _listed(names: list[str]) -> str:
    if len(names) < 3:
        return ' and '.join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def summarize(metadata: dict, detection: dict) -> str:
    """A factual sentence built only from what was actually detected.

    Deliberately says "clip", not "dashcam clip". Whether the footage is from a
    dashcam is a conclusion, not an observation -- and calling a portrait video
    of a teddy bear a dashcam clip is exactly the kind of unfounded claim this
    analyzer exists to avoid. See classify_footage for the actual signal.
    """
    size = f"{metadata['width']}x{metadata['height']}"
    duration = metadata.get('duration_seconds') or 0
    minutes, seconds = divmod(int(duration), 60)
    length = f'{minutes}m {seconds:02d}s' if minutes else f'{seconds}s'

    # Conditions lead when there are any: "shot in low light" is the first
    # thing a person says about a night clip, and on a clip with nothing
    # detectable it is the only thing the analyzer can honestly offer.
    conditions = (detection.get('appearance') or {}).get('conditions') or []
    described = [LOW_CONTRAST_MEANING if c == 'low contrast' else c for c in conditions]
    shot_in = f' Shot in {" and ".join(described)}.' if conditions else ''

    partial_note = (
        f" Only {detection.get('frames_sampled') or 0} of "
        f"{detection.get('frames_requested') or 0} requested frames could be "
        'read, so the file may be truncated or damaged.'
    ) if _partial(detection) else ''

    counts = detection.get('counts') or {}
    if not counts and not detection.get('tags'):
        return (f'{size} clip, {length}. No recognisable objects were '
                f'detected in the sampled frames.{shot_in}{partial_note}')

    detected = ', '.join(f'{label} ({qualifier})' if qualifier else label
                         for label, qualifier in _leading(detection))
    return (f'{size} clip, {length}. Detected across '
            f"{detection['frames_sampled']} sampled frames: {detected}.{shot_in}"
            f'{partial_note}')
