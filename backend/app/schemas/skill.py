"""Schemas for skills."""

import re
from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import ConfigDict, Field, JsonValue, field_validator, model_validator

from app.agents.capabilities import all_capabilities
from app.core.skill_files import (
    ExactPath,
    ResourceEncoding,
    SkillMarkdown,
    decode_skill_file,
    encode_skill_file,
    validate_skill_metadata,
)
from app.schemas.artifact_scan import ArtifactScanRead
from app.schemas.base import BaseSchema
from app.schemas.resource_grant import AudienceChoice
from app.schemas.resource_usage import AgentUsage
from app.schemas.skill_github import SkillGitHubStatus

SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
"""The Agent Skills name format: lowercase letters and digits, joined by hyphens.

A skill's name is the id the model passes to `read_skill`, and models
trained on this format write the hyphenated form whatever the catalog lists. A
gallery skill called `Product description writer` was loaded as
`product-description-writer`, which is no id at all, and the second wrong guess
ended the turn (#1911).
"""


def skill_name_refusal(name: str) -> str | None:
    """Why `name` cannot be a skill's name, or None when it can.

    A skill is a deferred capability, filed under its name in the same namespace
    as `knowledge`, `planning` and the rest - so a skill called `planning` bound
    to an agent that also has the planning capability is a duplicate id the
    library refuses before the first token. Checked on the request schema and
    again in `SkillService.create`, which an applied skill proposal reaches
    without one, and at publish for the skills that predate this (#1704 review).
    """
    if not SKILL_NAME_PATTERN.fullmatch(name):
        return (
            "Use lowercase letters, digits and hyphens, such as 'refund-policy' - "
            "the name is the id a model loads the skill by, and it writes names in "
            "that form"
        )
    if name in {definition.id for definition in all_capabilities()}:
        return (
            f"'{name}' is the name of a capability this platform offers, and a skill "
            "is a capability too - pick another name"
        )
    return None


class SkillResourceRead(BaseSchema):
    """One file a skill can hand the model when it needs the detail."""

    id: UUID
    name: str
    description: str | None = None
    model_config = ConfigDict(str_strip_whitespace=False)

    content: str
    encoding: ResourceEncoding = "utf8"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SkillResourceSummary(BaseSchema):
    """A file as a listing names it - without the body.

    The bodies are the whole point of progressive disclosure: an agent reads the
    names, decides, and loads one. A list that carried every body would defeat
    the mechanism it is describing.
    """

    id: UUID
    name: ExactPath
    description: str | None = None
    size_bytes: int
    encoding: ResourceEncoding = "utf8"


class SkillResourceCreate(BaseSchema):
    model_config = ConfigDict(str_strip_whitespace=False)

    name: str = Field(
        min_length=1,
        max_length=128,
        description="The filename the model asks for, e.g. `reference.md` or `forms/w9.md`",
    )
    description: str | None = Field(
        default=None,
        max_length=500,
        description="What is in it, so the model can decide without loading it",
    )
    content: str = Field(default="", description="Exact UTF-8 or canonical base64 file content")
    encoding: ResourceEncoding = "utf8"

    @model_validator(mode="after")
    def canonical_body(self) -> Self:
        encoded = encode_skill_file(decode_skill_file(self.content, self.encoding))
        self.content, self.encoding = encoded.content, encoded.encoding
        return self


class SkillResourceList(BaseSchema):
    items: list[SkillResourceRead]
    total: int


class SkillResourceUpdate(BaseSchema):
    model_config = ConfigDict(str_strip_whitespace=False)

    description: str | None = Field(default=None, max_length=500)
    content: str | None = None
    encoding: ResourceEncoding | None = None

    @model_validator(mode="after")
    def canonical_body(self) -> Self:
        if self.content is not None:
            encoded = encode_skill_file(decode_skill_file(self.content, self.encoding or "utf8"))
            self.content, self.encoding = encoded.content, encoded.encoding
        elif self.encoding is not None:
            raise ValueError("Changing a file encoding requires its complete content")
        return self


class SkillRead(BaseSchema):
    manifest_metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("manifest_metadata", mode="before")
    @classmethod
    def valid_manifest_metadata(cls, value: object) -> dict[str, JsonValue]:
        return validate_skill_metadata(value)

    id: UUID
    name: str
    description: str
    content: SkillMarkdown
    category: str | None = None
    version: int = Field(description="The number of the newest main version, which this text is")
    latest_version_id: UUID | None = Field(
        default=None, description="The newest main version, whose text and files these are"
    )
    visibility: str
    owner_user_id: UUID | None = None
    resources: list[SkillResourceSummary] = Field(
        default_factory=list,
        description="The files this skill carries beyond its body, without their contents",
    )
    can_edit: bool = Field(
        default=False, description="Whether this caller may edit, restore, fork or delete it"
    )
    forks: int = Field(default=0, description="How many forks it has that are not archived")
    archived_at: datetime | None = Field(
        default=None,
        description="When it was archived: read-only, and not loaded by agents until restored",
    )
    github: SkillGitHubStatus | None = Field(
        default=None,
        description=(
            "The GitHub repository main follows, which is then changed there alone; null for "
            "a skill written here"
        ),
    )
    scan: ArtifactScanRead | None = Field(
        default=None,
        description=(
            "Text in this version that matches an attack pattern - a warning for whoever may "
            "edit it, and None for anyone else. It changes nothing about how agents read it"
        ),
    )
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SkillSummary(BaseSchema):
    """What the Builder's picker shows - the body is loaded on demand."""

    can_edit: bool = Field(
        default=False, description="Whether this caller may edit, delete or share this resource"
    )
    id: UUID
    name: str
    description: str
    category: str | None = None
    visibility: str = Field(
        description="`org` reaches everyone; `private` its owner and whoever it is shared with"
    )
    file_count: int = Field(description="How many files the skill carries beyond its body")
    version: int = Field(default=1, description="The number of the newest main version")
    forks: int = Field(default=0, description="How many forks it has that are not archived")
    archived_at: datetime | None = Field(
        default=None, description="When it was archived; agents do not load it until restored"
    )
    github: SkillGitHubStatus | None = Field(
        default=None, description="The GitHub repository main follows, and how that stands"
    )
    built_in: bool = Field(
        description="Whether this skill shipped with the deployment, by library name"
    )
    gallery_industry: str | None = Field(
        default=None,
        description=(
            "The skill gallery industry that ships a skill by this name, such as `finance` - "
            "None for the bundled library and for the organization's own skills"
        ),
    )
    architect: bool = Field(
        default=False,
        description=(
            "Whether the AI Architect's template binds this skill, by name - installed for "
            "the Architect, and read by it"
        ),
    )
    excerpt: str = Field(
        default="",
        description=(
            "The body's first lines, front matter dropped and bounded, so a card can "
            "show what the skill says without the listing carrying every body"
        ),
    )
    used_by: list[AgentUsage] = Field(
        default_factory=list,
        description=(
            "The agents a served version of which binds this - the agent's own or an "
            "inline specialist's - among those the caller may see, so a card says where "
            "it runs, or that it runs nowhere yet"
        ),
    )
    drafted_by: list[AgentUsage] = Field(
        default_factory=list,
        description=(
            "Agents whose draft binds this and no served version does yet, among those "
            "the caller may see - added, waiting to be published"
        ),
    )
    shared_groups: list[str] = Field(
        default_factory=list,
        description="The groups this is shared with, by name - the departments it belongs to.",
    )


class SkillList(BaseSchema):
    items: list[SkillSummary]
    total: int
    categories: list[str] = Field(
        default_factory=list,
        description=(
            "Every distinct category among the skills the caller may see - the filter's "
            "choices, unaffected by the search and paging that shaped `items`"
        ),
    )
    suggested_categories: list[str] = Field(
        default_factory=list,
        description=(
            "The deployment's predefined shelf names, for the category pickers - "
            "a suggestion beside the free-typed value, never a constraint on it"
        ),
    )


SkillArrangement = Literal["agent", "origin", "category"]
"""How the listing can be arranged into sections."""

SkillSectionKind = Literal[
    "agent",
    "drafted",
    "unused",
    "org",
    "private",
    "platform",
    "gallery",
    "category",
    "uncategorized",
]


class SkillSection(BaseSchema):
    """One section of an arranged listing: what it holds, how many, and its first cards."""

    key: str = Field(
        description=(
            "Names the section to `GET /skills?section=`, which pages through all of it: "
            "`agent:<id>`, `drafted`, `unused`, `origin:org`, `origin:private`, "
            "`origin:platform`, `origin:gallery:<industry>`, `category:<name>` or `category:`"
        )
    )
    kind: SkillSectionKind
    count: int = Field(description="How many skills the section holds, before `items` is cut short")
    agent: AgentUsage | None = Field(
        default=None, description="The agent whose served version binds these, for `agent`"
    )
    industry: str | None = Field(
        default=None, description="The gallery industry these ship from, for `gallery`"
    )
    category: str | None = Field(
        default=None,
        description=(
            "The shelf's name, for `category`: categories differing only in letter case "
            "share one section"
        ),
    )
    items: list[SkillSummary] = Field(description="The section's first skills, in listing order")


class SkillSections(BaseSchema):
    """The skills a caller may see, arranged into sections - with the filters' choices."""

    arrange: SkillArrangement
    sections: list[SkillSection]
    total: int = Field(
        description=(
            "How many distinct skills the sections hold - fewer than the counts' sum when a "
            "skill sits under several agents"
        )
    )
    categories: list[str] = Field(default_factory=list)
    suggested_categories: list[str] = Field(default_factory=list)


class SkillCreate(AudienceChoice):
    manifest_metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("manifest_metadata", mode="before")
    @classmethod
    def valid_manifest_metadata(cls, value: object) -> dict[str, JsonValue]:
        return validate_skill_metadata(value)

    name: str = Field(
        min_length=1,
        max_length=64,
        description=(
            "How the model refers to this skill: lowercase letters, digits and hyphens, "
            "unique per organization"
        ),
    )

    @field_validator("name")
    @classmethod
    def _not_a_capability_name(cls, name: str) -> str:
        refusal = skill_name_refusal(name)
        if refusal is not None:
            raise ValueError(refusal)
        return name

    description: str = Field(
        min_length=1,
        max_length=500,
        description="The one line the model reads before deciding to load the body",
    )
    content: SkillMarkdown = Field(default="", description="The skill body, in Markdown")
    category: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="A grouping label for the listing, e.g. `marketing` or `devops`",
    )


class SkillUpdate(BaseSchema):
    manifest_metadata: dict[str, JsonValue] | None = None

    @field_validator("manifest_metadata", mode="before")
    @classmethod
    def valid_manifest_metadata(cls, value: object) -> dict[str, JsonValue]:
        return validate_skill_metadata(value)

    description: str | None = Field(default=None, max_length=500)
    content: SkillMarkdown | None = None
    category: str | None = Field(default=None, min_length=1, max_length=64)


class GallerySkillRead(BaseSchema):
    """One gallery skill as the picker shows it - never the body."""

    key: str = Field(description="`<industry>/<folder>`, how an install request names it")
    name: str
    description: str
    category: str | None = None
    installed: bool = Field(
        description="Whether this organization already has a skill by this name",
    )
    installed_id: UUID | None = Field(
        default=None, description="That skill, so the picker can open it instead"
    )


class GallerySkillPreview(BaseSchema):
    """One gallery skill as it would arrive: its body and the names of its files."""

    key: str
    name: str
    description: str
    category: str | None = None
    content: SkillMarkdown
    files: list[str] = Field(description="The files beside the body, by name")


class GalleryIndustryRead(BaseSchema):
    """One industry shelf, and what is on it."""

    id: str = Field(description="The directory name - the console maps it to a label and an icon")
    skills: list[GallerySkillRead]


class SkillGallery(BaseSchema):
    industries: list[GalleryIndustryRead]


class GalleryInstallRequest(BaseSchema):
    """Which gallery skills to copy in - one, or a whole shelf."""

    keys: list[str] = Field(min_length=1, max_length=200)


class GalleryInstallResult(BaseSchema):
    """What the install did, per skill, so a partial result is legible.

    A key already present is *skipped* rather than refused: installing a shelf
    where one skill is already there must not fail the other nine, and the
    organization's own edited copy is never overwritten.
    """

    installed: list[str] = Field(description="Names created by this request")
    skipped: list[str] = Field(description="Names the organization already had")
    unknown: list[str] = Field(description="Keys this deployment does not ship")


class SkillArchiveImpact(BaseSchema):
    """What archiving a skill reaches, read before somebody confirms."""

    agents: list[AgentUsage] = Field(
        description="Live agents whose draft or a served version binds it, that the caller may see"
    )
    hidden_agents: int = Field(description="Other live agents binding it, counted, not named")
    sessions_cancelled: int = Field(
        description="Its open improvement sessions, which archiving cancels"
    )
    checks_cancelled: int = Field(description="Its running checks, which archiving stops")
