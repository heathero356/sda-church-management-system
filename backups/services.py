"""Making, listing and restoring full backups of the church database.

A backup is one JSON file holding every record (members, giving, attendance, accounts and so on).
Because it holds personal and financial data, backups are kept in the BACKUP_DIR folder, which must
never be pushed to GitHub, and the Administrator is told to keep downloaded copies somewhere safe.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

# Rebuilt automatically by Django after a restore, so never part of a backup
EXCLUDE = ['contenttypes', 'auth.permission', 'sessions', 'admin.logentry']
NAME_RE = re.compile(r'^[a-z\-]+-\d{8}-\d{6}(-\d+)?\.json$')
MAX_UPLOAD = 100 * 1024 * 1024      # 100 MB


class BackupError(Exception):
    """Something the Administrator should be told in plain words."""


def backup_dir():
    path = Path(getattr(settings, 'BACKUP_DIR', Path(settings.BASE_DIR) / 'backups_data'))
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_valid_name(name):
    return bool(NAME_RE.match(name or ''))


def backup_path(name):
    """The file for a backup name, or an error. Only names we made ourselves are accepted."""
    if not is_valid_name(name):
        raise BackupError('That is not a backup file.')
    path = backup_dir() / name
    if not path.is_file():
        raise BackupError('That backup no longer exists.')
    return path


def create_backup(prefix='backup'):
    folder = backup_dir()
    stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
    path = folder / f'{prefix}-{stamp}.json'
    counter = 1
    while path.exists():
        path = folder / f'{prefix}-{stamp}-{counter}.json'
        counter += 1
    call_command('dumpdata', exclude=EXCLUDE, use_natural_foreign_keys=True, indent=1, output=str(path))
    return path


def list_backups():
    rows = []
    for path in backup_dir().glob('*.json'):
        if is_valid_name(path.name):
            info = path.stat()
            rows.append({'name': path.name, 'size': info.st_size,
                         'made': datetime.fromtimestamp(info.st_mtime, timezone.get_current_timezone()),
                         'kind': path.name.split('-')[0]})
    return sorted(rows, key=lambda r: (r['made'], r['name']), reverse=True)


def check_backup_file(path):
    """Make sure the file is a real backup before anything is erased. Returns the number of records."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (ValueError, OSError):
        raise BackupError('The file could not be read. It is not a valid backup.')
    if not isinstance(data, list):
        raise BackupError('The file is not a church-system backup.')
    for item in data:
        if not isinstance(item, dict) or 'model' not in item or 'fields' not in item:
            raise BackupError('The file is not a church-system backup.')
        try:
            apps.get_model(item['model'])
        except (LookupError, ValueError):
            raise BackupError(f'The file contains data this system does not know ("{item["model"]}"). '
                              'It may come from a different system.')
    if not any(item['model'] == 'accounts.user' for item in data):
        raise BackupError('The file has no user accounts, so restoring it would lock everyone out.')
    return len(data)


def _replace_everything(path):
    call_command('flush', interactive=False, verbosity=0)
    call_command('loaddata', str(path), verbosity=0)


def restore_backup(path):
    """Replace ALL current data with the backup. A safety backup is made first and put back if it fails."""
    count = check_backup_file(path)
    safety = create_backup('before-restore')
    try:
        _replace_everything(path)
    except Exception as error:
        try:
            _replace_everything(safety)
        except Exception:       # pragma: no cover
            raise BackupError('The restore failed AND the automatic undo failed. '
                              f'Your data is safe in {safety.name}. Ask your developer to restore it.')
        raise BackupError(f'The restore failed, so nothing was changed ({str(error)[:150]}).')
    return count, safety.name


def human_size(size):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return f'{size:.0f} {unit}' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1024
