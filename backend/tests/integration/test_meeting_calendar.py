"""Bots sent to the calls on a member's calendars (#2093), against a real database:
the upcoming list, sending and skipping one occurrence, the auto-join rule, and the
sweep that keeps joins in step with the calendar and sends the ones due.

The calendars are never called: `read_calendars` answers from the test.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppException, BadRequestError, ConflictError, NotFoundError
from app.db.models.meeting import (
    AutoJoin,
    CalendarJoinStatus,
    Meeting,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
    MeetingParticipant,
    MeetingSeries,
)
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.repositories import meeting_repo
from app.schemas.meeting import CalendarSettingsWrite, SeriesFollow
from app.services.meetings import calendar
from app.services.meetings.calendar import (
    CalendarEvent,
    CalendarRead,
    MeetingCalendarService,
    send_due_bots,
    start_join,
    sync_calendars,
)
from tests.integration import test_meetings
from tests.integration.test_meetings import (
    World,
    make_world,
    published_agent,
    second_member,
    sessions,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ACCOUNT = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
OTHER_ACCOUNT = uuid.UUID("00000000-0000-0000-0000-0000000000b2")
MEET = "https://meet.google.com/abc-defg-hij"


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


class Calendars:
    """What the member's calendars hold, and which accounts were read in full."""

    def __init__(self) -> None:
        self.events: list[CalendarEvent] = []
        # The same calls read on another calendar too, and folded into `events`.
        self.elsewhere: list[CalendarEvent] = []
        self.complete: set[str] = {str(ACCOUNT)}
        self.partial: set[str] = set()
        self.errors: list[str] = []
        self.failure: AppException | None = None
        self.windows: list[tuple[datetime, datetime]] = []

    async def read(self, db, *, organization_id, user_id, start, end) -> CalendarRead:
        self.windows.append((start, end))
        if self.failure is not None:
            raise self.failure
        shown = [event for event in self.events if event.ends_at > start and event.starts_at < end]
        return CalendarRead(
            events=shown,
            occurrences={event.event_key: event for event in [*self.elsewhere, *shown]},
            calendars=1,
            complete=set(self.complete),
            partial=set(self.partial),
            errors=list(self.errors),
        )


@pytest.fixture
def calendars(monkeypatch) -> Calendars:
    held = Calendars()
    monkeypatch.setattr(calendar, "read_calendars", held.read)
    return held


def event(
    key: str = "evt1",
    *,
    starts_in: timedelta = timedelta(hours=2),
    minutes: int = 30,
    people: int = 3,
    series: str | None = None,
    declined: bool = False,
    cancelled: bool = False,
    url: str = MEET,
    emails: list[str] | None = None,
) -> CalendarEvent:
    starts_at = datetime.now(UTC).replace(microsecond=0) + starts_in
    addresses = emails or [f"p{n}@example.com" for n in range(people)]
    return CalendarEvent(
        event_key=f"{ACCOUNT}:{key}",
        series_key=f"{ACCOUNT}:{series}" if series else None,
        title=f"Call {key}",
        platform="google_meet",
        url=url,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=minutes),
        # Lower case, as the calendar readers write them.
        attendees=[{"email": email.lower(), "name": email.split("@")[0]} for email in addresses],
        declined=declined,
        cancelled=cancelled,
    )


async def rule(db: AsyncSession, world: World, auto_join: AutoJoin, **kwargs) -> None:
    await MeetingCalendarService(db).update_settings(
        world.ctx, CalendarSettingsWrite(auto_join=auto_join, **kwargs)
    )
    await db.commit()


async def joins(db: AsyncSession) -> dict[str, MeetingCalendarJoin]:
    rows = await db.scalars(select(MeetingCalendarJoin).execution_options(populate_existing=True))
    return {row.event_key.split(":", 1)[1]: row for row in rows.all()}


async def sweep(db: AsyncSession) -> int:
    # The sweep reads only members whose calendars were not read in the last minutes.
    for row in (await db.scalars(select(MeetingCalendarSettings))).all():
        row.synced_at = None
    await db.commit()
    await sync_calendars(sessions=sessions(db))
    return await send_due_bots(sessions=sessions(db))


async def add_join(
    db: AsyncSession, world: World, occurrence: CalendarEvent, *, source: str, status: str
) -> MeetingCalendarJoin:
    """A join made as an earlier sync or click left it."""
    join = await meeting_repo.add_calendar_join(
        db,
        organization_id=world.ctx.organization_id,
        user_id=world.ctx.user_id,
        event_key=occurrence.event_key,
        series_key=occurrence.series_key,
        title=occurrence.title,
        platform=occurrence.platform,
        url=occurrence.url,
        starts_at=occurrence.starts_at,
        ends_at=occurrence.ends_at,
        attendees=occurrence.attendees,
        source=source,
        status=CalendarJoinStatus(status),
    )
    await db.commit()
    return join


class TestUpcoming:
    async def test_the_list_says_which_calls_get_a_bot_and_why(self, db, world, calendars):
        calendars.events = [
            event("one", people=2),
            event("team", starts_in=timedelta(hours=3)),
            event("sent", starts_in=timedelta(hours=4), people=2),
        ]
        calendars.errors = ["work: Google said 500"]
        await rule(db, world, AutoJoin.NOT_ONE_ON_ONE)
        service = MeetingCalendarService(db)
        await service.send(world.ctx, f"{ACCOUNT}:sent")

        listed = await service.upcoming(world.ctx, days=3)

        by_key = {item.event_key.split(":", 1)[1]: item for item in listed.items}
        assert list(by_key) == ["one", "team", "sent"]
        assert (by_key["one"].one_on_one, by_key["one"].rule_sends_bot) == (True, False)
        assert by_key["team"].rule_sends_bot and by_key["team"].join is None
        assert by_key["sent"].join is not None and by_key["sent"].join.status == "scheduled"
        assert by_key["team"].attendees == ["p0@example.com", "p1@example.com", "p2@example.com"]
        assert (listed.calendars, listed.errors) == (1, ["work: Google said 500"])
        assert listed.incomplete == 0
        calendars.complete, calendars.partial = set(), {str(ACCOUNT)}
        assert (await service.upcoming(world.ctx, days=3)).incomplete == 1
        assert listed.settings is not None and listed.settings.auto_join == AutoJoin.NOT_ONE_ON_ONE
        start, end = calendars.windows[-1]
        assert end - start == timedelta(days=3)

    async def test_a_call_on_two_calendars_is_shown_through_the_copy_a_bot_is_due_for(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.OFF)
        shown = event()
        mine = replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")
        calendars.events = [shown]
        calendars.elsewhere = [mine]
        service = MeetingCalendarService(db)
        await service.send(world.ctx, mine.event_key)

        [item] = (await service.upcoming(world.ctx)).items

        assert item.event_key == mine.event_key
        assert item.join is not None and item.join.status == "scheduled"
        skipped = await service.skip(world.ctx, item.event_key)
        assert skipped.event_key == mine.event_key and skipped.status == "skipped"
        assert list(await joins(db)) == ["mine"]

    async def test_a_call_skipped_on_one_calendar_gets_no_bot_from_the_other(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.ALL)
        shown = event()
        mine = replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")
        calendars.events = [shown]
        calendars.elsewhere = [mine]
        await MeetingCalendarService(db).skip(world.ctx, mine.event_key)
        await db.commit()

        await sweep(db)

        assert {key: join.status for key, join in (await joins(db)).items()} == {"mine": "skipped"}

    async def test_a_call_with_a_bot_on_one_copy_is_shown_through_it_not_the_skipped_one(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.OFF)
        shown = event()
        mine = replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")
        calendars.events = [shown]
        calendars.elsewhere = [mine]
        await add_join(db, world, mine, source="manual", status="scheduled")
        await add_join(db, world, shown, source="rule", status="skipped")

        [item] = (await MeetingCalendarService(db).upcoming(world.ctx)).items

        assert item.event_key == mine.event_key
        assert item.join is not None and item.join.status == "scheduled"

    @pytest.mark.parametrize("held_by_shown", [True, False])
    async def test_a_call_skipped_where_it_is_shown_never_gets_a_bot_from_either_calendar(
        self, db, world, calendars, held_by_shown
    ):
        await rule(db, world, AutoJoin.ALL)
        shown = event(starts_in=timedelta(seconds=30))
        other = replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")
        calendars.events, calendars.elsewhere = [shown], [other]
        held = shown if held_by_shown else other
        await add_join(db, world, held, source="rule", status="scheduled")
        service = MeetingCalendarService(db)
        [item] = (await service.upcoming(world.ctx)).items
        await service.skip(world.ctx, item.event_key)
        await db.commit()

        sent = await sweep(db) + await sweep(db)

        assert sent == 0
        assert [join.status for join in (await joins(db)).values()] == ["skipped"]

    async def test_a_call_skipped_on_one_calendar_stays_skipped_when_moved_on_both(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.ALL)
        was = event()
        calendars.events = [was]
        calendars.elsewhere = [replace(was, event_key=f"{OTHER_ACCOUNT}:mine")]
        await MeetingCalendarService(db).skip(world.ctx, f"{OTHER_ACCOUNT}:mine")
        await db.commit()
        moved = event(starts_in=timedelta(hours=6))
        calendars.events = [moved]
        calendars.elsewhere = [replace(moved, event_key=f"{OTHER_ACCOUNT}:mine")]

        await sweep(db)

        [(key, join)] = (await joins(db)).items()
        assert (key, join.status, join.starts_at) == ("mine", "skipped", moved.starts_at)

    async def test_a_member_without_settings_lists_none(self, db, world, calendars):
        listed = await MeetingCalendarService(db).upcoming(world.ctx)

        assert (listed.items, listed.settings) == ([], None)


class TestSettings:
    async def test_settings_are_made_once_with_auto_join_off(self, db, world):
        service = MeetingCalendarService(db)

        first = await service.settings(world.ctx)
        again = await service.settings(world.ctx)

        assert first.id == again.id and first.auto_join == AutoJoin.OFF

    async def test_a_rule_names_its_agent_and_series_once_and_is_reread(self, db, world):
        agent = await published_agent(db, world.ctx)
        service = MeetingCalendarService(db)
        row = await service.settings(world.ctx)
        row.synced_at = datetime.now(UTC)

        updated = await service.update_settings(
            world.ctx,
            CalendarSettingsWrite(
                auto_join=AutoJoin.SELECTED, agent_id=agent.id, series_keys=["a:s", "a:s", "a:t"]
            ),
        )

        assert (updated.auto_join, updated.agent_id) == (AutoJoin.SELECTED, agent.id)
        assert updated.series_keys == ["a:s", "a:t"]
        assert updated.synced_at is None

    async def test_a_rule_saved_without_its_series_keeps_them(self, db, world):
        service = MeetingCalendarService(db)
        await service.update_settings(
            world.ctx, CalendarSettingsWrite(auto_join=AutoJoin.SELECTED, series_keys=["a:s"])
        )

        updated = await service.update_settings(
            world.ctx, CalendarSettingsWrite(auto_join=AutoJoin.SELECTED)
        )

        assert updated.series_keys == ["a:s"]

    async def test_series_are_followed_one_at_a_time_and_both_stay(self, db, world, calendars):
        calendars.events = [event("a", series="weekly")]
        await rule(db, world, AutoJoin.SELECTED)
        service = MeetingCalendarService(db)

        weekly = f"{ACCOUNT}:weekly"
        await service.follow_series(world.ctx, SeriesFollow(series_key=weekly, follow=True))
        await service.follow_series(world.ctx, SeriesFollow(series_key="a:other", follow=True))
        await service.follow_series(world.ctx, SeriesFollow(series_key="a:other", follow=True))
        await db.commit()
        await sweep(db)
        followed = await service.follow_series(
            world.ctx, SeriesFollow(series_key=weekly, follow=False)
        )

        assert followed.series_keys == ["a:other"]
        # The series dropped loses the bot the rule scheduled for it at once.
        assert (await joins(db))["a"].status == "cancelled"

    async def test_an_agent_the_member_may_not_run_is_refused(self, db, world):
        other_world_agent = uuid.uuid4()

        with pytest.raises(NotFoundError):
            await MeetingCalendarService(db).update_settings(
                world.ctx, CalendarSettingsWrite(auto_join=AutoJoin.ALL, agent_id=other_world_agent)
            )


class TestSendAndSkip:
    async def test_a_call_not_on_the_calendar_is_not_found(self, db, world, calendars):
        with pytest.raises(NotFoundError):
            await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:nope")

    async def test_sending_a_coming_call_schedules_it_and_sending_again_is_the_same(
        self, db, world, calendars
    ):
        calendars.events = [event()]
        service = MeetingCalendarService(db)

        first = await service.send(world.ctx, f"{ACCOUNT}:evt1")
        again = await service.send(world.ctx, f"{ACCOUNT}:evt1")

        assert first.id == again.id
        assert (first.status, first.source, first.meeting_id) == ("scheduled", "manual", None)
        assert first.attendees[0] == {"email": "p0@example.com", "name": "p0"}

    async def test_a_call_under_way_gets_its_bot_at_once(self, db, world, calendars):
        calendars.events = [event(starts_in=timedelta(minutes=-5), series="weekly")]

        join = await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")

        assert join.status == "sent" and join.meeting_id is not None
        # An occurrence of a recurring event is in its series from the first meeting.
        meeting = await db.get(Meeting, join.meeting_id)
        assert meeting is not None and meeting.series_id is not None
        series = await db.get(MeetingSeries, meeting.series_id)
        assert series is not None and series.key == f"calendar:{ACCOUNT}:weekly"

    async def test_a_skipped_call_can_be_sent_after_all(self, db, world, calendars):
        calendars.events = [event()]
        service = MeetingCalendarService(db)

        skipped = await service.skip(world.ctx, f"{ACCOUNT}:evt1")
        assert skipped.status == "skipped"
        sent = await service.send(world.ctx, f"{ACCOUNT}:evt1")

        assert (sent.id, sent.status, sent.source) == (skipped.id, "scheduled", "manual")

    async def test_a_sent_bot_cannot_be_skipped_nor_resent(self, db, world, calendars):
        calendars.events = [event(starts_in=timedelta(minutes=-5))]
        service = MeetingCalendarService(db)
        join = await service.send(world.ctx, f"{ACCOUNT}:evt1")

        assert (await service.send(world.ctx, f"{ACCOUNT}:evt1")).meeting_id == join.meeting_id
        with pytest.raises(ConflictError) as refused:
            await service.skip(world.ctx, f"{ACCOUNT}:evt1")
        assert refused.value.details == {"meeting_id": str(join.meeting_id)}

    async def test_a_skip_reads_the_join_as_the_sweep_left_it(self, db, world, calendars):
        calendars.events = [event()]
        service = MeetingCalendarService(db)
        join = await service.skip(world.ctx, f"{ACCOUNT}:evt1")
        # The sweep sent the bot in its own transaction; this session still holds the old row.
        await db.execute(
            update(MeetingCalendarJoin)
            .where(MeetingCalendarJoin.id == join.id)
            .values(status="sent")
            .execution_options(synchronize_session=False)
        )

        with pytest.raises(ConflictError):
            await service.skip(world.ctx, f"{ACCOUNT}:evt1")

    async def test_a_skipped_call_sent_after_all_goes_to_its_time_and_link_as_they_are_now(
        self, db, world, calendars
    ):
        calendars.events = [event()]
        service = MeetingCalendarService(db)
        await service.skip(world.ctx, f"{ACCOUNT}:evt1")
        moved = event(starts_in=timedelta(hours=3), url="https://meet.google.com/xyz-abcd-efg")
        calendars.events = [moved]

        sent = await service.send(world.ctx, f"{ACCOUNT}:evt1")

        assert (sent.status, sent.url, sent.starts_at) == ("scheduled", moved.url, moved.starts_at)

    @pytest.mark.parametrize("starts_in", [timedelta(seconds=30), timedelta(hours=2)])
    async def test_a_call_its_organizer_cancelled_gets_no_bot_by_hand(
        self, db, world, calendars, starts_in
    ):
        calendars.events = [event(starts_in=starts_in, cancelled=True)]

        with pytest.raises(ConflictError):
            await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")

        assert await joins(db) == {}

    async def test_a_call_the_member_declined_still_gets_the_bot_they_send(
        self, db, world, calendars
    ):
        calendars.events = [event(declined=True)]
        await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")
        await db.commit()

        await sweep(db)

        assert (await joins(db))["evt1"].status == "scheduled"

    async def test_a_calendar_that_cannot_be_read_says_to_try_again(self, db, world, calendars):
        calendars.complete = set()

        with pytest.raises(ConflictError):
            await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")

    async def test_a_join_made_meanwhile_is_taken_as_it_is(self, db, world, calendars):
        occurrence = event()
        values = {
            "organization_id": world.ctx.organization_id,
            "user_id": world.ctx.user_id,
            "event_key": occurrence.event_key,
            "series_key": None,
            "title": occurrence.title,
            "platform": occurrence.platform,
            "url": occurrence.url,
            "starts_at": occurrence.starts_at,
            "ends_at": occurrence.ends_at,
            "attendees": [],
            "source": "manual",
        }
        first = await meeting_repo.claim_calendar_join(
            db, **values, status=CalendarJoinStatus.SKIPPED
        )

        second = await meeting_repo.claim_calendar_join(
            db, **values, status=CalendarJoinStatus.SCHEDULED
        )

        assert (second.id, second.status) == (first.id, "skipped")

    async def test_a_bot_sent_at_the_same_moment_is_the_one_kept(
        self, db, world, calendars, monkeypatch
    ):
        calendars.events = [event()]
        sent = await add_join(db, world, event(), source="manual", status="sent")
        service = MeetingCalendarService(db)

        async def unseen(ctx, event_key):
            # The other send held the lock when this one looked, so it saw no join.
            return None

        monkeypatch.setattr(service, "_locked", unseen)

        join = await service.send(world.ctx, f"{ACCOUNT}:evt1")

        assert (join.id, join.status) == (sent.id, "sent")

    async def test_one_members_occurrence_is_not_anothers(self, db, world, calendars):
        calendars.events = [event()]
        mine = await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")
        other = await second_member(db, world.ctx)

        theirs = await MeetingCalendarService(db).skip(other, f"{ACCOUNT}:evt1")

        assert theirs.id != mine.id and mine.status == "scheduled"


class TestTheSweep:
    async def test_a_rule_schedules_the_calls_it_wants_once(self, db, world, calendars):
        calendars.events = [
            event("one", people=2),
            event("team"),
            # The same call on a second calendar is one bot.
            event("team-again"),
        ]
        await rule(db, world, AutoJoin.NOT_ONE_ON_ONE)

        assert await sweep(db) == 0
        await sweep(db)

        found = await joins(db)
        assert list(found) == ["team"]
        assert (found["team"].source, found["team"].status) == ("rule", "scheduled")
        start, end = calendars.windows[-1]
        assert end - start == calendar.SYNC_AHEAD

    async def test_members_without_a_rule_or_a_bot_due_are_not_read(self, db, world, calendars):
        await MeetingCalendarService(db).settings(world.ctx)
        await db.commit()

        await sweep(db)

        assert calendars.windows == []

    async def test_a_member_read_lately_waits_for_the_next_turn(self, db, world, calendars):
        await rule(db, world, AutoJoin.ALL)
        row = await meeting_repo.calendar_settings(
            db, organization_id=world.ctx.organization_id, user_id=world.ctx.user_id
        )
        assert row is not None
        row.synced_at = datetime.now(UTC)
        await db.commit()

        await sync_calendars(sessions=sessions(db))

        assert calendars.windows == []

    async def test_a_moved_call_moves_its_bot(self, db, world, calendars):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)

        calendars.events = [event(starts_in=timedelta(hours=5), minutes=60)]
        await sweep(db)

        join = (await joins(db))["evt1"]
        assert join.status == "scheduled"
        assert join.ends_at - join.starts_at == timedelta(minutes=60)
        assert join.starts_at > datetime.now(UTC) + timedelta(hours=4)

    async def test_the_sync_holds_the_joins_it_writes_so_a_skip_meanwhile_waits(
        self, db, world, calendars, monkeypatch
    ):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        read = meeting_repo.calendar_joins
        refused: list[bool] = []

        async def held(session, **kwargs):
            found = await read(session, **kwargs)
            if kwargs.get("locked") and found:
                # The member's own skip takes the row's lock: it cannot while the sync holds it.
                async with sessions(db)() as other:
                    try:
                        await other.execute(
                            select(MeetingCalendarJoin)
                            .where(MeetingCalendarJoin.id == found[0].id)
                            .with_for_update(nowait=True)
                        )
                    except DBAPIError:
                        refused.append(True)
            return found

        monkeypatch.setattr(meeting_repo, "calendar_joins", held)

        await sweep(db)

        assert refused and all(refused)

    async def test_a_call_moved_from_a_time_already_past_reuses_its_join(
        self, db, world, calendars
    ):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        past = datetime.now(UTC) - timedelta(hours=3)
        await db.execute(
            update(MeetingCalendarJoin).values(
                status="cancelled", starts_at=past, ends_at=past + timedelta(minutes=30)
            )
        )
        await db.commit()

        await sweep(db)

        [(key, join)] = (await joins(db)).items()
        assert (key, join.status, join.error) == ("evt1", "scheduled", None)
        assert join.starts_at > datetime.now(UTC)

    async def test_a_bot_sent_from_one_of_two_calendars_holding_the_call_stays(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.OFF)
        shown = event()
        await meeting_repo.add_calendar_join(
            db,
            organization_id=world.ctx.organization_id,
            user_id=world.ctx.user_id,
            event_key=f"{OTHER_ACCOUNT}:mine",
            series_key=None,
            title=shown.title,
            platform=shown.platform,
            url=shown.url,
            starts_at=shown.starts_at,
            ends_at=shown.ends_at,
            attendees=shown.attendees,
            source="manual",
            status=CalendarJoinStatus.SCHEDULED,
        )
        await db.commit()
        calendars.events = [shown]
        calendars.elsewhere = [replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")]
        calendars.complete = {str(ACCOUNT), str(OTHER_ACCOUNT)}

        await sweep(db)

        assert (await joins(db))["mine"].status == "scheduled"

    async def test_a_bot_sent_from_the_calendar_not_shown_follows_its_call_when_moved(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.OFF)
        was = event()
        await meeting_repo.add_calendar_join(
            db,
            organization_id=world.ctx.organization_id,
            user_id=world.ctx.user_id,
            event_key=f"{OTHER_ACCOUNT}:mine",
            series_key=None,
            title=was.title,
            platform=was.platform,
            url=was.url,
            starts_at=was.starts_at,
            ends_at=was.ends_at,
            attendees=was.attendees,
            source="manual",
            status=CalendarJoinStatus.SCHEDULED,
        )
        await db.commit()
        moved = event(starts_in=timedelta(hours=6))
        calendars.events = [moved]
        calendars.elsewhere = [replace(moved, event_key=f"{OTHER_ACCOUNT}:mine")]

        await sweep(db)

        join = (await joins(db))["mine"]
        assert (join.status, join.starts_at) == ("scheduled", moved.starts_at)
        assert "evt1" not in await joins(db)

    async def test_a_declined_call_is_cancelled_and_comes_back_when_accepted(
        self, db, world, calendars
    ):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)

        calendars.events = [event(declined=True)]
        await sweep(db)
        cancelled = (await joins(db))["evt1"]
        assert (cancelled.status, cancelled.error) == ("cancelled", calendar.DECLINED_ERROR)

        calendars.events = [event()]
        await sweep(db)
        assert (await joins(db))["evt1"].status == "scheduled"

    async def test_a_call_that_became_one_on_one_loses_the_rules_bot(self, db, world, calendars):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.NOT_ONE_ON_ONE)
        await sweep(db)

        calendars.events = [event(people=2)]
        await sweep(db)

        cancelled = (await joins(db))["evt1"]
        assert (cancelled.status, cancelled.error) == ("cancelled", calendar.RULE_OFF_ERROR)

    async def test_a_call_its_organizer_cancelled_loses_the_rules_bot(self, db, world, calendars):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)

        calendars.events = [event(cancelled=True)]
        await sweep(db)

        cancelled = (await joins(db))["evt1"]
        assert (cancelled.status, cancelled.error) == ("cancelled", calendar.CANCELLED_ERROR)

    async def test_a_call_gone_from_a_calendar_read_in_full_is_cancelled(
        self, db, world, calendars
    ):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)

        calendars.events = []
        await sweep(db)

        join = (await joins(db))["evt1"]
        assert (join.status, join.error) == ("cancelled", "It is no longer on the calendar")

    async def test_a_call_sent_by_hand_and_moved_past_the_days_read_follows_its_time(
        self, db, world, calendars
    ):
        calendars.events = [event(starts_in=timedelta(hours=20))]
        await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")
        await db.commit()
        moved = event(starts_in=timedelta(days=4))
        calendars.events = [moved]

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert (join.status, join.starts_at) == ("scheduled", moved.starts_at)
        await sweep(db)
        assert (await joins(db))["evt1"].status == "scheduled"

    async def test_a_call_sent_by_hand_then_cancelled_later_on_is_called_off(
        self, db, world, calendars
    ):
        calendars.events = [event(starts_in=timedelta(hours=20))]
        await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:evt1")
        await db.commit()
        calendars.events = [event(starts_in=timedelta(days=4), cancelled=True)]

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert (join.status, join.error) == ("cancelled", calendar.CANCELLED_ERROR)

    async def test_a_calendar_that_failed_cancels_nothing(self, db, world, calendars):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)

        calendars.events, calendars.complete = [], set()
        calendars.errors = ["work: Google said 500"]
        await sweep(db)

        assert (await joins(db))["evt1"].status == "scheduled"
        row = await meeting_repo.calendar_settings(
            db, organization_id=world.ctx.organization_id, user_id=world.ctx.user_id
        )
        assert row is not None and row.sync_error == "work: Google said 500"

    async def test_a_member_whose_accounts_cannot_be_listed_keeps_the_reason(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.ALL)
        calendars.failure = ConflictError(message="Integration access requires membership")

        await sweep(db)

        row = await meeting_repo.calendar_settings(
            db, organization_id=world.ctx.organization_id, user_id=world.ctx.user_id
        )
        assert row is not None
        assert row.sync_error == "Integration access requires membership"
        assert row.synced_at is not None

    async def test_turning_the_rule_off_cancels_its_bots_but_not_the_ones_sent_by_hand(
        self, db, world, calendars
    ):
        calendars.events = [event("auto"), event("mine")]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:mine")
        await db.commit()

        await rule(db, world, AutoJoin.OFF)
        await sweep(db)

        found = await joins(db)
        assert (found["auto"].status, found["auto"].error) == (
            "cancelled",
            "The calendar rule no longer sends a bot to it",
        )
        assert found["mine"].status == "scheduled"

    async def test_turning_the_rule_off_calls_off_its_bots_before_any_sync(
        self, db, world, calendars
    ):
        calendars.events = [event("auto"), event("mine")]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:mine")
        await db.commit()

        await rule(db, world, AutoJoin.OFF)

        found = await joins(db)
        assert (found["auto"].status, found["mine"].status) == ("cancelled", "scheduled")
        # The calendar failing at the next sync brings nothing back.
        calendars.failure = AppException(message="Calendar down")
        await sweep(db)
        assert (await joins(db))["auto"].status == "cancelled"

    async def test_a_series_taken_off_a_selected_rule_loses_its_bot_at_once(
        self, db, world, calendars
    ):
        calendars.events = [event("a", series="weekly"), event("b", series="other")]
        await rule(db, world, AutoJoin.SELECTED, series_keys=[f"{ACCOUNT}:weekly"])
        await sweep(db)

        await rule(db, world, AutoJoin.SELECTED, series_keys=[f"{ACCOUNT}:other"])

        assert (await joins(db))["a"].status == "cancelled"

    async def test_two_copies_of_a_call_holding_the_rules_bots_keep_one(self, db, world, calendars):
        await rule(db, world, AutoJoin.ALL)
        shown = event()
        mine = replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")
        calendars.events = [shown]
        calendars.elsewhere = [mine]
        await add_join(db, world, shown, source="rule", status="scheduled")
        await add_join(db, world, mine, source="rule", status="scheduled")

        await sweep(db)

        found = await joins(db)
        assert sorted(join.status for join in found.values()) == ["cancelled", "scheduled"]
        [cancelled] = [join for join in found.values() if join.status == "cancelled"]
        assert cancelled.error == calendar.ANOTHER_COPY_ERROR

    async def test_a_call_skipped_on_one_copy_calls_off_the_rules_bot_on_the_other(
        self, db, world, calendars
    ):
        await rule(db, world, AutoJoin.ALL)
        shown = event()
        mine = replace(shown, event_key=f"{OTHER_ACCOUNT}:mine")
        calendars.events = [shown]
        calendars.elsewhere = [mine]
        await add_join(db, world, shown, source="rule", status="cancelled")
        await add_join(db, world, mine, source="manual", status="skipped")

        await sweep(db)

        found = await joins(db)
        assert (found["evt1"].status, found["mine"].status) == ("cancelled", "skipped")

    async def test_a_skipped_call_stays_skipped_whatever_the_rule(self, db, world, calendars):
        calendars.events = [event()]
        await MeetingCalendarService(db).skip(world.ctx, f"{ACCOUNT}:evt1")
        await rule(db, world, AutoJoin.ALL)

        await sweep(db)

        assert (await joins(db))["evt1"].status == "skipped"

    async def test_a_selected_rule_sends_only_its_series(self, db, world, calendars):
        calendars.events = [event("a", series="weekly"), event("b", series="other")]
        await rule(db, world, AutoJoin.SELECTED, series_keys=[f"{ACCOUNT}:weekly"])

        await sweep(db)

        assert list(await joins(db)) == ["a"]

    async def test_a_call_starting_now_gets_its_bot_with_the_invitees_known(
        self, db, world, calendars
    ):
        user = await db.get(User, world.ctx.user_id)
        assert user is not None
        calendars.events = [
            event(
                starts_in=timedelta(seconds=30),
                emails=[user.email.upper(), "guest@example.com", "guest@example.com"],
            )
        ]
        await rule(db, world, AutoJoin.ALL)

        assert await sweep(db) == 1

        join = (await joins(db))["evt1"]
        assert join.status == "sent" and join.meeting_id is not None
        meeting = await db.get(Meeting, join.meeting_id, populate_existing=True)
        assert meeting is not None
        assert (meeting.title, meeting.guest_name, meeting.agent_id) == (
            "Call evt1",
            "AgenticOS",
            None,
        )
        people = (
            await db.scalars(
                select(MeetingParticipant).where(MeetingParticipant.meeting_id == meeting.id)
            )
        ).all()
        assert sorted((p.email, p.user_id, p.source) for p in people) == sorted(
            [
                (user.email.lower(), user.id, "calendar"),
                ("guest@example.com", None, "calendar"),
            ]
        )
        # Sent once: the next pass finds nothing due.
        assert await sweep(db) == 0

    async def test_the_bot_comes_from_the_rules_agent_with_its_configuration(
        self, db, world, calendars
    ):
        agent = await published_agent(
            db, world.ctx, config={"guest_name": "Deal notes", "record_audio": False}
        )
        calendars.events = [event(starts_in=timedelta(seconds=30), minutes=60)]
        await rule(db, world, AutoJoin.ALL, agent_id=agent.id)

        await sweep(db)

        meeting = await db.get(Meeting, (await joins(db))["evt1"].meeting_id)
        assert meeting is not None
        assert (meeting.agent_id, meeting.guest_name, meeting.records_audio) == (
            agent.id,
            "Deal notes",
            False,
        )
        # The calendar hour, the overrun and a minute's rounding at most.
        assert 75 * 60 <= meeting.max_seconds <= 76 * 60

    async def test_the_default_bot_rechecks_run_permission_when_due(self, db, world, calendars):
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL)
        await db.execute(
            update(OrganizationMember)
            .where(
                OrganizationMember.organization_id == world.ctx.organization_id,
                OrganizationMember.user_id == world.ctx.user_id,
            )
            .values(role="viewer")
        )
        await db.commit()

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert (join.status, join.meeting_id) == ("failed", None)
        assert join.error == "Sending a meeting bot requires permission to run agents"
        assert (await db.scalars(select(Meeting))).all() == []

    async def test_an_agent_the_member_may_no_longer_run_sends_no_bot(self, db, world, calendars):
        agent = await published_agent(db, world.ctx, config={"guest_name": "Deal notes"})
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL, agent_id=agent.id)
        # Made private to a colleague after the rule was saved.
        colleague = await second_member(db, world.ctx)
        agent.visibility = "private"
        agent.owner_user_id = colleague.user_id
        await db.commit()

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert (join.status, join.meeting_id) == ("failed", None)
        assert join.error == "The agent your calendar rule names is no longer one you may run"
        assert (await db.scalars(select(Meeting))).all() == []

    async def test_an_agent_without_the_meeting_capability_sends_a_default_bot(
        self, db, world, calendars
    ):
        agent = await published_agent(db, world.ctx)
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL, agent_id=agent.id)

        await sweep(db)

        meeting = await db.get(Meeting, (await joins(db))["evt1"].meeting_id)
        assert meeting is not None and meeting.guest_name == "Sales notes"

    async def test_an_invalid_stored_configuration_fails_the_bot_with_the_reason(
        self, db, world, calendars
    ):
        agent = await published_agent(db, world.ctx, config={"max_duration_minutes": -1})
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL, agent_id=agent.id)

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert (join.status, join.meeting_id) == ("failed", None)
        assert join.error is not None and "publish it again" in join.error

    async def test_a_rule_cannot_name_an_agent_never_published(self, db, world):
        agent = await test_meetings.an_agent(db, world.ctx)
        agent.visibility = "org"
        await db.commit()

        with pytest.raises(BadRequestError, match="Publish"):
            await rule(db, world, AutoJoin.ALL, agent_id=agent.id)

    async def test_a_full_organization_keeps_the_bot_waiting_while_the_call_lasts(
        self, db, world, calendars, monkeypatch
    ):
        monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE_PER_ORG", 0)
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL)

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert join.status == "scheduled"
        assert join.error == "This organization already has as many meeting bots in calls as it may"

    async def test_a_bot_that_cannot_be_sent_fails_with_the_reason(
        self, db, world, calendars, monkeypatch
    ):
        monkeypatch.setattr(settings, "BROWSER_SANDBOX_ENABLED", False)
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL)

        await sweep(db)

        join = (await joins(db))["evt1"]
        assert join.status == "failed" and join.error is not None
        assert "sandbox browser" in join.error

    async def test_a_failing_member_or_bot_is_logged_and_the_rest_carry_on(
        self, db, world, calendars, monkeypatch, caplog
    ):
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        # Sent by hand: a rule's bot waits while its member's sync is failing.
        found = (await joins(db))["evt1"]
        found.status, found.source = "scheduled", "manual"
        await db.commit()

        async def broken(*args, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(calendar, "_sync_member", broken)
        monkeypatch.setattr(calendar, "start_join", broken)

        assert await sweep(db) == 0
        assert {record.message for record in caplog.records} >= {
            "meeting_calendar_sync_failed",
            "meeting_calendar_join_failed",
        }

    async def test_a_due_bot_is_sent_whatever_the_calendars_reads_are_doing(
        self, db, world, calendars, monkeypatch
    ):
        calendars.events = [event(starts_in=timedelta(minutes=30))]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        await db.execute(
            update(MeetingCalendarJoin).values(starts_at=datetime.now(UTC) + timedelta(seconds=20))
        )
        await db.commit()

        async def hangs(*args, **kwargs):
            raise AssertionError("the sending sweep reads no calendar")

        monkeypatch.setattr(calendar, "_sync_member", hangs)

        assert await send_due_bots(sessions=sessions(db)) == 1
        assert (await joins(db))["evt1"].status == "sent"

    async def test_calendars_are_read_a_few_at_a_time(self, db, world, calendars, monkeypatch):
        members = [world.ctx, await second_member(db, world.ctx)]
        for ctx in members:
            await rule(db, World(ctx, world.connection), AutoJoin.ALL)
        monkeypatch.setattr(calendar, "SYNC_CONCURRENCY", 1)
        running = 0
        most = 0

        async def counted(db_, **kwargs):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await anyio.sleep(0.01)
            running -= 1

        monkeypatch.setattr(calendar, "_sync_member", counted)
        for row in (await db.scalars(select(MeetingCalendarSettings))).all():
            row.synced_at = None
        await db.commit()

        assert await sync_calendars(sessions=sessions(db)) == 2
        assert most == 1

    async def test_a_join_settled_since_it_was_listed_is_left_alone(
        self, db, world, calendars, monkeypatch
    ):
        calendars.events = [event(starts_in=timedelta(seconds=30))]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        sent = (await joins(db))["evt1"]

        async def stale(db, *, starting_by):
            return [sent]

        monkeypatch.setattr(meeting_repo, "due_calendar_joins", stale)

        assert await sweep(db) == 0

    async def test_a_call_moved_later_since_it_was_listed_waits_for_its_time(
        self, db, world, calendars, monkeypatch
    ):
        calendars.events = [event()]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        listed = (await joins(db))["evt1"]

        async def stale(db, *, starting_by):
            return [listed]

        monkeypatch.setattr(meeting_repo, "due_calendar_joins", stale)

        assert await sweep(db) == 0
        assert (await joins(db))["evt1"].status == "scheduled"

    async def test_a_rules_bot_is_sent_only_while_the_rule_sends_it_and_was_synced(
        self, db, world, calendars
    ):
        calendars.events = [event("auto", series="weekly"), event("mine")]
        await rule(db, world, AutoJoin.ALL)
        await sweep(db)
        await MeetingCalendarService(db).send(world.ctx, f"{ACCOUNT}:mine")
        found = await joins(db)
        settings_row = await meeting_repo.calendar_settings(
            db, organization_id=world.ctx.organization_id, user_id=world.ctx.user_id
        )
        assert settings_row is not None
        now = datetime.now(UTC) + timedelta(hours=2)

        settings_row.synced_at = None
        assert not await calendar._still_due(db, found["auto"], now=now)
        assert found["auto"].status == "scheduled"
        assert await calendar._still_due(db, found["mine"], now=now)

        settings_row.auto_join = AutoJoin.SELECTED.value
        settings_row.series_keys = []
        assert not await calendar._still_due(db, found["auto"], now=now)
        assert (found["auto"].status, found["auto"].error) == ("cancelled", calendar.RULE_OFF_ERROR)

    async def test_a_member_whose_settings_went_meanwhile_is_skipped(self, db, world):
        await calendar._sync_member(
            db,
            organization_id=world.ctx.organization_id,
            user_id=uuid.uuid4(),
            now=datetime.now(UTC),
        )


class TestStartingOneJoin:
    async def join_row(self, db, world, **overrides) -> MeetingCalendarJoin:
        values = {
            "organization_id": world.ctx.organization_id,
            "user_id": world.ctx.user_id,
            "event_key": f"{ACCOUNT}:x",
            "series_key": None,
            "title": "X",
            "platform": "google_meet",
            "url": MEET,
            "starts_at": datetime.now(UTC) - timedelta(minutes=40),
            "ends_at": datetime.now(UTC) - timedelta(minutes=10),
            "attendees": [],
            "source": "manual",
            "status": CalendarJoinStatus.SCHEDULED,
            **overrides,
        }
        return await meeting_repo.add_calendar_join(db, **values)

    async def test_a_call_that_ended_fails(self, db, world):
        join = await self.join_row(db, world)

        await start_join(db, join, now=datetime.now(UTC))

        assert (join.status, join.error) == (
            "failed",
            "The call ended before the bot could be sent",
        )

    async def test_a_former_member_gets_no_bot(self, db, world):
        join = await self.join_row(db, world, ends_at=datetime.now(UTC) + timedelta(minutes=20))
        member = await db.scalar(
            select(OrganizationMember).where(OrganizationMember.user_id == world.ctx.user_id)
        )
        assert member is not None
        await db.delete(member)
        await db.flush()

        await start_join(db, join, now=datetime.now(UTC))

        assert (join.status, join.error) == (
            "cancelled",
            "Its member is no longer in the organization",
        )

    async def test_an_invitee_already_in_the_meeting_is_not_added_again(self, db, world):
        join = await self.join_row(
            db,
            world,
            ends_at=datetime.now(UTC) + timedelta(minutes=20),
            attendees=[
                {"email": "ann@example.com", "name": "Ann"},
                {"email": "bob@example.com", "name": "Bob"},
            ],
        )
        existing = await test_meetings.join(db, world.ctx)
        await meeting_repo.add_invitees(db, existing.id, [("Ann", "ann@example.com", None)])

        await start_join(db, join, now=datetime.now(UTC))

        people = await meeting_repo.list_participants(db, existing.id)
        assert sorted(person.email for person in people if person.email) == [
            "ann@example.com",
            "bob@example.com",
        ]

    async def test_a_meeting_already_titled_keeps_its_title(self, db, world):
        join = await self.join_row(db, world, ends_at=datetime.now(UTC) + timedelta(minutes=20))
        existing = await test_meetings.join(db, world.ctx)
        existing.title = "Named by hand"
        await db.flush()

        await start_join(db, join, now=datetime.now(UTC))

        assert join.meeting_id == existing.id and existing.title == "Named by hand"
