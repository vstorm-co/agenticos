"""A type change worked out value by value, then refused, emptied or written (#3900)."""

import uuid
from datetime import UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.schemas.virtual_table import ColumnDef
from app.services.virtual_tables import tables as module
from app.services.virtual_tables.exceptions import InvalidSchemaError

pytestmark = pytest.mark.anyio

A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _columns(type_: str, *, nullable: bool = True) -> tuple[ColumnDef, ColumnDef]:
    column_id = uuid.uuid4()
    old = ColumnDef(id=column_id, label="Size", type="text")
    new = ColumnDef(
        id=column_id, label="Size", type=type_, nullable=nullable, default=None if nullable else 0
    )
    return old, new


def _service(monkeypatch, held) -> tuple[module.TableOperations, dict[str, AsyncMock]]:
    repo = {
        "column_values": AsyncMock(return_value=held),
        "rewrite_column": AsyncMock(side_effect=lambda *_, values, **__: {r: 2 for r, _ in values}),
        "add_history_rows": AsyncMock(),
    }
    for name, mock in repo.items():
        monkeypatch.setattr(module.virtual_table_repo, name, mock)
    monkeypatch.setattr(
        module,
        "source_for",
        AsyncMock(return_value=SimpleNamespace(stored=lambda: {"kind": "member"})),
    )
    return module.TableOperations(MagicMock()), repo


async def test_a_plan_sorts_each_value_and_the_preview_shows_a_few_of_each(monkeypatch):
    old, new = _columns("integer")
    service, _ = _service(monkeypatch, [(A, "3"), (B, "lots"), (C, "")])
    table = SimpleNamespace(id=uuid.uuid4(), organization_id=uuid.uuid4())

    (plan,) = await service._plan_retypes(table, [old], [new], frozenset({new.id}), UTC)
    preview = module._preview(plan, UTC)

    assert (preview.unchanged, preview.rewritten, preview.unconvertible) == (0, 2, 1)
    assert [(item.before, item.after) for item in preview.examples] == [
        ("3", "3"),
        ("", ""),
        ("lots", None),
    ]


async def test_a_lossy_change_is_refused_unless_confirmed_and_then_empties_and_keeps(
    monkeypatch,
):
    old, new = _columns("integer")
    service, repo = _service(monkeypatch, [(A, "3"), (B, "lots")])
    table = SimpleNamespace(id=uuid.uuid4(), organization_id=uuid.uuid4())
    ctx = MagicMock(subject_id=uuid.uuid4())

    with pytest.raises(InvalidSchemaError, match="confirm emptying them"):
        await service._retype(
            ctx, table, [old], [new], frozenset({new.id}), clear=frozenset(), expected={}, zone=UTC
        )
    repo["rewrite_column"].assert_not_awaited()
    (plan,) = await service._plan_retypes(table, [old], [new], frozenset({new.id}), UTC)
    losses = module._preview(plan, UTC).losses

    _columns_after, rewritten = await service._retype(
        ctx,
        table,
        [old],
        [new],
        frozenset({new.id}),
        clear=frozenset({new.id}),
        expected={new.id: losses},
        zone=UTC,
    )

    assert rewritten == [A, B]
    assert repo["rewrite_column"].await_args.kwargs["values"] == [(A, 3), (B, None)]
    key = str(new.id)
    assert repo["add_history_rows"].await_args.kwargs["rows"] == [
        (A, 2, {key: "3"}, {key: 3}),
        (B, 2, {key: "lots"}, {}),
    ]


async def test_a_required_column_is_not_emptied_even_when_confirmed(monkeypatch):
    old, new = _columns("integer", nullable=False)
    service, repo = _service(monkeypatch, [(A, "lots")])
    table = SimpleNamespace(id=uuid.uuid4(), organization_id=uuid.uuid4())

    with pytest.raises(InvalidSchemaError, match="required column cannot be emptied"):
        await service._retype(
            MagicMock(),
            table,
            [old],
            [new],
            frozenset({new.id}),
            clear=frozenset({new.id}),
            expected={},
            zone=UTC,
        )
    repo["rewrite_column"].assert_not_awaited()
    assert module._shown("x" * 200, old) == "x" * 80


@pytest.mark.parametrize(
    "since",
    [
        # Someone wrote a second value the new type cannot read after the preview.
        [(A, "lots"), (B, "more")],
        # The same count of losses, but another value: still not what was confirmed.
        [(A, "plenty")],
        # The preview was confirmed in another zone than the change is made in.
        None,
    ],
)
async def test_emptying_takes_only_the_values_the_confirmed_preview_showed(monkeypatch, since):
    """#3959 review: the consent named the column, and the server emptied whatever
    refused at save time, including values written after the preview."""
    from zoneinfo import ZoneInfo

    from app.services.virtual_tables.exceptions import LossesChangedError

    old, new = _columns("integer")
    service, repo = _service(monkeypatch, [(A, "lots")])
    table = SimpleNamespace(id=uuid.uuid4(), organization_id=uuid.uuid4())
    (plan,) = await service._plan_retypes(table, [old], [new], frozenset({new.id}), UTC)
    confirmed = module._preview(plan, UTC).losses
    if since is not None:
        repo["column_values"].return_value = since
    zone = UTC if since is not None else ZoneInfo("Europe/Warsaw")

    with pytest.raises(LossesChangedError) as refused:
        await service._retype(
            MagicMock(subject_id=uuid.uuid4()),
            table,
            [old],
            [new],
            frozenset({new.id}),
            clear=frozenset({new.id}),
            expected={new.id: confirmed},
            zone=zone,
        )
    assert refused.value.details == {"columns": [str(new.id)]}
    repo["rewrite_column"].assert_not_awaited()


async def test_a_record_a_schema_change_grows_past_the_limit_refuses_the_change(monkeypatch):
    """#3959 review: numbering or converting rewrote values without the record limit."""
    from app.services.virtual_tables.exceptions import QuotaExceededError

    service, _ = _service(monkeypatch, [])
    table = SimpleNamespace(id=uuid.uuid4(), organization_id=uuid.uuid4())
    monkeypatch.setattr(module.settings, "TABLES_MAX_RECORD_BYTES", 20)
    oversized = AsyncMock(return_value=[(A, {"k": "x" * 40}), (B, {"k": "yy"})])
    monkeypatch.setattr(module.virtual_table_repo, "oversized", oversized)
    monkeypatch.setattr("app.services.virtual_tables.quotas.record_audit", AsyncMock())

    with pytest.raises(
        QuotaExceededError, match=f"1 records larger than 20 bytes, such as record {A}"
    ):
        await service._enforce_record_sizes(MagicMock(), table, [A, B])
    oversized.return_value = [(B, {"k": "yy"})]
    await service._enforce_record_sizes(MagicMock(), table, [A, B])


def test_an_example_naming_no_option_shows_what_is_stored():
    select = ColumnDef(id=uuid.uuid4(), label="Stage", type="single_select")
    assert module._shown("not-an-option", select) == "not-an-option"
