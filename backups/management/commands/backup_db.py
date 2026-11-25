from django.core.management.base import BaseCommand

from backups import services


class Command(BaseCommand):
    help = 'Save a full backup of the church database (use it from a scheduled task for automatic backups).'

    def add_arguments(self, parser):
        parser.add_argument('--keep', type=int, default=0,
                            help='Delete the oldest automatic backups, keeping only this many (0 = keep all).')

    def handle(self, *args, **options):
        path = services.create_backup('backup')
        self.stdout.write(self.style.SUCCESS(f'Backup saved: {path}'))
        keep = options['keep']
        if keep > 0:
            old = [b for b in services.list_backups() if b['kind'] == 'backup'][keep:]
            for item in old:
                (services.backup_dir() / item['name']).unlink(missing_ok=True)
            if old:
                self.stdout.write(f'Removed {len(old)} old backup(s).')
