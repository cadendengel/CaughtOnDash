"""Configuration must fail closed.

Before this, DEBUG defaulted to True and SECRET_KEY fell back to a placeholder
committed to this repository. An unset or renamed environment variable on the
host would therefore have downgraded production to a debug server signing
sessions with a publicly known key -- silently, with no error.
"""

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase

from caughtondash.env import (
    INSECURE_SECRET_KEY,
    check_worker_api_token,
    get_allowed_hosts,
    get_bool,
    get_require_clerk_jwt,
    get_secret_key,
)


class GetBoolTests(TestCase):
    def test_unset_uses_the_default(self):
        self.assertFalse(get_bool('DEBUG', default=False, environ={}))
        self.assertTrue(get_bool('DEBUG', default=True, environ={}))

    def test_recognised_truthy_and_falsey_values(self):
        for raw in ('1', 'true', 'TRUE', 'Yes', ' on '):
            with self.subTest(raw=raw):
                self.assertTrue(get_bool('DEBUG', environ={'DEBUG': raw}))
        for raw in ('0', 'false', 'No', 'off', ''):
            with self.subTest(raw=raw):
                self.assertFalse(get_bool('DEBUG', default=True, environ={'DEBUG': raw}))

    def test_typo_raises_instead_of_reading_as_true(self):
        # 'Ture' is truthy under the old `in {...}` check only by accident of
        # not matching; the danger is a value like 'no' being treated as True by
        # a naive bool(). Anything unrecognised must be loud.
        with self.assertRaises(ImproperlyConfigured):
            get_bool('DEBUG', environ={'DEBUG': 'Ture'})


class GetSecretKeyTests(TestCase):
    def test_debug_allows_the_placeholder(self):
        self.assertEqual(get_secret_key(debug=True, environ={}), INSECURE_SECRET_KEY)

    def test_debug_still_prefers_a_real_key(self):
        self.assertEqual(get_secret_key(debug=True, environ={'SECRET_KEY': 'real'}), 'real')

    def test_missing_key_with_debug_off_raises(self):
        with self.assertRaises(ImproperlyConfigured):
            get_secret_key(debug=False, environ={})

    def test_blank_key_with_debug_off_raises(self):
        with self.assertRaises(ImproperlyConfigured):
            get_secret_key(debug=False, environ={'SECRET_KEY': '   '})

    def test_placeholder_key_with_debug_off_raises(self):
        with self.assertRaises(ImproperlyConfigured):
            get_secret_key(debug=False, environ={'SECRET_KEY': INSECURE_SECRET_KEY})

    def test_real_key_with_debug_off_is_accepted(self):
        self.assertEqual(
            get_secret_key(debug=False, environ={'SECRET_KEY': 'a-real-secret'}),
            'a-real-secret',
        )


class GetAllowedHostsTests(TestCase):
    def test_explicit_hosts_are_parsed(self):
        hosts = get_allowed_hosts(
            debug=False, environ={'DJANGO_ALLOWED_HOSTS': 'example.com, api.example.com '})
        self.assertEqual(hosts, ['example.com', 'api.example.com'])

    def test_unset_falls_back_to_loopback_only(self):
        # Not an empty list: a deployment that forgets this variable then fails
        # closed with a 400 rather than serving every Host header.
        hosts = get_allowed_hosts(debug=False, environ={})
        self.assertEqual(hosts, ['localhost', '127.0.0.1', '[::1]'])
        self.assertNotIn('*', hosts)


class GetRequireClerkJwtTests(TestCase):
    """With the flag off, apps/store.py trusts the forgeable X-Clerk-User-Id header."""

    ISSUER = 'https://example.clerk.accounts.dev'

    def test_debug_off_and_flag_unset_with_issuer_defaults_on(self):
        self.assertTrue(get_require_clerk_jwt(
            debug=False, running_tests=False, issuer=self.ISSUER, environ={}))

    def test_debug_off_and_flag_unset_without_issuer_raises(self):
        for issuer in ('', '   '):
            with self.subTest(issuer=issuer):
                with self.assertRaisesMessage(ImproperlyConfigured, 'CLERK_ISSUER'):
                    get_require_clerk_jwt(
                        debug=False, running_tests=False, issuer=issuer, environ={})

    def test_debug_off_and_flag_explicitly_false_raises(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'REQUIRE_CLERK_JWT'):
            get_require_clerk_jwt(
                debug=False, running_tests=False, issuer=self.ISSUER,
                environ={'REQUIRE_CLERK_JWT': 'false'})

    def test_misspelled_flag_raises_even_with_debug_on(self):
        for debug in (False, True):
            with self.subTest(debug=debug):
                with self.assertRaisesMessage(ImproperlyConfigured, "'ture'"):
                    get_require_clerk_jwt(
                        debug=debug, running_tests=False, issuer=self.ISSUER,
                        environ={'REQUIRE_CLERK_JWT': 'ture'})

    def test_debug_on_with_nothing_set_is_off(self):
        self.assertFalse(get_require_clerk_jwt(
            debug=True, running_tests=False, issuer='', environ={}))

    def test_debug_on_with_flag_on_is_on(self):
        self.assertTrue(get_require_clerk_jwt(
            debug=True, running_tests=False, issuer='',
            environ={'REQUIRE_CLERK_JWT': 'on'}))

    def test_test_runner_with_debug_off_and_nothing_set_is_off(self):
        self.assertFalse(get_require_clerk_jwt(
            debug=False, running_tests=True, issuer='', environ={}))


class CheckWorkerApiTokenTests(TestCase):
    def test_debug_off_and_unset_raises(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'WORKER_API_TOKEN'):
            check_worker_api_token(debug=False, running_tests=False, environ={})

    def test_debug_off_and_blank_raises(self):
        for value in ('', '   '):
            with self.subTest(value=value):
                with self.assertRaisesMessage(ImproperlyConfigured, 'WORKER_API_TOKEN'):
                    check_worker_api_token(
                        debug=False, running_tests=False,
                        environ={'WORKER_API_TOKEN': value})

    def test_debug_off_and_set_passes(self):
        check_worker_api_token(
            debug=False, running_tests=False, environ={'WORKER_API_TOKEN': 'abc'})

    def test_debug_on_and_unset_passes(self):
        check_worker_api_token(debug=True, running_tests=False, environ={})

    def test_running_tests_and_unset_passes(self):
        check_worker_api_token(debug=False, running_tests=True, environ={})
