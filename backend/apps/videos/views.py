import logging
import math
import os
from uuid import UUID

from django.views.decorators.csrf import csrf_exempt

from django.http import JsonResponse
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch
from django.utils import timezone
from django.conf import settings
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
from apps.accounts.views import unique_username, username_conflict_response
from apps.videos.models import Video, VideoComment, VideoCommentLike, VideoLike
from apps.videos.classification import dashcam_classification
from apps.videos.tagging import normalize_video_tags, serialize_video_tags
from apps.store import (
    current_clerk_user_id as resolve_current_clerk_user_id,
    get_identity,
    is_authenticated,
    parse_json_request,
    response_envelope,
)

logger = logging.getLogger(__name__)


def _auth_required() -> JsonResponse:
    return JsonResponse({'detail': 'Authentication required.'}, status=401)
from apps.incidents.services import record_upload
from apps.storage import upload_bytes_to_supabase
from apps.videos.cleanup import delete_video_storage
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


def _profile_for_clerk_user_id(clerk_user_id: str) -> Profile | None:
    try:
        return Profile.objects.get(clerk_user_id=clerk_user_id)
    except Profile.DoesNotExist:
        return None


def _looks_like_clerk_identifier(value: str | None) -> bool:
    if not value:
        return False

    text = str(value).strip().lower()
    return text.startswith('user_') or text.startswith('org_')


def _public_profile_fields(clerk_user_id: str, profile: Profile | None) -> tuple[str, str, str]:
    fallback_username, fallback_display_name = _fallback_identity_display(clerk_user_id)
    if not profile:
        return fallback_username, fallback_display_name, ''

    username_candidate = (profile.username or '').strip()
    display_name_candidate = (profile.display_name or '').strip()
    email_local_part = ((profile.email or '').split('@', 1)[0] if profile.email else '').strip().lower().replace(' ', '_')

    # Treat a value as unusable only when it is effectively the Clerk identifier.
    username_is_identifier = (
        not username_candidate
        or username_candidate.lower() == clerk_user_id.lower()
        or (email_local_part and username_candidate.lower() == email_local_part and _looks_like_clerk_identifier(email_local_part))
    )
    display_name_is_identifier = (
        not display_name_candidate
        or display_name_candidate.lower() == clerk_user_id.lower()
        or (email_local_part and display_name_candidate.lower() == email_local_part and _looks_like_clerk_identifier(email_local_part))
    )

    username = username_candidate if not username_is_identifier else fallback_username
    display_name = display_name_candidate if not display_name_is_identifier else fallback_display_name
    return username, display_name, profile.avatar_url or ''


def _fallback_identity_display(clerk_user_id: str) -> tuple[str, str]:
    # Avoid leaking raw Clerk IDs into public UI when profile records are missing.
    normalized = str(clerk_user_id or '').strip()
    if not normalized:
        return ('dash_user', 'Dash User')

    safe_tail = normalized.split('_')[-1][-6:].lower()
    if not safe_tail:
        return ('dash_user', 'Dash User')

    return (f'dash_{safe_tail}', f'Dash User {safe_tail.upper()}')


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
    username, display_name, avatar_url = _public_profile_fields(comment.user_clerk_user_id, profile)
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


def _serialize_comment_row(row: dict, *, profiles_by_clerk_id: dict[str, Profile] | None = None) -> dict:
    profile = _owner_profile(row['user_clerk_user_id'], profiles_by_clerk_id)
    username, display_name, avatar_url = _public_profile_fields(row['user_clerk_user_id'], profile)
    return {
        'id': str(row['id']),
        'video_id': str(row['video_id']),
        'parent_comment_id': None,
        'user_clerk_user_id': row['user_clerk_user_id'],
        'username': username,
        'display_name': display_name,
        'avatar_url': avatar_url,
        'text': row['text'],
        'likes_count': 0,
        'liked': False,
        'replies': [],
        'created_at': row['created_at'].isoformat() if hasattr(row['created_at'], 'isoformat') else row['created_at'],
        'updated_at': row['updated_at'].isoformat() if hasattr(row['updated_at'], 'isoformat') else row['updated_at'],
    }


def _owner_profile(owner_clerk_user_id: str, profiles_by_clerk_id: dict[str, Profile] | None) -> Profile | None:
    """The profile of a video's owner or a comment's author.

    From the preloaded dict when given (no key, no profile), else looked up.
    """
    if profiles_by_clerk_id is None:
        return _profile_for_clerk_user_id(owner_clerk_user_id)
    return profiles_by_clerk_id.get(owner_clerk_user_id)


def _video_author_payload(video: Video, *, profiles_by_clerk_id: dict[str, Profile] | None = None) -> dict:
    profile = _owner_profile(video.owner_clerk_user_id, profiles_by_clerk_id)
    username, display_name, avatar_url = _public_profile_fields(video.owner_clerk_user_id, profile)
    return {
        'username': username,
        'display_name': display_name,
        'avatar_url': avatar_url,
    }


def _video_author_payload_from_owner(owner_clerk_user_id: str) -> dict:
    profile = _profile_for_clerk_user_id(owner_clerk_user_id)
    username, display_name, avatar_url = _public_profile_fields(owner_clerk_user_id, profile)
    return {
        'username': username,
        'display_name': display_name,
        'avatar_url': avatar_url,
    }


def _derived_state_fields(approval_status: str, analysis_status: str) -> dict:
    """The derived state for a raw row, via the model property that defines it."""
    stand_in = Video(approval_status=approval_status, analysis_status=analysis_status)
    return {'state': stand_in.state, 'state_label': stand_in.state_label}


def _serialize_video_row(
    row: dict | Video,
    *,
    include_defaults: bool = True,
    liked_video_ids: set[UUID] | None = None,
    profiles_by_clerk_id: dict[str, Profile] | None = None,
) -> dict:
    if isinstance(row, Video):
        payload = row.to_dict()
        payload.update(_video_author_payload(row, profiles_by_clerk_id=profiles_by_clerk_id))
        # Not a getattr default: that would run the count query even when annotated.
        payload['likes_count'] = row.likes_count if hasattr(row, 'likes_count') else row.likes.count()
        payload['comments_count'] = row.comments_count if hasattr(row, 'comments_count') else row.comments.count()
        payload['liked'] = bool(liked_video_ids and row.id in liked_video_ids)
        return payload

    video_data = {
        'id': str(row['id']),
        'owner_clerk_user_id': row['owner_clerk_user_id'],
        'title': row['title'],
        'description': row['description'],
        'visibility': row['visibility'],
        'status': row['status'],
        'original_filename': row.get('original_filename', ''),
        'upload_url': row.get('upload_url', ''),
        'playback_url': row.get('playback_url', ''),
        'thumbnail_url': row.get('thumbnail_url', ''),
        'duration_seconds': row.get('duration_seconds', 0),
        'views': row.get('views', 0),
        'tags': serialize_video_tags(row.get('tags', [])),
        'created_at': row['created_at'].isoformat() if hasattr(row['created_at'], 'isoformat') else row['created_at'],
        'updated_at': row['updated_at'].isoformat() if hasattr(row['updated_at'], 'isoformat') else row['updated_at'],
        'deleted_at': row['deleted_at'].isoformat() if hasattr(row['deleted_at'], 'isoformat') else row['deleted_at'],
        'username': _public_profile_fields(row['owner_clerk_user_id'], _owner_profile(row['owner_clerk_user_id'], profiles_by_clerk_id))[0],
        'display_name': _public_profile_fields(row['owner_clerk_user_id'], _owner_profile(row['owner_clerk_user_id'], profiles_by_clerk_id))[1],
        'avatar_url': _public_profile_fields(row['owner_clerk_user_id'], _owner_profile(row['owner_clerk_user_id'], profiles_by_clerk_id))[2],
        'likes_count': row.get('likes_count', 0),
        'comments_count': row.get('comments_count', 0),
        'liked': bool(liked_video_ids and str(row['id']) in liked_video_ids),
    }

    if include_defaults:
        video_data.update(
            {
                'analysis_status': row.get('analysis_status', 'pending') or 'pending',
                'analysis_stage': row.get('analysis_stage', 'queued') or 'queued',
                'analysis_progress': row.get('analysis_progress', 0) or 0,
                'analysis_requested_at': row.get('analysis_requested_at').isoformat() if row.get('analysis_requested_at') and hasattr(row.get('analysis_requested_at'), 'isoformat') else None,
                'analysis_started_at': row.get('analysis_started_at').isoformat() if row.get('analysis_started_at') and hasattr(row.get('analysis_started_at'), 'isoformat') else None,
                'analysis_completed_at': row.get('analysis_completed_at').isoformat() if row.get('analysis_completed_at') and hasattr(row.get('analysis_completed_at'), 'isoformat') else None,
                'analysis_failed_at': row.get('analysis_failed_at').isoformat() if row.get('analysis_failed_at') and hasattr(row.get('analysis_failed_at'), 'isoformat') else None,
                'analysis_error': row.get('analysis_error', '') or '',
                'approval_status': row.get('approval_status', 'pending_review') or 'pending_review',
                # Derived through an unsaved Video rather than reimplemented
                # here. This branch serializes raw query rows instead of model
                # instances, and a second copy of the rules is exactly the
                # duplication the derived state exists to remove.
                **_derived_state_fields(
                    row.get('approval_status') or 'pending_review',
                    row.get('analysis_status') or 'pending',
                ),
                'dashcam_classification': dashcam_classification(row.get('ai_metadata')),
                'approval_decided_by': row.get('approval_decided_by', '') or '',
                'approval_decided_at': row.get('approval_decided_at').isoformat() if row.get('approval_decided_at') and hasattr(row.get('approval_decided_at'), 'isoformat') else None,
                'worker_id': row.get('worker_id'),
                'worker_name': row.get('worker_name', '') or '',
                'worker_claimed_at': row.get('worker_claimed_at').isoformat() if row.get('worker_claimed_at') and hasattr(row.get('worker_claimed_at'), 'isoformat') else None,
                'worker_last_seen_at': row.get('worker_last_seen_at').isoformat() if row.get('worker_last_seen_at') and hasattr(row.get('worker_last_seen_at'), 'isoformat') else None,
                'ai_summary': row.get('ai_summary', '') or '',
                'ai_tags': row.get('ai_tags', []) or [],
                'ai_events': row.get('ai_events', []) or [],
                'ai_metadata': row.get('ai_metadata', {}) or {},
            }
        )

    return video_data


def _serialize_video_card(
    video: Video | dict,
    liked_video_ids: set[UUID] | None = None,
    *,
    profiles_by_clerk_id: dict[str, Profile] | None = None,
) -> dict:
    return _serialize_video_row(video, liked_video_ids=liked_video_ids, profiles_by_clerk_id=profiles_by_clerk_id)


def _normalize_video_payload_tags(payload: dict, default_source: str = 'user') -> list[dict[str, str]]:
    return normalize_video_tags(payload.get('tags', []), default_source=default_source)


# The largest value Video.duration_seconds, an IntegerField, holds on PostgreSQL.
_MAX_DURATION_SECONDS = 2147483647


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
        title=str(payload.get('title') or 'Untitled dashcam clip').strip(),
        description=str(payload.get('description') or '').strip(),
        visibility=visibility,
        status='pending',
        original_filename=str(payload.get('original_filename') or payload.get('filename') or ''),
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
        video = Video.objects.get(id=video_uuid)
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

    object_path = f"{video.id}/{upload_file.name}"
    content_type = upload_file.content_type if hasattr(upload_file, 'content_type') else None

    data = upload_file.read()
    try:
        public_url = upload_bytes_to_supabase(object_path, data, content_type)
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
    thumbnail_url = ''
    thumbnail = request.FILES.get('thumbnail')
    if thumbnail is not None:
        try:
            thumbnail_url = upload_bytes_to_supabase(
                f"{video.id}/poster.jpg",
                thumbnail.read(),
                thumbnail.content_type or 'image/jpeg',
            )
        except Exception as exc:
            thumbnail_url = ''
            print(f'Thumbnail upload failed for {video.id}: {exc}')

    # Mark ready and leave it waiting to be started. It is not queued for
    # analysis here: nothing is analyzed until someone starts it, so analysis
    # capacity is spent deliberately rather than on everything uploaded.
    video.thumbnail_url = thumbnail_url
    video.playback_url = public_url
    video.status = 'ready'
    video.approval_status = 'pending_review'
    # Not 'cancelled': there was no run to cancel. Saying otherwise made every
    # reader special-case a brand new upload.
    video.analysis_status = 'not_started'
    video.analysis_stage = 'queued'
    video.analysis_requested_at = timezone.now()
    video.save(update_fields=[
        'playback_url', 'thumbnail_url', 'status', 'approval_status',
        'analysis_status', 'analysis_stage', 'analysis_requested_at', 'updated_at',
    ])
    open_analysis_run(video, video.owner_clerk_user_id)

    return JsonResponse(response_envelope('video-uploaded', {'video': video.to_dict()}), status=200)
    

def video_detail_view(request, video_id):
    # GET /api/videos/<video_id>/ - return the full video object and metadata.
    if request.method != 'GET':
        return _method_not_allowed('GET')

    try:
        video_uuid = UUID(str(video_id))
    except ValueError:
        return JsonResponse({'detail': 'Invalid video_id format.'}, status=400)

    video = Video.objects.filter(id=video_uuid).values(
        'id',
        'owner_clerk_user_id',
        'title',
        'description',
        'visibility',
        'status',
        'original_filename',
        'upload_url',
        'playback_url',
        'thumbnail_url',
        'duration_seconds',
        'views',
        'tags',
        'created_at',
        'updated_at',
        'deleted_at',
        # Analysis state must be selected explicitly. Without these,
        # _serialize_video_row falls back to its defaults and every video
        # reports 'pending' with empty AI results regardless of the database.
        'analysis_status',
        'analysis_stage',
        'analysis_progress',
        'analysis_requested_at',
        'analysis_started_at',
        'analysis_completed_at',
        'analysis_failed_at',
        'analysis_error',
        'approval_status',
        'approval_decided_by',
        'approval_decided_at',
        'worker_id',
        'worker_name',
        'worker_claimed_at',
        'worker_last_seen_at',
        'ai_summary',
        'ai_tags',
        'ai_events',
        'ai_metadata',
    ).first()
    if video is None or video['deleted_at'] is not None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    current_clerk_user_id = resolve_current_clerk_user_id(request)

    # Private videos are visible only to their owner (and admins). 'unlisted' stays
    # reachable by direct link -- that is the point of unlisted. Answer 404 rather
    # than 403 so the endpoint does not confirm that a private video exists.
    if video['visibility'] == 'private' and not _can_view_private(current_clerk_user_id, video['owner_clerk_user_id']):
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    if request.headers.get('X-Skip-View-Count') not in ('1', 'true', 'True'):
        # Increment view count on user-initiated opens only.
        Video.objects.filter(id=video_uuid).update(views=F('views') + 1)
        video['views'] = (video.get('views') or 0) + 1

    video_data = _serialize_video_row(video)
    video_data.update(_video_author_payload_from_owner(video['owner_clerk_user_id']))
    video_data['likes_count'] = VideoLike.objects.filter(video_id=video_uuid).count()
    video_data['comments_count'] = VideoComment.objects.filter(video_id=video_uuid).count()
    video_data['liked'] = bool(
        current_clerk_user_id
        and VideoLike.objects.filter(video_id=video_uuid, user_clerk_user_id=current_clerk_user_id).exists()
    )
    video_data['shares_count'] = 0

    return JsonResponse(response_envelope('video', {'video': video_data}), status=200)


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

    return JsonResponse(response_envelope('video-status', {'video': {'id': str(video.id), 'status': video.status}}), status=200)


def search_videos(request):
    # GET /api/videos/search/?q=...&page=1&limit=20
    if request.method != 'GET':
        return _method_not_allowed('GET')

    q = str(request.GET.get('q') or '').strip()
    try:
        page = max(1, int(request.GET.get('page', 1)))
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
    select_fields = [
        'id',
        'owner_clerk_user_id',
        'title',
        'description',
        'visibility',
        'status',
        'original_filename',
        'upload_url',
        'playback_url',
        'thumbnail_url',
        'duration_seconds',
        'views',
        'tags',
        'created_at',
        'updated_at',
        'deleted_at',
    ]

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
            .order_by('-rank', '-created_at')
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
        ).order_by('-created_at')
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
        _serialize_video_card(video, liked_video_ids, profiles_by_clerk_id=profiles_by_clerk_id)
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

    # Increment view count.
    video.views += 1
    video.save(update_fields=['views', 'updated_at'])

    return JsonResponse(
        response_envelope(
            'video-view',
            {
                'video': {
                    'id': str(video.id),
                    'views': video.views,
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

    video = Video.objects.filter(id=video_uuid, deleted_at__isnull=True).values('id').first()
    if video is None:
        return JsonResponse({'detail': 'Video not found.'}, status=404)

    current_clerk_user_id = resolve_current_clerk_user_id(request)

    if request.method == 'GET':
        try:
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
        except Exception:
            # Production fallback for deployments that have the older comment schema.
            rows = list(
                VideoComment.objects.filter(video_id=video_uuid)
                .order_by('created_at')
                .values('id', 'video_id', 'user_clerk_user_id', 'text', 'created_at', 'updated_at')
            )
            profiles_by_clerk_id = _profiles_by_clerk_id({row['user_clerk_user_id'] for row in rows})
            comments = [_serialize_comment_row(row, profiles_by_clerk_id=profiles_by_clerk_id) for row in rows]
            count = len(comments)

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

    return JsonResponse(response_envelope('video-tags', {'video': video.to_dict()}), status=200)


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
    return JsonResponse(response_envelope('video-analysis-requested', {'video': video.to_dict()}), status=200)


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
    return JsonResponse(response_envelope('video-approval', {'video': video.to_dict()}), status=200)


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
        payload = parse_json_request(request)
        updated_fields = []

        # First, so that a rejected value saves nothing else from the request.
        if 'visibility' in payload:
            visibility = str(payload['visibility']).strip()
            if visibility not in dict(Video.VISIBILITY_CHOICES):
                return JsonResponse({'detail': 'visibility must be public, unlisted or private.'}, status=400)
            video.visibility = visibility
            updated_fields.append('visibility')
        if 'title' in payload:
            video.title = str(payload.get('title', video.title)).strip() or video.title
            updated_fields.append('title')
        if 'description' in payload:
            video.description = str(payload.get('description', video.description)).strip()
            updated_fields.append('description')
        if 'tags' in payload and isinstance(payload.get('tags'), list):
            tags = _normalize_video_payload_tags(payload, default_source='user')
            # An owner cannot record admin tags, whatever source the client sends.
            video.tags = [{**tag, 'source': 'user'} if tag['source'] == 'admin' else tag for tag in tags]
            updated_fields.append('tags')

        if updated_fields:
            updated_fields.append('updated_at')
            video.save(update_fields=updated_fields)

        return JsonResponse(response_envelope('video', {'video': video.to_dict()}), status=200)

    # DELETE - soft delete
    video.deleted_at = timezone.now()
    video.status = 'deleted'
    video.save(update_fields=['deleted_at', 'status', 'updated_at'])
    return JsonResponse({'detail': 'Video deleted.', 'video_id': str(video.id)}, status=200)
