"""Contracts for the authenticated App editor and versioned reviews."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.artifact import ArtifactMediaTypeLiteral

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Nonempty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class Input(BaseModel):
    # Source whitespace, including leading indentation, is part of the document.
    model_config = ConfigDict(extra="forbid")


APP_FILE_SOURCE = r"app-file:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"


class AppFileRead(Input):
    """The portable metadata saved in a document, page or presentation."""

    src: str = Field(pattern=f"^{APP_FILE_SOURCE}$")
    name: str = Field(min_length=1, max_length=255)
    mime: str = Field(
        pattern=r"^(image/(png|jpeg|gif|webp)|audio/(mpeg|mp4|wav|ogg)|video/(mp4|webm)|application/pdf)$"
    )
    size: int = Field(gt=0)


class AppFileBlock(AppFileRead):
    display: Literal["embed", "card", "link"] = "embed"
    width: Literal[25, 50, 75, 100] = 100


class DraftCreate(Input):
    title: Title
    media_type: ArtifactMediaTypeLiteral
    content: str
    copy_files_from: UUID | None = Field(
        default=None,
        description="Source App the caller can edit when saving a conflicting draft as a copy.",
    )


class TemplateCreate(Input):
    """Use only the published source this member may read, never client-supplied content."""

    template_id: UUID


class RevisionRef(Input):
    revision: int = Field(ge=0)
    base_version_id: UUID | None


class DraftWrite(RevisionRef):
    content: str


class PublishDraft(RevisionRef):
    rendered: str | None = None


class DraftRead(DraftWrite):
    media_type: ArtifactMediaTypeLiteral
    published: bool
    outdated: bool = False


class PresenceInput(Input):
    position: int | None = Field(default=None, ge=0, le=50_000_000)
    known: RevisionRef | None = None


class Collaborator(BaseModel):
    id: UUID
    name: str
    avatar_url: str | None
    position: int | None


class WorkspaceRead(BaseModel):
    draft: DraftRead | None
    editors: list[Collaborator]


class ChangeRead(BaseModel):
    revision: int
    author: str
    created_at: datetime
    published: bool


class CommentCreate(Input):
    version_id: UUID | None
    parent_id: UUID | None = None
    quote: str = Field(default="", max_length=8000)
    body: Nonempty
    replacement: str | None = Field(default=None, max_length=8000)
    mentions: list[UUID] = Field(default_factory=list, max_length=12)
    agent_id: UUID | None = None

    @model_validator(mode="after")
    def require_anchor(self) -> Self:
        if (self.agent_id or self.replacement is not None) and not self.quote.strip():
            raise ValueError("Select the text to change.")
        if self.parent_id and (self.replacement is not None or self.agent_id or self.quote):
            raise ValueError("Replies belong to the original selection.")
        return self


class CommentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    author_id: UUID | None
    author: str
    agent_id: UUID | None
    request_id: UUID | None
    parent_id: UUID | None
    quote: str
    body: str
    replacement: str | None
    decision: str | None
    resolved: bool
    created_at: datetime


class Discussion(BaseModel):
    access: Literal["hidden", "view", "comment", "edit"]
    comments: list[CommentRead]


class CommentPosted(BaseModel):
    id: UUID
    request_id: UUID | None


class ResolveComment(Input):
    resolved: bool


class DecideSuggestion(RevisionRef):
    accept: bool
