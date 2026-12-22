"""Room messages whose hour has come (#3902)."""

from app.db.session import get_worker_db_context
from app.services.room_schedule import RoomScheduleService
from app.worker.jobs import SendRoomPost


async def send_room_post(payload: SendRoomPost) -> None:
    async with get_worker_db_context() as db:
        await RoomScheduleService(db).send(payload.post_id)
