from app.config import DB
from app.database.connection import db


def apply():
    database = DB
    with db() as c:
        columns = {r[1] for r in c.execute("PRAGMA table_info(admin_imports)")}
    if "kind" not in columns:
        from database_backup import backup

        backup(database, label="before_features_3_7")
    with db() as c:
        if "kind" not in columns:
            c.execute(
                "ALTER TABLE admin_imports ADD COLUMN kind TEXT NOT NULL DEFAULT 'comparables'"
            )
        c.execute(
            "CREATE TABLE IF NOT EXISTS favorites(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,car_id INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(user_id,car_id))"
        )
