"""Schemas for context files."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.artifact_scan import ArtifactScanRead
from app.schemas.base import BaseSchema
from app.schemas.resource_grant import AudienceChoice
from app.schemas.resource_usage import AgentUsage

ContextModeLiteral = Literal["inject", "link"]


class ContextFileRead(BaseSchema):
    id: UUID
    name: str
    description: str | None = None
    content: str
    format: str
    mode: ContextModeLiteral
    enabled: bool
    visibility: str
    owner_user_id: UUID | None = None
    scan: ArtifactScanRead | None = Field(
        default=None,
        description=(
            "Text in the file that matches an attack pattern - a warning for whoever may edit "
            "it, and None for anyone else. It changes nothing about how agents read it"
        ),
    )
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ContextFileSummary(BaseSchema):
    """A context file as the listing shows it - without the body.

    The body is the whole point of an injected file (it becomes prompt) and of a
    linked one (the model loads it on demand). A listing that carried every body
    would ship an agent's entire standing context to draw one picker, so it
    carries a bounded excerpt instead - enough for a card to show the opening.
    """

    can_edit: bool = Field(
        default=False, description="Whether this caller may edit, delete or share this resource"
    )
    id: UUID
    name: str
    description: str | None = None
    format: str
    mode: ContextModeLiteral
    enabled: bool
    visibility: str = Field(
        description="`org` reaches everyone; `private` its owner and whoever it is shared with"
    )
    size_bytes: int = Field(description="The body's size, so the listing can hint at its weight")
    excerpt: str = Field(
        default="",
        description="The body's first lines, front matter dropped and bounded, for a card",
    )
    used_by: list[AgentUsage] = Field(
        default_factory=list,
        description=(
            "The agents whose draft binds this, among those the caller may see - so a "
            "card says where it is used, or that it is used nowhere yet"
        ),
    )
    shared_groups: list[str] = Field(
        default_factory=list,
        description="The groups this is shared with, by name - the departments it belongs to.",
    )


class ContextFileList(BaseSchema):
    items: list[ContextFileSummary]
    total: int


class ContextFileCreate(AudienceChoice):
    name: str = Field(
        min_length=1,
        max_length=64,
        description="How the file is referred to; unique per organization",
    )
    description: str | None = Field(
        default=None,
        max_length=500,
        description="What is in it, so a linked file can be chosen without loading it",
    )
    content: str = Field(default="", description="The file body, as text")
    format: str = Field(
        default="md",
        min_length=1,
        max_length=16,
        description="A hint for fencing and rendering, e.g. `md`, `txt`, `json`, `yaml`, `csv`",
    )
    mode: ContextModeLiteral = Field(
        default="inject",
        description="`inject` into the system prompt, or `link` for on-demand reading via a tool",
    )


class ContextFileUpdate(BaseSchema):
    description: str | None = Field(default=None, max_length=500)
    content: str | None = None
    format: str | None = Field(default=None, min_length=1, max_length=16)
    mode: ContextModeLiteral | None = None
    enabled: bool | None = None
