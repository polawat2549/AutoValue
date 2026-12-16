import asyncio
from unittest.mock import patch

from test_admin import main, request

from app.database.migrations import STEPS, migrate
from app.modules.auth import account
from app.modules.valuation.service import calculate
from app.services.media_backup import sync_media


def post(path, user=None, **data):
    return asyncio.run(
        request(path, "POST", dict(data, csrf="a" * 64), user=user, return_headers=True)
    )


def test_email_check_and_global_logout():
    from http.cookies import SimpleCookie

    with (
        patch.object(account, "smtp_settings", return_value={}),
        patch.object(account, "send_verification_email") as sender,
    ):
        status, _, headers = post(
            "/register", name="Sample", email="check@example.invalid", password="example-test"
        )
    assert status == 303
    token = SimpleCookie(dict(headers)[b"set-cookie"].decode())["session"].value
    code = sender.call_args.args[1]
    assert post("/account/verify", token, code=code)[0] == 303
    assert "ยืนยันอีเมลแล้ว" in asyncio.run(request("/dashboard", user=token))[1]
    assert post("/account/logout-all", token)[0] == 303
    assert asyncio.run(request("/dashboard", user=token))[0] == 401


def test_throttle():
    for _ in range(5):
        assert post("/login", email="unknown@example.invalid", password="test-123")[0] == 200
    assert post("/login", email="unknown@example.invalid", password="test-123")[0] == 429


def test_migrate_twice():
    migrate()
    migrate()
    with main.db() as c:
        assert c.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == len(STEPS)
        assert not c.execute("PRAGMA foreign_key_check").fetchall()


def test_price_cache_refresh():
    args = ("Honda", "City", 2021, 10000)
    main.estimate(*args)
    hits = calculate.cache_info().hits
    main.estimate(*args)
    assert calculate.cache_info().hits == hits + 1
    with main.db() as c:
        for price in (300000, 320000, 340000):
            c.execute(
                "INSERT INTO comparables(brand,model,year,mileage,price,source) VALUES('Honda','City',2021,10000,?,'demo')",
                (price,),
            )
    assert main.estimate(*args)["median"] == 320000


def test_media_backup():
    for folder in (main.UPLOAD, main.MODELS):
        path = folder / "fixture"
        path.write_bytes(b"sample")
        sync_media()
        copy = main.DATA / "backups" / "media" / folder.name / path.name
        assert copy.read_bytes() == b"sample"
        copy.write_bytes(b"broken")
        sync_media()
        assert copy.read_bytes() == b"sample"


def test_next_page():
    with main.db() as c:
        uid = c.execute(
            "INSERT INTO users(name,email,password_hash) VALUES('a','paging@example.invalid','n/a')"
        ).lastrowid
        c.executemany(
            "INSERT INTO cars(user_id,brand,model,year,mileage,price) VALUES(?,'Test','Page',2020,12000,?)",
            [(uid, 300000 + i) for i in range(101)],
        )
    first = asyncio.run(request("/?q=Page&sort=price_asc", user=None))[1]
    second = asyncio.run(request("/?q=Page&sort=price_asc&p=2", user=None))[1]
    assert "300,100" not in first and "300,100" in second and "p=2" in first
