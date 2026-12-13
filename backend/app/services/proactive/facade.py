"""`ProactiveService`: everything the platform does for people on its own initiative (#2301).

All of it happens in background jobs, never inside somebody's request: the
nightly look at each person's week, installing a role pack they accepted, and
greeting a new member in the chat apps. A request only ever queues one of these.
"""

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.organization import OrganizationMember
from app.repositories import member_repo, suggestion_repo
from app.repositories.member import SweepCandidate
from app.schemas.suggestion import BriefingPreferences, YourDay
from app.schemas.user import WorkingHours
from app.services.background_jobs import enqueue
from app.worker.jobs import (
    BRIEF_PERSON,
    INSTALL_ROLE_PACK,
    LOOK_THROUGH_WATCH,
    THINK_FOR_PERSON,
    WELCOME_MEMBER,
    InstallRolePack,
    LookThroughWatch,
    ThinkForPerson,
    WelcomeMember,
)

# The starter agent's handle - `_thinker.STARTER_SLUG`, repeated here so queueing
# stays light (below).
_STARTER_SLUG = "agenticos"

# From the hour the organization chose, three hours wide: the sweep is hourly,
# and one that misses a tick still lands. `NightlyLook.due` keeps it to once.
_WINDOW_HOURS = 3


def _its_time(candidate: SweepCandidate, now: datetime) -> bool:
    return scheduled_day(candidate, now) is not None


def scheduled_day(candidate: SweepCandidate, now: datetime) -> date | None:
    """Whether it is this person's hour, on one of the organization's days, where they are.

    `before_work` aims an hour before the working hours their profile states and
    falls back to the organization's hour for a profile that states none.

    Anchored on the day's actual occurrence, date and all - today's, or
    yesterday's when a late hour's window runs past midnight - so the small
    hours of Monday are not read as the tail of Monday's 23:00 (Codex on #2324).
    """
    zone = ZoneInfo(candidate.time_zone or "UTC")
    local = now.astimezone(zone)
    hour = candidate.hour
    if candidate.timing == "before_work" and candidate.working_hours is not None:
        hour = (WorkingHours.model_validate(candidate.working_hours).start_hour - 1) % 24
    for days_back in (0, 1):
        day = local.date() - timedelta(days=days_back)
        if day.isoweekday() not in candidate.days:
            continue
        start = datetime.combine(day, time(hour), tzinfo=zone)
        if start <= local < start + timedelta(hours=_WINDOW_HOURS):
            return day
    return None


def _per_person(kind: str, organization_id: UUID, user_id: UUID) -> str:
    """The dedupe key of one person's job of `kind` in one organization."""
    return f"{kind}:{organization_id}:{user_id}"


class ProactiveService:
    """Queueing is light; the work is deferred.

    The services that add a member - invitations, the default organization,
    directory sync - queue a welcome from here, and they sit underneath the agent
    runtime that the work itself needs (routines, the model call). So the methods
    that run in the worker import their modules when called, and importing this
    class costs a queueing service nothing.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def sweep(self, *, now: datetime) -> int:
        """Queue the nightly look for everybody whose hour it is and who is due.

        And the morning briefing, at the same hour, for whoever has findings
        waiting. Returns how many of both were queued. Each job decides whether
        there is anything to read or to say; this only decides whose turn it is.
        """
        from app.services.proactive._nightly import NightlyLook

        nightly = NightlyLook(self.db)
        queued = 0
        for candidate in await member_repo.sweep_candidates(self.db, agent_slug=_STARTER_SLUG):
            if not _its_time(candidate, now):
                continue
            if not await nightly.due(candidate.organization_id, candidate.user_id, now=now):
                continue
            # One look per person at a time: a look still queued behind a busy
            # pool at the next sweep would otherwise run twice, and both copies
            # would pass the same spend check.
            await enqueue(
                self.db,
                THINK_FOR_PERSON,
                ThinkForPerson(
                    organization_id=candidate.organization_id, user_id=candidate.user_id
                ),
                organization_id=candidate.organization_id,
                dedupe_key=_per_person("think", candidate.organization_id, candidate.user_id),
                concurrency_key=_per_person(
                    "proactivity", candidate.organization_id, candidate.user_id
                ),
                dedupe_active=True,
            )
            queued += 1
        for candidate in await member_repo.briefing_candidates(self.db, now=now):
            if not _its_time(candidate, now):
                continue
            await enqueue(
                self.db,
                BRIEF_PERSON,
                ThinkForPerson(
                    organization_id=candidate.organization_id, user_id=candidate.user_id
                ),
                organization_id=candidate.organization_id,
                dedupe_key=_per_person("brief", candidate.organization_id, candidate.user_id),
                concurrency_key=_per_person(
                    "proactivity", candidate.organization_id, candidate.user_id
                ),
                dedupe_active=True,
            )
            queued += 1
        return queued

    async def think_for(
        self, organization_id: UUID, user_id: UUID, *, refresh_open: bool = False
    ) -> int:
        """The nightly look at one person. Returns how many proposals are new."""
        from app.services.proactive._personal import PersonalLook

        return await PersonalLook(self.db).look(organization_id, user_id, refresh_open=refresh_open)

    async def queue_context_change(self, organization_id: UUID, user_id: UUID) -> UUID | None:
        """Keep one queued refresh per person, including a follow-up to an active read."""
        from app.repositories import organization_repo, user_repo

        organization = await organization_repo.get_by_id(self.db, organization_id)
        person = await user_repo.get_by_id(self.db, user_id)
        if (
            organization is None
            or not organization.proactive_enabled
            or organization.proactive_model_profile_id is None
            or person is None
            or not person.is_active
            or person.proactive_opt_out
            or await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=user_id
            )
            is None
        ):
            return None
        return await enqueue(
            self.db,
            THINK_FOR_PERSON,
            ThinkForPerson(organization_id=organization_id, user_id=user_id),
            organization_id=organization_id,
            run_after=datetime.now(UTC) + timedelta(seconds=30),
            dedupe_key=f"personal-change:{organization_id}:{user_id}",
            concurrency_key=_per_person("proactivity", organization_id, user_id),
        )

    async def queue_open_refresh(self, organization_id: UUID) -> list[UUID]:
        """Queue one bounded refresh per person, serialized with their ordinary nightly look."""
        queued = []
        for user_id in await suggestion_repo.open_generated_people(
            self.db, organization_id=organization_id
        ):
            job_id = await enqueue(
                self.db,
                THINK_FOR_PERSON,
                ThinkForPerson(organization_id=organization_id, user_id=user_id, refresh_open=True),
                organization_id=organization_id,
                dedupe_key=_per_person("refresh-open", organization_id, user_id),
                concurrency_key=_per_person("proactivity", organization_id, user_id),
                dedupe_active=True,
            )
            if job_id is not None:
                queued.append(job_id)
        return queued

    async def sweep_watches(self, *, now: datetime) -> int:
        """Queue a look for every watch whose time has come. Returns how many were queued."""
        from app.services.proactive._watch import WatchLook

        look = WatchLook(self.db)
        await look.expire_due(now=now)
        due = await look.due(now=now)
        for watch in due:
            await enqueue(
                self.db,
                LOOK_THROUGH_WATCH,
                LookThroughWatch(watch_id=watch.id, scheduled_for=now),
                organization_id=watch.organization_id,
                dedupe_key=f"watch:{watch.id}",
                concurrency_key=_per_person("proactivity", watch.organization_id, watch.user_id),
                dedupe_active=True,
            )
        return len(due)

    async def look_through(self, watch_id: UUID, *, scheduled_for: datetime | None = None) -> int:
        """One look through one watch's connection. Returns how many findings are new."""
        from app.services.proactive._watch import WatchLook

        return await WatchLook(self.db).look(watch_id, scheduled_for=scheduled_for)

    async def brief(self, organization_id: UUID, user_id: UUID) -> int:
        """One person's morning briefing. Returns how many findings it listed."""
        from app.services.proactive import _briefing

        return await _briefing.brief(self.db, organization_id, user_id, now=datetime.now(UTC))

    async def _membership(self, ctx: AuthContext, *, lock: bool = False) -> OrganizationMember:
        if ctx.user_id is None or ctx.api_key_id is not None or ctx.key_scopes is not None:
            raise AuthenticationError(message="A briefing belongs to a signed-in person")
        member = await member_repo.get(
            self.db, organization_id=ctx.organization_id, user_id=ctx.user_id, for_update=lock
        )
        if member is None:
            raise NotFoundError(message="Membership not found")
        return member

    async def your_day(self, ctx: AuthContext) -> YourDay | None:
        from app.services.proactive import _briefing

        return await _briefing.open_day(
            self.db, ctx, await self._membership(ctx), now=datetime.now(UTC)
        )

    async def read_day(self, ctx: AuthContext, generated_at: datetime) -> None:
        from app.services.proactive import _briefing

        await _briefing.mark_read(self.db, await self._membership(ctx, lock=True), generated_at)

    async def briefing_preferences(self, ctx: AuthContext) -> BriefingPreferences:
        from app.services.proactive import _briefing

        return _briefing.preferences(await self._membership(ctx))

    async def configure_briefing(
        self,
        ctx: AuthContext,
        *,
        table: tuple[UUID, bool] | None = None,
        agent_id: UUID | None = None,
    ) -> BriefingPreferences:
        from app.services.proactive import _briefing

        return await _briefing.configure(
            self.db, ctx, await self._membership(ctx, lock=True), table=table, agent_id=agent_id
        )

    async def queue_role_pack(self, organization_id: UUID, user_id: UUID, pack_id: str) -> None:
        """Install a role pack the person accepted, in the background.

        One installation per person and pack at a time: two acceptances that both
        read the suggestion open - a double click - would each create the pack's
        routines.
        """
        await enqueue(
            self.db,
            INSTALL_ROLE_PACK,
            InstallRolePack(organization_id=organization_id, user_id=user_id, pack_id=pack_id),
            organization_id=organization_id,
            dedupe_key=f"{_per_person('role-pack', organization_id, user_id)}:{pack_id}",
            dedupe_active=True,
        )

    async def install_role_pack(self, organization_id: UUID, user_id: UUID, pack_id: str) -> int:
        from app.services.proactive import _role_pack

        return await _role_pack.install(self.db, organization_id, user_id, pack_id)

    async def queue_welcome(self, organization_id: UUID, user_id: UUID) -> None:
        """Greet somebody who just joined, in the background, in the request that added them."""
        await enqueue(
            self.db,
            WELCOME_MEMBER,
            WelcomeMember(organization_id=organization_id, user_id=user_id),
            organization_id=organization_id,
        )

    async def welcome(self, organization_id: UUID, user_id: UUID) -> int:
        from app.services.proactive import _welcome

        return await _welcome.welcome(self.db, organization_id, user_id)
