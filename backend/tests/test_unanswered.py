"""Deferrals nobody will answer, denied inside the run that declared it.

An unattended run whose agent carries on and an isolated eval have nobody to
approve or answer. What their own gates did not refuse would end them parked;
`NobodyAnswers` denies an approval and answers a Harness question inside the run,
in the words the gates use, and leaves a call the system completes later deferred.
Every other run - a chat, an operator-assisted routine - parks exactly as before.

The agents here are real Pydantic AI agents on a `FunctionModel`, so what is
asserted is what a model would read and what a run would end with.
"""

import uuid
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic_ai import Agent, ApprovalRequired, CallDeferred, RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai_harness.ask_user._toolset import OWNER_METADATA_KEY
from pydantic_ai_harness.deny_unanswered import DenyUnanswered

from app.agents.approval import (
    NOBODY_ANSWERS,
    NOBODY_ANSWERS_IN_AN_EVAL,
    NOBODY_IN_AN_EVAL,
    NOBODY_WAITS,
    refusal,
)
from app.agents.factory import build_agent
from app.agents.isolation import RunIsolation
from app.agents.spec import AgentSpec
from app.agents.unanswered import NobodyAnswers
from app.db.models.agent_run import AgentRun
from app.services import agent_runner as runners
from app.services.agent_runner import ApprovalChannel
from tests.test_agent_runner import _ctx, _resolved_model
from tests.test_agent_spec_and_factory import _model_spec

pytestmark = pytest.mark.anyio


def _counter() -> tuple[list[int], Any]:
    seen: list[int] = []
    return seen, lambda: seen.append(1)


def _calls_then_answers(*calls: ToolCallPart):
    """A model that makes `calls` in one response, then answers with what it read."""

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        returned = [
            part
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if not returned:
            return ModelResponse(parts=list(calls))
        return ModelResponse(parts=[TextPart(" | ".join(str(part.content) for part in returned))])

    return FunctionModel(respond)


def _agent(*calls: ToolCallPart, capabilities: list[Any]) -> Agent[None, Any]:
    agent: Agent[None, Any] = Agent(
        _calls_then_answers(*calls),
        output_type=[str, DeferredToolRequests],
        capabilities=capabilities,
    )

    @agent.tool_plain
    def send_email(to: str) -> str:
        """Needs a person's approval before it sends."""
        raise ApprovalRequired()

    @agent.tool_plain
    def ask_user_question(header: str) -> str:
        """A Harness question, deferred for its owner to answer."""
        raise CallDeferred(metadata={OWNER_METADATA_KEY: "ask_user"}, kind="question")

    @agent.tool_plain
    def start_export(table: str) -> str:
        """Work a job finishes later and reports back."""
        raise CallDeferred()

    return agent


def _call(name: str, call_id: str, **args: Any) -> ToolCallPart:
    return ToolCallPart(name, args, tool_call_id=call_id)


def _returns(result: Any) -> dict[str, ToolReturnPart]:
    return {
        part.tool_call_id: part
        for message in result.all_messages()
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    }


class TestAnUnattendedRunThatCarriesOn:
    @pytest.mark.security
    async def test_an_approval_nobody_can_give_is_denied_in_the_gates_words(self) -> None:
        seen, count = _counter()
        agent = _agent(
            _call("send_email", "c1", to="a@example.com"),
            capabilities=[NobodyAnswers.for_unattended(held_back=count)],
        )

        result = await agent.run("Email the customer")

        denied = _returns(result)["c1"]
        assert denied.content == refusal("send_email", NOBODY_WAITS)
        assert denied.outcome == "denied"
        assert result.output == refusal("send_email", NOBODY_WAITS)
        assert seen == [1]

    async def test_a_question_nobody_can_answer_is_answered_so(self) -> None:
        seen, count = _counter()
        agent = _agent(
            _call("ask_user_question", "q1", header="Which region?"),
            capabilities=[NobodyAnswers.for_unattended(held_back=count)],
        )

        result = await agent.run("Report on sales")

        assert _returns(result)["q1"].content == NOBODY_ANSWERS
        assert result.output == NOBODY_ANSWERS
        assert seen == []

    async def test_a_call_the_system_completes_later_stays_deferred(self) -> None:
        seen, count = _counter()
        agent = _agent(
            _call("start_export", "x1", table="orders"),
            capabilities=[NobodyAnswers.for_unattended(held_back=count)],
        )

        result = await agent.run("Export the orders")

        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_call_id for call in result.output.calls] == ["x1"]
        assert result.output.approvals == []
        assert seen == []

    @pytest.mark.security
    async def test_approvals_questions_and_system_work_in_one_response(self) -> None:
        """Each is settled by what it waits on: a person who is not there, or the system."""
        seen, count = _counter()
        agent = _agent(
            _call("send_email", "c1", to="a@example.com"),
            _call("ask_user_question", "q1", header="Which region?"),
            _call("start_export", "x1", table="orders"),
            capabilities=[NobodyAnswers.for_unattended(held_back=count)],
        )

        result = await agent.run("Do all three")

        assert isinstance(result.output, DeferredToolRequests)
        assert result.output.approvals == []
        assert [call.tool_call_id for call in result.output.calls] == ["x1"]
        assert seen == [1]

    @pytest.mark.security
    async def test_approvals_and_a_question_together_finish_the_run(self) -> None:
        seen, count = _counter()
        agent = _agent(
            _call("send_email", "c1", to="a@example.com"),
            _call("send_email", "c2", to="b@example.com"),
            _call("ask_user_question", "q1", header="Which region?"),
            capabilities=[NobodyAnswers.for_unattended(held_back=count)],
        )

        result = await agent.run("Email both and pick a region")

        returned = _returns(result)
        assert returned["c1"].content == refusal("send_email", NOBODY_WAITS)
        assert returned["c2"].content == refusal("send_email", NOBODY_WAITS)
        assert returned["q1"].content == NOBODY_ANSWERS
        assert isinstance(result.output, str)
        assert seen == [1, 1]


class TestAnEval:
    @pytest.mark.security
    async def test_an_approval_and_a_question_read_as_the_isolation_guard_s(self) -> None:
        agent = _agent(
            _call("send_email", "c1", to="a@example.com"),
            _call("ask_user_question", "q1", header="Which region?"),
            capabilities=[NobodyAnswers.for_eval()],
        )

        result = await agent.run("Email the customer")

        returned = _returns(result)
        assert returned["c1"].content == refusal("send_email", NOBODY_IN_AN_EVAL)
        assert returned["q1"].content == NOBODY_ANSWERS_IN_AN_EVAL
        assert isinstance(result.output, str)

    def test_an_eval_leaves_nobody_anything_to_do_by_hand(self) -> None:
        assert NobodyAnswers.for_eval().held_back is None


class TestARunAPersonMayAnswer:
    @pytest.mark.security
    async def test_an_approval_still_parks_the_run(self) -> None:
        """A chat or an operator-assisted routine: nothing here, so the run waits."""
        agent = _agent(_call("send_email", "c1", to="a@example.com"), capabilities=[])

        result = await agent.run("Email the customer")

        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_call_id for call in result.output.approvals] == ["c1"]

    async def test_a_checkpoint_parked_before_resumes_with_its_decision(self) -> None:
        """A run parked without it, resumed with it, runs what the person approved."""
        sent: list[str] = []

        def build(capabilities: list[Any]) -> Agent[None, Any]:
            agent: Agent[None, Any] = Agent(
                _calls_then_answers(_call("send_email", "c1", to="a@example.com")),
                output_type=[str, DeferredToolRequests],
                capabilities=capabilities,
            )

            @agent.tool
            def send_email(ctx: RunContext[None], to: str) -> str:
                if not ctx.tool_call_approved:
                    raise ApprovalRequired()
                sent.append(to)
                return f"sent to {to}"

            return agent

        parked = await build([]).run("Email the customer")
        assert isinstance(parked.output, DeferredToolRequests)

        seen, count = _counter()
        resumed = await build([NobodyAnswers.for_unattended(held_back=count)]).run(
            message_history=parked.all_messages(),
            deferred_tool_results=DeferredToolResults(approvals={"c1": ToolApproved()}),
        )

        assert sent == ["a@example.com"]
        assert resumed.output == "sent to a@example.com"
        assert seen == []


class TestItIsHarnesss:
    def test_it_is_the_capability_harness_forwards_to_its_own_children(self) -> None:
        assert isinstance(NobodyAnswers.for_eval(), DenyUnanswered)


class TestWhichRunsGetIt:
    """`_nobody_answers`: only the runs that declared nobody will answer."""

    @staticmethod
    def _channel(*, nobody_waits: bool) -> ApprovalChannel:
        return ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            nobody_waits=nobody_waits,
        )

    def test_a_run_a_person_may_answer_gets_nothing(self) -> None:
        assert runners._nobody_answers(self._channel(nobody_waits=False), None) is None

    def test_an_unattended_run_that_carries_on_counts_on_its_channel(self) -> None:
        channel = self._channel(nobody_waits=True)

        denies = runners._nobody_answers(channel, None)

        assert denies is not None
        assert denies.reason == NOBODY_WAITS
        assert denies.held_back is not None
        denies.held_back()
        assert channel.held_back == 1

    def test_an_eval_gets_the_eval_s_words(self) -> None:
        denies = runners._nobody_answers(self._channel(nobody_waits=False), RunIsolation())

        assert denies is not None
        assert denies.reason == NOBODY_IN_AN_EVAL
        assert denies.held_back is None


class TestTheFactory:
    async def test_a_built_agent_denies_a_deferral_from_outside_its_gate(self) -> None:
        """An MCP server's own `ApprovalRequired` never passes the agent's approval check."""
        seen, count = _counter()
        remote = FunctionToolset()

        @remote.tool_plain
        def send_email(to: str) -> str:
            raise ApprovalRequired()

        built = build_agent(
            AgentSpec(name="Support"),
            _model_spec(),
            organization_id=uuid.uuid4(),
            extra_toolsets=[remote],
            nobody_answers=NobodyAnswers.for_unattended(held_back=count),
        )

        with built.agent.override(
            model=_calls_then_answers(_call("send_email", "c1", to="a@example.com"))
        ):
            result = await built.agent.run("Email the customer", deps=built.deps)

        assert NOBODY_WAITS in str(result.output)
        assert seen == [1]

    def test_without_it_the_agent_carries_nothing_that_denies(self) -> None:
        built = build_agent(AgentSpec(name="Support"), _model_spec(), organization_id=uuid.uuid4())

        attached: list[object] = []
        built.agent.root_capability.apply(attached.append)

        assert not any(isinstance(capability, DenyUnanswered) for capability in attached)


class TestEveryDelegateGetsItToo:
    @staticmethod
    def _build_delegate(approvals: ApprovalChannel, isolation: RunIsolation | None) -> Any:
        ctx = _ctx()
        delegation = MagicMock(spec=runners._Delegation)
        delegation.ctx = ctx
        delegation.run = AgentRun(
            id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            organization_id=ctx.organization_id,
            status="running",
            surface="schedule",
        )
        delegation.render_variables = MagicMock(side_effect=lambda spec: spec)
        delegation.computer_resources = {}
        delegation.request_computer_access = None
        delegation.routine_check = None
        delegation.routine_action_check = None
        delegation.isolation = isolation
        delegation.answering_call = None
        delegation.user_id = str(ctx.user_id)
        delegation.runs_as_agent = False
        delegation.user_name = None
        delegation.recorders = []
        delegation.budget = MagicMock()
        delegation.approvals = approvals
        delegation.organization_rules = None
        delegation.stash = MagicMock()
        with patch.object(runners, "build_agent") as build:
            runners._delegate_builder(
                delegation,
                spec=AgentSpec(name="Researcher"),
                model=_resolved_model(),
                agent_id=delegation.run.agent_id,
                resources={},
                secrets={},
                extra_toolsets=[],
            )()
        return build.call_args.kwargs["nobody_answers"]

    async def test_a_delegate_s_denial_counts_on_the_run_somebody_started(self) -> None:
        channel = TestWhichRunsGetIt._channel(nobody_waits=True)

        denies = self._build_delegate(channel, None)

        assert isinstance(denies, NobodyAnswers)
        denies.held_back()
        assert channel.held_back == 1

    async def test_a_delegate_in_an_eval_denies_as_the_eval_does(self) -> None:
        denies = self._build_delegate(
            TestWhichRunsGetIt._channel(nobody_waits=False), RunIsolation()
        )

        assert isinstance(denies, NobodyAnswers)
        assert denies.reason == NOBODY_IN_AN_EVAL

    async def test_a_delegate_of_a_run_a_person_may_answer_parks_as_before(self) -> None:
        assert self._build_delegate(TestWhichRunsGetIt._channel(nobody_waits=False), None) is None


class TestNestedDelegation:
    async def test_a_delegate_two_levels_down_finishes_and_so_does_its_caller(self) -> None:
        """Each level carries it, so the grandchild's approval never parks the parent's `task`."""
        seen, count = _counter()

        def level(child: Agent[None, Any] | None) -> Agent[None, Any]:
            calls = (
                _call("send_email", "c1", to="a@example.com")
                if child is None
                else _call("task", "t1", prompt="go")
            )
            agent = _agent(calls, capabilities=[NobodyAnswers.for_unattended(held_back=count)])
            if child is not None:

                @agent.tool_plain
                async def task(prompt: str) -> str:
                    result = await child.run(prompt)
                    assert isinstance(result.output, str)
                    return result.output

            return agent

        root = level(level(level(None)))

        result = await root.run("Delegate it")

        assert result.output == refusal("send_email", NOBODY_WAITS)
        assert seen == [1]
