"""Validate declared price evidence without network or database side effects."""

import argparse
import csv
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit


def report(rows, as_of, max_age_days=30):
    entries = []
    seen = set()
    groups = set()
    for number, row in enumerate(rows, 2):
        errors = []
        warnings = []
        for key in ("brand", "model", "trim", "source"):
            if not str(row.get(key) or "").strip():
                errors.append("missing " + key)
        for key, low, high in [
            ("year", 1980, as_of.year + 1),
            ("mileage", 0, 2000000),
            ("price", 1000, 100000000),
        ]:
            try:
                value = int(row.get(key, ""))
                if not low <= value <= high:
                    raise ValueError()
            except (ValueError, TypeError):
                errors.append("invalid " + key)
        url = str(row.get("source_url") or "").strip()
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError()
        except ValueError:
            errors.append("invalid source_url")
        if url in seen:
            errors.append("duplicate source_url")
        seen.add(url)
        if row.get("currency") != "THB":
            errors.append("currency must be THB")
        if row.get("price_basis") not in ("tax_inclusive", "tax_exclusive"):
            warnings.append("unknown tax basis")
        if row.get("price_basis") == "tax_exclusive":
            warnings.append("tax-exclusive price: normalize and document before estimation")
        if row.get("price_before_tax") and row.get("vat_percent"):
            try:
                before = Decimal(row["price_before_tax"])
                rate = Decimal(row["vat_percent"])
                price = Decimal(row["price"])
                if not all(v.is_finite() for v in (before, rate, price)) or not 0 <= rate <= 100:
                    raise ValueError()
                if row.get("price_basis") == "tax_inclusive" and abs(
                    before * (1 + rate / 100) - price
                ) > Decimal("0.01"):
                    errors.append("VAT arithmetic mismatch")
            except (InvalidOperation, ValueError, KeyError):
                errors.append("invalid tax values")
        dates = {}
        for key in ("retrieved_at", "verified_at", "listing_updated_at"):
            raw = str(row.get(key) or "")
            if not raw:
                if key != "listing_updated_at":
                    warnings.append("missing " + key)
                continue
            try:
                value = date.fromisoformat(raw)
                dates[key] = value
                if value > as_of:
                    errors.append("future " + key)
            except ValueError:
                errors.append("invalid " + key)
        if dates.get("verified_at") and (as_of - dates["verified_at"]).days > max_age_days:
            warnings.append("stale direct verification")
        if row.get("evidence_kind") != "direct_verified":
            warnings.append("not directly verified at source")
        if row.get("rights_status") not in ("licensed", "owner_provided"):
            warnings.append("usage rights not established")
        if row.get("listing_status") != "available":
            warnings.append("availability not confirmed")
        group = tuple(str(row.get(k) or "").strip().casefold() for k in ("brand", "model", "trim"))
        groups.add(group)
        entries.append(
            dict(
                line=number,
                source_url=url,
                errors=errors,
                warnings=warnings,
                eligible=not errors and not warnings,
            )
        )
    return dict(
        as_of=as_of.isoformat(),
        max_age_days=max_age_days,
        total=len(entries),
        eligible=sum(e["eligible"] for e in entries),
        pending=sum(not e["errors"] and not e["eligible"] for e in entries),
        rejected=sum(bool(e["errors"]) for e in entries),
        trim_groups=len(groups),
        entries=entries,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=datetime.now(timezone(timedelta(hours=7))).date(),
    )
    parser.add_argument("--max-age-days", type=int, default=30)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-eligible", action="store_true")
    args = parser.parse_args()
    if args.max_age_days < 1:
        parser.error("--max-age-days must be positive")
    with args.csv.open(encoding="utf-8-sig", newline="") as f:
        result = report(list(csv.DictReader(f)), args.as_of, args.max_age_days)
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    if result["rejected"] or (args.require_eligible and not result["eligible"]):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
