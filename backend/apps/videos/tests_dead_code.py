"""The comments GET behaviour left after the old-schema fallback was removed (FAC-181)."""
from unittest import mock

from django.test import TestCase

from apps.videos.models import Video, VideoComment, VideoCommentLike

CALLER = 'user_caller'


class CommentGetTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(owner_clerk_user_id='user_owner', title='Clip')
        self.comment = VideoComment.objects.create(
            video=self.video, user_clerk_user_id='user_commenter', text='First')

    def _get(self):
        return self.client.get(f'/api/videos/{self.video.id}/comments/', HTTP_X_CLERK_USER_ID=CALLER)

    def test_a_reply_and_a_like_come_back_threaded(self):
        reply = VideoComment.objects.create(
            video=self.video, parent_comment=self.comment, user_clerk_user_id='user_replier', text='Reply')
        VideoCommentLike.objects.create(comment=self.comment, user_clerk_user_id=CALLER)

        response = self._get()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['count'], 2)
        item = payload['items'][0]
        self.assertEqual([entry['id'] for entry in item['replies']], [str(reply.id)])
        self.assertEqual(item['likes_count'], 1)
        self.assertIs(item['liked'], True)

    def test_a_comment_without_likes_or_replies_gets_empty_defaults(self):
        response = self._get()

        self.assertEqual(response.status_code, 200)
        item = response.json()['items'][0]
        self.assertEqual(item['likes_count'], 0)
        self.assertIs(item['liked'], False)
        self.assertEqual(item['replies'], [])
        self.assertIsNone(item['parent_comment_id'])

    def test_a_comment_error_is_not_hidden_behind_a_flat_list(self):
        # Prefetch fails the query itself, _serialize_comment the work on its rows.
        for name in ('Prefetch', '_serialize_comment'):
            with self.subTest(name), mock.patch(f'apps.videos.views.{name}', side_effect=RuntimeError('boom')):
                with self.assertRaisesMessage(RuntimeError, 'boom'):
                    self._get()
