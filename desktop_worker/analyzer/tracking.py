"""Linking detections over time: the same car in consecutive frames is one track.

detection.detect() counts hits on frames a second apart and never says that a
box in one frame is the object in the next. This module does: a greedy IoU
tracker (ByteTrack-style association without its low-score second pass), fed
by track_clip(), which reads the video in order at up to 5 fps.

Only the standard library is imported at module level; numpy, OpenCV and the
sibling modules are imported where they are used, as detection.py and
moments.py do.
"""

from __future__ import annotations

# A detection joins an open track of the same label only when their boxes
# overlap at least this much. At 5 fps a car rarely moves far enough between
# samples to drop below it.
TRACK_MIN_IOU = 0.3

# An open track survives this many consecutive updates without a match (a
# missed detection, a brief occlusion) and closes on the next one.
TRACK_MAX_MISSES = 2

# A track seen fewer times than this is more likely noise than an object.
TRACK_MIN_OBSERVATIONS = 3


def iou(a, b) -> float:
    """Intersection over union of two (x1, y1, x2, y2) boxes; 0 for empty ones."""
    ax1, ay1, ax2, ay2 = (float(v) for v in a)
    bx1, by1, bx2, by2 = (float(v) for v in b)
    width = min(ax2, bx2) - max(ax1, bx1)
    height = min(ay2, by2) - max(ay1, by1)
    inter = width * height if width > 0 and height > 0 else 0.0
    union = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1) + max(0.0, bx2 - bx1) * max(0.0, by2 - by1) - inter
    return inter / union if union > 0 else 0.0


class Tracker:
    """Greedy IoU tracker over (label, confidence, (x1, y1, x2, y2)) detections."""

    def __init__(self):
        self._all: list[dict] = []
        self._open: list[dict] = []   # {'track': <track dict>, 'misses': int}
        self._next_id = 1

    def update(self, t_seconds: float, detections) -> None:
        """Match one frame's detections to the open tracks.

        Every same-label pair at or above TRACK_MIN_IOU is a candidate; the
        best-overlapping pairs are taken first, each track and each detection
        at most once. An empty list still counts as a miss for every track.
        """
        detections = list(detections)
        pairs = []
        for t_index, record in enumerate(self._open):
            last = record['track']['observations'][-1]['bbox']
            for d_index, (label, _confidence, box) in enumerate(detections):
                if label != record['track']['label']:
                    continue
                overlap = iou(last, box)
                if overlap >= TRACK_MIN_IOU:
                    pairs.append((overlap, t_index, d_index))
        # Highest IoU first; ties go to the older track and earlier detection.
        pairs.sort(key=lambda pair: (-pair[0], pair[1], pair[2]))

        matched_tracks, matched_detections = set(), set()
        for _overlap, t_index, d_index in pairs:
            if t_index in matched_tracks or d_index in matched_detections:
                continue
            matched_tracks.add(t_index)
            matched_detections.add(d_index)
            record = self._open[t_index]
            record['track']['observations'].append(_observation(t_seconds, detections[d_index]))
            record['misses'] = 0

        still_open = []
        for t_index, record in enumerate(self._open):
            if t_index not in matched_tracks:
                record['misses'] += 1
                if record['misses'] > TRACK_MAX_MISSES:
                    continue   # closed
            still_open.append(record)
        self._open = still_open

        for d_index, detection in enumerate(detections):
            if d_index in matched_detections:
                continue
            track = {'id': self._next_id, 'label': str(detection[0]),
                     'observations': [_observation(t_seconds, detection)]}
            self._next_id += 1
            self._all.append(track)
            self._open.append({'track': track, 'misses': 0})

    def reset(self) -> None:
        """Close every open track, e.g. at a scene cut."""
        self._open = []

    def tracks(self) -> list[dict]:
        """Every track, open and closed, in order of creation."""
        return [
            {
                'id': track['id'],
                'label': track['label'],
                'observations': [dict(o, bbox=list(o['bbox'])) for o in track['observations']],
                'confirmed': len(track['observations']) >= TRACK_MIN_OBSERVATIONS,
            }
            for track in self._all
        ]


def _observation(t_seconds: float, detection) -> dict:
    _label, confidence, box = detection
    return {
        't_seconds': round(float(t_seconds), 3),
        'bbox': [round(float(v), 1) for v in box],
        'confidence': round(float(confidence), 3),
    }


# --- The tracking pass --------------------------------------------------------
#
# A second decode of the clip, in order, at up to TRACK_FPS. Budgeted the way
# detection.DEFAULT_MAX_FRAMES caps the detection pass: at most
# TRACK_MAX_FRAMES inferences, thinned for long clips, and skipped outright
# when thinning would fall below TRACK_MIN_FPS (clips over 450 s), where
# samples are too far apart for boxes to overlap.
TRACK_FPS = 5.0
TRACK_MAX_FRAMES = 900
TRACK_MIN_FPS = 2.0


def sample_rate(duration_seconds: float) -> float | None:
    """Frames per second to sample, or None when the clip is too long to track."""
    duration = float(duration_seconds or 0.0)
    if duration * TRACK_FPS <= TRACK_MAX_FRAMES:
        return TRACK_FPS
    rate = TRACK_MAX_FRAMES / duration
    return rate if rate >= TRACK_MIN_FPS else None


def track_clip(path: str, metadata: dict, model, device: str, box: dict | None = None,
               log=lambda message: None) -> dict:
    """Run the detector over the clip in order and link its boxes into tracks.

    Frames are read with grab() and decoded with retrieve() only when sampled,
    never with a seek per sample. Each sampled frame is cropped to the content
    box, so boxes are in cropped-frame pixels. The tracker is reset at every
    scene cut, so no track spans one. Raises when the video cannot be read.
    """
    import cv2

    import detection
    import moments

    fps = float(metadata.get('fps') or 0.0) or 30.0
    duration = float(metadata.get('duration_seconds') or 0.0) or (metadata.get('frame_count') or 0) / fps
    rate = sample_rate(duration)
    if rate is None:
        limit = TRACK_MAX_FRAMES / TRACK_MIN_FPS
        log(f'Tracking skipped: clip of {duration:.0f} s is longer than {limit:g} s')
        return {'available': False, 'skipped': True, 'reason': f'clip longer than {limit:g} s'}
    # A clip slower than the sampling rate is sampled every frame.
    effective = min(rate, fps)

    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        raise RuntimeError(f'OpenCV could not open the video for tracking: {path}')

    tracker = Tracker()
    frames = cuts = 0
    frame_width = frame_height = 0
    previous_hist = None
    next_t = 0.0
    index = 0
    try:
        while frames < TRACK_MAX_FRAMES:
            # grab() skips the decode-to-image for frames that are not sampled.
            if not capture.grab():
                break
            t = index / fps
            index += 1
            if t < next_t - 1e-6:
                continue
            next_t += 1.0 / effective
            ok, frame = capture.retrieve()
            if not ok or frame is None:
                continue
            frame = detection.crop_to_content(frame, box)
            height, width = frame.shape[:2]
            if not frames:
                frame_width, frame_height = int(width), int(height)
            frames += 1

            # The cut test of moments.measure_shifts: colours that share little
            # with the last sample mean a new scene.
            small = cv2.resize(frame, (moments.JOLT_WIDTH, max(1, round(height * moments.JOLT_WIDTH / width))))
            hist = cv2.calcHist([cv2.cvtColor(small, cv2.COLOR_BGR2HSV)], [0, 1], None, [16, 16], [0, 180, 0, 256])
            cv2.normalize(hist, hist)
            if previous_hist is not None and \
                    cv2.compareHist(previous_hist, hist, cv2.HISTCMP_CORREL) < moments.CUT_MAX_CORRELATION:
                tracker.reset()
                cuts += 1
            previous_hist = hist

            found = []
            for prediction in model.predict(frame, conf=detection.DEFAULT_CONFIDENCE, device=device, verbose=False):
                for item in prediction.boxes:
                    raw = prediction.names[int(item.cls)]
                    label = detection.CLASS_ALIASES.get(raw, raw)
                    found.append((label, float(item.conf), tuple(float(v) for v in item.xyxy[0].tolist())))
            tracker.update(t, found)
    finally:
        capture.release()

    if not frames:
        raise RuntimeError('Could not read any frames for tracking.')

    tracks = tracker.tracks()
    log(f'Tracked {sum(1 for track in tracks if track["confirmed"])} object(s) '
        f'over {frames} frames at {effective:g} fps, {cuts} scene cut(s)')
    return {
        'available': True,
        'fps': round(effective, 3),
        'frames': frames,
        'cuts': cuts,
        'frame_width': frame_width,
        'frame_height': frame_height,
        'tracks': tracks,
    }
