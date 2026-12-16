"""HTTP tests run only on loopback, with fresh cookies and private application data."""

import os
import socket
import threading
import time
import urllib.request
from http.cookiejar import CookieJar
from urllib.parse import urlencode

import pytest
import uvicorn


@pytest.fixture(scope="session")
def isolated_app(tmp_path_factory):
    data = tmp_path_factory.mktemp("autovalue")
    with pytest.MonkeyPatch.context() as env:
        for name in list(os.environ):
            if name.startswith("SMTP_"):
                env.delenv(name)
        env.setenv("AUTOVALUE_DATA_DIR", str(data))
        env.setenv("SECURE_COOKIES", "0")
        env.setenv("SEED_DEMO", "0")
        import main

        assert main.DB.parent == data.resolve(), "Run E2E tests in a separate process"
        yield main.app


class Client:
    def __init__(self, base):
        self.base = base
        self.cookies = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.cookies)
        )

    def fetch(self, path, **data):
        if data:
            data["csrf"] = next(c.value for c in self.cookies if c.name == "csrf")
        payload = urlencode(data).encode() if data else None
        with self.opener.open(self.base + path, payload, timeout=12) as response:
            return response.read().decode()


@pytest.fixture
def site(isolated_app, monkeypatch):
    original = socket.socket.connect

    def local_only(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in (
            "127.0.0.1",
            "::1",
        ):
            raise AssertionError("Only loopback connections are allowed during E2E tests")
        return original(sock, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)
    server = uvicorn.Server(uvicorn.Config(isolated_app, log_level="error", access_log=False))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = "http://127.0.0.1:" + str(sock.getsockname()[1])
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 10
            while not server.started and time.monotonic() < until:
                time.sleep(0.02)
            assert server.started
            yield lambda: Client(base)
        finally:
            server.should_exit = True
            thread.join(15)
            assert not thread.is_alive()
