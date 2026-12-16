import os
import smtplib
import ssl
from email.message import EmailMessage


def smtp_settings():
    host = os.environ.get("SMTP_HOST", "").strip()
    sender = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", "")).strip()
    username = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError as exc:
        raise RuntimeError("SMTP_PORT must be an integer") from exc
    use_ssl = os.environ.get("SMTP_USE_SSL", "0") == "1"
    if not host or not sender or not 1 <= port <= 65535 or bool(username) != bool(password):
        raise RuntimeError("Password reset email is not configured")
    return {
        "host": host,
        "port": port,
        "sender": sender,
        "username": username,
        "password": password,
        "use_ssl": use_ssl,
    }


def send_password_reset_email(email, code, settings):
    subject = "รหัส OTP สำหรับตั้งรหัสผ่าน AutoValue"
    body = f"{subject} คือ {code}\nรหัสนี้ใช้ได้ 10 นาที และใช้ได้ครั้งเดียว หากคุณไม่ได้ร้องขอ สามารถละเว้นอีเมลนี้ได้"
    deliver(email, subject, body, settings)


def send_verification_email(email, code, settings):
    body = f"รหัสยืนยันอีเมลของคุณคือ {code} ใช้ได้ 10 นาที ห้ามส่งต่อรหัสนี้ให้ผู้อื่น"
    deliver(email, "ยืนยันอีเมล AutoValue", body, settings)


def deliver(email, subject, body, settings):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings["sender"]
    message["To"] = email
    message.set_content(body)
    context = ssl.create_default_context()

    with (
        smtplib.SMTP_SSL(settings["host"], settings["port"], timeout=10, context=context)
        if settings["use_ssl"]
        else smtplib.SMTP(settings["host"], settings["port"], timeout=10) as server
    ):
        if not settings["use_ssl"]:
            server.starttls(context=context)
        if settings["username"]:
            server.login(settings["username"], settings["password"])
        server.send_message(message)
