"""Work made from a room's messages: who has it and where it stands (#3902).

The task itself is an ordinary one, on the room's own board in Tables, so its
history, assignment and agent runs are the ones every task has. This keeps which
message it came from. An agent's result goes to the person who gave it the task for
review; nothing it wrote with their access is posted to the room for them.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.repositories import room_activity_repo
from app.repositories import task as task_repo
from app.schemas.room_activity import RoomActivity, RoomTaskCreate
from app.schemas.task import TaskCreate, TaskFields, TaskStatus, TaskUpdate
from app.services.room import RoomService
from app.services.room_activity import RoomActivityService
from app.services.tasks import TaskService

DESCRIPTION_MAX = 9000


class RoomTaskService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.tasks = TaskService(db)

    async def create(
        self, ctx: AuthContext, room_id: UUID, message_id: UUID, data: RoomTaskCreate
    ) -> RoomActivity:
        """Give a message to a person in the room, or to an agent to work on now.

        Raises:
            NotFoundError: The room or the message is not this person's to read, or
                they may not edit tables.
            BadRequestError: The person is not in the room or cannot edit its tasks.
        """
        await RoomService(self.db).entered(ctx, room_id, writing=True)
        message = await room_activity_repo.shown_message(
            self.db, room_id=room_id, message_id=message_id, reader_id=ctx.subject_id
        )
        if message is None:
            raise NotFoundError(message="Message not found in this room")
        task = await self.tasks.create(
            ctx,
            TaskCreate(
                title=data.title,
                description=message.content[:DESCRIPTION_MAX],
                scope="room",
                scope_id=room_id,
                # An agent's work has a person behind it, whose access it uses.
                assignee_user_id=data.assignee_user_id or ctx.subject_id,
                assignee_agent_id=data.assignee_agent_id,
                due_at=data.due_at,
            ),
        )
        link = await task_repo.link(self.db, task.id)
        if link is None:
            raise RuntimeError("Task record was created without its lifecycle binding")
        link.room_message_id = message.id
        await task_repo.flush(self.db)
        return await RoomActivityService(self.db).read(ctx, room_id)

    async def start(self, ctx: AuthContext, room_id: UUID, data: RoomTaskCreate) -> RoomActivity:
        """Give out work nobody has written about yet: its title is posted as a message.

        Raises:
            NotFoundError: No such room, or this person is not in it or may not edit tables.
            BadRequestError: The room is archived, or the person given it is not in the
                room or cannot edit its tasks.
        """
        message_id = await RoomActivityService(self.db).say(ctx, room_id, data.title)
        return await self.create(ctx, room_id, message_id, data)

    async def set_status(
        self, ctx: AuthContext, room_id: UUID, task_id: UUID, status: TaskStatus
    ) -> RoomActivity:
        """Move a task from where the room sees it. Its table shows the same record.

        Raises:
            NotFoundError: The room or the task is not this person's to read.
        """
        await RoomService(self.db).entered(ctx, room_id, writing=True)
        task = await self.tasks.get(ctx, task_id)
        if task.scope != "room" or task.scope_id != room_id:
            raise NotFoundError(message="Task not found")
        fields = task.model_dump(include=set(TaskFields.model_fields)) | {"status": status}
        await self.tasks.update(
            ctx, task_id, TaskUpdate.model_validate({**fields, "expected_revision": task.revision})
        )
        return await RoomActivityService(self.db).read(ctx, room_id)
