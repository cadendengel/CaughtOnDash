"""The playback and thumbnail URLs to send for a video.

Two files can belong to a video. playback_url, thumbnail_url, media_bucket and
the *_object_path fields name what a visitor gets: the copy made for them.
original_object_path and original_poster_path name the uploaded file, which is
always private. Rows saved before copies existed have no original_object_path:
their visitor fields still name the uploaded file.

A visitor's files sit either in the public bucket, where playback_url and
thumbnail_url are lasting links, or in the private video bucket, where only
the object paths are stored and links are signed each time a video is sent
out. A stored signed URL would expire, so none is ever saved.

Rows may be Video instances or values() dicts. Rows saved before these fields
existed have no media_bucket and are treated as public.

While settings.REQUIRE_COPY_APPROVAL is on, visitors get nothing of a clip
until its owner approved the copy. A copy waiting for that is a draft: it is in
the private bucket and copy_approved_at is null.

This module imports only settings and apps.storage: apps.videos.models imports it.
"""
from __future__ import annotations

import logging

from django.conf import settings

from apps import storage

logger = logging.getLogger(__name__)

PRIVATE = 'private'


def _field(row, name):
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name, None)


def is_private_media(row) -> bool:
    """True only when the row's files are in the private bucket."""
    return _field(row, 'media_bucket') == PRIVATE


def has_visitor_file(row) -> bool:
    """True when the row names a file that visitors may be sent."""
    return bool(_field(row, 'playback_url') or _field(row, 'video_object_path'))


def held_back(row) -> bool:
    """True when the owner's approval is required and this row's file does not have it.

    Without original_object_path the file is the upload itself, from before
    copies existed, which nobody can approve.
    """
    return bool(
        settings.REQUIRE_COPY_APPROVAL
        and not (_field(row, 'original_object_path') and _field(row, 'copy_approved_at'))
    )


def visitors_may_play(row) -> bool:
    """True when the row names a file and visitors may be sent it."""
    return has_visitor_file(row) and not held_back(row)


def is_preparing(row) -> bool:
    """True when visitors may see the video but there is no copy they may be sent yet."""
    return bool(
        (_field(row, 'original_object_path') or has_visitor_file(row) and held_back(row))
        and not visitors_may_play(row)
        and _field(row, 'visibility') in ('public', 'unlisted')
    )


def _private_paths(row, original: bool) -> tuple[str, str] | None:
    """(video, poster) in the private bucket, or None when the row's links are public."""
    if original and _field(row, 'original_object_path'):
        return _field(row, 'original_object_path'), _field(row, 'original_poster_path') or ''
    if is_private_media(row):
        return _field(row, 'video_object_path') or '', _field(row, 'poster_object_path') or ''
    return None


def _public_urls(row) -> dict:
    return {
        'playback_url': _field(row, 'playback_url') or '',
        'thumbnail_url': _field(row, 'thumbnail_url') or '',
    }


def media_urls_for_many(rows, *, original: bool = False) -> dict[str, dict]:
    """{str(row id): {'playback_url', 'thumbnail_url'}} for every row.

    With original=True the links lead to the uploaded files: only for the
    owner, an admin or the worker. Otherwise a row that is held back gets ''
    for both.

    All private rows are signed in one request; public rows make none. If
    signing fails, every private row gets '' for both URLs and a warning is
    logged, so a response that includes a video never fails because of it.
    """
    result: dict[str, dict] = {}
    private_rows = []
    for row in rows:
        key = str(_field(row, 'id'))
        if not original and held_back(row):
            result[key] = {'playback_url': '', 'thumbnail_url': ''}
            continue
        paths = _private_paths(row, original)
        if paths is not None:
            private_rows.append((key, paths))
        else:
            result[key] = _public_urls(row)

    result.update(_signed_urls(private_rows))
    return result


def _signed_urls(private_rows: list[tuple[str, tuple[str, str]]]) -> dict[str, dict]:
    """The signed links for (key, (video path, poster path)) in the private bucket, by key."""
    if not private_rows:
        return {}

    paths = [path for _key, pair in private_rows for path in pair if path]

    signed: dict[str, str] = {}
    if paths:
        try:
            signed = storage.signed_object_urls(
                paths,
                bucket=storage.SUPABASE_PRIVATE_VIDEO_BUCKET,
                expires_in=storage.VIDEO_SIGNED_URL_SECONDS,
            )
        except Exception:
            logger.warning(
                'Could not sign media for %d private video(s)', len(private_rows), exc_info=True,
            )
            signed = {}

    return {
        key: {
            'playback_url': signed.get(video_path, ''),
            'thumbnail_url': signed.get(poster_path, ''),
        }
        for key, (video_path, poster_path) in private_rows
    }


def media_urls(row, *, original: bool = False) -> dict:
    """{'playback_url', 'thumbnail_url'} for one row; at most one signing request."""
    return media_urls_for_many([row], original=original)[str(_field(row, 'id'))]


def draft_urls(video) -> dict:
    """Signed links to a copy in the private bucket, approved or not: only for the clip's owner."""
    paths = (_field(video, 'video_object_path') or '', _field(video, 'poster_object_path') or '')
    return _signed_urls([('draft', paths)])['draft']


def own_public_path(url: str) -> str:
    """The object path of `url` if it is in this project's public bucket, else ''."""
    base = (storage.SUPABASE_URL or '').rstrip('/')
    if not url or not base:
        return ''
    # Read the bucket at call time: storage reads its settings once at import.
    prefix = f'{base}/storage/v1/object/public/{storage.SUPABASE_BUCKET}/'
    url = str(url)
    if not url.startswith(prefix):
        return ''
    # storage.public_object_url writes the object path raw (not percent-encoded),
    # so everything after the prefix is the object key as stored. Parsing it as a
    # URL would cut a name at '?' or '#' and turn a literal '%20' into a space.
    return url[len(prefix):]


class MediaPathTooLong(ValueError):
    """A moved video's new path or URL would not fit its column; nothing was moved."""


def check_fits(video, values: dict) -> None:
    """Raise MediaPathTooLong if any value is longer than its field's max_length."""
    for name, value in values.items():
        limit = video._meta.get_field(name).max_length
        if limit and len(value) > limit:
            raise MediaPathTooLong(
                f'Video {video.id}: the new {name} would be {len(value)} characters, '
                f'over the column limit of {limit}; nothing was moved'
            )


_RELOCATED_FIELDS = [
    'media_bucket', 'video_object_path', 'poster_object_path', 'playback_url', 'thumbnail_url', 'updated_at',
]


def relocate_media(video, to_private: bool) -> None:
    """Move a video's file and poster to the private bucket or back, then save the row.

    The video is moved first and the row saved only after that succeeded: if
    the video move raises, the row is unchanged and the error propagates. A
    failed poster move is logged and the row forgets the poster. A row with
    no file yet only gets media_bucket set; a row whose playback_url is not
    in this project's public bucket is logged and left as it is.

    An uploaded original never moves to the public bucket: only a row whose
    file is a copy can be moved there, and while approval is required only an
    approved one.
    """
    if is_private_media(video) == to_private:
        return
    if not to_private and has_visitor_file(video) and not video.original_object_path:
        raise ValueError(f'Video {video.id}: its file is the uploaded original, which stays private')
    if not to_private and has_visitor_file(video) and held_back(video):
        raise ValueError(f'Video {video.id}: its copy is not approved, so it stays private')

    if to_private:
        src_bucket, dest_bucket = storage.SUPABASE_BUCKET, storage.SUPABASE_PRIVATE_VIDEO_BUCKET
        if not (video.playback_url or video.video_object_path):
            video.media_bucket = PRIVATE
            video.save(update_fields=['media_bucket', 'updated_at'])
            return
        video_src = video.video_object_path or own_public_path(video.playback_url)
        if not video_src:
            logger.warning(
                'Video %s was not moved: its playback_url is not in this project\'s public bucket', video.id,
            )
            return
        poster_src = video.poster_object_path or own_public_path(video.thumbnail_url)

        def destination(path):
            return 'videos/' + path
    else:
        src_bucket, dest_bucket = storage.SUPABASE_PRIVATE_VIDEO_BUCKET, storage.SUPABASE_BUCKET
        if not video.video_object_path:
            video.media_bucket = 'public'
            video.save(update_fields=['media_bucket', 'updated_at'])
            return
        video_src = video.video_object_path
        poster_src = video.poster_object_path

        def destination(path):
            return path[len('videos/'):] if path.startswith('videos/') else path

    video_dest = destination(video_src)
    # Every value the save will write must fit its column before anything is
    # moved: PostgreSQL rejects a too-long value (SQLite does not), and a save
    # that fails after the move would leave the row pointing at files that are
    # no longer there.
    planned = {'video_object_path': video_dest}
    if poster_src:
        planned['poster_object_path'] = destination(poster_src)
    if not to_private:
        planned['playback_url'] = storage.public_object_url(dest_bucket, video_dest)
        if poster_src:
            planned['thumbnail_url'] = storage.public_object_url(dest_bucket, destination(poster_src))
    check_fits(video, planned)

    storage.move_object(src_bucket, video_src, dest_bucket, video_dest)

    fields = list(_RELOCATED_FIELDS)
    poster_dest = ''
    if poster_src:
        try:
            storage.move_object(src_bucket, poster_src, dest_bucket, destination(poster_src))
            poster_dest = destination(poster_src)
        except Exception:
            logger.warning(
                'Video %s: could not move poster %s/%s; the row forgets it', video.id, src_bucket, poster_src,
                exc_info=True,
            )
            if to_private and settings.REQUIRE_COPY_APPROVAL:
                # Still public, although nobody may see it: queue_visitor_copies --apply deletes it.
                video.replaced_public_paths = [*(video.replaced_public_paths or []), poster_src]
                fields.append('replaced_public_paths')

    logger.info(
        'Video %s moved from %s/%s to %s/%s; saving the row', video.id, src_bucket, video_src, dest_bucket, video_dest,
    )
    video.video_object_path = video_dest
    video.poster_object_path = poster_dest
    if to_private:
        video.media_bucket = PRIVATE
        video.playback_url = ''
        video.thumbnail_url = ''
    else:
        video.media_bucket = 'public'
        video.playback_url = storage.public_object_url(dest_bucket, video_dest)
        video.thumbnail_url = storage.public_object_url(dest_bucket, poster_dest) if poster_dest else ''
    video.save(update_fields=fields)
