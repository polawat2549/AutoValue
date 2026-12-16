import asyncio
import csv
import unittest
from datetime import date

from test_admin import folder, main, request

from scripts import check_prices as checker


class PriceQualityTests(unittest.TestCase):
    def setUp(self):
        with (main.ROOT / "data/sample-price-references.csv").open(
            encoding="utf-8", newline=""
        ) as stream:
            self.rows = list(csv.DictReader(stream))

    def test_cached_data_is_reference_only(self):
        result = checker.report(self.rows, date(2026, 11, 12))
        self.assertEqual(
            (result["total"], result["eligible"], result["pending"], result["rejected"]),
            (4, 0, 4, 0),
        )
        self.assertEqual(result["trim_groups"], 1)

    def test_units_tax_and_duplicates_are_rejected(self):
        for update in [
            dict(currency="USD"),
            dict(price="499000"),
            dict(mileage="150-155K"),
            dict(year="2563"),
        ]:
            row = {**self.rows[0], **update}
            self.assertEqual(checker.report([row], date(2026, 11, 12))["rejected"], 1)
        self.assertEqual(
            checker.report([self.rows[0], self.rows[0]], date(2026, 11, 12))["rejected"], 1
        )

    def test_direct_fresh_declared_evidence_and_staleness(self):
        row = {
            **self.rows[0],
            "evidence_kind": "direct_verified",
            "rights_status": "owner_provided",
            "listing_status": "available",
            "verified_at": "2026-11-12",
        }
        self.assertEqual(checker.report([row], date(2026, 11, 12))["eligible"], 1)
        self.assertEqual(checker.report([row], date(2027, 1, 12))["eligible"], 0)
        self.assertEqual(checker.report([row], date(2026, 11, 1))["rejected"], 1)

    def test_curated_import_never_activates_or_duplicates(self):
        from curated_prices import run

        run(main.ROOT / "data/sample-price-references.csv")
        run(main.ROOT / "data/sample-price-references.csv")
        with main.db() as c:
            rows = c.execute("SELECT * FROM comparables").fetchall()
            self.assertEqual(len(rows), 4)
            self.assertTrue(all(not row["is_active"] for row in rows))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM comparable_evidence").fetchone()[0], 4)
        result = main.estimate("Toyota", "Corolla Altis", 2021, 60000, "1.6 G")
        self.assertFalse(result["available"])
        status, body = asyncio.run(request("/price-references", user=None))
        self.assertEqual(status, 200)
        self.assertIn("438,700", body)
        self.assertIn("ปิดใช้ — รอยืนยัน", body)

    @classmethod
    def tearDownClass(cls):
        folder.cleanup()


if __name__ == "__main__":
    unittest.main()
