import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase


class ProductionSettingsGuardTests(SimpleTestCase):
    def import_settings(self, hostname, **environment):
        env = os.environ.copy()
        for name in ('SPACEPORT_ENV', 'DEBUG', 'BINDALL', 'BIND_ALL'):
            env.pop(name, None)
        env.update(environment)

        script = (
            'import socket\n'
            'socket.gethostname = lambda: {!r}\n'
            'import apiserver.settings\n'
        ).format(hostname)
        return subprocess.run(
            [sys.executable, '-c', script],
            cwd=Path(__file__).resolve().parents[3],
            env=env,
            capture_output=True,
            text=True,
        )

    def test_production_mode_rejects_debug(self):
        result = self.import_settings(
            'devbox', SPACEPORT_ENV='production', DEBUG='true',
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('must not be enabled in production', result.stderr)

    def test_production_mode_rejects_both_bind_all_names(self):
        for name in ('BINDALL', 'BIND_ALL'):
            with self.subTest(name=name):
                result = self.import_settings(
                    'devbox', SPACEPORT_ENV='production', **{name: 'true'},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('must not be enabled in production', result.stderr)

    def test_spaceport_hostname_rejects_bind_all_alias(self):
        result = self.import_settings(
            'spaceport', SPACEPORT_ENV='development', BIND_ALL='true',
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('must not be enabled in production', result.stderr)
