"""Required chat delivery and Discord membership reconciliation."""

import json
import logging
from dataclasses import replace
from datetime import UTC, datetime

import anyio
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.channel_tools._directory import ChannelDestination
from app.db.session import get_db_context
from app.services import generated_media
from app.services.channels.base import IncomingMessage, OutgoingAttachment
from app.services.channels.continuation import ChatDelivery, deliver_in_chat
from app.services.channels.discord_roles import sweep_discord_roles
from app.services.channels.exceptions import PartlyDelivered
from app.services.channels.handback import ChatNotice, ensure_channel_adapters, send_notice
from app.services.channels.routine_answer import (
    send_routine_answer,
)
from app.services.channels.routine_answer import (
    settle_lost_routine_answer as settle_unsent_answer,
)
from app.services.channels.whatsapp_nudge import send_due_nudges
from app.services.transcript import RecordedToolCall
from app.worker.jobs import (
    ChannelDelivery,
    ChannelHandback,
    ChannelMessage,
    ChannelPress,
    EmailDelivery,
    RoutineChatAnswer,
    WhatsAppDelivery,
    WhatsAppWindowRefusal,
)

logger = logging.getLogger(__name__)


async def deliver_handback(job: ChannelHandback) -> bool:
    ensure_channel_adapters()
    destination = ChannelDestination(
        bot_id=job.bot_id,
        platform_chat_id=job.platform_chat_id,
        private_chat=job.private_chat,
        message_id=job.message_id,
    )
    if job.notice:
        try:
            await send_notice(ChatNotice(job.organization_id, job.run_id, destination, job.output))
        except PartlyDelivered:
            # A retry would post the pieces already in the chat a second time.
            logger.warning("channel_handback_partly_delivered", extra={"run_id": str(job.run_id)})
    else:
        try:
            return await deliver_in_chat(
                organization_id=job.organization_id,
                run_id=job.run_id,
                destination=destination,
                said=ChatDelivery(
                    output=job.output,
                    tool_calls=tuple(
                        RecordedToolCall(
                            call.tool_call_id,
                            call.tool_name,
                            dict(call.args),
                            call.result,
                            call.tool_id,
                            call.presentation_kind,
                            ui_visibility=call.ui_visibility,
                        )
                        for call in job.tool_calls
                    ),
                    generated_files=job.generated_files,
                    outbound=tuple(
                        [
                            OutgoingAttachment(
                                filename=file.filename,
                                mime_type=file.mime_type,
                                content=await generated_media.load_generated_media(
                                    job.organization_id, file.stored_leaf
                                ),
                            )
                            for file in job.attachments
                        ]
                    ),
                ),
            )
        except PartlyDelivered:
            # Part of the answer is in the chat: not confirmed, and not retried.
            logger.warning("channel_handback_partly_delivered", extra={"run_id": str(job.run_id)})
            return False

    return True


async def deliver_routine_answer(job: RoutineChatAnswer) -> None:
    ensure_channel_adapters()
    await send_routine_answer(job)


async def settle_lost_routine_answer(job: RoutineChatAnswer, why: str) -> None:
    await settle_unsent_answer(job, why)


async def sync_discord_roles() -> dict[str, int]:
    """Reconcile everybody a Discord role placed with the roles they hold now (#2569)."""
    counts = await sweep_discord_roles(get_db_context)
    if counts["unreadable"]:
        logger.warning("Discord role sync: %d person(s) could not be checked", counts["unreadable"])
    if counts["failed"]:
        logger.error("Discord role sync: %d person(s) failed", counts["failed"])
    return counts


async def process_email_delivery(job: EmailDelivery) -> None:
    """Rehydrate files from the durable payload even after their cache TTL or an API restart."""
    from app.repositories import channel_bot_repo
    from app.services.channel_bot import unseal_bot_token
    from app.services.channels import email_state
    from app.services.channels.email import EmailAdapter, keep_inbound

    ensure_channel_adapters()
    async with get_db_context() as db:
        bot = await channel_bot_repo.get_for_inbound(db, job.bot_id)
        if (
            bot is None
            or not bot.is_active
            or bot.organization_id != job.organization_id
            or bot.platform != "email"
        ):
            return
        incoming = EmailAdapter().parse_incoming(json.loads(job.body), str(job.bot_id))
        if incoming is None:
            raise ValueError("Stored email delivery is no longer valid")
        incoming.attachments = [
            replace(item, handle=handle)
            for item, handle in zip(incoming.attachments, job.attachment_handles, strict=True)
        ]
        address = unseal_bot_token(bot).strip().lower()
        thread = await keep_inbound(address, incoming, incoming.raw)
        if thread is None:
            raise RuntimeError("Email attachment cache is at capacity")
        try:
            with email_state.replying_to(address, incoming.platform_chat_id, thread):
                await _route_inbound(incoming, db)
        finally:
            with anyio.CancelScope(shield=True):
                await email_state.discard_attachments(job.attachment_handles)


async def process_channel_delivery(job: ChannelDelivery) -> None:
    from app.repositories import channel_bot_repo
    from app.services.channels import get_adapter

    ensure_channel_adapters()
    async with get_db_context() as db:
        bot = await channel_bot_repo.get_for_inbound(db, job.bot_id)
        if (
            bot is None
            or not bot.is_active
            or bot.organization_id != job.organization_id
            or bot.platform != job.platform
        ):
            return
        if job.platform == "imessage" and not bot.webhook_mode:
            return
        incoming = get_adapter(job.platform).parse_incoming(job.payload, str(job.bot_id))
        if incoming is not None:
            await _route_inbound(incoming, db)


async def _route_inbound(incoming: IncomingMessage, db: AsyncSession) -> None:
    from app.services.channels import sms_prompts
    from app.services.channels.base import IncomingPress, read_feedback
    from app.services.channels.feedback import ChannelFeedback
    from app.services.channels.next_steps import ChannelNextSteps, read_next
    from app.services.channels.prompts import ChannelPrompts
    from app.services.channels.router import ChannelMessageRouter
    from app.services.channels.sms_links import link_has_lapsed

    text = (
        incoming.text.splitlines()[0]
        if incoming.platform == "email" and incoming.text
        else incoming.text
    )
    choice = (
        await sms_prompts.answer(
            incoming.bot_id, incoming.platform_chat_id, text, platform=incoming.platform
        )
        if not incoming.attachments or incoming.platform == "email"
        else None
    )
    if (
        choice is not None
        and incoming.platform == "sms"
        and await link_has_lapsed(incoming.platform_user_id)
    ):
        await sms_prompts.forget(incoming.bot_id, incoming.platform_chat_id)
        choice = None
    if choice is None:
        await ChannelMessageRouter().route(incoming, db)
        return
    press = IncomingPress(
        platform=incoming.platform,
        bot_id=incoming.bot_id,
        platform_user_id=incoming.platform_user_id,
        platform_chat_id=incoming.platform_chat_id,
        value=choice,
        message_id=incoming.message_id,
    )
    if read_feedback(press.value) is not None:
        await ChannelFeedback(db).rate(press)
    elif read_next(press.value) is not None:
        said = await ChannelNextSteps(db).take(press)
        if said is not None:
            await ChannelMessageRouter().route(said, db)
    else:
        # A numbered answer arrived as a message, in the delivery the chat's
        # queue is running now: continue it here, ahead of what was sent after.
        await ChannelPrompts(db).press(press, in_chat_queue=True)


async def process_channel_message(job: ChannelMessage) -> None:
    from app.core.exceptions import BadRequestError
    from app.repositories import channel_bot_repo
    from app.services.channels.ingress import restore
    from app.services.channels.steering import queued_turn

    ensure_channel_adapters()
    async with get_db_context() as db:
        bot = await channel_bot_repo.get_for_inbound(db, job.bot_id)
        if bot is None or not bot.is_active or bot.organization_id != job.organization_id:
            return
        if (
            bot.platform != job.platform
            or bot.authorization_generation != job.authorization_generation
        ):
            raise BadRequestError(
                message="The channel connection changed after this message was received. Send a new message."
            )
        incoming = restore(job)
        with queued_turn(job.receipt_id):
            if incoming.platform == "discord" and incoming.discord_interaction is not None:
                from app.services.channels import get_adapter
                from app.services.channels.discord import DiscordAdapter

                adapter = get_adapter("discord")
                if not isinstance(adapter, DiscordAdapter):
                    raise RuntimeError("Discord interaction requires the Discord adapter")
                with adapter.restored_interaction(incoming):
                    await _route_inbound(incoming, db)
            else:
                await _route_inbound(incoming, db)


async def process_channel_press(job: ChannelPress) -> None:
    """Continue the run a press decided or answered, in its chat's queue (#3934)."""
    from app.services.channels.prompts import ChannelPrompts

    ensure_channel_adapters()
    async with get_db_context() as db:
        await ChannelPrompts(db).continue_press(job)


async def deliver_initial_reply(job: ChannelHandback) -> None:
    from app.core.exceptions import BadRequestError
    from app.repositories import background_job as job_repo

    async with get_db_context() as db:
        record = await job_repo.get_channel_reply(db, reply_id=job.initial_reply_id)
        if record is None:
            return
        job_id = record.id
        claimed = await job_repo.claim_channel_reply(db, job_id=job_id, running=True)
    if not claimed:
        raise BadRequestError(
            message="The original answer submission has an unknown outcome. Check the channel before sending it again."
        )
    if not await deliver_handback(job):
        raise BadRequestError(
            message="The final answer delivery was not confirmed; do not repeat the agent's actions"
        )


async def send_whatsapp_nudges() -> int:
    """Nudge the WhatsApp customers whose window is about to close while a run waits on them."""
    ensure_channel_adapters()
    return await send_due_nudges(datetime.now(UTC))


async def process_whatsapp_delivery(job: WhatsAppDelivery) -> None:
    from app.core.exceptions import BadRequestError
    from app.repositories import channel_bot_repo
    from app.services.channels.whatsapp_inbound import handle_customer
    from app.services.channels.whatsapp_payload import WhatsAppMessage

    ensure_channel_adapters()
    async with get_db_context() as db:
        bot = await channel_bot_repo.get_for_inbound(db, job.bot_id)
        if (
            bot is None
            or not bot.is_active
            or bot.organization_id != job.organization_id
            or bot.platform != "whatsapp"
        ):
            return
        if job.authorization_generation != bot.authorization_generation:
            raise BadRequestError(
                message="The WhatsApp connection changed after this message was received. Send a new message."
            )
    messages = TypeAdapter(list[WhatsAppMessage]).validate_json(job.messages_json)
    if not messages or any(message.bsuid != job.chat_id for message in messages):
        raise ValueError("Stored WhatsApp delivery has mismatched customer identifiers")
    await handle_customer(
        str(job.bot_id),
        job.organization_id,
        job.chat_id,
        messages,
        authorization_generation=bot.authorization_generation,
    )


async def process_whatsapp_window_refusal(job: WhatsAppWindowRefusal) -> None:
    from app.core.exceptions import BadRequestError
    from app.repositories import channel_bot_repo
    from app.services.channels.whatsapp_inbound import reclaim_after_refusal

    ensure_channel_adapters()
    async with get_db_context() as db:
        bot = await channel_bot_repo.get_for_inbound(db, job.bot_id)
        if (
            bot is None
            or not bot.is_active
            or bot.organization_id != job.organization_id
            or bot.platform != "whatsapp"
        ):
            return
        if job.authorization_generation != bot.authorization_generation:
            raise BadRequestError(
                message="The WhatsApp connection changed after this delivery status was received."
            )
    await reclaim_after_refusal(
        str(job.bot_id),
        job.organization_id,
        job.chat_id,
        job.run_id,
        job.at,
        authorization_generation=bot.authorization_generation,
    )
