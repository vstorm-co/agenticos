"""Workflow deadlines over real Streamable HTTP, with silent JSON tool responses."""

import asyncio
import socket
from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Literal
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2
import pytest
import uvicorn
from fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app.agents.mcp import CONNECT_TIMEOUT_SECS
from app.workflows.contracts.results import Failed, Uncertain
from app.workflows.nodes.mcp_call import _handler as node

pytestmark = pytest.mark.anyio


class _Server(uvicorn.Server):
    @contextmanager
    def capture_signals(self) -> Generator[None]:
        # A fixture must not replace the pytest process's signal handlers.
        yield


@dataclass
class _Endpoint:
    url: str
    entered: asyncio.Event = field(default_factory=asyncio.Event)
    attempts: int = 0


@pytest.fixture
async def endpoint() -> AsyncIterator[_Endpoint]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert isinstance(port, int)
        state = _Endpoint(f"http://127.0.0.1:{port}/mcp")
        mcp = FastMCP("Silent slow tools")

        async def answer(delay_seconds: float) -> dict[str, bool]:
            state.attempts += 1
            state.entered.set()
            await asyncio.sleep(delay_seconds)
            return {"ok": True}

        mcp.tool(answer, name="slow_read", annotations=ToolAnnotations(read_only_hint=True))
        mcp.tool(answer, name="slow_write", annotations=ToolAnnotations(read_only_hint=False))
        server = _Server(
            uvicorn.Config(
                mcp.http_app(path="/mcp", json_response=True, stateless_http=True),
                log_level="critical",
                access_log=False,
                lifespan="on",
                timeout_graceful_shutdown=0,
            )
        )
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if serving.done():
                        await serving
                        raise RuntimeError("The fixture server exited before starting")
                    await asyncio.sleep(0.01)
            yield state
        finally:
            server.should_exit = True
            try:
                await asyncio.wait_for(serving, timeout=5)
            finally:
                if not serving.done():
                    serving.cancel()
                    with suppress(asyncio.CancelledError):
                        await serving


async def _call(
    endpoint: _Endpoint, *, timeout: int, write: bool = False
) -> node.McpCallOutput | Literal["ask"] | Failed | Uncertain:
    return await node._call(
        node.McpCallConfig(
            connection_id=uuid4(),
            tool="slow_write" if write else "slow_read",
            timeout_seconds=timeout,
            approval="none" if write else "writes",
        ),
        endpoint.url,
        {},
        {"delay_seconds": 6},
        ask_first=not write,
        recorded_read_only=not write,
        before_call=AsyncMock(),
    )


async def test_a_silent_six_second_tool_finishes_with_a_ninety_second_deadline(
    endpoint: _Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import mcp.client.streamable_http as transport

    create_client = transport.create_mcp_http_client
    clients: list[httpx2.AsyncClient] = []

    def checked_client(
        *, headers: dict[str, str] | None, timeout: httpx2.Timeout
    ) -> httpx2.AsyncClient:
        client = create_client(headers=headers, timeout=timeout)
        clients.append(client)
        return client

    monkeypatch.setattr(transport, "create_mcp_http_client", checked_client)
    result = await _call(endpoint, timeout=90)
    assert isinstance(result, node.McpCallOutput)
    assert result.structured == {"ok": True}
    assert endpoint.attempts == 1
    [client] = clients
    assert client.timeout.read == 90
    assert client.timeout.connect == CONNECT_TIMEOUT_SECS
    assert client.is_closed


async def test_a_shorter_deadline_still_stops_the_real_http_read(endpoint: _Endpoint) -> None:
    result = await _call(endpoint, timeout=1)
    assert isinstance(result, Failed)
    assert result.error.code == "MCP_CALL_FAILED"
    assert result.error.retryable is True
    assert endpoint.attempts <= 1
    # Initialization shares the outer deadline and may time out before dispatch.
    assert "timeout" in result.error.message.lower() or "timed out" in result.error.message.lower()


async def test_a_timed_out_unkeyed_write_is_uncertain_without_replay(
    endpoint: _Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deadline = asyncio.timeout(None)

    class CallClock:
        @staticmethod
        def timeout(_seconds: float | None) -> asyncio.Timeout:
            return deadline

    # Initialization must finish before this test expires the write's deadline.
    # Replace only this handler's clock, leaving the real HTTP transport and the
    # fixture server's own asyncio clocks intact.
    monkeypatch.setattr(node, "asyncio", CallClock)
    call = asyncio.create_task(_call(endpoint, timeout=90, write=True))
    try:
        await asyncio.wait_for(endpoint.entered.wait(), timeout=5)
        deadline.reschedule(asyncio.get_running_loop().time())
        result = await asyncio.wait_for(call, timeout=5)
        assert deadline.expired()
        assert isinstance(result, Uncertain)
        assert endpoint.attempts == 1
    finally:
        if not call.done():
            call.cancel()
            with suppress(asyncio.CancelledError):
                await call


async def test_cancelling_a_real_http_call_propagates_instead_of_becoming_a_tool_failure(
    endpoint: _Endpoint,
) -> None:
    call = asyncio.create_task(_call(endpoint, timeout=90))
    try:
        await asyncio.wait_for(endpoint.entered.wait(), timeout=3)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
    finally:
        if not call.done():
            call.cancel()
            with suppress(asyncio.CancelledError):
                await call
