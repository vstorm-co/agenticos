"""Who may open or change one conversation.

The same ways in `ConversationService._may_read` used: a room's members, then
quoted-room membership, then never a workflow origin, then a project's view,
then a routine's run-log, then owner, share, confirmed channel participation,
or a trigger log the caller may see. Writes stay the narrower set
`_may_write` used: a room member may add a turn, a share carries the write
only at `edit`, and participation writes only an ownerless thread.
App-admin bypass does not apply.
"""

from collections.abc import Collection, Iterable
from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.db.models.agent import Agent
from app.db.models.conversation import Conversation
from app.repositories import (
    agent_repo,
    agent_trigger_repo,
    conversation_member_repo,
    conversation_share_repo,
    project_repo,
    user_repo,
)
from app.repositories import organization as organization_repo
from app.repositories.conversation_member import sources_visible
from app.services.authz.list_reach import action_for
from app.services.authz.principals import PrincipalService
from app.services.authz.types import (
    Action,
    AgentTarget,
    ConversationTarget,
    Decision,
    Principal,
    ProjectTarget,
    Reason,
)


async def may_read_conversation(
    db: AsyncSession, principal: Principal, target: ConversationTarget
) -> Decision:
    """Whether `target.reader_id` may open this conversation."""
    del principal  # The reader and optional request context live on the target.
    conversation = target.row
    if conversation is None or conversation.id != target.conversation_id:
        return Decision(Reason.NOT_ADMITTED)
    user_id = target.reader_id
    ctx = target.ctx
    if getattr(conversation, "kind", "chat") == "room":
        allowed = await _in_room(db, conversation, user_id)
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
    if await conversation_member_repo.outside_quoted_rooms(db, conversation, user_id):
        return Decision(Reason.NOT_ADMITTED)
    if conversation.origin == "workflow":
        return Decision(Reason.NOT_ADMITTED)
    if getattr(conversation, "project_id", None) is not None:
        allowed = await project_allows(db, conversation, user_id, ctx, Perm.PROJECTS_VIEW)
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
    if conversation.origin == "routine":
        allowed = await may_read_trigger_log(db, conversation, ctx)
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
    owner = getattr(conversation, "user_id", None)
    if owner is not None and str(owner) == str(user_id):
        return Decision(Reason.ALLOWED)
    if await conversation_share_repo.get_share(db, conversation.id, user_id):
        return Decision(Reason.ALLOWED)
    from app.services.channels import membership as channel_membership

    if await channel_membership.confirms_participation(
        db, conversation_id=conversation.id, user_id=user_id
    ):
        return Decision(Reason.ALLOWED)
    allowed = await may_read_trigger_log(db, conversation, ctx)
    return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)


async def may_write_conversation(
    db: AsyncSession, principal: Principal, target: ConversationTarget
) -> Decision:
    """Whether `target.reader_id` may change this conversation.

    The room lock stays with the caller: a turn holds it through prompt and
    agent reservation, which is a write, not a second rule.
    """
    del principal
    conversation = target.row
    if conversation is None or conversation.id != target.conversation_id:
        return Decision(Reason.NOT_ADMITTED)
    user_id = target.reader_id
    ctx = target.ctx
    if conversation.origin in ("workflow", "routine"):
        return Decision(Reason.NOT_ADMITTED)
    if getattr(conversation, "kind", "chat") == "room":
        if not target.turn:
            return Decision(Reason.NOT_ADMITTED)
        allowed = (
            not conversation.is_archived
            and await organization_repo.rooms_enabled(db, conversation.organization_id)
            and await conversation_member_repo.current(
                db, conversation_id=conversation.id, user_id=user_id
            )
            is not None
        )
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
    if await conversation_member_repo.outside_quoted_rooms(db, conversation, user_id):
        return Decision(Reason.NOT_ADMITTED)

    owner = getattr(conversation, "user_id", None)
    if getattr(conversation, "project_id", None) is not None:
        if target.turn:
            allowed = await project_allows(db, conversation, user_id, ctx, Perm.PROJECTS_USE)
            return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
        if owner is None:
            allowed = await project_allows(db, conversation, user_id, ctx, Perm.PROJECTS_EDIT)
            return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
        allowed = str(owner) == str(user_id) and await project_allows(
            db, conversation, user_id, ctx, Perm.PROJECTS_VIEW
        )
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
    if owner is not None and str(owner) == str(user_id):
        return Decision(Reason.ALLOWED)
    share = await conversation_share_repo.get_share(db, conversation.id, user_id)
    if share is not None and share.permission == "edit":
        return Decision(Reason.ALLOWED)
    if owner is None:
        from app.services.channels import membership as channel_membership

        allowed = await channel_membership.confirms_participation(
            db, conversation_id=conversation.id, user_id=user_id
        )
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)
    return Decision(Reason.NOT_ADMITTED)


async def _in_room(db: AsyncSession, conversation: Conversation, user_id: UUID) -> bool:
    return (
        await organization_repo.rooms_enabled(db, conversation.organization_id)
        and await conversation_member_repo.get(db, conversation_id=conversation.id, user_id=user_id)
        is not None
    )


async def project_allows(
    db: AsyncSession,
    conversation: Conversation,
    user_id: UUID,
    ctx: Principal | None,
    perm: Perm,
) -> bool:
    """Whether the project this chat is in lets this person `perm` it."""
    project_id = getattr(conversation, "project_id", None)
    organization_id = getattr(conversation, "organization_id", None)
    if project_id is None or organization_id is None:
        return False
    return await project_permits(db, project_id, organization_id, user_id, ctx, perm)


async def project_permits(
    db: AsyncSession,
    project_id: UUID,
    organization_id: UUID,
    user_id: UUID,
    ctx: Principal | None,
    perm: Perm,
) -> bool:
    ctx = ctx or await _live_member_ctx(db, organization_id, user_id)
    if ctx is None:
        return False
    project = await project_repo.get(db, project_id, organization_id=organization_id)
    if project is None:
        return False
    action = action_for("project", perm)
    assert action is not None
    from app.services.authz.engine import AuthorizationService

    return (
        await AuthorizationService(db).authorize(
            ctx,
            action,
            ProjectTarget(project_id=project.id, row=project),
        )
    ).allowed


async def may_read_trigger_log(
    db: AsyncSession, conversation: Conversation, ctx: Principal | None
) -> bool:
    """Whether this conversation is a trigger's run-log the caller may see."""
    if ctx is None or not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
        return False
    trigger = await agent_trigger_repo.get_by_conversation_id(db, conversation.id)
    if trigger is None:
        return False
    agent = await agent_repo.get(db, trigger.agent_id, organization_id=conversation.organization_id)
    if agent is None:
        return False
    from app.services.authz.engine import AuthorizationService

    return (
        await AuthorizationService(db).authorize(
            ctx,
            Action.AGENTS_VIEW,
            AgentTarget(agent_id=agent.id, row=agent),
        )
    ).allowed


async def _live_member_ctx(
    db: AsyncSession, organization_id: UUID, user_id: UUID
) -> Principal | None:
    """Socket-style membership for a project chat read with no request context."""
    user = await user_repo.get_by_id(db, user_id)
    if user is None:
        return None
    return await PrincipalService(db).for_socket_member(organization_id=organization_id, user=user)


async def visible_project_ids_for(
    db: AsyncSession, principal: Principal | None, organization_id: UUID
) -> list[UUID]:
    """Projects whose chats this principal may see, as the list and search use."""
    if principal is None or not principal.active_member_role:
        return []
    from app.services.authz.engine import AuthorizationService

    query = project_repo.listing_select(organization_id=organization_id)
    query = await AuthorizationService(db).filter_query(principal, Action.PROJECTS_VIEW, query)
    result = await db.execute(query)
    return [project.id for project in result.scalars().all()]


def conversation_list_reach(
    user_id: UUID,
    participant_ids: Collection[UUID],
    project_ids: Collection[UUID],
    routine_clause: ColumnElement[bool] | None = None,
) -> ColumnElement[bool]:
    """Sidebar list reach: owner outside a project, confirmed participation,
    visible projects, and the reader's own routine logs. Shares stay on the
    shared-with-me list.
    """
    ways_in: list[ColumnElement[bool]] = [
        and_(Conversation.user_id == user_id, Conversation.project_id.is_(None))
    ]
    if participant_ids:
        ways_in.append(Conversation.id.in_(participant_ids))
    if project_ids:
        ways_in.append(Conversation.project_id.in_(project_ids))
    if routine_clause is not None:
        ways_in.append(routine_clause)
    return and_(
        or_(*ways_in),
        sources_visible(Conversation.source_room_ids, Conversation.organization_id, user_id),
    )


async def conversations_view_list_predicate(db: AsyncSession, principal: Principal):
    """List twin of today's sidebar reach, not of the open rule.

    The open rule also admits shares and other people's trigger logs. The
    sidebar does not. Keeping this predicate as the sidebar's keeps today's
    list.
    """
    from app.repositories import conversation_repo
    from app.services.authz.engine import AuthorizationService
    from app.services.authz.list_reach import Empty
    from app.services.channels import membership as channel_membership

    user_id = principal.user_id
    if user_id is None:
        return Empty
    organization_id = principal.organization_id
    participant_ids = await channel_membership.confirmed_participant_threads(
        db, user_id=user_id, organization_id=organization_id
    )
    project_ids = await visible_project_ids_for(db, principal, organization_id)
    routine_access = None
    if PrincipalService.holds(principal, Perm.RUNS_VIEW):
        visible_agents = select(Agent.id).where(Agent.organization_id == organization_id)
        visible_agents = await AuthorizationService(db).filter_query(
            principal, Action.AGENTS_VIEW, visible_agents
        )
        routine_access = conversation_repo.RoutineLogAccess(visible_agent_ids=visible_agents)
        routine_clause = conversation_repo._own_routine_log(user_id, routine_access)
    else:
        routine_clause = None
    return conversation_list_reach(user_id, participant_ids, project_ids, routine_clause)


async def conversations_search_list_predicate(db: AsyncSession, principal: Principal):
    """List twin of today's search reach. Trigger logs stay out."""
    from app.services.authz.list_reach import Empty

    if principal.user_id is None:
        return Empty
    return await conversation_search_reach(
        db, user_id=principal.user_id, organization_id=principal.organization_id
    )


async def conversations_list_list_predicate(db: AsyncSession, principal: Principal):
    """Sidebar list without routine logs: today's unmatched listing."""
    from app.services.authz.list_reach import Empty
    from app.services.channels import membership as channel_membership

    user_id = principal.user_id
    if user_id is None:
        return Empty
    organization_id = principal.organization_id
    participant_ids = await channel_membership.confirmed_participant_threads(
        db, user_id=user_id, organization_id=organization_id
    )
    project_ids = await visible_project_ids_for(db, principal, organization_id)
    return conversation_list_reach(user_id, participant_ids, project_ids, None)


async def conversations_unread_list_predicate(db: AsyncSession, principal: Principal):
    """Unread counts: this person's own console chats, as `count_unread_chats`."""
    from app.services.authz.list_reach import Empty

    del db
    user_id = principal.user_id
    if user_id is None:
        return Empty
    return conversation_list_reach(user_id, (), (), None)


async def conversations_continue_list_predicate(db: AsyncSession, principal: Principal):
    """Waiting questions: list reach plus an edit share, on usable projects."""
    from sqlalchemy import and_, or_, select

    from app.db.models.conversation_share import ConversationShare
    from app.services.authz.engine import AuthorizationService
    from app.services.authz.list_reach import Empty
    from app.services.channels import membership as channel_membership

    user_id = principal.user_id
    if user_id is None:
        return Empty
    organization_id = principal.organization_id
    participant_ids = await channel_membership.confirmed_participant_threads(
        db, user_id=user_id, organization_id=organization_id
    )
    readable = await visible_project_ids_for(db, principal, organization_id)
    projects = await project_repo.get_many(db, readable, organization_id=organization_id)
    usable = await AuthorizationService(db).accessible_ids(
        principal, Action.PROJECTS_USE, list(projects)
    )
    edit_share = (
        select(ConversationShare.id)
        .where(
            ConversationShare.conversation_id == Conversation.id,
            ConversationShare.shared_with == user_id,
            ConversationShare.permission == "edit",
        )
        .correlate(Conversation)
        .exists()
    )
    return or_(
        conversation_list_reach(user_id, participant_ids, usable, None),
        and_(Conversation.project_id.is_(None), edit_share),
    )


async def conversation_search_reach(
    db: AsyncSession, *, user_id: UUID, organization_id: UUID
) -> ColumnElement[bool]:
    """Search reach: owner, share, confirmed participation, project, room.

    Trigger logs stay out, as they do today: an agent searching on a person's
    behalf carries no `runs:view` of theirs.
    """
    from app.repositories import conversation_search as search_repo
    from app.services.channels import membership as channel_membership

    participant_ids = await channel_membership.confirmed_participant_threads(
        db, user_id=user_id, organization_id=organization_id
    )
    ctx = await PrincipalService(db).for_tool_member(
        organization_id=organization_id, user_id=user_id
    )
    project_ids = await visible_project_ids_for(db, ctx, organization_id)
    return search_repo.readable_by(user_id, participant_ids, project_ids)


async def accessible_conversation_ids(
    db: AsyncSession, principal: Principal, rows: Iterable[Conversation]
) -> set[UUID]:
    """Notification batch: today's `visible_conversation_ids` answers."""
    if principal.user_id is None or principal.organization_id is None:
        return set()
    rows = list(rows)
    if not rows:
        return set()
    from app.repositories import conversation_repo
    from app.services.channels import membership as channel_membership

    shares = await conversation_share_repo.share_permissions(
        db, user_id=principal.user_id, conversation_ids=[row.id for row in rows]
    )
    projects = (
        set(await visible_project_ids_for(db, principal, principal.organization_id))
        if any(row.project_id is not None for row in rows)
        else set()
    )
    room_ids = [row.id for row in rows if row.kind == "room"]
    rooms = (
        await conversation_member_repo.roles_of(
            db, user_id=principal.user_id, conversation_ids=room_ids
        )
        if room_ids and await organization_repo.rooms_enabled(db, principal.organization_id)
        else {}
    )
    visible: set[UUID] = set()
    remaining: list[Conversation] = []
    for row in rows:
        if row.kind == "room":
            if row.id in rooms:
                visible.add(row.id)
            continue
        if row.origin == "workflow" or await conversation_member_repo.outside_quoted_rooms(
            db, row, principal.user_id
        ):
            continue
        if row.project_id is not None:
            if row.project_id in projects:
                visible.add(row.id)
        elif row.user_id == principal.user_id or row.id in shares:
            visible.add(row.id)
        else:
            remaining.append(row)
    channels = (
        await conversation_repo.channel_thread_ids(db, [row.id for row in remaining])
        if remaining
        else set()
    )
    ownerless = [row.id for row in remaining if row.user_id is None]
    triggers = await conversation_repo.trigger_log_ids(db, ownerless) if ownerless else set()
    for row in remaining:
        if (
            row.id in channels
            and await channel_membership.confirms_participation(
                db, conversation_id=row.id, user_id=principal.user_id
            )
        ) or (row.id in triggers and await may_read_trigger_log(db, row, principal)):
            visible.add(row.id)
    return visible
