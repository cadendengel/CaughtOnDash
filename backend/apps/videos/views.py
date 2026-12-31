import logging
import math
import os
from uuid import UUID

from django.views.decorators.csrf import csrf_exempt

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch
from django.utils import timezone
from django.conf import settings
from django.core.cache import cache
from django.db.models import TextField, Q
from django.db.models.functions import Cast

# Optional Postgres full-text search imports. We import inside a try/except
# so this file continues to work under sqlite (tests/local dev) without
# requiring Postgres-specific dependencies at import time.
try:
    from django.contrib.postgres.search import SearchVector, SearchQuery, SearchRank
    HAS_PG_SEARCH = True
except Exception:
    HAS_PG_SEARCH = False

from apps.accounts.models import AdminUser, Profile
from apps.accounts.auth import admin_required
from apps.accounts.public_identity import public_profile_fields
from apps.accounts.views import unique_username, username_conflict_response
from apps.videos.models import Video, VideoComment, VideoCommentLike, VideoLike
from apps.videos.serializers import serialize_video
from apps.videos.tagging import normalize_video_tags
from apps.store import (
    MalformedJSON,
    current_clerk_user_id as resolve_current_clerk_user_id,
    get_identity,
    is_authenticated,
    parse_json_request,
    parse_json_request_strict,
    response_envelope,
)

logger = logging.getLogger(__name__)


def _auth_required() -> JsonResponse:
    return JsonResponse({'detail': 'Authentication required.'}, status=401)
from apps.incidents import plate_readings
from apps.incidents.models import EvidenceRecord
from apps.incidents.services import record_upload, sounds_for
from apps.storage import SUPABASE_PRIVATE_VIDEO_BUCKET, upload_private_bytes
from apps.videos.cleanup import delete_video_storage
from apps.videos.media import draft_urls, media_urls, visitors_may_play
from apps.videos.visitor_copies import (
    UPLOAD_FIELDS,
    AreasInvalid,
    CopyRefused,
    approve_copy,
    change_areas,
    copy_id,
    can_mute,
    clean_voice_choice,
    remove_replaced,
    review_state,
    set_original,
    set_visibility,
    set_voices,
    stored_areas,
    validate_areas,
    voices_for,
    waiting_for_check,
)
from apps.videos.worker_services import decide_approval, open_analysis_run, request_analysis


def _method_not_allowed(*allowed_methods: str) -> JsonResponse:
    return JsonResponse({'detail': 'Method not allowed.', 'allowed': list(allowed_methods)}, status=405)


def _is_owner(clerk_user_id: str, owner_clerk_user_id: str) -> bool:
    """True when the caller is the video's owner.

    Both values are compared as non-empty strings so an anonymous caller (empty
    id) never matches a video whose owner id is somehow also empty.
    """
    return bool(clerk_user_id) and clerk_user_id == owner_clerk_user_id


def _can_view_private(clerk_user_id: str, owner_clerk_user_id: str) -> bool:
    return _is_owner(clerk_user_id, owner_clerk_user_id) or AdminUser.is_admin_for(clerk_user_id)


# A viewer adds at most one view per video in this window.
VIEW_DEDUPE_SECONDS = 3600


def _viewer_key(request, clerk_user_id: str) -> str:
    """Identify the viewer for view dedupe: the Clerk id, else the client IP.

    The IP is the rightmost non-empty X-Forwarded-For entry (the one the
    nearest proxy added, which a client cannot spoof by prepending), else
    REMOTE_ADDR. daphne runs without proxy headers, so REMOTE_ADDR alone would
    be the proxy for every visitor.
    """
    if clerk_user_id:
        return f'user:{clerk_user_id}'
    forwarded = [
        part.strip()
        for part in (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')
        if part.strip()
    ]
    address = forwarded[-1] if forwarded else (request.META.get('REMOTE_ADDR') or 'unknown')
    return f'ip:{address}'


def _count_view(request, video_id, clerk_user_id: str) -> bool:
    """Count one view unless this viewer was counted for this video in the window.

    cache.add inserts only when the key is absent, so concurrent requests from
    one viewer count once; the F() update avoids lost increments. Returns
    whether a view was counted.
    """
    key = f'video-view:{video_id}:{_viewer_key(request, clerk_user_id)}'
    if not cache.add(key, 1, VIEW_DEDUPE_SECONDS):
        return False
    Video.objects.filter(id=video_id).update(views=F('views') + 1)
    return True


def _profile_for_clerk_user_id(clerk_user_id: str) -> Profile | None:
    try:
        return Profile.objects.get(clerk_user_id=clerk_user_id)
    except Profile.DoesNotExist:
        return None


def _profiles_by_clerk_id(clerk_user_ids: set[str]) -> dict[str, Profile]:
    return {
        profile.clerk_user_id: profile
        for profile in Profile.objects.filter(clerk_user_id__in=clerk_user_ids)
    }


def _serialize_comment(
    comment: VideoComment,
    liked_comment_ids: set[UUID] | None = None,
    *,
    profiles_by_clerk_id: dict[str, Profile] | None = None,
) -> dict:
    profile = _owner_profile(comment.user_clerk_user_id, profiles_by_clerk_id)
    username, display_name, avatar_url = public_profile_fields(comment.user_clerk_user_id, profile)
    replies = []
    if comment.parent_comment_id is None:
        replies = [
            _serialize_comment(reply, liked_comment_ids, profiles_by_clerk_id=profiles_by_clerk_id)
            for reply in comment.replies.all()
        ]

    return {
        'id': str(comment.id),
        'video_id': str(comment.video_id),
        'parent_comment_id': str(comment.parent_comment_id) if comment.parent_comment_id else None,
        'user_clerk_user_id': comment.user_clerk_user_id,
        'username': username,
        'display_name': display_name,
        'avatar_url': avatar_url,
        'text': comment.text,
        'likes_count': comment.likes_count if hasattr(comment, 'likes_count') else comment.likes.count(),
        'liked': bool(liked_comment_ids and comment.id in liked_comment_ids),
        'replies': replies,
        'created_at': comment.created_at.isoformat(),
        'updated_at': comment.updated_at.isoformat(),
    }


def _owner_profile(owner_clerk_user_id: str, profiles_by_clerk_id: dict[str, Profile] | None) -> Profile | None:
    """The profile of a video's owner or a comment's author.

    From the preloaded dict when given (no key, no profile), else looked up.
    """
    if profiles_by_clerk_id is None:
        return _profile_for_clerk_user_id(owner_clerk_user_id)
    return profiles_by_clerk_id.get(owner_clerk_user_id)


def _normalize_video_payload_tags(payload: dict, default_source: str = 'user') -> list[dict[str, str]]:
    return normalize_video_tags(payload.get('tags', []), default_source=default_source)


# The largest value Video.duration_seconds, an IntegerField, holds on PostgreSQL.
_MAX_DURATION_SECONDS = 2147483647

# Longest comment and video description a request may store. Enforced here, not
# in the models: rows saved before the limits stay as they are.
COMMENT_MAX_LENGTH = 2000
DESCRIPTION_MAX_LENGTH = 5000
_DESCRIPTION_TOO_LONG = f'description must be at most {DESCRIPTION_MAX_LENGTH} characters.'


def _parse_duration_seconds(value) -> int | None:
    """Whole seconds from a client's duration_seconds, or None if it is invalid.

    Missing, null or empty means 0; negatives clamp to 0.
    """
    if value is None or value == '':
        return 0

    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        return None

    if not math.isfinite(seconds) or seconds > _MAX_DURATION_SECONDS:
        return None

    return max(0, int(seconds))


def _fit_video_field(name: str, value: str) -> str:
    # PostgreSQL refuses a value longer than its column (SQLite does not), so
    # shorten rather than let the save answer 500. Not a 400: the web form
    # sends the file name as the title when the title is left blank.
    return value[:Video._meta.get_field(name).max_length].rstrip()


@csrf_exempt
def upload_url_view(request):
    # POST /api/videos/upload-url/ - create a presigned upload target for a new video.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    payload = parse_json_request(request)
    identity = get_identity(request, payload)
    if not is_authenticated(identity):
        return _auth_required()

    # Checked, not stored as sent: an unknown value used to be saved as-is,
    # and every visibility check compares against these three.
    visibility = str(payload.get('visibility') or 'public').strip() or 'public'
    if visibility not in dict(Video.VISIBILITY_CHOICES):
        return JsonResponse({'detail': 'visibility must be public, unlisted or private.'}, status=400)

    duration_seconds = _parse_duration_seconds(payload.get('duration_seconds'))
    if duration_seconds is None:
        return JsonResponse({'detail': 'duration_seconds must be a finite number of seconds.'}, status=400)

    description = str(payload.get('description') or '').strip()
    if len(description) > DESCRIPTION_MAX_LENGTH:
        return JsonResponse({'detail': _DESCRIPTION_TOO_LONG}, status=400)

    # Ensure profile exists. get_or_create, NOT update_or_create: identity's
    # username/display_name are id-derived placeholders when the caller omits
    # them, and overwriting an existing good profile with those downgraded every
    # poster's handle to their raw Clerk id (QA ISSUE-3). Creating a video must
    # never mutate the poster's profile.
    # The handle is cleaned and de-duplicated; a clash that still happens (a
    # concurrent sign-up) answers 409 before any Video row is created.
    try:
        with transaction.atomic():
            Profile.objects.get_or_create(
                clerk_user_id=identity['clerk_user_id'],
                defaults={
                    'email': identity['email'],
                    'username': unique_username(identity['username'], identity['clerk_user_id']),
                    'display_name': identity['display_name'],
                    'avatar_url': identity['avatar_url'],
                }
            )
    except IntegrityError:
        return username_conflict_response()

    # Create video record; storage upload will be handled by server-side upload endpoint
    video = Video.objects.create(
        owner_clerk_user_id=identity['clerk_user_id'],
        title=_fit_video_field('title', str(payload.get('title') or 'Untitled dashcam clip').strip()),
        description=description,
        visibility=visibility,
        status='pending',
        original_filename=_fit_video_field(
            'original_filename', str(payload.get('original_filename') or payload.get('filename') or '')),
        duration_seconds=duration_seconds,
        tags=_normalize_video_payload_tags(payload, default_source='user'),
    )

    # For simplicity we accept uploads via the backend at /api/videos/upload/.
    # Client should POST multipart/form-data with 'file' and 'video_id'.
    upload_endpoint = os.getenv('API_BASE', '') + '/api/videos/upload/' if os.getenv('API_BASE') else '/api/videos/upload/'

    return JsonResponse(
        response_envelope(
            'video-upload-url',
            {
                'video': video.to_dict(),
                'upload': {
                    'method': 'POST',
                    'url': upload_endpoint,
                    'headers': {},
                },
            },
        ),
        status=200,
    )



def _upload_too_large_response() -> JsonResponse:
    # Read at call time, so override_settings applies.
    limit = settings.MAX_UPLOAD_BYTES
    return JsonResponse({
        'detail': f'This video is too large. The limit is {limit // (1024 * 1024)} MB.',
        'max_bytes': limit,
    }, status=413)


@csrf_exempt
def upload_file_view(request):
    # POST /api/videos/upload/ - accept multipart file upload and store to Supabase
    if request.method != 'POST':
        return _method_not_allowed('POST')

    # Refuse a request that declares itself far too large before anything
    # reads request.POST or request.FILES, which parses the whole body. The
    # 5 MiB allowance covers the poster thumbnail and multipart overhead; the
    # exact check on the file's own size comes after parsing. A missing or
    # non-numeric length (a chunked request) skips this check.
    try:
        declared_length = int(request.META.get('CONTENT_LENGTH') or '')
    except (TypeError, ValueError):
        declared_length = None
    if declared_length is not None and declared_length > settings.MAX_UPLOAD_BYTES + 5 * 1024 * 1024:
        return _upload_too_large_response()

    # Accept either form data or JSON metadata
    video_id = request.POST.get('video_id') or request.headers.get('X-Video-Id')
    if not video_id:
        return JsonResponse({'detail': 'video_id is required (form field or X-Video-Id header).'}, status=400)

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'video_id must be a valid UUID.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid, deleted_at__isnull=True)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    # Only the video's owner may put a file behind it. Without this, anyone who
    # knew a video's id could replace its footage -- and since the upload is
    # fingerprinted as incident evidence, replace the evidence behind someone's
    # report. Identity is resolved the same way upload-url resolved it when the
    # record was created, so the two calls of one upload always agree.
    caller = get_identity(request)['clerk_user_id']
    if not _is_owner(caller, video.owner_clerk_user_id):
        return JsonResponse({'detail': 'You can only upload the file for your own video.'}, status=403)

    upload_file = request.FILES.get('file')
    if upload_file is None:
        return JsonResponse({'detail': 'file field is required.'}, status=400)

    # Checked before read(), so an oversized file is never loaded into memory
    # or sent to storage. The video stays as it was ('pending').
    if upload_file.size > settings.MAX_UPLOAD_BYTES:
        return _upload_too_large_response()

    content_type = upload_file.content_type if hasattr(upload_file, 'content_type') else None

    # Every upload goes to the private bucket: it can hold the position and
    # other data of the camera. Visitors get a copy without them, which a
    # worker makes (apps.videos.visitor_copies).
    video_object_path = f"videos/{video.id}/{upload_file.name}"

    data = upload_file.read()
    try:
        upload_private_bytes(
            video_object_path, data, content_type, bucket=SUPABASE_PRIVATE_VIDEO_BUCKET)
    except Exception:
        # Not a 'ready' video: it already has a file, and re-sending one can be
        # refused by storage. Filtered in the UPDATE, so a parallel upload that
        # has just succeeded is not overwritten either.
        Video.objects.filter(id=video.id).exclude(status='ready').update(
            status='failed', updated_at=timezone.now())
        # The exception text can carry storage's raw response and project ref:
        # log it here, and tell the caller only that it failed.
        logger.exception('Storing the file for video %s failed', video.id)
        return JsonResponse({'detail': 'Could not store the video. Please try again later.'}, status=500)

    # Fingerprinted from the same bytes that were stored, after storage
    # accepted them, so the record never describes a file that is not there.
    # Attributed to whoever the owner check just let through -- not to the
    # owner by default. The default once recorded an anonymous replacement,
    # made before that check existed, as the owner's own upload.
    record_upload(video, data, upload_file.name, content_type or '', caller)

    # A poster frame captured in the browser, if one came with the upload.
    # Analysis cannot supply this: approval happens first, and you cannot
    # approve what you cannot see. Failing to store it must not fail the
    # upload -- the video is the point, the thumbnail is a convenience.
    poster_object_path = ''
    thumbnail = request.FILES.get('thumbnail')
    if thumbnail is not None:
        poster_content_type = thumbnail.content_type or 'image/jpeg'
        try:
            upload_private_bytes(
                f"videos/{video.id}/poster.jpg", thumbnail.read(), poster_content_type,
                bucket=SUPABASE_PRIVATE_VIDEO_BUCKET)
            poster_object_path = f"videos/{video.id}/poster.jpg"
        except Exception:
            logger.warning('Storing the thumbnail for video %s failed', video.id, exc_info=True)

    # Mark ready and leave it waiting to be started. It is not queued for
    # analysis here: nothing is analyzed until someone starts it, so analysis
    # capacity is spent deliberately rather than on everything uploaded.
    video.status = 'ready'
    video.approval_status = 'pending_review'
    # Not 'cancelled': there was no run to cancel. Saying otherwise made every
    # reader special-case a brand new upload.
    video.analysis_status = 'not_started'
    video.analysis_stage = 'queued'
    video.analysis_requested_at = timezone.now()
    # A replaced file is not the one any worker claimed: drop the claim so the
    # old worker cannot report results for the old bytes.
    video.worker_id = None
    video.worker_name = ''
    video.worker_claimed_at = None
    video.worker_last_seen_at = None
    video.analysis_progress = 0
    video.analysis_error = ''
    with transaction.atomic():
        # Read again under a lock: a copy of the replaced file may just have
        # been accepted, or the visibility changed, while this one was stored.
        video.refresh_from_db(
            fields=[*UPLOAD_FIELDS, 'visibility'], from_queryset=Video.objects.select_for_update())
        replaced_private = set_original(video, video_object_path, poster_object_path)
        plate_pictures = plate_readings.clear_for_new_file(video)
        video.save(update_fields=[
            *UPLOAD_FIELDS,
            'status', 'approval_status', 'analysis_status', 'analysis_stage', 'analysis_requested_at',
            'worker_id', 'worker_name', 'worker_claimed_at', 'worker_last_seen_at',
            'analysis_progress', 'analysis_error',
            'updated_at',
        ])
    remove_replaced(video, replaced_private)
    plate_readings.remove_pictures(video.id, plate_pictures)
    open_analysis_run(video, video.owner_clerk_user_id)

    return JsonResponse(response_envelope('video-uploaded', {'video': video.to_dict(for_owner=True)}), status=200)
    

def video_detail_view(request, video_id):
    # GET /api/videos/<video_id>/ - return the full video object and metadata.
    if request.method != 'GET':
        return _method_not_allowed('GET')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    video = Video.objects.filter(id=video_uuid).first()
    if video is None or video.deleted_at is not None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    current_clerk_user_id = resolve_current_clerk_user_id(request)

    # Only public and unlisted videos are open by direct link. Anything else is
    # visible only to its owner (and admins), including a value stored before
    # edits were validated, such as 'Private'. Answer 404 rather than 403 so the
    # endpoint does not confirm that a private video exists.
    if video.visibility not in ('public', 'unlisted') and not _can_view_private(
            current_clerk_user_id, video.owner_clerk_user_id):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if request.headers.get('X-Skip-View-Count') not in ('1', 'true', 'True'):
        # Count user-initiated opens only, at most once per viewer per window.
        # The update does not refresh the instance.
        if _count_view(request, video_uuid, current_clerk_user_id):
            video.views = (video.views or 0) + 1

    # Only the owner and the admins may be sent the uploaded file.
    video_data = serialize_video(
        video,
        for_owner=_can_view_private(current_clerk_user_id, video.owner_clerk_user_id),
        profile=_profile_for_clerk_user_id(video.owner_clerk_user_id),
        liked=bool(
            current_clerk_user_id
            and VideoLike.objects.filter(video_id=video_uuid, user_clerk_user_id=current_clerk_user_id).exists()
        ),
        likes_count=VideoLike.objects.filter(video_id=video_uuid).count(),
        comments_count=VideoComment.objects.filter(video_id=video_uuid).count(),
    )
    video_data['shares_count'] = 0
    # Only here: the feed, search and the live updates never carry these.
    full = _can_view_private(current_clerk_user_id, video.owner_clerk_user_id)
    video_data['sounds'] = sounds_for(video, full=full)
    video_data['voices'] = voices_for(video, full=full)
    # Only for the owner, as in _video_to_review: whether there is a copy to check, or will be.
    if settings.REQUIRE_COPY_APPROVAL and _is_owner(current_clerk_user_id, video.owner_clerk_user_id):
        video_data['can_review_copy'] = review_state(video) != 'none'
        # As in Video.to_dict: until a copy is approved, its owner's player gets the uploaded file.
        video_data['playing_original'] = not visitors_may_play(video)

    return JsonResponse(response_envelope('video', {'video': video_data}), status=200)


def video_original_view(request, video_id):
    # GET /api/videos/<video_id>/original/ - a link to the uploaded file, for its owner and the admins.
    if request.method != 'GET':
        return _method_not_allowed('GET')

    video = Video.objects.filter(id=video_id, deleted_at__isnull=True, status='ready').first()
    if video is None or not _can_view_private(
            resolve_current_clerk_user_id(request), video.owner_clerk_user_id):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    url = media_urls(video, original=True)['playback_url']
    if not url:
        return JsonResponse({'detail': 'Could not open the original. Please try again later.'}, status=502)
    response = JsonResponse(response_envelope('video-original', {'url': url}), status=200)
    response['Cache-Control'] = 'no-store'
    return response


def videos_waiting_for_check_view(request):
    # GET /api/videos/waiting-for-check/ - the caller's own clips whose copy waits for their approval.
    if request.method != 'GET':
        return _method_not_allowed('GET')
    user_id = resolve_current_clerk_user_id(request)
    if not user_id:
        return _auth_required()
    videos = waiting_for_check(user_id) if settings.REQUIRE_COPY_APPROVAL else []
    response = JsonResponse(response_envelope('videos-waiting-for-check', {
        'videos': [{'id': str(video.id), 'title': video.title} for video in videos],
    }), status=200)
    response['Cache-Control'] = 'no-store'
    return response


def _video_to_review(request, video_id) -> Video | None:
    """The clip if the caller owns it and approval is required, else None. Admins do not count."""
    if not settings.REQUIRE_COPY_APPROVAL:
        return None
    video = Video.objects.filter(id=video_id, deleted_at__isnull=True, status='ready').first()
    if video is None or not _is_owner(resolve_current_clerk_user_id(request), video.owner_clerk_user_id):
        return None
    return video


def _copy_review_response(video, *, changed: bool = False) -> JsonResponse:
    """The copy, its areas and its links. A copy that cannot be opened answers 502.

    Not after a change (changed=True): that one was saved, so it is reported,
    with empty links.
    """
    state = review_state(video)
    urls = {'playback_url': '', 'thumbnail_url': ''}
    if state == 'to_approve':
        urls = draft_urls(video)
    elif state == 'approved':
        urls = media_urls(video)
    if state in ('to_approve', 'approved') and not urls['playback_url'] and not changed:
        return JsonResponse({'detail': 'Could not open the copy. Please try again later.'}, status=502)
    response = JsonResponse(response_envelope('video-copy-review', {'copy_review': {
        'state': state,
        'version': video.blur_version,
        'copy_id': copy_id(video) if state in ('to_approve', 'approved') else '',
        # All null while the areas were never set; an empty list blurs nothing.
        **(stored_areas(video) or {'width': None, 'height': None, 'areas': None}),
        'approved_at': video.copy_approved_at.isoformat() if video.copy_approved_at else None,
        **urls,
    }}), status=200)
    response['Cache-Control'] = 'no-store'
    return response


def _review_body(request) -> dict | JsonResponse:
    try:
        return parse_json_request_strict(request)
    except MalformedJSON as exc:
        return JsonResponse({'detail': str(exc)}, status=400)
    except RequestDataTooBig:
        return JsonResponse({'detail': 'The request is too large.'}, status=413)


@csrf_exempt
def video_copy_review_view(request, video_id):
    # GET /api/videos/<video_id>/copy-review/ - the copy waiting for the owner, and the areas it blurs.
    # PUT - change the areas: withdraws the approval and asks for a new copy.
    if request.method not in ('GET', 'PUT'):
        return _method_not_allowed('GET', 'PUT')
    video = _video_to_review(request, video_id)
    if video is None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)
    if request.method == 'GET':
        return _copy_review_response(video)

    payload = _review_body(request)
    if isinstance(payload, JsonResponse):
        return payload
    version = payload.get('version')
    if isinstance(version, bool) or not isinstance(version, int):
        return JsonResponse({'detail': 'version must be a whole number.'}, status=400)
    try:
        areas = validate_areas(payload.get('width'), payload.get('height'), payload.get('areas'))
        video = change_areas(video.id, version, areas)
    except AreasInvalid as exc:
        return JsonResponse({'detail': str(exc)}, status=400)
    except CopyRefused as exc:
        return JsonResponse({'detail': str(exc)}, status=409)
    return _copy_review_response(video, changed=True)


@csrf_exempt
def video_copy_approve_view(request, video_id):
    # POST /api/videos/<video_id>/copy-review/approve/ - show visitors the copy the owner looked at.
    if request.method != 'POST':
        return _method_not_allowed('POST')
    video = _video_to_review(request, video_id)
    if video is None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    payload = _review_body(request)
    if isinstance(payload, JsonResponse):
        return payload
    wanted = payload.get('copy_id')
    if not isinstance(wanted, str) or not wanted:
        return JsonResponse({'detail': 'copy_id is required.'}, status=400)
    try:
        video = approve_copy(video.id, wanted)
    except CopyRefused as exc:
        return JsonResponse({'detail': str(exc)}, status=409)
    except Exception:
        logger.exception('Publishing the approved copy of video %s failed', video_id)
        return JsonResponse({'detail': 'Could not publish the copy; it is not approved.'}, status=502)
    return _copy_review_response(video, changed=True)


def video_status_view(request, video_id):
    # GET /api/videos/<video_id>/status/ - return processing/upload status.
    if request.method != 'GET':
        return _method_not_allowed('GET')
    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if video.deleted_at is not None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if video.visibility == 'private' and not _can_view_private(
            resolve_current_clerk_user_id(request), video.owner_clerk_user_id):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    return JsonResponse(response_envelope('video-status', {'video': {'id': str(video.id), 'status': video.status}}), status=200)


# The highest page search_videos serves; a larger page is read as this one, so the
# OFFSET stays within what the database accepts.
MAX_SEARCH_PAGE = 1000


def search_videos(request):
    # GET /api/videos/search/?q=...&page=1&limit=20
    if request.method != 'GET':
        return _method_not_allowed('GET')

    q = str(request.GET.get('q') or '').strip()
    try:
        page = max(1, min(MAX_SEARCH_PAGE, int(request.GET.get('page', 1))))
    except Exception:
        page = 1
    try:
        limit = max(1, min(100, int(request.GET.get('limit', 20))))
    except Exception:
        limit = 20

    offset = (page - 1) * limit

    if not q:
        return JsonResponse(response_envelope('video-search', {'query': q, 'count': 0, 'items': []}), status=200)

    base_qs = Video.objects.filter(deleted_at__isnull=True, status='ready', visibility='public')

    # Prefer Postgres full-text search when available and configured.
    if HAS_PG_SEARCH and 'postgres' in settings.DATABASES['default']['ENGINE']:
        vector = (
            SearchVector('title', weight='A') +
            SearchVector('description', weight='B') +
            SearchVector(Cast('tags', TextField()), weight='C')
        )
        query = SearchQuery(q)
        annotated = (
            base_qs
            .annotate(
                likes_count=Count('likes', distinct=True),
                comments_count=Count('comments', distinct=True),
            )
            .annotate(search=vector)
            .filter(search=query)
            .annotate(rank=SearchRank(vector, query))
            .order_by('-rank', '-created_at', '-id')
        )
        count = annotated.count()
        results = annotated[offset: offset + limit]
    else:
        # SQLite or other DB fallback: use simple ILIKE/contains queries across
        # title, description and the JSON tags text.
        filtered = base_qs.annotate(
            likes_count=Count('likes', distinct=True),
            comments_count=Count('comments', distinct=True),
        ).filter(
            Q(title__icontains=q) | Q(description__icontains=q) | Q(tags__icontains=q)
        ).order_by('-created_at', '-id')
        count = filtered.count()
        results = filtered[offset: offset + limit]

    # Likes and owner profiles are loaded once, for the videos on this page only.
    page_videos = list(results)
    current_clerk_user_id = resolve_current_clerk_user_id(request)
    liked_video_ids = set()
    if current_clerk_user_id and page_videos:
        liked_video_ids = set(
            VideoLike.objects.filter(
                user_clerk_user_id=current_clerk_user_id,
                video_id__in=[video.id for video in page_videos],
            ).values_list('video_id', flat=True)
        )
    profiles_by_clerk_id = {
        profile.clerk_user_id: profile
        for profile in Profile.objects.filter(clerk_user_id__in={video.owner_clerk_user_id for video in page_videos})
    }
    items = [
        serialize_video(
            video,
            profile=profiles_by_clerk_id.get(video.owner_clerk_user_id),
            liked=video.id in liked_video_ids,
            likes_count=video.likes_count,
            comments_count=video.comments_count,
        )
        for video in page_videos
    ]

    return JsonResponse(response_envelope('video-search', {'query': q, 'count': count, 'items': items}), status=200)


@csrf_exempt
def video_view_count_view(request, video_id):
    # POST /api/videos/<video_id>/view/ - increment the view count once per play.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid, deleted_at__isnull=True)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    current_clerk_user_id = resolve_current_clerk_user_id(request)
    if video.visibility == 'private' and not _can_view_private(
        current_clerk_user_id, video.owner_clerk_user_id
    ):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    # Count at most one view per viewer per window, then answer the stored
    # count whether or not this call counted.
    _count_view(request, video_uuid, current_clerk_user_id)
    views = Video.objects.filter(id=video_uuid).values_list('views', flat=True).first() or 0

    return JsonResponse(
        response_envelope(
            'video-view',
            {
                'video': {
                    'id': str(video.id),
                    'views': views,
                }
            },
        ),
        status=200,
    )


@csrf_exempt
def video_like_view(request, video_id):
    # POST /api/videos/<video_id>/like/ - toggle a like for the current user.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid, deleted_at__isnull=True)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if video.visibility == 'private' and not _can_view_private(
        resolve_current_clerk_user_id(request), video.owner_clerk_user_id
    ):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    payload = parse_json_request(request)
    identity = get_identity(request, payload)
    if not is_authenticated(identity):
        # An unauthenticated caller would otherwise like AS the shared blank
        # profile -- anonymous engagement attributed to one id (QA ISSUE-7).
        return _auth_required()

    like = VideoLike.objects.filter(video=video, user_clerk_user_id=identity['clerk_user_id']).first()
    liked = False

    if like is None:
        VideoLike.objects.create(video=video, user_clerk_user_id=identity['clerk_user_id'])
        liked = True
    else:
        like.delete()

    return JsonResponse(
        response_envelope(
            'video-like',
            {
                'video': {
                    'id': str(video.id),
                    'likes_count': VideoLike.objects.filter(video=video).count(),
                    'liked': liked,
                }
            },
        ),
        status=200,
    )


@csrf_exempt
def video_comments_view(request, video_id):
    # GET /api/videos/<video_id>/comments/ - list comments.
    # POST /api/videos/<video_id>/comments/ - add a comment.
    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    video = Video.objects.filter(id=video_uuid, deleted_at__isnull=True).values(
        'id', 'visibility', 'owner_clerk_user_id').first()
    if video is None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    current_clerk_user_id = resolve_current_clerk_user_id(request)

    if video['visibility'] == 'private' and not _can_view_private(current_clerk_user_id, video['owner_clerk_user_id']):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if request.method == 'GET':
        top_level_comments = list(
            VideoComment.objects.filter(video_id=video_uuid, parent_comment__isnull=True)
            .annotate(likes_count=Count('likes', distinct=True))
            .prefetch_related(
                Prefetch(
                    'replies',
                    queryset=VideoComment.objects.annotate(likes_count=Count('likes', distinct=True)).order_by('created_at'),
                )
            )
            .order_by('created_at')
        )

        all_comments = list(top_level_comments)
        for comment in top_level_comments:
            all_comments.extend(comment.replies.all())
        comment_ids = {comment.id for comment in all_comments}

        liked_comment_ids = set()
        if current_clerk_user_id and comment_ids:
            liked_comment_ids = set(
                VideoCommentLike.objects.filter(
                    comment_id__in=comment_ids,
                    user_clerk_user_id=current_clerk_user_id,
                ).values_list('comment_id', flat=True)
            )

        profiles_by_clerk_id = _profiles_by_clerk_id({comment.user_clerk_user_id for comment in all_comments})
        comments = [
            _serialize_comment(comment, liked_comment_ids, profiles_by_clerk_id=profiles_by_clerk_id)
            for comment in top_level_comments
        ]
        count = len(comment_ids)

        return JsonResponse(
            response_envelope(
                'video-comments',
                {
                    'video_id': str(video['id']),
                    'count': count,
                    'items': comments,
                },
            ),
            status=200,
        )

    if request.method == 'POST':
        payload = parse_json_request(request)
        text = str(payload.get('text') or '').strip()
        identity = get_identity(request, payload)
        if not is_authenticated(identity):
            return _auth_required()

        if not text:
            return JsonResponse({'detail': 'text is required.'}, status=400)

        if len(text) > COMMENT_MAX_LENGTH:
            return JsonResponse(
                {'detail': f'text must be at most {COMMENT_MAX_LENGTH} characters.'}, status=400)

        parent_comment = None
        parent_comment_id_raw = payload.get('parent_comment_id')
        if parent_comment_id_raw:
            try:
                parent_comment_uuid = UUID(str(parent_comment_id_raw))
            except ValueError:
                return JsonResponse({'detail': 'parent_comment_id must be a valid UUID.'}, status=400)

            try:
                parent_comment = VideoComment.objects.get(
                    id=parent_comment_uuid,
                    video_id=video_uuid,
                    parent_comment__isnull=True,
                )
            except VideoComment.DoesNotExist:
                return JsonResponse({'detail': 'Parent comment not found.'}, status=404)

        comment = VideoComment.objects.create(
            video_id=video_uuid,
            parent_comment=parent_comment,
            user_clerk_user_id=identity['clerk_user_id'],
            text=text,
        )

        return JsonResponse(
            response_envelope(
                'video-comment',
                {
                    'comment': _serialize_comment(comment, set()),
                },
            ),
            status=201,
        )

    # Any other method fell through to an implicit None here, which Django turns
    # into a 500 rather than a 405.
    return _method_not_allowed('GET', 'POST')


@csrf_exempt
def video_comment_like_view(request, comment_id):
    # POST /api/videos/comments/<comment_id>/like/ - toggle a like for a comment or reply.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    try:
        comment_uuid = UUID(str(comment_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid comment_id format.'}, status=400)

    try:
        comment = VideoComment.objects.select_related('video').get(
            id=comment_uuid,
            video__deleted_at__isnull=True,
        )
    except VideoComment.DoesNotExist:
        return JsonResponse({'detail': 'Comment not found.'}, status=404)

    if comment.video.visibility == 'private' and not _can_view_private(
            resolve_current_clerk_user_id(request), comment.video.owner_clerk_user_id):
        return JsonResponse({'detail': 'Comment not found.'}, status=404)

    payload = parse_json_request(request)
    identity = get_identity(request, payload)
    if not is_authenticated(identity):
        return _auth_required()

    like = VideoCommentLike.objects.filter(comment=comment, user_clerk_user_id=identity['clerk_user_id']).first()
    liked = False

    if like is None:
        VideoCommentLike.objects.create(comment=comment, user_clerk_user_id=identity['clerk_user_id'])
        liked = True
    else:
        like.delete()

    likes_count = VideoCommentLike.objects.filter(comment=comment).count()

    return JsonResponse(
        response_envelope(
            'video-comment-like',
            {
                'comment': {
                    'id': str(comment.id),
                    'video_id': str(comment.video.id),
                    'parent_comment_id': str(comment.parent_comment_id) if comment.parent_comment_id else None,
                    'likes_count': likes_count,
                    'liked': liked,
                }
            },
        ),
        status=200,
    )


@csrf_exempt
@admin_required
def admin_video_delete_view(request, video_id):
    # DELETE /api/admin/videos/<video_id>/ - permanently remove a video and cascaded comments/likes.
    if request.method != 'DELETE':
        return _method_not_allowed('DELETE')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    # Storage first: if it refuses, keep the row so a retry can still find the paths.
    try:
        delete_video_storage(video)
    except Exception as exc:
        logger.error('Could not delete storage for video %s: %s', video.id, exc)
        return JsonResponse({'detail': 'Storage would not delete the video files; nothing was removed.'}, status=502)

    video.delete()
    return JsonResponse({'detail': 'Video deleted.', 'video_id': str(video_uuid)}, status=200)


@csrf_exempt
@admin_required
def admin_comment_delete_view(request, comment_id):
    # DELETE /api/admin/comments/<comment_id>/ - permanently remove a comment or reply.
    if request.method != 'DELETE':
        return _method_not_allowed('DELETE')

    try:
        comment_uuid = UUID(str(comment_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid comment_id format.'}, status=400)

    try:
        comment = VideoComment.objects.select_related('video').get(id=comment_uuid)
    except VideoComment.DoesNotExist:
        return JsonResponse({'detail': 'Comment not found.'}, status=404)

    comment.delete()
    return JsonResponse(
        {
            'detail': 'Comment deleted.',
            'comment_id': str(comment_uuid),
            'video_id': str(comment.video.id),
        },
        status=200,
    )


@csrf_exempt
@admin_required
def admin_video_tags_view(request, video_id):
    # PATCH /api/videos/admin/videos/<video_id>/tags/ - update a video's tags.
    if request.method != 'PATCH':
        return _method_not_allowed('PATCH')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    payload = parse_json_request(request)
    if 'tags' not in payload or not isinstance(payload.get('tags'), list):
        return JsonResponse({'detail': 'tags must be provided as a list.'}, status=400)

    video.tags = _normalize_video_payload_tags(payload, default_source='admin')
    video.save(update_fields=['tags', 'updated_at'])

    return JsonResponse(response_envelope('video-tags', {'video': video.to_dict(for_owner=True)}), status=200)


@csrf_exempt
def video_request_analysis_view(request, video_id):
    # POST /api/videos/<video_id>/analyze/ - owner re-queues the video for analysis.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid, deleted_at__isnull=True)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    # Owner or admin. Unlike /manage/, admins are allowed here: re-running
    # analysis is not destructive and is part of moderating bad AI output.
    caller = resolve_current_clerk_user_id(request)
    if not (_is_owner(caller, video.owner_clerk_user_id) or AdminUser.is_admin_for(caller)):
        return JsonResponse({'detail': 'You do not have permission to analyze this video.'}, status=403)

    result = request_analysis(video_uuid, requested_by=caller)
    if not result['success']:
        return JsonResponse({'detail': result['error']}, status=409)

    video.refresh_from_db()
    return JsonResponse(response_envelope('video-analysis-requested', {'video': video.to_dict(for_owner=True)}), status=200)


@csrf_exempt
def video_approval_view(request, video_id):
    # POST /api/videos/<video_id>/approval/ - approve or reject for analysis.
    if request.method != 'POST':
        return _method_not_allowed('POST')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid, deleted_at__isnull=True)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    caller = resolve_current_clerk_user_id(request)
    if not (_is_owner(caller, video.owner_clerk_user_id) or AdminUser.is_admin_for(caller)):
        return JsonResponse({'detail': 'You do not have permission to review this video.'}, status=403)

    payload = parse_json_request(request)
    if 'approve' not in payload or not isinstance(payload.get('approve'), bool):
        return JsonResponse({'detail': 'approve must be provided as a boolean.'}, status=400)

    result = decide_approval(video_uuid, approve=payload['approve'], decided_by=caller)
    if not result['success']:
        return JsonResponse({'detail': result['error']}, status=409)

    video.refresh_from_db()
    return JsonResponse(response_envelope('video-approval', {'video': video.to_dict(for_owner=True)}), status=200)


@csrf_exempt
def video_update_delete_view(request, video_id):
    # PATCH / DELETE for video metadata or soft-delete.
    # csrf_exempt like every other write view here: auth is a Bearer JWT, not a
    # Django session, so there is no CSRF cookie/token to check. Without this the
    # CSRF middleware 403s every PATCH/DELETE, so an owner cannot edit or delete
    # their own video through the API at all (QA ISSUE-9).
    # Being exempt, it is reachable by any client: the ownership check below is
    # what limits PATCH and DELETE to the video's owner.
    if request.method not in ('PATCH', 'DELETE'):
        return _method_not_allowed('PATCH', 'DELETE')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    try:
        video = Video.objects.get(id=video_uuid)
    except Video.DoesNotExist:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if video.deleted_at is not None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    # Only the owner may edit or remove a video. Admins have their own dedicated
    # endpoints (admin_video_delete_view / admin_video_tags_view) and are not
    # granted an implicit bypass here.
    identity = get_identity(request, parse_json_request(request) if request.method == 'PATCH' else None)
    if not _is_owner(identity['clerk_user_id'], video.owner_clerk_user_id):
        return JsonResponse({'detail': 'You do not have permission to modify this video.'}, status=403)

    if request.method == 'PATCH':
        try:
            payload = parse_json_request_strict(request)
        except MalformedJSON as exc:
            return JsonResponse({'detail': str(exc)}, status=400)
        updated_fields = []

        # First, so that a rejected value saves nothing else from the request
        # and the visibility block below moves no files for it.
        description = None
        if payload.get('description') is not None:
            description = str(payload['description']).strip()
            if len(description) > DESCRIPTION_MAX_LENGTH:
                return JsonResponse({'detail': _DESCRIPTION_TOO_LONG}, status=400)

        share_sounds = payload.get('share_sounds')
        if 'share_sounds' in payload:
            if not isinstance(share_sounds, bool):
                return JsonResponse({'detail': 'share_sounds must be true or false.'}, status=400)
            if share_sounds and not (sounds_for(video, full=True) or {}).get('items'):
                return JsonResponse({'detail': 'This video has no list of sounds to show.'}, status=400)

        voices = None
        if 'voices' in payload:
            try:
                voices = clean_voice_choice(payload['voices'])
            except ValueError as exc:
                return JsonResponse({'detail': str(exc)}, status=400)
            if not can_mute(video):
                return JsonResponse({'detail': 'The sound of this video cannot be changed here.'}, status=409)

        if 'visibility' in payload:
            visibility = str(payload['visibility']).strip()
            if visibility not in dict(Video.VISIBILITY_CHOICES):
                return JsonResponse({'detail': 'visibility must be public, unlisted or private.'}, status=400)
            # Moves the files first and saves the new visibility with them; a
            # failed move answers 502 and saves nothing from the request.
            if video.visibility != visibility:
                try:
                    set_visibility(video, visibility)
                except Exception:
                    logger.exception('Moving the files of video %s failed', video.id)
                    return JsonResponse(
                        {'detail': 'Could not move the video files; visibility was not changed.'}, status=502)
        # A null title or description counts as not sent: str(None) would save 'None'.
        if payload.get('title') is not None:
            title = str(payload['title']).strip()
            video.title = _fit_video_field('title', title) or video.title
            updated_fields.append('title')
        if description is not None:
            video.description = description
            updated_fields.append('description')
        if 'tags' in payload and isinstance(payload.get('tags'), list):
            tags = _normalize_video_payload_tags(payload, default_source='user')
            # An owner cannot record admin tags, whatever source the client sends.
            video.tags = [{**tag, 'source': 'user'} if tag['source'] == 'admin' else tag for tag in tags]
            updated_fields.append('tags')

        if updated_fields:
            updated_fields.append('updated_at')
            video.save(update_fields=updated_fields)
        if share_sounds is not None:
            EvidenceRecord.objects.filter(video=video).update(sounds_shared=share_sounds)
        if voices is not None:
            set_voices(video, voices)

        video_data = video.to_dict(for_owner=True)
        video_data['voices'] = voices_for(video, full=True)
        return JsonResponse(response_envelope('video', {'video': video_data}), status=200)

    # DELETE - soft delete
    video.deleted_at = timezone.now()
    video.status = 'deleted'
    video.save(update_fields=['deleted_at', 'status', 'updated_at'])
    return JsonResponse({'detail': 'Video deleted.', 'video_id': str(video.id)}, status=200)
