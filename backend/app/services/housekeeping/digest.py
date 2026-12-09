"""The weekly housekeeping digest: what each member could clean up, on their own Monday morning.

A member is due from 08:00 on Monday in their own time zone until that day ends,
once per ISO week. The occurrence id names the organization and the week, so a
second tick in the same week, or a retried job, writes nothing twice.
"""

import logging
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.notification import NotificationEventType
from app.repositories import housekeeping_repo, member_repo, notification_repo
from app.repositories.member import MemberZone
from app.schemas.housekeeping import (
    HousekeepingDigest,
    HousekeepingDigestItem,
    HousekeepingDigestOrganization,
    HousekeepingDigestType,
)
from app.services.housekeeping.service import HousekeepingService
from app.services.housekeeping.visibility import may_see_money
from app.services.notifications import NotificationService

logger = logging.getLogger(__name__)

DIGEST_HOUR = 8
"""The local hour on Monday from which a member is due."""
TOP = 5
"""How many resources the digest names; the rest wait on their tabs."""
KEEPS_AHEAD = timedelta(days=7)
"""How far ahead an expiring Keep is worth telling an admin about."""
ADMIN_ROLES = frozenset({OrgRoleName.OWNER.value, OrgRoleName.ADMIN.value})

TYPE_LABELS: dict[str, str] = {
    "agent": "Agents",
    "workflow": "Workflows",
    "routine": "Routines",
    "watch": "Watches",
    "knowledge_base": "Knowledge bases",
    "skill": "Skills",
    "skill_fork": "Skill forks",
    "mcp_connection": "MCP servers",
    "channel_bot": "Channel bots",
    "api_key": "API keys",
    "secret": "Vault keys",
    "eval_suite": "Eval suites",
    "model_profile": "Models",
}

TYPE_PATHS: dict[str, str] = {
    "agent": "/agents?show=review",
    "workflow": "/workflows?show=review",
    "routine": "/routines?show=review",
    "watch": "/routines?show=review",
    "knowledge_base": "/rag?show=review",
    "skill": "/skills?show=review",
    "skill_fork": "/skills?show=review",
    "mcp_connection": "/mcp-servers?show=review",
    "channel_bot": "/channels?show=review",
    "api_key": "/settings/api-keys?show=review",
    "secret": "/vault?show=review",
    "eval_suite": "/evals?show=review",
    "model_profile": "/agents?show=review",
}
"""The tab whose To review filter lists a type, as the dashboard's Housekeeping card links it."""


def _number(params: Mapping[str, JsonValue], key: str) -> int:
    value = params.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _counted(count: int, one: str, other: str) -> str:
    return f"{count} {one if count == 1 else other}"


def _days(params: Mapping[str, JsonValue]) -> str:
    return _counted(_number(params, "days"), "day", "days")


REASON_TEXT: dict[str, Callable[[Mapping[str, JsonValue]], str]] = {
    "output_unread": lambda _: "Nobody reads the output",
    "paused_long": lambda p: f"Paused {_days(p)}",
    "fires_more_than_read": lambda _: "Runs more often than it is read",
    "same_answer": lambda p: f"Same answer {_number(p, 'runs')} times",
    "archived_long": lambda p: f"Archived {_days(p)}",
    "never_published": lambda _: "Never published",
    "other": lambda _: "To review",
    "not_searched": lambda p: f"Not searched in {_days(p)}",
    "synced_more_than_searched": lambda _: "Synced more often than searched",
    "syncs_change_nothing": lambda _: "Syncs change nothing",
    "no_real_run": lambda p: f"No real run in {_days(p)}",
    "not_loaded": lambda p: f"Not loaded in {_days(p)}",
    "fork_unused": lambda p: f"Fork unused for {_days(p)}",
    "not_called": lambda p: f"Not called in {_days(p)}",
    "personal_not_called": lambda p: f"Not called by you in {_days(p)}",
    "no_message": lambda p: f"No message in {_days(p)}",
    "deactivated_long": lambda p: f"Deactivated {_days(p)}",
    "schedule_unchanged": lambda p: (
        f"Ran {_counted(_number(p, 'runs'), 'time', 'times')}, "
        f"{_number(p, 'changed')} after a change"
    ),
    "no_run": lambda p: f"No run in {_days(p)}",
    "never_used": lambda _: "Never used",
    "expensive_model": lambda p: (
        f"Costly model, {_counted(_number(p, 'runs'), 'run', 'runs')} in 30 days"
    ),
    "model_never_used": lambda _: "Never used",
    "unused": lambda p: f"Unused for {_days(p)}",
    "unreferenced": lambda _: "Nothing uses it",
}
"""English reasons for the email, keyed like `housekeeping.reasons` in the console's en.json."""


def reason_text(finding: HousekeepingFinding) -> str:
    """Why a resource is suggested, in English, as the console words it."""
    phrase = REASON_TEXT.get(finding.reason_key, REASON_TEXT["other"])
    return phrase(finding.params)


def _zone(name: str | None) -> tzinfo:
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return UTC


def due_week(now: datetime, time_zone: str | None) -> str | None:
    """The ISO week a member at `time_zone` is due this week's digest for, or `None`."""
    local = now.astimezone(_zone(time_zone))
    if local.weekday() != 0 or local.hour < DIGEST_HOUR:
        return None
    year, week, _ = local.isocalendar()
    return f"{year}-W{week:02d}"


def occurrence_id(organization_id: UUID, week: str) -> str:
    return f"{organization_id}:{week}"


async def due_members(
    db: AsyncSession, *, now: datetime, organization_id: UUID
) -> list[tuple[MemberZone, str]]:
    """The organization's members due a digest at `now` who have not had this week's."""
    members = await member_repo.list_member_zones(db, organization_id=organization_id)
    return (await _not_yet_sent(db, now=now, members=members)).get(organization_id, [])


async def organizations_due(db: AsyncSession, *, now: datetime) -> list[UUID]:
    """The organizations with a member due a digest at `now` who has not had this week's."""
    members = await member_repo.list_member_zones_across_organizations(db)
    return list(await _not_yet_sent(db, now=now, members=members))


async def _not_yet_sent(
    db: AsyncSession, *, now: datetime, members: list[MemberZone]
) -> dict[UUID, list[tuple[MemberZone, str]]]:
    pending = [
        (member, occurrence_id(member.organization_id, week))
        for member in members
        if (week := due_week(now, member.time_zone)) is not None
    ]
    sent = await notification_repo.recipients_with_occurrences(
        db,
        event_type=NotificationEventType.HOUSEKEEPING_DIGEST.value,
        recipient_ids=sorted({member.user_id for member, _ in pending}),
        occurrence_ids=sorted({occurrence for _, occurrence in pending}),
    )
    due: dict[UUID, list[tuple[MemberZone, str]]] = {}
    for member, occurrence in pending:
        if (member.user_id, occurrence) not in sent:
            due.setdefault(member.organization_id, []).append((member, occurrence))
    return due


def _saving(finding: HousekeepingFinding) -> Decimal:
    return finding.estimated_monthly_usd or Decimal(0)


def _one_per_resource(findings: list[HousekeepingFinding]) -> list[HousekeepingFinding]:
    """The finding with the largest saving per resource, the oldest on a tie.

    A resource's suggestions are alternatives, so it counts once and its saving is
    the largest of theirs. `findings` arrive oldest first.
    """
    best: dict[tuple[str, UUID], HousekeepingFinding] = {}
    for finding in findings:
        key = (finding.resource_type, finding.resource_id)
        held = best.get(key)
        if held is None or _saving(finding) > _saving(held):
            best[key] = finding
    return list(best.values())


def _types(findings: list[HousekeepingFinding]) -> list[HousekeepingDigestType]:
    counts = Counter(finding.resource_type for finding in findings)
    return [
        HousekeepingDigestType(
            label=TYPE_LABELS.get(resource_type, resource_type.replace("_", " ").capitalize()),
            count=count,
            path=TYPE_PATHS.get(resource_type, "/dashboard"),
        )
        for resource_type, count in sorted(counts.items())
    ]


def _total(findings: list[HousekeepingFinding]) -> Decimal | None:
    total = sum((_saving(finding) for finding in findings), Decimal(0))
    return total or None


class Digest:
    """This week's housekeeping digest for one organization's members who are due it.

    Example:
        >>> await Digest(db, organization_id, now=tick.scheduled_for).send()
    """

    def __init__(self, db: AsyncSession, organization_id: UUID, *, now: datetime) -> None:
        self.db = db
        self.organization_id = organization_id
        self.now = now
        self._service = HousekeepingService(db)

    async def send(self) -> int:
        """Write the digest to every member due it who has something to review.

        Returns:
            How many members it was written to.
        """
        due = await due_members(self.db, now=self.now, organization_id=self.organization_id)
        organization = (
            await self._organization()
            if any(member.role in ADMIN_ROLES for member, _ in due)
            else None
        )
        notifications = NotificationService(self.db)
        written = 0
        for member, occurrence in due:
            digest = await self._for(member, organization)
            if digest is not None and await notifications.housekeeping_digest(
                digest,
                organization_id=self.organization_id,
                recipient_id=member.user_id,
                occurrence_id=occurrence,
            ):
                written += 1
        logger.info(
            "housekeeping_digest_sent",
            extra={"organization_id": str(self.organization_id), "written": written},
        )
        return written

    async def _for(
        self, member: MemberZone, organization: HousekeepingDigestOrganization | None
    ) -> HousekeepingDigest | None:
        ctx = AuthContext(
            user_id=member.user_id,
            organization_id=self.organization_id,
            role=member.role,
            is_app_admin=member.is_app_admin,
        )
        money = may_see_money(ctx)
        resources = _one_per_resource(await self._service.actionable(ctx, now=self.now))
        part = organization if member.role in ADMIN_ROLES else None
        if not resources and part is None:
            return None
        top = sorted(
            resources,
            key=lambda finding: (-(_saving(finding) if money else 0), finding.first_seen_at),
        )[:TOP]
        names = await self._service.names(ctx, top)
        return HousekeepingDigest(
            organization_name=member.organization_name,
            count=len(resources),
            estimated_monthly_usd=_total(resources) if money else None,
            items=[
                HousekeepingDigestItem(
                    resource_type=finding.resource_type,
                    resource_id=finding.resource_id,
                    name=names.get((finding.resource_type, finding.resource_id), ("", None))[0]
                    or "Unnamed",
                    reason=reason_text(finding),
                    estimated_monthly_usd=(finding.estimated_monthly_usd or None)
                    if money
                    else None,
                )
                for finding in top
            ],
            types=_types(resources),
            organization=part,
        )

    async def _organization(self) -> HousekeepingDigestOrganization | None:
        """What the whole organization has to review, or `None` when there is nothing.

        A member's personal resources are theirs alone to review, so they are left out.
        """
        resources = _one_per_resource(
            [
                finding
                for finding in await self._service.organization_wide(self.organization_id)
                if finding.owner_user_id is None
            ]
        )
        horizon = self.now + KEEPS_AHEAD
        expiring = sum(
            1
            for keep in await housekeeping_repo.active_keeps(
                self.db, organization_id=self.organization_id, now=self.now
            )
            if keep.expires_at is not None and keep.expires_at <= horizon
        )
        if not resources and not expiring:
            return None
        return HousekeepingDigestOrganization(
            count=len(resources),
            estimated_monthly_usd=_total(resources),
            types=_types(resources),
            keeps_expiring=expiring,
        )
