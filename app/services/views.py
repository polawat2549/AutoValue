"""Aggregate reads for the single-worker SQLite deployment."""

from collections import Counter
from threading import Lock

from app.database.connection import db

_pending = Counter()
_guard = Lock()


def visit(car_id):
    with _guard:
        _pending[car_id] += 1


def flush():
    with _guard:
        if not _pending:
            return
        with db() as c:
            c.executemany(
                "UPDATE cars SET views=views+? WHERE id=?", [(n, i) for i, n in _pending.items()]
            )
        _pending.clear()


def clear():
    with _guard:
        _pending.clear()
