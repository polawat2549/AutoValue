import json

from fastapi import HTTPException, Request

from app.core.pages import page
from app.database.connection import db
from app.modules.valuation.router import estimate


def car_detail(request: Request, car_id: int):
    if not 0 < car_id < 2**63:
        raise HTTPException(404)
    with db() as c:
        car = c.execute(
            "SELECT cars.*, users.name AS seller,users.seller_verified,users.email AS seller_email FROM cars JOIN users ON users.id=cars.user_id WHERE cars.id=? AND users.is_active=1 AND cars.is_visible=1",
            (car_id,),
        ).fetchone()
    if not car:
        raise HTTPException(404)
    try:
        specs = json.loads(car["specs"] or "{}")
    except (ValueError, TypeError):
        specs = {}
    if not isinstance(specs, dict):
        specs = {}
    try:
        valuation = estimate(
            car["brand"], car["model"], car["year"], car["mileage"], car["trim"]
        )
    except HTTPException:
        valuation = {"available": False}
    return page(request, "detail.html", car=car, specs=specs, valuation=valuation)
