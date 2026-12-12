"""Mark the tool a run is executing, for the heartbeat to write (`app.core.run_progress`)."""

from dataclasses import dataclass
from typing import Any

from pydantic_ai.capabilities import AbstractCapability, WrapToolExecuteHandler
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition

from app.agents.deps import AgentDeps
from app.core import run_progress


@dataclass
class RecordRunStep(AbstractCapability[AgentDeps]):
    """Show each executing tool as the run's current step, by its model-facing name.

    A no-op for a run this process is not beating for - an eval case, a run built
    without a heartbeat - since nobody could read the step back. A delegate runs
    on its parent's deps, so its tools show as the parent's step, which is where
    the person who started the work is looking.
    """

    async def wrap_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        progress = run_progress.progress_of(ctx.deps.run_id)
        if progress is None:
            return await handler(args)
        with progress.running(tool_def.name):
            return await handler(args)
