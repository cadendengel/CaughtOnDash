"""Video analyzer invoked by the C# desktop worker.

Usage:
    python analyze.py <video_path>

Protocol -- one JSON object per line on stdout:

    {"type": "progress", "stage": "analyzing", "progress": 45}
    {"type": "result", "summary": "...", "tags": [...], "events": [...], "metadata": {...},
     "private": {...}, "artifacts": [{"path": "...", "kind": "contact_sheet", ...}]}

`metadata` is published with the video. `private` and `artifacts` are not: the
worker sends them to the backend's private evidence store, because provenance
can carry the uploader's GPS and the pictures show other people's vehicles.
Artifact paths are always inside --out-dir.

Exactly one `result` line, last. Anything human-readable goes to stderr, which
the worker surfaces in its activity log. A non-zero exit fails the job and the
worker reports stderr as the error.

Milestone 2 reports real container metadata only. Object detection arrives in
milestone 3. `events` carries one entry per detected label, at the moment it
was first seen -- an observation, not an incident.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import risk

# The version without the video risk score. Results made on a host that could
# not run BADAS-Open carry this, so "requeue outdated" re-runs them elsewhere.
BASE_VERSION = 'detect-4.8'
ANALYZER_VERSION = f'{BASE_VERSION}+{risk.RISK_MODEL_NAME}'


def emit(payload: dict) -> None:
    """Write one protocol line to stdout and flush.

    Flushing matters: the worker reads these as they arrive to drive its
    progress bar, and a buffered stream would deliver them all at the end.
    """
    sys.stdout.write(json.dumps(payload, separators=(',', ':')) + '\n')
    sys.stdout.flush()


def progress(stage: str, value: int) -> None:
    emit({'type': 'progress', 'stage': stage, 'progress': max(0, min(100, int(value)))})


def log(message: str) -> None:
    sys.stderr.write(message + '\n')
    sys.stderr.flush()


def risk_stage(video_path: str, enabled: bool, log=log) -> tuple[list[dict] | None, str | None, dict, str]:
    """Run the video risk score if this host can: (peaks, reason, private_risk, version).

    peaks is None when the score did not run, with the reason why; the version
    is ANALYZER_VERSION only when it ran. Never raises: a failure to load or
    score the model is logged and reported as 'unavailable' with its text.
    """
    if not enabled:
        reason = 'detection disabled'
        log(f'Video risk score skipped: {reason}')
        return None, reason, {'available': False, 'reason': reason}, BASE_VERSION
    try:
        model, reason = risk.load_risk_model()
        if model is None:
            reason = reason or 'model not available'
        else:
            curve, peaks = risk.find(video_path, model)
            log(f'Video risk score: {len(peaks)} peak(s) from {len(curve)} windows')
            return peaks, None, {
                'model': risk.RISK_MODEL_NAME,
                'window_seconds': risk.RISK_WINDOW_SECONDS,
                'stride_seconds': risk.RISK_STRIDE_SECONDS,
                'curve': curve,
            }, ANALYZER_VERSION
    except Exception as exc:
        reason = str(exc) or type(exc).__name__
    log(f'Video risk score skipped: {reason}')
    return None, reason, {'available': False, 'reason': reason}, BASE_VERSION


def probe_video(path: str) -> dict:
    """Read container metadata with OpenCV.

    Duration is derived from frame count over fps rather than trusted directly,
    because a surprising number of files report one and not the other.
    """
    import cv2  # imported late so a missing dependency is reported clearly

    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        raise RuntimeError(
            f'OpenCV could not open the video. It may be corrupt, truncated, or in an '
            f'unsupported container: {path}'
        )

    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        capture.release()

    # A file that opens but reports nothing usable is not analysable.
    if width <= 0 or height <= 0:
        raise RuntimeError(f'Video reports no usable frame size ({width}x{height}): {path}')

    duration_seconds = round(frame_count / fps, 2) if fps > 0 and frame_count > 0 else 0.0

    return {
        'width': width,
        'height': height,
        'fps': round(fps, 3) if fps > 0 else 0.0,
        'frame_count': frame_count,
        'duration_seconds': duration_seconds,
        'file_size_bytes': os.path.getsize(path),
    }


def describe(metadata: dict) -> str:
    """Metadata-only fallback, used when detection is unavailable."""
    parts = [f"{metadata['width']}x{metadata['height']} video"]

    duration = metadata['duration_seconds']
    if duration:
        minutes, seconds = divmod(int(duration), 60)
        parts.append(f'{minutes}m {seconds:02d}s' if minutes else f'{seconds}s')

    if metadata['fps']:
        parts.append(f"{metadata['fps']:g} fps")

    return ', '.join(parts) + '. Object detection was not run.'


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Analyze a dashcam video.')
    # Prints the analyzer version and exits. The worker calls this to learn the
    # current version so its "requeue outdated" button can ask the backend to
    # re-run everything not on it -- analyze.py stays the single source of truth.
    parser.add_argument('--version', action='version', version=ANALYZER_VERSION)
    parser.add_argument('video_path', nargs='?', help='Path to the video file')
    # The worker asks this before routing a job to this host.
    parser.add_argument('--risk-check', action='store_true',
                        help="Print 'available' (exit 0) or 'unavailable: <reason>' (exit 1) "
                             'for the video risk score on this host, and exit')
    parser.add_argument('--no-detect', action='store_true',
                        help='Skip object detection and report metadata only')
    parser.add_argument('--sample-fps', type=float, default=None,
                        help='Frames sampled per second of video (default 1)')
    parser.add_argument('--max-frames', type=int, default=None,
                        help='Ceiling on sampled frames regardless of duration')
    parser.add_argument('--confidence', type=float, default=None,
                        help='Minimum detection confidence (default 0.5)')
    parser.add_argument('--out-dir', default=None,
                        help='Directory for evidence images. Omitted, none are written.')
    parser.add_argument('--photo', action='append', default=[], metavar='ID=PATH',
                        help="An owner's photo from the incident report, to read text from. Repeatable.")
    args = parser.parse_args(argv)

    if args.risk_check:
        try:
            model, reason = risk.load_risk_model()
        except Exception as exc:
            model, reason = None, str(exc) or type(exc).__name__
        if model is not None:
            print('available')
            return 0
        print('unavailable: ' + (reason or 'model not available'))
        return 1
    if not args.video_path:
        parser.error('the following arguments are required: video_path')

    started = time.monotonic()

    if not os.path.isfile(args.video_path):
        log(f'No such file: {args.video_path}')
        return 2

    progress('initializing', 5)
    log(f'Analyzing {args.video_path}')

    try:
        progress('analyzing', 10)
        metadata = probe_video(args.video_path)
    except ImportError as exc:
        log(f'Missing Python dependency: {exc}. Install the analyzer requirements.')
        return 3
    except Exception as exc:
        log(f'Failed to read the video: {exc}')
        return 4

    tags: list[str] = []
    events: list[dict] = []
    model, device = None, 'cpu'
    tracks_result = None
    summary = describe(metadata)

    if not args.no_detect:
        try:
            import detection

            options = {}
            if args.sample_fps is not None:
                options['sample_fps'] = args.sample_fps
            if args.max_frames is not None:
                options['max_frames'] = args.max_frames
            if args.confidence is not None:
                options['confidence'] = args.confidence

            log('Loading detection model...')
            progress('analyzing', 15)

            # Detection dominates the runtime, so map it across most of the bar.
            result = detection.detect(
                args.video_path,
                metadata,
                on_progress=lambda pct: progress('detecting_events', 15 + int(pct * 0.7)),
                **options,
            )

            # Tracks: the same object linked across frames, read in order at up
            # to 5 fps. Run here, before anything reads the result, because the
            # tags come from confirmed tracks. The model is loaded once and
            # reused by the moments step. Only counts are published; the tracks
            # themselves stay in tracks_result. Never fails the job.
            progress('analyzing', 86)
            try:
                model, device = detection.load_model()
            except Exception as exc:
                log(f'Tracking and closest-vehicle measurement skipped: {exc}')
                metadata['tracking'] = {'available': False, 'reason': str(exc)}
            if model is not None:
                try:
                    import tracking

                    tracks_result = tracking.track_clip(
                        args.video_path, metadata, model, device,
                        box=result.get('content_box'), log=log)
                    if tracks_result.get('available'):
                        metadata['tracking'] = {
                            'available': True,
                            'fps': tracks_result['fps'],
                            'frames': tracks_result['frames'],
                            'tracks': sum(1 for track in tracks_result['tracks'] if track['confirmed']),
                            'cuts': tracks_result['cuts'],
                        }
                    else:
                        metadata['tracking'] = {'available': False, 'reason': tracks_result.get('reason')}
                except Exception as exc:
                    log(f'Tracking skipped: {exc}')
                    metadata['tracking'] = {'available': False, 'reason': str(exc)}

            # Tags are the labels with a confirmed track; the 5% frame share
            # stands when tracking did not run. Everything below reads this.
            result = detection.apply_track_tags(result, tracks_result)

            tags = result['tags']
            events = result.get('events') or []
            summary = detection.summarize(metadata, result)
            # tags and events are emitted as their own fields; copying them in
            # here as well would store each one twice.
            metadata['detection'] = {
                key: value for key, value in result.items()
                if key not in ('tags', 'events')
            }
            # Reported as a signal with its reasoning, not folded into the tags:
            # it is a judgement about the footage, and a moderator should be able
            # to see why before acting on it.
            metadata['classification'] = detection.classify_footage(metadata, result)
            log(f"Detected {len(tags)} tag(s) on {result['device']} "
                f"from {result['frames_sampled']} frames")
            if result.get('partial'):
                log(f"Partial result: only {result['frames_sampled']} of "
                    f"{result['frames_requested']} requested frames could be decoded.")
        except ImportError as exc:
            log(f'Missing Python dependency: {exc}. Install the analyzer requirements.')
            return 3
        except Exception as exc:
            log(f'Object detection failed: {exc}')
            return 5

    # Private evidence. Never fails the job: see evidence.py.
    try:
        import evidence

        progress('analyzing', 88)
        private, artifacts = evidence.collect(args.video_path, metadata, args.out_dir, log=log)
    except ImportError as exc:
        log(f'Evidence skipped, missing dependency: {exc}')
        private, artifacts = {}, []

    # The video risk score (BADAS-Open), fused into the moments below. Private
    # like them. Never fails the job: see risk_stage.
    if not args.no_detect:
        progress('analyzing', 88)
    vision, vision_reason, private['risk'], analyzer_version = risk_stage(
        args.video_path, not args.no_detect, log=log)

    # Candidate incident moments. Private too: "something happened at 0:26"
    # belongs with the evidence, not on the public video. Never fails the job.
    try:
        import moments

        progress('analyzing', 89)
        private['moments'], moment_artifacts = moments.find(
            args.video_path, metadata, args.out_dir, model=model, device=device, log=log,
            vision=vision, vision_reason=vision_reason,
            looks_like_dashcam=(metadata.get('classification') or {}).get('looks_like_dashcam', True) is not False)
        artifacts.extend(moment_artifacts)
        demoted = private['moments'].get('demoted')
        if demoted:
            log(f"Clip does not look like dashcam footage: {demoted['count']} candidate moment(s) listed as possible")
        found = private['moments'].get('moments') or []
        log(f'Found {len(found)} candidate moment(s)'
            + (': ' + ', '.join(f"{m['t_seconds']}s ({m['score']})" for m in found) if found else ''))
    except Exception as exc:
        log(f'Moment detection skipped: {exc}')
        private['moments'] = {'available': False, 'reason': str(exc)}

    # The dashcam's own overlay: clock, speed, position. The uploader's
    # location and speed, so private like the rest. Never fails the job.
    try:
        import overlay

        progress('analyzing', 89)
        private['overlay'] = overlay.read(args.video_path, metadata, log=log)
        # Put a time, speed and place on each candidate moment -- the
        # timeline row the manual investigation had to assemble by hand.
        for key in ('moments', 'possible'):
            for moment in (private.get('moments') or {}).get(key) or []:
                seen = overlay.at_time(private['overlay'], moment['t_seconds'])
                if seen:
                    moment['overlay'] = seen
    except Exception as exc:
        log(f'Overlay reading skipped: {exc}')
        private['overlay'] = {'available': False, 'reason': str(exc)}

    # Text on the owner's photos: where plates and fleet markings are actually
    # legible. Each photo on its own, so one unreadable file costs only itself.
    if args.photo:
        import photo_text

        private['photo_text'] = {}
        for spec in args.photo:
            artifact_id, _, path = spec.partition('=')
            progress('analyzing', 89)
            try:
                findings, crops = photo_text.read(path, args.out_dir, artifact_id, log=log)
            except Exception as exc:
                log(f'Photo {artifact_id} skipped: {exc}')
                findings, crops = {'available': False, 'reason': str(exc)}, []
            private['photo_text'][artifact_id] = findings
            artifacts.extend(crops)

    progress('uploading_results', 90)

    metadata['analyzer_version'] = analyzer_version
    metadata['analysis_seconds'] = round(time.monotonic() - started, 3)

    emit({
        'type': 'result',
        'summary': summary,
        'tags': tags,
        # One event per detected label, at the moment it was first seen. These
        # are observations, not incidents: locating a real incident in time is
        # a different problem, and nothing here claims to have solved it.
        'events': events,
        'metadata': metadata,
        'private': private,
        'artifacts': artifacts,
    })
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
