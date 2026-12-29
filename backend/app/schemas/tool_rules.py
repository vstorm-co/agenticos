"""Schemas for an organization's tool rules. What a rule means is `app.agents.tool_rules.ToolRule`."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.agents.tool_rules import ToolRule, ToolRuleCondition, ToolRuleDecision, ToolSelector
from app.schemas.base import BaseSchema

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
