"""Room previews extract text from a bounded public page, only on request."""

from unittest.mock import patch

import httpx2
import pytest

from app.core.pinned_http import PinnedAsyncClient
from app.schemas.room import RoomLinkPreview
from app.services.room_link import read_preview

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://example.org:8080/",
        "https://example.org/?code=x",
        "https://person@example.org",
        "https://127.0.0.1",
    ],
)
async def test_disallowed_preview_is_empty(url: str) -> None:
    assert await read_preview(url) == RoomLinkPreview()


@pytest.mark.parametrize(
    "status,kind,encoding",
    [
        (200, "text/html", "identity"),
        (302, "text/html", "identity"),
        (200, "application/json", "identity"),
        (200, "text/html", "gzip"),
    ],
)
async def test_preview_reads_only_an_uncompressed_html_head(
    status: int, kind: str, encoding: str
) -> None:
    def public_page(request: httpx2.Request) -> httpx2.Response:
        assert not request.url.fragment and not request.url.query
        assert request.headers["accept-encoding"] == "identity"
        body = (
            b'<head><title>Fallback</title><meta property="og:title" content="News &amp; notes"><meta name="description" content="Week   2"></head>'
            + b" " * 100000
        )
        return httpx2.Response(
            status,
            headers={"content-type": kind, "content-encoding": encoding},
            stream=httpx2.ByteStream(body),
        )

    client = PinnedAsyncClient(
        timeout=httpx2.Timeout(2), transport=httpx2.MockTransport(public_page)
    )
    with patch("app.services.room_link.PinnedAsyncClient", return_value=client):
        result = await read_preview("https://93.184.216.34/news#private")
    expected = (
        RoomLinkPreview(title="News & notes", description="Week 2")
        if status == 200 and kind == "text/html" and encoding == "identity"
        else RoomLinkPreview()
    )
    assert result == expected
    assert client.is_closed


@pytest.mark.parametrize("padding", [0, 100000])
async def test_short_pages_and_a_long_unfinished_head_have_a_read_limit(padding: int) -> None:
    def public_page(request: httpx2.Request) -> httpx2.Response:
        body = (
            b'<meta charset="utf-8"><title>Weekly news</title><meta name="description" content="team&amp;#39;s work">'
            + b" " * padding
            + b'<meta property="og:title" content="End">'
        )
        return httpx2.Response(
            200, headers={"content-type": "text/html"}, stream=httpx2.ByteStream(body)
        )

    client = PinnedAsyncClient(
        timeout=httpx2.Timeout(2), transport=httpx2.MockTransport(public_page)
    )
    with patch("app.services.room_link.PinnedAsyncClient", return_value=client):
        result = await read_preview("https://93.184.216.34/news")
    assert result == RoomLinkPreview(
        title="Weekly news" if padding else "End", description="team's work"
    )
