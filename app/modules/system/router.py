import sqlite3

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from app.config import DB, logger

router = APIRouter()


@router.get("/health")
def health():
    # Probe the existing schema without creating an empty database on failure.
    from contextlib import closing

    try:
        with closing(
            sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=0.25)
        ) as c:
            c.execute("""SELECT (SELECT id FROM users LIMIT 1),
                                (SELECT token_hash FROM sessions LIMIT 1),
                                (SELECT id FROM cars LIMIT 1),
                                (SELECT id FROM comparables LIMIT 1)""").fetchone()
    except sqlite3.Error:
        logger.error("Database health check failed")
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok"}


@router.get("/robots.txt")
def robots_txt():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


@router.get("/sitemap.xml")
def sitemap():
    xml = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>'
    return Response(xml, media_type="application/xml")
