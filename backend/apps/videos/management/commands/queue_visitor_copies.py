"""Queue a visitor's copy for clips that were online before copies existed.

Without --apply this only counts and explains; it changes nothing. With it,
each clip is queued and keeps playing from its old file. A worker then makes
the copy, and when the copy is accepted the original moves to the private
bucket and the old public files are removed (apps.videos.visitor_copies).
Running it again is safe: a clip is queued once.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.incidents.models import EvidenceRecord
from apps.videos.media import is_private_media, own_public_path
from apps.videos.models import Video
from apps.videos.visitor_copies import queue_old_video, remove_old_public_files, shown_to_visitors


def _in_our_storage(video) -> bool:
    if is_private_media(video):
        return bool(video.video_object_path)
    return bool(own_public_path(video.playback_url))


class Command(BaseCommand):
    help = "Queue a visitor's copy for old public and unlisted clips (only counts them without --apply)"

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Queue the clips; without it they are only counted')
        parser.add_argument('--retry-failed', action='store_true', help='Also queue clips whose copy failed')
        parser.add_argument('--limit', type=int, help='Queue at most this many clips, oldest first')

    def handle(self, *args, **options):
        limit = options['limit']
        if limit is not None and limit < 1:
            raise CommandError('--limit must be at least 1.')

        shown = shown_to_visitors().order_by('created_at')
        old = list(shown.filter(original_object_path='', copy_status=''))
        waiting = [video for video in old if _in_our_storage(video)]
        failed = list(shown.filter(copy_status='failed'))
        cleanup = list(Video.objects.filter(copy_status='cleanup'))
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
            f'Old public files still to remove: {len(cleanup)}.')

        chosen = waiting + (failed if options['retry_failed'] else [])
        if limit is not None:
            chosen = chosen[:limit]

        if not options['apply']:
            self.stdout.write(
                f'With --apply, {len(chosen)} clip(s) would be queued. Each keeps playing until its copy is '
                'checked. Then its original moves to private storage and its old public files are deleted.')
            self.stdout.write('Nothing was changed.')
            return

        queued = sum(queue_old_video(video) for video in chosen)
        remaining = sum(not remove_old_public_files(video) for video in cleanup)
        self.stdout.write(f'{queued} clip(s) queued. {len(cleanup) - remaining} clip(s) cleaned up.')
        if remaining:
            raise CommandError(f'The old public files of {remaining} clip(s) could not be removed; run this again.')
