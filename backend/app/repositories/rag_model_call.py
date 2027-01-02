"""Tenant and collection scoping for the Activity feed and its detail view."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, delete, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer, with_expression

from app.db.models.agent_run import AgentRun, RunOrder
from app.db.models.rag_document import RAGDocument
from app.db.models.rag_model_call import RagModelCall, RagOperation
from app.repositories.agent_run import RunFilters, feed_runs, run_order_key, runs_by_id


async def insert(db: AsyncSession, calls: list[RagModelCall]) -> None:
    db.add_all(calls)
    await db.flush()


def visible_calls(
    organization_id: UUID, bases: list[UUID], own_run_user_id: UUID | None
) -> Select[RagModelCall]:
    # Resolve a document's actual base. A collection name can be shared by unrelated bases.
    query = (
        select(RagModelCall)
        .outerjoin(RAGDocument, RAGDocument.id == RagModelCall.document_id)
        .options(with_expression(RagModelCall.document_name, RAGDocument.filename))
        .where(
            RagModelCall.organization_id == organization_id,
            or_(RagModelCall.document_id.is_(None), RAGDocument.knowledge_base_id.in_(bases)),
            or_(
                RagModelCall.knowledge_base_id.is_(None), RagModelCall.knowledge_base_id.in_(bases)
            ),
        )
    )

    if own_run_user_id is not None:
        owned = select(AgentRun.id).where(
            AgentRun.organization_id == organization_id, AgentRun.user_id == own_run_user_id
        )
        query = query.where(
            or_(RagModelCall.operation != "context_summary", RagModelCall.run_id.in_(owned))
        )
    return query


def _in_window(
    query: Select[RagModelCall],
    since: datetime | None,
    until: datetime | None,
    operation: RagOperation | None,
) -> Select[RagModelCall]:
    if since is not None:
        query = query.where(RagModelCall.started_at >= since)
    if until is not None:
        query = query.where(RagModelCall.started_at <= until)
    if operation is not None:
        query = query.where(RagModelCall.operation == operation)
    return query


def _call_order_key(order_by: RunOrder) -> ColumnElement[Any]:
    """What a call sorts by beside runs, null where its provider reported nothing."""
    if order_by is RunOrder.DURATION:
        return RagModelCall.duration_ms.expression
    if order_by is RunOrder.COST:
        return RagModelCall.cost_usd.expression
    if order_by is RunOrder.TOKENS:
        return case(
            (
                or_(
                    RagModelCall.input_tokens.is_not(None), RagModelCall.output_tokens.is_not(None)
                ),
                func.coalesce(RagModelCall.input_tokens, 0)
                + func.coalesce(RagModelCall.output_tokens, 0),
            ),
        )
    return RagModelCall.started_at.expression


async def feed_page(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bases: list[UUID],
    own_run_user_id: UUID | None,
    since: datetime | None,
    until: datetime | None,
    operation: RagOperation | None,
    include_background: bool,
    order_by: RunOrder,
    descending: bool,
    skip: int,
    limit: int,
) -> tuple[list[AgentRun | RagModelCall], int]:
    """One page of agent runs and model calls in a single order, and how many there are.

    Each half is cut to `skip + limit` rows before they are merged, so a page reads
    its own index rather than the whole window. An operation names calls alone.
    """
    halves = [
        (
            literal("call"),
            RagModelCall.id,
            _call_order_key(order_by),
            _in_window(
                visible_calls(organization_id, bases, own_run_user_id), since, until, operation
            ).with_only_columns(RagModelCall.id, maintain_column_froms=True),
        )
    ]
    if operation is None:
        runs = feed_runs(
            organization_id,
            RunFilters(
                started_from=since,
                started_to=until,
                one_row_per_call=True,
                include_background=include_background,
            ),
        )
        halves.append((literal("run"), AgentRun.id, run_order_key(order_by), runs))

    total = 0
    parts = []
    for kind, row_id, key, query in halves:
        total += (
            await db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True)) or 0
        )
        ordering = key.desc() if descending else key.asc()
        parts.append(
            query.with_only_columns(
                kind.label("kind"),
                row_id.label("id"),
                key.label("sort_key"),
                maintain_column_froms=True,
            )
            .order_by(ordering.nullslast(), row_id)
            .limit(skip + limit)
            .subquery()
        )
    merged = union_all(*(select(part) for part in parts)).subquery()
    merged_order = merged.c.sort_key.desc() if descending else merged.c.sort_key.asc()
    page = (
        await db.execute(
            select(merged.c.kind, merged.c.id)
            .order_by(merged_order.nullslast(), merged.c.id)
            .offset(skip)
            .limit(limit)
        )
    ).all()

    found_runs = await runs_by_id(
        db,
        organization_id=organization_id,
        run_ids=[row.id for row in page if row.kind == "run"],
    )
    found_calls = await _calls_by_id(
        db,
        visible_calls(organization_id, bases, own_run_user_id),
        [row.id for row in page if row.kind == "call"],
    )
    rows = [
        found_runs.get(row.id) if row.kind == "run" else found_calls.get(row.id) for row in page
    ]
    return [row for row in rows if row is not None], total


async def _calls_by_id(
    db: AsyncSession, visible: Select[RagModelCall], call_ids: list[UUID]
) -> dict[UUID, RagModelCall]:
    if not call_ids:
        return {}
    rows = await db.scalars(visible.where(RagModelCall.id.in_(call_ids)))
    return {call.id: call for call in rows}


async def list_calls(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bases: list[UUID],
    own_run_user_id: UUID | None,
    since: datetime | None,
    until: datetime | None,
    operation: RagOperation | None,
    skip: int,
    limit: int,
) -> tuple[list[RagModelCall], int]:
    query = _in_window(
        visible_calls(organization_id, bases, own_run_user_id), since, until, operation
    )
    total = await db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
    page = (
        query.order_by(RagModelCall.started_at.desc(), RagModelCall.id.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(await db.scalars(page)), total or 0


async def get_call(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bases: list[UUID],
    own_run_user_id: UUID | None,
    call_id: UUID,
) -> RagModelCall | None:
    query = visible_calls(organization_id, bases, own_run_user_id).where(RagModelCall.id == call_id)
    return await db.scalar(query.options(undefer(RagModelCall.payload)))


async def delete_expired(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime, limit: int
) -> int:
    batch = (
        select(RagModelCall.id)
        .where(RagModelCall.organization_id == organization_id, RagModelCall.started_at < cutoff)
        .limit(limit)
    )
    deleted = await db.scalars(
        delete(RagModelCall).where(RagModelCall.id.in_(batch)).returning(RagModelCall.id)
    )
    return len(deleted.all())
