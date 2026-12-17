import base64
import uuid
from datetime import datetime, timezone

from django.http import JsonResponse
from django.db.models import Count, Q

from apps.accounts.models import Profile
from apps.videos.models import Video, VideoLike
from apps.videos.serializers import serialize_video
from apps.store import current_clerk_user_id as resolve_current_clerk_user_id, response_envelope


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
    ).annotate(
        likes_count=Count('likes', distinct=True),
        comments_count=Count('comments', distinct=True),
    ).order_by('-created_at', '-id')[:limit + 1])

    # The one extra row only says whether another page exists.
    next_cursor = None
    if len(videos) > limit:
        videos = videos[:limit]
        next_cursor = _encode_cursor(videos[-1].created_at, videos[-1].id)

    current_clerk_user_id = resolve_current_clerk_user_id(request)
    liked_video_ids = set()
    if current_clerk_user_id:
        liked_video_ids = set(
            VideoLike.objects.filter(
                user_clerk_user_id=current_clerk_user_id,
                video_id__in=[video.id for video in videos],
            ).values_list('video_id', flat=True)
        )

    profiles_by_clerk_id = {
        profile.clerk_user_id: profile
        for profile in Profile.objects.filter(clerk_user_id__in={video.owner_clerk_user_id for video in videos})
    }

    items = [
        serialize_video(
            video,
            profile=profiles_by_clerk_id.get(video.owner_clerk_user_id),
            liked=video.id in liked_video_ids,
            likes_count=video.likes_count,
            comments_count=video.comments_count,
            fields='feed',
        )
        for video in videos
    ]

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
