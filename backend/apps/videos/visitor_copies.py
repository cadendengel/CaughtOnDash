"""The copy of a clip that visitors watch: queue it, hand it out, take it back.

A worker makes the copy (desktop_worker/analyzer/visitor_copy.py) from the
uploaded original, which stays in the private bucket. This module keeps the
state of that work on the video row and is the only place where an uploaded
file and a visitor's file change places. See apps.videos.media for what the
fields mean.

While settings.REQUIRE_COPY_APPROVAL is on, a finished copy is a draft in the
private bucket until the clip's owner approves it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone

from apps import storage
from apps.incidents.models import EvidenceRecord
from apps.incidents.services import SHA256_PATTERN
from apps.videos.cleanup import leftover_public_paths
from apps.videos.media import (
    PRIVATE,
    check_fits,
    has_visitor_file,
    held_back,
    is_private_media,
    own_public_path,
    relocate_media,
)
from apps.videos.models import BlurAreas, Video

logger = logging.getLogger(__name__)

# Who gets the copy. An unlisted clip is open to anyone with its link.
VISITOR_VISIBILITIES = ('public', 'unlisted')

CLAIM_EXPIRES = timedelta(minutes=30)
RETRY_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 3
MAX_STILL_BYTES = 5 * 1024 * 1024
MAX_ERROR_LENGTH = 1000
# The worker joins the parts it finds until they are no more than this.
MAX_MUTED_PARTS = 200
MAX_PART_SECONDS = 24 * 3600
MAX_AREAS = 20_000
MAX_FRAME_SIDE = 65_535
AREA_KINDS = ('face', 'plate', 'other')

_COPY_NAME = re.compile(r'/copy-([0-9a-f]{32})\.mp4$')

_FILE_FIELDS = [
    'original_object_path', 'original_poster_path', 'media_bucket', 'video_object_path',
    'poster_object_path', 'playback_url', 'thumbnail_url',
]
_VOICE_FIELDS = ['voice_choice', 'copy_muted']
_REVIEW_FIELDS = ['copy_approved_at', 'blur_version']
_COPY_FIELDS = ['copy_status', 'copy_claimed_by', 'copy_claimed_at', 'copy_attempts', 'copy_error']


class CopyRefused(Exception):
    """The request does not fit the video's state or the file that was sent."""


class AreasInvalid(ValueError):
    """The list of areas to blur is not in the format of analyzer/blur_areas.py."""


def _set_state(video, status: str) -> None:
    """Start over at `status`: whoever was working on a copy no longer is."""
    video.copy_status = status
    video.copy_claimed_by = ''
    video.copy_claimed_at = None
    video.copy_attempts = 0
    video.copy_error = ''


def _reset_visitor_files(video) -> None:
    video.playback_url = ''
    video.thumbnail_url = ''
    video.video_object_path = ''
    video.poster_object_path = ''


def _clean_part(start, end) -> list[float]:
    """[start, end] in hundredths of a second; ValueError when it is no part of a clip."""
    for value in (start, end):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_PART_SECONDS:
            raise ValueError('Each part needs a start and an end in seconds.')
    start, end = round(float(start), 2), round(float(end), 2)
    if start >= end:
        raise ValueError('Each part must end after it starts.')
    return [start, end]


def _clean_list(parts) -> list:
    if not isinstance(parts, list) or len(parts) > MAX_MUTED_PARTS:
        raise ValueError(f'parts must be a list of at most {MAX_MUTED_PARTS}.')
    return parts


def clean_voice_choice(value) -> dict:
    """The owner's choice as it is stored; ValueError when it does not make sense."""
    if not isinstance(value, dict) or not isinstance(value.get('off'), bool):
        raise ValueError('voices needs "off", true or false.')
    if value.get('parts') is None:
        return {'off': value['off'], 'parts': None}
    parts = []
    for part in _clean_list(value['parts']):
        if not isinstance(part, dict) or not isinstance(part.get('muted'), bool):
            raise ValueError('Each part needs "muted", true or false.')
        start, end = _clean_part(part.get('start'), part.get('end'))
        parts.append({'start': start, 'end': end, 'muted': part['muted']})
    return {'off': value['off'], 'parts': sorted(parts, key=lambda part: (part['start'], part['end']))}


def wanted_mutes(video) -> list | None:
    """The parts the next copy must be silent in; None when the worker is to find them."""
    choice = video.voice_choice or {}
    if choice.get('off'):
        return []
    if choice.get('parts') is None:
        return None
    return [[part['start'], part['end']] for part in choice['parts'] if part['muted']]


def _muted_by_worker(video, text: str) -> list:
    """What the worker says is silent in its copy; CopyRefused unless it is what was asked for."""
    try:
        muted = [_clean_part(start, end) for start, end in _clean_list(json.loads(text or ''))]
    except (TypeError, ValueError) as exc:
        raise CopyRefused('muted must list the silent parts') from exc
    wanted = wanted_mutes(video)
    if wanted is not None and muted != wanted:
        raise CopyRefused('Other parts are to be silent')
    return muted


def voices_for(video, *, full: bool) -> dict | None:
    """What the clip's page says about muted voices.

    Visitors get only the times that are silent in the copy they hear, and
    None when there are none. The owner and the admins (full) get everything,
    and while clips need the owner's approval also how that stands.
    """
    if not full:
        return {'muted': video.copy_muted} if video.copy_muted and not held_back(video) else None
    states = {'pending': 'waiting', 'processing': 'waiting', 'ready': 'ready', 'cleanup': 'ready', 'failed': 'failed'}
    voices = {
        'choice': video.voice_choice,
        'muted': video.copy_muted,
        'state': states.get(video.copy_status, ''),
    }
    if settings.REQUIRE_COPY_APPROVAL:
        voices['approval'] = review_state(video)
    return voices


def _copy_paths(video) -> tuple[list[str], list[str]]:
    """(public, private) paths of the clip's copy; none on an old row, whose files are the original."""
    if not video.original_object_path:
        return [], []
    if is_private_media(video):
        return [], [path for path in (video.video_object_path, video.poster_object_path) if path]
    urls = (video.playback_url, video.thumbnail_url)
    return [path for path in map(own_public_path, urls) if path], []


def can_mute(video) -> bool:
    """False when the clip has no file in our storage to make a copy from."""
    if video.original_object_path:
        return True
    return bool(video.video_object_path if is_private_media(video) else own_public_path(video.playback_url))


def set_voices(video, choice: dict) -> None:
    """Save the owner's choice, and ask for a new copy if visitors would hear a difference.

    `choice` comes from clean_voice_choice. Visitors keep the copy they have
    until the new one is accepted; a draft that still waits for approval is
    dropped, so it cannot be approved. A copy being made right now is refused.
    """
    dropped = []
    with transaction.atomic():
        video.refresh_from_db(from_queryset=Video.objects.select_for_update())
        video.voice_choice = choice
        # Leaving 'cleanup' would forget which old files are still to be deleted.
        video.replaced_public_paths = leftover_public_paths(video) or None
        wanted = wanted_mutes(video)
        if has_visitor_file(video) and wanted is not None and wanted == video.copy_muted:
            _set_state(video, 'ready')
        elif video.visibility in VISITOR_VISIBILITIES:
            if video.original_object_path and held_back(video):
                dropped = _drop_visitor_files(video)
            _set_state(video, 'pending')
        else:
            # Nobody hears it now: the next copy is made when the clip is shown.
            if video.original_object_path:
                public, dropped = _copy_paths(video)
                video.replaced_public_paths = [*(video.replaced_public_paths or []), *public] or None
                _reset_visitor_files(video)
                video.copy_muted = None
                video.copy_approved_at = None
            _set_state(video, '')
        video.save(update_fields=[
            *_FILE_FIELDS, *_COPY_FIELDS, *_VOICE_FIELDS, *_REVIEW_FIELDS,
            'replaced_public_paths', 'updated_at'])
    remove_replaced(video, dropped)


def _visitors_bucket(video, visibility: str | None = None) -> str:
    """Where the visitor's files belong, now or once the clip has `visibility`.

    Without original_object_path the next file here is a new copy, which nobody
    can have approved: held_back says so.
    """
    return 'public' if (visibility or video.visibility) == 'public' and not held_back(video) else PRIVATE


def _drop_visitor_files(video) -> list[str]:
    """Forget the visitor's files without saving, and note them for remove_replaced.

    The public objects are kept on the row (replaced_public_paths) until they
    are gone, the private ones are returned. Call it before the original's
    paths or copy_status change: leftover_public_paths reads them.
    """
    public = [
        path for path in (own_public_path(video.playback_url), own_public_path(video.thumbnail_url)) if path
    ]
    public += leftover_public_paths(video)
    private = []
    if video.original_object_path and is_private_media(video):
        private = [path for path in (video.video_object_path, video.poster_object_path) if path]
    video.replaced_public_paths = list(dict.fromkeys(public)) or None
    video.copy_muted = None
    _reset_visitor_files(video)
    return private


def set_original(video, video_path: str, poster_path: str) -> list[str]:
    """Record a newly uploaded file as the original, and ask for a copy if visitors may see it.

    Sets the fields without saving; UPLOAD_FIELDS names them. The areas to blur
    and the approval belonged to the replaced file: call this in the
    transaction that saves the row, because the areas go at once. What visitors
    were sent until now shows the replaced file, so remove_replaced deletes it
    once the row is saved, given what this returns.
    """
    private = _drop_visitor_files(video)
    video.original_object_path = video_path
    video.original_poster_path = poster_path
    # The times belong to the replaced file.
    video.voice_choice = None
    video.copy_muted = None
    video.copy_approved_at = None
    video.media_bucket = _visitors_bucket(video)
    _set_state(video, 'pending' if video.visibility in VISITOR_VISIBILITIES else '')
    # A file with the same name gets the same path: only the version tells them apart.
    video.blur_version += 1
    BlurAreas.objects.filter(video=video).delete()
    return private


UPLOAD_FIELDS = [*_FILE_FIELDS, *_COPY_FIELDS, *_VOICE_FIELDS, *_REVIEW_FIELDS, 'replaced_public_paths']


def set_visibility(video, visibility: str) -> None:
    """Change who sees the video and put its files where they then belong. Saves the row.

    An uploaded original never becomes a visitor's file here. One saved before
    copies existed moves to the private bucket if it is not there yet, and
    visitors get a copy instead. An error from storage changes nothing.
    """
    with transaction.atomic():
        # Locked and read again, so a copy accepted a moment ago is moved too.
        video.refresh_from_db(from_queryset=Video.objects.select_for_update())
        if video.visibility == visibility:
            return
        visible = visibility in VISITOR_VISIBILITIES
        to_private = _visitors_bucket(video, visibility) == PRIVATE

        if has_visitor_file(video) and not video.original_object_path:
            relocate_media(video, to_private=True)
            if is_private_media(video):
                video.original_object_path = video.video_object_path
                video.original_poster_path = video.poster_object_path
                _reset_visitor_files(video)
                video.media_bucket = _visitors_bucket(video, visibility)
                _set_state(video, 'pending' if visible else '')
            # Otherwise its address is outside our storage: nothing to move or copy.
        else:
            relocate_media(video, to_private=to_private)
            if video.original_object_path and not has_visitor_file(video):
                _set_state(video, 'pending' if visible else '')

        video.visibility = visibility
        video.save(update_fields=['visibility', *_FILE_FIELDS, *_COPY_FIELDS, 'updated_at'])


def queue_old_video(video) -> bool:
    """Ask for a copy of a clip from before copies existed, or of one whose copy failed.

    An old clip keeps playing from its old file until the copy is accepted.
    """
    return bool(Video.objects.filter(id=video.id, copy_status=video.copy_status).update(
        copy_status='pending', copy_claimed_by='', copy_claimed_at=None, copy_attempts=0, copy_error='',
        updated_at=timezone.now()))


def shows_old_original(video) -> bool:
    """True while visitors are still sent the file uploaded before copies existed."""
    return not video.original_object_path and can_mute(video)


def hide_old_original(video) -> bool:
    """Stop sending visitors the original of an old clip whose copy failed for good.

    The original is kept in the private bucket and compared before its public
    files are deleted. Visitors then see that the video is being prepared, and
    the clip can still be queued again. False when the public files are not
    gone yet: they stay noted on the row. An error changes nothing.
    """
    started_from = {name: getattr(video, name) for name in _FILE_FIELDS}
    old_public: list[str] = []
    if is_private_media(video):
        original, poster = video.video_object_path, video.poster_object_path
    else:
        old_video = video.video_object_path or own_public_path(video.playback_url)
        old_poster = video.poster_object_path or own_public_path(video.thumbnail_url)
        old_public = [path for path in (old_video, old_poster) if path]
        original = 'videos/' + old_video
        poster = 'videos/' + old_poster if old_poster else ''
        check_fits(video, {'original_object_path': original, 'original_poster_path': poster})
        _keep_original_privately(
            old_video, old_poster, storage.private_object_sha256(old_video, bucket=storage.SUPABASE_BUCKET))

    with transaction.atomic():
        video.refresh_from_db(from_queryset=Video.objects.select_for_update())
        if video.copy_status != 'failed' or {name: getattr(video, name) for name in _FILE_FIELDS} != started_from:
            raise RuntimeError(f'Video {video.id} changed meanwhile')
        video.original_object_path = original
        video.original_poster_path = poster
        _reset_visitor_files(video)
        video.media_bucket = _visitors_bucket(video)
        video.replaced_public_paths = list(dict.fromkeys(leftover_public_paths(video) + old_public)) or None
        video.save(update_fields=[*_FILE_FIELDS, 'replaced_public_paths', 'updated_at'])
    return remove_old_public_files(video) if old_public else True


def shown_to_visitors():
    """Uploaded videos that visitors may see, so that need a copy."""
    return Video.objects.filter(
        deleted_at__isnull=True, status='ready', visibility__in=VISITOR_VISIBILITIES,
    )


def unchecked_copies():
    """Unapproved copies in which nobody looked for faces and plates.

    Made while approval was not required, or by a worker from before blurring:
    such a copy has no areas, so its owner must not be asked to approve it.
    """
    return Video.objects.filter(
        deleted_at__isnull=True, status='ready', copy_status__in=('ready', 'cleanup'),
        copy_approved_at__isnull=True, blur_areas__isnull=True,
    ).exclude(original_object_path='')


def remake_copy(video_id) -> bool:
    """Drop a copy that unchecked_copies() names and ask for a blurred one. False when it no longer is one."""
    with transaction.atomic():
        video = Video.objects.select_for_update().filter(id=video_id).first()
        if video is None or not unchecked_copies().filter(id=video_id).exists():
            return False
        private = _drop_visitor_files(video)
        video.media_bucket = _visitors_bucket(video)
        _set_state(video, 'pending' if video.visibility in VISITOR_VISIBILITIES else '')
        video.save(update_fields=[
            *_FILE_FIELDS, *_COPY_FIELDS, *_VOICE_FIELDS, 'replaced_public_paths', 'updated_at'])
    remove_replaced(video, private)
    return True


def claim_next_copy(worker_id: str, now=None) -> Video | None:
    """Give the worker the next video that needs a copy, or None.

    Clips that visitors cannot watch yet come first, then those whose muted
    parts changed, then those that still play from their old file. A claim that ran out is given again; after
    MAX_ATTEMPTS the video is marked failed instead.
    """
    now = now or timezone.now()
    with transaction.atomic():
        expired = Q(copy_status='processing') & (
            Q(copy_claimed_at__lt=now - CLAIM_EXPIRES) | Q(copy_claimed_at__isnull=True))
        for video in shown_to_visitors().select_for_update().filter(expired, copy_attempts__gte=MAX_ATTEMPTS):
            video.copy_status = 'failed'
            video.copy_error = 'The worker did not finish.'
            video.copy_claimed_by = ''
            video.save(update_fields=[*_COPY_FIELDS, 'updated_at'])

        video = (
            shown_to_visitors()
            .select_for_update(skip_locked=True)
            .filter(
                expired
                | Q(copy_status='pending', copy_claimed_at__isnull=True)
                | Q(copy_status='pending', copy_claimed_at__lt=now - RETRY_AFTER))
            .order_by(
                Case(
                    When(original_object_path='', then=Value(2)),
                    When(playback_url='', video_object_path='', then=Value(0)),
                    default=Value(1), output_field=IntegerField()),
                'created_at',
            )
            .first()
        )
        if video is None:
            return None
        video.copy_status = 'processing'
        video.copy_claimed_by = worker_id
        video.copy_claimed_at = now
        video.copy_attempts += 1
        video.save(update_fields=[*_COPY_FIELDS, 'updated_at'])
        return video


def _claimed(video_id, worker_id: str) -> Video:
    """The video, locked, if this worker holds its copy; CopyRefused otherwise."""
    video = Video.objects.select_for_update().filter(id=video_id, deleted_at__isnull=True).first()
    if video is None:
        raise CopyRefused('Video not found')
    if video.copy_status != 'processing' or not worker_id or video.copy_claimed_by != worker_id:
        raise CopyRefused('This worker is not making the copy of this video')
    return video


@transaction.atomic
def fail_copy(video_id, worker_id: str, error: str, *, count: bool = True) -> str:
    """Record a failed attempt and return the new state. count=False gives the attempt back."""
    video = _claimed(video_id, worker_id)
    if not count:
        video.copy_attempts = max(0, video.copy_attempts - 1)
    video.copy_status = 'failed' if video.copy_attempts >= MAX_ATTEMPTS else 'pending'
    video.copy_claimed_by = ''
    video.copy_error = (error or '')[:MAX_ERROR_LENGTH]
    video.save(update_fields=[*_COPY_FIELDS, 'updated_at'])
    logger.warning('Video %s: making its copy failed (attempt %d)', video.id, video.copy_attempts)
    return video.copy_status


def _check_files(copy: bytes, still: bytes, sha256: str) -> None:
    if not copy or len(copy) > settings.MAX_UPLOAD_BYTES:
        raise CopyRefused(f'The copy must be at most {settings.MAX_UPLOAD_BYTES} bytes')
    if len(still) > MAX_STILL_BYTES:
        raise CopyRefused(f'The still must be at most {MAX_STILL_BYTES} bytes')
    if copy[4:8] != b'ftyp':
        raise CopyRefused('The copy must be an MP4')
    if not still.startswith(b'\xff\xd8\xff'):
        raise CopyRefused('The still must be a JPEG')
    if hashlib.sha256(copy).hexdigest() != sha256.lower():
        raise CopyRefused('sha256 does not match the uploaded bytes')


def _check_source(video, source_sha256: str) -> None:
    if not SHA256_PATTERN.match(source_sha256.lower()):
        raise CopyRefused('source_sha256 is required')
    uploaded = EvidenceRecord.objects.filter(video=video).values_list('sha256', flat=True).first()
    if uploaded and uploaded.lower() != source_sha256.lower():
        raise CopyRefused('The copy was not made from the uploaded file')


def _check_version(video, areas_version: str) -> None:
    """Refuse a copy that was not made for the areas stored now, whatever the setting says.

    A worker that knows nothing of areas sends no version. Its copy is fine
    only while no areas are set.
    """
    if not areas_version and not BlurAreas.objects.filter(video=video).exists():
        return
    if areas_version != str(video.blur_version):
        raise CopyRefused('The copy was not made for the areas to blur that are set now')


def _found_areas(video, areas: str | None) -> dict | None:
    """What the worker found and blurred by itself, checked, or None when there is nothing to store."""
    if areas is None or not settings.REQUIRE_COPY_APPROVAL:
        return None
    if BlurAreas.objects.filter(video=video).exists():
        raise CopyRefused('The areas to blur are already set')
    try:
        sent = json.loads(areas)
        if not isinstance(sent, dict):
            raise AreasInvalid('areas must be an object.')
        return validate_areas(sent.get('width'), sent.get('height'), sent.get('areas'))
    except ValueError as exc:
        raise CopyRefused(f'areas: {exc}') from exc


def _delete_quietly(paths: list[str], private: bool) -> bool:
    try:
        if private:
            storage.delete_private_objects(paths, bucket=storage.SUPABASE_PRIVATE_VIDEO_BUCKET)
        else:
            storage.delete_public_objects(paths)
        return True
    except Exception:
        logger.exception('Could not delete %d object(s)', len(paths))
        return False


def remove_replaced(video, private: list[str]) -> None:
    """Delete what a new upload or new areas replaced, given what _drop_visitor_files returned.

    The change stands if this fails: queue_visitor_copies --apply tries the
    public files again.
    """
    if leftover_public_paths(video):
        remove_old_public_files(video)
    if private:
        _delete_quietly(private, private=True)


def _keep_original_privately(source: str, poster: str, source_sha256: str) -> tuple[str, str]:
    """Copy an old public original into the private bucket and prove that it arrived whole."""
    bucket = storage.SUPABASE_PRIVATE_VIDEO_BUCKET
    target = 'videos/' + source
    try:
        storage.copy_object(storage.SUPABASE_BUCKET, source, bucket, target)
    except Exception:
        # It may be there from an attempt that stopped halfway: the check decides.
        logger.warning('Copying %s to the private bucket was refused; checking what is there', source)
    if storage.private_object_sha256(target, bucket=bucket) != source_sha256.lower():
        raise RuntimeError(f'{target} in the private bucket is not the original')
    if not poster:
        return target, ''
    try:
        storage.copy_object(storage.SUPABASE_BUCKET, poster, bucket, 'videos/' + poster)
    except Exception:
        # The still can be made again, so it does not hold up the video. Its
        # path is kept either way: it says which public file to remove.
        logger.warning('Could not keep the old poster %s', poster, exc_info=True)
    return target, 'videos/' + poster


def accept_copy(
    video_id, worker_id: str, copy: bytes, still: bytes, sha256: str, source_sha256: str,
    muted: str,
    areas_version: str = '', areas: str | None = None,
) -> str:
    """Store a finished copy, for visitors or as a draft for its owner. Returns the new state.

    Raises CopyRefused when the request does not fit, and any other error when
    storage failed. `muted` is JSON: the parts that are silent in this copy.
    Until the row is saved, visitors keep what they had; then the old public
    files, or the copy this one replaces, are removed. The original is never changed: an old
    public one is copied to the private bucket and compared before that.

    areas_version is the one the claim named. areas (JSON as
    analyzer/blur_areas.py writes it) is what the worker blurred in a clip
    whose areas were never set; it is stored with the copy.
    """
    with transaction.atomic():
        video = _claimed(video_id, worker_id)
    _check_files(copy, still, sha256)
    _check_source(video, source_sha256)
    _muted_by_worker(video, muted)
    _check_version(video, areas_version)
    found = _found_areas(video, areas)
    started_version = video.blur_version

    # Nobody has seen this copy yet, whatever was approved before it.
    video.copy_approved_at = None
    public = _visitors_bucket(video) == 'public'
    started_from = {name: getattr(video, name) for name in _FILE_FIELDS}
    prefix = '' if public else 'videos/'
    name = uuid.uuid4().hex
    copy_path = f'{prefix}{video.id}/copy-{name}.mp4'
    still_path = f'{prefix}{video.id}/copy-{name}.jpg'
    new = {
        'media_bucket': _visitors_bucket(video),
        'video_object_path': copy_path,
        'poster_object_path': still_path,
        'playback_url': storage.public_object_url(storage.SUPABASE_BUCKET, copy_path) if public else '',
        'thumbnail_url': storage.public_object_url(storage.SUPABASE_BUCKET, still_path) if public else '',
    }

    old_public: list[str] = []
    old_video = old_poster = ''
    if not video.original_object_path:
        if is_private_media(video):
            new['original_object_path'] = video.video_object_path
            new['original_poster_path'] = video.poster_object_path
        else:
            old_video = video.video_object_path or own_public_path(video.playback_url)
            old_poster = video.poster_object_path or own_public_path(video.thumbnail_url)
            if not old_video:
                raise CopyRefused('The video is not in our storage')
            old_public = [path for path in (old_video, old_poster) if path]
            new['original_object_path'] = 'videos/' + old_video
            new['original_poster_path'] = 'videos/' + old_poster if old_poster else ''
    # PostgreSQL refuses a value longer than its column, SQLite does not.
    check_fits(video, new)

    stored = [copy_path, still_path]
    try:
        for path, data, content_type in ((copy_path, copy, 'video/mp4'), (still_path, still, 'image/jpeg')):
            if public:
                storage.upload_bytes_to_supabase(path, data, content_type)
            else:
                storage.upload_private_bytes(
                    path, data, content_type, bucket=storage.SUPABASE_PRIVATE_VIDEO_BUCKET)
        if old_public:
            _keep_original_privately(old_video, old_poster, source_sha256)

        with transaction.atomic():
            video = _claimed(video_id, worker_id)
            video.copy_approved_at = None
            _check_version(video, areas_version)
            if (_visitors_bucket(video) != new['media_bucket']
                    or video.blur_version != started_version
                    or {name: getattr(video, name) for name in _FILE_FIELDS} != started_from):
                raise CopyRefused('The video changed while its copy was being made')
            video.copy_muted = _muted_by_worker(video, muted)
            if wanted_mutes(video) is None:
                video.voice_choice = {'off': False, 'parts': [
                    {'start': start, 'end': end, 'muted': True} for start, end in video.copy_muted]}
            replaced_public, replaced_private = _copy_paths(video)
            if replaced_public:
                video.replaced_public_paths = list(dict.fromkeys(
                    [*(video.replaced_public_paths or []), *replaced_public]))
            for field, value in new.items():
                setattr(video, field, value)
            # 'cleanup' until the old files are gone, so a stop right here is noticed.
            _set_state(video, 'cleanup' if old_public else 'ready')
            if found is not None:
                BlurAreas.objects.create(video=video, **found)
                video.blur_version += 1
            video.save(update_fields=[
                *_FILE_FIELDS, *_COPY_FIELDS, *_VOICE_FIELDS, *_REVIEW_FIELDS,
                'replaced_public_paths', 'updated_at'])
    except Exception:
        _delete_quietly(stored, private=not public)
        raise

    if old_public or replaced_public:
        remove_old_public_files(video)
    if replaced_private:
        _delete_quietly(replaced_private, private=True)
    return video.copy_status


def _number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AreasInvalid('Times and boxes must be numbers.')
    try:
        value = float(value)
    except OverflowError:
        value = math.inf
    if not math.isfinite(value):
        raise AreasInvalid('Times and boxes must be finite numbers.')
    return value


def validate_areas(width, height, areas) -> dict:
    """{'width', 'height', 'areas'} as analyzer/blur_areas.py writes them; AreasInvalid otherwise.

    Rounded as the analyzer does, then checked, so an area that rounding
    empties is refused and not stored. Unknown keys are dropped.
    """
    for side in (width, height):
        if isinstance(side, bool) or not isinstance(side, int) or not 0 < side <= MAX_FRAME_SIDE:
            raise AreasInvalid(f'width and height must be whole numbers from 1 to {MAX_FRAME_SIDE}.')
    if not isinstance(areas, list) or len(areas) > MAX_AREAS:
        raise AreasInvalid(f'areas must be a list of at most {MAX_AREAS} areas.')
    clean = []
    for area in areas:
        if not isinstance(area, dict):
            raise AreasInvalid('Each area must be an object.')
        box = area.get('box')
        if not isinstance(box, list) or len(box) != 4:
            raise AreasInvalid('box must be [x1, y1, x2, y2].')
        start, end = (round(_number(area.get(name)), 3) for name in ('start', 'end'))
        x1, y1, x2, y2 = box = [round(_number(value), 1) for value in box]
        if not 0 <= start < end:
            raise AreasInvalid('An area must start at 0 or later and end after it starts.')
        if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
            raise AreasInvalid('A box must have a size and lie inside the frame.')
        if area.get('kind') not in AREA_KINDS:
            raise AreasInvalid(f"kind must be one of {', '.join(AREA_KINDS)}.")
        clean.append({'start': start, 'end': end, 'box': box, 'kind': area['kind']})
    return {'width': width, 'height': height, 'areas': clean}


def stored_areas(video) -> dict | None:
    """{'width', 'height', 'areas'} of the clip, or None when they were never set."""
    return BlurAreas.objects.filter(video=video).values('width', 'height', 'areas').first()


def copy_id(video) -> str:
    """Names one finished copy: new for each copy, and the same in either bucket. '' without one."""
    match = _COPY_NAME.search(video.video_object_path or '')
    return match.group(1) if match and video.original_object_path else ''


def review_state(video) -> str:
    """What the owner can do about the copy: none, preparing, failed, to_approve or approved."""
    if copy_id(video):
        if video.copy_approved_at:
            return 'approved'
        # One published before approval was required waits for move_private_media.
        return 'to_approve' if is_private_media(video) else 'preparing'
    if video.copy_status == 'failed':
        return 'failed'
    return 'preparing' if video.copy_status in ('pending', 'processing') else 'none'


def waiting_for_check(owner_clerk_user_id: str) -> list[Video]:
    """The owner's clips that visitors cannot watch until the owner approves the copy, newest first."""
    videos = Video.objects.filter(
        owner_clerk_user_id=owner_clerk_user_id, deleted_at__isnull=True, status='ready',
        visibility__in=VISITOR_VISIBILITIES, copy_approved_at__isnull=True,
    ).order_by('-created_at', '-id')
    return [video for video in videos if review_state(video) == 'to_approve']


def _reviewed(video_id) -> Video:
    """The clip, locked, for a change its owner asks for; CopyRefused when it is gone."""
    video = Video.objects.select_for_update().filter(
        id=video_id, deleted_at__isnull=True, status='ready').first()
    if video is None:
        raise CopyRefused('The video is no longer there.')
    return video


def change_areas(video_id, version: int, areas: dict) -> Video:
    """Store what validate_areas returned, withdraw the approval and ask for a new copy.

    `version` is the blur_version the owner saw: another one is refused, so an
    old page cannot undo a newer change. The same areas again change nothing.
    """
    private: list[str] = []
    with transaction.atomic():
        video = _reviewed(video_id)
        if version != video.blur_version:
            raise CopyRefused('The areas or the file changed meanwhile. Load them again.')
        if areas == stored_areas(video):
            return video
        if not video.original_object_path and not shows_old_original(video):
            raise CopyRefused('The video is not in our storage.')
        BlurAreas.objects.update_or_create(video=video, defaults=areas)
        video.blur_version += 1
        video.copy_approved_at = None
        # The visitor fields of a clip from before copies existed name its original: keep them.
        if video.original_object_path:
            private = _drop_visitor_files(video)
            video.media_bucket = _visitors_bucket(video)
        _set_state(video, 'pending' if video.visibility in VISITOR_VISIBILITIES else '')
        video.save(update_fields=[*UPLOAD_FIELDS, 'updated_at'])
    remove_replaced(video, private)
    return video


def approve_copy(video_id, wanted_copy_id: str) -> Video:
    """Show visitors the draft with this id. Any other copy is refused.

    An error from storage changes nothing.
    """
    with transaction.atomic():
        video = _reviewed(video_id)
        if not wanted_copy_id or wanted_copy_id != copy_id(video):
            raise CopyRefused('This copy was replaced. Look at the new one first.')
        if video.copy_approved_at:
            return video
        if not is_private_media(video):
            raise CopyRefused('This copy cannot be approved yet.')
        # Saved first: relocate_media publishes only an approved copy, and if it
        # raises, this is rolled back too.
        video.copy_approved_at = timezone.now()
        video.save(update_fields=['copy_approved_at', 'updated_at'])
        if _visitors_bucket(video) == 'public':
            relocate_media(video, to_private=False)
    return video


def with_old_public_files():
    """Videos, deleted ones too, with replaced public files that are not known to be gone."""
    return Video.objects.filter(Q(copy_status='cleanup') | Q(replaced_public_paths__isnull=False))


def remove_old_public_files(video) -> bool:
    """Delete what a copy or a new upload replaced in the public bucket, and note that it is gone."""
    gone = leftover_public_paths(video)
    if not _delete_quietly(gone, private=False):
        return False
    with transaction.atomic():
        # Read again under a lock: an upload may have added files meanwhile.
        row = Video.objects.select_for_update().filter(id=video.id).first()
        if row is None:
            return True
        if row.copy_status == 'cleanup' and set(leftover_public_paths(row)) <= set(gone):
            row.copy_status = 'ready'
        row.replaced_public_paths = [
            path for path in row.replaced_public_paths or [] if path not in gone] or None
        row.save(update_fields=['copy_status', 'replaced_public_paths', 'updated_at'])
    video.copy_status = row.copy_status
    video.replaced_public_paths = row.replaced_public_paths
    return True
