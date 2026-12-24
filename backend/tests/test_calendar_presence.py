"""Reading a person's calendar into *In a meeting* (#3902).

The provider calls are replaced at `IntegrationService.run`, the one door every
read goes through with the person's own authority; what is kept is checked in
`meeting_presence`, replaced by a dictionary.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import AuthorizationError, BadRequestError, ExternalServiceError
from app.services import calendar_presence, change_feed, meeting_presence
from app.services.calendar_presence import (
    CalendarAccount,
    CalendarHolder,
    CalendarPresenceService,
    current_block,
)
from app.services.integrations.service import (
    IntegrationAccountRequired,
    IntegrationService,
    IntegrationTokenUnavailable,
)

pytestmark = pytest.mark.anyio

ORG = uuid4()
ANNA = uuid4()
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


def _at(minutes: int) -> datetime:
    return NOW + timedelta(minutes=minutes)


def _google(*blocks: tuple[int, int]) -> dict[str, object]:
    return {
        "calendars": {
            "primary": {
                "busy": [
                    {"start": _at(start).isoformat(), "end": _at(end).isoformat()}
                    for start, end in blocks
                ]
            }
        }
    }


def _outlook(*items: tuple[int, int, str]) -> dict[str, object]:
    def moment(minutes: int) -> dict[str, str]:
        return {
            "dateTime": _at(minutes).replace(tzinfo=None).isoformat() + ".0000000",
            "timeZone": "UTC",
        }

    return {
        "value": [
            {
                "scheduleItems": [
                    {"status": status, "start": moment(start), "end": moment(end)}
                    for start, end, status in items
                ]
            }
        ]
    }


GOOGLE = CalendarAccount(provider="google", name="Work", email=None)
OUTLOOK = CalendarAccount(provider="microsoft", name="Office", email="anna@example.com")


def _holder(*accounts: CalendarAccount) -> CalendarHolder:
    return CalendarHolder(organization_id=ORG, user_id=ANNA, accounts=accounts)


class TestTheCurrentBlock:
    def test_the_meeting_under_way_ends_when_it_ends(self) -> None:
        assert current_block([(_at(-10), _at(20))], NOW) == _at(20)

    def test_back_to_back_meetings_are_one_block(self) -> None:
        busy = [(_at(30), _at(60)), (_at(-10), _at(30)), (_at(55), _at(90))]

        assert current_block(busy, NOW) == _at(90)

    def test_a_gap_ends_the_block(self) -> None:
        assert current_block([(_at(-10), _at(20)), (_at(25), _at(60))], NOW) == _at(20)

    def test_a_meeting_that_started_earlier_still_extends_the_block(self) -> None:
        busy = [(_at(-60), _at(5)), (_at(-30), _at(15))]

        assert current_block(busy, NOW) == _at(15)

    def test_nobody_is_in_a_meeting_that_has_not_started_or_has_ended(self) -> None:
        assert current_block([(_at(5), _at(30)), (_at(-30), NOW)], NOW) is None


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> dict[tuple[UUID, UUID], datetime]:
    readings: dict[tuple[UUID, UUID], datetime] = {}

    async def mark(org: UUID, user: UUID, until: datetime, *, now: datetime) -> bool:
        news = readings.get((org, user)) != until
        readings[(org, user)] = until
        return news

    async def clear(org: UUID, user: UUID) -> bool:
        return readings.pop((org, user), None) is not None

    monkeypatch.setattr(meeting_presence, "mark", mark)
    monkeypatch.setattr(meeting_presence, "clear", clear)
    return readings


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    publish = AsyncMock()
    monkeypatch.setattr(change_feed, "publish", publish)
    return publish


def _answers(monkeypatch: pytest.MonkeyPatch, *answers: object) -> AsyncMock:
    run = AsyncMock(side_effect=list(answers))
    monkeypatch.setattr(IntegrationService, "run", run)
    return run


async def _read(*accounts: CalendarAccount) -> str:
    db = AsyncMock()
    db.scalar.return_value = True
    return await CalendarPresenceService(db).read(_holder(*accounts), now=NOW)


@pytest.mark.parametrize("enabled", [[False], [True, False], [True, True, False]])
async def test_revoking_sharing_stops_queued_reads_and_discards_in_flight_results(
    enabled: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    kept: dict[tuple[UUID, UUID], datetime],
    published: AsyncMock,
) -> None:
    from app.repositories import user_repo

    reader = AsyncMock(side_effect=enabled)
    monkeypatch.setattr(user_repo, "calendar_presence_enabled", reader)
    run = _answers(monkeypatch, _google((-5, 15)), _google((-5, 15)))

    assert await _read(GOOGLE, GOOGLE) == "unreadable"
    assert run.await_count == len(enabled) - 1
    assert not kept
    published.assert_not_awaited()


async def test_a_busy_google_calendar_shows_the_person_in_a_meeting_until_it_ends(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    run = _answers(monkeypatch, _google((-10, 25)))

    assert await _read(GOOGLE) == "meeting"

    assert kept == {(ORG, ANNA): _at(25)}
    published.assert_awaited_once_with(change_feed.presence_event(ORG, ANNA))
    product, operation, selection = run.await_args.args
    assert (product, operation) == ("google_calendar", "free_busy")
    assert selection.account == "personal" and selection.account_name == "Work"
    assert run.await_args.kwargs["person_id"] == ANNA
    assert run.await_args.kwargs["organization_id"] == ORG
    assert run.await_args.kwargs["body"] == {
        "timeMin": NOW.isoformat(),
        "timeMax": (NOW + calendar_presence.LOOK_AHEAD).isoformat(),
        "items": [{"id": "primary"}],
    }


async def test_outlook_counts_busy_and_out_of_office_and_nothing_tentative(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    run = _answers(monkeypatch, _outlook((-5, 20, "busy"), (20, 40, "oof"), (40, 90, "tentative")))

    assert await _read(OUTLOOK) == "meeting"

    assert kept == {(ORG, ANNA): _at(40)}
    product, _operation, _selection = run.await_args.args
    assert product == "outlook_calendar"
    body = run.await_args.kwargs["body"]
    assert body["schedules"] == ["anna@example.com"]
    assert body["startTime"]["timeZone"] == "UTC"


async def test_every_calendar_the_person_connected_counts(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    _answers(monkeypatch, _google((-5, 10)), _outlook((10, 50, "busy")))

    assert await _read(GOOGLE, OUTLOOK) == "meeting"

    assert kept == {(ORG, ANNA): _at(50)}


async def test_the_same_meeting_read_again_tells_nobody(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, _google((-10, 25)))

    assert await _read(GOOGLE) == "meeting"

    published.assert_not_awaited()


async def test_a_free_calendar_ends_the_meeting_shown_and_says_so(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, _google((30, 60)))

    assert await _read(GOOGLE) == "free"

    assert kept == {}
    published.assert_awaited_once_with(change_feed.presence_event(ORG, ANNA))


async def test_a_free_person_who_was_free_tells_nobody(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    _answers(monkeypatch, _google())

    assert await _read(GOOGLE) == "free"

    published.assert_not_awaited()


async def test_an_account_without_a_usable_token_leaves_the_last_reading_to_run_out(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    """Codex on #3945: a token endpoint timing out reads the same as a revoked
    grant, so neither can say the person is free. The reading lives
    at most `KEPT_FOR`, which is as long as a revoked calendar can keep it."""
    kept[(ORG, ANNA)] = _at(25)
    _answers(
        monkeypatch,
        IntegrationTokenUnavailable(message="This integration account needs to be connected again"),
    )

    assert await _read(GOOGLE) == "unreadable"

    assert kept == {(ORG, ANNA): _at(25)}
    published.assert_not_awaited()


async def test_an_account_without_a_usable_token_beside_a_busy_one_still_shows_the_meeting(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    _answers(
        monkeypatch,
        IntegrationTokenUnavailable(message="This integration account needs to be connected again"),
        _outlook((-5, 30, "busy")),
    )

    assert await _read(GOOGLE, OUTLOOK) == "meeting"

    assert kept == {(ORG, ANNA): _at(30)}


@pytest.mark.security
async def test_a_refusal_such_as_a_missing_calendar_permission_shows_no_meeting(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, AuthorizationError(message="Grant calendar permissions"))

    assert await _read(GOOGLE) == "free"

    assert kept == {}


async def test_an_account_disconnected_since_the_list_was_read_shows_no_meeting(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    """The sweep lists everybody first and reads them after; an account removed in
    between is no longer found by its name, which is an answer and not a bug."""
    kept[(ORG, ANNA)] = _at(25)
    _answers(
        monkeypatch,
        IntegrationAccountRequired(
            message="Connect one integration account or select an unambiguous account name"
        ),
    )

    assert await _read(GOOGLE) == "free"

    assert kept == {}


async def test_a_provider_that_does_not_answer_leaves_the_last_reading_to_run_out(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, ExternalServiceError(message="Google Calendar did not answer"))

    assert await _read(GOOGLE) == "unreadable"

    assert kept == {(ORG, ANNA): _at(25)}
    published.assert_not_awaited()


async def test_one_calendar_down_does_not_hide_a_meeting_in_another(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    _answers(monkeypatch, ExternalServiceError(message="down"), _outlook((-5, 20, "busy")))

    assert await _read(GOOGLE, OUTLOOK) == "meeting"

    assert kept == {(ORG, ANNA): _at(20)}


async def test_a_free_calendar_beside_one_that_did_not_answer_keeps_the_meeting(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    """Codex on #3945: the meeting may be in the calendar that did not answer, so
    the free one cannot say the person is free."""
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, ExternalServiceError(message="down"), _outlook())

    assert await _read(GOOGLE, OUTLOOK) == "unreadable"

    assert kept == {(ORG, ANNA): _at(25)}
    published.assert_not_awaited()


async def test_an_answer_that_is_not_a_calendar_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    _answers(monkeypatch, {"calendars": {"primary": {"errors": [{"reason": "notFound"}]}}})

    assert await _read(GOOGLE) == "unreadable"

    assert kept == {}


@pytest.mark.parametrize(
    "answer",
    [{"calendars": {}}, {"calendars": {"anna@example.com": {"busy": []}}}],
)
async def test_a_google_answer_without_the_primary_calendar_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock, answer: dict
) -> None:
    """Codex on #3945: the calendar asked about missing from the answer raised a
    `KeyError`, which ended the sweep for every other person still being read."""
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, answer)

    assert await _read(GOOGLE) == "unreadable"

    assert kept == {(ORG, ANNA): _at(25)}


@pytest.mark.parametrize(
    "calendar,answer",
    [
        (
            GOOGLE,
            {"calendars": {"primary": {"busy": [], "errors": [{"reason": "internalError"}]}}},
        ),
        (
            OUTLOOK,
            {
                "value": [
                    {
                        "scheduleItems": [],
                        "error": {"message": "Mailbox unavailable", "responseCode": "Error"},
                    }
                ]
            },
        ),
    ],
)
async def test_an_error_beside_an_empty_busy_list_keeps_the_meeting(
    monkeypatch: pytest.MonkeyPatch,
    kept: dict,
    published: AsyncMock,
    calendar: CalendarAccount,
    answer: dict[str, object],
) -> None:
    """Codex on #3945: a calendar the provider failed to read can still come with
    an empty busy list, which is not a free calendar."""
    kept[(ORG, ANNA)] = _at(25)
    _answers(monkeypatch, answer)

    assert await _read(calendar) == "unreadable"

    assert kept == {(ORG, ANNA): _at(25)}


@pytest.mark.parametrize(
    "answer",
    [
        {"value": []},
        {"value": [{"scheduleItems": [{"status": "busy", "start": {}, "end": {}}]}]},
        {
            "value": [
                {
                    "scheduleItems": [
                        {
                            "status": "busy",
                            "start": {"dateTime": "soon"},
                            "end": {"dateTime": "later"},
                        }
                    ]
                }
            ]
        },
    ],
)
async def test_a_malformed_outlook_answer_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock, answer: dict
) -> None:
    _answers(monkeypatch, answer)

    assert await _read(OUTLOOK) == "unreadable"


async def test_an_outlook_account_with_no_address_is_not_asked(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    run = _answers(monkeypatch)

    assert (
        await _read(CalendarAccount(provider="microsoft", name="Office", email=None))
        == "unreadable"
    )

    run.assert_not_awaited()


async def test_a_refusal_that_is_a_bug_is_not_hidden(
    monkeypatch: pytest.MonkeyPatch, kept: dict, published: AsyncMock
) -> None:
    _answers(
        monkeypatch,
        BadRequestError(message="Use only the parameters declared by this integration tool"),
    )

    with pytest.raises(BadRequestError):
        await _read(GOOGLE)
