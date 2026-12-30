"""Queue a visitor's copy for clips that were online before copies existed.

Without --apply this only counts and explains; it changes nothing. With it,
each clip is queued and keeps playing from its old file. A worker then makes
the copy, and when the copy is accepted the original moves to the private
bucket and the old public files are removed (apps.videos.visitor_copies).
A clip whose copy fails for good keeps giving visitors its original until
--apply --hide-failed takes it offline; its original is kept.
While REQUIRE_COPY_APPROVAL is on visitors get neither until the owner approved
a copy, and --apply also asks for a new, blurred copy wherever an unapproved one
was made without looking for faces and plates.
Running it again is safe: a clip is queued once.
"""

import logging

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.incidents.models import EvidenceRecord
from apps.videos.media import is_private_media, own_public_path
from apps.videos.visitor_copies import (
    hide_old_original,
    queue_old_video,
    remake_copy,
    remove_old_public_files,
    shown_to_visitors,
    shows_old_original,
    unchecked_copies,
    with_old_public_files,
)

logger = logging.getLogger(__name__)


def _in_our_storage(video) -> bool:
    if is_private_media(video):
        return bool(video.video_object_path)
    return bool(own_public_path(video.playback_url))


class Command(BaseCommand):
    help = "Queue a visitor's copy for old public and unlisted clips (only counts them without --apply)"

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Queue the clips; without it they are only counted')
        parser.add_argument('--retry-failed', action='store_true', help='Also queue clips whose copy failed')
        parser.add_argument(
            '--hide-failed', action='store_true',
            help='Also stop showing visitors the original of old clips whose copy failed')
        parser.add_argument('--limit', type=int, help='Queue (and hide) at most this many clips, oldest first')

    def handle(self, *args, **options):
        limit = options['limit']
        if limit is not None and limit < 1:
            raise CommandError('--limit must be at least 1.')

        shown = shown_to_visitors().order_by('created_at')
        old = list(shown.filter(original_object_path='', copy_status=''))
        waiting = [video for video in old if _in_our_storage(video)]
        failed = list(shown.filter(copy_status='failed'))
        approval = settings.REQUIRE_COPY_APPROVAL
        # With approval required no visitor is sent an original, so there is nothing to hide.
        exposed = [] if approval else [video for video in failed if shows_old_original(video)]
        unchecked = list(unchecked_copies().order_by('created_at')) if approval else []
        cleanup = list(with_old_public_files())
        sizes = list(EvidenceRecord.objects.filter(
            video__in=waiting, size_bytes__gt=0).values_list('size_bytes', flat=True))

        count = {name: sum(video.visibility == name for video in waiting) for name in ('public', 'unlisted')}
        self.stdout.write(
            f"{len(waiting)} old clip(s) need a copy: {count['public']} public, {count['unlisted']} unlisted.")
        self.stdout.write(
            f'Known size of their originals: {sum(sizes) / 1_000_000:.1f} MB for {len(sizes)} clip(s), '
            f'unknown for {len(waiting) - len(sizes)}. The copies need about as much space again.')
        self.stdout.write(f'{len(old) - len(waiting)} old clip(s) skipped: no file in our storage.')
        self.stdout.write(
            f"In progress: {shown.filter(copy_status__in=('pending', 'processing')).count()}. "
            f"Done: {shown.filter(copy_status='ready').count()}. Failed: {len(failed)}. "
            f'Clips with old public files still to remove: {len(cleanup)}.')

        if unchecked:
            self.stdout.write(
                f'{len(unchecked)} unapproved copy(ies) were made without looking for faces and plates.')
        if exposed:
            self.stdout.write(
                f'{len(exposed)} of the failed clip(s) still give visitors the uploaded file. --hide-failed keeps '
                'that file in private storage only; visitors then see that the video is being prepared.')

        chosen = waiting + (failed if options['retry_failed'] else [])
        hiding = exposed if options['hide_failed'] else []
        if limit is not None:
            chosen, hiding = chosen[:limit], hiding[:limit]
            unchecked = unchecked[:limit - len(chosen)]

        if not options['apply']:
            then = (
                'Visitors see none of them until the owner approved the copy.' if approval
                else 'Each keeps playing until its copy is checked.')
            self.stdout.write(
                f'With --apply, {len(chosen)} clip(s) would be queued. {then} When a copy is there, its original '
                'moves to private storage and its old public files are deleted.')
            if unchecked:
                self.stdout.write(f'{len(unchecked)} unchecked copy(ies) would be removed and made again.')
            if hiding:
                self.stdout.write(f'{len(hiding)} failed clip(s) would no longer play for visitors.')
            self.stdout.write('Nothing was changed.')
            return

        # Before the queue: a clip that is hidden and queued again must still be failed here.
        remaining = not_hidden = 0
        for video in hiding:
            try:
                remaining += not hide_old_original(video)
            except Exception:
                logger.exception('Video %s: its original could not be hidden', video.id)
                not_hidden += 1
        queued = sum(queue_old_video(video) for video in chosen)
        remade = sum(remake_copy(video.id) for video in unchecked)
        cleaned = sum(remove_old_public_files(video) for video in cleanup)
        remaining += len(cleanup) - cleaned
        self.stdout.write(f'{queued} clip(s) queued. {cleaned} clip(s) cleaned up.')
        if unchecked:
            self.stdout.write(f'{remade} unchecked copy(ies) removed and queued to be made again.')
        if hiding:
            self.stdout.write(f'{len(hiding) - not_hidden} failed clip(s) no longer play for visitors.')
        if not_hidden:
            raise CommandError(f'{not_hidden} failed clip(s) still give visitors the original; run this again.')
        if remaining:
            raise CommandError(f'The old public files of {remaining} clip(s) could not be removed; run this again.')
