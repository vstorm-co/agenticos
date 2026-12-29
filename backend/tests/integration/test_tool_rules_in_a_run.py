"""An organization's tool rules over a whole run, from the stored rule to the stored record."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx2
import pytest
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.common_tools import web_fetch
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import (
    REGISTRY,
    CapabilityBuildContext,
    CapabilityToolInfo,
    load_builtins,
    register,
)
from app.agents.capabilities.approval import ApprovalGate
from app.agents.spec import AgentSpec, CapabilityBindingSpec, SubagentRef
from app.core.background import drain
from app.db.models.agent import Agent
from app.db.models.agent_run import (
    AgentRun,
    ApprovalDecidedVia,
    RunStatus,
    RunSurface,
    ToolApproval,
)
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.organization_tool_rule import OrganizationToolRule, ToolRuleConsent
from app.db.models.workflow import Workflow, WorkflowVersion
from app.db.session import get_db_context
from app.repositories import agent_run_repo, conversation_repo
from app.schemas.agent_trigger import TriggerCreate
from app.schemas.tool_rules import OrganizationToolRuleSpec, RoutineRuleConsentCreate
from app.services import run_heartbeat
from app.services.agent_runner import AgentRunnerService
from app.services.agent_trigger import AgentTriggerService
from app.services.approvals import ApprovalService
from app.services.tool_rule_consents import RoutineRuleConsentService
from app.services.tool_rules import ToolRuleService
from app.services.workflow_execution import context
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


@pytest.fixture(autouse=True)
def _no_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    # A run that parks on its first call can end while the heartbeat opens its connection,
    # and asyncpg then leaves an error behind that fails the test.
    monkeypatch.setattr(run_heartbeat, "_beat", AsyncMock())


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


async def _routine(db: AsyncSession, tenant: Tenant, agent: Agent) -> AgentTrigger:
    tenant.organization.chat_may_waive_approvals = True
    trigger = await AgentTriggerService(db).create(
        tenant.ctx, agent.id, TriggerCreate(prompt="post it", interval_seconds=900)
    )
    await db.commit()
    return trigger


async def _consent(db: AsyncSession, tenant: Tenant, trigger: AgentTrigger) -> None:
    """Let the routine use every tool a rule asks about, as somebody would in the console."""
    service = RoutineRuleConsentService(db)
    review = await service.review(tenant.ctx, trigger.agent_id, trigger.id)
    await service.give(
        tenant.ctx,
        trigger.agent_id,
        trigger.id,
        RoutineRuleConsentCreate.model_validate(
            {
                "review_token": review.review_token,
                "tools": [
                    {"rule_id": item.rule_id, "tool": item.tool, "connection_id": None}
                    for item in review.items
                ],
            }
        ),
    )
    await db.commit()


async def _fired(db: AsyncSession, trigger: AgentTrigger) -> AgentRun:
    await AgentTriggerService(db).fire(trigger.id)
    await db.commit()
    await drain()
    await db.refresh(trigger)
    assert trigger.last_run_id is not None
    return await db.get_one(AgentRun, trigger.last_run_id)


@pytest.mark.parametrize("delegating", [False, True], ids=["own", "delegates"])
async def test_a_routine_waits_for_a_person_until_somebody_consents(
    db: AsyncSession, posts: _Posts, delegating: bool
) -> None:
    tenant, agent = await _poster(db, delegating=delegating)
    await _rule(db, tenant, "ask")
    trigger = await _routine(db, tenant, agent)

    run = await _fired(db, trigger)

    assert posts.sent == []
    assert run.status == RunStatus.AWAITING_APPROVAL.value
    [row] = [row for row in await _records(db, run) if row.capability_tool_id == SEND]
    assert (row.status, row.required_by_org) == ("pending", True)


@pytest.mark.parametrize("delegating", [False, True], ids=["own", "delegates"])
@pytest.mark.parametrize("again", [False, True], ids=["as-it-began", "read-again"])
async def test_a_routine_uses_its_consent(
    db: AsyncSession, posts: _Posts, delegating: bool, again: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if again:
        monkeypatch.setattr(ApprovalGate.ruling, "__kwdefaults__", {"max_age": 0})
    tenant, agent = await _poster(db, delegating=delegating)
    await _rule(db, tenant, "ask")
    trigger = await _routine(db, tenant, agent)
    await _consent(db, tenant, trigger)

    run = await _fired(db, trigger)

    assert posts.sent == ["ann"]
    assert run.status == RunStatus.COMPLETED.value
    [row] = [row for row in await _records(db, run) if row.capability_tool_id == SEND]
    assert (row.status, row.decided_via) == ("approved", ApprovalDecidedVia.STANDING.value)
    assert row.decided_by_user_id == tenant.user.id
    assert row.subagent_name == ("helper" if delegating else None)


async def test_a_consent_taken_back_stops_a_routine_already_running(
    db: AsyncSession, posts: _Posts, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ApprovalGate.ruling, "__kwdefaults__", {"max_age": 0})
    tenant, agent = await _poster(db)
    await _rule(db, tenant, "ask")
    trigger = await _routine(db, tenant, agent)
    await _consent(db, tenant, trigger)

    async def taken_back(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        async with get_db_context() as other:
            await other.execute(delete(ToolRuleConsent))
        return await _calls(messages, info)

    with patch("app.agents.model_resolver.build_model", lambda *_args: FunctionModel(taken_back)):
        run = await _fired(db, trigger)

    assert posts.sent == []
    assert run.status == RunStatus.AWAITING_APPROVAL.value


async def test_a_chat_in_the_routines_conversation_still_asks(
    db: AsyncSession, posts: _Posts
) -> None:
    tenant, agent = await _poster(db)
    await _rule(db, tenant, "ask")
    trigger = await _routine(db, tenant, agent)
    await _consent(db, tenant, trigger)
    fired = await _fired(db, trigger)
    assert posts.sent == ["ann"]

    _said, run = await AgentRunnerService(db).execute(
        tenant.ctx, agent.id, "post it again", conversation_id=fired.conversation_id
    )

    assert run.conversation_id == fired.conversation_id
    assert posts.sent == ["ann"]
    assert run.status == RunStatus.AWAITING_APPROVAL.value


async def _published_workflow(db: AsyncSession, tenant: Tenant) -> WorkflowVersion:
    tenant.organization.chat_may_waive_approvals = True
    workflow = Workflow(
        organization_id=tenant.organization.id,
        owner_user_id=tenant.user.id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Posting",
        draft_graph={},
    )
    db.add(workflow)
    await db.flush()
    version = WorkflowVersion(
        workflow_id=workflow.id,
        organization_id=tenant.organization.id,
        version=1,
        graph={},
    )
    db.add(version)
    await db.flush()
    return version


@pytest.mark.parametrize("delegating", [False, True], ids=["own", "delegates"])
@pytest.mark.parametrize("again", [False, True], ids=["as-it-began", "read-again"])
@pytest.mark.parametrize("draft", [False, True], ids=["published", "draft"])
async def test_an_agent_in_a_workflow_step_uses_the_consent_of_its_version(
    db: AsyncSession,
    posts: _Posts,
    delegating: bool,
    again: bool,
    draft: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if again:
        monkeypatch.setattr(ApprovalGate.ruling, "__kwdefaults__", {"max_age": 0})
    tenant, agent = await _poster(db, delegating=delegating)
    rule_id = await _rule(db, tenant, "ask")
    version = await _published_workflow(db, tenant)
    db.add(
        ToolRuleConsent(
            organization_id=tenant.organization.id,
            rule_id=rule_id,
            workflow_version_id=version.id,
            tool=SEND,
            consented_by_user_id=tenant.user.id,
        )
    )
    await db.commit()
    step = context.DispatchContext(
        organization_id=tenant.organization.id,
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=tenant.ctx,
        resumed_agent_run_id=None,
        workflow_id=version.workflow_id,
        workflow_version_id=None if draft else version.id,
    )

    with context.dispatching_as(step):
        _said, run = await AgentRunnerService(db).execute(
            tenant.ctx, agent.id, "post it", surface=RunSurface.WORKFLOW
        )

    assert posts.sent == ([] if draft else ["ann"])
    assert run.status == (RunStatus.AWAITING_APPROVAL.value if draft else RunStatus.COMPLETED.value)


class _SearchEngine:
    """DuckDuckGo's client, without the network."""

    def __enter__(self) -> _SearchEngine:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def text(self, query: str, *, max_results: int) -> list[dict[str, str]]:
        return [{"title": "Found", "href": "https://found.example", "body": f"about {query}"}]


async def _download(url: str, **_bounds: object) -> httpx2.Response:
    return httpx2.Response(
        200,
        text="the page itself",
        headers={"content-type": "text/plain"},
        request=httpx2.Request("GET", url),
    )


@pytest.mark.parametrize(
    ("capability", "args", "found"),
    [
        ("web_research", {"query": "pgvector"}, "about pgvector"),
        ("web_fetch", {"url": "https://found.example/page"}, "the page itself"),
    ],
)
async def test_what_the_provider_would_run_is_done_here_once_a_person_allows_it(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capability: str,
    args: dict[str, str],
    found: str,
) -> None:
    """With nothing configured for it: the agent's author chose the provider's own tool."""
    load_builtins()
    monkeypatch.setattr("ddgs.DDGS", _SearchEngine)
    monkeypatch.setattr(web_fetch, "safe_download", _download)

    async def looks_it_up(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answers = [
            str(part.content)
            for message in messages
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if answers:
            return ModelResponse(parts=[TextPart(answers[-1])])
        [tool] = [tool.name for tool in info.function_tools if tool.name.startswith("web_")]
        return ModelResponse(parts=[ToolCallPart(tool, args, tool_call_id="call-1")])

    monkeypatch.setattr(
        "app.agents.model_resolver.build_model", lambda *_args: FunctionModel(looks_it_up)
    )
    tenant = await _tenant(db, name="Acme", monthly_budget_usd=Decimal("50"))
    await _keyed_model_profile(db, tenant)
    binding = CapabilityBindingSpec(id=capability, config={"method": "native"})
    agent = await _published_agent(
        db, tenant, spec=AgentSpec(name="Reader", capabilities=[binding])
    )
    await ToolRuleService(db).create(
        tenant.ctx,
        OrganizationToolRuleSpec.model_validate(
            {
                "decision": "ask",
                "tool": {"source": "capability", "capability_id": capability, "tool": None},
            }
        ),
    )
    await db.commit()

    _said, run = await AgentRunnerService(db).execute(tenant.ctx, agent.id, "look it up")

    assert run.status == RunStatus.AWAITING_APPROVAL.value
    [asked] = await _records(db, run)
    await ApprovalService(db).decide(tenant.ctx, asked.id, approved=True)
    await db.commit()
    resumed = await AgentRunnerService(db).resume(tenant.ctx, run.id)

    assert resumed.run.status == RunStatus.COMPLETED.value
    assert found in resumed.output
