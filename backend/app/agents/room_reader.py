"""An agent reading the room it works in.

A question asked in a room starts with that room's recent messages, or with its
thread. What it is about is often elsewhere in the same room: another thread, last
month's file. These tools open any of it, a window at a time. Added to every run in
a room, for the reason `start_poll` is: nowhere else is there a room to read.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from pydantic_ai import RunContext, Tool, ToolReturn
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.workspaces import Workspace
from pydantic_ai_harness import GuardrailResult

from app.agents.capabilities._failures import steer
from app.agents.deps import AgentDeps
from app.agents.untrusted_text import as_data
from app.core.config import settings
from app.db.models.chat_file import ChatFile
from app.repositories.room_reading import RoomFile, RoomLine
from app.services.attachments import AttachmentRouter, inline_images, refused_by, workspace_path
from app.services.room_reading import RoomReading

READ_ROOM = "read_room"
OPEN_ROOM_FILE = "open_room_file"

_MAX_LINES = 50
_MAX_LINE_CHARS = 1500
_MAX_WINDOW_CHARS = 16000

_NO_ROOM = (
    "Nothing here has that id, or this room can no longer be read. Take ids from `read_room`."
)


def _id(value: str) -> UUID | None:
    try:
        return UUID(value.strip())
    except ValueError:
        return None


def _window(text: str, offset: int) -> str:
    """One window of a long text, saying where the next one starts."""
    end = offset + _MAX_WINDOW_CHARS
    if end >= len(text):
        return text[offset:]
    return f"{text[offset:end]}\n[{len(text) - end} characters left: pass offset={end}]"


def _file(file: RoomFile) -> str:
    return f"  file {file.id}: {file.filename} ({file.mime_type}, {file.size} bytes)"


def _line(line: RoomLine, *, in_thread: bool, everywhere: bool) -> str:
    text = line.content
    if len(text) > _MAX_LINE_CHARS:
        text = f"{text[:_MAX_LINE_CHARS]}… [cut: read_room(message_id) shows all of it]"
    who = line.speaker or ("an agent" if line.role == "assistant" else "somebody")
    kind = ", agent" if line.role == "assistant" else ""
    notes = []
    if line.replies and not in_thread:
        notes.append(f"{line.replies} replies: read_room(thread_id)")
    if everywhere and line.thread_id != line.id:
        notes.append(f"in thread {line.thread_id}")
    heading = f"[{line.at:%Y-%m-%d %H:%M}] {who}{kind} · {line.id}"
    return "\n".join([" · ".join([heading, *notes]), text, *(_file(file) for file in line.files)])


@dataclass
class RoomReader:
    """`read_room` and `open_room_file`, for one run in one room."""

    room: RoomReading
    workspace: Workspace | None = None
    can_parse: bool = False
    screen: Callable[[str], GuardrailResult] | None = None
    read: Callable[[list[ChatFile]], Awaitable[list[ChatFile]]] | None = None
    """Reads a document the way this agent reads them; as stored without it."""
    _inline_left: int = field(default_factory=lambda: settings.CHAT_TURN_INLINE_MAX_BYTES)
    """What is left of the pictures one turn may put in front of the model."""
    _showing: asyncio.Lock = field(default_factory=asyncio.Lock)

    def toolset(self) -> FunctionToolset[AgentDeps]:
        return FunctionToolset(
            [Tool(self._read, name=READ_ROOM), Tool(self._open, name=OPEN_ROOM_FILE)]
        )

    async def _read(
        self,
        ctx: RunContext[AgentDeps],
        thread_id: str | None = None,
        message_id: str | None = None,
        search: str | None = None,
        before: int | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> str:
        """Read any part of this room: its messages, any thread, one long message.

        You see only the recent messages, or the thread you were asked in. Use this
        for everything else said here: earlier messages, other threads, and the ids of
        files to open with `open_room_file`. With no arguments it reads the room's
        newest messages. Everybody in the room can already read all of it.

        Args:
            thread_id: Read the thread under this message: its id, from an earlier answer.
            message_id: Read this one message whole.
            search: Find messages in the whole room, threads included, whose text or
                file names contain this. One or two words work best.
            before: Read the messages before this number, which the previous answer gave.
            limit: How many messages, up to 50.
            offset: With `message_id`, the character to go on from.
        """
        if message_id is not None:
            wanted = _id(message_id)
            line = None if wanted is None else await self.room.message(wanted)
            if line is None:
                return steer(ctx, _NO_ROOM)
            return as_data("A message in this room", _window(line.content, max(0, offset)))
        thread = None if thread_id is None else _id(thread_id)
        if thread_id is not None and thread is None:
            return steer(ctx, _NO_ROOM)
        words = (search or "").strip() or None
        page = await self.room.page(
            limit=max(1, min(limit, _MAX_LINES)), thread_id=thread, search=words, before=before
        )
        if page is None:
            return _NO_ROOM
        if not page.lines:
            return "No messages here. Try other words, or read the room without arguments."
        # The newest that fit: what was left out is what `before` asks for next.
        kept: list[str] = []
        earlier = page.earlier
        size = 0
        for line in reversed(page.lines):
            text = _line(line, in_thread=thread is not None, everywhere=words is not None)
            size += len(text)
            if kept and size > _MAX_WINDOW_CHARS:
                break
            kept.append(text)
            oldest = line
        if len(kept) < len(page.lines):
            earlier = oldest.ordinal
        more = (
            "This is the beginning."
            if earlier is None
            else f"There are earlier messages: pass before={earlier}."
        )
        return f"{as_data('Messages in this room', '\n\n'.join(reversed(kept)))}\n{more}"

    async def _open(
        self, ctx: RunContext[AgentDeps], file_id: str, offset: int = 0
    ) -> str | ToolReturn[str]:
        """Open a file anybody attached anywhere in this room.

        A document or text comes back as text, a long one in parts; a picture comes
        back as a picture. If you have a workspace, the file is put there too and the
        answer names its path, so other kinds can be worked on there.

        Args:
            file_id: The file's id, from `read_room`.
            offset: The character to go on from, as the previous part said.
        """
        wanted = _id(file_id)
        file = None if wanted is None else await self.room.file(wanted)
        if file is None:
            return steer(ctx, _NO_ROOM)
        if self.read is not None:
            [file] = await self.read([file])
        if self.screen is not None and refused_by(self.screen, file):
            return "This file breaks a rule set for this agent, so it was not opened."
        placed = ""
        if self.workspace is not None:
            await AttachmentRouter(self.workspace, can_parse=self.can_parse).restore([file])
            path = workspace_path(file)
            if await self.workspace.exists(path):
                placed = f"\nIn your workspace: {path}"
        if file.file_type == "image":
            # One at a time: a step may open several at once, all out of the one budget.
            async with self._showing:
                shown = await inline_images(file, None, self._inline_left)
                self._inline_left -= sum(len(image.data) for image in shown.images)
            if shown.images:
                return ToolReturn(
                    return_value=f"{file.filename}{shown.note or ''}{placed}",
                    content=list(shown.images),
                )
            return f"{file.filename} is too large to show.{shown.note or ''}{placed}"
        if file.parsed_content:
            text = _window(file.parsed_content, max(0, offset))
            return f"{as_data(f'The file {file.filename}', text)}{placed}"
        if file.read_status == "pending":
            return f"{file.filename} is still being read. Try again in a moment.{placed}"
        return f"{file.filename} ({file.mime_type}) has no text to show.{placed}"
