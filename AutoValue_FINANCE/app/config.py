import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("AUTOVALUE_DATA_DIR", str(ROOT))).resolve()
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "autovalue.db"
UPLOAD = (DATA / "uploads") if DATA != ROOT else ROOT / "static" / "uploads"
MODELS = (DATA / "models") if DATA != ROOT else ROOT / "static" / "models"
MODELS.mkdir(parents=True, exist_ok=True)
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")

if SITE_URL:
    parsed = urlsplit(SITE_URL)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("SITE_URL must be an origin, e.g. https://your-domain.com")
INDEXING = os.environ.get("ALLOW_INDEXING") == "1" and SITE_URL.startswith("https://")
SECURE_COOKIES = os.environ.get("SECURE_COOKIES") == "1"
MEDIA_LIMIT_BYTES = 512 * 1024 * 1024
MEDIA_RESERVE_BYTES = 256 * 1024 * 1024
logger = logging.getLogger(__name__)
UPLOAD.mkdir(parents=True, exist_ok=True)
BACKUP_MEDIA = os.getenv("BACKUP_MEDIA", "1") == "1"
