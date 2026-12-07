"""Exercise trace persistence and writer control against real Redis."""

import asyncio
import json
from uuid import uuid4

import pytest

from app.clients.redis import RedisClient
from app.services import live_turn

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("saved", [True, False])
async def test_a_full_trace_retains_its_outcome_without_replaying_a_saved_answer(
    saved: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = RedisClient()
    await client.connect()
    turn: live_turn.Turn | None = None
    try:
        if not await client.ping():
            pytest.skip("No Redis reachable")
        monkeypatch.setattr(live_turn, "_redis", client)
        conversation_id = str(uuid4())
        turn = await live_turn.begin(conversation_id)
        assert turn is not None
        await live_turn.publish(turn, "text_delta", {"content": "kept answer"})
        await client.set(turn.key("kept"), str(live_turn.MAX_TRACE_BYTES))
        await live_turn.publish(turn, "text_delta", {"content": "over budget"})
        outcome = "message_saved" if saved else "error"
        await live_turn.publish(
            turn, outcome, {"message_id": str(uuid4())} if saved else {"message": "not saved"}
        )
        await live_turn.publish(turn, "complete", {})
        await live_turn.end(turn)
        kept = [json.loads(raw)["type"] for raw in await client.list_range(turn.key("trace"))]
        assert kept == ["text_delta", outcome, "complete", live_turn.END]
        followed = [frame["type"] async for frame in live_turn.follow(conversation_id, turn.token)]
        assert followed == ([live_turn.END] if saved else kept)
    finally:
        if turn is not None:
            if turn.beat is not None:
                await live_turn.end(turn)
            await client.raw.delete(
                f"turn:{turn.conversation_id}:live",
                *(turn.key(part) for part in ("trace", "events", "alive", "seq", "kept")),
            )
        await client.close()


async def test_stop_reaches_only_the_writer_after_the_original_live_ttl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = RedisClient()
    await client.connect()
    conversation_id = str(uuid4())
    owner = live_turn.TurnOwner(uuid4(), uuid4())
    started: asyncio.Future[live_turn.Turn] = asyncio.get_running_loop().create_future()

    async def write() -> None:
        turn = await live_turn.begin(conversation_id, owner=owner)
        assert turn is not None
        started.set_result(turn)
        try:
            await asyncio.Event().wait()
        finally:
            await live_turn.end(turn)

    try:
        if not await client.ping():
            pytest.skip("No Redis reachable")
        monkeypatch.setattr(live_turn, "_redis", client)
        monkeypatch.setattr(live_turn, "ALIVE_TTL_SECONDS", 1)
        monkeypatch.setattr(live_turn, "ALIVE_EVERY_SECONDS", 0.25)
        monkeypatch.setattr(live_turn, "STOP_POLL_SECONDS", 0.05)
        async with asyncio.TaskGroup() as tasks, asyncio.timeout(3):
            writer = tasks.create_task(write())
            target = await started
            # A browser opened later must still discover and own this quiet turn.
            await asyncio.sleep(1.25)
            assert await live_turn.live_token(conversation_id) == target.token
            assert await live_turn.may_stop(conversation_id, target.token, owner)
            newer = await live_turn.begin(conversation_id, owner=owner)
            assert newer is not None
            try:
                assert await live_turn.live_token(conversation_id) == newer.token
                assert await live_turn.request_stop(conversation_id, target.token, owner)
                with pytest.raises(asyncio.CancelledError):
                    await writer
                assert await live_turn.live_token(conversation_id) == newer.token
                assert not await live_turn.may_stop(conversation_id, target.token, owner)
            finally:
                await live_turn.end(newer)
                await client.raw.delete(
                    *(turn.key("trace") for turn in (target, newer)),
                    *(turn.key("seq") for turn in (target, newer)),
                    *(turn.key("kept") for turn in (target, newer)),
                )
    finally:
        await client.close()
