"""Schemas for an organization's tool rules. What a rule means is `app.agents.tool_rules.ToolRule`."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.agents.tool_rules import ToolRule, ToolRuleCondition, ToolRuleDecision, ToolSelector
from app.schemas.base import BaseSchema
from app.schemas.routine_sources import Fingerprint
from app.schemas.routine_tool_keys import AllowBlockedReason

type ToolRuleWarning = Literal[
    "server_removed",
    "tool_unknown",
    "tool_unchecked",
    "argument_unknown",
    "arguments_unchecked",
    "runs_locally",
]


class OrganizationToolRuleSpec(ToolRule):
    """A rule for every agent of an organization."""

    every_time: bool = Field(
        default=False,
        description=(
            "Ask on every call in routines and workflows too. Without it, a person may "
            "consent once to one tool in one routine or one workflow version."
        ),
    )

    @field_validator("every_time")
    @classmethod
    def _only_an_ask_asks(cls, every_time: bool, info: ValidationInfo) -> bool:
        if every_time and info.data.get("decision") == "deny":
            raise ValueError("A rule that refuses every call asks nobody")
        return every_time


class ToolRuleUpdate(BaseModel):
    """A change to a rule. A field left out, or null, stays as it is.

    Every standing consent to the rule ends with it: somebody agreed to an exception
    from the rule as it was.
    """

    model_config = ConfigDict(extra="forbid")

    decision: ToolRuleDecision | None = Field(
        default=None, description="Changing it to `deny` also turns `every_time` off."
    )
    tool: ToolSelector | None = None
    when: list[ToolRuleCondition] | None = Field(
        default=None, max_length=10, description="Replaces every condition of the rule."
    )
    every_time: bool | None = None


class ToolRuleRead(OrganizationToolRuleSpec):
    """A rule, and what the person reading it should know about it."""

    id: UUID
    server_name: str | None = Field(
        default=None,
        description="The MCP server's name, as it last was if the connection is gone",
    )
    server_addresses: list[str] = Field(
        default_factory=list,
        description=(
            "The host of the MCP server, and the port when it is not the web's own: where it is, "
            "or last was if the connection is gone. A catalog service has a host from the catalog "
            "and one from each shared connection to it. The rule also reaches other connections "
            "to these hosts."
        ),
    )
    former_addresses: list[str] = Field(
        default_factory=list,
        description=(
            "The other hosts where the server was since the rule was written. The rule still "
            "reaches the connections to it there."
        ),
    )
    warnings: list[ToolRuleWarning] = Field(
        default_factory=list,
        description=(
            "`server_removed`: the connection is gone; the rule still covers other connections "
            "to that server. `tool_unknown`: no such tool is there now. `tool_unchecked`: the server's tools are not known, so the name was "
            "not checked. `argument_unknown`: the "
            "tool no longer has an argument the rule names, so its condition cannot be told and "
            "does not narrow the rule. `arguments_unchecked`: nothing describes the arguments, "
            "so their names were not checked. `runs_locally`: the model provider can run this "
            "tool itself; the rule makes this deployment run it."
        ),
    )
    created_by_user_id: UUID | None = None
    created_at: datetime
    updated_at: datetime | None = None


class ToolRuleList(BaseSchema):
    items: list[ToolRuleRead]
    total: int


class AgentToolRuleRead(BaseSchema):
    """What a rule does to one tool of an agent, or to every tool of one source.

    The source is named the way the agent binds it, so a rule about another
    connection to the same server is found on the agent's own.
    """

    model_config = ConfigDict(frozen=True)

    source: Literal["capability", "mcp", "platform"]
    capability_id: str | None = None
    connection_id: UUID | None = None
    catalog_key: str | None = None
    tool: str | None = Field(description="Null is every tool of the source")
    decision: ToolRuleDecision
    conditional: bool = Field(
        description="It depends on the call's arguments. On what exactly is not said here."
    )


class AgentToolRuleList(BaseSchema):
    items: list[AgentToolRuleRead]
    total: int


class RoutineRuleConsentRead(BaseSchema):
    """A standing consent to one rule, for one tool of one routine."""

    id: UUID
    consented_by_user_id: UUID | None = Field(
        default=None,
        description="Null once that person's account is gone; the consent stays in force",
    )
    created_at: datetime
    in_force: bool = Field(
        description=(
            "False when the routine does something else since, the connection leads to another "
            "server, the rule asks every time, or the organization no longer lets anybody "
            "waive approvals"
        )
    )


class RoutineRuledTool(BaseSchema):
    """A tool of a routine that one of the organization's rules covers."""

    rule_id: UUID
    decision: ToolRuleDecision
    every_time: bool
    conditional: bool = Field(
        description="The rule depends on the call's arguments, which only its managers may read"
    )
    source: Literal["capability", "mcp", "platform"]
    capability_id: str | None = None
    connection_id: UUID | None = None
    tool: str
    name: str = Field(description="What the routine's agent calls the tool")
    account_name: str | None = Field(
        default=None,
        description="The connection's name. Null for a personal account that is not the caller's",
    )
    server_address: str | None = Field(
        default=None,
        description=(
            "The host of the connection's server. For a tool that is not offered, the one the "
            "consent was given for"
        ),
    )
    offered: bool = Field(
        default=True,
        description="False for a consent to a tool the routine's agents do not have now",
    )
    consent: RoutineRuleConsentRead | None = None


class RoutineRuleConsents(BaseSchema):
    """The organization's rules over one routine's tools, and the consents given in advance."""

    items: list[RoutineRuledTool]
    total: int
    review_token: Fingerprint
    can_consent: bool
    consent_blocked_reason: AllowBlockedReason | None = None
    follows_published_agent: bool = Field(
        description=(
            "The routine runs whatever version of its agent is published, so a consent also "
            "holds for instructions written later. Pin a version to keep the two together"
        )
    )
    unlisted_accounts: int = Field(
        default=0,
        description="How many accounts need a connection check before their tools can be shown",
    )


class RoutineRuleConsentTarget(BaseModel):
    """One listed tool to let run, under one rule."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: UUID
    tool: str = Field(min_length=1, max_length=255)
    connection_id: UUID | None = None


class RoutineRuleConsentCreate(BaseModel):
    """The tools to let run without asking, out of a list the caller has seen."""

    model_config = ConfigDict(extra="forbid")

    review_token: Fingerprint
    tools: list[RoutineRuleConsentTarget] = Field(min_length=1, max_length=500)
