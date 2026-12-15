from datetime import datetime

from fastapi import APIRouter, HTTPException, Request

from app.core.pages import page
from app.database.connection import db
from app.modules.valuation.service import calculate

router = APIRouter()


@router.get("/estimate")
def estimate_page(request: Request):
    return page(request, "estimate.html")


@router.get("/api/estimate")
def estimate(brand: str, model: str, year: int, mileage: int, trim: str = ""):
    if (
        not brand.strip()
        or not model.strip()
        or not 1980 <= year <= datetime.now().year + 1
        or not 0 <= mileage <= 2000000
    ):
        raise HTTPException(400, "Invalid vehicle")
    with db() as c:
        revision = c.execute(
            "SELECT revision FROM valuation_version WHERE id=1"
        ).fetchone()[0]
    return calculate(brand, model, year, mileage, trim, revision)
