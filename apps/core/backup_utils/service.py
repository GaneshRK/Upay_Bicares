"""Database backup helpers for SQLite and PostgreSQL."""
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from django.conf import settings
from django.db import connections
from django.utils import timezone


def backup_directory():
    configured = os.getenv('UPAY_BACKUP_DIR', '').strip()
    path = Path(configured).expanduser() if configured else Path(settings.BASE_DIR) / 'backups'
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path.resolve()


def _timestamp():
    return timezone.localtime().strftime('%Y%m%d_%H%M%S')


def create_database_backup():
    """Create a consistent database backup; returns the resulting Path."""
    alias = 'default'
    connection = connections[alias]
    engine = connection.settings_dict['ENGINE']
    stamp = _timestamp()
    directory = backup_directory()
    if engine.endswith('sqlite3'):
        db_name = connection.settings_dict['NAME']
        if str(db_name) == ':memory:':
            raise RuntimeError('In-memory SQLite databases cannot be backed up to a persistent file.')
        destination = directory / f'upay_sqlite_{stamp}.sqlite3'
        connection.ensure_connection()
        # SQLite's backup API safely captures a consistent snapshot, including WAL content.
        import sqlite3
        target = sqlite3.connect(str(destination))
        try:
            connection.connection.backup(target)
        finally:
            target.close()
        try:
            destination.chmod(0o600)
        except OSError:
            pass
        return destination
    if 'postgresql' in engine:
        cfg = connection.settings_dict
        destination = directory / f'upay_postgresql_{stamp}.dump'
        command = [
            os.getenv('PG_DUMP', 'pg_dump'), '--no-password', '--format=custom', '--no-owner',
            '--host', str(cfg.get('HOST') or 'localhost'), '--port', str(cfg.get('PORT') or '5432'),
            '--username', str(cfg.get('USER') or ''), '--file', str(destination), str(cfg['NAME']),
        ]
        env = os.environ.copy()
        if cfg.get('PASSWORD'):
            env['PGPASSWORD'] = str(cfg['PASSWORD'])
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=1800)
        if result.returncode:
            destination.unlink(missing_ok=True)
            raise RuntimeError((result.stderr or result.stdout or 'pg_dump failed').strip()[:1200])
        try:
            destination.chmod(0o600)
        except OSError:
            pass
        return destination
    raise RuntimeError(f'Unsupported database engine: {engine}')


def restore_database_backup(source):
    """Restore a backup. Caller must enforce explicit confirmation and authorization."""
    source = Path(source).expanduser().resolve()
    if not source.is_file() or source.stat().st_size == 0:
        raise RuntimeError('Backup file does not exist or is empty.')
    directory = backup_directory()
    if source.parent != directory:
        raise RuntimeError('Restore source must be inside the configured UPAY backup directory.')
    connection = connections['default']
    engine = connection.settings_dict['ENGINE']
    if engine.endswith('sqlite3'):
        if source.suffix.lower() not in ('.sqlite3', '.db'):
            raise RuntimeError('Selected file is not a recognized SQLite backup.')
        import sqlite3
        # Validate the source before replacing the live database.
        check = sqlite3.connect(f'file:{source}?mode=ro', uri=True)
        try:
            result = check.execute('PRAGMA integrity_check').fetchone()
            if not result or result[0] != 'ok':
                raise RuntimeError('SQLite backup failed integrity_check.')
        finally:
            check.close()
        db_path = Path(connection.settings_dict['NAME']).resolve()
        if source == db_path:
            raise RuntimeError('The selected backup is the active database file.')
        connection.close()
        temp = db_path.with_suffix(db_path.suffix + '.restore-tmp')
        shutil.copy2(source, temp)
        os.replace(temp, db_path)
        return 'SQLite database restored. Restart the application and verify the data.'
    if 'postgresql' in engine:
        if source.suffix.lower() != '.dump':
            raise RuntimeError('Selected file is not a recognized PostgreSQL custom-format dump.')
        cfg = connection.settings_dict
        command = [
            os.getenv('PG_RESTORE', 'pg_restore'), '--no-password', '--clean', '--if-exists', '--no-owner',
            '--host', str(cfg.get('HOST') or 'localhost'), '--port', str(cfg.get('PORT') or '5432'),
            '--username', str(cfg.get('USER') or ''), '--dbname', str(cfg['NAME']), str(source),
        ]
        env = os.environ.copy()
        if cfg.get('PASSWORD'):
            env['PGPASSWORD'] = str(cfg['PASSWORD'])
        connection.close()
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=3600)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout or 'pg_restore failed').strip()[:1600])
        return 'PostgreSQL database restore completed. Verify the application and data before reopening access.'
    raise RuntimeError(f'Unsupported database engine: {engine}')
