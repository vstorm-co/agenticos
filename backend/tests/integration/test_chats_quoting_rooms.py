"""A chat that holds a room's text keeps it to the room's members, whatever else is deleted."""

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select

from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation
from app.db.models.conversation_member import ConversationMember
from app.db.models.dataset import DatasetCase
from app.db.models.organization import OrganizationMember
from app.repositories import agent_run_repo, conversation_repo, member_repo
from app.repositories.conversation_search import readable_by
from app.schemas.dataset import DatasetCaseFromMessage, DatasetCreate
from app.services.authz.types import Credential, Execution, Principal
from app.services.conversation import ConversationService
from app.services.conversation_share import ConversationShareService
from app.services.dataset import DatasetService
from tests.integration import case_generation_world as world
from tests.integration.test_datasets import _rated_down_turn
from tests.integration.test_eval_suites import _environment, _owner

pytestmark = [pytest.mark.anyio, pytest.mark.security]
__all__ = ["_environment"]


class _Quoting:
    """A task made from a room's message, in a chat of its own."""

    def __init__(self, db) -> None:
        self.db = db

    async def made(self) -> _Quoting:
        db = self.db
        self.member, self.outsider = await world.user(db), await world.user(db)
        self.org = await world.org(db, self.member)
        self.agent = await world.agent(db, self.org)
        self.rooms = [await self._room("Launch"), await self._room("Prices")]
        self.run, self.chat, self.answer = await world.asked(
            db, self.org, self.agent, self.member, "Quote it: the price is 40", minutes=1
        )
        return self

    async def _room(self, title: str) -> uuid.UUID:
        room = Conversation(
            organization_id=self.org.id, kind="room", title=title, visibility="private"
        )
        self.db.add(room)
        await self.db.flush()
        self.db.add(
            ConversationMember(
                organization_id=self.org.id, conversation_id=room.id, user_id=self.member.id
            )
        )
        await self.db.flush()
        return room.id

    async def quote(self, *rooms: uuid.UUID) -> None:
        await conversation_repo.quote_rooms(self.db, self.chat.id, rooms)

    async def reads(self, chat: uuid.UUID, reader: uuid.UUID | None) -> bool:
        return await conversation_repo.may_review_transcript(
            self.db, chat, organization_id=self.org.id, reader_id=reader
        )


async def test_the_rooms_stay_known_once_the_runs_are_gone(db) -> None:
    quoting = await _Quoting(db).made()
    chat, (launch, prices) = quoting.chat.id, quoting.rooms
    assert await quoting.reads(chat, quoting.outsider.id)
    await quoting.quote(launch)
    await quoting.quote(launch)
    await quoting.quote(launch, prices)
    assert set(await conversation_repo.rooms_quoted_in(db, chat)) == {launch, prices}

    await db.execute(delete(AgentRun).where(AgentRun.id == quoting.run.id))
    assert await quoting.reads(chat, quoting.member.id)
    assert not await quoting.reads(chat, quoting.outsider.id)
    assert not await quoting.reads(chat, None)


async def test_a_fork_of_the_chat_is_kept_to_the_same_rooms(db) -> None:
    quoting = await _Quoting(db).made()
    await quoting.quote(quoting.rooms[0])
    await db.refresh(quoting.chat)
    fork = await conversation_repo.fork_conversation(
        db, source=quoting.chat, through=quoting.answer, copy_bytes=1
    )
    assert not await quoting.reads(fork.id, quoting.outsider.id)
    assert await quoting.reads(fork.id, quoting.member.id)


async def test_a_run_offering_next_steps_there_quotes_the_rooms_too(db) -> None:
    quoting = await _Quoting(db).made()
    await quoting.quote(quoting.rooms[0])
    offering, _, _ = await world.asked(
        db, quoting.org, quoting.agent, quoting.member, "Next?", minutes=2, surface="follow_ups"
    )
    await agent_run_repo.associate_auxiliary_conversation(db, offering, quoting.chat.id)
    assert offering.source_room_ids == [quoting.rooms[0]]


async def test_an_example_taken_from_the_chat_names_its_rooms(db) -> None:
    owner = await _owner(db)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="From a task"))
    run, answer = await _rated_down_turn(db, owner)
    room = uuid.uuid4()
    case = DatasetCaseFromMessage(message_id=answer.id, with_history=True)
    await conversation_repo.quote_rooms(db, run.conversation_id, [room])
    with patch.object(conversation_repo, "may_review_transcript", AsyncMock(return_value=True)):
        await service.add_from_message(owner, dataset.id, case)
    [kept] = await db.scalars(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id))
    assert kept.from_room and kept.generated_room_ids == [room]
    # Whoever reviews every run copies nothing more out of it: they are in no such room.
    with pytest.raises(NotFoundError):
        await service.add_from_message(owner, dataset.id, case)
    assert await service.masked_case_ids(owner, [kept]) == {kept.id}


async def test_nobody_outside_the_room_opens_lists_finds_or_is_given_the_chat(db) -> None:
    quoting = await _Quoting(db).made()
    member, outsider = quoting.member, quoting.outsider
    org, chat, room = quoting.org.id, quoting.chat, quoting.rooms[0]
    if await member_repo.get(db, organization_id=org, user_id=outsider.id) is None:
        db.add(OrganizationMember(organization_id=org, user_id=outsider.id, role="viewer"))
        await db.flush()
    shares, chats = ConversationShareService(db), ConversationService(db)
    await shares.share_conversation(
        chat.id, member.id, shared_with=outsider.id, permission="edit", announce=False
    )
    linked = await shares.share_conversation(chat.id, member.id, generate_link=True)
    token = linked["share"].share_token
    ctx = Principal(
        user_id=outsider.id,
        organization_id=org,
        active_member_role="viewer",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    async def ways_in() -> list[bool]:
        opened = []
        for writes in (False, True):
            try:
                await chats.get_conversation(
                    chat.id, organization_id=org, user_id=outsider.id, for_write=writes
                )
                opened.append(True)
            except NotFoundError:
                opened.append(False)
        listed, count = await shares.list_shared_with_me(outsider.id, organization_id=org)
        found = await db.scalar(
            select(Conversation.id).where(
                Conversation.id == chat.id, readable_by(outsider.id, frozenset())
            )
        )
        visible = await chats.visible_conversation_ids(ctx, {chat.id})
        return [*opened, bool(listed), bool(count), found is not None, bool(visible)]

    assert all(await ways_in())
    assert (await shares.get_by_token(token)).conversation.id == chat.id

    await quoting.quote(room)
    await db.refresh(chat)
    assert not any(await ways_in())
    with pytest.raises(NotFoundError):
        await shares.get_by_token(token)
    with pytest.raises(BadRequestError, match="room"):
        await shares.share_conversation(chat.id, member.id, generate_link=True)
    third = await world.user(db)
    db.add(OrganizationMember(organization_id=org, user_id=third.id, role="viewer"))
    await db.flush()
    with pytest.raises(BadRequestError, match="room"):
        await shares.share_conversation(chat.id, member.id, shared_with=third.id)

    db.add(ConversationMember(organization_id=org, conversation_id=room, user_id=outsider.id))
    await db.flush()
    assert all(await ways_in())


async def test_the_chats_own_reader_loses_it_with_the_room(db) -> None:
    quoting = await _Quoting(db).made()
    room, org, member = quoting.rooms[0], quoting.org.id, quoting.member.id
    await quoting.quote(room)
    await db.refresh(quoting.chat)
    chats = ConversationService(db)

    async def listed() -> bool:
        rows, _ = await chats.list_conversations(member, organization_id=org)
        return quoting.chat.id in {row.id for row in rows}

    await chats.get_conversation(quoting.chat.id, organization_id=org, user_id=member)
    assert await listed()
    await db.execute(
        delete(ConversationMember).where(
            ConversationMember.conversation_id == room, ConversationMember.user_id == member
        )
    )
    with pytest.raises(NotFoundError):
        await chats.get_conversation(quoting.chat.id, organization_id=org, user_id=member)
    assert not await listed()
