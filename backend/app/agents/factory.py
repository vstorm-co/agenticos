"""Building a live agent from a stored spec.

The single place where configuration becomes an executable agent. Everything
above deals in specs and ids; everything below is Pydantic AI.

Keeping this a narrow, explicit funnel is the point: when the underlying agent
library changes shape, one file changes. When a new capability is added to the
platform, there is one obvious place it plugs in. And because the funnel is
narrow, the same spec produces the same agent whether the run came from the web
chat, a Slack mention or the public API - which is what makes "the Builder is
just another client" true rather than aspirational.
"""

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from functools import partial
from typing import Any
from uuid import UUID

from pydantic_ai import Agent as PydanticAgent
from pydantic_ai import StructuredDict, ToolOutput
from pydantic_ai.capabilities import (
    AbstractCapability,
    HandleDeferredToolCalls,
    ReinjectSystemPrompt,
)
from pydantic_ai.output import OutputSpec
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import DeferredToolRequests
from pydantic_ai.toolsets import AbstractToolset
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness.ask_user import TOOL_NAME as ASK_USER_TOOL
from pydantic_ai_harness.guardrails import GuardrailResult

from app.agents.audience import RunAudience
from app.agents.cache_watch import CacheWatch
from app.agents.capabilities import CapabilityBinding
from app.agents.capabilities import build as build_capabilities
from app.agents.capabilities import get as capability_def
from app.agents.capabilities._overrides import ToolOverrides
from app.agents.capabilities.approval import (
    ApprovalGate,
    always_asking_checks,
    always_asking_tools,
    approval_describers,
    approval_required_tools,
    approval_tool_ids,
    refuse_ungateable_approvals,
)
from app.agents.capabilities.approval._judge import PreGateJudge
from app.agents.capabilities.approval._reviewer import ChannelApprovalReviewer
from app.agents.capabilities.artifacts import ARTIFACTS_CAPABILITY_ID
from app.agents.capabilities.ask_user import ASK_USER_CAPABILITY_ID
from app.agents.capabilities.browser_use import BROWSER_CAPABILITY_ID, WebBrowser
from app.agents.capabilities.budget import (
    BudgetGuard,
    BudgetScope,
    PeriodSpendLookup,
    SpendLedger,
    SpendLimit,
)
from app.agents.capabilities.channel_actions._contract import (
    CAPABILITY_ID as CHANNEL_ACTIONS_CAPABILITY_ID,
)
from app.agents.capabilities.compaction import (
    CONTEXT_GAUGE_RESOURCE,
    MODEL_CONTEXT_WINDOW_RESOURCE,
    ContextGauge,
    build_gauge,
)
from app.agents.capabilities.context import CONTEXT_LINKS_ONLY_RESOURCE
from app.agents.capabilities.conversation_search import CONVERSATION_SEARCH_CAPABILITY_ID
from app.agents.capabilities.drafts._spec import draft_tool_names
from app.agents.capabilities.guardrails import (
    ANSWER_TOOLS_RESOURCE,
    GuardrailsConfig,
    answer_tools,
    input_screen,
)
from app.agents.capabilities.media import (
    CONVERSATION_RESOURCE as MEDIA_CONVERSATION_RESOURCE,
)
from app.agents.capabilities.media import (
    ORGANIZATION_RESOURCE as MEDIA_ORGANIZATION_RESOURCE,
)
from app.agents.capabilities.memory_files import MEMORY_FILES_CAPABILITY_ID
from app.agents.capabilities.mirage import MIRAGE_CAPABILITY_ID
from app.agents.capabilities.run_limits import TOOL_NAMES_RESOURCE, tool_names_by_id
from app.agents.capabilities.skills._loader import SkillLoader
from app.agents.capabilities.system_reminders import (
    REMINDER_STATE_RESOURCE,
    ReminderState,
    SystemReminders,
)
from app.agents.capabilities.tool_output_limits import MeteredToolOutputLimits
from app.agents.capabilities.tool_search import ConfiguredToolSearch, ToolSearchConfig
from app.agents.capabilities.visuals import WEB_REACH_RESOURCE, web_reach
from app.agents.code_mode import CodeCallArguments, CodeCalls, code_mode
from app.agents.computer_on_use import REQUEST_COMPUTER_ACCESS, RequestComputerOnUse
from app.agents.connect_on_use import CONNECT_ACCOUNT, ConnectOnUse
from app.agents.deps import AgentDeps, ApprovalCallback
from app.agents.failures import OUTPUT_RETRIES
from app.agents.instruction_authority import (
    STANDING_TEXTS_RESOURCE,
    TURN_NOTICES_RESOURCE,
    by_authority,
)
from app.agents.isolation import IsolationGuard, RunIsolation, capability_tools, kept_local
from app.agents.loop_guard import LoopGuard, carried_loop
from app.agents.manifest import (
    RecordedToolSearch,
    RequestAttempts,
    RunRecorder,
)
from app.agents.mcp import instructions_apart
from app.agents.model_fallback import build_chain
from app.agents.model_resolver import ModelRequestSpec, provider_session
from app.agents.native_model_spec import NativeContext, NativeModelSpec
from app.agents.observability import instrument_agent, suppress_content
from app.agents.organization_rules import OrganizationRules
from app.agents.output_schema import RelaxedKeyword, runnable_output_schema
from app.agents.routine_actions import RoutineToolCheck
from app.agents.run_counts import RUN_COUNTS_RESOURCE
from app.agents.run_reviewer import RunReviewer
from app.agents.run_step import RecordRunStep
from app.agents.setup_briefing import SetupBriefing
from app.agents.spec import AgentSpec, ObservabilitySpec
from app.agents.steering import Steering
from app.agents.subagent_runtime import SUBAGENT_RUNTIME_RESOURCE, SubagentRuntime
from app.agents.tool_call_ids import UniqueToolCallIds
from app.agents.tool_errors import ToolErrors
from app.agents.tool_identity import CaptureToolIdentity, spec_visibilities
from app.agents.tool_recovery import ToolRecovery
from app.agents.tool_repair import CountedRepair, RepairTally
from app.agents.tool_rules import RuleTarget, ToolSource
from app.agents.turn_notices import TurnNotices
from app.agents.unanswered import NobodyAnswers
from app.agents.voice import (
    AnswerUnknownTools,
    RefuseWithdrawnTools,
    VoiceOptions,
    WithoutApprovalTools,
    asks_now,
    voice_configured,
    voice_instructions,
)
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import ApiKeySecret, StorableSecret
from app.services.integrations.catalog import PRODUCTS
from app.services.spend import hour_start

logger = logging.getLogger(__name__)

# The capabilities that read `AgentDeps.audience`. Anything not here gets `None`,
# so an agent that cannot act on who is listening never carries the fact - and a
# capability added to this list without reading it would be the same defect in
# reverse. Ids rather than a per-capability predicate: three near-identical
# `*_requested` helpers said the same thing three times.
_ASKS_IN_ROOMS = frozenset(
    {
        "knowledge",
        "context",
        CHANNEL_ACTIONS_CAPABILITY_ID,
        MIRAGE_CAPABILITY_ID,
        *PRODUCTS,
    }
)
"""Capabilities whose every call needs a fresh decision in a room.

They read with access the room's members need not have, and a member can plant
the instruction another member's question then runs. Every connected product is
here through the catalog, so a new one cannot be left out.
"""

_AUDIENCE_AWARE = frozenset(
    {
        ARTIFACTS_CAPABILITY_ID,
        BROWSER_CAPABILITY_ID,
        MEMORY_FILES_CAPABILITY_ID,
        CONVERSATION_SEARCH_CAPABILITY_ID,
        "coding_agent",
        "external_acp",
        *PRODUCTS,
    }
)

# How many model requests a run may make when its spec does not say. Raised
# from Pydantic AI's own 50: real agents with skills and MCP tools were hitting
# the ceiling mid-task, and the budget caps are what guard cost - this guards
# only the never-finishing loop, which 100 still catches.
DEFAULT_MAX_STEPS = 100


type AgentAnswer = str | dict[str, Any]
"""What a finished run answers: prose, or an object of the spec's `output_schema`."""

type AgentOutput = AgentAnswer | DeferredToolRequests
"""What a run ends with: an answer, or the calls parked on a human."""


def answer_text(answer: AgentAnswer) -> str:
    """An answer as text for a surface that shows text.

    Prose is itself. An object is shown as a fenced JSON block, which every
    surface that renders an answer - the chat, the widget, Slack, Telegram -
    draws as code; a caller that wants the object reads it where it is handed
    over as one (`structured`) rather than parsing this back.
    """
    if isinstance(answer, str):
        return answer
    return "```json\n" + json.dumps(answer, ensure_ascii=False, indent=2) + "\n```"


@dataclass
class BuiltAgent:
    """A runnable agent plus what the caller needs to observe and account for it.

    The ledger is returned rather than hidden inside the agent because the
    caller is what persists a run: it writes the cost row, and it decides what
    to show the user when a budget stops a run mid-conversation.
    """

    # The output is a union because a run can end without an answer: when a
    # gated tool is parked, Pydantic AI ends the run with the calls waiting on a
    # human instead. The caller must handle both, which is the point of making
    # it visible in the type.
    agent: PydanticAgent[AgentDeps, AgentOutput]
    deps: AgentDeps
    ledger: SpendLedger
    # Exposed rather than buried in the agent's capability list: the caller
    # needs the limits to explain a stopped run, and reaching into another
    # library's internals to find them would break on its next release.
    budget: BudgetGuard
    # How full the context was before the last model request of this run. Read
    # after the run, beside the ledger, and for the same reason: the surface that
    # reports what a turn cost is the one that reports how close it came to the
    # ceiling.
    context: ContextGauge
    # How far this conversation's system-reminders cadence has advanced. Seeded
    # from the conversation before the run and read after it, beside the gauge and
    # for the same reason: the surface that persists the turn is the one that
    # writes the cadence back, so a reminder set to fire every N requests keeps
    # counting across turns instead of resetting each one.
    reminder_state: ReminderState
    # The capabilities the spec asked for, without the two every agent gets.
    # Callers introspect what an agent can actually do without knowing which
    # entries the factory adds unconditionally.
    capabilities: list[Any]
    # What this agent handed its model, filled in as it runs. Read by whoever
    # persists the run, for the same reason the ledger is: the surface that
    # records what a run cost is the one that records what it was given.
    recorder: RunRecorder
    model_label: str
    # What stops a tool loop. Pydantic AI applies its own default when a run is
    # started without limits, so this is never None: leaving it off would make
    # "the agent spec said 50" and "nobody passed anything" indistinguishable at
    # the call sites, which is how one surface ends up uncapped.
    usage_limits: UsageLimits
    # Tool names, resolved from the spec once. A surface showing "this agent
    # will ask before it does X" reads this rather than guessing from the
    # capability list, where a capability with one gated tool and one ungated
    # one has no single answer.
    approval_required_tools: frozenset[str]
    # How many of the run's tool calls arrived malformed and were repaired, read
    # by whoever persists the run - see `app/agents/tool_repair.py`.
    repairs: RepairTally = field(default_factory=RepairTally)
    logfire_project_url: str | None = None


def _after_compaction(capability: AbstractCapability[AgentDeps]) -> tuple[bool, bool, bool]:
    """Sort key placing what rewrites a request after what rebuilds it from history."""
    inner = capability.wrapped if isinstance(capability, ToolOverrides) else capability
    return (
        isinstance(capability, SystemReminders),
        isinstance(inner, WebBrowser),
        isinstance(inner, MeteredToolOutputLimits) and inner.pack_threshold is not None,
    )


def build_agent(
    spec: AgentSpec,
    model_spec: ModelRequestSpec,
    *,
    organization_id: UUID,
    agent_id: UUID | None = None,
    agent_version_id: UUID | None = None,
    run_id: UUID | None = None,
    run_started_at: datetime | None = None,
    conversation_id: UUID | None = None,
    conversation_project_id: UUID | None = None,
    provider_session_scope: tuple[str, ...] | None = None,
    user_id: str | None = None,
    user_name: str | None = None,
    audience: RunAudience | None = None,
    run_person: UUID | None = None,
    impersonated: bool = False,
    acts_as_agent: bool = False,
    granted_scopes: frozenset[str] | None = None,
    resources: dict[str, Any] | None = None,
    secrets: Mapping[UUID, StorableSecret] | None = None,
    reviewer_models: Mapping[UUID, ModelRequestSpec] | None = None,
    extra_toolsets: list[AbstractToolset[Any]] | None = None,
    extra_capabilities: Sequence[AbstractCapability[AgentDeps]] = (),
    agent_period_spend: PeriodSpendLookup | None = None,
    agent_hour_spend: PeriodSpendLookup | None = None,
    org_period_spend: PeriodSpendLookup | None = None,
    org_monthly_budget_usd: Decimal | None = None,
    run_limit_usd: Decimal | None = None,
    group_limits: Sequence[SpendLimit] = (),
    request_approval: ApprovalCallback | None = None,
    organization_rules: OrganizationRules | None = None,
    gate_every_tool: bool = False,
    in_room: bool = False,
    may_see_hidden_calls: bool = True,
    routine_action_check: RoutineToolCheck | None = None,
    shared_budget: BudgetGuard | None = None,
    recorded_overhead: int | None = None,
    recorded_reminder_state: dict[str, Any] | None = None,
    isolation: RunIsolation | None = None,
    test_bindings: frozenset[str] = frozenset(),
    voice: VoiceOptions | None = None,
    answering_call: VoiceOptions | None = None,
    offer_setup_tools: bool = True,
    nobody_answers: NobodyAnswers | None = None,
) -> BuiltAgent:
    """Instantiate an agent from its spec.

    Args:
        spec: The published (or draft, when previewing) agent definition.
        provider_session_scope: A routing scope for inline/dynamic specialists
            whose cost is attributed to the parent agent_id. Published agents
            default to their stable database identity; this grants no authority.
        offer_setup_tools: Whether to offer implicit setup actions. Restricted
            automatic turns and answer-only turns cannot expand their setup.
        model_spec: Already-resolved model and credentials.
        run_person: The member who answers for this run, or `None` when nobody
            does - derived by the runner, which alone knows the request. Handed
            to `AgentDeps` unchanged and never dropped, unlike `audience`: a
            tool that needs a person refuses on `None`.
        impersonated: The run was started while an administrator impersonated its
            person. Handed to `AgentDeps` unchanged.
        acts_as_agent: The run acts as its agent and as no member. Handed to
            `AgentDeps` unchanged.
        run_started_at: When the platform run started, from its row. Handed to
            `AgentDeps` unchanged, so the clock reads the same moment after a
            parked run resumes.
        granted_scopes: Scopes the organization allows. Passing `None` skips
            the check and is for internal runs only.
        conversation_project_id: The project of the admitted chat, for project-scoped tasks.
        in_room: Everyone in the room can read the reply. Require fresh approval
            for each collection search, picture read and context listing or read.
            Bound context stays out of the initial prompt, including on delegates.
        gate_every_tool: Ask about every tool the agent can reach, not only the
            ones the spec gated - `ApprovalMode.ASK_ALL` on a chat session
            (#925). It needs no permission unless it would put a private tool
            on a card; the spec's own gates stay where they are underneath.
        may_see_hidden_calls: Whether the run's person may see the agent's hidden
            calls whole. With `gate_every_tool`, a run for somebody who may not is
            refused before its first model call if it offers a private tool.
        conversation_id: The thread this run belongs to, where it belongs to
            one. Read by the `media` capability, whose offloaded bytes live under
            the thread's own prefix so that deleting the thread deletes them -
            a content hash records nothing about who still references it (#55).
        resources: Values resolved from the database for this run - collection
            names, skills - which capabilities need but must never fetch
            themselves.
        secrets: The unsealed secrets this spec's bindings reference, keyed by
            id. They reach the capability instance and stop there: nothing here
            puts one in `AgentDeps`, in a tool argument or in the model's
            context, and a spec carries only the id.
        extra_toolsets: Toolsets resolved outside the registry, such as MCP
            servers configured per organization.
        extra_capabilities: Capabilities a surface adds for this run alone,
            outside the spec - `connect_account` where somebody can connect a
            service while the run waits. Their tools are never deferred behind
            tool search: a tool the model has to find first is one it does not
            know to look for.
        agent_period_spend: How to read what *this agent* has booked this month,
            for the cap in its own spec. Omitted where there is no database to
            ask - a preview - in which case that cap meters only this run.
        agent_hour_spend: What this agent has booked this clock hour, for the hourly
            breaker on its monthly cap. Given only for a run nobody follows; without
            it there is no hourly breaker at all, since metering one run alone
            against an hour's share would stop a long chat.
        org_period_spend: The same for the organization as a whole. The two are
            separate arguments because they are separate quantities; one lookup
            serving both is precisely how an agent's cap came to be exhausted by
            its neighbours' spending.
        org_monthly_budget_usd: The organization-wide cap, which applies on top
            of whatever the agent's own spec asks for.
        group_limits: The monthly caps of the departments the person running
            this is in (#2072), each metering its own members' spend. Built by
            the caller, which knows who that person is; a spec does not.
        request_approval: How to put a gated tool call to a human. Omitted on a
            surface that cannot ask anyone, where the gate refuses instead.
        organization_rules: The organization's tool rules, one object for the whole run,
            its delegates included. `None` holds the agent to none, so whatever builds
            an agent that can act passes them.
        shared_budget: The guard - and therefore the ledger - of the run this
            agent is being built *inside*. Passed only when building a delegate
            or an inline specialist, and it is what makes a delegation's cost
            visible: the same guard wraps every child model request, so it checks
            the same accumulated total before the request and records into it
            afterwards. Without it a child gets a guard of its own, meters
            nothing the parent can see, and the parent's cap stops binding at
            precisely the moment delegation multiplies spend.

            It also decides *whose* caps bind, and the answer is the parent's. A
            delegate's own `budget.monthly_usd` is not enforced inside a parent
            run: two guards metering one ledger would double-count every request,
            and the ceiling that matters is the one on the run somebody started.
            The delegate's own cap still governs runs of the delegate itself, and
            its run rows still accumulate against it - see `docs/governance.md`.
        isolation: Run this agent isolated - an eval: only reads and calls to the
            environment's test connections execute, and everything else is
            recorded instead (see :mod:`app.agents.isolation`). An isolated agent
            has no approval channel, so a gated call is refused, never parked.
        test_bindings: The capability bindings whose vault key the run's
            environment swapped for a test one. Their tools may write in an
            isolated run only where the capability declares `test_key_isolates`.
        voice: Build for a realtime call: see `app/agents/voice.py`. The
            capabilities a call cannot carry are left out, approvals resolve
            inline through `voice.on_deferred`, and the instructions go in as
            `instructions=`. The caller sets usage limits itself - `usage_limits`
            on the result is a text run's and must not be passed to a session.
        answering_call: Build a text agent that works for a live call - the
            agent's text twin the call hands a task to, and every delegate under
            it (#54). A text run in every respect but two: a gated call is put to
            the caller through `answering_call.on_deferred` rather than parked,
            because nobody resumes a call, and a visitor's carries no gated tool.
        nobody_answers: For a run nobody will answer - an unattended run whose
            agent carries on, or an eval: what denies, inside the run, an approval
            or a question that would otherwise end it parked. `None` everywhere a
            person may decide, which keeps the run parking as it always has.

    Raises:
        BadRequestError: If the spec references an unknown tool, an invalid tool
            configuration, a scope the organization has not granted, a secret
            the organization no longer has, or an approval the gate could not
            enforce because the model provider executes the tool.
    """
    session_key = conversation_id if conversation_id is not None else run_id
    session_scope = provider_session_scope or (
        ("agent", str(agent_id)) if agent_id is not None else ("inline", spec.name)
    )
    routine_policy = None
    if routine_action_check is not None:
        if agent_id is None:
            raise BadRequestError(message="A routine action policy requires an agent identity")
        namespace = (resources or {}).get("routine_behavior_namespace", "root")
        if not isinstance(namespace, str):
            raise BadRequestError(
                message="A routine action policy requires an invocation namespace"
            )
        routine_policy = partial(routine_action_check, agent_id, spec, namespace=namespace)
    refuse_ungateable_approvals(spec)
    from app.agents.capabilities.workflows import WORKFLOW_IDS_RESOURCE, workflow_ids_of
    from app.agents.table_bindings import TABLE_GRANTS_RESOURCE
    from app.services.app_agent_actions import SUBAGENT_IDS_RESOURCE, subagent_ids

    bindings = spec.bindings()
    if voice is not None:
        # Only what runs on the realtime model. The runner strips what a call can
        # never use; what it hands off stays on the spec for the text twin.
        bindings = [
            binding for binding in bindings if capability_def(binding.capability_id).voice == "live"
        ]
    if isolation is not None:
        bindings = [kept_local(binding) for binding in bindings]
    elif organization_rules is not None:
        bindings = [_within_reach(binding, organization_rules) for binding in bindings]
    # Built before the capabilities, not after: compaction reads it to decide
    # whether this window has room for a summary at all, and the reading is
    # filled by the capability appended at the end of the list below.
    #
    # Seeded with what an earlier turn of this conversation measured, because
    # otherwise it is only filled by a *response* - so on a one-request chat
    # turn, which is most of them, it is `None` for the whole turn and the
    # refusal it guards never fires. The overhead is a property of the agent's
    # instructions and tool schemas rather than of one run, so last turn's
    # measurement is this turn's starting estimate, and the first response of
    # this run replaces it (#49).
    gauge = ContextGauge(overhead=recorded_overhead)
    # Seeded from what an earlier turn of this conversation recorded, for the same
    # reason the gauge is: the system-reminders cadence counts model requests, and
    # a counter that reset each turn would never reach a reminder set to fire every
    # N requests in a chat of one-request turns. The reminders capability mutates
    # this during the run; the runner writes it back after.
    reminder_state = ReminderState.seed(recorded_reminder_state)
    configured = build_capabilities(
        bindings,
        granted_scopes=granted_scopes,
        # Added here rather than by every caller: the model is resolved before an
        # agent is built and nowhere above this knows the window it accepts, so a
        # capability needing it would otherwise have to reach for the model - which
        # is exactly what `resources` exists to stop.
        resources={
            **(resources or {}),
            MODEL_CONTEXT_WINDOW_RESOURCE: model_spec.context_length,
            CONTEXT_GAUGE_RESOURCE: gauge,
            CONTEXT_LINKS_ONLY_RESOURCE: in_room,
            REMINDER_STATE_RESOURCE: reminder_state,
            # Whose media store this run offloads to, and under which thread's
            # prefix. Here rather than in the capability's configuration, because
            # a builder that could choose the organization could point one
            # tenant's media at another's - and because what will eventually
            # delete the bytes is the conversation, not a setting.
            MEDIA_ORGANIZATION_RESOURCE: organization_id,
            MEDIA_CONVERSATION_RESOURCE: conversation_id,
            TABLE_GRANTS_RESOURCE: {
                grant.table_id: frozenset(grant.operations) for grant in spec.table_bindings
            },
            WORKFLOW_IDS_RESOURCE: frozenset(workflow_ids_of(spec)),
            SUBAGENT_IDS_RESOURCE: subagent_ids(spec),
            # Where the agent's web readers may go: a drawing fetches an image by
            # address only from a host one of them would itself reach.
            WEB_REACH_RESOURCE: web_reach(bindings),
            # Which tools' arguments are what the person is shown, so the output
            # guardrails screen them the way they screen the text around them.
            ANSWER_TOOLS_RESOURCE: answer_tools(bindings),
            # So a budget set by tool id reaches the name the model calls, renamed or not.
            TOOL_NAMES_RESOURCE: tool_names_by_id(bindings),
        },
        secrets=secrets,
    )
    # Reminders, browser-table pruning and result packing rewrite the request
    # every other hook built, so they run after them. Core compacts once all the
    # hooks have run and keeps their rewrites on whatever messages it keeps.
    configured.sort(key=_after_compaction)
    if any(binding.enabled and binding.capability_id == "skills" for binding in bindings) and (
        resources or {}
    ).get("skills"):
        configured.append(SkillLoader())
    if voice is not None:
        configured = voice_configured(configured)
    configured, instruction_sources = by_authority(
        configured, (resources or {}).get(STANDING_TEXTS_RESOURCE, ()), realtime=voice is not None
    )
    served_toolsets, server_blocks, server_sources = instructions_apart(extra_toolsets or [])
    # A realtime session has no channel for information-only text, so a call
    # serves the servers' tools without what the servers say about them.
    if voice is None:
        configured += server_blocks
        instruction_sources += server_sources

    # Which tools a human must approve before they act. Computed here, while the
    # registry metadata and the spec's overrides are both in hand, so a surface
    # never has to re-derive it from two sources.
    # A member without access to the agent can still influence its next
    # question in a room. Resolve renames here so scripts and direct calls
    # both require a fresh decision before reading a collection, context or a
    # service the organization connected.
    room_reads = frozenset(
        tool.name
        for binding in spec.capabilities
        if in_room and binding.enabled and binding.id in _ASKS_IN_ROOMS
        for tool in capability_def(binding.id).effective_tools(binding.tool_overrides)
    )
    approval_required = approval_required_tools(spec) | room_reads
    # The call this agent answers to, as a realtime session or as text working for one.
    call = voice or answering_call
    authority = None if call is None else call.tool_authority

    # Derived (or restored) by the caller, because only the runner knows whether
    # this is a fresh request or a resume - and a resume must not re-derive it from
    # whoever is resuming (#788). Dropped unless a capability that reads it is
    # bound, so a spec without one carries no audience at all.
    bound_audience = (
        audience
        if isinstance(model_spec, NativeModelSpec)
        or any(binding.enabled and binding.capability_id in _AUDIENCE_AWARE for binding in bindings)
        else None
    )

    deps = AgentDeps(
        draft_tool_names=draft_tool_names(spec),
        conversation_project_id=conversation_project_id,
        organization_id=organization_id,
        agent_id=agent_id,
        run_id=run_id,
        run_started_at=run_started_at,
        conversation_id=conversation_id,
        user_id=user_id,
        source_room_ids=(
            ((conversation_id,) if in_room else ())
            + (isolation.source_room_ids if isolation is not None else ())
        ),
        user_name=user_name,
        acts_as_agent=acts_as_agent,
        audience=bound_audience,
        run_person=run_person,
        impersonated=impersonated,
        # Read from `resources` rather than a parameter of its own: two sources
        # for one list is how they drift apart.
        kb_collection_names=list((resources or {}).get("kb_collection_names") or []),
        kb_vector_scopes=dict((resources or {}).get("kb_vector_scopes") or {}),
        request_approval=None if isolation is not None else request_approval,
        redacts_question_secrets=redacts_question_secrets(spec),
    )

    # A child spends against the run's ledger and under the run's caps, but
    # prices its own requests: `for_delegate` shares the first two and takes this
    # agent's provider for the third. Sharing the parent's guard outright would
    # price an Anthropic delegate against OpenAI's catalog.
    budget = (
        shared_budget.for_delegate(provider=model_spec.provider)
        if shared_budget is not None
        else BudgetGuard(
            ledger=SpendLedger(run_id=run_id, agent_id=agent_id, organization_id=organization_id),
            provider=model_spec.provider,
            limits=_spend_limits(
                spec,
                agent_period_spend=agent_period_spend,
                agent_hour_spend=agent_hour_spend,
                org_period_spend=org_period_spend,
                org_monthly_budget_usd=org_monthly_budget_usd,
                run_limit_usd=run_limit_usd,
                group_limits=group_limits,
            ),
        )
    )
    ledger = budget.ledger

    # Three capabilities every agent gets, regardless of its spec. Making them
    # configurable would make "an agent with no spending limit" - or one that
    # acts on the world unattended - something somebody could arrive at by
    # accident. The gate is attached even when nothing is gated, so that adding
    # a side-effecting capability to a spec is the only thing that has to be
    # right for approval to apply.
    repairs = RepairTally()
    # Wrapped, so what the provider is handed is written down as it is handed
    # over. Reconstructing the prompt and the tool schemas from the spec
    # afterwards would be a second implementation of everything above this line.
    # Made before the capabilities, because a run reviewer, code mode and
    # `CacheWatch` write onto it.
    recorder = RunRecorder()
    for binding in bindings:
        if binding.capability_id == "tool_search":
            search = ToolSearchConfig.model_validate(binding.config)
            recorder.tool_search = RecordedToolSearch(
                strategy=search.strategy,
                max_results=search.max_results,
                defer_capabilities=search.defer_capabilities,
                defer_mcp_servers=search.defer_mcp_servers,
                exclude_capabilities=tuple(search.exclude_capabilities),
                exclude_mcp_servers=tuple(search.exclude_mcp_servers),
                exclude_tools=tuple(search.exclude_tools),
            )
    asking = frozenset(
        name
        for name, kind in (
            (CONNECT_ACCOUNT, ConnectOnUse),
            (REQUEST_COMPUTER_ACCESS, RequestComputerOnUse),
        )
        if any(isinstance(extra, kind) for extra in extra_capabilities)
    )
    gate = ApprovalGate(
        routine_policy=routine_policy,
        required_tool_names=approval_required,
        always_asking_tool_names=always_asking_tools(spec) | room_reads,
        always_asking_checks=always_asking_checks(spec),
        gate_every_tool=gate_every_tool,
        describers=approval_describers(spec),
        tool_ids=approval_tool_ids(spec),
        asking_tool_names=asking,
        escalated=None if authority is None else partial(asks_now, authority),
        rules=organization_rules,
    )
    # Off unless the spec asks, and never under a session that asks before every
    # tool: nothing could be folded into a script there.
    scripts_run = spec.code_mode.enabled and not gate_every_tool and routine_action_check is None
    capabilities: list[Any] = [
        # First, so every hook after it - the approval gate and the guardrails
        # among them - sees the arguments the tool will actually be called with.
        CountedRepair(tally=repairs),
        ToolErrors(),
        ToolRecovery(),
        CaptureToolIdentity.for_spec(
            spec,
            asked_every_call=gate.gates if gate_every_tool else None,
            may_see_hidden=may_see_hidden_calls,
        ),
        RecordRunStep(),
        # Long conversations drift away from their instructions; re-stating the
        # system prompt is cheap insurance for an agent whose behaviour *is* its
        # instructions.
        ReinjectSystemPrompt(),
        # Ahead of every configured capability, so the person's mid-run words are
        # enqueued before anything those capabilities add to the same request.
        Steering(),
        # Ahead of every hook that adds to the request, so a notice keeps its place in it.
        TurnNotices(
            texts=(resources or {}).get(TURN_NOTICES_RESOURCE, ()),
            # The native runtime digests its history rows, so a passing part would read as an edit.
            in_messages=not isinstance(model_spec, NativeModelSpec),
        ),
        budget,
        # Outside the isolation guard and the approval gate: the manifest lists every
        # call a script asks for, including those the two answer without running.
        *([CodeCalls(recorder=recorder, isolation=isolation)] if scripts_run else []),
        *(
            ()
            if isolation is None
            else (
                IsolationGuard(
                    isolation=isolation,
                    tools=capability_tools(spec, test_bindings=test_bindings),
                    agent_id=agent_id,
                    approval=gate,
                    remote_delegates=_remote_delegates(resources),
                ),
            )
        ),
        # Before the gate, so a call it refuses is never parked, and inside the
        # isolation guard, so a call isolation answers is never judged.
        *_tool_call_judge(
            spec,
            reviewer_models or {},
            session_key,
            session_scope,
            asking=asking,
            rules=organization_rules,
        ),
        gate,
        *configured,
        # Every agent, in text: what it can and cannot do here, from the spec
        # rather than from a prompt that goes stale the moment a capability is
        # switched (#2301). A call is told by its text twin instead.
        *(
            (SetupBriefing.for_spec(spec, agent_id=agent_id),)
            if voice is None and offer_setup_tools
            else ()
        ),
        *extra_capabilities,
        AnswerUnknownTools(structured=voice is None),
        *(
            ()
            if call is None
            else (
                HandleDeferredToolCalls(handler=call.on_deferred),
                *((WithoutApprovalTools(names=approval_required),) if call.anonymous else ()),
                *(() if authority is None else (RefuseWithdrawnTools(authority),)),
            )
        ),
        *(() if nobody_answers is None else (nobody_answers,)),
        # After the configured ones, so a compaction that rebuilds the request in
        # its own before hook cannot drop the loop warning.
        *(
            [
                LoopGuard.for_spec(
                    spec.loop_guard,
                    resume_from=carried_loop,
                    live=(resources or {}).get(RUN_COUNTS_RESOURCE),
                )
            ]
            if spec.loop_guard.enabled
            else []
        ),
        *_reviewers(spec, reviewer_models or {}, recorder, session_key, session_scope),
        *_approval_reviewer(spec, reviewer_models or {}, session_key, session_scope),
        # Off unless the spec asks, and never under a session that asks before
        # every tool: nothing could be folded into a script there.
        *(
            [
                code_mode(
                    approval_required=approval_required,
                    asking=asking,
                    hidden=frozenset(spec_visibilities(spec)),
                    under_rule=gate.ruled,
                    max_tool_calls=spec.code_mode.max_tool_calls,
                ),
                CodeCallArguments(),
            ]
            if scripts_run
            else []
        ),
        # Every agent: a moved cache prefix costs the most on exactly the long,
        # tool-heavy runs nobody is watching the invoice of (#2109).
        CacheWatch(
            recorder=recorder,
            marks_key=(
                None if conversation_id is None else f"{conversation_id}/{agent_id}/{spec.name}"
            ),
            agent_id=agent_id,
        ),
        # Every agent, not only one that compacts. The warning is most useful to
        # exactly the agent that will not: it is the one that reaches the ceiling
        # and gets refused by the provider.
        build_gauge(gauge),
        # Every agent: a provider that numbers its calls afresh on each response
        # would otherwise give a later drawing or approval an earlier one's id.
        UniqueToolCallIds(),
        RequestAttempts(recorder),
    ]

    # A provider that routes by conversation (OpenCode Go) sees one session per
    # stable agent identity in it, across all runs and display-name changes.
    # Inline/dynamic specialists use an explicit parent-and-name scope because
    # their attribution agent_id remains the parent's; it must not be invented.
    if session_key is not None:
        model_spec = replace(
            model_spec, provider_session=provider_session(session_key, *session_scope)
        )

    # Profile settings first, agent overrides second - the agent is the more
    # specific statement of intent. Under both, prompt caching, which a profile
    # can still turn off with `cache: false`.
    #
    # A setting the author never chose is absent from the dump rather than
    # present as `None`, which is what keeps this merge honest in both
    # directions: it cannot blank out a value the model profile set, and it
    # cannot send `temperature: null` to a reasoning model, which rejects the
    # parameter however it is spelled. See `ModelSettingsSpec`.
    #
    # Each fallback profile is merged the same way, with its own settings.
    chain = build_chain(model_spec, ModelSettings(**spec.model_settings.model_dump()))
    capabilities.extend(chain.capabilities())
    budget.serving_provider = lambda model: (
        None if (candidate := chain.serving(model)) is None else candidate.provider
    )

    if isinstance(model_spec, NativeModelSpec):
        capabilities.append(NativeContext())

    recorder.instruction_sources = [source.as_record() for source in instruction_sources]
    output_type, relaxed = _output_type(spec.output_schema)
    if relaxed:
        recorder.relaxed_output_schema = [
            {"path": keyword.path, "keyword": keyword.keyword, "note": keyword.note}
            for keyword in relaxed
        ]
        logger.warning(
            "output_schema_relaxed",
            extra={
                "agent_id": str(agent_id) if agent_id else None,
                "agent_version_id": str(agent_version_id) if agent_version_id else None,
                "run_id": str(run_id) if run_id else None,
                "schema_paths": [f"{keyword.path or '/'} {keyword.keyword}" for keyword in relaxed],
            },
        )

    agent = PydanticAgent[AgentDeps, AgentOutput](
        name=spec.name,
        model=chain.primary.model,
        model_settings=chain.model_settings,
        # Instructions are resolved on every run, including one continuing a
        # stored model history from an older published version.
        instructions=(spec.instructions or "")
        if voice is None
        else voice_instructions(spec.instructions, voice),
        # The answer first - text, or the spec's object - then
        # `DeferredToolRequests`, which is not a shape the model can choose: it
        # is what the run ends with when the approval gate parks a call.
        output_type=output_type,
        retries={"output": OUTPUT_RETRIES},
        capabilities=capabilities,
        # Undeferred in a call: tools are fixed at connect, and a deferred one is rejected.
        toolsets=(
            served_toolsets
            if voice is not None
            else _defer_for_tool_search(configured, served_toolsets, bindings=bindings)
        ),
    )

    # Enforce the audience at the exporter too, including direct builds.
    if deps.source_room_ids:
        spec = without_trace_content(spec)
    project_url = _instrument(agent, spec, secrets or {}, agent_id=agent_id)

    return BuiltAgent(
        agent=agent,
        deps=deps,
        ledger=ledger,
        budget=budget,
        context=gauge,
        reminder_state=reminder_state,
        capabilities=configured,
        recorder=recorder,
        model_label=model_spec.label,
        approval_required_tools=approval_required,
        usage_limits=UsageLimits(
            request_limit=spec.max_steps or DEFAULT_MAX_STEPS,
            tool_calls_limit=(spec.max_steps or DEFAULT_MAX_STEPS)
            if isinstance(model_spec, NativeModelSpec)
            else None,
        ),
        repairs=repairs,
        logfire_project_url=project_url,
    )


def _remote_delegates(resources: Mapping[str, Any] | None) -> frozenset[str]:
    """The delegates of the run's delegation tree at this level that are remote agents."""
    runtime = (resources or {}).get(SUBAGENT_RUNTIME_RESOURCE)
    return runtime.remote_names if isinstance(runtime, SubagentRuntime) else frozenset()


def _reviewers(
    spec: AgentSpec,
    models: Mapping[UUID, ModelRequestSpec],
    recorder: RunRecorder,
    session_key: UUID | None,
    session_scope: tuple[str, ...],
) -> list[RunReviewer]:
    """The spec's run reviewers, each on the model the runner resolved for it (#2106).

    A reviewer still a draft - no model or nothing to look for - or whose model did
    not resolve is left out with a warning rather than failing the run it was meant
    to watch. Its window is held to what its own model can read, with room left for
    its instructions and its answer, so a cheap model's smaller context does not
    turn every review into a refused request.

    Its corrections pass through the agent's input guardrail before they reach the
    model, as a person's mid-run words do: past the first request the input edge no
    longer looks, and a reviewer quotes the run it read.
    """
    screen = _input_screen(spec)
    reviewers: list[RunReviewer] = []
    for reviewer in spec.reviewers:
        model = None if reviewer.model_profile_id is None else models.get(reviewer.model_profile_id)
        if model is None or not reviewer.instructions.strip():
            logger.warning(
                "Run reviewer %s is incomplete or unresolved; not reviewing", reviewer.name
            )
            continue
        window = reviewer.window
        if model.context_length:
            window = max(1_000, min(window, model.context_length * 3 // 4))
        reviewers.append(
            RunReviewer(
                name=reviewer.name,
                model=(
                    model
                    if session_key is None
                    else replace(
                        model,
                        provider_session=provider_session(
                            session_key, *session_scope, "reviewer", reviewer.name
                        ),
                    )
                ).build(),
                model_settings=ModelSettings(**model.params),
                instructions=reviewer.instructions,
                every=reviewer.every,
                window=window,
                recorder=recorder,
                screen=screen,
            )
        )
    return reviewers


def _within_reach(binding: CapabilityBinding, rules: OrganizationRules) -> CapabilityBinding:
    """The binding, with a tool a rule is about kept out of the model provider's hands.

    What the provider runs on its own side never reaches the gate, so the rule could be
    neither asked nor applied. An author's own approval on such a tool is refused at
    publish instead; here the agent may be published already, and it keeps working.
    """
    declared = capability_def(binding.capability_id).provider_executed
    source = ToolSource("capability", capability_id=binding.capability_id)
    if declared is None or not any(
        rules.covers(RuleTarget(source, tool)) for tool in declared.tools
    ):
        return binding
    return kept_local(binding)


def _tool_call_judge(
    spec: AgentSpec,
    models: Mapping[UUID, ModelRequestSpec],
    session_key: UUID | None,
    session_scope: tuple[str, ...],
    *,
    asking: frozenset[str],
    rules: OrganizationRules | None,
) -> list[PreGateJudge]:
    """The spec's tool-call judge, on the model the runner resolved for it.

    Left out with a warning when it is still a draft - no model or no question - or
    its model did not resolve: every call then goes to the gate as it would without
    one.
    """
    judge = spec.tool_call_judge
    if judge is None:
        return []
    model = None if judge.model_profile_id is None else models.get(judge.model_profile_id)
    if model is None or not judge.question.strip():
        logger.warning(
            "Tool-call judge %s is incomplete or unresolved; no call is judged", judge.name
        )
        return []
    if session_key is not None:
        model = replace(
            model,
            provider_session=provider_session(
                session_key, *session_scope, "tool_call_judge", judge.name
            ),
        )
    known_tools = capability_tools(spec)
    question_tool = f"capability:{ASK_USER_CAPABILITY_ID}.{ASK_USER_TOOL}"
    questions = frozenset(
        name for name, tool in known_tools.items() if tool.tool_id == question_tool
    )
    return [
        PreGateJudge(
            name=judge.name,
            model=model.build(),
            model_settings=ModelSettings(**model.params),
            question=judge.question,
            tools=None if judge.tools is None else frozenset(judge.tools),
            include_conversation=judge.include_conversation,
            known_tools=known_tools,
            asking_tool_names=asking | questions,
            tool_ids=approval_tool_ids(spec),
            rules=rules,
        )
    ]


def _approval_reviewer(
    spec: AgentSpec,
    models: Mapping[UUID, ModelRequestSpec],
    session_key: UUID | None,
    session_scope: tuple[str, ...],
) -> list[ChannelApprovalReviewer]:
    """The spec's approval reviewer, on the model the runner resolved for it.

    Left out with a warning when it is still a draft - no model, no question or no
    tools - or its model did not resolve: every gated call then waits for a person,
    which is what an agent without one does.
    """
    reviewer = spec.approval_reviewer
    if reviewer is None:
        return []
    model = None if reviewer.model_profile_id is None else models.get(reviewer.model_profile_id)
    if model is None or not reviewer.question.strip() or not reviewer.tools:
        logger.warning(
            "Approval reviewer %s is incomplete or unresolved; every call waits for a person",
            reviewer.name,
        )
        return []
    if session_key is not None:
        model = replace(
            model,
            provider_session=provider_session(
                session_key, *session_scope, "approval_reviewer", reviewer.name
            ),
        )
    return [
        ChannelApprovalReviewer(
            name=reviewer.name,
            model=model.build(),
            model_settings=ModelSettings(**model.params),
            question=reviewer.question,
            tools=frozenset(reviewer.tools),
            include_conversation=reviewer.include_conversation,
        )
    ]


def _input_screen(spec: AgentSpec) -> Callable[[str], GuardrailResult] | None:
    for binding in spec.capabilities:
        if binding.id == "guardrails" and binding.enabled:
            return input_screen(GuardrailsConfig.model_validate(binding.config))
    return None


def redacts_question_secrets(spec: AgentSpec) -> bool:
    """Whether this agent's guardrail clears secrets from what a person writes to it.

    True when its `guardrails` binding is on with `redact_secrets_in`. A person's turn,
    an answer to the agent's question and a decision's note are then stored, shown
    and sent cleared of credentials; without it they are kept as they were written.
    """
    return any(
        binding.id == "guardrails"
        and binding.enabled
        and GuardrailsConfig.model_validate(binding.config).redact_secrets_in
        for binding in spec.capabilities
    )


def _defer_for_tool_search(
    configured: list[AbstractCapability[Any]],
    extra_toolsets: list[AbstractToolset[Any]],
    *,
    bindings: list[CapabilityBinding],
) -> list[AbstractToolset[Any]]:
    """Pair configured function-tool and MCP deferral with the agent's search.

    Select registered tools by their binding's effective names: a composed
    capability's tools may carry anonymous child ids generated per run.
    Surface-added tools stay visible; realtime bypasses this pairing altogether.
    """
    for capability in configured:
        if isinstance(capability, ConfiguredToolSearch):
            configured_ids = {item.id for item in configured}
            capability.capability_tool_names = frozenset(
                tool.name
                for binding in bindings
                if binding.enabled
                and binding.capability_id in configured_ids
                and binding.capability_id not in capability.exclude_capabilities
                for tool in capability_def(binding.capability_id).effective_tools(
                    binding.tool_overrides
                )
            )
            return [capability.defer_toolset(toolset) for toolset in extra_toolsets]
    return extra_toolsets


def _as_decimal(value: float) -> Decimal:
    """Convert a spec's float budget to Decimal for exact accumulation.

    Money accumulated as float drifts; the spec uses float because JSON has no
    decimal type, and this is the boundary where that ends. Via `str` rather
    than `Decimal(value)`, which would carry the binary approximation across
    intact - 0.1 becoming 0.1000000000000000055511151231257827.
    """
    return Decimal(str(value))


def _spend_limits(
    spec: AgentSpec,
    *,
    agent_period_spend: PeriodSpendLookup | None,
    org_period_spend: PeriodSpendLookup | None,
    org_monthly_budget_usd: Decimal | None,
    run_limit_usd: Decimal | None = None,
    group_limits: Sequence[SpendLimit] = (),
    agent_hour_spend: PeriodSpendLookup | None = None,
) -> list[SpendLimit]:
    """Every ceiling this run is under, narrowest first.

    The agent's monthly cap and the organization's are two entries rather than
    `min()` of the two, because they meter different spend: one agent's month
    and the whole organization's. Taking the tighter of two numbers only says
    something when both count the same thing, and the previous version of this
    function did it against a single organization-wide total - which turned
    `AgentSpec.budget.monthly_usd` into "stop this agent once *anyone* has
    spent X" and refused an agent that had spent nothing all month.

    Keeping them separate loses nothing the collapse provided. An agent still
    cannot loosen the organization's ceiling: the organization's entry is present
    at its own number whatever the spec asks for, and an agent's spend is part of
    the organization's, so a $100 agent under a $10 organization is still stopped
    at $10. It gains the case the collapse got wrong - a $5 agent under a $50
    ceiling now binds when *it* has spent $5, not when its neighbours have - and
    the refusal names the cap that actually bound instead of inferring it from
    which of two numbers was smaller.

    Order is narrowest first so a run under both exhausted ceilings reports
    the one nearest the person reading it. The organization's is deliberately
    last: it is the one an agent's author cannot raise, and hearing about it
    first would send them to somebody else for a limit they could have fixed
    themselves. A department's caps sit between the two: an author cannot
    raise one either, but it binds fewer people than the organization's.
    """
    limits: list[SpendLimit] = []
    # This run's own ceiling, the narrowest of all: no lookup, so it meters
    # only what this run has spent.
    if run_limit_usd is not None:
        limits.append(SpendLimit(scope=BudgetScope.RUN, limit_usd=run_limit_usd))
    if spec.budget is not None and spec.budget.monthly_usd is not None:
        # Narrower than the month it is a share of: a routine looping on a costly
        # tool stops after an hour's share rather than the whole month (#3959).
        if agent_hour_spend is not None:
            limits.append(
                SpendLimit(
                    scope=BudgetScope.HOUR,
                    limit_usd=_as_decimal(spec.budget.monthly_usd)
                    * _as_decimal(spec.budget.hourly_percent)
                    / 100,
                    period_spend=agent_hour_spend,
                    # A run that parked last hour brings that hour's spend back with
                    # it; only what it books in this hour is this hour's (#3959 review).
                    period_start=hour_start,
                )
            )
        limits.append(
            SpendLimit(
                scope=BudgetScope.AGENT,
                limit_usd=_as_decimal(spec.budget.monthly_usd),
                period_spend=agent_period_spend,
            )
        )
    limits.extend(group_limits)
    if org_monthly_budget_usd is not None:
        limits.append(
            SpendLimit(
                scope=BudgetScope.ORGANIZATION,
                limit_usd=org_monthly_budget_usd,
                period_spend=org_period_spend,
            )
        )
    return limits


def _output_type(
    schema: dict[str, Any] | None,
) -> tuple[OutputSpec[AgentOutput], tuple[RelaxedKeyword, ...]]:
    """Text, or an object of `schema`, and what of `schema` cannot be enforced.

    A schema a strict grammar can express is left unmarked, so Pydantic AI picks
    the output mode per request: a call to the forced `answer` tool, or - where
    forcing that call would stop the model thinking, as on every Claude model
    that thinks by default, directly, on Bedrock or through OpenRouter - the
    provider's native JSON schema output. Pinned to a tool, such a model is
    offered `answer` unforced, may end its turn in prose, and spends the output
    retries on it; Bedrock refuses the request outright.

    Any other schema is pinned to a non-strict tool: Anthropic compiles a strict
    tool into a grammar and rejects the whole request over a node it cannot
    express, and its native output, always strict, would drop such a node from
    the schema it enforces. A thinking model may answer one of these in prose
    and be sent back for the tool call. The schema is enforced either way:
    `StructuredDict(validate=True)` sends a misshapen answer back with every
    problem it found.

    A version published before the validator's limits were refused at publish
    runs on `runnable_output_schema`'s copy, without the keywords returned here.
    """
    if schema is None:
        return [str, DeferredToolRequests], ()
    # StructuredDict writes its name and description into the dict it is given. The
    # spec's own schema is what a parked run's history provenance digests, so it
    # must reach the resume byte for byte as it was when the run paused; the
    # runnable schema is a copy.
    runnable, relaxed = runnable_output_schema(schema)
    answer = StructuredDict(
        runnable, name="answer", description="The answer, in the shape asked for", validate=True
    )
    if _grammar_expresses(schema):
        return [answer, DeferredToolRequests], relaxed
    return [ToolOutput(answer, strict=False), DeferredToolRequests], relaxed


_TYPED = frozenset({"type", "$ref", "enum", "const", "anyOf", "oneOf", "allOf"})
_GRAMMAR_KEYS = frozenset(
    {
        "type",
        "$ref",
        "enum",
        "const",
        "anyOf",
        "oneOf",
        "allOf",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "prefixItems",
        "$defs",
        "minItems",
        "title",
        "description",
        "default",
        "examples",
        "deprecated",
        "readOnly",
        "writeOnly",
        "$schema",
        "$id",
        "$anchor",
        "$comment",
    }
)


def _grammar_expresses(node: object) -> bool:
    """Whether a provider's strict-mode grammar accepts `node` and every schema under it.

    It cannot express a free JSON value (`{}`, no type at all), numeric or length
    bounds, or `minItems` above one. Unknown keywords take the locally validated
    non-strict path rather than hiding an unvisited child schema.
    """
    if not isinstance(node, dict):
        # Draft-07 tuple-form items are outside the strict compatibility contract.
        return node is not True and not isinstance(node, list)
    if not _TYPED & node.keys() or node.keys() - _GRAMMAR_KEYS or node.get("minItems", 0) > 1:
        return False
    declared = node.get("type")
    array = declared == "array" or (isinstance(declared, list) and "array" in declared)
    object_ = declared == "object" or (isinstance(declared, list) and "object" in declared)
    children: list[object] = [
        *node.get("properties", {}).values(),
        *node.get("$defs", {}).values(),
        *node.get("prefixItems", []),
        *node.get("anyOf", []),
        *node.get("oneOf", []),
        *node.get("allOf", []),
        node.get("items", True) if array or "items" in node or "prefixItems" in node else None,
        node.get("additionalProperties", True)
        if object_ or "properties" in node or "additionalProperties" in node
        else None,
    ]
    return all(_grammar_expresses(child) for child in children)


def without_trace_content(spec: AgentSpec) -> AgentSpec:
    """Keep the chosen exporter, but never send room content to its readers."""
    if spec.trace_content == "none":
        return spec
    route = spec.observability or ObservabilitySpec()
    return spec.model_copy(update={"observability": route.model_copy(update={"content": "none"})})


def _instrument(
    agent: PydanticAgent[AgentDeps, AgentOutput],
    spec: AgentSpec,
    secrets: Mapping[UUID, StorableSecret],
    *,
    agent_id: UUID | None,
) -> str | None:
    """Return the project URL for the exporter selected at build time.

    Send this agent's traces to its own Logfire project, if it asked for one.

    Silent when the spec says nothing, which is every agent by default: the
    deployment's own Logfire configuration already receives the run.

    A configured block whose token is missing is *not* an error here. The secret
    may have been deleted after publish, and the choice is between an agent that
    runs untraced and an agent that does not run - publishing is where a missing
    secret is refused, and a run is far too late.

    `content="none"` is enforced even when no per-agent exporter attaches. The
    deployment instruments Pydantic AI globally with content on, so an agent that
    asked for no content but has no token - or whose token has gone, or whose
    traces the environment routes - would otherwise leak its prompts to the
    operator's project through that global default. `suppress_content` pins it to
    a content-free instrumentation instead.
    """
    observability = spec.observability
    want_content = spec.trace_content != "none"
    attached = False
    if observability is not None and observability.token_secret_id is not None:
        secret = secrets.get(observability.token_secret_id)
        if isinstance(secret, ApiKeySecret):
            attached = instrument_agent(
                agent,
                token=secret.api_key.get_secret_value(),
                service_name=observability.service_name or spec.name,
                environment=observability.environment,
                include_content=want_content,
            )
        else:
            logger.warning(
                "agent_logfire_token_unavailable",
                extra={"agent_id": str(agent_id) if agent_id else None},
            )

    if attached and observability is not None:
        organization, project = observability.organization, observability.project
    else:
        if not want_content:
            suppress_content(agent)
        organization, project = settings.LOGFIRE_ORGANIZATION, settings.LOGFIRE_PROJECT
    if not organization or not project:
        return None
    return f"{settings.LOGFIRE_BASE_URL.rstrip('/')}/{organization}/{project}"
