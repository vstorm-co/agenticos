"""An adapter whose SDK is expensive is built only when something uses it."""

import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramAPIError
from httpx import AsyncClient

from app.core.config import settings
from app.services import channels
from app.services.channels.telegram import TelegramAdapter
from app.services.channels.telegram_lazy import build_telegram_adapter, telegram_errors

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(channels, "_adapters", {})
    monkeypatch.setattr(channels, "_builders", {})


def test_a_lazy_adapter_is_built_once_on_first_use() -> None:
    build = MagicMock(side_effect=lambda: MagicMock())
    channels.register_lazy_adapter("telegram", build)

    assert channels.is_registered("telegram")
    assert channels.loaded_adapter("telegram") is None
    build.assert_not_called()

    first = channels.get_adapter("telegram")
    assert channels.get_adapter("telegram") is first
    assert channels.loaded_adapter("telegram") is first
    build.assert_called_once()


def test_registering_again_drops_the_adapter_an_earlier_lifespan_built() -> None:
    channels.register_lazy_adapter("telegram", MagicMock)
    first = channels.get_adapter("telegram")
    channels.register_lazy_adapter("telegram", MagicMock)
    assert channels.get_adapter("telegram") is not first


def test_two_threads_asking_at_once_share_one_adapter() -> None:
    entered = threading.Event()
    proceed = threading.Event()
    built: list[MagicMock] = []

    def build() -> MagicMock:
        entered.set()
        proceed.wait(5)
        built.append(MagicMock())
        return built[-1]

    channels.register_lazy_adapter("telegram", build)
    found: list[object] = []
    threads = [
        threading.Thread(target=lambda: found.append(channels.get_adapter("telegram")))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    assert entered.wait(5)
    proceed.set()
    for thread in threads:
        thread.join(5)

    assert len(built) == 1
    assert found == [built[0], built[0]]


async def test_preparing_builds_off_the_event_loop_thread() -> None:
    built_on: list[int] = []

    def build() -> MagicMock:
        built_on.append(threading.get_ident())
        return MagicMock()

    channels.register_lazy_adapter("telegram", build)
    await channels.prepare_adapter("telegram")
    await channels.prepare_adapter("telegram")

    assert len(built_on) == 1
    assert built_on[0] != threading.get_ident()


async def test_preparing_an_unregistered_platform_does_nothing() -> None:
    await channels.prepare_adapter("nowhere")
    assert not channels.is_registered("nowhere")
    with pytest.raises(KeyError):
        channels.get_adapter("nowhere")


def test_the_telegram_builder_and_its_errors() -> None:
    assert isinstance(build_telegram_adapter(), TelegramAdapter)
    assert telegram_errors("telegram") == (TelegramAPIError,)
    assert telegram_errors("slack") == ()


@pytest.mark.parametrize("in_use", [True, False])
async def test_startup_loads_telegram_only_where_a_bot_is_active(
    monkeypatch: pytest.MonkeyPatch, in_use: bool
) -> None:
    from app import main

    @asynccontextmanager
    async def database() -> AsyncGenerator[AsyncMock]:
        yield AsyncMock()

    monkeypatch.setattr(main, "get_db_context", database)
    monkeypatch.setattr(main.channel_bot_repo, "any_active", AsyncMock(return_value=in_use))

    await main._prepare_telegram()

    assert channels.is_registered("telegram")
    assert (channels.loaded_adapter("telegram") is not None) is in_use


async def test_a_webhook_naming_no_bot_does_not_load_telegram(client: AsyncClient) -> None:
    from app.api.deps import get_channel_bot_service
    from app.main import app

    build = MagicMock()
    channels.register_lazy_adapter("telegram", build)
    app.dependency_overrides[get_channel_bot_service] = lambda: MagicMock(
        find_active=AsyncMock(return_value=None)
    )

    response = await client.post(
        f"{settings.API_V1_STR}/telegram/00000000-0000-0000-0000-000000000001/webhook", json={}
    )

    assert response.status_code == 200
    build.assert_not_called()
