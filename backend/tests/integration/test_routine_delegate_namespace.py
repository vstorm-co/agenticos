"""Resolved delegates keep their own reviewed identity when the runner builds them."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.approval import ApprovalGate
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.agents.subagent_runtime import DelegationStash
from app.db.models.agent_run import AgentRun
from app.services import agent_runner as runners
from tests.integration.test_routine_access import World, call, capture, delegating, sandbox, save
from tests.integration.test_routine_access import world as world
from tests.test_agent_spec_and_factory import _model_spec

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.mark.parametrize("delegates,root_setting", [("ask", "allow"), ("allow", "off")])
@pytest.mark.parametrize(
    "namespace",
    [None, "root:inline:Helper", "delegate:00000000-0000-0000-0000-000000000001"],
)
async def test_runner_build_keeps_delegate_policy_and_does_not_mutate_parent_resources(
    db: AsyncSession, world: World, delegates: str, root_setting: str, namespace: str | None
) -> None:
    await delegating(db, world)
    await save(db, world, sandbox("execute", root_setting), delegates=delegates)
    authority = await capture(db, world)
    checked = AsyncMock(wraps=authority.action_policy)
    delegation = MagicMock(spec=runners._Delegation)
    delegation.ctx = world.ctx
    delegation.runs_as_agent = world.ctx.acts_as_agent
    delegation.run = AgentRun(id=uuid4(), conversation_id=uuid4())
    delegation.render_variables = lambda spec: spec
    delegation.computer_resources = {}
    delegation.request_computer_access = None
    delegation.routine_check = None
    delegation.organization_rules = None
    delegation.routine_action_check = checked
    delegation.isolation = None
    delegation.answering_call = None
    delegation.user_id = str(world.ctx.user_id)
    delegation.user_name = None
    delegation.recorders = []
    delegation.stash = DelegationStash()
    delegation.budget = SimpleNamespace(guard=None)
    delegation.approvals = runners.ApprovalChannel(
        organization_id=world.ctx.organization_id,
        agent_id=world.agent.id,
        run_id=delegation.run.id,
    )
    resources = {} if namespace is None else {"routine_behavior_namespace": namespace}
    original = dict(resources)
    agent = runners._delegate_builder(
        delegation,
        spec=AgentSpec(name="Helper", capabilities=[CapabilityBindingSpec(id="sandbox")]),
        model=_model_spec(),
        agent_id=world.agent.id,
        resources=resources,
        secrets={},
        extra_toolsets=[],
    )()
    attached: list[object] = []
    agent.root_capability.apply(attached.append)
    gate = next(one for one in attached if isinstance(one, ApprovalGate))
    assert gate.routine_policy is not None

    decision = await gate.routine_policy(call("execute"))

    assert decision.required
    assert decision.consented_by == (world.ctx.user_id if delegates == "allow" else None)
    assert checked.await_args.kwargs["namespace"] == (namespace or "delegate:dynamic")
    assert resources == original
