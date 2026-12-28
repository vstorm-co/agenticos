"""The parts of the suite service that need no database: what a version binds, and how rows read."""

import uuid

import pytest

from app.agents.spec import AgentSpec
from app.db.models.eval_suite import EvalSuite, EvalSuiteResult
from app.services.eval_suite import binds


def _spec(**values: object) -> AgentSpec:
    return AgentSpec.model_validate({"name": "Clerk", "instructions": "Help", **values})


def test_a_version_binds_its_own_skills_and_collections() -> None:
    skill, collection = uuid.uuid4(), uuid.uuid4()
    spec = _spec(skill_ids=[str(skill)], collection_ids=[str(collection)])

    assert binds(spec, "skill", skill)
    assert binds(spec, "knowledge_base", collection)
    assert not binds(spec, "skill", collection)


def test_a_delegation_that_does_not_parse_binds_nothing_more() -> None:
    skill = uuid.uuid4()
    spec = _spec(capabilities=[{"id": "subagents", "enabled": True, "config": {"inline": "x"}}])

    assert not binds(spec, "skill", skill)


def test_rows_say_what_they_are() -> None:
    suite = EvalSuite(id=uuid.uuid4(), agent_id=uuid.uuid4(), name="Nightly")
    result = EvalSuiteResult(
        id=uuid.uuid4(), suite_id=suite.id, trigger="schedule", status="passed"
    )

    assert "Nightly" in repr(suite)
    assert "schedule" in repr(result) and "passed" in repr(result)


@pytest.mark.anyio
async def test_an_eval_without_a_creator_has_no_worker_authority() -> None:
    from unittest.mock import AsyncMock

    from app.services.eval_suite import EvalSuiteService

    db = AsyncMock()
    assert await EvalSuiteService(db)._person(uuid.uuid4(), None) is None
    db.execute.assert_not_awaited()
