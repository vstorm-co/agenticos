"""How a bound memory capability is configured."""

from pydantic import BaseModel, Field


class MemoryFilesConfig(BaseModel):
    """Privacy and automatic prompt context for a bound Memory capability."""

    allow_personal: bool = Field(
        title="Keep private notes per person",
        default=True,
        description=(
            "Whether the agent keeps private notes for each person it talks to, "
            "readable only when it is alone with them. Off drops that store "
            "entirely, for compliance or privacy; the notes it keeps in group "
            "chats stay."
        ),
    )

    inject_context: bool = Field(
        title="Include memory automatically",
        default=True,
        description=(
            "Show a bounded summary of personal memories and notes in private conversations. "
            "Off keeps memory tools and background maintenance available."
        ),
    )

    index_limit: int = Field(
        title="Notes listed at the start",
        default=12,
        ge=1,
        le=100,
        description=(
            "How many notes, by name and one-line description, the agent sees at the "
            "start of a private conversation. It reads a note's full text only when "
            "it needs it, so a longer list costs a line per note, not the notes."
        ),
        json_schema_extra={"x-advanced": True},
    )
