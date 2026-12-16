from fastapi import APIRouter, HTTPException, Request

from app.core.pages import page

router = APIRouter()


@router.get("/finance")
def finance_page(request: Request, price: int = 300000):
    if not 1000 <= price <= 100000000:
        raise HTTPException(400, "ราคารถต้องอยู่ระหว่าง 1,000–100,000,000 บาท")
    return page(request, "finance.html", price=price, initial_down=round(price * 0.2))
