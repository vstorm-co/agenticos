"""What the Teams steps share: a team channel the step's bot is in, and Teams' refusals.

A workflow cannot listen to a Teams bot (`WORKFLOW_PLATFORMS`), but it can post
as one and edit what it posted. The channel is named by the id
`GET /channels/teams-conversations` lists - the record AgenticOS keeps of a
channel its bot has been in - so a step never needs Teams' own conversation id,
and the bot must be the one that record belongs to. Only team channels, as for
a trigger's post: a group chat is private to its participants.
"""

import re
from collections.abc import Awaitable, Callable
from uuid import UUID

import httpx

from app.repositories import teams_conversation_repo
from app.services.channels.base import ChannelAdapter, thread_key
from app.services.channels.teams import ConversationRef, TeamsAdapter
from app.services.channels.teams_card import CardTooLarge
from app.services.workflow_execution import context
from app.workflows.contracts.results import NodeResult
from app.workflows.nodes import _channels
from app.workflows.nodes._channels import ChannelBotConfig, failed

# A Bot Connector activity id goes into the request path, so nothing that could leave it.
_MESSAGE_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")

# One activity: `update_reply` edits only the first piece of a longer text.
TEXT_MAX_CHARS = 6_000

type TeamsCall = Callable[[TeamsAdapter, str, str], Awaitable[NodeResult]]
"""The step's own call: the adapter, the bot's token, the conversation's chat id."""


def bad_message_id(field: str, value: str | None) -> NodeResult | None:
    """`CHANNEL_TARGET_INVALID` for an id that is not a Teams message id, else None."""
    if value is None or _MESSAGE_ID.fullmatch(value):
        return None
    return failed(
        "CHANNEL_TARGET_INVALID",
        f"`{field}` is not a Teams message id - bind the message_id a Send step returned",
        platform="teams",
    )


async def in_channel(
    config: ChannelBotConfig,
    conversation_id: UUID,
    thread_id: str | None,
    call: TeamsCall,
) -> NodeResult:
    """Run `call` as the step's Teams bot in `conversation_id`, or say why it cannot.

    `thread_id` is the root message of the channel thread to act in, if any.
    Teams' own refusals are mapped to a code: 403 is a bot no longer in the
    channel, 404 a message (or channel) Teams does not know. Anything else
    is `with_bot`'s retryable `CHANNEL_CALL_FAILED`.
    """

    async def run(adapter: ChannelAdapter, token: str, _base_url: str | None) -> NodeResult:
        async with _channels.get_worker_db_context() as db:
            row = await teams_conversation_repo.get_by_id(db, conversation_id)
        if (
            row is None
            or row.organization_id != context.current().auth.organization_id
            or row.bot_id != config.bot_id
            or row.conversation_type != "channel"
        ):
            return failed(
                "CHANNEL_NOT_IN_CONVERSATION",
                "This bot is not in that Teams channel - pick one from the bot's channels",
                platform="teams",
                conversation_id=conversation_id,
            )
        if not isinstance(adapter, TeamsAdapter):
            raise TypeError("The Teams steps need the Teams adapter")
        ref = ConversationRef(
            conversation_id=row.conversation_id,
            service_url=row.service_url,
            conversation_type=row.conversation_type,
            tenant_id=row.tenant_id,
            name=row.name,
        )
        adapter.know(ref)
        chat_id = thread_key(ref.key, thread_id=thread_id or "", message_id=None)
        try:
            return await call(adapter, token, chat_id)
        except CardTooLarge as exc:
            return failed(exc.code, exc.message, platform="teams", **(exc.details or {}))
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 403:
                return failed(
                    "CHANNEL_NOT_IN_CONVERSATION",
                    "Teams refused: the bot is no longer in that channel",
                    platform="teams",
                    conversation_id=conversation_id,
                )
            if status == 404:
                return failed(
                    "CHANNEL_MESSAGE_NOT_FOUND",
                    "Teams does not know that message in this channel",
                    platform="teams",
                    conversation_id=conversation_id,
                )
            raise

    return await _channels.with_bot(config, "teams", run)
