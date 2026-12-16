"""Management command to hard-delete videos that were soft-deleted long ago."""

import logging
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.videos.cleanup import delete_video_storage
from apps.videos.models import Video

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Permanently delete videos soft-deleted more than N days ago, with their storage objects'

    def add_arguments(self, parser):
        parser.add_argument(
            '--older-than-days',
            type=int,
            default=30,
            help='Purge videos soft-deleted more than this many days ago (default: 30, minimum: 1)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Only report how many videos would be purged',
        )

    def handle(self, *args, **options):
        days = options['older_than_days']
        if days < 1:
            raise CommandError('--older-than-days must be at least 1.')

        # deleted_at is the only test of "deleted": a row without it is live,
        # whatever its status says.
        videos = Video.objects.filter(
            deleted_at__isnull=False,
            deleted_at__lt=timezone.now() - timedelta(days=days),
        ).order_by('deleted_at')

        if options['dry_run']:
            self.stdout.write(f'Would purge {videos.count()} video(s).')
            return

        purged = skipped = 0
        for video in list(videos):
            # Storage first: if it refuses, keep the row so the next run can
            # still find the paths.
            try:
                delete_video_storage(video)
            except Exception as exc:
                logger.error('Could not delete storage for video %s: %s', video.id, exc)
                skipped += 1
                continue
            video.delete()
            purged += 1

        self.stdout.write(f'Purged {purged} video(s); {skipped} skipped after storage errors.')
