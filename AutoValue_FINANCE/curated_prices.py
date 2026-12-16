"""Store factual source observations as inactive references, never as live prices."""

import argparse
import csv
from pathlib import Path

from fastapi import Request

from admin_support import record

ROOT = Path(__file__).resolve().parent
FIELDS = [
    "currency",
    "price_basis",
    "price_before_tax",
    "vat_percent",
    "evidence_url",
    "retrieved_at",
    "verified_at",
    "listing_updated_at",
    "evidence_kind",
    "rights_status",
    "listing_status",
    "notes",
]


def install(app, db, page, database):
    @app.get("/price-references")
    def references(request: Request):
        with db() as c:
            rows = c.execute(
                "SELECT comparables.*,comparable_evidence.* FROM comparables JOIN comparable_evidence ON comparable_evidence.comparable_id=comparables.id ORDER BY comparables.id LIMIT 100"
            ).fetchall()
        return page(request, "price_references.html", references=rows)


def run(path):
    from scripts import check_prices as module

    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    from datetime import datetime, timedelta, timezone

    report = module.report(rows, datetime.now(timezone(timedelta(hours=7))).date())
    if report["rejected"]:
        raise SystemExit("Data check failed; no rows imported")
    from admin_extra import validate_comparable
    from data_tools import insert_comparable
    from database_backup import backup
    from main import DB, db

    validated = [validate_comparable(row) for row in rows]
    snapshot = backup(DB, label="before_reference_import")
    added = skipped = 0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        for raw, data in zip(rows, validated, strict=True):
            existing = c.execute(
                "SELECT id FROM comparables WHERE source_url=?", (data["source_url"],)
            ).fetchone()
            if existing:
                skipped += 1
                continue
            key = insert_comparable(c, data, active=False)
            c.execute(
                "INSERT INTO comparable_evidence(comparable_id,"
                + ",".join(FIELDS)
                + ") VALUES("
                + ",".join("?" for _ in range(len(FIELDS) + 1))
                + ")",
                (key, *[raw.get(k, "") for k in FIELDS]),
            )
            current = c.execute("SELECT * FROM comparables WHERE id=?", (key,)).fetchone()
            record(
                c,
                dict(id=0, email="local-curation"),
                "เพิ่มข้อมูลอ้างอิงรอยืนยัน",
                "comparables",
                key,
                None,
                dict(
                    current, evidence_kind=raw["evidence_kind"], rights_status=raw["rights_status"]
                ),
            )
            added += 1
    print(
        f"Added {added}; already present {skipped}; activated 0. References remain inactive. Backup: {snapshot}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    run(args.csv)
