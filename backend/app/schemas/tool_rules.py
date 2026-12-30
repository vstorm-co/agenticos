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


MAX_REACHED = 500
"""How many routines and workflows one preview lists, and one save can keep."""

_KEEP = (
    "What goes on without asking, out of the preview. The caller consents to it for every "
    "tool that the preview names there. Needs `approvals:decide` in a console session, and "
    "a rule that asks and accepts consents."
)


class KeptWork(BaseModel):
    """A routine or workflow version from the preview that goes on without asking."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["routine", "workflow"]
    id: UUID
    review_token: Fingerprint = Field(
        description="The item's `review_token`. The save is refused when the item is another now"
    )


class ToolRuleCreate(OrganizationToolRuleSpec):
    """A new rule, and the work that it does not stop."""

    keep: list[KeptWork] | None = Field(default=None, max_length=MAX_REACHED, description=_KEEP)

    def rule(self) -> OrganizationToolRuleSpec:
        return OrganizationToolRuleSpec.model_validate(self.model_dump(exclude={"keep"}))


class ToolRuleChange(BaseModel):
    """A change to a rule. A field left out, or null, stays as it is."""

    model_config = ConfigDict(extra="forbid")

    decision: ToolRuleDecision | None = Field(
        default=None, description="Changing it to `deny` also turns `every_time` off."
    )
    tool: ToolSelector | None = None
    when: list[ToolRuleCondition] | None = Field(
        default=None, max_length=10, description="Replaces every condition of the rule."
    )
    every_time: bool | None = None


class ToolRuleUpdate(ToolRuleChange):
    """A change to a rule, and the work that it does not stop.

    Every standing consent to the rule ends with it: somebody agreed to an exception
    from the rule as it was. `keep` gives new ones.
    """

    keep: list[KeptWork] | None = Field(
        default=None,
        max_length=MAX_REACHED,
        description=(
            f"{_KEEP} It is the whole list: sent with a rule that stays the same, it still "
            "ends the consents of what it leaves out."
        ),
    )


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
            "does not narrow the rule. `arguments_unchecked`: nothing describes the arguments, or "
            "the tool's schema is too long to read, so their names were not checked. A condition "
            "on a schema that is too long cannot be told either. `runs_locally`: the model "
            "provider can run this tool itself; the rule makes this deployment run it."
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


class RuleArgument(BaseSchema):
    """An argument of a tool that a condition can be about."""

    name: str = Field(description="What a condition calls it: `to`, or `message.to` in an object")
    type: Literal["text", "object"] = Field(
        description=(
            "`text` is also a list of texts. An `object` holds fields that nothing describes, and "
            "a condition names one of them: `body.subject`."
        )
    )
    values: list[str] | None = Field(
        default_factory=list,
        description=(
            "The values the tool takes, without those that a condition cannot hold. Empty when "
            "it takes any text. Null when it takes only some and they are not listed"
        ),
    )


class RuleTool(BaseSchema):
    tool: str = Field(description="What a rule calls it")
    description: str = Field(description="The first line of what the model reads")
    arguments: list[RuleArgument] = Field(
        description="The arguments that a condition can compare, the outermost first"
    )
    arguments_incomplete: bool = Field(
        description=(
            "Whether there may be others, which a condition can name too: nothing describes "
            "them, or the tool's schema is too long to list whole or contains itself"
        )
    )


class RuleToolSource(BaseSchema):
    """What a rule can name in `tool`: a capability, an MCP server or the platform."""

    source: Literal["capability", "mcp", "platform"]
    capability_id: str | None = None
    connection_id: UUID | None = Field(
        default=None, description="The shared connection. A rule names the server by it"
    )
    catalog_key: str | None = Field(
        default=None,
        description=(
            "The catalog service. A rule names the server by it where there is no `connection_id`"
        ),
    )
    name: str | None = Field(default=None, description="Null for the platform's own tools")
    server_address: str | None = Field(default=None, description="The host of the MCP server")
    tools: list[RuleTool] | None = Field(
        description="Null when nobody knows them, because the server was not asked yet"
    )


class RuleToolSourceList(BaseSchema):
    items: list[RuleToolSource]
    total: int


type NotSuggestedReason = Literal["some_calls_ask_today", "some_calls_are_refused_today"]


class ReachedTool(BaseSchema):
    """A tool that runs with nobody asked today, and that the rule is about."""

    name: str = Field(description="What the agent that has the tool calls it")
    account_name: str | None = Field(
        default=None,
        description="The connection's name. Null for a personal account that is not the caller's",
    )
    server_address: str | None = Field(
        default=None, description="The host of the connection's server"
    )


class ReachedWork(BaseSchema):
    """A routine, or the published version of a workflow, that uses such a tool today."""

    kind: Literal["routine", "workflow"]
    id: UUID = Field(description="The routine, or the workflow's published version")
    name: str | None = Field(default=None, description="Null for a routine nobody named")
    agent_id: UUID | None = Field(default=None, description="The routine's agent")
    agent_name: str | None = None
    workflow_id: UUID | None = None
    review_token: Fingerprint = Field(description="Names the item exactly as it is shown here")
    suggested: bool = Field(
        description=(
            "Offer it as kept. False when a consent would do more than let it go on as it "
            "does today: some calls that wait or are refused now would run too"
        )
    )
    not_suggested_reason: NotSuggestedReason | None = None
    follows_published_agent: bool = Field(
        description=(
            "It runs whatever version of its agent is published, so a consent also holds for "
            "instructions written later"
        )
    )
    tools: list[ReachedTool]


class ToolRulePreview(BaseSchema):
    """What a rule would change on the day it is saved.

    Only what uses the rule's tools with nobody asked today. The rest already asks.
    """

    agents: int = Field(
        description="How many published agents, as they run by default, have a tool of the rule"
    )
    items: list[ReachedWork]
    total: int
    not_listed: int = Field(
        default=0,
        description=(
            "How many more there are than one preview lists. They cannot be kept in this save, "
            "so the rule applies to them"
        ),
    )
    hidden: int = Field(
        default=0,
        description="How many more there are that the caller may not open. The rule applies to them",
    )
    unlisted_accounts: int = Field(
        default=0,
        description=(
            "How many accounts of the rule's server need a connection check before their tools "
            "are known. What uses them is not in this preview"
        ),
    )
    can_consent: bool = Field(
        description=(
            "Whether a save of this rule accepts `keep` from the caller. False for a rule that "
            "refuses or asks every time, with no `consent_blocked_reason`"
        )
    )
    consent_blocked_reason: AllowBlockedReason | None = None


class RuleConsentRead(BaseSchema):
    """A standing consent to one rule, for one tool of one routine or workflow version."""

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


class RuledTool(BaseSchema):
    """A tool of a routine or a workflow that one of the organization's rules covers."""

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
    name: str = Field(description="What an agent that has the tool calls it")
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
        description="False for a consent to a tool that is not there now",
    )
    consent: RuleConsentRead | None = None


class RuleConsents(BaseSchema):
    """The organization's rules over some tools, and who let which of them run in advance."""

    total: int
    review_token: Fingerprint
    can_consent: bool
    consent_blocked_reason: AllowBlockedReason | None = None
    unlisted_accounts: int = Field(
        default=0,
        description="How many accounts need a connection check before their tools can be shown",
    )


class RoutineRuleConsents(RuleConsents):
    """The organization's rules over one routine's tools, and the consents given in advance."""

    items: list[RuledTool]
    follows_published_agent: bool = Field(
        description=(
            "The routine runs whatever version of its agent is published, so a consent also "
            "holds for instructions written later. Pin a version to keep the two together"
        )
    )


class WorkflowStepName(BaseSchema):
    node_id: UUID
    name: str = Field(description="The step's label, or what kind of step it is")


class RuledWorkflowStep(WorkflowStepName):
    """A step that calls a tool, itself or through its agent."""

    asks_anyway: bool = Field(
        description=(
            "The step or its agent asks a person about this tool by its own settings, so a "
            "consent does not keep it from waiting"
        )
    )


class WorkflowRuledTool(RuledTool):
    steps: list[RuledWorkflowStep] = Field(
        default_factory=list, description="The steps that call the tool"
    )


class WorkflowRuleConsents(RuleConsents):
    """The organization's rules over the tools of a workflow's draft or of one version."""

    items: list[WorkflowRuledTool]
    follows_published_agent: bool = Field(
        description=(
            "A step runs whatever version of its agent is published, so a consent also holds "
            "for instructions written later. Pin the version in the step to keep the two together"
        )
    )
    open_steps: list[WorkflowStepName] = Field(
        default_factory=list,
        description=(
            "Python steps that pick an MCP tool or an agent only when they run. What they "
            "call is not listed, and a consent to a listed tool holds for them too"
        ),
    )


class RuleConsentRequested(BaseSchema):
    """What became of asking somebody else for a consent."""

    asked: int = Field(description="How many people who may consent were told")
    already_asked: bool = Field(
        description="They were told about the same list today, so nobody was told again"
    )


class RuleConsentTarget(BaseModel):
    """One listed tool to let run, under one rule."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: UUID
    tool: str = Field(min_length=1, max_length=255)
    connection_id: UUID | None = None


class RuleConsentCreate(BaseModel):
    """The tools to let run without asking, out of a list the caller has seen."""

    model_config = ConfigDict(extra="forbid")

    review_token: Fingerprint
    tools: list[RuleConsentTarget] = Field(min_length=1, max_length=500)
