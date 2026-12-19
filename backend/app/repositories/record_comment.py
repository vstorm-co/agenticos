"""Comments on table records (#3900)."""

from typing import Any
from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.background_job import BackgroundJob
from app.db.models.record_comment import AnswerDecision, RecordComment, RecordCommentAnswer


async def list_for_record(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    skip: int,
    limit: int,
) -> list[RecordComment]:
    """A record's comments, oldest first."""
    query = (
        select(RecordComment)
        .where(
            RecordComment.organization_id == organization_id,
            RecordComment.table_id == table_id,
            RecordComment.record_id == record_id,
        )
        .order_by(RecordComment.created_at, RecordComment.id)
        .offset(skip)
        .limit(limit)
    )
    return list((await db.scalars(query)).all())


async def list_thread(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    thread_id: UUID,
    limit: int,
) -> list[RecordComment]:
    """A thread's newest `limit` comments - its first among them - oldest first."""
    query = (
        select(RecordComment)
        .where(
            RecordComment.organization_id == organization_id,
            RecordComment.table_id == table_id,
            RecordComment.record_id == record_id,
            or_(RecordComment.id == thread_id, RecordComment.parent_id == thread_id),
        )
        .order_by(RecordComment.created_at.desc(), RecordComment.id.desc())
        .limit(limit)
    )
    return list(reversed((await db.scalars(query)).all()))


async def get(
    db: AsyncSession, comment_id: UUID, *, organization_id: UUID, table_id: UUID, record_id: UUID
) -> RecordComment | None:
    return await db.scalar(
        select(RecordComment).where(
            RecordComment.id == comment_id,
            RecordComment.organization_id == organization_id,
            RecordComment.table_id == table_id,
            RecordComment.record_id == record_id,
        )
    )


async def add(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    parent_id: UUID | None,
    author_user_id: UUID | None,
    source: dict[str, Any],
    body: str,
    mentions: list[dict[str, str]],
) -> RecordComment:
    comment = RecordComment(
        organization_id=organization_id,
        table_id=table_id,
        record_id=record_id,
        parent_id=parent_id,
        author_user_id=author_user_id,
        source=source,
        body=body,
        mentions=mentions,
    )
    db.add(comment)
    await db.flush()
    await db.refresh(comment)
    return comment


async def edit(
    db: AsyncSession, comment: RecordComment, *, body: str, mentions: list[dict[str, str]]
) -> RecordComment:
    comment.body = body
    comment.mentions = mentions
    await db.flush()
    await db.refresh(comment)
    return comment


async def delete(db: AsyncSession, comment: RecordComment) -> None:
    await db.delete(comment)
    await db.flush()


async def waiting_asks(
    db: AsyncSession,
    *,
    organization_id: UUID,
    kind: str,
    user_id: UUID,
    api_key_id: UUID | None,
    table_id: UUID,
    record_id: UUID,
    limit: int,
) -> list[BackgroundJob]:
    """The runs `user_id` asked from this record's comments and has not decided on, newest first.

    `kind` is the run job's kind; its payload names the asker, the credential they
    asked with and the thread. The credential and table narrow the query before the
    limit, so asks the caller may not review cannot crowd out ones they can.
    """
    asked_with = BackgroundJob.payload["api_key_id"].astext
    credential = asked_with.is_(None) if api_key_id is None else asked_with == str(api_key_id)
    query = (
        select(BackgroundJob)
        .where(
            BackgroundJob.organization_id == organization_id,
            BackgroundJob.kind == kind,
            BackgroundJob.payload[("reply", "record_id")].astext == str(record_id),
            BackgroundJob.payload[("reply", "table_id")].astext == str(table_id),
            BackgroundJob.payload["user_id"].astext == str(user_id),
            credential,
            ~exists().where(RecordCommentAnswer.request_id == BackgroundJob.id),
        )
        .order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc())
        .limit(limit)
    )
    return list((await db.scalars(query)).all())


async def lock_ask(db: AsyncSession, request_id: UUID) -> BackgroundJob | None:
    """The run request, locked until the transaction ends, so one decision is made on it."""
    return await db.scalar(
        select(BackgroundJob).where(BackgroundJob.id == request_id).with_for_update()
    )


async def decision(db: AsyncSession, request_id: UUID) -> RecordCommentAnswer | None:
    return await db.get(RecordCommentAnswer, request_id)


async def decide(
    db: AsyncSession,
    *,
    request_id: UUID,
    organization_id: UUID,
    record_id: UUID,
    decision: AnswerDecision,
    comment_id: UUID | None = None,
) -> RecordCommentAnswer:
    row = RecordCommentAnswer(
        request_id=request_id,
        organization_id=organization_id,
        record_id=record_id,
        decision=decision,
        comment_id=comment_id,
    )
    db.add(row)
    await db.flush()
    return row
