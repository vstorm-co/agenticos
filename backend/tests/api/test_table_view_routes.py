"""The Table Views routes, through the app: the wire itself.

`tests/integration/test_table_views.py` proves what the service does against a
database; what is left here is status codes and the request/response shape a
client builds on, the same split `test_virtual_table_routes.py` documents for
its own routes.
"""

import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AlreadyExistsError, NotFoundError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.table_view import (
    AgendaRead,
    CalendarLayerRead,
    CalendarRead,
    SprintCompleteResult,
    SprintMoveFailure,
    SprintRead,
    TableViewList,
    TableViewRead,
    TimelineRead,
)
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

_ORG = uuid.uuid4()
_TABLE = uuid.uuid4()
_VIEW = uuid.uuid4()

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]


def _view() -> TableViewRead:
    return TableViewRead(
        id=_VIEW,
        table_id=_TABLE,
        owner_user_id=uuid.uuid4(),
        name="Board",
        kind="kanban",
        visibility="private",
        config={},
        can_manage=True,
        can_delete=True,
        created_at=datetime(2026, 9, 23, tzinfo=UTC),
    )


@pytest.fixture
def service() -> MagicMock:
    return MagicMock(
        list_views=AsyncMock(return_value=TableViewList(items=[_view()], total=1)),
        create_view=AsyncMock(return_value=_view()),
        get_view=AsyncMock(return_value=_view()),
        update_view=AsyncMock(return_value=_view()),
        delete_view=AsyncMock(return_value=None),
        read_calendar=AsyncMock(
            return_value=CalendarRead(
                view_id=_VIEW,
                date_field=uuid.uuid4(),
                records=[],
                capped=False,
                undated=2,
                layers=[],
            )
        ),
        read_agenda=AsyncMock(
            return_value=AgendaRead(
                tasks=CalendarLayerRead(key="tasks", kind="my_tasks", label="", available=True),
                runs=CalendarLayerRead(key="runs", kind="agent_runs", label="", available=False),
                not_covered=["Meetings"],
            )
        ),
        read_sprint=AsyncMock(
            return_value=SprintRead(
                view_id=_VIEW,
                sprint=None,
                next_sprint=None,
                day=None,
                days=None,
                unit="records",
                total=0,
                done=0,
                records=0,
                open_records=[],
                burndown=[],
                assignees=[],
                capped=False,
            )
        ),
        complete_sprint=AsyncMock(
            return_value=SprintCompleteResult(
                moved=[],
                failed=[
                    SprintMoveFailure(
                        record_id=_VIEW, code="revision_conflict", message="Changed since"
                    )
                ],
            )
        ),
        read_timeline=AsyncMock(
            return_value=TimelineRead(
                view_id=_VIEW, items=[], capped=False, unscheduled=[], unscheduled_total=3
            )
        ),
    )


@pytest.fixture
def client(mock_redis: MagicMock, service: MagicMock) -> AsyncIterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORG,
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
        custom_role_id=None,
        role_perms=None,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_table_view_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _url(suffix: str = "") -> str:
    return f"{settings.API_V1_STR}/tables/{_TABLE}/views{suffix}"


async def test_listing_answers_with_the_callers_views(client, service):
    async with client() as http:
        response = await http.get(_url(), params={"kind": "kanban"})

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert service.list_views.await_args.kwargs == {"kind": "kanban", "skip": 0, "limit": 50}


async def test_listing_is_paged(client, service):
    async with client() as http:
        paged = await http.get(_url(), params={"skip": 50, "limit": 100})
        too_many = await http.get(_url(), params={"limit": 101})

    assert paged.status_code == 200
    assert service.list_views.await_args.kwargs == {"kind": None, "skip": 50, "limit": 100}
    assert too_many.status_code == 422


async def test_creating_a_view_is_a_201(client):
    async with client() as http:
        response = await http.post(_url(), json={"name": "Board", "kind": "kanban"})

    assert response.status_code == 201
    assert response.json()["name"] == "Board"


async def test_getting_updating_and_deleting_one_view(client, service):
    async with client() as http:
        got = await http.get(_url(f"/{_VIEW}"))
        updated = await http.patch(_url(f"/{_VIEW}"), json={"name": "Renamed"})
        deleted = await http.delete(_url(f"/{_VIEW}"))

    assert got.status_code == 200
    assert updated.status_code == 200
    assert deleted.status_code == 204
    assert service.update_view.await_args.args[-1].name == "Renamed"


async def test_a_view_nobody_may_manage_is_a_404(client, service):
    service.update_view.side_effect = NotFoundError(
        message="View not found", details={"view_id": _VIEW}
    )

    async with client() as http:
        response = await http.patch(_url(f"/{_VIEW}"), json={"name": "Nope"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_a_taken_name_is_a_409(client, service):
    service.create_view.side_effect = AlreadyExistsError(
        message="A view named 'Board' already exists.", details={"name": "Board"}
    )

    async with client() as http:
        response = await http.post(_url(), json={"name": "Board", "kind": "table"})

    assert response.status_code == 409


class _CountingLimiter:
    """The shared Redis' fixed-window counter, per key, in memory."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    async def count_in_window(self, key: str, *, ttl: int) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


@pytest.fixture
def limiter(monkeypatch: pytest.MonkeyPatch) -> Iterator[_CountingLimiter]:
    from app.services import rate_limit

    counter = _CountingLimiter()
    monkeypatch.setattr(settings, "RATE_LIMIT_TABLE_WRITES_PER_MINUTE", 3)
    rate_limit.configure(counter)
    yield counter
    rate_limit.configure(None)


@pytest.mark.security
@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("post", "", {"name": "Board", "kind": "kanban"}),
        ("patch", f"/{_VIEW}", {"name": "Renamed"}),
        ("delete", f"/{_VIEW}", None),
    ],
    ids=["create-view", "update-view", "delete-view"],
)
async def test_every_view_write_spends_the_table_write_allowance(
    client, limiter, method, suffix, body
):
    # A saved view is a row a table's members could otherwise create without bound,
    # so it is metered by the same per-member allowance as a record write (#1823).
    async with client() as http:
        answers = [await http.request(method, _url(suffix), json=body) for _ in range(4)]

    assert [a.status_code == 429 for a in answers] == [False, False, False, True]
    assert answers[-1].json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"


@pytest.mark.security
async def test_reading_views_does_not_spend_the_allowance(client, limiter):
    async with client() as http:
        answers = [await http.get(_url()) for _ in range(4)] + [await http.get(_url(f"/{_VIEW}"))]

    assert {a.status_code for a in answers} == {200}
    assert limiter.counts == {}


async def test_a_calendar_reads_its_range_from_the_from_and_to_parameters(client, service):
    async with client() as http:
        answer = await http.get(
            _url(f"/{_VIEW}/calendar"),
            params={"from": "2026-12-01T00:00:00+01:00", "to": "2027-01-01T00:00:00+01:00"},
        )

    assert answer.status_code == 200
    assert answer.json()["undated"] == 2
    kwargs = service.read_calendar.await_args.kwargs
    assert kwargs["start"].isoformat() == "2026-12-01T00:00:00+01:00"
    assert kwargs["end"].isoformat() == "2027-01-01T00:00:00+01:00"


@pytest.mark.parametrize("read", ["calendar", "timeline"])
async def test_the_filters_and_search_on_screen_are_passed_on_in_place_of_the_saved(
    client, service, read
):
    working = json.dumps([{"column_id": str(uuid.uuid4()), "op": "contains", "value": "Acme"}])
    span = {"from": "2026-12-01T00:00:00+01:00", "to": "2026-12-31T00:00:00+01:00"}
    async with client() as http:
        narrowed = await http.get(
            _url(f"/{_VIEW}/{read}"), params={**span, "filters": working, "search": ""}
        )
        saved = await http.get(_url(f"/{_VIEW}/{read}"), params=span)

    assert (narrowed.status_code, saved.status_code) == (200, 200)
    first, second = (call.kwargs for call in getattr(service, f"read_{read}").await_args_list)
    assert (first["filters"], first["search"]) == (working, "")
    assert (second["filters"], second["search"]) == (None, None)


async def test_a_calendar_without_its_range_is_a_422(client, service):
    async with client() as http:
        answer = await http.get(_url(f"/{_VIEW}/calendar"))

    assert answer.status_code == 422
    service.read_calendar.assert_not_awaited()


async def test_a_timeline_reads_its_range_from_the_from_and_to_parameters(client, service):
    async with client() as http:
        answer = await http.get(
            _url(f"/{_VIEW}/timeline"),
            params={"from": "2026-10-01T00:00:00+02:00", "to": "2027-04-01T00:00:00+02:00"},
        )

    assert answer.status_code == 200
    assert answer.json()["unscheduled_total"] == 3
    kwargs = service.read_timeline.await_args.kwargs
    assert kwargs["start"].isoformat() == "2026-10-01T00:00:00+02:00"
    assert kwargs["end"].isoformat() == "2027-04-01T00:00:00+02:00"


async def test_an_agenda_reads_the_caller_s_range(client, service):
    async with client() as http:
        answer = await http.get(
            f"{settings.API_V1_STR}/me/agenda",
            params={"from": "2026-12-09T00:00:00+01:00", "to": "2026-12-10T00:00:00+01:00"},
        )

    assert answer.status_code == 200
    assert answer.json()["runs"]["available"] is False
    kwargs = service.read_agenda.await_args.kwargs
    assert kwargs["start"].isoformat() == "2026-12-09T00:00:00+01:00"
    assert kwargs["end"].isoformat() == "2026-12-10T00:00:00+01:00"


async def test_a_sprint_reads_its_day_in_the_caller_s_time_zone(client, service):
    async with client() as http:
        answer = await http.get(
            _url(f"/{_VIEW}/sprint"), params={"on": "2026-12-09", "time_zone": "Europe/Warsaw"}
        )
        defaulted = await http.get(_url(f"/{_VIEW}/sprint"), params={"on": "2026-12-09"})
        missing = await http.get(_url(f"/{_VIEW}/sprint"))

    assert answer.status_code == 200
    assert answer.json()["sprint"] is None
    kwargs = service.read_sprint.await_args_list[0].kwargs
    assert kwargs["on"].isoformat() == "2026-12-09"
    assert kwargs["time_zone"] == "Europe/Warsaw"
    assert defaulted.status_code == 200
    assert service.read_sprint.await_args_list[1].kwargs["time_zone"] == "UTC"
    assert missing.status_code == 422


async def test_completing_a_sprint_answers_what_moved_and_what_stayed(client, service):
    record = uuid.uuid4()
    async with client() as http:
        answer = await http.post(
            _url(f"/{_VIEW}/sprint/complete"),
            json={
                "sprint_id": str(uuid.uuid4()),
                "move_to": None,
                "records": [{"record_id": str(record), "expected_revision": 3}],
            },
        )
        empty = await http.post(
            _url(f"/{_VIEW}/sprint/complete"),
            json={"sprint_id": str(uuid.uuid4()), "move_to": None, "records": []},
        )

    assert answer.status_code == 200
    assert answer.json()["failed"][0]["code"] == "revision_conflict"
    sent = service.complete_sprint.await_args.args[3]
    assert sent.records[0].record_id == record and sent.move_to is None
    assert empty.status_code == 422
