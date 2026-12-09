"""The rules about knowledge bases: never searched, synced more than searched, and idle syncs.

Only bases with an active scheduled connector source are judged: a base filled
by hand costs nothing while nobody searches it. The idle threshold comes from the
organization's settings; the two sync patterns have fixed parameters and are
only switched on or off. A saving is estimated from embedding spend linked to
the base's syncs, and is left unknown when none is.

A base belongs to the live agents that bind it: while any of them is suggested
for review, the base's own suggestions wait, because archiving the agent is what
to decide first. A base bound only to agents in use is judged on its own.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise
from statistics import median
from uuid import UUID

from pydantic import JsonValue

from app.repositories import housekeeping_repo
from app.repositories.housekeeping import ScheduledSource, SyncedBase, SyncRun
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.resource_usage import live_agents_binding_each
from app.services.usage import UsageService

WINDOW_DAYS = 30
"""Syncs, search days and spend are counted over this many days."""
MIN_OBSERVED_DAYS = WINDOW_DAYS
"""A base younger than this, or search days recorded for less, is not judged yet."""
DAILY = 1440
WEEKLY = 10080
SCHEDULE_MINUTES = (60, 360, DAILY, WEEKLY)
"""The schedules the sync form offers; a proposed schedule is one of these."""
RARELY_SEARCHED_DAYS = 4
"""Searched on this many days or fewer in the window → propose weekly, otherwise daily."""
MIN_SYNCS = 10
MIN_NOOP_SHARE = Decimal("0.9")


def _spent(spend: dict[tuple[UUID, UUID | None], Decimal], knowledge_base_id: UUID) -> Decimal:
    return sum(
        (cost for (kb_id, _), cost in spend.items() if kb_id == knowledge_base_id), Decimal(0)
    )


async def _spend(rule_input: RuleInput) -> dict[tuple[UUID, UUID | None], Decimal]:
    return await housekeeping_repo.sync_spend_since(
        rule_input.db,
        organization_id=rule_input.organization_id,
        since=rule_input.now - timedelta(days=WINDOW_DAYS),
    )


async def _binders(
    rule_input: RuleInput, bases: list[SyncedBase]
) -> dict[UUID, tuple[tuple[str, UUID], ...]]:
    binding = await live_agents_binding_each(
        rule_input.db,
        organization_id=rule_input.organization_id,
        kind="knowledge_base",
        resource_ids=[base.knowledge_base_id for base in bases],
    )
    return {
        base_id: tuple(("agent", agent_id) for agent_id in sorted(agents))
        for base_id, agents in binding.items()
    }


async def _syncs(rule_input: RuleInput, bases: list[SyncedBase]) -> dict[UUID, list[SyncRun]]:
    return await housekeeping_repo.scheduled_syncs_since(
        rule_input.db,
        organization_id=rule_input.organization_id,
        sources=[
            (source.source_id, base.knowledge_base_id) for base in bases for source in base.sources
        ],
        since=rule_input.now - timedelta(days=WINDOW_DAYS),
    )


@dataclass(frozen=True)
class _Proposal:
    source: ScheduledSource
    syncs: int
    proposed: int

    @property
    def avoided(self) -> int:
        return round(self.syncs * (1 - self.source.schedule_minutes / self.proposed))

    def params(self, cost: Decimal) -> dict[str, JsonValue]:
        params: dict[str, JsonValue] = {
            "source_id": str(self.source.source_id),
            "source_name": self.source.name,
            "schedule_minutes": self.source.schedule_minutes,
            "proposed_schedule_minutes": self.proposed,
            "syncs": self.syncs,
            "syncs_avoided": self.avoided,
        }
        if cost > 0:
            params["cost_30d"] = str(cost.quantize(Decimal("0.000001")))
        return params

    def saving(self, cost: Decimal) -> Decimal | None:
        if cost <= 0:
            return None
        share = 1 - Decimal(self.source.schedule_minutes) / self.proposed
        return (cost * share).quantize(Decimal("0.000001"))


def _best(proposals: list[_Proposal]) -> _Proposal | None:
    return max(proposals, key=lambda proposal: proposal.avoided, default=None)


def _candidate(
    base: SyncedBase,
    proposal: _Proposal,
    spend: dict[tuple[UUID, UUID | None], Decimal],
    binders: dict[UUID, tuple[tuple[str, UUID], ...]],
    *,
    reason_key: str,
    extra: dict[str, JsonValue],
) -> Candidate:
    cost = spend.get((base.knowledge_base_id, proposal.source.source_id), Decimal(0))
    return Candidate(
        resource_type="knowledge_base",
        resource_id=base.knowledge_base_id,
        reason_key=reason_key,
        params={**proposal.params(cost), **extra},
        owner_user_id=base.owner_user_id,
        estimated_monthly_usd=proposal.saving(cost),
        belongs_to=binders.get(base.knowledge_base_id, ()),
    )


class KnowledgeUnsearched:
    """Synced on a schedule, and not searched for the threshold → suggest pausing or archiving."""

    key = "knowledge_unsearched"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.knowledge_base
        if not threshold.enabled:
            return []
        bases = await housekeeping_repo.synced_knowledge_bases(
            rule_input.db, organization_id=rule_input.organization_id
        )
        uses = await UsageService(rule_input.db).last_uses(
            rule_input.organization_id, "knowledge_base", [b.knowledge_base_id for b in bases]
        )
        cutoff = rule_input.now - timedelta(days=threshold.days)
        spend = await _spend(rule_input)
        binders = await _binders(rule_input, bases)
        found: list[Candidate] = []
        for base in bases:
            use = uses.get(base.knowledge_base_id)
            if use is None or use.unused_since > cutoff:
                continue
            cost = _spent(spend, base.knowledge_base_id)
            found.append(
                Candidate(
                    resource_type="knowledge_base",
                    resource_id=base.knowledge_base_id,
                    reason_key="not_searched",
                    params={
                        "since": use.unused_since.isoformat(),
                        "days": (rule_input.now - use.unused_since).days,
                        "last_searched_at": None
                        if use.last_used_at is None
                        else use.last_used_at.isoformat(),
                        "scheduled_sources": len(base.sources),
                        "source_ids": [str(source.source_id) for source in base.sources],
                        "is_default": base.is_default,
                    },
                    owner_user_id=base.owner_user_id,
                    estimated_monthly_usd=cost if cost > 0 else None,
                    belongs_to=binders.get(base.knowledge_base_id, ()),
                )
            )
        return found


class KnowledgeSyncCadence:
    """Synced more often than searched → suggest syncing daily, or weekly when rarely searched.

    Over the last 30 days, a source syncing more often than daily ran more
    scheduled syncs than there were days the base was searched. Searched on four
    days or fewer proposes weekly, otherwise daily. A base observed for less than
    30 days - since it was created or search days began to be recorded - is not
    judged. Of several such sources, the one whose change avoids most syncs is
    proposed.
    """

    key = "kb_sync_cadence"
    money_params: tuple[str, ...] = ("cost_30d",)

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.kb_sync_cadence.enabled:
            return []
        started = await housekeeping_repo.read_days_started(rule_input.db)
        if started is None:
            return []
        bases = [
            base
            for base in await housekeeping_repo.synced_knowledge_bases(
                rule_input.db, organization_id=rule_input.organization_id
            )
            if (rule_input.now - max(started, base.created_at)).days >= MIN_OBSERVED_DAYS
        ]
        syncs = await _syncs(rule_input, bases)
        searched = await housekeeping_repo.read_day_counts(
            rule_input.db,
            organization_id=rule_input.organization_id,
            resource_type="knowledge_base",
            since=(rule_input.now - timedelta(days=WINDOW_DAYS)).date(),
        )
        spend = await _spend(rule_input)
        binders = await _binders(rule_input, bases)
        found: list[Candidate] = []
        for base in bases:
            days = searched.get(base.knowledge_base_id, 0)
            proposed = WEEKLY if days <= RARELY_SEARCHED_DAYS else DAILY
            best = _best(
                [
                    _Proposal(source=source, syncs=count, proposed=proposed)
                    for source in base.sources
                    if source.schedule_minutes < DAILY
                    and (count := len(syncs.get(source.source_id, []))) > days
                ]
            )
            if best is not None:
                found.append(
                    _candidate(
                        base,
                        best,
                        spend,
                        binders,
                        reason_key="synced_more_than_searched",
                        extra={"search_days": days},
                    )
                )
        return found


def _quiet_schedule(runs: list[SyncRun]) -> int:
    """The offered schedule nearest above the median gap between syncs that changed something."""
    changed = [run.started_at for run in runs if run.changed]
    if len(changed) < 2:
        return WEEKLY
    gap = median((later - earlier).total_seconds() / 60 for earlier, later in pairwise(changed))
    return min((minutes for minutes in SCHEDULE_MINUTES if minutes >= gap), default=WEEKLY)


class KnowledgeNoopSync:
    """Most scheduled syncs change nothing → suggest syncing as often as something changes.

    Over the last 30 days a source ran at least 10 scheduled syncs, and at least
    90 % of them ended without an error and without a file ingested, updated,
    removed or failed. The proposal is the offered schedule nearest above the
    median gap between syncs that did change something, or weekly with fewer
    than two of them, and only when it is longer than the current schedule.
    """

    key = "kb_noop_sync"
    money_params: tuple[str, ...] = ("cost_30d",)

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.kb_noop_sync.enabled:
            return []
        bases = await housekeeping_repo.synced_knowledge_bases(
            rule_input.db, organization_id=rule_input.organization_id
        )
        syncs = await _syncs(rule_input, bases)
        spend = await _spend(rule_input)
        binders = await _binders(rule_input, bases)
        found: list[Candidate] = []
        for base in bases:
            proposals: list[_Proposal] = []
            for source in base.sources:
                runs = syncs.get(source.source_id, [])
                idle = sum(1 for run in runs if run.done and not run.changed)
                if len(runs) < MIN_SYNCS or idle < MIN_NOOP_SHARE * len(runs):
                    continue
                proposed = _quiet_schedule(runs)
                if proposed > source.schedule_minutes:
                    proposals.append(_Proposal(source=source, syncs=len(runs), proposed=proposed))
            best = _best(proposals)
            if best is not None:
                noop_runs = sum(
                    1 for run in syncs[best.source.source_id] if run.done and not run.changed
                )
                found.append(
                    _candidate(
                        base,
                        best,
                        spend,
                        binders,
                        reason_key="syncs_change_nothing",
                        extra={"unchanged": noop_runs},
                    )
                )
        return found
