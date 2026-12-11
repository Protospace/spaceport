import json
import subprocess
from pathlib import Path


def ensure_role_accounts():
    project_root = Path(__file__).resolve().parents[3]
    apiserver = project_root / 'apiserver'
    fixture = project_root / 'tests' / 'robot' / 'resources' / 'ensure_role_accounts.py'
    command = f"exec(open({str(fixture)!r}, encoding='utf-8').read())"

    result = subprocess.run(
        [str(apiserver / 'env' / 'bin' / 'python'), 'manage.py', 'shell', '--command', command],
        cwd=apiserver,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode:
        raise AssertionError(
            'Could not prepare instructor/director UI test accounts.\n'
            f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}'
        )

    for line in result.stdout.splitlines():
        if line.startswith('ROLE_FIXTURE_JSON='):
            return json.loads(line.removeprefix('ROLE_FIXTURE_JSON='))

    raise AssertionError(f'Role fixture did not return its metadata:\n{result.stdout}')
