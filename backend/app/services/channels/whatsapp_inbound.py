"""What happens to a verified WhatsApp batch, and to a customer who writes again (#2076).

The webhook route has checked the signature before it calls `receive`, so nothing
here is written for a forged body. `receive` runs in the request's transaction:
each customer's latest Meta message timestamp is recorded in it, and the customer's
messages are queued durably in the same transaction, so a worker reads the
committed timestamp even after an API restart.

When a customer writes after a run's answer was held outside the 24-hour window,
`handle_customer` sends the held answers first, oldest first, then routes the
batch - always - and only then offers again the prompts the held runs still wait
on. That order is the point: a question offered before the batch is routed would
take the message that triggered it as its answer. The delivery and the prompts run
under the chat's lock, which is released while the batch is routed because
`route` takes it itself.
"""

import hashlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import anyio
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.channel_bot import ChannelBot
from app.db.models.conversation import Message
from app.db.session import get_db_context
from app.repositories import (
    agent_run_repo,
    channel_bot_repo,
    channel_identity_repo,
    channel_session_repo,
    conversation_repo,
    member_repo,
    whatsapp_customer_repo,
)
from app.services.background_jobs import enqueue
from app.services.channel_bot import unseal_bot_token, unseal_webhook_secret
from app.services.channels.base import (
    IncomingMessage,
    IncomingPress,
    OutgoingMessage,
    is_run_control,
    read_feedback,
)
from app.services.channels.dedupe import claim_delivery, claim_press, release_press
from app.services.channels.feedback import ChannelFeedback
from app.services.channels.formatting import WAITS_FOR_A_PERSON
from app.services.channels.handback import NOTICES, for_the_run
from app.services.channels.ingress import queue_message
from app.services.channels.next_steps import ChannelNextSteps, incoming_for_run, read_next
from app.services.channels.prompts import ChannelPrompts
from app.services.channels.router import ChannelMessageRouter, chat_lock
from app.services.channels.whatsapp import whatsapp_adapter
from app.services.channels.whatsapp_customers import Held, WindowStore
from app.services.channels.whatsapp_graph import CLOSED_WINDOW_CODE
from app.services.channels.whatsapp_payload import (
    ParsedWebhook,
    WhatsAppMessage,
    group_by_customer,
    parse_webhook,
    platform_user_id_for,
    to_event,
    to_incoming,
    verify_signature,
)
from app.services.channels.whatsapp_window import FILES_NOT_DELIVERED, NUDGE_REPLY_ID, NUDGE_THANKS
from app.services.workflow_execution import channel_buttons
from app.worker.jobs import (
    PROCESS_WHATSAPP_DELIVERY,
    PROCESS_WHATSAPP_WINDOW_REFUSAL,
    WhatsAppDelivery,
    WhatsAppWindowRefusal,
)

logger = logging.getLogger(__name__)

_PARKED = frozenset({RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value})
_NO_ANSWER = "Done."


def _now() -> datetime:
    """The clock, named so a test can freeze it."""
    return datetime.now(UTC)


def _run_id(callback: str | None) -> UUID | None:
    try:
        return UUID(callback) if callback else None
    except ValueError:
        return None


def log_parsed(
    bot: ChannelBot, parsed: ParsedWebhook, *, routed: int = 0, owner: bool = False
) -> None:
    """Log what a parsed batch dropped for one bot.

    `routed` is how many foreign changes were handed to the bots that own them: they
    are not dropped. `owner` marks a bot that was handed its own changes: the other
    changes in the body belong to the URL bot and are not its to report, so its
    record counts no foreign changes. Counts only: a dropped message's content can
    carry a customer's number.
    """
    foreign = 0 if owner else parsed.foreign - routed
    if foreign or parsed.unidentified:
        logger.warning(
            "whatsapp_webhook_dropped",
            extra={
                "bot_id": str(bot.id),
                "foreign": foreign,
                "unidentified": parsed.unidentified,
            },
        )
    if parsed.stale or parsed.ignored:
        logger.info(
            "whatsapp_webhook_dropped",
            extra={"bot_id": str(bot.id), "stale": parsed.stale, "ignored": parsed.ignored},
        )
    for status in parsed.statuses:
        if status.status == "failed":
            # Never the wamid: it is base64 of ids that include the customer's number.
            logger.info(
                "whatsapp_status_failed",
                extra={
                    "bot_id": str(bot.id),
                    "status": "failed",
                    "codes": list(status.error_codes),
                },
            )


class WhatsAppInbound:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def route_others(
        self,
        url_bot: ChannelBot,
        body: bytes,
        signature: str | None,
        payload: Mapping[str, Any],
        parsed: ParsedWebhook,
        *,
        now: datetime,
    ) -> int:
        """Hand each change for another number to the bot that owns it; returns the changes routed.

        One Meta app serves several numbers through one callback URL. The URL bot
        anchors the organization; each candidate in it must verify the body with
        its own app secret. Exactly one such bot may own a number: none, or several,
        and the change is dropped and logged. An unreadable candidate secret does
        not fail the batch.

        Raises:
            Exception: Whatever `receive` raised for a routed bot. It fails the whole
                batch, as for the URL bot, and Meta delivers it again.
        """
        if not parsed.others:
            return 0
        owners = await channel_bot_repo.get_active_whatsapp_by_numbers(
            self.db, organization_id=url_bot.organization_id, pairs=parsed.others
        )
        routed = 0
        for account_id, phone_number_id in parsed.others:
            candidates = [
                bot
                for bot in owners
                if bot.id != url_bot.id
                and (bot.whatsapp_account_id, bot.whatsapp_phone_number_id)
                == (account_id, phone_number_id)
            ]
            admitted: list[ChannelBot] = []
            for bot in candidates:
                try:
                    secret = unseal_webhook_secret(bot)
                    if secret and verify_signature(body, signature, secret):
                        admitted.append(bot)
                except Exception as exc:
                    logger.warning(
                        "whatsapp_owner_secret_unreadable",
                        extra={
                            "bot_id": str(url_bot.id),
                            "owner_id": str(bot.id),
                            "phone_number_id": phone_number_id,
                            "error": type(exc).__name__,
                        },
                    )
            if len(admitted) > 1:
                logger.warning(
                    "whatsapp_number_ambiguous",
                    extra={
                        "bot_id": str(url_bot.id),
                        "phone_number_id": phone_number_id,
                        "count": len(admitted),
                    },
                )
                continue
            if not admitted:
                logger.warning(
                    "whatsapp_number_unrouted",
                    extra={
                        "bot_id": str(url_bot.id),
                        "phone_number_id": phone_number_id,
                    },
                )
                continue
            (owner,) = admitted
            for_owner = parse_webhook(
                payload, phone_number_id=phone_number_id, account_id=account_id, now=now
            )
            log_parsed(owner, for_owner, owner=True)
            await self.receive(owner, for_owner)
            routed += for_owner.own
        return routed

    async def receive(self, bot: ChannelBot, parsed: ParsedWebhook) -> None:
        """Record every customer's latest message time, then queue each customer's batch.

        The time is Meta's own `timestamp` on the message, written for every message
        that parsed - a tap, a sender the router will refuse - and never for a status.
        Customers are written in `bsuid` order so two batches cannot deadlock on
        each other's rows.

        Raises:
            Exception: Whatever the store raised for a customer that could not be
                recorded. It fails the whole batch and nothing is queued, so the
                route answers 500 and Meta delivers the batch again.
        """
        latest: dict[str, datetime] = {}
        for message in parsed.messages:
            latest[message.bsuid] = max(message.sent_at, latest.get(message.bsuid, message.sent_at))
        for bsuid in sorted(latest):
            await whatsapp_customer_repo.record_inbound(
                self.db,
                organization_id=bot.organization_id,
                bot_id=bot.id,
                bsuid=bsuid,
                sent_at=latest[bsuid],
            )
        for group in group_by_customer(parsed.messages):
            delivery: list[WhatsAppMessage] = []
            for message in group:
                if message.reply_id is None and is_run_control(message.text):
                    # Controls use the shared system queue and can interrupt a running turn.
                    await queue_message(
                        self.db,
                        bot,
                        to_incoming(
                            message, bot_id=str(bot.id), organization_id=bot.organization_id
                        ),
                    )
                else:
                    delivery.append(message)
            if not delivery:
                continue
            chat_id = delivery[0].bsuid
            recipient = hashlib.sha256(f"{bot.id}:{chat_id}".encode()).hexdigest()
            batch = hashlib.sha256(
                "\n".join(message.wamid for message in delivery).encode()
            ).hexdigest()
            await enqueue(
                self.db,
                PROCESS_WHATSAPP_DELIVERY,
                WhatsAppDelivery(
                    organization_id=bot.organization_id,
                    bot_id=bot.id,
                    authorization_generation=bot.authorization_generation,
                    chat_id=chat_id,
                    messages_json=TypeAdapter(list[WhatsAppMessage]).dump_json(delivery).decode(),
                ),
                organization_id=bot.organization_id,
                concurrency_key=f"whatsapp:{recipient}",
                dedupe_key=f"whatsapp:{recipient}:{bot.authorization_generation}:{batch}",
                dedupe_active=True,
            )
        await self._queue_closed_window_statuses(bot, parsed)

    async def _queue_closed_window_statuses(self, bot: ChannelBot, parsed: ParsedWebhook) -> None:
        """Act on a `failed` status only for the run its callback data names.

        Meta's 131047 on a status means the window was closed for a message we sent.
        Which run that was is whatever the status echoes of `biz_opaque_callback_data`;
        a status that names none is only logged, never guessed at.
        """
        closed: dict[tuple[str, UUID], datetime | None] = {}
        for status in parsed.statuses:
            if status.status != "failed":
                continue
            run_id = _run_id(status.callback)
            if CLOSED_WINDOW_CODE not in status.error_codes:
                if run_id is not None:
                    logger.warning(
                        "whatsapp_send_failed",
                        extra={
                            "bot_id": str(bot.id),
                            "run_id": str(run_id),
                            "codes": list(status.error_codes),
                        },
                    )
                continue
            if run_id is None or status.recipient is None:
                logger.warning("whatsapp_closed_window_unattributed", extra={"bot_id": str(bot.id)})
                continue
            key = (status.recipient, run_id)
            seen = closed.get(key)
            closed[key] = max(status.at, seen) if status.at and seen else status.at or seen
        for (chat_id, run_id), at in closed.items():
            await enqueue(
                self.db,
                PROCESS_WHATSAPP_WINDOW_REFUSAL,
                WhatsAppWindowRefusal(
                    organization_id=bot.organization_id,
                    bot_id=bot.id,
                    authorization_generation=bot.authorization_generation,
                    chat_id=chat_id,
                    run_id=run_id,
                    at=at,
                ),
                organization_id=bot.organization_id,
                concurrency_key=f"whatsapp-window:{bot.id}:{run_id}",
            )


_MAX_PHONE_DIGITS = 15


def _phone_digits(messages: list[WhatsAppMessage]) -> str | None:
    """The newest number in the batch as one to fifteen digits, or `None`."""
    raw = next((m.phone for m in reversed(messages) if m.phone), None)
    digits = "".join(ch for ch in raw or "" if ch.isdigit())
    return digits if 1 <= len(digits) <= _MAX_PHONE_DIGITS else None


async def _admitted_bot(
    db: AsyncSession, bot_id: str, organization_id: UUID, authorization_generation: UUID | None
) -> ChannelBot | None:
    """Load the bot whose verified WhatsApp connection authorized this job."""
    bot = await channel_bot_repo.get_for_org(db, UUID(bot_id), organization_id=organization_id)
    if (
        bot is not None
        and authorization_generation is not None
        and bot.authorization_generation != authorization_generation
    ):
        raise BadRequestError(
            message="The WhatsApp connection changed after this delivery was received."
        )
    return bot


async def _keep_phone(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    messages: list[WhatsAppMessage],
    *,
    authorization_generation: UUID | None = None,
) -> None:
    """Keep the number of a customer the line answers as a stranger; drop it for a member.

    This is the only place a number is written, in the delivery worker and after the
    access policy has let the message through: the inbound upsert never carries one.
    A failure leaves the customer's message to be routed and logs the bot and the
    exception type, never the number.
    """
    digits = _phone_digits(messages)
    try:
        async with get_db_context() as db:
            bot = await _admitted_bot(db, bot_id, organization_id, authorization_generation)
            if bot is None:
                return
            identity = await channel_identity_repo.get_by_platform_user(
                db, "whatsapp", platform_user_id_for(organization_id, chat_id)
            )
            if (
                identity is not None
                and identity.user_id is not None
                and await member_repo.get_active(
                    db, organization_id=organization_id, user_id=identity.user_id
                )
                is not None
            ):
                await whatsapp_customer_repo.clear_phone(
                    db, organization_id=organization_id, bsuid=chat_id
                )
            elif digits is not None and ChannelMessageRouter().admits_stranger(
                to_incoming(messages[-1], bot_id=bot_id, organization_id=organization_id), bot
            ):
                await whatsapp_customer_repo.set_phone(
                    db,
                    organization_id=organization_id,
                    bot_id=UUID(bot_id),
                    bsuid=chat_id,
                    phone=digits,
                )
    except Exception as failure:
        logger.warning(
            "whatsapp_phone_unsaved", extra={"bot_id": bot_id, "error": type(failure).__name__}
        )


async def handle_customer(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    messages: list[WhatsAppMessage],
    *,
    authorization_generation: UUID | None = None,
    store: WindowStore | None = None,
) -> None:
    """Deliver what was held for the customer, route their messages, then offer prompts again.

    The held-answer code can fail without costing the customer their message: the
    batch is routed whatever happens before it. The lock is taken only when
    something is held, so a message that steers a running turn never waits behind it.
    """
    store = store or WindowStore()
    delivered: list[Held] = []
    await _keep_phone(
        bot_id,
        organization_id,
        chat_id,
        messages,
        authorization_generation=authorization_generation,
    )
    try:
        if await store.has_held(bot_id, chat_id, now=_now()):
            async with chat_lock(bot_id, chat_id):
                await _deliver_answers(
                    bot_id,
                    organization_id,
                    chat_id,
                    store,
                    delivered,
                    authorization_generation=authorization_generation,
                )
    except Exception as failure:
        logger.warning(
            "whatsapp_held_failed", extra={"bot_id": bot_id, "error": type(failure).__name__}
        )
    # A tap on the template's own quick-reply button asked for the answer that was just
    # sent; any other button tap is a message like another and is routed.
    show_me = await _template_button(bot_id, store) if any(h.answer for h in delivered) else None
    events = []
    for message in messages:
        if message.reply_id == NUDGE_REPLY_ID:
            # The nudge's own button: it asks for nothing, so it is thanked and never routed.
            await _thank_for_nudge(
                bot_id,
                organization_id,
                chat_id,
                message,
                thank=not any(held.answer for held in delivered),
                authorization_generation=authorization_generation,
            )
            continue
        if (
            message.kind == "button"
            and message.reply_id is None
            and show_me is not None
            and message.text == show_me
        ):
            # Dropped, but still taken, so a redelivery of it is not routed as a new turn later.
            await claim_delivery(
                to_incoming(message, bot_id=bot_id, organization_id=organization_id)
            )
            continue
        events.append(to_event(message, bot_id=bot_id, organization_id=organization_id))
    if events:
        if authorization_generation is None:
            await process_channel_events_in_order(events)
        else:
            await process_channel_events_in_order(
                events, admission=(organization_id, authorization_generation)
            )
    owing = [held for held in delivered if held.prompts_owed]
    if not owing:
        return
    try:
        async with chat_lock(bot_id, chat_id):
            await _offer_again(
                bot_id,
                organization_id,
                chat_id,
                owing,
                store,
                authorization_generation=authorization_generation,
            )
    except Exception as failure:
        logger.warning(
            "whatsapp_offer_failed", extra={"bot_id": bot_id, "error": type(failure).__name__}
        )
        for held in owing:
            await store.release(held)


async def _thank_for_nudge(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    message: WhatsAppMessage,
    *,
    thank: bool,
    authorization_generation: UUID | None,
) -> None:
    """Thank the customer for a tap on the nudge's button, once however often Meta redelivers it.

    The thanks is free-form: the tap has just reopened the window. It is skipped
    (the tap is still taken) when the tap has just released the answer it promised.
    A failure is only logged, and never costs the customer the rest of the batch.
    """
    try:
        if not await claim_delivery(
            to_incoming(message, bot_id=bot_id, organization_id=organization_id)
        ):
            return
        if not thank:
            return
        token = await _bot_token(bot_id, organization_id, authorization_generation)
        if token is None:
            return
        await whatsapp_adapter().send_message(
            token, OutgoingMessage(platform_chat_id=chat_id, text=NUDGE_THANKS)
        )
    except Exception as failure:
        logger.warning(
            "whatsapp_nudge_thanks_failed",
            extra={"bot_id": bot_id, "error": type(failure).__name__},
        )


async def _template_button(bot_id: str, store: WindowStore) -> str | None:
    """The bot's late-answer template's quick-reply label; `None` when it has none or cannot be read."""
    try:
        template = await store.late_template(bot_id)
    except Exception as failure:
        logger.warning(
            "whatsapp_template_unread", extra={"bot_id": bot_id, "error": type(failure).__name__}
        )
        return None
    return template.button if template is not None else None


@dataclass(frozen=True)
class _Owed:
    """What one held run needs, read in one session so the session is closed before any send."""

    admitted: bool
    parked: bool
    text: str


async def _run_is_admitted(db: AsyncSession, run: AgentRun, *, bot_id: str, chat_id: str) -> bool:
    """Check current admission for the run's own sender and original destination."""
    incoming = await incoming_for_run(db, run, bot_id=UUID(bot_id), platform_chat_id=chat_id)
    return (
        incoming is not None
        and (await ChannelMessageRouter().admission(db, run, incoming)).verdict != "refused"
    )


async def _read_run(
    db: AsyncSession, run: AgentRun, held: Held, *, bot_id: str, organization_id: UUID, chat_id: str
) -> _Owed:
    return _Owed(
        admitted=await _run_is_admitted(db, run, bot_id=bot_id, chat_id=chat_id),
        parked=run.status in _PARKED,
        text=(await _owed_answer(db, run, held, organization_id) if held.answer else _NO_ANSWER),
    )


def _saved(message: Message | None, run: AgentRun) -> str:
    """A saved answer as it was saved, or what the run owes when there is none.

    That is `"Done."`, or for a run acting as its agent that parked again, the
    sentence saying a person decides. The router's notes are not saved, so they
    are not sent again.
    """
    content = message.content if message is not None else ""
    return content if content.strip() else _without_words(run)


def _without_words(run: AgentRun) -> str:
    if run.runs_as_agent and run.status == RunStatus.AWAITING_APPROVAL.value:
        return WAITS_FOR_A_PERSON
    return _NO_ANSWER


async def _owed_answer(db: AsyncSession, run: AgentRun, held: Held, organization_id: UUID) -> str:
    """The exact answer the row owes, by the id of the message saved when it was held."""
    if held.message_id is None:
        return _without_words(run)
    return _saved(
        await conversation_repo.answer_message(
            db, held.message_id, run_id=run.id, organization_id=organization_id
        ),
        run,
    )


async def _latest_answer(db: AsyncSession, run: AgentRun) -> str:
    """The run's latest saved answer, for the preview of an answer Meta has just refused."""
    return _saved(
        await conversation_repo.last_answer_message(
            db, run.id, organization_id=run.organization_id
        ),
        run,
    )


async def _bot_token(
    bot_id: str, organization_id: UUID, authorization_generation: UUID | None
) -> str | None:
    """The bot's token, or `None` when the bot is gone or switched off."""
    async with get_db_context() as db:
        bot = await _admitted_bot(db, bot_id, organization_id, authorization_generation)
        return unseal_bot_token(bot) if bot is not None and bot.is_active else None


def _log_held_failure(event: str, bot_id: str, run_id: UUID, failure: Exception) -> None:
    logger.warning(
        event, extra={"bot_id": bot_id, "run_id": str(run_id), "error": type(failure).__name__}
    )


async def _deliver_answers(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    store: WindowStore,
    delivered: list[Held] | None = None,
    *,
    authorization_generation: UUID | None = None,
) -> list[Held]:
    """Send the customer's held answers, oldest first; the caller holds the chat's lock.

    Each row owes one saved answer, sent once by its own message id; a run held twice
    sends both, in the order they were held. A row may also owe a fixed notice
    sentence, sent after its answer whatever the run's status; a notice that cannot
    be delivered (the run or its sender is gone) is dropped, never held.

    A row leaves the claim only when its answer was sent, its run moved on, or a
    later step settles it. Whatever is not settled when this returns is given
    back with its flags and reason intact: a sender who is no longer admitted, a
    send that failed, a crash. Returns the rows whose answer was sent and those
    that still owe prompts; with `delivered` given, they are appended to it as they
    settle, so a failure part-way still leaves the caller what was done. A row a
    newer claim took, or that is gone, is returned only for its answer: whoever holds
    it next owns its notice and its prompts. A row whose own answer settlement gave
    the claim back after a re-hold is returned owing prompts, which `_offer_again`
    then skips.
    """
    claimed = await store.claim_held(bot_id, chat_id, now=_now())
    pending = list(claimed)
    # A run's prompts are offered once, after its last row: every row of it but that
    # one only owes what it was holding.
    last_of_run = {held.run_id: held.id for held in claimed}
    delivered = [] if delivered is None else delivered
    try:
        if not claimed or await store.window(bot_id, chat_id, now=_now()) is False:
            return []
        token = await _bot_token(bot_id, organization_id, authorization_generation)
        if token is None:
            return []
        for held in claimed:
            async with get_db_context() as db:
                run = await agent_run_repo.get_run(db, held.run_id, organization_id=organization_id)
                owed = (
                    await _read_run(
                        db,
                        run,
                        held,
                        bot_id=bot_id,
                        organization_id=organization_id,
                        chat_id=chat_id,
                    )
                    if run is not None
                    else None
                )
            if owed is None:
                await store.done(held)
                pending.remove(held)
                continue
            # A notice that is no longer deliverable is dropped, as `send_notice` drops it;
            # an answer waits for the sender to be admitted again.
            notice_only = held.notice is not None and not held.answer
            if not owed.admitted and not notice_only:
                logger.info(
                    "whatsapp_held_not_admitted",
                    extra={"bot_id": bot_id, "run_id": str(held.run_id)},
                )
                continue
            prompts_owed = owed.admitted and owed.parked and last_of_run[held.run_id] == held.id
            sentence = NOTICES.get(held.notice) if held.notice is not None else None
            if sentence is not None and run is not None:
                sentence = for_the_run(run, sentence)
            if held.notice is not None and sentence is None:
                logger.warning(
                    "whatsapp_held_notice_unknown",
                    extra={"bot_id": bot_id, "run_id": str(held.run_id), "notice": held.notice},
                )
            sends_notice = sentence is not None and owed.admitted
            try:
                if held.answer:
                    text = f"{owed.text}\n\n{FILES_NOT_DELIVERED}" if held.files else owed.text
                    await whatsapp_adapter().send_message(
                        token,
                        OutgoingMessage(
                            platform_chat_id=chat_id, text=text, run_id=str(held.run_id)
                        ),
                    )
            except Exception as failure:
                _log_held_failure("whatsapp_held_send_failed", bot_id, held.run_id, failure)
                break
            if held.answer and sends_notice:
                # Settled before the notice goes: a failed notice must not send the answer again.
                try:
                    settled = await store.answer_sent(
                        held, prompts_owed=prompts_owed, keep_notice=True
                    )
                except Exception as failure:
                    _log_held_failure("whatsapp_held_settle_failed", bot_id, held.run_id, failure)
                    break
                if not settled:
                    # A newer claim owns the row and its notice; this holder sent the answer.
                    pending.remove(held)
                    delivered.append(replace(held, prompts_owed=False))
                    continue
            if sends_notice:
                try:
                    await whatsapp_adapter().send_message(
                        token,
                        OutgoingMessage(
                            platform_chat_id=chat_id,
                            text=sentence,
                            run_id=str(held.run_id),
                            notice=held.notice,
                        ),
                    )
                except Exception as failure:
                    _log_held_failure("whatsapp_held_send_failed", bot_id, held.run_id, failure)
                    break
            if held.answer and not sends_notice:
                settled = await store.answer_sent(held, prompts_owed=prompts_owed)
                pending.remove(held)
                delivered.append(replace(held, prompts_owed=prompts_owed and settled))
            elif prompts_owed:
                settled = held.notice is None or await store.notice_sent(held)
                pending.remove(held)
                if settled:
                    delivered.append(replace(held, prompts_owed=True))
                elif held.answer:
                    delivered.append(replace(held, prompts_owed=False))
            elif not owed.admitted and owed.parked and last_of_run[held.run_id] == held.id:
                # The notice is dropped but the run's prompts stay held for a later delivery.
                await store.notice_sent(held)
            else:
                await store.done(held)
                pending.remove(held)
                if held.answer:
                    delivered.append(replace(held, prompts_owed=False))
        return delivered
    finally:
        for held in pending:
            await store.release(held)


async def _offer_again(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    held: list[Held],
    store: WindowStore,
    *,
    authorization_generation: UUID | None = None,
) -> None:
    """Offer again what each run still waits on, then settle its row.

    `ChannelPrompts.offer` never raises and says whether everything was offered. A
    row is dropped when it was, or when nothing is left to offer (the bot is off, or
    the run is gone or no longer parked); otherwise the claim is given back so the
    next delivery tries again. A re-offer that keeps failing is released every time,
    so each customer message re-sends the prompts that did arrive (`resend=True`)
    until the run moves on.
    """
    for row in held:
        if not await store.holds(row):
            continue
        offered = True
        try:
            async with get_db_context() as db:
                bot = await _admitted_bot(db, bot_id, organization_id, authorization_generation)
                run = await agent_run_repo.get_run(db, row.run_id, organization_id=organization_id)
                if bot is not None and bot.is_active and run is not None and run.status in _PARKED:
                    offered = await ChannelPrompts(db).offer(
                        bot,
                        platform="whatsapp",
                        platform_chat_id=chat_id,
                        run_id=run.id,
                        resend=True,
                    )
        except Exception as failure:
            offered = False
            error = type(failure).__name__
        else:
            error = None
        if offered:
            await store.done(row)
            continue
        logger.warning(
            "whatsapp_offer_failed",
            extra={"bot_id": bot_id, "run_id": str(row.run_id), "error": error},
        )
        await store.release(row)


async def reclaim_after_refusal(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    run_id: UUID,
    at: datetime | None,
    *,
    authorization_generation: UUID | None = None,
    store: WindowStore | None = None,
) -> None:
    """Meta said a message of this run reached a closed window: hold the run and act on it.

    `at` is Meta's own time on the status, or `None` when it sent none. Failures
    are logged by type and raised so the durable job can retry. The run comes from Meta's echo of
    our own callback data, so it is trusted only after it is found in this bot's
    organization and in this customer's chat.
    """
    store = store or WindowStore()
    try:
        await _reclaim(
            bot_id, organization_id, chat_id, run_id, at, store, authorization_generation
        )
    except Exception as failure:
        logger.warning(
            "whatsapp_reclaim_failed",
            extra={"bot_id": bot_id, "run_id": str(run_id), "error": type(failure).__name__},
        )
        raise


async def _reclaim(
    bot_id: str,
    organization_id: UUID,
    chat_id: str,
    run_id: UUID,
    at: datetime | None,
    store: WindowStore,
    authorization_generation: UUID | None,
) -> None:
    async with get_db_context() as db:
        if authorization_generation is not None:
            bot = await _admitted_bot(db, bot_id, organization_id, authorization_generation)
            if bot is None or not bot.is_active:
                return
        run = await agent_run_repo.get_run(db, run_id, organization_id=organization_id)
        session = await channel_session_repo.get_by_bot_and_chat(db, UUID(bot_id), chat_id)
        if (
            run is None
            or run.surface != "whatsapp"
            or session is None
            or session.conversation_id != run.conversation_id
        ):
            logger.warning(
                "whatsapp_callback_ignored", extra={"bot_id": bot_id, "run_id": str(run_id)}
            )
            return
    if at is not None:
        # A status with no time of its own cannot say it is newer than the customer's message.
        await store.close(bot_id, chat_id, at=at)
    async with chat_lock(bot_id, chat_id):
        closed = await store.window(bot_id, chat_id, now=_now()) is False
        token = (
            await _bot_token(bot_id, organization_id, authorization_generation) if closed else None
        )
        preview = None
        if token is not None:
            async with get_db_context() as db:
                run = await agent_run_repo.get_run(db, run_id, organization_id=organization_id)
                if run is not None and await _run_is_admitted(
                    db, run, bot_id=bot_id, chat_id=chat_id
                ):
                    preview = OutgoingMessage(
                        platform_chat_id=chat_id,
                        text=await _latest_answer(db, run),
                        run_id=str(run_id),
                    )

        # A failed read can be retried. Once the hold exists, a provider call
        # may already have been made, so a later attempt must not send a preview.
        if not await store.hold_new(bot_id, chat_id, run_id=str(run_id)):
            return
        if not closed:
            # The customer wrote since: the answer goes out as text, not as a preview.
            delivered = await _deliver_answers(
                bot_id,
                organization_id,
                chat_id,
                store,
                authorization_generation=authorization_generation,
            )
            owing = [held for held in delivered if held.prompts_owed]
            if owing:
                await _offer_again(
                    bot_id,
                    organization_id,
                    chat_id,
                    owing,
                    store,
                    authorization_generation=authorization_generation,
                )
        elif token is not None and preview is not None:
            await whatsapp_adapter().send_held_preview(token, preview)


async def process_channel_events_in_order(
    events: list[IncomingMessage | IncomingPress], *, admission: tuple[UUID, UUID] | None = None
) -> None:
    """Route a durable customer's batch in order, preserving failures for worker retry."""
    for event in events:
        claimed = False
        try:
            async with get_db_context() as db:
                if admission is not None:
                    organization_id, authorization_generation = admission
                    # Keep the checked bot in this session's identity map for the
                    # router and press services, which load it using the same session.
                    bot = await _admitted_bot(
                        db, event.bot_id, organization_id, authorization_generation
                    )
                    if bot is None or not bot.is_active:
                        continue
                if isinstance(event, IncomingMessage):
                    incoming = (
                        event
                        if admission is None
                        else replace(event, authorization_generation=admission[1])
                    )
                    await ChannelMessageRouter().route(incoming, db)
                    continue
                claimed = await claim_press(event)
                if not claimed:
                    continue
                if read_feedback(event.value) is not None:
                    await ChannelFeedback(db).rate(event)
                elif event.value.startswith(channel_buttons.PREFIX):
                    await channel_buttons.receive(db, event)
                elif read_next(event.value) is not None:
                    incoming = await ChannelNextSteps(db).take(event)
                    if incoming is not None:
                        if admission is not None:
                            incoming.authorization_generation = admission[1]
                        await ChannelMessageRouter().route(incoming, db)
                else:
                    # The tap is part of this recipient's delivery, which runs
                    # its turns in order: queuing it apart would reorder them.
                    await ChannelPrompts(db).press(event, in_chat_queue=True)
        except BaseException:
            if claimed and isinstance(event, IncomingPress):
                with anyio.CancelScope(shield=True):
                    await release_press(event)
            raise
