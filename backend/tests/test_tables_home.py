"""`home_facts`: what each card of the Tables home says it belongs to (#3900)."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import AuthContext
from app.repositories.table_home import Belonging, LastChange
from app.services.virtual_tables.home import home_facts

pytestmark = pytest.mark.anyio

ME, SOMEONE, PROJECT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
AT = datetime(2026, 12, 9, tzinfo=UTC)


def _table(owner: uuid.UUID | None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), owner_user_id=owner)


async def _facts(tables, *, boards=None, projects=None, changes=None, granted=None):
    repo = "app.services.virtual_tables.home.table_home_repo"
    ctx = AuthContext(user_id=ME, organization_id=uuid.uuid4(), role="owner")
    with (
        patch(f"{repo}.belongings", AsyncMock(return_value=(boards or {}, projects or {}))),
        patch(f"{repo}.view_kinds", AsyncMock(return_value={})),
        patch(f"{repo}.last_changes", AsyncMock(return_value=changes or {})),
        patch(f"{repo}.owner_names", AsyncMock(return_value={SOMEONE: "Ada"})) as names,
        patch(
            "app.services.virtual_tables.home.visible_resource_ids",
            AsyncMock(return_value=granted),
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
    link = Belonging("project", PROJECT, "Launch", "private", SOMEONE)
    facts, _ = await _facts([table], projects={table.id: [link]}, granted=None)
    assert facts[table.id].belongs_to.name == "Launch"


async def test_a_granted_private_project_is_named_and_a_broken_source_names_nobody():
    table = _table(ME)
    link = Belonging("project", PROJECT, "Launch", "private", SOMEONE)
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
