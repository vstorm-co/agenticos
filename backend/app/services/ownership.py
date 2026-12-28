"""Handing an agent, a workflow, a knowledge base, a skill or a dataset to another member.

The owner (`owner_user_id`) is who a row belongs to: a role that reaches only its own rows
reaches the ones it owns, and a private row is private to its owner. Ownership changes by a
deliberate act of the current owner, or of anyone whose role edits every row of that kind
(scope `ALL`, an Owner or Admin by default) - never through a grant to edit the row, because
handing it away is not an edit of it. Nobody impersonating somebody else hands anything over.

The new owner must be an active member of the row's organization whose role may edit that
kind of thing at all; otherwise they would own something they cannot open. The switch is
immediate. The new owner's own grant on the row goes, since owning it covers it, and the
previous owner, while still a member, keeps an `edit` grant only when asked to. Credentials never move: a key, a
connected account or a personal connection belongs to a person, not to what they own.

Routines and eval suites change hands through their own services, with the rules here and
their own (:meth:`AgentTriggerService.transfer_owner`, :meth:`EvalSuiteService.transfer_owner`).
Pages have their own flow in :mod:`app.services.artifact_ownership`.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator, record_audit
from app.core.exceptions import AuthorizationError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm, Scope
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import GrantLevel
from app.repositories import member_repo, resource_grant_repo
from app.services.access import (
    AGENT,
    COLLECTION,
    DATASET,
    SKILL,
    WORKFLOW,
    OwnedResource,
    ResourceType,
)
from app.services.authz import PrincipalService
from app.services.notifications import NotificationService, OwnedKind

TRANSFERABLE: frozenset[str] = frozenset(
    kind.key for kind in (AGENT, COLLECTION, SKILL, WORKFLOW, DATASET)
)
"""The shareable kinds whose owner the generic sharing routes can change."""


@dataclass(frozen=True)
class OwnerChange:
    """What a transfer did, for the audit entry, the notification and the caller."""

    previous_owner_id: UUID | None
    new_owner_id: UUID
    kept_previous_owner: bool
    recipient_grant_removed: bool


def may_transfer(ctx: AuthContext, *, owner_user_id: UUID | None, edit: Perm) -> bool:
    """Whether `ctx` may hand a row to someone else: its owner, or `edit` at scope `ALL`.

    A role-scope check, not `resolve_access`: a grant to edit the row does not pass. A
    session somebody is impersonating never passes, nor a key not issued for `edit`.
    """
    if (
        ctx.user_id is None
        or current_impersonator() is not None
        or not PrincipalService.key_allows(ctx, edit)
    ):
        return False
    return ctx.user_id == owner_user_id or PrincipalService.scope_for(ctx, edit) is Scope.ALL


def require_may_transfer(
    ctx: AuthContext, *, owner_user_id: UUID | None, edit: Perm, resource_id: UUID
) -> None:
    """Raise unless :func:`may_transfer`."""
    if not may_transfer(ctx, owner_user_id=owner_user_id, edit=edit):
        raise AuthorizationError(
            message=(
                "Only its owner, or an Owner or Admin, signed in as themselves, can change "
                "who owns this."
            ),
            details={"resource_id": resource_id},
        )


async def recipient_context(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    current_owner_id: UUID | None,
    edit: Perm,
) -> AuthContext:
    """The new owner as the member they are now, held to what owning the row takes.

    Raises:
        BadRequestError: They own it already, are not an active member of the
            organization, or their role cannot edit this kind of thing at all.
    """
    if user_id == current_owner_id:
        raise refused_field("user_id", "That member already owns this.")
    recipient = await PrincipalService(db).for_member(
        organization_id=organization_id, user_id=user_id
    )
    if recipient is None:
        raise refused_field(
            "user_id", "The new owner must be an active member of this organization."
        )
    if not PrincipalService.holds(recipient, edit):
        raise refused_field("user_id", "Their role can't manage this kind of thing.")
    return recipient


async def record_owner_change(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    target_type: str,
    target_id: UUID,
    change: OwnerChange,
    extra: dict[str, bool] | None = None,
) -> None:
    """Audit `resource.owner_changed`, ids and flags only."""
    await record_audit(
        db,
        actor_user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        action="resource.owner_changed",
        target_type=target_type,
        target_id=str(target_id),
        details={
            "from": str(change.previous_owner_id) if change.previous_owner_id else None,
            "to": str(change.new_owner_id),
            "by": str(ctx.user_id),
            "kept_previous_owner": change.kept_previous_owner,
            "recipient_grant_removed": change.recipient_grant_removed,
            **(extra or {}),
        },
    )


async def notify_owner_change(
    db: AsyncSession,
    ctx: AuthContext,
    change: OwnerChange,
    *,
    kind: OwnedKind,
    resource_id: UUID,
    name: str,
    path: str,
    paused: bool = False,
) -> None:
    """Tell the new and the previous owner, never the caller who moved it."""
    assert ctx.user_id is not None  # `may_transfer` held
    await NotificationService(db).resource_owner_changed(
        organization_id=ctx.organization_id,
        resource_kind=kind,
        resource_id=resource_id,
        resource_name=name,
        path=path,
        previous_owner_id=change.previous_owner_id,
        new_owner_id=change.new_owner_id,
        by_user_id=ctx.user_id,
        paused=paused,
    )


async def transfer(
    db: AsyncSession,
    ctx: AuthContext,
    resource: OwnedResource,
    *,
    resource_type: ResourceType,
    to_user_id: UUID,
    keep_previous_owner: bool,
) -> OwnerChange:
    """Make `to_user_id` the owner of a row the caller has loaded.

    The caller's right is checked again on the locked row, since a concurrent transfer may
    have made someone else the owner meanwhile. Audited `resource.owner_changed`.

    Raises:
        AuthorizationError: The caller may not change who owns it.
        BadRequestError: The kind cannot change hands, the row is a personal knowledge
            base, or the new owner does not qualify (:func:`recipient_context`).
    """
    if resource_type.key not in TRANSFERABLE:
        raise refused_field("user_id", "This kind of thing can't change hands.")
    await db.refresh(resource, with_for_update=True)
    require_may_transfer(
        ctx, owner_user_id=resource.owner_user_id, edit=resource_type.edit, resource_id=resource.id
    )
    if isinstance(resource, KnowledgeBase) and resource.scope == KBScope.PERSONAL.value:
        raise refused_field("user_id", "A personal knowledge base stays with its owner.")
    organization_id = ctx.organization_id
    await recipient_context(
        db,
        organization_id=organization_id,
        user_id=to_user_id,
        current_owner_id=resource.owner_user_id,
        edit=resource_type.edit,
    )
    previous = resource.owner_user_id
    resource.owner_user_id = to_user_id
    db.add(resource)
    await db.flush()
    removed = await resource_grant_repo.revoke(
        db,
        organization_id=organization_id,
        subject_user_id=to_user_id,
        resource_type=resource_type.key,
        resource_id=resource.id,
    )
    kept = (
        keep_previous_owner
        and previous is not None
        and await member_repo.get_active(db, organization_id=organization_id, user_id=previous)
        is not None
    )
    if kept:
        assert previous is not None
        await resource_grant_repo.upsert(
            db,
            organization_id=organization_id,
            subject_user_id=previous,
            resource_type=resource_type.key,
            resource_id=resource.id,
            level=GrantLevel.EDIT,
            created_by_user_id=ctx.user_id,
        )
    change = OwnerChange(
        previous_owner_id=previous,
        new_owner_id=to_user_id,
        kept_previous_owner=kept,
        recipient_grant_removed=removed,
    )
    await record_owner_change(
        db, ctx, target_type=resource_type.key, target_id=resource.id, change=change
    )
    return change
