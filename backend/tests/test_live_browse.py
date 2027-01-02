from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

"""A browse's live view over Redis (#2128): what it keeps, who hears it, what it takes.

Redis is replaced by an in-memory store with the same verbs - the keys, the lists
and the pub/sub channel are what the module is about, so they are asserted on
directly rather than through mock calls. Who may watch is a join against the
database and lives in `tests/integration/test_live_browse.py`.
"""

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import anyio
import pytest
from fastapi import WebSocketDisconnect

from app.agents.browser_events import BrowserCommand, BrowserEvent
from app.api.routes.v1.browse_live import browse_live
from app.clients.redis import RedisClient
from app.core.config import settings
from app.services import live_browse
from app.services.live_browse import BrowseMeta, LiveControl

pytestmark = pytest.mark.anyio

RUN, CALL = "run-1", "call-1"


class _PubSub:
    def __init__(self, store: _Store) -> None:
        self.store = store
        self.channel = ""
        self.closed = False
        self.channels: set[str] = set()

    async def subscribe(self, channel: str) -> None:
        if not self.channel:
            self.channel = channel
        self.channels.add(channel)

    async def listen(self) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "subscribe", "data": 1}
        for data in self.store.queued_messages:
            try:
                picture = json.loads(data).get("image") is not None
            except json.JSONDecodeError:
                picture = False
            channel = _key("pictures" if picture else "events")
            if channel in self.channels:
                yield {"type": "message", "data": data, "channel": channel}

    async def aclose(self) -> None:
        self.closed = True


class _Pipe:
    def __init__(self, store: _Store) -> None:
        self.store = store
        self.ops: list[tuple[str, tuple[Any, ...]]] = []

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **_: self.ops.append((name, args))

    async def execute(self) -> None:
        for name, args in self.ops:
            if name == "set":
                self.store.values[args[0]] = args[1]
            elif name == "rpush":
                self.store.lists.setdefault(args[0], []).append(args[1])
            elif name == "ltrim":
                self.store.lists[args[0]] = self.store.lists[args[0]][args[1] :]
            elif name == "publish":
                self.store.published.append((args[0], args[1]))
            elif name == "expire":
                self.store.expiries.append(args[0])


async def test_a_flood_of_commands_keeps_only_the_newest(monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex on #2062: the queue grew without bound and buried a later give-back."""
    store = _Store()
    monkeypatch.setattr(live_browse, "_redis", MagicMock(raw=store))
    monkeypatch.setattr(live_browse, "COMMAND_LIMIT", 3)

    for index in range(5):
        await live_browse.send(RUN, CALL, BrowserCommand(type="type", text=str(index)))
    await live_browse.send(RUN, CALL, BrowserCommand(type="give_back"))

    queued = [BrowserCommand.model_validate_json(raw) for raw in store.lists[_key("control")]]
    assert [command.type for command in queued] == ["type", "type", "give_back"]


class _Store:
    """Redis, in memory: values, lists, what was published and what a viewer will hear."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}
        self.published: list[tuple[str, str]] = []
        self.expiries: list[str] = []
        self.queued_messages: list[str] = []
        self.pubsubs: list[_PubSub] = []

    async def set(self, key: str, value: str, ex: int) -> None:
        assert ex == live_browse.TTL_SECONDS
        self.values[key] = value

    async def pubsub_numsub(self, channel: str) -> list[tuple[str, int]]:
        return [(channel, sum(not sub.closed and channel in sub.channels for sub in self.pubsubs))]

    def pipeline(self) -> _Pipe:
        return _Pipe(self)

    def pubsub(self, *, ignore_subscribe_messages: bool) -> _PubSub:
        assert ignore_subscribe_messages
        self.pubsubs.append(_PubSub(self))
        return self.pubsubs[-1]

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def pop_left(self, key: str) -> str | None:
        items = self.lists.get(key, [])
        return items.pop(0) if items else None

    async def wait_pop_left(self, key: str, timeout: float) -> str | None:
        assert timeout > 0
        return await self.pop_left(key)

    async def list_range(self, key: str) -> list[str]:
        return list(self.lists.get(key, []))


@pytest.fixture
def store() -> Iterator[_Store]:
    store = _Store()
    client = MagicMock(spec=RedisClient)
    client.raw = store
    client.get = store.get
    client.pop_left = store.pop_left
    client.wait_pop_left = store.wait_pop_left
    client.list_range = store.list_range
    live_browse.configure(client)
    yield store
    live_browse.configure(None)


@pytest.fixture
def no_redis() -> None:
    live_browse.configure(None)


def _meta(**overrides: Any) -> BrowseMeta:
    values: dict[str, Any] = {
        "organization_id": uuid.uuid4(),
        "agent_id": uuid.uuid4(),
        "user_id": str(uuid.uuid4()),
        "task": "Sign in to the supplier portal",
        "started_at": datetime(2026, 10, 13, 9, 30, tzinfo=UTC),
    }
    values.update(overrides)
    return BrowseMeta(**values)


def _step(step: int = 1) -> BrowserEvent:
    return BrowserEvent(kind="browser_step", call_id=CALL, step=step, operation="CLICK")


def _frame(step: int = 1) -> BrowserEvent:
    return BrowserEvent(kind="browser_frame", call_id=CALL, step=step, image="data:,x")


def _key(part: str) -> str:
    return f"browse:{RUN}:{CALL}:{part}"


class TestWithoutRedis:
    """A CLI, a test or a deployment without Redis browses unwatched and never fails."""

    async def test_nothing_is_kept_and_nothing_is_read(self, no_redis: None) -> None:
        assert not live_browse.available()
        await live_browse.open_view(RUN, CALL, _meta())
        await live_browse.publish(RUN, CALL, _step())
        await live_browse.send(RUN, CALL, BrowserCommand(type="take_over"))

        assert await LiveControl(RUN, CALL).poll() is None
        assert await LiveControl(RUN, CALL).wait(0) is None
        assert [event async for event in live_browse.watch(RUN, CALL)] == []

    async def test_a_viewer_is_told_the_live_view_is_unavailable(self, no_redis: None) -> None:
        socket = MagicMock(close=AsyncMock())

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        socket.close.assert_awaited_once_with(code=1011, reason="Live view is unavailable")


class TestConnecting:
    async def test_a_worker_connects_once_and_keeps_its_client(
        self, monkeypatch: pytest.MonkeyPatch, no_redis: None
    ) -> None:
        """A routine's browse runs in the worker, which the API lifespan never
        configured."""
        made: list[MagicMock] = []

        def client() -> MagicMock:
            made.append(MagicMock(spec=RedisClient, connect=AsyncMock()))
            return made[-1]

        monkeypatch.setattr(live_browse, "RedisClient", client)
        try:
            await live_browse.connect_in_worker()
            await live_browse.connect_in_worker()
            assert live_browse.available()
        finally:
            live_browse.configure(None)

        assert len(made) == 1
        made[0].connect.assert_awaited_once()

    def test_the_link_is_the_console_page_of_one_browse(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "FRONTEND_URL", "https://agents.example.com/")

        assert live_browse.link(RUN, CALL) == "https://agents.example.com/browse/run-1/call-1"


class TestKeeping:
    async def test_who_a_browse_belongs_to_is_kept_before_its_first_frame(
        self, store: _Store
    ) -> None:
        meta = _meta()

        await live_browse.open_view(RUN, CALL, meta)

        assert BrowseMeta.model_validate_json(store.values[_key("meta")]) == meta

    async def test_a_picture_replaces_the_last_and_is_kept_out_of_the_trace(
        self, store: _Store
    ) -> None:
        """A late viewer needs the page as it is, not a film of it."""
        await live_browse.publish(RUN, CALL, _frame(1))
        await live_browse.publish(RUN, CALL, _frame(2))

        assert BrowserEvent.model_validate_json(store.values[_key("frame")]).step == 2
        assert _key("trace") not in store.lists
        assert [channel for channel, _ in store.published] == [_key("pictures")] * 2

        failure = _frame(2).model_copy(update={"image": None, "detail": "Screen disconnected"})
        await live_browse.publish(RUN, CALL, failure)
        assert BrowserEvent.model_validate_json(store.values[_key("frame")]) == failure
        assert store.published[-1][0] == _key("pictures")

        await live_browse.publish(RUN, CALL, _frame(2))
        assert BrowserEvent.model_validate_json(store.values[_key("frame")]) == _frame(2)

    async def test_every_other_frame_is_appended_to_a_bounded_trace(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(live_browse, "HISTORY_LIMIT", 2)

        for step in (1, 2, 3):
            await live_browse.publish(RUN, CALL, _step(step))

        trace = [BrowserEvent.model_validate_json(item).step for item in store.lists[_key("trace")]]
        assert trace == [2, 3]
        # Each frame keeps the whole view alive, meta included, for another hour.
        assert store.expiries.count(_key("meta")) == 3

    async def test_a_failure_to_keep_or_announce_is_logged_not_raised(
        self, store: _Store, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The browse is the work; the live view is a window on it."""

        def broken(*_: Any, **__: Any) -> None:
            raise ConnectionError("redis is down")

        monkeypatch.setattr(store, "set", broken)
        monkeypatch.setattr(store, "pipeline", broken)

        await live_browse.open_view(RUN, CALL, _meta())
        await live_browse.publish(RUN, CALL, _step())

        assert "live_browse_open_failed" in caplog.text
        assert "live_browse_publish_failed" in caplog.text


class TestCommands:
    async def test_a_command_is_queued_and_read_in_order(self, store: _Store) -> None:
        await live_browse.send(RUN, CALL, BrowserCommand(type="take_over", by="Ada"))
        await live_browse.send(RUN, CALL, BrowserCommand(type="give_back"))
        control = LiveControl(RUN, CALL)

        assert await control.poll() == BrowserCommand(type="take_over", by="Ada")
        assert await control.wait(1) == BrowserCommand(type="give_back")
        assert await control.poll() is None

    async def test_an_unreadable_command_is_dropped_rather_than_stopping_the_browse(
        self, store: _Store, caplog: pytest.LogCaptureFixture
    ) -> None:
        store.lists[_key("control")] = ['{"type": "format_the_disk"}']

        assert await LiveControl(RUN, CALL).poll() is None
        assert "live_browse_command_unreadable" in caplog.text


class TestWatching:
    async def test_a_channel_hears_every_frame_but_the_pictures(self, store: _Store) -> None:
        """A channel posts words and a link, never a screenshot."""
        store.queued_messages = [
            _frame().model_dump_json(),
            BrowserEvent(
                kind="browser_frame", call_id=CALL, step=0, url="https://example.test/"
            ).model_dump_json(),
            "not json",
            _step(4).model_dump_json(),
        ]

        heard = [event async for event in live_browse.watch(RUN, CALL)]

        assert [(event.kind, event.step) for event in heard] == [("browser_step", 4)]
        assert store.pubsubs[0].channel == _key("events")
        assert store.pubsubs[0].closed


class _Socket:
    """An accepted viewer: what it sends, once it has seen the first live frame."""

    def __init__(self, *incoming: str) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: tuple[int, str] | None = None
        self._incoming = list(incoming)
        self._live = anyio.Event()

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))
        if len(self.sent) == 2:
            self._live.set()

    async def receive_text(self) -> str:
        with anyio.fail_after(5):
            await self._live.wait()
        if not self._incoming:
            raise WebSocketDisconnect
        return self._incoming.pop(0)

    async def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)


def _access(*, control: bool, own: bool = False) -> AsyncMock:
    return AsyncMock(
        return_value=live_browse._Access(
            control=control, own=own, name="Ada Lovelace", user_id="user-ada"
        )
    )


class TestStreaming:
    async def test_a_browse_that_ended_long_ago_is_not_found(self, store: _Store) -> None:
        socket = _Socket()

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        assert socket.closed == (4404, "Browse not found")

    async def test_a_viewer_who_may_not_watch_is_refused_before_seeing_anything(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await live_browse.open_view(RUN, CALL, _meta())
        monkeypatch.setattr(live_browse, "access_for", AsyncMock(return_value=None))
        socket = _Socket()

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        assert socket.closed == (4403, "Not allowed to watch")
        assert socket.sent == []

    async def test_a_late_viewer_sees_where_the_browse_is_then_follows_it(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await live_browse.open_view(RUN, CALL, _meta())
        await live_browse.publish(RUN, CALL, _step(1))
        await live_browse.publish(RUN, CALL, _frame(1))
        store.queued_messages = [_step(2).model_dump_json()]
        monkeypatch.setattr(live_browse, "access_for", _access(control=False))
        socket = _Socket()

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        snapshot, live = socket.sent
        assert snapshot["type"] == "browser_snapshot"
        assert snapshot["task"] == "Sign in to the supplier portal"
        assert snapshot["started_at"] == "2026-10-13T09:30:00+00:00"
        assert snapshot["can_control"] is False
        assert [frame["step"] for frame in snapshot["trace"]] == [1]
        assert snapshot["frame"]["kind"] == "browser_frame"
        assert live["step"] == 2
        assert store.pubsubs[0].closed

    async def test_a_viewer_who_may_drive_has_their_commands_queued_under_their_name(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The name is stamped here, never taken from the client - it is how the
        people watching see who has the browser."""
        await live_browse.open_view(RUN, CALL, _meta())
        store.queued_messages = [_step(1).model_dump_json()]
        monkeypatch.setattr(live_browse, "access_for", _access(control=True))
        socket = _Socket(
            "not json",
            json.dumps({"type": "take_over", "by": "Somebody Else"}),
            json.dumps({"type": "type", "text": "agent"}),
        )

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        queued = [BrowserCommand.model_validate_json(raw) for raw in store.lists[_key("control")]]
        assert queued == [
            BrowserCommand(type="take_over", by="Ada Lovelace", by_user_id="user-ada"),
            BrowserCommand(type="type", text="agent", by="Ada Lovelace", by_user_id="user-ada"),
        ]
        assert socket.sent[0]["can_control"] is True
        assert socket.sent[0]["frame"] is None

    @pytest.mark.security
    async def test_access_lost_while_open_stops_commands_and_closes_the_socket(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A key revoked or a grant withdrawn mid-browse: the next command is asked
        about again, refused, and the viewer is let go."""
        await live_browse.open_view(RUN, CALL, _meta())
        store.queued_messages = [_step(1).model_dump_json()]
        allowed = live_browse._Access(control=True, own=False, name="Ada", user_id="user-ada")
        access = AsyncMock(side_effect=[allowed, None])
        monkeypatch.setattr(live_browse, "access_for", access)
        socket = _Socket(json.dumps({"type": "take_over"}))

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        assert store.lists.get(_key("control"), []) == []
        assert socket.closed == (4403, "Not allowed to watch")
        # Asked again as a re-check: an aged session token does not end the view.
        assert access.await_args_list[1].kwargs == {"recheck": True}

    @pytest.mark.security
    async def test_a_viewer_who_only_watches_is_asked_again_while_frames_flow(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Watching(_Socket):
            async def receive_text(self) -> str:
                await anyio.sleep_forever()
                raise AssertionError  # pragma: no cover - cancelled above

        await live_browse.open_view(RUN, CALL, _meta())
        allowed = live_browse._Access(control=False, own=False, name="Ada", user_id="user-ada")
        # Still allowed at the first re-check, gone at the second: the view keeps
        # asking for as long as it is open, not once.
        access = AsyncMock(side_effect=[allowed, allowed, None])
        monkeypatch.setattr(live_browse, "access_for", access)
        monkeypatch.setattr(live_browse, "REVALIDATE_SECONDS", 0)
        socket = _Watching()

        with anyio.fail_after(5):
            await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        assert access.await_count == 3
        assert socket.closed == (4403, "Not allowed to watch")

    @pytest.mark.parametrize(
        ("own", "remembers", "can"),
        [(True, True, True), (True, False, False), (False, True, False)],
    )
    async def test_only_the_person_the_run_acts_for_is_offered_to_keep_a_sign_in(
        self,
        store: _Store,
        monkeypatch: pytest.MonkeyPatch,
        own: bool,
        remembers: bool,
        can: bool,
    ) -> None:
        """And only on a run that may keep one for them (#2129)."""
        await live_browse.open_view(RUN, CALL, _meta(remembers=remembers))
        store.queued_messages = [_step(1).model_dump_json()]
        monkeypatch.setattr(live_browse, "access_for", _access(control=True, own=own))
        socket = _Socket()

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        assert socket.sent[0]["can_remember"] is can

    @pytest.mark.security
    async def test_a_viewer_who_may_only_watch_cannot_drive(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await live_browse.open_view(RUN, CALL, _meta())
        store.queued_messages = [_step(1).model_dump_json()]
        monkeypatch.setattr(live_browse, "access_for", _access(control=False))
        socket = _Socket(json.dumps({"type": "take_over"}))

        await live_browse.stream(socket, auth_token="t", run_id=RUN, call_id=CALL)

        assert _key("control") not in store.lists


class TestRoute:
    async def test_the_socket_is_accepted_on_the_negotiated_subprotocol_then_streamed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stream = AsyncMock()
        monkeypatch.setattr(live_browse, "stream", stream)
        socket = MagicMock()
        socket.accept = AsyncMock()
        socket.state.accept_subprotocol = "browse"
        socket.state.auth_token = "token"

        await browse_live(socket, RUN, CALL, MagicMock())

        socket.accept.assert_awaited_once_with(subprotocol="browse")
        stream.assert_awaited_once_with(socket, auth_token="token", run_id=RUN, call_id=CALL)


class TestAKeyOnTheLiveView:
    """An organization key is held to its own scopes, not its issuer's role (Codex review of #2062)."""

    ORG = uuid.uuid4()

    @pytest.fixture
    def key(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
        from contextlib import asynccontextmanager

        from app.core.permissions import Perm

        held: dict[str, Any] = {"scopes": frozenset({Perm.RUNS_VIEW}), "org": self.ORG}

        @asynccontextmanager
        async def db() -> AsyncIterator[MagicMock]:
            yield MagicMock()

        async def authenticate(_db: Any, _token: str) -> Any:
            context = Principal(
                user_id=uuid.uuid4(),
                organization_id=held["org"],
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.API_KEY,
                impersonator_id=None,
                key_scopes=held["scopes"],
                deployment_admin_granted=False,
                api_key_id=uuid.uuid4(),
            )
            user = MagicMock(id=context.user_id, full_name="Ops bot", email="ops@example.com")
            return MagicMock(context=context, user=user)

        monkeypatch.setattr(live_browse, "get_db_context", db)
        monkeypatch.setattr(live_browse, "authenticate_socket_key", authenticate)
        yield held

    def _meta(self, *, personal: bool = False) -> BrowseMeta:
        return BrowseMeta(
            organization_id=self.ORG,
            agent_id=uuid.uuid4(),
            user_id=str(uuid.uuid4()),
            personal=personal,
            task="Read the releases",
            started_at=datetime.now(UTC),
        )

    @pytest.mark.security
    async def test_a_key_that_may_view_runs_watches_and_never_drives(
        self, key: dict[str, Any]
    ) -> None:
        access = await live_browse.access_for(self._meta(), "aos_key")

        assert access is not None
        assert (access.control, access.own, access.name) == (False, False, "Ops bot")

    @pytest.mark.security
    async def test_a_key_without_run_viewing_sees_nothing(self, key: dict[str, Any]) -> None:
        from app.core.permissions import Perm

        key["scopes"] = frozenset({Perm.COLLECTIONS_VIEW})

        assert await live_browse.access_for(self._meta(), "aos_key") is None

    @pytest.mark.security
    async def test_a_key_never_sees_a_person_s_own_browse(self, key: dict[str, Any]) -> None:
        assert await live_browse.access_for(self._meta(personal=True), "aos_key") is None
        room = self._meta().model_copy(update={"source_room_ids": (uuid.uuid4(),)})
        assert await live_browse.access_for(room, "aos_key") is None

    @pytest.mark.security
    async def test_another_organization_s_key_sees_nothing(self, key: dict[str, Any]) -> None:
        key["org"] = uuid.uuid4()

        assert await live_browse.access_for(self._meta(), "aos_key") is None

    @pytest.mark.security
    async def test_an_impersonating_administrator_is_not_the_browse_s_person(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Review on #2062: impersonating its person read as `own`, which let an
        administrator watch the person's own accounts and keep a sign-in for them."""
        person = uuid.uuid4()
        meta = BrowseMeta(
            organization_id=self.ORG,
            agent_id=None,
            user_id=str(person),
            personal=True,
            task="Sign in",
            started_at=datetime.now(UTC),
        )

        @asynccontextmanager
        async def db() -> AsyncIterator[MagicMock]:
            yield MagicMock()

        user = MagicMock(id=person, full_name="Ada", email="ada@example.com", is_app_admin=False)
        monkeypatch.setattr(live_browse, "get_db_context", db)
        monkeypatch.setattr(live_browse, "authenticate_socket_key", AsyncMock(return_value=None))
        monkeypatch.setattr(live_browse, "authenticate_socket_token", AsyncMock(return_value=user))
        monkeypatch.setattr(
            live_browse.member_repo, "get", AsyncMock(return_value=MagicMock(role="member"))
        )

        monkeypatch.setattr(live_browse, "current_impersonator", lambda: None)
        assert (await live_browse.access_for(meta, "t")).own is True
        monkeypatch.setattr(live_browse, "current_impersonator", lambda: uuid.uuid4())
        assert await live_browse.access_for(meta, "t") is None

    async def test_a_key_no_longer_valid_sees_nothing(
        self, monkeypatch: pytest.MonkeyPatch, key: dict[str, Any]
    ) -> None:
        from app.core.exceptions import AuthenticationError

        monkeypatch.setattr(
            live_browse,
            "authenticate_socket_key",
            AsyncMock(side_effect=AuthenticationError(message="revoked")),
        )

        assert await live_browse.access_for(self._meta(), "aos_key") is None


class _SortedSets:
    """Just the sorted-set part of Redis that `claim_slot` uses, in a transaction."""

    def __init__(self) -> None:
        self.sets: dict[str, dict[str, float]] = {}

    def pipeline(self, *, transaction: bool) -> _SortedSets._Pipe:
        assert transaction
        return _SortedSets._Pipe(self)

    async def zrem(self, key: str, member: str) -> None:
        self.sets.get(key, {}).pop(member, None)

    class _Pipe:
        def __init__(self, sets: _SortedSets) -> None:
            self.sets, self.ops = sets, []

        async def __aenter__(self) -> _SortedSets._Pipe:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            return None

        def zremrangebyscore(self, key: str, low: str, high: float) -> None:
            self.ops.append(
                lambda: [
                    self.sets.sets.setdefault(key, {}).pop(m)
                    for m, s in list(self.sets.sets.get(key, {}).items())
                    if s <= high
                ]
            )

        def zadd(self, key: str, mapping: dict[str, float]) -> None:
            self.ops.append(lambda: self.sets.sets.setdefault(key, {}).update(mapping))

        def zcard(self, key: str) -> None:
            self.ops.append(lambda: len(self.sets.sets.get(key, {})))

        def expire(self, key: str, seconds: int) -> None:
            self.ops.append(lambda: seconds > 0)

        async def execute(self) -> list[object]:
            return [op() for op in self.ops]


class TestPlaces:
    """A bounded number of places per key, which lapse (Codex review of #2062)."""

    @pytest.fixture
    def sets(self) -> Iterator[_SortedSets]:
        sets = _SortedSets()
        client = MagicMock(spec=RedisClient)
        client.raw = sets
        live_browse.configure(client)
        yield sets
        live_browse.configure(None)

    async def test_places_are_handed_out_up_to_the_limit(self, sets: _SortedSets) -> None:
        taken = [await live_browse.claim_slot("k", f"r{i}", limit=2, hold=60) for i in range(3)]

        assert taken == [True, True, False]
        assert set(sets.sets["k"]) == {"r0", "r1"}

    async def test_a_place_given_back_is_free_again(self, sets: _SortedSets) -> None:
        await live_browse.claim_slot("k", "r0", limit=1, hold=60)
        await live_browse.release_slot("k", "r0")

        assert await live_browse.claim_slot("k", "r1", limit=1, hold=60)

    async def test_a_lapsed_place_is_free_again(
        self, sets: _SortedSets, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = [1000.0]
        monkeypatch.setattr(live_browse.time, "time", lambda: clock[0])
        await live_browse.claim_slot("k", "r0", limit=1, hold=60)
        clock[0] += 61

        assert await live_browse.claim_slot("k", "r1", limit=1, hold=60)


async def test_trace_watchers_do_not_count_as_image_viewers(store: _Store) -> None:
    assert not await live_browse.has_viewers(RUN, CALL)
    async with live_browse._subscription(RUN, CALL):
        assert not await live_browse.has_viewers(RUN, CALL)
        async with live_browse._subscription(RUN, CALL, viewer=True):
            assert await live_browse.has_viewers(RUN, CALL)
        assert not await live_browse.has_viewers(RUN, CALL)


async def test_metadata_keeps_the_latest_picture_for_late_viewers(store: _Store) -> None:
    await live_browse.open_view(RUN, CALL, _meta())
    await live_browse.publish(RUN, CALL, _frame())
    await live_browse.publish(
        RUN,
        CALL,
        BrowserEvent(
            kind="browser_frame", call_id=CALL, step=2, url="https://example.test/new", title="New"
        ),
    )
    _, _, raw = await live_browse._load(RUN, CALL)
    assert raw is not None
    frame = BrowserEvent.model_validate_json(raw)
    assert frame.image == "data:,x"
    assert frame.url == "https://example.test/new"
    assert frame.title == "New"


async def test_metadata_can_arrive_before_the_first_picture(store: _Store) -> None:
    await live_browse.open_view(RUN, CALL, _meta())
    await live_browse.publish(
        RUN,
        CALL,
        BrowserEvent(kind="browser_frame", call_id=CALL, step=0, url="https://example.test/"),
    )
    _, _, raw = await live_browse._load(RUN, CALL)
    assert raw is not None
    assert BrowserEvent.model_validate_json(raw).image is None


async def test_presence_failure_stops_optional_previews(
    monkeypatch: pytest.MonkeyPatch, store: _Store, caplog: pytest.LogCaptureFixture
) -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError

    monkeypatch.setattr(
        store, "pubsub_numsub", AsyncMock(side_effect=RedisConnectionError("offline"))
    )
    assert not await live_browse.has_viewers(RUN, CALL)
    assert "live_browse_presence_failed" in caplog.text


async def test_presence_without_redis_has_no_viewers(no_redis: None) -> None:
    assert not await live_browse.has_viewers(RUN, CALL)


@pytest.mark.parametrize("member", [False, True])
async def test_a_session_without_membership_or_run_access_cannot_watch(
    monkeypatch: pytest.MonkeyPatch,
    member: bool,
) -> None:
    @asynccontextmanager
    async def db() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    user = MagicMock(id=uuid.uuid4(), full_name="Ada", email="ada@example.com", is_app_admin=False)
    monkeypatch.setattr(live_browse, "get_db_context", db)
    monkeypatch.setattr(live_browse, "authenticate_socket_key", AsyncMock(return_value=None))
    monkeypatch.setattr(live_browse, "authenticate_socket_token", AsyncMock(return_value=user))
    monkeypatch.setattr(
        live_browse.member_repo,
        "get",
        AsyncMock(return_value=MagicMock(role="member") if member else None),
    )
    monkeypatch.setattr(live_browse, "current_impersonator", lambda: None)
    meta = _meta().model_copy(update={"agent_id": None, "user_id": None})
    assert await live_browse.access_for(meta, "t") is None


async def test_failed_presence_subscription_closes_its_event_connection(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
) -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError

    subscription = _PubSub(store)
    monkeypatch.setattr(
        subscription, "subscribe", AsyncMock(side_effect=[None, RedisConnectionError("offline")])
    )
    monkeypatch.setattr(store, "pubsub", lambda **kwargs: subscription)
    with pytest.raises(RedisConnectionError, match="offline"):
        async with live_browse._subscription(RUN, CALL, viewer=True):
            pytest.fail("The failed subscription must not open")
    assert subscription.closed


def _preview_packet(event: BrowserEvent) -> live_browse._PreviewPacket:
    return live_browse._PreviewPacket(
        event.model_dump_json(), event.image is not None, event.kind == "browser_finished"
    )


async def test_preview_delivery_keeps_the_newest_image_and_preserves_narration() -> None:
    from collections.abc import AsyncGenerator

    async def source() -> AsyncGenerator[live_browse._PreviewPacket]:
        yield _preview_packet(_step(1))
        for index in range(100):
            yield _preview_packet(_frame(index))
        yield _preview_packet(_step(2))

    received: list[BrowserEvent] = []

    async def deliver(raw: str) -> None:
        received.append(BrowserEvent.model_validate_json(raw))

    assert await live_browse._deliver_preview(source(), deliver)
    assert [event.step for event in received if event.kind == "browser_step"] == [1, 2]
    pictures = [event for event in received if event.image is not None]
    assert len(pictures) == 1 and pictures[0].step == 99


async def test_preview_delivery_disconnects_a_writer_that_stops_responding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import AsyncGenerator

    monkeypatch.setattr(live_browse, "PREVIEW_SEND_TIMEOUT", 0.01)

    async def source() -> AsyncGenerator[live_browse._PreviewPacket]:
        yield _preview_packet(_frame())

    async def deliver(raw: str) -> None:
        await anyio.sleep_forever()

    assert not await live_browse._deliver_preview(source(), deliver)


async def test_preview_delivery_refuses_an_unbounded_narration_backlog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import AsyncGenerator

    monkeypatch.setattr(live_browse, "PREVIEW_EVENT_LIMIT", 2)

    async def source() -> AsyncGenerator[live_browse._PreviewPacket]:
        for index in range(3):
            yield _preview_packet(_step(index))

    deliver = AsyncMock()
    assert not await live_browse._deliver_preview(source(), deliver)


async def test_an_empty_preview_subscription_ends_without_a_frame() -> None:
    from collections.abc import AsyncGenerator

    async def source() -> AsyncGenerator[live_browse._PreviewPacket]:
        for event in ():
            yield live_browse._PreviewPacket(str(event), False)

    deliver = AsyncMock()
    assert await live_browse._deliver_preview(source(), deliver)
    deliver.assert_not_awaited()


async def test_preview_delivery_keeps_painting_while_the_subscription_is_open() -> None:
    from collections.abc import AsyncGenerator

    first = anyio.Event()

    async def source() -> AsyncGenerator[live_browse._PreviewPacket]:
        yield _preview_packet(_frame(1))
        await first.wait()
        yield _preview_packet(_frame(2))

    received: list[int] = []

    async def deliver(raw: str) -> None:
        received.append(BrowserEvent.model_validate_json(raw).step)
        first.set()

    assert await live_browse._deliver_preview(source(), deliver)
    assert received == [1, 2]


async def test_a_timed_out_preview_socket_is_closed_for_reconnection(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
) -> None:
    class SlowSocket(_Socket):
        async def send_text(self, text: str) -> None:
            if json.loads(text).get("kind") == "browser_step":
                await anyio.sleep_forever()
            await super().send_text(text)

    await live_browse.open_view(RUN, CALL, _meta())
    store.queued_messages = [_step(1).model_dump_json()]
    monkeypatch.setattr(live_browse, "access_for", _access(control=False))
    monkeypatch.setattr(live_browse, "PREVIEW_SEND_TIMEOUT", 0.01)
    socket = SlowSocket()
    await live_browse.stream(socket, auth_token="token", run_id=RUN, call_id=CALL)
    assert socket.closed is not None and socket.closed[0] == 1013
    assert not await live_browse.has_viewers(RUN, CALL)


async def test_a_stalled_initial_snapshot_does_not_keep_a_viewer_registered(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
) -> None:
    class StalledSocket(_Socket):
        async def send_text(self, text: str) -> None:
            await anyio.sleep_forever()

    await live_browse.open_view(RUN, CALL, _meta())
    monkeypatch.setattr(live_browse, "access_for", _access(control=False))
    monkeypatch.setattr(live_browse, "PREVIEW_SEND_TIMEOUT", 0.01)
    socket = StalledSocket()
    await live_browse.stream(socket, auth_token="token", run_id=RUN, call_id=CALL)
    assert socket.closed is not None and socket.closed[0] == 1013
    assert not await live_browse.has_viewers(RUN, CALL)


async def test_conversation_checkpoints_expire_without_a_browser_or_cleanup_job(monkeypatch):
    monkeypatch.setattr(live_browse, "_redis", None)
    await live_browse.save_session("scope", "sealed")
    assert await live_browse.load_session("scope") is None
    redis = MagicMock(set=AsyncMock(), get=AsyncMock(return_value="sealed"))
    monkeypatch.setattr(live_browse, "_redis", redis)
    await live_browse.save_session("scope", "sealed")
    redis.set.assert_awaited_once_with("browse:session:scope", "sealed", ttl=3600)
    assert await live_browse.load_session("scope") == "sealed"


async def test_the_final_image_reaches_a_viewer_before_the_finish_closes_its_socket() -> None:
    from collections.abc import AsyncGenerator

    async def source() -> AsyncGenerator[live_browse._PreviewPacket]:
        yield _preview_packet(_step(1))
        yield _preview_packet(_frame(1))
        yield _preview_packet(
            BrowserEvent(kind="browser_finished", call_id=CALL, step=1, outcome="done")
        )

    received: list[BrowserEvent] = []

    async def deliver(raw: str) -> None:
        received.append(BrowserEvent.model_validate_json(raw))

    assert await live_browse._deliver_preview(source(), deliver)
    assert [event.kind for event in received] == [
        "browser_step",
        "browser_frame",
        "browser_finished",
    ]


async def test_final_channel_links_keep_only_this_runs_existing_views(store: _Store) -> None:
    await live_browse.open_view(RUN, CALL, _meta())
    await live_browse.open_view(RUN, CALL, _meta())
    await live_browse.open_view("another-run", "private", _meta())
    assert await live_browse.view_links(RUN) == (live_browse.link(RUN, CALL),)
    del store.values[_key("meta")]
    assert await live_browse.view_links(RUN) == ()
    assert f"browse:{RUN}:views" in store.expiries


async def test_final_links_are_bounded_and_survive_no_streaming_observer(store: _Store) -> None:
    for index in range(40):
        await live_browse.open_view(RUN, f"window-{index}", _meta())
    assert len(store.lists[f"browse:{RUN}:views"]) == 32
    assert await live_browse.view_links(RUN) == tuple(
        live_browse.link(RUN, f"window-{index}") for index in range(32, 40)
    )


async def test_link_lookup_failure_does_not_erase_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock(spec=RedisClient)
    client.list_range = AsyncMock(side_effect=ConnectionError("offline"))
    monkeypatch.setattr(live_browse, "_redis", client)
    assert await live_browse.view_links(RUN) == ()


async def test_link_lookup_without_redis_is_unavailable(no_redis: None) -> None:
    assert await live_browse.view_links(RUN) == ()
    assert await live_browse.latest_view(RUN) is None


async def test_the_latest_view_is_the_newest_still_open(store: _Store) -> None:
    assert await live_browse.latest_view(RUN) is None
    await live_browse.open_view(RUN, "first", _meta())
    await live_browse.open_view(RUN, "second", _meta())
    assert await live_browse.latest_view(RUN) == "second"
    del store.values[f"browse:{RUN}:second:meta"]
    assert await live_browse.latest_view(RUN) == "first"


async def test_a_latest_view_lookup_failure_reads_as_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock(spec=RedisClient)
    client.list_range = AsyncMock(side_effect=ConnectionError("offline"))
    monkeypatch.setattr(live_browse, "_redis", client)
    assert await live_browse.latest_view(RUN) is None


async def test_owned_pointer_is_ephemeral_and_fenced_by_actor_environment_driver_and_tab(
    monkeypatch,
):

    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    environment, token = uuid.uuid4(), uuid.uuid4()
    values = {}
    client = MagicMock(spec=RedisClient)

    async def put(key, value, ttl):
        assert ttl == 3
        values[key] = value
        return True

    async def get(key):
        return values.get(key)

    client.set, client.get = AsyncMock(side_effect=put), AsyncMock(side_effect=get)
    monkeypatch.setattr(live_browse, "_redis", client)
    event = BrowserEvent(kind="browser_pointer", call_id="actual-call", step=2, x=0.3, y=0.6)
    await live_browse.publish_environment_pointer(ctx, environment, token, "main", event)
    actual = await live_browse.environment_pointer(ctx, environment, token, "main")
    assert actual.x == 0.3 and actual.y == 0.6 and actual.call_id == "actual-call"
    assert actual.environment_id == environment and actual.tab_id == "main"
    assert await live_browse.environment_pointer(ctx, environment, uuid.uuid4(), "main") is None
    assert await live_browse.environment_pointer(ctx, uuid.uuid4(), token, "main") is None
    assert await live_browse.environment_pointer(ctx, environment, token, "other") is None
    other = Principal(
        user_id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await live_browse.environment_pointer(other, environment, token, "main") is None
    other = Principal(
        user_id=ctx.user_id,
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await live_browse.environment_pointer(other, environment, token, "main") is None
    values.clear()
    assert await live_browse.environment_pointer(ctx, environment, token, "main") is None
    assert "lease_token" not in actual.model_dump_json()


async def test_owned_pointer_ignores_non_coordinates_and_handles_redis_loss(monkeypatch):
    from redis.exceptions import RedisError

    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    identity, token = uuid.uuid4(), uuid.uuid4()
    event = BrowserEvent(kind="browser_pointer", call_id="call", step=1, x=0.2, y=0.4)
    monkeypatch.setattr(live_browse, "_redis", None)
    await live_browse.publish_environment_pointer(ctx, identity, token, "main", event)
    assert await live_browse.environment_pointer(ctx, identity, token, "main") is None
    client = MagicMock(spec=RedisClient)
    client.set = AsyncMock(side_effect=RedisError("private-error"))
    client.get = AsyncMock(side_effect=RedisError("private-error"))
    monkeypatch.setattr(live_browse, "_redis", client)
    await live_browse.publish_environment_pointer(
        ctx, identity, token, "main", event.model_copy(update={"x": None})
    )
    client.set.assert_not_awaited()
    await live_browse.publish_environment_pointer(ctx, identity, token, "main", event)
    assert await live_browse.environment_pointer(ctx, identity, token, "main") is None
    client.get = AsyncMock(return_value="bad-json")
    assert await live_browse.environment_pointer(ctx, identity, token, "main") is None
    client.get = AsyncMock(return_value=event.model_dump_json())
    assert await live_browse.environment_pointer(ctx, identity, token, "main") is None


async def test_finished_browse_clears_only_its_own_ephemeral_pointer(monkeypatch):

    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    identity, token = uuid.uuid4(), uuid.uuid4()
    client = MagicMock(spec=RedisClient)
    pointer = BrowserEvent(kind="browser_pointer", call_id="first-call", step=1, x=0.2, y=0.4)
    raw = pointer.model_dump_json()
    client.get = AsyncMock(return_value=raw)
    client.delete_if_equal = AsyncMock(return_value=True)
    monkeypatch.setattr(live_browse, "_redis", client)
    finished = BrowserEvent(kind="browser_finished", call_id="other-call", step=2, outcome="done")
    await live_browse.publish_environment_pointer(ctx, identity, token, "main", finished)
    client.delete_if_equal.assert_not_awaited()
    await live_browse.publish_environment_pointer(
        ctx, identity, token, "main", finished.model_copy(update={"call_id": "first-call"})
    )
    client.delete_if_equal.assert_awaited_once_with(
        live_browse._environment_pointer_key(ctx, identity, token, "main"), raw
    )


@pytest.mark.parametrize("failure", ["redis", "invalid"])
async def test_finished_pointer_cleanup_failure_keeps_other_views_usable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    from redis.exceptions import RedisError

    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    client = MagicMock(spec=RedisClient)
    client.get = AsyncMock(
        side_effect=RedisError("private-redis-detail") if failure == "redis" else None,
        return_value="private-invalid-pointer",
    )
    client.delete_if_equal = AsyncMock()
    monkeypatch.setattr(live_browse, "_redis", client)
    await live_browse.publish_environment_pointer(
        ctx,
        uuid.uuid4(),
        uuid.uuid4(),
        "main",
        BrowserEvent(kind="browser_finished", call_id="finished-call", step=2, outcome="done"),
    )
    client.delete_if_equal.assert_not_awaited()
    assert "environment_pointer_clear_unavailable" in caplog.text
    assert "private-" not in caplog.text
