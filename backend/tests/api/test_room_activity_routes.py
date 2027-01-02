"""The routes for what a room keeps beside its messages, through the app (#3902).

`tests/integration/test_room_activity.py` proves each call against real rows. What is
left is the HTTP layer: that every route hands its service what the path and the body
name, and that a malformed body is refused before the service is asked.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.permissions import AuthContext, OrgRoleName
from app.main import app
from app.schemas.room import RoomRead
from app.schemas.room_activity import RoomActivity, RoomCallRead, RoomCatchUp, RoomSearchResults

pytestmark = pytest.mark.anyio

ROOM, MESSAGE, PERSON = uuid.UUID(int=1), uuid.UUID(int=2), uuid.UUID(int=3)
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
# Fixed, because the paths name the tests and every xdist worker must agree on them.
AT = f"/rooms/{ROOM}"
EMPTY = RoomActivity(pins=[], decisions=[], polls=[], tasks=[], can_edit_tasks=True, scheduled=[])
MISSED = RoomCatchUp(
    since=NOW,
    message_count=0,
    people=[],
    agent_ids=[],
    decisions=[],
    for_you=[],
    files=[],
    polls=[],
    tasks=[],
)
ROOM_READ = RoomRead(
    id=ROOM,
    name="Ada",
    visibility="private",
    is_archived=False,
    member_count=2,
    created_at=NOW,
)


@pytest.fixture
def service() -> MagicMock:
    activity = AsyncMock(return_value=EMPTY)
    return MagicMock(
        read=activity,
        mark=activity,
        unmark=activity,
        start_poll=activity,
        decide=activity,
        start=activity,
        vote=activity,
        close_poll=activity,
        create=activity,
        set_status=activity,
        search=AsyncMock(return_value=RoomSearchResults(items=[], has_more=False)),
        catch_up=AsyncMock(return_value=MISSED),
        schedule=AsyncMock(return_value=[]),
        cancel=AsyncMock(return_value=[]),
        take_notes=AsyncMock(
            return_value=RoomCallRead(id=uuid.uuid4(), started_at=NOW, people=[], notes="x")
        ),
        write_direct=AsyncMock(return_value=ROOM_READ),
        mute=AsyncMock(return_value=ROOM_READ),
    )


@pytest.fixture
async def http(service: MagicMock, mock_redis: MagicMock) -> AsyncIterator[AsyncClient]:
    context = AuthContext(user_id=PERSON, organization_id=uuid.uuid4(), role=OrgRoleName.BUILDER)
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    for provider in (
        deps.get_room_service,
        deps.get_room_activity_service,
        deps.get_room_task_service,
        deps.get_room_schedule_service,
        deps.get_room_call_service,
    ):
        app.dependency_overrides[provider] = lambda: service
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test/api/v1"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("method", "path", "body", "asked", "status"),
    [
        ("GET", f"{AT}/activity", None, "read", 200),
        ("GET", f"{AT}/search?q=budget&skip=30", None, "search", 200),
        ("GET", f"{AT}/catch-up?since=2026-12-22T09:00:00Z", None, "catch_up", 200),
        ("PUT", f"{AT}/messages/{MESSAGE}/marks/pin", {}, "mark", 200),
        ("DELETE", f"{AT}/messages/{MESSAGE}/marks/decision", None, "unmark", 200),
        ("POST", f"{AT}/polls", {"question": "Which?", "options": ["A", "B"]}, "start_poll", 201),
        ("PUT", f"{AT}/polls/{MESSAGE}/vote", {"choices": [0]}, "vote", 200),
        ("POST", f"{AT}/polls/{MESSAGE}/close", None, "close_poll", 200),
        (
            "POST",
            f"{AT}/messages/{MESSAGE}/task",
            {"title": "Do it", "assignee_user_id": str(PERSON)},
            "create",
            201,
        ),
        (
            "POST",
            f"{AT}/tasks",
            {"title": "Do it", "assignee_user_id": str(PERSON)},
            "start",
            201,
        ),
        ("POST", f"{AT}/decisions", {"text": "Ship Friday"}, "decide", 201),
        ("PUT", f"{AT}/tasks/{MESSAGE}/status", {"status": "done"}, "set_status", 200),
        (
            "POST",
            f"{AT}/scheduled",
            {"content": "Hi", "send_at": "2027-01-01T09:00:00Z"},
            "schedule",
            201,
        ),
        ("DELETE", f"{AT}/scheduled/{MESSAGE}", None, "cancel", 200),
        (
            "PUT",
            f"{AT}/call/notes",
            {"notes": "x", "call_id": str(uuid.uuid4())},
            "take_notes",
            200,
        ),
        ("PUT", f"{AT}/muted", {"muted": True}, "mute", 200),
        ("POST", "/rooms/direct", {"user_id": str(PERSON)}, "write_direct", 200),
    ],
)
async def test_each_route_asks_its_service_as_the_caller(
    http: AsyncClient,
    service: MagicMock,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    asked: str,
    status: int,
) -> None:
    answer = await http.request(method, path, json=body)
    assert answer.status_code == status, answer.text
    call = getattr(service, asked).await_args
    assert call.args[0].user_id == PERSON
    if path.startswith(AT):
        assert call.args[1] == ROOM
    if str(MESSAGE) in path:
        assert call.args[2] == MESSAGE


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (f"{AT}/polls", {"question": "Which?", "options": ["Same", "same"]}),
        (f"{AT}/polls", {"question": "Which?", "options": ["One"]}),
        (f"{AT}/messages/{MESSAGE}/task", {"title": "Nobody has it"}),
        (f"{AT}/decisions", {"text": "  "}),
        (
            f"{AT}/messages/{MESSAGE}/task",
            {
                "title": "Two have it",
                "assignee_user_id": str(PERSON),
                "assignee_agent_id": str(PERSON),
            },
        ),
        (f"{AT}/scheduled", {"content": "No zone", "send_at": "2027-01-01T09:00:00"}),
    ],
)
async def test_a_body_that_means_nothing_is_refused(
    http: AsyncClient, path: str, body: dict[str, Any]
) -> None:
    assert (await http.post(path, json=body)).status_code == 422
