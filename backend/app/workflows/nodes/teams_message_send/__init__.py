"""`teams.message.send` - registration and nothing else.

See `_handler.py` and `README.md`.
"""

from app.workflows._registry import register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.nodes._channels import ChannelBotConfig, check_bot_on, for_platform
from app.workflows.nodes.teams_message_send._handler import (
    TeamsMessageOutput,
    TeamsMessageSendInput,
    handle,
)

register(
    NodeDefinition(
        id="teams.message.send",
        version=1,
        name="Send a message",
        category="teams",
        description="Post a message to a Teams channel, or a thread in it, as one of your bots, "
        "and get its id back.",
        kind="action",
        config_schema=for_platform(ChannelBotConfig, "teams"),
        input_schema=TeamsMessageSendInput,
        output_schema=TeamsMessageOutput,
        ports=(
            Port(id="in", label="In", kind="input", schema=None),
            Port(id="out", label="Out", kind="output", schema=TeamsMessageOutput),
        ),
        effect_kind="write",
        retry_guarantee="none",
        handler=handle,
        resource_check=check_bot_on("teams"),
    )
)
