"""Who hears of a room's message on their phone, and the counts the console's menu shows."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.background_job import BackgroundJob
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.repositories import content_report as content_report_repo
from app.repositories import conversation_repo
from app.repositories import organization as organization_repo
from app.schemas.mention import Mentionable, MentionRequest
from app.schemas.presence import StatusUpdate
from app.schemas.room import RoomMessagePost
from app.services.conversation import ConversationService
from app.services.conversation_mentions import ConversationMentionService
from app.services.presence import PresenceService
from app.services.push import PushService
from app.services.room import RoomService
from app.services.room_push import RoomPushService
from app.services.web_push import PushMessage, PushOutcome
from app.worker.jobs import TellRoom
from app.worker.tasks import room_tasks
from tests.integration.room_world import RoomWorld, room_world

pytestmark = pytest.mark.anyio


class Phones(PushService):
    """Everybody has a phone, and what each of them showed is kept."""

    def __init__(self, db: AsyncSession) -> None:
        super().__init__(db)
        self.rang: dict[Any, PushMessage] = {}

    async def subscribed(self, user_ids: list[Any]) -> set[Any]:
        return set(user_ids)

    async def send(
        self, user_id: Any, message: PushMessage, *, timeout: float | None = None
    ) -> PushOutcome:
        self.rang[user_id] = message
        return PushOutcome(sent=1, gone=0, failed=0)


@pytest.fixture
async def world(db: AsyncSession) -> RoomWorld:
    return await room_world(db)


async def _queued(world: RoomWorld) -> list[TellRoom]:
    jobs = await world.db.scalars(
        select(BackgroundJob)
        .where(BackgroundJob.kind == "tell-room")
        .order_by(BackgroundJob.created_at)
    )
    return [TellRoom.model_validate(job.payload) for job in jobs]


async def _tell(world: RoomWorld, message_id: Any) -> dict[str, PushMessage]:
    """What each phone shows once the message's jobs have run."""
    phones = Phones(world.db)
    await world.db.execute(delete(BackgroundJob))
    await RoomPushService(world.db, push=phones).tell(world.organization.id, message_id)
    for job in await _queued(world):
        assert job.user_id is not None
        message = await world.db.get(Message, message_id)
        world.db.expire(message)
        await RoomPushService(world.db, push=phones).tell_one(
            job.organization_id, job.message_id, job.user_id
        )
    names = {person.id: name for name, person in world.people.items()}
    return {names[user_id]: message for user_id, message in phones.rang.items()}


async def test_a_person_removed_before_their_turn_hears_nothing(world: RoomWorld):
    message = await world.say("ada", "The numbers")
    phones = Phones(world.db)
    push = RoomPushService(world.db, push=phones)
    assert await push.tell(world.organization.id, message) == 1
    await world.db.execute(
        delete(ConversationMember).where(ConversationMember.user_id == world.id("grace"))
    )
    assert not await push.tell_one(world.organization.id, message, world.id("grace"))
    assert phones.rang == {}


@pytest.mark.security
async def test_a_queued_room_push_is_suppressed_when_rooms_are_disabled(world: RoomWorld) -> None:
    message = await world.say("ada", "A queued message")
    phones = Phones(world.db)
    push = RoomPushService(world.db, push=phones)
    assert await push.tell(world.organization.id, message) == 1
    job = next(job for job in await _queued(world) if job.user_id == world.id("grace"))

    await organization_repo.set_rooms_enabled(world.db, world.organization, enabled=False)

    assert not await push.tell_one(job.organization_id, job.message_id, world.id("grace"))
    assert await push.tell(world.organization.id, message) == 0
    assert phones.rang == {}


async def test_a_withdrawn_message_or_one_without_its_author_is_not_pushed(world: RoomWorld):
    message = await world.say("ada", "Oops")
    push = RoomPushService(world.db, push=Phones(world.db))
    with patch("app.services.room_push.user_repo.get_by_id", AsyncMock(return_value=None)):
        assert not await push.tell_one(world.organization.id, message, world.id("grace"))
    await RoomService(world.db).remove_message(
        world.ctx("ada"), world.room.id, message, everyone=True
    )
    assert not await push.tell_one(world.organization.id, message, world.id("grace"))


async def test_a_message_reaches_the_others_in_the_room(world: RoomWorld):
    message = await world.say("ada", "The draft is ready " + "x" * 300)

    rang = await _tell(world, message)

    assert set(rang) == {"grace"}
    shown = rang["grace"]
    assert shown.title == "Launch"
    assert shown.body.startswith("Ada: The draft is ready")
    assert shown.body.endswith("…")
    assert f"id={world.room.id}" in shown.url
    assert not shown.silent


async def test_posting_queues_the_push_with_the_message(world: RoomWorld):
    message = await world.say("ada", "Hello")

    jobs = (
        await world.db.scalars(select(BackgroundJob).where(BackgroundJob.kind == "tell-room"))
    ).all()

    assert [job.payload["message_id"] for job in jobs] == [str(message)]


async def test_a_muted_room_stays_quiet_until_unmuted(world: RoomWorld):
    rooms = RoomService(world.db)
    muted = await rooms.mute(world.ctx("grace"), world.room.id, muted=True)
    assert muted.muted
    message = await world.say("ada", "Hello")
    assert await _tell(world, message) == {}

    assert not (await rooms.mute(world.ctx("grace"), world.room.id, muted=False)).muted
    assert set(await _tell(world, message)) == {"grace"}


async def test_only_a_member_can_mute_a_room(world: RoomWorld):
    await world.db.execute(
        update(Conversation).where(Conversation.id == world.room.id).values(visibility="open")
    )
    with pytest.raises(NotFoundError):
        await RoomService(world.db).mute(world.ctx("eve"), world.room.id, muted=True)


async def test_who_has_read_it_or_blocked_its_author_is_left_alone(world: RoomWorld):
    first = await world.say("ada", "One")
    await conversation_repo.mark_read(
        world.db, user_id=world.id("grace"), conversation_id=world.room.id
    )
    await world.db.execute(
        update(Message)
        .where(Message.id == first)
        .values(created_at=datetime.now(UTC) - timedelta(hours=1))
    )
    assert await _tell(world, first) == {}

    second = await world.say("ada", "Two")
    await world.db.execute(
        update(Message)
        .where(Message.id == second)
        .values(created_at=datetime.now(UTC) + timedelta(hours=1))
    )
    assert set(await _tell(world, second)) == {"grace"}
    await content_report_repo.block(
        world.db,
        organization_id=world.organization.id,
        blocker_user_id=world.id("grace"),
        blocked_user_id=world.id("ada"),
    )
    assert await _tell(world, second) == {}


async def test_whoever_is_named_is_told_by_the_mention_alone(world: RoomWorld):
    posted, _ = await RoomService(world.db).post_message(
        world.ctx("ada"),
        world.room.id,
        RoomMessagePost(content="@Grace look"),
        mentions=[Mentionable(kind="member", id=str(world.id("grace")), name="Grace")],
    )
    assert await _tell(world, posted.id) == {}


async def test_somebody_who_blocked_the_author_is_not_told_of_a_mention(world: RoomWorld):
    grace = str(world.id("grace"))
    message = await world.say("ada", "@Grace look")

    async def deliver() -> list[Any]:
        told = AsyncMock()
        with patch("app.services.conversation_mentions.NotificationService") as service:
            service.return_value.mentioned = told
            await ConversationMentionService(world.db).deliver(
                author=world.people["ada"],
                organization_id=world.organization.id,
                conversation_id=world.room.id,
                message_id=message,
                text="@Grace look",
                refs=[MentionRequest(kind="member", id=grace)],
            )
        return service.return_value.method_calls

    assert len(await deliver()) == 1
    await content_report_repo.block(
        world.db,
        organization_id=world.organization.id,
        blocker_user_id=world.id("grace"),
        blocked_user_id=world.id("ada"),
    )
    assert await deliver() == []


async def test_a_thread_is_for_those_in_it(world: RoomWorld):
    await RoomService(world.db).join_global(world.organization.id)
    mine = await world.say("ada", "Mine")
    assert await _tell(world, await world.say("ada", "More", reply_to=mine)) == {}
    theirs = await world.say("grace", "Theirs")
    assert set(await _tell(world, await world.say("ada", "Yes", reply_to=theirs))) == {"grace"}


async def test_a_direct_message_is_titled_by_who_wrote_it(world: RoomWorld):
    direct = await RoomService(world.db).direct(world.ctx("ada"), world.id("eve"))
    posted, _ = await RoomService(world.db).post_message(
        world.ctx("ada"), direct.id, RoomMessagePost(content="Lunch?")
    )
    await PresenceService(world.db).set_status(
        world.organization.id,
        world.id("eve"),
        StatusUpdate(state="focus", until=datetime.now(UTC) + timedelta(hours=1)),
    )

    shown = (await _tell(world, posted.id))["eve"]

    assert (shown.title, shown.body) == ("Ada", "Lunch?")
    assert shown.silent


async def test_a_file_alone_is_told_by_its_name(world: RoomWorld):
    message = await world.say("ada", "placeholder")
    world.db.add(
        ChatFile(
            user_id=world.id("ada"),
            message_id=message,
            filename="plan.pdf",
            mime_type="application/pdf",
            size=1,
            storage_path="x/plan.pdf",
            file_type="pdf",
        )
    )
    await world.db.execute(update(Message).where(Message.id == message).values(content=" "))
    row = await world.db.get(Message, message)
    assert row is not None
    await world.db.refresh(row, ["content", "files"])

    assert (await _tell(world, message))["grace"].body == "Ada: plan.pdf"


async def test_nothing_is_told_of_what_is_gone(world: RoomWorld):
    message = await world.say("ada", "Oops")
    await RoomService(world.db).remove_message(
        world.ctx("ada"), world.room.id, message, everyone=True
    )
    assert await _tell(world, message) == {}

    kept = await world.say("ada", "Kept")
    phones = Phones(world.db)
    assert await RoomPushService(world.db, push=phones).tell(world.id("ada"), kept) == 0


async def test_the_organizations_own_room_starts_muted(world: RoomWorld):
    rooms = RoomService(world.db)
    await rooms.join_global(world.organization.id)
    listed = await rooms.list_rooms(world.ctx("eve"), joined=True)
    assert [(room.is_global, room.muted) for room in listed.items] == [(True, True)]


async def test_the_worker_tells_the_room(world: RoomWorld, monkeypatch: pytest.MonkeyPatch):
    told = AsyncMock(return_value=1)
    monkeypatch.setattr(RoomPushService, "tell", told)
    message = await world.say("ada", "Hello")

    await room_tasks.tell_room(TellRoom(organization_id=world.organization.id, message_id=message))

    told.assert_awaited_once_with(world.organization.id, message)
    one = AsyncMock(return_value=True)
    monkeypatch.setattr(RoomPushService, "tell_one", one)
    await room_tasks.tell_room(
        TellRoom(
            organization_id=world.organization.id, message_id=message, user_id=world.id("grace")
        )
    )
    one.assert_awaited_once_with(world.organization.id, message, world.id("grace"))


async def test_the_menu_counts_my_chats_with_an_unseen_answer(world: RoomWorld):
    async def chat(name: str, **more: Any) -> Conversation:
        row = await conversation_repo.create_conversation(
            world.db, organization_id=world.organization.id, user_id=world.id(name), title="Q3"
        )
        for field, value in more.items():
            setattr(row, field, value)
        await conversation_repo.create_message(
            world.db, conversation_id=row.id, role="assistant", content="Done"
        )
        return row

    mine = await chat("ada")
    await chat("ada", is_archived=True)
    await chat("ada", origin="api")
    await chat("grace")
    await world.say("grace", "A room's message is counted by the room")
    service = ConversationService(world.db)

    assert (await service.unread_chats(world.ctx("ada"))).count == 1
    await conversation_repo.mark_read(world.db, user_id=world.id("ada"), conversation_id=mine.id)
    assert (await service.unread_chats(world.ctx("ada"))).count == 0
