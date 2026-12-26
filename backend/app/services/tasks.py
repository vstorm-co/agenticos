"""Durable tasks backed by scoped Virtual Tables, with transactional lifecycle hooks."""

from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid5

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.locks import LockScope, hold_subject
from app.db.models.task_board import TaskBoard, TaskLink
from app.db.models.virtual_table import VirtualTableRecord
from app.repositories import (
    agent_repo,
    conversation_repo,
    group_repo,
    member_repo,
    project_repo,
    room_repo,
    user_repo,
    virtual_table_repo,
)
from app.repositories import task as task_repo
from app.schemas.table_view import TableViewConfig, TableViewCreate
from app.schemas.task import (
    BoardEnsure,
    TaskBoardRead,
    TaskCopy,
    TaskCreate,
    TaskFields,
    TaskList,
    TaskRead,
    TaskUpdate,
)
from app.schemas.virtual_table import (
    MAX_LABEL,
    CellValue,
    ColumnDef,
    RecordCreate,
    RecordFilter,
    RecordQuery,
    RecordSort,
    RecordSource,
    RecordUpdate,
    TableCreate,
)
from app.services import chat_room
from app.services.task_access import board_allows, scope_allows
from app.services.task_columns import STATUSES, from_cells, task_columns, to_cells
from app.services.virtual_tables import TableViewService, VirtualTableService

_SOURCE_FINDING: ContextVar[bool] = ContextVar("task_source_finding", default=False)


def _board_description(scope: str, name: str | None) -> str:
    """What the board is, for the person reading it: whose tasks, and where else
    they show. "Shared task state ... Start at launches work" described the
    mechanism instead (#3959 round 3)."""
    whose = {
        "private": "Your own tasks",
        "organization": "The organization's tasks",
        "project": f"Tasks of the {name} project" if name else "The project's tasks",
        "group": f"Tasks of {name}" if name else "The group's tasks",
        "room": "Tasks made from a room's messages",
        "agent": f"Tasks for {name}" if name else "The agent's tasks",
    }.get(scope, "Tasks")
    return f"{whose}, shared with chat and Inbox."


class TaskService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.tables = VirtualTableService(db)

    async def record_may_schedule_agent_work(
        self,
        ctx: AuthContext,
        table_id: UUID,
        values: dict[str, CellValue],
        *,
        operation: Literal["add", "update", "upsert"],
        record_id: UUID | None = None,
        expected_revision: int | None = None,
    ) -> bool:
        """Point-read authorized task state; the mutation still checks its revision.

        An upsert may recreate a concurrently deleted row, so only an explicitly
        non-agent post-state is safe without asking. Published table automations
        are already authorized and do not change this task-specific decision.
        """
        table = await self.tables.describe_table(ctx, table_id)
        if not table.can_edit:
            raise AuthorizationError(message="This table cannot be edited")
        board = await task_repo.for_table(self.db, table_id, ctx.organization_id)
        if board is None:
            return False
        if operation == "upsert":
            return not (
                values.get(board.column_ids["next_actor"]) == board.status_ids["actor:user"]
                or values.get(board.column_ids["status"])
                in {
                    board.status_ids[status]
                    for status in ("done", "cancelled", "waiting_for_user", "blocked")
                }
            )
        cells: dict[str, object]
        if operation == "add":
            cells = {str(column.id): column.default for column in table.columns}
        else:
            if record_id is None or expected_revision is None:
                return True
            record = await task_repo.record(self.db, record_id, ctx.organization_id)
            if (
                record is None
                or record.table_id != table_id
                or record.revision != expected_revision
            ):
                return True
            cells = dict(record.values)
        cells.update(values)
        return task_may_schedule_agent_work(from_cells(board, cells))

    async def require_no_agent_execution(self, ctx: AuthContext, agent_id: UUID) -> None:
        """Keep deleting an agent from silently discarding a task's scheduled work."""
        if await task_repo.has_agent_execution(self.db, ctx.organization_id, agent_id):
            raise BadRequestError(
                message="This agent still has scheduled task work. Reassign, complete or cancel those tasks before deleting the agent.",
                details={"agent_id": agent_id},
            )

    async def purge_scope(
        self, kind: str, scope_id: UUID, *, organization_id: UUID | None = None
    ) -> None:
        """Remove managed task data and queued work with the scope that authorized it."""
        from app.repositories import resource_grant_repo
        from app.services.task_execution import TaskExecution

        if organization_id is not None:
            await hold_subject(
                self.db, LockScope.TASK_BOARD, uuid5(organization_id, f"{kind}:{scope_id}")
            )
        for board in await task_repo.in_scope(self.db, kind, scope_id, organization_id):
            if organization_id is None:
                await hold_subject(
                    self.db,
                    LockScope.TASK_BOARD,
                    uuid5(board.organization_id, f"{kind}:{scope_id}"),
                )
            table = await virtual_table_repo.get_table(
                self.db, board.table_id, organization_id=board.organization_id, for_update=True
            )
            if table is None:
                continue
            await TaskExecution(self.db).purge_board(board)
            await resource_grant_repo.delete_for_resource(
                self.db,
                organization_id=board.organization_id,
                resource_type="table",
                resource_id=board.table_id,
            )
            await virtual_table_repo.delete_receipts_for_table(
                self.db, organization_id=board.organization_id, table_id=board.table_id
            )
            await task_repo.purge_table(self.db, board)

    async def ensure_board(self, ctx: AuthContext, data: BoardEnsure) -> TaskBoard:
        scope_id = data.scope_id
        if data.scope == "private":
            scope_id = scope_id or ctx.user_id
        elif data.scope == "organization":
            scope_id = scope_id or ctx.organization_id
        if scope_id is None or not await scope_allows(
            self.db, ctx, data.scope, scope_id, edit=True
        ):
            raise NotFoundError(message="Task scope not found")
        if data.scope == "private":
            await hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, scope_id)
            if await user_repo.get_by_id(self.db, scope_id) is None:
                raise NotFoundError(message="Task scope not found")
        # Match deletion's agent -> board lock order and hold the scope alive.
        if data.scope == "agent" and (
            await agent_repo.get(
                self.db, scope_id, organization_id=ctx.organization_id, for_update=True
            )
            is None
        ):
            raise NotFoundError(message="Task scope not found")
        # The binding, not a person's idempotency receipt: two project members
        # opening Tasks together must get the same board.
        await hold_subject(
            self.db, LockScope.TASK_BOARD, uuid5(ctx.organization_id, f"{data.scope}:{scope_id}")
        )
        if not await scope_allows(self.db, ctx, data.scope, scope_id, edit=True):
            raise NotFoundError(message="Task scope not found")
        board = await task_repo.for_scope(self.db, ctx.organization_id, data.scope, scope_id)
        if board is not None:
            return board
        scope_name = await self._scope_name(ctx, data.scope, scope_id)
        # "Q3 launch Tasks", not "Tasks · Q3 launch · 9c408d92a1cb": the board is
        # read by people, and a name already taken gets a number instead of an id.
        table_name = await self._board_name(
            ctx,
            # A table's name is unique in the organization, so a private room's would
            # tell whoever collides with it that the room exists.
            None if data.scope == "room" else scope_name,
            "My" if data.scope == "private" else data.scope.capitalize(),
        )
        table = await self.tables.create_table(
            ctx,
            TableCreate(
                name=table_name,
                description=_board_description(data.scope, scope_name),
                visibility="private",
                columns=task_columns(),
            ),
        )
        column_ids = {
            name: str(column.id)
            for name, column in zip(
                (
                    "title",
                    "status",
                    "description",
                    "assignee_user_id",
                    "assignee_agent_id",
                    "start_at",
                    "due_at",
                    "next_actor",
                ),
                table.columns,
                strict=True,
            )
        }
        # Column order follows the task contract, independently of displayed labels.
        board = await task_repo.add_board(
            self.db,
            TaskBoard(
                organization_id=ctx.organization_id,
                scope_kind=data.scope,
                scope_id=scope_id,
                table_id=table.id,
                column_ids=column_ids,
                status_ids={
                    **{
                        status: str(option.id)
                        for status, option in zip(STATUSES, table.columns[1].options, strict=True)
                    },
                    **{
                        f"actor:{actor}": str(option.id)
                        for actor, option in zip(
                            ("user", "agent"), table.columns[-1].options, strict=True
                        )
                    },
                },
            ),
        )
        default_view = await TableViewService(self.db).create_view(
            ctx,
            table.id,
            TableViewCreate(
                name="Board",
                kind="kanban",
                visibility="shared",
                config=TableViewConfig(group_by=table.columns[1].id),
            ),
        )
        # The board row already exists here, and the person creating it need not be one
        # who may change it later, so the default view is set as part of creating it.
        created = await virtual_table_repo.get_table(
            self.db, table.id, organization_id=ctx.organization_id, for_update=True
        )
        assert created is not None
        await virtual_table_repo.update_table(
            self.db, table=created, update_data={"default_view_id": default_view.id}
        )
        views = TableViewService(self.db)
        await views.create_view(
            ctx, table.id, TableViewCreate(name="All tasks", kind="table", visibility="shared")
        )
        await views.create_view(
            ctx,
            table.id,
            TableViewCreate(
                name="Open tasks",
                kind="table",
                visibility="shared",
                config=TableViewConfig(
                    filters=[
                        RecordFilter(
                            column_id=table.columns[1].id, op="ne", value=board.status_ids[status]
                        )
                        for status in ("done", "cancelled")
                    ]
                ),
            ),
        )
        await views.create_view(
            ctx,
            table.id,
            TableViewCreate(
                name="Blocked",
                kind="list",
                visibility="shared",
                config=TableViewConfig(
                    filters=[
                        RecordFilter(
                            column_id=table.columns[1].id,
                            op="eq",
                            value=board.status_ids["blocked"],
                        )
                    ]
                ),
            ),
        )
        for name, field, op, value in (
            ("Waiting for review", "status", "eq", board.status_ids["waiting_for_user"]),
            ("Planned", "status", "eq", board.status_ids["planned"]),
            ("Agent tasks", "next_actor", "eq", board.status_ids["actor:agent"]),
        ):
            await views.create_view(
                ctx,
                table.id,
                TableViewCreate(
                    name=name,
                    kind="table",
                    visibility="shared",
                    config=TableViewConfig(
                        filters=[
                            RecordFilter.model_validate(
                                {"column_id": board.column_ids[field], "op": op, "value": value}
                            )
                        ]
                    ),
                ),
            )
        return board

    async def open_board(self, ctx: AuthContext, data: BoardEnsure) -> TaskBoardRead:
        """`ensure_board`, answered the way `boards` lists it."""
        return await self._board_read(ctx, await self.ensure_board(ctx, data))

    async def boards(self, ctx: AuthContext) -> list[TaskBoardRead]:
        return [
            await self._board_read(ctx, board)
            for board in await task_repo.boards(self.db, ctx.organization_id)
            if await board_allows(self.db, ctx, board, Perm.TABLES_VIEW)
        ]

    async def _board_read(self, ctx: AuthContext, board: TaskBoard) -> TaskBoardRead:
        table = await virtual_table_repo.get_table(
            self.db, board.table_id, organization_id=ctx.organization_id
        )
        editable = (
            table is not None
            and table.archived_at is None
            and await board_allows(self.db, ctx, board, Perm.TABLES_EDIT)
        )
        return TaskBoardRead.model_validate(board).model_copy(
            update={
                "scope_name": await self._scope_name(ctx, board.scope_kind, board.scope_id),
                "can_edit": editable,
            }
        )

    async def _board_name(self, ctx: AuthContext, scope_name: str | None, fallback: str) -> str:
        subject = (scope_name or "").strip() or fallback
        ending = " Tasks"
        name = f"{subject[: MAX_LABEL - len(ending)].rstrip()}{ending}"
        # Serialize suffix selection with ordinary table creates and renames.
        await hold_subject(self.db, LockScope.VIRTUAL_TABLE_NAMES_PER_ORG, ctx.organization_id)
        suffix = 2
        while await virtual_table_repo.get_live_table_by_name(
            self.db, name, organization_id=ctx.organization_id
        ):
            ending = f" Tasks ({suffix})"
            name = f"{subject[: MAX_LABEL - len(ending)].rstrip()}{ending}"
            suffix += 1
        return name

    async def _scope_name(self, ctx: AuthContext, kind: str, scope_id: UUID) -> str | None:
        if kind == "agent":
            agent = await agent_repo.get(self.db, scope_id, organization_id=ctx.organization_id)
            return agent.name if agent else None
        if kind == "project":
            project = await project_repo.get(self.db, scope_id, organization_id=ctx.organization_id)
            return project.name if project else None
        if kind == "group":
            group = await group_repo.get(
                self.db, group_id=scope_id, organization_id=ctx.organization_id
            )
            return group.name if group else None
        if kind == "room":
            room = await room_repo.get(
                self.db, organization_id=ctx.organization_id, room_id=scope_id
            )
            return room.title if room else None
        if kind == "private":
            user = await user_repo.get_by_id(self.db, scope_id)
            return user.full_name if user else None
        return None

    async def create(self, ctx: AuthContext, data: TaskCreate) -> TaskRead:
        board = await self.ensure_board(ctx, BoardEnsure(scope=data.scope, scope_id=data.scope_id))
        conversation_id = await self._conversation(ctx, board, data.conversation_id)
        fields = TaskFields.model_validate(data.model_dump(include=set(TaskFields.model_fields)))
        if fields.assignee_user_id is None:
            fields.assignee_user_id = ctx.user_id
        if data.external_id is not None:
            existing = await virtual_table_repo.get_record_by_external_id(
                self.db,
                data.external_id,
                table_id=board.table_id,
                organization_id=ctx.organization_id,
                for_update=True,
            )
            if existing is not None:
                return await self.get(ctx, existing.id)
        initial = fields.model_copy(
            update={
                "assignee_agent_id": None,
                "start_at": None,
                "next_actor": "user",
                "status": "planned",
            }
        )
        written = await self.tables.create_record(
            ctx,
            board.table_id,
            RecordCreate(external_id=data.external_id, values=to_cells(board, initial)),
        )
        link = await task_repo.link(self.db, written.record.id)
        if link is None:
            raise RuntimeError("Task record was created without its lifecycle binding")
        link.conversation_id = conversation_id
        await task_repo.flush(self.db)
        if initial != fields:
            await self.tables.update_record(
                ctx,
                board.table_id,
                written.record.id,
                RecordUpdate(
                    values=to_cells(board, fields), expected_revision=written.record.revision
                ),
            )
        return await self.get(ctx, written.record.id)

    async def get(self, ctx: AuthContext, task_id: UUID) -> TaskRead:
        record = await task_repo.record(self.db, task_id, ctx.organization_id)
        if record is None:
            raise NotFoundError(message="Task not found")
        board = await task_repo.for_table(self.db, record.table_id, ctx.organization_id)
        if board is None or not await board_allows(self.db, ctx, board, Perm.TABLES_VIEW):
            raise NotFoundError(message="Task not found")
        link = await task_repo.link(self.db, record.id)
        fields = from_cells(board, record.values)
        # A shared task never exposes a private working chat or private Inbox case.
        conversation_id = None
        outcome_id = None
        if link is not None and link.creator_user_id == ctx.user_id:
            conversation_id = link.conversation_id
            outcome_id = link.outcome_id
        return TaskRead.model_validate(
            {
                **fields.model_dump(),
                "id": record.id,
                "table_id": board.table_id,
                "board_id": board.id,
                "scope": board.scope_kind,
                "scope_id": board.scope_id,
                "revision": record.revision,
                "conversation_id": conversation_id,
                "outcome_id": outcome_id,
                "created_at": record.created_at,
            }
        )

    async def assignee_options(self, ctx: AuthContext, table_id: UUID) -> list[RecordSource] | None:
        """Managed-task people must satisfy the same live scope check as a write."""
        from app.services.authz import PrincipalService

        await self.tables.describe_table(ctx, table_id)
        board = await task_repo.for_table(self.db, table_id, ctx.organization_id)
        if board is None:
            return None
        if not await board_allows(self.db, ctx, board, Perm.TABLES_EDIT):
            raise NotFoundError(message="Task board not found")
        options: list[RecordSource] = []
        skip = 0
        while True:
            members = await member_repo.list_for_org(
                self.db, ctx.organization_id, skip=skip, limit=100
            )
            for member, email, name, _avatar_url, avatar_color in members:
                if board.scope_kind == "private" and member.user_id != board.scope_id:
                    continue
                person = await PrincipalService(self.db).for_member(
                    organization_id=ctx.organization_id, user_id=member.user_id
                )
                if person is not None and await board_allows(
                    self.db, person, board, Perm.TABLES_EDIT
                ):
                    options.append(
                        RecordSource(
                            kind="user",
                            id=member.user_id,
                            name=name or email,
                            avatar_color=avatar_color,
                        )
                    )
            if len(members) < 100:
                break
            skip += len(members)
        return options

    async def list_tasks(
        self, ctx: AuthContext, table_id: UUID, *, skip: int = 0, limit: int = 50
    ) -> TaskList:
        board = await task_repo.for_table(self.db, table_id, ctx.organization_id)
        if board is None:
            raise NotFoundError(message="Task board not found")
        records = await self.tables.list_records(ctx, table_id, RecordQuery(skip=skip, limit=limit))
        return TaskList(
            items=[await self.get(ctx, row.id) for row in records.items], has_more=records.has_more
        )

    async def copy_of(self, ctx: AuthContext, task_id: UUID, data: TaskCopy) -> TaskCreate:
        """What `copy` would create: the task's title, description, board and
        assignees, `planned`, due `due_in_days` from now when given."""
        source = await self.get(ctx, task_id)
        return TaskCreate(
            title=source.title,
            description=source.description,
            scope=source.scope,
            scope_id=source.scope_id,
            assignee_user_id=source.assignee_user_id,
            assignee_agent_id=source.assignee_agent_id,
            next_actor=source.next_actor,
            due_at=None
            if data.due_in_days is None
            else datetime.now(UTC) + timedelta(days=data.due_in_days),
            external_id=data.external_id,
        )

    async def copy(self, ctx: AuthContext, task_id: UUID, data: TaskCopy) -> TaskRead:
        """A fresh copy of a task on its board, as a repeating task's routine makes one.

        Copied here rather than by a model: the text is whatever somebody typed, and
        a routine handed it would be a prompt anyone who may edit the task writes.
        """
        return await self.create(ctx, await self.copy_of(ctx, task_id, data))

    async def due_before(
        self,
        ctx: AuthContext,
        table_id: UUID,
        before: datetime,
        *,
        assignee_user_id: UUID | None = None,
        limit: int,
    ) -> TaskList:
        """A board's open tasks due before `before`, soonest first.

        Filtered in the query, so a board's older closed tasks cannot fill the
        page ahead of the due ones; `assignee_user_id` narrows it to one person's.
        """
        board = await task_repo.for_table(self.db, table_id, ctx.organization_id)
        if board is None:
            raise NotFoundError(message="Task board not found")
        due = UUID(board.column_ids["due_at"])
        status = UUID(board.column_ids["status"])
        filters = [
            RecordFilter(
                column_id=due, op="lt", value=before.astimezone(UTC).isoformat(timespec="seconds")
            ),
            *(
                RecordFilter(column_id=status, op="ne", value=board.status_ids[closed])
                for closed in ("done", "cancelled")
            ),
        ]
        if assignee_user_id is not None:
            filters.append(
                RecordFilter(
                    column_id=UUID(board.column_ids["assignee_user_id"]),
                    op="eq",
                    value=str(assignee_user_id),
                )
            )
        records = await self.tables.list_records(
            ctx,
            table_id,
            RecordQuery(filters=filters, sort=RecordSort(by=str(due)), limit=limit),
        )
        return TaskList(
            items=[await self.get(ctx, row.id) for row in records.items], has_more=records.has_more
        )

    async def update(self, ctx: AuthContext, task_id: UUID, data: TaskUpdate) -> TaskRead:
        existing = await self.get(ctx, task_id)
        board = await task_repo.for_table(self.db, existing.table_id, ctx.organization_id)
        if board is None:
            raise NotFoundError(message="Task board not found")
        fields = TaskFields.model_validate(data.model_dump(include=set(TaskFields.model_fields)))
        before = to_cells(
            board,
            TaskFields.model_validate(existing.model_dump(include=set(TaskFields.model_fields))),
        )
        changed = {
            key: value for key, value in to_cells(board, fields).items() if before.get(key) != value
        }
        await self.tables.update_record(
            ctx,
            board.table_id,
            task_id,
            RecordUpdate(values=changed, expected_revision=data.expected_revision),
        )
        return await self.get(ctx, task_id)

    async def finding(
        self,
        ctx: AuthContext,
        *,
        outcome_id: UUID,
        conversation_id: UUID,
        title: str,
        description: str,
        agent_id: UUID | None = None,
    ) -> TaskRead:
        token = _SOURCE_FINDING.set(True)
        try:
            return await self._finding(
                ctx,
                outcome_id=outcome_id,
                conversation_id=conversation_id,
                title=title,
                description=description,
                agent_id=agent_id,
            )
        finally:
            _SOURCE_FINDING.reset(token)

    async def _finding(
        self,
        ctx: AuthContext,
        *,
        outcome_id: UUID,
        conversation_id: UUID,
        title: str,
        description: str,
        agent_id: UUID | None = None,
    ) -> TaskRead:
        """One source case keeps its task identity across new source revisions."""
        task = await self.create(
            ctx,
            TaskCreate(
                title=title,
                description=description,
                status="waiting_for_user",
                next_actor="user",
                assignee_agent_id=agent_id,
                conversation_id=conversation_id,
                external_id=f"case:{outcome_id}",
            ),
        )
        link = await task_repo.link(self.db, task.id)
        if link is None:
            raise RuntimeError("Finding task has no binding")
        # The source publisher owns reopening and notifying its case revision.
        previous_case = link.outcome_id
        link.outcome_id = None
        await task_repo.flush(self.db)
        if previous_case is not None and previous_case != outcome_id:
            from app.services.outcome import OutcomeService

            await OutcomeService(self.db).resolve_task(
                previous_case, organization_id=ctx.organization_id
            )
        if (task.title, task.description, task.status) != (title, description, "waiting_for_user"):
            task = await self.update(
                ctx,
                task.id,
                TaskUpdate(
                    title=title,
                    description=description,
                    status="waiting_for_user",
                    assignee_user_id=ctx.user_id,
                    assignee_agent_id=agent_id,
                    next_actor="user",
                    expected_revision=task.revision,
                ),
            )
        link = await task_repo.link(self.db, task.id)
        if link is None:
            raise RuntimeError("Finding task has no binding")
        link.outcome_id = outcome_id
        link.conversation_id = conversation_id
        await task_repo.flush(self.db)
        return await self.get(ctx, task.id)

    async def _conversation(
        self, ctx: AuthContext, board: TaskBoard, requested: UUID | None
    ) -> UUID | None:
        conversation_id = requested or ctx.source_conversation_id
        if conversation_id is None:
            return None
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if (
            conversation is None
            or conversation.organization_id != ctx.organization_id
            or conversation.user_id != ctx.user_id
            or conversation.is_archived
        ):
            raise NotFoundError(message="Working conversation not found")
        if ctx.source_conversation_id is not None and conversation_id != ctx.source_conversation_id:
            raise AuthorizationError(message="A chat can link tasks only to itself")
        if board.scope_kind == "project" and conversation.project_id != board.scope_id:
            if requested is None:
                # A personal chat may create project work, but is not that
                # project's shared working conversation. Let task execution open one.
                return None
            raise BadRequestError(message="Choose a conversation in the task's project")
        return conversation_id


class TaskLifecycle:
    """Called inside every generic record write, including Kanban, imports and MCP."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def changed(
        self, ctx: AuthContext, record: VirtualTableRecord, board: TaskBoard | None
    ) -> None:
        """Bring a written record's task link, schedule and reminders up to date.

        `board` is the task board the record's table is, `None` when it is none.
        """
        if board is None:
            return
        try:
            fields = from_cells(board, record.values)
        except ValidationError as error:
            raise BadRequestError(
                message="Invalid task fields",
                details={"errors": error.errors(include_input=False, include_context=False)},
            ) from error
        link = await task_repo.link(self.db, record.id)
        if link is None:
            link = await task_repo.add_link(
                self.db,
                TaskLink(record_id=record.id, board_id=board.id, creator_user_id=ctx.user_id),
            )
        if fields.assignee_user_id is not None:
            from app.services.authz import PrincipalService

            reviewer = await PrincipalService(self.db).for_member(
                organization_id=ctx.organization_id, user_id=fields.assignee_user_id
            )
            if reviewer is None or not await board_allows(
                self.db, reviewer, board, Perm.TABLES_EDIT
            ):
                raise BadRequestError(message="Choose a person who can access this task's scope")
        await self._schedule(ctx, board, record, link, fields)
        if board.scope_kind == "room":
            # The message the task was made from shows where it stands.
            spawn_after_commit(
                self.db, chat_room.activity(str(board.scope_id)), name="room-task-changed"
            )
        from app.services.proactive import ProactiveService

        people = {
            person
            for person in (
                fields.assignee_user_id,
                board.scope_id if board.scope_kind == "private" else None,
            )
            if person is not None
        }
        for person in people:
            await ProactiveService(self.db).queue_context_change(ctx.organization_id, person)

    async def _schedule(
        self,
        ctx: AuthContext,
        board: TaskBoard,
        record: VirtualTableRecord,
        link: TaskLink,
        fields: TaskFields,
    ) -> None:
        # Scheduling and attention are part of the same transaction as the record.
        from app.services.task_execution import TaskExecution

        await TaskExecution(self.db).changed(
            ctx, board, record, link, fields, publish_attention=not _SOURCE_FINDING.get()
        )

    async def protect_schema(
        self, ctx: AuthContext, table_id: UUID, columns: list[ColumnDef]
    ) -> None:
        board = await task_repo.for_table(self.db, table_id, ctx.organization_id)
        if board is None:
            return
        by_id = {str(column.id): column for column in columns}
        for name, original in zip(
            (
                "title",
                "status",
                "description",
                "assignee_user_id",
                "assignee_agent_id",
                "start_at",
                "due_at",
                "next_actor",
            ),
            task_columns(),
            strict=True,
        ):
            column = by_id.get(board.column_ids[name])
            if (
                column is None
                or column.archived
                or column.type != original.type
                or column.nullable != original.nullable
            ):
                raise BadRequestError(
                    message="Task fields must retain their type and remain available",
                    details={"field": name},
                )
            if name == "status" and {board.status_ids[status] for status in STATUSES} != {
                str(option.id) for option in column.options if not option.archived
            }:
                raise BadRequestError(message="Task states cannot be removed or archived")
            if name == "next_actor" and {
                board.status_ids["actor:user"],
                board.status_ids["actor:agent"],
            } != {str(option.id) for option in column.options if not option.archived}:
                raise BadRequestError(message="The next-step choices must remain Person and Agent")


def task_may_schedule_agent_work(task: TaskFields) -> bool:
    """The post-state can schedule fresh work, even after an earlier approved run."""
    return (
        task.status in {"planned", "in_progress"}
        and task.next_actor == "agent"
        and task.assignee_agent_id is not None
    )
