"""Room messages: sent when their hour comes, and told to the room's people (#3902)."""

from app.db.session import get_worker_db_context
from app.repositories import room_call as room_call_repo
from app.services.room_call import RoomCallService
from app.services.room_push import RoomPushService
from app.services.room_schedule import RoomScheduleService
from app.worker.jobs import SendRoomPost, TellRoom


async def send_room_post(payload: SendRoomPost) -> None:
    async with get_worker_db_context() as db:
        await RoomScheduleService(db).send(payload.post_id)


async def end_abandoned_calls() -> int:
    async with get_worker_db_context() as db:
        unfinished = await room_call_repo.unfinished(db)
    ended = 0
    for call_id, room_id, organization_id in unfinished:
        async with get_worker_db_context() as db:
            ended += await RoomCallService(db).end_abandoned(organization_id, room_id, call_id)
    return ended


async def tell_room(payload: TellRoom) -> None:
    async with get_worker_db_context() as db:
        push = RoomPushService(db)
        if payload.user_id is None:
            await push.tell(payload.organization_id, payload.message_id)
        else:
            await push.tell_one(payload.organization_id, payload.message_id, payload.user_id)
