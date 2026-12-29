"""The evidence package: what is in it, that it can be checked, who can get it."""

import hashlib
import io
import json
import os
import re
import tracemalloc
import warnings
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.http import StreamingHttpResponse
from django.test import AsyncClient, SimpleTestCase, TestCase, override_settings

from apps.accounts.models import AdminUser
from apps.incidents import export
from apps.incidents.crypto import generate_key
from apps.incidents.models import EvidenceArtifact, EvidenceRecord, IncidentAccessLog, IncidentReport, OtherParty
from apps.videos.models import Video

OWNER, STRANGER, ADMIN = 'user_owner', 'user_stranger', 'user_admin'
SHEET = b'\xff\xd8\xff contact sheet'
PHOTO = b'\x00\x00\x00\x18ftypheic photo bytes'
STORE = {'v/sheet.jpg': SHEET, 'v/photo.heic': PHOTO}


async def _collect(chunks) -> bytes:
    return b''.join([chunk async for chunk in chunks])


def _body(response) -> bytes:
    """The streamed package, read whole (the content is an async iterator)."""
    return async_to_sync(_collect)(response.streaming_content)


def _zip(response) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(_body(response)))


@override_settings(INCIDENT_ENCRYPTION_KEYS=[generate_key()])
@patch('apps.incidents.views.signed_object_url', return_value='https://signed/x')
class ExportTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(owner_clerk_user_id=OWNER, title='I-35 cut-in', status='ready')
        EvidenceRecord.objects.create(
            video=self.video, sha256='a' * 64, original_filename='2026_0926_121621_2947.MOV',
            worker_sha256='a' * 64,
            provenance={'hints': [{'code': 'apple_export', 'message': 'Exported through an iPhone.'}]},
            moments={'available': True, 'possible': [], 'moments': [{
                't_seconds': 26.1, 'score': 1.0, 'reasons': ['sharp sound at 26.1s'],
                'overlay': {'clock': '2026-09-26T12:16:45', 'speed': 80, 'speed_unit': 'mph',
                            'lat': 30.228611, 'lon': -97.619722}}]},
            overlay={'available': True, 'clock': {'start': '2026-09-26T12:16:19'}})
        EvidenceArtifact.objects.create(
            video=self.video, kind='contact_sheet', storage_path='v/sheet.jpg',
            sha256=hashlib.sha256(SHEET).hexdigest())
        EvidenceArtifact.objects.create(
            video=self.video, kind='photo', storage_path='v/photo.heic', original_filename='IMG_3110.HEIC',
            sha256=hashlib.sha256(PHOTO).hexdigest(), metadata={
                'exif': {'taken_at': '2026-09-26T12:19:32-05:00', 'focal_length_35mm': 177,
                         'gps': {'lat': 30.2790167, 'lon': -97.5839472, 'accuracy_m': 2.0, 'heading_deg': 47.2}},
                'text': {'plates': [{'text': 'S39 SCA', 'reads': 11,
                                     'uncertain': [{'index': 3, 'read': 'S', 'could_be': ['5', '8', '9']}]}],
                         'identifiers': [{'kind': 'domain', 'value': 'cotrucks.com', 'may_be_truncated': True}]}})
        report = IncidentReport.objects.create(video=self.video, notes='Truck cut into my lane.')
        OtherParty.objects.create(report=report, insurer='Acme Mutual')

    def _export(self, caller=OWNER, store=STORE, query=''):
        with patch('apps.incidents.views.download_private_bytes', side_effect=lambda path: store[path]):
            return self.client.get(f'/api/videos/{self.video.id}/incident/export/{query}',
                                   HTTP_X_CLERK_USER_ID=caller)

    def test_package_contents_and_checksums(self, _sign):
        response = self._export()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        archive = _zip(response)
        names = set(archive.namelist())
        self.assertIn('report.md', names)
        self.assertIn('evidence.json', names)
        self.assertIn('SHA256SUMS.txt', names)
        self.assertIn(SHEET, [archive.read(n) for n in names])
        self.assertIn(PHOTO, [archive.read(n) for n in names])   # the original, untouched

        # Every file is listed with a sum that matches it, as `sha256sum -c` would check.
        sums = dict(reversed(line.split('  ', 1)) for line in archive.read('SHA256SUMS.txt').decode().splitlines())
        self.assertEqual(set(sums), names - {'SHA256SUMS.txt'})
        for name, digest in sums.items():
            self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest, name)

        self.assertNotIn('https://signed', archive.read('evidence.json').decode())   # expiring URLs left out

    def test_report_reads_like_the_case_summary(self, _sign):
        report = _zip(self._export()).read('report.md').decode()
        self.assertIn('Automated readings', report)
        self.assertIn('| 26.1s | 2026-09-26T12:16:45 | 80 mph | 30.228611N 97.619722W | 1.00 |', report)
        self.assertIn('Exported through an iPhone.', report)
        self.assertIn("`S39 SCA`", report)
        self.assertIn("position 4 read 'S', could be 5/8/9", report)
        self.assertIn('cotrucks.com (may be truncated)', report)
        self.assertIn('177 mm equivalent', report)
        self.assertIn('Insurer: Acme Mutual', report)
        self.assertIn('Truck cut into my lane.', report)

    def test_a_file_that_no_longer_matches_is_left_out_and_said_so(self, _sign):
        response = self._export(store={'v/sheet.jpg': b'\xff\xd8\xff tampered', 'v/photo.heic': PHOTO})
        archive = _zip(response)
        self.assertNotIn(b'\xff\xd8\xff tampered', [archive.read(n) for n in archive.namelist()])
        self.assertIn('## Not included', archive.read('report.md').decode())

    def test_images_are_grouped_by_the_attempt_that_made_them(self, _sign):
        from apps.videos.worker_services import open_analysis_run

        first, second = open_analysis_run(self.video), open_analysis_run(self.video)
        EvidenceArtifact.objects.filter(kind='contact_sheet').update(run=first)
        newer = b'\xff\xd8\xff newer sheet'
        EvidenceArtifact.objects.create(video=self.video, run=second, kind='contact_sheet',
                                        storage_path='v/sheet2.jpg', sha256=hashlib.sha256(newer).hexdigest())

        archive = _zip(self._export(store={**STORE, 'v/sheet2.jpg': newer}))
        folders = {name.rsplit('/', 1)[0] for name in archive.namelist() if name.startswith('images/')}
        self.assertEqual(folders, {f'images/attempt-{first.attempt_number}', f'images/attempt-{second.attempt_number}'})
        self.assertIn(f'`images/attempt-{second.attempt_number}/`', archive.read('report.md').decode())

    def test_only_owner_and_admin_and_every_export_is_logged(self, _sign):
        self.assertEqual(self._export(caller=STRANGER).status_code, 404)
        self.assertEqual(self.client.get(f'/api/videos/{self.video.id}/incident/export/').status_code, 401)
        AdminUser.objects.create(clerk_user_id=ADMIN)
        for caller in (ADMIN, OWNER):
            response = self._export(caller=caller)
            self.assertEqual(response.status_code, 200)
            response.close()   # never read: close the temp file it holds
        log = list(IncidentAccessLog.objects.filter(action='export').order_by('at')
                   .values_list('clerk_user_id', 'as_admin'))
        self.assertEqual(log, [(ADMIN, True), (OWNER, False)])

    def _assert_attachment_headers(self, response, body):
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertRegex(response['Content-Disposition'],
                         r'^attachment; filename="incident-' + re.escape(str(self.video.id)) + r'-\d{8}-\d{6}\.zip"$')
        self.assertEqual(int(response['Content-Length']), len(body))

    def test_the_package_is_a_streamed_attachment(self, _sign):
        response = self._export()
        try:
            self.assertIsInstance(response, StreamingHttpResponse)
            self.assertTrue(response.streaming)
            self.assertTrue(response.is_async)
            self._assert_attachment_headers(response, _body(response))
        finally:
            response.close()

    async def test_export_streams_under_asgi(self, _sign):
        # Headers go on the request: AsyncClient(headers=...) stores them as WSGI
        # names, which Django 5.2's ASGI request handler does not read back.
        client = AsyncClient()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            with patch('apps.incidents.views.download_private_bytes', side_effect=lambda path: STORE[path]):
                response = await client.get(f'/api/videos/{self.video.id}/incident/export/',
                                            headers={'X-Clerk-User-Id': OWNER})
            # Read it as Django's ASGI handler does (async for over the response),
            # inside the block: the 'must consume' warnings fire while reading.
            body = await _collect(response)
        self.assertEqual([str(w.message) for w in caught if 'must consume' in str(w.message)], [])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_async)
        self._assert_attachment_headers(response, body)
        names = set(zipfile.ZipFile(io.BytesIO(body)).namelist())
        self.assertTrue({'report.md', 'evidence.json', 'SHA256SUMS.txt'} <= names)

    def test_a_file_that_cannot_be_fetched_is_left_out_and_said_so(self, _sign):
        response = self._export(store={'v/sheet.jpg': SHEET})   # the photo raises KeyError
        self.assertEqual(response.status_code, 200)
        archive = _zip(response)
        self.assertFalse([n for n in archive.namelist() if n.startswith('photos/')])
        self.assertIn(SHEET, [archive.read(n) for n in archive.namelist()])
        report = archive.read('report.md').decode()
        photo = EvidenceArtifact.objects.get(kind='photo')
        self.assertIn('## Not included', report)
        self.assertIn(f'`photos/photo_{photo.id}.heic`', report.split('## Not included', 1)[1])
        sums = archive.read('SHA256SUMS.txt').decode()
        self.assertNotIn('photos/', sums)


    def test_the_pdf_is_in_the_package_with_its_sum(self, _sign):
        with patch('apps.incidents.report_pdf.build_pdf', return_value=b'%PDF made') as build:
            archive = _zip(self._export())
        self.assertEqual(archive.read('report.pdf'), b'%PDF made')
        self.assertIn(f"{hashlib.sha256(b'%PDF made').hexdigest()}  report.pdf\n",
                      archive.read('SHA256SUMS.txt').decode())
        self.assertNotIn('## Not included', archive.read('report.md').decode())
        self.assertEqual(build.call_args.args[1].include, frozenset())   # nothing ticked

    def test_without_the_pdf_the_package_still_comes_and_says_so(self, _sign):
        with patch('apps.incidents.report_pdf.build_pdf', side_effect=RuntimeError('S39 SCA')), \
                self.assertLogs('apps.incidents.export', 'WARNING') as logs:
            archive = _zip(self._export())
        self.assertNotIn('S39', ''.join(logs.output))
        self.assertNotIn('report.pdf', archive.namelist())
        self.assertNotIn('report.pdf', archive.read('SHA256SUMS.txt').decode())
        left_out = archive.read('report.md').decode().split('## Not included', 1)[1]
        self.assertIn('`report.pdf` -- the printable report could not be made this time', left_out)
        self.assertNotIn('SHA-256', left_out)
        self.assertIn(PHOTO, [archive.read(n) for n in archive.namelist()])

    def test_ticks_reach_the_pdf_and_an_unknown_one_is_refused(self, _sign):
        with patch('apps.incidents.report_pdf.build_pdf', return_value=b'%PDF') as build:
            self._export(query='?include=place,plates').close()
            self.assertEqual(build.call_args.args[1].include, {'place', 'plates'})
            self._export(query='?include=').close()
            self.assertEqual(build.call_args.args[1].include, frozenset())
        logged = IncidentAccessLog.objects.count()
        self.assertEqual(self._export(query='?include=place,notes').status_code, 400)
        self.assertEqual(IncidentAccessLog.objects.count(), logged)
        self.assertEqual(self._export(caller=STRANGER, query='?include=notes').status_code, 404)

    def test_a_picture_that_no_longer_matches_never_reaches_the_pdf(self, _sign):
        seen = []
        with patch('apps.incidents.report_pdf.Stills.take', side_effect=lambda artifact, data: seen.append(data)), \
                patch('apps.incidents.report_pdf.build_pdf', return_value=b'%PDF'):
            self._export(store={'v/sheet.jpg': b'\xff\xd8\xff tampered', 'v/photo.heic': PHOTO}).close()
        self.assertEqual(seen, [PHOTO])


class BuildZipMemoryTests(SimpleTestCase):
    def test_large_files_are_packaged_with_about_one_in_memory(self):
        size = 4 * 1024 * 1024
        blobs = {f'p{i}.jpg': os.urandom(size) for i in range(6)}
        payload = {'artifacts': [
            {'id': i, 'kind': 'photo', 'storage_path': f'p{i}.jpg',
             'sha256': hashlib.sha256(blobs[f'p{i}.jpg']).hexdigest()} for i in range(6)]}
        video = SimpleNamespace(title='t')

        tracemalloc.start()
        try:
            out, missing = export.build_zip(video, payload, blobs.__getitem__)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        try:
            self.assertEqual(missing, [])
            # The whole package is over 24 MB; building it held about one file.
            self.assertLess(peak, 12 * 1024 * 1024)
            self.assertEqual(out.tell(), 0)
            with zipfile.ZipFile(out) as archive:
                for i in range(6):
                    self.assertEqual(archive.read(f'photos/photo_{i}.jpg'), blobs[f'p{i}.jpg'])
                sums = dict(reversed(line.split('  ', 1))
                            for line in archive.read('SHA256SUMS.txt').decode().splitlines())
                self.assertEqual(set(sums), set(archive.namelist()) - {'SHA256SUMS.txt'})
                for name, digest in sums.items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest, name)
        finally:
            out.close()

    def test_the_temp_file_is_closed_when_building_fails(self):
        created = []
        real = export.tempfile.SpooledTemporaryFile

        def spy(*args, **kwargs):
            created.append(real(*args, **kwargs))
            return created[-1]

        payload = {'artifacts': [{'id': 1, 'kind': 'photo', 'storage_path': 'p.jpg'}]}
        with patch('apps.incidents.export.tempfile.SpooledTemporaryFile', side_effect=spy), \
                patch('apps.incidents.export.build_markdown', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                export.build_zip(SimpleNamespace(title='t'), payload, lambda path: b'x')
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].closed)
