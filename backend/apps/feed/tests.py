import base64
from datetime import datetime, timedelta, timezone as dt_timezone

from django.test import TestCase

from apps.accounts.models import Profile
from apps.videos.models import Video, VideoComment, VideoLike


class FeedViewTests(TestCase):
    def test_feed_includes_profile_username(self):
        Profile.objects.create(
            clerk_user_id='test-user',
            email='test@example.com',
            username='testdriver',
            display_name='Test Driver',
        )
        video = Video.objects.create(
            owner_clerk_user_id='test-user',
            title='Dashcam clip',
            description='demo',
            visibility='public',
            status='ready',
            playback_url='https://example.com/video.mp4',
        )

        response = self.client.get('/api/feed/')

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['count'], 1)
        self.assertEqual(payload['items'][0]['id'], str(video.id))
        self.assertEqual(payload['items'][0]['username'], 'testdriver')
        self.assertEqual(payload['items'][0]['display_name'], 'Test Driver')

    def test_feed_includes_engagement_counts_and_liked_state(self):
        Profile.objects.create(
            clerk_user_id='viewer-user',
            email='viewer@example.com',
            username='viewer',
            display_name='Viewer',
        )
        video = Video.objects.create(
            owner_clerk_user_id='owner-user',
            title='Dashcam clip',
            description='demo',
            visibility='public',
            status='ready',
            playback_url='https://example.com/video.mp4',
        )
        VideoLike.objects.create(video=video, user_clerk_user_id='viewer-user')
        VideoComment.objects.create(video=video, user_clerk_user_id='viewer-user', text='Nice catch.')

        response = self.client.get('/api/feed/', HTTP_X_CLERK_USER_ID='viewer-user')

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['items'][0]['likes_count'], 1)
        self.assertEqual(payload['items'][0]['comments_count'], 1)
        self.assertTrue(payload['items'][0]['liked'])


class FeedReadyOnlyTests(TestCase):
    """A record with no stored file must not reach the feed."""

    def _video(self, status):
        return Video.objects.create(
            owner_clerk_user_id='user_owner', visibility='public', status=status)

    def _payload(self):
        response = self.client.get('/api/feed/')
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_feed_returns_only_ready_videos(self):
        videos = {status: self._video(status)
                  for status in ('pending', 'failed', 'processing', 'ready')}

        payload = self._payload()

        self.assertEqual(payload['count'], 1)
        self.assertEqual([item['id'] for item in payload['items']], [str(videos['ready'].id)])
        self.assertEqual(payload['items'][0]['status'], 'ready')

    def test_feed_with_only_pending_videos_is_empty(self):
        self._video('pending')

        payload = self._payload()

        self.assertEqual(payload['items'], [])
        self.assertEqual(payload['count'], 0)


class FeedAnalysisStateTests(TestCase):
    """The feed omitted analysis state entirely.

    Feed cards could not show an analysis badge, and the owner Re-analyze
    button never rendered because analysis_status came back undefined.
    """

    AI_TAGS = ['dashcam', 'highway']

    def setUp(self):
        from django.utils import timezone

        self.video = Video.objects.create(
            owner_clerk_user_id='user_owner',
            title='Analysed clip',
            visibility='public',
            status='ready',
            analysis_status='complete',
            analysis_stage='complete',
            analysis_progress=100,
            analysis_completed_at=timezone.now(),
            ai_summary='A real summary from the worker.',
            ai_tags=self.AI_TAGS,
        )

    def _item(self):
        response = self.client.get('/api/feed/')
        self.assertEqual(response.status_code, 200)
        return response.json()['items'][0]

    def test_feed_reports_analysis_state(self):
        item = self._item()
        self.assertEqual(item['analysis_status'], 'complete')
        self.assertEqual(item['analysis_stage'], 'complete')
        self.assertEqual(item['analysis_progress'], 100)

    def test_feed_exposes_ai_results(self):
        item = self._item()
        self.assertEqual(item['ai_summary'], 'A real summary from the worker.')
        self.assertEqual(item['ai_tags'], self.AI_TAGS)

    def test_feed_includes_views_and_avatar_url(self):
        Video.objects.filter(id=self.video.id).update(views=17)
        item = self._item()
        self.assertEqual(item['views'], 17)
        self.assertIn('avatar_url', item)

    def test_feed_exposes_worker_last_seen_for_staleness_checks(self):
        # The UI uses this to decide whether a 'processing' job is wedged and
        # should offer its owner a re-analyze option.
        from django.utils import timezone

        seen = timezone.now()
        Video.objects.filter(id=self.video.id).update(
            analysis_status='processing', worker_last_seen_at=seen)
        self.assertIsNotNone(self._item()['worker_last_seen_at'])

    def test_feed_serializes_tags_like_the_other_endpoints(self):
        Video.objects.filter(id=self.video.id).update(
            tags=[{'text': 'Highway', 'source': 'user'}])
        feed_tags = self._item()['tags']
        detail = self.client.get(
            f'/api/videos/{self.video.id}/', HTTP_X_SKIP_VIEW_COUNT='1').json()['video']
        self.assertEqual(feed_tags, detail['tags'])
        self.assertEqual(feed_tags, [{'text': 'Highway', 'source': 'user'}])


class FeedPaginationTests(TestCase):
    BASE_TIME = datetime(2026, 1, 1, 12, 0, tzinfo=dt_timezone.utc)

    def _video(self, minutes=0, **fields):
        video = Video.objects.create(**{
            'owner_clerk_user_id': 'user_owner', 'visibility': 'public', 'status': 'ready', **fields})
        # created_at is auto_now_add, so it can only be set by an update.
        Video.objects.filter(id=video.id).update(created_at=self.BASE_TIME + timedelta(minutes=minutes))
        return video

    def _page(self, query=None, **headers):
        response = self.client.get('/api/feed/', query or {}, **headers)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['kind'], 'feed')
        self.assertEqual(payload['count'], len(payload['items']))
        return payload

    def _walk(self, limit, **headers):
        pages = [self._page({'limit': limit}, **headers)]
        while pages[-1]['next_cursor'] is not None:
            self.assertLess(len(pages), 10, 'cursor does not advance')
            pages.append(self._page({'limit': limit, 'cursor': pages[-1]['next_cursor']}, **headers))
        return pages

    def _ids(self, payload):
        return [item['id'] for item in payload['items']]

    def test_pages_walk_the_whole_feed_without_duplicates_or_gaps(self):
        videos = [self._video(minutes=n) for n in range(5)]
        # Hidden rows interleaved with the visible ones must appear on no page.
        self._video(minutes=1, visibility='private')
        self._video(minutes=2, visibility='unlisted')
        self._video(minutes=3, deleted_at=self.BASE_TIME)

        pages = self._walk(limit=2)

        self.assertEqual([page['count'] for page in pages], [2, 2, 1])
        self.assertEqual(
            [video_id for page in pages for video_id in self._ids(page)],
            [str(video.id) for video in reversed(videos)],
        )

    def test_exactly_full_last_page_has_no_next_cursor(self):
        for n in range(4):
            self._video(minutes=n)

        self.assertEqual([page['count'] for page in self._walk(limit=2)], [2, 2])

    def test_videos_sharing_created_at_are_split_across_pages(self):
        videos = [self._video() for _ in range(3)]

        pages = self._walk(limit=1)

        self.assertEqual(
            [video_id for page in pages for video_id in self._ids(page)],
            [str(video_id) for video_id in sorted((video.id for video in videos), reverse=True)],
        )
        self.assertEqual(len(pages), 3)

    def test_next_cursor_encodes_the_last_item_with_microseconds(self):
        older = self._video(minutes=0)
        newer = self._video(minutes=1)

        cursor = self._page({'limit': 1})['next_cursor']

        self.assertEqual(
            base64.urlsafe_b64decode(cursor).decode(),
            f'2026-01-01T12:01:00.000000+00:00|{newer.id}',
        )
        self.assertEqual(self._ids(self._page({'cursor': cursor})), [str(older.id)])

    def test_default_page_is_the_100_newest(self):
        videos = [self._video(minutes=n) for n in range(101)]

        payload = self._page()

        self.assertEqual(payload['count'], 100)
        self.assertEqual(self._ids(payload), [str(video.id) for video in reversed(videos[1:])])
        rest = self._page({'cursor': payload['next_cursor']})
        self.assertEqual(self._ids(rest), [str(videos[0].id)])
        self.assertIsNone(rest['next_cursor'])

    def test_default_page_under_the_limit_has_no_next_cursor(self):
        for n in range(3):
            self._video(minutes=n)

        payload = self._page()

        self.assertEqual(payload['count'], 3)
        self.assertIsNone(payload['next_cursor'])

    def test_empty_feed(self):
        payload = self._page()

        self.assertEqual(payload['items'], [])
        self.assertIsNone(payload['next_cursor'])

    def test_liked_state_on_a_later_page(self):
        liked = self._video(minutes=0)
        self._video(minutes=1)
        VideoLike.objects.create(video=liked, user_clerk_user_id='viewer-user')

        pages = self._walk(limit=1, HTTP_X_CLERK_USER_ID='viewer-user')

        item = pages[1]['items'][0]
        self.assertEqual(item['id'], str(liked.id))
        self.assertTrue(item['liked'])
        self.assertEqual(item['likes_count'], 1)
        self.assertFalse(pages[0]['items'][0]['liked'])

    def test_bad_limit_is_rejected(self):
        for limit in ('abc', '', '1.5', '0', '-1', '101', '9' * 5000):
            with self.subTest(limit=limit[:10]):
                response = self.client.get('/api/feed/', {'limit': limit})
                self.assertEqual(response.status_code, 400)
                self.assertIn('detail', response.json())

    def test_bad_cursor_is_rejected(self):
        video_id = '3f2b8c1e-9a4d-4c2b-8f7e-1d2c3b4a5e6f'
        positions = (
            'not-a-date|not-a-uuid',
            '2026-01-01T12:00:00+00:00',
            f'not-a-date|{video_id}',
            '2026-01-01T12:00:00+00:00|not-a-uuid',
            f'2026-01-01T12:00:00|{video_id}',
            f'0001-01-01T00:00:00+01:00|{video_id}',
        )
        cursors = ['', 'garbage', 'abc$', '\u00e9', base64.urlsafe_b64encode(b'\xff\xfe').decode()]
        cursors += [base64.urlsafe_b64encode(position.encode()).decode() for position in positions]

        for cursor in cursors:
            with self.subTest(cursor=cursor):
                response = self.client.get('/api/feed/', {'cursor': cursor})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {'detail': 'Invalid cursor.'})
