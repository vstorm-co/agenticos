"""Housekeeping's history: what was decided and done about it, read from the audit log.

Nothing is stored for it. The decisions housekeeping records itself (settings, keeps,
the policy's pauses and the pauses it called off) are its own entries; a key the
policy revoked is the key's own entry, written by nobody. An archive, a delete, a
pause or a revocation is the resource's own entry, and it counts as acting on a
suggestion only when the resource had one open at that moment, whichever button
was used.
"""

import json
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import add_details_hook
from app.core.exceptions import ValidationError
from app.core.field_errors import field_details
from app.core.permissions import AuthContext, Perm
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingPlannedAction
from app.repositories import housekeeping_repo, organization_repo, user_repo
from app.repositories.housekeeping import (
    CLOSED_WITH_THE_ACTION,
    COUNTED,
    AuditSubject,
    AuditTarget,
    resource_parent,
)
from app.schemas.housekeeping import (
    HousekeepingChange,
    HousekeepingHistoryItem,
    HousekeepingHistoryKind,
    HousekeepingHistoryList,
    HousekeepingSettingChange,
    HousekeepingVia,
    resolve_settings,
)
from app.services.api_key import MEMBER_LEFT, MEMBER_REMOVED
from app.services.authz import PrincipalService
from app.services.housekeeping.api_key_policy import revocation
from app.services.housekeeping.registry import RULES_BY_KEY
from app.services.housekeeping.visibility import may_see_money

RESOLVED = "housekeeping.finding_resolved"
POLICY_PAUSED = "housekeeping.policy_paused"
KEEP_EXPIRED = "housekeeping.keep_expired"
MUTED = "housekeeping.muted"
UNMUTED = "housekeeping.unmuted"
SNOOZED = "housekeeping.snoozed"
UNSNOOZED = "housekeeping.unsnoozed"
PAUSE_REPLANNED = "housekeeping.pause_replanned"

WOUND_DOWN = "housekeeping.member_wound_down"
MEMBER_REMOVED_ON_REVIEW = "housekeeping.member_removed"

PERSONAL_ACTIONS = (MUTED, UNMUTED, SNOOZED, UNSNOOZED)
"""A person's own choices: listed in their own History, never the organization's."""

HOUSEKEEPING_ACTIONS: dict[str, HousekeepingHistoryKind] = {
    RESOLVED: "resolved",
    "housekeeping.settings_updated": "settings_updated",
    "housekeeping.keep_recorded": "kept",
    "housekeeping.keep_revoked": "keep_withdrawn",
    KEEP_EXPIRED: "keep_expired",
    POLICY_PAUSED: "paused_by_policy",
    "housekeeping.pause_planned": "pause_planned",
    PAUSE_REPLANNED: "pause_replanned",
    "housekeeping.key_revocation_planned": "revocation_planned",
    "housekeeping.key_revocation_withdrawn": "revocation_withdrawn",
    "housekeeping.policy_pause_failed": "pause_failed",
    "housekeeping.key_revoke_failed": "revoke_failed",
    "housekeeping.pause_called_off": "pause_called_off",
    MUTED: "muted",
    UNMUTED: "unmuted",
    SNOOZED: "snoozed",
    UNSNOOZED: "unsnoozed",
    WOUND_DOWN: "wound_down",
    MEMBER_REMOVED_ON_REVIEW: "member_removed",
}

AUTO_REVOKE = ("policy", "housekeeping.key_auto_revoke_policy")
"""The `details` key and value the key policy leaves on a revocation nobody made."""


@dataclass(frozen=True)
class ResourceAction:
    target: AuditTarget
    kind: HousekeepingHistoryKind


RESOURCE_ACTIONS: dict[str, ResourceAction] = {
    "agent.archived": ResourceAction(AuditTarget("agent"), "archived"),
    "agent.deleted": ResourceAction(AuditTarget("agent"), "deleted"),
    "workflow.archived": ResourceAction(AuditTarget("workflow"), "archived"),
    "workflow.deleted": ResourceAction(AuditTarget("workflow"), "deleted"),
    "agent.trigger_archived": ResourceAction(AuditTarget("routine", "trigger_id"), "archived"),
    "agent.trigger_paused": ResourceAction(AuditTarget("routine", "trigger_id"), "paused"),
    "agent.trigger_deleted": ResourceAction(AuditTarget("routine", "trigger_id"), "deleted"),
    "watch.archived": ResourceAction(AuditTarget("watch"), "archived"),
    "watch.deleted": ResourceAction(AuditTarget("watch"), "deleted"),
    "knowledge_base.archived": ResourceAction(AuditTarget("knowledge_base"), "archived"),
    "knowledge_base.deleted": ResourceAction(AuditTarget("knowledge_base"), "deleted"),
    "sync_source.updated": ResourceAction(
        AuditTarget("knowledge_base", "knowledge_base_id", only_if=("is_active", "false")),
        "paused",
    ),
    "skill.archived": ResourceAction(AuditTarget("skill"), "archived"),
    "skill.deleted": ResourceAction(AuditTarget("skill"), "deleted"),
    "skill.fork_archived": ResourceAction(AuditTarget("skill_fork", "fork_id"), "archived"),
    "mcp_connection.archived": ResourceAction(AuditTarget("mcp_connection"), "archived"),
    "mcp_connection.deleted": ResourceAction(AuditTarget("mcp_connection"), "deleted"),
    "channel.bot.deactivated": ResourceAction(AuditTarget("channel_bot"), "deactivated"),
    "channel.bot.deleted": ResourceAction(AuditTarget("channel_bot"), "deleted"),
    "api_key.revoked": ResourceAction(AuditTarget("api_key"), "revoked"),
    "secret.deleted": ResourceAction(AuditTarget("secret"), "deleted"),
    "eval_suite.paused": ResourceAction(AuditTarget("eval_suite", "suite_id"), "paused"),
    "eval_suite.updated": ResourceAction(AuditTarget("eval_suite", "suite_id"), "changed"),
    "eval_suite.deleted": ResourceAction(AuditTarget("eval_suite", "suite_id"), "deleted"),
    "model_profile.deleted": ResourceAction(AuditTarget("model_profile"), "deleted"),
}

RESTORE_ACTIONS: dict[str, ResourceAction] = {
    "agent.unarchived": ResourceAction(AuditTarget("agent"), "restored"),
    "workflow.unarchived": ResourceAction(AuditTarget("workflow"), "restored"),
    "agent.trigger_unarchived": ResourceAction(AuditTarget("routine", "trigger_id"), "restored"),
    "agent.trigger_resumed": ResourceAction(AuditTarget("routine", "trigger_id"), "resumed"),
    "watch.unarchived": ResourceAction(AuditTarget("watch"), "restored"),
    "knowledge_base.unarchived": ResourceAction(AuditTarget("knowledge_base"), "restored"),
    "sync_source.updated": ResourceAction(
        AuditTarget("knowledge_base", "knowledge_base_id", only_if=("is_active", "true")),
        "resumed",
    ),
    "skill.unarchived": ResourceAction(AuditTarget("skill"), "restored"),
    "skill.fork_restored": ResourceAction(AuditTarget("skill_fork", "fork_id"), "restored"),
    "mcp_connection.unarchived": ResourceAction(AuditTarget("mcp_connection"), "restored"),
    "channel.bot.activated": ResourceAction(AuditTarget("channel_bot"), "resumed"),
    "eval_suite.resumed": ResourceAction(AuditTarget("eval_suite", "suite_id"), "resumed"),
}
"""Bringing a resource back: listed when a counted entry took it out of use before."""

TAKEN_OUT_OF_USE = ("archived", "paused", "deactivated")


@dataclass(frozen=True)
class _Entry:
    row: AppAdminAuditLog
    kind: HousekeepingHistoryKind
    resource_type: str | None
    resource_id: UUID | None


def _uuid(value: object) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _details(row: AppAdminAuditLog) -> dict[str, object]:
    return dict(row.details or {})


def _resource_action(action: str, details: dict[str, object]) -> ResourceAction:
    """The action an entry records; `sync_source.updated` is a pause or a resume by its value."""
    restore = RESTORE_ACTIONS.get(action)
    only_if = None if restore is None else restore.target.only_if
    if restore is not None and (
        only_if is None or json.dumps(details.get(only_if[0])) == only_if[1]
    ):
        return restore
    return RESOURCE_ACTIONS[action]


def entry(row: AppAdminAuditLog) -> _Entry:
    """What one counted audit entry says happened, and to which resource."""
    details = _details(row)
    if row.action in HOUSEKEEPING_ACTIONS:
        kind = HOUSEKEEPING_ACTIONS[row.action]
        if kind == "settings_updated":
            return _Entry(row, kind, None, None)
        return _Entry(row, kind, row.target_type, _uuid(row.target_id))
    action = _resource_action(row.action, details)
    target = action.target
    resource_id = _uuid(row.target_id if target.id_key is None else details.get(target.id_key))
    automatic = row.actor_user_id is None and details.get(AUTO_REVOKE[0]) == AUTO_REVOKE[1]
    kind = "revoked_by_policy" if automatic else action.kind
    return _Entry(row, kind, target.resource_type, resource_id)


def _days(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _suggested_again(
    findings: list[HousekeepingFinding], rule: str | None, at: datetime
) -> datetime | None:
    """When the same rule raised a suggestion on the resource again after that moment."""
    return min(
        (
            finding.first_seen_at
            for finding in findings
            if finding.rule == rule and finding.first_seen_at > at
        ),
        default=None,
    )


def _suggested_then(
    findings: list[HousekeepingFinding], at: datetime
) -> HousekeepingFinding | None:
    """The suggestion open on the resource at that moment, the latest raised if several."""
    open_then = [
        finding
        for finding in findings
        if finding.first_seen_at <= at
        and (finding.closed_at is None or finding.closed_at >= at - CLOSED_WITH_THE_ACTION)
    ]
    return open_then[-1] if open_then else None


async def counted(
    db: AsyncSession,
    *,
    organization_id: UUID,
    action: str,
    target_id: str | None,
    details: dict[str, object],
) -> dict[str, JsonValue] | None:
    """What a resource action about to be audited acted on, under `COUNTED`, for its entry.

    The suggestion open on the resource, or the pause planned for it: its id and rule,
    which History reads once the suggestion is gone - deleting a person's account
    erases the suggestions about their resources, never the entries about what was done to
    them. `None` for an action History does not list, or one nothing was open on.
    Registered with `record_audit` when this module is imported.
    """
    spec = RESOURCE_ACTIONS.get(action)
    if spec is None:
        return None
    target = spec.target
    if target.only_if is not None:
        key, value = target.only_if
        if json.dumps(details.get(key)) != value:
            return None
    resource_id = target_id if target.id_key is None else details.get(target.id_key)
    if not isinstance(resource_id, str):
        return None
    try:
        resource = UUID(resource_id)
    except ValueError:
        return None
    acted_on = await housekeeping_repo.open_then(
        db,
        organization_id=organization_id,
        resource_type=target.resource_type,
        resource_id=resource,
        at=datetime.now(UTC),
    )
    if isinstance(acted_on, HousekeepingFinding):
        return {COUNTED: {"finding_id": str(acted_on.id), "rule": acted_on.rule}}
    if isinstance(acted_on, HousekeepingPlannedAction):
        return {COUNTED: {"planned_action_id": str(acted_on.id), "rule": acted_on.rule}}
    if (review := _winding_down.get()) is not None:
        return {COUNTED: {"finding_id": str(review.id), "rule": review.rule}}
    return None


add_details_hook(counted)

_winding_down: ContextVar[HousekeepingFinding | None] = ContextVar(
    "housekeeping_winding_down", default=None
)


@contextmanager
def winding_down(review: HousekeepingFinding) -> Generator[None]:
    """Count what is done inside against an inactive member's review, where the item has
    no suggestion of its own open, so it shows in History with the review that asked."""
    token = _winding_down.set(review)
    try:
        yield
    finally:
        _winding_down.reset(token)


def _planned_then(
    planned: list[HousekeepingPlannedAction], at: datetime
) -> HousekeepingPlannedAction | None:
    """The pause housekeeping had planned or made on the resource at that moment."""
    open_then = [
        action
        for action in planned
        if action.warned_at <= at
        and (action.closed_at is None or action.closed_at >= at - CLOSED_WITH_THE_ACTION)
    ]
    return open_then[-1] if open_then else None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _moment(value: object) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) else None


_SETTINGS = TypeAdapter(list[HousekeepingSettingChange])
_STOPPED = TypeAdapter(dict[str, int])


def _acting_routine(details: dict[str, object]) -> UUID | None:
    trigger = details.get("via_trigger")
    return _uuid(trigger.get("id")) if isinstance(trigger, dict) else None


def _via(
    action: str, details: dict[str, object], routines: dict[UUID, str | None]
) -> HousekeepingVia | None:
    """What the actor acted through, from what the audit log folded into the entry."""
    if details.get("via") == "promotion":
        return HousekeepingVia(kind="promotion")
    if action == "api_key.revoked" and details.get("reason") == MEMBER_REMOVED:
        return HousekeepingVia(kind="member_removed")
    if action == "api_key.revoked" and details.get("reason") == MEMBER_LEFT:
        return HousekeepingVia(kind="member_left")
    routine = _acting_routine(details)
    if routine is not None:
        return HousekeepingVia(kind="routine", label=routines.get(routine))
    key = details.get("via_api_key")
    if not isinstance(key, dict):
        return None
    if key.get("internal") is True:
        return HousekeepingVia(kind="assistant", label=_text(key.get("name")))
    if key.get("ai_client") is True:
        return HousekeepingVia(kind="ai_client")
    return HousekeepingVia(kind="api_key", label=_text(key.get("prefix")))


def _recorded_settings(details: dict[str, object]) -> list[HousekeepingSettingChange]:
    """The values a settings change moved; an entry from before they were recorded has none."""
    return _SETTINGS.validate_python(details.get("changes", []))


def _recorded_change(details: dict[str, object]) -> HousekeepingChange:
    return HousekeepingChange.model_validate(
        {
            "what": details.get("change"),
            "before": details.get("before"),
            "after": details.get("after"),
        }
    )


def _shown(details: dict[str, object], *, money: bool) -> dict[str, JsonValue]:
    """The settled suggestion's figures as its entry recorded them, less money unless shown."""
    params = details.get("params")
    rule = RULES_BY_KEY.get(_text(details.get("rule")) or "")
    hidden = () if money or rule is None else rule.money_params
    return (
        {key: value for key, value in params.items() if key not in hidden}
        if isinstance(params, dict)
        else {}
    )


@dataclass(frozen=True)
class _Why:
    reason: str | None = None
    days: int | None = None
    params: dict[str, JsonValue] = field(default_factory=dict)


async def _revocations_planned(
    db: AsyncSession, organization_id: UUID, entries: list[_Entry], keys: list[ApiKey]
) -> dict[UUID, datetime]:
    """When each key whose warning still stands is now revoked, by the entry that warned it.

    A limit raised by less than the warning week moves a standing revocation later
    without warning again, so the entry reads the day the key is revoked now, as the
    planned revocations do; an entry whose warning was withdrawn keeps the day it named.
    """
    planned = {
        item.resource_id
        for item in entries
        if item.kind == "revocation_planned" and item.resource_id is not None
    }
    warned = [key for key in keys if key.id in planned and key.auto_revoke_warned_at is not None]
    if not warned:
        return {}
    organization = await organization_repo.get_by_id(db, organization_id)
    settings = (
        None if organization is None else resolve_settings(organization.housekeeping_settings)
    )
    if settings is None or not settings.key_auto_revoke_policy.enabled:
        return {}
    kept = {
        keep.resource_id
        for keep in await housekeeping_repo.active_keeps(
            db, organization_id=organization_id, now=datetime.now(UTC)
        )
        if keep.resource_type == "api_key"
    }
    newest = await housekeeping_repo.newest_entries(
        db,
        organization_id=organization_id,
        action="housekeeping.key_revocation_planned",
        target_ids=[key.id for key in warned],
    )
    return {
        newest[str(key.id)]: dates[1]
        for key in warned
        if (dates := revocation(key, days=settings.key_auto_revoke_policy.days, kept=kept))
    }


def _why(
    item: _Entry,
    finding: HousekeepingFinding | None,
    planned: HousekeepingPlannedAction | None,
    *,
    money: bool,
) -> _Why:
    details = _details(item.row)
    if item.kind == "resolved":
        params = _shown(details, money=money)
        return _Why(
            reason=_text(details.get("reason")), days=_days(params.get("days")), params=params
        )
    if item.kind in ("pause_planned", "revocation_planned"):
        return _Why(days=_days(details.get("days", details.get("unused_days"))))
    if item.kind == "pause_replanned":
        due_at = _text(details.get("due_at"))
        return _Why(reason="pause_planned", params={} if due_at is None else {"due_at": due_at})
    if item.kind in (
        "kept",
        "keep_withdrawn",
        "keep_expired",
        "pause_called_off",
        "revocation_withdrawn",
    ):
        reason = details.get("reason")
        return _Why(reason=reason if isinstance(reason, str) else None)
    if item.kind == "paused_by_policy":
        return _Why(days=_days(details.get("days")))
    if item.kind == "revoked_by_policy":
        return _Why(days=_days(details.get("unused_days")))
    if item.kind in ("settings_updated", "muted", "unmuted"):
        return _Why()
    if finding is None and planned is not None:
        if planned.done_at is not None and planned.done_at <= item.row.created_at:
            return _Why(reason="paused_by_housekeeping")
        return _Why(reason="pause_planned", params={"due_at": planned.due_at.isoformat()})
    if finding is None:
        return _Why()
    rule = RULES_BY_KEY.get(finding.rule)
    hidden = () if money or rule is None else rule.money_params
    return _Why(
        reason=finding.reason_key,
        days=_days(finding.params.get("days")),
        params={key: value for key, value in finding.params.items() if key not in hidden},
    )


async def audit_subject(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, resource_id: UUID
) -> AuditSubject:
    """One resource as its audit entries name it: with the parent a routine, an eval suite
    or a skill fork is recorded on."""
    rows = await housekeeping_repo.resources(
        db, organization_id=organization_id, resource_type=resource_type, ids=[resource_id]
    )
    return AuditSubject(
        resource_type=resource_type,
        resource_id=resource_id,
        parent_id=resource_parent(rows[0]) if rows else None,
    )


async def read_history(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    skip: int,
    limit: int,
    own: bool = False,
    actor_user_id: UUID | None = None,
    resource_type: str | None = None,
    resource_id: UUID | None = None,
) -> HousekeepingHistoryList:
    """The organization's housekeeping history, newest first.

    Whoever manages the organization's settings reads all of it unless `own` asks for
    their part; anyone else reads the entries they made, and what the policy did on its
    own to a key, routine or knowledge base of theirs. `actor_user_id`, `resource_type`
    and `resource_id` - which needs the type beside it - narrow what the caller may read,
    never widen it.
    """
    if resource_id is not None and resource_type is None:
        message = "A resource is named by its type and its id together"
        raise ValidationError(message=message, details=field_details("resource_id", message))
    everything = PrincipalService.holds(ctx, Perm.ORG_SETTINGS) and not own
    if not everything and ctx.user_id is None:
        return HousekeepingHistoryList(items=[], total=0)
    subject = (
        None
        if resource_type is None or resource_id is None
        else await audit_subject(
            db,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
    )
    rows, total = await housekeeping_repo.history(
        db,
        organization_id=ctx.organization_id,
        own_user_id=None if everything else ctx.user_id,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        housekeeping_actions=list(HOUSEKEEPING_ACTIONS),
        personal_actions=list(PERSONAL_ACTIONS),
        automatic={"api_key.revoked": AUTO_REVOKE} if resource_type in (None, "api_key") else {},
        resource_actions={
            action: spec.target
            for action, spec in RESOURCE_ACTIONS.items()
            if resource_type in (None, spec.target.resource_type)
        },
        restore_actions={
            action: spec.target
            for action, spec in RESTORE_ACTIONS.items()
            if resource_type in (None, spec.target.resource_type)
        },
        taken_actions={
            action: spec.target
            for action, spec in RESOURCE_ACTIONS.items()
            if spec.kind in TAKEN_OUT_OF_USE
        },
        policy_actions=[POLICY_PAUSED],
        skip=skip,
        limit=limit,
        subject=subject,
    )
    entries = [entry(row) for row in rows]
    keys = sorted(
        {
            (item.resource_type, item.resource_id)
            for item in entries
            if item.resource_type is not None and item.resource_id is not None
        },
        key=str,
    )
    findings: dict[tuple[str, UUID], list[HousekeepingFinding]] = defaultdict(list)
    for finding in await housekeeping_repo.findings_on(
        db, organization_id=ctx.organization_id, keys=keys
    ):
        findings[(finding.resource_type, finding.resource_id)].append(finding)
    planned: dict[tuple[str, UUID], list[HousekeepingPlannedAction]] = defaultdict(list)
    for action in await housekeeping_repo.planned_on(
        db, organization_id=ctx.organization_id, keys=keys
    ):
        planned[(action.resource_type, action.resource_id)].append(action)
    names: dict[tuple[str, UUID], str | None] = {}
    api_keys: list[ApiKey] = []
    for resource_type in sorted({resource_type for resource_type, _ in keys}):
        for row in await housekeeping_repo.resources(
            db,
            organization_id=ctx.organization_id,
            resource_type=resource_type,
            ids=[resource_id for kind, resource_id in keys if kind == resource_type],
        ):
            names[(resource_type, row.id)] = getattr(row, "name", None)
            if isinstance(row, ApiKey):
                api_keys.append(row)
    revoked_on = await _revocations_planned(db, ctx.organization_id, entries, api_keys)
    newest_recorded: dict[tuple[str, UUID], str] = {}
    for item in entries:
        recorded = _details(item.row).get("name")
        if item.resource_type and item.resource_id and isinstance(recorded, str):
            newest_recorded.setdefault((item.resource_type, item.resource_id), recorded)
    acting = sorted(
        {routine for row in rows if (routine := _acting_routine(_details(row))) is not None},
        key=str,
    )
    routines: dict[UUID, str | None] = {
        row.id: getattr(row, "name", None)
        for row in await housekeeping_repo.resources(
            db, organization_id=ctx.organization_id, resource_type="routine", ids=acting
        )
    }
    actors = await user_repo.get_many(
        db, sorted({row.actor_user_id for row in rows if row.actor_user_id}, key=str)
    )
    money = may_see_money(ctx)
    items = []
    for item in entries:
        row, details = item.row, _details(item.row)
        key = (
            (item.resource_type, item.resource_id)
            if item.resource_type is not None and item.resource_id is not None
            else None
        )
        recorded = details.get("name")
        why = _why(
            item,
            _suggested_then(findings.get(key, []), row.created_at) if key else None,
            _planned_then(planned.get(key, []), row.created_at) if key else None,
            money=money,
        )
        fields = details.get("fields")
        change = _recorded_change(details) if item.kind == "resolved" else None
        actor = actors.get(row.actor_user_id) if row.actor_user_id else None
        items.append(
            HousekeepingHistoryItem(
                id=row.id,
                at=row.created_at,
                kind=item.kind,
                actor_user_id=row.actor_user_id,
                actor_name=None if actor is None else actor.full_name,
                via=_via(row.action, details, routines),
                system=row.actor_user_id is None
                and row.action not in HOUSEKEEPING_ACTIONS
                and item.kind != "revoked_by_policy",
                resource_type=item.resource_type,
                resource_id=item.resource_id,
                resource_name=(names.get(key) if key else None)
                or (recorded if isinstance(recorded, str) else None)
                or (newest_recorded.get(key) if key else None),
                reason=why.reason,
                days=why.days,
                params=why.params,
                fields=(
                    [name for name in fields if isinstance(name, str)]
                    if item.kind == "settings_updated" and isinstance(fields, list)
                    else []
                ),
                due_at=revoked_on.get(row.id)
                or (
                    _moment(details.get("due_at"))
                    if item.kind in ("pause_planned", "revocation_planned")
                    else None
                ),
                until=_moment(details.get("expires_at"))
                if item.kind in ("kept", "keep_expired")
                else _moment(details.get("until"))
                if item.kind == "snoozed"
                else None,
                stopped=(
                    _STOPPED.validate_python(details.get("stopped", {}))
                    if (item.kind, item.resource_type) == ("archived", "agent")
                    else {}
                ),
                settings=(_recorded_settings(details) if item.kind == "settings_updated" else []),
                change=None if change is None else change.what,
                before=None if change is None else change.before,
                after=None if change is None else change.after,
                suggested_again_at=_suggested_again(
                    findings.get(key, []), _text(details.get("rule")), row.created_at
                )
                if item.kind == "resolved" and key
                else None,
            )
        )
    return HousekeepingHistoryList(items=items, total=total)
