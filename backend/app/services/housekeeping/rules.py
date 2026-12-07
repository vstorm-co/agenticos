"""The rules the nightly pass evaluates, each producing candidate findings.

A rule reads the resources of one organization against that organization's
thresholds and says which deserve a suggestion and why. It does not decide who
sees the suggestion, nor whether somebody kept the resource: the service does.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import housekeeping_repo
from app.schemas.housekeeping import HousekeepingSettingsRead
from app.services.resource_usage import live_agents_binding_each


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


def _age(now: datetime, since: datetime) -> dict[str, JsonValue]:
    return {"since": since.isoformat(), "days": (now - since).days}


class ArchivedLong:
    """Archived past the delete threshold → suggest deleting.

    An agent qualifies only if it never had a recorded use: one with history is
    kept archived, never offered for deletion. A default knowledge base cannot be
    deleted, so it is never offered, nor is a skill a live agent still binds, as
    deleting it would change that agent.
    """

    key = "archived_long"
    money_params: tuple[str, ...] = ()
    resource_types = ("routine", "watch", "workflow", "agent", "knowledge_base", "skill")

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
            found.extend(
                Candidate(
                    resource_type=resource_type,
                    resource_id=resource_id,
                    reason_key="archived_long",
                    params=_age(rule_input.now, archived_at),
                    owner_user_id=owner,
                )
                for resource_id, archived_at, owner in rows
            )
        return found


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
                params=_age(rule_input.now, created_at),
            )
            for agent_id, created_at in rows
        ]
