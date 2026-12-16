"""The rules about routines and watches: unread output, long pauses, and two patterns.

The thresholds come from the organization's settings. The two patterns -
firing far more often than the output is read, and answering the same every
time - have fixed parameters and are only switched on or off.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue

from app.repositories import housekeeping_repo
from app.repositories.housekeeping import LiveRoutine, RoutineFires
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.usage import UsageService

WINDOW_DAYS = 30
"""Fires, unread fires and cost are counted over this many days."""
READ_WINDOW_DAYS = 60
"""How far back read days are counted for "read every ~N days"."""
MIN_OBSERVED_DAYS = WINDOW_DAYS
"""A routine younger than this, or read days recorded for less, is not judged yet."""
MIN_FIRES = 8
MIN_UNREAD_SHARE = Decimal("0.75")
SAME_ANSWERS = 5
CADENCE_DAYS = (1, 3, 7, 14, 30)
"""Every N days the schedule editor offers; a proposed cadence is one of these."""
WATCH_MINUTES = (15, 30, 60, 180, 360, 720, 1440, 10080)
"""The intervals the watch form offers."""
_DAY = 86400


def _belongs_to(routine: LiveRoutine) -> tuple[tuple[str, UUID], ...]:
    return () if routine.agent_id is None else (("agent", routine.agent_id),)


def _fires_every_days(fires: RoutineFires) -> Decimal:
    return Decimal(WINDOW_DAYS) / fires.fires


def _scheduled_every_days(routine: LiveRoutine) -> Decimal:
    """How often an interval routine is set to fire, so a retimed one is not judged by the
    fires of its old cadence; zero for a cron schedule."""
    return Decimal(routine.interval_seconds or 0) / _DAY


def _monthly(fires: RoutineFires, current: Decimal) -> Decimal:
    """A month at the current cadence.

    The window's spend is at the observed cadence, which is more often than the
    current one when the routine was retimed within it, so it is scaled down.
    """
    return fires.cost_usd * _fires_every_days(fires) / current


def _saving(fires: RoutineFires, current: Decimal, proposed: int) -> Decimal:
    """A month at the current cadence less a month at the proposed one."""
    return (_monthly(fires, current) * (1 - current / proposed)).quantize(Decimal("0.000001"))


def _watch_minutes(current_days: Decimal) -> int:
    minutes = current_days * 1440
    return max((m for m in WATCH_MINUTES if m <= minutes), default=WATCH_MINUTES[0])


async def _fires(rule_input: RuleInput) -> dict[UUID, RoutineFires]:
    return await housekeeping_repo.routine_fires_since(
        rule_input.db,
        organization_id=rule_input.organization_id,
        since=rule_input.now - timedelta(days=WINDOW_DAYS),
    )


class RoutineUnread:
    """Active, and nobody has read its output for the threshold → suggest pausing or archiving."""

    key = "routine_unread"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.routine_unread
        if not threshold.enabled:
            return []
        routines = [
            routine
            for routine in await housekeeping_repo.live_routines(
                rule_input.db, organization_id=rule_input.organization_id
            )
            if routine.is_active
        ]
        cutoff = rule_input.now - timedelta(days=threshold.days)
        fires = await _fires(rule_input)
        found: list[Candidate] = []
        usage = UsageService(rule_input.db)
        for resource_type in ("routine", "watch"):
            of_type = [r for r in routines if r.resource_type == resource_type]
            uses = await usage.last_uses(
                rule_input.organization_id, resource_type, [r.resource_id for r in of_type]
            )
            for routine in of_type:
                use = uses.get(routine.resource_id)
                if use is None or use.unused_since > cutoff:
                    continue
                spent = fires.get(routine.resource_id)
                found.append(
                    Candidate(
                        resource_type=resource_type,
                        resource_id=routine.resource_id,
                        reason_key="output_unread",
                        params={
                            "since": use.unused_since.isoformat(),
                            "days": (rule_input.now - use.unused_since).days,
                            "last_read_at": None
                            if use.last_used_at is None
                            else use.last_used_at.isoformat(),
                        },
                        owner_user_id=routine.owner_user_id,
                        estimated_monthly_usd=None if spent is None else spent.cost_usd,
                        belongs_to=_belongs_to(routine),
                    )
                )
        return found


class RoutinePaused:
    """Paused for the threshold → suggest archiving."""

    key = "routine_paused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.routine_paused
        if not threshold.enabled:
            return []
        cutoff = rule_input.now - timedelta(days=threshold.days)
        return [
            Candidate(
                resource_type=routine.resource_type,
                resource_id=routine.resource_id,
                reason_key="paused_long",
                params={
                    "since": routine.paused_at.isoformat(),
                    "days": (rule_input.now - routine.paused_at).days,
                },
                owner_user_id=routine.owner_user_id,
                belongs_to=_belongs_to(routine),
            )
            for routine in await housekeeping_repo.live_routines(
                rule_input.db, organization_id=rule_input.organization_id
            )
            if not routine.is_active
            and routine.paused_at is not None
            and routine.paused_at <= cutoff
        ]


class RoutineCadence:
    """Fires far more often than its output is read → suggest firing as often as it is read.

    Over the last 30 days: at least 8 fires, at least 75 % of them finished after
    the latest read, and the output was read at least once in 60 days. The read
    interval divides the days actually observed - since the routine was created
    or read days began to be recorded, at most 60 - and a routine observed for
    less than 30 days is not judged. The proposal is the longest offered cadence
    no longer than the read interval, and only when it is longer than the
    current one: the observed cadence, or the configured interval when that is longer.
    """

    key = "routine_cadence"
    money_params: tuple[str, ...] = ("cost_30d", "monthly_cost")

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.routine_cadence.enabled:
            return []
        reads_started = await housekeeping_repo.read_days_started(rule_input.db)
        if reads_started is None:
            return []
        fires = await _fires(rule_input)
        read_days = await housekeeping_repo.read_day_counts(
            rule_input.db,
            organization_id=rule_input.organization_id,
            resource_type="routine",
            since=(rule_input.now - timedelta(days=READ_WINDOW_DAYS)).date(),
        )
        found: list[Candidate] = []
        for routine in await housekeeping_repo.live_routines(
            rule_input.db, organization_id=rule_input.organization_id
        ):
            if routine.resource_type != "routine" or not routine.is_active or not routine.scheduled:
                continue
            spent = fires.get(routine.resource_id)
            reads = read_days.get(routine.resource_id, 0)
            observed = min(
                READ_WINDOW_DAYS,
                (rule_input.now - max(reads_started, routine.created_at)).days,
            )
            if (
                observed < MIN_OBSERVED_DAYS
                or spent is None
                or reads == 0
                or spent.fires < MIN_FIRES
                or Decimal(spent.unread) < MIN_UNREAD_SHARE * spent.fires
            ):
                continue
            current = max(_fires_every_days(spent), _scheduled_every_days(routine))
            read_every = max(1, round(observed / reads))
            proposed = max(
                (days for days in CADENCE_DAYS if current < days <= read_every), default=None
            )
            if proposed is None:
                continue
            found.append(
                Candidate(
                    resource_type="routine",
                    resource_id=routine.resource_id,
                    reason_key="fires_more_than_read",
                    params=_cadence_params(spent, current, proposed, read_every=read_every),
                    estimated_monthly_usd=_saving(spent, current, proposed),
                    belongs_to=_belongs_to(routine),
                )
            )
        return found


class RoutineUnchanged:
    """The last five completed runs answered the same → suggest firing less often, or a watch."""

    key = "routine_unchanged"
    money_params: tuple[str, ...] = ("cost_30d", "monthly_cost")

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.routine_unchanged.enabled:
            return []
        answers = await housekeeping_repo.latest_answers(
            rule_input.db, organization_id=rule_input.organization_id, count=SAME_ANSWERS
        )
        fires = await _fires(rule_input)
        found: list[Candidate] = []
        for routine in await housekeeping_repo.live_routines(
            rule_input.db, organization_id=rule_input.organization_id
        ):
            if routine.resource_type != "routine" or not routine.is_active:
                continue
            latest = answers.get(routine.resource_id, [])
            fingerprints = {fingerprint for _, fingerprint in latest}
            if len(latest) < SAME_ANSWERS or len(fingerprints) != 1 or None in fingerprints:
                continue
            spent = fires.get(routine.resource_id)
            params: dict[str, JsonValue] = {
                "runs": SAME_ANSWERS,
                "since": latest[-1][0].isoformat(),
            }
            saving: Decimal | None = None
            if spent is not None:
                current = max(_fires_every_days(spent), _scheduled_every_days(routine))
                params["watch_interval_minutes"] = _watch_minutes(current)
                proposed = min((days for days in CADENCE_DAYS if days > current), default=None)
                if routine.scheduled and proposed is not None:
                    params.update(_cadence_params(spent, current, proposed))
                    saving = _saving(spent, current, proposed)
            found.append(
                Candidate(
                    resource_type="routine",
                    resource_id=routine.resource_id,
                    reason_key="same_answer",
                    params=params,
                    estimated_monthly_usd=saving,
                    belongs_to=_belongs_to(routine),
                )
            )
        return found


ACTIVE_ONLY = frozenset({RoutineUnread.key, RoutineCadence.key, RoutineUnchanged.key})
"""The rules about how a running routine or watch fires, which a paused one has settled."""


def _cadence_params(
    spent: RoutineFires, current: Decimal, proposed: int, *, read_every: int | None = None
) -> dict[str, JsonValue]:
    params: dict[str, JsonValue] = {
        "fires": spent.fires,
        "unread": spent.unread,
        "fires_every_days": float(round(current, 1)),
        "proposed_interval_seconds": proposed * _DAY,
        "cost_30d": str(spent.cost_usd),
        "monthly_cost": str(_monthly(spent, current).quantize(Decimal("0.000001"))),
    }
    if read_every is not None:
        params["read_every_days"] = read_every
    return params
