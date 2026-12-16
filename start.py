"""Local launcher. Run using the project's virtual environment."""

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11 or newer is required.")
required = [
    "base.html",
    "index.html",
    "auth.html",
    "dashboard.html",
    "car_form.html",
    "detail.html",
    "estimate.html",
    "media.html",
    "finance.html",
]
missing = [name for name in required if not (ROOT / "templates" / name).is_file()]
if missing:
    raise SystemExit(
        "Missing templates: " + ", ".join(missing) + ". Extract the complete ZIP first."
    )
from main import app, db

if os.environ.get("SEED_DEMO") == "1":
    with db() as conn:
        empty = conn.execute("SELECT COUNT(*) FROM comparables").fetchone()[0] == 0
    if empty:
        sys.argv = [str(ROOT / "import_comparables.py")]
        runpy.run_path(sys.argv[0], run_name="__main__")
    from seed_demo import seed

    seed()
import uvicorn

print("Open http://127.0.0.1:8000 (Ctrl+C to stop)", flush=True)
uvicorn.run(app, access_log=False, host="127.0.0.1", port=8000)
