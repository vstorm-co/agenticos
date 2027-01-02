"""Task bindings. Record contents and revisions remain owned by Virtual Tables."""

from collections.abc import Collection, Sequence
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_trigger import AgentTrigger
from app.db.models.outcome import Outcome
from app.db.models.suggestion import Suggestion
from app.db.models.task_board import TaskBoard, TaskLink
from app.db.models.virtual_table import VirtualTable, VirtualTableRecord

WORK_ON_TASK = "Work on task "
"""What the prompt of a routine that works on a task opens with, before the task's id."""


async def boards(db: AsyncSession, organization_id: UUID) -> list[TaskBoard]:
    return list(
        (
            await db.scalars(
                select(TaskBoard)
                .where(TaskBoard.organization_id == organization_id)
                # Stable, so a capped read of them reads the same boards each time.
                .order_by(TaskBoard.created_at, TaskBoard.id)
            )
        ).all()
    )


async def for_scope(
    db: AsyncSession, organization_id: UUID, kind: str, scope_id: UUID
) -> TaskBoard | None:
    return await db.scalar(
        select(TaskBoard).where(
            TaskBoard.organization_id == organization_id,
            TaskBoard.scope_kind == kind,
            TaskBoard.scope_id == scope_id,
        )
    )


async def for_table(db: AsyncSession, table_id: UUID, organization_id: UUID) -> TaskBoard | None:
    found = await db.execute(
        select(TaskBoard).where(
            TaskBoard.table_id == table_id, TaskBoard.organization_id == organization_id
        )
    )
    return found.scalar_one_or_none()


async def for_tables(
    db: AsyncSession, table_ids: Sequence[UUID], organization_id: UUID
) -> dict[UUID, TaskBoard]:
    """The task boards among `table_ids`, by table, in one query."""
    if not table_ids:
        return {}
    found = await db.scalars(
        select(TaskBoard).where(
            TaskBoard.table_id.in_(table_ids), TaskBoard.organization_id == organization_id
        )
    )
    return {board.table_id: board for board in found}


class BoardProgress(NamedTuple):
    """How far a board has come. Cancelled tasks are in none of the counts."""

    total: int
    done: int
    waiting: int


async def project_progress(
    db: AsyncSession, *, organization_id: UUID, project_ids: Sequence[UUID]
) -> dict[UUID, BoardProgress]:
    """The counts of each project's own board, in one query; a project with no task is left out."""
    if not project_ids:
        return {}
    status = VirtualTableRecord.values[TaskBoard.column_ids["status"].astext].astext
    option = TaskBoard.status_ids
    rows = await db.execute(
        select(
            TaskBoard.scope_id,
            func.count(),
            func.count().filter(status == option["done"].astext),
            func.count().filter(
                status.in_([option["waiting_for_user"].astext, option["blocked"].astext])
            ),
        )
        .join(VirtualTableRecord, VirtualTableRecord.table_id == TaskBoard.table_id)
        .where(
            TaskBoard.organization_id == organization_id,
            TaskBoard.scope_kind == "project",
            TaskBoard.scope_id.in_(project_ids),
            status.is_distinct_from(option["cancelled"].astext),
        )
        .group_by(TaskBoard.scope_id)
    )
    return {scope_id: BoardProgress(*counts) for scope_id, *counts in rows.all()}


async def add_board(db: AsyncSession, board: TaskBoard) -> TaskBoard:
    db.add(board)
    await db.flush()
    return board


async def link(db: AsyncSession, record_id: UUID) -> TaskLink | None:
    return await db.get(TaskLink, record_id)


async def add_link(db: AsyncSession, value: TaskLink) -> TaskLink:
    db.add(value)
    await db.flush()
    return value


async def for_outcome(db: AsyncSession, outcome_id: UUID) -> TaskLink | None:
    return await db.scalar(select(TaskLink).where(TaskLink.outcome_id == outcome_id))


async def for_trigger(db: AsyncSession, trigger_id: UUID) -> TaskLink | None:
    return await db.scalar(select(TaskLink).where(TaskLink.trigger_id == trigger_id))


async def room_of_trigger(db: AsyncSession, trigger_id: UUID, organization_id: UUID) -> UUID | None:
    """The room whose task this trigger works on, if it is one's.

    Its prompt quotes what was said there, so the run is that room's to read.
    """
    return await db.scalar(
        select(TaskBoard.scope_id)
        .join(TaskLink, TaskLink.board_id == TaskBoard.id)
        .where(
            TaskLink.trigger_id == trigger_id,
            TaskBoard.organization_id == organization_id,
            TaskBoard.scope_kind == "room",
        )
    )


async def for_triggers(db: AsyncSession, trigger_ids: Sequence[UUID]) -> list[TaskLink]:
    """The task links of whichever of `trigger_ids` schedule a task's agent work."""
    if not trigger_ids:
        return []
    return list(
        (await db.scalars(select(TaskLink).where(TaskLink.trigger_id.in_(trigger_ids)))).all()
    )


async def latest_routines(
    db: AsyncSession, organization_id: UUID, record_ids: Collection[UUID]
) -> dict[UUID, UUID]:
    """The routine each task was last given to an agent with, by task.

    Read from the routines' prompts: a task's link names its routine only while the
    work is planned or under way.
    """
    if not record_ids:
        return {}
    task_id = func.substr(AgentTrigger.prompt, len(WORK_ON_TASK) + 1, 36)
    found = await db.execute(
        select(task_id, AgentTrigger.id)
        .where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.one_shot.is_(True),
            AgentTrigger.prompt.startswith(WORK_ON_TASK),
            task_id.in_([str(record_id) for record_id in record_ids]),
        )
        .order_by(AgentTrigger.created_at, AgentTrigger.id)
    )
    return {UUID(task): routine for task, routine in found}


async def record(
    db: AsyncSession, record_id: UUID, organization_id: UUID, *, lock: bool = False
) -> VirtualTableRecord | None:
    query = (
        select(VirtualTableRecord)
        .join(TaskBoard, TaskBoard.table_id == VirtualTableRecord.table_id)
        .where(VirtualTableRecord.id == record_id, TaskBoard.organization_id == organization_id)
    )
    if lock:
        query = query.with_for_update(of=VirtualTableRecord).execution_options(
            populate_existing=True
        )
    return await db.scalar(query)


async def records(
    db: AsyncSession, record_ids: Collection[UUID], organization_id: UUID
) -> list[tuple[TaskBoard, VirtualTableRecord]]:
    """These tasks, each with its board; a deleted one is not in the answer."""
    if not record_ids:
        return []
    found = await db.execute(
        select(TaskBoard, VirtualTableRecord)
        .join(VirtualTableRecord, VirtualTableRecord.table_id == TaskBoard.table_id)
        .where(TaskBoard.organization_id == organization_id, VirtualTableRecord.id.in_(record_ids))
    )
    return list(found.tuples())


async def flush(db: AsyncSession) -> None:
    await db.flush()


async def case(db: AsyncSession, outcome_id: UUID, organization_id: UUID) -> Outcome | None:
    return await db.scalar(
        select(Outcome)
        .where(Outcome.id == outcome_id, Outcome.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def lock_case_task(db: AsyncSession, outcome_id: UUID, organization_id: UUID) -> None:
    """Match table writers' lock order before locking the associated Inbox case."""
    from app.repositories import virtual_table_repo

    binding = await for_outcome(db, outcome_id)
    if binding is None:
        return
    board = await db.get(TaskBoard, binding.board_id)
    if board is not None and board.organization_id == organization_id:
        await virtual_table_repo.get_table(
            db, board.table_id, organization_id=organization_id, for_share=True
        )
        await record(db, binding.record_id, organization_id, lock=True)


async def finding_for_case(
    db: AsyncSession, outcome_id: UUID, organization_id: UUID, user_id: UUID
) -> Suggestion | None:
    return await db.scalar(
        select(Suggestion).where(
            Suggestion.outcome_id == outcome_id,
            Suggestion.organization_id == organization_id,
            Suggestion.user_id == user_id,
        )
    )


async def in_scope(
    db: AsyncSession, kind: str, scope_id: UUID, organization_id: UUID | None
) -> list[TaskBoard]:
    query = select(TaskBoard).where(TaskBoard.scope_kind == kind, TaskBoard.scope_id == scope_id)
    if organization_id is not None:
        query = query.where(TaskBoard.organization_id == organization_id)
    return list(await db.scalars(query.order_by(TaskBoard.organization_id)))


async def board_links(db: AsyncSession, board: TaskBoard) -> list[TaskLink]:
    return list(await db.scalars(select(TaskLink).where(TaskLink.board_id == board.id)))


async def purge_table(db: AsyncSession, board: TaskBoard) -> None:
    await db.execute(
        delete(VirtualTable).where(
            VirtualTable.id == board.table_id, VirtualTable.organization_id == board.organization_id
        )
    )
    await db.flush()


async def has_agent_execution(db: AsyncSession, organization_id: UUID, agent_id: UUID) -> bool:
    result = await db.execute(
        select(TaskLink.record_id)
        .join(AgentTrigger, TaskLink.trigger_id == AgentTrigger.id)
        .where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.agent_id == agent_id,
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def parked_runs(db: AsyncSession, organization_id: UUID, trigger_id: UUID) -> list[UUID]:
    from app.db.models.agent_run import AgentRun, RunStatus

    return list(
        (
            await db.scalars(
                select(AgentRun.id).where(
                    AgentRun.organization_id == organization_id,
                    AgentRun.trigger_id == trigger_id,
                    AgentRun.status.in_(
                        [RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value]
                    ),
                )
            )
        ).all()
    )
