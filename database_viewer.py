"""Local, read-only viewer for the same SQLite database used by AutoValue."""

import math
import os
import sqlite3
import threading
import webbrowser
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("AUTOVALUE_DATA_DIR", str(ROOT))).resolve() / "autovalue.db"
TABLES = {
    "cars": (
        "ประกาศรถ",
        [
            "id",
            "user_id",
            "brand",
            "model",
            "trim",
            "year",
            "mileage",
            "price",
            "description",
            "accident_free",
            "original_paint",
            "inspected",
            "image",
            "created_at",
            "specs",
            "model_path",
        ],
    ),
    "users": ("สมาชิก", ["id", "name", "email", "created_at"]),
    "comparables": (
        "ราคาเปรียบเทียบ",
        [
            "id",
            "brand",
            "model",
            "trim",
            "year",
            "mileage",
            "price",
            "source",
            "source_url",
            "collected_at",
        ],
    ),
    "car_photos": ("รูปภาพรถ", ["id", "car_id", "path"]),
    "sessions": ("การเข้าสู่ระบบ", ["user_id", "expires_at"]),
}
LABELS = {
    "id": "รหัส",
    "user_id": "รหัสสมาชิก",
    "brand": "ยี่ห้อ",
    "model": "รุ่น",
    "trim": "รุ่นย่อย",
    "year": "ปี ค.ศ.",
    "mileage": "ระยะทาง (กม.)",
    "price": "ราคา (บาท)",
    "description": "รายละเอียด",
    "accident_free": "ผู้ขายระบุไม่เคยชน",
    "original_paint": "ผู้ขายระบุสีเดิม",
    "inspected": "ตรวจสภาพแล้ว",
    "image": "ตำแหน่งรูปหลัก",
    "created_at": "วันที่เพิ่ม",
    "specs": "ข้อมูลเพิ่มเติม",
    "model_path": "ตำแหน่งโมเดล 3D",
    "name": "ชื่อ",
    "email": "อีเมล",
    "source": "แหล่งข้อมูล",
    "source_url": "ลิงก์ต้นทาง",
    "collected_at": "วันที่เก็บข้อมูล",
    "car_id": "รหัสรถ",
    "path": "ตำแหน่งรูป",
    "expires_at": "หมดอายุ",
}
app = FastAPI(title="AutoValue — ดูฐานข้อมูล", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])
templates = Jinja2Templates(directory=str(ROOT / "templates"))


@app.middleware("http")
async def local_only(request: Request, call_next):
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse("เปิดดูได้เฉพาะในเครื่องนี้", status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; script-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


@contextmanager
def connect():
    # mode=ro also prevents accidentally creating a different empty database.
    if not DB.is_file():
        raise HTTPException(404, "ไม่พบไฟล์ autovalue.db กรุณาเปิดโปรเจกต์หลักก่อน")
    connection = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    try:
        yield connection
    finally:
        connection.close()


@app.get("/viewer.css")
def stylesheet():
    return FileResponse(ROOT / "static" / "database.css", media_type="text/css")


@app.get("/")
def browse(
    request: Request,
    table: str = "cars",
    q: str = Query("", max_length=200),
    page: int = Query(1, ge=1),
):
    if table not in TABLES:
        raise HTTPException(404, "ไม่มีตารางนี้")
    with connect() as connection:
        existing = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        counts = {
            name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            if name in existing
            else 0
            for name in TABLES
        }
        columns = []
        rows = []
        total = 0
        pages = 1
        if table in existing:
            actual = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
            columns = [column for column in TABLES[table][1] if column in actual]
            where = ""
            args = []
            if q.strip():
                where = " WHERE " + " OR ".join(
                    f"CAST(\"{column}\" AS TEXT) LIKE ? ESCAPE '\\'" for column in columns
                )
                term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                args = ["%" + term + "%"] * len(columns)
            total = connection.execute(f'SELECT COUNT(*) FROM "{table}"' + where, args).fetchone()[
                0
            ]
            pages = max(1, math.ceil(total / 25))
            page = min(page, pages)
            selected = ", ".join(f'"{column}"' for column in columns)
            ordering = '"id" DESC' if "id" in columns else '"expires_at" DESC, "user_id"'
            rows = connection.execute(
                f'SELECT {selected} FROM "{table}"'
                + where
                + f" ORDER BY {ordering} LIMIT ? OFFSET ?",
                [*args, 25, (page - 1) * 25],
            ).fetchall()
    from urllib.parse import urlencode

    return templates.TemplateResponse(
        request,
        "database.html",
        {
            "tables": TABLES,
            "counts": counts,
            "table": table,
            "title": TABLES[table][0],
            "columns": columns,
            "labels": LABELS,
            "rows": rows,
            "q": q,
            "total": total,
            "page": page,
            "pages": pages,
            "db_path": str(DB),
            "previous": "/?" + urlencode({"table": table, "q": q, "page": page - 1}),
            "next": "/?" + urlencode({"table": table, "q": q, "page": page + 1}),
            "start": (page - 1) * 25 + 1 if total else 0,
            "end": min(page * 25, total),
        },
    )


if __name__ == "__main__":
    import uvicorn

    url = "http://127.0.0.1:8011/"
    print("AutoValue database viewer: " + url, flush=True)
    print("Read-only database: " + str(DB), flush=True)
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=8011)
