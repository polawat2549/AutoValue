"""Guests can save demo car IDs without creating accounts or sharing a list."""

from fastapi import APIRouter, Form, HTTPException, Request

from app.core.pages import page
from app.core.security import redirect, require_csrf
from app.database.connection import db
from app.modules.cars.repository import available, return_path

router = APIRouter()


def saved_ids(request):
    values = request.cookies.get("demo_favorites", "").split(".")[:40]
    return list(
        dict.fromkeys(
            int(v)
            for v in values
            if v.isascii() and v.isdigit() and len(v) <= 9 and int(v) > 0
        )
    )


@router.get("/favorites")
def favorites(request: Request):
    with db() as c:
        entries = [
            {"id": i, "car": car}
            for i in saved_ids(request)
            if (car := available(c, i))
        ]
    return page(request, "favorites.html", entries=entries, total=len(entries))


@router.post("/cars/{car_id}/favorite")
def favorite(
    request: Request,
    car_id: int,
    csrf: str = Form(...),
    action: str = Form(...),
    return_to: str = Form("/"),
):
    require_csrf(request, csrf)
    ids = [i for i in saved_ids(request) if i != car_id]
    if action == "save":
        with db() as c:
            if not 0 < car_id < 2**63 or not available(c, car_id):
                raise HTTPException(404)
        ids.insert(0, car_id)
    elif action != "remove":
        raise HTTPException(400)
    response = redirect(return_path(return_to, car_id))
    response.set_cookie(
        "demo_favorites",
        ".".join(map(str, ids[:40])),
        max_age=30 * 86400,
        httponly=True,
        samesite="lax",
        secure=True,
    )
    return response
