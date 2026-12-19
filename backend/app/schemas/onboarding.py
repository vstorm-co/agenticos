"""A person's resumable start in one organization, separate from tour preferences."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.db.models.organization import OnboardingStep
from app.schemas.base import BaseSchema

OnboardingScope = Literal["deployment", "organization", "personal"]


class OnboardingScopeUpdate(BaseSchema):
    model_config = ConfigDict(extra="forbid")
    current_step: OnboardingStep | None = Field(
        default=None, description="A visited screen in this scope, never evidence of saved settings"
    )
    completed: Literal[True] | None = None


class OnboardingScopeRead(BaseSchema):
    scope: OnboardingScope
    applicable: bool
    completed: bool = False
    completed_at: datetime | None = None
    current_step: OnboardingStep | None = None
    updated_at: datetime | None = None


StartGoal = Literal["meeting", "document", "compare"]


class OnboardingUpdate(BaseSchema):
    model_config = ConfigDict(extra="forbid")
    goal: StartGoal | None = None
    current_step: OnboardingStep | None = Field(
        default=None,
        description="An explicitly visited setup screen, not evidence that its settings were saved",
    )
    dismissed: bool | None = None
    completed: Literal[True] | None = None


class MemberSetupPolicy(BaseSchema):
    """The organization's optional steps and handoff for invited members."""

    model_config = ConfigDict(extra="forbid")
    hide_models: bool = False
    hide_first_task: bool = False
    start_agent_id: UUID | None = None
    default_model_profile_id: UUID | None = None


class OnboardingAgent(BaseSchema):
    id: UUID
    name: str


class OnboardingRead(BaseSchema):
    scopes: list[OnboardingScopeRead] = Field(default_factory=list)
    active_scope: OnboardingScope | None = Field(
        default=None,
        description="First applicable unfinished scope: deployment, organization, personal; a snoozed personal offer is skipped",
    )
    completed_at: datetime | None = None
    current_step: OnboardingStep | None = Field(
        default=None,
        description="An explicitly visited setup screen, not evidence that its settings were saved",
    )
    updated_at: datetime | None = Field(
        default=None, description="When the reported screen last changed or setup was completed"
    )
    server_time: datetime = Field(default_factory=lambda: datetime.now(UTC))
    organization_id: UUID | None
    organization_name: str | None
    goal: StartGoal | None
    dismissed: bool = Field(
        description="The start offer is hidden by completion or a current 24-hour snooze"
    )
    completed: bool = Field(
        default=False,
        description="The guided setup was finished, independently of optional configuration or a successful run",
    )
    snoozed_until: datetime | None = Field(
        default=None, description="An unfinished start offer is hidden until this server timestamp"
    )
    can_prepare: bool
    can_configure_model: bool
    support_email: str | None
    agents: list[OnboardingAgent]
    hide_member_models: bool = False
    hide_member_first_task: bool = False
    member_start_agent_id: UUID | None = None
    member_starter_ready: bool = False
    setup_agent: OnboardingAgent | None = Field(
        default=None,
        description="An accessible shipped draft offering setup guidance only; not a runnable published agent",
    )
    latest_conversation_id: UUID | None
    latest_completed_at: datetime | None
    has_activity: bool = Field(
        default=False,
        description="Existing personal chat activity in this organization, including legacy or failed runs; not proof of success",
    )
    has_result: bool = Field(
        description="A real completed chat run by this person here, never a demo or a tour dismissal"
    )


class StarterPrepare(BaseSchema):
    model_config = ConfigDict(extra="forbid")
    model_profile_id: UUID


class MemberStartRead(BaseSchema):
    has_common_agent: bool = Field(
        description="Whether both caller and member may run a published agent; no private agent names are disclosed"
    )
