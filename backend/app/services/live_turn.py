"""A chat turn that is still being written, for a person who comes back to it.

A turn outlives the socket it was asked on: the person opens another chat, the
tab is closed, the page is reloaded, and the agent finishes and saves the answer
anyway (`AgentSession.shutdown`). What they could not do was *watch* it again -
coming back showed the question and a note to check later, while the agent was
still reading files and running commands a click away.

So every frame of a running turn is also kept here, in Redis: appended to the
turn's trace and announced on its channel, each with a sequence number. Keyed by
the turn as well as the conversation, because two tabs can each start a turn in
one conversation, and sharing keys let the second wipe the first one's trace and
the first to finish end the other's for everybody following. The conversation's
`live` marker names the turn a follower should be shown - the latest - and a turn
ending takes the marker down only while it is still that turn's. A socket that asks to follow the conversation is sent the trace
and then the channel, and the sequence numbers are what make the seam exact - it
subscribes first, reads the trace, and forwards only what comes after the last
frame the trace held, so a frame published between the two is neither lost nor
shown twice.

Redis rather than the process the turn runs in, because the person's new socket
lands on whichever API instance the load balancer picks. Frames that ask the
person for something are not kept: live delegate questions and connection
requests wait on their original socket, and parked main-agent questions are
private to the person who started the run. The latter are recovered from the
saved transcript and answered through the run's API.
A turn's trace expires shortly after it ends, and an hour after its last frame
whatever happened; the transcript is the record, this is a view.

For a WebSocket turn, the live marker also identifies its owner and organization.
An authorized Stop sets a short-lived marker for that exact turn.
The original writer's heartbeat reads the request and cancels its own task.

A writer that dies mid-turn - the process killed, the instance gone - never ends
its trace, so the turn also has a short-lived `alive` key its writer renews while
it runs. A follower that hears nothing for a while asks after that key, and once
it is gone ends the follow as though the turn had ended: the transcript holds
whatever was saved, and the follower's chat stops waiting on an answer nobody is
writing any more.
"""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.clients.redis import RedisClient
from app.services import redis_view
from app.services.tool_visibility import shown_as

logger = logging.getLogger(__name__)

TTL_SECONDS = 3600
"""How long a turn's trace outlives its last frame, if nothing ends it first."""

ENDED_TTL_SECONDS = 120
"""How long a finished turn's trace is kept, for a follower already reading it."""

HISTORY_LIMIT = 20_000
"""Frames kept per turn. A long answer is thousands of text deltas; past this the oldest go."""

NOT_KEPT = frozenset(
    {
        "ask_user",
        "user_question_required",
        "run_answer_result",
        "connect_account",
        "computer_access",
        "user_prompt",
        "conversation_created",
        "steer_unapplied",
        "session_ready",
        "skills_unavailable",
    }
)
"""Frames meant for the socket that sent the message, not for someone watching.

A live question, a connection request or a request for the computer waits on
its original session. A parked question belongs to the person who started the
run and is recovered from its saved transcript; the prompt is already there;
`conversation_created` names a chat the follower already has open. Which skills
did not load names only those the person who asked may see, not every reader."""

LIVE_ONLY = frozenset({"browser_frame", "browser_pointer"})
"""Frames sent to whoever is following now and never kept in the trace.

A browse sends its screenshot about twelve times a second, each a full JPEG
data URL: kept, one long browse held hundreds of megabytes in the shared
Redis. Somebody arriving mid-browse is shown the next frame, a moment later -
an old one is no use to them."""

MAX_KEPT_BYTES = 256 * 1024
"""The largest frame the trace keeps. Anything bigger is still announced live,
for the same reason the frames above are: the trace is a replay of the turn's
text and steps, not an archive of what it showed."""

MAX_TRACE_BYTES = 16 * 1024 * 1024
"""How much one turn's trace keeps in all. Each frame is bounded above, and a
very long turn was not: its trace grew in the shared Redis until it expired.
Past this, frames are still announced live; save/error/completion markers are kept,
so somebody arriving late is shown the start, then what comes next, and reads
the rest from the transcript once the turn ends."""

ALIVE_TTL_SECONDS = 45
"""How long a turn counts as being written after its writer last said so."""

ALIVE_EVERY_SECONDS = 15
"""How often a writer says so - well inside the TTL, so a missed beat is not a death."""

STOP_POLL_SECONDS = 1.0
"""How often a controllable writer looks for a stop without blocking a Redis connection."""

NOTES_PER_LOOK = 20
"""How many notes from others in a room a writer takes in at once."""

QUIET_SECONDS = 5.0
"""How long a follower hears nothing before it asks whether the writer is still there."""

END = "turn_followed_to_end"
"""The frame type that closes a trace - sent to a follower as the turn being over."""

_redis: RedisClient | None = None


def configure(redis: RedisClient | None) -> None:
    """Hand over the shared Redis client, or withdraw it with `None`."""
    global _redis
    _redis = redis


@dataclass(frozen=True)
class TurnOwner:
    """Who controls a running WebSocket turn: the principal that started it.

    A turn in a room is the room's (#3902), so its marker names nobody: any member
    may stop it or add to it. Whether somebody is a member is the caller's check.
    """

    organization_id: UUID
    user_id: UUID | None

    def marker(self) -> str:
        return f"{self.organization_id}:{self.user_id or 'room'}"


@dataclass(eq=False)
class Turn:
    """One running turn's handle: what its frames are kept under."""

    conversation_id: str
    token: str
    # Two coroutines of one turn publish at once - a delegate's frames beside the
    # parent's - and each frame is numbered and then appended in two round trips:
    # without the lock the trace could hold seq 8 before seq 7.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    # The writer's renewal of `alive`, from `begin` to `end`.
    beat: asyncio.Task[None] | None = field(default=None, repr=False)
    run_id: UUID | None = None
    announced: set[str] = field(default_factory=set, repr=False)
    hear: Callable[[str], None] | None = field(default=None, repr=False)
    """Told each note somebody else in the room adds to this turn, in the writer's process."""

    def key(self, part: str) -> str:
        return f"turn:{self.conversation_id}:{self.token}:{part}"


def _live_key(conversation_id: str) -> str:
    """The conversation's running turns, oldest first - a list, not one value.

    Two teammates can each have a turn running in one chat. One value named only
    the newest, and the newer turn ending first took it down while the older was
    still being written, which then streamed to nobody.
    """
    return f"turn:{conversation_id}:live"


async def begin(conversation_id: str, *, owner: TurnOwner | None = None) -> Turn | None:
    """Start a trace for the conversation's new turn, and point followers at it.

    `None` without Redis, or when it refused: the turn runs either way, unwatched.
    Never raises.
    """
    if _redis is None:
        return None
    turn = Turn(conversation_id, uuid.uuid4().hex)
    marker = owner.marker() if owner is not None else "1"
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            pipe = _redis.raw.pipeline()
            pipe.rpush(_live_key(conversation_id), turn.token)
            pipe.expire(_live_key(conversation_id), TTL_SECONDS)
            pipe.set(turn.key("alive"), marker, ex=ALIVE_TTL_SECONDS)
            await pipe.execute()
    except Exception as error:
        redis_view.failed(logger, "live_turn_begin_failed", error)
        return None
    writer = asyncio.current_task() if owner is not None else None
    turn.beat = asyncio.create_task(_keep_alive(turn, marker, writer))
    return turn


async def _keep_alive(turn: Turn, marker: str, writer: asyncio.Task[object] | None) -> None:
    """Renew the trace and accept a remote stop while its writer is running."""
    assert _redis is not None
    loop = asyncio.get_running_loop()
    renew_at = loop.time() + ALIVE_EVERY_SECONDS
    interval = ALIVE_EVERY_SECONDS if writer is None else STOP_POLL_SECONDS
    while True:
        await asyncio.sleep(interval)
        if writer is not None:
            try:
                async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
                    stop = await _redis.raw.get(turn.key("stop"))
            except Exception as error:
                redis_view.failed(logger, "live_turn_stop_read_failed", error)
            else:
                if stop:
                    if not writer.cancelling():
                        writer.cancel()
                    return
            await _hear_notes(turn)
            if loop.time() < renew_at:
                continue
        renew_at = loop.time() + ALIVE_EVERY_SECONDS
        try:
            async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
                await _redis.raw.set(turn.key("alive"), marker, ex=ALIVE_TTL_SECONDS)
        except Exception as error:
            redis_view.failed(logger, "live_turn_alive_failed", error)


async def may_stop(conversation_id: str, token: str, owner: TurnOwner) -> bool:
    """Whether this exact live turn belongs to the authenticated principal."""
    if _redis is None:
        return False
    turn = Turn(conversation_id, token)
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            return await _redis.raw.get(turn.key("alive")) == owner.marker()
    except Exception as error:
        redis_view.failed(logger, "live_turn_owner_failed", error)
        return False


async def request_stop(conversation_id: str, token: str, owner: TurnOwner) -> bool:
    """Request a stop from the original writer after checking this turn's owner."""
    if not await may_stop(conversation_id, token, owner):
        return False
    assert _redis is not None
    stop = Turn(conversation_id, token).key("stop")
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            # The writer can retry a failed read without consuming the request.
            await _redis.raw.set(stop, "1", ex=ALIVE_TTL_SECONDS)
    except Exception as error:
        redis_view.failed(logger, "live_turn_stop_failed", error)
        return False
    return True


async def add_note(conversation_id: str, token: str, owner: TurnOwner, text: str) -> bool:
    """Leave a note for the turn's writer to hand to its agent. Never raises.

    `False` when the turn is over or not this caller's to add to.
    """
    if not await may_stop(conversation_id, token, owner):
        return False
    assert _redis is not None
    notes = Turn(conversation_id, token).key("notes")
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            pipe = _redis.raw.pipeline()
            pipe.rpush(notes, text)
            pipe.expire(notes, ALIVE_TTL_SECONDS)
            await pipe.execute()
    except Exception as error:
        redis_view.failed(logger, "live_turn_note_failed", error)
        return False
    return True


async def _hear_notes(turn: Turn) -> None:
    """Hand the writer what others in the room added since the last look."""
    if turn.hear is None:
        return
    assert _redis is not None
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            notes = await _redis.raw.lpop(turn.key("notes"), NOTES_PER_LOOK)
    except Exception as error:
        redis_view.failed(logger, "live_turn_notes_read_failed", error)
        return
    for note in notes or []:
        turn.hear(str(note))


async def publish(turn: Turn, kind: str, data: Any) -> None:
    """Keep and announce one frame of the running turn. Never raises."""
    if _redis is None or kind in NOT_KEPT:
        return
    await _append(turn, kind, data, ttl=TTL_SECONDS)


async def end(
    turn: Turn, *, run_id: str | None = None, stopped: bool = False, parked: bool = False
) -> None:
    """Close the turn's trace: its followers stop, and it expires soon after. Never raises.

    Only this turn leaves the conversation's running ones: another somebody
    started, before or after it, is still being written and still followed.
    `run_id` identifies a terminal run for followers with an older conversation list.
    """
    if _redis is None:
        return
    beat, turn.beat = turn.beat, None
    if beat is not None:
        beat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beat
    await _forget(turn)
    data: dict[str, str | bool] = {"conversation_id": turn.conversation_id}
    if run_id is not None:
        data["run_id"] = run_id
    if stopped:
        data["stopped"] = True
    if parked:
        data["parked"] = True
    await _append(turn, END, data, ttl=ENDED_TTL_SECONDS)
    with contextlib.suppress(Exception):
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _redis.raw.delete(turn.key("alive"), turn.key("stop"), turn.key("notes"))


async def _forget(turn: Turn) -> None:
    """Take the turn off the conversation's running ones. Never raises.

    Also done by whoever reads a turn's end: `end` doing it can time out while
    the end itself is kept, and an ended turn still listed hid an older one
    still running from everybody following the conversation.
    """
    assert _redis is not None
    with contextlib.suppress(Exception):
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _redis.raw.lrem(_live_key(turn.conversation_id), 0, turn.token)


async def _append(turn: Turn, kind: str, data: Any, *, ttl: int) -> None:
    assert _redis is not None
    try:
        async with turn.lock, asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _numbered_append(turn, kind, data, ttl=ttl)
    except Exception as error:
        redis_view.failed(logger, "live_turn_publish_failed", error)


async def _numbered_append(turn: Turn, kind: str, data: Any, *, ttl: int) -> None:
    assert _redis is not None
    numbering = _redis.raw.pipeline()
    numbering.incr(turn.key("seq"))
    numbering.get(turn.key("kept"))
    seq, kept = await numbering.execute()
    body = json.dumps({"seq": seq, "type": kind, "data": data}, default=str)
    trace = turn.key("trace")
    pipe = _redis.raw.pipeline()
    if kind == END or (
        kind not in LIVE_ONLY
        and len(body) <= MAX_KEPT_BYTES
        and (
            kind in {"message_saved", "complete", "error"}
            or int(kept or 0) + len(body) <= MAX_TRACE_BYTES
        )
    ):
        pipe.rpush(trace, body)
        pipe.ltrim(trace, -HISTORY_LIMIT, -1)
        pipe.expire(trace, ttl)
        pipe.incrby(turn.key("kept"), len(body))
    pipe.expire(turn.key("kept"), ttl)
    pipe.expire(turn.key("seq"), ttl)
    # The conversation's list of running turns lives as long as one of them is
    # still writing: set only at `begin`, it expired under a turn longer than an
    # hour, which nobody returning could then follow.
    if kind != END:
        pipe.expire(_live_key(turn.conversation_id), ttl)
    # An abrupt process exit skips the transcript writer. Leave the last step
    # names discoverable by run after its heartbeat expires, without arguments or results.
    if turn.run_id is not None:
        steps = _step_key(turn.conversation_id, turn.run_id)
        if (name := _step_name(turn, kind, data)) is not None:
            pipe.rpush(steps, name[:128])
            pipe.ltrim(steps, -64, -1)
            pipe.expire(steps, ttl)
        elif kind == END:
            pipe.expire(steps, ttl)
    pipe.publish(turn.key("events"), body)
    await pipe.execute()


def _step_name(turn: Turn, kind: str, data: object) -> str | None:
    """A long argument stream may stop before the full tool call arrives.

    A private call leaves no name: these are read back by every reader of the
    transcript, whoever the turn was hidden from.
    """
    if kind not in {"part_start", "tool_call"} or not isinstance(data, dict):
        return None
    if shown_as(data.get("ui_visibility")) == "private":
        return None
    name = data.get("tool_name")
    if not isinstance(name, str) or not name:
        return None
    call_id = data.get("tool_call_id")
    if isinstance(call_id, str):
        if kind == "part_start":
            turn.announced.add(call_id)
        elif call_id in turn.announced:
            turn.announced.remove(call_id)
            return None
    return name


def _step_key(conversation_id: str, run_id: UUID) -> str:
    return f"turn:{conversation_id}:run:{run_id}:steps"


async def recent_steps(conversation_id: UUID, run_id: UUID) -> list[str]:
    """Recent tool names only, for an authorized transcript missing its answer."""
    if _redis is None:
        return []
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            return await _redis.list_range(_step_key(str(conversation_id), run_id))
    except Exception as error:
        redis_view.failed(logger, "live_turn_steps_failed", error)
        return []


async def live_token(conversation_id: str) -> str | None:
    """The newest turn being written in the conversation now, or `None` for none."""
    if _redis is None:
        return None
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            running = await _redis.list_range(_live_key(conversation_id))
            for token in reversed(running):
                if await _alive(Turn(conversation_id, token)):
                    return token
    except Exception as error:
        # Following is a view, as everything else here: Redis being away must
        # not close the chat socket that asked - it reads as nothing running.
        redis_view.failed(logger, "live_turn_is_live_failed", error)
        return None
    return None


def _replay(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Batch adjacent text for late readers. The live cursor is the last included sequence."""
    replay: list[dict[str, Any]] = []
    for frame in frames:
        data = frame.get("data")
        if (
            replay
            and frame["type"] in ("text_delta", "thinking_delta")
            and replay[-1]["type"] == frame["type"]
            and isinstance(data, dict)
            and isinstance(previous := replay[-1].get("data"), dict)
            and data.keys() == previous.keys() == {"index", "content"}
            and data["index"] == previous["index"]
            and isinstance(previous["content"], str)
            and isinstance(data["content"], str)
            and len(previous["content"]) + len(data["content"]) <= 8192
        ):
            replay[-1] = {
                **frame,
                "data": {**data, "content": previous["content"] + data["content"]},
            }
        else:
            replay.append(frame)
    return replay


async def follow(conversation_id: str, token: str) -> AsyncGenerator[dict[str, Any]]:
    """Follow an unfinished turn, or tell the reader to reload a finished transcript.

    A terminal trace with a message_saved frame yields only END: its answer is
    persisted and replaying its earlier frames would animate it as a new answer.
    Otherwise, send the trace so far and then the frames arriving live.

    Ends after the frame that closes the turn. Each frame is `{"seq", "type",
    "data"}`, as the turn's socket sent it. Ends early, without that frame, when
    Redis goes away or the turn's writer has: following is a view, and the
    follower then says the turn is over rather than leave the reader's chat
    waiting on it.
    """
    if _redis is None:
        return
    turn = Turn(conversation_id, token)
    pubsub = _redis.raw.pubsub(ignore_subscribe_messages=True)
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await pubsub.subscribe(turn.key("events"))
            trace = await _redis.list_range(turn.key("trace"))
        frames = [frame for raw in trace if (frame := _frame(raw)) is not None]
        finished = next(
            (frame for frame in reversed(frames) if frame["type"] in {"complete", END}), None
        )
        if finished is not None and any(frame["type"] == "message_saved" for frame in frames):
            # The transcript already holds this answer. Replaying it as live
            # frames would create an empty bubble and type it out again.
            await _forget(turn)
            data: dict[str, str | bool] = {"conversation_id": conversation_id}
            payload = finished.get("data")
            if isinstance(payload, dict):
                if isinstance(run_id := payload.get("run_id"), str):
                    data["run_id"] = run_id
                if payload.get("stopped") is True:
                    data["stopped"] = True
                if payload.get("parked") is True:
                    data["parked"] = True
            yield {
                "seq": finished["seq"],
                "type": END,
                "data": data,
            }
            return
        last = 0
        for frame in _replay(frames):
            last = frame["seq"]
            yield frame
            if frame["type"] == END:
                await _forget(turn)
                return
        if not await _alive(turn):
            return
        while True:
            message = await pubsub.get_message(timeout=QUIET_SECONDS)
            if message is None:
                if not await _alive(turn):
                    return
                continue
            frame = _frame(str(message["data"]))
            if frame is None or frame["seq"] <= last:
                continue
            last = frame["seq"]
            yield frame
            if frame["type"] == END:
                await _forget(turn)
                return
    except Exception as error:
        redis_view.failed(logger, "live_turn_follow_failed", error)
    finally:
        with contextlib.suppress(Exception):
            await pubsub.aclose()


async def _alive(turn: Turn) -> bool:
    """Whether the turn's writer still says it is writing - and if not, forget the turn.

    Forgotten for everybody, so the next person to open the chat is not sent to
    follow it in turn: its writer is gone, and nothing else would take it off
    the conversation's running ones until they expired an hour later.
    """
    assert _redis is not None
    async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
        alive = await _redis.raw.exists(turn.key("alive"))
    if not alive:
        await _forget(turn)
    return bool(alive)


def _frame(raw: str) -> dict[str, Any] | None:
    try:
        frame = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(frame, dict) or not isinstance(frame.get("seq"), int):
        return None
    return frame


@contextlib.asynccontextmanager
async def in_worker() -> AsyncGenerator[None]:
    """Own the worker's live chat transport until its agent tasks have drained."""
    from app.services import chat_room

    client = RedisClient()
    await client.connect()
    configure(client)
    chat_room.configure(client)
    try:
        yield
    finally:
        chat_room.configure(None)
        configure(None)
        await client.close()
