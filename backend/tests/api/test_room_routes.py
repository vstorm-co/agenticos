"""The room routes, through the app (#3902).

`tests/integration/test_rooms.py` proves what each call does to real rows. What
is left is the HTTP layer: that a viewer is refused a new room at the gate, that
each route hands the service the room and person the path names, and that a
removal or a departure answers with no body.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.permissions import OrgRoleName
from app.main import app
from app.repositories import room as room_repo
from app.schemas.conversation import ChatPerson
from app.schemas.room import RoomList, RoomMemberList, RoomMemberRead, RoomRead
from app.services.authz.types import Credential, Execution, Principal
from app.services.room import RoomService

pytestmark = pytest.mark.anyio

ROOM = uuid.uuid4()
PERSON = uuid.uuid4()
_NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
_ROOM = RoomRead(
    id=ROOM,
    name="Launch",
    visibility="open",
    is_archived=False,
    member_count=1,
    my_role="owner",
    created_at=_NOW,
)
_MEMBERS = RoomMemberList(
    items=[
        RoomMemberRead(person=ChatPerson(user_id=PERSON, name="Ada"), role="owner", joined_at=_NOW)
    ],
    total=1,
)


@pytest.fixture(autouse=True)
def _deployment_is_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.maintenance._verdict", AsyncMock(return_value=(False, None)))


def _service() -> MagicMock:
    return MagicMock(
        list_rooms=AsyncMock(return_value=RoomList(items=[_ROOM], total=1)),
        create=AsyncMock(return_value=_ROOM),
        get=AsyncMock(return_value=_ROOM),
        update=AsyncMock(return_value=_ROOM),
        join=AsyncMock(return_value=_ROOM),
        members=AsyncMock(return_value=_MEMBERS),
        add_members=AsyncMock(return_value=_MEMBERS),
        remove_member=AsyncMock(return_value=None),
        leave=AsyncMock(return_value=None),
    )


async def _client(
    role: str, service: RoomService | MagicMock, mock_redis: MagicMock
) -> AsyncIterator[AsyncClient]:
    context = Principal(
        user_id=PERSON,
        organization_id=uuid.uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    async def redis_override() -> MagicMock:
        return mock_redis

    async def service_override() -> RoomService | MagicMock:
        return service

    async def auth_override() -> Principal:
        return context

    app.dependency_overrides[deps.get_redis] = redis_override
    app.dependency_overrides[deps.get_room_service] = service_override
    app.dependency_overrides[deps.get_auth_context] = auth_override
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test/api/v1"
        ) as http:
            yield http
    finally:
        app.dependency_overrides.clear()


@pytest.mark.security
async def test_a_viewer_is_refused_a_new_room_and_still_lists_theirs(
    mock_redis: MagicMock,
) -> None:
    """A viewer put in a room must reach it; only opening one is gated."""
    service = _service()
    async for http in _client(OrgRoleName.VIEWER, service, mock_redis):
        refused = await http.post("/rooms", json={"name": "Launch"})
        for params in ({"limit": 0}, {"limit": 101}, {"skip": -1}, {"skip": 2**31}):
            assert (await http.get("/rooms", params=params)).status_code == 422
        listed = await http.get(
            "/rooms", params={"include_archived": "true", "joined": "true", "skip": 2, "limit": 3}
        )

    assert refused.status_code == 403
    service.create.assert_not_awaited()
    assert listed.status_code == 200
    assert listed.json()["items"][0]["name"] == "Launch"
    service.list_rooms.assert_awaited_once()
    assert service.list_rooms.await_args.kwargs == {
        "include_archived": True,
        "joined": True,
        "skip": 2,
        "limit": 3,
    }


@pytest.mark.security
async def test_disabled_rooms_refuse_the_room_list(
    monkeypatch: pytest.MonkeyPatch, mock_redis: MagicMock
) -> None:
    db = AsyncMock(spec=AsyncSession)
    db.scalar.return_value = False
    listing = AsyncMock(return_value=([], 0))
    monkeypatch.setattr(room_repo, "listing", listing)

    async for http in _client(OrgRoleName.OWNER, RoomService(db), mock_redis):
        response = await http.get("/rooms")

    assert response.status_code == 403, response.text
    listing.assert_not_awaited()


async def test_each_room_route_acts_on_the_room_and_person_its_path_names(
    mock_redis: MagicMock,
) -> None:
    service = _service()
    other = uuid.uuid4()
    async for http in _client(OrgRoleName.MEMBER, service, mock_redis):
        created = await http.post(
            "/rooms", json={"name": "Launch", "visibility": "private", "member_ids": [str(other)]}
        )
        read = await http.get(f"/rooms/{ROOM}")
        changed = await http.patch(f"/rooms/{ROOM}", json={"description": "Ship it"})
        members = await http.get(f"/rooms/{ROOM}/members")
        added = await http.post(f"/rooms/{ROOM}/members", json={"user_ids": [str(other)]})
        removed = await http.delete(f"/rooms/{ROOM}/members/{other}")
        joined = await http.post(f"/rooms/{ROOM}/join")
        left = await http.post(f"/rooms/{ROOM}/leave")

    assert created.status_code == 201
    assert service.create.await_args.args[1].member_ids == [other]
    assert [read.status_code, changed.status_code, joined.status_code] == [200, 200, 200]
    assert service.update.await_args.args[1] == ROOM
    assert service.update.await_args.args[2].model_dump(exclude_unset=True) == {
        "description": "Ship it"
    }
    assert members.json()["items"][0]["person"]["name"] == "Ada"
    assert added.status_code == 200
    assert service.add_members.await_args.args[2].user_ids == [other]
    assert (removed.status_code, removed.content) == (204, b"")
    assert service.remove_member.await_args.args[1:] == (ROOM, other)
    assert (left.status_code, left.content) == (204, b"")
    assert service.leave.await_args.args[1] == ROOM
    assert service.join.await_args.args[1] == ROOM
    assert service.get.await_args.args[1] == ROOM
