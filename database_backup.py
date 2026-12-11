"""SQLite backup and explicit offline restore for AutoValue."""
import argparse
import os
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('AUTOVALUE_DATA_DIR', str(ROOT))).resolve()
DB = DATA / 'autovalue.db'
BACKUPS = DATA / 'backups'


def validate(connection):
    if connection.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise ValueError('Database integrity check failed')
    names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {'users', 'cars', 'comparables', 'sessions'}.issubset(names):
        raise ValueError('This is not an AutoValue database')


def backup(source=None, label='backup'):
    source = Path(source if source is not None else DB).resolve()
    if not source.is_file():
        raise ValueError('Database file not found')
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / (label + '_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8] + '.db')
    src = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
    dest = sqlite3.connect(target)
    try:
        validate(src)
        src.backup(dest)
        validate(dest)
    finally:
        src.close()
        dest.close()
    return target


def restore(source):
    source = Path(source).resolve()
    if source == DB.resolve():
        raise ValueError('Choose a backup, not the current database')
    if not source.is_file() or not DB.is_file():
        raise ValueError('Backup or current database not found')
    src = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
    try:
        validate(src)
        safety = backup(label='before_restore')
        dest = sqlite3.connect(DB, timeout=2)
        try:
            src.backup(dest)
            validate(dest)
        finally:
            dest.close()
    finally:
        src.close()
    return safety


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='AutoValue database backup and restore')
    parser.add_argument('--restore', type=Path)
    args = parser.parse_args()
    try:
        if args.restore:
            print('Close ALL AutoValue servers and database viewers before restoring.')
            print('Restore from: ' + str(args.restore.resolve()))
            if input('Type RESTORE to replace the current database: ').strip() != 'RESTORE':
                raise SystemExit('Cancelled. Database unchanged.')
            print('Restored. Previous database saved at: ' + str(restore(args.restore)))
        else:
            print('Backup verified and saved at: ' + str(backup()))
    except (ValueError, sqlite3.Error, OSError) as error:
        raise SystemExit('Operation failed: ' + str(error))
