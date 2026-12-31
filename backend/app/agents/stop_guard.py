"""Refuse a stopped run's tool calls, and note which of them may have acted (`run_stop`)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.capabilities import AbstractCapability, WrapToolExecuteHandler
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition

from app.agents.deps import AgentDeps
from app.agents.isolation import DELEGATION, ToolClass, classify
from app.core.run_stop import current_gate


@dataclass
class StopGuard(AbstractCapability[AgentDeps]):
    """Hold each tool call behind the run's stop gate.

    Attached last, so it sees a call where it really executes: after the approval
    gate let it through, and inside the task a background tool runs in. A script and
    a delegation to an agent of this deployment only contain calls, each of which
    comes through here on its own, so neither counts as acting itself. A delegation
    to another system's agent does: nothing it calls is seen here.
    """

    tools: Mapping[str, ToolClass] = field(default_factory=dict)
    remote_delegates: frozenset[str] = frozenset()

    async def wrap_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        gate = current_gate()
        if gate is None:
            return await handler(args)
        gate.refuse()
        if self._only_reads(call, tool_def):
            return await handler(args)
        with gate.acting():
            return await handler(args)

    def _only_reads(self, call: ToolCallPart, tool_def: ToolDefinition) -> bool:
        # A server's own `readOnlyHint` is enough here, trusted connection or not, as
        # it is for the workflow's MCP step: it only decides how a stop is reported,
        # and a stopped call is never made again either way.
        annotations = (tool_def.metadata or {}).get("annotations") or {}
        if annotations.get("readOnlyHint") is True:
            return True
        tool = classify(tool_def, self.tools)
        if (
            tool.tool_id == DELEGATION
            and call.args_as_dict().get("subagent_type") in self.remote_delegates
        ):
            return False
        return tool.read_only
