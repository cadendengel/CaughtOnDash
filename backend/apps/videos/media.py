"""The playback and thumbnail URLs to send for a video.

A video's files sit either in the public bucket, where playback_url and
thumbnail_url are lasting links, or in the private video bucket, where only
the object paths are stored and links are signed each time a video is sent
out. A stored signed URL would expire, so none is ever saved.

Rows may be Video instances or values() dicts. Rows saved before these fields
existed have no media_bucket and are treated as public.

This module imports only apps.storage: apps.videos.models imports it.
"""
from __future__ import annotations

import logging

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


def _public_urls(row) -> dict:
    return {
        'playback_url': _field(row, 'playback_url') or '',
        'thumbnail_url': _field(row, 'thumbnail_url') or '',
    }


def media_urls_for_many(rows) -> dict[str, dict]:
    """{str(row id): {'playback_url', 'thumbnail_url'}} for every row.

    All private rows are signed in one request; public rows make none. If
    signing fails, every private row gets '' for both URLs and a warning is
    logged, so a response that includes a video never fails because of it.
    """
    result: dict[str, dict] = {}
    private_rows = []
    for row in rows:
        key = str(_field(row, 'id'))
        if is_private_media(row):
            private_rows.append((key, row))
        else:
            result[key] = _public_urls(row)

    if not private_rows:
        return result

    paths = []
    for _key, row in private_rows:
        for name in ('video_object_path', 'poster_object_path'):
            path = _field(row, name) or ''
            if path:
                paths.append(path)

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

    for key, row in private_rows:
        result[key] = {
            'playback_url': signed.get(_field(row, 'video_object_path') or '', ''),
            'thumbnail_url': signed.get(_field(row, 'poster_object_path') or '', ''),
        }
    return result


def media_urls(row) -> dict:
    """{'playback_url', 'thumbnail_url'} for one row; at most one signing request."""
    if not is_private_media(row):
        return _public_urls(row)
    return media_urls_for_many([row])[str(_field(row, 'id'))]
