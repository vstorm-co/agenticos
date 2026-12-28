"""Next steps as buttons in a chat (#2301).

Follow-ups can supply explicit links and replies or generated next steps.
A link opens in the client. A reply is the presser saying the visible label,
subject to the same access policy and rate limit as a typed message.

**A press is held to what a request is.** Its value names a stored row and an
index and nothing else, so it cannot be forged into saying words the agent never
offered; and the row is this bot's, claimed and answered once, so a double tap
says the step once.
"""

import json
import logging
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.follow_ups._buttons import MessageButtons
from app.db.models.agent_run import AgentRun
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_prompt import FOLLOW_UP
from app.repositories import channel_bot_repo, channel_prompt_repo
from app.services.channel_bot import unseal_bot_token
from app.services.channels import get_adapter
from app.services.channels.base import (
    ChannelChoice,
    IncomingMessage,
    IncomingPress,
    PromptMessage,
)
from app.services.channels.feishu_cards import send_with_receipt
from app.services.tool_visibility import shown_as
from app.services.transcript import RecordedToolCall

logger = logging.getLogger(__name__)

NEXT_PREFIX = "aosnx:"
"""What a next-step button's value starts with - a message to send, not an answer."""

SUGGEST_NEXT_STEPS = "suggest_next_steps"
"""The follow-ups capability's tool, by the name a run records it under."""

OFFERED = "Next:"
"""The text the buttons sit under; a platform posts no message that is buttons alone."""


def next_value(prompt_id: str, index: int) -> str:
    """The value a next-step button carries: its row, and which step.

    Short for the same reason as `press_value`: a Telegram button holds 64 bytes.
    """
    return f"{NEXT_PREFIX}{prompt_id}:{index}"


def read_next(value: str) -> tuple[str, int] | None:
    """The row and the step a next-step button's value names, or `None`."""
    if not value.startswith(NEXT_PREFIX):
        return None
    prompt_id, _, index = value.removeprefix(NEXT_PREFIX).partition(":")
    return (prompt_id, int(index)) if index.isdigit() else None


def next_steps_of(called: list[RecordedToolCall]) -> list[str]:
    """The steps the turn's last `suggest_next_steps` offered, as the tool kept them.

    A call the tool sent back to the model - too many steps, one too long - has
    the retry notice as its result rather than JSON, and offers nothing.
    """
    for call in reversed(called):
        if (
            call.renderer_name != SUGGEST_NEXT_STEPS
            or call.result is None
            or shown_as(call.ui_visibility) is not None
        ):
            continue
        try:
            steps = json.loads(call.result).get("steps")
        except ValueError, AttributeError:
            return []
        return [step for step in steps if isinstance(step, str)] if isinstance(steps, list) else []
    return []


def buttons_of(called: list[RecordedToolCall]) -> MessageButtons:
    """Only a successful built-in tool result can supply explicit buttons."""
    for call in reversed(called):
        if (
            call.tool_id == "offer_buttons"
            and call.renderer_name == "offer_buttons"
            and call.result
            and shown_as(call.ui_visibility) is None
        ):
            try:
                return TypeAdapter(MessageButtons).validate_json(call.result)
            except ValidationError:
                return []
    return []


class ChannelNextSteps:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def offer(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        *,
        run_id: UUID,
        steps: list[str],
        buttons: MessageButtons | None = None,
    ) -> None:
        """Post the steps under the answer, a button each.

        Never raises: the answer is already posted, and steps that could not be
        offered leave the person typing what they want next, as before.
        """
        try:
            if buttons:
                steps = [button.label for button in buttons if not button.url]
            prompt = (
                await channel_prompt_repo.create(
                    self.db,
                    organization_id=bot.organization_id,
                    bot_id=bot.id,
                    run_id=run_id,
                    platform_chat_id=incoming.platform_chat_id,
                    kind=FOLLOW_UP,
                    choices=steps,
                    chat_type=incoming.chat_type,
                )
                if steps
                else None
            )
            choices = (
                [
                    ChannelChoice(label=step, value=next_value(prompt.id.hex, index))
                    for index, step in enumerate(steps)
                ]
                if prompt
                else []
            )
            if buttons:
                replies = iter(choices)
                choices = [
                    ChannelChoice(label=b.label, value="", url=b.url) if b.url else next(replies)
                    for b in buttons
                ]
            await send_with_receipt(
                self.db,
                bot,
                prompt,
                get_adapter(incoming.platform),
                unseal_bot_token(bot),
                PromptMessage(
                    platform_chat_id=incoming.platform_chat_id,
                    text=OFFERED,
                    choices=choices,
                    bot_id=str(bot.id),
                    api_base_url=bot.api_base_url,
                ),
            )
        except Exception:
            logger.exception("Could not offer run %s's next steps on %s", run_id, incoming.platform)

    async def take(self, press: IncomingPress) -> IncomingMessage | None:
        """The message a press stands for, or `None` when it stands for nothing.

        Nothing for a value that is not a step, a bot that is gone or switched
        off, a row of another bot, or a row already pressed. The pressed message
        then reads the step instead of its buttons.
        """
        parsed = read_next(press.value)
        if parsed is None:
            return None
        prompt_id, index = parsed
        try:
            prompt_uuid = UUID(hex=prompt_id)
        except ValueError:
            return None
        bot = await channel_bot_repo.get_for_inbound(self.db, UUID(press.bot_id))
        if bot is None or not bot.is_active:
            return None
        prompt = await channel_prompt_repo.claim(self.db, prompt_uuid, bot_id=bot.id)
        if prompt is None:
            return None
        adapter = get_adapter(press.platform)
        if not adapter.press_matches_chat(press, prompt.platform_chat_id):
            logger.warning("channel_press_from_another_chat", extra={"bot_id": str(bot.id)})
            return None
        token = unseal_bot_token(bot)
        await adapter.acknowledge(token, press)
        if (
            prompt.kind != FOLLOW_UP
            or prompt.chat_type is None
            or prompt.answered_at is not None
            or index >= len(prompt.choices)
        ):
            return None
        step = prompt.choices[index]
        await channel_prompt_repo.answer(self.db, prompt=prompt, value={"step": step})
        await adapter.settle_prompt(token, press, f"→ {step}")
        return IncomingMessage(
            platform=press.platform,
            bot_id=press.bot_id,
            platform_user_id=press.platform_user_id,
            platform_chat_id=prompt.platform_chat_id,
            chat_type=prompt.chat_type,
            text=step,
            platform_username=press.platform_username,
            # The press's own delivery where the platform gives it one: a message of
            # the presser's, which the platform can mark read and the dedupe can claim.
            # Otherwise the buttons' own message: what the answer replies to, and -
            # pressed once - a delivery that cannot be claimed twice.
            message_id=press.delivery_id or press.message_id,
            # Pressing the bot's own button is speaking to it.
            addressed=True,
        )


async def offer_after_answer(
    organization_id: UUID, run_id: UUID, incoming: IncomingMessage
) -> None:
    """Generate and post optional buttons after the channel's main answer is delivered.

    `incoming` is a fresh primitive-only copy, with no raw event or attachments.
    A session and the bot credential are acquired here, never borrowed from the turn.
    """
    from app.db.session import get_db_context
    from app.repositories import conversation_repo
    from app.services.follow_ups import FollowUpService, suggestion_slots

    if suggestion_slots.locked():
        logger.info("channel_next_steps_skipped_at_capacity")
        return
    async with suggestion_slots, get_db_context() as db:
        bot = await channel_bot_repo.get_for_org(
            db, UUID(incoming.bot_id), organization_id=organization_id
        )
        if bot is None or not bot.is_active or bot.organization_id != organization_id:
            return
        message = await conversation_repo.last_answer_message(
            db, run_id, organization_id=organization_id
        )
        if message is None:
            return
        steps = await FollowUpService(db).write(message.id, organization_id, channel=incoming)
    if not steps:
        return
    await _deliver_offer(organization_id, run_id, incoming, steps=steps)


async def _deliver_offer(
    organization_id: UUID,
    run_id: UUID,
    incoming: IncomingMessage,
    *,
    steps: list[str],
    buttons: MessageButtons | None = None,
) -> None:
    """Check current bot and sender access before posting a deferred offer."""
    from app.db.session import get_db_context
    from app.repositories import agent_run_repo
    from app.services.channels.router import ChannelMessageRouter

    # Reload authority after the model call: the bot may have been disabled
    # while it was reading. No ORM identity from that session is reused.
    async with get_db_context() as delivery_db:
        bot = await channel_bot_repo.get_for_org(
            delivery_db, UUID(incoming.bot_id), organization_id=organization_id
        )
        if bot is None or not bot.is_active or bot.organization_id != organization_id:
            return
        parent = await agent_run_repo.get_run(delivery_db, run_id, organization_id=organization_id)
        if parent is None or not await ChannelMessageRouter().may_continue(
            delivery_db, parent, incoming
        ):
            return
        await ChannelNextSteps(delivery_db).offer(
            bot, incoming, run_id=run_id, steps=steps, buttons=buttons
        )


async def incoming_for_run(
    db: AsyncSession, run: AgentRun, *, bot_id: UUID, platform_chat_id: str
) -> IncomingMessage | None:
    """The sender of a run's chat turn, rebuilt from the run and the chat's session.

    The approver may be somebody else, so neither their identity nor a live
    request's session stands in for the original channel participant. `None` when
    the run has no chat account, when the account or the chat's session is gone,
    or when the chat has moved on to another conversation.
    """
    from app.repositories import channel_identity_repo, channel_session_repo

    if run.channel_identity_id is None:
        return None
    identity = await channel_identity_repo.get_by_id(db, run.channel_identity_id)
    session = await channel_session_repo.get_by_bot_and_chat(db, bot_id, platform_chat_id)
    if identity is None or session is None or session.conversation_id != run.conversation_id:
        return None
    return IncomingMessage(
        platform=identity.platform,
        bot_id=str(bot_id),
        platform_user_id=identity.platform_user_id,
        platform_chat_id=platform_chat_id,
        chat_type=session.chat_type,
        text="",
        raw={"server_url": identity.server_url} if identity.platform == "matrix" else {},
    )


async def offer_after_resume(
    organization_id: UUID,
    run_id: UUID,
    bot_id: UUID,
    platform_chat_id: str,
    *,
    buttons: MessageButtons | None = None,
) -> None:
    """Resolve the original sender after a resumed answer commits, in our own session.

    The approver may be somebody else. Neither their identity nor the resumed
    request's live session may stand in for the original channel participant.
    """
    from app.db.session import get_db_context
    from app.repositories import agent_run_repo

    async with get_db_context() as db:
        run = await agent_run_repo.get_run(db, run_id, organization_id=organization_id)
        if run is None:
            return
        incoming = await incoming_for_run(db, run, bot_id=bot_id, platform_chat_id=platform_chat_id)
        if incoming is None:
            return
    if buttons:
        # Explicit choices need neither a suggestion model nor an available model slot.
        await _deliver_offer(organization_id, run_id, incoming, steps=[], buttons=buttons)
    else:
        await offer_after_answer(organization_id, run_id, incoming)
