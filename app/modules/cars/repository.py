import json
from urllib.parse import urlsplit


def available(c, car_id):
    return c.execute(
        "SELECT cars.*,users.name AS seller FROM cars JOIN users ON users.id=cars.user_id WHERE cars.id=? AND cars.is_visible=1 AND users.is_active=1",
        (car_id,),
    ).fetchone()


def car_specs(car):
    if not car:
        return {}
    try:
        specs = json.loads(car["specs"] or "{}")
    except (ValueError, TypeError):
        return {}
    return specs if isinstance(specs, dict) else {}


def return_path(value, car_id):
    allowed = {"/", "/favorites", "/compare", "/cars/" + str(car_id)}
    if (
        not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(ch) < 32 for ch in value)
    ):
        return "/"
    parsed = urlsplit(value)
    return (
        value
        if not parsed.scheme and not parsed.netloc and parsed.path in allowed
        else "/"
    )
