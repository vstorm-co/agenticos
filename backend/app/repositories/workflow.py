"""Workflow registry repository (PostgreSQL async).

Mirrors `app.repositories.agent`: `Workflow` rows are read and written plainly,
`WorkflowVersion` rows are only ever created and read - there is no
`update_version`, which is what makes a published graph immutable a structural
fact rather than a convention every caller has to remember.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import ColumnElement, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.resource_icons import ResourceIconName
from app.db.models.resource_grant import Visibility
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion


async def get(db: AsyncSession, workflow_id: UUID, *, organization_id: UUID) -> Workflow | None:
    result = await db.execute(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.organization_id == organization_id
        )
    )
    return result.scalar_one_or_none()


async def get_by_ids(
    db: AsyncSession, workflow_ids: Sequence[UUID], *, organization_id: UUID
) -> list[Workflow]:
    """The workflows among `workflow_ids` that belong to the organization."""
    if not workflow_ids:
        return []
    result = await db.execute(
        select(Workflow).where(
            Workflow.id.in_(workflow_ids), Workflow.organization_id == organization_id
        )
    )
    return list(result.scalars())


async def get_for_update(
    db: AsyncSession, workflow_id: UUID, *, organization_id: UUID
) -> Workflow | None:
    """The workflow, row-locked - taken before comparing `draft_revision`."""
    result = await db.execute(
        select(Workflow)
        .where(Workflow.id == workflow_id, Workflow.organization_id == organization_id)
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def list_by_name(db: AsyncSession, name: str, *, organization_id: UUID) -> list[Workflow]:
    """The organization's workflows with exactly this name."""
    result = await db.execute(
        select(Workflow).where(Workflow.name == name, Workflow.organization_id == organization_id)
    )
    return list(result.scalars())


async def get_by_slug(db: AsyncSession, slug: str, *, organization_id: UUID) -> Workflow | None:
    result = await db.execute(
        select(Workflow).where(Workflow.slug == slug, Workflow.organization_id == organization_id)
    )
    return result.scalar_one_or_none()


async def slugs_with_prefix(db: AsyncSession, prefix: str, *, organization_id: UUID) -> set[str]:
    """Every taken slug in the org equal to `prefix` or of the form `prefix-<suffix>`.

    Lets `create` pick a collision-free handle in one query instead of probing
    one numbered candidate at a time. A slug is `[a-z0-9-]` only, so `prefix`
    carries no `LIKE` wildcard to escape.
    """
    result = await db.execute(
        select(Workflow.slug).where(
            Workflow.organization_id == organization_id,
            or_(Workflow.slug == prefix, Workflow.slug.like(f"{prefix}-%")),
        )
    )
    return set(result.scalars().all())


def visible_to(*, user_id: UUID, shared_ids: list[UUID]) -> ColumnElement[bool]:
    """The workflows a caller whose role does not reach them all may see.

    Their own, the organization-visible ones, and those shared with them - the
    one definition `list_visible` and the run listing both filter by, so the
    two cannot disagree about which workflows a caller can see.
    """
    return or_(
        Workflow.owner_user_id == user_id,
        Workflow.visibility == Visibility.ORG.value,
        Workflow.id.in_(shared_ids) if shared_ids else false(),
    )


async def list_visible(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    only_ids: list[UUID] | None = None,
    skip: int,
    limit: int,
) -> tuple[list[Workflow], int]:
    """The workflows this caller may see: their own, org-visible ones and those shared.

    `see_all=True` when the role scope already reaches every workflow, in
    which case `shared_ids` is not consulted - the same contract
    `app.services.access.visible_resource_ids` documents for every other
    resource type.
    """
    where = [Workflow.organization_id == organization_id]
    if not see_all:
        where.append(visible_to(user_id=user_id, shared_ids=shared_ids))
    if only_ids is not None:
        where.append(Workflow.id.in_(only_ids))
    total = await db.scalar(select(func.count()).select_from(Workflow).where(*where)) or 0
    result = await db.execute(
        select(Workflow)
        .where(*where)
        .order_by(Workflow.created_at.desc(), Workflow.id)
        .offset(skip)
        .limit(limit)
    )
    return list(result.scalars().all()), total


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    slug: str,
    name: str,
    description: str | None,
    owner_user_id: UUID | None,
    created_by_user_id: UUID | None,
    visibility: str,
    icon: ResourceIconName | None = None,
    tags: list[str] | None = None,
) -> Workflow:
    workflow = Workflow(
        organization_id=organization_id,
        slug=slug,
        name=name,
        description=description,
        icon=icon,
        owner_user_id=owner_user_id,
        created_by_user_id=created_by_user_id,
        visibility=visibility,
        tags=tags or [],
    )
    db.add(workflow)
    await db.flush()
    await db.refresh(workflow)
    return workflow


async def update(db: AsyncSession, *, workflow: Workflow, update_data: dict) -> Workflow:
    for field, value in update_data.items():
        setattr(workflow, field, value)
    db.add(workflow)
    await db.flush()
    await db.refresh(workflow)
    return workflow


async def delete(db: AsyncSession, workflow: Workflow) -> None:
    """Delete the workflow; its versions, runs, triggers and approvals go with it by cascade."""
    await db.delete(workflow)
    await db.flush()


async def next_version_number(db: AsyncSession, *, workflow_id: UUID) -> int:
    """The next version number for a workflow, starting at 1."""
    current = await db.scalar(
        select(func.max(WorkflowVersion.version)).where(WorkflowVersion.workflow_id == workflow_id)
    )
    return (current or 0) + 1


async def create_version(
    db: AsyncSession,
    *,
    workflow_id: UUID,
    organization_id: UUID,
    version: int,
    graph: dict,
    note: str | None,
    published_by_user_id: UUID | None,
    budget_limit: object | None,
) -> WorkflowVersion:
    row = WorkflowVersion(
        workflow_id=workflow_id,
        organization_id=organization_id,
        version=version,
        graph=graph,
        note=note,
        published_by_user_id=published_by_user_id,
        budget_limit=budget_limit,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def get_version(
    db: AsyncSession, version_id: UUID, *, organization_id: UUID
) -> WorkflowVersion | None:
    result = await db.execute(
        select(WorkflowVersion).where(
            WorkflowVersion.id == version_id,
            WorkflowVersion.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def list_versions(
    db: AsyncSession,
    *,
    workflow_id: UUID,
    organization_id: UUID,
    before: int | None = None,
    limit: int = 50,
) -> list[WorkflowVersion]:
    """A bounded metadata page; graphs are forbidden from lazy-loading here."""
    query = (
        select(WorkflowVersion)
        .options(
            load_only(
                WorkflowVersion.id,
                WorkflowVersion.version,
                WorkflowVersion.note,
                WorkflowVersion.published_by_user_id,
                WorkflowVersion.budget_limit,
                WorkflowVersion.created_at,
                raiseload=True,
            )
        )
        .where(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.organization_id == organization_id,
        )
        .order_by(WorkflowVersion.version.desc())
        .limit(limit + 1)
    )
    if before is not None:
        query = query.where(WorkflowVersion.version < before)
    result = await db.execute(query)
    return list(result.scalars().all())


async def list_runnable_versions(
    db: AsyncSession, *, organization_id: UUID
) -> list[tuple[Workflow, WorkflowVersion]]:
    """Each live workflow with the published version it runs.

    What a table change must not break: an archived workflow runs nothing, and a
    superseded version is kept for its history, not run - only the version a
    workflow currently points at can still start.
    """
    result = await db.execute(
        select(Workflow, WorkflowVersion)
        .join(WorkflowVersion, WorkflowVersion.id == Workflow.current_version_id)
        .where(
            Workflow.organization_id == organization_id,
            Workflow.status != WorkflowStatus.ARCHIVED.value,
        )
    )
    return [(workflow, version) for workflow, version in result.all()]


async def calling_agent(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> list[Workflow]:
    """Workflows not archived whose served version has an `agent.run` step on `agent_id`."""
    step = {
        "nodes": [{"definition_id": "agent.run", "config": {"agent": {"agent_id": str(agent_id)}}}]
    }
    result = await db.execute(
        select(Workflow)
        .join(WorkflowVersion, WorkflowVersion.id == Workflow.current_version_id)
        .where(
            Workflow.organization_id == organization_id,
            Workflow.status != WorkflowStatus.ARCHIVED.value,
            WorkflowVersion.graph.contains(step),
        )
        .order_by(Workflow.name)
    )
    return list(result.scalars().all())


async def count_published_calling_mcp(
    db: AsyncSession, *, organization_id: UUID, connection_id: UUID
) -> int:
    """Published workflows whose served version has an `mcp.call` step on `connection_id`."""
    step = {
        "nodes": [{"definition_id": "mcp.call", "config": {"connection_id": str(connection_id)}}]
    }
    result = await db.execute(
        select(func.count())
        .select_from(Workflow)
        .join(WorkflowVersion, WorkflowVersion.id == Workflow.current_version_id)
        .where(
            Workflow.organization_id == organization_id,
            Workflow.status == WorkflowStatus.PUBLISHED.value,
            WorkflowVersion.graph.contains(step),
        )
    )
    return int(result.scalar_one())
