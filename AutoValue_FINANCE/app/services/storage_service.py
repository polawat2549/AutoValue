import shutil
import uuid
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from PIL import Image

from app.config import (
    MEDIA_LIMIT_BYTES,
    MEDIA_RESERVE_BYTES,
    MODELS,
    UPLOAD,
)
from app.database.connection import db


def media_file(url):
    name = Path(url).name
    return (UPLOAD / name) if url.startswith("/static/uploads/") else MODELS / name


def write_media(folder, data, suffix):
    # Retained files stay usable by backups and count against the same budget.
    path = folder / (uuid.uuid4().hex + suffix)
    created = False
    try:
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            used = 0
            for directory in (UPLOAD, MODELS):
                for existing in directory.iterdir():
                    try:
                        if existing.is_file():
                            used += existing.stat().st_size
                    except FileNotFoundError:
                        pass  # Another request may have removed its failed upload.
            if used + len(data) > MEDIA_LIMIT_BYTES:
                raise HTTPException(
                    413, "พื้นที่รูปภาพและโมเดลรวมถึงไฟล์ย้อนหลังครบ 512 MB แล้ว กรุณาติดต่อผู้ดูแลระบบ"
                )
            if shutil.disk_usage(folder).free - len(data) < MEDIA_RESERVE_BYTES:
                raise HTTPException(507, "พื้นที่ว่างไม่พอ ต้องสำรองอย่างน้อย 256 MB สำหรับฐานข้อมูลและชุดสำรอง")
            with path.open("xb") as output:
                created = True
                output.write(data)
    except BaseException:
        if created:
            path.unlink(missing_ok=True)
        raise
    return path


def save_image(image):
    if not image or not image.filename:
        return ""
    data = image.file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "รูปภาพต้องไม่เกิน 5 MB")
    ext = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png", b"RIFF": ".webp"}
    suffix = next((e for magic, e in ext.items() if data.startswith(magic)), None)
    if suffix == ".webp" and data[8:12] != b"WEBP":
        suffix = None
    if not suffix:
        raise HTTPException(400, "รองรับ JPG PNG WEBP เท่านั้น")
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as im:
            if im.width * im.height > 40_000_000:
                raise ValueError
            im.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise HTTPException(400, "ไฟล์รูปไม่ถูกต้อง รองรับ JPG PNG WEBP") from error
    path = write_media(UPLOAD, data, suffix)
    return "/static/uploads/" + path.name
