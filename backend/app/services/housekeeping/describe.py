"""How the console names and draws the resources housekeeping lists.

One read per resource type, one for knowledge base sources and one for owners,
whatever the number of rows: the Housekeeping page lists every type at once.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.channel_bot import ChannelBot
from app.db.models.credential import ModelProfile
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.watch import Watch
from app.repositories import housekeeping_repo, user_repo
from app.repositories.housekeeping import HousekeepingResource
from app.schemas.housekeeping import HousekeepingIdentity, HousekeepingOwner
from app.services.mcp_catalog import get_entry

UPLOAD = "upload"


@dataclass(frozen=True)
class Description:
    """A resource's name, where it is addressed, who owns it and how it is drawn."""

    name: str = ""
    parent_id: UUID | None = None
    owner: HousekeepingOwner | None = None
    identity: HousekeepingIdentity = field(default_factory=HousekeepingIdentity)


async def describe(
    db: AsyncSession, *, organization_id: UUID, resources: Iterable[tuple[str, UUID]]
) -> dict[tuple[str, UUID], Description]:
    """Each resource of this organization that still exists, described.

    Callers pass only resources the reader was already allowed to see.
    """
    by_type: dict[str, set[UUID]] = defaultdict(set)
    for resource_type, resource_id in resources:
        by_type[resource_type].add(resource_id)
    rows: dict[tuple[str, UUID], HousekeepingResource] = {}
    for resource_type, ids in sorted(by_type.items()):
        for row in await housekeeping_repo.resources(
            db, organization_id=organization_id, resource_type=resource_type, ids=sorted(ids)
        ):
            rows[resource_type, row.id] = row
    sources = await housekeeping_repo.first_source_types(
        db,
        organization_id=organization_id,
        knowledge_base_ids=[row.id for row in rows.values() if isinstance(row, KnowledgeBase)],
    )
    owners = {key: housekeeping_repo.resource_owner(row) for key, row in rows.items()}
    people = await user_repo.get_many(
        db, sorted({owner for owner in owners.values() if owner is not None}, key=str)
    )
    described = {}
    for key, row in rows.items():
        owner = owners[key]
        person = people.get(owner) if owner is not None else None
        described[key] = Description(
            name=housekeeping_repo.resource_name(row),
            parent_id=housekeeping_repo.resource_parent(row),
            owner=None
            if owner is None
            else HousekeepingOwner(
                user_id=owner, name=None if person is None else person.full_name
            ),
            identity=identity(row, source_type=sources.get(row.id, UPLOAD)),
        )
    return described


def identity(row: HousekeepingResource, *, source_type: str = UPLOAD) -> HousekeepingIdentity:
    """The fields the console draws this resource's type with."""
    if isinstance(row, Agent):
        return HousekeepingIdentity(
            agent_slug=row.slug, has_avatar=row.has_avatar, color_slot=row.avatar_color
        )
    if isinstance(row, AgentTrigger):
        return HousekeepingIdentity(
            schedule_kind=row.schedule_kind,
            interval_seconds=row.interval_seconds,
            cron_expression=row.cron_expression,
            time_zone=row.time_zone,
            paused=not row.is_active,
        )
    if isinstance(row, Watch):
        return HousekeepingIdentity(cadence_minutes=row.interval_minutes, paused=not row.is_active)
    if isinstance(row, ChannelBot):
        return HousekeepingIdentity(platform=row.platform)
    if isinstance(row, ModelProfile):
        return HousekeepingIdentity(provider=row.provider)
    if isinstance(row, McpConnection):
        entry = get_entry(row.catalog_key) if row.catalog_key else None
        return HousekeepingIdentity(
            mcp_url=row.url,
            mcp_catalog_key=row.catalog_key,
            mcp_icon=None if entry is None else entry.icon or None,
            mcp_category=None if entry is None else entry.category,
        )
    if isinstance(row, KnowledgeBase):
        return HousekeepingIdentity(source_type=source_type)
    if isinstance(row, ApiKey):
        return HousekeepingIdentity(key_prefix=row.prefix)
    return HousekeepingIdentity()
