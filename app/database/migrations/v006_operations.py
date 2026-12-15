import marketplace
from app.database.connection import db


def apply():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS login_attempts(id INTEGER PRIMARY KEY, account TEXT, ip TEXT, stamp INTEGER);
        CREATE INDEX IF NOT EXISTS login_account ON login_attempts(account,stamp);
        CREATE INDEX IF NOT EXISTS login_ip ON login_attempts(ip,stamp);
        CREATE TABLE IF NOT EXISTS email_checks(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            digest TEXT NOT NULL, expires INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS search_visible ON cars(is_visible, sale_status, price);
        CREATE INDEX IF NOT EXISTS user_cars ON cars(user_id,id);
        CREATE INDEX IF NOT EXISTS photo_car ON car_photos(car_id,id);
        CREATE INDEX IF NOT EXISTS valuation_keys ON comparables(is_active,lower(trim(brand)),lower(trim(model)),year);
        CREATE TABLE IF NOT EXISTS valuation_version(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
        INSERT OR IGNORE INTO valuation_version VALUES(1,0);
        """)
        for event in ("INSERT", "UPDATE", "DELETE"):
            c.execute(f"""CREATE TRIGGER IF NOT EXISTS bump_{event} AFTER {event} ON comparables
                          BEGIN UPDATE valuation_version SET revision=revision+1 WHERE id=1; END""")
        for table, column in [("users", "email_verified"), ("cars", "search_text")]:
            if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                spec = (
                    "INTEGER NOT NULL DEFAULT 0"
                    if table == "users"
                    else "TEXT NOT NULL DEFAULT ''"
                )
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {spec}")
        c.executemany(
            "UPDATE cars SET search_text=? WHERE id=?",
            [
                (marketplace.normalize(" ".join(row[1:])), row[0])
                for row in c.execute("SELECT id,brand,model,trim FROM cars")
            ],
        )
        for op, event in [("add", "INSERT"), ("edit", "UPDATE OF brand,model,trim")]:
            c.execute(f"""CREATE TRIGGER IF NOT EXISTS car_search_{op} AFTER {event} ON cars
                BEGIN UPDATE cars SET search_text='' WHERE id=NEW.id; END""")
