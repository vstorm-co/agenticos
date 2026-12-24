"""On-demand previews for public links. Never follow redirects or fetch subresources."""

import asyncio
from html import unescape

import httpx2
from bs4 import BeautifulSoup
from bs4.exceptions import ParserRejectedMarkup

from app.core.pinned_http import PinnedAsyncClient
from app.core.sanitize import UrlRefusedError
from app.schemas.room import RoomLinkPreview

_HEAD_BYTES = 65536


def _metadata(head: bytes) -> RoomLinkPreview:
    doc = BeautifulSoup(head.decode("utf-8", errors="replace"), "html.parser")
    fields: dict[str, str] = {}
    for tag in doc.find_all("meta"):
        name = str(tag.get("property") or tag.get("name") or "").lower()
        body = tag.get("content")
        if isinstance(body, str):
            fields[name] = " ".join(unescape(body).split())
    title = fields.get("og:title") or (doc.title.get_text(strip=True) if doc.title else "")
    description = fields.get("og:description") or fields.get("description") or ""
    return RoomLinkPreview(title=title[:180] or None, description=description[:360] or None)


async def read_preview(address: str) -> RoomLinkPreview:
    """No user credentials, query strings, proxies to local services, or remote images.

    A blocked site, non-HTML download or slow response leaves the local URL card.
    """
    try:
        url = httpx2.URL(address)
        if (
            url.scheme != "https"
            or not url.host
            or url.userinfo
            or url.port is not None
            or url.query
        ):
            return RoomLinkPreview()
        async with (
            asyncio.timeout(4),
            PinnedAsyncClient(timeout=httpx2.Timeout(3)) as client,
            client.stream(
                "GET",
                url.copy_with(fragment=None),
                headers={"Accept": "text/html", "Accept-Encoding": "identity"},
            ) as response,
        ):
            if (
                response.status_code != 200
                or response.headers.get("content-type", "").split(";")[0].strip().lower()
                != "text/html"
                or response.headers.get("content-encoding", "identity").lower() != "identity"
            ):
                return RoomLinkPreview()
            head = bytearray()
            async for chunk in response.aiter_raw(chunk_size=8192):
                head.extend(chunk)
                if len(head) >= _HEAD_BYTES or b"</head>" in head.lower():
                    break
        return await asyncio.to_thread(_metadata, bytes(head))
    except httpx2.HTTPError, httpx2.InvalidURL, UrlRefusedError, TimeoutError, ParserRejectedMarkup:
        return RoomLinkPreview()
