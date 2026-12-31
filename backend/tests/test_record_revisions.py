"""A record's history on its page, and restoring an earlier revision (#3900 Part 4)."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import BadRequestError, NotFoundError
from app.schemas.virtual_table import ColumnDef, RecordRestore
from app.services.authz.types import Credential, Execution, Principal
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.exceptions import RevisionConflictError

pytestmark = pytest.mark.anyio

ME = uuid.uuid4()
AT = datetime(2026, 12, 9, tzinfo=UTC)
REPO = "app.services.virtual_tables.revisions.virtual_table_repo"
NAMES = "app.services.virtual_tables.revisions.table_home_repo.owner_names"
TITLE, NOTES, TOTAL, OLD = (str(uuid.uuid4()) for _ in range(4))
SCOUT = {"kind": "agent", "id": str(uuid.uuid4()), "name": "Scout", "slug": "scout"}


def _ctx() -> Principal:
    return Principal(
        user_id=ME,
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _row(revision: int, operation: str = "update", **fields) -> SimpleNamespace:
    return SimpleNamespace(
        revision=revision,
        operation=operation,
        created_at=AT,
        actor_user_id=fields.get("actor"),
        source=fields.get("source"),
        before=fields.get("before"),
        after=fields.get("after"),
    )


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> VirtualTableService:
    service = VirtualTableService(MagicMock())
    monkeypatch.setattr(
        service, "_load_table", AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
    )
    monkeypatch.setattr(
        service,
        "_columns",
        AsyncMock(
            return_value=[
                ColumnDef(id=uuid.UUID(TITLE), label="Title", type="text"),
                ColumnDef(id=uuid.UUID(NOTES), label="Notes", type="long_text"),
                ColumnDef(id=uuid.UUID(TOTAL), label="Total", type="formula", formula="1"),
                ColumnDef(id=uuid.UUID(OLD), label="Old", type="text", archived=True),
            ]
        ),
    )
    monkeypatch.setattr(service, "update_record", AsyncMock(return_value="written"))
    return service


async def test_each_change_names_who_made_it_a_member_for_rows_from_before_sources(service):
    member = uuid.uuid4()
    rows = [
        _row(3, source=SCOUT, before={TITLE: "a"}, after={TITLE: "b"}),
        _row(2, actor=member, before={}, after={NOTES: "n"}),
        _row(1, "create", source={"kind": "nonsense"}, after={TITLE: "a"}),
    ]
    with (
        patch(f"{REPO}.get_record", AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))),
        patch(f"{REPO}.record_history", AsyncMock(return_value=rows)) as history,
        patch(NAMES, AsyncMock(return_value={member: "Ada"})),
    ):
        listed = await service.list_revisions(_ctx(), uuid.uuid4(), uuid.uuid4(), limit=2)

    assert history.await_args is not None and history.await_args.kwargs["limit"] == 3
    assert listed.has_more is True
    assert [item.revision for item in listed.items] == [3, 2]
    first, second = listed.items
    assert first.actor is not None and (first.actor.kind, first.actor.name) == ("agent", "Scout")
    assert second.actor is not None and (second.actor.kind, second.actor.name) == ("user", "Ada")
    assert (second.operation, second.before, second.after) == ("update", {}, {NOTES: "n"})


async def test_a_change_from_an_unknown_source_and_no_member_names_nobody(service):
    rows = [_row(1, "create", source={"kind": "nonsense"}, after={TITLE: "a"})]
    with (
        patch(f"{REPO}.get_record", AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))),
        patch(f"{REPO}.record_history", AsyncMock(return_value=rows)),
        patch(NAMES, AsyncMock(return_value={})),
    ):
        listed = await service.list_revisions(_ctx(), uuid.uuid4(), uuid.uuid4())

    assert (listed.items[0].operation, listed.items[0].actor, listed.has_more) == (
        "create",
        None,
        False,
    )


async def test_a_missing_record_has_no_history(service):
    with (
        patch(f"{REPO}.get_record", AsyncMock(return_value=None)),
        pytest.raises(NotFoundError),
    ):
        await service.list_revisions(_ctx(), uuid.uuid4(), uuid.uuid4())


def _record(revision: int, values: dict) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), revision=revision, values=values)


def _schema(at: datetime, **types: str) -> SimpleNamespace:
    ids = {"title": TITLE, "notes": NOTES, "total": TOTAL, "old": OLD}
    columns = {"title": "text", "notes": "long_text", "total": "formula", "old": "text"} | types
    return SimpleNamespace(
        created_at=at, columns=[{"id": ids[name], "type": kind} for name, kind in columns.items()]
    )


async def _restore(
    service,
    record,
    later,
    *,
    revision: int,
    expected: int,
    schemas=None,
    written="update",
    written_before=None,
    written_after=None,
    earlier=(),
):
    """Restore `revision`, whose own history row is written at `AT` like every later one.

    `earlier` are the revisions the same conversion wrote before it."""
    own = _row(revision, written, before=written_before, after=written_after)
    with (
        patch(f"{REPO}.get_record", AsyncMock(return_value=record)),
        patch(f"{REPO}.conversion_revisions", AsyncMock(return_value=list(earlier))),
        patch(f"{REPO}.record_history", AsyncMock(return_value=[*later, own])),
        patch(
            f"{REPO}.list_schema_versions",
            AsyncMock(return_value=schemas or [_schema(AT - timedelta(days=1))]),
        ),
    ):
        result = await service.restore_revision(
            _ctx(), uuid.uuid4(), record.id, revision, RecordRestore(expected_revision=expected)
        )
    return result


async def test_restoring_undoes_every_later_change_of_the_cells_that_hold_data(service):
    record = _record(4, {TITLE: "now", NOTES: "added later", TOTAL: 9, OLD: "kept", "gone": None})
    later = [
        _row(4, before={TITLE: "middle", OLD: "x"}, after={TITLE: "now", OLD: "kept"}),
        _row(3, before={}, after={NOTES: "added later"}),
        _row(2, before={TITLE: "first"}, after={TITLE: "middle"}),
    ]

    result = await _restore(service, record, later, revision=1, expected=4)

    assert result == "written"
    sent = service.update_record.await_args
    assert sent is not None
    update = sent.args[3]
    assert update.expected_revision == 4
    # A cell empty at revision 1 is cleared; computed and archived columns are left alone.
    assert update.values == {TITLE: "first", NOTES: None}
    # The schema is held from the first read to the write.
    assert service._load_table.await_args.kwargs == {"share": True}


async def test_restore_refuses_a_stale_read_a_current_revision_and_a_gap_in_history(service):
    record = _record(4, {TITLE: "now"})
    with pytest.raises(RevisionConflictError):
        await _restore(service, record, [], revision=1, expected=3)
    with pytest.raises(BadRequestError, match="earlier"):
        await _restore(service, record, [], revision=4, expected=4)
    with pytest.raises(BadRequestError, match="no longer reaches"):
        await _restore(service, record, [_row(4), _row(2)], revision=1, expected=4)


async def test_restore_refuses_to_reach_back_across_a_column_s_type_change(service):
    # Codex on #3959: a select converted to text recorded the option's id before
    # and its label after, and a restore put the id back into the text column.
    # The select was cleared before it became text, so the change rewrote nothing
    # here and left no retype row: the schema still tells.
    record = _record(3, {NOTES: "b"})
    later = [
        _row(3, before={TITLE: "8d0c-option-id"}, after={}),
        _row(2, before={NOTES: "a"}, after={NOTES: "b"}),
    ]
    schemas = [
        _schema(AT - timedelta(days=1), title="single_select"),
        _schema(AT + timedelta(hours=1)),
    ]
    with pytest.raises(BadRequestError, match="changed type") as refused:
        await _restore(service, record, later, revision=1, expected=3, schemas=schemas)
    assert refused.value.details == {"revision": 1, "columns": ["Title"]}
    service.update_record.assert_not_called()


async def test_a_revision_a_conversion_wrote_restores_into_the_type_it_made(service):
    # Codex on #3959: a select made text at revision 2, the text edited at 3; the
    # conversion's own revision is stamped before the schema it publishes, and
    # restoring it was refused as if it held the option's id.
    record = _record(3, {TITLE: "Lead, edited"})
    later = [_row(3, before={TITLE: "Lead"}, after={TITLE: "Lead, edited"})]
    schemas = [
        _schema(AT - timedelta(days=1), title="single_select"),
        _schema(AT + timedelta(seconds=1)),
    ]
    await _restore(
        service,
        record,
        later,
        revision=2,
        expected=3,
        schemas=schemas,
        written="retype",
        written_before={TITLE: "8d0c-option-id"},
        written_after={TITLE: "Lead"},
    )
    sent = service.update_record.await_args
    assert sent is not None and sent.args[3].values == {TITLE: "Lead"}


async def test_a_conversion_s_revision_holds_only_its_own_column_converted(service):
    # Codex on #3959: one change made two selects text, a revision for each; the
    # first of them still holds the second column's option id, which a restore
    # must not put back into the text the second conversion wrote.
    later = [
        _row(4, before={TITLE: "Lead"}, after={TITLE: "Lead, edited"}),
        _row(3, "retype", before={NOTES: "8d0c-option-id"}, after={NOTES: "Warm"}),
    ]
    record = _record(4, {TITLE: "Lead, edited", NOTES: "Warm"})
    schemas = [
        _schema(AT - timedelta(days=1), title="single_select", notes="single_select"),
        _schema(AT + timedelta(seconds=1)),
    ]
    with pytest.raises(BadRequestError, match="changed type") as refused:
        await _restore(
            service,
            record,
            later,
            revision=2,
            expected=4,
            schemas=schemas,
            written="retype",
            written_before={TITLE: "8d0c-title-option"},
            written_after={TITLE: "Lead"},
        )
    assert refused.value.details == {"revision": 2, "columns": ["Notes"]}


async def test_a_conversion_s_later_revision_holds_its_earlier_columns_converted(service):
    # Codex on #3959: one change made two selects text, Title at revision 2 and
    # Notes at 3. Revision 3 holds Title as text already; restoring it after Title
    # was edited was refused as if Title still held an option id.
    later = [_row(4, before={TITLE: "Lead"}, after={TITLE: "Lead, edited"})]
    record = _record(4, {TITLE: "Lead, edited", NOTES: "Warm"})
    schemas = [
        _schema(AT - timedelta(days=1), title="single_select", notes="single_select"),
        _schema(AT + timedelta(seconds=1)),
    ]
    await _restore(
        service,
        record,
        later,
        revision=3,
        expected=4,
        schemas=schemas,
        written="retype",
        written_before={NOTES: "8d0c-option-id"},
        written_after={NOTES: "Warm"},
        earlier=[_row(2, "retype", before={TITLE: "8d0c-title-option"}, after={TITLE: "Lead"})],
    )
    sent = service.update_record.await_args
    assert sent is not None and sent.args[3].values == {TITLE: "Lead"}


async def test_a_conversion_s_revision_still_refuses_a_later_type_change(service):
    record = _record(3, {TITLE: "Lead, edited"})
    later = [_row(3, before={TITLE: "Lead"}, after={TITLE: "Lead, edited"})]
    schemas = [
        _schema(AT - timedelta(days=1), title="single_select"),
        _schema(AT + timedelta(seconds=1)),
        _schema(AT + timedelta(hours=1), title="single_select"),
    ]
    with pytest.raises(BadRequestError, match="changed type"):
        await _restore(
            service,
            record,
            later,
            revision=2,
            expected=3,
            schemas=schemas,
            written="retype",
            written_before={TITLE: "8d0c-option-id"},
            written_after={TITLE: "Lead"},
        )


async def test_a_type_change_before_the_revision_does_not_stop_its_restore(service):
    record = _record(2, {TITLE: "now"})
    schemas = [
        _schema(AT - timedelta(days=2), title="single_select"),
        _schema(AT - timedelta(days=1)),
    ]
    later = [_row(2, before={TITLE: "first"}, after={TITLE: "now"})]
    await _restore(service, record, later, revision=1, expected=2, schemas=schemas)
    sent = service.update_record.await_args
    assert sent is not None and sent.args[3].values == {TITLE: "first"}


async def test_a_type_change_of_a_column_a_restore_leaves_alone_does_not_stop_it(service):
    record = _record(3, {TITLE: "now", OLD: "kept"})
    later = [
        _row(3, "retype", before={OLD: "8d0c-option-id"}, after={OLD: "kept"}),
        _row(2, before={TITLE: "first"}, after={TITLE: "now"}),
    ]
    schemas = [
        _schema(AT - timedelta(days=1), old="single_select"),
        _schema(AT + timedelta(hours=1)),
    ]
    await _restore(service, record, later, revision=1, expected=3, schemas=schemas)
    sent = service.update_record.await_args
    assert sent is not None
    assert sent.args[3].values == {TITLE: "first"}


async def test_a_retyped_column_the_restore_does_not_change_does_not_stop_it(service):
    # Codex on #3959: a select that was always empty here, later made text, does
    # not stop putting back an unrelated cell.
    record = _record(2, {NOTES: "b"})
    later = [_row(2, before={NOTES: "a"}, after={NOTES: "b"})]
    schemas = [
        _schema(AT - timedelta(days=1), title="single_select"),
        _schema(AT + timedelta(hours=1)),
    ]
    await _restore(service, record, later, revision=1, expected=2, schemas=schemas)
    sent = service.update_record.await_args
    assert sent is not None and sent.args[3].values == {NOTES: "a"}


def test_a_type_change_s_old_values_read_through_the_column_as_it_was() -> None:
    from app.services.virtual_tables.revisions import _as_it_read

    def version(at: datetime, *columns: dict) -> SimpleNamespace:
        return SimpleNamespace(created_at=at, columns=list(columns))

    title = {"id": TITLE, "label": "Title", "type": "text"}
    notes = {"id": NOTES, "label": "Notes", "type": "text"}
    # A definition no longer valid as a column reads its value as plain text.
    broken = {"id": OLD, "label": "", "type": "text"}
    before = {TITLE: "true", NOTES: None, OLD: 7, TOTAL: "kept"}
    versions = [
        version(AT - timedelta(hours=1), title, notes, broken),
        version(
            AT,
            {**title, "type": "boolean"},
            {**notes, "type": "long_text"},
            {**broken, "label": "Old", "type": "integer"},
        ),
    ]

    assert _as_it_read(before, versions, AT) == {TITLE: "true", OLD: "7"}
    assert _as_it_read(before, versions[:1], AT) == {}
