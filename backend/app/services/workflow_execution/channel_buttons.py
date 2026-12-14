"""One chat reply wakes exactly the workflow step that posted the buttons."""

import base64
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.follow_ups._buttons import MessageButton
from app.core.config import settings
from app.db.locks import LockScope, hold_subject
from app.db.models.workflow_run import NodeRunStatus, WorkflowRunStatus
from app.db.session import get_worker_db_context
from app.repositories import channel_bot_repo
from app.repositories import workflow_run as runs
from app.services.channels.base import ChannelChoice, IncomingPress, PromptMessage, channel_key
from app.services.workflow_execution import context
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


def _callback(node: UUID, bot: UUID, platform: str, chat: str, index: int) -> str:
    # Fit Telegram's 64 bytes. Teams supplies a different thread id on invoke.
    data = f"workflow-button:{node}:{bot}:{platform}:{index}:{channel_key(chat)}"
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
                else _callback(context.current().node_run_id, bot, platform, chat, i),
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


async def selected() -> tuple[str, str | None] | None:
    """A wake only collects a choice. It must never repeat the remote write."""
    async with get_worker_db_context() as db:
        step = await runs.get_node_run_by_id(db, context.current().node_run_id)
        if step is None or step.resume_payload is None:
            return None
        return step.resume_payload["choice"], step.resume_payload.get("message_id")


async def receive(db: AsyncSession, press: IncomingPress) -> str | None:
    """Accept the first platform-authenticated reply in the destination chat."""
    from app.services.workflow_execution.resume import wake_with_payload

    match = re.fullmatch(r"aoswf:([0-9a-f]{32}):([0-2]):[A-Za-z0-9_-]{20}", press.value)
    if not match or not press.platform_user_id:
        return None
    node_id, index = UUID(match[1]), int(match[2])
    bot_id = UUID(press.bot_id)
    expected = _callback(node_id, bot_id, press.platform, press.platform_chat_id, index)
    if not secrets.compare_digest(expected, press.value):
        return None
    bot = await channel_bot_repo.get_for_inbound(db, bot_id)
    if not bot or not bot.is_active or bot.platform != press.platform:
        return None
    step = await runs.get_node_run_by_id(db, node_id)
    if not step or step.organization_id != bot.organization_id:
        return None
    await hold_subject(db, LockScope.WORKFLOW_FILE_BYTES, bot.organization_id)
    await hold_subject(db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, bot.organization_id)
    run = await runs.get_run_for_update(
        db, step.workflow_run_id, organization_id=bot.organization_id
    )
    if run is None or WorkflowRunStatus(run.status).is_terminal:
        return None
    step = await runs.get_node_run_by_id_for_update(db, node_id)
    if (
        not step
        or step.status != NodeRunStatus.WAITING
        or step.waiting_reason != "timer"
        or step.resume_payload is not None
    ):
        return None
    attempt = await runs.get_latest_attempt(db, node_run_id=node_id)
    if not attempt or not attempt.result or "button_values" not in attempt.result:
        return None
    wait = ButtonWait.model_validate(attempt.result)
    if (
        wait.resume_at is None
        or wait.resume_at <= datetime.now(UTC)
        or index >= len(wait.button_values)
    ):
        return None
    choice = wait.button_values[index]
    if not choice or (wait.message_id and wait.message_id != press.message_id):
        return None
    await wake_with_payload(db, run, [step], {"choice": choice, "message_id": wait.message_id})
    return choice
