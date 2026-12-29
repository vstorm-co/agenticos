"""The application lifespan drains in-flight background work before it tears the
process down (#11).

`background.spawn` hands off the slow half of a request - an ingestion, a sync -
to a task the event loop holds only through `background`'s own set. If shutdown
disposes the stores and the session without waiting, that task is cancelled
mid-flight and a document is left in `processing` forever. The regression is
subtle: `drain()` existed and its docstring claimed the lifespan called it, but
nothing did.

Startup's heavy collaborators are stubbed so the lifespan runs in-process; what
is exercised is the real `background.drain()` wiring on the way out.
"""

import asyncio
import gc
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import background

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _no_leftovers():
    """`background._running` is module state, so a task leaked by another test on
    this worker must not be the one the lifespan's `drain()` waits out - which,
    with the default 30s timeout, would look like a hang rather than a failure."""
    background._running.clear()
    yield
    background._running.clear()


@pytest.fixture(autouse=True)
def restore_channel_stores(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.channels import email_state, sms_prompts

    monkeypatch.setattr(sms_prompts, "_redis", None)
    monkeypatch.setattr(email_state, "_redis", None)


class _FakeRedis:
    async def connect(self) -> None: ...
    async def close(self) -> None: ...


class _FakeAdapter:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self._polling_tasks: dict[str, Any] = {}
        self._socket_tasks: dict[str, Any] = {}

    async def stop_polling(self, _bid: str) -> None: ...

    async def aclose(self) -> None: ...


_ADAPTER_CLASSES = {
    "telegram": "TelegramAdapter",
    "slack": "SlackAdapter",
    "mattermost": "MattermostAdapter",
}


def _stub_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main

    # Startup now reconciles currency settings. Keep this unit harness at the
    # repository boundary instead of depending on an integration test having
    # created this worker's database earlier in the randomized suite.
    @asynccontextmanager
    async def database() -> AsyncGenerator[AsyncSession]:
        yield AsyncMock(spec=AsyncSession)

    monkeypatch.setattr(main, "get_db_context", database)
    monkeypatch.setattr(
        "app.services.currency.deployment_settings_repo.get", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "app.services.currency.organization_repo.inherited_reporting_quotes",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(main, "_reap_voice_calls", AsyncMock())

    for name in (
        "setup_logfire",
        "load_builtins",
        "preload_model_modules",
        "instrument_asyncpg",
        "instrument_redis",
        "instrument_httpx",
        "instrument_pydantic_ai",
        "register_adapter",
        "register_lazy_adapter",
    ):
        monkeypatch.setattr(main, name, MagicMock())
    # The registry is module state too: a real Telegram adapter another test left in it
    # would be stopped by this lifespan, which knows only the fake class below.
    monkeypatch.setattr("app.services.channels._adapters", {})
    monkeypatch.setattr(main, "RedisClient", lambda *a, **k: _FakeRedis())
    monkeypatch.setattr(main, "_start_channel_polling", AsyncMock())
    monkeypatch.setattr(main.channel_bot_repo, "any_active", AsyncMock(return_value=False))
    monkeypatch.setattr(main, "close_db", AsyncMock())
    # Shutdown collaborators like `close_db`: each closes a module-global httpx
    # client that another test may have opened on its own event loop, so closing
    # it here - on this test's loop - raises "Event loop is closed" under xdist.
    # The lifespan runs in-process, so stub every one of them out the same way
    # (#1338 was the web-research client, left out when the other two went in).
    monkeypatch.setattr("app.services.model_catalog.close_listing_client", AsyncMock())
    monkeypatch.setattr(
        "app.agents.capabilities.web_research._search.close_http_client", AsyncMock()
    )
    monkeypatch.setattr("app.services.sandbox_workspace.close_sandboxd_client", AsyncMock())
    monkeypatch.setattr(main, "reset_retrieval_service", MagicMock())
    monkeypatch.setattr(main, "EventLoopWatchdog", lambda *a, **k: MagicMock())
    # Warmup raises, so the embedder is None and no PgVectorStore is built - the
    # lifespan swallows it, which is the "RAG unavailable" path and needs no DB.
    monkeypatch.setattr(main, "EmbeddingService", MagicMock(side_effect=RuntimeError("no rag")))
    for channel, cls in _ADAPTER_CLASSES.items():
        monkeypatch.setattr(f"app.services.channels.{channel}.{cls}", _FakeAdapter)


async def test_the_lifespan_waits_for_in_flight_background_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    _stub_startup(monkeypatch)
    finished: list[bool] = []

    async def _slow() -> None:
        await asyncio.sleep(0.05)
        finished.append(True)

    async with main.lifespan(FastAPI()):
        background.spawn(_slow(), name="slow-ingestion")
        assert finished == [], "the handoff must not block startup or serving"

    # Exiting the context runs shutdown, which calls background.drain().
    assert finished == [True], "shutdown cancelled work that was still in flight"


def is_collectable(thing: object) -> bool:
    """Whether a garbage collection looks at `thing`; a frozen object is not listed."""
    return any(listed is thing for listed in gc.get_objects())


async def test_what_startup_created_is_never_walked_by_a_garbage_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    _stub_startup(monkeypatch)
    created_last: list[object] = []

    @asynccontextmanager
    async def serving_mcp(*_: object) -> AsyncGenerator[None]:
        created_last.append([])
        yield

    monkeypatch.setattr(main.platform_mcp, "serve_platform_mcp", serving_mcp)

    async with main.lifespan(FastAPI()):
        created_by_a_request: list[object] = []
        assert not is_collectable(created_last[0])
        assert is_collectable(created_by_a_request)

    assert gc.get_freeze_count() == 0
