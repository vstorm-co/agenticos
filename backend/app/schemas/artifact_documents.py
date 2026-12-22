"""Markdown exchanged with the Apps document editor."""

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings


class DocumentMarkdown(BaseModel):
    """Preserve whitespace. A leading tab or trailing spaces affect Markdown."""

    model_config = ConfigDict(extra="forbid")
    content: str = Field(max_length=settings.ARTIFACT_MAX_BYTES)
