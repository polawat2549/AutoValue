import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from fastapi import Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from admin_support import admin_only, record
from data_tools import COMPARABLE_COLUMNS


class LocalRequestGate:
    """Allow concurrent requests; admit restore only when it is the sole request."""

    def __init__(self, app):
        self.app = app
        self.lock = Lock()
        self.active = 0
        self.restoring = False

    @contextmanager
    def restore(self):
        with self.lock:
            if self.restoring or self.active != 1:
                raise HTTPException(409, "ยังมีคำขออื่นทำงานอยู่ กรุณาลองกู้คืนอีกครั้งเมื่อคำขอเหล่านั้นเสร็จ")
            self.restoring = True
        try:
            yield
        finally:
            with self.lock:
                self.restoring = False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        with self.lock:
            admitted = not self.restoring
            if admitted:
                self.active += 1
        if not admitted:
            response = Response(
                "กำลังกู้คืนฐานข้อมูล กรุณาลองใหม่", status_code=503, headers={"Retry-After": "5"}
            )
            return await response(scope, receive, send)
        scope["autovalue.request_gate"] = self
        try:
            await self.app(scope, receive, send)
        finally:
            with self.lock:
                self.active -= 1


def validate_comparable(row):
    def text(key, limit=150):
        value = (row.get(key) or "").strip()
        if len(value) > limit:
            raise ValueError("ข้อความยาวเกินกำหนด: " + key)
        return value

    data = {key: text(key) for key in ("brand", "model", "trim", "source")}
    data["source_url"] = text("source_url", 2000)
    if not all(data[key] for key in ("brand", "model", "source")):
        raise ValueError("ต้องระบุยี่ห้อ รุ่น และแหล่งข้อมูล")
    for key, low, high in [
        ("year", 1980, datetime.now().year + 1),
        ("mileage", 0, 2000000),
        ("price", 1000, 100000000),
    ]:
        try:
            value = int(row.get(key, ""))
        except (ValueError, TypeError):
            raise ValueError("ต้องเป็นจำนวนเต็ม: " + key)
        if not low <= value <= high:
            raise ValueError("ค่าอยู่นอกช่วงที่กำหนด: " + key)
        data[key] = value
    url = data["source_url"]
    if url:
        parsed = urlsplit(url)
        try:
            _ = parsed.port
        except ValueError:
            raise ValueError("ลิงก์ต้นทางไม่ถูกต้อง")
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or any(ch.isspace() for ch in url)
        ):
            raise ValueError("ลิงก์ต้นทางต้องเป็น http/https ที่ไม่มีชื่อผู้ใช้หรือรหัสผ่าน")
    elif data["source"].lower() not in ("demo", "sample", "ตัวอย่าง"):
        raise ValueError("ข้อมูลจริงต้องมีลิงก์ต้นทาง")
    return data


def duplicate(c, row, exclude=0):
    if row["source_url"]:
        return c.execute(
            "SELECT id FROM comparables WHERE source_url=? AND id!=?", (row["source_url"], exclude)
        ).fetchone()
    return c.execute(
        "SELECT id FROM comparables WHERE lower(brand)=lower(?) AND lower(model)=lower(?) AND lower(trim)=lower(?) AND year=? AND mileage=? AND price=? AND lower(source)=lower(?) AND id!=?",
        (*[row[key] for key in COMPARABLE_COLUMNS[:-1]], exclude),
    ).fetchone()


def install(app, db, page, require_user, require_csrf, redirect, database):
    database = Path(database)
    backup_dir = database.parent / "backups"
    app.add_middleware(LocalRequestGate)

    @app.exception_handler(HTTPException)
    def admin_http_error(request: Request, error: HTTPException):
        if request.url.path.startswith("/admin"):
            response = page(
                request, "admin_error.html", code=error.status_code, message=str(error.detail)
            )
            response.status_code = error.status_code
            return response
        from fastapi.responses import JSONResponse

        return JSONResponse(
            {"detail": error.detail}, status_code=error.status_code, headers=error.headers
        )

    admin = admin_only(require_user)

    def confirm(request, title, text, action, fields, phrase):
        return page(
            request,
            "admin_confirm.html",
            title=title,
            explanation=text,
            action=action,
            fields=fields,
            phrase=phrase,
        )

    def backup_path(name):
        if (
            not name
            or Path(name).name != name
            or "/" in name
            or "\\" in name
            or not name.endswith(".db")
        ):
            raise HTTPException(400, "ชื่อไฟล์สำรองไม่ถูกต้อง")
        target = (backup_dir / name).resolve()
        if target.parent != backup_dir.resolve() or not target.is_file():
            raise HTTPException(404, "ไม่พบไฟล์สำรอง")
        return target

    @app.get("/admin/cars/{car_id}/moderate")
    def moderation(request: Request, car_id: int):
        admin(request)
        with db() as c:
            car = c.execute(
                "SELECT cars.*,users.name AS seller FROM cars JOIN users ON users.id=cars.user_id WHERE cars.id=?",
                (car_id,),
            ).fetchone()
            photos = c.execute(
                "SELECT path FROM car_photos WHERE car_id=? ORDER BY id LIMIT 120", (car_id,)
            ).fetchall()
        if not car:
            raise HTTPException(404, "ไม่พบประกาศ")
        return page(request, "admin_moderate.html", car=car, photos=photos)

    @app.post("/admin/cars/{car_id}/moderate")
    def save_moderation(
        request: Request,
        car_id: int,
        csrf: str = Form(...),
        status: str = Form(...),
        note: str = Form(""),
        visibility: str = Form(...),
        reason: str = Form(""),
    ):
        user = admin(request)
        require_csrf(request, csrf)
        if (
            status not in ("pending", "reviewed")
            or visibility not in ("visible", "hidden")
            or len(note) > 2000
            or len(reason) > 1000
            or (visibility == "hidden" and not reason.strip())
        ):
            raise HTTPException(
                400,
                "กรุณาระบุสถานะและเหตุผลเมื่อซ่อนประกาศ (หมายเหตุไม่เกิน 2,000 ตัวอักษร เหตุผลไม่เกิน 1,000 ตัวอักษร)",
            )
        with db() as c:
            old = c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
            if not old:
                raise HTTPException(404, "ไม่พบประกาศ")
            c.execute(
                "UPDATE cars SET review_status=?,review_note=?,is_visible=?,hidden_reason=? WHERE id=?",
                (
                    status,
                    note.strip(),
                    int(visibility == "visible"),
                    reason.strip() if visibility == "hidden" else "",
                    car_id,
                ),
            )
            current = c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
            record(c, user, "ตรวจและแสดง/ซ่อนประกาศ", "cars", car_id, old, current)
        return redirect("/admin?saved=1")

    @app.get("/admin/users")
    def members(
        request: Request,
        q: str = Query("", max_length=200),
        p: int = Query(1, ge=1),
        saved: int = 0,
    ):
        admin(request)
        where = " WHERE users.name LIKE ? OR users.email LIKE ?"
        args = ["%" + q.strip() + "%"] * 2
        with db() as c:
            total = c.execute("SELECT COUNT(*) FROM users" + where, args).fetchone()[0]
            pages = max(1, (total + 19) // 20)
            p = min(p, pages)
            users = c.execute(
                "SELECT users.id,users.name,users.email,users.is_admin,users.is_active,users.created_at,(SELECT COUNT(*) FROM cars WHERE user_id=users.id) AS car_count FROM users"
                + where
                + " ORDER BY users.id DESC LIMIT 20 OFFSET ?",
                [*args, (p - 1) * 20],
            ).fetchall()
        return page(
            request,
            "admin_users.html",
            members=users,
            q=q,
            p=p,
            pages=pages,
            total=total,
            saved=bool(saved),
        )

    @app.get("/admin/users/{user_id}")
    def member_detail(request: Request, user_id: int):
        admin(request)
        with db() as c:
            member = c.execute(
                "SELECT id,name,email,is_admin,is_active,created_at,seller_verified FROM users WHERE id=?",
                (user_id,),
            ).fetchone()
            cars = c.execute(
                "SELECT id,brand,model,price,is_visible FROM cars WHERE user_id=? ORDER BY id DESC LIMIT 100",
                (user_id,),
            ).fetchall()
        if not member:
            raise HTTPException(404, "ไม่พบสมาชิก")
        return page(request, "admin_user.html", member=member, cars=cars)

    @app.get("/admin/users/{user_id}/change")
    def member_change(request: Request, user_id: int, kind: str, value: int):
        user = admin(request)
        if kind not in ("role", "active") or value not in (0, 1) or user_id == user["id"]:
            raise HTTPException(400, "ไม่สามารถเปลี่ยนสิทธิ์หรือระงับบัญชีตัวเองผ่านหน้านี้")
        with db() as c:
            target = c.execute("SELECT id,email FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            raise HTTPException(404, "ไม่พบสมาชิก")
        label = (
            ("ให้สิทธิ์แอดมิน" if value else "ถอนสิทธิ์แอดมิน")
            if kind == "role"
            else ("เปิดใช้งานสมาชิก" if value else "ระงับสมาชิก")
        )
        return confirm(
            request,
            label,
            "บัญชี "
            + target["email"]
            + " · การเปลี่ยนแปลงจะยกเลิกเซสชันเดิมของบัญชีนี้ การระงับสมาชิกจะซ่อนประกาศของสมาชิกจากผู้เข้าชมด้วย",
            "/admin/users/" + str(user_id) + "/change",
            dict(kind=kind, value=value),
            target["email"],
        )

    @app.post("/admin/users/{user_id}/change")
    def apply_member_change(
        request: Request,
        user_id: int,
        csrf: str = Form(...),
        kind: str = Form(...),
        value: int = Form(...),
        confirmation: str = Form(...),
    ):
        user = admin(request)
        require_csrf(request, csrf)
        if kind not in ("role", "active") or value not in (0, 1) or user_id == user["id"]:
            raise HTTPException(400, "ไม่สามารถเปลี่ยนสิทธิ์หรือระงับบัญชีตัวเองผ่านหน้านี้")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(
                "SELECT id,name,email,is_admin,is_active FROM users WHERE id=?", (user_id,)
            ).fetchone()
            if not old:
                raise HTTPException(404, "ไม่พบสมาชิก")
            if confirmation != old["email"]:
                raise HTTPException(400, "ข้อความยืนยันไม่ตรงกับอีเมลสมาชิก")
            if (
                old["is_admin"]
                and old["is_active"]
                and not value
                and c.execute(
                    "SELECT COUNT(*) FROM users WHERE is_admin=1 AND is_active=1"
                ).fetchone()[0]
                <= 1
            ):
                raise HTTPException(400, "ต้องเหลือแอดมินที่ใช้งานได้อย่างน้อยหนึ่งคน")
            column = "is_admin" if kind == "role" else "is_active"
            c.execute(f"UPDATE users SET {column}=? WHERE id=?", (value, user_id))
            c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            current = c.execute(
                "SELECT id,name,email,is_admin,is_active FROM users WHERE id=?", (user_id,)
            ).fetchone()
            record(
                c,
                user,
                "เปลี่ยนสิทธิ์" if kind == "role" else "เปลี่ยนสถานะสมาชิก",
                "users",
                user_id,
                old,
                current,
            )
        return redirect("/admin/users?saved=1")

    @app.get("/admin/audit")
    def audit(request: Request, q: str = Query("", max_length=200), p: int = Query(1, ge=1)):
        admin(request)
        args = ["%" + q.strip() + "%"] * 3
        where = " WHERE actor_email LIKE ? OR action LIKE ? OR entity_id LIKE ?"
        with db() as c:
            total = c.execute("SELECT COUNT(*) FROM audit_log" + where, args).fetchone()[0]
            pages = max(1, (total + 24) // 25)
            p = min(p, pages)
            logs = c.execute(
                "SELECT * FROM audit_log" + where + " ORDER BY id DESC LIMIT 25 OFFSET ?",
                [*args, (p - 1) * 25],
            ).fetchall()
        events = []
        for row in logs:
            item = dict(row)
            item["before"] = json.dumps(
                json.loads(row["before_json"]), ensure_ascii=False, indent=2
            )
            item["after"] = json.dumps(json.loads(row["after_json"]), ensure_ascii=False, indent=2)
            events.append(item)
        return page(
            request,
            "admin_audit.html",
            events=events,
            q=q,
            p=p,
            pages=pages,
            total=total,
        )

    @app.get("/admin/comparables")
    def comparables(
        request: Request,
        q: str = Query("", max_length=200),
        p: int = Query(1, ge=1),
        saved: int = 0,
    ):
        admin(request)
        where = " WHERE brand LIKE ? OR model LIKE ? OR source LIKE ?"
        args = ["%" + q.strip() + "%"] * 3
        with db() as c:
            total = c.execute("SELECT COUNT(*) FROM comparables" + where, args).fetchone()[0]
            pages = max(1, (total + 24) // 25)
            p = min(p, pages)
            rows = c.execute(
                "SELECT * FROM comparables" + where + " ORDER BY id DESC LIMIT 25 OFFSET ?",
                [*args, (p - 1) * 25],
            ).fetchall()
            duplicates = c.execute(
                "SELECT MIN(id) AS example,COUNT(*) AS count,brand,model,source_url FROM comparables GROUP BY CASE WHEN source_url!='' THEN source_url ELSE lower(brand)||'|'||lower(model)||'|'||lower(trim)||'|'||year||'|'||mileage||'|'||price||'|'||lower(source) END HAVING COUNT(*)>1 LIMIT 50"
            ).fetchall()
        return page(
            request,
            "admin_comparables.html",
            rows=rows,
            duplicates=duplicates,
            q=q,
            total=total,
            p=p,
            pages=pages,
            saved=bool(saved),
        )

    @app.get("/admin/comparables/{row_id}/edit")
    def edit_comparable(request: Request, row_id: int):
        admin(request)
        with db() as c:
            row = c.execute("SELECT * FROM comparables WHERE id=?", (row_id,)).fetchone()
        if not row:
            raise HTTPException(404, "ไม่พบข้อมูลราคา")
        return page(request, "admin_comparable.html", row=row, error="")

    @app.post("/admin/comparables/{row_id}/edit")
    async def save_comparable(request: Request, row_id: int):
        user = await run_in_threadpool(admin, request)
        async with request.form() as form:
            return await run_in_threadpool(update_comparable, request, row_id, user, form)

    def update_comparable(request, row_id, user, form):
        require_csrf(request, str(form.get("csrf", "")))
        try:
            data = validate_comparable(dict(form))
        except ValueError as error:
            return page(
                request, "admin_comparable.html", row=dict(form, id=row_id), error=str(error)
            )
        active = int(form.get("is_active") == "yes")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute("SELECT * FROM comparables WHERE id=?", (row_id,)).fetchone()
            if not old:
                raise HTTPException(404, "ไม่พบข้อมูลราคา")
            evidence = c.execute(
                "SELECT * FROM comparable_evidence WHERE comparable_id=?", (row_id,)
            ).fetchone()
            if (
                active
                and evidence
                and (
                    evidence["evidence_kind"] != "direct_verified"
                    or evidence["rights_status"] not in ("licensed", "owner_provided")
                    or evidence["listing_status"] != "available"
                    or not evidence["verified_at"]
                )
            ):
                return page(
                    request,
                    "admin_comparable.html",
                    row=dict(form, id=row_id),
                    error="ข้อมูลอ้างอิงนี้ยังไม่ยืนยันต้นทางและสิทธิ์ จึงยังเปิดใช้ประเมินไม่ได้ กรุณาตรวจด้วย AutoValue Data Quality ก่อน",
                )
            if duplicate(c, data, row_id):
                return page(
                    request,
                    "admin_comparable.html",
                    row=dict(form, id=row_id),
                    error="ข้อมูลซ้ำกับรายการอื่น กรุณาตรวจลิงก์ต้นทางหรือปิดใช้รายการซ้ำแทน",
                )
            c.execute(
                "UPDATE comparables SET brand=?,model=?,trim=?,year=?,mileage=?,price=?,source=?,source_url=?,is_active=? WHERE id=?",
                (*[data[k] for k in COMPARABLE_COLUMNS], active, row_id),
            )
            current = c.execute("SELECT * FROM comparables WHERE id=?", (row_id,)).fetchone()
            record(c, user, "แก้ไขราคาเปรียบเทียบ", "comparables", row_id, old, current)
        return redirect("/admin/comparables?saved=1")

    @app.post("/admin/comparables/{row_id}/disable")
    def disable_comparable(request: Request, row_id: int, csrf: str = Form(...)):
        user = admin(request)
        require_csrf(request, csrf)
        with db() as c:
            old = c.execute("SELECT * FROM comparables WHERE id=?", (row_id,)).fetchone()
            if not old:
                raise HTTPException(404, "ไม่พบข้อมูลราคา")
            c.execute("UPDATE comparables SET is_active=0 WHERE id=?", (row_id,))
            record(c, user, "ปิดใช้ราคาเปรียบเทียบ", "comparables", row_id, old, dict(old, is_active=0))
        return redirect("/admin/comparables?saved=1")

    @app.get("/admin/backups")
    def backups(request: Request, saved: int = 0):
        admin(request)
        files = []
        if backup_dir.is_dir():
            for candidate in backup_dir.glob("*.db"):
                if candidate.is_file() and not candidate.is_symlink():
                    stat = candidate.stat()
                    files.append(
                        dict(
                            name=candidate.name,
                            size=round(stat.st_size / 1024, 1),
                            date=datetime.fromtimestamp(stat.st_mtime, timezone.utc)
                            .astimezone(timezone(timedelta(hours=7)))
                            .strftime("%d/%m/%Y %H:%M"),
                            mtime=stat.st_mtime,
                        )
                    )
        files.sort(key=lambda item: item["mtime"], reverse=True)
        return page(request, "admin_backups.html", backups=files, saved=bool(saved))

    @app.post("/admin/backups/create")
    def create_backup(request: Request, csrf: str = Form(...)):
        user = admin(request)
        require_csrf(request, csrf)
        from database_backup import backup

        saved = backup(database, label="admin_backup")
        with db() as c:
            record(c, user, "สำรองฐานข้อมูล", "backups", saved.name, None, dict(filename=saved.name))
        return redirect("/admin/backups?saved=1")

    @app.get("/admin/backups/{name}/download")
    def download_backup(request: Request, name: str):
        admin(request)
        return FileResponse(
            backup_path(name),
            filename=name,
            media_type="application/octet-stream",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/admin/backups/{name}/restore")
    def confirm_restore(request: Request, name: str):
        admin(request)
        backup_path(name)
        return confirm(
            request,
            "กู้คืนฐานข้อมูล",
            "ข้อมูลปัจจุบันจะถูกแทนที่ด้วยชุดสำรอง ระบบจะสำรองข้อมูลปัจจุบันก่อนเสมอและออกจากระบบทุกบัญชีหลังสำเร็จ รูปภาพ/โมเดลไม่รวมในไฟล์นี้ ใช้ได้กับเซิร์ฟเวอร์ในเครื่องที่รันเพียงหนึ่งกระบวนการ และต้องปิดหน้าดูฐานข้อมูลหรือโปรแกรมอื่นที่กำลังเขียนข้อมูลก่อน",
            "/admin/backups/" + name + "/restore",
            {},
            name,
        )

    @app.post("/admin/backups/{name}/restore")
    def restore_backup(
        request: Request, name: str, csrf: str = Form(...), confirmation: str = Form(...)
    ):
        from database_backup import maintenance

        with maintenance, request.scope["autovalue.request_gate"].restore():
            user = admin(request)
            require_csrf(request, csrf)
            if (
                not request.client
                or request.client.host not in ("127.0.0.1", "::1")
                or os.environ.get("WEB_CONCURRENCY", "1") != "1"
            ):
                raise HTTPException(403, "กู้คืนผ่านเว็บได้เฉพาะเซิร์ฟเวอร์ในเครื่องแบบหนึ่งกระบวนการ")
            if confirmation != name:
                raise HTTPException(400, "กรุณาพิมพ์ชื่อไฟล์สำรองให้ตรงกัน")
            source = backup_path(name)
            from database_backup import backup, validate

            src = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
            try:
                validate(src)
                required = {
                    "users": {"is_admin", "is_active"},
                    "cars": {"review_status", "is_visible", "review_note", "hidden_reason"},
                    "comparables": {"is_active"},
                    "audit_log": {"actor_id", "before_json"},
                    "admin_imports": {"token", "used"},
                }
                for table, columns in required.items():
                    if not columns.issubset(
                        {row[1] for row in src.execute(f"PRAGMA table_info({table})")}
                    ):
                        raise HTTPException(
                            400,
                            "ชุดสำรองนี้เป็นโครงสร้างรุ่นเก่า กรุณาใช้เครื่องมือกู้คืนในเครื่องตามคู่มือ แล้วเปิดเว็บใหม่",
                        )
                with db() as current:
                    for table in (
                        "users",
                        "cars",
                        "comparables",
                        "sessions",
                        "car_photos",
                        "audit_log",
                        "admin_imports",
                        "favorites",
                        "comparable_evidence",
                        "valuation_version",
                        "schema_migrations",
                        "login_attempts",
                        "email_checks",
                    ):
                        current_columns = {
                            row[1] for row in current.execute(f"PRAGMA table_info({table})")
                        }
                        source_columns = {
                            row[1] for row in src.execute(f"PRAGMA table_info({table})")
                        }
                        if not current_columns.issubset(source_columns):
                            raise HTTPException(
                                400, "โครงสร้างชุดสำรองไม่ตรงกับรุ่นนี้ กรุณาใช้เครื่องมือกู้คืนในเครื่อง"
                            )
                if src.execute("PRAGMA foreign_key_check").fetchone():
                    raise HTTPException(400, "ชุดสำรองมีความสัมพันธ์ข้อมูลผิดพลาด กรุณาเลือกไฟล์อื่น")
                restored_user = src.execute(
                    "SELECT id FROM users WHERE email=? AND is_admin=1 AND is_active=1",
                    (user["email"],),
                ).fetchone()
                if not restored_user:
                    raise HTTPException(
                        400, "ชุดสำรองนี้ไม่มีบัญชีแอดมินปัจจุบันที่ใช้งานได้ กรุณาใช้เครื่องมือกู้คืนในเครื่อง"
                    )
                safety = backup(database, label="before_web_restore")
                dest = sqlite3.connect(database, timeout=5)
                try:
                    src.backup(dest)
                    validate(dest)
                    dest.execute("DELETE FROM sessions")
                    dest.execute("DELETE FROM password_reset_codes")
                    dest.execute("DELETE FROM email_checks")
                    from app.modules.valuation.service import calculate
                    from app.services import views

                    calculate.cache_clear()
                    views.clear()
                    dest.execute("DELETE FROM admin_imports")
                    record(
                        dest,
                        dict(id=restored_user[0], email=user["email"]),
                        "กู้คืนฐานข้อมูล",
                        "backups",
                        name,
                        None,
                        dict(restored_from=name, safety_backup=safety.name),
                    )
                    dest.commit()
                except Exception:
                    dest.rollback()
                    rollback = sqlite3.connect(safety.as_uri() + "?mode=ro", uri=True)
                    try:
                        rollback.backup(dest)
                    finally:
                        rollback.close()
                    raise
                finally:
                    dest.close()
            except (sqlite3.Error, ValueError) as error:
                raise HTTPException(400, "กู้คืนไม่สำเร็จ กรุณาตรวจชุดสำรองและคู่มือในเครื่อง") from error
            finally:
                src.close()
        response = redirect("/login")
        response.delete_cookie("session")
        response.delete_cookie("csrf")
        return response
