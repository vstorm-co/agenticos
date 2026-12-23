"""Room messages: sent when their hour comes, and told to the room's people (#3902)."""

from app.db.session import get_worker_db_context
from app.services.room_push import RoomPushService
from app.services.room_schedule import RoomScheduleService
from app.worker.jobs import SendRoomPost, TellRoom


async def send_room_post(payload: SendRoomPost) -> None:
    async with get_worker_db_context() as db:
        await RoomScheduleService(db).send(payload.post_id)


async def tell_room(payload: TellRoom) -> None:
    async with get_worker_db_context() as db:
        push = RoomPushService(db)
        if payload.user_id is None:
            await push.tell(payload.organization_id, payload.message_id)
        else:
            await push.tell_one(payload.organization_id, payload.message_id, payload.user_id)
