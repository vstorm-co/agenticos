"""Durable receipt and click boundaries for Feishu and Lark cards."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_prompt import ChannelPrompt
from app.repositories import channel_prompt_repo
from app.services.background_jobs import enqueue
from app.services.channels.base import ChannelAdapter, IncomingPress, PromptMessage
from app.services.channels.feishu import FeishuAdapter
from app.services.channels.ingress import conversation_queue
from app.worker.jobs import PROCESS_CHANNEL_PRESS, ChannelPress


async def send_with_receipt(
    db: AsyncSession,
    bot: ChannelBot,
    prompt: ChannelPrompt | None,
    adapter: ChannelAdapter,
    token: str,
    message: PromptMessage,
) -> None:
    """A URL-only card has no callback. Other platforms keep their existing contract."""
    if not isinstance(adapter, FeishuAdapter) or prompt is None:
        await adapter.send_prompt(token, message)
        return
    # Serialize a resend with any decision on the old card.
    current = await channel_prompt_repo.claim_card_target(
        db, prompt_id=prompt.id, bot_id=bot.id, organization_id=bot.organization_id
    )
    if current is None or current.platform_chat_id != message.platform_chat_id:
        return
    message_id = await adapter.send_card(token, message)
    async with db.begin_nested():
        await channel_prompt_repo.record_card(
            db, prompt=current, generation=bot.authorization_generation, message_id=message_id
        )


async def queue_card_press(
    db: AsyncSession,
    bot: ChannelBot,
    press: IncomingPress,
    prompt_hex: str,
) -> None:
    """Accept only a click on the card currently recorded for this connection."""
    if not press.message_id or not press.delivery_id:
        return
    prompt = await channel_prompt_repo.current_card(
        db,
        organization_id=bot.organization_id,
        bot_id=bot.id,
        generation=bot.authorization_generation,
        message_id=press.message_id,
    )
    if (
        prompt is None
        or prompt.id.hex != prompt_hex
        or prompt.platform_chat_id != press.platform_chat_id
    ):
        return
    if not await channel_prompt_repo.admit_card_event(
        db, prompt=prompt, event_id=press.delivery_id
    ):
        return
    await enqueue(
        db,
        PROCESS_CHANNEL_PRESS,
        ChannelPress(
            organization_id=bot.organization_id,
            bot_id=bot.id,
            authorization_generation=bot.authorization_generation,
            prompt_id=prompt.id,
            platform="feishu",
            platform_user_id=press.platform_user_id,
            platform_chat_id=prompt.platform_chat_id,
            value=press.value,
            message_id=press.message_id,
            delivery_id=press.delivery_id,
        ),
        organization_id=bot.organization_id,
        concurrency_key=conversation_queue(bot.id, prompt.platform_chat_id),
    )
