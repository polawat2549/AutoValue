import hashlib
import hmac
import secrets
from datetime import datetime, timezone

from fastapi import HTTPException
from fastapi.responses import RedirectResponse

from app.database.connection import db


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260000)
    return salt.hex() + ":" + digest.hex()


def verify_password(password, stored):
    try:
        salt, digest = stored.split(":")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 260000)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except (ValueError, TypeError):
        return False


def user_for(request):
    token = request.cookies.get("session")
    if not token:
        return None
    th = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        return c.execute(
            "SELECT users.id, users.name, users.email, users.email_verified, users.is_admin, users.is_active FROM users JOIN sessions ON users.id=sessions.user_id WHERE users.is_active=1 AND sessions.token_hash=? AND sessions.expires_at>?",
            (th, datetime.now(timezone.utc).isoformat()),
        ).fetchone()


def csrf_token(request):
    token = request.cookies.get("csrf")
    return token if token and len(token) == 64 else secrets.token_hex(32)


def require_csrf(request, value):
    cookie = request.cookies.get("csrf")
    if not cookie or not hmac.compare_digest(cookie, value):
        raise HTTPException(403, "Invalid CSRF token")


def require_user(request):
    user = user_for(request)
    if not user:
        raise HTTPException(401, "Please sign in")
    return user


def redirect(path):
    return RedirectResponse(path, status_code=303)


def safe_next(value):
    import re

    return (
        value
        if re.fullmatch(r"/(?:favorites|compare|dashboard|garage|cars/[1-9][0-9]*)", value or "")
        else "/dashboard"
    )
