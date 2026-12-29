"""A table trigger's filter evaluator, and the reads the end-to-end suite leaves (#1785).
`holds` has to say of a record what the record query's SQL says of the same row,
or a trigger and a filtered view disagree about which records match; each case
here is one branch of `_predicate` in `app/repositories/virtual_table.py`.
"""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import BadRequestError
from app.repositories import virtual_table_trigger as trigger_repo
from app.schemas.virtual_table import ColumnDef, ColumnTypeName, FilterOp, RecordFilter
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.virtual_tables.triggers import TableTriggerService, _checked_filters, holds

pytestmark = pytest.mark.anyio


def _case(type_: ColumnTypeName, op: FilterOp, operand: Any, cell: Any) -> bool:
    column = ColumnDef(id=uuid.uuid4(), label="C", type=type_)
    values = {} if cell is None else {str(column.id): cell}
    return holds(column, RecordFilter(column_id=column.id, op=op, value=operand), values)


@pytest.mark.parametrize(
    ("type_", "op", "operand", "cell", "expected"),
    [
        ("text", "is_null", True, None, True),
        ("text", "is_null", False, None, False),
        ("text", "is_null", False, "a", True),
        ("text", "eq", "a", None, False),
        ("text", "ne", "a", None, False),
        ("text", "eq", "a", "a", True),
        ("text", "ne", "a", "b", True),
        ("text", "contains", "DA", "ada", True),
        ("text", "contains", "x", "ada", False),
        ("text", "starts_with", "Ad", "Ada", True),
        ("text", "starts_with", "ad", "Ada", False),
        ("single_select", "in", ["o1", "o2"], "o2", True),
        ("single_select", "in", ["o1"], "o2", False),
        ("single_select", "in", "not-a-list", "o1", False),
        ("multi_select", "contains", "o1", ["o1", "o2"], True),
        ("multi_select", "contains", "o3", ["o1", "o2"], False),
        ("integer", "gt", 80, 90, True),
        ("integer", "gte", 90, 90, True),
        ("integer", "lt", 80, 90, False),
        ("integer", "lte", 90, 90, True),
        ("number", "eq", 1.5, 1.5, True),
        ("number", "in", [1, 2.5], 2.5, True),
        ("date", "lt", "2026-09-30", "2026-09-29", True),
        ("date", "gt", "2026-09-30", "2026-09-29", False),
        ("datetime", "gte", "2026-09-29T10:30:00+00:00", "2026-09-29T12:00:00+02:00", False),
        ("datetime", "gte", "2026-09-29T10:00:00+00:00", "2026-09-29T11:00:00+00:00", True),
        ("boolean", "eq", True, True, True),
        ("boolean", "eq", True, False, False),
    ],
)
def test_a_filter_holds_where_the_record_query_would_match(
    type_: ColumnTypeName, op: FilterOp, operand: Any, cell: Any, expected: bool
) -> None:
    assert _case(type_, op, operand, cell) is expected


async def test_the_admissions_page_counts_and_lists() -> None:
    row = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = [row]
    db = MagicMock(scalar=AsyncMock(return_value=3), execute=AsyncMock(return_value=result))
    assert await trigger_repo.list_admissions(db, trigger_id=uuid.uuid4(), skip=0, limit=10) == (
        [row],
        3,
    )


async def test_the_service_reads_a_triggers_admissions_through_its_table() -> None:
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    service = TableTriggerService(MagicMock())
    trigger = MagicMock(id=uuid.uuid4())
    with (
        patch.object(service, "_load_table", new=AsyncMock(return_value=MagicMock())),
        patch.object(service, "_trigger", new=AsyncMock(return_value=trigger)),
        patch.object(
            trigger_repo, "list_admissions", new=AsyncMock(return_value=([], 0))
        ) as listed,
    ):
        page = await service.admissions(ctx, uuid.uuid4(), trigger.id, skip=5, limit=10)
    assert (page.items, page.total) == ([], 0)
    listed.assert_awaited_once_with(service.db, trigger_id=trigger.id, skip=5, limit=10)


def test_a_filter_that_stopped_fitting_since_publish_validated_it_is_refused() -> None:
    """Publishing checks the filters before it takes the table's lock; a column
    archived in between is refused here, when the trigger is written."""
    score = ColumnDef(id=uuid.uuid4(), label="Score", type="integer")
    gone = ColumnDef(id=uuid.uuid4(), label="Gone", type="text", archived=True)
    with pytest.raises(BadRequestError) as missing:
        _checked_filters([score, gone], [RecordFilter(column_id=gone.id, op="eq", value="x")])
    assert missing.value.details == {"field": "filters.0.column_id"}
    with pytest.raises(BadRequestError) as misfit:
        _checked_filters([score], [RecordFilter(column_id=score.id, op="contains", value=1)])
    assert misfit.value.details == {"field": "filters.0"}
    assert _checked_filters([score], [RecordFilter(column_id=score.id, op="gt", value=7)]) == [
        {"column_id": str(score.id), "op": "gt", "value": 7}
    ]


@pytest.mark.security
@pytest.mark.parametrize("active", [None, False])
async def test_background_authority_refuses_a_user_lost_after_membership_read(monkeypatch, active):
    import importlib
    from types import SimpleNamespace

    module = importlib.import_module("app.services.virtual_tables.triggers")
    from app.services.authz import principals as principal_mod

    monkeypatch.setattr(
        principal_mod.member_repo,
        "get_active",
        AsyncMock(return_value=SimpleNamespace(role="viewer", role_perms=None)),
    )
    user = None if active is None else SimpleNamespace(is_active=False, is_app_admin=True)
    monkeypatch.setattr(module.user_repo, "get_by_id", AsyncMock(return_value=user))
    monkeypatch.setattr(principal_mod.user_repo, "get_by_id", AsyncMock(return_value=user))
    exposure = SimpleNamespace(
        execution_principal_user_id=uuid.uuid4(), organization_id=uuid.uuid4()
    )
    assert (
        await module.TableTriggerConsumer(MagicMock())._fire_context(exposure, MagicMock()) is None
    )


async def test_an_active_account_without_its_membership_cannot_fire_a_table_trigger() -> None:
    from app.services.virtual_tables.triggers import TableTriggerConsumer

    trigger = MagicMock(execution_principal_user_id=uuid.uuid4(), organization_id=uuid.uuid4())
    with (
        patch(
            "app.services.virtual_tables.triggers.user_repo.get_by_id",
            new=AsyncMock(return_value=MagicMock(is_active=True)),
        ),
        patch(
            "app.services.authz.PrincipalService.for_deferred_member",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.services.virtual_tables.triggers.workflow_repo.get", new=AsyncMock()
        ) as workflow,
    ):
        assert await TableTriggerConsumer(MagicMock())._fire_context(trigger, MagicMock()) is None
    workflow.assert_not_awaited()
