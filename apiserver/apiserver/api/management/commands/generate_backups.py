from django.core.management.base import BaseCommand, CommandError
from django.utils.timezone import now
from django.core.cache import cache
from django.db import transaction

from apiserver import secrets, settings
from apiserver.api import models

from uuid import uuid4
import os
import shutil
import subprocess
import time

backup_id_string = lambda x: '{}\t{}\t{}'.format(
    str(now()), x['name'], x['backup_id'],
)

class Command(BaseCommand):
    help = 'Generate backups.'

    @transaction.atomic
    def generate_backups(self):
        backup_users = list(secrets.BACKUP_TOKENS.values())
        for user in backup_users:
            if not user.get('pub_key'):
                raise CommandError(
                    'Backup user {} is missing a required pub_key.'.format(user['name'])
                )

        age_path = shutil.which('age')
        if not age_path:
            raise CommandError(
                'age is required to encrypt backups. Install age on this server.'
            )

        count = 0
        for user in backup_users:
            models.MetaInfo.objects.update_or_create(
                id=0,
                defaults=dict(backup_id=backup_id_string(user)),
            )
            with open(os.path.join(settings.DATA_FOLDER, 'backup_user.txt'), 'w') as f:
                f.write(user['name'] + '\n')
            with open(os.path.join(settings.DATA_FOLDER, 'static/123e4567-e89b-12d3-a456-426655440000.jpg'), 'w') as f:
                f.write(backup_id_string(user) + '\n')

            if user['name'] == 'null':  # reset the canaries for data-at-rest
                continue

            file_name = 'spaceport-backup-{}.tar.gz.age'.format(
                str(now().date()),
            )
            pub_key = user['pub_key']

            path_name = str(uuid4())
            backup_dir = os.path.join(settings.BACKUP_FOLDER, path_name)
            full_name = os.path.join(backup_dir, file_name)

            mkdir_command = [
                'mkdir',
                backup_dir,
            ]

            tar_command = [
                'tar',
                '-czf',
                '-',
                '--directory',
                settings.API_FOLDER,
                'data/',
            ]

            subprocess.run(mkdir_command, check=True)
            os.chmod(backup_dir, 0o700)
            tar_process = subprocess.Popen(
                tar_command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            try:
                age_process = subprocess.Popen(
                    [age_path, '-r', pub_key, '-o', full_name],
                    stdin=tar_process.stdout,
                    stderr=subprocess.PIPE,
                )
            except Exception:
                tar_process.stdout.close()
                tar_process.wait()
                raise
            tar_process.stdout.close()
            _, age_stderr = age_process.communicate()
            age_returncode = age_process.returncode
            tar_returncode = tar_process.wait()
            if age_returncode:
                error_message = age_stderr.decode('utf-8', 'replace').strip()
                raise CommandError(
                    'age failed to encrypt backup for {} (exit status {}): {}. '
                    'Check the configured pub_key.'.format(
                        user['name'], age_returncode,
                        error_message or 'unknown age error',
                    )
                )
            if tar_returncode:
                raise CommandError(
                    'tar failed to create backup for {} (exit status {}).'.format(
                        user['name'], tar_returncode,
                    )
                )

            cache.set(user['cache_key'], path_name + '/' + file_name)

            self.stdout.write('Wrote backup for: ' + user['name'])
            count += 1

        return count

    def handle(self, *args, **options):
        self.stdout.write('{} - Generating backups'.format(str(now())))
        start = time.time()

        count = self.generate_backups()
        self.stdout.write('Generated {} backups'.format(count))

        self.stdout.write('Completed backups in {} s'.format(
            str(time.time() - start)[:4]
        ))
