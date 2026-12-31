"""The live half of rooms (#3902): calls, a shared agent turn, and an agent's poll.

What the socket does with each frame and event, with the database and Redis stood in.
`tests/integration/test_room_calls.py` and `test_room_activity.py` prove the rows.
"""

import asyncio
import base64
import hashlib
import hmac
from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from pydantic_ai import ModelRetry

from app.agents.room_poll import START_POLL, RoomPollTool
from app.agents.steering import SteeringInbox
from app.agents.tool_names import PLATFORM_TOOL_NAMES
from app.clients.redis import RedisClient
from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.services import agent_session, chat_room, live_turn
from app.services.agent_session import AgentSession
from app.services.room_call import ice_servers
from app.worker.jobs import SendRoomPost
from app.worker.tasks import room_tasks
from tests.test_agent_session import _sent_events, _session
from tests.test_chat_room import _Store

pytestmark = pytest.mark.anyio

ROOM = "5b0d7e2c-3a41-4c8e-9f1a-7c2d4e6f8a90"


@pytest.fixture
def store() -> Iterator[_Store]:
    store = _Store()
    client = MagicMock(spec=RedisClient)
    client.raw = store
    client.hash_all = store.hash_all
    chat_room.configure(client)
    yield store
    chat_room.configure(None)


def _person(name: str = "Ada") -> MagicMock:
    return MagicMock(
        id=uuid4(), full_name=name, email="ada@example.com", avatar_url=None, avatar_color=None
    )


@pytest.fixture
def db_context(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=MagicMock())
    context.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(agent_session, "get_db_context", lambda: context)
    return context


class _Calls:
    """The call service and what the socket was told, for one session."""

    def __init__(self, session: AgentSession, monkeypatch: pytest.MonkeyPatch) -> None:
        self.session = session
        self.service = MagicMock(join=AsyncMock(return_value={}), leave=AsyncMock())
        self.people: dict[UUID, MagicMock] = {}
        self.rooms = MagicMock(entered=AsyncMock())
        monkeypatch.setattr(agent_session, "RoomCallService", lambda _db: self.service)
        monkeypatch.setattr(agent_session, "RoomService", lambda _db: self.rooms)
        monkeypatch.setattr(session, "_chat_context", AsyncMock(return_value=MagicMock()))
        monkeypatch.setattr(session, "_enter_room", AsyncMock())
        self.id = uuid4()
        monkeypatch.setattr(
            agent_session.room_call_repo, "live", AsyncMock(return_value=MagicMock(id=self.id))
        )
        monkeypatch.setattr(
            agent_session.conversation_repo,
            "users_by_id",
            AsyncMock(side_effect=lambda _db, _ids: dict(self.people)),
        )

    async def join(self, room: object = ROOM) -> None:
        await self.session.handle_frame({"type": "call_join", "conversation_id": room})


@pytest.fixture
def calls(db_context: MagicMock, store: _Store, monkeypatch: pytest.MonkeyPatch) -> _Calls:
    return _Calls(_session(), monkeypatch)


class TestJoiningACall:
    async def test_the_newcomer_is_told_who_is_there_and_the_others_that_they_came(
        self, calls: _Calls, store: _Store
    ) -> None:
        grace = _person("Grace")
        calls.people = {grace.id: grace}
        calls.service.join.return_value = {"tab-g": grace.id, "tab-gone": uuid4()}
        await calls.join()
        [(kind, data)] = _sent_events(calls.session)
        assert kind == "call_joined"
        assert [(p["peer"], p["person"]["name"]) for p in data["peers"]] == [("tab-g", "Grace")]
        assert data["ice_servers"] == []
        assert data["call_id"] == str(calls.id)
        assert '"call_peer"' in store.published[-1][1]
        assert calls.session._call == ROOM

    async def test_a_refusal_is_said_and_leaves_nobody_in_a_call(self, calls: _Calls) -> None:
        calls.service.join.side_effect = BadRequestError(message="This call is full")
        await calls.join()
        assert _sent_events(calls.session) == [
            ("call_refused", {"conversation_id": ROOM, "message": "This call is full"})
        ]
        assert calls.session._call is None

    async def test_somebody_outside_the_room_never_shows_as_here(self, calls: _Calls) -> None:
        calls.rooms.entered.side_effect = NotFoundError(message="Room not found")
        await calls.join()
        assert [kind for kind, _ in _sent_events(calls.session)] == ["call_refused"]
        calls.session._enter_room.assert_not_awaited()
        calls.service.join.assert_not_awaited()

    async def test_nothing_is_joined_without_a_room_or_a_live_session(self, calls: _Calls) -> None:
        await calls.join("nonsense")
        with patch.object(calls.session, "_reauthorize", AsyncMock(return_value=False)):
            await calls.join()
        calls.service.join.assert_not_awaited()

    async def test_joining_another_rooms_call_hangs_up_the_first(self, calls: _Calls) -> None:
        await calls.join()
        await calls.join(str(uuid4()))
        calls.service.leave.assert_awaited_once()

    async def test_a_tab_closed_while_joining_does_not_stay_in_the_call(
        self, calls: _Calls
    ) -> None:
        async def close(*_args: object) -> dict[str, UUID]:
            calls.session._closed = True
            return {}

        calls.service.join.side_effect = close
        await calls.join()
        calls.service.leave.assert_awaited_once()
        assert _sent_events(calls.session) == []

    async def test_leaving_the_call_or_the_room_hangs_up_once(self, calls: _Calls) -> None:
        await calls.join()
        await calls.session.handle_frame({"type": "call_leave"})
        await calls.session._leave_room()
        calls.service.leave.assert_awaited_once()

    async def test_losing_the_room_ends_the_call_and_says_so(self, calls: _Calls) -> None:
        await calls.join()
        await calls.session._lose_room_access(ROOM)
        calls.service.leave.assert_awaited_once()
        assert _sent_events(calls.session)[-1][0] == "call_refused"

    async def test_the_rooms_heartbeat_keeps_the_call_alive(
        self, calls: _Calls, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await calls.join()
        monkeypatch.setattr(chat_room, "HEARTBEAT_SECONDS", 0.001)
        beat = asyncio.create_task(calls.session._heartbeat(ROOM))
        await asyncio.sleep(0.05)
        beat.cancel()
        assert list(await chat_room.call_peers(ROOM)) == [calls.session._socket]


class TestSignalling:
    async def test_details_go_to_one_peer_within_limits(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _session()
        frame = {"type": "call_signal", "to": "tab-g", "signal": {"sdp": "x"}}
        await session.handle_frame(frame)
        assert store.published == []
        session._call = ROOM
        monkeypatch.setattr(session, "_still_reads", AsyncMock(return_value=True))
        for bad in ({"to": 7}, {"signal": "x"}, {"signal": {"sdp": "x" * 70_000}}):
            await session.handle_frame({**frame, **bad})
        assert store.published == []
        monkeypatch.setattr(agent_session, "CALL_SIGNALS_PER_MINUTE", 1)
        await session.handle_frame(frame)
        await session.handle_frame(frame)
        assert len(store.published) == 1

    @pytest.mark.security
    async def test_a_call_stops_relaying_when_room_access_is_revoked(
        self, calls: _Calls, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await calls.join()
        monkeypatch.setattr(calls.session, "_still_reads", AsyncMock(return_value=False))

        await calls.session.handle_frame(
            {"type": "call_signal", "to": "tab-g", "signal": {"sdp": "x"}}
        )

        assert all('"call_signal"' not in payload for _, payload in store.published)
        calls.service.leave.assert_awaited_once()
        assert calls.session._call is None
        assert _sent_events(calls.session)[-1][0] == "call_refused"

    async def test_signalling_drops_a_frame_if_the_call_switches_during_the_access_check(
        self, calls: _Calls, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await calls.join()
        next_room = str(uuid4())

        async def switch_call(room: str) -> bool:
            assert room == ROOM
            await calls.join(next_room)
            return True

        monkeypatch.setattr(calls.session, "_still_reads", switch_call)
        await calls.session.handle_frame(
            {"type": "call_signal", "to": "tab-g", "signal": {"sdp": "x"}}
        )

        assert calls.session._call == next_room
        assert all('"call_signal"' not in payload for _, payload in store.published)

    async def test_a_browser_hears_only_what_concerns_its_call(
        self, calls: _Calls, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = calls.session
        grace = _person("Grace")
        calls.people = {grace.id: grace}
        joined = {"type": "call_peer", "peer": "tab-g", "by": str(grace.id)}
        gone = {"type": "call_peer", "peer": "tab-g", "by": None}
        mine = {"type": "call_signal", "sender": "tab-g", "to": session._socket, "signal": {}}
        events: list[dict[str, Any]] = [
            joined,
            gone,
            mine,
            {**mine, "to": "tab-x"},
            {**joined, "peer": session._socket},
            {"type": "room_activity"},
            {"type": "room_read", "reader": {"name": "Grace"}},
        ]

        async def heard(_room: str) -> AsyncIterator[dict[str, Any]]:
            for event in events:
                yield event

        monkeypatch.setattr(chat_room, "events", heard)
        monkeypatch.setattr(session, "_still_reads", AsyncMock(return_value=True))
        monkeypatch.setattr(session, "_send_presence", AsyncMock())
        await session._hear_room(ROOM)
        quiet = [
            ("room_activity", {"conversation_id": ROOM}),
            ("room_read", {"conversation_id": ROOM, "reader": {"name": "Grace"}}),
        ]
        assert _sent_events(session) == quiet

        session._call = ROOM
        await session._hear_room(ROOM)
        told = _sent_events(session)[len(quiet) :]
        assert [kind for kind, _ in told] == [
            "call_peer",
            "call_peer",
            "call_signal",
            "room_activity",
            "room_read",
        ]
        assert told[0][1]["person"]["name"] == "Grace" and told[1][1]["person"] is None
        assert told[2][1] == {"conversation_id": ROOM, "from": "tab-g", "signal": {}}


class TestWhoIsInTheCall:
    async def test_a_dead_browser_and_a_broken_entry_drop_out(self, store: _Store) -> None:
        ada = uuid4()
        assert await chat_room.call_join(ROOM, ada, "tab-a")
        store.hashes[f"room:{ROOM}:call"].update({"old": f"{uuid4()}:1.0", "broken": "x"})
        assert await chat_room.call_peers(ROOM) == {"tab-a": ada}
        # One person in two tabs is one person, and a room nobody talks in is left out.
        assert await chat_room.call_join(ROOM, ada, "tab-b")
        assert await chat_room.in_calls([ROOM, str(uuid4())]) == {ROOM: 1}
        await chat_room.call_leave(ROOM, "tab-b")
        await chat_room.call_leave(ROOM, "tab-a")
        assert await chat_room.call_peers(ROOM) == {}

    async def test_redis_going_away_never_raises(self, store: _Store) -> None:
        store.fail = True
        assert not await chat_room.call_join(ROOM, uuid4(), "tab")
        assert await chat_room.call_peers(ROOM) is None
        assert await chat_room.in_calls([ROOM]) == {}
        with patch.object(store, "hdel", AsyncMock(side_effect=ConnectionError("away"))):
            await chat_room.call_leave(ROOM, "tab")
        chat_room.configure(None)
        assert not await chat_room.call_join(ROOM, uuid4(), "tab")
        assert await chat_room.call_peers(ROOM) is None
        await chat_room.call_leave(ROOM, "tab")


@pytest.mark.security
async def test_a_relay_password_is_made_from_the_secret_and_never_is_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ice_servers() == []
    monkeypatch.setattr(settings, "ROOM_CALL_STUN_URLS", ["stun:stun.example.com"])
    monkeypatch.setattr(settings, "ROOM_CALL_TURN_URLS", ["turn:turn.example.com"])
    assert len(ice_servers()) == 1
    monkeypatch.setattr(settings, "ROOM_CALL_TURN_SECRET", "relay-secret")
    stun, turn = ice_servers()
    assert stun.credential is None
    assert turn.username is not None and turn.credential is not None
    expected = hmac.new(b"relay-secret", turn.username.encode(), hashlib.sha1).digest()
    assert turn.credential == base64.b64encode(expected).decode()


class TestAnAgentsPoll:
    async def test_the_tool_records_one_poll_and_its_name_is_held(self) -> None:
        tool = RoomPollTool()
        assert START_POLL in PLATFORM_TOOL_NAMES
        assert START_POLL in tool.toolset().tools
        assert "under your answer" in await tool._start("Lunch?", ["Pizza", "Sushi"])
        assert tool.asked is not None and tool.asked.options == ["Pizza", "Sushi"]
        assert "already carries" in await tool._start("Dinner?", ["Yes", "No"])
        assert tool.asked.question == "Lunch?"

    async def test_a_poll_nobody_could_answer_is_sent_back(self) -> None:
        with pytest.raises(ModelRetry):
            await RoomPollTool()._start("Lunch?", ["Pizza"])


class TestAddingToATurnSomebodyElseAsked:
    """Another member's words reach the agent through the turn's writer."""

    TOKEN = "a" * 32

    async def _add(self, session: AgentSession, **frame: Any) -> AsyncMock:
        note = AsyncMock(return_value=True)
        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.object(session, "_reads_a_room", AsyncMock(return_value=True)),
            patch.object(session, "_admit_room_post", AsyncMock(return_value=True)),
            patch.object(live_turn, "add_note", note),
        ):
            await session.handle_frame(
                {
                    "type": "steer",
                    "conversation_id": ROOM,
                    "turn_id": self.TOKEN,
                    "text": "Use euros",
                    **frame,
                }
            )
        return note

    async def test_it_carries_the_name_of_whoever_added_it(self) -> None:
        session = _session()
        session._room = ROOM
        session.user.full_name = "Ada\nLovelace"
        note = await self._add(session)
        assert note.await_args is not None
        _, token, owner, text = note.await_args.args
        added = agent_session._RoomNote.model_validate_json(text)
        assert (token, added.text) == (self.TOKEN, "Use euros")
        assert (added.sender.user_id, added.sender.name) == (session.user.id, "Ada\nLovelace")
        assert owner.user_id is None

    async def test_outside_the_room_it_goes_nowhere(self) -> None:
        session = _session()
        assert (await self._add(session)).await_count == 0
        session._room = ROOM
        assert (await self._add(session, turn_id="short")).await_count == 0

    async def test_a_turn_already_over_hands_the_words_back(self) -> None:
        session = _session()
        session._room = ROOM
        await self._add(session, text="x" * 200_000)
        assert _sent_events(session)[-1][0] == "steer_unapplied"

    async def test_whether_it_is_a_room_is_the_services_answer(self, db_context: MagicMock) -> None:
        session = _session()
        with patch.object(agent_session, "RoomService") as rooms:
            rooms.return_value.is_room = AsyncMock(return_value=True)
            assert await session._reads_a_room(ROOM)

    async def test_somebody_elses_late_note_is_not_handed_to_the_asker(self) -> None:
        session = _session()
        steering = SteeringInbox()
        steering.add("mine")
        steering.add("Ada: theirs")
        await session._end_live_turn(steering, None, stopped=False, from_room={"Ada: theirs"})
        assert _sent_events(session) == [("steer_unapplied", {"texts": ["mine"]})]


async def test_the_job_sends_the_post_it_names(monkeypatch: pytest.MonkeyPatch) -> None:
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=SimpleNamespace())
    context.__aexit__ = AsyncMock(return_value=False)
    send = AsyncMock()
    monkeypatch.setattr(room_tasks, "get_worker_db_context", lambda: context)
    monkeypatch.setattr(room_tasks, "RoomScheduleService", lambda _db: MagicMock(send=send))
    payload = SendRoomPost(post_id=uuid4())
    await room_tasks.send_room_post(payload)
    send.assert_awaited_once_with(payload.post_id)
