from django.core.management.base import BaseCommand, CommandError
from apps.core.backup_utils.service import backup_directory, restore_database_backup
from apps.core.models import AuditLog

class Command(BaseCommand):
    help = 'Restore a database backup. This replaces current database contents.'
    def add_arguments(self, parser):
        parser.add_argument('--file', required=True, help='Backup filename located inside UPAY_BACKUP_DIR/backups.')
        parser.add_argument('--confirm', action='store_true', help='Required confirmation that the live database will be replaced.')
    def handle(self, *args, **options):
        if not options['confirm']:
            raise CommandError('Restore is destructive. Re-run with --confirm after taking a fresh backup.')
        name = options['file']
        if name != __import__('pathlib').Path(name).name:
            raise CommandError('Provide only a backup filename, not a path.')
        source = backup_directory() / name
        try:
            AuditLog.objects.create(actor=None, action='DATABASE_RESTORE_STARTED', entity='DatabaseBackup', entity_id=name, details={'filename': name, 'source': 'management_command'})
            result = restore_database_backup(source)
            self.stdout.write(self.style.SUCCESS(result))
        except Exception as exc:
            raise CommandError(str(exc)) from exc
