import hashlib
import hmac
import secrets

from fastapi import HTTPException
from fastapi.responses import RedirectResponse


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260000)
    return salt.hex() + ":" + digest.hex()


def csrf_token(request):
    token = request.cookies.get("csrf")
    return token if token and len(token) == 64 else secrets.token_hex(32)


def require_csrf(request, value):
    cookie = request.cookies.get("csrf")
    if (
        not cookie
        or not cookie.isascii()
        or not value.isascii()
        or not hmac.compare_digest(cookie, value)
    ):
        raise HTTPException(403, "Invalid CSRF token")


def redirect(path):
    return RedirectResponse(path, status_code=303)
