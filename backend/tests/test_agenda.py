"""A person's agenda: their tasks and scheduled agent work in one read (#3904)."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import AuthContext, OrgRoleName
from app.schemas.table_view import CalendarLayerRead
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.facade import TableViewService

pytestmark = pytest.mark.anyio

_CTX = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.MEMBER)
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
