"""A person's own version of one part of an agent's draft (#3959)."""

from pydantic import Field

from app.agents.capabilities.drafts._spec import MAX_FIELDS, MAX_TEXT_CHARS, MAX_VERSIONS
from app.schemas.base import BaseSchema


class DraftCorrectionCreate(BaseSchema):
    """Which part of the draft was edited, and what it now says."""

    version: int = Field(default=0, ge=0, lt=MAX_VERSIONS, description="The version's index")
    field: int = Field(default=0, ge=0, lt=MAX_FIELDS, description="The part's index")
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS, description="The edited text")


class DraftCorrectionRead(BaseSchema):
    lesson_queued: bool = Field(
        description="Whether the edit will be read for a writing preference to remember. "
        "False where the agent has no personal memory or memory maintenance is off"
    )
