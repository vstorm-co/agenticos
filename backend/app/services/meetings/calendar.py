"""A member's calendar: the calls coming up, and the bots due for them (#2093).

The calendars are the member's own connected Google and Outlook accounts, read
with their consent like any integration tool, never an organization account.
A call is an event with a Google Meet or Teams link, in its conference data, its
location or its description.

A bot goes to an occurrence because the member sent one (`manual`) or because
their rule wants it (`rule`): every call, every call but a one-on-one, or the
series they picked. Each is a `meeting_calendar_joins` row. The `meeting-calendars`
sweep rereads the calendars of members with a rule or a bot due every few
minutes and keeps those rows in step: a moved call moves its row, a cancelled or
declined one cancels it, and one that comes back is scheduled again. A member's
"no bot" for an occurrence (`skipped`) is never overridden by their rule. The
`meeting-calendar-bots` sweep, apart from it so slow calendars never hold a bot
back, sends each bot due through `MeetingService.join` when its call starts, as
the member, with the agent their rule names or the organization's AgenticOS agent.
"""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from math import ceil
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID, uuid5

import anyio
from pydantic import JsonValue, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, ConflictError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent
from app.db.models.mcp_connection import McpConnection
from app.db.models.meeting import (
    AutoJoin,
    CalendarJoinStatus,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
)
from app.db.session import get_worker_db_context
from app.repositories import meeting_repo
from app.schemas.meeting import (
    CalendarJoinRead,
    CalendarSettingsRead,
    CalendarSettingsWrite,
    SeriesFollow,
    UpcomingMeetingList,
    UpcomingMeetingRead,
)
from app.services.access import member_context
from app.services.integrations import client
from app.services.integrations.catalog import PRODUCTS, Operation
from app.services.integrations.service import AccountSelection, IntegrationService
from app.services.meetings.service import (
    MeetingService,
    agent_meeting_config,
    default_meeting_agent,
    meeting_link,
    member_of,
    require_published,
)
from app.services.meetings.transcripts import SessionFactory

logger = logging.getLogger(__name__)

UPCOMING_DAYS = 7
# How far ahead the sweep keeps bots in step with the calendar.
SYNC_AHEAD = timedelta(days=2)
# How far ahead a call sent by hand is looked for once it moved out of `SYNC_AHEAD`.
MANUAL_AHEAD = timedelta(days=UPCOMING_DAYS)
SYNC_EVERY = timedelta(minutes=5)
SYNC_BATCH = 50
# How many members' calendars one sweep reads at once.
SYNC_CONCURRENCY = 5
# A bot is sent this long before its call starts, so it is in the lobby on time.
LEAD = timedelta(minutes=1)
# How long past its calendar end a bot may stay, for a call that runs over.
OVERRUN = timedelta(minutes=15)
# Events read from one calendar in one pass; a busier calendar is read only that far.
MAX_EVENTS = 250
# A calendar is read a page at a time up to this many pages, and for at most this long;
# one with more left is read only in part, which the sync and the console say.
MAX_PAGES = 8
READ_SECONDS = 30
MANUAL = "manual"
RULE = "rule"
_NAMESPACE = UUID("7f0f8a52-3c55-4f8e-9a51-5b0b8f5e2d61")
_URL = re.compile(r"https://[^\s<>\"'()\[\]]+")


def _scopes(product_id: str) -> tuple[str, ...]:
    return next(op.scopes for op in PRODUCTS[product_id].operations if op.id == "list_events")


# Single occurrences of recurring events, which the catalog's own tools leave folded.
_GOOGLE_EVENTS = Operation(
    "meeting_calendar_events",
    "Read the calls on a calendar",
    "GET",
    "https://www.googleapis.com/calendar/v3/calendars/primary/events",
    _scopes("google_calendar"),
    (),
    ("timeMin", "timeMax", "singleEvents", "maxResults", "pageToken"),
)
_OUTLOOK_VIEW = Operation(
    "meeting_calendar_view",
    "Read the calls on a calendar",
    "GET",
    "https://graph.microsoft.com/v1.0/me/calendarView",
    _scopes("outlook_calendar"),
    (),
    ("startDateTime", "endDateTime", "$top", "$select", "$skiptoken"),
)
_OUTLOOK_FIELDS = (
    "id,seriesMasterId,subject,start,end,isCancelled,responseStatus,"
    "onlineMeeting,location,bodyPreview,attendees,organizer"
)
_PRODUCT_OF = {"google": "google_calendar", "microsoft": "outlook_calendar"}


@dataclass(frozen=True)
class CalendarEvent:
    """One occurrence of a call on a member's calendar."""

    event_key: str
    series_key: str | None
    title: str | None
    platform: str
    url: str
    starts_at: datetime
    ends_at: datetime
    attendees: list[dict[str, str]]
    declined: bool
    """The member declined it: no rule sends a bot, but one they send by hand goes."""
    cancelled: bool = False
    """Its organizer cancelled it: no bot goes, sent by hand or not."""

    @property
    def one_on_one(self) -> bool:
        return len(self.attendees) <= 2


@dataclass
class CalendarRead:
    # One per call: a call on two calendars is shown, and joined, once.
    events: list[CalendarEvent] = field(default_factory=list)
    # Every occurrence read, on each calendar it is on: what is still there, and the
    # time each calendar now gives it, which the join made from that calendar follows.
    occurrences: dict[str, CalendarEvent] = field(default_factory=dict)
    calendars: int = 0
    # The accounts read in full, whose missing events are really gone.
    complete: set[str] = field(default_factory=set)
    # The accounts read only in part: more calls than `MAX_PAGES` or `READ_SECONDS` allow.
    partial: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


def _object(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def _text(value: JsonValue) -> str | None:
    return value if isinstance(value, str) and value else None


def _items(value: JsonValue) -> list[JsonValue]:
    return value if isinstance(value, list) else []


def _moment(value: JsonValue) -> datetime | None:
    """A Google or Graph `dateTime`; an all-day date is no call.

    Graph writes seven fractional digits in UTC without an offset, which
    `fromisoformat` does not take.
    """
    raw = _text(_object(value).get("dateTime"))
    if raw is None:
        return None
    try:
        moment = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", raw))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _call(*texts: str | None) -> tuple[str, str] | None:
    """The first Google Meet or Teams link in these texts."""
    for text in texts:
        for candidate in _URL.findall(text or ""):
            found = meeting_link(candidate.rstrip(".,;"))
            if found is not None:
                return found
    return None


def _attendee(email: str | None, name: str | None) -> dict[str, str] | None:
    if email is None:
        return None
    return {"email": email.lower()[:320], "name": (name or email)[:200]}


def _people(attendees: list[dict[str, str] | None]) -> list[dict[str, str]]:
    """One entry per address, in the calendar's order, however often it lists someone."""
    people: dict[str, dict[str, str]] = {}
    for person in attendees:
        if person is not None:
            people.setdefault(person["email"], person)
    return list(people.values())


def _event(
    account_id: UUID,
    event_id: str | None,
    series_id: str | None,
    title: str | None,
    found: tuple[str, str] | None,
    span: tuple[datetime | None, datetime | None],
    attendees: list[dict[str, str] | None],
    state: tuple[bool, bool],
) -> CalendarEvent | None:
    """The occurrence; `state` is (declined by the member, cancelled by its organizer)."""
    starts_at, ends_at = span
    if event_id is None or found is None or starts_at is None or ends_at is None:
        return None
    key = f"{account_id}:{event_id}"
    if len(key) > 600:
        return None
    series_key = f"{account_id}:{series_id}" if series_id else None
    platform, url = found
    return CalendarEvent(
        event_key=key,
        series_key=series_key if series_key is None or len(series_key) <= 600 else None,
        title=title[:200] if title else None,
        platform=platform,
        url=url,
        starts_at=starts_at,
        ends_at=ends_at,
        attendees=_people(attendees),
        declined=state[0],
        cancelled=state[1],
    )


def google_event(account_id: UUID, item: JsonValue) -> CalendarEvent | None:
    """A Google Calendar event as a call, or `None` when it has no call link or time."""
    event = _object(item)
    entry_points = [
        _text(_object(point).get("uri"))
        for point in _items(_object(event.get("conferenceData")).get("entryPoints"))
        if _object(point).get("entryPointType") == "video"
    ]
    people = [_object(person) for person in _items(event.get("attendees"))]
    return _event(
        account_id,
        _text(event.get("id")),
        _text(event.get("recurringEventId")),
        _text(event.get("summary")),
        _call(
            _text(event.get("hangoutLink")),
            *entry_points,
            _text(event.get("location")),
            _text(event.get("description")),
        ),
        (_moment(event.get("start")), _moment(event.get("end"))),
        [
            _attendee(_text(person.get("email")), _text(person.get("displayName")))
            for person in people
            if not person.get("resource")
        ],
        (
            any(
                person.get("self") is True and person.get("responseStatus") == "declined"
                for person in people
            ),
            event.get("status") == "cancelled",
        ),
    )


def outlook_event(account_id: UUID, item: JsonValue) -> CalendarEvent | None:
    """An Outlook calendar event as a call, or `None` when it has no call link or time."""
    event = _object(item)
    # A booked room or piece of equipment is an attendee, but no one in the call. The
    # organizer may be listed among the attendees, or only beside them.
    people = [
        _object(attendee.get("emailAddress"))
        for person in _items(event.get("attendees"))
        if (attendee := _object(person)).get("type") != "resource"
    ] + [_object(_object(event.get("organizer")).get("emailAddress"))]
    return _event(
        account_id,
        _text(event.get("id")),
        _text(event.get("seriesMasterId")),
        _text(event.get("subject")),
        _call(
            _text(_object(event.get("onlineMeeting")).get("joinUrl")),
            _text(_object(event.get("location")).get("displayName")),
            _text(event.get("bodyPreview")),
        ),
        (_moment(event.get("start")), _moment(event.get("end"))),
        [_attendee(_text(person.get("address")), _text(person.get("name"))) for person in people],
        (
            _object(event.get("responseStatus")).get("response") == "declined",
            event.get("isCancelled") is True,
        ),
    )


async def _read_account(
    account: McpConnection, token: SecretStr, *, start: datetime, end: datetime
) -> tuple[list[CalendarEvent], bool]:
    """The account's events, and whether they are all of them.

    Pages are followed up to `MAX_PAGES`, within `READ_SECONDS`; a calendar with more
    left, or a next page it names in a form this does not follow, is read in part.
    """
    google = account.catalog_key == "google"
    operation = _GOOGLE_EVENTS if google else _OUTLOOK_VIEW
    query = (
        {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "singleEvents": "true",
            "maxResults": str(MAX_EVENTS),
        }
        if google
        else {
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
            "$top": str(MAX_EVENTS),
            "$select": _OUTLOOK_FIELDS,
        }
    )
    events: list[CalendarEvent] = []
    with anyio.move_on_after(READ_SECONDS):
        for _ in range(MAX_PAGES):
            result = await client.execute(operation, token, parameters={}, query=query, body=None)
            if google:
                events += [
                    event
                    for item in _items(result.get("items"))
                    if (event := google_event(account.id, item)) is not None
                ]
                following = _text(result.get("nextPageToken"))
                more = {"pageToken": following} if following else {}
            else:
                events += [
                    event
                    for item in _items(result.get("value"))
                    if (event := outlook_event(account.id, item)) is not None
                ]
                following = _text(result.get("@odata.nextLink"))
                more = _outlook_next(following) if following else {}
            if not following:
                return events, True
            if not more:
                return events, False
            query = {**query, **more}
    return events, False


def _outlook_next(link: str) -> dict[str, str]:
    """The query that reads the page Graph's `@odata.nextLink` names: its skip token, if any."""
    token = dict(parse_qsl(urlsplit(link).query)).get("$skiptoken")
    return {"$skiptoken": token} if token else {}


async def read_calendars(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, start: datetime, end: datetime
) -> CalendarRead:
    """The calls on the member's own connected calendars between `start` and `end`.

    An account that cannot be read is reported in `errors` and skipped, so one
    broken connection never hides the others. A call on two of their calendars
    is listed once.
    """
    from app.services.mcp_connection import McpConnectionService

    connections = McpConnectionService(db)
    integrations = IntegrationService(db)
    read = CalendarRead()
    seen: set[tuple[str, datetime]] = set()
    for provider, product_id in _PRODUCT_OF.items():
        product = PRODUCTS[product_id]
        operation = _GOOGLE_EVENTS if provider == "google" else _OUTLOOK_VIEW
        for account in await integrations.accounts(
            product, AccountSelection(), organization_id=organization_id, person_id=user_id
        ):
            if account.auth_type == "application" or not set(operation.scopes).intersection(
                account.granted_scopes or ()
            ):
                continue
            read.calendars += 1
            token = await connections.integration_access_token(
                account, organization_id=organization_id
            )
            if token is None:
                read.errors.append(f"{account.name}: reconnect it to read its calendar"[:500])
                continue
            try:
                events, whole = await _read_account(account, token, start=start, end=end)
            except AppException as error:
                read.errors.append(f"{account.name}: {error.message}"[:500])
                continue
            # A calendar read only in part cannot say a call missing from it is gone.
            (read.complete if whole else read.partial).add(str(account.id))
            for event in events:
                read.occurrences[event.event_key] = event
                call = _call_of(event.url, event.starts_at)
                if call not in seen:
                    seen.add(call)
                    read.events.append(event)
    read.events.sort(key=lambda event: (event.starts_at, event.event_key))
    return read


_HOLDS_CALL = frozenset(
    {CalendarJoinStatus.SCHEDULED, CalendarJoinStatus.SENT, CalendarJoinStatus.SKIPPED}
)
"""A join in one of these settles its call for the rule, on whichever calendar it is."""

_ACTIVE = frozenset({CalendarJoinStatus.SCHEDULED, CalendarJoinStatus.SENT})
"""A join in one of these has a bot due or on its way."""


def _call_of(url: str, starts_at: datetime) -> tuple[str, datetime]:
    """What makes two calendars' entries one call: its link, less any query, and its start."""
    return url.split("?", 1)[0], starts_at


def rule_wants(settings: MeetingCalendarSettings | None, event: CalendarEvent) -> bool:
    """Whether the member's rule sends a bot to this occurrence."""
    if settings is None or event.declined or event.cancelled:
        return False
    match settings.auto_join:
        case AutoJoin.ALL:
            return True
        case AutoJoin.NOT_ONE_ON_ONE:
            return not event.one_on_one
        case AutoJoin.SELECTED:
            return event.series_key is not None and event.series_key in settings.series_keys
        case _:
            return False


def _rule_still_sends(settings: MeetingCalendarSettings, join: MeetingCalendarJoin) -> bool:
    """Whether the member's rule, as it is now, still sends the bot it scheduled for `join`.

    Judged from what the join records; what only the calendar tells (a call that
    became one on one, or was declined) is left to the next sync.
    """
    match settings.auto_join:
        case AutoJoin.OFF:
            return False
        case AutoJoin.SELECTED:
            return join.series_key is not None and join.series_key in settings.series_keys
        case _:
            return True


RULE_OFF_ERROR = "The calendar rule no longer sends a bot to it"
CANCELLED_ERROR = "Cancelled on the calendar"
DECLINED_ERROR = "Declined on the calendar"
GONE_ERROR = "It is no longer on the calendar"


def _why_off(event: CalendarEvent) -> str:
    if event.cancelled:
        return CANCELLED_ERROR
    return DECLINED_ERROR if event.declined else RULE_OFF_ERROR


ANOTHER_COPY_ERROR = "The call is on another of your calendars, which has its bot or skipped it"


def _keep_in_step(join: MeetingCalendarJoin, event: CalendarEvent) -> None:
    join.series_key = event.series_key
    join.title = event.title
    join.platform = event.platform
    join.url = event.url
    join.starts_at = event.starts_at
    join.ends_at = event.ends_at
    join.attendees = event.attendees


class MeetingCalendarService:
    """What the console does with a member's calendar."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def upcoming(self, ctx: AuthContext, *, days: int = UPCOMING_DAYS) -> UpcomingMeetingList:
        """The calls on the caller's calendars in the coming `days`, with the bot due for each."""
        user_id = member_of(ctx)
        now = datetime.now(UTC)
        read = await read_calendars(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            start=now,
            end=now + timedelta(days=days),
        )
        settings = await meeting_repo.calendar_settings(
            self.db, organization_id=ctx.organization_id, user_id=user_id
        )
        joins = {
            join.event_key: join
            for join in await meeting_repo.calendar_joins(
                self.db,
                organization_id=ctx.organization_id,
                user_id=user_id,
                event_keys=sorted(read.occurrences),
            )
        }
        # A call on two calendars is shown once: through the copy a bot is due for, if
        # any, so its status shows and a skip or a send acts on that bot. A copy with
        # an active bot wins over one skipped or called off.
        due: dict[tuple[str, datetime], CalendarEvent] = {}
        # The joins were read for these occurrences, so each has its event.
        for key in sorted(joins, key=lambda key: joins[key].status in _ACTIVE):
            event = read.occurrences[key]
            due[_call_of(event.url, event.starts_at)] = event
        shown = [due.get(_call_of(event.url, event.starts_at), event) for event in read.events]
        return UpcomingMeetingList(
            items=[
                UpcomingMeetingRead(
                    event_key=event.event_key,
                    series_key=event.series_key,
                    title=event.title,
                    platform=event.platform,
                    url=event.url,
                    starts_at=event.starts_at,
                    ends_at=event.ends_at,
                    attendees=[person["email"] for person in event.attendees],
                    one_on_one=event.one_on_one,
                    declined=event.declined,
                    cancelled=event.cancelled,
                    rule_sends_bot=rule_wants(settings, event),
                    join=CalendarJoinRead.model_validate(joins[event.event_key])
                    if event.event_key in joins
                    else None,
                )
                for event in shown
            ],
            calendars=read.calendars,
            errors=read.errors,
            incomplete=len(read.partial),
            settings=None if settings is None else CalendarSettingsRead.model_validate(settings),
        )

    async def settings(self, ctx: AuthContext) -> MeetingCalendarSettings:
        return await meeting_repo.ensure_calendar_settings(
            self.db, organization_id=ctx.organization_id, user_id=member_of(ctx)
        )

    async def update_settings(
        self, ctx: AuthContext, data: CalendarSettingsWrite
    ) -> MeetingCalendarSettings:
        """Set the caller's rule; their calendars are reread at the sweep's next pass.

        Raises:
            NotFoundError: The agent is not one they may run.
            BadRequestError: It was never published.
        """
        if data.agent_id is not None:
            from app.services.agent_registry import AgentRegistryService

            require_published(
                await AgentRegistryService(self.db).get(ctx, data.agent_id, perm=Perm.AGENTS_RUN)
            )
        settings = await self.settings(ctx)
        settings.auto_join = data.auto_join.value
        settings.agent_id = data.agent_id
        if data.series_keys is not None:
            settings.series_keys = list(dict.fromkeys(data.series_keys))
        settings.synced_at = None
        await self._call_off_unwanted(ctx, settings)
        await self.db.flush()
        return settings

    async def _call_off_unwanted(self, ctx: AuthContext, settings: MeetingCalendarSettings) -> None:
        """Call off the bots the rule scheduled and no longer sends, now rather than at a
        sync that may come too late or fail; one sent by hand stays."""
        for join in await meeting_repo.calendar_joins(
            self.db,
            organization_id=ctx.organization_id,
            user_id=member_of(ctx),
            ending_after=datetime.now(UTC),
        ):
            pending = join.status == CalendarJoinStatus.SCHEDULED and join.source == RULE
            if pending and not _rule_still_sends(settings, join):
                join.status, join.error = CalendarJoinStatus.CANCELLED.value, RULE_OFF_ERROR

    async def follow_series(self, ctx: AuthContext, data: SeriesFollow) -> MeetingCalendarSettings:
        """Add one series to the caller's `selected` rule, or take it off, under the lock
        on their settings: two changes made at once both stay."""
        settings = await self.settings(ctx)
        keys = [key for key in settings.series_keys if key != data.series_key]
        settings.series_keys = [*keys, data.series_key] if data.follow else keys
        settings.synced_at = None
        if not data.follow:
            await self._call_off_unwanted(ctx, settings)
        await self.db.flush()
        return settings

    async def send(self, ctx: AuthContext, event_key: str) -> MeetingCalendarJoin:
        """Send a bot to one occurrence; one already under way is sent at once.

        The occurrence is read from the calendar again first, so a bot skipped or
        called off earlier goes to the call's time and link as they are now.

        Raises:
            NotFoundError: The occurrence is not a call on the caller's calendars.
            ConflictError: Its organizer cancelled it, or the calendar could not be read.
        """
        join = await self._locked(ctx, event_key)
        if join is not None and join.status == CalendarJoinStatus.SENT:
            return join
        event = await self._event(ctx, event_key)
        if event.cancelled:
            raise ConflictError(
                message="The call was cancelled on the calendar",
                details={"event_key": event_key},
            )
        if join is None:
            join = await self._claim(ctx, event, CalendarJoinStatus.SCHEDULED)
            if join.status == CalendarJoinStatus.SENT:
                # A send made at the same moment got the lock first and sent it.
                return join
        _keep_in_step(join, event)
        join.status = CalendarJoinStatus.SCHEDULED.value
        join.source = MANUAL
        join.error = None
        await self.db.flush()
        now = datetime.now(UTC)
        if join.status == CalendarJoinStatus.SCHEDULED and join.starts_at <= now + LEAD:
            await start_join(self.db, join, now=now)
        return join

    async def skip(self, ctx: AuthContext, event_key: str) -> MeetingCalendarJoin:
        """Keep the bot from one occurrence, whatever the caller's rule says.

        Raises:
            NotFoundError: The occurrence is not a call on the caller's calendars.
            ConflictError: Its bot was already sent; it leaves from the meeting.
        """
        join = await self._locked(ctx, event_key)
        if join is None:
            join = await self._claim(
                ctx, await self._event(ctx, event_key), CalendarJoinStatus.SKIPPED
            )
        if join.status == CalendarJoinStatus.SENT:
            raise ConflictError(
                message="The bot is already on its way; make it leave from the meeting",
                details={"meeting_id": str(join.meeting_id)},
            )
        join.status = CalendarJoinStatus.SKIPPED.value
        join.error = None
        await self.db.flush()
        return join

    async def _locked(self, ctx: AuthContext, event_key: str) -> MeetingCalendarJoin | None:
        """The caller's join for the occurrence, locked, so a skip and the sweep sending
        the same bot never both succeed."""
        user_id = member_of(ctx)
        await meeting_repo.ensure_calendar_settings(
            self.db, organization_id=ctx.organization_id, user_id=user_id
        )
        return await meeting_repo.lock_calendar_join_for_event(
            self.db, organization_id=ctx.organization_id, user_id=user_id, event_key=event_key
        )

    async def _event(self, ctx: AuthContext, event_key: str) -> CalendarEvent:
        """The occurrence as the caller's calendars give it now.

        Raises:
            NotFoundError: It is not a call on their calendars in the coming week.
            ConflictError: The calendar it would be on could not be read; try again.
        """
        now = datetime.now(UTC)
        read = await read_calendars(
            self.db,
            organization_id=ctx.organization_id,
            user_id=member_of(ctx),
            start=now,
            end=now + timedelta(days=UPCOMING_DAYS),
        )
        event = read.occurrences.get(event_key)
        if event is not None:
            return event
        if event_key.split(":", 1)[0] not in read.complete:
            raise ConflictError(
                message="Your calendar could not be read just now; try again",
                details={"event_key": event_key, "errors": read.errors},
            )
        raise NotFoundError(
            message="That call is not on your calendars in the coming week",
            details={"event_key": event_key},
        )

    async def _claim(
        self, ctx: AuthContext, event: CalendarEvent, status: CalendarJoinStatus
    ) -> MeetingCalendarJoin:
        """A join for the occurrence, locked: the caller's new one, or one a request made
        at the same moment; the decision taken under the lock is the one kept."""
        return await meeting_repo.claim_calendar_join(
            self.db,
            organization_id=ctx.organization_id,
            user_id=member_of(ctx),
            event_key=event.event_key,
            series_key=event.series_key,
            title=event.title,
            platform=event.platform,
            url=event.url,
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            attendees=event.attendees,
            source=MANUAL,
            status=status,
        )


async def _bot_agent(db: AsyncSession, ctx: AuthContext, join: MeetingCalendarJoin) -> Agent | None:
    """The agent the member's rule names, else the organization's AgenticOS agent.

    A named agent is checked against what the member may run now, as a send from the
    console is: access lost since the rule was saved refuses the bot.

    Raises:
        NotFoundError: The member may no longer run the selected or default agent.
        AuthorizationError: The member cannot send a transcription-only bot.
    """
    settings = await meeting_repo.calendar_settings(
        db, organization_id=join.organization_id, user_id=join.user_id
    )
    if settings is not None and settings.agent_id is not None:
        from app.services.agent_registry import AgentRegistryService

        try:
            agent = await AgentRegistryService(db).get(ctx, settings.agent_id, perm=Perm.AGENTS_RUN)
        except NotFoundError as error:
            raise NotFoundError(
                message="The agent your calendar rule names is no longer one you may run",
                details=error.details,
            ) from error
        require_published(agent)
        return agent
    return await default_meeting_agent(db, ctx)


async def start_join(db: AsyncSession, join: MeetingCalendarJoin, *, now: datetime) -> None:
    """Send the bot for a scheduled occurrence, in the caller's transaction.

    A call that ended first fails the join. One that cannot start because the
    organization or the deployment is at its limit of bots stays scheduled for the
    next pass while the call lasts; any other refusal fails it with the reason.
    """
    if join.ends_at <= now:
        join.status = CalendarJoinStatus.FAILED.value
        join.error = "The call ended before the bot could be sent"
        return
    ctx = await member_context(db, organization_id=join.organization_id, user_id=join.user_id)
    if ctx is None:
        join.status = CalendarJoinStatus.CANCELLED.value
        join.error = "Its member is no longer in the organization"
        return
    try:
        agent = await _bot_agent(db, ctx, join)
        meeting = await MeetingService(db).join(
            ctx,
            url=join.url,
            config=await agent_meeting_config(db, agent),
            request_key=uuid5(_NAMESPACE, str(join.id)),
            agent_id=agent.id if agent is not None else None,
            conversation_id=None,
            run_id=None,
            duration_minutes=ceil(
                (join.ends_at + OVERRUN - max(join.starts_at, now)).total_seconds() / 60
            ),
            calendar_series=join.series_key,
        )
    except ConflictError as error:
        join.error = error.message[:500]
        return
    except AppException as error:
        join.status = CalendarJoinStatus.FAILED.value
        join.error = error.message[:500]
        return
    join.status = CalendarJoinStatus.SENT.value
    join.meeting_id = meeting.id
    join.error = None
    if meeting.title is None:
        meeting.title = join.title
    known = {
        participant.email
        for participant in await meeting_repo.list_participants(db, meeting.id)
        if participant.email
    }
    # Read and written in one go each: the send still holds the deployment's admission lock.
    invitees: dict[str, str] = {}
    for person in join.attendees:
        if person["email"] not in known:
            invitees.setdefault(person["email"], person["name"])
    members = await meeting_repo.members_by_email(
        db, organization_id=join.organization_id, emails=list(invitees)
    )
    await meeting_repo.add_invitees(
        db,
        meeting.id,
        [(name, email, members.get(email)) for email, name in invitees.items()],
    )


def _one_bot_a_call(joins: Iterable[MeetingCalendarJoin]) -> None:
    """Call off the rule's bots for a call that has one already, or was skipped, on a copy.

    Each join follows its own calendar's copy first, so two copies of a call can each
    hold a bot the rule scheduled; the first stays unless the call was skipped on
    either calendar, sent, or sent by hand.
    """
    copies: dict[tuple[str, datetime], list[MeetingCalendarJoin]] = {}
    for join in joins:
        copies.setdefault(_call_of(join.url, join.starts_at), []).append(join)
    for call in copies.values():
        held = any(
            join.status in (CalendarJoinStatus.SKIPPED, CalendarJoinStatus.SENT)
            or (join.status == CalendarJoinStatus.SCHEDULED and join.source == MANUAL)
            for join in call
        )
        for join in call:
            if join.status != CalendarJoinStatus.SCHEDULED or join.source != RULE:
                continue
            if held:
                join.status, join.error = CalendarJoinStatus.CANCELLED.value, ANOTHER_COPY_ERROR
            held = True


async def sync_calendars(*, sessions: SessionFactory = get_worker_db_context) -> int:
    """Reread the calendars that matter and keep their bots in step. Returns how many were read.

    Up to `SYNC_CONCURRENCY` members are read at once, each in its own transaction,
    and one that fails is logged and left for the next pass rather than stopping the
    others. Sending is `send_due_bots`, so a slow calendar never makes a bot late.
    """
    now = datetime.now(UTC)
    async with sessions() as db:
        members = [
            (row.organization_id, row.user_id)
            for row in await meeting_repo.calendars_to_sync(
                db, before=now - SYNC_EVERY, limit=SYNC_BATCH
            )
        ]
    limiter = anyio.CapacityLimiter(SYNC_CONCURRENCY)

    async def sync_one(organization_id: UUID, user_id: UUID) -> None:
        async with limiter:
            try:
                async with sessions() as db:
                    await _sync_member(
                        db, organization_id=organization_id, user_id=user_id, now=now
                    )
            except Exception as error:
                _log("meeting_calendar_sync_failed", user_id, error)

    async with anyio.create_task_group() as group:
        for organization_id, user_id in members:
            group.start_soon(sync_one, organization_id, user_id)
    return len(members)


async def send_due_bots(*, sessions: SessionFactory = get_worker_db_context) -> int:
    """Send the calendar bots whose calls start now. Returns how many were sent.

    The time is read when the due joins are listed and again for each one, never
    carried over from a sync. Each bot is its own transaction, and one that fails is
    logged and left for the next pass.
    """
    async with sessions() as db:
        due = [
            (join.organization_id, join.id)
            for join in await meeting_repo.due_calendar_joins(
                db, starting_by=datetime.now(UTC) + LEAD
            )
        ]
    sent = 0
    for organization_id, join_id in due:
        try:
            async with sessions() as db:
                join = await meeting_repo.get_calendar_join(
                    db, join_id, organization_id=organization_id
                )
                if join is None or not await _still_due(db, join, now=datetime.now(UTC)):
                    continue
                await start_join(db, join, now=datetime.now(UTC))
                if join.status == CalendarJoinStatus.SENT:
                    sent += 1
        except Exception as error:
            _log("meeting_calendar_join_failed", join_id, error)
    return sent


async def _still_due(db: AsyncSession, join: MeetingCalendarJoin, *, now: datetime) -> bool:
    """Whether a join listed as due is still to be sent, read again under its lock.

    A call moved later waits for its new time. A bot the rule scheduled is sent only
    while the rule still sends it, and only once the rule's last change was synced:
    a sync that failed since leaves it for the next pass.
    """
    if join.status != CalendarJoinStatus.SCHEDULED or join.starts_at > now + LEAD:
        return False
    if join.source != RULE:
        return True
    settings = await meeting_repo.calendar_settings(
        db, organization_id=join.organization_id, user_id=join.user_id
    )
    if settings is None or not _rule_still_sends(settings, join):
        join.status, join.error = CalendarJoinStatus.CANCELLED.value, RULE_OFF_ERROR
        return False
    return settings.synced_at is not None


def _log(event: str, subject: UUID, error: Exception) -> None:
    # Only the type: a provider's error text can repeat the request it refused.
    logger.warning(event, extra={"subject": str(subject), "error_type": type(error).__name__})


async def _sync_member(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, now: datetime
) -> None:
    """Bring the member's joins for the coming days in step with their calendars."""
    settings = await meeting_repo.calendar_settings(
        db, organization_id=organization_id, user_id=user_id
    )
    if settings is None:
        return
    settings.synced_at = now
    try:
        read = await read_calendars(
            db, organization_id=organization_id, user_id=user_id, start=now, end=now + SYNC_AHEAD
        )
    except AppException as error:
        settings.sync_error = error.message[:500]
        return
    settings.sync_error = "; ".join(read.errors)[:500] or None
    # Locked once the calendars were read: a skip or a send the member makes meanwhile
    # is seen, or waits for this sync, rather than being written over by it.
    joins = {
        join.event_key: join
        for join in await meeting_repo.calendar_joins(
            db, organization_id=organization_id, user_id=user_id, ending_after=now, locked=True
        )
    }
    # An occurrence moved here from a time already past keeps its join, found by its key.
    for join in await meeting_repo.calendar_joins(
        db,
        organization_id=organization_id,
        user_id=user_id,
        event_keys=sorted(read.occurrences.keys() - joins.keys()),
        locked=True,
    ):
        joins[join.event_key] = join
    # Each join follows its own calendar's copy of the call, before one call on two
    # calendars is reduced to one: the copy kept may come from another account.
    for join in joins.values():
        event = read.occurrences.get(join.event_key)
        if event is None or join.status in {CalendarJoinStatus.SENT, CalendarJoinStatus.FAILED}:
            continue
        if join.status == CalendarJoinStatus.SKIPPED:
            # Still skipped when moved, and still keeping the rule off the call's other copies.
            _keep_in_step(join, event)
            continue
        wants = rule_wants(settings, event)
        _keep_in_step(join, event)
        if wants or (join.source == MANUAL and not event.cancelled):
            join.status, join.error = CalendarJoinStatus.SCHEDULED.value, None
        else:
            join.status = CalendarJoinStatus.CANCELLED.value
            join.error = _why_off(event)
    _one_bot_a_call(joins.values())
    # One call on two calendars, or sent by hand at its link, gets one bot; one the
    # member skipped on either calendar gets none from the rule.
    calls = {
        _call_of(join.url, join.starts_at) for join in joins.values() if join.status in _HOLDS_CALL
    }
    for event in read.events:
        call = _call_of(event.url, event.starts_at)
        if event.event_key in joins or call in calls or not rule_wants(settings, event):
            continue
        calls.add(call)
        await meeting_repo.add_calendar_join(
            db,
            organization_id=organization_id,
            user_id=user_id,
            event_key=event.event_key,
            series_key=event.series_key,
            title=event.title,
            platform=event.platform,
            url=event.url,
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            attendees=event.attendees,
            source=RULE,
            status=CalendarJoinStatus.SCHEDULED,
        )
    gone = [
        join
        for join in joins.values()
        if join.status == CalendarJoinStatus.SCHEDULED
        and join.event_key not in read.occurrences
        and join.starts_at <= now + SYNC_AHEAD
        and join.event_key.split(":", 1)[0] in read.complete
    ]
    # A call sent by hand may have moved past the days read: it is looked for as far
    # as the member could send it from, and follows its new time if it is there.
    later = CalendarRead()
    if any(join.source == MANUAL for join in gone):
        later = await read_calendars(
            db, organization_id=organization_id, user_id=user_id, start=now, end=now + MANUAL_AHEAD
        )
    for join in gone:
        moved = later.occurrences.get(join.event_key) if join.source == MANUAL else None
        if moved is not None and not moved.cancelled:
            _keep_in_step(join, moved)
            continue
        join.status = CalendarJoinStatus.CANCELLED.value
        join.error = GONE_ERROR if moved is None else CANCELLED_ERROR
