"""What one resource did over a window, by week or by month, for its Housekeeping panel.

Every read is narrowed to one resource and one organization, and buckets in SQL by
Monday week or calendar month in the reader's own time zone, so the panel's weeks
line up with the summary's. A run counts as a use by `COUNTED_RUN`, the filter the
last-use copy applies, so the chart and the suggestion never disagree about what
was used.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Date,
    Executable,
    SQLColumnExpression,
    TextClause,
    Uuid,
    and_,
    cast,
    func,
    literal,
    not_,
    or_,
    select,
    text,
    type_coerce,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import Join, NamedFromClause

from app.db.models.agent import AgentVersion
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_session import ChannelSession
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.eval_suite import EvalSuiteResult
from app.db.models.housekeeping import HousekeepingReadDay
from app.db.models.ingestion_spend import IngestionSpend
from app.db.models.skill_usage import RunSkillUse
from app.db.models.skill_version import SkillVersion
from app.db.models.sync_log import SyncLog
from app.db.models.workflow import WorkflowVersion
from app.db.models.workflow_run import (
    WorkflowRetainedSpend,
    WorkflowRun,
    WorkflowRunMode,
    WorkflowRunStatus,
)
from app.repositories.resource_last_use import COUNTED_RUN

type Grain = Literal["week", "month"]


@dataclass(frozen=True)
class Bucket:
    """One week or month of a resource's activity.

    Attributes:
        count: What the series counts: runs, fires, syncs, uses, messages or calls.
        flagged: Of those, the ones a second measure picks out - an agent's runs on
            the model its suggestion is about, a workflow's failed runs.
        cost: What the bucket's runs spent, where the count's own rows carry it.
    """

    count: int = 0
    flagged: int = 0
    cost: Decimal = Decimal(0)


type Buckets = dict[date, Bucket]


def _bucket(
    column: SQLColumnExpression[datetime], *, grain: Grain, zone: str
) -> ColumnElement[date]:
    return cast(func.date_trunc(grain, func.timezone(zone, column)), Date)


def _counted() -> TextClause:
    """`COUNTED_RUN`, which reads `agent_runs` under the alias `r`."""
    return text(COUNTED_RUN)


def _runs() -> NamedFromClause:
    return AgentRun.__table__.alias("r")


def _billed(r: NamedFromClause) -> ColumnElement[bool]:
    """A run whose cost is the resource's: every run but an eval nobody asked Improve for."""
    return not_(and_(r.c.surface == RunSurface.EVAL.value, r.c.improvement_run_id.is_(None)))


async def _buckets(db: AsyncSession, statement: Executable) -> Buckets:
    rows = await db.execute(statement)
    return {
        day: Bucket(count=count or 0, flagged=flagged or 0, cost=Decimal(cost or 0))
        for day, count, flagged, cost in rows.all()
    }


async def agent_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
    model_label: str | None,
) -> Buckets:
    """An agent's counted runs per bucket, those on `model_label`, and what its runs cost.

    The cost is the Usage card's: every run of the agent but an eval run, so a
    Builder test spends, as it does on the bill.
    """
    r = _runs()
    bucket = _bucket(r.c.started_at, grain=grain, zone=zone)
    on_model = (
        func.count().filter(and_(_counted(), r.c.model_label == model_label))
        if model_label is not None
        else literal(0)
    )
    return await _buckets(
        db,
        select(
            bucket,
            func.count().filter(_counted()),
            on_model,
            func.sum(r.c.cost_usd).filter(_billed(r)),
        )
        .where(
            r.c.organization_id == organization_id,
            r.c.agent_id == agent_id,
            r.c.started_at >= since,
        )
        .group_by(bucket),
    )


async def routine_fires(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: Literal["routine", "watch"],
    resource_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """A routine's or watch's own runs per bucket, and what all its runs cost."""
    r = _runs()
    bucket = _bucket(r.c.started_at, grain=grain, zone=zone)
    origin = (
        r.c.trigger_id == resource_id
        if resource_type == "routine"
        else and_(r.c.routine_kind == "watch", r.c.routine_origin_id == resource_id)
    )
    return await _buckets(
        db,
        select(
            bucket,
            func.count().filter(r.c.parent_run_id.is_(None)),
            literal(0),
            func.sum(r.c.cost_usd),
        )
        .where(r.c.organization_id == organization_id, origin, r.c.started_at >= since)
        .group_by(bucket),
    )


async def profile_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    model_label: str,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """The counted runs made under a model profile's label, and what its top-level runs cost.

    A run stores the label it ran under, so a renamed profile's older runs are not its.
    """
    r = _runs()
    bucket = _bucket(r.c.started_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(
            bucket,
            func.count().filter(_counted()),
            literal(0),
            func.sum(r.c.cost_usd).filter(r.c.parent_run_id.is_(None)),
        )
        .where(
            r.c.organization_id == organization_id,
            r.c.model_label == model_label,
            r.c.started_at >= since,
        )
        .group_by(bucket),
    )


async def workflow_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    workflow_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """A workflow's runs per bucket, those of them that failed, and what they spent.

    A run retention removed still spends from its retained accounting, which keeps
    neither its mode nor a run that cost nothing, so it no longer counts: the runs
    and the failed ones cover runs still on record. An editor's test run spends but
    is not a run of the workflow, as `workflow_activity` counts it.
    """
    counted = WorkflowRun.mode != WorkflowRunMode.TEST.value
    live = select(
        _bucket(WorkflowRun.created_at, grain=grain, zone=zone).label("bucket"),
        counted.label("counted"),
        and_(counted, WorkflowRun.status == WorkflowRunStatus.FAILED.value).label("failed"),
        (WorkflowRun.spent_cost + WorkflowRun.child_cost).label("cost"),
    ).where(
        WorkflowRun.organization_id == organization_id,
        WorkflowRun.workflow_id == workflow_id,
        WorkflowRun.created_at >= since,
    )
    retained = select(
        _bucket(WorkflowRetainedSpend.admitted_at, grain=grain, zone=zone).label("bucket"),
        literal(False).label("counted"),
        literal(False).label("failed"),
        WorkflowRetainedSpend.cost_usd.label("cost"),
    ).where(
        WorkflowRetainedSpend.organization_id == organization_id,
        WorkflowRetainedSpend.workflow_id == workflow_id,
        WorkflowRetainedSpend.admitted_at >= since,
    )
    both = union_all(live, retained).subquery()
    return await _buckets(
        db,
        select(
            both.c.bucket,
            func.count().filter(both.c.counted),
            func.count().filter(both.c.failed),
            func.sum(both.c.cost),
        ).group_by(both.c.bucket),
    )


async def read_days(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    since: date,
    grain: Grain,
) -> Buckets:
    """The days a routine's or watch's output was read, or a knowledge base searched, per bucket.

    Read days are UTC dates, recorded once a day, so they bucket as they are.
    """
    bucket = cast(func.date_trunc(grain, HousekeepingReadDay.day), Date)
    return await _buckets(
        db,
        select(bucket, func.count(), literal(0), literal(0))
        .where(
            HousekeepingReadDay.organization_id == organization_id,
            HousekeepingReadDay.resource_type == resource_type,
            HousekeepingReadDay.resource_id == resource_id,
            HousekeepingReadDay.day >= since,
        )
        .group_by(bucket),
    )


async def syncs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    knowledge_base_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """The syncs a knowledge base started, by hand or on schedule, per bucket."""
    bucket = _bucket(SyncLog.started_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(bucket, func.count(), literal(0), literal(0))
        .where(
            SyncLog.organization_id == organization_id,
            SyncLog.knowledge_base_id == knowledge_base_id,
            SyncLog.started_at >= since,
        )
        .group_by(bucket),
    )


async def sync_spend(
    db: AsyncSession,
    *,
    organization_id: UUID,
    knowledge_base_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """Embedding spend linked to a knowledge base's syncs, per bucket, as `sync_spend_since`."""
    bucket = _bucket(IngestionSpend.created_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(bucket, literal(0), literal(0), func.sum(IngestionSpend.cost_usd))
        .join(SyncLog, SyncLog.id == IngestionSpend.sync_log_id)
        .where(
            IngestionSpend.organization_id == organization_id,
            SyncLog.knowledge_base_id == knowledge_base_id,
            IngestionSpend.created_at >= since,
        )
        .group_by(bucket),
    )


def _skill_uses(organization_id: UUID, skill_id: UUID, since: datetime) -> ColumnElement[bool]:
    return and_(
        RunSkillUse.organization_id == organization_id,
        RunSkillUse.skill_id == skill_id,
        RunSkillUse.created_at >= since,
        or_(RunSkillUse.loaded, RunSkillUse.resource_reads > 0),
        _counted(),
    )


async def skill_uses(
    db: AsyncSession,
    *,
    organization_id: UUID,
    skill_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """The counted runs that loaded a skill or read one of its files, per bucket."""
    r = _runs()
    bucket = _bucket(RunSkillUse.created_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(bucket, func.count(), literal(0), literal(0))
        .join(r, r.c.id == RunSkillUse.run_id)
        .where(_skill_uses(organization_id, skill_id, since))
        .group_by(bucket),
    )


async def fork_last_used(
    db: AsyncSession, *, organization_id: UUID, fork_id: UUID
) -> datetime | None:
    """When a counted run last loaded one of a fork's own versions or read its files."""
    r = _runs()
    return await db.scalar(
        select(func.max(RunSkillUse.created_at))
        .join(SkillVersion, SkillVersion.id == RunSkillUse.skill_version_id)
        .join(r, r.c.id == RunSkillUse.run_id)
        .where(
            SkillVersion.organization_id == organization_id,
            SkillVersion.fork_id == fork_id,
            RunSkillUse.organization_id == organization_id,
            or_(RunSkillUse.loaded, RunSkillUse.resource_reads > 0),
            _counted(),
        )
    )


async def skill_agents(
    db: AsyncSession, *, organization_id: UUID, skill_id: UUID, since: datetime
) -> int:
    """How many agents used a skill since `since`."""
    r = _runs()
    count = await db.scalar(
        select(func.count(func.distinct(RunSkillUse.agent_id)))
        .join(r, r.c.id == RunSkillUse.run_id)
        .where(_skill_uses(organization_id, skill_id, since))
    )
    return count or 0


def _bot_messages(organization_id: UUID, bot_id: UUID, since: datetime) -> ColumnElement[bool]:
    return and_(
        ChannelBot.organization_id == organization_id,
        ChannelSession.bot_id == bot_id,
        Message.role == "user",
        Message.created_at >= since,
    )


async def bot_messages(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bot_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """The messages people sent a bot, per bucket."""
    bucket = _bucket(Message.created_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(bucket, func.count(), literal(0), literal(0))
        .join(ChannelSession, ChannelSession.conversation_id == Message.conversation_id)
        .join(ChannelBot, ChannelBot.id == ChannelSession.bot_id)
        .where(_bot_messages(organization_id, bot_id, since))
        .group_by(bucket),
    )


async def bot_people(
    db: AsyncSession, *, organization_id: UUID, bot_id: UUID, since: datetime
) -> int:
    """How many people wrote to a bot since `since`."""
    count = await db.scalar(
        select(func.count(func.distinct(Message.channel_identity_id)))
        .join(ChannelSession, ChannelSession.conversation_id == Message.conversation_id)
        .join(ChannelBot, ChannelBot.id == ChannelSession.bot_id)
        .where(_bot_messages(organization_id, bot_id, since))
    )
    return count or 0


async def bot_spend(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bot_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """What the top-level runs answering a bot's chats spent, per bucket; each run once."""
    r = _runs()
    answered = (
        select(Message.run_id)
        .join(ChannelSession, ChannelSession.conversation_id == Message.conversation_id)
        .where(ChannelSession.bot_id == bot_id, Message.run_id.is_not(None))
    )
    bucket = _bucket(r.c.started_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(bucket, literal(0), literal(0), func.sum(r.c.cost_usd))
        .where(
            r.c.organization_id == organization_id,
            r.c.id.in_(answered),
            r.c.parent_run_id.is_(None),
            r.c.started_at >= since,
        )
        .group_by(bucket),
    )


def _mcp_calls(r: NamedFromClause) -> Join:
    return (
        ToolCall.__table__.join(Message.__table__, Message.id == ToolCall.message_id)
        .join(Conversation.__table__, Conversation.id == Message.conversation_id)
        .join(r, r.c.id == Message.run_id)
    )


def _mcp_calls_in(
    organization_id: UUID, connection_id: UUID, since: datetime
) -> ColumnElement[bool]:
    return and_(
        ToolCall.mcp_connection_id == connection_id,
        ToolCall.started_at >= since,
        Conversation.organization_id == organization_id,
        _counted(),
    )


async def mcp_calls(
    db: AsyncSession,
    *,
    organization_id: UUID,
    connection_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> Buckets:
    """The tool calls a connection served in this organization's counted runs, per bucket.

    A person's own connection is used wherever they work; only the calls made here count.
    """
    bucket = _bucket(ToolCall.started_at, grain=grain, zone=zone)
    return await _buckets(
        db,
        select(bucket, func.count(), literal(0), literal(0))
        .select_from(_mcp_calls(_runs()))
        .where(_mcp_calls_in(organization_id, connection_id, since))
        .group_by(bucket),
    )


async def mcp_callers(
    db: AsyncSession, *, organization_id: UUID, connection_id: UUID, since: datetime
) -> int:
    """How many agents called a connection in this organization since `since`."""
    r = _runs()
    count = await db.scalar(
        select(func.count(func.distinct(r.c.agent_id)))
        .select_from(_mcp_calls(r))
        .where(_mcp_calls_in(organization_id, connection_id, since))
    )
    return count or 0


async def suite_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    suite_id: UUID,
    since: datetime,
    grain: Grain,
    zone: str,
) -> dict[date, list[UUID]]:
    """The eval runs a suite started, by bucket; their cost is `eval_runs_cost`'s to add."""
    bucket = _bucket(EvalSuiteResult.created_at, grain=grain, zone=zone)
    rows = await db.execute(
        select(bucket, func.array_agg(type_coerce(EvalSuiteResult.eval_run_id, Uuid())))
        .where(
            EvalSuiteResult.organization_id == organization_id,
            EvalSuiteResult.suite_id == suite_id,
            EvalSuiteResult.eval_run_id.is_not(None),
            EvalSuiteResult.created_at >= since,
        )
        .group_by(bucket)
    )
    return {day: list(run_ids) for day, run_ids in rows.all()}


async def published_models(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> list[tuple[datetime, str | None]]:
    """Each version an agent published, oldest first: when, and the model profile it named."""
    rows = await db.execute(
        select(AgentVersion.created_at, AgentVersion.spec["model_profile_id"].astext)
        .where(
            AgentVersion.organization_id == organization_id,
            AgentVersion.agent_id == agent_id,
        )
        .order_by(AgentVersion.created_at, AgentVersion.id)
    )
    return [(at, profile) for at, profile in rows.all()]


async def first_published(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: Literal["agent", "workflow"],
    resource_id: UUID,
) -> datetime | None:
    """When an agent's or a workflow's first version was published; None if never."""
    if resource_type == "agent":
        statement = select(func.min(AgentVersion.created_at)).where(
            AgentVersion.organization_id == organization_id,
            AgentVersion.agent_id == resource_id,
        )
    else:
        statement = select(func.min(WorkflowVersion.created_at)).where(
            WorkflowVersion.organization_id == organization_id,
            WorkflowVersion.workflow_id == resource_id,
        )
    return await db.scalar(statement)
