"""One state per person, asked for by a member of the same organization (#3902)."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import RateLimitError
from app.db.models.user import User
from app.db.models.user_status import UserStatus
from app.schemas.presence import StatusUpdate
from app.services import change_feed, meeting_presence, org_presence, rate_limit
from app.services import presence as presence_module
from app.services.presence import PresenceService

pytestmark = pytest.mark.anyio

ORG = uuid4()


def _members(monkeypatch: pytest.MonkeyPatch, *members: UUID) -> AsyncMock:
    async def list_member_ids_for(
        _db: object, *, organization_id: UUID, user_ids: list[UUID]
    ) -> set[UUID]:
        assert organization_id == ORG
        return {user_id for user_id in user_ids if user_id in members}

    found = AsyncMock(side_effect=list_member_ids_for)
    monkeypatch.setattr(presence_module.member_repo, "list_member_ids_for", found)
    return found


def _statuses(monkeypatch: pytest.MonkeyPatch, *rows: UserStatus) -> list[list[UUID]]:
    asked: list[list[UUID]] = []

    async def list_current(
        _db: object, *, organization_id: UUID, user_ids: list[UUID], now: datetime
    ) -> list[UserStatus]:
        assert organization_id == ORG
        assert now.tzinfo is not None
        asked.append(list(user_ids))
        return [row for row in rows if row.user_id in user_ids]

    monkeypatch.setattr(presence_module.user_status_repo, "list_current", list_current)
    return asked


def _status(user_id: UUID, state: str, text: str | None = None) -> UserStatus:
    return UserStatus(
        organization_id=ORG,
        user_id=user_id,
        state=state,
        until=datetime.now(UTC) + timedelta(hours=1),
        text=text,
    )


def _announced(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    announced: list[tuple[UUID, UUID]] = []

    def announce_presence(_db: object, *, organization_id: UUID, user_id: UUID) -> None:
        announced.append((organization_id, user_id))

    monkeypatch.setattr(change_feed, "announce_presence", announce_presence)
    return announced


@pytest.fixture(autouse=True)
def _nobody_has_a_status(monkeypatch: pytest.MonkeyPatch) -> None:
    _statuses(monkeypatch)


def _meetings(monkeypatch: pytest.MonkeyPatch, meetings: dict[UUID, datetime]) -> list[list[UUID]]:
    asked: list[list[UUID]] = []

    async def ending(
        organization_id: UUID, user_ids: Sequence[UUID], *, now: datetime
    ) -> dict[UUID, datetime]:
        assert organization_id == ORG
        assert now.tzinfo is not None
        asked.append(list(user_ids))
        return {user_id: until for user_id, until in meetings.items() if user_id in user_ids}

    monkeypatch.setattr(meeting_presence, "ending", ending)
    return asked


def _people(monkeypatch: pytest.MonkeyPatch, *, switched_off: Sequence[UUID] = ()) -> AsyncMock:
    async def get_many(_db: object, user_ids: Sequence[UUID]) -> dict[UUID, User]:
        return {
            user_id: User(id=user_id, calendar_presence=user_id not in switched_off)
            for user_id in user_ids
        }

    found = AsyncMock(side_effect=get_many)
    monkeypatch.setattr(presence_module.user_repo, "get_many", found)
    return found


@pytest.fixture(autouse=True)
def _nobody_is_in_a_meeting(monkeypatch: pytest.MonkeyPatch) -> None:
    _meetings(monkeypatch, {})


def _online(monkeypatch: pytest.MonkeyPatch, *people: UUID) -> list[list[UUID]]:
    asked: list[list[UUID]] = []

    async def online(organization_id: UUID, user_ids: Sequence[UUID]) -> set[UUID]:
        assert organization_id == ORG
        asked.append(list(user_ids))
        return {user_id for user_id in user_ids if user_id in people}

    monkeypatch.setattr(org_presence, "online", online)
    return asked


async def test_each_member_is_available_or_offline_in_the_order_asked(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna, kacper = uuid4(), uuid4()
    _members(monkeypatch, anna, kacper)
    _online(monkeypatch, kacper)

    read = await PresenceService(mock_db_session).read(ORG, [anna, kacper, anna])

    assert [(person.user_id, person.state) for person in read] == [
        (anna, "offline"),
        (kacper, "available"),
    ]


@pytest.mark.security
async def test_a_person_outside_the_organization_is_left_out_and_never_looked_up(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna, outsider = uuid4(), uuid4()
    _members(monkeypatch, anna)
    # Online somewhere: whether they are must not be learned through this organization.
    asked = _online(monkeypatch, anna, outsider)

    read = await PresenceService(mock_db_session).read(ORG, [outsider, anna])

    assert [person.user_id for person in read] == [anna]
    assert asked == [[anna]]


async def test_asking_about_nobody_reads_nothing(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    found = _members(monkeypatch)
    asked = _online(monkeypatch)
    statuses = _statuses(monkeypatch)

    assert await PresenceService(mock_db_session).read(ORG, []) == []
    found.assert_not_awaited()
    assert asked == []
    assert statuses == []


async def test_a_status_set_by_hand_shows_whether_or_not_its_person_is_online(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna, kacper, ola = uuid4(), uuid4(), uuid4()
    _members(monkeypatch, anna, kacper, ola)
    _online(monkeypatch, kacper, ola)
    away, focus = _status(anna, "away", "Back at 3"), _status(kacper, "focus")
    _statuses(monkeypatch, away, focus)

    read = await PresenceService(mock_db_session).read(ORG, [anna, kacper, ola])

    assert [(person.user_id, person.state, person.until, person.text) for person in read] == [
        (anna, "away", away.until, "Back at 3"),
        (kacper, "focus", focus.until, None),
        (ola, "available", None, None),
    ]


async def test_a_meeting_shows_until_it_ends_online_or_not_and_a_status_outranks_it(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna, kacper, ola = uuid4(), uuid4(), uuid4()
    _members(monkeypatch, anna, kacper, ola)
    _online(monkeypatch, kacper)
    focus = _status(ola, "focus")
    _statuses(monkeypatch, focus)
    ends = datetime.now(UTC) + timedelta(minutes=30)
    asked = _meetings(monkeypatch, {anna: ends, kacper: ends, ola: ends})
    _people(monkeypatch)

    read = await PresenceService(mock_db_session).read(ORG, [anna, kacper, ola])

    assert [(person.user_id, person.state, person.until) for person in read] == [
        (anna, "meeting", ends),
        (kacper, "meeting", ends),
        (ola, "focus", focus.until),
    ]
    # Somebody whose status already says it is not asked about a meeting at all.
    assert asked == [[anna, kacper]]


async def test_a_person_who_switched_meetings_off_is_not_shown_in_one(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    """The sweep stops reading their calendar, but a reading it took just before
    may still be in Redis for a few minutes."""
    anna = uuid4()
    _members(monkeypatch, anna)
    _online(monkeypatch, anna)
    _meetings(monkeypatch, {anna: datetime.now(UTC) + timedelta(minutes=30)})
    _people(monkeypatch, switched_off=[anna])

    read = await PresenceService(mock_db_session).read(ORG, [anna])

    assert [(person.state, person.until) for person in read] == [("available", None)]


async def test_nobody_in_a_meeting_needs_no_one_looked_up(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna = uuid4()
    _members(monkeypatch, anna)
    _online(monkeypatch)
    found = _people(monkeypatch)

    await PresenceService(mock_db_session).read(ORG, [anna])

    found.assert_not_awaited()


@pytest.mark.security
async def test_an_outsider_s_meeting_is_never_looked_up(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna, outsider = uuid4(), uuid4()
    _members(monkeypatch, anna)
    _online(monkeypatch)
    asked = _meetings(monkeypatch, {outsider: datetime.now(UTC) + timedelta(minutes=30)})

    read = await PresenceService(mock_db_session).read(ORG, [outsider, anna])

    assert [(person.user_id, person.state) for person in read] == [(anna, "offline")]
    assert asked == [[anna]]


@pytest.mark.security
async def test_an_outsider_s_status_is_never_looked_up(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna, outsider = uuid4(), uuid4()
    _members(monkeypatch, anna)
    _online(monkeypatch)
    asked = _statuses(monkeypatch, _status(outsider, "away"))

    read = await PresenceService(mock_db_session).read(ORG, [outsider, anna])

    assert [(person.user_id, person.state) for person in read] == [(anna, "offline")]
    assert asked == [[anna]]


async def test_status_changes_and_clears_share_member_and_org_limits(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    delete = AsyncMock(return_value=False)
    upsert = AsyncMock(return_value=None)
    monkeypatch.setattr(presence_module.user_status_repo, "delete", delete)
    monkeypatch.setattr(presence_module.user_status_repo, "upsert", upsert)
    announced = _announced(monkeypatch)
    service = PresenceService(mock_db_session)
    status = StatusUpdate(state="focus", until=datetime.now(UTC) + timedelta(hours=1))
    first = uuid4()
    for _ in range(12):
        await service.clear_status(ORG, first)
    with pytest.raises(RateLimitError) as refused:
        await service.set_status(ORG, first, status)
    assert refused.value.details == {"retry_after_seconds": 60}
    for _ in range(108):
        await service.clear_status(ORG, uuid4())
    with pytest.raises(RateLimitError):
        await service.clear_status(ORG, uuid4())
    assert delete.await_count == 120
    upsert.assert_not_awaited()
    await service.set_status(uuid4(), first, status)
    upsert.assert_awaited_once()
    assert not announced


async def test_setting_a_status_stores_it_answers_it_and_announces_it(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
) -> None:
    anna = uuid4()
    announced = _announced(monkeypatch)
    until = datetime.now(UTC) + timedelta(hours=2)
    upsert = AsyncMock(side_effect=lambda _db, **row: UserStatus(**row))
    monkeypatch.setattr(presence_module.user_status_repo, "upsert", upsert)

    answer = await PresenceService(mock_db_session).set_status(
        ORG, anna, StatusUpdate(state="focus", until=until, text="Writing the report")
    )

    assert (answer.user_id, answer.state, answer.until, answer.text) == (
        anna,
        "focus",
        until,
        "Writing the report",
    )
    upsert.assert_awaited_once_with(
        mock_db_session,
        organization_id=ORG,
        user_id=anna,
        state="focus",
        until=until,
        text="Writing the report",
    )
    assert announced == [(ORG, anna)]


@pytest.mark.parametrize("cleared", [True, False])
async def test_clearing_a_status_announces_only_a_status_that_was_there(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock, cleared: bool
) -> None:
    anna = uuid4()
    announced = _announced(monkeypatch)
    delete = AsyncMock(return_value=cleared)
    monkeypatch.setattr(presence_module.user_status_repo, "delete", delete)

    await PresenceService(mock_db_session).clear_status(ORG, anna)

    delete.assert_awaited_once_with(mock_db_session, organization_id=ORG, user_id=anna)
    assert announced == ([(ORG, anna)] if cleared else [])


@pytest.mark.parametrize(("state", "focused"), [("focus", True), ("away", False), (None, False)])
async def test_only_a_focus_still_running_counts_as_focus(
    monkeypatch: pytest.MonkeyPatch, state: str | None, focused: bool
) -> None:
    person = uuid4()
    asked = _statuses(monkeypatch, *([_status(person, state)] if state else []))

    assert await PresenceService(AsyncMock()).in_focus(ORG, person) is focused
    assert asked == [[person]]
