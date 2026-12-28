"""Compaction capability - keep a long run inside the model's context window."""

from app.agents.capabilities._registry import CapabilityBuildContext, register
from app.agents.capabilities.compaction._capability import (
    CONTEXT_GAUGE_RESOURCE,
    DEFAULT_SUMMARY_PROMPT,
    MODEL_CONTEXT_WINDOW_RESOURCE,
    CompactionConfig,
    CompactionTrigger,
    ContextGauge,
    MeteredCompaction,
    NotifyingSummarizingCompaction,
    ReportContextSize,
    StrategyName,
    build_gauge,
    build_strategy,
    build_trigger,
)

__all__ = [
    "CONTEXT_GAUGE_RESOURCE",
    "DEFAULT_SUMMARY_PROMPT",
    "MODEL_CONTEXT_WINDOW_RESOURCE",
    "CompactionConfig",
    "CompactionTrigger",
    "ContextGauge",
    "MeteredCompaction",
    "NotifyingSummarizingCompaction",
    "ReportContextSize",
    "StrategyName",
    "build_gauge",
    "build_strategy",
    "build_trigger",
]


@register(
    id="compaction",
    name="Long conversations",
    category="utility",
    description=(
        "Trim a long run's history so it keeps working instead of hitting the model's limit."
    ),
    # No tools by design: this rewrites the history a request carries, so there
    # is nothing here for a person to approve. See `compaction/_capability.py`.
    tools=(),
    config_schema=CompactionConfig,
    tunable=True,
)
def _build(ctx: CapabilityBuildContext) -> MeteredCompaction[object]:
    """Build the configured strategy, wrapped so its spend is billed.

    Always returns something. Binding the capability *is* the decision to
    compact, the way binding `thinking` is the decision to think, so there is no
    configuration that means "on but inert" - and a builder that answered `None`
    would drop out of the registry's drift test, which is what
    `test_no_capability_escapes_the_drift_check` refuses.
    """
    config = ctx.config if isinstance(ctx.config, CompactionConfig) else CompactionConfig()
    recorded = ctx.resources.get(MODEL_CONTEXT_WINDOW_RESOURCE)
    gauge = ctx.resources.get(CONTEXT_GAUGE_RESOURCE)
    reading = gauge if isinstance(gauge, ContextGauge) else None
    window = recorded if isinstance(recorded, int) else None
    return MeteredCompaction(
        trigger=build_trigger(config, recorded_window=window),
        wrapped=build_strategy(
            config,
            recorded_window=window,
            # So a summary that ran can be kept: the surface reads this off the
            # built agent once the run is over and persists the history rather
            # than paying for the same summary again next turn.
            gauge=reading,
        ),
        # So a window its own instructions and schemas fill is not asked for a
        # summary on every request. Absent without a run, and nothing is skipped.
        gauge=reading,
    )
