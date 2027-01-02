"""Row read for one agent workspace.

Listing is a different reach (`workspaces:list`): a conversation workspace is
opened through the conversation, while the listing hides colleagues' chats even
from an operator. Keep the two apart.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import Perm
from app.db.models.agent_workspace import AgentWorkspace
from app.repositories import agent_workspace as workspace_repo
from app.repositories import coding_account as coding_account_repo
from app.repositories import project as project_repo
from app.services.authz.types import (
    Action,
    Decision,
    Principal,
    ProjectTarget,
    Reason,
    WorkspaceTarget,
)


async def may_read_workspace(
    db: AsyncSession, principal: Principal, target: WorkspaceTarget
) -> Decision:
    """Whether this caller reaches one workspace by id."""
    row = target.row
    if (
        row is None
        or row.id != target.workspace_id
        or target.organization_id != principal.organization_id
    ):
        return Decision(Reason.NOT_ADMITTED)
    if await _may_read(db, principal, row):
        return Decision(Reason.ALLOWED)
    return Decision(Reason.NOT_ADMITTED)


async def _may_read(db: AsyncSession, ctx: Principal, row: AgentWorkspace) -> bool:
    if row.coding_account_id is not None:
        return (
            ctx.user_id is not None
            and await coding_account_repo.get(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                account_id=row.coding_account_id,
            )
            is not None
        )
    if row.project_id is not None:
        if row.recovery_of_id is None:
            return False
        project = await project_repo.get(db, row.project_id, organization_id=ctx.organization_id)
        if project is None:
            return False
        from app.services.authz.engine import AuthorizationService

        authz = AuthorizationService(db)
        viewed = await authz.authorize(
            ctx,
            Action.PROJECTS_VIEW,
            ProjectTarget(project_id=project.id, row=project),
        )
        used = await authz.authorize(
            ctx,
            Action.PROJECTS_USE,
            ProjectTarget(project_id=project.id, row=project),
        )
        return viewed.allowed and used.allowed
    if row.scope == "conversation" and row.conversation_id is not None:
        from app.services.conversation import ConversationService

        try:
            await ConversationService(db).get_conversation(
                row.conversation_id,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                include_messages=False,
                include_favourite=False,
                ctx=ctx,
            )
        except NotFoundError, AuthorizationError:
            return False
        return True
    from app.services.authz.principals import PrincipalService

    if PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE):
        return True
    from app.services.authz.engine import AuthorizationService

    query = workspace_repo.listing_select(organization_id=ctx.organization_id)
    query = await AuthorizationService(db).filter_query(ctx, Action.WORKSPACES_LIST, query)
    visible = await workspace_repo.list_for_reader(db, query)
    return any(candidate.id == row.id for candidate in visible)
