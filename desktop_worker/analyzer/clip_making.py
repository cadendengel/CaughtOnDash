"""Small made-up videos for tests that need a clip of a known length.

Not a test module (no test_ prefix), so unittest discovery does not load it.
"""

from pathlib import Path

import cv2
import numpy as np


def write_clip(path: Path, seconds: float, fps: float = 1.0) -> Path:
    """Write a plain 64x48 video of `seconds` seconds; one frame per second by
    default, so a 60 s clip is only 60 frames."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), fps, (64, 48))
    assert writer.isOpened(), f'could not write {path}'
    try:
        frame = np.full((48, 64, 3), 90, np.uint8)
        for _ in range(round(seconds * fps)):
            writer.write(frame)
    finally:
        writer.release()
    return path
