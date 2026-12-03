"""Run limits - answer at the step limit, report what is left, cap a tool's calls."""

from collections.abc import Iterable
from typing import Any

from pydantic_ai.capabilities import AbstractCapability, CombinedCapability
from pydantic_ai.messages import ModelRequest
from pydantic_ai.tools import RunContext
from pydantic_ai_harness import ReportRemainingBudget, WrapUpAtLimits
from pydantic_ai_harness.wrap_up_at_limits import WrapUpPart

from app.agents.capabilities._registry import (
    CapabilityBinding,
    CapabilityBuildContext,
    get,
    register,
)
from app.agents.capabilities.run_limits._capability import (
    RunLimitsConfig,
    RunToolBudgets,
    carried_budgets,
)
from app.agents.deps import AgentDeps
from app.agents.run_counts import RUN_COUNTS_RESOURCE, LiveRunCounts

__all__ = [
    "RUN_LIMITS_CAPABILITY_ID",
    "TOOL_NAMES_RESOURCE",
    "RunLimitsConfig",
    "RunToolBudgets",
    "run_is_wrapping_up",
    "tool_names_by_id",
]

RUN_LIMITS_CAPABILITY_ID = "run_limits"
TOOL_NAMES_RESOURCE = "run_limits_tool_names"
"""The model-visible names of each stable tool id, as the run's bindings present them."""


def tool_names_by_id(bindings: Iterable[CapabilityBinding]) -> dict[str, frozenset[str]]:
    """Each tool id an agent's enabled capabilities offer, with the names the model sees.

    A binding's rename changes the name and never the id, so a budget keyed by
    id still finds its tool.
    """
    names: dict[str, set[str]] = {}
    for binding in bindings:
        if not binding.enabled:
            continue
        for tool in get(binding.capability_id).effective_tools(binding.tool_overrides):  # type: ignore[arg-type]
            names.setdefault(tool.id, set()).add(tool.name)
    return {tool_id: frozenset(found) for tool_id, found in names.items()}


def run_is_wrapping_up(ctx: RunContext[AgentDeps]) -> bool:
    """Whether this run is on its last request: told to wrap up, or with none left.

    For a check that would ask the model to do more - a retry, a review - and
    must step aside when the run has no more to give.
    """
    limits = ctx.usage_limits
    if (
        limits is not None
        and limits.request_limit is not None
        and ctx.usage.requests >= limits.request_limit
    ):
        return True
    return any(
        isinstance(part, WrapUpPart)
        for message in ctx.messages
        if isinstance(message, ModelRequest) and message.run_id == ctx.run_id
        for part in message.parts
    )


@register(
    id=RUN_LIMITS_CAPABILITY_ID,
    read_only=True,
    name="Run limits",
    category="utility",
    description=(
        "Answer with what the agent has when it reaches its step limit instead of "
        "failing, tell it how many steps are left, and cap how often it may call a tool."
    ),
    tools=(),
    config_schema=RunLimitsConfig,
    tunable=True,
)
def _build(ctx: CapabilityBuildContext) -> AbstractCapability[Any]:
    config = ctx.config if isinstance(ctx.config, RunLimitsConfig) else RunLimitsConfig()
    names: dict[str, frozenset[str]] = ctx.resources.get(TOOL_NAMES_RESOURCE, {})
    per_tool = {
        name: limit for tool_id, limit in config.per_tool.items() for name in names.get(tool_id, ())
    }
    parts: list[AbstractCapability[Any]] = [WrapUpAtLimits()]
    if config.report_remaining:
        parts.append(ReportRemainingBudget())
    if per_tool or config.total_tool_calls is not None:
        live = ctx.resources.get(RUN_COUNTS_RESOURCE)
        parts.append(
            RunToolBudgets(
                per_tool=per_tool,
                total=config.total_tool_calls,
                resume_from=carried_budgets,
                live=live if isinstance(live, LiveRunCounts) else None,
            )
        )
    return CombinedCapability(parts)
