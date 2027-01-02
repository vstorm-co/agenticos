"""A person's agenda: their tasks and scheduled agent work in one read (#3904)."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import OrgRoleName
from app.schemas.table_view import CalendarLayerRead
from app.services.authz.types import Credential, Execution, Principal
from app.services.virtual_tables.calendar import agenda_gaps
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.facade import TableViewService

pytestmark = pytest.mark.anyio

_CTX = Principal(
    user_id=uuid.uuid4(),
    organization_id=uuid.uuid4(),
    active_member_role=OrgRoleName.MEMBER,
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)
_START = datetime(2026, 12, 9, tzinfo=UTC)


async def test_the_agenda_is_the_two_layers_a_calendar_reads() -> None:
    tasks = CalendarLayerRead(key="my_tasks", kind="my_tasks", label="My tasks", available=True)
    runs = CalendarLayerRead(key="agent_runs", kind="agent_runs", label="Runs", available=False)
    service = TableViewService(MagicMock())

    with (
        patch.object(service, "_tasks_layer", new=AsyncMock(return_value=tasks)) as read_tasks,
        patch.object(service, "_runs_layer", new=AsyncMock(return_value=runs)),
    ):
        agenda = await service.read_agenda(_CTX, start=_START, end=_START + timedelta(days=1))

    assert agenda.tasks is tasks and agenda.runs is runs
    assert agenda.not_covered == agenda_gaps(tasks, runs)
    window = read_tasks.await_args.args[1]
    assert (window.start, window.end) == (_START, _START + timedelta(days=1))


async def test_more_than_a_week_is_refused() -> None:
    service = TableViewService(MagicMock())

    with (
        patch.object(service, "_tasks_layer") as read_tasks,
        pytest.raises(InvalidQueryError, match="at most 7 days"),
    ):
        await service.read_agenda(_CTX, start=_START, end=_START + timedelta(days=8))

    read_tasks.assert_not_called()


_WARSAW_BACK = (
    datetime.fromisoformat("2026-10-19T00:00:00+02:00"),
    datetime.fromisoformat("2026-10-26T00:00:00+01:00"),
)
_WARSAW_FORWARD = (
    datetime.fromisoformat("2026-03-23T00:00:00+01:00"),
    datetime.fromisoformat("2026-03-30T00:00:00+02:00"),
)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        _WARSAW_BACK,  # 169 hours: the clocks went back
        _WARSAW_FORWARD,  # 167 hours: they went forward
        (_START, _START + timedelta(days=7)),
    ],
    ids=["clocks-back", "clocks-forward", "ordinary"],
)
async def test_a_week_of_local_days_is_a_week_across_a_clock_change(
    start: datetime, end: datetime
) -> None:
    """#3959 review: a Warsaw week ending after the clocks went back was refused."""
    layer = CalendarLayerRead(key="my_tasks", kind="my_tasks", label="My tasks", available=True)
    service = TableViewService(MagicMock())

    with (
        patch.object(service, "_tasks_layer", new=AsyncMock(return_value=layer)) as read_tasks,
        patch.object(service, "_runs_layer", new=AsyncMock(return_value=layer)),
    ):
        await service.read_agenda(_CTX, start=start, end=end)

    window = read_tasks.await_args.args[1]
    assert (window.start, window.end) == (start, end)


async def test_offsets_cannot_stretch_a_week_past_one_clock_change() -> None:
    """Far-apart offsets keep seven days on the clocks but run 26 hours longer."""
    service = TableViewService(MagicMock())
    start = datetime.fromisoformat("2026-12-09T00:00:00+14:00")
    end = datetime.fromisoformat("2026-12-16T00:00:00-12:00")

    with pytest.raises(InvalidQueryError, match="at most 7 days"):
        await service.read_agenda(_CTX, start=start, end=end)


def _layer(*, available: bool = True, capped: bool = False) -> CalendarLayerRead:
    return CalendarLayerRead(
        key="k", kind="my_tasks", label="l", available=available, capped=capped
    )


def test_an_agenda_names_what_it_leaves_out() -> None:
    # #3959 review: a day read from the agenda alone looked complete.
    always = [
        "Meetings: read them from the person's calendar connection.",
        "Open tasks that were due before the range.",
    ]
    assert agenda_gaps(_layer(), _layer()) == always
    assert agenda_gaps(_layer(available=False), _layer(capped=True)) == [
        *always,
        "The person's tasks: they may not be read here.",
        "Some of the scheduled agent runs: more fall in the range than one read lists.",
    ]
