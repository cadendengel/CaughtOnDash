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
import gc
import json
import os
import sys
import time

import risk
import sounds

# The version without the video risk score. Results made on a host that could
# not run BADAS-Open carry this, so "requeue outdated" re-runs them elsewhere.
BASE_VERSION = 'detect-4.8'
ANALYZER_VERSION = f'{BASE_VERSION}+{risk.RISK_MODEL_NAME}'

# The summary model does not start once a job has run this long: the worker
# stops a job at 900 s by default, and this one already has a result.
SUMMARY_LATEST_START_SECONDS = 600

# The public summary of a --no-detect run.
NOT_CHECKED_SUMMARY = 'This video was not checked for objects.'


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


def sounds_stage(video_path: str, enabled: bool, log=log) -> dict:
    """The named sounds for the private result, or the reason there are none.

    Private, so only a count is logged. Never raises.
    """
    if not enabled:
        return {'available': False, 'reason': 'detection disabled'}
    try:
        found = sounds.find(video_path)
    except Exception as exc:
        found = {'available': False, 'reason': str(exc) or type(exc).__name__}
    if found['available']:
        log(f"Named {len(found['items'])} sound(s)")
    else:
        log(f"Naming sounds skipped: {found['reason']}")
    return found


def summary_stage(story: _Guarded | None, metadata: dict, started: float, log=log) -> str | None:
    """The local model's checked sentences for the public summary, or None for the template.

    story is the guarded narrative.FrameSampler, None when no model is chosen
    or detection is off. The caller drops its detection model first, so the two
    are never in memory together. It is given nothing private, and a dropped
    sentence is logged by its rule only. Never raises.
    """
    if story is None:
        return None
    try:
        reason = _summary_blocker(story, metadata, started)
        if reason is None:
            import narrative
            import narrative_rules

            gc.collect()
            torch = sys.modules.get('torch')   # not imported: nothing to free
            if torch is not None and torch.cuda.is_available():
                torch.cuda.empty_cache()
            model, reason = narrative.load_model()
            if model is not None:
                text, dropped = narrative_rules.clean(narrative.describe(model, story.consumer.frames))
                if dropped:
                    log('Summary sentences dropped by rule: ' + ', '.join(item['rule'] for item in dropped))
                if text:
                    return text
                reason = 'no sentence passed the rules'
            reason = reason or 'model not available'
    except Exception as exc:
        reason = str(exc) or type(exc).__name__
    log(f'Summary model skipped: {reason}')
    return None


def _summary_blocker(story: _Guarded, metadata: dict, started: float) -> str | None:
    """Why the summary model should not run on this job, or None."""
    if story.error is not None:
        return str(story.error) or type(story.error).__name__
    if (metadata.get('detection') or {}).get('partial'):
        return 'the video was only partly decoded'
    if (metadata.get('classification') or {}).get('looks_like_dashcam') is False:
        return 'the clip does not look like dashcam footage'
    if time.monotonic() - started >= SUMMARY_LATEST_START_SECONDS:
        return f'the job has already run {SUMMARY_LATEST_START_SECONDS} s'
    if not story.consumer.frames:
        return 'no frames were sampled'
    return None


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


class _Guarded:
    """A frames.scan consumer wrapper that keeps one step's failure to itself.

    The first exception from making the consumer, wants() or take() is kept in
    `error`; after it the step wants nothing more, and the pass and the other
    steps go on. The step then reports `error` as it would its own failure.
    """

    def __init__(self, consumer):
        self.consumer = consumer
        self.last_index = getattr(consumer, 'last_index', 0)
        self.error: BaseException | None = None

    @classmethod
    def make(cls, factory) -> '_Guarded':
        try:
            return cls(factory())
        except Exception as exc:
            guard = cls(None)
            guard.error = exc
            return guard

    def wants(self, index: int) -> bool:
        if self.error is not None:
            return False
        try:
            return self.consumer.wants(index)
        except Exception as exc:
            self.error = exc
            return False

    def take(self, index: int, frame) -> None:
        if self.error is not None:
            return
        try:
            self.consumer.take(index, frame)
        except Exception as exc:
            self.error = exc


def _fail(guards, error: BaseException) -> None:
    """Mark every step still running as failed with `error` (the pass itself failed)."""
    for guard in guards:
        if guard.error is None:
            guard.error = error


def _content_box(path: str, indices: list[int]) -> dict | None:
    """detection.content_box on a capture of its own; None when it will not open."""
    import cv2

    import detection

    capture = cv2.VideoCapture(path)
    try:
        if not capture.isOpened():
            return None
        return detection.content_box(capture, indices)
    finally:
        capture.release()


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
    summary = NOT_CHECKED_SUMMARY
    detecting = not args.no_detect

    import detection
    import evidence
    import frames
    import moments
    import narrative
    import overlay
    import signs
    import tracking

    sample_fps = args.sample_fps if args.sample_fps is not None else detection.DEFAULT_SAMPLE_FPS
    max_frames = args.max_frames if args.max_frames is not None else detection.DEFAULT_MAX_FRAMES
    confidence = args.confidence if args.confidence is not None else detection.DEFAULT_CONFIDENCE
    fps = metadata['fps']
    frame_count = metadata['frame_count']
    duration = metadata['duration_seconds']

    # One model, loaded once, for detection, tracking and each moment's
    # closest vehicle. With --no-detect it is never loaded.
    model, device = None, 'cpu'
    if detecting:
        try:
            log('Loading detection model...')
            progress('analyzing', 15)
            model, device = detection.load_model()
        except ImportError as exc:
            log(f'Missing Python dependency: {exc}. Install the analyzer requirements.')
            return 3
        except Exception as exc:
            log(f'Object detection failed: {exc}')
            return 5

    # The content box, found once from detection's samples (a few seeks) and
    # used by every step, so they all look at the image and not its padding.
    indices = detection.frame_indices(frame_count, fps, sample_fps, max_frames)
    try:
        box = _content_box(args.video_path, indices)
    except Exception as exc:
        if detecting:
            log(f'Object detection failed: {exc}')
            return 5
        log(f'Content box skipped: {exc}')
        box = None

    # One forward pass feeds every step. Detection is not guarded: its failure
    # fails the job. Every other step is, so its failure costs only itself.
    sampler = None
    if detecting and indices:
        sampler = detection.DetectionSampler(
            indices, model, confidence=confidence, device=device, box=box, metadata=metadata)
    tracks_result = None
    tracker = None
    if detecting:
        made = _Guarded.make(lambda: tracking.sampler_for(metadata, model, device, box, log=log))
        if isinstance(made.consumer, dict):
            tracks_result = made.consumer   # too long to track: the skip result
        else:
            tracker = made
    sheet = None
    if args.out_dir:
        sheet_indices = evidence.contact_sheet_indices(frame_count, fps)
        if sheet_indices:
            sheet = _Guarded.make(lambda: evidence.SheetTiles(sheet_indices, box, metadata))
    meter = _Guarded.make(lambda: moments.ShiftMeter(fps or 30.0, box))
    reader = None
    if duration > 0 and overlay.find_tesseract():
        reader = _Guarded.make(lambda: overlay.OverlaySampler(overlay.sample_times(duration), metadata))
    # The frames for the written summary, only when a model is chosen to read them.
    story = None
    if detecting and narrative.CHOSEN_MODEL:
        story = _Guarded.make(lambda: narrative.FrameSampler(frame_count, fps, box))
    # Road signs say roughly where a drive was when the file holds no route.
    # signs_record stays None when they were not wanted at all.
    route_record = evidence.stored_route(args.video_path, log=log)
    sign_reader = signs_record = None
    if (route_record or {}).get('status') != 'found' and os.environ.get('ANALYZER_SIGNS') != '0':
        if detecting:
            sign_reader = _Guarded.make(lambda: signs.sampler_for(metadata))
        else:
            signs_record = signs.unavailable('detection disabled')
    guards = [guard for guard in (tracker, sheet, meter, reader, story, sign_reader) if guard is not None]
    consumers = ([sampler] if sampler is not None else []) + [guard for guard in guards if guard.error is None]

    # Detection dominates the runtime, so map the pass across most of the bar.
    # The last batch is predicted after it, so the pass reports at most 99.
    stage = 'detecting_events' if detecting else 'analyzing'
    try:
        frames.scan(args.video_path, consumers,
                    on_progress=lambda pct: progress(stage, 15 + int(min(pct, 99) * 0.7)))
        if detecting:
            if sampler is not None:
                sampler.finish()
            result = detection.result_from(sampler, indices, box, device=device, confidence=confidence)
    except ImportError as exc:
        if detecting:
            log(f'Missing Python dependency: {exc}. Install the analyzer requirements.')
            return 3
        _fail(guards, exc)
    except Exception as exc:
        if detecting:
            log(f'Object detection failed: {exc}')
            return 5
        # Only the video failing to open can stop an unguarded pass here.
        _fail(guards, RuntimeError('video could not be reopened') if isinstance(exc, RuntimeError) else exc)
    progress(stage, 85)

    # Now, so that the reader's memory is free again before the risk model loads.
    if sign_reader is not None:
        signs_record = signs.finish(sign_reader.consumer, sign_reader.error, log=log)
        sign_reader.consumer = sign_reader.error = None   # an error's traceback holds the reader too
        gc.collect()

    # Tracks: the same object linked across frames, sampled in the pass at up
    # to 5 fps. Only counts are published; the tracks themselves stay in
    # tracks_result for the moments step. Never fails the job.
    if detecting:
        progress('analyzing', 86)
        try:
            if tracker is not None:
                if tracker.error is not None:
                    raise tracker.error
                tracks_result = tracking.finish(tracker.consumer, log=log)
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
            tracks_result = None

    # Tags are the labels with a confirmed track; the 5% frame share stands
    # when tracking did not run. Everything below reads this.
    if detecting:
        result = detection.apply_track_tags(result, tracks_result)

    if detecting:
        tags = result['tags']
        events = result.get('events') or []
        summary = detection.summarize(result)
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

    # Private evidence. Never fails the job: see evidence.py.
    try:
        progress('analyzing', 88)
        if sheet is not None and sheet.error is not None:
            log(f'Contact sheet skipped: {sheet.error}')
            private, artifacts = evidence.collect(args.video_path, metadata, None, log=log, route_record=route_record)
        else:
            private, artifacts = evidence.collect(
                args.video_path, metadata, args.out_dir, log=log,
                tiles=sheet.consumer.frames if sheet is not None else [], route_record=route_record)
    except ImportError as exc:
        log(f'Evidence skipped, missing dependency: {exc}')
        private, artifacts = {}, []
    if signs_record is not None:
        private.setdefault('provenance', {})['signs'] = signs_record

    # The video risk score (BADAS-Open), fused into the moments below. Private
    # like them. Never fails the job: see risk_stage.
    if detecting:
        progress('analyzing', 88)
    vision, vision_reason, private['risk'], analyzer_version = risk_stage(
        args.video_path, detecting, log=log)

    # Candidate incident moments. Private too: "something happened at 0:26"
    # belongs with the evidence, not on the public video. Never fails the job.
    try:
        progress('analyzing', 89)
        if meter.error is not None:
            raise meter.error
        shifts, cuts = meter.consumer.result()
        private['moments'], moment_artifacts = moments.find(
            args.video_path, metadata, args.out_dir, model=model, device=device, log=log,
            vision=vision, vision_reason=vision_reason,
            looks_like_dashcam=(metadata.get('classification') or {}).get('looks_like_dashcam', True) is not False,
            tracks_result=tracks_result, shifts=shifts, cuts=cuts, box=box)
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

    # Named sounds, such as a siren. The owner decides whether visitors see
    # them, so private too. Its model is gone again when this returns.
    private['sounds'] = sounds_stage(args.video_path, detecting)

    # The dashcam's own overlay: clock, speed, position. The uploader's
    # location and speed, so private like the rest. Never fails the job.
    try:
        progress('analyzing', 89)
        if reader is not None and reader.error is not None:
            raise reader.error
        private['overlay'] = overlay.read(args.video_path, metadata, log=log,
                                          sampler=reader.consumer if reader is not None else None)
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

    # The written summary, last. The detection model goes first, so the two are
    # never in memory together. Every guard goes with it: the traceback of a
    # failed step's error can lead back to the pass, and so to the model.
    model = sampler = made = tracker = sheet = meter = reader = sign_reader = guards = consumers = None
    if story is not None:
        progress('analyzing', 89)
    text = summary_stage(story, metadata, started)
    # Public, so only where the text came from: a reason such as a dropped
    # crash sentence would give away what stays private.
    if text:
        # The model writes about the road, light and weather only; what was in
        # view is the detector's to say.
        summary = ' '.join(filter(None, [text, detection.in_view(result)]))
        metadata['summary'] = {'source': 'model', 'model': narrative.CHOSEN_MODEL}
    else:
        metadata['summary'] = {'source': 'template'}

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
