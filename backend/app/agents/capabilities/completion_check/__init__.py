"""Completion check - judge a back-office answer against the author's criteria."""

from typing import Any

from pydantic_ai.capabilities import AbstractCapability, CombinedCapability

from app.agents.capabilities._registry import CapabilityBuildContext, register
from app.agents.capabilities.completion_check._capability import (
    COMPLETION_CHECKED_SURFACES,
    CompletionCheckConfig,
    completion_check_parts,
    judge_model_settings,
)

__all__ = [
    "COMPLETION_CHECKED_SURFACES",
    "COMPLETION_CHECK_CAPABILITY_ID",
    "CompletionCheckConfig",
    "completion_check_parts",
    "judge_model_settings",
]

COMPLETION_CHECK_CAPABILITY_ID = "completion_check"


@register(
    id=COMPLETION_CHECK_CAPABILITY_ID,
    read_only=True,
    name="Completion check",
    category="utility",
    description=(
        "Check an unattended run's answer against the author's criteria before the run "
        "may end, and send the agent back with what is missing."
    ),
    tools=(),
    config_schema=CompletionCheckConfig,
)
def _build(ctx: CapabilityBuildContext) -> AbstractCapability[Any]:
    """Contributes nothing to the built agent.

    The checks are added by the runner, per run, from the surface the run came from
    and with the judge model it resolved: a streamed chat is never held up by a
    judge, and a delegate built from the same spec is not checked.
    """
    return CombinedCapability([])
