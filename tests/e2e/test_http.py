"""Exercise the deployed ASGI stack over loopback with isolated storage."""

import json
from urllib.parse import urlencode


def test_http(site):
    fetch = site().fetch
    assert json.loads(fetch("/health"))["status"] == "ok"
    assert "search-form" in fetch("/")
    assert "css/base.css" in fetch("/static/style.css")
    dashboard = fetch("/register", email="user@example.invalid", password="test123456", name="Demo")
    assert "รถยนต์ของฉัน" in dashboard
    assert "ระบบส่งรหัสยืนยันอีเมลยังไม่พร้อม" in dashboard
    assert "Yaris" in fetch(
        "/cars/save", brand="Toyota", model="Yaris", price=300000, mileage=43000, year=2020
    )
    assert "Yaris" in fetch("/?" + urlencode({"q": "ยาริส"}))
