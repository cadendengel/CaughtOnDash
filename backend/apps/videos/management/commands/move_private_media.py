"""Move private and unlisted videos still in the public bucket to the private bucket.

Videos uploaded before the private bucket existed kept their public links.
While REQUIRE_COPY_APPROVAL is on, public videos whose copy is not approved
are moved too: their old addresses work until then.
This is a dry run unless given --apply. A failure on one video is printed and
the run goes on; the command fails at the end if any video failed.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from apps.videos.media import PRIVATE, relocate_media
from apps.videos.models import Video


class Command(BaseCommand):
    help = (
        'Move private and unlisted videos, and unapproved ones while approval is required, '
        'from the public bucket to the private bucket (dry run without --apply)')

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Move the files; without it the videos are only listed',
        )

    def handle(self, *args, **options):
        # The default manager includes soft-deleted rows: their public links
        # are as reachable as any other.
        chosen = Q(visibility__in=('private', 'unlisted'))
        if settings.REQUIRE_COPY_APPROVAL:
            chosen |= Q(copy_approved_at__isnull=True) & ~Q(playback_url='', video_object_path='')
        videos = list(
            Video.objects.filter(chosen)
            .exclude(media_bucket=PRIVATE)
            .order_by('created_at')
        )

        if not options['apply']:
            for video in videos:
                self.stdout.write(f'{video.id} {video.visibility}: would move')
            self.stdout.write(f'{len(videos)} video(s) would be moved (dry run).')
            return

        moved = failed = skipped = 0
        for video in videos:
            try:
                relocate_media(video, to_private=True)
            except Exception as exc:
                failed += 1
                self.stdout.write(f'{video.id} {video.visibility}: FAILED: {exc}')
                continue
            if video.media_bucket == PRIVATE:
                moved += 1
                self.stdout.write(f'{video.id} {video.visibility}: moved')
            else:
                skipped += 1
                self.stdout.write(f"{video.id} {video.visibility}: skipped (not in this project's public bucket)")

        self.stdout.write(f'{len(videos)} video(s): {moved} moved, {failed} failed, {skipped} skipped.')
        if failed:
            raise CommandError(f'{failed} video(s) failed to move.')
