"""
Back up the database and uploaded files into BACKUP_DIR, and delete backups
older than BACKUP_KEEP_DAYS. Run daily (cron / host's scheduled tasks):

    python manage.py backup_site            # database + media
    python manage.py backup_site --no-media # database only

IMPORTANT: a backup on the same server is lost if the server is lost —
copy BACKUP_DIR somewhere else regularly (Google Drive, another computer,
S3-compatible storage).

SQLite is copied with SQLite's own online-backup API (safe while the site
is running). Other databases (PostgreSQL/MySQL) are exported with Django's
dumpdata as compressed JSON — restore with `python manage.py loaddata`.
For PostgreSQL you can additionally use pg_dump.
"""
import gzip
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone


class Command(BaseCommand):
    help = 'Back up the database (and media files) and prune old backups.'

    def add_arguments(self, parser):
        parser.add_argument('--no-media', action='store_true')

    def handle(self, *args, no_media=False, **options):
        backup_dir = Path(settings.BACKUP_DIR)
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')

        db = settings.DATABASES['default']
        if db['ENGINE'].endswith('sqlite3'):
            target = backup_dir / f'db-{stamp}.sqlite3'
            name = str(db['NAME'])
            src = sqlite3.connect(name, uri=name.startswith('file:'))
            dst = sqlite3.connect(str(target))
            with dst:
                src.backup(dst)
            dst.close()
            src.close()
            with open(target, 'rb') as f_in, gzip.open(f'{target}.gz', 'wb') as f_out:
                shutil.copyfileobj(f_in, f_out)
            target.unlink()
            self.stdout.write(f'database -> {target}.gz')
        else:
            target = backup_dir / f'db-{stamp}.json.gz'
            with gzip.open(target, 'wt', encoding='utf-8') as fh:
                call_command('dumpdata', '--natural-foreign', '--natural-primary',
                             '--exclude=contenttypes', '--exclude=auth.permission',
                             '--exclude=sessions', stdout=fh)
            self.stdout.write(f'database ({connection.vendor}) -> {target}')

        media_root = Path(settings.MEDIA_ROOT)
        if not no_media and media_root.exists():
            target = backup_dir / f'media-{stamp}.zip'
            with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as zf:
                for path in media_root.rglob('*'):
                    if path.is_file():
                        zf.write(path, path.relative_to(media_root))
            self.stdout.write(f'media -> {target}')

        cutoff = time.time() - settings.BACKUP_KEEP_DAYS * 86400
        removed = 0
        for path in backup_dir.glob('*'):
            if path.is_file() and path.name.startswith(('db-', 'media-')) and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        self.stdout.write(self.style.SUCCESS(f'Backup done. Removed {removed} old file(s).'))
