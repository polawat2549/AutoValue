from fastapi.templating import Jinja2Templates

import marketplace
from app.config import ROOT
from app.core.security import csrf_token

templates = Jinja2Templates(directory=str(ROOT / "templates"))
templates.env.globals["statuses"] = marketplace.STATUSES


TITLES = {
    "index.html": "AutoValue | ค้นหารถมือสองและประเมินราคา",
    "estimate.html": "ประเมินราคารถมือสอง | AutoValue",
    "finance.html": "คำนวณค่าผ่อนรถและงบ First Jobber | AutoValue",
    "favorites.html": "รายการโปรด | AutoValue",
    "compare.html": "เปรียบเทียบรถ | AutoValue",
}


def page(request, name, **kwargs):
    token = csrf_token(request)
    car = kwargs.get("car")
    title = TITLES.get(name, "AutoValue")
    description = "ค้นหาประกาศรถมือสอง ดูรายละเอียดและเปรียบเทียบราคา พร้อมระบบประเมินราคา ข้อมูล DEMO ใช้สาธิตเท่านั้น"
    if name == "detail.html" and car:
        title = (
            f"{car['brand']} {car['model']} {car['trim']} ปี {car['year']} | AutoValue"
        )
        description = "ประกาศรถสมมติ DEMO สำหรับทดลอง AutoValue ไม่ใช่รถขายจริงหรือราคาตลาด"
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
            **kwargs,
        },
    )
    response.headers["X-Robots-Tag"] = "noindex, follow"
    response.headers["Cache-Control"] = "private, no-store"
    if request.cookies.get("csrf") != token:
        response.set_cookie("csrf", token, httponly=True, samesite="lax", secure=True)
    return response
