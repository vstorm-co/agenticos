"""History shelf - set earlier tool calls aside, readable back by id."""

from pydantic import BaseModel, Field

from app.agents.capabilities._registry import (
    CapabilityBuildContext,
    CapabilityToolInfo,
    register,
)
from app.agents.capabilities.history_shelf._capability import (
    FILTERED_REASON,
    RECOVERIES_PER_RUN,
    SHELF_HANDLER,
    THRESHOLD_REASON,
    HistoryShelf,
    RecoveryBudget,
    RequestFilteredError,
    pointer,
    refused_pointer,
)
from app.agents.capabilities.history_shelf._toolset import (
    PAGE_CHARS,
    RECALL_TOOL_NAME,
    REFUSED_ANSWER,
    HistoryShelfToolset,
    ShelvedCall,
)

__all__ = [
    "FILTERED_REASON",
    "HISTORY_SHELF_CAPABILITY_ID",
    "PAGE_CHARS",
    "RECALL_TOOL_NAME",
    "RECOVERIES_PER_RUN",
    "REFUSED_ANSWER",
    "SHELF_HANDLER",
    "THRESHOLD_REASON",
    "HistoryShelf",
    "HistoryShelfConfig",
    "HistoryShelfToolset",
    "RecoveryBudget",
    "RequestFilteredError",
    "ShelvedCall",
    "pointer",
    "refused_pointer",
]

HISTORY_SHELF_CAPABILITY_ID = "history_shelf"


class HistoryShelfConfig(BaseModel):
    """When earlier tool calls are set aside."""

    recover_filtered_requests: bool = Field(
        title="Recover from network filters",
        default=True,
        description=(
            "When a filter in front of the model provider (a web application firewall "
            "such as Cloudflare) refuses a request, send it again with earlier tool "
            "calls set aside instead of failing the turn."
        ),
    )
    trigger_tokens: int | None = Field(
        title="Set aside earlier tool calls past",
        default=None,
        ge=1_000,
        description=(
            "Tokens of history past which tool calls older than the kept turns are set "
            "aside before a request is sent. Empty sets them aside only when a filter "
            "refuses a request."
        ),
    )
    keep_turns: int = Field(
        title="Recent turns kept whole",
        default=1,
        ge=0,
        le=20,
        description=(
            "Completed turns whose tool calls stay whole when the history passes the "
            "threshold. The turn being answered is always kept."
        ),
        json_schema_extra={"x-advanced": True},
    )


@register(
    id=HISTORY_SHELF_CAPABILITY_ID,
    read_only=True,
    name="History shelf",
    category="utility",
    description=(
        "Set earlier tool calls aside - their arguments and results replaced by a "
        "note the agent can read them back from - when a network filter in front of "
        "the model refuses the conversation, or when its history grows past a size. "
        "The conversation carries on instead of failing."
    ),
    tools=(
        CapabilityToolInfo(
            id=RECALL_TOOL_NAME,
            description="Read the arguments and result of an earlier tool call that was set aside.",
        ),
    ),
    config_schema=HistoryShelfConfig,
    tunable=True,
)
def _build(ctx: CapabilityBuildContext) -> HistoryShelf:
    """Build the shelf from a binding's config. Never `None`: binding it is the decision."""
    config = ctx.config if isinstance(ctx.config, HistoryShelfConfig) else HistoryShelfConfig()
    return HistoryShelf(
        recover_filtered_requests=config.recover_filtered_requests,
        trigger_tokens=config.trigger_tokens,
        keep_turns=config.keep_turns,
    )
