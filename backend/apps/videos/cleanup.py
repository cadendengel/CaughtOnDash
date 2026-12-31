"""Find and remove a video's objects in Supabase Storage.

Paths come only from the video's own rows (its playback/thumbnail URLs, its
private-bucket object paths and its evidence artifacts), never from listing a bucket, so a delete cannot reach
another video's files. Kept out of views.py so a management command can use it.
"""
from __future__ import annotations

from apps import storage
from apps.incidents.models import EvidenceArtifact, PlateReading
from apps.videos.media import is_private_media, own_public_path


def storage_paths_for_video(video) -> tuple[list[str], list[str]]:
    """Return (public_paths, private_paths) for the video's stored objects."""
    # Read the bucket at call time: storage reads its settings once at import.
    bucket = storage.SUPABASE_BUCKET
    public_paths = [
        path
        for path in (
            storage.object_path_from_public_url(getattr(video, 'playback_url', None), bucket),
            storage.object_path_from_public_url(getattr(video, 'thumbnail_url', None), bucket),
        )
        if path
    ]
    public_paths += leftover_public_paths(video)

    private_paths = []
    for storage_path, preview_path in EvidenceArtifact.objects.filter(video=video).values_list(
        'storage_path', 'preview_path'
    ):
        private_paths.extend(path for path in (storage_path, preview_path) if path)
    # Only this column: loading the result would need the encryption key.
    for pictures in PlateReading.objects.filter(video=video).values_list('pictures', flat=True):
        private_paths.extend(pictures or [])

    return list(dict.fromkeys(public_paths)), list(dict.fromkeys(private_paths))


def private_media_paths(video) -> list[str]:
    """The video's files in the private video bucket: the uploaded ones and a private copy."""
    paths = [getattr(video, 'original_object_path', None), getattr(video, 'original_poster_path', None)]
    if is_private_media(video):
        paths += [getattr(video, 'video_object_path', None), getattr(video, 'poster_object_path', None)]
    elif getattr(video, 'copy_attempts', 0) and not paths[0]:
        # Making its first copy may have stopped after the original was put here.
        for name, url in (('video_object_path', 'playback_url'), ('poster_object_path', 'thumbnail_url')):
            path = getattr(video, name, None) or own_public_path(getattr(video, url, None))
            paths.append('videos/' + path if path else None)
    return list(dict.fromkeys(path for path in paths if path))


def leftover_public_paths(video) -> list[str]:
    """Public objects a finished copy or a new upload replaced and that are not known to be gone.

    Those a copy replaced were copied to the private bucket under 'videos/'
    and their own path.
    """
    paths = list(getattr(video, 'replaced_public_paths', None) or [])
    if getattr(video, 'copy_status', '') == 'cleanup':
        originals = (video.original_object_path, video.original_poster_path)
        paths += [path.removeprefix('videos/') for path in originals if path]
    return list(dict.fromkeys(paths))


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
