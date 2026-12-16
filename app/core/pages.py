import os

from fastapi.templating import Jinja2Templates

import marketplace
from app.config import (
    INDEXING,
    ROOT,
    SECURE_COOKIES,
    SITE_URL,
)
from app.core.monitoring import alerts
from app.core.security import (
    csrf_token,
    safe_next,
    user_for,
)
from app.database.connection import db

templates = Jinja2Templates(directory=str(ROOT / "templates"))
templates.env.globals["statuses"] = marketplace.STATUSES


TITLES = {
    "index.html": "AutoValue | ค้นหารถมือสองและประเมินราคา",
    "estimate.html": "ประเมินราคารถมือสอง | AutoValue",
    "dashboard.html": "รถของฉัน | AutoValue",
    "auth.html": "บัญชีผู้ใช้ | AutoValue",
    "media.html": "จัดการรูปและ 3D | AutoValue",
    "car_form.html": "จัดการประกาศรถ | AutoValue",
    "finance.html": "คำนวณค่าผ่อนรถและงบ First Jobber | AutoValue",
    "price_references.html": "ข้อมูลราคาอ้างอิง Altis | AutoValue",
    "favorites.html": "รายการโปรด | AutoValue",
    "compare.html": "เปรียบเทียบรถ | AutoValue",
    "data_quality.html": "ตรวจคุณภาพข้อมูล | AutoValue",
    "cars_transfer.html": "นำเข้าและส่งออกรถ | AutoValue",
    "cars_import.html": "ตรวจไฟล์นำเข้ารถ | AutoValue",
    "cars_import_done.html": "ผลนำเข้ารถ | AutoValue",
}


def page(request, name, **kwargs):
    token = csrf_token(request)
    car = kwargs.get("car")
    title = TITLES.get(name, "จัดการระบบ | AutoValue" if name.startswith("admin") else "AutoValue")
    description = "ค้นหาประกาศรถมือสอง ดูรายละเอียด ภาพถ่าย และโมเดล 3D เมื่อมีข้อมูล พร้อมระบบประเมินราคา ข้อมูล DEMO ใช้สาธิตเท่านั้น"
    public = name in ("index.html", "estimate.html", "detail.html", "finance.html")
    if name == "detail.html" and car:
        title = f"{car['brand']} {car['model']} {car['trim']} ปี {car['year']} | AutoValue"
        description = f"{car['brand']} {car['model']} ปี {car['year']} ระยะทาง {car['mileage']:,} กม. ราคาเสนอขาย {car['price']:,} บาท ดูรายละเอียดและภาพของประกาศ"
        if car["seller_email"] == "demo@autovalue.example":
            public = False
            description = "ประกาศรถสมมติ DEMO สำหรับทดลอง AutoValue ไม่ใช่รถขายจริงหรือราคาตลาด"
    canonical = (SITE_URL + request.url.path) if SITE_URL and public else ""
    noindex = not (INDEXING and public) or bool(request.url.query)
    current_user = user_for(request)
    from app.modules.comparison.router import compare_ids

    favorite_ids = set()
    drops = {}
    if current_user:
        with db() as c:
            for row in c.execute(
                """SELECT f.car_id,CASE WHEN f.drop_from>cars.price AND cars.is_visible=1
                  AND u.is_active=1 AND sale_status!='sold' THEN f.drop_from END
                  FROM favorites f JOIN cars ON cars.id=f.car_id JOIN users u ON u.id=cars.user_id WHERE f.user_id=?""",
                (current_user["id"],),
            ):
                if name in ("index.html", "detail.html", "favorites.html", "compare.html"):
                    favorite_ids.add(row[0])
                if row[1]:
                    drops[row[0]] = row[1]
    response = templates.TemplateResponse(
        request,
        name,
        {
            "alerts": alerts() if current_user and current_user["is_admin"] else {},
            "drops": drops,
            "favorite_ids": favorite_ids,
            "comparison_ids": compare_ids(request),
            "user": current_user,
            "csrf": token,
            "seo_title": title,
            "seo_description": description,
            "canonical": canonical,
            "robots": "noindex,follow" if noindex else "index,follow",
            "google_verification": os.environ.get("GOOGLE_SITE_VERIFICATION", ""),
            **kwargs,
        },
    )
    if noindex:
        response.headers["X-Robots-Tag"] = "noindex, follow"
    response.headers["Cache-Control"] = "private, no-store"
    if request.cookies.get("csrf") != token:
        response.set_cookie("csrf", token, httponly=True, samesite="lax", secure=SECURE_COOKIES)
    return response


def auth_page(request, mode, error="", target=None, email="", info=""):
    target = safe_next(target if target is not None else request.query_params.get("next", ""))
    return page(
        request, "auth.html", mode=mode, error=error, info=info, next_target=target, email=email
    )
