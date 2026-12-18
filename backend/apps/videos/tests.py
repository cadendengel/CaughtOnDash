import json
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.accounts.models import AdminUser, Profile
from apps.videos.models import Video, VideoLike


class VideoUploadFlowTests(TestCase):
    def setUp(self):
        # View dedupe lives in the cache; keep earlier tests' entries out.
        cache.clear()

    def _create_admin(self, clerk_user_id='admin-user', email='admin@example.com'):
        return AdminUser.objects.create(clerk_user_id=clerk_user_id, email=email)

    def test_upload_url_creates_video_and_returns_upload_endpoint(self):
        response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 42,
                    'tags': ['Road rage', 'near miss', 'Road rage'],
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()

        self.assertEqual(payload['kind'], 'video-upload-url')
        self.assertEqual(payload['upload']['method'], 'POST')
        self.assertEqual(payload['upload']['url'], '/api/videos/upload/')
        self.assertEqual(payload['video']['title'], 'Test clip')
        self.assertEqual(payload['video']['status'], 'pending')
        self.assertEqual(payload['video']['duration_seconds'], 42)
        self.assertEqual(payload['video']['tags'][0]['text'], 'Road rage')
        self.assertEqual(payload['video']['tags'][0]['source'], 'user')
        self.assertEqual(payload['video']['tags'][1]['text'], 'near miss')
        self.assertEqual(Video.objects.count(), 1)

    def test_admin_can_update_existing_video_tags(self):
        self._create_admin('admin-user')
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 42,
                    'tags': ['user tag'],
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        response = self.client.patch(
            f'/api/videos/admin/videos/{video_id}/tags/',
            data=json.dumps(
                {
                    'tags': [
                        {'text': 'user tag', 'source': 'user'},
                        {'text': 'scene analysis', 'source': 'admin'},
                        {'text': 'scene analysis', 'source': 'admin'},
                    ]
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='admin-user',
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual([tag['source'] for tag in payload['video']['tags']], ['user', 'admin'])
        self.assertEqual(payload['video']['tags'][1]['text'], 'scene analysis')

        video = Video.objects.get(id=video_id)
        self.assertEqual(video.tags[0]['source'], 'user')
        self.assertEqual(video.tags[1]['source'], 'admin')

    def test_search_includes_author_and_like_state(self):
        Profile.objects.create(
            clerk_user_id='owner-user',
            email='owner@example.com',
            username='ownername',
            display_name='Owner Name',
        )
        Profile.objects.create(
            clerk_user_id='viewer-user',
            email='viewer@example.com',
            username='viewername',
            display_name='Viewer Name',
        )
        video = Video.objects.create(
            owner_clerk_user_id='owner-user',
            title='Brake Check Near Miss',
            description='demo',
            visibility='public',
            status='ready',
            playback_url='https://example.com/video.mp4',
        )
        VideoLike.objects.create(video=video, user_clerk_user_id='viewer-user')

        response = self.client.get('/api/videos/search/?q=Brake&limit=10', HTTP_X_CLERK_USER_ID='viewer-user')

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['count'], 1)
        item = payload['items'][0]
        self.assertEqual(item['username'], 'ownername')
        self.assertEqual(item['display_name'], 'Owner Name')
        self.assertEqual(item['likes_count'], 1)
        self.assertEqual(item['comments_count'], 0)
        self.assertTrue(item['liked'])

    @patch('apps.videos.views.upload_bytes_to_supabase')
    def test_upload_file_stores_video_to_supabase_and_marks_ready(self, mock_upload_bytes):
        mock_upload_bytes.return_value = 'https://example.supabase.co/storage/v1/object/public/videos/test-video/file.mp4'

        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 99,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        upload_file = SimpleUploadedFile('dashcam.mp4', b'fake-video-bytes', content_type='video/mp4')
        response = self.client.post(
            '/api/videos/upload/',
            data={'video_id': video_id, 'file': upload_file},
            HTTP_X_CLERK_USER_ID='test-user',
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()

        self.assertEqual(payload['kind'], 'video-uploaded')
        self.assertEqual(payload['video']['id'], video_id)
        self.assertEqual(payload['video']['status'], 'ready')
        self.assertEqual(payload['video']['playback_url'], mock_upload_bytes.return_value)
        self.assertTrue(mock_upload_bytes.called)

        video = Video.objects.get(id=video_id)
        self.assertEqual(video.status, 'ready')
        self.assertEqual(video.playback_url, mock_upload_bytes.return_value)
        self.assertEqual(video.duration_seconds, 99)

    def test_view_endpoint_increments_views(self):
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 12,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        response = self.client.post(f'/api/videos/{video_id}/view/')

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['kind'], 'video-view')
        self.assertEqual(payload['video']['id'], video_id)
        self.assertEqual(payload['video']['views'], 1)

        video = Video.objects.get(id=video_id)
        self.assertEqual(video.views, 1)

    def test_comments_endpoint_creates_and_lists_comments(self):
        Profile.objects.create(
            clerk_user_id='comment-user',
            email='comment@example.com',
            username='commenter',
            display_name='Comment User',
        )
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 15,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        post_response = self.client.post(
            f'/api/videos/{video_id}/comments/',
            data=json.dumps(
                {
                    'text': 'Nice catch.',
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='comment-user',
        )

        self.assertEqual(post_response.status_code, 201)
        post_payload = post_response.json()
        self.assertEqual(post_payload['kind'], 'video-comment')
        self.assertEqual(post_payload['comment']['text'], 'Nice catch.')
        self.assertEqual(post_payload['comment']['username'], 'commenter')
        self.assertIsNone(post_payload['comment']['parent_comment_id'])

        reply_response = self.client.post(
            f'/api/videos/{video_id}/comments/',
            data=json.dumps(
                {
                    'parent_comment_id': post_payload['comment']['id'],
                    'text': '@commenter Totally agree.',
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='reply-user',
        )

        self.assertEqual(reply_response.status_code, 201)
        reply_payload = reply_response.json()
        self.assertEqual(reply_payload['comment']['parent_comment_id'], post_payload['comment']['id'])
        self.assertEqual(reply_payload['comment']['text'], '@commenter Totally agree.')

        list_response = self.client.get(f'/api/videos/{video_id}/comments/')
        self.assertEqual(list_response.status_code, 200)
        list_payload = list_response.json()
        self.assertEqual(list_payload['count'], 2)
        self.assertEqual(list_payload['items'][0]['text'], 'Nice catch.')
        self.assertEqual(list_payload['items'][0]['replies'][0]['text'], '@commenter Totally agree.')
        self.assertEqual(list_payload['items'][0]['replies'][0]['parent_comment_id'], post_payload['comment']['id'])

    def test_comment_like_endpoint_toggles_comment_like(self):
        Profile.objects.create(
            clerk_user_id='comment-user',
            email='comment@example.com',
            username='commenter',
            display_name='Comment User',
        )
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 15,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        comment_response = self.client.post(
            f'/api/videos/{video_id}/comments/',
            data=json.dumps(
                {
                    'text': 'Nice catch.',
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='comment-user',
        )
        comment_id = comment_response.json()['comment']['id']

        like_response = self.client.post(
            f'/api/videos/comments/{comment_id}/like/',
            data=json.dumps({}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='liker-user',
        )

        self.assertEqual(like_response.status_code, 200)
        like_payload = like_response.json()
        self.assertEqual(like_payload['kind'], 'video-comment-like')
        self.assertTrue(like_payload['comment']['liked'])
        self.assertEqual(like_payload['comment']['likes_count'], 1)

        unlike_response = self.client.post(
            f'/api/videos/comments/{comment_id}/like/',
            data=json.dumps({}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='liker-user',
        )

        self.assertEqual(unlike_response.status_code, 200)
        unlike_payload = unlike_response.json()
        self.assertFalse(unlike_payload['comment']['liked'])
        self.assertEqual(unlike_payload['comment']['likes_count'], 0)

    def test_like_endpoint_toggles_like(self):
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 15,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        like_response = self.client.post(
            f'/api/videos/{video_id}/like/',
            data=json.dumps({}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='liker-user',
        )

        self.assertEqual(like_response.status_code, 200)
        like_payload = like_response.json()
        self.assertTrue(like_payload['video']['liked'])
        self.assertEqual(like_payload['video']['likes_count'], 1)

        unlike_response = self.client.post(
            f'/api/videos/{video_id}/like/',
            data=json.dumps({}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='liker-user',
        )

        self.assertEqual(unlike_response.status_code, 200)
        unlike_payload = unlike_response.json()
        self.assertFalse(unlike_payload['video']['liked'])
        self.assertEqual(unlike_payload['video']['likes_count'], 0)

    def test_admin_can_delete_comment_and_reply(self):
        self._create_admin('admin-user')
        Profile.objects.create(
            clerk_user_id='comment-user',
            email='comment@example.com',
            username='commenter',
            display_name='Comment User',
        )
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 15,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        comment_response = self.client.post(
            f'/api/videos/{video_id}/comments/',
            data=json.dumps(
                {
                    'text': 'Nice catch.',
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='comment-user',
        )
        comment_id = comment_response.json()['comment']['id']

        reply_response = self.client.post(
            f'/api/videos/{video_id}/comments/',
            data=json.dumps(
                {
                    'parent_comment_id': comment_id,
                    'text': 'Reply text',
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='reply-user',
        )
        reply_id = reply_response.json()['comment']['id']

        delete_reply_response = self.client.delete(
            f'/api/videos/admin/comments/{reply_id}/',
            HTTP_X_CLERK_USER_ID='admin-user',
        )
        self.assertEqual(delete_reply_response.status_code, 200)
        self.assertEqual(Video.objects.get(id=video_id).comments.count(), 1)

        delete_comment_response = self.client.delete(
            f'/api/videos/admin/comments/{comment_id}/',
            HTTP_X_CLERK_USER_ID='admin-user',
        )
        self.assertEqual(delete_comment_response.status_code, 200)
        self.assertEqual(Video.objects.get(id=video_id).comments.count(), 0)

    def test_admin_can_delete_video(self):
        self._create_admin('admin-user')
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 15,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        delete_response = self.client.delete(
            f'/api/videos/admin/videos/{video_id}/',
            HTTP_X_CLERK_USER_ID='admin-user',
        )

        self.assertEqual(delete_response.status_code, 200)
        self.assertFalse(Video.objects.filter(id=video_id).exists())

    def test_non_admin_cannot_delete_video(self):
        create_response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(
                {
                    'title': 'Test clip',
                    'description': 'demo',
                    'original_filename': 'dashcam.mp4',
                    'duration_seconds': 15,
                }
            ),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        video_id = create_response.json()['video']['id']

        delete_response = self.client.delete(
            f'/api/videos/admin/videos/{video_id}/',
            HTTP_X_CLERK_USER_ID='not-admin',
        )

        self.assertEqual(delete_response.status_code, 403)
        self.assertTrue(Video.objects.filter(id=video_id).exists())


class UploadDurationTests(TestCase):
    DETAIL = 'duration_seconds must be a finite number of seconds.'

    def _post(self, **fields):
        # json.dumps writes float('nan') and float('inf') as the bare NaN and
        # Infinity literals, which the server's json.loads accepts.
        return self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(fields),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )

    def test_invalid_duration_answers_400_and_creates_nothing(self):
        invalid = [
            'abc', ' ', [], [1], {}, {'seconds': 1},
            'inf', '-inf', 'nan', 'Infinity', 'NaN',
            float('inf'), float('-inf'), float('nan'),
            3000000000, '3000000000', 2147483648, 10 ** 400,
        ]
        for value in invalid:
            with self.subTest(value=value):
                response = self._post(duration_seconds=value)

                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {'detail': self.DETAIL})
                self.assertEqual(Video.objects.count(), 0)
                self.assertEqual(Profile.objects.count(), 0)

    def test_valid_or_missing_duration_is_stored_in_whole_seconds(self):
        cases = [
            ({}, 0),
            ({'duration_seconds': None}, 0),
            ({'duration_seconds': ''}, 0),
            ({'duration_seconds': 0}, 0),
            ({'duration_seconds': 42}, 42),
            ({'duration_seconds': 42.7}, 42),
            ({'duration_seconds': '42'}, 42),
            ({'duration_seconds': '42.7'}, 42),
            ({'duration_seconds': -5}, 0),
            ({'duration_seconds': '-5'}, 0),
            ({'duration_seconds': True}, 1),
            ({'duration_seconds': False}, 0),
            ({'duration_seconds': 2147483647}, 2147483647),
        ]
        for fields, expected in cases:
            with self.subTest(fields=fields):
                response = self._post(**fields)

                self.assertEqual(response.status_code, 200)
                video = response.json()['video']
                self.assertEqual(video['duration_seconds'], expected)
                self.assertEqual(Video.objects.get(id=video['id']).duration_seconds, expected)

    @override_settings(REQUIRE_CLERK_JWT=True)
    def test_unauthenticated_caller_is_refused_before_the_duration_check(self):
        response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps({'duration_seconds': 'abc'}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(Video.objects.count(), 0)


class VideoTextLengthTests(TestCase):
    # SQLite does not enforce max_length (PostgreSQL does), so these check the
    # saved value's length and not only the status.

    def _upload_url(self, **fields):
        response = self.client.post(
            '/api/videos/upload-url/',
            data=json.dumps(fields),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        self.assertEqual(response.status_code, 200)
        return Video.objects.get(id=response.json()['video']['id'])

    def test_upload_url_shortens_long_title_and_filename(self):
        for key in ('original_filename', 'filename'):
            video = self._upload_url(title='t' * 256, **{key: 'f' * 256})
            self.assertEqual(video.title, 't' * 255)
            self.assertEqual(video.original_filename, 'f' * 255)

    def test_upload_url_keeps_a_255_character_title(self):
        self.assertEqual(self._upload_url(title='t' * 255).title, 't' * 255)

    def test_upload_url_with_no_title_and_a_long_filename(self):
        video = self._upload_url(original_filename='f' * 300)
        self.assertEqual(video.title, 'Untitled dashcam clip')
        self.assertEqual(video.original_filename, 'f' * 255)

    def test_edit_shortens_long_title(self):
        video = self._upload_url(title='Before')
        response = self.client.patch(
            f'/api/videos/{video.id}/manage/',
            data=json.dumps({'title': 't' * 256}),
            content_type='application/json',
            HTTP_X_CLERK_USER_ID='test-user',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['video']['title'], 't' * 255)
        video.refresh_from_db()
        self.assertEqual(video.title, 't' * 255)
