"""In-process handler for channel-bot webhook events (Telegram, Slack, Teams).

Spawned with `app.core.background.spawn` from the webhook routes so the platform
gets a fast 200 OK while routing/AI happens in the background.
"""

import logging
from typing import Any
from uuid import UUID

from app.db.session import get_db_context
from app.repositories import channel_bot_repo
from app.services.channel_bot import unseal_bot_token
from app.services.channels import get_adapter
from app.services.channels.base import (
    FeedbackComment,
    read_feedback,
)
from app.services.channels.dedupe import claim_press
from app.services.channels.feedback import ChannelFeedback
from app.services.channels.i18n import DEFAULT_LOCALE, sender_locale
from app.services.channels.next_steps import ChannelNextSteps, read_next
from app.services.channels.prompts import ChannelPrompts
from app.services.channels.router import ChannelMessageRouter
from app.services.channels.slack_app import SlackSurfaces
from app.services.channels.teams import teams_adapter
from app.services.workflow_execution import channel_buttons

logger = logging.getLogger(__name__)


async def process_channel_event(incoming: Any) -> None:
    """Route an incoming channel event to its handler.

    Errors are logged with full traceback but never re-raised - the response to the
    platform has already been sent, and an unhandled exception here would just become
    a noisy stack trace in the API process logs.
    """
    try:
        async with get_db_context() as db:
            await ChannelMessageRouter().route(incoming, db)
    except Exception:
        logger.exception("channel_event_processing_failed")


async def refusal_before_publishing(incoming: Any) -> str | None:
    """Why a sender's words may not be posted as the bot yet, or `None`.

    A failure to decide is a refusal: nothing is posted on a guess.
    """
    try:
        async with get_db_context() as db:
            return await ChannelMessageRouter().refusal_before_publishing(incoming, db)
    except Exception:
        logger.exception("channel_preflight_failed")
        return "That could not be checked just now. Try again in a moment."


async def process_channel_press(press: Any) -> None:
    """Decide or answer what a pressed button was offered for (#2064, #2067).

    The same bargain as a message: the platform has had its 200, so a failure is
    logged rather than raised. A press its platform delivers twice is taken once.
    """
    try:
        if not await claim_press(press):
            return
        telegram_token = None
        async with get_db_context() as db:
            # A thumbs button rates an answer, a next step is the presser's next
            # message, and every other button answers a prompt.
            if read_feedback(press.value) is not None:
                await ChannelFeedback(db).rate(press)
            elif press.value.startswith(channel_buttons.PREFIX):
                await channel_buttons.receive(db, press)
                if press.platform == "telegram" and press.ack_id:
                    bot = await channel_bot_repo.get_for_inbound(db, UUID(press.bot_id))
                    if bot and bot.is_active and bot.platform == "telegram":
                        telegram_token = unseal_bot_token(bot)
            elif read_next(press.value) is not None:
                said = await ChannelNextSteps(db).take(press)
                if said is not None:
                    await ChannelMessageRouter().route(said, db)
            else:
                await ChannelPrompts(db).press(press)
        # A failed Telegram acknowledgement must not roll back a recorded choice.
        if telegram_token:
            await get_adapter("telegram").acknowledge(telegram_token, press)
    except Exception:
        logger.exception("channel_press_processing_failed")


async def process_feedback_comment(comment: FeedbackComment) -> bool:
    """Keep what somebody said was wrong with an answer (#2084), and say whether it was.

    False for a refusal - an unlinked account, a run that is gone - and for a
    failure, which is logged.
    """
    try:
        async with get_db_context() as db:
            return await ChannelFeedback(db).comment(comment)
    except Exception:
        logger.exception("channel_feedback_comment_failed")
        return False


async def sender_language(
    bot_id: str, platform: str, platform_user_id: str, reported: str = DEFAULT_LOCALE
) -> str:
    """A chat account's language for the bot's own words: its linked member's, else `reported`.

    For an adapter answering a press or a form outside a turn - Discord's comment
    form, a Teams card settled after its comment is kept. A lookup that fails costs
    the translation only, never the answer it was for.
    """
    try:
        async with get_db_context() as db:
            bot = await channel_bot_repo.get_for_inbound(db, UUID(bot_id))
            if bot is None:
                return reported
            return await sender_locale(db, bot, platform, platform_user_id, reported)
    except Exception:
        logger.warning("Could not read a chat account's language", exc_info=True)
        return reported


async def process_teams_feedback_comment(
    comment: FeedbackComment, bot_token: str, platform_chat_id: str, message_id: str | None
) -> None:
    """Keep a comment sent from a Teams card, then say on the card whether it was (#2084)."""
    saved = await process_feedback_comment(comment)
    locale = await sender_language(comment.bot_id, comment.platform, comment.platform_user_id)
    try:
        await teams_adapter().settle_feedback_comment(
            bot_token, platform_chat_id, message_id, saved=saved, locale=locale
        )
    except Exception:
        logger.warning("Could not settle a Teams feedback card", exc_info=True)


async def process_slack_surface(payload: dict[str, Any], bot_id: str) -> None:
    """App Home, the assistant pane or an unfurl, for one Slack bot (#2067)."""
    try:
        async with get_db_context() as db:
            bot = await channel_bot_repo.get_for_inbound(db, UUID(bot_id))
            if bot is not None and bot.is_active:
                await SlackSurfaces(db).handle(payload, bot)
    except Exception:
        logger.exception("slack_surface_processing_failed")
