import sqlite3

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import (
    DB,
    INDEXING,
    SITE_URL,
    logger,
)
from app.database.connection import db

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
    from fastapi.responses import PlainTextResponse

    if not INDEXING:
        return PlainTextResponse("User-agent: *\nDisallow: /\n")
    return PlainTextResponse(
        "User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /search/\nDisallow: /static/uploads/\nDisallow: /static/models/\nSitemap: "
        + SITE_URL
        + "/sitemap.xml\n"
    )


@router.get("/sitemap.xml")
def sitemap():
    from xml.sax.saxutils import escape

    from fastapi.responses import Response

    paths = []
    if INDEXING:
        paths = ["/", "/estimate", "/finance"]
        with db() as c:
            rows = c.execute(
                "SELECT cars.id FROM cars JOIN users ON cars.user_id=users.id WHERE cars.is_visible=1 AND users.is_active=1 AND users.email != 'demo@autovalue.example' ORDER BY cars.id LIMIT 40000"
            ).fetchall()
        paths.extend("/cars/" + str(row["id"]) for row in rows)
    xml = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    xml += (
        "".join(
            "<url><loc>" + escape(SITE_URL + path) + "</loc></url>" for path in paths
        )
        + "</urlset>"
    )
    return Response(xml, media_type="application/xml")
