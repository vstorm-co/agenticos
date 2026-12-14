"""What an inactive member owns in an organization, and which of it somebody else uses.

The review of a member lists each owned item once, says whether anyone but the member
used it inside the rule's window, and offers the actions an administrator may take on it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_trigger import AgentTrigger
from app.repositories import housekeeping_repo, member_estate_repo
from app.schemas.housekeeping import EstateAction, EstateResourceType
from app.services.resource_usage import live_agents_binding_each, live_agents_binding_mcp_each

ACTIONS: dict[EstateResourceType, tuple[EstateAction, ...]] = {
    "agent": ("archive",),
    "routine": ("pause", "archive"),
    "workflow": ("archive",),
    "knowledge_base": ("archive",),
    "skill": ("archive",),
    "mcp_connection": ("archive",),
    "api_key": ("revoke",),
}
"""What the review offers for each kind; a paused routine is offered only its archive."""


@dataclass(frozen=True)
class EstateEntry:
    """One item the member owns."""

    resource_type: EstateResourceType
    resource_id: UUID
    name: str
    others_use: bool
    actions: tuple[EstateAction, ...]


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
            )
            for row in rows
        )
    return MemberEstate(entries=entries, personal=owned.personal)


def _actions(
    resource_type: EstateResourceType, row: housekeeping_repo.HousekeepingResource
) -> tuple[EstateAction, ...]:
    if isinstance(row, AgentTrigger) and not row.is_active:
        return ("archive",)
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
