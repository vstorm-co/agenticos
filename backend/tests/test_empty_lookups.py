"""A lookup by no ids answers empty without asking the database."""

import uuid
from unittest.mock import AsyncMock

import pytest

from app.repositories import agent_presence as agent_presence_repo
from app.repositories import task as task_repo

pytestmark = pytest.mark.anyio


async def test_lookups_by_no_ids_ask_the_database_nothing() -> None:
    db = AsyncMock()
    org, person = uuid.uuid4(), uuid.uuid4()

    assert await task_repo.for_tables(db, [], org) == {}
    assert (
        await agent_presence_repo.last_conversations(
            db, organization_id=org, user_id=person, agent_ids=[]
        )
        == {}
    )
    assert await agent_presence_repo.pending_call_kinds(db, organization_id=org, run_ids=[]) == []
    db.execute.assert_not_called()
    db.scalars.assert_not_called()
