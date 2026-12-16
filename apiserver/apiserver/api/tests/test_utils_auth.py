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

    def test_discourse_integration_logs_duration_when_skipped(self):
        with patch('apiserver.api.utils_auth.discourse_is_configured', return_value=False):
            with self.assertLogs('apiserver.api.utils_auth', level='INFO') as logs:
                result = utils_auth.test_discourse_integration()

        self.assertFalse(result)
        self.assertTrue(any('integration test duration:' in message for message in logs.output))

    def test_discourse_integration_logs_duration_for_each_operation(self):
        with patch('apiserver.api.utils_auth.discourse_is_configured', return_value=True), \
             patch('apiserver.api.utils_auth.set_discourse_password', return_value=200), \
             patch('apiserver.api.utils_auth.change_discourse_username', return_value=200), \
             patch('apiserver.api.utils_auth.add_discourse_group_members', return_value=200), \
             patch('apiserver.api.utils_auth.remove_discourse_group_members', return_value=200), \
             patch('apiserver.api.utils_auth.delete_discourse_test_user', return_value=200):
            with self.assertLogs('apiserver.api.utils_auth', level='INFO') as logs:
                result = utils_auth.test_discourse_integration()

        self.assertTrue(result)
        for operation in (
            'create user',
            'change password',
            'change username',
            'add to group',
            'remove from group',
            'delete user',
        ):
            self.assertTrue(any(
                'integration operation "{}" duration:'.format(operation) in message
                for message in logs.output
            ))
