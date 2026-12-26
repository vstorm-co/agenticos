"""The Tables home's list: tabs, what each table belongs to, its last change (#3900).

Against the real database, because the tabs and every per-card fact are SQL:
the scope predicates, the counts over the same filter, the latest record per
table, and the promise that a page costs the same number of queries however
many tables it lists.
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.project_resource import ProjectResource
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.task_board import TaskBoard
from app.db.models.user import User
from app.db.models.virtual_table import VirtualTable, VirtualTableRecord
from app.repositories import resource_grant_repo, virtual_table_repo
from app.schemas.virtual_table import (
    ColumnInput,
    OptionInput,
    TableCreate,
    TableScope,
    TableSort,
)
from app.services.access import PROJECT, TABLE
from app.services.virtual_tables import TableViewService, VirtualTableService, home
from app.services.virtual_tables.templates import TableTemplateService, list_templates
from tests.integration.virtual_table_support import ctx_for, insert_rows, make_org, make_user

pytestmark = pytest.mark.anyio

AGENT_SOURCE = {"kind": "agent", "id": str(uuid.uuid4()), "name": "Scout", "slug": "scout"}


async def _member(db: AsyncSession, org, role: str = "member"):
    user = await make_user(db)
    db.add(OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role=role))
    await db.flush()
    return user


async def _owner(db: AsyncSession, org):
    owner_id = await db.scalar(
        select(Organization.created_by_user_id).where(Organization.id == org.id)
    )
    return await db.get(User, owner_id)


async def _home(db: AsyncSession):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    me = await _member(db, org)
    colleague = await _member(db, org)
    service = VirtualTableService(db)
    mine_ctx, theirs = ctx_for(me, org, "member"), ctx_for(colleague, org, "member")

    mine = await service.create_table(mine_ctx, TableCreate(name="Mine"))
    everyone = await service.create_table(theirs, TableCreate(name="Everyone", visibility="org"))
    shared = await service.create_table(theirs, TableCreate(name="Shared"))
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=me.id,
        resource_type=TABLE.key,
        resource_id=shared.id,
        level=GrantLevel.READ,
    )
    await service.create_table(theirs, TableCreate(name="Hidden"))

    project = Project(
        organization_id=org.id,
        owner_user_id=colleague.id,
        name="Launch",
        visibility=Visibility.ORG.value,
    )
    db.add(project)
    await db.flush()
    db.add(ProjectResource(project_id=project.id, table_id=everyone.id))
    await db.flush()

    await insert_rows(db, mine, [{}, {}])
    await db.execute(
        update(VirtualTableRecord)
        .where(VirtualTableRecord.table_id == mine.id)
        .values(
            updated_source=AGENT_SOURCE,
            updated_at=datetime(2026, 12, 9, 10, tzinfo=UTC),
        )
    )
    return service, mine_ctx, org, {"mine": mine, "everyone": everyone, "shared": shared}


async def test_each_tab_counts_and_lists_what_falls_in_it_for_the_caller(db) -> None:
    service, ctx, _org, _tables = await _home(db)

    listed = await service.list_tables(ctx)
    assert sorted(item.name for item in listed.items) == ["Everyone", "Mine", "Shared"]
    assert listed.scopes.model_dump() == {
        "mine": 1,
        "organization": 1,
        "agents": 1,
        "projects": 1,
        "shared": 1,
    }
    names = {
        scope: [item.name for item in (await service.list_tables(ctx, scope=scope)).items]
        for scope in TableScope
    }
    assert names == {
        TableScope.MINE: ["Mine"],
        TableScope.ORGANIZATION: ["Everyone"],
        TableScope.AGENTS: ["Mine"],
        TableScope.PROJECTS: ["Everyone"],
        TableScope.SHARED: ["Shared"],
    }


async def test_a_card_says_what_it_belongs_to_and_who_changed_it_last(db) -> None:
    service, ctx, _org, tables = await _home(db)

    items = {item.name: item for item in (await service.list_tables(ctx)).items}

    assert items["Mine"].belongs_to.kind == "me"
    assert items["Mine"].record_count == 2
    change = items["Mine"].last_change
    assert change is not None and change.source is not None
    assert (change.source.kind, change.source.name) == ("agent", "Scout")
    # Members have shared access to projects.
    assert (items["Everyone"].belongs_to.kind, items["Everyone"].belongs_to.name) == (
        "project",
        "Launch",
    )
    assert items["Shared"].belongs_to.kind == "person"
    assert items["Shared"].belongs_to.id is not None
    assert items["Shared"].last_change is None
    assert items["Shared"].view_kinds == []


async def test_recent_orders_by_the_latest_change_a_record_write_included(db) -> None:
    service, ctx, _org, tables = await _home(db)
    for name, month in (("mine", 1), ("shared", 3), ("everyone", 6)):
        await db.execute(
            update(VirtualTable)
            .where(VirtualTable.id == tables[name].id)
            .values(created_at=datetime(2026, month, 1, tzinfo=UTC), updated_at=None)
        )

    async def order(sort: TableSort) -> list[str]:
        return [item.name for item in (await service.list_tables(ctx, sort=sort)).items]

    # Mine's table is the oldest, but an agent wrote to its records on 9 December.
    assert await order("last_change") == ["Mine", "Everyone", "Shared"]
    assert await order("updated_at") == ["Everyone", "Shared", "Mine"]
    assert await order("home") == await order("last_change")


@pytest.mark.security
async def test_project_links_on_table_and_record_follow_the_same_grant(db: AsyncSession) -> None:
    service, member, org, tables = await _home(db)
    ctx = AuthContext(
        organization_id=org.id,
        user_id=member.subject_id,
        role=CUSTOM_ROLE,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.TABLES_VIEW, Scope.SHARED), (Perm.PROJECTS_VIEW, Scope.OWN)),
    )
    table = tables["everyone"]
    [record] = await insert_rows(db, table, [{}])
    project_id = await db.scalar(select(Project.id).where(Project.organization_id == org.id))
    assert project_id is not None

    async def card() -> str | None:
        page = await service.list_tables(ctx)
        return next(item.belongs_to.name for item in page.items if item.id == table.id)

    assert await card() != "Launch"
    assert not (await service.linked_from(ctx, table.id, record)).projects
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=ctx.subject_id,
        resource_type=PROJECT.key,
        resource_id=project_id,
        level=GrantLevel.READ,
    )
    assert await card() == "Launch"
    [link] = (await service.linked_from(ctx, table.id, record)).projects
    assert (link.id, link.name) == (project_id, "Launch")


@pytest.mark.security
async def test_a_private_project_is_not_named_to_somebody_who_cannot_open_it(db) -> None:
    service, ctx, _org, tables = await _home(db)
    await db.execute(update(Project).values(visibility=Visibility.PRIVATE.value))

    items = {item.name: item for item in (await service.list_tables(ctx)).items}

    assert items["Everyone"].belongs_to.kind == "person"
    assert items["Everyone"].belongs_to.name != "Launch"


async def test_a_task_board_belongs_to_its_scope(db) -> None:
    service, ctx, org, tables = await _home(db)
    db.add(
        TaskBoard(
            organization_id=org.id,
            scope_kind="private",
            scope_id=ctx.user_id,
            column_ids={},
            status_ids={},
            table_id=tables["shared"].id,
        )
    )
    await db.flush()

    items = {item.name: item for item in (await service.list_tables(ctx)).items}
    assert items["Shared"].belongs_to.kind == "me"

    # Even a renamed, empty board older than every other visible table is
    # first on page one. Other pages and searches keep their normal membership.
    await db.execute(
        update(VirtualTable)
        .where(VirtualTable.id == tables["shared"].id)
        .values(created_at=datetime(2020, 1, 1, tzinfo=UTC), updated_at=None)
    )
    recent = await service.list_tables(ctx, sort="last_change")
    assert recent.items[-1].name == "Shared"
    first = await service.list_tables(ctx, sort="home", limit=1)
    assert first.total == recent.total
    assert [item.name for item in first.items] == ["Shared"]
    rest = await service.list_tables(ctx, sort="home", skip=1)
    assert [item.name for item in rest.items] == [item.name for item in recent.items[:-1]]
    filtered = await service.list_tables(ctx, sort="home", search="Everyone")
    assert [item.name for item in filtered.items] == ["Everyone"]


@pytest.mark.security
async def test_another_organization_s_tables_are_never_counted(db) -> None:
    service, ctx, _org, _tables = await _home(db)
    stranger = await make_user(db)
    elsewhere = await make_org(db, owner=stranger)
    await service.create_table(
        ctx_for(stranger, elsewhere), TableCreate(name="Elsewhere", visibility="org")
    )

    listed = await service.list_tables(ctx)
    assert "Elsewhere" not in {item.name for item in listed.items}
    assert listed.scopes.organization == 1


async def test_a_page_costs_the_same_queries_however_many_tables_it_lists(
    db, engine: AsyncEngine
) -> None:
    service, ctx, _org, _tables = await _home(db)
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        statements.append(statement)

    async def count(*, with_previews: bool = False) -> int:
        statements.clear()
        event.listen(engine.sync_engine, "before_cursor_execute", record)
        try:
            await service.list_tables(ctx, with_previews=with_previews)
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)
        return len(statements)

    # A preview reads records only for a table with a column to show: one query, held to
    # a time limit of its own by a savepoint and three settings around it.
    previewing = 6
    columns = [ColumnInput(label="Supplier", type="text")]
    await service.create_table(ctx, TableCreate(name="Offers", columns=columns))
    few = await count()
    assert await count(with_previews=True) == few + previewing
    for index in range(6):
        await service.create_table(ctx, TableCreate(name=f"More {index}", columns=columns))
    assert await count() == few
    assert await count(with_previews=True) == few + previewing


@pytest.mark.security
async def test_a_card_previews_the_newest_records_of_a_table_the_caller_may_read(db) -> None:
    service, ctx, _org, _tables = await _home(db)
    options = [OptionInput(label="Won", color="green")]
    table = await service.create_table(
        ctx,
        TableCreate(
            name="Offers",
            columns=[
                ColumnInput(label="Supplier", type="text"),
                ColumnInput(label="Owner", type="user"),
                ColumnInput(label="Price", type="number"),
                ColumnInput(label="Status", type="single_select", options=options),
                ColumnInput(label="Notes", type="long_text"),
            ],
        ),
    )
    supplier, _owner, price, status, _notes = table.columns
    won = str(status.options[0].id)
    await insert_rows(
        db,
        table,
        [
            {str(supplier.id): f"Supplier {index}", str(price.id): index + 0.5, str(status.id): won}
            for index in range(4)
        ]
        + [{str(supplier.id): "x" * 500}],
    )

    items = {item.name: item for item in (await service.list_tables(ctx, with_previews=True)).items}
    preview = items["Offers"].preview
    assert preview is not None
    assert [(column.label, column.type) for column in preview.columns] == [
        ("Supplier", "text"),
        ("Price", "number"),
        ("Status", "single_select"),
    ]
    assert [[cell.text for cell in row] for row in preview.rows] == [
        ["x" * 60, None, None],
        ["Supplier 3", "3.5", "Won"],
        ["Supplier 2", "2.5", "Won"],
    ]
    assert preview.rows[1][2].color == "green"
    # Nobody else's table comes with it, and a plain list carries no record at all.
    assert "Hidden" not in items
    assert all(item.preview is None for item in (await service.list_tables(ctx)).items)


@pytest.mark.parametrize(
    "template", ["note", "calendar", "roadmap", "crm", "meeting_notes", "sprint"]
)
async def test_each_template_makes_a_working_table_with_its_views(db, template) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    listed = {item.id: item for item in list_templates().items}[template]

    table = await TableTemplateService(db).create(
        ctx, template, TableCreate(name=f"From {template}", template=template)
    )

    assert [column.label for column in table.columns] == [column.label for column in listed.columns]
    views = (await TableViewService(db).list_views(ctx, table.id)).items
    assert sorted(view.kind for view in views) == sorted(listed.view_kinds)
    assert all(view.visibility == "shared" for view in views)
    default = next(view for view in views if view.id == table.default_view_id)
    assert default.kind == listed.view_kinds[0]


async def test_previews_that_take_too_long_leave_the_list_without_them(db, monkeypatch) -> None:
    """The list still answers, and the limit does not outlive the query it was for."""
    service, ctx, _org, _tables = await _home(db)
    await service.create_table(
        ctx, TableCreate(name="Offers", columns=[ColumnInput(label="Supplier", type="text")])
    )

    async def slow(session, **_asked):
        await session.execute(text("SELECT pg_sleep(5)"))

    monkeypatch.setattr(home, "PREVIEW_TIMEOUT_MS", 20)
    monkeypatch.setattr(home.table_home_repo, "preview_rows", slow)
    before = await virtual_table_repo.statement_timeout(db)

    listed = await service.list_tables(ctx, with_previews=True)

    assert "Offers" in {item.name for item in listed.items}
    assert all(item.preview is None for item in listed.items)
    assert await virtual_table_repo.statement_timeout(db) == before


async def test_a_preview_query_that_fails_otherwise_is_not_hidden(db, monkeypatch) -> None:
    service, ctx, _org, _tables = await _home(db)
    await service.create_table(
        ctx, TableCreate(name="Offers", columns=[ColumnInput(label="Supplier", type="text")])
    )

    async def broken(session, **_asked):
        await session.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(home.table_home_repo, "preview_rows", broken)
    with pytest.raises(DBAPIError):
        await service.list_tables(ctx, with_previews=True)
