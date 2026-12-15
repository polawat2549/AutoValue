from fastapi.templating import Jinja2Templates

import marketplace
from app.config import (
    INDEXING,
    ROOT,
    SECURE_COOKIES,
    SITE_URL,
)
from app.core.security import csrf_token

templates = Jinja2Templates(directory=str(ROOT / "templates"))
templates.env.globals["statuses"] = marketplace.STATUSES


def page(request, name, **kwargs):
    token = csrf_token(request)
    car = kwargs.get("car")
    titles = {
        "index.html": "AutoValue | ค้นหารถมือสองและประเมินราคา",
        "estimate.html": "ประเมินราคารถมือสอง | AutoValue",
        "finance.html": "คำนวณค่าผ่อนรถและงบ First Jobber | AutoValue",
    }
    titles.update(
        {
            "favorites.html": "รายการโปรด | AutoValue",
            "compare.html": "เปรียบเทียบรถ | AutoValue",
        }
    )
    title = titles.get(
        name, "จัดการระบบ | AutoValue" if name.startswith("admin") else "AutoValue"
    )
    description = "ค้นหาประกาศรถมือสอง ดูรายละเอียดและเปรียบเทียบราคา พร้อมระบบประเมินราคา ข้อมูล DEMO ใช้สาธิตเท่านั้น"
    public = name in ("index.html", "estimate.html", "detail.html", "finance.html")
    if name == "detail.html" and car:
        title = (
            f"{car['brand']} {car['model']} {car['trim']} ปี {car['year']} | AutoValue"
        )
        description = f"{car['brand']} {car['model']} ปี {car['year']} ระยะทาง {car['mileage']:,} กม. ราคาเสนอขาย {car['price']:,} บาท ดูรายละเอียดประกาศ"
        if car["seller_email"] == "demo@autovalue.example":
            public = False
            description = (
                "ประกาศรถสมมติ DEMO สำหรับทดลอง AutoValue ไม่ใช่รถขายจริงหรือราคาตลาด"
            )
    canonical = (SITE_URL + request.url.path) if SITE_URL and public else ""
    noindex = not (INDEXING and public) or bool(request.url.query)
    from app.modules.comparison.router import compare_ids
    from app.modules.favorites.router import saved_ids

    response = templates.TemplateResponse(
        request,
        name,
        {
            "favorite_ids": set(saved_ids(request)),
            "comparison_ids": compare_ids(request),
            "csrf": token,
            "seo_title": title,
            "seo_description": description,
            "canonical": canonical,
            "robots": "noindex,follow" if noindex else "index,follow",
            **kwargs,
        },
    )
    if noindex:
        response.headers["X-Robots-Tag"] = "noindex, follow"
    response.headers["Cache-Control"] = "private, no-store"
    if request.cookies.get("csrf") != token:
        response.set_cookie(
            "csrf", token, httponly=True, samesite="lax", secure=SECURE_COOKIES
        )
    return response
