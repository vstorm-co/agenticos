"""Housekeeping's automatic pause, which an organization has to switch on.

It acts on two suggestions the nightly pass has stored: an agent's routine whose
output nobody read, and a knowledge base nobody searched that still syncs on a
schedule. Watches and personal bases are not paused: only their owner may change
them. Nor is a routine whose suggestion waits behind its agent's, which stores none.
The first pass that sees such a suggestion warns whoever answers for the resource
and plans the pause a week later; the pass on or after that day pauses it only if
the suggestion still stands, and otherwise records why not.
A Keep, a pause somebody made by hand, or a settings change that no longer allows
the pause closes it at once. If the resource is switched back on and the suggestion
still stands, the next pass warns again and plans a new week.

A pause writes `is_active = false` on the routine or on each of the base's active
scheduled sources, and nothing else: nothing is archived or deleted, and no key is
touched. Once somebody switches it back on, the next warning waits a full threshold.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import hold_housekeeping_then_audit, record_audit
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingPlannedAction
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.sync_source import SyncSource
from app.repositories import housekeeping_repo, sync_source_repo
from app.schemas.housekeeping import HousekeepingRule, HousekeepingSettingsRead
from app.services.notifications import NotificationService
from app.services.usage import UsageService

logger = logging.getLogger(__name__)

WARNING_PERIOD = timedelta(days=7)
"""How long before the pause its warning is sent."""

RULE_TYPES: dict[str, str] = {
    "routine_unread": "routine",
    "knowledge_unsearched": "knowledge_base",
}
"""The suggestions the policy acts on, and the one resource type each may concern."""

type Resource = AgentTrigger | KnowledgeBase
type Key = tuple[str, UUID]


@dataclass(frozen=True)
class PolicyResult:
    warned: int
    paused: int
    closed: int


def _threshold(settings: HousekeepingSettingsRead, resource_type: str) -> HousekeepingRule:
    return settings.routine_unread if resource_type == "routine" else settings.knowledge_base


def _scheduled(source: SyncSource) -> bool:
    return source.is_active and source.schedule_minutes is not None


def _running(row: Resource, sources: list[SyncSource]) -> bool:
    if isinstance(row, AgentTrigger):
        return row.is_active
    return any(_scheduled(source) for source in sources)


class AutoPause:
    """One organization's planned pauses, brought in line with its suggestions.

    Example:
        >>> await AutoPause(db, organization_id, settings=settings, as_of=as_of, now=now).apply()

    Usage is judged at `as_of`, the pass's evidence time; warnings, deadlines and
    closes are dated by `now`, the real time, so a late pass keeps the full week.
    """

    def __init__(
        self,
        db: AsyncSession,
        organization_id: UUID,
        *,
        settings: HousekeepingSettingsRead,
        as_of: datetime,
        now: datetime,
    ) -> None:
        self.db = db
        self.organization_id = organization_id
        self.settings = settings
        self.as_of = as_of
        self.now = now
        self.rows: dict[Key, Resource] = {}
        self.sources: dict[UUID | None, list[SyncSource]] = {}

    async def apply(self) -> PolicyResult:
        """Close what no longer applies, pause what is due, and warn about what is new.

        Runs right after the pass that stores the findings, under the same lock. Every
        notice is written before the first audit entry, as the key policy's are: a notice
        key-shares its recipient's user row, and the audit chain lock is held to the end
        of the transaction.
        """
        organization_id, settings, now = self.organization_id, self.settings, self.now
        actions = await housekeeping_repo.open_planned_actions(
            self.db, organization_id=organization_id
        )
        findings = {
            (finding.resource_type, finding.resource_id): finding
            for finding in await housekeeping_repo.open_findings(
                self.db, organization_id=organization_id
            )
            if RULE_TYPES.get(finding.rule) == finding.resource_type
        }
        await self._load([(action.resource_type, action.resource_id) for action in actions])
        warned = paused = closed = 0
        planned: set[Key] = set()
        called_off: dict[str, list[HousekeepingPlannedAction]] = {}
        made: list[dict[str, JsonValue]] = []
        failed: list[dict[str, JsonValue]] = []
        for action in actions:
            key = (action.resource_type, action.resource_id)
            finding = findings.get(key)
            if action.done_at is not None:
                reason = self._ended(action)
            elif not settings.auto_pause.enabled:
                reason = "policy_off"
            elif finding is None:
                reason = await self._why_not(action)
            else:
                reason = None
            if reason is not None:
                if action.done_at is None:
                    called_off.setdefault(reason, []).append(action)
                else:
                    await housekeeping_repo.update_planned_action(
                        self.db,
                        action=action,
                        update_data={"closed_at": now, "closed_reason": reason},
                    )
                closed += 1
                continue
            planned.add(key)
            if action.done_at is None and finding is not None and now >= action.due_at:
                await self._try_pause(action, finding, made=made, failed=failed)
        paused = len(made)
        new: list[HousekeepingPlannedAction] = []
        if settings.auto_pause.enabled:
            new = await self._warn(findings, planned)
            warned = len(new)
        await _call_off_each(self.db, organization_id, called_off, actor_user_id=None, now=now)
        for action in new:
            await self._audit_planned(action)
        for details in made:
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=organization_id,
                action="housekeeping.policy_paused",
                target_type=str(details["resource_type"]),
                target_id=str(details["resource_id"]),
                details=details,
            )
        for failure in failed:
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=organization_id,
                action="housekeeping.policy_pause_failed",
                target_type=str(failure["resource_type"]),
                target_id=str(failure["resource_id"]),
                details=failure,
            )
        if warned or paused or closed:
            logger.info(
                "housekeeping_policy_applied",
                extra={
                    "organization_id": str(organization_id),
                    "warned": warned,
                    "paused": paused,
                    "closed": closed,
                },
            )
        return PolicyResult(warned=warned, paused=paused, closed=closed)

    async def _load(self, keys: list[Key]) -> None:
        """The routines and bases these keys name, and every source of those bases."""
        for resource_type in RULE_TYPES.values():
            rows = await housekeeping_repo.resources(
                self.db,
                organization_id=self.organization_id,
                resource_type=resource_type,
                ids=[resource_id for kind, resource_id in keys if kind == resource_type],
            )
            self.rows.update(
                {
                    (resource_type, row.id): row
                    for row in rows
                    if isinstance(row, AgentTrigger | KnowledgeBase)
                }
            )
        for source in await housekeeping_repo.sources_of_bases(
            self.db,
            organization_id=self.organization_id,
            knowledge_base_ids=[
                resource_id for kind, resource_id in keys if kind == "knowledge_base"
            ],
        ):
            self.sources.setdefault(source.knowledge_base_id, []).append(source)

    def _ended(self, action: HousekeepingPlannedAction) -> str | None:
        """Why a pause already made is no longer in effect, or None while it is."""
        row = self.rows.get((action.resource_type, action.resource_id))
        if row is None or row.archived_at is not None:
            return "gone"
        if isinstance(row, AgentTrigger):
            still = [row.paused_at] if not row.is_active else []
        else:
            paused = {str(source_id) for source_id in source_ids(action)}
            still = [
                source.paused_at
                for source in self.sources.get(row.id, [])
                if str(source.id) in paused and not source.is_active
            ]
        return None if action.done_at in still else "resumed"

    def _running(self, action: HousekeepingPlannedAction) -> bool:
        """Whether the routine is on, or the base still syncs on a schedule."""
        row = self.rows.get((action.resource_type, action.resource_id))
        return row is not None and _running(row, self.sources.get(row.id, []))

    async def _why_not(self, action: HousekeepingPlannedAction) -> str:
        """Why a planned pause will not happen, now that its suggestion is gone."""
        row = self.rows.get((action.resource_type, action.resource_id))
        threshold = _threshold(self.settings, action.resource_type)
        if row is None or row.archived_at is not None:
            return "gone"
        if not self._running(action):
            return "paused"
        if not threshold.enabled:
            return "policy_off"
        use = (
            await UsageService(self.db).last_uses(
                self.organization_id, action.resource_type, [action.resource_id]
            )
        )[action.resource_id]
        if use.unused_since > self.as_of - timedelta(days=threshold.days):
            return "used"
        return "waiting"

    async def _try_pause(
        self,
        action: HousekeepingPlannedAction,
        finding: HousekeepingFinding,
        *,
        made: list[dict[str, JsonValue]],
        failed: list[dict[str, JsonValue]],
    ) -> None:
        """Pause it in a savepoint of its own, adding what to audit to `made` or `failed`.

        One resource that cannot be paused must not undo the rest of the pass. Its planned
        action stays open, so the next pass tries again; the owners and admins are told.
        """
        row = self.rows[(action.resource_type, action.resource_id)]
        failure: dict[str, JsonValue] = {
            "rule": action.rule,
            "name": row.name,
            "resource_type": action.resource_type,
            "resource_id": str(action.resource_id),
        }
        try:
            async with self.db.begin_nested():
                made.append(await self._pause(action, finding))
        except Exception as exc:
            logger.exception(
                "housekeeping_pause_failed",
                extra={
                    "organization_id": str(self.organization_id),
                    "resource_type": failure["resource_type"],
                    "resource_id": failure["resource_id"],
                },
            )
            await NotificationService(self.db).housekeeping_failed(
                organization_id=self.organization_id,
                resource_kind="routine" if isinstance(row, AgentTrigger) else "knowledge_base",
                resource_id=UUID(str(failure["resource_id"])),
                resource_name=str(failure["name"]),
                at=self.now,
            )
            failed.append(failure | {"error": type(exc).__name__})

    async def _pause(
        self, action: HousekeepingPlannedAction, finding: HousekeepingFinding
    ) -> dict[str, JsonValue]:
        """Pause the resource and tell whoever was warned; the details its audit entry takes."""
        from app.services.agent_trigger import AgentTriggerService

        row = self.rows[(action.resource_type, action.resource_id)]
        sources: list[SyncSource] = []
        if isinstance(row, AgentTrigger):
            await AgentTriggerService(self.db).pause_unread(row)
            done_at = row.paused_at
        else:
            sources = [source for source in self.sources[row.id] if _scheduled(source)]
            for source in sources:
                await sync_source_repo.update(self.db, source.id, is_active=False)
            for source in sources:
                await self.db.refresh(source)
            done_at = sources[0].paused_at
        source_ids: list[JsonValue] = [str(source.id) for source in sources]
        threshold = _threshold(self.settings, action.resource_type)
        await housekeeping_repo.update_planned_action(
            self.db,
            action=action,
            update_data={"done_at": done_at, "params": {**action.params, "sources": source_ids}},
        )
        await NotificationService(self.db).housekeeping_pause_settled(
            action.id, organization_id=self.organization_id, outcome="done"
        )
        return {
            "rule": action.rule,
            "resource_type": action.resource_type,
            "resource_id": str(action.resource_id),
            "days": finding.params.get("days"),
            "threshold": threshold.days,
            "sources": source_ids,
        }

    async def _audit_planned(self, action: HousekeepingPlannedAction) -> None:
        row = self.rows[(action.resource_type, action.resource_id)]
        warned = _answerable(row)
        await record_audit(
            self.db,
            actor_user_id=None,
            organization_id=self.organization_id,
            action="housekeeping.pause_planned",
            target_type=action.resource_type,
            target_id=str(action.resource_id),
            details={
                "rule": action.rule,
                "name": row.name,
                "days": action.params.get("days"),
                "due_at": action.due_at.isoformat(),
                "warned": [] if warned is None else [str(warned)],
            },
        )

    async def _warn(
        self, findings: dict[Key, HousekeepingFinding], planned: set[Key]
    ) -> list[HousekeepingPlannedAction]:
        """Plan a pause for each suggestion with none, unless it was resumed lately.

        Returns:
            The pauses planned, for the pass to audit once its row work is done.
        """
        longest = max(
            _threshold(self.settings, resource_type).days for resource_type in RULE_TYPES.values()
        )
        resumed = {
            (action.resource_type, action.resource_id)
            for action in await housekeeping_repo.resumed_since(
                self.db,
                organization_id=self.organization_id,
                since=self.now - timedelta(days=longest),
            )
            if action.closed_at is not None
            and action.closed_at
            > self.now - timedelta(days=_threshold(self.settings, action.resource_type).days)
        }
        new = [
            finding
            for key, finding in findings.items()
            if key not in planned and key not in resumed
        ]
        await self._load([(finding.resource_type, finding.resource_id) for finding in new])
        new = [finding for finding in new if self._organization_owns(finding)]
        notifications = NotificationService(self.db)
        made: list[HousekeepingPlannedAction] = []
        for finding in new:
            row = self.rows[(finding.resource_type, finding.resource_id)]
            days = finding.params.get("days")
            action = await housekeeping_repo.add_planned_action(
                self.db,
                organization_id=self.organization_id,
                resource_type=finding.resource_type,
                resource_id=finding.resource_id,
                rule=finding.rule,
                params={
                    "days": days,
                    "threshold": _threshold(self.settings, finding.resource_type).days,
                },
                warned_at=self.now,
                due_at=self.now + WARNING_PERIOD,
            )
            made.append(action)
            if isinstance(row, AgentTrigger):
                await notifications.housekeeping_pause_planned(
                    organization_id=self.organization_id,
                    action_id=action.id,
                    resource_kind="routine",
                    resource_id=row.id,
                    resource_name=row.name or await self._agent_name(row.agent_id),
                    answerable_user_id=_answerable(row),
                    days=days if isinstance(days, int) else 0,
                    due_at=action.due_at,
                )
            else:
                await notifications.housekeeping_pause_planned(
                    organization_id=self.organization_id,
                    action_id=action.id,
                    resource_kind="knowledge_base",
                    resource_id=row.id,
                    resource_name=row.name,
                    answerable_user_id=_answerable(row),
                    days=days if isinstance(days, int) else 0,
                    due_at=action.due_at,
                )
        return made

    def _organization_owns(self, finding: HousekeepingFinding) -> bool:
        """Whether the resource is the organization's to pause, not one person's own."""
        row = self.rows[(finding.resource_type, finding.resource_id)]
        return not (isinstance(row, KnowledgeBase) and row.scope == KBScope.PERSONAL.value)

    async def _agent_name(self, agent_id: UUID) -> str:
        rows = await housekeeping_repo.resources(
            self.db, organization_id=self.organization_id, resource_type="agent", ids=[agent_id]
        )
        return next(row.name for row in rows if isinstance(row, Agent))


def _answerable(row: Resource) -> UUID | None:
    """Who is warned of a pause: the routine's creator, or the base's owner."""
    return row.created_by_user_id if isinstance(row, AgentTrigger) else row.owner_user_id


async def _call_off(
    db: AsyncSession,
    organization_id: UUID,
    actions: Sequence[HousekeepingPlannedAction],
    *,
    reason: str,
    actor_user_id: UUID | None,
    now: datetime,
) -> None:
    """Close pauses not made yet, each with an audit entry saying why it will not happen
    and a notice to whoever was warned of it."""
    await _call_off_each(
        db, organization_id, {reason: actions}, actor_user_id=actor_user_id, now=now
    )


async def _call_off_each(
    db: AsyncSession,
    organization_id: UUID,
    called_off: Mapping[str, Sequence[HousekeepingPlannedAction]],
    *,
    actor_user_id: UUID | None,
    now: datetime,
) -> None:
    """`_call_off` for several reasons at once.

    Every notice is written before the first audit entry: a notice key-shares its
    recipient's user row, and the audit chain lock is held to the end of the transaction.
    """
    closing = [
        (action, reason) for reason, actions in sorted(called_off.items()) for action in actions
    ]
    if not closing:
        return
    notices = NotificationService(db)
    for action, reason in closing:
        await housekeeping_repo.update_planned_action(
            db, action=action, update_data={"closed_at": now, "closed_reason": reason}
        )
        await notices.housekeeping_pause_settled(
            action.id, organization_id=organization_id, outcome="called_off", reason=reason
        )
    await hold_housekeeping_then_audit(
        db, organizations=[organization_id], audit_organization_id=organization_id
    )
    for action, reason in closing:
        await record_audit(
            db,
            actor_user_id=actor_user_id,
            organization_id=organization_id,
            action="housekeeping.pause_called_off",
            target_type=action.resource_type,
            target_id=str(action.resource_id),
            details={
                "rule": action.rule,
                "reason": reason,
                "resource_type": action.resource_type,
                "resource_id": str(action.resource_id),
            },
        )


async def call_off_kept(
    db: AsyncSession,
    organization_id: UUID,
    *,
    resource_type: str,
    resource_id: UUID,
    actor_user_id: UUID,
    now: datetime,
) -> None:
    """Close a pause not made yet for a resource somebody has just kept."""
    actions = await housekeeping_repo.open_planned_actions(
        db, organization_id=organization_id, resource_type=resource_type
    )
    await _call_off(
        db,
        organization_id,
        [
            action
            for action in actions
            if action.resource_id == resource_id and action.done_at is None
        ],
        reason="kept",
        actor_user_id=actor_user_id,
        now=now,
    )


async def call_off_paused(
    db: AsyncSession,
    organization_id: UUID,
    *,
    resource_type: str,
    resource_id: UUID,
    actor_user_id: UUID | None,
    now: datetime,
) -> None:
    """Close a pause not made yet for a routine or base somebody has just paused by hand."""
    actions = [
        action
        for action in await housekeeping_repo.open_planned_actions(
            db, organization_id=organization_id, resource_type=resource_type
        )
        if action.resource_id == resource_id and action.done_at is None
    ]
    if not actions:
        return
    rows = await housekeeping_repo.resources(
        db, organization_id=organization_id, resource_type=resource_type, ids=[resource_id]
    )
    row = next(row for row in rows if isinstance(row, AgentTrigger | KnowledgeBase))
    sources = (
        await housekeeping_repo.sources_of_bases(
            db, organization_id=organization_id, knowledge_base_ids=[row.id]
        )
        if isinstance(row, KnowledgeBase)
        else []
    )
    if _running(row, sources):
        return
    await _call_off(
        db, organization_id, actions, reason="paused", actor_user_id=actor_user_id, now=now
    )


async def stopped_by_hand(
    db: AsyncSession, organization_id: UUID, actions: Sequence[HousekeepingPlannedAction]
) -> set[Key]:
    """The resources of these pauses, not made yet, that no longer run: switched off by a
    path that does not reconsider, so the pause will not happen and is not announced."""
    pending = [action for action in actions if action.done_at is None]
    stopped: set[Key] = set()
    for resource_type in sorted({action.resource_type for action in pending}):
        rows = [
            row
            for row in await housekeeping_repo.resources(
                db,
                organization_id=organization_id,
                resource_type=resource_type,
                ids=[a.resource_id for a in pending if a.resource_type == resource_type],
            )
            if isinstance(row, AgentTrigger | KnowledgeBase)
        ]
        sources: dict[UUID | None, list[SyncSource]] = {}
        for source in await housekeeping_repo.sources_of_bases(
            db,
            organization_id=organization_id,
            knowledge_base_ids=[row.id for row in rows if isinstance(row, KnowledgeBase)],
        ):
            sources.setdefault(source.knowledge_base_id, []).append(source)
        stopped |= {
            (resource_type, row.id) for row in rows if not _running(row, sources.get(row.id, []))
        }
    return stopped


def pause_allowed(settings: HousekeepingSettingsRead, resource_type: str) -> bool:
    """Whether the organization's settings still let housekeeping pause this type."""
    return (
        settings.enabled
        and settings.auto_pause.enabled
        and _threshold(settings, resource_type).enabled
    )


async def call_off_disallowed(
    db: AsyncSession,
    organization_id: UUID,
    *,
    settings: HousekeepingSettingsRead,
    actor_user_id: UUID,
    now: datetime,
) -> None:
    """Close the pauses not made yet that the organization's settings no longer allow."""
    actions = await housekeeping_repo.open_planned_actions(db, organization_id=organization_id)
    await _call_off(
        db,
        organization_id,
        [
            action
            for action in actions
            if action.done_at is None and not pause_allowed(settings, action.resource_type)
        ],
        reason="policy_off",
        actor_user_id=actor_user_id,
        now=now,
    )


def source_ids(action: HousekeepingPlannedAction) -> list[JsonValue]:
    """The sources a knowledge base's pause switched off; none for a routine."""
    sources = action.params.get("sources")
    return sources if isinstance(sources, list) else []
