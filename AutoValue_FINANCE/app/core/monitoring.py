"""Process-local alerts. Never retain request bodies, addresses or secrets."""

import logging
from datetime import datetime, timezone
from threading import Lock

_lock = Lock()
_alerts = {}
log = logging.getLogger("app.config")


def report(service: str) -> None:
    with _lock:
        _alerts[service] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    log.error("Service failure: %s", service)


def recover(service: str) -> None:
    with _lock:
        _alerts.pop(service, None)


def alerts() -> dict[str, str]:
    with _lock:
        return _alerts.copy()
