"""`agent.run` - registration and nothing else. See `_handler.py` and `README.md`."""

from app.workflows._registry import register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.nodes.agent_run._handler import (
    AgentRunConfig,
    AgentRunInput,
    AgentRunOutput,
    AgentVersionPin,
    check_config,
    check_resources,
    handle,
)

__all__ = ["AgentRunConfig", "AgentRunInput", "AgentRunOutput", "AgentVersionPin"]

register(
    NodeDefinition(
        id="agent.run",
        version=1,
        name="Run an agent",
        category="agent",
        description=(
            "Run a published agent from the catalog - at a pinned version, or at whichever "
            "version is live when the step runs - and use its answer."
        ),
        kind="action",
        config_schema=AgentRunConfig,
        input_schema=AgentRunInput,
        output_schema=AgentRunOutput,
        ports=(
            Port(id="in", label="In", kind="input", schema=None),
            Port(id="out", label="Out", kind="output", schema=AgentRunOutput),
        ),
        effect_kind="write",
        retry_guarantee="none",
        handler=handle,
        spends_budget=True,
        resource_check=check_resources,
        config_check=check_config,
    )
)
