"""Limits on one run: answer at the step limit, report what is left, cap a tool.

Three harness capabilities with one decision each, assembled from one binding.
`WrapUpAtLimits` turns the step or tool-call limit into a last request with tools
off, so the run answers instead of failing. `ReportRemainingBudget` tells the
model, in the newest request only, how many steps are left - steps and tool
calls, never money. `ToolBudgets` refuses a call past a per-tool or total budget
by answering the model, and the run goes on.

`RunToolBudgets` adds what the platform needs of the harness's `ToolBudgets`:

**It sits outside the approval gate.** A call over budget is refused before a
person is asked. A call the gate parks keeps the slot it took, so several parked
calls cannot add up to more than the budget; on resume the approved call is
neither refused nor counted again, because a person already decided it.

**Its counts can be carried.** A resumed run is a fresh run, and a count that
started again from nothing would hand the budget back on every approval.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_ai import ApprovalRequired
from pydantic_ai.capabilities import CapabilityOrdering, WrapToolExecuteHandler
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition
from pydantic_ai_harness import ToolBudgets
from pydantic_ai_harness.tool_budgets._capability import _Spent

from app.agents.capabilities.approval import ApprovalGate
from app.agents.deps import AgentDeps
from app.agents.run_counts import LiveRunCounts, ToolBudgetCounts


class RunLimitsConfig(BaseModel):
    """What one agent's runs are held to, beyond the step limit it already has."""

    model_config = ConfigDict(extra="forbid")

    report_remaining: bool = Field(
        title="Tell the model what is left",
        default=True,
        description=(
            "On every request, tell the model how many steps it has left, so it plans "
            "its work and answers before the limit"
        ),
    )
    total_tool_calls: int | None = Field(
        title="Most tool calls in total",
        default=None,
        ge=1,
        description="The most tool calls one run may make. A call past it is refused. Unset for no limit",
    )
    per_tool: dict[str, int] = Field(
        title="Most calls per tool",
        default_factory=dict,
        description=(
            "The most calls one run may make to a tool, by the tool's id - for a costly "
            "tool or one that acts on the world. A call past it is refused"
        ),
        json_schema_extra={"x-widget": "tool-budgets"},
    )

    @field_validator("per_tool")
    @classmethod
    def _each_budget_is_at_least_one(cls, budgets: dict[str, int]) -> dict[str, int]:
        if bad := sorted(name for name, limit in budgets.items() if limit < 1):
            raise ValueError(f"A budget must be at least 1: {', '.join(bad)}")
        return budgets


@dataclass(kw_only=True)
class RunToolBudgets(ToolBudgets[AgentDeps]):
    """`ToolBudgets` that refuses before the gate asks and can be carried across a resume."""

    resume_from: Callable[[RunContext[AgentDeps]], ToolBudgetCounts | None] | None = None
    """Where a continuing run's earlier counts come from, if it has any."""
    live: LiveRunCounts | None = None
    """Where each run's budgets are kept, by run id, so a park can read their counts."""
    _held: _Spent | None = field(default=None, init=False, repr=False, compare=False)
    """This run's counts, which the harness keeps on the run: a park reads them from
    here, where no run context reaches."""

    def get_ordering(self) -> CapabilityOrdering:
        return CapabilityOrdering(wraps=[ApprovalGate])

    async def for_run(self, ctx: RunContext[AgentDeps]) -> RunToolBudgets:
        """Counts of its own for each run, seeded from the park a run continues."""
        fresh = replace(self)
        spent = fresh._held = fresh._spent(ctx)
        carried = self.resume_from(ctx) if self.resume_from is not None else None
        if carried is not None:
            spent.calls = Counter(carried.calls)
            spent.ran = dict(carried.ran)
        if self.live is not None:
            self.live.add_budgets(ctx.run_id, fresh)
        return fresh

    def snapshot(self) -> ToolBudgetCounts:
        """What a continuation needs to go on counting."""
        spent = self._held if self._held is not None else _Spent()
        return ToolBudgetCounts(calls=dict(spent.calls), ran=dict(spent.ran))

    async def wrap_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        if ctx.tool_call_approved:
            # Counted when it parked and decided by a person since.
            return await handler(args)
        try:
            return await super().wrap_tool_execute(
                ctx, call=call, tool_def=tool_def, args=args, handler=handler
            )
        except ApprovalRequired:
            # The harness hands the slot back; a parked call keeps it.
            self._spent(ctx).calls[call.tool_name] += 1
            raise


def carried_budgets(ctx: RunContext[AgentDeps]) -> ToolBudgetCounts | None:
    """The tool budgets of the parked run this run continues, if there is one."""
    carried = ctx.deps.carried_counts
    return None if carried is None else carried.tool_budgets
