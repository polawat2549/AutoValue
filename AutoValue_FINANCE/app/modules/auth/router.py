import hashlib
import hmac
import re
import secrets
import smtplib
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Form, Request
from starlette.background import BackgroundTask

from app.config import SECURE_COOKIES
from app.core.monitoring import recover, report
from app.core.pages import auth_page
from app.core.security import (
    password_hash,
    redirect,
    require_csrf,
    safe_next,
    verify_password,
)
from app.database.connection import db
from app.modules.auth.account import issue_check, reserve_login
from app.services.email_service import send_password_reset_email, smtp_settings

router = APIRouter()


def reset_request_rate_limited(connection, email_hash, ip_hash, now):
    recent = (now - timedelta(hours=1)).isoformat()
    oldest = (now - timedelta(days=1)).isoformat()
    connection.execute("DELETE FROM password_reset_requests WHERE created_at<?", (oldest,))
    email_rows = connection.execute(
        "SELECT created_at FROM password_reset_requests WHERE email_hash=? AND created_at>=? ORDER BY created_at DESC",
        (email_hash, recent),
    ).fetchall()
    ip_count = connection.execute(
        "SELECT COUNT(*) FROM password_reset_requests WHERE ip_hash=? AND created_at>=?",
        (ip_hash, recent),
    ).fetchone()[0]
    if len(email_rows) >= 3 or ip_count >= 10:
        return True
    return bool(
        email_rows
        and now - datetime.fromisoformat(email_rows[0]["created_at"]) < timedelta(seconds=60)
    )


def verify_reset_code(email, code, new_password, now=None):
    if (
        len(new_password) < 8
        or len(new_password) > 1024
        or len(code) != 6
        or not code.isascii()
        or not code.isdigit()
    ):
        return False
    now = now or datetime.now(timezone.utc)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT users.id,password_reset_codes.salt,password_reset_codes.code_hash,password_reset_codes.expires_at,password_reset_codes.attempts FROM users JOIN password_reset_codes ON users.id=password_reset_codes.user_id WHERE users.email=? AND users.is_active=1",
            (email,),
        ).fetchone()
        if not row:
            return False
        if datetime.fromisoformat(row["expires_at"]) <= now or row["attempts"] >= 5:
            c.execute("DELETE FROM password_reset_codes WHERE user_id=?", (row["id"],))
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", code.encode(), bytes.fromhex(row["salt"]), 200000
        ).hex()
        if not hmac.compare_digest(digest, row["code_hash"]):
            attempts = row["attempts"] + 1
            if attempts >= 5:
                c.execute("DELETE FROM password_reset_codes WHERE user_id=?", (row["id"],))
            else:
                c.execute(
                    "UPDATE password_reset_codes SET attempts=? WHERE user_id=?",
                    (attempts, row["id"]),
                )
            return False
        c.execute(
            "UPDATE users SET password_hash=? WHERE id=?", (password_hash(new_password), row["id"])
        )
        c.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
        c.execute("DELETE FROM password_reset_codes WHERE user_id=?", (row["id"],))
    return True


@router.get("/register")
def register_page(request: Request):
    return auth_page(request, "register")


@router.post("/register")
def register(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    csrf: str = Form(...),
    next: str = Form(""),
):
    require_csrf(request, csrf)
    email = email.strip().lower()
    name = name.strip()
    if (
        not name
        or len(name) > 120
        or len(email) > 254
        or not re.fullmatch(r"[^@,;\s<>]+@[^@,;\s<>]+", email)
        or not 8 <= len(password) <= 1024
    ):
        return auth_page(
            request,
            "register",
            target=next,
            email=email,
            error="กรอกข้อมูลให้ถูกต้อง รหัสผ่านอย่างน้อย 8 ตัวอักษร",
        )
    try:
        with db() as c:
            uid = c.execute(
                "INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                (name, email, password_hash(password)),
            ).lastrowid
            response = signed_in(c, uid, next)
            response.background = BackgroundTask(issue_check, uid, email)
            return response
    except sqlite3.IntegrityError:
        return auth_page(request, "register", target=next, email=email, error="อีเมลนี้มีผู้ใช้งานแล้ว")


@router.get("/login")
def login_page(request: Request):
    info = (
        "เปลี่ยนรหัสผ่านแล้ว กรุณาเข้าสู่ระบบด้วยรหัสผ่านใหม่"
        if request.query_params.get("reset") == "1"
        else ""
    )
    return auth_page(request, "login", info=info)


@router.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf: str = Form(...),
    next: str = Form(""),
):
    require_csrf(request, csrf)
    attempt = reserve_login(
        email.strip().lower(), request.client.host if request.client else "unknown"
    )
    if attempt is None:
        response = auth_page(
            request,
            "login",
            target=next,
            email=email,
            error="เข้าสู่ระบบหลายครั้งเกินไป กรุณาลองใหม่ใน 15 นาที",
        )
        response.status_code = 429
        response.headers["Retry-After"] = "900"
        return response
    with db() as c:
        user = c.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
        if (
            not user
            or not user["is_active"]
            or not verify_password(password, user["password_hash"])
        ):
            return auth_page(
                request, "login", target=next, email=email, error="อีเมลหรือรหัสผ่านไม่ถูกต้อง"
            )
        c.execute("DELETE FROM login_attempts WHERE account=? AND ip=?", attempt)
        return signed_in(c, user["id"], next)


def signed_in(c, uid, next):
    token = secrets.token_urlsafe(32)
    c.execute(
        "INSERT INTO sessions VALUES(?,?,?)",
        (
            hashlib.sha256(token.encode()).hexdigest(),
            uid,
            (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        ),
    )
    response = redirect(safe_next(next))
    response.set_cookie(
        "session", token, httponly=True, samesite="lax", secure=SECURE_COOKIES, max_age=604800
    )
    return response


@router.get("/forgot-password")
def forgot_password_page(request: Request):
    return auth_page(request, "forgot")


@router.post("/forgot-password")
def forgot_password(request: Request, email: str = Form(...), csrf: str = Form(...)):
    require_csrf(request, csrf)
    email = email.strip().lower()
    if len(email) > 254 or "@" not in email:
        return auth_page(request, "forgot", email=email, error="กรุณากรอกอีเมลที่ถูกต้อง")
    try:
        settings = smtp_settings()
    except RuntimeError:
        report("SMTP")
        return auth_page(
            request, "forgot", email=email, error="ระบบส่งอีเมลยังไม่พร้อมใช้งาน กรุณาลองใหม่ภายหลัง"
        )
    now = datetime.now(timezone.utc)
    email_hash = hashlib.sha256(email.encode()).hexdigest()
    client_ip = request.client.host if request.client else "unknown"
    ip_hash = hashlib.sha256(client_ip.encode()).hexdigest()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if reset_request_rate_limited(c, email_hash, ip_hash, now):
            return auth_page(
                request, "forgot", email=email, error="มีคำขอมากเกินไป กรุณารอสักครู่แล้วลองใหม่"
            )
        c.execute(
            "INSERT INTO password_reset_requests(email_hash,ip_hash,created_at) VALUES(?,?,?)",
            (email_hash, ip_hash, now.isoformat()),
        )
    response = auth_page(
        request, "reset", email=email, info="หากอีเมลนี้มีบัญชี เราจะส่งรหัส OTP ไปให้ รหัสมีอายุ 10 นาที"
    )
    response.background = BackgroundTask(deliver_reset, email, settings, now)
    return response


def deliver_reset(email, settings, now):
    try:
        issue_reset(email, settings, now)
    except Exception:
        report("OTP")


def issue_reset(email, settings, now):
    expires = now + timedelta(minutes=10)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        latest = c.execute(
            "SELECT MAX(created_at) FROM password_reset_requests WHERE email_hash=?",
            (hashlib.sha256(email.encode()).hexdigest(),),
        ).fetchone()[0]
        if latest != now.isoformat() or datetime.now(timezone.utc) >= expires:
            return
        user = c.execute("SELECT id FROM users WHERE email=? AND is_active=1", (email,)).fetchone()
        if not user:
            return
        code = f"{secrets.randbelow(1000000):06d}"
        salt = secrets.token_bytes(16)
        code_hash = hashlib.pbkdf2_hmac("sha256", code.encode(), salt, 200000).hex()
        c.execute(
            "INSERT OR REPLACE INTO password_reset_codes(user_id,salt,code_hash,expires_at,attempts,created_at) VALUES(?,?,?,?,0,?)",
            (user["id"], salt.hex(), code_hash, expires.isoformat(), now.isoformat()),
        )
    try:
        try:
            send_password_reset_email(email, code, settings)
        except smtplib.SMTPResponseException as error:
            if not 400 <= error.smtp_code < 500:
                raise
            time.sleep(1)
            send_password_reset_email(email, code, settings)
        recover("SMTP")
    except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
        report("SMTP")
        with db() as c:
            c.execute(
                "DELETE FROM password_reset_codes WHERE user_id=? AND code_hash=?",
                (user["id"], code_hash),
            )


@router.post("/reset-password")
def reset_password(
    request: Request,
    email: str = Form(...),
    otp: str = Form(...),
    new_password: str = Form(...),
    csrf: str = Form(...),
):
    require_csrf(request, csrf)
    email = email.strip().lower()
    if len(new_password) < 8 or len(new_password) > 1024:
        return auth_page(
            request, "reset", email=email, error="รหัสผ่านใหม่ต้องมีความยาว 8 ถึง 1,024 ตัวอักษร"
        )
    if not verify_reset_code(email, otp, new_password):
        return auth_page(request, "reset", email=email, error="OTP ไม่ถูกต้องหรือหมดอายุ กรุณาขอรหัสใหม่")
    return redirect("/login?reset=1")


@router.get("/reset-password")
def reset_password_page(request: Request, email: str = ""):
    return auth_page(request, "reset", email=email.strip().lower())


@router.post("/logout")
def logout(request: Request, csrf: str = Form(...)):
    require_csrf(request, csrf)
    token = request.cookies.get("session", "")
    with db() as c:
        c.execute(
            "DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),)
        )
    response = redirect("/")
    response.delete_cookie("session")
    return response
