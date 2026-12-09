"""Posting into a Teams conversation without being asked (#1985).

A trigger's answer goes to a team channel or group chat its bot is in. The
conversation's record says where it lives; the bot's row says how to sign in.
A group chat is posted into only while Teams says the routine's creator is in it
(#3854).
Nothing about this is an answer to an activity, so nothing here has an activity
to read either.
"""

import asyncio
import logging
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.channel_bot import ChannelBot
from app.db.models.teams_conversation import TeamsConversation
from app.repositories import channel_bot_repo, channel_identity_repo, teams_conversation_repo
from app.services.channel_bot import unseal_bot_token
from app.services.channels import membership
from app.services.channels.base import OutgoingMessage
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.teams import ConversationRef, teams_adapter

logger = logging.getLogger(__name__)


async def in_group_chat(
    db: AsyncSession, conversation: TeamsConversation, bot: ChannelBot, user_id: UUID
) -> bool:
    """Whether one of the person's linked Teams accounts is in the group chat now.

    Teams is asked, through `membership.is_still_member`: the bot hears only
    those who mention it, so no record of ours lists a chat's people, and one
    who left must stop seeing it. A Teams that cannot answer reads as "not in".
    """
    accounts = [
        identity.platform_user_id
        for identity in await channel_identity_repo.list_for_user(db, user_id=user_id)
        if identity.platform == "teams" and identity.is_active
    ]
    answers = await asyncio.gather(
        *(membership.is_still_member(bot, conversation.key, account) for account in accounts)
    )
    return any(answers)


async def postable_for(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID | None, agent_id: UUID | None
) -> list[TeamsConversation]:
    """Where a routine this person sets up may post, latest first (#3854).

    The team channels, and the group chats Teams says they are in.
    """
    candidates = await teams_conversation_repo.list_postable(
        db, organization_id=organization_id, user_id=user_id, agent_id=agent_id
    )
    group_chats = [
        row for row in candidates if row.conversation_type == teams_conversation_repo.GROUP_CHAT
    ]
    if user_id is None or not group_chats:
        return candidates
    bots = await channel_bot_repo.get_by_ids(db, {row.bot_id for row in group_chats})
    answers = await asyncio.gather(
        *(in_group_chat(db, row, bots[row.bot_id], user_id) for row in group_chats)
    )
    left_out = {row.id for row, answer in zip(group_chats, answers, strict=True) if not answer}
    return [row for row in candidates if row.id not in left_out]


async def post_to_teams(
    db: AsyncSession, conversation_id: UUID, text: str, *, poster_user_id: UUID | None
) -> bool:
    """Post `text` as a new message in a Teams conversation. True if it was sent.

    A conversation or bot that is gone, a bot that was switched off, a group chat
    Teams does not say `poster_user_id` is in, and a Connector that refuses
    all answer False with a log line: the fire that asked for the post has already
    happened and been recorded, and its run log is the record of what it said.
    """
    row = await teams_conversation_repo.get_by_id(db, conversation_id)
    if row is None:
        return False
    bots = await channel_bot_repo.get_by_ids(db, {row.bot_id})
    bot = bots.get(row.bot_id)
    if bot is None or not bot.is_active:
        return False
    if row.conversation_type == teams_conversation_repo.GROUP_CHAT and (
        poster_user_id is None or not await in_group_chat(db, row, bot, poster_user_id)
    ):
        logger.warning(
            "teams_post_not_a_participant", extra={"teams_conversation_id": str(conversation_id)}
        )
        return False
    adapter = teams_adapter()
    adapter.know(
        ConversationRef(
            conversation_id=row.conversation_id,
            service_url=row.service_url,
            conversation_type=row.conversation_type,
            tenant_id=row.tenant_id,
            name=row.name,
        )
    )
    try:
        await adapter.send_message(
            unseal_bot_token(bot), OutgoingMessage(platform_chat_id=row.key, text=text)
        )
    except httpx.HTTPError, ChannelNotConfigured, ValueError:
        logger.warning(
            "teams_post_failed",
            extra={"teams_conversation_id": str(conversation_id), "bot_id": str(bot.id)},
            exc_info=True,
        )
        return False
    return True
