"""The harness `ReportToolErrors` was evaluated against the local `ToolErrors`.

These tests pin that comparison. The wrapper reports an exception below the
capability hooks, so the local classification only reaches an exception through
its own formatter, and the default formatter gives the model far less. Nothing
here is wired into the runtime.
"""

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Literal

import pytest
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.agent import AgentRunResult
from pydantic_ai.capabilities import AbstractCapability, ValidatedToolArgs
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import ToolDefinition
from pydantic_ai_harness import ReportToolErrors

from app.agents.approval import refusal
from app.agents.capabilities.budget import BudgetExceeded, BudgetScope
from app.agents.deps import AgentDeps
from app.agents.tool_errors import (
    TOOL_ERROR_METADATA,
    ToolErrorEnvelope,
    ToolErrors,
    controlled_failure,
)
from app.agents.tool_identity import CaptureToolIdentity
from app.core.exceptions import AuthorizationError, EnvironmentCapacityError
from tests.test_tool_errors import _McpSchemaTools

pytestmark = pytest.mark.anyio

# The code a capacity refusal carries in the model-visible envelope.
CAPACITY_CODE = "tool_unavailable"

type Config = Literal["local", "pilot", "default"]
CONFIGS: tuple[Config, ...] = ("local", "pilot", "default")
SECRET = "https://api.example.com/?key=SECRET"


def _capabilities(config: Config) -> list[AbstractCapability[AgentDeps]]:
    if config == "local":
        return [ToolErrors()]
    if config == "pilot":
        return [
            ToolErrors(),
            ReportToolErrors(
                exceptions=(EnvironmentCapacityError,),
                format_error=lambda ctx, info: controlled_failure(info.name, info.error),
            ),
        ]
    return [ToolErrors(), ReportToolErrors()]


def _model(*calls: ToolCallPart) -> FunctionModel:
    turns = iter(calls)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        call = next(turns, None)
        return ModelResponse(parts=[call] if call is not None else [TextPart("done")])

    return FunctionModel(respond)


async def _run(
    config: Config,
    tool: Callable[[], str],
    *,
    extra: list[AbstractCapability[AgentDeps]] | None = None,
    deps: AgentDeps | None = None,
) -> AgentRunResult[str]:
    agent = Agent[AgentDeps, str](
        _model(ToolCallPart("act", {"value": "ARG"}, "call")),
        capabilities=[*(extra or []), *_capabilities(config)],
    )
    agent.tool_plain(lambda value: tool(), name="act")
    return await agent.run("go", deps=deps or AgentDeps())


def _seen(result: AgentRunResult[str]) -> list[tuple[str, bool]]:
    """What the model read for each tool call, with the error id removed."""
    seen: list[tuple[str, bool]] = []
    for message in result.all_messages():
        for part in message.parts:
            if isinstance(part, ToolReturnPart):
                marked = (part.metadata or {}).get(TOOL_ERROR_METADATA) is True
                seen.append((_anonymous(str(part.content)), marked))
            elif isinstance(part, RetryPromptPart):
                seen.append((_anonymous(part.model_response()), False))
    return seen


def _anonymous(text: str) -> str:
    return re.sub(r"err_[0-9a-f]{32}", "err_ID", text)


def _raises(error: Exception) -> Callable[[], str]:
    def tool() -> str:
        raise error

    return tool


def _envelope(content: str) -> ToolErrorEnvelope:
    return ToolErrorEnvelope.model_validate_json(content.replace("err_ID", "err_" + "0" * 32))


@pytest.mark.parametrize("config", ["local", "pilot"])
async def test_allowlisted_capacity_refusal_keeps_the_local_envelope(config: Config) -> None:
    local = await _run("local", _raises(EnvironmentCapacityError()))
    result = await _run(config, _raises(EnvironmentCapacityError()))
    ((content, marked),) = _seen(result)
    assert (content, marked) == _seen(local)[0]
    assert marked
    error = _envelope(content).error
    assert (error.code, error.execution, error.recovery) == (CAPACITY_CODE, "not_started", "stop")
    assert result.output == "done"


async def test_a_normal_retry_is_the_same_in_every_configuration() -> None:
    def retry() -> str:
        raise ModelRetry("try again with a shorter query")

    outputs = {config: _seen(await _run(config, retry)) for config in CONFIGS}
    assert outputs["local"] == outputs["pilot"] == outputs["default"]
    assert "try again with a shorter query" in outputs["local"][0][0]


@pytest.mark.parametrize("config", CONFIGS)
async def test_malformed_mcp_arguments_are_rejected_before_the_wrapper(config: Config) -> None:
    remote = _McpSchemaTools({"type": "object", "properties": {"value": {"type": "string"}}})
    agent = Agent[AgentDeps, str](
        _model(ToolCallPart("remote", {"value": 3}, "bad")),
        toolsets=[remote],
        capabilities=_capabilities(config),
    )
    result = await agent.run("go", deps=AgentDeps())
    ((content, marked),) = _seen(result)
    assert marked
    assert _envelope(content).error.code == "invalid_arguments"
    assert remote.executed == []


async def test_provider_detail_never_reaches_the_model() -> None:
    failure = ValueError(f"upstream refused {SECRET}")
    outputs = {config: _seen(await _run(config, _raises(failure))) for config in CONFIGS}
    for seen in outputs.values():
        assert "SECRET" not in seen[0][0]
    assert outputs["default"] == [("`act` raised ValueError", False)]
    error = _envelope(outputs["local"][0][0]).error
    assert error.code == "execution_unknown"


async def test_an_exception_after_dispatch_stays_unknown_only_with_the_local_classifier() -> None:
    local = await _run("local", _raises(RuntimeError("boom")))
    default = await _run("default", _raises(RuntimeError("boom")))
    error = _envelope(_seen(local)[0][0]).error
    assert (error.execution, error.recovery) == ("unknown", "inspect_execution_status")
    assert _seen(default) == [("`act` raised RuntimeError", False)]


def _budget() -> BudgetExceeded:
    return BudgetExceeded(limit_usd=Decimal("1"), spent_usd=Decimal("1.2"), scope=BudgetScope.RUN)


class _LeakyCapacity(EnvironmentCapacityError):
    """A refusal whose string form carries a provider URL, as a wrapped client error can."""

    def __str__(self) -> str:
        return SECRET


@pytest.mark.parametrize("config", ["local", "pilot"])
async def test_capacity_detail_never_reaches_the_model(config: Config) -> None:
    ((content, _),) = _seen(
        await _run(config, _raises(_LeakyCapacity(details={"endpoint": SECRET})))
    )
    assert "SECRET" not in content


@pytest.mark.parametrize("config", ["local", "pilot"])
async def test_a_run_stop_ends_the_run(config: Config) -> None:
    with pytest.raises(BudgetExceeded):
        await _run(config, _raises(_budget()))


async def test_the_default_wrapper_turns_a_run_stop_into_a_tool_result() -> None:
    result = await _run("default", _raises(_budget()))
    assert _seen(result) == [("`act` raised BudgetExceeded", False)]
    assert result.output == "done"


@pytest.mark.security
@pytest.mark.parametrize("config", ["local", "pilot"])
async def test_a_refused_permission_keeps_its_code(config: Config) -> None:
    result = await _run(config, _raises(AuthorizationError()))
    ((content, marked),) = _seen(result)
    assert marked
    assert _envelope(content).error.code == "permission_denied"
    assert "ARG" not in content


@pytest.mark.security
@pytest.mark.parametrize("config", CONFIGS)
async def test_an_approval_refusal_return_passes_unchanged(config: Config) -> None:
    text = refusal("act", "a reviewer rejected it")
    result = await _run(config, lambda: text)
    assert _seen(result) == [(text, False)]


@pytest.mark.parametrize("config", ["local", "pilot"])
async def test_a_failed_call_still_records_its_tool_identity(config: Config) -> None:
    deps = AgentDeps()
    await _run(
        config,
        _raises(EnvironmentCapacityError()),
        extra=[CaptureToolIdentity(registered={})],
        deps=deps,
    )
    assert list(deps.tool_identities) == ["call"]


class _Recorder(AbstractCapability[AgentDeps]):
    """Another capability that watches for a tool's execution error."""

    def __init__(self) -> None:
        self.errors: list[Exception] = []

    async def on_tool_execute_error(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        error: Exception,
    ) -> object:
        self.errors.append(error)
        raise error


async def test_a_reported_exception_skips_other_on_tool_execute_error_hooks() -> None:
    """Revisit the decision in `tool_errors.py` if this fails.

    Once the harness wrapper reports an exception, error hooks on other
    capabilities no longer see it, so the local classification would have to be
    reached through the wrapper's formatter alone.
    """
    watching = _Recorder()
    agent = Agent[AgentDeps, str](
        _model(ToolCallPart("act", {"value": "x"}, "call")),
        capabilities=[watching, ReportToolErrors(exceptions=(EnvironmentCapacityError,))],
    )
    agent.tool_plain(lambda value: _raises(EnvironmentCapacityError())(), name="act")
    await agent.run("go", deps=AgentDeps())
    assert watching.errors == []

    control = _Recorder()
    unreported = Agent[AgentDeps, str](
        _model(ToolCallPart("act", {"value": "x"}, "call")), capabilities=[control]
    )
    unreported.tool_plain(lambda value: _raises(EnvironmentCapacityError())(), name="act")
    with pytest.raises(EnvironmentCapacityError):
        await unreported.run("go", deps=AgentDeps())
    assert len(control.errors) == 1
