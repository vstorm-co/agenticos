"""Missing export provenance cannot silently authorize protected content."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import JsonValue, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.virtual_table import VirtualTableSchemaVersion
from app.services import personal_data as module

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.mark.parametrize("metadata", [{}, {"organization_id": None}, {"organization_id": 7}])
async def test_work_context_requires_explicit_organization_provenance(
    metadata: dict[str, JsonValue],
) -> None:
    gate = module._ExportContentMfa(AsyncMock(spec=AsyncSession), required=True)
    with pytest.raises((KeyError, TypeError)):
        await gate.work_context([metadata])
    assert gate.checked == set()


async def test_schema_history_requires_its_exact_table_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = AsyncMock(spec=AsyncSession)
    schema = VirtualTableSchemaVersion(table_id=uuid4(), version=1, columns=[])
    lookup = AsyncMock(return_value={})
    monkeypatch.setattr(module.personal_data_repo, "organizations_for_task_tables", lookup)
    gate = module._ExportContentMfa(db, required=True)
    with pytest.raises(KeyError):
        await gate.task_schemas([schema])
    lookup.assert_awaited_once_with(db, [schema.table_id])
    assert gate.checked == set()


@pytest.mark.parametrize(
    "metadata",
    [
        {"personal_starters": ["Private"]},
        {"id": "invalid", "personal_starters": ["Private"]},
        {"id": str(uuid4())},
    ],
)
async def test_selected_membership_content_requires_validated_provenance(
    metadata: dict[str, JsonValue],
) -> None:
    gate = module._ExportContentMfa(AsyncMock(spec=AsyncSession), required=True)
    with pytest.raises(ValidationError):
        await gate.memberships([metadata])
    assert gate.checked == set()


async def test_selected_membership_content_requires_complete_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = AsyncMock(spec=AsyncSession)
    membership_id = uuid4()
    lookup = AsyncMock(return_value={})
    monkeypatch.setattr(module.personal_data_repo, "organizations_for_memberships", lookup)
    gate = module._ExportContentMfa(db, required=True)
    with pytest.raises(KeyError):
        await gate.memberships([{"id": str(membership_id), "personal_starters": ["Private"]}])
    lookup.assert_awaited_once_with(db, [membership_id])
    assert gate.checked == set()
