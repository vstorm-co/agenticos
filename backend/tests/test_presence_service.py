"""One state per person, asked for by a member of the same organization (#3902)."""

from collections.abc import Sequence
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.services import org_presence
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

    assert await PresenceService(mock_db_session).read(ORG, []) == []
    found.assert_not_awaited()
    assert asked == []
