"""`<platform>.message.send`: post a message to a channel as one of the organization's bots.

The text is sent as the bot, through the same adapter its replies go through,
to a channel - or a thread in it - the step is bound to. A platform's own
formatting applies: Slack's mrkdwn, Mattermost's Markdown, Telegram's plain
text. See `app.workflows.nodes._channels`.
"""

from pydantic import BaseModel, ConfigDict, Field

from app.services.channels.base import ChannelAdapter, OutgoingMessage, thread_key
from app.services.channels.whatsapp import WhatsAppAdapter
from app.services.channels.whatsapp_graph import WhatsAppWindowClosed
from app.services.workflow_execution import channel_buttons, context
from app.workflows.contracts.results import Completed, NodeResult
from app.workflows.nodes._channels import (
    ChannelBotConfig,
    NodeHandler,
    Platform,
    failed,
    with_bot,
)


class ChannelSendInput(BaseModel):
    """Where the message goes, and what it says."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    channel_id: str = Field(
        min_length=1, max_length=255, title="Channel", description="The platform's channel id"
    )
    text: str = Field(min_length=1, max_length=40_000, title="Message")
    thread_id: str | None = Field(
        default=None,
        max_length=255,
        title="Thread",
        description=(
            "The thread to answer in: a Slack thread's timestamp, a Mattermost root post's id, "
            "a Telegram forum topic"
        ),
    )


class InteractiveSendInput(ChannelSendInput, channel_buttons.ButtonInput):
    """The message and its optional link and reply buttons."""


class ChannelSendOutput(BaseModel):
    """Where the message was sent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    channel_id: str
    thread_id: str | None = None


class InteractiveSendOutput(ChannelSendOutput):
    choice: str | None = Field(default=None, exclude_if=lambda v: v is None)


def handler_on(platform: Platform) -> NodeHandler:
    """The step for one platform: the same call, made only as a bot of that platform."""

    async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
        """Send the message as the step's bot."""
        if not isinstance(config, ChannelBotConfig) or not isinstance(node_input, ChannelSendInput):
            return failed("CHANNEL_NOT_CONFIGURED", "This step needs a bot, a channel and a text")

        thread_id = node_input.thread_id or ""
        if ":" in node_input.channel_id:
            return failed(
                "CHANNEL_TARGET_INVALID",
                "A channel id has no ':' in it - bind the trigger's channel_id",
                platform=platform,
            )
        if ":" in thread_id:
            return failed(
                "CHANNEL_TARGET_INVALID",
                "A thread id has no ':' in it - bind the trigger's thread_id",
                platform=platform,
            )
        if (
            platform == "telegram"
            and thread_id
            and not (thread_id.isascii() and thread_id.isdigit())
        ):
            return failed(
                "CHANNEL_TARGET_INVALID",
                "A Telegram thread is a forum topic's number - bind the trigger's thread_id",
                platform=platform,
            )

        async def send(adapter: ChannelAdapter, token: str, base_url: str | None) -> NodeResult:
            chat = thread_key(node_input.channel_id, thread_id=thread_id, message_id=None)
            buttons = node_input.buttons if isinstance(node_input, InteractiveSendInput) else []
            choice = None
            if buttons and (wake := context.current().button_wake):
                if wake.choice is None:
                    return failed("CHANNEL_CHOICE_TIMEOUT", "No reply arrived within 24 hours")
                choice = wake.choice
            else:
                if platform == "whatsapp":
                    if thread_id:
                        return failed("CHANNEL_TARGET_INVALID", "WhatsApp chats have no threads")
                    if not isinstance(adapter, WhatsAppAdapter) or not await adapter.window_open(
                        token, chat
                    ):
                        return failed(
                            "CHANNEL_WINDOW_CLOSED",
                            "Choose a customer with an open WhatsApp window",
                        )
                if buttons:
                    if platform == "slack" and len(node_input.text) > 3000:
                        return failed(
                            "CHANNEL_TEXT_TOO_LONG",
                            "Use at most 3000 characters with Slack buttons",
                        )
                    if platform == "telegram" and len(node_input.text) > 4096:
                        return failed(
                            "CHANNEL_TEXT_TOO_LONG",
                            "Use at most 4096 characters with Telegram buttons",
                        )
                    prompt = channel_buttons.prompt_for(
                        config.bot_id, platform, chat, node_input.text, buttons
                    )
                    try:
                        await adapter.send_prompt(token, prompt)
                    except WhatsAppWindowClosed:
                        return failed(
                            "CHANNEL_WINDOW_CLOSED", "WhatsApp no longer accepts this reply"
                        )
                    if wait := channel_buttons.wait_for_choice(buttons):
                        return wait
                else:
                    message = OutgoingMessage(
                        platform_chat_id=chat, text=node_input.text, api_base_url=base_url
                    )
                    if isinstance(adapter, WhatsAppAdapter):
                        try:
                            await adapter.send_message(token, message, require_open_window=True)
                        except WhatsAppWindowClosed:
                            return failed(
                                "CHANNEL_WINDOW_CLOSED", "WhatsApp no longer accepts this reply"
                            )
                    else:
                        await adapter.send_message(token, message)
            if platform == "mattermost":
                return Completed[ChannelSendOutput](
                    output=ChannelSendOutput(
                        channel_id=node_input.channel_id, thread_id=node_input.thread_id
                    )
                )
            return Completed[InteractiveSendOutput](
                output=InteractiveSendOutput(
                    channel_id=node_input.channel_id, thread_id=node_input.thread_id, choice=choice
                )
            )

        return await with_bot(config, platform, send)

    return handle
