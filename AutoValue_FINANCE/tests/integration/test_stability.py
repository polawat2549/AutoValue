import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_admin import main, request


class StabilityTests(unittest.TestCase):
    def test_health_does_not_create_missing_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.db"
            with patch("app.modules.system.router.DB", path), self.assertLogs(main.logger, "ERROR"):
                self.assertEqual(asyncio.run(request("/health"))[0], 503)
                self.assertFalse(path.exists())
                path.touch()
                self.assertEqual(asyncio.run(request("/health"))[0], 503)

    def test_lock_and_recovery(self):
        connect = sqlite3.connect

        def quick_connect(*args, **kwargs):
            kwargs["timeout"] = 0.05
            return connect(*args, **kwargs)

        with main.db() as writer:
            writer.execute("BEGIN EXCLUSIVE")
            with patch.object(sqlite3, "connect", quick_connect), self.assertLogs(main.logger):
                self.assertEqual(asyncio.run(request("/health"))[0], 503)
                status, body, headers = asyncio.run(request("/admin", return_headers=True))
                self.assertEqual(status, 503)
                self.assertIn((b"retry-after", b"2"), headers)
                self.assertNotIn("locked", body)
        self.assertEqual(asyncio.run(request("/health"))[0], 200)
