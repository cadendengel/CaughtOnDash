import json
import uuid
from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Profile
from apps.videos.models import Video, VideoComment, VideoLike

VIEWER = 'user_viewer'


class VideoSearchTests(TestCase):
    def test_search_by_title_returns_video(self):
        # create a video
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Unique Brake Check Event',
                    'description': 'test description',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 10,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='search-user',
        )

        self.assertEqual(create_response.status_code, 200)

        # mark video as ready so search includes it
        Video.objects.filter(id=create_response.json()['video']['id']).update(status='ready')

        # perform a search that should match the title
        resp = self.client.get('/api/videos/search/?q=Brake+Check')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        items = data.get('payload', {}).get('items', []) or data.get('items', [])
        self.assertTrue(any('Brake Check' in (v.get('title') or '') for v in items))

    def test_search_empty_query_returns_empty(self):
        resp = self.client.get('/api/videos/search/?q=')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        items = data.get('payload', {}).get('items', []) or data.get('items', [])
        self.assertEqual(items, [])


class VideoSearchBatchLoadingTests(TestCase):
    def _video(self, owner, title='Lane change'):
        return Video.objects.create(
            owner_clerk_user_id=owner, title=title, status='ready', visibility='public')

    def _profile(self, clerk_user_id, handle):
        return Profile.objects.create(
            clerk_user_id=clerk_user_id,
            email=f'{handle}@example.com',
            username=handle,
            display_name=handle.title(),
            avatar_url=f'https://example.com/{handle}.png',
        )

    def _search(self, q='Lane', caller=None, **params):
        headers = {'HTTP_X_CLERK_USER_ID': caller} if caller else {}
        response = self.client.get('/api/videos/search/', {'q': q, **params}, **headers)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_query_count_does_not_grow_with_the_results(self):
        def seed(start, stop):
            for index in range(start, stop):
                owner = f'user_owner{index}'
                self._profile(owner, f'owner{index}')
                video = self._video(owner)
                VideoLike.objects.create(video=video, user_clerk_user_id=VIEWER)

        seed(0, 2)
        with CaptureQueriesContext(connection) as small:
            self.assertEqual(len(self._search(caller=VIEWER)['items']), 2)

        seed(2, 8)
        with CaptureQueriesContext(connection) as large:
            self.assertEqual(len(self._search(caller=VIEWER)['items']), 8)

        self.assertEqual(len(large), len(small))

    def test_items_carry_the_owner_profile_and_real_counts(self):
        self._profile('user_alice', 'alice')
        video = self._video('user_alice')
        for liker in ('user_one', 'user_two'):
            VideoLike.objects.create(video=video, user_clerk_user_id=liker)
        for text in ('first', 'second', 'third'):
            VideoComment.objects.create(video=video, user_clerk_user_id='user_one', text=text)

        item = self._search()['items'][0]

        self.assertEqual(item['username'], 'alice')
        self.assertEqual(item['display_name'], 'Alice')
        self.assertEqual(item['avatar_url'], 'https://example.com/alice.png')
        self.assertEqual(item['likes_count'], 2)
        self.assertEqual(item['comments_count'], 3)

    def test_owner_without_a_profile_gets_the_fallback_name(self):
        self._video('user_2abcXYZ987')

        item = self._search()['items'][0]

        self.assertEqual(item['username'], 'dash_xyz987')
        self.assertEqual(item['display_name'], 'Dash User XYZ987')
        self.assertEqual(item['avatar_url'], '')

    def test_liked_is_true_only_for_the_video_the_caller_liked(self):
        liked = self._video('user_alice', 'Lane one')
        other = self._video('user_bob', 'Lane two')
        VideoLike.objects.create(video=liked, user_clerk_user_id=VIEWER)
        VideoLike.objects.create(video=other, user_clerk_user_id='user_someone_else')

        flags = {item['id']: item['liked'] for item in self._search(caller=VIEWER)['items']}
        self.assertEqual(flags, {str(liked.id): True, str(other.id): False})

        self.assertFalse(any(item['liked'] for item in self._search()['items']))

    def test_liked_flag_is_right_on_a_later_page(self):
        older = self._video('user_alice', 'Lane older')
        newer = self._video('user_bob', 'Lane newer')
        # created_at is auto_now_add, so it can only be set by an update.
        Video.objects.filter(id=older.id).update(created_at=newer.created_at - timedelta(minutes=1))
        VideoLike.objects.create(video=older, user_clerk_user_id=VIEWER)

        items = self._search(caller=VIEWER, page=2, limit=1)['items']

        self.assertEqual([(item['id'], item['liked']) for item in items], [(str(older.id), True)])

    def test_videos_created_at_the_same_time_page_by_descending_id(self):
        # Inserted out of id order, so the order the rows were saved in cannot pass for it.
        for number in (3, 1, 5, 2, 4):
            Video.objects.create(
                id=uuid.UUID(int=number), owner_clerk_user_id='user_alice', title='Lane change',
                status='ready', visibility='public')
        Video.objects.update(created_at=timezone.now())

        paged = [
            item['id']
            for page in range(1, 6)
            for item in self._search(page=page, limit=1)['items']
        ]

        self.assertEqual(paged, [str(uuid.UUID(int=number)) for number in (5, 4, 3, 2, 1)])

    def test_a_huge_page_answers_200_with_no_items(self):
        self._video('user_alice', 'hello road')

        data = self._search(q='hello', page='99999999999999999999')

        self.assertEqual(data['kind'], 'video-search')
        self.assertEqual((data['count'], data['items']), (1, []))

    def test_page_1000_is_served_and_a_larger_page_reads_as_1000(self):
        self._video('user_alice', 'hello road')

        for page in ('1000', '1001'):
            data = self._search(q='hello', page=page)
            self.assertEqual(data['kind'], 'video-search')
            self.assertEqual((data['count'], data['items']), (1, []))

        self.assertEqual(
            [item['title'] for item in self._search(q='hello', page='1')['items']], ['hello road'])

    def test_a_missing_non_numeric_or_negative_page_is_still_page_1(self):
        self._video('user_alice', 'hello road')

        for params in ({}, {'page': 'abc'}, {'page': '-5'}, {'page': '0'}):
            items = self._search(q='hello', **params)['items']
            self.assertEqual([item['title'] for item in items], ['hello road'], params)

    def test_empty_query_does_no_like_lookup(self):
        video = self._video('user_alice')
        VideoLike.objects.create(video=video, user_clerk_user_id=VIEWER)

        with CaptureQueriesContext(connection) as queries:
            data = self._search(q='', caller=VIEWER)

        self.assertEqual((data['count'], data['items']), (0, []))
        self.assertFalse([query['sql'] for query in queries if 'videolike' in query['sql']])
