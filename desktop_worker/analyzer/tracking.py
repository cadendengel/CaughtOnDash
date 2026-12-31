"""Linking detections over time: the same car in consecutive frames is one track.

detection.detect() counts hits on frames a second apart and never says that a
box in one frame is the object in the next. This module does: a greedy IoU
tracker (ByteTrack-style association without its low-score second pass), fed
by a TrackSampler, a frames.scan consumer that takes the frames at up to 5 fps
from the one shared forward pass over the video.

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

    def latest(self) -> list[tuple[int, dict]]:
        """(track id, observation) of each track that the last update() continued or began."""
        return [(record['track']['id'], record['track']['observations'][-1])
                for record in self._open if record['misses'] == 0]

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
# A frames.scan consumer (TrackSampler) that takes frames at up to TRACK_FPS;
# track_clip() runs it on its own scan. Budgeted the way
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


class TrackSampler:
    """A frames.scan consumer: the 5 fps tracking sample of a clip.

    `fps` is the clip's frame rate (0 or missing means 30) and `rate` the value
    from sample_rate(); a clip slower than `rate` is sampled every frame. Frames
    are cropped to the content box, so boxes are in cropped-frame pixels. The
    tracker is reset at every scene cut, so no track spans one. Never modifies
    the frame it is given. Cropped frames queue and go to the detector
    detection.BATCH_SIZE at a time (fp16 on CUDA); finish(), which result()
    calls, predicts the last partial batch.
    """

    last_index = None   # reads to the end of the file, like moments.ShiftMeter

    def __init__(self, fps: float, rate: float, model, device: str, box: dict | None = None):
        self.fps = float(fps or 0.0) or 30.0
        self.effective = min(rate, self.fps)
        self.model = model
        self.device = device
        self.box = box
        self.tracker = Tracker()
        self.frames = self.cuts = 0
        self.frame_width = self.frame_height = 0
        self._previous_hist = None
        self._next_t = 0.0
        self._queue: list[tuple[int, object, bool]] = []

    def wants(self, index: int) -> bool:
        if self.frames >= TRACK_MAX_FRAMES:
            return False
        if index / self.fps < self._next_t - 1e-6:
            return False
        self._next_t += 1.0 / self.effective
        return True

    def take(self, index: int, frame) -> None:
        import cv2

        import detection
        import moments

        frame = detection.crop_to_content(frame, self.box)
        height, width = frame.shape[:2]
        if not self.frames:
            self.frame_width, self.frame_height = int(width), int(height)
        self.frames += 1

        # The cut test of moments.ShiftMeter: colours that share little with
        # the last sample mean a new scene.
        small = cv2.resize(frame, (moments.JOLT_WIDTH, max(1, round(height * moments.JOLT_WIDTH / width))))
        hist = cv2.calcHist([cv2.cvtColor(small, cv2.COLOR_BGR2HSV)], [0, 1], None, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        cut = self._previous_hist is not None and \
            cv2.compareHist(self._previous_hist, hist, cv2.HISTCMP_CORREL) < moments.CUT_MAX_CORRELATION
        if cut:
            self.cuts += 1
        self._previous_hist = hist

        # The detector runs BATCH_SIZE frames at a time; the cut's tracker reset
        # waits for the flush so it lands just before this frame's update.
        self._queue.append((index, frame, bool(cut)))
        if len(self._queue) >= detection.BATCH_SIZE:
            self._flush()

    def finish(self) -> None:
        """Predict whatever is still queued."""
        if self._queue:
            self._flush()

    def _flush(self) -> None:
        import detection

        batch, self._queue = self._queue, []
        results = list(self.model.predict(
            [frame for _, frame, _ in batch], conf=detection.DEFAULT_CONFIDENCE, device=self.device,
            half=(self.device == 'cuda'), verbose=False, **detection.predict_imgsz(self.model)))
        if len(results) != len(batch):
            # Zipping a short list would shift every later box onto the wrong time.
            raise RuntimeError(f'The detector returned {len(results)} results for {len(batch)} frames.')

        for (index, _, cut), prediction in zip(batch, results):
            if cut:
                self.tracker.reset()
            found = []
            for item in prediction.boxes:
                raw = prediction.names[int(item.cls)]
                label = detection.CLASS_ALIASES.get(raw, raw)
                found.append((label, float(item.conf), tuple(float(v) for v in item.xyxy[0].tolist())))
            self.tracker.update(index / self.fps, found)

    def result(self) -> dict:
        self.finish()
        if not self.frames:
            raise RuntimeError('Could not read any frames for tracking.')
        return {
            'available': True,
            'fps': round(self.effective, 3),
            'frames': self.frames,
            'cuts': self.cuts,
            'frame_width': self.frame_width,
            'frame_height': self.frame_height,
            'tracks': self.tracker.tracks(),
        }


def track_clip(path: str, metadata: dict, model, device: str, box: dict | None = None,
               log=lambda message: None) -> dict:
    """Run the detector over the clip in order and link its boxes into tracks.

    A thin wrapper: frames.scan reads the video once, forward, and a
    TrackSampler takes the sampled frames (see it for the rules). Raises when
    the video cannot be read.
    """
    import frames

    sampler = sampler_for(metadata, model, device, box, log=log)
    if isinstance(sampler, dict):
        return sampler
    frames.scan(path, [sampler])
    return finish(sampler, log=log)


def sampler_for(metadata: dict, model, device: str, box: dict | None = None,
                log=lambda message: None) -> TrackSampler | dict:
    """The TrackSampler for this clip, or track_clip's skip dict when it is too long.

    For callers that feed the sampler from their own pass (analyze.py); call
    finish() on it afterwards.
    """
    fps = float(metadata.get('fps') or 0.0) or 30.0
    duration = float(metadata.get('duration_seconds') or 0.0) or (metadata.get('frame_count') or 0) / fps
    rate = sample_rate(duration)
    if rate is None:
        limit = TRACK_MAX_FRAMES / TRACK_MIN_FPS
        log(f'Tracking skipped: clip of {duration:.0f} s is longer than {limit:g} s')
        return {'available': False, 'skipped': True, 'reason': f'clip longer than {limit:g} s'}
    return TrackSampler(fps, rate, model, device, box)


def finish(sampler: TrackSampler, log=lambda message: None) -> dict:
    """track_clip's result from a sampler that has been fed. Raises when it took no frame."""
    result = sampler.result()
    log(f'Tracked {sum(1 for track in result["tracks"] if track["confirmed"])} object(s) '
        f'over {result["frames"]} frames at {sampler.effective:g} fps, {result["cuts"]} scene cut(s)')
    return result


# --- Near-miss events from tracks ---------------------------------------------
#
# Three shapes a near-miss leaves in the tracks, with or without an impact or
# sound: a road user ahead growing fast (a low time to collision), one cutting
# into the middle of the frame, and a close one vanishing mid-frame (a box
# that was big and central and then is not there, as when a car swerves into
# the camera's blind spot or the camera swerves away). The thresholds are the
# common ones from the near-miss literature, not tuned on this footage, which
# is why moments.py caps this signal below the bar like the others.
NEAR_MISS_CLASSES = frozenset({'car', 'truck', 'bus', 'motorcycle', 'bicycle', 'person', 'rider'})

# Closing: box height smoothed with a centred moving average over this span
# (box jitter makes a frame-to-frame TTC useless), compared with the smoothed
# height about TTC_BASELINE_SECONDS earlier. Only boxes at least this share of
# the frame height count: a distant car's growth is noise.
TTC_SMOOTH_SECONDS = 0.6
TTC_BASELINE_SECONDS = 0.6
TTC_BASELINE_TOLERANCE = 0.2
TTC_MAX_SECONDS = 1.5
TTC_MIN_HEIGHT_SHARE = 0.10
# TTC at or above this scores 0; TTC_FULL_SECONDS scores 1.
TTC_ZERO_SECONDS = 2.0
TTC_FULL_SECONDS = 0.5

# Cut-in: from outside the middle third of the frame width into it within this
# long, with a box at least this wide (a car in the next lane, not a distant one).
CUT_IN_SECONDS = 1.0
CUT_IN_MIN_WIDTH_SHARE = 0.15
CUT_IN_FULL_WIDTH_SHARE = 0.35

# Vanished close: a box within this share of the left, right or bottom edge is
# leaving the frame -- a vehicle passing -- not vanishing.
VANISH_EDGE_SHARE = 0.02
VANISH_MIN_LEAD_SECONDS = 1.0
VANISH_FULL_SHARE = 0.30

_KIND_ORDER = ('closing', 'cut_in', 'vanished_close')
_EPSILON = 1e-6


def near_miss_events(tracks_result) -> list[dict]:
    """Closing, cut-in and vanished-close events from track_clip's result.

    Only confirmed tracks of road users (NEAR_MISS_CLASSES) are read. Each
    track gives at most one event, its strongest, at its strongest point:
    {'t_seconds', 'kind', 'label', 'track_id', 'ttc_seconds' (closing only),
    'frame_share', 'strength'}. Returns [] when tracking was not available.
    """
    import moments

    if not isinstance(tracks_result, dict) or tracks_result.get('available') is not True:
        return []
    width = float(tracks_result.get('frame_width') or 0)
    height = float(tracks_result.get('frame_height') or 0)
    if width <= 0 or height <= 0:
        return []
    tracks = tracks_result.get('tracks') or []

    fps = float(tracks_result.get('fps') or 0)
    frames = tracks_result.get('frames')
    if fps > 0 and frames:
        clip_end = (int(frames) - 1) / fps
    else:
        clip_end = max((float(o['t_seconds']) for track in tracks for o in track.get('observations') or []),
                       default=0.0)

    events = []
    for track in tracks:
        if track.get('confirmed') is not True or track.get('label') not in NEAR_MISS_CLASSES:
            continue
        observations = sorted(track.get('observations') or [], key=lambda o: float(o['t_seconds']))
        if not observations:
            continue
        found = [event for event in (_closing(observations, width, height, moments._ramp),
                                     _cut_in(observations, width, height, moments._ramp),
                                     _vanished(observations, width, height, clip_end, moments._ramp))
                 if event and event['strength'] > 0]
        if not found:
            continue
        # The strongest; on a tie, closing, then cut-in, then vanished.
        best = max(found, key=lambda e: (e['strength'], -_KIND_ORDER.index(e['kind'])))
        events.append({'t_seconds': round(best['t'], 2), 'kind': best['kind'], 'label': track['label'],
                       'track_id': track.get('id'),
                       **({'ttc_seconds': round(best['ttc'], 2)} if best['kind'] == 'closing' else {}),
                       'frame_share': round(_area_share(best['bbox'], width, height), 3),
                       'strength': round(best['strength'], 3)})
    return sorted(events, key=lambda e: (e['t_seconds'], str(e['track_id'])))


def _area_share(bbox, width: float, height: float) -> float:
    x1, y1, x2, y2 = (float(v) for v in bbox)
    return max(0.0, x2 - x1) * max(0.0, y2 - y1) / (width * height)


def _closing(observations, width: float, height: float, ramp) -> dict | None:
    times = [float(o['t_seconds']) for o in observations]
    heights = [max(0.0, float(o['bbox'][3]) - float(o['bbox'][1])) for o in observations]
    half = TTC_SMOOTH_SECONDS / 2 + _EPSILON
    smoothed = []
    for t in times:
        window = [h for other, h in zip(times, heights) if abs(other - t) <= half]
        smoothed.append(sum(window) / len(window))

    # TTC = h / (dh/dt) with h the earlier height: dt * s_j / (s_i - s_j), the
    # scale-ratio form, exact for a constant closing speed.
    estimates = []
    for i, t in enumerate(times):
        earlier = [j for j in range(i) if abs((t - times[j]) - TTC_BASELINE_SECONDS) <= TTC_BASELINE_TOLERANCE + _EPSILON]
        ttc = None
        if earlier:
            j = min(earlier, key=lambda k: (abs((t - times[k]) - TTC_BASELINE_SECONDS), -k))
            grown = smoothed[i] - smoothed[j]
            if grown > 0 and smoothed[i] >= TTC_MIN_HEIGHT_SHARE * height:
                ttc = (t - times[j]) * smoothed[j] / grown
        estimates.append(ttc)

    best = None
    for i in range(1, len(estimates)):
        now, before = estimates[i], estimates[i - 1]
        if now is None or before is None or now > TTC_MAX_SECONDS or before > TTC_MAX_SECONDS:
            continue
        if best is None or now < best[0]:
            best = (now, i)
    if best is None:
        return None
    ttc, i = best
    return {'kind': 'closing', 't': times[i], 'ttc': ttc, 'bbox': observations[i]['bbox'],
            'strength': ramp(TTC_ZERO_SECONDS - ttc, 0.0, TTC_ZERO_SECONDS - TTC_FULL_SECONDS)}


def _cut_in(observations, width: float, height: float, ramp) -> dict | None:
    def share(o):
        return (float(o['bbox'][2]) - float(o['bbox'][0])) / width

    def inside(o):
        centre = (float(o['bbox'][0]) + float(o['bbox'][2])) / 2
        return width / 3 <= centre <= 2 * width / 3

    best = None
    for i, o in enumerate(observations):
        if not inside(o) or share(o) < CUT_IN_MIN_WIDTH_SHARE:
            continue
        t = float(o['t_seconds'])
        came_from_outside = any(
            t - float(p['t_seconds']) <= CUT_IN_SECONDS + _EPSILON and not inside(p)
            and share(p) >= CUT_IN_MIN_WIDTH_SHARE
            for p in observations[:i])
        if not came_from_outside:
            continue
        strength = ramp(share(o), CUT_IN_MIN_WIDTH_SHARE, CUT_IN_FULL_WIDTH_SHARE)
        if best is None or strength > best['strength']:
            best = {'kind': 'cut_in', 't': t, 'bbox': o['bbox'], 'strength': strength}
    return best


def _vanished(observations, width: float, height: float, clip_end: float, ramp) -> dict | None:
    import moments

    last = observations[-1]
    x1, _y1, x2, y2 = (float(v) for v in last['bbox'])
    share = _area_share(last['bbox'], width, height)
    if share < moments.MIN_CLOSEST_SHARE:
        return None
    if x1 <= VANISH_EDGE_SHARE * width or x2 >= (1 - VANISH_EDGE_SHARE) * width \
            or y2 >= (1 - VANISH_EDGE_SHARE) * height:
        return None   # leaving the frame: a vehicle passing
    t = float(last['t_seconds'])
    if t > clip_end - VANISH_MIN_LEAD_SECONDS + _EPSILON:
        return None
    return {'kind': 'vanished_close', 't': t, 'bbox': last['bbox'],
            'strength': ramp(share, moments.MIN_CLOSEST_SHARE, VANISH_FULL_SHARE)}
