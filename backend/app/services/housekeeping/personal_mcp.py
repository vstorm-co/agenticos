"""Which organization's nightly pass judges a person's own MCP connection.

A personal connection belongs to no organization, and the pass runs once per
organization. Exactly one of them judges it: the organization of its latest recorded
use that its owner still belongs to, else the owner's home organization - the
deployment's default when they belong to it, then their own personal organization,
then the one they joined first. So the owner sees one suggestion, never one per
organization.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mcp_connection import McpConnection
from app.repositories import housekeeping_repo
from app.repositories.housekeeping import Membership, RecordedUse
from app.services.deployment_settings import DeploymentSettingsService


@dataclass(frozen=True)
class JudgedConnection:
    connection: McpConnection
    owner_id: UUID
    last_used_at: datetime | None
    """The latest use recorded in any organization."""


async def judged_here(
    db: AsyncSession, *, organization_id: UUID, archived: bool
) -> list[JudgedConnection]:
    """The members' own connections this organization's pass judges, archived or not."""
    owned = [
        (connection, owner)
        for connection in await housekeeping_repo.personal_mcp_connections(
            db, organization_id=organization_id, archived=archived
        )
        if (owner := connection.user_id) is not None
    ]
    if not owned:
        return []
    uses: dict[UUID, list[RecordedUse]] = defaultdict(list)
    for use in await housekeeping_repo.mcp_uses_anywhere(
        db, connection_ids=[connection.id for connection, _ in owned]
    ):
        uses[use.connection_id].append(use)
    memberships: dict[UUID, list[Membership]] = defaultdict(list)
    for membership in await housekeeping_repo.memberships_anywhere(
        db, user_ids=sorted({owner for _, owner in owned})
    ):
        memberships[membership.user_id].append(membership)
    default = (await DeploymentSettingsService(db).new_account_placement()).default_organization_id
    judged: list[JudgedConnection] = []
    for connection, owner in owned:
        recorded = uses[connection.id]
        if _judging(recorded, memberships[owner], default) == organization_id:
            judged.append(
                JudgedConnection(
                    connection=connection,
                    owner_id=owner,
                    last_used_at=max((use.at for use in recorded), default=None),
                )
            )
    return judged


def _judging(
    uses: list[RecordedUse], memberships: list[Membership], default: UUID | None
) -> UUID | None:
    belongs = {membership.organization_id for membership in memberships}
    still_member = [use for use in uses if use.organization_id in belongs]
    if still_member:
        return max(still_member, key=lambda use: (use.at, use.organization_id)).organization_id
    if default in belongs:
        return default
    personal = [membership for membership in memberships if membership.own_personal]
    first = min(
        personal or memberships,
        key=lambda membership: (membership.joined_at, membership.organization_id),
        default=None,
    )
    return None if first is None else first.organization_id
