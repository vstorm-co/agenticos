"""The one size limit that runs before a request body is read.

Every other one in this codebase measures bytes that have already arrived, which is
the whole point of this module: FastAPI resolves an `UploadFile` parameter before the
handler runs, so `POST /api/v1/embed/{key}/files` had spooled a stranger's entire
body to disk and copied it into memory before `accept_upload` compared it to a 5MB
cap. Five of those a minute per address, with no account behind any of them.

What is asserted here is what a caller sees and, for the refusal, that the body was
never asked for - a test that only checked the status would pass over a middleware
that read the request and then refused it.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.body_limit import BodySizeLimitMiddleware, max_body_bytes
from app.core.config import settings
from app.main import app

pytestmark = pytest.mark.anyio


class TestTheCapItself:
    def test_it_follows_the_largest_upload_the_api_accepts(self, monkeypatch):
        """Derived rather than configured, so a deployment raising the upload limit
        has raised this. A second number to keep in step with the first is a number
        that ends up below it."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 50)
        fifty = max_body_bytes()
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 200)

        assert max_body_bytes() > fifty

    def test_it_follows_the_chat_ceiling_when_that_is_the_larger(self, monkeypatch):
        """This middleware is global; the upload ceilings are per surface.

        The name of the test above is the invariant, and it stopped being true
        the moment chat got a ceiling of its own: derived from
        `MAX_UPLOAD_SIZE_MB` alone, a chat limit configured above the knowledge
        base's would be unreachable - a 413 from here before the route that
        enforces it ran, so the setting could not raise the limit it names
        (#498).
        """
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 50)
        monkeypatch.setattr(settings, "CHAT_MAX_UPLOAD_SIZE_MB", 100)

        assert max_body_bytes() > 100 * 1024 * 1024

    def test_it_follows_the_dataset_import_ceiling_when_that_is_the_larger(self, monkeypatch):
        """An import limit set in bytes above every upload limit is reachable too."""
        for name in (
            "MAX_UPLOAD_SIZE_MB",
            "CHAT_MAX_UPLOAD_SIZE_MB",
            "EMBED_MAX_UPLOAD_SIZE_MB",
            "ML_MAX_UPLOAD_SIZE_MB",
        ):
            monkeypatch.setattr(settings, name, 10)
        monkeypatch.setattr(settings, "DATASET_IMPORT_MAX_BYTES", 100 * 1024 * 1024)

        assert max_body_bytes() > 100 * 1024 * 1024

    def test_complete_skill_packages_remain_reachable_with_lower_unrelated_upload_caps(
        self, monkeypatch
    ):
        from app.core.skill_files import MAX_SKILL_PACKAGE_BYTES

        for name in (
            "MAX_UPLOAD_SIZE_MB",
            "CHAT_MAX_UPLOAD_SIZE_MB",
            "EMBED_MAX_UPLOAD_SIZE_MB",
            "ML_MAX_UPLOAD_SIZE_MB",
        ):
            monkeypatch.setattr(settings, name, 1)
        monkeypatch.setattr(settings, "DATASET_IMPORT_MAX_BYTES", 1024)
        assert max_body_bytes() > MAX_SKILL_PACKAGE_BYTES

    def test_it_leaves_room_for_the_envelope_around_a_file(self, monkeypatch):
        """A multipart body is the file plus boundaries, part headers and any other
        field the form carries. A cap at exactly the file size refuses an upload at
        its own documented limit."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 50)

        assert max_body_bytes() > 50 * 1024 * 1024


class TestWhatAnOverLargeRequestGets:
    @staticmethod
    async def _post(length: str | None) -> object:
        headers = {"content-type": "application/octet-stream"}
        if length is not None:
            headers["content-length"] = length
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(
                "POST", "/api/v1/embed/some-key/files", headers=headers, content=b""
            )

    async def test_a_declared_length_over_the_cap_is_refused(self, monkeypatch):
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        response = await self._post(str(500 * 1024 * 1024))

        assert response.status_code == 413

    @staticmethod
    async def _post_dictation(origin: str, path: str) -> object:
        headers = {
            "content-type": "application/octet-stream",
            "content-length": str(500 * 1024 * 1024),
            "origin": origin,
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request("POST", path, headers=headers, content=b"")

    async def test_a_widget_can_read_that_its_recording_was_too_large(self, monkeypatch):
        """A widget posts from somebody else's site, and a refusal it cannot read
        reaches its `fetch` as a network error - "offline" for a recording that
        was simply too long (#1797)."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        response = await self._post_dictation("https://shop.example", "/api/v1/embed/k/dictation")

        assert response.status_code == 413
        assert response.headers["access-control-allow-origin"] == "https://shop.example"

    async def test_a_dictation_without_an_origin_gets_no_cors_header(self, monkeypatch):
        """Same-origin and server-to-server callers send no `Origin`; there is
        nobody to name, so nothing is echoed."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
        headers = {
            "content-type": "application/octet-stream",
            "content-length": str(500 * 1024 * 1024),
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.request(
                "POST", "/api/v1/embed/k/dictation", headers=headers, content=b""
            )

        assert response.status_code == 413
        assert "access-control-allow-origin" not in response.headers

    async def test_no_other_route_echoes_an_origin(self, monkeypatch):
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        response = await self._post_dictation("https://shop.example", "/api/v1/embed/k/files")

        assert response.status_code == 413
        assert "access-control-allow-origin" not in response.headers

    @pytest.mark.parametrize("path", ["editions", "editions/preview"])
    async def test_a_grouping_of_files_gets_no_room_for_a_file(self, path: str) -> None:
        async def post(megabytes: int) -> int:
            headers = {"content-length": str(megabytes * 1024 * 1024)}
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post(f"/api/v1/kb/some-id/{path}", headers=headers)
            return response.status_code

        assert max_body_bytes() > 11 * 1024 * 1024
        assert await post(11) == 413
        assert await post(9) != 413

    async def test_the_refusal_is_the_envelope_the_rest_of_the_api_answers(self, monkeypatch):
        """A middleware sits above the exception handlers, so this envelope is built
        by hand - which is exactly why it is worth asserting. A client parsing our
        errors should not need to know which layer produced one."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        response = await self._post(str(500 * 1024 * 1024))

        assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"
        assert response.json()["error"]["details"] == {"limit_mb": 1}

    async def test_a_body_inside_the_cap_reaches_the_route(self, monkeypatch):
        """Not a 413, and that is the assertion: a cap that refuses everything is
        indistinguishable from one that works, until somebody uploads a file."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 50)

        response = await self._post("100")

        assert response.status_code != 413

    async def test_a_request_that_declares_no_length_is_let_through(self, monkeypatch):
        """A chunked upload declares none. Refusing it here would refuse a shape the
        route supports for a header it does not read; the per-route caps still
        measure the bytes."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        response = await self._post(None)

        assert response.status_code != 413

    async def test_a_length_that_is_not_a_number_is_let_through(self, monkeypatch):
        """Same reasoning. An unparsable `Content-Length` is not a size, and turning
        it into a refusal is a new way to fail."""
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        response = await self._post("about a gigabyte")

        assert response.status_code != 413


class TestWhatItDoesNotTouch:
    async def test_a_lifespan_or_websocket_scope_passes_straight_through(self):
        """The scope has no `content-length` to read and no response to send, so the
        guard must hand it on rather than answering it."""
        seen: list[str] = []

        async def app_stub(scope, receive, send) -> None:
            seen.append(scope["type"])

        await BodySizeLimitMiddleware(app_stub)({"type": "websocket"}, None, None)

        assert seen == ["websocket"]

    async def test_a_get_with_no_body_is_not_read_for_one(self, monkeypatch):
        monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/health")

        assert response.status_code == 200


async def test_portable_zip_allowance_does_not_widen_other_routes() -> None:
    from starlette.responses import Response
    from starlette.types import Receive, Scope, Send

    async def accepted(scope: Scope, receive: Receive, send: Send) -> None:
        await Response(status_code=204)(scope, receive, send)

    transport = ASGITransport(app=BodySizeLimitMiddleware(accepted))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        upload = "/api/v1/portability/operation/upload"
        assert (
            await client.put(
                upload, headers={"content-length": str(512 * 1024 * 1024)}, content=b""
            )
        ).status_code == 204
        over = await client.put(
            upload, headers={"content-length": str(512 * 1024 * 1024 + 1)}, content=b""
        )
        assert over.status_code == 413 and over.json()["error"]["details"]["limit_mb"] == 512
        ordinary = await client.post(
            "/api/v1/portability/operation/apply",
            headers={"content-length": str(512 * 1024 * 1024)},
            content=b"",
        )
        assert ordinary.status_code == 413
