"""Reading the calls on a member's calendars (#2093): what makes a Google or Outlook
event a call, and how the calendars are read. The service and the sweep are in
`tests/integration/test_meeting_calendar.py`."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import anyio
import pytest
from pydantic import SecretStr

from app.core.exceptions import ExternalServiceError
from app.db.models.meeting import AutoJoin
from app.services.integrations.service import IntegrationService
from app.services.mcp_connection import McpConnectionService
from app.services.meetings import calendar
from app.services.meetings.calendar import (
    CalendarEvent,
    google_event,
    outlook_event,
    read_calendars,
    rule_wants,
)

pytestmark = pytest.mark.anyio

ACCOUNT = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
MEET = "https://meet.google.com/abc-defg-hij"
TEAMS = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abcDEF123%40thread.v2/0"
START = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def google(**overrides: object) -> dict[str, object]:
    return {
        "id": "evt1_20261214T090000Z",
        "recurringEventId": "evt1",
        "summary": "Weekly sync",
        "hangoutLink": MEET,
        "start": {"dateTime": "2026-12-14T10:00:00+01:00"},
        "end": {"dateTime": "2026-12-14T10:30:00+01:00"},
        "attendees": [
            {"email": "Ann@Example.com", "displayName": "Ann", "self": True},
            {"email": "bob@example.com"},
            {"email": "room@resource.example.com", "resource": True},
            {"displayName": "A phone guest"},
        ],
        **overrides,
    }


def outlook(**overrides: object) -> dict[str, object]:
    return {
        "id": "AAMk1",
        "seriesMasterId": "AAMkS",
        "subject": "Planning",
        "start": {"dateTime": "2026-12-14T09:00:00.0000000", "timeZone": "UTC"},
        "end": {"dateTime": "2026-12-14T09:45:00.0000000", "timeZone": "UTC"},
        "isCancelled": False,
        "responseStatus": {"response": "accepted"},
        "onlineMeeting": {"joinUrl": TEAMS},
        "attendees": [
            {"emailAddress": {"address": "ann@example.com", "name": "Ann"}},
            {"emailAddress": {"address": "bob@example.com", "name": "Bob"}},
            {"emailAddress": {"address": "cy@example.com", "name": "Cy"}},
        ],
        **overrides,
    }


class TestGoogleEvents:
    def test_an_event_with_a_meet_link_is_a_call(self):
        event = google_event(ACCOUNT, google())

        assert event == CalendarEvent(
            event_key=f"{ACCOUNT}:evt1_20261214T090000Z",
            series_key=f"{ACCOUNT}:evt1",
            title="Weekly sync",
            platform="google_meet",
            url=MEET,
            starts_at=START,
            ends_at=START + timedelta(minutes=30),
            attendees=[
                {"email": "ann@example.com", "name": "Ann"},
                {"email": "bob@example.com", "name": "bob@example.com"},
            ],
            declined=False,
        )
        assert event is not None and event.one_on_one

    @pytest.mark.parametrize(
        "where",
        [
            {"conferenceData": {"entryPoints": [{"entryPointType": "video", "uri": TEAMS}]}},
            {"location": f"Online: {TEAMS}."},
            {"description": f'<a href="{TEAMS}">Join</a>'},
        ],
    )
    def test_a_link_is_found_in_the_conference_location_or_description(self, where):
        event = google_event(ACCOUNT, google(hangoutLink=None, **where))

        assert event is not None and event.platform == "teams"

    def test_a_phone_entry_point_is_no_call(self):
        dial = {"entryPoints": [{"entryPointType": "phone", "uri": MEET}]}

        assert google_event(ACCOUNT, google(hangoutLink=None, conferenceData=dial)) is None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"hangoutLink": "https://zoom.us/j/1"},
            {"start": {"date": "2026-12-14"}},
            {"end": {"dateTime": "not a time"}},
            {"id": None},
            {"id": "x" * 600},
        ],
    )
    def test_an_event_without_a_call_link_a_time_or_an_id_is_skipped(self, overrides):
        assert google_event(ACCOUNT, google(**overrides)) is None

    def test_a_non_object_is_skipped(self):
        assert google_event(ACCOUNT, "evt") is None

    @pytest.mark.parametrize(
        ("overrides", "state"),
        [
            ({"status": "cancelled"}, (False, True)),
            (
                {
                    "attendees": [
                        {"email": "ann@example.com", "self": True, "responseStatus": "declined"}
                    ]
                },
                (True, False),
            ),
        ],
    )
    def test_a_cancelled_and_a_declined_event_say_which(self, overrides, state):
        event = google_event(ACCOUNT, google(**overrides))

        assert event is not None and (event.declined, event.cancelled) == state

    def test_a_single_event_has_no_series_and_a_long_series_id_is_dropped(self):
        single = google_event(ACCOUNT, google(recurringEventId=None))
        long = google_event(ACCOUNT, google(recurringEventId="s" * 600))

        assert single is not None and single.series_key is None
        assert long is not None and long.series_key is None


class TestOutlookEvents:
    def test_an_event_with_a_teams_link_is_a_call_in_utc(self):
        event = outlook_event(ACCOUNT, outlook())

        assert event is not None
        assert (event.event_key, event.series_key) == (f"{ACCOUNT}:AAMk1", f"{ACCOUNT}:AAMkS")
        assert (event.platform, event.title) == ("teams", "Planning")
        assert (event.starts_at, event.ends_at) == (START, START + timedelta(minutes=45))
        assert not event.one_on_one

    def test_an_organizer_listed_beside_two_attendees_makes_three(self):
        event = outlook_event(
            ACCOUNT,
            outlook(
                attendees=[
                    {"emailAddress": {"address": "dana@example.com", "name": "Dana"}},
                    {"emailAddress": {"address": "alex@example.com", "name": "Alex"}},
                ],
                organizer={"emailAddress": {"address": "Adele@example.com", "name": "Adele"}},
            ),
        )

        assert event is not None and not event.one_on_one
        assert [person["email"] for person in event.attendees] == [
            "dana@example.com",
            "alex@example.com",
            "adele@example.com",
        ]

    def test_an_organizer_also_listed_as_an_attendee_counts_once(self):
        event = outlook_event(
            ACCOUNT,
            outlook(
                attendees=[
                    {"emailAddress": {"address": "ann@example.com", "name": "Ann"}},
                    {"emailAddress": {"address": "bob@example.com", "name": "Bob"}},
                ],
                organizer={"emailAddress": {"address": "ANN@example.com", "name": "Ann"}},
            ),
        )

        assert event is not None and event.one_on_one

    def test_a_booked_room_is_no_one_in_the_call(self):
        event = outlook_event(
            ACCOUNT,
            outlook(
                attendees=[
                    {"type": "required", "emailAddress": {"address": "ann@example.com"}},
                    {"type": "optional", "emailAddress": {"address": "bob@example.com"}},
                    {"type": "resource", "emailAddress": {"address": "room@example.com"}},
                ]
            ),
        )

        assert event is not None and event.one_on_one
        assert [person["email"] for person in event.attendees] == [
            "ann@example.com",
            "bob@example.com",
        ]

    def test_a_link_in_the_location_or_preview_counts(self):
        located = outlook_event(
            ACCOUNT, outlook(onlineMeeting=None, location={"displayName": MEET})
        )
        previewed = outlook_event(ACCOUNT, outlook(onlineMeeting=None, bodyPreview=f"Join {MEET}"))

        assert located is not None and located.platform == "google_meet"
        assert previewed is not None and previewed.url == MEET

    @pytest.mark.parametrize(
        ("overrides", "state"),
        [
            ({"isCancelled": True}, (False, True)),
            ({"responseStatus": {"response": "declined"}}, (True, False)),
        ],
    )
    def test_a_cancelled_and_a_declined_event_say_which(self, overrides, state):
        event = outlook_event(ACCOUNT, outlook(**overrides))

        assert event is not None and (event.declined, event.cancelled) == state


def settings(auto_join: AutoJoin, series_keys: list[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(auto_join=auto_join.value, series_keys=series_keys or [])


class TestTheRule:
    def event(
        self, *, people: int = 3, declined: bool = False, cancelled: bool = False
    ) -> CalendarEvent:
        event = google_event(ACCOUNT, google())
        assert event is not None
        return CalendarEvent(
            **{
                **event.__dict__,
                "attendees": [{"email": f"p{n}@example.com", "name": "P"} for n in range(people)],
                "declined": declined,
                "cancelled": cancelled,
            }
        )

    @pytest.mark.parametrize(
        ("auto_join", "people", "wants"),
        [
            (AutoJoin.OFF, 3, False),
            (AutoJoin.ALL, 2, True),
            (AutoJoin.NOT_ONE_ON_ONE, 2, False),
            (AutoJoin.NOT_ONE_ON_ONE, 3, True),
            (AutoJoin.SELECTED, 3, False),
        ],
    )
    def test_the_rule_picks_the_calls(self, auto_join, people, wants):
        assert rule_wants(settings(auto_join), self.event(people=people)) is wants

    def test_a_selected_rule_takes_only_its_series(self):
        event = self.event()

        assert rule_wants(settings(AutoJoin.SELECTED, [f"{ACCOUNT}:evt1"]), event)
        assert not rule_wants(settings(AutoJoin.SELECTED, [f"{ACCOUNT}:other"]), event)

    def test_no_rule_and_a_declined_call_send_nothing(self):
        assert not rule_wants(None, self.event())
        assert not rule_wants(settings(AutoJoin.ALL), self.event(declined=True))
        assert not rule_wants(settings(AutoJoin.ALL), self.event(cancelled=True))


def account(provider: str, name: str, *, scopes: tuple[str, ...] | None = None, **kw: object):
    product = "google_calendar" if provider == "google" else "outlook_calendar"
    return SimpleNamespace(
        id=uuid.uuid4(),
        name=name,
        catalog_key=provider,
        auth_type=kw.get("auth_type", "oauth"),
        granted_scopes=list(scopes if scopes is not None else calendar._scopes(product)[:1]),
    )


@pytest.fixture
def connected(monkeypatch):
    """Patch the member's accounts, their tokens and the provider calls."""
    held: dict[str, list[SimpleNamespace]] = {"google": [], "microsoft": []}
    tokens: dict[str, SecretStr | None] = {}
    answers: dict[str, object] = {}

    async def accounts(self, product, selection, *, organization_id, person_id):
        assert selection.account == "personal"
        return held[product.provider]

    async def token(self, row, *, organization_id):
        return tokens.get(row.name, SecretStr("tok"))

    async def execute(operation, secret, *, parameters, query, body):
        answer = answers[operation.id]
        # A list answers one page per call, in order.
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        execute.calls.append((operation.id, query))
        return answer

    execute.calls = []
    monkeypatch.setattr(IntegrationService, "accounts", accounts)
    monkeypatch.setattr(McpConnectionService, "integration_access_token", token)
    monkeypatch.setattr(calendar.client, "execute", execute)
    return SimpleNamespace(held=held, tokens=tokens, answers=answers, calls=execute.calls)


async def read(**window: datetime):
    return await read_calendars(
        AsyncMock(),
        organization_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        start=window.get("start", START),
        end=window.get("end", START + timedelta(days=2)),
    )


class TestReadingCalendars:
    async def test_both_kinds_of_calendar_are_read_in_order_and_a_call_on_two_is_kept_once(
        self, connected
    ):
        connected.held["google"].append(account("google", "ann@gmail"))
        connected.held["microsoft"].append(account("microsoft", "ann@outlook"))
        later = google(id="evt2", start={"dateTime": "2026-12-14T12:00:00Z"})
        connected.answers["meeting_calendar_events"] = {"items": [later, google(), "junk"]}
        # The same Meet call at the same time on the Outlook calendar too.
        connected.answers["meeting_calendar_view"] = {
            "value": [outlook(onlineMeeting={"joinUrl": MEET}), outlook(id="AAMk2", start=None)]
        }

        found = await read()

        assert [event.event_key.split(":")[1] for event in found.events] == [
            "evt1_20261214T090000Z",
            "evt2",
        ]
        # Shown once, but still there on both calendars.
        assert sorted(key.split(":")[1] for key in found.occurrences) == [
            "AAMk1",
            "evt1_20261214T090000Z",
            "evt2",
        ]
        assert found.calendars == 2 and found.errors == []
        assert len(found.complete) == 2
        google_query = dict(connected.calls)["meeting_calendar_events"]
        assert google_query["singleEvents"] == "true"
        assert google_query["timeMin"] == START.isoformat()
        outlook_query = dict(connected.calls)["meeting_calendar_view"]
        assert outlook_query["endDateTime"] == (START + timedelta(days=2)).isoformat()
        assert "onlineMeeting" in outlook_query["$select"]

    @pytest.mark.parametrize(
        ("provider", "operation", "pages", "follow"),
        [
            (
                "google",
                "meeting_calendar_events",
                [
                    {"items": [google()], "nextPageToken": "p2"},
                    {"items": [google(id="evt2", start={"dateTime": "2026-12-14T12:00:00Z"})]},
                ],
                {"pageToken": "p2"},
            ),
            (
                "microsoft",
                "meeting_calendar_view",
                [
                    {
                        "value": [outlook()],
                        "@odata.nextLink": "https://graph/me/calendarView?$skiptoken=s2&$top=250",
                    },
                    {"value": [outlook(id="AAMk2", start={"dateTime": "2026-12-14T12:00:00"})]},
                ],
                {"$skiptoken": "s2"},
            ),
        ],
    )
    async def test_every_page_of_a_calendar_is_read(
        self, connected, provider, operation, pages, follow
    ):
        connected.held[provider].append(account(provider, "busy"))
        connected.answers[operation] = pages

        found = await read()

        assert len(found.events) == 2
        assert len(found.complete) == 1 and found.errors == []
        first, second = (query for _, query in connected.calls)
        assert second == {**first, **follow}

    @pytest.mark.parametrize(
        ("provider", "operation", "page"),
        [
            ("google", "meeting_calendar_events", {"items": [google()], "nextPageToken": "p"}),
            (
                "microsoft",
                "meeting_calendar_view",
                {
                    "value": [outlook()],
                    "@odata.nextLink": "https://graph/me/calendarView?$skiptoken=s",
                },
            ),
        ],
    )
    async def test_a_calendar_with_more_pages_than_are_read_is_not_complete(
        self, connected, monkeypatch, provider, operation, page
    ):
        monkeypatch.setattr(calendar, "MAX_PAGES", 2)
        connected.held[provider].append(account(provider, "busy"))
        connected.answers[operation] = page

        found = await read()

        assert len(connected.calls) == 2
        assert found.complete == set() and found.errors == []
        assert found.partial == {str(connected.held[provider][0].id)}

    async def test_a_next_page_named_without_a_skip_token_is_not_followed(self, connected):
        connected.held["microsoft"].append(account("microsoft", "busy"))
        connected.answers["meeting_calendar_view"] = {
            "value": [outlook()],
            "@odata.nextLink": "https://graph/next",
        }

        found = await read()

        assert len(connected.calls) == 1 and len(found.events) == 1
        assert found.complete == set()

    async def test_a_calendar_slower_than_the_read_allows_is_not_complete(
        self, connected, monkeypatch
    ):
        monkeypatch.setattr(calendar, "READ_SECONDS", 0.01)
        connected.held["google"].append(account("google", "slow"))

        async def slow(*args, **kwargs):
            await anyio.sleep(5)

        monkeypatch.setattr(calendar.client, "execute", slow)

        found = await read()

        assert found.complete == set() and found.errors == []

    async def test_accounts_without_calendar_access_and_application_ones_are_not_read(
        self, connected
    ):
        connected.held["google"].append(account("google", "drive-only", scopes=("drive",)))
        connected.held["microsoft"].append(account("microsoft", "app", auth_type="application"))

        found = await read()

        assert (found.calendars, found.events, connected.calls) == (0, [], [])

    async def test_a_calendar_that_fails_is_reported_and_the_others_still_read(self, connected):
        connected.held["google"] += [account("google", "broken"), account("google", "stale")]
        connected.held["microsoft"].append(account("microsoft", "ann@outlook"))
        connected.tokens["stale"] = None
        connected.answers["meeting_calendar_events"] = ExternalServiceError(
            message="Google said 500"
        )
        connected.answers["meeting_calendar_view"] = {"value": [outlook()]}

        found = await read()

        assert found.errors == [
            "broken: Google said 500",
            "stale: reconnect it to read its calendar",
        ]
        assert found.calendars == 3
        assert [event.platform for event in found.events] == ["teams"]
        assert found.complete == {str(connected.held["microsoft"][0].id)}
