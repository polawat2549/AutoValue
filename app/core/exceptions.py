import sqlite3

from fastapi import Request
from fastapi.responses import JSONResponse

from app.config import (
    logger,
)


async def database_error(request: Request, error: Exception):
    if not isinstance(error, sqlite3.OperationalError):
        raise error
    code = getattr(error, "sqlite_errorcode", 0) & 0xFF
    if code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        raise error
    logger.warning("SQLite busy during %s", request.method)
    return JSONResponse(
        {"detail": "ฐานข้อมูลกำลังทำงาน กรุณาลองอีกครั้งในอีกสักครู่"},
        status_code=503,
        headers={"Retry-After": "2"},
    )
