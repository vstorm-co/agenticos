"""What a room keeps beside its messages, against real rows (#3902).

Pins, decisions, polls, search, tasks, messages sent later, a conversation of two and
the digest somebody reads after being away. All of it is the members' alone, and
shows a reader nothing they hid or somebody withdrew.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
)
from app.db.models.background_job import BackgroundJob
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import OrganizationMember
from app.db.models.room_activity import RoomMark, RoomPoll, RoomScheduledPost
from app.db.models.task_board import TaskBoard, TaskLink
from app.repositories import conversation_repo, room_activity_repo
from app.schemas.mention import Mentionable
from app.schemas.room import RoomDirect, RoomMembersAdd, RoomMessagePost, RoomUpdate
from app.schemas.room_activity import (
    RoomDecisionCreate,
    RoomMarkSet,
    RoomPollCreate,
    RoomScheduledPostCreate,
    RoomTaskCreate,
)
from app.schemas.task import TaskCreate
from app.services import rate_limit
from app.services.retention import RetentionService
from app.services.room import RoomService
from app.services.room_activity import MARKS_MAX, RoomActivityService
from app.services.room_schedule import WAITING_MAX, RoomScheduleService
from app.services.room_tasks import RoomTaskService
from app.services.tasks import TaskService
from app.services.virtual_tables import VirtualTableService
from tests.integration.room_world import room_world

pytestmark = [pytest.mark.anyio, pytest.mark.security]

LUNCH = RoomPollCreate(question="Lunch on Friday?", options=["Pizza", "Sushi", "Skip"])


async def test_pins_and_decisions_are_the_rooms_and_nobody_elses(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomActivityService(db)
    room = world.room.id
    message = await world.say("ada", "We ship\non Friday.  Really.")

    await service.mark(world.ctx("grace"), room, message, "pin", RoomMarkSet())
    marked = await service.mark(
        world.ctx("grace"), room, message, "decision", RoomMarkSet(text=" Ship Friday ")
    )

    assert [(pin.text, pin.kind) for pin in marked.pins] == [("We ship on Friday. Really.", "pin")]
    [decision] = marked.decisions
    assert decision.text == "Ship Friday"
    assert decision.author is not None and decision.author.name == "Ada"
    assert decision.marked_by is not None and decision.marked_by.name == "Grace"

    again = await service.mark(
        world.ctx("ada"), room, message, "decision", RoomMarkSet(text="Ship Monday")
    )
    assert again.decisions[0].text == "Ship Monday"
    assert again.decisions[0].marked_by is not None
    assert again.decisions[0].marked_by.name == "Grace"

    left = await service.unmark(world.ctx("ada"), room, message, "pin")
    assert left.pins == [] and len(left.decisions) == 1
    for refused in (
        service.read(world.ctx("eve"), room),
        service.mark(world.ctx("eve"), room, message, "pin", RoomMarkSet()),
        service.mark(world.ctx("ada"), room, uuid.uuid4(), "pin", RoomMarkSet()),
    ):
        with pytest.raises(NotFoundError):
            await refused


async def test_a_room_keeps_a_bounded_number_of_pins(db: AsyncSession) -> None:
    world = await room_world(db)
    messages = [
        Message(conversation_id=world.room.id, role="user", content="x") for _ in range(MARKS_MAX)
    ]
    db.add_all(messages)
    await db.flush()
    db.add_all(
        RoomMark(message_id=one.id, kind="pin", conversation_id=world.room.id, text="x")
        for one in messages
    )
    message = await world.say("ada", "one more")
    service = RoomActivityService(db)
    with pytest.raises(BadRequestError, match="too many"):
        await service.mark(world.ctx("ada"), world.room.id, message, "pin", RoomMarkSet())
    # Pinning what is pinned adds nothing, and the pins crowd out no decision.
    await service.mark(world.ctx("ada"), world.room.id, messages[0].id, "pin", RoomMarkSet())
    shown = await service.mark(
        world.ctx("ada"), world.room.id, message, "decision", RoomMarkSet(text="Ship")
    )
    assert len(shown.pins) == MARKS_MAX
    assert [mark.text for mark in shown.decisions] == ["Ship"]


async def test_what_was_hidden_or_withdrawn_is_shown_nowhere(db: AsyncSession) -> None:
    world = await room_world(db)
    service, rooms = RoomActivityService(db), RoomService(db)
    room = world.room.id
    hidden = await world.say("ada", "The budget is secret")
    await service.mark(world.ctx("ada"), room, hidden, "pin", RoomMarkSet())
    await rooms.remove_message(world.ctx("grace"), room, hidden, everyone=False)

    assert (await service.read(world.ctx("grace"), room)).pins == []
    assert (await service.search(world.ctx("grace"), room, "budget")).items == []
    assert len((await service.read(world.ctx("ada"), room)).pins) == 1

    asked = await service.start_poll(world.ctx("ada"), room, LUNCH)
    await rooms.remove_message(world.ctx("ada"), room, hidden, everyone=True)
    await rooms.remove_message(world.ctx("ada"), room, asked.polls[0].message_id, everyone=True)
    assert await db.scalar(select(func.count()).select_from(RoomMark)) == 0
    assert await db.scalar(select(func.count()).select_from(RoomPoll)) == 0


async def test_a_poll_counts_each_person_once_until_it_is_closed(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomActivityService(db)
    room = world.room.id
    asked = await service.start_poll(world.ctx("grace"), room, LUNCH)
    poll = asked.polls[0].message_id
    message = await conversation_repo.get_message_by_id(db, poll)
    assert message is not None
    assert message.content == "Lunch on Friday?\n\n- Pizza\n- Sushi\n- Skip"

    await service.vote(world.ctx("ada"), room, poll, [0])
    await service.vote(world.ctx("grace"), room, poll, [1])
    voted = (await service.vote(world.ctx("ada"), room, poll, [1])).polls[0]
    assert [{one.name for one in option.voters} for option in voted.options] == [
        set(),
        {"Ada", "Grace"},
        set(),
    ]
    assert voted.my_choices == [1] and voted.can_close

    for choices in ([0, 1], [7]):
        with pytest.raises(BadRequestError):
            await service.vote(world.ctx("ada"), room, poll, choices)
    assert (await service.vote(world.ctx("ada"), room, poll, [])).polls[0].my_choices == []

    closed = (await service.close_poll(world.ctx("ada"), room, poll)).polls[0]
    assert closed.closed
    assert (await service.close_poll(world.ctx("grace"), room, poll)).polls[0].closed
    with pytest.raises(BadRequestError, match="closed"):
        await service.vote(world.ctx("ada"), room, poll, [0])
    with pytest.raises(NotFoundError):
        await service.vote(world.ctx("ada"), room, uuid.uuid4(), [0])


async def test_only_who_asked_or_an_owner_closes_a_poll(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomActivityService(db)
    asked = await service.start_poll(
        world.ctx("ada"), world.room.id, LUNCH.model_copy(update={"multiple": True})
    )
    poll = asked.polls[0].message_id
    seen = (await service.vote(world.ctx("grace"), world.room.id, poll, [0, 2])).polls[0]
    assert seen.my_choices == [0, 2] and not seen.can_close
    with pytest.raises(AuthorizationError):
        await service.close_poll(world.ctx("grace"), world.room.id, poll)


async def test_an_agents_poll_hangs_on_its_answer(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomActivityService(db)
    answer = Message(conversation_id=world.room.id, role="assistant", content="Let us vote.")
    db.add(answer)
    await db.flush()
    await service.attach_poll(answer.id, LUNCH, asked_by=world.id("ada"))
    [poll] = (await service.read(world.ctx("grace"), world.room.id)).polls
    assert poll.message_id == answer.id and not poll.can_close
    with pytest.raises(NotFoundError):
        await service.attach_poll(uuid.uuid4(), LUNCH, asked_by=None)
    # Whoever had the agent ask it may close it, owner of the room or not.
    [closed] = (await service.close_poll(world.ctx("ada"), world.room.id, answer.id)).polls
    assert closed.closed


async def test_search_finds_words_and_files_and_says_where(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomActivityService(db)
    room = world.room.id
    root = await world.say("ada", "The budget for the launch " + "goes on and on " * 40)
    reply = await world.say("grace", "Launch 100% on Friday, budget agreed", reply_to=root)
    db.add(
        ChatFile(
            user_id=world.id("ada"),
            organization_id=world.organization.id,
            message_id=root,
            filename="offer_final.pdf",
            mime_type="application/pdf",
            size=1,
            storage_path="x",
            file_type="document",
        )
    )
    await db.flush()

    found = await service.search(world.ctx("ada"), room, "BUDGET launch")
    assert [hit.message_id for hit in found.items] == [reply, root]
    assert found.items[0].thread_id == root and not found.has_more
    assert len(found.items[1].excerpt) <= 200 and found.items[1].excerpt.endswith("…")
    [by_file] = (await service.search(world.ctx("ada"), room, "offer_final")).items
    assert by_file.files == ["offer_final.pdf"]
    # `%` is a character people write, not a wildcard.
    assert [hit.message_id for hit in (await service.search(world.ctx("ada"), room, "0%")).items]
    assert (await service.search(world.ctx("ada"), room, "9%")).items == []
    assert (await service.search(world.ctx("ada"), room, "  ")).items == []


async def test_a_member_searches_only_so_often(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    world = await room_world(db)
    service, room = RoomActivityService(db), world.room.id
    for _ in range(60):
        await service.search(world.ctx("ada"), room, "budget")
    with pytest.raises(RateLimitError):
        await service.search(world.ctx("ada"), room, "budget")
    assert (await service.search(world.ctx("grace"), room, "budget")).items == []


async def test_a_long_message_is_quoted_around_the_word_found(db: AsyncSession) -> None:
    world = await room_world(db)
    await world.say("ada", "word " * 100 + "needle " + "word " * 100)
    [hit] = (await RoomActivityService(db).search(world.ctx("ada"), world.room.id, "needle")).items
    assert "needle" in hit.excerpt
    assert hit.excerpt.startswith("…") and hit.excerpt.endswith("…")


async def test_catching_up_shows_what_was_decided_and_asked_of_the_reader(
    db: AsyncSession,
) -> None:
    world = await room_world(db)
    service = RoomActivityService(db)
    room = world.room.id
    old = await world.say("ada", "Before the break")
    await db.execute(
        update(Message)
        .where(Message.id == old)
        .values(created_at=datetime.now(UTC) - timedelta(days=2))
    )
    since = datetime.now(UTC) - timedelta(days=1)
    asked, _ = await RoomService(db).post_message(
        world.ctx("ada"),
        room,
        RoomMessagePost(content="Grace, can you check it?"),
        mentions=[Mentionable(kind="member", id=str(world.id("grace")), name="Grace")],
    )
    await service.mark(world.ctx("ada"), room, asked.id, "decision", RoomMarkSet(text="Checked"))
    await service.start_poll(world.ctx("ada"), room, LUNCH)
    await RoomTaskService(db).create(
        world.ctx("ada"),
        room,
        asked.id,
        RoomTaskCreate(title="Check it", assignee_user_id=world.id("grace")),
    )

    missed = await service.catch_up(world.ctx("grace"), room, since)

    assert missed.message_count == 2
    assert [one.name for one in missed.people] == ["Ada"]
    assert [one.text for one in missed.decisions] == ["Checked"]
    assert [one.message_id for one in missed.for_you] == [asked.id]
    assert [one.question for one in missed.polls] == ["Lunch on Friday?"]
    assert [one.title for one in missed.tasks] == ["Check it"]
    assert (await service.catch_up(world.ctx("ada"), room, since)).message_count == 0


async def test_a_message_becomes_a_task_the_room_follows(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomTaskService(db)
    room = world.room.id
    message = await world.say("ada", "Somebody has to call the printer")
    created = await service.create(
        world.ctx("ada"),
        room,
        message,
        RoomTaskCreate(title="Call the printer", assignee_user_id=world.id("grace")),
    )
    [task] = created.tasks
    assert (task.message_id, task.status) == (message, "planned")
    assert task.assignee is not None and task.assignee.name == "Grace"

    done = await service.set_status(world.ctx("grace"), room, task.task_id, "done")
    assert done.tasks[0].status == "done"

    # The board is the room's: a colleague outside it learns neither its tasks nor its name.
    tables = VirtualTableService(db)
    assert (await tables.list_tables(world.ctx("eve"))).items == []
    [table] = (await tables.list_tables(world.ctx("grace"))).items
    assert world.room.name not in table.name
    with pytest.raises(NotFoundError):
        await TaskService(db).get(world.ctx("eve"), task.task_id)
    with pytest.raises(NotFoundError):
        await service.create(
            world.ctx("ada"),
            room,
            uuid.uuid4(),
            RoomTaskCreate(title="x", assignee_user_id=world.id("ada")),
        )
    with pytest.raises(BadRequestError):
        await service.create(
            world.ctx("ada"),
            room,
            message,
            RoomTaskCreate(title="x", assignee_user_id=world.id("eve")),
        )


async def test_a_task_and_a_decision_can_start_without_a_message(db: AsyncSession) -> None:
    world = await room_world(db)
    room = world.room.id
    given = await RoomTaskService(db).start(
        world.ctx("ada"),
        room,
        RoomTaskCreate(title="Call the printer", assignee_user_id=world.id("grace")),
    )
    service = RoomActivityService(db)
    kept = await service.decide(world.ctx("grace"), room, RoomDecisionCreate(text=" Ship Friday "))
    [task], [decision] = given.tasks, kept.decisions
    said = {
        one: await conversation_repo.get_message_by_id(db, one)
        for one in (task.message_id, decision.message_id)
    }
    assert [message and message.content for message in said.values()] == [
        "Call the printer",
        "Ship Friday",
    ]
    assert decision.author is not None and decision.author.name == "Grace"
    with pytest.raises(NotFoundError):
        await service.decide(world.ctx("eve"), room, RoomDecisionCreate(text="Mine"))
    await RoomService(db).update(world.ctx("ada"), room, RoomUpdate(is_archived=True))
    with pytest.raises(BadRequestError):
        await RoomTaskService(db).start(
            world.ctx("ada"), room, RoomTaskCreate(title="x", assignee_user_id=world.id("ada"))
        )


async def test_a_task_without_its_lifecycle_is_a_fault(db: AsyncSession) -> None:
    world = await room_world(db)
    message = await world.say("ada", "Do it")
    service = RoomTaskService(db)
    service.tasks = MagicMock(create=AsyncMock(return_value=MagicMock(id=uuid.uuid4())))
    with pytest.raises(RuntimeError, match="lifecycle binding"):
        await service.create(
            world.ctx("ada"),
            world.room.id,
            message,
            RoomTaskCreate(title="Do it", assignee_user_id=world.id("ada")),
        )


async def test_an_open_room_keeps_its_activity_for_its_members(db: AsyncSession) -> None:
    world = await room_world(db)
    rooms, service = RoomService(db), RoomActivityService(db)
    room = world.room.id
    await rooms.update(world.ctx("ada"), room, RoomUpdate(visibility="open"))
    assert (await rooms.get(world.ctx("eve"), room)).my_role is None
    with pytest.raises(NotFoundError):
        await service.read(world.ctx("eve"), room)


async def test_an_archived_room_takes_no_new_pin(db: AsyncSession) -> None:
    world = await room_world(db)
    room = world.room.id
    message = await world.say("ada", "We ship on Friday")
    await RoomService(db).update(world.ctx("ada"), room, RoomUpdate(is_archived=True))
    service = RoomActivityService(db)
    assert (await service.read(world.ctx("ada"), room)).pins == []
    with pytest.raises(BadRequestError, match="archived"):
        await service.mark(world.ctx("ada"), room, message, "pin", RoomMarkSet())


async def test_a_rooms_tasks_leave_with_it(db: AsyncSession) -> None:
    world = await room_world(db)
    message = await world.say("ada", "Do it")
    await RoomTaskService(db).create(
        world.ctx("ada"),
        world.room.id,
        message,
        RoomTaskCreate(title="Do it", assignee_user_id=world.id("ada")),
    )
    other = await TaskService(db).create(
        world.ctx("ada"),
        TaskCreate(title="Mine"),
    )
    with pytest.raises(NotFoundError):
        await RoomTaskService(db).set_status(world.ctx("ada"), world.room.id, other.id, "done")
    # Retention is what deletes a room; nobody in it can.
    removed = await RetentionService(db)._purge_batch(
        "conversations",
        organization_id=world.organization.id,
        cutoff=datetime.now(UTC) + timedelta(days=1),
    )
    assert removed == 1
    assert await db.scalar(select(func.count()).where(TaskBoard.scope_kind == "room")) == 0
    assert await db.scalar(select(func.count()).select_from(TaskLink)) == 1


def _in(minutes: int) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


async def test_a_message_waits_for_its_hour_and_is_sent_once(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomScheduleService(db)
    room = world.room.id
    [waiting] = await service.schedule(
        world.ctx("ada"),
        room,
        RoomScheduledPostCreate(
            content="Good morning, Grace", mentioned_ids=[world.id("grace")], send_at=_in(30)
        ),
    )
    job = await db.scalar(select(BackgroundJob).where(BackgroundJob.kind == "send-room-post"))
    assert job is not None and job.payload == {"post_id": str(waiting.id)}
    activity = RoomActivityService(db)
    assert len((await activity.read(world.ctx("ada"), room)).scheduled) == 1
    assert (await activity.read(world.ctx("grace"), room)).scheduled == []

    await service.send(waiting.id)
    await service.send(waiting.id)

    [message] = (await db.scalars(select(Message).where(Message.conversation_id == room))).all()
    assert message.content == "Good morning, Grace"
    assert message.author_user_id == world.id("ada")
    assert message.parts is not None and message.parts[0]["mention_id"] == str(world.id("grace"))
    assert await service.waiting(world.ctx("ada"), room) == []


async def test_a_message_naming_nobody_is_sent_at_its_hour(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomScheduleService(db)
    [waiting] = await service.schedule(
        world.ctx("ada"), world.room.id, RoomScheduledPostCreate(content="Hello", send_at=_in(30))
    )
    await service.send(waiting.id)

    [message] = (
        await db.scalars(select(Message).where(Message.conversation_id == world.room.id))
    ).all()
    assert (message.content, message.author_user_id) == ("Hello", world.id("ada"))
    assert await service.waiting(world.ctx("ada"), world.room.id) == []


async def test_a_waiting_message_can_be_taken_back_by_its_author_alone(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomScheduleService(db)
    [waiting] = await service.schedule(
        world.ctx("ada"), world.room.id, RoomScheduledPostCreate(content="Later", send_at=_in(5))
    )
    with pytest.raises(NotFoundError):
        await service.cancel(world.ctx("grace"), world.room.id, waiting.id)
    assert await service.cancel(world.ctx("ada"), world.room.id, waiting.id) == []
    await service.send(waiting.id)
    assert await db.scalar(select(func.count()).select_from(Message)) == 0


async def test_an_hour_past_or_too_far_and_too_many_are_refused(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomScheduleService(db)
    for at in (_in(-1), _in(60 * 24 * 400)):
        with pytest.raises(BadRequestError):
            await service.schedule(
                world.ctx("ada"), world.room.id, RoomScheduledPostCreate(content="x", send_at=at)
            )
    db.add_all(
        RoomScheduledPost(
            organization_id=world.organization.id,
            conversation_id=world.room.id,
            author_id=world.id("ada"),
            content="x",
            send_at=_in(5),
        )
        for _ in range(WAITING_MAX)
    )
    await db.flush()
    with pytest.raises(BadRequestError, match="Too many"):
        await service.schedule(
            world.ctx("ada"), world.room.id, RoomScheduledPostCreate(content="x", send_at=_in(5))
        )


async def test_a_message_that_cannot_be_sent_says_why_to_its_author(db: AsyncSession) -> None:
    world = await room_world(db)
    service = RoomScheduleService(db)
    room = world.room.id
    [waiting] = await service.schedule(
        world.ctx("grace"), room, RoomScheduledPostCreate(content="Later", send_at=_in(5))
    )
    await RoomService(db).update(world.ctx("ada"), room, RoomUpdate(is_archived=True))
    await service.send(waiting.id)
    [refused] = await service.waiting(world.ctx("grace"), room)
    assert refused.refusal == "This room is archived"
    await service.send(waiting.id)

    # Out of the organization: nobody is left to tell.
    [other] = (
        await db.scalars(select(RoomScheduledPost).where(RoomScheduledPost.id == waiting.id))
    ).all()
    other.refusal = None
    member = await db.scalar(
        select(OrganizationMember).where(OrganizationMember.user_id == world.id("grace"))
    )
    await db.delete(member)
    await db.flush()
    await service.send(waiting.id)
    assert await db.scalar(select(func.count()).select_from(RoomScheduledPost)) == 0


async def test_two_people_have_one_conversation_named_after_the_other(db: AsyncSession) -> None:
    world = await room_world(db)
    rooms = RoomService(db)
    ours = await rooms.direct(world.ctx("ada"), world.id("eve"))
    theirs = await rooms.direct(world.ctx("eve"), world.id("ada"))
    assert ours.id == theirs.id
    assert (ours.name, theirs.name) == ("Eve", "Ada")
    assert ours.direct is not None and ours.direct.user_id == world.id("eve")
    assert ours.visibility == "private" and ours.member_count == 2

    await rooms.post_message(world.ctx("eve"), ours.id, RoomMessagePost(content="Hi"))
    listed = {one.id: one for one in (await rooms.list_rooms(world.ctx("ada"))).items}
    assert listed[ours.id].mentioned and listed[ours.id].unread_count == 1
    assert ours.id not in {one.id for one in (await rooms.list_rooms(world.ctx("grace"))).items}

    for refused in (
        rooms.update(world.ctx("ada"), ours.id, RoomUpdate(name="Ours")),
        rooms.add_members(world.ctx("ada"), ours.id, RoomMembersAdd(user_ids=[world.id("grace")])),
        rooms.remove_member(world.ctx("ada"), ours.id, world.id("eve")),
    ):
        with pytest.raises(AuthorizationError):
            await refused
    for bad in (
        rooms.leave(world.ctx("ada"), ours.id),
        rooms.direct(world.ctx("ada"), world.id("ada")),
        rooms.direct(world.ctx("ada"), uuid.uuid4()),
    ):
        with pytest.raises(BadRequestError):
            await bad


async def test_a_request_written_elsewhere_arrives_once_as_a_direct_message(
    db: AsyncSession,
) -> None:
    world = await room_world(db)
    rooms = RoomService(db)
    silent = await rooms.write_direct(world.ctx("ada"), RoomDirect(user_id=world.id("eve")))
    request = RoomDirect(
        user_id=world.id("eve"), message="  Could you connect a model?  ", client_message_id="ask-1"
    )
    first = await rooms.write_direct(world.ctx("ada"), request)
    # The same request again, as after an answer that never reached the browser.
    again = await rooms.write_direct(world.ctx("ada"), request)
    assert silent.id == first.id == again.id

    said = (
        await db.scalars(
            select(Message.content).where(
                Message.conversation_id == first.id, Message.role == "user"
            )
        )
    ).all()
    assert said == ["Could you connect a model?"]
    listed = {one.id: one for one in (await rooms.list_rooms(world.ctx("eve"))).items}
    assert listed[first.id].unread_count == 1

    with pytest.raises(BadRequestError):
        await rooms.write_direct(
            world.ctx("ada"), RoomDirect(user_id=uuid.uuid4(), message="Anybody there?")
        )


async def test_a_conversation_of_two_survives_somebody_leaving_and_coming_back(
    db: AsyncSession,
) -> None:
    world = await room_world(db)
    rooms = RoomService(db)
    ours = await rooms.direct(world.ctx("ada"), world.id("eve"))
    await rooms.leave_organization(world.organization.id, world.id("eve"))
    alone = await rooms.get(world.ctx("ada"), ours.id)
    assert alone.name == "Eve" and alone.my_role == "member" and not alone.is_archived
    await rooms.leave_organization(world.organization.id, world.id("ada"))
    kept = await db.get(Conversation, ours.id, populate_existing=True)
    assert kept is not None and kept.is_archived

    again = await rooms.direct(world.ctx("eve"), world.id("ada"))
    assert again.id == ours.id and not again.is_archived and again.member_count == 2


async def test_beginning_a_conversation_at_the_same_moment_ends_in_one(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import room as room_service

    world = await room_world(db)
    rooms = RoomService(db)
    first = await rooms.direct(world.ctx("ada"), world.id("eve"))
    real, calls = room_service.room_repo.direct, []

    async def late(*args: object, **kwargs: object) -> Conversation | None:
        calls.append(1)
        return None if len(calls) == 1 else await real(db, **kwargs)

    monkeypatch.setattr(room_service.room_repo, "direct", late)
    assert (await rooms.direct(world.ctx("eve"), world.id("ada"))).id == first.id

    # A conflict nobody's conversation explains is a fault, not a room.
    monkeypatch.setattr(room_service.room_repo, "direct", AsyncMock(return_value=None))
    with pytest.raises(IntegrityError):
        await rooms.direct(world.ctx("eve"), world.id("ada"))


async def test_empty_lookups_ask_the_database_nothing(db: AsyncSession) -> None:
    world = await room_world(db)
    from app.repositories import room_repo

    assert await room_repo.others_in_direct(db, room_ids=[], user_id=world.id("ada")) == {}
    assert await room_activity_repo.votes(db, []) == []


async def test_a_message_due_while_rooms_are_off_says_rooms_were_disabled(db: AsyncSession) -> None:
    from app.repositories import organization_repo

    world = await room_world(db)
    service = RoomScheduleService(db)
    room = world.room.id
    [waiting] = await service.schedule(
        world.ctx("grace"), room, RoomScheduledPostCreate(content="Later", send_at=_in(5))
    )
    await organization_repo.set_rooms_enabled(db, world.organization, enabled=False)
    await service.send(waiting.id)
    [refused] = await service.waiting(world.ctx("grace"), room)
    assert refused.refusal == "Rooms were disabled when this was due"
    assert await db.scalar(select(func.count()).select_from(Message)) == 0
