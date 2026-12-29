"""Schemas for skills imported from, and following, a public GitHub folder."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field

from app.core.github_public import GitHubProblem, branch_name, repository_name
from app.core.skill_files import ExactPath
from app.db.models.skill_github import AutoPublish
from app.schemas.base import BaseSchema

MAX_LINKED_AT_ONCE = 50

type RepositoryName = Annotated[str, Field(max_length=300), AfterValidator(repository_name)]
type BranchName = Annotated[str, Field(max_length=300), AfterValidator(branch_name)]
type CommitSha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class GitHubSkillsRead(BaseSchema):
    """Which repository to look for skills in."""

    repository: RepositoryName = Field(
        description="`https://github.com/owner/name` or `owner/name`"
    )
    branch: BranchName | None = Field(default=None, description="Unset reads the default branch")


class GitHubFile(BaseSchema):
    name: ExactPath
    size_bytes: int


class GitHubSkillPreview(BaseSchema):
    """One folder with a `SKILL.md`, as it would be imported."""

    path: ExactPath = Field(description="The folder in the repository; empty for its root")
    name: str | None = Field(description="Null when `SKILL.md` could not be read as a skill")
    description: str | None
    files: list[GitHubFile] = Field(description="Every file the skill would carry, by name")
    problem: GitHubProblem | Literal["name_taken"] | None = Field(
        description="Why it cannot be imported; `name_taken` when the organization has the name"
    )


class GitHubSkillsPreview(BaseSchema):
    repository: str
    branch: str
    commit_sha: str = Field(description="The commit these were read at, which an import names")
    skills: list[GitHubSkillPreview]
    total: int = Field(description="How many skill folders there are; `skills` is cut short")


class GitHubSkillsLink(BaseSchema):
    """Import the chosen folders at the commit that was previewed, and follow the branch."""

    repository: RepositoryName
    branch: BranchName
    commit_sha: CommitSha
    paths: list[ExactPath] = Field(min_length=1, max_length=MAX_LINKED_AT_ONCE)


class LinkedSkill(BaseSchema):
    id: UUID
    name: str


class GitHubSkillsLinked(BaseSchema):
    skills: list[LinkedSkill]


class SkillGitHubStatus(BaseSchema):
    """What a skill follows, as its card and page badge it."""

    repository: str
    update_available: bool = Field(description="An update waits for somebody's approval")
    problem: GitHubProblem | None = Field(description="Why the last check could not read it")
    auto_publish_paused: bool


class SkillNeedingAttention(BaseSchema):
    id: UUID
    name: str
    github: SkillGitHubStatus


class GitHubAttention(BaseSchema):
    """The followed skills somebody has something to do about, by name."""

    items: list[SkillNeedingAttention]
    total: int = Field(description="How many there are; `items` may be cut short")


class GitHubFileChange(BaseSchema):
    name: ExactPath
    change: Literal["added", "changed", "removed"]
    size_bytes: int | None = Field(description="Null for a removed file")
    previous_size_bytes: int | None = Field(description="Null for an added file")


class GitHubUpdate(BaseSchema):
    """The one update waiting: the branch's newest change to the skill."""

    commit_sha: str = Field(description="The commit approving it publishes")
    found_at: datetime
    files: list[GitHubFileChange] = Field(
        description="Against main now, the instructions as `SKILL.md`"
    )
    text_only: bool = Field(
        description=(
            "Every change is from and to visible text in a `.md` or `.txt`, so it may publish "
            "by itself; a binary, a script or an executable by such a name is not text"
        )
    )


class SkillGitHubRead(BaseSchema):
    """What a skill follows, the update waiting on it, and what the caller may set."""

    repository: str
    branch: str
    path: ExactPath
    published_commit_sha: str = Field(description="The commit main's text came from")
    last_checked_at: datetime = Field(description="When GitHub last answered for this skill")
    problem: GitHubProblem | None
    auto_publish: AutoPublish
    can_enable_auto_publish: bool = Field(
        description="Whether this caller is an owner or administrator who may edit the skill"
    )
    update: GitHubUpdate | None


class GitHubFileDiff(BaseSchema):
    """One changed file of the waiting update, before and after."""

    model_config = ConfigDict(str_strip_whitespace=False)

    name: str
    comparable: bool = Field(description="False for a binary or very large file: no text is given")
    before: str | None = Field(description="Null for an added file")
    after: str | None = Field(description="Null for a removed file")


class GitHubPublish(BaseSchema):
    commit_sha: CommitSha = Field(description="The commit that was reviewed")


class GitHubAutoPublish(BaseSchema):
    enabled: bool
