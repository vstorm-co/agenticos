"""`home_facts`: what each card of the Tables home says it belongs to (#3900)."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.repositories.table_home import Belonging, LastChange, ProjectLink
from app.services.virtual_tables.home import home_facts, previews
from app.services.virtual_tables.templates import _TEMPLATES, list_templates

pytestmark = pytest.mark.anyio

ME, SOMEONE, PROJECT, ORG = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
AT = datetime(2026, 12, 9, tzinfo=UTC)


def _table(owner: uuid.UUID | None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), owner_user_id=owner)


async def _facts(
    tables,
    *,
    boards=None,
    projects=None,
    changes=None,
    granted=None,
    key_scopes=None,
    project_scope: Scope = Scope.SHARED,
):
    repo = "app.services.virtual_tables.home.table_home_repo"
    ctx = AuthContext(
        user_id=ME,
        organization_id=ORG,
        role=CUSTOM_ROLE,
        key_scopes=key_scopes,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.TABLES_VIEW, Scope.SHARED), (Perm.PROJECTS_VIEW, project_scope)),
    )
    with (
        patch(f"{repo}.belongings", AsyncMock(return_value=(boards or {}, projects or {}))),
        patch(f"{repo}.view_kinds", AsyncMock(return_value={})),
        patch(f"{repo}.last_changes", AsyncMock(return_value=changes or {})),
        patch(f"{repo}.owner_names", AsyncMock(return_value={SOMEONE: "Ada"})) as names,
        patch(
            "app.repositories.resource_grant_repo.list_shared_ids",
            AsyncMock(return_value=granted or []),
        ),
    ):
        facts = await home_facts(MagicMock(), ctx, tables)
    assert names.await_args is not None
    return facts, names.await_args.kwargs["user_ids"]


async def test_another_person_s_private_board_names_them_and_a_table_without_owner_is_the_org_s():
    board, orphan, theirs = _table(SOMEONE), _table(None), _table(SOMEONE)
    facts, asked = await _facts(
        [board, orphan, theirs], boards={board.id: Belonging("private", SOMEONE, None)}
    )
    assert facts[theirs.id].belongs_to.name == "Ada"
    assert facts[board.id].belongs_to.model_dump() == {
        "kind": "person",
        "id": SOMEONE,
        "name": "Ada",
    }
    assert facts[orphan.id].belongs_to.kind == "organization"
    assert asked == [SOMEONE]


async def test_a_role_that_sees_every_project_is_told_any_project_s_name():
    table = _table(SOMEONE)
    link = ProjectLink(PROJECT, ORG, "Launch", "private", SOMEONE)
    facts, _ = await _facts([table], projects={table.id: [link]}, project_scope=Scope.ALL)
    assert facts[table.id].belongs_to.name == "Launch"


@pytest.mark.security
@pytest.mark.parametrize(
    ("scope", "visibility", "owner", "granted", "visible"),
    [
        (Scope.OWN, "org", SOMEONE, [], False),
        (Scope.OWN, "private", ME, [], True),
        (Scope.OWN, "org", SOMEONE, [PROJECT], True),
        (Scope.SHARED, "org", SOMEONE, [], True),
        (Scope.SHARED, "team", SOMEONE, [], False),
        (Scope.TEAM, "team", SOMEONE, [], True),
    ],
)
async def test_the_project_name_and_id_follow_the_readers_scope_and_grants(
    scope: Scope,
    visibility: str,
    owner: uuid.UUID,
    granted: list[uuid.UUID],
    visible: bool,
) -> None:
    table = _table(ME)
    link = ProjectLink(PROJECT, ORG, "Launch", visibility, owner)
    facts, _ = await _facts(
        [table], projects={table.id: [link]}, granted=granted, project_scope=scope
    )
    belonging = facts[table.id].belongs_to
    assert (belonging.id, belonging.name) == ((PROJECT, "Launch") if visible else (None, None))


async def test_a_key_without_projects_view_is_told_no_project_not_even_its_own():
    """Codex on #3959: `tables:view` alone does not reveal the issuer's private project."""
    table = _table(ME)
    link = ProjectLink(PROJECT, ORG, "Launch", "private", ME)
    facts, _ = await _facts(
        [table],
        projects={table.id: [link]},
        granted=[PROJECT],
        key_scopes=frozenset({Perm.TABLES_VIEW}),
    )
    assert facts[table.id].belongs_to.name != "Launch"


async def test_a_granted_private_project_is_named_and_a_broken_source_names_nobody():
    table = _table(ME)
    link = ProjectLink(PROJECT, ORG, "Launch", "private", SOMEONE)
    facts, _ = await _facts(
        [table],
        projects={table.id: [link]},
        granted=[PROJECT],
        changes={table.id: LastChange(AT, {"kind": "robot"})},
    )
    assert facts[table.id].belongs_to.name == "Launch"
    change = facts[table.id].last_change
    assert change is not None and change.at == AT and change.source is None


async def test_my_own_table_and_board_are_mine_and_an_agent_s_board_names_the_agent():
    mine, my_board, agents = _table(ME), _table(SOMEONE), _table(SOMEONE)
    agent = uuid.uuid4()
    facts, asked = await _facts(
        [mine, my_board, agents],
        boards={
            my_board.id: Belonging("private", ME, None),
            agents.id: Belonging("agent", agent, "Scout"),
        },
        changes={mine.id: LastChange(AT, None)},
    )
    assert facts[mine.id].belongs_to.kind == "me"
    assert facts[my_board.id].belongs_to.kind == "me"
    assert facts[agents.id].belongs_to.model_dump() == {
        "kind": "agent",
        "id": agent,
        "name": "Scout",
    }
    change = facts[mine.id].last_change
    assert change is not None and change.source is None
    assert asked == [SOMEONE]


@pytest.mark.parametrize("template", sorted(_TEMPLATES))
def test_a_template_s_views_name_only_its_own_columns(template) -> None:
    chosen = _TEMPLATES[template]
    companion = chosen.companion.columns if chosen.companion is not None else []
    labels = [column.label for column in [*chosen.columns, *companion]]
    assert len(labels) == len(set(labels))
    ids = {label: uuid.uuid4() for label in labels}
    for column in [*chosen.columns, *companion]:
        ids.update({f"{column.label}/{option.label}": uuid.uuid4() for option in column.options})
    views = chosen.views(ids)
    assert tuple(view.kind for view in views) == chosen.view_kinds
    named: set[object] = set()
    for view in views:
        named.add(view.config.group_by)
        named.update(clause.column_id for clause in view.config.filters)
        kanban = view.config.kanban
        sprint = kanban.sprint if kanban is not None else None
        for config in (view.config.calendar, view.config.timeline, kanban, sprint):
            if config is not None:
                for value in config.model_dump().values():
                    if isinstance(value, list):
                        named.update(value)
                    elif not isinstance(value, dict):
                        named.add(value)
    assert {value for value in named if isinstance(value, uuid.UUID)} <= set(ids.values())
    if chosen.companion is not None:
        mine = {label: ids[label] for label in labels}
        assert tuple(view.kind for view in chosen.companion.views(mine)) == (
            chosen.companion.view_kinds
        )


def test_the_template_list_says_what_each_makes() -> None:
    listed = {item.id: item for item in list_templates().items}
    assert listed["roadmap"].view_kinds == ["timeline", "kanban"]
    assert [column.type for column in listed["note"].columns] == [
        "text",
        "multi_select",
        "rich_text",
    ]
    assert listed["note"].companion is None
    sprints = listed["sprint"].companion
    assert sprints is not None and sprints.name_suffix == "sprints"
    assert [column.label for column in sprints.columns][:3] == [
        "Name",
        "Sprint start",
        "Sprint end",
    ]


async def test_a_template_saves_its_views_on_the_new_columns_and_defaults_to_the_first():
    from app.schemas.virtual_table import TableCreate
    from app.services.virtual_tables.templates import TableTemplateService

    service = TableTemplateService(MagicMock())
    columns = [
        SimpleNamespace(label=column.label, id=uuid.uuid4(), options=[])
        for column in _TEMPLATES["crm"].columns
    ]
    table = SimpleNamespace(id=uuid.uuid4(), columns=columns)
    first, second = SimpleNamespace(id=uuid.uuid4()), SimpleNamespace(id=uuid.uuid4())
    service.tables = MagicMock(
        create_table=AsyncMock(return_value=table),
        update_table=AsyncMock(),
        describe_table=AsyncMock(return_value="described"),
    )
    service.views = MagicMock(create_view=AsyncMock(side_effect=[first, second]))
    ctx = AuthContext(user_id=ME, organization_id=uuid.uuid4(), role="owner")

    made = await service.create(ctx, "crm", TableCreate(name="Deals", template="crm"))

    assert made == "described"
    sent = service.tables.create_table.await_args.args[1]
    assert sent.template is None and sent.columns[0].label == "Company"
    stage = next(column.id for column in columns if column.label == "Stage")
    assert service.views.create_view.await_args_list[0].args[2].config.group_by == stage
    assert service.tables.update_table.await_args.args[2].default_view_id == first.id


def _made(columns):
    """A created table as the template service reads it: ids for its columns and options."""
    return SimpleNamespace(
        id=uuid.uuid4(),
        columns=[
            SimpleNamespace(
                label=column.label,
                id=uuid.uuid4(),
                options=[
                    SimpleNamespace(label=option.label, id=uuid.uuid4())
                    for option in column.options
                ],
            )
            for column in columns
        ],
    )


def _sprint_service(templates, sprints, work):
    service = templates.TableTemplateService(MagicMock())
    service.tables = MagicMock(
        db="db",
        create_table=AsyncMock(side_effect=[sprints, work]),
        update_table=AsyncMock(),
        describe_table=AsyncMock(return_value="described"),
    )
    service.views = MagicMock(
        create_view=AsyncMock(side_effect=lambda *_: SimpleNamespace(id=uuid.uuid4()))
    )
    return service


async def test_a_sprint_template_makes_its_sprints_first_under_a_free_name(monkeypatch):
    from app.schemas.virtual_table import TableCreate
    from app.services.virtual_tables import templates

    sprints = _made(_TEMPLATES["sprint"].companion.columns)
    work = _made(_TEMPLATES["sprint"].columns)
    service = _sprint_service(templates, sprints, work)
    taken = AsyncMock(side_effect=[object(), object(), None])
    monkeypatch.setattr(templates.virtual_table_repo, "get_live_table_by_name", taken)
    ctx = AuthContext(user_id=ME, organization_id=uuid.uuid4(), role="owner")

    assert await service.create(ctx, "sprint", TableCreate(name="Team", template="sprint")) == (
        "described"
    )

    first, second = (call.args[1] for call in service.tables.create_table.await_args_list)
    assert first.name == "Team sprints 3" and first.description is None
    assert [call.args[1] for call in taken.await_args_list] == [
        "Team sprints",
        "Team sprints 2",
        "Team sprints 3",
    ]
    link = next(column for column in second.columns if column.type == "link")
    assert link.link_table_id == sprints.id
    board = service.views.create_view.await_args_list[1].args[2]
    sprint = board.config.kanban.sprint
    start = next(column.id for column in sprints.columns if column.label == "Sprint start")
    status = next(column for column in work.columns if column.label == "Status")
    assert sprint.start_field == start
    assert sprint.done_lanes == [next(o.id for o in status.options if o.label == "Done")]


async def test_a_companion_name_keeps_within_the_label_limit(monkeypatch):
    from app.services.virtual_tables import templates

    service = templates.TableTemplateService(MagicMock())
    service.tables = MagicMock(db="db")
    monkeypatch.setattr(
        templates.virtual_table_repo, "get_live_table_by_name", AsyncMock(return_value=None)
    )
    ctx = AuthContext(user_id=ME, organization_id=uuid.uuid4(), role="owner")

    named = await service._free_name(ctx, templates._named("x" * 64, "sprints"))
    chosen = await service._free_name(ctx, "y" * 64)

    assert named.endswith(" sprints") and len(named) + len(" 999") <= 64
    assert chosen == "y" * 60


class TestPageSearch:
    """Search over page titles: records of the caller's tables that hold documents."""

    MODULE = "app.services.virtual_tables.tables"

    @staticmethod
    def _columns(*kinds: tuple[str, str, bool]) -> list[dict[str, object]]:
        return [
            {"id": ident, "type": kind, "archived": archived, "label": ident}
            for ident, kind, archived in kinds
        ]

    async def test_searches_only_tables_with_documents_titled_by_their_first_text(self) -> None:
        from app.services.virtual_tables import VirtualTableService

        notes = SimpleNamespace(id=uuid.uuid4(), name="Notes")
        plain = SimpleNamespace(id=uuid.uuid4(), name="Plain")
        untitled = SimpleNamespace(id=uuid.uuid4(), name="Untitled")
        record = uuid.uuid4()
        columns = {
            notes.id: self._columns(
                ("old", "text", True), ("name", "text", False), ("doc", "rich_text", False)
            ),
            plain.id: self._columns(("name", "text", False)),
            untitled.id: self._columns(("doc", "rich_text", False)),
        }
        found = [(notes.id, record, "Acme kickoff"), (notes.id, uuid.uuid4(), "Acme 2")]
        search = AsyncMock(return_value=found)
        listed = AsyncMock(return_value=([notes, plain, untitled], 3))
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        with (
            patch(f"{self.MODULE}.visible_resource_ids", AsyncMock(return_value=None)),
            patch(f"{self.MODULE}.table_audience", AsyncMock(return_value=([], []))),
            patch(f"{self.MODULE}.virtual_table_repo.list_tables_visible", listed),
            patch(
                f"{self.MODULE}.virtual_table_repo.current_columns",
                AsyncMock(return_value=columns),
            ),
            patch(f"{self.MODULE}.virtual_table_repo.search_titles", search),
        ):
            pages = await VirtualTableService(MagicMock()).search_pages(ctx, "acme", limit=1)
        assert search.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "titles": {notes.id: "name"},
            "search": "acme",
            "limit": 2,
        }
        assert listed.await_args.kwargs["sort"] == "last_change"
        assert [(hit.table_name, hit.record_id, hit.title) for hit in pages.items] == [
            ("Notes", record, "Acme kickoff")
        ]
        assert pages.has_more is True


async def test_a_sprint_template_takes_the_name_the_caller_gives_its_sprints(monkeypatch):
    from pydantic import ValidationError

    from app.schemas.virtual_table import TableCreate
    from app.services.virtual_tables import templates

    service = _sprint_service(
        templates,
        _made(_TEMPLATES["sprint"].companion.columns),
        _made(_TEMPLATES["sprint"].columns),
    )
    monkeypatch.setattr(
        templates.virtual_table_repo, "get_live_table_by_name", AsyncMock(return_value=None)
    )
    ctx = AuthContext(user_id=ME, organization_id=uuid.uuid4(), role="owner")

    await service.create(
        ctx, "sprint", TableCreate(name="Zadania", template="sprint", companion_name="Sprinty")
    )

    first, second = (call.args[1] for call in service.tables.create_table.await_args_list)
    assert (first.name, first.companion_name) == ("Sprinty", None)
    assert (second.name, second.companion_name) == ("Zadania", None)
    with pytest.raises(ValidationError):
        TableCreate(name="Notes", template="note", companion_name="Sprinty")


def _column(label: str, kind: str, **more) -> dict:
    return {"id": str(uuid.uuid4()), "label": label, "type": kind, **more}


async def test_a_preview_reads_only_live_columns_a_person_can_read_and_names_choices():
    table, wordless = uuid.uuid4(), uuid.uuid4()
    option = {"id": str(uuid.uuid4()), "label": "Won", "color": "green"}
    columns = [
        _column("Old", "text", archived=True),
        _column("Owner", "user"),
        _column("Name", "text"),
        _column("Status", "single_select", options=[option]),
        _column("Price", "number"),
        _column("Due", "date"),
    ]
    rows = AsyncMock(
        return_value={
            table: [["Kartpol", option["id"], "1.84"], [None, str(uuid.uuid4()), None]],
        }
    )
    ctx = AuthContext(user_id=ME, organization_id=ORG, role="owner")
    db = MagicMock(execute=AsyncMock())
    with patch("app.services.virtual_tables.home.table_home_repo.preview_rows", rows):
        shown = await previews(db, ctx, {table: columns, wordless: [_column("Owner", "user")]})
    assert rows.await_args is not None
    assert rows.await_args.kwargs["organization_id"] == ORG
    assert rows.await_args.kwargs["columns"] == {
        table: [uuid.UUID(column["id"]) for column in columns[2:5]]
    }
    assert set(shown) == {table}
    assert [column.label for column in shown[table].columns] == ["Name", "Status", "Price"]
    assert [
        [(cell.text, cell.color, cell.choice) for cell in row] for row in shown[table].rows
    ] == [
        [("Kartpol", None, None), ("Won", "green", 0), ("1.84", None, None)],
        # An option the column no longer has is an empty cell, not a bare id.
        [(None, None, None)] * 3,
    ]


async def test_no_table_with_a_readable_column_asks_the_database_nothing():
    db = MagicMock(execute=AsyncMock())
    ctx = AuthContext(user_id=ME, organization_id=ORG, role="owner")
    assert await previews(db, ctx, {uuid.uuid4(): []}) == {}
    db.execute.assert_not_awaited()
