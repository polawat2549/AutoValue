from fastapi import HTTPException, Request

from app.core.pages import page
from app.database.connection import db
from app.modules.cars.repository import car_specs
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
        valuation = estimate(
            car["brand"], car["model"], car["year"], car["mileage"], car["trim"]
        )
    except HTTPException:
        valuation = {"available": False}
    return page(
        request, "detail.html", car=car, specs=car_specs(car), valuation=valuation
    )
