"""Presentation preferences for the signed-in chat home, scoped to one membership."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StrictBool, field_validator

from app.core.chat_costs import ChatCostVisibility, permits_chat_costs
from app.schemas.base import BaseSchema
from app.schemas.console_presentation import ConsolePresentationRead, MemberConsolePreferences


class ChatHomeOverrides(BaseSchema):
    """Omitted PATCH fields stay unchanged; null clears one inherited override."""

    model_config = ConfigDict(extra="forbid")

    inbox: StrictBool | None = Field(
        default=None,
        description="Inbox preview on the empty chat home; never changes Inbox access.",
    )
    starters: StrictBool | None = Field(
        default=None, description="Suggested prompts below the empty chat composer."
    )
    greeting: StrictBool | None = Field(
        default=None, description="Welcome heading on the empty chat home; not agent behavior."
    )
    feature_hints: StrictBool | None = Field(
        default=None,
        description="Contextual product-discovery hints on chat home; essential labels and tooltips remain.",
    )

    def changes(self) -> dict[str, bool | None]:
        """The supplied fields, retaining explicit clears without accepting arbitrary keys."""
        values = {
            "inbox": self.inbox,
            "starters": self.starters,
            "greeting": self.greeting,
            "feature_hints": self.feature_hints,
        }
        return {key: value for key, value in values.items() if key in self.model_fields_set}


class ChatHomeOptions(BaseSchema):
    """Effective presentation, defaulting to the existing chat-home experience."""

    inbox: bool = True
    starters: bool = True
    greeting: bool = True
    feature_hints: bool = True


def resolve_chat_home(
    available: ChatHomeOverrides, defaults: ChatHomeOverrides, preferences: ChatHomeOverrides
) -> ChatHomeOptions:
    """Only the deployment ceiling restricts a member's presentation choice."""

    def resolve(ceiling: bool | None, organization: bool | None, member: bool | None) -> bool:
        return ceiling is not False and (
            member if member is not None else organization if organization is not None else True
        )

    return ChatHomeOptions(
        inbox=resolve(available.inbox, defaults.inbox, preferences.inbox),
        starters=resolve(available.starters, defaults.starters, preferences.starters),
        greeting=resolve(available.greeting, defaults.greeting, preferences.greeting),
        feature_hints=resolve(
            available.feature_hints, defaults.feature_hints, preferences.feature_hints
        ),
    )


class OnboardingReminderOverrides(BaseSchema):
    """Presentation frequency only; null inherits the parent/default of one day."""

    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool | None = Field(
        default=None, description="Show setup reminders here; null inherits the parent default."
    )
    snooze_days: Literal[1, 3, 7] | None = Field(
        default=None,
        description="Days after dismissal before the next reminder: 1, 3 or 7; null inherits.",
    )

    @field_validator("snooze_days", mode="before")
    @classmethod
    def integer_days(cls, value: object) -> object:
        if value is True or value is False:
            raise ValueError("Snooze days must be 1, 3 or 7")
        return value

    def changes(self) -> dict[str, bool | int | None]:
        values: dict[str, bool | int | None] = {
            "enabled": self.enabled,
            "snooze_days": self.snooze_days,
        }
        return {key: value for key, value in values.items() if key in self.model_fields_set}


class OnboardingReminderOptions(BaseSchema):
    enabled: bool = True
    snooze_days: Literal[1, 3, 7] = 1


class OnboardingReminderRead(BaseSchema):
    availability: bool = True
    organization_defaults: OnboardingReminderOverrides
    preferences: OnboardingReminderOverrides
    effective: OnboardingReminderOptions


def resolve_onboarding_reminders(
    available: bool | None,
    defaults: OnboardingReminderOverrides,
    preferences: OnboardingReminderOverrides,
) -> OnboardingReminderRead:
    return OnboardingReminderRead(
        availability=available is not False,
        organization_defaults=defaults,
        preferences=preferences,
        effective=OnboardingReminderOptions(
            enabled=available is not False
            and (
                preferences.enabled
                if preferences.enabled is not None
                else defaults.enabled
                if defaults.enabled is not None
                else True
            ),
            snooze_days=preferences.snooze_days or defaults.snooze_days or 1,
        ),
    )


class ChatCostRead(BaseSchema):
    availability: bool = True
    organization_policy: ChatCostVisibility = ChatCostVisibility.EVERYONE
    preference: StrictBool | None = None
    permitted: bool = True
    effective: bool = True


def resolve_chat_costs(
    available: bool | None,
    policy: ChatCostVisibility,
    preference: bool | None,
    *,
    eligible: bool,
    spend_privileged: bool,
) -> ChatCostRead:
    permitted = eligible and permits_chat_costs(
        policy, available=available, spend_privileged=spend_privileged
    )
    return ChatCostRead(
        availability=available is not False,
        organization_policy=policy,
        preference=preference,
        permitted=permitted,
        effective=permitted and preference is not False,
    )


class ConsoleExperienceRead(BaseSchema):
    """The active membership's hierarchy, without deployment policy unrelated to the console."""

    presentation: ConsolePresentationRead = Field(default_factory=ConsolePresentationRead)

    costs: ChatCostRead = Field(default_factory=ChatCostRead)
    reminders: OnboardingReminderRead
    availability: ChatHomeOptions
    organization_defaults: ChatHomeOverrides
    preferences: ChatHomeOverrides
    effective: ChatHomeOptions


class ConsoleExperienceUpdate(BaseSchema):
    """Change named settings of my active membership; null clears an override."""

    console: MemberConsolePreferences | None = None

    model_config = ConfigDict(extra="forbid")
    chat_costs: StrictBool | None = None
    preferences: ChatHomeOverrides | None = None
    reminders: OnboardingReminderOverrides | None = None


SidebarPromotionClient = Literal["desktop-browser", "mobile-browser", "native"]


class SidebarOnboardingPromotionRead(BaseSchema):
    kind: Literal["onboarding"] = "onboarding"
    scope: Literal["deployment", "organization", "personal"]
    snooze_days: Literal[1, 3, 7]
    steps_done: int | None = Field(
        default=None,
        ge=0,
        description="Steps of this setup before the one last visited; null where the scope has one step or the step is not in its order",
    )
    steps_total: int | None = Field(
        default=None, ge=2, description="How many steps this setup asks, when it is counted"
    )


class SidebarDesktopPromotionRead(BaseSchema):
    kind: Literal["desktop"] = "desktop"


class SidebarPromotionsRead(BaseSchema):
    """Ordered invitations; server time owns expiry, and scope identifies the response."""

    user_id: UUID
    organization_id: UUID | None
    server_time: datetime
    refresh_at: datetime | None = None
    items: list[SidebarOnboardingPromotionRead | SidebarDesktopPromotionRead]
