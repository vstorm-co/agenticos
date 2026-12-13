"""A record's history and restoring an earlier revision, on the real database (#3900)."""

import pytest

from app.schemas.virtual_table import RecordCreate, RecordRestore, RecordUpdate
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.exceptions import RevisionConflictError
from app.services.virtual_tables.record_sources import from_agent
from tests.integration.virtual_table_support import (
    cid,
    ctx_for,
    make_org,
    make_user,
    orders_table,
)

pytestmark = pytest.mark.anyio


async def test_history_names_an_agent_and_a_restore_is_a_new_revision(db) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer, quantity = cid(table, "Customer"), cid(table, "Quantity")

    created = await service.create_record(
        ctx, table.id, RecordCreate(values={customer: "Acme", quantity: 3})
    )
    with from_agent(None):
        by_agent = await service.update_record(
            ctx,
            table.id,
            created.record.id,
            RecordUpdate(expected_revision=1, values={customer: "Acme Group", quantity: None}),
        )

    revisions = await service.list_revisions(ctx, table.id, created.record.id)
    assert [(item.revision, item.operation) for item in revisions.items] == [
        (2, "update"),
        (1, "create"),
    ]
    latest = revisions.items[0]
    assert latest.actor is not None and latest.actor.kind == "agent"
    assert latest.before == {customer: "Acme", quantity: 3}
    assert revisions.items[1].actor is not None
    assert revisions.items[1].actor.kind == "user"

    with pytest.raises(RevisionConflictError):
        await service.restore_revision(
            ctx, table.id, created.record.id, 1, RecordRestore(expected_revision=1)
        )
    restored = await service.restore_revision(
        ctx,
        table.id,
        created.record.id,
        1,
        RecordRestore(expected_revision=by_agent.record.revision),
    )

    assert restored.record.revision == 3
    assert restored.record.values[customer] == "Acme"
    assert restored.record.values[quantity] == 3
    assert restored.record.updated_source is not None
    assert restored.record.updated_source.kind == "user"
    after = await service.list_revisions(ctx, table.id, created.record.id)
    assert after.items[0].revision == 3
    assert after.items[0].after == {customer: "Acme", quantity: 3}


async def test_a_schema_version_is_stamped_when_written_not_when_its_transaction_began(db) -> None:
    """#3959 review: a conversion that waited on an edit's lock read as earlier than it."""
    from sqlalchemy import func, select

    from app.repositories import virtual_table as virtual_table_repo

    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx_for(owner, org))
    began = await db.scalar(select(func.now()))

    written = await virtual_table_repo.add_schema_version(
        db, table_id=table.id, version=table.schema_version + 1, columns=[], created_by=None
    )

    assert began is not None and written.created_at > began
