import asyncio
import hashlib
import io
import re
import subprocess
import sys
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

from test_admin import folder, main, request

from data_tools import export_csv, export_xlsx, spreadsheet_rows, vehicle
from features_routes import CAR_COLUMNS, COMPARABLE_COLUMNS


def multipart(fields, content, filename):
    boundary = "FeatureTestBoundary"
    raw = b""
    for key, value in fields.items():
        raw += (
            "--"
            + boundary
            + '\r\nContent-Disposition: form-data; name="'
            + key
            + '"\r\n\r\n'
            + str(value)
            + "\r\n"
        ).encode()
    raw += (
        (
            "--"
            + boundary
            + '\r\nContent-Disposition: form-data; name="file"; filename="'
            + filename
            + '"\r\nContent-Type: application/octet-stream\r\n\r\n'
        ).encode()
        + content
        + ("\r\n--" + boundary + "--\r\n").encode()
    )
    return dict(raw=raw, content_type="multipart/form-data; boundary=" + boundary)


class FeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with main.db() as c:
            for name, role in [("admin", 1), ("member", 0), ("other", 0)]:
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
            for index in range(1, 5):
                c.execute(
                    "INSERT INTO cars(user_id,brand,model,trim,year,mileage,price,description) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        2,
                        "Toyota",
                        "Car" + str(index),
                        "Sport",
                        2021,
                        50000,
                        300000 + index,
                        "Example car",
                    ),
                )

    def call(self, *args, **kwargs):
        return asyncio.run(request(*args, **kwargs))

    def test_01_favorites_private_and_idempotent(self):
        data = dict(csrf="a" * 64, action="save", return_to="/favorites")
        self.assertEqual(self.call("/cars/1/favorite", "POST", data, user=None)[0], 401)
        self.assertEqual(
            self.call("/cars/1/favorite", "POST", data, user="member", csrf=False)[0], 403
        )
        for _ in range(2):
            self.assertEqual(self.call("/cars/1/favorite", "POST", data, user="member")[0], 303)
        with main.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM favorites WHERE user_id=2").fetchone()[0], 1
            )
        self.assertIn("Car1", self.call("/favorites", user="member")[1])
        self.assertNotIn("Car1", self.call("/favorites", user="other")[1])
        with main.db() as c:
            c.execute("UPDATE cars SET is_visible=0 WHERE id=1")
        self.assertNotIn("Car1", self.call("/favorites", user="member")[1])
        self.assertIn("ไม่เปิดให้เข้าชม", self.call("/favorites", user="member")[1])
        self.assertEqual(self.call("/cars/1/favorite", "POST", data, user="other")[0], 404)
        self.call("/cars/1/favorite", "POST", {**data, "action": "remove"}, user="member")
        with main.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM favorites").fetchone()[0], 0)
            c.execute("UPDATE cars SET is_visible=1 WHERE id=1")

    def test_02_compare_limit_and_visibility(self):
        data = dict(csrf="a" * 64, action="add")
        cookie = ""
        for key in range(1, 4):
            status, body, headers = self.call(
                "/compare/" + str(key),
                "POST",
                data,
                user=None,
                extra_cookies=cookie,
                return_headers=True,
            )
            self.assertEqual(status, 303)
            value = next(v.decode() for k, v in headers if k.lower() == b"set-cookie")
            cookie = value.split(";")[0]
        self.assertEqual(self.call("/compare", user=None, extra_cookies=cookie)[0], 200)
        self.assertEqual(
            self.call("/compare/4", "POST", data, user=None, extra_cookies=cookie)[0], 303
        )
        body = self.call("/compare?full=1", user=None, extra_cookies=cookie)[1]
        self.assertIn("เลือกครบ 3 คันแล้ว", body)
        self.assertIn("Car1", body)
        self.assertNotIn("Car4", body)
        with main.db() as c:
            c.execute("UPDATE cars SET is_visible=0 WHERE id=2")
        body = self.call("/compare", user=None, extra_cookies=cookie)[1]
        self.assertNotIn("Car2", body)
        self.assertIn("ประกาศไม่พร้อมใช้งาน", body)
        with main.db() as c:
            c.execute("UPDATE cars SET is_visible=1 WHERE id=2")

    def test_03_duplicate_warning_preserves_values(self):
        data = dict(
            csrf="a" * 64,
            car_id=0,
            brand="Toyota",
            model="Car1",
            trim="Sport",
            year=2021,
            mileage=50000,
            price=300001,
            description="Example car",
        )
        status, body = self.call("/cars/save", "POST", data, user="member")
        self.assertEqual(status, 200)
        self.assertIn("duplicate_ack", body)
        with main.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM cars").fetchone()[0], 4)
        self.assertEqual(
            self.call("/cars/save", "POST", {**data, "duplicate_ack": "true"}, user="member")[0],
            303,
        )
        with main.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM cars").fetchone()[0], 5)
        self.assertIn(
            "กรุณาระบุยี่ห้อ", self.call("/cars/save", "POST", {**data, "brand": " "}, user="member")[1]
        )
        self.assertEqual(self.call("/admin/data-quality")[0], 200)
        self.assertEqual(self.call("/admin/data-quality", user="member")[0], 403)

    def test_04_excel_roundtrip_and_formula_rejection(self):
        values = [
            ["Honda", "ทดสอบ", "", 2022, 12345, 456000, "รายละเอียดภาษาไทย"],
            ["=literal", "B", "", 2021, 20000, 250000, ""],
        ]
        raw = export_xlsx(CAR_COLUMNS, values)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for name in z.namelist():
                ET.fromstring(z.read(name))
            self.assertNotIn(b"<f>", z.read("xl/worksheets/sheet1.xml"))
        rows = spreadsheet_rows(raw, "test.xlsx", set(CAR_COLUMNS))
        self.assertEqual(rows[0][1]["model"], "ทดสอบ")
        self.assertEqual(vehicle(rows[0][1])["price"], 456000)
        self.assertEqual(rows[1][1]["brand"], "=literal")
        modified = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(raw)) as z, zipfile.ZipFile(modified, "w") as out:
            for name in z.namelist():
                value = z.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    value = value.replace(b"<v>2022</v>", b"<f>1+1</f><v>2022</v>")
                out.writestr(name, value)
        with self.assertRaises(ValueError):
            spreadsheet_rows(modified.getvalue(), "formula.xlsx", set(CAR_COLUMNS))

    def test_05_excel_listing_import_preview_and_replay(self):
        raw = export_xlsx(
            CAR_COLUMNS,
            [
                ["Honda", "ImportedCar", "", 2022, 10000, 500000, "Imported"],
                ["Honda", "ImportedCar", "", 2022, 10000, 500000, "Imported"],
                ["Honda", "BadCar", "", 2022, 10000, -1, "Bad"],
            ],
        )
        fields = dict(csrf="a" * 64, authorized="yes")
        params = multipart(fields, raw, "cars.xlsx")
        self.assertEqual(
            self.call("/admin/cars-transfer/preview", "POST", user="member", **params)[0], 403
        )
        status, body = self.call("/admin/cars-transfer/preview", "POST", **params)
        self.assertEqual(status, 200)
        self.assertIn("ผ่าน 1 แถว", body)
        self.assertIn("ซ้ำ 1 แถว", body)
        token = re.search(r'name="token" value="([^"]+)"', body).group(1)
        data = dict(csrf="a" * 64, token=token)
        self.assertEqual(self.call("/admin/comparables/commit", "POST", data)[0], 400)
        self.assertEqual(self.call("/admin/cars-transfer/commit", "POST", data)[0], 200)
        self.assertEqual(self.call("/admin/cars-transfer/commit", "POST", data)[0], 400)
        with main.db() as c:
            row = c.execute("SELECT * FROM cars WHERE model='ImportedCar'").fetchone()
            self.assertEqual(row["user_id"], 1)
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM audit_log WHERE action='นำเข้าประกาศรถ'").fetchone()[
                    0
                ],
                1,
            )

    def test_06_excel_comparables_import_and_export_permissions(self):
        raw = export_xlsx(
            COMPARABLE_COLUMNS,
            [
                [
                    "Honda",
                    "RealReady",
                    "",
                    2022,
                    10000,
                    500000,
                    "Licensed",
                    "https://example.invalid/authorized/1",
                ]
            ],
        )
        fields = dict(csrf="a" * 64, authorized="yes")
        status, body = self.call(
            "/admin/comparables/preview", "POST", **multipart(fields, raw, "comps.xlsx")
        )
        self.assertEqual(status, 200)
        token = re.search(r'name="token" value="([^"]+)"', body).group(1)
        self.assertEqual(
            self.call("/admin/cars-transfer/commit", "POST", dict(csrf="a" * 64, token=token))[0],
            400,
        )
        self.assertEqual(
            self.call("/admin/comparables/commit", "POST", dict(csrf="a" * 64, token=token))[0], 200
        )
        for section, columns in [
            ("cars-transfer", CAR_COLUMNS),
            ("comparables", COMPARABLE_COLUMNS),
        ]:
            for file in ("template.csv", "export.csv", "template.xlsx", "export.xlsx"):
                route = f"/admin/{section}/{file}"
                with self.subTest(route=route):
                    status, body, headers = self.call(route, return_headers=True)
                    self.assertEqual(status, 200)
                    self.assertEqual(self.call(route, user="member")[0], 403)
                    if file == "template.csv":
                        self.assertEqual(body, "\ufeff" + ",".join(columns) + "\r\n")
                    if file.startswith("export."):
                        name = (
                            "cars-" + file
                            if section == "cars-transfer"
                            else file.replace("export", "comparables")
                        )
                        self.assertIn(name.encode(), dict(headers)[b"content-disposition"])
        with main.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM comparables WHERE model='RealReady'").fetchone()[0],
                1,
            )

    def test_07_local_import_validation_and_history(self):
        path = main.DATA / "authorized.csv"
        path.write_bytes(
            export_csv(
                COMPARABLE_COLUMNS,
                [
                    [
                        "Honda",
                        "LocalImport",
                        "",
                        2022,
                        15000,
                        400000,
                        "Licensed",
                        "https://example.invalid/local/1",
                    ]
                ],
            )
        )
        denied = subprocess.run(
            [sys.executable, "import_comparables.py", str(path)], capture_output=True, text=True
        )
        self.assertNotEqual(denied.returncode, 0)
        allowed = subprocess.run(
            [sys.executable, "import_comparables.py", str(path), "--authorized"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        repeated = subprocess.run(
            [sys.executable, "import_comparables.py", str(path), "--authorized"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        with main.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM comparables WHERE model='LocalImport'").fetchone()[
                    0
                ],
                1,
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM audit_log WHERE actor_email='local-import'"
                ).fetchone()[0],
                1,
            )

    @classmethod
    def tearDownClass(cls):
        folder.cleanup()


if __name__ == "__main__":
    unittest.main()
