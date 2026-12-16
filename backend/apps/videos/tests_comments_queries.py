"""GET /api/videos/{video_id}/comments/ must not run queries per comment (FAC-174)."""
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Profile
from apps.videos.models import Video, VideoComment, VideoCommentLike

CALLER = 'user_caller'


class CommentListTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(owner_clerk_user_id='user_owner', title='Clip')
        self.started = timezone.now() - timedelta(hours=1)
        self.seeded = 0

    def _comment(self, parent=None, *, profile=True, likers=()):
        index = self.seeded
        self.seeded += 1
        clerk_id = f'user_commenter{index:06d}'
        if profile:
            Profile.objects.create(
                clerk_user_id=clerk_id,
                email=f'c{index}@example.com',
                username=f'commenter{index}',
                display_name=f'Commenter {index}',
                avatar_url=f'https://example.com/{index}.png',
            )
        comment = VideoComment.objects.create(
            video=self.video, parent_comment=parent, user_clerk_user_id=clerk_id, text=f'Comment {index}')
        # Explicit timestamps: rows created back to back can tie, and ties have no order.
        VideoComment.objects.filter(id=comment.id).update(created_at=self.started + timedelta(seconds=index))
        for liker in likers:
            VideoCommentLike.objects.create(comment=comment, user_clerk_user_id=liker)
        comment.refresh_from_db()
        return comment

    def _get(self):
        response = self.client.get(f'/api/videos/{self.video.id}/comments/', HTTP_X_CLERK_USER_ID=CALLER)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def _seed_threads(self, threads):
        """Each thread is one comment and one reply, by two different users."""
        for _ in range(threads):
            parent = self._comment(likers=[CALLER])
            self._comment(parent, likers=['user_other'])

    def _expected(self, comment, index, *, likes_count, liked, replies=()):
        return {
            'id': str(comment.id),
            'video_id': str(self.video.id),
            'parent_comment_id': str(comment.parent_comment_id) if comment.parent_comment_id else None,
            'user_clerk_user_id': comment.user_clerk_user_id,
            'username': f'commenter{index}',
            'display_name': f'Commenter {index}',
            'avatar_url': f'https://example.com/{index}.png',
            'text': f'Comment {index}',
            'likes_count': likes_count,
            'liked': liked,
            'replies': list(replies),
            'created_at': comment.created_at.isoformat(),
            'updated_at': comment.updated_at.isoformat(),
        }

    def test_query_count_does_not_grow_with_the_number_of_comments(self):
        parent = self._comment()
        self._comment(parent)
        self._comment()
        with CaptureQueriesContext(connection) as small:
            self.assertEqual(self._get()['count'], 3)

        self._seed_threads(4)
        self._comment(parent)
        with CaptureQueriesContext(connection) as large:
            self.assertEqual(self._get()['count'], 12)

        self.assertEqual(len(large), len(small))

    def test_items_carry_their_author_likes_and_replies(self):
        first = self._comment(likers=[CALLER, 'user_other'])
        reply = self._comment(first, likers=['user_other'])
        second_reply = self._comment(first, likers=[CALLER])
        second = self._comment()

        payload = self._get()

        self.assertEqual(payload['count'], 4)
        self.assertEqual(payload['items'], [
            self._expected(first, 0, likes_count=2, liked=True, replies=[
                self._expected(reply, 1, likes_count=1, liked=False),
                self._expected(second_reply, 2, likes_count=1, liked=True),
            ]),
            self._expected(second, 3, likes_count=0, liked=False),
        ])

    def test_a_commenter_without_a_profile_gets_the_fallback_name(self):
        parent = self._comment(profile=False)
        self._comment(parent, profile=False)

        item = self._get()['items'][0]

        for entry, tail in ((item, '000000'), (item['replies'][0], '000001')):
            self.assertEqual(entry['username'], f'dash_{tail}')
            self.assertEqual(entry['display_name'], f'Dash User {tail}')
            self.assertEqual(entry['avatar_url'], '')

    def test_a_video_without_comments_answers_with_an_empty_list(self):
        payload = self._get()

        self.assertEqual(payload['count'], 0)
        self.assertEqual(payload['items'], [])

    def test_old_schema_fallback_batch_loads_profiles_too(self):
        # Failing the annotated query is what sends the view down the fallback.
        with mock.patch('apps.videos.views.Prefetch', side_effect=Exception('old schema')):
            self._seed_threads(1)
            with CaptureQueriesContext(connection) as small:
                self.assertEqual(self._get()['count'], 2)

            self._seed_threads(4)
            self._comment(profile=False)
            with CaptureQueriesContext(connection) as large:
                items = self._get()['items']

        self.assertEqual(len(large), len(small))
        self.assertEqual(
            [item['username'] for item in items],
            [f'commenter{index}' for index in range(10)] + ['dash_000010'],
        )
