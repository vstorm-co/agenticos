"""Schemas for file upload operations."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field

from app.db.models.chat_file import ChatFile
from app.schemas.base import BaseSchema


class FileUploadResponse(BaseSchema):
    """Response after successful file upload."""

    id: UUID
    filename: str
    mime_type: str
    size: int
    file_type: str
    preview: str | None = Field(
        default=None,
        description=(
            "First few lines of the extracted text, for a client to show beside the "
            "filename. Null for an image, and for a file no parser could read."
        ),
    )
    read_status: Literal["ready", "pending", "failed", "unread"] = Field(
        default="ready",
        description=(
            "Where reading the file's text stands. `pending` while a document parser "
            "connection reads it in the background; `failed` when it could not "
            "(`read_error` says why); `unread` when the reader chosen is none, so the "
            "file goes to the agent as it is."
        ),
    )
    read_error: str | None = Field(
        default=None, description="Why reading failed, when `read_status` is `failed`"
    )

    @classmethod
    def of(cls, chat_file: ChatFile, *, preview: str | None) -> Self:
        return cls.model_validate(chat_file).model_copy(update={"preview": preview})


class FileInfo(FileUploadResponse):
    """Full file metadata."""

    created_at: datetime
    user_id: UUID
