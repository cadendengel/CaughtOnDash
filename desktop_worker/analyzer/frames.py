"""One forward pass over a video, shared by every step that needs its frames.

Seeking with CAP_PROP_POS_FRAMES costs 70-75 ms per sample (the 2026-12-18
study), because the decoder backs up to a key frame and decodes forward again.
scan() instead grab()s every frame once, from frame 0, and decodes to an image
(retrieve()) only the frames some consumer asked for.

The consumer contract:

- ``wants(index) -> bool``: whether this frame number is wanted.
- ``last_index``: the last frame number it can want, or None for "to the end
  of the file". The pass stops once every consumer's last_index is behind it.
- ``take(index, frame)``: receives each wanted frame, in increasing index
  order. Consumers are called in the order of the list given to scan().

A consumer must never modify the frame it receives in place: the same array is
handed to every consumer that wants that index, and detection.crop_to_content
returns a view of it. Keeping a reference is fine; retrieve() returns a new
array for every frame.

A failed grab() is the end of the file, also in the middle of one (a truncated
upload, or a frame count the container overstates). A wanted frame whose
retrieve() fails is skipped.
"""

from __future__ import annotations


def feed(capture, consumers, on_progress=None) -> int:
    """Run the forward pass on an already open capture; returns frames grabbed.

    Reads from wherever the capture stands (frame 0 for a fresh one) and never
    calls capture.set().
    """
    import cv2

    consumers = list(consumers)
    if not consumers:
        return 0
    bounded = all(c.last_index is not None for c in consumers)
    stop = max(c.last_index for c in consumers) if bounded else None
    total = stop + 1 if bounded else int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    index = 0
    reported = -1
    while (stop is None or index <= stop) and capture.grab():
        wanting = [c for c in consumers if c.wants(index)]
        if wanting:
            ok, frame = capture.retrieve()
            if ok and frame is not None:
                for consumer in wanting:
                    consumer.take(index, frame)
        index += 1
        if on_progress is not None and total > 0:
            percent = min(100, index * 100 // total)
            if percent > reported:
                reported = percent
                on_progress(percent)
    return index


def scan(path: str, consumers, on_progress=None) -> int:
    """Open `path`, feed its frames to `consumers` in one forward pass.

    Returns the number of frames grabbed. Raises RuntimeError when the video
    does not open.
    """
    import cv2

    capture = cv2.VideoCapture(path)
    try:
        if not capture.isOpened():
            raise RuntimeError(f'video could not be opened: {path}')
        return feed(capture, consumers, on_progress)
    finally:
        capture.release()
