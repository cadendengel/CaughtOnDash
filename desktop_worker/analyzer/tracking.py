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
