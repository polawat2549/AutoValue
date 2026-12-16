from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

import marketplace
from app.core.pages import page
from app.database.connection import db

router = APIRouter()
SEARCH_SORTS = {
    "newest": ("ใหม่ล่าสุด", "cars.id DESC"),
    "price_asc": ("ราคา ต่ำไปสูง", "cars.price ASC, cars.id DESC"),
    "price_desc": ("ราคา สูงไปต่ำ", "cars.price DESC, cars.id DESC"),
    "year_desc": ("ปี ใหม่ไปเก่า", "cars.year DESC, cars.id DESC"),
    "mileage_asc": ("เลขไมล์ น้อยไปมาก", "cars.mileage ASC, cars.id DESC"),
}


@router.get("/")
def home(
    request: Request,
    q: str = "",
    brand: str = "",
    max_price: str = "",
    sort: str = "newest",
    province: str = "",
    sale_status: str = "",
    p: int = 1,
):
    sort = sort if sort in SEARCH_SORTS else "newest"
    budget, error = parse_budget(max_price)
    sql = "SELECT cars.*, users.name AS seller,users.seller_verified FROM cars JOIN users ON users.id=cars.user_id WHERE cars.is_visible=1 AND users.is_active=1"
    args = []
    for term in q.split()[:12]:
        sql += " AND COALESCE(NULLIF(cars.search_text,''),normalize(cars.brand || ' ' || cars.model || ' ' || cars.trim)) LIKE ? ESCAPE '\\'"
        args.append(
            "%"
            + marketplace.normalize(term)
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
            + "%"
        )
    if brand:
        sql += " AND normalize(cars.brand)=?"
        args.append(marketplace.normalize(brand))
    if province:
        sql += " AND cars.province=?"
        args.append(
            "กรุงเทพมหานคร" if province in ("กทม", "กทม.", "กรุงเทพ", "กรุงเทพฯ") else province.strip()
        )
    if sale_status in marketplace.STATUSES:
        sql += " AND cars.sale_status=?"
        args.append(sale_status)
    else:
        sale_status = ""
        sql += " AND cars.sale_status!='sold'"
    if budget > 0:
        sql += " AND cars.price<=?"
        args.append(budget)
    p = max(1, min(p, 1000000))
    sql += " ORDER BY " + SEARCH_SORTS[sort][1] + " LIMIT 101 OFFSET ?"
    args.append((p - 1) * 100)
    with db() as c:
        c.create_function("normalize", 1, marketplace.normalize)
        cars = c.execute(sql, args).fetchall()
        provinces = [
            r[0]
            for r in c.execute(
                "SELECT DISTINCT province FROM cars JOIN users ON users.id=cars.user_id WHERE province!='' AND is_visible=1 AND is_active=1 ORDER BY province"
            )
        ]

    filters = {
        "q": q,
        "brand": brand,
        "max_price": max_price,
        "sort": sort,
        "province": province,
        "sale_status": sale_status,
    }

    def link(number):
        return "/?" + urlencode({**filters, "p": number}) + "#car-search"

    return page(
        request,
        "index.html",
        previous=link(p - 1) if p > 1 else "",
        following=link(p + 1) if len(cars) > 100 else "",
        number=p,
        cars=[] if error else cars[:100],
        error=error,
        sort_options=SEARCH_SORTS,
        provinces=provinces,
        **filters,
        **search_controls(filters, budget, error),
    )


def parse_budget(value):
    value = str(value).strip()
    if not value:
        return 0, ""
    if not value.isascii() or not value.isdigit() or len(value) > 9 or int(value) > 100000000:
        return 0, "กรุณากรอกงบเป็นจำนวนเต็มตั้งแต่ 0 ถึง 100,000,000 บาท หรือเว้นว่างเพื่อไม่จำกัดงบ"
    return int(value), ""


def search_controls(values, budget, error):
    filters = []
    for key, label in [
        ("q", "ชื่อรถ"),
        ("brand", "ยี่ห้อ"),
        ("max_price", "งบ"),
        ("province", "จังหวัด"),
        ("sale_status", "สถานะ"),
    ]:
        value = values[key]
        if not value.strip() or (key == "max_price" and not error and budget == 0):
            continue
        caption = (
            f"ไม่เกิน {budget:,} บาท"
            if key == "max_price" and not error
            else f"{label}: {marketplace.STATUSES.get(value, value) if key == 'sale_status' else value}"
        )
        remaining = {k: v for k, v in values.items() if k != key and v}
        filters.append({"key": key, "label": caption, "remove_url": "/?" + urlencode(remaining)})
    return {
        "active_filters": filters,
        "clear_filters_url": "/?" + urlencode({"sort": values["sort"]}),
    }


@router.get("/search/google")
def google_search(request: Request, q: str = "", brand: str = "", max_price: str = ""):
    budget, error = parse_budget(max_price)
    if error:
        return home(request, q, brand, max_price)
    terms = ["รถมือสอง"]
    for value in (brand, q):
        value = " ".join(value.split())[:150]
        if value:
            terms.append(value)
    if budget > 0:
        terms.append(f"งบไม่เกิน {budget:,} บาท")
    return RedirectResponse(
        "https://www.google.com/search?" + urlencode({"q": " ".join(terms), "hl": "th"}),
        status_code=303,
        headers={"X-Robots-Tag": "noindex, follow"},
    )
