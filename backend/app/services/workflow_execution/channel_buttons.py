"""One chat reply wakes exactly the workflow step that posted the buttons."""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.follow_ups._buttons import MessageButton
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.db.models.workflow_run import (
    NodeAttempt,
    NodeAttemptStatus,
    NodeRun,
    NodeRunStatus,
    WorkflowRunStatus,
)
from app.repositories import channel_bot_repo
from app.repositories import workflow_run as runs
from app.services.channels.base import ChannelChoice, IncomingPress, PromptMessage, channel_key
from app.services.workflow_execution import context, dispatch_queue, events
from app.workflows.contracts.results import Waiting

PREFIX = "aoswf:"


class WorkflowButton(MessageButton):
    value: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Value returned as choice. Defaults to the label.",
    )

    @model_validator(mode="after")
    def one_action(self) -> WorkflowButton:
        if self.url and self.value:
            raise ValueError("A link cannot also return a value")
        return self


class ButtonInput(BaseModel):
    buttons: list[WorkflowButton] = Field(
        default_factory=list,
        max_length=3,
        title="Buttons",
        json_schema_extra={"x-widget": "message-buttons"},
        description='Up to three buttons. Use {"label":"Open","url":"https://example.org"} for a link or {"label":"Yes","value":"yes"} to wait up to 24 hours for a choice.',
    )

    @model_validator(mode="after")
    def distinct_labels(self) -> ButtonInput:
        if len({button.label.casefold() for button in self.buttons}) != len(self.buttons):
            raise ValueError("Give each button a different label")
        return self


class ButtonWait(Waiting):
    """The posted choices live in the attempt result, never in the callback."""

    button_values: list[str]
    message_id: str | None = None


def _callback(node: UUID, attempt_no: int, bot: UUID, platform: str, chat: str, index: int) -> str:
    # Fit Telegram's 64 bytes. Teams supplies a different thread id on invoke.
    data = f"workflow-button:{node}:{attempt_no}:{bot}:{platform}:{index}:{channel_key(chat)}"
    tag = hmac.digest(settings.SECRET_KEY.encode(), data.encode(), "sha256")[:15]
    return f"{PREFIX}{node.hex}:{index}:{base64.urlsafe_b64encode(tag).decode()}"


def prompt_for(
    bot: UUID, platform: str, chat: str, text: str, buttons: list[WorkflowButton]
) -> PromptMessage:
    return PromptMessage(
        platform_chat_id=chat,
        text=text,
        bot_id=str(bot),
        choices=[
            ChannelChoice(
                label=b.label,
                url=b.url,
                value=""
                if b.url
                else _callback(
                    context.current().node_run_id,
                    context.current().attempt_no,
                    bot,
                    platform,
                    chat,
                    i,
                ),
            )
            for i, b in enumerate(buttons)
        ],
    )


def wait_for_choice(
    buttons: list[WorkflowButton], message_id: str | None = None
) -> ButtonWait | None:
    if all(b.url for b in buttons):
        return None
    return ButtonWait(
        reason="timer",
        resume_token=str(context.current().node_run_id),
        resume_at=datetime.now(UTC) + timedelta(days=1),
        button_values=["" if b.url else b.value or b.label for b in buttons],
        message_id=message_id,
    )


def _card(message_id: str | None) -> str:
    return hashlib.sha256(message_id.encode()).hexdigest() if message_id else ""


async def _pressed(db: AsyncSession, attempt: NodeAttempt, card: str) -> int | None:
    return await runs.button_press_index(
        db,
        node_run_id=attempt.node_run_id,
        attempt_no=attempt.attempt_no,
        kind=events.EventKind.NODE_BUTTON_PRESSED,
        card=card,
    )


async def selection(db: AsyncSession, attempt: NodeAttempt, wait: ButtonWait) -> str | None:
    index = await _pressed(db, attempt, _card(wait.message_id))
    return wait.button_values[index] if index is not None else None


async def resume(
    db: AsyncSession, step: NodeRun, latest: NodeAttempt | None
) -> context.ButtonWake | None:
    """Only a durable button wait is a wake. Explicit reruns must post again."""
    if (
        step.waiting_reason != "timer"
        or not latest
        or not latest.result
        or "button_values" not in latest.result
    ):
        return None
    wait = ButtonWait.model_validate(latest.result)
    return context.ButtonWake(await selection(db, latest, wait), wait.message_id)


async def _candidate(
    db: AsyncSession,
    press: IncomingPress,
    *,
    organization_id: UUID,
    node_id: UUID,
    index: int,
    card: str,
    for_update: bool,
) -> tuple[UUID, int, str | None] | None:
    current = await runs.active_button_attempt(
        db, node_run_id=node_id, organization_id=organization_id, for_update=for_update
    )
    if current is None:
        return None
    step, attempt = current
    expected = _callback(
        node_id,
        attempt.attempt_no,
        UUID(press.bot_id),
        press.platform,
        press.platform_chat_id,
        index,
    )
    if not secrets.compare_digest(expected, press.value):
        return None
    if await _pressed(db, attempt, card) is not None:
        return None
    choice = None
    if step.status == NodeRunStatus.RUNNING:
        if attempt.status != NodeAttemptStatus.IN_FLIGHT:
            return None
    else:
        if (
            step.waiting_reason != "timer"
            or not attempt.result
            or "button_values" not in attempt.result
        ):
            return None
        wait = ButtonWait.model_validate(attempt.result)
        if (
            wait.resume_at is None
            or wait.resume_at <= datetime.now(UTC)
            or index >= len(wait.button_values)
            or _card(wait.message_id) != card
        ):
            return None
        choice = wait.button_values[index]
    return step.workflow_run_id, attempt.attempt_no, choice


async def receive(db: AsyncSession, press: IncomingPress) -> str | None:
    """Accept the first platform-authenticated reply in the destination chat."""
    from app.services.channels.router import ChannelMessageRouter

    match = re.fullmatch(r"aoswf:([0-9a-f]{32}):([0-2]):[A-Za-z0-9_-]{20}", press.value)
    if not match or not press.platform_user_id:
        return None
    node_id, index = UUID(match[1]), int(match[2])
    bot_id = UUID(press.bot_id)
    bot = await channel_bot_repo.get_for_inbound(db, bot_id)
    if not bot or not bot.is_active or bot.platform != press.platform:
        return None
    try:
        await ChannelMessageRouter()._check_rate_limit(
            bot, press.platform_user_id, surface="channel-ingress"
        )
    except BadRequestError:
        return None
    # Recording an index and advancing a timer change neither file nor inline
    # quotas. Reject stale taps without locks, then recheck under the run lock
    # in case a competing reply, settlement or cancellation won the race.
    card = _card(press.message_id) if press.platform == "teams" else ""
    candidate = await _candidate(
        db,
        press,
        organization_id=bot.organization_id,
        node_id=node_id,
        index=index,
        card=card,
        for_update=False,
    )
    if candidate is None:
        return None
    run = await runs.get_run_for_update(db, candidate[0], organization_id=bot.organization_id)
    if run is None or WorkflowRunStatus(run.status).is_terminal:
        return None
    candidate = await _candidate(
        db,
        press,
        organization_id=bot.organization_id,
        node_id=node_id,
        index=index,
        card=card,
        for_update=True,
    )
    if candidate is None:
        return None
    _, attempt_no, choice = candidate
    # The message may already be visible while the sender is still in flight.
    # Record only the signed index. Settle reads it under the same run lock
    # once it knows the actual card id and has persisted the choices.
    await events.append(
        db,
        run=run,
        kind=events.EventKind.NODE_BUTTON_PRESSED,
        node_run_id=node_id,
        payload={"attempt_no": attempt_no, "index": index, "card": card},
    )
    if choice is not None:
        await dispatch_queue.wake_now(db, run=run, node_run_id=node_id)
    return choice
