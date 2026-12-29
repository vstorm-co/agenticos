"""`@`-mentions of teammates in a chat (#3746).

Naming a member in a message is a note for that person, never for the agent: the
model is told nothing about it and the agent that answers is the one it would have
been. The member is notified - a notice that opens the chat at that message - when
they can open the chat.

Who cannot open it yet is the author's to settle before sending: the console asks
whether to share the chat, and the answer travels with the mention as its `share`.
Only the chat's owner can share, and not a project's chat, which is read through
its project; a person the author could not give access to is named in the message
and not told.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, NotFoundError
from app.db.models.user import User
from app.repositories import content_report as content_report_repo
from app.repositories import conversation_repo, room_repo
from app.repositories import member as member_repo
from app.schemas.mention import Mentionable, MentionAccess, MentionRef, MentionRequest
from app.services.conversation import ConversationService
from app.services.conversation_share import ConversationShareService
from app.services.notifications import NotificationService

EXCERPT_LENGTH = 200
"""How much of the message the notice quotes."""


@dataclass(frozen=True)
class MentionDelivery:
    """What telling the mentioned people came to."""

    told: list[UUID]
    unreached: dict[UUID, str]
    """The names of people who were named and cannot open the chat, so were not told."""

    def frame(self, conversation_id: UUID) -> dict[str, object]:
        """What the author's `mentions_unreached` frame says. The ids let a room's owner add them."""
        return {
            "conversation_id": str(conversation_id),
            "names": list(self.unreached.values()),
            "people": [
                {"id": str(user_id), "name": name} for user_id, name in self.unreached.items()
            ],
        }


def member_ids(refs: Sequence[MentionRef]) -> list[UUID]:
    """The user ids a frame names as people, once each and in order; malformed ids dropped."""
    ids: list[UUID] = []
    for ref in refs:
        if ref.kind != "member":
            continue
        try:
            user_id = UUID(ref.id)
        except ValueError:
            continue
        if user_id not in ids:
            ids.append(user_id)
    return ids


class ConversationMentionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def people(self, organization_id: UUID, refs: Sequence[MentionRef]) -> list[Mentionable]:
        """The members a turn names, as its transcript shows them.

        An id that is not a member of the organization is dropped rather than
        trusted, as an agent mention the person could not have picked is.
        """
        ids = member_ids(refs)
        names = await member_repo.get_names_for_users(
            self.db, organization_id=organization_id, user_ids=ids
        )
        return [
            Mentionable(kind="member", id=str(user_id), name=names[user_id])
            for user_id in ids
            if user_id in names
        ]

    async def access(
        self,
        *,
        user_id: UUID,
        organization_id: UUID,
        conversation_id: UUID | None,
        project_id: UUID | None,
        people: Sequence[UUID],
    ) -> list[MentionAccess]:
        """Whether each person can open the chat, and whether the caller can share it.

        `conversation_id` is an existing chat, which the caller has to be able to
        open. Without one the question is about the chat the next message starts:
        in `project_id` its readers are the project's, and outside a project the
        chat is the caller's alone until they share it.

        Raises:
            NotFoundError: If the caller cannot see the conversation or project.
        """
        names = await member_repo.get_names_for_users(
            self.db,
            organization_id=organization_id,
            user_ids=[person for person in people if person != user_id],
        )
        members = list(names)
        conversations = ConversationService(self.db)
        if conversation_id is not None:
            conversation = await conversations.get_conversation(
                conversation_id,
                organization_id=organization_id,
                user_id=user_id,
                include_favourite=False,
            )
            readers = await conversations.readers_among(conversation, members)
            can_share = conversation.user_id == user_id and conversation.project_id is None
        elif project_id is not None:
            readers = await conversations.project_readers_among(
                organization_id=organization_id,
                project_id=project_id,
                caller_id=user_id,
                user_ids=members,
            )
            can_share = False
        else:
            readers, can_share = set(), True
        return [
            MentionAccess(
                user_id=member,
                can_open=member in readers,
                can_share=can_share and member not in readers,
            )
            for member in members
        ]

    async def deliver(
        self,
        *,
        author: User,
        organization_id: UUID,
        conversation_id: UUID,
        message_id: UUID,
        text: str,
        refs: Sequence[MentionRequest],
        mfa_verified: bool = False,
    ) -> MentionDelivery:
        """Share the chat where the author said to, then tell each person who can open it.

        A share the author asked for and may not make - the chat is in a project,
        or somebody else's - leaves that person untold and named in `unreached`,
        which the author is shown, rather than failing a turn already written.
        """
        ids = [user_id for user_id in member_ids(refs) if user_id != author.id]
        names = await member_repo.get_names_for_users(
            self.db, organization_id=organization_id, user_ids=ids
        )
        if not names:
            return MentionDelivery(told=[], unreached={})
        conversations = ConversationService(self.db)
        try:
            conversation = await conversations.get_conversation(
                conversation_id,
                organization_id=organization_id,
                user_id=author.id,
                include_favourite=False,
            )
        except NotFoundError:
            return MentionDelivery(told=[], unreached={})
        if conversation.kind == "room":
            # Taken back before this could tell anybody: the notice would quote it.
            await room_repo.lock(self.db, conversation_id, organization_id=organization_id)
            message = await conversation_repo.get_message_by_id(self.db, message_id)
            if message is None or message.room_removed:
                return MentionDelivery(told=[], unreached={})
        readers = await conversations.readers_among(conversation, list(names))
        asked = {
            user_id: ref.share
            for ref in refs
            if ref.share is not None
            for user_id in member_ids([ref])
        }
        shares = ConversationShareService(self.db)
        for user_id in names:
            permission = asked.get(user_id)
            if user_id in readers or permission is None:
                continue
            try:
                await shares.share_conversation(
                    conversation_id,
                    author.id,
                    shared_with=user_id,
                    permission=permission,
                    mfa_verified=mfa_verified,
                    announce=False,
                )
            except AppException:
                # Refused for a reason the author is shown as this person not
                # being told: not theirs to share, a project's chat, a limit.
                continue
            readers.add(user_id)
        notifications = NotificationService(self.db)
        told = [user_id for user_id in names if user_id in readers]
        author_name = author.full_name or author.email
        # Somebody who blocked the author hears nothing from them. The author is not
        # shown that: a block is its owner's to know.
        deaf = await content_report_repo.blockers_among(
            self.db, organization_id=organization_id, blocked_user_id=author.id, user_ids=told
        )
        for user_id in told:
            if user_id in deaf:
                continue
            await notifications.mentioned(
                recipient=user_id,
                organization_id=organization_id,
                conversation_id=conversation_id,
                message_id=message_id,
                title=conversation.title,
                author=author_name,
                excerpt=text[:EXCERPT_LENGTH],
                actor_user_id=author.id,
            )
        return MentionDelivery(
            told=told,
            unreached={user_id: name for user_id, name in names.items() if user_id not in readers},
        )
