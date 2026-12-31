"""Plates read from a clip, when its owner asks: queue it, hand it out, store it, take it back.

A reading is a lead for the owner and never proof. A worker makes it
(desktop_worker/analyzer/plate_reader.py) from the uploaded original. The text is
encrypted, the pictures are in the private evidence bucket, and both are read
only through the incident endpoints. Nothing here ever logs a plate or puts one
in an error, and nothing looks one up.

The row's `pictures` names every object that may be in storage: a path is saved
there before its upload and leaves only once the object is known to be gone.
"""

from __future__ import annotations

import json
import logging
import math
import re
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps import storage
from apps.incidents import crypto
from apps.incidents.models import EvidenceRecord, PlateReading
from apps.incidents.services import SHA256_PATTERN
from apps.videos.models import Video

logger = logging.getLogger(__name__)

CLAIM_EXPIRES = timedelta(minutes=30)
RETRY_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 3
MAX_PLATES = 10
MAX_PICTURE_BYTES = 1024 * 1024
# What a worker may say about a failure. Anything else is stored as 'failed'.
ERRORS = ('download', 'unreadable', 'too_long', 'failed')
NOT_FINISHED = 'not_finished'

_TEXT = re.compile(r'[A-Z0-9?]{4,10}')


class ReadingRefused(Exception):
    """The request does not fit the state or the data that was sent. Its text never holds what was sent."""


def _locked(video_id) -> PlateReading | None:
    # Without `result`: loading it decrypts it, which fails without the right key.
    return PlateReading.objects.select_for_update().defer('result').filter(video_id=video_id).first()


def _start_over(reading: PlateReading, status: str, error: str = '') -> None:
    """Drop the result and whoever was working on one. `pictures` stays until the objects are gone."""
    reading.status = status
    reading.error = error
    reading.claim_id = None
    reading.claimed_by = ''
    reading.claimed_at = None
    reading.attempts = 0
    reading.result = ''
    reading.finished_at = None


# --- What the owner does ----------------------------------------------------------

def request_reading(video, caller: str) -> None:
    """Ask for the plates of one clip. Asking again while it waits changes nothing.

    Raises ImproperlyConfigured without encryption keys, before anything is stored.
    """
    crypto.encrypt('check')
    with transaction.atomic():
        # The clip's row is locked so that two requests cannot both create one.
        if not Video.objects.select_for_update().filter(
                id=video.id, deleted_at__isnull=True, status='ready').exists():
            raise ReadingRefused('The video is not ready.')
        reading = _locked(video.id) or PlateReading(video=video)
        if reading.status in ('pending', 'processing'):
            return
        if reading.status == 'done':
            raise ReadingRefused('The plates were read already. Delete the result first.')
        _start_over(reading, 'pending')
        reading.requested_by = caller
        reading.requested_at = timezone.now()
        reading.save()
        left_behind = list(reading.pictures)
    # Pictures of an earlier reading that storage would not delete then.
    remove_pictures(video.id, left_behind)


def delete_reading(video) -> bool:
    """Remove a reading, finished or not, and its pictures. False when there was none.

    Storage goes first: if it refuses, this raises and nothing is removed.
    """
    for _ in range(3):
        paths = PlateReading.objects.filter(video=video).values_list('pictures', flat=True).first()
        if paths is None:
            return False
        storage.delete_private_objects(paths)
        with transaction.atomic():
            reading = _locked(video.id)
            if reading is None:
                return True
            # A worker may have stored a result meanwhile: then its pictures go too.
            if set(reading.pictures) <= set(paths):
                reading.delete()
                return True
    raise RuntimeError('the reading kept changing')


def clear_for_new_file(video) -> list[str]:
    """Drop the reading of a file that is being replaced; returns the pictures for remove_pictures.

    Call it in the transaction that records the new file.
    """
    reading = _locked(video.id)
    if reading is None:
        return []
    _start_over(reading, '')
    reading.save()
    return list(reading.pictures)


def remove_pictures(video_id, paths: list[str]) -> bool:
    """Delete pictures nobody needs any more. If storage refuses, the row keeps their paths."""
    if not paths:
        return True
    try:
        storage.delete_private_objects(paths)
        gone = True
    except Exception as exc:
        logger.error('Video %s: could not delete %d plate picture(s): %s', video_id, len(paths), type(exc).__name__)
        gone = False
    with transaction.atomic():
        video = Video.objects.select_for_update().filter(id=video_id).first()
        reading = _locked(video_id) if video else None
        if gone and reading is not None:
            reading.pictures = [path for path in reading.pictures if path not in paths]
            reading.save(update_fields=['pictures'])
        elif not gone and video is not None:
            # Also when the row went meanwhile: something must still name these objects.
            reading = reading or PlateReading(video=video)
            reading.pictures = list(dict.fromkeys([*reading.pictures, *paths]))
            reading.save()
    return gone


def payload(video, *, is_owner: bool) -> dict:
    """The reading as the report page shows it, for the owner and the admins only."""
    reading = PlateReading.objects.filter(video=video).first()
    status = reading.status if reading else ''
    result = json.loads(reading.result) if reading and status == 'done' and reading.result else {}
    plates = result.get('plates') or []
    urls = {}
    if plates:
        try:
            urls = storage.signed_object_urls(
                [plate['picture'] for plate in plates], bucket=storage.SUPABASE_EVIDENCE_BUCKET,
                expires_in=storage.SIGNED_URL_SECONDS)
        except Exception as exc:
            # The readings are still worth showing without their pictures.
            logger.warning('Video %s: could not sign the plate pictures: %s', video.id, type(exc).__name__)
    return {
        'status': status,
        'error': reading.error if reading else '',
        'checked_seconds': result.get('checked_seconds'),
        'plates': [{'text': plate['text'], 't_seconds': plate['t_seconds'], 'url': urls.get(plate['picture'])}
                   for plate in plates],
        'can_request': bool(is_owner and video.status == 'ready' and status in ('', 'failed')),
    }


# --- What the worker does -----------------------------------------------------------

def _wanted():
    return PlateReading.objects.defer('result').filter(video__deleted_at__isnull=True, video__status='ready')


def claim_next_reading(worker_id: str, now=None) -> PlateReading | None:
    """Give the worker the next clip whose owner asked, or None.

    A claim that ran out is given again; after MAX_ATTEMPTS the reading has failed.
    """
    now = now or timezone.now()
    expired = Q(status='processing') & (Q(claimed_at__lt=now - CLAIM_EXPIRES) | Q(claimed_at__isnull=True))
    with transaction.atomic():
        for reading in _wanted().select_for_update(of=('self',)).filter(expired, attempts__gte=MAX_ATTEMPTS):
            _start_over(reading, 'failed', NOT_FINISHED)
            reading.save()
        reading = (
            _wanted()
            .select_for_update(skip_locked=True, of=('self',))
            .filter(
                expired
                | Q(status='pending', claimed_at__isnull=True)
                | Q(status='pending', claimed_at__lt=now - RETRY_AFTER))
            .order_by('requested_at')
            .first()
        )
        if reading is None:
            return None
        reading.status = 'processing'
        reading.claim_id = uuid.uuid4()
        reading.claimed_by = worker_id
        reading.claimed_at = now
        reading.attempts += 1
        reading.save(update_fields=['status', 'claim_id', 'claimed_by', 'claimed_at', 'attempts'])
        return reading


def _claimed(video_id, claim_id: str) -> PlateReading:
    """The reading, locked, if this claim still holds it; ReadingRefused otherwise."""
    reading = _locked(video_id)
    if (reading is None or reading.status != 'processing' or not claim_id or str(reading.claim_id) != claim_id
            or not Video.objects.filter(id=video_id, deleted_at__isnull=True).exists()):
        raise ReadingRefused('This claim no longer holds the reading')
    return reading


@transaction.atomic
def fail_reading(video_id, claim_id: str, error: str, *, count: bool = True) -> str:
    """Record a failed attempt and return the new state. count=False gives the attempt back."""
    reading = _claimed(video_id, claim_id)
    if not count:
        reading.attempts = max(0, reading.attempts - 1)
    reading.status = 'failed' if reading.attempts >= MAX_ATTEMPTS else 'pending'
    reading.error = error if error in ERRORS else 'failed'
    reading.claim_id = None
    reading.claimed_by = ''
    reading.save(update_fields=['status', 'error', 'attempts', 'claim_id', 'claimed_by'])
    logger.warning('Video %s: reading its plates failed (attempt %d)', video_id, reading.attempts)
    return reading.status


def _seconds(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ReadingRefused('Times must be numbers of 0 or more')
    return round(float(value), 3)


def _check_result(result: str, pictures: list[bytes]) -> tuple[float | None, list[tuple[str, float, bytes]]]:
    try:
        sent = json.loads(result)
        plates = sent['plates']
        # Only there when the worker stopped before the end of the clip.
        checked = sent.get('checked_seconds')
        checked = None if checked is None else _seconds(checked)
        rows = [(plate['text'], _seconds(plate['t_seconds'])) for plate in plates]
    except (ValueError, KeyError, TypeError, RecursionError):
        # The cause is left out: its text can quote what was sent.
        raise ReadingRefused('The result is not in the expected format') from None
    if len(rows) > MAX_PLATES or len(rows) != len(pictures):
        raise ReadingRefused(f'There must be at most {MAX_PLATES} plates, each with one picture')
    if not all(isinstance(text, str) and _TEXT.fullmatch(text) for text, _ in rows):
        raise ReadingRefused('A reading has 4 to 10 letters, digits or question marks')
    if not all(picture.startswith(b'\xff\xd8\xff') and len(picture) <= MAX_PICTURE_BYTES for picture in pictures):
        raise ReadingRefused(f'A picture must be a JPEG of at most {MAX_PICTURE_BYTES} bytes')
    return checked, [(text, at, picture) for (text, at), picture in zip(rows, pictures)]


def _check_source(video_id, source_sha256: str) -> None:
    source = source_sha256.lower()
    if not SHA256_PATTERN.match(source):
        raise ReadingRefused('source_sha256 is required')
    uploaded = EvidenceRecord.objects.filter(video_id=video_id).values_list('sha256', flat=True).first()
    if uploaded and uploaded.lower() != source:
        raise ReadingRefused('The plates were not read from the uploaded file')


def accept_reading(video_id, claim_id: str, result: str, pictures: list[bytes], source_sha256: str) -> None:
    """Store what a worker read. Whatever goes wrong, its pictures do not stay behind unnoticed."""
    checked, plates = _check_result(result, pictures)
    crypto.encrypt('check')
    paths = [f'{video_id}/plates/{uuid.uuid4()}.jpg' for _ in plates]
    with transaction.atomic():
        reading = _claimed(video_id, claim_id)
        _check_source(video_id, source_sha256)
        reading.pictures = [*reading.pictures, *paths]
        reading.save(update_fields=['pictures'])
    try:
        for path, (_, _, picture) in zip(paths, plates):
            storage.upload_private_bytes(path, picture, 'image/jpeg')
        with transaction.atomic():
            reading = _claimed(video_id, claim_id)
            _start_over(reading, 'done')
            reading.finished_at = timezone.now()
            reading.result = json.dumps({
                'checked_seconds': checked,
                'plates': [{'text': text, 't_seconds': at, 'picture': path}
                           for path, (text, at, _) in zip(paths, plates)],
            })
            reading.save()
    except Exception:
        remove_pictures(video_id, paths)
        raise
    logger.info('Video %s: %d plate reading(s) stored', video_id, len(plates))
