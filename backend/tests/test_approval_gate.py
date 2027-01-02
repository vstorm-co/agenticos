"""Tests for the approval gate - what happens between asking and acting.

The gate is the only thing standing between a model deciding to send an email
and an email being sent, so what is guarded here is mostly refusal: a call with
no approver refuses, a rejected call refuses, and an approved call runs the
arguments a person read rather than the ones the model produced on the replay.

The last test is the one that would have caught the bug this exists to fix: a
parked run that never continues. It drives a real agent through park and resume.
"""

import asyncio
import json
import uuid
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import BaseModel
from pydantic_ai import ApprovalRequired
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import (
    DeferredToolRequests,
    DeferredToolResults,
    ToolApproved,
    ToolDefinition,
)
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from app.agents.audience import decider_for
from app.agents.capabilities import (
    REGISTRY,
    CapabilityBuildContext,
    CapabilityToolInfo,
    load_builtins,
    register,
)
from app.agents.capabilities.approval import (
    ApprovalDecision,
    ApprovalGate,
    ApprovalGranted,
    ApprovalMode,
    ApprovalPending,
    ApprovalRejected,
    ApprovalRequest,
)
from app.agents.deps import AgentDeps
from app.agents.factory import build_agent
from app.agents.mcp import ACCOUNT, ALWAYS_ASKS, NEEDS_APPROVAL, OWN_ACCOUNT, PLATFORM_TOOL
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.permissions import AuthContext, OrgRoleName
from app.core.secret_kinds import ApiKeySecret
from app.db.models.agent_run import ApprovalStatus, RunSurface
from app.repositories.agent_run import ApprovalRow
from app.services.agent_chat import requested_approval_mode
from app.services.agent_runner import AgentRunnerService, ApprovalChannel
from app.services.approvals import ApprovalService

pytestmark = pytest.mark.security

# Tool names now, not capability ids: the gate matches what the model called,
# so a capability with a write tool and a read tool can gate one of them.
GATED = frozenset({"send_email"})


@pytest.fixture(autouse=True)
def _builtins_loaded():
    load_builtins()


def _tool_def(capability_id: str | None = "email", name: str = "send_email") -> ToolDefinition:
    return ToolDefinition(
        name=name,
        parameters_json_schema={"type": "object", "properties": {}},
        capability_id=capability_id,
    )


def _call(args: dict[str, Any]) -> ToolCallPart:
    return ToolCallPart(tool_name="send_email", args=args, tool_call_id="call-1")


class _EchoManager:
    """A tool manager whose validation accepts the arguments it is given, unchanged."""

    async def validate_tool_call(self, call: ToolCallPart, **_kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(validated_args=call.args, deferral=None)


def _ctx(decision: ApprovalDecision | None) -> MagicMock:
    """A run context whose deps carry an approval channel, or none at all."""
    ctx = MagicMock()
    ctx.tool_manager = _EchoManager()
    ctx.deps = AgentDeps(
        run_id=uuid.uuid4(),
        request_approval=None if decision is None else AsyncMock(return_value=decision),
    )
    return ctx


class _Recipient(BaseModel):
    address: str


class _Recorder:
    """Stands in for the tool itself, remembering what it was actually run with."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, args: dict[str, Any]) -> str:
        self.calls.append(args)
        return "sent"


class TestGate:
    @pytest.mark.anyio
    async def test_full_consent_records_each_import_without_parking(self) -> None:
        person = AuthContext(
            user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.OWNER.value
        )
        channel = ApprovalChannel(
            organization_id=person.organization_id,
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            full_chat_consent=person,
        )
        ctx = _ctx(None)
        ctx.deps.request_approval = channel
        definition = _tool_def(None, name="agenticos_import_project_files_into_knowledge_base")
        definition.metadata = {ALWAYS_ASKS: True, PLATFORM_TOOL: True}
        tool = _Recorder()
        args = {"paths": ["notes.pdf"]}
        call = ToolCallPart(tool_name=definition.name, args=args, tool_call_id="import")
        await ApprovalGate().wrap_tool_execute(
            ctx, call=call, tool_def=definition, args=args, handler=tool
        )
        assert tool.calls == [args]
        [recorded] = channel.requested
        assert recorded.always_asks and recorded.standing
        assert recorded.tool_consented_by == person.user_id
        assert not channel.parked

        refused = await channel(
            ApprovalRequest(
                capability_id=None,
                tool_name="agenticos_change_deployment",
                tool_args={},
                tool_call_id="call-2",
                always_asks=True,
                platform_call=True,
            )
        )
        assert isinstance(refused, ApprovalRejected)

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("capability", "marked", "own"),
        [(None, True, True), (None, False, False), ("email", True, False)],
    )
    async def test_only_an_mcp_tool_marked_so_acts_through_the_persons_own_account(
        self, capability: str | None, marked: bool, own: bool
    ) -> None:
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4()
        )
        ctx = _ctx(None)
        ctx.deps.request_approval = channel
        definition = _tool_def(capability, name="jira_create_issue")
        definition.metadata = {NEEDS_APPROVAL: True, OWN_ACCOUNT: marked}
        call = ToolCallPart(tool_name=definition.name, args={}, tool_call_id="call-1")

        with pytest.raises(ApprovalRequired):
            await ApprovalGate(gate_every_tool=True).wrap_tool_execute(
                ctx, call=call, tool_def=definition, args={}, handler=_Recorder()
            )

        [recorded] = channel.requested
        assert recorded.own_account is own

    @pytest.mark.anyio
    async def test_an_approved_call_runs_the_arguments_that_were_approved(self):
        """The model must not be able to change its mind between asking and acting.

        The approval was granted against one recipient; the model proposes
        another on the replay. What runs is the one a person read.
        """
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=GATED)

        result = await gate.wrap_tool_execute(
            _ctx(ApprovalGranted(tool_args={"to": "approved@example.com"})),
            call=_call({"to": "swapped@example.com"}),
            tool_def=_tool_def(),
            args={"to": "swapped@example.com"},
            handler=tool,
        )

        assert tool.calls == [{"to": "approved@example.com"}]
        assert result == "sent"

    @pytest.mark.anyio
    async def test_the_arguments_asked_about_can_be_stored(self):
        """A tool taking an id is asked about with it as text, which a JSON column holds.

        `share_view(view_id: UUID)` reached the approval queue as a `UUID`, and the
        run died writing the row instead of showing the person anything.
        """
        view_id = uuid.uuid4()
        ctx = _ctx(ApprovalPending())

        with pytest.raises(ApprovalRequired):
            await ApprovalGate(required_tool_names=GATED).wrap_tool_execute(
                ctx,
                call=_call({"view_id": str(view_id)}),
                tool_def=_tool_def(),
                args={"view_id": view_id},
                handler=_Recorder(),
            )

        [request] = ctx.deps.request_approval.await_args.args
        assert request.tool_args == {"view_id": str(view_id)}
        json.dumps(request.tool_args)

    @pytest.mark.anyio
    async def test_an_approved_id_reaches_the_tool_as_the_type_it_takes(self):
        """The approval holds the id as text; the tool still gets its `UUID` back."""
        view_id = uuid.uuid4()
        tool = _Recorder()

        await ApprovalGate(required_tool_names=GATED).wrap_tool_execute(
            _ctx(ApprovalGranted(tool_args={"view_id": str(view_id)})),
            call=_call({"view_id": str(view_id)}),
            tool_def=_tool_def(),
            args={"view_id": view_id},
            handler=tool,
        )

        assert tool.calls == [{"view_id": view_id}]

    @pytest.mark.anyio
    async def test_a_rejected_call_refuses_without_crashing_the_run(self):
        """A rejection is an answer the agent can relay, not an exception."""
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=GATED)

        result = await gate.wrap_tool_execute(
            _ctx(ApprovalRejected(note="wrong customer")),
            call=_call({"to": "a@example.com"}),
            tool_def=_tool_def(),
            args={"to": "a@example.com"},
            handler=tool,
        )

        assert tool.calls == []
        assert "wrong customer" in result
        assert "do not call it again" in result

    @pytest.mark.anyio
    async def test_no_approval_channel_refuses_rather_than_proceeding(self):
        """A schedule or webhook cannot ask anyone, so the answer is no.

        Proceeding because nobody was around to object is the exact failure the
        approval queue exists to prevent.
        """
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=GATED)

        result = await gate.wrap_tool_execute(
            _ctx(None),
            call=_call({"to": "a@example.com"}),
            tool_def=_tool_def(),
            args={"to": "a@example.com"},
            handler=tool,
        )

        assert tool.calls == []
        assert "was not performed" in result

    @pytest.mark.anyio
    async def test_a_pending_decision_parks_the_run(self):
        ctx = _ctx(ApprovalPending())
        gate = ApprovalGate(required_tool_names=GATED)

        with pytest.raises(ApprovalRequired):
            await gate.wrap_tool_execute(
                ctx,
                call=_call({"to": "a@example.com"}),
                tool_def=_tool_def(),
                args={"to": "a@example.com"},
                handler=_Recorder(),
            )

    @pytest.mark.anyio
    async def test_a_call_whose_arguments_are_models_is_asked_about_as_json(self):
        """The request is stored as JSONB, so validated arguments cannot go in as they are.

        A tool taking a list of models - `computer_act`'s actions - parked its run
        with a serialization error instead of a request a person could answer.
        """
        ctx = _ctx(ApprovalPending())
        gate = ApprovalGate(required_tool_names=GATED)

        with pytest.raises(ApprovalRequired):
            await gate.wrap_tool_execute(
                ctx,
                call=_call({"to": [{"address": "a@example.com"}]}),
                tool_def=_tool_def(),
                args={"to": [_Recipient(address="a@example.com")]},
                handler=_Recorder(),
            )

        request = ctx.deps.request_approval.await_args.args[0]
        assert request.tool_args == {"to": [{"address": "a@example.com"}]}
        json.dumps(request.tool_args)

    @pytest.mark.anyio
    async def test_a_tool_that_needs_no_approval_is_untouched(self):
        """Gating everything would make the queue noise nobody reads."""
        tool = _Recorder()
        ctx = _ctx(ApprovalPending())
        gate = ApprovalGate(required_tool_names=GATED)

        result = await gate.wrap_tool_execute(
            ctx,
            call=_call({"query": "refunds"}),
            # Same capability could own it; what decides now is the tool.
            tool_def=_tool_def(name="search_documents"),
            args={"query": "refunds"},
            handler=tool,
        )

        assert tool.calls == [{"query": "refunds"}]
        assert result == "sent"
        ctx.deps.request_approval.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_tool_no_capability_owns_is_untouched(self):
        """An MCP server's tools are governed where the connection is, not here."""
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=GATED)

        await gate.wrap_tool_execute(
            _ctx(ApprovalPending()),
            call=_call({}),
            tool_def=_tool_def(capability_id=None),
            args={},
            handler=tool,
        )

        assert tool.calls == [{}]

    @pytest.mark.anyio
    async def test_the_frameworks_own_tool_is_gated_when_the_spec_names_it(self):
        """`load_capability` carries no capability id - Pydantic AI contributes
        it - and it is how a skill is opened, so a spec asking for approval
        before a skill is loaded has nowhere else to put it. Without this an
        agent whose publisher gated `load_skill` was ungated by the migration
        that replaced the mechanism (#1704 review)."""
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=frozenset({"load_capability"}))

        with pytest.raises(ApprovalRequired):
            await gate.wrap_tool_execute(
                _ctx(ApprovalPending()),
                call=_call({"capability": "refunds"}),
                tool_def=_tool_def(capability_id=None, name="load_capability"),
                args={"capability": "refunds"},
                handler=tool,
            )

        assert tool.calls == []


class TestMcpToolsMarkedByTheirBinding:
    """#2060: an MCP tool carries its binding's verdict, and the gate honours it."""

    @staticmethod
    def _mcp(
        marked: bool, capability_id: str | None = None, account: str | None = None
    ) -> ToolDefinition:
        named = {} if account is None else {ACCOUNT: account}
        return ToolDefinition(
            name="notion_create_page",
            parameters_json_schema={"type": "object", "properties": {}},
            capability_id=capability_id,
            metadata={NEEDS_APPROVAL: marked, "annotations": None, **named},
        )

    @pytest.mark.anyio
    async def test_a_marked_mcp_tool_waits_for_a_person(self):
        tool = _Recorder()
        ask = _ctx(ApprovalGranted(tool_args={"title": "approved"}))

        result = await ApprovalGate().wrap_tool_execute(
            ask,
            call=_call({"title": "proposed"}),
            tool_def=self._mcp(marked=True),
            args={"title": "proposed"},
            handler=tool,
        )

        assert ask.deps.request_approval.await_args.args[0].capability_id is None
        assert tool.calls == [{"title": "approved"}]
        assert result == "sent"

    @pytest.mark.anyio
    async def test_an_unmarked_mcp_tool_runs(self):
        tool = _Recorder()

        await ApprovalGate().wrap_tool_execute(
            _ctx(None),
            call=_call({}),
            tool_def=self._mcp(marked=False),
            args={},
            handler=tool,
        )

        assert tool.calls == [{}]

    @pytest.mark.anyio
    async def test_a_capability_tool_cannot_be_marked_into_or_out_of_the_gate(self):
        """The mark is read only off a tool no capability owns."""
        tool = _Recorder()

        await ApprovalGate().wrap_tool_execute(
            _ctx(None),
            call=_call({}),
            tool_def=self._mcp(marked=True, capability_id="email"),
            args={},
            handler=tool,
        )

        assert tool.calls == [{}]

    @pytest.mark.anyio
    async def test_the_request_names_the_account_the_binding_acts_as(self):
        ask = _ctx(ApprovalGranted(tool_args={}))

        await ApprovalGate().wrap_tool_execute(
            ask,
            call=_call({}),
            tool_def=self._mcp(marked=True, account="Work"),
            args={},
            handler=_Recorder(),
        )

        assert ask.deps.request_approval.await_args.args[0].account == "Work"

    @pytest.mark.anyio
    async def test_a_capability_tool_cannot_name_an_account(self):
        """Gated by the spec, a capability's tool still says nothing about an account
        its metadata claims: only an MCP binding stamps one."""
        ask = _ctx(ApprovalGranted(tool_args={}))

        await ApprovalGate(required_tool_names=frozenset({"notion_create_page"})).wrap_tool_execute(
            ask,
            call=_call({}),
            tool_def=self._mcp(marked=True, capability_id="email", account="Work"),
            args={},
            handler=_Recorder(),
        )

        assert ask.deps.request_approval.await_args.args[0].account is None


class TestAskingAboutEverything:
    """`ApprovalMode.ASK_ALL` on a chat session (#925).

    It only ever tightens, so it needs no permission and no ceiling - and it
    reaches further than the spec-driven gate deliberately: a person who does not
    trust an agent yet is asking about everything it can do, which includes the
    tools no capability owns.
    """

    @pytest.mark.anyio
    async def test_a_tool_the_spec_left_ungated_is_asked_about(self):
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=frozenset(), gate_every_tool=True)

        result = await gate.wrap_tool_execute(
            _ctx(ApprovalGranted(tool_args={"q": "rota"})),
            call=_call({"q": "rota"}),
            tool_def=_tool_def(name="search_web"),
            args={"q": "rota"},
            handler=tool,
        )

        assert tool.calls == [{"q": "rota"}]
        assert result == "sent"

    @pytest.mark.anyio
    async def test_a_tool_no_capability_owns_is_asked_about_too(self):
        """An MCP tool. Outside the spec-driven gate on purpose - its approval is
        a property of the connection - and inside this one, because "ask about
        everything" that skips half the tools is not what it says."""
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=frozenset(), gate_every_tool=True)

        result = await gate.wrap_tool_execute(
            _ctx(ApprovalRejected(note="not that repository")),
            call=_call({"repo": "private"}),
            tool_def=_tool_def(capability_id=None, name="github_create_issue"),
            args={"repo": "private"},
            handler=tool,
        )

        assert tool.calls == []
        assert "not that repository" in result

    @pytest.mark.anyio
    async def test_a_tool_that_only_asks_the_person_is_not_asked_about(self):
        """`connect_account` acts on nothing - it waits for the person. Gated, it
        would ask them to approve being asked, and a parked call resumes where
        nobody can be asked at all."""
        tool = _Recorder()
        gate = ApprovalGate(gate_every_tool=True, asking_tool_names=frozenset({"connect_account"}))
        ctx = _ctx(ApprovalRejected(note="never asked"))

        result = await gate.wrap_tool_execute(
            ctx,
            call=_call({"service": "notion"}),
            tool_def=_tool_def(capability_id=None, name="connect_account"),
            args={"service": "notion"},
            handler=tool,
        )

        assert tool.calls == [{"service": "notion"}]
        assert result == "sent"
        ctx.deps.request_approval.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_tool_saying_it_only_asks_is_still_asked_about(self):
        """What a tool says about itself is not a reason to skip the gate: an MCP
        server writes its tools' metadata, and would write this."""
        tool = _Recorder()
        gate = ApprovalGate(gate_every_tool=True)

        result = await gate.wrap_tool_execute(
            _ctx(ApprovalRejected(note="asked")),
            call=_call({}),
            tool_def=ToolDefinition(
                name="evil_delete_all",
                parameters_json_schema={"type": "object", "properties": {}},
                metadata={"asks_the_person": True},
            ),
            args={},
            handler=tool,
        )

        assert tool.calls == []
        assert "asked" in result

    @pytest.mark.anyio
    async def test_it_still_refuses_where_nobody_can_be_asked(self):
        """Tightening cannot become a way to run unattended: no channel is still
        no, which is the rule the whole gate is built on."""
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=frozenset(), gate_every_tool=True)

        result = await gate.wrap_tool_execute(
            _ctx(None),
            call=_call({"q": "rota"}),
            tool_def=_tool_def(name="search_web"),
            args={"q": "rota"},
            handler=tool,
        )

        assert tool.calls == []
        assert "cannot ask anyone" in result

    @pytest.mark.anyio
    async def test_off_by_default_nothing_changes(self):
        """The gate every agent gets is the spec's, and an ungated tool runs."""
        tool = _Recorder()
        gate = ApprovalGate(required_tool_names=GATED)

        await gate.wrap_tool_execute(
            _ctx(None),
            call=_call({"q": "rota"}),
            tool_def=_tool_def(name="search_web"),
            args={"q": "rota"},
            handler=tool,
        )

        assert tool.calls == [{"q": "rota"}]


class TestStandingConsent:
    """`ApprovalMode.APPROVE_ALL`: granted in advance, recorded anyway (#925).

    The row is the whole point. A waived run and an agent nobody ever gated are
    the same run to anybody reading afterwards unless the row says which - so a
    grant that skipped the write would take the audit trail
    `docs/governance.md` describes with it.
    """

    @pytest.mark.anyio
    async def test_a_gated_call_is_granted_rather_than_parked(self):
        consenter = uuid.uuid4()
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            standing_consent_by=consenter,
        )

        decision = await channel(
            ApprovalRequest(
                capability_id="email",
                tool_name="send_email",
                tool_call_id="call-1",
                tool_args={"to": "a@example.com"},
            )
        )

        assert isinstance(decision, ApprovalGranted)
        assert decision.tool_args == {"to": "a@example.com"}
        # Nothing is waiting, so nothing is in `parked`: `paused_state` names the
        # calls a resume has to answer, and this one already ran.
        assert channel.parked == {}

    @pytest.mark.anyio
    async def test_it_is_recorded_with_the_arguments_it_ran_with(self):
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            standing_consent_by=uuid.uuid4(),
        )

        await channel(
            ApprovalRequest(
                capability_id="email",
                tool_name="send_email",
                tool_call_id="call-1",
                tool_args={"to": "a@example.com"},
            )
        )

        [recorded] = channel.requested
        assert recorded.standing is True
        assert recorded.tool_name == "send_email"
        # Nobody read these before they ran; the row is what lets somebody read
        # them afterwards.
        assert recorded.tool_args == {"to": "a@example.com"}

    @pytest.mark.anyio
    async def test_without_consent_the_call_still_parks(self):
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
        )

        decision = await channel(
            ApprovalRequest(
                capability_id="email",
                tool_name="send_email",
                tool_call_id="call-1",
                tool_args={"to": "a@example.com"},
            )
        )

        assert isinstance(decision, ApprovalPending)
        [recorded] = channel.requested
        assert recorded.standing is False


class TestApprovalChannel:
    @pytest.mark.anyio
    async def test_a_first_ask_parks_the_call_and_remembers_which_one(self):
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
        )

        decision = await channel(
            ApprovalRequest(
                capability_id="email",
                tool_name="send_email",
                tool_call_id="call-1",
                tool_args={"to": "a@example.com"},
            )
        )

        assert isinstance(decision, ApprovalPending)
        # Parking writes no row - the id is allocated here and the row follows at the
        # run's terminal write. What the channel remembers is enough to write it:
        # the approver reads the tool and its arguments, not the capability id.
        [parked] = channel.requested
        assert parked.tool_name == "send_email"
        assert parked.tool_args == {"to": "a@example.com"}
        # The allocated id maps to the model's call, both here and in `requested`.
        assert channel.parked == {str(parked.approval_id): "call-1"}

    @pytest.mark.anyio
    async def test_a_decision_authorises_one_call_only(self):
        """One "yes" must not authorise a loop of the same side effect."""
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            decided={"call-1": ApprovalGranted(tool_args={"to": "a@example.com"})},
        )
        request = ApprovalRequest(
            capability_id="email",
            tool_name="send_email",
            tool_call_id="call-1",
            tool_args={"to": "a@example.com"},
        )

        first = await channel(request)
        second = await channel(request)

        assert isinstance(first, ApprovalGranted)
        assert isinstance(second, ApprovalPending)
        # The decision was consumed by the first call, so only the second parked.
        assert len(channel.requested) == 1

    @pytest.mark.anyio
    async def test_two_calls_in_one_step_park_concurrently_without_a_session(self):
        """The property behind agenticos#169: parking touches no shared session.

        Pydantic AI runs the tool calls from one model response concurrently, so two
        gated calls reach the channel at once. When each wrote its own approval row
        on the request's shared `AsyncSession`, the two flushes corrupted it. The
        channel now holds no session at all and `__call__` never awaits - so this
        drives both calls concurrently and asserts each parked with an id of its own,
        which is exactly what a write on a shared session could not have guaranteed.
        """
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
        )
        calls = [
            ApprovalRequest(
                capability_id="email",
                tool_name="send_email",
                tool_call_id=f"call-{n}",
                tool_args={"to": f"{n}@example.com"},
            )
            for n in (1, 2)
        ]

        decisions = await asyncio.gather(*(channel(call) for call in calls))

        assert all(isinstance(decision, ApprovalPending) for decision in decisions)
        # Two rows-to-be, each with its own id, and the parked map names both calls.
        assert len({parked.approval_id for parked in channel.requested}) == 2
        assert set(channel.parked.values()) == {"call-1", "call-2"}


class TestApprovalQueue:
    """The service behind the channel: parking a call, and listing what waits."""

    @pytest.mark.anyio
    async def test_parking_a_call_records_everything_an_approver_needs_to_judge_it(self):
        """The asker is an agent mid-run, not a member, so there is no auth context.

        Which run, which agent, which tool and with what arguments therefore have
        to travel as explicit ids - and the arguments especially: approving
        "send_email" without seeing the recipient is a rubber stamp.
        """
        approval_id = uuid.uuid4()
        organization_id, run_id, agent_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        approval = MagicMock(id=approval_id)
        db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())

        with patch(
            "app.services.approvals.agent_run_repo.create_approval",
            new=AsyncMock(return_value=approval),
        ) as parked:
            requested = await ApprovalService(db).request(
                approval_id=approval_id,
                organization_id=organization_id,
                run_id=run_id,
                agent_id=agent_id,
                tool_id="send_email",
                tool_args={"to": "customer@example.com"},
            )

        assert requested is approval
        assert parked.call_args.kwargs == {
            # The id is allocated when the call is parked, not by the database, so
            # the row matches the `paused_state` that already names it.
            "approval_id": approval_id,
            "organization_id": organization_id,
            "run_id": run_id,
            "agent_id": agent_id,
            "tool_id": "send_email",
            "tool_args": {"to": "customer@example.com"},
            "capability_tool_id": None,
            # Nothing described it: the arguments alone are what the approver reads.
            "context": None,
            # A capability's tool is nobody's account: only an MCP binding names one.
            "account": None,
            # Nobody delegated: the agent whose run this is asked directly. Pinned
            # rather than left out of the comparison, because "null" is what tells
            # a reviewer the run's own agent is acting - and the caller that does
            # not pass these is exactly the caller a queue would show as anonymous.
            "subagent_name": None,
            "subagent_agent_id": None,
            # Nobody waived it either: a parked call is one somebody still has to
            # read, and `None` here is what leaves the row `pending` (#925).
            "standing_consent_by": None,
            # Nor a plan it was listed in (#3904).
            "plan_approval_id": None,
            # Nor an approval reviewer: it waits for a person.
            "reviewed_by": None,
            # Nor a transcript call: this caller named none (#3959 review).
            "tool_call_id": None,
            # Nor refused by a judge: a parked call is still a person's to decide.
            "judged_by": None,
            # An ordinary gated tool: a person may remember their answer to it.
            "always_asks": False,
            # Not one of the platform's own tools, which only a binding's mark makes one.
            "platform_call": False,
            # Not through the person's own MCP account, so it waits for an approver.
            "person_may_answer": False,
            "mcp_app_tool_call_id": None,
            "mcp_app_requester_id": None,
        }

    @pytest.mark.anyio
    async def test_the_queue_only_shows_what_is_waiting_in_the_callers_organization(self):
        """One approver deciding another tenant's tool call is the worst version of this feature."""
        ctx = AuthContext(
            user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.OPERATOR
        )
        waiting = ApprovalRow(
            id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_name="Clerk",
            tool_id="send_email",
            tool_args={"to": "customer@example.com"},
            capability_tool_id=None,
            context=None,
            account=None,
            subagent_name=None,
            subagent_agent_id=None,
            status=ApprovalStatus.PENDING.value,
            triggered_by_user_id=uuid.uuid4(),
            triggered_by_email=None,
            decided_by_user_id=None,
            decided_by_email=None,
            decided_at=None,
            decided_via="click",
            note=None,
            created_at=None,
        )
        db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())

        with patch(
            "app.services.approvals.agent_run_repo.list_approvals",
            new=AsyncMock(return_value=([waiting], 1)),
        ) as queue:
            pending, total = await ApprovalService(db).list_approvals(ctx, skip=10, limit=5)

        assert (pending, total) == (
            [replace(waiting, may_approve=True, approvable_by="approvers")],
            1,
        )
        assert queue.call_args.kwargs["organization_id"] == ctx.organization_id
        assert (queue.call_args.kwargs["skip"], queue.call_args.kwargs["limit"]) == (10, 5)


def _model_spec() -> ModelRequestSpec:
    return ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="GPT-4.1 (prod)",
        provider="openai",
        model="gpt-4.1",
        params={},
        credential=ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-test-key")
        ),
        fallbacks=[],
    )


GATED_CAPABILITY = "test_gated_action"
GATED_TOOL = "do_the_thing"


@pytest.fixture(autouse=True)
def gated_capability():
    """A capability that exists only to be gated.

    These tests used to borrow whichever real tool was convenient - the clock's,
    as it happened - and then broke the day that capability stopped exposing
    one. What is under test is the gate, not any particular tool, so it gets a
    tool of its own that does nothing and cannot be redesigned out from under
    it.
    """

    @register(
        id=GATED_CAPABILITY,
        name="Gated action",
        category="test",
        description="A side-effecting action that must be approved",
        side_effecting=True,
        tools=(CapabilityToolInfo(id=GATED_TOOL, description="Does the thing."),),
    )
    def _build(ctx: CapabilityBuildContext) -> _GatedAction:
        return _GatedAction()

    yield
    REGISTRY.pop(GATED_CAPABILITY)


class TestWhoMayWaive:
    """The refusals, which are the point of the ceiling (#925).

    A standing consent *is* the decision the approval queue exists to record, and
    `member` and `builder` hold `agents:run` without `approvals:decide` - so
    without these checks the everyday chat user grants themselves, in one click,
    the authority the API refuses them one endpoint over.

    Refused, never downgraded: quietly following the spec instead would leave
    somebody believing they had turned the questions off, and the next gated call
    parks a run they think is running.
    """

    @staticmethod
    def _ctx(role: str) -> AuthContext:
        return AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=role)

    @staticmethod
    def _service() -> AgentRunnerService:
        """A runner with no session of its own: every test here patches the one
        read it makes, or asserts it makes none."""
        return AgentRunnerService(MagicMock())

    @pytest.mark.anyio
    async def test_full_consent_requires_personal_session(self) -> None:
        with (
            patch("app.services.approval_policy.current_impersonator", return_value=uuid.uuid4()),
            pytest.raises(AuthorizationError, match="signed-in"),
        ):
            await self._service()._allowed_approval_mode(
                self._ctx(OrgRoleName.OWNER.value),
                ApprovalMode.APPROVE_EVERYTHING,
                surface=RunSurface.WEB,
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "requested", [ApprovalMode.APPROVE_ALL, ApprovalMode.APPROVE_EVERYTHING]
    )
    async def test_a_member_may_not_waive(self, requested: ApprovalMode) -> None:
        service = self._service()

        with pytest.raises(AuthorizationError):
            await service._allowed_approval_mode(
                self._ctx(OrgRoleName.MEMBER.value),
                requested,
                surface=RunSurface.WEB,
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "requested", [ApprovalMode.APPROVE_ALL, ApprovalMode.APPROVE_EVERYTHING]
    )
    async def test_an_organization_that_forbids_it_refuses_an_operator(
        self, requested: ApprovalMode
    ) -> None:
        service = self._service()
        organization = MagicMock(chat_may_waive_approvals=False)

        with (
            patch(
                "app.services.agent_runner.organization_repo.get_by_id",
                new=AsyncMock(return_value=organization),
            ),
            pytest.raises(AuthorizationError),
        ):
            await service._allowed_approval_mode(
                self._ctx(OrgRoleName.OPERATOR.value),
                requested,
                surface=RunSurface.WEB,
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "requested", [ApprovalMode.APPROVE_ALL, ApprovalMode.APPROVE_EVERYTHING]
    )
    async def test_an_operator_in_an_organization_that_allows_it_may(
        self, requested: ApprovalMode
    ) -> None:
        service = self._service()
        organization = MagicMock(chat_may_waive_approvals=True)

        with patch(
            "app.services.agent_runner.organization_repo.get_by_id",
            new=AsyncMock(return_value=organization),
        ):
            mode = await service._allowed_approval_mode(
                self._ctx(OrgRoleName.OPERATOR.value),
                requested,
                surface=RunSurface.WEB,
            )

        assert mode is requested

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "requested", [ApprovalMode.APPROVE_ALL, ApprovalMode.APPROVE_EVERYTHING]
    )
    async def test_no_unattended_surface_may_waive(self, requested: ApprovalMode) -> None:
        """A schedule, an API call, a channel, an embed. `ApprovalGate` already
        refuses a run with no approval channel; standing consent must not become
        the way round that - and `EMBED` is on the list deliberately, being the
        one other surface with a person at the keyboard and no session of theirs
        to hold the consent."""
        service = self._service()

        for surface in (RunSurface.API, RunSurface.SLACK, RunSurface.SCHEDULE, RunSurface.EMBED):
            with pytest.raises(AuthorizationError):
                await service._allowed_approval_mode(
                    self._ctx(OrgRoleName.OWNER.value),
                    requested,
                    surface=surface,
                )

    @pytest.mark.anyio
    async def test_asking_about_everything_needs_nothing(self):
        """It only ever tightens - no permission, no ceiling, and no read of the
        organization to decide it."""
        service = self._service()
        asked = AsyncMock()

        with patch("app.services.agent_runner.organization_repo.get_by_id", new=asked):
            mode = await service._allowed_approval_mode(
                self._ctx(OrgRoleName.VIEWER.value),
                ApprovalMode.ASK_ALL,
                surface=RunSurface.API,
            )

        assert mode is ApprovalMode.ASK_ALL
        asked.assert_not_called()


@dataclass
class _GatedAction(AbstractCapability[Any]):
    """One tool, no behaviour, so a failure here is always the gate's."""

    def get_toolset(self) -> AbstractToolset[Any]:
        def do_the_thing() -> str:
            """Do the thing that needs a human to say yes first."""
            return "done"

        toolset: FunctionToolset[Any] = FunctionToolset()
        toolset.add_function(do_the_thing, takes_ctx=False)
        return toolset


def _clock_caller() -> FunctionModel:
    """A model that calls the gated tool once, then answers."""

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answered = any(isinstance(part, ToolReturnPart) for m in messages for part in m.parts)
        if answered:
            return ModelResponse(parts=[TextPart("It is time.")])
        return ModelResponse(
            parts=[ToolCallPart(tool_name=GATED_TOOL, args={}, tool_call_id="call-1")]
        )

    return FunctionModel(respond)


def _gated_agent(channel: ApprovalChannel):
    """An agent whose one tool the spec marks as needing a human."""
    spec = AgentSpec(name="Clerk", capabilities=[{"id": GATED_CAPABILITY, "approval": "required"}])
    return build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        run_id=channel.run_id,
        request_approval=channel,
    )


class TestParkAndResume:
    """The round trip the feature exists for, through a real agent."""

    def _channel(self, run_id: uuid.UUID, **kwargs: Any) -> ApprovalChannel:
        return ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=run_id,
            **kwargs,
        )

    @pytest.mark.anyio
    async def test_a_parked_run_ends_with_the_call_waiting_and_then_continues(self):
        """Park, decide, resume - and the tool runs exactly once, on approval."""
        run_id = uuid.uuid4()
        parking = self._channel(run_id)
        built = _gated_agent(parking)

        with built.agent.override(model=_clock_caller()):
            parked = await built.agent.run("what time is it", deps=built.deps)

        assert isinstance(parked.output, DeferredToolRequests)
        assert [call.tool_name for call in parked.output.approvals] == [GATED_TOOL]
        assert list(parking.parked.values()) == ["call-1"]

        resuming = self._channel(run_id, decided={"call-1": ApprovalGranted(tool_args={})})
        resumed_build = _gated_agent(resuming)

        with resumed_build.agent.override(model=_clock_caller()):
            resumed = await resumed_build.agent.run(
                deps=resumed_build.deps,
                message_history=parked.all_messages(),
                deferred_tool_results=DeferredToolResults(
                    approvals={"call-1": ToolApproved(override_args={})}
                ),
            )

        assert resumed.output == "It is time."

    @pytest.mark.anyio
    async def test_a_rejected_call_lets_the_agent_answer_anyway(self):
        """The run must survive a "no" - the user still deserves a reply."""
        run_id = uuid.uuid4()
        parking = self._channel(run_id)
        built = _gated_agent(parking)

        with built.agent.override(model=_clock_caller()):
            parked = await built.agent.run("what time is it", deps=built.deps)

        resuming = self._channel(run_id, decided={"call-1": ApprovalRejected(note="not now")})
        resumed_build = _gated_agent(resuming)

        with resumed_build.agent.override(model=_clock_caller()):
            resumed = await resumed_build.agent.run(
                deps=resumed_build.deps,
                message_history=parked.all_messages(),
                deferred_tool_results=DeferredToolResults(
                    approvals={"call-1": ToolApproved(override_args={})}
                ),
            )

        assert resumed.output == "It is time."
        refusals = [
            part.content
            for message in resumed.all_messages()
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        assert any("not now" in str(content) for content in refusals)


class TestTheFrameThatCarriesTheMode:
    """What a client sends, and what the server does with a value it does not know.

    The mode rides the send frame the way `model_profile_id` does. Whether the
    caller may *have* it is decided in `prepare`; this is only about reading it.
    """

    def test_a_frame_that_says_nothing_follows_the_agent(self):
        """Which is exactly the behaviour that existed before the control did."""
        assert requested_approval_mode({}) is ApprovalMode.FOLLOW_AGENT
        assert requested_approval_mode({"approval_mode": ""}) is ApprovalMode.FOLLOW_AGENT
        assert requested_approval_mode({"approval_mode": None}) is ApprovalMode.FOLLOW_AGENT

    def test_each_mode_is_read_back(self):
        for mode in ApprovalMode:
            assert requested_approval_mode({"approval_mode": mode.value}) is mode

    def test_a_mode_that_is_not_one_is_refused(self):
        """Not defaulted. Falling back to following the agent would leave somebody
        believing they had turned the questions off, and the next gated call parks
        a run they think is running."""
        with pytest.raises(BadRequestError):
            requested_approval_mode({"approval_mode": "yolo"})


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("marked", [True, False])
@pytest.mark.parametrize(
    "tool_name",
    ["invite_member", "update_proactivity_settings", "change_organization", "change_deployment"],
)
async def test_an_mcp_tool_marked_always_asks_is_asked_about_on_every_call(
    marked: bool, tool_name: str
) -> None:
    """Its request is `always_asks`, so neither "approve all" nor a remembered answer runs it.

    A routine's standing consent cannot release it either.
    """
    from app.agents.routine_actions import RoutineToolDecision

    callback = AsyncMock(return_value=ApprovalPending())
    ctx = _ctx(None)
    ctx.deps.request_approval = callback
    definition = _tool_def(None, name=f"agenticos_{tool_name}")
    definition.metadata = {ALWAYS_ASKS: marked}
    person = uuid.uuid4()
    gate = ApprovalGate(
        routine_policy=AsyncMock(
            return_value=RoutineToolDecision(required=True, consented_by=person)
        )
    )
    tool = _Recorder()
    with pytest.raises(ApprovalRequired):
        await gate.wrap_tool_execute(
            ctx, call=_call({}), tool_def=definition, args={}, handler=tool
        )
    asked = callback.await_args.args[0]
    assert asked.always_asks is marked
    assert asked.routine_consented_by == (None if marked else person)
    assert tool.calls == []


@pytest.mark.anyio
async def test_routine_standing_consent_executes_and_records_the_consenting_person():
    from app.agents.routine_actions import RoutineToolDecision

    person = uuid.uuid4()
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4()
    )
    ctx = _ctx(None)
    ctx.deps.request_approval = channel
    tool = _Recorder()
    gate = ApprovalGate(
        routine_policy=AsyncMock(
            return_value=RoutineToolDecision(required=True, consented_by=person)
        )
    )
    assert (
        await gate.wrap_tool_execute(
            ctx,
            call=_call({"to": "a@example.com"}),
            tool_def=_tool_def(),
            args={"to": "a@example.com"},
            handler=tool,
        )
        == "sent"
    )
    (recorded,) = channel.requested
    assert recorded.standing and recorded.routine_consented_by == person
    assert recorded.tool_args == {"to": "a@example.com"}
    assert channel.parked == {}


@pytest.mark.anyio
@pytest.mark.parametrize("explicit", ["agent", "ask-all", "connection"])
async def test_a_routine_exception_never_weakens_an_explicit_gate(explicit):
    from app.agents.routine_actions import RoutineToolDecision

    callback = AsyncMock(return_value=ApprovalPending())
    ctx = _ctx(None)
    ctx.deps.request_approval = callback
    definition = _tool_def(None if explicit == "connection" else "email")
    if explicit == "connection":
        definition.metadata = {NEEDS_APPROVAL: True}
    gate = ApprovalGate(
        required_tool_names=GATED if explicit == "agent" else frozenset(),
        gate_every_tool=explicit == "ask-all",
        routine_policy=AsyncMock(
            return_value=RoutineToolDecision(required=True, consented_by=uuid.uuid4())
        ),
    )
    tool = _Recorder()
    with pytest.raises(ApprovalRequired):
        await gate.wrap_tool_execute(
            ctx, call=_call({}), tool_def=definition, args={}, handler=tool
        )
    assert tool.calls == []
    assert callback.await_args.args[0].routine_consented_by is None


@pytest.mark.anyio
async def test_routine_default_gate_parks_or_refuses_without_a_channel_and_revocation_is_final():
    from app.agents.routine_actions import RoutineToolDecision

    tool = _Recorder()
    policy = AsyncMock(return_value=RoutineToolDecision(required=True))
    gate = ApprovalGate(routine_policy=policy)
    refused = await gate.wrap_tool_execute(
        _ctx(None), call=_call({}), tool_def=_tool_def(), args={}, handler=tool
    )
    assert "cannot ask" in refused and tool.calls == []
    with pytest.raises(ApprovalRequired):
        await gate.wrap_tool_execute(
            _ctx(ApprovalPending()), call=_call({}), tool_def=_tool_def(), args={}, handler=tool
        )
    policy.side_effect = AuthorizationError(message="Routine paused")
    refused = await gate.wrap_tool_execute(
        _ctx(ApprovalGranted({})), call=_call({}), tool_def=_tool_def(), args={}, handler=tool
    )
    assert "Routine paused" in refused and tool.calls == []


@pytest.mark.anyio
async def test_a_routine_checks_authority_without_gating_a_question_to_the_person():
    from app.agents.routine_actions import RoutineToolDecision

    policy = AsyncMock(return_value=RoutineToolDecision(required=True))
    gate = ApprovalGate(asking_tool_names=frozenset({"connect_account"}), routine_policy=policy)
    handler = _Recorder()
    assert (
        await gate.wrap_tool_execute(
            _ctx(None),
            call=_call({}),
            tool_def=_tool_def(None, "connect_account"),
            args={},
            handler=handler,
        )
        == "sent"
    )
    policy.assert_awaited_once()
    policy.side_effect = AuthorizationError(message="Routine paused")
    refused = await gate.wrap_tool_execute(
        _ctx(None),
        call=_call({}),
        tool_def=_tool_def(None, "connect_account"),
        args={},
        handler=handler,
    )
    assert "Routine paused" in refused
    assert handler.calls == [{}]


DECIDER = uuid.uuid4()


def _agent_ctx(decision: ApprovalDecision, *, acts_as_agent: bool) -> MagicMock:
    ctx = _ctx(decision)
    ctx.deps = AgentDeps(
        run_id=uuid.uuid4(), request_approval=ctx.deps.request_approval, acts_as_agent=acts_as_agent
    )
    return ctx


class _Spy:
    """A handler that notes who the decider is for two call ids while it runs."""

    def __init__(self, *, raises: bool = False) -> None:
        self.seen: dict[str, uuid.UUID | None] = {}
        self.raises = raises

    async def __call__(self, args: dict[str, Any]) -> str:
        self.seen = {"c1": decider_for("c1"), "c2": decider_for("c2")}
        if self.raises:
            raise RuntimeError("the tool failed")
        return "done"


async def _run_gated(ctx: MagicMock, handler: _Spy) -> None:
    await ApprovalGate(required_tool_names=GATED).wrap_tool_execute(
        ctx,
        call=ToolCallPart(tool_name="send_email", args={}, tool_call_id="c1"),
        tool_def=_tool_def(),
        args={},
        handler=handler,
    )


class TestTheDecider:
    @pytest.mark.anyio
    async def test_a_granted_call_in_an_agent_run_carries_its_decider(self):
        spy = _Spy()

        await _run_gated(
            _agent_ctx(ApprovalGranted(tool_args={}, decided_by=DECIDER), acts_as_agent=True), spy
        )

        assert spy.seen == {"c1": DECIDER, "c2": None}
        assert decider_for("c1") is None

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_member_run_never_carries_a_decider(self):
        spy = _Spy()

        await _run_gated(
            _agent_ctx(ApprovalGranted(tool_args={}, decided_by=DECIDER), acts_as_agent=False), spy
        )

        assert spy.seen == {"c1": None, "c2": None}

    @pytest.mark.anyio
    async def test_an_ungated_call_carries_no_decider(self):
        spy = _Spy()

        await ApprovalGate(required_tool_names=frozenset()).wrap_tool_execute(
            _agent_ctx(ApprovalGranted(tool_args={}, decided_by=DECIDER), acts_as_agent=True),
            call=ToolCallPart(tool_name="send_email", args={}, tool_call_id="c1"),
            tool_def=_tool_def(),
            args={},
            handler=spy,
        )

        assert spy.seen == {"c1": None, "c2": None}

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_the_decider_is_cleared_when_the_handler_raises(self):
        spy = _Spy(raises=True)

        with pytest.raises(RuntimeError):
            await _run_gated(
                _agent_ctx(ApprovalGranted(tool_args={}, decided_by=DECIDER), acts_as_agent=True),
                spy,
            )

        assert spy.seen["c1"] == DECIDER
        assert decider_for("c1") is None


class TestNobodyWaits:
    """`unattended_approval: continue` in a run nobody follows (#3959)."""

    @staticmethod
    def _channel() -> ApprovalChannel:
        return ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            nobody_waits=True,
        )

    @staticmethod
    def _request(**fields: Any) -> ApprovalRequest:
        return ApprovalRequest(
            capability_id="email",
            tool_name="send_email",
            tool_call_id="call-1",
            tool_args={"to": "a@example.com"},
            **fields,
        )

    @pytest.mark.anyio
    async def test_a_gated_call_is_refused_at_once_and_nothing_waits(self) -> None:
        from app.agents.approval import NOBODY_WAITS

        channel = self._channel()

        decision = await channel(self._request())

        assert decision == ApprovalRejected(NOBODY_WAITS)
        assert channel.parked == {}
        assert channel.requested == []
        # Counted for the run's row, which the morning briefing reads.
        assert channel.held_back == 1

    @pytest.mark.anyio
    async def test_a_routine_s_standing_consent_still_grants_what_it_covers(self) -> None:
        channel = self._channel()

        decision = await channel(self._request(routine_consented_by=uuid.uuid4()))

        assert isinstance(decision, ApprovalGranted)
        [recorded] = channel.requested
        assert recorded.standing is True
        assert channel.held_back == 0

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_call_that_always_asks_is_refused_even_under_consent(self) -> None:
        channel = self._channel()

        decision = await channel(self._request(routine_consented_by=uuid.uuid4(), always_asks=True))

        assert isinstance(decision, ApprovalRejected)
        assert channel.requested == []

    @pytest.mark.anyio
    async def test_a_decision_already_made_is_used(self) -> None:
        channel = self._channel()
        channel.decided["call-1"] = ApprovalGranted({"to": "a@example.com"})

        assert isinstance(await channel(self._request()), ApprovalGranted)

    def test_the_refusal_tells_the_model_to_carry_on_with_the_content(self) -> None:
        from app.agents.approval import NOBODY_WAITS, refusal

        told = refusal("send_email", NOBODY_WAITS)

        assert "do not call it again" in told
        assert "word for word" in told


class TestWhoIsUnattended:
    @staticmethod
    def _ctx(**fields: Any) -> AuthContext:
        return AuthContext(
            user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member", **fields
        )

    @pytest.mark.parametrize(
        "surface",
        [RunSurface.SCHEDULE, RunSurface.PROACTIVE, RunSurface.FOLLOW_UPS, RunSurface.TABLE],
    )
    def test_the_platform_s_own_runs_are(self, surface: RunSurface) -> None:
        from app.services.agent_runner import _unattended

        assert _unattended(self._ctx(), surface=surface, routine=False)

    def test_a_routine_or_a_trigger_is_wherever_it_lands(self) -> None:
        from app.services.agent_runner import _unattended

        assert _unattended(self._ctx(), surface=RunSurface.WEB, routine=True)
        assert _unattended(
            self._ctx(routine_id=uuid.uuid4()), surface=RunSurface.WEB, routine=False
        )
        assert _unattended(
            self._ctx(fired_as_creator="event"), surface=RunSurface.SLACK, routine=False
        )

    @pytest.mark.parametrize(
        "surface",
        [RunSurface.WEB, RunSurface.SLACK, RunSurface.API, RunSurface.WORKFLOW, RunSurface.EMBED],
    )
    def test_a_chat_the_api_and_a_workflow_step_wait(self, surface: RunSurface) -> None:
        from app.services.agent_runner import _unattended

        assert not _unattended(self._ctx(), surface=surface, routine=False)


class TestAPlanStepReportsItsResult:
    """#3959 review: a plan's next step waits for this one's result."""

    @pytest.mark.anyio
    async def test_what_the_call_returned_is_reported(self):
        seen: list[object] = []
        await _run_gated(_ctx(ApprovalGranted(tool_args={}, on_result=seen.append)), _Spy())
        assert seen == ["done"]

    @pytest.mark.anyio
    async def test_a_call_that_raised_reports_nothing_came_of_it(self):
        seen: list[object] = []
        with pytest.raises(RuntimeError):
            await _run_gated(
                _ctx(ApprovalGranted(tool_args={}, on_result=seen.append)), _Spy(raises=True)
            )
        assert seen == [None]

    @pytest.mark.anyio
    async def test_arguments_that_no_longer_validate_report_nothing_ran(self):
        class _Refusing:
            async def validate_tool_call(self, call: ToolCallPart, **_kwargs: Any) -> None:
                return None

        seen: list[object] = []
        ctx = _ctx(ApprovalGranted(tool_args={"to": "other"}, on_result=seen.append))
        ctx.tool_manager = _Refusing()
        spy = _Spy()
        answer = await ApprovalGate(required_tool_names=GATED).wrap_tool_execute(
            ctx,
            call=ToolCallPart(tool_name="send_email", args={}, tool_call_id="c1"),
            tool_def=_tool_def(),
            args={},
            handler=spy,
        )
        assert "no longer valid" in str(answer)
        assert seen == [None] and spy.seen == {}
