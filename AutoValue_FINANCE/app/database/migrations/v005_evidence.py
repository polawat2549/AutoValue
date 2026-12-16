from app.config import DB
from app.database.connection import db
from curated_prices import FIELDS


def apply():
    database = DB
    with db() as c:
        exists = c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='comparable_evidence'"
        ).fetchone()
    if not exists:
        from database_backup import backup

        backup(database, label="before_price_evidence")
    with db() as c:
        columns = ",".join(name + " TEXT NOT NULL DEFAULT ''" for name in FIELDS)
        c.execute(
            "CREATE TABLE IF NOT EXISTS comparable_evidence(comparable_id INTEGER PRIMARY KEY REFERENCES comparables(id) ON DELETE CASCADE,"
            + columns
            + ")"
        )
