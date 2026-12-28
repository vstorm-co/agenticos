"""The weekly housekeeping digest: what each member could clean up, on their own Monday morning.

A member is due from 08:00 on Monday in their own time zone until that day ends,
once per ISO week. The occurrence id names the organization and the week, so a
second tick in the same week, or a retried job, writes nothing twice.
"""

import logging
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.currency import ReportingQuote
from app.core.permissions import OrgRoleName, Perm, RoleGrants, role_has
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.notification import NotificationEventType
from app.db.models.organization import custom_role_grants
from app.repositories import housekeeping_repo, member_repo, notification_repo
from app.repositories.member import MemberZone
from app.schemas.housekeeping import (
    HousekeepingDigest,
    HousekeepingDigestItem,
    HousekeepingDigestOrganization,
    HousekeepingDigestType,
)
from app.services.authz import PrincipalService
from app.services.currency import CurrencyService
from app.services.housekeeping.describe import Description, describe
from app.services.housekeeping.digest_i18n import locale_of, phrase, reason, type_line
from app.services.housekeeping.service import HousekeepingService, sum_of_cents, zone_of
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
    "eval_suite": "/evals/suites",
    "member": "/housekeeping?type=member",
}
"""The tab whose To review filter lists a type, as the dashboard's Housekeeping card links it."""


def type_path(resource_type: str, organization_id: UUID | None) -> str:
    """Where a type's suggestions are listed for review.

    Models have no list of their own: the organization's AI & services tab lists
    the ones nothing uses, and without the organization the organizations list
    is as close as a link gets.
    """
    if resource_type == "model_profile":
        return f"/orgs/{organization_id}/members?tab=assistant" if organization_id else "/orgs"
    return TYPE_PATHS.get(resource_type, "/dashboard")


OVERVIEW_PATH = "/housekeeping"
"""The Housekeeping page, listing every type's suggestions at once."""


def item_path(resource_type: str, resource_id: UUID) -> str:
    """The Housekeeping page with one resource's detail panel open."""
    return f"{OVERVIEW_PATH}?item={resource_type}:{resource_id}"


def landing(
    role: str,
    top: list[HousekeepingFinding],
    organization_id: UUID,
    *,
    grants: RoleGrants | None = None,
) -> str:
    """Where the digest leads its reader: the Housekeeping page, or their first list.

    The page leads those who may read runs; anyone else lands on the list holding
    the suggestion worth looking at first.
    """
    if role_has(role, Perm.RUNS_VIEW, grants) or not top:
        return OVERVIEW_PATH
    return type_path(top[0].resource_type, organization_id)


def due_week(now: datetime, time_zone: str | None) -> str | None:
    """The ISO week a member at `time_zone` is due this week's digest for, or `None`."""
    local = now.astimezone(zone_of(time_zone))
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


def _types(
    findings: list[HousekeepingFinding], locale: str, organization_id: UUID
) -> list[HousekeepingDigestType]:
    counts = Counter(finding.resource_type for finding in findings)
    return [
        HousekeepingDigestType(
            resource_type=resource_type,
            label=type_line(locale, resource_type, count),
            count=count,
            path=type_path(resource_type, organization_id),
        )
        for resource_type, count in sorted(counts.items())
    ]


def _in_language(
    organization: HousekeepingDigestOrganization | None, locale: str
) -> HousekeepingDigestOrganization | None:
    """The organization's part with its type lines in the reader's language."""
    if organization is None:
        return None
    return organization.model_copy(
        update={
            "types": [
                kind.model_copy(update={"label": type_line(locale, kind.resource_type, kind.count)})
                for kind in organization.types
            ]
        }
    )


def _total(findings: list[HousekeepingFinding]) -> Decimal | None:
    total = sum_of_cents(_saving(finding) for finding in findings)
    return total or None


def _reported(findings: list[HousekeepingFinding], quote: ReportingQuote) -> Decimal | None:
    """The total in the reporting currency, each part converted and rounded before adding."""
    return CurrencyService.reported_sum(quote, (_saving(finding) for finding in findings)) or None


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
        self._quote = ReportingQuote()

    async def send(self) -> int:
        """Write the digest to every member due it who has something to review.

        Nobody is written to while the organization has housekeeping switched off.

        Returns:
            How many members it was written to.
        """
        if not await self._service.enabled(self.organization_id):
            return 0
        self._quote = await CurrencyService(self.db).reporting_quote(self.organization_id)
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
        grants = custom_role_grants(member.role, member.custom_role)
        ctx = PrincipalService(self.db).for_membership_role(
            user_id=member.user_id,
            organization_id=self.organization_id,
            role=member.role,
            role_perms=grants,
            custom_role_id=member.custom_role.id if member.custom_role else None,
            account_is_app_admin=member.is_app_admin,
        )
        money = may_see_money(ctx)
        locale = locale_of(member.locale)
        resources = _one_per_resource(await self._service.actionable(ctx, now=self.now))
        part = _in_language(organization, locale) if member.role in ADMIN_ROLES else None
        if not resources and part is None:
            return None
        top = sorted(
            resources,
            key=lambda finding: (-(_saving(finding) if money else 0), finding.first_seen_at),
        )[:TOP]
        described = await describe(
            self._service.db,
            organization_id=ctx.organization_id,
            resources=[(finding.resource_type, finding.resource_id) for finding in top],
        )
        return HousekeepingDigest(
            locale=locale,
            organization_name=member.organization_name,
            as_of=self.now.astimezone(zone_of(member.time_zone)),
            path=landing(member.role, top, self.organization_id, grants=grants),
            count=len(resources),
            estimated_monthly_usd=_total(resources) if money else None,
            estimated_monthly_reported=_reported(resources, self._quote) if money else None,
            items=[
                HousekeepingDigestItem(
                    resource_type=finding.resource_type,
                    resource_id=finding.resource_id,
                    name=described.get(
                        (finding.resource_type, finding.resource_id), Description()
                    ).name
                    or phrase(locale, "unnamed"),
                    reason=reason(locale, finding.reason_key, finding.params),
                    estimated_monthly_usd=(finding.estimated_monthly_usd or None)
                    if money
                    else None,
                    path=item_path(finding.resource_type, finding.resource_id),
                )
                for finding in top
            ],
            types=_types(resources, locale, self.organization_id),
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
            estimated_monthly_reported=_reported(resources, self._quote),
            types=_types(resources, "en", self.organization_id),
            keeps_expiring=expiring,
        )
