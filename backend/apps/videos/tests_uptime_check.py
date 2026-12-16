""".github/scripts/uptime-check.sh, the check the Uptime workflow runs.

Every test points the script at a server on this machine, never production.
"""

import os
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = '.github/scripts/uptime-check.sh'


def _find_bash():
    bash = shutil.which('bash')
    if not bash or os.name != 'nt':
        return bash
    # On Windows `bash` can be WSL's, which cannot reach a server on this side.
    system = subprocess.run([bash, '-c', 'uname -s'], capture_output=True, text=True, errors='replace').stdout
    return bash if system.startswith(('MINGW', 'MSYS', 'CYGWIN')) else None


BASH = _find_bash()


@skipUnless(BASH, 'needs bash')
class UptimeCheckScriptTests(SimpleTestCase):
    def run_script(self, *args):
        env = dict(
            os.environ,
            UPTIME_ATTEMPTS='3',
            UPTIME_RETRY_DELAY='0',
            UPTIME_MAX_TIME='5',
            NO_PROXY='127.0.0.1',
        )
        return subprocess.run(
            [BASH, SCRIPT, *args],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=60,
        )

    def serve(self, *responses):
        """Answer GETs with these (status, body) pairs, repeating the last."""
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = responses[min(len(requests), len(responses) - 1)]
                requests.append(self.path)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}/api/health/', requests

    def test_200_passes_on_the_first_attempt(self):
        url, requests = self.serve((200, '{"status": "ok"}'))

        result = self.run_script(url)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'ok    200 {"status": "ok"}\n')
        self.assertEqual(len(requests), 1)

    def test_503_fails_after_every_attempt_and_prints_the_body(self):
        url, requests = self.serve((503, '{"status": "error"}'))

        result = self.run_script(url)

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], 'FAIL  503 {"status": "error"}')
        self.assertEqual(len(requests), 3)

    def test_recovery_after_a_503_passes(self):
        url, requests = self.serve((503, 'starting'), (200, '{"status": "ok"}'))

        result = self.run_script(url)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], 'ok    200 {"status": "ok"}')
        self.assertEqual(len(requests), 2)

    def test_no_response_fails_as_000(self):
        with socket.socket() as unused:
            unused.bind(('127.0.0.1', 0))
            port = unused.getsockname()[1]

        result = self.run_script(f'http://127.0.0.1:{port}/api/health/')

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1].rstrip(), 'FAIL  000')

    def test_a_missing_url_is_refused(self):
        result = self.run_script()

        self.assertEqual(result.returncode, 2)
        self.assertIn('usage:', result.stderr)
        self.assertEqual(result.stdout, '')
