"""Isolate suites because legacy test fixtures own a module-level temporary database."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
files = sorted((root / "tests").rglob("test_*.py"))
if not files:
    raise SystemExit("No tests found")
failed = []
for test in files:
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("SMTP_")}
        env.update(
            AUTOVALUE_DATA_DIR=tmp,
            SEED_DEMO="0",
            ALLOW_INDEXING="0",
            SITE_URL="",
            SECURE_COOKIES="0",
        )
        print(test.name, flush=True)
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--disable-warnings", "--tb=short", str(test)],
            env=env,
            cwd=root,
        )
        if result.returncode:
            failed.append(test.name)
if failed:
    raise SystemExit("Failed: " + ", ".join(failed))
