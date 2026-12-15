from app.config import DB
from app.database.connection import db


def apply():
    database = DB
    additions = {
        "users": [
            ("is_active", "INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))")
        ],
        "cars": [
            ("is_visible", "INTEGER NOT NULL DEFAULT 1 CHECK(is_visible IN (0,1))"),
            ("review_note", "TEXT NOT NULL DEFAULT ''"),
            ("hidden_reason", "TEXT NOT NULL DEFAULT ''"),
        ],
        "comparables": [
            ("is_active", "INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))")
        ],
    }
    with db() as c:
        missing = [
            (table, name, kind)
            for table, fields in additions.items()
            for name, kind in fields
            if name not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        ]
    if missing:
        from database_backup import backup

        backup(database, label="before_admin_suite")
    with db() as c:
        for table, name, kind in missing:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        c.executescript("""
            CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL, actor_email TEXT NOT NULL, action TEXT NOT NULL, entity TEXT NOT NULL, entity_id TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(id DESC);
            CREATE TABLE IF NOT EXISTS admin_imports(token TEXT PRIMARY KEY, actor_id INTEGER NOT NULL, rows_json TEXT NOT NULL, expires_at TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0);
        """)
