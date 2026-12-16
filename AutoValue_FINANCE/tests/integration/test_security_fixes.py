import asyncio
import hashlib
import io
import json
import struct
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image
from test_admin import main, request

from admin_extra import LocalRequestGate
from app.modules.cars import media
from app.modules.cars import router as cars
from app.services import storage_service as storage


class RequestGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_incomplete_public_form_does_not_block_health(self):
        waiting = asyncio.Event()
        release = asyncio.Event()
        scope = dict(
            type="http",
            asgi={"version": "3.0"},
            http_version="1.1",
            method="POST",
            scheme="http",
            path="/register",
            raw_path=b"/register",
            query_string=b"",
            headers=[
                (b"host", b"localhost"),
                (b"content-type", b"application/x-www-form-urlencoded"),
            ],
            client=("127.0.0.1", 1),
            server=("localhost", 80),
            root_path="",
        )

        async def receive():
            waiting.set()
            await release.wait()
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            pass

        slow = asyncio.create_task(main.app(scope, receive, send))
        await waiting.wait()
        try:
            status, _ = await asyncio.wait_for(request("/health", user=None), 1)
            self.assertEqual(status, 200)
        finally:
            release.set()
            await slow

    async def test_stalled_request_does_not_block_another_request(self):
        waiting = asyncio.Event()
        release = asyncio.Event()

        async def app(scope, receive, send):
            if scope["path"] == "/slow":
                waiting.set()
                await release.wait()
            elif scope["path"] == "/restore":
                with gate.restore():
                    self.fail("Restore must not overlap an active request")

        gate = LocalRequestGate(app)
        slow = asyncio.create_task(gate({"type": "http", "path": "/slow"}, None, None))
        await waiting.wait()
        try:
            await asyncio.wait_for(gate({"type": "http", "path": "/health"}, None, None), 0.5)
            with self.assertRaises(HTTPException) as error:
                await gate({"type": "http", "path": "/restore"}, None, None)
            self.assertEqual(error.exception.status_code, 409)
        finally:
            release.set()
            await slow

    async def test_restore_requires_exclusive_admission_and_releases_on_failure(self):
        async def app(scope, receive, send):
            if scope["path"] == "/restore":
                with gate.restore():
                    messages = []

                    async def send(message):
                        messages.append(message)

                    await gate({"type": "http", "path": "/health"}, None, send)
                    self.assertEqual(messages[0]["status"], 503)
                    raise ValueError("restore failed")

        gate = LocalRequestGate(app)
        with self.assertRaises(ValueError):
            await gate({"type": "http", "path": "/restore"}, None, None)
        await gate({"type": "http", "path": "/health"}, None, None)


def multipart(field, content, filename, fields=None):
    boundary = "SecurityRegressionBoundary"
    body = (
        "--"
        + boundary
        + '\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n'
        + "a" * 64
        + "\r\n"
    ).encode()
    for key, value in (fields or {}).items():
        body += (
            "--"
            + boundary
            + '\r\nContent-Disposition: form-data; name="'
            + key
            + '"\r\n\r\n'
            + str(value)
            + "\r\n"
        ).encode()
    body += (
        "--"
        + boundary
        + '\r\nContent-Disposition: form-data; name="'
        + field
        + '"; filename="'
        + filename
        + '"\r\nContent-Type: application/octet-stream\r\n\r\n'
    ).encode()
    return dict(
        raw=body + content + ("\r\n--" + boundary + "--\r\n").encode(),
        content_type="multipart/form-data; boundary=" + boundary,
    )


class MediaStorageTests(unittest.TestCase):
    def setUp(self):
        for folder in (main.UPLOAD, main.MODELS):
            for path in folder.iterdir():
                if path.is_file():
                    path.unlink()
        with main.db() as c:
            c.execute("DELETE FROM cars")
            c.execute("DELETE FROM sessions")
            c.execute("DELETE FROM users")
            c.execute(
                "INSERT INTO users(id,name,email,password_hash) VALUES(1,'Seller','seller@example.invalid','unused')"
            )
            c.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (
                    hashlib.sha256(b"member").hexdigest(),
                    1,
                    (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                ),
            )
            c.execute(
                "INSERT INTO cars(id,user_id,brand,model,year,mileage,price) VALUES(1,1,'Toyota','Test',2021,1000,300000)"
            )
        content = json.dumps({"asset": {"version": "2.0"}, "meshes": [{}]}).encode()
        content += b" " * (-len(content) % 4)
        self.glb = (
            struct.pack("<4sIIII", b"glTF", 2, 20 + len(content), len(content), 0x4E4F534A)
            + content
        )
        image = io.BytesIO()
        Image.new("RGB", (2, 2)).save(image, format="PNG")
        self.png = image.getvalue()

    def upload_model(self):
        return asyncio.run(
            request(
                "/cars/1/model", "POST", user="member", **multipart("model", self.glb, "car.glb")
            )
        )[0]

    def test_replacements_count_existing_retained_bytes_and_preserve_old_files(self):
        legacy = main.UPLOAD / "legacy.png"
        legacy.write_bytes(self.png)
        limit = len(self.png) + len(self.glb) * 2
        with patch.object(storage, "MEDIA_LIMIT_BYTES", limit, create=True):
            self.assertEqual(self.upload_model(), 303)
            self.assertEqual(self.upload_model(), 303)
            self.assertEqual(self.upload_model(), 413)
        self.assertEqual(legacy.read_bytes(), self.png)
        self.assertEqual(len(list(main.MODELS.iterdir())), 2)

    def test_truncated_photos_are_rejected_before_storage(self):
        fields = dict(car_id=1, brand="Toyota", model="Test", year=2021, mileage=1000, price=300000)
        for route, name in [("/cars/save", "image"), ("/cars/1/photos", "photos")]:
            with self.subTest(route=route):
                payload = multipart(name, self.png[:12], "bad.png", fields)
                response = asyncio.run(request(route, "POST", user="member", **payload))
                self.assertEqual(response[0], 400)
                self.assertFalse(list(main.UPLOAD.iterdir()))

    def test_gallery_and_cover_use_the_same_budget(self):
        with patch.object(storage, "MEDIA_LIMIT_BYTES", 1, create=True):
            status = asyncio.run(
                request(
                    "/cars/1/photos",
                    "POST",
                    user="member",
                    **multipart("photos", self.png, "car.png"),
                )
            )[0]
            self.assertEqual(status, 413)
            from starlette.datastructures import UploadFile

            with self.assertRaises(HTTPException):
                storage.save_image(UploadFile(io.BytesIO(self.png), filename="car.png"))
        self.assertFalse(list(main.UPLOAD.iterdir()))

    def test_failed_database_update_cleans_only_the_new_model(self):
        self.assertEqual(self.upload_model(), 303)
        old_files = set(main.MODELS.iterdir())
        with patch.object(media, "audit_record", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                self.upload_model()
        self.assertEqual(set(main.MODELS.iterdir()), old_files)

    def test_cover_and_gallery_cleanup_after_failed_database_write(self):
        fields = dict(car_id=1, brand="Toyota", model="Test", year=2021, mileage=1000, price=300000)
        cover = multipart("image", self.png, "cover.png", fields)
        gallery = multipart("photos", self.png, "photo.png")
        for route, payload in [("/cars/save", cover), ("/cars/1/photos", gallery)]:
            with self.subTest(route=route):
                with patch.object(
                    cars if route == "/cars/save" else media,
                    "audit_record",
                    side_effect=RuntimeError("audit failed"),
                ):
                    with self.assertRaises(RuntimeError):
                        asyncio.run(request(route, "POST", user="member", **payload))
                self.assertFalse(list(main.UPLOAD.iterdir()))
                self.assertEqual(
                    asyncio.run(request(route, "POST", user="member", **payload))[0], 303
                )
                self.assertEqual(len(list(main.UPLOAD.iterdir())), 1)
                for path in main.UPLOAD.iterdir():
                    path.unlink()

    def test_free_space_reserve_and_concurrent_budget_checks(self):
        with patch.object(storage, "MEDIA_RESERVE_BYTES", 2**63, create=True):
            self.assertEqual(self.upload_model(), 507)
        with patch.object(storage, "MEDIA_LIMIT_BYTES", len(self.glb), create=True):
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = list(workers.map(lambda _: self.upload_model(), range(2)))
            self.assertEqual(sorted(results), [303, 413])
        self.assertEqual(len(list(main.MODELS.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
