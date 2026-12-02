"""A schedule below one minute is manual: the migration clears it and the table refuses it.

The dispatcher treats any non-null `schedule_minutes` as a schedule, so a stored
`0` synced a source on every tick while the documentation calls it manual.
"""

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_sync_due import _org, _source

pytestmark = pytest.mark.anyio

_MIGRATION = Path(__file__).parents[2] / "alembic/versions/0400_sync_manual_schedule.py"


async def test_the_migration_makes_a_zero_or_negative_schedule_manual(db: AsyncSession) -> None:
    organization = await _org(db)
    zero = await _source(db, organization)
    negative = await _source(db, organization, knowledge_base_id=zero.knowledge_base_id)
    hourly = await _source(db, organization, knowledge_base_id=zero.knowledge_base_id)
    spec = importlib.util.spec_from_file_location("manual_schedule_migration", _MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    connection = await db.connection()

    def cycle(conn: Connection) -> dict[object, int | None]:
        operations = Operations(MigrationContext.configure(conn))
        with patch.object(migration, "op", operations):
            migration.downgrade()
            for source, minutes in ((zero, 0), (negative, -5)):
                conn.execute(
                    text("UPDATE sync_sources SET schedule_minutes = :minutes WHERE id = :id"),
                    {"minutes": minutes, "id": source.id},
                )
            migration.upgrade()
        rows = conn.execute(text("SELECT id, schedule_minutes FROM sync_sources")).all()
        return {row.id: row.schedule_minutes for row in rows}

    schedules = await connection.run_sync(cycle)

    assert schedules == {zero.id: None, negative.id: None, hourly.id: 60}


async def test_the_table_refuses_a_schedule_below_one_minute(db: AsyncSession) -> None:
    organization = await _org(db)

    with pytest.raises(IntegrityError, match="sync_sources_schedule_minutes_positive_check"):
        async with db.begin_nested():
            await _source(db, organization, schedule_minutes=0)
