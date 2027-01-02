"""A person writing in a room over the chat socket (#3902, stage 2).

A `room_message` frame is a person's words for the room's members: it is
written, handed to the room once it is committed, and answered by nobody. It
takes its own path rather than a turn's, so it neither waits behind an agent's
answer nor starts one.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import BadRequestError, NotFoundError
from app.repositories import room as room_repo
from app.schemas.conversation import ChatPerson, MessageRead
from app.schemas.mention import Mentionable, MentionRequest
from app.services import agent_session, rate_limit
from app.services.agent_session import AgentSession
from app.services.conversation_mentions import MentionDelivery
from tests.test_agent_session import _sent_events, _session

pytestmark = pytest.mark.anyio

ROOM = "5b0d7e2c-3a41-4c8e-9f1a-7c2d4e6f8a90"


def _posted(session: AgentSession, content: str = "Ship it on Friday?") -> MessageRead:
    return MessageRead(
        id=uuid4(),
        conversation_id=UUID(ROOM),
        role="user",
        content=content,
        client_message_id="tab-1",
        created_at=datetime.now(UTC),
        sender=ChatPerson(user_id=session.user.id, name="Kacper"),
    )


class _Room:
    """The collaborators a `room_message` reaches, recording what happened in order."""

    def __init__(self, session: AgentSession, *, refuse: Exception | None = None) -> None:
        self.session = session
        self.steps: list[str] = []
        self.posted = _posted(session)
        self.hidden: set[UUID] = set()
        self.post = AsyncMock(side_effect=self._post if refuse is None else refuse)
        self.people = AsyncMock(
            return_value=[Mentionable(kind="member", id=str(uuid4()), name="Anna")]
        )
        self.announced = AsyncMock(side_effect=lambda *a, **k: self.steps.append("announced"))
        self.told = AsyncMock(return_value=MentionDelivery(told=[], unreached={}))

    async def _post(self, *_args: Any, **_kwargs: Any) -> tuple[MessageRead, bool]:
        self.steps.append("posted")
        return self.posted, True

    async def send(self, frame: dict[str, Any]) -> None:
        db = MagicMock()

        async def committed(*_exc: object) -> bool:
            self.steps.append("committed")
            return False

        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=db)
        context.__aexit__ = AsyncMock(side_effect=committed)
        with (
            patch("app.services.agent_session.get_db_context", return_value=context),
            patch.object(self.session, "_chat_context", AsyncMock(return_value=MagicMock())),
            patch("app.services.agent_session.RoomService") as rooms,
            patch(
                "app.services.agent_session.room_repo.hidden_ids",
                AsyncMock(return_value=self.hidden),
            ),
            patch("app.services.agent_session.ConversationMentionService") as mentions,
            patch("app.services.agent_session.chat_room.message", self.announced),
        ):
            rooms.return_value.post_message = self.post
            mentions.return_value.people = self.people
            mentions.return_value.deliver = self.told
            await self.session.handle_frame(frame)


def _frame(**extra: Any) -> dict[str, Any]:
    return {
        "type": "room_message",
        "conversation_id": ROOM,
        "message": "Ship it on Friday?",
        "client_message_id": "tab-1",
        **extra,
    }


async def test_a_message_is_written_then_handed_to_the_room_and_shown_to_its_writer() -> None:
    session = _session()
    room = _Room(session)

    await room.send(_frame())

    # Handed on only once it is in the transcript, so the next reader finds it.
    assert room.steps == ["posted", "committed", "announced"]
    (_ctx, room_id, post), kwargs = room.post.await_args
    assert room_id == UUID(ROOM)
    assert (post.content, post.client_message_id, post.reply_to_message_id) == (
        "Ship it on Friday?",
        "tab-1",
        None,
    )
    assert kwargs == {"mentions": []}
    payload = room.posted.model_dump(mode="json")
    room.announced.assert_awaited_once_with(ROOM, payload, socket=session._socket)
    assert ("room_message", {"conversation_id": ROOM, "message": payload}) in _sent_events(session)
    room.told.assert_not_awaited()


async def test_replay_confirms_to_the_sender_without_rebroadcast_or_mentions() -> None:
    session = _session()
    room = _Room(session)
    room.post = AsyncMock(return_value=(room.posted, False))
    await room.send(_frame(mentions=[{"kind": "member", "id": str(uuid4())}]))
    assert any(kind == "room_message" for kind, _ in _sent_events(session))
    room.told.assert_not_awaited()
    room.announced.assert_not_awaited()


async def test_replaying_a_hidden_post_confirms_the_id_without_restoring_the_body() -> None:
    session = _session()
    room = _Room(session)
    room.hidden.add(room.posted.id)
    room.post = AsyncMock(return_value=(room.posted, False))
    await room.send(_frame())
    message = _sent_events(session)[0][1]["message"]
    assert message["room_removed"] and message["content"] == ""
    assert message["id"] == str(room.posted.id) and message["client_message_id"] == "tab-1"
    room.announced.assert_not_awaited()


async def test_writing_in_a_room_does_not_wait_for_an_agent_answering_elsewhere() -> None:
    """The one-turn-per-socket gate is for agent turns; a room's message starts none."""
    session = _session()
    session._turn_task = asyncio.get_running_loop().create_future()
    room = _Room(session)

    await room.send(_frame())

    room.post.assert_awaited_once()
    session._turn_task.cancel()


async def test_a_rooms_message_never_joins_the_turn_this_socket_is_answering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whoever follows this socket's agent turn reads another conversation; a
    room's message, or its refusal, published into that turn would show them a
    room they are not in."""
    session = _session()
    session._live_turn = MagicMock()
    published = AsyncMock()
    monkeypatch.setattr("app.services.agent_session.live_turn.publish", published)
    room = _Room(session)

    await room.send(_frame())
    await room.send(_frame(message="   "))

    published.assert_not_awaited()
    assert [kind for kind, _ in _sent_events(session)] == ["room_message", "error"]


async def test_a_reply_names_the_message_it_answers() -> None:
    session = _session()
    room = _Room(session)
    answered = uuid4()

    await room.send(_frame(reply_to=str(answered)))

    (_ctx, _room_id, post), _ = room.post.await_args
    assert post.reply_to_message_id == answered


async def test_the_people_named_are_kept_and_told_but_the_chat_is_never_shared() -> None:
    """A room is reached by joining it, so naming somebody outside it shares
    nothing: they are named, and the writer hears they were not told."""
    session = _session()
    room = _Room(session)
    anna = str(uuid4())

    await room.send(_frame(mentions=[{"kind": "member", "id": anna, "share": "view"}]))

    (people_args, _) = room.people.await_args
    assert [ref.id for ref in people_args[1]] == [anna]
    assert room.post.await_args.kwargs["mentions"] == room.people.return_value
    told = room.told.await_args.kwargs
    assert (told["conversation_id"], told["message_id"], told["text"]) == (
        UUID(ROOM),
        room.posted.id,
        "Ship it on Friday?",
    )
    assert told["refs"] == [MentionRequest(kind="member", id=anna)]


async def test_a_room_message_naming_an_agent_is_refused_and_nothing_is_written() -> None:
    """A message naming an agent is a question to it, sent as a turn; as a room
    message it would silently go unanswered."""
    session = _session()
    room = _Room(session)

    await room.send(_frame(mentions=[{"kind": "participant", "id": f"agent:{uuid4()}"}]))

    room.post.assert_not_awaited()
    room.announced.assert_not_awaited()
    ((kind, data),) = [event for event in _sent_events(session) if event[0] == "error"]
    assert data["client_message_id"] == "tab-1"
    assert data["message"] == "A message naming an agent is a question to it; ask it again"


@pytest.mark.parametrize(
    "frame",
    [
        _frame(message="   "),
        _frame(message="x" * 20_001),
        _frame(conversation_id="not-a-room"),
        _frame(conversation_id=None),
        _frame(reply_to="not-a-message"),
        _frame(message=["not", "text"]),
        _frame(mentions="everybody"),
    ],
    ids=["blank", "too-long", "bad-room", "no-room", "bad-reply", "not-text", "bad-mentions"],
)
async def test_a_frame_that_is_not_a_message_is_refused_before_anything_is_written(
    frame: dict[str, Any],
) -> None:
    session = _session()
    room = _Room(session)

    await room.send(frame)

    room.post.assert_not_awaited()
    ((_kind, data),) = [event for event in _sent_events(session) if event[0] == "error"]
    assert data["client_message_id"] == "tab-1"
    assert data["code"] == "room_message_refused"


@pytest.mark.parametrize(
    "refusal",
    [
        NotFoundError(message="Room not found"),
        BadRequestError(message="This room is archived"),
    ],
)
async def test_a_refused_message_is_said_to_its_writer_and_reaches_nobody(
    refusal: NotFoundError | BadRequestError,
) -> None:
    session = _session()
    room = _Room(session, refuse=refusal)

    await room.send(_frame())

    room.announced.assert_not_awaited()
    ((_kind, data),) = [event for event in _sent_events(session) if event[0] == "error"]
    assert data == {
        "message": refusal.message,
        "code": "room_message_refused",
        "client_message_id": "tab-1",
    }


async def test_a_revoked_session_writes_nothing() -> None:
    session = _session()
    room = _Room(session)

    with patch.object(session, "_reauthorize", AsyncMock(return_value=False)):
        await room.send(_frame())

    room.post.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("by_organization", [False, True])
async def test_room_post_limits_apply_before_authentication_across_tabs_and_rooms(
    monkeypatch: pytest.MonkeyPatch, by_organization: bool
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    monkeypatch.setattr(
        agent_session,
        "_ROOM_POSTS_PER_ORG" if by_organization else "_ROOM_POSTS_PER_USER",
        rate_limit.Limit(attempts=1),
    )
    first, next_tab = _session(), _session()
    first.organization_id = next_tab.organization_id = uuid4()
    if not by_organization:
        next_tab.user = first.user
    accepted = _Room(first)
    await accepted.send(_frame())
    accepted.post.assert_awaited_once()
    rejected = _Room(next_tab)
    with patch.object(next_tab, "_reauthorize", AsyncMock(return_value=True)) as auth:
        await rejected.send(_frame(conversation_id=str(uuid4()), client_message_id="tab-2"))
    auth.assert_not_awaited()
    rejected.post.assert_not_awaited()
    rejected.announced.assert_not_awaited()
    rejected.told.assert_not_awaited()
    [(kind, error)] = _sent_events(next_tab)
    assert kind == "error" and error["code"] == "room_message_refused"
    assert error["client_message_id"] == "tab-2"
    assert "Try again" in error["message"]


@pytest.mark.security
@pytest.mark.parametrize("by_organization", [False, True])
async def test_busy_writers_refuse_before_a_credential_query_and_release_on_exit(
    monkeypatch: pytest.MonkeyPatch, by_organization: bool
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    monkeypatch.setattr(agent_session, "_PARALLEL_POSTS_PER_USER", 1)
    monkeypatch.setattr(agent_session, "_PARALLEL_POSTS_PER_ORG", 1 if by_organization else 3)
    writing, waiting = _session(), _session()
    writing.organization_id = waiting.organization_id = uuid4()
    if not by_organization:
        waiting.user = writing.user
    room = _Room(waiting)
    async with AsyncExitStack() as stack:
        assert await writing._admit_room_post(stack)
        with patch.object(waiting, "_reauthorize", AsyncMock(return_value=True)) as auth:
            await room.send(_frame(client_message_id="busy"))
        auth.assert_not_awaited()
        room.post.assert_not_awaited()
        assert _sent_events(waiting)[0][1]["client_message_id"] == "busy"
    await room.send(_frame(client_message_id="busy"))
    room.post.assert_awaited_once()


class TestHearingTheRoom:
    """The other members' sockets, which draw the message as it arrives."""

    @staticmethod
    async def _hear(session: AgentSession, events: list[dict[str, Any]]) -> None:
        async def heard(_conversation: str) -> AsyncIterator[dict[str, Any]]:
            for event in events:
                yield event

        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.object(session, "_send_presence", AsyncMock()),
            patch("app.services.agent_session.chat_room.events", heard),
        ):
            await session._hear_room(ROOM)

    async def test_somebody_elses_message_is_drawn_and_the_writing_tab_is_not_told_twice(
        self,
    ) -> None:
        session = _session()
        theirs = {"id": str(uuid4()), "content": "Friday works"}
        mine = {"id": str(uuid4()), "content": "Ship it?"}

        await self._hear(
            session,
            [
                {"type": "message", "message": theirs, "socket": "anna-tab"},
                {"type": "message", "message": mine, "socket": session._socket},
            ],
        )

        assert [data for kind, data in _sent_events(session) if kind == "room_message"] == [
            {"conversation_id": ROOM, "message": theirs}
        ]

    async def test_an_answered_approval_is_drawn_answered_by_whoever_answered(self) -> None:
        session = _session()
        ada = {"user_id": str(uuid4()), "name": "Ada", "has_avatar": False, "avatar_color": 3}
        decided = {
            "approval_id": str(uuid4()),
            "run_id": str(uuid4()),
            "status": "approved",
            "decided_by": ada,
        }

        with patch.object(session, "_follow_if_running", AsyncMock()) as follow:
            await self._hear(session, [{"type": "approval_decided", **decided}])

        assert [data for kind, data in _sent_events(session) if kind == "approval_decided"] == [
            {"conversation_id": ROOM, **decided}
        ]
        follow.assert_not_awaited()

    async def test_a_message_is_not_mistaken_for_a_turn_to_follow(self) -> None:
        session = _session()
        with patch.object(session, "_follow_if_running", AsyncMock()) as follow:
            await self._hear(
                session, [{"type": "message", "message": {"id": "m"}, "socket": "anna-tab"}]
            )
        follow.assert_not_awaited()


async def test_who_could_not_be_told_is_said_to_this_socket_and_not_into_its_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Somebody named who is not in the room is named and not told; the writer
    hears so, and a turn this socket is answering elsewhere does not."""
    session = _session()
    session._live_turn = MagicMock()
    published = AsyncMock()
    monkeypatch.setattr("app.services.agent_session.live_turn.publish", published)
    room = _Room(session)
    tom = uuid4()
    room.told.return_value = MentionDelivery(told=[], unreached={tom: "Tom"})

    await room.send(_frame(mentions=[{"kind": "member", "id": str(uuid4())}]))

    [heard] = [data for kind, data in _sent_events(session) if kind == "mentions_unreached"]
    assert heard == {
        "conversation_id": str(ROOM),
        "names": ["Tom"],
        "people": [{"id": str(tom), "name": "Tom"}],
    }
    published.assert_not_awaited()


async def test_a_quote_of_a_message_its_reader_hid_loses_its_words() -> None:
    parent, quoted = uuid4(), uuid4()
    inner = {"message_id": str(quoted), "excerpt": "The price is 40"}
    payload: dict[str, object] = {
        "reply_to": {"message_id": str(parent), "excerpt": "Plan?", "quoted": inner}
    }
    with patch.object(agent_session.room_repo, "hidden_ids", AsyncMock(return_value={quoted})):
        shown = await _session()._room_content(payload)
    assert shown["reply_to"] == {
        "message_id": str(parent),
        "excerpt": "Plan?",
        "quoted": {**inner, "excerpt": ""},
    }


async def test_no_messages_means_nothing_hidden_and_no_query() -> None:
    db = AsyncMock()

    assert await room_repo.hidden_ids(db, [], uuid4()) == set()

    db.scalars.assert_not_awaited()
