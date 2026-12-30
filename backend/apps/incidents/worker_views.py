"""The worker's way in: evidence images, uploaded while a job is running."""

from __future__ import annotations

import json
import logging
import re
import uuid

from django.core.exceptions import ImproperlyConfigured
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.incidents import plate_readings
from apps.incidents.models import EvidenceArtifact
from apps.incidents.services import sha256_hex
from apps.storage import upload_private_bytes
from apps.videos.media import media_urls
from apps.videos.models import Video
from apps.videos.worker_auth import worker_required
from apps.videos.worker_services import current_analysis_run

logger = logging.getLogger(__name__)

MAX_ARTIFACT_BYTES = 10 * 1024 * 1024
KINDS = {kind for kind, _ in EvidenceArtifact.KIND_CHOICES}
SHA256_PATTERN = re.compile(r'^[0-9a-fA-F]{64}$')

# Decided by the bytes, not by the filename or the declared type: the file is
# served back to a browser, and only images belong in this bucket.
SIGNATURES = (
    (b'\xff\xd8\xff', 'image/jpeg', 'jpg'),
    (b'\x89PNG\r\n\x1a\n', 'image/png', 'png'),
)


def _sniff(data: bytes) -> tuple[str, str] | None:
    for signature, content_type, extension in SIGNATURES:
        if data.startswith(signature):
            return content_type, extension
    return None


def _optional_float(value) -> float | None:
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _bbox(value) -> list[int] | None:
    """[x, y, w, h] from the form's JSON, or None if absent or malformed."""
    try:
        box = json.loads(value) if value else None
    except (TypeError, ValueError):
        return None
    if (isinstance(box, list) and len(box) == 4
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in box)):
        return box
    return None


def _source_photo(video, value) -> dict:
    """Link a crop to the owner's photo it was cut from -- only if that
    photo belongs to this video."""
    if not value:
        return {}
    try:
        source = uuid.UUID(str(value))
    except ValueError:
        return {}
    if EvidenceArtifact.objects.filter(id=source, video=video, kind='photo').exists():
        return {'source_artifact_id': str(source)}
    return {}


def _optional_int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _bad_request(detail: str) -> JsonResponse:
    return JsonResponse({'success': False, 'error': detail}, status=400)


@csrf_exempt
@require_http_methods(['POST'])
@worker_required
def upload_artifact_view(request, job_id):
    """POST /api/videos/worker/jobs/<job_id>/artifacts/ -- multipart, one image.

    Accepted only from the worker that holds the job, while it is processing:
    a finished or reassigned job cannot gain evidence after the fact.
    """
    worker_id = (request.POST.get('worker_id') or '').strip()
    video = Video.objects.filter(id=job_id).first()
    if video is None:
        return JsonResponse({'success': False, 'error': 'Job not found'}, status=404)
    if not worker_id or video.worker_id != worker_id:
        return _bad_request('Worker does not own this job')
    if video.analysis_status != 'processing':
        return _bad_request(f'Cannot add evidence to a job in state: {video.analysis_status}')

    kind = request.POST.get('kind') or ''
    if kind not in KINDS:
        return _bad_request(f'Unknown artifact kind: {kind!r}')

    upload = request.FILES.get('file')
    if upload is None:
        return _bad_request('file is required')
    if upload.size > MAX_ARTIFACT_BYTES:
        return _bad_request(f'Artifact is larger than {MAX_ARTIFACT_BYTES} bytes')

    data = upload.read()
    sniffed = _sniff(data)
    if sniffed is None:
        return _bad_request('Artifact must be a JPEG or PNG image')
    content_type, extension = sniffed

    digest = sha256_hex(data)
    claimed = (request.POST.get('sha256') or '').strip().lower()
    if claimed and (not SHA256_PATTERN.match(claimed) or claimed != digest):
        # Damaged in transit, or the worker hashed something else. Either way
        # this is not the file the worker vouched for.
        return _bad_request('sha256 does not match the uploaded bytes')

    run = current_analysis_run(video.id)
    artifact_id = uuid.uuid4()
    path = f'{video.id}/{run.id if run else "unattributed"}/{artifact_id}.{extension}'
    try:
        upload_private_bytes(path, data, content_type)
    except Exception as exc:
        logger.error('Evidence upload failed for %s: %s', video.id, exc)
        return JsonResponse({'success': False, 'error': 'Storage rejected the artifact'}, status=502)

    EvidenceArtifact.objects.create(
        id=artifact_id,
        video=video,
        run=run,
        kind=kind,
        storage_path=path,
        content_type=content_type,
        sha256=digest,
        t_seconds=_optional_float(request.POST.get('t_seconds')),
        bbox=_bbox(request.POST.get('bbox')),
        width=_optional_int(request.POST.get('width')),
        height=_optional_int(request.POST.get('height')),
        label=(request.POST.get('label') or '')[:255],
        analyzer_version=(request.POST.get('analyzer_version') or '')[:50],
        metadata=_source_photo(video, request.POST.get('source_artifact_id')),
    )
    return JsonResponse({'success': True, 'artifact_id': str(artifact_id), 'sha256': digest})


def _json_body(request) -> dict:
    try:
        data = json.loads(request.body)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@csrf_exempt
@require_http_methods(['POST'])
@worker_required
def claim_plates_view(request):
    """POST /api/videos/worker/plates/claim/ -- take the next clip whose owner asked for its plates."""
    worker_id = str(_json_body(request).get('worker_id') or '').strip()[:255]
    if not worker_id:
        return _bad_request('worker_id is required')
    reading = plate_readings.claim_next_reading(worker_id)
    if reading is None:
        return JsonResponse({'reading': None})
    url = media_urls(reading.video, original=True)['playback_url']
    if not url:
        # Storage would not sign it. That says nothing about the video.
        plate_readings.fail_reading(reading.video_id, str(reading.claim_id), 'download', count=False)
        return JsonResponse({'success': False, 'error': 'Storage is not available'}, status=502)
    return JsonResponse({'reading': {
        'video_id': str(reading.video_id), 'claim_id': str(reading.claim_id), 'video_url': url}})


@csrf_exempt
@require_http_methods(['POST'])
@worker_required
def upload_plates_view(request, video_id):
    """POST /api/videos/worker/plates/<video_id>/ -- multipart: claim_id, source_sha256, result, picture_1, ...

    `result` is the result.json of plate_reader.py and picture_N shows its Nth
    plate. No answer and no log line repeats what was sent.
    """
    pictures = []
    for number in range(1, len(request.FILES) + 1):
        upload = request.FILES.get(f'picture_{number}')
        # Before read(), so an oversized file is never loaded into memory.
        if upload is None or number > plate_readings.MAX_PLATES or upload.size > plate_readings.MAX_PICTURE_BYTES:
            return _bad_request('The pictures are too many, too large or not numbered in order')
        pictures.append(upload.read())
    try:
        plate_readings.accept_reading(
            video_id, (request.POST.get('claim_id') or '').strip(), request.POST.get('result') or '', pictures,
            source_sha256=(request.POST.get('source_sha256') or '').strip())
    except plate_readings.ReadingRefused as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=409)
    except ImproperlyConfigured:
        logger.error('The plates of %s cannot be stored: incident encryption is not configured', video_id)
        return JsonResponse({'success': False, 'error': 'Incident storage is not configured'}, status=503)
    except Exception as exc:
        logger.error('Storing the plates of %s failed: %s', video_id, type(exc).__name__)
        return JsonResponse({'success': False, 'error': 'Could not store the result'}, status=502)
    return JsonResponse({'success': True})


@csrf_exempt
@require_http_methods(['POST'])
@worker_required
def fail_plates_view(request, video_id):
    """POST /api/videos/worker/plates/<video_id>/fail/ -- the plates could not be read."""
    data = _json_body(request)
    try:
        status = plate_readings.fail_reading(
            video_id, str(data.get('claim_id') or '').strip(), str(data.get('error') or ''))
    except plate_readings.ReadingRefused as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=409)
    return JsonResponse({'success': True, 'status': status})
