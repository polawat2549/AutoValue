from app.config import DB
from app.database.connection import db


def apply():
    database = DB
    fields = {
        "users": {"seller_verified": "INTEGER NOT NULL DEFAULT 0"},
        "cars": {
            "province": "TEXT NOT NULL DEFAULT ''",
            "phone": "TEXT NOT NULL DEFAULT ''",
            "line_id": "TEXT NOT NULL DEFAULT ''",
            "seller_type": "TEXT NOT NULL DEFAULT ''",
            "sale_status": "TEXT NOT NULL DEFAULT 'available'",
            "views": "INTEGER NOT NULL DEFAULT 0",
        },
        "favorites": {"drop_from": "INTEGER"},
    }
    with db() as c:
        missing = []
        for table, columns in fields.items():
            existing = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            missing.extend(
                (table, k, v) for k, v in columns.items() if k not in existing
            )
    if missing:
        from database_backup import backup

        backup(database, label="before_marketplace")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        for table, key, definition in missing:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {key} {definition}")
        c.execute("CREATE INDEX IF NOT EXISTS favorites_car ON favorites(car_id)")
        c.execute("""CREATE TRIGGER IF NOT EXISTS favorite_price_change AFTER UPDATE OF price ON cars
                     WHEN NEW.price != OLD.price BEGIN
                     UPDATE favorites SET drop_from=CASE
                       WHEN NEW.price < OLD.price THEN COALESCE(drop_from, OLD.price)
                       WHEN NEW.price >= drop_from THEN NULL ELSE drop_from END
                     WHERE car_id=NEW.id;
                     END""")
