"""What a run records when its history is compacted partway through.

The runner records a run's tool calls from the history the run ended with. A
compaction inside the run replaces the start of that history, so these drive
real agent runs that compact, and hand each result to the real `_run`: what it
writes to the transcript, what it returns, what it hands to `on_segment` and
what a parked run keeps.
"""

import json
from collections.abc import Sequence
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import Agent, AgentRunResult
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults
from pydantic_ai_harness.compaction import ClearToolResults, SlidingWindowCompaction

from app.agents.capabilities.compaction import (
    CompactionConfig,
    CompactionTrigger,
    MeteredCompaction,
    NotifyingSummarizingCompaction,
    build_strategy,
)
from app.agents.tool_call_ids import UniqueToolCallIds
from app.core.tool_identity import ToolIdentity
from app.services.agent_runner import AgentRunnerService, RunSegment
from app.services.transcript import RecordedToolCall, run_messages, tool_calls_in
from tests.test_agent_runner import _db, _prepared

pytestmark = pytest.mark.anyio

Strategy = Any


def _summarize() -> NotifyingSummarizingCompaction[Any]:
    strategy = build_strategy(CompactionConfig(strategy="summarize", keep_messages=3))
    assert isinstance(strategy, NotifyingSummarizingCompaction)
    strategy.model = FunctionModel(
        lambda _messages, _info: ModelResponse(parts=[TextPart("SUMMARY")]), model_name="summary"
    )
    return strategy


def _sliding() -> SlidingWindowCompaction[Any]:
    return SlidingWindowCompaction(keep_messages=3, preserve_first_user_message=False)


def _clearing() -> Strategy:
    return build_strategy(CompactionConfig(strategy="clear_tool_results", keep_tool_pairs=1))


def _clearing_inputs() -> Strategy:
    """As the history shelf clears a call: its arguments go too, so the response is rewritten."""
    return ClearToolResults(keep_pairs=1, clear_tool_inputs=True)


STRATEGIES = [
    pytest.param(_summarize, id="summarize"),
    pytest.param(_sliding, id="sliding_window"),
    pytest.param(_clearing, id="clear_tool_results"),
    pytest.param(_clearing_inputs, id="clear_tool_inputs"),
]


def _agent(
    strategy: Strategy | None,
    script: Sequence[str],
    *,
    call_id: str | None = None,
    renaming: bool = False,
) -> Agent[None, str | DeferredToolRequests]:
    """An agent that compacts before every request with `strategy`, calling the tools
    in `script` in turn and then answering. `send` waits for a person's approval.

    Each call is named after its script entry, or `call_id` for a provider that
    reuses one; `renaming` adds the capability every built agent carries."""
    answered = iter(script)

    def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        step = next(answered, None)
        if step is None:
            return ModelResponse(parts=[TextPart("done")])
        tool = "send" if step.startswith("send") else "lookup"
        return ModelResponse(
            parts=[ToolCallPart(tool, json.dumps({"q": step}), tool_call_id=call_id or step)]
        )

    agent = Agent(
        FunctionModel(answer),
        output_type=[str, DeferredToolRequests],
        capabilities=[
            *([UniqueToolCallIds()] if renaming else []),
            *(
                []
                if strategy is None
                else [
                    MeteredCompaction(
                        trigger=CompactionTrigger(fraction=0.001, context_window=1_000),
                        wrapped=strategy,
                    )
                ]
            ),
        ],
    )

    @agent.tool_plain
    def lookup(q: str) -> str:
        return f"found {q} " + "word " * 40

    @agent.tool_plain(requires_approval=True)
    def send(q: str) -> str:
        return f"sent {q}"

    return agent


def _older_history() -> list[ModelMessage]:
    """A stored history from before messages carried a run id: a call of its own."""
    return [
        ModelRequest(parts=[UserPromptPart("earlier " + "word " * 40)]),
        ModelResponse(parts=[ToolCallPart("lookup", '{"q": "h1"}', tool_call_id="h1")]),
        ModelRequest(parts=[ToolReturnPart("lookup", "earlier result", tool_call_id="h1")]),
        ModelResponse(parts=[TextPart("earlier answer")]),
    ]


async def _recorded(
    result: AgentRunResult[Any],
    *,
    parked: dict[str, str] | None = None,
    deferred: DeferredToolResults | None = None,
) -> tuple[dict[str, Any], RunSegment, list[RunSegment], Any]:
    """Hand a finished agent run to the runner and read back what it recorded."""
    service = AgentRunnerService(_db())
    prepared = _prepared()
    prepared.approvals = MagicMock(parked=parked or {}, requested=[])
    prepared.built.agent.run = AsyncMock(return_value=result)
    handed: list[RunSegment] = []

    async def on_segment(segment: RunSegment) -> None:
        handed.append(segment)

    with (
        patch.object(service.transcript, "record", new=AsyncMock(return_value=None)) as record,
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish,
        patch("app.services.routine_delivery.RoutineDeliveryService.queue", new=AsyncMock()),
    ):
        segment = await service._run(
            prepared,
            user_prompt=None,
            said=None,
            message_history=None,
            deferred_tool_results=deferred,
            on_segment=on_segment,
        )
    return record.await_args.kwargs, segment, handed, finish.await_args


def _ids(calls: Sequence[RecordedToolCall]) -> list[str]:
    return [call.tool_call_id for call in calls]


@pytest.mark.parametrize("strategy", STRATEGIES)
async def test_every_call_a_run_made_is_recorded_after_it_compacted(strategy: Any) -> None:
    result = await _agent(strategy(), ["c1", "c2", "c3", "c4"]).run(
        "new question", message_history=_older_history()
    )
    assert result.compactions

    recorded, segment, handed, _finish = await _recorded(result)

    assert _ids(recorded["tool_calls"]) == ["c1", "c2", "c3", "c4"]
    assert all(call.result.startswith("found c") for call in recorded["tool_calls"])
    assert recorded["settled"] == {}
    assert _ids(segment.tool_calls) == ["c1", "c2", "c3", "c4"]
    assert [_ids(each.tool_calls) for each in handed] == [["c1", "c2", "c3", "c4"]]


async def test_compacted_calls_keep_their_visibility_and_results() -> None:
    result = await _agent(_summarize(), ["c1", "c2", "c3", "c4"]).run("new question")
    assert result.compactions
    calls = tool_calls_in(
        run_messages(result),
        identities={
            "c1": ToolIdentity(ui_visibility="private"),
            "c2": ToolIdentity(ui_visibility="redacted"),
        },
    )
    assert _ids(calls) == ["c1", "c2", "c3", "c4"]
    assert [call.ui_visibility for call in calls] == ["private", "redacted", None, None]
    for call in calls:
        assert call.result is not None
        assert call.result.startswith(f"found {call.tool_call_id} ")


async def test_a_run_that_did_not_compact_records_what_it_always_did() -> None:
    result = await _agent(None, ["c1", "c2"]).run("question", message_history=_older_history())
    assert not result.compactions

    recorded, _segment, _handed, _finish = await _recorded(result)

    assert _ids(recorded["tool_calls"]) == ["c1", "c2"]


@pytest.mark.parametrize("strategy", STRATEGIES)
async def test_a_history_without_run_ids_is_never_recorded_as_this_runs(strategy: Any) -> None:
    """A stored history written before messages carried a run id, compacted away
    by this run: its call was recorded by the run that made it."""
    result = await _agent(strategy(), ["c1", "c2", "c3"]).run(
        "new question", message_history=_older_history()
    )
    summarized = [message for record in result.compactions for message in record.summarized or ()]
    assert any(
        isinstance(part, ToolCallPart) and part.tool_call_id == "h1"
        for message in summarized
        for part in message.parts
    )

    recorded, _segment, _handed, _finish = await _recorded(result)

    assert "h1" not in _ids(recorded["tool_calls"])
    assert _ids(recorded["tool_calls"]) == ["c1", "c2", "c3"]


@pytest.mark.parametrize("strategy", STRATEGIES)
async def test_a_run_parked_after_it_compacted_records_the_calls_before_the_park(
    strategy: Any,
) -> None:
    result = await _agent(strategy(), ["c1", "c2", "c3", "send4"]).run(
        "new question", message_history=_older_history()
    )
    assert isinstance(result.output, DeferredToolRequests)
    assert result.compactions

    recorded, _segment, _handed, _finish = await _recorded(result, parked={"send4": "send4"})

    assert _ids(recorded["tool_calls"]) == ["c1", "c2", "c3", "send4"]
    assert recorded["parked"] == frozenset({"send4"})
    calls = {call.tool_call_id: call for call in recorded["tool_calls"]}
    assert calls["send4"].result is None


@pytest.mark.parametrize("strategy", STRATEGIES)
async def test_an_approved_call_spanning_a_compaction_settles_exactly_once(strategy: Any) -> None:
    """A run parks, and resumes in another execution that compacts again: the
    approved call's return settles the step left open, once, and nothing the
    first execution recorded is recorded again."""
    parked = await _agent(strategy(), ["c1", "c2", "send3"]).run(
        "new question", message_history=_older_history()
    )
    assert isinstance(parked.output, DeferredToolRequests)
    first, _segment, _handed, _finish = await _recorded(parked, parked={"send3": "send3"})

    resumed = await _agent(strategy(), ["c4", "c5"]).run(
        message_history=parked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"send3": True}),
    )
    assert resumed.run_id != parked.run_id
    assert resumed.compactions
    second, segment, _handed, _finish = await _recorded(
        resumed, deferred=DeferredToolResults(approvals={"send3": True})
    )

    assert _ids(first["tool_calls"]) == ["c1", "c2", "send3"]
    assert _ids(second["tool_calls"]) == ["c4", "c5"]
    assert second["settled"] == {"send3": "sent send3"}
    assert segment.settled == {"send3": "sent send3"}


@pytest.mark.parametrize("renaming", [True, False], ids=["renamed", "reused"])
@pytest.mark.parametrize("strategy", STRATEGIES)
async def test_a_provider_reusing_an_id_across_a_compaction_records_each_call_apart(
    strategy: Any, renaming: bool
) -> None:
    """Some providers name every response's call `call_0`. Renamed as it arrives,
    each call has its own id; and where an id is shared anyway, each call keeps its
    own arguments and result rather than one being written over the other."""
    result = await _agent(
        strategy(), ["c1", "c2", "c3", "c4"], call_id="call_0", renaming=renaming
    ).run("new question")
    assert result.compactions

    recorded, _segment, _handed, _finish = await _recorded(result)

    calls = recorded["tool_calls"]
    assert [call.args["q"] for call in calls] == ["c1", "c2", "c3", "c4"]
    assert all(call.result.startswith(f"found {call.args['q']} ") for call in calls)
    if renaming:
        assert _ids(calls) == ["call_0", "call_0_r2", "call_0_r3", "call_0_r4"]


@pytest.mark.parametrize("renaming", [True, False], ids=["renamed", "reused"])
@pytest.mark.parametrize("strategy", STRATEGIES)
async def test_a_parked_call_sharing_an_earlier_calls_id_stays_pending(
    strategy: Any, renaming: bool
) -> None:
    result = await _agent(
        strategy(), ["c1", "c2", "send3"], call_id="call_0", renaming=renaming
    ).run("new question")
    assert isinstance(result.output, DeferredToolRequests)
    assert result.compactions
    (parked,) = result.output.approvals

    recorded, _segment, _handed, _finish = await _recorded(
        result, parked={parked.tool_call_id: parked.tool_call_id}
    )

    calls = recorded["tool_calls"]
    assert [call.args["q"] for call in calls] == ["c1", "c2", "send3"]
    assert calls[-1].result is None
    assert [call.result is not None for call in calls[:-1]] == [True, True]
    assert recorded["parked"] == frozenset({parked.tool_call_id})
    if renaming:
        assert parked.tool_call_id == "call_0_r3"
