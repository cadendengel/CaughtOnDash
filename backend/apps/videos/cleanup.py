"""Find and remove a video's objects in Supabase Storage.

Paths come only from the video's own rows (its playback/thumbnail URLs, its
private-bucket object paths and its evidence artifacts), never from listing a bucket, so a delete cannot reach
another video's files. Kept out of views.py so a management command can use it.
"""
from __future__ import annotations

from apps import storage
from apps.incidents.models import EvidenceArtifact
from apps.videos.media import is_private_media


def _public_path_from_url(url: str | None) -> str:
    """The object path inside SUPABASE_BUCKET for a public URL, or '' if it is not one."""
    if not url:
        return ''
    # Read the bucket at call time: storage reads its settings once at import.
    marker = f'/storage/v1/object/public/{storage.SUPABASE_BUCKET}/'
    url = str(url)
    if marker not in url:
        return ''
    prefix, path = url.split(marker, 1)
    if '?' in prefix or '#' in prefix:
        # The marker sits in a query or fragment, not in the URL's path.
        return ''
    # storage.public_object_url writes the object path raw (not percent-encoded),
    # so everything after the marker is the object key as stored. Parsing it as
    # a URL would cut a name at '?' or '#' and turn a literal '%20' into a space,
    # deleting nothing while the row (the only record of the path) goes away.
    return path


def storage_paths_for_video(video) -> tuple[list[str], list[str]]:
    """Return (public_paths, private_paths) for the video's stored objects."""
    public_paths = [
        path
        for path in (
            _public_path_from_url(getattr(video, 'playback_url', None)),
            _public_path_from_url(getattr(video, 'thumbnail_url', None)),
        )
        if path
    ]

    private_paths = []
    for storage_path, preview_path in EvidenceArtifact.objects.filter(video=video).values_list(
        'storage_path', 'preview_path'
    ):
        private_paths.extend(path for path in (storage_path, preview_path) if path)

    return list(dict.fromkeys(public_paths)), list(dict.fromkeys(private_paths))


def private_media_paths(video) -> list[str]:
    """The video file and poster in the private video bucket, for a private-media video."""
    if not is_private_media(video):
        return []
    paths = (getattr(video, 'video_object_path', None), getattr(video, 'poster_object_path', None))
    return list(dict.fromkeys(path for path in paths if path))


def delete_video_storage(video) -> None:
    """Delete the video's objects from every bucket. Raises RuntimeError on failure.

    No request is made for a bucket with nothing to delete.
    """
    public_paths, private_paths = storage_paths_for_video(video)
    storage.delete_public_objects(public_paths)
    storage.delete_private_objects(private_paths)
    # Read the bucket at call time: storage reads its settings once at import.
    storage.delete_private_objects(
        private_media_paths(video), bucket=storage.SUPABASE_PRIVATE_VIDEO_BUCKET)
