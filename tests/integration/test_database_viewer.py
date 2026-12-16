import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

import database_viewer as viewer


class DatabaseViewerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "autovalue.db"
        with sqlite3.connect(self.path) as connection:
            connection.executescript("""
                CREATE TABLE users(id INTEGER, name TEXT, email TEXT, password_hash TEXT, created_at TEXT);
                INSERT INTO users VALUES(1, 'Example', 'sample@example.invalid', 'SECRET_PASSWORD_HASH', '2026-11-05');
                CREATE TABLE sessions(token_hash TEXT, user_id INTEGER, expires_at TEXT);
                INSERT INTO sessions VALUES('SECRET_SESSION_HASH', 1, '2026-12-01');
                CREATE TABLE cars(id INTEGER, brand TEXT, price INTEGER);
            """)
            connection.executemany(
                "INSERT INTO cars VALUES(?, ?, ?)",
                [(n, "Toyota" if n < 30 else "Honda", n * 10000) for n in range(1, 41)],
            )
        connection.close()
        self.binding = patch.object(viewer, "DB", self.path)
        self.binding.start()
        self.request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/",
                "headers": [],
                "scheme": "http",
                "server": ("127.0.0.1", 8011),
                "client": ("127.0.0.1", 12345),
                "query_string": b"",
            }
        )

    def tearDown(self):
        self.binding.stop()
        self.folder.cleanup()

    def browse(self, table="cars", q="", page=1):
        return viewer.browse(self.request, table, q, page)

    def test_pagination_and_search(self):
        result = self.browse()
        self.assertEqual(len(result.context["rows"]), 25)
        self.assertEqual(result.context["total"], 40)
        self.assertEqual(result.context["pages"], 2)
        self.assertEqual(self.browse(page=999).context["page"], 2)
        self.assertEqual(self.browse(q="Honda").context["total"], 11)

    def test_search_is_literal_and_parameterized(self):
        for query in ["%", "_", "\\", "' OR 1=1 --", "<script>alert(1)</script>"]:
            self.assertEqual(self.browse(q=query).context["total"], 0)

    def test_private_columns_never_rendered_or_searched(self):
        for table, secret in [
            ("users", "SECRET_PASSWORD_HASH"),
            ("sessions", "SECRET_SESSION_HASH"),
        ]:
            result = self.browse(table=table)
            self.assertNotIn(secret, result.body.decode())
            self.assertNotIn("password_hash", result.body.decode())
            self.assertNotIn("token_hash", result.body.decode())
            self.assertEqual(self.browse(table=table, q=secret).context["total"], 0)

    def test_unknown_table_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            self.browse(table="sqlite_master")
        self.assertEqual(raised.exception.status_code, 404)

    def test_database_is_read_only(self):
        with viewer.connect() as connection:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("UPDATE users SET name='changed'")
            self.assertEqual(connection.execute("SELECT name FROM users").fetchone()[0], "Example")

    def test_missing_database_not_created(self):
        missing = Path(self.folder.name) / "missing.db"
        with patch.object(viewer, "DB", missing):
            with self.assertRaises(HTTPException):
                with viewer.connect():
                    pass
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
