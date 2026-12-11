"""The rules the nightly pass evaluates, each producing candidate findings.

A rule reads the resources of one organization against that organization's
thresholds and says which deserve a suggestion and why. It does not decide who
sees the suggestion, nor whether somebody kept the resource: the service does.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import housekeeping_repo
from app.schemas.housekeeping import HousekeepingSettingsRead
from app.services.housekeeping.personal_mcp import judged_here
from app.services.resource_usage import live_agents_binding_each, live_agents_binding_mcp_each
from app.services.usage import UsageService


@dataclass(frozen=True)
class Candidate:
    """One resource a rule would raise a finding about."""

    resource_type: str
    resource_id: UUID
    reason_key: str
    params: dict[str, JsonValue] = field(default_factory=dict)
    owner_user_id: UUID | None = None
    """Set for a personal resource: the finding is then shown to this person only."""
    estimated_monthly_usd: Decimal | None = None
    belongs_to: tuple[tuple[str, UUID], ...] = ()
    """The resources this one serves; while any of them is flagged too, only they are shown."""


@dataclass(frozen=True)
class RuleInput:
    db: AsyncSession
    organization_id: UUID
    settings: HousekeepingSettingsRead
    now: datetime


class Rule(Protocol):
    key: str
    money_params: tuple[str, ...]
    """Keys of `params` holding an amount, removed for a reader who may not see spending."""

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]: ...


async def agents_run_since(
    rule_input: RuleInput, agent_ids: Iterable[UUID], cutoff: datetime
) -> set[UUID]:
    """Which of these agents had a counted run after `cutoff`."""
    uses = await UsageService(rule_input.db).last_uses(
        rule_input.organization_id, "agent", sorted(set(agent_ids))
    )
    return {
        agent_id
        for agent_id, use in uses.items()
        if use.last_used_at is not None and use.last_used_at > cutoff
    }


def age_params(now: datetime, since: datetime) -> dict[str, JsonValue]:
    return {"since": since.isoformat(), "days": (now - since).days}


class ArchivedLong:
    """Archived past the delete threshold → suggest deleting.

    An agent qualifies only if it never had a recorded use: one with history is
    kept archived, never offered for deletion. A default knowledge base cannot be
    deleted, so it is never offered, nor is a skill or MCP connection a live agent
    still binds, as deleting it would change that agent, nor a connection a routine,
    watch or published workflow still holds. A channel bot has no archived state:
    one switched off past the threshold is offered instead, as `deactivated_long`.
    """

    key = "archived_long"
    money_params: tuple[str, ...] = ()
    resource_types = (
        "routine",
        "watch",
        "workflow",
        "agent",
        "knowledge_base",
        "skill",
        "mcp_connection",
        "channel_bot",
    )

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.delete_after_archived
        if not threshold.enabled:
            return []
        cutoff = rule_input.now - timedelta(days=threshold.days)
        found: list[Candidate] = []
        for resource_type in self.resource_types:
            rows = await housekeeping_repo.archived_before(
                rule_input.db,
                organization_id=rule_input.organization_id,
                resource_type=resource_type,
                cutoff=cutoff,
            )
            if resource_type == "skill":
                bound = await live_agents_binding_each(
                    rule_input.db,
                    organization_id=rule_input.organization_id,
                    kind="skill",
                    resource_ids=[resource_id for resource_id, _, _ in rows],
                )
                rows = [row for row in rows if row[0] not in bound]
            elif resource_type == "mcp_connection":
                rows = await _unheld_connections(rule_input, rows) + await _personal_archived(
                    rule_input, cutoff
                )
            found.extend(
                Candidate(
                    resource_type=resource_type,
                    resource_id=resource_id,
                    reason_key="deactivated_long"
                    if resource_type == "channel_bot"
                    else "archived_long",
                    params=age_params(rule_input.now, archived_at),
                    owner_user_id=owner,
                )
                for resource_id, archived_at, owner in rows
            )
        return found


async def _personal_archived(
    rule_input: RuleInput, cutoff: datetime
) -> list[tuple[UUID, datetime, UUID | None]]:
    """The members' own connections archived before `cutoff` that this organization
    judges and nothing still reads, each with its owner."""
    archived = [
        (judged, archived_at)
        for judged in await judged_here(
            rule_input.db, organization_id=rule_input.organization_id, archived=True
        )
        if (archived_at := judged.connection.archived_at) is not None and archived_at <= cutoff
    ]
    held = await housekeeping_repo.mcp_held_anywhere(
        rule_input.db, connection_ids=[judged.connection.id for judged, _ in archived]
    )
    return [
        (judged.connection.id, archived_at, judged.owner_id)
        for judged, archived_at in archived
        if judged.connection.id not in held
    ]


async def _unheld_connections(
    rule_input: RuleInput, rows: list[tuple[UUID, datetime, UUID | None]]
) -> list[tuple[UUID, datetime, UUID | None]]:
    ids = [connection_id for connection_id, _, _ in rows]
    bound = await live_agents_binding_mcp_each(
        rule_input.db, organization_id=rule_input.organization_id, connection_ids=ids
    )
    held = await housekeeping_repo.mcp_holders(
        rule_input.db, organization_id=rule_input.organization_id, connection_ids=ids
    )
    return [row for row in rows if row[0] not in bound and row[0] not in held]


class UnpublishedAgentDraft:
    """An agent never published nor used, older than the agent threshold → suggest deleting."""

    key = "no_history"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.agent
        if not threshold.enabled:
            return []
        rows = await housekeeping_repo.unpublished_agent_drafts(
            rule_input.db,
            organization_id=rule_input.organization_id,
            cutoff=rule_input.now - timedelta(days=threshold.days),
        )
        return [
            Candidate(
                resource_type="agent",
                resource_id=agent_id,
                reason_key="never_published",
                params=age_params(rule_input.now, created_at),
            )
            for agent_id, created_at in rows
        ]
