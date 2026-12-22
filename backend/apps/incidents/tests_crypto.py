"""What incident encryption refuses: a bad key, and a value no key can read."""

import json

from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from apps.incidents.crypto import decrypt, encrypt, generate_key
from apps.incidents.models import IncidentReport
from apps.videos.models import Video

OWNER = 'user_owner'
KEY = generate_key()
OTHER_KEY = generate_key()
# A key cut short in copying: too few bytes to be a Fernet key.
BAD_KEY = generate_key()[:20]

NOTE = 'Made-up note: a blue hatchback ran the light'
NEW_NOTE = 'Made-up replacement note'
NOT_A_KEY = 'INCIDENT_ENCRYPTION_KEYS contains a value that is not a Fernet key.'
UNREADABLE = 'An incident field could not be decrypted with any configured key.'
REFUSAL = {'detail': 'Incident storage is not configured on this server.'}


class BadKeyTests(SimpleTestCase):
    def test_encrypt_refuses_a_value_that_is_not_a_key(self):
        # A good key in front does not excuse the bad one behind it.
        for keys in ([BAD_KEY], [KEY, BAD_KEY]):
            with self.subTest(keys=len(keys)), override_settings(INCIDENT_ENCRYPTION_KEYS=keys):
                with self.assertRaisesMessage(ImproperlyConfigured, NOT_A_KEY):
                    encrypt(NOTE)


class UnreadableValueTests(SimpleTestCase):
    def test_decrypt_refuses_a_value_whose_key_was_removed(self):
        with override_settings(INCIDENT_ENCRYPTION_KEYS=[KEY]):
            token = encrypt(NOTE)

        with override_settings(INCIDENT_ENCRYPTION_KEYS=[OTHER_KEY]):
            with self.assertRaisesMessage(ImproperlyConfigured, UNREADABLE):
                decrypt(token)

    @override_settings(INCIDENT_ENCRYPTION_KEYS=[KEY])
    def test_decrypt_refuses_an_altered_token(self):
        token = encrypt(NOTE)
        # One character in the middle: still base64, no longer what was signed.
        middle = len(token) // 2
        swapped = 'B' if token[middle] == 'A' else 'A'
        altered = token[:middle] + swapped + token[middle + 1:]

        with self.assertRaisesMessage(ImproperlyConfigured, UNREADABLE):
            decrypt(altered)


@override_settings(INCIDENT_ENCRYPTION_KEYS=[KEY])
class IncidentRefusalTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(
            owner_clerk_user_id=OWNER, title='Clip', status='ready', visibility='public')
        self.url = f'/api/videos/{self.video.id}/incident/'
        self.assertEqual(self._patch(NOTE).status_code, 200)
        self.stored = self._stored_notes()

    def _get(self, url):
        return self.client.get(url, HTTP_X_CLERK_USER_ID=OWNER)

    def _patch(self, notes):
        return self.client.patch(
            self.url, data=json.dumps({'notes': notes}), content_type='application/json',
            HTTP_X_CLERK_USER_ID=OWNER)

    def _stored_notes(self):
        """The column as it sits in the database, without decrypting it."""
        with connection.cursor() as cursor:
            cursor.execute('SELECT notes FROM incidents_incidentreport')
            return [row[0] for row in cursor.fetchall()]

    def test_reading_exporting_and_saving_answer_503_and_change_nothing(self):
        calls = {
            'read': ('read', lambda: self._get(self.url)),
            'export': ('export', lambda: self._get(f'{self.url}export/')),
            'save': ('update', lambda: self._patch(NEW_NOTE)),
        }
        for key_name, key in (('another key', OTHER_KEY), ('a bad key', BAD_KEY)):
            for call_name, (logged_as, call) in calls.items():
                with self.subTest(key=key_name, call=call_name):
                    with override_settings(INCIDENT_ENCRYPTION_KEYS=[key]):
                        # The root logger, so Django's own lines are checked too.
                        with self.assertLogs(level='DEBUG') as logs:
                            response = call()

                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json(), REFUSAL)
                    logged = '\n'.join(logs.output)
                    self.assertIn(f'Incident {logged_as} refused for {self.video.id}', logged)
                    for secret in (NOTE, NEW_NOTE, KEY, OTHER_KEY, BAD_KEY):
                        self.assertNotIn(secret, response.content.decode())
                        self.assertNotIn(secret, logged)
                    self.assertEqual(self._stored_notes(), self.stored)

        # Nothing was lost: with the original key back, the note reads again.
        response = self._get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['report']['notes'], NOTE)
