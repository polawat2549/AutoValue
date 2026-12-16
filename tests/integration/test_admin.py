import asyncio
import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

# Import the application only with isolated test data, never the real database.
folder = tempfile.TemporaryDirectory()
os.environ["AUTOVALUE_DATA_DIR"] = folder.name
os.environ.pop("SMTP_HOST", None)
import main
from app.modules.auth import router as auth


async def request(
    path,
    method="GET",
    data=None,
    user="admin",
    csrf=True,
    raw=None,
    content_type="application/x-www-form-urlencoded",
    extra_cookies="",
    return_headers=False,
):
    payload = raw if raw is not None else urlencode(data or {}).encode()
    cookies = ("session=" + user + "; " if user else "") + ("csrf=" + "a" * 64 if csrf else "")
    if extra_cookies:
        cookies += "; " + extra_cookies
    headers = [
        (b"host", b"localhost"),
        (b"cookie", cookies.encode()),
        (b"content-type", content_type.encode()),
    ]
    parsed = urlsplit(path)
    scope = dict(
        type="http",
        asgi={"version": "3.0"},
        http_version="1.1",
        method=method,
        scheme="http",
        path=parsed.path,
        raw_path=parsed.path.encode(),
        query_string=parsed.query.encode(),
        headers=headers,
        client=("127.0.0.1", 1),
        server=("localhost", 80),
        root_path="",
    )
    messages = []
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return dict(type="http.request", body=payload, more_body=False)
        return dict(type="http.disconnect")

    async def send(message):
        messages.append(message)

    await main.app(scope, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    body = b"".join(
        m.get("body", b"") for m in messages if m["type"] == "http.response.body"
    ).decode(errors="replace")
    if return_headers:
        return (
            status,
            body,
            next(m["headers"] for m in messages if m["type"] == "http.response.start"),
        )
    return status, body


class AdminTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with main.db() as c:
            for name, role in [("admin", 1), ("member", 0)]:
                c.execute(
                    "INSERT INTO users(name,email,password_hash,is_admin) VALUES(?,?,?,?)",
                    (name, name + "@example.invalid", main.password_hash("example-password"), role),
                )
                uid = c.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()[0]
                c.execute(
                    "INSERT INTO sessions VALUES(?,?,?)",
                    (
                        hashlib.sha256(name.encode()).hexdigest(),
                        uid,
                        (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                    ),
                )
            c.execute(
                "INSERT INTO cars(user_id,brand,model,year,mileage,price) VALUES(2,'Toyota','Test',2021,50000,300000)"
            )

    def call(self, *args, **kwargs):
        return asyncio.run(request(*args, **kwargs))

    def test_permissions(self):
        self.assertEqual(self.call("/admin", user=None)[0], 401)
        self.assertEqual(self.call("/admin", user="member")[0], 403)
        self.assertEqual(self.call("/admin")[0], 200)
        self.assertEqual(self.call("/admin/cars/1/edit", user="member")[0], 403)

    def test_review_requires_admin_and_csrf(self):
        data = dict(csrf="a" * 64, status="reviewed")
        self.assertEqual(self.call("/admin/cars/1/review", "POST", data, user="member")[0], 403)
        self.assertEqual(self.call("/admin/cars/1/review", "POST", data, csrf=False)[0], 403)
        self.assertEqual(self.call("/admin/cars/1/review", "POST", data)[0], 303)
        with main.db() as c:
            row = c.execute("SELECT review_status,inspected FROM cars WHERE id=1").fetchone()
            self.assertEqual(tuple(row), ("reviewed", 0))

    def test_edit_preserves_owner_and_resets_review(self):
        data = dict(
            csrf="a" * 64,
            car_id=1,
            brand="Honda",
            model="Updated",
            trim="",
            year=2022,
            mileage=40000,
            price=350000,
            description="Updated",
        )
        self.assertEqual(self.call("/admin/cars/save", "POST", data, user="member")[0], 403)
        self.assertEqual(self.call("/admin/cars/save", "POST", data)[0], 303)
        with main.db() as c:
            row = c.execute("SELECT user_id,brand,review_status FROM cars WHERE id=1").fetchone()
            self.assertEqual(tuple(row), (2, "Honda", "pending"))
        data["price"] = 0
        status, body = self.call("/admin/cars/save", "POST", data)
        self.assertEqual(status, 200)
        self.assertIn("กรุณาตรวจข้อมูลรถ", body)
        with main.db() as c:
            self.assertEqual(c.execute("SELECT price FROM cars WHERE id=1").fetchone()[0], 350000)

    def test_registration_cannot_grant_admin(self):
        data = dict(
            csrf="a" * 64,
            name="New",
            email="new@example.invalid",
            password="example-password",
            is_admin=1,
        )
        self.assertEqual(self.call("/register", "POST", data, user=None)[0], 303)
        with main.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT is_admin FROM users WHERE email='new@example.invalid'"
                ).fetchone()[0],
                0,
            )

    def test_password_reset_sends_otp_and_revokes_sessions(self):
        email = "reset@example.invalid"
        with main.db() as c:
            c.execute(
                "INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                ("Reset", email, main.password_hash("old-password")),
            )
            user_id = c.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]
            c.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (
                    hashlib.sha256(b"reset-session").hexdigest(),
                    user_id,
                    (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                ),
            )
        with (
            patch.object(
                auth,
                "smtp_settings",
                return_value={
                    "host": "smtp.example.invalid",
                    "port": 587,
                    "sender": "noreply@example.invalid",
                    "username": "",
                    "password": "",
                    "use_ssl": False,
                },
            ),
            patch.object(auth, "send_password_reset_email") as send,
        ):
            status, body = self.call(
                "/forgot-password", "POST", dict(csrf="a" * 64, email=email), user=None
            )
            self.assertEqual(status, 200)
            self.assertIn("หากอีเมลนี้มีบัญชี", body)
            send.assert_called_once()
            code = send.call_args.args[1]
        self.assertRegex(code, r"^[0-9]{6}$")
        wrong_code = "000000" if code != "000000" else "000001"
        status, body = self.call(
            "/reset-password",
            "POST",
            dict(csrf="a" * 64, email=email, otp=wrong_code, new_password="new-password"),
            user=None,
        )
        self.assertEqual(status, 200)
        self.assertIn("OTP ไม่ถูกต้อง", body)
        status, body, headers = self.call(
            "/reset-password",
            "POST",
            dict(csrf="a" * 64, email=email, otp=code, new_password="new-password"),
            user=None,
            return_headers=True,
        )
        self.assertEqual(status, 303)
        self.assertEqual(dict(headers)[b"location"], b"/login?reset=1")
        with main.db() as c:
            user = c.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM sessions WHERE user_id=?", (user_id,)).fetchone()[
                    0
                ],
                0,
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM password_reset_codes WHERE user_id=?", (user_id,)
                ).fetchone()[0],
                0,
            )
        self.assertTrue(main.verify_password("new-password", user["password_hash"]))

    def test_password_reset_does_not_disclose_unknown_email(self):
        with (
            patch.object(
                auth,
                "smtp_settings",
                return_value={
                    "host": "smtp.example.invalid",
                    "port": 587,
                    "sender": "noreply@example.invalid",
                    "username": "",
                    "password": "",
                    "use_ssl": False,
                },
            ),
            patch.object(auth, "send_password_reset_email") as send,
        ):
            status, body = self.call(
                "/forgot-password",
                "POST",
                dict(csrf="a" * 64, email="unknown@example.invalid"),
                user=None,
            )
        self.assertEqual(status, 200)
        self.assertIn("หากอีเมลนี้มีบัญชี", body)
        send.assert_not_called()

    @classmethod
    def tearDownClass(cls):
        folder.cleanup()


if __name__ == "__main__":
    unittest.main()
