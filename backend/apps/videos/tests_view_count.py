"""View counting: atomic, and at most once per viewer per video per window.

POST /api/videos/<id>/view/ and the detail GET share one dedupe key per viewer
and video. A viewer is the Clerk id, else the rightmost X-Forwarded-For entry,
else REMOTE_ADDR. cache.clear() stands in for the window passing.
"""

from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.videos import views as video_views
from apps.videos.models import Video

OWNER = 'user_owner'
STRANGER = 'user_stranger'


def _video(views=0, **overrides):
    fields = dict(owner_clerk_user_id=OWNER, title='Lane change', status='ready', visibility='public', views=views)
    fields.update(overrides)
    return Video.objects.create(**fields)


def _stored(video):
    video.refresh_from_db()
    return video.views


class ViewCountTests(TestCase):
    def setUp(self):
        cache.clear()

    def post(self, video, **headers):
        response = self.client.post(f'/api/videos/{video.id}/view/', **headers)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload), {'kind', 'video'})
        self.assertEqual(payload['kind'], 'video-view')
        self.assertEqual(payload['video'], {'id': str(video.id), 'views': payload['video']['views']})
        return payload['video']['views']

    def get(self, video, **headers):
        response = self.client.get(f'/api/videos/{video.id}/', **headers)
        self.assertEqual(response.status_code, 200)
        return response.json()['video']['views']

    def test_repeated_anonymous_posts_count_once(self):
        video = _video()

        answers = [self.post(video) for _ in range(5)]

        self.assertEqual(answers, [1, 1, 1, 1, 1])
        self.assertEqual(_stored(video), 1)

    def test_different_viewers_each_count_and_a_user_is_keyed_by_id_not_ip(self):
        video = _video()

        self.post(video, HTTP_X_CLERK_USER_ID='user-a')
        self.post(video, HTTP_X_CLERK_USER_ID='user-b')
        self.assertEqual(_stored(video), 2)

        self.post(video, HTTP_X_FORWARDED_FOR='203.0.113.1')
        self.post(video, HTTP_X_FORWARDED_FOR='203.0.113.2')
        self.assertEqual(_stored(video), 4)

        self.assertEqual(self.post(video, HTTP_X_CLERK_USER_ID='user-a', HTTP_X_FORWARDED_FOR='203.0.113.9'), 4)
        self.assertEqual(_stored(video), 4)

    def test_a_spoofed_leftmost_forwarded_entry_does_not_count_again(self):
        video = _video()

        self.post(video, HTTP_X_FORWARDED_FOR='1.1.1.1, 198.51.100.7')
        self.post(video, HTTP_X_FORWARDED_FOR='2.2.2.2, 198.51.100.7')

        self.assertEqual(_stored(video), 1)

    def test_detail_get_dedupes_and_shares_the_key_with_view(self):
        video = _video(views=4)

        self.assertEqual(self.get(video), 5)
        self.assertEqual(self.get(video), 5)
        self.assertEqual(_stored(video), 5)
        self.assertEqual(self.post(video), 5)
        self.assertEqual(self.get(video, HTTP_X_CLERK_USER_ID=STRANGER), 6)
        self.assertEqual(_stored(video), 6)

    def test_view_then_detail_get_counts_once(self):
        video = _video(views=4)

        self.assertEqual(self.post(video, HTTP_X_CLERK_USER_ID=STRANGER), 5)
        self.assertEqual(self.get(video, HTTP_X_CLERK_USER_ID=STRANGER), 5)
        self.assertEqual(_stored(video), 5)

    def test_the_same_viewer_counts_again_after_the_window(self):
        video = _video()
        self.assertEqual(self.post(video), 1)
        self.assertEqual(self.post(video), 1)

        cache.clear()

        self.assertEqual(self.post(video), 2)
        self.assertEqual(_stored(video), 2)

    def test_the_skip_header_counts_nothing_and_leaves_no_entry(self):
        video = _video(views=4)

        with patch.object(video_views.cache, 'add', wraps=video_views.cache.add) as add:
            self.assertEqual(self.get(video, HTTP_X_SKIP_VIEW_COUNT='1'), 4)
        add.assert_not_called()
        self.assertEqual(_stored(video), 4)
        # No entry was left, so the same viewer's open still counts.
        self.assertEqual(self.get(video), 5)

    def test_a_zero_view_video_reads_one_after_the_first_count(self):
        posted, opened = _video(views=0), _video(views=0)

        self.assertEqual(self.post(posted), 1)
        self.assertEqual(self.get(opened), 1)
        self.assertEqual((_stored(posted), _stored(opened)), (1, 1))

    def test_the_increment_is_atomic_and_ignores_a_stale_instance(self):
        for name, call in (('view', self.post), ('detail', self.get)):
            with self.subTest(endpoint=name):
                cache.clear()
                video = _video(views=0)
                real_add = video_views.cache.add

                def add_after_a_concurrent_change(*args, **kwargs):
                    # Another request raised the count after the view loaded the video.
                    Video.objects.filter(id=video.id).update(views=10)
                    return real_add(*args, **kwargs)

                with patch.object(video_views.cache, 'add', side_effect=add_after_a_concurrent_change), \
                        CaptureQueriesContext(connection) as queries:
                    call(video)

                self.assertEqual(_stored(video), 11)
                view_updates = [
                    q['sql'] for q in queries.captured_queries
                    if q['sql'].startswith('UPDATE') and '"views" = 10' not in q['sql']
                ]
                self.assertEqual(len(view_updates), 1, view_updates)
                self.assertIn('"views" + 1', view_updates[0])
                self.assertNotIn('updated_at', view_updates[0])

    def test_views_py_no_longer_increments_in_memory(self):
        source = Path(video_views.__file__).read_text(encoding='utf-8')
        self.assertNotIn('views += 1', source)


class BlockedRequestsCountNothingTests(TestCase):
    def setUp(self):
        cache.clear()

    def assert_no_count(self, method, url, status, **headers):
        with patch.object(video_views.cache, 'add', wraps=video_views.cache.add) as add:
            response = getattr(self.client, method)(url, **headers)
        self.assertEqual(response.status_code, status)
        add.assert_not_called()

    def test_private_deleted_and_invalid_ids_count_nothing(self):
        private = _video(visibility='private')
        deleted = _video(deleted_at=timezone.now())
        for method in ('get', 'post'):
            suffix = 'view/' if method == 'post' else ''
            with self.subTest(method=method):
                self.assert_no_count(method, f'/api/videos/{private.id}/{suffix}', 404,
                                     HTTP_X_CLERK_USER_ID=STRANGER)
                self.assert_no_count(method, f'/api/videos/{deleted.id}/{suffix}', 404)
                # The <uuid:> route answers 404 before the view's own 400 branch.
                self.assert_no_count(method, f'/api/videos/not-a-uuid/{suffix}', 404)
        self.assertEqual((_stored(private), _stored(deleted)), (0, 0))

        # The 404 left no entry: once public, the same stranger's view counts.
        Video.objects.filter(id=private.id).update(visibility='public')
        response = self.client.post(f'/api/videos/{private.id}/view/', HTTP_X_CLERK_USER_ID=STRANGER)
        self.assertEqual(response.json()['video']['views'], 1)


class ViewerKeyTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def key(self, clerk_user_id='', **meta):
        request = self.factory.get('/')
        request.META.pop('REMOTE_ADDR', None)
        request.META.update(meta)
        return video_views._viewer_key(request, clerk_user_id)

    def test_a_signed_in_viewer_is_keyed_by_clerk_id(self):
        self.assertEqual(self.key('user-a', HTTP_X_FORWARDED_FOR='1.2.3.4', REMOTE_ADDR='10.0.0.1'), 'user:user-a')

    def test_the_rightmost_non_empty_forwarded_entry_wins(self):
        self.assertEqual(self.key(HTTP_X_FORWARDED_FOR='1.1.1.1, 198.51.100.7 , ', REMOTE_ADDR='10.0.0.1'),
                         'ip:198.51.100.7')

    def test_a_blank_forwarded_header_falls_back_to_remote_addr(self):
        for header in ('', ' , ', ','):
            with self.subTest(header=header):
                self.assertEqual(self.key(HTTP_X_FORWARDED_FOR=header, REMOTE_ADDR='10.0.0.1'), 'ip:10.0.0.1')

    def test_no_address_at_all_is_unknown(self):
        self.assertEqual(self.key(), 'ip:unknown')
