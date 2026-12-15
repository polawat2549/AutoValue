import statistics
from functools import lru_cache

from app.database.connection import db


@lru_cache(maxsize=256)
def calculate(brand, model, year, mileage, trim, revision):
    with db() as c:
        rows = c.execute(
            "SELECT * FROM comparables WHERE is_active=1 AND lower(trim(brand))=lower(?) AND lower(trim(model))=lower(?) AND year BETWEEN ? AND ? ORDER BY abs(year-?), id DESC LIMIT 300",
            (brand.strip(), model.strip(), year - 3, year + 3, year),
        ).fetchall()
    # Do not blend illustrative samples with actual imported listings.
    real = [
        r
        for r in rows
        if r["source"].strip().lower() not in ("demo", "sample", "ตัวอย่าง")
    ]
    rows = real if real else rows
    target_trim = " ".join(trim.lower().split())
    if target_trim:
        matching = [
            r for r in rows if " ".join(r["trim"].lower().split()) == target_trim
        ]
        if len(matching) >= 3:
            rows = matching
        else:
            return {
                "available": False,
                "count": len(matching),
                "message": "ข้อมูลรุ่นย่อยนี้ไม่เพียงพอ (ต้องมีอย่างน้อย 3 รายการ) เพื่อไม่ให้เทียบกับรุ่นย่อยที่ราคาต่างกัน",
            }
    # Deduplicate source URLs (or fallback to identical vehicle characteristics).
    unique = {}
    for r in rows:
        key = r["source_url"].strip() or (
            r["source"].lower(),
            r["brand"].lower(),
            r["model"].lower(),
            r["trim"].lower(),
            r["year"],
            r["mileage"],
            r["price"],
        )
        unique.setdefault(key, r)
    rows = list(unique.values())
    if len(rows) < 3:
        return {
            "available": False,
            "count": len(rows),
            "message": "ข้อมูลรถเทียบเคียงไม่เพียงพอ (ต้องมีอย่างน้อย 3 รายการ) กรุณานำเข้าข้อมูลราคาที่ได้รับอนุญาต",
        }
    adjusted = []
    for r in rows:
        year_factor = max(0.5, 1 + 0.065 * (year - r["year"]))
        mileage_factor = max(0.6, 1 + 0.0000015 * (r["mileage"] - mileage))
        adjusted.append(r["price"] * year_factor * mileage_factor)
    # Trim extremes for larger datasets to reduce outlier influence.
    ordered = sorted(adjusted)
    cleaned = (
        ordered[
            max(0, int(len(ordered) * 0.1)) : len(ordered) - int(len(ordered) * 0.1)
        ]
        if len(ordered) >= 10
        else ordered
    )
    midpoint = round(statistics.median(cleaned) / 1000) * 1000
    spread = (max(cleaned) - min(cleaned)) / midpoint if midpoint else 0
    confidence = (
        "สูง"
        if len(rows) >= 20 and spread < 0.25
        else "ปานกลาง"
        if len(rows) >= 8 and spread < 0.45
        else "ต่ำ"
    )
    return {
        "available": True,
        "count": len(rows),
        "median": midpoint,
        "suggested_low": round(midpoint * 0.96 / 1000) * 1000,
        "suggested_high": round(midpoint * 1.04 / 1000) * 1000,
        "confidence": confidence,
        "is_demo": not bool(real),
        "data_type": "ข้อมูลสาธิต"
        if not real
        else "ข้อมูลนำเข้า (ต้องตรวจสอบแหล่งที่มาและสิทธิ์การใช้งาน)",
        "method": "Comparable asking prices: same brand/model/trim, year ±3, mileage adjustment, median; not a trained AI or sold prices",
        "sources": [
            {
                "source": r["source"],
                "url": r["source_url"],
                "price": r["price"],
                "year": r["year"],
                "mileage": r["mileage"],
                "trim": r["trim"],
                "collected_at": r["collected_at"],
            }
            for r in rows[:30]
        ],
    }
