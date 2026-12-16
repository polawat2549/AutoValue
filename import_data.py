"""Local import uses the same checks and history as the admin upload workflow."""

import argparse
from pathlib import Path

from admin_extra import duplicate, validate_comparable
from admin_support import record
from data_tools import COMPARABLE_COLUMNS, MAX_IMPORT_BYTES, insert_comparable, spreadsheet_rows


def run():
    parser = argparse.ArgumentParser(
        description="Import comparable prices from authorized CSV/XLSX"
    )
    parser.add_argument(
        "file", nargs="?", default=str(Path(__file__).with_name("sample_comparables.csv"))
    )
    parser.add_argument(
        "--authorized", action="store_true", help="Confirm permission to use real source data"
    )
    args = parser.parse_args()
    path = Path(args.file)
    if not path.is_file() or path.stat().st_size > MAX_IMPORT_BYTES:
        raise SystemExit("File missing or exceeds 2 MB")
    try:
        rows = spreadsheet_rows(
            path.read_bytes(),
            path.name,
            set(COMPARABLE_COLUMNS) - {"trim"},
        )
    except ValueError as error:
        raise SystemExit(str(error))
    accepted = []
    errors = []
    for line, row in rows:
        try:
            value = validate_comparable(row)
            if value["source"].lower() not in ("demo", "sample", "ตัวอย่าง") and not args.authorized:
                raise SystemExit(
                    "Real data requires confirmation of usage rights: add --authorized. No rows imported."
                )
            accepted.append(value)
        except ValueError as error:
            errors.append((line, str(error)))
    from main import db

    actor = dict(id=0, email="local-import")
    added = skipped = 0
    with db() as c:
        for row in accepted:
            if duplicate(c, row):
                skipped += 1
                continue
            row_id = insert_comparable(c, row)
            current = c.execute("SELECT * FROM comparables WHERE id=?", (row_id,)).fetchone()
            record(c, actor, "นำเข้าราคาเปรียบเทียบในเครื่อง", "comparables", row_id, None, current)
            added += 1
    for line, error in errors[:50]:
        print(f"Skipped row {line}: {error}")
    print(
        f"Imported {added}; duplicates {skipped}; invalid {len(errors)}. Local operator recorded as local-import."
    )
