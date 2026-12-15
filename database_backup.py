"""Pre-migration snapshots of the disposable demo database."""

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from app.config import DATA, DB

BACKUPS = DATA / "backups"


def validate(connection):
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Database integrity check failed")
    names = {
        r[0]
        for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if not {"users", "cars", "comparables", "sessions"}.issubset(names):
        raise ValueError("This is not an AutoValue database")


def backup(source=None, label="backup"):
    source = Path(source if source is not None else DB).resolve()
    if not source.is_file():
        raise ValueError("Database file not found")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / (
        label
        + "_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + "_"
        + uuid.uuid4().hex[:8]
        + ".db"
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
