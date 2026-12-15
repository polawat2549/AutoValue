import logging
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
# Never open a pre-existing database, including one supplied by a host environment.
_demo_dir = TemporaryDirectory(prefix="autovalue-demo-")
DATA = Path(_demo_dir.name)
DB = DATA / "autovalue.db"
SITE_URL = ""
INDEXING = False
SECURE_COOKIES = True
logger = logging.getLogger(__name__)
