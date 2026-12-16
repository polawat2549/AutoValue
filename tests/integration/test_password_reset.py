import asyncio
import hashlib
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from test_admin import main, request

from app.modules.auth import router as auth


class PasswordResetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with main.db() as c:
            existing = c.execute(
                "SELECT id FROM users WHERE email='resetuser@example.invalid'"
            ).fetchone()
            if not existing:
                c.execute(
                    "INSERT INTO users(name, email, password_hash) VALUES(?, ?, ?)",
                    (
                        "Reset User",
                        "resetuser@example.invalid",
                        main.password_hash("old-password-123"),
                    ),
                )

    def setUp(self):
        with main.db() as c:
            c.execute("DELETE FROM password_reset_requests")
            c.execute("DELETE FROM password_reset_codes")
            user = c.execute(
                "SELECT id FROM users WHERE email='resetuser@example.invalid'"
            ).fetchone()
            self.user_id = user["id"]
            c.execute(
                "UPDATE users SET password_hash=? WHERE id=?",
                (main.password_hash("old-password-123"), self.user_id),
            )
            c.execute("DELETE FROM sessions WHERE user_id=?", (self.user_id,))

    def call(self, *args, **kwargs):
        return asyncio.run(request(*args, user=None, **kwargs))

    def test_pages_and_links(self):
        status, body = self.call("/login")
        self.assertEqual(status, 200)
        self.assertIn("/forgot-password", body)

        status, body = self.call("/forgot-password")
        self.assertEqual(status, 200)
        self.assertIn('action="/forgot-password"', body)

        status, body = self.call("/reset-password?email=resetuser%40example.invalid")
        self.assertEqual(status, 200)
        self.assertIn('action="/reset-password"', body)
        self.assertIn("resetuser@example.invalid", body)

    def test_background_failure_is_neutral(self):
        events = []
        from starlette.responses import Response

        original = Response.__call__

        async def tracked(response, scope, receive, send):
            async def observe(message):
                await send(message)
                if message["type"] == "http.response.body":
                    events.append("body")

            await original(response, scope, receive, observe)

        def fail(*args):
            events.append("smtp")
            raise OSError()

        with (
            patch.object(Response, "__call__", tracked),
            patch.object(auth, "smtp_settings", return_value={}),
            patch.object(auth, "send_password_reset_email", side_effect=fail),
            self.assertLogs(main.logger, "ERROR"),
        ):
            status, body = self.call(
                "/forgot-password",
                method="POST",
                data={"email": "resetuser@example.invalid", "csrf": "a" * 64},
            )
        self.assertEqual(status, 200)
        self.assertIn('action="/reset-password"', body)
        self.assertEqual(events, ["body", "smtp"])
        with main.db() as c:
            self.assertIsNone(c.execute("SELECT * FROM password_reset_codes").fetchone())

    def test_smtp_retry(self):
        with (
            patch.object(auth, "smtp_settings", return_value={}),
            patch("time.sleep"),
            patch.object(
                auth,
                "send_password_reset_email",
                side_effect=[auth.smtplib.SMTPDataError(451, b"busy"), None],
            ) as send,
        ):
            _, body = self.call(
                "/forgot-password",
                method="POST",
                data={"email": "resetuser@example.invalid", "csrf": "a" * 64},
            )
            self.assertIn('action="/reset-password"', body)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args_list[0], send.call_args_list[1])

    def test_forgot_and_reset_flow(self):
        with main.db() as c:
            c.execute(
                "INSERT INTO sessions VALUES(?, ?, ?)",
                (
                    hashlib.sha256(b"old-session-token").hexdigest(),
                    self.user_id,
                    (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                ),
            )

        sent = []
        env = {
            "SMTP_HOST": "smtp.example.invalid",
            "SMTP_PORT": "587",
            "SMTP_USER": "mailer@example.invalid",
            "SMTP_PASSWORD": "secret",
            "SMTP_FROM": "mailer@example.invalid",
        }
        with (
            patch.dict(os.environ, env, clear=False),
            patch.object(
                auth,
                "send_password_reset_email",
                side_effect=lambda e, code, s: sent.append((e, code)),
            ),
        ):
            status, body = self.call(
                "/forgot-password",
                method="POST",
                data={"email": "resetuser@example.invalid", "csrf": "a" * 64},
            )
            self.assertEqual(status, 200)
            self.assertIn('action="/reset-password"', body)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0][0], "resetuser@example.invalid")
            otp_code = sent[0][1]
            self.assertEqual(len(otp_code), 6)
            self.assertTrue(otp_code.isdigit())

            # Cooldown blocks immediate second request
            status, body = self.call(
                "/forgot-password",
                method="POST",
                data={"email": "resetuser@example.invalid", "csrf": "a" * 64},
            )
            self.assertEqual(status, 200)
            self.assertIn("มีคำขอมากเกินไป", body)
            self.assertEqual(len(sent), 1)

            # Unknown email does not send email and still shows neutral reset screen
            status, body = self.call(
                "/forgot-password",
                method="POST",
                data={"email": "nobody@example.invalid", "csrf": "a" * 64},
            )
            self.assertEqual(status, 200)
            self.assertIn('action="/reset-password"', body)
            self.assertEqual(len(sent), 1)

        # Wrong OTP fails
        status, body = self.call(
            "/reset-password",
            method="POST",
            data={
                "email": "resetuser@example.invalid",
                "otp": "999999" if otp_code != "999999" else "000000",
                "new_password": "new-password-456",
                "csrf": "a" * 64,
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("OTP ไม่ถูกต้องหรือหมดอายุ", body)

        # Correct OTP resets password, clears sessions, and redirects to /login?reset=1
        status, body, headers = self.call(
            "/reset-password",
            method="POST",
            data={
                "email": "resetuser@example.invalid",
                "otp": otp_code,
                "new_password": "new-password-456",
                "csrf": "a" * 64,
            },
            return_headers=True,
        )
        self.assertEqual(status, 303)
        location = dict(headers).get(b"location", b"").decode()
        self.assertEqual(location, "/login?reset=1")

        with main.db() as c:
            sessions_left = c.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id=?", (self.user_id,)
            ).fetchone()[0]
            self.assertEqual(sessions_left, 0)
            codes_left = c.execute(
                "SELECT COUNT(*) FROM password_reset_codes WHERE user_id=?", (self.user_id,)
            ).fetchone()[0]
            self.assertEqual(codes_left, 0)

        # Cannot reuse OTP
        status, body = self.call(
            "/reset-password",
            method="POST",
            data={
                "email": "resetuser@example.invalid",
                "otp": otp_code,
                "new_password": "another-password-789",
                "csrf": "a" * 64,
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("OTP ไม่ถูกต้องหรือหมดอายุ", body)

        # Can login with new password, not old password
        status, _, _ = self.call(
            "/login",
            method="POST",
            data={
                "email": "resetuser@example.invalid",
                "password": "old-password-123",
                "csrf": "a" * 64,
            },
            return_headers=True,
        )
        self.assertEqual(status, 200)

        status, _, _ = self.call(
            "/login",
            method="POST",
            data={
                "email": "resetuser@example.invalid",
                "password": "new-password-456",
                "csrf": "a" * 64,
            },
            return_headers=True,
        )
        self.assertEqual(status, 303)

    def test_reset_at_exact_expiry(self):
        with (
            patch.object(auth, "smtp_settings", return_value={}),
            patch.object(auth, "send_password_reset_email") as send,
        ):
            email = "resetuser@example.invalid"
            self.call("/forgot-password", method="POST", data={"email": email, "csrf": "a" * 64})
        with main.db() as c:
            row = c.execute(
                "SELECT created_at,expires_at FROM password_reset_codes WHERE user_id=?",
                (self.user_id,),
            ).fetchone()
        expiry = datetime.fromisoformat(row["expires_at"])
        self.assertEqual(expiry - datetime.fromisoformat(row["created_at"]), timedelta(minutes=10))
        self.assertFalse(
            auth.verify_reset_code(email, send.call_args.args[1], "new-password-123", now=expiry)
        )
        with main.db() as c:
            self.assertIsNone(
                c.execute(
                    "SELECT user_id FROM password_reset_codes WHERE user_id=?", (self.user_id,)
                ).fetchone()
            )

    def test_permanent_failure_does_not_retry(self):
        with (
            patch.object(auth, "smtp_settings", return_value={}),
            patch.object(
                auth,
                "send_password_reset_email",
                side_effect=auth.smtplib.SMTPDataError(550, b"Rejected"),
            ) as send,
            self.assertLogs(main.logger, "ERROR"),
        ):
            status, body = self.call(
                "/forgot-password",
                method="POST",
                data={"email": "resetuser@example.invalid", "csrf": "a" * 64},
            )
        self.assertEqual(status, 200)
        self.assertIn('action="/reset-password"', body)
        send.assert_called_once()
        with main.db() as c:
            self.assertIsNone(
                c.execute(
                    "SELECT user_id FROM password_reset_codes WHERE user_id=?", (self.user_id,)
                ).fetchone()
            )

    def test_max_attempts(self):
        env = {
            "SMTP_HOST": "smtp.example.invalid",
            "SMTP_PORT": "587",
            "SMTP_USER": "mailer@example.invalid",
            "SMTP_PASSWORD": "secret",
            "SMTP_FROM": "mailer@example.invalid",
        }
        sent = []
        with (
            patch.dict(os.environ, env, clear=False),
            patch.object(
                auth, "send_password_reset_email", side_effect=lambda e, code, s: sent.append(code)
            ),
        ):
            self.call(
                "/forgot-password",
                method="POST",
                data={"email": "resetuser@example.invalid", "csrf": "a" * 64},
            )
        otp_code = sent[0]
        wrong_code = "999999" if otp_code != "999999" else "000000"

        for _ in range(5):
            status, body = self.call(
                "/reset-password",
                method="POST",
                data={
                    "email": "resetuser@example.invalid",
                    "otp": wrong_code,
                    "new_password": "new-password-456",
                    "csrf": "a" * 64,
                },
            )
            self.assertEqual(status, 200)
            self.assertIn("OTP ไม่ถูกต้องหรือหมดอายุ", body)

        # Even the real OTP is now invalidated after 5 failed attempts
        status, body = self.call(
            "/reset-password",
            method="POST",
            data={
                "email": "resetuser@example.invalid",
                "otp": otp_code,
                "new_password": "new-password-456",
                "csrf": "a" * 64,
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("OTP ไม่ถูกต้องหรือหมดอายุ", body)


if __name__ == "__main__":
    unittest.main()
