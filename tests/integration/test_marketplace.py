import asyncio
import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from urllib.parse import urlencode

from test_admin import main, request


class MarketplaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ids = {}
        with main.db() as c:
            for name in ("seller", "buyer", "manager"):
                uid = c.execute(
                    "INSERT INTO users(name,email,password_hash,is_admin) VALUES(?,?,?,?)",
                    (name, name + "@example.invalid", "unused", int(name == "manager")),
                ).lastrowid
                cls.ids[name] = uid
                c.execute(
                    "INSERT INTO sessions VALUES(?,?,?)",
                    (
                        hashlib.sha256(name.encode()).hexdigest(),
                        uid,
                        (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                    ),
                )

    def call(self, path, user="buyer", data=None, headers=False):
        return asyncio.run(
            request(
                path,
                "POST" if data else "GET",
                dict(data or {}, csrf="a" * 64),
                user=user,
                return_headers=headers,
            )
        )

    def setUp(self):
        self.data = dict(
            brand="Toyota",
            model="Yaris",
            year=2021,
            mileage=60000,
            price=389000,
            province="กทม",
            phone="081-234-5678",
            line_id="test_ux",
            seller_type="private",
        )
        with main.db() as c:
            c.execute("DELETE FROM cars WHERE user_id=?", (self.ids["seller"],))
        self.assertEqual(self.call("/cars/save", "seller", self.data)[0], 303)
        with main.db() as c:
            self.cid = c.execute(
                "SELECT id FROM cars WHERE user_id=?", (self.ids["seller"],)
            ).fetchone()[0]
        self.data["car_id"] = self.cid
        self.url = f"/cars/{self.cid}"

    def test_search(self):
        for q in ["ยาริส", "โตโยต้า ยาริส", "Toyota Yaris"]:
            path = "/?" + urlencode(dict(q=q, province="กรุงเทพมหานคร", max_price=400000))
            body = self.call(path)[1]
            self.assertIn(self.url + '"', body)
            self.assertIn("province=", body)
        self.assertNotIn(self.url + '"', self.call("/?province=Other")[1])
        self.assertEqual(main.marketplace.normalize("ฮอนด้า ซีวิค"), "hondacivic")
        self.assertEqual(main.marketplace.normalize("ดีแม็กซ์"), main.marketplace.normalize("D-Max"))

    def test_sign_in(self):
        status, _, headers = self.call(
            "/register",
            None,
            dict(
                name="New",
                email="fresh@example.invalid",
                password="temporary-test",
                next="/favorites",
            ),
            True,
        )
        self.assertEqual(status, 303)
        self.assertEqual(dict(headers)[b"location"], b"/favorites")
        cookie = SimpleCookie(dict(headers)[b"set-cookie"].decode())
        self.assertEqual(self.call("/dashboard", cookie["session"].value)[0], 200)

    def test_contacts_and_views(self):
        self.call(self.url, "seller")
        body = self.call(self.url)[1]
        self.assertIn("tel:0812345678", body)
        self.assertIn("line.me/ti/p/~test_ux", body)
        self.assertIn("เปิดดู 1 ครั้ง", self.call("/garage", "seller")[1])
        self.assertIn(
            "กรุณากรอกเบอร์โทร", self.call("/cars/save", "seller", dict(self.data, phone="abc"))[1]
        )

    def test_status(self):
        for state, label in [("reserved", "จองแล้ว"), ("sold", "ขายแล้ว")]:
            self.assertEqual(
                self.call("/cars/save", "seller", dict(self.data, sale_status=state))[0], 303
            )
            self.assertIn(label, self.call("/?sale_status=" + state)[1])
            self.assertIn(label, self.call(self.url)[1])
        self.assertNotIn(self.url + '"', self.call("/")[1])
        self.assertNotIn("tel:", self.call(self.url)[1])

    def test_notify(self):
        target = "/?q=Yaris&max_price=400000#listing-" + str(self.cid)
        result = self.call(
            self.url + "/favorite", "buyer", dict(action="save", return_to=target), True
        )
        self.assertEqual(dict(result[2])[b"location"].decode(), target)
        self.assertEqual(self.call("/cars/save", "seller", dict(self.data, price=379000))[0], 303)
        self.assertIn("ราคาลดลง 10,000", self.call("/favorites")[1])
        self.assertNotIn("ราคาลดลง 10,000", self.call("/favorites", "seller")[1])
        self.assertIn("บันทึกไว้ 1 บัญชี", self.call("/garage", "seller")[1])
        self.call(f"/favorites/{self.cid}/read", "buyer", dict(price=379000))
        self.assertNotIn("ราคาลดลง", self.call("/favorites")[1])

    def test_verify(self):
        url = f"/admin/users/{self.ids['seller']}"
        data = dict(decision="verify", confirmed="yes")
        self.assertEqual(self.call(url + "/verify", "seller", data)[0], 403)
        self.assertEqual(self.call(url + "/verify", "manager", data)[0], 303)
        self.assertIn("ถอนการยืนยันผู้ขาย", self.call(url, "manager")[1])
        self.assertIn("ผู้ดูแลยืนยันตัวตนผู้ขายแล้ว", self.call(self.url)[1])
        self.call(url + "/verify", "manager", dict(data, decision="revoke"))
        self.assertIn("ยังไม่ได้ยืนยันตัวตนผู้ขาย", self.call(self.url)[1])

    def test_estimate(self):
        with main.db() as c:
            for price in (385000, 390000, 395000):
                c.execute(
                    "INSERT INTO comparables(brand,model,year,mileage,price,source,is_active) VALUES('Toyota','Yaris',2021,60000,?,'demo',1)",
                    (price,),
                )
        body = self.call(self.url)[1]
        self.assertIn("ต่ำกว่าค่ากลาง 1,000", body)
        self.assertIn("ตัวอย่างการคำนวณ", body)
