import asyncio
import hashlib
import json
import re
import unittest
from datetime import datetime, timedelta, timezone

from test_admin import folder, main, request

from admin_extra import validate_comparable


class AdminSuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with main.db() as c:
            for name, role in [("admin", 1), ("member", 0), ("other", 0)]:
                c.execute(
                    "INSERT INTO users(name,email,password_hash,is_admin) VALUES(?,?,?,?)",
                    (name, name + "@example.invalid", main.password_hash("example-password"), role),
                )
                uid = c.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()[0]
                cls.session(c, name, uid)
            c.execute(
                "INSERT INTO cars(user_id,brand,model,year,mileage,price) VALUES(2,'Toyota','VisibleTest',2021,50000,300000)"
            )
            c.execute(
                "INSERT INTO comparables(brand,model,trim,year,mileage,price,source,source_url) VALUES('Toyota','Sample','',2021,50000,300000,'demo','')"
            )

    @staticmethod
    def session(c, name, uid):
        c.execute(
            "INSERT OR REPLACE INTO sessions VALUES(?,?,?)",
            (
                hashlib.sha256(name.encode()).hexdigest(),
                uid,
                (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            ),
        )

    def call(self, *args, **kwargs):
        return asyncio.run(request(*args, **kwargs))

    def test_01_sections_require_admin(self):
        for route in [
            "/admin/users",
            "/admin/users/2",
            "/admin/comparables",
            "/admin/audit",
            "/admin/backups",
            "/admin/cars/1/moderate",
        ]:
            self.assertEqual(self.call(route, user="member")[0], 403, route)
            self.assertEqual(self.call(route, user=None)[0], 401, route)
            self.assertEqual(self.call(route)[0], 200, route)

    def test_02_hide_and_restore_public_listing(self):
        data = dict(
            csrf="a" * 64,
            status="reviewed",
            note="Internal note",
            visibility="hidden",
            reason="Incorrect price",
        )
        self.assertEqual(self.call("/admin/cars/1/moderate", "POST", data, user="member")[0], 403)
        self.assertEqual(self.call("/admin/cars/1/moderate", "POST", data, csrf=False)[0], 403)
        self.assertEqual(
            self.call("/admin/cars/1/moderate", "POST", {**data, "reason": ""})[0], 400
        )
        self.assertEqual(self.call("/admin/cars/1/moderate", "POST", data)[0], 303)
        self.assertNotIn("VisibleTest", self.call("/", user=None)[1])
        self.assertEqual(self.call("/cars/1", user=None)[0], 404)
        self.assertEqual(self.call("/cars/1", user="member")[0], 200)
        self.assertEqual(self.call("/cars/1")[0], 200)
        self.assertEqual(self.call("/admin?status=hidden")[0], 200)
        self.call("/admin/cars/1/moderate", "POST", {**data, "visibility": "visible"})
        self.assertIn("VisibleTest", self.call("/", user=None)[1])

    def test_03_member_changes_and_session_revocation(self):
        data = dict(csrf="a" * 64, kind="active", value=0, confirmation="member@example.invalid")
        self.assertEqual(self.call("/admin/users/2/change", "POST", data, user="member")[0], 403)
        self.assertEqual(
            self.call("/admin/users/2/change", "POST", {**data, "confirmation": "wrong"})[0], 400
        )
        self.assertEqual(self.call("/admin/users/2/change", "POST", data)[0], 303)
        self.assertEqual(self.call("/dashboard", user="member")[0], 401)
        self.assertNotIn("VisibleTest", self.call("/", user=None)[1])
        self.assertEqual(self.call("/cars/1", user=None)[0], 404)
        self.assertEqual(
            self.call(
                "/admin/users/1/change", "POST", {**data, "confirmation": "admin@example.invalid"}
            )[0],
            400,
        )
        self.call("/admin/users/2/change", "POST", {**data, "value": 1})
        with main.db() as c:
            self.session(c, "member", 2)
        self.assertEqual(self.call("/dashboard", user="member")[0], 200)
        grant = dict(csrf="a" * 64, kind="role", value=1, confirmation="other@example.invalid")
        self.assertEqual(self.call("/admin/users/3/change", "POST", grant)[0], 303)
        with main.db() as c:
            self.session(c, "other", 3)
        self.assertEqual(self.call("/admin", user="other")[0], 200)
        self.call("/admin/users/3/change", "POST", {**grant, "value": 0})
        self.assertEqual(self.call("/admin", user="other")[0], 401)

    def test_04_csv_preview_confirm_duplicates_and_replay(self):
        text = "brand,model,trim,year,mileage,price,source,source_url\nToyota,NewCSV,,2021,50000,400000,Licensed,https://example.invalid/car/1\nToyota,NewCSV,,2021,50000,400000,Licensed,https://example.invalid/car/1\nToyota,Bad,,2021,50000,-1,Licensed,\n"
        boundary = "AutovalueTestBoundary"
        raw = (
            "".join(
                "--"
                + boundary
                + '\r\nContent-Disposition: form-data; name="'
                + key
                + '"\r\n\r\n'
                + value
                + "\r\n"
                for key, value in [("csrf", "a" * 64), ("authorized", "yes")]
            )
            + "--"
            + boundary
            + '\r\nContent-Disposition: form-data; name="file"; filename="test.csv"\r\nContent-Type: text/csv\r\n\r\n'
            + text
            + "\r\n--"
            + boundary
            + "--\r\n"
        ).encode()
        status, body = self.call(
            "/admin/comparables/preview",
            "POST",
            raw=raw,
            content_type="multipart/form-data; boundary=" + boundary,
        )
        self.assertEqual(status, 200)
        self.assertIn("นำเข้าได้ 1 แถว", body)
        self.assertIn("ข้ามข้อมูลซ้ำ 1 แถว", body)
        token = re.search(r'name="token" value="([^"]+)"', body).group(1)
        with main.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM comparables WHERE model='NewCSV'").fetchone()[0], 0
            )
        data = dict(csrf="a" * 64, token=token)
        self.assertEqual(
            self.call("/admin/comparables/commit", "POST", data, user="member")[0], 403
        )
        self.assertEqual(self.call("/admin/comparables/commit", "POST", data)[0], 200)
        self.assertEqual(self.call("/admin/comparables/commit", "POST", data)[0], 400)
        with main.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM comparables WHERE model='NewCSV'").fetchone()[0], 1
            )
        self.assertEqual(self.call("/admin/comparables/export.csv")[0], 200)

    def test_05_comparable_validation_and_disable(self):
        base = dict(
            brand="Toyota",
            model="A",
            trim="",
            year="2021",
            mileage="50000",
            price="300000",
            source="Real",
            source_url="javascript:alert(1)",
        )
        for url in ["javascript:alert(1)", "https://user:secret@example.invalid/x", ""]:
            with self.assertRaises(ValueError):
                validate_comparable({**base, "source_url": url})
        self.assertEqual(
            self.call("/admin/comparables/1/disable", "POST", dict(csrf="a" * 64))[0], 303
        )
        with main.db() as c:
            self.assertEqual(
                c.execute("SELECT is_active FROM comparables WHERE id=1").fetchone()[0], 0
            )
        with main.db() as c:
            for price in (300000, 310000, 320000):
                c.execute(
                    "INSERT INTO comparables(brand,model,trim,year,mileage,price,source,source_url) VALUES('Honda','EstimateFilter','',2021,50000,?,'demo','')",
                    (price,),
                )
        self.assertTrue(main.estimate("Honda", "EstimateFilter", 2021, 50000)["available"])
        with main.db() as c:
            c.execute(
                "UPDATE comparables SET is_active=0 WHERE model='EstimateFilter' AND price=320000"
            )
        self.assertFalse(main.estimate("Honda", "EstimateFilter", 2021, 50000)["available"])

    def test_06_audit_has_before_after_no_credentials(self):
        status, body = self.call("/admin/audit")
        self.assertEqual(status, 200)
        with main.db() as c:
            logs = c.execute("SELECT * FROM audit_log").fetchall()
        self.assertGreater(len(logs), 0)
        content = json.dumps([dict(row) for row in logs])
        self.assertNotIn("password_hash", content)
        self.assertNotIn("token_hash", content)
        self.assertTrue(any(row["entity"] == "users" for row in logs))

    def test_07_backup_and_restore_confirmation(self):
        self.assertEqual(
            self.call("/admin/backups/create", "POST", dict(csrf="a" * 64), user="member")[0], 403
        )
        self.assertEqual(self.call("/admin/backups/create", "POST", dict(csrf="a" * 64))[0], 303)
        saved = sorted((main.DATA / "backups").glob("admin_backup_*.db"))[-1]
        self.assertEqual(
            self.call("/admin/backups/" + saved.name + "/download", user="member")[0], 403
        )
        self.assertEqual(self.call("/admin/backups/" + saved.name + "/restore")[0], 200)
        data = dict(csrf="a" * 64, confirmation="wrong")
        self.assertEqual(
            self.call("/admin/backups/" + saved.name + "/restore", "POST", data)[0], 400
        )
        with main.db() as c:
            c.execute("UPDATE cars SET price=999999 WHERE id=1")
        self.assertEqual(
            self.call(
                "/admin/backups/" + saved.name + "/restore",
                "POST",
                {**data, "confirmation": saved.name},
            )[0],
            303,
        )
        with main.db() as c:
            self.assertEqual(c.execute("SELECT price FROM cars WHERE id=1").fetchone()[0], 300000)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM audit_log WHERE action='กู้คืนฐานข้อมูล'").fetchone()[0],
                1,
            )
        self.assertTrue(list((main.DATA / "backups").glob("before_web_restore_*.db")))

    @classmethod
    def tearDownClass(cls):
        folder.cleanup()


if __name__ == "__main__":
    unittest.main()
