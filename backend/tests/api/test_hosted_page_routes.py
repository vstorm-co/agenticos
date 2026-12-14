"""What a hosted page's own endpoints answer, and to whom.

The service decides everything; these three assertions are about the HTTP shape,
which the service cannot express: that hosting off is a 404 rather than a 403,
that the page's config needs no `Origin` where every other embed route demands
one, and that a logo nobody uploaded is absent rather than a 500.

`tests/api/test_platform_routes.py` is what asserts both routes are *deliberately*
open, with the reason written beside them.
"""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.main import app
from app.services.agent_embed import AgentEmbedService

pytestmark = pytest.mark.anyio


@pytest.fixture
def client_and_service(mock_redis: MagicMock):
    service = MagicMock(spec=AgentEmbedService)
    app.dependency_overrides[deps.get_agent_embed_service] = lambda: service
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    yield service
    app.dependency_overrides.clear()


async def _get(path: str) -> object:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path)


async def test_upload_read_stops_one_byte_above_the_public_limit(monkeypatch, client_and_service):
    from app.api.routes.v1.embed import embed_upload

    monkeypatch.setattr(settings, "EMBED_MAX_UPLOAD_SIZE_MB", 1)
    upload = MagicMock(filename="a.txt", content_type="text/plain")
    upload.read = AsyncMock(return_value=b"text")

    client_and_service.find_page.return_value = MagicMock()
    client_and_service.accept_upload.return_value = MagicMock(id=uuid4(), filename="a.txt")
    await embed_upload("key", client_and_service, upload, uuid4().hex)
    upload.read.assert_awaited_once_with(1024**2 + 1)


class TestTheHostedConfig:
    async def test_an_embed_nobody_hosted_answers_404(self, client_and_service):
        """404 rather than 403: a key that names nothing and a key whose page is
        not published are the same amount of information to give away."""
        client_and_service.find_page = AsyncMock(return_value=None)

        assert (await _get("/api/v1/embed/some-key/hosted")).status_code == 404

    async def test_a_hosted_page_is_configured_without_an_origin(self, client_and_service):
        """Every other route here demands an `Origin` on the allow-list. This one
        does not, because an allow-list is a rule about other people's sites and
        this page is ours - and a server-rendered page sends no `Origin` at all."""
        client_and_service.find_page = AsyncMock(return_value=MagicMock())
        client_and_service.page_config = AsyncMock(
            return_value={
                "title": "Refunds",
                "welcome": "",
                "accent": "#4f46e5",
                "logo_url": None,
                "agent_name": "Refund helper",
                "variables": [],
            }
        )

        response = await _get("/api/v1/embed/some-key/hosted")

        assert response.status_code == 200
        assert response.json()["title"] == "Refunds"


def _store(monkeypatch, root, storage_path: str, data: bytes) -> str:
    """Write `data` where the local backend would have, and return its storage path.

    The route takes a storage path rather than a path on this host since #1423.
    """
    monkeypatch.setattr(settings, "MEDIA_DIR", root)
    target = root / storage_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return storage_path


class TestTheHostedLogo:
    async def test_a_page_with_no_logo_answers_404(self, client_and_service):
        """Not a 500, and not an empty 200: `<img>` handles a 404 and shows the
        alternative, which is what a page with no logo should look like."""
        client_and_service.page_logo_path = AsyncMock(return_value=None)

        assert (await _get("/api/v1/embed/some-key/logo")).status_code == 404

    @pytest.mark.parametrize("name", ["logo.html", "logo.svg", "logo.xhtml", "logo"])
    async def test_a_stored_file_that_is_not_an_image_is_not_served(
        self, client_and_service, tmp_path, monkeypatch, name
    ):
        """The one route on this surface that hands out a *file*, and the type it
        answers with decides what a browser does with it. Every upload path feeding
        this one - a page's own logo, an agent's avatar, an organization's -
        validated the `Content-Type` a client *declared* rather than the bytes, and
        the stored name keeps the extension that client chose. So `logo.html` gets
        here, a bare `FileResponse` guesses `text/html` from the suffix, and the
        frontend proxies that from the origin the hosted page runs on under
        `script-src 'unsafe-inline'` - a stored XSS reachable by anyone with the
        link. Refused on the way out, so a file already on disk cannot be one.
        """
        client_and_service.page_logo_path = AsyncMock(
            return_value=_store(
                monkeypatch,
                tmp_path,
                f"embeds/e/{name}",
                b"<script>fetch('/api/v1/users/me')</script>",
            )
        )

        assert (await _get("/api/v1/embed/some-key/logo")).status_code == 404

    async def test_an_image_is_served_with_its_type_pinned_and_sniffing_off(
        self, client_and_service, tmp_path, monkeypatch
    ):
        client_and_service.page_logo_path = AsyncMock(
            return_value=_store(monkeypatch, tmp_path, "embeds/e/logo.png", b"\x89PNG\r\n\x1a\n")
        )

        response = await _get("/api/v1/embed/some-key/logo")

        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.headers["x-content-type-options"] == "nosniff"


class TestTheWidgetsPicture:
    """`/avatar` hands out the agent's uploaded picture for a widget (#2006), on the
    same terms `/logo` hands out a page's: typed from the bytes, 404 otherwise."""

    async def test_a_widget_with_no_picture_answers_404(self, client_and_service):
        client_and_service.widget_avatar_path = AsyncMock(return_value=None)

        assert (await _get("/api/v1/embed/some-key/avatar")).status_code == 404

    async def test_a_stored_file_that_is_not_an_image_is_not_served(
        self, client_and_service, tmp_path, monkeypatch
    ):
        client_and_service.widget_avatar_path = AsyncMock(
            return_value=_store(monkeypatch, tmp_path, "avatars/a/face.html", b"<script></script>")
        )

        assert (await _get("/api/v1/embed/some-key/avatar")).status_code == 404

    async def test_an_image_is_served_with_its_type_pinned(
        self, client_and_service, tmp_path, monkeypatch
    ):
        client_and_service.widget_avatar_path = AsyncMock(
            return_value=_store(monkeypatch, tmp_path, "avatars/a/face.png", b"\x89PNG\r\n\x1a\n")
        )

        response = await _get("/api/v1/embed/some-key/avatar")

        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.headers["x-content-type-options"] == "nosniff"
