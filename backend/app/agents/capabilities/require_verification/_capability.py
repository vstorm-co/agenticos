"""Send an agent that edited code in its sandbox back to test it.

`RequireVerification` comes from the harness and knows two things about a tool: its
kind, for a file edit, and a `code_arg_language` of `shell` in its metadata, for a
command. Our sandbox's tools declare neither, and report a failed command in text
the harness reads as a pass. Three parts close that, assembled from one binding:

- `SandboxToolKinds` stamps the kinds and the shell metadata by the tool's stable
  id, so a renamed tool is still found. It sits outside `RunRequireVerification`:
  `prepare_tools` runs from the outermost capability inward, and the harness notes
  which tools take a command in its own, to read edits from the history of a run
  continued after an approval.
- `ExitCodeTrailer` ends a failed command's result with `[exit code: N]`, the one
  line the harness reads a failure from. It sits inside, so the harness reads the
  result with the trailer on and before `ToolOutputLimits` cuts it.
- `RunRequireVerification` records what the run ended as, steps aside at the last
  request, and carries its attempts across an approval.

All three are ordered with `get_ordering`, never by their place in a list.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import CallToolsNode
from pydantic_ai.capabilities import AbstractCapability, AgentNode, CapabilityOrdering, NodeResult
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition
from pydantic_ai_harness import RequireVerification
from pydantic_ai_harness._shell_command import shell_command_arg
from pydantic_ai_harness.file_system._tool_kinds import EDIT_FILE_KIND, WRITE_FILE_KIND
from pydantic_ai_harness.require_verification._capability import _Ledger
from pydantic_graph import End

from app.agents.capabilities.run_limits import stand_down_reason
from app.agents.deps import AgentDeps
from app.agents.run_counts import VERIFICATION_COUNTER, LiveRunCounts
from app.db.models.agent_run import PartialReason

SHELL_TOOL_ID = "execute"
EDIT_TOOL_KINDS: Mapping[str, str] = {
    "write_file": WRITE_FILE_KIND.id,
    "edit_file": EDIT_FILE_KIND.id,
    "hashline_edit": EDIT_FILE_KIND.id,
}
"""The sandbox's editing tools, by stable id, and the kind each one is."""

_SHELL_METADATA = {"code_arg_language": "shell", "code_arg_name": "command"}
_FAILED = re.compile(r"\ACommand failed \(exit code (-?\d+)\):")
_TRAILER = "[exit code:"


class RequireVerificationConfig(BaseModel):
    """How hard an agent that edited code is held to testing it."""

    model_config = ConfigDict(extra="forbid")

    max_attempts: int = Field(
        title="Times to send it back",
        default=2,
        ge=1,
        le=5,
        description="How many times one run is sent back to test its edits before it may end",
    )


def with_exit_code_trailer(result: str) -> str:
    """A failed command's result with its exit code on a last line of its own.

    The harness reads only the last line. The sandbox reports a failure on the
    first (`Command failed (exit code N):`), and a timeout, a workspace error or
    output cut short leave nothing on the last line, so each would read as a pass.
    The sandbox reports a non-zero exit, a timeout, output cut short and its own
    workspace errors under that same first line. Only an exception the tool did
    not expect arrives as a bare `Error: <message>`, which has no code (`unknown`).
    A command's own output ends with the newline it printed and the tool's
    message does not, so a command that exited 0 and printed `Error: ...` is a
    pass and is left as it is.
    """
    if (failed := _FAILED.match(result)) is not None:
        code = failed.group(1)
    elif result.startswith("Error:") and not result.endswith("\n"):
        code = "unknown"
    else:
        return result
    text = result.rstrip()
    if text.splitlines()[-1].startswith(_TRAILER):
        return result
    return f"{text}\n{_TRAILER} {code}]"


class _Results:
    """A run's verification results, as the park reads them."""

    def __init__(self, ledger: _Ledger) -> None:
        self._ledger = ledger

    def snapshot(self) -> dict[str, bool]:
        return dict(self._ledger.results)


@dataclass(kw_only=True)
class RunRequireVerification(RequireVerification[AgentDeps]):
    """`RequireVerification` that records how a run ended and goes on across an approval."""

    live: LiveRunCounts | None = None
    """Where the run's partial reasons and attempts are kept, by run id."""
    _held: _Ledger | None = field(default=None, init=False, repr=False, compare=False)
    """This run's ledger, which the harness keeps on the run: a park reads it from
    here, where no run context reaches."""

    async def for_run(self, ctx: RunContext[AgentDeps]) -> RunRequireVerification:
        """Attempts of its own for each run, from the park a run continues."""
        fresh = replace(self)
        ledger = fresh._held = fresh._ledger(ctx)
        carried = ctx.deps.carried_counts
        if carried is not None:
            ledger.attempts = carried.verification_attempts
            ledger.results = dict(carried.verification_results)
        if self.live is not None:
            self.live.add_counter(ctx.run_id, VERIFICATION_COUNTER, fresh)
            self.live.add_results(ctx.run_id, _Results(ledger))
        return fresh

    def snapshot(self) -> int:
        """What a continuation needs: the times the run was sent back."""
        return 0 if self._held is None else self._held.attempts

    async def after_node_run(
        self,
        ctx: RunContext[AgentDeps],
        *,
        node: AgentNode[AgentDeps],
        result: NodeResult[AgentDeps],
    ) -> NodeResult[AgentDeps]:
        """Send an untested run back, or - with no request left - say it ended untested.

        At the last request a redirect would ask for one more and fail the run,
        so the attempts are treated as spent for this call: the harness then
        reports the run unverified instead. Whether it ended untested is read
        from that report, and taken back if something later verifies the run.
        """
        ledger = self._ledger(ctx)
        attempts = ledger.attempts
        cause = stand_down_reason(ctx)
        stand_down = cause is not None
        if stand_down:
            ledger.attempts = self.max_attempts
        try:
            result = await super().after_node_run(ctx, node=node, result=result)
        finally:
            if stand_down:
                ledger.attempts = attempts
        if self.live is not None and isinstance(node, CallToolsNode) and isinstance(result, End):
            passed = bool(ledger.results) and all(ledger.results.values())
            if ledger.reported and not passed:
                self.live.record_partial(ctx.run_id, cause or PartialReason.UNVERIFIED)
            else:
                self.live.clear_partial(ctx.run_id, PartialReason.UNVERIFIED)
        return result


@dataclass(kw_only=True)
class SandboxToolKinds(AbstractCapability[AgentDeps]):
    """Tells the harness which of the sandbox's tools edit a file and which run a command."""

    edit_kinds: Mapping[str, str]
    """Each editing tool's name, as the model sees it, and its kind."""
    shell_names: frozenset[str]
    """The names of the tool that runs a command."""

    def get_ordering(self) -> CapabilityOrdering:
        return CapabilityOrdering(wraps=[RunRequireVerification])

    async def prepare_tools(
        self, ctx: RunContext[AgentDeps], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        stamped: list[ToolDefinition] = []
        for tool_def in tool_defs:
            if tool_def.name in self.edit_kinds:
                tool_def = replace(tool_def, tool_kind=self.edit_kinds[tool_def.name])
            elif tool_def.name in self.shell_names:
                tool_def = replace(
                    tool_def, metadata={**(tool_def.metadata or {}), **_SHELL_METADATA}
                )
            stamped.append(tool_def)
        return stamped


@dataclass(kw_only=True)
class ExitCodeTrailer(AbstractCapability[AgentDeps]):
    """Ends a failed command's result with its exit code, where the harness reads it."""

    def get_ordering(self) -> CapabilityOrdering:
        return CapabilityOrdering(wrapped_by=[RunRequireVerification])

    async def after_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        result: Any,
    ) -> Any:
        if shell_command_arg(tool_def) is None or not isinstance(result, str):
            return result
        return with_exit_code_trailer(result)
