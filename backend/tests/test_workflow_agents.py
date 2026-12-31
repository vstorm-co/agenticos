"""A workflow step's own agent, published when the step runs.

A step's answer format is refused when its graph is published. One stored
before that rule publishes its agent at its first run and must run as a stored
agent version does: checked with the unsupported keyword relaxed, stored as
written.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.agents.spec import AgentSpec
from app.services import workflow_agents
from app.services.authz.types import Credential, Execution, Principal
from app.services.workflow_agents import WorkflowAgentService

pytestmark = pytest.mark.anyio

_LOOKAHEAD = {
    "type": "object",
    "properties": {"code": {"type": "string", "pattern": "^(?=A)[A-Z]+$"}},
    "required": ["code"],
}


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _service(validate_spec: AsyncMock) -> WorkflowAgentService:
    service = WorkflowAgentService(MagicMock())
    service.registry = MagicMock(validate_spec=validate_spec)
    return service


async def test_the_step_check_reads_a_stored_answer_format_as_the_run_will_validate_it():
    validate_spec = AsyncMock()
    spec = AgentSpec(name="Coder", output_schema=_LOOKAHEAD)

    assert await _service(validate_spec).problems(_ctx(), spec) == []

    checked = validate_spec.await_args.args[1]
    assert checked.output_schema["properties"]["code"] == {"type": "string"}
    assert checked.output_schema["required"] == ["code"]
    assert spec.output_schema == _LOOKAHEAD


async def test_a_spec_answering_in_prose_is_checked_as_it_is():
    validate_spec = AsyncMock()
    spec = AgentSpec(name="Writer")

    await _service(validate_spec).problems(_ctx(), spec)

    assert validate_spec.await_args.args[1] is spec


async def test_a_step_stored_before_the_rule_publishes_its_agent_at_its_first_run(monkeypatch):
    validate_spec = AsyncMock()
    agent = SimpleNamespace(id=uuid.uuid4())
    version = SimpleNamespace(id=uuid.uuid4())
    repo = SimpleNamespace(
        get_for_workflow_node=AsyncMock(return_value=None),
        create=AsyncMock(return_value=agent),
        next_version_number=AsyncMock(return_value=1),
        create_version=AsyncMock(return_value=version),
        update=AsyncMock(),
    )
    monkeypatch.setattr(workflow_agents, "agent_repo", repo)
    monkeypatch.setattr(workflow_agents, "hold_subject", AsyncMock())
    spec = AgentSpec(name="Coder", output_schema=_LOOKAHEAD)

    published = await _service(validate_spec).version_for(
        _ctx(), workflow_id=uuid.uuid4(), node_id=uuid.uuid4(), spec=spec
    )

    assert published == (agent.id, version.id)
    assert "pattern" not in validate_spec.await_args.args[1].output_schema["properties"]["code"]
    stored = repo.create_version.await_args.kwargs["spec"]
    assert stored["output_schema"] == _LOOKAHEAD
