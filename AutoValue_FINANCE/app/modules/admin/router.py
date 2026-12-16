"""Authenticated administration; registration never grants an administrator role."""

from fastapi import Form, HTTPException, Query, Request

from admin_support import admin_only, record
from data_tools import VEHICLE_COLUMNS, car_duplicate, vehicle


def install(app, db, page, require_user, require_csrf, redirect):
    require_admin = admin_only(require_user)

    @app.get("/admin")
    def admin_home(
        request: Request,
        q: str = Query("", max_length=200),
        status: str = "all",
        p: int = Query(1, ge=1),
        saved: int = 0,
    ):
        require_admin(request)
        if status not in ("all", "pending", "reviewed", "hidden"):
            raise HTTPException(400, "สถานะไม่ถูกต้อง")
        clauses, args = [], []
        if q.strip():
            clauses.append(
                "(cars.brand LIKE ? OR cars.model LIKE ? OR users.name LIKE ? OR CAST(cars.id AS TEXT)=?)"
            )
            args.extend(["%" + q.strip() + "%"] * 3 + [q.strip()])
        if status == "hidden":
            clauses.append("cars.is_visible=0")
        elif status != "all":
            clauses.append("cars.review_status=?")
            args.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with db() as c:
            counts = {
                key: c.execute(sql).fetchone()[0]
                for key, sql in {
                    "cars": "SELECT COUNT(*) FROM cars",
                    "users": "SELECT COUNT(*) FROM users",
                    "pending": "SELECT COUNT(*) FROM cars WHERE review_status='pending'",
                    "reviewed": "SELECT COUNT(*) FROM cars WHERE review_status='reviewed'",
                    "hidden": "SELECT COUNT(*) FROM cars WHERE is_visible=0",
                }.items()
            }
            total = c.execute(
                "SELECT COUNT(*) FROM cars JOIN users ON users.id=cars.user_id" + where, args
            ).fetchone()[0]
            pages = max(1, (total + 19) // 20)
            p = min(p, pages)
            cars = c.execute(
                "SELECT cars.*, users.name AS seller FROM cars JOIN users ON users.id=cars.user_id"
                + where
                + " ORDER BY cars.id DESC LIMIT 20 OFFSET ?",
                [*args, (p - 1) * 20],
            ).fetchall()

        return page(
            request,
            "admin.html",
            cars=cars,
            counts=counts,
            total=total,
            q=q,
            status=status,
            p=p,
            pages=pages,
            saved=bool(saved),
        )

    @app.get("/admin/cars/new")
    def admin_new(request: Request):
        require_admin(request)
        return page(request, "admin_car.html", car=None, error="")

    @app.get("/admin/cars/{car_id}/edit")
    def admin_edit(request: Request, car_id: int):
        require_admin(request)
        with db() as c:
            car = c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
        if not car:
            raise HTTPException(404, "ไม่พบประกาศรถ")
        return page(request, "admin_car.html", car=car, error="")

    @app.post("/admin/cars/save")
    def admin_save(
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
        duplicate_ack: bool = Form(False),
    ):
        user = require_admin(request)
        require_csrf(request, csrf)
        car = dict(
            id=car_id,
            brand=brand,
            model=model,
            trim=trim,
            year=year,
            mileage=mileage,
            price=price,
            description=description,
        )
        try:
            if max(len(brand), len(model), len(trim)) > 100 or len(description) > 3000:
                raise ValueError
            data = vehicle(car)
        except ValueError:
            return page(
                request,
                "admin_car.html",
                car=car,
                error="กรุณาตรวจข้อมูลรถ ปี ราคา และเลขไมล์ ชื่อยี่ห้อ/รุ่นไม่เกิน 100 ตัวอักษร และรายละเอียดไม่เกิน 3,000 ตัวอักษร",
            )
        vals = (*[data[k] for k in VEHICLE_COLUMNS], description)
        with db() as c:
            old = None
            if car_id:
                old = c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
                if not old:
                    raise HTTPException(404, "ไม่พบประกาศรถ")
            owner_id = old["user_id"] if old else user["id"]
            duplicate = car_duplicate(c, data, owner_id, car_id)
            if duplicate and not duplicate_ack:
                return page(
                    request,
                    "admin_car.html",
                    car=car,
                    error=f"มีประกาศข้อมูลตรงกัน #{duplicate['id']} โปรดตรวจสอบหรือยืนยันว่าเป็นรถคนละคัน",
                    duplicate_warning=True,
                )
            if old:
                c.execute(
                    "UPDATE cars SET brand=?,model=?,trim=?,year=?,mileage=?,price=?,description=?,review_status='pending',inspected=0 WHERE id=?",
                    (*vals, car_id),
                )
                saved_id = car_id
            else:
                saved_id = c.execute(
                    "INSERT INTO cars(brand,model,trim,year,mileage,price,description,user_id) VALUES(?,?,?,?,?,?,?,?)",
                    (*vals, owner_id),
                ).lastrowid
            current = c.execute("SELECT * FROM cars WHERE id=?", (saved_id,)).fetchone()
            record(
                c,
                user,
                "แก้ไขประกาศ" if car_id else "เพิ่มประกาศ",
                "cars",
                saved_id,
                old,
                current,
            )
        return redirect("/admin?saved=1")

    @app.post("/admin/cars/{car_id}/review")
    def admin_review(request: Request, car_id: int, csrf: str = Form(...), status: str = Form(...)):
        user = require_admin(request)
        require_csrf(request, csrf)
        if status not in ("pending", "reviewed"):
            raise HTTPException(400, "สถานะไม่ถูกต้อง")
        with db() as c:
            old = c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
            if not old:
                raise HTTPException(404, "ไม่พบประกาศรถ")
            c.execute("UPDATE cars SET review_status=? WHERE id=?", (status, car_id))
            current = c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
            record(c, user, "เปลี่ยนสถานะตรวจข้อมูล", "cars", car_id, old, current)
        return redirect("/admin?saved=1")
