import hashlib
import secrets
import time

from fastapi import APIRouter, Form, Request
from starlette.background import BackgroundTask

from app.core.monitoring import recover, report
from app.core.security import (
    password_hash,
    redirect,
    require_csrf,
    require_user,
    verify_password,
)
from app.database.connection import db
from app.services.email_service import send_verification_email, smtp_settings

router = APIRouter()


def reserve_login(email, ip):
    now = int(time.time())
    account, addr = [hashlib.sha256(s.encode()).hexdigest() for s in (email, ip)]
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM login_attempts WHERE stamp<?", (now - 900,))
        if (
            c.execute(
                "SELECT count(*) FROM login_attempts WHERE account=? AND ip=?", (account, addr)
            ).fetchone()[0]
            >= 5
            or c.execute("SELECT count(*) FROM login_attempts WHERE ip=?", (addr,)).fetchone()[0]
            >= 40
        ):
            return None
        c.execute(
            "INSERT INTO login_attempts(account,ip,stamp) VALUES(?,?,?)", (account, addr, now)
        )
    return account, addr


def issue_check(uid, email):
    try:
        settings = smtp_settings()
    except RuntimeError:
        report("SMTP")
        return
    now = int(time.time())
    code = f"{secrets.randbelow(1000000):06d}"
    digest = password_hash(code)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        old = c.execute("SELECT expires FROM email_checks WHERE user_id=?", (uid,)).fetchone()
        if old and old[0] > now + 540:
            return
        c.execute(
            "INSERT OR REPLACE INTO email_checks(user_id,digest,expires) VALUES(?,?,?)",
            (uid, digest, now + 600),
        )
    try:
        send_verification_email(email, code, settings)
        recover("SMTP")
    except (OSError, RuntimeError, ValueError):
        report("SMTP")
        with db() as c:
            c.execute(
                "UPDATE email_checks SET attempts=5 WHERE user_id=? AND digest=?", (uid, digest)
            )


@router.post("/account/resend")
def resend(request: Request, csrf: str = Form(...)):
    require_csrf(request, csrf)
    user = require_user(request)
    response = redirect("/dashboard")
    if not user["email_verified"]:
        response.background = BackgroundTask(issue_check, user["id"], user["email"])
    return response


@router.post("/account/verify")
def verify(request: Request, csrf: str = Form(...), code: str = Form(...)):
    require_csrf(request, csrf)
    uid = require_user(request)["id"]
    with db() as c:
        row = c.execute("SELECT * FROM email_checks WHERE user_id=?", (uid,)).fetchone()
        if row and row["expires"] > time.time() and row["attempts"] < 5:
            valid = (
                len(code) == 6
                and code.isascii()
                and code.isdigit()
                and verify_password(code, row["digest"])
            )
            if (
                c.execute(
                    "UPDATE email_checks SET attempts=attempts+1 WHERE user_id=? AND digest=? AND attempts<5 AND expires>?",
                    (uid, row["digest"], int(time.time())),
                ).rowcount
                and valid
            ):
                c.execute("UPDATE users SET email_verified=1 WHERE id=?", (uid,))
                c.execute("DELETE FROM email_checks WHERE user_id=?", (uid,))
                return redirect("/dashboard")
    return redirect("/dashboard?check=retry")


@router.post("/account/logout-all")
def logout_all(request: Request, csrf: str = Form(...)):
    require_csrf(request, csrf)
    user = require_user(request)
    with db() as c:
        c.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
    response = redirect("/login")
    response.delete_cookie("session")
    return response
