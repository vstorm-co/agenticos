"""What points at a record, listed only as far as its reader may see (#3900 Part 4)."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import NotFoundError
from app.repositories.table_home import ProjectLink
from app.services.authz.types import Credential, Decision, Execution, Principal, Reason
from app.services.virtual_tables import VirtualTableService, linked

pytestmark = pytest.mark.anyio

MODULE = "app.services.virtual_tables.linked"
TABLE, RECORD, ORG = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=ORG,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _columns(*links: uuid.UUID, archived: uuid.UUID | None = None) -> list[dict]:
    title = {"id": str(uuid.uuid4()), "label": "Name", "type": "text"}
    columns = [title]
    for index, link in enumerate(links):
        columns.append(
            {"id": str(link), "label": f"Link {index}", "type": "link", "link_table_id": str(TABLE)}
        )
    if archived is not None:
        columns.append(
            {
                "id": str(archived),
                "label": "Old",
                "type": "link",
                "link_table_id": str(TABLE),
                "archived": True,
            }
        )
    return columns


def _row(column: uuid.UUID, name: str) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), values={str(column): [str(RECORD)], "x": name})


async def _linked_from(tables, rows_by_table, *, readable, projects=()):
    service = VirtualTableService(MagicMock())

    async def records(_db, *, organization_id, table_id, column_ids, record_id, limit):
        return rows_by_table.get(table_id, [])[:limit]

    async def access(_svc, _ctx, _action, target):
        allowed = target.row.id in readable
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)

    with (
        patch.object(
            service, "_load_table", AsyncMock(return_value=SimpleNamespace(id=TABLE, name="Deals"))
        ),
        patch(
            f"{MODULE}.virtual_table_repo.get_record",
            AsyncMock(return_value=SimpleNamespace(id=RECORD)),
        ),
        patch(f"{MODULE}.virtual_table_repo.tables_linking_to", AsyncMock(return_value=tables)),
        patch(f"{MODULE}.virtual_table_repo.records_linking", records),
        patch(f"{MODULE}.AuthorizationService.authorize", access),
        patch(
            f"{MODULE}.table_home_repo.belongings",
            AsyncMock(return_value=({}, {TABLE: list(projects)})),
        ),
        patch("app.repositories.resource_grant_repo.list_shared_ids", AsyncMock(return_value=[])),
    ):
        return await service.linked_from(_ctx(), TABLE, RECORD)


async def test_records_of_readable_tables_link_here_by_their_live_columns():
    first, second, old = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    readable = SimpleNamespace(id=uuid.uuid4(), name="Contacts")
    hidden = SimpleNamespace(id=uuid.uuid4(), name="Payroll")
    only_archived = SimpleNamespace(id=uuid.uuid4(), name="Legacy")
    rows = {readable.id: [_row(second, "Bo"), _row(first, "Ann")]}
    shared = ProjectLink(uuid.uuid4(), ORG, "Launch", "org", None)
    secret = ProjectLink(uuid.uuid4(), ORG, "M&A", "private", None)

    found = await _linked_from(
        [
            (only_archived, _columns(archived=old)),
            (hidden, _columns(first)),
            (readable, _columns(first, second)),
        ],
        rows,
        readable={readable.id, only_archived.id},
        projects=[shared, secret],
    )

    assert [(item.table_name, item.column_label) for item in found.records] == [
        ("Contacts", "Link 1"),
        ("Contacts", "Link 0"),
    ]
    assert found.records[0].title == "Contacts"
    assert [project.name for project in found.projects] == ["Launch"]
    assert found.has_more is False


async def test_the_list_stops_at_its_limit_and_says_so(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(linked, "MAX_LINKED_FROM", 2)
    column = uuid.uuid4()
    one, two = (SimpleNamespace(id=uuid.uuid4(), name=name) for name in ("A", "B"))
    rows = {one.id: [_row(column, "x"), _row(column, "y"), _row(column, "z")]}

    found = await _linked_from(
        [(one, _columns(column)), (two, _columns(column))], rows, readable={one.id, two.id}
    )
    assert (len(found.records), found.has_more) == (2, True)

    rows = {one.id: [_row(column, "x"), _row(column, "y")]}
    found = await _linked_from(
        [(one, _columns(column)), (two, _columns(column))], rows, readable={one.id, two.id}
    )
    assert (len(found.records), found.has_more) == (2, True)


async def test_a_missing_record_links_nothing():
    service = VirtualTableService(MagicMock())
    with (
        patch.object(service, "_load_table", AsyncMock(return_value=SimpleNamespace(id=TABLE))),
        patch(f"{MODULE}.virtual_table_repo.get_record", AsyncMock(return_value=None)),
        pytest.raises(NotFoundError),
    ):
        await service.linked_from(_ctx(), TABLE, RECORD)
