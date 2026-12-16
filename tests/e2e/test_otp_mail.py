"""Deliver both OTP messages to an in-memory TLS mailbox on this machine only."""

import asyncio
import re
import secrets
import ssl
from email import policy
from email.parser import BytesParser
from queue import Queue
from urllib.error import HTTPError

import pytest
import trustme
from aiosmtpd.smtp import SMTP, AuthResult

HOST = "127.0.0.1"
SENDER = "autovalue@example.invalid"


class Mailbox:
    def __init__(self, recipient, password, retry):
        self.recipient = recipient
        self.password = password
        self.retry = retry
        self.received = Queue()
        self.accepted = 0
        self.deferred = 0

    def authenticate(self, server, session, envelope, mechanism, credentials):
        secured = server.transport.get_extra_info("ssl_object") is not None
        valid = (
            credentials.login == SENDER.encode() and credentials.password == self.password.encode()
        )
        return AuthResult(success=secured and valid, handled=False)

    async def handle_DATA(self, server, session, envelope):
        if not session.authenticated or not server.transport.get_extra_info("ssl_object"):
            return "530 Authenticated TLS required"
        if envelope.mail_from != SENDER or envelope.rcpt_tos != [self.recipient]:
            return "550 Unexpected sender or recipient"
        if self.retry and self.accepted == 1 and not self.deferred:
            self.deferred += 1
            return "451 Temporary test failure"
        self.accepted += 1
        self.received.put(BytesParser(policy=policy.default).parsebytes(envelope.content))
        return "250 OK"

    def read_code(self, subject):
        message = self.received.get(timeout=15)
        assert message["To"] == self.recipient
        assert message["From"] == SENDER
        assert message["Subject"] == subject
        body = message.get_content()
        assert "10 นาที" in body
        codes = re.findall(r"(?<!\d)[0-9]{6}(?!\d)", body)
        assert len(codes) == 1
        return codes[0]


def exercise_account(site, box):
    first, second, recovery = site(), site(), site()
    old_password = secrets.token_urlsafe(20)
    new_password = secrets.token_urlsafe(20)
    email = box.recipient
    first.fetch("/register")
    dashboard = first.fetch("/register", email=email, password=old_password, name="Demo")
    assert 'action="/account/verify"' in dashboard
    code = box.read_code("ยืนยันอีเมล AutoValue")
    assert "ยืนยันอีเมลแล้ว" in first.fetch("/account/verify", code=code)
    assert 'action="/account/verify"' not in first.fetch("/dashboard")

    second.fetch("/login")
    assert "รถยนต์ของฉัน" in second.fetch("/login", email=email, password=old_password)
    recovery.fetch("/forgot-password")
    form = recovery.fetch("/forgot-password", email=email)
    assert 'action="/reset-password"' in form
    reset_code = box.read_code("รหัส OTP สำหรับตั้งรหัสผ่าน AutoValue")
    fields = dict(email=email, otp=reset_code, new_password=new_password)
    assert "เปลี่ยนรหัสผ่านแล้ว" in recovery.fetch("/reset-password", **fields)
    assert "OTP ไม่ถูกต้องหรือหมดอายุ" in recovery.fetch("/reset-password", **fields)
    for client in (first, second):
        with pytest.raises(HTTPError) as expired:
            client.fetch("/dashboard")
        assert expired.value.code == 401
        expired.value.close()
    assert "อีเมลหรือรหัสผ่านไม่ถูกต้อง" in recovery.fetch("/login", email=email, password=old_password)
    assert "รถยนต์ของฉัน" in recovery.fetch("/login", email=email, password=new_password)


@pytest.mark.parametrize("implicit", [False, True], ids=["starttls-retry", "implicit-tls"])
def test_otp_mail(site, tmp_path, monkeypatch, implicit):
    ca = trustme.CA()
    pem = tmp_path / "test-ca.pem"
    ca.cert_pem.write_to_path(pem)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert(HOST).configure_cert(tls)
    password = secrets.token_urlsafe(20)
    box = Mailbox(f"buyer-{implicit:d}@example.invalid", password, retry=not implicit)

    def protocol():
        return SMTP(
            box,
            hostname="localhost",
            tls_context=None if implicit else tls,
            require_starttls=not implicit,
            # In the implicit case TLS wraps the socket before SMTP sees it.
            auth_require_tls=not implicit,
            authenticator=box.authenticate,
        )

    async def run():
        loop = asyncio.get_running_loop()
        async with await loop.create_server(
            protocol, HOST, 0, ssl=tls if implicit else None
        ) as smtp:
            monkeypatch.setenv("SMTP_HOST", HOST)
            monkeypatch.setenv("SMTP_PORT", str(smtp.sockets[0].getsockname()[1]))
            monkeypatch.setenv("SMTP_USER", SENDER)
            monkeypatch.setenv("SMTP_PASSWORD", password)
            monkeypatch.setenv("SMTP_FROM", SENDER)
            monkeypatch.setenv("SMTP_USE_SSL", str(int(implicit)))
            await asyncio.to_thread(exercise_account, site, box)

    asyncio.run(run())
    assert box.accepted == 2
    assert box.deferred == int(not implicit)
