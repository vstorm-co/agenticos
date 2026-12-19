"""Require verification - an agent that edited code in its sandbox must test it."""

from typing import Any

from pydantic_ai.capabilities import AbstractCapability, CombinedCapability

from app.agents.capabilities._registry import CapabilityBuildContext, register
from app.agents.capabilities.require_verification._capability import (
    EDIT_TOOL_KINDS,
    SHELL_TOOL_ID,
    ExitCodeTrailer,
    RequireVerificationConfig,
    RunRequireVerification,
    SandboxToolKinds,
    with_exit_code_trailer,
)
from app.agents.capabilities.run_limits import TOOL_NAMES_RESOURCE
from app.agents.run_counts import RUN_COUNTS_RESOURCE, LiveRunCounts

__all__ = [
    "REQUIRE_VERIFICATION_CAPABILITY_ID",
    "RequireVerificationConfig",
    "with_exit_code_trailer",
]

REQUIRE_VERIFICATION_CAPABILITY_ID = "require_verification"


@register(
    id=REQUIRE_VERIFICATION_CAPABILITY_ID,
    read_only=True,
    name="Require verification",
    category="utility",
    description=(
        "Send an agent that edited code in its sandbox back to run the tests "
        "before it may end, and say so when it ended without a passing run."
    ),
    tools=(),
    config_schema=RequireVerificationConfig,
)
def _build(ctx: CapabilityBuildContext) -> AbstractCapability[Any]:
    config = (
        ctx.config
        if isinstance(ctx.config, RequireVerificationConfig)
        else RequireVerificationConfig()
    )
    names: dict[str, frozenset[str]] = ctx.resources.get(TOOL_NAMES_RESOURCE, {})
    shell = names.get(SHELL_TOOL_ID, frozenset())
    if not shell:
        # No sandbox on this run: nothing to edit, nothing to test, nothing to record.
        return CombinedCapability([])
    live = ctx.resources.get(RUN_COUNTS_RESOURCE)
    return CombinedCapability(
        [
            SandboxToolKinds(
                edit_kinds={
                    name: kind
                    for tool_id, kind in EDIT_TOOL_KINDS.items()
                    for name in names.get(tool_id, ())
                },
                shell_names=shell,
            ),
            RunRequireVerification(
                max_attempts=config.max_attempts,
                live=live if isinstance(live, LiveRunCounts) else None,
            ),
            ExitCodeTrailer(),
        ]
    )
