"""Editions of one document: what a person proposes, what the preview answers, what is stored."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, model_validator

from app.schemas.base import BaseSchema
from app.services.rag.edition_names import EditionPattern
from app.services.rag.editions import MAX_LABEL_LENGTH, one_line

MAX_GROUPS = 5000
MAX_FILES = 5000
MAX_PATTERNS = 20
MAX_ENTRIES = 20_000
"""Files one change may name over all of its documents. The limits above are each list's."""


def _named(value: str) -> str:
    line = one_line(value)
    if not line:
        raise ValueError("must contain at least one visible character")
    return line


GroupName = Annotated[str, Field(min_length=1, max_length=255), AfterValidator(_named)]
EditionLabel = Annotated[str, Field(max_length=MAX_LABEL_LENGTH), AfterValidator(one_line)]

EditionNote = Literal[
    "title_differs", "shares_place", "not_indexed", "size_differs", "leaves_group"
]
"""What deserves a look before saving.

- `title_differs`: its name, without numbers and label, is not the other files'
- `shares_place`: another file stands at the same place, so both are searched
- `not_indexed`: it has no searchable text yet, so the one before it is searched
- `size_differs`: it is less than a third, or more than three times, the usual size
- `leaves_group`: it is an edition of another document now
"""


class EditionChange(BaseSchema):
    """One file as an edition of a document."""

    document_id: UUID
    label: EditionLabel = Field(
        default="", description="Blank takes the file name without its ending."
    )
    position: int = Field(
        ge=1,
        le=1_000_000,
        description="Its place in the order, the highest being the newest. Files may share one.",
    )
    is_duplicate: bool = Field(
        default=False,
        description=(
            "It says what another file at its place says, so only that one is searched. "
            "Files that share a place otherwise are all searched."
        ),
    )


class GroupChange(BaseSchema):
    """A document and all of its files, in order."""

    id: UUID | None = Field(default=None, description="Omit to start a new document.")
    name: GroupName
    files: list[EditionChange] = Field(min_length=1, max_length=MAX_FILES)


def _entries(change: object) -> int:
    """How many files a request names, counted before a model is made of each."""
    if not isinstance(change, dict):
        return 0
    groups = change.get("groups")
    listed = [
        group.get("files") if isinstance(group, dict) else None
        for group in (groups if isinstance(groups, list) else [])
    ]
    return sum(len(files) for files in listed if isinstance(files, list))


class GroupingChange(BaseSchema):
    """What to change about which files are editions of one document.

    A file of a listed document that the change does not mention keeps its place,
    and the preview shows it. To take a file out, name it in `not_editions`.
    """

    groups: list[GroupChange] = Field(default_factory=list, max_length=MAX_GROUPS)
    delete: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_GROUPS,
        description="Documents to break up. Their files are searched again, each on its own.",
    )
    not_editions: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_FILES,
        description="Files that are an edition of nothing. No name pattern groups them again.",
    )
    patterns: list[EditionPattern] | None = Field(
        default=None,
        max_length=MAX_PATTERNS,
        description=(
            "All of the base's name patterns, saved with the rest and asked in this order: "
            "the first one a file fits decides. The preview adds every indexed file that fits "
            "one and that nobody has decided about. An empty list removes them; documents "
            "they made stay. Leave it out to keep them as they are."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _not_too_many_files(cls, data: object) -> object:
        if _entries(data) > MAX_ENTRIES:
            raise ValueError(f"A change can name {MAX_ENTRIES:,} files at most.")
        return data


class GroupingSave(GroupingChange):
    """A previewed change, with the proof that it was previewed."""

    preview_token: str = Field(
        max_length=4096,
        description=(
            "What `POST /kb/{id}/editions/preview` returned for exactly this change, "
            "within 30 minutes. Refused when a file or document it showed has changed since."
        ),
    )


class FilePreview(BaseSchema):
    """One file, and whether a normal search reads it."""

    document_id: UUID
    filename: str
    label: str | None = None
    position: int | None = None
    is_duplicate: bool = False
    added_at: datetime
    chunk_count: int
    indexed: bool = Field(description="Whether it has searchable text.")
    decided_by: Literal["person", "pattern"] | None = Field(
        default=None, description="Who placed it; null while nobody has."
    )
    searched_now: bool
    searched_after: bool
    notes: list[EditionNote] = Field(default_factory=list)


class GroupPreview(BaseSchema):
    """A document with its files, oldest edition first."""

    id: UUID | None = None
    name: str
    files: list[FilePreview]


class GroupingTotals(BaseSchema):
    """What the change comes to over the whole knowledge base."""

    documents: int = Field(description="Documents in this change.")
    files: int = Field(description="Files in those documents.")
    leaving_search: int = Field(description="Files searched now that no longer will be.")
    returning_to_search: int = Field(description="Files left out now that will be searched.")
    unmatched: int = Field(description="Indexed files in no document that nobody decided about.")


class GroupingPreview(BaseSchema):
    """What saving a change would do. Previewing changes nothing."""

    preview_token: str
    groups: list[GroupPreview] = Field(description="Those with notes first.")
    unmatched: list[FilePreview] = Field(
        description="The first 200 indexed files in no document that nobody decided about."
    )
    totals: GroupingTotals


class EditionQuery(BaseSchema):
    """Which documents to list, and which files that wait for a decision."""

    skip: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)
    name_contains: str | None = Field(
        None, max_length=255, description="Part of a document's or a file's name."
    )
    group_id: UUID | None = Field(None, description="Only this document.")
    waiting_skip: int = Field(0, ge=0)
    waiting_limit: int = Field(50, ge=0, le=100)


class EditionOverview(BaseSchema):
    """The documents of a base that have several editions, and what waits for a decision."""

    groups: list[GroupPreview]
    groups_total: int
    patterns: list[EditionPattern] = Field(
        description="The base's name patterns, in the order they are asked."
    )
    waiting: list[FilePreview] = Field(
        description="Indexed files in no document that nobody has decided about, newest first."
    )
    waiting_total: int
