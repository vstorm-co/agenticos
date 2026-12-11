"""Chat attachments' background work: reading a document with a parser connection (#3986)."""

from app.services.attachment_reading import read_chat_file as read_with_connection
from app.services.attachment_reading import settle_lost_read as settle_read
from app.worker.attempt import is_final_attempt
from app.worker.jobs import ReadChatFile


async def read_chat_file(payload: ReadChatFile) -> str:
    """Read one attachment's text with its connection; the row says how it went."""
    return await read_with_connection(payload, final=is_final_attempt())


async def settle_lost_read(payload: ReadChatFile, reason: str) -> None:
    """A read the queue gave up on: the file is failed, not left reading forever."""
    await settle_read(payload, reason)
