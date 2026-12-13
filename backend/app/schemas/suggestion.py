"""What the platform proposes to a person, as the console reads it (#2301)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.db.models.outcome import OutcomeStatus
from app.schemas.base import BaseSchema

SuggestionKindName = Literal["routine", "agent", "profile", "role_pack", "finding", "personal"]
SuggestionStatusName = Literal["open", "accepted", "dismissed"]


class SuggestionRead(BaseSchema):
    """One proposal, where it stands, and what accepting it needs."""

    id: UUID
    kind: SuggestionKindName
    status: SuggestionStatusName = "open"
    title: str
    detail: str | None = None
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Generated proposals can include `chat_prompt`, a ready-to-send action draft, "
            "and `evidence` with source requests and local timing. What accepting it does: "
            "`prompt` and `cadence` for a routine, `request` for an "
            "agent, the profile fields for a profile, `pack` for a role pack. A finding "
            "carries `server` (its catalog key, or null), `account` and `url`, any of "
            "them null; accepting one only records it as dealt with."
        ),
    )
    outcome_id: UUID | None = None
    outcome_status: OutcomeStatus | None = None
    watch_id: UUID | None = Field(default=None, description="The watch a finding came from.")
    urgent: bool = Field(
        default=False, description="A finding sent at once rather than kept for the briefing."
    )
    created_at: datetime


class SuggestionList(BaseSchema):
    items: list[SuggestionRead]
    total: int


class PersonalStarters(BaseSchema):
    """The first messages written for the person in one organization (#2301)."""

    items: list[str] = Field(
        description="Offered after the starter agent's own in its empty chat; empty until written."
    )


class BriefingPreferences(BaseSchema):
    """Private choices for this membership only. All accessible tables start included."""

    muted_table_ids: set[UUID] = Field(default_factory=set)
    agent_id: UUID | None = None


class BriefingTableUpdate(BaseSchema):
    included: bool


class BriefingAgentUpdate(BaseSchema):
    agent_id: UUID | None


DayKind = Literal[
    "overdue",
    "stalled",
    "today",
    "assigned",
    "discussion",
    "conversation",
    "mention",
    "record",
    "project",
    "gaps",
    "approval",
    "question",
    "manual",
    "failed",
    "budget",
    "finished",
    "dispute",
    "finding",
]


class DayItem(BaseSchema):
    """A live, permission-checked link. Only the server chooses its destination."""

    key: str
    kind: DayKind
    label: str = Field(default="", max_length=2000)
    href: str
    count: int = 1
    mine: bool = False
    source: Literal["user", "agent", "workflow", "api", "system"] | None = None
    status: str | None = None
    due_at: datetime | None = None
    ended_at: datetime | None = None
    revision: int | None = None
    mentioned: bool = False


DaySource = Literal[
    "tasks",
    "tables",
    "projects",
    "gaps",
    "mentions",
    "workflows",
    "conversations",
    "runs",
    "approvals",
    "questions",
    "findings",
]


class YourDay(BaseSchema):
    generated_at: datetime
    read: bool
    summary: str | None
    state: Literal["written", "sources_only", "changed"]
    items: list[DayItem]
    incomplete: list[DaySource]
    reply_agent_id: UUID | None
