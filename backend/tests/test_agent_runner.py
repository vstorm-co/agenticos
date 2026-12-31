"""Tests for run execution, accounting and approvals.

Three invariants carry most of the weight here: a run that fails still records
what it spent, a budget stop is recorded as a budget stop rather than as a
failure, and a run parked on an approval can be picked up again - on the version
it was parked on, with the spend it had already booked.
"""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from pydantic_ai import Agent, UsageLimits
from pydantic_ai.exceptions import (
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.instrumented import InstrumentationSettings
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults
from pydantic_ai.usage import RequestUsage, RunUsage
from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace, WorkspaceRef
from pydantic_ai_backends import StateBackend
from pydantic_ai_harness.ask_user import DECLINED
from pydantic_ai_harness.planning import PlanItem, TaskStatus

from app.agents.approval import NOBODY_IN_AN_EVAL, NOBODY_WAITS
from app.agents.ask_user import park_the_question
from app.agents.audience import RunAudience, for_no_person, run_impersonated
from app.agents.capabilities.approval import (
    ApprovalGranted,
    ApprovalMode,
    ApprovalRejected,
)
from app.agents.capabilities.browser_use import BROWSER_STEP_MODEL_RESOURCE, RUN_TIME_ZONE_RESOURCE
from app.agents.capabilities.budget import (
    BudgetExceeded,
    BudgetGuard,
    BudgetScope,
    SpendLedger,
    SpendLimit,
    assert_ambient_budget,
    can_afford_ambient_call,
    require_ambient_price,
)
from app.agents.capabilities.channel_tools import CHANNEL_DIRECTORY_RESOURCE
from app.agents.capabilities.compaction import ContextGauge
from app.agents.capabilities.guardrails import GuardrailBlocked
from app.agents.capabilities.planning import PLANNING_STORE_RESOURCE
from app.agents.capabilities.sandbox import WORKSPACE_RESOURCE, WORKSPACE_SHARED_RESOURCE
from app.agents.capabilities.sandbox._capability import build_workspace
from app.agents.capabilities.sandbox._recording import RecordingWorkspace
from app.agents.capabilities.skills import SkillBody
from app.agents.code_checkpoint import CodeContinuations
from app.agents.computer_on_use import RequestComputerOnUse
from app.agents.connect_on_use import ConnectionRequest, ConnectOnUse
from app.agents.deps import AgentDeps
from app.agents.failures import OUTPUT_RETRIES, SCHEMA_MISMATCH
from app.agents.instruction_authority import (
    STANDING_TEXTS_RESOURCE,
    TURN_NOTICES_RESOURCE,
    StandingText,
)
from app.agents.isolation import InterceptedCall, RecordedCall, RunIsolation, ToolRecording
from app.agents.loop_guard import ToolLoopStopped
from app.agents.memory_scope import may_inject_memory, memory_owner_key
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.room_poll import RoomPollTool
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    ObservabilitySpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.agents.steering import SteeringInbox
from app.agents.subagent_events import SubagentFinished, SubagentTextDelta
from app.agents.subagent_runtime import DelegationSpend, DelegationStash, ParkedDelegation
from app.agents.tool_names import taken_tool_names
from app.agents.tool_repair import RepairTally
from app.agents.unanswered import NobodyAnswers
from app.core.audit import set_impersonator
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ModelCallFailedError,
    NotFoundError,
    RunExecutionError,
    RunFailedError,
)
from app.core.memory_keys import person_owner_key
from app.core.permissions import CUSTOM_ROLE, AuthContext, OrgRoleName, Perm, Scope
from app.core.run_stop import RunAbandoned, RunStopped
from app.core.secret_kinds import ApiKeySecret, NoSecret
from app.db.models.agent_environment import AgentEnvironmentConnection
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_run import ApprovalDecidedVia, ApprovalStatus, RunStatus, RunSurface
from app.db.models.intercepted_tool_call import InterceptionOutcome, InterceptionReason
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.skill import Skill
from app.db.vector_tables import VectorScope
from app.repositories.group import CappedGroup
from app.repositories.message_reaction import ReactionRow
from app.schemas.conversation import HistoryProvenance
from app.schemas.message_reaction import ReactionGroup
from app.services.agent_registry import UnpublishedCandidate
from app.services.agent_runner import (
    ACCOUNT_NOTES_RULE,
    ASIDE_PREFIX,
    AdmittedAs,
    AgentRunnerService,
    ApprovalChannel,
    DelegationFrame,
    LiveRunSurface,
    ParkedApproval,
    PausedRunState,
    PersonalServiceGap,
    PreparedRun,
    RecordedDelegation,
    RoutineBudgetSpent,
    RunSegment,
    UnavailableSkillNotice,
    _answer_only,
    _classify_output,
    _connect_on_use,
    _conversation_recipients,
    _history_provenance,
    _ResumePlan,
    _RunRendering,
    _spend_already_booked,
    _start_turn_on_first_use,
    _turn_notices,
    _with_account_notes,
    _with_personal_service_gaps,
    _with_test_secrets,
    budget_window,
    hour_start,
    month_start,
    run_failure_summary,
)
from app.services.approvals import ApprovalService
from app.services.authz import PrincipalService
from app.services.channels.handback import STOPPED_NOTICE
from app.services.conversation import ConversationService
from app.services.mcp_connection import (
    AccountNote,
    ResolvedMcpToolsets,
    UnavailablePersonalService,
    UnavailablePlatformServer,
    UnavailablePrefixCollision,
    UnavailableUnreachableServer,
)
from app.services.sandbox_workspace import OpenWorkspace
from app.services.skill_workspace import SKILLS_ROOT
from app.services.skills import UnavailableSkill
from app.services.transcript import RecordedToolCall
from app.services.workflow_execution import context as workflow_context
from tests.workspaces import document_workspace


@dataclass(frozen=True)
class _TestModelRequest(ModelRequestSpec):
    """A resolved model with real destination fields and no provider I/O."""

    transport_model: Model | None = None

    def build(self) -> Model:
        return self.transport_model if self.transport_model is not None else TestModel()


def _resolved_model(
    label: str = "gpt-4.1",
    *,
    provider: str = "openai",
    model: str = "gpt-4.1",
    base_url: str | None = None,
    transport_model: Model | None = None,
) -> ModelRequestSpec:
    # Resolution of this fixture stays stable across preparation and resume.
    return _TestModelRequest(
        profile_id=uuid.UUID("331a352d-64ce-40c0-978b-26ce7f8ab730"),
        label=label,
        provider=provider,
        model="local-model" if provider == "ollama" else model,
        params={},
        credential=ResolvedCredential(
            provider=provider,
            secret=NoSecret()
            if provider == "ollama"
            else ApiKeySecret(api_key=SecretStr("test-key")),
            base_url=base_url,
        ),
        fallbacks=[],
        transport_model=transport_model,
    )


@pytest.fixture(autouse=True)
def _no_connected_chat_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    """These runs have no bot grants; test_channel_actions exercises actual audiences."""
    monkeypatch.setattr(
        "app.services.channel_actions.agent_exposure_repo.list_for_agent",
        AsyncMock(return_value=[]),
    )


@pytest.fixture(autouse=True)
def _nobody_the_account_describes(monkeypatch: pytest.MonkeyPatch) -> None:
    """No account behind these runs' facts; `test_prompt_variables` covers the person (#2301).

    The mocked session would answer the lookup with a `MagicMock`, whose every
    profile field is truthy and none of which is a value.
    """
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "app.services.agent_runner.user_repo.get_by_id", AsyncMock(return_value=None)
    )


@pytest.fixture(autouse=True)
def _in_no_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nobody here is in a group; `test_prompt_variables` covers `{{groups}}`."""
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "app.services.agent_runner.group_repo.names_for_member", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(
        "app.services.agent_runner.group_repo.capped_groups_for_member",
        AsyncMock(return_value=[]),
    )


@pytest.fixture(autouse=True)
def _no_current_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """No current published version sets a cap; `TestTheCurrentVersionsCap` covers one."""
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "app.services.agent_runner.agent_repo.published_budget_caps", AsyncMock(return_value={})
    )


_THE_ASKER = uuid.uuid4()
"""The person a parked run was answering, told apart from whoever approves it."""


def _served_skill(name: str, version_id: uuid.UUID) -> Skill:
    return Skill(
        id=uuid.uuid4(),
        name=name,
        description=name,
        content=name,
        resources=[],
        latest_version_id=version_id,
    )


def _ctx() -> AuthContext:
    return AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.OWNER)


@pytest.fixture(autouse=True)
def _no_conversation_shares() -> Iterator[None]:
    """A chat is shared with nobody unless a test says otherwise.

    Every admission asks, to keep the person's memory out of a chat others read,
    and `_db()` cannot answer a query.
    """
    with patch(
        "app.services.agent_runner.conversation_share_repo.get_shares_for_conversation",
        new=AsyncMock(return_value=[]),
    ):
        yield


def _db(monthly_budget_usd: Decimal | None = None):
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    # `_run` commits its own terminal write rather than leaving it to the session
    # context, because that exit rolls back on an exception and is skipped
    # entirely by a cancellation.
    db.commit = AsyncMock()
    db.scalar = AsyncMock(return_value=0)
    # The person's earlier messages, read for the page addresses they wrote: none.
    db.scalars = AsyncMock(return_value=[])
    # `db.get` is how the organization row - and with it the org-wide spending
    # cap the runner reads for every run - comes back. Uncapped by default,
    # which is what an organization that never opened the setting looks like.
    db.get = AsyncMock(return_value=MagicMock(monthly_budget_usd=monthly_budget_usd))
    return db


def _prepared(
    ledger: SpendLedger | None = None, *, conversation_id: uuid.UUID | None = None
) -> PreparedRun:
    """A run with its agent stubbed - but a real `PreparedRun`, and a real ledger.

    Mocking the prepared run itself would mock away `execute`, which is what
    opens the spend meter: the test would prove the runner calls something and
    nothing at all about what the run was billed.

    No conversation unless a test asks for one. `_run` writes the transcript into
    the run's conversation, and a `MagicMock` there is truthy - which would send
    every accounting test through a write it is not about, against a session that
    cannot serve it.
    """
    built = MagicMock()
    built.ledger = ledger or SpendLedger()
    built.model_label = "gpt-4.1"
    built.deps.tool_definitions = {}
    built.deps.tool_identities = {}
    built.deps.code_continuations = CodeContinuations()
    # A real gauge: what a turn records against its conversation is read off
    # this, and a `MagicMock` answers "yes, summarised" to every turn.
    built.context = ContextGauge()
    return PreparedRun(
        run=MagicMock(
            id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_version_id=uuid.uuid4(),
            conversation_id=conversation_id,
            channel_identity_id=None,
            logfire_trace_id=None,
        ),
        agent=MagicMock(),
        spec=MagicMock(skip_document_text_companions=False),
        built=built,
        # Real containers, not mocks: `finish` walks both to fold the delegation
        # tree into whatever parked state the surface reported, and a `MagicMock`
        # is not iterable. An agent that never delegated leaves them empty.
        approvals=MagicMock(parked={}, requested=[]),
    )


@pytest.mark.anyio
async def test_worker_run_stores_its_exported_trace() -> None:
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    instrumentation = InstrumentationSettings(tracer_provider=provider)
    service = AgentRunnerService(_db())
    prepared = _prepared()
    prepared.built.agent.instrument = instrumentation

    async def model_call(*args: object, **kwargs: object) -> MagicMock:
        with instrumentation.tracer.start_as_current_span("worker model"):
            return MagicMock(output="the answer")

    prepared.built.agent.run = model_call
    with patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish:
        await service._run(
            prepared,
            user_prompt="hello",
            said="hello",
            message_history=[],
            deferred_tool_results=None,
        )

    spans = {span.name: span for span in exporter.get_finished_spans()}
    child = spans["worker model"]
    assert child.context is not None
    assert finish.await_args.kwargs["logfire_trace_id"] == format(child.context.trace_id, "032x")
    root = spans["agent run"]
    assert root.parent is None
    assert child.parent == root.context
    assert root.attributes == {"run_id": str(prepared.run.id)}


@pytest.mark.anyio
@pytest.mark.parametrize("asked", [True, False])
async def test_a_poll_asked_after_an_approval_hangs_on_the_saved_answer(asked: bool) -> None:
    service = AgentRunnerService(_db())
    prepared = _prepared()
    poll = RoomPollTool()
    prepared.room_poll = poll
    saved = uuid.uuid4()

    async def answer(*args: object, **kwargs: object) -> MagicMock:
        if asked:
            await poll._start("Ship?", ["Yes", "No"])
        return MagicMock(output="Vote below.")

    prepared.built.agent.run = answer
    with (
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        patch.object(service.transcript, "record", new=AsyncMock(return_value=saved)),
        patch(
            "app.services.agent_runner.RoomActivityService.attach_poll", new=AsyncMock()
        ) as attach,
    ):
        await service._run(
            prepared, user_prompt=None, said=None, message_history=[], deferred_tool_results=None
        )

    assert [call.args for call in attach.await_args_list] == (
        [(saved, poll.asked)] if asked else []
    )


def _parked_run(**overrides):
    """A run row as it looks after the gate parked a tool call on it."""
    run = MagicMock(
        routine_origin_id=None,
        id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        user_id=_THE_ASKER,
        agent_version_id=uuid.uuid4(),
        runs_as_agent=False,
        conversation_id=None,
        source_room_ids=None,
        # No binding by default: most resume tests are about the approval
        # machinery, and a run that arrived through an exposure is its own case
        # below. A MagicMock here would be truthy and send the resume path
        # looking up a binding that does not exist.
        exposure_id=None,
        # Same reasoning for the environment: None keeps the resume path from
        # looking up observability for an environment that does not exist.
        environment_id=None,
        # A published version's run; a test of the draft is its own case (#2074).
        test_spec=None,
        # Started from a session; a run a key started records the key's scopes.
        key_scopes=None,
        chat_notice_sent_at=None,
        trigger_id=None,
        parent_run_id=None,
        surface=RunSurface.API.value,
        status=RunStatus.AWAITING_APPROVAL.value,
        paused_state={"messages": [], "tool_call_ids": {}},
        logfire_trace_id=None,
        model_label="gpt-4.1",
        input_tokens=1000,
        output_tokens=200,
        cost_usd=Decimal("0.25"),
        cost_is_partial=False,
        started_at=datetime.now(UTC),
    )
    for name, value in overrides.items():
        setattr(run, name, value)
    return run


@pytest.mark.anyio
@pytest.mark.parametrize(
    "checkpoint",
    [
        "current",
        "legacy-linked",
        "legacy-unlinked",
        "cancelled",
        "cancelled-unlinked",
        "no-exporter",
    ],
)
async def test_resumed_run_keeps_its_trace(checkpoint: str) -> None:
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    instrumentation = InstrumentationSettings(tracer_provider=provider)
    ctx = _ctx()
    service = AgentRunnerService(_db())
    run = _parked_run(status=RunStatus.RUNNING.value, organization_id=ctx.organization_id)
    approval = TestResume()._approval(status=ApprovalStatus.APPROVED.value, tool_args={})

    def model_call(span_name: str) -> AsyncMock:
        async def answer(*args: object, **kwargs: object) -> MagicMock:
            with instrumentation.tracer.start_as_current_span(span_name):
                return MagicMock(
                    output=DeferredToolRequests(),
                    all_messages=list,
                    new_messages=list,
                    usage=RunUsage(),
                )

        return AsyncMock(side_effect=answer)

    first, resumed = _prepared(), _prepared()
    for prepared, name in ((first, "first model"), (resumed, "resumed model")):
        prepared.run = run
        prepared.approvals.parked = {str(approval.id): "call-1"}
        prepared.built.agent.instrument = instrumentation
        prepared.built.usage_limits = UsageLimits()
        prepared.built.agent.run = model_call(name)

    first.built.logfire_project_url = "https://logfire.example/original"
    if checkpoint == "no-exporter":
        resumed.built.agent.instrument = False
        resumed.built.logfire_project_url = None

    async def persist(db: object, **values: object) -> MagicMock:
        run.status = values["status"]
        if values["logfire_trace_id"] is not None:
            run.logfire_trace_id = values["logfire_trace_id"]
            run.logfire_project_url = values["logfire_project_url"]
        run.paused_state = values["paused_state"]
        return run

    async def mark_running(db: object, **values: object) -> MagicMock:
        run.status = RunStatus.RUNNING.value
        return run

    @contextlib.asynccontextmanager
    async def resume_stream(*args: object, **kwargs: object) -> AsyncGenerator[None]:
        if checkpoint.startswith("cancelled"):
            raise asyncio.CancelledError
        yield None

    repo = "app.services.agent_runner.agent_run_repo"
    with (
        patch(f"{repo}.finish_run", new=AsyncMock(side_effect=persist)) as finish,
        patch(f"{repo}.claim_parked_run", new=AsyncMock(return_value=run)),
        patch(f"{repo}.list_approvals_for_run", new=AsyncMock(return_value=[approval])),
        patch(f"{repo}.mark_running", new=AsyncMock(side_effect=mark_running)),
        patch.object(service, "_assemble", new=AsyncMock(return_value=resumed)),
        patch.object(
            service,
            "_parked_spec",
            new=AsyncMock(return_value=(resumed.agent, AgentSpec(name="Clerk"))),
        ),
        patch.object(service, "_resume_stream", new=resume_stream),
        patch.object(service, "_settle_unrun_approvals", new=AsyncMock(return_value=False)),
    ):
        with instrumentation.tracer.start_as_current_span("original request") as request:
            await service._run(
                first,
                user_prompt="hello",
                said="hello",
                message_history=[],
                deferred_tool_results=None,
            )
            assert trace.get_current_span() is request

        first_root = next(
            span for span in exporter.get_finished_spans() if span.name == "agent run"
        )
        assert first_root.context is not None
        original_id = trace.format_trace_id(first_root.context.trace_id)
        assert finish.await_args.kwargs["logfire_trace_id"] == original_id
        first_header = run.paused_state["traceparent"]
        assert first_header.split("-")[2] == trace.format_span_id(first_root.context.span_id)
        if checkpoint.startswith("legacy") or checkpoint == "cancelled-unlinked":
            del run.paused_state["traceparent"]
        expected_id = original_id
        if checkpoint.endswith("-unlinked"):
            run.logfire_trace_id = None
            expected_id = None

        with instrumentation.tracer.start_as_current_span("approval request") as approval_request:
            if checkpoint.startswith("cancelled"):
                with pytest.raises(asyncio.CancelledError):
                    await service.resume(ctx, run.id)
            else:
                await service.resume(ctx, run.id)
            assert trace.get_current_span() is approval_request

    assert finish.await_count == 2
    assert all(call.kwargs["run"] is run for call in finish.await_args_list)
    spans = exporter.get_finished_spans()
    roots = [span for span in spans if span.name == "agent run"]
    first_child = next(span for span in spans if span.name == "first model")
    assert first_child.parent == first_root.context
    if checkpoint == "no-exporter":
        assert len(roots) == 1
        assert finish.await_args.kwargs["logfire_trace_id"] is None
        assert run.logfire_trace_id == original_id
        assert run.logfire_project_url == "https://logfire.example/original"
        return
    if checkpoint.startswith("cancelled"):
        assert len(roots) == 1
        assert run.status == RunStatus.CANCELLED.value
        assert run.logfire_trace_id == expected_id
        return

    continuation = roots[1]
    assert continuation.context is not None
    resumed_child = next(span for span in spans if span.name == "resumed model")
    assert resumed_child.parent == continuation.context
    assert [link.context for link in continuation.links] == [approval_request.get_span_context()]
    resumed_id = trace.format_trace_id(continuation.context.trace_id)
    assert run.logfire_trace_id == resumed_id
    if checkpoint == "current":
        assert continuation.parent is not None
        assert continuation.parent.span_id == first_root.context.span_id
        assert resumed_id == original_id
    else:
        assert continuation.parent is None
        assert resumed_id != original_id
    _, saved_id, saved_span_id, _ = run.paused_state["traceparent"].split("-")
    assert saved_id == resumed_id
    assert saved_span_id == trace.format_span_id(continuation.context.span_id)


class TestMonthBoundary:
    def test_month_start_is_calendar_aligned(self):
        """A rolling window cannot be reconciled against an invoice."""
        moment = datetime(2026, 7, 26, 22, 30, tzinfo=UTC)
        assert month_start(moment) == datetime(2026, 7, 1, tzinfo=UTC)

    def test_a_run_of_this_month_is_weighed_against_this_month_alone(self):
        """A call past midnight on the last day re-reads its baseline: still its own month."""
        this_month = month_start()
        next_month = month_start(this_month + timedelta(days=32))
        assert budget_window(datetime.now(UTC)) == (this_month, next_month)
        assert budget_window(None) == (this_month, next_month)

    def test_an_earlier_run_is_weighed_against_the_whole_month_it_started(self):
        assert budget_window(datetime(2025, 12, 31, 23, 59, tzinfo=UTC)) == (
            datetime(2025, 12, 1, tzinfo=UTC),
            datetime(2026, 1, 1, tzinfo=UTC),
        )
        assert budget_window(datetime(2026, 2, 3, tzinfo=UTC)) == (
            datetime(2026, 2, 1, tzinfo=UTC),
            datetime(2026, 3, 1, tzinfo=UTC),
        )


class TestPrepare:
    """Assembling a run: resolve the model, open the row, gather what the agent may reach."""

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("permission", "overrides"),
        [(Perm.CONNECTIONS_MANAGE, False), (Perm.MODELS_MANAGE, True)],
    )
    async def test_web_model_override_requires_model_management(
        self, permission: Perm, overrides: bool
    ) -> None:
        ctx = replace(
            _ctx(),
            role=CUSTOM_ROLE,
            custom_role_id=uuid.uuid4(),
            role_perms=((permission, Scope.ALL),),
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        selected = uuid.uuid4()
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service, "_assemble", new=AsyncMock()) as assemble,
        ):
            await service.prepare(ctx, agent.id, surface=RunSurface.WEB, model_profile_id=selected)
        assert assemble.await_args.kwargs["model_profile_id"] == (selected if overrides else None)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("surface", "public_origin", "structured", "expects_ui"),
        [
            (RunSurface.WEB, False, False, True),
            (RunSurface.WEB, False, True, False),
            (RunSurface.WEB, True, False, False),
            (RunSurface.EMBED, False, False, False),
            (RunSurface.API, False, False, False),
            (RunSurface.SLACK, False, False, False),
        ],
    )
    async def test_only_console_text_answers_get_interactive_guidance(
        self, surface: RunSurface, public_origin: bool, structured: bool, expects_ui: bool
    ) -> None:
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(
            name="Planner",
            instructions="Use the supplied values.",
            capabilities=[
                CapabilityBindingSpec(id=key) for key in ("charts", "visuals", "artifacts")
            ],
        )
        received: list[str] = []

        def capture(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            received.append(info.instructions or "")
            return ModelResponse(parts=[TextPart("Done")])

        model = _resolved_model(transport_model=FunctionModel(capture))
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch("app.services.visual.conversation_of_run", new=AsyncMock(return_value=None)),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=model)),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4(), exposure_id=None)),
            ),
        ):
            prepared = await service.prepare(
                _ctx(),
                agent.id,
                surface=surface,
                conversation_id=uuid.uuid4(),
                public_origin=public_origin,
                output_schema={"type": "object", "properties": {"x": {"type": "string"}}}
                if structured
                else None,
            )
            assert spec.instructions == "Use the supplied values."
            assert ("## Intelligent UI" in prepared.spec.instructions) is expects_ui
            if expects_ui:
                await prepared.built.agent.run("Plan my week", deps=prepared.deps)
                assert len(received) == 1
                prompt = received[0]
                assert prompt.count("## Intelligent UI") == 1
                assert spec.instructions in prompt
                assert "```ui" in prompt
                for tool in ("create_chart", "draw", "publish_artifact"):
                    assert f"Use `{tool}` when available" in prompt

    @pytest.mark.anyio
    async def test_preparing_a_run_opens_its_row_on_the_version_that_will_execute(self):
        """Accounting and history hang off that row, so it exists before a token is spent.

        It records the version rather than the agent alone: a run that is read
        back next month has to say what it was actually running at the time.
        """
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        run = MagicMock(id=uuid.uuid4())
        conversation_id = uuid.uuid4()
        built = MagicMock()

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ) as resolve,
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=run),
            ) as create_run,
            patch("app.services.agent_runner.build_agent", return_value=built),
        ):
            prepared = await service.prepare(
                ctx,
                agent.id,
                surface=RunSurface.SLACK,
                conversation_id=conversation_id,
            )

        assert resolve.call_args.kwargs["profile_id"] == spec.model_profile_id
        opened = create_run.call_args.kwargs
        assert opened["organization_id"] == ctx.organization_id
        assert opened["agent_id"] == agent.id
        assert opened["agent_version_id"] == agent.current_version_id
        assert opened["user_id"] == ctx.user_id
        assert opened["conversation_id"] == conversation_id
        assert opened["surface"] == RunSurface.SLACK.value
        assert opened["model_label"] == "gpt-4.1"
        assert (prepared.run, prepared.agent) == (run, agent)
        assert prepared.spec.model_dump(exclude={"instructions"}) == spec.model_dump(
            exclude={"instructions"}
        )
        assert spec.instructions == ""
        assert "## AgenticOS apps and execution environments" in prepared.spec.instructions
        assert "answering through Slack" in prepared.spec.instructions
        # Streaming surfaces run their own loop and need the deps the agent was
        # built with; re-deriving them there is how the two drift apart.
        assert prepared.deps is built.deps

    @pytest.mark.anyio
    @pytest.mark.parametrize("may_view", [True, False])
    async def test_a_bound_skill_that_did_not_load_is_told_to_the_model_and_the_person(
        self, may_view
    ):
        """The run goes on without it. The model is told which one and why, so it
        says so instead of improvising the procedure; the person is told too, by
        name only where they may view the skill, and never the name of one gone."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        pinned = MagicMock(spec=Skill, id=uuid.uuid4(), organization_id=ctx.organization_id)
        pinned.name = "refunds"
        gone = uuid.uuid4()
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4(), skill_ids=[pinned.id, gone])

        async def resolve(*_: object, unavailable: list[UnavailableSkill], **__: object):
            unavailable.extend(
                [
                    UnavailableSkill(skill_id=pinned.id, reason="version_deleted", skill=pinned),
                    UnavailableSkill(skill_id=gone, reason="deleted"),
                ]
            )
            return []

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=resolve),
            patch(
                "app.services.agent_runner.accessible_ids",
                new=AsyncMock(return_value={pinned.id} if may_view else set()),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent", return_value=MagicMock()),
        ):
            prepared = await service.prepare(ctx, agent.id, surface=RunSurface.WEB)

        assert (
            "These skills are bound to you but could not be loaded for this run: "
            "`refunds` (the version it is pinned to was deleted); a skill that was deleted."
        ) in prepared.spec.instructions
        assert prepared.unavailable_skills == [
            UnavailableSkillNotice(name="refunds" if may_view else None, reason="version_deleted"),
            UnavailableSkillNotice(name=None, reason="deleted"),
        ]

    def test_a_skill_following_a_deleted_fork_is_briefed_as_such(self):
        from app.services.agent_runner import _with_unavailable_skills

        skill = MagicMock(spec=Skill, id=uuid.uuid4())
        skill.name = "refunds"
        spec = AgentSpec(name="Support", instructions="Help.")

        briefed = _with_unavailable_skills(
            spec, [UnavailableSkill(skill_id=skill.id, reason="fork_deleted", skill=skill)]
        )

        assert "`refunds` (the fork it follows was deleted)." in briefed.instructions
        assert _with_unavailable_skills(spec, []) is spec

    @pytest.mark.anyio
    async def test_a_conversation_override_onto_a_speech_model_is_refused_before_the_run(self):
        """The override comes from a socket frame or an API body, past every
        picker and past publish (#2487): a model the catalogs know is not a chat
        model is refused by name, before a run row is opened or a model called."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        override = uuid.uuid4()
        speech = replace(_resolved_model("Voice", model="gpt-4o-mini-tts"), profile_id=override)

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=speech)),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run", new=AsyncMock()
            ) as create_run,
            pytest.raises(BadRequestError) as refused,
        ):
            await service.prepare(ctx, agent.id, model_profile_id=override)

        assert refused.value.message == (
            "Model 'Voice' (gpt-4o-mini-tts) is a text-to-speech model, not a chat model - "
            "an agent cannot run on it. Pick a chat model"
        )
        assert refused.value.details == {"model_profile_id": str(override)}
        create_run.assert_not_awaited()

    @pytest.mark.anyio
    async def test_the_same_id_on_a_custom_endpoint_is_not_refused(self):
        """A `base_url` is somebody's own server, which the catalogs do not
        describe: an id the vendor uses for speech may be a chat model there."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        custom = _resolved_model("Local", model="gpt-4o-mini-tts", base_url="http://vllm:8000/v1")

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=custom)),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch("app.services.agent_runner.build_agent", return_value=MagicMock()),
        ):
            await service.prepare(ctx, agent.id, model_profile_id=uuid.uuid4())

        create_run.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_surface_that_can_show_a_compaction_notice_gets_its_sink_onto_the_deps(self):
        """Whether the person can be told a summary is running is a property of
        the *surface*, not of the run - so it is set on the built deps here
        rather than threaded through the fourteen arguments of `_assemble`.

        A surface that passes none is left as the agent was built: the field
        defaults to `None` and the compaction capability sends nowhere (#936).
        """
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        built = MagicMock()

        async def sink(event: object) -> None:
            raise AssertionError("prepare must not call the sink")

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
        ):
            prepared = await service.prepare(ctx, agent.id, on_compaction=sink)

        assert prepared.built.deps.on_compaction is sink

    @pytest.mark.anyio
    async def test_a_collection_that_is_gone_or_foreign_narrows_the_agent_instead_of_failing_the_run(
        self,
    ):
        """A collection deleted after publish makes the answer worse, not absent.

        The same skip covers a collection belonging to another organization: ids
        are resolved server-side against the caller's tenant, so a spec carrying
        a foreign id reaches nothing rather than reading across the boundary.
        """
        ctx = _ctx()
        service = AgentRunnerService(_db())
        live_id, deleted_id, foreign_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        collections = {
            live_id: MagicMock(organization_id=ctx.organization_id, collection_name="kb_live"),
            deleted_id: None,
            foreign_id: MagicMock(organization_id=uuid.uuid4(), collection_name="kb_other_tenant"),
        }
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(
            name="Support",
            collection_ids=[live_id, deleted_id, foreign_id],
            capabilities=[{"id": "knowledge"}],
        )

        async def get_collections(_db, ids):
            # A batched read: an id with no row is absent from the map, the way
            # `deleted_id` is here, rather than returning a None value.
            return {cid: collections[cid] for cid in ids if collections.get(cid) is not None}

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.knowledge_base_repo.get_by_ids",
                new=AsyncMock(side_effect=get_collections),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(ctx, agent.id)

        assert build.call_args.kwargs["resources"]["kb_collection_names"] == ["kb_live"]
        # The bound base itself travels beside its name, so the search reads that
        # base and never a same-named one the name resolves to first (#2537).
        assert build.call_args.kwargs["resources"]["kb_vector_scopes"] == {
            "kb_live": collections[live_id].vector_scope
        }

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_same_named_bound_bases_keep_both_scopes(self):
        ctx = _ctx()
        ids = [uuid.uuid4(), uuid.uuid4()]
        collections = {
            cid: SimpleNamespace(
                id=cid,
                organization_id=ctx.organization_id,
                collection_name="shared",
                vector_scope=VectorScope(tenant=ctx.organization_id, knowledge_base_id=cid),
            )
            for cid in ids
        }
        with patch(
            "app.services.agent_runner.knowledge_base_repo.get_by_ids",
            new=AsyncMock(return_value=collections),
        ):
            resources = await AgentRunnerService(_db())._bound_collections(
                AgentSpec(name="Both", collection_ids=ids, capabilities=[{"id": "knowledge"}]), ctx
            )
        assert resources["kb_collection_names"] == ["shared"]
        scope = resources["kb_vector_scopes"]["shared"]
        assert scope.knowledge_base_id == ids[0]
        assert scope.additional_knowledge_base_ids == (ids[1],)

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_same_named_base_of_another_scope_is_left_out(self):
        """Two scopes cannot be read as one union, so the second base stays out
        rather than being read under the first one's tenant."""
        ctx = _ctx()
        ids = [uuid.uuid4(), uuid.uuid4()]
        scopes = [
            VectorScope(tenant=ctx.organization_id, knowledge_base_id=ids[0]),
            VectorScope(tenant=None, knowledge_base_id=ids[1], operator_unfiled_only=True),
        ]
        collections = {
            cid: SimpleNamespace(
                id=cid,
                organization_id=ctx.organization_id,
                collection_name="shared",
                vector_scope=scope,
            )
            for cid, scope in zip(ids, scopes, strict=True)
        }
        with patch(
            "app.services.agent_runner.knowledge_base_repo.get_by_ids",
            new=AsyncMock(return_value=collections),
        ):
            resources = await AgentRunnerService(_db())._bound_collections(
                AgentSpec(name="Both", collection_ids=ids, capabilities=[{"id": "knowledge"}]), ctx
            )
        assert resources["kb_collection_names"] == ["shared"]
        assert resources["kb_vector_scopes"]["shared"] == scopes[0]

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_an_app_scoped_base_is_left_out_beside_a_same_named_org_base(self):
        """The org base is searched alone, under its own tenant."""
        ctx = _ctx()
        app_id, org_id = uuid.uuid4(), uuid.uuid4()
        bases = {
            app_id: KnowledgeBase(
                id=app_id, scope=KBScope.APP.value, organization_id=None, collection_name="handbook"
            ),
            org_id: KnowledgeBase(
                id=org_id,
                scope=KBScope.ORG.value,
                organization_id=ctx.organization_id,
                collection_name="handbook",
            ),
        }
        with patch(
            "app.services.agent_runner.knowledge_base_repo.get_by_ids",
            new=AsyncMock(return_value=bases),
        ):
            resources = await AgentRunnerService(_db())._bound_collections(
                AgentSpec(
                    name="Both", collection_ids=[app_id, org_id], capabilities=[{"id": "knowledge"}]
                ),
                ctx,
            )

        assert resources["kb_collection_names"] == ["handbook"]
        assert resources["kb_vector_scopes"] == {"handbook": bases[org_id].vector_scope}

    @pytest.mark.anyio
    async def test_preparing_a_run_resolves_every_collection_in_one_query(self):
        """`_collections` runs on every turn, so five bound collections cost
        one round trip rather than five serial reads at the front of it (#954)."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        ids = [uuid.uuid4() for _ in range(5)]
        collections = {
            cid: MagicMock(organization_id=ctx.organization_id, collection_name=f"kb{n}")
            for n, cid in enumerate(ids)
        }
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", collection_ids=ids, capabilities=[{"id": "knowledge"}])

        async def get_collections(_db, given):
            return {cid: collections[cid] for cid in given}

        kb_read = AsyncMock(side_effect=get_collections)
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch("app.services.agent_runner.knowledge_base_repo.get_by_ids", new=kb_read),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(ctx, agent.id)

        kb_read.assert_awaited_once()
        assert list(kb_read.await_args.args[1]) == ids
        assert build.call_args.kwargs["resources"]["kb_collection_names"] == [
            f"kb{n}" for n in range(5)
        ]

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("surface", [RunSurface.WEB, RunSurface.API])
    async def test_a_room_run_names_no_member_to_mcp_servers(self, surface: RunSurface) -> None:
        """What a server returns for one member would be read by everyone in the room."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())])
        build = AsyncMock(side_effect=ConnectionError("stop here"))
        with (
            patch.object(AgentRunnerService, "_in_room", new=AsyncMock(return_value=True)),
            patch.object(ConversationService, "get_conversation", new=AsyncMock()),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch("app.services.agent_runner.build_toolsets_for_agent", new=build),
            pytest.raises(ConnectionError, match="stop here"),
        ):
            await service._assemble(
                ctx,
                agent=agent,
                spec=spec,
                owner_user_id=ctx.user_id,
                surface=surface,
                conversation_id=uuid.uuid4(),
                user_name=None,
                acts_for_sender=True,
                extra_toolsets=[],
                existing_run=None,
                exposure=None,
                decided={},
                resuming={},
                already_spent={},
                already_started={},
                already_continuing={},
            )
        assert build.await_args.kwargs["identity_subject"] is None

    @pytest.mark.anyio
    @pytest.mark.parametrize("linked", [False, True])
    @pytest.mark.parametrize("resumed", [False, True, "voice"])
    @pytest.mark.parametrize(
        "surface",
        [
            RunSurface.API,
            RunSurface.WEB,
            RunSurface.MATTERMOST,
            RunSurface.SLACK,
            RunSurface.TEAMS,
            RunSurface.TELEGRAM,
            RunSurface.DISCORD,
        ],
    )
    async def test_mcp_policy_reaches_the_agent_without_channel_overrides(
        self, surface: RunSurface, linked: bool, resumed: bool | str
    ) -> None:
        """`mcp_servers` is part of the published contract, so it has to act.

        Resolved here, in the one place every surface goes through, and against
        the run's own organization - an agent's reach is a property of the agent,
        not of whichever session happens to run it.
        """
        channel = surface not in {RunSurface.WEB, RunSurface.API}
        acts_for_sender = surface is not RunSurface.API
        channel_identity_id = uuid.uuid4() if channel else None
        ctx = replace(
            _ctx(),
            subject_is_publisher_fallback=not linked,
            channel_identity_id=channel_identity_id,
        )
        run_id = uuid.uuid4()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        refs = [
            OrgMcpServerRef(connection_id=uuid.uuid4(), approval="none"),
            OrgMcpServerRef(
                connection_id=uuid.uuid4(),
                approval="writes",
                tool_approval={"search": "never", "delete": "required"},
            ),
            OrgMcpServerRef(connection_id=uuid.uuid4(), approval="all"),
            PersonalMcpServerRef(account="personal", catalog_key="notion", approval="none"),
        ]
        spec = AgentSpec(name="Support", mcp_servers=refs)

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(
                    return_value=ResolvedMcpToolsets(
                        ["linear-toolset"], [UnavailableUnreachableServer("odoo", "b")]
                    )
                ),
            ) as toolsets,
            patch("app.services.agent_runner.build_agent") as build,
        ):
            if resumed:
                await service._assemble(
                    ctx,
                    agent=agent,
                    spec=spec,
                    owner_user_id=ctx.user_id,
                    existing_run=_parked_run(
                        id=run_id,
                        user_id=ctx.user_id,
                        channel_identity_id=channel_identity_id,
                        initiated_by_publisher_fallback=not linked,
                        surface=surface.value,
                        modality="voice" if resumed == "voice" else "text",
                    ),
                    surface=surface,
                    conversation_id=None,
                    user_name=None,
                    acts_for_sender=acts_for_sender,
                    extra_toolsets=["surface-toolset"],
                    exposure=None,
                    decided={},
                    resuming={},
                    already_spent={},
                    already_started={},
                    already_continuing={},
                )
            else:
                await service.prepare(
                    ctx,
                    agent.id,
                    surface=surface,
                    acts_for_sender=acts_for_sender,
                    extra_toolsets=["surface-toolset"],
                )

        # A new turn, a resume, a call and every channel tell the model of a server that is down.
        (notice,) = build.call_args.kwargs["resources"][TURN_NOTICES_RESOURCE]
        assert "The odoo server (b) is not available this turn" in notice
        assert "odoo" not in build.call_args.args[0].instructions
        identity = toolsets.await_args.kwargs.pop("identity_subject")
        if linked and resumed != "voice":
            assert identity.user_id == ctx.user_id
            assert identity.organization_id == ctx.organization_id
            assert identity.surface == (
                "channel" if channel else "dashboard" if surface is RunSurface.WEB else "api"
            )
            assert identity.check_delegation is None
            assert identity.channel_identity_id == channel_identity_id
            if resumed:
                assert identity.run_id == run_id
        else:
            assert identity is None
        assert toolsets.await_args.kwargs == {
            "identity_agent_name": "Support",
            "organization_id": ctx.organization_id,
            "refs": refs,
            "sender_user_id": ctx.user_id if linked and acts_for_sender else None,
            "recheck_sources": False,
            # A run naming no environment is production, which swaps nothing.
            "test_connections": {},
            # Ordinary runs may attach a workspace, but this spec does not
            # bind the platform server, so there is no platform credential.
            "include_project_workspace": True,
            "platform_credential": None,
            "personal_sources": None,
            "organization_sources": None,
            # What the run's other tools are called, which no MCP tool may be (#2890).
            "taken_names": taken_tool_names(spec),
            # Whose binding each server is, for an MCP Apps page's later calls (#3450).
            "agent_id": agent.id,
            "allow_mcp_apps": surface == RunSurface.WEB and resumed != "voice",
            # A waivable tool's `never` stands only with a person who wrote to it
            # and alone reads the answer: not an API key, not a publisher stand-in.
            "with_the_person": surface is not RunSurface.API and linked,
            # No room and a chat nobody else reads: the person's own reads stay offered,
            # but only to a person - a publisher's stand-in for a visitor is not one.
            "read_alone": linked,
            # Nobody else's words are quoted into the input.
            "quotes_others": False,
            "in_room": False,
        }
        # Alongside what the surface brought, not instead of it: the WebSocket
        # chat still attaches its own, and dropping either half would leave an
        # agent silently short of tools.
        assert build.call_args.kwargs["extra_toolsets"] == ["surface-toolset", "linear-toolset"]

        if resumed:
            assert ("## Intelligent UI" in build.call_args.args[0].instructions) is (
                surface is RunSurface.WEB and resumed != "voice"
            )
        assert build.call_args.args[0].mcp_servers == refs

    @pytest.mark.anyio
    async def test_a_publisher_fallback_guest_does_not_borrow_the_publishers_mcp(self):
        """An unidentified channel visitor runs under the binding's publisher, and
        `acts_for_sender` is set on that surface - but the publisher is a stand-in,
        not a person whose own connected accounts may be reached for. Resolving one
        would speak to a third-party MCP server with the publisher's credentials on
        an anonymous guest's behalf (#1469), so no personal identity is passed, and
        the parked terms record why - so a resume refuses it too, without the
        request that carried the fact."""
        ctx = AuthContext(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role=OrgRoleName.OWNER,
            subject_is_publisher_fallback=True,
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())])

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
            patch("app.services.agent_runner.build_agent"),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)) as opened,
        ):
            prepared = await service.prepare(ctx, agent.id, acts_for_sender=True)

        assert toolsets.await_args.kwargs["sender_user_id"] is None
        assert prepared.admitted_as.subject_is_publisher_fallback is True
        # Nor their workspace: a `user`-scoped one keyed on the publisher was one
        # workspace shared by every stranger on the widget (#2027).
        assert opened.await_args.kwargs["identity"].user_id is None
        # The same fact, carried onto the row itself - a run-finished
        # notification reading `user_id` back later has no other way to
        # tell a real initiator from the publisher standing in for one
        # (#1598's own run-flood regression).
        assert create_run.call_args.kwargs["initiated_by_publisher_fallback"] is True

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("delegated", [False, True])
    @pytest.mark.parametrize("personal_binding", [False, True])
    async def test_a_key_can_delegate_mcp_without_opening_other_personal_state(
        self,
        delegated: bool,
        personal_binding: bool,
    ):
        """Codex on #2062: a key acts for its issuer, but whoever holds it is not
        them - so no memory, conversation search, kept sign-in or `user`-scoped
        workspace of theirs."""
        scopes = frozenset(Perm) if delegated else frozenset(set(Perm) - {Perm.MCP_PERSONAL_USE})
        ctx = replace(_ctx(), api_key_id=uuid.uuid4(), key_scopes=scopes)
        check = AsyncMock()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )

        with (
            patch("app.services.agent_runner._personal_mcp_check", return_value=check),
            patch.object(service, "_add_mirage_terminal", new=AsyncMock()) as terminal,
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(
                        agent,
                        AgentSpec(
                            name="Script",
                            mcp_servers=[
                                PersonalMcpServerRef(account="personal", catalog_key="notion")
                            ]
                            if personal_binding
                            else [],
                        ),
                        agent.current_version_id,
                    )
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
            patch("app.services.agent_runner.build_agent") as build,
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)) as opened,
        ):
            prepared = await service.prepare(ctx, agent.id)

        assert build.call_args.kwargs["audience"] == RunAudience(user_id=None)
        assert opened.await_args.kwargs["identity"].user_id is None

        assert toolsets.await_args.kwargs["sender_user_id"] == (ctx.user_id if delegated else None)
        identity = toolsets.await_args.kwargs["identity_subject"]
        if delegated:
            assert identity.user_id == ctx.user_id
            assert identity.surface == "api"
            assert identity.check_delegation is not None
            await identity.check_delegation()
        else:
            assert identity is None
        assert prepared.admitted_as.personal_mcp_key_id == (
            ctx.api_key_id if delegated and personal_binding else None
        )
        assert check.await_count == int(delegated and personal_binding) + int(delegated)
        assert prepared.admitted_as.acts_for_sender is False

        assert terminal.await_args.kwargs["person_id"] is None

    @pytest.mark.anyio
    @pytest.mark.parametrize("scope", ["conversation", "agent", "user", "channel"])
    async def test_an_eval_gets_a_disposable_workspace_without_a_conversation(
        self, scope: str
    ) -> None:
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(
            name="Support",
            capabilities=[
                CapabilityBindingSpec(
                    id="sandbox", config={"backend": "state", "session_scope": scope}
                )
            ],
        )
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner.build_agent"),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)) as opened,
        ):
            await service.prepare(ctx, agent.id, surface=RunSurface.EVAL, isolation=RunIsolation())
        assert opened.await_args.kwargs["identity"].conversation_id is None
        assert opened.await_args.kwargs["scope_override"] == "run"
        assert spec.capabilities[0].config["session_scope"] == scope

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_room_run_remembers_the_room_offers_nothing_personal_and_works_alone(
        self,
    ) -> None:
        """Everybody in a room reads the answer (#3902), so the run is the room's.

        It remembers the room rather than the person who asked, treats its input
        as quoting other people - nothing of the asker's own is offered, and every
        platform write waits for them - and works in a workspace of its own run,
        since a room keeps no workspace for its members to share.
        """
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(
            name="Support",
            instructions="Audience: {{user_name}}|{{user_email}}|{{groups}}.",
            capabilities=[
                CapabilityBindingSpec(
                    id="sandbox", config={"backend": "state", "session_scope": "conversation"}
                )
            ],
        )
        room_id = uuid.uuid4()
        room = MagicMock(
            id=room_id, kind="room", organization_id=ctx.organization_id, project_id=None
        )
        with (
            patch(
                "app.services.agent_runner.user_repo.get_by_id",
                new=AsyncMock(
                    return_value=MagicMock(
                        full_name="Host",
                        email="host@example.org",
                        locale="pl",
                        job_title=None,
                        time_zone="Europe/Warsaw",
                        working_hours=None,
                        about="private notes",
                    )
                ),
            ) as profile,
            patch(
                "app.services.agent_runner.group_repo.names_for_member",
                new=AsyncMock(return_value=["Finance"]),
            ) as groups,
            patch(
                "app.services.agent_runner.find_earlier_attachments",
                new=AsyncMock(return_value=None),
            ) as earlier,
            patch.object(ConversationService, "get_conversation", new=AsyncMock()) as access,
            patch(
                "app.services.agent_runner.organization_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(chat_may_waive_approvals=True)),
            ),
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=room),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
            patch("app.services.agent_runner.build_agent") as built,
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)) as opened,
        ):
            from app.schemas.local_target import LocalTarget

            with pytest.raises(BadRequestError, match="personal computer"):
                await service.prepare(
                    ctx,
                    agent.id,
                    surface=RunSurface.WEB,
                    conversation_id=room_id,
                    local=LocalTarget(folder="/work"),
                )
            with (
                patch.object(
                    service.registry,
                    "get_runnable_spec",
                    new=AsyncMock(
                        return_value=(
                            agent,
                            spec.model_copy(update={"model_credential_mode": "personal"}),
                            agent.current_version_id,
                        )
                    ),
                ),
                pytest.raises(BadRequestError, match="personal model"),
            ):
                await service.prepare(
                    ctx, agent.id, surface=RunSurface.WEB, conversation_id=room_id
                )
            access.side_effect = NotFoundError(message="Removed during handover")
            with pytest.raises(NotFoundError):
                await service.prepare(
                    ctx, agent.id, surface=RunSurface.WEB, conversation_id=room_id
                )
            create_run.assert_not_awaited()
            access.side_effect = None
            prepared = await service.prepare(
                ctx,
                agent.id,
                surface=RunSurface.WEB,
                conversation_id=room_id,
                acts_for_sender=True,
                user_name="Host",
                person_time_zone="Europe/Warsaw",
                approval_mode=ApprovalMode.APPROVE_EVERYTHING,
                request_computer_access=AsyncMock(),
            )
            assert access.await_count == 2
            assert access.await_args.kwargs["user_id"] == ctx.user_id
            assert access.await_args.kwargs["for_write"] and access.await_args.kwargs["turn"]

        assert spec.trace_content == "full"
        assert prepared.spec.trace_content == built.call_args.args[0].trace_content == "none"
        assert "Audience: a visitor||." in built.call_args.args[0].instructions
        profile.assert_not_awaited()
        groups.assert_not_awaited()
        earlier.assert_not_awaited()
        assert create_run.await_args.kwargs["was_in_room"] is True
        assert toolsets.await_args.kwargs["sender_user_id"] is None
        assert opened.await_args.kwargs["scope_override"] == "run"
        assert toolsets.await_args.kwargs["quotes_others"] is True
        assert toolsets.await_args.kwargs["in_room"] is True
        assert built.call_args.kwargs["in_room"] is True
        assert built.call_args.kwargs["request_approval"].full_chat_consent is None
        audience = built.call_args.kwargs["audience"]
        assert audience.room_key == f"room:web:{room_id}"
        assert not audience.private
        assert audience.shared_transcript

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("chat", "personal"),
        [("private", True), ("view", False), ("project", False), ("edit", False)],
    )
    async def test_personal_memory_stays_out_of_a_chat_others_read(self, chat: str, personal: bool):
        """A project's members, and anybody it is shared with - to edit or to view -
        read the transcript, so the person's profile and facts must not be put into
        it (a view share, Codex on #3959)."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        project = None
        if chat == "project":
            project = MagicMock(
                id=uuid.uuid4(),
                description=None,
                instructions="",
                backend="state",
                sandbox_connection_id=None,
                runtime=None,
            )
            project.name = "Launch"
        shares = (
            [MagicMock(shared_with=uuid.uuid4(), permission=chat)]
            if chat in {"view", "edit"}
            else []
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Writer"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch(
                "app.services.agent_runner.ProjectService.for_run",
                new=AsyncMock(return_value=project),
            ),
            patch(
                "app.services.agent_runner.conversation_share_repo.get_shares_for_conversation",
                new=AsyncMock(return_value=shares),
            ),
            patch("app.services.agent_runner.build_agent") as build,
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)),
            patch.object(service.workspaces, "open_project", new=AsyncMock(return_value=None)),
        ):
            await service.prepare(ctx, agent.id, conversation_id=uuid.uuid4())

        audience = build.call_args.kwargs["audience"]
        assert may_inject_memory(audience, allow_personal=True) is personal
        assert (
            memory_owner_key(audience, allow_personal=True) == person_owner_key(ctx.user_id)
        ) is personal

    @pytest.mark.anyio
    @pytest.mark.parametrize("aside", [False, True])
    @pytest.mark.parametrize("project_backend", ["state", "service"])
    @pytest.mark.parametrize("explicit_project_executor", [False, True])
    async def test_a_chat_in_a_project_works_in_the_projects_container(
        self,
        aside: bool,
        project_backend: str,
        explicit_project_executor: bool,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Whichever agent answers, and whatever scope its own binding asks for:
        the project's files are what the person put there for any agent to use -
        and each container its commands run in keeps the run's time zone."""
        from app.services.platform_mcp._projects import ProjectMcpContext

        monkeypatch.setattr(settings, "TIMEZONE", "Asia/Ho_Chi_Minh")
        project_context = ProjectMcpContext()
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        project = MagicMock(
            id=uuid.uuid4(),
            description=None,
            instructions="Cite sources.",
            backend=project_backend,
            sandbox_connection_id=None,
            runtime=None,
        )
        project.name = "Launch"
        heard = AsyncMock()

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Writer"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(
                    return_value=ResolvedMcpToolsets(
                        [], [], project_context=project_context if not aside else None
                    )
                ),
            ),
            patch(
                "app.services.agent_runner.ProjectService.for_run",
                new=AsyncMock(return_value=project),
            ),
            patch("app.services.agent_runner.build_agent") as build,
            patch(
                "app.services.agent_runner.find_earlier_attachments",
                new=AsyncMock(return_value=None),
            ),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)) as opened,
            patch.object(
                service.workspaces,
                "open_project",
                new=AsyncMock(return_value=_sandbox(StateBackend())),
            ) as project_files,
        ):
            prepared = await service.prepare(
                ctx,
                agent.id,
                conversation_id=uuid.uuid4(),
                on_sandbox_wait=heard,
                aside=aside,
                project_execution_target="project"
                if explicit_project_executor and project_backend == "service"
                else None,
            )

            if not aside:
                assert prepared.project_workspace is not None
                assert project_context.port is prepared.project_workspace
                factory = prepared.project_workspace.open_agent_executor
                assert factory is not None
                executor_db = _db()
                for actor in (
                    ctx,
                    replace(ctx, user_id=None),
                    replace(ctx, api_key_id=uuid.uuid4()),
                    replace(ctx, subject_is_publisher_fallback=True),
                ):
                    agent_executor = SimpleNamespace(open=AsyncMock(return_value=None))
                    with patch(
                        "app.services.agent_runner.SandboxWorkspaceService",
                        return_value=agent_executor,
                    ) as executor_service:
                        assert await factory(executor_db, actor) is None
                    executor_service.assert_called_once_with(executor_db, operation_db=service.db)
                    args = agent_executor.open.await_args
                    assert args.args[0].capabilities == []
                    assert args.kwargs["ctx"] is actor
                    assert args.kwargs["local"] is None
                    assert args.kwargs["defer_local"] is False
                    assert args.kwargs["scope_override"] is None
                    assert args.kwargs["time_zone"] == "Asia/Ho_Chi_Minh"
                    identity = args.kwargs["identity"]
                    assert identity.user_id == (str(ctx.user_id) if actor is ctx else None)

        if not aside:
            assert prepared.project_workspace is not None
            assert prepared.project_workspace.execution_target == (
                "project" if explicit_project_executor and project_backend == "service" else "agent"
            )
        assert opened.await_args.kwargs["scope_override"] == "project"
        # Handed to the open itself: preparing already opens the session (#2222).
        assert opened.await_args.kwargs["on_wait"] is heard
        assert opened.await_args.kwargs["time_zone"] == "Asia/Ho_Chi_Minh"
        assert opened.await_args.kwargs["identity"].project_id == project.id
        opened_spec = opened.await_args.args[0]
        assert opened_spec.capabilities == []
        if aside:
            project_files.assert_not_awaited()
            assert build.call_args.args[0].capabilities == []
            assert build.call_args.kwargs["extra_toolsets"] == []
        else:
            project_files.assert_awaited_once_with(ctx, project, time_zone="Asia/Ho_Chi_Minh")
        assert "## Project context" in opened_spec.instructions
        assert "Cite sources." not in opened_spec.instructions
        standing = build.call_args.kwargs["resources"][STANDING_TEXTS_RESOURCE]
        assert [text.source for text in standing if "Cite sources." in text.text] == ["project"]

    @pytest.mark.anyio
    async def test_a_fire_acting_as_its_creator_is_the_creator_on_their_terms(self):
        """Their own connections speak for it and the audience is them - but an
        event's audience writes no memory and no fire searches conversations, and
        the parked terms carry both so a resume keeps them (#2027)."""
        creator = uuid.uuid4()
        ctx = AuthContext(
            user_id=creator,
            organization_id=uuid.uuid4(),
            role=OrgRoleName.OWNER,
            fired_as_creator="event",
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Inbox", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())])

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
            patch("app.services.agent_runner.build_agent") as build,
        ):
            prepared = await service.prepare(
                ctx, agent.id, surface=RunSurface.SCHEDULE, acts_for_sender=True
            )

        assert toolsets.await_args.kwargs["sender_user_id"] == creator
        assert build.call_args.kwargs["audience"] == RunAudience(
            user_id=creator, writes_memory=False, searches_conversations=False
        )
        assert prepared.admitted_as.audience_writes_memory is False
        assert prepared.admitted_as.audience_searches_conversations is False

    @pytest.mark.anyio
    async def test_a_scheduled_runs_creator_is_notified_despite_the_mcp_gate(self):
        """`PrincipalService.for_trigger_fire` sets `subject_is_publisher_fallback=True`
        on a real, known creator - purely to keep an unattended fire from
        reaching their personal MCP connections (#1469) - not a publisher
        standing in for an anonymous visitor. `initiated_by_publisher_fallback`
        must not inherit that flag verbatim on `RunSurface.SCHEDULE`, or the
        creator's own `run_completed`/`run_failed` notification is silently
        skipped despite `AgentRun.user_id` naming them, not a stand-in."""
        ctx = AuthContext(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role=OrgRoleName.OWNER,
            subject_is_publisher_fallback=True,
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support")

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner.build_agent"),
        ):
            await service.prepare(ctx, agent.id, surface=RunSurface.SCHEDULE)

        assert create_run.call_args.kwargs["initiated_by_publisher_fallback"] is False

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_key_does_not_resume_a_run_a_person_started(self):
        """Codex on #2062: resuming acts as the run's person, which a key has no claim to."""
        keyed = replace(_ctx(), api_key_id=uuid.uuid4(), key_scopes=frozenset(Perm))
        service = AgentRunnerService(_db())
        run = _parked_run()

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.mark_running", new=AsyncMock()) as ran,
            pytest.raises(AuthorizationError, match="from a session"),
        ):
            await service.resume(keyed, run.id)

        ran.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_resumed_run_gets_its_servers_back(self):
        """The parked call may be an MCP tool, and it is answered after resume.

        Rebuilding without them would leave the model holding a tool result it
        can no longer follow up on.
        """
        ctx = _ctx()
        service = AgentRunnerService(_db())
        run = _parked_run()
        agent = MagicMock(
            id=run.agent_id, current_version_id=run.agent_version_id, system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())])

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch("app.services.agent_runner.agent_run_repo.mark_running", new=AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service, "_parked_spec", new=AsyncMock(return_value=(agent, spec))),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets(["linear-toolset"], [])),
            ) as toolsets,
            patch("app.services.agent_runner.build_agent") as build,
        ):
            build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="done"))
            build.return_value.ledger = SpendLedger()
            await service.resume(ctx, run.id)

        assert toolsets.await_args.kwargs["refs"] == spec.mcp_servers
        assert build.call_args.kwargs["extra_toolsets"] == ["linear-toolset"]

    @pytest.mark.anyio
    async def test_a_resumed_channel_run_keeps_its_binding_prompt_and_tools(self):
        """A channel run parks, a reviewer approves, and the continuation must be
        the same agent: with the platform's formatting prompt and the
        `channel_tools` capability the binding grants. Resuming without them
        answered the approval formatted for the wrong platform and with the
        channel lookups gone (#513, S14)."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        from app.agents.capabilities.channel_tools import ChannelDestination

        destination = ChannelDestination(
            bot_id=uuid.uuid4(), platform_chat_id="C1:T1", private_chat=False
        )
        directory = MagicMock(destination=destination)
        directory.details = AsyncMock(side_effect=RuntimeError("metadata unavailable"))
        directory.members = AsyncMock(side_effect=RuntimeError("metadata unavailable"))
        exposure_id = uuid.uuid4()
        run = _parked_run(exposure_id=exposure_id, surface=RunSurface.MATTERMOST.value)
        run.paused_state["channel_destination"] = destination.model_dump(mode="json")
        agent = MagicMock(
            id=run.agent_id, current_version_id=run.agent_version_id, system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support")
        exposure = MagicMock(
            id=exposure_id, prompt="Answer in Mattermost style.", tools=["get_channel_info"]
        )

        with (
            patch(
                "app.services.agent_runner.restore_directory", AsyncMock(return_value=directory)
            ) as restore,
            patch(
                "app.services.agent_runner.channel_file_sender",
                return_value=AsyncMock(return_value="sent"),
            ) as sender,
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch("app.services.agent_runner.agent_run_repo.mark_running", new=AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                "app.services.agent_runner.agent_exposure_repo.get",
                new=AsyncMock(return_value=exposure),
            ) as get_exposure,
            patch.object(service, "_parked_spec", new=AsyncMock(return_value=(agent, spec))),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="done"))
            build.return_value.ledger = SpendLedger()
            await service.resume(ctx, run.id)

        assert restore.await_args.kwargs["destination"] == destination
        assert build.call_args.kwargs["resources"]["channel_directory"] is directory
        assert sender.call_args.args[1] is directory
        assert await build.return_value.deps.send_channel_file("main.py") == "sent"
        assert get_exposure.await_args.args[1] == exposure_id
        assert get_exposure.await_args.kwargs["organization_id"] == ctx.organization_id
        built_spec = build.call_args.args[0]
        assert "Answer in Mattermost style." in built_spec.instructions
        assert "channel_tools" in {capability.id for capability in built_spec.capabilities}

    @pytest.mark.anyio
    async def test_a_resumed_run_with_no_binding_reloads_no_exposure(self):
        """The common resume has no binding, so it must not go looking one up."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        run = _parked_run()  # exposure_id is None by default
        agent = MagicMock(
            id=run.agent_id, current_version_id=run.agent_version_id, system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support")

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch("app.services.agent_runner.agent_run_repo.mark_running", new=AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                "app.services.agent_runner.agent_exposure_repo.get", new=AsyncMock()
            ) as get_exposure,
            patch.object(service, "_parked_spec", new=AsyncMock(return_value=(agent, spec))),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="done"))
            build.return_value.ledger = SpendLedger()
            await service.resume(ctx, run.id)

        get_exposure.assert_not_awaited()
        assert build.call_args.args[0].capabilities == []

    @staticmethod
    async def _period_lookups(
        ctx,
        surface: RunSurface = RunSurface.API,
        *,
        spec: AgentSpec | None = None,
        isolation: RunIsolation | None = None,
    ) -> dict[str, object]:
        """What the runner hands the factory, by argument name."""
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        run = MagicMock(id=uuid.uuid4())

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(
                        agent,
                        spec or AgentSpec(name="Support"),
                        agent.current_version_id,
                    )
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(ctx, agent.id, surface=surface, isolation=isolation)

        return {"agent_id": agent.id, "run_id": run.id, **build.call_args.kwargs}

    @pytest.mark.anyio
    async def test_a_schedule_whose_agent_carries_on_denies_what_nobody_answers(self):
        built = await self._period_lookups(
            _ctx(),
            RunSurface.SCHEDULE,
            spec=AgentSpec(name="Support", unattended_approval="continue"),
        )

        assert isinstance(built["nobody_answers"], NobodyAnswers)
        assert built["nobody_answers"].reason == NOBODY_WAITS

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("surface", "mode"),
        [
            (RunSurface.SCHEDULE, "wait"),
            (RunSurface.WEB, "continue"),
            (RunSurface.API, "continue"),
            (RunSurface.WORKFLOW, "continue"),
        ],
    )
    async def test_a_run_a_person_may_answer_keeps_parking(self, surface, mode):
        built = await self._period_lookups(
            _ctx(), surface, spec=AgentSpec(name="Support", unattended_approval=mode)
        )

        assert built["nobody_answers"] is None

    @pytest.mark.anyio
    async def test_an_eval_denies_what_nobody_answers_in_its_own_words(self):
        built = await self._period_lookups(_ctx(), RunSurface.EVAL, isolation=RunIsolation())

        assert isinstance(built["nobody_answers"], NobodyAnswers)
        assert built["nobody_answers"].reason == NOBODY_IN_AN_EVAL

    @pytest.mark.anyio
    async def test_the_hourly_breaker_meters_only_a_run_nobody_follows(self):
        """Chats keep working past the hour's share; a schedule stops at it (#3959)."""
        attended = await self._period_lookups(_ctx())
        unattended = await self._period_lookups(_ctx(), RunSurface.SCHEDULE)

        assert attended["agent_hour_spend"] is None
        with patch(
            "app.services.agent_runner.agent_run_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("1.25")),
        ) as total:
            assert await unattended["agent_hour_spend"]() == Decimal("1.25")

        assert total.call_args.kwargs["agent_id"] == unattended["agent_id"]
        assert total.call_args.kwargs["since"] == hour_start()
        assert total.call_args.kwargs["exclude_run_id"] == unattended["run_id"]

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_the_spend_the_agent_checks_its_budget_against_is_this_calendar_month(self):
        """The monthly limit is checked mid-run, against a window that matches the invoice.

        The runner hands the agent a callable rather than a number so the guard
        reads the spend at the moment it checks, not at the moment the run began.
        """
        ctx = _ctx()
        built = await self._period_lookups(ctx)

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("4.50")),
            ) as total,
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
            # Spend a retention sweep already removed the runs for. Nothing has
            # been purged in these tests, so it contributes nothing (#1420).
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
            patch(
                "app.services.spend.workflow_run_repo.node_spend_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
        ):
            spent = await built["org_period_spend"]()

        assert spent == Decimal("4.50")
        assert total.call_args.kwargs["organization_id"] == ctx.organization_id
        assert total.call_args.kwargs["since"] == month_start()
        # Closed at the next first: a call past midnight re-reads this month, not the next.
        assert total.call_args.kwargs["until"] == month_start(month_start() + timedelta(days=32))
        # The organization-wide sum narrows to no agent - that absence is the
        # difference between this lookup and the one above it.
        assert total.call_args.kwargs.get("agent_id") is None

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_run_opened_before_midnight_is_weighed_against_the_month_it_opened(
        self, monkeypatch
    ):
        """Its row is dated before the first; its caps must read that month too."""
        last_evening = month_start() - timedelta(seconds=1)

        class _BeforeMidnight(datetime):
            @classmethod
            def now(cls, tz=None):
                return last_evening

        monkeypatch.setattr("app.services.agent_runner.datetime", _BeforeMidnight)
        built = await self._period_lookups(_ctx())

        with patch(
            "app.services.agent_runner.agent_run_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("0")),
        ) as total:
            await built["agent_period_spend"]()

        assert total.call_args.kwargs["since"] == month_start(last_evening)
        assert total.call_args.kwargs["until"] == month_start()

    @pytest.mark.anyio
    async def test_the_agents_own_cap_is_metered_on_the_agents_own_spend(self):
        """The defect this pair exists to keep fixed.

        `AgentSpec.budget.monthly_usd` used to be checked against the very
        lookup above - the organization's month-to-date - so an agent with a $10
        cap was refused once *other* agents had spent $10, and its own spend was
        never isolated. The narrowing argument existed the whole time; this path
        did not pass it.
        """
        ctx = _ctx()
        built = await self._period_lookups(ctx)

        with patch(
            "app.services.agent_runner.agent_run_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("0.75")),
        ) as total:
            spent = await built["agent_period_spend"]()

        assert spent == Decimal("0.75")
        assert total.call_args.kwargs["agent_id"] == built["agent_id"]
        assert total.call_args.kwargs["organization_id"] == ctx.organization_id
        assert total.call_args.kwargs["since"] == month_start()

    @pytest.mark.anyio
    async def test_a_resumed_runs_own_prior_spend_is_not_counted_twice(self):
        """Both baselines leave this run's own row out, and the resume path is why.

        A resumed run keeps its row. It spent $6 and parked, so `finish_run` has
        committed `cost_usd = 6.00`, and `_spend_already_booked` re-seeds the
        ledger with the same $6 - which it must, or finishing the continuation
        would overwrite the cost with only what the continuation cost. Summed
        into the baseline as well, the first model request after the approval
        saw $12 against a $10 cap and refused a run with $4 of headroom (#15).

        A baseline is what *other* runs have already spent; what this one spends
        is the ledger's. On a fresh run the row is there too, at zero, so there
        is no branch to get wrong.
        """
        ctx = _ctx()
        built = await self._period_lookups(ctx)

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ) as total,
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
            # Spend a retention sweep already removed the runs for. Nothing has
            # been purged in these tests, so it contributes nothing (#1420).
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
            patch(
                "app.services.spend.workflow_run_repo.node_spend_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
        ):
            await built["agent_period_spend"]()
            agent_scoped = total.call_args.kwargs
            await built["org_period_spend"]()
            organization_scoped = total.call_args.kwargs

        assert agent_scoped["exclude_run_id"] == built["run_id"]
        # The organization's cap double-counted identically, through
        # `organization_monthly_spend`.
        assert organization_scoped["exclude_run_id"] == built["run_id"]

    @pytest.mark.anyio
    async def test_each_department_the_person_is_in_meters_its_own_month(self, monkeypatch):
        """A department's cap reads its members' month, not the organization's (#2072)."""
        finance = CappedGroup(uuid.uuid4(), "Finance", Decimal("25"))
        monkeypatch.setattr(
            "app.services.agent_runner.group_repo.capped_groups_for_member",
            AsyncMock(return_value=[finance]),
        )
        built = await self._period_lookups(_ctx())
        (limit,) = built["group_limits"]

        with patch(
            "app.services.agent_runner.agent_run_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("3")),
        ) as total:
            assert await limit.period_spend() == Decimal("3")

        assert (limit.scope, limit.limit_usd, limit.subject_name) == (
            BudgetScope.GROUP,
            Decimal("25"),
            "Finance",
        )
        assert total.call_args.kwargs["group_id"] == finance.id
        assert total.call_args.kwargs["exclude_run_id"] == built["run_id"]

    @pytest.mark.anyio
    async def test_a_department_is_metered_over_the_window_it_is_given(self, monkeypatch):
        finance = CappedGroup(uuid.uuid4(), "Finance", Decimal("25"))
        monkeypatch.setattr(
            "app.services.agent_runner.group_repo.capped_groups_for_member",
            AsyncMock(return_value=[finance]),
        )
        since, until = datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 1, tzinfo=UTC)
        (limit,) = await AgentRunnerService(_db())._group_limits(
            _ctx(), exclude_run_id=uuid.uuid4(), since=since, until=until
        )

        with patch(
            "app.services.agent_runner.agent_run_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("3")),
        ) as total:
            await limit.period_spend()

        assert (total.call_args.kwargs["since"], total.call_args.kwargs["until"]) == (since, until)

    @pytest.mark.anyio
    async def test_a_run_nobody_started_answers_to_no_department(self):
        """A trigger or a channel stranger is in no department, so none of their caps apply."""
        keyless = AuthContext(user_id=None, organization_id=uuid.uuid4(), role="member")

        assert (
            await AgentRunnerService(_db())._group_limits(keyless, exclude_run_id=uuid.uuid4())
            == []
        )

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_resumed_run_answers_to_its_starters_departments(self):
        """Codex on #2062: a resume ran under the approver's departments, so the
        starter's cap stopped holding the spend recorded against it."""
        approver = _ctx()
        starter = uuid.uuid4()
        run = _parked_run(user_id=starter, initiated_by_publisher_fallback=False)

        departments = AgentRunnerService._department_context(approver, run)

        assert departments is not None and departments.user_id == starter
        assert AgentRunnerService._department_context(approver, None) is approver

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields",
        [
            {"user_id": None},
            {"trigger_id": uuid.uuid4()},
            {"routine_origin_id": uuid.uuid4(), "routine_kind": "watch"},
            {"routine_origin_id": uuid.uuid4(), "trigger_id": None},
            {"surface": RunSurface.PROACTIVE.value},
        ],
        ids=["nobody", "routine", "watch", "deleted-routine", "background"],
    )
    async def test_a_resumed_run_nobody_started_answers_to_no_department(self, fields):
        service = AgentRunnerService(_db())
        run = _parked_run(**{"user_id": uuid.uuid4(), **fields})

        assert service._department_context(_ctx(), run) is None
        assert await service._group_limits(None, exclude_run_id=run.id) == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "stand_in",
        [{"subject_is_publisher_fallback": True}, {"fired_as_creator": "schedule"}],
    )
    async def test_a_stand_in_authority_answers_to_no_department(self, monkeypatch, stand_in):
        """Codex on #2062: a trigger's creator or a widget's publisher is named on the
        run as its authority, and their department's cap refused the automation."""
        lookup = AsyncMock(return_value=[CappedGroup(uuid.uuid4(), "Finance", Decimal("25"))])
        monkeypatch.setattr("app.services.agent_runner.group_repo.capped_groups_for_member", lookup)
        named = AuthContext(
            user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member", **stand_in
        )

        assert (
            await AgentRunnerService(_db())._group_limits(named, exclude_run_id=uuid.uuid4()) == []
        )
        lookup.assert_not_awaited()


class TestSpendReporting:
    @pytest.mark.anyio
    async def test_monthly_spend_counts_from_the_first_of_the_month(self):
        """The figure shown next to a monthly budget has to be the one it enforces."""
        ctx = _ctx()
        agent_id = uuid.uuid4()

        with patch(
            "app.services.agent_runner.agent_run_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("12.34")),
        ) as total:
            spent = await AgentRunnerService(_db()).monthly_spend(ctx, agent_id=agent_id)

        assert spent == Decimal("12.34")
        assert total.call_args.kwargs["organization_id"] == ctx.organization_id
        assert total.call_args.kwargs["since"] == month_start()
        assert total.call_args.kwargs["agent_id"] == agent_id

    @pytest.mark.anyio
    async def test_window_spend_includes_ingestion_and_direct_workflow_fees(self) -> None:
        ctx = _ctx()
        db = _db()
        since = month_start()
        with (
            patch(
                "app.services.spend.workflow_run_repo.node_spend_since",
                new=AsyncMock(return_value=Decimal("0.4")),
            ),
            patch(
                "app.services.spend.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("10")),
            ),
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("2.5")),
            ) as ingestion,
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("1")),
            ),
        ):
            until = since.replace(day=5)
            window = await AgentRunnerService(db).window_spend(ctx, since=since, until=until)
        assert window.total == Decimal("13.9")
        assert window.retained == Decimal("1")
        ingestion.assert_awaited_once_with(
            db, organization_id=ctx.organization_id, since=since, until=until
        )

    @pytest.mark.anyio
    async def test_the_organizations_month_includes_what_ingestion_embedded(self):
        """The organization's cap is a cap on the bill, not on one kind of line
        item - and ingestion spend is the half of the bill runs cannot see."""
        ctx = _ctx()

        with (
            patch(
                "app.services.spend.workflow_run_repo.node_spend_since",
                new=AsyncMock(return_value=Decimal("0.4")),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("10")),
            ),
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("2.5")),
            ) as ingested,
            # Spend a retention sweep already removed the runs for. Nothing has
            # been purged in these tests, so it contributes nothing (#1420).
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
        ):
            spent = await AgentRunnerService(_db()).monthly_spend(ctx)

        assert spent == Decimal("12.9")
        assert ingested.call_args.kwargs["organization_id"] == ctx.organization_id
        assert ingested.call_args.kwargs["since"] == month_start()

    @pytest.mark.anyio
    async def test_an_agents_month_does_not_carry_ingestion_spend(self):
        """Indexing a shared knowledge base is nobody's agent's spend - charging
        it to whichever agent runs first would exhaust that agent's cap for work
        every agent shares."""
        ctx = _ctx()

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("10")),
            ),
            patch("app.services.spend.ingestion_spend_repo.sum_cost_since") as ingested,
        ):
            spent = await AgentRunnerService(_db()).monthly_spend(ctx, agent_id=uuid.uuid4())

        assert spent == Decimal("10")
        ingested.assert_not_called()


class TestAPlanThatOutlivesTheTurn:
    """A plan store is one pydantic-ai run's, and here a run is one turn - so the
    checklist an agent wrote in one message was gone by the next, and the agent
    answered that no plan existed and it had never created one (#1077)."""

    @pytest.mark.anyio
    async def test_a_fresh_turn_seeds_the_plan_its_conversation_left(self):
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        conversation = MagicMock(
            overhead_tokens=None,
            reminder_state=None,
            plan_items=[{"id": "aa11", "content": "Write the fix", "status": "in_progress"}],
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=conversation),
            ),
            patch("app.services.agent_runner.build_agent"),
        ):
            prepared = await service.prepare(ctx, agent.id, conversation_id=uuid.uuid4())

        items = await prepared.plan_store.get_items()
        assert [(item.content, item.status.value) for item in items] == [
            ("Write the fix", "in_progress")
        ]

    @pytest.mark.anyio
    async def test_a_fresh_turn_does_not_seed_a_finished_one(self):
        """The other half of #1077, filed as #1221: `keep_plan` stores completed
        steps too, so a thread whose plan was finished in August opened in
        November with the tail reminder calling it "your current plan"."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support", model_profile_id=uuid.uuid4())
        conversation = MagicMock(
            overhead_tokens=None,
            reminder_state=None,
            plan_items=[
                {"id": "aa11", "content": "Write the fix", "status": "completed"},
                {"id": "bb22", "content": "Ship it", "status": "cancelled"},
            ],
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=conversation),
            ),
            patch("app.services.agent_runner.build_agent"),
        ):
            prepared = await service.prepare(ctx, agent.id, conversation_id=uuid.uuid4())

        assert await prepared.plan_store.get_items() == []

    @pytest.mark.anyio
    async def test_a_resume_starts_from_the_plan_the_run_parked_with(self):
        """Both copies exist on a resume, and the park's is the newer one: it was
        seeded from the conversation when that run began and then worked on."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        run = _parked_run(
            conversation_id=uuid.uuid4(),
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "plan": [{"id": "bb22", "content": "Ship the fix", "status": "in_progress"}],
            },
        )
        agent = MagicMock(
            id=run.agent_id, current_version_id=run.agent_version_id, system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support")
        stale = MagicMock(
            overhead_tokens=None,
            reminder_state=None,
            plan_items=[{"id": "aa11", "content": "Write the fix", "status": "pending"}],
        )

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch("app.services.agent_runner.agent_run_repo.mark_running", new=AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service, "_parked_spec", new=AsyncMock(return_value=(agent, spec))),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=stale),
            ),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
            patch("app.services.agent_runner.build_agent") as build,
        ):
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="done"))
            build.return_value.ledger = SpendLedger()
            await service.resume(ctx, run.id)

        store = build.call_args.kwargs["resources"][PLANNING_STORE_RESOURCE]
        assert [item.content for item in await store.get_items()] == ["Ship the fix"]

    @pytest.mark.anyio
    async def test_a_resume_keeps_the_files_the_run_generated_before_it_parked(self):
        """A starting image for `generate_video` must be one the run itself made, and
        a resume builds fresh deps: without the parked list, a clip approved after a
        park could not start from the picture drawn before it."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        run = _parked_run(
            conversation_id=uuid.uuid4(),
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "generated_files": ["a1b2_image.png"],
            },
        )
        agent = MagicMock(id=run.agent_id, current_version_id=run.agent_version_id, kind="agent")
        spec = AgentSpec(name="Support")
        stale = MagicMock(
            overhead_tokens=None,
            reminder_state=None,
            plan_items=[{"id": "aa11", "content": "Write the fix", "status": "pending"}],
        )

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch("app.services.agent_runner.agent_run_repo.mark_running", new=AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service, "_parked_spec", new=AsyncMock(return_value=(agent, spec))),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=stale),
            ),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
            patch("app.services.agent_runner.build_agent") as build,
        ):
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="done"))
            build.return_value.ledger = SpendLedger()
            build.return_value.deps = AgentDeps()
            await service.resume(ctx, run.id)

        assert build.return_value.deps.generated_files == {"a1b2_image.png"}


class TestRecordedConversationState:
    """The overhead, the reminder cadence and the plan a build seeds from - all
    off one read of the conversation, so a thread with none still costs one
    SELECT."""

    @pytest.mark.anyio
    async def test_no_conversation_id_reads_nothing(self):
        """A run with no thread has nothing to seed and does not touch the row."""
        with patch(
            "app.services.agent_runner.conversation_repo.get_conversation_by_id",
            new=AsyncMock(),
        ) as fetch:
            result = await AgentRunnerService(_db())._recorded_conversation_state(None)

        assert (result.overhead, result.reminder_state, result.plan) == (None, None, None)
        fetch.assert_not_called()

    @pytest.mark.anyio
    async def test_a_missing_conversation_seeds_nothing(self):
        """A conversation_id that resolves to no row seeds a fresh build."""
        with patch(
            "app.services.agent_runner.conversation_repo.get_conversation_by_id",
            new=AsyncMock(return_value=None),
        ):
            result = await AgentRunnerService(_db())._recorded_conversation_state(uuid.uuid4())

        assert (result.overhead, result.reminder_state, result.plan) == (None, None, None)

    @pytest.mark.anyio
    async def test_every_recorded_value_comes_from_one_read(self):
        """Overhead, cadence and the plan are returned together from a single fetch."""
        conversation = MagicMock(
            overhead_tokens=3_865,
            reminder_state={"request_count": 4},
            plan_items=[{"id": "aa11", "content": "Write the fix", "status": "in_progress"}],
        )
        with patch(
            "app.services.agent_runner.conversation_repo.get_conversation_by_id",
            new=AsyncMock(return_value=conversation),
        ) as fetch:
            recorded = await AgentRunnerService(_db())._recorded_conversation_state(uuid.uuid4())

        assert recorded.overhead == 3_865
        assert recorded.reminder_state == {"request_count": 4}
        assert [item["content"] for item in recorded.plan or []] == ["Write the fix"]
        assert fetch.await_count == 1


class TestReadingRunHistory:
    """The two reads behind the run-history surface, scoped in the service so
    the route never touches the repository - and so the tenant boundary has one
    home rather than two."""

    @pytest.mark.anyio
    async def test_listing_runs_scopes_to_the_callers_organization(self):
        """A listing is read for the caller's org, never for all of them, and the
        filter and page pass straight through."""
        ctx = _ctx()
        agent_id = uuid.uuid4()
        rows = ([MagicMock(), MagicMock()], 2)

        with patch(
            "app.services.agent_runner.agent_run_repo.list_runs",
            new=AsyncMock(return_value=rows),
        ) as listed:
            items, total = await AgentRunnerService(_db()).list_runs(
                ctx, agent_id=agent_id, skip=10, limit=25
            )

        assert (items, total) == rows
        assert listed.call_args.kwargs["organization_id"] == ctx.organization_id
        assert listed.call_args.kwargs["agent_id"] == agent_id
        assert listed.call_args.kwargs["skip"] == 10
        assert listed.call_args.kwargs["limit"] == 25

    @pytest.mark.anyio
    async def test_getting_a_run_reads_it_within_the_callers_organization(self):
        """The single read carries the org id so it can only ever return a row
        the caller's organization owns."""
        ctx = _ctx()
        run_id = uuid.uuid4()
        run = MagicMock(id=run_id)

        with patch(
            "app.services.agent_runner.agent_run_repo.get_run",
            new=AsyncMock(return_value=run),
        ) as fetched:
            got = await AgentRunnerService(_db()).get_run(ctx, run_id)

        assert got is run
        assert fetched.call_args.args[1] == run_id
        assert fetched.call_args.kwargs["organization_id"] == ctx.organization_id

    @pytest.mark.anyio
    async def test_a_run_in_another_organization_is_not_found(self):
        """The repository filters on organization, so a foreign id returns no row
        - and a tenant cannot tell a neighbour's run from one that never was."""
        ctx = _ctx()
        run_id = uuid.uuid4()

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.get_run",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await AgentRunnerService(_db()).get_run(ctx, run_id)


class TestWhatAParkedCallRecords:
    """Enough for a surface to put the decision in front of somebody.

    Before this, a run parked and `/chat` could only name a queue: the client had
    a panel for deciding inline and nothing ever gave it anything to show. The
    detail is kept where the row is created rather than read back afterwards,
    which would be a query per parked call to recover what this object had in hand.
    """

    @pytest.mark.anyio
    async def test_a_parked_call_records_the_row_the_decision_goes_against(self):
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
        )
        request = MagicMock(
            tool_call_id="tc-1",
            tool_name="write_file",
            tool_args={"path": "/a.txt"},
            describe=None,
            routine_consented_by=None,
        )

        await channel(request)

        # The id is allocated here, not by the database: parking touches no session,
        # so the row is written afterwards against this id (agenticos#169).
        [parked] = channel.requested
        assert isinstance(parked.approval_id, uuid.UUID)
        assert channel.parked == {str(parked.approval_id): "tc-1"}
        # The model's own id as well as the row's: one addresses the decision, the
        # other addresses the card already on screen.
        assert parked.tool_call_id == "tc-1"
        assert parked.tool_name == "write_file"
        assert parked.tool_args == {"path": "/a.txt"}

    @pytest.mark.anyio
    async def test_a_second_call_after_a_decision_records_nothing_new(self):
        """A decision is consumed on use, so an approved call runs rather than
        parking again - and nothing is put back in front of anybody."""
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            decided={"tc-1": MagicMock()},
        )

        await channel(MagicMock(tool_call_id="tc-1", tool_name="write_file", tool_args={}))

        assert channel.requested == []


def _writes_a_note(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """A model that writes `notes.txt` on every turn, then answers."""
    last = messages[-1]
    if isinstance(last, ModelRequest) and any(isinstance(p, UserPromptPart) for p in last.parts):
        return ModelResponse(
            parts=[ToolCallPart("write_file", {"path": "notes.txt", "content": "kept"})]
        )
    return ModelResponse(parts=[TextPart("done")])


class TestTheRunWorksInTheWorkspaceItOpened:
    """`execute` and `iterate` hand the run the workspace `prepare` opened.

    Left to the capability, a run continuing a history that names another
    workspace - the last turn's on a host the agent has since moved off, a
    conversation restored from another environment - is refused outright by
    Pydantic AI, and a run without one works in the capability's in-memory
    fallback while the stored document goes untouched.
    """

    async def _a_history_from_elsewhere(
        self, agent: Agent[None, str], root: Path
    ) -> list[ModelMessage]:
        earlier = await agent.run("first", workspace=Workspace(LocalWorkspaceBackend(root)))
        return earlier.all_messages()

    def _prepared_with(self, agent: Agent[None, str], document: StateBackend) -> PreparedRun:
        prepared = _prepared()
        prepared.built.agent = agent
        prepared.built.deps = AgentDeps()
        prepared.built.usage_limits = None
        prepared.workspace = MagicMock(workspace=document_workspace(document))
        return prepared

    @pytest.mark.anyio
    async def test_execute_writes_into_the_opened_workspace(self, tmp_path):
        agent = Agent(
            FunctionModel(_writes_a_note), capabilities=[build_workspace(include_execute=False)]
        )
        history = await self._a_history_from_elsewhere(agent, tmp_path)
        document = StateBackend()

        await self._prepared_with(agent, document).execute(
            "next", message_history=history, deferred_tool_results=None
        )

        assert document.read_bytes("/notes.txt") == b"kept"

    @pytest.mark.anyio
    async def test_iterate_writes_into_the_opened_workspace(self, tmp_path):
        agent = Agent(
            FunctionModel(_writes_a_note), capabilities=[build_workspace(include_execute=False)]
        )
        history = await self._a_history_from_elsewhere(agent, tmp_path)
        document = StateBackend()

        async with self._prepared_with(agent, document).iterate(
            "next", message_history=history
        ) as run:
            async for _ in run:
                pass

        assert document.read_bytes("/notes.txt") == b"kept"

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("elsewhere", ["another-organization", "another-connection"])
    async def test_a_history_naming_someone_else_s_workspace_never_reaches_it(
        self, tmp_path, elsewhere
    ):
        """A transcript can carry any ref - copied, restored, or written while the
        agent ran on another host - and the run must still work only where the
        runner opened it: another organization's document and another
        connection's session are left exactly as they were."""
        theirs = StateBackend()
        if elsewhere == "another-organization":
            foreign: Workspace = document_workspace(theirs, key="dc-another-organization")
        else:

            class _OtherHost(LocalWorkspaceBackend):
                @property
                def ref(self) -> WorkspaceRef:
                    return WorkspaceRef(provider=f"sandboxd:{uuid.uuid4()}", id="xc-theirs")

            foreign = Workspace(_OtherHost(tmp_path))
        agent = Agent(
            FunctionModel(_writes_a_note), capabilities=[build_workspace(include_execute=False)]
        )
        history = (await agent.run("first", workspace=foreign)).all_messages()
        before = (dict(theirs.files), sorted(p.name for p in tmp_path.iterdir()))
        ours = StateBackend()

        await self._prepared_with(agent, ours).execute(
            "next", message_history=history, deferred_tool_results=None
        )

        assert ours.read_bytes("/notes.txt") == b"kept"
        assert (dict(theirs.files), sorted(p.name for p in tmp_path.iterdir())) == before

    @pytest.mark.anyio
    async def test_without_one_the_history_is_refused_rather_than_silently_rehomed(self, tmp_path):
        """What the explicit workspace prevents, pinned so a library change that
        made it unnecessary - or made it silent - is noticed."""
        agent = Agent(
            FunctionModel(_writes_a_note), capabilities=[build_workspace(include_execute=False)]
        )
        history = await self._a_history_from_elsewhere(agent, tmp_path)

        with pytest.raises(UserError, match="none of the agent's workspace capabilities"):
            await agent.run("next", message_history=history)


class TestFilesAcrossOneTurn:
    """What arrived with the message, and what the turn produced.

    Both are routed by `execute` rather than by its caller, and for the same
    reason: where an attachment goes depends on whether the agent has a workspace,
    and the workspace is closed before the call returns.
    """

    @pytest.mark.anyio
    async def test_an_attachment_is_routed_against_the_workspace_the_run_opened(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.workspace = MagicMock()
        service.prepare = AsyncMock(return_value=prepared)
        service._run = AsyncMock(
            return_value=RunSegment(output="answered", run=prepared.run, tool_calls=[], settled={})
        )
        built = AsyncMock(return_value="a prompt with a reference")

        with patch("app.services.agent_runner.AttachmentRouter") as router:
            router.return_value.build_prompt = built
            router.return_value.context = "\n---\na reference"
            await service.execute(
                MagicMock(), uuid.uuid4(), "look at this", attachments=[MagicMock()]
            )

        # The workspace, not the conversation: the router writes the file where
        # the agent can read it, and only `prepare` knows whether there is one.
        assert router.call_args.args[0] is prepared.workspace.workspace
        assert service._run.await_args.kwargs["user_prompt"] == "a prompt with a reference"
        # And what it appended travels to the transcript, for the next turn's history.
        assert service._run.await_args.kwargs["attachment_context"] == "\n---\na reference"

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_with_the_guardrail_a_key_in_a_file_s_briefing_is_recorded_cleared(self):
        key = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.workspace = MagicMock()
        prepared.spec = AgentSpec(
            name="Ops",
            capabilities=[
                CapabilityBindingSpec(id="guardrails", config={"redact_secrets_in": True})
            ],
        )
        service.prepare = AsyncMock(return_value=prepared)
        service._run = AsyncMock(
            return_value=RunSegment(output="answered", run=prepared.run, tool_calls=[], settled={})
        )

        with patch("app.services.agent_runner.AttachmentRouter") as router:
            router.return_value.build_prompt = AsyncMock(return_value="look at this")
            router.return_value.context = f"\n---\nTOKEN={key}"
            await service.execute(
                MagicMock(), uuid.uuid4(), "look at this", attachments=[MagicMock()]
            )

        recorded = service._run.await_args.kwargs["attachment_context"]
        assert recorded.startswith("\n---\nTOKEN=[redacted") and key not in recorded

    @pytest.mark.anyio
    async def test_a_turn_with_no_attachments_builds_no_prompt(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.outbound = []
        prepared.outbound_refused = []
        service.prepare = AsyncMock(return_value=prepared)
        service._run = AsyncMock(
            return_value=RunSegment(output="answered", run=prepared.run, tool_calls=[], settled={})
        )

        with patch("app.services.agent_runner.AttachmentRouter") as router:
            await service.execute(MagicMock(), uuid.uuid4(), "hello")

        router.assert_not_called()

    @pytest.mark.anyio
    async def test_what_the_turn_produced_reaches_the_caller(self):
        """Through a list it passes in, because the workspace is closed before this
        returns - a run-scoped one is released outright."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        produced = MagicMock()
        prepared.outbound = [produced]
        prepared.outbound_refused = ["/huge.csv"]
        service.prepare = AsyncMock(return_value=prepared)
        service._run = AsyncMock(
            return_value=RunSegment(output="answered", run=prepared.run, tool_calls=[], settled={})
        )

        outbound: list[Any] = []
        refused: list[str] = []
        await service.execute(
            MagicMock(),
            uuid.uuid4(),
            "make me a report",
            outbound=outbound,
            outbound_refused=refused,
        )

        assert outbound == [produced]
        assert refused == ["/huge.csv"]

    @pytest.mark.anyio
    async def test_the_tool_calls_a_turn_made_reach_the_caller(self):
        """A channel run reads a chart off what the turn called, not off the row
        - it writes no messages (#205) - so `execute` hands the calls back
        through the list it was given, the same way it hands back the files."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.outbound = []
        prepared.outbound_refused = []
        service.prepare = AsyncMock(return_value=prepared)
        drew = RecordedToolCall(tool_call_id="c-1", tool_name="create_chart", args={}, result="{}")
        service._run = AsyncMock(
            return_value=RunSegment(
                output="answered", run=prepared.run, tool_calls=[drew], settled={}
            )
        )

        called: list[RecordedToolCall] = []
        await service.execute(MagicMock(), uuid.uuid4(), "chart it", tool_calls=called)

        assert called == [drew]

    @pytest.mark.anyio
    async def test_a_caller_that_cannot_deliver_files_asks_for_none(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.outbound = [MagicMock()]
        prepared.outbound_refused = []
        service.prepare = AsyncMock(return_value=prepared)
        service._run = AsyncMock(
            return_value=RunSegment(output="answered", run=prepared.run, tool_calls=[], settled={})
        )

        answer, _run = await service.execute(MagicMock(), uuid.uuid4(), "hello")

        assert answer == "answered"

    @pytest.mark.anyio
    async def test_a_run_with_no_workspace_produces_nothing_to_send(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()

        await service._collect_outbound(prepared)

        assert prepared.outbound == []

    @pytest.mark.anyio
    async def test_independent_executor_outputs_survive_untouched_project_files(self):
        prepared = _prepared()
        prepared.workspace = _sandbox(StateBackend())
        executor = MagicMock()
        from app.services.run_project_workspace import RunProjectWorkspace

        actor = _ctx()
        selector = RunProjectWorkspace(
            prepared.workspace.workspace,
            actor,
            audience=RunAudience(user_id=actor.user_id),
            granted_scopes=frozenset(),
        )
        selector.agent_workspace = executor
        selector.agent_workspace_at_start = {"existing.txt"}
        prepared.project_workspace = selector
        with patch("app.services.agent_runner.files_written", new_callable=AsyncMock) as written:
            written.return_value = SimpleNamespace(attachments=["report.txt"], refused=[])
            await AgentRunnerService._collect_outbound(prepared)
        written.assert_awaited_once_with(executor.workspace, {"existing.txt"})
        assert prepared.outbound == ["report.txt"]

    @pytest.mark.anyio
    async def test_what_the_workspace_gained_is_read_before_it_closes(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.workspace = MagicMock()
        prepared.workspace_at_start = {"/run.py"}

        with patch("app.services.agent_runner.files_written", new_callable=AsyncMock) as written:
            written.return_value = MagicMock(attachments=["a file"], refused=["/huge.csv"])
            await service._collect_outbound(prepared)

        assert written.await_args.args[1] == {"/run.py"}
        assert prepared.outbound == ["a file"]
        assert prepared.outbound_refused == ["/huge.csv"]


def _sandbox(document: StateBackend) -> OpenWorkspace:
    """A container workspace as the runner holds one: recorded, and opened on first use.

    Over a stored document rather than a local directory, because skills are written
    to `/workspace/skills` - the container's own root, and not a path a test may
    create on the machine running it.
    """
    recorder = RecordingWorkspace(
        document_workspace(document),
        db=MagicMock(),
        organization_id=uuid.uuid4(),
        session_key="xc-1",
        agent_id=uuid.uuid4(),
    )
    return OpenWorkspace(
        workspace=recorder, kind="service", scope="run", scope_key="xc-1", row_id=None
    )


def _skill() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="reconcile",
        version=1,
        latest_version_id=uuid.uuid4(),
        description="Match the ledger",
        content="Run reconcile.py.",
        manifest_metadata={},
        resources=[
            SimpleNamespace(
                name="reconcile.py", description=None, content="print('ok')", encoding="utf8"
            )
        ],
    )


class TestASandboxIsSetUpOnFirstUse:
    """A turn that never touches its sandbox never opens it (#2248).

    Writing the skills and listing the workspace were the first operations of every
    turn, so a conversation's first message waited on a container start before the
    model saw a token - and every turn paid a round trip per skill file.
    """

    @pytest.mark.anyio
    @pytest.mark.parametrize("has_skills", [True, False])
    async def test_preparing_the_run_does_not_touch_the_sandbox(self, has_skills: bool):
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        document = StateBackend()
        sandbox = _sandbox(document)

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Books"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(
                service.skills,
                "resolve_for_agent",
                new=AsyncMock(return_value=[_skill()] if has_skills else []),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner.build_agent") as build,
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=sandbox)),
        ):
            prepared = await service.prepare(_ctx(), agent.id)

        recorder = cast("RecordingWorkspace", sandbox.workspace)
        assert not recorder.touched
        assert document.files == {}
        # Told where its skills are before they are written: they will be there by
        # the time anything it does in the sandbox can look. And not told of any
        # when it has none.
        instructions = build.call_args.args[0].instructions
        assert (SKILLS_ROOT in instructions) is has_skills
        if not has_skills:
            return
        # Said before the writes, so not as though they had landed (Codex, #2248).
        assert "the first time you use the workspace" in instructions
        assert "refused by the workspace" in instructions

        await recorder.exists("anything")

        assert prepared.materialised_skills is not None
        assert f"{SKILLS_ROOT}/reconcile/reconcile.py" in prepared.materialised_skills.written
        assert prepared.workspace_at_start is not None
        assert any(path.endswith("reconcile/SKILL.md") for path in prepared.workspace_at_start)

    @pytest.mark.anyio
    async def test_an_untouched_sandbox_is_not_listed_on_the_way_out(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.workspace = _sandbox(StateBackend())
        prepared.materialised_skills = MagicMock()
        prepared.ctx = _ctx()

        with (
            patch("app.services.agent_runner.files_written", new_callable=AsyncMock) as written,
            patch("app.services.agent_runner.collect_changes", new_callable=AsyncMock) as changes,
        ):
            await service._collect_outbound(prepared)
            await service._propose_skill_changes(prepared)

        written.assert_not_awaited()
        changes.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_used_sandbox_is_compared_with_what_its_first_use_found(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.workspace = _sandbox(StateBackend())
        recorder = cast("RecordingWorkspace", prepared.workspace.workspace)
        await recorder.wrapped.write_text("before.txt", "there already")
        _start_turn_on_first_use(recorder, prepared, [], {})

        await recorder.write_text("chart.png", "made this turn")
        await service._collect_outbound(prepared)

        assert prepared.workspace_at_start is not None
        assert [file.filename for file in prepared.outbound] == ["chart.png"]

    @pytest.mark.anyio
    async def test_a_sandbox_s_first_use_writes_the_candidate_skill_body(self):
        """An eval of a proposed skill change serves the proposal through
        `load_capability`; the file the sandbox's shell reads has to say the same."""
        document = StateBackend()
        prepared = _prepared()
        prepared.workspace = _sandbox(document)
        recorder = cast("RecordingWorkspace", prepared.workspace.workspace)
        skill = _skill()
        _start_turn_on_first_use(
            recorder,
            prepared,
            [skill],
            {skill.id: SkillBody(description="Proposed.", content="New body.")},
        )

        await recorder.write_text("notes.txt", "first use")

        body = document.read_bytes(f"{SKILLS_ROOT}/reconcile/SKILL.md").decode()
        assert "New body." in body
        assert "Run reconcile.py." not in body


class TestAThreadsEarlierAttachmentsAreBroughtBack:
    """A file whose turn failed before it reached the workspace (#2481).

    Linked to its message, so it cannot be attached again; nothing wrote it later,
    and the next turn's model reported it missing. A later turn puts it back.
    """

    @staticmethod
    async def _prepare(
        workspace: OpenWorkspace,
        earlier: object | None,
        ctx: AuthContext | None = None,
        *,
        resumed: MagicMock | None = None,
        spec: AgentSpec | None = None,
        use_workspace: bool = True,
        resolve_skills: AsyncMock | None = None,
    ):
        """`prepare`, or with `resumed` the same assembly continuing that parked run."""
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        restored: list[str] = []
        assemble = service._assemble

        async def continuing(*args, **kwargs):
            if resumed is not None:
                kwargs["existing_run"] = resumed
            return await assemble(*args, **kwargs)

        async def restore(target, found, *, can_parse: bool) -> None:
            assert can_parse is (
                workspace.parses_documents or bool(spec and spec.skip_document_text_companions)
            )
            restored.append("restored")
            await target.write_text("uploads/0000-report.csv", "month,total")

        with (
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=SimpleNamespace(role="member", role_perms=None)),
            ),
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(
                        agent,
                        spec or AgentSpec(name="Books"),
                        agent.current_version_id,
                    )
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(
                service.skills,
                "resolve_for_agent",
                new=resolve_skills or AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch(
                "app.services.agent_runner.conversation_share_repo.get_shares_for_conversation",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.agent_runner.find_earlier_attachments",
                new=AsyncMock(return_value=earlier),
            ) as find,
            patch("app.services.agent_runner.restore_earlier_attachments", new=restore),
            patch("app.services.agent_runner.build_agent") as build,
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=workspace)),
            patch.object(service, "_assemble", new=continuing),
        ):
            ctx = ctx or _ctx()
            conversation_id = uuid.uuid4()
            prepared = await service.prepare(ctx, agent.id, conversation_id=conversation_id)
            prepared_only = list(restored)
            # The run's first operation in the workspace, inside the patches: a
            # sandbox's set-up waits for it.
            if use_workspace:
                await workspace.workspace.exists("anything")

        if find.await_count:
            assert prepared.earlier_attachments_checked is use_workspace
            kwargs = dict(find.await_args.kwargs)
            screen = kwargs.pop("screen")
            # Without a guardrail, nothing is screened.
            guarded = spec is not None and any(b.id == "guardrails" for b in spec.capabilities)
            assert (screen is None) == (not guarded)
            assert kwargs == {
                "conversation_id": conversation_id,
                "organization_id": ctx.organization_id,
                "user_id": ctx.user_id,
                "agent_id": agent.id,
                "can_parse": workspace.parses_documents
                or bool(spec and spec.skip_document_text_companions),
            }
        return prepared, build.call_args.args[0].instructions, prepared_only, restored, find

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_an_untouched_sandbox_leaves_restoration_open(self):
        prepared, _, _, restored, _ = await self._prepare(
            _sandbox(StateBackend()), earlier=MagicMock(), use_workspace=False
        )
        assert prepared.earlier_attachments_checked is False
        assert restored == []

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_they_are_looked_for_with_the_agents_input_edge(self):
        """A turn the edge would refuse can still end interrupted, so what is put
        back is screened with the same guardrail the edge runs."""
        guarded = AgentSpec(
            name="Books",
            capabilities=[
                CapabilityBindingSpec(id="guardrails", config={"blocked_keywords_in": "salary"})
            ],
        )

        *_, find = await self._prepare(_sandbox(StateBackend()), earlier=None, spec=guarded)

        screen = find.await_args.kwargs["screen"]
        with pytest.raises(GuardrailBlocked):
            screen("the salary table")
        assert screen("the sales table").action != "block"

    @pytest.mark.anyio
    async def test_a_sandbox_puts_them_back_on_first_use_before_its_snapshot(self):
        """Not while preparing - that would open a container for a turn that may
        never use it - and before the snapshot, so a file put back is not posted
        as something this turn made."""
        sandbox = _sandbox(StateBackend())

        prepared, instructions, while_preparing, restored, _ = await self._prepare(
            sandbox, earlier=MagicMock()
        )

        assert while_preparing == []
        assert "stopped before it finished" in instructions
        assert restored == ["restored"]
        assert prepared.workspace_at_start is not None
        assert any(path.endswith("0000-report.csv") for path in prepared.workspace_at_start)

    @pytest.mark.anyio
    async def test_restoration_honors_the_agents_document_setting_without_lit(self):
        sandbox = _sandbox(StateBackend())
        assert not sandbox.parses_documents
        spec = AgentSpec(name="Books", skip_document_text_companions=True)

        _, _, _, restored, find = await self._prepare(sandbox, earlier=MagicMock(), spec=spec)

        assert restored == ["restored"]
        assert find.await_args.kwargs["can_parse"] is True

    @pytest.mark.anyio
    async def test_a_stored_workspace_puts_them_back_while_the_run_is_prepared(self):
        stored = OpenWorkspace(
            workspace=document_workspace(StateBackend()),
            kind="state",
            scope="conversation",
            scope_key="c-1",
            row_id=None,
        )

        prepared, instructions, while_preparing, _, _ = await self._prepare(
            stored, earlier=MagicMock()
        )

        assert while_preparing == ["restored"]
        assert "stopped before it finished" in instructions
        assert prepared.workspace_at_start is not None
        assert any(path.endswith("0000-report.csv") for path in prepared.workspace_at_start)

    @pytest.mark.anyio
    async def test_a_thread_without_any_is_told_nothing(self):
        _, instructions, _, restored, _ = await self._prepare(
            _sandbox(StateBackend()), earlier=None
        )

        assert restored == []
        assert "stopped before it finished" not in instructions

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "ctx",
        [
            replace(_ctx(), api_key_id=uuid.uuid4()),
            replace(_ctx(), subject_is_publisher_fallback=True),
            replace(_ctx(), user_id=None),
        ],
        ids=["api-key", "publisher-for-a-visitor", "nobody-signed-in"],
    )
    async def test_a_caller_who_did_not_attach_the_files_puts_nothing_back(self, ctx: AuthContext):
        """A key's holder, or a publisher standing in for a visitor, is not the
        person whose attachments these are - the workspace identity refuses both
        subjects for the same reason (#2027)."""
        _, instructions, _, restored, find = await self._prepare(
            _sandbox(StateBackend()), earlier=MagicMock(), ctx=ctx
        )

        find.assert_not_awaited()
        assert restored == []
        assert "stopped before it finished" not in instructions

    @pytest.mark.anyio
    async def test_the_briefing_does_not_claim_the_files_are_back(self):
        """On a sandbox it is said before the writes run, and a write can be refused -
        so it says where to look and what to say if a file is not there."""
        _, instructions, _, _, _ = await self._prepare(
            _sandbox(StateBackend()), earlier=MagicMock()
        )

        assert "is written back" not in instructions
        assert "if it is still not there, say it could not be put back" in instructions

    @pytest.mark.anyio
    async def test_a_resumed_run_keeps_the_skill_versions_it_served_and_adds_the_new(self):
        ctx = _ctx()
        before, now = uuid.uuid4(), uuid.uuid4()
        resumed = MagicMock(
            environment_id=None,
            routine_origin_id=None,
            user_id=ctx.user_id,
            key_scopes=None,
            initiated_by_publisher_fallback=False,
            skill_version_ids=[before],
        )

        prepared, *_ = await self._prepare(
            _sandbox(StateBackend()),
            earlier=None,
            ctx=ctx,
            resumed=resumed,
            resolve_skills=AsyncMock(
                return_value=[_served_skill("refunds", before), _served_skill("shipping", now)]
            ),
        )

        assert prepared.run.skill_version_ids == [before, now]

    @pytest.mark.anyio
    async def test_skills_bound_while_the_capability_is_off_reach_neither_prompt_nor_workspace(
        self,
    ):
        """Switched off means none are loaded, sandbox or not - the Builder says so."""
        bound = _served_skill("refunds", uuid.uuid4())
        spec = AgentSpec.model_validate(
            {
                "name": "Books",
                "skill_ids": [str(bound.id)],
                "capabilities": [{"id": "skills", "enabled": False}],
            }
        )
        resolve = AsyncMock(
            side_effect=lambda ctx, skill_ids, **_: [
                skill for skill in (bound,) if skill.id in skill_ids
            ]
        )
        document = StateBackend()

        prepared, instructions, *_ = await self._prepare(
            _sandbox(document), earlier=None, spec=spec, resolve_skills=resolve
        )

        assert [call.args[1] for call in resolve.await_args_list] == [[]]
        assert prepared.run.skill_version_ids == []
        assert SKILLS_ROOT not in instructions
        assert prepared.materialised_skills is None or not prepared.materialised_skills.written

    @pytest.mark.anyio
    async def test_context_and_collections_kept_while_switched_off_are_not_resolved(self):
        """Neither reaches a run whose capability is off, so neither is read for it."""
        from app.services.context import ContextService

        spec = AgentSpec.model_validate(
            {
                "name": "Books",
                "context_ids": [str(uuid.uuid4())],
                "collection_ids": [str(uuid.uuid4())],
                "capabilities": [
                    {"id": "context", "enabled": False},
                    {"id": "knowledge", "enabled": False},
                ],
            }
        )
        contexts = AsyncMock(return_value=[])
        collections = AsyncMock(return_value={})

        with (
            patch.object(ContextService, "resolve_for_agent", new=contexts),
            patch("app.services.agent_runner.knowledge_base_repo.get_by_ids", new=collections),
        ):
            await self._prepare(_sandbox(StateBackend()), earlier=None, spec=spec)

        assert [call.args[1] for call in contexts.await_args_list] == [[]]
        assert [call.args[1] for call in collections.await_args_list] == [[]]

    @pytest.mark.anyio
    async def test_a_run_records_its_specialists_skill_versions_from_one_resolve_each(self):
        """The specialist's skills are the ones it was built with, not resolved again."""
        own, specialist = (
            _served_skill("refunds", uuid.uuid4()),
            _served_skill("invoices", uuid.uuid4()),
        )
        spec = AgentSpec.model_validate(
            {
                "name": "Books",
                "skill_ids": [str(own.id)],
                "capabilities": [
                    {"id": "skills"},
                    {
                        "id": "subagents",
                        "config": {
                            "inline": [
                                {
                                    "name": "billing",
                                    "description": "Bills.",
                                    "instructions": "Bill.",
                                    "skill_ids": [str(specialist.id)],
                                    "capabilities": [{"id": "skills"}],
                                }
                            ]
                        },
                    },
                ],
            }
        )
        resolve = AsyncMock(
            side_effect=lambda ctx, skill_ids, **_: [
                skill for skill in (own, specialist) if skill.id in skill_ids
            ]
        )

        prepared, *_ = await self._prepare(
            _sandbox(StateBackend()), earlier=None, spec=spec, resolve_skills=resolve
        )

        assert prepared.run.skill_version_ids == [
            own.latest_version_id,
            specialist.latest_version_id,
        ]
        assert [call.args[1] for call in resolve.await_args_list] == [[own.id], [specialist.id]]

    @pytest.mark.anyio
    @pytest.mark.parametrize(("before", "after"), [(True, None), (False, False), (None, None)])
    async def test_a_resumed_run_s_skill_uses_are_unknown_until_its_segment_is_written(
        self, before: bool | None, after: bool | None
    ):
        """A segment that dies after the resume must not read as recorded with no uses."""
        ctx = _ctx()
        resumed = MagicMock(
            environment_id=None,
            routine_origin_id=None,
            user_id=ctx.user_id,
            key_scopes=None,
            initiated_by_publisher_fallback=False,
            skill_version_ids=[],
            skill_uses_recorded=before,
        )

        prepared, *_ = await self._prepare(
            _sandbox(StateBackend()), earlier=None, ctx=ctx, resumed=resumed
        )

        assert prepared.run.skill_uses_recorded is after

    @pytest.mark.anyio
    async def test_a_run_its_own_person_resumes_looks_again(self):
        """Its sandbox may first be used after the park, when the fresh half's
        first-use set-up never ran - and the run then completes, closing the window
        on files it never put back."""
        ctx = _ctx()
        resumed = MagicMock(
            environment_id=None,
            routine_origin_id=None,
            user_id=ctx.user_id,
            key_scopes=None,
            initiated_by_publisher_fallback=False,
            started_at=datetime.now(UTC),
        )

        _, instructions, _, restored, find = await self._prepare(
            _sandbox(StateBackend()), earlier=MagicMock(), ctx=ctx, resumed=resumed
        )

        find.assert_awaited_once()
        assert restored == ["restored"]
        assert "stopped before it finished" in instructions

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "resumed",
        [
            MagicMock(
                environment_id=None,
                routine_origin_id=None,
                user_id=uuid.uuid4(),
                key_scopes=None,
                initiated_by_publisher_fallback=False,
                started_at=datetime.now(UTC),
            ),
            MagicMock(
                environment_id=None,
                routine_origin_id=None,
                key_scopes=["agents:run"],
                initiated_by_publisher_fallback=False,
                started_at=datetime.now(UTC),
            ),
        ],
        ids=["released-by-another-approver", "started-by-a-key"],
    )
    async def test_a_resume_for_somebody_else_puts_nothing_back(self, resumed: MagicMock):
        """An approver's resume opens the approver's workspace, and a key's run never
        looked in the first place."""
        ctx = _ctx()
        if resumed.key_scopes is not None:
            resumed.user_id = ctx.user_id

        _, _, _, restored, find = await self._prepare(
            _sandbox(StateBackend()), earlier=MagicMock(), ctx=ctx, resumed=resumed
        )

        find.assert_not_awaited()
        assert restored == []


class TestSkillChangesARunProposed:
    """What an agent wrote to its skills, on the way out of the run.

    Recorded rather than applied: a skill is instructions every bound agent
    follows, so an agent editing one directly would rewrite what another agent
    does inside a conversation nobody reviewed.
    """

    @pytest.mark.anyio
    async def test_the_run_records_how_many_tool_calls_it_repaired(self):
        """So run history - and the per-model breakdown - shows which models send
        broken JSON (#2105)."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        # A resumed run is the same row: what its earlier segment counted stays.
        prepared.run.tool_args_repaired = 3
        prepared.built.repairs = RepairTally(count=2)

        with patch(
            "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
        ) as finish_run:
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert finish_run.await_args.kwargs["tool_args_repaired"] == 5

    @pytest.mark.anyio
    async def test_the_run_records_the_calls_it_left_for_a_person(self):
        """The morning briefing's "left for you to finish" (#3959)."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.approvals.held_back = 2

        with patch(
            "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
        ) as finish_run:
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert finish_run.await_args.kwargs["held_back_calls"] == 2

    @pytest.mark.anyio
    async def test_the_run_row_keeps_the_cache_split_its_cost_came_from(self):
        """`input_tokens` includes the cache reads and writes, priced apart - the
        row keeps how many of each, so a run can be reconciled with the provider's
        console (#2170)."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.ledger.record(
            "claude-sonnet-5-5",
            RequestUsage(input_tokens=1000, cache_read_tokens=700, cache_write_tokens=200),
            "anthropic",
        )

        with patch(
            "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
        ) as finish_run:
            await service.finish(prepared, status=RunStatus.COMPLETED)

        finished = finish_run.await_args.kwargs
        assert (finished["cache_read_tokens"], finished["cache_write_tokens"]) == (700, 200)

    def test_a_resumed_runs_opening_balance_carries_its_cache_split(self):
        run = MagicMock(
            model_label="claude-sonnet-5-5",
            input_tokens=1000,
            output_tokens=10,
            cache_read_tokens=700,
            cache_write_tokens=200,
            cost_usd=Decimal("1"),
            cost_is_partial=False,
        )
        parked = datetime(2026, 12, 12, 9, 40, tzinfo=UTC)
        (entry,) = _spend_already_booked(run, parked_at=parked)
        assert (entry.cache_read_tokens, entry.cache_write_tokens) == (700, 200)
        # #3959 review: booked in the hour it was spent, not the hour it resumed.
        assert entry.booked_at == parked

    @pytest.mark.anyio
    async def test_what_the_agent_changed_becomes_a_proposal(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.ctx = MagicMock(organization_id=uuid.uuid4())
        prepared.workspace = MagicMock()
        prepared.materialised_skills = MagicMock()
        change = MagicMock()
        record = AsyncMock(return_value=[MagicMock()])
        service.proposals = MagicMock(record=record)

        with (
            patch("app.services.agent_runner.collect_changes", return_value=[change]) as collected,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        collected.assert_called_once()
        assert record.await_args.args[1] == [change]

    @pytest.mark.anyio
    async def test_a_recording_failure_does_not_replace_the_runs_own_outcome(self):
        """It runs in the same `finally` that records what the run cost, so a name
        taken since must not turn a completed run into a storage error."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.ctx = MagicMock(organization_id=uuid.uuid4())
        prepared.workspace = MagicMock()
        prepared.materialised_skills = MagicMock()
        service.proposals = MagicMock(record=AsyncMock(side_effect=RuntimeError("name taken")))

        with (
            patch("app.services.agent_runner.collect_changes", return_value=[MagicMock()]),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert finish.call_args.kwargs["status"] == RunStatus.COMPLETED.value

    @pytest.mark.anyio
    async def test_a_change_is_proposed_for_the_fork_the_run_was_bound_to(self):
        """A fork with no versions of its own serves a main version; the binding says
        which line the change is for."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        skill_id, fork_id = uuid.uuid4(), uuid.uuid4()
        own_main, specialists_fork = uuid.uuid4(), uuid.uuid4()

        def bound(skill: uuid.UUID, fork: uuid.UUID) -> dict[str, str]:
            return {"skill_id": str(skill), "fork_id": str(fork)}

        specialist = {
            "name": "billing",
            "description": "Bills.",
            "instructions": "Bill.",
            "skill_ids": [str(own_main), str(specialists_fork)],
            "skill_bindings": [bound(own_main, uuid.uuid4()), bound(specialists_fork, fork_id)],
        }
        prepared.spec = AgentSpec.model_validate(
            {
                "name": "Books",
                "skill_ids": [str(skill_id), str(own_main)],
                "skill_bindings": [bound(skill_id, fork_id)],
                "capabilities": [{"id": "subagents", "config": {"inline": [specialist]}}],
            }
        )
        prepared.ctx = MagicMock(organization_id=uuid.uuid4())
        prepared.workspace = MagicMock()
        prepared.materialised_skills = MagicMock()
        service.proposals = MagicMock(record=AsyncMock())

        with patch("app.services.agent_runner.collect_changes", return_value=[MagicMock()]):
            await service._propose_skill_changes(prepared)

        assert service.proposals.record.await_args.kwargs["forks"] == {
            skill_id: fork_id,
            specialists_fork: fork_id,
        }

    @pytest.mark.anyio
    async def test_a_run_that_left_its_skills_alone_proposes_nothing(self):
        """The ordinary case. A proposal per run would make the queue meaningless."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.ctx = MagicMock(organization_id=uuid.uuid4())
        prepared.workspace = MagicMock()
        prepared.materialised_skills = MagicMock()
        service.proposals = MagicMock(record=AsyncMock())

        with (
            patch("app.services.agent_runner.collect_changes", return_value=[]),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        service.proposals.record.assert_not_called()

    @pytest.mark.anyio
    async def test_a_run_with_no_workspace_proposes_nothing(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        service.proposals = MagicMock(record=AsyncMock())

        with patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        service.proposals.record.assert_not_called()


class TestTheRunsBudgetReachesAmbientCalls:
    """The runner opens the run's guard around the agent, so a capability's own
    `Agent` - a reminder, a summary, a query rewrite - is refused at a cap too.

    `guarded_by` existed before anything opened it, which left every ambient
    budget check a silent no-op (agenticos#1808); these pin both entry points.
    """

    @staticmethod
    def _exhausted(prepared: PreparedRun) -> None:
        prepared.built.budget.can_afford_next_request = AsyncMock(return_value=False)
        prepared.built.budget.assert_within_budget = AsyncMock(
            side_effect=BudgetExceeded(
                limit_usd=Decimal("1"), spent_usd=Decimal("1"), scope=BudgetScope.AGENT
            )
        )

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_execute_refuses_an_ambient_call_at_the_cap(self):
        prepared = _prepared()
        self._exhausted(prepared)
        seen: dict[str, bool] = {}

        async def run(*_args: Any, **_kwargs: Any) -> MagicMock:
            seen["affordable"] = await can_afford_ambient_call()
            with pytest.raises(BudgetExceeded):
                await assert_ambient_budget()
            return MagicMock()

        prepared.built.agent.run = run
        await prepared.execute("hi", message_history=None, deferred_tool_results=None)

        assert seen == {"affordable": False}

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_iterate_refuses_an_ambient_call_at_the_cap(self):
        prepared = _prepared()
        self._exhausted(prepared)
        seen: dict[str, bool] = {}

        class _Iteration:
            async def __aenter__(self) -> _Iteration:
                seen["affordable"] = await can_afford_ambient_call()
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

        prepared.built.agent.iter = MagicMock(return_value=_Iteration())
        async with prepared.iterate("hi", message_history=None):
            pass

        assert seen == {"affordable": False}

    @pytest.mark.anyio
    async def test_outside_a_run_an_ambient_call_is_not_refused(self):
        assert await can_afford_ambient_call() is True


class TestTheRunsImpersonationReachesRecordWrites:
    """The runner opens the run's impersonation flag around the agent, so a record a
    tool writes - which starts a table trigger's run - knows how the run started."""

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("impersonated", [True, False])
    async def test_execute_opens_the_flag(self, impersonated: bool):
        prepared = _prepared()
        prepared.built.deps.impersonated = impersonated
        seen: list[bool] = []

        async def run(*_args: Any, **_kwargs: Any) -> MagicMock:
            seen.append(run_impersonated())
            return MagicMock()

        prepared.built.agent.run = run
        await prepared.execute("hi", message_history=None, deferred_tool_results=None)

        assert seen == [impersonated]
        assert run_impersonated() is False

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("impersonated", [True, False])
    async def test_iterate_opens_the_flag(self, impersonated: bool):
        prepared = _prepared()
        prepared.built.deps.impersonated = impersonated
        seen: list[bool] = []

        class _Iteration:
            async def __aenter__(self) -> _Iteration:
                seen.append(run_impersonated())
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

        prepared.built.agent.iter = MagicMock(return_value=_Iteration())
        async with prepared.iterate("hi", message_history=None):
            pass

        assert seen == [impersonated]
        assert run_impersonated() is False


class TestRunAccounting:
    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_failed_run_still_records_its_cost(self):
        """A budget that ignores failures is not a budget."""
        service = AgentRunnerService(_db())
        ledger = SpendLedger()
        ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")
        prepared = _prepared(ledger)
        prepared.earlier_attachments_checked = True

        with patch(
            "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
        ) as finish:
            await service.finish(prepared, status=RunStatus.FAILED, error="boom")

        assert prepared.run.earlier_attachments_checked is True
        recorded = finish.call_args.kwargs
        assert recorded["status"] == RunStatus.FAILED.value
        assert recorded["cost_usd"] == Decimal("2.00")
        assert recorded["error"] == "boom"

    @pytest.mark.anyio
    async def test_partial_pricing_is_flagged_on_the_run(self):
        service = AgentRunnerService(_db())
        ledger = SpendLedger()
        ledger.record(
            "mystery-model", RequestUsage(input_tokens=1000, output_tokens=1000), "openai"
        )
        prepared = _prepared(ledger)

        with patch(
            "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
        ) as finish:
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert finish.call_args.kwargs["cost_is_partial"] is True

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_budget_stop_is_not_recorded_as_a_failure(self):
        """It is the platform working; an operator filtering for problems should not see it."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(
            side_effect=BudgetExceeded(
                limit_usd=Decimal("1"), spent_usd=Decimal("1.2"), scope=BudgetScope.AGENT
            )
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch.object(service, "_notify", new=AsyncMock()) as notify,
        ):
            output, _ = await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert output == ""
        assert finish.call_args.kwargs["status"] == RunStatus.BUDGET_EXCEEDED.value
        # The stop is also reported: a run started from Slack or a schedule
        # ends silently otherwise, and the first anybody hears of the limit is
        # somebody asking why the agent went quiet.
        assert notify.call_args.kwargs["status"] is RunStatus.BUDGET_EXCEEDED

    @pytest.mark.anyio
    async def test_a_guardrail_block_is_its_own_outcome_not_a_failure(self):
        """A refusal, recorded like `BUDGET_EXCEEDED` rather than `FAILED`.

        The clause does not re-raise, so `execute` returns the empty answer, and
        the stored `error` is the guardrail's safe message - the edge and the
        refusal, never the content that tripped it.
        """
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(
            side_effect=GuardrailBlocked(
                edge="input", message="This request was blocked by an input guardrail."
            )
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch.object(service, "_notify", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            output, _ = await service.execute(
                _ctx(),
                uuid.uuid4(),
                "hello",
                steering=SteeringInbox(transcript={None: ["previous correction"]}),
            )

        assert record.await_args.kwargs["steers"] is None
        assert output == ""
        assert finish.call_args.kwargs["status"] == RunStatus.GUARDRAIL_BLOCKED.value
        assert finish.call_args.kwargs["error"] == "This request was blocked by an input guardrail."

    @pytest.mark.anyio
    async def test_a_run_stopped_for_looping_is_its_own_outcome_and_says_why(self):
        """Not a failure: the guard warned the model and stopped it when it looped
        again (#2086). The reason names the tools, never their arguments."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(
            side_effect=ToolLoopStopped("Stopped: the agent called `search` 4 times in a row.")
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch.object(service, "_notify", new=AsyncMock()),
        ):
            output, _ = await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert output == ""
        assert finish.call_args.kwargs["status"] == RunStatus.LOOP_STOPPED.value
        assert "`search`" in finish.call_args.kwargs["error"]

    @pytest.mark.anyio
    async def test_a_successful_run_returns_its_answer(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.deps.generated_files = {"first-party-photo.png"}
        generated_files: set[str] = set()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="the answer"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        ):
            output, _ = await service.execute(
                _ctx(), uuid.uuid4(), "hello", generated_files=generated_files
            )

        assert output == "the answer"
        assert generated_files == {"first-party-photo.png"}
        assert finish.call_args.kwargs["status"] == RunStatus.COMPLETED.value

    @pytest.mark.anyio
    async def test_an_answer_in_the_agents_schema_is_handed_over_as_an_object(self):
        """The text is the object as a JSON block, for a surface that shows text;
        the object itself goes to the caller that asked for it, and the shape a
        caller replaced the version's with reaches `prepare`."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output={"score": 87}))
        schema = {"type": "object", "properties": {"score": {"type": "integer"}}}

        structured: list[dict[str, Any]] = []
        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)) as prepare,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            output, _ = await service.execute(
                _ctx(), uuid.uuid4(), "score it", output_schema=schema, structured=structured
            )

        assert output == '```json\n{\n  "score": 87\n}\n```'
        assert structured == [{"score": 87}]
        assert prepare.await_args.kwargs["output_schema"] == schema

    @pytest.mark.anyio
    async def test_a_ceiling_on_one_run_reaches_prepare(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="ok"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)) as prepare,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "go", run_limit_usd=Decimal("0.5"))

        assert prepare.await_args.kwargs["run_limit_usd"] == Decimal("0.5")

    @pytest.mark.anyio
    async def test_a_text_answer_leaves_the_structured_list_empty(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="the answer"))

        structured: list[dict[str, Any]] = []
        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello", structured=structured)

        assert structured == []

    @pytest.mark.anyio
    async def test_an_unexpected_error_propagates_but_is_still_accounted(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(side_effect=RuntimeError("provider down"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            pytest.raises(RuntimeError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert finish.call_args.kwargs["status"] == RunStatus.FAILED.value

    @pytest.mark.anyio
    async def test_a_failed_run_records_the_refusal_and_not_the_provider(self, caplog):
        """The stored `error` is read in run history weeks later by anyone who
        can see the run, and a model client puts the failing request in its
        message - so a tenant's own endpoint, with the key still in its query
        string, was being served to every member (#676). The text stays in the
        log, where an operator already looks."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        vendor_text = "401 from https://llm.acme.internal/v1/chat?api_key=sk-live-9f2c"
        prepared.built.agent.run = AsyncMock(side_effect=RuntimeError(vendor_text))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            caplog.at_level(logging.ERROR, logger="app.services.agent_runner"),
            pytest.raises(RuntimeError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert finish.call_args.kwargs["error"] == (
            "The run did not finish (RuntimeError) - retry it, and check the agent's "
            "model profile if it keeps failing. The server log has the full error."
        )
        # The endpoint and status stay in the log; the credential in the query
        # string is redacted there by the PII filter when installed (#440), so this
        # asserts the part present either way.
        assert "401 from https://llm.acme.internal/v1/chat" in caplog.text


class TestBeingToldTheRunStarted:
    @pytest.mark.anyio
    async def test_the_caller_has_the_run_before_the_model_and_keeps_it_when_it_fails(self):
        """An eval attempt links its run this way, so a run that fails or is stopped is
        still found - which only holds if what the caller wrote is committed with it."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        commits: dict[str, int] = {}
        told: list[object] = []

        async def started(run) -> None:
            told.append(run)
            commits["started"] = service.db.commit.await_count

        async def model(*args, **kwargs):
            commits["model"] = service.db.commit.await_count
            raise RuntimeError("503 from the provider")

        prepared.built.agent.run = AsyncMock(side_effect=model)
        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            pytest.raises(RuntimeError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello", started=started)

        assert told == [prepared.run]
        # Committed between the two, so what the caller wrote outlives the failure.
        assert commits["model"] > commits["started"]


class TestWhatAFailedRunIsAllowedToSay:
    """`run_failure_summary` - the one sentence `agent_runs.error` may hold.

    A stored column with a longer life and a wider audience than an HTTP body:
    the row is on `AgentRunRead` and rendered in run history to every member who
    can read it. The rule is #423's, one surface over (#676).
    """

    def test_a_provider_client_reaches_the_row_as_its_class_and_nothing_else(self):
        summary = run_failure_summary(
            RuntimeError("connect to https://llm.acme.internal/v1?api_key=sk-live-9f2c failed")
        )

        assert summary == (
            "The run did not finish (RuntimeError) - retry it, and check the agent's "
            "model profile if it keeps failing. The server log has the full error."
        )

    @pytest.mark.security
    def test_a_content_filter_refusal_is_specific_without_its_provider_payload(self):
        from pydantic_ai.exceptions import ContentFilterError

        summary = run_failure_summary(ContentFilterError("private provider details: sk-live-test"))
        assert "content filter" in summary.lower()
        assert "retry it" not in summary
        assert "private provider" not in summary
        assert "sk-live-test" not in summary

    @pytest.mark.security
    @pytest.mark.parametrize(
        "error", [None, "https://private.example/?api_key=secret", "arbitrary historical error"]
    )
    def test_unknown_stored_errors_are_not_copied_into_shared_transcripts(self, error):
        from app.agents.failures import stored_failure_summary

        assert stored_failure_summary(error) is None

    @pytest.mark.parametrize("legacy", [False, True])
    def test_a_stored_content_filter_refusal_is_readable(self, legacy):
        from app.agents.failures import CONTENT_FILTER_SUMMARY, stored_failure_summary

        stored = (
            "The run did not finish (ContentFilterError) - retry it"
            if legacy
            else CONTENT_FILTER_SUMMARY
        )
        assert stored_failure_summary(stored) == CONTENT_FILTER_SUMMARY

    def test_a_run_at_its_step_limit_is_told_where_the_limit_is(self):
        from pydantic_ai.exceptions import UsageLimitExceeded

        summary = run_failure_summary(UsageLimitExceeded("The next request would exceed 50"))

        assert "max_steps" in summary
        assert "retry it" not in summary

    def test_spent_output_retries_say_the_schema_refused_it_and_never_the_answer(self):
        from pydantic import TypeAdapter, ValidationError
        from pydantic_ai import StructuredDict

        schema = {"type": "object", "properties": {"tier": {"enum": ["hot"]}}}
        with pytest.raises(ValidationError) as refused:
            TypeAdapter(StructuredDict(schema, validate=True)).validate_python(
                {"tier": "PRIVATE_VALUE"}
            )
        exhausted = UnexpectedModelBehavior(f"Exceeded maximum output retries ({OUTPUT_RETRIES})")
        exhausted.__cause__ = refused.value

        summary = run_failure_summary(exhausted)

        assert summary.startswith(SCHEMA_MISMATCH)
        assert "PRIVATE_VALUE" not in summary

    def test_spent_output_retries_with_no_schema_refusal_say_the_form_was_wrong(self):
        """A model that kept answering in prose where an object was asked for."""
        summary = run_failure_summary(
            UnexpectedModelBehavior(f"Exceeded maximum output retries ({OUTPUT_RETRIES})")
        )

        assert summary.startswith("The model did not give its answer in the form asked for")

    def test_another_unexpected_behaviour_is_still_only_named(self):
        summary = run_failure_summary(UnexpectedModelBehavior("Received empty model response"))

        assert "(UnexpectedModelBehavior)" in summary
        assert "empty model response" not in summary

    def test_a_provider_out_of_credit_is_not_told_to_retry(self):
        """A 402 is refused again until somebody adds credit; the body, which
        names the account, stays in the log."""
        summary = run_failure_summary(
            ModelHTTPError(402, "anthropic/claude-sonnet-5.5", body={"user_id": "org_31x"})
        )

        assert "HTTP 402" in summary
        assert "Add credit to the provider account" in summary
        assert "retry it" not in summary
        assert "org_31x" not in summary

    def test_a_provider_status_survives_because_it_is_what_a_person_acts_on(self):
        """404 is a model the profile names and the provider does not have, 401 a
        credential, 429 a rate limit - all four are `ModelHTTPError`, so a bare
        class name would take away every failure a person can fix themselves.
        `ModelHTTPError.__str__` carries the response body; the status code is an
        `int` and carries nothing."""
        raised = ModelHTTPError(
            status_code=404,
            model_name="gpt-5-turbo",
            body={"error": "https://llm.acme.internal/v1?api_key=sk-live-9f2c"},
        )

        summary = run_failure_summary(raised)

        assert summary.startswith("The run did not finish (ModelHTTPError, HTTP 404) - ")
        assert "select an available model before retrying" in summary
        assert "sk-live-9f2c" not in summary

    def test_a_task_group_is_unwrapped_to_the_failure_it_is_hiding(self):
        """MCP toolsets and delegated runs sit on anyio task groups, so their
        failures arrive as an `ExceptionGroup` - whose own name diagnoses
        nothing, and which would spend the status code on exactly the failures
        most likely to carry one."""
        raised = ExceptionGroup(
            "unhandled errors in a TaskGroup",
            [ModelHTTPError(status_code=401, model_name="gpt-5", body="bad key")],
        )

        assert run_failure_summary(raised).startswith(
            "The run did not finish (ModelHTTPError, HTTP 401) - "
        )

    def test_our_own_refusal_is_kept_whole_because_we_wrote_it(self):
        """A message written in this repository, and the most useful thing an
        operator can be shown - replacing "No model profile is configured for
        this agent" with a class name answers the question the row is opened to
        ask with a shrug."""
        assert (
            run_failure_summary(BadRequestError(message="No model profile is configured"))
            == "No model profile is configured"
        )


class TestWhatANonStreamingRunRecords:
    """The transcript, written by the runner rather than by each surface.

    Four surfaces reached `_run` and recorded nothing: the embedded widget, a
    channel mention, the HTTP API and every resumed run. An organization was
    billed for an answer given to a visitor on a client's site, with no row
    saying what was asked or what was said back. The channel bot did write two
    lines of text and dropped the tool calls, the model and the version.

    So the write moved to the one place a non-streaming run executes. The
    streaming chat does not come through here and keeps its own, because it has
    events to attach and a socket to answer on.
    """

    @staticmethod
    def _answered(output: object, messages: list[Any] | None = None) -> MagicMock:
        return MagicMock(output=output, new_messages=MagicMock(return_value=messages or []))

    @pytest.mark.anyio
    async def test_the_question_the_answer_and_the_tool_calls_all_reach_the_transcript(self):
        conversation_id = uuid.uuid4()
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=conversation_id)
        prepared.built.agent.run = AsyncMock(
            return_value=self._answered(
                "sent",
                [
                    ModelResponse(
                        parts=[
                            ToolCallPart(
                                tool_name="send_email",
                                args={"to": "ada@example.com"},
                                tool_call_id="c1",
                            )
                        ]
                    ),
                    ModelRequest(
                        parts=[
                            ToolReturnPart(tool_name="send_email", content="ok", tool_call_id="c1")
                        ]
                    ),
                ],
            )
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "email ada")

        written = record.await_args.kwargs
        assert (written["prompt"], written["answer"]) == ("email ada", "sent")
        assert written["model_label"] == "gpt-4.1"
        assert [(call.tool_name, call.args, call.result) for call in written["tool_calls"]] == [
            ("send_email", {"to": "ada@example.com"}, "ok")
        ]
        assert written["parked"] == frozenset()

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("person", "visitor", "outsider"),
        [(uuid.uuid4(), False, False), (None, True, False), (None, False, True)],
    )
    async def test_the_transcript_is_told_who_was_behind_the_run(self, person, visitor, outsider):
        """The run row names a member whoever asked, so suggestions need the run's terms."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.run.initiated_by_publisher_fallback = visitor
        prepared.built.deps.run_person = person
        prepared.built.deps.impersonated = True
        prepared.built.agent.run = AsyncMock(return_value=self._answered("done"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        written = record.await_args.kwargs
        assert (written["impersonated"], written["public_origin"]) == (True, outsider)

    @pytest.mark.anyio
    async def test_a_run_that_broke_still_records_what_was_asked(self):
        """The run that failed is the one somebody opens. Without the question
        there is nothing on the page to interpret the failure against."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.built.agent.run = AsyncMock(side_effect=RuntimeError("provider down"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
            pytest.raises(RuntimeError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "email ada")

        written = record.await_args.kwargs
        assert (written["prompt"], written["answer"]) == ("email ada", "")

    @pytest.mark.anyio
    async def test_an_attached_file_is_not_recorded_as_a_repr_of_itself(self):
        """A prompt an attachment was folded into arrives as parts. Only the text
        is the turn; the binary part is the file, and its `repr` in the message
        body is worse than nothing."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.built.agent.run = AsyncMock(return_value=self._answered("read it"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                "app.services.agent_runner.AttachmentRouter.build_prompt",
                new=AsyncMock(return_value=["summarise this", object()]),
            ),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "summarise this", attachments=[MagicMock()])

        assert record.await_args.kwargs["prompt"] == "summarise this"

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_blocked_turn_keeps_no_briefing_of_its_files(self):
        """#2578: the briefing is replayed after the prompt on every later turn,
        and the input edge screens only the newest prompt - so a file the edge
        refused would have reached the model one follow-up later. The prompt row
        is still written: the person said it, and the transcript shows it."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.built.agent.run = AsyncMock(
            side_effect=GuardrailBlocked(edge="input", message="This request was blocked.")
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service, "_notify", new=AsyncMock()),
            patch("app.services.agent_runner.AttachmentRouter") as router,
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            router.return_value.build_prompt = AsyncMock(return_value="assembled")
            router.return_value.context = "\n---\nFirst 20 lines:\nSECRETWORD"
            await service.execute(_ctx(), uuid.uuid4(), "summarise this", attachments=[MagicMock()])

        written = record.await_args.kwargs
        assert written["prompt"] == "summarise this"
        assert written["attachment_context"] is None


class TestStoppingANonStreamingRun:
    """A cancelled run, through `execute`.

    `asyncio.CancelledError` is a `BaseException`, so neither `except` clause in
    `_run` sees it, and both halves of the accounting failed independently: the
    status stayed at its initial `FAILED` with no error text, and the terminal
    write was rolled back by a session exit that only commits on a clean one -
    leaving the row `RUNNING` for ever, and the delegations underneath it
    recorded nowhere.

    The shape is `tests/test_agent_session.py::TestStoppingATurnMidDelegation`'s:
    the ledger matters as much as the status, because a cancelled run that spent
    two dollars and records zero is the hole cancellation opens.
    """

    @pytest.mark.anyio
    async def test_a_cancelled_run_is_recorded_as_cancelled_with_what_it_spent(self):
        """Cancelled is not failed, and the tokens spent up to here were spent.

        Recorded as `FAILED` with `error=None` before the fix, which is precisely
        the confusion `BUDGET_EXCEEDED` was given its own status to avoid: an
        operator filtering run history for problems wades through runs that were
        working correctly and were stopped.
        """
        db = _db()
        service = AgentRunnerService(db)
        ledger = SpendLedger()
        ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")
        prepared = _prepared(ledger)
        prepared.built.agent.run = AsyncMock(side_effect=asyncio.CancelledError)
        origin = {"kind": "agent", "workspace_id": str(uuid.uuid4())}
        prepared.project_workspace = SimpleNamespace(
            workspace=MagicMock(),
            agent_workspace=None,
            origins={origin["workspace_id"]: origin},
            close_agent=AsyncMock(return_value=None),
            stop_admission=MagicMock(),
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch(
                "app.services.agent_runner.agent_run_repo.record_workspace_origins", new=AsyncMock()
            ) as record_origins,
            # Re-raised, not swallowed: whoever cancelled is entitled to see it
            # happen, and a `CancelledError` absorbed here would leave the task
            # that requested the stop waiting for one that never arrives.
            pytest.raises(asyncio.CancelledError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        record_origins.assert_awaited_once_with(db, run=prepared.run, origins=[origin])
        prepared.project_workspace.close_agent.assert_awaited_once()
        recorded = finish.call_args.kwargs
        assert recorded["status"] == RunStatus.CANCELLED.value
        assert recorded["error"] is None
        assert recorded["cost_usd"] == Decimal("2.00")
        # And it survives. `get_db_session` commits on a clean exit, which a
        # propagating `BaseException` is not, so without the terminal commit the
        # row above was written and then rolled straight back. Two commits: the
        # one that made the run row visible before the model was called, and the
        # one that lands the terminal write.
        assert db.commit.await_count == 2

    @pytest.mark.anyio
    async def test_a_cancelled_run_keeps_the_delegation_rows_underneath_it(self):
        """Same rollback, one level down.

        A delegate's row is the only record of what that agent cost, so a
        delegation that spent money and recorded nothing is a bill nobody can
        explain. The rows go in after the parent's - they carry `parent_run_id` -
        so the commit has to come after both, and this asserts the order rather
        than only that each happened.
        """
        db = _db()
        service = AgentRunnerService(db)
        moment = datetime(2026, 8, 5, 9, 0, tzinfo=UTC)
        delegation = RecordedDelegation(
            id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_version_id=uuid.uuid4(),
            task_id="4f2a1b8c",
            status=RunStatus.CANCELLED,
            model_label="gpt-4.1",
            provider="openai",
            secret_id=uuid.uuid4(),
            input_tokens=7,
            output_tokens=3,
            cost_usd=Decimal("2.00"),
            cost_is_partial=False,
            started_at=moment,
            ended_at=moment,
        )
        prepared = _prepared()
        prepared.run.workflow_started_by_person = True
        prepared.run.is_test = True
        prepared.delegations = [delegation]
        prepared.built.agent.run = AsyncMock(side_effect=asyncio.CancelledError)

        order: list[str] = []

        def note(name: str) -> Callable[..., Awaitable[MagicMock]]:
            async def call(*_args: Any, **_kwargs: Any) -> MagicMock:
                order.append(name)
                return MagicMock()

            return call

        db.commit = AsyncMock(side_effect=note("commit"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch(
                "app.services.agent_runner.agent_run_repo.finish_run",
                new=AsyncMock(side_effect=note("parent")),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.record_delegated_run",
                new=AsyncMock(side_effect=note("delegation")),
            ) as write,
            pytest.raises(asyncio.CancelledError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        # The first commit is the one that opened the run to other sessions
        # before the model was called; the terminal one comes after both writes,
        # because the delegation rows carry `parent_run_id`.
        assert order == ["commit", "parent", "delegation", "commit"]
        written = write.await_args.kwargs
        assert written["run_id"] == delegation.id
        assert written["status"] == RunStatus.CANCELLED.value
        assert written["cost_usd"] == Decimal("2.00")
        # Whose turn it was is the parent's: a delegation made for an unlinked
        # sender must not read as the publisher's own run (#2235).
        assert (
            written["initiated_by_publisher_fallback"]
            is prepared.run.initiated_by_publisher_fallback
        )
        assert written["channel_identity_id"] is prepared.run.channel_identity_id
        assert written["runs_as_agent"] is prepared.run.runs_as_agent
        assert written["workflow_started_by_person"] is True
        # A specialist asked in a test is part of the test.
        assert written["is_test"] is True
        # And whose rooms its task quotes, so nobody outside them reads it.
        assert written["was_in_room"] is prepared.run.was_in_room
        assert written["source_room_ids"] is prepared.run.source_room_ids

    @pytest.mark.anyio
    @pytest.mark.parametrize("runs_as_agent", [False, True])
    async def test_a_parked_delegation_stopped_with_its_run_keeps_whose_turn_it_was(
        self, runs_as_agent: bool
    ):
        """Cancelling a parked run writes its suspended delegates' rows, and they are the
        run's own kind: one that is its agent has delegations that are too."""
        run = MagicMock(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            user_id=None,
            initiated_by_publisher_fallback=True,
            workflow_started_by_person=False,
            is_test=True,
            runs_as_agent=runs_as_agent,
        )
        frame = DelegationFrame(
            agent_id=uuid.uuid4(),
            agent_version_id=uuid.uuid4(),
            subagent="helper",
            task_id="t-1",
            tool_call_id="call-1",
        )
        service = AgentRunnerService(_db())

        with (
            patch(
                "app.services.agent_runner.agent_repo.existing_ids_locked",
                new=AsyncMock(return_value={frame.agent_id}),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.record_delegated_run", new=AsyncMock()
            ) as write,
        ):
            await service._cancel_delegations(run, [frame], at=datetime.now(UTC))

        assert write.await_args.kwargs["runs_as_agent"] is runs_as_agent
        assert write.await_args.kwargs["workflow_started_by_person"] is False
        assert write.await_args.kwargs["is_test"] is True


class TestMarkRunning:
    @pytest.mark.anyio
    async def test_leaving_the_queue_clears_the_parks_end_time(self):
        """The park's `finish_run` wrote `ended_at`, and the replay's opening
        commit publishes the row mid-run (#12) - left in place, a running run
        would read as finished to every duration query, wearing the
        pre-approval segment's span."""
        from app.repositories import agent_run as agent_run_module

        db = _db()
        run = MagicMock(status=RunStatus.AWAITING_APPROVAL.value, ended_at=datetime.now(UTC))

        await agent_run_module.mark_running(db, run=run)

        assert run.status == RunStatus.RUNNING.value
        assert run.ended_at is None


class TestTheTransactionEndsBeforeTheModelCall:
    """The run row is committed before the model is asked anything (#12).

    Two things hang on the order rather than on the commit merely happening:
    the row is visible from another session for the whole life of the run, and
    the pooled connection is returned instead of sitting `idle in transaction`
    for the minutes a model call can take - fifteen concurrent runs used to be
    the whole pool.
    """

    @pytest.mark.anyio
    async def test_the_run_row_is_committed_before_the_model_is_called(self):
        db = _db()
        service = AgentRunnerService(db)
        prepared = _prepared()
        order: list[str] = []

        async def commit() -> None:
            order.append("commit")

        async def model(*_args: Any, **_kwargs: Any) -> MagicMock:
            order.append("model")
            return MagicMock(output="hi")

        db.commit = AsyncMock(side_effect=commit)
        prepared.built.agent.run = AsyncMock(side_effect=model)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert order[:2] == ["commit", "model"]

    @pytest.mark.anyio
    async def test_a_run_is_announced_after_each_commit_and_never_before(self):
        """An open Activity page hears a run start and finish (#2099) - only once
        each state is committed, or the refetch the event starts would miss it."""
        db = _db()
        service = AgentRunnerService(db)
        prepared = _prepared()
        order: list[str] = []

        async def commit() -> None:
            order.append("commit")

        async def model(*_args: Any, **_kwargs: Any) -> MagicMock:
            order.append("model")
            return MagicMock(output="hi")

        async def announce(_run: Any, action: str) -> None:
            order.append(action)

        db.commit = AsyncMock(side_effect=commit)
        prepared.built.agent.run = AsyncMock(side_effect=model)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                "app.services.agent_runner.change_feed.publish_run",
                new=AsyncMock(side_effect=announce),
            ),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert order == ["commit", "created", "model", "commit", "updated"]


class TestApprovals:
    @pytest.mark.anyio
    async def test_deciding_records_the_arguments_that_were_authorised(self):
        """Approving a tool name without its arguments is a rubber stamp."""
        ctx = _ctx()
        approval = MagicMock(
            id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            mcp_app_tool_call_id=None,
            tool_id="send_email",
            tool_args={"to": "customer@example.com"},
            status=ApprovalStatus.PENDING.value,
            platform_call=False,
        )

        with (
            patch(
                "app.services.approvals.agent_run_repo.get_approval",
                new=AsyncMock(return_value=approval),
            ),
            patch(
                "app.services.approvals.agent_run_repo.get_run",
                new=AsyncMock(
                    return_value=MagicMock(
                        user_id=ctx.subject_id,
                        conversation_id=None,
                        was_in_room=False,
                        source_room_ids=None,
                    )
                ),
            ),
            patch(
                "app.services.approvals.agent_run_repo.decide_approval",
                new=AsyncMock(return_value=approval),
            ) as decide,
            patch("app.services.approvals.record_audit", new=AsyncMock()) as audit,
            patch.object(ApprovalService, "_settle_outcomes", new=AsyncMock()),
            # Not a call's approval: the queue may decide it (#54).
            patch(
                "app.services.approvals.voice_call_repo.is_live_run",
                new=AsyncMock(return_value=False),
            ),
        ):
            await ApprovalService(_db()).decide(ctx, approval.id, approved=True)

        assert decide.call_args.kwargs["status"] == ApprovalStatus.APPROVED.value
        assert audit.call_args.kwargs["details"]["tool_args"] == {"to": "customer@example.com"}

    @pytest.mark.anyio
    async def test_an_already_decided_request_cannot_be_decided_again(self):
        """Twice-decided would make the trail ambiguous about who authorised it."""
        approval = MagicMock(status=ApprovalStatus.APPROVED.value, mcp_app_tool_call_id=None)
        with (
            patch(
                "app.services.approvals.agent_run_repo.get_approval",
                new=AsyncMock(return_value=approval),
            ),
            patch(
                "app.services.approvals.agent_run_repo.get_run", new=AsyncMock(return_value=None)
            ),
            pytest.raises(BadRequestError),
        ):
            await ApprovalService(_db()).decide(_ctx(), uuid.uuid4(), approved=False)

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_an_approval_from_another_org_is_not_found(self):
        with (
            patch(
                "app.services.approvals.agent_run_repo.get_approval",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await ApprovalService(_db()).decide(_ctx(), uuid.uuid4(), approved=True)

    @pytest.mark.anyio
    async def test_rejection_is_recorded_as_such(self):
        approval = MagicMock(
            id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            mcp_app_tool_call_id=None,
            tool_id="refund",
            tool_args={},
            status=ApprovalStatus.PENDING.value,
        )
        with (
            patch(
                "app.services.approvals.agent_run_repo.get_approval",
                new=AsyncMock(return_value=approval),
            ),
            patch(
                "app.services.approvals.agent_run_repo.get_run", new=AsyncMock(return_value=None)
            ),
            patch(
                "app.services.approvals.agent_run_repo.decide_approval",
                new=AsyncMock(return_value=approval),
            ) as decide,
            patch("app.services.approvals.record_audit", new=AsyncMock()) as audit,
            patch.object(ApprovalService, "_settle_outcomes", new=AsyncMock()),
            # Not a call's approval: the queue may decide it (#54).
            patch(
                "app.services.approvals.voice_call_repo.is_live_run",
                new=AsyncMock(return_value=False),
            ),
        ):
            await ApprovalService(_db()).decide(
                _ctx(), approval.id, approved=False, note="wrong customer"
            )

        assert decide.call_args.kwargs["status"] == ApprovalStatus.REJECTED.value
        assert audit.call_args.kwargs["action"] == "approval.rejected"


class TestParking:
    @pytest.mark.anyio
    @pytest.mark.parametrize("parks", [True, False])
    async def test_a_chat_run_parks_its_questions_and_another_does_not(self, parks: bool):
        """A chat asks the question as buttons later, so its run parks on it (#2064)."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.deps.ask_questions = None
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="ok"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hi", parks_questions=parks)

        assert (prepared.built.deps.ask_questions is park_the_question) is parks

    @pytest.mark.anyio
    async def test_a_parked_run_stores_what_it_needs_to_continue(self):
        """Without the message history, "approve" has nothing to resume into."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.deps.ask_questions = None
        prepared.approvals.parked = {"approval-1": "call-1"}
        result = MagicMock(output=DeferredToolRequests(), run_id="run-1")
        result.usage = RunUsage(requests=2, tool_calls=1)
        result.all_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        ):
            output, _ = await service.execute(_ctx(), uuid.uuid4(), "email the customer")

        assert output == ""
        recorded = finish.call_args.kwargs
        assert recorded["status"] == RunStatus.AWAITING_APPROVAL.value
        assert recorded["paused_state"] == {
            "messages": [],
            "tool_identities": {},
            "channel_destination": None,
            "channel_file_attempts": 0,
            "channel_context": "",
            "channel_authors": {},
            "tool_call_ids": {"approval-1": "call-1"},
            # What the run had counted, so the continuation goes on from it.
            "run_counts": {"requests": 2, "tool_calls": 1, "tool_budgets": None, "loop": None},
            # No question asked, so nothing waits on an answer (#2064).
            "questions": [],
            # A run that delegated nothing parks with an empty tree, which is what
            # makes the older two-key payload above still resumable: every field
            # added for delegation reads as "this run delegated nothing".
            "delegated_approvals": {},
            "delegations": [],
            # And no kept specialists, which is a run that invented none - or, as
            # here, one whose agent binds no delegation at all (agenticos#175).
            "dynamic_specialists": [],
            "project_context_observed": False,
            "project_delegation_pinned": False,
            "selected_execution_target": None,
            "selected_project_generation": None,
            # And an empty checklist, which is a run that bound no planning
            # capability: the store the runner always opens held nothing to snapshot.
            "run_limit_usd": None,
            "output_schema": None,
            "plan": [],
            # And no generated files, which is a run whose tools stored none.
            "generated_files": [],
            # What the request asked for, so the continuation is the same run rather
            # than a default-mode one wearing its id (#1326, #1343, #788).
            "admitted_as": {
                "can_ask_questions": False,
                "local": None,
                "project_execution_target": None,
                "approval_mode": "follow_agent",
                "acts_for_sender": False,
                "audience_user_id": None,
                "audience_room_key": None,
                "audience_writes_memory": True,
                "audience_searches_conversations": True,
                "audience_browses_signed_in": False,
                "subject_is_publisher_fallback": False,
                "public_origin": False,
                "impersonated": False,
            },
        }

    @pytest.mark.anyio
    async def test_a_parked_run_snapshots_its_plan(self):
        """A run that parks mid-plan resumes with the checklist it had, not an empty
        one: `finish` reads the run's store and folds it into the parked state, which
        `resume` re-seeds. Without this the plan is lost the moment an approval lands."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        await prepared.plan_store.set_items([PlanItem(content="Write the fix")])
        prepared.approvals.parked = {"approval-1": "call-1"}
        result = MagicMock(output=DeferredToolRequests())
        result.all_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "email the customer")

        stored = finish.call_args.kwargs["paused_state"]["plan"]
        assert [item["content"] for item in stored] == ["Write the fix"]

    @pytest.mark.anyio
    async def test_a_parked_run_snapshots_the_files_it_generated(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.deps = AgentDeps(generated_files={"b2_video.mp4", "a1_image.png"})
        prepared.approvals.parked = {"approval-1": "call-1"}
        result = MagicMock(output=DeferredToolRequests())
        result.all_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "animate the logo")

        stored = finish.call_args.kwargs["paused_state"]["generated_files"]
        assert stored == ["a1_image.png", "b2_video.mp4"]

    @pytest.mark.anyio
    async def test_the_plan_the_turn_ended_on_is_written_to_its_conversation(self):
        """A plan store is one run's and a chat message is a run, so the checklist
        an agent wrote was gone by the next message and the agent said it had never
        made one (#1077). The turn writes it to the conversation on the way out."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        await prepared.plan_store.set_items([PlanItem(content="Write the fix")])
        result = MagicMock(output="done")
        result.all_messages = MagicMock(return_value=[])
        result.new_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
        ):
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            await service.execute(_ctx(), uuid.uuid4(), "fix the bug")

        kept = conversations.return_value.keep_plan
        assert kept.await_args.args[0] == prepared.run.conversation_id
        assert [item["content"] for item in kept.await_args.args[1]] == ["Write the fix"]

    @pytest.mark.anyio
    async def test_a_failed_turn_records_its_plan_with_nothing_in_progress(self):
        """The step the failed turn was on reached the next turn as work under way,
        and the reminder told a fresh run it was already doing it (#2149)."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        await prepared.plan_store.set_items(
            [
                PlanItem(content="Read the code", status=TaskStatus.completed),
                PlanItem(content="Write the fix", status=TaskStatus.in_progress),
            ]
        )
        prepared.built.agent.run = AsyncMock(side_effect=RuntimeError("provider down"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
            pytest.raises(RuntimeError),
        ):
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            await service.execute(_ctx(), uuid.uuid4(), "fix the bug")

        kept = conversations.return_value.keep_plan.await_args.args[1]
        assert [(item["content"], item["status"]) for item in kept] == [
            ("Read the code", "completed"),
            ("Write the fix", "pending"),
        ]

    @pytest.mark.anyio
    async def test_a_finished_turn_keeps_the_step_it_left_in_progress(self):
        """A turn that ended on purpose mid-plan - a question back, a pause for
        the person - is still on that step when the next message arrives."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        await prepared.plan_store.set_items(
            [PlanItem(content="Write the fix", status=TaskStatus.in_progress)]
        )
        result = MagicMock(output="Which branch?")
        result.all_messages = MagicMock(return_value=[])
        result.new_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
        ):
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            await service.execute(_ctx(), uuid.uuid4(), "fix the bug")

        kept = conversations.return_value.keep_plan.await_args.args[1]
        assert [item["status"] for item in kept] == ["in_progress"]

    @pytest.mark.anyio
    async def test_a_turn_that_was_not_seeded_a_finished_plan_does_not_delete_it(self):
        """A finished checklist is not seeded, so the store is empty - and writing
        an empty store back would delete the row #1221 promises to keep, on the
        very next ordinary turn."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.finished_plan_withheld = True
        result = MagicMock(output="done")
        result.all_messages = MagicMock(return_value=[])
        result.new_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
        ):
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            await service.execute(_ctx(), uuid.uuid4(), "something else entirely")

        conversations.return_value.keep_plan.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_new_plan_written_over_a_withheld_one_still_replaces_the_row(self):
        """The withholding is only about an empty store. An agent that starts new
        work writes a plan, and that is what the conversation should hold."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.finished_plan_withheld = True
        await prepared.plan_store.set_items([PlanItem(content="Write the next fix")])
        result = MagicMock(output="done")
        result.all_messages = MagicMock(return_value=[])
        result.new_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.ConversationService") as conversations,
        ):
            conversations.return_value.keep_overhead = AsyncMock()
            conversations.return_value.keep_reminder_state = AsyncMock()
            conversations.return_value.keep_plan = AsyncMock()
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            await service.execute(_ctx(), uuid.uuid4(), "start the next thing")

        kept = conversations.return_value.keep_plan
        assert [item["content"] for item in kept.await_args.args[1]] == ["Write the next fix"]

    @pytest.mark.anyio
    async def test_a_run_outside_a_conversation_keeps_no_plan(self):
        """An API call with no thread has nowhere to keep a checklist, and the
        chat calls this for every turn - with or without one."""
        prepared = _prepared()
        await prepared.plan_store.set_items([PlanItem(content="Write the fix")])

        with patch("app.services.agent_runner.ConversationService") as conversations:
            await AgentRunnerService(_db()).keep_plan(prepared, status=RunStatus.COMPLETED)

        conversations.assert_not_called()

    @pytest.mark.anyio
    async def test_an_interrupted_run_puts_down_the_step_it_kept(self):
        prepared = _prepared(conversation_id=uuid.uuid4())
        await prepared.plan_store.set_items(
            [PlanItem(content="Write the fix", status=TaskStatus.in_progress)]
        )

        with patch("app.services.agent_runner.ConversationService") as conversations:
            conversations.return_value.keep_plan = AsyncMock()
            conversations.return_value.keep_summary = AsyncMock()
            conversations.return_value.history_for_provenance = (
                ConversationService.history_for_provenance.__get__(conversations.return_value)
            )
            await AgentRunnerService(_db()).keep_plan(prepared, status=RunStatus.CANCELLED)

        kept = conversations.return_value.keep_plan.await_args.args
        assert kept[0] == prepared.run.conversation_id
        assert [item["status"] for item in kept[1]] == ["pending"]

    @pytest.mark.anyio
    async def test_a_parked_runs_transcript_marks_the_call_that_is_waiting(self):
        """The transcript rows are the only account of the turn a reload has, and
        they used to say `running` for the very call somebody has to decide about -
        so a reopened conversation showed the step as ran and said nothing about
        waiting (#601)."""
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.approvals.parked = {"approval-1": "call-1"}
        result = MagicMock(output=DeferredToolRequests())
        result.all_messages = MagicMock(return_value=[])
        result.new_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "email the customer")

        assert record.await_args.kwargs["parked"] == frozenset({"call-1"})

    @pytest.mark.anyio
    async def test_a_renamed_parked_question_reaches_the_transcript_with_its_identity(self):
        service = AgentRunnerService(_db())
        prepared = _prepared(conversation_id=uuid.uuid4())
        call = ToolCallPart("clarify", _QUESTIONS, tool_call_id="ask-1")
        messages = [ModelResponse(parts=[call])]
        result = MagicMock(
            output=DeferredToolRequests(calls=[call], metadata={"ask-1": {"kind": "ask_user"}})
        )
        result.all_messages = MagicMock(return_value=messages)
        result.new_messages = MagicMock(return_value=messages)
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "choose a tone")

        assert record.await_args.kwargs["question_tool_call_ids"] == ["ask-1"]
        assert record.await_args.kwargs["tool_calls"][0].tool_name == "clarify"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("status", "kept"),
        [
            (RunStatus.AWAITING_APPROVAL, True),
            (RunStatus.AWAITING_ANSWER, True),
            (RunStatus.COMPLETED, False),
        ],
    )
    async def test_only_a_parked_run_keeps_its_spills(self, status: RunStatus, kept: bool):
        """The history a parked run resumes from names its spilled returns, so
        they stay for it; a run that ended has nobody left to read them."""
        service = AgentRunnerService(_db())
        prepared = _prepared()

        with (
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(service.workspaces, "close", new=AsyncMock()) as close,
        ):
            await service.finish(
                prepared,
                status=status,
                paused_state=PausedRunState(messages=[], tool_call_ids={}) if kept else None,
            )

        close.assert_awaited_once_with(prepared.workspace, keep_spills=kept)

    @pytest.mark.anyio
    async def test_the_delegation_tree_is_folded_in_without_the_surface_supplying_it(self):
        """A surface reports its own position; the tree underneath is the runner's.

        Both surfaces that park a run construct the state themselves, and a
        delegation is a tool call named `task` that either answers or does not - so
        neither can see what a delegate was in the middle of. Folding it in here is
        the same reasoning as resolving the run's budget caps here: a thing every
        surface has to remember is a thing the next surface will not, and this one
        fails by answering a different question rather than by raising.
        """
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.approvals.parked = {"approval-1": "the-delegates-call"}
        prepared.approvals.requested = [
            ParkedApproval(
                approval_id=uuid.UUID(int=1),
                tool_call_id="the-delegates-call",
                tool_name="send_email",
                tool_args={},
                subagent="researcher",
                task_id="4f2a1b8c",
            )
        ]
        prepared.stash = DelegationStash(
            parked=[
                ParkedDelegation(
                    tool_call_id="the-parents-task-call",
                    task_id="4f2a1b8c",
                    parent_task_id=None,
                    subagent="researcher",
                    agent_id=None,
                    agent_version_id=None,
                    child_run_id="a-child-run",
                    messages=[{"kind": "request", "parts": []}],
                    spent=DelegationSpend(
                        cost_usd=Decimal("0.25"), input_tokens=7, output_tokens=3
                    ),
                    started_at=datetime(2026, 8, 5, 9, 0, tzinfo=UTC),
                )
            ]
        )

        with patch(
            "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
        ) as finish:
            await service.finish(
                prepared,
                status=RunStatus.AWAITING_APPROVAL,
                # Exactly what a streaming surface passes: its messages and its
                # channel's parked calls, and nothing about the delegation.
                paused_state=PausedRunState(messages=[], tool_call_ids={"approval-1": "x"}),
            )

        stored = finish.call_args.kwargs["paused_state"]
        assert [frame["subagent"] for frame in stored["delegations"]] == ["researcher"]
        assert stored["delegations"][0]["tool_call_id"] == "the-parents-task-call"
        # And what the delegation had already cost, because the turn that continues
        # it measures against a ledger of its own - so a frame without this leaves
        # the child's run row holding the tail of the delegation and none of the
        # work that led up to the approval.
        assert stored["delegations"][0]["cost_usd"] == "0.25"
        assert stored["delegations"][0]["input_tokens"] == 7
        # And when the delegate first began, so the row written when it ends begins
        # there rather than at the resume that settles it (agenticos#245).
        assert stored["delegations"][0]["started_at"] == "2026-08-05T09:00:00Z"
        # And which agent's replay each parked approval belongs to, which is what
        # keeps a delegate's call out of the parent's continuation - Pydantic AI
        # refuses a resume whose results name a call the replay does not contain.
        assert stored["delegated_approvals"] == {str(uuid.UUID(int=1)): "4f2a1b8c"}

    @pytest.mark.anyio
    async def test_a_finished_run_stops_being_resumable(self):
        """State left on a completed run is state somebody eventually replays."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="done"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert finish.call_args.kwargs["paused_state"] is None


class TestResume:
    @pytest.mark.anyio
    @pytest.mark.parametrize("same_user", [True, False])
    async def test_full_consent_rechecks_owner_and_policy(self, same_user: bool) -> None:
        ctx = _ctx()
        run = _parked_run(
            user_id=ctx.user_id if same_user else uuid.uuid4(),
            surface=RunSurface.WEB.value,
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {"approval_mode": "approve_everything"},
            },
        )
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.organization_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(chat_may_waive_approvals=False)),
            ),
            pytest.raises(
                AuthorizationError, match="organization" if same_user else "person who approved"
            ),
        ):
            await AgentRunnerService(_db()).resume(ctx, run.id)

    @pytest.fixture(autouse=True)
    def _no_assistant(self):
        """None of these runs is the organization's assistant's (#2063)."""
        with patch(
            "app.services.agent_registry.organization_assistant_repo.for_agent",
            new=AsyncMock(return_value=None),
        ):
            yield

    def _built(self, output: str = "sent"):
        built = MagicMock()
        built.ledger = SpendLedger()
        built.deps.code_continuations = CodeContinuations()
        # A real gauge: what a turn records against its conversation is read off
        # this, and a `MagicMock` answers "yes, summarised" to every turn.
        built.context = ContextGauge()
        built.agent.run = AsyncMock(return_value=MagicMock(output=output))
        return built

    def _version(self):
        version = MagicMock()
        version.spec = {"name": "Clerk"}
        return version

    def _approval(
        self,
        *,
        status: str,
        tool_args: dict,
        note: str | None = None,
        decided_by_user_id: uuid.UUID | None = None,
    ):
        return MagicMock(
            id=uuid.uuid4(),
            status=status,
            tool_id="send_email",
            always_asks=False,
            tool_args=tool_args,
            note=note,
            decided_by_user_id=decided_by_user_id,
        )

    @pytest.mark.anyio
    async def test_only_a_delegation_approved_on_its_own_card_continues_as_carded(self):
        """A remembered approval, the conversation's mode or a plan let the others
        through without naming them to anybody, so they stay as private as they ran.
        A delegate numbers its calls separately, so a clicked row cards a
        continuation only when it is the delegation, asked at that same level."""
        rows = []
        for call, via, tool, asker in (
            ("task-click", ApprovalDecidedVia.CLICK, "task", None),
            ("task-standing", ApprovalDecidedVia.STANDING, "task", None),
            ("task-plan", ApprovalDecidedVia.PLAN, "task", None),
            ("not-continued", ApprovalDecidedVia.CLICK, "task", None),
            ("nested-click", ApprovalDecidedVia.CLICK, "task", "researcher"),
            ("asked-inside", ApprovalDecidedVia.CLICK, "task", "researcher"),
            ("asked-above", ApprovalDecidedVia.CLICK, "task", None),
            ("another-tool", ApprovalDecidedVia.CLICK, "send_email", None),
        ):
            row = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
            row.tool_call_id, row.decided_via = call, via.value
            row.capability_tool_id, row.subagent_name = tool, asker
            rows.append(row)
        continuing: dict[str, str | None] = {
            "task-click": None,
            "task-standing": None,
            "task-plan": None,
            "nested-click": "t-outer",
            "asked-inside": None,
            "asked-above": "t-outer",
            "another-tool": None,
        }

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=rows),
            ),
            patch(
                "app.services.agent_runner._resume_plan",
                return_value=_ResumePlan(
                    results=DeferredToolResults(),
                    delegations={},
                    spent={},
                    started={},
                    continuing=continuing,
                    specialists={},
                ),
            ),
        ):
            _decided, plan = await AgentRunnerService(_db())._decisions(
                _ctx(),
                run=_parked_run(paused_state={}),
                state=PausedRunState(
                    messages=[],
                    tool_call_ids={},
                    delegations=[
                        DelegationFrame(
                            tool_call_id="outer", task_id="t-outer", subagent="researcher"
                        )
                    ],
                ),
            )

        assert plan.carded == {"task-click", "nested-click"}
        assert plan.continuing == continuing

    @pytest.mark.anyio
    async def test_each_decision_names_who_made_it(self):
        first, second = uuid.uuid4(), uuid.uuid4()
        a = self._approval(
            status=ApprovalStatus.APPROVED.value, tool_args={"n": 1}, decided_by_user_id=first
        )
        b = self._approval(
            status=ApprovalStatus.APPROVED.value, tool_args={"n": 2}, decided_by_user_id=second
        )
        c = self._approval(
            status=ApprovalStatus.REJECTED.value, tool_args={}, note="no", decided_by_user_id=first
        )
        state = PausedRunState(
            messages=[],
            tool_call_ids={str(a.id): "call-a", str(b.id): "call-b", str(c.id): "call-c"},
        )

        with patch(
            "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
            new=AsyncMock(return_value=[a, b, c]),
        ):
            decided, _plan = await AgentRunnerService(_db())._decisions(
                _ctx(), run=_parked_run(paused_state={}), state=state
            )

        assert decided["call-a"] == ApprovalGranted(
            tool_args={"n": 1}, decided_by=first, on_card=True
        )
        assert decided["call-b"] == ApprovalGranted(
            tool_args={"n": 2}, decided_by=second, on_card=True
        )
        assert decided["call-c"] == ApprovalRejected(note="no", on_card=True)

    @pytest.mark.anyio
    @pytest.mark.parametrize("project_id", [None, uuid.uuid4()])
    async def test_an_approved_run_continues_from_the_arguments_that_were_approved(
        self, project_id
    ):
        """The whole point: a decision has to actually restart the run."""
        service = AgentRunnerService(_db())
        approval = self._approval(
            status=ApprovalStatus.APPROVED.value, tool_args={"to": "customer@example.com"}
        )
        run = _parked_run(
            paused_state={
                "messages": [],
                "tool_call_ids": {str(approval.id): "call-1"},
                "selected_project_id": None if project_id is None else str(project_id),
            }
        )
        built = self._built()

        opened_workspace = _sandbox(StateBackend())
        with (
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=SimpleNamespace(role="member", role_perms=None)),
            ),
            patch(
                "app.services.authz.principals.user_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_active=True, is_app_admin=False)),
            ),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=opened_workspace)),
            patch.object(service.workspaces, "close", new=AsyncMock(return_value=None)),
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built) as build,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            segment = await service.resume(_ctx(), run.id)

        assert segment.output == "sent"
        assert finish.call_args.kwargs["status"] == RunStatus.COMPLETED.value

        selector = build.call_args.kwargs["resources"]["project_workspace_selector"]
        assert selector.project_id == project_id
        assert selector.ctx.user_id == run.user_id
        assert built.agent.run.call_args.kwargs["workspace"] is selector.workspace
        deferred = built.agent.run.call_args.kwargs["deferred_tool_results"]
        assert deferred.approvals["call-1"].override_args == {"to": "customer@example.com"}
        channel = build.call_args.kwargs["request_approval"]
        assert channel.decided["call-1"] == ApprovalGranted(
            tool_args={"to": "customer@example.com"}, on_card=True
        )

    async def _resumed(
        self,
        *,
        paused_state: dict,
        run_limit_usd: Decimal | None = None,
        orphaned: bool = False,
        was_in_room: bool = False,
        surface: RunSurface = RunSurface.API,
        source_room_ids: list[uuid.UUID | None] | None = None,
        parent_run_id: uuid.UUID | None = None,
        stream_receipt: bool = False,
        conversation_id: uuid.UUID | None = None,
        current_revision: int | None = 0,
        started_at: datetime | None = None,
        resumer: AuthContext | None = None,
        run_key_scopes: list[str] | None = None,
        spec: AgentSpec | None = None,
        configures: bool = True,
        owner_left: bool = False,
    ) -> MagicMock:
        """Resume a parked run and hand back the `build_agent` mock.

        Everything the resume path reaches for is patched: what these tests ask
        is what the *continuation* was built with, which is decided before any of
        it matters.
        """
        version = self._version()
        if spec is not None:
            version.spec = spec.model_dump(mode="json")
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.REJECTED.value, tool_args={}, note="no")
        # `orphaned` is a run whose member was deleted: `SET NULL` cleared its owner.
        run = _parked_run(
            paused_state=paused_state,
            user_id=None if orphaned else uuid.uuid4(),
            surface=surface.value,
            parent_run_id=parent_run_id,
            conversation_id=conversation_id,
            was_in_room=was_in_room,
            started_at=started_at or datetime.now(UTC),
            source_room_ids=source_room_ids,
            key_scopes=run_key_scopes,
        )
        run.paused_state["tool_call_ids"] = {str(approval.id): "call-1"}
        from contextlib import asynccontextmanager

        from app.services.run_stream import RunFrames

        saved = uuid.uuid4()
        self.stream_emit = AsyncMock()

        @asynccontextmanager
        async def traced(_prepared, *, live_surface=None):
            yield RunFrames(emit=self.stream_emit)

        if stream_receipt:
            run.conversation_id = uuid.uuid4()
        # `configures` is the run owner's configuration access; nobody else has it.
        self.viewing = AsyncMock(
            side_effect=lambda ctx, _agent: configures and ctx.user_id == run.user_id
        )
        owner = AsyncMock(
            side_effect=lambda *, organization_id, user_id: (
                None
                if owner_left
                else AuthContext(user_id=user_id, organization_id=organization_id, role="member")
            )
        )

        with (
            patch.object(service, "_resume_stream", new=traced)
            if stream_receipt
            else nullcontext(),
            patch.object(
                service, "_run", new=AsyncMock(return_value=SimpleNamespace(message_id=saved))
            )
            if stream_receipt
            else nullcontext(),
            # These fixtures test replayed terms, not a live routine's authority.
            patch(
                "app.services.agent_runner.RoutineAuthority.capture",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch("app.services.agent_runner.build_agent", return_value=self._built()) as build,
            patch("app.services.authz.PrincipalService.for_deferred_member", new=owner),
            patch(
                "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
            ) as finished,
            patch(
                "app.services.agent_runner.conversation_repo.get_guardrail_revision",
                new=AsyncMock(return_value=current_revision),
            ),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ) as resolve,
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.registry, "may_view_configuration", new=self.viewing),
        ):
            self.build = build
            self.finished = finished
            self.resolve = resolve
            resumer = resumer or _ctx()
            # Kept for the tests that ask *whose* account the continuation spoke
            # through: the approver releasing a parked run is not its owner.
            self.resumed_run = run
            self.resumer = resumer
            await service.resume(resumer, run.id, run_limit_usd=run_limit_usd)

        return build

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("stored", "current", "has_conversation", "allowed"),
        [
            (0, 0, True, True),
            (None, 0, True, True),
            (None, 1, True, False),
            (1, 1, True, True),
            (1, 2, True, False),
            (0, None, True, False),
            (0, None, False, False),
            (None, None, False, True),
        ],
    )
    async def test_a_parked_snapshot_is_replayed_only_before_another_refusal(
        self, stored, current, has_conversation, allowed
    ):
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}, "guardrail_revision": stored},
            conversation_id=uuid.uuid4() if has_conversation else None,
            current_revision=current,
        )
        assert build.return_value.agent.run.await_count == (1 if allowed else 0)
        assert self.finished.await_args.kwargs["status"] == (
            RunStatus.COMPLETED.value if allowed else RunStatus.GUARDRAIL_BLOCKED.value
        )

    @pytest.mark.anyio
    async def test_a_run_resumed_in_a_new_month_is_weighed_against_the_month_it_started(self):
        """Its whole cost is booked to the month it started, as every report counts it.

        Weighed against the new month instead, its earlier cost - already in the
        ledger - lands on a month that never saw it, and a continuation the new
        month has room for is refused.
        """
        this_month = month_start()
        last_month = month_start(this_month - timedelta(days=1))
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}},
            started_at=this_month - timedelta(hours=2),
        )
        kwargs = build.call_args.kwargs

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ) as runs,
            patch(
                "app.services.agent_runner.organization_spend_since",
                new=AsyncMock(return_value=Decimal("0")),
            ) as organization,
        ):
            await kwargs["agent_period_spend"]()
            await kwargs["org_period_spend"]()

        window = runs.call_args.kwargs
        assert (window["since"], window["until"]) == (last_month, this_month)
        assert window["exclude_run_id"] == self.resumed_run.id
        assert organization.call_args.args[2] == last_month
        assert organization.call_args.kwargs["until"] == this_month

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_parked_fire_whose_routine_spent_its_month_is_refused_before_the_model(
        self, monkeypatch
    ):
        monkeypatch.setattr(
            AgentRunnerService,
            "_routine_budget_spent",
            AsyncMock(
                return_value=RoutineBudgetSpent(limit_usd=Decimal("5"), spent_usd=Decimal("5.25"))
            ),
        )

        build = await self._resumed(paused_state={"messages": [], "tool_call_ids": {}})

        assert build.return_value.agent.run.await_count == 0
        finished = self.finished.await_args.kwargs
        assert finished["status"] == RunStatus.BUDGET_EXCEEDED.value
        assert finished["cost_usd"] == Decimal("0.25")
        assert finished["error"].startswith("Routine monthly budget exhausted")

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_parked_fire_with_budget_left_continues(self, monkeypatch):
        monkeypatch.setattr(
            AgentRunnerService, "_routine_budget_spent", AsyncMock(return_value=None)
        )

        build = await self._resumed(paused_state={"messages": [], "tool_call_ids": {}})

        assert build.return_value.agent.run.await_count == 1
        assert self.finished.await_args.kwargs["status"] == RunStatus.COMPLETED.value

    @pytest.mark.anyio
    async def test_streamed_resume_announces_its_saved_message_without_a_second_bubble(self):
        await self._resumed(paused_state={"messages": [], "tool_call_ids": {}}, stream_receipt=True)
        kind, payload = self.stream_emit.await_args.args
        assert kind == "message_saved"
        assert payload["run_id"] == str(self.resumed_run.id)
        assert payload["conversation_id"] == str(self.resumed_run.conversation_id)
        assert payload["message_id"]

    @pytest.mark.anyio
    @pytest.mark.parametrize("can_ask", [True, False])
    async def test_resume_preserves_whether_the_surface_can_ask_questions(self, can_ask: bool):
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {"can_ask_questions": can_ask},
            }
        )
        callback = build.return_value.deps.ask_questions
        assert (callback is park_the_question) is can_ask
        if can_ask:
            from pydantic_ai.exceptions import CallDeferred
            from pydantic_ai_harness.ask_user import AskUserRequest

            with pytest.raises(CallDeferred):
                await callback(AskUserRequest(questions=[]))

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("surface", "parent", "task", "shown"),
        [
            (RunSurface.WEB, None, None, True),
            (RunSurface.SLACK, None, None, False),
            (RunSurface.WEB, uuid.uuid4(), None, False),
            (RunSurface.WEB, None, uuid.uuid4(), False),
        ],
        ids=["web turn", "slack", "delegate", "background topic"],
    )
    async def test_a_resume_offers_drafts_only_to_the_consoles_own_turn(
        self, surface: RunSurface, parent: uuid.UUID | None, task: uuid.UUID | None, shown: bool
    ):
        state: dict = {"messages": [], "tool_call_ids": {}}
        if task is not None:
            state["admitted_as"] = {"conversation_task_id": str(task)}

        from app.services import conversation_tasks as tasks

        with (
            patch.object(
                tasks, "_check_execution", new=AsyncMock(side_effect=tasks.ConversationTaskStopped)
            ),
            patch.object(tasks.ConversationTaskService, "settle", new=AsyncMock()),
        ):
            build = await self._resumed(paused_state=state, surface=surface, parent_run_id=parent)

        assert build.return_value.deps.shows_drafts is shown

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_approval_resume_restores_the_task_cancellation_identity(self):
        from app.services import conversation_tasks as tasks

        task_id, profile_id = uuid.uuid4(), uuid.uuid4()
        with (
            patch.object(
                tasks, "_check_execution", new=AsyncMock(side_effect=tasks.ConversationTaskStopped)
            ) as checked,
            patch.object(tasks.ConversationTaskService, "settle", new=AsyncMock()),
        ):
            build = await self._resumed(
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {
                        "conversation_task_id": str(task_id),
                        "model_profile_id": str(profile_id),
                    },
                }
            )
        checked.assert_awaited_once_with(
            task_id, self.resumed_run.organization_id, self.resumed_run.id
        )
        assert build.return_value.deps.conversation_task_id == task_id
        build.return_value.agent.run.assert_not_awaited()
        assert self.resolve.call_args.kwargs["profile_id"] == profile_id

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_resumed_run_states_the_channel_context_it_parked_with(self):
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "channel_context": "Name: Support",
            }
        )
        standing = build.call_args.kwargs["resources"][STANDING_TEXTS_RESOURCE]
        assert StandingText("channel_context", "Name: Support") in standing
        assert "Name: Support" not in build.call_args.args[0].instructions

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_the_channel_context_is_held_to_the_agents_input_guardrail(self):
        """A channel's members write its topic and purpose: they pass the screen a message does."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "channel_context": "- Name: Support\n- Topic: salary review",
            },
            spec=AgentSpec(
                name="Guarded",
                capabilities=[
                    CapabilityBindingSpec(id="guardrails", config={"blocked_keywords_in": "salary"})
                ],
            ),
        )

        standing = build.call_args.kwargs["resources"][STANDING_TEXTS_RESOURCE]
        assert (
            StandingText(
                "channel_context", "- Name: Support\n- Topic: (withheld by input guardrail)"
            )
            in standing
        )

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_approval_resumption_restores_only_opaque_channel_author_references(self):
        identity_id = uuid.uuid4()
        timestamp = "2026-10-30T10:00:00+00:00"
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "channel_authors": {timestamp: str(identity_id)},
            }
        )
        (reference,) = build.return_value.agent.run.await_args.kwargs["capabilities"]
        assert reference.authors_by_timestamp == {timestamp: identity_id}
        assert reference.author_context == ""

    _ASKING_ABOUT_EVERY_TOOL: ClassVar[dict[str, Any]] = {
        "messages": [],
        "tool_call_ids": {},
        "admitted_as": {"approval_mode": "ask_all", "acts_for_sender": False},
    }
    _HIDING_A_TOOL = AgentSpec(
        name="Clerk",
        capabilities=[
            {"id": "drafts", "tool_overrides": {"write_draft": {"ui_visibility": "private"}}}
        ],
    )

    @pytest.mark.anyio
    @pytest.mark.parametrize("configures", [True, False])
    async def test_a_run_parked_under_ask_all_is_rebuilt_with_the_gate_it_parked_behind(
        self, configures: bool
    ):
        """The strictest mode used to be the one that failed open (#1326).

        `ASK_ALL` gates tools the spec leaves open. The resume took the default
        mode, so the wrapper was absent on the continuation - and a call a
        reviewer had *rejected* then ran, because nothing was left to consume the
        rejection.
        """
        build = await self._resumed(
            paused_state=dict(self._ASKING_ABOUT_EVERY_TOOL), configures=configures
        )

        assert build.call_args.kwargs["gate_every_tool"] is True
        assert build.call_args.kwargs["may_see_hidden_calls"] is configures

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_an_approver_without_configuration_access_continues_the_owners_ask_all(self):
        """The approver saw the call on its card; the owner's access is what counts."""
        build = await self._resumed(
            paused_state=dict(self._ASKING_ABOUT_EVERY_TOOL),
            spec=self._HIDING_A_TOOL,
            resumer=_ctx(),
        )

        assert self.resumer.user_id != self.resumed_run.user_id
        assert build.call_args.kwargs["may_see_hidden_calls"] is True
        assert {call.args[0].user_id for call in self.viewing.await_args_list} == {
            self.resumed_run.user_id
        }

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("configures", "owner_left"),
        [
            pytest.param(False, False, id="owner-lost-configuration-access"),
            pytest.param(True, True, id="owner-left-the-organization"),
        ],
    )
    async def test_an_owner_who_may_no_longer_ask_leaves_the_run_parked(
        self, configures: bool, owner_left: bool
    ):
        with pytest.raises(AuthorizationError) as refused:
            await self._resumed(
                paused_state=dict(self._ASKING_ABOUT_EVERY_TOOL),
                spec=self._HIDING_A_TOOL,
                configures=configures,
                owner_left=owner_left,
            )

        assert refused.value.details is not None
        assert refused.value.details["code"] == "ASK_ALL_NEEDS_CONFIGURATION"
        self.build.assert_not_called()
        self.finished.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("owner_left", "orphaned"),
        [pytest.param(True, False, id="owner-left"), pytest.param(False, True, id="owner-deleted")],
    )
    async def test_an_owner_who_is_gone_does_not_stop_an_agent_hiding_nothing(
        self, owner_left: bool, orphaned: bool
    ):
        build = await self._resumed(
            paused_state=dict(self._ASKING_ABOUT_EVERY_TOOL),
            owner_left=owner_left,
            orphaned=orphaned,
        )

        assert build.call_args.kwargs["gate_every_tool"] is True
        assert build.call_args.kwargs["may_see_hidden_calls"] is False

    @pytest.mark.anyio
    async def test_a_run_parked_before_this_was_recorded_resumes_as_it_always_did(self):
        """An older payload has no `admitted_as`, and loads as the default -
        which is what those runs were, so nothing about them changes."""
        build = await self._resumed(paused_state={"messages": [], "tool_call_ids": {}})

        assert build.call_args.kwargs["gate_every_tool"] is False

    @pytest.mark.anyio
    async def test_a_resumed_run_is_asked_for_the_shape_its_caller_asked_for(self):
        """A workflow step's answer shape is not the version's own, so it travels on
        the park: the answer that arrives after an approval is the object the step
        is waiting on, whoever pressed resume."""
        schema = {"type": "object", "properties": {"score": {"type": "integer"}}}
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}, "output_schema": schema}
        )

        assert build.call_args.args[0].output_schema == schema

    @pytest.mark.anyio
    async def test_a_resumed_run_stays_under_the_ceiling_its_caller_set(self):
        """A step's `max_cost_usd` travels on the park like its answer shape: the
        continuation after an approval is held to it, not given the month."""
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}, "run_limit_usd": "0.75"}
        )

        assert build.call_args.kwargs["run_limit_usd"] == Decimal("0.75")

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("old", "new", "expected"), [(None, "3", "3"), ("10", "3", "3"), ("1", "3", "1")]
    )
    async def test_a_resume_may_tighten_but_never_widen_the_parked_ceiling(
        self, old, new, expected
    ):
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}, "run_limit_usd": old},
            run_limit_usd=Decimal(new),
        )
        assert build.call_args.kwargs["run_limit_usd"] == Decimal(expected)

    @pytest.mark.anyio
    async def test_a_run_parked_under_the_flags_old_name_still_speaks_as_its_owner(self):
        """`private_to_user` became `acts_for_sender` with the personal binding kind.
        A run parked for approval before that deploy carries the old key, and
        `extra="forbid"` would refuse to resume it - an approval somebody is
        waiting on, failing for a key nobody can edit."""
        with patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            await self._resumed(
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {"approval_mode": "follow_agent", "private_to_user": True},
                }
            )

        assert toolsets.await_args.kwargs["sender_user_id"] == self.resumed_run.user_id

    @pytest.mark.anyio
    async def test_a_parked_run_still_speaks_as_the_person_who_started_it(self):
        """Half a conversation through their own account and half without it is
        worse than either, and the row alone cannot say whether a person was at
        the keyboard: a channel run by an unlinked sender records the binding's
        publisher as its user (#1343)."""
        with patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            run_user_id = await self._resumed(
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {
                        "approval_mode": "follow_agent",
                        "acts_for_sender": True,
                    },
                }
            )

        assert run_user_id is not None
        assert toolsets.await_args.kwargs["sender_user_id"] is not None

    @pytest.mark.anyio
    async def test_the_continuation_speaks_as_the_runs_owner_and_not_the_approver(self):
        """A parked run is released by whoever may approve it, which is often
        somebody else. Deriving the personal MCP identity from the resuming
        caller read *their* third-party account inside the owner's conversation -
        and the previous test could not catch it, because it asserted only that
        the identity was not None."""
        with patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            await self._resumed(
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {"approval_mode": "follow_agent", "acts_for_sender": True},
                }
            )

        assert self.resumer.user_id != self.resumed_run.user_id, "the fixture must differ"
        assert toolsets.await_args.kwargs["sender_user_id"] == self.resumed_run.user_id

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_the_variables_name_the_runs_own_person_not_the_approver(self):
        """Review on #2062: after an approval every request was told the
        approver's name, email and departments - a visitor's agent the admin's."""
        with patch.object(AgentRunnerService, "_variable_renderer", autospec=True) as renderer:
            renderer.return_value = _RunRendering(variables=lambda spec: spec, person=None)
            await self._resumed(paused_state={"messages": [], "tool_call_ids": {}})

        told_about = renderer.call_args.args[1]
        assert self.resumer.user_id != self.resumed_run.user_id, "the fixture must differ"
        assert told_about.user_id == self.resumed_run.user_id
        assert (
            told_about.subject_is_publisher_fallback
            == self.resumed_run.initiated_by_publisher_fallback
        )

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_mcp_delegation_cannot_be_restored_on_a_different_surface(self) -> None:
        with pytest.raises(AuthorizationError, match="cannot use delegated personal MCP"):
            await self._resumed(
                surface=RunSurface.WEB,
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {"personal_mcp_key_id": str(uuid.uuid4())},
                },
            )

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("limited_key", [False, True])
    @pytest.mark.parametrize("personal_binding", [False, True])
    async def test_api_mcp_resume_uses_the_original_key_and_owner_not_the_approver(
        self,
        limited_key: bool,
        personal_binding: bool,
    ):
        resumer = (
            replace(
                _ctx(),
                api_key_id=uuid.uuid4(),
                key_scopes=frozenset({Perm.AGENTS_RUN, Perm.APPROVALS_DECIDE}),
            )
            if limited_key
            else None
        )
        key_id = uuid.uuid4()
        check = AsyncMock()
        with (
            patch("app.services.agent_runner._personal_mcp_check", return_value=check) as factory,
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
        ):
            await self._resumed(
                surface=RunSurface.API,
                spec=AgentSpec(
                    name="API",
                    mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="notion")]
                    if personal_binding
                    else [],
                ),
                resumer=resumer,
                run_key_scopes=[Perm.AGENTS_RUN.value, Perm.MCP_PERSONAL_USE.value],
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {"personal_mcp_key_id": str(key_id)},
                },
            )
        assert factory.call_args.args == (key_id,)
        assert self.resumed_run.user_id != self.resumer.user_id
        assert factory.call_args.kwargs["user_id"] == self.resumed_run.user_id
        assert toolsets.await_args.kwargs["sender_user_id"] == self.resumed_run.user_id
        assert check.await_count == int(personal_binding)

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("personal_binding", [False, True])
    async def test_revoked_personal_mcp_delegation_stops_resume_before_connecting(
        self, personal_binding: bool
    ):
        from app.core.exceptions import AuthenticationError

        with (
            patch(
                "app.services.agent_runner._personal_mcp_check",
                return_value=AsyncMock(side_effect=AuthenticationError(message="Revoked")),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as tools,
            pytest.raises(AuthenticationError) if personal_binding else nullcontext(),
        ):
            await self._resumed(
                surface=RunSurface.API,
                spec=AgentSpec(
                    name="API",
                    mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="notion")]
                    if personal_binding
                    else [],
                ),
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {"personal_mcp_key_id": str(uuid.uuid4())},
                },
            )
        assert tools.await_count == int(not personal_binding)

    @pytest.mark.anyio
    async def test_the_audience_is_the_runs_own_not_the_approvers(self):
        """Resuming used to re-derive the memory identity off the approver, so an
        admin releasing a member's parked chat injected their own memory and wrote
        the member's notes under their account (#788) - the same bug the
        personal-MCP owner test guards, on the store next to it. The audience is
        now restored verbatim from the parked state instead."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "acts_for_sender": True,
                    "audience_user_id": str(_THE_ASKER),
                    "audience_room_key": None,
                },
            }
        )

        assert self.resumer.user_id != self.resumed_run.user_id, "the fixture must differ"
        assert build.call_args.kwargs["user_id"] == str(self.resumed_run.user_id)
        assert build.call_args.kwargs["audience"] == RunAudience(user_id=_THE_ASKER, room_key=None)

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_resumed_run_keeps_its_own_person_not_the_approver_s(self):
        """An approver releasing a member's parked run does not become the person
        behind it: the person is the run's, as the audience is (#788)."""
        build = await self._resumed(paused_state={"messages": [], "tool_call_ids": {}})

        assert self.resumer.user_id != self.resumed_run.user_id, "the fixture must differ"
        assert build.call_args.kwargs["run_person"] == self.resumed_run.user_id
        assert build.call_args.kwargs["model_member"].person_id == self.resumed_run.user_id

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_resumed_run_whose_member_is_gone_has_no_person(self):
        """A deleted member's run loses its `user_id` to `SET NULL`. The approver
        releasing it does not step into the gap: the person is the run's or
        nobody."""
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}}, orphaned=True
        )

        assert self.resumer.user_id is not None, "the approver is a real member"
        assert build.call_args.kwargs["run_person"] is None
        assert build.call_args.kwargs["model_member"].person_id is None

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_legacy_parked_event_run_resumes_with_no_person(self):
        """Parked before `public_origin` was stored, a trigger run cannot say
        whether a delivery fired it. It fails closed: an outsider's input must not
        come back as the creator's own."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "subject_is_publisher_fallback": True,
                },
            },
            surface=RunSurface.SCHEDULE,
        )

        assert build.call_args.kwargs["run_person"] is None

    @pytest.mark.anyio
    async def test_a_parked_run_with_a_stored_public_origin_false_keeps_its_creator(self):
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "subject_is_publisher_fallback": True,
                    "public_origin": False,
                },
            },
            surface=RunSurface.SCHEDULE,
        )

        assert build.call_args.kwargs["run_person"] == self.resumed_run.user_id

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_resumed_public_origin_run_still_has_no_person(self):
        """An outsider's input parked for approval is still an outsider's input
        when a member approves it - the approver lends the run no person."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {"approval_mode": "follow_agent", "public_origin": True},
            }
        )

        assert self.resumed_run.user_id is not None, "the run still records its principal"
        assert build.call_args.kwargs["run_person"] is None

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("stored", [True, False])
    async def test_a_resumed_run_quotes_others_as_it_was_admitted(self, stored: bool):
        """An agent asked in a record thread (#3959) that parked a write still holds
        every platform write when the asker approves that one: the terms decide."""
        from app.services import agent_runner

        admitted: dict[str, Any] = {"approval_mode": "follow_agent"}
        if stored:
            admitted["quotes_others"] = True
        with patch.object(
            agent_runner,
            "build_toolsets_for_agent",
            new=AsyncMock(wraps=agent_runner.build_toolsets_for_agent),
        ) as toolsets:
            await self._resumed(
                paused_state={"messages": [], "tool_call_ids": {}, "admitted_as": admitted}
            )

        assert toolsets.await_args.kwargs["quotes_others"] is stored

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("stored", [True, False])
    async def test_a_resumed_run_is_impersonated_as_it_was_admitted(self, stored: bool):
        """No impersonating request is left when an approver resumes the run: the terms it
        parked with decide, never the resumer's own session."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {"approval_mode": "follow_agent", "impersonated": stored},
            }
        )

        assert build.call_args.kwargs["impersonated"] is stored
        assert build.call_args.kwargs["model_member"].impersonated is stored

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_the_model_resolves_for_the_runs_own_person_not_the_approver(self):
        """A ChatGPT sign-in is one person's subscription: an approver releasing a
        member's run must not lend it theirs, nor be the one asked about the
        member's."""
        await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "acts_for_sender": True,
                    "audience_user_id": str(_THE_ASKER),
                    "audience_room_key": None,
                },
            }
        )

        asked_for = self.resolve.await_args_list[0].args[0]
        assert self.resumer.user_id != _THE_ASKER, "the fixture must differ"
        assert asked_for.user_id == _THE_ASKER
        assert asked_for.organization_id == self.resumer.organization_id

    @pytest.mark.anyio
    async def test_a_parked_fire_keeps_the_terms_it_was_admitted_on(self):
        """An event trigger acting as its creator parks read-only and with search
        closed; an approver releasing it must not reopen either (#2027)."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "acts_for_sender": True,
                    "audience_user_id": str(_THE_ASKER),
                    "audience_room_key": None,
                    "audience_writes_memory": False,
                    "audience_searches_conversations": False,
                },
            }
        )

        assert build.call_args.kwargs["audience"] == RunAudience(
            user_id=_THE_ASKER, writes_memory=False, searches_conversations=False
        )

    @pytest.mark.anyio
    async def test_a_parked_publisher_fallback_run_resumes_keying_on_nobody(self):
        """A run that stood a publisher in for an anonymous visitor had no person
        store. The parked state records that as an audience with no user, so the
        resume keys on nobody rather than on whoever approved it."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "acts_for_sender": False,
                    "audience_user_id": None,
                    "audience_room_key": None,
                },
            }
        )

        assert build.call_args.kwargs["audience"] == RunAudience()

    @pytest.mark.anyio
    async def test_a_parked_publisher_fallback_run_does_not_borrow_the_publishers_mcp(self):
        """The resume half of #1469. A publisher-fallback run parks with
        `acts_for_sender` set and its user_id the publisher, so the naive resume
        resolved personal MCP to the publisher and reached a third-party service
        with their credentials on an anonymous guest's behalf. The parked terms
        record that the subject was a stand-in - the approver's context cannot say
        so - and the continuation keys personal MCP on nobody."""
        with patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            await self._resumed(
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {
                        "approval_mode": "follow_agent",
                        "acts_for_sender": True,
                        "audience_user_id": None,
                        "audience_room_key": None,
                        "subject_is_publisher_fallback": True,
                    },
                }
            )

        assert self.resumed_run.user_id is not None, "the run still records the publisher"
        assert toolsets.await_args.kwargs["sender_user_id"] is None

    @pytest.mark.anyio
    @pytest.mark.parametrize("reason", ["deleted", "removed", "orphaned"])
    async def test_a_room_resume_requires_the_original_writer(self, reason: str) -> None:
        with (
            patch.object(
                AgentRunnerService, "_in_room", new=AsyncMock(return_value=reason != "deleted")
            ),
            patch.object(
                ConversationService,
                "get_conversation",
                new=AsyncMock(side_effect=NotFoundError(message="No longer a member")),
            ) as access,
            pytest.raises(NotFoundError if reason == "removed" else AuthorizationError),
        ):
            await self._resumed(
                paused_state={"messages": [], "tool_call_ids": {}},
                surface=RunSurface.WEB,
                conversation_id=None if reason == "deleted" else uuid.uuid4(),
                was_in_room=True,
                orphaned=reason == "orphaned",
            )
        assert access.await_count == int(reason == "removed")

    @pytest.mark.anyio
    async def test_a_web_room_resume_never_reaches_a_personal_mcp_account(self) -> None:
        conversation_id = uuid.uuid4()
        with (
            patch.object(ConversationService, "get_conversation", new=AsyncMock()) as access,
            patch.object(AgentRunnerService, "_in_room", new=AsyncMock(return_value=True)) as room,
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
        ):
            build = await self._resumed(
                paused_state={
                    "messages": [],
                    "tool_call_ids": {},
                    "admitted_as": {"approval_mode": "follow_agent", "acts_for_sender": True},
                },
                surface=RunSurface.WEB,
                conversation_id=conversation_id,
            )

        assert access.await_args.args == (conversation_id,)
        assert access.await_args.kwargs["user_id"] == self.resumed_run.user_id
        assert access.await_args.kwargs["for_write"] and access.await_args.kwargs["turn"]
        assert build.call_args.kwargs["in_room"] is True
        assert room.await_args.args[1] == conversation_id
        assert build.call_args.args[0].trace_content == "none"
        assert toolsets.await_args.kwargs["sender_user_id"] is None
        assert toolsets.await_args.kwargs["quotes_others"] is True

    @pytest.mark.anyio
    @pytest.mark.parametrize("was_in_room", [True, False])
    async def test_only_a_resumed_room_run_may_still_ask_for_a_vote(
        self, was_in_room: bool
    ) -> None:
        with (
            patch.object(ConversationService, "get_conversation", new=AsyncMock()),
            patch.object(AgentRunnerService, "_in_room", new=AsyncMock(return_value=was_in_room)),
            patch.object(ConversationService, "thread_quote", new=AsyncMock(return_value=None)),
        ):
            build = await self._resumed(
                paused_state={"messages": [], "tool_call_ids": {}},
                surface=RunSurface.WEB,
                conversation_id=uuid.uuid4(),
                was_in_room=was_in_room,
            )
        offered = {
            name
            for toolset in build.call_args.kwargs["extra_toolsets"] or []
            for name in getattr(toolset, "tools", {})
        }
        assert ("start_poll" in offered) is was_in_room

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("from_room", [True, False])
    async def test_resumed_tracing_respects_room_evidence_after_retention(
        self, from_room: bool
    ) -> None:
        build = await self._resumed(
            paused_state={"messages": [], "tool_call_ids": {}},
            source_room_ids=[None] if from_room else None,
        )
        assert build.call_args.args[0].trace_content == ("none" if from_room else "full")

    @pytest.mark.anyio
    async def test_a_parked_room_run_resumes_still_in_its_room(self):
        """The room is unrecoverable from the row - `agent_runs` records no chat
        type - so without it on the parked state a resumed channel run would read
        a group conversation as a private one and lose the room's memory (#788)."""
        build = await self._resumed(
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {
                    "approval_mode": "follow_agent",
                    "acts_for_sender": True,
                    "audience_user_id": str(_THE_ASKER),
                    "audience_room_key": "room:slack:C1",
                },
            }
        )

        audience = build.call_args.kwargs["audience"]
        assert audience.room_key == "room:slack:C1"
        assert not audience.private

    @pytest.mark.anyio
    async def test_a_run_parked_with_nobody_at_the_keyboard_resumes_the_same_way(self):
        """The default, and what a run admitted through an API key or an
        unlinked chat account was."""
        with patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            await self._resumed(paused_state={"messages": [], "tool_call_ids": {}})

        assert toolsets.await_args.kwargs["sender_user_id"] is None

    @pytest.mark.anyio
    async def test_leaving_the_queue_is_committed_before_the_call_is_replayed(self):
        """A crash mid-replay must find the run `running`, not parked.

        `mark_running` only flushed, so a process that died between replaying an
        approved call and the terminal write rolled the status back to
        `awaiting_approval` with the approval still marked approved - and the
        next resume replayed the call, re-sending whatever it had already sent
        (#3). The commit in `_run` sits between the two, so the state transition
        `claim_parked_run` guards is durable before anything side-effecting runs.
        """
        db = _db()
        service = AgentRunnerService(db)
        approval = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        built = self._built()
        order: list[str] = []

        async def note_commit() -> None:
            order.append("commit")

        async def note_mark(*_args: Any, **_kwargs: Any) -> MagicMock:
            order.append("mark_running")
            return run

        async def note_model(*_args: Any, **_kwargs: Any) -> MagicMock:
            order.append("model")
            return MagicMock(output="sent")

        db.commit = AsyncMock(side_effect=note_commit)
        built.agent.run = AsyncMock(side_effect=note_model)

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.mark_running",
                new=AsyncMock(side_effect=note_mark),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            await service.resume(_ctx(), run.id)

        assert order[:3] == ["mark_running", "commit", "model"]

    @pytest.mark.anyio
    async def test_a_resumed_run_records_its_continuation_and_invents_no_question(self):
        """A resumed run used to record nothing at all: `resume` replays through
        `_run`, and the write lived in each surface. So the decision a person made
        produced work with no transcript.

        `prompt=None` is the other half. The run picks up at the tool call it
        stopped on - there is no new question, and writing one would put words in
        somebody's mouth."""
        service = AgentRunnerService(_db())
        approval = self._approval(
            status=ApprovalStatus.APPROVED.value, tool_args={"to": "customer@example.com"}
        )
        run = _parked_run(
            conversation_id=uuid.uuid4(),
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}},
        )

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=self._built()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.transcript, "record", new=AsyncMock()) as record,
        ):
            await service.resume(_ctx(), run.id)

        written = record.await_args.kwargs
        assert (written["prompt"], written["answer"]) == (None, "sent")

    @pytest.mark.anyio
    async def test_a_continuation_hands_back_what_it_called(self):
        """The only account of the second half of a turn.

        A continuation runs inside the resume request, not on the socket the
        conversation streams, so no `tool_call` frame announces what it did. A
        caller handed only the answer drew the approved call finishing and nothing
        after it - so approving looked like it had done nothing, and the next
        approval request arrived for a step that had never appeared.
        """
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        built = self._built()
        built.agent.run = AsyncMock(
            return_value=MagicMock(
                output="six sheets",
                new_messages=lambda: [
                    ModelResponse(
                        parts=[
                            ToolCallPart(
                                tool_name="execute",
                                args={"command": "python read.py"},
                                tool_call_id="call-2",
                            )
                        ]
                    ),
                    ModelRequest(
                        parts=[
                            ToolReturnPart(
                                tool_name="execute", content="6 sheets", tool_call_id="call-2"
                            )
                        ]
                    ),
                ],
            )
        )

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            segment = await service.resume(_ctx(), run.id)

        assert [(call.tool_name, call.args, call.result) for call in segment.tool_calls] == [
            ("execute", {"command": "python read.py"}, "6 sheets")
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize("remote_call", [False, True], ids=["legacy", "after-a2a"])
    async def test_a_resumed_run_keeps_the_spend_it_had_already_booked(
        self, remote_call: bool
    ) -> None:
        """Otherwise finishing it would overwrite the cost, and reset the budget."""
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.REJECTED.value, tool_args={}, note="no")
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        ceiling = Decimal("1")
        built = self._built()
        built.budget = BudgetGuard(
            ledger=built.ledger, limits=[SpendLimit(BudgetScope.RUN, ceiling)]
        )

        async def priced_request(*_args: object, **_kwargs: object) -> MagicMock:
            require_ambient_price("openai", "gpt-4.1")
            return MagicMock(output="sent")

        built.agent.run.side_effect = priced_request

        if remote_call:
            prepared = _prepared()
            prepared.run = run
            prepared.run_limit_usd = ceiling
            local = prepared.built.ledger.record(
                "gpt-4.1", RequestUsage(input_tokens=1000), "openai"
            )
            prepared.built.ledger.record(
                "a2a:reviewer", RequestUsage(), "a2a", counts_toward_cap=False
            )
            with patch(
                "app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()
            ) as park:
                await service.finish(
                    prepared,
                    status=RunStatus.AWAITING_APPROVAL,
                    paused_state=PausedRunState.model_validate(run.paused_state),
                )
            parked = park.await_args.kwargs
            for field in (
                "paused_state",
                "input_tokens",
                "output_tokens",
                "cost_usd",
                "cost_is_partial",
            ):
                setattr(run, field, parked[field])
            assert run.cost_usd == local.cost_usd > 0
            assert run.cost_is_partial is True

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built) as build,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            segment = await service.resume(_ctx(), run.id)

        recorded = finish.call_args.kwargs
        assert segment.output == "sent"
        assert recorded["cost_usd"] == run.cost_usd
        assert recorded["input_tokens"] == 1000
        assert recorded["cost_is_partial"] is remote_call
        channel = build.call_args.kwargs["request_approval"]
        assert channel.decided["call-1"] == ApprovalRejected(note="no", on_card=True)

    @pytest.mark.anyio
    async def test_a_decision_from_an_earlier_park_is_not_replayed(self):
        """A run can park twice; answering the first call again would repeat it."""
        service = AgentRunnerService(_db())
        stale = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={"to": "a@b.c"})
        current = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={"to": "d@e.f"})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(current.id): "call-2"}}
        )
        built = self._built()

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[stale, current]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            await service.resume(_ctx(), run.id)

        deferred = built.agent.run.call_args.kwargs["deferred_tool_results"]
        assert list(deferred.approvals) == ["call-2"]

    @pytest.mark.anyio
    async def test_a_run_from_another_org_is_not_found(self):
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.resume(_ctx(), uuid.uuid4())

    @pytest.mark.anyio
    async def test_a_run_still_parked_reports_what_it_is_waiting_on(self):
        """The half a resume needs to hand back, and the reason it exists.

        A continuation runs the agent, and the agent can reach a second gated call
        and park again. The response used to carry `status` alone, so a client was
        told "still awaiting approval" and given nothing to approve - and the
        continuation runs over HTTP rather than the socket a conversation streams,
        so no frame carried the new calls either. The run could only be finished
        from the approvals queue on another page.
        """
        service = AgentRunnerService(_db())
        approval_id = uuid.uuid4()
        delegate_id = uuid.uuid4()
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval_id): "tc-2"}}
        )
        decided = MagicMock(
            id=uuid.uuid4(), status="approved", tool_id="execute", tool_args={}, account=None
        )
        pending = MagicMock(
            id=approval_id,
            status="pending",
            tool_id="execute",
            tool_args={"command": "ls"},
            capability_tool_id="execute",
            context=None,
            account=None,
            subagent_name="researcher",
            subagent_agent_id=delegate_id,
        )
        with patch(
            "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
            new=AsyncMock(return_value=[decided, pending]),
        ):
            parked = await service.parked_calls(_ctx(), run)

        # The decided one is not still waiting, and the pending one carries the step
        # it parked - which the approval row does not hold, so it comes off the run's
        # own paused state.
        assert [(call.id, call.tool_call_id, call.tool_name) for call in parked] == [
            (approval_id, "tc-2", "execute")
        ]
        assert parked[0].tool_args == {"command": "ls"}
        assert (parked[0].subagent_name, parked[0].subagent_agent_id) == ("researcher", delegate_id)

    @pytest.mark.anyio
    async def test_a_run_that_finished_is_waiting_on_nothing(self):
        """Asked of every resume, so the common answer has to be cheap and empty."""
        service = AgentRunnerService(_db())

        assert (
            await service.parked_calls(_ctx(), _parked_run(status=RunStatus.COMPLETED.value)) == []
        )

    @pytest.mark.anyio
    async def test_a_run_parked_before_the_map_existed_still_names_its_calls(self):
        """`tool_call_id` is a step a surface cannot mark, not a call it cannot decide."""
        service = AgentRunnerService(_db())
        run = _parked_run(paused_state={"messages": []})
        pending = MagicMock(
            id=uuid.uuid4(),
            status="pending",
            tool_id="execute",
            tool_args={},
            capability_tool_id=None,
            context=None,
            account=None,
            subagent_name=None,
            subagent_agent_id=None,
        )
        with patch(
            "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
            new=AsyncMock(return_value=[pending]),
        ):
            parked = await service.parked_calls(_ctx(), run)

        assert parked[0].tool_call_id is None

    @pytest.mark.anyio
    async def test_a_call_waiting_for_a_person_no_longer_found_names_nobody(self):
        """`waits_for` draws a person; with no row left to draw, the call names nobody."""
        service = AgentRunnerService(_db())
        pending = MagicMock(
            id=uuid.uuid4(),
            status="pending",
            tool_id="agenticos_publish_agent",
            tool_args={},
            capability_tool_id=None,
            context=None,
            account=None,
            subagent_name=None,
            subagent_agent_id=None,
            always_asks=True,
            platform_call=True,
        )
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[pending]),
            ),
            patch(
                "app.services.agent_runner.user_repo.get_by_id", new=AsyncMock(return_value=None)
            ) as looked_up,
        ):
            [call] = await service.parked_calls(_ctx(), _parked_run())

        looked_up.assert_awaited_once()
        assert call.waits_for is None

    @pytest.mark.anyio
    async def test_a_run_that_is_not_parked_cannot_be_resumed(self):
        """Resuming a completed run would replay tool calls it already made."""
        service = AgentRunnerService(_db())
        run = _parked_run(status=RunStatus.COMPLETED.value)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            pytest.raises(BadRequestError, match="not waiting"),
        ):
            await service.resume(_ctx(), run.id)

    @pytest.mark.anyio
    async def test_a_parked_run_without_stored_state_fails_loudly(self):
        service = AgentRunnerService(_db())
        run = _parked_run(paused_state=None)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            pytest.raises(BadRequestError, match="state needed"),
        ):
            await service.resume(_ctx(), run.id)

    @pytest.mark.anyio
    async def test_an_outstanding_decision_blocks_the_resume(self):
        """Continuing now would drop that call silently."""
        service = AgentRunnerService(_db())
        run = _parked_run()
        pending = self._approval(status=ApprovalStatus.PENDING.value, tool_args={})
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[pending]),
            ),
            pytest.raises(BadRequestError, match="awaiting a decision"),
        ):
            await service.resume(_ctx(), run.id)

    @pytest.mark.anyio
    async def test_a_run_whose_version_is_gone_cannot_be_resumed(self):
        """Continuing on whatever is published now answers a question nobody asked."""
        service = AgentRunnerService(_db())
        run = _parked_run()
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=None),
            ),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            pytest.raises(BadRequestError, match="no longer exists"),
        ):
            await service.resume(_ctx(), run.id)

    @pytest.mark.anyio
    async def test_a_run_with_no_recorded_version_cannot_be_resumed(self):
        service = AgentRunnerService(_db())
        run = _parked_run(agent_version_id=None)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            pytest.raises(BadRequestError, match="no longer exists"),
        ):
            await service.resume(_ctx(), run.id)

    @pytest.mark.anyio
    async def test_a_run_leaves_the_queue_before_anything_is_replayed(self):
        """A double-clicked Approve must not replay the side effect twice.

        The row is locked while this transaction runs; what makes the second
        request refuse afterwards is finding the run no longer parked, so the
        status has to change before the tool call is replayed, not after.
        """
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        status_when_replayed: list[str] = []

        async def record_status(*args, **kwargs):
            status_when_replayed.append(run.status)
            return MagicMock(output="sent")

        built = self._built()
        built.agent.run = AsyncMock(side_effect=record_status)

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            await service.resume(_ctx(), run.id)

        assert status_when_replayed == [RunStatus.RUNNING.value]

    @pytest.mark.anyio
    async def test_a_run_whose_spec_no_longer_builds_is_still_resumable(self):
        """A build that refuses must not spend the decision that got it there.

        `claim_parked_run` only ever hands out a run that is still
        `awaiting_approval`, so a run flipped to `running` by an attempt that then
        failed to build is a run nobody can finish - carrying an approval a person
        granted, and reporting nothing. The build therefore happens while the row
        is still parked.

        The failure here is the one that happens to real deployments: the secret a
        binding names was deleted after the run parked, so the unsealed map no
        longer holds it and the registry refuses rather than running the
        capability without its key. What proves the run survived it is the second
        attempt reaching the same refusal - not "this run is not waiting for
        approval".
        """
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        version = MagicMock()
        version.spec = AgentSpec(
            name="Researcher",
            model_profile_id=uuid.uuid4(),
            capabilities=[
                CapabilityBindingSpec(
                    id="web_research",
                    config={"method": "tavily"},
                    secret_id=uuid.uuid4(),
                )
            ],
        ).model_dump(mode="json")

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            # What a deleted secret looks like from here: the id resolves to
            # nothing, which is exactly what `resolve_for_bindings` returns for a
            # row that is gone.
            patch.object(service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})),
        ):
            for _ in range(2):
                with pytest.raises(BadRequestError, match="no longer has"):
                    await service.resume(_ctx(), run.id)

        assert run.status == RunStatus.AWAITING_APPROVAL.value

    @pytest.mark.anyio
    async def test_a_resume_whose_continuation_fails_records_the_status_and_conveys_it(self):
        """The failure reaches the caller, and the recorded status travels with it.

        The gap #262 fixes: when the continuation raises, `_run` records the run
        `failed` and commits it, then re-raises - and the resume route used to let
        that raw exception through with no status, so a web-chat surface (which
        learns a delegate's outcome only from this HTTP answer) left an
        `awaiting_approval` panel waiting on a decision already spent, on a run that
        can no longer be resumed. `resume` now re-raises `RunExecutionError` carrying
        the recorded status, while still surfacing the failure - the original
        exception is chained, not swallowed.
        """
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        built = self._built()
        blew_up = RuntimeError("the tool the approval unblocked then failed")
        built.agent.run = AsyncMock(side_effect=blew_up)
        step = MagicMock(status=RunStatus.AWAITING_APPROVAL.value)

        # The real `finish` runs; `finish_run` is the one call stubbed, and it stamps
        # the terminal status onto the row the way the repository does - which is what
        # makes `run.status` the recorded truth by the time `resume` reads it.
        async def record_terminal_status(*args: Any, **kwargs: Any) -> Any:
            run.status = kwargs["status"]
            run.error = kwargs["error"]
            return run

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch(
                "app.services.agent_runner.agent_run_repo.finish_run",
                new=AsyncMock(side_effect=record_terminal_status),
            ),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.conversation_repo.get_open_tool_call_in_run",
                new=AsyncMock(return_value=step),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.complete_tool_call", new=AsyncMock()
            ) as closed,
            pytest.raises(RunExecutionError) as raised,
        ):
            await service.resume(_ctx(), run.id)

        # The run was recorded terminal, and the caller is told which status.
        assert run.status == RunStatus.FAILED.value
        # The approved call never ran: its step no longer waits on the spent decision.
        closed.assert_awaited_once()
        assert closed.await_args.kwargs["db_tool_call"] is step
        assert closed.await_args.kwargs["success"] is False
        assert closed.await_args.kwargs["result"] == (
            "Not run: the run ended (failed) before this approved call ran."
        )
        assert raised.value.details == {"run_id": str(run.id), "status": RunStatus.FAILED.value}
        # And why, in the sentence the run recorded - never the exception's own text.
        assert raised.value.message == (
            "The run failed while continuing after approval: The run did not finish "
            "(RuntimeError) - retry it, and check the agent's model profile if it keeps "
            "failing. The server log has the full error."
        )
        # The failure is conveyed, not hidden: the original exception is chained.
        assert raised.value.__cause__ is blew_up

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("ending", "open_step", "closed_as"),
        [
            # A continuation that ended without reaching the approved call.
            ("completed", True, "completed"),
            ("cancelled", True, "cancelled"),
            # The transcript already closed it: nothing is left to settle.
            ("completed", False, None),
            ("cancelled", False, None),
        ],
    )
    async def test_an_approved_call_the_ended_run_never_ran_is_closed_as_not_run(
        self, ending: str, open_step: bool, closed_as: str | None
    ) -> None:
        service = AgentRunnerService(_db())
        approval = self._approval(status=ApprovalStatus.APPROVED.value, tool_args={})
        run = _parked_run(
            paused_state={"messages": [], "tool_call_ids": {str(approval.id): "call-1"}}
        )
        built = self._built()
        if ending == "cancelled":
            built.agent.run = AsyncMock(side_effect=asyncio.CancelledError)
        step = MagicMock(status=RunStatus.AWAITING_APPROVAL.value) if open_step else None

        async def record_terminal_status(*args: Any, **kwargs: Any) -> Any:
            run.status = kwargs["status"]
            return run

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=self._version()),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch(
                "app.services.agent_runner.agent_run_repo.finish_run",
                new=AsyncMock(side_effect=record_terminal_status),
            ),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.conversation_repo.get_open_tool_call_in_run",
                new=AsyncMock(return_value=step),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.complete_tool_call", new=AsyncMock()
            ) as closed,
        ):
            if ending == "cancelled":
                with pytest.raises(asyncio.CancelledError):
                    await service.resume(_ctx(), run.id)
            else:
                await service.resume(_ctx(), run.id)

        assert run.status == ending
        if closed_as is None:
            closed.assert_not_awaited()
        else:
            assert closed.await_args.kwargs["result"] == (
                f"Not run: the run ended ({closed_as}) before this approved call ran."
            )


class TestWhoTheRunSaysItIs:
    """What the agent is told about the person asking.

    `AgentDeps.user_id` reaches every tool, and a tool that writes it into a
    record, a filter or a prompt cannot tell a real id from a plausible-looking
    string. That makes stringifying an absent subject worse than passing none:
    `"None"` is the one wrong answer that looks like an answer.
    """

    @staticmethod
    async def _built_with(ctx: AuthContext) -> dict[str, object]:
        """Prepare a run and hand back what the factory was called with."""
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(ctx, agent.id)

        return build.call_args.kwargs

    @pytest.mark.anyio
    async def test_a_run_with_a_person_behind_it_names_them(self):
        ctx = _ctx()

        assert (await self._built_with(ctx))["user_id"] == str(ctx.user_id)

    @pytest.mark.anyio
    async def test_a_run_with_nobody_behind_it_says_nobody_rather_than_the_string_None(self):
        """`str(None)` is `"None"`, and a tool would take it for an id."""
        anonymous = AuthContext.anonymous(uuid.uuid4())

        assert (await self._built_with(anonymous))["user_id"] is None

    @pytest.mark.anyio
    async def test_a_run_with_nobody_behind_it_opens_a_row_with_no_user(self):
        """`agent_runs.user_id` is nullable, and null is the honest value.

        The run is still accounted for - it has an organization, a cost and a
        surface - it simply has no person to attribute it to.
        """
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch("app.services.agent_runner.build_agent"),
        ):
            await service.prepare(AuthContext.anonymous(uuid.uuid4()), agent.id)

        assert create_run.call_args.kwargs["user_id"] is None

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "surface", [RunSurface.SLACK, RunSurface.TELEGRAM, RunSurface.MATTERMOST, RunSurface.TEAMS]
    )
    async def test_a_channel_run_records_the_chat_account_that_asked(self, surface):
        """Who asked and who it ran as are different questions in a room (#639).

        The row carries both, so a turn from a chat account nobody has linked is
        still attributable - and becomes attributable to a *person* the moment
        that account is linked, without rewriting the run.
        """
        identity_id = uuid.uuid4()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        ctx = AuthContext(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role=OrgRoleName.VIEWER,
            channel_identity_id=identity_id,
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch("app.services.agent_runner.build_agent"),
        ):
            prepared = await service.prepare(ctx, agent.id, surface=surface)

        assert prepared.automatic_outbound is False
        assert create_run.call_args.kwargs["channel_identity_id"] == identity_id

    @pytest.mark.anyio
    async def test_a_run_from_anywhere_else_records_no_chat_account(self):
        """The dashboard, the playground and the API are reached as a person."""
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch("app.services.agent_runner.build_agent"),
        ):
            await service.prepare(_ctx(), agent.id)

        assert create_run.call_args.kwargs["channel_identity_id"] is None


def _exposure(*, organization_id=None, environment_id=None, surface="web", prompt=None, tools=None):
    """A binding row.

    `surface`, `prompt` and `tools` are real values rather than mock attributes:
    the run appends what the surface renders, what the binding was told, and
    which channel lookups it granted. A mock for the first two is a `MagicMock`
    concatenated into the agent's instructions, and one for the third is a
    capability config the model would be offered.
    """
    return MagicMock(
        id=uuid.uuid4(),
        organization_id=organization_id or uuid.uuid4(),
        environment_id=environment_id,
        surface=surface,
        prompt=prompt,
        tools=tools or [],
    )


class TestARunThatArrivedThroughABinding:
    """Attribution: the run has to carry which binding admitted it.

    "Where did this run come from" is the first question asked about a run
    nobody recognizes, and after the binding is deleted the run's own row is
    the only record of the answer.
    """

    @staticmethod
    async def _prepare(exposure, *, run=None):
        """Prepare a run and hand back the row that was opened and the caps built."""
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        opened = run or MagicMock(id=uuid.uuid4(), exposure_id=exposure.id if exposure else None)

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=opened),
            ) as create_run,
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(_ctx(), agent.id, exposure=exposure)

        return create_run.call_args.kwargs, build.call_args.kwargs

    @pytest.mark.anyio
    async def test_a_draft_candidate_runs_unattributed_on_the_environments_connections(self):
        """An eval of a draft: the draft answers, the environment lends only its
        connections, and the run row names no version - so the draft's answers
        never count as the published version's."""
        ctx = _ctx()
        environment_id = uuid.uuid4()
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        draft = AgentSpec(name="Support", instructions="Being edited")
        candidate = UnpublishedCandidate(draft)

        with (
            patch.object(service.registry, "get_runnable_spec") as published,
            patch.object(
                service.registry,
                "get_candidate_spec",
                new=AsyncMock(return_value=(agent, draft, None)),
            ) as resolve,
            patch(
                "app.services.agent_runner.agent_environment_repo.get",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.agent_runner.agent_environment_repo.list_connections",
                new=AsyncMock(return_value=[]),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch("app.services.agent_runner.build_agent"),
        ):
            prepared = await service.prepare(
                ctx, agent.id, environment_id=environment_id, candidate=candidate
            )

        published.assert_not_called()
        assert resolve.call_args.args == (ctx, agent.id, candidate)
        assert resolve.call_args.kwargs["environment_id"] == environment_id
        assert prepared.spec.instructions.startswith("Being edited")
        opened = create_run.call_args.kwargs
        assert opened["agent_version_id"] is None
        assert opened["environment_id"] == environment_id

    @pytest.mark.anyio
    async def test_the_bindings_environment_decides_the_version_and_is_recorded(self):
        """A bot bound to `dev` serves dev without the channel router knowing
        environments exist - the binding carries it, the run records it."""
        environment_id = uuid.uuid4()
        exposure = _exposure(environment_id=environment_id)
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        pinned_version_id = uuid.uuid4()

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, AgentSpec(name="Support"), pinned_version_id)),
            ) as resolve,
            patch(
                "app.services.agent_runner.agent_environment_repo.get",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.agent_runner.agent_environment_repo.list_connections",
                new=AsyncMock(return_value=[]),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch("app.services.agent_runner.build_agent"),
        ):
            await service.prepare(_ctx(), agent.id, exposure=exposure)

        assert resolve.call_args.kwargs["environment_id"] == environment_id
        opened = create_run.call_args.kwargs
        assert opened["environment_id"] == environment_id
        # The run records the version the environment resolved, not the
        # default of the moment - or history would lie about what answered.
        assert opened["agent_version_id"] == pinned_version_id

    @staticmethod
    async def _prepare_in_staging(
        spec: AgentSpec, rows: list[AgentEnvironmentConnection]
    ) -> tuple[AsyncMock, AsyncMock, MagicMock]:
        environment_id = uuid.uuid4()
        exposure = _exposure(environment_id=environment_id)
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        listed = AsyncMock(return_value=rows)
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.agent_environment_repo.get",
                new=AsyncMock(return_value=None),
            ),
            patch("app.services.agent_runner.agent_environment_repo.list_connections", new=listed),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(
                service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})
            ) as unsealed,
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(_ctx(), agent.id, exposure=exposure)
        assert listed.await_args.kwargs["environment_ids"] == [environment_id]
        return toolsets, unsealed, build

    @pytest.mark.anyio
    async def test_a_staging_bot_reaches_the_environments_test_connections(self):
        """The same mechanism an eval uses, outside one: a bot bound to staging
        answers with the sandbox CRM and the test key, never production's."""
        crm, sandbox = uuid.uuid4(), uuid.uuid4()
        live_key, test_key = uuid.uuid4(), uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            mcp_servers=[OrgMcpServerRef(connection_id=crm)],
            capabilities=[
                CapabilityBindingSpec(id="clock"),
                CapabilityBindingSpec(
                    id="web_research", config={"provider": "tavily"}, secret_id=live_key
                ),
            ],
        )

        toolsets, unsealed, build = await self._prepare_in_staging(
            spec,
            [
                AgentEnvironmentConnection(
                    kind="mcp", production_id=crm, test_connection_id=sandbox
                ),
                AgentEnvironmentConnection(
                    kind="secret", production_id=live_key, test_secret_id=test_key
                ),
            ],
        )

        assert toolsets.await_args.kwargs["test_connections"] == {crm: sandbox}
        assert unsealed.await_args.args[1] == [test_key]
        assert [(b.id, b.secret_id) for b in build.call_args.args[0].capabilities] == [
            ("clock", None),
            ("web_research", test_key),
        ]

    @pytest.mark.anyio
    async def test_a_deleted_test_key_refuses_the_run_rather_than_use_production(self):
        live_key = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            capabilities=[
                CapabilityBindingSpec(
                    id="web_research", config={"provider": "tavily"}, secret_id=live_key
                )
            ],
        )

        with pytest.raises(BadRequestError, match="test key"):
            await self._prepare_in_staging(
                spec,
                [AgentEnvironmentConnection(kind="secret", production_id=live_key)],
            )

    @pytest.mark.anyio
    async def test_the_run_records_the_binding_that_admitted_it(self):
        """Without it, "what has this binding spent" has no answer at all."""
        exposure = _exposure()

        opened, _ = await self._prepare(exposure)

        assert opened["exposure_id"] == exposure.id

    @pytest.mark.anyio
    async def test_a_run_reached_as_a_person_records_no_binding(self):
        """The dashboard, the playground and the API are not places an agent was published to."""
        opened, _ = await self._prepare(None)

        assert opened["exposure_id"] is None


class TestEnvironmentObservability:
    """An environment aims its runs' traces; the tag is always its name."""

    @pytest.mark.anyio
    async def test_the_environments_token_and_name_win(self):
        """The tag comes from the row's name, never from configuration - so the
        tag and the environment cannot disagree."""
        env_secret = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            observability=ObservabilitySpec(
                token_secret_id=uuid.uuid4(),
                service_name="from-spec",
                environment="free-text",
                organization="acme",
                project="support",
            ),
        )
        environment = MagicMock(logfire_token_secret_id=env_secret, service_name="from-env")
        environment.name = "client-prod"
        service = AgentRunnerService(_db())

        with patch(
            "app.services.agent_runner.agent_environment_repo.get",
            new=AsyncMock(return_value=environment),
        ):
            merged = await service._with_environment_observability(
                _ctx(), spec, environment_id=uuid.uuid4()
            )

        assert merged.observability is not None
        assert merged.observability.token_secret_id == env_secret
        assert merged.observability.organization is None
        assert merged.observability.project is None
        assert merged.observability.service_name == "from-env"
        assert merged.observability.environment == "client-prod"

    @pytest.mark.anyio
    async def test_an_environment_without_a_token_falls_through_to_the_specs(self):
        spec_secret = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            observability=ObservabilitySpec(
                token_secret_id=spec_secret,
                environment="free-text",
                organization="acme",
                project="support",
            ),
        )
        environment = MagicMock(logfire_token_secret_id=None, service_name=None)
        environment.name = "dev"
        service = AgentRunnerService(_db())

        with patch(
            "app.services.agent_runner.agent_environment_repo.get",
            new=AsyncMock(return_value=environment),
        ):
            merged = await service._with_environment_observability(
                _ctx(), spec, environment_id=uuid.uuid4()
            )

        assert merged.observability is not None
        assert merged.observability.token_secret_id == spec_secret
        assert merged.observability.organization == "acme"
        assert merged.observability.project == "support"
        # The one thing the environment always decides.
        assert merged.observability.environment == "dev"

    @pytest.mark.anyio
    async def test_the_agents_content_choice_survives_the_environment_merge(self):
        """An environment redirects where traces go, not how much they carry: a
        client's `none` must not be undone by pinning the run to an environment."""
        spec = AgentSpec(
            name="Support",
            observability=ObservabilitySpec(token_secret_id=uuid.uuid4(), content="none"),
        )
        environment = MagicMock(logfire_token_secret_id=uuid.uuid4(), service_name=None)
        environment.name = "client-prod"
        service = AgentRunnerService(_db())

        with patch(
            "app.services.agent_runner.agent_environment_repo.get",
            new=AsyncMock(return_value=environment),
        ):
            merged = await service._with_environment_observability(
                _ctx(), spec, environment_id=uuid.uuid4()
            )

        assert merged.observability is not None
        assert merged.observability.content == "none"

    @pytest.mark.anyio
    async def test_an_agent_with_no_block_traced_by_the_environment_records_full(self):
        """When only the environment supplies a token, the agent made no content
        choice, so the default `full` applies."""
        spec = AgentSpec(name="Support")
        environment = MagicMock(logfire_token_secret_id=uuid.uuid4(), service_name=None)
        environment.name = "dev"
        service = AgentRunnerService(_db())

        with patch(
            "app.services.agent_runner.agent_environment_repo.get",
            new=AsyncMock(return_value=environment),
        ):
            merged = await service._with_environment_observability(
                _ctx(), spec, environment_id=uuid.uuid4()
            )

        assert merged.observability is not None
        assert merged.observability.content == "full"

    @pytest.mark.anyio
    async def test_no_token_from_either_source_stays_untraced(self):
        """A tag into nowhere is not observability - the spec is left alone."""
        spec = AgentSpec(name="Support")
        environment = MagicMock(logfire_token_secret_id=None, service_name=None)
        environment.name = "dev"
        service = AgentRunnerService(_db())

        with patch(
            "app.services.agent_runner.agent_environment_repo.get",
            new=AsyncMock(return_value=environment),
        ):
            merged = await service._with_environment_observability(
                _ctx(), spec, environment_id=uuid.uuid4()
            )

        assert merged is spec

    @pytest.mark.anyio
    async def test_no_environment_means_the_spec_as_written(self):
        spec = AgentSpec(name="Support")
        service = AgentRunnerService(_db())

        merged = await service._with_environment_observability(_ctx(), spec, environment_id=None)

        assert merged is spec


class TestTracingSecret:
    @pytest.mark.security
    @pytest.mark.anyio
    async def test_the_tracing_token_is_unsealed_with_the_capability_secrets(self):
        """One pass over the vault, not two.

        The agent's own Logfire token is the same kind of reference a capability
        secret is, resolved at the same moment - a second unsealing path would
        be a second place for a tenant check to be missed.
        """
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        token_secret = uuid.uuid4()
        spec = AgentSpec(
            name="Traced",
            model_profile_id=uuid.uuid4(),
            observability=ObservabilitySpec(token_secret_id=token_secret),
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(
                service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})
            ) as resolve_secrets,
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent", return_value=MagicMock()),
        ):
            await service.prepare(ctx, agent.id)

        assert resolve_secrets.call_args.args[1] == [token_secret]


class TestTheWorkspaceReachesTheAgent:
    """The capability cannot open its own workspace, so the runner hands it one.

    Opening reads the database - a stored document, the row saying which session
    belongs to which conversation - and capabilities are built inside
    `build_agent`, which holds no session. So the seam is `resources`, the same
    way collection names travel, and if it breaks the agent silently gets a
    scratch workspace that evaporates instead of the one holding its files.
    """

    @staticmethod
    async def _prepare(spec, skills=(), shares=()):
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        opened = MagicMock(id=uuid.uuid4(), exposure_id=None)

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(
                service.skills, "resolve_for_agent", new=AsyncMock(return_value=list(skills))
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=opened),
            ),
            # The workspace row is the only database access `prepare` gained;
            # everything else about the workspace is in-process.
            patch(
                "app.services.sandbox_workspace.workspace_repo.get_by_key",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.sandbox_workspace.workspace_repo.create",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            # Whether anybody else may write in the conversation, and so work in
            # its container - see `_workspace_shared`.
            patch(
                "app.services.agent_runner.conversation_share_repo.get_shares_for_conversation",
                new=AsyncMock(return_value=shares),
            ),
            # What the thread already holds of the person's attachments (#2481).
            patch(
                "app.services.agent_runner.find_earlier_attachments",
                new=AsyncMock(return_value=None),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            prepared = await service.prepare(_ctx(), agent.id, conversation_id=uuid.uuid4())

        return prepared, build.call_args

    @pytest.mark.anyio
    async def test_the_opened_workspace_is_handed_to_the_capabilities(self):
        spec = AgentSpec(name="Analyst", capabilities=[{"id": "sandbox", "config": {}}])

        prepared, built = await self._prepare(spec)

        assert prepared.workspace is not None
        assert prepared.project_workspace is not None
        assert built.kwargs["resources"][WORKSPACE_RESOURCE] is prepared.project_workspace.workspace
        assert prepared.project_workspace.original is prepared.workspace.workspace
        # A chat nobody else may write in: a person's own sign-in may run in it.
        assert built.kwargs["resources"][WORKSPACE_SHARED_RESOURCE] is False

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("permission", "shared"), [("edit", True), ("view", False)], ids=["editor", "reader"]
    )
    async def test_a_chat_shared_to_edit_has_a_shared_container(
        self, permission: str, shared: bool
    ):
        """An editor's turns run in the same container, as the same user."""
        spec = AgentSpec(name="Analyst", capabilities=[{"id": "sandbox", "config": {}}])
        share = MagicMock(shared_with=uuid.uuid4(), permission=permission)

        _, built = await self._prepare(spec, shares=[share])

        assert built.kwargs["resources"][WORKSPACE_SHARED_RESOURCE] is shared

    @pytest.mark.anyio
    async def test_an_agent_without_one_is_handed_nothing(self):
        """A resource key present-but-empty would make the capability build a
        workspace it thinks is real."""
        prepared, built = await self._prepare(AgentSpec(name="Plain"))

        assert prepared.workspace is None
        assert WORKSPACE_RESOURCE not in built.kwargs["resources"]

    @pytest.mark.anyio
    @pytest.mark.parametrize("enabled", [True, False], ids=["notices-on", "notices-off"])
    async def test_the_stale_file_check_is_added_once_for_the_project_workspace(
        self, enabled: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The runner adds one check even when project tools are available through multiple paths."""
        from app.agents.capabilities.sandbox._stale import StaleProjectFiles
        from app.core.config import settings

        monkeypatch.setattr(settings, "PROJECT_STALE_FILE_NOTICES", enabled)
        spec = AgentSpec(name="Analyst", capabilities=[{"id": "sandbox", "config": {}}])

        prepared, built = await self._prepare(spec)

        checks = [
            capability
            for capability in built.kwargs["extra_capabilities"]
            if isinstance(capability, StaleProjectFiles)
        ]
        assert [check.port for check in checks] == ([prepared.project_workspace] if enabled else [])


class TestWhetherOthersWorkInTheWorkspace:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("scope", "conversation", "shared"),
        [
            ("project", True, True),
            ("agent", True, True),
            ("channel", False, True),
            ("user", True, False),
            ("run", True, False),
            ("conversation", False, False),
        ],
    )
    async def test_by_its_scope_alone(self, scope: str, conversation: bool, shared: bool):
        service = AgentRunnerService(_db())
        lookup = AsyncMock(return_value=[])
        with patch(
            "app.services.agent_runner.conversation_share_repo.get_shares_for_conversation",
            new=lookup,
        ):
            answer = await service._workspace_shared(
                _ctx(), scope, uuid.uuid4() if conversation else None
            )
        assert answer is shared
        lookup.assert_not_awaited()


class TestTheModelIsToldWhereTheSkillFilesWent:
    """Nothing else tells it. The only place the path ever appeared was inside a
    skill's own body, so every skill written against the old root was the model's
    sole authority for a directory the platform has since moved."""

    @pytest.mark.anyio
    async def test_a_run_that_wrote_skill_files_names_the_directory(self):
        from app.services.skill_workspace import SKILLS_ROOT

        spec = AgentSpec(name="Analyst", capabilities=[{"id": "sandbox", "config": {}}])
        skill = MagicMock(
            id=uuid.uuid4(),
            description="Handle refunds",
            content="Ask.",
            resources=[],
        )
        # `MagicMock(name=...)` names the mock, not the attribute.
        skill.name = "refunds"

        _, built = await TestTheWorkspaceReachesTheAgent._prepare(spec, skills=[skill])

        assert SKILLS_ROOT in built.args[0].instructions

    @pytest.mark.anyio
    async def test_a_run_with_no_skills_is_told_nothing(self):
        """There are no files to point at, and an instruction about a directory
        that is empty is one more thing for the model to act on."""
        from app.services.skill_workspace import SKILLS_ROOT

        spec = AgentSpec(name="Analyst", capabilities=[{"id": "sandbox", "config": {}}])

        _, built = await TestTheWorkspaceReachesTheAgent._prepare(spec)

        assert SKILLS_ROOT not in built.args[0].instructions


class TestWhatTheChannelLetsTheAgentLookUp:
    """The binding decides, and only a channel run gets a directory at all.

    Both halves are here rather than in the capability's own tests, because both
    are wiring: a directory that never reached `resources` and a grant that never
    reached the spec look identical from inside `channel_tools` - it builds
    nothing, and the agent answers without ever mentioning it.
    """

    @staticmethod
    async def _built(*, exposure, directory):
        """Prepare a run and hand back what `build_agent` was given."""
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(_ctx(), agent.id, exposure=exposure, channel_directory=directory)

        # The spec is positional; everything else the factory takes is a keyword.
        return build.call_args.args[0], build.call_args.kwargs

    @pytest.mark.anyio
    async def test_a_channel_run_hands_the_capability_its_channel(self):
        directory = MagicMock()
        spec, built = await self._built(
            exposure=_exposure(surface="mattermost", tools=["get_channel_info"]),
            directory=directory,
        )

        assert built["resources"][CHANNEL_DIRECTORY_RESOURCE] is directory
        assert [binding.id for binding in spec.capabilities] == ["channel_tools"]

    @pytest.mark.anyio
    async def test_a_run_outside_a_channel_carries_no_directory(self):
        """The dashboard, the API, a schedule. A resource nobody set is the
        capability's own signal that there is nothing here to ask about."""
        spec, built = await self._built(exposure=None, directory=None)

        assert CHANNEL_DIRECTORY_RESOURCE not in built["resources"]
        assert spec.capabilities == []

    @pytest.mark.anyio
    async def test_connected_action_grants_reach_the_factory_resource(self):
        with patch(
            "app.services.channel_actions.ChannelActionService.tools",
            new=AsyncMock(return_value=["react_to_chat_message"]),
        ):
            spec, built = await self._built(exposure=None, directory=None)
        assert "channel_actions" in built["resources"]
        assert any(binding.id == "channel_actions" for binding in spec.capabilities)


class TestTheBrowsersStepModel:
    """A fast model for `browse_web`'s steps reaches the capability built, not the run."""

    @staticmethod
    async def _built(
        spec: AgentSpec, *, source_run=None, source_spec=None, traced: str | None = None
    ) -> tuple[dict[str, Any], AsyncMock]:
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=source_run.agent_id if source_run else uuid.uuid4(),
            current_version_id=uuid.uuid4(),
            system_key=None,
            kind="agent",
        )
        step_model = MagicMock(name="fast-model")
        resolve = AsyncMock(
            side_effect=lambda ctx, profile_id=None, decision=False: _resolved_model(
                "m", transport_model=step_model
            )
        )
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service.models, "resolve", new=resolve),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch.object(service, "_parked_spec", AsyncMock(return_value=(agent, source_spec))),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(
                AuthContext(
                    user_id=uuid.uuid4(),
                    organization_id=source_run.organization_id,
                    role=OrgRoleName.OWNER,
                )
                if source_run
                else _ctx(),
                agent.id,
                source_run=source_run,
            )
            if source_spec is not None:
                assert build.call_args.args[0].trace_content == (
                    traced or source_spec.trace_content
                )
        return build.call_args.kwargs["resources"], resolve

    async def _built_call(self, spec: AgentSpec, *, resolve: Any = None) -> tuple[Any, AsyncMock]:
        """The whole `build_agent` call, for a test about an argument beside `resources`."""
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        resolver = AsyncMock(
            side_effect=resolve
            or (lambda ctx, profile_id=None, decision=False: _resolved_model("m"))
        )
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service.models, "resolve", new=resolver),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            await service.prepare(_ctx(), agent.id)
        return build.call_args, resolver

    @pytest.mark.anyio
    async def test_a_named_step_model_is_resolved_and_handed_to_the_browser(self):
        profile = uuid.uuid4()
        spec = AgentSpec(
            name="Researcher",
            capabilities=[
                {
                    "id": "browser_use",
                    "config": {
                        "cdp_url": "http://browser:9222",
                        "step_model_profile_id": str(profile),
                    },
                }
            ],
        )

        resources, resolve = await self._built(spec)

        assert BROWSER_STEP_MODEL_RESOURCE in resources
        assert profile in [call.kwargs.get("profile_id") for call in resolve.await_args_list]

    @pytest.mark.anyio
    async def test_each_reviewers_model_is_resolved_and_kept_out_of_resources(self):
        """Where the vault and the session are, for the reason the step model is; and
        not in `resources`, which every capability reads - it holds a credential (#2106)."""
        profile = uuid.uuid4()
        spec = AgentSpec(
            name="Researcher",
            reviewers=[{"name": "sources", "model_profile_id": str(profile), "instructions": "x"}],
        )

        built, resolve = await self._built_call(spec)

        assert set(built.kwargs["reviewer_models"]) == {profile}
        assert not any("reviewer" in key for key in built.kwargs["resources"])
        assert profile in [call.kwargs.get("profile_id") for call in resolve.await_args_list]

    @pytest.mark.anyio
    async def test_the_tool_call_judges_model_is_resolved_beside_the_run_reviewers(self):
        run_reviewer, judge = uuid.uuid4(), uuid.uuid4()
        spec = AgentSpec(
            name="Researcher",
            reviewers=[
                {"name": "sources", "model_profile_id": str(run_reviewer), "instructions": "x"}
            ],
            tool_call_judge={"name": "injection", "model_profile_id": str(judge)},
        )

        built, _ = await self._built_call(spec)

        assert set(built.kwargs["reviewer_models"]) == {run_reviewer, judge}

    @pytest.mark.anyio
    async def test_the_approval_reviewers_model_is_resolved_beside_the_run_reviewers(self):
        run_reviewer, approval_reviewer = uuid.uuid4(), uuid.uuid4()
        spec = AgentSpec(
            name="Researcher",
            reviewers=[
                {"name": "sources", "model_profile_id": str(run_reviewer), "instructions": "x"}
            ],
            approval_reviewer={"name": "low-risk", "model_profile_id": str(approval_reviewer)},
        )

        built, _ = await self._built_call(spec)

        assert set(built.kwargs["reviewer_models"]) == {run_reviewer, approval_reviewer}

    @pytest.mark.anyio
    async def test_a_reviewer_whose_model_no_longer_resolves_is_left_out(self):
        """An optional reviewer must not take a healthy agent offline."""
        gone = uuid.uuid4()
        spec = AgentSpec(
            name="Researcher",
            reviewers=[
                {"name": "sources", "model_profile_id": str(gone), "instructions": "x"},
                {"name": "draft"},
            ],
        )

        def resolve(ctx, profile_id=None, decision=False):
            if profile_id == gone:
                raise NotFoundError(message="Model profile not found")
            return _resolved_model("m")

        built, _ = await self._built_call(spec, resolve=resolve)

        assert built.kwargs["reviewer_models"] == {}

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "capabilities",
        [
            [],
            [{"id": "browser_use", "config": {"cdp_url": "http://browser:9222"}}],
            [
                {
                    "id": "browser_use",
                    "enabled": False,
                    "config": {
                        "cdp_url": "http://browser:9222",
                        "step_model_profile_id": str(uuid.uuid4()),
                    },
                }
            ],
        ],
    )
    async def test_without_one_the_browser_uses_the_runs_model(self, capabilities):
        resources, _ = await self._built(AgentSpec(name="Researcher", capabilities=capabilities))

        assert BROWSER_STEP_MODEL_RESOURCE not in resources

    @pytest.mark.anyio
    async def test_a_follow_up_profile_is_not_resolved_on_the_main_turn(self):
        profile = uuid.uuid4()
        resources, resolve = await self._built(
            AgentSpec(
                name="Helper",
                capabilities=[{"id": "follow_ups", "config": {"model_profile_id": str(profile)}}],
            )
        )
        assert "follow_ups_model" not in resources
        assert all(call.kwargs.get("profile_id") != profile for call in resolve.await_args_list)

    @pytest.mark.anyio
    async def test_an_auxiliary_run_uses_the_frozen_trace_policy(self):
        old = AgentSpec(name="Helper", observability={"content": "none"})
        current = AgentSpec(name="Helper", observability={"content": "full"})
        ctx = _ctx()
        source = MagicMock(
            agent_id=uuid.uuid4(),
            organization_id=ctx.organization_id,
            agent_version_id=uuid.uuid4(),
            test_spec=None,
            was_in_room=False,
            source_room_ids=None,
        )
        await self._built(current, source_run=source, source_spec=old)

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        "origin",
        [
            {"was_in_room": True, "source_room_ids": None},
            {"was_in_room": False, "source_room_ids": [None]},
        ],
    )
    async def test_an_auxiliary_run_over_a_rooms_answer_traces_none_of_it(self, origin):
        spec = AgentSpec(name="Helper", observability={"content": "full"})
        source = MagicMock(
            agent_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            agent_version_id=uuid.uuid4(),
            test_spec=None,
            **origin,
        )
        await self._built(spec, source_run=source, source_spec=spec, traced="none")

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_an_auxiliary_source_cannot_point_to_another_agent_or_tenant(self):
        service = AgentRunnerService(_db())
        ctx = _ctx()
        agent_id = uuid.uuid4()
        for organization, agent in [(uuid.uuid4(), agent_id), (ctx.organization_id, uuid.uuid4())]:
            source = MagicMock(organization_id=organization, agent_id=agent)
            with pytest.raises(BadRequestError, match="source run"):
                await service.prepare(ctx, agent_id, source_run=source)


class TestTheDownRatedMarker:
    """The set run history draws its 👎 from.

    The service adds only its tenant bound - the caller's organization - over
    the repository query, so a wrong argument here is a marker that reaches past
    the organization the reader belongs to. The query itself is proven against a
    real database in `tests/integration/test_run_history_filters.py`.
    """

    @pytest.mark.anyio
    async def test_it_asks_the_repository_within_the_callers_organization(self):
        ctx = _ctx()
        run_ids = [uuid.uuid4(), uuid.uuid4()]
        marked = {run_ids[0]}
        repo = AsyncMock(return_value=marked)
        with patch("app.services.agent_runner.agent_run_repo.down_rated_run_ids", repo):
            result = await AgentRunnerService(_db()).down_rated_run_ids(ctx, run_ids)

        assert result == marked
        assert repo.await_args.kwargs["organization_id"] == ctx.organization_id
        assert repo.await_args.kwargs["run_ids"] == run_ids


class TestTranscriptRatings:
    """The per-turn rating detail the run-detail feedback panel reads.

    The service batches three lookups and assembles one entry per message; the
    queries themselves are proven against a real database in the integration
    suite. What matters here is the assembly - that every id gets an entry, that
    the caller's own thumb is asked for only when a person is behind the request,
    and that a turn nobody rated maps to three empty answers rather than being
    left out of the map.
    """

    @staticmethod
    def _patches(user_ratings, counts, comments, reactions=None):
        return (
            patch(
                "app.services.agent_runner.reactions_by_message",
                reactions or AsyncMock(return_value={}),
            ),
            patch(
                "app.services.agent_runner.message_rating_repo.get_user_ratings_for_messages",
                user_ratings,
            ),
            patch(
                "app.services.agent_runner.message_rating_repo.get_rating_counts_for_messages",
                counts,
            ),
            patch(
                "app.services.agent_runner.message_rating_repo.get_down_rating_comments_for_messages",
                comments,
            ),
        )

    @pytest.mark.anyio
    async def test_it_gives_every_message_an_entry_rated_or_not(self):
        ctx = _ctx()
        rated, unrated = uuid.uuid4(), uuid.uuid4()
        user_ratings = AsyncMock(return_value={rated: -1})
        counts = AsyncMock(return_value={rated: {"likes": 0, "dislikes": 2}})
        comments = AsyncMock(return_value={rated: "it invented a policy"})
        group = ReactionGroup(emoji="🎉", count=1, mine=True, people=["Ada"])
        reactions = AsyncMock(return_value={rated: [group]})
        p0, p1, p2, p3 = self._patches(user_ratings, counts, comments, reactions)
        with p0, p1, p2, p3:
            result = await AgentRunnerService(_db()).transcript_ratings(ctx, [rated, unrated])

        assert result[rated] == {
            "user_rating": -1,
            "rating_count": {"likes": 0, "dislikes": 2},
            "rating_comment": "it invented a policy",
            "reactions": [group],
        }
        assert result[unrated] == {
            "user_rating": None,
            "rating_count": None,
            "rating_comment": None,
            "reactions": [],
        }
        assert user_ratings.await_args.kwargs["user_id"] == ctx.user_id
        # Reactions are marked as the reader's own the way the chat marks them.
        assert reactions.await_args.args[2] == ctx.user_id
        assert reactions.await_args.kwargs == {"names_others": True}

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_reader_who_may_not_see_members_gets_no_names_of_reactors(self):
        ctx = AuthContext(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role=CUSTOM_ROLE,
            role_perms=((Perm.RUNS_VIEW, Scope.ALL),),
        )
        message_id = uuid.uuid4()
        rows = [
            ReactionRow(message_id, user_id, emoji, name, datetime.now(UTC))
            for user_id, emoji, name in [
                (uuid.uuid4(), "👍", "Nora Lind"),
                (ctx.user_id, "👍", "Olive Owner"),
                (uuid.uuid4(), "🎉", "Nora Lind"),
            ]
        ]
        nothing = AsyncMock(return_value={})
        _, *ratings = self._patches(nothing, nothing, nothing)
        with (
            ratings[0],
            ratings[1],
            ratings[2],
            patch(
                "app.services.reaction_groups.reaction_repo.rows_for", AsyncMock(return_value=rows)
            ),
        ):
            result = await AgentRunnerService(_db()).transcript_ratings(ctx, [message_id])

        assert result[message_id]["reactions"] == [
            ReactionGroup(emoji="👍", count=2, mine=True, people=["Olive Owner"]),
            ReactionGroup(emoji="🎉", count=1, mine=False, people=[]),
        ]

    @pytest.mark.anyio
    async def test_an_empty_page_asks_the_database_nothing(self):
        # A page with no turns must not fan out to three empty-`IN` queries.
        user_ratings, counts, comments = AsyncMock(), AsyncMock(), AsyncMock()
        p0, p1, p2, p3 = self._patches(user_ratings, counts, comments)
        with p0, p1, p2, p3:
            result = await AgentRunnerService(_db()).transcript_ratings(_ctx(), [])

        assert result == {}
        user_ratings.assert_not_awaited()
        counts.assert_not_awaited()
        comments.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_caller_with_no_user_is_not_asked_for_its_own_thumb(self):
        # A service-to-service key reads the transcript but has no thumb of its
        # own, so that lookup is skipped rather than asked with a null user id.
        ctx = AuthContext.anonymous(uuid.uuid4())
        message_id = uuid.uuid4()
        user_ratings = AsyncMock()
        counts = AsyncMock(return_value={message_id: {"likes": 1, "dislikes": 0}})
        comments = AsyncMock(return_value={})
        p0, p1, p2, p3 = self._patches(user_ratings, counts, comments)
        with p0, p1, p2, p3:
            result = await AgentRunnerService(_db()).transcript_ratings(ctx, [message_id])

        assert result[message_id]["user_rating"] is None
        assert result[message_id]["rating_count"] == {"likes": 1, "dislikes": 0}
        user_ratings.assert_not_awaited()


class TestACommitThatCannotLandRunner:
    """The terminal commit must not replace the exception that ended the run (#235)."""

    @pytest.mark.anyio
    async def test_a_failing_commit_does_not_mask_the_cancellation(self):
        """A stop cancels the run; a commit that then cannot land must not turn
        that into a failed run by replacing the `CancelledError`."""
        db = _db()
        # Two commits reach the session now: the opening one before the model
        # call (#12) and the terminal one. Only the terminal write is under
        # test, so the first is allowed to land.
        db.commit = AsyncMock(side_effect=[None, RuntimeError("could not serialize access")])
        service = AgentRunnerService(db)
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(side_effect=asyncio.CancelledError)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            pytest.raises(asyncio.CancelledError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        assert db.commit.await_count == 2

    @pytest.mark.anyio
    async def test_a_failing_commit_on_a_clean_run_still_surfaces(self):
        """When nothing else ended the run, a commit that cannot land is the one
        thing wrong and does surface."""
        db = _db()
        # Two commits reach the session now: the opening one before the model
        # call (#12) and the terminal one. Only the terminal write is under
        # test, so the first is allowed to land.
        db.commit = AsyncMock(side_effect=[None, RuntimeError("could not commit")])
        service = AgentRunnerService(db)
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="the answer"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            pytest.raises(RuntimeError, match="could not commit"),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

    @pytest.mark.anyio
    async def test_a_failing_finish_does_not_mask_the_cancellation(self):
        """The masking window is the whole terminal write, not only the commit:
        `finish` and `transcript.record` hit the same connection first and must
        not replace the `CancelledError` either (#235)."""
        db = _db()
        service = AgentRunnerService(db)
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(side_effect=asyncio.CancelledError)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch.object(service, "finish", new=AsyncMock(side_effect=RuntimeError("dropped"))),
            pytest.raises(asyncio.CancelledError),
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hello")

        # Only the opening commit; the terminal one is never reached.
        db.commit.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_commit_failure_surfaces_even_inside_a_callers_except(self):
        """#235 review: `sys.exc_info()` would report a *caller's* handled
        exception and wrongly swallow a real commit failure on a run that itself
        completed. The run's own terminal state is tracked instead, so the
        failure surfaces."""
        db = _db()
        # Two commits reach the session now: the opening one before the model
        # call (#12) and the terminal one. Only the terminal write is under
        # test, so the first is allowed to land.
        db.commit = AsyncMock(side_effect=[None, RuntimeError("could not commit")])
        service = AgentRunnerService(db)
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="ok"))

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            try:
                raise ValueError("boom")  # noqa: TRY301 - a caller already mid-except
            except ValueError:
                with pytest.raises(RuntimeError, match="could not commit"):
                    await service.execute(_ctx(), uuid.uuid4(), "hello")


class TestTellingTheAgentWhichAccountIsWhich:
    """A service reached through several accounts names each one beside its
    prefix, because `outlook_info_send` alone does not say which mailbox it
    writes from (#2125)."""

    def test_each_account_is_named_beside_its_prefix_in_notes_of_their_own(self):
        """The labels are members' writing: the instructions say how to choose, not what."""
        spec, (notes,) = _with_account_notes(
            AgentSpec(name="Support", instructions="x"),
            [
                AccountNote("outlook", "outlook", "Company", "organization"),
                AccountNote("outlook", "outlook_info", "info@", "personal"),
            ],
        )

        assert spec.instructions == f"x\n\n{ACCOUNT_NOTES_RULE}"
        assert notes.source == "account_labels" and notes.authority == "none"
        assert notes.text.startswith("outlook is reached through 2 accounts")
        assert "`outlook_` act as the organization's account 'Company'" in notes.text
        assert "`outlook_info_` act as this person's own account 'info@'" in notes.text
        assert "Company" not in spec.instructions and "info@" not in spec.instructions

    def test_one_paragraph_per_service(self):
        _, (notes,) = _with_account_notes(
            AgentSpec(name="Support", instructions="x"),
            [
                AccountNote("outlook", "outlook", "a", "personal"),
                AccountNote("outlook", "outlook_b", "b", "personal"),
                AccountNote("notion", "notion", "c", "personal"),
                AccountNote("notion", "notion_d", "d", "personal"),
            ],
        )

        assert notes.text.count("is reached through") == 2

    def test_nothing_to_tell_apart_leaves_the_spec_alone(self):
        spec = AgentSpec(name="Support", instructions="x")

        assert _with_account_notes(spec, []) == (spec, [])


class TestTellingTheAgentWhatItCannotReach:
    """A personal binding nobody can speak through is a sentence, not a silence.

    A skipped server is invisible to the model: it answers as though the agent
    never had Notion, and the person asking concludes the agent is broken. The
    briefing appended for each gap is what turns that into something they can
    act on - and it has to name the right remedy, because "connect your account"
    is wrong advice to somebody whose chat account is simply not linked.
    """

    _SERVERS = "https://console.test/mcp-servers"
    _CONNECT = "https://console.test/mcp-servers?connect=notion"

    @pytest.fixture(autouse=True)
    def _console_origin(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.agent_runner.settings.FRONTEND_URL", "https://console.test"
        )

    @staticmethod
    def _briefed(
        gap: str, surface: RunSurface = RunSurface.WEB, *, sender_present: bool = False
    ) -> str:
        spec = _with_personal_service_gaps(
            AgentSpec(name="Support", instructions="Be brief."),
            [UnavailablePersonalService("notion", gap)],  # type: ignore[arg-type]  # each literal is exercised below
            surface,
            sender_present=sender_present,
        )
        return spec.instructions

    def test_the_platform_with_nobody_to_act_as_is_said_to_be_out_of_reach(self):
        spec = _with_personal_service_gaps(
            AgentSpec(name="Support", instructions="Be brief."),
            [UnavailablePlatformServer()],
            RunSurface.EMBED,
        )
        assert "agenticos_*) are not available this turn" in spec.instructions
        assert "rather than guessing" in spec.instructions

    def test_nothing_missing_leaves_the_instructions_alone(self):
        spec = AgentSpec(name="Support", instructions="Be brief.")

        assert _with_personal_service_gaps(spec, [], RunSurface.WEB) is spec

    def test_the_published_instructions_come_first_and_are_kept(self):
        assert self._briefed("not_connected").startswith("Be brief.\n\n")

    def test_a_console_reader_is_named_the_page_rather_than_quoted_a_url(self):
        """The console reader is already in the app, so the runner names the page
        in words - a quoted `{FRONTEND_URL}/mcp-servers` 404s under a locale
        prefix and the chat card navigates there itself anyway (#1444)."""
        text = self._briefed("not_connected")

        assert "has not connected their own Notion" in text
        assert "the MCP servers page" in text
        assert self._SERVERS not in text

    def test_an_expired_grant_is_sent_to_authorize_again(self):
        """Re-authorizing is done on the connection they have; the connect link
        would mint a second one beside it, so the connect flow is never offered."""
        text = self._briefed("unauthorized")

        assert "no longer authorizes" in text
        assert "the MCP servers page" in text
        assert self._SERVERS not in text

    @pytest.mark.parametrize(
        "surface", [RunSurface.SLACK, RunSurface.TELEGRAM, RunSurface.MATTERMOST, RunSurface.TEAMS]
    )
    def test_a_channel_reader_gets_the_absolute_link_since_they_are_not_in_the_app(self, surface):
        """A Slack reader has no session to navigate from, so the absolute link is
        built beside the other channel URLs. A service nobody has connected takes
        the connect flow; an account already held takes the bare page, because
        `?connect=` would mint a second one."""
        assert self._CONNECT in self._briefed("not_connected", surface)

        text = self._briefed("unauthorized", surface)
        assert self._SERVERS in text
        assert self._CONNECT not in text

    @pytest.mark.parametrize(
        "surface", [RunSurface.SLACK, RunSurface.TELEGRAM, RunSurface.MATTERMOST, RunSurface.TEAMS]
    )
    def test_an_unlinked_chat_account_is_told_to_link_before_connecting(self, surface):
        """Connecting a Notion needs an account here to hold it; the link comes
        first, and a briefing pointing at the connect page would send them to a
        sign-in wall."""
        text = self._briefed("nobody_to_speak_as", surface)

        assert "`link` (without a slash)" in text
        assert self._CONNECT not in text

    @pytest.mark.parametrize("surface", [RunSurface.API, RunSurface.EMBED, RunSurface.SCHEDULE])
    def test_a_surface_with_nobody_signed_in_is_named_as_such(self, surface):
        text = self._briefed("nobody_to_speak_as", surface)

        assert "nobody is signed in on this surface" in text
        assert "/link" not in text

    @pytest.mark.parametrize("surface", [RunSurface.API, RunSurface.EMBED, RunSurface.SCHEDULE])
    def test_a_signed_in_caller_is_told_the_run_will_not_act_as_them(self, surface):
        """A run through `POST /agents/{id}/run` carries the caller's own token, so
        `ctx.user_id` is that person even though the personal binding stays out of
        reach - "nobody is signed in" was false, and the model repeated it (#1445)."""
        text = self._briefed("nobody_to_speak_as", surface, sender_present=True)

        assert "does not act as their account" in text
        assert "nobody is signed in" not in text
        assert "/link" not in text

    def test_the_service_is_named_as_the_catalog_names_it(self):
        """`notion` is a key; the person reads "Notion"."""
        assert "Notion is bound to the account" in self._briefed("not_connected")

    def test_a_key_the_catalog_no_longer_holds_is_named_as_itself(self):
        spec = _with_personal_service_gaps(
            AgentSpec(name="Support", instructions="x"),
            [UnavailablePersonalService("gone-server", "not_connected")],
            RunSurface.WEB,
        )

        assert "gone-server is bound to the account" in spec.instructions

    def test_each_gap_gets_its_own_paragraph(self):
        spec = _with_personal_service_gaps(
            AgentSpec(name="Support", instructions="x"),
            [
                UnavailablePersonalService("notion", "not_connected"),
                UnavailablePersonalService("linear", "unauthorized"),
            ],
            RunSurface.WEB,
        )

        assert spec.instructions.count("is bound to the account") == 2

    def test_a_prefix_collision_tells_the_model_the_server_is_not_available(self):
        """The dropped server used to vanish with a log line; now it briefs the
        model so the answer says it is missing rather than pretending it never
        existed (#1442). The winner it names is one the resolution already saw
        answer its probe, so "only GitHub is attached" is a fact, not a hope. It
        is not a personal gap - the author renames a connection - so it names no
        link."""
        (notice,) = _turn_notices(
            [
                UnavailablePrefixCollision(
                    server="github",
                    prefix="github",
                    kept="GitHub",
                    server_binding="the connection 'github'",
                    kept_binding="the connection 'GitHub'",
                )
            ],
            RunSurface.WEB,
        )

        assert "github server (the connection 'github') is not available this turn" in (notice)
        assert "only GitHub is attached" in notice
        assert "is bound to the account" not in notice

    def test_a_server_that_did_not_answer_is_named_as_unreachable_not_empty(self):
        """Told nothing, the model reads a missing server as an empty answer and
        reports "no data"; told the server did not answer, it says so and that a
        retry may work. Not a personal gap - nobody connects an account to fix
        it - so it names no link."""
        (notice,) = _turn_notices(
            [UnavailableUnreachableServer(server="semrush", binding="the connection 'semrush'")],
            RunSurface.WEB,
        )

        assert "semrush server (the connection 'semrush') is not available this turn" in (notice)
        assert "none of its semrush_* tools are attached" in notice
        # A probe also fails on a refused token or a protocol error, not only a
        # timeout: a retry may work, and a failure that persists is the connection.
        assert "did not answer, or refused the connection" in notice
        assert "trying again may work" in notice
        assert "if it keeps failing the connection needs checking" in notice
        assert "is bound to the account" not in notice

    def test_a_dead_server_whose_prefix_another_holds_names_whose_tools_those_are(self):
        """Its prefix's tools are attached from another account, so "none of its
        tools" would be false - and saying nothing lets the live account's
        results pass for the dead one's."""
        (notice,) = _turn_notices(
            [
                UnavailableUnreachableServer(
                    server="github",
                    binding="the connection 'github'",
                    held_by="the connection 'GitHub'",
                )
            ],
            RunSurface.WEB,
        )

        assert "github server (the connection 'github') is not available" in notice
        assert "none of its github_* tools" not in notice
        assert (
            "the github_* tools that are attached belong to the connection 'GitHub', and "
            "what they return comes from that account, not this one"
        ) in notice

    def test_same_named_bindings_are_told_apart_by_binding_not_by_name(self):
        """An organization `notion` and each person's own `notion` collide under
        one name. Briefed by name, the model would read that `notion` is both
        attached and unavailable and refuse the tools it holds; briefed by
        binding, it knows whose tools it has (#1442 review)."""
        (notice,) = _turn_notices(
            [
                UnavailablePrefixCollision(
                    server="notion",
                    prefix="notion",
                    kept="notion",
                    server_binding="each person's own notion",
                    kept_binding="the connection 'notion'",
                )
            ],
            RunSurface.WEB,
        )

        assert "both called notion" in notice
        assert "only the connection 'notion' is attached" in notice
        assert "The notion tools you have are that one's" in notice
        assert "notion server is not available" not in notice

    def test_only_a_gap_that_can_pass_by_the_next_turn_is_kept_out_of_the_instructions(self):
        """The prompt cache and the model's thinking hang on the system prompt, so a
        missed probe must leave it as it was; an account somebody has to connect
        reads the same every turn until they do."""
        spec = AgentSpec(name="Support", instructions="x")
        passing = [
            UnavailableUnreachableServer(server="semrush", binding="the connection 'semrush'"),
            UnavailablePrefixCollision(
                server="github",
                prefix="github",
                kept="GitHub",
                server_binding="a",
                kept_binding="b",
            ),
        ]
        lasting = [
            UnavailablePlatformServer(),
            UnavailablePersonalService("notion", "not_connected"),
        ]

        assert _with_personal_service_gaps(spec, passing, RunSurface.WEB) is spec
        assert _with_personal_service_gaps(
            spec, [*passing, *lasting], RunSurface.WEB
        ) == _with_personal_service_gaps(spec, lasting, RunSurface.WEB)
        assert len(_turn_notices([*passing, *lasting], RunSurface.WEB)) == 2


class TestWhichGapsAreAskedForOnUse:
    """`_connect_on_use`: a gap the person talking could put right, on a surface
    that can wait for them, is offered as `connect_account`; the rest are briefed."""

    _NOTION = PersonalMcpServerRef(account="personal", catalog_key="notion")

    def test_a_surface_that_cannot_wait_briefs_every_gap(self):
        gaps = [UnavailablePersonalService("notion", "not_connected")]

        on_use, briefed = _connect_on_use(
            gaps, refs=[self._NOTION], user_id=uuid.uuid4(), request_connection=None, taken_names={}
        )

        assert on_use is None
        assert briefed == gaps

    def test_nobody_to_speak_as_is_briefed_even_where_the_surface_could_wait(self):
        gaps = [UnavailablePersonalService("notion", "nobody_to_speak_as")]

        on_use, briefed = _connect_on_use(
            gaps, refs=[self._NOTION], user_id=None, request_connection=AsyncMock(), taken_names={}
        )

        assert on_use is None
        assert briefed == gaps

    def test_a_run_with_no_gaps_to_offer_adds_no_tool(self):
        on_use, briefed = _connect_on_use(
            [],
            refs=[self._NOTION],
            user_id=uuid.uuid4(),
            request_connection=AsyncMock(),
            taken_names={},
        )

        assert on_use is None
        assert briefed == []

    @pytest.mark.anyio
    async def test_the_service_is_read_again_as_the_person_talking(self):
        """And kept off the run's other tools' names, as the servers attached at the
        start of the run are (#2890)."""
        person, organization = uuid.uuid4(), uuid.uuid4()
        taken = {"web_search": "the web_research capability"}
        with patch(
            "app.services.agent_runner.connect_personal_toolset",
            new=AsyncMock(return_value="unreachable"),
        ) as reread:
            on_use, _briefed = _connect_on_use(
                [UnavailablePersonalService("notion", "unauthorized")],
                refs=[self._NOTION],
                user_id=person,
                organization_id=organization,
                request_connection=AsyncMock(),
                taken_names=taken,
            )
            assert on_use is not None
            assert await on_use.services[0].resolve() == "unreachable"

        reread.assert_awaited_once_with(
            self._NOTION, user_id=person, organization_id=organization, taken_names=taken
        )


class TestWhatAPreparedRunSaysThePersonCannotReach:
    """The same gaps the model is briefed with, carried to the surface so a chat
    can draw the button that connects the account beside the agent's sentence."""

    @pytest.mark.anyio
    async def test_the_gaps_are_named_with_the_link_that_fixes_each(self):
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Support")

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(
                    return_value=ResolvedMcpToolsets(
                        [],
                        [
                            UnavailablePersonalService("notion", "not_connected"),
                            UnavailablePersonalService("linear", "unauthorized"),
                        ],
                    )
                ),
            ),
            patch("app.services.agent_runner.build_agent"),
        ):
            prepared = await service.prepare(ctx, agent.id, acts_for_sender=True)

        assert prepared.personal_service_gaps == [
            PersonalServiceGap(catalog_key="notion", name="Notion", gap="not_connected"),
            PersonalServiceGap(catalog_key="linear", name="Linear", gap="unauthorized"),
        ]

    @pytest.mark.anyio
    async def test_a_surface_that_can_wait_is_asked_on_use_instead(self):
        """Given a way to hold the run while somebody connects, the services they
        could connect become `connect_account` - not a card before the answer,
        nor a sentence telling the model they are missing. A collision is still
        the author's to fix, so it is still briefed."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(
            name="Support",
            mcp_servers=[
                PersonalMcpServerRef(account="personal", catalog_key="notion"),
                PersonalMcpServerRef(account="personal", catalog_key="linear"),
            ],
        )
        collision = UnavailablePrefixCollision(
            server="gh", prefix="gh", kept="gh", server_binding="a", kept_binding="b"
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(
                    return_value=ResolvedMcpToolsets(
                        [],
                        [
                            UnavailablePersonalService("notion", "not_connected"),
                            UnavailablePersonalService("linear", "unauthorized"),
                            collision,
                        ],
                    )
                ),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            prepared = await service.prepare(
                ctx, agent.id, acts_for_sender=True, request_connection=AsyncMock()
            )

        assert prepared.personal_service_gaps == []
        (on_use,) = build.call_args.kwargs["extra_capabilities"]
        assert isinstance(on_use, ConnectOnUse)
        assert [pending.request for pending in on_use.services] == [
            ConnectionRequest(catalog_key="notion", name="Notion", gap="not_connected"),
            ConnectionRequest(catalog_key="linear", name="Linear", gap="unauthorized"),
        ]
        briefed = build.call_args.args[0].instructions
        assert "has not connected their own Notion" not in briefed
        (notice,) = build.call_args.kwargs["resources"][TURN_NOTICES_RESOURCE]
        assert "both called gh" in notice

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("workspace_kind", "can_ask"),
        [
            ("local", True),
            ("local", False),
            ("local-sandbox-coding", True),
            ("local-personal-coding", True),
            ("local-computer-coding", True),
            ("local-disabled-coding", True),
            ("coding-none", True),
            ("coding-cloud", True),
            ("coding-disabled", True),
        ],
    )
    async def test_a_computer_workspace_with_none_chosen_is_asked_for_on_use(
        self, workspace_kind, can_ask
    ):
        """A chat that can wait runs without the computer and offers
        `request_computer_access`; a surface that cannot is refused as before."""
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        bindings = [CapabilityBindingSpec(id="web_research")]
        if workspace_kind.startswith("local"):
            bindings.insert(0, CapabilityBindingSpec(id="sandbox", config={"backend": "local"}))
            if workspace_kind != "local":
                runs_on = {
                    "local-sandbox-coding": "sandbox",
                    "local-personal-coding": "personal_sandbox",
                    "local-computer-coding": "this_computer",
                    "local-disabled-coding": "unused-invalid-value",
                }[workspace_kind]
                bindings.insert(
                    0,
                    CapabilityBindingSpec(
                        id="coding_agent",
                        enabled=workspace_kind != "local-disabled-coding",
                        config={"runs_on": runs_on},
                    ),
                )
        else:
            bindings.insert(
                0,
                CapabilityBindingSpec(
                    id="coding_agent", config={"runs_on": "this_computer", "harness": "codex"}
                ),
            )
            if workspace_kind == "coding-cloud":
                bindings.insert(
                    0, CapabilityBindingSpec(id="sandbox", config={"backend": "service"})
                )
        if workspace_kind == "coding-disabled":
            bindings[0] = bindings[0].model_copy(update={"enabled": False})
        spec = AgentSpec(name="Mine", capabilities=bindings)

        with (
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None))
            if not workspace_kind.startswith("local")
            else nullcontext(),
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            if not can_ask:
                with pytest.raises(BadRequestError, match="uses your computer"):
                    await service.prepare(ctx, agent.id)
                return
            await service.prepare(ctx, agent.id, request_computer_access=AsyncMock())

        if workspace_kind == "coding-disabled":
            assert not build.call_args.kwargs["extra_capabilities"]
            return
        (asking,) = build.call_args.kwargs["extra_capabilities"]
        assert isinstance(asking, RequestComputerOnUse)
        built_spec = build.call_args.args[0]
        expected = ["web_research"]
        if workspace_kind == "coding-cloud":
            expected.insert(0, "sandbox")
        elif workspace_kind in {"local-personal-coding", "local-disabled-coding"}:
            expected.insert(0, "coding_agent")
        assert [binding.id for binding in built_spec.capabilities] == expected

    @pytest.mark.anyio
    async def test_a_run_whose_bindings_all_resolved_reports_nothing(self):
        ctx = _ctx()
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, AgentSpec(name="Support"), uuid.uuid4())),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner.build_agent"),
        ):
            prepared = await service.prepare(ctx, agent.id)

        assert prepared.personal_service_gaps == []


class TestAnIsolatedRun:
    """An eval's run: the runner threads the isolation and writes what it held."""

    @pytest.mark.anyio
    async def test_the_isolation_reaches_the_agent_and_the_prepared_run(self):
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        isolation = RunIsolation()

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, AgentSpec(name="Support"), uuid.uuid4())),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            prepared = await service.prepare(_ctx(), agent.id, isolation=isolation)

        assert build.call_args.kwargs["isolation"] is isolation
        assert build.call_args.kwargs["test_bindings"] == frozenset()
        assert prepared.isolation is isolation

    @pytest.mark.anyio
    async def test_execute_runs_isolated_when_asked(self):
        service = AgentRunnerService(_db())
        isolation = RunIsolation()

        prepare = AsyncMock(side_effect=RuntimeError("stop"))
        with patch.object(service, "prepare", new=prepare), pytest.raises(RuntimeError):
            await service.execute(_ctx(), uuid.uuid4(), "hi", isolation=isolation)

        assert prepare.await_args.kwargs["isolation"] is isolation

    @pytest.mark.anyio
    async def test_finishing_writes_the_held_calls_once(self):
        """A run finished twice must not write its calls twice."""
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.isolation = RunIsolation(
            intercepted=[
                InterceptedCall(
                    agent_id=None,
                    tool_call_id="call-1",
                    tool_name="crm_create",
                    tool_id="tool:crm_create",
                    args={"name": "Ada"},
                    outcome=InterceptionOutcome.BLOCKED,
                    reason=InterceptionReason.WRITES,
                )
            ]
        )
        written = AsyncMock()

        with (
            patch("app.services.agent_runner.intercepted_tool_call_repo.add_many", new=written),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)
            await service.finish(prepared, status=RunStatus.COMPLETED)

        written.assert_awaited_once()
        (row,) = written.await_args.kwargs["calls"]
        assert (row.tool_call_id, row.tool_name, row.args, row.outcome, row.reason) == (
            "call-1",
            "crm_create",
            {"name": "Ada"},
            "blocked",
            "writes",
        )
        assert written.await_args.kwargs["run_id"] == prepared.run.id


def _row(
    name: str,
    args: dict[str, Any],
    result: str | None,
    *,
    call_id: str,
    at: datetime,
    turn: MagicMock,
    script_calls: dict[str, Any] | None = None,
) -> tuple[MagicMock, MagicMock]:
    return (
        MagicMock(
            tool_name=name,
            args=args,
            result=result,
            tool_call_id=call_id,
            started_at=at,
            script_calls=script_calls,
        ),
        turn,
    )


class TestARecordingOfAPastRun:
    """Answered from the run's `tool_calls` rows; the manifest only checks they are whole."""

    START = datetime(2026, 10, 1, tzinfo=UTC)

    @staticmethod
    def _manifest(*calls: str, truncated: bool = False) -> SimpleNamespace:
        # A trimmed manifest has lost its messages but never its request waterfall.
        return SimpleNamespace(
            truncated=truncated,
            payload={"messages": [], "requests": [{"tool_calls": list(calls)}, {"tool_calls": []}]},
        )

    async def _recording(
        self,
        rows: list[tuple[MagicMock, MagicMock]],
        manifest: SimpleNamespace | None,
        *,
        spec: AgentSpec | None = None,
    ) -> ToolRecording:
        service = AgentRunnerService(_db())
        run = MagicMock(id=uuid.uuid4(), agent_version_id=None if spec is None else uuid.uuid4())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.get_run", new=AsyncMock(return_value=run)
            ),
            patch(
                "app.services.agent_runner.run_manifest_repo.get_by_run",
                new=AsyncMock(return_value=manifest),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.list_tool_calls_for_run",
                new=AsyncMock(return_value=rows),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(
                    return_value=None if spec is None else SimpleNamespace(spec=spec.model_dump())
                ),
            ),
        ):
            return await service.tool_recording(_ctx(), uuid.uuid4())

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_run_with_no_manifest_cannot_be_replayed(self):
        """Without it nothing says whether the rows are the whole run."""
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        rows = [_row("crm_find", {}, "x", call_id="a", at=self.START, turn=turn)]

        with pytest.raises(BadRequestError, match="no complete record"):
            await self._recording(rows, None)

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_call_the_manifest_names_with_no_row_refuses_the_whole_recording(self):
        """Never a partial replay: the missing call would read as the agent's divergence."""
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        rows = [_row("crm_find", {}, "x", call_id="a", at=self.START, turn=turn)]

        with pytest.raises(BadRequestError, match="no complete record"):
            await self._recording(rows, self._manifest("crm_find", "crm_create"))

    @pytest.mark.anyio
    async def test_a_trimmed_manifest_still_vouches_for_complete_rows(self):
        """`fit()` drops messages first and keeps the waterfall, and the rows are the source."""
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        rows = [_row("crm_find", {"name": "Ada"}, "Ada", call_id="a", at=self.START, turn=turn)]

        recording = await self._recording(rows, self._manifest("crm_find", truncated=True))

        assert recording.answer("tool:crm_find", {"name": "Ada"}) == RecordedCall(
            "tool:crm_find", '{"name":"Ada"}', "Ada"
        )

    @pytest.mark.anyio
    async def test_calls_are_answered_in_the_order_the_repository_gives_them(self):
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        rows = [
            _row("now", {}, "first", call_id="b", at=self.START, turn=turn),
            _row("now", {}, "second", call_id="a", at=self.START, turn=turn),
        ]

        recording = await self._recording(rows, self._manifest("now", "now"))

        assert [recording.answer("tool:now", {}) for _ in range(2)] == [
            RecordedCall("tool:now", "{}", "first"),
            RecordedCall("tool:now", "{}", "second"),
        ]

    @pytest.mark.anyio
    async def test_a_renamed_tool_resolves_through_the_version_that_answered(self):
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        spec = AgentSpec(
            name="Notes",
            capabilities=[
                {"id": "memory_files", "tool_overrides": {"read_memory": {"name": "look_up_note"}}}
            ],
        )
        rows = [
            _row("look_up_note", {"name": "a"}, "A", call_id="a", at=self.START, turn=turn),
            _row("look_up_note", {"name": "b"}, None, call_id="b", at=self.START, turn=turn),
        ]

        recording = await self._recording(
            rows, self._manifest("look_up_note", "look_up_note"), spec=spec
        )

        assert recording.answer("capability:memory_files.read_memory", {"name": "a"}) is not None
        # A call that never returned has nothing to answer with.
        assert recording.answer("capability:memory_files.read_memory", {"name": "b"}) is None

    @staticmethod
    def _script(*, omitted: int = 0) -> dict[str, Any]:
        return {
            "calls": [
                {
                    "tool_call_id": "s__1",
                    "tool_name": "look_up_note",
                    "args": {"name": "a"},
                    "result": "A",
                    "outcome": "success",
                }
            ],
            "omitted": omitted,
        }

    @pytest.mark.anyio
    async def test_a_script_is_offered_as_the_calls_it_made_and_never_whole(self):
        """The replay runs the script again, so each call it makes is answered here and
        lands in its trajectory; answering the script whole would hide them."""
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        rows = [
            _row(
                "run_code",
                {"code": "await look_up_note(name='a')"},
                "A",
                call_id="s",
                at=self.START,
                turn=turn,
                script_calls=self._script(),
            )
        ]

        recording = await self._recording(rows, self._manifest("run_code"))

        answered = recording.answer("tool:look_up_note", {"name": "a"})
        assert answered is not None
        assert not answered.failed
        assert recording.answer("tool:run_code", {"code": "await look_up_note(name='a')"}) is None

    @pytest.mark.anyio
    async def test_a_script_call_that_failed_is_recorded_as_failed(self):
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        script = self._script()
        script["calls"][0]["outcome"] = "denied"
        rows = [
            _row(
                "run_code",
                {"code": "..."},
                "A",
                call_id="s",
                at=self.START,
                turn=turn,
                script_calls=script,
            )
        ]

        recording = await self._recording(rows, self._manifest("run_code"))

        answered = recording.answer("tool:look_up_note", {"name": "a"})
        assert answered is not None
        assert answered.failed

    @pytest.mark.anyio
    @pytest.mark.parametrize("script_calls", [None, "omitted"])
    async def test_a_script_without_every_call_kept_is_offered_whole(self, script_calls):
        """Recorded before its calls were kept, or past the number kept: answering some of
        its calls and leaving the rest divergent would read as the agent's doing."""
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        code = {"code": "await look_up_note(name='a')"}
        rows = [
            _row(
                "run_code",
                code,
                "A",
                call_id="s",
                at=self.START,
                turn=turn,
                script_calls=None if script_calls is None else self._script(omitted=1),
            )
        ]

        recording = await self._recording(rows, self._manifest("run_code"))

        assert recording.answer("tool:run_code", code) is not None
        assert recording.answer("tool:look_up_note", {"name": "a"}) is None

    @pytest.mark.anyio
    async def test_a_truncated_script_replay_remains_incomplete_for_grading(self):
        from app.agents.isolation import RunIsolation
        from app.services.run_stream import RunFrames
        from app.services.scorers import every_call_kept, score_trajectory, scored_calls
        from app.services.transcript import tool_calls_in
        from tests.test_isolation import _isolated, _scripting, _World

        turn = MagicMock(id=uuid.uuid4(), parts=None)
        code = "await look_up_note(name='a')"
        rows = [
            _row(
                "run_code",
                {"code": code},
                "A",
                call_id="s",
                at=self.START,
                turn=turn,
                script_calls=self._script(omitted=3),
            )
        ]
        recording = await self._recording(rows, self._manifest("run_code"))
        isolation = RunIsolation(recording=recording)
        world = _World()
        built = _isolated(
            AgentSpec(name="Replay", code_mode={"enabled": True}),
            isolation,
            extra_toolsets=[world.toolset("crm_find", test=False, read_only=True)],
        )
        with built.agent.override(model=_scripting(code)):
            result = await built.agent.run("go", deps=built.deps)
        calls = tool_calls_in(
            result.new_messages(),
            scripts=built.deps.code_continuations.script_calls,
            omitted_scripts=built.deps.code_continuations.omitted_script_calls,
        )
        assert not every_call_kept(calls)
        assert calls[0].script_calls == {"calls": [], "omitted": 3}

        frames = RunFrames(emit=AsyncMock())
        frames._deps = built.deps
        frames.tool_calls = [{"tool_call_id": "s", "tool_name": "run_code", "args": {"code": code}}]
        frames._keep_script_calls()
        assert frames.tool_calls[0]["script_calls"] == {"calls": [], "omitted": 3}
        assert world.effects == []
        assert "A" in result.output
        grade = score_trajectory(
            [{"tool": "look_up_note", "args": {}}],
            list(scored_calls(calls, blocked=())),
            order_mode="exact",
            required=True,
            complete=every_call_kept(calls),
        )
        assert grade is not None
        assert grade.status == "skipped"
        assert grade.reason_code == "script_calls_not_kept"

    @pytest.mark.anyio
    async def test_a_version_that_is_gone_leaves_plain_names(self):
        turn = MagicMock(id=uuid.uuid4(), parts=None)
        rows = [_row("look_up_note", {}, "A", call_id="a", at=self.START, turn=turn)]
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.get_run",
                new=AsyncMock(return_value=MagicMock(agent_version_id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.run_manifest_repo.get_by_run",
                new=AsyncMock(return_value=self._manifest("look_up_note")),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.list_tool_calls_for_run",
                new=AsyncMock(return_value=rows),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version", new=AsyncMock(return_value=None)
            ),
        ):
            recording = await service.tool_recording(_ctx(), uuid.uuid4())

        assert recording.answer("tool:look_up_note", {}) is not None


class TestSwappingTestKeys:
    """Which bindings an environment's test keys reach, and which they do not."""

    def test_only_a_binding_that_held_the_production_key_counts_as_swapped(self):
        """A binding that holds the test key in its own right was never swapped,
        so nothing it does may be taken for a call to a test system."""
        live, test = uuid.uuid4(), uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            capabilities=[
                {"id": "web_research", "config": {"provider": "tavily"}, "secret_id": live},
                {"id": "memory_mem0", "config": {}, "secret_id": test},
            ],
        )

        swapped_spec, swapped = _with_test_secrets(spec, {live: test})

        assert swapped == frozenset({"web_research"})
        assert [binding.secret_id for binding in swapped_spec.capabilities] == [test, test]

    def test_a_disabled_binding_is_neither_swapped_nor_refused(self):
        """It builds nothing, so a test key deleted since is no reason to stop the run."""
        live = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            capabilities=[
                {
                    "id": "web_research",
                    "config": {"provider": "tavily"},
                    "secret_id": live,
                    "enabled": False,
                }
            ],
        )

        assert _with_test_secrets(spec, {live: None}) == (spec, frozenset())

    def test_an_enabled_binding_on_a_deleted_test_key_is_refused(self):
        live = uuid.uuid4()
        spec = AgentSpec(
            name="Support",
            capabilities=[
                {"id": "web_research", "config": {"provider": "tavily"}, "secret_id": live}
            ],
        )

        with pytest.raises(BadRequestError):
            _with_test_secrets(spec, {live: None})


class TestThePersonBehindTheRun:
    """Whether a real member is behind a run, decided once in `_assemble`.

    Later checks refuse what a run with nobody behind it may not do, so the
    answer has to fail closed: an outsider's input is never a member's.
    """

    @staticmethod
    async def _prepare(ctx: AuthContext, **kwargs: Any) -> tuple[PreparedRun, dict[str, Any]]:
        """Prepare a run and hand back it and what the factory was called with."""
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.agent_runner.build_agent") as build,
        ):
            prepared = await service.prepare(ctx, agent.id, **kwargs)

        return prepared, build.call_args.kwargs

    @staticmethod
    def _dispatch(
        ctx: AuthContext, *, public_origin: bool, impersonated: bool = False
    ) -> workflow_context.DispatchContext:
        return workflow_context.DispatchContext(
            organization_id=ctx.organization_id,
            workflow_run_id=uuid.uuid4(),
            node_run_id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            attempt_no=1,
            auth=ctx,
            resumed_agent_run_id=None,
            public_origin=public_origin,
            impersonated=impersonated,
        )

    @pytest.mark.anyio
    async def test_the_run_person_reaches_the_built_agent(self):
        ctx = _ctx()

        _prepared_run, built_with = await self._prepare(ctx, surface=RunSurface.WEB)

        assert built_with["run_person"] == ctx.user_id
        # The member a gateway is told each model request is for is the same person.
        member = built_with["model_member"]
        assert (member.person_id, member.organization_id) == (ctx.user_id, ctx.organization_id)
        assert member.impersonated is False

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_room_run_asserts_the_member_who_asked(self):
        """Everyone in the room reads the answer, but the gateway is told the asker,
        the person the run's history names: asserting nobody would let a member get
        around a per-person limit by asking there. The identity an MCP server is sent
        names nobody in a room, so the two differ here."""
        from app.services import agent_runner

        ctx = _ctx()
        with (
            patch.object(AgentRunnerService, "_in_room", new=AsyncMock(return_value=True)),
            patch.object(ConversationService, "get_conversation", new=AsyncMock()),
            patch.object(
                agent_runner,
                "build_toolsets_for_agent",
                new=AsyncMock(wraps=agent_runner.build_toolsets_for_agent),
            ) as toolsets,
        ):
            _prepared, built_with = await self._prepare(
                ctx, surface=RunSurface.WEB, conversation_id=uuid.uuid4(), acts_for_sender=True
            )

        assert built_with["in_room"] is True
        assert built_with["model_member"].person_id == ctx.user_id
        assert toolsets.await_args.kwargs["identity_subject"] is None

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_key_run_asserts_the_key_s_issuer(self):
        """Whoever holds the key, the gateway is told its issuer, so an integration
        sharing one key is counted and limited as that one person. The identity an
        MCP server is sent names the issuer only for a key with `mcp:personal:use`."""
        from app.services import agent_runner

        ctx = replace(_ctx(), api_key_id=uuid.uuid4())
        with patch.object(
            agent_runner,
            "build_toolsets_for_agent",
            new=AsyncMock(wraps=agent_runner.build_toolsets_for_agent),
        ) as toolsets:
            _prepared, built_with = await self._prepare(ctx, surface=RunSurface.API)

        assert built_with["model_member"].person_id == ctx.user_id
        assert toolsets.await_args.kwargs["identity_subject"] is None

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_the_admitted_terms_store_the_public_origin(self):
        """Stored, because a resume cannot recover it from the run row - without
        it an outsider's parked run would come back as its principal's own."""
        prepared, built_with = await self._prepare(_ctx(), public_origin=True)

        assert prepared.admitted_as.public_origin is True
        assert built_with["run_person"] is None
        assert built_with["model_member"].person_id is None

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_key_run_is_never_handed_the_issuer_s_personal_readers(self):
        """Codex Security on #3959: an `agents:run` key holds its issuer's identity for
        audit and budget, but whoever holds it is not that person, so tools such as
        `list_my_chat_accounts` must not read the issuer's accounts for it."""
        from dataclasses import replace as replace_ctx

        from app.services import agent_runner

        with patch.object(
            agent_runner,
            "build_toolsets_for_agent",
            new=AsyncMock(wraps=agent_runner.build_toolsets_for_agent),
        ) as toolsets:
            await self._prepare(
                replace_ctx(_ctx(), api_key_id=uuid.uuid4()), surface=RunSurface.API
            )

        assert toolsets.await_args.kwargs["read_alone"] is False

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_person_alone_in_a_private_chat_is_handed_their_readers(self):
        from app.services import agent_runner

        with patch.object(
            agent_runner,
            "build_toolsets_for_agent",
            new=AsyncMock(wraps=agent_runner.build_toolsets_for_agent),
        ) as toolsets:
            await self._prepare(_ctx(), surface=RunSurface.WEB)

        assert toolsets.await_args.kwargs["read_alone"] is True

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_run_quoting_others_holds_its_writes_and_keeps_that_on_its_terms(self):
        from app.services import agent_runner

        with patch.object(
            agent_runner,
            "build_toolsets_for_agent",
            new=AsyncMock(wraps=agent_runner.build_toolsets_for_agent),
        ) as toolsets:
            prepared, built_with = await self._prepare(
                _ctx(), surface=RunSurface.API, quotes_others=True
            )

        assert toolsets.await_args.kwargs["quotes_others"] is True
        assert toolsets.await_args.kwargs["read_alone"] is False
        # Codex Security on #3959: nothing personal in a run answering where others read.
        assert built_with["audience"].shared_transcript is True
        assert built_with["audience"].browses_signed_in is False
        assert prepared.admitted_as.quotes_others is True
        assert "quotes_others" not in AdmittedAs().model_dump(mode="json")

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_run_started_while_impersonating_carries_it_on_its_deps_and_terms(self):
        """The request that knew is gone by the time a spawned task or a resume acts, so
        the run holds the fact: on its deps, and in the terms a parked run is resumed from."""
        set_impersonator(uuid.uuid4())
        try:
            prepared, built_with = await self._prepare(_ctx(), surface=RunSurface.WEB)
        finally:
            set_impersonator(None)

        assert built_with["impersonated"] is True
        assert built_with["model_member"].impersonated is True
        assert prepared.admitted_as.impersonated is True

    @pytest.mark.anyio
    async def test_an_ordinary_run_is_not_impersonated(self):
        prepared, built_with = await self._prepare(_ctx(), surface=RunSurface.WEB)

        assert built_with["impersonated"] is False
        assert prepared.admitted_as.impersonated is False

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_workflow_step_under_an_impersonated_dispatch_is_impersonated(self):
        """A worker has no request to ask: the workflow run says it started that way."""
        ctx = _ctx()

        with workflow_context.dispatching_as(
            self._dispatch(ctx, public_origin=False, impersonated=True)
        ):
            prepared, built_with = await self._prepare(ctx, surface=RunSurface.WORKFLOW)

        assert built_with["impersonated"] is True
        assert prepared.admitted_as.impersonated is True

    @pytest.mark.anyio
    async def test_execute_hands_the_public_origin_to_prepare(self):
        service = AgentRunnerService(_db())
        result = MagicMock(output="done")
        result.all_messages = MagicMock(return_value=[])
        result.new_messages = MagicMock(return_value=[])
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=result)

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)) as prepare,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        ):
            await service.execute(
                _ctx(), uuid.uuid4(), "triage it", public_origin=True, quotes_others=True
            )

        assert prepare.await_args.kwargs["public_origin"] is True
        assert prepare.await_args.kwargs["quotes_others"] is True

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_workflow_surface_run_inside_a_public_dispatch_has_no_person(self):
        """A step that forgot to pass the flag still reads it off the dispatch."""
        ctx = _ctx()

        with workflow_context.dispatching_as(self._dispatch(ctx, public_origin=True)):
            _prepared_run, built_with = await self._prepare(
                ctx, surface=RunSurface.WORKFLOW, public_origin=False
            )

        assert built_with["run_person"] is None

    @pytest.mark.anyio
    async def test_a_workflow_surface_run_inside_a_member_dispatch_keeps_its_person(self):
        ctx = _ctx()

        with workflow_context.dispatching_as(self._dispatch(ctx, public_origin=False)):
            _prepared_run, built_with = await self._prepare(ctx, surface=RunSurface.WORKFLOW)

        assert built_with["run_person"] == ctx.user_id

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_workflow_surface_run_outside_any_dispatch_has_no_person(self):
        """Fails closed: a workflow run with no dispatch to say where it came
        from is treated as an outsider's."""
        _prepared_run, built_with = await self._prepare(_ctx(), surface=RunSurface.WORKFLOW)

        assert built_with["run_person"] is None

    @staticmethod
    async def _flag_seen(run_person: uuid.UUID | None) -> dict[str, bool]:
        """What `for_no_person` read inside both of the places an agent runs."""
        seen: dict[str, bool] = {}
        prepared = _prepared()
        prepared.built.deps.run_person = run_person

        async def run(*_args: Any, **_kwargs: Any) -> MagicMock:
            seen["execute"] = for_no_person()
            return MagicMock()

        class _Iteration:
            async def __aenter__(self) -> _Iteration:
                seen["iterate"] = for_no_person()
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

        prepared.built.agent.run = run
        prepared.built.agent.iter = MagicMock(return_value=_Iteration())
        await prepared.execute("hi", message_history=None, deferred_tool_results=None)
        async with prepared.iterate("hi", message_history=None):
            pass
        return seen

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_no_person_run_marks_its_writes(self):
        assert await self._flag_seen(None) == {"execute": True, "iterate": True}
        assert for_no_person() is False

    @pytest.mark.anyio
    async def test_a_member_run_marks_none(self):
        assert await self._flag_seen(uuid.uuid4()) == {"execute": False, "iterate": False}

    def test_a_delegate_keeps_the_run_person(self):
        """A delegate acts for the same person as its parent, so it has the
        same standing - and a parent with nobody behind it lends none."""
        person = uuid.uuid4()

        assert AgentDeps(run_person=person).clone_for_subagent().run_person == person
        assert AgentDeps().clone_for_subagent().run_person is None


def _assert_no_member_guidance(instructions: str) -> None:
    """Nothing in what the model is told sends a customer to link, or to tap an approval."""
    for wording in (
        "send plain `link`",
        "linked AgenticOS identity",
        "link an account",
        "connect your account",
        "member taps",
    ):
        assert wording not in instructions


def _whatsapp_binding() -> AgentExposure:
    return AgentExposure(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        environment_id=None,
        surface="whatsapp",
        prompt=None,
        tools=[],
    )


class TestARunActingAsItsAgent:
    """A run that is its agent carries no member: not on the turn, nor on its continuation.

    What the run reaches is decided in `_assemble` once, from the context for a fresh
    run and from the parked terms for a resume - where the context is the decider's,
    a member, who must lend the run nothing.
    """

    @pytest.fixture(autouse=True)
    def _active_run_membership(self):
        with (
            patch(
                "app.services.agent_registry.organization_assistant_repo.for_agent",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=MagicMock(role="owner")),
            ),
        ):
            yield

    @staticmethod
    def _agent_ctx() -> AuthContext:
        return PrincipalService(MagicMock()).for_agent_identity(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            channel_identity_id=uuid.uuid4(),
        )

    @staticmethod
    async def _prepare(
        ctx: AuthContext,
        *,
        spec: AgentSpec | None = None,
        unavailable: list[Any] | None = None,
        **kwargs: Any,
    ) -> tuple[PreparedRun, dict[str, Any], dict[str, Any]]:
        """Prepare a run under an organization cap; return it, the factory's and `create_run`'s arguments."""
        service = AgentRunnerService(_db(monthly_budget_usd=Decimal("50")))
        agent = MagicMock(
            system_key=None, kind="agent", id=uuid.uuid4(), current_version_id=uuid.uuid4()
        )
        spec = spec or AgentSpec(name="Support")

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_run,
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], unavailable or [])),
            ),
            patch("app.services.agent_runner.build_agent") as build,
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)),
        ):
            prepared = await service.prepare(ctx, agent.id, **kwargs)

        return (
            prepared,
            {**build.call_args.kwargs, "spec": build.call_args.args[0]},
            create_run.call_args.kwargs,
        )

    @pytest.mark.anyio
    async def test_a_run_acting_as_its_agent_records_it_and_no_member(self):
        ctx = self._agent_ctx()

        prepared, _built_with, opened = await self._prepare(
            ctx, surface=RunSurface.WHATSAPP, acts_for_sender=True
        )

        assert opened["user_id"] is None
        assert opened["runs_as_agent"] is True
        assert opened["initiated_by_publisher_fallback"] is True
        assert opened["channel_identity_id"] == ctx.channel_identity_id
        assert prepared.admitted_as.runs_as_agent is True

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_its_deps_and_its_delegation_name_no_member(self):
        service = AgentRunnerService(_db(monthly_budget_usd=Decimal("50")))
        ctx = self._agent_ctx()
        agent = MagicMock(
            system_key=None, kind="agent", id=uuid.uuid4(), current_version_id=uuid.uuid4()
        )
        seen: dict[str, Any] = {}

        class _Stop(Exception):
            pass

        def delegation(**kwargs: Any) -> None:
            seen.update(kwargs)
            raise _Stop

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(
                    return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                ),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner._delegation_config", return_value=MagicMock()),
            patch("app.services.agent_runner._Delegation", new=delegation),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)),
            pytest.raises(_Stop),
        ):
            await service.prepare(ctx, agent.id, surface=RunSurface.WHATSAPP)

        assert seen["user_id"] is None
        assert seen["runs_as_agent"] is True

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_strangers_instructions_never_mention_linking(self, monkeypatch):
        from app.core.config import settings
        from app.services.channels.formatting import (
            CHANNEL_BEHAVIOR,
            LINK_ACCOUNT_INSTRUCTION,
            MCP_APPROVAL_GUIDANCE,
            STRANGER_CHANNEL_BEHAVIOR,
        )

        monkeypatch.setattr(settings, "FRONTEND_URL", "https://console.example.test")
        _prepared, built_with, _opened = await self._prepare(
            self._agent_ctx(),
            surface=RunSurface.WHATSAPP,
            unavailable=[UnavailablePersonalService("notion", "nobody_to_speak_as")],
        )

        instructions = built_with["spec"].instructions
        assert STRANGER_CHANNEL_BEHAVIOR in instructions
        assert CHANNEL_BEHAVIOR not in instructions
        _assert_no_member_guidance(instructions)
        assert LINK_ACCOUNT_INSTRUCTION not in instructions
        assert MCP_APPROVAL_GUIDANCE not in instructions
        assert "console.example.test" not in instructions

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("path", ["prepare", "resume"])
    @pytest.mark.parametrize("as_agent", [True, False])
    async def test_the_environment_guidance_is_for_members(self, path: str, as_agent: bool):
        from app.services.agent_templates import APP_ENVIRONMENT_GUIDANCE

        if path == "prepare":
            ctx = self._agent_ctx() if as_agent else _ctx()
            _prepared, built_with, _opened = await self._prepare(ctx, surface=RunSurface.WHATSAPP)
            instructions = built_with["spec"].instructions
        else:
            build = await self._resume_built(AgentSpec(name="Clerk"), restored_as_agent=as_agent)
            instructions = build.call_args.args[0].instructions

        assert (APP_ENVIRONMENT_GUIDANCE in instructions) is (not as_agent)

    @pytest.mark.anyio
    @pytest.mark.parametrize("fallback", [False, True])
    async def test_a_member_run_still_gets_the_channel_behavior(self, fallback: bool, monkeypatch):
        """Linked or an unlinked room sender under the publisher's standing: not the agent."""
        from dataclasses import replace

        from app.core.config import settings
        from app.services.channels.formatting import (
            CHANNEL_BEHAVIOR,
            LINK_ACCOUNT_INSTRUCTION,
            STRANGER_CHANNEL_BEHAVIOR,
        )

        monkeypatch.setattr(settings, "FRONTEND_URL", "https://console.example.test")
        _prepared, built_with, _opened = await self._prepare(
            replace(_ctx(), subject_is_publisher_fallback=fallback),
            surface=RunSurface.WHATSAPP,
            unavailable=[UnavailablePersonalService("notion", "nobody_to_speak_as")],
        )

        instructions = built_with["spec"].instructions
        assert CHANNEL_BEHAVIOR in instructions
        assert STRANGER_CHANNEL_BEHAVIOR not in instructions
        assert LINK_ACCOUNT_INSTRUCTION in instructions
        assert "console.example.test" in instructions

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("path", ["prepare", "resume"])
    async def test_a_strangers_binding_guidance_is_the_stranger_variant(self, path: str):
        """A real binding already puts the full guidance in the instructions: it is swapped."""
        from app.services.channels.formatting import (
            CHANNEL_BEHAVIOR,
            MCP_APPROVAL_GUIDANCE,
            STRANGER_CHANNEL_BEHAVIOR,
        )

        binding = _whatsapp_binding()
        if path == "prepare":
            _prepared, built_with, _opened = await self._prepare(
                self._agent_ctx(), surface=RunSurface.WHATSAPP, exposure=binding
            )
            instructions = built_with["spec"].instructions
        else:
            build = await self._resume_built(AgentSpec(name="Clerk"), exposure=binding)
            instructions = build.call_args.args[0].instructions

        assert STRANGER_CHANNEL_BEHAVIOR in instructions
        assert CHANNEL_BEHAVIOR not in instructions
        assert MCP_APPROVAL_GUIDANCE not in instructions
        _assert_no_member_guidance(instructions)
        assert "a link is shown as its text and address" in instructions

    @pytest.mark.anyio
    @pytest.mark.parametrize("fallback", [False, True])
    async def test_a_member_runs_binding_guidance_stays_whole(self, fallback: bool):
        from dataclasses import replace

        from app.services.channels.formatting import CHANNEL_BEHAVIOR, STRANGER_CHANNEL_BEHAVIOR

        _prepared, built_with, _opened = await self._prepare(
            replace(_ctx(), subject_is_publisher_fallback=fallback),
            surface=RunSurface.WHATSAPP,
            exposure=_whatsapp_binding(),
        )

        instructions = built_with["spec"].instructions
        assert CHANNEL_BEHAVIOR in instructions
        assert STRANGER_CHANNEL_BEHAVIOR not in instructions
        assert "member taps" in instructions

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_stranger_is_not_told_to_link_for_a_personal_service(self):
        text = _with_personal_service_gaps(
            AgentSpec(name="Support", instructions="Be brief."),
            [UnavailablePersonalService("notion", "nobody_to_speak_as")],
            RunSurface.WHATSAPP,
            stranger=True,
        ).instructions

        assert "Notion" in text
        assert "link" not in text.lower()
        assert "not available" in text

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_strangers_run_is_not_given_the_console_address(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "FRONTEND_URL", "https://console.example.test")
        _prepared, built_with, _opened = await self._prepare(
            self._agent_ctx(), surface=RunSurface.WHATSAPP
        )

        assert "console.example.test" not in built_with["spec"].instructions
        assert "WhatsApp" in built_with["spec"].instructions

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_stranger_cannot_query_personal_service_setup_steps(self):
        from app.agents.connect_on_use import UnavailableServices

        _prepared, built_with, _opened = await self._prepare(
            self._agent_ctx(),
            surface=RunSurface.WHATSAPP,
            unavailable=[UnavailablePersonalService("notion", "nobody_to_speak_as")],
        )

        assert not any(
            isinstance(capability, UnavailableServices)
            for capability in built_with["extra_capabilities"]
        )
        _assert_no_member_guidance(built_with["spec"].instructions)

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_the_turns_deps_name_no_member(self):
        _prepared_run, built_with, _opened = await self._prepare(
            self._agent_ctx(), surface=RunSurface.WHATSAPP
        )

        assert built_with["user_id"] is None
        assert built_with["run_person"] is None
        assert built_with["acts_as_agent"] is True

    @staticmethod
    async def _resume(
        paused_state: dict[str, Any],
        *,
        spec: dict[str, Any] | None = None,
        run_user_id: uuid.UUID | None = None,
    ) -> tuple[MagicMock, MagicMock, AuthContext, dict[str, Any]]:
        """Resume a parked run as a decider: the `build_agent` mock, the resumed run and the decider."""
        service = AgentRunnerService(_db(monthly_budget_usd=Decimal("50")))
        decider = _ctx()
        approval = MagicMock(
            id=uuid.uuid4(),
            status=ApprovalStatus.APPROVED.value,
            tool_args={},
            note=None,
            decided_by_user_id=decider.user_id,
            tool_id="send_email",
            always_asks=False,
        )
        run = _parked_run(
            paused_state=paused_state,
            user_id=run_user_id,
            initiated_by_publisher_fallback=True,
            surface=RunSurface.WHATSAPP.value,
        )
        run.paused_state["tool_call_ids"] = {str(approval.id): "call-1"}
        version = MagicMock()
        version.spec = spec or {"name": "Clerk"}
        built = MagicMock()
        built.ledger = SpendLedger()
        built.context = ContextGauge()
        built.agent.run = AsyncMock(return_value=MagicMock(output="done"))
        seen: dict[str, Any] = {}

        class _Stop(Exception):
            pass

        def delegation(**kwargs: Any) -> None:
            seen.update(kwargs)
            raise _Stop

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built) as build,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch("app.services.agent_runner._delegation_config", return_value=MagicMock()),
            patch("app.services.agent_runner._Delegation", new=delegation),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)) as opened,
            pytest.raises(_Stop),
        ):
            await service.resume(decider, run.id)

        return build, run, decider, {**seen, "workspace_open": opened}

    @staticmethod
    def _terms(**admitted: Any) -> dict[str, Any]:
        return {
            "messages": [],
            "tool_call_ids": {},
            "admitted_as": {
                "approval_mode": "follow_agent",
                "subject_is_publisher_fallback": True,
                "public_origin": True,
                "runs_as_agent": True,
                **admitted,
            },
        }

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_continuation_by_a_decider_still_names_no_member(self):
        """The decider is a member, and an approval is not a licence to lend them to the run."""
        _build, run, decider, seen = await self._resume(self._terms())

        assert decider.user_id is not None, "the decider is a real member"
        assert run.user_id is None
        assert seen["user_id"] is None
        assert seen["runs_as_agent"] is True
        assert seen["workspace_open"].await_args.kwargs["identity"].user_id is None

    @staticmethod
    async def _resume_built(
        spec: AgentSpec, *, exposure: AgentExposure | None = None, restored_as_agent: bool = True
    ) -> MagicMock:
        """Resume a parked agent run for a decider, all the way to `build_agent`; return that mock."""
        service = AgentRunnerService(_db(monthly_budget_usd=Decimal("50")))
        decider = _ctx()
        approval = MagicMock(
            id=uuid.uuid4(),
            status=ApprovalStatus.APPROVED.value,
            tool_args={},
            note=None,
            decided_by_user_id=decider.user_id,
            tool_id="send_email",
            always_asks=False,
        )
        run = _parked_run(
            paused_state=TestARunActingAsItsAgent._terms(runs_as_agent=restored_as_agent),
            user_id=None,
            initiated_by_publisher_fallback=True,
            surface=RunSurface.WHATSAPP.value,
        )
        run.paused_state["tool_call_ids"] = {str(approval.id): "call-1"}
        run.exposure_id = None if exposure is None else exposure.id
        version = MagicMock()
        version.spec = spec.model_dump(mode="json")
        built = MagicMock()
        built.ledger = SpendLedger()
        built.context = ContextGauge()
        built.agent.run = AsyncMock(return_value=MagicMock(output="done"))
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[approval]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built) as build,
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                "app.services.agent_runner.agent_exposure_repo.get",
                new=AsyncMock(return_value=exposure),
            ),
            patch("app.services.agent_runner.restore_directory", new=AsyncMock(return_value=None)),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)),
        ):
            await service.resume(decider, run.id)
        return build

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_continuations_agent_is_built_with_no_member(self):
        """Not only the delegation: the run's own deps, which a NULL owner used to fill
        from whoever resumed it."""
        build = await self._resume_built(AgentSpec(name="Clerk"))

        assert build.call_args.kwargs["user_id"] is None
        assert build.call_args.kwargs["run_person"] is None
        assert build.call_args.kwargs["acts_as_agent"] is True

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("as_agent", [True, False])
    async def test_a_delegates_personal_gap_is_briefed_without_linking_in_an_agent_run(
        self, as_agent: bool
    ):
        from app.services.channels.formatting import LINK_ACCOUNT_INSTRUCTION

        service = AgentRunnerService(_db())
        delegate_id = uuid.uuid4()
        delegation = MagicMock(
            ctx=_ctx(),
            runs_as_agent=as_agent,
            surface=RunSurface.WHATSAPP,
            sender_present=False,
            run=MagicMock(user_id=None, agent_id=uuid.uuid4()),
            personal_mcp_user_id=None,
            personal_mcp=None,
        )
        version = MagicMock(agent_id=delegate_id)
        version.spec = AgentSpec(name="Helper").model_dump(mode="json")
        gap = UnavailablePersonalService("notion", "nobody_to_speak_as")

        with (
            patch(
                "app.services.agent_runner.agent_repo.get",
                new=AsyncMock(
                    return_value=MagicMock(
                        status="active", slug="helper", system_key=None, kind="agent"
                    )
                ),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch.object(
                service.registry,
                "with_assistant_guidance",
                new=AsyncMock(side_effect=lambda _agent, spec: spec),
            ),
            patch.object(
                service,
                "_delegate_resources",
                new=AsyncMock(return_value={"kb_collection_names": [], "kb_vector_scopes": {}}),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [gap])),
            ),
            patch.object(service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})),
            patch("app.services.agent_runner._delegate_builder") as builder,
        ):
            await service._resolve_delegate(
                delegation,
                ref=MagicMock(agent_id=delegate_id, agent_version_id=uuid.uuid4()),
                shared=[],
                resources={},
                depth_remaining=0,
                depth=1,
                ancestors=frozenset(),
            )

        instructions = builder.call_args.kwargs["spec"].instructions
        assert "Notion" in instructions
        assert (LINK_ACCOUNT_INSTRUCTION in instructions) is (not as_agent)

    @staticmethod
    def _built_spec(built_with: dict[str, Any]) -> AgentSpec:
        spec = built_with["spec"]
        assert isinstance(spec, AgentSpec)
        return spec

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("resumed", [False, True])
    async def test_no_platform_credential_is_minted_for_it(self, resumed: bool):
        """Neither for the agent on a turn nor, on a resume, for the member who decided."""
        spec = AgentSpec(name="Support", mcp_servers=[PlatformMcpServerRef(account="platform")])
        with patch("app.services.agent_runner.mint_for_run", new=AsyncMock()) as mint:
            if resumed:
                _build, _run, _decider, _seen = await self._resume(
                    self._terms(), spec=spec.model_dump(mode="json")
                )
            else:
                _prepared_run, built_with, _opened = await self._prepare(
                    self._agent_ctx(), spec=spec, surface=RunSurface.WHATSAPP
                )
                assert built_with["acts_as_agent"] is True

        mint.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_member_run_still_mints_its_credential(self):
        """The same spec for a member: the credential is minted, so the test above is
        about the agent and not about a spec that never asks for one."""
        spec = AgentSpec(name="Support", mcp_servers=[PlatformMcpServerRef(account="platform")])
        with patch(
            "app.services.agent_runner.mint_for_run", new=AsyncMock(return_value="sk-minted")
        ) as mint:
            await self._prepare(_ctx(), spec=spec)

        mint.assert_awaited_once()

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_delegate_gets_no_platform_credential_either(self):
        service = AgentRunnerService(_db())
        decider = _ctx()
        delegate_id = uuid.uuid4()
        delegation = MagicMock(
            ctx=decider,
            runs_as_agent=True,
            run=MagicMock(user_id=None, agent_id=uuid.uuid4()),
            personal_mcp_user_id=None,
            personal_mcp=None,
        )
        published = AgentSpec(name="Helper", mcp_servers=[PlatformMcpServerRef(account="platform")])
        version = MagicMock(agent_id=delegate_id)
        version.spec = published.model_dump(mode="json")
        delegate = MagicMock(system_key=None, kind="agent", status="active", slug="helper")

        with (
            patch("app.services.agent_runner.agent_repo.get", new=AsyncMock(return_value=delegate)),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch.object(
                service.registry,
                "with_assistant_guidance",
                new=AsyncMock(side_effect=lambda _agent, spec: spec),
            ),
            patch.object(
                service,
                "_delegate_resources",
                new=AsyncMock(return_value={"kb_collection_names": [], "kb_vector_scopes": {}}),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ) as toolsets,
            patch.object(service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})),
            patch("app.services.agent_runner._delegate_builder"),
            patch("app.services.agent_runner.mint_for_run", new=AsyncMock()) as mint,
        ):
            await service._resolve_delegate(
                delegation,
                ref=MagicMock(agent_id=delegate_id, agent_version_id=uuid.uuid4()),
                shared=[],
                resources={},
                depth_remaining=0,
                depth=1,
                ancestors=frozenset(),
            )

        mint.assert_not_awaited()
        assert toolsets.await_args.kwargs["platform_credential"] is None

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("owner", [None, uuid.uuid4()], ids=["agent", "member"])
    async def test_a_delegates_reviewers_resolve_for_the_runs_own_person_not_the_decider(
        self, owner: uuid.UUID | None
    ):
        """On a resume `ctx` is the decider's. The reviewers a pinned delegate carries are
        resolved like every other model of the tree: for nobody on a run that is its
        agent, for the run's owner on a member's run - never a member's own sign-in."""
        service = AgentRunnerService(_db())
        decider = _ctx()
        models_ctx = replace(
            decider, user_id=owner, subject_is_publisher_fallback=False, api_key_id=None
        )
        delegate_id = uuid.uuid4()
        delegation = MagicMock(
            ctx=decider,
            models_ctx=models_ctx,
            runs_as_agent=owner is None,
            run=MagicMock(user_id=owner, agent_id=uuid.uuid4(), routine_origin_id=None),
            personal_mcp_user_id=None,
            personal_mcp=None,
        )
        published = AgentSpec(name="Helper")
        version = MagicMock(agent_id=delegate_id)
        version.spec = published.model_dump(mode="json")

        with (
            patch(
                "app.services.agent_runner.agent_repo.get",
                new=AsyncMock(
                    return_value=MagicMock(
                        status="active", slug="helper", system_key=None, kind="agent"
                    )
                ),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch.object(
                service.registry,
                "with_assistant_guidance",
                new=AsyncMock(side_effect=lambda _agent, spec: spec),
            ),
            patch.object(
                service,
                "_delegate_resources",
                new=AsyncMock(return_value={"kb_collection_names": [], "kb_vector_scopes": {}}),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch.object(service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})),
            patch.object(service, "_reviewer_models", new=AsyncMock(return_value={})) as reviewers,
            patch("app.services.agent_runner._delegate_builder"),
        ):
            await service._resolve_delegate(
                delegation,
                ref=MagicMock(agent_id=delegate_id, agent_version_id=uuid.uuid4()),
                shared=[],
                resources={},
                depth_remaining=0,
                depth=1,
                ancestors=frozenset(),
            )

        resolved_for = reviewers.await_args.args[0]
        assert decider.user_id is not None
        assert resolved_for.user_id == owner
        assert resolved_for.user_id != decider.user_id

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("session_scope", ["agent", "channel", "user"])
    async def test_its_workspace_is_the_conversations_whatever_the_binding_says(
        self, session_scope: str
    ):
        exposure = _exposure(surface="whatsapp")
        exposure.session_scope = session_scope
        service = AgentRunnerService(_db(monthly_budget_usd=Decimal("50")))
        agent = MagicMock(
            system_key=None, kind="agent", id=uuid.uuid4(), current_version_id=uuid.uuid4()
        )

        async def prepare(ctx: AuthContext) -> dict[str, Any]:
            with (
                patch.object(
                    service.registry,
                    "get_runnable_spec",
                    new=AsyncMock(
                        return_value=(agent, AgentSpec(name="Support"), agent.current_version_id)
                    ),
                ),
                patch.object(
                    service.models,
                    "resolve",
                    new=AsyncMock(return_value=_resolved_model()),
                ),
                patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
                patch(
                    "app.services.agent_runner.agent_run_repo.create_run",
                    new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
                ),
                patch(
                    "app.services.agent_runner.build_toolsets_for_agent",
                    new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
                ),
                patch("app.services.agent_runner.build_agent"),
                patch.object(
                    service.workspaces, "open", new=AsyncMock(return_value=None)
                ) as opened,
            ):
                await service.prepare(ctx, agent.id, exposure=exposure, surface=RunSurface.WHATSAPP)
            return opened.await_args.kwargs

        assert (await prepare(self._agent_ctx()))["scope_override"] == "conversation"
        assert (await prepare(_ctx()))["scope_override"] == session_scope

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_run_under_the_binding_records_the_creator(self):
        """An unlinked sender in a group still runs as the binding's creator: only the
        agent principal is a run with no member. Deriving `runs_as_agent` from the
        fallback flag the two share would record the creator as an agent run."""
        creator = uuid.uuid4()
        ctx = AuthContext(
            user_id=creator,
            organization_id=uuid.uuid4(),
            role=OrgRoleName.MEMBER,
            subject_is_publisher_fallback=True,
        )

        prepared, built_with, opened = await self._prepare(
            ctx, surface=RunSurface.WHATSAPP, acts_for_sender=True
        )

        assert opened["user_id"] == creator
        assert opened["initiated_by_publisher_fallback"] is True
        assert opened["runs_as_agent"] is False
        assert prepared.admitted_as.runs_as_agent is False
        assert built_with["acts_as_agent"] is False

    @pytest.mark.anyio
    async def test_a_member_run_is_unchanged(self):
        ctx = _ctx()

        prepared, built_with, opened = await self._prepare(ctx)

        assert opened["user_id"] == ctx.user_id
        assert opened["runs_as_agent"] is False
        assert built_with["user_id"] == str(ctx.user_id)
        assert built_with["acts_as_agent"] is False
        assert prepared.admitted_as.runs_as_agent is False

    def test_the_terms_round_trip(self):
        terms = AdmittedAs(runs_as_agent=True)

        assert AdmittedAs.model_validate(terms.model_dump(mode="json")).runs_as_agent is True
        assert AdmittedAs.model_validate({"approval_mode": "follow_agent"}).runs_as_agent is False

    def test_a_delegate_keeps_the_agent_principal(self):
        assert AgentDeps(acts_as_agent=True).clone_for_subagent().acts_as_agent is True
        assert AgentDeps().clone_for_subagent().acts_as_agent is False

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_an_agent_run_proposes_no_skill_changes(self, caplog: pytest.LogCaptureFixture):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.admitted_as = AdmittedAs(runs_as_agent=True)
        prepared.ctx = self._agent_ctx()
        prepared.workspace = MagicMock()
        prepared.materialised_skills = MagicMock()

        with (
            patch("app.services.agent_runner._untouched", return_value=False),
            patch(
                "app.services.agent_runner.collect_changes",
                new=AsyncMock(return_value=[MagicMock()]),
            ),
            patch.object(service.proposals, "record", new=AsyncMock()) as record,
            caplog.at_level("ERROR"),
        ):
            await service._propose_skill_changes(prepared)

        record.assert_not_awaited()
        assert "skill_proposal_record_failed" not in caplog.text

    @pytest.mark.anyio
    async def test_a_member_run_still_proposes_skill_changes(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.ctx = _ctx()
        prepared.workspace = MagicMock()
        prepared.materialised_skills = MagicMock()

        with (
            patch("app.services.agent_runner._untouched", return_value=False),
            patch(
                "app.services.agent_runner.collect_changes",
                new=AsyncMock(return_value=[MagicMock()]),
            ),
            patch.object(service.proposals, "record", new=AsyncMock()) as record,
        ):
            await service._propose_skill_changes(prepared)

        record.assert_awaited_once()


_QUESTIONS = {
    "questions": [
        {
            "header": "Tone",
            "question": "How formal should the reply be?",
            "options": [{"label": "Formal"}, {"label": "Casual"}],
        }
    ]
}


def _asked_state(
    *, questions: list[str] | None = None, tool_name: str = "ask_user_question"
) -> dict[str, Any]:
    """A run parked on one `ask_user_question` call, as `_classify_output` stores it."""
    messages = [
        ModelRequest(parts=[UserPromptPart("draft the reply")]),
        ModelResponse(parts=[ToolCallPart(tool_name, _QUESTIONS, tool_call_id="ask-1")]),
    ]
    return {
        "messages": ModelMessagesTypeAdapter.dump_python(messages, mode="json"),
        "tool_call_ids": {},
        "questions": ["ask-1"] if questions is None else questions,
    }


class TestParkedQuestions:
    """An `ask_user` question left unanswered parks the run until it is (#2064)."""

    @pytest.fixture(autouse=True)
    def _stored_question(self):
        """The question's open step, as the park wrote it."""
        self.step = MagicMock(tool_call_id="ask-1")
        with (
            patch(
                "app.services.agent_runner.conversation_repo.get_open_tool_call_in_run",
                new=AsyncMock(side_effect=lambda _db, *, run_id, tool_call_id: self.step),
            ),
            patch(
                "app.services.agent_runner.conversation_repo.complete_tool_call",
                new=AsyncMock(),
            ) as completed,
        ):
            self.completed = completed
            yield

    @pytest.fixture(autouse=True)
    def _no_assistant(self):
        with patch(
            "app.services.agent_registry.organization_assistant_repo.for_agent",
            new=AsyncMock(return_value=None),
        ):
            yield

    @pytest.fixture(autouse=True)
    def _guardrail(self):
        """No guardrail on the run's agent unless a test says otherwise."""
        with patch(
            "app.services.agent_runner.run_redacts_question_secrets",
            new=AsyncMock(return_value=False),
        ) as redacts:
            yield redacts

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(("redacts", "cleared"), [(True, True), (False, False)])
    async def test_a_typed_answer_continues_the_run_as_the_guardrail_says(
        self, _guardrail: AsyncMock, redacts: bool, cleared: bool
    ):
        key = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"
        _guardrail.return_value = redacts

        resume = await self._answer({"ask-1": [{"answer": f"use {key}"}]})

        answered = str(resume.await_args.kwargs["answers"])
        assert (key not in answered) is cleared
        assert ("[redacted:" in answered) is cleared

    def test_a_run_stopped_on_a_question_waits_for_an_answer(self):
        call = ToolCallPart("ask_user_question", _QUESTIONS, tool_call_id="ask-1")
        result = MagicMock(output=DeferredToolRequests(calls=[call]))
        result.all_messages = MagicMock(return_value=[])

        status, output, _, paused = _classify_output(result, parked={}, live=None)

        assert (status, output) == (RunStatus.AWAITING_ANSWER, "")
        assert paused is not None and paused.questions == ["ask-1"]

    def test_a_decision_in_the_same_step_outranks_the_question(self):
        call = ToolCallPart("ask_user_question", _QUESTIONS, tool_call_id="ask-1")
        result = MagicMock(output=DeferredToolRequests(calls=[call]))
        result.all_messages = MagicMock(return_value=[])

        status, _, _, paused = _classify_output(result, parked={"approval-1": "call-1"}, live=None)

        assert status is RunStatus.AWAITING_APPROVAL
        assert paused is not None and paused.questions == ["ask-1"]

    def _asker(self) -> AuthContext:
        return AuthContext(
            user_id=_THE_ASKER, organization_id=uuid.uuid4(), role=OrgRoleName.MEMBER
        )

    def _asker_s_key(self, *scopes: Perm) -> AuthContext:
        return AuthContext(
            user_id=_THE_ASKER,
            organization_id=uuid.uuid4(),
            role=OrgRoleName.MEMBER,
            api_key_id=uuid.uuid4(),
            key_scopes=frozenset(scopes),
        )

    async def _answer(
        self, responses: dict[str, list[Any]], ctx: AuthContext | None = None, **run_fields
    ) -> AsyncMock:
        service = AgentRunnerService(_db())
        run = _parked_run(
            **{
                "status": RunStatus.AWAITING_ANSWER.value,
                "paused_state": _asked_state(),
                "user_id": _THE_ASKER,
                **run_fields,
            }
        )
        with (
            patch.object(service, "get_run", new=AsyncMock(return_value=run)),
            patch.object(service, "resume", new=AsyncMock()) as resume,
        ):
            await service.answer(ctx or self._asker(), run.id, responses)
        return resume

    @pytest.mark.anyio
    async def test_an_answer_continues_the_run_with_what_was_picked(self):
        resume = await self._answer({"ask-1": [{"selected": ["Casual"]}]})

        assert resume.call_args.kwargs["answers"] == {"ask-1": {"Tone": ["Casual"]}}

    @pytest.mark.anyio
    async def test_a_renamed_question_can_be_read_and_answered_after_reload(self):
        state = _asked_state(tool_name="clarify")
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=state,
            user_id=_THE_ASKER,
        )

        [card] = await AgentRunnerService(_db()).parked_questions(self._asker(), run)
        resume = await self._answer({"ask-1": [{"selected": ["Casual"]}]}, paused_state=state)

        assert card.tool_call_id == "ask-1"
        assert card.questions[0].question == "How formal should the reply be?"
        assert resume.call_args.kwargs["answers"] == {"ask-1": {"Tone": ["Casual"]}}

    @pytest.mark.anyio
    async def test_a_question_left_out_is_answered_as_declined(self):
        resume = await self._answer({})

        assert resume.call_args.kwargs["answers"] == {"ask-1": DECLINED}

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_an_answer_naming_a_question_never_asked_is_refused(self):
        with pytest.raises(BadRequestError, match="did not ask"):
            await self._answer({"ask-9": []})

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_only_the_person_asked_may_answer(self):
        with pytest.raises(AuthorizationError):
            await self._answer({"ask-1": []}, user_id=uuid.uuid4())

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_the_asker_s_key_without_agents_run_may_not_answer(self):
        """A key holds its issuer's identity, so the owner check alone let a
        `collections:view` key answer in their name and resume the run (Codex review of #2062)."""
        with pytest.raises(AuthorizationError, match="may not run agents"):
            await self._answer(
                {"ask-1": []},
                ctx=self._asker_s_key(Perm.COLLECTIONS_VIEW),
                key_scopes=[Perm.AGENTS_RUN.value],
            )

    @pytest.mark.anyio
    async def test_the_asker_s_key_that_may_run_agents_answers(self):
        resume = await self._answer(
            {}, ctx=self._asker_s_key(Perm.AGENTS_RUN), key_scopes=[Perm.AGENTS_RUN.value]
        )

        resume.assert_awaited_once()

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_key_does_not_answer_a_run_its_person_started(self):
        """Codex on #2062: the continuation acted as the person - their own accounts,
        their kept sign-ins - and handed what it read to the key."""
        with pytest.raises(AuthorizationError, match="from a session"):
            await self._answer({}, ctx=self._asker_s_key(Perm.AGENTS_RUN))

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_the_asker_s_key_without_agents_run_is_shown_no_questions(self):
        service = AgentRunnerService(_db())
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
            key_scopes=[Perm.AGENTS_RUN.value],
        )
        person_s = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )

        unscoped = await service.parked_questions(self._asker_s_key(Perm.COLLECTIONS_VIEW), run)
        scoped = await service.parked_questions(self._asker_s_key(Perm.AGENTS_RUN), run)
        theirs = await service.parked_questions(self._asker_s_key(Perm.AGENTS_RUN), person_s)

        assert unscoped == []
        assert [question.tool_call_id for question in scoped] == ["ask-1"]
        assert theirs == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields",
        [
            {"status": RunStatus.AWAITING_APPROVAL.value},
            {"paused_state": None},
        ],
    )
    async def test_a_run_not_waiting_for_an_answer_cannot_be_answered(self, fields):
        service = AgentRunnerService(_db())
        run = _parked_run(user_id=_THE_ASKER, **fields)
        with (
            patch.object(service, "get_run", new=AsyncMock(return_value=run)),
            pytest.raises(BadRequestError, match="not waiting for an answer"),
        ):
            await service.answer(self._asker(), run.id, {})

    @pytest.mark.anyio
    async def test_the_person_asked_is_shown_the_questions_and_nobody_else_is(self):
        service = AgentRunnerService(_db())
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )

        mine = await service.parked_questions(self._asker(), run)
        theirs = await service.parked_questions(_ctx(), run)

        assert [question.tool_call_id for question in mine] == ["ask-1"]
        assert mine[0].questions[0].header == "Tone"
        assert [option.label for option in mine[0].questions[0].options] == ["Formal", "Casual"]
        assert theirs == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "fields",
        [{"status": RunStatus.COMPLETED.value}, {"paused_state": None}],
    )
    async def test_a_run_not_waiting_on_anybody_has_no_questions(self, fields):
        service = AgentRunnerService(_db())
        run = _parked_run(
            user_id=_THE_ASKER, **{"status": RunStatus.AWAITING_ANSWER.value, **fields}
        )

        assert await service.parked_questions(self._asker(), run) == []

    def _built(self):
        built = MagicMock()
        built.ledger = SpendLedger()
        built.context = ContextGauge()
        built.agent.run = AsyncMock(return_value=MagicMock(output="sent"))
        return built

    async def _resume(self, run, *, answers=None, fails: bool = False):
        service = AgentRunnerService(_db())
        built = self._built()
        if fails:
            built.agent.run = AsyncMock(side_effect=UsageLimitExceeded("step limit"))
        version = MagicMock()
        version.spec = {"name": "Clerk"}
        state = PausedRunState.model_validate(run.paused_state)
        state.admitted_as = state.admitted_as.model_copy(update={"audience_user_id": run.user_id})
        state.history_provenance = _history_provenance(
            run.agent_id, AgentSpec.model_validate(version.spec), _resolved_model(), run.user_id
        )
        run.paused_state = state.model_dump(mode="json")
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.agent_runner.agent_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
            patch("app.services.agent_runner.build_agent", return_value=built),
            patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(return_value=MagicMock(id=run.agent_id, kind="agent")),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        ):
            if fails:
                with contextlib.suppress(Exception):
                    await service.resume(_ctx(), run.id, answers=answers)
            else:
                await service.resume(_ctx(), run.id, answers=answers)
        return built.agent.run.call_args.kwargs["deferred_tool_results"]

    @pytest.mark.anyio
    async def test_an_answer_is_recorded_on_its_step_before_the_continuation_runs(self):
        """#3694: a continuation that fails must not take the person's answer with it."""
        run = _parked_run(status=RunStatus.AWAITING_ANSWER.value, paused_state=_asked_state())

        await self._resume(run, answers={"ask-1": {"Tone": ["Casual"]}}, fails=True)

        self.completed.assert_awaited_once()
        kwargs = self.completed.await_args.kwargs
        assert kwargs["db_tool_call"] is self.step
        assert json.loads(kwargs["result"]) == {"Tone": ["Casual"]}

    @pytest.mark.anyio
    async def test_a_question_declined_beside_an_approval_is_recorded_as_declined(self):
        run = _parked_run(paused_state=_asked_state())

        await self._resume(run)

        assert self.completed.await_args.kwargs["result"] == DECLINED

    @pytest.mark.anyio
    async def test_an_already_settled_step_is_left_alone(self):
        self.step = None
        run = _parked_run(status=RunStatus.AWAITING_ANSWER.value, paused_state=_asked_state())

        await self._resume(run, answers={"ask-1": {"Tone": ["Casual"]}})

        self.completed.assert_not_awaited()

    @pytest.mark.anyio
    async def test_the_answer_reaches_the_model_as_the_question_s_result(self):
        run = _parked_run(status=RunStatus.AWAITING_ANSWER.value, paused_state=_asked_state())

        deferred = await self._resume(run, answers={"ask-1": {"Tone": ["Casual"]}})

        assert deferred.calls == {"ask-1": {"Tone": ["Casual"]}}

    @pytest.mark.anyio
    async def test_a_run_waiting_for_an_answer_is_not_resumed_without_one(self):
        run = _parked_run(status=RunStatus.AWAITING_ANSWER.value, paused_state=_asked_state())

        with pytest.raises(BadRequestError, match="waiting for an answer"):
            await self._resume(run)

    @pytest.mark.anyio
    async def test_a_question_parked_beside_an_approval_is_declined_when_it_resumes(self):
        run = _parked_run(paused_state=_asked_state())

        deferred = await self._resume(run)

        assert deferred.calls == {"ask-1": DECLINED}

    async def _accept(
        self,
        run: MagicMock,
        responses: dict[str, list[dict[str, list[str]]]],
        *,
        ctx: AuthContext | None = None,
    ) -> tuple[MagicMock, AsyncMock]:
        service = AgentRunnerService(_db())

        async def save(_db: object, *, run: MagicMock, paused_state: dict[str, Any]) -> MagicMock:
            run.paused_state = paused_state
            return run

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=run),
            ) as claim,
            patch(
                "app.services.agent_runner.agent_run_repo.keep_paused_state",
                new=AsyncMock(side_effect=save),
            ) as kept,
            patch.object(service, "resume", new=AsyncMock()) as resume,
        ):
            accepted = await service.accept_answers(ctx or self._asker(), run.id, responses)
        claim.assert_awaited_once()
        resume.assert_not_awaited()
        return accepted, kept

    @pytest.mark.anyio
    async def test_a_workflow_answer_is_recorded_on_its_step_when_accepted(self) -> None:
        """#3694: the queued continuation may never run, the answer still stands."""
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )

        await self._accept(run, {"ask-1": [{"selected": ["Casual"]}]})

        assert json.loads(self.completed.await_args.kwargs["result"]) == {"Tone": ["Casual"]}

    @pytest.mark.anyio
    async def test_a_workflow_answer_is_saved_without_executing_the_agent(self) -> None:
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )

        messages = run.paused_state["messages"]
        accepted, kept = await self._accept(run, {"ask-1": [{"selected": ["Casual"]}]})

        assert accepted is run
        assert run.paused_state["question_results"] == {"ask-1": {"Tone": ["Casual"]}}
        assert run.paused_state["messages"] == messages
        assert run.status == RunStatus.AWAITING_ANSWER.value
        kept.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_wrapped_harness_answer_keeps_the_durable_state_json_serializable(self):
        import json

        from pydantic_ai import ToolReturn

        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )
        with patch(
            "app.services.agent_runner.ask_user_result",
            return_value=ToolReturn(return_value={"Tone": ["Casual"]}, content="SDK context"),
        ):
            accepted, _kept = await self._accept(run, {"ask-1": [{"selected": ["Casual"]}]})
        assert accepted is run
        assert run.paused_state["question_results"] == {"ask-1": {"Tone": ["Casual"]}}
        assert json.loads(json.dumps(run.paused_state))["question_results"] == {
            "ask-1": {"Tone": ["Casual"]}
        }

    def test_an_invalid_wrapped_harness_answer_is_not_saved(self):
        from pydantic import ValidationError
        from pydantic_ai import ToolReturn

        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value, paused_state=_asked_state(), user_id=_THE_ASKER
        )
        with (
            patch(
                "app.services.agent_runner.ask_user_result",
                return_value=ToolReturn(return_value={"Tone": 3}),
            ),
            pytest.raises(ValidationError),
        ):
            AgentRunnerService._question_results(
                self._asker(), run, {"ask-1": [{"selected": ["Casual"]}]}
            )
        assert "question_results" not in run.paused_state

    @pytest.mark.anyio
    async def test_an_identical_answer_retry_keeps_the_first_saved_result(self) -> None:
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )
        responses = {"ask-1": [{"selected": ["Casual"]}]}
        await self._accept(run, responses)

        accepted, kept = await self._accept(run, responses)

        assert accepted is run
        kept.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_accepted_workflow_answer_cannot_be_replaced(self) -> None:
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state=_asked_state(),
            user_id=_THE_ASKER,
        )
        await self._accept(run, {"ask-1": [{"selected": ["Casual"]}]})

        with pytest.raises(BadRequestError, match="already have accepted"):
            await self._accept(run, {"ask-1": [{"selected": ["Formal"]}]})

        assert run.paused_state["question_results"] == {"ask-1": {"Tone": ["Casual"]}}

    @pytest.mark.anyio
    async def test_accepting_answers_cannot_claim_a_foreign_or_missing_run(self) -> None:
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.accept_answers(self._asker(), uuid.uuid4(), {})

    @pytest.mark.anyio
    async def test_an_accepted_answer_disappears_from_the_pending_question_list(self) -> None:
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state={**_asked_state(), "question_results": {"ask-1": DECLINED}},
            user_id=_THE_ASKER,
        )

        assert await AgentRunnerService(_db()).parked_questions(self._asker(), run) == []

    @pytest.mark.anyio
    async def test_a_workflow_continuation_uses_the_saved_answer_after_a_restart(self) -> None:
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state={
                **_asked_state(),
                "question_results": {"ask-1": {"Tone": ["Casual"]}},
            },
        )

        deferred = await self._resume(run)

        assert deferred.calls == {"ask-1": {"Tone": ["Casual"]}}

    @pytest.mark.anyio
    async def test_a_continuation_cannot_override_an_accepted_answer(self) -> None:
        run = _parked_run(
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state={**_asked_state(), "question_results": {"ask-1": DECLINED}},
        )

        with pytest.raises(BadRequestError, match="already have accepted"):
            await self._resume(run, answers={"ask-1": {"Tone": ["Formal"]}})

    @pytest.mark.anyio
    async def test_a_workflow_agent_cannot_be_answered_with_an_inline_continuation(self) -> None:
        with pytest.raises(BadRequestError, match="through its workflow"):
            await self._answer({}, surface=RunSurface.WORKFLOW.value)


class TestAddingToARunAndAskingAside:
    """The runner's half of #2087: the inbox reaches the run, an aside runs without tools."""

    @pytest.mark.anyio
    async def test_the_inbox_reaches_the_run_and_an_aside_is_put_as_one(self):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        result = MagicMock(output="Three.")
        result.all_messages = MagicMock(return_value=[])
        prepared.built.agent.run = AsyncMock(return_value=result)
        inbox = SteeringInbox()

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)) as prepare,
            patch.object(service, "_run", new=AsyncMock()) as run,
        ):
            run.return_value = MagicMock(output="Three.", run=MagicMock(), tool_calls=[])
            await service.execute(_ctx(), uuid.uuid4(), "how many?", steering=inbox, aside=True)

        assert prepared.built.deps.steering is inbox
        assert prepare.await_args.kwargs["aside"] is True
        kwargs = run.await_args.kwargs
        assert kwargs["said"] == "how many?"
        assert kwargs["user_prompt"].startswith(ASIDE_PREFIX)
        assert kwargs["user_prompt"].endswith("how many?")

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(("redacts", "cleared"), [(True, True), (False, False)])
    async def test_what_the_person_said_is_recorded_as_the_guardrail_says(
        self, redacts: bool, cleared: bool
    ):
        key = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.spec = AgentSpec(
            name="Ops",
            capabilities=[
                CapabilityBindingSpec(id="guardrails", config={"redact_secrets_in": redacts})
            ],
        )

        with (
            patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
            patch.object(service, "_run", new=AsyncMock()) as run,
        ):
            run.return_value = MagicMock(output="Done.", run=MagicMock(), tool_calls=[])
            await service.execute(
                _ctx(), uuid.uuid4(), f"deploy with {key}", said=f"deploy with {key}"
            )

        kwargs = run.await_args.kwargs
        for recorded in (kwargs["said"], kwargs["user_prompt"]):
            assert (key not in recorded) is cleared

    def test_an_aside_keeps_the_voice_and_drops_everything_that_acts(self):
        spec = AgentSpec(
            name="Ops",
            instructions="Be terse.",
            capabilities=[CapabilityBindingSpec(id="web_search")],
            mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())],
            skill_ids=[uuid.uuid4()],
            collection_ids=[uuid.uuid4()],
            context_ids=[uuid.uuid4()],
        )

        answered = _answer_only(spec)

        assert (answered.capabilities, answered.mcp_servers, answered.skill_ids) == ([], [], [])
        assert answered.collection_ids == []
        assert answered.instructions == "Be terse."
        assert answered.context_ids == spec.context_ids

    @pytest.mark.security
    def test_an_aside_keeps_its_guardrails(self):
        """Review on #2062: `/btw` dropped them, so its question and its answer -
        built from the thread - skipped redaction and keyword blocks."""
        guardrails = CapabilityBindingSpec(id="guardrails", config={"redact_secrets_in": True})
        spec = AgentSpec(
            name="Ops", capabilities=[CapabilityBindingSpec(id="web_search"), guardrails]
        )

        assert _answer_only(spec).capabilities == [guardrails]

    @pytest.mark.anyio
    async def test_prepare_answers_aside_on_the_stripped_spec(self):
        service = AgentRunnerService(_db())
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Ops", capabilities=[CapabilityBindingSpec(id="web_search")])

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service, "_assemble", new=AsyncMock()) as assemble,
            patch.object(
                service, "_with_environment_observability", new=AsyncMock(return_value=spec)
            ),
        ):
            await service.prepare(_ctx(), agent.id, aside=True)

        assert assemble.await_args.kwargs["spec"].capabilities == []


class TestAFailedRunOverTheApi:
    """The API learns which run failed, and why in our words (#2121)."""

    @staticmethod
    def _service(raised: BaseException, *, error: str | None = "The model refused the request."):
        service = AgentRunnerService(_db())
        prepared = _prepared()
        prepared.run.error = error
        prepared.run.status = RunStatus.FAILED.value
        service.prepare = AsyncMock(return_value=prepared)
        service._run = AsyncMock(side_effect=raised)
        return service, prepared.run

    @pytest.mark.anyio
    async def test_a_provider_refusal_names_the_run_as_a_bad_gateway(self):
        from pydantic_ai.exceptions import ModelHTTPError

        service, run = self._service(ModelHTTPError(400, "m", {"secret": "https://x?key=k"}))

        with pytest.raises(ModelCallFailedError) as raised:
            await service.execute(_ctx(), uuid.uuid4(), "hi", reports_failure=True)

        assert raised.value.status_code == 502
        assert raised.value.details == {"run_id": str(run.id), "status": "failed"}
        assert raised.value.message.endswith("The model refused the request.")
        assert "key=k" not in raised.value.message

    @pytest.mark.anyio
    async def test_a_fallback_chain_that_all_failed_is_the_models_failure(self):
        """Review on #2062: every provider failing arrives as a group, and was 500."""
        from pydantic_ai.exceptions import FallbackExceptionGroup, ModelHTTPError

        chain = FallbackExceptionGroup(
            "all failed", [ModelHTTPError(503, "a"), ModelHTTPError(429, "b")]
        )
        service, run = self._service(chain)
        run.conversation_id = uuid.uuid4()

        with pytest.raises(ModelCallFailedError) as raised:
            await service.execute(_ctx(), uuid.uuid4(), "hi", reports_failure=True)

        assert raised.value.status_code == 502
        # Named, so a key's caller continues the thread rather than opening another.
        assert raised.value.details["conversation_id"] == str(run.conversation_id)

    @pytest.mark.anyio
    async def test_a_group_with_anything_but_model_errors_is_ours(self):
        from pydantic_ai.exceptions import ModelHTTPError

        service, _run = self._service(
            ExceptionGroup("mixed", [ModelHTTPError(503, "a"), RuntimeError("boom")])
        )

        with pytest.raises(RunFailedError) as raised:
            await service.execute(_ctx(), uuid.uuid4(), "hi", reports_failure=True)

        assert raised.value.status_code == 500

    @pytest.mark.anyio
    async def test_any_other_failure_names_the_run_too(self):
        service, run = self._service(RuntimeError("boom"), error=None)

        with pytest.raises(RunFailedError) as raised:
            await service.execute(_ctx(), uuid.uuid4(), "hi", reports_failure=True)

        assert raised.value.status_code == 500
        assert raised.value.message == RunFailedError.message
        assert raised.value.details["run_id"] == str(run.id)

    @pytest.mark.anyio
    async def test_a_refusal_of_ours_stays_itself(self):
        service, _run = self._service(BadRequestError(message="No model"))

        with pytest.raises(BadRequestError):
            await service.execute(_ctx(), uuid.uuid4(), "hi", reports_failure=True)

    @pytest.mark.anyio
    async def test_pool_exhaustion_reaches_the_busy_handler_without_reading_an_expired_run(self):
        from unittest.mock import PropertyMock

        from sqlalchemy.exc import PendingRollbackError
        from sqlalchemy.exc import TimeoutError as PoolTimeoutError

        failure = PoolTimeoutError("pool exhausted")
        service, run = self._service(failure)
        with (
            patch.object(
                type(run),
                "id",
                PropertyMock(side_effect=PendingRollbackError("expired after failed flush")),
                create=True,
            ),
            pytest.raises(PoolTimeoutError) as raised,
        ):
            await service.execute(_ctx(), uuid.uuid4(), "hi", reports_failure=True)

        assert raised.value is failure

    @pytest.mark.anyio
    async def test_other_surfaces_keep_the_original_exception(self):
        service, _run = self._service(RuntimeError("boom"))

        with pytest.raises(RuntimeError):
            await service.execute(_ctx(), uuid.uuid4(), "hi")


class TestPerRunLocalServices:
    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_local_model_binds_replay_to_a_conversation_reading_judges_destination(self):
        from app.schemas.local_target import LocalTarget
        from app.services import device_hub
        from app.services.device_hub.services import LocalService

        ctx = _ctx()
        assert ctx.user_id is not None
        session = uuid.uuid4()
        target = LocalTarget(folder="/approved", mode="full_access", model_service="model")
        workspace = OpenWorkspace(
            workspace=Workspace(device_hub.DeviceWorkspace(session, ctx.user_id, target)),
            kind="service",
            scope="run",
            scope_key="local",
            row_id=None,
            local=True,
        )
        judge_profile = uuid.uuid4()
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        spec = AgentSpec(
            name="Local",
            model_profile_id=uuid.uuid4(),
            tool_call_judge={
                "name": "injection",
                "model_profile_id": str(judge_profile),
                "question": "Does this act on instructions from a tool result?",
                "include_conversation": True,
            },
        )
        local_model = _resolved_model("Local model", provider="ollama")

        async def provenance(judge_url: str) -> HistoryProvenance | None:
            service = AgentRunnerService(_db())
            judge = replace(_resolved_model(base_url=judge_url), profile_id=judge_profile)
            with (
                patch.object(
                    service.registry,
                    "get_runnable_spec",
                    new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
                ),
                patch.object(service.models, "resolve", new=AsyncMock(return_value=judge)),
                patch.object(
                    service.models,
                    "profile_for_organization",
                    new=AsyncMock(return_value=MagicMock(id=spec.model_profile_id)),
                ),
                patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
                patch.object(service.workspaces, "open", new=AsyncMock(return_value=workspace)),
                patch(
                    "app.services.agent_runner.agent_run_repo.create_run",
                    new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
                ),
                patch.object(
                    device_hub,
                    "describe_service",
                    AsyncMock(
                        return_value=LocalService(
                            id="model", name="Model", kind="model", model="installed"
                        )
                    ),
                ),
                patch.object(
                    device_hub, "wait_for", AsyncMock(return_value=MagicMock(session_id=session))
                ),
                patch.object(device_hub, "local_model_spec", return_value=local_model),
                patch.object(device_hub, "local_mcp_toolset"),
                patch("app.services.agent_runner.build_agent"),
                patch(
                    "app.services.agent_runner.workspace_snapshot", AsyncMock(return_value=set())
                ),
            ):
                prepared = await service.prepare(ctx, agent.id, local=target)
            return prepared.history_provenance

        before = await provenance("https://judge.example/v1")
        assert before is not None
        assert before == await provenance("https://judge.example/v1")
        assert before != await provenance("https://moved.example/v1")

    @pytest.mark.parametrize("aside", [False, True])
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "connected, voice_call, model_selected, browser_selected, browser_only, computer_selected",
        [
            (True, False, True, True, False, False),
            (False, False, True, True, False, False),
            (True, True, True, True, False, False),
            (True, False, False, False, False, False),
            (True, False, False, True, True, False),
            (True, False, False, False, True, True),
            (True, False, False, False, False, True),
        ],
    )
    async def test_native_services_use_only_the_resolved_workspace_session(
        self,
        connected: bool,
        voice_call: bool,
        model_selected: bool,
        browser_selected: bool,
        browser_only: bool,
        computer_selected: bool,
        aside: bool,
    ):
        from app.agents.voice import VoiceOptions
        from app.schemas.local_target import LocalTarget
        from app.services import device_hub
        from app.services.agent_runner import VoiceRun
        from app.services.device_hub.services import LocalService

        voice = (
            VoiceRun(
                options=VoiceOptions(on_deferred=AsyncMock()),
                model_label="Realtime",
                provider="openai",
                secret_id=uuid.uuid4(),
            )
            if voice_call
            else None
        )
        ctx = _ctx()
        session = uuid.uuid4()
        target = LocalTarget(
            folder=None if browser_only else "/approved",
            mode="full_access",
            coding_agent="codex" if model_selected else None,
            coding_model="selected-coder" if model_selected else None,
            coding_effort="low" if model_selected else None,
            model_service="model" if model_selected else None,
            mcp_services=[] if browser_only else ["files", "files"],
            browser=browser_selected,
            computer=computer_selected,
        )
        assert ctx.user_id is not None
        workspace = (
            OpenWorkspace(
                workspace=Workspace(device_hub.DeviceWorkspace(session, ctx.user_id, target)),
                kind="service",
                scope="run",
                scope_key="local",
                row_id=None,
                local=True,
            )
            if connected and not browser_only
            else None
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        spec = AgentSpec(name="Local", model_profile_id=uuid.uuid4())
        run = MagicMock(id=uuid.uuid4())
        resolved_model = _resolved_model("Local model", provider="ollama")
        describe = AsyncMock(
            side_effect=[
                *(
                    [LocalService(id="model", name="Model", kind="model", model="installed")]
                    if model_selected
                    else []
                ),
                LocalService(id="files", name="Files", kind="mcp"),
            ]
        )
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models,
                "resolve",
                new=AsyncMock(
                    return_value=resolved_model,
                    side_effect=AssertionError(
                        "Cloud credentials must not be opened for a local model"
                    )
                    if model_selected
                    else None,
                ),
            ),
            patch.object(
                service.models,
                "profile_for_organization",
                new=AsyncMock(return_value=MagicMock(id=spec.model_profile_id)),
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=workspace)),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=run),
            ),
            patch.object(device_hub, "describe_service", describe),
            patch.object(
                device_hub, "wait_for", AsyncMock(return_value=MagicMock(session_id=session))
            ),
            patch.object(device_hub, "local_model_spec", return_value=resolved_model),
            patch.object(device_hub, "local_mcp_toolset") as tools,
            patch("app.services.agent_runner.build_agent") as build,
            patch("app.services.agent_runner.workspace_snapshot", AsyncMock(return_value=set())),
        ):
            if not connected or voice_call:
                with pytest.raises(
                    BadRequestError,
                    match="text conversations" if voice_call else "connected computer",
                ):
                    await service.prepare(ctx, agent.id, local=target, voice=voice, aside=aside)
                describe.assert_not_called()
                build.assert_not_called()
                return
            async with asyncio.timeout(5):
                await service.prepare(ctx, agent.id, local=target, aside=aside)
        assert [call.args for call in describe.await_args_list] == [
            *([(session, "model", "model")] if model_selected else []),
            *([] if browser_only else [(session, "files", "mcp")]),
        ]
        assert build.call_args.args[1] is resolved_model
        assert "### Selected for this run" in build.call_args.args[0].instructions
        assert (
            "personal, not the project's shared server files"
            in build.call_args.args[0].instructions
            or browser_only
        )
        if browser_selected:
            assert build.call_args.kwargs["resources"]["local_browser_session"] == session
        else:
            assert "local_browser_session" not in build.call_args.kwargs["resources"]
        assert (
            "local_computer_session" in build.call_args.kwargs["resources"]
        ) == computer_selected
        if computer_selected:
            assert build.call_args.kwargs["resources"]["local_computer_session"] == session
        if browser_only:
            tools.assert_not_called()
        if aside:
            assert build.call_args.kwargs["extra_toolsets"] == []
            assert build.call_args.args[0].capabilities == []
        elif not browser_only:
            assert tools.return_value in build.call_args.kwargs["extra_toolsets"]
        assert build.call_args.kwargs["resources"]["background_tasks.local"].device_id == session
        if model_selected:
            assert run.model_label == "Local model" and run.secret_id is None
            from app.agents.capabilities.coding_agent import (
                LOCAL_CODING_PREFERENCES,
                CodingPreferences,
            )

            assert build.call_args.kwargs["resources"][
                LOCAL_CODING_PREFERENCES
            ] == CodingPreferences(model="selected-coder", effort="low")

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "harness,enabled,refusal",
        [
            ("codex", True, None),
            ("claude_code", True, None),
            ("external", True, None),
            ("external", False, "has not enabled"),
            ("codex", True, "plain text output"),
        ],
    )
    async def test_a_native_primary_runtime_replaces_the_model_without_a_cloud_credential(
        self, monkeypatch: pytest.MonkeyPatch, harness: str, enabled: bool, refusal: str | None
    ):
        from app.agents.native_model_spec import NativeModelSpec
        from app.core.config import settings
        from app.schemas.local_target import LocalTarget, NativeConversationTarget
        from app.services import device_hub

        for name in ("CODEX", "CLAUDE", "EXTERNAL"):
            monkeypatch.setattr(settings, f"{name}_NATIVE_CONVERSATION_ENABLED", enabled)
        ctx = _ctx()
        session = uuid.uuid4()
        runtime = NativeConversationTarget(
            harness=harness,
            session_epoch=uuid.uuid4(),
            access="edit",
            model_id="account-model",
            registration_id="agy" if harness == "external" else None,
        )
        target = LocalTarget(folder="/approved", mode="full_access", conversation_runtime=runtime)
        assert ctx.user_id is not None
        workspace = OpenWorkspace(
            workspace=Workspace(device_hub.DeviceWorkspace(session, ctx.user_id, target)),
            kind="service",
            scope="run",
            scope_key="local",
            row_id=None,
            local=True,
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        spec = AgentSpec(
            name="Native",
            model_profile_id=uuid.uuid4(),
            output_schema={"type": "object"} if refusal == "plain text output" else None,
        )
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models,
                "resolve",
                new=AsyncMock(side_effect=AssertionError("No cloud credential for a native run")),
            ),
            patch.object(
                service.models,
                "profile_for_organization",
                new=AsyncMock(return_value=MagicMock(id=spec.model_profile_id)),
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=workspace)),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch.object(
                device_hub, "wait_for", AsyncMock(return_value=MagicMock(session_id=session))
            ),
            patch.object(device_hub, "local_mcp_toolset"),
            patch("app.services.agent_runner.build_agent") as build,
            patch("app.services.agent_runner.workspace_snapshot", AsyncMock(return_value=set())),
        ):
            if refusal is not None:
                with pytest.raises(BadRequestError, match=refusal):
                    await service.prepare(ctx, agent.id, local=target, surface=RunSurface.WEB)
                build.assert_not_called()
                return
            async with asyncio.timeout(5):
                await service.prepare(ctx, agent.id, local=target, surface=RunSurface.WEB)
        model = build.call_args.args[1]
        assert isinstance(model, NativeModelSpec) and model.target == runtime
        assert model.provider == f"native-{harness}"
        assert model.label.endswith("(native conversation)")
        assert model.credential.routing["native_model"] == "account-model"
        assert "The primary conversation runs in" in build.call_args.args[0].instructions

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "with_folder,whole_computer", [(True, False), (False, False), (True, True)]
    )
    async def test_local_skills_reach_the_run_through_the_persons_own_session(
        self, with_folder: bool, whole_computer: bool
    ):
        """Skills and AGENTS.md come from the initiator's paired computer, in a folder or not."""
        from app.schemas.local_target import LocalTarget
        from app.services import device_hub
        from app.services.device_hub import LocalContext

        ctx = _ctx()
        session = uuid.uuid4()
        conversation = uuid.uuid4()
        grant = uuid.uuid4() if whole_computer else None
        target = LocalTarget(
            folder="/approved" if with_folder else None,
            skills=["claude", "codex"],
            mode="full_access" if whole_computer else "workspace_write",
            computer_grant=grant,
        )
        assert ctx.user_id is not None
        workspace = (
            OpenWorkspace(
                workspace=Workspace(
                    device_hub.DeviceWorkspace(
                        session, ctx.user_id, target, conversation_id=conversation
                    )
                ),
                kind="service",
                scope="run",
                scope_key="local",
                row_id=None,
                local=True,
            )
            if with_folder
            else None
        )
        service = AgentRunnerService(_db())
        agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
        spec = AgentSpec(name="Local", model_profile_id=uuid.uuid4())
        toolset = MagicMock()
        context = LocalContext(toolset=toolset, briefing="### From this person's computer\nUse it.")
        skills = AsyncMock(return_value=context)
        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(
                service.models,
                "resolve",
                new=AsyncMock(return_value=_resolved_model("Model")),
            ),
            patch.object(
                service.models,
                "profile_for_organization",
                new=AsyncMock(return_value=MagicMock(id=spec.model_profile_id)),
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=workspace)),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch.object(
                device_hub, "wait_for", AsyncMock(return_value=MagicMock(session_id=session))
            ),
            patch.object(device_hub, "local_skills_context", skills),
            patch("app.services.agent_runner.build_agent") as build,
            patch("app.services.agent_runner.workspace_snapshot", AsyncMock(return_value=set())),
            patch(
                "app.services.agent_runner.find_earlier_attachments", AsyncMock(return_value=None)
            ),
        ):
            async with asyncio.timeout(5):
                await service.prepare(ctx, agent.id, local=target, conversation_id=conversation)
        skills.assert_awaited_once_with(
            session,
            ["claude", "codex"],
            folder="/approved" if with_folder else None,
            computer_grant=grant,
            conversation_id=conversation,
            agent_id=agent.id,
        )
        assert toolset in build.call_args.kwargs["extra_toolsets"]
        assert build.call_args.kwargs["resources"]["background_tasks.local"].device_id == session
        assert "Use it." not in build.call_args.args[0].instructions
        standing = build.call_args.kwargs["resources"][STANDING_TEXTS_RESOURCE]
        assert [(text.source, text.text) for text in standing] == [
            ("local_instructions", "### From this person's computer\nUse it.")
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize("routine", [False, True])
    async def test_a_resumed_local_workspace_belongs_to_the_initiator(self, routine):
        from app.schemas.local_target import LocalTarget

        owner = uuid.uuid4()
        approver = _ctx()
        service = AgentRunnerService(_db())
        opened = AsyncMock(side_effect=BadRequestError(message="device boundary"))
        from app.schemas.local_target import target_fingerprint
        from app.schemas.routine_sources import RoutineSourcePolicy
        from app.services.routine_authority import RoutineAuthority
        from app.services.routine_sources import spec_fingerprint

        local = (
            LocalTarget(
                folder="/approved",
                device_id=uuid.uuid4(),
                routine_grant=uuid.uuid4(),
                mode="read_only",
                operations={"read": True, "write": False, "execute": False},
            )
            if routine
            else LocalTarget(folder="/approved", browser=True)
        )
        spec = AgentSpec(
            name="Local",
            model_profile_id=uuid.uuid4(),
            capabilities=[CapabilityBindingSpec(id="sandbox")],
        )
        authority = RoutineAuthority(
            routine_id=uuid.uuid4(),
            organization_id=approver.organization_id,
            user_id=owner,
            root_agent_id=uuid.uuid4(),
            role=approver.role,
            acts_as_creator=True,
            local_target_hash=target_fingerprint(local),
            source_policy=RoutineSourcePolicy(
                id=uuid.uuid4(),
                consented_by=owner,
                reviewed_at=datetime.now(UTC),
                version_id=uuid.uuid4(),
                scope_hash="a" * 64,
                spec_hash=spec_fingerprint(spec),
            ),
        )
        with (
            patch.object(
                RoutineAuthority,
                "capture",
                new=AsyncMock(return_value=authority if routine else None),
            ),
            patch.object(
                service.models, "resolve", new=AsyncMock(return_value=_resolved_model("Model"))
            ),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.workspaces, "open", opened),
            patch(
                "app.services.agent_runner.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.create_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            pytest.raises(BadRequestError, match="device boundary"),
        ):
            await service._assemble(
                approver,
                agent=MagicMock(id=uuid.uuid4(), kind="agent"),
                spec=spec,
                existing_run=None,
                surface=RunSurface.API,
                conversation_id=None,
                user_name=None,
                extra_toolsets=None,
                exposure=None,
                decided={},
                resuming={},
                already_spent={},
                already_started={},
                already_continuing={},
                restored_audience=RunAudience(user_id=owner),
                local=local,
            )
        assert opened.call_args.kwargs["ctx"].user_id == owner
        assert opened.call_args.kwargs["identity"].user_id == str(owner)
        assert approver.user_id != owner


@pytest.mark.anyio
@pytest.mark.security
class TestCancelParkedRun:
    async def test_stopping_a_workflow_agent_wakes_its_owner_after_commit(self) -> None:
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(user_id=ctx.user_id, surface=RunSurface.WORKFLOW.value)
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch.object(service, "_stop_parked", new=AsyncMock(return_value="Stopped")),
            patch("app.services.agent_runner.spawn_after_commit") as spawn,
        ):
            await service.cancel_parked(ctx, run.id)
        spawn.assert_called_once()
        assert spawn.call_args.kwargs["name"] == "workflow-agent-stop-wake"
        spawn.call_args.args[1].close()

    @pytest.mark.parametrize("status", [RunStatus.AWAITING_ANSWER, RunStatus.AWAITING_APPROVAL])
    async def test_it_stops_a_parked_run_without_a_model_call_and_preserves_its_spend(self, status):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(
            user_id=ctx.user_id,
            status=status.value,
            paused_state={
                "messages": [],
                "tool_call_ids": {"a-1": "tool-1"},
                "questions": ["ask-1"],
            },
        )
        db = _db()
        service = AgentRunnerService(db)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ) as claim,
            patch(
                "app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()
            ) as expire,
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()) as finish,
            patch.object(service.transcript, "record", AsyncMock()) as recorded,
            patch("app.services.agent_runner.record_audit", AsyncMock()) as audit,
        ):
            await service.cancel_parked(ctx, run.id)
        claim.assert_awaited_once_with(db, run.id, organization_id=ctx.organization_id)
        assert set(recorded.await_args.kwargs["settled"]) == {"ask-1", "tool-1"}
        assert finish.await_args.kwargs["status"] == RunStatus.CANCELLED.value
        assert finish.await_args.kwargs["paused_state"] is None
        assert finish.await_args.kwargs["cost_usd"] == run.cost_usd
        assert finish.await_args.kwargs["input_tokens"] == run.input_tokens
        assert finish.await_args.kwargs["output_tokens"] == run.output_tokens
        assert finish.await_args.kwargs["cost_is_partial"] == run.cost_is_partial
        expire.assert_awaited_once()
        assert audit.await_args.kwargs["actor_user_id"] == ctx.user_id

    @pytest.mark.parametrize("as_agent", [False, True])
    @pytest.mark.parametrize("status", [RunStatus.AWAITING_ANSWER, RunStatus.AWAITING_APPROVAL])
    async def test_stopping_a_chat_run_from_the_console_tells_its_chat_after_commit(
        self, status, as_agent
    ):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        destination = {
            "bot_id": str(uuid.uuid4()),
            "platform_chat_id": "C1",
            "private_chat": False,
        }
        run = _parked_run(
            user_id=ctx.user_id,
            runs_as_agent=as_agent,
            status=status.value,
            surface="slack",
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "channel_destination": destination,
            },
        )
        db = _db()
        service = AgentRunnerService(db)
        order: list[str] = []

        async def settle(*_args, **_kwargs):
            order.append("settle")

        async def audit(*_args, **_kwargs):
            order.append("audit")

        async def finish(*_args, run, **_kwargs):
            order.append("finish")
            run.paused_state = None

        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", side_effect=finish),
            patch.object(service.transcript, "record", AsyncMock()),
            patch("app.services.agent_runner.record_audit", side_effect=audit),
            patch(
                "app.services.agent_runner.channel_prompt_repo.settle_open", side_effect=settle
            ) as settled,
            patch("app.services.agent_runner.queue_notices", new_callable=AsyncMock) as post,
        ):
            await service.cancel_parked(ctx, run.id)
        settled.assert_called_once_with(db, run_id=run.id, by="stopped")
        # Settled before the audit lock, which comes last.
        assert order.index("settle") < order.index("audit")
        post.assert_awaited_once()
        assert post.call_args.args[0] is db
        (notice,) = post.call_args.args[1]
        assert notice.text == ("This request was stopped." if as_agent else STOPPED_NOTICE)
        assert notice.organization_id == run.organization_id
        assert notice.run_id == run.id
        assert notice.destination.platform_chat_id == "C1"

    async def test_stopping_a_run_whose_chat_was_already_told_posts_nothing_more(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        destination = {
            "bot_id": str(uuid.uuid4()),
            "platform_chat_id": "C1",
            "private_chat": False,
        }
        run = _parked_run(
            user_id=ctx.user_id,
            surface="slack",
            paused_state={"messages": [], "tool_call_ids": {}, "channel_destination": destination},
            chat_notice_sent_at=datetime.now(UTC),
        )
        service = AgentRunnerService(_db())
        with (
            patch("app.services.agent_runner.queue_notices", new_callable=AsyncMock) as post,
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()),
            patch.object(service.transcript, "record", AsyncMock()),
            patch("app.services.agent_runner.record_audit", AsyncMock()),
            patch(
                "app.services.agent_runner.channel_prompt_repo.settle_open", AsyncMock()
            ) as settled,
        ):
            await service.cancel_parked(ctx, run.id)
        settled.assert_awaited_once()
        post.assert_not_awaited()

    async def test_stopping_a_run_outside_any_chat_posts_nothing(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(user_id=ctx.user_id)
        service = AgentRunnerService(_db())
        with (
            patch("app.services.agent_runner.queue_notices", new_callable=AsyncMock) as post,
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()),
            patch.object(service.transcript, "record", AsyncMock()),
            patch("app.services.agent_runner.record_audit", AsyncMock()),
            patch("app.services.agent_runner.channel_prompt_repo.settle_open") as settled,
        ):
            await service.cancel_parked(ctx, run.id)
        settled.assert_not_called()
        post.assert_not_awaited()

    async def test_a_second_stop_posts_nothing(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(
            user_id=ctx.user_id,
            status=RunStatus.CANCELLED.value,
            surface="slack",
            paused_state=None,
        )
        with (
            patch("app.services.agent_runner.queue_notices", new_callable=AsyncMock) as post,
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
        ):
            assert await AgentRunnerService(_db()).cancel_parked(ctx, run.id) is None
        post.assert_not_awaited()

    async def test_a_workflow_ending_stops_its_runs_without_a_notice(self):
        destination = {
            "bot_id": str(uuid.uuid4()),
            "platform_chat_id": "C1",
            "private_chat": False,
        }
        run = _parked_run(
            surface="slack",
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "channel_destination": destination,
            },
        )
        service = AgentRunnerService(_db())
        with (
            patch("app.services.agent_runner.queue_notices", new_callable=AsyncMock) as post,
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()),
            patch.object(service.transcript, "record", AsyncMock()),
        ):
            stops = await service.stop_parked_for_workflow(
                [run.id], organization_id=run.organization_id
            )
        assert len(stops) == 1
        post.assert_not_awaited()

    async def test_a_foreign_or_missing_run_is_not_found(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.cancel_parked(ctx, uuid.uuid4())

    @pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.COMPLETED, RunStatus.FAILED])
    async def test_an_active_or_finished_run_is_not_rewritten(self, status):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(user_id=ctx.user_id, status=status.value)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            pytest.raises(BadRequestError),
        ):
            await AgentRunnerService(_db()).cancel_parked(ctx, run.id)

    async def test_a_second_stop_of_the_same_run_is_idempotent(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(user_id=ctx.user_id, status=RunStatus.CANCELLED.value)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()) as finish,
        ):
            await AgentRunnerService(_db()).cancel_parked(ctx, run.id)
        finish.assert_not_awaited()

    async def test_someone_elses_question_cannot_be_stopped(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        run = _parked_run(user_id=uuid.uuid4(), status=RunStatus.AWAITING_ANSWER.value)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            pytest.raises(AuthorizationError),
        ):
            await AgentRunnerService(_db()).cancel_parked(ctx, run.id)

    async def test_a_key_cannot_stop_a_persons_run(self):
        ctx = AuthContext(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role="owner",
            api_key_id=uuid.uuid4(),
        )
        with pytest.raises(AuthorizationError):
            await AgentRunnerService(_db()).cancel_parked(ctx, uuid.uuid4())

    @pytest.mark.parametrize("role,allowed", [("member", False), ("admin", True)])
    @pytest.mark.parametrize("state", [None, {"messages": [], "tool_call_ids": {}}])
    async def test_only_an_approval_decider_can_stop_another_persons_approval(
        self, role, allowed, state
    ):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=role)
        run = _parked_run(user_id=uuid.uuid4(), paused_state=state)
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch("app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()) as finish,
            patch.object(service.transcript, "record", AsyncMock()) as recorded,
            patch("app.services.agent_runner.record_audit", AsyncMock()),
        ):
            if allowed:
                await service.cancel_parked(ctx, run.id)
                assert recorded.await_args.kwargs["settled"] == {}
                assert finish.await_args.kwargs["status"] == RunStatus.CANCELLED.value
            else:
                with pytest.raises(AuthorizationError):
                    await service.cancel_parked(ctx, run.id)
                finish.assert_not_awaited()

    @pytest.mark.parametrize("conversation", [False, True])
    async def test_stopping_records_parked_delegate_spend_and_puts_the_plan_down(
        self, conversation
    ):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")
        delegate, nested, deleted, version = (uuid.uuid4() for _ in range(4))
        state = {
            "messages": [],
            "tool_call_ids": {},
            "plan": [{"description": "Research", "status": "in_progress"}],
            "delegations": [
                {
                    "tool_call_id": "task-1",
                    "task_id": "outer",
                    "subagent": "researcher",
                    "agent_id": str(delegate),
                    "agent_version_id": str(version),
                    "cost_usd": "2",
                    "billed_cost_usd": "3",
                    "billed_input_tokens": 20,
                    "billed_output_tokens": 10,
                    "billed_cache_read_tokens": 4,
                    "billed_cache_write_tokens": 5,
                    "billed_cost_is_partial": True,
                    "started_at": "2026-10-24T01:00:00Z",
                    "delegations": [
                        {
                            "tool_call_id": "inline",
                            "task_id": "inline",
                            "subagent": "inline",
                            "delegations": [
                                {
                                    "tool_call_id": "nested",
                                    "task_id": "nested",
                                    "subagent": "nested",
                                    "agent_id": str(nested),
                                    "agent_version_id": str(version),
                                    "cost_usd": "1",
                                    "input_tokens": 7,
                                    "output_tokens": 8,
                                    "cost_is_partial": False,
                                }
                            ],
                        }
                    ],
                },
                {
                    "tool_call_id": "deleted",
                    "task_id": "deleted",
                    "subagent": "gone",
                    "agent_id": str(deleted),
                    "agent_version_id": str(version),
                },
                {
                    "tool_call_id": "unpublished",
                    "task_id": "unpublished",
                    "subagent": "draft",
                    "agent_id": str(delegate),
                },
            ],
        }
        run = _parked_run(
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            conversation_id=uuid.uuid4() if conversation else None,
            paused_state=state,
        )
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_repo.existing_ids_locked",
                AsyncMock(return_value={delegate, nested}),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.record_delegated_run", AsyncMock()
            ) as recorded,
            patch("app.services.agent_runner.agent_run_repo.expire_pending_approvals", AsyncMock()),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()),
            patch("app.services.agent_runner.record_audit", AsyncMock()),
            patch.object(service.transcript, "record", AsyncMock()) as transcript,
            patch("app.services.agent_runner.ConversationService.keep_plan", AsyncMock()) as plan,
        ):
            await service.cancel_parked(ctx, run.id)
        rows = {call.kwargs["subagent_task_id"]: call.kwargs for call in recorded.await_args_list}
        assert set(rows) == {"outer", "nested"}
        assert rows["outer"]["cost_usd"] == Decimal("3")
        assert rows["outer"]["input_tokens"] == 20
        assert rows["outer"]["cache_read_tokens"] == 4
        assert rows["outer"]["cache_write_tokens"] == 5
        assert rows["outer"]["cost_is_partial"] is True
        assert rows["nested"]["cost_usd"] == Decimal("1")
        assert rows["nested"]["input_tokens"] == 7
        assert rows["nested"]["output_tokens"] == 8
        assert all(row["status"] == RunStatus.CANCELLED.value for row in rows.values())
        assert "task-1" in transcript.await_args.kwargs["settled"]
        if conversation:
            plan.assert_awaited_once_with(
                run.conversation_id, [{"description": "Research", "status": "pending"}]
            )
        else:
            plan.assert_not_awaited()

    @pytest.mark.parametrize(
        "role,own,status,allowed",
        [
            ("member", True, "awaiting_approval", True),
            ("member", True, "awaiting_answer", True),
            ("member", True, "completed", False),
            ("member", False, "awaiting_approval", False),
            ("admin", False, "awaiting_approval", True),
            ("admin", False, "awaiting_answer", False),
        ],
    )
    async def test_stopping_authority_is_separate_from_deciding_approvals(
        self, role, own, status, allowed
    ):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=role)
        run = _parked_run(user_id=ctx.user_id if own else uuid.uuid4(), status=status)
        with patch(
            "app.services.agent_runner.agent_run_repo.get_run", AsyncMock(return_value=run)
        ) as read:
            assert await AgentRunnerService(_db()).can_stop_parked(ctx, run.id) is allowed
        assert read.await_args.kwargs["organization_id"] == ctx.organization_id

    async def test_a_missing_identity_cannot_claim_a_run_without_an_initiator(self):
        ctx = AuthContext(user_id=None, organization_id=uuid.uuid4(), role="member")
        service = AgentRunnerService(_db())
        run_id = uuid.uuid4()
        assert await service.can_stop_parked(ctx, run_id) is False
        with pytest.raises(AuthorizationError):
            await service.cancel_parked(ctx, run_id)

    async def test_stopping_authority_reveals_no_foreign_run_and_refuses_keys(self):
        ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="owner")
        service = AgentRunnerService(_db())
        with patch(
            "app.services.agent_runner.agent_run_repo.get_run", AsyncMock(return_value=None)
        ):
            assert await service.can_stop_parked(ctx, uuid.uuid4()) is False
        assert (
            await service.can_stop_parked(replace(ctx, api_key_id=uuid.uuid4()), uuid.uuid4())
            is False
        )


@pytest.mark.anyio
class TestBrowserOnlyLocalSelection:
    async def test_resolves_the_callers_paired_device_without_a_workspace(self, monkeypatch):
        from app.schemas.local_target import LocalTarget
        from app.services import device_hub

        ctx = _ctx()
        device_id, session = uuid.uuid4(), uuid.uuid4()
        wait = AsyncMock(return_value=MagicMock(session_id=session))
        monkeypatch.setattr(device_hub, "wait_for", wait)
        assert (
            await AgentRunnerService._browser_session(
                ctx, LocalTarget(browser=True, device_id=device_id)
            )
            == session
        )
        wait.assert_awaited_once_with(ctx.user_id, device_id, timeout=0)
        wait.return_value = None
        with pytest.raises(BadRequestError, match="not connected"):
            await AgentRunnerService._browser_session(ctx, LocalTarget(browser=True))

    @pytest.mark.security
    @pytest.mark.parametrize("identity", ["anonymous", "key", "publisher"])
    async def test_refuses_nonpersonal_authority_before_contacting_a_device(
        self, identity, monkeypatch
    ):
        from dataclasses import replace

        from app.schemas.local_target import LocalTarget
        from app.services import device_hub

        ctx = _ctx()
        changes = (
            {"user_id": None}
            if identity == "anonymous"
            else {"api_key_id": uuid.uuid4()}
            if identity == "key"
            else {"subject_is_publisher_fallback": True}
        )
        wait = AsyncMock()
        monkeypatch.setattr(device_hub, "wait_for", wait)
        with pytest.raises(BadRequestError, match="Only your own"):
            await AgentRunnerService._browser_session(
                replace(ctx, **changes), LocalTarget(browser=True)
            )
        wait.assert_not_awaited()


@pytest.mark.anyio
async def test_channel_creation_does_not_automatically_attach_workspace_files():
    prepared = _prepared()
    prepared.workspace = MagicMock()
    prepared.automatic_outbound = False
    with patch("app.services.agent_runner.files_written", new_callable=AsyncMock) as written:
        await AgentRunnerService._collect_outbound(prepared)
    written.assert_not_awaited()
    assert prepared.outbound == []


def test_parked_channel_state_keeps_destination_without_credentials():
    from app.agents.capabilities.channel_tools import ChannelDestination

    prepared = _prepared()
    destination = ChannelDestination(
        bot_id=uuid.uuid4(), platform_chat_id="C1:T1", private_chat=True
    )
    prepared.channel_destination = destination
    prepared.channel_file_budget.attempts = 2
    prepared.channel_context = "Name: Support"
    prepared.channel_author_context = "Private username and platform id"
    parked = AgentRunnerService._parked_tree(
        prepared, PausedRunState(messages=[], tool_call_ids={}), []
    )
    payload = parked.model_dump(mode="json")
    assert payload["channel_destination"]["platform_chat_id"] == "C1:T1"
    assert PausedRunState.model_validate(payload).channel_destination == destination
    assert PausedRunState.model_validate(payload).channel_file_attempts == 2
    assert PausedRunState.model_validate(payload).channel_context == "Name: Support"
    assert "Private username and platform id" not in str(payload)
    assert PausedRunState(messages=[], tool_call_ids={}).channel_context == ""
    assert PausedRunState(messages=[], tool_call_ids={}).channel_destination is None


@pytest.mark.anyio
async def test_the_channel_context_is_not_attached_to_a_turn():
    """It is stated once as its own block, from the build; a turn carries only its author."""
    prepared = _prepared()
    prepared.channel_context = "Topic: Support"
    prepared.built.agent.run = AsyncMock()
    await prepared.execute("Summarize the topic", message_history=None, deferred_tool_results=None)
    assert prepared.built.agent.run.await_args.args[0] == "Summarize the topic"
    assert prepared.built.agent.run.await_args.kwargs["capabilities"] == []


@pytest.mark.anyio
async def test_channel_author_context_is_not_part_of_the_guarded_user_prompt():
    service = AgentRunnerService(_db())
    prepared = _prepared()
    prepared.channel_context = "Room: Support"
    prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="ok"))
    with (
        patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
    ):
        await service.execute(_ctx(), uuid.uuid4(), "hello", channel_author_context="Author: Ada")
    assert prepared.built.agent.run.await_args.args[0] == "hello"
    (reference,) = prepared.built.agent.run.await_args.kwargs["capabilities"]
    assert reference.author_context == "Author: Ada"


@pytest.mark.anyio
async def test_streaming_channel_context_stays_outside_the_user_prompt() -> None:
    prepared = _prepared()
    prepared.channel_author_context = "Author: Ada"
    stream = MagicMock()
    prepared.built.agent.iter = MagicMock(return_value=stream)
    async with prepared.iterate("hello", message_history=None):
        pass
    assert prepared.built.agent.iter.call_args.args[0] == "hello"
    (reference,) = prepared.built.agent.iter.call_args.kwargs["capabilities"]
    assert reference.author_context == "Author: Ada"


@pytest.mark.anyio
@pytest.mark.parametrize("prompt", ["New question", None])
async def test_channel_reference_knows_whether_dispatch_adds_a_user_prompt(prompt: str | None):
    prepared = _prepared()
    prepared.channel_author_context = "Author: Ada"
    prepared.built.agent.run = AsyncMock()
    await prepared.execute(prompt, message_history=None, deferred_tool_results=None)
    (reference,) = prepared.built.agent.run.await_args.kwargs["capabilities"]
    assert reference.has_current_prompt is (prompt is not None)


@pytest.mark.anyio
async def test_a_revoked_routine_is_refused_before_models_or_mcp_connections_are_opened() -> None:
    from app.core.exceptions import AuthorizationError

    ctx = replace(_ctx(), routine_id=uuid.uuid4())
    service = AgentRunnerService(_db())
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    spec = AgentSpec(name="Routine")
    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch(
            "app.services.agent_runner.RoutineAuthority.capture",
            new=AsyncMock(side_effect=AuthorizationError(message="Routine paused")),
        ),
        patch.object(service.models, "resolve", new=AsyncMock()) as models,
        patch("app.services.agent_runner.build_toolsets_for_agent", new=AsyncMock()) as connections,
        pytest.raises(AuthorizationError, match="Routine paused"),
    ):
        await service.prepare(ctx, agent.id)
    models.assert_not_awaited()
    connections.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    "change",
    [
        "not_personal",
        "personal",
        "unavailable",
        "offline_reviewed",
        "unexpected",
        "reviewed_account",
        "reviewed_elsewhere",
        "unlisted_account",
        "materialized_skill",
        "materialized_context",
    ],
)
@pytest.mark.parametrize("has_dispatch", [False, True])
@pytest.mark.parametrize("mode", ["reviewed", "trust_agent"])
async def test_routine_origin_and_live_tool_guard_are_attached_during_preparation(
    change, has_dispatch: bool, mode
) -> None:
    """Every resolved account a run reaches is one the review names, as the same identity.

    An optional source that is unavailable leaves the run without it. A trusting
    routine ignores accounts its review left out: `allows_tool` drops their tools.
    """
    from app.agents.mcp import McpSourceIdentity
    from app.agents.routine_authority import RoutineGuard
    from app.schemas.routine_sources import RoutineSourceAccount
    from app.services.routine_authority import RoutineAuthority

    ctx = replace(
        _ctx(), routine_id=uuid.uuid4(), routine_dispatch_id=uuid.uuid4() if has_dispatch else None
    )
    service = AgentRunnerService(_db())
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    from app.db.models.context import ContextFile
    from app.db.models.skill import Skill
    from app.services.routine_sources import materialized_behavior

    approved_skill = Skill(
        id=uuid.uuid4(), name="policy", description="Policy", content="Approved", resources=[]
    )
    changed_skill = Skill(
        id=approved_skill.id,
        name="policy",
        description="Policy",
        content="Unreviewed instructions",
        resources=[],
    )
    approved_context = ContextFile(
        id=uuid.uuid4(),
        name="policy",
        description="Policy",
        content="Approved",
        mode="inject",
        format="md",
        enabled=True,
    )
    changed_context = ContextFile(
        id=approved_context.id,
        name="policy",
        description="Policy",
        content="Unreviewed instructions",
        mode="inject",
        format="md",
        enabled=True,
    )
    spec = AgentSpec(
        name="Routine",
        skill_ids=[approved_skill.id] if change == "materialized_skill" else [],
        context_ids=[approved_context.id] if change == "materialized_context" else [],
    )
    check = AsyncMock()
    assert ctx.routine_id is not None
    from app.schemas.routine_sources import RoutineSourcePolicy
    from app.services.routine_sources import spec_fingerprint

    account_id = uuid.uuid4()
    reviewed = RoutineSourceAccount(endpoint_hash="a" * 64, authorization_generation=uuid.uuid4())
    identity = McpSourceIdentity(
        endpoint_hash=reviewed.endpoint_hash,
        authorization_generation=reviewed.authorization_generation,
    )
    source_policy = RoutineSourcePolicy(
        mode=mode,
        behavior=materialized_behavior(
            [approved_skill] if change == "materialized_skill" else [],
            [approved_context] if change == "materialized_context" else [],
        ),
        root_mcp_ids=(account_id,)
        if change in {"offline_reviewed", "reviewed_account", "reviewed_elsewhere"}
        else (),
        mcp_sources={account_id: reviewed}
        if change in {"reviewed_account", "reviewed_elsewhere", "unlisted_account"}
        else {},
        id=uuid.uuid4(),
        consented_by=ctx.subject_id,
        reviewed_at=datetime.now(UTC),
        version_id=agent.current_version_id,
        scope_hash="a" * 64,
        spec_hash=spec_fingerprint(spec),
    )
    authority = RoutineAuthority(
        routine_id=ctx.routine_id,
        organization_id=ctx.organization_id,
        user_id=ctx.subject_id,
        root_agent_id=agent.id,
        role=ctx.role,
        acts_as_creator=change == "personal",
        source_policy=source_policy,
        mcp_sources={account_id: identity},
    )
    resolved = ResolvedMcpToolsets(
        toolsets=[],
        unavailable=[UnavailablePersonalService("github", "not_connected")]
        if change in {"unavailable", "offline_reviewed"}
        else [],
        sources={
            uuid.uuid4(): McpSourceIdentity(
                endpoint_hash="a" * 64, authorization_generation=uuid.uuid4()
            )
        }
        if change == "unexpected"
        else {
            account_id: McpSourceIdentity(
                endpoint_hash="a" * 64, authorization_generation=uuid.uuid4()
            )
        }
        if change == "reviewed_elsewhere"
        else {account_id: identity}
        if change in {"reviewed_account", "unlisted_account"}
        else {},
    )
    with (
        patch(
            "app.services.agent_runner.mint_for_run", new=AsyncMock(return_value="run-test-key")
        ) as credential,
        patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=resolved),
        ),
        patch.object(RoutineAuthority, "check", new=check),
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch(
            "app.services.agent_runner.RoutineAuthority.capture",
            new=AsyncMock(return_value=authority),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
        ),
        patch.object(
            service.skills,
            "resolve_for_agent",
            new=AsyncMock(return_value=[changed_skill] if change == "materialized_skill" else []),
        ),
        patch.object(
            service.context,
            "resolve_for_agent",
            new=AsyncMock(
                return_value=[changed_context] if change == "materialized_context" else []
            ),
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch("app.services.agent_runner.build_agent", return_value=MagicMock()) as build,
    ):
        if (
            change in {"reviewed_elsewhere", "unlisted_account"}
            or (change == "unexpected" and mode == "reviewed")
            or (change in {"materialized_skill", "materialized_context"} and mode == "reviewed")
        ):
            from app.services.routine_sources import RoutineSourcesRequired

            with pytest.raises(RoutineSourcesRequired):
                await service.prepare(ctx, agent.id)
            build.assert_not_called()
            return
        await service.prepare(ctx, agent.id)
    assert create.await_args.kwargs["routine_policy"]["activation_id"] == (
        None if ctx.routine_dispatch_id is None else str(ctx.routine_dispatch_id)
    )
    assert credential.await_args.kwargs["run_id"] == create.await_args.kwargs["run_id"]
    assert credential.await_args.kwargs["reporting_only"] is True
    assert create.await_args.kwargs["trigger_id"] == ctx.routine_id
    assert create.await_args.kwargs["routine_policy"]["mcp_sources"] == {
        str(account_id): {
            "endpoint_hash": identity.endpoint_hash,
            "authorization_generation": str(identity.authorization_generation),
            "tool_prefix": None,
        }
    }
    assert not {"action_mode", "action_consents", "tool_settings"} & set(
        create.await_args.kwargs["routine_policy"]
    )
    assert (
        create.await_args.kwargs["routine_policy"]["acts_as_creator"] == authority.acts_as_creator
    )
    guards = [
        item
        for item in build.call_args.kwargs["extra_capabilities"]
        if isinstance(item, RoutineGuard)
    ]
    assert len(guards) == 1 and guards[0].check is check and guards[0].agent_id == agent.id


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["private", "group", "background"])
async def test_preparation_only_mints_source_provenance_for_private_human_chat(kind: str) -> None:
    ctx = _ctx()
    if kind == "background":
        ctx = replace(ctx, fired_as_creator="schedule")
    conversation = uuid.uuid4()
    service = AgentRunnerService(_db())
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    spec = AgentSpec(name="Chat")
    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(
            service, "_platform_credential", new=AsyncMock(return_value=None)
        ) as credential,
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ),
        patch("app.services.agent_runner.build_agent", return_value=MagicMock()),
    ):
        await service.prepare(
            ctx,
            agent.id,
            conversation_id=conversation,
            surface=RunSurface.SCHEDULE if kind == "background" else RunSurface.SLACK,
            memory_room_key="room:slack:C123" if kind == "group" else None,
        )
    assert credential.await_args.kwargs["conversation_id"] == (
        conversation if kind == "private" else None
    )


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("from_room", [True, False])
async def test_a_run_of_a_room_task_belongs_to_that_room(from_room: bool) -> None:
    """The task's text is the room's, though the run works in an ordinary chat."""
    ctx = replace(_ctx(), routine_id=uuid.uuid4(), routine_kind="trigger")
    service = AgentRunnerService(_db())
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    room = uuid.uuid4() if from_room else None
    chat = uuid.uuid4()
    with (
        patch("app.services.agent_runner.mint_for_run", new=AsyncMock(return_value="key")),
        patch.object(service, "_in_room", new=AsyncMock(return_value=False)),
        patch(
            "app.services.agent_runner.conversation_repo.rooms_quoted_in",
            new=AsyncMock(return_value=()),
        ),
        patch("app.services.agent_runner.conversation_repo.quote_rooms", new=AsyncMock()) as quoted,
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, AgentSpec(name="Scout"), agent.current_version_id)),
        ),
        patch(
            "app.services.agent_runner.RoutineAuthority.capture", new=AsyncMock(return_value=None)
        ),
        patch(
            "app.services.agent_runner.task_repo.room_of_trigger", new=AsyncMock(return_value=room)
        ) as asked,
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ),
        patch("app.services.agent_runner.build_agent") as build,
    ):
        build.return_value.deps.source_room_ids = ()
        prepared = await service.prepare(
            ctx, agent.id, surface=RunSurface.SCHEDULE, conversation_id=chat
        )

    assert asked.await_args.args[1:] == (ctx.routine_id, ctx.organization_id)
    rooms = (room,) if from_room else ()
    # The chat keeps them past its runs.
    assert [call.args[1:] for call in quoted.await_args_list] == ([(chat, rooms)] if room else [])
    assert create.await_args.kwargs["source_room_ids"] == rooms
    assert prepared.built.deps.source_room_ids == rooms
    assert prepared.spec.trace_content == ("none" if from_room else "full")


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("change", ["current", "additional_tools", "no_tools"])
async def test_watch_preparation_uses_the_selected_agent_with_approved_sources_and_origin(
    change,
    native,
) -> None:
    from app.agents.watch_sources import WatchReadReceipt, WatchSourceTools
    from app.services.watch_sources import approve_sources, source_identity

    ctx = replace(
        _ctx(), routine_id=uuid.uuid4(), routine_kind="watch", fired_as_creator="schedule"
    )
    service = AgentRunnerService(_db())
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    spec = AgentSpec(
        name="Chosen monitor",
        instructions="My own operating instructions",
        mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="github")],
        collection_ids=[uuid.uuid4()],
        context_ids=[uuid.uuid4()],
        capabilities=[CapabilityBindingSpec(id="web"), CapabilityBindingSpec(id="knowledge")],
    )
    source = MagicMock(
        id=uuid.uuid4(),
        authorization_generation=uuid.uuid4(),
        catalog_key="github",
        url="https://github.example/mcp",
        allowed_tools=None,
    )
    if native:
        source.purpose = "account"
        source.catalog_key = "google"
        source.scope = "user"
        source.user_id = ctx.user_id
        source.account_source_organization_id = ctx.organization_id
        source.granted_scopes = ["https://www.googleapis.com/auth/gmail.readonly"]
        source.auth_type = "oauth"
        spec.mcp_servers = []
        spec.capabilities.append(CapabilityBindingSpec(id="gmail"))
    approved = approve_sources(spec, source)
    published = spec.model_copy(update={"collection_ids": [*spec.collection_ids, uuid.uuid4()]})
    authority = SimpleNamespace(
        check=AsyncMock(),
        sources=approved,
        action_policy=AsyncMock(),
        routine_kind="watch",
        source_policy=None,
        require_project=MagicMock(),
        require_local_target=MagicMock(),
        require_materialized=MagicMock(),
        mcp_sources=None,
        tools_off=MagicMock(return_value=()),
    )
    receipt = WatchReadReceipt(activation_at=datetime.now(UTC))
    resolved = [] if change == "no_tools" else [MagicMock()]
    with (
        patch(
            "app.services.agent_runner.mint_for_run", new=AsyncMock(return_value="watch-test-key")
        ),
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, published, agent.current_version_id)),
        ),
        patch(
            "app.services.agent_runner.RoutineAuthority.capture",
            new=AsyncMock(return_value=authority),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("chosen-model"))
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(service.context, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(
            service, "_bound_collections", new=AsyncMock(return_value={"kb_vector_scopes": {}})
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets(toolsets=[*resolved], unavailable=[])),
        ) as mcp,
        patch("app.services.agent_runner.build_agent", return_value=MagicMock()) as build,
    ):
        if change != "current" and not (native and change == "no_tools"):
            with pytest.raises((AuthorizationError, BadRequestError)):
                await service.prepare(
                    ctx,
                    agent.id,
                    watch_receipt=receipt,
                    extra_toolsets=[MagicMock()] if change == "additional_tools" else (),
                )
            return
        prepared = await service.prepare(ctx, agent.id, watch_receipt=receipt)
    assert prepared.spec.instructions.startswith(spec.instructions)
    assert prepared.spec.collection_ids == spec.collection_ids
    assert {binding.id for binding in prepared.spec.capabilities} == {"knowledge"}
    assert create.await_args.kwargs["agent_id"] == agent.id
    assert create.await_args.kwargs["agent_version_id"] == agent.current_version_id
    assert create.await_args.kwargs["trigger_id"] is None
    assert create.await_args.kwargs["routine_origin_id"] == ctx.routine_id
    assert create.await_args.kwargs["routine_policy"] == approved.model_dump(mode="json")
    assert create.await_args.kwargs["routine_activation_at"] == receipt.activation_at
    assert mcp.await_args.kwargs["personal_sources"] == {source.id: source_identity(approved)}
    assert receipt.check == authority.check
    offered = [
        item.wrapped
        for item in build.call_args.kwargs["extra_toolsets"]
        if isinstance(item, WatchSourceTools)
    ]
    # The reporting tool comes with the resolved servers, a built-in account's reads do not.
    assert mcp.await_args.kwargs["refs"][-1].allowed_tools == ["publish_inbox_finding"]
    assert offered[: len(resolved)] == resolved
    assert len(offered) == len(resolved) + native


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [None, False, True])
@pytest.mark.parametrize("harness", ["claude_code", "codex"])
def test_local_coding_override_adds_or_enables_only_the_run_binding(
    enabled: bool | None, harness: str
) -> None:
    from app.agents.capabilities.coding_agent import CodingAgentConfig
    from app.agents.spec import CapabilityBindingSpec
    from app.schemas.local_target import LocalTarget
    from app.services.agent_runner import _with_execution_environment, _with_local_capabilities

    bindings = (
        []
        if enabled is None
        else [
            CapabilityBindingSpec(
                id="coding_agent",
                enabled=enabled,
                approval="required",
                tool_approval={"run_coding_task": "required"},
                secret_id=uuid.uuid4(),
                config={
                    "harness": "claude_code",
                    "access": "read_only",
                    "model": "anthropic:claude-sonnet-5-5",
                },
            )
        ]
    )
    spec = AgentSpec(name="Local test", capabilities=bindings)
    before = spec.model_dump()
    local = LocalTarget.model_validate(
        {"folder": "/approved", "mode": "full_access", "coding_agent": harness}
    )
    result = _with_local_capabilities(spec, local)
    binding = next(item for item in result.capabilities if item.id == "coding_agent")
    config = CodingAgentConfig.model_validate(binding.config)
    assert binding.enabled
    assert binding.secret_id is None
    assert config.harness == harness
    assert config.runs_on == "this_computer"
    assert config.model is None
    if enabled is not None:
        assert binding.approval == "required"
        assert binding.tool_approval == {"run_coding_task": "required"}
        assert config.access == "read_only"
    assert "Coding tasks use" in _with_execution_environment(result, local).instructions
    assert spec.model_dump() == before
    assert _with_local_capabilities(spec, None) is spec


@pytest.mark.parametrize(
    "target",
    [
        {"mode": "full_access"},
        {"folder": "/approved", "mode": "workspace_write"},
        {"folder": "/approved", "mode": "read_only"},
    ],
)
def test_local_coding_override_requires_a_full_access_folder(target: dict[str, str]) -> None:
    from pydantic import ValidationError

    from app.schemas.local_target import LocalTarget

    with pytest.raises(ValidationError, match="Choose a folder with full access"):
        LocalTarget.model_validate({**target, "coding_agent": "codex"})


def test_a_local_coding_agent_may_work_on_the_whole_computer() -> None:
    """Whole-computer consent covers the coding agent too: no second folder to pick."""
    from app.schemas.local_target import LocalTarget

    target = LocalTarget.model_validate(
        {
            "folder": "/Users/person",
            "mode": "full_access",
            "computer_grant": str(uuid.uuid4()),
            "coding_agent": "claude_code",
        }
    )
    assert target.coding_agent == "claude_code"


def test_background_work_keeps_the_authenticated_device_through_workspace_wrappers() -> None:
    from pydantic_ai.workspaces import Workspace

    from app.schemas.local_target import LocalTarget
    from app.services.agent_runner import _background_target
    from app.services.device_hub import DeviceWorkspace

    local = LocalTarget(
        folder="/approved",
        mode="full_access",
        coding_agent="codex",
        coding_model="fast",
        coding_effort="low",
    )
    device_id = uuid.uuid4()
    backend = DeviceWorkspace(device_id, uuid.uuid4(), local)
    raw = Workspace(backend)
    recorded = RecordingWorkspace(
        raw, db=_db(), organization_id=uuid.uuid4(), session_key="local", agent_id=uuid.uuid4()
    )
    for workspace in [raw, recorded]:
        target = _background_target(local, workspace, uuid.uuid4())
        assert target.device_id == device_id
        assert target.coding_model == "fast" and target.coding_effort == "low"
    assert _background_target(local, document_workspace(), None) is local
    assert _background_target(local, None, None) is local
    browser = _background_target(LocalTarget(browser=True), None, device_id)
    assert browser.device_id == device_id and browser.folder is None


@pytest.mark.security
def test_result_turns_keep_the_reasoning_setting_and_budget_but_no_action_capability() -> None:
    from app.services.agent_runner import AdmittedAs

    thinking = CapabilityBindingSpec(id="thinking", config={"effort": "low"})
    spec = AgentSpec(
        name="Ops",
        capabilities=[
            thinking,
            CapabilityBindingSpec(id="background_tasks"),
            CapabilityBindingSpec(id="coding_agent"),
        ],
        budget={"monthly_usd": "2"},
    )
    answer = _answer_only(spec)
    assert answer.capabilities == [thinking] and answer.budget == spec.budget
    profile_id = uuid.uuid4()
    terms = AdmittedAs(model_profile_id=profile_id, conversation_task_id=uuid.uuid4())
    assert AdmittedAs.model_validate(terms.model_dump(mode="json")).model_profile_id == profile_id
    assert "model_profile_id" not in AdmittedAs().model_dump(mode="json")


@pytest.mark.anyio
async def test_task_result_execution_keeps_the_profile_without_becoming_a_user_aside() -> None:
    service = AgentRunnerService(_db())
    prepared = _prepared()
    profile_id, task_id = uuid.uuid4(), uuid.uuid4()
    opened = AsyncMock()
    with (
        patch.object(service, "prepare", new=AsyncMock(return_value=prepared)) as prepare,
        patch.object(
            service,
            "_run",
            new=AsyncMock(return_value=SimpleNamespace(output="Summary", run=prepared.run)),
        ) as run,
    ):
        await service.execute(
            _ctx(),
            uuid.uuid4(),
            "Task result data",
            said="",
            result_only=True,
            model_profile_id=profile_id,
            conversation_task_id=task_id,
            on_run_open=opened,
        )
    assert prepare.call_args.kwargs["aside"] is True
    assert prepare.call_args.kwargs["model_profile_id"] == profile_id
    assert prepared.admitted_as.conversation_task_id == task_id
    assert run.call_args.kwargs["user_prompt"] == "Task result data"
    assert run.call_args.kwargs["said"] == ""
    assert run.call_args.kwargs["on_run_open"] is opened


@pytest.mark.anyio
@pytest.mark.parametrize("refused", [False, True])
async def test_background_run_is_linked_before_commit_and_model_and_settled_on_failure(
    refused: bool,
) -> None:
    from app.core.exceptions import AlreadyExistsError
    from app.db.models.agent_run import AgentRun
    from app.services.conversation_tasks import ConversationTaskService

    db = _db()
    prepared = _prepared()
    service = AgentRunnerService(db)
    task_id = uuid.uuid4()
    events: list[str] = []

    async def commit() -> None:
        events.append("commit")

    async def opened(run: AgentRun) -> None:
        assert run is prepared.run
        events.append("linked")
        if refused:
            raise AlreadyExistsError(message="Stopped before opening")

    async def model(*args: object, **kwargs: object) -> MagicMock:
        assert events[:2] == ["linked", "commit"]
        events.append("model")
        return MagicMock(output="done")

    db.commit.side_effect = commit
    prepared.built.agent.run = AsyncMock(side_effect=model)
    with (
        patch("app.services.conversation_tasks._check_execution", new=AsyncMock()),
        patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
        patch(
            "app.services.agent_runner.agent_run_repo.finish_run",
            new=AsyncMock(return_value=prepared.run),
        ) as finished,
        patch.object(ConversationTaskService, "settle", new=AsyncMock()) as settle,
    ):
        if refused:
            with pytest.raises(AlreadyExistsError, match="Stopped before opening"):
                await service.execute(
                    _ctx(), uuid.uuid4(), "work", on_run_open=opened, conversation_task_id=task_id
                )
        else:
            output, _run = await service.execute(
                _ctx(), uuid.uuid4(), "work", on_run_open=opened, conversation_task_id=task_id
            )
            assert output == "done"
        settle.assert_awaited_once_with(prepared.run)
        assert finished.call_args.kwargs["status"] == (
            RunStatus.FAILED.value if refused else RunStatus.COMPLETED.value
        )
    assert events == (["linked", "commit"] if refused else ["linked", "commit", "model", "commit"])
    assert prepared.built.agent.run.await_count == (0 if refused else 1)


@pytest.mark.anyio
@pytest.mark.parametrize("resumed", [False, True])
async def test_only_resumed_runs_queue_the_canonical_answer_before_the_terminal_commit(
    resumed: bool,
) -> None:
    from pydantic_ai.tools import DeferredToolResults

    service = AgentRunnerService(_db())
    prepared = _prepared()
    prepared.built.agent.run = AsyncMock(
        return_value=MagicMock(output="Done once", new_messages=MagicMock(return_value=[]))
    )
    order: list[str] = []

    async def finished(*args: object, **kwargs: object) -> object:
        status = kwargs["status"]
        assert isinstance(status, RunStatus)
        prepared.run.status = status.value
        return prepared.run

    async def recorded(*args: object, **kwargs: object) -> None:
        order.append("transcript")

    async def queued(*args: object, **kwargs: object) -> None:
        order.append("handoff")

    async def committed() -> None:
        order.append("commit")

    service.db.commit = AsyncMock(side_effect=committed)
    with (
        patch.object(service, "finish", new=AsyncMock(side_effect=finished)),
        patch.object(service.transcript, "record", new=AsyncMock(side_effect=recorded)),
        patch(
            "app.services.routine_delivery.RoutineDeliveryService.queue",
            new=AsyncMock(side_effect=queued),
        ) as queue,
    ):
        segment = await service._run(
            prepared,
            user_prompt=None,
            said=None,
            message_history=None,
            deferred_tool_results=DeferredToolResults() if resumed else None,
        )
    assert segment.output == "Done once"
    prepared.built.agent.run.assert_awaited_once()
    if resumed:
        queue.assert_awaited_once_with(prepared.run, answer="Done once")
        assert order[-3:] == ["transcript", "handoff", "commit"]
    else:
        queue.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("offline", [False, True])
async def test_device_activation_is_admitted_only_after_workspace_readiness(offline: bool) -> None:
    from app.services.routine_devices import RoutineDeviceOffline

    ctx = replace(_ctx(), routine_activation_id=uuid.uuid4())
    service = AgentRunnerService(_db())
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    spec = AgentSpec(name="Routine")
    order: list[str] = []

    async def open_workspace(*args: object, **kwargs: object) -> None:
        order.append("workspace-ready")
        if offline:
            raise RoutineDeviceOffline(message="offline")

    async def admit(*args: object) -> None:
        order.append("admit")

    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(service.workspaces, "open", side_effect=open_workspace),
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ),
        patch("app.services.agent_runner.build_agent", return_value=MagicMock()),
        patch(
            "app.services.routine_devices.admit_activation", new=AsyncMock(side_effect=admit)
        ) as admission,
    ):
        if offline:
            with pytest.raises(RoutineDeviceOffline):
                await service.prepare(ctx, agent.id)
            admission.assert_not_awaited()
            assert order == ["workspace-ready"]
        else:
            prepared = await service.prepare(ctx, agent.id)
            assert order == ["workspace-ready", "admit"]
            assert prepared.ctx.routine_activation_id is None
            admission.assert_awaited_once_with(service.db, ctx)
    service.db.commit.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("resumed", [False, True])
@pytest.mark.security
async def test_stopping_a_task_cancels_its_model_even_after_approval_resume(resumed: bool) -> None:
    from contextlib import asynccontextmanager

    from pydantic_ai import DeferredToolResults

    from app.services import conversation_tasks as tasks

    prepared = _prepared()
    prepared.admitted_as.conversation_task_id = uuid.uuid4()
    prepared.run.organization_id = uuid.uuid4()
    row = SimpleNamespace(status="awaiting_approval" if resumed else "running", return_run_id=None)
    closed = False
    service = AgentRunnerService(_db())

    @asynccontextmanager
    async def database() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    async def answer(*_args: object, **_kwargs: object) -> None:
        nonlocal closed
        row.status = "cancelled"
        try:
            await asyncio.Event().wait()
        finally:
            closed = True

    with (
        patch.object(tasks, "get_db_context", database),
        patch.object(tasks, "CANCEL_POLL_SECONDS", 0.001),
        patch.object(tasks.task_repo, "get", new=AsyncMock(return_value=row)),
        patch.object(service, "_answer", new=answer),
        patch(
            "app.services.agent_runner.agent_run_repo.finish_run",
            new=AsyncMock(return_value=prepared.run),
        ) as finish,
        patch.object(tasks.ConversationTaskService, "settle", new=AsyncMock()),
    ):
        async with asyncio.timeout(1):
            segment = await service._run(
                prepared,
                user_prompt="work",
                said="",
                attachments=(),
                attachment_context=None,
                message_history=[],
                deferred_tool_results=DeferredToolResults() if resumed else None,
            )
        assert segment.output == ""
        assert finish.call_args.kwargs["status"] == RunStatus.CANCELLED.value
    assert closed


@pytest.mark.anyio
@pytest.mark.security
async def test_a_background_tasks_budget_stop_retains_its_own_outcome() -> None:
    from contextlib import asynccontextmanager

    from app.services import conversation_tasks as tasks

    prepared = _prepared()
    prepared.admitted_as.conversation_task_id = uuid.uuid4()
    prepared.run.organization_id = uuid.uuid4()
    row = SimpleNamespace(status="running", return_run_id=None)
    service = AgentRunnerService(_db())

    @asynccontextmanager
    async def database() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    with (
        patch.object(tasks, "get_db_context", database),
        patch.object(tasks.task_repo, "get", new=AsyncMock(return_value=row)),
        patch.object(
            service,
            "_answer",
            new=AsyncMock(
                side_effect=BudgetExceeded(
                    limit_usd=Decimal("1"), spent_usd=Decimal("1.2"), scope=BudgetScope.AGENT
                )
            ),
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.finish_run",
            new=AsyncMock(return_value=prepared.run),
        ) as finish,
        patch.object(tasks.ConversationTaskService, "settle", new=AsyncMock()),
    ):
        segment = await service._run(
            prepared,
            user_prompt="work",
            said="",
            attachments=(),
            attachment_context=None,
            message_history=[],
            deferred_tool_results=None,
        )
        assert segment.output == ""
        assert finish.call_args.kwargs["status"] == RunStatus.BUDGET_EXCEEDED.value


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("outcome_unknown", "abandoned"), [(False, False), (True, False), (True, True)]
)
async def test_a_stopped_run_ends_cancelled_with_what_it_spent(
    outcome_unknown: bool, abandoned: bool
) -> None:
    """An agent left behind may still be spending, so its recorded cost is a floor (#4519)."""
    ledger = SpendLedger()
    ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")
    prepared = _prepared(ledger)
    stop = RunStopped(outcome_unknown=outcome_unknown, abandoned=abandoned)
    service = AgentRunnerService(_db())
    with (
        patch.object(service, "_answer", new=AsyncMock(side_effect=stop)),
        patch(
            "app.services.agent_runner.agent_run_repo.finish_run",
            new=AsyncMock(return_value=prepared.run),
        ) as finish,
    ):
        segment = await service._run(
            prepared,
            user_prompt="work",
            said="",
            attachments=(),
            attachment_context=None,
            message_history=[],
            deferred_tool_results=None,
        )
    assert segment.output == ""
    recorded = finish.call_args.kwargs
    assert recorded["status"] == RunStatus.CANCELLED.value
    assert recorded["error"] == str(stop)
    assert recorded["cost_usd"] == Decimal("2.00")
    assert recorded["cost_is_partial"] is abandoned


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("cancellation", "partial"), [(asyncio.CancelledError, False), (RunAbandoned, True)]
)
async def test_a_cancelled_run_that_left_its_agent_behind_has_a_partial_cost(
    cancellation: type[asyncio.CancelledError], partial: bool
) -> None:
    ledger = SpendLedger()
    ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")
    prepared = _prepared(ledger)
    service = AgentRunnerService(_db())
    with (
        patch.object(service, "_answer", new=AsyncMock(side_effect=cancellation)),
        patch(
            "app.services.agent_runner.agent_run_repo.finish_run",
            new=AsyncMock(return_value=prepared.run),
        ) as finish,
        pytest.raises(asyncio.CancelledError),
    ):
        await service._run(
            prepared,
            user_prompt="work",
            said="",
            attachments=(),
            attachment_context=None,
            message_history=[],
            deferred_tool_results=None,
        )
    recorded = finish.call_args.kwargs
    assert recorded["status"] == RunStatus.CANCELLED.value
    assert recorded["cost_usd"] == Decimal("2.00")
    assert recorded["cost_is_partial"] is partial


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["answer", "failure", "cancel"])
async def test_required_segment_handback_is_persisted_before_the_terminal_commit(
    ending: str,
) -> None:
    db = _db()
    service = AgentRunnerService(db)
    prepared = _prepared()
    if ending == "answer":
        prepared.built.agent.run = AsyncMock(
            return_value=MagicMock(output="Saved", new_messages=list)
        )
    else:
        prepared.built.agent.run = AsyncMock(
            side_effect=RuntimeError("provider secret")
            if ending == "failure"
            else asyncio.CancelledError()
        )
    seen: list[RunSegment] = []

    async def persist(segment: RunSegment) -> None:
        assert db.commit.await_count == 1  # only the opening commit, never the terminal one
        record.assert_awaited_once()
        seen.append(segment)

    with (
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        patch.object(service.transcript, "record", new=AsyncMock()) as record,
    ):
        if ending == "answer":
            await service._run(
                prepared,
                user_prompt=None,
                said=None,
                message_history=None,
                deferred_tool_results=None,
                on_segment=persist,
            )
        else:
            with pytest.raises(RuntimeError if ending == "failure" else asyncio.CancelledError):
                await service._run(
                    prepared,
                    user_prompt=None,
                    said=None,
                    message_history=None,
                    deferred_tool_results=None,
                    on_segment=persist,
                )
    assert len(seen) == 1
    assert db.commit.await_count == 2
    assert "provider secret" not in seen[0].output
    if ending == "answer":
        assert seen[0].output == "Saved"
    else:
        assert seen[0].output == ""


@pytest.mark.anyio
@pytest.mark.parametrize(
    "delegate_status", [RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED]
)
async def test_http_continuation_keeps_the_delegate_outcome_when_the_parent_parks_again(
    delegate_status: RunStatus,
) -> None:
    from app.api.routes.v1._run_results import run_result

    prepared = _prepared()
    moment = datetime.now(UTC)
    delegation = RecordedDelegation(
        id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_version_id=uuid.uuid4(),
        task_id="architect-task",
        status=delegate_status,
        model_label=None,
        provider=None,
        secret_id=None,
        input_tokens=0,
        output_tokens=0,
        cost_usd=Decimal("0"),
        cost_is_partial=False,
        started_at=moment,
        ended_at=moment,
    )
    prepared.delegations = [delegation]
    prepared.built.agent.run = AsyncMock(return_value=MagicMock(output="Continue with the parent"))
    service = AgentRunnerService(_db())
    with (
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        patch("app.services.agent_runner.agent_run_repo.record_delegated_run", new=AsyncMock()),
    ):
        segment = await service._run(
            prepared,
            user_prompt="work",
            said=None,
            message_history=None,
            deferred_tool_results=None,
        )
    assert segment.delegations == (delegation,)
    # The parent can now be waiting on an unrelated operation of its own.
    segment.run.status = RunStatus.AWAITING_APPROVAL
    segment.run.cost_usd = Decimal("0")
    segment.run.partial_reason = None
    segment.run.cost_is_partial = False
    segment.run.input_tokens = 0
    segment.run.output_tokens = 0
    segment.run.cache_read_tokens = 0
    segment.run.cache_write_tokens = 0
    with (
        patch.object(service, "parked_calls", new=AsyncMock(return_value=[])),
        patch.object(service, "parked_questions", new=AsyncMock(return_value=[])),
    ):
        response = await run_result(service, _ctx(), segment)
    assert response.status == "awaiting_approval"
    assert response.model_dump(mode="json")["delegations"] == [
        {"task_id": "architect-task", "status": delegate_status.value}
    ]


@pytest.mark.anyio
async def test_a_remembered_tool_choice_is_audited_as_standing_consent():
    from app.agents.approval import ApprovalGranted, ApprovalRequest

    person = uuid.uuid4()
    lookup = AsyncMock(return_value=person)
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        tool_consent=lookup,
    )
    request = ApprovalRequest(
        capability_id=None,
        tool_name="agenticos_upsert_virtual_table_record",
        tool_call_id="remembered",
        tool_args={"title": "Task"},
    )
    result = await channel(request)
    assert isinstance(result, ApprovalGranted)
    assert result.tool_args == request.tool_args
    assert channel.parked == {}
    assert channel.requested[0].standing
    assert channel.requested[0].tool_consented_by == person


@pytest.mark.anyio
async def test_a_revoked_remembered_choice_parks_the_tool_instead():
    from app.agents.approval import ApprovalPending, ApprovalRequest

    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        tool_consent=AsyncMock(return_value=None),
    )
    assert isinstance(
        await channel(
            ApprovalRequest(
                capability_id=None, tool_name="write", tool_call_id="revoked", tool_args={}
            )
        ),
        ApprovalPending,
    )
    assert not channel.requested[0].standing


@pytest.mark.anyio
async def test_approved_tools_and_the_following_answer_can_stream() -> None:
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.tools import DeferredToolResults, ToolApproved

    from app.services.run_stream import RunFrames

    agent = Agent(
        TestModel(custom_output_text="Approved and done"), output_type=[str, DeferredToolRequests]
    )
    executed: list[str] = []

    @agent.tool_plain(requires_approval=True)
    def change_record() -> str:
        executed.append("changed")
        return "Saved"

    parked = await agent.run("Change the record")
    assert isinstance(parked.output, DeferredToolRequests)
    assert executed == []
    call_id = parked.output.approvals[0].tool_call_id
    prepared = _prepared()
    prepared.built.agent = agent
    prepared.built.usage_limits.count_tokens_before_request = False
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    result = await AgentRunnerService._answer(
        prepared,
        user_prompt=None,
        message_history=parked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={call_id: ToolApproved()}),
        stream=RunFrames(emit=emit).drive,
    )
    assert executed == ["changed"]
    assert result.output == "Approved and done"
    assert any(kind == "tool_result" and data["tool_call_id"] == call_id for kind, data in events)
    assert any(kind == "text_delta" for kind, _ in events)
    assert events[-1] == ("final_result", {"output": "Approved and done"})


@pytest.mark.anyio
@pytest.mark.parametrize("ending", [None, RuntimeError("model failed"), asyncio.CancelledError()])
@pytest.mark.parametrize("person", [False, True])
async def test_web_resume_trace_is_closed_on_success_failure_and_cancellation(
    ending: BaseException | None,
    person: bool,
) -> None:
    from app.services import chat_room, live_turn

    prepared = _prepared()
    prepared.run.surface = "web"
    if not person:
        prepared.run.user_id = None
    prepared.run.conversation_id = uuid.uuid4()
    turn = live_turn.Turn(str(prepared.run.conversation_id), "continuation")
    with (
        patch.object(live_turn, "begin", new=AsyncMock(return_value=turn)),
        patch.object(live_turn, "publish", new=AsyncMock()) as publish,
        patch.object(live_turn, "end", new=AsyncMock()) as end,
        patch.object(chat_room, "turn_begun", new=AsyncMock()) as announce,
    ):
        with pytest.raises(type(ending)) if ending is not None else nullcontext():
            async with AgentRunnerService(_db())._resume_stream(prepared) as stream:
                assert stream is not None
                assert publish.await_args_list[0].args[1] == "background_task_turn"
                assert publish.await_args_list[0].args[2]["resumed_run_id"] == str(prepared.run.id)
                if ending is not None:
                    raise ending
        assert announce.await_count == int(person)
        end.assert_awaited_once_with(turn)


@pytest.mark.anyio
@pytest.mark.parametrize("where", ["main", "elsewhere", "author", "agent"])
async def test_resumed_room_frames_quote_the_persisted_thread(where: str) -> None:
    from app.db.models.conversation import Message
    from app.repositories import conversation_repo
    from app.services import chat_room, live_turn

    prepared = _prepared()
    run = prepared.run
    run.surface, run.was_in_room, run.conversation_id = "web", True, uuid.uuid4()
    root = Message(
        id=uuid.uuid4(),
        role="user" if where == "author" else "assistant",
        conversation_id=uuid.uuid4() if where == "elsewhere" else run.conversation_id,
        author_user_id=uuid.uuid4() if where == "author" else None,
        content="Last year?",
    )
    turn = live_turn.Turn(str(run.conversation_id), "continuation")
    with (
        patch.object(
            conversation_repo,
            "thread_of_run",
            new=AsyncMock(return_value=None if where == "main" else root.id),
        ) as thread,
        patch.object(conversation_repo, "get_message_by_id", new=AsyncMock(return_value=root)),
        patch.object(conversation_repo, "users_by_id", new=AsyncMock(return_value={})),
        patch.object(live_turn, "begin", new=AsyncMock(return_value=turn)),
        patch.object(live_turn, "publish", new=AsyncMock()) as publish,
        patch.object(live_turn, "end", new=AsyncMock()),
        patch.object(chat_room, "turn_begun", new=AsyncMock()),
    ):
        db = _db()
        async with AgentRunnerService(db)._resume_stream(prepared):
            thread.assert_awaited_once_with(db, run.id)
            reply = publish.await_args_list[0].args[2]["reply_to"]
            if where in {"main", "elsewhere"}:
                assert reply is None
            else:
                assert reply["message_id"] == str(root.id)
                assert reply["excerpt"] == "Last year?"


@pytest.mark.anyio
async def test_a_server_continuation_publishes_its_delegations_to_the_trace() -> None:
    """No response carries a background continuation's delegations, so the trace must."""
    from app.services import chat_room, live_turn

    prepared = _prepared()
    prepared.run.surface = "web"
    prepared.run.conversation_id = uuid.uuid4()
    prepared.built.deps = AgentDeps()
    turn = live_turn.Turn(str(prepared.run.conversation_id), "continuation")
    event = SubagentFinished(task_id="child-1", subagent="researcher", depth=0, status="completed")
    with (
        patch.object(live_turn, "begin", new=AsyncMock(return_value=turn)),
        patch.object(live_turn, "publish", new=AsyncMock()) as publish,
        patch.object(live_turn, "end", new=AsyncMock()),
        patch.object(chat_room, "turn_begun", new=AsyncMock()),
    ):
        async with AgentRunnerService(_db())._resume_stream(prepared) as stream:
            assert stream is not None
            assert prepared.built.deps.subagent_events is not None
            await prepared.built.deps.subagent_events(event)
    assert publish.await_args_list[-1].args == (
        turn,
        "subagent_complete",
        event.model_dump(mode="json"),
    )


@pytest.mark.anyio
@pytest.mark.parametrize("web", [False, True])
async def test_resume_without_a_web_trace_keeps_the_http_result(web: bool) -> None:
    from app.services import live_turn

    prepared = _prepared()
    prepared.run.surface = "web" if web else "api"
    prepared.run.conversation_id = uuid.uuid4()
    with patch.object(live_turn, "begin", new=AsyncMock(return_value=None)) as begin:
        async with AgentRunnerService(_db())._resume_stream(prepared) as stream:
            assert stream is None
        assert begin.await_count == int(web)


@pytest.mark.anyio
async def test_a_settled_segment_carries_its_persisted_message_identity() -> None:
    service = AgentRunnerService(_db())
    prepared = _prepared()
    prepared.built.agent.run = AsyncMock(
        return_value=MagicMock(output="Done", new_messages=MagicMock(return_value=[]))
    )
    message_id = uuid.uuid4()
    with (
        patch.object(service.transcript, "record", new=AsyncMock(return_value=message_id)),
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
    ):
        segment = await service._run(
            prepared,
            user_prompt=None,
            said=None,
            message_history=None,
            deferred_tool_results=None,
        )
    assert segment.message_id == message_id


@pytest.mark.anyio
@pytest.mark.security
async def test_terminal_sources_rotating_during_preparation_cannot_reach_a_model():
    from app.services.mirage_mounts import MirageMountService

    service = AgentRunnerService(_db())
    spec = AgentSpec(
        name="Terminal",
        capabilities=[
            CapabilityBindingSpec(
                id="mirage", config={"mounts": [{"path": "/scratch/", "backend": "ram"}]}
            )
        ],
    )
    with (
        patch.object(
            MirageMountService, "authority", new=AsyncMock(side_effect=["original", "rotated"])
        ),
        patch.object(MirageMountService, "resolve", new=AsyncMock()),
        pytest.raises(AuthorizationError, match="source changed"),
    ):
        await service._add_mirage_terminal({}, _ctx(), spec, person_id=None)


@pytest.mark.anyio
async def test_shared_workspace_lends_its_personal_executor_to_the_delegate():
    from app.agents.capabilities.coding_agent._personal import PERSONAL_EXECUTOR

    service = AgentRunnerService(_db())
    executor = object()
    with (
        patch.object(
            service, "_bound_collections", new=AsyncMock(return_value={"kb_vector_scopes": {}})
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(service.context, "resolve_for_agent", new=AsyncMock(return_value=[])),
    ):
        resources = await service._delegate_resources(
            _ctx(),
            AgentSpec(name="Helper"),
            agent_id=None,
            shared=[CapabilityBindingSpec(id="sandbox")],
            parent_resources={PERSONAL_EXECUTOR: executor, RUN_TIME_ZONE_RESOURCE: "Asia/Tokyo"},
            person_id=None,
        )
    assert resources[PERSONAL_EXECUTOR] is executor
    # The delegate works for the same person, so its browser keeps their clock.
    assert resources[RUN_TIME_ZONE_RESOURCE] == "Asia/Tokyo"


@pytest.mark.anyio
async def test_web_container_preparation_exposes_only_the_initiators_personal_executor(
    monkeypatch: pytest.MonkeyPatch,
):
    from app.agents.capabilities.coding_agent._personal import PERSONAL_EXECUTOR

    monkeypatch.setattr(settings, "TIMEZONE", "Asia/Ho_Chi_Minh")
    service, ctx = AgentRunnerService(_db()), _ctx()
    agent = MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4(), kind="agent")
    spec = AgentSpec(
        name="Coder",
        capabilities=[
            CapabilityBindingSpec(
                id="sandbox", config={"backend": "service", "connection_id": str(uuid.uuid4())}
            )
        ],
    )
    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("Model"))
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)),
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            new=AsyncMock(
                return_value=MagicMock(
                    id=uuid.uuid4(), parent_run_id=None, conversation_id=uuid.uuid4()
                )
            ),
        ),
        patch("app.services.agent_runner.build_agent") as build,
    ):
        await service.prepare(ctx, agent.id, surface=RunSurface.WEB)
    executor = build.call_args.kwargs["resources"][PERSONAL_EXECUTOR]
    assert executor.ctx == ctx and executor.agent_id == agent.id
    # Its private workspace keeps the run's clock, which the browser reports too.
    assert executor.time_zone == "Asia/Ho_Chi_Minh"
    assert build.call_args.kwargs["resources"][RUN_TIME_ZONE_RESOURCE] == "Asia/Ho_Chi_Minh"

    from contextlib import asynccontextmanager

    from app.services.approvals import ApprovalService

    @asynccontextmanager
    async def consent_session():
        yield service.db

    from app.agents.approval import ApprovalRequest

    request = ApprovalRequest(
        capability_id=None, tool_name="write", tool_call_id="remembered", tool_args={}
    )
    with (
        patch("app.services.agent_runner.get_db_context", consent_session),
        patch.object(
            ApprovalService, "remembered_consent", new=AsyncMock(return_value=ctx.user_id)
        ) as remembered,
    ):
        assert isinstance(
            await build.call_args.kwargs["request_approval"](request), ApprovalGranted
        )
    remembered.assert_awaited_once()

    from app.services.operator_plan import PlanGrant

    planned = ApprovalRequest(
        capability_id=None,
        tool_name="agenticos_create_routine",
        tool_call_id="planned",
        tool_args={"prompt": "Digest"},
        platform_call=True,
        always_asks=True,
    )
    grant = PlanGrant(ctx.user_id, uuid.uuid4())
    with (
        patch("app.services.agent_runner.get_db_context", consent_session),
        patch.object(ApprovalService, "plan_consent", new=AsyncMock(return_value=grant)) as plan,
    ):
        assert isinstance(
            await build.call_args.kwargs["request_approval"](planned), ApprovalGranted
        )
    assert plan.await_args.kwargs["tool"] == "create_routine"
    assert plan.await_args.kwargs["tool_id"] == "agenticos_create_routine"


@pytest.mark.anyio
class TestLiveQuestionContinuation:
    @pytest.fixture
    def continuation(self):
        """The replay path, with assembly and model execution at their tested boundaries."""
        ctx = _ctx()
        run = _parked_run(
            user_id=ctx.user_id,
            surface=RunSurface.WEB.value,
            conversation_id=uuid.uuid4(),
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "admitted_as": {"can_ask_questions": True},
            },
        )
        prepared = _prepared(conversation_id=run.conversation_id)
        prepared.run = run
        prepared.built.deps = AgentDeps()
        service = AgentRunnerService(_db())
        execute = AsyncMock(
            return_value=RunSegment(output="continued", run=run, tool_calls=[], settled={})
        )
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                AsyncMock(return_value=[]),
            ),
            patch.object(
                service,
                "_parked_spec",
                AsyncMock(return_value=(MagicMock(), AgentSpec(name="Clerk"))),
            ),
            patch.object(service, "_assemble", AsyncMock(return_value=prepared)) as assemble,
            patch.object(service, "_run", execute),
            patch("app.services.live_turn.begin", AsyncMock(return_value=None)),
            patch("app.services.chat_room.turn_begun", AsyncMock()),
        ):
            yield service, ctx, run, prepared, assemble

    def _surface(self) -> LiveRunSurface:
        from pydantic_ai_harness.ask_user import AskUserResponse

        return LiveRunSurface(
            ask_user=AsyncMock(return_value="euros"),
            ask_questions=AsyncMock(return_value=AskUserResponse(cancelled=True)),
            emit=AsyncMock(),
        )

    async def test_the_continuation_keeps_live_channels_when_it_clones_a_delegate(
        self, continuation
    ):
        from pydantic_ai_harness.ask_user import AskUserRequest

        service, ctx, run, prepared, _assemble = continuation
        surface = self._surface()

        await service.resume(ctx, run.id, live_surface=surface)

        child = prepared.deps.clone_for_subagent(max_depth=0)
        assert child.ask_user is not None and child.ask_questions is not None
        assert await child.ask_user("Which currency?", []) == "euros"
        assert (await child.ask_questions(AskUserRequest(questions=()))).cancelled
        assert prepared.deps.parks_questions is False

    @pytest.mark.security
    async def test_with_the_guardrail_a_delegate_s_question_is_answered_cleared(self, continuation):
        key = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"
        service, ctx, run, prepared, _assemble = continuation
        prepared.built.deps = AgentDeps(redacts_question_secrets=True)
        surface = replace(self._surface(), ask_user=AsyncMock(return_value=f"use {key}"))

        await service.resume(ctx, run.id, live_surface=surface)

        answer = await prepared.deps.clone_for_subagent(max_depth=0).ask_user("Which key?", [])
        assert answer.startswith("use [redacted:") and key not in answer

    async def test_an_http_continuation_keeps_its_existing_no_live_delegate_channels(
        self, continuation
    ):
        service, ctx, run, prepared, _assemble = continuation

        await service.resume(ctx, run.id)

        child = prepared.deps.clone_for_subagent(max_depth=0)
        assert prepared.deps.ask_questions is park_the_question
        assert prepared.deps.parks_questions is True
        assert child.ask_user is None
        assert child.ask_questions is None
        assert prepared.deps.subagent_events is None

    @pytest.mark.security
    @pytest.mark.parametrize(
        "refusal",
        ["other_owner", "api_surface", "api_key", "no_channel", "public_origin", "publisher"],
    )
    async def test_live_channels_cannot_widen_the_runs_original_authority(
        self, continuation, refusal
    ):
        service, ctx, run, _prepared_run, assemble = continuation
        if refusal == "other_owner":
            run.user_id = uuid.uuid4()
        elif refusal == "api_surface":
            run.surface = RunSurface.API.value
        elif refusal == "api_key":
            ctx = replace(ctx, api_key_id=uuid.uuid4())
        elif refusal == "no_channel":
            run.paused_state["admitted_as"]["can_ask_questions"] = False
        elif refusal == "public_origin":
            run.paused_state["admitted_as"]["public_origin"] = True
        else:
            run.paused_state["admitted_as"]["subject_is_publisher_fallback"] = True

        with pytest.raises(AuthorizationError):
            await service.resume(ctx, run.id, live_surface=self._surface())

        assemble.assert_not_awaited()
        assert run.status == RunStatus.AWAITING_APPROVAL.value

    async def test_an_older_web_pause_can_restore_its_original_live_channels(self, continuation):
        service, ctx, run, prepared, _assemble = continuation
        run.paused_state.pop("admitted_as")

        await service.resume(ctx, run.id, live_surface=self._surface())

        assert prepared.deps.clone_for_subagent(max_depth=0).ask_user is not None

    @pytest.mark.parametrize("redis_available", [True, False])
    async def test_main_and_delegate_frames_reach_the_socket_and_shared_trace_once(
        self, redis_available
    ):
        from app.services import live_turn

        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.run.surface = RunSurface.WEB.value
        prepared.run.user_id = uuid.uuid4()
        prepared.built.deps = AgentDeps()
        emit = AsyncMock()
        surface = replace(self._surface(), emit=emit)
        turn = object() if redis_available else None
        event = SubagentTextDelta(
            task_id="child-1", subagent="researcher", depth=0, delta="Found it"
        )
        with (
            patch.object(live_turn, "begin", AsyncMock(return_value=turn)),
            patch.object(live_turn, "publish", AsyncMock()) as publish,
            patch.object(live_turn, "end", AsyncMock()) as end,
            patch("app.services.chat_room.turn_begun", AsyncMock()),
        ):
            async with AgentRunnerService(_db())._resume_stream(
                prepared, live_surface=surface
            ) as frames:
                assert frames is not None
                await frames.emit("text_delta", {"content": "Working"})
                assert prepared.deps.subagent_events is not None
                await prepared.deps.subagent_events(event)

        delivered = [call.args for call in emit.await_args_list]
        assert [kind for kind, _payload in delivered] == [
            "background_task_turn",
            "model_request_start",
            "text_delta",
            "subagent_text_delta",
        ]
        assert delivered[-1][1] == event.model_dump(mode="json")
        if redis_available:
            assert [(call.args[1], call.args[2]) for call in publish.await_args_list] == delivered
            end.assert_awaited_once_with(turn)
        else:
            publish.assert_not_awaited()
            end.assert_not_awaited()

    @pytest.mark.parametrize("failure", ["before_stream", "cancelled"])
    async def test_a_trace_closes_even_if_the_live_continuation_never_finishes(self, failure):
        from app.services import live_turn

        prepared = _prepared(conversation_id=uuid.uuid4())
        prepared.run.surface = RunSurface.WEB.value
        prepared.run.user_id = None
        emit = AsyncMock(
            side_effect=RuntimeError("socket write failed") if failure == "before_stream" else None
        )
        surface = replace(self._surface(), emit=emit)
        turn = object()
        with (
            patch.object(live_turn, "begin", AsyncMock(return_value=turn)),
            patch.object(live_turn, "publish", AsyncMock()),
            patch.object(live_turn, "end", AsyncMock()) as end,
            pytest.raises(RuntimeError if failure == "before_stream" else asyncio.CancelledError),
        ):
            async with AgentRunnerService(_db())._resume_stream(prepared, live_surface=surface):
                raise asyncio.CancelledError

        end.assert_awaited_once_with(turn)

    @pytest.mark.parametrize("via_socket", [True, False], ids=["socket", "http"])
    @pytest.mark.parametrize(
        "saved_status,interrupted,expected",
        [
            (RunStatus.CANCELLED, True, {"stopped": True}),
            (RunStatus.COMPLETED, True, {}),
            (RunStatus.COMPLETED, False, {}),
            (RunStatus.AWAITING_APPROVAL, False, {"parked": True}),
            (None, True, {}),
            ("unavailable", True, {}),
        ],
    )
    async def test_resume_trace_end_reports_saved_cancellation_or_park(
        self, saved_status, interrupted, expected, via_socket
    ):
        from app.services import live_turn

        prepared = _prepared(conversation_id=uuid.uuid4())
        run = prepared.run
        run.surface = RunSurface.WEB.value
        run.organization_id = uuid.uuid4()
        run.user_id = uuid.uuid4()
        run.status = RunStatus.RUNNING.value
        owner = live_turn.TurnOwner(run.organization_id, run.user_id)
        turn = object()
        saved = AsyncMock(
            return_value=None if saved_status is None else MagicMock(status=saved_status),
            side_effect=RuntimeError("database unavailable")
            if saved_status == "unavailable"
            else None,
        )

        with (
            patch.object(live_turn, "begin", AsyncMock(return_value=turn)) as begin,
            patch.object(live_turn, "publish", AsyncMock()),
            patch.object(live_turn, "end", AsyncMock()) as end,
            patch("app.services.chat_room.turn_begun", AsyncMock()),
            patch("app.services.agent_runner.get_db_context"),
            patch("app.services.agent_runner.agent_run_repo.get_run", saved),
            pytest.raises(asyncio.CancelledError) if interrupted else nullcontext(),
        ):
            async with AgentRunnerService(_db())._resume_stream(
                prepared, live_surface=self._surface() if via_socket else None
            ):
                if interrupted:
                    raise asyncio.CancelledError
                run.status = saved_status

        begin.assert_awaited_once_with(str(run.conversation_id), owner=owner)
        if saved_status in (RunStatus.COMPLETED, RunStatus.CANCELLED):
            expected = {**expected, "run_id": str(run.id)}
        end.assert_awaited_once_with(turn, **expected)


@pytest.mark.security
def test_the_parked_payload_carries_the_history_revision():
    from app.schemas.conversation import HistoryCheckpointFrontier
    from app.services.agent_runner import _classify_output

    result = MagicMock(
        output=DeferredToolRequests(
            approvals=[ToolCallPart("send_email", {}, tool_call_id="send-1")]
        )
    )
    result.all_messages.return_value = []
    frontier = HistoryCheckpointFrontier(summary_ordinal=2, message_ordinal=4)
    _, _, _, state = _classify_output(
        result,
        parked={"approval-1": "send-1"},
        history_revision=7,
        history_frontier=frontier,
        live=None,
    )
    assert state is not None
    assert state.model_dump(mode="json")["guardrail_revision"] == 7
    assert PausedRunState.model_validate_json(state.model_dump_json()).history_frontier == frontier
    assert (
        PausedRunState.model_validate({"messages": [], "tool_call_ids": {}}).history_frontier
        is None
    )


@pytest.mark.parametrize("project_id", [None, uuid.uuid4()])
def test_project_selection_is_saved_in_server_owned_paused_state(project_id):
    from app.services.run_project_workspace import RunProjectWorkspace

    prepared = _prepared()
    original = document_workspace()
    prepared.project_workspace = RunProjectWorkspace(
        original,
        _ctx(),
        audience=RunAudience(),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    prepared.project_workspace.project_id = project_id
    parked = AgentRunnerService._parked_tree(
        prepared, PausedRunState(messages=[], tool_call_ids={}), []
    )
    assert (
        PausedRunState.model_validate_json(parked.model_dump_json()).selected_project_id
        == project_id
    )
    assert prepared._workspace() is prepared.project_workspace.workspace
    assert (
        PausedRunState.model_validate({"messages": [], "tool_call_ids": {}}).selected_project_id
        is None
    )
    assert (
        RunProjectWorkspace(
            original,
            _ctx(),
            audience=RunAudience(),
            granted_scopes=frozenset({"projects:read", "projects:write"}),
        ).project_id
        is None
    )


def test_a_park_keeps_the_plans_a_failed_step_stopped() -> None:
    prepared = _prepared()
    stopped = uuid.uuid4()
    prepared.approvals.stopped_plans = {stopped}

    parked = AgentRunnerService._parked_tree(
        prepared, PausedRunState(messages=[], tool_call_ids={}), []
    )

    stored = PausedRunState.model_validate_json(parked.model_dump_json())
    assert stored.stopped_plans == [stopped]
    # Nothing stopped is left out of the stored state, which older parks lack too.
    assert "stopped_plans" not in PausedRunState(messages=[], tool_call_ids={}).model_dump()


def test_both_run_surfaces_persist_code_checkpoints_in_the_common_park_hook() -> None:
    from app.agents.code_checkpoint import CodeCheckpoint, CodeContinuations, CodeHostCall

    prepared = _prepared()
    prepared.built.deps.code_continuations = CodeContinuations()
    checkpoint = CodeCheckpoint(
        parent_tool_call_id="script",
        runtime="test",
        code_hash="code",
        snapshot_hash="digest",
        snapshot="server-owned-opaque-state",
        call_count=1,
        calls=[
            CodeHostCall(
                monty_id=1,
                tool_call_id="script__1",
                tool_name="write",
                args={},
                awaiting_approval=True,
            )
        ],
        history=[],
        content={},
        printed="before\n",
        manifest={},
    )
    prepared.built.deps.code_continuations.checkpoints["script"] = checkpoint
    parked = AgentRunnerService._parked_tree(
        prepared, PausedRunState(messages=[], tool_call_ids={"approval": "script__1"}), []
    )
    restored = PausedRunState.model_validate_json(parked.model_dump_json())
    assert restored.code_checkpoints == {"script": checkpoint}
    assert (
        PausedRunState.model_validate({"messages": [], "tool_call_ids": {}}).code_checkpoints == {}
    )


@pytest.mark.security
def test_a_failed_checkpoint_does_not_leave_an_unresumable_approval_in_the_queue() -> None:
    from app.agents.code_checkpoint import CodeCheckpoint, CodeContinuations, CodeHostCall
    from app.services.agent_runner import ParkedApproval

    prepared = _prepared()
    kept, failed, native = (uuid.uuid4() for _ in range(3))
    calls = [(kept, "script__1"), (failed, "other__1"), (native, "native__1")]
    prepared.approvals.parked = {str(key): call for key, call in calls}
    prepared.approvals.requested = [
        ParkedApproval(approval_id=key, tool_call_id=call, tool_name="write", tool_args={})
        for key, call in calls
    ]
    checkpoint = CodeCheckpoint(
        parent_tool_call_id="script",
        runtime="test",
        code_hash="test",
        snapshot_hash="test",
        snapshot="opaque",
        call_count=1,
        calls=[
            CodeHostCall(
                monty_id=1,
                tool_call_id="script__1",
                tool_name="write",
                args={},
                awaiting_approval=True,
            )
        ],
        history=[],
        content={},
        printed="",
        manifest={},
    )
    prepared.built.deps.code_continuations = CodeContinuations(
        checkpoints={"script": checkpoint}, approval_calls={"script__1", "other__1"}
    )
    assert prepared.checkpointed_approvals() == {str(kept): "script__1", str(native): "native__1"}
    assert [request.approval_id for request in prepared.approvals.requested] == [kept, native]
    prepared.built.deps.code_continuations.approval_calls.clear()
    assert prepared.checkpointed_approvals() == {str(kept): "script__1", str(native): "native__1"}


@pytest.mark.anyio
@pytest.mark.parametrize("accepted", [True, False])
async def test_checkpoint_storage_refusal_fails_without_persisting_pending_calls(
    accepted: bool,
) -> None:
    from app.agents.code_checkpoint import CodeCheckpoint

    service = AgentRunnerService(_db())
    prepared = _prepared()
    checkpoint = CodeCheckpoint(
        parent_tool_call_id="script",
        runtime="test",
        code_hash="hash",
        snapshot_hash="hash",
        snapshot="opaque",
        call_count=0,
        calls=[],
        history=[],
        content={},
        printed="",
        manifest={},
    )
    state = PausedRunState(messages=[], tool_call_ids={}, code_checkpoints={"script": checkpoint})
    capacity = AsyncMock(return_value=accepted)
    approvals = AsyncMock()
    finish = AsyncMock()
    with (
        patch.object(service, "_parked_tree", return_value=state),
        patch.object(service, "_write_approvals", new=approvals),
        patch("app.services.agent_runner.agent_run_repo.code_checkpoint_capacity", new=capacity),
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=finish),
    ):
        await service.finish(prepared, status=RunStatus.AWAITING_APPROVAL, paused_state=state)
    capacity.assert_awaited_once()
    assert capacity.await_args.kwargs["requested_bytes"] > 0
    assert approvals.await_args.kwargs["include_pending"] is accepted
    assert finish.await_args.kwargs["status"] == (
        RunStatus.AWAITING_APPROVAL.value if accepted else RunStatus.FAILED.value
    )
    assert (finish.await_args.kwargs["paused_state"] is not None) is accepted
    if not accepted:
        assert "quota exceeded" in finish.await_args.kwargs["error"]


@pytest.mark.anyio
class TestTheCurrentVersionsCap:
    """The agent's cap is its current published version's, whatever version runs."""

    async def test_an_older_version_takes_the_current_versions_cap(self, monkeypatch) -> None:
        current = uuid.uuid4()
        caps = AsyncMock(return_value={current: 5.0})
        monkeypatch.setattr("app.services.agent_runner.agent_repo.published_budget_caps", caps)
        service = AgentRunnerService(MagicMock())

        spec = await service._with_current_budget(
            MagicMock(current_version_id=current),
            AgentSpec(name="Support"),
            version_id=uuid.uuid4(),
        )

        assert spec.budget is not None
        assert spec.budget.monthly_usd == 5.0
        assert caps.await_args.kwargs["version_ids"] == [current]

    async def test_a_cap_the_current_version_dropped_is_dropped(self) -> None:
        service = AgentRunnerService(MagicMock())

        spec = await service._with_current_budget(
            MagicMock(current_version_id=uuid.uuid4()),
            AgentSpec(name="Support", budget={"monthly_usd": 5}),
            version_id=uuid.uuid4(),
        )

        assert spec.budget is None

    async def test_the_current_version_and_an_unpublished_agent_keep_their_own(
        self, monkeypatch
    ) -> None:
        caps = AsyncMock(return_value={})
        monkeypatch.setattr("app.services.agent_runner.agent_repo.published_budget_caps", caps)
        service = AgentRunnerService(MagicMock())
        own = AgentSpec(name="Support", budget={"monthly_usd": 5})
        current = uuid.uuid4()

        assert (
            await service._with_current_budget(
                MagicMock(current_version_id=current), own, version_id=current
            )
            is own
        )
        assert (
            await service._with_current_budget(
                MagicMock(current_version_id=None), own, version_id=None
            )
            is own
        )
        caps.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("owners", [{None}, {"delegate-a"}, {"delegate-b"}, {None, "delegate-a"}])
def test_native_approval_catalogs_do_not_confuse_ids_reused_by_another_owner(
    owners: set[str | None],
) -> None:
    from pydantic import JsonValue, TypeAdapter

    from app.services.agent_runner import DelegationFrame, _native_approval_tools

    def messages(name: str) -> list[dict[str, JsonValue]]:
        return TypeAdapter(list[dict[str, JsonValue]]).validate_json(
            ModelMessagesTypeAdapter.dump_json(
                [ModelResponse(parts=[ToolCallPart(name, {}, tool_call_id="reused-provider-id")])]
            )
        )

    names = {None: "root_write", "delegate-a": "delegate_write", "delegate-b": "nested_write"}
    approval_owners = {f"approval-{owner}": owner for owner in owners}
    state = PausedRunState(
        messages=messages(names[None]),
        tool_call_ids=dict.fromkeys(approval_owners, "reused-provider-id"),
        delegated_approvals={
            key: owner for key, owner in approval_owners.items() if owner is not None
        },
        delegations=[
            DelegationFrame(
                tool_call_id="task-a",
                task_id="delegate-a",
                subagent="first",
                messages=messages(names["delegate-a"]),
                delegations=[
                    DelegationFrame(
                        tool_call_id="task-b",
                        task_id="delegate-b",
                        subagent="second",
                        messages=messages(names["delegate-b"]),
                    )
                ],
            )
        ],
    )
    assert _native_approval_tools(state) == {
        owner: frozenset({name}) if owner in owners else frozenset()
        for owner, name in names.items()
    }


@pytest.mark.anyio
@pytest.mark.parametrize("reason", ["sender", "lease_lost"])
async def test_channel_stop_finishes_as_cancelled_without_replaying_the_run(reason):
    from app.agents.steering import ChannelTurnStopped

    db = _db()
    db.rollback = AsyncMock()
    service = AgentRunnerService(db)
    prepared = _prepared()
    stop = ChannelTurnStopped(reason)
    prepared.built.agent.run = AsyncMock(side_effect=stop)
    with (
        patch.object(service, "prepare", new=AsyncMock(return_value=prepared)),
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
    ):
        if reason == "lease_lost":
            sink = AsyncMock()
            with pytest.raises(asyncio.CancelledError, match="lease"):
                await service.execute(_ctx(), uuid.uuid4(), "hello", on_segment=sink)
            sink.assert_not_awaited()
        else:
            await service.execute(_ctx(), uuid.uuid4(), "hello")
    if reason == "lease_lost":
        finish.assert_not_awaited()
        assert db.commit.await_count == 1
        db.rollback.assert_awaited_once()
    else:
        assert finish.await_args.kwargs["status"] == RunStatus.CANCELLED.value
        assert finish.await_args.kwargs["error"] == str(stop)
        assert db.commit.await_count == 2


@pytest.mark.anyio
@pytest.mark.security
async def test_personal_model_key_is_required_before_run_creation_or_shared_key_resolution():
    ctx = _ctx()
    service = AgentRunnerService(_db())
    agent = MagicMock(
        id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
    )
    spec = AgentSpec(
        name="Personal", model_profile_id=uuid.uuid4(), model_credential_mode="personal"
    )
    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch.object(service.models, "resolve", AsyncMock()) as organization,
        patch.object(service.models, "profile_for_organization", AsyncMock()) as profile,
        patch(
            "app.services.agent_runner.PersonalModelKeyService.resolve",
            AsyncMock(side_effect=AuthorizationError(message="Connect your own key")),
        ) as personal,
        patch("app.services.agent_runner.agent_run_repo.create_run", AsyncMock()) as create,
    ):
        with pytest.raises(AuthorizationError, match="own key"):
            await service.prepare(ctx, agent.id, surface=RunSurface.WEB)
        personal.assert_awaited_once_with(ctx, profile.return_value)
        organization.assert_not_awaited()
        create.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.security
async def test_resume_refuses_a_changed_resolved_model_endpoint_before_building():
    ctx = _ctx()
    service = AgentRunnerService(_db())
    spec = AgentSpec(name="Clerk")
    run = _parked_run(
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        initiated_by_publisher_fallback=False,
    )
    before = _resolved_model(base_url="https://original.example/v1")
    state = PausedRunState.model_validate(run.paused_state)
    state.admitted_as = state.admitted_as.model_copy(update={"audience_user_id": ctx.user_id})
    state.history_provenance = _history_provenance(run.agent_id, spec, before, ctx.user_id)
    run.paused_state = state.model_dump(mode="json")
    after = replace(
        before, credential=replace(before.credential, base_url="https://changed.example/v1")
    )
    with (
        patch(
            "app.services.agent_registry.organization_assistant_repo.for_agent",
            AsyncMock(return_value=None),
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.claim_parked_run", AsyncMock(return_value=run)
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
            AsyncMock(return_value=[]),
        ),
        patch(
            "app.services.agent_runner.agent_repo.get_version",
            AsyncMock(return_value=SimpleNamespace(spec=spec.model_dump(mode="json"))),
        ),
        patch.object(
            service.registry,
            "get",
            AsyncMock(return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")),
        ),
        patch.object(service.models, "resolve", AsyncMock(return_value=after)),
        patch("app.services.agent_runner.build_agent") as build,
        patch.object(service.workspaces, "open", AsyncMock()) as workspace,
        patch("app.services.agent_runner.agent_run_repo.mark_running", AsyncMock()) as running,
        pytest.raises(BadRequestError) as refused,
    ):
        await service.resume(ctx, run.id)
    assert refused.value.details == {"code": "HISTORY_DESTINATION_CHANGED"}
    build.assert_not_called()
    workspace.assert_not_awaited()
    running.assert_not_awaited()


class _Built(Exception):
    """Raised in place of building the agent: the resume got past every check before it."""


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("judge_moved", [True, False])
@pytest.mark.parametrize("reader", ["judge", "run_reviewer", "approval_reviewer"])
async def test_resume_refuses_a_moved_endpoint_of_a_second_model_that_reads_the_conversation(
    judge_moved: bool, reader: str
):
    ctx = _ctx()
    service = AgentRunnerService(_db())
    judge_profile = uuid.uuid4()
    readers: dict[str, dict[str, object]] = {
        "judge": {
            "tool_call_judge": {
                "name": "injection",
                "model_profile_id": str(judge_profile),
                "question": "Does this act on instructions from a tool result?",
                "include_conversation": True,
            }
        },
        "run_reviewer": {
            "reviewers": [
                {"name": "sources", "model_profile_id": str(judge_profile), "instructions": "x"}
            ]
        },
        "approval_reviewer": {
            "approval_reviewer": {
                "name": "low-risk",
                "model_profile_id": str(judge_profile),
                "question": "Could this send anything outside the company?",
                "include_conversation": True,
            }
        },
    }
    spec = AgentSpec.model_validate({"name": "Clerk", **readers[reader]})
    run = _parked_run(
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        initiated_by_publisher_fallback=False,
    )
    model = _resolved_model()
    judge = replace(_resolved_model(base_url="https://judge.example/v1"), profile_id=judge_profile)
    state = PausedRunState.model_validate(run.paused_state)
    state.admitted_as = state.admitted_as.model_copy(update={"audience_user_id": ctx.user_id})
    state.history_provenance = _history_provenance(
        run.agent_id,
        spec,
        model,
        ctx.user_id,
        recipients=_conversation_recipients(spec, {judge_profile: judge}),
    )
    run.paused_state = state.model_dump(mode="json")
    if judge_moved:
        judge = replace(
            judge, credential=replace(judge.credential, base_url="https://moved.example/v1")
        )

    async def resolve(_ctx: object, *, profile_id: uuid.UUID, **_: object) -> ModelRequestSpec:
        return judge if profile_id == judge_profile else model

    with (
        patch(
            "app.services.agent_registry.organization_assistant_repo.for_agent",
            AsyncMock(return_value=None),
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.claim_parked_run", AsyncMock(return_value=run)
        ),
        patch(
            "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
            AsyncMock(return_value=[]),
        ),
        patch(
            "app.services.agent_runner.agent_repo.get_version",
            AsyncMock(return_value=SimpleNamespace(spec=spec.model_dump(mode="json"))),
        ),
        patch.object(
            service.registry,
            "get",
            AsyncMock(return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")),
        ),
        patch.object(service.models, "resolve", AsyncMock(side_effect=resolve)),
        patch("app.services.agent_runner.build_agent", side_effect=_Built),
        patch.object(service.workspaces, "open", AsyncMock()),
        patch("app.services.agent_runner.agent_run_repo.mark_running", AsyncMock()),
        pytest.raises(Exception) as stopped,
    ):
        await service.resume(ctx, run.id)
    refused = getattr(stopped.value, "details", None) == {"code": "HISTORY_DESTINATION_CHANGED"}
    assert refused is judge_moved


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("topology", ["published", "inline"])
@pytest.mark.parametrize("outcome", ["valid", "changed", "missing_namespace"])
async def test_routine_delegate_consumes_only_its_exact_reviewed_resources(topology, outcome):
    from app.db.models.skill import Skill
    from app.schemas.routine_sources import RoutineSourcePolicy
    from app.services.routine_authority import RoutineAuthority
    from app.services.routine_sources import RoutineSourcesRequired, materialized_behavior

    ctx = _ctx()
    service = AgentRunnerService(_db())
    delegate_id = uuid.uuid4() if topology == "published" else None
    namespace = f"delegate:{uuid.uuid4()}" if topology == "published" else "root:inline:Helper"
    approved = Skill(
        id=uuid.uuid4(), name="policy", description="Policy", content="Approved", resources=[]
    )
    actual = Skill(
        id=approved.id,
        name=approved.name,
        description=approved.description,
        content="Changed" if outcome == "changed" else approved.content,
        resources=[],
    )
    policy = RoutineSourcePolicy(
        mode="reviewed",
        id=uuid.uuid4(),
        consented_by=ctx.subject_id,
        reviewed_at=datetime.now(UTC),
        version_id=uuid.uuid4(),
        scope_hash="a" * 64,
        spec_hash="b" * 64,
        behavior=materialized_behavior([approved], [], namespace=namespace),
    )
    authority = RoutineAuthority(
        routine_id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        user_id=ctx.subject_id,
        root_agent_id=uuid.uuid4(),
        role=ctx.role,
        acts_as_creator=True,
        source_policy=policy,
    )
    parent = {"routine_authority": authority}
    with (
        patch.object(service, "_bound_collections", new=AsyncMock(return_value={})),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[actual])),
        patch.object(service.context, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(service, "_add_mirage_terminal", new=AsyncMock()) as terminal,
    ):
        if outcome != "valid":
            with pytest.raises(RoutineSourcesRequired):
                await service._delegate_resources(
                    ctx,
                    AgentSpec(name="Helper", skill_ids=[approved.id]),
                    agent_id=delegate_id,
                    shared=[],
                    parent_resources=parent,
                    person_id=ctx.subject_id,
                    behavior_namespace=None if outcome == "missing_namespace" else namespace,
                )
            terminal.assert_not_awaited()
            return
        resources = await service._delegate_resources(
            ctx,
            AgentSpec(name="Helper", skill_ids=[approved.id]),
            agent_id=delegate_id,
            shared=[],
            parent_resources=parent,
            person_id=ctx.subject_id,
            behavior_namespace=namespace,
        )
    assert resources["skills"] == [actual]
    assert resources["routine_authority"] is authority
    assert resources["routine_behavior_namespace"] == namespace
    assert "routine_behavior_namespace" not in parent
    terminal.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case",
    ["ok", "dispatch_failure", "scheduled", "foreign_audience", "no_audience", "impersonated"],
)
async def test_personal_context_refresh_uses_the_admitted_interactive_subject(case):
    service = AgentRunnerService(_db())
    prepared = _prepared()
    person = uuid.uuid4()
    finished = prepared.run
    finished.organization_id = uuid.uuid4()
    finished.user_id = person
    finished.initiated_by_publisher_fallback = False
    finished.is_test = False
    finished.parent_run_id = None
    finished.key_scopes = None
    finished.surface = RunSurface.SCHEDULE.value if case == "scheduled" else RunSurface.WEB.value
    prepared.built.deps.audience = (
        None
        if case == "no_audience"
        else SimpleNamespace(user_id=uuid.uuid4() if case == "foreign_audience" else person)
    )
    prepared.built.deps.impersonated = case == "impersonated"
    service._queue_memory_extraction = AsyncMock()
    with (
        patch(
            "app.services.agent_runner.agent_run_repo.finish_run",
            new=AsyncMock(return_value=finished),
        ),
        patch("app.services.agent_runner.RoutineHealthService.run_result", new=AsyncMock()),
        patch(
            "app.services.proactive.ProactiveService.queue_context_change",
            new=AsyncMock(
                side_effect=RuntimeError("queue unavailable")
                if case == "dispatch_failure"
                else None
            ),
        ) as queue,
    ):
        await service.finish(prepared, status=RunStatus.COMPLETED)
    if case in {"ok", "dispatch_failure"}:
        queue.assert_awaited_once_with(finished.organization_id, person)
    else:
        queue.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.security
async def test_legacy_delegated_approval_cannot_resume_on_an_unverified_workspace() -> None:
    service = AgentRunnerService(_db())
    run = _parked_run(
        paused_state={
            "messages": [],
            "tool_call_ids": {},
            "delegations": [
                {"tool_call_id": "task-a", "task_id": "child-a", "subagent": "research"}
            ],
        }
    )
    with (
        patch(
            "app.services.agent_runner.agent_run_repo.claim_parked_run",
            new=AsyncMock(return_value=run),
        ),
        pytest.raises(BadRequestError, match="workspace target pinning") as refused,
    ):
        await service.resume(_ctx(), run.id)
    assert refused.value.details["code"] == "DELEGATED_WORKSPACE_UNVERIFIED"


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("audience", ["room", "publisher", "public", "workflow"])
async def test_project_reference_never_reaches_an_unverified_audience_before_model_build(
    audience: str,
) -> None:
    ctx = replace(_ctx(), subject_is_publisher_fallback=audience == "publisher")
    service = AgentRunnerService(_db())
    agent = MagicMock(
        id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
    )
    project = SimpleNamespace(id=uuid.uuid4())
    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, AgentSpec(name="Writer"), agent.current_version_id)),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
        ),
        patch(
            "app.services.agent_runner.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ),
        patch(
            "app.services.agent_runner.ProjectService.for_run", new=AsyncMock(return_value=project)
        ),
        patch("app.services.agent_runner._in_project") as reference,
        patch("app.services.agent_runner.build_agent") as build,
        patch.object(service.workspaces, "open", new=AsyncMock()) as opening,
        pytest.raises(AuthorizationError, match="project context cannot be disclosed"),
    ):
        await service.prepare(
            ctx,
            agent.id,
            conversation_id=uuid.uuid4(),
            surface=RunSurface.WORKFLOW if audience == "workflow" else RunSurface.WEB,
            memory_room_key="room:mattermost:channel" if audience == "room" else None,
            public_origin=audience == "public",
        )
    reference.assert_not_called()
    build.assert_not_called()
    opening.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("case", ["local", "no_project", "files_only"])
async def test_project_executor_refusal_precedes_run_and_workspace_admission(case: str) -> None:
    from app.schemas.local_target import LocalTarget

    service = AgentRunnerService(_db())
    agent = MagicMock(
        id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
    )
    project = (
        None
        if case == "no_project"
        else SimpleNamespace(
            id=uuid.uuid4(),
            name="Launch",
            description=None,
            instructions=None,
            backend="state" if case == "files_only" else "service",
            sandbox_connection_id=None,
            runtime=None,
        )
    )
    expected = {
        "local": "active local computer target",
        "no_project": "Select a conversation project",
        "files_only": "stores files only",
    }[case]
    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, AgentSpec(name="Writer"), agent.current_version_id)),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(return_value=_resolved_model("gpt-4.1"))
        ),
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch(
            "app.services.agent_runner.ProjectService.for_run", new=AsyncMock(return_value=project)
        ),
        patch("app.services.agent_runner.agent_run_repo.create_run", new=AsyncMock()) as create,
        patch.object(service.workspaces, "open", new=AsyncMock()) as opened,
        pytest.raises(BadRequestError, match=expected),
    ):
        await service.prepare(
            _ctx(),
            agent.id,
            conversation_id=uuid.uuid4(),
            project_execution_target="project",
            local=LocalTarget(folder="/approved", mode="full_access") if case == "local" else None,
        )
    create.assert_not_awaited()
    opened.assert_not_awaited()


@pytest.mark.anyio
async def test_independent_agent_executor_flush_failure_marks_completed_run_failed() -> None:
    from app.core.exceptions import ExternalServiceError
    from app.services.sandbox_workspace import WorkspaceFlushFailure

    service = AgentRunnerService(_db())
    ledger = SpendLedger()
    ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")
    prepared = _prepared(ledger)
    prepared.project_workspace = SimpleNamespace(
        workspace=MagicMock(),
        agent_workspace=None,
        origins={},
        conversation_project_id=None,
        close_agent=AsyncMock(
            return_value=WorkspaceFlushFailure(
                ExternalServiceError(message="Agent files could not be saved", details={})
            )
        ),
        stop_admission=MagicMock(),
    )
    with patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish:
        await service.finish(prepared, status=RunStatus.COMPLETED)
    recorded = finish.call_args.kwargs
    assert recorded["status"] == RunStatus.FAILED.value
    assert recorded["error"] == "Agent files could not be saved"
    assert recorded["cost_usd"] == Decimal("2.00")
    prepared.project_workspace.close_agent.assert_awaited_once_with(keep_spills=False)


@pytest.mark.anyio
@pytest.mark.parametrize("local_folder", [None, "/approved"])
async def test_project_run_origin_keeps_native_files_in_the_agent_namespace(
    local_folder: str | None,
) -> None:
    from app.schemas.local_target import LocalTarget
    from app.services.agent_runner import AdmittedAs

    db = _db()
    service = AgentRunnerService(db)
    prepared = _prepared()
    prepared.workspace = _sandbox(StateBackend())
    prepared.workspace.row_id = uuid.uuid4()
    project_id = uuid.uuid4()
    prepared.admitted_as = AdmittedAs(
        local=None if local_folder is None else LocalTarget(folder=local_folder, mode="full_access")
    )
    prepared.project_workspace = SimpleNamespace(
        workspace=prepared.workspace.workspace,
        agent_workspace=None,
        origins={},
        conversation_project_id=project_id,
        close_agent=AsyncMock(return_value=None),
        stop_admission=MagicMock(),
    )
    with (
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()),
        patch(
            "app.services.agent_runner.agent_run_repo.record_workspace_origins", new=AsyncMock()
        ) as origins,
        patch.object(service.workspaces, "close", new=AsyncMock(return_value=None)),
    ):
        await service.finish(prepared, status=RunStatus.COMPLETED)
    expected = {"kind": "agent", "workspace_id": str(prepared.workspace.row_id)}
    if local_folder is None:
        expected.update(kind="project", project_id=str(project_id))
    origins.assert_awaited_once_with(db, run=prepared.run, origins=[expected])


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("recorded_project", [True, False])
async def test_preparation_briefs_and_materialises_agent_skills_in_its_own_executor(
    recorded_project: bool,
) -> None:
    from types import SimpleNamespace
    from unittest.mock import patch
    from uuid import uuid4

    from tests.workspaces import document_workspace

    project_document, agent_document = StateBackend(), StateBackend()
    staged, agent = _sandbox(project_document), _sandbox(agent_document)
    staged.briefing = "PROJECT_ONLY_TOOLCHAIN_SENTINEL"
    if not recorded_project:
        staged.workspace = document_workspace(project_document)
    project = MagicMock(
        id=uuid4(),
        description=None,
        instructions="Reference only.",
        backend="state",
        sandbox_connection_id=None,
        runtime=None,
        workspace_generation=uuid4(),
    )
    project.name = "Reference project"
    spec = AgentSpec.model_validate(
        {
            "name": "Worker",
            "capabilities": [{"id": "sandbox", "config": {"backend": "service"}}],
        }
    )
    with patch(
        "app.services.agent_runner.ProjectService.for_run", new=AsyncMock(return_value=project)
    ):
        prepared, instructions, *_ = await TestAThreadsEarlierAttachmentsAreBroughtBack._prepare(
            staged,
            None,
            spec=spec,
            use_workspace=not recorded_project,
            resolve_skills=AsyncMock(return_value=[_skill()]),
        )
    assert "PROJECT_ONLY_TOOLCHAIN_SENTINEL" not in instructions
    assert "Bound skill files are prepared only in your agent workspace" in instructions
    assert "original files under the server-provided PROJECT_DIR" in instructions
    assert "without transferring or uploading them again" in instructions
    assert "explicit shared result paths under PROJECT_DIR" in instructions
    assert project_document.files == {}
    factory = prepared.project_workspace.open_agent_executor
    with patch(
        "app.services.agent_runner.SandboxWorkspaceService",
        return_value=SimpleNamespace(open=AsyncMock(return_value=agent)),
    ):
        assert await factory(_db(), _ctx()) is agent
    assert agent_document.files == {}
    await agent.workspace.exists("first-use")
    assert agent_document.read_bytes(f"{SKILLS_ROOT}/reconcile/reconcile.py") == b"print('ok')"
    assert project_document.files == {}
    assert prepared.materialised_skills is not None


@pytest.mark.anyio
@pytest.mark.parametrize("failure", [TimeoutError("revoke timed out"), RuntimeError("cleanup bug")])
async def test_mount_cleanup_failure_still_settles_run_and_spend(failure, caplog) -> None:
    service = AgentRunnerService(_db())
    ledger = SpendLedger()
    ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")
    prepared = _prepared(ledger)
    prepared.project_workspace = SimpleNamespace(
        workspace=MagicMock(),
        agent_workspace=None,
        origins={},
        conversation_project_id=None,
        close_agent=AsyncMock(side_effect=failure),
        stop_admission=MagicMock(),
    )
    with patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish:
        await service.finish(
            prepared,
            status=RunStatus.AWAITING_APPROVAL,
            paused_state=PausedRunState(
                messages=[],
                tool_call_ids={},
            ),
        )
    recorded = finish.call_args.kwargs
    assert recorded["status"] == RunStatus.FAILED.value
    assert recorded["error"] == "Project filesystem access could not be released"
    assert recorded["cost_usd"] == Decimal("2.00")
    assert "Project filesystem cleanup failed" in caplog.text
    prepared.project_workspace.close_agent.assert_awaited_once_with(keep_spills=True)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "named_parent,named_specialist", [(False, False), (False, True), (True, False)]
)
@pytest.mark.parametrize("role", [OrgRoleName.OWNER, OrgRoleName.MEMBER])
async def test_chat_model_selection_preserves_the_published_model_for_members(
    named_parent: bool, named_specialist: bool, role: OrgRoleName
) -> None:
    from app.services.agent_defaults import STARTER
    from app.services.shipped_agents import ShippedAgentService

    ctx = replace(_ctx(), role=role)
    service = AgentRunnerService(_db())
    agent = MagicMock(
        id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
    )
    template = ShippedAgentService(_db())._template(STARTER)
    spec = AgentSpec.model_validate(
        {
            "name": template.name,
            "capabilities": [
                binding for binding in template.capabilities if binding["id"] == "subagents"
            ],
        }
    )
    selected, parent_profile, specialist_profile = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    if named_parent:
        spec = spec.model_copy(update={"model_profile_id": parent_profile})
    if named_specialist:
        wire = spec.model_dump(mode="json")
        wire["capabilities"][0]["config"]["inline"][0]["model_profile_id"] = str(specialist_profile)
        spec = AgentSpec.model_validate(wire)
    calls = []

    async def resolve(_ctx, *, profile_id=None, decision=False):
        if profile_id is None:
            raise NotFoundError(message="This agent has no model selected")
        calls.append(profile_id)
        return _resolved_model()

    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch.object(service.registry, "accessible_delegates", AsyncMock(return_value=[])),
        patch.object(service.models, "resolve", AsyncMock(side_effect=resolve)),
        patch.object(service.skills, "resolve_for_agent", AsyncMock(return_value=[])),
        patch(
            "app.services.agent_runner.agent_run_repo.create_run",
            AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ),
        patch("app.services.agent_runner.build_agent", return_value=MagicMock()),
    ):
        prepared = await service.prepare(
            ctx, agent.id, surface=RunSurface.WEB, model_profile_id=selected
        )
    inherited = parent_profile if named_parent else selected
    effective = inherited if role is OrgRoleName.MEMBER else selected
    assert calls == [
        effective,
        specialist_profile if named_specialist else inherited,
        inherited,
        inherited,
    ]
    assert prepared.spec.model_profile_id == inherited
    assert spec.model_profile_id == (parent_profile if named_parent else None)
    assert prepared.run is not None


class TestARunRefusedWhilePreparing:
    """A new run's row is never left `running` by a refusal before it starts (#3934)."""

    @staticmethod
    async def _prepare(
        refusal: Exception, *, created: bool = True, broken_session: bool = False
    ) -> tuple[MagicMock, AsyncMock]:
        from app.db.models.agent_run import AgentRun

        db = _db()
        db.is_active = not broken_session
        service = AgentRunnerService(db)
        agent = MagicMock(
            id=uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
        )
        spec = AgentSpec(name="Ops")
        run = AgentRun(status=RunStatus.RUNNING.value)

        async def assemble(*args: object, **kwargs: Any) -> None:
            if created:
                kwargs["new_run"].row = run
            raise refusal

        with (
            patch.object(
                service.registry,
                "get_runnable_spec",
                new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
            ),
            patch.object(service, "_assemble", new=assemble),
            patch.object(
                service, "_with_environment_observability", new=AsyncMock(return_value=spec)
            ),
            patch("app.services.agent_runner.agent_run_repo.finish_run", AsyncMock()) as finish,
            pytest.raises(type(refusal)),
        ):
            await service.prepare(_ctx(), agent.id, surface=RunSurface.MATTERMOST)
        return run, finish

    @pytest.mark.anyio
    async def test_a_busy_workspace_ends_the_new_run_as_failed_with_its_reason(self):
        from app.core.exceptions import AlreadyExistsError

        busy = "This conversation's workspace has an active writer or an unresolved revert."
        run, finish = await self._prepare(AlreadyExistsError(message=busy))

        finish.assert_awaited_once()
        assert finish.await_args.kwargs["run"] is run
        assert finish.await_args.kwargs["status"] == RunStatus.FAILED.value
        assert finish.await_args.kwargs["error"] == busy
        assert finish.await_args.kwargs["ended_at"] is not None

    @pytest.mark.anyio
    async def test_an_unexpected_failure_is_recorded_without_its_text(self):
        _run, finish = await self._prepare(RuntimeError("secret detail"))

        assert finish.await_args.kwargs["error"] == "The run could not be prepared."

    @pytest.mark.anyio
    async def test_a_refusal_before_the_row_writes_nothing(self):
        _run, finish = await self._prepare(BadRequestError(message="no"), created=False)

        finish.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_broken_transaction_is_left_to_roll_the_row_back(self):
        _run, finish = await self._prepare(RuntimeError("db gone"), broken_session=True)

        finish.assert_not_awaited()


class TestAConversationWithThePerson:
    """Where a waivable platform tool's `never` stands (#3959)."""

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("case", "conversation", "shared", "expected"),
        [
            ("no conversation", None, False, False),
            ("the person's own chat", {"project_id": None}, False, False),
            ("a project chat", {"project_id": uuid.uuid4()}, False, True),
            (
                "another organization's project",
                {"project_id": uuid.uuid4(), "other": True},
                False,
                False,
            ),
            # Any share counts: a public link or a view share shows the next turns too.
            ("a chat shared at all", {"project_id": None}, True, True),
        ],
    )
    async def test_who_else_reads_the_conversation(
        self,
        case: str,
        conversation: dict[str, object] | None,
        shared: bool,
        expected: bool,
    ) -> None:
        ctx = self._ctx()
        row = (
            None
            if conversation is None
            else SimpleNamespace(
                project_id=conversation["project_id"],
                organization_id=uuid.uuid4() if conversation.get("other") else ctx.organization_id,
            )
        )
        service = AgentRunnerService(_db())
        with (
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.agent_runner.conversation_share_repo.has_reader_share",
                new=AsyncMock(return_value=shared),
            ),
        ):
            read = await service._read_by_others(
                ctx, None if conversation is None else uuid.uuid4()
            )

        assert read is expected, case

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("shared_with", "permission"),
        [(None, "view"), (uuid.uuid4(), "view"), (uuid.uuid4(), "edit")],
        ids=["a public link", "a member to view", "a member to edit"],
    )
    async def test_any_share_is_somebody_else_reading(
        self, shared_with: uuid.UUID | None, permission: str
    ) -> None:
        """A public link or a view share shows the owner's next turns to others, so
        the person's own day and a waived confirmation stay out of them too."""
        ctx = self._ctx()
        service = AgentRunnerService(_db())
        own_chat = SimpleNamespace(project_id=None, organization_id=ctx.organization_id)
        with (
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=own_chat),
            ),
            patch(
                "app.services.agent_runner.conversation_share_repo.get_shares_for_conversation",
                new=AsyncMock(
                    return_value=[SimpleNamespace(shared_with=shared_with, permission=permission)]
                ),
            ),
        ):
            assert await service._read_by_others(ctx, uuid.uuid4()) is True

    @staticmethod
    def _ctx(**fields: object) -> AuthContext:
        return AuthContext(
            user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member", **fields
        )

    def test_the_person_s_own_chat_and_direct_messages_are(self) -> None:
        from app.agents.audience import RunAudience
        from app.services.agent_runner import _with_the_person

        audience = RunAudience(user_id=uuid.uuid4())

        assert _with_the_person(self._ctx(), audience, surface=RunSurface.WEB, routine=False)
        assert _with_the_person(self._ctx(), audience, surface=RunSurface.SLACK, routine=False)

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("case", "audience", "fields", "surface", "routine"),
        [
            ("a room", {"room_key": "room:slack:C1"}, {}, RunSurface.SLACK, False),
            ("a shared chat", {"shared_transcript": True}, {}, RunSurface.WEB, False),
            ("a visitor", {"user_id": None}, {}, RunSurface.EMBED, False),
            ("a routine", {}, {}, RunSurface.SCHEDULE, True),
            ("an event trigger", {}, {"fired_as_creator": "event"}, RunSurface.WEB, False),
            ("a schedule as its creator", {}, {"routine_id": uuid.uuid4()}, RunSurface.WEB, False),
            ("a workflow step", {}, {}, RunSurface.WORKFLOW, False),
            ("the API", {}, {}, RunSurface.API, False),
        ],
    )
    def test_nobody_watching_or_somebody_else_reading_is_not(
        self,
        case: str,
        audience: dict[str, object],
        fields: dict[str, object],
        surface: RunSurface,
        routine: bool,
    ) -> None:
        from app.agents.audience import RunAudience
        from app.services.agent_runner import _with_the_person

        heard = RunAudience(**{"user_id": uuid.uuid4(), **audience})

        assert not _with_the_person(self._ctx(**fields), heard, surface=surface, routine=routine), (
            case
        )


@pytest.mark.anyio
class TestPreparedRunConversationId:
    """Every text run of a conversation must carry its AgenticOS conversation id."""

    @staticmethod
    def _instrumented_prepared(
        conversation_id: uuid.UUID | None,
    ) -> tuple[PreparedRun, InMemorySpanExporter]:
        exporter = InMemorySpanExporter()
        provider = TracerProvider(shutdown_on_exit=False)
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        agent = Agent(TestModel(custom_output_text="pong"))
        agent.instrument = InstrumentationSettings(tracer_provider=provider)

        prepared = _prepared(conversation_id=conversation_id)
        prepared.built.agent = agent
        prepared.built.usage_limits = UsageLimits()
        prepared.built.deps.run_person = None
        prepared.built.deps.impersonated = False
        return prepared, exporter

    @staticmethod
    def _span_conversation_id(exporter: InMemorySpanExporter) -> str:
        runs = [s for s in exporter.get_finished_spans() if s.name.startswith("invoke_agent")]
        assert runs
        attributes = runs[-1].attributes
        assert attributes is not None
        conversation_id = attributes.get("gen_ai.conversation.id")
        assert isinstance(conversation_id, str)
        return conversation_id

    async def test_execute_passes_conversation_id_to_agent_run_span(self) -> None:
        conversation_id = uuid.uuid4()
        prepared, exporter = self._instrumented_prepared(conversation_id)

        await prepared.execute("ping", message_history=None, deferred_tool_results=None)

        assert self._span_conversation_id(exporter) == str(conversation_id)

    async def test_iterate_passes_conversation_id_to_agent_iter_span(self) -> None:
        conversation_id = uuid.uuid4()
        prepared, exporter = self._instrumented_prepared(conversation_id)

        async with prepared.iterate("ping", message_history=None) as iteration:
            async for _node in iteration:
                pass

        assert self._span_conversation_id(exporter) == str(conversation_id)

    async def test_a_fork_uses_its_own_id_over_the_original_checkpoint(self) -> None:
        source_id = str(uuid.uuid4())
        fork_id = uuid.uuid4()
        prepared, exporter = self._instrumented_prepared(fork_id)
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("ping")], conversation_id=source_id),
            ModelResponse(parts=[TextPart("pong")], conversation_id=source_id),
        ]

        await prepared.execute("again", message_history=history, deferred_tool_results=None)

        assert self._span_conversation_id(exporter) == str(fork_id)

    async def test_execute_allows_missing_conversation_id(self) -> None:
        prepared, exporter = self._instrumented_prepared(None)

        await prepared.execute("ping", message_history=None, deferred_tool_results=None)

        assert self._span_conversation_id(exporter)
