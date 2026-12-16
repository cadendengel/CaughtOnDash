import base64
import uuid
from datetime import datetime, timezone

from django.http import JsonResponse
from django.db.models import Count, Q

from apps.accounts.models import Profile
from apps.videos.classification import dashcam_classification
from apps.videos.models import Video, VideoLike
from apps.videos.tagging import serialize_video_tags
from apps.videos.views import _derived_state_fields
from apps.store import current_clerk_user_id as resolve_current_clerk_user_id, response_envelope


def _fallback_identity_display(clerk_user_id: str) -> tuple[str, str]:
    normalized = str(clerk_user_id or '').strip()
    if not normalized:
        return ('dash_user', 'Dash User')

    safe_tail = normalized.split('_')[-1][-6:].lower()
    if not safe_tail:
        return ('dash_user', 'Dash User')

    return (f'dash_{safe_tail}', f'Dash User {safe_tail.upper()}')


MAX_PAGE_SIZE = 100


def _encode_cursor(created_at: datetime, video_id: uuid.UUID) -> str:
    position = f'{created_at.isoformat(timespec="microseconds")}|{video_id}'
    return base64.urlsafe_b64encode(position.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    """Return the (created_at, id) position a cursor names; ValueError if it is not one."""
    position = base64.b64decode(cursor, altchars=b'-_', validate=True).decode()
    created_at_text, video_id_text = position.split('|')
    created_at = datetime.fromisoformat(created_at_text)
    if created_at.tzinfo is None:
        raise ValueError('cursor datetime has no offset')
    try:
        # An offset on year 1 or 9999 can leave datetime's range; that must be
        # a bad cursor here rather than an error from the database adapter.
        created_at = created_at.astimezone(timezone.utc)
    except OverflowError as exc:
        raise ValueError('cursor datetime out of range') from exc
    return created_at, uuid.UUID(video_id_text)


def feed_view(request):
    # GET /api/feed/ - return the paginated community feed.
    if request.method != 'GET':
        return JsonResponse({'detail': 'Method not allowed.', 'allowed': ['GET']}, status=405)

    try:
        limit = int(request.GET.get('limit', MAX_PAGE_SIZE))
    except ValueError:
        limit = 0
    if not 1 <= limit <= MAX_PAGE_SIZE:
        return JsonResponse({'detail': f'limit must be an integer from 1 to {MAX_PAGE_SIZE}.'}, status=400)

    # Everything strictly after the cursor's position in (-created_at, -id) order.
    after_cursor = Q()
    cursor = request.GET.get('cursor')
    if cursor is not None:
        try:
            created_at, video_id = _decode_cursor(cursor)
        except ValueError:
            return JsonResponse({'detail': 'Invalid cursor.'}, status=400)
        after_cursor = Q(created_at__lt=created_at) | Q(created_at=created_at, id__lt=video_id)

    # Fetch public, non-deleted videos ordered by creation date (most recent first).
    # Only 'ready' ones: a pending or failed record has no file to play.
    videos = list(Video.objects.filter(
        after_cursor,
        visibility='public',
        deleted_at__isnull=True,
        status='ready',
    ).values(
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
        # The feed omitted analysis state entirely, so cards could not show an
        # analysis badge and the owner Re-analyze button never rendered.
        'analysis_status',
        'analysis_stage',
        'analysis_progress',
        'approval_status',
        'worker_last_seen_at',
        'ai_summary',
        'ai_tags',
        # Selected only to derive the dashcam verdict below; the raw metadata
        # is internal and stays out of the response.
        'ai_metadata',
    ).annotate(
        likes_count=Count('likes', distinct=True),
        comments_count=Count('comments', distinct=True),
    ).order_by('-created_at', '-id')[:limit + 1])

    # The one extra row only says whether another page exists.
    next_cursor = None
    if len(videos) > limit:
        videos = videos[:limit]
        next_cursor = _encode_cursor(videos[-1]['created_at'], videos[-1]['id'])

    current_clerk_user_id = resolve_current_clerk_user_id(request)
    liked_video_ids = set()
    if current_clerk_user_id:
        liked_video_ids = set(
            VideoLike.objects.filter(
                user_clerk_user_id=current_clerk_user_id,
                video_id__in=[video['id'] for video in videos],
            ).values_list('video_id', flat=True)
        )

    profiles_by_clerk_id = {
        profile.clerk_user_id: profile
        for profile in Profile.objects.filter(clerk_user_id__in={video['owner_clerk_user_id'] for video in videos})
    }

    items = []
    for video in videos:
        profile = profiles_by_clerk_id.get(video['owner_clerk_user_id'])
        fallback_username, fallback_display_name = _fallback_identity_display(video['owner_clerk_user_id'])
        item = {
            'id': str(video['id']),
            'owner_clerk_user_id': video['owner_clerk_user_id'],
            'title': video['title'],
            'description': video['description'],
            'visibility': video['visibility'],
            'status': video['status'],
            'original_filename': video['original_filename'],
            'upload_url': video['upload_url'],
            'playback_url': video['playback_url'],
            'thumbnail_url': video['thumbnail_url'],

            'duration_seconds': video['duration_seconds'],
            'views': video.get('views', 0),
            # Tags go through the shared serializer so the feed emits the same
            # {text, source} shape as search and detail.
            'tags': serialize_video_tags(video['tags']),
            'analysis_status': video['analysis_status'],
            'analysis_stage': video['analysis_stage'],
            'analysis_progress': video['analysis_progress'],
            'approval_status': video['approval_status'],
            # The derived state the cards actually render. This is the third
            # place a video gets serialized -- values() rows here, raw rows and
            # model instances in apps.videos.views -- so it goes through the
            # shared helper rather than repeating the rules a third time.
            **_derived_state_fields(
                video['approval_status'] or 'pending_review',
                video['analysis_status'] or 'pending',
            ),
            'worker_last_seen_at': video['worker_last_seen_at'].isoformat() if video['worker_last_seen_at'] else None,
            'ai_summary': video['ai_summary'],
            'ai_tags': video['ai_tags'],
            'dashcam_classification': dashcam_classification(video.get('ai_metadata')),
            'created_at': video['created_at'].isoformat() if hasattr(video['created_at'], 'isoformat') else video['created_at'],
            'updated_at': video['updated_at'].isoformat() if hasattr(video['updated_at'], 'isoformat') else video['updated_at'],
            'deleted_at': video['deleted_at'].isoformat() if hasattr(video['deleted_at'], 'isoformat') else video['deleted_at'],
            'username': profile.username if profile else fallback_username,
            'display_name': profile.display_name if profile else fallback_display_name,
            'avatar_url': profile.avatar_url if profile else '',
            'likes_count': video.get('likes_count', 0),
            'comments_count': video.get('comments_count', 0),
            'liked': video['id'] in liked_video_ids,
        }
        items.append(item)
    
    return JsonResponse(
        response_envelope(
            'feed',
            {
                'items': items,
                'count': len(items),
                'next_cursor': next_cursor,
            },
        ),
        status=200,
    )
