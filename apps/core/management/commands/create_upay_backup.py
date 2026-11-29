from django.core.management.base import BaseCommand, CommandError
from apps.core.backup_utils.service import create_database_backup
from apps.core.models import AuditLog

class Command(BaseCommand):
    help = 'Create a consistent SQLite or PostgreSQL database backup.'
    def handle(self, *args, **options):
        try:
            path = create_database_backup()
            AuditLog.objects.create(actor=None, action='DATABASE_BACKUP_CREATED', entity='DatabaseBackup', entity_id=path.name, details={'filename': path.name, 'size_bytes': path.stat().st_size, 'source': 'management_command'})
        except Exception as exc:
            AuditLog.objects.create(actor=None, action='DATABASE_BACKUP_FAILED', entity='DatabaseBackup', details={'error': str(exc)[:1000], 'source': 'management_command'})
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f'Backup created: {path.name} ({path.stat().st_size} bytes)'))
