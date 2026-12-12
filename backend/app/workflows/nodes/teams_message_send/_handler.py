"""`teams.message.send`: post a message to a Teams channel and hand on its id.

Posted as the step's Teams bot through the adapter its answers already go
through (`TeamsAdapter.begin_reply`), as Markdown. The id Teams gives the new
message is the step's output, so a later `teams.message.update` can edit it.
See `app.workflows.nodes._teams`.
"""

from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.services.channels.base import OutgoingMessage
from app.services.channels.teams import TeamsAdapter
from app.workflows.contracts.results import Completed, NodeResult
from app.workflows.nodes._channels import ChannelBotConfig, failed
from app.workflows.nodes._teams import TEXT_MAX_CHARS, bad_message_id, in_channel


class TeamsMessageSendInput(BaseModel):
    """Which channel, what it says, and the thread to answer in if any."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID = Field(
        title="Teams channel",
        description="The channel's id as GET /channels/teams-conversations lists it",
    )
    text: str = Field(min_length=1, max_length=TEXT_MAX_CHARS, title="Message")
    reply_to: str | None = Field(
        default=None,
        max_length=128,
        title="Reply to",
        description="A thread's first message id, to answer in its thread; empty posts a new one",
    )


class TeamsMessageOutput(BaseModel):
    """The message, as `teams.message.update` takes it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID
    message_id: str
    thread_id: str | None = None


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    """Post the message as the step's bot and return its id."""
    if not isinstance(config, ChannelBotConfig) or not isinstance(
        node_input, TeamsMessageSendInput
    ):
        return failed("CHANNEL_NOT_CONFIGURED", "This step needs a bot, a channel and a text")
    reply_to = node_input.reply_to or None
    if refused := bad_message_id("reply_to", reply_to):
        return refused

    async def send(adapter: TeamsAdapter, token: str, chat_id: str) -> NodeResult:
        # A send is not safe to repeat, so a failure after the message may have been
        # posted says so rather than read as one to retry (#3959 review).
        try:
            message_id = await adapter.begin_reply(
                token, OutgoingMessage(platform_chat_id=chat_id, text=node_input.text)
            )
        except httpx.ReadTimeout, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError:
            return failed(
                "CHANNEL_SEND_UNCERTAIN",
                "Teams did not answer after the message was sent, so it may have been "
                "posted. Check the channel before running this step again",
                platform="teams",
            )
        if message_id is None:
            return failed(
                "CHANNEL_SENT_WITHOUT_ID",
                "Teams posted the message but returned no id for it, so later steps "
                "cannot address it. Running this step again posts it twice",
                platform="teams",
            )
        return Completed[TeamsMessageOutput](
            output=TeamsMessageOutput(
                conversation_id=node_input.conversation_id,
                message_id=message_id,
                thread_id=reply_to,
            )
        )

    return await in_channel(config, node_input.conversation_id, reply_to, send)
