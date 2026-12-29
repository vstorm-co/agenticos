"""Unavailable tools recover through routes the current runtime actually offers."""

from dataclasses import dataclass, replace
from unittest.mock import MagicMock

import pytest
from pydantic_ai import Agent, RunContext, Tool
from pydantic_ai.capabilities import AbstractCapability, ToolSearch
from pydantic_ai.exceptions import ToolFailed
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai_harness import CodeMode
from pydantic_ai_harness.file_system._tool_kinds import READ_FILE_KIND, step_aside_for_read_file
from pydantic_core import SchemaValidator, core_schema

from app.agents.code_mode import CodeCalls, code_mode
from app.agents.deps import AgentDeps
from app.agents.manifest import RunRecorder
from app.agents.tool_errors import ToolErrorEnvelope, ToolErrors
from app.agents.voice import AnswerUnknownTools, _ToolsOrUnavailable

pytestmark = pytest.mark.anyio


def _model(*calls: ToolCallPart) -> FunctionModel:
    remaining = iter(calls)

    def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        call = next(remaining, None)
        return ModelResponse(parts=[call] if call is not None else [TextPart("done")])

    return FunctionModel(respond)


def _failures(messages: list[ModelMessage]) -> list[ToolErrorEnvelope]:
    parts = [
        part for message in messages for part in message.parts if isinstance(part, ToolReturnPart)
    ]
    assert all(part.outcome != "retried" for part in parts)
    return [
        ToolErrorEnvelope.model_validate_json(part.content)
        for part in parts
        if part.outcome == "failed"
    ]


async def test_a_hidden_tool_can_be_discovered_and_called_after_its_structured_refusal() -> None:
    invoked: list[bool] = []
    agent = Agent[AgentDeps, str](
        _model(
            ToolCallPart("hidden", {}, "early"),
            ToolCallPart("search_tools", {"queries": ["hidden"]}, "search"),
            ToolCallPart("hidden", {}, "ready"),
        ),
        capabilities=[
            ToolSearch(strategy="keywords"),
            ToolErrors(),
            AnswerUnknownTools(structured=True),
        ],
    )

    @agent.tool_plain(defer_loading=True)
    def hidden() -> str:
        """Read the hidden record."""
        invoked.append(True)
        return "found"

    result = await agent.run("read the hidden record", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert failure.error.code == "tool_unavailable"
    assert failure.error.execution == "not_started"
    assert "Discover this tool with `search_tools`" in failure.error.message
    assert invoked == [True]


async def test_repeated_calls_before_discovery_do_not_exhaust_the_run() -> None:
    invoked: list[bool] = []
    agent = Agent[AgentDeps, str](
        _model(*(ToolCallPart("hidden", {}, f"call-{number}") for number in range(4))),
        capabilities=[
            ToolSearch(strategy="keywords"),
            ToolErrors(),
            AnswerUnknownTools(structured=True),
        ],
    )

    @agent.tool_plain(defer_loading=True)
    def hidden() -> str:
        invoked.append(True)
        return "found"

    result = await agent.run("read hidden", deps=AgentDeps())

    failures = _failures(result.all_messages())
    assert len(failures) == 4
    assert all(failure.error.execution == "not_started" for failure in failures)
    assert invoked == []


async def test_an_unavailable_tool_does_not_name_a_loader_or_search_route_that_is_absent() -> None:
    ctx = MagicMock(spec=RunContext)
    ctx.is_tool_available.return_value = False
    toolset: FunctionToolset[AgentDeps] = FunctionToolset()
    hidden = ToolsetTool(
        toolset=toolset,
        tool_def=ToolDefinition(name="hidden", defer_loading=True),
        max_retries=1,
        args_validator=SchemaValidator(core_schema.dict_schema()),
    )
    tool = _ToolsOrUnavailable({"hidden": hidden}, toolset, ctx, structured=True).get("hidden")

    with pytest.raises(ToolFailed) as failure:
        await AnswerUnknownTools(structured=True).before_tool_validate(
            ctx, call=ToolCallPart("hidden", {}), tool_def=tool.tool_def, args={}
        )

    envelope = ToolErrorEnvelope.model_validate_json(failure.value.message)
    assert (
        envelope.error.message
        == "This tool is not registered for direct invocation in the current context."
    )


async def test_a_name_absent_from_code_mode_does_not_get_an_invented_invocation_route() -> None:
    invoked: list[bool] = []
    agent = Agent[AgentDeps, str](
        _model(
            ToolCallPart("missing", {}, "missing"),
            ToolCallPart("run_code", {"code": "await read_record()"}, "supported"),
        ),
        capabilities=[
            ToolSearch(strategy="keywords"),
            ToolErrors(),
            AnswerUnknownTools(structured=True),
            code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=5),
            CodeCalls(recorder=RunRecorder()),
        ],
    )

    @agent.tool_plain
    def read_record() -> str:
        invoked.append(True)
        return "found"

    result = await agent.run("read a record", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert failure.error.code == "tool_unavailable"
    assert (
        failure.error.message
        == "This tool is not registered for direct invocation in the current context."
    )
    assert "permission" not in failure.error.message
    assert invoked == [True]


@dataclass
class _DeferredTools(AbstractCapability[AgentDeps]):
    invoked: int = 0

    def get_toolset(self) -> FunctionToolset[AgentDeps]:
        def guarded() -> str:
            self.invoked += 1
            return "found"

        def put_away(ctx: RunContext[AgentDeps]) -> str:
            ctx.unload_capability(self.id)
            return "unloaded"

        return FunctionToolset(tools=[guarded, put_away])


async def test_a_capability_gated_tool_names_its_registered_loader_then_executes_after_loading() -> (
    None
):
    capability = _DeferredTools(id="library", defer_loading=True)
    agent = Agent[AgentDeps, str](
        _model(
            ToolCallPart("guarded", {}, "early"),
            ToolCallPart("load_capability", {"id": "library"}, "load"),
            ToolCallPart("guarded", {}, "ready"),
        ),
        capabilities=[capability, ToolErrors(), AnswerUnknownTools(structured=True)],
    )

    result = await agent.run("read the guarded record", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert "load capability 'library' with `load_capability`" in failure.error.message
    assert failure.error.execution == "not_started"
    assert capability.invoked == 1


async def test_an_unknown_name_with_nothing_to_load_offers_no_route() -> None:
    agent = Agent[AgentDeps, str](
        _model(ToolCallPart("guarded", {}, "early")),
        capabilities=[ToolErrors(), AnswerUnknownTools(structured=True)],
    )

    result = await agent.run("read the guarded record", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert failure.error.message == (
        "This tool is not registered for direct invocation in the current context."
    )


async def test_an_unknown_name_with_several_unloaded_capabilities_lists_them_all() -> None:
    """Their tools are not listed until loaded, so the refusal cannot say which one holds it."""
    library = _DeferredTools(id="library", defer_loading=True)
    archive = _DeferredTools(id="archive", defer_loading=True)
    agent = Agent[AgentDeps, str](
        _model(ToolCallPart("guarded", {}, "early")),
        capabilities=[library, archive, ToolErrors(), AnswerUnknownTools(structured=True)],
    )

    result = await agent.run("read the guarded record", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert "Not loaded: 'archive', 'library'." in failure.error.message
    assert library.invoked == archive.invoked == 0


async def test_a_tool_of_an_unloaded_capability_names_the_capability_to_load_again() -> None:
    capability = _DeferredTools(id="library", defer_loading=True)
    agent = Agent[AgentDeps, str](
        _model(
            ToolCallPart("load_capability", {"id": "library"}, "load"),
            ToolCallPart("put_away", {}, "unload"),
            ToolCallPart("guarded", {}, "late"),
        ),
        capabilities=[capability, ToolErrors(), AnswerUnknownTools(structured=True)],
    )

    result = await agent.run("read the guarded record", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert "Load capability 'library' with `load_capability`" in failure.error.message
    assert capability.invoked == 0


@dataclass
class _HideAfterFirstStep(AbstractCapability[AgentDeps]):
    async def before_model_request(
        self, ctx: RunContext[AgentDeps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        if ctx.run_step > 1:
            parameters = request_context.model_request_parameters
            request_context.model_request_parameters = replace(
                parameters,
                function_tools=[
                    tool for tool in parameters.function_tools if tool.name != "lookup_record"
                ],
            )
        return request_context


@pytest.mark.security
async def test_a_withdrawn_tool_is_refused_when_core_rebuilds_the_step_s_tools() -> None:
    """A tool that steps aside for a file reader makes core replace the step's tools
    with a plain dict, so the refusal cannot rely on the stand-in being looked up."""
    calls: list[str] = []

    def lookup_record() -> str:
        """Look up the record."""
        calls.append("read")
        return "record"

    def read_file(path: str) -> str:
        """Read a file."""
        return path

    def spill_reader(path: str) -> str:
        """Read a spilled output."""
        return path

    async def reads_files(
        _ctx: RunContext[AgentDeps], definition: ToolDefinition
    ) -> ToolDefinition:
        return replace(definition, tool_kind=READ_FILE_KIND)

    agent = Agent[AgentDeps, str](
        _model(
            ToolCallPart("read_file", {"path": "a"}, "read"),
            ToolCallPart("lookup_record", {}, "withdrawn"),
        ),
        tools=[
            Tool[AgentDeps](lookup_record),
            Tool[AgentDeps](read_file, prepare=reads_files),
            Tool[AgentDeps](spill_reader, prepare=step_aside_for_read_file),
        ],
        capabilities=[_HideAfterFirstStep(), ToolErrors(), AnswerUnknownTools(structured=True)],
    )

    result = await agent.run("look it up", deps=AgentDeps())

    (failure,) = _failures(result.all_messages())
    assert calls == []
    assert failure.error.code == "tool_unavailable"
    assert failure.error.execution == "not_started"


async def test_a_script_calls_a_tool_withdrawn_before_code_mode_was_on() -> None:
    """Code mode moves tools behind `run_code`, so a withdrawal recorded before it
    was on is not enforced: nothing under it records the tool coming back."""
    calls: list[str] = []

    def lookup_record() -> str:
        """Look up the record."""
        calls.append("read")
        return "record"

    def other() -> str:
        """Another tool."""
        return "other"

    async def offered_first(
        ctx: RunContext[AgentDeps], definition: ToolDefinition
    ) -> ToolDefinition | None:
        return definition if ctx.run_step <= 1 else None

    first = await Agent[AgentDeps, str](
        _model(ToolCallPart("other", {}, "other")),
        tools=[Tool[AgentDeps](lookup_record, prepare=offered_first), Tool[AgentDeps](other)],
        capabilities=[AnswerUnknownTools(structured=True)],
    ).run("go", deps=AgentDeps())

    second = await Agent[AgentDeps, str](
        _model(ToolCallPart("run_code", {"code": "await lookup_record()"}, "script")),
        tools=[Tool[AgentDeps](lookup_record), Tool[AgentDeps](other)],
        capabilities=[CodeMode(), AnswerUnknownTools(structured=True)],
    ).run("again", deps=AgentDeps(), message_history=first.all_messages())

    (script,) = [
        part
        for message in second.new_messages()
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.tool_name == "run_code"
    ]
    assert calls == ["read"]
    assert "record" in str(script.content)
