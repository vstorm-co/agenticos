"""Who has a conversation open, and the news that somebody started a turn in it.

A project's chat is several people's, at once. Each of their sockets that has the
conversation open is in its room: its presence is kept in Redis with a heartbeat,
one entry per socket, so a person with the chat open in two tabs stays here when
they close one,
and the room's channel says when the people in it change and when a turn begins -
so the others can show who is here, and follow the answer as it is written rather
than finding it on their next reload.

Redis rather than the process, for the reason `live_turn` gives: the people in one
room are on whichever API instances the load balancer gave them. Presence expires
on its own, so a socket that died without leaving drops out within `PRESENCE_TTL`.
Each call is bounded and its failures logged once a while, as `redis_view` says;
the subscription itself is open-ended, since a quiet room is not a failing one.
"""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncGenerator, Mapping, Sequence
from typing import Any
from uuid import UUID

from app.clients.redis import RedisClient
from app.services import redis_view

logger = logging.getLogger(__name__)

PRESENCE_TTL = 45
"""Seconds a person counts as here after their socket last said so."""

HEARTBEAT_SECONDS = 20
"""How often an open socket says it is still here - well inside the TTL."""

PRESENCE = "presence"
TURN_BEGUN = "turn_begun"
TYPING = "typing"
REMOVED = "room_removed"
REACTIONS = "room_reactions"
NEXT_STEPS = "next_steps"
MESSAGE = "message"
APPROVAL_DECIDED = "approval_decided"
MEMBER_LEFT = "member_left"
ACTIVITY = "room_activity"
CALL_PEER = "call_peer"
CALL_SIGNAL = "call_signal"
READ = "room_read"
# Said by the listener itself, first: the room is heard from here on.
LISTENING = "listening"

_redis: RedisClient | None = None


def configure(redis: RedisClient | None) -> None:
    """Hand over the shared Redis client, or withdraw it with `None`."""
    global _redis
    _redis = redis


def _here(conversation_id: str) -> str:
    return f"room:{conversation_id}:here"


def _channel(conversation_id: str) -> str:
    return f"room:{conversation_id}:events"


def _entry(user_id: UUID, socket: str) -> str:
    return f"{user_id}:{socket}"


async def join(conversation_id: str, user_id: UUID, socket: str) -> None:
    """Count this socket's person as here, and tell the room. Also the heartbeat. Never raises."""
    if _redis is None:
        return
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            pipe = _redis.raw.pipeline()
            pipe.hset(_here(conversation_id), _entry(user_id, socket), str(time.time()))
            pipe.expire(_here(conversation_id), PRESENCE_TTL * 4)
            await pipe.execute()
    except Exception as error:
        redis_view.failed(logger, "chat_room_join_failed", error)
        return
    await _announce(conversation_id, PRESENCE)


async def leave(conversation_id: str, user_id: UUID, socket: str) -> None:
    """Stop counting this socket, and tell the room. Never raises.

    The person stays here while another of their sockets has the room open.
    """
    if _redis is None:
        return
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _redis.raw.hdel(_here(conversation_id), _entry(user_id, socket))
    except Exception as error:
        redis_view.failed(logger, "chat_room_leave_failed", error)
    await _announce(conversation_id, PRESENCE)


async def present(conversation_id: str) -> list[UUID]:
    """The people with a socket that has the conversation open, as of the last heartbeat.

    Each once, however many of their sockets are in the room.
    """
    if _redis is None:
        return []
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            seen = await _redis.hash_all(_here(conversation_id))
    except Exception as error:
        redis_view.failed(logger, "chat_room_presence_failed", error)
        return []
    return _people(seen)


async def present_in(conversation_ids: Sequence[str]) -> dict[str, list[UUID]]:
    """`present` for each of a page of conversations, in one round trip.

    An empty answer when Redis cannot say: the rooms are a view, and a list of
    chats is still a list without them.
    """
    if _redis is None or not conversation_ids:
        return {}
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            pipe = _redis.raw.pipeline()
            for conversation_id in conversation_ids:
                pipe.hgetall(_here(conversation_id))
            rooms = await pipe.execute()
    except Exception as error:
        redis_view.failed(logger, "chat_room_presence_failed", error)
        return {}
    return {
        conversation_id: _people(seen)
        for conversation_id, seen in zip(conversation_ids, rooms, strict=True)
    }


def _people(seen: Mapping[str, str]) -> list[UUID]:
    cutoff = time.time() - PRESENCE_TTL
    here: list[UUID] = []
    for entry, at in seen.items():
        with contextlib.suppress(ValueError):
            person = UUID(str(entry).partition(":")[0])
            if float(at) >= cutoff and person not in here:
                here.append(person)
    return here


async def turn_begun(conversation_id: str, user_id: UUID) -> None:
    """Tell the room somebody started a turn, so the others follow it. Never raises."""
    await _announce(conversation_id, TURN_BEGUN, by=str(user_id))


async def typing(conversation_id: str, user_id: UUID, thread_id: UUID | None = None) -> None:
    """Tell the room somebody is writing a message, as a messenger does. Never raises.

    Nothing is kept: the next one comes within a few seconds while they type,
    and the others stop showing it when none has.
    """
    thread = {"thread_id": str(thread_id)} if thread_id else {}
    await _announce(conversation_id, TYPING, by=str(user_id), **thread)


async def removed(conversation_id: str, message_ids: list[UUID], reader: UUID | None) -> None:
    await _announce(
        conversation_id,
        REMOVED,
        message_ids=[str(mid) for mid in message_ids],
        reader=str(reader) if reader else None,
    )


async def reactions(conversation_id: str, message_id: UUID) -> None:
    await _announce(conversation_id, REACTIONS, message_id=str(message_id))


async def member_left(conversation_id: str, user_id: UUID) -> None:
    """Wake the departing person's open sockets, including ongoing followers."""
    await _announce(conversation_id, MEMBER_LEFT, by=str(user_id))


async def next_steps(conversation_id: str, message_id: str, steps: list[str]) -> None:
    """Announce persisted suggestions for one answer, independently of its turn."""
    await _announce(conversation_id, NEXT_STEPS, message_id=message_id, steps=steps)


async def message(conversation_id: str, payload: dict[str, Any], *, socket: str) -> None:
    """Hand a room's new message to everybody with it open (#3902). Never raises.

    Said after the message is committed, so whoever reads it next finds it in the
    transcript too: one lost here is a message the others see on their next
    load rather than as it arrives. `socket` is the sending tab's, which shows
    its message already and is not told it twice.
    """
    await _announce(conversation_id, MESSAGE, message=payload, socket=socket)


async def activity(conversation_id: str) -> None:
    """Tell a room that what it keeps beside its messages changed: a pin, a vote, a task, a call.

    Names nothing: whoever hears it reads the room's activity again as themselves,
    since a hidden message or a post waiting to be sent is one reader's alone.
    """
    await _announce(conversation_id, ACTIVITY)


async def read(conversation_id: str, reader: dict[str, Any]) -> None:
    """Tell a room how far one of its people has read. Never raises.

    Carries the whole of it, unlike `activity`: everybody with the room open reads
    each message as it comes, and asking the server again for each of them would
    cost the square of the people there.
    """
    await _announce(conversation_id, READ, reader=reader)


def _in_call(conversation_id: str) -> str:
    return f"room:{conversation_id}:call"


async def call_join(conversation_id: str, user_id: UUID, socket: str) -> bool:
    """Count this socket as in the room's call. Also its heartbeat. Never raises.

    `False` when Redis could not be told: a call nobody can be introduced to.
    """
    if _redis is None:
        return False
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            pipe = _redis.raw.pipeline()
            pipe.hset(_in_call(conversation_id), socket, f"{user_id}:{time.time()}")
            pipe.expire(_in_call(conversation_id), PRESENCE_TTL * 4)
            await pipe.execute()
    except Exception as error:
        redis_view.failed(logger, "chat_room_call_join_failed", error)
        return False
    return True


async def call_leave(conversation_id: str, socket: str) -> None:
    """Take this socket out of the call, and tell the others to hang up on it. Never raises."""
    if _redis is None:
        return
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _redis.raw.hdel(_in_call(conversation_id), socket)
    except Exception as error:
        redis_view.failed(logger, "chat_room_call_leave_failed", error)
    await _announce(conversation_id, CALL_PEER, peer=socket, by=None)


async def call_peers(conversation_id: str) -> dict[str, UUID] | None:
    """The sockets in the room's call as of their last heartbeat, and whose each is.

    `None` when Redis could not say, which is not the same as nobody.
    """
    if _redis is None:
        return None
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            seen = await _redis.hash_all(_in_call(conversation_id))
    except Exception as error:
        redis_view.failed(logger, "chat_room_call_peers_failed", error)
        return None
    return _peers(seen)


async def in_calls(conversation_ids: Sequence[str]) -> dict[str, int]:
    """How many people talk in each of these rooms, in one round trip; a quiet room is absent."""
    if _redis is None or not conversation_ids:
        return {}
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            pipe = _redis.raw.pipeline()
            for conversation_id in conversation_ids:
                pipe.hgetall(_in_call(conversation_id))
            calls = await pipe.execute()
    except Exception as error:
        redis_view.failed(logger, "chat_room_call_peers_failed", error)
        return {}
    counts = {
        conversation_id: len(set(_peers(seen).values()))
        for conversation_id, seen in zip(conversation_ids, calls, strict=True)
    }
    return {conversation_id: count for conversation_id, count in counts.items() if count}


def _peers(seen: Mapping[str, str]) -> dict[str, UUID]:
    cutoff = time.time() - PRESENCE_TTL
    peers: dict[str, UUID] = {}
    for socket, entry in seen.items():
        with contextlib.suppress(ValueError):
            person, _, at = entry.partition(":")
            if float(at) >= cutoff:
                peers[socket] = UUID(person)
    return peers


async def call_joined(conversation_id: str, user_id: UUID, socket: str) -> None:
    """Tell the call a browser joined it, so the others expect its offer. Never raises."""
    await _announce(conversation_id, CALL_PEER, peer=socket, by=str(user_id))


async def call_signal(conversation_id: str, *, sender: str, to: str, signal: object) -> None:
    """Carry one browser's connection details to one other in the call. Never raises."""
    await _announce(conversation_id, CALL_SIGNAL, sender=sender, to=to, signal=signal)


async def approval_decided(
    conversation_id: str,
    *,
    approval_id: str,
    run_id: str,
    status: str,
    decided_by: dict[str, Any] | None,
) -> None:
    """Tell a room an agent's waiting call was answered, and by whom (#3902). Never raises.

    Said after the decision is committed. Everybody in the room sees the call
    waiting under the agent's answer, so everybody sees it answered at once,
    not on their next load. `decided_by` is the person as a chat draws them.
    """
    await _announce(
        conversation_id,
        APPROVAL_DECIDED,
        approval_id=approval_id,
        run_id=run_id,
        status=status,
        decided_by=decided_by,
    )


async def _announce(conversation_id: str, kind: str, **fields: Any) -> None:
    if _redis is None:
        return
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _redis.raw.publish(
                _channel(conversation_id), json.dumps({"type": kind, **fields})
            )
    except Exception as error:
        # Lost, and said so: a `turn_begun` that never went out is teammates
        # who never start following the answer.
        redis_view.failed(logger, "chat_room_announce_failed", error)


async def events(conversation_id: str) -> AsyncGenerator[dict[str, Any]]:
    """What happens in the room from now on: people coming and going, typing, writing, turns."""
    if _redis is None:
        return
    pubsub = _redis.raw.pubsub(ignore_subscribe_messages=True)
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await pubsub.subscribe(_channel(conversation_id))
    except Exception:
        # Raised, not swallowed: ending quietly read as the room having nothing
        # more to say, and the socket stopped listening for good. The listener
        # retries a failure, and logs it - see `AgentSession._in_room`.
        await pubsub.aclose()
        raise
    try:
        # What was written before now is not told here: whoever reads catches up on it.
        yield {"type": LISTENING}
        async for message in pubsub.listen():
            if message.get("type") != "message":
                continue
            try:
                event = json.loads(str(message["data"]))
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") in (
                PRESENCE,
                TURN_BEGUN,
                TYPING,
                REMOVED,
                REACTIONS,
                NEXT_STEPS,
                MESSAGE,
                APPROVAL_DECIDED,
                MEMBER_LEFT,
                ACTIVITY,
                READ,
                CALL_PEER,
                CALL_SIGNAL,
            ):
                yield event
    finally:
        await pubsub.aclose()
