"""`teams.message.update`: replace the text of a message the step's bot posted.

Edited through `TeamsAdapter.update_reply`, the call that rewrites an answer
while it is being written. Teams lets a bot edit only its own messages.
See `app.workflows.nodes._teams`.
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.services.channels.base import OutgoingMessage
from app.services.channels.teams import TeamsAdapter
from app.services.channels.teams_card import TeamsCardFields
from app.workflows.contracts.results import Completed, NodeResult
from app.workflows.nodes._channels import ChannelBotConfig, failed
from app.workflows.nodes._teams import TEXT_MAX_CHARS, bad_message_id, in_channel
from app.workflows.nodes.teams_message_send._handler import TeamsMessageOutput


class TeamsMessageUpdateInput(TeamsCardFields):
    """The message a Send step returned, and its new text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID = Field(
        title="Teams channel",
        description="The channel's id as GET /channels/teams-conversations lists it",
    )
    message_id: str = Field(
        min_length=1, max_length=128, title="Message", description="The id a Send step returned"
    )
    text: str = Field(min_length=1, max_length=TEXT_MAX_CHARS, title="New text")
    thread_id: str | None = Field(
        default=None,
        max_length=128,
        title="Thread",
        description="The thread_id the Send step returned, for a message posted as a reply",
    )


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    """Replace the message's text as the step's bot."""
    if not isinstance(config, ChannelBotConfig) or not isinstance(
        node_input, TeamsMessageUpdateInput
    ):
        return failed(
            "CHANNEL_NOT_CONFIGURED", "This step needs a bot, a channel, a message and a text"
        )
    thread_id = node_input.thread_id or None
    if refused := bad_message_id("message_id", node_input.message_id) or bad_message_id(
        "thread_id", thread_id
    ):
        return refused

    async def update(adapter: TeamsAdapter, token: str, chat_id: str) -> NodeResult:
        if node_input.card_title:
            await adapter.replace_card(
                token, chat_id, node_input.message_id, node_input.text, node_input
            )
        else:
            await adapter.update_reply(
                token,
                OutgoingMessage(platform_chat_id=chat_id, text=node_input.text),
                node_input.message_id,
            )
        return Completed[TeamsMessageOutput](
            output=TeamsMessageOutput(
                conversation_id=node_input.conversation_id,
                message_id=node_input.message_id,
                thread_id=thread_id,
            )
        )

    return await in_channel(config, node_input.conversation_id, thread_id, update)
