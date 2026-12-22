"""Tool call ids that name one call per conversation (#2171).

Some OpenAI-compatible servers number calls from zero on every response, so the
second turn's call is `call_0` again; a model scripted to do exactly that shows
the later call renamed and the earlier one untouched.
"""

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai_harness.compaction import SlidingWindowCompaction

from app.agents.capabilities.compaction import CompactionTrigger, MeteredCompaction
from app.agents.deps import AgentDeps
from app.agents.tool_call_ids import UniqueToolCallIds, fresh_call_id, used_call_ids
from app.services.transcript import run_messages

pytestmark = pytest.mark.anyio


def test_an_unused_id_is_kept_and_a_used_one_gets_the_first_free_suffix() -> None:
    used = {"call_0", "call_0_r2"}
    assert fresh_call_id("call_1", used) == "call_1"
    assert fresh_call_id("call_0", used) == "call_0_r3"
    # Recorded, so a second call reusing it in the same response differs again.
    assert fresh_call_id("call_0", used) == "call_0_r4"


def _numbering_from_zero(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    """A provider that names every response's first call `call_0`."""
    if isinstance(messages[-1].parts[-1], ToolCallPart) or any(
        part.part_kind == "tool-return" for part in messages[-1].parts
    ):
        return ModelResponse(parts=[TextPart("done")])
    return ModelResponse(parts=[ToolCallPart("lookup", {}, tool_call_id="call_0")])


async def test_a_later_turn_s_call_is_renamed_and_the_earlier_one_kept() -> None:
    agent = Agent[AgentDeps, str](
        FunctionModel(_numbering_from_zero), capabilities=[UniqueToolCallIds()]
    )

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    first = await agent.run("one", deps=AgentDeps())
    second = await agent.run("two", deps=AgentDeps(), message_history=first.all_messages())

    ids = [
        part.tool_call_id
        for message in second.all_messages()
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    ]
    assert ids == ["call_0", "call_0_r2"]
    assert used_call_ids(second.all_messages()) == {"call_0", "call_0_r2"}


def _always_call_0(script: list[str]):
    """A provider naming every response's call `call_0`, calling `script`'s tools in turn."""
    asked = iter(script)

    def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        tool = next(asked, None)
        if tool is None:
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart(tool, {}, tool_call_id="call_0")])

    return respond


def _compacting() -> MeteredCompaction[AgentDeps]:
    return MeteredCompaction(
        trigger=CompactionTrigger(fraction=0.001, context_window=1_000),
        wrapped=SlidingWindowCompaction(keep_messages=2, preserve_first_user_message=False),
    )


def _ids(messages: list[ModelMessage]) -> list[str]:
    return [
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    ]


async def test_an_id_a_compaction_removed_stays_used_for_the_rest_of_the_run() -> None:
    """The request after a compaction no longer carries the earlier `call_0`, and
    the run still records that call, so the later one is renamed all the same."""
    agent = Agent[AgentDeps, str](
        FunctionModel(_always_call_0(["lookup"] * 3)),
        capabilities=[UniqueToolCallIds(), _compacting()],
    )

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    result = await agent.run("go", deps=AgentDeps())

    assert result.compactions
    assert _ids(run_messages(result)) == ["call_0", "call_0_r2", "call_0_r3"]


async def test_the_ids_a_run_renamed_are_kept_on_that_run_only() -> None:
    """The capability is shared by every run of the agent, so what one run used
    must not make the next rename an id its own history never held."""

    def twice(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if len(_ids(messages)) == 2:
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart("lookup", {}, tool_call_id="call_0")])

    capability = UniqueToolCallIds()
    agent = Agent[AgentDeps, str](FunctionModel(twice), capabilities=[capability])

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    first = await agent.run("one", deps=AgentDeps())
    second = await agent.run("two", deps=AgentDeps())

    assert _ids(first.all_messages()) == ["call_0", "call_0_r2"]
    assert _ids(second.all_messages()) == ["call_0", "call_0_r2"]
    assert capability.used == set()


async def test_the_ids_a_compaction_replaced_are_counted_as_used() -> None:
    """What the stream renames by, read off the run's state as it goes."""
    agent = Agent[AgentDeps, str](
        FunctionModel(_always_call_0(["lookup", "lookup"])),
        capabilities=[UniqueToolCallIds(), _compacting()],
    )

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    result = await agent.run("go", deps=AgentDeps())

    assert "call_0" not in used_call_ids(result.all_messages())
    assert used_call_ids(result.all_messages(), result.compactions) == {"call_0", "call_0_r2"}
