"""What an inactive member owns in an organization, and which of it somebody else uses.

The review of a member lists each owned item once, says whether anyone but the member
used it inside the rule's window, and offers the actions an administrator may take on it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.skill import Skill
from app.db.models.workflow import Workflow
from app.repositories import housekeeping_repo, member_estate_repo, resource_grant_repo
from app.schemas.agent_trigger import TriggerUpdate
from app.schemas.housekeeping import (
    EstateAction,
    EstateResourceType,
    HousekeepingRemovalStep,
    RemovalStepKind,
    WindDownAction,
)
from app.services.access import AGENT, COLLECTION, SKILL, WORKFLOW, ResourceType
from app.services.resource_usage import live_agents_binding_each, live_agents_binding_mcp_each

ACTIONS: dict[EstateResourceType, tuple[EstateAction, ...]] = {
    "agent": ("archive", "transfer"),
    "routine": ("pause", "archive", "transfer"),
    "workflow": ("archive", "transfer"),
    "knowledge_base": ("archive", "transfer"),
    "skill": ("archive", "transfer"),
    "mcp_connection": ("archive",),
    "api_key": ("revoke",),
}
"""What the review offers for each kind, its wind-down step first; a paused routine is not
offered a pause."""


END_MEMBERSHIP_STEPS: dict[str, RemovalStepKind | None] = {
    "hold_subject": None,
    "member_repo.get": None,
    "group_repo.delete_memberships_in_org": "groups",
    "resource_grant_repo.revoke_for_member": "shares",
    "RoomService.leave_organization": "rooms",
    "oauth_repo.revoke_grants_for_member": "connected_apps",
    "api_key_repo.revoke_for_member": "api_keys",
    "SandboxWorkspaceService.purge_personal_coding": "coding_workspaces",
    "coding_account_repo.delete_for_member": "coding_accounts",
    "mcp_connection_repo.delete_accounts_for_member": "account_connections",
    "agent_trigger_repo.revoke_member_authority": "routines",
    "telephony_repo.delete_member_contact": "phone_contact",
    "queue_wipe": "subscription_sign_ins",
    "member_repo.delete": None,
    "resource_grant_repo.lower_edit_data": "page_edit_consents",
    "ApiKeyService.audit_member_removed": None,
}
"""What each call `end_membership` awaits does to the member, as removal's summary names it.

`None` is bookkeeping: the locks, the membership row itself and the audit of the keys.
A test reads `end_membership` and fails when a call is missing here, or listed and gone.
"""


async def removal_steps(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> list[HousekeepingRemovalStep]:
    """Every step removing the member takes, in order, counted where the database can."""
    counts = await member_estate_repo.removal_counts(
        db, organization_id=organization_id, user_id=user_id
    )
    return [
        HousekeepingRemovalStep(what=what, count=counts.get(what))
        for what in END_MEMBERSHIP_STEPS.values()
        if what is not None
    ]


@dataclass(frozen=True)
class EstateEntry:
    """One item the member owns."""

    resource_type: EstateResourceType
    resource_id: UUID
    name: str
    others_use: bool
    actions: tuple[EstateAction, ...]
    agent_id: UUID | None = None


@dataclass(frozen=True)
class MemberEstate:
    """Everything the review lists, and how many personal items only the member can stop."""

    entries: list[EstateEntry]
    personal: int

    @property
    def others_use(self) -> int:
        return sum(1 for entry in self.entries if entry.others_use)


async def estate_of(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, since: datetime, now: datetime
) -> MemberEstate:
    """The member's estate here, with "others use it" judged from `since` onwards."""
    owned = await member_estate_repo.owned(
        db, organization_id=organization_id, user_id=user_id, now=now
    )
    kinds: list[tuple[EstateResourceType, Sequence[housekeeping_repo.HousekeepingResource]]] = [
        ("agent", owned.agents),
        ("routine", owned.routines),
        ("workflow", owned.workflows),
        ("knowledge_base", owned.knowledge_bases),
        ("skill", owned.skills),
        ("mcp_connection", owned.mcp_connections),
        ("api_key", owned.api_keys),
    ]
    entries: list[EstateEntry] = []
    for resource_type, rows in kinds:
        ids = [row.id for row in rows]
        others = await member_estate_repo.used_by_others(
            db,
            organization_id=organization_id,
            user_id=user_id,
            since=since,
            resource_type=resource_type,
            ids=ids,
        )
        others |= await _bound_by_others(
            db, organization_id=organization_id, user_id=user_id, kind=resource_type, ids=ids
        )
        entries.extend(
            EstateEntry(
                resource_type=resource_type,
                resource_id=row.id,
                name=housekeeping_repo.resource_name(row),
                others_use=row.id in others,
                actions=_actions(resource_type, row),
                agent_id=row.agent_id if isinstance(row, AgentTrigger) else None,
            )
            for row in rows
        )
    return MemberEstate(entries=entries, personal=owned.personal)


def _actions(
    resource_type: EstateResourceType, row: housekeeping_repo.HousekeepingResource
) -> tuple[EstateAction, ...]:
    if isinstance(row, AgentTrigger) and not row.is_active:
        return ("archive", "transfer")
    return ACTIONS[resource_type]


async def _bound_by_others(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    kind: EstateResourceType,
    ids: list[UUID],
) -> set[UUID]:
    """The resources a live agent of another owner binds: archiving one changes that agent."""
    if not ids:
        return set()
    if kind == "mcp_connection":
        binding = await live_agents_binding_mcp_each(
            db, organization_id=organization_id, connection_ids=ids
        )
    elif kind in ("skill", "knowledge_base"):
        binding = await live_agents_binding_each(
            db,
            organization_id=organization_id,
            kind="skill" if kind == "skill" else "knowledge_base",
            resource_ids=ids,
        )
    else:
        return set()
    owners = await member_estate_repo.owners_of(
        db,
        organization_id=organization_id,
        agent_ids=sorted({agent for agents in binding.values() for agent in agents}),
    )
    return {
        resource_id
        for resource_id, agents in binding.items()
        if any(owners.get(agent) != user_id for agent in agents)
    }


_SHARED_KINDS: dict[type, ResourceType] = {
    Agent: AGENT,
    Workflow: WORKFLOW,
    KnowledgeBase: COLLECTION,
    Skill: SKILL,
}
"""The kinds a review hands over through the sharing service."""

_CANNOT = {"transfer": "This item cannot change hands from a review"}


def is_theirs(row: housekeeping_repo.HousekeepingResource, user_id: UUID) -> bool:
    """Whether a review may act on the row for the member: theirs, and not personal."""
    if isinstance(row, KnowledgeBase) and row.scope == KBScope.PERSONAL.value:
        return False
    if isinstance(row, McpConnection) and row.scope != "org":
        return False
    return housekeeping_repo.resource_owner(row) == user_id


async def act(
    db: AsyncSession,
    ctx: AuthContext,
    row: housekeeping_repo.HousekeepingResource,
    action: WindDownAction,
    *,
    to_user_id: UUID | None = None,
) -> None:
    """Take one review action through the service that owns the item, as the caller, so
    each service's own permission check and audit entry apply.

    A transfer leaves the member no edit grant: the review is winding their estate down.

    Raises:
        BadRequestError: The action does not apply to that kind of item.
        AppException: Whatever the owning service refuses with.
    """
    # The owning services import the housekeeping package themselves.
    from app.services.agent_registry import AgentRegistryService
    from app.services.agent_trigger import AgentTriggerService
    from app.services.api_key import ApiKeyService
    from app.services.knowledge_base import KnowledgeBaseService
    from app.services.mcp_connection import McpConnectionService
    from app.services.sharing import SharingService
    from app.services.skills import SkillService
    from app.services.workflow_registry import WorkflowRegistryService

    if action == "transfer" and to_user_id is not None:
        if isinstance(row, AgentTrigger):
            await AgentTriggerService(db).transfer_owner(
                ctx, row.agent_id, row.id, to_user_id=to_user_id
            )
            return
        if isinstance(row, Agent | Workflow | KnowledgeBase | Skill):
            kind = _SHARED_KINDS[type(row)]
            change = await SharingService(db).transfer_owner(
                ctx, row, resource_type=kind, to_user_id=to_user_id, keep_previous_owner=False
            )
            # A review only reaches the member's own items, so there is always a previous owner,
            # and a grant they already held on it would outlive the hand-over.
            assert change.previous_owner_id is not None
            await resource_grant_repo.revoke(
                db,
                organization_id=ctx.organization_id,
                subject_user_id=change.previous_owner_id,
                resource_type=kind.key,
                resource_id=row.id,
            )
            return

    match row, action:
        case Agent(), "archive":
            await AgentRegistryService(db).archive(ctx, row.id)
        case Agent(), "unarchive":
            await AgentRegistryService(db).unarchive(ctx, row.id)
        case AgentTrigger(), "pause" | "resume":
            await AgentTriggerService(db).update(
                ctx, row.agent_id, row.id, TriggerUpdate(is_active=action == "resume")
            )
        case AgentTrigger(), "archive":
            await AgentTriggerService(db).archive(ctx, row.agent_id, row.id)
        case AgentTrigger(), "unarchive":
            await AgentTriggerService(db).unarchive(ctx, row.agent_id, row.id)
        case Workflow(), "archive":
            await WorkflowRegistryService(db).archive(ctx, row.id)
        case Workflow(), "unarchive":
            await WorkflowRegistryService(db).unarchive(ctx, row.id)
        case KnowledgeBase(), "archive":
            await KnowledgeBaseService(db).archive(row.id, ctx=ctx)
        case KnowledgeBase(), "unarchive":
            await KnowledgeBaseService(db).unarchive(row.id, ctx=ctx)
        case Skill(), "archive":
            await SkillService(db).archive(ctx, row.id)
        case Skill(), "unarchive":
            await SkillService(db).unarchive(ctx, row.id)
        case McpConnection(), "archive":
            await McpConnectionService(db).archive_for_org(ctx, connection_id=row.id)
        case McpConnection(), "unarchive":
            await McpConnectionService(db).unarchive_for_org(ctx, connection_id=row.id)
        case ApiKey(), "revoke":
            await ApiKeyService(db).revoke(ctx, row.id)
        case _:
            raise BadRequestError(
                message=_CANNOT.get(action, f"This item cannot be {action}d from a review"),
                details={"action": action},
            )
