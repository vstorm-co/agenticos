"""A person's agents as the chat sidebar shows them: what each is doing for them now."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.agent import ParkedCall, ParkedQuestion
from app.schemas.base import BaseSchema

type PresenceState = Literal["idle", "thinking", "working", "waiting", "stopped", "done"]
"""Ordered by how much it asks of the person, most first, in `PRESENCE_ORDER`."""

PRESENCE_ORDER: tuple[PresenceState, ...] = (
    "waiting",
    "stopped",
    "working",
    "thinking",
    "done",
    "idle",
)

type PresencePlace = Literal["chat", "routine", "channel", "delegation", "api"]


class PresenceRun(BaseSchema):
    """One run of an agent, for the person it works for."""

    run_id: UUID
    state: PresenceState = Field(
        description=(
            "`thinking`: the model is working; `working`: a tool is running (`step`); "
            "`waiting`: parked on the person's approval or answer; `stopped`: ended by a "
            "failure or a limit; `done`: completed with an answer the person has not opened."
        )
    )
    waiting_for: Literal["approval", "answer"] | None = None
    step: str | None = Field(
        default=None, description="The model-facing name of the tool running now, when one is."
    )
    step_started_at: datetime | None = None
    started_at: datetime
    ended_at: datetime | None = None
    place: PresencePlace = Field(
        description=(
            "Where it happens: a console `chat`, a `routine` (trigger) run-log, a chat "
            "`channel`, a `delegation` from another agent, or the `api`."
        )
    )
    place_label: str | None = Field(
        default=None, description="The conversation's title, or the routine's name."
    )
    conversation_id: UUID | None = None
    project_id: UUID | None = Field(
        default=None, description="The project its conversation belongs to, if one does."
    )
    project_name: str | None = None
    trigger_id: UUID | None = None
    for_agent_id: UUID | None = Field(
        default=None, description="The agent that delegated this work, for a `delegation`."
    )
    approvals: list[ParkedCall] = Field(
        default_factory=list,
        description=(
            "For a run waiting on an approval: the calls it parked, as "
            "`GET /runs/{run_id}/parked` reads them, to decide with `POST /approvals/{id}`."
        ),
    )
    questions: list[ParkedQuestion] = Field(
        default_factory=list,
        description=(
            "For a run waiting on an answer: what it asked, as `GET /runs/{run_id}/questions` "
            "reads it, to answer with `POST /runs/{run_id}/answers`."
        ),
    )
    live_view: str | None = Field(
        default=None,
        description=(
            "For a run still under way with its browser or screen open: the call to watch "
            "at `/browse/{run_id}/{call_id}`, where its person can also take it over."
        ),
    )
    headline: str | None = Field(
        default=None,
        description=(
            "One line of what came of it: the first line of a finished run's answer, or of "
            "the reason a stopped run gave."
        ),
    )


class AgentPresence(BaseSchema):
    """One agent, with the runs that make up its state for this person."""

    agent_id: UUID
    name: str
    slug: str
    has_avatar: bool
    avatar_color: int | None = None
    pinned: bool
    draft: bool = Field(
        default=False,
        description=(
            "Never published: the person is still building it, so it opens in the "
            "builder rather than in a chat."
        ),
    )
    last_conversation_id: UUID | None = Field(
        default=None,
        description=(
            "The person's latest open conversation with the agent, which a click on an "
            "idle agent opens; `null` when they have none."
        ),
    )
    description: str | None = Field(
        default=None,
        description="The agent's own description: what an idle row says before the person "
        "has ever run it.",
    )
    last_active_at: datetime | None = Field(
        default=None,
        description="When the agent last ran for this person, in any conversation or "
        "routine of theirs; `null` when it never has. Platform work does not count: what "
        "the platform does on its own to look after them, and a watch's check that found "
        "nothing.",
    )
    state: PresenceState = Field(
        description="The most demanding state among `runs`; `idle` when none."
    )
    runs: list[PresenceRun] = Field(
        description="Most demanding first, then newest: a run waiting on the person comes "
        "before one waiting on somebody else. One per conversation: several runs of one chat "
        "are that chat once. At most a handful."
    )


class AgentPresenceList(BaseSchema):
    items: list[AgentPresence]
    total: int


class AgentPinUpdate(BaseSchema):
    pinned: bool
