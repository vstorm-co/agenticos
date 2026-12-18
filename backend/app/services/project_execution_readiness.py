"""Read-only project command readiness; permission checks precede provider diagnostics."""

from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.sandbox._identity import WorkspaceIdentity
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.project import Project
from app.schemas.project import ProjectExecutionReadiness
from app.services.agent_registry import AgentRegistryService
from app.services.authz import Action, AuthorizationService, PrincipalService, ProjectTarget
from app.services.conversation import ConversationService
from app.services.project import ProjectService
from app.services.sandbox_connection import SandboxConnectionService
from app.services.sandbox_workspace import SandboxWorkspaceService, sandbox_config


async def _authorized(
    db: AsyncSession,
    ctx: AuthContext,
    project: Project,
    perm: Perm = Perm.PROJECTS_USE,
    **_: object,
) -> bool:
    decision = await AuthorizationService(db).authorize(
        PrincipalService.context_facts(ctx),
        Action.PROJECTS_USE,
        ProjectTarget(project_id=project.id, row=project),
    )
    return decision.allowed


class ProjectExecutionReadinessService:
    """Inspect selected agent configuration without opening workspaces or issuing leases."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def check(
        self,
        ctx: AuthContext,
        project_id: UUID,
        agent_id: UUID,
        *,
        conversation_id: UUID | None = None,
    ) -> ProjectExecutionReadiness:
        project = await ProjectService(self.db).get(ctx, project_id)
        if not await _authorized(self.db, ctx, project, Perm.PROJECTS_USE):
            raise AuthorizationError(
                message="You can see this project but not work in it", details={}
            )
        if conversation_id is not None:
            if ctx.user_id is None:
                raise NotFoundError(message="Conversation not found", details={})
            conversation = await ConversationService(self.db).get_conversation(
                conversation_id,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                include_favourite=False,
                ctx=ctx,
            )
            if conversation.project_id != project_id:
                raise NotFoundError(message="Conversation not found", details={})
        agent, spec, _ = await AgentRegistryService(self.db).get_runnable_spec(ctx, agent_id)
        config = sandbox_config(spec)
        if config is None or config.backend != "service" or not config.include_execute:
            return ProjectExecutionReadiness(status="files_only")
        if config.session_scope not in ("conversation", "run"):
            return ProjectExecutionReadiness(status="private_workspace_required")
        connections = SandboxConnectionService(self.db)
        try:
            resolved = await connections.resolve(ctx, config.connection_id, ensure_default=False)
            status = await connections.project_filesystem_status(resolved)
        except BadRequestError, NotFoundError, ValidationError:
            return ProjectExecutionReadiness(status="connection_unavailable")
        if status in ("ready", "transport_unchecked") and not await SandboxWorkspaceService(
            self.db
        ).retained_project_mount_available(
            WorkspaceIdentity(
                organization_id=ctx.organization_id,
                agent_id=agent.id,
                run_id=None,
                conversation_id=conversation_id,
                user_id=str(ctx.user_id) if ctx.user_id is not None else None,
            ),
            config,
            resolved,
        ):
            status = "new_conversation_required"
        return ProjectExecutionReadiness(status=status)
