"""`teams.message.update` - registration and nothing else.

See `_handler.py` and `README.md`.
"""

from app.workflows._registry import register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.nodes._channels import ChannelBotConfig, check_bot_on, for_platform
from app.workflows.nodes.teams_message_send._handler import TeamsMessageOutput
from app.workflows.nodes.teams_message_update._handler import TeamsMessageUpdateInput, handle

register(
    NodeDefinition(
        id="teams.message.update",
        version=1,
        name="Update a message",
        category="teams",
        description="Replace a Teams bot message with text or an Adaptive Card using its ID.",
        kind="action",
        config_schema=for_platform(ChannelBotConfig, "teams"),
        input_schema=TeamsMessageUpdateInput,
        output_schema=TeamsMessageOutput,
        ports=(
            Port(id="in", label="In", kind="input", schema=None),
            Port(id="out", label="Out", kind="output", schema=TeamsMessageOutput),
        ),
        effect_kind="write",
        # Setting the same text twice leaves the same message.
        retry_guarantee="idempotent",
        handler=handle,
        resource_check=check_bot_on("teams"),
    )
)
