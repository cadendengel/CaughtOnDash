"""purge_deleted_videos hard-deletes long soft-deleted videos and their files (FAC-176).

Storage is always patched, so no network call is ever made.
"""
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from apps import storage
from apps.incidents.models import EvidenceArtifact
from apps.videos.models import Video, VideoComment

COMMAND = 'apps.videos.management.commands.purge_deleted_videos'


def _video(deleted_days_ago=None, **fields):
    if deleted_days_ago is not None:
        fields['deleted_at'] = timezone.now() - timedelta(days=deleted_days_ago)
        fields.setdefault('status', 'deleted')
    fields.setdefault('owner_clerk_user_id', 'owner')
    return Video.objects.create(**fields)


class PurgeDeletedVideosTests(TestCase):
    def setUp(self):
        self.stored = []  # ids, taken at call time: delete() clears the instance's id
        self.failing = set()
        storage_patch = patch(f'{COMMAND}.delete_video_storage', side_effect=self._delete_storage)
        self.delete_storage = storage_patch.start()
        self.addCleanup(storage_patch.stop)

    def _delete_storage(self, video):
        self.stored.append(video.id)
        if video.id in self.failing:
            raise RuntimeError('storage said no')

    def _purge(self, *args):
        out = StringIO()
        call_command('purge_deleted_videos', *args, stdout=out)
        return out.getvalue()

    def _ids(self):
        return set(Video.objects.values_list('id', flat=True))

    def test_old_deleted_video_is_purged_and_a_recent_one_kept(self):
        old, recent = _video(31), _video(5)
        old_id = old.id
        VideoComment.objects.create(video=old, user_clerk_user_id='viewer', text='hi')

        output = self._purge()

        self.assertEqual(self._ids(), {recent.id})
        self.assertEqual(self.stored, [old_id])
        self.assertFalse(VideoComment.objects.exists())
        self.assertIn('Purged 1 video(s); 0 skipped after storage errors.', output)

    def test_rows_without_deleted_at_are_never_touched(self):
        live = _video(status='ready')
        marked = _video(status='deleted')  # status alone does not make it deleted
        Video.objects.update(created_at=timezone.now() - timedelta(days=90))

        output = self._purge('--older-than-days', '1')

        self.assertEqual(self._ids(), {live.id, marked.id})
        self.delete_storage.assert_not_called()
        self.assertIn('Purged 0 video(s); 0 skipped after storage errors.', output)

    def test_storage_failure_keeps_that_row_and_continues(self):
        first, second = _video(60), _video(40)
        first_id, second_id = first.id, second.id
        self.failing = {first_id}

        with self.assertLogs(COMMAND, level='ERROR') as logs:
            output = self._purge()  # returns normally, so the exit status is 0

        self.assertEqual(self.stored, [first_id, second_id])
        self.assertEqual(self._ids(), {first_id})
        self.assertIn(str(first_id), logs.output[0])
        self.assertIn('Purged 1 video(s); 1 skipped after storage errors.', output)

    def test_dry_run_changes_nothing(self):
        old, recent = _video(31), _video(5)

        output = self._purge('--dry-run')

        self.assertEqual(self._ids(), {old.id, recent.id})
        self.delete_storage.assert_not_called()
        self.assertIn('Would purge 1 video(s).', output)

    def test_window_is_configurable(self):
        _video(31)
        _video(5)

        output = self._purge('--older-than-days', '3')

        self.assertEqual(self._ids(), set())
        self.assertIn('Purged 2 video(s); 0 skipped after storage errors.', output)

    def test_window_below_one_day_is_refused(self):
        old = _video(31)

        for value in ('0', '-1'):
            with self.assertRaises(CommandError):
                self._purge('--older-than-days', value)

        self.assertEqual(self._ids(), {old.id})
        self.delete_storage.assert_not_called()


class PurgeRemovesStoredObjectsTests(TestCase):
    """The real helper, with only the HTTP client patched."""

    def test_public_and_evidence_objects_are_deleted_with_the_row(self):
        for name, value in (('SUPABASE_URL', 'https://example.supabase.co'), ('SUPABASE_SERVICE_KEY', 'key'),
                            ('SUPABASE_BUCKET', 'videos'), ('SUPABASE_EVIDENCE_BUCKET', 'evidence')):
            setting = patch.object(storage, name, value)
            setting.start()
            self.addCleanup(setting.stop)
        video = _video(31, playback_url='https://example.supabase.co/storage/v1/object/public/videos/a/clip.mp4')
        EvidenceArtifact.objects.create(video=video, kind='frame', storage_path='a/frame.jpg', sha256='a' * 64)

        with patch.object(storage, 'requests') as requests:
            requests.delete.return_value.ok = True
            call_command('purge_deleted_videos', stdout=StringIO())

        self.assertEqual(
            [call.kwargs['json'] for call in requests.delete.call_args_list],
            [{'prefixes': ['a/clip.mp4']}, {'prefixes': ['a/frame.jpg']}],
        )
        self.assertFalse(Video.objects.exists())
        self.assertFalse(EvidenceArtifact.objects.exists())
