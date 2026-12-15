from app.config import DB
from app.database.connection import db

from . import (
    v001_core,
    v002_admin,
    v003_favorites,
    v004_marketplace,
    v005_evidence,
    v006_operations,
)

STEPS = (
    v001_core,
    v002_admin,
    v003_favorites,
    v004_marketplace,
    v005_evidence,
    v006_operations,
)


def migrate():
    with db() as c:
        existing = {
            r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        applied = (
            {r[0] for r in c.execute("SELECT version FROM schema_migrations")}
            if "schema_migrations" in existing
            else set()
        )
    if applied - set(range(1, len(STEPS) + 1)):
        raise RuntimeError("Database requires a newer application version")
    if len(applied) == len(STEPS):
        return
    if "users" in existing:
        from database_backup import backup

        backup(DB, label="before_upgrade")
    with db() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
    for number, module in enumerate(STEPS, 1):
        if number not in applied:
            module.apply()
            with db() as c:
                c.execute("INSERT INTO schema_migrations(version) VALUES(?)", (number,))
