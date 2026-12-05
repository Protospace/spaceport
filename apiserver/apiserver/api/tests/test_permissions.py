from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.settings import api_settings
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from apiserver import secrets


class RoutePermissionTests(SimpleTestCase):
    # Routes that were public under the old default must now explicitly allow any.
    PREVIOUS_DEFAULT_ALLOW_ANY_ROUTES = [
        ('GET', '/'),
        ('GET', '/door/'),
        ('POST', '/door/permission-card/seen/'),
        ('GET', '/lockout/'),
        ('GET', '/stats/'),
        ('GET', '/stats/extras/'),
        ('GET', '/stats/progress/'),
        ('POST', '/stats/sign/'),
        ('POST', '/stats/vestaboard/'),
        ('POST', '/stats/alarm/'),
        ('POST', '/stats/track/'),
        ('POST', '/stats/autoscan/'),
        ('POST', '/stats/garden/'),
        ('POST', '/stats/permission-device/printer3d/'),
        ('POST', '/stats/permission-device/scanner3d/'),
        ('POST', '/stats/solar_data/'),
        ('GET', '/stats/balloon_data/'),
        ('POST', '/stats/balloon_data/'),
        ('GET', '/charts/membercount/'),
        ('GET', '/charts/signupcount/'),
        ('GET', '/charts/spaceactivity/'),
        ('GET', '/backup/'),
        ('GET', '/oidc/'),
        ('GET', '/protocoin/permission-card/card_vend_balance/'),
        ('GET', '/protocoin/printer_balance/'),
        ('POST', '/protocoin/permission-card/card_vend_request/'),
        ('GET', '/protocoin/transactions/'),
        ('POST', '/protocoin/printer_report/'),
        ('POST', '/protocoin/cups_printer_report/'),
        ('POST', '/pinball/score/'),
        ('GET', '/pinball/permission-card/get_name/'),
        ('GET', '/pinball/high_scores/'),
        ('GET', '/pinball/monthly_high_scores/'),
        ('POST', '/hosting/offer/'),
        ('GET', '/hosting/high_scores/'),
        ('GET', '/hosting/monthly_high_scores/'),
        ('GET', '/signuphelper/high_scores/'),
        ('GET', '/todo/tasks/'),
        ('POST', '/todo/out_of_stock/'),
        ('GET', '/password/reset/confirm/1/1-1/'),
    ]

    # These views explicitly declare AllowAny rather than relying on the default.
    EXPLICIT_ALLOW_ANY_ROUTES = [
        ('POST', '/rest-auth/login/'),
        ('POST', '/spaceport-auth/login/'),
        ('GET', '/rest-auth/logout/'),
        ('POST', '/rest-auth/logout/'),
        ('POST', '/password/reset/'),
        ('POST', '/password/reset/confirm/'),
        ('POST', '/registration/'),
    ]

    def assert_route_uses_allow_any(self, method, path):
        match = resolve(path)
        callback = match.func
        view_class = getattr(callback, 'cls', None)
        self.assertIsNotNone(view_class, '{} {} is not a DRF view'.format(method, path))
        self.assertTrue(issubclass(view_class, APIView))

        view = view_class(**getattr(callback, 'initkwargs', {}))
        actions = getattr(callback, 'actions', {})
        if actions:
            self.assertIn(method.lower(), actions)
            view.action = actions[method.lower()]

        permissions = view.get_permissions()
        self.assertEqual(len(permissions), 1, '{} {}'.format(method, path))
        self.assertIsInstance(permissions[0], AllowAny, '{} {}'.format(method, path))

        request = APIRequestFactory().generic(method, path)
        request.user = AnonymousUser()
        self.assertTrue(permissions[0].has_permission(request, view), '{} {}'.format(method, path))

    def test_default_permission_requires_authentication(self):
        self.assertEqual(api_settings.DEFAULT_PERMISSION_CLASSES, [IsAuthenticated])

    def test_previously_default_public_routes_explicitly_allow_any(self):
        routes = list(self.PREVIOUS_DEFAULT_ALLOW_ANY_ROUTES)
        if secrets.IPN_RANDOM:
            routes.append(('POST', '/ipn/{}/'.format(secrets.IPN_RANDOM)))

        for method, path in routes:
            with self.subTest(method=method, path=path):
                self.assert_route_uses_allow_any(method, path)

    def test_explicit_allow_any_routes_are_covered(self):
        routes = [
            route for route in self.EXPLICIT_ALLOW_ANY_ROUTES
            if not route[1].startswith('/ipn/') or secrets.IPN_RANDOM
        ]
        for method, path in routes:
            with self.subTest(method=method, path=path):
                self.assert_route_uses_allow_any(method, path)

    def test_storage_available_route_explicitly_has_no_permissions(self):
        callback = resolve('/storage/available/').func
        view = callback.cls(**callback.initkwargs)
        view.action = callback.actions['get']
        self.assertEqual(view.get_permissions(), [])
