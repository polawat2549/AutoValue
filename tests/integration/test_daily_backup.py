import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_admin import main

import database_backup as backups


class DailyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.folder / "test.db"
        with main.db() as source, closing(sqlite3.connect(self.db)) as dest:
            source.backup(dest)
            dest.execute("CREATE TABLE marker(id INTEGER)")
            dest.execute("INSERT INTO marker VALUES(42)")
            dest.commit()
        self.enterContext(patch.multiple(backups, DB=self.db, BACKUPS=self.folder))

    def test_rotation_and_restore(self):
        manual = backups.backup()
        for day in range(1, 9):
            (self.folder / f"automatic_2020010{day}.db").touch()
        target = backups.daily_backup()
        self.assertEqual(len(list(self.folder.glob("automatic_*.db"))), 7)
        self.assertTrue(manual.exists())
        with closing(sqlite3.connect(self.db)) as dest:
            dest.execute("DELETE FROM marker")
            dest.commit()
        self.assertEqual(backups.daily_backup(), target)
        backups.restore(target)
        with closing(sqlite3.connect(self.db)) as dest:
            self.assertEqual(dest.execute("SELECT * FROM marker").fetchone(), (42,))

    def test_corrupt_daily_copy_is_rebuilt_and_restorable(self):
        target = backups.daily_backup()
        target.write_bytes(b"not a SQLite database")
        with self.assertLogs(backups.logger, "WARNING"):
            self.assertEqual(backups.daily_backup(), target)
        with closing(sqlite3.connect(self.db)) as dest:
            dest.execute("DELETE FROM marker")
            dest.commit()
        backups.restore(target)
        with closing(sqlite3.connect(self.db)) as dest:
            self.assertEqual(dest.execute("SELECT id FROM marker").fetchone(), (42,))

    def test_no_rotation_when_rebuild_fails(self):
        target = backups.daily_backup()
        for day in range(1, 8):
            (self.folder / f"automatic_2020010{day}.db").write_bytes(target.read_bytes())
        target.write_bytes(b"")
        with (
            patch.object(backups.shutil, "disk_usage") as usage,
            self.assertLogs(backups.logger, "WARNING"),
        ):
            usage.return_value.free = 0
            with self.assertRaises(OSError):
                backups.daily_backup()
        self.assertEqual(len(list(self.folder.glob("automatic_*.db"))), 8)
        self.assertEqual(target.read_bytes(), b"")
        with self.assertLogs(backups.logger, "WARNING"):
            backups.daily_backup()
        self.assertEqual(len(list(self.folder.glob("automatic_*.db"))), 7)
        self.assertTrue(backups.daily_copy_valid(target))

    def test_read_error_does_not_replace_snapshot(self):
        target = backups.daily_backup()
        with patch.object(backups, "validate_daily", side_effect=sqlite3.OperationalError("busy")):
            with self.assertRaises(sqlite3.OperationalError):
                backups.daily_backup()
        self.assertTrue(backups.daily_copy_valid(target))

    def test_failed_validation(self):
        with patch.object(backups, "validate", side_effect=ValueError):
            with self.assertRaises(ValueError):
                backups.daily_backup()
        self.assertFalse(list(self.folder.glob("automatic_*")))

    def test_startup(self):
        async def run():
            async with main.app.router.lifespan_context(main.app):
                await asyncio.sleep(0)

        asyncio.run(run())
        self.assertEqual(len(list(self.folder.glob("automatic_*.db"))), 1)
