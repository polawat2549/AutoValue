"""Upgrade a populated pre-version database without touching live data."""

import sqlite3
from contextlib import closing


def test_upgrade(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOVALUE_DATA_DIR", str(tmp_path))
    from app.database.connection import db
    from app.database.migrations import v001_core

    v001_core.init()
    with db() as c:
        c.execute(
            "INSERT INTO users(name,email,password_hash) VALUES('test','fixture@example.invalid','fixture')"
        )
        c.execute(
            "INSERT INTO cars(user_id,brand,model,year,mileage,price) VALUES(1,'Toyota','Yaris',2021,40000,300000)"
        )
    import main

    assert main.DB.parent == tmp_path.resolve()
    with db() as c:
        assert c.execute("SELECT search_text FROM cars").fetchone()[0] == "toyotayaris"
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    snapshot = next((tmp_path / "backups").glob("before_upgrade_*.db"))
    with closing(sqlite3.connect(snapshot)) as c:
        assert c.execute("SELECT model FROM cars").fetchone()[0] == "Yaris"
        assert "email_verified" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}
