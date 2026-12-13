"""A sprint board's summary and burndown, and completing a sprint record by record (#3900)."""

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest

from app.core.exceptions import AuthorizationError, NotFoundError
from app.repositories.virtual_table import CellChange
from app.schemas.table_view import SprintComplete, SprintMove, SprintRef
from app.schemas.virtual_table import RecordRead
from app.services.virtual_tables import sprint as module
from app.services.virtual_tables.exceptions import InvalidQueryError, RevisionConflictError

pytestmark = pytest.mark.anyio

TODO, DONE = str(uuid.uuid4()), str(uuid.uuid4())
LANE, POINTS = uuid.uuid4(), uuid.uuid4()


def _record(lane: str | None, points: object = None) -> RecordRead:
    values: dict[str, object] = {str(POINTS): points}
    if lane is not None:
        values[str(LANE)] = lane
    return RecordRead(
        id=uuid.uuid4(),
        table_id=uuid.uuid4(),
        schema_version=1,
        values=values,
        revision=1,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def _sprint(start: date, end: date) -> SprintRef:
    return SprintRef(record_id=uuid.uuid4(), name="Sprint", start=start, end=end)


def _change(record: RecordRead, at: datetime, before: str | None, after: str | None):
    return CellChange(record_id=record.id, at=at, before=before, after=after)


def test_the_sprint_running_on_a_day_is_the_last_one_started_and_the_next_follows_it():
    early = _sprint(date(2026, 12, 1), date(2026, 12, 14))
    overlapping = _sprint(date(2026, 12, 8), date(2026, 12, 21))
    later = _sprint(date(2026, 12, 22), date(2027, 1, 4))

    assert module._running([early, overlapping, later], date(2026, 12, 10)) == overlapping
    assert module._running([early, later], date(2027, 2, 1)) is None
    assert module._following([early, overlapping, later], date(2026, 12, 21)) == later
    assert module._following([early], date(2026, 12, 21)) is None


def test_a_record_s_lane_at_a_moment_comes_from_its_changes_or_its_lane_now():
    record = _record(DONE)
    moved = datetime(2026, 12, 3, 15, tzinfo=UTC)
    changes = [_change(record, moved, TODO, DONE)]

    assert module._status_at(changes, DONE, datetime(2026, 12, 3, tzinfo=UTC)) == TODO
    assert module._status_at(changes, DONE, datetime(2026, 12, 4, tzinfo=UTC)) == DONE
    assert module._status_at([], DONE, datetime(2026, 12, 1, tzinfo=UTC)) == DONE


def test_overlapping_writes_end_in_the_lane_the_last_revision_set():
    # #3959 review: revision 3's transaction started before revision 2's, so its
    # created_at is earlier; read by time, the record ended up done again.
    record = _record(TODO)
    started = datetime(2026, 12, 3, 10, tzinfo=UTC)
    changes = [
        _change(record, datetime(2026, 12, 3, 10, 5, tzinfo=UTC), TODO, DONE),
        _change(record, started, DONE, TODO),
    ]

    assert module._status_at(changes, TODO, datetime(2026, 12, 4, tzinfo=UTC)) == TODO
    assert module._status_at(changes, TODO, datetime(2026, 12, 3, 9, tzinfo=UTC)) == TODO


def test_points_are_the_sum_column_or_one_per_record():
    assert module._points(_record(TODO, 3), POINTS) == 3.0
    assert module._points(_record(TODO, 2.5), POINTS) == 2.5
    assert module._points(_record(TODO, None), POINTS) == 0.0
    assert module._points(_record(TODO, 3), None) == 1.0


def test_the_burndown_counts_each_day_to_its_midnight_in_the_reader_s_zone():
    sprint = _sprint(date(2026, 12, 1), date(2026, 12, 3))
    early, late, open_ = _record(DONE, 5), _record(DONE, 3), _record(TODO, 2)
    warsaw = ZoneInfo("Europe/Warsaw")
    history = {
        early.id: [_change(early, datetime(2026, 12, 1, 12, tzinfo=UTC), TODO, DONE)],
        # Half past eleven at night UTC on the 1st is already the 2nd in Warsaw.
        late.id: [_change(late, datetime(2026, 12, 1, 23, 30, tzinfo=UTC), TODO, DONE)],
    }

    points = module._burndown(
        [early, late, open_],
        history,
        lane_key=str(LANE),
        done={DONE},
        sum_field=POINTS,
        sprint=sprint,
        on=date(2026, 12, 5),
        zone=warsaw,
    )

    assert [(point.day.day, point.remaining, point.ideal) for point in points] == [
        (1, 5.0, 10.0),
        (2, 2.0, 5.0),
        (3, 2.0, 0.0),
    ]

    def first_day(zone: ZoneInfo) -> list[tuple[float, float]]:
        return [
            (point.remaining, point.ideal)
            for point in module._burndown(
                [late],
                {late.id: history[late.id]},
                lane_key=str(LANE),
                done={DONE},
                sum_field=None,
                sprint=_sprint(date(2026, 12, 1), date(2026, 12, 1)),
                on=date(2026, 12, 1),
                zone=zone,
            )
        ]

    assert first_day(ZoneInfo("UTC")) == [(0.0, 0.0)]
    assert first_day(warsaw) == [(1.0, 0.0)]


def test_an_unknown_time_zone_is_refused():
    assert module._zone("Europe/Warsaw") == ZoneInfo("Europe/Warsaw")
    for name in ("Mars/Olympus", "../etc"):
        with pytest.raises(InvalidQueryError):
            module._zone(name)


def _board() -> module._Board:
    sprint = SimpleNamespace(link_field=uuid.uuid4(), assignee_field=uuid.uuid4())
    return module._Board(
        table=SimpleNamespace(id=uuid.uuid4()),
        columns=[],
        config=SimpleNamespace(),
        kanban=SimpleNamespace(card_sum_field=None, sprint=sprint),
        sprint=sprint,
        group_by=LANE,
        sprints_table=SimpleNamespace(id=uuid.uuid4()),
        sprint_columns=[],
    )  # type: ignore[arg-type]  # a board's parts stand in for the rows they are read from


async def test_completing_moves_each_record_on_its_own_and_reports_the_rest(monkeypatch):
    board = _board()
    leaving, next_ = uuid.uuid4(), uuid.uuid4()
    link = str(board.sprint.link_field)
    records = {
        "moves": {link: [str(leaving)]},
        "stale": {link: [str(leaving)]},
        "elsewhere": {link: [str(next_)]},
        "gone": None,
        "refused": {link: [str(leaving), str(next_)]},
    }
    ids = {name: uuid.uuid4() for name in records}
    by_id = {ids[name]: name for name in records}

    async def get_record(ctx, table_id, record_id):
        values = records[by_id[record_id]]
        if values is None:
            raise NotFoundError(message="Record not found")
        return SimpleNamespace(values=values)

    async def update_record(ctx, table_id, record_id, data):
        name = by_id[record_id]
        if name == "stale":
            raise RevisionConflictError(
                record_id=record_id, expected_revision=data.expected_revision, current_revision=4
            )
        if name == "refused":
            raise AuthorizationError(message="Not yours to change")
        writes.append((name, data.values[link], data.expected_revision))

    writes: list[tuple[str, object, int]] = []
    writer = MagicMock(get_record=get_record, update_record=update_record)
    monkeypatch.setattr(module, "RecordOperations", lambda db: writer)
    service = module.SprintOperations(MagicMock(begin_nested=MagicMock(return_value=_Savepoint())))
    service._board = AsyncMock(return_value=board)
    sprints = {
        leaving: SprintRef(
            record_id=leaving, name="A", start=date(2026, 12, 1), end=date(2026, 12, 14)
        ),
        next_: SprintRef(
            record_id=next_, name="B", start=date(2026, 12, 15), end=date(2026, 12, 28)
        ),
    }
    service._sprint = AsyncMock(side_effect=lambda _ctx, _board, sprint_id: sprints.get(sprint_id))

    result = await service.complete_sprint(
        MagicMock(),
        board.table.id,
        uuid.uuid4(),
        SprintComplete(
            sprint_id=leaving,
            move_to=next_,
            records=[SprintMove(record_id=ids[name], expected_revision=2) for name in records],
        ),
    )

    assert result.moved == [ids["moves"]]
    assert writes == [("moves", [str(next_)], 2)]
    assert {by_id[failure.record_id]: failure.code for failure in result.failed} == {
        "stale": "revision_conflict",
        "elsewhere": "not_in_sprint",
        "gone": "not_found",
        "refused": "refused",
    }


async def test_completing_to_the_backlog_clears_the_link():
    board = _board()
    leaving = uuid.uuid4()
    link = str(board.sprint.link_field)
    writer = MagicMock(
        get_record=AsyncMock(return_value=SimpleNamespace(values={link: [str(leaving)]})),
        update_record=AsyncMock(),
    )
    service = module.SprintOperations(MagicMock(begin_nested=MagicMock(return_value=_Savepoint())))

    refusal = await service._move(
        MagicMock(),
        writer,
        board,
        SprintMove(record_id=uuid.uuid4(), expected_revision=1),
        SprintComplete(
            sprint_id=leaving,
            move_to=None,
            records=[SprintMove(record_id=uuid.uuid4(), expected_revision=1)],
        ),
    )

    assert refusal is None
    assert writer.update_record.await_args.args[3].values == {link: None}


@pytest.mark.parametrize(("sprint", "move_to"), [("other", None), ("a", "a"), ("a", "other")])
async def test_completing_refuses_a_sprint_or_destination_the_board_does_not_have(sprint, move_to):
    a = uuid.uuid4()
    named = {"a": a, "other": uuid.uuid4(), None: None}
    service = module.SprintOperations(MagicMock())
    service._board = AsyncMock(return_value=_board())
    known = {a: SprintRef(record_id=a, name="A", start=date(2026, 12, 1), end=date(2026, 12, 14))}
    service._sprint = AsyncMock(side_effect=lambda _ctx, _board, sprint_id: known.get(sprint_id))

    with pytest.raises(InvalidQueryError):
        await service.complete_sprint(
            MagicMock(),
            uuid.uuid4(),
            uuid.uuid4(),
            SprintComplete(
                sprint_id=named[sprint],
                move_to=named[move_to],
                records=[SprintMove(record_id=uuid.uuid4(), expected_revision=1)],
            ),
        )


class _Savepoint:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> bool:
        return False


def test_a_board_with_no_assignee_column_shares_no_work_out() -> None:
    board = _board()
    board.sprint.assignee_field = None

    assert module.SprintOperations._assignees(board, [_record(TODO, 3)], set()) == []
