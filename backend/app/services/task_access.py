"""Managed boards inherit their audience live, including through generic table reads."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm, Scope
from app.db.models.task_board import TaskBoard
from app.repositories import (
    agent_repo,
    conversation_member_repo,
    group_repo,
    project_repo,
    resource_grant_repo,
    room_repo,
)
from app.repositories import organization as organization_repo
from app.repositories import task as task_repo
from app.services.authz import (
    Action,
    AgentTarget,
    AuthorizationService,
    PrincipalService,
    ProjectTarget,
)
from app.services.authz.types import Principal


async def scope_allows(
    db: AsyncSession, ctx: Principal, kind: str, scope_id: UUID, *, edit: bool
) -> bool:
    if ctx.user_id is None or ctx.subject_is_publisher_fallback:
        return False
    if not PrincipalService.key_allows(ctx, Perm.TABLES_EDIT if edit else Perm.TABLES_VIEW):
        return False
    if kind == "private":
        return scope_id == ctx.user_id and PrincipalService.holds(
            ctx, Perm.TABLES_EDIT if edit else Perm.TABLES_VIEW
        )
    if kind == "organization":
        return scope_id == ctx.organization_id and PrincipalService.holds(
            ctx, Perm.TABLES_EDIT if edit else Perm.TABLES_VIEW
        )
    if kind == "group":
        group = await group_repo.get(db, group_id=scope_id, organization_id=ctx.organization_id)
        if (
            group is None
            or await group_repo.get_member(db, group_id=scope_id, user_id=ctx.user_id) is None
        ):
            return False
        return not edit or await may_edit_board_table(db, ctx, kind, scope_id)
    if kind == "room":
        # The room's membership, as for everything else in it: an administrator
        # outside a room sees its tasks no more than its messages.
        if not await organization_repo.rooms_enabled(db, ctx.organization_id):
            return False
        room = await room_repo.get(db, organization_id=ctx.organization_id, room_id=scope_id)
        if (
            room is None
            or (edit and room.is_archived)
            or await conversation_member_repo.current(
                db, conversation_id=scope_id, user_id=ctx.user_id
            )
            is None
        ):
            return False
        return not edit or await may_edit_board_table(db, ctx, kind, scope_id)
    if kind == "agent":
        agent = await agent_repo.get(db, scope_id, organization_id=ctx.organization_id)
        if agent is None or (edit and not await may_edit_board_table(db, ctx, kind, scope_id)):
            return False
        action = Action.AGENTS_RUN if edit else Action.AGENTS_VIEW
        return (
            await AuthorizationService(db).authorize(
                ctx,
                action,
                AgentTarget(agent_id=agent.id, row=agent),
            )
        ).allowed
    if kind == "project":
        project = await project_repo.get(db, scope_id, organization_id=ctx.organization_id)
        if project is None or (edit and not await may_edit_board_table(db, ctx, kind, scope_id)):
            return False
        action = Action.PROJECTS_USE if edit else Action.PROJECTS_VIEW
        return (
            await AuthorizationService(db).authorize(
                ctx,
                action,
                ProjectTarget(project_id=project.id, row=project),
            )
        ).allowed
    return False


async def may_edit_board_table(db: AsyncSession, ctx: Principal, kind: str, scope_id: UUID) -> bool:
    """Check the table side of an edit after establishing scope membership.

    Project detail and tracker review already know the caller may use the
    project. They can reuse this check without loading the project again.
    """
    if (
        ctx.user_id is None
        or ctx.subject_is_publisher_fallback
        or not PrincipalService.key_allows(ctx, Perm.TABLES_EDIT)
    ):
        return False
    if PrincipalService.holds(ctx, Perm.TABLES_EDIT):
        return True
    board = await task_repo.for_scope(db, ctx.organization_id, kind, scope_id)
    if board is None:
        return False
    from app.db.models.resource_grant import GRANT_ORDER, GrantLevel

    granted = await resource_grant_repo.get_level(
        db,
        organization_id=ctx.organization_id,
        subject_user_id=ctx.user_id,
        resource_type="table",
        resource_id=board.table_id,
    )
    return granted is not None and GRANT_ORDER[granted] >= GRANT_ORDER[GrantLevel.EDIT]


async def board_allows(db: AsyncSession, ctx: Principal, board: TaskBoard, perm: Perm) -> bool:
    return await scope_allows(
        db, ctx, board.scope_kind, board.scope_id, edit=perm is Perm.TABLES_EDIT
    )


async def board_manages(db: AsyncSession, ctx: Principal, board: TaskBoard) -> bool:
    """Whether `ctx` may rename, reshape, archive or restore the board itself.

    Narrower than `board_allows`, which is adding and editing its tasks: a whole
    organization works on its board, so changing the board is for a caller whose
    `tables:edit` reaches every table, or for the leader of the board's own scope -
    the group's lead, the room's owner, the project's owner, the person a private board belongs to.
    """
    if not await board_allows(db, ctx, board, Perm.TABLES_EDIT) or ctx.user_id is None:
        return False
    if (
        PrincipalService.scope_for(ctx, Perm.TABLES_EDIT) is Scope.ALL
        or board.scope_kind == "private"
    ):
        return True
    if board.scope_kind == "group":
        member = await group_repo.get_member(db, group_id=board.scope_id, user_id=ctx.user_id)
        return member is not None and member.is_lead
    if board.scope_kind == "room":
        place = await conversation_member_repo.current(
            db, conversation_id=board.scope_id, user_id=ctx.user_id
        )
        return place is not None and place.role == "owner"
    if board.scope_kind == "agent":
        agent = await agent_repo.get(db, board.scope_id, organization_id=ctx.organization_id)
        return (
            agent is not None
            and (
                await AuthorizationService(db).authorize(
                    ctx,
                    Action.AGENTS_EDIT,
                    AgentTarget(agent_id=agent.id, row=agent),
                )
            ).allowed
        )
    if board.scope_kind == "project":
        project = await project_repo.get(db, board.scope_id, organization_id=ctx.organization_id)
        return project is not None and project.owner_user_id == ctx.user_id
    return False


async def manages_table(db: AsyncSession, ctx: Principal, table_id: UUID) -> bool | None:
    """`board_manages` for the board behind `table_id`, or None when it is not a task board."""
    board = await task_repo.for_table(db, table_id, ctx.organization_id)
    if board is None:
        return None
    from app.services.authz.types import TableManageTarget

    return (
        await AuthorizationService(db).authorize(
            ctx,
            Action.TABLES_MANAGE,
            TableManageTarget(organization_id=ctx.organization_id, board=board),
        )
    ).allowed


async def table_access(db: AsyncSession, ctx: Principal, table_id: UUID, perm: Perm) -> bool | None:
    board = await task_repo.for_table(db, table_id, ctx.organization_id)
    return None if board is None else await board_allows(db, ctx, board, perm)


async def table_audience(db: AsyncSession, ctx: Principal) -> tuple[list[UUID], list[UUID]]:
    allowed: list[UUID] = []
    denied: list[UUID] = []
    for board in await task_repo.boards(db, ctx.organization_id):
        (allowed if await board_allows(db, ctx, board, Perm.TABLES_VIEW) else denied).append(
            board.table_id
        )
    return allowed, denied


async def execution_allows(db: AsyncSession, ctx: Principal, trigger_id: UUID) -> bool:
    """A task's audience and lifecycle remain authority boundaries after dispatch."""
    from app.repositories import virtual_table_repo
    from app.services.task_columns import from_cells

    link = await task_repo.for_trigger(db, trigger_id)
    if link is None:
        return False
    record = await task_repo.record(db, link.record_id, ctx.organization_id)
    if record is None:
        return False
    board = await task_repo.for_table(db, record.table_id, ctx.organization_id)
    table = await virtual_table_repo.get_table(
        db, record.table_id, organization_id=ctx.organization_id
    )
    return (
        board is not None
        and table is not None
        and table.archived_at is None
        and from_cells(board, record.values).status in {"planned", "in_progress"}
        and await board_allows(db, ctx, board, Perm.TABLES_EDIT)
    )
