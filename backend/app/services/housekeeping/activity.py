"""A resource's weekly activity and monthly spend, as its Housekeeping detail panel draws them.

A week the platform no longer holds the rows of - before the resource existed, before
retention swept them, before read days began to be recorded - is marked not kept and
carries no counts, so the chart shows a gap rather than a zero nobody measured.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from decimal import Decimal
from itertools import pairwise
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.retention import RetentionClass
from app.db.models.credential import ModelProfile
from app.repositories import housekeeping_activity as activity_repo
from app.repositories import housekeeping_repo
from app.repositories.housekeeping_activity import Bucket, Buckets, Grain
from app.schemas.housekeeping import (
    ActivityFigures,
    ActivityGap,
    ActivityMarker,
    ActivityMeasure,
    ActivityWeek,
    HousekeepingActivity,
    MonthCost,
)
from app.services.retention import RetentionService

ACTIVITY_WEEKS: Final = 13
FULL_MONTHS: Final = 3
"""Full months shown before the current one."""


@dataclass(frozen=True)
class Series:
    """What one type's chart counts and which swept rows it depends on.

    Attributes:
        retention: The retention classes whose sweep removes the counted rows.
        read_days: The secondary series counts read days, recorded only since a watermark.
    """

    primary: ActivityMeasure
    secondary: ActivityMeasure | None = None
    retention: tuple[RetentionClass, ...] = ()
    read_days: bool = False


SERIES: Final[dict[str, Series]] = {
    "agent": Series("runs", retention=("runs",)),
    "routine": Series("fires", "opened_days", retention=("runs",), read_days=True),
    "watch": Series("fires", "read_days", retention=("runs",), read_days=True),
    "workflow": Series("runs"),
    "knowledge_base": Series("syncs", "search_days", read_days=True),
    "skill": Series("uses", retention=("runs",)),
    "channel_bot": Series("messages", retention=("conversations",)),
    "mcp_connection": Series("calls", retention=("runs", "conversations")),
    "model_profile": Series("runs", retention=("runs",)),
    "eval_suite": Series("eval_runs"),
}
"""The types with a chart; an API key, a secret and a skill fork have a timeline only."""

WEEKLY_COST: Final = frozenset({"agent", "routine", "watch", "workflow", "model_profile"})
"""The types whose weekly count is summed from rows that carry the cost too."""

MONTH_RETENTION: Final[dict[str, tuple[RetentionClass, ...]]] = {
    "agent": ("runs",),
    "routine": ("runs",),
    "watch": ("runs",),
    "model_profile": ("runs",),
    "channel_bot": ("runs", "conversations"),
    "workflow": (),
    "knowledge_base": (),
    "eval_suite": (),
}
"""The types with a monthly cost, and the classes whose sweep leaves a month's total short.

A workflow's retained spend outlives its runs, ingestion spend is never swept, and an
eval suite's results keep the runs they started; a month whose grading lost a price to
run retention is not kept.
"""


@dataclass(frozen=True)
class Subject:
    """The resource whose activity is read, and what its series need to know of it.

    Attributes:
        label: A model profile's label: its runs are found by it.
        flagged_label: For an agent, the model its cost suggestion is about.
        runs_kept_for: For a workflow, how long its own settings keep a run once it
            ended; None keeps them for good.
    """

    organization_id: UUID
    resource_type: str
    resource_id: UUID
    created_at: datetime
    label: str | None = None
    flagged_label: str | None = None
    runs_kept_for: timedelta | None = None


def zone_name(zone: tzinfo) -> str:
    """The IANA name PostgreSQL buckets in; UTC for a zone without one."""
    return getattr(zone, "key", "UTC")


def _monday(at: datetime, zone: tzinfo) -> date:
    local = at.astimezone(zone).date()
    return local - timedelta(days=local.weekday())


def _first_full_week(at: datetime, zone: tzinfo) -> date:
    """The first Monday at or after `at`, in `zone`: the first week nothing is missing from."""
    monday = _monday(at, zone)
    starts_at = datetime.combine(monday, time(), tzinfo=zone)
    return monday if starts_at >= at else monday + timedelta(weeks=1)


class ActivityReader:
    """Reads one resource's activity and monthly spend for a reader in `zone` at `now`."""

    def __init__(self, db: AsyncSession, *, subject: Subject, zone: tzinfo, now: datetime) -> None:
        self.db = db
        self.subject = subject
        self.zone = zone
        self.now = now
        self._cutoffs: dict[RetentionClass, datetime | None] = {}

    async def activity(
        self,
        *,
        starts: Sequence[datetime],
        money: bool,
        last_used_at: datetime | None,
        read_floor: datetime | None,
    ) -> HousekeepingActivity | None:
        """The last weeks of activity, from the Mondays in `starts`; None for a type without.

        Args:
            starts: The Monday midnights that start each week, oldest first.
            money: Whether the reader may see each week's cost.
            last_used_at: Drawn as a marker, also when it falls before the window.
            read_floor: The earliest moment read days are complete from.
        """
        series = SERIES.get(self.subject.resource_type)
        if series is None:
            return None
        since = starts[0]
        series_start, gap = await self._series_start(series, since=since, read_floor=read_floor)
        kept_since = max(since, datetime.combine(series_start, time(), tzinfo=self.zone))
        primary = await self._primary(since=since, grain="week")
        secondary = (
            await activity_repo.read_days(
                self.db,
                organization_id=self.subject.organization_id,
                resource_type=self.subject.resource_type,
                resource_id=self.subject.resource_id,
                since=since.date(),
                grain="week",
            )
            if series.secondary is not None
            else None
        )
        weekly_cost = money and self.subject.resource_type in WEEKLY_COST
        weeks = [
            _week(
                start.date(),
                kept=start.date() >= series_start,
                primary=primary.get(start.date(), Bucket()),
                secondary=None if secondary is None else secondary.get(start.date(), Bucket()),
                flagged=self.subject.flagged_label is not None,
                cost=weekly_cost,
            )
            for start in starts
        ]
        kept_failures = sum(
            primary.get(start.date(), Bucket()).flagged
            for start in starts
            if start.date() >= series_start
        )
        return HousekeepingActivity(
            primary=series.primary,
            secondary=series.secondary,
            weeks=weeks,
            series_start=series_start,
            gap_reason=gap,
            markers=await self._markers(since=since, last_used_at=last_used_at),
            figures=await self._figures(kept_since, failed=kept_failures),
        )

    async def monthly_costs(self) -> list[MonthCost]:
        """What a resource of a type in `MONTH_RETENTION` spent each month: the last full
        months and this one so far.

        A month that began before retention swept the rows its total sums is not kept,
        and has no total.
        """
        classes = MONTH_RETENTION[self.subject.resource_type]
        local = self.now.astimezone(self.zone).date()
        months = [local.replace(day=1)]
        for _ in range(FULL_MONTHS):
            months.insert(0, (months[0] - timedelta(days=1)).replace(day=1))
        since = datetime.combine(months[0], time(), tzinfo=self.zone)
        spent, short = await self._spend(since=since, grain="month")
        cutoff = await self._cutoff(classes)
        costs = []
        for month in months:
            kept = month not in short and (
                cutoff is None or datetime.combine(month, time(), tzinfo=self.zone) >= cutoff
            )
            costs.append(
                MonthCost(
                    month=month,
                    cost_usd=spent.get(month, Decimal(0)) if kept else None,
                    kept=kept,
                    partial=month == months[-1],
                )
            )
        return costs

    async def spent_since(self, since: datetime) -> Decimal:
        """What a model profile's or a channel bot's runs spent since `since`."""
        spent, _ = await self._spend(since=since, grain="month")
        return sum(spent.values(), Decimal(0))

    async def _series_start(
        self, series: Series, *, since: datetime, read_floor: datetime | None
    ) -> tuple[date, ActivityGap | None]:
        candidates: list[tuple[date, ActivityGap | None]] = [
            (since.date(), None),
            (_monday(self.subject.created_at, self.zone), "created"),
        ]
        cutoff = await self._cutoff(series.retention)
        if cutoff is not None:
            candidates.append((_first_full_week(cutoff, self.zone), "retention"))
        if self.subject.runs_kept_for is not None:
            kept_from = self.now - self.subject.runs_kept_for
            candidates.append((_first_full_week(kept_from, self.zone), "retention"))
        if series.read_days and read_floor is not None:
            candidates.append((_first_full_week(read_floor, self.zone), "tracking_started"))
        return max(candidates, key=lambda candidate: candidate[0])

    async def _cutoff(self, classes: Sequence[RetentionClass]) -> datetime | None:
        """The latest moment before which any of these classes' rows may be gone."""
        cutoffs = []
        for cls in classes:
            if cls not in self._cutoffs:
                days = await RetentionService(self.db).effective_days(
                    self.subject.organization_id, cls
                )
                self._cutoffs[cls] = None if days is None else self.now - timedelta(days=days)
            cutoff = self._cutoffs[cls]
            if cutoff is not None:
                cutoffs.append(cutoff)
        return max(cutoffs, default=None)

    async def _primary(self, *, since: datetime, grain: Grain) -> Buckets:
        db, subject = self.db, self.subject
        org, rid, zone = subject.organization_id, subject.resource_id, zone_name(self.zone)
        match subject.resource_type:
            case "agent":
                return await activity_repo.agent_runs(
                    db,
                    organization_id=org,
                    agent_id=rid,
                    since=since,
                    grain=grain,
                    zone=zone,
                    model_label=subject.flagged_label,
                )
            case "routine" | "watch":
                return await activity_repo.routine_fires(
                    db,
                    organization_id=org,
                    resource_type="routine" if subject.resource_type == "routine" else "watch",
                    resource_id=rid,
                    since=since,
                    grain=grain,
                    zone=zone,
                )
            case "workflow":
                return await activity_repo.workflow_runs(
                    db, organization_id=org, workflow_id=rid, since=since, grain=grain, zone=zone
                )
            case "knowledge_base":
                return await activity_repo.syncs(
                    db,
                    organization_id=org,
                    knowledge_base_id=rid,
                    since=since,
                    grain=grain,
                    zone=zone,
                )
            case "skill":
                return await activity_repo.skill_uses(
                    db, organization_id=org, skill_id=rid, since=since, grain=grain, zone=zone
                )
            case "channel_bot":
                return await activity_repo.bot_messages(
                    db, organization_id=org, bot_id=rid, since=since, grain=grain, zone=zone
                )
            case "mcp_connection":
                return await activity_repo.mcp_calls(
                    db, organization_id=org, connection_id=rid, since=since, grain=grain, zone=zone
                )
            case "model_profile":
                return await activity_repo.profile_runs(
                    db,
                    organization_id=org,
                    model_label=subject.label or "",
                    since=since,
                    grain=grain,
                    zone=zone,
                )
            case _:
                runs = await activity_repo.suite_runs(
                    db, organization_id=org, suite_id=rid, since=since, grain=grain, zone=zone
                )
                return {day: Bucket(count=len(ids)) for day, ids in runs.items()}

    async def _spend(
        self, *, since: datetime, grain: Grain
    ) -> tuple[dict[date, Decimal], set[date]]:
        """What each bucket spent, and the buckets missing a price retention removed."""
        db, subject = self.db, self.subject
        org, rid, zone = subject.organization_id, subject.resource_id, zone_name(self.zone)
        match subject.resource_type:
            case "knowledge_base":
                spent = await activity_repo.sync_spend(
                    db,
                    organization_id=org,
                    knowledge_base_id=rid,
                    since=since,
                    grain=grain,
                    zone=zone,
                )
            case "channel_bot":
                spent = await activity_repo.bot_spend(
                    db, organization_id=org, bot_id=rid, since=since, grain=grain, zone=zone
                )
            case "eval_suite":
                runs = await activity_repo.suite_runs(
                    db, organization_id=org, suite_id=rid, since=since, grain=grain, zone=zone
                )
                spends = {
                    day: await housekeeping_repo.eval_runs_spend(
                        db, organization_id=org, eval_run_ids=ids
                    )
                    for day, ids in runs.items()
                }
                return (
                    {day: cost for day, (cost, _) in spends.items()},
                    {day for day, (_, short) in spends.items() if short},
                )
            case _:
                spent = await self._primary(since=since, grain=grain)
        return {day: bucket.cost for day, bucket in spent.items()}, set()

    async def _figures(self, since: datetime, *, failed: int) -> ActivityFigures:
        org, rid = self.subject.organization_id, self.subject.resource_id
        match self.subject.resource_type:
            case "workflow":
                return ActivityFigures(failed=failed)
            case "mcp_connection":
                return ActivityFigures(
                    callers=await activity_repo.mcp_callers(
                        self.db, organization_id=org, connection_id=rid, since=since
                    )
                )
            case "channel_bot":
                return ActivityFigures(
                    people=await activity_repo.bot_people(
                        self.db, organization_id=org, bot_id=rid, since=since
                    )
                )
            case "skill":
                return ActivityFigures(
                    agents=await activity_repo.skill_agents(
                        self.db, organization_id=org, skill_id=rid, since=since
                    )
                )
            case _:
                return ActivityFigures()

    async def _markers(
        self, *, since: datetime, last_used_at: datetime | None
    ) -> list[ActivityMarker]:
        markers = (
            [] if last_used_at is None else [ActivityMarker(kind="last_used", at=last_used_at)]
        )
        if self.subject.resource_type == "agent":
            change = await self._model_change(since)
            if change is not None:
                markers.append(change)
        return sorted(markers, key=lambda marker: marker.at)

    async def _model_change(self, since: datetime) -> ActivityMarker | None:
        """The newest version in the window that moved the agent to another model profile."""
        versions = await activity_repo.published_models(
            self.db,
            organization_id=self.subject.organization_id,
            agent_id=self.subject.resource_id,
        )
        moved = [
            (at, profile)
            for (_, before), (at, profile) in pairwise(versions)
            if profile != before and at >= since
        ]
        if not moved:
            return None
        at, profile = moved[-1]
        profile_id = _uuid(profile)
        rows = (
            await housekeeping_repo.resources(
                self.db,
                organization_id=self.subject.organization_id,
                resource_type="model_profile",
                ids=[profile_id],
            )
            if profile_id is not None
            else []
        )
        labels = [row.label for row in rows if isinstance(row, ModelProfile)]
        return ActivityMarker(kind="model_change", at=at, model_label=labels[0] if labels else None)


def _uuid(value: str | None) -> UUID | None:
    """A stored spec's profile id; a spec from before ids were checked may hold anything."""
    try:
        return None if value is None else UUID(value)
    except ValueError:
        return None


def _week(
    week_start: date,
    *,
    kept: bool,
    primary: Bucket,
    secondary: Bucket | None,
    flagged: bool,
    cost: bool,
) -> ActivityWeek:
    if not kept:
        return ActivityWeek(week_start=week_start, kept=False, primary=None)
    return ActivityWeek(
        week_start=week_start,
        kept=True,
        primary=primary.count,
        secondary=None if secondary is None else secondary.count,
        flagged=primary.flagged if flagged else None,
        cost_usd=primary.cost if cost else None,
    )
