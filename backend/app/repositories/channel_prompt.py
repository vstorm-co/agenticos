"""Channel prompts: the approvals and questions a chat was offered as buttons."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.channel_prompt import (
    APPROVAL,
    FOLLOW_UP,
    QUESTION,
    ChannelPrompt,
    FeishuCardEvent,
    FeishuCardReceipt,
)


async def claim_card_target(
    db: AsyncSession, *, prompt_id: UUID, organization_id: UUID, bot_id: UUID
) -> ChannelPrompt | None:
    """Recheck eligibility in SQL even if a previously loaded prompt is stale."""
    return await db.scalar(
        select(ChannelPrompt)
        .where(
            ChannelPrompt.id == prompt_id,
            ChannelPrompt.organization_id == organization_id,
            ChannelPrompt.bot_id == bot_id,
            ChannelPrompt.answered_at.is_(None),
        )
        .with_for_update()
    )


async def record_card(
    db: AsyncSession, *, prompt: ChannelPrompt, generation: UUID, message_id: str
) -> None:
    """Replace the previous receipt atomically, only after a confirmed send."""
    values = {
        "message_id": message_id,
        "authorization_generation": generation,
        "platform_chat_id": prompt.platform_chat_id,
    }
    await db.execute(
        insert(FeishuCardReceipt)
        .values(
            organization_id=prompt.organization_id,
            bot_id=prompt.bot_id,
            prompt_id=prompt.id,
            **values,
        )
        .on_conflict_do_update(index_elements=["prompt_id"], set_=values)
    )


async def current_card(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bot_id: UUID,
    generation: UUID,
    message_id: str,
    lock: bool = False,
) -> ChannelPrompt | None:
    """Recover the authoritative prompt and thread, never the button's proposed destination."""
    receipt = FeishuCardReceipt
    stmt = (
        select(ChannelPrompt)
        .join(receipt, receipt.prompt_id == ChannelPrompt.id)
        .where(
            receipt.organization_id == organization_id,
            receipt.bot_id == bot_id,
            receipt.authorization_generation == generation,
            receipt.message_id == message_id,
            receipt.platform_chat_id == ChannelPrompt.platform_chat_id,
            ChannelPrompt.answered_at.is_(None),
        )
    )
    if lock:
        stmt = stmt.with_for_update()
    return await db.scalar(stmt)


async def admit_card_event(db: AsyncSession, *, prompt: ChannelPrompt, event_id: str) -> bool:
    """The unique insert and the job must commit or roll back together."""
    return (
        await db.scalar(
            insert(FeishuCardEvent)
            .values(
                organization_id=prompt.organization_id,
                bot_id=prompt.bot_id,
                prompt_id=prompt.id,
                event_id=event_id,
            )
            .on_conflict_do_nothing()
            .returning(FeishuCardEvent.event_id)
        )
        is not None
    )


async def consume_card_event(db: AsyncSession, *, prompt: ChannelPrompt, event_id: str) -> bool:
    """Fence even a multi-select toggle, which deliberately leaves its prompt open."""
    event = FeishuCardEvent
    return (
        await db.scalar(
            update(event)
            .where(
                event.organization_id == prompt.organization_id,
                event.bot_id == prompt.bot_id,
                event.prompt_id == prompt.id,
                event.event_id == event_id,
                event.consumed.is_(False),
            )
            .values(consumed=True)
            .returning(event.event_id)
        )
        is not None
    )


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bot_id: UUID,
    run_id: UUID,
    platform_chat_id: str,
    kind: str,
    choices: list[str],
    approval_id: UUID | None = None,
    tool_call_id: str | None = None,
    question_index: int | None = None,
    multi_select: bool = False,
    allow_custom: bool = False,
    chat_type: str | None = None,
) -> ChannelPrompt:
    prompt = ChannelPrompt(
        organization_id=organization_id,
        bot_id=bot_id,
        run_id=run_id,
        platform_chat_id=platform_chat_id,
        kind=kind,
        choices=choices,
        approval_id=approval_id,
        tool_call_id=tool_call_id,
        question_index=question_index,
        multi_select=multi_select,
        allow_custom=allow_custom,
        chat_type=chat_type,
    )
    db.add(prompt)
    await db.flush()
    await db.refresh(prompt)
    return prompt


async def claim(db: AsyncSession, prompt_id: UUID, *, bot_id: UUID) -> ChannelPrompt | None:
    """The prompt a press names, held for the rest of the transaction.

    Scoped to the bot the press arrived on, so a press relayed through another
    bot - in another organization - finds nothing. Locked so a double tap is
    answered once: the second waits here and finds it answered.
    """
    result = await db.execute(
        select(ChannelPrompt)
        .where(ChannelPrompt.id == prompt_id, ChannelPrompt.bot_id == bot_id)
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def claim_typed(
    db: AsyncSession,
    *,
    bot_id: UUID,
    platform_chat_id: str,
    user_id: UUID,
    sent_before: datetime | None = None,
) -> ChannelPrompt | None:
    """The oldest question in this chat that this person may answer by typing.

    Only a question put to them - the run's own person - on a run still waiting
    for it, and held like a press's prompt so two quick messages answer it once.
    With `sent_before` (when the message was sent), a question created after it
    is never taken: the message was typed before the question existed.
    """
    offered_before = [] if sent_before is None else [ChannelPrompt.created_at <= sent_before]
    result = await db.execute(
        select(ChannelPrompt)
        .join(AgentRun, AgentRun.id == ChannelPrompt.run_id)
        .where(
            ChannelPrompt.bot_id == bot_id,
            ChannelPrompt.platform_chat_id == platform_chat_id,
            ChannelPrompt.kind == QUESTION,
            ChannelPrompt.allow_custom.is_(True),
            ChannelPrompt.answered_at.is_(None),
            AgentRun.user_id == user_id,
            # A publisher standing in for a stranger was never the one asked.
            AgentRun.initiated_by_publisher_fallback.is_(False),
            AgentRun.status == RunStatus.AWAITING_ANSWER.value,
            *offered_before,
        )
        .order_by(ChannelPrompt.created_at, ChannelPrompt.question_index)
        .limit(1)
        .with_for_update(of=ChannelPrompt)
    )
    return result.scalar_one_or_none()


async def answer(
    db: AsyncSession, *, prompt: ChannelPrompt, value: dict[str, Any]
) -> ChannelPrompt:
    prompt.answer = value
    prompt.answered_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(prompt)
    return prompt


SettledBy = Literal["decided", "answered", "continued", "stopped", "expired", "ended", "erased"]


async def settle_open(
    db: AsyncSession, *, run_id: UUID, by: SettledBy, approval_id: UUID | None = None
) -> int:
    """Close the approval and question buttons a run still has open in its chat.

    The run was decided, answered, stopped or ended somewhere else, so a press on
    these would find nothing to answer. They are marked answered, and a later press
    says so. `approval_id` limits it to one approval's row, for a decision that
    leaves the run's other calls pending. Next-step rows are never touched.

    Rows another transaction holds - a press in flight - are skipped rather than
    waited for: this runs ahead of the audit lock and must never queue behind a
    chat press. That press then finds the decision already made.
    """
    stmt = select(ChannelPrompt.id).where(
        ChannelPrompt.run_id == run_id,
        ChannelPrompt.answered_at.is_(None),
        ChannelPrompt.kind.in_((APPROVAL, QUESTION)),
    )
    if approval_id is not None:
        stmt = stmt.where(ChannelPrompt.approval_id == approval_id)
    ids = list((await db.execute(stmt.with_for_update(skip_locked=True))).scalars().all())
    if not ids:
        return 0
    await db.execute(
        update(ChannelPrompt)
        .where(ChannelPrompt.id.in_(ids))
        .values(answered_at=datetime.now(UTC), answer={"settled": by})
        .execution_options(synchronize_session="fetch")
    )
    await db.flush()
    return len(ids)


async def pick(db: AsyncSession, *, prompt: ChannelPrompt, selected: list[str]) -> ChannelPrompt:
    """Record a multi-select question's choices so far, leaving it unanswered."""
    prompt.answer = {"selected": selected}
    await db.flush()
    await db.refresh(prompt)
    return prompt


async def delete(db: AsyncSession, prompts: list[ChannelPrompt]) -> None:
    """Remove prompts that never reached the chat."""
    for prompt in prompts:
        await db.delete(prompt)
    await db.flush()


async def for_call(db: AsyncSession, *, run_id: UUID, tool_call_id: str) -> list[ChannelPrompt]:
    """Every question one `ask_user_question` call was offered as, in order."""
    result = await db.execute(
        select(ChannelPrompt)
        .where(ChannelPrompt.run_id == run_id, ChannelPrompt.tool_call_id == tool_call_id)
        .order_by(ChannelPrompt.question_index)
    )
    return list(result.scalars().all())


async def for_run(db: AsyncSession, *, run_id: UUID, bot_id: UUID) -> list[ChannelPrompt]:
    """Every approval and question this bot offered for the run, answered or not.

    Next steps are left out: they are not something the run waits on.
    """
    result = await db.execute(
        select(ChannelPrompt)
        .where(
            ChannelPrompt.run_id == run_id,
            ChannelPrompt.bot_id == bot_id,
            ChannelPrompt.kind != FOLLOW_UP,
        )
        .order_by(ChannelPrompt.created_at, ChannelPrompt.id)
    )
    return list(result.scalars().all())
