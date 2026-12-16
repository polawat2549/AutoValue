import json

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from admin_support import record as audit_record
from app.config import MODELS
from app.core.pages import page
from app.core.security import redirect, require_csrf, require_user
from app.database.connection import db
from app.modules.cars.repository import car_specs
from app.services.storage_service import media_file, save_image, write_media

router = APIRouter()


def owned_car(request, car_id):
    user = require_user(request)
    with db() as c:
        car = c.execute(
            "SELECT * FROM cars WHERE id=? AND user_id=?", (car_id, user["id"])
        ).fetchone()
    if not car:
        raise HTTPException(404, "ไม่พบรถของคุณ")
    return car


@router.get("/cars/{car_id}/media")
def media_page(request: Request, car_id: int):

    car = owned_car(request, car_id)
    with db() as c:
        photos = c.execute(
            "SELECT * FROM car_photos WHERE car_id=? ORDER BY id", (car_id,)
        ).fetchall()
    return page(request, "media.html", car=car, photos=photos, specs=car_specs(car))


@router.post("/cars/{car_id}/specs")
def save_specs(
    request: Request,
    car_id: int,
    csrf: str = Form(...),
    transmission: str = Form(""),
    fuel: str = Form(""),
    engine: str = Form(""),
    color: str = Form(""),
    body: str = Form(""),
    seats: str = Form(""),
    features: str = Form(""),
    service: str = Form(""),
):

    require_csrf(request, csrf)
    old = owned_car(request, car_id)
    values = locals()
    specs = {
        key: values[key].strip()[:1000]
        for key in (
            "transmission",
            "fuel",
            "engine",
            "color",
            "body",
            "seats",
            "features",
            "service",
        )
    }
    with db() as c:
        c.execute(
            "UPDATE cars SET specs=?,review_status='pending' WHERE id=?",
            (json.dumps(specs, ensure_ascii=False), car_id),
        )
        audit_record(
            c,
            require_user(request),
            "แก้ไขรายละเอียดรถ",
            "cars",
            car_id,
            old,
            c.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone(),
        )
    return redirect(f"/cars/{car_id}/media")


@router.post("/cars/{car_id}/photos")
def add_photos(
    request: Request, car_id: int, csrf: str = Form(...), photos: list[UploadFile] = File(...)
):
    require_csrf(request, csrf)
    old = owned_car(request, car_id)
    if not 1 <= len(photos) <= 20:
        raise HTTPException(400, "อัปโหลดครั้งละ 1–20 รูป")
    paths = []
    try:
        for photo in photos:
            if not photo.filename:
                raise HTTPException(400, "กรุณาเลือกไฟล์รูปภาพ")
            paths.append(save_image(photo))
        with db() as c:
            count = c.execute(
                "SELECT count(*) FROM car_photos WHERE car_id=?", (car_id,)
            ).fetchone()[0]
            if count + len(paths) > 120:
                raise HTTPException(400, "เก็บได้สูงสุด 120 รูปต่อคัน")
            c.executemany(
                "INSERT INTO car_photos(car_id,path) VALUES(?,?)",
                [(car_id, path) for path in paths],
            )
            c.execute(
                "UPDATE cars SET image=CASE WHEN image='' THEN ? ELSE image END, review_status='pending' WHERE id=?",
                (paths[0], car_id),
            )
            audit_record(
                c,
                require_user(request),
                "เพิ่มรูปภาพรถ",
                "cars",
                car_id,
                dict(image=old["image"]),
                dict(added_paths=paths),
            )
    except Exception:
        for path in paths:
            media_file(path).unlink(missing_ok=True)
        raise
    return redirect(f"/cars/{car_id}/media")


@router.post("/cars/{car_id}/photos/{photo_id}/delete")
def remove_photo(request: Request, car_id: int, photo_id: int, csrf: str = Form(...)):
    require_csrf(request, csrf)
    owned_car(request, car_id)
    with db() as c:
        photo = c.execute(
            "SELECT path FROM car_photos WHERE id=? AND car_id=?", (photo_id, car_id)
        ).fetchone()
        if not photo:
            raise HTTPException(404)
        audit_record(
            c, require_user(request), "นำรูปออกจากประกาศ", "car_photos", photo_id, dict(photo), None
        )
        c.execute("UPDATE cars SET review_status='pending' WHERE id=?", (car_id,))
        c.execute("DELETE FROM car_photos WHERE id=?", (photo_id,))
        next_photo = c.execute(
            "SELECT path FROM car_photos WHERE car_id=? ORDER BY id LIMIT 1", (car_id,)
        ).fetchone()
        c.execute(
            "UPDATE cars SET image=? WHERE id=? AND image=?",
            (next_photo["path"] if next_photo else "", car_id, photo["path"]),
        )
    # Keep file bytes for backups; the deleted photo is no longer linked.
    return redirect(f"/cars/{car_id}/media")


@router.post("/cars/{car_id}/model")
def add_model(request: Request, car_id: int, csrf: str = Form(...), model: UploadFile = File(...)):
    import struct

    require_csrf(request, csrf)
    old = owned_car(request, car_id)
    data = model.file.read(50 * 1024 * 1024 + 1)
    try:
        if len(data) > 50 * 1024 * 1024 or len(data) < 20:
            raise ValueError()
        magic, version, length = struct.unpack_from("<4sII", data)
        if magic != b"glTF" or version != 2 or length != len(data):
            raise ValueError()
        size, kind = struct.unpack_from("<II", data, 12)
        if kind != 0x4E4F534A or 20 + size > len(data):
            raise ValueError()
        doc = json.loads(data[20 : 20 + size])
        if doc.get("asset", {}).get("version") != "2.0" or not doc.get("meshes"):
            raise ValueError()
        # Accept embedded resources only, to avoid network requests from uploads.
        if any("uri" in r for group in ("buffers", "images") for r in doc.get(group, [])):
            raise ValueError()
        if doc.get("extensionsRequired"):
            raise ValueError()
        offset = 20 + size
        while offset < len(data):
            chunk_size, _ = struct.unpack_from("<II", data, offset)
            offset += 8 + chunk_size
        if offset != len(data):
            raise ValueError()
    except (ValueError, TypeError, AttributeError, struct.error):
        raise HTTPException(
            400, "ต้องเป็น GLB 2.0 แบบฝัง texture ไม่มี external URI หรือส่วนขยายบังคับ ขนาดไม่เกิน 50 MB"
        )
    path = write_media(MODELS, data, ".glb")
    try:
        with db() as c:
            c.execute(
                "UPDATE cars SET model_path=?,review_status='pending' WHERE id=?",
                ("/static/models/" + path.name, car_id),
            )
            audit_record(
                c,
                require_user(request),
                "เพิ่มโมเดลรถ",
                "cars",
                car_id,
                dict(model_path=old["model_path"]),
                dict(model_path="/static/models/" + path.name),
            )
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return redirect(f"/cars/{car_id}")


@router.get("/cars/{car_id}/photos.zip")
def export_photos(request: Request, car_id: int):
    import io
    import zipfile

    from fastapi.responses import Response

    owned_car(request, car_id)
    with db() as c:
        photos = c.execute(
            "SELECT path FROM car_photos WHERE car_id=? ORDER BY id", (car_id,)
        ).fetchall()
    if not photos:
        raise HTTPException(400, "ยังไม่มีรูปถ่าย")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as z:
        for i, photo in enumerate(photos):
            path = media_file(photo["path"])
            if path.is_file():
                z.write(path, f"{i + 1:03d}{path.suffix}")
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="car_{car_id}_photos.zip"'},
    )
