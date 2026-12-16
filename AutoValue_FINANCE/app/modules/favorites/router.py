from fastapi import Form, HTTPException, Query, Request

from app.modules.cars.repository import available, return_path


def install(app, db, page, require_user, require_csrf, redirect, database):
    @app.get("/favorites")
    def favorites(request: Request, p: int = Query(1, ge=1)):
        try:
            user = require_user(request)
        except HTTPException as error:
            if error.status_code == 401:
                return redirect("/login?next=%2Ffavorites")
            raise
        with db() as c:
            total = c.execute(
                "SELECT COUNT(*) FROM favorites WHERE user_id=?", (user["id"],)
            ).fetchone()[0]
            pages = max(1, (total + 19) // 20)
            p = min(p, pages)
            saved = c.execute(
                """SELECT f.car_id FROM favorites f
                JOIN cars c ON c.id=f.car_id JOIN users u ON c.user_id=u.id
                WHERE f.user_id=?
                ORDER BY CASE WHEN f.drop_from>c.price AND c.is_visible=1
                    AND u.is_active=1 AND c.sale_status<>'sold' THEN 0 ELSE 1 END,
                    f.created_at DESC,f.car_id DESC LIMIT 20 OFFSET ?""",
                (user["id"], (p - 1) * 20),
            ).fetchall()
            entries = [dict(car=available(c, row["car_id"]), id=row["car_id"]) for row in saved]
        return page(request, "favorites.html", entries=entries, total=total, p=p, pages=pages)

    @app.post("/cars/{car_id}/favorite")
    def favorite(
        request: Request,
        car_id: int,
        csrf: str = Form(...),
        action: str = Form(...),
        return_to: str = Form("/"),
    ):
        user = require_user(request)
        require_csrf(request, csrf)
        if action not in ("save", "remove"):
            raise HTTPException(400, "คำสั่งไม่ถูกต้อง")
        with db() as c:
            if action == "save":
                if not available(c, car_id):
                    raise HTTPException(404, "ประกาศนี้ไม่เปิดให้บันทึก")
                c.execute(
                    "INSERT OR IGNORE INTO favorites(user_id,car_id) VALUES(?,?)",
                    (user["id"], car_id),
                )
            else:
                c.execute(
                    "DELETE FROM favorites WHERE user_id=? AND car_id=?", (user["id"], car_id)
                )
        return redirect(return_path(return_to, car_id))
