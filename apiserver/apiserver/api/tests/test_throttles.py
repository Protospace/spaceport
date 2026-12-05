from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from unittest.mock import patch
from rest_framework.test import APIClient
from types import SimpleNamespace

from apiserver.api.throttles import (
    LoginIPThrottle,
    LoginIdentifierThrottle,
    PasswordChangeUserThrottle,
    PasswordResetConfirmIPThrottle,
    PasswordResetEmailThrottle,
    PasswordResetIPThrottle,
    RegistrationIPThrottle,
)
from apiserver.api.views import (
    MyLoginView,
    PasswordChangeView,
    PasswordResetConfirmView,
    PasswordResetView,
    RegistrationView,
    SpaceportAuthView,
)


TEST_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'auth-throttle-tests',
    },
}


@override_settings(CACHES=TEST_CACHES)
class CredentialThrottleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def make_request(self, path, payload, ip):
        return SimpleNamespace(
            path=path,
            data=payload,
            headers={},
            META={'REMOTE_ADDR': ip},
        )

    def test_login_attempts_are_limited_by_ip(self):
        throttle = LoginIPThrottle()
        for attempt in range(throttle.num_requests):
            self.assertTrue(throttle.allow_request(
                self.make_request('/rest-auth/login/', {'username': str(attempt)}, '192.0.2.10'), None,
            ))
        self.assertFalse(throttle.allow_request(
            self.make_request('/rest-auth/login/', {'username': 'over-limit'}, '192.0.2.10'), None,
        ))
        self.assertTrue(throttle.allow_request(
            self.make_request('/rest-auth/login/', {'username': 'first'}, '192.0.2.11'), None,
        ))

    def test_login_attempts_are_limited_per_identifier_across_ips(self):
        throttle = LoginIdentifierThrottle()
        for attempt in range(throttle.num_requests):
            username = 'Member.Name' if attempt % 2 else 'member.name'
            self.assertTrue(throttle.allow_request(
                self.make_request('/rest-auth/login/', {'username': username}, '192.0.2.{}'.format(attempt + 10)), None,
            ))
        self.assertFalse(throttle.allow_request(
            self.make_request('/rest-auth/login/', {'username': 'MEMBER.NAME'}, '192.0.2.99'), None,
        ))
        self.assertTrue(throttle.allow_request(
            self.make_request('/rest-auth/login/', {'username': 'another.member'}, '192.0.2.10'), None,
        ))
        cache_key = throttle.get_cache_key(
            self.make_request('/rest-auth/login/', {'username': 'member.name'}, '192.0.2.1'), None,
        )
        self.assertNotIn('member.name', cache_key)

    def test_auth_throttle_rates(self):
        self.assertEqual(LoginIPThrottle().rate, '10/min')
        self.assertEqual(LoginIdentifierThrottle().rate, '15/hour')
        self.assertEqual(RegistrationIPThrottle().rate, '15/hour')

    def test_auth_endpoints_have_the_intended_throttles(self):
        for view in (MyLoginView, SpaceportAuthView):
            self.assertIn(LoginIPThrottle, view.throttle_classes)
            self.assertIn(LoginIdentifierThrottle, view.throttle_classes)
            self.assertEqual(len(view.throttle_classes), 3)
        self.assertIn(RegistrationIPThrottle, RegistrationView.throttle_classes)
        self.assertIn(PasswordResetIPThrottle, PasswordResetView.throttle_classes)
        self.assertIn(PasswordResetEmailThrottle, PasswordResetView.throttle_classes)
        self.assertIn(PasswordResetConfirmIPThrottle, PasswordResetConfirmView.throttle_classes)
        self.assertIn(PasswordChangeUserThrottle, PasswordChangeView.throttle_classes)

    def test_login_endpoint_returns_429_after_ip_limit(self):
        with patch.object(LoginIPThrottle, 'rate', '1/min', create=True):
            cache.clear()
            client = APIClient()
            first = client.post('/rest-auth/login/', {}, format='json')
            second = client.post('/rest-auth/login/', {}, format='json')

        self.assertEqual(first.status_code, 400)
        self.assertEqual(second.status_code, 429)
        self.assertIn('non_field_errors', second.data)
        self.assertNotIn('detail', second.data)
        self.assertEqual(second.data['non_field_errors'], ['Too many requests.'])
