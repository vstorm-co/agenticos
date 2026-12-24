"""What the manual status table guarantees that only a database can (#3902).

One status per person per organization, replaced rather than duplicated; a
status that has ended is never read back; another organization's status never
leaks into this one; the state is one of two; and the row is part of what the
person can download about themselves and goes with their account.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.db.models.user_status import UserStatus
from app.repositories import user_status_repo
from app.schemas.presence import StatusUpdate
from app.services import change_feed, org_presence
from app.services.personal_data import PersonalDataService
from app.services.presence import PresenceService

pytestmark = pytest.mark.anyio

NOW = datetime.now(UTC)


async def _user(db) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db, *members: User) -> Organization:
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=members[0].id,
    )
    db.add(org)
    await db.flush()
    for member in members:
        db.add(
            OrganizationMember(
                id=uuid.uuid4(), organization_id=org.id, user_id=member.id, role="member"
            )
        )
    await db.flush()
    return org


def test_status_debug_output_identifies_the_row_without_the_personal_note() -> None:
    status = UserStatus(
        organization_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        state="away",
        until=NOW + timedelta(hours=1),
        text="At the clinic",
    )
    description = repr(status)
    assert str(status.organization_id) in description
    assert str(status.user_id) in description
    assert "state=away" in description
    assert "At the clinic" not in description


async def test_only_a_changed_status_writes_and_notifies(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _user(db)
    org = await _org(db, user)
    announce = Mock()
    monkeypatch.setattr(change_feed, "announce_presence", announce)
    service = PresenceService(db)
    until = datetime.now(UTC) + timedelta(hours=1)
    for count, status in enumerate(
        (
            StatusUpdate(state="focus", until=until),
            StatusUpdate(state="focus", until=until, text="Planning"),
            StatusUpdate(state="focus", until=until),
            StatusUpdate(state="away", until=until),
            StatusUpdate(state="away", until=until + timedelta(hours=1)),
        ),
        start=1,
    ):
        saved = await service.set_status(org.id, user.id, status)
        assert await service.set_status(org.id, user.id, status) == saved
        assert announce.call_count == count
    await service.clear_status(org.id, user.id)
    await service.clear_status(org.id, user.id)
    assert announce.call_count == 6


async def test_a_second_status_replaces_the_first(db) -> None:
    person = await _user(db)
    org = await _org(db, person)

    await user_status_repo.upsert(
        db,
        organization_id=org.id,
        user_id=person.id,
        state="focus",
        until=NOW + timedelta(hours=1),
        text="Writing the report",
    )
    await user_status_repo.upsert(
        db,
        organization_id=org.id,
        user_id=person.id,
        state="away",
        until=NOW + timedelta(days=2),
        text=None,
    )

    rows = (await db.execute(select(UserStatus))).scalars().all()
    assert [(row.state, row.text) for row in rows] == [("away", None)]


async def test_an_ended_status_and_another_organization_s_are_not_read(db) -> None:
    anna, kacper = await _user(db), await _user(db)
    here = await _org(db, anna, kacper)
    elsewhere = await _org(db, anna, kacper)
    await user_status_repo.upsert(
        db,
        organization_id=here.id,
        user_id=anna.id,
        state="focus",
        until=NOW - timedelta(seconds=1),
        text=None,
    )
    await user_status_repo.upsert(
        db,
        organization_id=elsewhere.id,
        user_id=kacper.id,
        state="away",
        until=NOW + timedelta(days=1),
        text=None,
    )

    current = await user_status_repo.list_current(
        db, organization_id=here.id, user_ids=[anna.id, kacper.id], now=NOW
    )

    assert current == []


async def test_clearing_says_whether_there_was_a_status_to_clear(db) -> None:
    person = await _user(db)
    org = await _org(db, person)
    await user_status_repo.upsert(
        db,
        organization_id=org.id,
        user_id=person.id,
        state="focus",
        until=NOW + timedelta(hours=1),
        text=None,
    )

    removed = await user_status_repo.delete(db, organization_id=org.id, user_id=person.id)
    repeated = await user_status_repo.delete(db, organization_id=org.id, user_id=person.id)
    assert removed
    assert not repeated


async def test_a_state_other_than_focus_or_away_is_refused_by_the_table(db) -> None:
    person = await _user(db)
    org = await _org(db, person)

    with pytest.raises(IntegrityError):
        await user_status_repo.upsert(
            db,
            organization_id=org.id,
            user_id=person.id,
            state="available",
            until=NOW + timedelta(hours=1),
            text=None,
        )


async def test_the_status_goes_with_the_account(db) -> None:
    person, owner = await _user(db), await _user(db)
    org = await _org(db, owner, person)
    await user_status_repo.upsert(
        db,
        organization_id=org.id,
        user_id=person.id,
        state="away",
        until=NOW + timedelta(days=1),
        text="Back on Monday",
    )

    await db.delete(person)
    await db.flush()

    assert (await db.execute(select(UserStatus))).scalars().all() == []


async def test_a_member_s_status_is_what_their_colleagues_see_online_or_not(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    anna, kacper, ola = await _user(db), await _user(db), await _user(db)
    org = await _org(db, anna, kacper, ola)

    async def online(_organization_id: uuid.UUID, user_ids: list[uuid.UUID]) -> set[uuid.UUID]:
        return {kacper.id, ola.id} & set(user_ids)

    monkeypatch.setattr(org_presence, "online", online)
    service = PresenceService(db)
    until = datetime.now(UTC) + timedelta(hours=2)
    # Offline with a status, and online with one: the status shows either way.
    await service.set_status(
        org.id, anna.id, StatusUpdate(state="away", until=until, text="Back at 3")
    )
    await service.set_status(org.id, kacper.id, StatusUpdate(state="focus", until=until))

    read = await service.read(org.id, [anna.id, kacper.id, ola.id])

    assert [(person.user_id, person.state, person.text) for person in read] == [
        (anna.id, "away", "Back at 3"),
        (kacper.id, "focus", None),
        (ola.id, "available", None),
    ]
    assert read[0].until == until


async def test_the_status_is_in_what_the_person_can_download(db) -> None:
    person = await _user(db)
    org = await _org(db, person)
    await user_status_repo.upsert(
        db,
        organization_id=org.id,
        user_id=person.id,
        state="away",
        until=NOW + timedelta(days=1),
        text="At the doctor",
    )

    export = await PersonalDataService(db).export(person.id, actor_user_id=person.id)

    assert [(row["organization_id"], row["state"], row["text"]) for row in export.statuses] == [
        (org.id, "away", "At the doctor")
    ]
