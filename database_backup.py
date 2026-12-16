"""SQLite backup and explicit offline restore for AutoValue."""

import argparse
import asyncio
import logging
import os
import re
import shutil
import sqlite3
import uuid
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("AUTOVALUE_DATA_DIR", str(ROOT))).resolve()
DB = DATA / "autovalue.db"
BACKUPS = DATA / "backups"
maintenance = Lock()
logger = logging.getLogger(__name__)


def validate_daily(connection):
    validate(connection)
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Inconsistent backup")


def daily_copy_valid(target):
    if not target.exists():
        return False
    try:
        with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as saved:
            validate_daily(saved)
        return True
    except ValueError:
        pass
    except sqlite3.DatabaseError as error:
        # A busy disk or a locked file is not evidence of corruption.
        if (getattr(error, "sqlite_errorcode", 0) & 0xFF) not in (
            sqlite3.SQLITE_CORRUPT,
            sqlite3.SQLITE_NOTADB,
        ):
            raise
    logger.warning("Invalid daily backup %s, rebuilding before rotation", target.name)
    return False


def daily_backup():
    with maintenance:
        day = datetime.now(timezone(timedelta(hours=7))).strftime("%Y%m%d")
        target = BACKUPS / f"automatic_{day}.db"
        if not daily_copy_valid(target):
            BACKUPS.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(BACKUPS).free < DB.stat().st_size + 256 * 1024**2:
                raise OSError("Insufficient free space for daily backup")
            pending = target.with_suffix("." + uuid.uuid4().hex + ".part")
            try:
                with (
                    closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as src,
                    closing(sqlite3.connect(pending)) as dest,
                ):
                    src.backup(dest)
                    validate_daily(dest)
                pending.replace(target)
            finally:
                pending.unlink(missing_ok=True)
            logger.info("Created %s", target.name)
        automatic = sorted(
            p
            for p in BACKUPS.glob("automatic_*.db")
            if re.fullmatch(r"automatic_[0-9]{8}\.db", p.name) and not p.is_symlink()
        )
        for old in automatic[:-7]:
            old.unlink()
        return target


@asynccontextmanager
async def backup_lifespan(app):
    stop = asyncio.Event()

    from app.core.monitoring import recover, report
    from app.services import views
    from app.services.media_backup import sync_media

    def persist():
        with maintenance:
            views.flush()

    async def run(job, interval, label):
        while not stop.is_set():
            try:
                await asyncio.to_thread(job)
                recover(label)
            except Exception:
                report(label)
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                pass

    jobs = [
        (daily_backup, 3600, "SQLite backup"),
        (sync_media, 3600, "Media backup"),
        (persist, 60, "Views"),
    ]
    tasks = [asyncio.create_task(run(*job)) for job in jobs]
    try:
        yield
    finally:
        stop.set()
        await asyncio.gather(*tasks)
        await asyncio.to_thread(persist)


def validate(connection):
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Database integrity check failed")
    names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"users", "cars", "comparables", "sessions"}.issubset(names):
        raise ValueError("This is not an AutoValue database")


def backup(source=None, label="backup"):
    source = Path(source if source is not None else DB).resolve()
    if not source.is_file():
        raise ValueError("Database file not found")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / (
        label + "_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8] + ".db"
    )
    src = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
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
        raise ValueError("Choose a backup, not the current database")
    if not source.is_file() or not DB.is_file():
        raise ValueError("Backup or current database not found")
    src = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    try:
        validate(src)
        safety = backup(label="before_restore")
        dest = sqlite3.connect(DB, timeout=2)
        try:
            src.backup(dest)
            validate(dest)
        finally:
            dest.close()
    finally:
        src.close()
    return safety


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AutoValue database backup and restore")
    parser.add_argument("--restore", type=Path)
    args = parser.parse_args()
    try:
        if args.restore:
            print("Close ALL AutoValue servers and database viewers before restoring.")
            print("Restore from: " + str(args.restore.resolve()))
            if input("Type RESTORE to replace the current database: ").strip() != "RESTORE":
                raise SystemExit("Cancelled. Database unchanged.")
            print("Restored. Previous database saved at: " + str(restore(args.restore)))
        else:
            print("Backup verified and saved at: " + str(backup()))
    except (ValueError, sqlite3.Error, OSError) as error:
        raise SystemExit("Operation failed: " + str(error))
