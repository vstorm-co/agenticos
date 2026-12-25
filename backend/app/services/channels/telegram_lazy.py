"""The parts of Telegram support that must not import aiogram.

aiogram builds every type of the Bot API on import, about 125 MB a process, so it is
loaded only where a Telegram bot is actually used.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.channels.base import ChannelAdapter


def build_telegram_adapter() -> ChannelAdapter:
    from app.services.channels.telegram import TelegramAdapter

    return TelegramAdapter()


def telegram_errors(platform: str) -> tuple[type[Exception], ...]:
    """What aiogram raises for a refused call; empty for a bot on another platform."""
    if platform != "telegram":
        return ()
    from aiogram.exceptions import TelegramAPIError

    return (TelegramAPIError,)
