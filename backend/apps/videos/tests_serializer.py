"""The feed, search and the detail page all serialize a video through serialize_video.

Each keeps exactly the keys it returned before the three serializers became one,
and all three show the same public author name for the same owner.
"""

from django.db import connection
from django.core.cache import cache
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Profile
from apps.videos.models import Video, VideoLike
from apps.videos.serializers import FEED_FIELDS, serialize_video

OWNER = 'user_2abcXYZ123'
VIEWER = 'user_viewer'

FEED_KEYS = {
    'id', 'owner_clerk_user_id', 'title', 'description', 'visibility', 'status',
    'original_filename', 'upload_url', 'playback_url', 'thumbnail_url', 'preparing', 'duration_seconds',
    'views', 'tags', 'analysis_status', 'analysis_stage', 'analysis_progress',
    'approval_status', 'state', 'state_label', 'worker_last_seen_at', 'ai_summary', 'ai_tags',
    'dashcam_classification', 'created_at', 'updated_at', 'deleted_at', 'username',
    'display_name', 'avatar_url', 'likes_count', 'comments_count', 'liked',
}
AUTHOR_AND_ENGAGEMENT_KEYS = {'username', 'display_name', 'avatar_url', 'likes_count', 'comments_count', 'liked'}


def _video(owner=OWNER, title='Lane change', **overrides):
    fields = dict(owner_clerk_user_id=owner, title=title, status='ready', visibility='public')
    fields.update(overrides)
    return Video.objects.create(**fields)


class EndpointMixin:
    def _headers(self, caller):
        return {'HTTP_X_CLERK_USER_ID': caller} if caller else {}

    def feed_item(self, video, caller=None):
        response = self.client.get('/api/feed/', **self._headers(caller))
        self.assertEqual(response.status_code, 200)
        return next(item for item in response.json()['items'] if item['id'] == str(video.id))

    def search_item(self, video, caller=None):
        response = self.client.get('/api/videos/search/', {'q': video.title}, **self._headers(caller))
        self.assertEqual(response.status_code, 200)
        return next(item for item in response.json()['items'] if item['id'] == str(video.id))

    def detail(self, video, caller=None):
        response = self.client.get(
            f'/api/videos/{video.id}/', HTTP_X_SKIP_VIEW_COUNT='1', **self._headers(caller))
        self.assertEqual(response.status_code, 200)
        return response.json()['video']

    def all_three(self, video, caller=None):
        return {
            'feed': self.feed_item(video, caller),
            'search': self.search_item(video, caller),
            'detail': self.detail(video, caller),
        }


class KeySetTests(EndpointMixin, TestCase):
    def setUp(self):
        self.video = _video()
        self.to_dict_keys = set(self.video.to_dict())

    def test_feed_fields_constant_is_the_feed_list(self):
        self.assertEqual(set(FEED_FIELDS), FEED_KEYS)
        self.assertEqual(len(FEED_FIELDS), len(FEED_KEYS))

    def test_feed_keys(self):
        item = self.feed_item(self.video)

        self.assertEqual(set(item), FEED_KEYS)
        self.assertNotIn('ai_metadata', item)
        self.assertNotIn('ai_events', item)

    def test_search_keys(self):
        self.assertEqual(set(self.search_item(self.video)), self.to_dict_keys | AUTHOR_AND_ENGAGEMENT_KEYS)

    def test_detail_keys(self):
        item = self.detail(self.video)

        self.assertEqual(set(item), self.to_dict_keys | AUTHOR_AND_ENGAGEMENT_KEYS | {'shares_count', 'sounds', 'voices'})
        self.assertIsNone(item['sounds'])
        self.assertEqual(item['shares_count'], 0)

    def test_unknown_field_set_is_refused(self):
        with self.assertRaises(ValueError):
            serialize_video(self.video, profile=None, liked=False, likes_count=0, comments_count=0, fields='bogus')


class DetailViewCountTests(EndpointMixin, TestCase):
    def setUp(self):
        # View dedupe lives in the cache; keep earlier tests' entries out.
        cache.clear()

    def test_views_rise_by_one_without_the_skip_header(self):
        video = _video(views=4)

        response = self.client.get(f'/api/videos/{video.id}/')

        self.assertEqual(response.json()['video']['views'], 5)
        video.refresh_from_db()
        self.assertEqual(video.views, 5)

    def test_views_stay_with_the_skip_header(self):
        video = _video(views=4)

        self.assertEqual(self.detail(video)['views'], 4)
        video.refresh_from_db()
        self.assertEqual(video.views, 4)


class AuthorNameTests(EndpointMixin, TestCase):
    def assert_names_everywhere(self, username, display_name):
        video = _video()
        for endpoint, item in self.all_three(video).items():
            with self.subTest(endpoint=endpoint):
                self.assertEqual((item['username'], item['display_name']), (username, display_name))

    def test_owner_without_a_profile_gets_the_fallback(self):
        self.assert_names_everywhere('dash_xyz123', 'Dash User XYZ123')

    def test_profile_naming_the_clerk_id_gets_the_fallback(self):
        Profile.objects.create(
            clerk_user_id=OWNER, email='owner@example.com', username=OWNER, display_name=OWNER)

        self.assert_names_everywhere('dash_xyz123', 'Dash User XYZ123')

    def test_a_normal_profile_shows_its_names(self):
        Profile.objects.create(
            clerk_user_id=OWNER, email='driver@example.com', username='testdriver', display_name='Test Driver')

        self.assert_names_everywhere('testdriver', 'Test Driver')


class StateAndLikedTests(EndpointMixin, TestCase):
    def setUp(self):
        self.video = _video(approval_status='approved', analysis_status='processing')
        VideoLike.objects.create(video=self.video, user_clerk_user_id=VIEWER)

    def test_state_comes_through_on_feed_and_detail(self):
        for item in (self.feed_item(self.video), self.detail(self.video)):
            self.assertEqual((item['state'], item['state_label']), ('running', 'Running'))

    def test_liked_for_the_caller_who_liked_it(self):
        for endpoint, item in self.all_three(self.video, caller=VIEWER).items():
            with self.subTest(endpoint=endpoint):
                self.assertIs(item['liked'], True)
                self.assertEqual(item['likes_count'], 1)

    def test_not_liked_for_an_anonymous_caller(self):
        for endpoint, item in self.all_three(self.video).items():
            with self.subTest(endpoint=endpoint):
                self.assertIs(item['liked'], False)
                self.assertEqual(item['likes_count'], 1)


class FeedQueryCountTests(TestCase):
    def _seed(self, index):
        owner = f'user_owner{index}'
        Profile.objects.create(
            clerk_user_id=owner, email=f'owner{index}@example.com',
            username=f'owner{index}', display_name=f'Owner {index}')
        video = _video(owner=owner, title=f'Clip {index}')
        VideoLike.objects.create(video=video, user_clerk_user_id=VIEWER)

    def _feed_queries(self, expected_items):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/api/feed/', HTTP_X_CLERK_USER_ID=VIEWER)
        self.assertEqual(len(response.json()['items']), expected_items)
        return len(queries)

    def test_query_count_is_the_same_for_one_and_three_owners(self):
        self._seed(0)
        one = self._feed_queries(1)

        self._seed(1)
        self._seed(2)
        three = self._feed_queries(3)

        self.assertEqual(one, three)
