import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from admin_support import admin_only, record
from app.modules.admin.management import duplicate, validate_comparable
from data_tools import (
    CAR_COLUMNS,
    COMPARABLE_COLUMNS,
    MAX_IMPORT_BYTES,
    VEHICLE_COLUMNS,
    car_duplicate,
    export_csv,
    export_xlsx,
    insert_comparable,
    spreadsheet_rows,
    vehicle,
)


def install(app, db, page, require_user, require_csrf, redirect, database):
    admin = admin_only(require_user)

    @app.get("/admin/data-quality")
    def quality(request: Request):
        admin(request)
        with db() as c:
            issues = c.execute(
                "SELECT id,brand,model,year,mileage,price,description,image FROM cars WHERE trim(brand)='' OR trim(model)='' OR year<1980 OR year>? OR mileage<0 OR mileage>2000000 OR price<1000 OR price>100000000 OR trim(description)='' OR image='' ORDER BY id DESC LIMIT 100",
                (datetime.now().year + 1,),
            ).fetchall()
            duplicates = c.execute(
                "SELECT MIN(id) AS id,GROUP_CONCAT(id) AS ids,brand,model,user_id,year,mileage,price,COUNT(*) AS count FROM cars GROUP BY user_id,lower(trim(brand)),lower(trim(model)),lower(trim(trim)),year,mileage,price HAVING COUNT(*)>1 LIMIT 50"
            ).fetchall()
            sources = c.execute(
                "SELECT source,COUNT(*) AS total,SUM(is_active) AS active,MAX(collected_at) AS latest,SUM(CASE WHEN trim(source_url)='' THEN 1 ELSE 0 END) AS missing_url FROM comparables GROUP BY source ORDER BY source"
            ).fetchall()
            real = c.execute(
                "SELECT COUNT(*) FROM comparables WHERE is_active=1 AND lower(trim(source)) NOT IN ('demo','sample','ตัวอย่าง') AND source_url!=''"
            ).fetchone()[0]
            demo = c.execute(
                "SELECT COUNT(*) FROM comparables WHERE is_active=1 AND lower(trim(source)) IN ('demo','sample','ตัวอย่าง')"
            ).fetchone()[0]
        rows = []
        for car in issues:
            notes = []
            try:
                vehicle(dict(car, trim=""))
            except ValueError as error:
                notes.append(str(error))
            if not car["description"].strip():
                notes.append("ยังไม่มีรายละเอียด")
            if not car["image"]:
                notes.append("ยังไม่มีรูปหลัก")
            rows.append(dict(car=car, notes=notes))
        return page(
            request,
            "data_quality.html",
            issues=rows,
            duplicates=duplicates,
            sources=sources,
            real=real,
            demo=demo,
        )

    @app.get("/admin/cars-transfer")
    def transfer(request: Request):
        admin(request)
        return page(request, "cars_transfer.html")

    def register_imports(path, kind):
        cars = kind == "cars"
        columns = CAR_COLUMNS if cars else COMPARABLE_COLUMNS
        required = set(columns) - {"trim", "description"}
        validate = vehicle if cars else validate_comparable
        key_columns = VEHICLE_COLUMNS if cars else COMPARABLE_COLUMNS[:-1]

        def exists(c, data, user_id):
            return car_duplicate(c, data, user_id) if cars else duplicate(c, data)

        @app.get(path + "/{file}")
        def download(request: Request, file: str):
            admin(request)
            if file not in ("template.csv", "template.xlsx", "export.csv", "export.xlsx"):
                raise HTTPException(404)
            fields = columns
            rows = []
            if file.startswith("export"):
                fields = (
                    ["id", "user_id", *columns, "is_visible", "review_status"]
                    if cars
                    else ["id", *columns, "collected_at", "is_active"]
                )
                with db() as c:
                    rows = c.execute(
                        f"SELECT {','.join(fields)} FROM {kind} ORDER BY id"
                    ).fetchall()
            xlsx = file.endswith(".xlsx")
            filename = f"{kind}-{file}"
            if not cars and file.startswith("export"):
                filename = "comparables.xlsx" if xlsx else "comparables.csv"
            return Response(
                export_xlsx(fields, rows) if xlsx else export_csv(fields, rows),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                if xlsx
                else "text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        @app.post(path + "/preview")
        def preview(
            request: Request,
            csrf: str = Form(...),
            authorized: str = Form(""),
            file: UploadFile = File(...),
        ):
            user = admin(request)
            require_csrf(request, csrf)
            if authorized != "yes":
                raise HTTPException(
                    400, "กรุณายืนยันสิทธิ์ลงประกาศรถในไฟล์นี้" if cars else "กรุณายืนยันว่ามีสิทธิ์ใช้ข้อมูลก่อนนำเข้า"
                )
            raw = file.file.read(MAX_IMPORT_BYTES + 1)
            if len(raw) > MAX_IMPORT_BYTES and not cars:
                raise HTTPException(400, "ไฟล์ CSV ต้องไม่เกิน 2 MB")
            try:
                incoming = spreadsheet_rows(raw, file.filename or "", required)
            except ValueError as error:
                return page(request, "admin_import_error.html", message=str(error), path=path)
            accepted, errors, seen = [], [], set()
            skipped = 0
            with db() as c:
                for number, row in incoming:
                    if not cars and number > 2001:
                        return page(
                            request,
                            "admin_import_error.html",
                            message="นำเข้าได้สูงสุด 2,000 แถวต่อครั้ง",
                            path=path,
                        )
                    try:
                        data = validate(row)
                        key = data.get("source_url") or tuple(
                            str(data[k]).lower() for k in key_columns
                        )
                        if key in seen or exists(c, data, user["id"]):
                            skipped += 1
                            continue
                        seen.add(key)
                        accepted.append(data)
                    except (ValueError, TypeError) as error:
                        errors.append(dict(line=number, message=str(error)))
                token = secrets.token_urlsafe(32)
                now = datetime.now(timezone.utc)
                c.execute("DELETE FROM admin_imports WHERE expires_at<?", (now.isoformat(),))
                c.execute(
                    "INSERT INTO admin_imports(token,actor_id,rows_json,expires_at,kind) VALUES(?,?,?,?,?)",
                    (
                        token,
                        user["id"],
                        json.dumps(accepted, ensure_ascii=False),
                        (now + timedelta(hours=1)).isoformat(),
                        kind,
                    ),
                )
            return page(
                request,
                "cars_import.html" if cars else "admin_import.html",
                accepted=accepted[:20],
                accepted_count=len(accepted),
                errors=errors[:50],
                error_count=len(errors),
                skipped=skipped,
                token=token,
                path=path,
            )

        @app.post(path + "/commit")
        def commit(request: Request, csrf: str = Form(...), token: str = Form(...)):
            user = admin(request)
            require_csrf(request, csrf)
            ids = []
            skipped = 0
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                staged = c.execute(
                    """SELECT rows_json FROM admin_imports WHERE token=? AND actor_id=?
                       AND kind=? AND used=0 AND expires_at>?""",
                    (token, user["id"], kind, datetime.now(timezone.utc).isoformat()),
                ).fetchone()
                if not staged:
                    raise HTTPException(
                        400, "รายการนำเข้าหมดอายุ ถูกใช้แล้ว หรือไม่ใช่ของบัญชีนี้ กรุณาเลือกไฟล์ใหม่"
                    )
                for row in json.loads(staged["rows_json"]):
                    data = validate(row)
                    if exists(c, data, user["id"]):
                        skipped += 1
                        continue
                    if cars:
                        row_id = c.execute(
                            "INSERT INTO cars(brand,model,trim,year,mileage,price,description,user_id) VALUES(?,?,?,?,?,?,?,?)",
                            (*[data[k] for k in columns], user["id"]),
                        ).lastrowid
                    else:
                        row_id = insert_comparable(c, data)
                    ids.append(row_id)
                    current = c.execute(f"SELECT * FROM {kind} WHERE id=?", (row_id,)).fetchone()
                    action = "นำเข้าประกาศรถ" if cars else "เพิ่มราคาเปรียบเทียบจากไฟล์"
                    record(c, user, action, kind, row_id, None, current)
                c.execute("UPDATE admin_imports SET used=1 WHERE token=?", (token,))
                if not cars:
                    record(
                        c,
                        user,
                        "นำเข้าราคาเปรียบเทียบ",
                        kind,
                        "import",
                        None,
                        dict(
                            inserted_ids=ids,
                            inserted=len(ids),
                            skipped=skipped,
                            rights_confirmed_by_importer=True,
                        ),
                    )
            return page(
                request,
                "cars_import_done.html" if cars else "admin_import_done.html",
                inserted=len(ids),
                skipped=skipped,
            )

    register_imports("/admin/cars-transfer", "cars")
    register_imports("/admin/comparables", "comparables")
