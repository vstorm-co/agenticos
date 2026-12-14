"""A sprint board on the real database (#3900): the template, the summary, completing.

Against Postgres because the summary reads the records' status history, the link
filter that finds a sprint's records, and completing writes each record in its own
savepoint, so one that changed since rolls back alone.
"""

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import update

from app.db.models.virtual_table import VirtualTableRecordHistory
from app.schemas.table_view import SprintComplete, SprintMove, TableViewCreate, TableViewUpdate
from app.schemas.virtual_table import RecordCreate, RecordUpdate, TableCreate, TableRead
from app.services.virtual_tables import TableViewService, VirtualTableService
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.templates import TableTemplateService
from tests.integration.virtual_table_support import cid, ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio


def _option(table: TableRead, column: str, label: str) -> str:
    found = next(item for item in table.columns if item.label == column)
    return str(next(option.id for option in found.options if option.label == label))


async def _team(db):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    tables, views = VirtualTableService(db), TableViewService(db)
    work = await TableTemplateService(db).create(
        ctx, "sprint", TableCreate(name="Team", template="sprint")
    )
    link = next(column for column in work.columns if column.label == "Sprint")
    assert link.link_table_id is not None
    sprints = await tables.describe_table(ctx, link.link_table_id)
    assert sprints.name == "Team sprints"

    async def sprint(name: str, start: str, end: str) -> str:
        made = await tables.create_record(
            ctx,
            sprints.id,
            RecordCreate(
                values={
                    cid(sprints, "Name"): name,
                    cid(sprints, "Sprint start"): start,
                    cid(sprints, "Sprint end"): end,
                }
            ),
        )
        return str(made.record.id)

    board = next(
        view for view in (await views.list_views(ctx, work.id)).items if view.name == "Sprint board"
    )
    assert work.default_view_id == board.id
    return owner, ctx, tables, views, work, board, sprint


async def test_the_running_sprint_reads_its_day_points_people_and_burndown(db) -> None:
    owner, ctx, tables, views, work, board, sprint = await _team(db)
    first = await sprint("Sprint 1", "2026-12-01", "2026-12-10")
    second = await sprint("Sprint 2", "2026-12-11", "2026-12-20")
    status, todo = cid(work, "Status"), _option(work, "Status", "To do")
    done = _option(work, "Status", "Done")

    async def item(title: str, points: int, sprint_id: str, **values: object):
        return (
            await tables.create_record(
                ctx,
                work.id,
                RecordCreate(
                    values={
                        cid(work, "Title"): title,
                        cid(work, "Points"): points,
                        cid(work, "Sprint"): [sprint_id],
                        status: todo,
                        **values,
                    }
                ),
            )
        ).record

    finished = await item("Ship", 5, first, **{cid(work, "Assignee"): str(owner.id)})
    still = await item("Polish", 3, first)
    await item("Later", 2, second)
    await tables.update_record(
        ctx,
        work.id,
        finished.id,
        RecordUpdate(values={status: done}, expected_revision=finished.revision),
    )
    # One transaction stamps every row with the same time; move the change to the 3rd.
    await db.execute(
        update(VirtualTableRecordHistory)
        .where(
            VirtualTableRecordHistory.record_id == finished.id,
            VirtualTableRecordHistory.operation == "update",
        )
        .values(created_at=datetime(2026, 12, 3, 12, tzinfo=UTC))
    )
    await db.execute(
        update(VirtualTableRecordHistory)
        .where(
            VirtualTableRecordHistory.table_id == work.id,
            VirtualTableRecordHistory.operation == "create",
        )
        .values(created_at=datetime(2026, 11, 30, tzinfo=UTC))
    )

    read = await views.read_sprint(ctx, work.id, board.id, on=date(2026, 12, 5), time_zone="UTC")

    assert read.sprint is not None and str(read.sprint.record_id) == first
    assert read.sprint.name == "Sprint 1"
    assert read.next_sprint is not None and str(read.next_sprint.record_id) == second
    assert (read.day, read.days, read.unit) == (5, 10, "points")
    assert (read.total, read.done, read.records) == (8, 5, 2)
    assert [(item.record_id, item.revision) for item in read.open_records] == [(still.id, 1)]
    assert [point.remaining for point in read.burndown] == [8, 8, 3, 3, 3]
    assert read.burndown[0].ideal == 8 and read.burndown[-1].day == date(2026, 12, 5)
    assert {(share.user_id, share.total, share.done) for share in read.assignees} == {
        (owner.id, 5, 5),
        (None, 3, 0),
    }

    between = await views.read_sprint(
        ctx, work.id, board.id, on=date(2026, 12, 25), time_zone="UTC"
    )
    assert between.sprint is None and between.next_sprint is None and between.burndown == []


async def test_completing_moves_unfinished_work_and_leaves_what_changed_since(db) -> None:
    _, ctx, tables, views, work, board, sprint = await _team(db)
    first = await sprint("Sprint 1", "2026-12-01", "2026-12-10")
    second = await sprint("Sprint 2", "2026-12-11", "2026-12-20")
    link, title = cid(work, "Sprint"), cid(work, "Title")
    moving = (
        await tables.create_record(
            ctx, work.id, RecordCreate(values={title: "Polish", link: [first]})
        )
    ).record
    racing = (
        await tables.create_record(
            ctx, work.id, RecordCreate(values={title: "Docs", link: [first]})
        )
    ).record
    # Someone edits it after the sprint was read.
    await tables.update_record(
        ctx,
        work.id,
        racing.id,
        RecordUpdate(values={title: "Docs, now"}, expected_revision=racing.revision),
    )

    result = await views.complete_sprint(
        ctx,
        work.id,
        board.id,
        SprintComplete(
            sprint_id=uuid.UUID(first),
            move_to=uuid.UUID(second),
            records=[
                SprintMove(record_id=moving.id, expected_revision=moving.revision),
                SprintMove(record_id=racing.id, expected_revision=racing.revision),
            ],
        ),
    )

    assert result.moved == [moving.id]
    assert [(failure.record_id, failure.code) for failure in result.failed] == [
        (racing.id, "revision_conflict")
    ]
    moved = await tables.get_record(ctx, work.id, moving.id)
    assert moved.values[link] == [second] and moved.revision == moving.revision + 1
    assert (await tables.get_record(ctx, work.id, racing.id)).values[link] == [first]

    back = await views.complete_sprint(
        ctx,
        work.id,
        board.id,
        SprintComplete(
            sprint_id=uuid.UUID(second),
            move_to=None,
            records=[SprintMove(record_id=moving.id, expected_revision=moved.revision)],
        ),
    )
    assert back.moved == [moving.id]
    assert link not in (await tables.get_record(ctx, work.id, moving.id)).values


async def test_a_sprint_board_refuses_dates_that_are_not_the_sprints_own(db) -> None:
    _, ctx, _, views, work, board, _ = await _team(db)
    assert board.config.kanban is not None and board.config.kanban.sprint is not None
    wrong = board.config.kanban.sprint.model_copy(
        update={"start_field": uuid.UUID(cid(work, "Start"))}
    )
    config = board.config.model_copy(
        update={"kanban": board.config.kanban.model_copy(update={"sprint": wrong})}
    )

    with pytest.raises(InvalidQueryError) as refused:
        await views.update_view(ctx, work.id, board.id, TableViewUpdate(config=config))

    assert refused.value.details["fields"][0]["field"] == "config.kanban.sprint.start_field"
    plain = await views.create_view(
        ctx,
        work.id,
        TableViewCreate(
            name="Plain",
            kind="kanban",
            visibility="shared",
            config=board.config.model_copy(update={"kanban": None}),
        ),
    )
    with pytest.raises(InvalidQueryError):
        await views.read_sprint(ctx, work.id, plain.id, on=date(2026, 12, 5), time_zone="UTC")


async def test_unfinished_work_past_the_summary_s_records_is_still_offered(db, monkeypatch) -> None:
    """#3959 review: with the first 500 records done, a 501st open one hid Complete."""
    from app.services.virtual_tables import sprint as sprint_module

    _, ctx, tables, views, work, board, sprint = await _team(db)
    first = await sprint("Sprint 1", "2026-12-01", "2026-12-10")
    status, done = cid(work, "Status"), _option(work, "Status", "Done")
    todo = _option(work, "Status", "To do")

    async def item(title: str, **values: object):
        made = await tables.create_record(
            ctx,
            work.id,
            RecordCreate(
                values={cid(work, "Title"): title, cid(work, "Sprint"): [first], **values}
            ),
        )
        return made.record

    await item("Shipped", **{status: done})
    await item("Also shipped", **{status: done})
    waiting = await item("Waiting", **{status: todo})
    unsorted = await item("No status")
    monkeypatch.setattr(sprint_module, "MAX_SPRINT_RECORDS", 2)

    read = await views.read_sprint(ctx, work.id, board.id, on=date(2026, 12, 5), time_zone="UTC")

    assert read.capped and read.records == 2
    assert {item.record_id for item in read.open_records} == {waiting.id, unsorted.id}
    assert not read.open_capped

    monkeypatch.setattr(sprint_module, "MAX_SPRINT_OPEN", 1)
    capped = await views.read_sprint(ctx, work.id, board.id, on=date(2026, 12, 5), time_zone="UTC")
    assert len(capped.open_records) == 1 and capped.open_capped


async def test_a_record_moved_back_by_an_overlapping_write_burns_down_as_unfinished(db) -> None:
    """#3959 review: `created_at` is the transaction's start, so revision 3 can carry
    an earlier time than revision 2; read by time, the record ended up done."""
    _owner, ctx, tables, views, work, board, sprint = await _team(db)
    first = await sprint("Sprint 1", "2026-12-01", "2026-12-10")
    status = cid(work, "Status")
    todo, done = _option(work, "Status", "To do"), _option(work, "Status", "Done")
    record = (
        await tables.create_record(
            ctx,
            work.id,
            RecordCreate(
                values={
                    cid(work, "Title"): "Ship",
                    cid(work, "Points"): 5,
                    cid(work, "Sprint"): [first],
                    status: todo,
                }
            ),
        )
    ).record
    finished = await tables.update_record(
        ctx, work.id, record.id, RecordUpdate(values={status: done}, expected_revision=1)
    )
    await tables.update_record(
        ctx,
        work.id,
        record.id,
        RecordUpdate(values={status: todo}, expected_revision=finished.record.revision),
    )
    for revision, at in (
        (1, datetime(2026, 11, 30, tzinfo=UTC)),
        (2, datetime(2026, 12, 3, 10, 5, tzinfo=UTC)),
        (3, datetime(2026, 12, 3, 10, tzinfo=UTC)),
    ):
        await db.execute(
            update(VirtualTableRecordHistory)
            .where(
                VirtualTableRecordHistory.record_id == record.id,
                VirtualTableRecordHistory.revision == revision,
            )
            .values(created_at=at)
        )

    read = await views.read_sprint(ctx, work.id, board.id, on=date(2026, 12, 5), time_zone="UTC")

    assert read.done == 0
    assert read.burndown[-1].remaining == 5


async def test_the_running_sprint_is_found_past_a_long_history(db, monkeypatch) -> None:
    """#3959 review: the oldest sprints filled the sample and hid the running one."""
    from app.services.virtual_tables import sprint as sprint_module

    _, ctx, tables, views, work, board, sprint = await _team(db)
    for month in ("09", "10", "11"):
        await sprint(f"Old {month}", f"2026-{month}-01", f"2026-{month}-14")
    running = await sprint("Now", "2026-12-01", "2026-12-14")
    following = await sprint("Next", "2026-12-15", "2026-12-28")
    monkeypatch.setattr(sprint_module, "MAX_SPRINTS", 2)

    read = await views.read_sprint(ctx, work.id, board.id, on=date(2026, 12, 5), time_zone="UTC")

    assert read.sprint is not None and str(read.sprint.record_id) == running
    assert read.next_sprint is not None and str(read.next_sprint.record_id) == following
    done = await views.complete_sprint(
        ctx,
        work.id,
        board.id,
        SprintComplete(
            sprint_id=uuid.UUID(running),
            move_to=uuid.UUID(following),
            records=[SprintMove(record_id=uuid.uuid4(), expected_revision=1)],
        ),
    )
    assert done.moved == [] and [failure.code for failure in done.failed] == ["not_found"]


async def test_a_sprint_whose_dates_are_missing_or_reversed_is_never_the_running_one(db) -> None:
    _, ctx, _, views, work, board, sprint = await _team(db)
    # Ending after the day read, so the query keeps it and only its order refuses it.
    await sprint("Reversed", "2026-12-20", "2026-12-10")
    later = await sprint("Later", "2026-12-11", "2026-12-20")

    read = await views.read_sprint(ctx, work.id, board.id, on=date(2026, 12, 5), time_zone="UTC")

    assert read.sprint is None
    assert read.next_sprint is not None and str(read.next_sprint.record_id) == later


async def test_a_sprint_is_read_only_from_a_sprint_board_whose_sprints_can_be_read(
    db, monkeypatch
) -> None:
    from app.core.exceptions import NotFoundError
    from app.schemas.virtual_table import ColumnInput, SchemaUpdate
    from app.services.virtual_tables import sprint as sprint_module

    _, ctx, tables, views, work, board, _ = await _team(db)
    on = {"on": date(2026, 12, 5), "time_zone": "UTC"}
    grid = await views.create_view(ctx, work.id, TableViewCreate(name="All", kind="table"))
    with pytest.raises(InvalidQueryError, match="not a kanban board"):
        await views.read_sprint(ctx, work.id, grid.id, **on)

    link = next(column for column in work.columns if column.label == "Sprint")
    real = sprint_module.SprintOperations._load_table

    async def hidden(self, ctx_, table_id, permission):
        if table_id == link.link_table_id:
            raise NotFoundError(message="Table not found")
        return await real(self, ctx_, table_id, permission)

    with monkeypatch.context() as patched:
        patched.setattr(sprint_module.SprintOperations, "_load_table", hidden)
        with pytest.raises(InvalidQueryError, match="cannot see the table of sprints"):
            await views.read_sprint(ctx, work.id, board.id, **on)

    sprints = await tables.describe_table(ctx, link.link_table_id)
    retyped = [
        ColumnInput.model_validate(
            column.model_dump(exclude={"revision"})
            | ({"type": "text"} if column.label == "Sprint end" else {})
        )
        for column in sprints.columns
    ]
    await tables.update_schema(
        ctx,
        sprints.id,
        SchemaUpdate(expected_version=sprints.schema_version, columns=retyped),
    )
    with pytest.raises(InvalidQueryError, match="live date columns"):
        await views.read_sprint(ctx, work.id, board.id, **on)
