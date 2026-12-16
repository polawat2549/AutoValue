"""Keep one verified local copy of each immutable upload, outside static files."""

import shutil
import uuid
from hashlib import file_digest
from pathlib import Path

from app.config import BACKUP_MEDIA, DATA, MEDIA_RESERVE_BYTES, MODELS, UPLOAD


def digest(path: Path) -> bytes:
    with path.open("rb") as f:
        return file_digest(f, "sha256").digest()


def sync_media():
    if not BACKUP_MEDIA:
        return
    for directory in (UPLOAD, MODELS):
        target = DATA / "backups" / "media" / directory.name
        target.mkdir(parents=True, exist_ok=True)
        for source in directory.iterdir():
            if source.is_symlink() or not source.is_file():
                continue
            copy = target / source.name
            if copy.is_symlink():
                raise ValueError("Unexpected media link")
            if copy.is_file() and digest(copy) == digest(source):
                continue
            if shutil.disk_usage(target).free < source.stat().st_size + MEDIA_RESERVE_BYTES:
                raise OSError("Media backup requires more disk space")
            temp = target / (uuid.uuid4().hex + ".part")
            try:
                shutil.copyfile(source, temp)
                if digest(temp) != digest(source):
                    raise ValueError("Media copy mismatch")
                temp.replace(copy)
            finally:
                temp.unlink(missing_ok=True)
