"""Sandbox previews as the console sees them (#3184).

Never sandboxd's registration id or the sandbox service's address: the browser
reaches a preview only through its own host, with a token minted here.
"""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.db.models.sandbox_preview import SandboxPreviewState
from app.schemas.base import BaseSchema, TimestampSchema


class SandboxPreviewRead(BaseSchema, TimestampSchema):
    """One web app an agent showed from its conversation's sandbox."""

    id: UUID
    conversation_id: UUID
    title: str
    port: int
    path: str = Field(description="Where the app opens, relative to its own host.")
    state: SandboxPreviewState = Field(
        description=(
            "The last state the sandbox reported. `expired` once its time is up, "
            "`closed` once someone closed it or the agent opened another."
        )
    )
    reason: str | None = Field(default=None, description="Why it is not ready, when it is not.")
    expires_at: datetime


class SandboxPreviewList(BaseSchema):
    items: list[SandboxPreviewRead]
    total: int


class SandboxPreviewEntry(BaseSchema):
    """A one-minute address that opens the preview on its own host."""

    url: str
    expires_at: datetime
