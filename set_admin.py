"""Local operator command. Never exposed as an HTTP endpoint."""

import argparse

from main import db

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    with db() as c:
        row = c.execute(
            "SELECT id FROM users WHERE lower(email)=?", (args.email.strip().lower(),)
        ).fetchone()
        if not row:
            raise SystemExit(
                "Account not found. Register in AutoValue first. No permissions changed."
            )
        c.execute("UPDATE users SET is_admin=? WHERE id=?", (0 if args.revoke else 1, row["id"]))
    print("Administrator access " + ("revoked." if args.revoke else "granted."))
