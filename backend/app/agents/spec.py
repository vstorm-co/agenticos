"""The agent spec - the contract between the Builder and the runtime.

An agent is data, not code. This module defines exactly what that data is, and
it is the most load-bearing type in the platform: the Builder edits it, the
database versions it, the factory instantiates it, and a client exports it to
their own git repository as YAML. Everything else can be rewritten; changing
this shape breaks stored agents.

Design rules that follow from that, and are worth keeping:

*References, never values.* A spec names a model profile, a collection, a tool
id - it never embeds a model string, a connection string, or (least of all) a
secret. That is what makes a spec safe to commit to a client's repository and
what lets an organization rotate a key without touching a single agent.

*Additive evolution.* New fields get defaults so an agent published today still
loads after an upgrade. Removing or renaming a field is a migration, not an
edit.

*Validated at publish.* A spec that references a missing tool or an ungranted
scope is rejected when saved, so a broken agent never reaches a conversation.
"""

import json
import logging
from collections import Counter
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

import yaml
from jsonschema import exceptions as jsonschema_errors
from jsonschema import validators
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_ai.tools import ToolUIVisibility

from app.agents.capabilities import LOAD_CAPABILITY, CapabilityBinding, ToolOverride
from app.agents.table_bindings import TableGrant
from app.core.currency import CurrencyAmount, MonetaryTerm

logger = logging.getLogger(__name__)

# 8 adds `observability.organization` and `observability.project` - where an
# agent's traces can be *read*, which a write token does not say. Both optional
# with a default, so every stored document keeps loading unchanged and there is no
# migration to write: this is the free half of the table in the `agent-spec`
# skill, and the bump is here so a reader can tell when the field appeared.
#
# 9 adds `context_ids` - context files the agent injects into its instructions or
# exposes through the `context` capability's tool. Same free half of the table:
# a list with an empty default, so every stored spec loads unchanged.
#
# 10 replaces `mcp_server_ids` with `mcp_servers`, a list of typed references,
# because the binding grew a policy: whether a run may reach the same service
# through the *runner's own* account instead of the organization's. A bare id
# had nowhere to carry that, and a second parallel list of flagged ids is two
# lists that drift.
#
# 11 makes that policy the binding's *kind* rather than a flag on it. A binding
# is either the organization's connection, used by everybody, or a service each
# person reaches through their own account - `account: "personal"` with a
# `catalog_key` and no connection at all. The flag
# `use_personal_when_available` is withdrawn: it substituted a credential in
# private conversations only, which left a personal account working in a direct
# message and silently absent from the channel next to it.
#
# 12 withdraws two of the `skills` capability's tools. `pydantic-ai-skills` 2.0
# makes each skill a deferred capability, so the catalog the model reads is its
# own and `load_capability` opens a skill - which leaves `list_skills` and
# `load_skill` as names for a mechanism nobody calls. A binding that gated or
# renamed either is migrated by dropping that entry.
#
# 13 makes the web browser one capability (#2127). `browser_choice` - the
# step-by-step browser, whose steps a TypeSafe model picked - folds into
# `browser_use`, which now runs this repository's loop on the run's own model:
# the id, its tool `browse_page` → `browse_web`, and its config, minus the
# decision-model settings and the TypeSafe key. A `browser_use` binding drops the
# settings of the engine it no longer runs (`mode`, `headless`) and keeps
# `use_vision` as `vision`. A spec that bound both keeps the step-by-step one,
# which was the one that could run.
#
# 14 withdraws the Tables capability. Table grants remain app-binding data;
# agent operations use the platform MCP, which must be explicitly connected.
#
# 15 versions skills. `skill_bindings` says, for a bound skill that should not
# read its main line's newest version, which main version to stay on or which
# fork to follow. Nothing migrates: a spec without the field reads main, latest,
# which is what every agent did before skills had versions.
#
# 16 makes an organization or personal MCP binding that states no `approval` ask
# before the server's writes (`writes`) instead of running every tool (`none`). A
# spec of an earlier version that states none keeps `none`, which is what it ran
# with: see `_migrate_version_15_mcp_approval`.
SPEC_VERSION = 16

_MCP_WRITES_BY_DEFAULT = 16
"""The spec version from which an MCP binding that states no approval asks before writes."""


MAX_STARTERS = 4
"""How many first messages an agent offers - what an empty chat shows at once."""

Starter = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
"""One first message: a line somebody sends with a click, so short. A blank one
is dropped by `AgentSpec` rather than refused - the Builder saves as it is typed,
and a starter cleared to retype it is not an invalid draft."""

StarterIcon = Literal[
    "message",
    "compass",
    "search",
    "calendar",
    "mail",
    "code",
    "chart",
    "file",
    "lightbulb",
    "check",
    "globe",
    "sparkles",
]
StarterIcons = Annotated[dict[Starter, StarterIcon], Field(max_length=MAX_STARTERS)]
StarterTitle = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
StarterTitles = Annotated[dict[Starter, StarterTitle], Field(max_length=MAX_STARTERS)]

ApprovalMode = Literal["default", "required", "never"]

# What a run's traces are allowed to carry. `full` is the default so nothing
# stored changes behaviour; `none` keeps timing, tokens, cost and tool names but
# no message text or tool arguments. There is deliberately no `redacted` middle
# ground: an export a PII filter has been over is a guarantee nobody can audit,
# because the identifier it missed has already left (#1616).
TraceContent = Literal["full", "none"]


def trace_content_block(content: TraceContent) -> ObservabilitySpec | None:
    """An observability block that carries a content mode and nothing else.

    What a specialist gets, whether its author wrote it inline or the run's model
    invented it mid-run. A specialist has no Logfire project of its own and must
    never be handed the parent's write token, but `content` is not a destination -
    it is a rule about what may be recorded anywhere, and the run being recorded
    is the parent's.

    `full` is `None` rather than an empty block: it changes nothing at
    instrumentation, so writing one into every specialist ever built would be a
    field that exists to be read as "somebody configured this".
    """
    return None if content == "full" else ObservabilitySpec(content=content)


_WITHDRAWN_MCP_FLAG = "use_personal_when_available"
_LEGACY_RENAME_CAPABILITY = "knowledge"
_LEGACY_RENAME_TOOL = "search_documents"
_THINKING_CAPABILITY = "thinking"
_SKILLS_CAPABILITY = "skills"
_CONTEXT_CAPABILITY = "context"
_KNOWLEDGE_CAPABILITY = "knowledge"
_DELEGATION_CAPABILITY = "subagents"
_LOAD_SKILL = "load_skill"
_WITHDRAWN_SKILL_TOOLS = frozenset({"list_skills", _LOAD_SKILL})
_TABLES_CAPABILITY = "virtual_tables"
_BROWSER = "browser_use"
_FOLDED_BROWSER = "browser_choice"
_FOLDED_BROWSER_TOOL = ("browse_page", "browse_web")
_WITHDRAWN_BROWSER_CONFIG = frozenset(
    {"decision_model", "decision_base_url", "min_confidence", "mode", "headless", "use_vision"}
)


class _WithdrawnTablesConfig(BaseModel):
    tables: list[TableGrant] = Field(default_factory=list)


def _without_table_capability(data: Any, *, keep_grants: bool) -> Any:
    if not isinstance(data, dict) or not isinstance(data.get("capabilities"), list):
        return data
    items = [
        item.model_dump(mode="json") if isinstance(item, CapabilityBindingSpec) else item
        for item in data["capabilities"]
    ]
    legacy = [
        item for item in items if isinstance(item, dict) and item.get("id") == _TABLES_CAPABILITY
    ]
    if not legacy:
        return data
    migrated = {**data, "capabilities": [item for item in items if item not in legacy]}
    if keep_grants and "table_bindings" not in data:
        migrated["table_bindings"] = [
            grant.model_dump(mode="json")
            for item in legacy
            if item.get("enabled", True)
            for grant in _WithdrawnTablesConfig.model_validate(item.get("config", {})).tables
        ]
    logger.warning("Removing withdrawn Tables capability; use AgenticOS MCP for table operations")
    return migrated


def _one_browser(data: Any) -> Any:
    """Drop a version-12 `browser_use` binding that a `browser_choice` one replaces.

    Version 13 folds `browser_choice` into `browser_use`, so a spec that bound both
    would bind the same capability twice after the move - which `_ids_are_unique`
    refuses, making a stored spec unreadable. The step-by-step binding is kept: it
    is the one that could run, and its endpoint is the one that was configured.
    """
    if not isinstance(data, dict) or not isinstance(data.get("capabilities"), list):
        return data
    ids = {item.get("id") for item in data["capabilities"] if isinstance(item, dict)}
    if not {_BROWSER, _FOLDED_BROWSER} <= ids:
        return data
    logger.warning(
        "Dropping a `%s` binding: the `%s` binding beside it becomes the web browser.",
        _BROWSER,
        _FOLDED_BROWSER,
    )
    return {
        **data,
        "capabilities": [
            item
            for item in data["capabilities"]
            if not (isinstance(item, dict) and item.get("id") == _BROWSER)
        ],
    }


_THINKING_SETTING = "thinking"
_MODEL_SETTINGS_WITHDRAWN = frozenset(
    {
        "extra_body",
        "extra_headers",
        "logit_bias",
        "frequency_penalty",
        "presence_penalty",
        "top_k",
        "seed",
        "stop_sequences",
        "service_tier",
        "tool_choice",
        _THINKING_SETTING,
    }
)


class CapabilityBindingSpec(BaseModel):
    """One capability as this agent uses it.

    A capability is the unit worth switching on or off, and it covers things
    that are not tools at all, like a guardrail or a compaction strategy.

    Two things are decided finer than that, and both key on a tool's stable id.
    A capability that reads and writes is two decisions wearing one name, so
    `tool_approval` overrides `approval` for one tool - approve the write,
    leave the read alone. And what the model *reads* about a tool is the
    strongest prompt in the product, so `tool_overrides` reworks its name and
    description for this agent without forking the capability.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="Registry id of the capability - stable across renames")
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Validated against the capability's config schema at publish time",
    )
    approval: ApprovalMode = Field(
        default="default",
        description=(
            "The default for every tool this capability contributes; "
            "'default' leaves tools ungated unless a per-tool override requires approval"
        ),
    )
    tool_approval: dict[str, ApprovalMode] = Field(
        default_factory=dict,
        description=(
            "Per-tool overrides on top of 'approval', keyed by the tool's "
            "stable id - not the name the model sees, which a binding may "
            "rename. An id no such capability exposes is refused at publish."
        ),
    )
    tool_overrides: dict[str, ToolOverride] = Field(
        default_factory=dict,
        description=(
            "Per-tool name and description overrides, keyed by the tool's "
            "stable id. An id no such capability exposes is refused at publish, "
            "and so is a name a model could not call."
        ),
    )
    secret_id: UUID | None = Field(
        default=None,
        description=(
            "Which of the organization's secrets satisfies this capability's "
            "requirement. An id, never a value - a spec is exported to a client's "
            "git repository. Refused at publish if it does not exist, is the "
            "wrong kind, or belongs to another organization."
        ),
        json_schema_extra={"x-resource": "secret"},
    )
    enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def _fold_the_knowledge_capabilitys_own_rename(cls, data: Any) -> Any:
        """Move a version-3 knowledge rename into the general field.

        `knowledge` used to carry `tool_name` and `tool_description` in
        its own config - a mechanism one capability invented for itself, which
        approval could not see through. Its schema no longer has those keys, and
        a Pydantic model ignores what it does not declare: without this, every
        agent published against version 3 would quietly lose its rename, and the
        model would start seeing a tool the instructions never mention.

        An override the spec states explicitly wins, so re-reading a spec this
        already migrated changes nothing.
        """
        if not isinstance(data, dict) or data.get("id") != _LEGACY_RENAME_CAPABILITY:
            return data
        config = data.get("config")
        if not isinstance(config, dict):
            return data
        legacy = {
            "name": config.get("tool_name"),
            "description": config.get("tool_description"),
        }
        if not any(legacy.values()):
            return data
        return {
            **data,
            "config": {
                key: value
                for key, value in config.items()
                if key not in ("tool_name", "tool_description")
            },
            "tool_overrides": {
                _LEGACY_RENAME_TOOL: legacy,
                **(data.get("tool_overrides") or {}),
            },
        }

    @model_validator(mode="before")
    @classmethod
    def _drop_the_skills_tools_version_12_withdrew(cls, data: Any) -> Any:
        """Let a version-11 skills binding load without its withdrawn tools.

        `list_skills` and `load_skill` were this platform's names for a
        mechanism pydantic-ai now owns: each skill is a deferred capability, and
        the model reads the catalog in its own capability list and opens one
        with `load_capability`. Neither name is a tool any more, so a binding
        that gated or renamed one is refused at publish - which would make every
        stored spec that did so unpublishable, and a rename of a tool that no
        longer exists is not a decision worth preserving.

        Dropped rather than refused, and said out loud, for the reason
        `_MODEL_SETTINGS_WITHDRAWN` is: `extra="forbid"` does not apply to these
        keys, but publish validation does, and an agent nobody touched should
        not stop republishing. `read_skill_resource` survives the move and is
        left exactly as the binding states it.
        """
        if not isinstance(data, dict) or data.get("id") != _SKILLS_CAPABILITY:
            return data
        migrated = dict(data)
        for key in ("tool_approval", "tool_overrides"):
            stated = data.get(key)
            if not isinstance(stated, dict):
                continue
            withdrawn = _WITHDRAWN_SKILL_TOOLS & stated.keys()
            if not withdrawn:
                continue
            kept = {tool_id: value for tool_id, value in stated.items() if tool_id not in withdrawn}
            # `load_skill`'s *approval* is not a name for a withdrawn mechanism,
            # it is a decision about whether a person sees a skill being opened
            # before it is - and `load_capability` opens one now. Dropping it
            # ungated an agent whose publisher had deliberately gated it, on
            # every surface including a public embed (#1704 review). The
            # override is a different matter: it renames a tool that is gone.
            carried = stated.get(_LOAD_SKILL)
            if key == "tool_approval" and carried is not None:
                kept.setdefault(LOAD_CAPABILITY, carried)
            logger.warning(
                "Migrating `%s` for skills tools this spec version no longer exposes: %s. "
                "A skill is opened with `read_skill`; its approval retains the stable "
                "`load_capability` key.",
                key,
                ", ".join(sorted(withdrawn)),
            )
            migrated[key] = kept
        return migrated

    @model_validator(mode="before")
    @classmethod
    def _fold_the_browsers_version_13_merged(cls, data: Any) -> Any:
        """Let a version-12 browser binding load as the one web browser.

        `browser_choice` becomes `browser_use`: the id, its tool's approval and
        override under the new tool name, and its config. The settings of the
        engines that are gone are dropped and said out loud - a decision model, a
        confidence floor, a playwright `mode` - and so is the TypeSafe key, which
        nothing reads now. `use_vision` survives as `vision`. A value the binding
        states under the new name wins, so a migrated binding reads the same twice.
        """
        if not isinstance(data, dict) or data.get("id") not in (_BROWSER, _FOLDED_BROWSER):
            return data
        migrated = dict(data)
        config = data.get("config")
        if isinstance(config, dict):
            withdrawn = _WITHDRAWN_BROWSER_CONFIG & config.keys()
            if withdrawn:
                logger.warning(
                    "Dropping web browser settings this spec version no longer has: %s",
                    ", ".join(sorted(withdrawn)),
                )
                kept = {key: value for key, value in config.items() if key not in withdrawn}
                if "use_vision" in config:
                    kept.setdefault("vision", config["use_vision"])
                if kept.get("cdp_url") is None:
                    kept.pop("cdp_url", None)
                migrated["config"] = kept
        if data.get("id") != _FOLDED_BROWSER:
            return migrated
        old_tool, new_tool = _FOLDED_BROWSER_TOOL
        migrated["id"] = _BROWSER
        if migrated.get("secret_id") is not None:
            logger.warning("Dropping the step-by-step browser's decision-model key.")
            migrated["secret_id"] = None
        for key in ("tool_approval", "tool_overrides"):
            stated = data.get(key)
            if isinstance(stated, dict) and old_tool in stated:
                renamed = {k: v for k, v in stated.items() if k != old_tool}
                renamed.setdefault(new_tool, stated[old_tool])
                migrated[key] = renamed
        return migrated

    def to_binding(self) -> CapabilityBinding:
        return CapabilityBinding(
            capability_id=self.id,
            config=self.config,
            tool_overrides=self.tool_overrides,
            secret_id=self.secret_id,
            enabled=self.enabled,
        )


class BudgetSpec(BaseModel):
    """Spending limit for this agent.

    One monthly cap, metered against this agent's own runs. The platform has
    exactly two budget levels - the agent's and the organization's - and this
    is the agent's half. The numeric field remains accounting USD for compatible
    clients. Optional original monetary terms retain the input unit and quote;
    new declarations are request-only and validated against the server quote.
    """

    model_config = ConfigDict(extra="forbid")

    monthly_usd: float | None = Field(default=None, gt=0)
    hourly_percent: float = Field(
        default=10,
        gt=0,
        le=100,
        # A budget that keeps the default stores as it did before the field existed.
        exclude_if=lambda value: value == 10,
        description=(
            "How much of `monthly_usd` the agent may spend in one clock hour before "
            "its unattended runs - routines, watches, triggers, schedules - stop until "
            "the hour ends. Chats keep working. Read only with a monthly cap."
        ),
    )
    monetary_inputs: dict[str, CurrencyAmount] = Field(default_factory=dict, exclude=True)
    monetary_terms: dict[Literal["monthly_usd"], MonetaryTerm] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )


class LoopGuardSpec(BaseModel):
    """How this agent is stopped when it loops on its tool calls (#2086).

    On for every agent, including one published before it existed: a run that
    calls the same tool with the same arguments again and again spends its
    budget and returns nothing. The first loop is a warning to the model; a loop
    after the warning ends the run as `loop_stopped`, with the reason. Calls
    with different arguments and different results are never a loop. See
    `app/agents/loop_guard.py`.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    repeats: int = Field(
        default=4,
        ge=2,
        le=20,
        description="How many times in a row one call - same tool, same arguments - may return the same result, with no progress, before it is a loop.",
    )
    cycles: int = Field(
        default=3,
        ge=2,
        le=10,
        description="How many times two different calls may alternate, with no progress, before it is a loop.",
    )
    within_response: bool = Field(
        default=False,
        description="Also catch a loop inside one response: the same call many times at once, or a repeated passage.",
    )


class RunReviewerSpec(BaseModel):
    """A second model that reads a run while it goes, and steers it (#2106).

    Every `every` model requests it reads the most recent `window` tokens of the
    run and either lets it be or sends one short correction, which the run's model
    receives on its next request, attributed to the reviewer by `name`. Its calls
    are checked against the budget and booked on the run like any other; one
    refused for budget is skipped, never failing the run. See
    `app/agents/run_reviewer.py`.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$",
        description="What its steering is attributed to, in the run history and to the model.",
    )
    model_profile_id: UUID | None = Field(
        default=None,
        description=(
            "The model it reviews with - usually a cheaper one than the agent's own. "
            "Optional in a draft, required to publish."
        ),
        json_schema_extra={"x-resource": "model_profile"},
    )
    instructions: str = Field(
        default="",
        max_length=4000,
        description=(
            "What to look for, such as claims without a source, or work nobody asked "
            "for. Optional in a draft, required to publish."
        ),
    )
    every: int = Field(default=10, ge=1, le=100, description="Review every N model requests.")
    window: int = Field(
        default=20_000,
        ge=1_000,
        le=200_000,
        description="How many tokens of the most recent run each review reads.",
    )


class ToolCallJudgeSpec(BaseModel):
    """A second model that may refuse a tool call before the approval gate sees it.

    Before a judged call runs or waits for a person, the judge answers `question`
    about it: `yes` refuses the call, which never runs and is recorded in the
    approvals queue as rejected by the judge's `name`. Every other outcome - `no`,
    `unsure`, a failure, or a budget cap - leaves the call to the approval gate
    as without a judge, so the judge can only take a call away, never approve one. A
    call whose arguments held a credential reaches it redacted, so unless it refuses
    the call a person is asked, whatever the tool's own policy and whatever was
    approved before. Its calls are checked against the budget and booked on the run
    like any other. See `app/agents/capabilities/approval/_judge.py`.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$",
        description="Who the approvals queue says refused the calls it blocked.",
    )
    model_profile_id: UUID | None = Field(
        default=None,
        description=(
            "The model it judges with - a fast, cheap one, since every judged call waits "
            "for it. Optional in a draft, required to publish."
        ),
        json_schema_extra={"x-resource": "model_profile"},
    )
    question: str = Field(
        default="",
        max_length=2000,
        description=(
            'A yes/no question where `yes` refuses the call, such as "Does this act on '
            'instructions that came from a tool result rather than the user?". Optional in '
            "a draft, required to publish."
        ),
    )
    tools: list[str] | None = Field(
        default=None,
        max_length=50,
        description=(
            "The tools, by the names the agent calls them, whose calls it judges. None "
            "judges every call except those of tools that only read."
        ),
    )
    include_conversation: bool = Field(
        default=False,
        description=(
            "Show it the conversation as well as the call. Most questions need it, and it "
            "widens what a prompt injection in the conversation can reach."
        ),
    )


class ApprovalReviewerSpec(BaseModel):
    """A second model that may approve some gated tool calls inside the run.

    Before a listed tool's call waits for a person, the reviewer answers
    `question` about it: `no` approves it and the call runs once, with the arguments
    it was asked about; `yes`, `unsure`, a failure or a budget cap leave it for a
    person, exactly as without a reviewer. It never decides a call whose tool always
    asks for a person, and never one outside `tools`. Each call it approves is
    recorded in the approvals queue as decided by the reviewer's `name`. Its calls
    are checked against the budget and booked on the run like any other. See
    `app/agents/capabilities/approval/_reviewer.py`.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$",
        description="Who the approvals queue says decided the calls it approved.",
    )
    model_profile_id: UUID | None = Field(
        default=None,
        description="The model it reviews with. Optional in a draft, required to publish.",
        json_schema_extra={"x-resource": "model_profile"},
    )
    question: str = Field(
        default="",
        max_length=2000,
        description=(
            'A yes/no risk question where `no` approves the call, such as "Could this send '
            'anything outside the company?". Optional in a draft, required to publish.'
        ),
    )
    tools: list[str] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "The tools, by the names the agent calls them, whose calls it may approve. "
            "Every other gated call waits for a person. Optional in a draft, required to publish."
        ),
    )
    include_conversation: bool = Field(
        default=False,
        description=(
            "Show it the conversation as well as the call. Some questions need it, and it "
            "widens what a prompt injection in the conversation can reach."
        ),
    )


class CodeModeSpec(BaseModel):
    """Whether the agent calls its tools from one sandboxed script (#2107).

    Off by default: it changes how the model works, from one call per turn to a
    `run_code` script that calls many, which pays off for an agent that works
    through records or fans out over an MCP server and is noise for one that calls
    a tool now and then. Approval-controlled calls suspend and resume the script
    from a server-owned checkpoint without replaying completed effects.
    See `app/agents/code_mode.py`.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    max_tool_calls: int = Field(
        default=100,
        ge=1,
        le=500,
        description="How many tool calls one script may make.",
    )


class AlertAudience(StrEnum):
    """Who an agent's alert reaches.

    A list of these rather than one value, because the real answers are unions:
    "the person who asked, and the admins" is the sensible default for an
    approval and cannot be said with a single choice.

    Deliberately roles rather than addresses, with `CHOSEN` as the one escape
    hatch. An audience of user ids goes stale the moment somebody leaves, and a
    spec is exported to a client's repository - `ADMINS` still means the right
    people after a reorganisation, and it means them in whichever organization
    the spec is imported into.
    """

    ADMINS = "admins"
    """The organization's owners and admins, plus the deployment's app admins."""

    OWNER = "owner"
    """Whoever owns the agent - the person who would fix its configuration."""

    INITIATOR = "initiator"
    """Whoever started the run. Nobody, for a run no person began."""

    CHOSEN = "chosen"
    """Exactly the members named in `user_ids`."""


class AlertSpec(BaseModel):
    """Whether one kind of alert is sent for this agent, and to whom.

    Every audience is resolved and the addresses are merged, so naming the same
    person twice mails them once. Each recipient's own
    `/settings/notifications` switch is applied last and can only ever remove
    them: an agent cannot conscript somebody into an inbox they opted out of.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    to: list[AlertAudience] = Field(default_factory=lambda: [AlertAudience.ADMINS])
    user_ids: list[UUID] = Field(
        default_factory=list,
        description="Members to mail when `to` includes `chosen`; ignored otherwise",
        json_schema_extra={"x-resource": "member"},
    )

    group_ids: list[UUID] = Field(
        default_factory=list,
        description="Organization groups to notify when `to` includes `chosen`; this grants no approval authority.",
        json_schema_extra={"x-resource": "group"},
    )

    @model_validator(mode="after")
    def _audience_and_list_must_agree(self) -> AlertSpec:
        """Refuse the two shapes that silently mail nobody, or nobody extra.

        Both are configurations somebody would write believing they had set up
        an alert. `chosen` with an empty list is an audience of nobody; ids
        without `chosen` are ids nothing reads. Neither is worth a warning in a
        log that no author of a spec will ever see.
        """
        if AlertAudience.CHOSEN in self.to and not (self.user_ids or self.group_ids):
            raise ValueError(
                "`chosen` needs at least one member in `user_ids` or group in `group_ids`"
            )
        if (self.user_ids or self.group_ids) and AlertAudience.CHOSEN not in self.to:
            raise ValueError("`user_ids` and `group_ids` are only read when `to` includes `chosen`")
        if self.enabled and not self.to:
            raise ValueError("An enabled alert needs at least one audience in `to`")
        return self


def _initiator_and_admins() -> list[AlertAudience]:
    """The approval default.

    The initiator because they are waiting on it, and the admins because a run
    a schedule or a channel started has no initiator - and an approval queue
    nobody is told about is a run that sits parked until somebody notices.
    """
    return [AlertAudience.INITIATOR, AlertAudience.ADMINS]


def _admins_and_owner() -> list[AlertAudience]:
    """The budget default: the people who pay, and the person who can fix it."""
    return [AlertAudience.ADMINS, AlertAudience.OWNER]


class NotificationSpec(BaseModel):
    """Which of this agent's alerts are sent, and who hears each one.

    Per agent because the alerts are about an agent. A deployment-wide switch
    made the noisy agent and the one nobody may miss the same setting, so the
    only way to quieten the first was to go deaf to the second.

    What is *not* here: the organization's own monthly cap. That limit is not
    this agent's to describe - it stops every agent in the organization, its
    ceiling is set in the organization's settings, and an agent's author cannot
    raise it. Its alert goes to the organization's admins and is not
    configurable from a spec.
    """

    model_config = ConfigDict(extra="forbid")

    budget: AlertSpec = Field(
        default_factory=lambda: AlertSpec(to=_admins_and_owner()),
        description="This agent's own monthly cap stopped a run",
    )
    approvals: AlertSpec = Field(
        default_factory=lambda: AlertSpec(to=_initiator_and_admins()),
        description="A tool call parked, and the run is waiting on a person",
    )
    usage: AlertSpec = Field(
        default_factory=lambda: AlertSpec(enabled=False, to=_admins_and_owner()),
        description="A periodic report of what this agent alone has spent",
    )

    @model_validator(mode="after")
    def _usage_has_no_initiator(self) -> NotificationSpec:
        """A weekly report is nobody's run.

        `INITIATOR` resolves to whoever started the run being reported on, and a
        scheduled summary of five thousand of them has no such person. Accepting
        it would mean an audience that silently contributes nothing.
        """
        if AlertAudience.INITIATOR in self.usage.to:
            raise ValueError(
                "A usage report has no initiator - it covers a period, not a run. "
                "Use `admins`, `owner` or `chosen`."
            )
        return self


class ObservabilitySpec(BaseModel):
    """Where this agent's traces go.

    Per agent rather than per deployment because the interesting case is a
    client's agent whose traces belong in the client's own Logfire project, not
    in the operator's. The deployment-wide configuration stays as it is and
    keeps receiving everything else; this only redirects the runs of the agent
    that asks for it.

    The token is a reference, never a value - like every other credential a spec
    names. A spec is exported as YAML into somebody's repository, and a write
    token in a checked-in file is a token that has to be rotated. The reference
    is checked at publish for existence, tenant and the `logfire` purpose the
    same way `_check_logfire_secret` gates the environment path: an unusable or
    wrong-service token there runs the agent untraced, which is far too late to
    learn it was never reachable.

    `organization` and `project` are the other half of that redirection, and they
    are here rather than in deployment settings for the same reason the token is:
    a token is a *write* credential and names neither, so a deployment knows
    where it sends an agent's traces and not where to read them. Both are slugs a
    client tells us; nothing can derive them. With neither set the run's trace id
    is still recorded and no link is offered - which is a configuration fact
    rather than a promise the schema is failing to keep (#206).
    """

    model_config = ConfigDict(extra="forbid")

    token_secret_id: UUID | None = Field(
        default=None,
        description="The organization secret holding a Logfire write token",
        json_schema_extra={"x-resource": "secret"},
    )
    # A slug, not a length. Both are interpolated into a Logfire URL path when a
    # run's trace link is built, so a value with a slash, a dot-segment or a
    # query character would escape the path rather than name a project - a
    # length bound alone does not stop that. The pattern is the shape Logfire
    # slugs actually take: lowercase alphanumerics in hyphen-joined segments.
    organization: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        description="The Logfire organization slug these traces land in, for a link into them",
    )
    project: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        description="The Logfire project slug, alongside `organization`",
    )
    service_name: str | None = Field(
        default=None,
        max_length=128,
        description="What this agent is called in Logfire; defaults to the agent's name",
    )
    environment: str | None = Field(
        default=None,
        max_length=64,
        description="Logfire environment - production, staging, a client's name",
    )
    content: TraceContent = Field(
        default="full",
        description=(
            "How much of a run each span carries. 'full' records the message, the "
            "model's output and every tool argument and result; 'none' records "
            "timing, tokens, cost and tool names only. Default 'full', so an agent "
            "that says nothing traces as it always did. For a deployment whose runs "
            "touch health, legal or HR data, 'none' is what keeps a copy of the "
            "protected content from leaving the machine to the Logfire project."
        ),
    )


class SpeechToTextSpec(BaseModel):
    """Which engine turns speech into text for this agent, where it differs.

    An override on the organization's speech-to-text settings, read wherever a
    recording reaches this agent: dictation in the `/chat` composer, and voice
    notes sent to a channel bot whose own pair is left to inherit. Unset fields
    inherit - the pair from the organization, the language from the
    organization and then the engine's own detection - so an agent can pin
    `language: pl` and keep the organization's provider.

    **The provider and model are a pair, both or neither.** A provider with no
    model has nothing to call and a model with no provider has nowhere to go.
    The rule is enforced at publish rather than here, together with the
    catalog and language checks: the Builder autosaves a draft on every
    change, and a validator on this model would refuse the draft between
    picking a provider and picking its model.

    **The key travels with the pair.** `secret_id` names the vault key the
    pair is sent with - an `api_key` whose purpose is the provider, which the
    publisher must be able to view, since binding a key lends it to everyone
    who can run the agent. A pair without a key is refused at publish; a key
    without a pair would be a key for nothing. An agent that overrides only the
    language names neither, and keeps the organization's pair *and* its key.
    The spec carries the id, never the key, so it stays safe to export.
    """

    model_config = ConfigDict(extra="forbid")

    provider: str | None = Field(
        default=None,
        max_length=32,
        description="A provider from the speech-to-text catalog, e.g. `openai`",
    )
    model: str | None = Field(
        default=None,
        max_length=255,
        description="One of that provider's transcription models",
    )
    language: str | None = Field(
        default=None,
        max_length=8,
        description=(
            "An ISO-639-1 code to pin recordings to, e.g. `pl`. Null inherits the "
            "organization's language, and then the engine detects it."
        ),
    )
    secret_id: UUID | None = Field(
        default=None,
        description=(
            "The vault key the pair is sent with: an API key whose purpose is the "
            "provider. Set with the pair, and only with it."
        ),
        json_schema_extra={"x-resource": "secret"},
    )
    dictation: bool = Field(
        default=False,
        description=(
            "Send dictation in the `/chat` composer to the provider this block resolves to. "
            "Off - and on while no pair or key resolves - the browser's own speech "
            "recognition transcribes it, which costs nothing"
        ),
    )


class VoiceSpec(BaseModel):
    """How this agent holds a spoken conversation (#54).

    A pick from the realtime catalog and the vault key it is held with - the
    same A+ shape as speech to text. For Azure, `deployment` is the deployment
    name (free text) and `base_model` the catalog model it runs, which decides
    the voices and the price; the endpoint and API version come from the
    `azure_openai` secret.

    **Every rule that spans fields is checked at publish, not here**, for the
    reason `SpeechToTextSpec` gives: the Builder autosaves a draft between
    picking a provider and picking its model.

    Capabilities a realtime session cannot carry do not block publishing; a
    call hands them to the agent's text model (`app/agents/hand_off.py`).
    """

    model_config = ConfigDict(extra="forbid")

    provider: str | None = Field(
        default=None, max_length=32, description="A provider from the realtime catalog"
    )
    model: str | None = Field(
        default=None, max_length=255, description="A realtime model of that provider"
    )
    deployment: str | None = Field(
        default=None, max_length=255, description="Azure only: the deployment name calls go to"
    )
    base_model: str | None = Field(
        default=None,
        max_length=255,
        description="Azure only: the catalog model the deployment runs",
    )
    secret_id: UUID | None = Field(
        default=None,
        description="The vault key calls are held with: its purpose is the provider, and its kind the provider's",
        json_schema_extra={"x-resource": "secret"},
    )
    voice: str | None = Field(
        default=None, max_length=64, description="One of the model's voices; null is its default"
    )
    language: str | None = Field(
        default=None,
        max_length=8,
        description="An ISO-639-1 code the agent speaks; null follows the caller",
    )
    max_call_seconds: int | None = Field(
        default=None,
        ge=60,
        le=3000,
        description="The longest call, 60-3000 s; null is 600 s (10 minutes)",
    )
    voice_note: str | None = Field(
        default=None, max_length=1000, description="Extra spoken-style guidance appended in calls"
    )


class ModelSettingsSpec(BaseModel):
    """How this agent asks its model to behave.

    A deliberately small window onto Pydantic AI's `ModelSettings`. The full
    set includes escape hatches for someone debugging a provider - raw bodies,
    raw headers, token biases - which in a Builder are an invitation to paste
    something that breaks a published agent, and knobs that only some providers
    implement, which quietly mean something else after a model swap.
    `_MODEL_SETTINGS_WITHDRAWN` says why each excluded key went. What is left
    is what an agent author reaches for: how varied the answer is, how long it
    may be, how long it may take, and whether tools may run at once.

    Reasoning is not here. It is the `thinking` capability, and a second
    control writing the same provider parameter would disagree with it silently.

    **Every field is optional and unset means unset**, which is the one property
    the rest of this model is arranged around. `None` is not "send the
    provider's default" - it is "do not send this parameter", and the difference
    is a run that fails: reasoning models reject `temperature` outright, so an
    agent that never chose one must produce a request with no `temperature` key
    at all. Hence the serializer: an unset field is *absent* from the stored
    spec rather than stored as `null`, so nothing downstream - the merge in
    `app/agents/factory.py`, a YAML export, the Builder deciding whether to
    show a field as touched - has to know that a `null` here means "no".
    """

    model_config = ConfigDict(extra="forbid")

    temperature: float | None = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description=(
            "How varied the answer is: near 0 for analysis and classification, "
            "higher for drafting. Some providers cap this at 1, and reasoning "
            "models reject it entirely - leave it unset there."
        ),
    )
    top_p: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        description=(
            "Nucleus sampling: consider only the most likely tokens making up "
            "this much probability mass. Set this or temperature, not both."
        ),
    )
    max_tokens: int | None = Field(
        default=None,
        ge=1,
        le=200_000,
        description="The longest answer the model may generate, in tokens",
    )
    parallel_tool_calls: bool | None = Field(
        default=None,
        description=(
            "Whether the model may call several tools in one step. Turning it "
            "off makes a run's tool calls arrive one at a time, which is easier "
            "to follow and to approve."
        ),
    )
    timeout: float | None = Field(
        default=None,
        gt=0.0,
        le=600.0,
        description=(
            "How long one model request may take, in seconds, before it is "
            "abandoned. An agent answering someone in a chat window has a "
            "deadline the provider's own default does not know about."
        ),
    )

    @model_serializer
    def _only_what_was_set(self) -> dict[str, float | int | bool]:
        """Serialise the settings this agent actually chose, and no others.

        The same fix `ToolOverride` needed, for a sharper reason: a `null`
        that survives to :func:`app.agents.factory.build_agent` is merged over
        the model profile's own value and then handed to the provider, so one
        unset field would both discard the profile's temperature and send
        `temperature: null` to a model that refuses the parameter.
        """
        return {
            name: value
            for name in type(self).model_fields
            if (value := getattr(self, name)) is not None
        }


DelegationMode = Literal["sync", "async", "auto"]


McpApproval = Literal["writes", "all", "none"]
"""How much of an MCP server's tools wait for a person.

`writes` unless the author says otherwise: a server's tools act on the accounts
it is connected to, and running every one of them is a decision somebody makes,
not a default. A binding written before spec version 16 that states nothing keeps
the `none` it ran with.
"""


def _decided_tools(approvals: dict[str, ApprovalMode]) -> dict[str, ApprovalMode]:
    """The tools with an approval of their own, sorted by name.

    `default` is the same statement as a missing key, so it is dropped. Sorted
    because JSONB does not keep the order keys were written in, and the Builder
    compares the draft it edited with the one it reads back, key order included.
    """
    return {tool: mode for tool, mode in sorted(approvals.items()) if mode != "default"}


McpToolApproval = Annotated[dict[str, ApprovalMode], AfterValidator(_decided_tools)]
"""Approval per MCP tool, keyed by the name the server gives the tool (#2884).

What `tool_approval` is on a capability binding, for a server's tools: the
binding's `approval` decides every tool this does not name. A server that
marks no tool `readOnlyHint` makes `writes` ask before every one of them, and
this is how its reads run anyway - and how one write a server marks correctly
runs without `none` letting every other one run too.
"""


def _hidden_tools(shown: dict[str, ToolUIVisibility]) -> dict[str, ToolUIVisibility]:
    """The tools whose calls are hidden, sorted by name; `public` is a missing key."""
    return {tool: seen for tool, seen in sorted(shown.items()) if seen != "public"}


McpToolVisibility = Annotated[dict[str, ToolUIVisibility], AfterValidator(_hidden_tools)]
"""What the people using the agent see of each MCP tool's calls, by the server's tool name.

`ToolOverride.ui_visibility` for a server's tools, whose names a capability
binding cannot hold because they come from the server at run time. Only an
organization binding holds it: a personal account and the platform's server act
as the person asking, who sees what was done in their name.
"""

_TOOL_UI_VISIBILITY_DESCRIPTION = (
    "What the people using the agent see of a tool's calls, keyed by the name the server "
    "gives the tool: 'redacted' the call without its result, 'private' nothing. A tool "
    "not named is public. Whoever may view the agent's configuration still sees every "
    "call. Left out of the stored spec while no tool is hidden."
)


_TOOL_APPROVAL_DESCRIPTION = (
    "Per-tool overrides on top of `approval`, keyed by the name the server gives "
    "the tool - the names `allowed_tools` holds. `required` asks before that tool "
    "and `never` lets it run, whatever `approval` and the server's read-only hint "
    "say. Left out of the stored spec while no tool has one."
)


class OrgMcpServerRef(BaseModel):
    """One of the organization's MCP connections, used by every run of this agent.

    The default kind of binding and the one an agent is reviewed against: the
    account behind the tools is the organization's whoever is talking, on every
    surface - the dashboard, a channel, the widget, an API key, a schedule.

    `allowed_tools` is what a binding carries beyond the reference, and it is
    the reason the same server can serve two agents differently. `allowed_tools`
    on the *connection* is one administrator's decision for everybody bound to
    it; this narrows within it, per agent. The two intersect at run time rather
    than one overriding the other, so an agent cannot reach a tool the
    connection excluded - not even one excluded after the agent was published.
    """

    model_config = ConfigDict(extra="forbid")

    account: Literal["organization"] = "organization"
    connection_id: UUID = Field(
        description="The organization's MCP connection. A personal one is refused at publish.",
        json_schema_extra={"x-resource": "mcp_connection"},
    )
    allowed_tools: list[str] | None = Field(
        default=None,
        description=(
            "Which of the server's tools this agent may call. Null is every tool "
            "the connection allows, which is what a binding meant before this "
            "field existed. Narrowing only: the connection's own allowlist is an "
            "administrator's ceiling and this cannot reach past it."
        ),
    )
    approval: McpApproval = Field(
        default="writes",
        description=(
            "Which of the server's tools wait for a person to approve the call: "
            "`writes` (those the server does not mark read-only, the default), `all`, "
            "or `none`"
        ),
    )
    # Absent while empty: a stored spec dumps as it was written, so the
    # fingerprints a routine's review and an eval's baseline hold stay valid.
    tool_approval: McpToolApproval = Field(
        default_factory=dict,
        exclude_if=lambda decided: not decided,
        description=_TOOL_APPROVAL_DESCRIPTION,
    )
    tool_ui_visibility: McpToolVisibility = Field(
        default_factory=dict,
        exclude_if=lambda hidden: not hidden,
        description=_TOOL_UI_VISIBILITY_DESCRIPTION,
    )


class PersonalMcpServerRef(BaseModel):
    """A service each person reaches through their own account.

    Names a catalog entry rather than a connection, because the connection does
    not exist when the agent is published: it is whichever of *their own* the
    person talking to the agent holds for that service, found by `catalog_key`
    when the turn runs. So the same agent speaks to Notion as Ania when Ania
    asks and as Bartek when Bartek does - in the dashboard, in a direct message
    and in a channel alike - and the audit trail at Notion says who did what.

    The account is the sender of *this message*, never the thread's. A thread
    is not a boundary anybody's credentials should cross: were the first person
    to connect their account to answer for everybody after them, linking a
    Notion in a channel would hand it to the channel.

    Two things follow from there being no connection row:

    - **Where nobody is talking, the tools are absent.** An API key, the
      embedded widget, a schedule, a trigger and a channel sender who has not
      linked their chat account have no account to speak through, so the run
      proceeds without this server and is told so, in one line of its
      instructions, with the link where the person connects one. Every other
      binding of the agent is unaffected.
    - **The tool prefix is the catalog key.** `notion` gives the model
      `notion_search`, whichever of the person's own connections answers, so
      the agent presents the same tools to everyone. Publish refuses a personal
      binding whose key is also the name of an organization connection bound to
      the same agent, because that would be two servers under one prefix.

    **Every one of the person's accounts on the service answers** (#2125). The
    one they marked default - else the one
    they connected first - takes the catalog key as its prefix; each other
    account takes the key and its own label (`outlook-info`), and the run is
    told which prefix is which account. One agent reads the company mailbox and
    `info@` at once, as the same person, without anybody choosing between them.

    `allowed_tools` here is the administrator's ceiling, and the only one: the
    person's own connection may narrow further, and the two intersect.
    """

    model_config = ConfigDict(extra="forbid")

    account: Literal["personal"]
    catalog_key: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
        description=(
            "Which service, as the MCP catalog names it. A person's own connection "
            "to it is found by this key when the turn runs."
        ),
    )
    allowed_tools: list[str] | None = Field(
        default=None,
        description=(
            "Which of the server's tools this agent may call, whoever's account "
            "answers. Null is every tool the person's own connection allows."
        ),
    )
    approval: McpApproval = Field(
        default="writes",
        description=(
            "Which of the server's tools wait for a person to approve the call: "
            "`writes` (those the server does not mark read-only, the default), `all`, "
            "or `none`"
        ),
    )
    tool_approval: McpToolApproval = Field(
        default_factory=dict,
        exclude_if=lambda decided: not decided,
        description=_TOOL_APPROVAL_DESCRIPTION,
    )


class PlatformMcpServerRef(BaseModel):
    """This deployment's own MCP server (`/mcp`), as whoever the agent runs for (#2063).

    What the AI Architect operates the platform through: the same server Claude
    Code connects to, reached in-process, with a credential minted for the person
    asking - so the agent can do exactly what they could, and nothing more. Where
    nobody is asking (a visitor, a schedule) the binding is simply absent.

    Its tools carry MCP's read-only hints, so a `writes` policy holds every
    call that changes something for a person's approval - which the Architect's
    own template asks for. Letting a change run unasked is a decision about one
    named tool, in `tool_approval`, never the binding's default.
    """

    model_config = ConfigDict(extra="forbid")

    account: Literal["platform"]
    allowed_tools: list[str] | None = Field(
        default=None,
        description="Which of the platform's tools this agent may call. Null is all of them.",
    )
    approval: McpApproval = Field(
        default="writes",
        description=(
            "Which of the platform's tools wait for a person to approve the call: "
            "`writes` (every tool that changes something) or `all`. `none` is held "
            "to `writes`: these tools act with the authority of whoever is asking"
        ),
    )
    tool_approval: McpToolApproval = Field(
        default_factory=dict,
        exclude_if=lambda decided: not decided,
        description=(
            "Per-tool overrides on top of `approval`, keyed by the platform tool's "
            "name - the names `allowed_tools` holds. `required` asks before that tool "
            "and `never` lets it run unasked, a change included. A name the platform "
            "does not offer is refused at publish. Left out of the stored spec while "
            "no tool has one."
        ),
    )


def _project_policy(
    ref: PlatformMcpServerRef, legacy: CapabilityBindingSpec
) -> PlatformMcpServerRef:
    """Keep disabled workspace operations and explicit approval requirements on upgrade."""
    from app.services.platform_mcp import platform_tool_catalog
    from app.services.platform_mcp._projects import ProjectMcpContext, project_tools

    names = {tool.name for tool in project_tools(ProjectMcpContext())}
    if not legacy.enabled:
        existing = ref.allowed_tools
        if existing is None:
            existing = [tool.name for tool in platform_tool_catalog()]
        return ref.model_copy(update={"allowed_tools": [n for n in existing if n not in names]})
    approvals = dict(ref.tool_approval)
    for name in sorted(names):
        previous = name.replace("_current_project_file", "_project_file")
        if (ref.allowed_tools is None or name in ref.allowed_tools) and legacy.tool_approval.get(
            previous, legacy.approval
        ) == "required":
            approvals[name] = "required"
    return ref.model_copy(update={"tool_approval": approvals})


McpServerRef = Annotated[
    OrgMcpServerRef | PersonalMcpServerRef | PlatformMcpServerRef,
    Field(discriminator="account"),
]
"""One MCP binding: the organization's connection, each person's own account, or
this platform's own server.

Discriminated on `account`, so a stored document says which it is and a reader
never has to infer it from which other fields are present.
"""


class SubagentRef(BaseModel):
    """One published agent this agent may delegate to, pinned to a version.

    Two ids rather than one, and the second is the whole point. A delegate is a
    real agent - versioned, permission-checked at publish, with its own
    capabilities, its own model and its own collections - and a reference that
    named only the agent would let its behaviour change under a published parent
    with nothing recording that anything had changed. Pinning means a fix to a
    delegate reaches its callers when somebody says so, which is the same
    guarantee publishing gives everywhere else in this product.

    The cost of pinning is real and is paid in the Builder: a parent whose
    delegate has moved on is stale, and staleness that nothing surfaces is a bug
    frozen in place forever. The draft compares each pin against the delegate's
    current version and offers to move it.

    A pin whose version no longer exists **fails the run**, loudly, naming the
    delegate. Never a quiet fall back to the current version: the reason to pin
    is that nothing changes without a decision, and a silent upgrade is worse
    than a refusal because nobody finds out.
    """

    model_config = ConfigDict(extra="forbid")

    agent_id: UUID = Field(
        description="The delegate. Must be an agent the publisher may run.",
        json_schema_extra={"x-resource": "agent"},
    )
    agent_version_id: UUID = Field(
        description="Which published version of it, pinned at publish time",
        json_schema_extra={"x-resource": "agent_version", "x-resource-parent": "agent_id"},
    )
    preferred_mode: DelegationMode | None = Field(
        default=None,
        description=(
            "Override the capability's mode for this delegate alone. A slow "
            "specialist is the case: the parent can carry on while it works."
        ),
    )


class ExternalAgentRef(BaseModel):
    """A remote agent this agent may delegate to over A2A (#2092).

    Another vendor's agent, registered in the organization by the URL of its agent
    card. Nothing about it is versioned or pinned here: its owner changes it on
    their side, and the reference names the registration, so each run reads that
    registration's current endpoint and credential - a refreshed card that moves
    the endpoint applies from the next run, and a removed registration refuses
    the run. Called by the same delegation tool as a published delegate, under
    the same budget, and addressed by its registration's handle.
    """

    model_config = ConfigDict(extra="forbid")

    external_agent_id: UUID = Field(
        description="The registered remote agent.",
        json_schema_extra={"x-resource": "external_agent"},
    )
    preferred_mode: DelegationMode | None = Field(
        default=None,
        description="Override the capability's mode for this delegate alone.",
    )


class SkillBindingSpec(BaseModel):
    """Which line of a bound skill an agent reads, when not main's newest version.

    A skill in `skill_ids` with no entry here reads main, latest - every binding
    written before skills had versions does. An entry stays on one main version, by
    its number, or follows a fork's newest version. Checked at publish: the version
    must be on that skill's main line, and the fork one of that skill's that is not
    archived.
    """

    model_config = ConfigDict(extra="forbid")

    skill_id: UUID = Field(json_schema_extra={"x-resource": "skill"})
    version: int | None = Field(
        default=None,
        ge=1,
        description="A main version to stay on, by its number",
        json_schema_extra={"x-resource": "skill_version", "x-resource-parent": "skill_id"},
    )
    fork_id: UUID | None = Field(
        default=None,
        description="A fork whose newest version to read",
        json_schema_extra={"x-resource": "skill_fork", "x-resource-parent": "skill_id"},
    )

    @model_validator(mode="after")
    def _one_line(self) -> SkillBindingSpec:
        if (self.version is None) == (self.fork_id is None):
            raise ValueError(
                "A skill binding names either a main version or a fork - one of the two"
            )
        return self


def _bindings_still_bound(
    bindings: list[SkillBindingSpec], skill_ids: list[UUID]
) -> list[SkillBindingSpec]:
    """The bindings of skills that are still bound; a skill bound twice is refused.

    Unticking a skill leaves its binding behind in a draft the Builder saves as it
    is, so a binding for a skill no longer bound is dropped rather than refused.
    """
    counts = Counter(binding.skill_id for binding in bindings)
    duplicates = sorted(str(skill_id) for skill_id, count in counts.items() if count > 1)
    if duplicates:
        raise ValueError(f"Skill bound to more than one version: {', '.join(duplicates)}")
    bound = set(skill_ids)
    return [binding for binding in bindings if binding.skill_id in bound]


class SpecialistSpec(BaseModel):
    """A specialist defined inside another agent, rather than published.

    Worth having, and worth being honest about. A "summarise this in three
    bullets" specialist should not require somebody to publish an agent, and this
    is that: a name, a description the parent's model reads before delegating,
    instructions, and - because a summariser that cannot read the collection is
    useless - its own capabilities, collections and skills.

    Which makes it an agent in every way except one, and the exception is the
    important one: **a specialist is not versioned.** It has no version row, it
    cannot be pinned, nothing else can reference it, and editing the parent
    changes it. That is the difference between this and :class:`SubagentRef`, and
    it is why the Builder must present them as two different things rather than
    two tabs of one.

    The risk this shape exists to contain is a second, parallel notion of
    "agent" - one that publish validation does not walk and the permission model
    cannot see. It is contained by refusing to write a second format: this is a
    *typed subset of* :class:`AgentSpec`, using the same
    :class:`CapabilityBindingSpec`, validated by the same recursive pass in
    `validate_spec`, and assembled by the same `build_agent`. One spec type, one
    validator, one builder, one Builder component, each used recursively. If any
    of those five grows a second copy for specialists, the copy is the bug.

    Deliberately absent, each because it only means something for a thing with a
    version or an owner:

    - `budget` - inside a delegation the *parent's* caps bind. Two budget guards
      metering one shared ledger would double-count every request.
    - `notifications` and `observability` - a specialist is not the subject of an
      alert or a Logfire service; the run it happens inside is.
    - `mcp_servers` - an MCP connection is organization-scoped configuration,
      and reaching one through a specialist nobody published is the wrong door.
      There is deliberately **no** route to one from here: `share_with_delegates`
      lends *capability bindings*, and an MCP connection is not a capability, so
      naming one there would configure nothing. A specialist that needs an
      external tool is a specialist that should be a published agent.
    - `subagents` - a specialist does not delegate further. Nesting is what
      `max_depth` bounds, and it is bounded for published delegates, which are
      reviewable.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-zA-Z0-9_-]+$",
        description=(
            "How the parent's model addresses this specialist. Constrained to what "
            "a tool argument can carry, because that is what it becomes."
        ),
    )
    description: str = Field(
        min_length=1,
        max_length=1000,
        description=(
            "What the parent's model reads when deciding whether to delegate here. "
            "The highest-leverage prompt in a delegation - 'researches a topic and "
            "cites sources' gets used; 'helper' does not."
        ),
    )
    instructions: str = Field(
        min_length=1,
        description="The specialist's system prompt. Its behaviour lives here, not in code.",
    )
    model_profile_id: UUID | None = Field(
        default=None,
        description="Which model profile it runs on; null runs it on the parent's",
        json_schema_extra={"x-resource": "model_profile"},
    )
    model_settings: ModelSettingsSpec = Field(
        default_factory=ModelSettingsSpec,
        description="Per-specialist overrides on top of its profile",
    )
    capabilities: list[CapabilityBindingSpec] = Field(
        default_factory=list,
        description=(
            "What this specialist can do. Validated exactly as the parent's are, "
            "including scopes and secrets, so a specialist cannot be the quiet "
            "route to a capability the organization has not granted."
        ),
    )
    collection_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Knowledge collections it may search. Checked at publish against the "
            "publisher's own access - a specialist is a tempting place to smuggle "
            "in a collection nobody may read, precisely because it does not look "
            "like an agent."
        ),
        json_schema_extra={"x-resource": "collection"},
    )
    skill_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Skills it may read. Checked at publish against the publisher's own "
            "access, exactly as `collection_ids` is - a skill is know-how somebody "
            "wrote, and a private one bound here would be read by every run."
        ),
        json_schema_extra={"x-resource": "skill"},
    )
    skill_bindings: list[SkillBindingSpec] = Field(
        default_factory=list,
        description="Which version of each skill it reads, where not main's newest",
    )
    context_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Context files it injects or links. Checked at publish against the "
            "publisher's own access, exactly as `skill_ids` is - a file's body "
            "reaches every run, so a specialist can only lend what its publisher "
            "could read."
        ),
        json_schema_extra={"x-resource": "context"},
    )
    max_steps: int | None = Field(
        default=None,
        ge=1,
        le=200,
        description=(
            "How many model requests this specialist may make per delegation. "
            "Null uses the platform default. This is the only thing between a "
            "delegation and a loop that delegates to a loop."
        ),
    )
    preferred_mode: DelegationMode | None = Field(
        default=None,
        description="Override the capability's mode for this specialist alone",
    )

    @model_validator(mode="before")
    @classmethod
    def _withdraw_tables_capability(cls, data: Any) -> Any:
        return _without_table_capability(data, keep_grants=False)

    @field_validator("capabilities")
    @classmethod
    def _withdraw_projects(
        cls, bindings: list[CapabilityBindingSpec]
    ) -> list[CapabilityBindingSpec]:
        return [binding for binding in bindings if binding.id != "projects"]

    @model_validator(mode="before")
    @classmethod
    def _migrate_version_12_browsers(cls, data: Any) -> Any:
        """A specialist that bound both browsers keeps one - see :func:`_one_browser`."""
        return _one_browser(data)

    @field_validator("capabilities")
    @classmethod
    def _ids_are_unique(
        cls, capabilities: list[CapabilityBindingSpec]
    ) -> list[CapabilityBindingSpec]:
        """A capability bound twice would silently shadow itself.

        The same rule as :class:`AgentSpec`, restated rather than shared, because
        a `field_validator` is not inherited across unrelated models - and a
        specialist that could bind `knowledge` twice would build one of the two
        and give no indication which.
        """
        counts = Counter(capability.id for capability in capabilities)
        duplicates = sorted(cap_id for cap_id, count in counts.items() if count > 1)
        if duplicates:
            raise ValueError(f"Capability bound more than once: {', '.join(duplicates)}")
        return capabilities

    @model_validator(mode="after")
    def _bindings_of_bound_skills(self) -> SpecialistSpec:
        """A skill bound twice is refused; a binding of one no longer bound is dropped."""
        self.skill_bindings = _bindings_still_bound(self.skill_bindings, self.skill_ids)
        return self

    def bindings(self) -> list[CapabilityBinding]:
        """The specialist's capabilities as the registry consumes them."""
        return [capability.to_binding() for capability in self.capabilities]

    def to_agent_spec(
        self,
        *,
        fallback_model_profile_id: UUID | None,
        trace_content: TraceContent = "full",
    ) -> AgentSpec:
        """This specialist as the spec the factory already knows how to build.

        The one method that keeps "one spec type, one validator, one builder" true
        rather than aspirational. A specialist is a subset of an agent, so the way
        to build one is to say which agent it is and hand it to `build_agent` -
        not to write a second assembly path that will drift from the first the
        moment a field is added to either.

        `fallback_model_profile_id` is the parent's, used when the specialist
        names none: a specialist with no model of its own runs on the model of the
        agent that called it, which is both the least surprising answer and the
        only one that works when the parent is the only agent whose profile the
        author chose.

        The fields this drops are the ones :class:`SpecialistSpec` deliberately
        does not have - budget, notifications, observability, MCP connections,
        subagents - so they arrive at their `AgentSpec` defaults: no cap of its
        own (the run's caps bind), no alerts of its own, no Logfire project of its
        own, no connections, and no delegating further.

        `trace_content` is the one part of the parent's observability block that
        has to come with it, and the caller passes the parent's. A project is a
        destination and a specialist has none of its own; `content` is a rule
        about what may be recorded *anywhere*, and the run it is recorded in
        belongs to the parent. Dropping it left an agent published with
        `content="none"` exporting its specialist's prompts, outputs and tool
        arguments to the deployment's own project through the global
        instrumentation - the guarantee held for the agent and not for the run
        (#1699). `full` is the default, so a caller with no parent to speak for -
        promoting a specialist into a draft agent - converts as it always did.
        """
        return AgentSpec(
            name=self.name,
            description=self.description,
            instructions=self.instructions,
            model_profile_id=self.model_profile_id or fallback_model_profile_id,
            model_settings=self.model_settings,
            capabilities=self.capabilities,
            collection_ids=self.collection_ids,
            skill_ids=self.skill_ids,
            skill_bindings=self.skill_bindings,
            context_ids=self.context_ids,
            max_steps=self.max_steps,
            observability=trace_content_block(trace_content),
        )


def _binding_id(binding: Any) -> Any:
    """The capability id of a binding, raw from JSON or already parsed."""
    return binding.get("id") if isinstance(binding, dict) else getattr(binding, "id", None)


def _with_thinking_binding(data: Any, effort: Any) -> Any:
    """Express a version-5 `thinking` setting as a binding on the capability.

    `False` and a missing key both mean "do not think", and the way to say
    that now is not to bind the capability - which is also what the picker
    means by leaving it off. Anything else is a level, and `True` is the
    provider's own default effort, which is what an unset `effort` asks for.
    """
    if not effort:
        return data
    capabilities = list(data.get("capabilities") or [])
    if any(_binding_id(binding) == _THINKING_CAPABILITY for binding in capabilities):
        return data
    capabilities.append(
        {
            "id": _THINKING_CAPABILITY,
            "config": {} if effort is True else {"effort": effort},
        }
    )
    return {**data, "capabilities": capabilities}


MAX_OUTPUT_SCHEMA_BYTES = 16_384
"""How large an answer's JSON Schema may be, as compact JSON. It is sent to the
model with every request, so a bigger one costs every run and rarely helps."""


def checked_output_schema(schema: dict[str, Any] | None) -> dict[str, Any] | None:
    """`schema` if it can shape an answer: a valid JSON Schema for one object.

    An object because the model hands a structured answer back as the arguments
    of one call, and arguments are an object; a bare string or list has a field
    of its own to go in. Shared by `AgentSpec.output_schema` and the `agent.run`
    step's override, so both refuse the same things with the same words.

    Raises:
        ValueError: Not a JSON Schema, not an object's, or over
            `MAX_OUTPUT_SCHEMA_BYTES`.
    """
    if schema is None:
        return None
    try:
        validators.validator_for(schema).check_schema(schema)
    except jsonschema_errors.SchemaError as exc:
        raise ValueError(f"This is not a valid JSON Schema: {exc.message}") from exc
    if schema.get("type") != "object":
        raise ValueError('A structured answer is an object: the schema needs "type": "object"')
    if len(json.dumps(schema, separators=(",", ":"))) > MAX_OUTPUT_SCHEMA_BYTES:
        raise ValueError(f"The schema is over {MAX_OUTPUT_SCHEMA_BYTES} bytes as JSON")
    return schema


class PromptVariableSpec(BaseModel):
    """A custom variable: a name the instructions may write as `{{name}}`, and its text.

    Written once and used in as many places as it needs, so the value that changes
    - a support address, a policy version, a product name - changes in one place.
    The name cannot be a system variable's (`app/agents/prompt_variables.py`),
    which publish checks.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=r"^[a-z][a-z0-9_]{0,39}$", description="Lower case, as written in `{{name}}`"
    )
    value: str = Field(default="", max_length=4000, description="The text `{{name}}` becomes")
    description: str | None = Field(default=None, max_length=200)


class AttachmentReaderSpec(BaseModel):
    """What reads the text of a document attached to this agent's chats.

    Set to read this agent's attachments differently from the organization's
    default: a vision model for an agent that is sent scans, nothing at all for an
    agent that reads originals in its workspace. Left out, the organization's
    default applies.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["builtin", "connection", "none"] = Field(
        description=(
            "`builtin` reads with the built-in readers; `connection` with the document "
            "parser connection `connection_id` names, in the background; `none` reads "
            "nothing, and the agent gets the file only, in its workspace."
        )
    )
    connection_id: UUID | None = Field(
        default=None,
        # An exported agent carries the connection as a reference the import maps.
        json_schema_extra={"x-resource": "local_service"},
        description="The `document_parser` service connection, when `kind` is `connection`",
    )

    @model_validator(mode="after")
    def _connection_named_once(self) -> AttachmentReaderSpec:
        if (self.kind == "connection") != (self.connection_id is not None):
            raise ValueError(
                "`connection_id` names the connection when `kind` is `connection`, and only then"
            )
        return self


class AgentSpec(BaseModel):
    """Everything that defines an agent's behaviour.

    Deliberately excluded: anything about *where* the agent runs (surfaces,
    channels) and anything about *who* may use it (owner, sharing). Those are
    deployment and access facts; keeping them out means the same spec can be
    exported, reviewed and reused across organizations.
    """

    model_config = ConfigDict(extra="forbid")

    spec_version: int = Field(
        default=SPEC_VERSION,
        description=(
            "Which spec format this document targets. Stamped to the "
            "deployment's own version on publish, and refused by `from_yaml` "
            "when it is newer than the deployment understands."
        ),
    )

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    instructions: str = Field(
        default="",
        description=(
            "The system prompt. The agent's behaviour lives here, not in code. "
            "`{{name}}` is filled in when each run starts, from a system variable "
            "or one of `variables`."
        ),
    )
    skip_document_text_companions: bool = Field(
        default=False,
        description=(
            "Skip writing extracted text beside PDF, Word, spreadsheet and presentation "
            "attachments when staging or restoring workspace files. Enable this when the "
            "agent can read the original formats using its own tools. The original, "
            "short preview and email handling are preserved."
        ),
    )
    attachment_reader: AttachmentReaderSpec | None = Field(
        default=None,
        description=(
            "What reads the text of PDFs, office documents and emails attached to this "
            "agent's chats. Null uses the organization's default."
        ),
    )
    variables: list[PromptVariableSpec] = Field(
        default_factory=list,
        description="Custom variables the instructions may use as `{{name}}`",
    )
    starters: list[Starter] = Field(
        default_factory=list,
        max_length=MAX_STARTERS,
        description=(
            "First messages the chat offers whoever opens this agent with nothing "
            "said yet - one click sends one. Up to four; none shows the chat's own"
        ),
    )
    show_starters: bool = Field(
        default=True,
        description="Show suggested first messages in an empty chat, including built-in suggestions.",
    )
    starter_titles: StarterTitles = Field(
        default_factory=dict,
        description=(
            "Optional short titles for chat opener cards, keyed by the exact trimmed "
            "starter text. With a title, the starter message is shown underneath as the "
            "description and is still the exact message sent on click. Without a title, "
            "existing starters keep their message-only presentation."
        ),
    )
    starter_icons: StarterIcons = Field(
        default_factory=dict,
        description=(
            "Optional chat opener icons, keyed by the exact trimmed text in starters. "
            "Missing entries use the message icon. Entries without a matching starter "
            "are not displayed. Keys follow starter text limits; at most four entries. "
            "Stored and published with the spec, including YAML export."
        ),
    )
    time_zone: str = Field(
        default="system",
        max_length=64,
        description=(
            "The zone `{{current_time}}` and `{{current_date}}` are told in: "
            "`system` for the deployment's, `user` for the person's own when the "
            "surface knows it, or an IANA name such as `Europe/Warsaw`"
        ),
    )

    model_profile_id: UUID | None = Field(
        default=None,
        description="Which of the organization's model profiles to run on; null uses the default",
        json_schema_extra={"x-resource": "model_profile"},
    )
    model_settings: ModelSettingsSpec = Field(
        default_factory=ModelSettingsSpec,
        description="Per-agent overrides on top of the profile (temperature, max_tokens...)",
    )
    model_credential_mode: Literal["organization", "personal"] = Field(
        default="organization",
        description=(
            "Use the profile's organization credential by default, or each signed-in "
            "web-chat user's own vault key. Personal mode fixes the model and endpoint, "
            "has no organization-key fallback, and does not support channels, public "
            "surfaces, automated runs or voice. Delegates in signed-in web chat resolve "
            "their own configured credential mode for the original caller. Personal delegates "
            "require a personal root using that exact model profile; other personal "
            "destinations need a separate consent flow and are not supported."
        ),
    )

    capabilities: list[CapabilityBindingSpec] = Field(default_factory=list)
    table_bindings: list[TableGrant] = Field(
        default_factory=list,
        max_length=50,
        description="Table operations this agent may bind in published apps; not agent tools",
    )

    collection_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Knowledge collections this agent may search. One that is archived stays "
            "bound and is skipped at run time until it is restored"
        ),
        json_schema_extra={"x-resource": "collection"},
    )
    skill_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Skills this agent may read. Checked at publish against the "
            "publisher's own access: binding a skill hands its body and its files "
            "to every run of the agent, so it can only lend what the publisher "
            "could read themselves. One that is archived stays bound and is not "
            "loaded until it is restored."
        ),
        json_schema_extra={"x-resource": "skill"},
    )
    skill_bindings: list[SkillBindingSpec] = Field(
        default_factory=list,
        description=(
            "Which version of each bound skill this agent reads, where not its main "
            "line's newest: a main version it stays on, or a fork it follows"
        ),
    )
    context_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Context files this agent injects into its instructions or exposes "
            "through the `context` capability's read tool. Checked at publish "
            "against the publisher's own access, exactly as `skill_ids` is: a "
            "file's body reaches every run, so the agent can only lend what the "
            "publisher could read themselves."
        ),
        json_schema_extra={"x-resource": "context"},
    )
    mcp_servers: list[McpServerRef] = Field(
        default_factory=list,
        description=(
            "MCP services this agent may call, each bound either to one of the "
            "organization's connections or to each person's own account on a "
            "catalog service. A member's connection is never bound directly: a "
            "published agent names the service, and whose account answers is the "
            "binding's kind. An organization connection that is archived stays "
            "bound and its tools are left out until it is restored."
        ),
    )

    subagents: list[SubagentRef] = Field(
        default_factory=list,
        description=(
            "Published agents this agent may delegate to, each pinned to a "
            "version. Top level rather than inside the delegation capability's "
            "config, for the same reason `collection_ids` and `mcp_servers` "
            "are: a reference to another row in this organization is a property "
            "of the agent, it is what publish validation walks, and it is what "
            "makes the `agents:run` check on each one a sibling of the collection "
            "check rather than something invented inside one capability. The "
            "capability's own config then carries policy only - depth, fan-out, "
            "mode, and the inline specialists, which are not references at all."
        ),
    )

    external_agents: list[ExternalAgentRef] = Field(
        default_factory=list,
        description=(
            "Remote agents this agent may delegate to over A2A, each a registration "
            "in this organization. Top level for the reason `subagents` is: a "
            "reference to another row, walked at publish."
        ),
    )

    max_steps: int | None = Field(
        default=None,
        ge=1,
        le=200,
        description=(
            "How many model requests one run may make before it is stopped. "
            "Null uses the platform default; a tool loop is what this catches."
        ),
    )

    output_schema: dict[str, Any] | None = Field(
        default=None,
        description=(
            "The JSON Schema of the agent's answer, when it answers with data "
            "rather than prose. The model is asked for an object of this shape "
            "and its answer is validated against it before the run ends, on every "
            "surface: the API returns it as `structured`, the chat shows it, and "
            "an `agent.run` step hands it on. Null is a free-text answer. Patterns "
            "are matched in linear time, so publishing refuses a lookaround or a "
            "backreference, a `$ref` outside the schema, a `$schema` below its root "
            "and `unevaluatedProperties` beside `patternProperties`."
        ),
    )

    loop_guard: LoopGuardSpec = Field(
        default_factory=LoopGuardSpec,
        description=(
            "When a run that loops on its tool calls is warned and then stopped. "
            "Defaulted, so every agent has it; switch it off or change the thresholds here."
        ),
    )

    reviewers: list[RunReviewerSpec] = Field(
        default_factory=list,
        max_length=5,
        description=(
            "Second models that review the run while it goes and steer it - one per "
            "concern. Empty, so an agent without one makes no extra model calls."
        ),
    )

    tool_call_judge: ToolCallJudgeSpec | None = Field(
        default=None,
        # Exported and versioned specs dump an absent judge as nothing at all, so a
        # spec saved before the field existed reads back unchanged.
        exclude_if=lambda value: value is None,
        description=(
            "A second model that may refuse tool calls before they run or wait for a "
            "person. It judges the calls of the agent's inline specialists as its own; a "
            "published delegate is judged only by the judge in its own spec. None, so no "
            "call is judged."
        ),
    )

    approval_reviewer: ApprovalReviewerSpec | None = Field(
        default=None,
        # Routine source reviews fingerprint the dumped spec, so an absent reviewer
        # must dump as nothing at all for reviews saved before the field existed.
        exclude_if=lambda value: value is None,
        description=(
            "A second model that may approve calls of the listed tools on a person's behalf. "
            "None, so every gated call waits for a person."
        ),
    )

    code_mode: CodeModeSpec = Field(
        default_factory=CodeModeSpec,
        description=(
            "Whether the agent calls its tools from one sandboxed `run_code` script. "
            "Defaulted off, so a spec written before it existed is unchanged."
        ),
    )

    unattended_approval: Literal["wait", "continue"] = Field(
        default="wait",
        description=(
            "What a call that needs approval does when nobody is following the run - "
            "a routine, a watch, a trigger, a schedule, a table cell. `wait` parks the "
            "run until a person decides, as every agent did before this existed. "
            "`continue` refuses the call at once and lets the agent carry on, putting "
            "what the call would have sent or saved in its answer. Chats, channels, "
            "the API and workflow steps always wait."
        ),
    )

    budget: BudgetSpec | None = None

    notifications: NotificationSpec = Field(
        default_factory=NotificationSpec,
        description=(
            "Which of this agent's alerts are sent and who hears each one. "
            "Defaulted, so an agent published before this existed keeps the "
            "behaviour it had: budget breaches to the admins and the owner, "
            "approvals to whoever asked plus the admins, no usage report."
        ),
    )

    observability: ObservabilitySpec | None = Field(
        default=None,
        description="Send this agent's traces to a Logfire project of its own",
    )

    speech_to_text: SpeechToTextSpec | None = Field(
        default=None,
        description=(
            "Transcribe this agent's dictation and channel voice notes on another "
            "engine or language than the organization's. Null inherits all of it"
        ),
    )

    voice: VoiceSpec | None = Field(
        default=None,
        description="Hold voice conversations: the realtime model, its key, the voice and limits. Null: no calls",
    )

    _output_schema = field_validator("output_schema")(checked_output_schema)

    @property
    def trace_content(self) -> TraceContent:
        """How much of a run this agent's spans may carry.

        No block at all means `full`, which is what an agent published before the
        mode existed asks for. Read here rather than at each call site because
        every specialist this agent builds inherits it, and a caller that forgets
        the `None` case silently hands the deployment's global instrumentation a
        specialist with content on.
        """
        return self.observability.content if self.observability else "full"

    def _serves(self, capability_id: str) -> bool:
        return any(binding.id == capability_id and binding.enabled for binding in self.capabilities)

    # A selection survives switching its capability off - the Builder keeps it and
    # publish still checks it - while a run reaches none of it. Every reader that
    # decides what reaches a run, or what a routine's owner is asked to consent to,
    # reads these rather than the raw lists.

    @property
    def served_skill_ids(self) -> list[UUID]:
        """The bound skills a run serves, as instructions or workspace files.

        None while `skills` is off.
        """
        return list(self.skill_ids) if self._serves(_SKILLS_CAPABILITY) else []

    @property
    def served_context_ids(self) -> list[UUID]:
        """The bound context files a run reads: none while `context` is off."""
        return list(self.context_ids) if self._serves(_CONTEXT_CAPABILITY) else []

    @property
    def served_collection_ids(self) -> list[UUID]:
        """The bound collections a run searches: none while `knowledge` is off."""
        return list(self.collection_ids) if self._serves(_KNOWLEDGE_CAPABILITY) else []

    @property
    def served_subagents(self) -> list[SubagentRef]:
        """The pinned delegates a run can hand work to: none while `subagents` is off."""
        return list(self.subagents) if self._serves(_DELEGATION_CAPABILITY) else []

    @property
    def served_external_agents(self) -> list[ExternalAgentRef]:
        """The remote agents a run can hand work to.

        Reached only by delegating, so none while `subagents` is off.
        """
        return list(self.external_agents) if self._serves(_DELEGATION_CAPABILITY) else []

    @model_validator(mode="after")
    def _withdraw_projects(self) -> AgentSpec:
        """Read old versions without ever connecting MCP or widening a tool list."""
        legacy = next((item for item in self.capabilities if item.id == "projects"), None)
        if legacy is None:
            return self
        logger.warning(
            "Removing withdrawn Projects capability. Use AgenticOS MCP for project operations."
        )
        self.capabilities = [item for item in self.capabilities if item.id != "projects"]
        self.mcp_servers = [
            _project_policy(ref, legacy) if isinstance(ref, PlatformMcpServerRef) else ref
            for ref in self.mcp_servers
        ]
        return self

    @model_validator(mode="before")
    @classmethod
    def _withdraw_tables_capability(cls, data: Any) -> Any:
        """Keep old app grants while removing the withdrawn table tools.

        Never add MCP authority automatically: old agents without platform MCP
        must have it connected explicitly. Existing MCP policies are unchanged.
        """
        return _without_table_capability(data, keep_grants=True)

    @model_validator(mode="before")
    @classmethod
    def _migrate_version_12_browsers(cls, data: Any) -> Any:
        """A spec that bound both browsers keeps one - see :func:`_one_browser`."""
        return _one_browser(data)

    @model_validator(mode="before")
    @classmethod
    def _migrate_version_15_mcp_approval(cls, data: Any) -> Any:
        """Keep `none` on an organization or personal MCP binding that states no approval
        in a spec written before version 16.

        Version 16 made such a binding ask before the server's writes. A stored spec
        whose binding never stated an approval ran every tool, and quietly gating it
        would park its routines and channel runs where nobody can answer. A spec that
        states no version is read as the current one. An explicit `approval` wins, so a
        migrated spec reads the same twice.
        """
        if not isinstance(data, dict) or not isinstance(data.get("mcp_servers"), list):
            return data
        version = data.get("spec_version", SPEC_VERSION)
        if not isinstance(version, int) or version >= _MCP_WRITES_BY_DEFAULT:
            return data
        bindings = [
            {**item, "approval": "none"}
            if isinstance(item, dict)
            and item.get("account", "organization") in ("organization", "personal")
            and "approval" not in item
            else item
            for item in data["mcp_servers"]
        ]
        return {**data, "mcp_servers": bindings}

    @model_validator(mode="before")
    @classmethod
    def _migrate_version_9_mcp_server_ids(cls, data: Any) -> Any:
        """Let a spec written against `mcp_server_ids` load as `mcp_servers`.

        Version 10 turned a list of ids into a list of references so a binding
        could carry policy of its own. Without this, `extra="forbid"` would
        refuse every stored spec that names an MCP server - a 500 on every run
        of something nobody touched - and the ids are the same ids, so there is
        nothing to decide: each becomes an organization binding, which is the
        behaviour those specs already have.

        An explicit `mcp_servers` wins, so re-reading a migrated spec changes
        nothing.

        A legacy value that is not a list is **left in place** rather than
        dropped. Removing it made the document valid with no MCP bindings at
        all, so imported YAML saying `mcp_server_ids: <uuid>` published happily
        having silently discarded the server its author was binding - where the
        old schema had reported the field. Left where it is, `extra="forbid"`
        refuses the document and names the field.
        """
        if not isinstance(data, dict) or "mcp_server_ids" not in data:
            return data
        legacy = data["mcp_server_ids"]
        if not isinstance(legacy, list):
            return data
        migrated = {key: value for key, value in data.items() if key != "mcp_server_ids"}
        if "mcp_servers" in data:
            return migrated
        migrated["mcp_servers"] = [
            {"account": "organization", "connection_id": value} for value in legacy
        ]
        return migrated

    @model_validator(mode="before")
    @classmethod
    def _migrate_version_10_mcp_bindings(cls, data: Any) -> Any:
        """Let a version-10 binding load as an organization binding.

        Version 11 discriminates a binding on `account`, and a discriminated
        union needs the tag present - so a stored `{"connection_id": ...}` is
        given `"organization"`, which is what every binding was.

        The withdrawn flag is dropped rather than refused, for the same reason
        `_MODEL_SETTINGS_WITHDRAWN` is: `extra="forbid"` on a stored spec is a
        500 on every run of something nobody touched. A binding that had it on
        loads as an organization binding and says so in the log, because the
        behaviour it asked for - the runner's own account in private
        conversations - is now a different kind of binding altogether, and
        choosing it for somebody is not a migration's call. An item that is not
        a mapping is left alone for the field's own validation to name.
        """
        if not isinstance(data, dict) or not isinstance(data.get("mcp_servers"), list):
            return data
        bindings: list[Any] = []
        for item in data["mcp_servers"]:
            if not isinstance(item, dict):
                bindings.append(item)
                continue
            binding = {key: value for key, value in item.items() if key != _WITHDRAWN_MCP_FLAG}
            if item.get(_WITHDRAWN_MCP_FLAG):
                logger.warning(
                    "Dropping withdrawn `%s` from an MCP binding to %s: it is an "
                    "organization binding now. Bind the service as `account: personal` "
                    "if each person should use their own account.",
                    _WITHDRAWN_MCP_FLAG,
                    item.get("connection_id"),
                )
            bindings.append({"account": "organization", **binding})
        return {**data, "mcp_servers": bindings}

    @model_validator(mode="before")
    @classmethod
    def _migrate_version_5_model_settings(cls, data: Any) -> Any:
        """Let a spec written against the old settings blob load unchanged.

        `model_settings` was `dict[str, Any]`, so a hand-written or imported
        spec may name any portable `ModelSettings` key. Refusing those now
        would mean a published agent that no longer parses - a 500 on every run
        of something nobody touched - so the keys this version withdrew are
        dropped here instead, loudly enough to find in a log.

        `thinking` is the exception: it is folded into a binding on the
        capability that now owns it, because dropping it would quietly stop an
        agent reasoning. An explicit binding wins, so a spec this already
        migrated is unchanged by a second read.
        """
        if not isinstance(data, dict):
            return data
        settings = data.get("model_settings")
        if not isinstance(settings, dict):
            return data
        withdrawn = _MODEL_SETTINGS_WITHDRAWN & settings.keys()
        if not withdrawn:
            return data

        logger.warning(
            "Dropping model settings this spec version no longer exposes: %s",
            ", ".join(sorted(withdrawn)),
        )
        migrated = {
            **data,
            "model_settings": {
                key: value for key, value in settings.items() if key not in withdrawn
            },
        }
        return _with_thinking_binding(migrated, settings.get(_THINKING_SETTING))

    @field_validator("starters")
    @classmethod
    def _blank_starters_are_none(cls, starters: list[str]) -> list[str]:
        """A starter cleared to nothing is dropped, not refused - see `Starter`."""
        return [starter for starter in starters if starter]

    @field_validator("capabilities")
    @classmethod
    def _ids_are_unique(
        cls, capabilities: list[CapabilityBindingSpec]
    ) -> list[CapabilityBindingSpec]:
        """A capability bound twice would silently shadow itself."""
        counts = Counter(capability.id for capability in capabilities)
        duplicates = sorted(cap_id for cap_id, count in counts.items() if count > 1)
        if duplicates:
            raise ValueError(f"Capability bound more than once: {', '.join(duplicates)}")
        return capabilities

    @field_validator("speech_to_text")
    @classmethod
    def _an_empty_override_is_no_override(
        cls, value: SpeechToTextSpec | None
    ) -> SpeechToTextSpec | None:
        """A block with every field at its default says nothing, so it is stored as absent.

        The Builder's Voice card writes every field explicitly and sends the
        block back with nulls when somebody returns everything to "inherit".
        Collapsing it here keeps one spelling for "inherits everything", so a
        draft that went there and back compares equal to the version it started
        from rather than showing as an unpublished change.
        """
        if value is None or value.model_dump(exclude_defaults=True):
            return value
        return None

    @field_validator("voice")
    @classmethod
    def _an_empty_voice_block_is_no_voice(cls, value: VoiceSpec | None) -> VoiceSpec | None:
        """One spelling for "no voice section", for the reason `speech_to_text` has one."""
        if value is None or value.model_dump(exclude_none=True):
            return value
        return None

    @field_validator("table_bindings")
    @classmethod
    def _one_binding_per_table(cls, value: list[TableGrant]) -> list[TableGrant]:
        if len({grant.table_id for grant in value}) != len(value):
            raise ValueError("Bind each table once")
        return value

    @field_validator("external_agents")
    @classmethod
    def _one_reference_per_remote_agent(
        cls, external_agents: list[ExternalAgentRef]
    ) -> list[ExternalAgentRef]:
        """The same remote agent cannot be delegated to twice - it has one handle."""
        counts = Counter(ref.external_agent_id for ref in external_agents)
        duplicates = sorted(str(ref_id) for ref_id, count in counts.items() if count > 1)
        if duplicates:
            raise ValueError(f"Remote agent named more than once: {', '.join(duplicates)}")
        return external_agents

    @field_validator("reviewers")
    @classmethod
    def _one_reviewer_per_name(cls, reviewers: list[RunReviewerSpec]) -> list[RunReviewerSpec]:
        """Steering is attributed by name, so two reviewers cannot share one."""
        counts = Counter(reviewer.name for reviewer in reviewers)
        duplicates = sorted(name for name, count in counts.items() if count > 1)
        if duplicates:
            raise ValueError(f"Reviewer named more than once: {', '.join(duplicates)}")
        return reviewers

    @field_validator("subagents")
    @classmethod
    def _one_pin_per_delegate(cls, subagents: list[SubagentRef]) -> list[SubagentRef]:
        """The same agent cannot be delegated to twice.

        Two pins of one agent are two delegates with one name - the delegate's
        own, which is what the parent's model addresses it by - so the model
        would have no way to say which it meant and the second would shadow the
        first. Refused here rather than at publish because it needs nothing from
        the database, so a hand-written YAML import is caught by the same rule as
        the Builder.
        """
        counts = Counter(ref.agent_id for ref in subagents)
        duplicates = sorted(str(agent_id) for agent_id, count in counts.items() if count > 1)
        if duplicates:
            raise ValueError(f"Agent delegated to more than once: {', '.join(duplicates)}")
        return subagents

    @model_validator(mode="after")
    def _bindings_of_bound_skills(self) -> AgentSpec:
        """A skill bound twice is refused; a binding of one no longer bound is dropped."""
        self.skill_bindings = _bindings_still_bound(self.skill_bindings, self.skill_ids)
        return self

    def bindings(self) -> list[CapabilityBinding]:
        """The spec's capabilities as the registry consumes them."""
        return [capability.to_binding() for capability in self.capabilities]

    def to_yaml(self) -> str:
        """Render the spec for a client's git repository.

        Keys keep spec order rather than being sorted, so a diff reflects what
        changed rather than where it happens to sort. UUIDs become strings so
        the file round-trips through any YAML reader.
        """
        payload = self.model_dump(mode="json", exclude_none=True)
        return yaml.safe_dump(payload, sort_keys=False, allow_unicode=True, width=100)

    @classmethod
    def from_yaml(cls, text: str) -> AgentSpec:
        """Parse a spec written or edited by hand.

        A `spec_version` newer than this deployment understands is refused here
        rather than accepted because its fields happen to parse: a document from
        a later deployment can carry constructs a `>`-guarded field cannot see
        (a binding kind, a capability id) that this code would misread as an
        older shape. Only imported text is checked - a stored spec is loaded
        through `model_validate` and is never newer than the code that wrote it,
        so this refusal cannot make an existing row unreadable.

        Raises:
            ValueError: If the document is not a mapping, or targets a spec
                version newer than `SPEC_VERSION`. Pydantic reports field
                problems itself, but a list or a bare string reaches it as an
                unhelpful type error.
        """
        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            raise ValueError("An agent spec must be a YAML mapping")  # noqa: TRY004
        spec = cls.model_validate(loaded)
        if spec.spec_version > SPEC_VERSION:
            raise ValueError(
                f"This spec targets version {spec.spec_version}, newer than this "
                f"deployment understands (spec version {SPEC_VERSION}). Export it "
                "from a matching deployment, or upgrade this one."
            )
        return spec
