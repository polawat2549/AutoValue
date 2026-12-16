"""Check verification expiry, resend and failed deliveries without waiting ten minutes."""

import asyncio
import smtplib
import time
from http.cookies import SimpleCookie
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_admin import main, request

from app.core.monitoring import alerts
from app.modules.auth import account


def post(path, session=None, **data):
    return asyncio.run(
        request(path, "POST", dict(data, csrf="a" * 64), user=session, return_headers=True)
    )


@pytest.fixture
def mailbox(monkeypatch):
    # Change the verification clock only. Session expiry and the HTTP stack use real time.
    clock = Mock(return_value=int(time.time()))
    sender = Mock()
    monkeypatch.setattr(account, "time", SimpleNamespace(time=clock))
    monkeypatch.setattr(account, "smtp_settings", lambda: {})
    monkeypatch.setattr(account, "send_verification_email", sender)
    return clock, sender


def register(email):
    status, _, headers = post(
        "/register", email=email, name="Test", password="local-verification-test"
    )
    assert status == 303
    return SimpleCookie(dict(headers)[b"set-cookie"].decode())["session"].value


def verify(session, code):
    status, _, headers = post("/account/verify", session, code=code)
    assert status == 303
    return dict(headers)[b"location"]


def test_resend_replaces_code_at_one_minute(mailbox, monkeypatch):
    clock, sender = mailbox
    # Force distinct samples so a random collision cannot make this test flaky.
    monkeypatch.setattr(account, "secrets", SimpleNamespace(randbelow=Mock(side_effect=[5, 6, 7])))
    session = register("resend@example.invalid")
    old_code = sender.call_args.args[1]
    clock.return_value += 59
    post("/account/resend", session)
    assert sender.call_count == 1
    clock.return_value += 1
    post("/account/resend", session)
    assert sender.call_count == 2
    new_code = sender.call_args.args[1]
    assert old_code != new_code
    assert verify(session, old_code) == b"/dashboard?check=retry"
    assert verify(session, new_code) == b"/dashboard"
    assert verify(session, new_code) == b"/dashboard?check=retry"
    clock.return_value += 60
    post("/account/resend", session)
    assert sender.call_count == 2


@pytest.mark.parametrize("age", [599, 600])
def test_verification_expiry(mailbox, age):
    clock, sender = mailbox
    session = register(f"expiry-{age}@example.invalid")
    clock.return_value += age
    expected = b"/dashboard" if age < 600 else b"/dashboard?check=retry"
    assert verify(session, sender.call_args.args[1]) == expected


def test_verification_attempt_limit(mailbox):
    _, sender = mailbox
    session = register("attempts@example.invalid")
    code = sender.call_args.args[1]
    wrong = "000000" if code != "000000" else "000001"
    for _ in range(5):
        assert verify(session, wrong) == b"/dashboard?check=retry"
    assert verify(session, code) == b"/dashboard?check=retry"


def test_failed_verification_delivery_and_recovery(mailbox):
    clock, sender = mailbox
    sender.side_effect = smtplib.SMTPDataError(550, b"Rejected for local test")
    session = register("failed@example.invalid")
    assert "SMTP" in alerts()
    assert verify(session, sender.call_args.args[1]) == b"/dashboard?check=retry"
    sender.side_effect = None
    clock.return_value += 60
    post("/account/resend", session)
    assert "SMTP" not in alerts()
    assert verify(session, sender.call_args.args[1]) == b"/dashboard"
    with main.db() as c:
        row = c.execute(
            "SELECT email_verified,seller_verified FROM users WHERE email=?",
            ("failed@example.invalid",),
        ).fetchone()
        assert tuple(row) == (1, 0)
