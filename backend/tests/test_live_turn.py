"""Coming back to a turn still being written: its frames kept, and followed from another socket.

Redis is an in-memory stand-in that keeps the order that matters - a frame is
on a subscriber's channel only if it was published after the subscription - so
the seam between the replayed trace and the live channel is tested as it runs.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.clients.redis import RedisClient
from app.core.exceptions import AuthenticationError, NotFoundError
from app.db.models.agent_run import RunStatus
from app.schemas.conversation import MessageReplyRef
from app.services import live_turn
from app.services.agent import PersistedPrompt
from app.services.agent_chat import OpenedRun
from app.services.agent_session import AgentSession
from tests.test_agent_session import (
    _CONVERSATION,
    _chat,
    _finished_turn,
    _message,
    _sent_events,
    _session,
)

pytestmark = pytest.mark.anyio

CONVERSATION = "7d8a3b5e-1111-4c2a-9b1e-2f3a4b5c6d7e"


class _PubSub:
    def __init__(self, store: _Store) -> None:
        self.store = store
        self.cursor = 0
        self.listening = False
        self.closed = False

    async def subscribe(self, channel: str) -> None:
        self.channel = channel
        self.cursor = len(self.store.published)
        if self.store.on_subscribe is not None:
            await self.store.on_subscribe()

    async def get_message(self, *, timeout: float) -> dict[str, Any] | None:
        """The next message on the channel; `None` for a quiet spell, once per `on_quiet`.

        With nothing published and no quiet spell set, the channel closes, as a
        connection that went away does.
        """
        assert timeout == live_turn.QUIET_SECONDS
        if not self.listening:
            self.listening = True
            if self.store.on_listen is not None:
                await self.store.on_listen()
        while self.cursor < len(self.store.published):
            channel, data = self.store.published[self.cursor]
            self.cursor += 1
            if channel == self.channel:
                return {"type": "message", "data": data}
        if self.store.on_quiet is not None:
            quiet, self.store.on_quiet = self.store.on_quiet, None
            await quiet()
            return None
        raise ConnectionError("the channel closed")

    async def aclose(self) -> None:
        self.closed = True


class _Pipe:
    def __init__(self, store: _Store) -> None:
        self.store = store
        self.ops: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: self.ops.append((name, args, kwargs))

    async def execute(self) -> list[Any]:
        if self.store.fail:
            raise ConnectionError("redis went away")
        if self.store.on_execute is not None:
            await self.store.on_execute()
        return [await getattr(self.store, name)(*args, **kwargs) for name, args, kwargs in self.ops]


class _Store:
    """Redis, in memory, as much of it as a turn's trace uses."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}
        self.expiries: dict[str, list[int]] = {}
        self.published: list[tuple[str, str]] = []
        self.on_subscribe: Callable[[], Any] | None = None
        self.on_listen: Callable[[], Any] | None = None
        self.on_quiet: Callable[[], Any] | None = None
        self.on_execute: Callable[[], Any] | None = None
        self.fail = False
        self.renewed = 0

    async def incr(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis went away")
        value = int(self.values.get(key, "0")) + 1
        self.values[key] = str(value)
        return value

    async def incrby(self, key: str, amount: int) -> int:
        value = int(self.values.get(key, "0")) + amount
        self.values[key] = str(value)
        return value

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        if self.fail:
            raise ConnectionError("redis went away")
        if key.endswith(":alive"):
            assert ex == live_turn.ALIVE_TTL_SECONDS
            self.renewed += 1
        self.values[key] = value

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def lrem(self, key: str, _count: int, value: str) -> int:
        if self.fail:
            raise ConnectionError("redis went away")
        kept = [item for item in self.lists.get(key, []) if item != value]
        removed = len(self.lists.get(key, [])) - len(kept)
        self.lists[key] = kept
        return removed

    async def delete(self, *keys: str) -> None:
        if self.fail:
            raise ConnectionError("redis went away")
        for key in keys:
            self.values.pop(key, None)
            self.lists.pop(key, None)

    async def exists(self, key: str) -> int:
        return int(key in self.values)

    async def rpush(self, key: str, value: str) -> None:
        self.lists.setdefault(key, []).append(value)

    async def lpop(self, key: str, count: int) -> list[str] | None:
        if self.fail:
            raise ConnectionError("redis went away")
        waiting = self.lists.get(key, [])
        self.lists[key] = waiting[count:]
        return waiting[:count] or None

    async def ltrim(self, key: str, start: int, _end: int) -> None:
        self.lists[key] = self.lists[key][start:]

    async def expire(self, key: str, ttl: int) -> None:
        self.expiries.setdefault(key, []).append(ttl)

    async def publish(self, channel: str, data: str) -> None:
        self.published.append((channel, data))

    def pipeline(self) -> _Pipe:
        return _Pipe(self)

    def pubsub(self, *, ignore_subscribe_messages: bool) -> _PubSub:
        assert ignore_subscribe_messages
        return _PubSub(self)

    async def list_range(self, key: str) -> list[str]:
        if self.fail:
            raise ConnectionError("redis went away")
        return list(self.lists.get(key, []))


@pytest.fixture(autouse=True)
def one_agent_per_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    """The turns here are one agent's: it is admitted and nobody else takes part."""
    service = MagicMock()
    service.admit = AsyncMock(
        side_effect=lambda **kwargs: [
            SimpleNamespace(
                id=agent_id,
                name="Agent",
                slug="agent",
                description=None,
                has_avatar=False,
                avatar_color=None,
            )
            for agent_id in dict.fromkeys(kwargs["agent_ids"])
        ]
    )
    service.others = AsyncMock(return_value=[])
    monkeypatch.setattr(
        "app.services.agent_session.ChatParticipantService", MagicMock(return_value=service)
    )


@pytest.fixture(autouse=True)
def not_a_room(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """The chats followed here are one person's, unless a test says it is a room."""
    room = AsyncMock(return_value=False)
    monkeypatch.setattr("app.services.agent_session.AgentSession._reads_a_room", room)
    return room


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Store]:
    store = _Store()
    monkeypatch.setattr(live_turn, "STOP_POLL_SECONDS", 0.005)
    client = MagicMock(spec=RedisClient)
    client.raw = store
    client.list_range = store.list_range
    live_turn.configure(client)
    yield store
    live_turn.configure(None)


async def _begin(conversation: str = CONVERSATION) -> live_turn.Turn:
    turn = await live_turn.begin(conversation)
    assert turn is not None
    return turn


async def _followed(conversation: str = CONVERSATION) -> list[tuple[str, Any]]:
    """The turn running now, followed as a socket in its room follows it."""
    token = await live_turn.live_token(conversation)
    if token is None:
        return []
    return [(frame["type"], frame["data"]) async for frame in live_turn.follow(conversation, token)]


class TestKeepingATurn:
    @pytest.mark.parametrize("stop_read_fails", [False, True])
    async def test_an_owned_trace_renews_its_marker_while_waiting_for_stop(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch, stop_read_fails: bool
    ) -> None:
        monkeypatch.setattr(live_turn, "ALIVE_EVERY_SECONDS", 0.005)
        owner = live_turn.TurnOwner(uuid4(), uuid4())
        turn = await live_turn.begin(CONVERSATION, owner=owner)
        assert turn is not None
        renewed = asyncio.Event()
        set_value = store.set

        async def observe_renewal(key: str, value: str, ex: int | None = None) -> None:
            await set_value(key, value, ex=ex)
            renewed.set()

        monkeypatch.setattr(store, "set", observe_renewal)
        if stop_read_fails:
            read = store.get

            async def fail_stop_read(key: str) -> str | None:
                if key == turn.key("stop"):
                    raise ConnectionError("Redis stop read failed")
                return await read(key)

            monkeypatch.setattr(store, "get", fail_stop_read)
        try:
            async with asyncio.timeout(1):
                await renewed.wait()
            assert await live_turn.may_stop(CONVERSATION, turn.token, owner)
        finally:
            await live_turn.end(turn)

    @pytest.mark.parametrize("outcome", ["stopped", "parked", "unknown"])
    async def test_condensed_saved_replay_keeps_only_known_outcome(
        self, store: _Store, outcome: str
    ) -> None:
        turn = await _begin()
        try:
            await live_turn.publish(turn, "message_saved", {})
            expected: dict[str, object] = {"conversation_id": CONVERSATION}
            if outcome == "stopped":
                await live_turn.end(turn, run_id="run-1", stopped=True)
                expected.update(run_id="run-1", stopped=True)
            elif outcome == "parked":
                await live_turn.end(turn, parked=True)
                expected["parked"] = True
            else:
                await live_turn.publish(turn, "complete", None)
            frames = [frame async for frame in live_turn.follow(CONVERSATION, turn.token)]
            assert [(frame["type"], frame["data"]) for frame in frames] == [
                (live_turn.END, expected)
            ]
        finally:
            await live_turn.end(turn)

    async def test_a_follower_gets_the_turn_from_its_start_to_its_end(self, store: _Store) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "model_request_start", {})
        await live_turn.publish(turn, "text_delta", {"index": 0, "content": "Hi"})
        await live_turn.end(turn)
        # Ended, so a new follower is told there is nothing to follow.
        assert await _followed() == []

    async def test_a_frame_for_the_person_who_asked_is_not_kept(self, store: _Store) -> None:
        turn = await _begin()
        for kind in live_turn.NOT_KEPT:
            await live_turn.publish(turn, kind, {})
        assert store.lists.get(turn.key("trace"), []) == []

    async def test_the_skills_a_turn_could_not_load_are_not_kept_for_other_readers(
        self, store: _Store
    ) -> None:
        """The names were checked against the person who asked, not whoever follows."""
        turn = await _begin()

        await live_turn.publish(
            turn, "skills_unavailable", {"skills": [{"name": "refunds", "reason": "deleted"}]}
        )

        assert store.lists.get(turn.key("trace"), []) == []

    async def test_a_parked_question_is_not_broadcast_to_other_conversation_readers(
        self, store: _Store
    ) -> None:
        """Only the run's person may answer; other readers recover its saved
        waiting step when the turn ends, rather than receiving its private card."""
        turn = await _begin()

        await live_turn.publish(
            turn,
            "user_question_required",
            {"run_id": str(uuid4()), "questions": [{"tool_call_id": "ask-1", "questions": []}]},
        )

        assert store.lists.get(turn.key("trace"), []) == []
        assert store.published == []

    async def test_a_browses_pictures_are_announced_and_never_kept(self, store: _Store) -> None:
        """A screenshot a twelfth of a second, kept, filled Redis on one long
        browse; a follower arriving mid-browse just gets the next one."""
        turn = await _begin()
        await live_turn.publish(turn, "browser_frame", {"image": "data:image/jpeg;base64,AAAA"})
        await live_turn.publish(
            turn, "text_delta", {"content": "x" * (live_turn.MAX_KEPT_BYTES + 1)}
        )
        await live_turn.publish(turn, "text_delta", {"content": "kept"})

        kept = [json.loads(raw) for raw in store.lists[turn.key("trace")]]
        assert [frame["data"].get("content") for frame in kept] == ["kept"]
        announced = [json.loads(data)["type"] for channel, data in store.published]
        assert announced == ["browser_frame", "text_delta", "text_delta"]

    async def test_a_new_turn_is_followed_from_its_own_fresh_trace(self, store: _Store) -> None:
        old = await _begin()
        await live_turn.publish(old, "text_delta", {"content": "old"})
        new = await _begin()
        await live_turn.publish(new, "text_delta", {"content": "new"})
        store.on_listen = lambda: live_turn.end(new)
        frames = await _followed()
        assert frames[0] == ("text_delta", {"content": "new"})
        assert [json.loads(raw)["seq"] for raw in store.lists[new.key("trace")]] == [1, 2]

    async def test_two_turns_in_one_conversation_keep_out_of_each_others_way(
        self, store: _Store
    ) -> None:
        """Two tabs, one conversation: the second turn neither wipes the first's
        trace, nor is ended by the first finishing while it is still running."""
        first = await _begin()
        await live_turn.publish(first, "text_delta", {"content": "first"})
        second = await _begin()
        await live_turn.publish(first, "text_delta", {"content": "still first"})
        await live_turn.end(first)

        assert await live_turn.live_token(CONVERSATION) is not None
        first_frames = [json.loads(raw) for raw in store.lists[first.key("trace")]]
        assert [frame["data"].get("content") for frame in first_frames[:2]] == [
            "first",
            "still first",
        ]
        await live_turn.publish(second, "text_delta", {"content": "second"})
        store.on_listen = lambda: live_turn.end(second)
        assert await _followed() == [
            ("text_delta", {"content": "second"}),
            (live_turn.END, {"conversation_id": CONVERSATION}),
        ]
        assert await live_turn.live_token(CONVERSATION) is None

    async def test_a_turn_still_writing_keeps_the_conversation_live(self, store: _Store) -> None:
        """Set only when a turn began, the list expired under a turn running past an
        hour; every frame renews it, and the frame that ends a turn does not."""
        turn = await _begin()
        live = f"turn:{CONVERSATION}:live"
        store.expiries.pop(live, None)

        await live_turn.publish(turn, "text_delta", {"content": "x"})
        assert store.expiries[live] == [live_turn.TTL_SECONDS]
        await live_turn.end(turn)
        assert store.expiries[live] == [live_turn.TTL_SECONDS]

    async def test_an_older_turn_still_running_is_followed_when_the_newer_ends(
        self, store: _Store
    ) -> None:
        """The newer turn finishing first took the conversation's one marker down,
        and the older answer, still being written, streamed to nobody."""
        older = await _begin()
        newer = await _begin()
        assert await live_turn.live_token(CONVERSATION) == newer.token

        await live_turn.end(newer)

        assert await live_turn.live_token(CONVERSATION) == older.token
        await live_turn.end(older)
        assert await live_turn.live_token(CONVERSATION) is None

    async def test_partial_tool_streams_keep_the_name_once_per_call(self, store: _Store) -> None:
        turn = await _begin()
        turn.run_id = uuid4()
        call = {"tool_name": "read", "tool_call_id": "a"}
        await live_turn.publish(turn, "part_start", {"part_type": "TextPart"})
        await live_turn.publish(turn, "part_start", call)
        await live_turn.publish(turn, "tool_call", call)
        await live_turn.publish(turn, "tool_call", {**call, "tool_call_id": "b"})
        await live_turn.publish(turn, "part_start", {"tool_name": "update", "tool_call_id": "c"})
        assert await live_turn.recent_steps(UUID(CONVERSATION), turn.run_id) == [
            "read",
            "read",
            "update",
        ]
        await live_turn.end(turn)

    @pytest.mark.security
    async def test_a_private_call_leaves_no_name_for_a_later_reader(self, store: _Store) -> None:
        turn = await _begin()
        turn.run_id = uuid4()
        hidden = {"tool_name": "look_up_account", "tool_call_id": "a", "ui_visibility": "private"}
        await live_turn.publish(turn, "part_start", hidden)
        await live_turn.publish(turn, "tool_call", hidden)
        await live_turn.publish(turn, "tool_call", {**hidden, "ui_visibility": "redacted"})
        assert await live_turn.recent_steps(UUID(CONVERSATION), turn.run_id) == ["look_up_account"]
        await live_turn.end(turn)

    async def test_only_recent_names_survive_loss_of_the_writer(self, store: _Store) -> None:
        turn = await _begin()
        turn.run_id = run_id = uuid4()
        for i in range(66):
            await live_turn.publish(
                turn, "tool_call", {"tool_name": f"tool_{i}", "args": {"q": "private"}}
            )
        await live_turn.publish(turn, "tool_result", {"content": "private"})
        await store.delete(turn.key("alive"))
        assert await live_turn.live_token(CONVERSATION) is None
        assert await live_turn.recent_steps(UUID(CONVERSATION), run_id) == [
            f"tool_{i}" for i in range(2, 66)
        ]
        assert await live_turn.recent_steps(uuid4(), run_id) == []
        assert await live_turn.recent_steps(UUID(CONVERSATION), uuid4()) == []
        await live_turn.end(turn)
        store.fail = True
        assert await live_turn.recent_steps(UUID(CONVERSATION), run_id) == []
        live_turn.configure(None)
        assert await live_turn.recent_steps(UUID(CONVERSATION), run_id) == []

    async def test_replay_batches_text_only_within_one_part(self, store: _Store) -> None:
        turn = await _begin()
        frames = [
            ("text_delta", {"index": 0, "content": "A"}),
            ("text_delta", {"index": 0, "content": "B"}),
            ("text_delta", {"index": 1, "content": "C"}),
            ("text_delta", {"index": 1, "content": "D", "other": 1}),
            ("tool_call", {"tool_name": "read"}),
            ("thinking_delta", {"index": 0, "content": "E"}),
            ("thinking_delta", {"index": 0, "content": "F"}),
            ("thinking_delta", {"index": 0, "content": "g" * 8192}),
        ]
        for kind, data in frames:
            await live_turn.publish(turn, kind, data)
        store.on_listen = lambda: live_turn.end(turn)
        assert await _followed() == [
            ("text_delta", {"index": 0, "content": "AB"}),
            *frames[2:5],
            ("thinking_delta", {"index": 0, "content": "EF"}),
            frames[-1],
            (live_turn.END, {"conversation_id": CONVERSATION}),
        ]

    async def test_the_seam_between_trace_and_channel_loses_and_repeats_nothing(
        self, store: _Store
    ) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})

        async def published_while_subscribing() -> None:
            # On both the trace and the channel: read once, from the trace.
            await live_turn.publish(turn, "text_delta", {"content": "2"})

        async def published_after_the_trace_was_read() -> None:
            await live_turn.publish(turn, "text_delta", {"content": "3"})
            await live_turn.end(turn)

        store.on_subscribe = published_while_subscribing
        store.on_listen = published_after_the_trace_was_read

        frames = await _followed()

        assert [data.get("content") for kind, data in frames if kind == "text_delta"] == [
            "1",
            "2",
            "3",
        ]
        assert frames[-1] == (live_turn.END, {"conversation_id": CONVERSATION})

    async def test_a_writer_that_died_without_a_terminal_frame_is_not_waited_on(
        self, store: _Store
    ) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "partial"})
        if turn.beat is not None:
            turn.beat.cancel()
            await asyncio.gather(turn.beat, return_exceptions=True)
            turn.beat = None
        await store.delete(turn.key("alive"))

        frames = [frame async for frame in live_turn.follow(CONVERSATION, turn.token)]
        assert [(frame["type"], frame["data"]) for frame in frames] == [
            ("text_delta", {"content": "partial"})
        ]
        assert await live_turn.live_token(CONVERSATION) is None

    async def test_a_trace_ended_while_subscribing_is_refetched_without_replay(
        self, store: _Store
    ) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})

        await live_turn.publish(turn, "message_saved", {"message_id": "saved"})

        async def ended_while_subscribing() -> None:
            await live_turn.end(turn)

        store.on_subscribe = ended_while_subscribing
        assert [kind for kind, _ in await _followed()] == [live_turn.END]

    async def test_a_completed_trace_is_refetched_without_replaying_its_answer(
        self, store: _Store
    ) -> None:
        turn = await _begin()
        try:
            await live_turn.publish(turn, "model_request_start", {})
            await live_turn.publish(turn, "text_delta", {"content": "Already answered"})
            await live_turn.publish(turn, "message_saved", {"message_id": "saved"})
            run_id = str(uuid4())
            data = {"conversation_id": CONVERSATION, "run_id": run_id}
            await live_turn.publish(turn, "complete", data)
            assert await _followed() == [(live_turn.END, data)]
            assert await live_turn.live_token(CONVERSATION) is None
            await live_turn.end(turn, run_id=run_id)
            assert [
                (frame["type"], frame["data"])
                async for frame in live_turn.follow(CONVERSATION, turn.token)
            ] == [(live_turn.END, data)]
        finally:
            await live_turn.end(turn)

    @pytest.mark.parametrize("terminal", ["error", "complete"])
    async def test_an_unsaved_outcome_remains_available_to_a_follower(
        self, store: _Store, terminal: str
    ) -> None:
        turn = await _begin()
        try:
            await live_turn.publish(turn, "text_delta", {"content": "Not yet saved"})
            await live_turn.publish(turn, terminal, {"message": "The request was refused"})

            async def end_after_subscribing() -> None:
                await live_turn.end(turn)

            store.on_subscribe = end_after_subscribing
            frames = await _followed()
            assert [kind for kind, _ in frames] == ["text_delta", terminal, live_turn.END]
            assert frames[0][1]["content"] == "Not yet saved"
        finally:
            await live_turn.end(turn)

    async def test_a_channel_that_closes_ends_the_follow(self, store: _Store) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})
        assert [kind for kind, _ in await _followed()] == ["text_delta"]

    async def test_what_is_not_a_frame_is_skipped(self, store: _Store) -> None:
        turn = await _begin()
        await store.rpush(turn.key("trace"), "not json")
        await store.rpush(turn.key("trace"), json.dumps({"type": "x"}))

        async def broken_then_ended() -> None:
            await store.publish(turn.key("events"), "[1]")
            await live_turn.end(turn)

        store.on_listen = broken_then_ended
        assert [kind for kind, _ in await _followed()] == [live_turn.END]

    async def test_redis_failing_never_fails_the_turn(self, store: _Store) -> None:
        store.fail = True
        # Refused at the start: the turn runs unwatched.
        assert await live_turn.begin(CONVERSATION) is None
        # Refused part-way through: frames are dropped, nothing is raised.
        turn = live_turn.Turn(CONVERSATION, "t-1")
        await live_turn.publish(turn, "text_delta", {"content": "x"})
        await live_turn.end(turn)
        assert store.lists == {}

    async def test_redis_away_reads_as_nothing_running_rather_than_failing(
        self, store: _Store
    ) -> None:
        """An attach on a socket must not take the socket down with Redis."""
        store.fail = True
        with (
            patch.object(store, "exists", AsyncMock(side_effect=ConnectionError("gone"))),
            patch.object(store, "get", AsyncMock(side_effect=ConnectionError("gone"))),
        ):
            assert await live_turn.live_token(CONVERSATION) is None
            assert await _followed() == []

    async def test_redis_going_away_mid_follow_ends_it_quietly(self, store: _Store) -> None:
        """Raised out of the follow, it killed the follower before it could say
        the turn was over, and the reader's chat kept spinning until a reload."""
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})

        async def gone() -> None:
            raise ConnectionError("Redis went away")

        store.on_listen = gone
        assert [kind for kind, _ in await _followed()] == ["text_delta"]

    async def test_a_follower_of_a_writer_that_died_is_told_the_turn_is_over(
        self, store: _Store
    ) -> None:
        """The writing process killed mid-turn never ends its trace: the follower
        hears nothing, finds the writer's `alive` key gone, and stops - and the
        turn is forgotten, so nobody arriving later is sent to follow it."""
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})
        assert turn.beat is not None
        turn.beat.cancel()

        async def the_key_expires() -> None:
            await store.delete(turn.key("alive"))

        store.on_quiet = the_key_expires
        token = await live_turn.live_token(CONVERSATION)
        assert token == turn.token
        frames = [frame["type"] async for frame in live_turn.follow(CONVERSATION, token)]

        assert frames == ["text_delta"]
        assert await live_turn.live_token(CONVERSATION) is None

    async def test_a_dead_newer_writer_does_not_hide_an_older_live_turn(
        self, store: _Store
    ) -> None:
        older = await _begin()
        newer = await _begin()
        assert newer.beat is not None
        newer.beat.cancel()
        await store.delete(newer.key("alive"))
        try:
            assert await live_turn.live_token(CONVERSATION) == older.token
            assert newer.token not in store.lists[f"turn:{CONVERSATION}:live"]
        finally:
            await live_turn.end(older)
            await live_turn.end(newer)

    async def test_a_turn_found_with_its_writer_gone_is_not_waited_on(self, store: _Store) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})
        assert turn.beat is not None
        turn.beat.cancel()
        await store.delete(turn.key("alive"))

        assert await _followed() == []
        assert await live_turn.live_token(CONVERSATION) is None

    async def test_an_ended_turn_left_listed_is_taken_off_when_its_writer_is_checked(
        self, store: _Store
    ) -> None:
        """`end` timing out on its removal but keeping its end left the turn listed,
        and the newer ended turn hid an older one still being written."""
        older = await _begin()
        newer = await _begin()
        with patch.object(store, "lrem", side_effect=ConnectionError("timed out")):
            await live_turn.end(newer)
        assert await live_turn.live_token(CONVERSATION) == older.token
        assert newer.token not in store.lists[f"turn:{CONVERSATION}:live"]
        assert await live_turn.live_token(CONVERSATION) == older.token
        await live_turn.end(older)

    async def test_a_quiet_writer_still_there_is_waited_on(self, store: _Store) -> None:
        """A long tool call sends nothing for minutes; its writer is alive, so the
        follower keeps listening through the quiet and gets what comes after."""
        turn = await _begin()

        async def more_after_a_while() -> None:
            await live_turn.publish(turn, "text_delta", {"content": "later"})

        store.on_quiet = more_after_a_while
        assert await _followed() == [("text_delta", {"content": "later"})]
        await live_turn.end(turn)

    async def test_a_writer_says_it_is_alive_until_its_turn_ends(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(live_turn, "ALIVE_EVERY_SECONDS", 0)
        turn = await _begin()
        renewed = store.renewed
        for _ in range(3):
            await asyncio.sleep(0)
        assert store.renewed > renewed

        await live_turn.end(turn)

        assert turn.beat is None
        assert not await store.exists(turn.key("alive"))
        settled = store.renewed
        await asyncio.sleep(0)
        assert store.renewed == settled

    async def test_a_beat_redis_refused_is_tried_again_at_the_next(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(live_turn, "ALIVE_EVERY_SECONDS", 0)
        turn = await _begin()
        store.fail = True
        for _ in range(3):
            await asyncio.sleep(0)
        store.fail = False
        for _ in range(3):
            await asyncio.sleep(0)
        assert store.renewed > 1
        await live_turn.end(turn)

    async def test_a_long_turn_keeps_its_start_and_its_end_within_the_ceiling(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each frame was bounded and the trace was not: one long turn grew a
        Redis list until it expired. Past the ceiling the frames are still
        announced; the trace keeps what it had, and the frame that ends it."""
        monkeypatch.setattr(live_turn, "MAX_TRACE_BYTES", 300)
        turn = await _begin()
        for index in range(10):
            await live_turn.publish(turn, "text_delta", {"content": f"{index}" * 20})
        await live_turn.end(turn)

        kept = [json.loads(raw) for raw in store.lists[turn.key("trace")]]
        assert 0 < len(kept) < 11
        assert kept[-1]["type"] == live_turn.END
        assert [frame["seq"] for frame in kept[:-1]] == list(range(1, len(kept)))
        announced = [json.loads(data)["type"] for _, data in store.published]
        assert announced.count("text_delta") == 10

    async def test_frames_published_at_once_are_kept_in_the_order_numbered(
        self, store: _Store
    ) -> None:
        """A delegate's frames and the parent's arrive together; each frame is
        numbered, then appended, and another publisher between the two put a
        later number ahead of an earlier one in the trace."""
        turn = await _begin()
        held = asyncio.Event()
        release = asyncio.Event()

        async def hold_the_first_append() -> None:
            if not held.is_set():
                held.set()
                await release.wait()

        store.on_execute = hold_the_first_append
        first = asyncio.create_task(live_turn.publish(turn, "text_delta", {"content": "a"}))
        await held.wait()
        second = asyncio.create_task(live_turn.publish(turn, "text_delta", {"content": "b"}))
        await asyncio.sleep(0)
        # The second waits for the first: nothing numbered yet beyond the first.
        assert store.values.get(turn.key("seq")) is None
        release.set()
        await asyncio.gather(first, second)
        store.on_execute = None
        await live_turn.end(turn)

        kept = [json.loads(raw) for raw in store.lists[turn.key("trace")]]
        assert [(frame["seq"], frame["data"].get("content")) for frame in kept[:2]] == [
            (1, "a"),
            (2, "b"),
        ]

    async def test_a_redis_that_stops_answering_is_given_up_on(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No socket timeout of its own: a Redis that took the connection and never
        answered held the turn's every frame until the kernel gave up on it."""
        monkeypatch.setattr(live_turn.redis_view, "TIMEOUT_SECONDS", 0.01)
        turn = await _begin()
        store.on_execute = asyncio.Event().wait

        await live_turn.publish(turn, "text_delta", {"content": "x"})

        store.on_execute = None
        assert store.lists.get(turn.key("trace"), []) == []
        await live_turn.end(turn)

    async def test_without_redis_nothing_is_kept_or_followed(self) -> None:
        live_turn.configure(None)
        assert await live_turn.begin(CONVERSATION) is None
        turn = live_turn.Turn(CONVERSATION, "t-1")
        await live_turn.publish(turn, "text_delta", {})
        await live_turn.end(turn)
        assert await live_turn.live_token(CONVERSATION) is None
        assert await _followed() == []
        assert [frame async for frame in live_turn.follow(CONVERSATION, "t-1")] == []


class TestFollowingFromAnotherSocket:
    @staticmethod
    def _readable(*, found: bool = True) -> Any:
        conversations = MagicMock()
        conversations.get_conversation = AsyncMock(
            side_effect=None if found else NotFoundError(message="Conversation not found")
        )
        return patch("app.services.agent_session.ConversationService", return_value=conversations)

    @staticmethod
    def _db() -> Any:
        context = patch("app.services.agent_session.get_db_context")
        return context

    async def _attach(self, session: Any, conversation: object, *, found: bool = True) -> None:
        with self._readable(found=found), self._db() as db_context:
            db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_context.return_value.__aexit__ = AsyncMock(return_value=False)
            await session.handle_frame({"type": "attach", "conversation_id": conversation})
        if session._follower is not None:
            await session._follower

    async def test_a_person_who_comes_back_gets_the_turn_so_far_and_its_end(
        self, store: _Store
    ) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "model_request_start", {})
        await live_turn.publish(turn, "text_delta", {"index": 0, "content": "Reading"})
        store.on_listen = lambda: live_turn.end(turn)
        session = _session()

        await self._attach(session, CONVERSATION)

        assert _sent_events(session) == [
            ("turn_attached", {"conversation_id": CONVERSATION}),
            ("model_request_start", {}),
            ("text_delta", {"index": 0, "content": "Reading"}),
            (live_turn.END, {"conversation_id": CONVERSATION}),
        ]

    @pytest.mark.parametrize(
        "status,lost_redis_reply",
        [
            (RunStatus.CANCELLED, False),
            (RunStatus.CANCELLED, True),
            (RunStatus.COMPLETED, False),
            (RunStatus.AWAITING_ANSWER, False),
            (None, False),
            ("unavailable", False),
        ],
    )
    async def test_reloaded_owner_stops_the_original_socket_turn(
        self,
        store: _Store,
        monkeypatch: pytest.MonkeyPatch,
        status: RunStatus | str | None,
        lost_redis_reply: bool,
    ) -> None:
        original = _session()
        original.organization_id = uuid4()
        reloaded = _session()
        reloaded.user = original.user
        reloaded.organization_id = original.organization_id
        running = asyncio.Event()
        attached = asyncio.Event()
        read_more = asyncio.Event()
        run_id = uuid4()

        async def slow_model(**kwargs: Any) -> None:
            kwargs["on_run_open"](OpenedRun(run_id, "model", uuid4()))
            running.set()
            await asyncio.Event().wait()

        async def follow_live() -> None:
            attached.set()
            await read_more.wait()

        if lost_redis_reply:
            read_stop = store.get

            async def read_then_disconnect(key: str) -> str | None:
                value = await read_stop(key)
                if key.endswith(":stop") and value is not None:
                    monkeypatch.setattr(store, "get", read_stop)
                    raise ConnectionError("Redis connection closed after reading the stop request")
                return value

            monkeypatch.setattr(store, "get", read_then_disconnect)

        store.on_listen = follow_live
        async with asyncio.timeout(3):
            saved = AsyncMock(
                return_value=MagicMock(status=status) if status is not None else None,
                side_effect=RuntimeError("database unavailable")
                if status == "unavailable"
                else None,
            )
            with (
                _chat(AsyncMock(side_effect=slow_model)),
                patch(
                    "app.services.agent_session.member_repo.get",
                    AsyncMock(return_value=SimpleNamespace(role="member")),
                ) as membership,
                patch("app.services.agent_session.agent_run_repo.get_run", saved),
            ):
                await original.handle_frame(_message())
                await running.wait()
                writer = original._turn_task
                assert writer is not None
                shutdown = asyncio.create_task(original.shutdown())
                try:
                    await reloaded.handle_frame(
                        {"type": "attach", "conversation_id": _CONVERSATION}
                    )
                    await attached.wait()
                    (payload,) = [
                        data for kind, data in _sent_events(reloaded) if kind == "turn_attached"
                    ]
                    assert payload["conversation_id"] == _CONVERSATION
                    assert payload["turn_id"] == await live_turn.live_token(_CONVERSATION)

                    await reloaded.handle_frame({"type": "stop", **payload})
                    assert membership.await_count == 1
                    assert membership.await_args.kwargs == {
                        "organization_id": reloaded.organization_id,
                        "user_id": reloaded.user.id,
                    }
                    await shutdown
                    read_more.set()
                    follower = reloaded._follower
                    assert follower is not None
                    await follower
                finally:
                    read_more.set()
                    await reloaded.shutdown()
                    if not shutdown.done():
                        shutdown.cancel()
                        await asyncio.gather(shutdown, return_exceptions=True)

        assert writer.cancelled()
        expected: dict[str, object] = {"conversation_id": _CONVERSATION}
        if status in (RunStatus.COMPLETED, RunStatus.CANCELLED):
            expected["run_id"] = str(run_id)
        if status is RunStatus.CANCELLED:
            expected.update(turn_id=payload["turn_id"], stopped=True)
        assert _sent_events(reloaded)[-1] == (live_turn.END, expected)
        assert await live_turn.live_token(_CONVERSATION) is None

    async def test_malformed_targeted_stop_never_cancels_the_socket_writer(self) -> None:
        session = _session()
        writer = asyncio.get_running_loop().create_future()
        session._turn_task = writer
        await session.handle_frame(
            {"type": "stop", "conversation_id": CONVERSATION, "turn_id": "invalid"}
        )
        assert not writer.done()
        writer.cancel()

    async def test_a_second_stop_does_not_interrupt_the_writers_cleanup(
        self, store: _Store
    ) -> None:
        session = _session()
        started = asyncio.Future[live_turn.Turn]()
        cleaning = asyncio.Event()
        finish = asyncio.Event()

        async def write() -> None:
            turn = await live_turn.begin(CONVERSATION, owner=session._turn_owner())
            assert turn is not None
            started.set_result(turn)
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                try:
                    await finish.wait()
                finally:
                    await live_turn.end(turn)

        async with asyncio.TaskGroup() as group, asyncio.timeout(3):
            writer = group.create_task(write())
            session._turn_task = writer
            turn = await started
            first_stop = group.create_task(session.handle_frame({"type": "stop"}))
            await cleaning.wait()
            assert await live_turn.request_stop(CONVERSATION, turn.token, session._turn_owner())
            beat = turn.beat
            assert beat is not None
            await beat
            second_stop = group.create_task(session.handle_frame({"type": "stop"}))
            await asyncio.sleep(0)
            assert writer.cancelling() == 1
            finish.set()
            await first_stop
            await second_stop

    @pytest.mark.parametrize("failure", ["lookup", "enqueue"])
    async def test_redis_failure_refuses_stop(self, store: _Store, failure: str) -> None:
        owner = live_turn.TurnOwner(uuid4(), uuid4())
        turn = await live_turn.begin(CONVERSATION, owner=owner)
        assert turn is not None
        error = ConnectionError("Redis went away")
        try:
            if failure == "lookup":
                with patch.object(store, "get", AsyncMock(side_effect=error)):
                    assert not await live_turn.request_stop(CONVERSATION, turn.token, owner)
            else:
                store.fail = True
                assert not await live_turn.request_stop(CONVERSATION, turn.token, owner)
            assert await store.get(turn.key("stop")) is None
        finally:
            store.fail = False
            await live_turn.end(turn)

    async def test_any_member_stops_a_rooms_turn_and_adds_to_it(
        self, store: _Store, not_a_room: AsyncMock
    ) -> None:
        not_a_room.return_value = True
        writer, member = _session(), _session()
        member.organization_id = writer.organization_id
        member._room = CONVERSATION
        heard: asyncio.Queue[str] = asyncio.Queue()
        started: asyncio.Queue[live_turn.Turn] = asyncio.Queue()

        async def write() -> None:
            turn = await live_turn.begin(CONVERSATION, owner=writer._turn_owner(in_room=True))
            assert turn is not None
            turn.hear = heard.put_nowait
            started.put_nowait(turn)
            try:
                await asyncio.Event().wait()
            finally:
                await live_turn.end(turn)

        writing = asyncio.create_task(write())
        async with asyncio.timeout(3):
            turn = await started.get()
            frame = {"conversation_id": CONVERSATION, "turn_id": turn.token}
            admitted = AsyncMock(return_value=True)
            with (
                patch.object(member, "_still_reads", admitted),
                patch.object(member, "_admit_room_post", admitted),
            ):
                await member.handle_frame({"type": "steer", "text": "In euros", **frame})
                assert (await heard.get()).endswith("\nIn euros")
                await member.handle_frame({"type": "stop", **frame})
            with pytest.raises(asyncio.CancelledError):
                await writing
        assert _sent_events(member) == []
        assert store.lists.get(turn.key("notes")) is None

    async def test_a_note_for_no_turn_or_without_redis_is_refused(self, store: _Store) -> None:
        owner = live_turn.TurnOwner(uuid4(), None)
        assert not await live_turn.add_note(CONVERSATION, "a" * 32, owner, "x")
        turn = await live_turn.begin(CONVERSATION, owner=owner)
        assert turn is not None
        turn.hear = lambda _note: None
        store.fail = True
        await live_turn._hear_notes(turn)
        with patch.object(store, "pipeline", side_effect=ConnectionError("away")):
            assert not await live_turn.add_note(CONVERSATION, turn.token, owner, "x")
        store.fail = False
        await live_turn.end(turn)

    @pytest.mark.parametrize("denial", ["reader", "other_tenant", "revoked", "stale", "other_room"])
    async def test_only_the_current_owner_can_stop_the_exact_turn(
        self, store: _Store, denial: str
    ) -> None:
        writer = _session()
        reader = _session()
        if denial != "reader":
            reader.user = writer.user
        if denial != "other_tenant":
            reader.organization_id = writer.organization_id
        reader._room = _CONVERSATION if denial == "other_room" else CONVERSATION
        turn = await live_turn.begin(CONVERSATION, owner=writer._turn_owner())
        assert turn is not None
        token = uuid4().hex if denial == "stale" else turn.token
        try:
            with patch.object(reader, "_still_reads", AsyncMock(return_value=denial != "revoked")):
                await reader.handle_frame(
                    {"type": "stop", "conversation_id": CONVERSATION, "turn_id": token}
                )
            assert _sent_events(reader) == [
                ("turn_stop_failed", {"conversation_id": CONVERSATION, "turn_id": token})
            ]
            assert await store.get(turn.key("stop")) is None
            assert turn.beat is not None and not turn.beat.done()
        finally:
            await live_turn.end(turn)

    @pytest.mark.parametrize("conversation", [None, "not-a-uuid", 7])
    async def test_nothing_to_follow_is_answered_with_nothing(
        self, store: _Store, conversation: object
    ) -> None:
        session = _session()
        await self._attach(session, conversation)
        assert _sent_events(session) == []

    async def test_a_conversation_with_no_turn_running_is_answered_with_nothing(
        self, store: _Store
    ) -> None:
        session = _session()
        await self._attach(session, CONVERSATION)
        assert _sent_events(session) == []

    async def test_a_conversation_the_person_may_not_read_is_answered_with_nothing(
        self, store: _Store
    ) -> None:
        await _begin()
        session = _session()
        await self._attach(session, CONVERSATION, found=False)
        assert _sent_events(session) == []

    async def test_a_turn_that_ends_before_the_subscription_is_still_said_to_end(
        self, store: _Store
    ) -> None:
        await _begin()
        session = _session()
        with patch.object(live_turn, "follow", side_effect=lambda _c, _t: _nothing()):
            await self._attach(session, CONVERSATION)
        assert [kind for kind, _ in _sent_events(session)] == ["turn_attached", live_turn.END]

    async def test_a_socket_gone_mid_replay_stops_forwarding(self, store: _Store) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "1"})
        await live_turn.publish(turn, "text_delta", {"content": "2"})
        session = _session()
        session.websocket.send_json = AsyncMock(side_effect=[None, RuntimeError("closed")])
        await self._attach(session, CONVERSATION)
        assert session.websocket.send_json.await_count == 2

    async def test_asking_something_or_leaving_stops_following(self, store: _Store) -> None:
        await _begin()
        session = _session()
        hold = asyncio.Event()

        async def waiting(_conversation: str, _token: str) -> AsyncIterator[dict[str, Any]]:
            await hold.wait()
            yield {"seq": 1, "type": "text_delta", "data": {}}

        with (
            patch.object(live_turn, "follow", side_effect=waiting),
            self._readable(),
            self._db() as db_context,
        ):
            db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_context.return_value.__aexit__ = AsyncMock(return_value=False)
            await session.handle_frame({"type": "attach", "conversation_id": CONVERSATION})
            follower = session._follower
            assert follower is not None
            await session.shutdown()
            await asyncio.sleep(0)
        assert follower.cancelled()
        assert session._follower is None

    async def test_a_stopped_follower_has_wound_down_before_anything_else_happens(
        self, store: _Store
    ) -> None:
        """Cancelled and not awaited, the follower's `finally` - closing its
        subscription - ran after the next room was joined and its turn followed."""
        await _begin()
        session = _session()
        started = asyncio.Event()
        unwound: list[str] = []

        async def waiting(_conversation: str, _token: str) -> AsyncIterator[dict[str, Any]]:
            try:
                started.set()
                await asyncio.Event().wait()
                yield {"seq": 1, "type": "text_delta", "data": {}}
            finally:
                unwound.append("subscription closed")

        with (
            patch.object(live_turn, "follow", side_effect=waiting),
            self._readable(),
            self._db() as db_context,
        ):
            db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_context.return_value.__aexit__ = AsyncMock(return_value=False)
            await session.handle_frame({"type": "attach", "conversation_id": CONVERSATION})
            await started.wait()
            await session.handle_frame({"type": "unfollow"})

            assert unwound == ["subscription closed"]
            await session.shutdown()

    async def test_a_reply_reaches_the_teammates_with_its_quote(self, store: _Store) -> None:
        """ "Yes, do that" means nothing without the message it answers, and a
        follower has no transcript to read it from until the turn ends."""
        session = _session()
        quote = MessageReplyRef(message_id=uuid4(), role="assistant", excerpt="Plan: A, B")
        with _chat(AsyncMock(return_value=_finished_turn())) as chat:
            chat.prompt.return_value = PersistedPrompt(
                conversation_id=_CONVERSATION, newly_created=False, reply=quote
            )
            await session.process_message(
                {**_message("yes, do that"), "client_message_id": "local-prompt"}
            )
            assert chat.prompt.await_args.kwargs["client_message_id"] == "local-prompt"

        (trace,) = [
            key
            for key in store.lists
            if key.startswith(f"turn:{_CONVERSATION}:") and key.endswith(":trace")
        ]
        prompt = json.loads(store.lists[trace][0])["data"]
        assert prompt["reply_to"]["excerpt"] == "Plan: A, B"
        assert prompt["client_message_id"] == "local-prompt"

    @pytest.mark.parametrize("stage", ["_enter_room", "publish", "turn_begun"])
    async def test_cancelling_before_the_model_still_ends_the_trace(
        self, store: _Store, stage: str
    ) -> None:
        session = _session()
        begun: list[live_turn.Turn] = []

        async def cancelled(*_args: object, **_kwargs: object) -> None:
            assert session._live_turn is not None
            begun.append(session._live_turn)
            raise asyncio.CancelledError

        target = (
            patch.object(session, stage, side_effect=cancelled)
            if stage == "_enter_room"
            else patch(
                "app.services.agent_session."
                + ("live_turn.publish" if stage == "publish" else "chat_room.turn_begun"),
                side_effect=cancelled,
            )
        )
        try:
            with (
                _chat(AsyncMock(return_value=_finished_turn())),
                target,
                pytest.raises(asyncio.CancelledError),
            ):
                await session.process_message(_message())
            assert await live_turn.live_token(_CONVERSATION) is None
            assert session._live_turn is None
            assert begun[0].beat is None
        finally:
            for turn in begun:
                await live_turn.end(turn)
            await session.shutdown()

    async def test_a_turn_this_socket_writes_is_kept_for_whoever_comes_back(
        self, store: _Store
    ) -> None:
        session = _session()
        turn = _finished_turn()
        with _chat(AsyncMock(return_value=turn)):
            await session.process_message(_message())

        (trace,) = [
            key
            for key in store.lists
            if key.startswith(f"turn:{_CONVERSATION}:") and key.endswith(":trace")
        ]
        frames = [json.loads(raw) for raw in store.lists[trace]]
        kept = [frame["type"] for frame in frames]
        # Who asked, and which agent answers - what a follower draws the turn by.
        assert frames[0]["data"]["sender"]["name"] == "Kacper"
        assert frames[0]["data"]["agent_id"]
        assert frames[0]["data"]["reply_to"] is None
        # The question first: a follower in the room has no other way to see it.
        assert kept == ["turn_prompt", "message_saved", "complete", live_turn.END]
        assert frames[-1]["data"] == {"conversation_id": _CONVERSATION, "run_id": str(turn.run_id)}
        assert await live_turn.live_token(_CONVERSATION) is None


async def _nothing() -> AsyncIterator[dict[str, Any]]:
    return
    yield {}


class TestTheRoom:
    """Several people with one conversation open: who is here, and their turns."""

    @staticmethod
    def _room(
        *, here: list[Any] | None = None, events: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        async def heard(_conversation: str) -> AsyncIterator[dict[str, Any]]:
            for event in events or []:
                yield event

        return {
            "join": AsyncMock(),
            "leave": AsyncMock(),
            "present": AsyncMock(return_value=here or []),
            "events": heard,
        }

    async def _enter(self, session: Any, conversation: object, room: dict[str, Any], **kw):
        people = {person.id: person for person in kw.pop("people", [])}
        reads = kw.pop("reads", True)
        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=reads)),
            patch.multiple("app.services.agent_session.chat_room", **room),
            patch(
                "app.services.agent_session.conversation_repo.users_by_id",
                AsyncMock(return_value=people),
            ),
        ):
            await TestFollowingFromAnotherSocket()._attach(session, conversation, **kw)
            if session._room_task is not None:
                await asyncio.gather(session._room_task, return_exceptions=True)

    async def test_opening_a_chat_joins_its_room_and_says_who_is_here(self) -> None:
        session = _session()
        room = self._room(here=[session.user.id])

        await self._enter(session, CONVERSATION, room, people=[session.user])

        room["join"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)
        presence = [data for kind, data in _sent_events(session) if kind == "presence"]
        assert presence == [
            {
                "conversation_id": CONVERSATION,
                "people": [
                    {
                        "user_id": str(session.user.id),
                        "name": "Kacper",
                        "has_avatar": False,
                        "avatar_color": None,
                    }
                ],
            }
        ]

    async def test_alone_in_a_room_names_nobody_from_the_database(self) -> None:
        """The socket knows its own person; a query to name them was per room entry (#2248)."""
        session = _session()
        room = self._room(here=[session.user.id])
        looked_up = AsyncMock(return_value={})

        with patch("app.services.agent_session.conversation_repo.users_by_id", looked_up):
            await self._enter_without_people(session, CONVERSATION, room)

        looked_up.assert_not_awaited()
        (presence,) = [data for kind, data in _sent_events(session) if kind == "presence"]
        assert [person["user_id"] for person in presence["people"]] == [str(session.user.id)]

    async def test_with_others_in_the_room_only_they_are_looked_up(self) -> None:
        session = _session()
        anna = MagicMock(
            id=uuid4(), full_name="Anna", email="anna@acme.test", avatar_url=None, avatar_color=None
        )
        room = self._room(here=[session.user.id, anna.id])
        looked_up = AsyncMock(return_value={anna.id: anna})

        with patch("app.services.agent_session.conversation_repo.users_by_id", looked_up):
            await self._enter_without_people(session, CONVERSATION, room)

        assert list(looked_up.await_args.args[1]) == [anna.id]
        (presence,) = [data for kind, data in _sent_events(session) if kind == "presence"]
        assert {person["name"] for person in presence["people"]} == {"Anna", "Kacper"}

    async def _enter_without_people(self, session: Any, conversation: object, room: dict[str, Any]):
        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.multiple("app.services.agent_session.chat_room", **room),
        ):
            await TestFollowingFromAnotherSocket()._attach(session, conversation)
            if session._room_task is not None:
                await asyncio.gather(session._room_task, return_exceptions=True)

    async def test_somebody_else_typing_is_said_and_this_persons_own_is_not(self) -> None:
        """Like a messenger's "Anna is typing": the others hear it, the typist does
        not hear their own, and an id that is not one is dropped."""
        session = _session()
        anna = MagicMock(
            id=uuid4(), full_name="Anna", email="anna@acme.test", avatar_url=None, avatar_color=None
        )
        room = self._room(
            events=[
                {"type": "typing", "by": str(anna.id)},
                {"type": "typing", "by": str(session.user.id)},
                {"type": "typing", "by": "not-an-id"},
                {"type": "typing", "by": str(uuid4())},
            ]
        )

        await self._enter(session, CONVERSATION, room, people=[anna])

        typing = [data for kind, data in _sent_events(session) if kind == "typing"]
        assert [entry["person"]["name"] for entry in typing] == ["Anna"]
        assert typing[0]["conversation_id"] == CONVERSATION

    async def test_a_room_whose_redis_went_away_is_listened_to_again(self, monkeypatch) -> None:
        """Left to end, the socket stayed open but deaf - no presence, no typing, no
        teammate's turn - and uncounted, until a reload."""
        monkeypatch.setattr("app.services.agent_session.ROOM_RETRY_SECONDS", 0)
        session = _session()
        anna = MagicMock(
            id=uuid4(), full_name="Anna", email="anna@acme.test", avatar_url=None, avatar_color=None
        )
        calls = 0

        async def heard(_conversation: str) -> AsyncIterator[dict[str, Any]]:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ConnectionError("Redis went away")
            yield {"type": "typing", "by": str(anna.id)}

        room = self._room()
        room["events"] = heard
        await self._enter(session, CONVERSATION, room, people=[anna])

        typing = [data for kind, data in _sent_events(session) if kind == "typing"]
        assert [entry["person"]["name"] for entry in typing] == ["Anna"]
        # Back in the room's count, as on entering it.
        assert room["join"].await_count == 2

    async def test_access_lost_while_redis_was_away_keeps_the_socket_out(self, monkeypatch) -> None:
        """Rejoining shows who is here at once, so it is asked again first."""
        monkeypatch.setattr("app.services.agent_session.ROOM_RETRY_SECONDS", 0)
        session = _session()

        async def gone(_conversation: str) -> AsyncIterator[dict[str, Any]]:
            raise ConnectionError("Redis went away")
            yield {}

        room = self._room()
        room["events"] = gone
        await self._enter(session, CONVERSATION, room, reads=False)

        assert room["join"].await_count == 1
        room["leave"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)
        assert session._room is None

    async def test_a_typing_frame_reaches_only_the_room_this_socket_is_in(self) -> None:
        session = _session()
        with patch("app.services.agent_session.chat_room.typing", AsyncMock()) as typed:
            await session.handle_frame({"type": "typing"})
            typed.assert_not_awaited()
            session._room = CONVERSATION
            await session.handle_frame({"type": "typing"})
        typed.assert_awaited_once_with(CONVERSATION, session.user.id)

    async def test_typing_in_a_thread_and_private_removal(self) -> None:
        session = _session()
        session._room = CONVERSATION
        root = uuid4()
        with patch("app.services.agent_session.chat_room.typing", AsyncMock()) as typed:
            await session.handle_frame({"type": "typing", "thread_id": "wrong"})
            session._typed_at = 0
            await session.handle_frame({"type": "typing", "thread_id": str(root)})
        typed.assert_awaited_once_with(CONVERSATION, session.user.id, root)
        room = self._room(
            events=[
                {"type": "room_removed", "reader": str(uuid4()), "message_ids": ["other"]},
                {"type": "room_removed", "reader": str(session.user.id), "message_ids": ["mine"]},
                {"type": "room_removed", "reader": None, "message_ids": ["everyone"]},
                {"type": "room_reactions", "message_id": str(root)},
            ]
        )
        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.multiple("app.services.agent_session.chat_room", **room),
            patch(
                "app.services.agent_session.reactions_by_message", AsyncMock(return_value={})
            ) as grouped,
        ):
            await session._hear_room(CONVERSATION)
        grouped.assert_awaited_once()
        assert grouped.await_args.args[1:] == ([root], session.user.id)
        assert [
            data["message_ids"] for kind, data in _sent_events(session) if kind == "room_removed"
        ] == [["mine"], ["everyone"]]
        assert [
            data["reactions"] for kind, data in _sent_events(session) if kind == "room_reactions"
        ] == [[]]

    async def test_a_stream_of_typing_frames_is_announced_once_a_while(self) -> None:
        """A client sending a frame per keystroke - or a loop - cannot make the
        room look up who is typing any faster than the console would."""
        session = _session()
        session._room = CONVERSATION
        clock = iter([100.0, 100.5, 101.9, 102.1])
        with (
            patch("app.services.agent_session.time.monotonic", lambda: next(clock)),
            patch("app.services.agent_session.chat_room.typing", AsyncMock()) as typed,
        ):
            for _ in range(4):
                await session.handle_frame({"type": "typing"})
        assert typed.await_count == 2

    async def test_a_turn_somebody_else_began_is_followed(self, store: _Store) -> None:
        turn = await _begin()
        await live_turn.publish(turn, "turn_prompt", {"content": "Anna asks"})
        store.on_listen = lambda: live_turn.end(turn)
        session = _session()
        # Nothing running when the chat is opened: the turn begins while it is open.
        # Heard twice - two tabs announcing - and followed once.
        begun = {"type": "turn_begun", "by": "anna"}
        room = self._room(events=[{"type": "presence"}, begun, begun])
        # Asked on opening, on the first announcement, and once the turn ends.
        with patch.object(live_turn, "live_token", AsyncMock(side_effect=[None, turn.token, None])):
            await self._enter(session, CONVERSATION, room)
        if session._follower is not None:
            await session._follower

        kinds = [kind for kind, _ in _sent_events(session)]
        assert kinds[:2] == ["turn_attached", "turn_prompt"]

    async def test_a_turn_begun_while_another_is_followed_is_followed_next(
        self, store: _Store
    ) -> None:
        """Two teammates asking at once: the second turn's announcement found the
        follower busy, and it used to be dropped until a reload."""
        first = await _begin()
        await live_turn.publish(first, "turn_prompt", {"content": "Anna asks"})
        second = await _begin()
        await live_turn.publish(second, "turn_prompt", {"content": "Kacper asks"})
        ending = [first, second]

        async def end_the_next() -> None:
            await live_turn.end(ending.pop(0))

        store.on_listen = end_the_next
        session = _session()

        await session._follow(CONVERSATION, first.token)

        prompts = [data["content"] for kind, data in _sent_events(session) if kind == "turn_prompt"]
        assert prompts == ["Anna asks", "Kacper asks"]
        assert [kind for kind, _ in _sent_events(session)].count(live_turn.END) == 2

    async def test_a_turn_this_socket_writes_is_not_followed_by_it(self, store: _Store) -> None:
        await _begin()
        session = _session()
        session._live = CONVERSATION
        await session._follow_if_running(CONVERSATION)
        assert session._follower is None

    async def test_a_teammates_turn_begun_during_this_sockets_own_is_followed_after_it(
        self, store: _Store
    ) -> None:
        session = _session()
        session._room = _CONVERSATION

        async def follow(conversation_id: str) -> None:
            assert conversation_id == _CONVERSATION
            assert [kind for kind, _ in _sent_events(session)[-2:]] == ["complete", "session_ready"]

        with (
            patch.object(session, "_follow_if_running", AsyncMock(side_effect=follow)) as resume,
            _chat(AsyncMock(return_value=_finished_turn())),
        ):
            await session.handle_frame(_message())
            task = session._turn_task
            assert task is not None
            await task
        resume.assert_awaited_once_with(_CONVERSATION)

    async def test_moving_to_another_chat_or_none_leaves_the_room(self) -> None:
        session = _session()
        room = self._room()
        await self._enter(session, CONVERSATION, room)
        # The same chat again: still in its room, not joined twice.
        await self._enter(session, CONVERSATION, room)
        assert room["join"].await_count == 1

        await self._enter(session, None, room)
        room["leave"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)
        assert session._room is None

    async def test_a_chat_that_cannot_be_read_leaves_the_room_it_was_in(self) -> None:
        session = _session()
        room = self._room()
        await self._enter(session, CONVERSATION, room)
        await self._enter(session, str(uuid4()), room, found=False)
        room["leave"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)

    async def test_a_room_is_left_only_once_its_listening_has_stopped(self) -> None:
        """The room's task, cancelled and not awaited, could still be renewing this
        socket's presence after the leave - counting it back in."""
        session = _session()
        order: list[str] = []
        listening = asyncio.Event()

        async def heard(_conversation: str) -> AsyncIterator[dict[str, Any]]:
            try:
                listening.set()
                await asyncio.Event().wait()
                yield {}
            finally:
                order.append("stopped listening")

        async def left(*_args: Any) -> None:
            order.append("left")

        stop_following = session._stop_following

        async def stopped_following() -> None:
            order.append("stopped following")
            await stop_following()

        room = {
            "join": AsyncMock(),
            "leave": AsyncMock(side_effect=left),
            "present": AsyncMock(return_value=[]),
            "events": heard,
        }
        with (
            patch.multiple("app.services.agent_session.chat_room", **room),
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            TestFollowingFromAnotherSocket._readable(),
            TestFollowingFromAnotherSocket._db() as db,
        ):
            db.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db.return_value.__aexit__ = AsyncMock(return_value=False)
            await session.handle_frame({"type": "attach", "conversation_id": CONVERSATION})
            await listening.wait()
            with patch.object(session, "_stop_following", side_effect=stopped_following):
                await session.shutdown()

        # Its listener stopped before its follower: still listening, it could
        # start a new follower for this room while the old one unwound.
        assert order[-3:] == ["stopped listening", "stopped following", "left"]

    async def test_a_socket_that_closes_leaves(self) -> None:
        session = _session()
        room = self._room()
        await self._enter(session, CONVERSATION, room)
        with patch.multiple("app.services.agent_session.chat_room", **room):
            await session.shutdown()
        room["leave"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)

    async def test_a_socket_already_closed_joins_no_room_and_follows_nothing(
        self, store: _Store
    ) -> None:
        """A turn running past its socket, or an attach mid-query when it went,
        must not count a closed tab as here until its entry expires."""
        await _begin()
        session = _session()
        room = self._room()
        with patch.multiple("app.services.agent_session.chat_room", **room):
            await session.shutdown()
        await self._enter(session, CONVERSATION, room)
        await session._follow_if_running(CONVERSATION)
        room["join"].assert_not_awaited()
        assert session._room is None and session._follower is None

    async def test_a_socket_closing_while_it_joins_takes_the_join_back(self) -> None:
        session = _session()
        room = self._room()

        async def closing(*_args: Any) -> None:
            session._closed = True

        room["join"] = AsyncMock(side_effect=closing)
        await self._enter(session, CONVERSATION, room)
        room["leave"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)
        assert session._room_task is None

    async def test_a_turn_found_after_the_socket_closed_is_not_followed(
        self, store: _Store
    ) -> None:
        turn = await _begin()
        session = _session()
        session._room = CONVERSATION

        async def closing(_conversation: str) -> str:
            session._closed = True
            return turn.token

        with patch.object(live_turn, "live_token", AsyncMock(side_effect=closing)):
            await session._follow_if_running(CONVERSATION)
        assert session._follower is None

    async def test_a_turn_in_a_room_this_socket_left_is_not_followed(self, store: _Store) -> None:
        await _begin()
        session = _session()
        session._room = str(uuid4())
        await session._follow_if_running(CONVERSATION)
        assert session._follower is None

    async def test_unfollowing_stops_drawing_the_turn_and_stays_in_the_room(
        self, store: _Store
    ) -> None:
        """Stop on a teammate's turn is not this person's to send: their tab stops
        drawing it, and the room still counts them."""
        session = _session()
        session._room = CONVERSATION
        follower = asyncio.create_task(asyncio.Event().wait())
        session._follower = follower
        await session.handle_frame({"type": "unfollow"})
        await asyncio.gather(follower, return_exceptions=True)
        assert follower.cancelled()
        assert session._room == CONVERSATION

    async def test_a_follow_that_fails_ends_the_turn_for_the_tab(self, store: _Store) -> None:
        session = _session()
        with patch.object(session, "_follow_one", AsyncMock(side_effect=RuntimeError("redis"))):
            await session._follow(CONVERSATION, "token")
        assert _sent_events(session) == [(live_turn.END, {"conversation_id": CONVERSATION})]

    async def test_late_next_steps_name_the_saved_answer_without_following_another_turn(self):
        session = _session()
        session._room = CONVERSATION
        room = self._room(
            events=[{"type": "next_steps", "message_id": "answer-1", "steps": ["Make a table"]}]
        )
        follow = AsyncMock()
        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.object(session, "_follow_if_running", follow),
            patch.multiple("app.services.agent_session.chat_room", **room),
        ):
            await session._hear_room(CONVERSATION)
        assert (
            "next_steps",
            {"conversation_id": CONVERSATION, "message_id": "answer-1", "steps": ["Make a table"]},
        ) in _sent_events(session)
        follow.assert_not_awaited()

    async def test_a_refused_room_read_never_refreshes_the_typing_cache(self) -> None:
        session = _session()
        with patch.object(session, "_still_reads", AsyncMock(side_effect=[False, True])) as check:
            assert not await session._reads_lately(CONVERSATION)
            assert await session._reads_lately(CONVERSATION)
            assert await session._reads_lately(CONVERSATION)
        assert check.await_count == 2

    @pytest.mark.parametrize("kind", ["message", "approval_decided", "member_left"])
    async def test_removed_members_do_not_receive_room_content_after_a_cached_typing_event(
        self, kind: str
    ) -> None:
        session = _session()
        session.current_conversation_id = CONVERSATION
        writer = asyncio.create_task(asyncio.sleep(60))
        session._turn_task = writer
        room = self._room(
            events=[
                {"type": "typing", "by": str(uuid4())},
                {"type": "member_left", "by": str(uuid4())},
                {"type": kind, "by": str(session.user.id)},
            ]
        )
        with (
            patch.object(session, "_still_reads", AsyncMock(side_effect=[True, False])) as reads,
            patch.object(session, "_stop_following", AsyncMock()) as stop,
            patch.object(session, "_send_typing", AsyncMock()),
            patch.multiple("app.services.agent_session.chat_room", **room),
        ):
            await session._hear_room(CONVERSATION)
        assert reads.await_count == 2
        assert writer.cancelled()
        stop.assert_awaited_once()
        room["leave"].assert_awaited_once()
        assert not any(
            name in {"room_message", "approval_decided"} for name, _ in _sent_events(session)
        )

    async def test_a_rejoined_reader_ignores_a_delayed_departure(self) -> None:
        session = _session()
        room = self._room(events=[{"type": "member_left", "by": str(session.user.id)}])
        with (
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.multiple("app.services.agent_session.chat_room", **room),
        ):
            await session._hear_room(CONVERSATION)
        room["leave"].assert_not_awaited()

    async def test_a_busy_room_asks_about_its_reader_once_a_while(self) -> None:
        """Each keystroke announced asked again: a credential, membership and
        conversation query per reader per announcement."""
        session = _session()
        typing = {"type": "typing", "by": str(uuid4())}
        room = self._room(events=[typing, typing, typing])
        reads = AsyncMock(return_value=True)
        with (
            patch.object(session, "_still_reads", reads),
            patch.multiple("app.services.agent_session.chat_room", **room),
            patch(
                "app.services.agent_session.conversation_repo.users_by_id",
                AsyncMock(return_value={}),
            ),
        ):
            await session._hear_room(CONVERSATION)
        assert reads.await_count == 1

    async def test_an_open_chat_keeps_saying_its_reader_is_here(self) -> None:
        session = _session()
        join = AsyncMock(side_effect=[None, asyncio.CancelledError()])
        with (
            patch("app.services.agent_session.chat_room.join", join),
            patch("app.services.agent_session.chat_room.HEARTBEAT_SECONDS", 0),
            pytest.raises(asyncio.CancelledError),
        ):
            await session._heartbeat(CONVERSATION)
        assert join.await_count == 2

    async def test_somebody_who_lost_the_chat_stops_hearing_its_room(self) -> None:
        """Asked again on each piece of news: an idle socket sends nothing that
        would re-check it, and removal must still end what it hears."""
        session = _session()
        room = self._room(events=[{"type": "turn_begun", "by": "anna"}])
        with patch.object(live_turn, "live_token", AsyncMock(return_value=None)):
            await self._enter(session, CONVERSATION, room, reads=False)
        room["leave"].assert_awaited_once_with(CONVERSATION, session.user.id, session._socket)
        assert session._room is None and session._follower is None

    async def test_a_followed_turn_asks_again_and_ends_for_somebody_removed(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("app.services.agent_session.RECHECK_SECONDS", 0)
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "secret"})
        session = _session()
        with patch.object(session, "_still_reads", AsyncMock(return_value=False)):
            await session._follow(CONVERSATION, turn.token)
        assert [kind for kind, _ in _sent_events(session)] == ["turn_attached", live_turn.END]

    async def test_a_followed_turn_still_readable_goes_on(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("app.services.agent_session.RECHECK_SECONDS", 0)
        turn = await _begin()
        await live_turn.publish(turn, "text_delta", {"content": "fine"})
        store.on_listen = lambda: live_turn.end(turn)
        session = _session()
        with patch.object(session, "_still_reads", AsyncMock(return_value=True)):
            await session._follow(CONVERSATION, turn.token)
        assert [kind for kind, _ in _sent_events(session)][:2] == ["turn_attached", "text_delta"]


class TestStillReading:
    @staticmethod
    def _db() -> Any:
        context = patch("app.services.agent_session.get_db_context")
        return context

    async def _ask(self, *, member: bool, found: bool) -> bool:
        session = _session()
        conversations = MagicMock()
        conversations.get_conversation = AsyncMock(
            side_effect=None if found else NotFoundError(message="Conversation not found")
        )
        with (
            self._db() as db_context,
            patch(
                "app.services.agent_session.member_repo.get",
                AsyncMock(return_value=MagicMock() if member else None),
            ),
            patch("app.services.agent_session.ConversationService", return_value=conversations),
        ):
            db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_context.return_value.__aexit__ = AsyncMock(return_value=False)
            return await session._still_reads(CONVERSATION)

    async def test_a_member_who_may_read_it_still_does(self) -> None:
        assert await self._ask(member=True, found=True) is True

    async def test_a_former_member_does_not(self) -> None:
        assert await self._ask(member=False, found=True) is False

    async def test_a_member_who_lost_the_chat_does_not(self) -> None:
        assert await self._ask(member=True, found=False) is False

    @pytest.mark.security
    async def test_a_revoked_session_does_not_and_its_socket_is_closed(self) -> None:
        """Membership and access outlive a revoked login; an idle socket sends no
        frame to re-check it, so the room's news does."""
        websocket = MagicMock(send_json=AsyncMock(), close=AsyncMock())
        session = AgentSession(websocket, _session().user, MagicMock(), auth_token="revoked")
        member = AsyncMock(return_value=MagicMock())
        with (
            self._db() as db_context,
            patch(
                "app.services.agent_session.authenticate_socket_token",
                AsyncMock(side_effect=AuthenticationError(message="Session ended")),
            ),
            patch("app.services.authz.principals.member_repo.get_active", member),
        ):
            db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_context.return_value.__aexit__ = AsyncMock(return_value=False)
            assert await session._still_reads(CONVERSATION) is False

        websocket.close.assert_awaited_once()
        member.assert_not_awaited()


async def test_a_full_trace_keeps_save_and_completion_markers_without_replaying_a_saved_answer(
    store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    turn = await _begin()
    await live_turn.publish(turn, "text_delta", {"content": "already saved"})
    monkeypatch.setattr(live_turn, "MAX_TRACE_BYTES", 0)
    await live_turn.publish(turn, "text_delta", {"content": "over the content budget"})
    await live_turn.publish(turn, "message_saved", {"message_id": "saved"})
    await live_turn.publish(turn, "complete", {})
    await live_turn.end(turn)
    frames = [frame async for frame in live_turn.follow(CONVERSATION, turn.token)]
    assert [frame["type"] for frame in frames] == [live_turn.END]
    kept = [json.loads(raw)["type"] for raw in store.lists[turn.key("trace")]]
    assert kept == ["text_delta", "message_saved", "complete", live_turn.END]


@pytest.mark.parametrize("fails", [False, True])
async def test_worker_owns_the_live_chat_client_until_its_jobs_have_drained(fails: bool) -> None:
    from app.services import chat_room

    client = MagicMock(connect=AsyncMock(), close=AsyncMock())
    with (
        patch.object(live_turn, "RedisClient", return_value=client),
        patch.object(live_turn, "configure") as configured,
        patch.object(chat_room, "configure") as room,
    ):

        async def serve() -> None:
            async with live_turn.in_worker():
                client.connect.assert_awaited_once_with()
                configured.assert_called_once_with(client)
                room.assert_called_once_with(client)
                client.close.assert_not_awaited()
                if fails:
                    raise RuntimeError("worker failed")

        if fails:
            with pytest.raises(RuntimeError, match="worker failed"):
                await serve()
        else:
            await serve()
        assert configured.call_args.args == (None,)
        assert room.call_args.args == (None,)
        client.close.assert_awaited_once_with()
