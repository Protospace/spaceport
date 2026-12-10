import logging
import re

from django.conf import settings
from django.utils.crypto import salted_hmac
from rest_framework import throttling
from rest_framework.exceptions import ParseError, UnsupportedMediaType

logger = logging.getLogger(__name__)


class LoggingThrottle(throttling.BaseThrottle):
    def allow_request(self, request, view):
        if request.user.id:
            user = '{} ({})'.format(request.user, request.user.member.id)
        else:
            user = None

        method = request._request.method
        path = request._request.path

        if method == 'OPTIONS':
            return True

        if path.startswith('/lockout/') and path.endswith('/authorize/'):
            pass  # log this one
        elif re.fullmatch(r'/members/\d+/photo/', path):
            return True
        elif path.startswith('/lockout/'):
            return True
        elif path == '/stats/sign/':
            pass  # log this one
        elif path == '/stats/vestaboard/':
            pass  # log this one
        elif path == '/stats/raptorx1/scanner3d/':
            pass  # log this one
        elif path.startswith('/stats/'):
            return True
        elif path.startswith('/todo/tasks/'):
            return True
        elif path == '/sessions/' and user == None:
            return True
        elif path in [
            '/pinball/high_scores/',
            '/pinball/monthly_high_scores/',
            '/protocoin/printer_balance/',
            '/hosting/high_scores/',
            '/hosting/monthly_high_scores/',
            '/signuphelper/high_scores/',
            '/signuphelper/monthly_high_scores/',
            '/stats/ord2/printer3d/',
            '/stats/ord3/printer3d/',
            '/stats/p1s1/printer3d/',
            '/stats/solar_data/',
            '/user/6005/',
            '/storage/available/',
        ]:
            return True

        if request.data:
            if type(request.data) is not dict:
                data = request.data.dict()
            else:
                data = request.data
            for key in ['password', 'password1', 'password2', 'old_password', 'new_password1', 'new_password2']:
                if key in data:
                    data[key] = '[CENSORED]'
            for key in ['image']:
                if key in data:
                    data[key] = '[TRUNCATED]'
        else:
            data = None

        logging.info('%s %s | User: %s | Data: %s', method, path, user, data)
        return True


class IPScopedRateThrottle(throttling.SimpleRateThrottle):
    """Rate-limit by client IP regardless of authentication state."""

    def get_ident(self, request):
        # Nginx overwrites X-Real-IP directly; use it for the actual client address.
        return request.META.get('HTTP_X_REAL_IP') or super().get_ident(request)

    def get_cache_key(self, request, view):
        return self.cache_format % {
            'scope': self.scope,
            'ident': self.get_ident(request),
        }


class IdentifierRateThrottle(throttling.SimpleRateThrottle):
    """Rate-limit a submitted account identifier (username or email), hash before storing."""

    identifier_field = None

    def get_cache_key(self, request, view):
        try:
            value = request.data.get(self.identifier_field)
            identifier = value.strip().casefold()
        except (ParseError, UnsupportedMediaType, AttributeError):
            return None

        hashed_identifier = salted_hmac(
            'apiserver.api.throttles.{}'.format(self.scope),
            identifier,
            secret=settings.SECRET_KEY,
        ).hexdigest()
        return self.cache_format % {
            'scope': self.scope,
            'ident': hashed_identifier,
        }


class LoginIPThrottle(IPScopedRateThrottle):
    scope = 'login_ip'


class LoginIdentifierThrottle(IdentifierRateThrottle):
    scope = 'login_identifier'
    identifier_field = 'username'


class PasswordResetIPThrottle(IPScopedRateThrottle):
    scope = 'password_reset_ip'


class PasswordResetEmailThrottle(IdentifierRateThrottle):
    scope = 'password_reset_email'
    identifier_field = 'email'


class PasswordResetConfirmIPThrottle(IPScopedRateThrottle):
    scope = 'password_reset_confirm_ip'


class PasswordChangeUserThrottle(throttling.UserRateThrottle):
    scope = 'password_change'


class RegistrationIPThrottle(IPScopedRateThrottle):
    scope = 'registration_ip'
