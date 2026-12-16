from fastapi import Form, HTTPException, Request

from app.modules.cars.repository import available, car_specs, return_path


def compare_ids(request):
    ids = []
    for value in request.cookies.get("compare", "").split(",")[:10]:
        if not (value.isascii() and value.isdigit() and len(value) <= 19):
            continue
        car_id = int(value)
        if 0 < car_id < 2**63 and car_id not in ids:
            ids.append(car_id)
    return ids[:3]


def install(app, db, page, require_csrf, redirect):
    @app.get("/compare")
    def compare(request: Request, full: int = 0):
        ids = compare_ids(request)
        with db() as c:
            entries = [{"id": key, "car": available(c, key)} for key in ids]
        for entry in entries:
            entry["specs"] = car_specs(entry["car"])
        return page(request, "compare.html", entries=entries, limit_error=bool(full))

    @app.post("/compare/{car_id}")
    def change_compare(
        request: Request,
        car_id: int,
        csrf: str = Form(...),
        action: str = Form(...),
        return_to: str = Form("/compare"),
    ):
        require_csrf(request, csrf)
        if not 0 < car_id < 2**63:
            raise HTTPException(404)
        ids = compare_ids(request)
        if action == "add":
            with db() as c:
                if not available(c, car_id):
                    raise HTTPException(404, "ประกาศนี้ไม่เปิดให้เปรียบเทียบ")
            if car_id not in ids:
                if len(ids) >= 3:
                    return redirect("/compare?full=1")
                ids.append(car_id)
        elif action == "remove":
            ids = [key for key in ids if key != car_id]
        else:
            raise HTTPException(400, "คำสั่งไม่ถูกต้อง")
        response = redirect(return_path(return_to, car_id))
        response.set_cookie(
            "compare",
            ",".join(map(str, ids)),
            httponly=True,
            samesite="lax",
            max_age=30 * 86400,
            secure=True,
        )
        return response
