"""An organization's tool rules over a whole run, from the stored rule to the stored record."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import (
    REGISTRY,
    CapabilityBuildContext,
    CapabilityToolInfo,
    load_builtins,
    register,
)
from app.agents.spec import AgentSpec, CapabilityBindingSpec, SubagentRef
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, ApprovalDecidedVia, RunStatus, ToolApproval
from app.db.models.organization_tool_rule import OrganizationToolRule
from app.repositories import agent_run_repo, conversation_repo
from app.schemas.tool_rules import OrganizationToolRuleSpec
from app.services.agent_runner import AgentRunnerService
from app.services.approvals import ApprovalService
from app.services.tool_rules import ToolRuleService
from tests.integration.test_platform_flows import (
    Tenant,
    _keyed_model_profile,
    _published_agent,
    _tenant,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

POST = "test_post"
SEND = "send_post"


@dataclass
class _Posts(AbstractCapability[Any]):
    sent: list[str] = field(default_factory=list)

    def get_toolset(self) -> AbstractToolset[Any]:
        def send_post(to: str) -> str:
            """Send a post."""
            self.sent.append(to)
            return f"sent to {to}"

        toolset: FunctionToolset[Any] = FunctionToolset()
        toolset.add_function(send_post, takes_ctx=False)
        return toolset


@pytest.fixture
def posts() -> Iterator[_Posts]:
    """A capability the agent's spec never asks about, and what it sent."""
    load_builtins()
    posts = _Posts()

    @register(
        id=POST,
        name="Post",
        category="test",
        description="Sends posts",
        side_effecting=True,
        tools=(CapabilityToolInfo(id=SEND, description="Sends a post."),),
    )
    def _build(_ctx: CapabilityBuildContext) -> _Posts:
        return posts

    yield posts
    REGISTRY.pop(POST)


async def _calls(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Send a post, or have the helper do it where there is one."""
    answers = [
        str(part.content)
        for message in messages
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    if answers:
        return ModelResponse(parts=[TextPart(answers[-1])])
    offered = {tool.name for tool in info.function_tools}
    if SEND in offered:
        return ModelResponse(parts=[ToolCallPart(SEND, {"to": "ann"}, tool_call_id="call-1")])
    return ModelResponse(
        parts=[
            ToolCallPart(
                "task",
                {"description": "Send the post.", "subagent_type": "helper"},
                tool_call_id="call-1",
            )
        ]
    )


@pytest.fixture(autouse=True)
def _model() -> Iterator[None]:
    with patch("app.agents.model_resolver.build_model", lambda *_args: FunctionModel(_calls)):
        yield


async def _poster(db: AsyncSession, *, delegating: bool = False) -> tuple[Tenant, Agent]:
    tenant = await _tenant(db, name="Acme", monthly_budget_usd=Decimal("50"))
    await _keyed_model_profile(db, tenant)
    spec = AgentSpec(name="Helper", capabilities=[CapabilityBindingSpec(id=POST)])
    agent = await _published_agent(db, tenant, spec=spec)
    if delegating:
        assert agent.current_version_id is not None
        helper = SubagentRef(agent_id=agent.id, agent_version_id=agent.current_version_id)
        agent = await _published_agent(
            db,
            tenant,
            spec=AgentSpec(
                name="Lead",
                capabilities=[CapabilityBindingSpec(id="subagents")],
                subagents=[helper],
            ),
        )
    await db.commit()
    return tenant, agent


async def _rule(db: AsyncSession, tenant: Tenant, decision: str) -> uuid.UUID:
    rule = await ToolRuleService(db).create(
        tenant.ctx,
        OrganizationToolRuleSpec.model_validate(
            {
                "decision": decision,
                "tool": {"source": "capability", "capability_id": POST, "tool": SEND},
            }
        ),
    )
    await db.commit()
    return rule.id


async def _records(db: AsyncSession, run: AgentRun) -> list[ToolApproval]:
    return list(await db.scalars(select(ToolApproval).where(ToolApproval.run_id == run.id)))


@pytest.mark.parametrize("delegating", [False, True], ids=["own", "delegates"])
async def test_a_refused_call_does_not_run_and_the_run_goes_on(
    db: AsyncSession, posts: _Posts, delegating: bool
) -> None:
    tenant, agent = await _poster(db, delegating=delegating)
    await _rule(db, tenant, "deny")

    said, run = await AgentRunnerService(db).execute(tenant.ctx, agent.id, "post it")

    assert posts.sent == []
    assert run.status == RunStatus.COMPLETED.value
    assert "rules do not allow" in said
    [row] = await _records(db, run)
    assert (row.status, row.decided_via) == ("rejected", ApprovalDecidedVia.RULE.value)
    assert (row.decided_by_user_id, row.note) == (None, None)
    assert row.capability_tool_id == SEND
    assert row.subagent_name == ("helper" if delegating else None)


@pytest.mark.parametrize("delegating", [False, True], ids=["own", "delegates"])
async def test_a_call_the_organization_asks_about_waits_and_cannot_be_remembered(
    db: AsyncSession, posts: _Posts, delegating: bool
) -> None:
    tenant, agent = await _poster(db, delegating=delegating)
    await _rule(db, tenant, "ask")

    _said, run = await AgentRunnerService(db).execute(tenant.ctx, agent.id, "post it")

    assert posts.sent == []
    assert run.status == RunStatus.AWAITING_APPROVAL.value
    [row] = await _records(db, run)
    assert (row.status, row.required_by_org, row.always_asks) == ("pending", True, False)
    [listed] = await agent_run_repo.list_approvals_for_run(
        db, run_id=run.id, organization_id=tenant.organization.id
    )
    assert listed.required_by_org

    await ApprovalService(db).decide(tenant.ctx, row.id, approved=True)
    await db.commit()
    await AgentRunnerService(db).resume(tenant.ctx, run.id)

    assert posts.sent == ["ann"]


async def test_a_deny_written_while_the_run_waited_refuses_what_a_person_approved(
    db: AsyncSession, posts: _Posts
) -> None:
    tenant, agent = await _poster(db)
    rule_id = await _rule(db, tenant, "ask")
    _said, run = await AgentRunnerService(db).execute(tenant.ctx, agent.id, "post it")
    [asked] = await _records(db, run)
    await ApprovalService(db).decide(tenant.ctx, asked.id, approved=True)
    rule = await db.get_one(OrganizationToolRule, rule_id)
    rule.decision = "deny"
    await db.commit()

    await AgentRunnerService(db).resume(tenant.ctx, run.id)

    assert posts.sent == []
    rows = {row.decided_via: row for row in await _records(db, run)}
    assert rows["click"].status == "approved"
    assert rows["rule"].status == "rejected"
    # The transcript does not say that a call nobody made was approved.
    decisions = await conversation_repo.call_decisions(
        db,
        organization_id=tenant.organization.id,
        run_ids=[run.id],
        tool_call_ids=["call-1"],
    )
    assert decisions == {}


async def test_the_rules_of_another_organization_do_not_reach_the_run(
    db: AsyncSession, posts: _Posts
) -> None:
    tenant, agent = await _poster(db)
    neighbour = await _tenant(db, name="Other")
    await _rule(db, neighbour, "deny")

    await AgentRunnerService(db).execute(tenant.ctx, agent.id, "post it")

    assert posts.sent == ["ann"]
