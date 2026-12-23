"""Channel adapter registry."""

import asyncio
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from app.services.channels.webhooks import (
    INBOUND_PATHS,
    SECRET_MINTED_BY_US,
    STREAM_ONLY,
    inbound_webhook_url,
)

if TYPE_CHECKING:
    from app.services.channels.base import ChannelAdapter

__all__ = [
    "INBOUND_PATHS",
    "SECRET_MINTED_BY_US",
    "STREAM_ONLY",
    "get_adapter",
    "inbound_webhook_url",
    "is_registered",
    "loaded_adapter",
    "prepare_adapter",
    "register_adapter",
    "register_lazy_adapter",
]

_adapters: dict[str, ChannelAdapter] = {}
_builders: dict[str, Callable[[], ChannelAdapter]] = {}
_building = threading.Lock()


def register_adapter(adapter: ChannelAdapter) -> None:
    """Register a channel adapter by its platform name."""
    _adapters[adapter.platform] = adapter


def register_lazy_adapter(platform: str, build: Callable[[], ChannelAdapter]) -> None:
    """Register an adapter that is built the first time something asks for it.

    For a platform whose SDK is expensive to hold: aiogram is about 125 MB in every
    process that imports it, and most deployments have no Telegram bot. Replaces an
    adapter an earlier lifespan in this process built.
    """
    _adapters.pop(platform, None)
    _builders[platform] = build


def is_registered(platform: str) -> bool:
    """Whether `get_adapter` would answer for this platform, built or not."""
    return platform in _adapters or platform in _builders


def loaded_adapter(platform: str) -> ChannelAdapter | None:
    """The adapter if this process has one already, without building it."""
    return _adapters.get(platform)


async def prepare_adapter(platform: str) -> None:
    """Build a lazy adapter off the event loop, so its import stalls no request.

    Does nothing for an adapter that is built already or was never registered.
    """
    if platform not in _adapters and platform in _builders:
        await asyncio.to_thread(get_adapter, platform)


def get_adapter(platform: str) -> ChannelAdapter:
    """Retrieve a registered adapter by platform name, building a lazy one.

    Raises:
        KeyError: If no adapter is registered for the given platform.
    """
    if platform not in _adapters:
        build = _builders.get(platform)
        if build is None:
            raise KeyError(f"No channel adapter registered for platform '{platform}'")
        with _building:
            # Two threads may ask at once; a bot's stream lives on one instance.
            if platform not in _adapters:
                _adapters[platform] = build()
    return _adapters[platform]
