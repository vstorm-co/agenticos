"""Whose calendar may show them in a meeting, and to whom (#3902).

Which accounts are read is a join of connected accounts with the people who hold
them, so it runs against Postgres. The provider is replaced at
`IntegrationService.run` and Redis by a dictionary; the membership check the
answer goes through is real.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.services import change_feed, meeting_presence
from app.services.calendar_presence import CalendarAccount, CalendarPresenceService
from app.services.integrations.service import IntegrationService
from app.services.presence import PresenceService
from tests.integration.virtual_table_support import make_org, make_user

pytestmark = pytest.mark.anyio

CALENDAR = "https://www.googleapis.com/auth/calendar.readonly"
NOW = datetime.now(UTC).replace(microsecond=0)


class _Values:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(self, key: str, value: str, *, ex: int, get: bool) -> str | None:
        before = self.values.get(key)
        self.values[key] = value
        return before

    async def delete(self, key: str) -> int:
        return 1 if self.values.pop(key, None) is not None else 0

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [self.values.get(key) for key in keys]


@pytest.fixture
def values(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Values]:
    store = _Values()
    client = MagicMock(spec=RedisClient)
    client.raw = store
    meeting_presence.configure(client)
    monkeypatch.setattr(change_feed, "publish", AsyncMock())
    yield store
    meeting_presence.configure(None)


async def _org(db: AsyncSession) -> Organization:
    return await make_org(db, owner=await make_user(db))


async def _member(db: AsyncSession, org: Organization) -> User:
    user = await make_user(db)
    assert user.calendar_presence is False
    user.calendar_presence = True
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    await db.flush()
    return user


async def _account(
    db: AsyncSession,
    user: User,
    org: Organization,
    *,
    provider: str = "google",
    name: str = "Work",
    enabled: bool = True,
    scope: str = "user",
) -> McpConnection:
    account = McpConnection(
        user_id=user.id,
        scope=scope,
        purpose="account",
        name=name,
        catalog_key=provider,
        granted_scopes=[CALENDAR],
        url="https://www.googleapis.com",
        account_source_organization_id=org.id,
        account_email=f"{name.lower()}@example.com",
        auth_token="sealed",
        is_enabled=enabled,
    )
    db.add(account)
    await db.flush()
    return account


async def test_only_people_who_let_their_calendar_show_them_are_read(db: AsyncSession) -> None:
    org = await _org(db)
    anna, switched_off, suspended, disabled = [await _member(db, org) for _ in range(4)]
    switched_off.calendar_presence = False
    suspended.is_active = False
    await _account(db, anna, org)
    await _account(db, anna, org, provider="microsoft", name="Office")
    await _account(db, anna, org, provider="slack", name="Chat")
    await _account(db, switched_off, org)
    await _account(db, suspended, org)
    await _account(db, disabled, org, enabled=False)
    # Connected before accounts named their organization, and never read since.
    unplaced = await _account(db, disabled, org, name="Old")
    unplaced.account_source_organization_id = None
    await db.flush()

    holders = await CalendarPresenceService(db).holders()

    assert [(holder.organization_id, holder.user_id) for holder in holders] == [(org.id, anna.id)]
    assert set(holders[0].accounts) == {
        CalendarAccount(provider="google", name="Work", email="work@example.com"),
        CalendarAccount(provider="microsoft", name="Office", email="office@example.com"),
    }


@pytest.mark.security
async def test_an_account_is_read_in_the_organization_it_was_connected_in(db: AsyncSession) -> None:
    acme, globex = await _org(db), await _org(db)
    anna = await _member(db, acme)
    db.add(OrganizationMember(organization_id=globex.id, user_id=anna.id, role="member"))
    await _account(db, anna, acme)
    await db.flush()

    holders = await CalendarPresenceService(db).holders()

    assert [holder.organization_id for holder in holders] == [acme.id]


@pytest.mark.security
async def test_a_meeting_shows_to_the_organization_and_only_to_it(
    db: AsyncSession, values: _Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    acme, globex = await _org(db), await _org(db)
    anna = await _member(db, acme)
    await _member(db, globex)
    await _account(db, anna, acme)
    ends = NOW + timedelta(minutes=30)
    monkeypatch.setattr(
        IntegrationService,
        "run",
        AsyncMock(
            return_value={
                "calendars": {
                    "primary": {
                        "busy": [
                            {
                                "start": (NOW - timedelta(minutes=5)).isoformat(),
                                "end": ends.isoformat(),
                                # Whatever else a provider sends is never kept.
                                "summary": "Salary review with Piotr",
                            }
                        ]
                    }
                }
            }
        ),
    )
    service = CalendarPresenceService(db)
    [holder] = await service.holders()

    assert await service.read(holder, now=NOW) == "meeting"

    [seen] = await PresenceService(db).read(acme.id, [anna.id])
    assert (seen.state, seen.until) == ("meeting", ends)
    assert await PresenceService(db).read(globex.id, [anna.id]) == []
    assert list(values.values.values()) == [ends.isoformat()]

    anna.calendar_presence = False
    await db.flush()
    [now_seen] = await PresenceService(db).read(acme.id, [anna.id])
    assert now_seen.state == "offline"


async def test_a_person_who_left_the_organization_is_not_shown_in_a_meeting(
    db: AsyncSession, values: _Values
) -> None:
    """The read goes through the person's own authority, which a member who left
    no longer has there: a real refusal, not a stubbed one."""
    org = await _org(db)
    anna = await _member(db, org)
    await _account(db, anna, org)
    values.values[f"presence:meeting:{org.id}:{anna.id}"] = (
        NOW + timedelta(minutes=30)
    ).isoformat()
    service = CalendarPresenceService(db)
    [holder] = await service.holders()
    await db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == org.id, OrganizationMember.user_id == anna.id
        )
    )

    assert await service.read(holder, now=NOW) == "free"

    assert values.values == {}
