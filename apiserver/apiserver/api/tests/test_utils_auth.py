from unittest.mock import patch

from django.test import SimpleTestCase
from requests.exceptions import Timeout

from apiserver.api import utils_auth


class UtilsAuthTimeoutTests(SimpleTestCase):
    def test_set_discourse_password_assumes_success_on_timeout(self):
        data = {
            'username': 'test.user',
            'password': 'password',
            'first_name': 'Test',
            'email': 'test@example.com',
        }
        with patch('apiserver.api.utils_auth.requests.post', side_effect=Timeout('timed out')):
            result = utils_auth.set_discourse_password(data)

        self.assertEqual(result, 200)

    def test_other_discourse_calls_assume_success_on_timeout(self):
        with patch('apiserver.api.utils_auth.requests.post', side_effect=Timeout('timed out')):
            result = utils_auth.add_discourse_group_members('members', ['test.user'])

        self.assertEqual(result, 200)
