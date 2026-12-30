"""Worker API views for desktop worker communication."""

import json
import logging

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.accounts.auth import admin_required
from apps.incidents.services import photos_for_worker
from apps.videos.media import media_urls, media_urls_for_many
from apps.videos.models import AnalysisRun, Video, Worker
from apps.videos.visitor_copies import CopyRefused, accept_copy, claim_next_copy, fail_copy, stored_areas, wanted_mutes
from apps.videos.worker_auth import worker_required
from apps.videos.worker_serializers import (
    WorkerStatusSerializer,
    WorkerHeartbeatSerializer,
    JobDto,
    JobClaimSerializer,
    JobProgressSerializer,
    JobCompleteSerializer,
    JobFailSerializer,
    JobCancelSerializer,
    QueueEntrySerializer,
)
from apps.videos.worker_services import (
    claimable_jobs,
    decide_approval,
    failed_analyses,
    stuck_analyses,
    reorder_queue,
    review_queue,
    get_or_create_worker,
    apply_worker_heartbeat,
    get_next_pending_job,
    claim_job,
    update_job_progress,
    complete_job,
    fail_job,
    cancel_job,
    reset_stale_jobs,
    admin_retry_job,
    requeue_stale_version,
    STALE_PROCESSING_MINUTES,
)

logger = logging.getLogger(__name__)


def _json_object(request, empty_as_object=False):
    """Parse the request body as a JSON object.

    Returns the dict, or a 400 JsonResponse: 'Invalid JSON' when the body does
    not parse, 'JSON body must be an object' when it parses to a list, null, a
    number, a string or a bool. With empty_as_object an empty body is {}.
    Callers return the response when `isinstance(result, JsonResponse)`.
    """
    if empty_as_object and not request.body:
        return {}
    try:
        data = json.loads(request.body)
    except ValueError:  # JSONDecodeError and UnicodeDecodeError are subclasses
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'JSON body must be an object'}, status=400)
    return data


@require_http_methods(["GET"])
@worker_required
def worker_status(request):
    """GET /api/videos/worker/status/?worker_id=... - Return a worker's stored status.

    The bearer token is shared by every worker, so the caller names the worker
    it asks about. Read-only: an unknown worker is a 404, never a new row.
    """
    worker_id = (request.GET.get('worker_id') or '').strip()
    if not worker_id:
        return JsonResponse({'error': 'worker_id is required'}, status=400)

    worker = Worker.objects.filter(id=worker_id).first()
    if worker is None:
        return JsonResponse({'error': 'Worker not found'}, status=404)

    return JsonResponse({
        'worker_id': worker.id,
        'status': worker.status,
        'last_seen_at': worker.last_seen_at.isoformat() if worker.last_seen_at else None,
        'current_job_id': str(worker.current_job) if worker.current_job else None,
    })


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def worker_heartbeat(request):
    """POST /api/worker/heartbeat/ - Send worker heartbeat and status."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    
    serializer = WorkerHeartbeatSerializer(data=data)
    if not serializer.is_valid():
        return JsonResponse({'error': 'Invalid heartbeat data', 'details': serializer.errors}, status=400)
    
    validated_data = serializer.validated_data
    worker_id = validated_data['worker_id']
    status = validated_data['status']
    current_job_id = validated_data.get('current_job_id')
    stage = validated_data.get('stage', '')
    progress = validated_data.get('progress', 0)
    
    # Shared with the worker WebSocket, so both transports mean the same thing
    # by a heartbeat. worker_name is accepted for wire compatibility but the
    # worker record is keyed on worker_id.
    worker = apply_worker_heartbeat(worker_id, status, current_job_id, stage, progress)

    return JsonResponse({
        'worker_id': worker.id,
        'status': worker.status,
        'last_seen_at': worker.last_seen_at.isoformat() if worker.last_seen_at else None,
    })


@require_http_methods(["GET"])
@worker_required
def get_next_job(request):
    """GET /api/worker/jobs/next/ - Get next pending job without claiming it."""
    job = get_next_pending_job()
    
    if not job:
        return JsonResponse({
            'job': None,
            'message': 'No pending jobs'
        })
    
    serializer = JobDto(job)
    # Photos the owner attached to the incident report, for the analyzer to
    # read text from. Signed URLs, so none of it is reachable afterwards.
    job_data = {**serializer.data, 'photos': photos_for_worker(job.id)}
    return JsonResponse({
        'job': job_data,
        'message': 'Job available for claiming'
    })


# The all-videos table loads in one request and sorts client-side, which is
# simple and fine at the current corpus size. This ceiling is the point where
# that stops being true: past it the response is truncated and flagged, rather
# than growing unboundedly, and the table needs real pagination instead.
ALL_VIDEOS_LIMIT = 2000


def _queue_payloads(groups: dict, limit=200) -> dict:
    """Serialize several queues, {name: queryset} -> {name: rows}.

    Each video's run history comes in one extra query, and every private
    video's links across all the groups are signed in one storage request
    rather than one per row: the all-videos table can hold 2,000 rows.
    """
    loaded = {name: list(queryset[:limit]) for name, queryset in groups.items()}
    videos = [video for group in loaded.values() for video in group]

    runs_by_video = {}
    if videos:
        for run in AnalysisRun.objects.filter(
            video_id__in={video.id for video in videos}
        ).order_by('-attempt_number'):
            runs_by_video.setdefault(run.video_id, []).append(run)

    # A video listed in two groups is signed once.
    unique_videos = list({video.id: video for video in videos}.values())
    urls = media_urls_for_many(unique_videos, original=True)

    for video in videos:
        # Newest attempt first, which is what the serializer's helpers expect.
        video.prefetched_runs = runs_by_video.get(video.id, [])
        video.media_urls = urls[str(video.id)]

    return {name: QueueEntrySerializer(group, many=True).data for name, group in loaded.items()}


@require_http_methods(["GET"])
@worker_required
def queue_board(request):
    """GET /api/videos/worker/jobs/board/ - every video the worker window lists.

    One request for the four groups the window shows as a single list:
    running, queued (in run order), awaiting review, and failed. The desktop
    app polls this every ten seconds, and one call instead of four keeps it
    well clear of the rate limit in front of the backend.

    `stuck` names the running videos whose worker has gone quiet, by the same
    rule "Free stuck" uses, so the window can say which ones that would free.
    """
    running = Video.objects.filter(
        analysis_status='processing', deleted_at__isnull=True,
    ).order_by('created_at')

    payload = _queue_payloads({
        'running': running,
        'queued': claimable_jobs(),
        'review': review_queue(),
        'failed': failed_analyses(),
    })

    return JsonResponse({
        **payload,
        'stuck': [str(video_id) for video_id in stuck_analyses().values_list('id', flat=True)],
    })


@require_http_methods(["GET"])
@admin_required
def all_videos(request):
    """GET /api/videos/admin/all/ - every video, with its state and details.

    The queue views answer "what should run next"; this answers "what is the
    state of everything", which is a different question and had no home. It is
    also how a corpus-wide re-run is watched: `analyzer_version` per row shows
    what has been re-analyzed and what is still on the old model.

    Deliberately unpaginated and unsorted beyond a stable newest-first default:
    the client holds the whole list and sorts it by column. That is the right
    trade at this size and the wrong one later -- see the limit note below.
    """
    videos = Video.objects.filter(deleted_at__isnull=True)

    # _queue_payloads caps at 200, which would silently truncate a table whose
    # whole promise is "every video". Pass an explicit ceiling and tell the
    # caller when it was hit, so the UI can say so rather than quietly lie.
    total = videos.count()
    entries = _queue_payloads({'items': videos}, limit=ALL_VIDEOS_LIMIT)['items']

    return JsonResponse({
        'count': len(entries),
        'total': total,
        'truncated': total > len(entries),
        'limit': ALL_VIDEOS_LIMIT,
        'items': entries,
    })


@require_http_methods(["GET"])
@admin_required
def moderation_overview(request):
    """GET /api/videos/admin/moderation/ - everything needing a human decision.

    Three groups, because each needs a different action and conflating them
    hides the difference:

    - awaiting review: nobody has judged it yet
    - failed: analysis broke, so there was nothing to judge
    - stuck: claims to be processing but its worker went quiet, which is the
      case nobody notices -- the site shows a progress bar that will never
      move and no error is ever raised

    Reuses the worker queue serializer so a moderator and the desktop app
    describe the same video the same way, attempt history included.
    """
    groups = {
        'awaiting_review': review_queue(),
        'failed': failed_analyses(),
        'stuck': stuck_analyses(),
    }

    payload = _queue_payloads(groups)
    counts = {name: len(entries) for name, entries in payload.items()}
    counts['total'] = sum(counts.values())

    return JsonResponse({'counts': counts, 'groups': payload})


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def worker_decide_approval(request, job_id):
    """POST /api/videos/worker/jobs/{job_id}/approval/ - approve or reject.

    Worker-token authenticated rather than Clerk: the desktop app holds the
    worker token, and whoever runs it is the operator making these decisions.
    That token can already claim jobs and write analysis results, so approving
    is not a wider grant -- but it does mean the token approves as well as
    processes. The Clerk-authenticated endpoint for owners still exists.
    """
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data

    approve = data.get('approve')
    if not isinstance(approve, bool):
        return JsonResponse({'error': 'approve must be provided as a boolean'}, status=400)

    result = decide_approval(job_id, approve=approve, decided_by=data.get('decided_by') or 'worker')
    if not result['success']:
        return JsonResponse(result, status=409)

    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def reorder_queue_view(request):
    """POST /api/videos/worker/jobs/reorder/ - set the order the queue runs in."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data

    result = reorder_queue(data.get('video_ids'))
    if not result['success']:
        return JsonResponse(result, status=400)

    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def claim_job_view(request, job_id):
    """POST /api/worker/jobs/{job_id}/claim/ - Claim a job for processing."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    
    serializer = JobClaimSerializer(data=data)
    if not serializer.is_valid():
        return JsonResponse({'error': 'Invalid claim data', 'details': serializer.errors}, status=400)
    
    validated_data = serializer.validated_data
    worker_id = validated_data['worker_id']
    worker_name = validated_data['worker_name']
    
    result = claim_job(job_id, worker_id, worker_name)
    
    if not result['success']:
        return JsonResponse(result, status=409)  # Conflict
    
    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def update_job_progress_view(request, job_id):
    """POST /api/worker/jobs/{job_id}/progress/ - Update job progress."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    
    serializer = JobProgressSerializer(data=data)
    if not serializer.is_valid():
        return JsonResponse({'error': 'Invalid progress data', 'details': serializer.errors}, status=400)
    
    validated_data = serializer.validated_data
    worker_id = validated_data['worker_id']
    stage = validated_data['stage']
    progress = validated_data['progress']
    
    result = update_job_progress(job_id, worker_id, stage, progress)
    
    if not result['success']:
        return JsonResponse(result, status=400)
    
    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def complete_job_view(request, job_id):
    """POST /api/worker/jobs/{job_id}/complete/ - Mark job as complete with analysis results."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    
    serializer = JobCompleteSerializer(data=data)
    if not serializer.is_valid():
        return JsonResponse({'error': 'Invalid complete data', 'details': serializer.errors}, status=400)
    
    validated_data = serializer.validated_data
    worker_id = validated_data['worker_id']
    summary = validated_data['summary']
    tags = validated_data.get('tags', [])
    events = validated_data.get('events', [])
    metadata = validated_data.get('metadata', {})
    
    result = complete_job(
        job_id, worker_id, summary, tags, events, metadata,
        source_sha256=validated_data.get('source_sha256', ''),
        private_evidence=validated_data.get('private') or {})
    
    if not result['success']:
        return JsonResponse(result, status=400)
    
    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def fail_job_view(request, job_id):
    """POST /api/worker/jobs/{job_id}/fail/ - Mark job as failed."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    
    serializer = JobFailSerializer(data=data)
    if not serializer.is_valid():
        return JsonResponse({'error': 'Invalid fail data', 'details': serializer.errors}, status=400)
    
    validated_data = serializer.validated_data
    worker_id = validated_data['worker_id']
    error = validated_data['error']
    stage = validated_data.get('stage')
    
    result = fail_job(job_id, worker_id, error, stage)
    
    if not result['success']:
        return JsonResponse(result, status=400)
    
    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def cancel_job_view(request, job_id):
    """POST /api/worker/jobs/{job_id}/cancel/ - Cancel/release a job."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    
    serializer = JobCancelSerializer(data=data)
    if not serializer.is_valid():
        return JsonResponse({'error': 'Invalid cancel data', 'details': serializer.errors}, status=400)
    
    validated_data = serializer.validated_data
    worker_id = validated_data['worker_id']
    reason = validated_data.get('reason', '')
    
    result = cancel_job(job_id, worker_id, reason)
    
    if not result['success']:
        return JsonResponse(result, status=400)
    
    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def requeue_stale_version_view(request):
    """POST /api/worker/jobs/requeue-stale/ - Requeue every analyzed video not on
    the given analyzer_version, so an algorithm change can re-run the corpus.

    Worker-authenticated: the desktop worker knows its own analyzer version and
    passes it, keeping analyze.py the single source of truth for the version.
    """
    data = _json_object(request, empty_as_object=True)
    if isinstance(data, JsonResponse):
        return data

    analyzer_version = str(data.get('analyzer_version') or '').strip()
    if not analyzer_version:
        return JsonResponse({'error': 'analyzer_version is required'}, status=400)
    requested_by = str(data.get('worker_id') or 'worker')

    result = requeue_stale_version(analyzer_version, requested_by=requested_by)
    if not result['success']:
        return JsonResponse(result, status=400)
    return JsonResponse(result)


def _parse_timeout_minutes(request):
    """The reset-stale timeout as an int, or the 400 response refusing it."""
    try:
        timeout_minutes = int(request.GET.get('timeout_minutes', STALE_PROCESSING_MINUTES))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'timeout_minutes must be a whole number'}, status=400)

    # A zero or negative timeout would reset jobs a live worker is holding,
    # which is the one thing this must not do.
    if timeout_minutes < 1:
        return JsonResponse({'error': 'timeout_minutes must be at least 1'}, status=400)

    return timeout_minutes


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def worker_reset_stale_view(request):
    """POST /api/videos/worker/jobs/reset-stale/ - free jobs whose worker died.

    A worker that crashes mid-job leaves the video claimed and 'processing'
    forever: requeue skips it deliberately, so it cannot be yanked from a worker
    that is genuinely running it, and nothing else ever clears it. The site then
    shows a progress bar that will never move. That happened here -- a UI crash
    orphaned a job, and clearing it needed a hand-authenticated admin call.

    Worker-authenticated, like requeue-stale and for the same reason: this is
    queue maintenance, and the worker is both what orphans jobs and what needs
    them back. The token can already claim, cancel and requeue the whole corpus,
    so this grants nothing new.
    """
    timeout_minutes = _parse_timeout_minutes(request)
    if isinstance(timeout_minutes, JsonResponse):
        return timeout_minutes

    return JsonResponse(reset_stale_jobs(timeout_minutes))


@csrf_exempt
@require_http_methods(["POST"])
@admin_required
def admin_retry_job_view(request, job_id):
    """POST /api/admin/jobs/{job_id}/retry/ - Admin: Retry a failed/cancelled job."""
    result = admin_retry_job(job_id)
    
    if not result['success']:
        return JsonResponse(result, status=400)
    
    return JsonResponse(result)


@csrf_exempt
@require_http_methods(["POST"])
@admin_required
def reset_stale_jobs_view(request):
    """POST /api/videos/admin/jobs/reset-stale/ - Admin: Reset stale processing jobs."""
    timeout_minutes = _parse_timeout_minutes(request)
    if isinstance(timeout_minutes, JsonResponse):
        return timeout_minutes

    return JsonResponse(reset_stale_jobs(timeout_minutes))


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def claim_copy_view(request):
    """POST /api/videos/worker/copies/claim/ - take the next video that needs a copy for visitors.

    Independent of analysis: a clip gets its copy whether or not anyone
    approves it for analysis.
    """
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    worker_id = str(data.get('worker_id') or '').strip()[:255]
    if not worker_id:
        return JsonResponse({'error': 'worker_id is required'}, status=400)

    # A worker from before voices were muted would publish what people say.
    if data.get('mutes_voices') is not True:
        return JsonResponse({'copy': None})

    video = claim_next_copy(worker_id)
    if video is None:
        return JsonResponse({'copy': None})

    url = media_urls(video, original=True)['playback_url']
    if not url:
        # Storage would not sign it. That says nothing about the video.
        fail_copy(video.id, worker_id, 'The original could not be opened.', count=False)
        return JsonResponse({'error': 'Storage is not available'}, status=502)
    mute = wanted_mutes(video)
    answer = {
        'video_id': str(video.id),
        'video_url': url,
        'max_bytes': settings.MAX_UPLOAD_BYTES,
        'voices': {'find': True} if mute is None else {'mute': mute},
    }
    # The version was read with the claim: if the areas change after it, the copy is refused.
    areas = stored_areas(video)
    if areas is not None or settings.REQUIRE_COPY_APPROVAL:
        answer.update(areas=areas, areas_version=video.blur_version)
    return JsonResponse({'copy': answer})


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def upload_copy_view(request, video_id):
    """POST /api/videos/worker/copies/<video_id>/ - multipart: the finished copy (file) and its still (poster)."""
    copy, still = request.FILES.get('file'), request.FILES.get('poster')
    if copy is None or still is None:
        return JsonResponse({'success': False, 'error': 'file and poster are required'}, status=400)
    # Before read(), so an oversized file is never loaded into memory.
    if copy.size > settings.MAX_UPLOAD_BYTES:
        return JsonResponse({'success': False, 'error': 'The copy is too large'}, status=413)

    try:
        status = accept_copy(
            video_id,
            (request.POST.get('worker_id') or '').strip(),
            copy.read(),
            still.read(),
            sha256=(request.POST.get('sha256') or '').strip(),
            source_sha256=(request.POST.get('source_sha256') or '').strip(),
            muted=request.POST.get('muted') or '',
            areas_version=(request.POST.get('areas_version') or '').strip(),
            areas=request.POST.get('areas'),
        )
    except CopyRefused as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=409)
    except Exception:
        logger.exception('Storing the copy of video %s failed', video_id)
        return JsonResponse({'success': False, 'error': 'Could not store the copy'}, status=502)
    return JsonResponse({'success': True, 'copy_status': status})


@csrf_exempt
@require_http_methods(["POST"])
@worker_required
def fail_copy_view(request, video_id):
    """POST /api/videos/worker/copies/<video_id>/fail/ - the copy could not be made."""
    data = _json_object(request)
    if isinstance(data, JsonResponse):
        return data
    try:
        status = fail_copy(video_id, str(data.get('worker_id') or '').strip(), str(data.get('error') or ''))
    except CopyRefused as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=409)
    return JsonResponse({'success': True, 'copy_status': status})
