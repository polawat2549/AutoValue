"""Listing search, seller checks and saved-car notifications."""

import re

from fastapi import Form, HTTPException, Request

from admin_support import record

ALIASES = {
    "โตโยต้า": "toyota",
    "โตโยตา": "toyota",
    "ฮอนด้า": "honda",
    "ฮอนดา": "honda",
    "มาสด้า": "mazda",
    "นิสสัน": "nissan",
    "ซูซูกิ": "suzuki",
    "มิตซูบิชิ": "mitsubishi",
    "อีซูซุ": "isuzu",
    "อีซูซู": "isuzu",
    "ฟอร์ด": "ford",
    "ยาริส": "yaris",
    "ยาริสเอทีฟ": "yaris ativ",
    "อัลติส": "altis",
    "อัลทิส": "altis",
    "โคโรลล่า": "corolla",
    "ซีวิค": "civic",
    "ซิตี้": "city",
    "ดีแม็กซ์": "dmax",
    "ดีแมกซ์": "dmax",
    "ดีแม็ก": "dmax",
    "แคมรี่": "camry",
    "วีออส": "vios",
    "รีโว่": "revo",
    "สวิฟท์": "swift",
    "ฟอร์จูนเนอร์": "fortuner",
    "อัลเมร่า": "almera",
    "แจ๊ส": "jazz",
}
ALIASES_RE = re.compile("|".join(sorted(ALIASES, key=len, reverse=True)))
STATUSES = {"available": "พร้อมขาย", "reserved": "จองแล้ว", "sold": "ขายแล้ว"}


def normalize(value):
    return ALIASES_RE.sub(lambda m: ALIASES[m[0]], value.lower().replace("-", "")).replace(" ", "")


def listing_fields(province, phone, line_id, seller_type, sale_status):
    province = province.strip()
    if province in ("กทม", "กทม.", "กรุงเทพ", "กรุงเทพฯ"):
        province = "กรุงเทพมหานคร"
    phone = re.sub(r"[ -]", "", phone)
    line_id = line_id.strip()
    if phone and not re.fullmatch("0[0-9]{8,9}", phone):
        raise ValueError("กรุณากรอกเบอร์โทร 9–10 หลักขึ้นต้นด้วย 0")
    if line_id and not re.fullmatch("[a-zA-Z0-9._-]{1,20}", line_id):
        raise ValueError("กรอก LINE ID ด้วยตัวอักษรอังกฤษ ตัวเลข จุด ขีดกลางหรือขีดล่าง สูงสุด 20 ตัว")
    if (
        len(province) > 50
        or seller_type not in ("", "private", "dealer")
        or sale_status not in STATUSES
    ):
        raise ValueError("ตรวจสอบจังหวัด ประเภทผู้ขาย และสถานะการขาย")
    return province, phone, line_id, seller_type, sale_status


def install(app, db, require_user, require_csrf, redirect, database):
    @app.post("/admin/users/{user_id}/verify")
    def verify(
        request: Request,
        user_id: int,
        csrf: str = Form(...),
        decision: str = Form(...),
        confirmed: str = Form(""),
    ):
        actor = require_user(request)
        require_csrf(request, csrf)
        if not actor["is_admin"] or actor["id"] == user_id:
            raise HTTPException(403, "ต้องให้ผู้ดูแลคนอื่นตรวจสอบ")
        if decision not in ("verify", "revoke") or confirmed != "yes":
            raise HTTPException(400, "กรุณายืนยันการตรวจสอบ")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute("SELECT seller_verified FROM users WHERE id=?", (user_id,)).fetchone()
            if not old:
                raise HTTPException(404)
            value = int(decision == "verify")
            c.execute("UPDATE users SET seller_verified=? WHERE id=?", (value, user_id))
            record(
                c,
                actor,
                "ยืนยันผู้ขาย" if value else "ถอนการยืนยันผู้ขาย",
                "users",
                user_id,
                dict(old),
                dict(seller_verified=value),
            )
        return redirect(f"/admin/users/{user_id}")

    @app.post("/favorites/{car_id}/read")
    def dismiss(request: Request, car_id: int, csrf: str = Form(...), price: int = Form(...)):
        user = require_user(request)
        require_csrf(request, csrf)
        with db() as c:
            c.execute(
                """UPDATE favorites SET drop_from=NULL WHERE user_id=? AND car_id=?
                         AND EXISTS(SELECT 1 FROM cars WHERE id=? AND price=?)""",
                (user["id"], car_id, car_id, price),
            )
        return redirect("/favorites")
