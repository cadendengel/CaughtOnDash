"""Comments over 2000 characters and descriptions over 5000 are refused with a 400 (FAC-410)."""
import json
from unittest import mock

from django.test import TestCase

from apps.accounts.models import Profile
from apps.videos.models import Video, VideoComment

OWNER = 'user_owner'
COMMENT_DETAIL = 'text must be at most 2000 characters.'
DESCRIPTION_DETAIL = 'description must be at most 5000 characters.'


class CommentLimitTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(owner_clerk_user_id=OWNER, title='Clip')
        self.parent = VideoComment.objects.create(video=self.video, user_clerk_user_id='user_a', text='Parent')

    def post(self, text, **extra):
        return self.client.post(
            f'/api/videos/{self.video.id}/comments/', data=json.dumps({'text': text, **extra}),
            content_type='application/json', HTTP_X_CLERK_USER_ID='user_commenter')

    def count(self):
        return VideoComment.objects.filter(video=self.video).count()

    def test_a_comment_over_the_limit_is_refused_and_not_stored(self):
        response = self.post('a' * 2001)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'detail': COMMENT_DETAIL})
        self.assertEqual(self.count(), 1)

    def test_a_reply_over_the_limit_is_refused_and_not_stored(self):
        response = self.post('a' * 2001, parent_comment_id=str(self.parent.id))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'detail': COMMENT_DETAIL})
        self.assertEqual(self.count(), 1)

    def test_a_comment_of_exactly_the_limit_is_accepted(self):
        response = self.post('a' * 2000)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(VideoComment.objects.exclude(id=self.parent.id).get().text), 2000)

    def test_a_reply_of_exactly_the_limit_is_accepted(self):
        response = self.post('a' * 2000, parent_comment_id=str(self.parent.id))
        self.assertEqual(response.status_code, 201)

    def test_surrounding_whitespace_does_not_count(self):
        response = self.post('  ' + 'a' * 2000 + '\n\n  ')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(VideoComment.objects.exclude(id=self.parent.id).get().text), 2000)

    def test_blank_text_is_still_required(self):
        response = self.post('   ')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'detail': 'text is required.'})


class UploadUrlLimitTests(TestCase):
    def post(self, description):
        body = {'title': 'Clip', 'filename': 'clip.mp4', 'description': description}
        return self.client.post(
            '/api/videos/upload-url/', data=json.dumps(body),
            content_type='application/json', HTTP_X_CLERK_USER_ID='user_newcomer')

    def test_a_long_description_is_refused_before_anything_is_written(self):
        response = self.post('d' * 5001)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'detail': DESCRIPTION_DETAIL})
        self.assertEqual(Video.objects.count(), 0)
        self.assertEqual(Profile.objects.count(), 0)

    def test_a_description_of_exactly_the_limit_is_accepted(self):
        response = self.post('d' * 5000)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(Video.objects.get().description), 5000)

    def test_whitespace_around_the_limit_does_not_count(self):
        response = self.post(' ' + 'd' * 5000 + ' ')
        self.assertEqual(response.status_code, 200)

    def test_a_null_or_missing_description_saves_an_empty_one(self):
        self.assertEqual(self.post(None).status_code, 200)
        body = {'title': 'Clip 2', 'filename': 'clip2.mp4'}
        response = self.client.post(
            '/api/videos/upload-url/', data=json.dumps(body),
            content_type='application/json', HTTP_X_CLERK_USER_ID='user_newcomer')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(Video.objects.values_list('description', flat=True)), {''})


class ManageLimitTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Old', description='old text', visibility='public')

    def patch(self, payload):
        return self.client.patch(
            f'/api/videos/{self.video.id}/manage/', data=json.dumps(payload),
            content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)

    def test_a_long_description_is_refused_and_nothing_from_the_request_is_saved(self):
        with mock.patch('apps.videos.views.relocate_media') as relocate:
            response = self.patch({
                'description': 'd' * 5001, 'title': 'New', 'visibility': 'private', 'tags': ['night']})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'detail': DESCRIPTION_DETAIL})
        relocate.assert_not_called()
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'Old')
        self.assertEqual(self.video.description, 'old text')
        self.assertEqual(self.video.visibility, 'public')
        self.assertEqual(self.video.tags, [])

    def test_a_description_of_exactly_the_limit_is_saved(self):
        response = self.patch({'description': 'd' * 5000})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(len(self.video.description), 5000)

    def test_whitespace_around_the_limit_does_not_count(self):
        response = self.patch({'description': '\n' + 'd' * 5000 + '  '})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(len(self.video.description), 5000)


class OlderOverLimitRowTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Old', description='d' * 6000, visibility='public')
        self.comment = VideoComment.objects.create(
            video=self.video, user_clerk_user_id='user_a', text='c' * 3000)

    def patch(self, payload):
        return self.client.patch(
            f'/api/videos/{self.video.id}/manage/', data=json.dumps(payload),
            content_type='application/json', HTTP_X_CLERK_USER_ID=OWNER)

    def test_the_rows_read_back_unchanged(self):
        response = self.client.get(f'/api/videos/{self.video.id}/', HTTP_X_CLERK_USER_ID=OWNER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['video']['description']), 6000)
        response = self.client.get(f'/api/videos/{self.video.id}/comments/', HTTP_X_CLERK_USER_ID=OWNER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['items'][0]['text']), 3000)

    def test_a_patch_without_a_description_still_succeeds(self):
        response = self.patch({'title': 'Renamed'})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'Renamed')
        self.assertEqual(len(self.video.description), 6000)

    def test_a_null_description_leaves_it_unchanged(self):
        response = self.patch({'description': None})
        self.assertEqual(response.status_code, 200)
        self.video.refresh_from_db()
        self.assertEqual(len(self.video.description), 6000)
