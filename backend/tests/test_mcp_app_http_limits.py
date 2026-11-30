"""MCP JSON replies are bounded while streaming, before the SDK buffers them."""

import asyncio
from collections.abc import AsyncIterator

import httpx2
import pytest

from app.agents import mcp_apps

pytestmark = [pytest.mark.anyio, pytest.mark.security]


class Body(httpx2.AsyncByteStream):
    def __init__(self, sizes: list[int], *, waits: bool = False) -> None:
        self.sizes = sizes
        self.waits = waits
        self.closed = False
        self.read = 0
        self.entered = asyncio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for size in self.sizes:
            self.read += size
            yield b"x" * size
        self.entered.set()
        if self.waits:
            await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.parametrize("excess", [0, 1])
async def test_actual_client_rejects_overflow_before_buffering_the_extra_chunk(
    monkeypatch: pytest.MonkeyPatch,
    excess: int,
) -> None:
    monkeypatch.setattr(mcp_apps, "MAX_PAGE_EVENT_BYTES", 16)
    body = Body([8, 8, excess])

    async def server(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": "application/json"}, stream=body)

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(server),
        event_hooks={"response": [mcp_apps._bound_app_response]},
    ) as client:
        if excess:
            with pytest.raises(httpx2.StreamError, match="exceeds"):
                await client.get("https://example.invalid/mcp")
        else:
            response = await client.get("https://example.invalid/mcp")
            assert response.content == b"x" * 16
    assert body.closed


async def test_compression_is_refused_before_reading_or_decoding_the_body() -> None:
    body = Body([100])

    async def server(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "application/json", "content-encoding": "gzip"},
            stream=body,
        )

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(server),
        event_hooks={"response": [mcp_apps._bound_app_response]},
    ) as client:
        with pytest.raises(httpx2.StreamError, match="uncompressed"):
            await client.get("https://example.invalid/mcp")
    assert body.read == 0
    assert body.closed


async def test_cancelled_json_read_closes_the_upstream_stream() -> None:
    body = Body([4], waits=True)

    async def server(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": "application/json"}, stream=body)

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(server),
        event_hooks={"response": [mcp_apps._bound_app_response]},
    ) as client:
        task = asyncio.create_task(client.get("https://example.invalid/mcp"))
        await body.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert body.closed


async def test_sse_lifetime_is_not_limited_to_one_event(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_apps, "MAX_PAGE_EVENT_BYTES", 8)
    body = Body([8, 8])
    response = httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=body)
    await mcp_apps._bound_app_response(response)
    assert await response.aread() == b"x" * 16
    await response.aclose()
    assert body.closed


async def test_factory_requests_identity_encoding_and_retains_auth_timeout() -> None:
    timeout = httpx2.Timeout(7)
    auth = httpx2.BasicAuth("synthetic", "synthetic")
    client = mcp_apps._app_http_client(
        {"X-Test": "value", "accept-encoding": "gzip"}, timeout, auth
    )
    assert client.headers["Accept-Encoding"] == "identity"
    assert client.headers["X-Test"] == "value"
    assert client.timeout == timeout
    assert client.auth is auth
    assert client.event_hooks["response"] == [mcp_apps._bound_app_response]
    assert client.follow_redirects is True
    await client.aclose()
    defaults = mcp_apps._app_http_client(follow_redirects=False)
    assert defaults.headers["Accept-Encoding"] == "identity"
    assert defaults.follow_redirects is False
    await defaults.aclose()


async def test_a_synchronous_reply_is_closed_and_refused() -> None:
    class SyncBody(httpx2.SyncByteStream):
        def __iter__(self):
            yield b"x"

    response = httpx2.Response(200, stream=SyncBody())
    with pytest.raises(httpx2.StreamError, match="asynchronous"):
        await mcp_apps._bound_app_response(response)
    assert response.is_closed
