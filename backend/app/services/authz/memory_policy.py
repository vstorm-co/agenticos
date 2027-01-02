"""Shared-memory writes that need a project row."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.repositories import project_repo
from app.services.authz.leftover_policy import memory_write_shared_org
from app.services.authz.types import (
    Decision,
    MemoryTarget,
    Principal,
    ProjectTarget,
    Reason,
)


async def may_write_shared_memory(
    db: AsyncSession, principal: Principal, target: MemoryTarget
) -> Decision:
    """Whether this principal may change organization or project memory."""
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if target.library == "project" or target.project_id is not None:
        if target.project_id is None:
            return Decision(Reason.NOT_ADMITTED)
        project = await project_repo.get(
            db, target.project_id, organization_id=target.organization_id
        )
        if project is None:
            return Decision(Reason.NOT_ADMITTED)
        from app.services.authz.engine import AuthorizationService
        from app.services.authz.list_reach import action_for

        action = action_for("project", Perm.PROJECTS_EDIT)
        assert action is not None
        return await AuthorizationService(db).authorize(
            principal,
            action,
            ProjectTarget(project_id=project.id, row=project),
        )
    return memory_write_shared_org(principal, target)
