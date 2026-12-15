"""Add clearly marked fictional listings; safe to run repeatedly."""

import secrets

from app.core.security import password_hash
from app.database.connection import db

DEMO_EMAIL = "demo@autovalue.example"
MODELS = [
    ("Toyota", "Corolla Altis", "1.8", 549000),
    ("Honda", "Civic", "1.8", 659000),
    ("Toyota", "Yaris", "1.2", 389000),
    ("Honda", "City", "1.0 Turbo", 459000),
    ("Isuzu", "D-Max", "1.9", 589000),
    ("Toyota", "Hilux Revo", "2.4", 619000),
    ("Mazda", "2", "1.3", 399000),
    ("Nissan", "Almera", "1.0 Turbo", 369000),
    ("Suzuki", "Swift", "1.2", 329000),
    ("Mitsubishi", "Xpander", "1.5", 559000),
]


def seed():
    added = 0
    with db() as c:
        user = c.execute("SELECT id FROM users WHERE email=?", (DEMO_EMAIL,)).fetchone()
        if user:
            uid = user["id"]
        else:
            uid = c.execute(
                "INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                (
                    "AutoValue DEMO — ข้อมูลสมมติ",
                    DEMO_EMAIL,
                    password_hash(secrets.token_urlsafe(40)),
                ),
            ).lastrowid
        for brand, model, trim, base in MODELS:
            for year, mileage, delta in [
                (2020, 85000, -45000),
                (2021, 60000, 0),
                (2022, 42000, 45000),
                (2023, 25000, 90000),
            ]:
                price = base + delta
                description = f"ประกาศสมมติสำหรับทดสอบระบบ รุ่นย่อย {trim} ปี {year} ระยะทาง {mileage:,} กม. ไม่มีผู้ขายหรือช่องทางติดต่อจริง"
                if not c.execute(
                    "SELECT 1 FROM cars WHERE user_id=? AND brand=? AND model=? AND trim=? AND year=?",
                    (uid, brand, model, trim, year),
                ).fetchone():
                    c.execute(
                        "INSERT INTO cars(user_id,brand,model,trim,year,mileage,price,description) VALUES(?,?,?,?,?,?,?,?)",
                        (uid, brand, model, trim, year, mileage, price, description),
                    )
                    added += 1
                if not c.execute(
                    "SELECT 1 FROM comparables WHERE source='DEMO' AND brand=? AND model=? AND trim=? AND year=? AND mileage=? AND price=?",
                    (brand, model, trim, year, mileage, price),
                ).fetchone():
                    c.execute(
                        "INSERT INTO comparables(brand,model,trim,year,mileage,price,source,source_url) VALUES(?,?,?,?,?,?,?,?)",
                        (brand, model, trim, year, mileage, price, "DEMO", ""),
                    )
    import json

    with db() as c:
        for row in c.execute(
            "SELECT id,brand,model,trim FROM cars WHERE user_id=?", (uid,)
        ).fetchall():
            specs = {
                "transmission": "อัตโนมัติ (ข้อมูลสมมติ)",
                "fuel": "ดีเซล (DEMO)"
                if row["model"] in ("D-Max", "Hilux Revo")
                else "เบนซิน (DEMO)",
                "engine": row["trim"] + " ลิตร (ข้อมูลสมมติ ไม่ใช่สเปกอ้างอิงผู้ผลิต)",
                "color": "เทา (DEMO)",
                "body": "กระบะ (DEMO)"
                if row["model"] in ("D-Max", "Hilux Revo")
                else "รถยนต์นั่ง (DEMO)",
                "seats": "ไม่ระบุ",
                "features": "ตัวอย่างอุปกรณ์: เครื่องปรับอากาศ, กล้องถอยหลัง — ไม่ใช่อุปกรณ์ที่ยืนยันของรถจริง",
                "service": "ข้อมูลสาธิต ไม่มีประวัติศูนย์บริการหรือผลตรวจสภาพจริง",
            }
            c.execute(
                "UPDATE cars SET specs=? WHERE id=? AND specs=''",
                (json.dumps(specs, ensure_ascii=False), row["id"]),
            )
    print(f"DEMO listings added: {added}")
