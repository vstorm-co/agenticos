"""The public GitHub folder a skill's main line follows, and the update waiting on it.

A row links one skill to one folder of one branch, for as long as the link lasts:
unlinking deletes the row and nothing else. What was imported stays on the versions
themselves (`SkillVersion.origin`), so the history keeps its commits without the link.

While the row exists, GitHub is the only writer of main:
`SkillVersionService.record_main` refuses every other source.

**Only the newest update waits.** `candidate` holds one update whole, bodies included,
so what a person approves is what they read, whatever the branch says by then. It can
be as large as the skill, so it is deferred: a listing reads `candidate_sha` alone.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import TypedDict

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.skill_files import ResourceEncoding
from app.db.base import Base, TimestampMixin


class AutoPublish(StrEnum):
    """Whether an update of visible text alone goes live without a person."""

    OFF = "off"
    ON = "on"
    PAUSED = "paused"
    """Whoever turned it on may no longer publish the skill; somebody has to turn it on again."""


class CandidateFile(TypedDict):
    """One file of a waiting update, with its body."""

    name: str
    sha256: str
    size_bytes: int
    encoding: ResourceEncoding
    content: str


class SkillCandidate(TypedDict):
    """A waiting update, whole: what main would say once it is published."""

    description: str
    content: str
    manifest_metadata: dict[str, JsonValue]
    files: list[CandidateFile]
    executable: list[str]
    """The changed files git marks as executable, `SKILL.md` included. One whose content
    stays is not among them: a skill's versions do not record the mark."""


class SkillGitHubSource(Base, TimestampMixin):
    """The GitHub folder one skill's main line follows."""

    __tablename__ = "skill_github_sources"

    skill_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repository: Mapped[str] = mapped_column(String(140), nullable=False)
    """`owner/name` as GitHub spells it."""
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    """GitHub's own id: another repository registered under a freed name is not this one."""
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    """The folder holding `SKILL.md`; empty for the repository's root."""
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    """The branch's newest commit read in full. Main's own commit is on its version."""
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """A `GitHubProblem`: why the last check could not read the skill."""
    auto_publish: Mapped[str] = mapped_column(
        String(8), nullable=False, default=AutoPublish.OFF.value
    )
    auto_publish_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """Whose authority an automatic publish runs on, read afresh each time."""
    candidate_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    candidate_found_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    candidate: Mapped[SkillCandidate | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True, deferred=True, deferred_raiseload=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["skill_id", "organization_id"],
            ["skills.id", "skills.organization_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"auto_publish IN ({', '.join(f"'{state.value}'" for state in AutoPublish)})",
            name="ck_skill_github_auto_publish",
        ),
        CheckConstraint(
            "(candidate_sha IS NULL) = (candidate IS NULL)", name="ck_skill_github_candidate"
        ),
        Index("ix_skill_github_sources_due", "next_check_at"),
        Index("ix_skill_github_sources_branch", "repository", "branch"),
    )

    def __repr__(self) -> str:
        return f"<SkillGitHubSource(skill={self.skill_id}, {self.repository}@{self.branch})>"
