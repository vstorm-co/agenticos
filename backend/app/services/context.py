"""Context files - an organization's standing context, stored in the database.

A context file is a piece of standing knowledge written once and attached to
many agents: a glossary, a brand voice, an escalation matrix. This module owns
storage and access; turning context files into something a run reads - injected
into the instructions or exposed through a tool - is the context *capability*.
"""

import logging
from collections.abc import Mapping
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.context import ContextBody, ContextConfig
from app.core.audit import record_audit
from app.core.exceptions import AlreadyExistsError, NotFoundError
from app.core.excerpt import excerpt
from app.core.permissions import Perm
from app.db.models.context import ContextFile
from app.db.models.resource_grant import Visibility
from app.db.updates import writable
from app.repositories import context_repo, resource_grant_repo
from app.repositories.context import ContextSort
from app.schemas.context import (
    ContextFileList,
    ContextFileRead,
    ContextFileSummary,
    ContextFileUpdate,
    ContextModeLiteral,
)
from app.services.access import CONTEXT
from app.services.artifact_scan import ScannedPart, is_markdown, scan_off_loop
from app.services.authz import (
    Action,
    AuthorizationService,
    ContextTarget,
    Principal,
    PrincipalService,
)
from app.services.authz.list_reach import action_for
from app.services.resource_usage import agents_using, groups_sharing, shared_with_group
from app.services.sharing import SharingService

logger = logging.getLogger(__name__)


async def _authorized(db, ctx, file, perm) -> bool:
    action = action_for(CONTEXT.key, perm)
    if action is None:
        raise ValueError(f"No authz action mapped for context {perm}")
    principal = ctx
    decision = await AuthorizationService(db).authorize(
        principal, action, ContextTarget(context_id=file.id, row=file)
    )
    return decision.allowed


def _summary(file: ContextFile) -> ContextFileSummary:
    """A context file as the listing shows it - a byte count and an excerpt, never the body."""
    return ContextFileSummary(
        id=file.id,
        name=file.name,
        description=file.description,
        format=file.format,
        mode=cast(ContextModeLiteral, file.mode),
        enabled=file.enabled,
        visibility=file.visibility,
        size_bytes=len(file.content.encode("utf-8")),
        excerpt=excerpt(file.content),
    )


class ContextService:
    """Manage an organization's context files."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(
        self, ctx: Principal, context_id: UUID, *, perm: Perm = Perm.CONTEXT_VIEW
    ) -> ContextFile:
        file = await context_repo.get(self.db, context_id, organization_id=ctx.organization_id)
        if file is None:
            raise NotFoundError(
                message="Context file not found", details={"context_id": str(context_id)}
            )
        if not await _authorized(self.db, ctx, file, perm):
            # 404, not 403: whether a private file exists is itself something the
            # caller may not learn.
            raise NotFoundError(
                message="Context file not found", details={"context_id": str(context_id)}
            )
        return file

    async def read(self, ctx: Principal, file: ContextFile) -> ContextFileRead:
        """A context file as its page reads it, warned of flagged text if the caller may edit it."""
        read = ContextFileRead.model_validate(file)
        if not await _authorized(self.db, ctx, file, Perm.CONTEXT_EDIT):
            return read
        parts = [
            ScannedPart("description", file.description or ""),
            ScannedPart("content", file.content, markdown=is_markdown(file.format)),
        ]
        return read.model_copy(update={"scan": await scan_off_loop(parts)})

    async def list_context(
        self,
        ctx: Principal,
        *,
        shared_with_me: bool = False,
        search: str | None = None,
        group_id: UUID | None = None,
        sort: ContextSort = "name",
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[ContextFile], int]:
        """A page of the context files this caller may see, and the total.

        Scoped like every shared resource: a role that reaches the whole
        organization lists everything, anyone else lists their own files, the
        org-visible ones and those explicitly shared with them - the same set
        authorize admits one row at a time. `group_id` narrows to
        the files shared with one group.
        """
        if ctx.is_anonymous:
            return [], 0
        principal = ctx
        shared_org_ids: list[UUID] = []
        if shared_with_me:
            # Product narrowing: org-visible or granted, never the caller's own.
            shared_org_ids = await resource_grant_repo.list_shared_ids(
                self.db,
                organization_id=ctx.organization_id,
                subject_user_id=ctx.subject_id,
                resource_type=CONTEXT.key,
            )
        q = context_repo.listing_select(
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            shared_with_me=shared_with_me,
            shared_org_ids=shared_org_ids,
            search=search,
            only_ids=await shared_with_group(
                self.db, ctx, resource_type=CONTEXT, group_id=group_id
            ),
            sort=sort,
        )
        q = await AuthorizationService(self.db).filter_query(principal, Action.CONTEXT_VIEW, q)
        return await context_repo.page_listing(self.db, q, skip=skip, limit=limit)

    async def list_readable(
        self,
        ctx: Principal,
        *,
        shared_with_me: bool = False,
        search: str | None = None,
        group_id: UUID | None = None,
        sort: ContextSort = "name",
        skip: int = 0,
        limit: int = 50,
    ) -> ContextFileList:
        """The listing: a page of files and the unpaged total the pager needs."""
        items, total = await self.list_context(
            ctx,
            shared_with_me=shared_with_me,
            search=search,
            group_id=group_id,
            sort=sort,
            skip=skip,
            limit=limit,
        )
        used = await agents_using(
            self.db, ctx, field="context_ids", resource_ids=[file.id for file in items]
        )
        groups = await groups_sharing(
            self.db, ctx, resource_type=CONTEXT, resource_ids=[file.id for file in items]
        )
        editable = await AuthorizationService(self.db).accessible_ids(
            ctx, Action.CONTEXT_EDIT, items
        )
        return ContextFileList(
            items=[
                _summary(file).model_copy(
                    update={
                        "used_by": used[file.id],
                        "shared_groups": groups[file.id],
                        "can_edit": file.id in editable,
                    }
                )
                for file in items
            ],
            total=total,
        )

    async def resolve_for_agent(
        self,
        ctx: Principal,
        context_ids: list[UUID],
        *,
        projected: Mapping[UUID, ContextBody] | None = None,
        config: ContextConfig | None = None,
    ) -> list[ContextFile]:
        """The enabled context files an agent is bound to.

        Scoped to the run's organization and **not** to the runner's own access,
        the same rule skills, collections and delegates follow: the binding is
        checked once, against the publisher, when the agent is published, and the
        agent then reads it for everyone who may run it. See `_context_problems`
        in `app/services/agent_registry.py`.

        Re-checking here would break the surfaces this platform exists to serve -
        an API key, an embedded widget and a channel message all run without a
        subject, and authorize refuses every one of them - and would make
        an agent's instructions change with who asked. A file deleted or disabled
        after publish is skipped rather than failing the run: the agent is less
        capable, not broken. Order is preserved so injection order is the order
        the spec bound them in.
        """
        if not context_ids:
            return []
        virtual = {
            key: body
            for key, body in (projected or {}).items()
            if body.name is not None and key in context_ids
        }
        found = await context_repo.get_many(
            self.db,
            [key for key in context_ids if key not in virtual],
            organization_id=ctx.organization_id,
        )
        resolved = []
        for context_id in context_ids:
            body = virtual.get(context_id)
            file = (
                ContextFile(
                    id=context_id,
                    organization_id=ctx.organization_id,
                    owner_user_id=ctx.user_id,
                    visibility=Visibility.PRIVATE.value,
                    name=body.name,
                    description=body.description,
                    content=body.content,
                    format="md",
                    mode="inject",
                    enabled=True,
                )
                if body is not None
                else found.get(context_id)
            )
            setting = config.file_settings.get(context_id) if config is not None else None
            if file is None or not (setting.enabled if setting is not None else file.enabled):
                logger.warning(
                    "Agent references context file %s which is disabled, deleted, or not org %s's",
                    context_id,
                    ctx.organization_id,
                )
                continue
            resolved.append(file)
        return resolved

    async def create(
        self,
        ctx: Principal,
        *,
        name: str,
        description: str | None,
        content: str,
        content_format: str = "md",
        mode: str = "inject",
        visibility: Visibility = Visibility.PRIVATE,
        group_ids: list[UUID] | None = None,
        user_ids: list[UUID] | None = None,
    ) -> ContextFile:
        """Create a context file.

        Raises:
            AlreadyExistsError: If the name is taken. The name is how the `link`
                tool and a person refer to a file, so two with one name is an
                ambiguity nothing can resolve.
        """
        if await context_repo.get_by_name(self.db, name, organization_id=ctx.organization_id):
            raise AlreadyExistsError(
                message=(
                    f"A context file named '{name}' already exists. Choose a different name, or "
                    "open the existing file and edit it, which reaches every agent bound to it."
                ),
                details={"name": name},
            )
        file = await context_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            name=name,
            description=description,
            content=content,
            content_format=content_format,
            mode=mode,
            visibility=visibility.value,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="context.created",
            target_type="context",
            target_id=str(file.id),
            details={"name": name, "mode": mode},
        )
        if group_ids or user_ids:
            await SharingService(self.db).restrict_to(
                ctx,
                file,
                resource_type=CONTEXT,
                group_ids=group_ids or [],
                user_ids=user_ids or [],
            )
        return file

    async def update(
        self, ctx: Principal, context_id: UUID, data: ContextFileUpdate
    ) -> ContextFile:
        """Edit a context file. Every agent bound to it is current on the next run.

        A file has no draft: what bound agents read changes at once, so the eval
        suites watching for that change are queued.
        """
        file = await self.get(ctx, context_id, perm=Perm.CONTEXT_EDIT)
        update_data = writable(data, over=ContextFile)
        updated = await context_repo.update(self.db, file=file, update_data=update_data)
        if update_data:
            await self._changed(file)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="context.updated",
            target_type="context",
            target_id=str(file.id),
            # The submitted body is not echoed - an edit to a run's standing
            # context is worth attributing, the content of it is not audit data.
            details={"name": file.name, "fields": sorted(update_data)},
        )
        return updated

    async def _changed(self, file: ContextFile) -> None:
        """Queue the eval suites of the agents that read this file."""
        from app.services.eval_suite import EvalSuiteService

        await EvalSuiteService(self.db).dependency_changed(
            organization_id=file.organization_id, kind="context", resource_id=file.id
        )

    async def delete(self, ctx: Principal, context_id: UUID) -> None:
        file = await self.get(ctx, context_id, perm=Perm.CONTEXT_EDIT)
        await resource_grant_repo.delete_for_resource(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=CONTEXT.key,
            resource_id=file.id,
        )
        await context_repo.delete(self.db, file)
        # The agents that bound it now run without it.
        await self._changed(file)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="context.deleted",
            target_type="context",
            target_id=str(context_id),
        )
