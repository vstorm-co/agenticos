"""A tool call shows as its run's current step while it executes."""

import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition

from app.agents.deps import AgentDeps
from app.agents.run_step import RecordRunStep
from app.core import run_progress

pytestmark = pytest.mark.anyio


def _ctx(run_id: uuid.UUID | None) -> RunContext[AgentDeps]:
    return cast(RunContext[AgentDeps], SimpleNamespace(deps=SimpleNamespace(run_id=run_id)))


async def _call(run_id: uuid.UUID | None, seen: list[str | None]) -> Any:
    async def handler(args: dict[str, Any]) -> Any:
        progress = run_progress.progress_of(run_id)
        seen.append(None if progress is None else progress.step)
        return args["q"]

    return await RecordRunStep().wrap_tool_execute(
        _ctx(run_id),
        call=ToolCallPart(tool_name="search_knowledge", args={"q": "pricing"}),
        tool_def=ToolDefinition(name="search_knowledge"),
        args={"q": "pricing"},
        handler=handler,
    )


async def test_a_tracked_run_shows_the_tool_while_it_runs() -> None:
    run_id = uuid.uuid4()
    seen: list[str | None] = []

    with run_progress.tracking(run_id) as progress:
        result = await _call(run_id, seen)
        assert progress.step is None

    assert result == "pricing"
    assert seen == ["search_knowledge"]


async def test_an_untracked_run_just_runs_the_tool() -> None:
    seen: list[str | None] = []

    assert await _call(uuid.uuid4(), seen) == "pricing"
    assert seen == [None]
