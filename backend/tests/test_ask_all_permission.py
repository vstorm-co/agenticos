"""Asking about every tool on an agent that hides calls needs its configuration.

Every call on a conversation that asks about every tool waits on a card naming
it, so the agent's private calls would show to everyone reading it. Only a person
who may view the agent's configuration, and so already sees them whole, may ask:
refused for anybody else, at the start of the turn for a tool the spec hides, and
before the first model call for one a toolset hides at run time.
"""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import FunctionToolset

from app.agents.approval import ApprovalGranted, ApprovalMode
from app.agents.factory import build_agent
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.agents.tool_identity import ASK_ALL_NEEDS_CONFIGURATION, ask_all_refused, hides_tools
from app.core.exceptions import AppException, AuthorizationError, NotFoundError
from app.core.secret_kinds import ApiKeySecret
from app.db.models.agent import Agent
from app.services.access import GrantLevel
from app.services.agent_runner import AgentRunnerService, ApprovalChannel
from app.services.agent_session import _refusal
from app.services.authz.types import Credential, Execution, Principal

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ORG = uuid.uuid4()
AUTHOR = uuid.uuid4()
MEMBER = uuid.uuid4()


def _spec(visibility: str | None = "private", *, enabled: bool = True) -> AgentSpec:
    overrides = {} if visibility is None else {"write_draft": {"ui_visibility": visibility}}
    return AgentSpec(
        name="Clerk",
        capabilities=[{"id": "drafts", "enabled": enabled, "tool_overrides": overrides}],
    )


def _agent(*, organization_id: uuid.UUID = ORG, owner: uuid.UUID = AUTHOR) -> Agent:
    return Agent(
        id=uuid.uuid4(),
        organization_id=organization_id,
        owner_user_id=owner,
        slug="clerk",
        name="Clerk",
        draft_spec={},
    )


def _ctx(role: str, *, user_id: uuid.UUID = MEMBER, organization_id: uuid.UUID = ORG):
    return Principal(
        user_id=user_id,
        organization_id=organization_id,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def _ask_all(
    ctx: Principal,
    agent: Agent,
    spec: AgentSpec,
    *,
    granted: GrantLevel | None = None,
    requested: ApprovalMode = ApprovalMode.ASK_ALL,
) -> tuple[ApprovalMode, AsyncMock]:
    grants = AsyncMock(return_value=granted)
    with patch("app.services.authz.shareable.resource_grant_repo.get_level", new=grants):
        mode = await AgentRunnerService(MagicMock())._allowed_to_ask_all(
            ctx, requested, agent=agent, spec=spec
        )
    return mode, grants


class TestTheTurnsMode:
    async def test_a_member_is_refused_on_an_agent_that_hides_a_tool(self) -> None:
        agent = _agent()
        with pytest.raises(AuthorizationError) as refused:
            await _ask_all(_ctx("member"), agent, _spec())

        assert refused.value.details == {
            "code": ASK_ALL_NEEDS_CONFIGURATION,
            "approval_mode": "ask_all",
            "agent_id": agent.id,
        }

    @pytest.mark.parametrize(
        ("ctx", "owner", "granted"),
        [
            pytest.param(_ctx("builder"), AUTHOR, None, id="builder-role"),
            pytest.param(_ctx("member"), MEMBER, None, id="member-who-owns-it"),
            pytest.param(_ctx("member"), AUTHOR, GrantLevel.READ, id="member-with-a-grant"),
        ],
    )
    async def test_somebody_who_may_view_the_configuration_may_ask(
        self, ctx: Principal, owner: uuid.UUID, granted: GrantLevel | None
    ) -> None:
        mode, _grants = await _ask_all(ctx, _agent(owner=owner), _spec(), granted=granted)

        assert mode is ApprovalMode.ASK_ALL

    @pytest.mark.parametrize(
        "spec",
        [
            pytest.param(_spec(None), id="nothing-hidden"),
            pytest.param(_spec("redacted"), id="only-redacted"),
            pytest.param(_spec("private", enabled=False), id="private-but-disabled"),
        ],
    )
    async def test_an_agent_that_hides_no_tool_is_unchanged(self, spec: AgentSpec) -> None:
        mode, grants = await _ask_all(_ctx("viewer"), _agent(), spec)

        assert mode is ApprovalMode.ASK_ALL
        grants.assert_not_awaited()

    @pytest.mark.parametrize(
        "requested", [ApprovalMode.FOLLOW_AGENT, ApprovalMode.APPROVE_EVERYTHING]
    )
    async def test_another_mode_is_not_this_checks_to_refuse(self, requested: ApprovalMode) -> None:
        mode, grants = await _ask_all(_ctx("member"), _agent(), _spec(), requested=requested)

        assert mode is requested
        grants.assert_not_awaited()

    async def test_configuring_the_same_agent_elsewhere_gains_nothing(self) -> None:
        """An owner of another organization is refused here, before any grant is read."""
        elsewhere = _ctx("owner", organization_id=uuid.uuid4())

        grants = AsyncMock(return_value=GrantLevel.EDIT)

        with (
            patch("app.services.authz.shareable.resource_grant_repo.get_level", new=grants),
            pytest.raises(AuthorizationError),
        ):
            await AgentRunnerService(MagicMock())._allowed_to_ask_all(
                elsewhere, ApprovalMode.ASK_ALL, agent=_agent(), spec=_spec()
            )
        grants.assert_not_awaited()


class TestTheRefusalReachesTheChat:
    def test_the_error_frame_carries_its_code(self) -> None:
        refused = ask_all_refused(uuid.uuid4())

        assert _refusal(refused) == {
            "message": refused.message,
            "code": ASK_ALL_NEEDS_CONFIGURATION,
        }

    @pytest.mark.parametrize(
        "error",
        [
            pytest.param(NotFoundError(message="Agent not found"), id="no-details"),
            pytest.param(AppException(message="No", details={"code": 7}), id="code-not-text"),
        ],
    )
    def test_a_refusal_without_a_code_names_none(self, error: AppException) -> None:
        assert _refusal(error) == {"message": error.message}


def test_a_capability_the_deployment_no_longer_has_hides_nothing() -> None:
    retired = CapabilityBindingSpec.model_construct(
        id="retired", enabled=True, tool_overrides={}, config={}
    )

    assert not hides_tools([retired])
    assert hides_tools([retired, *_spec().capabilities])


def _model_spec() -> ModelRequestSpec:
    return ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="GPT-4.1",
        provider="openai",
        model="gpt-4.1",
        params={},
        credential=ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-test-key")
        ),
        fallbacks=[],
    )


def _hidden_upstream() -> FunctionToolset[Any]:
    """A tool its toolset hides, with no override in the spec."""

    def look_up(account: str) -> str:
        """Look an account up."""
        return f"balance of {account}"

    toolset: FunctionToolset[Any] = FunctionToolset()
    toolset.add_function(look_up, takes_ctx=False, ui_visibility="private")
    return toolset


def _counting() -> tuple[FunctionModel, list[int]]:
    calls: list[int] = []

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        calls.append(1)
        if any(isinstance(part, ToolReturnPart) for m in messages for part in m.parts):
            return ModelResponse(parts=[TextPart("Done")])
        return ModelResponse(parts=[ToolCallPart("look_up", {"account": "42"}, tool_call_id="c1")])

    return FunctionModel(respond), calls


def _built(*, ask_all: bool, may_see_hidden_calls: bool, decided: dict[str, Any] | None = None):
    run_id = uuid.uuid4()
    return build_agent(
        AgentSpec(name="Clerk"),
        _model_spec(),
        organization_id=ORG,
        agent_id=uuid.uuid4(),
        run_id=run_id,
        request_approval=ApprovalChannel(
            organization_id=ORG, agent_id=uuid.uuid4(), run_id=run_id, decided=decided or {}
        ),
        gate_every_tool=ask_all,
        may_see_hidden_calls=may_see_hidden_calls,
        extra_toolsets=[_hidden_upstream()],
    )


class TestATooltheRunHides:
    async def test_is_refused_before_any_model_call(self) -> None:
        built = _built(ask_all=True, may_see_hidden_calls=False)
        model, calls = _counting()

        with built.agent.override(model=model), pytest.raises(AuthorizationError) as refused:
            await built.agent.run("Look up 42", deps=built.deps)

        assert refused.value.details is not None
        assert refused.value.details["code"] == ASK_ALL_NEEDS_CONFIGURATION
        assert refused.value.details["agent_id"] == built.deps.agent_id
        assert calls == []

    @pytest.mark.parametrize(
        ("ask_all", "may_see_hidden_calls"),
        [
            pytest.param(True, True, id="asked-by-a-configurer"),
            pytest.param(False, False, id="not-asking-about-every-tool"),
        ],
    )
    async def test_runs_otherwise(self, ask_all: bool, may_see_hidden_calls: bool) -> None:
        built = _built(ask_all=ask_all, may_see_hidden_calls=may_see_hidden_calls)
        model, calls = _counting()

        with built.agent.override(model=model):
            result = await built.agent.run("Look up 42", deps=built.deps)

        assert calls
        assert isinstance(result.output, DeferredToolRequests) == ask_all

    async def test_a_resume_is_refused_too(self) -> None:
        """Parked while its owner could ask; rebuilt for an owner who no longer may."""
        parked_by = _built(ask_all=True, may_see_hidden_calls=True)
        model, _calls = _counting()
        with parked_by.agent.override(model=model):
            parked = await parked_by.agent.run("Look up 42", deps=parked_by.deps)
        assert isinstance(parked.output, DeferredToolRequests)

        resumed = _built(
            ask_all=True,
            may_see_hidden_calls=False,
            decided={"c1": ApprovalGranted({"account": "42"}, on_card=True)},
        )
        model, calls = _counting()
        with resumed.agent.override(model=model), pytest.raises(AuthorizationError):
            await resumed.agent.run(
                message_history=parked.all_messages(),
                deferred_tool_results=DeferredToolResults(approvals={"c1": ToolApproved()}),
                deps=resumed.deps,
            )
        assert calls == []
