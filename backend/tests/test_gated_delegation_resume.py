"""A delegation that itself needs approval, whose delegate then needs one too.

Approving the delegation (`task`) let the delegate run until its own gated tool
parked the run. Approving that tool resumed the run, and the replay reached the
parent's `task` call again - through the gate, with no decision for it, because
the run's decisions are only the ones for its latest park. So it parked on the
delegation once more, the delegate's place was not kept, and approving the
delegation again started the delegate over to ask for its tool again: a loop that
ran for as long as somebody kept approving.

`ApprovalChannel.continuing` names the `task` calls a resume continues: each one
already passed its gate, since its delegate ran and parked inside it. These drive
the real capability, the real gate and the runner's real verdict split through
every park until the run answers, one level down and two.
"""

from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessagesTypeAdapter, ToolCallPart
from pydantic_ai.tools import DeferredToolRequests
from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities.approval import (
    ApprovalGate,
    ApprovalGranted,
    ApprovalPending,
    ApprovalRequest,
)
from app.agents.capabilities.subagents._journal import ActingDelegate
from app.agents.deps import AgentDeps
from app.agents.organization_rules import OrganizationRules, RuleBook
from app.agents.subagent_runtime import DelegationStash, ResolvedSubagent
from app.agents.tool_rules import RuleInForce, ToolRule
from app.db.models.agent_run import ApprovalDecidedVia, ApprovalStatus, RunSurface
from app.services.agent_runner import AgentRunnerService, ApprovalChannel
from tests.test_agent_runner import _ctx, _parked_run
from tests.test_agent_runner import (
    _in_no_group as _in_no_group,
)
from tests.test_agent_runner import (
    _no_connected_chat_bindings as _no_connected_chat_bindings,
)
from tests.test_agent_runner import (
    _no_conversation_shares as _no_conversation_shares,
)
from tests.test_agent_runner import (
    _no_current_cap as _no_current_cap,
)
from tests.test_agent_runner import (
    _nobody_the_account_describes as _nobody_the_account_describes,
)
from tests.test_runner_speech_defaults import SpeechRun
from tests.test_runner_speech_defaults import speech_run as speech_run
from tests.test_subagent_nested_resume import (
    GATED_TOOL,
    MIDDLE,
    SPECIALIST,
    _answer,
    _capability,
    _delegating_model,
    _Looking,
    _parked_state,
    _Queue,
    _resolved,
    _Row,
    _specialist_delegate,
    _to_register,
    _tools_then_report,
    _write_approvals,
)

pytestmark = pytest.mark.anyio

DELEGATION_TOOL = "task"


def _gating_delegation() -> ApprovalGate:
    """What an agent whose `task` asks first is built with."""
    return ApprovalGate(
        required_tool_names=frozenset({DELEGATION_TOOL}), tool_ids={DELEGATION_TOOL: "task"}
    )


def _gated_middle(
    *, calls: list[dict[str, Any]], stash: DelegationStash, cities: tuple[str, ...] = ("Krakow",)
) -> ResolvedSubagent:
    """A delegate whose own delegation asks first, above a specialist whose tool does."""

    def build_it() -> PydanticAgent[Any, Any]:
        return PydanticAgent(
            _delegating_model("edited", SPECIALIST),
            output_type=[str, DeferredToolRequests],
            capabilities=[
                _gating_delegation(),
                _capability(
                    _specialist_delegate(gated=True, calls=calls, cities=cities),
                    stash=stash,
                    depth=1,
                ),
            ],
        )

    return _resolved(MIDDLE, build_it)


FILING_TOOL = "file_report"


@dataclass
class _Filing(AbstractCapability[AgentDeps]):
    """A gated tool of the parent's own, called after its delegation returned.

    A capability for the reason `_Looking` is one: the gate does not gate a plain
    function tool that no capability owns.
    """

    calls: list[str] = field(default_factory=list)

    def get_toolset(self) -> FunctionToolset[AgentDeps]:
        async def file_report(_ctx: RunContext[AgentDeps], title: str) -> str:
            """File a report. Side-effecting, for the purposes of the gate."""
            self.calls.append(title)
            return f"filed {title}"

        return FunctionToolset([file_report], id="filing")


@dataclass
class _Run:
    """Every park of one run, decided as somebody approving each card would."""

    asked: list[tuple[str, str | None]] = field(default_factory=list)
    """`(tool, delegate)` per approval card, in the order they were shown."""

    call_ids: list[str] = field(default_factory=list)
    """The tool call each card was for, in the same order."""


def _parent(
    delegate: Any,
    stash: DelegationStash,
    filing: _Filing | None,
    *,
    gate_task: bool = True,
    task_call_id: str | None = None,
    rules: OrganizationRules | None = None,
) -> PydanticAgent[Any, Any]:
    """The run somebody started: it delegates, and may then file a report itself."""
    if filing is None:
        model = (
            _delegating_model("answer", delegate(stash).name)
            if task_call_id is None
            else _tools_then_report(
                "answer",
                ToolCallPart(
                    DELEGATION_TOOL,
                    {"description": "the weather in Krakow", "subagent_type": delegate(stash).name},
                    tool_call_id=task_call_id,
                ),
            )
        )
        gate = _gating_delegation() if gate_task else ApprovalGate(required_tool_names=frozenset())
        extra: list[AbstractCapability[AgentDeps]] = []
    else:
        model = _tools_then_report(
            "answer",
            ToolCallPart(
                DELEGATION_TOOL,
                {"description": "the weather in Krakow", "subagent_type": delegate(stash).name},
            ),
            ToolCallPart(FILING_TOOL, {"title": "weather"}),
        )
        gate = ApprovalGate(
            required_tool_names=frozenset({DELEGATION_TOOL, FILING_TOOL}),
            tool_ids={DELEGATION_TOOL: "task"},
        )
        filing.id = "filing"
        extra = [filing]
    if rules is not None:
        gate = replace(gate, tool_ids={DELEGATION_TOOL: "task"}, rules=rules)
    return PydanticAgent(
        model,
        output_type=[str, DeferredToolRequests],
        capabilities=[gate, _capability(delegate(stash), stash=stash), *extra],
    )


def _stale_row(tool_id: str, args: dict[str, Any], delegate: str | None) -> SimpleNamespace:
    """An approved row from an earlier park, whose id the parked state no longer names."""
    return _decision_row(
        _Row(
            id=uuid4(),
            tool_id=tool_id,
            tool_args=args,
            subagent_name=delegate,
            subagent_agent_id=None,
            status=ApprovalStatus.APPROVED.value,
        )
    )


def _decision_row(
    row: _Row,
    *,
    decided_by: UUID | None = None,
    tool_call_id: str | None = None,
    decided_via: ApprovalDecidedVia = ApprovalDecidedVia.CLICK,
) -> SimpleNamespace:
    """Include the persisted approval authority that the runner reads on resume."""
    return SimpleNamespace(
        id=row.id,
        tool_call_id=tool_call_id,
        decided_via=decided_via.value,
        capability_tool_id=row.capability_tool_id,
        subagent_name=row.subagent_name,
        status=row.status,
        tool_args=row.tool_args,
        note=row.note,
        always_asks=False,
        platform_call=False,
        decided_by_user_id=decided_by,
    )


async def _approve_until_it_answers(
    delegate: Any,
    *,
    continuing: bool = True,
    most: int = 8,
    filing: _Filing | None = None,
    earlier: list[SimpleNamespace] | None = None,
    gate_task: bool = True,
    task_call_id: str | None = None,
    rules: OrganizationRules | None = None,
) -> tuple[Any, _Run]:
    """Start a run whose `task` asks first and approve every park until it answers.

    Each resume is assembled as `resume` assembles one: a fresh tree, the stash
    loaded from the park, this park's verdicts in `decided` and every delegation
    it parked inside in `continuing`. The verdicts come from the runner's real
    `_decisions`, which is handed every approval row the run has accumulated - the
    ones decided at earlier parks as well as this one's, as the repository returns
    them. `delegate(stash)` builds the run's delegate again for each turn, as the
    runner rebuilds it from the parked version. `earlier` seeds rows already on
    the run before it starts, as a run parked by an older version of the loop has.
    """
    run = _Run()
    ctx = _ctx()
    rows: list[SimpleNamespace] = list(earlier or [])
    service = AgentRunnerService(MagicMock())
    stash = DelegationStash()
    channel = ApprovalChannel(organization_id=uuid4(), agent_id=uuid4(), run_id=uuid4())
    result = await _parent(
        delegate, stash, filing, gate_task=gate_task, task_call_id=task_call_id, rules=rules
    ).run(
        "what is the weather in Krakow",
        deps=AgentDeps(organization_id=uuid4(), run_id=uuid4(), request_approval=channel),
    )
    for _ in range(most):
        if not isinstance(result.output, DeferredToolRequests):
            return result, run
        queue = _Queue()
        await _write_approvals(channel, queue)
        state = _parked_state(result, channel=channel, stash=stash)
        for row in queue.rows:
            if str(row.id) in state.tool_call_ids:
                run.asked.append((row.tool_id, row.subagent_name))
                run.call_ids.append(state.tool_call_ids[str(row.id)])
        queue.decide(approved=True)
        rows += [
            _decision_row(
                row, decided_by=ctx.user_id, tool_call_id=state.tool_call_ids.get(str(row.id))
            )
            for row in queue.rows
        ]
        with patch(
            "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
            new=AsyncMock(return_value=list(rows)),
        ):
            decided, plan = await service._decisions(
                ctx, run=MagicMock(id=uuid4(), user_id=None), state=state
            )
        stash = DelegationStash(
            resuming=plan.delegations,
            spent=plan.spent,
            started=plan.started,
            to_register=_to_register(state, plan),
        )
        channel = ApprovalChannel(
            organization_id=uuid4(),
            agent_id=uuid4(),
            run_id=uuid4(),
            decided=decided,
            continuing=dict(plan.continuing) if continuing else {},
            carded=plan.carded,
        )
        result = await _parent(
            delegate, stash, filing, gate_task=gate_task, task_call_id=task_call_id, rules=rules
        ).run(
            None,
            deps=AgentDeps(organization_id=uuid4(), run_id=uuid4(), request_approval=channel),
            message_history=ModelMessagesTypeAdapter.validate_python(state.messages),
            deferred_tool_results=plan.results,
        )
    return result, run


class TestAnApprovedDelegationIsNotAskedAgain:
    async def test_one_decision_each_then_the_answer(self):
        """The delegation once, the delegate's tool once, then the run answers."""
        calls: list[dict[str, Any]] = []

        result, run = await _approve_until_it_answers(
            lambda _stash: _specialist_delegate(gated=True, calls=calls)
        )

        assert not isinstance(result.output, DeferredToolRequests), run.asked
        assert run.asked == [(DELEGATION_TOOL, None), (GATED_TOOL, SPECIALIST)]
        assert "21C and clear" in _answer(result)
        # Continued, not started over: the approved tool ran once.
        assert calls == [{"city": "Krakow"}]

    async def test_nor_when_a_rule_of_the_organization_asks_about_delegating(self):
        rule = ToolRule.model_validate(
            {
                "decision": "ask",
                "tool": {"source": "capability", "capability_id": "subagents", "tool": "task"},
            }
        )
        book = RuleBook([RuleInForce(rule, rule_id=uuid4())])
        rules = OrganizationRules(book, read=AsyncMock(return_value=book), refused=MagicMock())
        calls: list[dict[str, Any]] = []

        result, run = await _approve_until_it_answers(
            lambda _stash: _specialist_delegate(gated=True, calls=calls),
            gate_task=False,
            rules=rules,
        )

        assert run.asked == [(DELEGATION_TOOL, None), (GATED_TOOL, SPECIALIST)]
        assert "21C and clear" in _answer(result)
        assert calls == [{"city": "Krakow"}]

    async def test_without_the_continued_delegations_it_asks_for_ever(self):
        """The loop this fixes, pinned so the reason for `continuing` stays visible."""
        calls: list[dict[str, Any]] = []

        result, run = await _approve_until_it_answers(
            lambda _stash: _specialist_delegate(gated=True, calls=calls),
            continuing=False,
            most=4,
        )

        assert isinstance(result.output, DeferredToolRequests)
        assert run.asked == [
            (DELEGATION_TOOL, None),
            (GATED_TOOL, SPECIALIST),
            (DELEGATION_TOOL, None),
            (GATED_TOOL, SPECIALIST),
        ]

    async def test_two_levels_down_each_delegation_is_asked_once(self):
        """A delegate's own gated delegation is continued too, not only the run's."""
        calls: list[dict[str, Any]] = []

        result, run = await _approve_until_it_answers(
            lambda stash: _gated_middle(calls=calls, stash=stash)
        )

        assert not isinstance(result.output, DeferredToolRequests), run.asked
        assert run.asked == [
            (DELEGATION_TOOL, None),
            (DELEGATION_TOOL, MIDDLE),
            (GATED_TOOL, SPECIALIST),
        ]
        assert "21C and clear" in _answer(result)
        assert calls == [{"city": "Krakow"}]


class TestADelegationThatParksTwice:
    async def test_every_gated_call_is_asked_once_and_runs_once(self):
        """`task`, then both of the delegate's tools, then the parent's own tool."""
        calls: list[dict[str, Any]] = []
        filing = _Filing()

        result, run = await _approve_until_it_answers(
            lambda _stash: _specialist_delegate(
                gated=True, calls=calls, cities=("Krakow", "Gdansk")
            ),
            filing=filing,
        )

        assert not isinstance(result.output, DeferredToolRequests), run.asked
        assert run.asked == [
            (DELEGATION_TOOL, None),
            (GATED_TOOL, SPECIALIST),
            (GATED_TOOL, SPECIALIST),
            (FILING_TOOL, None),
        ]
        assert len(set(run.call_ids)) == len(run.call_ids)
        assert calls == [{"city": "Krakow"}, {"city": "Gdansk"}]
        assert filing.calls == ["weather"]
        assert "filed weather" in _answer(result)

    async def test_two_levels_down_every_gated_call_is_asked_once_and_runs_once(self):
        calls: list[dict[str, Any]] = []
        filing = _Filing()

        result, run = await _approve_until_it_answers(
            lambda stash: _gated_middle(calls=calls, stash=stash, cities=("Krakow", "Gdansk")),
            filing=filing,
        )

        assert not isinstance(result.output, DeferredToolRequests), run.asked
        assert run.asked == [
            (DELEGATION_TOOL, None),
            (DELEGATION_TOOL, MIDDLE),
            (GATED_TOOL, SPECIALIST),
            (GATED_TOOL, SPECIALIST),
            (FILING_TOOL, None),
        ]
        assert len(set(run.call_ids)) == len(run.call_ids)
        assert calls == [{"city": "Krakow"}, {"city": "Gdansk"}]
        assert filing.calls == ["weather"]
        assert "filed weather" in _answer(result)

    async def test_a_run_parked_by_the_old_loop_asks_once_more_then_answers(self):
        """The recorded recovery for a run an earlier version of the loop left parked.

        That loop re-asked the delegation, so the run holds a pending `task` card
        beside approved rows of earlier parks: the first `task` and the delegate's
        tool. Approving the pending card starts the delegate over, which asks for
        its tool once more as a new row; approving that answers. The stale rows
        name approvals the parked state no longer holds, so they are never
        replayed, and the tool runs once.
        """
        calls: list[dict[str, Any]] = []
        stale = [
            _stale_row(DELEGATION_TOOL, {"subagent_type": SPECIALIST}, None),
            _stale_row(GATED_TOOL, {"city": "Krakow"}, SPECIALIST),
        ]

        result, run = await _approve_until_it_answers(
            lambda _stash: _specialist_delegate(gated=True, calls=calls), earlier=stale
        )

        assert not isinstance(result.output, DeferredToolRequests), run.asked
        assert run.asked == [(DELEGATION_TOOL, None), (GATED_TOOL, SPECIALIST)]
        assert calls == [{"city": "Krakow"}]
        assert "21C and clear" in _answer(result)


async def test_the_runner_hands_its_channel_the_delegations_it_resumed(
    speech_run: SpeechRun,
) -> None:
    state = speech_run
    stopped = uuid4()
    await state.service._assemble(
        state.ctx,
        agent=state.agent,
        spec=state.spec,
        existing_run=_parked_run(text_to_speech_defaults=state.defaults.model_dump(mode="json")),
        surface=RunSurface.API,
        conversation_id=None,
        user_name=None,
        extra_toolsets=None,
        exposure=None,
        decided={},
        resuming={},
        already_spent={},
        already_started={"task-call-1": None, "task-call-2": None},
        already_continuing={"task-call-1": None, "task-call-2": "delegate-A"},
        already_stopped_plans=[stopped],
    )

    channel = state.factory.call_args.kwargs["request_approval"]
    assert channel.continuing == {"task-call-1": None, "task-call-2": "delegate-A"}
    # A plan a step of which failed before the park still covers nothing.
    assert channel.stopped_plans == {stopped}


class TestTheChannelContinuesOnlyWhatItWasTold:
    @staticmethod
    def _asking(tool_call_id: str) -> ApprovalRequest:
        return ApprovalRequest(
            capability_id="subagents",
            tool_name=DELEGATION_TOOL,
            tool_call_id=tool_call_id,
            capability_tool_id="task",
            tool_args={"subagent_type": SPECIALIST, "description": "the weather in Krakow"},
        )

    @pytest.mark.parametrize("carded", [True, False])
    async def test_a_continued_delegation_runs_with_its_own_arguments_once(self, carded: bool):
        """Named on a card only when somebody approved the delegation on its own card:
        one a remembered approval let through stays as private as it ran."""
        channel = ApprovalChannel(
            organization_id=uuid4(),
            agent_id=uuid4(),
            run_id=uuid4(),
            continuing={"call-1": None},
            carded=frozenset({"call-1"}) if carded else frozenset(),
        )

        first = await channel(self._asking("call-1"))
        again = await channel(self._asking("call-1"))

        assert first == ApprovalGranted(self._asking("call-1").tool_args, on_card=carded)
        # A second call under the same id is a new act and parks like any other.
        assert isinstance(again, ApprovalPending)
        assert [parked.tool_call_id for parked in channel.requested] == ["call-1"]

    async def test_another_call_is_not_continued(self):
        channel = ApprovalChannel(
            organization_id=uuid4(), agent_id=uuid4(), run_id=uuid4(), continuing={"call-1": None}
        )

        assert isinstance(await channel(self._asking("call-2")), ApprovalPending)
        assert channel.continuing == {"call-1": None}


def _as_delegate(task_id: str | None) -> Any:
    """Make `acting_delegate()` answer as it does inside that delegation's run."""
    return patch(
        "app.services.agent_runner.acting_delegate",
        return_value=None
        if task_id is None
        else ActingDelegate(name=SPECIALIST, task_id=task_id, agent_id=None, depth=1),
    )


@pytest.mark.security
class TestAContinuedDelegationIsGrantedOnlyToItsOwnReplayedTask:
    @staticmethod
    def _channel(owner: str | None = None) -> ApprovalChannel:
        return ApprovalChannel(
            organization_id=uuid4(), agent_id=uuid4(), run_id=uuid4(), continuing={"call-1": owner}
        )

    async def test_a_gated_call_that_is_not_the_delegation_tool_parks(self):
        channel = self._channel()
        email = ApprovalRequest(
            capability_id="email",
            tool_name="send_email",
            tool_call_id="call-1",
            capability_tool_id="send_email",
            tool_args={"to": "a@example.com"},
        )

        with _as_delegate(None):
            decision = await channel(email)

        assert isinstance(decision, ApprovalPending)
        assert [parked.tool_call_id for parked in channel.requested] == ["call-1"]
        assert channel.continuing == {"call-1": None}

    async def test_a_renamed_delegation_tool_is_still_the_delegation_tool(self):
        channel = self._channel()
        renamed = replace(
            TestTheChannelContinuesOnlyWhatItWasTold._asking("call-1"), tool_name="hand_over"
        )

        with _as_delegate(None):
            assert isinstance(await channel(renamed), ApprovalGranted)

    async def test_a_tool_with_the_delegations_name_but_another_owner_parks(self):
        channel = self._channel()
        lookalike = ApprovalRequest(
            capability_id="mcp",
            tool_name=DELEGATION_TOOL,
            tool_call_id="call-1",
            tool_args={},
        )

        with _as_delegate(None):
            assert isinstance(await channel(lookalike), ApprovalPending)

    async def test_the_delegation_asked_from_another_level_parks(self):
        asking = TestTheChannelContinuesOnlyWhatItWasTold._asking("call-1")

        run_owned = self._channel(None)
        with _as_delegate("delegate-A"):
            assert isinstance(await run_owned(asking), ApprovalPending)

        delegate_owned = self._channel("delegate-A")
        with _as_delegate(None):
            assert isinstance(await delegate_owned(asking), ApprovalPending)
        with _as_delegate("delegate-B"):
            assert isinstance(
                await self._channel("delegate-A")(
                    TestTheChannelContinuesOnlyWhatItWasTold._asking("call-1")
                ),
                ApprovalPending,
            )

    async def test_a_delegate_with_no_task_id_is_not_the_runs_own_agent(self):
        channel = self._channel(None)
        asking = TestTheChannelContinuesOnlyWhatItWasTold._asking("call-1")

        with patch(
            "app.services.agent_runner.acting_delegate",
            return_value=ActingDelegate(name=SPECIALIST, task_id=None, agent_id=None, depth=1),
        ):
            assert isinstance(await channel(asking), ApprovalPending)

    async def test_the_delegation_from_its_own_level_is_granted_once(self):
        channel = self._channel("delegate-A")
        asking = TestTheChannelContinuesOnlyWhatItWasTold._asking("call-1")

        with _as_delegate("delegate-A"):
            first = await channel(asking)
            again = await channel(asking)

        assert first == ApprovalGranted(asking.tool_args)
        assert isinstance(again, ApprovalPending)
        assert channel.continuing == {}

    async def test_an_ungated_delegations_entry_grants_nothing_to_another_tool(self):
        channel = self._channel()
        email = ApprovalRequest(
            capability_id="email",
            tool_name="send_email",
            tool_call_id="call-1",
            capability_tool_id="send_email",
            tool_args={},
        )

        with _as_delegate(None):
            assert isinstance(await channel(email), ApprovalPending)
            assert isinstance(await channel(email), ApprovalPending)

    async def test_a_delegates_gated_tool_sharing_a_continuing_id_still_asks(self):
        """The delegate's second tool call carries the id of the parent's ungated `task`."""
        calls: list[dict[str, Any]] = []
        looking = _Looking(calls=calls)

        def delegate(stash: DelegationStash) -> ResolvedSubagent:
            def build_it() -> PydanticAgent[Any, Any]:
                looking.id = "looking"
                return PydanticAgent(
                    _tools_then_report(
                        "weather",
                        ToolCallPart(GATED_TOOL, {"city": "Krakow"}, tool_call_id="own-1"),
                        ToolCallPart(GATED_TOOL, {"city": "Warsaw"}, tool_call_id="the-task-call"),
                    ),
                    output_type=[str, DeferredToolRequests],
                    capabilities=[
                        ApprovalGate(required_tool_names=frozenset({GATED_TOOL})),
                        looking,
                    ],
                )

            return _resolved(SPECIALIST, build_it)

        result, run = await _approve_until_it_answers(
            delegate, gate_task=False, task_call_id="the-task-call"
        )

        assert not isinstance(result.output, DeferredToolRequests), run.asked
        assert run.asked == [(GATED_TOOL, SPECIALIST), (GATED_TOOL, SPECIALIST)]
        assert run.call_ids == ["own-1", "the-task-call"]
        assert calls == [{"city": "Krakow"}, {"city": "Warsaw"}]
