"""`<platform>.message.send` for each platform that has it - registration and nothing else.

See `_handler.py` and `README.md`.
"""

from app.workflows._registry import register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.nodes._channels import ChannelBotConfig, check_bot_on, for_platform
from app.workflows.nodes.channel_send._handler import (
    ChannelSendInput,
    ChannelSendOutput,
    InteractiveSendInput,
    InteractiveSendOutput,
    handler_on,
)

DESCRIPTIONS = {
    "slack": "Post a message to a Slack channel, or a thread in it, as one of your bots.",
    "mattermost": "Post a message to a Mattermost channel, or a thread in it, as one of your bots.",
    "whatsapp": "Send to a customer by WhatsApp business-scoped user ID within the 24-hour window.",
    "telegram": "Send a message to a Telegram chat as one of your bots.",
}

for platform in ("slack", "mattermost", "telegram", "whatsapp"):
    output = ChannelSendOutput if platform == "mattermost" else InteractiveSendOutput
    register(
        NodeDefinition(
            id=f"{platform}.message.send",
            version=1,
            name="Send a message",
            category=platform,
            description=DESCRIPTIONS[platform],
            kind="action",
            config_schema=for_platform(ChannelBotConfig, platform),
            input_schema=ChannelSendInput if platform == "mattermost" else InteractiveSendInput,
            output_schema=output,
            ports=(
                Port(id="in", label="In", kind="input", schema=None),
                Port(id="out", label="Out", kind="output", schema=output),
            ),
            effect_kind="write",
            retry_guarantee="none",
            handler=handler_on(platform),
            resource_check=check_bot_on(platform),
        )
    )
