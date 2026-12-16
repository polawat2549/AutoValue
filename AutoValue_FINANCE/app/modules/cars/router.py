from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

import marketplace
from admin_support import record as audit_record
from app.core.pages import page
from app.core.security import redirect, require_csrf, require_user, user_for
from app.database.connection import db
from app.modules.cars.repository import car_specs
from app.modules.valuation.router import estimate
from app.services import views
from app.services.storage_service import media_file, save_image
from data_tools import VEHICLE_COLUMNS, car_duplicate, vehicle

router = APIRouter()


@router.get("/garage")
@router.get("/dashboard")
def dashboard(request: Request):
    user = require_user(request)
    views.flush()
    with db() as c:
        cars = c.execute(
            "SELECT cars.*,(SELECT COUNT(*) FROM favorites WHERE car_id=cars.id) AS saves FROM cars WHERE user_id=? ORDER BY id DESC",
            (user["id"],),
        ).fetchall()
    from app.services.email_service import smtp_settings

    try:
        smtp_settings()
        mail_ready = True
    except RuntimeError:
        mail_ready = False
    return page(request, "dashboard.html", cars=cars, mail_ready=mail_ready)


@router.get("/cars/new")
def new_car(request: Request):
    require_user(request)
    return page(request, "car_form.html", car=None, error="")


@router.get("/cars/{car_id}/edit")
def edit_car(request: Request, car_id: int):
    user = require_user(request)
    with db() as c:
        car = c.execute(
            "SELECT * FROM cars WHERE id=? AND user_id=?", (car_id, user["id"])
        ).fetchone()
    if not car:
        raise HTTPException(404)
    return page(request, "car_form.html", car=car, error="")


@router.post("/cars/save")
def save_car(
    request: Request,
    csrf: str = Form(...),
    car_id: int = Form(0),
    brand: str = Form(...),
    model: str = Form(...),
    trim: str = Form(""),
    year: int = Form(...),
    mileage: int = Form(...),
    price: int = Form(...),
    description: str = Form(""),
    accident_free: bool = Form(False),
    original_paint: bool = Form(False),
    image: UploadFile | None = File(None),
    duplicate_ack: bool = Form(False),
    province: str = Form(""),
    phone: str = Form(""),
    line_id: str = Form(""),
    seller_type: str = Form(""),
    sale_status: str = Form("available"),
):
    require_csrf(request, csrf)
    user = require_user(request)

    submitted = dict(
        id=car_id,
        brand=brand,
        model=model,
        trim=trim,
        year=year,
        mileage=mileage,
        price=price,
        description=description,
        accident_free=accident_free,
        original_paint=original_paint,
        province=province,
        phone=phone,
        line_id=line_id,
        seller_type=seller_type,
        sale_status=sale_status,
    )
    try:
        details = marketplace.listing_fields(province, phone, line_id, seller_type, sale_status)
        data = vehicle(submitted)
    except ValueError as error:
        return page(request, "car_form.html", car=submitted, error=str(error))
    new_image = ""
    try:
        with db() as c:
            old = (
                c.execute(
                    "SELECT * FROM cars WHERE id=? AND user_id=?", (car_id, user["id"])
                ).fetchone()
                if car_id
                else None
            )
            if car_id and not old:
                raise HTTPException(404)
            duplicate = car_duplicate(c, data, user["id"], car_id)
            if duplicate and not duplicate_ack:
                return page(
                    request,
                    "car_form.html",
                    car=submitted,
                    error="พบประกาศของคุณที่มีข้อมูลตรงกัน #"
                    + str(duplicate["id"])
                    + " กรุณาตรวจสอบหรือยืนยันว่าเป็นรถคนละคัน",
                    duplicate_warning=True,
                )
            new_image = save_image(image)
            vals = (
                *[data[k] for k in VEHICLE_COLUMNS],
                description[:3000],
                int(accident_free),
                int(original_paint),
                new_image or (old["image"] if old else ""),
            )
            if old:
                c.execute(
                    "UPDATE cars SET brand=?,model=?,trim=?,year=?,mileage=?,price=?,description=?,accident_free=?,original_paint=?,image=?,inspected=0,review_status='pending' WHERE id=? AND user_id=?",
                    (*vals, car_id, user["id"]),
                )
                saved_id = car_id
            else:
                saved_id = c.execute(
                    "INSERT INTO cars(brand,model,trim,year,mileage,price,description,accident_free,original_paint,image,user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (*vals, user["id"]),
                ).lastrowid
            c.execute(
                "UPDATE cars SET province=?,phone=?,line_id=?,seller_type=?,sale_status=?, search_text=? WHERE id=?",
                (
                    *details,
                    marketplace.normalize(data["brand"] + data["model"] + data["trim"]),
                    saved_id,
                ),
            )
            current = c.execute("SELECT * FROM cars WHERE id=?", (saved_id,)).fetchone()
            audit_record(
                c, user, "แก้ไขประกาศ" if old else "เพิ่มประกาศ", "cars", saved_id, old, current
            )
    except BaseException:
        if new_image:
            media_file(new_image).unlink(missing_ok=True)
        raise
    return redirect("/dashboard")


@router.post("/cars/{car_id}/delete")
def delete_car(request: Request, car_id: int, csrf: str = Form(...)):
    require_csrf(request, csrf)
    user = require_user(request)
    with db() as c:
        old = c.execute(
            "SELECT * FROM cars WHERE id=? AND user_id=?", (car_id, user["id"])
        ).fetchone()
        if old:
            audit_record(c, user, "ลบประกาศ", "cars", car_id, old, None)
            c.execute("DELETE FROM cars WHERE id=? AND user_id=?", (car_id, user["id"]))
    return redirect("/dashboard")


@router.get("/cars/{car_id}")
def car_detail(request: Request, car_id: int):
    viewer = user_for(request)
    with db() as c:
        car = c.execute(
            """SELECT cars.*, users.name AS seller, users.seller_verified,
                      users.email AS seller_email, users.is_active AS seller_active
               FROM cars JOIN users ON users.id=cars.user_id WHERE cars.id=?""",
            (car_id,),
        ).fetchone()
        if not car:
            raise HTTPException(404)
        can_manage = viewer and (viewer["is_admin"] or viewer["id"] == car["user_id"])
        if not can_manage and not (car["is_visible"] and car["seller_active"]):
            raise HTTPException(404, "ประกาศนี้ไม่เปิดให้เข้าชม")
        photos = c.execute(
            "SELECT * FROM car_photos WHERE car_id=? ORDER BY id", (car_id,)
        ).fetchall()
    if not can_manage:
        views.visit(car_id)
    try:
        valuation = estimate(car["brand"], car["model"], car["year"], car["mileage"], car["trim"])
    except HTTPException:
        valuation = {"available": False}
    return page(
        request, "detail.html", car=car, photos=photos, specs=car_specs(car), valuation=valuation
    )
