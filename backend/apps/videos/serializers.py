"""The one way a video is serialized for the feed, search and the detail page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from apps.accounts.public_identity import public_profile_fields

if TYPE_CHECKING:
    from apps.accounts.models import Profile
    from apps.videos.models import Video


# The feed's narrower key set: ai_metadata (large, internal) and ai_events stay out.
FEED_FIELDS = (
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
    'preparing',
    'duration_seconds',
    'views',
    'tags',
    'analysis_status',
    'analysis_stage',
    'analysis_progress',
    'approval_status',
    'state',
    'state_label',
    'worker_last_seen_at',
    'ai_summary',
    'ai_tags',
    'dashcam_classification',
    'created_at',
    'updated_at',
    'deleted_at',
    'username',
    'display_name',
    'avatar_url',
    'likes_count',
    'comments_count',
    'liked',
)


def serialize_video(
    video: Video,
    *,
    profile: Profile | None,
    liked: bool,
    likes_count: int,
    comments_count: int,
    fields: str = 'full',
    for_owner: bool = False,
) -> dict:
    """Video.to_dict plus the owner's public name and the engagement counts.

    Runs no query: the caller loads the owner's profile and the counts, in one
    query per page rather than one per video. for_owner is passed to
    Video.to_dict: only for an answer to the owner or an admin.
    """
    if fields not in ('full', 'feed'):
        raise ValueError(f'Unknown video field set: {fields!r}')

    payload = video.to_dict(for_owner=for_owner)
    username, display_name, avatar_url = public_profile_fields(video.owner_clerk_user_id, profile)
    payload.update(
        username=username,
        display_name=display_name,
        avatar_url=avatar_url,
        likes_count=likes_count,
        comments_count=comments_count,
        liked=bool(liked),
    )
    if fields == 'feed':
        return {key: payload[key] for key in FEED_FIELDS}
    return payload
