"""The housekeeping facade: thresholds, the nightly pass, and what a member sees of it."""

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import pairwise
from typing import get_args
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.currency import ReportingQuote
from app.core.exceptions import AlreadyExistsError, AppException, BadRequestError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm
from app.db.locks import LockScope, hold_subject
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.credential import ModelProfile
from app.db.models.eval_suite import EvalSuite
from app.db.models.housekeeping import (
    READ_DAY_TYPES,
    HousekeepingFinding,
    HousekeepingKeep,
    HousekeepingPlannedAction,
    HousekeepingSnooze,
)
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import MembershipSource, OrganizationMember, OrgRole
from app.db.models.skill_version import SkillFork
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow
from app.repositories import (
    agent_repo,
    api_key_repo,
    eval_suite_repo,
    housekeeping_repo,
    member_estate_repo,
    member_repo,
    organization_repo,
    secret_references_repo,
    user_repo,
)
from app.repositories import housekeeping_activity as activity_repo
from app.repositories import workflow as workflow_repo
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.housekeeping import HousekeepingResource, McpHolders
from app.schemas.housekeeping import (
    AUTO_REVOKE_KEY,
    MEMBER_REMOVAL_KEY,
    EvalSuiteUsage,
    HousekeepingChange,
    HousekeepingDependant,
    HousekeepingEstateItem,
    HousekeepingFindingList,
    HousekeepingFindingRead,
    HousekeepingHistoryList,
    HousekeepingItemRead,
    HousekeepingKeepCreate,
    HousekeepingKeepList,
    HousekeepingKeepRead,
    HousekeepingMemberEstate,
    HousekeepingMemberRemoval,
    HousekeepingMuteList,
    HousekeepingMuteRead,
    HousekeepingPlanned,
    HousekeepingPlannedActionList,
    HousekeepingPlannedActionRead,
    HousekeepingSettingsRead,
    HousekeepingSettingsUpdate,
    HousekeepingSummary,
    HousekeepingSummaryItem,
    HousekeepingTimelineEvent,
    HousekeepingWeek,
    HousekeepingWeeklySeries,
    HousekeepingWindDown,
    HousekeepingWindDownItem,
    HousekeepingWindDownOutcome,
    HousekeepingWindDownResult,
    KeepDuration,
    McpServerUsage,
    PlannedActionResourceType,
    ResourceUsageRead,
    SnoozeDuration,
    UsageResourceType,
    WorkflowUsage,
    resolve_settings,
    setting_changes,
)
from app.schemas.workflow import StoredWorkflowSettings
from app.services.access import AGENT, TABLE, WORKFLOW, accessible_ids
from app.services.agent_archive import AgentArchiveService
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.currency import CurrencyService
from app.services.housekeeping.activity import (
    ACTIVITY_WEEKS,
    MONTH_RETENTION,
    ActivityReader,
)
from app.services.housekeeping.activity import Subject as ActivitySubject
from app.services.housekeeping.api_key_policy import revocation
from app.services.housekeeping.describe import Description, describe
from app.services.housekeeping.history import (
    KEEP_EXPIRED,
    MEMBER_REMOVED_ON_REVIEW,
    MUTED,
    PAUSE_REPLANNED,
    RESOLVED,
    SNOOZED,
    UNMUTED,
    UNSNOOZED,
    WOUND_DOWN,
    audit_subject,
    read_history,
    winding_down,
)
from app.services.housekeeping.mcp_rules import OUTAGE_WINDOW, checks_per_day
from app.services.housekeeping.member_estate import act, estate_of, is_theirs, removal_steps
from app.services.housekeeping.member_rules import MemberInactive
from app.services.housekeeping.model_rules import AgentExpensiveModel
from app.services.housekeeping.policy import (
    RULE_TYPES,
    AutoPause,
    call_off_disallowed,
    call_off_kept,
    call_off_paused,
    pause_allowed,
    source_ids,
    stopped_by_hand,
)
from app.services.housekeeping.registry import RULES, RULES_BY_KEY
from app.services.housekeeping.routine_rules import ACTIVE_ONLY
from app.services.housekeeping.rules import ArchivedLong, Candidate, Rule, RuleInput
from app.services.housekeeping.visibility import actionable_ids, keepable_ids, may_see_money
from app.services.member import MemberService
from app.services.membership_policy import outranks_role
from app.services.notifications import NotificationService
from app.services.resource_usage import agents_binding, agents_binding_mcp
from app.services.usage import UsageService
from app.worker.jobs import COMPUTE_HOUSEKEEPING, ComputeHousekeeping

logger = logging.getLogger(__name__)

READ_DAYS_KEPT = 90
"""Read days older than this are dropped; the read cadence looks back 60 days."""

KEEP_DURATIONS: dict[KeepDuration, timedelta | None] = {
    "3m": timedelta(days=90),
    "6m": timedelta(days=180),
    "never": None,
}
SNOOZE_DURATIONS: dict[SnoozeDuration, timedelta] = {
    "1w": timedelta(days=7),
    "1m": timedelta(days=30),
}
COST_WINDOW = timedelta(days=30)
READ_WINDOW = timedelta(days=60)
ITEM_HISTORY = 5
"""How many of a resource's history entries its panel shows before linking to the History tab."""
USAGE_TYPES = frozenset(get_args(UsageResourceType))
PLANNED_TYPES = frozenset(get_args(PlannedActionResourceType))
EXPENSIVE_MODEL = AgentExpensiveModel.key
AGENT_DEPENDANT_KINDS = frozenset({"watch", "eval_suite", "exposure", "embed"})
"""What an agent's archive stops besides its routines, which are listed whatever their state."""


@dataclass(frozen=True)
class ComputeResult:
    opened: int
    refreshed: int
    closed: int


def _not_found(resource_type: str, resource_id: UUID) -> NotFoundError:
    return NotFoundError(
        message="Resource not found",
        details={"resource_type": resource_type, "resource_id": resource_id},
    )


def _step_rank(item: HousekeepingWindDownItem) -> int:
    """Where one step goes in a batch; the answers keep the order the items came in.

    Archiving an agent archives its routines too, so agents go last on the way down and first
    on the way back. A routine's new creator must be able to run its agent, so an agent
    changing hands goes before everything else.
    """
    agent = item.resource_type == "agent"
    if agent and item.action == "transfer":
        return 0
    return 1 + (agent != (item.action in ("unarchive", "resume")))


def _check_removal_threshold(resolved: HousekeepingSettingsRead, changed: list[str]) -> None:
    """Refuse a removal threshold shorter than the review's, which removal follows."""
    removal, review = resolved.member_removal, resolved.member_inactive
    if not removal.enabled or removal.days >= review.days:
        return
    field = MEMBER_REMOVAL_KEY if MEMBER_REMOVAL_KEY in changed else "member_inactive"
    raise refused_field(
        f"{field}.days",
        "Removing a member must wait at least as long as reviewing them",
        member_removal_days=removal.days,
        member_inactive_days=review.days,
    )


def _inactive_days(member: OrganizationMember, now: datetime) -> int:
    return (now - (member.last_active_at or member.joined_at)).days


def _removal_refusal(
    ctx: AuthContext,
    member: OrganizationMember,
    review: HousekeepingFinding,
    settings: HousekeepingSettingsRead,
    now: datetime,
) -> str | None:
    """Why the caller may not remove this reviewed member from here now; `None` when they may."""
    if not settings.member_removal.enabled:
        return "Removing members from Housekeeping is switched off"
    if ctx.user_id is None or ctx.api_key_id is not None:
        return "A member is removed by a person signed in"
    if member.role == OrgRole.OWNER.value:
        return "An Owner is never removed from Housekeeping"
    if member.source != MembershipSource.MANUAL.value:
        return "The member's membership follows the directory or Discord"
    grants = member.role_perms if member.role == CUSTOM_ROLE else None
    if not outranks_role(ctx.role, member.role, grants):
        return "You cannot remove a member your own role does not outrank"
    if _acted_since(review, member.last_active_at):
        return "The member has acted here again since the review opened"
    if _inactive_days(member, now) < settings.member_removal.days:
        return "The member has not been inactive for the removal threshold yet"
    return None


def _acted_since(finding: HousekeepingFinding, last_active_at: datetime | None) -> bool:
    """Whether a member acted here after the pass that found them inactive."""
    since = finding.params.get("since")
    return (
        last_active_at is not None
        and isinstance(since, str)
        and last_active_at > datetime.fromisoformat(since)
    )


CENT = Decimal("0.01")


def _pause_returning(
    keep: HousekeepingKeep, actions: Sequence[HousekeepingPlannedAction]
) -> datetime | None:
    """When the pause this keep called off would fall, were the keep withdrawn now: one
    closed with its reason `kept` at the instant the keep was recorded."""
    return min(
        (
            action.due_at
            for action in actions
            if action.resource_type == keep.resource_type
            and action.resource_id == keep.resource_id
            and action.closed_at == keep.created_at
        ),
        default=None,
    )


def sum_of_cents(amounts: Iterable[Decimal]) -> Decimal:
    """US dollar amounts added up as the console shows them in dollars: each rounded to
    the cent first. Another reporting currency adds up with `CurrencyService.reported_sum`."""
    return sum((amount.quantize(CENT, rounding=ROUND_HALF_EVEN) for amount in amounts), Decimal(0))


def _largest_each(findings: list[HousekeepingFinding]) -> list[Decimal]:
    """The largest saving of each resource that names one."""
    largest: dict[UUID, Decimal] = {}
    for finding in findings:
        if finding.estimated_monthly_usd is None:
            continue
        saving = finding.estimated_monthly_usd
        largest[finding.resource_id] = max(largest.get(finding.resource_id, saving), saving)
    return list(largest.values())


def _largest_saving_each(findings: list[HousekeepingFinding]) -> Decimal | None:
    """The largest saving per resource, added up to the cent; `None` when none names an amount."""
    largest = _largest_each(findings)
    return sum_of_cents(largest) if largest else None


def _reported_saving_each(
    findings: list[HousekeepingFinding], quote: ReportingQuote | None
) -> Decimal | None:
    """The same total in the reporting currency, each part converted and rounded first."""
    largest = _largest_each(findings)
    return CurrencyService.reported_sum(quote, largest) if largest and quote else None


HISTORY_WEEKS = 8

STALE_AFTER: dict[str, frozenset[str]] = {"schedule": frozenset({"routine_cadence"})}
"""The suggestions a change closes outright: their evidence describes what it replaced.

A routine retimed by hand fired at its old cadence for the whole window the cadence
rule reads, so judging it again would only refresh the suggestion the edit answered.
"""

type ChangeOf = HousekeepingChange | Callable[[], Awaitable[HousekeepingChange]]
"""What a change did, or how to work it out once a suggestion it settled needs it."""


def zone_of(name: str | None) -> tzinfo:
    """A member's own time zone; UTC when they set none or one that does not exist."""
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return UTC


def _runs_kept_for(workflow: Workflow) -> timedelta | None:
    """How long a workflow keeps a run once it ended; None when it keeps them all for good.

    A workflow that does not keep succeeded runs removes them a day after they end.
    """
    settings = StoredWorkflowSettings.model_validate(workflow.settings)
    if not settings.keep_succeeded_runs:
        return timedelta(days=1)
    days = settings.run_retention_days
    return None if days is None else timedelta(days=days)


def week_starts(now: datetime, zone: tzinfo, *, weeks: int = HISTORY_WEEKS) -> list[datetime]:
    """The Mondays at midnight in `zone` that start the last `weeks` weeks, oldest first."""
    local = now.astimezone(zone)
    monday = datetime.combine(local.date() - timedelta(days=local.weekday()), time(), tzinfo=zone)
    return [monday - timedelta(weeks=back) for back in range(weeks - 1, -1, -1)]


def _week(
    start: datetime, findings: list[HousekeepingFinding], *, quote: ReportingQuote | None
) -> HousekeepingWeek:
    return HousekeepingWeek(
        week_start=start.date(),
        count=len({finding.resource_id for finding in findings}),
        estimated_monthly_usd=_largest_saving_each(findings) if quote else None,
        estimated_monthly_reported=_reported_saving_each(findings, quote),
    )


class HousekeepingService:
    """Suggestions about what an organization no longer uses, and the answers to them.

    Example:
        >>> await HousekeepingService(db).compute(organization_id)
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def settings(self, ctx: AuthContext) -> HousekeepingSettingsRead:
        """The organization's thresholds; any member may read them."""
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        if organization is None:
            raise NotFoundError(
                message="Organization not found", details={"organization_id": ctx.organization_id}
            )
        return resolve_settings(organization.housekeeping_settings)

    async def update_settings(
        self, ctx: AuthContext, data: HousekeepingSettingsUpdate
    ) -> HousekeepingSettingsRead:
        """Change the given types, leaving the others as they are. The route gates `org:settings`.

        The housekeeping lock is taken before the organization's row, in the order the
        nightly pass takes them.
        """
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, ctx.organization_id)
        organization = await organization_repo.get_by_id_for_update(self.db, ctx.organization_id)
        if organization is None:
            raise NotFoundError(
                message="Organization not found", details={"organization_id": ctx.organization_id}
            )
        stored: dict[str, JsonValue] = dict(organization.housekeeping_settings or {})
        before = resolve_settings(stored)
        was_on = before.enabled
        changed: list[str] = []
        if data.enabled is not None and data.enabled != was_on:
            stored["enabled"] = data.enabled
            changed.append("enabled")
        for key in sorted(data.model_fields_set - {"enabled"}):
            change = getattr(data, key)
            if change is None:
                continue
            values = change.model_dump(exclude_none=True)
            if not values:
                continue
            previous = stored.get(key)
            entry: dict[str, JsonValue] = dict(previous) if isinstance(previous, dict) else {}
            entry.update(values)
            stored[key] = entry
            changed.append(key)
        resolved = resolve_settings(stored)
        _check_removal_threshold(resolved, changed)
        if changed:
            await organization_repo.set_housekeeping_settings(
                self.db, organization, settings=stored
            )
            await call_off_disallowed(
                self.db,
                ctx.organization_id,
                settings=resolved,
                actor_user_id=ctx.subject_id,
                now=datetime.now(UTC),
            )
            details: dict[str, JsonValue] = {
                "fields": list(changed),
                "changes": [change.model_dump() for change in setting_changes(before, resolved)],
            }
            if "enabled" in changed:
                details["enabled"] = resolved.enabled
            if resolved.enabled and not was_on:
                await self._judge_again(ctx.organization_id)
            if AUTO_REVOKE_KEY in changed:
                details[AUTO_REVOKE_KEY] = resolved.key_auto_revoke_policy.model_dump()
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="housekeeping.settings_updated",
                target_type="organization",
                target_id=str(ctx.organization_id),
                details=details,
            )
        return resolved

    async def _judge_again(self, organization_id: UUID) -> None:
        """Queue a pass at once, so suggestions frozen while housekeeping was off are current."""
        payload = ComputeHousekeeping(
            organization_id=organization_id,
            as_of=await UsageService(self.db).as_of() or datetime.now(UTC),
        )
        await enqueue(
            self.db,
            COMPUTE_HOUSEKEEPING,
            payload,
            organization_id=organization_id,
            dedupe_key=f"housekeeping:{organization_id}:switched-on",
        )

    async def enabled(self, organization_id: UUID) -> bool:
        """Whether the organization has housekeeping switched on."""
        organization = await organization_repo.get_by_id(self.db, organization_id)
        return (
            organization is not None
            and resolve_settings(organization.housekeeping_settings).enabled
        )

    async def compute(
        self, organization_id: UUID, *, now: datetime | None = None, clock: datetime | None = None
    ) -> ComputeResult:
        """Bring the organization's open findings in line with its rules, idempotently.

        A candidate already open is refreshed, a new one opened, and an open
        finding no rule raises any more - its resource changed, was deleted or
        was kept - is closed. With housekeeping switched off nothing is judged and
        open findings are left as they are, unserved. `now` is the moment the evidence is judged at;
        `clock`, the time it really is (by default), dates the automatic pause's
        warning and deadline, so a pass that runs late never shortens the notice.
        A keep whose time ran out is recorded for History once it lets a suggestion
        back.
        """
        at = now or datetime.now(UTC)
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            return ComputeResult(opened=0, refreshed=0, closed=0)
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, organization_id)
        evidence_as_of = await UsageService(self.db).as_of() or at
        await housekeeping_repo.record_read_days(self.db, organization_id=organization_id)
        await housekeeping_repo.prune_read_days(
            self.db,
            organization_id=organization_id,
            before=(at - timedelta(days=READ_DAYS_KEPT)).date(),
        )
        settings = resolve_settings(organization.housekeeping_settings)
        if not settings.enabled:
            return ComputeResult(opened=0, refreshed=0, closed=0)
        rule_input = RuleInput(
            db=self.db, organization_id=organization_id, settings=settings, now=at
        )
        wanted = await self._wanted(rule_input, RULES, flagged_elsewhere=set())
        opened = refreshed = closed = 0
        for finding in await housekeeping_repo.open_findings(
            self.db, organization_id=organization_id
        ):
            candidate = wanted.pop((finding.resource_type, finding.resource_id, finding.rule), None)
            await self._settle(finding, candidate, at=at, evidence_as_of=evidence_as_of)
            if candidate is None:
                closed += 1
            else:
                refreshed += 1
        for (resource_type, resource_id, rule_key), candidate in wanted.items():
            finding = await housekeeping_repo.add_finding(
                self.db,
                organization_id=organization_id,
                resource_type=resource_type,
                resource_id=resource_id,
                rule=rule_key,
                reason_key=candidate.reason_key,
                params=candidate.params,
                estimated_monthly_usd=candidate.estimated_monthly_usd,
                owner_user_id=candidate.owner_user_id,
                evidence_as_of=evidence_as_of,
                now=at,
            )
            if rule_key == MemberInactive.key:
                await self._tell_member_inactive(finding)
            opened += 1
        await AutoPause(
            self.db,
            organization_id,
            settings=rule_input.settings,
            as_of=at,
            now=clock or datetime.now(UTC),
        ).apply()
        await self._audit_lapsed(organization_id, at=at, opened=set(wanted))
        return ComputeResult(opened=opened, refreshed=refreshed, closed=closed)

    async def _audit_lapsed(
        self,
        organization_id: UUID,
        *,
        at: datetime,
        opened: set[tuple[str, UUID, str]],
    ) -> None:
        """Record each keep that ran out and so let a suggestion back, with what it let back.

        Once per keep: a suggestion it let back that closes and is raised again later is
        not the keep running out again.
        """
        if not opened:
            return
        for keep in await housekeeping_repo.lapsed_keeps(
            self.db, organization_id=organization_id, now=at, unrecorded_by=KEEP_EXPIRED
        ):
            rules = sorted(
                rule
                for resource_type, resource_id, rule in opened
                if (resource_type, resource_id) == (keep.resource_type, keep.resource_id)
            )
            if not rules:
                continue
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=organization_id,
                action=KEEP_EXPIRED,
                target_type=keep.resource_type,
                target_id=str(keep.resource_id),
                details={
                    "keep_id": str(keep.id),
                    "reason": keep.reason,
                    "expires_at": None if keep.expires_at is None else keep.expires_at.isoformat(),
                    "rules": rules,
                },
            )

    async def reconsider(
        self,
        organization_id: UUID,
        *,
        resource_type: str,
        resource_id: UUID,
        actor_user_id: UUID | None,
        change: ChangeOf | None,
        via: str | None = None,
    ) -> int:
        """Judge one changed resource's open findings again, at once, and return how many closed.

        For a change made outside the Review menu - a publish, a retimed routine, a
        sync source run less often, a revoked key. Only the rules with an open
        finding on the resource run, and they are judged as the nightly pass judges
        them: one no rule raises any more, or whose resource is kept or now serves
        a flagged one, is closed, the rest refreshed. A finding the change newly
        deserves waits for the nightly pass, which judges every rule at once. A
        routine or base switched off by hand also ends the pause planned for it.

        Each finding closed is recorded for History as `actor_user_id` making
        `change`; `None` for a change whose own entry History already counts, an
        archive, a pause or a revocation, so it is not listed twice. A change given as
        a callable is worked out only when it settled something. `via` names what
        acted for the person when it was not them, such as `promotion`. A change in
        `STALE_AFTER` closes the suggestions it names however they judge.
        """
        changed = (resource_type, resource_id)
        if resource_type in RULE_TYPES.values():
            await call_off_paused(
                self.db,
                organization_id,
                resource_type=resource_type,
                resource_id=resource_id,
                actor_user_id=actor_user_id,
                now=datetime.now(UTC),
            )
        if not await housekeeping_repo.open_findings(
            self.db,
            organization_id=organization_id,
            resource_type=resource_type,
            resource_id=resource_id,
        ):
            return 0
        settings = await self._resolved(organization_id)
        if settings is None or not settings.enabled:
            return 0
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, organization_id)
        at = datetime.now(UTC)
        evidence_as_of = await UsageService(self.db).as_of() or at
        rule_input = RuleInput(
            db=self.db, organization_id=organization_id, settings=settings, now=at
        )
        open_now = await housekeeping_repo.open_findings(self.db, organization_id=organization_id)
        findings = [
            finding
            for finding in open_now
            if (finding.resource_type, finding.resource_id) == changed
        ]
        rules = [
            RULES_BY_KEY[key]
            for key in sorted({finding.rule for finding in findings})
            if key in RULES_BY_KEY
        ]
        wanted = await self._wanted(
            rule_input,
            rules,
            flagged_elsewhere={(finding.resource_type, finding.resource_id) for finding in open_now}
            - {changed},
        )
        stale = (
            STALE_AFTER.get(change.what, frozenset())
            if isinstance(change, HousekeepingChange)
            else frozenset()
        )
        settled = []
        for finding in findings:
            candidate = (
                None
                if finding.rule in stale
                else wanted.get((resource_type, resource_id, finding.rule))
            )
            await self._settle(finding, candidate, at=at, evidence_as_of=evidence_as_of)
            if candidate is None:
                settled.append(finding)
        if change is not None and settled:
            await self._resolved_by(
                settled,
                actor_user_id=actor_user_id,
                change=change if isinstance(change, HousekeepingChange) else await change(),
                via=via,
            )
        return len(settled)

    async def _resolved_by(
        self,
        findings: list[HousekeepingFinding],
        *,
        actor_user_id: UUID | None,
        change: HousekeepingChange,
        via: str | None,
    ) -> None:
        """One History entry per finding a person's change settled, under the lock held."""
        first = findings[0]
        rows = await housekeeping_repo.resources(
            self.db,
            organization_id=first.organization_id,
            resource_type=first.resource_type,
            ids=[first.resource_id],
        )
        name = housekeeping_repo.resource_name(rows[0]) if rows else None
        for finding in findings:
            await record_audit(
                self.db,
                actor_user_id=actor_user_id,
                organization_id=finding.organization_id,
                action=RESOLVED,
                target_type=finding.resource_type,
                target_id=str(finding.resource_id),
                details={
                    "finding_id": str(finding.id),
                    "rule": finding.rule,
                    "reason": finding.reason_key,
                    "params": finding.params,
                    "change": change.what,
                    "before": change.before,
                    "after": change.after,
                    "name": name,
                }
                | ({} if via is None else {"via": via}),
            )

    async def served_change(
        self, agent: Agent, *, served_before: UUID | None, what: str
    ) -> HousekeepingChange:
        """What moving the version that serves `agent` changed, for History: its model by
        label when that moved, otherwise `what` - `published` or `deployed`."""
        if served_before == agent.current_version_id:
            return HousekeepingChange(what=what)
        labels = {
            str(profile.id): profile.label
            for profile in await housekeeping_repo.model_profiles(
                self.db, organization_id=agent.organization_id
            )
        }
        before, after = [
            None if version is None else labels.get(str(version.spec.get("model_profile_id")))
            for version in [
                None
                if version_id is None
                else await agent_repo.get_version(
                    self.db, version_id, organization_id=agent.organization_id
                )
                for version_id in (served_before, agent.current_version_id)
            ]
        ]
        if before != after:
            return HousekeepingChange(what="model", before=before, after=after)
        return HousekeepingChange(what=what)

    async def freed(self, organization_id: UUID, *, resources: Sequence[tuple[str, UUID]]) -> int:
        """Offer resources an agent just stopped binding for deletion at once, and return how many.

        A skill or MCP connection archived long ago is not offered while a live agent
        binds it; the publish that drops the binding calls this so the suggestion does
        not wait for the nightly pass. Only the archived rule runs, and only for
        `resources`; one already offered, kept or still bound elsewhere is left alone.
        """
        if not resources:
            return 0
        settings = await self._resolved(organization_id)
        if settings is None or not settings.enabled:
            return 0
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, organization_id)
        at = datetime.now(UTC)
        evidence_as_of = await UsageService(self.db).as_of() or at
        open_now = await housekeeping_repo.open_findings(self.db, organization_id=organization_id)
        offered = {
            (finding.resource_type, finding.resource_id, finding.rule) for finding in open_now
        }
        asked = set(resources)
        wanted = await self._wanted(
            RuleInput(db=self.db, organization_id=organization_id, settings=settings, now=at),
            [RULES_BY_KEY[ArchivedLong.key]],
            flagged_elsewhere={
                (finding.resource_type, finding.resource_id) for finding in open_now
            },
        )
        opened = 0
        for (resource_type, resource_id, rule_key), candidate in wanted.items():
            if (resource_type, resource_id) not in asked or (
                (resource_type, resource_id, rule_key) in offered
            ):
                continue
            await housekeeping_repo.add_finding(
                self.db,
                organization_id=organization_id,
                resource_type=resource_type,
                resource_id=resource_id,
                rule=rule_key,
                reason_key=candidate.reason_key,
                params=candidate.params,
                estimated_monthly_usd=candidate.estimated_monthly_usd,
                owner_user_id=candidate.owner_user_id,
                evidence_as_of=evidence_as_of,
                now=at,
            )
            opened += 1
        return opened

    async def _wanted(
        self,
        rule_input: RuleInput,
        rules: Sequence[Rule],
        *,
        flagged_elsewhere: set[tuple[str, UUID]],
    ) -> dict[tuple[str, UUID, str], Candidate]:
        """What `rules` raise, less kept resources and those serving a flagged resource.

        `flagged_elsewhere` names resources flagged by rules not run here.
        """
        kept = {
            (keep.resource_type, keep.resource_id)
            for keep in await housekeeping_repo.active_keeps(
                self.db, organization_id=rule_input.organization_id, now=rule_input.now
            )
        }
        wanted: dict[tuple[str, UUID, str], Candidate] = {}
        for rule in rules:
            for candidate in await rule.candidates(rule_input):
                if (candidate.resource_type, candidate.resource_id) not in kept:
                    wanted[(candidate.resource_type, candidate.resource_id, rule.key)] = candidate
        flagged = {(resource_type, resource_id) for resource_type, resource_id, _ in wanted}
        flagged |= flagged_elsewhere
        return {
            key: candidate
            for key, candidate in wanted.items()
            if not any(served in flagged for served in candidate.belongs_to)
        }

    async def _settle(
        self,
        finding: HousekeepingFinding,
        candidate: Candidate | None,
        *,
        at: datetime,
        evidence_as_of: datetime,
    ) -> None:
        """Close an open finding no rule raises any more, or refresh it from its candidate."""
        if candidate is None:
            await housekeeping_repo.update_finding(
                self.db, finding=finding, update_data={"closed_at": at}
            )
            return
        await housekeeping_repo.update_finding(
            self.db,
            finding=finding,
            update_data={
                "reason_key": candidate.reason_key,
                "params": candidate.params,
                "estimated_monthly_usd": candidate.estimated_monthly_usd,
                "owner_user_id": candidate.owner_user_id,
                "evidence_as_of": evidence_as_of,
                "computed_at": at,
            },
        )

    async def findings(
        self,
        ctx: AuthContext,
        *,
        resource_type: str | None = None,
        resource_id: UUID | None = None,
        rule: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> HousekeepingFindingList:
        """The open findings the caller may act on, snoozed ones marked rather than hidden.

        None while housekeeping is switched off, which `enabled` says.
        """
        if not await self.enabled(ctx.organization_id):
            return HousekeepingFindingList(
                items=[], total=0, as_of=await UsageService(self.db).as_of(), enabled=False
            )
        visible = await self._still_applying(
            ctx.organization_id,
            await self._visible(
                ctx,
                await housekeeping_repo.open_findings(
                    self.db,
                    organization_id=ctx.organization_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    rule=rule,
                ),
            ),
        )
        page = visible[skip : skip + limit]
        return HousekeepingFindingList(
            items=await self._reads(ctx, page, snoozed=await self._snoozes(ctx, page)),
            total=len(visible),
            as_of=await UsageService(self.db).as_of(),
        )

    async def _reads(
        self,
        ctx: AuthContext,
        findings: list[HousekeepingFinding],
        *,
        snoozed: dict[UUID, datetime],
    ) -> list[HousekeepingFindingRead]:
        keys = [(finding.resource_type, finding.resource_id) for finding in findings]
        described = await describe(self.db, organization_id=ctx.organization_id, resources=keys)
        planned = await self._planned(ctx.organization_id, keys)
        money = may_see_money(ctx)
        return [
            self._read(finding, money=money, snoozed=snoozed, described=described, planned=planned)
            for finding in findings
        ]

    async def planned_actions(
        self, ctx: AuthContext, *, resource_type: str | None = None
    ) -> HousekeepingPlannedActionList:
        """The pauses the policy announced or made, then the key revocations it announced,
        that the caller may act on, each oldest first.

        None while housekeeping is switched off.
        """
        if not await self.enabled(ctx.organization_id):
            return HousekeepingPlannedActionList(items=[])
        actions = (
            []
            if resource_type == "api_key"
            else await housekeeping_repo.open_planned_actions(
                self.db, organization_id=ctx.organization_id, resource_type=resource_type
            )
        )
        revocations = await self._revocations(ctx) if resource_type in (None, "api_key") else []
        stopped = await stopped_by_hand(self.db, ctx.organization_id, actions)
        allowed: set[tuple[str, UUID]] = set()
        for kind in sorted({action.resource_type for action in actions}):
            ids = [action.resource_id for action in actions if action.resource_type == kind]
            allowed |= {
                (kind, resource_id) for resource_id in await actionable_ids(self.db, ctx, kind, ids)
            }
        pauses = [
            HousekeepingPlannedActionRead(
                id=action.id,
                resource_type=action.resource_type,
                resource_id=action.resource_id,
                warned_at=action.warned_at,
                due_at=action.due_at,
                done_at=action.done_at,
                source_ids=[UUID(str(source_id)) for source_id in source_ids(action)],
            )
            for action in actions
            if (action.resource_type, action.resource_id) in allowed
            and (action.resource_type, action.resource_id) not in stopped
        ]
        items = pauses + revocations
        described = await describe(
            self.db,
            organization_id=ctx.organization_id,
            resources=[(item.resource_type, item.resource_id) for item in items],
        )
        return HousekeepingPlannedActionList(
            items=[
                _described(item, described.get((item.resource_type, item.resource_id)))
                for item in items
            ]
        )

    async def _revocations(self, ctx: AuthContext) -> list[HousekeepingPlannedActionRead]:
        """The warned API keys the caller may keep, with the day each is revoked."""
        settings = await self._resolved(ctx.organization_id)
        if settings is None or not settings.key_auto_revoke_policy.enabled:
            return []
        days = settings.key_auto_revoke_policy.days
        kept = await self._kept_keys(ctx.organization_id)
        warned = [
            (*dates, key)
            for key in await api_key_repo.live_issued(
                self.db, organization_id=ctx.organization_id, now=datetime.now(UTC)
            )
            if (dates := revocation(key, days=days, kept=kept)) is not None
        ]
        allowed = await keepable_ids(self.db, ctx, "api_key", [key.id for *_, key in warned])
        return [
            HousekeepingPlannedActionRead(
                id=key.id,
                kind="revoke",
                resource_type="api_key",
                resource_id=key.id,
                warned_at=warned_at,
                due_at=due,
                done_at=None,
                source_ids=[],
            )
            for warned_at, due, key in sorted(warned, key=lambda row: (row[0], row[2].id))
            if key.id in allowed
        ]

    async def _kept_keys(self, organization_id: UUID) -> set[UUID]:
        return {
            keep.resource_id
            for keep in await housekeeping_repo.active_keeps(
                self.db, organization_id=organization_id, now=datetime.now(UTC)
            )
            if keep.resource_type == "api_key"
        }

    async def _resolved(self, organization_id: UUID) -> HousekeepingSettingsRead | None:
        organization = await organization_repo.get_by_id(self.db, organization_id)
        return (
            None if organization is None else resolve_settings(organization.housekeeping_settings)
        )

    async def _planned(
        self, organization_id: UUID, resources: list[tuple[str, UUID]]
    ) -> dict[tuple[str, UUID], HousekeepingPlanned]:
        """The pending automatic action on each of these resources that has one."""
        wanted = set(resources)
        pending = [
            action
            for action in await housekeeping_repo.open_planned_actions(
                self.db, organization_id=organization_id
            )
            if action.done_at is None and (action.resource_type, action.resource_id) in wanted
        ]
        stopped = await stopped_by_hand(self.db, organization_id, pending)
        planned: dict[tuple[str, UUID], HousekeepingPlanned] = {
            (action.resource_type, action.resource_id): HousekeepingPlanned(
                kind="pause", warned_at=action.warned_at, due_at=action.due_at
            )
            for action in pending
            if (action.resource_type, action.resource_id) not in stopped
        }
        key_ids = [resource_id for kind, resource_id in wanted if kind == "api_key"]
        settings = await self._resolved(organization_id) if key_ids else None
        if settings is not None and settings.key_auto_revoke_policy.enabled:
            rows = await housekeeping_repo.resources(
                self.db, organization_id=organization_id, resource_type="api_key", ids=key_ids
            )
            kept = await self._kept_keys(organization_id)
            for key in (row for row in rows if isinstance(row, ApiKey)):
                dates = revocation(key, days=settings.key_auto_revoke_policy.days, kept=kept)
                if dates is not None:
                    planned[("api_key", key.id)] = HousekeepingPlanned(
                        kind="revoke", warned_at=dates[0], due_at=dates[1]
                    )
        return planned

    async def actionable(self, ctx: AuthContext, *, now: datetime) -> list[HousekeepingFinding]:
        """The open findings the caller may act on at `now`, less the ones they snoozed."""
        if not await self.enabled(ctx.organization_id):
            return []
        visible = await self._still_applying(
            ctx.organization_id,
            await self._visible(
                ctx,
                await housekeeping_repo.open_findings(self.db, organization_id=ctx.organization_id),
            ),
        )
        snoozed = await self._snoozes(ctx, visible, now=now)
        return [finding for finding in visible if finding.id not in snoozed]

    async def organization_wide(self, organization_id: UUID) -> list[HousekeepingFinding]:
        """Every open finding of the organization that still applies, whoever may act on it."""
        if not await self.enabled(organization_id):
            return []
        return await self._still_applying(
            organization_id,
            await housekeeping_repo.open_findings(self.db, organization_id=organization_id),
        )

    async def weekly(
        self, ctx: AuthContext, *, now: datetime | None = None
    ) -> HousekeepingWeeklySeries:
        """At the end of each of the last eight weeks, how many resources the caller had to review.

        Weeks start on Monday in the caller's own time zone. The current week is what
        `summary` counts now. An earlier one counts what was open at its end, snoozed
        or not, since neither a snooze nor a resource's state then can be read back.
        """
        now = now or datetime.now(UTC)
        money = may_see_money(ctx)
        if not await self.enabled(ctx.organization_id):
            return HousekeepingWeeklySeries(weeks=[], money_visible=money)
        user = None if ctx.user_id is None else await user_repo.get_by_id(self.db, ctx.user_id)
        starts = week_starts(now, zone_of(user.time_zone if user else None))
        quote = await self._quote(ctx) if money else None
        history = await self._visible_in_history(
            ctx,
            await housekeeping_repo.findings_open_since(
                self.db, organization_id=ctx.organization_id, since=starts[1]
            ),
        )
        weeks = [
            _week(
                start,
                [
                    finding
                    for finding in history
                    if finding.first_seen_at < end
                    and (finding.closed_at is None or finding.closed_at >= end)
                ],
                quote=quote,
            )
            for start, end in pairwise(starts)
        ]
        weeks.append(_week(starts[-1], await self.actionable(ctx, now=now), quote=quote))
        return HousekeepingWeeklySeries(weeks=weeks, money_visible=money)

    async def _quote(self, ctx: AuthContext) -> ReportingQuote:
        """The organization's persisted reporting quote, which the console converts with."""
        return await CurrencyService(self.db).reporting_quote(ctx.organization_id)

    async def summary(self, ctx: AuthContext) -> HousekeepingSummary:
        """Per resource type, how many resources the caller has to review and since when.

        One resource with several findings counts once, and its saving is the largest
        of theirs: the suggestions are alternatives, so their savings do not add up.
        """
        money = may_see_money(ctx)
        enabled = await self.enabled(ctx.organization_id)
        grouped: dict[str, list[HousekeepingFinding]] = defaultdict(list)
        for finding in await self.actionable(ctx, now=datetime.now(UTC)):
            grouped[finding.resource_type].append(finding)
        quote = await self._quote(ctx) if money else None
        items = [
            HousekeepingSummaryItem(
                resource_type=resource_type,
                count=len({finding.resource_id for finding in findings}),
                oldest_since=min(finding.first_seen_at for finding in findings),
                newest_since=max(finding.first_seen_at for finding in findings),
                estimated_monthly_usd=_largest_saving_each(findings) if money else None,
                estimated_monthly_reported=_reported_saving_each(findings, quote),
            )
            for resource_type, findings in sorted(grouped.items())
        ]
        return HousekeepingSummary(
            items=items,
            as_of=await UsageService(self.db).as_of(),
            money_visible=money,
            enabled=enabled,
        )

    async def record_keep(self, ctx: AuthContext, data: HousekeepingKeepCreate) -> HousekeepingKeep:
        """Keep a resource for the whole organization, closing its open findings.

        Raises:
            NotFoundError: The caller may not act on the resource, or it does not exist.
            AlreadyExistsError: The resource is already kept.
        """
        if data.resource_id not in await keepable_ids(
            self.db, ctx, data.resource_type, [data.resource_id]
        ):
            raise _not_found(data.resource_type, data.resource_id)
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, ctx.organization_id)
        now = datetime.now(UTC)
        current = await housekeeping_repo.unrevoked_keep(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=data.resource_type,
            resource_id=data.resource_id,
        )
        if current is not None:
            if current.expires_at is None or current.expires_at > now:
                raise AlreadyExistsError(
                    message="This resource is already kept",
                    details={"keep_id": current.id},
                )
            await housekeeping_repo.revoke_keep(
                self.db, keep=current, revoked_by_user_id=None, now=now
            )
        duration = KEEP_DURATIONS[data.duration]
        keep = await housekeeping_repo.create_keep(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=data.resource_type,
            resource_id=data.resource_id,
            decided_by_user_id=ctx.subject_id,
            reason=data.reason,
            note=data.note or None,
            expires_at=None if duration is None else now + duration,
        )
        for finding in await housekeeping_repo.open_findings(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=data.resource_type,
            resource_id=data.resource_id,
        ):
            await housekeeping_repo.update_finding(
                self.db, finding=finding, update_data={"closed_at": keep.created_at}
            )
        await call_off_kept(
            self.db,
            ctx.organization_id,
            resource_type=data.resource_type,
            resource_id=data.resource_id,
            actor_user_id=ctx.subject_id,
            now=keep.created_at,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="housekeeping.keep_recorded",
            target_type=data.resource_type,
            target_id=str(data.resource_id),
            details={
                "reason": data.reason,
                "expires_at": None if keep.expires_at is None else keep.expires_at.isoformat(),
            },
        )
        return keep

    async def revoke_keep(self, ctx: AuthContext, keep_id: UUID) -> None:
        """Withdraw a keep, and give back at once what recording it closed.

        Anyone who may act on the resource may withdraw it; its author only while they
        still may.
        The findings it closed reopen with their first-seen dates, unless the rule has
        raised the same one again since, and are judged again at once: one that no
        longer holds closes. A pause it called off returns with its date and its
        original warning, while that date is still ahead; one already past waits for
        the nightly pass to warn afresh.

        Raises:
            NotFoundError: No such active keep the caller may withdraw.
        """
        keep = await housekeeping_repo.get_keep(
            self.db, keep_id, organization_id=ctx.organization_id
        )
        if keep is None or keep.revoked_at is not None:
            raise NotFoundError(message="Keep not found", details={"keep_id": keep_id})
        if keep.resource_id not in await keepable_ids(
            self.db, ctx, keep.resource_type, [keep.resource_id]
        ):
            raise NotFoundError(message="Keep not found", details={"keep_id": keep_id})
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, ctx.organization_id)
        now = datetime.now(UTC)
        await housekeeping_repo.revoke_keep(
            self.db, keep=keep, revoked_by_user_id=ctx.subject_id, now=now
        )
        await self._restore(keep, now=now)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="housekeeping.keep_revoked",
            target_type=keep.resource_type,
            target_id=str(keep.resource_id),
            details={"keep_id": str(keep.id), "reason": keep.reason},
        )

    async def _restore(self, keep: HousekeepingKeep, *, now: datetime) -> None:
        findings, actions = await housekeeping_repo.closed_by_keep(self.db, keep=keep)
        raised = {
            finding.rule
            for finding in await housekeeping_repo.open_findings(
                self.db,
                organization_id=keep.organization_id,
                resource_type=keep.resource_type,
                resource_id=keep.resource_id,
            )
        }
        for finding in findings:
            if finding.rule not in raised:
                await housekeeping_repo.update_finding(
                    self.db, finding=finding, update_data={"closed_at": None}
                )
        pending = await housekeeping_repo.open_planned_actions(
            self.db, organization_id=keep.organization_id, resource_type=keep.resource_type
        )
        organization = (
            await organization_repo.get_by_id(self.db, keep.organization_id) if actions else None
        )
        allowed = organization is not None and pause_allowed(
            resolve_settings(organization.housekeeping_settings), keep.resource_type
        )
        for action in actions:
            if (
                allowed
                and action.due_at > now
                and not any(open_action.resource_id == keep.resource_id for open_action in pending)
            ):
                await housekeeping_repo.update_planned_action(
                    self.db, action=action, update_data={"closed_at": None, "closed_reason": None}
                )
                await record_audit(
                    self.db,
                    actor_user_id=None,
                    organization_id=keep.organization_id,
                    action=PAUSE_REPLANNED,
                    target_type=action.resource_type,
                    target_id=str(action.resource_id),
                    details={"rule": action.rule, "due_at": action.due_at.isoformat()},
                )
                await NotificationService(self.db).housekeeping_pause_restored(action.id)
        await self.reconsider(
            keep.organization_id,
            resource_type=keep.resource_type,
            resource_id=keep.resource_id,
            actor_user_id=None,
            change=None,
        )

    async def snooze(
        self, ctx: AuthContext, finding_id: UUID, duration: SnoozeDuration
    ) -> HousekeepingSnooze:
        """Hide one finding from the caller alone, until the period ends."""
        finding = await self._visible_finding(ctx, finding_id)
        snooze = await housekeeping_repo.set_snooze(
            self.db,
            user_id=ctx.subject_id,
            finding_id=finding.id,
            organization_id=ctx.organization_id,
            until=datetime.now(UTC) + SNOOZE_DURATIONS[duration],
        )
        await self._audit_personal(
            ctx,
            SNOOZED,
            finding.resource_type,
            finding.resource_id,
            {
                "finding_id": str(finding.id),
                "rule": finding.rule,
                "until": snooze.until.isoformat(),
            },
        )
        return snooze

    async def mute(self, ctx: AuthContext, resource_type: str, resource_id: UUID) -> None:
        """Never remind the caller about a resource again, by any rule; others still see it.

        Raises:
            NotFoundError: The caller may not act on the resource, or it does not exist.
        """
        if resource_id not in await actionable_ids(self.db, ctx, resource_type, [resource_id]):
            raise _not_found(resource_type, resource_id)
        if await housekeeping_repo.set_mute(
            self.db,
            user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
            resource_id=resource_id,
        ):
            await self._audit_personal(ctx, MUTED, resource_type, resource_id)

    async def mutes(self, ctx: AuthContext, *, resource_type: str | None) -> HousekeepingMuteList:
        """The resources of one type, or of every type, the caller chose never to be reminded
        about, that still exist and that they may still act on, the latest first."""
        if ctx.user_id is None:
            return HousekeepingMuteList(items=[])
        mutes = await housekeeping_repo.mutes_of_type(
            self.db,
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
        )
        allowed = await self._per_type(
            ctx, [(mute.resource_type, mute.resource_id) for mute in mutes], actionable_ids
        )
        mutes = [mute for mute in mutes if (mute.resource_type, mute.resource_id) in allowed]
        described = await describe(self.db, organization_id=ctx.organization_id, resources=allowed)
        return HousekeepingMuteList(
            items=[
                HousekeepingMuteRead(
                    resource_type=mute.resource_type,
                    resource_id=mute.resource_id,
                    resource_name=about.name,
                    parent_id=about.parent_id,
                    owner=about.owner,
                    identity=about.identity,
                    muted_at=mute.created_at,
                )
                for mute in mutes
                if (about := described.get((mute.resource_type, mute.resource_id))) is not None
            ]
        )

    async def unmute(self, ctx: AuthContext, resource_type: str, resource_id: UUID) -> None:
        """Remind the caller about a resource again."""
        if await housekeeping_repo.delete_mute(
            self.db,
            user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
            resource_id=resource_id,
        ):
            await self._audit_personal(ctx, UNMUTED, resource_type, resource_id)

    async def _audit_personal(
        self,
        ctx: AuthContext,
        action: str,
        resource_type: str,
        resource_id: UUID,
        details: dict[str, JsonValue] | None = None,
    ) -> None:
        """A choice that is the caller's alone: History shows it in their own view only."""
        rows = await housekeeping_repo.resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
            ids=[resource_id],
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=action,
            target_type=resource_type,
            target_id=str(resource_id),
            details={
                "name": housekeeping_repo.resource_name(rows[0]) if rows else None,
                **(details or {}),
            },
        )

    async def keeps(self, ctx: AuthContext, *, resource_type: str | None) -> HousekeepingKeepList:
        """The keeps in effect on resources of one type, or of every type, that the caller
        may act on, each with who decided it; none while housekeeping is switched off."""
        if not await self.enabled(ctx.organization_id):
            return HousekeepingKeepList(items=[])
        keeps = await housekeeping_repo.active_keeps(
            self.db,
            organization_id=ctx.organization_id,
            now=datetime.now(UTC),
            resource_type=resource_type,
        )
        allowed = await self._per_type(
            ctx, [(keep.resource_type, keep.resource_id) for keep in keeps], keepable_ids
        )
        keeps = [keep for keep in keeps if (keep.resource_type, keep.resource_id) in allowed]
        return HousekeepingKeepList(items=await self._keep_reads(ctx, keeps))

    async def _per_type(
        self,
        ctx: AuthContext,
        resources: list[tuple[str, UUID]],
        allowed: Callable[[AsyncSession, AuthContext, str, list[UUID]], Awaitable[set[UUID]]],
    ) -> list[tuple[str, UUID]]:
        """The resources `allowed` admits for the caller, each type asked on its own."""
        admitted: set[tuple[str, UUID]] = set()
        for kind in sorted({resource_type for resource_type, _ in resources}):
            ids = [resource_id for resource_type, resource_id in resources if resource_type == kind]
            admitted |= {
                (kind, resource_id) for resource_id in await allowed(self.db, ctx, kind, ids)
            }
        return [resource for resource in resources if resource in admitted]

    async def history(
        self,
        ctx: AuthContext,
        *,
        skip: int = 0,
        limit: int = 50,
        own: bool = False,
        actor_user_id: UUID | None = None,
        resource_type: str | None = None,
        resource_id: UUID | None = None,
    ) -> HousekeepingHistoryList:
        """What was decided and done about housekeeping, newest first, as far as the caller
        may read it: all of it for whoever manages the organization's settings, unless
        `own` asks for their part alone; `actor_user_id`, `resource_type` and `resource_id`
        narrow it."""
        return await read_history(
            self.db,
            ctx,
            skip=skip,
            limit=limit,
            own=own,
            actor_user_id=actor_user_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )

    async def _keep_reads(
        self, ctx: AuthContext, keeps: list[HousekeepingKeep]
    ) -> list[HousekeepingKeepRead]:
        authors = await user_repo.get_many(
            self.db, [keep.decided_by_user_id for keep in keeps if keep.decided_by_user_id]
        )
        described = await describe(
            self.db,
            organization_id=ctx.organization_id,
            resources=[(keep.resource_type, keep.resource_id) for keep in keeps],
        )
        settings = await self.settings(ctx) if keeps else None
        returning = (
            await housekeeping_repo.kept_planned_actions(
                self.db,
                organization_id=ctx.organization_id,
                resource_ids=[keep.resource_id for keep in keeps],
                due_after=datetime.now(UTC),
            )
            if settings is not None
            else []
        )
        reads = []
        for keep in keeps:
            read = HousekeepingKeepRead.model_validate(keep)
            if settings is not None and pause_allowed(settings, keep.resource_type):
                read.pause_returns_on = _pause_returning(keep, returning)
            author = authors.get(keep.decided_by_user_id) if keep.decided_by_user_id else None
            read.decided_by_name = None if author is None else author.full_name
            about = described.get((keep.resource_type, keep.resource_id), Description())
            read.resource_name, read.parent_id = about.name, about.parent_id
            read.owner, read.identity = about.owner, about.identity
            reads.append(read)
        return reads

    async def unsnooze(self, ctx: AuthContext, finding_id: UUID) -> None:
        finding = await self._visible_finding(ctx, finding_id)
        if await housekeeping_repo.delete_snooze(
            self.db, user_id=ctx.subject_id, finding_id=finding.id
        ):
            await self._audit_personal(
                ctx,
                UNSNOOZED,
                finding.resource_type,
                finding.resource_id,
                {"finding_id": str(finding.id), "rule": finding.rule},
            )

    async def usage(
        self,
        ctx: AuthContext,
        resource_type: str,
        resource_id: UUID,
        *,
        now: datetime | None = None,
    ) -> ResourceUsageRead:
        """What the Usage card of one resource shows: last use, keep, cost and dependants.

        Raises:
            NotFoundError: The caller may not act on the resource, or it does not exist.
        """
        if resource_id not in await actionable_ids(self.db, ctx, resource_type, [resource_id]):
            raise _not_found(resource_type, resource_id)
        now = now or datetime.now(UTC)
        usage = UsageService(self.db)
        last_used_at: datetime | None = None
        last_used_by: UUID | None = None
        unused_since: datetime | None = None
        never_used = False
        if resource_type == "workflow":
            last_used_at = (
                await housekeeping_repo.last_workflow_runs(
                    self.db, organization_id=ctx.organization_id, workflow_ids=[resource_id]
                )
            ).get(resource_id)
            unused_since = last_used_at or await self._workflow_baseline(ctx, resource_id)
        elif resource_type == "eval_suite":
            last_used_at = await eval_suite_repo.last_started_at(
                self.db, resource_id, organization_id=ctx.organization_id
            )
        else:
            last_use = (await usage.last_uses(ctx.organization_id, resource_type, [resource_id]))[
                resource_id
            ]
            last_used_at = last_use.last_used_at
            last_used_by = last_use.last_used_by_user_id
            unused_since = last_use.unused_since
            never_used = last_use.never_used
        keep_read = await self._keep_of(ctx, resource_type, resource_id, now=now)
        cost: Decimal | None = None
        if may_see_money(ctx) and resource_type == "knowledge_base":
            spend = await housekeeping_repo.sync_spend_since(
                self.db,
                organization_id=ctx.organization_id,
                since=now - COST_WINDOW,
                knowledge_base_id=resource_id,
            )
            cost = sum(spend.values(), Decimal(0)) if spend else None
        elif may_see_money(ctx) and resource_type == "workflow":
            cost = await workflow_run_repo.spent_since(
                self.db,
                organization_id=ctx.organization_id,
                workflow_id=resource_id,
                since=now - COST_WINDOW,
            )
        elif may_see_money(ctx) and resource_type in ("agent", "routine", "watch"):
            cost = await housekeeping_repo.spend_since(
                self.db,
                organization_id=ctx.organization_id,
                resource_type=resource_type,
                resource_id=resource_id,
                since=now - COST_WINDOW,
            )
        eval_cost: Decimal | None = None
        if cost is not None and resource_type == "agent":
            eval_cost = (
                await housekeeping_repo.evaluation_spend_since(
                    self.db,
                    organization_id=ctx.organization_id,
                    agent_ids=[resource_id],
                    since=now - COST_WINDOW,
                )
            ).get(resource_id, Decimal(0))
            cost -= eval_cost
        fires: int | None = None
        read_days: int | None = None
        syncs: int | None = None
        if resource_type in ("routine", "watch"):
            fires = await housekeeping_repo.fires_since(
                self.db,
                organization_id=ctx.organization_id,
                resource_type=resource_type,
                resource_id=resource_id,
                since=now - COST_WINDOW,
            )
        if resource_type == "knowledge_base":
            syncs = await housekeeping_repo.syncs_since(
                self.db,
                organization_id=ctx.organization_id,
                knowledge_base_id=resource_id,
                since=now - COST_WINDOW,
            )
        if resource_type in READ_DAY_TYPES:
            read_days = (
                await housekeeping_repo.read_day_counts(
                    self.db,
                    organization_id=ctx.organization_id,
                    resource_type=resource_type,
                    since=(now - READ_WINDOW).date(),
                )
            ).get(resource_id, 0)
        mcp = await self._mcp_usage(ctx, resource_id) if resource_type == "mcp_connection" else None
        chats: int | None = None
        if resource_type == "channel_bot":
            chats = (
                await housekeeping_repo.bot_chats_since(
                    self.db,
                    organization_id=ctx.organization_id,
                    bot_ids=[resource_id],
                    since=now - COST_WINDOW,
                )
            ).get(resource_id, 0)
        suite_usage: EvalSuiteUsage | None = None
        if resource_type == "eval_suite":
            activity = await housekeeping_repo.suite_activity(
                self.db,
                organization_id=ctx.organization_id,
                suite_id=resource_id,
                since=now - COST_WINDOW,
            )
            suite_usage = EvalSuiteUsage(
                runs_30d=len(activity.run_ids),
                scheduled_30d=activity.scheduled,
                after_change_30d=activity.after_change,
            )
            # Only a holder of `runs:view` reaches a suite here, and that sees money.
            cost = await housekeeping_repo.eval_runs_cost(
                self.db, organization_id=ctx.organization_id, eval_run_ids=activity.run_ids
            )
        workflow_usage: WorkflowUsage | None = None
        if resource_type == "workflow":
            activity = await housekeeping_repo.workflow_activity(
                self.db,
                organization_id=ctx.organization_id,
                workflow_id=resource_id,
                since=now - COST_WINDOW,
            )
            workflow_usage = WorkflowUsage(
                runs_30d=activity.runs, last_trigger=activity.last_trigger
            )
        dependants, hidden = await self._dependants(ctx, resource_type, resource_id)
        return ResourceUsageRead(
            resource_type=resource_type,
            resource_id=resource_id,
            last_used_at=last_used_at,
            last_used_by_user_id=last_used_by,
            unused_since=unused_since,
            as_of=await usage.as_of(),
            keep=keep_read,
            planned_action=(
                await self._planned(ctx.organization_id, [(resource_type, resource_id)])
            ).get((resource_type, resource_id)),
            muted=(resource_type, resource_id) in await self._mutes(ctx),
            cost_30d_usd=cost,
            eval_cost_30d_usd=eval_cost,
            never_used=never_used,
            fires_30d=fires,
            read_days_60d=read_days,
            syncs_30d=syncs,
            mcp=mcp,
            chats_30d=chats,
            eval_suite=suite_usage,
            workflow=workflow_usage,
            dependants=dependants,
            hidden_dependants=hidden,
        )

    async def member_estate(
        self, ctx: AuthContext, membership_id: UUID, *, now: datetime | None = None
    ) -> HousekeepingMemberEstate:
        """What an inactive member owns here, for somebody who may review them.

        Raises:
            NotFoundError: The caller may not review the member, or no open suggestion
                says the member stopped acting here.
        """
        member, review = await self._inactive_member(ctx, membership_id)
        now = now or datetime.now(UTC)
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        settings = resolve_settings(organization.housekeeping_settings if organization else None)
        since = now - timedelta(days=settings.member_inactive.days)
        estate = await estate_of(
            self.db,
            organization_id=ctx.organization_id,
            user_id=member.user_id,
            since=since,
            now=now,
        )
        removal = None
        if _removal_refusal(ctx, member, review, settings, now) is None:
            removal = HousekeepingMemberRemoval(
                days_inactive=_inactive_days(member, now),
                threshold_days=settings.member_removal.days,
                revokes=await removal_steps(
                    self.db, organization_id=ctx.organization_id, user_id=member.user_id
                ),
                owned=len(estate.entries) + estate.personal,
            )
        return HousekeepingMemberEstate(
            membership_id=member.id,
            user_id=member.user_id,
            name=housekeeping_repo.resource_name(member),
            since=since,
            inactive_user_ids=sorted(await self._inactive_user_ids(ctx, since)),
            removal=removal,
            items=[
                HousekeepingEstateItem(
                    resource_type=entry.resource_type,
                    resource_id=entry.resource_id,
                    name=entry.name,
                    others_use=entry.others_use,
                    actions=list(entry.actions),
                    agent_id=entry.agent_id,
                )
                for entry in estate.entries
            ],
            personal=estate.personal,
        )

    async def remove_member(
        self, ctx: AuthContext, membership_id: UUID, *, now: datetime | None = None
    ) -> None:
        """Remove a reviewed inactive member from the organization, as the caller.

        Every condition the review offered removal on is checked again here, then the
        members page's own removal runs, with its rank and last-Owner checks and its audit
        entry. History records it against the review, which closes on the next pass.

        Raises:
            NotFoundError: The caller may not review the member, or no open suggestion
                says the member stopped acting here.
            BadRequestError: Removal is not offered for this member now.
        """
        member, review = await self._inactive_member(ctx, membership_id)
        name = member.user.full_name
        # The same locks MemberService.remove takes, in its order, taken before the checks
        # so a member who acts again or moves to the directory meanwhile is not removed.
        if ctx.user_id is not None:
            await user_repo.hold_key_share(self.db, [ctx.user_id])
        locked = await member_repo.get(
            self.db, organization_id=ctx.organization_id, user_id=member.user_id, for_update=True
        )
        if locked is None:
            raise _not_found("member", membership_id)
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        settings = resolve_settings(organization.housekeeping_settings if organization else None)
        refusal = _removal_refusal(ctx, locked, review, settings, now or datetime.now(UTC))
        if refusal is not None:
            raise BadRequestError(message=refusal, details={"membership_id": membership_id})
        await MemberService(self.db).remove(ctx.organization_id, member.user_id, ctx)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=MEMBER_REMOVED_ON_REVIEW,
            target_type="member",
            target_id=str(membership_id),
            details={"finding_id": str(review.id), **({"name": name} if name else {})},
        )

    async def _tell_member_inactive(self, finding: HousekeepingFinding) -> None:
        """Tell those who manage members of a suggestion to review one, as it opens."""
        days, owned = finding.params.get("days"), finding.params.get("owned")
        for member in await housekeeping_repo.resources(
            self.db,
            organization_id=finding.organization_id,
            resource_type="member",
            ids=[finding.resource_id],
        ):
            await NotificationService(self.db).housekeeping_member_inactive(
                organization_id=finding.organization_id,
                finding_id=finding.id,
                membership_id=member.id,
                member_name=housekeeping_repo.resource_name(member),
                days=days if isinstance(days, int) else 0,
                owned=owned if isinstance(owned, int) else 0,
            )

    async def _inactive_cutoff(self, ctx: AuthContext, now: datetime) -> datetime:
        """Members who last acted here before this have stopped acting, by the org's threshold."""
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        days = resolve_settings(
            organization.housekeeping_settings if organization else None
        ).member_inactive.days
        return now - timedelta(days=days)

    async def _inactive_user_ids(self, ctx: AuthContext, cutoff: datetime) -> set[UUID]:
        members = await member_repo.inactive_since(
            self.db, organization_id=ctx.organization_id, cutoff=cutoff
        )
        return {member.user_id for member in members}

    async def _inactive_member(
        self, ctx: AuthContext, membership_id: UUID
    ) -> tuple[OrganizationMember, HousekeepingFinding]:
        """The member and the open suggestion to review them, when the caller may."""
        member = await member_estate_repo.member(
            self.db, organization_id=ctx.organization_id, membership_id=membership_id
        )
        if member is None or membership_id not in await actionable_ids(
            self.db, ctx, "member", [membership_id]
        ):
            raise _not_found("member", membership_id)
        reviews = await housekeeping_repo.open_findings(
            self.db,
            organization_id=ctx.organization_id,
            resource_type="member",
            resource_id=membership_id,
            rule="member_inactive",
        )
        if not reviews:
            raise _not_found("member", membership_id)
        return member, reviews[0]

    async def wind_down(
        self, ctx: AuthContext, membership_id: UUID, data: HousekeepingWindDown
    ) -> HousekeepingWindDownResult:
        """Archive, pause, revoke or hand over an inactive member's items, or undo a wind-down.

        Each item goes through the service that owns it, as the caller, in a savepoint of its
        own: one refusal leaves the others done. An item that is not the member's, or is
        personal, is refused here, and so is a hand-over to the member or to anyone else who
        stopped acting here; a hand-over leaves the member no grant on it. What is done counts in History against the review, and
        one entry records the whole step.

        Raises:
            NotFoundError: The caller may not review the member, or no open suggestion
                says the member stopped acting here.
        """
        member, review = await self._inactive_member(ctx, membership_id)
        returned = _acted_since(review, member.last_active_at)
        # Handing an item to the member under review, or to someone who stopped acting too,
        # only moves the review on to them.
        unfit = {member.user_id}
        if any(item.action == "transfer" for item in data.items):
            cutoff = await self._inactive_cutoff(ctx, datetime.now(UTC))
            unfit |= await self._inactive_user_ids(ctx, cutoff)
        order = sorted(range(len(data.items)), key=lambda index: _step_rank(data.items[index]))
        answered: dict[int, HousekeepingWindDownOutcome] = {}
        with winding_down(review):
            for index in order:
                answered[index] = await self._wind_down_one(
                    ctx, member, data.items[index], returned=returned, unfit=unfit
                )
        outcomes = [answered[index] for index in range(len(data.items))]
        done = [outcome for outcome in outcomes if outcome.done]
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=WOUND_DOWN,
            target_type="member",
            target_id=str(member.id),
            details={
                "finding_id": str(review.id),
                "done": len(done),
                "refused": len(outcomes) - len(done),
                "actions": sorted({outcome.action for outcome in done}),
            },
        )
        return HousekeepingWindDownResult(outcomes=outcomes)

    async def _wind_down_one(
        self,
        ctx: AuthContext,
        member: OrganizationMember,
        item: HousekeepingWindDownItem,
        *,
        returned: bool,
        unfit: set[UUID],
    ) -> HousekeepingWindDownOutcome:
        early = None
        if returned and item.action not in ("unarchive", "resume"):
            early = "The member has acted here again since the review opened"
        elif item.to_user_id == member.user_id:
            early = "The new owner can't be the member under review"
        elif item.to_user_id in unfit:
            early = "The new owner has stopped acting here too"
        if early is not None:
            return HousekeepingWindDownOutcome(
                resource_type=item.resource_type,
                resource_id=item.resource_id,
                action=item.action,
                done=False,
                message=early,
            )
        rows = await housekeeping_repo.resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=item.resource_type,
            ids=[item.resource_id],
        )
        refused = "This is not one of the member's items in the organization"
        if rows and is_theirs(rows[0], member.user_id):
            try:
                async with self.db.begin_nested():
                    await act(self.db, ctx, rows[0], item.action, to_user_id=item.to_user_id)
                refused = ""
            except AppException as exc:
                refused = exc.message
        return HousekeepingWindDownOutcome(
            resource_type=item.resource_type,
            resource_id=item.resource_id,
            action=item.action,
            done=not refused,
            message=refused or None,
        )

    async def item(
        self,
        ctx: AuthContext,
        resource_type: str,
        resource_id: UUID,
        *,
        now: datetime | None = None,
    ) -> HousekeepingItemRead:
        """Everything the detail panel shows about one resource the caller may act on.

        Its suggestions are the ones the caller would see on the page, also while they
        chose Never for it, so the panel opens from the Hidden tab too; none while
        housekeeping is switched off. Amounts follow `may_see_money`, and the history
        is the History tab's, newest first.

        Raises:
            NotFoundError: The caller may not act on the resource, or it does not exist.
        """
        if resource_id not in await actionable_ids(self.db, ctx, resource_type, [resource_id]):
            raise _not_found(resource_type, resource_id)
        rows = await housekeeping_repo.resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
            ids=[resource_id],
        )
        row, key = rows[0], (resource_type, resource_id)
        now = now or datetime.now(UTC)
        money = may_see_money(ctx)
        about = (await describe(self.db, organization_id=ctx.organization_id, resources=[key])).get(
            key, Description()
        )
        findings: list[HousekeepingFinding] = []
        if await self.enabled(ctx.organization_id):
            findings = await self._still_applying(
                ctx.organization_id,
                await self._visible(
                    ctx,
                    await housekeeping_repo.open_findings(
                        self.db,
                        organization_id=ctx.organization_id,
                        resource_type=resource_type,
                        resource_id=resource_id,
                    ),
                    include_muted=True,
                ),
            )
        usage = (
            await self.usage(ctx, resource_type, resource_id, now=now)
            if resource_type in USAGE_TYPES
            else None
        )
        keep = (
            usage.keep if usage else await self._keep_of(ctx, resource_type, resource_id, now=now)
        )
        planned = (
            next(
                (
                    action
                    for action in (
                        await self.planned_actions(ctx, resource_type=resource_type)
                    ).items
                    if action.resource_id == resource_id
                ),
                None,
            )
            if resource_type in PLANNED_TYPES
            else None
        )
        last_used_at, last_used_by = (
            (usage.last_used_at, usage.last_used_by_user_id) if usage else (None, None)
        )
        if isinstance(row, ApiKey):
            last_used_at = row.last_used_at
        elif isinstance(row, OrganizationMember):
            last_used_at = row.last_active_at
        elif isinstance(row, SkillFork):
            last_used_at = await activity_repo.fork_last_used(
                self.db, organization_id=ctx.organization_id, fork_id=row.id
            )
        user = None if ctx.user_id is None else await user_repo.get_by_id(self.db, ctx.user_id)
        zone = zone_of(user.time_zone if user else None)
        reader = ActivityReader(
            self.db,
            subject=ActivitySubject(
                organization_id=ctx.organization_id,
                resource_type=resource_type,
                resource_id=resource_id,
                created_at=housekeeping_repo.created_at(row),
                label=row.label if isinstance(row, ModelProfile) else None,
                runs_kept_for=_runs_kept_for(row) if isinstance(row, Workflow) else None,
                flagged_label=next(
                    (
                        str(finding.params["profile"])
                        for finding in findings
                        if finding.rule == EXPENSIVE_MODEL and "profile" in finding.params
                    ),
                    None,
                ),
            ),
            zone=zone,
            now=now,
        )
        started = (
            await housekeeping_repo.read_days_started(self.db)
            if resource_type in READ_DAY_TYPES
            else None
        )
        activity = await reader.activity(
            starts=week_starts(now, zone, weeks=ACTIVITY_WEEKS),
            money=money,
            last_used_at=last_used_at,
            read_floor=None
            if resource_type not in READ_DAY_TYPES
            else max(started or now, now - timedelta(days=READ_DAYS_KEPT)),
        )
        monthly_cost: Decimal | None = None
        if money and resource_type in MONTH_RETENTION:
            monthly_cost = (
                usage.cost_30d_usd
                if usage is not None and usage.cost_30d_usd is not None
                else await reader.spent_since(now - COST_WINDOW)
            )
        history = await read_history(
            self.db,
            ctx,
            skip=0,
            limit=ITEM_HISTORY,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        return HousekeepingItemRead(
            resource_type=resource_type,
            resource_id=resource_id,
            name=about.name,
            identity=about.identity,
            owner=about.owner,
            parent_id=about.parent_id,
            created_at=housekeeping_repo.created_at(row),
            muted=key in await self._mutes(ctx),
            suggestions=await self._reads(
                ctx, findings, snoozed=await self._snoozes(ctx, findings)
            ),
            planned_action=planned,
            keep=keep,
            activity=activity,
            monthly_cost_usd=monthly_cost,
            monthly_costs=None if monthly_cost is None else await reader.monthly_costs(),
            timeline=await self._timeline(
                ctx,
                row,
                resource_type=resource_type,
                findings=findings,
                planned=planned,
                keep=keep,
                last_used=(last_used_at, last_used_by),
            ),
            history=history.items,
            history_total=history.total,
            usage=usage,
        )

    async def _timeline(
        self,
        ctx: AuthContext,
        row: HousekeepingResource,
        *,
        resource_type: str,
        findings: list[HousekeepingFinding],
        planned: HousekeepingPlannedActionRead | None,
        keep: HousekeepingKeepRead | None,
        last_used: tuple[datetime | None, UUID | None],
    ) -> list[HousekeepingTimelineEvent]:
        """The dated facts about one resource, oldest first."""
        events = [HousekeepingTimelineEvent(kind="created", at=housekeeping_repo.created_at(row))]
        if resource_type in ("agent", "workflow"):
            published = await activity_repo.first_published(
                self.db,
                organization_id=ctx.organization_id,
                resource_type="agent" if resource_type == "agent" else "workflow",
                resource_id=row.id,
            )
            if published is not None:
                events.append(HousekeepingTimelineEvent(kind="first_published", at=published))
        used_at, used_by = last_used
        if used_at is not None:
            events.append(
                HousekeepingTimelineEvent(kind="last_used", at=used_at, actor_user_id=used_by)
            )
        changed = await housekeeping_repo.last_change(
            self.db,
            organization_id=ctx.organization_id,
            subject=await audit_subject(
                self.db,
                organization_id=ctx.organization_id,
                resource_type=resource_type,
                resource_id=row.id,
            ),
        )
        if changed is not None:
            # History shows a member only their own entries, so somebody else's edit
            # keeps its date here but not who made it.
            readable = (
                PrincipalService.holds(ctx, Perm.ORG_SETTINGS)
                or changed.actor_user_id == ctx.user_id
            )
            events.append(
                HousekeepingTimelineEvent(
                    kind="last_changed",
                    at=changed.created_at,
                    actor_user_id=changed.actor_user_id if readable else None,
                )
            )
        if findings:
            raised = min(finding.first_seen_at for finding in findings)
            events.append(HousekeepingTimelineEvent(kind="suggestion_raised", at=raised))
        if planned is not None and planned.done_at is None:
            events.append(HousekeepingTimelineEvent(kind="action_planned", at=planned.due_at))
        if keep is not None and keep.expires_at is not None:
            events.append(HousekeepingTimelineEvent(kind="kept_until", at=keep.expires_at))
        if isinstance(row, ApiKey) and row.expires_at is not None:
            events.append(HousekeepingTimelineEvent(kind="expires", at=row.expires_at))
        return sorted(events, key=lambda event: event.at)

    async def _keep_of(
        self, ctx: AuthContext, resource_type: str, resource_id: UUID, *, now: datetime
    ) -> HousekeepingKeepRead | None:
        keep = next(
            (
                keep
                for keep in await housekeeping_repo.active_keeps(
                    self.db,
                    organization_id=ctx.organization_id,
                    now=now,
                    resource_type=resource_type,
                )
                if keep.resource_id == resource_id
            ),
            None,
        )
        return None if keep is None else (await self._keep_reads(ctx, [keep]))[0]

    async def _mcp_usage(self, ctx: AuthContext, connection_id: UUID) -> McpServerUsage | None:
        """What archiving an organization's server stops; None for a person's own connection,
        which has no health checks or outage alerts."""
        rows = await housekeeping_repo.resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type="mcp_connection",
            ids=[connection_id],
        )
        server = next(row for row in rows if isinstance(row, McpConnection))
        if server.organization_id is None:
            return None
        held = (
            await housekeeping_repo.mcp_holders(
                self.db, organization_id=ctx.organization_id, connection_ids=[connection_id]
            )
        ).get(connection_id, McpHolders())
        alerts = await housekeeping_repo.outage_alerts_since(
            self.db,
            organization_id=ctx.organization_id,
            connection_ids=[connection_id],
            since=datetime.now(UTC) - OUTAGE_WINDOW,
        )
        return McpServerUsage(
            checks_per_day=checks_per_day(enabled=server.is_enabled and server.archived_at is None),
            outage_alerts_30d=alerts.get(connection_id, 0),
            routines=held.routines,
            watches=held.watches,
            workflows=held.workflows,
        )

    async def _bot_agent(
        self, ctx: AuthContext, bot_id: UUID
    ) -> tuple[list[HousekeepingDependant], int]:
        bound = await housekeeping_repo.bound_agents(
            self.db, organization_id=ctx.organization_id, bot_ids=[bot_id]
        )
        return await self._named_agents(ctx, list(bound.values()))

    async def _suite_agent(
        self, ctx: AuthContext, suite_id: UUID
    ) -> tuple[list[HousekeepingDependant], int]:
        suites = await housekeeping_repo.resources(
            self.db, organization_id=ctx.organization_id, resource_type="eval_suite", ids=[suite_id]
        )
        agents = await housekeeping_repo.resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type="agent",
            ids=[suite.agent_id for suite in suites if isinstance(suite, EvalSuite)],
        )
        return await self._named_agents(ctx, [row for row in agents if isinstance(row, Agent)])

    async def _workflow_uses(
        self, ctx: AuthContext, workflow_id: UUID
    ) -> tuple[list[HousekeepingDependant], int]:
        """The agents its served version runs and the tables it reads or writes, named
        where the caller may view each and otherwise only counted."""
        graph = await housekeeping_repo.served_graph(
            self.db, organization_id=ctx.organization_id, workflow_id=workflow_id
        )
        agent_ids, table_ids = _graph_uses(graph)
        rows = await housekeeping_repo.resources(
            self.db, organization_id=ctx.organization_id, resource_type="agent", ids=agent_ids
        )
        agents, hidden = await self._named_agents(
            ctx, sorted((row for row in rows if isinstance(row, Agent)), key=lambda a: a.name)
        )
        tables = await housekeeping_repo.virtual_tables(
            self.db, organization_id=ctx.organization_id, table_ids=table_ids
        )
        viewable = await accessible_ids(self.db, ctx, tables, Perm.TABLES_VIEW, resource_type=TABLE)
        return [
            *agents,
            *(
                HousekeepingDependant(resource_type="table", resource_id=table.id, name=table.name)
                for table in tables
                if table.id in viewable
            ),
        ], hidden + sum(table.id not in viewable for table in tables)

    async def _named_agents(
        self, ctx: AuthContext, agents: list[Agent]
    ) -> tuple[list[HousekeepingDependant], int]:
        """These agents, named where the caller may view them and otherwise only counted."""
        viewable = await accessible_ids(self.db, ctx, agents, Perm.AGENTS_VIEW, resource_type=AGENT)
        return [
            HousekeepingDependant(resource_type="agent", resource_id=agent.id, name=agent.name)
            for agent in agents
            if agent.id in viewable
        ], sum(agent.id not in viewable for agent in agents)

    async def _workflow_baseline(self, ctx: AuthContext, workflow_id: UUID) -> datetime | None:
        """When a workflow with no run on record has been idle since: its creation.

        Unknown when its settings let retention delete runs, since the latest may be gone.
        """
        rows = await housekeeping_repo.resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type="workflow",
            ids=[workflow_id],
        )
        workflow = next(row for row in rows if isinstance(row, Workflow))
        settings = workflow.settings or {}
        if (
            settings.get("run_retention_days") is not None
            or settings.get("keep_succeeded_runs") is False
        ):
            return None
        return workflow.created_at

    async def _dependants(
        self, ctx: AuthContext, resource_type: str, resource_id: UUID
    ) -> tuple[list[HousekeepingDependant], int]:
        """What stops working without the resource: named, and a count of those not visible.

        An agent's are its routines, whatever else its archive stops, the workflows with a
        step on it and the agents delegating to it; other members' watches and the workflows
        and agents the caller may not view are only counted. A knowledge base's, a skill's
        and an MCP connection's are the live agents binding it, and a channel bot's the live
        agent it answers as. A workflow's are what it uses rather than what uses it: the
        agents and tables its served version's steps name.
        """
        if resource_type == "channel_bot":
            return await self._bot_agent(ctx, resource_id)
        if resource_type == "eval_suite":
            return await self._suite_agent(ctx, resource_id)
        if resource_type == "workflow":
            return await self._workflow_uses(ctx, resource_id)
        if resource_type == "mcp_connection":
            using, hidden = await agents_binding_mcp(self.db, ctx, connection_id=resource_id)
            return [
                HousekeepingDependant(resource_type="agent", resource_id=agent.id, name=agent.name)
                for agent in using
            ], hidden
        if resource_type in ("knowledge_base", "skill"):
            agents, hidden = await agents_binding(
                self.db,
                ctx,
                kind="skill" if resource_type == "skill" else "knowledge_base",
                resource_id=resource_id,
            )
            return [
                HousekeepingDependant(resource_type="agent", resource_id=agent.id, name=agent.name)
                for agent in agents
            ], hidden
        if resource_type != "agent":
            return [], 0
        routines = await housekeeping_repo.routines_of_agent(
            self.db, organization_id=ctx.organization_id, agent_id=resource_id
        )
        impact = await AgentArchiveService(self.db).impact(ctx, resource_id)
        calling = await workflow_repo.calling_agent(
            self.db, organization_id=ctx.organization_id, agent_id=resource_id
        )
        viewable = await accessible_ids(
            self.db, ctx, calling, Perm.WORKFLOWS_VIEW, resource_type=WORKFLOW
        )
        workflows = [workflow for workflow in calling if workflow.id in viewable]
        return [
            *(
                HousekeepingDependant(
                    resource_type="routine", resource_id=routine.id, name=routine.name or ""
                )
                for routine in routines
            ),
            *(
                HousekeepingDependant(resource_type=item.kind, resource_id=item.id, name=item.name)
                for item in impact.items
                if item.kind in AGENT_DEPENDANT_KINDS
            ),
            *(
                HousekeepingDependant(
                    resource_type="workflow", resource_id=workflow.id, name=workflow.name
                )
                for workflow in workflows
            ),
            *(
                HousekeepingDependant(
                    resource_type="agent", resource_id=caller.id, name=caller.name
                )
                for caller in impact.delegators
            ),
        ], impact.others_watches + impact.hidden_delegators + len(calling) - len(workflows)

    async def _visible(
        self,
        ctx: AuthContext,
        findings: list[HousekeepingFinding],
        *,
        include_muted: bool = False,
    ) -> list[HousekeepingFinding]:
        """The findings shown to the caller, in their original order.

        A finding goes to whoever may act on the resource. A personal one goes
        only to its owner as well, whatever anyone else's role, and the owner
        still passes the resource's own rule, so a key or an impersonated
        session that rule refuses does not see it. One on a resource the caller
        chose Never for is left out unless `include_muted` asks for it.
        """
        by_type: dict[str, list[UUID]] = defaultdict(list)
        for finding in findings:
            by_type[finding.resource_type].append(finding.resource_id)
        allowed: dict[str, set[UUID]] = {
            resource_type: await actionable_ids(self.db, ctx, resource_type, ids)
            for resource_type, ids in by_type.items()
        }
        muted = set() if include_muted else await self._mutes(ctx)
        return [
            finding
            for finding in findings
            if finding.resource_id in allowed.get(finding.resource_type, set())
            and finding.owner_user_id in (None, ctx.user_id)
            and (finding.resource_type, finding.resource_id) not in muted
        ]

    async def _visible_in_history(
        self, ctx: AuthContext, findings: list[HousekeepingFinding]
    ) -> list[HousekeepingFinding]:
        """`_visible`, plus the findings about resources deleted since.

        A deleted resource has no access rule left to ask, so its finding goes to its
        personal owner, or, when it had none, to whoever holds the organization's settings.
        """
        by_type: dict[str, list[UUID]] = defaultdict(list)
        for finding in findings:
            by_type[finding.resource_type].append(finding.resource_id)
        existing: set[tuple[str, UUID]] = set()
        for resource_type, ids in by_type.items():
            for row in await housekeeping_repo.resources(
                self.db, organization_id=ctx.organization_id, resource_type=resource_type, ids=ids
            ):
                existing.add((resource_type, row.id))
        settings = PrincipalService.holds(ctx, Perm.ORG_SETTINGS)
        muted = await self._mutes(ctx)
        gone = [
            finding
            for finding in findings
            if (finding.resource_type, finding.resource_id) not in existing
            and (finding.resource_type, finding.resource_id) not in muted
            and (
                finding.owner_user_id == ctx.user_id
                if finding.owner_user_id is not None
                else settings
            )
        ]
        live = [
            finding
            for finding in findings
            if (finding.resource_type, finding.resource_id) in existing
        ]
        return await self._visible(ctx, live) + gone

    async def _still_applying(
        self, organization_id: UUID, findings: list[HousekeepingFinding]
    ) -> list[HousekeepingFinding]:
        """Leave out suggestions whose resource has changed state since the pass.

        Only the delete suggestion is about an archived resource, so it stops
        applying once the resource is restored; any other stops applying once its
        resource is archived, one about how a routine or watch fires once it is
        paused, for a key once it is revoked, for a vault secret
        once something refers to it, for a draft never published once it is
        published, and for a model profile once anything names it or runs on
        it, and for a member once they act here again. None applies once its
        resource is gone. The next pass closes them.
        """
        by_type: dict[str, list[UUID]] = defaultdict(list)
        for finding in findings:
            by_type[finding.resource_type].append(finding.resource_id)
        ended: set[tuple[str, UUID]] = {
            ("secret", secret_id)
            for secret_id in await secret_references_repo.referenced(
                self.db, organization_id=organization_id, ids=by_type.get("secret", [])
            )
        }
        existing: set[tuple[str, UUID]] = set()
        published: set[tuple[str, UUID]] = set()
        paused: set[tuple[str, UUID]] = set()
        last_seen: dict[UUID, datetime | None] = {}
        for resource_type, ids in by_type.items():
            for row in await housekeeping_repo.resources(
                self.db, organization_id=organization_id, resource_type=resource_type, ids=ids
            ):
                existing.add((resource_type, row.id))
                if housekeeping_repo.put_away(row):
                    ended.add((resource_type, row.id))
                elif housekeeping_repo.published(row):
                    published.add((resource_type, row.id))
                elif isinstance(row, AgentTrigger | Watch) and not row.is_active:
                    paused.add((resource_type, row.id))
                elif isinstance(row, OrganizationMember):
                    last_seen[row.id] = row.last_active_at
        unused_profiles = await housekeeping_repo.still_untraced_profiles(
            self.db,
            organization_id=organization_id,
            profile_ids=by_type.get("model_profile", []),
        )
        return [
            finding
            for finding in findings
            if (finding.resource_type, finding.resource_id) in existing
            and ((finding.resource_type, finding.resource_id) in ended)
            == (finding.rule == ArchivedLong.key)
            and not (
                finding.reason_key == "never_published"
                and (finding.resource_type, finding.resource_id) in published
            )
            and (finding.resource_type != "model_profile" or finding.resource_id in unused_profiles)
            and not (
                finding.rule in ACTIVE_ONLY
                and (finding.resource_type, finding.resource_id) in paused
            )
            and not (
                finding.resource_type == "member"
                and _acted_since(finding, last_seen.get(finding.resource_id))
            )
        ]

    async def _visible_finding(self, ctx: AuthContext, finding_id: UUID) -> HousekeepingFinding:
        finding = await housekeeping_repo.get_open_finding(
            self.db, finding_id, organization_id=ctx.organization_id
        )
        if finding is None or not await self._still_applying(
            ctx.organization_id, await self._visible(ctx, [finding])
        ):
            raise NotFoundError(message="Finding not found", details={"finding_id": finding_id})
        return finding

    async def _mutes(self, ctx: AuthContext) -> set[tuple[str, UUID]]:
        if ctx.user_id is None:
            return set()
        return await housekeeping_repo.mutes(
            self.db, user_id=ctx.user_id, organization_id=ctx.organization_id
        )

    async def _snoozes(
        self, ctx: AuthContext, findings: list[HousekeepingFinding], *, now: datetime | None = None
    ) -> dict[UUID, datetime]:
        if ctx.user_id is None:
            return {}
        return await housekeeping_repo.snoozes(
            self.db,
            user_id=ctx.user_id,
            finding_ids=[finding.id for finding in findings],
            now=now or datetime.now(UTC),
        )

    @staticmethod
    def _read(
        finding: HousekeepingFinding,
        *,
        money: bool,
        snoozed: dict[UUID, datetime],
        described: dict[tuple[str, UUID], Description],
        planned: dict[tuple[str, UUID], HousekeepingPlanned] | None = None,
    ) -> HousekeepingFindingRead:
        rule = RULES_BY_KEY.get(finding.rule)
        hidden = () if money or rule is None else rule.money_params
        about = described.get((finding.resource_type, finding.resource_id), Description())
        return HousekeepingFindingRead(
            id=finding.id,
            resource_type=finding.resource_type,
            resource_id=finding.resource_id,
            resource_name=about.name,
            parent_id=about.parent_id,
            owner=about.owner,
            identity=about.identity,
            rule=finding.rule,
            reason_key=finding.reason_key,
            params={key: value for key, value in finding.params.items() if key not in hidden},
            estimated_monthly_usd=finding.estimated_monthly_usd if money else None,
            personal=finding.owner_user_id is not None,
            evidence_as_of=finding.evidence_as_of,
            first_seen_at=finding.first_seen_at,
            snoozed_until=snoozed.get(finding.id),
            planned_action=(planned or {}).get((finding.resource_type, finding.resource_id)),
        )


def _described(
    item: HousekeepingPlannedActionRead, about: Description | None
) -> HousekeepingPlannedActionRead:
    if about is None:
        return item
    return item.model_copy(
        update={
            "resource_name": about.name,
            "parent_id": about.parent_id,
            "owner": about.owner,
            "identity": about.identity,
        }
    )


def _graph_uses(graph: dict[str, object] | None) -> tuple[list[UUID], list[UUID]]:
    """The agents a graph's `agent.run` steps run and the tables its steps name, in order."""
    agent_ids: list[UUID] = []
    table_ids: list[UUID] = []
    nodes = graph.get("nodes") if graph is not None else None
    for node in nodes if isinstance(nodes, list) else []:
        config = node.get("config") if isinstance(node, dict) else None
        if not isinstance(config, dict):
            continue
        agent = config.get("agent")
        if node.get("definition_id") == "agent.run" and isinstance(agent, dict):
            _append_id(agent_ids, agent.get("agent_id"))
        table = config.get("table")
        if isinstance(table, dict) and table.get("kind") == "table":
            _append_id(table_ids, table.get("table_id"))
    return agent_ids, table_ids


def _append_id(ids: list[UUID], value: object) -> None:
    if not isinstance(value, str):
        return
    try:
        identifier = UUID(value)
    except ValueError:
        return
    if identifier not in ids:
        ids.append(identifier)


__all__ = ["ComputeResult", "HousekeepingService"]
