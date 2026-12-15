import uuid
from contextlib import closing
from datetime import UTC, datetime

from app.config import (
    DATA,
    DB,
)
from app.database.connection import db


def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS password_reset_codes(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, salt TEXT NOT NULL, code_hash TEXT NOT NULL, expires_at TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS password_reset_requests(id INTEGER PRIMARY KEY, email_hash TEXT NOT NULL, ip_hash TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS password_reset_requests_email_time ON password_reset_requests(email_hash,created_at);
        CREATE INDEX IF NOT EXISTS password_reset_requests_ip_time ON password_reset_requests(ip_hash,created_at);
        CREATE TABLE IF NOT EXISTS cars(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, brand TEXT NOT NULL, model TEXT NOT NULL, trim TEXT DEFAULT '', year INTEGER NOT NULL, mileage INTEGER NOT NULL, price INTEGER NOT NULL, description TEXT DEFAULT '', accident_free INTEGER NOT NULL DEFAULT 0, original_paint INTEGER NOT NULL DEFAULT 0, inspected INTEGER NOT NULL DEFAULT 0, image TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS comparables(id INTEGER PRIMARY KEY, brand TEXT NOT NULL, model TEXT NOT NULL, trim TEXT DEFAULT '', year INTEGER NOT NULL, mileage INTEGER NOT NULL, price INTEGER NOT NULL, source TEXT NOT NULL, source_url TEXT DEFAULT '', collected_at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)


def migrate_details():
    import sqlite3

    backup = DATA / "backups"
    with closing(sqlite3.connect(DB)) as source:
        columns = {r[1] for r in source.execute("PRAGMA table_info(cars)")}
        if "specs" not in columns or "model_path" not in columns:
            backup.mkdir(exist_ok=True)
            target = backup / (
                "before_details_"
                + datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
                + "_"
                + uuid.uuid4().hex[:8]
                + ".db"
            )
            with closing(sqlite3.connect(target)) as dest:
                source.backup(dest)
                if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("Database backup verification failed")
    with db() as c:
        for column in ("specs", "model_path"):
            if column not in columns:
                c.execute(
                    f"ALTER TABLE cars ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                )
        c.execute(
            "CREATE TABLE IF NOT EXISTS car_photos(id INTEGER PRIMARY KEY, car_id INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE, path TEXT NOT NULL)"
        )


def migrate_admin():
    with db() as c:
        user_columns = {r[1] for r in c.execute("PRAGMA table_info(users)")}
        car_columns = {r[1] for r in c.execute("PRAGMA table_info(cars)")}
    if "is_admin" not in user_columns or "review_status" not in car_columns:
        from database_backup import backup

        backup(DB, label="before_admin")
        with db() as c:
            if "is_admin" not in user_columns:
                c.execute(
                    "ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0 CHECK(is_admin IN (0,1))"
                )
            if "review_status" not in car_columns:
                c.execute(
                    "ALTER TABLE cars ADD COLUMN review_status TEXT NOT NULL DEFAULT 'pending' CHECK(review_status IN ('pending','reviewed'))"
                )


def apply():
    init()
    migrate_details()
    migrate_admin()
