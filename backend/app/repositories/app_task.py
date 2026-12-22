"""App tasks, their files and their history (#3712)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, cast, exists, false, func, or_, select, update
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.app_task import (
    TASK_STATUS_OF_AGENT_RUN,
    TASK_STATUS_OF_RUN,
    AppTask,
    AppTaskEvent,
    AppTaskEventKind,
    AppTaskFile,
    AppTaskFileRole,
    AppTaskStatus,
)
from app.db.models.artifact import Artifact
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation import Message, ToolCall
from app.db.models.workflow import Workflow
from app.db.models.workflow_run import WorkflowRun


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    artifact_id: UUID,
    project_id: UUID | None,
    folder: str | None,
    created_by_user_id: UUID | None,
    title: str,
    task_id: UUID | None = None,
    filing: dict[str, str | bool | None] | None = None,
) -> AppTask:
    row = AppTask(
        id=task_id,
        filing=filing,
        organization_id=organization_id,
        artifact_id=artifact_id,
        project_id=project_id,
        folder=folder,
        created_by_user_id=created_by_user_id,
        title=title,
        status=AppTaskStatus.DRAFT.value,
        revision=1,
        state={},
        state_version=0,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def reserved_folders(
    db: AsyncSession, *, project_id: UUID, organization_id: UUID
) -> set[str]:
    """Read reservations while holding the Project lock, even before the first file is saved."""
    rows = await db.scalars(
        select(AppTask.folder).where(
            AppTask.organization_id == organization_id,
            AppTask.project_id == project_id,
            AppTask.filing["reserved"].as_boolean().is_(True),
        )
    )
    return {folder for folder in rows if folder is not None}


async def get(
    db: AsyncSession, task_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> AppTask | None:
    """One task, in one organization - never a lookup by id alone."""
    query = select(AppTask).where(AppTask.id == task_id, AppTask.organization_id == organization_id)
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def list_visible(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    project_ids: Sequence[UUID],
    artifact_id: UUID | None = None,
    project_id: UUID | None = None,
    statuses: Sequence[str] = (),
    workflow_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    q: str | None = None,
    skip: int = 0,
    limit: int = 50,
    include_personal: bool = True,
) -> tuple[list[AppTask], int]:
    """Tasks a reader sees: their own personal ones (when allowed), and those of `project_ids`.

    Narrowed to one App, one Project, some statuses, the tasks with a run of one
    workflow, a window of last activity, or titles containing `q`. Most recently
    active first. `include_personal` is false for a key without `artifacts:view`
    (F-961).
    """
    own_personal = (
        and_(AppTask.project_id.is_(None), AppTask.created_by_user_id == user_id)
        if include_personal
        else false()
    )
    query = select(AppTask).where(
        AppTask.organization_id == organization_id,
        or_(own_personal, AppTask.project_id.in_(list(project_ids))),
    )
    if artifact_id is not None:
        query = query.where(AppTask.artifact_id == artifact_id)
    if project_id is not None:
        query = query.where(AppTask.project_id == project_id)
    if statuses:
        # As the task reads now, not as last stored: a run moves on without its task.
        query = query.where(_current_status().in_(list(statuses)))
    if workflow_id is not None:
        query = query.where(
            select(AppTaskEvent.id)
            .where(
                AppTaskEvent.task_id == AppTask.id,
                AppTaskEvent.details["workflow_id"].astext == str(workflow_id),
            )
            .exists()
        )
    if since is not None:
        query = query.where(AppTask.last_activity_at >= since)
    if until is not None:
        query = query.where(AppTask.last_activity_at < until)
    if q:
        query = query.where(AppTask.title.icontains(q, autoescape=True))
    total = int((await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one())
    rows = await db.execute(
        query.order_by(AppTask.last_activity_at.desc(), AppTask.id).offset(skip).limit(limit)
    )
    return list(rows.scalars().all()), total


async def touch(db: AsyncSession, task: AppTask, *, now: datetime, **changes: Any) -> AppTask:
    for key, value in changes.items():
        setattr(task, key, value)
    task.last_activity_at = now
    await db.flush()
    await db.refresh(task)
    return task


async def add_file(db: AsyncSession, **values: Any) -> AppTaskFile:
    # The clock, not the transaction's `now()`: several files of one delivery keep their order.
    row = AppTaskFile(created_at=datetime.now(UTC), **values)
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def get_file(db: AsyncSession, file_id: UUID, *, task_id: UUID) -> AppTaskFile | None:
    result = await db.execute(
        select(AppTaskFile).where(AppTaskFile.id == file_id, AppTaskFile.task_id == task_id)
    )
    return result.scalar_one_or_none()


async def sibling(db: AsyncSession, of: AppTaskFile, *, name: str) -> AppTaskFile | None:
    """Resolve a relative reference within the same result or input revision."""
    if of.role == AppTaskFileRole.DELIVERABLE.value:
        group = AppTaskFile.origin_run_id == of.origin_run_id
    else:
        group = and_(
            AppTaskFile.revision <= of.revision,
            or_(AppTaskFile.superseded_in.is_(None), AppTaskFile.superseded_in > of.revision),
        )
    result = await db.execute(
        select(AppTaskFile)
        .where(
            AppTaskFile.task_id == of.task_id,
            AppTaskFile.role == of.role,
            AppTaskFile.filename == name,
            AppTaskFile.storage_path.is_not(None),
            group,
        )
        .order_by(AppTaskFile.revision.desc(), AppTaskFile.created_at.desc(), AppTaskFile.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def files(db: AsyncSession, task_id: UUID) -> list[AppTaskFile]:
    result = await db.execute(
        select(AppTaskFile)
        .where(AppTaskFile.task_id == task_id)
        .order_by(AppTaskFile.created_at, AppTaskFile.id)
    )
    return list(result.scalars().all())


async def active_inputs(db: AsyncSession, task_id: UUID) -> list[AppTaskFile]:
    """The inputs of the task's current revision."""
    result = await db.execute(
        select(AppTaskFile)
        .where(
            AppTaskFile.task_id == task_id,
            AppTaskFile.role == AppTaskFileRole.INPUT.value,
            AppTaskFile.superseded_in.is_(None),
        )
        .order_by(AppTaskFile.created_at, AppTaskFile.id)
    )
    return list(result.scalars().all())


async def delete_file(db: AsyncSession, row: AppTaskFile) -> None:
    await db.delete(row)
    await db.flush()


async def counts(db: AsyncSession, task_ids: Sequence[UUID]) -> dict[UUID, tuple[int, int]]:
    """Each task's (runs started, files delivered)."""
    if not task_ids:
        return {}
    submitted = await db.execute(
        select(AppTaskEvent.task_id, func.count())
        .where(
            AppTaskEvent.task_id.in_(list(task_ids)),
            AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value,
        )
        .group_by(AppTaskEvent.task_id)
    )
    delivered = await db.execute(
        select(AppTaskFile.task_id, func.count())
        .where(
            AppTaskFile.task_id.in_(list(task_ids)),
            AppTaskFile.role == AppTaskFileRole.DELIVERABLE.value,
        )
        .group_by(AppTaskFile.task_id)
    )
    runs = {task_id: int(count) for task_id, count in submitted.all()}
    files_by_task = {task_id: int(count) for task_id, count in delivered.all()}
    return {task_id: (runs.get(task_id, 0), files_by_task.get(task_id, 0)) for task_id in task_ids}


async def add_event(db: AsyncSession, **values: Any) -> AppTaskEvent:
    row = AppTaskEvent(created_at=datetime.now(UTC), **values)
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def events(db: AsyncSession, task_id: UUID) -> list[AppTaskEvent]:
    """The task's history in order, excluding receipts for duplicate submissions."""
    result = await db.execute(
        select(AppTaskEvent)
        .where(
            AppTaskEvent.task_id == task_id,
            AppTaskEvent.kind != AppTaskEventKind.SUBMISSION_RECEIPT.value,
        )
        .order_by(AppTaskEvent.created_at, AppTaskEvent.id)
    )
    return list(result.scalars().all())


async def submission(db: AsyncSession, task_id: UUID, key: str) -> AppTaskEvent | None:
    """The original submission or a receipt binding `key` to the same run."""
    result = await db.execute(
        select(AppTaskEvent).where(
            AppTaskEvent.task_id == task_id, AppTaskEvent.idempotency_key == key
        )
    )
    return result.scalar_one_or_none()


async def submission_for_run(
    db: AsyncSession, *, organization_id: UUID, task_id: UUID, run_id: UUID
) -> AppTaskEvent | None:
    return await db.scalar(
        select(AppTaskEvent).where(
            AppTaskEvent.organization_id == organization_id,
            AppTaskEvent.task_id == task_id,
            AppTaskEvent.workflow_run_id == run_id,
            AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value,
        )
    )


async def submitted_revisions(db: AsyncSession, task_id: UUID) -> set[int]:
    result = await db.execute(
        select(AppTaskEvent.revision)
        .where(
            AppTaskEvent.task_id == task_id, AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value
        )
        .distinct()
    )
    return set(result.scalars().all())


def _submitted_at() -> ColumnElement[datetime]:
    """When the task submitted a run, which the clock stamps; a run's own `created_at`
    is its transaction's start and ties within one. Runs without a submission fall back to it."""
    submitted = (
        select(func.min(AppTaskEvent.created_at))
        .where(
            AppTaskEvent.workflow_run_id == WorkflowRun.id,
            AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value,
        )
        .scalar_subquery()
    )
    return func.coalesce(submitted, WorkflowRun.created_at)


def _agent_ran_last() -> ColumnElement[bool]:
    """Whether a task's latest submission started an agent run (#3898): the task then
    keeps the status that run gave it rather than its workflow runs'."""
    latest = (
        select(AppTaskEvent.details.has_key("agent_id"))
        .where(
            AppTaskEvent.task_id == AppTask.id,
            AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value,
        )
        .order_by(AppTaskEvent.created_at.desc(), AppTaskEvent.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return func.coalesce(latest, False)


async def latest_submission_id(db: AsyncSession, task_id: UUID) -> str | None:
    """The `submission_id` the task's latest submission recorded; an agent action's
    has one (#3898), a workflow's none."""
    result = await db.execute(
        select(AppTaskEvent.details["submission_id"].astext)
        .where(
            AppTaskEvent.task_id == task_id,
            AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value,
        )
        .order_by(AppTaskEvent.created_at.desc(), AppTaskEvent.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _agent_status() -> ColumnElement[str]:
    """The status of a task whose latest submission is an agent's: its latest run in
    the task's conversation started since then, wherever it was answered or resumed.

    The stored one until that run exists: `queued` while the worker has not started it,
    or the failure of a request that never got one.

    "Since then" is since the worker took the submission's request. A conversation runs
    one request at a time, so an earlier action's run - created after this submission
    when both were queued together - is always older than that (Codex on #3991). Once
    the request's job has been pruned, the submission's own time is all there is.
    """

    def latest(column: Any) -> Any:
        return (
            select(column)
            .where(
                AppTaskEvent.task_id == AppTask.id,
                AppTaskEvent.kind == AppTaskEventKind.SUBMITTED.value,
            )
            .order_by(AppTaskEvent.created_at.desc(), AppTaskEvent.id.desc())
            .limit(1)
            .correlate(AppTask)
            .scalar_subquery()
        )

    request_id = cast(latest(AppTaskEvent.details["run_request_id"].astext), PG_UUID)
    since = case(
        (
            exists().where(BackgroundJob.id == request_id),
            select(BackgroundJob.started_at)
            .where(BackgroundJob.id == request_id)
            .scalar_subquery(),
        ),
        else_=latest(AppTaskEvent.created_at),
    )
    run = (
        select(AgentRun.status)
        .where(
            AgentRun.conversation_id == AppTask.conversation_id,
            AgentRun.created_at >= since,
            # A delegate is recorded in its parent's conversation, later than the
            # parent, and a follow-up is not the task's answer (Codex on #3991).
            AgentRun.parent_run_id.is_(None),
            AgentRun.surface != RunSurface.FOLLOW_UPS.value,
        )
        .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return case(
        *((run == status, task.value) for status, task in TASK_STATUS_OF_AGENT_RUN.items()),
        (run.is_(None), AppTask.status),
        else_=AppTaskStatus.FAILED.value,
    )


async def agent_statuses(db: AsyncSession, task_ids: Sequence[UUID]) -> dict[UUID, str]:
    """The current status of those of `task_ids` whose latest submission started an
    agent run, by task; the others are left out."""
    if not task_ids:
        return {}
    result = await db.execute(
        select(AppTask.id, _agent_status()).where(AppTask.id.in_(list(task_ids)), _agent_ran_last())
    )
    return dict(result.tuples().all())


def _current_status() -> ColumnElement[str]:
    """A task's status as its latest kept run says, as `AppTaskService` reads it; the
    stored one while it has none. An agent's run when the latest submission was one."""
    latest = (
        select(WorkflowRun.status)
        .where(WorkflowRun.app_task_id == AppTask.id)
        .order_by(_submitted_at().desc(), WorkflowRun.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return case(
        (_agent_ran_last(), _agent_status()),
        *((latest == run, task.value) for run, task in TASK_STATUS_OF_RUN.items()),
        (latest.is_(None), AppTask.status),
        else_=AppTaskStatus.RUNNING.value,
    )


async def runs(db: AsyncSession, task_id: UUID, *, organization_id: UUID) -> list[WorkflowRun]:
    """The task's own runs whose history is still kept, oldest first; not the runs they called.

    Ordered by when the task submitted each one (`_submitted_at`).
    """
    result = await db.execute(
        select(WorkflowRun)
        .where(
            WorkflowRun.app_task_id == task_id,
            WorkflowRun.organization_id == organization_id,
        )
        .order_by(_submitted_at(), WorkflowRun.id)
    )
    return list(result.scalars().all())


async def deliverables_of_run(db: AsyncSession, run_id: UUID) -> list[AppTaskFile]:
    result = await db.execute(
        select(AppTaskFile)
        .where(
            AppTaskFile.workflow_run_id == run_id,
            AppTaskFile.role == AppTaskFileRole.DELIVERABLE.value,
        )
        .order_by(AppTaskFile.created_at, AppTaskFile.id)
    )
    return list(result.scalars().all())


async def idle_with_scratch(db: AsyncSession, *, before: datetime, limit: int) -> list[AppTask]:
    """Tasks idle since `before` whose private input copies are still kept."""
    result = await db.execute(
        select(AppTask)
        .where(AppTask.last_activity_at < before, AppTask.scratch_expired_at.is_(None))
        .order_by(AppTask.last_activity_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(result.scalars().all())


async def forget_storage(db: AsyncSession, file_ids: Sequence[UUID]) -> None:
    """Record that these inputs' private copies are gone."""
    if file_ids:
        await db.execute(
            update(AppTaskFile).where(AppTaskFile.id.in_(list(file_ids))).values(storage_path=None)
        )


async def storage_paths(db: AsyncSession, task_ids: Sequence[UUID]) -> list[str]:
    """Every stored object the tasks keep, for removing them with the tasks."""
    if not task_ids:
        return []
    result = await db.execute(
        select(AppTaskFile.storage_path).where(
            AppTaskFile.task_id.in_(list(task_ids)), AppTaskFile.storage_path.is_not(None)
        )
    )
    return [path for path in result.scalars().all() if path is not None]


async def task_ids_of(
    db: AsyncSession, *, project_id: UUID | None = None, artifact_id: UUID | None = None
) -> list[UUID]:
    query = select(AppTask.id)
    if project_id is not None:
        query = query.where(AppTask.project_id == project_id)
    if artifact_id is not None:
        query = query.where(AppTask.artifact_id == artifact_id)
    return list((await db.execute(query)).scalars().all())


async def project_ids_of_app(db: AsyncSession, artifact_id: UUID) -> list[UUID]:
    """The Projects an App's tasks were created for."""
    result = await db.execute(
        select(AppTask.project_id)
        .where(AppTask.artifact_id == artifact_id, AppTask.project_id.is_not(None))
        .distinct()
    )
    return [project_id for project_id in result.scalars().all() if project_id is not None]


async def delivery_of(db: AsyncSession, run_id: UUID) -> AppTaskEvent | None:
    """How delivering a run's files ended, once it has."""
    result = await db.execute(
        select(AppTaskEvent)
        .where(
            AppTaskEvent.workflow_run_id == run_id,
            AppTaskEvent.kind.in_(["delivered", "delivery_failed"]),
        )
        .order_by(AppTaskEvent.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def app_titles(
    db: AsyncSession, artifact_ids: Sequence[UUID], *, organization_id: UUID
) -> dict[UUID, str]:
    result = await db.execute(
        select(Artifact.id, Artifact.title).where(
            Artifact.id.in_(list(artifact_ids)), Artifact.organization_id == organization_id
        )
    )
    return dict(result.tuples().all())


async def workflow_names(
    db: AsyncSession, workflow_ids: Sequence[UUID], *, organization_id: UUID
) -> dict[UUID, str]:
    result = await db.execute(
        select(Workflow.id, Workflow.name).where(
            Workflow.id.in_(list(workflow_ids)), Workflow.organization_id == organization_id
        )
    )
    return dict(result.tuples().all())


# The registry ids of the tools that present a file. An agent may rename either through
# `tool_overrides`; the transcript keeps the id apart from the name the model saw.
PRESENTING_TOOLS = ("present_file", "present_project_file")


async def presented_by_run(db: AsyncSession, run_id: UUID) -> list[str]:
    """What each file presentation of an agent run answered, oldest first (#3898).

    A presentation a `run_code` script made is no row of its own but an entry of its
    parent's `script_calls` (Codex on #3991). An entry keeps only the name the script
    called, so one under a name `tool_overrides` gave it is not found.

    A row's own answer counts only when it completed, here as in the query: a call
    without a script may hold JSON `null` rather than SQL `NULL` in `script_calls`,
    which the query's second arm admits.
    """
    # Platform MCP calls have no capability id. Only trust their name when
    # the runtime also recorded the platform origin.
    presents = or_(
        ToolCall.tool_id.in_(PRESENTING_TOOLS),
        and_(
            ToolCall.presentation_kind == "platform",
            ToolCall.tool_name == "agenticos_present_project_file",
        ),
    )
    result = await db.execute(
        select(presents, ToolCall.status, ToolCall.result, ToolCall.script_calls)
        .join(Message, Message.id == ToolCall.message_id)
        .where(
            Message.run_id == run_id,
            or_(
                and_(
                    presents,
                    ToolCall.status == "completed",
                    ToolCall.result.is_not(None),
                ),
                ToolCall.script_calls.is_not(None),
            ),
        )
        .order_by(ToolCall.started_at, ToolCall.id)
    )
    answers: list[str] = []
    for presented, status, answer, script in result.tuples().all():
        if presented and status == "completed" and answer is not None:
            answers.append(answer)
        for call in [] if script is None else script["calls"]:
            if call["tool_name"] in PRESENTING_TOOLS and call["outcome"] == "success":
                answers.append(call["result"])
    return answers


async def last_answer_of_run(db: AsyncSession, run_id: UUID) -> str | None:
    """The agent run's latest answer to the person, as its conversation holds it (#3898)."""
    result = await db.execute(
        select(Message.content)
        .where(Message.run_id == run_id, Message.role == "assistant")
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()
