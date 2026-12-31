"""Running a published agent, and recording what it cost.

Every surface - the playground, a Slack mention, the public API - goes through
here. That is deliberate: if each surface assembled its own agent, budgets and
run history would hold whatever each one remembered to record, and the first
surface someone added in a hurry would be the one with no limits.

The service owns the run lifecycle:

    resolve version -> resolve model -> build -> execute -> record cost

The cost row is written in a `finally` block. A run that crashed still spent
money, and a budget that only counts successful runs is not a budget.

The same reasoning is why the *limits* are resolved here too, not handed in.
A run is under exactly two caps - the agent's own monthly limit and the
organization's - and each is a
:class:`~app.agents.capabilities.budget.SpendLimit` carrying the lookup that
meters *its* spend: `agent.id` for the agent, `ctx.organization_id` for the
organization. Neither is collapsed into the other, because the tighter of two
numbers means nothing when the numbers count different things; whichever binds
first stops the run and names itself.

A run can also stop without an answer. When the approval gate parks a
side-effecting tool call, the run is recorded as `awaiting_approval` with
everything it needs to continue stored on the row, and :meth:`~AgentRunnerService.resume`
picks it up once a person has decided - in another process, possibly the next
day. Holding the coroutine open instead would cost a task and a connection per
pending decision, for however long the approver takes to look.

That stored position is a **tree**, because a delegate that stops for a person
stops the whole run: the delegate suspends on its gated tool, the parent suspends
on the `task` call that delegated to it, and so on up to the run somebody
started. Each level keeps its own conversation and its own parked calls
(:class:`PausedRunState`), and the resume walks it - continuing the delegate where
it stopped instead of delegating again. That is not an optimisation. The approval
a person granted names the *delegate's* tool call while the replayed parent
presents its own, so a re-run delegation is handed a verdict it never asks about
and the model is free to call something else: what a reviewer approved would not
be what executes, with nothing raising.

A run may also delegate, and that is the third thing this module owns. A
delegate is a row, its pinned version is a row, and its collections, skills and
secrets are rows - so the whole delegation tree is resolved *here*, before the
run starts, and handed to the delegation capability as
:class:`~app.agents.subagent_runtime.SubagentRuntime`. The capability holds no
session and the request's `AsyncSession` is not concurrency-safe, so a
delegation that had to fetch anything would be a query on a shared session in
the middle of a tool call. What is left at run time is a closure that builds an
agent already resolved, and a recorder that writes one row.
"""

import asyncio
import hashlib
import json
import logging
from collections import Counter, defaultdict
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai import ToolReturn
from pydantic_ai.agent import AgentRealtime
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelResponse,
    ToolCallPart,
    UserContent,
)
from pydantic_ai.realtime import (
    RealtimeModel,
    RealtimeModelSettings,
    RealtimeProviderSession,
    RealtimeSession,
    WebRTCAnswer,
)
from pydantic_ai.run import AgentRun as AgentIteration
from pydantic_ai.run import AgentRunResult
from pydantic_ai.tools import (
    DeferredToolRequests,
    DeferredToolResults,
    ToolApproved,
    ToolUIVisibility,
)
from pydantic_ai.toolsets import AbstractToolset
from pydantic_ai.usage import RunUsage, UsageLimits
from pydantic_ai.workspaces import Workspace, WorkspaceUnavailableError
from pydantic_ai_harness import WrapUpAtLimits
from pydantic_ai_harness.ask_user import DECLINED, ask_user_result
from pydantic_ai_harness.ask_user import TOOL_NAME as ASK_USER_TOOL
from pydantic_ai_harness.guardrails import GuardrailResult
from pydantic_ai_harness.wrap_up_at_limits import wrapped_up_by
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import prompt_variables
from app.agents.a2a_delegate import a2a_delegate, held_a2a_delegate
from app.agents.approval import NOBODY_WAITS
from app.agents.ask_user import (
    QUESTION_DEFERRED_KIND,
    QuestionItem,
    answers_to_response,
    cleared_response,
    clearing,
    park_the_question,
    question_request,
    wire_questions,
)
from app.agents.audience import (
    RunAudience,
    acting_for_no_person,
    acting_impersonated,
    derive_audience,
    quoting,
    run_person_for,
)
from app.agents.cache_watch import tally
from app.agents.capabilities import get as capability_def
from app.agents.capabilities.approval import (
    ApprovalDecision,
    ApprovalGranted,
    ApprovalMode,
    ApprovalPending,
    ApprovalRejected,
    ApprovalRequest,
)
from app.agents.capabilities.browser_use import (
    BROWSER_CAPABILITY_ID,
    BROWSER_STEP_MODEL_RESOURCE,
    RUN_TIME_ZONE_RESOURCE,
    WebBrowserConfig,
)
from app.agents.capabilities.budget import (
    BudgetExceeded,
    BudgetGuard,
    BudgetScope,
    PeriodSpendLookup,
    SpendEntry,
    SpendLimit,
    guarded_by,
    metered_by,
    usd,
)
from app.agents.capabilities.channel_tools import (
    CHANNEL_DIRECTORY_RESOURCE,
    CHANNEL_TOOLS_CAPABILITY_ID,
    ChannelDestination,
    ChannelDirectory,
)
from app.agents.capabilities.coding_agent import (
    CODING_AGENT_ID,
    LOCAL_CODING_PREFERENCES,
    CodingAgentConfig,
    CodingPreferences,
)
from app.agents.capabilities.completion_check import (
    COMPLETION_CHECK_CAPABILITY_ID,
    COMPLETION_CHECKED_SURFACES,
    CompletionCheckConfig,
    completion_check_parts,
    judge_model_settings,
)
from app.agents.capabilities.context import (
    CONTEXT_BODIES_RESOURCE,
    CONTEXT_FILES_RESOURCE,
    ContextBody,
    context_config,
)
from app.agents.capabilities.drafts._spec import draft_tool_names
from app.agents.capabilities.guardrails import (
    GuardrailBlocked,
    GuardrailsConfig,
    ScreenedStream,
    input_screen,
    output_screen,
)
from app.agents.capabilities.knowledge import KNOWLEDGE_SEARCH_LOG_RESOURCE, KnowledgeSearchLog
from app.agents.capabilities.media import offloaded_history
from app.agents.capabilities.mirage import (
    MIRAGE_CAPABILITY_ID,
    MIRAGE_MOUNTS_RESOURCE,
    MirageConfig,
)
from app.agents.capabilities.planning import (
    PLANNING_STORE_RESOURCE,
    dump_plan,
    new_plan_store,
    open_plan_store,
    put_down,
    still_open,
)
from app.agents.capabilities.run_limits import RUN_LIMITS_CAPABILITY_ID
from app.agents.capabilities.sandbox import (
    SHARED_SCOPES,
    WORKSPACE_RESOURCE,
    WORKSPACE_SHARED_RESOURCE,
    SandboxConfig,
    WorkspaceIdentity,
)
from app.agents.capabilities.sandbox._identity import SessionScope
from app.agents.capabilities.sandbox._project import PROJECT_WORKSPACE_RESOURCE
from app.agents.capabilities.sandbox._recording import RecordingWorkspace
from app.agents.capabilities.sandbox._stale import StaleFilesPort, StaleProjectFiles
from app.agents.capabilities.skills import (
    SKILL_BODIES_RESOURCE,
    SKILL_USE_LOG_RESOURCE,
    SkillBody,
    SkillUseLog,
    served_skills,
    tool_identities,
)
from app.agents.capabilities.subagents import ActingDelegate, SubagentsConfig, acting_delegate
from app.agents.capabilities.tool_output_limits import SPILL_LOG_RESOURCE
from app.agents.chat_presentation import with_chat_presentation
from app.agents.code_checkpoint import CodeCheckpoint
from app.agents.computer_on_use import ComputerAccessCallback, RequestComputerOnUse
from app.agents.connect_on_use import (
    ConnectionCallback,
    ConnectionRequest,
    ConnectOnUse,
    PendingService,
    ServiceAccessStatus,
    UnavailableServices,
)
from app.agents.deps import AgentDeps, AskUserCallback, CompactionSink, QuestionsCallback
from app.agents.ephemeral_media import dump_messages
from app.agents.factory import (
    AgentOutput,
    BuiltAgent,
    answer_text,
    build_agent,
    redacts_question_secrets,
    without_trace_content,
)
from app.agents.failures import run_failure_summary
from app.agents.hand_off import CallWorker, HandOffSpend
from app.agents.instruction_authority import (
    STANDING_TEXTS_RESOURCE,
    TURN_NOTICES_RESOURCE,
    StandingText,
)
from app.agents.isolation import (
    CallRow,
    RunIsolation,
    RunKnowledge,
    ToolClass,
    ToolRecording,
    capability_tools,
    recorded_calls,
)
from app.agents.loop_guard import ToolLoopStopped
from app.agents.manifest import RunRecorder, as_payload, carried_over, fit
from app.agents.mcp import (
    PLATFORM_MCP_PREFIX,
    AuthorityChecked,
    McpSourceIdentity,
    unreachable_briefing,
)
from app.agents.mcp_apps import McpAppRecord
from app.agents.member_assertion import MemberSource
from app.agents.model_context import ModelContextCheck, checking_model_context
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.native_model_spec import NATIVE_RUNTIME_LABELS, NativeModelSpec
from app.agents.observability import current_trace_id, current_traceparent, run_span
from app.agents.person_briefing import Person, person_briefing
from app.agents.room_poll import RoomPollTool
from app.agents.room_reader import RoomReader
from app.agents.routine_actions import RoutineToolCheck
from app.agents.routine_authority import RoutineCheck, guard_for
from app.agents.run_counts import (
    RUN_COUNTS_RESOURCE,
    CarriedRunCounts,
    LiveRunCounts,
    carried_usage,
    forces_final_answer,
)
from app.agents.runtime_questions import RuntimeQuestionsCallback
from app.agents.spec import (
    AgentSpec,
    ApprovalReviewerSpec,
    BudgetSpec,
    CapabilityBindingSpec,
    ExternalAgentRef,
    McpServerRef,
    ObservabilitySpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
    RunReviewerSpec,
    SkillBindingSpec,
    SpecialistSpec,
    SubagentRef,
    ToolCallJudgeSpec,
    TraceContent,
    trace_content_block,
)
from app.agents.steering import ChannelTurnStopped, SteeringInbox
from app.agents.subagent_events import SubagentEvent
from app.agents.subagent_runtime import (
    SUBAGENT_RUNTIME_RESOURCE,
    WRAP_UP_REASONS,
    DelegateWorkspace,
    DelegationOutcome,
    DelegationRecorder,
    DelegationSpend,
    DelegationStash,
    DelegationStatus,
    DynamicSpecialistBuilder,
    DynamicSpecialists,
    ParkedDelegation,
    RegisteredSpecialist,
    ResolvedSubagent,
    ResumedDelegation,
    SubagentRuntime,
)
from app.agents.system_agents import for_the_platform, refuse_system_agent, searches
from app.agents.tool_identity import ask_all_refused, hides_tools
from app.agents.tool_names import taken_tool_names
from app.agents.unanswered import NobodyAnswers
from app.agents.voice import VoiceOptions, handed_off, without_voice_unavailable
from app.agents.watch_sources import WatchReadReceipt, WatchSourceTools
from app.core.audit import current_impersonator, record_audit
from app.core.background import spawn_after_commit
from app.core.config import PRODUCT_NAME, settings
from app.core.currency import sum_usd
from app.core.exceptions import (
    AppException,
    ApprovedOutsideTheQueueError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    ModelCallFailedError,
    NoSpendingLimitError,
    NotFoundError,
    RunExecutionError,
    RunFailedError,
)
from app.core.logfire_setup import tracing_person
from app.core.memory_keys import room_owner_key
from app.core.permissions import Perm, Scope
from app.core.redaction import scrubbed
from app.core.run_stop import RunAbandoned, RunStopped
from app.core.secret_kinds import ApiKeySecret, StorableSecret
from app.core.tool_identity import ToolIdentity
from app.core.update_gate import require_admission
from app.db.locks import LockScope, try_hold_subject
from app.db.models.agent import Agent, AgentKind, AgentStatus
from app.db.models.agent_environment import ConnectionKind
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_run import (
    CHANNEL_SURFACES,
    AgentRun,
    ApprovalDecidedVia,
    ApprovalStatus,
    PartialReason,
    PlatformWorkKind,
    RunOrder,
    RunStatus,
    RunSurface,
    winning_partial_reason,
)
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.credential import ModelProfile
from app.db.models.intercepted_tool_call import InterceptedToolCall
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.project import Project
from app.db.models.run_manifest import RunManifest
from app.db.models.skill import Skill
from app.db.session import get_db_context, get_independent_db_context, get_worker_db_context
from app.db.vector_tables import VectorScope
from app.repositories import (
    agent_environment_repo,
    agent_exposure_repo,
    agent_repo,
    agent_run_repo,
    agent_trigger_repo,
    channel_prompt_repo,
    chat_file_repo,
    conversation_repo,
    conversation_share_repo,
    external_agent_repo,
    group_repo,
    intercepted_tool_call_repo,
    knowledge_base_repo,
    knowledge_gap_repo,
    message_rating_repo,
    organization_repo,
    run_manifest_repo,
    skill_usage_repo,
    user_repo,
    voice_call_repo,
    watch_repo,
)
from app.repositories import task as task_repo
from app.repositories.agent_run import AgentSpendRow, RunFilters, RunsLeftOut
from app.repositories.voice_call import VoiceChain
from app.schemas.agent import ParkedCall, ParkedQuestion
from app.schemas.agent_run import ChatAskerRead, RunOriginRead
from app.schemas.conversation import (
    ChatPerson,
    HistoryCheckpointFrontier,
    HistoryProvenance,
    MessageRead,
)
from app.schemas.organization import OrganizationTextToSpeech
from app.schemas.project_context import ProjectExecutionTarget
from app.schemas.run_manifest import ManifestRequest
from app.schemas.user import WorkingHours
from app.services import change_feed
from app.services.agent_registry import (
    DEFAULT_GRANTED_SCOPES,
    DELEGATION_CAPABILITY_ID,
    AgentRegistryService,
    Candidate,
    delegation_binding,
    models_a_run_reaches,
)
from app.services.api_key import ApiKeyService, mint_for_run
from app.services.authz.approval_policy import (
    answers_for,
    described_for,
    may_approve,
    may_decide,
    runs_as_its_person,
)
from app.services.approvals import (
    ApprovalService,
    run_redacts_question_secrets,
    withhold,
)
from app.services.attachment_reading import turn_files
from app.services.attachments import (
    UPLOAD_DIR,
    AttachmentRouter,
    EarlierAttachments,
    find_earlier_attachments,
    restore_earlier_attachments,
)
from app.services.authz import Action, AuthorizationService, Principal, PrincipalService
from app.services.channel_link import mcp_servers_link
from app.services.channels.attachments import (
    ChannelFileBudget,
    channel_file_sender,
    files_written,
    workspace_snapshot,
)
from app.services.channels.base import OutgoingAttachment, channel_key
from app.services.channels.directory import restore_directory
from app.services.channels.formatting import (
    CHANNEL_BEHAVIOR,
    LINK_ACCOUNT_INSTRUCTION,
    STRANGER_CHANNEL_BEHAVIOR,
    ChannelReference,
    channel_author_references,
    for_stranger,
    house_style,
    runtime_context,
    screen_channel_reference,
)
from app.services.channels.handback import (
    STOPPED_NOTICE,
    ChatNotice,
    chat_destination,
)
from app.services.channels.handback import (
    for_the_run as notice_for_the_run,
)
from app.services.channels.handback_jobs import queue_notices
from app.services.channels.prompt_variables import CHANNEL_CONTEXT
from app.services.channels.prompt_variables import resolve as resolve_prompt_variables
from app.services.collection_access import readable_kb
from app.services.context import ContextService
from app.services.conversation import (
    ConversationService,
    check_history_snapshot,
    model_context_check,
)
from app.services.deployment_settings import DeploymentSettingsService
from app.services.device_hub import LocalTarget
from app.services.file_limits import check_chat_files
from app.services.mcp_catalog import get_entry as mcp_catalog_entry
from app.services.mcp_connection import (
    AccountNote,
    PersonalServiceGapKind,
    UnavailableBinding,
    UnavailablePersonalService,
    UnavailablePlatformServer,
    UnavailablePrefixCollision,
    UnavailableUnreachableServer,
    build_toolsets_for_agent,
    connect_personal_toolset,
)
from app.services.mcp_identity import McpIdentitySubject
from app.services.message_history import (
    ModelHistory,
    bounded_stored_history,
    without_standing_instructions,
)
from app.services.mirage_mounts import MirageMountService
from app.services.model_member import RunModelMember
from app.services.model_outputs import model_outputs, not_chat_refusal
from app.services.model_profile import ModelProfileService, reaches_a_sign_in
from app.services.notifications import NotificationService
from app.services.operator_plan import PlanGrant
from app.services.organization import OrganizationService
from app.services.organization_secret import OrganizationSecretService
from app.services.personal_model_key import PersonalModelKeyService
from app.services.personal_model_policy import (
    personal_delegate_problem,
    require_personal_model_run,
)
from app.services.authz.personal_policy import delegates_personal_mcp_for
from app.services.plan_coordinator import PlanConsent, PlanCoordinator
from app.services.project import ProjectService
from app.services.rag.filters import bind_collection, can_union
from app.services.rag.overlay import with_overlay
from app.services.reaction_groups import reactions_by_message
from app.services.room import RoomService, room_input_hidden
from app.services.room_activity import RoomActivityService
from app.services.room_reading import RoomReading
from app.services.routine_authority import MCP_SOURCES, RoutineAuthority
from app.services.routine_health import RoutineHealthService
from app.services.routine_sources import RoutineSourcesRequired
from app.services.run_heartbeat import run_heartbeat
from app.services.run_project_workspace import RunProjectWorkspace
from app.services.run_state import WITHHELD as WITHHELD_STATE
from app.services.run_state import RunStateService
from app.services.sandbox_workspace import (
    SANDBOX_CAPABILITY_ID,
    OpenWorkspace,
    SandboxWaitSink,
    SandboxWorkspaceService,
    WorkspaceFlushFailure,
    project_sandbox,
    sandbox_config,
)
from app.services.screened_replay import screen_history, screened_copy
from app.services.skill_proposal import SkillProposalService
from app.services.skill_workspace import SKILLS_ROOT, MaterialisedSkills, collect_changes
from app.services.skill_workspace import materialise as materialise_skills
from app.services.skills import SkillService, UnavailableReason, UnavailableSkill
from app.services.spend import (
    OrganizationSpend,
    budget_window,
    hour_start,
    month_start,
    organization_monthly_spend,
    organization_spend_breakdown,
    organization_spend_since,
)
from app.services.text_to_speech_settings import TextToSpeechSettingsService
from app.services.transcript import (
    STOPPED_TOOL_RESULT,
    RecordedToolCall,
    TranscriptService,
    run_messages,
    settled_apps_in,
    settled_calls_in,
    tool_calls_in,
    tool_result_text,
)
from app.services.watch_sources import constrain_sources, source_identity

if TYPE_CHECKING:
    from pydantic_ai_harness.planning import PlanStore

    from app.services.run_stream import RunFrames

logger = logging.getLogger(__name__)
_QUESTION_RESULT = TypeAdapter(dict[str, list[str]] | str)

#: Every candidate skill body of the run, whichever line each was written for. The
#: agent reads its own share as `SKILL_BODIES_RESOURCE`; each inline specialist takes
#: its share from this, since it may follow a line the agent does not.
RUN_SKILL_BODIES_RESOURCE = "run_skill_bodies"

#: The skills the run's inline specialists were resolved with, gathered as each is.
#: A published delegate's specialists are not the run's: the delegate records its own
#: run, and its resources start without this list.
SPECIALIST_SKILLS_RESOURCE = "specialist_skills"

_PREVIEW_CHARS = 80

_ORIGIN_KINDS: dict[
    str,
    Literal["grader", "improve", "knowledge_gaps", "test_questions", "key_drafts", "key_coverage"],
] = {
    AgentKind.JUDGE.value: "grader",
    AgentKind.IMPROVER.value: "improve",
    AgentKind.CLASSIFIER.value: "knowledge_gaps",
    AgentKind.DRAFTER.value: "knowledge_gaps",
    AgentKind.GENERATOR.value: "test_questions",
    AgentKind.EXTRACTOR.value: "key_drafts",
    AgentKind.COVERAGE.value: "key_coverage",
}


def _answers_of(call: ToolCall) -> list[CallRow]:
    """What a recorded row can answer: itself, or the calls its script made."""
    script = call.script_calls
    if script is not None and script["calls"] and not script["omitted"]:
        return [
            CallRow(
                tool_name=entry["tool_name"],
                args=entry["args"],
                result=entry["result"],
                failed=entry["outcome"] != "success",
            )
            for entry in script["calls"]
        ]
    if call.result is None:
        return []
    return [
        CallRow(
            tool_name=call.tool_name,
            args=call.args,
            result=call.result,
            omitted_script_calls=script["omitted"] if script is not None else 0,
        )
    ]


def _preview(text: str) -> str:
    """A question as one line of a list: whitespace folded, cut at 80 characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= _PREVIEW_CHARS else f"{flat[: _PREVIEW_CHARS - 1].rstrip()}…"


_DELEGATION_RUN_STATUS: Mapping[DelegationStatus, RunStatus] = {
    "completed": RunStatus.COMPLETED,
    "failed": RunStatus.FAILED,
    "cancelled": RunStatus.CANCELLED,
}
"""How a delegation's outcome is recorded as a run status.

Three of the six, and no fourth added for delegation: a delegated run ends the
same three ways any run ends, and a `delegated` status would answer "how did it
end" with "it was delegated". `parent_run_id` answers that.
"""


def _bound_forks(spec: AgentSpec) -> dict[UUID, UUID]:
    """The fork each skill a run reads is bound to, its inline specialists' included.

    The agent's own binding wins: a skill it reads itself from main is not credited to
    a fork one of its specialists reads.
    """
    delegation = _delegation_config(spec)
    forks = {
        binding.skill_id: binding.fork_id
        for specialist in ([] if delegation is None else delegation.inline)
        for binding in specialist.skill_bindings
        if binding.fork_id is not None and binding.skill_id not in spec.skill_ids
    }
    forks.update(
        (binding.skill_id, binding.fork_id)
        for binding in spec.skill_bindings
        if binding.fork_id is not None
    )
    return forks


def _delegation_config(spec: AgentSpec) -> SubagentsConfig | None:
    """This spec's delegation policy, or `None` if the agent does not delegate.

    The binding comes from `delegation_binding`, which publish validation reads
    too - including its rule that a *disabled* binding is not delegation. One
    reader, so the specialists, the depth cap and the shared capabilities cannot
    be found by publish and missed by the run. This adds only the validation,
    because the runner needs the fields and the validator needs the binding.

    An agent whose spec does not bind the capability is assembled exactly as it
    was before delegation existed: nothing new reaches `resources`.
    """
    binding = delegation_binding(spec)
    return None if binding is None else SubagentsConfig.model_validate(binding.config)


def _served(skills: list[Skill]) -> list[UUID]:
    """The versions these resolved skills serve.

    A skill an eval proposes to create has none. A candidate body for a stored skill
    is resolved as that skill, so its stored version is the one named.
    """
    return [skill.latest_version_id for skill in skills if skill.latest_version_id is not None]


def input_screen_for(spec: AgentSpec) -> Callable[[str], GuardrailResult] | None:
    """The input guardrail this spec's steers are screened with, or `None` without one."""
    for binding in spec.capabilities:
        if binding.id == "guardrails" and binding.enabled:
            return input_screen(GuardrailsConfig.model_validate(binding.config))
    return None


def _output_screen(spec: AgentSpec) -> ScreenedStream | None:
    """The stream screen this spec's output check runs, or `None` without one.

    Built from the spec's own guardrails binding - switched on, as the capability
    is built only then - so its delegates' streamed text is held to the rule its
    answer is (agenticos#2000).
    """
    for binding in spec.capabilities:
        if binding.id == "guardrails" and binding.enabled:
            return output_screen(GuardrailsConfig.model_validate(binding.config))
    return None


def _secret_addresses(spec: AgentSpec) -> dict[UUID, list[str]]:
    """Where each capability binding's configuration sends its key.

    Read from the same requirement publish checks, so a pairing that reached a
    spec without passing publish still sends nothing.
    """
    addresses: dict[UUID, list[str]] = {}
    for binding in spec.capabilities:
        if not binding.enabled or binding.secret_id is None:
            continue
        urls = capability_def(binding.id).secret_addresses(binding.config)
        if urls:
            addresses.setdefault(binding.secret_id, []).extend(urls)
    return addresses


def _secret_ids(spec: AgentSpec) -> list[UUID]:
    """Every secret this spec's build has to unseal.

    The capability bindings' credentials plus the observability token, which
    rides along because it is the same kind of reference resolved at the same
    moment - a second unsealing pass would be a second place for a tenant check
    to be missed.
    """
    ids = [binding.secret_id for binding in spec.capabilities if binding.secret_id]
    if spec.observability and spec.observability.token_secret_id:
        ids.append(spec.observability.token_secret_id)
    return ids


@dataclass(frozen=True)
class _TestConnections:
    """What the run's environment answers with test systems instead.

    Both maps are keyed by the id a spec names. A value of `None` is a binding
    whose test side was deleted: it is off in this environment, never answered
    by the production side.
    """

    mcp: Mapping[UUID, UUID | None] = field(default_factory=dict)
    secrets: Mapping[UUID, UUID | None] = field(default_factory=dict)


def _with_test_secrets(
    spec: AgentSpec, overrides: Mapping[UUID, UUID | None]
) -> tuple[AgentSpec, frozenset[str]]:
    """The spec with each overridden capability secret pointing at its test one,
    and the ids of the bindings that were swapped.

    Swapped on the spec rather than at unsealing, so the one resolver that
    yields plaintext stays the only one and the capability never learns it was
    handed a test key. The swapped bindings are named rather than recognised by
    their new secret afterwards: a binding that holds that test key in its own
    right was never swapped. A disabled binding builds nothing, so it is left
    alone - and never refused for a test key it would not use.

    Raises:
        BadRequestError: If an override's test secret was deleted. The
            capability cannot run without a key, and the production one is the
            key this environment exists to keep it away from.
    """
    capabilities: list[CapabilityBindingSpec] = []
    swapped: set[str] = set()
    for binding in spec.capabilities:
        if not binding.enabled or binding.secret_id is None or binding.secret_id not in overrides:
            capabilities.append(binding)
            continue
        test_id = overrides[binding.secret_id]
        if test_id is None:
            raise BadRequestError(
                message=(
                    f"The test key this environment uses for capability '{binding.id}' was "
                    "deleted. Choose another one in the environment, or remove the override."
                ),
                details={"capability_id": binding.id},
            )
        capabilities.append(binding.model_copy(update={"secret_id": test_id}))
        swapped.add(binding.id)
    if not swapped:
        return spec, frozenset()
    return spec.model_copy(update={"capabilities": capabilities}), frozenset(swapped)


def _computer_requirements(spec: AgentSpec) -> tuple[bool, bool]:
    from app.services.sandbox_workspace import sandbox_config

    config = sandbox_config(spec)
    return (
        config is not None and config.backend == "local",
        any(
            binding.id == CODING_AGENT_ID
            and binding.enabled
            and CodingAgentConfig.model_validate(binding.config).runs_on == "this_computer"
            for binding in spec.capabilities
        ),
    )


def _defer_computer_access(
    spec: AgentSpec,
    *,
    callback: ComputerAccessCallback | None,
    device_available: bool,
    coding_available: bool,
) -> tuple[AgentSpec, RequestComputerOnUse | None]:
    local_workspace, local_coding = _computer_requirements(spec)
    missing_workspace = local_workspace and not device_available
    missing_coding = local_coding and not coding_available
    if callback is None or not (missing_workspace or missing_coding):
        return spec, None
    return (
        _without_computer_tools(spec, sandbox_missing=missing_workspace),
        RequestComputerOnUse(request_access=callback, coding=missing_coding),
    )


def _coding_available(resources: Mapping[str, object]) -> bool:
    from app.services.device_hub import DeviceWorkspace

    workspace = resources.get(WORKSPACE_RESOURCE)
    return (
        isinstance(workspace, Workspace)
        and isinstance(workspace.backend, DeviceWorkspace)
        and workspace.backend.local_coding_allowed
    )


def _computer_resources(resources: Mapping[str, object]) -> dict[str, object]:
    from app.services.device_hub import DeviceWorkspace

    workspace = resources.get(WORKSPACE_RESOURCE)
    if not isinstance(workspace, Workspace) or not isinstance(workspace.backend, DeviceWorkspace):
        return {}
    return {
        key: resources[key]
        for key in (WORKSPACE_RESOURCE, WORKSPACE_SHARED_RESOURCE, SPILL_LOG_RESOURCE)
        if key in resources
    }


def _delegate_workspace(
    spec: AgentSpec,
    shared: list[CapabilityBindingSpec],
    delegation: _Delegation,
) -> DelegateWorkspace:
    """Which workspace a delegate with this effective spec runs in.

    The parent's only when `sandbox` was shared - `_with_shared` has put the
    parent's binding on `spec` then too, so the share list is what tells the two
    apart. A delegate binding `sandbox` of its own works in a fresh one, and one
    binding none in none.
    """
    if any(_computer_requirements(spec)):
        workspace = delegation.computer_resources.get(WORKSPACE_RESOURCE)
        if isinstance(workspace, Workspace):
            # A nested delegate may have a cloud-only immediate parent. Keep the
            # root run's device workspace and its execution identity together.
            return workspace
        if delegation.request_computer_access is not None:
            return "none"
    if any(binding.id == SANDBOX_CAPABILITY_ID for binding in shared):
        return "parent"
    if any(
        binding.id == SANDBOX_CAPABILITY_ID and binding.enabled for binding in spec.capabilities
    ):
        return "own"
    return "none"


def _with_shared(spec: AgentSpec, shared: list[CapabilityBindingSpec]) -> AgentSpec:
    """The delegate's spec, plus the capabilities its caller shares with it.

    Sharing is by binding, so the delegate gets the parent's configuration of
    that capability verbatim - the same connection, the same secret reference,
    the same tool overrides. Nothing is reconfigured. In practice this exists for
    `sandbox`: the parent's workspace backend travels with it (see
    :meth:`AgentRunnerService._delegate_resources`), so a researcher writes
    `/workspace/notes.md` and a writer reads it instead of opening a session of
    its own and finding it empty.

    A capability the delegate already binds itself is left alone. Its own
    configuration is the more specific statement of intent, and a spec carrying
    the same id twice would build one of the two with no indication which.
    """
    own = {binding.id for binding in spec.capabilities}
    inherited = [binding for binding in shared if binding.id not in own]
    return spec.model_copy(update={"capabilities": [*spec.capabilities, *inherited]})


def _without_delegation(spec: AgentSpec) -> AgentSpec:
    """The spec with delegation removed, for an agent at the end of the chain.

    Used where nesting stops - the depth bound, and every inline specialist,
    which does not delegate by construction. The capability is *removed* rather
    than left in place with nothing to delegate to: a tool that always answers
    "no delegates available" is a tool description the model reads and pays for
    on every turn of every run, and the first thing it does with one is try it.
    """
    return spec.model_copy(
        update={
            "capabilities": [
                binding for binding in spec.capabilities if binding.id != DELEGATION_CAPABILITY_ID
            ],
            "subagents": [],
        }
    )


def _refuse_duplicate_names(resolved: list[ResolvedSubagent]) -> None:
    """Refuse a tree where two delegates answer to one name.

    The name is what the parent's model addresses, and
    :meth:`~app.agents.subagent_runtime.SubagentRuntime.named` answers with the
    first match - so a specialist called `researcher` beside a delegate whose
    slug is `researcher` would silently run one where the author meant the other.
    Two *delegates* cannot collide: `AgentSpec` refuses two pins of one agent and
    `uq_agent_org_slug` refuses two agents with one slug. A specialist and a
    delegate can, because a specialist's name is free text in the parent's own
    config and nothing outside this run has ever seen it.

    Raises:
        BadRequestError: Naming the collision, before any tokens are spent.
    """
    counts = Counter(entry.name for entry in resolved)
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    if duplicates:
        raise BadRequestError(
            message="Two of this agent's delegates answer to the same name",
            details={"names": duplicates},
        )


class DynamicSpecialistFrame(BaseModel):
    """One specialist a level of the tree kept with `create_agent`, stored across a park.

    The library holds a `create_agent` registration in a registry it builds per
    *built* agent, and a resume is a fresh build - so without this a specialist kept
    before an approval park was gone after it, while the replayed transcript still
    said it had been created and `task` answered "unknown subagent" (agenticos#175).
    The four fields are the whole of what `create_agent` was given, which is exactly
    what a resume needs to build the specialist again on the run's shared budget.

    Where one of these is stored says which level kept it: the run's own agent's sit
    flat on `PausedRunState.dynamic_specialists`, and a nested delegate's hang off
    that delegate's :class:`DelegationFrame` the way its conversation does - which is
    what carries a nested delegate's specialist across a park too (agenticos#254). See
    :class:`app.agents.subagent_runtime.RegisteredSpecialist`.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="How the model addresses it in `task`")
    description: str = Field(description="What it is for, one line")
    instructions: str = Field(description="Its system prompt - the whole of its behaviour")
    model: str = Field(description="The organization model profile label it runs on")


class DelegationFrame(BaseModel):
    """A delegation the run parked inside, and where its delegate stopped.

    A parked run is a *tree*, because a delegate that stopped for a person stopped
    the whole run: the parent's `task` call parks too, and so does its parent's, up
    to the run somebody started. Storing only the top of that - which is what
    `paused_state` used to hold - makes the resume delegate again from nothing,
    with the granted approval keyed on a tool call the replayed run never asks
    about. The model is then free to call something else, so **what a reviewer
    approved is not what executes**, and nothing raises.

    `messages` empty means the delegate's place could not be kept - the library's
    message history is best-effort telemetry - and then this delegation is re-run
    from the start. The frame is still recorded, because the `task` call has to be
    answered on the replay whatever happens to the delegate: Pydantic AI refuses a
    resume that leaves a parked call without a result.

    The spend is carried whether the place was kept or not, and for a different
    reason: it is what the delegation has already cost, which is true of a
    delegation re-run from the start exactly as it is of one continued. Left out,
    the child run row written when the delegation ends holds only what the last
    turn spent - see :class:`app.agents.subagent_runtime.DelegationSpend`.

    `dynamic_specialists` is the same shape for `create_agent`: the specialists this
    delegate kept, so a nested `create_agent` survives the park its own delegate
    caused. It rides on the frame rather than on the flat run-level list because a
    nested delegate has its own registry, and a resume seeds each level's from its own
    key (agenticos#254).
    """

    model_config = ConfigDict(extra="forbid")

    tool_call_id: str = Field(
        description=(
            "The `task` call in the delegating agent's transcript. The replayed run "
            "presents the same call, which is what identifies this delegation"
        )
    )
    task_id: str = Field(description="The delegation library's own id for this delegation")
    parent_task_id: str | None = Field(
        default=None,
        description=(
            "The delegation this one was made inside, or null when the run's own "
            "agent made it. What nests the tree without guessing"
        ),
    )
    subagent: str = Field(description="The name the delegating agent's model addressed")
    agent_id: UUID | None = Field(
        default=None, description="The delegate's agent, or null for an inline specialist"
    )
    agent_version_id: UUID | None = Field(
        default=None, description="The version it was pinned to, or null for an inline specialist"
    )
    child_run_id: str | None = Field(
        default=None, description="Pydantic AI's run id for the suspended delegate run"
    )
    messages: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "The delegate's conversation as of the stop. Empty means its place "
            "could not be kept, and the delegation is re-run rather than continued"
        ),
    )
    cost_usd: Decimal = Field(
        default=Decimal(0),
        description=(
            "What this delegation had cost by the moment it stopped, so the turn "
            "that continues it records the whole of it and not only the tail"
        ),
    )
    input_tokens: int = Field(default=0, description="The same, in input tokens")
    output_tokens: int = Field(default=0, description="The same, in output tokens")
    cost_is_partial: bool = Field(
        default=False,
        description=(
            "Whether a request before the stop went unpriced, making `cost_usd` a "
            "floor. Carried because `cost_is_partial` on the child's run row is read "
            "per delegation now, so the turn that resumes cannot re-derive it"
        ),
    )
    billed_cost_usd: Decimal = Field(
        default=Decimal(0),
        description=(
            "What this delegation's row is owed by the stop - its own spend plus its "
            "inline specialists', which `cost_usd` above leaves out because that is "
            "the panel number. Equal to `cost_usd` for a delegate with no inline "
            "specialist below it; carried so a published delegate that parked with "
            "one resumes with its month intact (agenticos#228). Zero on an inline "
            "specialist's own frame - it bills to its ancestor's row, not its own"
        ),
    )
    billed_input_tokens: int = Field(default=0, description="The billed share, in input tokens")
    billed_output_tokens: int = Field(default=0, description="The billed share, in output tokens")
    billed_cache_read_tokens: int = Field(
        default=0, description="Of the billed input tokens, those read from the provider's cache"
    )
    billed_cache_write_tokens: int = Field(
        default=0, description="Of the billed input tokens, those written to the provider's cache"
    )
    billed_cost_is_partial: bool = Field(
        default=False,
        description="Whether the billed share went unpriced, making `billed_cost_usd` a floor",
    )
    started_at: datetime | None = Field(
        default=None,
        description=(
            "When this delegation's delegate first began, so the row written when it "
            "ends begins at its first segment rather than at the resume. The earliest "
            "start across every segment so far; null when none was ever stamped"
        ),
    )
    run_counts: CarriedRunCounts | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "What this delegate had counted when it stopped, so it goes on from its own "
            "limits. Null when its usage was not known, and for a frame written before this existed"
        ),
    )
    delegations: list[DelegationFrame] = Field(
        default_factory=list, description="Delegations this delegate had itself parked on"
    )
    dynamic_specialists: list[DynamicSpecialistFrame] = Field(
        default_factory=list,
        description=(
            "The specialists this delegate kept with `create_agent`, re-registered "
            "into its fresh registry on resume so a nested `create_agent` survives the "
            "park too. Empty for a delegate that kept none, and for one parked before "
            "this existed"
        ),
    )


class AdmittedAs(BaseModel):
    """The terms a run was admitted on, as the request stated them.

    Every field is such a fact, and what they have in common is the whole reason
    this is one model rather than loose fields: none is derivable from the run row,
    all are decided by the request, and all are read again when a parked run
    resumes. Another such fact belongs here rather than beside it.

    Every field but one defaults to the safe answer, because this is read back out
    of a JSONB column: a run parked before this existed loads as one that asked for
    nothing unusual, which is what it was. `public_origin` is the exception - its
    default `False` is not safe for a parked event-trigger run, whose input an
    outsider wrote - so a resume reads a stored row without the key as public on
    `RunSurface.SCHEDULE` (see `resume`).
    """

    model_config = ConfigDict(extra="forbid")
    model_profile_id: UUID | None = Field(
        default=None, exclude_if=lambda profile_id: profile_id is None
    )
    conversation_task_id: UUID | None = Field(
        default=None, exclude_if=lambda task_id: task_id is None
    )

    @model_validator(mode="before")
    @classmethod
    def _read_the_flag_under_its_old_name(cls, data: Any) -> Any:
        """Let a run parked as `private_to_user` resume as `acts_for_sender`.

        The field was renamed when whose account a binding speaks through became
        the binding's kind rather than a private-conversation substitution, and
        `extra="forbid"` would otherwise refuse every approval parked before that
        deploy - a run somebody is waiting on, failing to resume for a key
        nobody can edit. The old flag meant "one identified person, nobody
        else", which implies the new one; the new key wins where both appear.
        """
        if not isinstance(data, dict) or "private_to_user" not in data:
            return data
        migrated = {key: value for key, value in data.items() if key != "private_to_user"}
        migrated.setdefault("acts_for_sender", data["private_to_user"])
        return migrated

    local: LocalTarget | None = Field(
        default=None,
        description=(
            "Where on the person's own computer the chat asked this run to work "
            "(#2305), so a run resumed after an approval keeps working there."
        ),
    )
    project_execution_target: ProjectExecutionTarget | None = None
    approval_mode: ApprovalMode = Field(
        default=ApprovalMode.FOLLOW_AGENT,
        description=(
            "How much the session asked to be told about, whatever the spec says. "
            "`ASK_ALL` gates tools the spec leaves open, so a resume that took the "
            "default rebuilt without the wrapper and ran a call a reviewer had "
            "rejected (#1326)."
        ),
    )
    can_ask_questions: bool = Field(
        default=False,
        description="Whether the original surface could put questions to its person, preserved across HTTP continuations",
    )
    personal_mcp_key_id: UUID | None = Field(
        default=None,
        exclude_if=lambda key_id: key_id is None,
        description="Original credential for delegated personal MCP or member assertions; rechecked on resume",
    )
    acts_for_sender: bool = Field(
        default=False,
        description=(
            "Whether an identified person wrote the message this run answers. What "
            "decides if a personal MCP binding may speak through their own account, "
            "and unrecoverable from the row: `agent_runs` records `user_id`, but on "
            "a channel that is the binding's publisher when the sender is unlinked, "
            "and on an API key it is the key's holder (#1343)."
        ),
    )
    provenance_user_id: UUID | None = Field(
        default=None,
        exclude_if=lambda user_id: user_id is None,
        description="Original caller ID for the history fingerprint only. Grants no personal access.",
    )
    audience_user_id: UUID | None = Field(
        default=None,
        description=(
            "The person this run answers for, already resolved. Stored rather than "
            "re-derived because re-deriving needs the request that is gone: whether "
            "`user_id` was a real subject or a publisher standing in for an "
            "unidentified visitor, and whether the chat account was linked. A "
            "resume that re-derived it from the approver keyed the memory on their "
            "identity and wrote one person's notes under another (#788)."
        ),
    )
    audience_room_key: str | None = Field(
        default=None,
        description=(
            "The group chat this run answers in, or `None` for a one-to-one "
            "conversation. Unrecoverable from the row for the same reason: "
            "`agent_runs` records no chat type, so a resumed run read a direct "
            "message and a channel alike and would have lost the room's memory on "
            "the way back (#788)."
        ),
    )
    audience_writes_memory: bool = Field(
        default=True,
        description=(
            "Whether the run may write the memory it reads - false for an event "
            "trigger acting as its creator (#2027). Kept so a resume does not lift "
            "the restriction the fire was admitted under; true for a run parked "
            "before it existed, which is what every such run was."
        ),
    )
    audience_searches_conversations: bool = Field(
        default=True,
        description=(
            "Whether the run may search the person's past conversations - false for "
            "a trigger acting as its creator (#2027). Kept for the same reason."
        ),
    )
    audience_browses_signed_in: bool = Field(
        default=False,
        description=(
            "Whether the run's web browser may start signed in with the person's "
            "saved sign-ins (#2129). Kept so a resume released by an approver "
            "does not re-derive it from them; false for a run parked before it "
            "existed, which resumes signed out."
        ),
    )
    subject_is_publisher_fallback: bool = Field(
        default=False,
        description=(
            "Whether `user_id` is a publisher standing in for an unidentified "
            "visitor rather than a real subject. Kept so a resume does not lend "
            "the publisher's own MCP credentials to an anonymous guest, which the "
            "approver's context cannot tell it (#1469): `agent_runs.user_id` is the "
            "publisher either way. Defaults false, so a run parked before this was "
            "recorded resumes as it always did."
        ),
    )
    runs_as_agent: bool = Field(
        default=False,
        exclude_if=lambda flag: not flag,
        description=(
            "Whether the run acts as its agent with only its spec's grants and as no "
            "member. Kept so a resume approved by a member does not lend the run that "
            "member's id, role or credentials: the run row records no member either "
            "way. A run parked before this existed resumes as it always did."
        ),
    )
    public_origin: bool = Field(
        default=False,
        description=(
            "Whether an outsider supplied the input this run acts on - a webhook, a "
            "form, a channel message, an email or a repository event reached it - "
            "so that nobody answers for it even though it executes as a principal. "
            "Unrecoverable from the row, which records the principal either way, so "
            "a resume approved by a member would otherwise give the run a person. "
            "Defaults false, which is not the safe answer for a row parked before "
            "this existed: a resume treats a missing key on `RunSurface.SCHEDULE` as "
            "true, so a legacy event-trigger run comes back with no person - and a "
            "plain scheduled run parked across the deploy loses its creator as its "
            "person too, until it is run again. A legacy workflow run is caught by "
            "the dispatch it wakes inside, and a widget or embed run has no person "
            "under its fallback rule either way."
        ),
    )
    quotes_others: bool = Field(
        default=False,
        exclude_if=lambda flag: not flag,
        description=(
            "Whether the input quotes what other people wrote - an agent asked in a "
            "record's comment thread - so every platform write waits for the person "
            "and none of their own reads is offered. Kept so a resume holds the same "
            "line; a run parked before this existed resumes as it was admitted."
        ),
    )
    impersonated: bool = Field(
        default=False,
        description=(
            "Whether an administrator was impersonating the run's person when it "
            "started. Unrecoverable from the row, and the request that knew is gone "
            "on a resume, so it is stored with the terms: a tool that must not act "
            "under impersonation (automatic consent to a page's data) would "
            "otherwise act after the approval. Defaults false, which is what a "
            "run parked before this existed was."
        ),
    )


class PausedRunState(BaseModel):
    """What a parked run needs to pick up where it stopped.

    Stored on the run rather than on the approval because it describes the
    *run's* position, and a single step can park several calls at once.

    Every field but `messages` and `tool_call_ids` is optional with a default, and
    that is load-bearing rather than tidy: `extra="forbid"` is on this model, this
    is read back out of a JSONB column, and a run parked before delegation existed
    has to stay resumable. An older payload validates as a run that delegated
    nothing, which is what it was.
    """

    model_config = ConfigDict(extra="forbid")

    messages: list[dict[str, Any]] = Field(
        description="The conversation as of the parked call, in Pydantic AI's message format"
    )
    tool_call_ids: dict[str, str] = Field(
        description="Approval id -> the tool call it parked, so a decision can be replayed"
    )
    traceparent: str | None = Field(default=None, exclude_if=lambda value: value is None)
    guardrail_revision: int | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    history_provenance: HistoryProvenance | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    history_frontier: HistoryCheckpointFrontier | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    tool_identities: dict[str, ToolIdentity] = Field(default_factory=dict)
    code_checkpoints: dict[str, CodeCheckpoint] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    channel_destination: ChannelDestination | None = None
    chat_continuation_approval_id: UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The decision that queued this park's server-owned channel continuation",
    )
    key_decided_approval_id: UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "The key's decision that settled this park's last call on a run a person "
            "started; nothing continues it, so the stranded sweep ends it"
        ),
    )
    selected_project_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    stopped_plans: list[UUID] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Approved plans a step of which failed before the park; they cover "
        "nothing after it",
    )
    selected_project_generation: UUID | None = None
    selected_execution_target: ProjectExecutionTarget | None = None
    project_context_observed: bool = False
    project_delegation_pinned: bool = False
    channel_file_attempts: int = Field(default=0, ge=0, le=3)
    channel_context: str = ""
    channel_authors: dict[str, UUID] = Field(default_factory=dict)

    questions: list[str] = Field(
        default_factory=list,
        description=(
            "The run's own `ask_user_question` calls left unanswered, by tool call id "
            "(#2064). Answered from the person's reply on resume - or as declined, "
            "where the run parked on an approval in the same step"
        ),
    )
    question_results: dict[str, dict[str, list[str]] | str] = Field(
        default_factory=dict,
        exclude_if=lambda results: not results,
        description="Accepted question tool results, saved before a workflow continuation is queued",
    )
    delegated_approvals: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Approval id -> the delegation whose delegate asked for it. Absent "
            "means the run's own agent asked, which is every approval on a run "
            "that did not delegate"
        ),
    )
    delegations: list[DelegationFrame] = Field(
        default_factory=list, description="The delegations this run parked inside"
    )
    mirage_authorities: dict[str, str] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    discovered_delegates: dict[str, list[SubagentRef]] = Field(
        default_factory=dict,
        exclude_if=lambda pins: not pins,
        description="Interactive delegate version snapshots, keyed by ancestor path; unchanged on resume",
    )
    dynamic_specialists: list[DynamicSpecialistFrame] = Field(
        default_factory=list,
        description=(
            "The specialists the run's own agent kept with `create_agent`, so a "
            "park does not lose them. Empty for a run that kept none, and for one "
            "parked before this existed"
        ),
    )
    admitted_as: AdmittedAs = Field(
        default_factory=AdmittedAs,
        description=(
            "What the request that parked this run asked for, so the continuation "
            "is the same run rather than a default-mode one wearing its id"
        ),
    )
    run_limit_usd: Decimal | None = Field(
        default=None,
        description=(
            "The most this run may spend, when its caller set a ceiling of its own - "
            "an `agent.run` step's `max_cost_usd`. Restored on resume, so a run "
            "continued after an approval stays under it"
        ),
    )
    unpriced_usage_is_off_cap: bool = Field(
        default=False,
        exclude_if=lambda flag: not flag,
        description="Whether all unpriced usage was outside the dollar cap, as with remote A2A",
    )
    output_schema: dict[str, Any] | None = Field(
        default=None,
        description=(
            "The answer shape the run was asked for, when its caller replaced the "
            "agent's own - an `agent.run` step's. Restored on resume, so the answer "
            "that arrives after an approval has the shape the caller is waiting "
            "for. Null keeps the version's own `output_schema`"
        ),
    )
    plan: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "The planning capability's checklist as of the park, each entry a JSON "
            "`PlanItem`. Re-seeded into a fresh store on resume so a run that parked "
            "mid-plan does not resume with an empty checklist. Empty for a run "
            "without the capability, and for one parked before this existed"
        ),
    )
    run_counts: CarriedRunCounts | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "What the run had counted when it parked - steps, tool calls, tool budgets, "
            "the loop detector - so the continuation goes on from it instead of getting "
            "its limits back. Null for a run parked before this existed, which carried nothing"
        ),
    )
    generated_files: list[str] = Field(
        default_factory=list,
        description=(
            "The generated files this run's own tools stored before it parked, by leaf "
            "name. A file reaches `generate_video` as a starting image only if the run "
            "made it, and a resume builds fresh deps - so without this a clip approved "
            "after parking could not start from the picture drawn before it"
        ),
    )


@dataclass(frozen=True)
class ParkedStop:
    """A parked run a workflow's end stopped, whose audit entry is still to be written."""

    run_id: UUID
    organization_id: UUID
    previous_status: str


@dataclass(frozen=True)
class ParkedApproval:
    """One tool call waiting for a person, and everything its row will hold.

    Carries the `approvals` row id rather than the model's `tool_call_id`: the
    decision is recorded against that row, and it is the row the approvals queue
    and the notification email point at. A surface that invented its own
    identifier would be a second way to approve the same call.

    The id is allocated when the call is parked rather than by the database,
    because the row is not written until the run reaches its terminal write - see
    :meth:`ApprovalChannel.__call__`. This is the same shape, and the same reason,
    as :class:`RecordedDelegation`: a description the run collects while it runs
    and :meth:`AgentRunnerService._write_approvals` turns into rows once, off the
    shared session, when nothing is racing it.
    """

    approval_id: UUID
    tool_call_id: str
    """The model's own id for the call, so a surface can resolve the card it drew
    for it. Carried beside the row id rather than instead of it: one addresses the
    decision, the other addresses what is on screen."""

    tool_name: str
    tool_args: dict[str, Any]

    capability_tool_id: str | None = None
    """The stable id of the tool behind `tool_name`, which a binding may have
    renamed - see :attr:`app.agents.approval.ApprovalRequest.capability_tool_id`."""

    context: dict[str, str] | None = None
    """The arguments' ids as names, from the tool's describer - see
    :attr:`app.agents.approval.ApprovalRequest.describe`."""

    subagent: str | None = None
    """Which delegate asked, or `None` for the run's own agent."""

    account: str | None = None
    """Which account of an MCP service the call acts as, where its binding names one."""

    routine_consented_by: UUID | None = None
    tool_consented_by: UUID | None = None
    plan_approval_id: UUID | None = None
    """The approved plan that stood in for this call's click, with `tool_consented_by`
    naming the person who approved it (#3904)."""
    always_asks: bool = False
    """The tool requires a personal decision. See `ApprovalRequest.always_asks`."""
    gated_by_spec_alone: bool = False
    """Only the agent's tool policy parked it - see `ApprovalRequest.gated_by_spec_alone`."""
    platform_call: bool = False
    """One of the platform's own tools - see `ApprovalRequest.platform_call`."""
    own_account: bool = False
    """Acts through its person's own MCP account - see `ApprovalRequest.own_account`."""
    standing: bool = False
    """Whether this was granted by standing consent rather than parked.

    `ApprovalMode.APPROVE_ALL` or a scoped routine exception grants the call and
    records it anyway, so the row
    exists and says who consented: skipping it would make a waived run
    indistinguishable from an agent that was never gated, and the audit trail
    `docs/governance.md` describes would quietly become untrue (#925). The row is
    written `approved` rather than `pending`, and nothing about it is resumable -
    the run never stopped."""

    judged_by: str | None = None
    """The tool-call judge that refused this call, by its spec name, or `None`.

    Like `standing`, nothing waits on it, so its row is written `rejected` from the
    terminal write and survives a run that fails later; unlike it, no person decided."""

    reviewed_by: str | None = None
    """The in-run approval reviewer that approved this call, by its spec name, or `None`.

    Like `standing`, the call ran without stopping the run, so its row is written
    `approved` and survives a run that fails later; unlike it, no person decided."""

    subagent_agent_id: UUID | None = None
    """That delegate's own agent, or `None` for the run's own agent or an inline
    specialist, which has no agent of its own. Read from the delegation in flight
    when the call is parked and carried here, because the row that names it is
    written after the run ends, when the contextvar is long gone."""

    task_id: str | None = None
    """The delegation the ask came from, or `None` for the run's own agent.

    This is what splits one run's parked calls by the agent that made them, and it
    has to be split: Pydantic AI refuses a resume whose results name a call the
    replayed response does not contain, so a delegate's parked call handed to the
    parent's replay fails the whole continuation.
    """


def _reviewer_may_release(entry: ParkedApproval) -> bool:
    return entry.gated_by_spec_alone and not entry.always_asks


@dataclass
class ApprovalChannel:
    """A run's connection to the approval queue.

    Handed to the agent as `AgentDeps.request_approval`: the gate asks, this
    answers. A first ask parks the call and returns pending; a resumed run is
    built with the recorded decisions already in hand.

    Decisions are consumed on use. If the model calls the same tool a second
    time after being approved once, that is a second act on the world and needs
    its own approval - reusing the first would let one "yes" authorise a loop.

    **Parking a call touches no database.** The row is *described* here and written
    once by :meth:`AgentRunnerService._write_approvals` from the run's terminal
    write. This is not tidiness - it is what makes the channel concurrency-safe.
    Pydantic AI runs the tool calls from one model response concurrently, and
    `parallel_tool_calls` is unset by default, so that is the provider's decision,
    not the author's - a model that answers "email the customer and email the
    account manager" in one step drives two gated calls into this channel at once.
    Both would `await` a write on the request's `AsyncSession`, which the whole run
    shares and which is not concurrency-safe; two inserts on it at once do not
    produce a slow query, they corrupt the session and take the parent run row and
    the conversation with it (agenticos#169). With the write deferred, `__call__`
    never awaits the run's session, so the two calls cannot interleave on it. The
    one thing it does await is the request's describer, which opens a session of
    its own, and it awaits that before touching any of the state below.
    """

    organization_id: UUID
    agent_id: UUID
    run_id: UUID
    decided: dict[str, ApprovalDecision] = field(default_factory=dict)
    parked: dict[str, str] = field(default_factory=dict)
    continuing: dict[str, str | None] = field(default_factory=dict)
    """The `task` calls of delegations this resume continues, each with its owner.

    The owner is the task id of the delegation whose history holds the call, or
    `None` for the run's own agent: the level that has to be the one asking.

    Each already passed its gate - its delegate ran, and parked inside it - so the
    replay that reaches it again is the same call carrying on, not a new act. Its
    approval belonged to an earlier park and is not in `decided`, which holds only
    this park's verdicts; asking again would park the run on the delegation, drop
    the delegate's place, and start it over to ask its own question again - for as
    long as somebody keeps approving. Consumed on use, like `decided`."""

    carded: frozenset[str] = frozenset()
    """The `continuing` calls somebody approved on their own card, on an earlier park.

    Only these are named to the people asked; one a remembered approval, the
    conversation's mode or an approved plan let through stays as private as it ran.
    """

    released: dict[tuple[str | None, str], ApprovalGranted] = field(default_factory=dict)
    """Grants given inside the run - by an approval reviewer, or by the person on a
    voice call - by the delegate level and call id they were given for.

    Kept apart from `decided`, which is read by call id alone: delegates number
    their calls separately, so a sibling delegate's call can carry the same id and
    must not run on a grant that was given for another level's call."""

    nobody_waits: bool = False
    """Refuse a gated call at once instead of parking the run (#3959).

    Set for an agent whose spec says `unattended_approval: continue`, in a run
    nobody follows (`_unattended`). Nothing is recorded: no card waits, and no
    later replay runs the call. A routine's standing consent still grants what it
    covers; the web chat's consents are never set on such a run."""

    held_back: int = 0
    """How many gated calls `nobody_waits` refused, for the run's row: the morning
    briefing tells the person a run left them something to do by hand."""

    standing_consent_by: UUID | None = None
    """Who granted optional approvals on this run in advance, or `None`.

    Set only for a web chat turn whose session asked for
    `ApprovalMode.APPROVE_ALL`, and only after `prepare` has checked that this
    caller may waive and that the organization allows it. A gated call then
    resolves to a grant rather than a park - and still appends to `requested`, so
    the row is written naming the consenting account (#925).

    Never set anywhere unattended: `ApprovalGate` already refuses a run with no
    approval channel, and standing consent must not become the way a schedule
    approves itself."""

    full_chat_consent: Principal | None = None
    """The signed-in person who selected full approval in the web composer.
    Keep the old optional grant separate so older clients and parked runs
    cannot acquire broader consent during an upgrade."""

    tool_consent: Callable[[ApprovalRequest], Awaitable[UUID | None]] | None = None

    plan_consent: PlanConsent | None = None
    """The person's approved plan that covers a platform call exactly, if any (#3904).

    Asked even for a call that always asks: `plan_may_cover` decides which tools a
    plan may stand in for, and the plan card told the person before they clicked.
    `PlanCoordinator` decides when each covered step may run."""

    stopped_plans: set[UUID] = field(default_factory=set)
    """Plans whose step failed earlier in this run, kept across a park, and the
    set the coordinator adds this run's failures to, which the park stores."""

    _plans: PlanCoordinator | None = field(init=False, repr=False)

    requested: list[ParkedApproval] = field(default_factory=list)
    """Audit entries for pending and automatically granted calls.

    Surfaces may ask for a decision only on entries also present in `parked`.
    :meth:`AgentRunnerService._write_approvals` persists all entries.

    Kept here rather than read back from the rows afterwards for two reasons: the
    rows do not exist yet while the run is going, and re-reading them would be a
    query per parked call to recover what this object already had in hand.
    """

    def __post_init__(self) -> None:
        self._plans = (
            None
            if self.plan_consent is None
            else PlanCoordinator(self.plan_consent, stopped=self.stopped_plans)
        )

    async def live(
        self,
        request: ApprovalRequest,
        *,
        user_id: UUID,
        questions: RuntimeQuestionsCallback,
    ) -> ApprovalDecision:
        """Resolve a native action without detaching its running process."""
        from app.services.runtime_tool_approvals import decide_live

        return await decide_live(self, request, user_id=user_id, questions=questions)

    def _continues(self, request: ApprovalRequest) -> bool:
        """Whether `request` is the replayed delegation a resume was told to continue.

        A call id alone is not enough: ids come from the model or provider, so a
        different gated call - or a delegate's own, whose conversation numbers its
        calls separately - can carry one. It has to be the delegation tool, which is
        matched by its stable id because a binding can rename the tool, and asked
        by the level that made the call.
        """
        if request.tool_call_id not in self.continuing:
            return False
        owner = self.continuing[request.tool_call_id]
        delegate = acting_delegate()
        return (
            request.capability_id == "subagents"
            and request.capability_tool_id == "task"
            and (
                delegate is None
                if owner is None
                else delegate is not None and delegate.task_id == owner
            )
        )

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        decision = self.decided.pop(request.tool_call_id, None)
        if decision is not None:
            return decision
        if self._continues(request):
            self.continuing.pop(request.tool_call_id)
            # The replayed call's own arguments: the history it is replayed from
            # holds the call exactly as it was approved and ran. Not compared with
            # the request's: repair may legitimately change them on replay.
            return ApprovalGranted(request.tool_args, on_card=request.tool_call_id in self.carded)
        # Which delegate is asking, if the ask came from inside a delegation. Read
        # from the delegation in flight rather than carried on the request, because
        # the gate that builds the request belongs to whichever agent it was built
        # for and has no way to know it is a delegate. Three things need it: the row,
        # so a reviewer sees who is sending the email as well as that one is being
        # sent; the parked state, which has to know which agent's replay this call
        # belongs to; and the check below, because delegates number their calls
        # separately.
        delegate = acting_delegate()
        released = self.released.pop(
            (None if delegate is None else delegate.task_id, request.tool_call_id), None
        )
        if released is not None:
            return released
        if self._is_parked(request):
            if request.approved_in_run is not None:
                raise _approved_outside_the_queue(request)
            return ApprovalPending()
        if self.nobody_waits and (request.always_asks or request.routine_consented_by is None):
            self.hold_back()
            return ApprovalRejected(NOBODY_WAITS)
        # Described only now that a row will be written - parked, or recorded under
        # standing consent - and never for a call the resume already decided.
        context = None if request.describe is None else await request.describe()

        # Allocated here, not by the database, because the row is written after the
        # run ends. Everything below is synchronous - a `uuid4`, a dict set and a
        # list append, each atomic under the GIL - so with no `await` past the describer
        # two concurrent gated calls cannot interleave and race the shared session.
        approval_id = uuid4()
        # Standing consent is recorded, not skipped: the row is the difference
        # between a run somebody waived and an agent nobody ever gated. It is not
        # added to `parked`, because nothing is waiting - `paused_state` names the
        # calls a resume has to answer, and this one already ran (#925).
        consenting = None
        if self.full_chat_consent is not None:
            person = self.full_chat_consent
            # The same authority as a click by the run owner. The tool still
            # checks its own permissions when it executes.
            if not may_approve(
                person,
                tool_id=request.tool_name,
                always_asks=request.always_asks,
                platform_call=request.platform_call,
                person_may_answer=False,
                person_id=person.user_id,
                content_hidden=False,
            ):
                return ApprovalRejected("You cannot approve this tool call.")
            consenting = person.user_id
        elif not request.always_asks:
            consenting = self.standing_consent_by or request.routine_consented_by
            if consenting is None and delegate is None and self.tool_consent is not None:
                consenting = await self.tool_consent(request)
        if self._plans is None:
            self._record(request, approval_id, context, consenting, None, delegate)
        else:
            already = consenting
            grant = await self._plans.admit(
                request,
                eligible=already is None and delegate is None and request.platform_call,
                uses=self._plan_uses,
                record=lambda grant: self._record(
                    request,
                    approval_id,
                    context,
                    already if grant is None else grant.person,
                    None if grant is None else grant.plan_approval_id,
                    delegate,
                ),
            )
            if grant is not None:
                return ApprovalGranted(
                    request.tool_args,
                    on_result=partial(self._plans.settled, grant.plan_approval_id),
                )
        if consenting is not None:
            return ApprovalGranted(request.tool_args)
        return ApprovalPending()

    def already_decided(self, request: ApprovalRequest) -> bool:
        """Whether a resume carries a person's decision on `request`'s call, or the call is
        the replay of one released inside the run at the asking level."""
        delegate = acting_delegate()
        level = None if delegate is None else delegate.task_id
        return (
            request.tool_call_id in self.decided
            or self._continues(request)
            or (level, request.tool_call_id) in self.released
        )

    def record_judged_refusal(self, request: ApprovalRequest, *, judge: str) -> None:
        """Record the call as refused by the tool-call judge `judge`, to be written `rejected`.

        Synchronous for the reason `__call__` is: concurrent calls of one model step
        reach here together, and nothing may await the run's shared session.
        """
        delegate = acting_delegate()
        self.requested.append(
            ParkedApproval(
                approval_id=uuid4(),
                tool_call_id=request.tool_call_id,
                tool_name=request.tool_name,
                tool_args=request.tool_args,
                capability_tool_id=request.capability_tool_id,
                account=request.account,
                always_asks=request.always_asks,
                platform_call=request.platform_call,
                judged_by=judge,
                subagent=None if delegate is None else delegate.name,
                subagent_agent_id=None if delegate is None else delegate.agent_id,
                task_id=None if delegate is None else delegate.task_id,
            )
        )

    def _is_parked(self, request: ApprovalRequest) -> bool:
        """Whether this run already parked `request`'s call, at the level asking about it.

        A call parks once: the run ends on it, so meeting it again in the same run
        means something re-ran it - an in-run approver, whose decision did not come
        through here. A resumed run starts with nothing parked, so its calls never match.
        A call recorded under consent is not parked: nothing waits on it, and asking
        again is a second execution that gets its own row.
        """
        return self._parked_entry(request.tool_call_id) is not None

    def reviewable(self, tool_call_id: str) -> dict[str, Any] | None:
        """The arguments the call parked with, if an in-run approval reviewer may release
        it - see `release_reviewed` - or `None`."""
        found = self._parked_entry(tool_call_id)
        return None if found is None or not _reviewer_may_release(found[1]) else found[1].tool_args

    def release_reviewed(self, tool_call_id: str, *, reviewer: str) -> bool:
        """Approve a call this run parked, as the in-run approval reviewer `reviewer`.

        Done the way the voice call's bridge does it: the call leaves `parked`, so
        nothing waits on it, its entry stays in `requested` to be written `approved`
        with the reviewer as decider, and the grant goes in `released` under the
        call's level, so the gate's replay at that level runs exactly the parked
        arguments, once. A call parked by anything but the agent's own tool policy -
        a tool that always asks, a session that asks about everything, a routine's
        "Ask first" - is refused here as well as by the reviewer: it is a person's.
        """
        found = self._parked_entry(tool_call_id)
        if found is None or not _reviewer_may_release(found[1]):
            return False
        index, entry = found
        del self.parked[str(entry.approval_id)]
        self.requested[index] = replace(entry, reviewed_by=reviewer)
        self.release_taken(entry)
        return True

    def take_parked(self, tool_call_id: str) -> ParkedApproval | None:
        """Take the call parked at the asking delegate level out of this run's queue.

        For a surface that asks a person itself and writes the call's row - the
        voice call's bridge. Delegates number their calls separately, so a sibling's
        call with the same id is never the one taken.
        """
        found = self._parked_entry(tool_call_id)
        if found is None:
            return None
        index, entry = found
        del self.requested[index]
        del self.parked[str(entry.approval_id)]
        return entry

    def release_taken(self, entry: ParkedApproval) -> None:
        """Let `entry`'s call run with the arguments it parked with, at its own level only."""
        self.released[(entry.task_id, entry.tool_call_id)] = ApprovalGranted(entry.tool_args)

    def _parked_entry(self, tool_call_id: str) -> tuple[int, ParkedApproval] | None:
        """The call's entry, by its position in `requested`, if it is parked at the asking level."""
        delegate = acting_delegate()
        task_id = None if delegate is None else delegate.task_id
        for index, entry in enumerate(self.requested):
            if (
                entry.tool_call_id == tool_call_id
                and entry.task_id == task_id
                and str(entry.approval_id) in self.parked
            ):
                return index, entry
        return None

    def hold_back(self) -> None:
        """Count one gated call refused because nobody follows the run."""
        self.held_back += 1

    async def ran_unasked(self, request: ApprovalRequest) -> Callable[[object | None], None] | None:
        """Count a platform call that needs no approval as its plan's next step (#3959 review).

        Recorded under the plan like a step its approval granted, so the steps after
        it keep their place across a park, and its failure stops the rest. A call no
        plan lists next runs as it would have, with nothing recorded.
        """
        if self._plans is None or acting_delegate() is not None:
            return None
        approval_id = uuid4()
        grant = await self._plans.admit(
            request,
            eligible=True,
            uses=self._plan_uses,
            record=lambda grant: (
                None
                if grant is None
                else self._record(
                    request, approval_id, None, grant.person, grant.plan_approval_id, None
                )
            ),
        )
        return None if grant is None else partial(self._plans.settled, grant.plan_approval_id)

    def _record(
        self,
        request: ApprovalRequest,
        approval_id: UUID,
        context: dict[str, str] | None,
        consenting: UUID | None,
        plan_approval_id: UUID | None,
        delegate: ActingDelegate | None,
    ) -> None:
        if consenting is None:
            self.parked[str(approval_id)] = request.tool_call_id
        self.requested.append(
            ParkedApproval(
                approval_id=approval_id,
                tool_call_id=request.tool_call_id,
                tool_name=request.tool_name,
                tool_args=request.tool_args,
                capability_tool_id=request.capability_tool_id,
                context=context,
                account=request.account,
                always_asks=request.always_asks,
                gated_by_spec_alone=request.gated_by_spec_alone,
                platform_call=request.platform_call,
                own_account=request.own_account,
                standing=consenting is not None,
                routine_consented_by=request.routine_consented_by,
                tool_consented_by=consenting,
                plan_approval_id=plan_approval_id,
                subagent=None if delegate is None else delegate.name,
                # The delegate's own agent, which is *not* `self.agent_id`: that one
                # is the agent whose run this is and what the row is scoped by. Null
                # for an inline specialist, which has no agent of its own.
                subagent_agent_id=None if delegate is None else delegate.agent_id,
                task_id=None if delegate is None else delegate.task_id,
            )
        )

    def _plan_uses(self, plan_approval_id: UUID) -> int:
        """The plan's steps this run granted since it last parked, whichever step."""
        return sum(1 for entry in self.requested if entry.plan_approval_id == plan_approval_id)


def _approved_outside_the_queue(request: ApprovalRequest) -> ApprovedOutsideTheQueueError:
    approvers = list(request.approved_in_run or ())
    named = (
        f"one of: {', '.join(approvers)}"
        if approvers
        else "a capability other than the approval queue"
    )
    return ApprovedOutsideTheQueueError(
        message=(
            f"'{request.tool_name}' was approved inside the run by {named}, not through the "
            "approval queue, so the run stopped instead of asking for it twice. A capability "
            "that approves tool calls during a run has to record its decision in the approval "
            "queue first; remove it from this agent until it does."
        ),
        details={
            "tool": request.tool_name,
            "tool_call_id": request.tool_call_id,
            "approvers": approvers,
        },
    )


def _draws_drafts(run: AgentRun, state: PausedRunState) -> bool:
    """Whether a resumed run is the console's own turn, which draws a draft as a card.

    A delegate's run and a background topic's run were never offered the tool
    when they started, so a resume must not offer it either.
    """
    return (
        RunSurface(run.surface) is RunSurface.WEB
        and run.parent_run_id is None
        and state.admitted_as.conversation_task_id is None
    )


def _delegation_frames(
    parked: Sequence[ParkedDelegation],
    registered: Mapping[str | None, Sequence[RegisteredSpecialist]],
) -> list[DelegationFrame]:
    """One run's parked delegations, nested the way they were made.

    Assembled from a flat list because that is what the capability can safely
    produce: a fan-out runs several delegations in several asyncio tasks, and each
    appends its own frame without knowing what any other did. The nesting is
    recovered from `parent_task_id`, which each level read where its delegation
    opened - so two concurrent chains cannot be threaded into one.

    The recursion is bounded by `max_depth`, and by the fact that a delegation's
    children all carry its task id as their parent while its own parent is
    something else.

    `registered` is what each level kept with `create_agent`, keyed by the `task`
    call the level was delegated from - the same key the capability snapshotted it
    under. A frame carries the specialists its own delegate kept, looked up by the
    frame's `tool_call_id`, so a nested `create_agent` rides on the same frame its
    conversation does and survives the park (agenticos#254). The run's own agent's
    key (`None`) is not read here - `_parked_tree` puts it on the flat run-level list.
    """
    by_parent: dict[str | None, list[ParkedDelegation]] = {}
    for entry in parked:
        by_parent.setdefault(entry.parent_task_id, []).append(entry)

    def specialists(tool_call_id: str) -> list[DynamicSpecialistFrame]:
        return [
            DynamicSpecialistFrame(
                name=kept.name,
                description=kept.description,
                instructions=kept.instructions,
                model=kept.model,
            )
            for kept in registered.get(tool_call_id, [])
        ]

    def frames(entries: list[ParkedDelegation]) -> list[DelegationFrame]:
        return [
            DelegationFrame(
                tool_call_id=entry.tool_call_id,
                task_id=entry.task_id,
                parent_task_id=entry.parent_task_id,
                subagent=entry.subagent,
                agent_id=entry.agent_id,
                agent_version_id=entry.agent_version_id,
                child_run_id=entry.child_run_id,
                messages=entry.messages,
                cost_usd=entry.spent.cost_usd,
                input_tokens=entry.spent.input_tokens,
                output_tokens=entry.spent.output_tokens,
                cost_is_partial=entry.spent.has_unpriced_models,
                billed_cost_usd=entry.spent.billed_cost_usd,
                billed_input_tokens=entry.spent.billed_input_tokens,
                billed_output_tokens=entry.spent.billed_output_tokens,
                billed_cache_read_tokens=entry.spent.billed_cache_read_tokens,
                billed_cache_write_tokens=entry.spent.billed_cache_write_tokens,
                billed_cost_is_partial=entry.spent.billed_has_unpriced_models,
                started_at=entry.started_at,
                run_counts=entry.run_counts,
                delegations=frames(by_parent.get(entry.task_id, [])),
                dynamic_specialists=specialists(entry.tool_call_id),
            )
            for entry in entries
        ]

    return frames(by_parent.get(None, []))


_UNATTENDED = frozenset(
    {RunSurface.FOLLOW_UPS, RunSurface.PROACTIVE, RunSurface.SCHEDULE, RunSurface.TABLE}
)


def _unattended(ctx: Principal, *, surface: RunSurface, routine: bool) -> bool:
    """Whether nobody follows the run to answer an approval (#3959).

    A routine, a watch, an event trigger, a schedule, the platform's own initiative
    and a table cell. Not a chat or a channel, where a person reads the card; not
    the API, whose caller resumes it; not a workflow step, whose graph waits by
    design.
    """
    return (
        routine
        or ctx.routine_id is not None
        or ctx.fired_as_creator is not None
        or surface in _UNATTENDED
    )


def _nobody_answers(
    approvals: ApprovalChannel, isolation: RunIsolation | None
) -> NobodyAnswers | None:
    """What denies, inside the run, a deferral nobody will answer, or `None`.

    Only for the runs that declared nobody will: an eval, and an unattended run
    whose agent carries on. Every other run keeps parking for a person.
    """
    if isolation is not None:
        return NobodyAnswers.for_eval()
    if approvals.nobody_waits:
        return NobodyAnswers.for_unattended(held_back=approvals.hold_back)
    return None


_NOBODY_WRITING = frozenset(
    {
        RunSurface.API,
        RunSurface.A2A,
        RunSurface.EMBED,
        RunSurface.EVAL,
        RunSurface.FOLLOW_UPS,
        RunSurface.PROACTIVE,
        RunSurface.SCHEDULE,
        RunSurface.TABLE,
        RunSurface.WORKFLOW,
    }
)
"""Surfaces where no person wrote the message the run answers."""


def _with_the_person(
    ctx: Principal, audience: RunAudience, *, surface: RunSurface, routine: bool
) -> bool:
    """Whether the run is a conversation with the person it is for (#3959).

    Where a waivable platform tool's `never` stands: the person wrote the message,
    reads the answer alone and can undo what was done. Not a routine, a trigger or
    a workflow step, where nobody is watching; not a room, a project chat, a chat
    shared with anybody, even to view or by public link, or a visitor; not an API key, which is a script holding their
    credential.
    """
    return (
        audience.user_id is not None
        and audience.private
        and not audience.shared_transcript
        and not routine
        and ctx.fired_as_creator is None
        and ctx.routine_id is None
        and surface not in _NOBODY_WRITING
    )


@dataclass(frozen=True)
class _StateRequest:
    """The state variables a run's own agent names, and whether it may read them.

    Settled before the renderer runs because the answer needs the audience: the
    person's Inbox and connections are written only where they alone read the
    answer (`app.services.run_state`).
    """

    names: frozenset[str]
    agent_id: UUID
    time_zone: str
    owner: Principal | None
    """The run's own person, as `_run_owner_context` rebuilds them on a resume."""
    private: bool


@dataclass(frozen=True)
class _RunRendering:
    """What a run fills into instructions: its `{{variables}}`, and its person.

    Two halves because they reach different agents. Every agent in the run reads
    the same variables (#2065); only the run's own agent is talking to the
    person (#2301) - a delegate answers that agent, and telling it "the person
    you are talking to" would be untrue.
    """

    variables: Callable[[AgentSpec], AgentSpec]
    person: Person | None
    person_zone: str | None = None
    """The person's own zone - as their surface reported it, or as their account
    says - which the run's sandboxes and browser keep unless the agent names one."""

    def person_text(self) -> list[StandingText]:
        """The person's section, which they wrote, for the run's own agent only."""
        briefing = person_briefing(self.person) if self.person is not None else None
        return [] if briefing is None else [StandingText("person", briefing)]


_NOT_ENDED = frozenset(
    {RunStatus.RUNNING.value, RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value}
)
"""A run that may still run a call it was given: running, or parked again."""


@dataclass(frozen=True)
class _ResumePlan:
    """How a parked run and everything it parked inside are continued.

    Two products of one walk, because they are two halves of one answer: the run's
    own replay needs results for the calls *it* stopped on, and each delegation it
    parked inside needs the same thing for its delegate, one level in.
    """

    results: DeferredToolResults
    """For the run somebody started. Never a delegate's parked calls: Pydantic AI
    refuses a resume whose results name a call the replayed response does not
    contain, so one flat set for the whole tree fails the continuation outright -
    which is what a run parked inside a delegate did before this existed."""

    delegations: dict[str, ResumedDelegation]
    """Keyed by the `task` call each delegation was made from, which is the only
    thing the delegation capability knows about one before it starts it."""

    spent: dict[str, DelegationSpend]
    """What each delegation in the tree has already cost, on the same key.

    Every frame, including one whose delegate is re-run rather than continued: what
    it spent before the park is what it spent, and the row written when it ends is
    the only place that money is attributed to the delegate's own agent.
    """

    started: dict[str, datetime | None]
    """When each delegation in the tree first began, on the same key.

    The clock's companion to :attr:`spent`, and filled for every frame the same
    way: when the delegate first ran is a fact whether or not its place was kept,
    and the row written when the delegation ends must begin there rather than at
    the resume that settled it.
    """

    continuing: dict[str, str | None]
    """Each delegation in the tree, by its `task` call, with the level that made it.

    The owner is `DelegationFrame.parent_task_id`: `None` for the run's own agent,
    otherwise the task id of the delegation whose history holds the call. Filled for
    exactly the frames `started` is, and read only by the approval channel, which
    grants a replayed `task` call to the level that made it and to nothing else.
    """

    specialists: dict[str, list[RegisteredSpecialist]]
    """The specialists each *continued* delegate kept, on the same `task`-call key.

    Only for a frame whose place was kept: a delegate re-run from the start re-runs
    its own `create_agent` and registers them again, so seeding those would be a
    duplicate. A continued delegate does not re-run `create_agent` - the call is a
    completed entry in its replayed history - so its registry starts empty and has to
    be seeded, which is exactly the nested case agenticos#254 was losing. The run's
    own agent's are not here; they come off `PausedRunState.dynamic_specialists`
    under the `None` key.
    """

    carded: frozenset[str] = frozenset()
    """The `continuing` calls approved on a card of their own: see `ApprovalChannel.carded`."""


def _native_approval_tools(state: PausedRunState) -> dict[str | None, frozenset[str]]:
    """Keep each owner's already parked native calls out of its script catalog."""
    pending_ids: dict[str | None, set[str]] = {}
    for approval_id, call_id in state.tool_call_ids.items():
        pending_ids.setdefault(state.delegated_approvals.get(approval_id), set()).add(call_id)
    native_tools: dict[str | None, frozenset[str]] = {}

    def collect(owner: str | None, history: object, frames: list[DelegationFrame]) -> None:
        native_tools[owner] = frozenset(
            part.tool_name
            for message in ModelMessagesTypeAdapter.validate_python(history)
            for part in message.parts
            if isinstance(part, ToolCallPart) and part.tool_call_id in pending_ids.get(owner, set())
        )
        for frame in frames:
            collect(frame.task_id, frame.messages, frame.delegations)

    collect(None, state.messages, state.delegations)
    return native_tools


def _resume_plan(state: PausedRunState, decided_args: Mapping[str, dict[str, Any]]) -> _ResumePlan:
    """Split a parked run's verdicts across the agents that were waiting on them.

    `decided_args` is the arguments a person authorised, keyed by tool call. A call
    with none is a `task` call: the delegation itself was never put to anybody, and
    approving it here only means "let this call reach the tool pipeline again",
    where the capability continues the delegate instead of starting one. The gate
    remains the only thing allowed to decide whether a *gated* tool runs, which is
    why every parked call is approved here and refusals are carried separately.
    """
    script_parents = {
        call.tool_call_id: checkpoint.parent_tool_call_id
        for checkpoint in state.code_checkpoints.values()
        for call in checkpoint.calls
    }
    by_delegation: dict[str | None, list[str]] = {}
    for approval_id, tool_call_id in state.tool_call_ids.items():
        by_delegation.setdefault(state.delegated_approvals.get(approval_id), []).append(
            tool_call_id
        )

    resuming: dict[str, ResumedDelegation] = {}
    spent: dict[str, DelegationSpend] = {}
    started: dict[str, datetime | None] = {}
    continuing: dict[str, str | None] = {}
    specialists: dict[str, list[RegisteredSpecialist]] = {}

    def level(frames: list[DelegationFrame], own: list[str]) -> DeferredToolResults:
        results = DeferredToolResults()
        for tool_call_id in own:
            if tool_call_id in script_parents:
                results.approvals[script_parents[tool_call_id]] = ToolApproved()
                continue
            results.approvals[tool_call_id] = ToolApproved(
                override_args=decided_args.get(tool_call_id)
            )
        for frame in frames:
            results.approvals[frame.tool_call_id] = ToolApproved()
            # Before the `continue` below, because neither what a delegation has
            # spent nor when it first began is conditional on its place having been
            # kept: a delegation re-run from the start still spent it and still
            # began when it began, and the row written when it ends is where both
            # reach the delegate's own agent.
            spent[frame.tool_call_id] = DelegationSpend(
                cost_usd=frame.cost_usd,
                input_tokens=frame.input_tokens,
                output_tokens=frame.output_tokens,
                has_unpriced_models=frame.cost_is_partial,
                # The row's share, carried alongside the panel's so a published
                # delegate that parked with an inline specialist below it resumes
                # with its month whole (agenticos#228). Zero on an inline
                # specialist's frame, which bills to its ancestor, not itself.
                billed_cost_usd=frame.billed_cost_usd,
                billed_input_tokens=frame.billed_input_tokens,
                billed_output_tokens=frame.billed_output_tokens,
                billed_cache_read_tokens=frame.billed_cache_read_tokens,
                billed_cache_write_tokens=frame.billed_cache_write_tokens,
                billed_has_unpriced_models=frame.billed_cost_is_partial,
            )
            started[frame.tool_call_id] = frame.started_at
            continuing[frame.tool_call_id] = frame.parent_task_id
            if not frame.messages:
                # The delegate's place was not kept, so there is nothing to
                # continue. The `task` call is still answered above - a parked call
                # left without a result makes the whole run unresumable - and the
                # delegation runs again from the start.
                continue
            resuming[frame.tool_call_id] = ResumedDelegation(
                task_id=frame.task_id,
                messages=ModelMessagesTypeAdapter.validate_python(frame.messages),
                results=level(frame.delegations, by_delegation.get(frame.task_id, [])),
                run_counts=frame.run_counts,
            )
            # Seeded only for a continued delegate, and keyed by the `task` call it
            # was delegated from - which is what its own `build_delegation` reads back
            # as `enclosing_tool_call_id()` to fill its fresh registry.
            if frame.dynamic_specialists:
                specialists[frame.tool_call_id] = [
                    RegisteredSpecialist(
                        name=kept.name,
                        description=kept.description,
                        instructions=kept.instructions,
                        model=kept.model,
                    )
                    for kept in frame.dynamic_specialists
                ]
        return results

    return _ResumePlan(
        results=level(state.delegations, by_delegation.get(None, [])),
        delegations=resuming,
        spent=spent,
        started=started,
        continuing=continuing,
        specialists=specialists,
    )


@dataclass(frozen=True)
class RecordedDelegation:
    """One finished delegation, waiting for the run's terminal write.

    Everything a row needs that only the delegation knows. What the *parent* knows
    - the organization, the person, the conversation, the binding, the surface -
    is read off the parent's row when the rows are written, so it cannot drift
    from it.

    `id` is allocated when the delegation is reported rather than by the database,
    because the parent's model is told the id while the run is still going and the
    row is written after it ends.

    No `ModelRequestSpec` here, only the three fields a row records from it: the
    resolved spec carries a live credential, and a list that outlives the tool call
    is not a place to keep one.
    """

    id: UUID
    agent_id: UUID
    agent_version_id: UUID
    task_id: str
    status: RunStatus
    model_label: str | None
    provider: str | None
    secret_id: UUID | None
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    cost_is_partial: bool
    started_at: datetime
    ended_at: datetime
    error: str | None = None
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    partial_reason: PartialReason | None = None


@dataclass(frozen=True)
class VoiceRun:
    """What makes a prepared run a voice call (#54).

    The run row records the realtime model, provider and key, not the chat
    profile's: those are what the call spends. The chat profile is still
    resolved - it prices nothing in a call, but it writes the long-history
    summary a reconnect may need.
    """

    options: VoiceOptions
    model_label: str
    provider: str
    secret_id: UUID


@dataclass
class PreparedRun:
    """An agent ready to execute, with its run row already open.

    Returned rather than executed inline because surfaces stream differently: a
    WebSocket iterates events, a Slack handler awaits a final answer, the API
    may do either. They share the setup and the accounting, not the loop.
    """

    run: AgentRun
    agent: Agent
    spec: AgentSpec
    built: BuiltAgent
    approvals: ApprovalChannel
    workspace: OpenWorkspace | None = None
    """The sandbox this run writes to, when its spec asks for one.

    Carried on the prepared run rather than hidden in the agent because it has
    to be *closed*: a `state` workspace is only stored by the flush in
    :meth:`AgentRunnerService.finish`, and nothing else in the process knows the
    run is over.
    """

    project_workspace: RunProjectWorkspace | None = None

    hand_off: CallWorker | None = None
    """A call's text twin, when the call hands work off (#54): the session points
    its steps at the call's event pump."""

    earlier_attachments_checked: bool = False
    """The workspace actually reached its attachment setup, persisted with the terminal run."""

    materialised_skills: MaterialisedSkills | None = None
    """The skill files written into that workspace, as they were written.

    Kept so that `finish` can tell what the agent changed from what it was given.
    Diffing against the database instead would re-propose every change a reviewer
    already discarded, on every turn of a conversation whose workspace outlives
    the run.
    """

    unavailable_skills: list[UnavailableSkillNotice] = field(default_factory=list)
    """The agent's bound skills this run could not load, for a chat to say so.

    The model is told the same in its instructions. Every surface gets that and
    the log line; only a chat has somebody to show a notice to.
    """

    personal_service_gaps: list[PersonalServiceGap] = field(default_factory=list)
    """The agent's personal MCP services this person cannot reach on this turn.

    What the model was told in its instructions, in a form a surface can draw: a
    chat renders a card with the button that connects the account, so the
    person acts on the same sentence the agent is about to say. Empty for every
    run whose bindings all resolved, and always empty for an organization
    binding - those are skipped with a log line, not reported, because nobody at
    the keyboard can fix them.
    """

    mcp_origins: Mapping[str, UUID] = field(default_factory=dict)
    """Which organization MCP connection served each tool, by the name called.

    Filled while the run lists its tools (`ResolvedMcpToolsets.origins`), and
    read when its calls are written, so a server's call log lists its own calls
    and not those of a member's connection that happens to share its name.
    """

    workspace_at_start: set[str] | None = None
    """Every path the workspace held before the turn ran.

    What the turn *added* is the difference against this. Compared against a
    snapshot rather than modification times: a `state` workspace has none, and a
    container's clock is not ours to trust.

    `None` means there was no readable workspace to snapshot - no sandbox at all,
    or a host that would not answer - and nothing is posted back. It is not an
    empty set: the difference is computed against this, so an empty one would make
    every file already in the workspace read as the turn's own output.
    """

    channel_destination: ChannelDestination | None = None
    model_context_check: ModelContextCheck | None = None
    history_provenance: HistoryProvenance | None = None
    shared_history: bool = False
    """Only visible transcript turns may be replayed across a shared audience."""

    channel_context: str = ""
    channel_author_context: str = ""
    channel_authors: dict[str, UUID] = field(default_factory=dict)
    channel_file_budget: ChannelFileBudget = field(default_factory=ChannelFileBudget)
    automatic_outbound: bool = True
    outbound: list[OutgoingAttachment] = field(default_factory=list)
    """Files the turn produced, read in `finish` before the workspace closes.

    Filled there rather than returned by the run, because a `run`-scoped workspace
    is released by `close` and a caller reading it afterwards would find nothing.
    """

    outbound_refused: list[str] = field(default_factory=list)
    """Produced files a reply cannot carry - too large, or past the per-reply cap.

    Named rather than dropped: an agent told its file was delivered will tell the
    user the same.
    """

    knowledge_searches: KnowledgeSearchLog | None = None
    """The knowledge searches the run and its delegates made, waiting for `finish`."""
    skill_uses: SkillUseLog | None = None
    """The skills the run and its delegates used, waiting for `finish`."""
    delegate_recorders: list[tuple[UUID, RunRecorder]] = field(default_factory=list)
    """Each delegate's agent id and request recording, so `finish` can count the
    cache busts it hit on the row that answers for that agent - a delegate's agent
    is built and discarded inside a tool call, and its recorder with it."""

    delegations: list[RecordedDelegation] = field(default_factory=list)
    """What this run delegated, waiting to be written by `finish`.

    Filled during the run by the recorder the delegation capability calls, and
    written once at the end. Carried on the prepared run for the same reason the
    workspace is: it is something `finish` has to act on, and nothing else in the
    process knows the run is over.
    """

    stash: DelegationStash = field(default_factory=DelegationStash)
    """Where a delegate that stopped for a person left its place.

    Carried here so that :meth:`AgentRunnerService.finish` can fold it into the
    parked state, rather than each streaming surface remembering to. That is the
    same reasoning as the run's budget caps being resolved in this module: a thing
    every surface has to remember is a thing the next surface will not, and this
    one fails by silently answering a different question rather than by raising.
    """

    ctx: Principal | None = None
    """Who ran it, for recording a proposal in `finish`.

    A workspace flush needs no tenant - it writes a row it already holds - but a
    proposal does: it is stored against an organization and read by a reviewer
    there. Carried rather than re-derived, because `finish` is called from a
    `finally` where the request may already be gone.
    """

    plan_store: PlanStore = field(default_factory=new_plan_store)
    """The planning capability's store for this run, read by `finish` to snapshot
    the checklist into the parked state.

    Carried here for the same reason the delegation stash is: `finish` has to fold
    it into `PausedRunState`, and a surface that had to remember it would resume the
    next turn with a plan nobody continued. Defaulted to an empty store so a
    `PreparedRun` built outside the runner (a test) still answers an empty plan
    rather than `None`; `_assemble` replaces it with the run's seeded one.
    """

    finished_plan_withheld: bool = False
    """Whether this run's store was opened empty over a *finished* stored plan.

    A finished checklist is history and is not seeded (#1221), which leaves the
    store empty - and `finish` writes the store back to the conversation, so the
    next ordinary turn would dump `[]` over the row and delete the plan the fix
    promises to keep. So the write is skipped while the store is still empty:
    there is nothing this turn did to the checklist to record. An agent that
    writes a new plan dumps a non-empty one and replaces the row as usual.

    This tracks *what was seeded*, not whether the store was touched, and the
    difference is one case: a turn that writes a plan and then empties it leaves
    the withheld checklist in the row rather than clearing it. Nothing observes
    that - `plan_items` has one reader, the seed, and the seed withholds a
    finished plan either way - so the row differs only in holding a list nobody
    will be seeded with. Tracking the store's dirtiness instead would need a
    delegating `PlanStore`: `write_plan` goes through `set_items`, which the
    library emits no event for.
    """

    room_poll: RoomPollTool | None = None
    """The poll a continued answer in a room may carry, hung on it once it is stored."""

    completion_judge: ModelRequestSpec | None = None
    """The model that judges this run's answer, when its completion check asks for one."""

    run_limit_usd: Decimal | None = None
    """The ceiling the caller set on this one run, if any - kept for a park to record."""

    output_schema: dict[str, Any] | None = None
    """The answer shape the caller asked for in place of the agent's own, if any.

    Already applied to `spec`; kept apart so a park records it (the version's own
    schema needs no recording - the resume rebuilds that version) and the
    continuation is asked for the same shape the caller is waiting on.
    """

    admitted_as: AdmittedAs = field(default_factory=AdmittedAs)
    """What the request that started this run said about it, for a resume to restore.

    A resumed run is rebuilt from the row, and the row records the surface and
    the caller and nothing else about the terms it was admitted on. Anything the
    *request* decided has to travel with the parked state or it is re-derived
    from a default - which is how the strictest approval mode became the one that
    failed open on the path where somebody had said no (#1326).
    """

    isolation: RunIsolation | None = None
    """How this run treats its tools when it is isolated - an eval - and what it
    held back, for :meth:`AgentRunnerService.finish` to write. `None` is every
    other run, whose tools act on the world."""

    @property
    def deps(self) -> AgentDeps:
        return self.built.deps

    def _channel_references(
        self, history: Sequence[ModelMessage] | None, *, has_current_prompt: bool
    ) -> list[ChannelReference]:
        # A restored map is authoritative: normalization can merge requests
        # and replace their metadata while retaining the individual user parts.
        if not self.channel_authors:
            self.channel_authors.update(channel_author_references(list(history or [])))
        if not (
            self.channel_author_context
            or self.run.channel_identity_id is not None
            or self.channel_authors
        ):
            return []
        return [
            ChannelReference(
                author_context=self.channel_author_context,
                author_identity_id=self.run.channel_identity_id,
                screen=input_screen_for(self.spec),
                has_current_prompt=has_current_prompt,
                authors_by_timestamp=self.channel_authors,
            )
        ]

    def checkpointed_approvals(self) -> dict[str, str]:
        """Do not queue an approval whose script failed to retain its place."""
        orphaned = self.built.deps.code_continuations.orphan_approvals
        if orphaned:
            self.approvals.parked = {
                key: call for key, call in self.approvals.parked.items() if call not in orphaned
            }
            self.approvals.requested[:] = [
                request
                for request in self.approvals.requested
                if request.tool_call_id not in orphaned
            ]
        return self.approvals.parked

    def _conversation_id(self) -> str | None:
        return None if self.run.conversation_id is None else str(self.run.conversation_id)

    async def execute(
        self,
        user_prompt: str | Sequence[UserContent] | None,
        *,
        message_history: Sequence[ModelMessage] | None,
        deferred_tool_results: DeferredToolResults | None,
    ) -> AgentRunResult[AgentOutput]:
        """Run the agent to an answer, metered.

        The non-streaming half of :meth:`iterate`, and it exists for the same
        reason.
        """
        with (
            checking_model_context(self.model_context_check),
            guarded_by(self.built.budget),
            metered_by(self.built.ledger),
            with_overlay(None if self.isolation is None else self.isolation.knowledge_overlay),
            acting_for_no_person(self.built.deps.run_person is None),
            tracing_person(
                self.built.deps.run_person, include_content=self.spec.trace_content != "none"
            ),
            acting_impersonated(self.built.deps.impersonated),
        ):
            return await self.built.agent.run(
                user_prompt,
                deps=self.built.deps,
                message_history=message_history,
                deferred_tool_results=deferred_tool_results,
                usage_limits=self.built.usage_limits,
                workspace=self._workspace(),
                usage=self._continuation(),
                conversation_id=self._conversation_id(),
                capabilities=[
                    *self._channel_references(
                        message_history, has_current_prompt=user_prompt is not None
                    ),
                    *self._forced_answer(),
                    *self._completion_checks(),
                ],
            )

    @asynccontextmanager
    async def iterate(
        self,
        user_prompt: str | Sequence[UserContent] | None,
        *,
        message_history: Sequence[ModelMessage] | None,
        deferred_tool_results: DeferredToolResults | None = None,
    ) -> AsyncGenerator[AgentIteration[AgentDeps, AgentOutput]]:
        """Iterate the agent's graph, metered, for a surface that streams.

        **The meter is here rather than at the call site because a surface that
        forgets it bills nothing and says nothing.** `metered_by` is what books
        the spend a request wrapper cannot see - the embedding call behind a
        knowledge search - to this run's ledger. Miss it and
        :func:`~app.agents.capabilities.budget.record_ambient_usage` finds no
        active ledger and drops the cost silently: the run under-reports, the
        organization's month never sees it, and nothing raises. The web chat ran
        that way for its whole life (agenticos#16), which is the argument for the
        agent being unreachable from a surface except through here.

        `guarded_by` is opened alongside it, and for the same reason: an auxiliary
        `Agent` a capability builds itself - a system reminder, a compaction
        summary - re-checks the run's caps through
        :func:`~app.agents.capabilities.budget.can_afford_ambient_call`, which reads
        the guard set here. Miss it and such a call spends unrefused past a cap
        (agenticos#1808).

        `acting_for_no_person` is opened with them so that a record a tool writes
        knows whether the run behind it has a person, without being handed the
        deps - the same reason the other two are ambient.

        Yields the library's run object, so the caller drives the graph and
        decides what to forward. It stays readable after the block closes; the
        outcome is taken from it there.
        """
        with (
            checking_model_context(self.model_context_check),
            guarded_by(self.built.budget),
            metered_by(self.built.ledger),
            with_overlay(None if self.isolation is None else self.isolation.knowledge_overlay),
            acting_for_no_person(self.built.deps.run_person is None),
            tracing_person(
                self.built.deps.run_person, include_content=self.spec.trace_content != "none"
            ),
            acting_impersonated(self.built.deps.impersonated),
        ):
            async with self.built.agent.iter(
                user_prompt,
                deps=self.built.deps,
                message_history=message_history,
                deferred_tool_results=deferred_tool_results,
                usage_limits=self.built.usage_limits,
                workspace=self._workspace(),
                usage=self._continuation(),
                conversation_id=self._conversation_id(),
                capabilities=[
                    *self._channel_references(
                        message_history, has_current_prompt=user_prompt is not None
                    ),
                    *self._forced_answer(),
                    *self._completion_checks(),
                ],
            ) as iteration:
                yield iteration

    def realtime(
        self,
        model: RealtimeModel,
        *,
        settings: RealtimeModelSettings,
        message_history: Sequence[ModelMessage],
        cost_limit: Decimal | None,
    ) -> AgentRealtime[AgentDeps]:
        """This run's agent as a realtime session factory (#54).

        `request_limit=None`, never `built.usage_limits`: a session counts every
        response, and a text run's 50-100 requests would end a call after a few
        minutes of talking. The budget is the limit, as a cost.
        """
        return self.built.agent.realtime(
            model,
            deps=self.built.deps,
            model_settings=settings,
            usage_limits=UsageLimits(cost_limit=cost_limit, request_limit=None),
            message_history=message_history,
            run_id=str(self.run.id),
            conversation_id=self._conversation_id(),
        )

    async def answer_offer(
        self, realtime: AgentRealtime[AgentDeps], sdp_offer: str
    ) -> WebRTCAnswer:
        """Answer a browser's SDP offer, metered: it resolves the tools, MCP included, once."""
        with (
            guarded_by(self.built.budget),
            metered_by(self.built.ledger),
            tracing_person(
                self.built.deps.run_person, include_content=self.spec.trace_content != "none"
            ),
        ):
            return await realtime.answer_webrtc_offer(sdp_offer)

    @asynccontextmanager
    async def realtime_session(
        self,
        realtime: AgentRealtime[AgentDeps],
        *,
        provider_session: RealtimeProviderSession | None,
    ) -> AsyncGenerator[RealtimeSession]:
        """The call's session, metered and guarded like `iterate` (#54).

        `transcript_only`: no audio is kept, in memory or anywhere else.
        """
        with (
            guarded_by(self.built.budget),
            metered_by(self.built.ledger),
            tracing_person(
                self.built.deps.run_person, include_content=self.spec.trace_content != "none"
            ),
        ):
            async with realtime.session(
                provider_session=provider_session, audio_retention="transcript_only"
            ) as session:
                yield session

    def _carried(self) -> CarriedRunCounts | None:
        """What the parked run this one continues had counted, if this is a continuation."""
        carried = self.built.deps.carried_counts
        return carried if isinstance(carried, CarriedRunCounts) else None

    def _continuation(self) -> RunUsage | None:
        """The usage a continuation starts from, so its limits go on where the park left them.

        Seeded into the run rather than kept on the side: `UsageLimits`, the wrap-up
        and the remaining-steps report all read the run's own usage. Billing does
        not - tokens and money come from the ledger, which the seed never touches.
        """
        carried = self._carried()
        if carried is None:
            return None
        limits = self.built.usage_limits
        return carried_usage(
            carried, request_limit=limits.request_limit, tool_calls_limit=limits.tool_calls_limit
        )

    def _completion_checks(self) -> list[AbstractCapability[Any]]:
        """The checks this run's answer goes through, if its agent asked for any.

        Decided by the surface the run came from, so a channel run that streams its
        first segment live and resumes the next without a stream is decided the same
        way on both. A delegate never reaches here: only a run the runner prepared does.
        """
        binding = next(
            (
                binding
                for binding in self.spec.capabilities
                if binding.id == COMPLETION_CHECK_CAPABILITY_ID and binding.enabled
            ),
            None,
        )
        if binding is None or RunSurface(self.run.surface) not in COMPLETION_CHECKED_SURFACES:
            return []
        config = CompletionCheckConfig.model_validate(binding.config)
        judge = self.completion_judge
        return completion_check_parts(
            config,
            judge=None if judge is None else judge.build(),
            judge_settings=None if judge is None else judge_model_settings(config, judge.params),
            live=self.stash.live,
        )

    def _forced_answer(self) -> list[AbstractCapability[Any]]:
        """The wrap-up a run needs when it parked on its last allowed request.

        Its one remaining request answers with tools off, so it cannot park again.
        An agent with `run_limits` has the capability already.
        """
        carried = self._carried()
        limits = self.built.usage_limits
        if carried is None or not forces_final_answer(
            carried, request_limit=limits.request_limit, tool_calls_limit=limits.tool_calls_limit
        ):
            return []
        has_it = any(
            binding.id == RUN_LIMITS_CAPABILITY_ID and binding.enabled
            for binding in self.spec.capabilities
        )
        return [] if has_it else [WrapUpAtLimits()]

    def _workspace(self) -> Workspace | None:
        """The workspace this run works in: the one the runner opened, if any.

        Passed rather than left to a capability, so it also overrides the ref a
        stored history names - the previous turn's, or one restored from another
        environment. `None` leaves the agent's own, the in-memory fallback of a
        spec run without the runner.
        """
        if self.project_workspace is not None and (
            self.admitted_as.local is None or self.admitted_as.local.folder is None
        ):
            return self.project_workspace.workspace
        return None if self.workspace is None else self.workspace.workspace


def _mcp_destination_digest(sources: Mapping[UUID, McpSourceIdentity]) -> str:
    material = [
        (
            str(identifier),
            identity.endpoint_hash,
            str(identity.authorization_generation),
            identity.tool_prefix,
        )
        for identifier, identity in sorted(sources.items(), key=lambda item: str(item[0]))
    ]
    return hashlib.sha256(json.dumps(material, separators=(",", ":")).encode()).hexdigest()


def _bind_mcp_provenance(
    provenance: HistoryProvenance | None, sources: Mapping[UUID, McpSourceIdentity]
) -> HistoryProvenance | None:
    """Use the same immutable live connection identities that built this run's toolsets."""
    return (
        None
        if provenance is None
        else provenance.model_copy(
            update={"mcp_destination_digest": _mcp_destination_digest(sources)}
        )
    )


@dataclass
class _NewRunRow:
    """The row `_assemble` created for a new run, so a failure after it can end it."""

    row: AgentRun | None = None


def _destinations(model: ModelRequestSpec) -> list[dict[str, object]]:
    return [
        {
            "provider": credential.provider,
            "endpoint": credential.base_url,
            "api": credential.api,
            "region": credential.region,
            "model": name,
            "routing": dict(credential.routing),
            "credential_id": str(credential.credential_id) if credential.credential_id else None,
            "authorization_generation": str(credential.authorization_generation)
            if credential.authorization_generation
            else None,
        }
        for credential, name in [
            (model.credential, model.model),
            *((entry.credential, entry.model) for entry in model.fallbacks),
        ]
    ]


def _conversation_recipients(
    spec: AgentSpec, models: Mapping[UUID, ModelRequestSpec]
) -> dict[str, object]:
    """The destinations of every second model the run shows its conversation to.

    Each run reviewer reads the conversation; the tool-call judge and the approval
    reviewer read it only with `include_conversation`. A model that did not resolve
    is left out, as the run leaves it out.
    """
    recipients: dict[str, object] = {}
    judge = spec.tool_call_judge
    if judge is not None and judge.include_conversation and judge.model_profile_id is not None:
        model = models.get(judge.model_profile_id)
        if model is not None:
            recipients["judge_destinations"] = _destinations(model)
    reviewers = {
        reviewer.name: _destinations(models[reviewer.model_profile_id])
        for reviewer in spec.reviewers
        if reviewer.model_profile_id is not None and reviewer.model_profile_id in models
    }
    if reviewers:
        recipients["reviewer_destinations"] = reviewers
    approval = spec.approval_reviewer
    if (
        approval is not None
        and approval.include_conversation
        and approval.model_profile_id is not None
        and approval.model_profile_id in models
    ):
        recipients["approval_reviewer_destinations"] = _destinations(
            models[approval.model_profile_id]
        )
    return recipients


def _history_provenance(
    agent_id: UUID,
    spec: AgentSpec,
    model: ModelRequestSpec,
    user_id: UUID | None,
    *,
    recipients: Mapping[str, object] | None = None,
) -> HistoryProvenance:
    """Bind replay to resolved configuration without reading or retaining credential values.

    `recipients` are the other models shown the conversation, from
    `_conversation_recipients`, so their destinations bind replay as the agent's do.
    """
    configuration: dict[str, object] = {
        "spec": spec.model_dump(mode="json"),
        "profile_id": str(model.profile_id),
        "secret_id": str(model.secret_id) if model.secret_id is not None else None,
        "user_id": str(user_id) if user_id is not None else None,
        "params": model.params,
        "destinations": _destinations(model),
    }
    if model.fallbacks:
        configuration["fallback_params"] = [dict(entry.params) for entry in model.fallbacks]
    if recipients:
        configuration.update(recipients)
    return HistoryProvenance(
        agent_id=agent_id,
        mcp_destination_digest=_mcp_destination_digest({}) if not spec.mcp_servers else None,
        configuration_digest=hashlib.sha256(
            json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    )


def _require_history_provenance(
    expected: HistoryProvenance | None, actual: HistoryProvenance | None
) -> None:
    """Refuse parked evidence whose rebuilt recipients cannot prove the original boundary."""
    if expected is not None and actual != expected:
        raise BadRequestError(
            message="This run's agent or model destination changed after it paused. Start a new turn.",
            details={"code": "HISTORY_DESTINATION_CHANGED"},
        )


def _outcome(
    agent_run: AgentIteration[AgentDeps, AgentOutput],
) -> AgentRunResult[AgentOutput]:
    """What the iterated run ended with.

    Raises:
        RuntimeError: If it ended without a result. That is not a state the
            agent can reach on its own - it means whoever drove the loop stopped
            early - so it fails loudly and is recorded as a failed run, rather
            than being persisted as an empty answer.
    """
    if agent_run.result is None:
        raise RuntimeError("The agent run ended without a result")
    return agent_run.result


def _question_calls(state: PausedRunState) -> dict[str, ToolCallPart]:
    """The parked `ask_user_question` calls, as the model made them, by tool call id."""
    wanted = set(state.questions)
    return {
        part.tool_call_id: part
        for message in ModelMessagesTypeAdapter.validate_python(state.messages)
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart) and part.tool_call_id in wanted
    }


def _classify_output(
    result: AgentRunResult[AgentOutput],
    *,
    parked: dict[str, str],
    history_revision: int | None = None,
    history_frontier: HistoryCheckpointFrontier | None = None,
    history_provenance: HistoryProvenance | None = None,
    live: LiveRunCounts | None,
) -> tuple[RunStatus, str, dict[str, Any] | None, PausedRunState | None]:
    """The terminal status a finished run reaches, and what it carries there.

    The success half of both run surfaces - the batch runner's `_run` and the
    chat runner - which have to move in lockstep (`live` has no default for that
    reason: a surface that forgot it would park without its run's counts): a `DeferredToolRequests` output
    is a run parked on an approval, and a new `PausedRunState` field or a change to
    how a park is recorded belongs in one place rather than two copies. Anything
    else is the completed answer: its text, and - for an agent that answers in
    an `output_schema` - the object itself, which the text shows as JSON. The exception paths differ between the two (the
    chat surface re-raises so the waiting caller is told why) and stay with each.
    """
    if isinstance(result.output, DeferredToolRequests):
        questions = [
            call.tool_call_id
            for call in result.output.calls
            if call.tool_name == ASK_USER_TOOL
            or result.output.metadata.get(call.tool_call_id, {}).get("kind")
            == QUESTION_DEFERRED_KIND
        ]
        paused = PausedRunState(
            messages=dump_messages(result.all_messages()),
            tool_call_ids=parked,
            run_counts=None if live is None else live.snapshot(result.run_id, result.usage),
            questions=questions,
            guardrail_revision=history_revision,
            history_frontier=history_frontier,
            history_provenance=history_provenance,
        )
        # Waiting on a decision outranks waiting on an answer: the approval queue
        # is where somebody can release it, and a question in the same step is
        # answered as declined when that happens.
        status = (
            RunStatus.AWAITING_ANSWER if questions and not parked else RunStatus.AWAITING_APPROVAL
        )
        return status, "", None, paused
    if isinstance(result.output, dict):
        return RunStatus.COMPLETED, answer_text(result.output), result.output, None
    return RunStatus.COMPLETED, result.output, None, None


def _partial_reason(
    result: AgentRunResult[AgentOutput], live: LiveRunCounts | None = None
) -> PartialReason | None:
    """Why a completed answer is only part of the ask.

    Read next to :func:`_classify_output` by both run surfaces: the limit the run
    wrapped up at, from its own messages, and whatever its capabilities recorded
    - an unverified edit, an unmet goal. When several apply the cause wins. The
    caller stores it only for a run that ends `COMPLETED`.
    """
    reasons: set[PartialReason] = (
        set() if live is None else set(live.partial_reasons(result.run_id))
    )
    limit = wrapped_up_by(result.new_messages())
    if limit is not None and (reason := WRAP_UP_REASONS.get(limit)) is not None:
        reasons.add(reason)
    return winning_partial_reason(reasons)


type RunStream = Callable[[AgentIteration[AgentDeps, AgentOutput]], Awaitable[None]]
"""How a surface that shows an answer arriving drives the run.

Given to :meth:`AgentRunnerService.execute`, which iterates the graph instead of
awaiting it and hands the run object over. The surface decides what to forward -
the web chat forwards every event to a socket, a chat platform edits one post
every second or so - and the settle path around it is unchanged, so a streamed
run is metered exactly like one that was waited for.
"""


@dataclass(frozen=True)
class LiveRunSurface:
    """Trusted channels of the socket continuing its person's web run.

    Main-agent question callbacks still defer; delegates retain the socket's
    live question channels. `emit` sends only to the socket: the runner owns
    the continuation's shared Redis trace.
    """

    ask_user: AskUserCallback
    ask_questions: QuestionsCallback
    emit: Callable[[str, dict[str, Any]], Awaitable[None]]
    runtime_questions: RuntimeQuestionsCallback | None = None


async def _with_exposure_prompt(spec: AgentSpec, exposure: AgentExposure | None) -> AgentSpec:
    """Keep legacy additions or apply an explicitly edited complete surface prompt.

    Empty prompts follow current deployment defaults. The agent's own instructions,
    trusted runtime identity and authorization remain independent of this text.
    """
    if exposure is None:
        return spec
    custom = (exposure.prompt or "").strip()
    defaults = (
        ""
        if custom and exposure.prompt_replaces_defaults is True
        else house_style(exposure.surface)
    )
    added = "\n\n".join(part for part in (defaults, custom) if part)
    if not added:
        return spec
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{added}"})


def _without_computer_tools(spec: AgentSpec, *, sandbox_missing: bool) -> AgentSpec:
    """Defer tools that cannot work until the person chooses their computer.

    Sandbox-backed coding needs the deferred workspace too; a private cloud
    coding task stays available because it opens its own workspace.
    """
    bindings: list[CapabilityBindingSpec] = []
    for binding in spec.capabilities:
        if binding.id in {"sandbox", "require_verification"} and sandbox_missing:
            continue
        if binding.id == CODING_AGENT_ID and binding.enabled:
            runs_on = CodingAgentConfig.model_validate(binding.config).runs_on
            if runs_on == "this_computer" or (runs_on == "sandbox" and sandbox_missing):
                continue
        bindings.append(binding)
    return spec.model_copy(update={"capabilities": bindings})


def _with_execution_environment(
    spec: AgentSpec, local: LocalTarget | None, *, stranger: bool = False
) -> AgentSpec:
    """Describe the selected environment after its device and service grants resolve.

    A `stranger` - a customer the run answers as the agent itself - is told
    nothing of the console, Desktop or Mobile: it has no use for them.
    """
    if stranger:
        return spec
    from app.services.agent_templates import APP_ENVIRONMENT_GUIDANCE

    briefing = APP_ENVIRONMENT_GUIDANCE
    if local is not None:
        selected = ["This run explicitly uses the initiating person's paired Desktop."]
        if local.folder is not None:
            selected.append(
                f"Sandbox tools use their approved local folder in {local.mode} mode. "
                "These files are personal, not the project's shared server files. "
                "Do not describe local edits as uploaded or shared."
            )
        if local.browser:
            selected.append("Browser tools use the approved local browser, not a cloud browser.")
        if local.computer:
            selected.append(
                "Computer tools operate this person's own screen and input, not a cloud desktop."
            )
        if local.coding_agent is not None:
            selected.append(
                f"Coding tasks use {local.coding_agent} in the approved folder on this computer."
            )
        if local.conversation_runtime is not None:
            selected.append(
                f"The primary conversation runs in {NATIVE_RUNTIME_LABELS[local.conversation_runtime.harness]} on this computer. Its CLI owns login, native context and opaque charges; this is not a delegated coding task."
            )
        if local.model_service is not None:
            selected.append(
                "Inference uses the selected local model service; do not claim it runs in the cloud."
            )
        if local.mcp_services:
            selected.append(
                "The selected approved local MCP services are available through this run's tools."
            )
        briefing += "\n\n### Selected for this run\n" + "\n".join(selected)
    if briefing in spec.instructions:
        return spec
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{briefing}"})


def _with_local_capabilities(
    spec: AgentSpec, local: LocalTarget | None, *, routine: bool = False
) -> AgentSpec:
    """Opt-in tools for this run, retaining the author's limits and approval gates."""
    if local is None:
        return spec
    if routine:
        if local.browser or local.computer or local.model_service or local.mcp_services:
            raise AuthorizationError(
                message="Routine folder consent does not authorize local browser, screen or services"
            )
        if not any(
            binding.id == SANDBOX_CAPABILITY_ID and binding.enabled for binding in spec.capabilities
        ):
            raise BadRequestError(
                message="Publish the agent with its sandbox capability before using a routine folder"
            )
        return spec
    requested: dict[str, dict[str, object]] = {}
    if local.folder is not None:
        requested[SANDBOX_CAPABILITY_ID] = {}
    if local.browser:
        requested[BROWSER_CAPABILITY_ID] = {"connection": "local"}
    if local.computer:
        requested["computer_use"] = {"desktop": "local"}
    if local.coding_agent is not None:
        requested[CODING_AGENT_ID] = {
            "runs_on": "this_computer",
            "harness": local.coding_agent,
            "model": None,
        }
    bindings = list(spec.capabilities)
    for capability_id, config in requested.items():
        own = next((entry for entry in bindings if entry.id == capability_id), None)
        binding = (
            own.model_copy(update={"enabled": True, "config": {**own.config, **config}})
            if own is not None
            else CapabilityBindingSpec(id=capability_id, config=config)
        )
        if capability_id == CODING_AGENT_ID:
            # Local harnesses use their own sign-in, never the sandbox credential.
            binding = binding.model_copy(update={"secret_id": None})
        bindings = [entry for entry in bindings if entry.id != capability_id] + [binding]
    return spec.model_copy(update={"capabilities": bindings})


def _background_target(
    local: LocalTarget, workspace: Workspace | None, session_id: UUID | None
) -> LocalTarget:
    """Keep a delayed task on the device this run actually authenticated."""
    from app.services.device_hub import DeviceWorkspace

    backend = None if workspace is None else workspace.backend
    resolved = backend.session_id if isinstance(backend, DeviceWorkspace) else session_id
    return local if resolved is None else local.model_copy(update={"device_id": resolved})


def _in_project(spec: AgentSpec, project: Project) -> AgentSpec:
    """Add scoped project guidance without changing which MCP tools the agent may use."""
    own = next(
        (binding for binding in spec.capabilities if binding.id == SANDBOX_CAPABILITY_ID), None
    )
    capabilities = list(spec.capabilities)
    if own is not None and own.enabled:
        config = project_sandbox(project).model_dump(mode="json")
        configured = SandboxConfig.model_validate(own.config)
        config["include_execute"] = configured.include_execute
        file_binding = own.model_copy(update={"config": config})
        capabilities = [
            file_binding if binding.id == SANDBOX_CAPABILITY_ID else binding
            for binding in capabilities
        ]
    briefing = (
        "## Project context\n\n"
        f"Current project_id is {project.id}. Use it for this project's MCP operations. "
        "For this project's task board and deliverables, use scope='project' and this "
        "scope_id for ensure_task_board and for every create_task (inside task). "
        "Keep personal reminders private. If project access fails, report the blocker "
        "instead of creating a private substitute.\n\n"
        "This conversation belongs to a project. Its shared files are a separate namespace; "
        "use the AgenticOS MCP project tools when available. No private files are copied. "
        "Generic file tools and shell commands use your own workspace by default. "
        "The explicit project file tools always use the shared project. "
        "Files-only projects have no executor. Your own configured coding tools remain available "
        "in your own command environment. On a mount-enabled private Docker workspace, shell "
        "commands receive PROJECT_DIR pointing to the live shared Project files without copying. "
        "Use \"$PROJECT_DIR\" in shell or os.environ['PROJECT_DIR'] in Python. Relative file paths "
        "still belong to your own workspace. Choose the Project executor explicitly only when "
        "you need its separate runtime. An unsupported executor reports a configuration error; "
        "use MCP for project files. agenticos_transfer_project_file is an explicit "
        "bounded copy for workflows that intentionally need a separate file.\n\n"
        "Several project members may speak here; address the person whose message you answer."
    )
    return spec.model_copy(
        update={"capabilities": capabilities, "instructions": f"{spec.instructions}\n\n{briefing}"}
    )


def _project_reference(project: Project) -> StandingText:
    """The project's name, description and instructions, which its members wrote."""
    reference = json.dumps(
        {
            "name": project.name,
            "description": project.description,
            "instructions": project.instructions,
        },
        ensure_ascii=True,
    )
    return StandingText(
        "project",
        "The project's reference guidance, written by its members. It applies within your "
        "own and the platform's rules, never changes tool permissions, and does not activate "
        f"its default agent or linked resources.\n\n{reference}",
    )


def _with_workspace_briefing(spec: AgentSpec, workspace: OpenWorkspace) -> AgentSpec:
    """The spec told what is installed in the container this run opened.

    Appended for the same reason a binding's prompt is, and with the same
    `model_copy`: it is true of this run rather than of the published version, and
    which runtime a run gets is resolved from the spec, the connection and the host
    at the moment it starts.

    The alternative was an agent discovering its own machine by failing on it -
    writing a PDF extractor beside a `lit` that would have read it, or installing
    a package that was already there. `runtime_briefing` says `None` for a
    workspace this deployment cannot honestly describe, and then nothing is added.
    """
    if workspace.briefing is None:
        return spec
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{workspace.briefing}"})


_CHANNEL_SURFACES = CHANNEL_SURFACES


def _routine_source(
    ctx: Principal,
    *,
    surface: RunSurface,
    conversation_id: UUID | None,
    memory_room_key: str | None,
    audience: RunAudience | None,
    public_origin: bool,
    impersonated: bool,
    existing_run: AgentRun | None,
) -> UUID | None:
    """A private human interaction, never a background run lending its actor as a person."""
    person = ctx.user_id if existing_run is None else existing_run.user_id
    if (
        conversation_id is None
        or person is None
        or (surface is not RunSurface.WEB and surface not in _CHANNEL_SURFACES)
        or memory_room_key is not None
        or public_origin
        or impersonated
        or ctx.subject_is_publisher_fallback
        or ctx.fired_as_creator is not None
        or ctx.routine_id is not None
        or ctx.api_key_id is not None
        or ctx.key_scopes is not None
        or (
            existing_run is not None
            and (
                existing_run.initiated_by_publisher_fallback
                or existing_run.key_scopes is not None
                or existing_run.routine_origin_id is not None
                or existing_run.surface != surface.value
            )
        )
        or (audience is not None and (not audience.private or audience.user_id != person))
    ):
        return None
    return conversation_id


_INTERRUPTED = frozenset(
    {
        RunStatus.FAILED,
        RunStatus.CANCELLED,
        RunStatus.BUDGET_EXCEEDED,
        RunStatus.GUARDRAIL_BLOCKED,
        RunStatus.LOOP_STOPPED,
    }
)
"""The endings that leave the plan with nobody working it - see `put_down`. A
completed turn and a parked one keep their step in progress: one chose to stop
there, the other resumes on it."""


_SKILLS_BRIEFING = (
    f"Your skills are also files, under `{SKILLS_ROOT}/<name>/` - `SKILL.md` and each "
    "of the skill's resources beside it. Read and run them there. A skill whose own "
    "text names a different directory is out of date; this is where the files are."
)

_DEFERRED_SKILLS_BRIEFING = (
    f"Your skills are also written as files, under `{SKILLS_ROOT}/<name>/` - `SKILL.md` "
    "and each of the skill's resources beside it - the first time you use the "
    "workspace. Read and run them there. A skill whose own text names a different "
    "directory is out of date. A file that is not there was refused by the workspace, "
    "usually because it is full; the skill's own text is still yours to load."
)
"""What a sandbox's run is told, whose skills are written on its first use there.

Said before the writes can have succeeded, so it does not claim they did."""


def _bind_base(names: list[str], scopes: dict[str, VectorScope], base: KnowledgeBase) -> None:
    """Add a base to the collections an agent searches, joining one that shares its name.

    A base whose name is already bound under a scope it cannot be read with -
    another tenant's - is left out with a warning, as a collection gone since
    publish is: the agent's reach narrows, the run goes on.
    """
    bound = scopes.get(base.collection_name)
    if bound is not None and not can_union(bound, base.vector_scope):
        logger.warning(
            "Agent's collection %s shares its name with a bound base of another scope",
            base.id,
        )
        return
    bind_collection(names, scopes, base.collection_name, base.vector_scope)


def _searched_bases(resources: Mapping[str, Any]) -> dict[str, tuple[UUID, ...]]:
    """Each bound collection name, to the knowledge bases a search of it reads."""
    return {
        name: tuple(
            base_id
            for base_id in (scope.knowledge_base_id, *scope.additional_knowledge_base_ids)
            if base_id is not None
        )
        for name, scope in resources["kb_vector_scopes"].items()
    }


def _start_turn_on_first_use(
    workspace: RecordingWorkspace,
    prepared: PreparedRun,
    skills: list[Skill],
    bodies: Mapping[UUID, SkillBody],
    *,
    earlier: EarlierAttachments | None = None,
    can_parse: bool = False,
    checked_earlier: bool = False,
    include_skills: bool = True,
) -> None:
    """Write the run's skills, put back the thread's attachments and take the
    run's snapshot when the sandbox is first used.

    The same steps, in the same order, that a `state` workspace takes while the
    run is prepared - deferred because on a sandbox they are what opens the
    session. Missing required binary skill assets fail the waiting operation;
    terminal run cleanup then releases its workspace. A snapshot that could not
    be taken stays `None`, which posts nothing back.
    """

    async def start() -> None:
        if include_skills:
            prepared.materialised_skills = await materialise_skills(workspace, skills, bodies)
        if earlier is not None:
            await restore_earlier_attachments(workspace, earlier, can_parse=can_parse)
        prepared.earlier_attachments_checked = checked_earlier
        prepared.workspace_at_start = await workspace_snapshot(workspace)

    workspace.prepare_on_first_use(start)


async def _start_agent_skills_on_first_use(
    opened: OpenWorkspace,
    prepared: PreparedRun,
    skills: list[Skill],
    bodies: Mapping[UUID, SkillBody],
) -> None:
    """Keep bound scripts and their proposal baseline in the agent's executor."""

    async def start() -> None:
        prepared.materialised_skills = await materialise_skills(opened.workspace, skills, bodies)

    if isinstance(opened.workspace, RecordingWorkspace):
        opened.workspace.prepare_on_first_use(start)
    else:
        await start()


async def _initialize_project_staging(
    workspace: OpenWorkspace, db: AsyncSession
) -> Callable[[], None] | None:
    """Restore uploads; acknowledge their baseline only after this transaction commits."""
    await workspace.workspace.working_dir()
    if workspace.kind != "state":
        return None
    document = workspace.document
    if document is None:
        raise WorkspaceUnavailableError("The project's stored file document is unavailable.")
    failure = await SandboxWorkspaceService(db).close(workspace, keep_spills=True)
    if failure is not None:
        raise WorkspaceUnavailableError(failure.error.message)
    files, directories = dict(document.files), tuple(document.directories)

    def settled() -> None:
        workspace.opened_files = files
        workspace.opened_directories = directories

    return settled


def _untouched(workspace: OpenWorkspace) -> bool:
    """Whether the run never used its sandbox, so there is nothing in it to collect.

    Listing it to find out would open the session the turn managed without.
    """
    recorder = workspace.workspace
    return isinstance(recorder, RecordingWorkspace) and not recorder.touched


_EARLIER_ATTACHMENTS_BRIEFING = (
    "An earlier turn of this conversation stopped before it finished. Files attached "
    f"to it that are missing from `{UPLOAD_DIR}/` are put back there before your first "
    "use of the workspace this turn, where the workspace takes them - so one may be "
    "there even where an earlier message says it could not be written or processed. "
    f"List `{UPLOAD_DIR}/` before saying a file is missing, and if it is still not "
    "there, say it could not be put back."
)
"""What a run is told when an interrupted turn of its thread left attachments behind (#2481).

The earlier message's own note is history and cannot be rewritten, and it says
there is no file to open; this is what tells the model to look again. Said before
the writes can have happened - on a sandbox they wait for its first use - so it
does not claim they succeeded: a write can still be refused, and is only logged."""


def _with_earlier_attachments_briefing(
    spec: AgentSpec, *, project_files: bool = False
) -> AgentSpec:
    """The spec told that the thread's attachments are put back - see `_EARLIER_ATTACHMENTS_BRIEFING`."""
    briefing = (
        "Missing attachments from an earlier turn are restored in the project's "
        f"`{UPLOAD_DIR}/` directory on first project-file use. Inspect them with "
        "explicit project file tools; they are not copied into the agent's command "
        "workspace. On a mount-enabled private Docker workspace, commands read "
        "the original shared files under the server-provided PROJECT_DIR. Use that "
        "path directly with bound skill scripts; no transfer or second upload is needed."
        if project_files
        else _EARLIER_ATTACHMENTS_BRIEFING
    )
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{briefing}"})


def _with_skills_briefing(spec: AgentSpec, *, deferred: bool = False) -> AgentSpec:
    """The spec told where this run's skills were written.

    Nothing else tells it. The path was only ever discoverable from a skill's own
    body, which made every skill authored against the old root the model's sole
    authority for a location the platform had since changed - and a body that
    still names it sends the model to a directory that is not there. Said once,
    by the side that chooses the path, that text is merely stale.

    Appended like the workspace briefing, and only when something was actually
    materialised: a run whose every write was refused has no files to point at.
    A sandbox's skills are written later, on its first use, so `deferred` says
    where they will be without claiming they are there.
    """
    briefing = _DEFERRED_SKILLS_BRIEFING if deferred else _SKILLS_BRIEFING
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{briefing}"})


class UnavailableSkillNotice(BaseModel):
    """One bound skill a run could not load, as a chat draws it.

    Named only for a person who may view the skill; anyone else reads that a
    skill is unavailable and why, which is all the agent's own answer can rely on.
    """

    model_config = ConfigDict(frozen=True)

    name: str | None = Field(
        description="The skill's name, or `None` where it is gone or not the person's to see"
    )
    reason: UnavailableReason


def _unavailable_skill_label(skill: UnavailableSkill) -> str:
    """How the model's briefing names one unavailable skill and why."""
    if skill.skill is None:
        return "a skill that was deleted"
    why = (
        "the version it is pinned to was deleted"
        if skill.reason == "version_deleted"
        else "the fork it follows was deleted"
    )
    return f"`{skill.skill.name}` ({why})"


def _with_unavailable_skills(spec: AgentSpec, unavailable: Sequence[UnavailableSkill]) -> AgentSpec:
    """The spec told which of its bound skills this run could not load.

    They are absent from the skill list, so without this a model asked for one
    has nothing to go on but its own guess at the procedure.
    """
    if not unavailable:
        return spec
    briefing = (
        "These skills are bound to you but could not be loaded for this run: "
        + "; ".join(_unavailable_skill_label(skill) for skill in unavailable)
        + ". They are not in your skill list. If the task needs one, say that it is "
        "unavailable and that the agent needs republishing, rather than improvising "
        "its procedure."
    )
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{briefing}"})


class PersonalServiceGap(BaseModel):
    """One personal MCP service a turn cannot reach, as a surface draws it.

    The same fact the model is briefed with, carried to the person: which
    service, and why. The catalog key rather than a built URL, because the surface
    owns where the remedy lives - the chat resolves the catalog entry and
    navigates in the app, and a channel builds the absolute link beside its other
    URLs. A runner that built `{FRONTEND_URL}/mcp-servers` quoted a path the
    console no longer serves under a locale prefix (#1444).
    """

    model_config = ConfigDict(frozen=True)

    catalog_key: str
    name: str = Field(
        description="As the catalog names it; the key where the catalog no longer holds it"
    )
    gap: PersonalServiceGapKind


def personal_service_gap(unavailable: UnavailablePersonalService) -> PersonalServiceGap:
    """One gap as the model is briefed with it and the surface draws it.

    Named after the catalog entry where there is one, so the person reads
    "Notion" rather than the key. Where the remedy is reached from is the
    surface's to decide, not this function's.
    """
    entry = mcp_catalog_entry(unavailable.catalog_key)
    return PersonalServiceGap(
        catalog_key=unavailable.catalog_key,
        name=unavailable.catalog_key if entry is None else entry.name,
        gap=unavailable.gap,
    )


_PASSING_GAPS = (UnavailableUnreachableServer, UnavailablePrefixCollision)
"""Gaps decided by which servers answered this turn's probe. A collision is one of
them: with either server down, the other is attached and nothing collides."""


def _turn_notices(gaps: Sequence[UnavailableBinding], surface: RunSurface) -> list[str]:
    """The gaps that hold for this turn only, stated outside the system prompt.

    A provider binds its prompt cache and the model's thinking to the system
    prompt, so one missed probe must not change it.
    """
    return [
        _binding_gap_briefing(gap, surface, sender_present=False)
        for gap in gaps
        if isinstance(gap, _PASSING_GAPS)
    ]


def _with_personal_service_gaps(
    spec: AgentSpec,
    gaps: Sequence[UnavailableBinding],
    surface: RunSurface,
    *,
    sender_present: bool = False,
    stranger: bool = False,
) -> AgentSpec:
    """The spec told which of its bound servers this person cannot reach, and why.

    A binding with nothing to speak through is skipped, and a skipped server is
    invisible to the model: it answers as though the agent never had Notion, and
    the person asking concludes the agent is broken. One paragraph per gap turns
    that into an answer they can act on. Appended per run with `model_copy`, like
    a binding's prompt, because it is true of this person and not of the published
    version. It holds until they act, so it may sit in the system prompt; what can
    change from one turn to the next is `_turn_notices`.
    """
    gaps = [gap for gap in gaps if not isinstance(gap, _PASSING_GAPS)]
    if not gaps:
        return spec
    added = "\n\n".join(
        _binding_gap_briefing(gap, surface, sender_present=sender_present, stranger=stranger)
        for gap in gaps
    )
    return spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{added}"})


ACCOUNT_NOTES_RULE = (
    "Some services are reached through several accounts, and the account notes say "
    "which tool prefix acts as which account. Use the account the person means; if it "
    "is unclear which, ask before acting."
)


def _with_account_notes(
    spec: AgentSpec, notes: Sequence[AccountNote]
) -> tuple[AgentSpec, list[StandingText]]:
    """The spec told how to choose an account, and the notes saying which prefix is which.

    Two Outlook accounts are `outlook_send` and `outlook_info_send` to the
    model, and nothing in those names says which one is the company mailbox -
    so the run names each account beside its prefix and asks the model to use
    the one the person means (#2125). Per run, like the gaps: which accounts a
    person holds is true of this message, not of the published version. The
    labels are members' writing, so the notes are a standing text of their own.
    """
    if not notes:
        return spec, []
    services: dict[str, list[AccountNote]] = {}
    for note in notes:
        services.setdefault(note.service, []).append(note)
    lines = [
        f"{service} is reached through {len(held)} accounts: "
        + "; ".join(
            f"tools starting `{note.prefix}_` act as "
            + (
                f"this person's own account {note.account!r}"
                if note.whose == "personal"
                else f"the organization's account {note.account!r}"
            )
            for note in held
        )
        + "."
        for service, held in services.items()
    ]
    return (
        spec.model_copy(update={"instructions": f"{spec.instructions}\n\n{ACCOUNT_NOTES_RULE}"}),
        [StandingText("account_labels", "\n\n".join(lines))],
    )


def _connect_on_use(
    unavailable: Sequence[UnavailableBinding],
    *,
    refs: Sequence[McpServerRef],
    user_id: UUID | None,
    organization_id: UUID | None = None,
    request_connection: ConnectionCallback | None,
    taken_names: Mapping[str, str],
) -> tuple[ConnectOnUse | None, list[UnavailableBinding]]:
    """Split the gaps into those the run offers to connect on use and those it briefs.

    Only a personal service the person talking could put right, and only where
    a surface can hold the run while they do. Everything else - a prefix
    collision, a turn with nobody to speak as, a surface that cannot wait - is
    briefed exactly as before.
    """
    if request_connection is None or user_id is None:
        return None, list(unavailable)
    personal = {ref.catalog_key: ref for ref in refs if isinstance(ref, PersonalMcpServerRef)}
    pending: list[PendingService] = []
    briefed: list[UnavailableBinding] = []
    for gap in unavailable:
        if not isinstance(gap, UnavailablePersonalService) or gap.gap == "nobody_to_speak_as":
            briefed.append(gap)
            continue
        request = ConnectionRequest(
            catalog_key=gap.catalog_key, name=personal_service_gap(gap).name, gap=gap.gap
        )
        resolve = partial(
            connect_personal_toolset,
            personal[gap.catalog_key],
            user_id=user_id,
            organization_id=organization_id,
            taken_names=taken_names,
        )
        pending.append(PendingService(request=request, resolve=resolve))
    if not pending:
        return None, briefed
    return ConnectOnUse(services=pending, request_connection=request_connection), briefed


def _binding_gap_briefing(
    gap: UnavailableBinding, surface: RunSurface, *, sender_present: bool, stranger: bool = False
) -> str:
    """One paragraph for a binding this turn could not honour, model-facing."""
    if isinstance(gap, UnavailablePlatformServer):
        return (
            f"This platform's own tools ({PLATFORM_MCP_PREFIX}_*) are not available this "
            "turn: they act as the person you are talking to, and nobody signed in is "
            "behind this message. If asked about the platform itself, say you cannot "
            "look it up from here rather than guessing."
        )
    if isinstance(gap, UnavailablePrefixCollision):
        if gap.server == gap.kept:
            # Same name on both sides - an organization connection and a personal
            # binding both called `notion` - so naming the server would tell the
            # model that what it holds is both attached and unavailable.
            return (
                f"Two of this agent's bindings are both called {gap.server} - "
                f"{gap.server_binding} and {gap.kept_binding} - and reduce to one tool prefix "
                f"{gap.prefix!r}, which two servers cannot share, so only {gap.kept_binding} is "
                f"attached this turn. The {gap.server} tools you have are that one's. If asked "
                f"for something only the other could do, say that the agent's other {gap.server} "
                "binding is not attached because two of its servers collide under one name, "
                "which the agent's author resolves by renaming one connection."
            )
        return (
            f"The {gap.server} server ({gap.server_binding}) is not available this turn: it and "
            f"{gap.kept} ({gap.kept_binding}) both reduce to the tool prefix {gap.prefix!r}, and "
            f"two servers cannot share one - so only {gap.kept} is attached. If asked for anything "
            f"in {gap.server}, say it is not available because two of this agent's servers collide "
            "under one name, which the agent's author resolves by renaming one connection."
        )
    if isinstance(gap, UnavailableUnreachableServer):
        return unreachable_briefing(gap.server, binding=gap.binding, held_by=gap.held_by)
    return _personal_gap_briefing(
        personal_service_gap(gap), surface, sender_present=sender_present, stranger=stranger
    )


def _servers_pointer(surface: RunSurface, *, connect_key: str | None = None) -> str:
    """Where to send the person to fix a personal-service gap, phrased for the surface.

    A channel reader is in Slack with no session, so the pointer is the absolute
    link, built beside the other channel URLs; a console reader is already in the
    app, so the page is named in words. Only a service nobody has connected takes
    `?connect=`, which opens the connect flow - the other gaps are about an account
    already held, where it would mint a second one.
    """
    if surface in _CHANNEL_SURFACES:
        return f"point them at {mcp_servers_link(connect_key)}"
    return "send them to the MCP servers page"


def _personal_gap_briefing(
    gap: PersonalServiceGap, surface: RunSurface, *, sender_present: bool, stranger: bool = False
) -> str:
    bound = f"{gap.name} is bound to the account of whoever is talking to you"
    if stranger:
        # Somebody with no account here cannot be sent to link one or to connect a
        # service: the tools are simply not available to them.
        return (
            f"{bound}, and the person writing has no account here, so the {gap.name} tools "
            f"are not available. If asked for anything in {gap.name}, say so plainly rather "
            "than attempting a workaround."
        )
    if gap.gap == "nobody_to_speak_as":
        if surface in _CHANNEL_SURFACES:
            return (
                f"{bound}, and this message came from a chat account nobody has linked to a "
                f"person here, so the {gap.name} tools are not available for it. If asked for "
                f"anything in {gap.name}, explain: {LINK_ACCOUNT_INSTRUCTION}"
            )
        if sender_present:
            return (
                f"{bound}, and although they are signed in, this run does not act as their "
                f"account, so the {gap.name} tools are not available here. If asked for anything "
                f"in {gap.name}, say so plainly rather than attempting a workaround."
            )
        return (
            f"{bound}, and nobody is signed in on this surface, so the {gap.name} tools are not "
            f"available here. If asked for anything in {gap.name}, say so plainly rather than "
            "attempting a workaround."
        )
    if gap.gap == "unauthorized":
        return (
            f"{bound}, and this person's own {gap.name} connection no longer authorizes, so its "
            f"tools are not available for this message. If asked for anything in {gap.name}, say "
            f"so and {_servers_pointer(surface)} to authorize their {gap.name} connection again, "
            "under You."
        )
    return (
        f"{bound}, and this person has not connected their own {gap.name} yet, so its tools are "
        f"not available for this message. If asked for anything in {gap.name}, say so and "
        f"{_servers_pointer(surface, connect_key=gap.catalog_key)} to connect it, then ask again."
    )


def _service_access_status(gap: PersonalServiceGap, surface: RunSurface) -> ServiceAccessStatus:
    if gap.gap == "nobody_to_speak_as":
        steps = (
            (
                "Open a direct message with this bot and send plain `link` without a slash.",
                "Sign in to AgenticOS and confirm the private identity link. Never post that link in a room.",
                f"Connect or authorize your own {gap.name} account on the MCP servers page under You.",
                "Return to the original thread and ask again.",
            )
            if surface in _CHANNEL_SURFACES
            else (
                "Use a signed-in personal conversation; this surface does not act as your personal account.",
            )
        )
        return ServiceAccessStatus(
            service=gap.catalog_key,
            name=gap.name,
            reason="identity_not_linked",
            required_steps=steps,
        )
    return ServiceAccessStatus(
        service=gap.catalog_key,
        name=gap.name,
        reason=gap.gap,
        required_steps=(
            f"Authorize your existing {gap.name} connection again under You."
            if gap.gap == "unauthorized"
            else f"Connect your own {gap.name} account under You.",
            "Return to the original thread and ask again.",
        ),
        settings_url=mcp_servers_link(gap.catalog_key if gap.gap == "not_connected" else None),
    )


ASIDE_PREFIX = (
    "A side question about this conversation, asked while you are still working on "
    "the task. Answer it briefly from what has been said so far. Do not continue, "
    "repeat or redo the task, and do not promise to."
)
"""How a question on the side of a running task is put to the model (#2087)."""


def _answer_only(spec: AgentSpec) -> AgentSpec:
    """The spec with everything that acts or looks things up taken away (#2087).

    For a question asked on the side of a run still working: it is answered from
    the conversation so far, and it must not touch the world the main run is in
    the middle of changing - a second set of tool calls against the same
    workspace or mailbox, racing the first, is exactly what "without derailing
    it" rules out. What stays is what shapes the answer's voice: the
    instructions, the context files, the model and its reasoning effort - and the guardrails, which
    have no tools and screen what the question carries in and the answer out.
    """
    return spec.model_copy(
        update={
            "capabilities": [
                binding for binding in spec.capabilities if binding.id in {"guardrails", "thinking"}
            ],
            "mcp_servers": [],
            "subagents": [],
            "skill_ids": [],
            "collection_ids": [],
        }
    )


def _organization_mcp_only(spec: AgentSpec) -> AgentSpec:
    """An unattended channel turn can use the agent's organization accounts only."""
    return _answer_only(spec).model_copy(
        update={
            "mcp_servers": [ref for ref in spec.mcp_servers if isinstance(ref, OrgMcpServerRef)]
        }
    )


def _with_channel_tools(spec: AgentSpec, exposure: AgentExposure | None) -> AgentSpec:
    """The spec with the lookups *this* binding grants, if it grants any.

    The one capability whose binding is not in the published spec, and the
    reason is the same one that put `prompt` on the exposure: an agent can
    answer on two Mattermost servers and three Slack workspaces, and "may it
    read what was said in this channel" has a different answer on the internal
    one and the customer one. A field on the spec has one answer for all five.

    So it is assembled here, per run, from the row that admitted the message -
    and it goes through `AgentSpec.capabilities` rather than straight into
    `resources` on purpose. That is what keeps these tools ordinary: gateable by
    the approval policy, renameable by a binding, and visible to
    `approval_required_tools`, all of which read the spec. The copy is local to
    this run; `model_copy` leaves the stored spec alone, and publishing refuses
    a stored spec that tries to carry this capability itself.
    """
    from app.agents.capabilities import get as get_capability

    inbound = get_capability(CHANNEL_TOOLS_CAPABILITY_ID).tool_ids
    granted = [] if exposure is None else [tool for tool in exposure.tools or [] if tool in inbound]
    if not granted:
        return spec
    binding = CapabilityBindingSpec(
        id=CHANNEL_TOOLS_CAPABILITY_ID,
        config={"tools": granted},
        tool_approval={"send_channel_file": "required"} if "send_channel_file" in granted else {},
    )
    return spec.model_copy(update={"capabilities": [*spec.capabilities, binding]})


@dataclass
class _RunBudget:
    """The run's budget guard, once the build has produced one.

    A delegate is built with `shared_budget=` the parent's guard - that is what
    puts a delegation's spend under the parent's caps and into the parent's
    ledger. The guard is a product of `build_agent`, and the resolved delegates
    have to be *inside* the `resources` that same call reads, so there is no
    ordering in which a delegate's build closure could be handed the guard
    directly. It reads this instead, at the moment the model actually delegates,
    which is always after the assignment in `_assemble`.

    The same shape, and the same reason, as
    :attr:`~app.agents.subagent_runtime.SubagentRuntime.ledger`.
    """

    guard: BudgetGuard | None = None


@dataclass
class _ModelCatalog:
    """The organization's models, listed once per run and resolved as needed.

    Which of them a level offers depends on the spec delegating (a ChatGPT
    sign-in only when that spec names it), so the rows are kept rather than one
    finished answer, and each profile is resolved the first time a level offers
    it.
    """

    rows: list[ModelProfile] | None = None
    """Every profile in the organization, or `None` until first read."""

    resolved: dict[UUID, ModelRequestSpec | None] = field(default_factory=dict)
    """Each profile resolved so far, by id - `None` for one that did not resolve."""


class _PersonalMcpCheck(Protocol):
    async def __call__(self, *, delegates: frozenset[UUID] = frozenset()) -> None:
        """Validate the original credential and every discovered delegate it may reach."""


@dataclass
class _PersonalMcpDelegation:
    """One original credential for personal connections and MCP member assertions."""

    validate: _PersonalMcpCheck
    required: bool = False
    shares_identity: bool = False
    discovered_agents: set[UUID] = field(default_factory=set)

    async def require_for(self, refs: Sequence[McpServerRef]) -> None:
        self.required = self.required or any(isinstance(ref, PersonalMcpServerRef) for ref in refs)
        await self.check()

    async def check(self) -> None:
        if self.required:
            await self.check_identity()

    async def check_identity(self) -> None:
        await self.validate(delegates=frozenset(self.discovered_agents))


@dataclass(frozen=True)
class _Delegation:
    """What every level of one run's delegation tree is resolved against.

    One object rather than ten parameters threaded through four methods: all of
    it belongs to the *run* rather than to the delegate being resolved, and an
    argument list that long is how a `run_id` ends up where a `conversation_id`
    was meant to go.
    """

    ctx: Principal
    models_ctx: Principal
    """Who the tree's models are resolved for - whose ChatGPT sign-in they may spend.

    `ctx` except on a resume, where `ctx` is the approver's and this is the run's
    own person, as `_assemble` resolves the run's own model: releasing somebody's
    run must neither lend its delegates the approver's subscription nor refuse
    them the owner's."""

    run: AgentRun
    allow_mcp_apps: bool
    """The root admission, inherited unchanged by every delegate."""

    surface: RunSurface
    """Where the run came from, for the briefing a delegate gets on a personal
    service nobody can speak through - the remedy differs between a chat channel
    and an API key."""

    agent_id: UUID
    """The agent that started the run. An inline specialist is built under it,
    having no id of its own."""

    user_id: str | None
    user_name: str | None

    runs_as_agent: bool
    """Whether the run acts as its agent and as no member: no delegate of it mints a
    platform credential, however the run's context is filled."""

    personal_mcp_user_id: UUID | None
    """Whose own MCP connections a personal binding speaks through.

    The person who wrote the message, and `None` where nobody did. Here rather
    than derived per delegate because it is a fact about the *run*: a delegate
    answers the same person its parent does, at every level of the tree.
    """

    sender_present: bool
    """Whether a signed-in person is behind the run though it may not act as them.

    A fact about the run, like `personal_mcp_user_id`: it separates an API call a
    person made with their own token from a surface with nobody on it, so a
    delegate's gap briefing does not tell a signed-in caller that nobody is
    signed in (#1445).
    """

    approvals: ApprovalChannel
    budget: _RunBudget

    render_variables: Callable[[AgentSpec], AgentSpec]
    """Fills a delegate's `{{variables}}` with this run's facts, as the run's own
    agent had its filled (#2065)."""

    record: DelegationRecorder
    """One recorder for the whole tree, because there is one run row to hang a
    delegation off. A nested delegation's row points at the run somebody started
    rather than at its immediate caller's - which does not exist yet while the
    grandchild is running, and would never exist for an inline specialist."""

    queued: list[RecordedDelegation]
    """Where the recorder leaves a finished delegation for `finish` to write."""

    recorders: list[tuple[UUID, RunRecorder]]
    """Where each delegate built for this run leaves its agent id and request recording."""

    attribution: dict[UUID, ModelRequestSpec]
    """Which model each pinned delegate resolved to, keyed by version id.

    Filled while the tree is resolved and read when a delegation is recorded, so
    a child row names the model that actually answered instead of leaving the
    cost dashboard to group it under "not recorded". Keyed by version rather than
    by name, because a name is only unique within one level of the tree.
    """

    runtimes: list[SubagentRuntime]
    """Every runtime the tree produced, for the one assignment they all need."""

    stash: DelegationStash
    """One stash for the whole tree, because a delegation three levels down parks
    the run somebody started and is continued from that run's stored state."""

    test_connections: _TestConnections
    """The run's environment overrides, which every level of the tree honours."""

    isolation: RunIsolation | None
    """The run's isolation, when it is an eval, which every level of the tree is under."""
    personal_model_root: AgentSpec
    """The model selected in the root chat; delegates cannot widen personal spending."""
    with_the_person: bool
    read_alone: bool
    quotes_others: bool
    """The root run's audience terms for its MCP servers (`build_toolsets_for_agent`).

    A delegate's answer reaches the same readers as its caller's, so it waives no
    confirmation the run could not, reads nothing personal the room would see, and
    asks before every write where the run's input quotes other people."""
    personal_mcp: _PersonalMcpDelegation | None = None
    identity_subject: McpIdentitySubject | None = None
    model_member: MemberSource | None = None
    """Whom the run's model requests are for: the run's member at every level of
    the tree, so a delegate's gateway is told the same person its caller's is."""
    personal_models_blocked: bool = False
    """Public input, voice or a local model replacement cannot spend personal keys."""
    output_screen: ScreenedStream | None = None
    """The run's own output check, for what every level of the tree streams."""

    answering_call: VoiceOptions | None = None
    """The call the tree works for, when a call's text twin delegates (#54).

    A delegate in a call cannot park on an approval - nobody resumes a call - so
    each one settles its own gated calls with the caller, as the twin does.
    Parked instead, the delegate's approval would surface as one on the twin's
    `task` call, which no approval row answers."""

    request_computer_access: ComputerAccessCallback | None = None
    computer_resources: Mapping[str, object] = field(default_factory=dict)

    routine_check: RoutineCheck | None = None
    routine_action_check: RoutineToolCheck | None = None
    routine_sources: dict[UUID, McpSourceIdentity] | None = None

    catalog: _ModelCatalog = field(default_factory=_ModelCatalog)
    """The organization's model catalog, read at most once and only if asked for.

    What a specialist a model invented may run on comes out of it per level - see
    :meth:`AgentRunnerService._model_catalog`, which is the only reader.

    Shared across the tree because the rows are a fact about the organization,
    not about a level, and resolving one costs a vault unseal. Two nested levels
    that both allow dynamic specialists would otherwise pay for it twice.
    """


def _personal_mcp_check(
    key_id: UUID, *, user_id: UUID, organization_id: UUID, agent_id: UUID
) -> _PersonalMcpCheck:
    async def check(*, delegates: frozenset[UUID] = frozenset()) -> None:
        async with get_independent_db_context() as db:
            current = await ApiKeyService(db).personal_mcp_context(
                key_id, organization_id=organization_id, user_id=user_id
            )
            registry = AgentRegistryService(db)
            root = await registry.get(current, agent_id, perm=Perm.AGENTS_RUN)
            if root.status != AgentStatus.PUBLISHED.value:
                raise AuthorizationError(message="The root agent is no longer published")
            for delegate_id in delegates:
                delegate = await registry.get(current, delegate_id, perm=Perm.AGENTS_RUN)
                if delegate.status != AgentStatus.PUBLISHED.value:
                    raise AuthorizationError(
                        message="The discovered delegate is no longer published"
                    )

    return check


def _catalog_delegate_access(ctx: Principal, agent_id: UUID) -> Callable[[], Awaitable[None]]:
    async def check() -> None:
        from app.services.authz import PrincipalService

        if ctx.user_id is None or not ctx.runs_for_member:
            raise AuthorizationError(message="Discovered delegates need an identified member")
        async with get_db_context() as db:
            principal = await PrincipalService(db).for_member(
                organization_id=ctx.organization_id, user_id=ctx.user_id
            )
            current = principal
            if current is None:
                raise AuthorizationError(message="The delegation's member is no longer active")
            # Only a loss refuses. The chat socket builds its principal from the
            # membership row alone, so a deployment admin runs there without the
            # flag; reading it back from the user must neither refuse them nor
            # lend the delegate more than the run itself holds. Keep the run's
            # execution (and deployment-admin fact): for_member defaults to
            # request, which would re-admit app-admin bypass on a deferred job.
            if (current.active_member_role or "") != (ctx.active_member_role or "") or (
                ctx.account_is_app_admin and not current.account_is_app_admin
            ):
                raise AuthorizationError(message="Delegation authority changed; start a new run")
            current = replace(
                current,
                account_is_app_admin=ctx.account_is_app_admin,
                deployment_admin_granted=ctx.deployment_admin_granted,
                execution=ctx.execution,
                credential=ctx.credential,
                impersonator_id=ctx.impersonator_id,
                api_key_id=ctx.api_key_id,
                key_scopes=ctx.key_scopes,
                key_internal=ctx.key_internal,
            )
            agent = await AgentRegistryService(db).get(current, agent_id, perm=Perm.AGENTS_RUN)
            if agent.status != AgentStatus.PUBLISHED.value:
                raise AuthorizationError(message="The discovered delegate is no longer published")

    return check


def _register_runtime(
    delegation: _Delegation,
    subagents: list[ResolvedSubagent],
    *,
    depth_remaining: int,
    depth: int,
    dynamic: DynamicSpecialists | None,
) -> SubagentRuntime:
    """One level of the tree, and a note that its ledger is still owed.

    Collected rather than returned up the recursion because every level shares
    the run's single ledger: that makes one assignment to make, in one place,
    with nowhere for a nested level to be forgotten. The stash is shared for the
    same reason and can be handed over here, because it is not a product of the
    build.

    `depth` is how many delegations deep the agent holding this runtime already is,
    told rather than computed - see :attr:`SubagentRuntime.depth`.

    `dynamic` is per level and not inherited: whether an agent may invent a
    specialist is its own spec's `allow_dynamic`, so a delegate that switched it on
    gets it whatever its caller said, and one that did not is not handed its
    caller's permission.
    """
    runtime = SubagentRuntime(
        subagents=tuple(subagents),
        record=delegation.record,
        depth_remaining=depth_remaining,
        depth=depth,
        dynamic=dynamic,
        stash=delegation.stash,
        output_screen=delegation.output_screen,
    )
    delegation.runtimes.append(runtime)
    return runtime


def _delegate_builder(
    delegation: _Delegation,
    *,
    spec: AgentSpec,
    model: ModelRequestSpec,
    agent_id: UUID,
    resources: dict[str, Any],
    secrets: Mapping[UUID, StorableSecret],
    extra_toolsets: list[AbstractToolset[Any]],
    test_bindings: frozenset[str] = frozenset(),
    reviewer_models: Mapping[UUID, ModelRequestSpec] | None = None,
    provider_session_scope: tuple[str, ...] | None = None,
    version_id: UUID | None = None,
) -> Callable[[], PydanticAgent[Any, Any]]:
    """A closure that builds one delegate, with nothing left to look up.

    Everything the database can answer has been answered by the time this
    returns - the model profile, the collections, the skills, the secrets, the
    MCP toolsets - so what the closure does is CPU work and Pydantic AI. That is
    what makes it safe to call from inside a tool call, on a session the whole run
    shares.

    Lazy because a delegate the model never calls must cost nothing: building one
    constructs every capability it has and instruments the agent. The capability
    calls this at most once per run and caches the result, which a stateless
    Pydantic AI agent makes correct for a fan-out of ten calls to one delegate.
    """

    def build() -> PydanticAgent[Any, Any]:
        effective, computer_on_use = _defer_computer_access(
            delegation.render_variables(spec),
            callback=delegation.request_computer_access,
            device_available=bool(delegation.computer_resources),
            coding_available=_coding_available(delegation.computer_resources),
        )
        own_resources = dict(resources)
        own_resources[RUN_COUNTS_RESOURCE] = delegation.stash.live
        if delegation.routine_action_check is not None:
            # Dynamic specialists have no materialized source namespace, but are delegates too.
            own_resources.setdefault("routine_behavior_namespace", "delegate:dynamic")
        if any(_computer_requirements(spec)):
            own_resources.update(delegation.computer_resources)
        from app.services.conversation_environment_delegates import (
            NESTED_DESKTOP_AUTHORITY,
            NestedDesktopAuthority,
        )

        nested_authority = own_resources.get(NESTED_DESKTOP_AUTHORITY)
        if isinstance(nested_authority, NestedDesktopAuthority):
            desktop_driver = nested_authority.for_child(
                effective,
                secrets,
                agent_id=agent_id,
                version_id=version_id,
            )
            if desktop_driver is not None:
                own_resources["conversation_desktop"] = desktop_driver
        built = build_agent(
            _with_execution_environment(effective, None, stranger=delegation.runs_as_agent),
            model,
            organization_id=delegation.ctx.organization_id,
            agent_id=agent_id,
            agent_version_id=version_id,
            run_id=delegation.run.id,
            run_started_at=delegation.run.started_at or delegation.run.created_at,
            conversation_id=delegation.run.conversation_id,
            provider_session_scope=provider_session_scope,
            user_id=delegation.user_id,
            user_name=delegation.user_name,
            granted_scopes=DEFAULT_GRANTED_SCOPES,
            resources=own_resources,
            secrets=secrets,
            extra_toolsets=extra_toolsets,
            extra_capabilities=(
                *guard_for(delegation.routine_check, agent_id=agent_id),
                *(() if computer_on_use is None else (computer_on_use,)),
                # Only a delegate sharing the project workspace; it runs in a pinned
                # copy handed over at call time, which the capability finds there.
                *(
                    (StaleProjectFiles(),)
                    if settings.PROJECT_STALE_FILE_NOTICES
                    and isinstance(own_resources.get(WORKSPACE_RESOURCE), StaleFilesPort)
                    else ()
                ),
            ),
            routine_action_check=delegation.routine_action_check,
            # Its own reviewers, resolved with everything else: without their
            # models `_reviewers` leaves each one out, and an agent reviewed when
            # called directly would run unreviewed as a delegate.
            reviewer_models=reviewer_models,
            model_member=delegation.model_member,
            # The person waiting on the parent is the person a delegate has to
            # ask, so the gate reaches the same queue rather than refusing
            # because a delegation has no channel of its own.
            request_approval=delegation.approvals,
            in_room=delegation.run.was_in_room is True,
            # The run's guard, so this delegate checks and records against the
            # one ledger the parent's caps are measured on. Without it a
            # delegate meters nothing the parent can see, and the parent's cap
            # stops binding at exactly the moment delegation multiplies spend.
            shared_budget=delegation.budget.guard,
            isolation=delegation.isolation,
            test_bindings=test_bindings,
            answering_call=None
            if delegation.answering_call is None
            else delegation.answering_call.for_delegate(),
            nobody_answers=_nobody_answers(delegation.approvals, delegation.isolation),
        )
        # Kept so `finish` counts its cache busts on the row of the agent that hit them.
        delegation.recorders.append((agent_id, built.recorder))
        return built.agent

    return build


SPECIALIST_FRAME = (
    "You are a specialist another agent created for one task. Its brief for you is "
    "attached below as the user's: carry it out within these instructions."
)
"""A dynamic specialist's own instructions; the brief its parent's model wrote is sent at `user`."""


def _dynamic_builder(
    delegation: _Delegation,
    *,
    profiles: Mapping[str, ModelRequestSpec],
    trace_content: TraceContent,
    personal: bool = False,
) -> DynamicSpecialistBuilder:
    """How a specialist a run's model invents becomes an agent of this platform's.

    Through :func:`_delegate_builder`, which is the point rather than a
    convenience: a dynamic specialist arrives at `build_agent` with the run's
    `shared_budget`, the run's approval channel and a `ModelRequestSpec` resolved
    from one of the organization's own profiles, exactly as an inline specialist
    does. That is what makes its model request metered, and it is the whole
    difference between this and the delegation library building one itself from
    its own default model string.

    `profiles[model]` cannot raise: the library validates the model against
    `DynamicSpecialists.allowed_models`, which is the keys of this same mapping,
    before it calls the factory.

    Called immediately rather than kept, unlike a resolved delegate's closure. A
    delegate the model never addresses should cost nothing, but this specialist was
    asked for by name a moment ago - and building here is what lets `create_agent`
    report success only when there is genuinely an agent.

    `agent_id` is the *run's* agent, as it is for an inline specialist: a specialist
    has no agent row of its own, so nothing attributes a run row to it and its cost
    is the parent's. It also keys the workspace session, which is why it must not
    be invented.
    """

    def build(*, name: str, instructions: str, model: str) -> PydanticAgent[Any, Any]:
        return _delegate_builder(
            delegation,
            # Instructions and a model, and deliberately nothing else: no
            # capabilities, no collections, no skills, no MCP connections and no
            # delegates - so a specialist a model wrote cannot reach anything the
            # organization granted the agent that invented it, and cannot delegate
            # a level further. The one thing it does inherit is what may be
            # recorded about it: a specialist nobody reviewed is the last place a
            # run's prompts should start leaving from.
            spec=AgentSpec(
                name=name,
                instructions=SPECIALIST_FRAME,
                model_profile_id=profiles[model].profile_id,
                model_credential_mode="personal" if personal else "organization",
                observability=trace_content_block(trace_content),
            ),
            model=profiles[model],
            agent_id=delegation.agent_id,
            provider_session_scope=("dynamic", str(delegation.agent_id), name),
            resources={
                "kb_collection_names": [],
                "kb_vector_scopes": {},
                "skills": [],
                CONTEXT_FILES_RESOURCE: [],
                STANDING_TEXTS_RESOURCE: [StandingText("specialist_instructions", instructions)],
            },
            secrets={},
            extra_toolsets=[],
        )()

    return build


class RoutineBudgetSpent(BudgetExceeded):
    """A parked fire resumed once its routine's month is spent, refused as a skipped fire is.

    A fire still running when the limit is crossed finishes; a parked one has not
    started its continuation, so it waits for the next month like a new fire.
    """

    def __init__(self, *, limit_usd: Decimal, spent_usd: Decimal) -> None:
        super().__init__(limit_usd=limit_usd, spent_usd=spent_usd, scope=BudgetScope.RUN)
        self.args = (
            f"Routine monthly budget exhausted: ${spent_usd:.4f} spent of {usd(limit_usd)} limit",
        )


def _spend_already_booked(
    run: AgentRun, *, parked_at: datetime, unpriced_usage_is_off_cap: bool = False
) -> tuple[SpendEntry, ...]:
    """A resumed run's opening balance.

    A resumed run keeps its own row, so its ledger has to start with what the
    run already spent. Otherwise finishing it would overwrite the cost with only
    what the continuation cost, and the per-run budget would reset every time
    somebody approved something - which is exactly the run a budget is for.

    Booked when the run parked: an hourly cap counts it only while that is still
    the current hour.
    """
    balance = SpendEntry(
        model_name=run.model_label or "unknown",
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cache_read_tokens=run.cache_read_tokens or 0,
        cache_write_tokens=run.cache_write_tokens or 0,
        cost_usd=run.cost_usd,
        priced=not run.cost_is_partial or unpriced_usage_is_off_cap,
        booked_at=parked_at,
    )
    if not unpriced_usage_is_off_cap:
        return (balance,)
    # Keep known spend in the cap and carry the partial-cost flag separately.
    return (
        balance,
        SpendEntry(
            model_name=balance.model_name,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal(0),
            priced=False,
            booked_at=parked_at,
            counts_toward_cap=False,
        ),
    )


def _unknown_spend(model_name: str) -> SpendEntry:
    """An entry that costs nothing and makes the run's total a floor."""
    return SpendEntry(
        model_name=model_name, input_tokens=0, output_tokens=0, cost_usd=Decimal(0), priced=False
    )


@dataclass(frozen=True)
class _RecordedState:
    """What an earlier turn of a conversation left for the next one to seed from.

    Three fields off one row, named rather than positional: they were a tuple of
    two, and a third would have made every call site count commas to find out
    which value it was reading.
    """

    overhead: int | None
    reminder_state: dict[str, Any] | None
    plan: list[dict[str, Any]] | None


def _observability_of(stored: dict[str, Any]) -> ObservabilitySpec | None:
    """The observability block of a stored spec, without validating the rest of it.

    One block out of the document rather than `AgentSpec.model_validate`, because
    a spec that has stopped validating - a capability dropped in a deploy, a
    narrowed rule - is exactly the agent somebody is trying to read a trace for.
    Refusing them the link would make a debugging aid fail on the runs that need
    debugging.
    """
    block = stored.get("observability")
    if not isinstance(block, dict):
        return None
    try:
        return ObservabilitySpec.model_validate(block)
    except ValidationError:
        logger.warning("run_trace_observability_unreadable")
        return None


@dataclass(frozen=True)
class RunSegment:
    """One execution of a run, and what it did while it lasted.

    A run is executed once when it is started and once more every time somebody
    approves what it parked on, so "the run" and "this execution of it" are
    different things and only the second one knows what the model just called.

    `tool_calls` is that difference made available to a caller. The resume
    endpoint is why it exists: a continuation runs over HTTP rather than the
    socket a conversation streams, so its `tool_call` frames reach nobody, and a
    client that was handed only the answer had no way to draw the steps that
    produced it. Approving a call showed nothing happening and then asked for a
    second approval nothing on screen accounted for.

    Attributes:
        output: What the agent answered, empty when it parked again or stopped.
        structured: The answer as an object, when the run answered in an
            `output_schema`; its text is then that object shown as JSON.
        run: The run row, as `finish` left it.
        tool_calls: What this execution called, in order, each with what came
            back - `None` on the call the run is now parked on.
        settled: What the calls it *inherited* returned, by tool call id. A resume
            runs the call somebody approved, and that call was made by the previous
            execution - so its return arrives here without it, and it belongs to a
            step already on screen rather than to a new one.
    """

    output: str
    run: AgentRun
    tool_calls: list[RecordedToolCall]
    settled: dict[str, str]
    structured: dict[str, Any] | None = None
    delegations: tuple[RecordedDelegation, ...] = ()
    """Published delegates settled in this segment, independent of the parent pause."""
    channel_destination: ChannelDestination | None = None
    generated_files: frozenset[str] = frozenset()
    """Leaf names actually stored by this run, never inferred from tool result text."""
    message_id: UUID | None = None
    outbound: tuple[OutgoingAttachment, ...] = ()
    settled_visibility: Mapping[str, ToolUIVisibility] = field(default_factory=dict)
    """How the agent's author hid each call in `settled`, by tool call id; public calls are absent."""


def _settled_visibility(
    settled: Mapping[str, str], identities: Mapping[str, ToolIdentity]
) -> dict[str, ToolUIVisibility]:
    return {
        call_id: visibility
        for call_id in settled
        if (visibility := identities.get(call_id, ToolIdentity()).ui_visibility) is not None
    }


def failed_run_error(run: AgentRun, exc: Exception) -> RunFailedError:
    """The refusal naming a run that failed once it started (#2121).

    `run.error` is our own sentence, written by `_run` from the exception; the
    exception itself is not put on the wire. A fallback chain whose every model
    failed arrives as a group of model errors, and is the model's failure too.
    The conversation is named where there is one: a key's run opened it, and
    without the id a retry could only open another.
    """
    kind = ModelCallFailedError if _only_model_errors(exc) else RunFailedError
    details: dict[str, str] = {"run_id": str(run.id), "status": run.status}
    if run.conversation_id is not None:
        details["conversation_id"] = str(run.conversation_id)
    return kind(
        message=f"{kind.message}: {run.error}" if run.error else kind.message,
        details=details,
    )


def _only_model_errors(exc: BaseException) -> bool:
    """Whether `exc` is a model call's failure - on its own, or every one of a group."""
    if isinstance(exc, BaseExceptionGroup):
        failed, rest = exc.split(ModelAPIError)
        return failed is not None and rest is None
    return isinstance(exc, ModelAPIError)


def _browser_step_profile(spec: AgentSpec) -> UUID | None:
    """The model profile the agent named for `browse_web`'s steps, if it named one."""
    for binding in spec.capabilities:
        if binding.id == BROWSER_CAPABILITY_ID and binding.enabled:
            config = WebBrowserConfig.model_validate(binding.config)
            return config.step_model_profile_id
    return None


def _mirage_config(spec: AgentSpec) -> MirageConfig | None:
    """The agent's virtual terminal, when it binds one."""
    for binding in spec.capabilities:
        if binding.id == MIRAGE_CAPABILITY_ID and binding.enabled:
            return MirageConfig.model_validate(binding.config)
    return None


def _key_may_continue(ctx: Principal, run: AgentRun) -> bool:
    """Whether an organization key may read and answer the questions of its issuer's run.

    An owner check alone lets any of the issuer's keys through - a key holds its
    issuer's identity - and answering resumes the run, spending the budget and
    running tools in their name. So a key needs `agents:run`, as starting the run did,
    and the run must be one a key started: see :func:`started_by_a_person`.
    """
    return ctx.api_key_id is None or (
        PrincipalService.holds(ctx, Perm.AGENTS_RUN) and not started_by_a_person(run)
    )


def started_by_a_person(run: AgentRun) -> bool:
    """Whether a session started this run rather than an API key.

    Such a run acts as its person: their own accounts on a service, their kept
    browser sign-ins. A key carries no person to act as - the MCP contract says
    so - so a key does not continue one, or it would reach those accounts and
    read what they returned. Every keyed run records its key's scopes.
    """
    return run.key_scopes is None


def _routine_mcp_refs(spec: AgentSpec) -> list[McpServerRef]:
    """Add only the run's reporting surface, without editing the published spec."""
    refs = list(spec.mcp_servers)
    if not any(isinstance(ref, PlatformMcpServerRef) for ref in refs):
        refs.append(
            PlatformMcpServerRef(account="platform", allowed_tools=["publish_inbox_finding"])
        )
    else:
        refs = [
            ref.model_copy(update={"allowed_tools": [*ref.allowed_tools, "publish_inbox_finding"]})
            if isinstance(ref, PlatformMcpServerRef)
            and ref.allowed_tools is not None
            and "publish_inbox_finding" not in ref.allowed_tools
            else ref
            for ref in refs
        ]
    return refs


async def platform_name(db: AsyncSession) -> str:
    """What the deployment calls itself, for `{{platform_name}}` and the console's name."""
    return await DeploymentSettingsService(db).app_name_or(PRODUCT_NAME)


def _is_room(conversation: Conversation | None, ctx: Principal) -> bool:
    """Whether `conversation` is one of the caller's organization's rooms (#3902)."""
    return (
        conversation is not None
        and conversation.organization_id == ctx.organization_id
        and getattr(conversation, "kind", "chat") == "room"
    )


class AgentRunnerService:
    """Prepare, execute and account for agent runs."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.registry = AgentRegistryService(db)
        self.models = ModelProfileService(db)
        self.skills = SkillService(db)
        self.context = ContextService(db)
        self.secrets = OrganizationSecretService(db)
        self.approvals = ApprovalService(db)
        self.organizations = OrganizationService(db)
        self.workspaces = SandboxWorkspaceService(db)
        self.proposals = SkillProposalService(db)
        self.transcript = TranscriptService(db)

    async def _unavailable_skill_notices(
        self, ctx: Principal, unavailable: Sequence[UnavailableSkill]
    ) -> list[UnavailableSkillNotice]:
        """Each unavailable skill as the person running the agent may see it."""
        rows = [skill.skill for skill in unavailable if skill.skill is not None]
        visible = await AuthorizationService(self.db).accessible_ids(
            ctx, Action.SKILLS_VIEW, rows
        )
        return [
            UnavailableSkillNotice(
                name=(
                    skill.skill.name
                    if skill.skill is not None and skill.skill.id in visible
                    else None
                ),
                reason=skill.reason,
            )
            for skill in unavailable
        ]

    async def _materialise_initial_skills(
        self, workspace: OpenWorkspace, skills: list[Skill], bodies: Mapping[UUID, SkillBody]
    ) -> MaterialisedSkills:
        """Release initial workspace ownership if required asset preparation fails.

        No PreparedRun exists yet, so terminal run cleanup cannot own this failure.
        The workspace service preserves shared/local browser session ownership.
        """
        try:
            return await materialise_skills(workspace.workspace, skills, bodies)
        except ExternalServiceError, asyncio.CancelledError:
            failure = await self.workspaces.close(workspace)
            if failure is not None:
                logger.error(
                    "skill_preparation_cleanup_failed", extra={"reason": failure.error.message}
                )
            raise

    async def _variable_renderer(
        self,
        ctx: Principal | None,
        *,
        organization_name: str | None,
        surface: RunSurface,
        user_name: str | None,
        person_time_zone: str | None,
        state: _StateRequest | None = None,
    ) -> _RunRendering:
        """What fills `{{variables}}` for this run, the same for every agent in it (#2065),
        and the person the run's own agent is told about (#2301).

        The person is the run's real subject. A publisher standing in for an
        unidentified asker is not named - their name and address are not the
        visitor's - so the visitor is whoever the surface says (a channel's
        display name) or "a visitor".
        """
        person = (
            await user_repo.get_by_id(self.db, ctx.user_id)
            if ctx is not None and ctx.user_id is not None and not ctx.subject_is_publisher_fallback
            else None
        )
        groups = (
            await group_repo.names_for_member(
                self.db, organization_id=ctx.organization_id, user_id=person.id
            )
            if ctx is not None and person is not None
            else []
        )
        now = datetime.now(UTC)
        zone = person_time_zone or (person.time_zone if person is not None else None)
        facts = prompt_variables.RunFacts(
            now=now,
            user_name=user_name or (person.full_name or person.email if person else None),
            user_email=person.email if person else None,
            user_locale=person.locale if person else None,
            organization_name=organization_name,
            surface=surface.value,
            groups=tuple(groups),
            platform_name=await platform_name(self.db),
            state=await self._state_values(state, now=now, person_zone=zone),
        )

        # The account's own zone when the surface did not send one - a schedule, a
        # channel - so "9:00" in a routine is still the person's 9:00 (#2301).
        about = (
            Person(
                locale=person.locale,
                time_zone=zone,
                job_title=person.job_title,
                about=person.about,
                working_hours=(
                    WorkingHours.model_validate(person.working_hours)
                    if isinstance(person.working_hours, dict)
                    else None
                ),
            )
            if person is not None
            else None
        )

        def render(spec: AgentSpec) -> AgentSpec:
            return prompt_variables.render(spec, facts, person_zone=zone)

        return _RunRendering(variables=render, person=about, person_zone=zone)

    async def _state_request(
        self,
        ctx: Principal,
        spec: AgentSpec,
        *,
        agent_id: UUID,
        existing_run: AgentRun | None,
        conversation_id: UUID | None,
        audience_user_id: UUID | None,
        room_key: str | None,
        restored_audience: RunAudience | None,
        quotes_others: bool,
    ) -> _StateRequest | None:
        """The state variables the run's agent names, or None when it names none.

        Readable only where the person alone reads the answer: their own audience,
        not a room or a visitor or a key; no event trigger, whose prompt nobody
        vetted and could ask for them to be sent on; no run quoting what others
        wrote, such as a column fill; and no chat that is a project's or shared at
        all, by a link or with anybody (Codex on #3959).
        """
        names = prompt_variables.state_names(spec)
        if not names:
            return None
        audience = quoting(
            restored_audience
            or derive_audience(
                user_id=audience_user_id,
                subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
                fired_as_creator=ctx.fired_as_creator,
                room_key=room_key,
                via_api_key=ctx.api_key_id is not None,
            ),
            quotes_others=quotes_others,
        )
        private = (
            audience.user_id is not None
            and audience.private
            and audience.writes_memory
            and not audience.shared_transcript
            and not await self._read_by_others(ctx, conversation_id)
        )
        return _StateRequest(
            names=names,
            agent_id=agent_id,
            time_zone=spec.time_zone,
            owner=await self._run_owner_context(ctx, existing_run) if private else None,
            private=private,
        )

    async def _state_values(
        self, state: _StateRequest | None, *, now: datetime, person_zone: str | None
    ) -> dict[str, str]:
        if state is None:
            return {}
        if not state.private or state.owner is None or state.owner.user_id is None:
            return dict.fromkeys(state.names, WITHHELD_STATE)
        return await RunStateService(self.db).values(
            state.owner,
            agent_id=state.agent_id,
            names=state.names,
            now=now,
            zone=prompt_variables.time_zone(state.time_zone, person_zone),
        )

    async def _run_owner_context(
        self, ctx: Principal, existing_run: AgentRun | None
    ) -> Principal | None:
        """Whose authority a run's platform credential carries: the run's own person.

        A resumed run is continued by whoever answered its approval - an operator,
        an administrator - and lending the run their authority would let it do
        what the person who started it never could. So a run resumed by somebody
        else is rebuilt on its owner's current membership, and on nobody's where
        that membership is gone.

        And under the key it started with, whoever resumes it: a run an
        `agents:run` key started must not mint, on resume, a credential with the
        owner's whole role. The key's scopes ride on the run (`key_scopes`) and
        narrow the rebuilt principal as they narrowed the original one.

        A run with no person - a visitor's with no publisher recorded, or one
        whose starter was deleted after it parked - has nobody's authority, so it
        continues with none, as it began. A run the publisher stood in for stays
        a stand-in's, the publisher resuming it included: the conversation is a
        visitor's.
        """
        if existing_run is None:
            return ctx
        if existing_run.user_id is None:
            return None
        ceiling = (
            None
            if existing_run.key_scopes is None
            else frozenset(Perm(scope) for scope in existing_run.key_scopes if scope in Perm)
        )
        if existing_run.user_id == ctx.user_id:
            own = (
                replace(
                    ctx,
                    subject_is_publisher_fallback=existing_run.initiated_by_publisher_fallback,
                )
                if existing_run.initiated_by_publisher_fallback
                else ctx
            )
            if ceiling is None:
                return own
            narrowed = ceiling if ctx.key_scopes is None else ceiling & ctx.key_scopes
            return replace(own, key_scopes=narrowed)
        # Deferred resume: for_deferred_member (execution=job) so app_admin_bypass
        # does not apply; account admin stays a fact (F-646 / M6).
        principal = await PrincipalService(self.db).for_deferred_member(
            organization_id=ctx.organization_id, user_id=existing_run.user_id
        )
        if principal is None:
            return None
        return replace(
            principal,
            subject_is_publisher_fallback=existing_run.initiated_by_publisher_fallback,
            key_scopes=ceiling,
        )

    async def _platform_credential(
        self,
        spec: AgentSpec,
        ctx: Principal,
        existing_run: AgentRun | None = None,
        *,
        runs_as_agent: bool = False,
        agent_id: UUID | None = None,
        conversation_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> str | None:
        """Mint the bound platform authority or a scope-free routine reporting key.

        Reporting-only access never lends the creator's general platform permissions.
        The published binding, where present, still defines its approval policy.
        """
        if runs_as_agent:
            return None
        bound = any(isinstance(ref, PlatformMcpServerRef) for ref in spec.mcp_servers)
        routine = ctx.routine_id is not None or (
            existing_run is not None and existing_run.routine_origin_id is not None
        )
        if not bound and not routine:
            return None
        owner = await self._run_owner_context(ctx, existing_run)
        reporting_only = routine and (
            not bound or (owner is not None and owner.subject_is_publisher_fallback)
        )
        if owner is not None and reporting_only:
            # This token has no platform scopes. Only the run-bound reporting
            # endpoint accepts it; it cannot lend personal or admin authority.
            owner = replace(owner, subject_is_publisher_fallback=False)
        return (
            None
            if owner is None
            else await mint_for_run(
                owner,
                agent_id=existing_run.agent_id if existing_run is not None else agent_id,
                conversation_id=conversation_id,
                run_id=existing_run.id if existing_run is not None else run_id,
                reporting_only=reporting_only,
            )
        )

    async def _bound_collections(self, spec: AgentSpec, ctx: Principal) -> dict[str, Any]:
        """The agent's bound collections, as the `resources` entries that carry them.

        Resolved server-side and passed through deps: the model asks *what* to
        search, never *where*. `kb_collection_names` are the vector-store names;
        `kb_vector_scopes` the bound base behind each, because a name is not
        unique and resolving it again would search whichever same-named base of
        the organization comes first rather than the one bound here (#2537).
        """
        found = await knowledge_base_repo.get_by_ids(self.db, spec.served_collection_ids)
        names: list[str] = []
        scopes: dict[str, VectorScope] = {}
        for collection_id in spec.served_collection_ids:
            collection = found.get(collection_id)
            if collection is None or collection.organization_id != ctx.organization_id:
                # A collection deleted after publish degrades the agent's reach
                # rather than failing the run - the answer is worse, not absent.
                logger.warning(
                    "Agent references collection %s which is gone from org %s",
                    collection_id,
                    ctx.organization_id,
                )
                continue
            _bind_base(names, scopes, collection)
        return {"kb_collection_names": names, "kb_vector_scopes": scopes}

    async def _run_collections(
        self, ctx: Principal, spec: AgentSpec, knowledge: RunKnowledge | None
    ) -> dict[str, Any]:
        """The knowledge bases a system agent searches on this run, as `_bound_collections` names them.

        Picked by whoever started the run rather than bound in the spec, and
        only those the person the run is for may read: what it finds is shown to
        the readers of what it answers.
        """
        names: list[str] = []
        scopes: dict[str, VectorScope] = {}
        if knowledge is None or not searches(spec):
            return {"kb_collection_names": names, "kb_vector_scopes": scopes}
        found = await knowledge_base_repo.get_by_ids(self.db, list(knowledge.knowledge_base_ids))
        for base_id in knowledge.knowledge_base_ids:
            base = found.get(base_id)
            if (
                base is not None
                and base.organization_id == ctx.organization_id
                and await readable_kb(self.db, ctx, base)
            ):
                _bind_base(names, scopes, base)
        return {"kb_collection_names": names, "kb_vector_scopes": scopes}

    async def _recorded_conversation_state(self, conversation_id: UUID | None) -> _RecordedState:
        """What an earlier turn of this thread recorded, in one read.

        Three things the build seeds from the conversation - the request overhead
        (instructions and tool schemas), how far the system-reminders cadence has
        advanced, and the plan the agent is working to. All three are properties of
        the agent rather than of the conversation, strictly, but the conversation is
        where a run finds them without asking every surface to carry them, and an
        agent answering one thread answers with the instructions and tools it has
        now.

        Read together because they are seeded together: without the overhead a
        one-request turn cannot tell a window with no room for a summary from one
        that works (#49); without the cadence a reminder set to fire every N
        requests never reaches N in a chat of one-request turns; and without the
        plan an agent denies a checklist it wrote in the previous message, because
        a plan store is one run's and a chat message is a run (#1077). One row, so
        one SELECT rather than one each.
        """
        if conversation_id is None:
            return _RecordedState(None, None, None)
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if conversation is None:
            return _RecordedState(None, None, None)
        return _RecordedState(
            conversation.overhead_tokens, conversation.reminder_state, conversation.plan_items
        )

    async def prepare(
        self,
        ctx: Principal,
        agent_id: UUID,
        *,
        # The same default `execute` carries, so the two cannot disagree about
        # what an unnamed surface is. Every production caller passes one.
        surface: RunSurface = RunSurface.API,
        conversation_id: UUID | None = None,
        channel_key: str | None = None,
        memory_room_key: str | None = None,
        channel_directory: ChannelDirectory | None = None,
        user_name: str | None = None,
        acts_for_sender: bool = False,
        extra_toolsets: list[AbstractToolset[Any]] | None = None,
        exposure: AgentExposure | None = None,
        model_profile_id: UUID | None = None,
        environment_id: UUID | None = None,
        version_id: UUID | None = None,
        approval_mode: ApprovalMode = ApprovalMode.FOLLOW_AGENT,
        local: LocalTarget | None = None,
        project_execution_target: ProjectExecutionTarget | None = None,
        on_compaction: CompactionSink | None = None,
        output_schema: dict[str, Any] | None = None,
        on_sandbox_wait: SandboxWaitSink | None = None,
        request_connection: ConnectionCallback | None = None,
        isolation: RunIsolation | None = None,
        candidate: Candidate | None = None,
        request_computer_access: ComputerAccessCallback | None = None,
        run_limit_usd: Decimal | None = None,
        public_origin: bool = False,
        quotes_others: bool = False,
        impersonated: bool = False,
        voice: VoiceRun | None = None,
        person_time_zone: str | None = None,
        draft: bool = False,
        test: bool = False,
        aside: bool = False,
        organization_mcp_only: bool = False,
        decision_model: bool = False,
        source_run: AgentRun | None = None,
        watch_receipt: WatchReadReceipt | None = None,
    ) -> PreparedRun:
        """Assemble everything a run needs and open its row.

        Args:
            source_run: A run whose frozen spec an auxiliary call uses.
                Current access and the current published budget still apply; its
                original instructions and tracing policy cannot drift to a newly
                published version.
            aside: A question asked on the side of a run still working (#2087):
                answered from the conversation alone, with the agent's tools,
                knowledge, servers and delegates taken away - see `_answer_only`.
            approval_mode: How much this session wants to be asked, whatever the
                spec says (#925). `FOLLOW_AGENT` is every run that does not name
                one and is exactly the behaviour that existed before. The other
                two are checked here rather than at the surface: `prepare` is the
                one funnel a fresh run and a resumed one share, so a check at the
                socket would be a check one caller could forget.
            channel_directory: The one channel this run is answering in, ready
                to be asked about, or `None` on every surface that is not a
                channel. Bound by the caller because binding one needs the bot
                row and its unsealed token, and a capability may reach neither -
                the same reason the workspace backend is opened here rather than
                inside `sandbox`.
            exposure: The binding that admitted this run, when one did. It
                supplies the prompt appended to the spec, the channel tools it
                grants, its environment and its session scope, and is stamped on
                the run row - so a run that arrived through a place the agent was
                published to is attributable to that place. It carries no cap of
                its own: the two budgets are the agent's and the organization's
                (`BudgetScope`), and `agent_exposures` has no cap column.
            model_profile_id: Run on this model instead of the one the spec
                names. What an agent *does* - its instructions, its tools, its
                approval gates - is unchanged; only which model executes it is.
                The run row records the model that actually ran, so a cheaper or
                stronger model chosen for one conversation stays attributable
                and stays inside the same budget.
            on_compaction: Where to tell a live surface that a summary is
                running. A compaction takes tens of seconds and says nothing, so
                a surface that streams and does not attach this simply stops for
                the length of it - which is the failure `CompactionSink`'s own
                docstring was written for, and which the widget's socket had
                because only the dashboard's chat passed one (#936).
            on_sandbox_wait: Where to tell a live surface that the run's sandbox
                is still opening, usually its image being built. Handed to the
                workspace as it is opened, since preparing already opens the
                session to snapshot it (#2222).
            environment_id: Run the version this environment pins instead of
                the default. Falls back to the exposure's environment - a bot
                bound to `dev` serves dev without every caller re-deriving it -
                and then to the default environment's version.
            version_id: Run exactly this published version, whatever any
                environment pins - a workflow step built against it. Takes
                precedence over `environment_id`.
            output_schema: The shape the answer must have, in place of the
                version's own `output_schema` - a workflow step that needs an
                object. Already checked by the caller.
            request_connection: How to ask the person at the keyboard to connect
                one of their own services while the run waits. Given, a personal
                binding they have not connected is offered to the model as
                `connect_account` rather than briefed as unavailable - so nobody
                is asked to connect a service the agent never reaches for.
            isolation: Run isolated, as an eval does: only reads and calls to the
                environment's test connections execute, everything else is held
                and recorded, and a recording - when given - answers calls
                instead. See :mod:`app.agents.isolation`.
            candidate: Run this instead of the version the environment pins -
                how an eval runs a given version, or a draft. The environment
                then supplies only the connections and the tracing. An
                unpublished candidate is validated against the caller's access
                and the run is attributed to no version, so a draft's answers
                never count as a published version's.
            request_computer_access: How to ask the person at the keyboard where
                the agent may work on their computer while the run waits. Given,
                an agent whose workspace is that computer and has none chosen
                starts without it and is offered `request_computer_access`,
                instead of the whole turn being refused.
            quotes_others: The input quotes what other people wrote - an agent
                asked in a record's comment thread - so every platform write
                waits for the person and none of their own reads is offered.
                Stored on the run's admitted terms, so a resume keeps it.
            public_origin: An outsider supplied this run's input - a delivery
                fired an event trigger, or a workflow admitted by an external door
                runs the agent - so nobody is behind it, whoever `ctx` names.
                Stored on the run's admitted terms, so a resume keeps it.
            voice: A voice call (#54). The spec is stripped of what a call
                cannot run *before* assembly, so no sandbox opens and no
                delegate resolves; the row is stamped `modality='voice'` with
                the realtime model and its key.
            person_time_zone: The person's own IANA time zone, when the surface
                knows it - what an agent whose `time_zone` is `user` tells the
                time in (#2065).
            draft: Run the unpublished draft instead of a version, for the
                Builder's test panel (#2074). The caller must be able to edit the
                agent, the draft must pass the checks a publish makes, and the
                run keeps a frozen copy of it, so a parked call continues on
                exactly what it was running. It names no environment.
            test: Mark the run as a test - a draft always is - so Activity can
                tell trying an agent from using it. Budgeted like any run.

        Raises:
            BadRequestError: If the agent is unpublished, archived, or its spec
                no longer validates - surfaced before any tokens are spent.
        """
        require_admission()
        if source_run is not None and (
            source_run.organization_id != ctx.organization_id or source_run.agent_id != agent_id
        ):
            raise BadRequestError(
                message="The source run does not belong to this agent and organization"
            )
        effective_environment_id = environment_id or (
            exposure.environment_id if exposure is not None else None
        )
        version_id: UUID | None
        test_spec: dict[str, Any] | None = None
        if draft:
            if effective_environment_id is not None:
                raise BadRequestError(
                    message="A draft has no environment - test it, or test an environment",
                    details={"environment_id": str(effective_environment_id)},
                )
            agent, spec = await self.registry.get_draft_spec(ctx, agent_id)
            version_id = None
            test_spec = spec.model_dump(mode="json")
        elif candidate is None and version_id is not None:
            agent, spec, version_id = await self.registry.get_pinned_spec(ctx, agent_id, version_id)
        elif candidate is None:
            agent, spec, version_id = await self.registry.get_runnable_spec(
                ctx, agent_id, environment_id=effective_environment_id
            )
        else:
            agent, spec, version_id = await self.registry.get_candidate_spec(
                ctx,
                agent_id,
                candidate,
                environment_id=effective_environment_id,
                decision_model=decision_model,
            )
        if source_run is not None:
            _, spec = await self._parked_spec(ctx, source_run)
            version_id = source_run.agent_version_id
            test_spec = source_run.test_spec
        skill_bodies = {} if candidate is None else candidate.skill_bodies
        context_bodies = {} if candidate is None else candidate.context_bodies
        spec = await self._with_environment_observability(
            ctx, spec, environment_id=effective_environment_id
        )
        spec = await _with_exposure_prompt(spec, exposure)
        spec = _with_channel_tools(spec, exposure)
        if output_schema is not None:
            spec = spec.model_copy(update={"output_schema": output_schema})
        if voice is not None:
            spec = without_voice_unavailable(spec)
        if aside:
            spec = _answer_only(spec)
        if organization_mcp_only:
            spec = _organization_mcp_only(spec)
        # Old web clients can keep sending a model saved in personal setup.
        # A model-independent starter still needs a profile for this turn.
        if (
            surface is RunSurface.WEB
            and spec.model_profile_id is not None
            and not PrincipalService.holds(ctx, Perm.MODELS_MANAGE)
        ):
            model_profile_id = None
        new_run = _NewRunRow()
        try:
            prepared = await self._assemble(
                ctx,
                agent=agent,
                spec=spec,
                existing_run=None,
                new_run=new_run,
                surface=surface,
                conversation_id=conversation_id,
                channel_key=channel_key,
                memory_room_key=memory_room_key,
                channel_directory=channel_directory,
                model_profile_id=model_profile_id,
                user_name=user_name,
                acts_for_sender=acts_for_sender,
                extra_toolsets=extra_toolsets,
                exposure=exposure,
                decided={},
                resuming={},
                already_spent={},
                already_started={},
                already_continuing={},
                version_id=version_id,
                environment_id=effective_environment_id,
                approval_mode=await self._allowed_to_ask_all(
                    ctx,
                    await self._allowed_approval_mode(ctx, approval_mode, surface=surface),
                    agent=agent,
                    spec=spec,
                ),
                asked_by=ctx,
                local=local,
                project_execution_target=project_execution_target,
                answer_only=aside,
                organization_mcp_only=organization_mcp_only,
                decision_model=decision_model,
                # Passed in rather than set on the built deps like `on_compaction`:
                # whether a gap is briefed or offered as a tool decides what is built.
                request_connection=request_connection,
                isolation=isolation,
                request_computer_access=request_computer_access,
                run_limit_usd=run_limit_usd,
                public_origin=public_origin,
                quotes_others=quotes_others,
                impersonated=impersonated,
                voice=voice,
                # And this one because preparing already opens the sandbox session.
                on_sandbox_wait=on_sandbox_wait,
                person_time_zone=person_time_zone,
                # A run made from another run's answer reads what that one read.
                from_room_run=source_run is not None
                and (source_run.was_in_room is True or bool(source_run.source_room_ids)),
                is_test=test or draft,
                test_spec=test_spec,
                skill_bodies=skill_bodies,
                context_bodies=context_bodies,
                watch_receipt=watch_receipt,
            )
        except Exception as exc:
            await self._end_unstarted_run(new_run.row, exc)
            raise
        prepared.output_schema = output_schema
        prepared.run_limit_usd = run_limit_usd
        if on_compaction is not None:
            # Set on the built deps rather than passed into `_assemble`: it is a
            # property of the *surface*, not of the run, and `_assemble` already
            # takes fourteen arguments about the run.
            prepared.built.deps.on_compaction = on_compaction
        return prepared

    async def _end_unstarted_run(self, run: AgentRun | None, exc: Exception) -> None:
        """End, as failed, a new run whose preparation refused after creating its row.

        Opening the workspace, admitting a routine's activation and reaching a
        local service all come after the row exists. A caller that commits its
        own work past the refusal - a channel turn posting it to the chat - would
        otherwise commit the row as `running`, and the conversation's workspace
        guard then refused every later turn until the stale-run sweep (#3934). A
        transaction the failure itself broke is rolled back with the row in it.
        """
        if run is None or run.status != RunStatus.RUNNING.value or not self.db.is_active:
            return
        await agent_run_repo.finish_run(
            self.db,
            run=run,
            status=RunStatus.FAILED.value,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal(0),
            cost_is_partial=False,
            ended_at=datetime.now(UTC),
            error=exc.message[:1000]
            if isinstance(exc, AppException)
            else "The run could not be prepared.",
        )

    async def _completion_judge(
        self, ctx: Principal, spec: AgentSpec, *, surface: RunSurface
    ) -> ModelRequestSpec | None:
        """The model that judges this run's answer, when its completion check asks for one.

        Like a reviewer's, optional to the run it checks: a profile deleted since
        publish, or a key that no longer unseals, leaves the answer unchecked and
        recorded as unverified rather than taking the agent offline. Resolved only on
        a surface the check runs on, so a chat never unseals a key it will not use.
        """
        if surface not in COMPLETION_CHECKED_SURFACES:
            return None
        for binding in spec.capabilities:
            if binding.id != COMPLETION_CHECK_CAPABILITY_ID or not binding.enabled:
                continue
            config = CompletionCheckConfig.model_validate(binding.config)
            if not config.goal or config.model_profile_id is None:
                return None
            try:
                return await self.models.resolve(ctx, profile_id=config.model_profile_id)
            except AppException:
                logger.warning(
                    "The completion check cannot resolve its judge model; the answer goes unchecked",
                    exc_info=True,
                )
                return None
        return None

    async def _reviewer_models(
        self, ctx: Principal, spec: AgentSpec
    ) -> dict[UUID, ModelRequestSpec]:
        """Each run reviewer's, the approval reviewer's and the tool-call judge's model, by profile id - those that still resolve.

        A reviewer is optional to the run it watches: one whose profile was deleted
        since publish, or whose key no longer unseals, is left out with a warning
        rather than taking the agent offline.
        """
        models: dict[UUID, ModelRequestSpec] = {}
        reviewers: list[RunReviewerSpec | ApprovalReviewerSpec | ToolCallJudgeSpec] = list(
            spec.reviewers
        )
        if spec.approval_reviewer is not None:
            reviewers.append(spec.approval_reviewer)
        if spec.tool_call_judge is not None:
            reviewers.append(spec.tool_call_judge)
        for reviewer in reviewers:
            profile_id = reviewer.model_profile_id
            if profile_id is None or profile_id in models:
                continue
            try:
                models[profile_id] = await self.models.resolve(ctx, profile_id=profile_id)
            except AppException:
                logger.warning(
                    "Run reviewer %s cannot resolve its model; the run goes on without it",
                    reviewer.name,
                    exc_info=True,
                )
        return models

    async def _allowed_to_ask_all(
        self, ctx: Principal, requested: ApprovalMode, *, agent: Agent, spec: AgentSpec
    ) -> ApprovalMode:
        """`requested`, unless it asks about every tool on an agent that hides some.

        Every call on such a conversation waits on a card that names it, so its
        hidden calls would show to everyone reading it. Only somebody who may view
        the agent's configuration, and so already sees those calls whole, may ask.
        Refused rather than followed as the agent's own mode, which would run calls
        the person expects to be asked about. A tool a toolset or server hides at
        run time is refused by `CaptureToolIdentity` instead.
        """
        if (
            requested is ApprovalMode.ASK_ALL
            and hides_tools(spec.capabilities)
            and not await self.registry.may_view_configuration(ctx, agent)
        ):
            raise ask_all_refused(agent.id)
        return requested

    async def _ask_all_owner(
        self, ctx: Principal, run: AgentRun, *, agent: Agent, spec: AgentSpec
    ) -> Principal | None:
        """The member who turned on asking about every tool, as they are now.

        Whoever releases the run was shown its calls on their cards already, so
        their own configuration access decides nothing. The owner's is read again:
        one who lost it since the park is refused here, before anything replays,
        so the run stays parked rather than failing.
        `None` for an owner who is no longer a member, on an agent hiding nothing.
        """

        owner = (
            None
            if run.user_id is None
            else await PrincipalService(self.db).for_deferred_member(
                organization_id=ctx.organization_id, user_id=run.user_id
            )
        )
        if owner is not None:
            await self._allowed_to_ask_all(owner, ApprovalMode.ASK_ALL, agent=agent, spec=spec)
        elif hides_tools(spec.capabilities):
            raise ask_all_refused(agent.id)
        return owner

    async def _allowed_approval_mode(
        self, ctx: Principal, requested: ApprovalMode, *, surface: RunSurface
    ) -> ApprovalMode:
        """The mode this caller may actually run, or a refusal.

        **Refused, never downgraded.** Answering a request to waive approvals by
        quietly following the spec instead would leave somebody believing they had
        turned the questions off, and the next gated call parks a run they think
        is running - so a mode this caller may not set is an error with a reason,
        not a silent fallback (#925).

        Three things have to hold for both waiver modes, each with a different
        failure if it does not:

        - the caller holds `approvals:decide`. A standing consent *is* the
          decision the approval queue exists to record, and `member` and `builder`
          hold `agents:run` without it - so without this gate the everyday chat
          user grants themselves, in one click, the authority the API refuses them
          one endpoint over;
        - the organization allows waiving at all. Without a ceiling a Builder's
          deliberate gate is one click from nothing in every conversation, which
          makes the per-tool model advisory;
        - the surface is the web chat. `ApprovalGate` already refuses a run with
          no approval channel, and standing consent must not become the way a
          schedule or a webhook approves itself.

        `ASK_ALL` only ever tightens, so it needs no ceiling and no surface check;
        :meth:`_allowed_to_ask_all` checks the one permission it can need.
        """
        if requested not in (ApprovalMode.APPROVE_ALL, ApprovalMode.APPROVE_EVERYTHING):
            return requested
        if requested is ApprovalMode.APPROVE_EVERYTHING and not answers_for(ctx, ctx.user_id):
            raise AuthorizationError(message="Only a signed-in person can approve every call.")
        if surface is not RunSurface.WEB:
            raise AuthorizationError(
                message="Approvals can only be waived from a chat session.",
                details={"surface": surface.value},
            )
        if not PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE):
            raise AuthorizationError(
                message="You may not waive approvals; ask somebody who can decide them.",
                details={"permission": Perm.APPROVALS_DECIDE.value},
            )
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        if organization is None or not organization.chat_may_waive_approvals:
            raise AuthorizationError(
                message="This organization does not allow conversations to waive approvals.",
                details={"organization_id": ctx.organization_id},
            )
        return requested

    @staticmethod
    async def _browser_session(ctx: Principal, local: LocalTarget) -> UUID:
        """Resolve only the initiating person's paired device, without opening a folder."""
        from app.services import device_hub

        if ctx.user_id is None or ctx.api_key_id is not None or ctx.subject_is_publisher_fallback:
            raise BadRequestError(
                message="Only your own chats can use your computer's browser or screen"
            )
        device = await device_hub.wait_for(ctx.user_id, local.device_id, timeout=0)
        if device is None:
            raise BadRequestError(
                message="Your computer is not connected: open the AgenticOS app on it"
            )
        return device.session_id

    async def _assemble(
        self,
        ctx: Principal,
        *,
        agent: Agent,
        spec: AgentSpec,
        existing_run: AgentRun | None,
        new_run: _NewRunRow | None = None,
        expected_history_provenance: HistoryProvenance | None = None,
        surface: RunSurface,
        conversation_id: UUID | None,
        channel_key: str | None = None,
        channel_directory: ChannelDirectory | None = None,
        user_name: str | None,
        acts_for_sender: bool = False,
        owner_user_id: UUID | None = None,
        memory_room_key: str | None = None,
        personal_mcp_key_id: UUID | None = None,
        restored_provenance_user_id: UUID | None = None,
        restored_audience: RunAudience | None = None,
        restored_publisher_fallback: bool | None = None,
        restored_runs_as_agent: bool | None = None,
        extra_toolsets: list[AbstractToolset[Any]] | None,
        exposure: AgentExposure | None,
        decided: dict[str, ApprovalDecision],
        resuming: dict[str, ResumedDelegation],
        already_spent: dict[str, DelegationSpend],
        already_started: dict[str, datetime | None],
        already_continuing: dict[str, str | None],
        carded_continuations: frozenset[str] = frozenset(),
        already_stopped_plans: Collection[UUID] = (),
        approval_mode: ApprovalMode = ApprovalMode.FOLLOW_AGENT,
        asked_by: Principal | None = None,
        local: LocalTarget | None = None,
        project_execution_target: ProjectExecutionTarget | None = None,
        answer_only: bool = False,
        organization_mcp_only: bool = False,
        decision_model: bool = False,
        specialists: Mapping[str | None, Sequence[RegisteredSpecialist]] | None = None,
        discovered_delegates: dict[str, list[SubagentRef]] | None = None,
        mirage_authorities: dict[str, str] | None = None,
        model_profile_id: UUID | None = None,
        version_id: UUID | None = None,
        environment_id: UUID | None = None,
        plan_items: list[dict[str, Any]] | None = None,
        request_connection: ConnectionCallback | None = None,
        isolation: RunIsolation | None = None,
        request_computer_access: ComputerAccessCallback | None = None,
        run_limit_usd: Decimal | None = None,
        public_origin: bool = False,
        quotes_others: bool = False,
        impersonated: bool = False,
        voice: VoiceRun | None = None,
        person_time_zone: str | None = None,
        from_room_run: bool = False,
        is_test: bool = False,
        test_spec: dict[str, Any] | None = None,
        skill_bodies: Mapping[UUID, SkillBody] | None = None,
        context_bodies: Mapping[UUID, ContextBody] | None = None,
        on_sandbox_wait: SandboxWaitSink | None = None,
        channel_file_attempts: int = 0,
        restored_channel_context: str = "",
        restored_channel_authors: dict[str, UUID] | None = None,
        watch_receipt: WatchReadReceipt | None = None,
    ) -> PreparedRun:
        """Build the agent for a run, opening its row unless one is being resumed.

        The single funnel a fresh run and a resumed one share. Splitting them
        would mean two places that decide what an agent may reach, and the
        second one would eventually forget something.

        `version_id` is the version the spec was resolved from - stamped on a
        fresh run so history records what actually answered, which an
        environment can make different from `current_version_id`. A resumed
        run keeps the version it was parked on.

        `decided` and `resuming` are the two halves of a continuation, and both go
        into the assembly rather than into the run call: a verdict is answered by
        the approval gate of whichever agent asked, and a stashed delegate is
        continued by the delegation capability of whichever agent delegated - so
        both have to be in place before anything is built. `already_spent` and
        `already_started` travel with them because all three are read at the same
        moment: the delegation is opened by the replayed `task` call, and what it
        cost before the park - and when it first began - have to be in the stash by
        then or the row it eventually writes holds only this turn's spend and begins
        at the resume.

        `specialists` is the same kind of thing for `create_agent`, keyed by the
        `task` call each level was delegated from: `None` for the run's own agent, a
        nested delegate's enclosing call otherwise. `None` on a fresh run and filled
        from `PausedRunState` on a resume, re-registered by each level's delegation
        capability before the replay so a kept specialist is reachable after the park
        that created it - at the run's own agent (agenticos#175) and inside a nested
        delegate (agenticos#254) alike.
        """
        # A system agent runs only through the system agent runner, on the eval
        # surface - here, so a resumed run and every fresh surface are held to it.
        if surface != RunSurface.EVAL:
            refuse_system_agent(agent, action=f"a {surface.value} run")
        # Everybody in a room reads the answer (#3902), so the run is the room's: it
        # remembers the room rather than the person who asked, its input quotes
        # other people - nothing of the asker's own is offered, and every platform
        # write waits for them - and it works in a workspace of its own run, since a
        # room keeps none for its members to share. Read on a resume too, from the
        # conversation, so a parked run comes back as it was admitted.
        in_room = await self._in_room(ctx, conversation_id)
        if existing_run is not None and existing_run.was_in_room is True and not in_room:
            raise AuthorizationError(message="The original room is no longer available")
        # Rooms whose text the prompt quotes without the run being in one: a task made
        # from a room's message, and an evaluation of what was said there.
        source_rooms: tuple[UUID | None, ...] = ()
        if existing_run is not None:
            source_rooms = tuple(existing_run.source_room_ids or ())
        elif isolation is not None:
            source_rooms = isolation.source_room_ids
        else:
            if conversation_id is not None and not in_room:
                source_rooms = await conversation_repo.rooms_quoted_in(self.db, conversation_id)
            if ctx.routine_kind == "trigger" and ctx.routine_id is not None:
                task_room = await task_repo.room_of_trigger(
                    self.db, ctx.routine_id, ctx.organization_id
                )
                if task_room is not None and task_room not in source_rooms:
                    source_rooms = (*source_rooms, task_room)
        speaker: UUID | None = None
        if in_room:
            if local is not None:
                raise BadRequestError(message="Rooms cannot use a personal computer")
            if spec.model_credential_mode == "personal":
                raise BadRequestError(message="Rooms cannot use a personal model key")
            # Each handover is a new admission. On resume, the person deciding
            # may be outside the room, so recheck the original speaker instead.
            speaker = existing_run.user_id if existing_run is not None else ctx.user_id
            if speaker is None or conversation_id is None:
                raise AuthorizationError(message="The original room speaker is unavailable")
            await ConversationService(self.db).get_conversation(
                conversation_id,
                organization_id=ctx.organization_id,
                user_id=speaker,
                for_write=True,
                turn=True,
                include_favourite=False,
            )
            request_computer_access = None
            memory_room_key = room_owner_key("web", str(conversation_id))
            # The room supplies the speaker on each turn. No personal standing
            # text, group names or browser preferences belong in shared output.
            user_name = None
            person_time_zone = None
            quotes_others = True
        system = agent.kind != AgentKind.AGENT.value
        if system:
            spec = for_the_platform(spec)
        spec = await self._with_current_budget(
            agent,
            spec,
            version_id=version_id if existing_run is None else existing_run.agent_version_id,
        )
        routine = await RoutineAuthority.capture(
            self.db, ctx, agent_id=agent.id, run=existing_run, version_id=version_id
        )
        routine_check = None if routine is None else routine.check
        if routine is not None:
            routine.require_local_target(local)
            if routine.routine_kind == "trigger":
                routine.require_spec(spec)
                if not routine.acts_as_creator:
                    spec = spec.model_copy(
                        update={
                            "mcp_servers": [
                                ref
                                for ref in spec.mcp_servers
                                if not isinstance(ref, PersonalMcpServerRef)
                            ]
                        }
                    )
        spec = _with_local_capabilities(
            await self.registry.with_assistant_guidance(agent, spec),
            local,
            routine=routine is not None,
        )
        watch_sources = None if routine is None else routine.sources
        if watch_sources is not None:
            if local is not None or voice is not None or extra_toolsets:
                raise AuthorizationError(
                    message="This watch has not approved local, voice or additional tool sources."
                )
            spec = constrain_sources(spec, watch_sources)
            watch_receipt = watch_receipt or WatchReadReceipt()
            watch_receipt.check = routine_check

        # Whose ChatGPT sign-in the run's models may run on: the person the run
        # is for. On a resume `ctx` is the approver's, and releasing somebody's
        # run must neither lend it the approver's subscription nor refuse it the
        # owner's. The restored audience already names nobody for a visitor or a
        # key's holder.
        models_ctx = (
            ctx
            if restored_audience is None
            else replace(
                ctx,
                user_id=restored_audience.user_id,
                subject_is_publisher_fallback=False,
                api_key_id=None,
            )
        )
        require_personal_model_run(
            spec,
            models_ctx,
            surface,
            override=model_profile_id,
            local_model=local is not None
            and (local.model_service is not None or local.conversation_runtime is not None),
            voice=voice is not None,
            public_origin=public_origin,
        )
        # A model-independent starter has no parent profile for its inline
        # specialists to inherit. Bind only this run's copy to the explicit
        # choice; the published version and its unpublished draft stay untouched.
        if spec.model_profile_id is None and model_profile_id is not None:
            spec = spec.model_copy(update={"model_profile_id": model_profile_id})
        # A caller's override wins over the spec's choice. Only the model is
        # replaced - instructions, tools, budgets and the approval gate are the
        # agent's, so this cannot be used to run something the agent is not.
        local_model_choice: tuple[str, UUID] | None = None
        model_spec: ModelRequestSpec | None = None
        if spec.model_credential_mode == "personal":
            profile = await self.models.profile_for_organization(
                models_ctx.organization_id, profile_id=spec.model_profile_id
            )
            model_spec = await PersonalModelKeyService(self.db).resolve(models_ctx, profile)
        elif local is not None and local.conversation_runtime is not None:
            if not {
                "codex": settings.CODEX_NATIVE_CONVERSATION_ENABLED,
                "claude_code": settings.CLAUDE_NATIVE_CONVERSATION_ENABLED,
                "external": settings.EXTERNAL_NATIVE_CONVERSATION_ENABLED,
            }[local.conversation_runtime.harness]:
                raise BadRequestError(
                    message="The operator has not enabled an eligible deployment for this primary conversation runtime"
                )
            if (
                surface != RunSurface.WEB
                or voice is not None
                or public_origin
                or spec.output_schema is not None
                or spec.reviewers
                or spec.approval_reviewer is not None
                or spec.tool_call_judge is not None
                or spec.code_mode.enabled
                or bool(spec.model_settings.model_dump())
                or any(
                    binding.id == "compaction" and binding.enabled for binding in spec.capabilities
                )
            ):
                raise BadRequestError(
                    message="Native primary conversations require private text web chat, plain text output and native context management; disable model setting overrides, reviewers, Code Mode and platform compaction for this run"
                )
            profile = await self.models.profile_for_organization(
                models_ctx.organization_id, profile_id=model_profile_id or spec.model_profile_id
            )
            from app.core.secret_kinds import NoSecret

            native_provider = f"native-{local.conversation_runtime.harness}"
            model_spec = NativeModelSpec(
                profile_id=profile.id,
                label=f"{NATIVE_RUNTIME_LABELS[local.conversation_runtime.harness]} (native conversation)",
                provider=native_provider,
                model=native_provider,
                params={},
                credential=ResolvedCredential(
                    provider=native_provider,
                    secret=NoSecret(),
                    routing={
                        "native_epoch": str(local.conversation_runtime.session_epoch),
                        "access": local.conversation_runtime.access,
                        "native_model": local.conversation_runtime.model_id,
                    },
                ),
                fallbacks=[],
                target=local.conversation_runtime,
                readonly_tools=capability_tools(spec),
            )
        elif local is not None and local.model_service is not None:
            if voice is not None:
                raise BadRequestError(message="Local models are available for text conversations")
            profile = await self.models.profile_for_organization(
                models_ctx.organization_id, profile_id=model_profile_id or spec.model_profile_id
            )
            local_model_choice = (local.model_service, profile.id)
        else:
            model_spec = await self.models.resolve(
                models_ctx,
                profile_id=model_profile_id or spec.model_profile_id,
                decision=decision_model,
            )
            # The override arrives from a socket frame or an API body, past every
            # picker and past publish, so the catalogs' answer is checked here too
            # (#2487): a speech or embedding model refused by name, before a run row
            # or a model call, rather than a provider error on the first turn.
            outputs = model_outputs(
                model_spec.provider, model_spec.model, base_url=model_spec.credential.base_url
            )
            if not outputs.chat:
                raise BadRequestError(
                    message=not_chat_refusal(model_spec.label, model_spec.model, outputs),
                    details={"model_profile_id": str(model_spec.profile_id)},
                )

        # A key's audience can be empty and account deletion clears the run's
        # owner. Keep the original caller for the fingerprint across every pause.
        provenance_user_id = ctx.user_id if existing_run is None else restored_provenance_user_id
        # Resolved here, where the vault and the session are, and handed to the factory
        # apart from `resources`: a resolved model holds its unsealed credential.
        reviewer_models = await self._reviewer_models(models_ctx, spec)
        history_provenance = (
            None
            if model_spec is None
            else _history_provenance(
                agent.id,
                spec,
                model_spec,
                provenance_user_id,
                recipients=_conversation_recipients(spec, reviewer_models),
            )
        )
        if model_spec is not None and expected_history_provenance is not None:
            assert history_provenance is not None
            _require_history_provenance(
                expected_history_provenance.model_copy(update={"mcp_destination_digest": None}),
                history_provenance.model_copy(update={"mcp_destination_digest": None}),
            )

        # The organization's ceiling is read here rather than passed in by the
        # surface, for the reason this module exists: a limit each caller has to
        # remember is a limit the next surface will not have. It used to be a
        # parameter with a default of "no cap" and no production caller, so
        # twelve agents in one organization meant twelve independent caps and no
        # ceiling. `ctx.organization_id` is also the only tenant in scope here,
        # which is what keeps the cap and the spend it is measured against - the
        # `period_spend` below - reading the same organization.
        organization = await self.organizations.get_by_id(ctx.organization_id)

        # Whether the run is its agent and no member. Never derived from
        # `subject_is_publisher_fallback`, which a group's unlinked sender and a schedule
        # also set while running as a real member. Read from the parked terms on a
        # resume, where the context is the decider's and says nothing about the run.
        runs_as_agent = (
            restored_runs_as_agent if restored_runs_as_agent is not None else ctx.acts_as_agent
        )
        # A run with no member behind it spends under a ceiling or not at all: with
        # neither an agent budget nor an organization cap nothing stops its spend, so it
        # is refused before a run row is opened or a model reached. Here rather than on
        # the surface so a continuation is held to it too, whoever decided it.
        if (
            runs_as_agent
            and organization.monthly_budget_usd is None
            and (spec.budget is None or spec.budget.monthly_usd is None)
        ):
            raise NoSpendingLimitError(details={"agent_id": str(agent.id)})

        # Outside a room, a resumed prompt is about the original speaker, not the approver.
        subject = (
            ctx
            if existing_run is None
            else replace(
                ctx,
                user_id=existing_run.user_id,
                subject_is_publisher_fallback=existing_run.initiated_by_publisher_fallback,
            )
        )
        rendering = await self._variable_renderer(
            None if in_room else subject,
            organization_name=organization.name if organization is not None else None,
            surface=surface,
            user_name=user_name,
            person_time_zone=person_time_zone,
            state=await self._state_request(
                ctx,
                spec,
                agent_id=agent.id,
                existing_run=existing_run,
                conversation_id=conversation_id,
                audience_user_id=None if runs_as_agent else owner_user_id or ctx.user_id,
                room_key=memory_room_key,
                restored_audience=restored_audience,
                quotes_others=quotes_others,
            ),
        )
        spec = rendering.variables(spec)
        # One zone for every sandbox command and browser page this run starts, so
        # `date` in a container and the clock a site reads agree with the person.
        run_zone = prompt_variables.run_time_zone(spec.time_zone, rendering.person_zone)

        # Everything a capability needs but must not fetch itself. Resolved once,
        # server-side, so the model cannot influence what an agent reaches.
        knowledge = None if isolation is None else isolation.knowledge
        bound = (
            await self._run_collections(ctx, spec, knowledge)
            if system
            else await self._bound_collections(spec, ctx)
        )
        search_log = KnowledgeSearchLog(
            agent_id=agent.id,
            collections=_searched_bases(bound),
            found=None if knowledge is None else knowledge.found,
        )
        own_bodies = _on_line(spec.skill_bindings, skill_bodies or {}, own=True)
        unavailable_skills: list[UnavailableSkill] = []
        skills = await self.skills.resolve_for_agent(
            ctx,
            spec.served_skill_ids,
            bindings=spec.skill_bindings,
            projected=own_bodies or None,
            unavailable=unavailable_skills,
        )
        context_files = await self.context.resolve_for_agent(
            ctx,
            spec.served_context_ids,
            projected=context_bodies,
            config=context_config(spec.capabilities),
        )
        if routine is not None:
            routine.require_materialized(skills, context_files)
        skill_log = SkillUseLog(
            agent_id=agent.id,
            served=served_skills(skills, own_bodies),
            tools=tool_identities(spec.capabilities),
        )
        resources: dict[str, Any] = {
            **bound,
            KNOWLEDGE_SEARCH_LOG_RESOURCE: search_log,
            SKILL_USE_LOG_RESOURCE: skill_log,
            "skills": skills,
            CONTEXT_FILES_RESOURCE: context_files,
            SKILL_BODIES_RESOURCE: own_bodies,
            RUN_SKILL_BODIES_RESOURCE: dict(skill_bodies or {}),
            CONTEXT_BODIES_RESOURCE: dict(context_bodies or {}),
            SPECIALIST_SKILLS_RESOURCE: [],
            RUN_TIME_ZONE_RESOURCE: run_zone,
            STANDING_TEXTS_RESOURCE: rendering.person_text(),
        }
        if routine is not None:
            resources["routine_authority"] = routine
            resources["routine_behavior_namespace"] = "root"
        # What an earlier turn of this thread wrote down. Read here rather than
        # beside the build below, because one of the three is a resource.
        recorded = await self._recorded_conversation_state(conversation_id)
        # Always present, like the two above and unlike the conditional resources
        # below: the planning capability reads it only when bound, but the runner
        # owns the store either way so `finish` can snapshot the checklist into the
        # parked state.
        #
        # Seeded from `PausedRunState.plan` on a resume and from the *conversation*
        # on a fresh run. The park's copy wins because it is the newer one - it was
        # itself seeded from the conversation when that run began, and then worked
        # on. Without the conversation's copy the store is empty every turn, which
        # is an agent denying the plan it wrote in the previous message (#1077).
        #
        # `still_open` on the conversation's copy only: a finished checklist is
        # history, and seeding it would have the tail reminder call a task nobody
        # is doing "your current plan" (#1221). A resume is mid-plan by
        # construction and goes through untouched.
        seeded_from = plan_items if plan_items is not None else still_open(recorded.plan)
        finished_plan_withheld = seeded_from is None and bool(recorded.plan)
        plan_store = await open_plan_store(seeded_from)
        resources[PLANNING_STORE_RESOURCE] = plan_store
        # Only on a channel run, and bound to the channel the message arrived in
        # before it got here. Absent everywhere else, and `channel_tools` then
        # builds nothing at all - an agent in the dashboard has no channel to
        # ask about, and four tools that can only answer "there is no channel
        # here" are worse than none, because the model keeps trying.
        if channel_directory is not None:
            resources[CHANNEL_DIRECTORY_RESOURCE] = channel_directory
        from app.services.channel_actions import ChannelActionService, with_actions

        if (
            models_ctx.user_id is not None
            and (
                not models_ctx.subject_is_publisher_fallback
                or (channel_directory is not None and channel_directory.destination is not None)
            )
            and isolation is None
            and not public_origin
            and voice is None
            and surface != RunSurface.EVAL
            and watch_sources is None
        ):
            channel_actions = ChannelActionService(
                models_ctx,
                agent.id,
                destination=None if channel_directory is None else channel_directory.destination,
                current_directory=channel_directory,
            )
            reviewed_channels = (
                None
                if routine is None
                else (
                    {} if routine.source_policy is None else routine.source_policy.channel_sources
                )
            )
            granted_actions = await channel_actions.tools(self.db, reviewed=reviewed_channels)
            spec = with_actions(spec, granted_actions, ask_before_sending=routine is None)
            if granted_actions:
                resources["channel_actions"] = channel_actions
        completion_judge = await self._completion_judge(models_ctx, spec, surface=surface)
        step_profile = _browser_step_profile(spec)
        # Resolved here, where the vault and the session are, and built once the run
        # knows whom its requests are for: a fast model for `browse_web`'s steps,
        # which are most of a browse's time.
        step_model = (
            None
            if step_profile is None
            else await self.models.resolve(models_ctx, profile_id=step_profile)
        )
        # Read off the run on a resume, so a continuation reaches the systems
        # the run began on.
        test_connections = await self._test_connections(
            ctx,
            environment_id=(
                existing_run.environment_id if existing_run is not None else environment_id
            ),
        )
        speech_snapshot = (
            OrganizationTextToSpeech.model_validate(existing_run.text_to_speech_defaults)
            if existing_run is not None
            and any(
                binding.enabled
                and binding.id == "text_to_speech"
                and binding.config.get("use_organization_defaults") is True
                for binding in spec.capabilities
            )
            and existing_run.text_to_speech_defaults is not None
            else None
        )
        spec, speech_defaults = await TextToSpeechSettingsService(self.db).resolve_spec(
            ctx.organization_id, spec, snapshot=speech_snapshot
        )
        spec, test_bindings = _with_test_secrets(spec, test_connections.secrets)

        # Unsealed here and handed straight to the factory, which hands them to
        # the capability instances that declared them. They are kept out of
        # `resources` deliberately: a resource may end up in a log line and a
        # secret may not.
        secrets = await self.secrets.resolve_for_bindings(
            ctx, _secret_ids(spec), addresses=_secret_addresses(spec)
        )

        # Whose own MCP connections a personal binding speaks through, and the
        # only place the answer is assembled. Not `ctx.user_id` alone: on a
        # channel an unlinked sender runs under the binding's publisher, and on
        # an API key the context is the key holder's - neither of them is the
        # person talking, so the caller says whether there is one.
        #
        # `owner_user_id` is who the run belongs to, and it is not always whoever
        # is calling. A run that parked for approval is resumed by an approver,
        # so deriving this from `ctx` alone read *their* personal account inside
        # somebody else's conversation - the resume path passes the recorded
        # owner and this falls back to the caller only for a run being started.
        #
        # But a publisher standing in for an unidentified visitor is not a person
        # whose own account may be reached for, even though `acts_for_sender` is
        # set on that surface too: resolving one here would speak to a third-party
        # MCP server with the owner/publisher's own connected-account credentials
        # on behalf of an anonymous guest (#1469). Read from the request on a fresh
        # run and from the parked terms on a resume, where the approver's context
        # is not the run's - the same reason `owner_user_id` is passed rather than
        # taken from `ctx` (#788). It defaults false, so a run parked before this
        # was recorded resolves as it always did rather than losing its tools.
        subject_is_publisher_fallback = (
            restored_publisher_fallback
            if restored_publisher_fallback is not None
            else ctx.subject_is_publisher_fallback
        )
        # Not the same question as `subject_is_publisher_fallback` above, even
        # though a schedule or event trigger sets both from one call
        # (`PrincipalService.for_trigger_fire`). That flag exists to keep an
        # unattended fire from reaching a personal MCP connection or store on
        # its creator's behalf (#1469) - it says nothing about whether
        # `ctx.user_id` is a real, notifiable person. For `RunSurface.SCHEDULE`
        # it is: the trigger's own creator, who wants to hear a run they set up
        # finished or failed. Everywhere else `subject_is_publisher_fallback`
        # is true, `ctx.user_id` is a publisher standing in for a visitor
        # nobody can name (`PrincipalService.for_public_surface`) - not a
        # person to notify. Conflating the two left every scheduled and
        # event-triggered run silently unnotified regardless of who made it.
        initiated_by_publisher_fallback = (
            subject_is_publisher_fallback and surface is not RunSurface.SCHEDULE
        )
        personal_mcp_user_id = (
            (owner_user_id or ctx.user_id)
            if acts_for_sender and not subject_is_publisher_fallback and not in_room
            else None
        )
        personal_mcp = None
        if existing_run is None and surface is RunSurface.API and delegates_personal_mcp_for(ctx):
            personal_mcp_key_id = ctx.api_key_id
        if personal_mcp_key_id is not None:
            person = owner_user_id or ctx.user_id
            if (
                in_room
                or surface is not RunSurface.API
                or person is None
                or subject_is_publisher_fallback
                or current_impersonator() is not None
                or (
                    existing_run is None
                    and not PrincipalService.key_allows(ctx, Perm.MCP_PERSONAL_USE)
                )
            ):
                raise AuthorizationError(message="This run cannot use delegated personal MCP")
            personal_mcp = _PersonalMcpDelegation(
                _personal_mcp_check(
                    personal_mcp_key_id,
                    user_id=person,
                    organization_id=ctx.organization_id,
                    agent_id=agent.id,
                )
            )
            await personal_mcp.require_for(spec.mcp_servers)
            personal_mcp_user_id = person
        # Whether a signed-in person is behind this run even where a personal
        # binding may not speak through their account - true on the API, where a
        # bearer token identifies the caller but their own connections still need
        # explicit delegation, and false where nobody wrote the message at
        # all. It is what tells the gap briefing to explain the refusal rather
        # than tell a signed-in caller that nobody is signed in (#1445).
        sender_present = (
            owner_user_id or ctx.user_id
        ) is not None and not subject_is_publisher_fallback

        # The MCP servers the spec binds, resolved here rather than by each
        # surface. A surface that forgot would produce an agent missing half its
        # tools with nothing to show for it, and the answer would differ between
        # the playground and Slack for no reason anybody could see.
        admitted_mcp_sources = (
            routine.mcp_sources or {}
            if routine is not None and routine.routine_kind == "trigger"
            else None
        )
        personal_sources = admitted_mcp_sources
        if watch_sources is not None:
            personal_sources = {watch_sources.connection_id: source_identity(watch_sources)}
        # What the spec's other tools are called, which no MCP tool may also be (#2890).
        taken_names = taken_tool_names(spec)
        runtime_run_id = existing_run.id if existing_run is not None else uuid4()
        identity_subject = None
        identity_user_id = personal_mcp_user_id if existing_run is None else existing_run.user_id
        if surface is RunSurface.API and existing_run is None and personal_mcp is None:
            identity_user_id = ctx.user_id
        if (
            identity_user_id is not None
            and (surface is RunSurface.API or personal_mcp_user_id is not None)
            # A room answers everyone in it, so its calls vouch for no one of them.
            and not in_room
            and not subject_is_publisher_fallback
            and not runs_as_agent
            and not public_origin
            and not impersonated
            and current_impersonator() is None
            and voice is None
            and routine is None
            and isolation is None
            and (existing_run is None or existing_run.modality != "voice")
        ):
            channel_identity_id = (
                ctx.channel_identity_id
                if existing_run is None
                else existing_run.channel_identity_id
            )
            session_authenticated = (
                ctx.api_key_id is None if existing_run is None else existing_run.key_scopes is None
            )
            if surface is RunSurface.WEB and session_authenticated:
                identity_subject = McpIdentitySubject(
                    identity_user_id, ctx.organization_id, runtime_run_id, "dashboard"
                )
            elif surface in _CHANNEL_SURFACES and channel_identity_id is not None:
                identity_subject = McpIdentitySubject(
                    identity_user_id,
                    ctx.organization_id,
                    runtime_run_id,
                    "channel",
                    channel_identity_id=channel_identity_id,
                )
            elif surface is RunSurface.API and (session_authenticated or personal_mcp is not None):
                identity_subject = McpIdentitySubject(
                    identity_user_id,
                    ctx.organization_id,
                    runtime_run_id,
                    "api",
                    check_delegation=personal_mcp.check_identity
                    if personal_mcp is not None
                    else None,
                )
        runtime_refs = _routine_mcp_refs(spec) if routine is not None else spec.mcp_servers
        interactive_chat = (
            surface == RunSurface.WEB
            and voice is None
            and not public_origin
            and (existing_run is None or existing_run.modality != "voice")
        )
        # Read now: the run's own audience learns its readers only after the
        # toolsets, and a shared chat must neither waive a confirmation nor be
        # handed the person's own day.
        toolset_audience = quoting(
            replace(
                restored_audience
                or derive_audience(
                    user_id=None if runs_as_agent else owner_user_id or ctx.user_id,
                    subject_is_publisher_fallback=subject_is_publisher_fallback,
                    fired_as_creator=ctx.fired_as_creator,
                    room_key=memory_room_key,
                    via_api_key=ctx.api_key_id is not None,
                ),
                shared_transcript=await self._read_by_others(ctx, conversation_id),
            ),
            quotes_others=quotes_others,
        )
        with_the_person = _with_the_person(
            ctx, toolset_audience, surface=surface, routine=routine is not None
        )
        # A person must be listening: a key run or a hosted visitor has none, and the
        # tools that read "my" day would read the key's issuer or the publisher's.
        read_alone = (
            toolset_audience.private
            and toolset_audience.user_id is not None
            and not toolset_audience.shared_transcript
        )
        resolved = await build_toolsets_for_agent(
            self.db,
            organization_id=ctx.organization_id,
            refs=runtime_refs,
            identity_subject=identity_subject,
            identity_agent_name=spec.name,
            include_project_workspace=(
                isolation is None
                and not answer_only
                and not organization_mcp_only
                and watch_sources is None
                and not runs_as_agent
            ),
            agent_id=agent.id,
            allow_mcp_apps=interactive_chat,
            with_the_person=with_the_person,
            read_alone=read_alone,
            quotes_others=quotes_others,
            in_room=in_room,
            sender_user_id=personal_mcp_user_id,
            recheck_sources=personal_mcp is not None,
            test_connections=test_connections.mcp,
            personal_sources=personal_sources,
            organization_sources=admitted_mcp_sources,
            taken_names=taken_names,
            platform_credential=await self._platform_credential(
                spec,
                ctx,
                existing_run,
                runs_as_agent=runs_as_agent,
                agent_id=agent.id,
                run_id=runtime_run_id,
                conversation_id=_routine_source(
                    ctx,
                    surface=surface,
                    conversation_id=conversation_id,
                    memory_room_key=memory_room_key,
                    audience=restored_audience,
                    public_origin=public_origin,
                    impersonated=impersonated or current_impersonator() is not None,
                    existing_run=existing_run,
                ),
            ),
        )
        if personal_mcp is not None:
            personal_mcp.shares_identity = resolved.shares_identity
        history_provenance = _bind_mcp_provenance(history_provenance, resolved.sources)
        if model_spec is not None:
            _require_history_provenance(expected_history_provenance, history_provenance)
        spec_toolsets: list[AbstractToolset[object]] = resolved.toolsets
        if watch_sources is not None and watch_sources.integration_product_id is not None:
            from app.services.integrations import build_watch_toolset

            assert watch_receipt is not None
            spec_toolsets = [
                *spec_toolsets,
                build_watch_toolset(
                    watch_sources,
                    watch_receipt,
                    organization_id=ctx.organization_id,
                    person_id=ctx.subject_id,
                    watch_id=ctx.routine_id,
                    agent_id=agent.id,
                ),
            ]

        if personal_mcp is not None:
            spec_toolsets = [
                AuthorityChecked(wrapped=tools, check=personal_mcp.check) for tools in spec_toolsets
            ]
        if routine is not None and routine.routine_kind == "trigger":
            spec_toolsets = [
                toolset.filtered(lambda _ctx, tool: routine.allows_tool(tool))
                for toolset in spec_toolsets
            ]
        if watch_sources is not None:
            if resolved.unavailable or not spec_toolsets:
                raise BadRequestError(
                    message="The watched source is unavailable; no successful check was made."
                )
            assert watch_receipt is not None
            spec_toolsets = [
                WatchSourceTools(toolset, receipt=watch_receipt) for toolset in spec_toolsets
            ]
        on_use, briefed = _connect_on_use(
            resolved.unavailable,
            refs=spec.mcp_servers,
            user_id=personal_mcp_user_id,
            organization_id=ctx.organization_id,
            request_connection=request_connection,
            taken_names=taken_names,
        )
        context = runtime_context(
            surface.value,
            console_url=settings.FRONTEND_URL,
            linked_sender=personal_mcp_user_id is not None,
            test_environment=settings.ENVIRONMENT in {"local", "development"},
            stranger=runs_as_agent,
        )
        if runs_as_agent:
            # The binding's house style, already in the instructions, carries the
            # member guidance: prepare and resume both reach this point with the
            # run's own flag.
            spec = spec.model_copy(update={"instructions": for_stranger(spec.instructions)})
        if routine is not None:
            from app.schemas.routine_notifications import ROUTINE_RESULT_INSTRUCTIONS

            context += "\n\n" + ROUTINE_RESULT_INSTRUCTIONS
        if context:
            behavior = STRANGER_CHANNEL_BEHAVIOR if runs_as_agent else CHANNEL_BEHAVIOR
            present = CHANNEL_BEHAVIOR in spec.instructions or (
                STRANGER_CHANNEL_BEHAVIOR in spec.instructions
            )
            guidance = "" if present else "\n\n" + behavior
            spec = spec.model_copy(
                update={"instructions": f"{spec.instructions}\n\n{context}{guidance}"}
            )
        spec = _with_personal_service_gaps(
            spec, briefed, surface, sender_present=sender_present, stranger=runs_as_agent
        )
        resources[TURN_NOTICES_RESOURCE] = _turn_notices(briefed, surface)
        spec = _with_unavailable_skills(spec, unavailable_skills)
        missing_services = [
            _service_access_status(personal_service_gap(gap), surface)
            for gap in briefed
            if isinstance(gap, UnavailablePersonalService)
        ]
        unavailable_services = UnavailableServices(missing_services) if missing_services else None
        spec, account_notes = _with_account_notes(spec, resolved.accounts)
        resources[STANDING_TEXTS_RESOURCE] += account_notes
        if routine is not None and routine.routine_kind == "trigger":
            assert routine.source_policy is not None
            # A trusting routine leaves out the creator's own accounts nobody
            # reviewed; `allows_tool` below drops their tools from the run.
            checked = {
                identifier: identity
                for identifier, identity in resolved.sources.items()
                if routine.source_policy.mode != "trust_agent"
                or identifier in routine.source_policy.mcp_sources
            }
            if not set(checked).issubset(routine.source_policy.root_mcp_ids) or any(
                identity != (routine.mcp_sources or {}).get(identifier)
                for identifier, identity in checked.items()
            ):
                raise RoutineSourcesRequired(message="A reviewed routine source is unavailable")
            routine_check = routine.check
        terminal_authorities = {} if mirage_authorities is None else dict(mirage_authorities)
        await self._add_mirage_terminal(
            resources,
            ctx,
            spec,
            person_id=personal_mcp_user_id if acts_for_sender else None,
            authorities=terminal_authorities,
            restoring=mirage_authorities is not None,
        )

        project_ctx = (
            routine.local_context(ctx, public_origin=public_origin)
            if routine is not None
            and routine.source_policy is not None
            and routine.source_policy.project_id is not None
            else ctx
        )
        # A workflow step runs as the workflow's principal, so only the dispatch
        # knows whether an outsider supplied the run's input. Read here rather
        # than trusted to every caller: a step parked before the flag existed
        # wakes with it unset, and a step that forgets to pass it must not lend
        # the run the principal as its person. With no dispatch at all a workflow
        # run counts as public - both callers run inside one.
        #
        # Imported here: `workflow_execution` reaches the `agent.run` node, which
        # imports this module at load.
        from app.services.workflow_execution import context as workflow_context

        dispatching = workflow_context.active()
        public_origin = public_origin or (
            surface is RunSurface.WORKFLOW and (dispatching is None or dispatching.public_origin)
        )
        project = await ProjectService(self.db).for_run(project_ctx, conversation_id)
        project_audience = restored_audience or derive_audience(
            user_id=owner_user_id or ctx.user_id,
            subject_is_publisher_fallback=subject_is_publisher_fallback,
            fired_as_creator=ctx.fired_as_creator,
            room_key=memory_room_key,
            via_api_key=ctx.api_key_id is not None,
        )
        if project is not None and (
            not project_audience.private or subject_is_publisher_fallback or public_origin
        ):
            raise AuthorizationError(
                message="This conversation's project context cannot be disclosed to an unverified room or public audience. Use a linked private conversation.",
                details={"project_id": str(project.id)},
            )
        if project_execution_target == "project":
            if local is not None and local.folder is not None:
                raise BadRequestError(
                    message="Project execution cannot replace an active local computer target. Start a server-only turn instead.",
                    details={},
                )
            if project is None:
                raise BadRequestError(
                    message="Select a conversation project before choosing its executor.",
                    details={},
                )
            if project.backend != "service":
                raise BadRequestError(
                    message="This project stores files only and cannot execute commands.",
                    details={},
                )
        if routine is not None:
            routine.require_project(project)
        run = existing_run
        opened_at = datetime.now(UTC)
        started_at = opened_at if existing_run is None else existing_run.started_at
        if run is None:
            require_admission()
            run = await agent_run_repo.create_run(
                self.db,
                run_id=runtime_run_id,
                organization_id=ctx.organization_id,
                agent_id=agent.id,
                # A draft under test, or an unpublished candidate, has no version;
                # naming the current one would credit its answers to something it
                # did not run.
                agent_version_id=version_id,
                improvement_run_id=isolation.improvement_run_id if isolation else None,
                user_id=ctx.user_id,
                trigger_id=ctx.routine_id if ctx.routine_kind == "trigger" else None,
                routine_origin_id=ctx.routine_id,
                routine_kind=ctx.routine_kind,
                routine_policy=(
                    watch_sources.model_dump(mode="json")
                    if watch_sources is not None
                    else None
                    if routine is None
                    else {
                        "activation_id": None
                        if ctx.routine_dispatch_id is None
                        else str(ctx.routine_dispatch_id),
                        "acts_as_creator": routine.acts_as_creator,
                        "result_mode": routine.result_mode,
                        "chat_mode": routine.chat_mode,
                        "delivers_to": None
                        if routine.delivers_to is None
                        else str(routine.delivers_to),
                        "approved_sources": None
                        if routine.source_policy is None
                        else routine.source_policy.model_dump(mode="json"),
                        "local_target_hash": routine.local_target_hash,
                        "mcp_sources": MCP_SOURCES.dump_python(
                            routine.mcp_sources or {}, mode="json"
                        ),
                    }
                ),
                routine_activation_at=None
                if watch_receipt is None
                else watch_receipt.activation_at,
                initiated_by_publisher_fallback=initiated_by_publisher_fallback,
                runs_as_agent=runs_as_agent,
                key_scopes=(
                    None
                    if ctx.key_scopes is None
                    else sorted(scope.value for scope in ctx.key_scopes)
                ),
                conversation_id=conversation_id,
                was_in_room=in_room,
                source_room_ids=source_rooms,
                environment_id=environment_id,
                exposure_id=exposure.id if exposure else None,
                channel_identity_id=ctx.channel_identity_id,
                surface=surface.value,
                # A call spends on its realtime model and key, not the chat profile's.
                model_label=voice.model_label
                if voice is not None
                else model_spec.label
                if model_spec is not None
                else "Local model",
                provider=voice.provider
                if voice is not None
                else model_spec.provider
                if model_spec is not None
                else "ollama",
                secret_id=voice.secret_id
                if voice is not None
                else model_spec.secret_id
                if model_spec is not None
                else None,
                modality="voice" if voice is not None else "text",
                started_at=opened_at,
                is_test=is_test,
                test_spec=test_spec,
                text_to_speech_defaults=speech_defaults.model_dump(mode="json")
                if speech_defaults is not None
                else None,
            )
            if new_run is not None:
                new_run.row = run
            if source_rooms and conversation_id is not None:
                await conversation_repo.quote_rooms(self.db, conversation_id, source_rooms)
        elif run.skill_uses_recorded:
            # Recorded up to the park; this segment's uses are unknown until its own
            # finish writes them. A segment already lost stays lost.
            run.skill_uses_recorded = None
        # Two lookups, because the caps they feed meter two different things. The
        # agent's own cap used to read the organization-wide number below, which
        # made `AgentSpec.budget.monthly_usd` a second organization cap wearing
        # an agent's name: an agent with a $10 limit was refused once its
        # *neighbours* had spent $10, and nothing ever isolated its own spend.
        # Each on a session of its own, never the run's. The budget capability
        # reads its baseline once, immediately before the run's first model
        # request - a read on the shared session there would open a transaction
        # that then sits `idle in transaction` for the rest of the run, holding
        # the very connection the opening commit in `_run` exists to hand back:
        # measured under 18 concurrent runs, the three past the pool waited 26
        # seconds at this read (#12). A session of its own from `get_db_context`:
        # a pooled connection checked out for the read and handed straight back,
        # on the loop that owns the pools, and a `NullPool` engine on any other -
        # the case a trigger's run in the worker used to need this to be the
        # worker context for. That was a new connection, a SCRAM handshake and
        # four statements of dialect start-up, two or three times per run (#2248).
        # Both leave this run's own row out. A baseline is what *other* runs have
        # already spent; what this one spends is the ledger's, and on a resume
        # the two are the same money. A run that spent $6 and parked has
        # `cost_usd = 6.00` committed, and the ledger is re-seeded with that $6
        # so finishing does not overwrite the cost with only the continuation's -
        # summed as well, the first model request after an approval saw $12
        # against a $10 cap and refused a run with $4 of headroom (#15). On a
        # fresh run the row is there too, at zero, so this changes nothing and
        # needs no branch.
        # A call reads them again at every heartbeat (#54), so those re-reads take
        # the pooled session rather than an engine and connection of their own
        # each time - a call runs on the API worker's own loop, where that pool
        # lives, and a heartbeat reads them holding no other connection. Each
        # lookup's first read stays on the worker context: it is the call's start
        # check, made while the starter's own transaction holds a pooled
        # connection, and a second checkout from the same pool there waits on a
        # pool the concurrent starts themselves have taken.
        read_before: set[str] = set()

        def spend_session(lookup: str) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
            if voice is None or lookup not in read_before:
                read_before.add(lookup)
                return get_worker_db_context
            return get_db_context

        since, until = budget_window(started_at)

        async def agent_period_spend() -> Decimal:
            async with spend_session("agent")() as db:
                return await agent_run_repo.sum_cost_since(
                    db,
                    organization_id=ctx.organization_id,
                    since=since,
                    until=until,
                    agent_id=agent.id,
                    include_delegations=True,
                    exclude_run_id=run.id,
                )

        async def agent_hour_spend() -> Decimal:
            async with spend_session("hour")() as db:
                return await agent_run_repo.sum_cost_since(
                    db,
                    organization_id=ctx.organization_id,
                    since=hour_start(),
                    agent_id=agent.id,
                    include_delegations=True,
                    exclude_run_id=run.id,
                )

        async def org_period_spend() -> Decimal:
            async with spend_session("organization")() as db:
                return await organization_spend_since(
                    db, ctx.organization_id, since, until=until, exclude_run_id=run.id
                )

        group_limits = await self._group_limits(
            self._department_context(ctx, existing_run),
            exclude_run_id=run.id,
            since=since,
            until=until,
        )

        # Capture the agent executor before the project supplies its staging/file workspace.
        execution_spec = spec
        execution_config = sandbox_config(execution_spec)
        independent_agent_workspace = project is not None and (
            local is None or local.folder is None
        )
        if project is not None:
            spec = _in_project(spec, project)
            resources[STANDING_TEXTS_RESOURCE].append(_project_reference(project))
        if (
            answer_only
            and local_model_choice is None
            and not isinstance(model_spec, NativeModelSpec)
        ):
            spec = _answer_only(spec)

        # Opened after the run row, because a run-scoped workspace keys on it,
        # and before the agent, because the capability reads the backend out of
        # `resources`. Nothing starts here for a container-backed one: the
        # client opens its session on the first tool call, so an agent granted a
        # workspace it never touches costs nothing.
        workspace_ctx = models_ctx if local is not None else ctx
        if routine is not None and local is not None:
            workspace_ctx = routine.local_context(workspace_ctx, public_origin=public_origin)
        workspace_identity = WorkspaceIdentity(
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            run_id=run.id,
            conversation_id=conversation_id,
            # A publisher standing in for a visitor, or a trigger's creator as
            # an authority rather than a person, has no workspace of their own
            # here - the rule memory and personal connections keep. Without it a
            # `user`-scoped workspace opened the publisher's own for every
            # stranger on their widget, and the creator's own for every fire
            # that may not read their notes (#2027).
            # And a key, which is not the person it was issued by.
            user_id=(
                None
                if workspace_ctx.user_id is None
                or subject_is_publisher_fallback
                or workspace_ctx.api_key_id is not None
                else str(workspace_ctx.user_id)
            ),
            channel_key=channel_key,
            project_id=project.id if project is not None else None,
        )
        workspace = await self.workspaces.open(
            spec,
            ctx=workspace_ctx,
            identity=workspace_identity,
            # What the binding that admitted this run says, if it says anything.
            # The same agent in web chat and on a Slack bot is one agent in two
            # situations, and one value for both was the wrong shape. A project's
            # container is the project's, whatever either says. Isolated evals
            # instead get a disposable workspace per attempt: they have no chat
            # and must never share the agent's or caller's persistent files.
            scope_override=(
                "run"
                if isolation is not None or in_room
                else "conversation"
                if runs_as_agent
                else "project"
                if project is not None
                else cast("SessionScope | None", exposure.session_scope)
                if exposure is not None and exposure.session_scope
                else None
            ),
            on_wait=on_sandbox_wait,
            local=local,
            defer_local=request_computer_access is not None and routine is None,
            time_zone=run_zone,
        )
        if (
            project is not None
            and workspace is None
            and isolation is None
            and not answer_only
            and not organization_mcp_only
            and (local is None or local.folder is None)
        ):
            workspace = await self.workspaces.open_project(
                workspace_ctx, project, time_zone=run_zone
            )
        # Defer the root's tools, preserving the author's shared requirements
        # when resolving delegates that may ask for this same computer first.
        delegation_capabilities = spec.capabilities
        spec, computer_on_use = _defer_computer_access(
            spec,
            callback=request_computer_access,
            coding_available=(
                project is not None
                and (local is None or local.folder is None)
                and execution_config is not None
                and execution_config.backend == "service"
            )
            or _coding_available(
                {WORKSPACE_RESOURCE: workspace.workspace} if workspace is not None else {}
            ),
            device_available=bool(
                _computer_resources({WORKSPACE_RESOURCE: workspace.workspace})
                if workspace is not None
                else {}
            ),
        )
        if existing_run is None and ctx.routine_activation_id is not None:
            from app.services.routine_devices import admit_activation

            # Workspace opening performs the final effect-free device check. Its
            # offline result must leave the activation waiting. This marker then
            # commits with the new run at _run's opening boundary, before model
            # calls; delegates inherit authority without re-admitting the parent.
            await admit_activation(self.db, ctx)
            ctx = replace(ctx, routine_activation_id=None)
            models_ctx = replace(models_ctx, routine_activation_id=None)
        if local is not None and (local.browser or local.computer) and local.folder is None:
            session_id = await self._browser_session(workspace_ctx, local)
            if local.browser:
                resources["local_browser_session"] = session_id
            if local.computer:
                resources["local_computer_session"] = session_id
        if local is not None and (
            local.model_service is not None
            or local.mcp_services
            or ((local.browser or local.computer) and local.folder is not None)
        ):
            # _open_local has authenticated the actual sender and resolved only
            # their own paired session before any local service is contacted.
            from app.services.device_hub import (
                DeviceWorkspace,
                describe_service,
                local_mcp_toolset,
                local_model_spec,
            )

            if workspace is None or not isinstance(workspace.workspace.backend, DeviceWorkspace):
                raise BadRequestError(message="Local services require your own connected computer")
            session_id = workspace.workspace.backend.session_id
            if local.browser:
                resources["local_browser_session"] = session_id
            if local.computer:
                resources["local_computer_session"] = session_id
            if local_model_choice is not None:
                service_id, profile_id = local_model_choice
                service = await describe_service(session_id, service_id, "model")
                model_spec = local_model_spec(profile_id, session_id, service)
                history_provenance = _bind_mcp_provenance(
                    _history_provenance(
                        agent.id,
                        spec,
                        model_spec,
                        provenance_user_id,
                        recipients=_conversation_recipients(spec, reviewer_models),
                    ),
                    resolved.sources,
                )
                _require_history_provenance(expected_history_provenance, history_provenance)
                run.model_label = model_spec.label
                run.provider = model_spec.provider
                run.secret_id = None
            for service_id in dict.fromkeys(local.mcp_services):
                service = await describe_service(session_id, service_id, "mcp")
                spec_toolsets.append(local_mcp_toolset(session_id, service))

        # Local inference was resolved only after the workspace authenticated its owner.
        assert model_spec is not None

        # Apply the room policy after checking the original configuration for
        # replay, but before the run or its specialists inherit tracing settings.
        # The exporter can belong to someone outside the room.
        if in_room or source_rooms or from_room_run:
            spec = without_trace_content(spec)

        # What a call's realtime model is told: the briefings below describe a
        # workspace and skill files only its text twin can reach.
        spec = _with_execution_environment(spec, local, stranger=runs_as_agent)
        spoken_spec = spec
        materialised: MaterialisedSkills | None = None
        started_with: set[str] | None = None
        earlier: EarlierAttachments | None = None
        checked_earlier = False
        can_parse_documents = spec.skip_document_text_companions or (
            workspace is not None and workspace.parses_documents
        )
        if workspace is not None:
            resources[WORKSPACE_RESOURCE] = workspace.workspace
            resources[WORKSPACE_SHARED_RESOURCE] = await self._workspace_shared(
                ctx, workspace.scope, conversation_id
            )
            resources[SPILL_LOG_RESOURCE] = workspace.spills
            if independent_agent_workspace:
                spec = spec.model_copy(
                    update={
                        "instructions": f"{spec.instructions}\n\n"
                        "Project file tools access the shared project namespace. Generic file tools "
                        "and default commands use your own configured workspace, whose runtime may "
                        "differ from the project's. Bound skill files are prepared only in your "
                        "agent workspace on first use; do not assume they exist in the project "
                        "executor. Project uploads remain shared project files. On a mount-enabled "
                        "private Docker workspace, commands can read the original files under the "
                        "server-provided PROJECT_DIR, without transferring or uploading them again. "
                        "Run bound skill scripts in your own workspace and pass their input and "
                        "explicit shared result paths under PROJECT_DIR. Save only requested "
                        "results there; keep private skill assets and scratch files with the agent."
                    }
                )
                if resources["skills"] and execution_config is not None:
                    spec = _with_skills_briefing(spec, deferred=True)
            else:
                spec = _with_workspace_briefing(spec, workspace)
            # Skills as files, beside the shell that can run them. A skill whose
            # resource is a script is otherwise text the model can quote and not
            # execute, while the same agent has `execute` one tool call away - and
            # `collect_changes` diffs these files to turn an agent's edit into a
            # proposal a person accepts.
            #
            # They were removed for a turn because every workspace listing was
            # mostly skill files an agent had not written, and that was the right
            # complaint about the wrong thing: the files belong on disk, where the
            # agent and the proposal flow use them, and not in a browser about what
            # an agent is keeping *for a person*. `browsable` is where they are
            # dropped instead (#1064).
            #
            # A sandbox's are written on its first use instead, by `_start_turn_on_first_use`
            # once the prepared run exists: writing them here opened the session -
            # a container start on a new conversation, a round trip per file on every
            # turn - before the model saw a token, for a turn that may never touch
            # the sandbox. The briefing cannot wait for the writes, so it is given
            # whenever there are skills, worded so it does not claim they landed.
            #
            # And the files of this agent's turns that stopped before writing them,
            # put back (#2481) - on the same first use, or here for a `state`
            # workspace, and before the snapshot either way so a file put back is
            # not read as this turn's output. Only on a run by a person, in a
            # session: a publisher standing in for a visitor or a key's holder is
            # not whoever attached the file - the same subjects the workspace
            # identity above refuses. A resume looks again only when its own
            # person continues it, since a sandbox may first be used after the
            # park; one released by another approver opens the approver's
            # workspace, and `chat_file_repo` does not let that run's finishing
            # close the window.
            # A room file goes to a model only on its explicitly addressed post.
            if (
                not in_room
                and conversation_id is not None
                and ctx.user_id is not None
                and ctx.api_key_id is None
                and not subject_is_publisher_fallback
                and (
                    existing_run is None
                    or (existing_run.user_id == ctx.user_id and started_by_a_person(existing_run))
                )
            ):
                earlier = await find_earlier_attachments(
                    self.db,
                    conversation_id=conversation_id,
                    organization_id=ctx.organization_id,
                    user_id=ctx.user_id,
                    agent_id=agent.id,
                    can_parse=can_parse_documents,
                    # A file the input edge would refuse is never put back
                    # (#2481): its turn may have stopped before the edge ran.
                    screen=input_screen_for(spec),
                )
                checked_earlier = True
            if earlier is not None:
                spec = _with_earlier_attachments_briefing(
                    spec, project_files=independent_agent_workspace
                )
            if isinstance(workspace.workspace, RecordingWorkspace):
                if resources["skills"] and not independent_agent_workspace:
                    spec = _with_skills_briefing(spec, deferred=True)
            else:
                if not independent_agent_workspace:
                    materialised = await self._materialise_initial_skills(
                        workspace, resources["skills"], resources[SKILL_BODIES_RESOURCE]
                    )
                    if materialised.written:
                        spec = _with_skills_briefing(spec)
                if earlier is not None:
                    await restore_earlier_attachments(
                        workspace.workspace, earlier, can_parse=can_parse_documents
                    )
                # After the skills are written, so materialising them does not read as
                # the turn's own output.
                started_with = await workspace_snapshot(workspace.workspace)

        skills_session: UUID | None = None
        if local is not None and local.skills:
            # Read on the person's own computer, in place, for a chat that chose its
            # sources; the instruction files come last in what the model reads.
            from app.services.device_hub import (
                DeviceWorkspace,
                local_skills_context,
            )

            backend = workspace.workspace.backend if workspace is not None else None
            skills_session = (
                backend.session_id
                if isinstance(backend, DeviceWorkspace)
                else await self._browser_session(workspace_ctx, local)
            )
            skills_context = await local_skills_context(
                skills_session,
                local.skills,
                folder=local.folder,
                computer_grant=local.computer_grant,
                conversation_id=conversation_id,
                agent_id=agent.id,
            )
            spec_toolsets.append(skills_context.toolset)
            resources[STANDING_TEXTS_RESOURCE].append(
                StandingText("local_instructions", skills_context.briefing)
            )

        from app.agents.capabilities.coding_agent._personal import PERSONAL_EXECUTOR
        from app.services.personal_coding import PersonalCodingSessionFactory

        personal_config = project_sandbox(project) if project is not None else sandbox_config(spec)
        if (
            routine is None
            and surface in (RunSurface.WEB, RunSurface.API)
            and not subject_is_publisher_fallback
            and ctx.user_id is not None
            and ctx.api_key_id is None
            and ctx.key_scopes is None
            and personal_config is not None
            and personal_config.backend == "service"
        ):
            resources[PERSONAL_EXECUTOR] = PersonalCodingSessionFactory(
                ctx=ctx,
                spec=spec,
                config=personal_config,
                agent_id=agent.id,
                project_id=project.id if project is not None else None,
                time_zone=run_zone,
            )

        resources["background_tasks.model_profile_id"] = model_spec.profile_id
        if local is not None and local.coding_agent is not None:
            resources[LOCAL_CODING_PREFERENCES] = CodingPreferences(
                model=local.coding_model, effort=local.coding_effort
            )

        if local is not None:
            resolved_session = (
                resources.get("local_browser_session")
                or resources.get("local_computer_session")
                or skills_session
            )
            resources["background_tasks.local"] = _background_target(
                local,
                None if workspace is None else workspace.workspace,
                resolved_session if isinstance(resolved_session, UUID) else None,
            )

        async def tool_consent(request: ApprovalRequest) -> UUID | None:
            async with get_db_context() as consent_db:
                return await ApprovalService(consent_db).remembered_consent(
                    ctx,
                    run.id,
                    tool_name=request.tool_name,
                    account=request.account,
                )

        async def plan_consent(
            request: ApprovalRequest, used_in_run: Callable[[UUID], int]
        ) -> PlanGrant | None:
            async with get_db_context() as consent_db:
                return await ApprovalService(consent_db).plan_consent(
                    ctx,
                    run.id,
                    tool=request.tool_name.removeprefix(f"{PLATFORM_MCP_PREFIX}_"),
                    tool_id=request.tool_name,
                    tool_args=request.tool_args,
                    used_in_run=used_in_run,
                )

        channel = ApprovalChannel(
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            run_id=run.id,
            decided=decided,
            # One entry per delegation the run parked inside, nested ones included.
            continuing=dict(already_continuing),
            carded=carded_continuations,
            stopped_plans=set(already_stopped_plans),
            tool_consent=(
                tool_consent
                if approval_mode is ApprovalMode.FOLLOW_AGENT
                and surface is RunSurface.WEB
                and ctx.user_id is not None
                and run.parent_run_id is None
                and run.conversation_id is not None
                else None
            ),
            # A person who asked to be asked about everything is asked about everything.
            plan_consent=(
                plan_consent
                if approval_mode is not ApprovalMode.ASK_ALL
                and surface is RunSurface.WEB
                and ctx.user_id is not None
                and run.parent_run_id is None
                and run.conversation_id is not None
                else None
            ),
            # A blanket waiver in a private chat cannot authorize reads
            # whose results the agent will share with other room members.
            full_chat_consent=(
                ctx if approval_mode is ApprovalMode.APPROVE_EVERYTHING and not in_room else None
            ),
            # Only ever set by a checked `APPROVE_ALL` - `_allowed_approval_mode`
            # has already refused a caller who may not waive, an organization that
            # does not allow it, and every surface but the web chat.
            standing_consent_by=(
                ctx.user_id if approval_mode is ApprovalMode.APPROVE_ALL else None
            ),
            nobody_waits=spec.unattended_approval == "continue"
            and _unattended(ctx, surface=surface, routine=routine is not None),
        )

        # Everything a delegation needs, resolved while there is still a session
        # and a principal to resolve it with. `None` for an agent that does
        # not delegate, and then nothing new reaches `resources` at all - the
        # assembly below is what it was before delegation existed.
        run_budget = _RunBudget()
        runtimes: list[SubagentRuntime] = []
        delegations: list[RecordedDelegation] = []
        delegate_recorders: list[tuple[UUID, RunRecorder]] = []
        stash = DelegationStash(
            mirage_authorities=terminal_authorities,
            restoring_mirage=mirage_authorities is not None,
            discovered={} if discovered_delegates is None else discovered_delegates,
            resuming=resuming,
            spent=already_spent,
            started=already_started,
            to_register={} if specialists is None else {k: list(v) for k, v in specialists.items()},
        )
        # Who the run is about, for its deps and its delegates'. A run that is its agent
        # names nobody: a decider resuming it is a member, and `ctx` is theirs.
        audience_user_id = None if runs_as_agent else owner_user_id or ctx.user_id
        # Whether an administrator started this run as its person: stated by a
        # resume from the stored terms, otherwise read from the request that is
        # starting it or the workflow dispatch it runs inside - the only places
        # that still know. Carried on the deps and the admitted terms, because
        # the ambient request state is gone in a spawned task, a worker and a
        # run resumed after an approval.
        impersonated = (
            impersonated
            or current_impersonator() is not None
            or (dispatching is not None and dispatching.impersonated)
        )
        # The run's own person. On a resume that is `owner_user_id` alone, never
        # the approver's `ctx.user_id`: a run whose member was deleted lost its
        # owner to `SET NULL`, and the approver releasing it must not fill the gap.
        run_person = run_person_for(
            user_id=owner_user_id if existing_run is not None else audience_user_id,
            subject_is_publisher_fallback=subject_is_publisher_fallback,
            surface=surface,
            public_origin=public_origin,
        )
        # Whom the run's model requests are for, for a profile that tells its gateway:
        # one for the whole run, so its delegates' requests name the same member.
        model_member = RunModelMember(
            organization_id=ctx.organization_id,
            run_id=run.id,
            agent_id=agent.id,
            person_id=run_person,
            impersonated=impersonated,
        )
        if step_model is not None:
            resources[BROWSER_STEP_MODEL_RESOURCE] = replace(
                step_model, member=model_member
            ).build()
        runtime = await self._delegation_runtime(
            ctx,
            allow_mcp_apps=interactive_chat,
            request_computer_access=request_computer_access,
            models_ctx=models_ctx,
            personal_models_blocked=(
                in_room
                or public_origin
                or voice is not None
                or (
                    local is not None
                    and (local.model_service is not None or local.conversation_runtime is not None)
                )
            ),
            spec=spec.model_copy(update={"capabilities": delegation_capabilities}),
            agent=agent,
            run=run,
            surface=surface,
            user_name=user_name,
            audience_user_id=audience_user_id,
            runs_as_agent=runs_as_agent,
            personal_mcp_user_id=personal_mcp_user_id,
            personal_mcp=personal_mcp,
            identity_subject=identity_subject,
            model_member=model_member,
            sender_present=sender_present,
            resources=resources,
            approvals=channel,
            budget=run_budget,
            render_variables=rendering.variables,
            runtimes=runtimes,
            delegations=delegations,
            delegate_recorders=delegate_recorders,
            stash=stash,
            test_connections=test_connections,
            isolation=isolation,
            answering_call=None if voice is None else voice.options,
            routine_check=routine_check,
            routine_action_check=None if routine is None else routine.action_policy,
            routine_sources=None if routine is None else routine.mcp_sources or {},
            with_the_person=with_the_person,
            read_alone=read_alone,
            quotes_others=quotes_others,
        )
        if runtime is not None:
            resources[SUBAGENT_RUNTIME_RESOURCE] = runtime
        resources[RUN_COUNTS_RESOURCE] = stash.live
        # The versions the run could answer from: its own and its specialists'. A
        # resumed run serves what its lines say now, which may be newer than what it
        # started on, so it keeps both.
        served = _served([*skills, *resources[SPECIALIST_SKILLS_RESOURCE]])
        run.skill_version_ids = list(dict.fromkeys([*(run.skill_version_ids or []), *served]))

        # The audience is the run's own, not the resuming caller's: an approver
        # releasing somebody else's run must not become the person its memory is kept
        # for or whose conversations it may search (#788). On a resume it is restored
        # verbatim rather than re-derived, because the facts it was derived from -
        # whether the subject was a publisher stand-in, whether the chat account was
        # linked, whether the chat was a room - are all gone with the request that
        # carried them.
        audience = restored_audience or derive_audience(
            user_id=audience_user_id,
            subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
            fired_as_creator=ctx.fired_as_creator,
            room_key=memory_room_key,
            via_api_key=ctx.api_key_id is not None,
        )
        audience = quoting(
            replace(
                audience,
                # Read by anyone besides the person - a view share or a public link
                # shows the answer as surely as an edit share does (Codex on #3959).
                shared_transcript=project is not None
                or await self._read_by_others(ctx, conversation_id),
            ),
            quotes_others=quotes_others,
        )

        async def open_agent_executor(db: AsyncSession, actor: Principal) -> OpenWorkspace | None:
            opened = await SandboxWorkspaceService(db, operation_db=self.db).open(
                execution_spec,
                ctx=actor,
                identity=replace(
                    workspace_identity,
                    user_id=None
                    if actor.user_id is None
                    or actor.api_key_id is not None
                    or actor.subject_is_publisher_fallback
                    else str(actor.user_id),
                ),
                scope_override=cast("SessionScope | None", exposure.session_scope)
                if exposure is not None and exposure.session_scope
                else None,
                on_wait=on_sandbox_wait,
                local=None,
                defer_local=False,
                time_zone=run_zone,
            )

            if opened is not None:
                await _start_agent_skills_on_first_use(
                    opened, prepared, resources["skills"], resources[SKILL_BODIES_RESOURCE]
                )
            return opened

        project_workspace = None
        project_capable = (
            project is not None
            or workspace is not None
            or resolved.project_context is not None
            or any(
                binding.enabled and binding.id == SANDBOX_CAPABILITY_ID
                for binding in spec.capabilities
            )
        )
        if project_capable and isolation is None and not answer_only and not organization_mcp_only:
            project_actor = await self._run_owner_context(ctx, existing_run)
            project_workspace = RunProjectWorkspace(
                None if workspace is None else workspace.workspace,
                replace(
                    project_actor or ctx,
                    user_id=run_person if project_actor is not None else None,
                    subject_is_publisher_fallback=run_person is None or project_actor is None,
                ),
                require_project=None if routine is None else routine.require_project,
                run_id=run.id,
                conversation_id=conversation_id,
                filesystem_binding_id=None
                if workspace is None
                else workspace.filesystem_binding_id,
                # Only a workspace the console can address on its own: a project
                # chat's is the project's, and a local folder is not the server's.
                agent_workspace_id=workspace.row_id
                if workspace is not None
                and project is None
                and (local is None or local.folder is None)
                else None,
                audience=audience,
                granted_scopes=DEFAULT_GRANTED_SCOPES,
                admitted_actor=project_actor if project is not None else None,
                conversation_project_id=None if project is None else project.id,
                time_zone=run_zone,
                original_scope=(
                    exposure.session_scope
                    if exposure is not None and exposure.session_scope
                    else execution_config.session_scope
                    if execution_config is not None
                    else None
                )
                if project is not None and (local is None or local.folder is None)
                else None
                if workspace is None
                else workspace.scope,
                allow_project_execution=local is None or local.folder is None,
                shell_tools_enabled=execution_config is not None
                and execution_config.include_execute,
                execution_target_pin=project_execution_target,
                open_agent_executor=open_agent_executor
                if project is not None and (local is None or local.folder is None)
                else None,
                agent_execution_available=(
                    execution_config is not None
                    and execution_config.include_execute
                    and execution_config.backend == "service"
                )
                if project is not None and (local is None or local.folder is None)
                else None,
            )
            if project is not None:
                project_workspace.initialize(
                    project,
                    execution_target=project_execution_target or "agent",
                )
            if resolved.project_context is not None:
                resolved.project_context.port = project_workspace
            resources[PROJECT_WORKSPACE_RESOURCE] = project_workspace
            if workspace is not None and (local is None or local.folder is None):
                resources[WORKSPACE_RESOURCE] = project_workspace.workspace
        hand_off: CallWorker | None = None
        may_see_hidden_calls = approval_mode is not ApprovalMode.ASK_ALL or (
            asked_by is not None and await self.registry.may_view_configuration(asked_by, agent)
        )
        handed = [] if voice is None else handed_off(spec)
        if voice is not None and handed:
            call = voice.options
            twin_spec = spec

            def build_twin() -> BuiltAgent:
                # The agent's own text run in every respect but its approvals,
                # which the call settles: built like a delegate, on the run's
                # guard, so its spend is the call's and the call's caps bind it.
                return build_agent(
                    twin_spec,
                    model_spec,
                    organization_id=ctx.organization_id,
                    agent_id=agent.id,
                    agent_version_id=run.agent_version_id,
                    run_id=run.id,
                    run_started_at=run.started_at or run.created_at,
                    conversation_id=run.conversation_id,
                    user_id=None if audience_user_id is None else str(audience_user_id),
                    user_name=user_name,
                    extra_capabilities=(
                        *guard_for(routine_check, agent_id=agent.id),
                        *(() if routine is None else routine.tools_off(twin_spec)),
                    ),
                    routine_action_check=None if routine is None else routine.action_policy,
                    audience=audience,
                    run_person=run_person,
                    impersonated=impersonated,
                    acts_as_agent=runs_as_agent,
                    granted_scopes=DEFAULT_GRANTED_SCOPES,
                    resources=resources,
                    secrets=secrets,
                    reviewer_models=reviewer_models,
                    model_member=model_member,
                    extra_toolsets=[*(extra_toolsets or []), *spec_toolsets],
                    request_approval=channel,
                    gate_every_tool=approval_mode is ApprovalMode.ASK_ALL,
                    in_room=in_room,
                    may_see_hidden_calls=may_see_hidden_calls,
                    shared_budget=run_budget.guard,
                    answering_call=call,
                )

            def report_hand_off(spent: HandOffSpend) -> None:
                # A row of its own, as a delegation's: the twin spends on the text
                # model and key, which the call's row - the realtime key's - would
                # otherwise carry on the Spend card (Codex on #2204). A call runs a
                # published version; without one the money stays on the call's row.
                version_id = run.agent_version_id
                if version_id is None:
                    return
                delegations.append(
                    RecordedDelegation(
                        id=uuid4(),
                        agent_id=agent.id,
                        agent_version_id=version_id,
                        task_id=spent.task_id,
                        status=RunStatus.FAILED if spent.error else RunStatus.COMPLETED,
                        model_label=model_spec.label,
                        provider=model_spec.provider,
                        secret_id=model_spec.secret_id,
                        input_tokens=spent.share.input_tokens,
                        output_tokens=spent.share.output_tokens,
                        cache_read_tokens=spent.share.cache_read_tokens,
                        cache_write_tokens=spent.share.cache_write_tokens,
                        cost_usd=spent.share.cost_usd,
                        cost_is_partial=spent.share.has_unpriced_models,
                        started_at=spent.started_at,
                        ended_at=spent.ended_at,
                        error=spent.error,
                    )
                )

            hand_off = CallWorker(
                build_twin,
                workspace=None if workspace is None else workspace.workspace,
                capability_names=[capability_def(capability_id).name for capability_id in handed],
                report=report_hand_off,
            )
        room_reader: RoomReader | None = None
        if (
            in_room
            and conversation_id is not None
            and speaker is not None
            and not answer_only
            and not organization_mcp_only
        ):
            room_reader = RoomReader(
                RoomReading(ctx.organization_id, conversation_id, speaker),
                workspace=None if workspace is None else workspace.workspace,
                can_parse=can_parse_documents,
                screen=input_screen_for(spec),
                read=partial(
                    turn_files,
                    organization_id=ctx.organization_id,
                    spec=spec,
                    reads_originals=can_parse_documents and workspace is not None,
                ),
            )
        if answer_only:
            spec = _answer_only(spec)
            spec_toolsets = []
            extra_toolsets = []
            on_use = None
            computer_on_use = None

        if organization_mcp_only:
            spec = _organization_mcp_only(spec)
            extra_toolsets = []
            on_use = None
            computer_on_use = None

        if (
            surface is RunSurface.WEB
            and conversation_id is not None
            and version_id is not None
            and audience.private
            and audience_user_id == ctx.user_id
            and ctx.user_id is not None
            and ctx.api_key_id is None
            and not ctx.subject_is_publisher_fallback
            and not public_origin
            and not impersonated
            and current_impersonator() is None
            and isolation is None
            and not is_test
            and voice is None
            and routine is None
            and not answer_only
            and not organization_mcp_only
        ):
            from app.services.conversation_environment_agent import AgentEnvironment
            from app.services.conversation_environment_delegates import (
                NESTED_DESKTOP_AUTHORITY,
                NestedDesktopAuthority,
                SharedDesktopWorkspace,
            )

            shared_desktop = None
            if (
                workspace is not None
                and workspace.kind == "service"
                and workspace.connection_id is not None
            ):
                if workspace.connection_fingerprint is None:
                    raise ConflictError(
                        message="The shared executor has no verified connection identity"
                    )
                shared_desktop = SharedDesktopWorkspace(
                    workspace.connection_id,
                    workspace.scope_key,
                    workspace.connection_fingerprint,
                    "project" if workspace.scope == "project" else "agent",
                    project.id if workspace.scope == "project" and project is not None else None,
                )

            def owned_environment(kind: Literal["browser", "desktop"]) -> AgentEnvironment:
                return AgentEnvironment(
                    ctx,
                    conversation_id=conversation_id,
                    agent_id=agent.id,
                    version_id=version_id,
                    run_id=run.id,
                    target=project_execution_target or "agent",
                    kind=kind,
                    workspace=shared_desktop if kind == "desktop" else None,
                )

            if _delegation_config(spec) is not None:
                resources[NESTED_DESKTOP_AUTHORITY] = NestedDesktopAuthority(
                    ctx,
                    agent.id,
                    version_id,
                    run.id,
                    conversation_id,
                    project_execution_target or "agent",
                    shared_desktop,
                    shares_workspace=workspace is not None or project_workspace is not None,
                )
            if "local_browser_session" not in resources:
                resources["conversation_browser"] = owned_environment("browser").browser()
            if "local_computer_session" not in resources:
                desktop_environment = owned_environment("desktop")
                resources["conversation_desktop"] = desktop_environment.desktop()
                from app.services.conversation_environment_project_files import (
                    retained_project_mount,
                )

                if project_workspace is not None and retained_project_mount(spec, secrets):
                    project_workspace.environment_project_directory = (
                        desktop_environment.project_directory
                    )
                    project_workspace.finish_environment_project_directory = (
                        desktop_environment.finish
                    )

        # Resolved once per run; a resumed run keeps the snapshot its first turn read.
        channel_context = (
            restored_channel_context
            if existing_run is not None
            else ""
            if channel_directory is None
            else await resolve_prompt_variables(CHANNEL_CONTEXT, channel_directory)
        )
        if channel_context:
            resources[STANDING_TEXTS_RESOURCE].append(
                StandingText(
                    "channel_context",
                    screen_channel_reference(channel_context, input_screen_for(spec)),
                )
            )

        # Only the main answer reaches the rich chat renderer. By now the run's
        # tool restrictions are final and the voice twin and delegates are separate.
        if interactive_chat and not runs_as_agent and spec.output_schema is None:
            spec = with_chat_presentation(spec)

        built = build_agent(
            spoken_spec if voice is not None else spec,
            model_spec,
            organization_id=ctx.organization_id,
            conversation_project_id=project.id if project is not None else None,
            agent_id=agent.id,
            agent_version_id=run.agent_version_id,
            run_id=run.id,
            run_started_at=run.started_at or run.created_at,
            conversation_id=run.conversation_id,
            # The guard keeps a subject-less context stringifying to None, never "None".
            user_id=None if audience_user_id is None else str(audience_user_id),
            user_name=user_name,
            audience=audience,
            run_person=run_person,
            impersonated=impersonated,
            acts_as_agent=runs_as_agent,
            granted_scopes=DEFAULT_GRANTED_SCOPES,
            resources=resources,
            secrets=secrets,
            reviewer_models=reviewer_models,
            model_member=model_member,
            extra_toolsets=[
                *(extra_toolsets or []),
                *spec_toolsets,
                *(() if room_reader is None else (room_reader.toolset(),)),
                *(() if hand_off is None else (hand_off.toolset(),)),
            ],
            extra_capabilities=(
                *(() if on_use is None else (on_use,)),
                *(
                    ()
                    if unavailable_services is None
                    or answer_only
                    or organization_mcp_only
                    or runs_as_agent
                    else (unavailable_services,)
                ),
                *(() if computer_on_use is None else (computer_on_use,)),
                *guard_for(routine_check, agent_id=agent.id),
                *(() if routine is None else routine.tools_off(spec)),
                *(
                    (StaleProjectFiles(project_workspace),)
                    if settings.PROJECT_STALE_FILE_NOTICES and project_workspace is not None
                    else ()
                ),
            ),
            agent_period_spend=agent_period_spend,
            # The hourly breaker binds only work nobody is following (#3959).
            agent_hour_spend=(
                agent_hour_spend
                if _unattended(ctx, surface=surface, routine=routine is not None)
                else None
            ),
            org_period_spend=org_period_spend,
            org_monthly_budget_usd=organization.monthly_budget_usd,
            run_limit_usd=run_limit_usd,
            group_limits=group_limits,
            request_approval=None if organization_mcp_only else channel,
            routine_action_check=None if routine is None else routine.action_policy,
            gate_every_tool=approval_mode is ApprovalMode.ASK_ALL,
            in_room=in_room,
            may_see_hidden_calls=may_see_hidden_calls,
            # Both from one read of the conversation (see
            # `_recorded_conversation_state`): the request overhead, without which
            # a one-request turn cannot tell a window with no room for a summary
            # from one that works (#49), and how far the reminder cadence has
            # advanced, so it counts across turns rather than resetting each one.
            recorded_overhead=recorded.overhead,
            recorded_reminder_state=recorded.reminder_state,
            isolation=isolation,
            test_bindings=test_bindings,
            voice=None if voice is None else voice.options,
            offer_setup_tools=not (answer_only or organization_mcp_only),
            nobody_answers=_nobody_answers(channel, isolation),
        )

        # Both only assignable now, and both before the run starts. The guard and
        # the ledger are products of the build, while the runtime had to be inside
        # the `resources` that build read - so the ordering is the one thing that
        # cannot be arranged in a constructor. Every level of the tree shares the
        # run's single ledger, which is what makes a delegation's spend visible to
        # the parent's cap before the next request.
        run_budget.guard = built.budget
        for entry in runtimes:
            entry.ledger = built.ledger
        # What a live view of this run checks its viewers against.
        built.deps.source_room_ids = tuple(
            dict.fromkeys((*built.deps.source_room_ids, *source_rooms))
        )

        prepared = PreparedRun(
            run=run,
            agent=agent,
            spec=spec,
            built=built,
            approvals=channel,
            workspace=workspace,
            project_workspace=project_workspace,
            hand_off=hand_off,
            completion_judge=None
            if completion_judge is None
            else replace(completion_judge, member=model_member),
            earlier_attachments_checked=(
                checked_earlier
                and workspace is not None
                and not isinstance(workspace.workspace, RecordingWorkspace)
            ),
            materialised_skills=materialised,
            mcp_origins=resolved.origins,
            workspace_at_start=started_with,
            automatic_outbound=surface not in _CHANNEL_SURFACES and channel_directory is None,
            channel_context=channel_context,
            history_provenance=history_provenance,
            shared_history=audience.room_key is not None or audience.shared_transcript,
            channel_authors=dict(restored_channel_authors or {}),
            channel_file_budget=ChannelFileBudget(channel_file_attempts),
            channel_destination=None
            if channel_directory is None
            else channel_directory.destination,
            # Only personal gaps reach the chat's connect card - a prefix collision
            # is the agent author's to fix by renaming a connection, not something
            # the person talking connects an account for (#1442). Nor does one the
            # run offers to connect on use: that card appears when it is used.
            personal_service_gaps=[
                personal_service_gap(gap)
                for gap in briefed
                if isinstance(gap, UnavailablePersonalService)
            ],
            unavailable_skills=await self._unavailable_skill_notices(ctx, unavailable_skills),
            delegations=delegations,
            knowledge_searches=search_log,
            skill_uses=skill_log,
            delegate_recorders=delegate_recorders,
            stash=stash,
            ctx=ctx,
            plan_store=plan_store,
            finished_plan_withheld=finished_plan_withheld,
            admitted_as=AdmittedAs(
                model_profile_id=model_profile_id,
                approval_mode=approval_mode,
                local=local,
                project_execution_target=project_execution_target,
                acts_for_sender=acts_for_sender,
                personal_mcp_key_id=personal_mcp_key_id
                if personal_mcp is not None
                and (personal_mcp.required or personal_mcp.shares_identity)
                else None,
                provenance_user_id=provenance_user_id,
                audience_user_id=audience.user_id,
                audience_room_key=audience.room_key,
                audience_writes_memory=audience.writes_memory,
                audience_searches_conversations=audience.searches_conversations,
                audience_browses_signed_in=audience.browses_signed_in,
                subject_is_publisher_fallback=subject_is_publisher_fallback,
                runs_as_agent=runs_as_agent,
                public_origin=public_origin,
                quotes_others=quotes_others,
                impersonated=impersonated,
            ),
            isolation=isolation,
        )
        if channel_directory is not None:
            built.deps.send_channel_file = channel_file_sender(
                prepared._workspace(),
                channel_directory,
                prepared.channel_file_budget,
            )
        if project_workspace is not None and independent_agent_workspace and workspace is not None:
            project_workspace.initialize_project = partial(_initialize_project_staging, workspace)
        if workspace is not None and isinstance(workspace.workspace, RecordingWorkspace):
            _start_turn_on_first_use(
                workspace.workspace,
                prepared,
                resources["skills"],
                resources[SKILL_BODIES_RESOURCE],
                earlier=earlier,
                can_parse=can_parse_documents,
                checked_earlier=checked_earlier,
                include_skills=not independent_agent_workspace,
            )
        return prepared

    async def _delegation_runtime(
        self,
        ctx: Principal,
        *,
        models_ctx: Principal,
        allow_mcp_apps: bool,
        personal_models_blocked: bool,
        spec: AgentSpec,
        agent: Agent,
        run: AgentRun,
        surface: RunSurface,
        user_name: str | None,
        audience_user_id: UUID | None,
        runs_as_agent: bool,
        personal_mcp_user_id: UUID | None,
        sender_present: bool,
        resources: dict[str, Any],
        approvals: ApprovalChannel,
        budget: _RunBudget,
        render_variables: Callable[[AgentSpec], AgentSpec],
        runtimes: list[SubagentRuntime],
        delegations: list[RecordedDelegation],
        delegate_recorders: list[tuple[UUID, RunRecorder]],
        stash: DelegationStash,
        test_connections: _TestConnections,
        isolation: RunIsolation | None,
        request_computer_access: ComputerAccessCallback | None = None,
        answering_call: VoiceOptions | None = None,
        routine_check: RoutineCheck | None = None,
        routine_action_check: RoutineToolCheck | None = None,
        routine_sources: dict[UUID, McpSourceIdentity] | None = None,
        personal_mcp: _PersonalMcpDelegation | None = None,
        identity_subject: McpIdentitySubject | None = None,
        model_member: MemberSource | None = None,
        with_the_person: bool,
        read_alone: bool,
        quotes_others: bool,
    ) -> SubagentRuntime | None:
        """The delegation tree this run may reach, or `None` if it delegates to none.

        Resolved here, in full, before the run starts: a delegate is a row, its
        pinned version is a row, and so are its collections, skills and secrets.
        The capability that will use this holds no session, and the one this
        service holds is shared by everything in the run and is not
        concurrency-safe - so a tree walked at run time would be a query per
        delegation from inside a tool call.

        Args:
            models_ctx: Who every model in the tree is resolved for: see
                `_Delegation.models_ctx`.
            resources: The run's own resource dict, from which a shared
                capability's instance state travels to the delegates. Read, never
                handed on: see :meth:`_delegate_resources`.
            budget: The holder the delegates' build closures read the run's guard
                out of, filled by `_assemble` once the build has produced one.
            runtimes: Collects every level's runtime, so `_assemble` can give them
                all the run's ledger in one pass.
            delegations: Where the recorder leaves what it recorded, for `finish`
                to write. Nothing is written while the run is going: see
                :meth:`_delegation_recorder`.
            stash: The run's parked delegations, in both directions - where a
                delegate that stops for a person leaves its place, and where a
                continuation finds one. Given to every level of the tree, because
                the run being continued is the one somebody started however deep
                the delegation that parked it was.
            test_connections: The run's environment overrides, applied at every
                level: a delegate binding the production CRM reaches the sandbox
                in staging, exactly as the agent that delegated to it does.
            isolation: The run's isolation, shared by the whole tree, so a
                delegate's write is held - and recorded in the run's one list -
                exactly as its parent's is.
            answering_call: The call the tree works for, when it is a call's
                text twin that delegates (#54): see `_Delegation.answering_call`.
            model_member: Whom the run's model requests are for, shared by every
                delegate: see `_Delegation.model_member`.
            with_the_person: The run's own audience terms for its MCP servers,
                held by every delegate: see `_Delegation.with_the_person`.
            read_alone: As `with_the_person`.
            quotes_others: As `with_the_person`.

        Raises:
            BadRequestError: If a pin names a version that is gone, if a delegate
                is already running higher up the tree, or if two delegates answer
                to one name. All three refuse the run rather than narrowing it: a
                missing collection makes an answer worse, but a delegation nobody
                can explain makes the run untrustworthy.
        """
        config = _delegation_config(spec)
        if config is None:
            return None

        attribution: dict[UUID, ModelRequestSpec] = {}
        delegation = _Delegation(
            ctx=ctx,
            models_ctx=models_ctx,
            personal_models_blocked=personal_models_blocked,
            personal_model_root=spec,
            run=run,
            allow_mcp_apps=allow_mcp_apps,
            surface=surface,
            agent_id=agent.id,
            # The run's own person, as its deps name them - not `ctx.user_id`, which on a
            # resume is the decider's. Never `str(None)`: that would hand every
            # delegate's tools the literal "None" as the caller's id, for the reason
            # `_assemble` says at greater length.
            user_id=None if audience_user_id is None else str(audience_user_id),
            user_name=user_name,
            runs_as_agent=runs_as_agent,
            personal_mcp_user_id=personal_mcp_user_id,
            personal_mcp=personal_mcp,
            identity_subject=identity_subject,
            model_member=model_member,
            sender_present=sender_present,
            approvals=approvals,
            budget=budget,
            render_variables=render_variables,
            record=self._delegation_recorder(run=run, attribution=attribution, queued=delegations),
            queued=delegations,
            recorders=delegate_recorders,
            attribution=attribution,
            runtimes=runtimes,
            stash=stash,
            test_connections=test_connections,
            isolation=isolation,
            output_screen=_output_screen(spec),
            request_computer_access=request_computer_access,
            computer_resources=_computer_resources(resources),
            answering_call=answering_call,
            routine_check=routine_check,
            routine_action_check=routine_action_check,
            routine_sources=routine_sources,
            with_the_person=with_the_person,
            read_alone=read_alone,
            quotes_others=quotes_others,
        )
        # `max_depth` counts levels of delegation *including this agent's own*, so
        # the budget left below this level is one less. The subtraction is the whole
        # of the setting's meaning and reads like an off-by-one, so: at `max_depth=1`
        # nothing is left, and every delegate is built without the capability - this
        # agent delegates and its delegates do not, which is what the field says and
        # what an author reads in the Builder. Without it, the documented behaviour
        # of `1` was what `0` did, and the default shipped one nested level of
        # delegation nobody asked for - which is the unbounded-cost path the whole
        # ceiling exists to close.
        depth_remaining = config.max_depth - 1
        subagents = await self._resolve_delegates(
            delegation,
            spec=spec,
            config=config,
            resources=resources,
            depth_remaining=depth_remaining,
            depth=0,
            ancestors=frozenset({agent.id}),
        )
        return _register_runtime(
            delegation,
            subagents,
            depth_remaining=depth_remaining,
            depth=0,
            dynamic=await self._dynamic_specialists(
                delegation,
                config,
                trace_content=spec.trace_content,
                named=models_a_run_reaches(spec),
                personal_spec=spec if spec.model_credential_mode == "personal" else None,
            ),
        )

    async def _dynamic_specialists(
        self,
        delegation: _Delegation,
        config: SubagentsConfig,
        *,
        trace_content: TraceContent,
        named: frozenset[UUID],
        personal_spec: AgentSpec | None = None,
    ) -> DynamicSpecialists | None:
        """Whether one agent in the tree may invent specialists, and how it builds one.

        `None` for every agent whose author left `allow_dynamic` off, which is the
        default and is most of them - and then the delegation capability offers
        neither dynamic entry point at all, rather than two tools that can only
        refuse.

        This is where the setting is read, and the only place: the capability reads
        the *result* off `SubagentRuntime.dynamic`. Two readers would be two
        answers to "may this agent invent a specialist", and the one that mattered
        would be whichever ran later.

        `named` is the profiles this agent's own author chose (`_model_catalog`).
        Also `None` when no model is left to invent one on - an override onto a
        model elsewhere, with the one the spec names refused to this caller -
        because the delegation library reads an empty list of allowed models as
        "any model at all".
        """
        if not config.allow_dynamic:
            return None
        if personal_spec is not None:
            # Dynamic specialists may vary instructions, never the personal
            # agent's approved model or destination.
            model = await self._delegated_model(delegation, personal_spec)
            profiles = {model.label: model}
        else:
            profiles = await self._model_catalog(delegation, named)
        if not profiles:
            return None
        return DynamicSpecialists(
            build=_dynamic_builder(
                delegation,
                profiles=profiles,
                trace_content=trace_content,
                personal=personal_spec is not None,
            ),
            allowed_models=tuple(profiles),
        )

    async def _model_catalog(
        self, delegation: _Delegation, named: frozenset[UUID]
    ) -> Mapping[str, ModelRequestSpec]:
        """Every model a dynamic specialist may run on, resolved and keyed by label.

        Resolved rather than listed, because a specialist has to be *built* from
        inside a tool call, on a session the whole run shares - so the credential
        has to be out of the vault before the run starts, exactly as a pinned
        delegate's is. That is a query and an unseal per profile, which is why it
        happens only for an agent whose author asked for dynamic specialists, and
        the listing only once per run.

        The label is the handle, because it is what the Builder shows an author,
        what an organization's models are unique by, and therefore the only name a
        model can be given that a profile can be found from. A provider-qualified
        model id would be a second namespace, and one the model would be guessing
        at.

        Two consequences worth naming rather than leaving to be discovered. Every
        credential in the catalog is unsealed before the run starts, whether or not
        a specialist is ever invented - the price of the model being able to choose
        at all, and the reason this is not resolved for every agent. And it widens
        what a reviewed agent may run a specialist on to the organization's models,
        not only the one its author chose for itself; the run's own caps still
        bind, so what varies is the price of a request rather than the ceiling on
        the run. A model profile has no per-row grants to resolve - it is
        organization-scoped configuration, and `list_profiles` is scoped to the
        organization the run is in.

        Except a ChatGPT sign-in, which is one person's subscription. A run spends
        one for anybody who may see it in the vault - its owner, whoever it is
        shared with, the organization's owners and admins - so offered here, a
        specialist the model invents would spend that person's plan on an agent
        nobody chose it for. A profile on a sign-in, or one whose fallbacks reach
        one (`reaches_a_sign_in`, since `resolve` follows them), is offered only
        when it is in `named`: the profiles the delegating agent's own published
        spec names (`models_a_run_reaches`), without what its parent shares with
        it. Its author chose those, and publish held them to being allowed to
        (#2546).

        A profile that does not resolve is left out with a warning rather than
        failing the run - its key deleted (`BadRequestError`), the row itself gone
        between this listing and this resolution (`NotFoundError`), or a sign-in
        the person running the agent may not spend (`AuthorizationError`: an API
        key's holder, a widget visitor, a member it is not shared with). The
        alternative is one model in a catalog of ten stopping an agent that names
        none of it, which is the same reasoning `resolve` already applies to a
        fallback chain. The result can be empty - see `_dynamic_specialists`.

        Every profile is resolved for `_Delegation.models_ctx`, the run's own
        person, so a resume does not resolve it for the approver.
        """
        catalog = delegation.catalog
        if catalog.rows is None:
            catalog.rows = await self.models.list_profiles(delegation.ctx)
        by_id = {profile.id: profile for profile in catalog.rows}
        offered: dict[str, ModelRequestSpec] = {}
        for profile in catalog.rows:
            # A specialist on a speech or embedding model would fail on its
            # first turn (#2487).
            if not model_outputs(profile.provider, profile.model, base_url=profile.base_url).chat:
                continue
            if profile.id not in named and reaches_a_sign_in(profile, by_id):
                continue
            if profile.id not in catalog.resolved:
                catalog.resolved[profile.id] = await self._catalog_entry(
                    delegation.models_ctx, profile
                )
            if (resolved := catalog.resolved[profile.id]) is not None:
                offered[profile.label] = resolved
        return offered

    async def _catalog_entry(
        self, ctx: Principal, profile: ModelProfile
    ) -> ModelRequestSpec | None:
        """One profile of `_model_catalog`, resolved - or `None`, logged, if it does not."""
        try:
            return await self.models.resolve(ctx, profile_id=profile.id)
        except BadRequestError, NotFoundError, AuthorizationError:
            logger.warning(
                "model_profile_not_usable_for_dynamic_specialists",
                extra={"profile_id": str(profile.id), "label": profile.label},
            )
            return None

    async def _resolve_delegates(
        self,
        delegation: _Delegation,
        *,
        spec: AgentSpec,
        config: SubagentsConfig,
        resources: dict[str, Any],
        depth_remaining: int,
        depth: int,
        ancestors: frozenset[UUID],
    ) -> list[ResolvedSubagent]:
        """Every delegate one agent in the tree may address, resolved.

        `spec` and `config` belong to the agent that is *delegating* - the run's
        own at the top, a published delegate's one level down - which is what
        makes this one walk rather than two that drift apart. `ancestors` carries
        the agent ids already running above this point, `depth_remaining` how
        much further the tree may go, and `depth` how far in it already is - which
        is what a surface needs to nest a delegation panel under the right parent.

        Inline specialists come first only so the order is stable; the model
        addresses a delegate by name, and the name is refused if two share it.

        Delegation is never shared, whatever the share list says. Publish
        validation refuses the id (`_share_problems`), and this drops it again
        because a spec published before that rule existed is still stored and
        still runs: sharing it would copy this agent's binding onto a delegate
        that binds none, and `_delegation_config` would then read the *parent's*
        specialists, fan-out and `allow_dynamic` as if the delegate's author had
        chosen them.
        """
        share = set(config.share_with_delegates) - {DELEGATION_CAPABILITY_ID}
        shared = [
            binding for binding in spec.capabilities if binding.enabled and binding.id in share
        ]
        resolved: list[ResolvedSubagent] = []
        for specialist in config.inline:
            resolved.append(
                await self._resolve_specialist(
                    delegation,
                    specialist=specialist,
                    parent=spec,
                    shared=shared,
                    resources=resources,
                )
            )
        for ref in spec.subagents:
            resolved.append(
                await self._resolve_delegate(
                    delegation,
                    ref=ref,
                    shared=shared,
                    resources=resources,
                    depth_remaining=depth_remaining,
                    depth=depth,
                    ancestors=ancestors,
                )
            )
        # Catalog discovery is interactive. Routines may delegate only within
        # their reviewed snapshot, which covers explicit and inline delegates.
        if (
            config.allow_any_agent
            and delegation.ctx.runs_for_member
            and delegation.routine_check is None
        ):
            catalog_key = "/".join(str(identifier) for identifier in sorted(ancestors))
            if catalog_key not in delegation.stash.discovered:
                delegation.stash.discovered[catalog_key] = await self.registry.accessible_delegates(
                    delegation.ctx,
                    exclude=ancestors | frozenset(ref.agent_id for ref in spec.subagents),
                )
            refs = delegation.stash.discovered[catalog_key]
            reserved = {delegate.name for delegate in resolved}
            for ref in refs:
                # A discovered delegate is this person's authority, never a publisher's loan.
                await self.registry.get(delegation.ctx, ref.agent_id, perm=Perm.AGENTS_RUN)
                personal_mcp = delegation.personal_mcp
                prior_required = personal_mcp.required if personal_mcp is not None else False
                prior_discovered = (
                    personal_mcp.discovered_agents.copy() if personal_mcp is not None else set()
                )
                if personal_mcp is not None:
                    personal_mcp.discovered_agents.add(ref.agent_id)
                try:
                    delegate = await self._resolve_delegate(
                        delegation,
                        ref=ref,
                        shared=shared,
                        resources=resources,
                        depth_remaining=depth_remaining,
                        depth=depth,
                        ancestors=ancestors,
                    )
                except BadRequestError as exc:
                    if exc.code != "PERSONAL_MODEL_CONSENT":
                        raise
                    if personal_mcp is not None:
                        personal_mcp.required = prior_required
                        personal_mcp.discovered_agents = prior_discovered
                    continue
                handle = f"agent-{delegate.name}"
                # An explicit specialist owns its handle; retain access using the stable UUID.
                if handle in reserved:
                    handle = f"agent-{ref.agent_id}"
                resolved.append(
                    replace(
                        delegate,
                        name=handle,
                        authorize=_catalog_delegate_access(delegation.ctx, ref.agent_id),
                    )
                )
                reserved.add(handle)
        if spec.external_agents:
            resolved.extend(await self._resolve_external(delegation, spec.external_agents))
        _refuse_duplicate_names(resolved)
        return resolved

    async def _resolve_external(
        self, delegation: _Delegation, refs: Sequence[ExternalAgentRef]
    ) -> list[ResolvedSubagent]:
        """Remote A2A agents, each a delegate that sends its task over the wire (#2092).

        A registration that was removed since publish fails the run, naming it, as
        a pin to a vanished version does: delegating to "whatever is there now"
        is not what was published. Its credential is unsealed now, like every
        secret a run holds, and goes nowhere but its own endpoint.

        An isolated run unseals nothing and builds each one held: the task would
        leave the deployment, and the remote side is held to no isolation.
        """
        ctx = delegation.ctx
        rows = await external_agent_repo.get_many(
            self.db, [ref.external_agent_id for ref in refs], organization_id=ctx.organization_id
        )
        missing = [str(ref.external_agent_id) for ref in refs if ref.external_agent_id not in rows]
        if missing:
            raise BadRequestError(
                message="A remote agent this agent delegates to is no longer registered",
                details={"external_agent_ids": missing},
            )
        held = delegation.isolation is not None
        resolved: list[ResolvedSubagent] = []
        for ref in refs:
            row = rows[ref.external_agent_id]
            secret = (
                await self.secrets.open_for_address(ctx, row.secret_id, row.endpoint_url)
                if row.secret_id is not None and not held
                else None
            )
            bearer = secret.api_key.get_secret_value() if isinstance(secret, ApiKeySecret) else None
            resolved.append(
                ResolvedSubagent(
                    name=row.slug,
                    description=row.description or row.name,
                    build=held_a2a_delegate(handle=row.slug)
                    if held
                    else a2a_delegate(
                        handle=row.slug,
                        endpoint=row.endpoint_url,
                        card_url=row.card_url,
                        bearer=bearer,
                    ),
                    preferred_mode=ref.preferred_mode,
                    remote=True,
                )
            )
        return resolved

    async def _delegated_model(self, delegation: _Delegation, spec: AgentSpec) -> ModelRequestSpec:
        """Resolve each delegate's destination for the run's original credential owner.

        Rebuilt on resume, so a deleted connection cannot survive an approval
        park. Organization mode remains an explicit choice on each published
        delegate; inline specialists inherit their parent's credential mode.
        """
        if problem := personal_delegate_problem(delegation.personal_model_root, spec):
            raise BadRequestError(message=problem, code="PERSONAL_MODEL_CONSENT")
        require_personal_model_run(
            spec,
            delegation.models_ctx,
            delegation.surface,
            public_origin=delegation.personal_models_blocked,
        )
        if spec.model_credential_mode == "personal":
            profile = await self.models.profile_for_organization(
                delegation.models_ctx.organization_id, profile_id=spec.model_profile_id
            )
            try:
                return await PersonalModelKeyService(self.db).resolve(
                    delegation.models_ctx, profile
                )
            except AuthorizationError as exc:
                if exc.code != "PERSONAL_MODEL_KEY_REQUIRED":
                    raise
                raise AuthorizationError(
                    message=(
                        f"Connect your own model API key for '{spec.name}' "
                        f"(model connection '{profile.label}') in that agent's chat settings. "
                        "Ask its owner for access if the agent is not visible to you."
                    ),
                    code=exc.code,
                    details=exc.details,
                ) from exc
        return await self.models.resolve(delegation.models_ctx, profile_id=spec.model_profile_id)

    async def _resolve_specialist(
        self,
        delegation: _Delegation,
        *,
        specialist: SpecialistSpec,
        parent: AgentSpec,
        shared: list[CapabilityBindingSpec],
        resources: dict[str, Any],
    ) -> ResolvedSubagent:
        """One inline specialist, built by the factory every agent goes through.

        `to_agent_spec` is what keeps "one spec type, one builder" true rather
        than aspirational: a specialist is a typed subset of `AgentSpec`, so the
        way to build one is to say which agent it is. It runs on the delegating
        agent's model profile when it names none, which is both the least
        surprising answer and the only one that works when the parent's profile is
        the only one the author chose.

        It resolves its **own** collections, skills and secrets. Delegation is
        stripped: a specialist does not delegate further - nesting is bounded for
        published delegates, which are reviewable - and a spec that bound the
        capability anyway would offer a tool with nothing behind it.

        `agent_id` and `agent_version_id` are left unset, which is what tells the
        recorder there is no agent to attribute a run row to. Its cost is the
        parent's, and the tool call in the transcript is the record.

        The parent's trace-content mode comes with it. A specialist has no Logfire
        project of its own and gains none here, but `content="none"` is a promise
        about the run rather than about one agent in it, and a specialist whose
        spec carried no observability block at all was instrumented by the
        deployment's global default with content on (#1699).

        The parent's tool-call judge comes with it too. A specialist is part of the
        parent's own spec, so the calls it makes - with its own tools or with the
        ones the parent shares - are judged as the parent's would be.
        """
        ctx = delegation.ctx
        spec = _without_delegation(
            _with_shared(
                specialist.to_agent_spec(
                    fallback_model_profile_id=parent.model_profile_id,
                    trace_content=parent.trace_content,
                ),
                shared,
            )
        )
        spec = spec.model_copy(
            update={
                "model_credential_mode": parent.model_credential_mode,
                "tool_call_judge": parent.tool_call_judge,
            }
        )
        spec = await TextToSpeechSettingsService(self.db).for_run(
            ctx.organization_id, spec, delegation.run
        )
        own_resources = await self._delegate_resources(
            ctx,
            spec,
            agent_id=None,
            shared=shared,
            parent_resources=resources,
            behavior_namespace=f"{resources.get('routine_behavior_namespace', 'root')}:inline:{specialist.name}",
            person_id=delegation.personal_mcp_user_id if delegation.personal_mcp is None else None,
            authorities=delegation.stash.mirage_authorities,
            restoring=delegation.stash.restoring_mirage,
        )
        return ResolvedSubagent(
            name=specialist.name,
            trace_content=spec.trace_content != "none",
            description=specialist.description,
            build=_delegate_builder(
                delegation,
                spec=spec,
                model=await self._delegated_model(delegation, spec),
                agent_id=delegation.agent_id,
                provider_session_scope=("inline", str(delegation.agent_id), specialist.name),
                resources=own_resources,
                secrets=await self.secrets.resolve_for_bindings(
                    ctx, _secret_ids(spec), addresses=_secret_addresses(spec)
                ),
                # A specialist has no MCP connections. They are
                # organization-scoped configuration, and reaching one through a
                # specialist nobody published is the wrong door - bind it on the
                # parent and share it.
                extra_toolsets=[],
                reviewer_models=await self._reviewer_models(delegation.models_ctx, spec),
            ),
            max_steps=specialist.max_steps,
            preferred_mode=specialist.preferred_mode,
            workspace=_delegate_workspace(spec, shared, delegation),
            collection_names=tuple(own_resources["kb_collection_names"]),
            collection_scopes=tuple(own_resources["kb_vector_scopes"].items()),
        )

    async def _resolve_delegate(
        self,
        delegation: _Delegation,
        *,
        ref: SubagentRef,
        shared: list[CapabilityBindingSpec],
        resources: dict[str, Any],
        depth_remaining: int,
        depth: int,
        ancestors: frozenset[UUID],
    ) -> ResolvedSubagent:
        """One published delegate, on the version it is pinned to.

        The pin is loaded directly rather than through `get_runnable_spec`, and
        that is what pinning means: `get_runnable_spec` resolves an
        *environment*, so a delegate would otherwise follow the parent's, and the
        same published parent would run a different delegate in `dev` than in
        production with nothing recording that anything differed.

        Its name is the delegate's `slug`, which is the agent's one public
        handle: it is what a channel mention resolves, what the Builder shows the
        author beside the pin, and it is unique per organization by database
        constraint (`uq_agent_org_slug`). Slugifying the pinned spec's *name*
        instead would be a second handle for one concept - stable, but neither
        unique (two names can slugify alike, which the constraint would never
        have allowed) nor the name the author was shown, so instructions saying
        "delegate to research-bot" would address something the model was never
        offered. The row owns the slug: `save_draft` updates `name` and never
        `slug`, so it does not move when the agent is renamed either.

        `AGENTS_RUN` on the delegate was checked when the parent was published; a
        delegation is not a privilege boundary, and re-checking it per caller
        would make the same published agent work for one person and not another -
        so the row is read tenant-scoped rather than through the registry.

        Its **status** is another matter, and is checked. Archiving is this
        product's one take-out-of-service action: `get_runnable_spec` refuses a
        direct run of an archived agent and `_resolve_pins` refuses a pin to one
        at publish. An agent archived *after* a parent pinned it would otherwise
        keep answering as that parent's delegate indefinitely - the caller hardest
        to notice, and the one whose author has already been told the agent is
        retired. This is a lifecycle check on the delegate, not the per-caller
        permission re-check the paragraph above declines to do: it answers the
        same way for everyone who runs the parent.

        Raises:
            BadRequestError: If the delegate or its pinned version is gone or
                belongs to another organization, if the delegate has been
                archived, if the pin names a version of a different agent, or if
                this delegate is already running higher up the tree.
        """
        ctx = delegation.ctx
        if ref.agent_id in ancestors:
            # Pinning makes a cycle hard to reach by accident - a pin cannot name
            # a version published after it - but not impossible, and a cycle at
            # run time is a run that ends when the step limit does, having spent
            # everything up to it.
            raise BadRequestError(
                message="An agent cannot delegate to one already running in this run",
                details={"agent_id": str(ref.agent_id), "run_id": str(delegation.run.id)},
            )
        delegate = await agent_repo.get(self.db, ref.agent_id, organization_id=ctx.organization_id)
        if delegate is None:
            # Deleted since the parent was published, or never in this
            # organization. Refused rather than run from the pinned spec alone:
            # the row is where the handle the parent addresses it by lives, and a
            # delegate nobody can name is a delegate nobody can call.
            raise BadRequestError(
                message="A delegate this agent is pinned to no longer exists",
                details={"agent_id": str(ref.agent_id)},
            )
        if delegate.status == AgentStatus.ARCHIVED.value:
            # Named, unlike the two refusals around it: the pin was valid when it
            # was published and somebody has since retired the delegate, so the
            # fix is to unarchive it or republish the parent without it.
            raise BadRequestError(
                message=f"A delegate this agent is pinned to, '{delegate.name}', is archived",
                details={"agent_id": str(ref.agent_id), "slug": delegate.slug},
            )
        refuse_system_agent(delegate, action="a delegate")
        version = await agent_repo.get_version(
            self.db, ref.agent_version_id, organization_id=ctx.organization_id
        )
        if version is None or version.agent_id != ref.agent_id:
            # Never a fall back to the delegate's current version. The reason to
            # pin is that nothing changes without somebody deciding, and a silent
            # upgrade is worse than a refusal because nobody finds out.
            raise BadRequestError(
                message="The pinned version of one of this agent's delegates no longer exists",
                details={
                    "agent_id": str(ref.agent_id),
                    "agent_version_id": str(ref.agent_version_id),
                },
            )

        published = AgentSpec.model_validate(version.spec)
        pinned = _with_shared(published, shared)
        pinned = await self.registry.with_assistant_guidance(delegate, pinned)
        # A published delegate brings its own exporter and content setting.
        if delegation.run.was_in_room is True or delegation.run.source_room_ids:
            pinned = without_trace_content(pinned)
        model = await self._delegated_model(delegation, pinned)
        delegate_resources = await self._delegate_resources(
            ctx,
            pinned,
            agent_id=ref.agent_id,
            shared=shared,
            parent_resources=resources,
            behavior_namespace=f"delegate:{ref.agent_version_id}",
            person_id=delegation.personal_mcp_user_id if delegation.personal_mcp is None else None,
            authorities=delegation.stash.mirage_authorities,
            restoring=delegation.stash.restoring_mirage,
        )
        runnable = pinned
        nested_config = _delegation_config(pinned)
        if nested_config is not None:
            if depth_remaining > 0:
                # The more restrictive of the two ceilings, and the reason there are
                # two: what the tree has left below this level, and what *this
                # delegate's* author allowed. `depth_remaining - 1` alone took only
                # the root's, so a caller with `max_depth=3` handed a delegate whose
                # own spec says 1 enough budget for its delegates to delegate again
                # - the delegate's reviewed ceiling exceeded by a caller it has
                # never seen, and a ceiling a caller can widen is not a ceiling.
                # `max_depth - 1` because that field counts the configured agent's
                # own level, exactly as it does at the top of the tree in
                # `_subagent_runtime`; both are at least 0, since the field is
                # validated `ge=1`.
                nested_remaining = min(depth_remaining - 1, nested_config.max_depth - 1)
                delegate_resources[SUBAGENT_RUNTIME_RESOURCE] = _register_runtime(
                    delegation,
                    await self._resolve_delegates(
                        delegation,
                        spec=pinned,
                        config=nested_config,
                        resources=delegate_resources,
                        depth_remaining=nested_remaining,
                        depth=depth + 1,
                        ancestors=ancestors | {ref.agent_id},
                    ),
                    depth_remaining=nested_remaining,
                    depth=depth + 1,
                    # This delegate's own setting, not its caller's. A published
                    # delegate is reviewed on its own spec, so whether it may
                    # invent specialists is a question its author answered - and
                    # `nested_config` is that answer only because delegation is
                    # the one capability `_resolve_delegates` will not share.
                    # Shared, the parent's binding would land on a delegate that
                    # binds none and be read here as the delegate's own.
                    # And its own trace-content mode, for the same reason: a
                    # published delegate carries an observability block of its
                    # own, so what a specialist it invents may record is its
                    # author's answer rather than its caller's. And the sign-ins
                    # its own author named, not those a binding its caller shares
                    # runs on: nobody publishing this delegate chose them (#2546).
                    dynamic=await self._dynamic_specialists(
                        delegation,
                        nested_config,
                        trace_content=pinned.trace_content,
                        named=models_a_run_reaches(published),
                        personal_spec=pinned
                        if pinned.model_credential_mode == "personal"
                        else None,
                    ),
                )
            else:
                # The bound. Built without the capability rather than with one
                # that refuses: see `_without_delegation`. Which also closes the
                # dynamic entry points - a delegate at the bound may not invent a
                # specialist either, because a specialist is a level like any
                # other.
                runnable = _without_delegation(pinned)

        runnable = await TextToSpeechSettingsService(self.db).for_run(
            ctx.organization_id, runnable, delegation.run
        )
        # Recorded now so the child's run row can name the model that answered.
        delegation.attribution[ref.agent_version_id] = model
        runnable, test_bindings = _with_test_secrets(runnable, delegation.test_connections.secrets)
        if delegation.personal_mcp is not None:
            await delegation.personal_mcp.require_for(runnable.mcp_servers)
        resolved = await build_toolsets_for_agent(
            self.db,
            organization_id=ctx.organization_id,
            refs=runnable.mcp_servers,
            identity_subject=delegation.identity_subject,
            identity_agent_name=runnable.name,
            agent_id=ref.agent_id,
            allow_mcp_apps=delegation.allow_mcp_apps,
            sender_user_id=delegation.personal_mcp_user_id,
            recheck_sources=delegation.personal_mcp is not None,
            test_connections=delegation.test_connections.mcp,
            personal_sources=delegation.routine_sources,
            organization_sources=delegation.routine_sources,
            taken_names=taken_tool_names(runnable),
            with_the_person=delegation.with_the_person,
            read_alone=delegation.read_alone,
            quotes_others=delegation.quotes_others,
            in_room=delegation.run.was_in_room is True,
            # The run's own person, as for the parent: on a resume `ctx` is the
            # approver's, and a delegate must not carry their authority either.
            platform_credential=await self._platform_credential(
                runnable, ctx, delegation.run, runs_as_agent=delegation.runs_as_agent
            ),
        )
        toolsets: list[AbstractToolset[Any]] = resolved.toolsets
        if delegation.personal_mcp is not None:
            delegation.personal_mcp.shares_identity |= resolved.shares_identity
            toolsets = [
                AuthorityChecked(wrapped=tools, check=delegation.personal_mcp.check)
                for tools in toolsets
            ]
        # Briefed like the parent: a delegate may bind a service the parent does
        # not, and one that lost it silently would report failure where the
        # parent could have relayed "connect your Notion" instead.
        runnable = _with_personal_service_gaps(
            runnable,
            resolved.unavailable,
            delegation.surface,
            sender_present=delegation.sender_present,
            stranger=delegation.runs_as_agent,
        )
        delegate_resources[TURN_NOTICES_RESOURCE] = _turn_notices(
            resolved.unavailable, delegation.surface
        )
        runnable, account_notes = _with_account_notes(runnable, resolved.accounts)
        if account_notes:
            delegate_resources[STANDING_TEXTS_RESOURCE] = account_notes
        secrets = await self.secrets.resolve_for_bindings(
            ctx, _secret_ids(runnable), addresses=_secret_addresses(runnable)
        )
        return ResolvedSubagent(
            name=delegate.slug,
            trace_content=runnable.trace_content != "none",
            # What the parent's model reads before deciding to delegate. The name
            # is the fallback because a delegate with no description still has to
            # be describable - "helper" gets ignored, but an empty string is not
            # a choice the model can act on at all.
            description=pinned.description or pinned.name,
            build=_delegate_builder(
                delegation,
                spec=runnable,
                model=model,
                agent_id=ref.agent_id,
                version_id=ref.agent_version_id,
                resources=delegate_resources,
                secrets=secrets,
                extra_toolsets=toolsets,
                test_bindings=test_bindings,
                reviewer_models=await self._reviewer_models(delegation.models_ctx, runnable),
            ),
            max_steps=runnable.max_steps,
            preferred_mode=ref.preferred_mode,
            workspace=_delegate_workspace(runnable, shared, delegation),
            agent_id=ref.agent_id,
            agent_version_id=ref.agent_version_id,
            # Beside the agent as well as inside its deps, because the library
            # replaces those deps with a clone of the parent's - see
            # `ResolvedSubagent.collection_names`.
            collection_names=tuple(delegate_resources["kb_collection_names"]),
            collection_scopes=tuple(delegate_resources["kb_vector_scopes"].items()),
        )

    async def _delegate_resources(
        self,
        ctx: Principal,
        spec: AgentSpec,
        *,
        agent_id: UUID | None,
        shared: list[CapabilityBindingSpec],
        parent_resources: dict[str, Any],
        person_id: UUID | None,
        authorities: dict[str, str] | None = None,
        restoring: bool = False,
        behavior_namespace: str | None = None,
    ) -> dict[str, Any]:
        """A resource dict of the delegate's own, resolved from the delegate's spec.

        A fresh dict every time, and never the caller's. `build_agent` reads
        `kb_collection_names` straight out of whatever it is given, and that dict
        is mutable and shared for the length of the run - so handing a delegate
        the parent's would silently grant it every collection the parent has, and
        a specialist is a tempting place to reach a collection nobody granted
        precisely because it does not look like an agent.

        What does travel is the state a shared capability's instance depends on.
        For `sandbox` that is the workspace and the spill log, for the one
        capability built before the run starts - the spill store of
        `tool_output_limits` - so a delegate's spills land in the files it shares.
        The delegation runs in the parent's workspace itself because
        `ResolvedSubagent.workspace` says `parent` (`_delegate_workspace`).

        Two consequences worth stating, because both are silent. A delegate that
        binds `sandbox` itself *and* is shared the parent's gets its own tool
        configuration over the parent's session - sharing a workspace means
        sharing the files, and a delegate reading a different filesystem is the
        thing sharing exists to prevent. And a delegate that binds `sandbox`
        without being shared one gets a fresh in-memory workspace, because no
        workspace is opened per delegate: only the run has one. Sharing is how a
        delegate reaches a durable workspace at all.
        """
        bound = await self._bound_collections(spec, ctx)
        # An inline specialist is part of the agent being run, so a candidate skill
        # body measured on that agent is what its specialists read too - where they
        # follow the line it was written for. A published delegate is another agent,
        # served its own stored skills.
        parent_bodies = parent_resources.get(RUN_SKILL_BODIES_RESOURCE)
        run_bodies: dict[UUID, SkillBody] = (
            dict(parent_bodies) if agent_id is None and isinstance(parent_bodies, dict) else {}
        )
        projected = _on_line(spec.skill_bindings, run_bodies)
        skills = await self.skills.resolve_for_agent(
            ctx, spec.served_skill_ids, bindings=spec.skill_bindings, projected=projected or None
        )
        context_files = await self.context.resolve_for_agent(
            ctx, spec.served_context_ids, config=context_config(spec.capabilities)
        )
        routine = parent_resources.get("routine_authority")
        if isinstance(routine, RoutineAuthority):
            if behavior_namespace is None:
                raise RoutineSourcesRequired()
            routine.require_materialized(skills, context_files, namespace=behavior_namespace)
        resources: dict[str, Any] = {
            **bound,
            "skills": skills,
            CONTEXT_FILES_RESOURCE: context_files,
            SKILL_BODIES_RESOURCE: projected,
            RUN_SKILL_BODIES_RESOURCE: run_bodies,
            # A delegate works for the same person, so its browser keeps their clock.
            RUN_TIME_ZONE_RESOURCE: parent_resources.get(RUN_TIME_ZONE_RESOURCE),
        }
        from app.services.conversation_environment_delegates import (
            NESTED_DESKTOP_AUTHORITY,
            NestedDesktopAuthority,
        )

        nested_authority = parent_resources.get(NESTED_DESKTOP_AUTHORITY)
        if isinstance(nested_authority, NestedDesktopAuthority):
            resources[NESTED_DESKTOP_AUTHORITY] = nested_authority.delegated(
                shares_workspace=any(binding.id == SANDBOX_CAPABILITY_ID for binding in shared),
            )
        if isinstance(routine, RoutineAuthority):
            resources["routine_authority"] = routine
            resources["routine_behavior_namespace"] = behavior_namespace
        gathered = parent_resources.get(SPECIALIST_SKILLS_RESOURCE)
        if agent_id is None and isinstance(gathered, list):
            gathered.extend(skills)
        parent_skills = parent_resources.get(SKILL_USE_LOG_RESOURCE)
        if isinstance(parent_skills, SkillUseLog):
            # Recorded on the run that delegated, under the delegate's own agent:
            # the answer somebody rates is that run's, and the skill is the delegate's.
            resources[SKILL_USE_LOG_RESOURCE] = parent_skills.for_agent(
                agent_id, served_skills(skills, projected), tool_identities(spec.capabilities)
            )
        parent_log = parent_resources.get(KNOWLEDGE_SEARCH_LOG_RESOURCE)
        if isinstance(parent_log, KnowledgeSearchLog):
            # An inline specialist has no agent of its own (`agent_id` is None);
            # its searches are the delegating agent's.
            resources[KNOWLEDGE_SEARCH_LOG_RESOURCE] = parent_log.for_agent(
                agent_id, _searched_bases(bound)
            )
        if any(binding.id == SANDBOX_CAPABILITY_ID for binding in shared):
            resources[WORKSPACE_RESOURCE] = parent_resources.get(WORKSPACE_RESOURCE)
            resources[WORKSPACE_SHARED_RESOURCE] = parent_resources.get(WORKSPACE_SHARED_RESOURCE)
            from app.agents.capabilities.coding_agent._personal import PERSONAL_EXECUTOR

            if PERSONAL_EXECUTOR in parent_resources:
                resources[PERSONAL_EXECUTOR] = parent_resources[PERSONAL_EXECUTOR]
            # And the spill log with it: a delegate spilling to the shared
            # filesystem must record its handles where the workspace's close can
            # delete them (#803).
            resources[SPILL_LOG_RESOURCE] = parent_resources.get(SPILL_LOG_RESOURCE)
        await self._add_mirage_terminal(
            resources, ctx, spec, person_id=person_id, authorities=authorities, restoring=restoring
        )
        return resources

    async def _add_mirage_terminal(
        self,
        resources: dict[str, Any],
        ctx: Principal,
        spec: AgentSpec,
        *,
        person_id: UUID | None,
        authorities: dict[str, str] | None = None,
        restoring: bool = False,
    ) -> None:
        """The virtual terminal's folders, when the spec binds one.

        Resolved here for the reason collection names are: which secret and which
        account a folder reaches is the server's decision, made before the model
        is called. Every credential arrives as a `SecretStr`, which a log line
        that prints the resource shows as asterisks.
        """
        config = _mirage_config(spec)
        if config is not None:
            legacy_key = hashlib.sha256(
                f"{ctx.organization_id}:{person_id}:{config.model_dump_json()}".encode()
            ).hexdigest()
            canonical = json.dumps(
                config.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            )
            key = (
                "v2:"
                + hashlib.sha256(
                    f"{ctx.organization_id}:{person_id}:{canonical}".encode()
                ).hexdigest()
            )
            service = MirageMountService(self.db)
            identity = await service.authority(ctx, config, person_id=person_id)
            if restoring and (
                authorities is None or authorities.get(key, authorities.get(legacy_key)) != identity
            ):
                raise AuthorizationError(
                    message="A terminal account or credential changed while this run waited. Start a new run to review its targets."
                )
            terminal = await service.resolve(ctx, config, person_id=person_id)
            if await service.authority(ctx, config, person_id=person_id) != identity:
                raise AuthorizationError(
                    message="A terminal source changed while the run was preparing"
                )
            if authorities is not None:
                authorities[key] = identity
                authorities[legacy_key] = identity
            resources[MIRAGE_MOUNTS_RESOURCE] = terminal

    async def _workspace_shared(
        self, ctx: Principal, scope: str, conversation_id: UUID | None
    ) -> bool:
        """Whether other people's runs work in this run's workspace too.

        Always for a project's, an agent's or a channel's. For a conversation's,
        once somebody it is shared with to edit may write in it: their turns run
        in the same container.
        """
        if scope in SHARED_SCOPES:
            return True
        return scope == "conversation" and await self._shared_for_editing(ctx, conversation_id)

    async def _read_by_others(self, ctx: Principal, conversation_id: UUID | None) -> bool:
        """Whether people besides the person read the conversation: a room, a chat
        in a project, or one shared at all - a public link or a view share shows the
        next turns as surely as an edit share does."""
        if conversation_id is None:
            return False
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if _is_room(conversation, ctx):
            return True
        in_project = (
            conversation is not None
            and conversation.organization_id == ctx.organization_id
            and conversation.project_id is not None
        )
        return in_project or await conversation_share_repo.has_reader_share(
            self.db, conversation_id, organization_id=ctx.organization_id
        )

    async def _in_room(self, ctx: Principal, conversation_id: UUID | None) -> bool:
        """Whether the run is asked in one of this organization's rooms (#3902)."""
        if conversation_id is None:
            return False
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        return _is_room(conversation, ctx)

    async def _shared_for_editing(self, ctx: Principal, conversation_id: UUID | None) -> bool:
        """Whether somebody the conversation is shared with may write in it."""
        return conversation_id is not None and await conversation_share_repo.has_edit_share(
            self.db, conversation_id, organization_id=ctx.organization_id
        )

    @staticmethod
    def _delegation_recorder(
        *,
        run: AgentRun,
        attribution: Mapping[UUID, ModelRequestSpec],
        queued: list[RecordedDelegation],
    ) -> DelegationRecorder:
        """How a finished delegation becomes a run row of its own - eventually.

        **Nothing here touches the database, and that is the whole design.** The
        request's `AsyncSession` is shared by everything in the run and is not
        concurrency-safe, and two delegations can be in flight at once *in `sync`
        mode*: a `sync` delegation holds its own tool call, but pydantic-ai runs
        several tool calls from one model response concurrently, so a parent whose
        model emits two `task` calls in one step overlaps two of them without
        either being asynchronous - and `parallel_tool_calls` is unset by default,
        so that is the provider's decision, not the author's. Two inserts on that
        session at once do not produce a slow query; they corrupt the session and
        take the parent's run row and the conversation with it. `max_fanout` bounds
        how many delegations there are, not whether they overlap.

        So the delegation is *described* here and written by
        :meth:`_write_delegations` from the run's single terminal write. The id is
        allocated here so the return value still answers the question the surface
        asks it - which run history entry does this delegation panel link to - and
        the row it names appears when the run ends.

        Only a delegation to a *published* agent is recorded. An inline specialist
        has no agent to attribute a row to - it is not versioned, nothing else can
        reference it, and inventing an identity for it would create a second notion
        of "agent" that the permission model cannot see. Its cost is the parent's,
        and the tool call in the transcript is the record.

        What the row is for: the delegate's own monthly total, which is otherwise
        unanswerable, and the run history entry a delegation panel links to. It is
        deliberately *not* part of the organization's monthly total - the parent's
        row already contains these tokens, because a run has one ledger - and
        `agent_run_repo.sum_cost_since` is where that division lives.

        The span is the delegation's own, off the task handle: `started_at` when
        the delegate started and `ended_at` when it reached a terminal status,
        carried through :class:`DelegationOutcome`. Neither is the settlement
        instant, which for a background delegation is the poll that collected it -
        arbitrarily later than the delegate finished, and what once gave every
        background row a duration of zero ordered after work that preceded it
        (agenticos#191). A delegation that parked on an approval and resumed spans
        both turns: `started_at` is the first segment's, carried across the park the
        way its cost is, and `ended_at` the last (agenticos#245). A terminal handle
        that ended without a start - a delegate cancelled or failed before executing
        - falls back to that end, and a handle carrying neither falls back to `now`:
        both columns are non-null and a delegation with no recorded span still has
        to write one. (A refusal *before* a handle exists writes no row at all -
        :meth:`DelegationJournal.settle` returns first.) The parent's row remains the
        authority on the run's real span.
        """

        async def record(outcome: DelegationOutcome) -> UUID | None:
            if outcome.agent_id is None or outcome.agent_version_id is None:
                return None
            model = attribution.get(outcome.agent_version_id)
            if model is None:
                # A delegation to something this run never resolved. Nothing here
                # can say what it was or what it ran on, and a row attributed by
                # guess is worse than no row: it would count towards a real
                # agent's monthly total.
                logger.warning(
                    "delegation_outcome_for_unresolved_delegate",
                    extra={"run_id": str(run.id), "subagent": outcome.subagent},
                )
                return None

            # The delegation's own span, off the handle. `now` only when the handle
            # carried none - a delegation the library refused before it started a
            # task never ran, and both columns are non-null. `ended_at` falls back
            # to the start rather than to `now`, so a handle missing its end reads
            # as a zero-duration run at the right time, never a negative span.
            now = datetime.now(UTC)
            started_at = outcome.started_at or outcome.ended_at or now
            ended_at = outcome.ended_at or started_at
            delegated = RecordedDelegation(
                id=uuid4(),
                agent_id=outcome.agent_id,
                agent_version_id=outcome.agent_version_id,
                task_id=outcome.task_id,
                status=(
                    RunStatus.LOOP_STOPPED
                    if outcome.loop_stopped
                    else _DELEGATION_RUN_STATUS[outcome.status]
                ),
                model_label=model.label,
                provider=model.provider,
                secret_id=model.secret_id,
                input_tokens=outcome.input_tokens,
                output_tokens=outcome.output_tokens,
                cache_read_tokens=outcome.cache_read_tokens,
                cache_write_tokens=outcome.cache_write_tokens,
                cost_usd=outcome.cost_usd,
                # Whether *this delegation's* own requests were priced, not the
                # run's. A parent on a model `genai-prices` does not know makes the
                # parent's row a floor and says nothing about a delegate that ran
                # on a priced one.
                cost_is_partial=outcome.cost_is_partial,
                partial_reason=(
                    outcome.partial_reason
                    if _DELEGATION_RUN_STATUS[outcome.status] == RunStatus.COMPLETED
                    and not outcome.loop_stopped
                    else None
                ),
                started_at=started_at,
                ended_at=ended_at,
                error=outcome.error,
            )
            # `append` is atomic under the GIL and this coroutine never awaits, so
            # two overlapping delegations cannot interleave inside it. That is the
            # property the queue buys: no lock, and no database.
            queued.append(delegated)
            return delegated.id

        return record

    async def _write_delegations(self, prepared: PreparedRun) -> None:
        """Write the rows the run's delegations left behind.

        Called from the same place the parent's row is written, which is the run's
        one terminal write and the only point at which the session is certainly
        not being shared with a tool call.

        Ordered after the parent's row on purpose: these rows carry
        `parent_run_id`, so the row they point at has to exist. It does - `_assemble`
        inserts it before the run starts - and the parent's own accounting is
        written first regardless, because that row is the authority for what the run
        cost while a child row is attribution.

        Never raises. It shares a `finally` with the parent's cost row, and a
        delegate deleted mid-run would otherwise turn a completed run into a
        storage error; the money is on the parent's row either way. The same
        reasoning, and the same guard, as :meth:`_propose_skill_changes`.

        Catching the exception is not enough on its own, which is why each row
        goes in inside its own savepoint. `agent_runs.agent_id` is a foreign key,
        so a delegate deleted between resolution and here makes the insert fail
        *in Postgres* - and an aborted transaction refuses every statement after
        it, including the commit. Guarding the loop with one `try` therefore
        destroyed exactly what it was written to protect: the parent's finished
        row and its cost rolled back with the child row that could not be
        written, and the delegations after it were never attempted. A savepoint
        per delegation loses that one row and nothing else.
        """
        parent = prepared.run
        # One delegate's agent is built once per run, however often it is called,
        # so its busts are known per agent: they go on its first row, whose agent
        # and model are what the Spend card groups by.
        unclaimed: dict[UUID, list[RunRecorder]] = {}
        for agent_id, recorder in prepared.delegate_recorders:
            if agent_id != parent.agent_id:
                unclaimed.setdefault(agent_id, []).append(recorder)
        for delegation in prepared.delegations:
            cache = tally(*unclaimed.pop(delegation.agent_id, []))
            try:
                async with self.db.begin_nested():
                    await agent_run_repo.record_delegated_run(
                        self.db,
                        run_id=delegation.id,
                        organization_id=parent.organization_id,
                        agent_id=delegation.agent_id,
                        agent_version_id=delegation.agent_version_id,
                        parent_run_id=parent.id,
                        subagent_task_id=delegation.task_id,
                        # Read off the parent's row rather than kept on the queued
                        # record: they describe the run, not the delegation, and two
                        # copies of one fact drift.
                        user_id=parent.user_id,
                        # Whose turn it was: a delegation made for an unlinked
                        # sender is theirs as much as the run that made it, and
                        # without these it read as the publisher's own.
                        initiated_by_publisher_fallback=parent.initiated_by_publisher_fallback,
                        workflow_started_by_person=parent.workflow_started_by_person,
                        is_test=parent.is_test,
                        runs_as_agent=parent.runs_as_agent,
                        channel_identity_id=parent.channel_identity_id,
                        conversation_id=parent.conversation_id,
                        # Its task is the run's own work, so whoever may not read the
                        # rooms that quotes may not read this either.
                        was_in_room=parent.was_in_room,
                        source_room_ids=parent.source_room_ids or (),
                        # The binding that admitted the run admitted this too, so "what
                        # has this Slack app spent" keeps a delegated turn.
                        exposure_id=parent.exposure_id,
                        surface=parent.surface,
                        model_label=delegation.model_label,
                        provider=delegation.provider,
                        secret_id=delegation.secret_id,
                        status=delegation.status.value,
                        input_tokens=delegation.input_tokens,
                        output_tokens=delegation.output_tokens,
                        cache_read_tokens=delegation.cache_read_tokens,
                        cache_write_tokens=delegation.cache_write_tokens,
                        cost_usd=delegation.cost_usd,
                        cost_is_partial=delegation.cost_is_partial,
                        partial_reason=(
                            delegation.partial_reason
                            if delegation.status == RunStatus.COMPLETED
                            else None
                        ),
                        started_at=delegation.started_at,
                        ended_at=delegation.ended_at,
                        error=delegation.error,
                        cache_busts=cache.busts,
                        cache_expiries=cache.expiries,
                        cache_missed_tokens=cache.missed_tokens,
                    )
            except Exception:
                logger.exception(
                    "delegation_row_not_written",
                    extra={"run_id": str(parent.id), "delegation_id": str(delegation.id)},
                )

    async def _write_knowledge_searches(self, prepared: PreparedRun) -> None:
        """Write the knowledge searches the run made, once.

        Never raises, for the reason :meth:`_write_delegations` gives: it shares a
        `finally` with the run's cost row, and a search record lost is a gap
        nobody sees, where a failed terminal write loses what the run cost. A
        savepoint keeps a failed insert from aborting the transaction that
        commits that row.
        """
        log = prepared.knowledge_searches
        if log is None or not log.records:
            return
        records = list(log.records)
        log.records.clear()
        run = prepared.run
        # Gap reports are shared with knowledge readers who may not be room members.
        if run.was_in_room is True or run.source_room_ids:
            return
        if run.surface == RunSurface.EVAL.value or run.is_test or prepared.isolation is not None:
            # A gap is a question a person asked; an eval replays or generates them,
            # and a builder testing a draft is not asking.
            return
        starter = None if run.initiated_by_publisher_fallback else run.user_id
        if starter is not None and not await self._may_record_about(starter):
            return
        try:
            async with self.db.begin_nested():
                await knowledge_gap_repo.record_searches(
                    self.db,
                    records,
                    organization_id=run.organization_id,
                    run_id=run.id,
                    conversation_id=run.conversation_id,
                )
        except Exception:
            logger.exception("knowledge_searches_not_written", extra={"run_id": str(run.id)})

    async def _write_skill_uses(self, prepared: PreparedRun) -> None:
        """Write the skills the run and its delegates used, and mark the run recorded.

        Never raises, for the reason :meth:`_write_knowledge_searches` gives. Both
        writes share one savepoint. A run parked on an approval comes here once per
        segment, so a write that fails marks the run unrecorded for good: what that
        segment used is lost, and it reads "unknown" rather than as a run that used
        no skill, whichever segment's write comes after it.
        """
        log = prepared.skill_uses
        records = [] if log is None else log.records()
        run = prepared.run
        try:
            async with self.db.begin_nested():
                await skill_usage_repo.record_uses(
                    self.db,
                    records,
                    organization_id=run.organization_id,
                    run_id=run.id,
                    started_at=run.started_at or run.created_at,
                )
                await skill_usage_repo.mark_recorded(
                    self.db, organization_id=run.organization_id, run_id=run.id
                )
        except Exception:
            logger.exception("skill_uses_not_written", extra={"run_id": str(run.id)})
            try:
                async with self.db.begin_nested():
                    await skill_usage_repo.mark_unrecorded(
                        self.db, organization_id=run.organization_id, run_id=run.id
                    )
            except Exception:
                logger.exception("skill_uses_not_marked", extra={"run_id": str(run.id)})

    async def _may_record_about(self, user_id: UUID) -> bool:
        """Whether a search made answering this person may still be written.

        An erasure of the person takes `PERSONAL_DATA_PER_USER` before it purges
        their searches, and the run's own project chat and row outlive the
        account with no link back to them - so a search written after the purge
        would be theirs and found by nothing. Taken without waiting: this
        transaction already holds its run row, which the erasure updates after
        taking the lock. Held, it lasts to the run's commit, and the purge that
        follows removes what was written; not held, or the account gone, the
        searches are dropped, as a gap nobody sees.
        """
        if not await try_hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, user_id):
            return False
        return await user_repo.get_by_id(self.db, user_id) is not None

    async def _write_interceptions(self, prepared: PreparedRun) -> None:
        """Write what an isolated run held back, and forget it.

        Written with the run rather than as each call happens, for the reason
        approvals are: the session is shared by everything in the run, and a
        tool call is no place to write on it. Not guarded like the manifest: an
        eval whose intended calls were lost is an eval that cannot be scored, so
        a failure here fails the run's write as loudly as its own row would.
        """
        isolation = prepared.isolation
        if isolation is None or not isolation.intercepted:
            return
        held, isolation.intercepted = isolation.intercepted, []
        await intercepted_tool_call_repo.add_many(
            self.db,
            run_id=prepared.run.id,
            organization_id=prepared.run.organization_id,
            calls=[
                InterceptedToolCall(
                    agent_id=call.agent_id,
                    tool_call_id=call.tool_call_id,
                    tool_name=call.tool_name,
                    tool_id=call.tool_id,
                    args=call.args,
                    outcome=call.outcome.value,
                    reason=None if call.reason is None else call.reason.value,
                )
                for call in held
            ],
        )

    async def tool_recording(self, ctx: Principal, run_id: UUID) -> ToolRecording:
        """The calls a past run made, ready to answer an isolated run's calls.

        Read from the run's `tool_calls` rows - the arguments and the result of
        every call its transcript kept - in the order they were made, and
        resolved to stable ids through the version that answered, so a candidate
        that renamed a tool still matches its own recorded calls. A call that
        never returned is left out: there is nothing to answer it with.

        A code-mode script is offered as the calls it made, never as itself: a
        replay runs the script again and each of its calls is answered from here,
        so the replay's trajectory lists them too. A script recorded before its
        calls were kept, or one that made more than its row kept, is offered whole.

        The manifest is the check that no row is missing. Its request waterfall
        names every call the model asked for, and survives every trim; a call it
        names that has no row means the transcript lost part of the run. A row
        whose call never returned passes that check and answers nothing, so the
        candidate's matching call is divergent - a fact about the original run.
        Within a turn written without `parts` the order of identical calls is
        not known; see :func:`conversation_repo.list_tool_calls_for_run`.

        Raises:
            NotFoundError: If the run is not this caller's to read.
            BadRequestError: If the run cannot be replayed whole - it kept no
                manifest, or its transcript is missing a call the manifest names.
                A partial recording would answer some calls and call the rest
                divergent, which reads as the agent's doing.
        """
        run = await self.get_run(ctx, run_id)
        manifest = await run_manifest_repo.get_by_run(self.db, run.id, ctx.organization_id)
        rows = await conversation_repo.list_tool_calls_for_run(
            self.db, run_id=run.id, organization_id=ctx.organization_id
        )
        requested = Counter(
            name
            for request in (manifest.payload if manifest else {}).get("requests", [])
            for name in request.get("tool_calls", [])
        )
        if manifest is None or requested - Counter(call.tool_name for call, _ in rows):
            raise BadRequestError(
                message="That run kept no complete record of its tool calls to answer from",
                details={"run_id": run.id},
            )
        tools: dict[str, ToolClass] = {}
        if run.agent_version_id is not None:
            version = await agent_repo.get_version(
                self.db, run.agent_version_id, organization_id=ctx.organization_id
            )
            if version is not None:
                tools = capability_tools(AgentSpec.model_validate(version.spec))
        return ToolRecording(
            recorded_calls(
                [answer for call, _ in rows for answer in _answers_of(call)],
                tools=tools,
            )
        )

    async def _write_approvals(self, prepared: PreparedRun, *, include_pending: bool) -> None:
        """Write the approval rows the run parked, once, off the shared session.

        The rows are *described* while the run runs and written here, from the
        run's terminal write - the one point at which the session is certainly not
        being shared with a concurrent tool call. Parking a call on the channel
        touches no database precisely so that two gated calls in one model step
        cannot race two inserts on the request's `AsyncSession` (agenticos#169);
        this is where that deferral is paid back. The loop is sequential, so the
        writes it makes do not race each other either.

        Unlike :meth:`_write_delegations`, a failure here is not swallowed. A
        delegation row is attribution - the money is on the parent's row whether or
        not the child row lands - but an approval row is what a resume reads to
        learn a call is waiting and what it was asked to approve. A parked run
        missing one of its rows cannot be continued for that call, so a write that
        fails has to fail the run rather than strand it awaiting a decision nothing
        recorded.

        The one failure that must *not* strand the run is a delegate deleted since
        its call was parked. `subagent_agent_id` is a `SET NULL` foreign key -
        deleting the delegate is meant to leave the record of what it was authorised
        to do, not take it down - but that only fires for a delete that lands after
        the row exists. Deferring the write widened the window to the whole run, so
        a delete that lands *before* it would instead make the insert violate the
        key and roll the parked run back. So the delegates still present are
        resolved and locked first (:func:`agent_repo.existing_ids_locked`), and an
        id whose agent is gone is written null - exactly what `SET NULL` would have
        done - keeping the row, the delegate's name and the resumable run.

        Each row is written with the id allocated when the call was parked, so it
        matches the `paused_state` that names it and the :class:`ParkedApproval` a
        surface already drew a card from. An unparked run leaves `requested` empty
        and this does nothing.
        """
        channel = prepared.approvals
        # A workspace failure can turn a parked run into a terminal failure.
        # Keep standing-consent, reviewer and judge audit records, but never enqueue an
        # impossible decision.
        requested = [
            p
            for p in channel.requested
            if include_pending or p.standing or p.reviewed_by or p.judged_by
        ]
        named = {p.subagent_agent_id for p in requested if p.subagent_agent_id is not None}
        present = await agent_repo.existing_ids_locked(
            self.db, named, organization_id=channel.organization_id
        )
        for parked in requested:
            await self.approvals.request(
                approval_id=parked.approval_id,
                organization_id=channel.organization_id,
                run_id=channel.run_id,
                agent_id=channel.agent_id,
                # The tool the model called, not the capability that owns it: the
                # approver is looking at "send_email", not at "email".
                tool_id=parked.tool_name,
                tool_args=parked.tool_args,
                tool_call_id=parked.tool_call_id,
                capability_tool_id=parked.capability_tool_id,
                context=parked.context,
                account=parked.account,
                always_asks=parked.always_asks,
                platform_call=parked.platform_call,
                own_account=parked.own_account,
                subagent_name=parked.subagent,
                # Null when the delegate's agent was deleted after the call was
                # parked: the record of what it was authorised to do outlives it.
                subagent_agent_id=(
                    parked.subagent_agent_id if parked.subagent_agent_id in present else None
                ),
                # Who consented in advance, for a call granted by standing consent
                # rather than parked. `None` leaves the row pending, which is every
                # other approval there has ever been.
                standing_consent_by=(
                    (
                        parked.tool_consented_by
                        or parked.routine_consented_by
                        or channel.standing_consent_by
                    )
                    if parked.standing
                    else None
                ),
                plan_approval_id=parked.plan_approval_id,
                reviewed_by=parked.reviewed_by,
                judged_by=parked.judged_by,
            )

    @staticmethod
    async def _collect_outbound(prepared: PreparedRun) -> None:
        """Collect files for surfaces with automatic delivery; channels use an explicit action."""
        if not prepared.automatic_outbound:
            return
        selector = prepared.project_workspace
        if prepared.workspace is not None and not _untouched(prepared.workspace):
            baseline = prepared.workspace_at_start
            if selector is not None:
                baseline = selector.outbound_baseline(
                    "project" if prepared.workspace.scope == "project" else "agent", baseline
                )
            delivered = await files_written(prepared.workspace.workspace, baseline)
            prepared.outbound.extend(delivered.attachments)
            prepared.outbound_refused.extend(delivered.refused)
        if selector is not None and selector.agent_workspace is not None:
            agent_files = await files_written(
                selector.agent_workspace.workspace,
                selector.outbound_baseline("agent", selector.agent_workspace_at_start),
            )
            prepared.outbound.extend(agent_files.attachments)
            prepared.outbound_refused.extend(agent_files.refused)

    async def _propose_skill_changes(self, prepared: PreparedRun) -> None:
        """Record what this run wrote to its skills, as something a person decides.

        Never raises. It is called from the same `finally` that records what the
        run cost, so a failure here - a name taken since, a workspace that cannot
        be listed - must not replace whatever actually happened to the run.

        The change is not applied. A skill is instructions every agent bound to it
        follows on every run, so an agent that could edit one directly could
        rewrite what another agent does, inside a conversation nobody is
        reviewing. `app/db/models/skill_proposal.py` has the rest of the
        reasoning.
        """
        selector = prepared.project_workspace
        workspace = (
            selector.agent_workspace
            if selector is not None and selector.agent_workspace is not None
            else prepared.workspace
        )
        state = prepared.materialised_skills
        # A proposal is recorded as a member, and a run that is its agent has none.
        if (
            prepared.admitted_as.runs_as_agent
            or workspace is None
            or state is None
            or prepared.ctx is None
            or _untouched(workspace)
        ):
            return
        run_id = str(prepared.run.id)
        agent_id = prepared.agent.id
        conversation_id = prepared.run.conversation_id
        try:
            changes = await collect_changes(workspace.workspace, state)
            if changes:
                # Optional proposals must not poison the transaction that still
                # has to persist the run's terminal status and spend.
                async with self.db.begin_nested():
                    await self.proposals.record(
                        prepared.ctx,
                        changes,
                        agent_id=agent_id,
                        conversation_id=conversation_id,
                        forks=_bound_forks(prepared.spec),
                    )
        except Exception:
            logger.exception("skill_proposal_record_failed", extra={"run_id": run_id})

    async def keep_plan(self, prepared: PreparedRun, *, status: RunStatus) -> None:
        """Store the checklist the turn ended on, so the next turn starts from it.

        Every surface that runs a turn in a conversation calls this on its way
        out - the web chat as much as `_run` (#1077, #2162). A run with no
        conversation has nowhere to keep one and writes nothing.

        `keep_plan` treats an empty list as no plan, so an agent that binds no
        planning capability writes nothing, and a run that emptied a stored plan
        records that it did. An interrupted run puts its step in progress down
        (`put_down`). The one turn that writes nothing is the one whose store was
        opened empty over a finished plan: it did nothing to the checklist, and
        `[]` would delete the row #1221 keeps.
        """
        if prepared.run.conversation_id is None:
            return
        checklist = await dump_plan(prepared.plan_store)
        if status in _INTERRUPTED:
            checklist = put_down(checklist)
        if checklist or not prepared.finished_plan_withheld:
            await ConversationService(self.db).keep_plan(prepared.run.conversation_id, checklist)

    async def finish(
        self,
        prepared: PreparedRun,
        *,
        status: RunStatus,
        error: str | None = None,
        paused_state: PausedRunState | None = None,
        budget_scope: BudgetScope | None = None,
        budget: BudgetExceeded | None = None,
        partial_reason: PartialReason | None = None,
        capture_trace: bool = True,
    ) -> AgentRun:
        """Record what the run consumed and how it ended.

        Called from a `finally` block by every surface: a crashed run still
        spent money, and a budget that ignores failures is not a budget. That is
        also what makes this the right place to read the **trace id**: it is
        reached however the run ended, and the run somebody most wants a trace for
        is the one that failed.

        The execution scope keeps the span current here. If a checkpoint has no
        saved parent, a traced resume saves its new trace ID and, if it parks
        again, the parent for the next segment.
        Set `capture_trace=False` when settling before execution begins.

        `paused_state` is what a parked run is resumed from. Passing nothing
        clears it, which is what makes a finished run un-resumable rather than
        replayable. What each surface supplies is its own position - the messages
        and the parked calls it can see; the delegation tree underneath is folded
        in here, from the stash on the prepared run, because a surface cannot see
        it and one that had to remember it would answer the next turn from a
        delegation nobody continued.

        `budget_scope` names which cap bound, for a `BUDGET_EXCEEDED` status. It
        is carried from the `except` clause that caught the refusal rather than
        re-derived here, because the alternative is matching a prefix on the
        error message - and it decides who gets mailed: an agent's cap is its
        author's to raise, the organization's is not. `budget` is the refusal
        itself, for the limit and spend its notification states.

        `partial_reason` is stored only when the run ends `COMPLETED`: a status
        that is anything else, or one downgraded below to `FAILED`, records null.
        """
        # A timed-out cancellation may leave a delegate alive; refuse its next
        # operation before collecting outputs and closing providers.
        if prepared.project_workspace is not None:
            prepared.project_workspace.stop_admission()
        # Both before the workspace closes, because a run-scoped one is released
        # by `close` and its files are gone afterwards.
        await self._collect_outbound(prepared)
        await self._propose_skill_changes(prepared)

        # Before the run row is written, so a workspace flush that fails cannot
        # leave the run un-finished, and after the run has certainly stopped
        # using it. `close` reports a typed failure without replacing accounting.
        # A parked run keeps its spills: the history it resumes from names them -
        # parked on an approval or on a question to the person alike.
        failures: list[WorkspaceFlushFailure] = []
        if prepared.project_workspace is not None:
            try:
                agent_result = await prepared.project_workspace.close_agent(
                    keep_spills=status in (RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER)
                )
            except Exception:
                # Cleanup faults must still settle accounting and end the run's
                # gateway authority. Keep the bug visible in logs and run status.
                logger.exception(
                    "Project filesystem cleanup failed", extra={"run_id": prepared.run.id}
                )
                agent_result = WorkspaceFlushFailure(
                    ExternalServiceError(
                        message="Project filesystem access could not be released",
                        details={"run_id": str(prepared.run.id)},
                    )
                )
            if agent_result is not None:
                failures.append(agent_result)
        workspace_result = await self.workspaces.close(
            prepared.workspace,
            keep_spills=status in (RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER),
        )
        if isinstance(workspace_result, WorkspaceFlushFailure):
            failures.append(workspace_result)
        for failure in failures:
            error = "; ".join(part for part in (error, failure.error.message) if part)
            if status in (
                RunStatus.COMPLETED,
                RunStatus.AWAITING_APPROVAL,
                RunStatus.AWAITING_ANSWER,
            ):
                status = RunStatus.FAILED
                paused_state = None

        parked = (
            None
            if paused_state is None
            else self._parked_tree(prepared, paused_state, await dump_plan(prepared.plan_store))
        )
        if parked is not None and parked.code_checkpoints:
            requested_bytes = len(
                json.dumps(
                    {
                        key: value.model_dump(mode="json")
                        for key, value in parked.code_checkpoints.items()
                    }
                ).encode()
            )
            if not await agent_run_repo.code_checkpoint_capacity(
                self.db, run=prepared.run, requested_bytes=requested_bytes
            ):
                status = RunStatus.FAILED
                error = "Code checkpoint storage quota exceeded; no pending tool ran."
                parked = None

        # The approval rows the run parked, written here rather than while it ran:
        # parking on the channel is deferred off the shared session so two gated
        # calls in one model step cannot race two inserts (agenticos#169), and this
        # is where the deferral is paid back. Before the parent's terminal write,
        # so the rows the `paused_state` names exist by the time it is stored.
        await self._write_approvals(
            prepared,
            include_pending=status in (RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER),
        )
        await self._write_interceptions(prepared)

        ledger = prepared.built.ledger
        # This row's own requests, and an inline or invented specialist's, which
        # has no row and is built as this agent; a published delegate's go on its
        # own row in `_write_delegations`, so the Spend card names the agent and
        # model that actually missed the cache.
        cache = tally(
            prepared.built.recorder,
            *(
                recorder
                for agent_id, recorder in prepared.delegate_recorders
                if agent_id == prepared.run.agent_id
            ),
        )
        if prepared.earlier_attachments_checked:
            await agent_run_repo.record_attachment_lookup(self.db, prepared.run)
        origins: list[dict[str, str]] = []
        if prepared.workspace is not None and prepared.workspace.row_id is not None:
            original: dict[str, str] = {
                "kind": "agent",
                "workspace_id": str(prepared.workspace.row_id),
            }
            if (
                prepared.project_workspace is not None
                and prepared.project_workspace.conversation_project_id is not None
                and (
                    prepared.admitted_as.local is None or prepared.admitted_as.local.folder is None
                )
            ):
                original.update(
                    {
                        "kind": "project",
                        "project_id": str(prepared.project_workspace.conversation_project_id),
                    }
                )
            origins.append(original)
        if prepared.project_workspace is not None:
            origins.extend(prepared.project_workspace.origins.values())
        if origins:
            await agent_run_repo.record_workspace_origins(
                self.db, run=prepared.run, origins=origins
            )
        active_trace_id = current_trace_id() if capture_trace else None
        if parked is not None and active_trace_id is not None:
            parked.traceparent = current_traceparent()
        finished = await agent_run_repo.finish_run(
            self.db,
            run=prepared.run,
            status=status.value,
            input_tokens=ledger.input_tokens,
            output_tokens=ledger.output_tokens,
            cache_read_tokens=ledger.cache_read_tokens,
            cache_write_tokens=ledger.cache_write_tokens,
            cost_usd=ledger.total_usd,
            cost_is_partial=ledger.has_unpriced_models,
            ended_at=datetime.now(UTC),
            error=error,
            partial_reason=partial_reason if status == RunStatus.COMPLETED else None,
            # A missing ID leaves both fields untouched, including a previous segment's destination.
            logfire_trace_id=active_trace_id,
            logfire_project_url=prepared.built.logfire_project_url,
            paused_state=None if parked is None else parked.model_dump(mode="json"),
            # Added to what the run's earlier segments counted: a resumed run is
            # the same row, built again with a fresh tally.
            tool_args_repaired=(prepared.run.tool_args_repaired or 0)
            + prepared.built.repairs.count,
            held_back_calls=prepared.approvals.held_back,
            cache_busts=cache.busts,
            cache_expiries=cache.expiries,
            cache_missed_tokens=cache.missed_tokens,
        )
        # After the parent's row and on every path out of the run, for the reason
        # the parent's row is written on every path: a delegation that spent money
        # and recorded nothing is the hole a cancellation would otherwise open.
        await self._write_delegations(prepared)
        await self._write_knowledge_searches(prepared)
        await self._write_skill_uses(prepared)
        await self._record_manifest(prepared)
        await RoutineHealthService(self.db).run_result(finished)
        await self._queue_memory_extraction(finished, prepared)
        if (
            finished.user_id is not None
            and finished.surface in {RunSurface.WEB, *CHANNEL_SURFACES}
            and not finished.initiated_by_publisher_fallback
            and not finished.is_test
            and finished.parent_run_id is None
            and finished.key_scopes is None
            and prepared.built.deps.audience is not None
            and prepared.built.deps.audience.user_id == finished.user_id
            and not prepared.built.deps.impersonated
        ):
            from app.services.proactive import ProactiveService

            try:
                async with self.db.begin_nested():
                    await ProactiveService(self.db).queue_context_change(
                        finished.organization_id, finished.user_id
                    )
            except Exception:
                logger.exception(
                    "personal_context_queue_failed", extra={"run_id": str(finished.id)}
                )

        from app.services.conversation_tasks import ConversationTaskService

        if prepared.admitted_as.conversation_task_id is not None:
            await ConversationTaskService(self.db).settle(finished)
        # Guarded, because `finish` is called from a `finally` block: an
        # exception raised while telling somebody about a failed run would
        # replace the failure itself, and the operator would debug the mail
        # server instead of the run.
        try:
            await self._notify(
                finished,
                agent=prepared.agent,
                spec=prepared.spec,
                status=status,
                error=error,
                budget_scope=budget_scope,
                budget=budget,
            )
        except Exception:
            logger.exception("run_notification_failed", extra={"run_id": str(finished.id)})
        return finished

    async def _queue_memory_extraction(self, run: AgentRun, prepared: PreparedRun) -> None:
        """Queue the read of a finished chat for what is worth remembering (#2090).

        Guarded for the reason `_notify` is: this runs from a `finally` block, and a
        failure to queue background work must not replace the run's own outcome.
        """
        deps = prepared.built.deps
        if deps.impersonated or deps.run_person is None or deps.audience is None:
            return
        try:
            from app.services.memory.extraction import queue_extraction

            async with self.db.begin_nested():
                await queue_extraction(
                    self.db,
                    run,
                    prepared.spec.model_dump(mode="json"),
                    audience=deps.audience,
                )
        except Exception:
            logger.exception("memory_extraction_queue_failed", extra={"run_id": str(run.id)})

    async def _record_manifest(self, prepared: PreparedRun) -> None:
        """Store what this run handed its model.

        On every path out of the run, like the row itself: the run somebody most
        wants to see the prompt and the tools for is the one that failed, and a
        record written only on success would be missing exactly then.

        Guarded for the reason `_notify` is guarded - this is reached from a
        `finally` block, and an exception raised while *recording* a failed run
        would replace the failure with itself, sending an operator to debug the
        observability write instead of the agent. A run with no manifest reads as
        one that recorded nothing, which is what happened.

        **In a SAVEPOINT, and that half is not optional.** Swallowing the
        exception is not enough on its own: a failed flush leaves the session
        unusable, so the next statement on it raises and the run's own terminal
        write is lost to a record nobody asked for. `TranscriptService._attach`
        makes the same trade for the same reason - a nested transaction is what
        makes "this write may fail harmlessly" true rather than aspirational.

        Nothing is written for a run that never reached a model. That is a fact
        about the run - refused by a budget, blocked by a guardrail on the way in
        - and an empty row would read as a record that failed to capture.
        """
        recorder = prepared.built.recorder
        if not recorder.requests and recorder.instructions is None:
            return
        try:
            payload = as_payload(recorder)
            previous = await run_manifest_repo.get_by_run(
                self.db, prepared.run.id, prepared.run.organization_id
            )
            if previous is not None:
                payload = carried_over(previous.payload, payload)
            payload, truncated = fit(payload)
            async with self.db.begin_nested():
                await run_manifest_repo.record(
                    self.db,
                    run_id=prepared.run.id,
                    organization_id=prepared.run.organization_id,
                    payload=payload,
                    truncated=truncated,
                )
        except Exception:
            logger.exception("run_manifest_write_failed", extra={"run_id": str(prepared.run.id)})

    @staticmethod
    def _parked_tree(
        prepared: PreparedRun, paused_state: PausedRunState, plan: list[dict[str, Any]]
    ) -> PausedRunState:
        """The parked state a surface reported, plus the delegations underneath it.

        A surface knows its own agent's position and nothing about the tree below
        it: a delegation is a tool call named `task` that either answers or does
        not. So the frames come from the run's stash, and which agent each parked
        approval belongs to comes from the channel that wrote the rows - both of
        which live on the prepared run, and neither of which any surface has to
        remember.

        The alternative was a second argument on every `finish` call, and the two
        surfaces that park a run are the two that would have to agree about it
        forever. One of them would eventually not, and the failure is a resumed run
        that delegates again from nothing and answers a question nobody asked.

        The kept specialists come from the same stash, snapshotted by the delegation
        capability's `wrap_run` when the run ended and keyed by the `task` call each
        level was delegated from. The run's own agent's (`None`) go flat on
        `dynamic_specialists`; a nested delegate's ride on its own `DelegationFrame`,
        which is what carries them across a park too (agenticos#254, agenticos#175).

        `plan` is the planning checklist read from the run's store just before this,
        so a run that parked mid-plan resumes with the steps it had rather than an
        empty list. Empty for a run without the capability.
        """
        ledger = prepared.built.ledger
        return paused_state.model_copy(
            update={
                # What the request asked for, recorded here for the same reason
                # the delegation frames are: `finish` is the one place both
                # surfaces pass through, and a surface that had to remember it
                # would be the surface that forgot (#1326, #1343).
                "admitted_as": prepared.admitted_as.model_copy(
                    update={"can_ask_questions": prepared.built.deps.ask_questions is not None}
                ),
                "history_provenance": prepared.history_provenance,
                "output_schema": prepared.output_schema,
                "run_limit_usd": prepared.run_limit_usd,
                "unpriced_usage_is_off_cap": (
                    ledger.has_unpriced_models and not ledger.has_unpriced_cap_usage
                ),
                "delegated_approvals": {
                    str(parked.approval_id): parked.task_id
                    for parked in prepared.approvals.requested
                    if parked.task_id is not None
                },
                "delegations": _delegation_frames(prepared.stash.parked, prepared.stash.registered),
                "discovered_delegates": prepared.stash.discovered,
                **(
                    {"mirage_authorities": prepared.stash.mirage_authorities}
                    if prepared.stash.mirage_authorities
                    else {}
                ),
                "dynamic_specialists": [
                    DynamicSpecialistFrame(
                        name=specialist.name,
                        description=specialist.description,
                        instructions=specialist.instructions,
                        model=specialist.model,
                    )
                    for specialist in prepared.stash.registered.get(None, [])
                ],
                "plan": plan,
                "stopped_plans": sorted(prepared.approvals.stopped_plans, key=str),
                "generated_files": sorted(prepared.built.deps.generated_files),
                "code_checkpoints": dict(prepared.built.deps.code_continuations.checkpoints),
                "selected_project_id": None
                if prepared.project_workspace is None
                else prepared.project_workspace.project_id,
                "selected_project_generation": None
                if prepared.project_workspace is None
                else prepared.project_workspace.project_generation,
                "selected_execution_target": None
                if prepared.project_workspace is None
                else prepared.project_workspace.execution_target,
                "project_context_observed": False
                if prepared.project_workspace is None
                else prepared.project_workspace.project_context_observed,
                "channel_destination": prepared.channel_destination,
                "project_delegation_pinned": False
                if prepared.project_workspace is None
                else prepared.project_workspace.delegation_context_pinned,
                "channel_file_attempts": prepared.channel_file_budget.attempts,
                "channel_context": prepared.channel_context,
                "channel_authors": dict(prepared.channel_authors),
            }
        )

    @staticmethod
    def _department_context(ctx: Principal, existing_run: AgentRun | None) -> Principal | None:
        """Whose departments cap this run: the person who started it, resumed or not.

        A resume runs under whoever decided the approval, and their departments
        are not the run's - its spend is the starter's, and the starter's caps
        hold it. Departments are a person's, not a role's, so the run's own
        person and flags are enough. `None` where no member started the run:
        nobody's to begin with, fired by a routine - a deleted one's included,
        whose `trigger_id` is cleared - or background work for a person, which
        a fresh run tells apart by its flags.
        """
        if existing_run is None:
            return ctx
        if (
            existing_run.user_id is None
            or existing_run.trigger_id is not None
            or existing_run.routine_origin_id is not None
            or existing_run.surface == RunSurface.PROACTIVE.value
        ):
            return None
        return replace(
            ctx,
            user_id=existing_run.user_id,
            subject_is_publisher_fallback=existing_run.initiated_by_publisher_fallback,
            fired_as_creator=None,
        )

    async def _group_limits(
        self,
        ctx: Principal | None,
        *,
        exclude_run_id: UUID,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[SpendLimit]:
        """The monthly caps of every department the person running this is in (#2072).

        None for a run nobody in the organization started - a trigger, a
        channel stranger: a department's month is what its members ran, and
        that run is nobody's. Such a run still names somebody - the trigger's
        creator, the publisher a visitor stands in for - as its authority, so it
        is told apart by those flags rather than by a missing user. Each lookup
        on a session of its own, for the same reason as the two above it.
        """
        if (
            ctx is None
            or ctx.user_id is None
            or ctx.subject_is_publisher_fallback
            or ctx.fired_as_creator is not None
        ):
            return []
        groups = await group_repo.capped_groups_for_member(
            self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
        )

        def period_spend(group_id: UUID) -> PeriodSpendLookup:
            async def lookup() -> Decimal:
                async with get_db_context() as db:
                    return await agent_run_repo.sum_cost_since(
                        db,
                        organization_id=ctx.organization_id,
                        since=since or month_start(),
                        until=until,
                        group_id=group_id,
                        exclude_run_id=exclude_run_id,
                    )

            return lookup

        return [
            SpendLimit(
                scope=BudgetScope.GROUP,
                limit_usd=group.monthly_budget_usd,
                period_spend=period_spend(group.id),
                subject_id=group.id,
                subject_name=group.name,
            )
            for group in groups
        ]

    async def _notify(
        self,
        run: AgentRun,
        *,
        agent: Agent,
        spec: AgentSpec,
        status: RunStatus,
        error: str | None,
        budget_scope: BudgetScope | None,
        budget: BudgetExceeded | None = None,
    ) -> None:
        """Tell somebody, when the run ended in a way nobody is watching for.

        Here rather than at the two places that raise, because this is where
        every surface converges and where the fact is already durable: a person
        told about a budget breach that the transaction then rolled back would
        go looking for a run that does not exist.

        A chat user watching the stream is told twice - once on screen, once by
        email - and that is the right trade: the alternative is guessing from
        the surface whether anybody was looking, and being wrong in the
        direction of silence.
        """
        notifications = NotificationService(self.db)
        budget_recipients: set[UUID] = set()
        if status is RunStatus.BUDGET_EXCEEDED:
            budget_recipients = await notifications.budget_exceeded(
                run,
                agent=agent,
                spec=spec,
                reason=error or "A spending limit was reached.",
                # An agent's own cap unless the refusal said otherwise. A
                # `BUDGET_EXCEEDED` row with no scope recorded predates this
                # being carried, and the agent's audience is the narrower of the
                # two - so an unknown scope tells fewer people rather than
                # mailing the whole administration about somebody's draft.
                scope=budget_scope or BudgetScope.AGENT,
                limit_usd=budget.limit_usd if budget else None,
                spent_usd=budget.spent_usd if budget else None,
                subject=budget.subject if budget else None,
            )
        elif status is RunStatus.AWAITING_APPROVAL:
            approvals = await agent_run_repo.list_approvals_for_run(
                self.db, run_id=run.id, organization_id=run.organization_id
            )
            pending = [a for a in approvals if a.status == ApprovalStatus.PENDING.value]
            await notifications.approval_requested(run, agent=agent, spec=spec, approvals=pending)
        elif RunSurface(run.surface) not in (
            RunSurface.WEB,
            RunSurface.EVAL,
            RunSurface.FOLLOW_UPS,
            RunSurface.TABLE,
        ) and not (run.surface == RunSurface.WORKFLOW.value and run.is_test):
            # A chat user watching `WEB` already sees the outcome on screen, a
            # follow-up run is part of the answer it follows, and an `EVAL` or
            # `TABLE` run, or a workflow step's try of a case, is one of many its
            # eval, column fill or try reports on as a whole; every other surface is
            # the "stops silently" gap this module's docstring names.
            # A routine's own finish is told by the routine, with its name and the
            # start of its answer, which this point does not have (#2301).
            if (
                status is RunStatus.COMPLETED
                and RunSurface(run.surface) is not RunSurface.SCHEDULE
                and run.routine_kind != "watch"
            ):
                await notifications.run_completed(run, agent=agent)
            elif status in (RunStatus.FAILED, RunStatus.LOOP_STOPPED):
                # A run stopped for looping produced nothing either, and says why.
                await notifications.run_failed(run, agent=agent, error=error)
        # Whatever the outcome: a failed run spent money too.
        await notifications.department_budget_warnings(run)
        await notifications.routine_result(run, budget_recipients=budget_recipients)

    async def execute(
        self,
        ctx: Principal,
        agent_id: UUID,
        prompt: str,
        *,
        said: str | None = None,
        channel_author_context: str = "",
        surface: RunSurface = RunSurface.API,
        conversation_id: UUID | None = None,
        channel_key: str | None = None,
        memory_room_key: str | None = None,
        channel_directory: ChannelDirectory | None = None,
        acts_for_sender: bool = False,
        local: LocalTarget | None = None,
        project_execution_target: ProjectExecutionTarget | None = None,
        message_history: Sequence[ModelMessage] | None = None,
        exposure: AgentExposure | None = None,
        environment_id: UUID | None = None,
        version_id: UUID | None = None,
        attachments: list[ChatFile] | None = None,
        content: Sequence[UserContent] = (),
        outbound: list[OutgoingAttachment] | None = None,
        outbound_refused: list[str] | None = None,
        tool_calls: list[RecordedToolCall] | None = None,
        generated_files: set[str] | None = None,
        stream: RunStream | None = None,
        on_compaction: CompactionSink | None = None,
        model_profile_id: UUID | None = None,
        isolation: RunIsolation | None = None,
        candidate: Candidate | None = None,
        output_schema: dict[str, Any] | None = None,
        structured: list[dict[str, Any]] | None = None,
        run_limit_usd: Decimal | None = None,
        public_origin: bool = False,
        quotes_others: bool = False,
        parks_questions: bool = False,
        impersonated: bool = False,
        steering: SteeringInbox | None = None,
        aside: bool = False,
        reports_failure: bool = False,
        started: Callable[[AgentRun], Awaitable[None]] | None = None,
        draft: bool = False,
        watch_receipt: WatchReadReceipt | None = None,
        conversation_task_id: UUID | None = None,
        result_only: bool = False,
        organization_mcp_only: bool = False,
        decision_model: bool = False,
        on_run_open: Callable[[AgentRun], Awaitable[None]] | None = None,
        check_model_request: Callable[[AsyncSession], Awaitable[None]] | None = None,
        on_segment: Callable[[RunSegment], Awaitable[None]] | None = None,
    ) -> tuple[str, AgentRun]:
        """Run an agent to completion and return its answer.

        `organization_mcp_only` is an unattended channel turn: only organization
        MCP bindings and answer-shaping capabilities survive. Personal/platform
        credentials, implicit setup and action tools are unavailable. Gated calls
        are refused without parking; the agent asks a person to mention it for
        the normal identity and approval flow instead of approving itself.

        `check_model_request` validates additional trusted context before every
        provider request, including nested models. It receives a fresh, short-lived
        session and must not retain it or write through it.


        The non-streaming path, used by the API and chat channels. Surfaces that
        stream call :meth:`prepare` and :meth:`finish` around their own loop.
        `on_segment` writes required handback in the terminal transaction, before
        it commits, just as on :meth:`resume`.

        `environment_id` runs the version that environment pins - the API's way
        of exercising a dev environment before promoting it. `version_id` runs
        one named version instead, as a workflow step does. With `isolation` it
        is how an eval runs: on that environment's test connections, with every
        other write held and recorded. `candidate` names what the eval runs
        instead of the version the environment pins; see :meth:`prepare`.

        `model_profile_id` runs it on another model, as :meth:`prepare` describes.

        `attachments` are files that arrived with the message. They are routed
        here rather than by the caller because where an attachment *goes* depends
        on whether the agent has a workspace, and only `prepare` knows that - the
        same reason the streaming path routes them after preparing rather than
        before. They are also linked to the turn they arrived with, so a file
        posted in a channel is a file in the transcript rather than a sentence
        about one.

        `content` is what the model sees beside the prompt that is not a chat
        file - a workflow step's images, already loaded from the run's files and
        checked there. Appended after the prompt and any attachments.

        `said` is what the person actually wrote, when `prompt` is something this
        caller assembled around it - a widget's placement note, a channel's
        restored slash. It is what goes in the transcript; `prompt` is what goes
        to the model. Defaults to `prompt`, which is right for every surface that
        assembles nothing.

        `outbound` and `outbound_refused` are filled with what the agent produced
        and what a reply cannot carry. Lists the caller passes in rather than a
        third return value: the workspace is closed before this returns - a
        run-scoped one is released outright - so a caller cannot read it
        afterwards, and every other caller of this method would have to unpack a
        tuple it has no use for.

        `run_limit_usd` is a ceiling on this one run, beside the agent's and the
        organization's monthly ones - a workflow step's `max_cost_usd`.

        `public_origin` says an outsider supplied the input, so no member is
        behind the run - see :meth:`prepare`.
        `quotes_others` says the input quotes other people - see :meth:`prepare`.

        `output_schema` asks for an answer of that shape in place of the
        version's own, and `structured` is filled with the answer as an object
        when it is one - a list for the reason `outbound` is. The returned text
        is then that object shown as JSON, for a surface that shows text.

        An empty answer with the run in `awaiting_approval` means a tool call
        is parked; the caller shows the queue rather than an answer.

        `parks_questions` is for a surface that can put an `ask_user` question to
        its person later - a chat, as buttons: the question parks the run in
        `awaiting_answer` instead of being answered as declined (#2064).

        `steering` is the inbox of a surface whose person may add to the task
        while it runs, and `aside` answers a question on the side of one (#2087).

        `started` is told the run's row once it exists, before the model is
        called, so a caller that keeps a link to the run has it even when the
        run then fails or is stopped; what it writes is committed with the run.

        `draft` runs the unpublished draft as a test, as `prepare` documents - the
        HTTP API's way of trying an agent before it is published (#2301).

        `generated_files` receives only names recorded by this run's own media
        storage, so a surface need not trust a filename in a tool result.

        `reports_failure` is for the HTTP API: a run that fails once started raises
        :class:`RunFailedError` naming it - :class:`ModelCallFailedError` when the
        model provider was what failed - instead of the bare exception, so the
        caller learns which run to read (#2121). The other surfaces answer a
        failure their own way and keep the original exception.
        """
        if attachments and conversation_id is not None:
            await check_chat_files(self.db, attachments, conversation_id=conversation_id)
        if aside:
            # Said as the person asked it; told to the model as a side question.
            said = prompt if said is None else said
            prompt = f"{ASIDE_PREFIX}\n\n{prompt}"
        prepared = await self.prepare(
            ctx,
            agent_id,
            surface=surface,
            conversation_id=conversation_id,
            channel_key=channel_key,
            memory_room_key=memory_room_key,
            channel_directory=channel_directory,
            acts_for_sender=acts_for_sender,
            local=local,
            project_execution_target=project_execution_target,
            exposure=exposure,
            environment_id=environment_id,
            version_id=version_id,
            model_profile_id=model_profile_id,
            on_compaction=on_compaction,
            isolation=isolation,
            candidate=candidate,
            output_schema=output_schema,
            run_limit_usd=run_limit_usd,
            public_origin=public_origin,
            quotes_others=quotes_others,
            impersonated=impersonated,
            aside=aside or result_only,
            organization_mcp_only=organization_mcp_only,
            decision_model=decision_model,
            draft=draft,
            watch_receipt=watch_receipt,
        )
        prepared.admitted_as.conversation_task_id = conversation_task_id
        prepared.built.deps.conversation_task_id = conversation_task_id
        prepared.channel_author_context = channel_author_context
        if started is not None:
            await started(prepared.run)
        prepared.built.deps.steering = steering
        input_edge = input_screen_for(prepared.spec)
        redacts = redacts_question_secrets(prepared.spec)
        if redacts:
            # Before anything records, traces or shows what the person wrote.
            prompt = scrubbed(prompt)
            said = None if said is None else scrubbed(said)
        if steering is not None:
            steering.screen = input_edge
        if parks_questions:
            prepared.built.deps.ask_questions = park_the_question
            prepared.built.deps.parks_questions = True
        # `str | list[Any]`, not `str`: an attached image is folded in as
        # `BinaryContent` beside the text, and narrowing that back to a string
        # would hand the model a path where it should have been handed a picture.
        assembled: str | list[Any] = prompt
        attachment_context: str | None = None
        if attachments:
            can_parse = prepared.spec.skip_document_text_companions or (
                prepared.workspace is not None and prepared.workspace.parses_documents
            )
            router = AttachmentRouter(
                prepared.workspace.workspace if prepared.workspace is not None else None,
                can_parse=can_parse,
                # Screened before a file is written, not only once the run starts
                # (#2559): a refused file must not outlive its turn.
                screen=input_edge,
            )
            # Read the way this agent reads documents (#3986); the rows stay as stored.
            read = await turn_files(
                attachments,
                organization_id=prepared.run.organization_id,
                spec=prepared.spec,
                reads_originals=can_parse and prepared.workspace is not None,
            )
            assembled = await router.build_prompt(prompt, read)
            attachment_context = router.context or None
            if redacts and attachment_context is not None:
                attachment_context = scrubbed(attachment_context)
        if content:
            assembled = [
                *(assembled if isinstance(assembled, list) else [assembled]),
                *content,
            ]
        try:
            segment = await self._run(
                prepared,
                user_prompt=assembled,
                # The prompt as it was *given*, not as it was assembled: the files
                # are recorded as rows below, and a surface that prepends its own
                # note passes what the person typed.
                said=prompt if said is None else said,
                attachments=attachments or (),
                attachment_context=attachment_context,
                message_history=message_history,
                deferred_tool_results=None,
                steers=steering.transcript if steering is not None else None,
                on_run_open=on_run_open,
                check_model_request=check_model_request,
                on_segment=on_segment,
                stream=stream,
            )
        except Exception as exc:
            # Failed SQL can expire the row and leave the transaction unusable.
            # Preserve the database error (including pool exhaustion's 503)
            # without loading attributes from that failed transaction.
            if not reports_failure or isinstance(exc, (AppException, SQLAlchemyError)):
                raise
            raise failed_run_error(prepared.run, exc) from exc
        if generated_files is not None:
            generated_files.update(segment.generated_files)
        if outbound is not None:
            outbound.extend(prepared.outbound)
        if outbound_refused is not None:
            outbound_refused.extend(prepared.outbound_refused)
        # Handed back the same way as the files: a surface that can draw a chart
        # needs what the turn called, and reading it off the row afterwards is
        # not open to a channel run, which writes no messages (#205).
        if tool_calls is not None:
            tool_calls.extend(segment.tool_calls)
        if structured is not None and segment.structured is not None:
            structured.append(segment.structured)
        return segment.output, segment.run

    async def parked_calls(
        self, ctx: Principal, run: AgentRun, *, for_decision: bool = False
    ) -> list[ParkedCall]:
        """What this run is waiting on a decision for, right now.

        Read back off the row rather than returned from the run that parked it,
        because the caller that needs it is the *resume*: a continuation runs the
        agent, and the agent can reach a second gated call and park again. A client
        told only `status` was handed "still awaiting approval" and nothing to
        approve, so the run could not be finished from the surface that started it -
        the continuation runs over HTTP rather than the socket a conversation
        streams, so there is no frame carrying the new calls either.

        `tool_call_id` comes from the run's own paused state, which maps approval id
        to the call it parked; the approval row does not carry one. Null where a run
        was parked before that map was stored, which is a step a surface cannot mark
        rather than a call it cannot decide.

        Each row says whether this caller may decide and approve it, and whose
        answer it waits for when only one person's will do. Read `for_decision` -
        the rows offered to be decided, apart from the run that produced them - it
        needs `approvals:decide`, the run's own person signed in as themselves, or a
        member of the room the run answers in (#3902): everybody there reads the
        agent's answer, so they read what it waits on, without the means to decide.

        Raises:
            AuthorizationError: Read `for_decision` by a caller who is none of these.
        """
        if (
            for_decision
            and not PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)
            and not answers_for(ctx, run.user_id)
            and not (
                run.conversation_id is not None
                and await RoomService(self.db).has_member(
                    ctx.organization_id, run.conversation_id, ctx.subject_id
                )
            )
        ):
            raise AuthorizationError(
                message="Reading what a run waits on needs approvals:decide",
                details={"permission": Perm.APPROVALS_DECIDE.value},
            )
        if run.status != RunStatus.AWAITING_APPROVAL.value or await room_input_hidden(
            self.db, ctx, run
        ):
            return []
        approvals = await agent_run_repo.list_approvals_for_run(
            self.db, run_id=run.id, organization_id=ctx.organization_id
        )
        state = run.paused_state or {}
        by_approval = state.get("tool_call_ids", {}) if isinstance(state, dict) else {}
        reader = ApprovalService(self.db)
        # Read once, and only when a call waits for the run's own person by name.
        waits_for: ChatPerson | None = None
        parked: list[ParkedCall] = []
        for approval in approvals:
            if approval.status != ApprovalStatus.PENDING.value:
                continue
            # The same withholding the approvals queue applies: this route is
            # reachable with the run's id by anybody who may read the queue.
            hidden = await reader.hidden_fields(ctx, approval)
            tool_args, context = withhold(
                hidden, tool_args=approval.tool_args or {}, context=approval.context
            )
            if not described_for(ctx, run.user_id, platform_call=approval.platform_call):
                context = None
            only_theirs = run.user_id is not None and runs_as_its_person(
                always_asks=approval.always_asks, platform_call=approval.platform_call
            )
            if only_theirs and waits_for is None and run.user_id is not None:
                person = await user_repo.get_by_id(self.db, run.user_id)
                waits_for = None if person is None else ChatPerson.of(person)
            parked.append(
                ParkedCall(
                    id=approval.id,
                    tool_call_id=by_approval.get(str(approval.id)),
                    tool_name=approval.tool_id,
                    subagent_name=approval.subagent_name,
                    subagent_agent_id=approval.subagent_agent_id,
                    can_remember=ApprovalService.can_remember_in_run(ctx, run)
                    and approval.subagent_name is None
                    and not approval.always_asks,
                    tool_args=tool_args,
                    capability_tool_id=approval.capability_tool_id,
                    context=context,
                    account=approval.account,
                    content_hidden=bool(hidden),
                    always_asks=approval.always_asks,
                    platform_call=approval.platform_call,
                    may_decide=may_decide(
                        ctx,
                        always_asks=approval.always_asks,
                        platform_call=approval.platform_call,
                        person_may_answer=approval.person_may_answer,
                        person_id=run.user_id,
                    ),
                    may_approve=may_approve(
                        ctx,
                        tool_id=approval.tool_id,
                        always_asks=approval.always_asks,
                        platform_call=approval.platform_call,
                        person_may_answer=approval.person_may_answer,
                        person_id=run.user_id,
                        content_hidden=bool(hidden),
                    ),
                    waits_for=waits_for if only_theirs else None,
                )
            )
        return parked

    @asynccontextmanager
    async def _resume_stream(
        self, prepared: PreparedRun, *, live_surface: LiveRunSurface | None = None
    ) -> AsyncGenerator[RunFrames | None]:
        """Publish web continuations through the same trace as socket turns.

        The initiating surface owns the final result. Room subscribers can watch
        progress immediately and reattach after navigation; ending the trace only
        after `_run` settles makes their transcript refresh read committed rows.
        """
        from app.services import chat_room, live_turn
        from app.services.run_stream import RunFrames

        run = prepared.run
        if run.surface != RunSurface.WEB.value or run.conversation_id is None:
            yield None
            return
        conversation_id = str(run.conversation_id)
        reply = (
            await ConversationService(self.db).thread_quote(run.conversation_id, run.id)
            if run.was_in_room is True
            else None
        )
        # HTTP continuations have no socket sink, but still belong to the run's starter.
        # In a room they are the room's: any member may stop them, as any turn there.
        owner = (
            live_turn.TurnOwner(
                run.organization_id, None if run.was_in_room is True else run.user_id
            )
            if run.user_id is not None
            else None
        )
        if owner is not None:
            turn = await live_turn.begin(conversation_id, owner=owner)
        else:
            turn = await live_turn.begin(conversation_id)
        if turn is None and live_surface is None:
            yield None
            return

        async def emit(kind: str, payload: dict[str, Any]) -> None:
            if live_surface is not None:
                await live_surface.emit(kind, payload)
            if turn is not None:
                await live_turn.publish(turn, kind, payload)

        # A continuation the server runs after a web chat decision has no response
        # to carry its delegations' outcomes, so the trace is the only place a
        # waiting delegation panel can learn that its delegate finished.
        async def narrate(event: SubagentEvent) -> None:
            await emit(event.kind, event.model_dump(mode="json"))

        prepared.built.deps.subagent_events = narrate

        interrupted = False
        try:
            await emit(
                "background_task_turn",
                {
                    "conversation_id": conversation_id,
                    "agent_id": str(run.agent_id),
                    "resumed_run_id": str(run.id),
                    **(
                        {"reply_to": reply.model_dump(mode="json") if reply else None}
                        if run.was_in_room is True
                        else {}
                    ),
                },
            )
            if run.user_id is not None:
                await chat_room.turn_begun(conversation_id, run.user_id)
            # Deferred tools run before the next model request. Open their bubble
            # now so their results do not disappear before `model_request_start`.
            await emit("model_request_start", {})
            yield RunFrames(emit=emit)
        except asyncio.CancelledError:
            interrupted = True
            raise
        finally:
            if turn is not None:
                status = None if interrupted else run.status
                if interrupted and owner is not None:
                    try:
                        async with get_db_context() as db:
                            saved = await agent_run_repo.get_run(
                                db, run.id, organization_id=run.organization_id
                            )
                            if saved is not None:
                                status = saved.status
                    except Exception:
                        logger.exception("Could not confirm cancellation of chat run %s", run.id)
                if status == RunStatus.CANCELLED.value:
                    await live_turn.end(turn, run_id=str(run.id), stopped=True)
                elif status in (
                    RunStatus.COMPLETED.value,
                    RunStatus.FAILED.value,
                    RunStatus.BUDGET_EXCEEDED.value,
                    RunStatus.GUARDRAIL_BLOCKED.value,
                    RunStatus.LOOP_STOPPED.value,
                ):
                    await live_turn.end(turn, run_id=str(run.id))
                elif not interrupted and status in (
                    RunStatus.AWAITING_ANSWER.value,
                    RunStatus.AWAITING_APPROVAL.value,
                ):
                    await live_turn.end(turn, parked=True)
                else:
                    await live_turn.end(turn)

    async def resume(
        self,
        ctx: Principal,
        run_id: UUID,
        *,
        answers: Mapping[str, object] | None = None,
        run_limit_usd: Decimal | None = None,
        on_segment: Callable[[RunSegment], Awaitable[None]] | None = None,
        on_run_open: Callable[[AgentRun], Awaitable[None]] | None = None,
        check_model_request: Callable[[AsyncSession], Awaitable[None]] | None = None,
        live_surface: LiveRunSurface | None = None,
    ) -> RunSegment:
        """Continue a parked run now that its tool calls have been decided.

        `run_limit_usd` can only tighten the parked lifetime ceiling. A workflow
        continuation passes the agent's prior spend plus its new remaining allowance.

        `answers` is what a run parked on `ask_user` questions continues with: each
        parked question's tool result, keyed by its call (#2064). A run waiting on
        an answer is refused without one for every question. A workflow's stored
        results are used when `answers` is omitted. A run that parked on
        an approval in the same step answers its questions as declined.

        Runs the *version the run was parked on*, not whatever is published now:
        the stored conversation was produced by that spec, and continuing it
        under a different one would answer a question nobody asked.

        `live_surface` supplies trusted socket channels only for a web run
        continued by its owner. Without it, the continuation has no live person
        to answer delegates. The caller owns socket authentication and access
        to the conversation; the runner retains the shared trace and accounting.

        A run parked *inside a delegation* is continued the same way one level
        further in: the delegate's own conversation and the verdicts on the calls it
        stopped on go into the stash, the replayed `task` call finds them there, and
        the delegate carries on from where it was rather than starting again. That
        is the only shape in which the person's decision applies to the call they
        were shown - the parent parks on `task`, so a re-run delegation would be
        handed an approval naming a tool call it never asks about, and the model
        would be free to call something else.

        A continuation that cannot be built leaves the run parked. The version's
        spec is fetched and assembled *before* the row leaves the queue, so a
        secret deleted since the park, a removed model profile or a capability
        dropped in a deploy refuses this attempt rather than the run: the
        decision stands, and resuming works again once the spec does.

        Returns:
            The continuation as a :class:`RunSegment` - what it answered, the row,
            and **what it called on the way there**. The last of those is the only
            record a caller gets: the continuation runs over HTTP rather than the
            socket a conversation streams, so nothing announces its tool calls, and
            a surface handed just the answer drew a turn in which approving a call
            was followed by a second approval request for work it could not show.

        Raises:
            NotFoundError: If the run is not in this organization.
            BadRequestError: If the run is not parked, has no stored state, or
                still has a decision outstanding. All three mean the caller is
                about to replay something it should not. Also if the spec it was
                parked on can no longer be built - see above.
        """
        run = await agent_run_repo.claim_parked_run(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        # The park wrote `ended_at`; resuming clears it, so read it while the claim holds it.
        parked_at = run.ended_at or run.updated_at or run.created_at
        if live_surface is not None and (
            run.surface != RunSurface.WEB.value
            or run.user_id != ctx.user_id
            or ctx.api_key_id is not None
        ):
            raise AuthorizationError(message="Continue this web run from its owner's chat session")
        if run.status not in (RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value):
            raise BadRequestError(
                message="This run is not waiting for approval",
                details={"run_id": str(run_id), "status": run.status},
            )
        if run.paused_state is None:
            raise BadRequestError(
                message="This run was parked without the state needed to continue it",
                details={"run_id": str(run_id)},
            )
        if ctx.api_key_id is not None and started_by_a_person(run):
            raise AuthorizationError(
                message="A run a person started is continued from a session, not with an API key",
                details={"run_id": str(run_id)},
            )
        state = PausedRunState.model_validate(run.paused_state)
        if state.admitted_as.approval_mode is ApprovalMode.APPROVE_EVERYTHING:
            if not answers_for(ctx, run.user_id):
                raise AuthorizationError(
                    message="Only the person who approved this run can resume it."
                )
            await self._allowed_approval_mode(
                ctx, state.admitted_as.approval_mode, surface=RunSurface(run.surface)
            )
        if state.delegations and "project_delegation_pinned" not in state.model_fields_set:
            raise BadRequestError(
                message="This delegated run paused before workspace target pinning was available. Start a new turn instead of replaying its pending tools.",
                details={"run_id": str(run_id), "code": "DELEGATED_WORKSPACE_UNVERIFIED"},
            )
        if state.history_provenance is None and state.messages:
            raise BadRequestError(
                message="This run paused before model destination verification was available. Start a new turn.",
                details={"run_id": str(run_id), "code": "HISTORY_DESTINATION_UNVERIFIED"},
            )
        can_ask = state.admitted_as.can_ask_questions or (
            "can_ask_questions" not in state.admitted_as.model_fields_set
            and run.surface == RunSurface.WEB.value
            and run.conversation_id is not None
            and run.user_id is not None
            and not state.admitted_as.public_origin
        )
        if live_surface is not None and (
            not can_ask
            or state.admitted_as.public_origin
            or state.admitted_as.subject_is_publisher_fallback
        ):
            raise AuthorizationError(
                message="This run was not admitted with a live question channel"
            )
        ceiling = state.run_limit_usd
        if run_limit_usd is not None:
            ceiling = run_limit_usd if ceiling is None else min(ceiling, run_limit_usd)

        if (
            state.question_results
            and answers is not None
            and dict(answers) != state.question_results
        ):
            raise BadRequestError(
                message="These questions already have accepted answers",
                details={"run_id": run_id},
            )
        given = state.question_results if answers is None else answers
        if run.status == RunStatus.AWAITING_ANSWER.value and any(
            question not in given for question in state.questions
        ):
            raise BadRequestError(
                message="This run is waiting for an answer from the person it asked",
                details={"run_id": str(run_id)},
            )

        decided, plan = await self._decisions(ctx, run=run, state=state)
        for question in state.questions:
            plan.results.calls[question] = given.get(question, DECLINED)

        agent, spec = await self._parked_spec(ctx, run)
        asked_by = (
            await self._ask_all_owner(ctx, run, agent=agent, spec=spec)
            if state.admitted_as.approval_mode is ApprovalMode.ASK_ALL
            else None
        )
        # The continuation traces where the original did: the environment that
        # routed the run still owns its observability.
        spec = await self._with_environment_observability(
            ctx, spec, environment_id=run.environment_id
        )
        # The binding that admitted the run enriches its spec two ways `prepare`
        # does: the platform's own formatting prompt and the `channel_tools`
        # capability. A continuation that skipped them would answer a channel
        # approval without channel tools and formatted for the wrong platform
        # (#513 was S14 - "an approval is answered in the thread that asked for
        # it"). The exposure id is stamped on the row, so it can be reloaded and
        # the same helpers run. The destination was captured server-side when
        # parked; restore its directory without storing a bot credential.
        exposure = (
            await agent_exposure_repo.get(
                self.db, run.exposure_id, organization_id=ctx.organization_id
            )
            if run.exposure_id is not None
            else None
        )
        directory = await restore_directory(
            self.db,
            organization_id=ctx.organization_id,
            surface=run.surface,
            exposure=exposure,
            destination=state.channel_destination,
        )
        spec = await _with_exposure_prompt(spec, exposure)
        spec = _with_channel_tools(spec, exposure)
        if state.output_schema is not None:
            spec = spec.model_copy(update={"output_schema": state.output_schema})
        polling = RoomPollTool() if run.was_in_room is True else None
        prepared = await self._assemble(
            ctx,
            agent=agent,
            spec=spec,
            existing_run=run,
            surface=RunSurface(run.surface),
            conversation_id=run.conversation_id,
            user_name=None,
            # The terms the run was admitted on, restored rather than re-derived.
            # `agent_runs` records the surface and the caller, so a resume that
            # inferred these got the strictest approval mode wrong on the one
            # path where somebody had said no (#1326), and read a direct message
            # as a channel (#1343).
            approval_mode=state.admitted_as.approval_mode,
            asked_by=asked_by,
            local=state.admitted_as.local,
            project_execution_target=state.admitted_as.project_execution_target,
            model_profile_id=state.admitted_as.model_profile_id,
            expected_history_provenance=state.history_provenance,
            # Older pauses only have the run owner or, for a deleted session
            # owner, the saved audience. Never substitute the approver.
            restored_provenance_user_id=(
                state.admitted_as.provenance_user_id
                or run.user_id
                or state.admitted_as.audience_user_id
            ),
            acts_for_sender=state.admitted_as.acts_for_sender and run.user_id is not None,
            personal_mcp_key_id=state.admitted_as.personal_mcp_key_id,
            # Whose run this is, not who is resuming it. An approver is allowed
            # to release somebody else's parked run; they are not the account it
            # speaks through - for personal MCP or for the run's audience.
            owner_user_id=run.user_id,
            restored_audience=RunAudience(
                user_id=state.admitted_as.audience_user_id,
                room_key=state.admitted_as.audience_room_key,
                writes_memory=state.admitted_as.audience_writes_memory,
                searches_conversations=state.admitted_as.audience_searches_conversations,
                browses_signed_in=state.admitted_as.audience_browses_signed_in,
            ),
            # The run's own terms, not the approver's context: whether user_id was
            # a publisher stand-in is gone with the request that carried it, so a
            # resume would otherwise lend the publisher's MCP to a guest (#1469).
            restored_publisher_fallback=state.admitted_as.subject_is_publisher_fallback,
            restored_runs_as_agent=state.admitted_as.runs_as_agent,
            # Who supplied the input is gone with the request too; without it a
            # member approving an outsider's parked run would become its person.
            # A schedule-surface row parked before the key existed cannot say
            # whether a delivery fired it, so it fails closed: public, no person.
            public_origin=state.admitted_as.public_origin
            or (
                "public_origin" not in state.admitted_as.model_fields_set
                and RunSurface(run.surface) is RunSurface.SCHEDULE
            ),
            quotes_others=state.admitted_as.quotes_others,
            impersonated=state.admitted_as.impersonated,
            extra_toolsets=None if polling is None else [polling.toolset()],
            exposure=exposure,
            channel_file_attempts=state.channel_file_attempts,
            restored_channel_context=state.channel_context,
            restored_channel_authors=state.channel_authors,
            channel_directory=directory,
            channel_key=(
                None
                if state.channel_destination is None
                else channel_key(state.channel_destination.platform_chat_id)
            ),
            decided=decided,
            resuming=plan.delegations,
            discovered_delegates=state.discovered_delegates,
            mirage_authorities=state.mirage_authorities,
            already_spent=plan.spent,
            already_started=plan.started,
            already_continuing=plan.continuing,
            carded_continuations=plan.carded,
            already_stopped_plans=state.stopped_plans,
            # The specialists each level kept before it parked, rebuilt into that
            # level's fresh registry before the replay so `task` reaches them again.
            # `None` is the run's own agent, off the flat state list; a nested
            # delegate's come from its `DelegationFrame`, keyed by its `task` call
            # (agenticos#254). One map, so `_assemble` seeds every level in one pass.
            specialists={
                None: [
                    RegisteredSpecialist(
                        name=frame.name,
                        description=frame.description,
                        instructions=frame.instructions,
                        model=frame.model,
                    )
                    for frame in state.dynamic_specialists
                ],
                **plan.specialists,
            },
            # The planning checklist the run parked with, re-seeded into a fresh
            # store so the resumed turn sees the steps it left rather than starting
            # the plan over. `plan` here is the delegation resume plan; this is the
            # planning capability's, off `PausedRunState.plan`.
            plan_items=state.plan,
            run_limit_usd=ceiling,
        )
        if prepared.project_workspace is not None:
            prepared.project_workspace.restore(
                state.selected_project_id,
                state.selected_project_generation,
                state.selected_execution_target,
                state.project_context_observed,
                delegation_context_pinned=state.project_delegation_pinned,
                require_fresh_reads=True,
            )
        prepared.room_poll = polling
        prepared.output_schema = state.output_schema
        prepared.run_limit_usd = ceiling
        for entry in _spend_already_booked(
            run, parked_at=parked_at, unpriced_usage_is_off_cap=state.unpriced_usage_is_off_cap
        ):
            prepared.built.ledger.book(entry)
        # What the run made before parking is still its own: the starting image a
        # parked `generate_video` names was drawn earlier in this same run.
        prepared.admitted_as.conversation_task_id = state.admitted_as.conversation_task_id
        prepared.built.deps.conversation_task_id = state.admitted_as.conversation_task_id
        prepared.built.deps.generated_files.update(state.generated_files)
        prepared.built.deps.carried_counts = state.run_counts
        prepared.built.deps.code_continuations.checkpoints.update(state.code_checkpoints)
        prepared.built.deps.code_continuations.native_tools = _native_approval_tools(state)
        if can_ask:
            prepared.built.deps.ask_questions = park_the_question
            prepared.built.deps.parks_questions = True
        if live_surface is not None:
            prepared.built.deps.ask_user = (
                clearing(live_surface.ask_user)
                if prepared.built.deps.redacts_question_secrets
                else live_surface.ask_user
            )
            prepared.built.deps.ask_questions = live_surface.ask_questions
            prepared.built.deps.runtime_questions = live_surface.runtime_questions
            prepared.built.deps.parks_questions = False
        prepared.built.deps.shows_drafts = _draws_drafts(run, state)

        # Out of the queue once the build has succeeded, and before anything is
        # replayed. Two different things keep two different resumes out, which is
        # why this line sits between the build and the run rather than at either
        # end:
        #
        # A resume arriving *while this one is still building* waits at
        # `claim_parked_run` - the row lock is held until `_run` commits, which
        # it does before anything is replayed - and then reads the status
        # written here, so building first widens no window. A resume arriving
        # *after that commit* has no lock to wait on, and what refuses it is
        # finding the run no longer parked; so the status has to change before
        # the tool call is replayed, not after.
        #
        # It is written last because a build refuses for reasons that have
        # nothing to do with this run: a secret a binding names deleted since the
        # park, a model profile removed, a capability dropped in a deploy, an
        # MCP connection unshared. Flipping the row first left every one of those
        # with a run stuck in `running`, which `claim_parked_run` never hands out
        # again - a decision a person made, recorded against work that cannot
        # continue. Nothing above has touched the row, so the run is still parked
        # and still resumable, and no failure path can commit a status that was
        # never written.
        refusal = await self._routine_budget_spent(run)

        async def opened(child: AgentRun) -> None:
            if refusal is not None:
                raise refusal
            if on_run_open is not None:
                await on_run_open(child)

        await agent_run_repo.mark_running(self.db, run=run)
        # Committed with the status by `_run`, before the model is called: the
        # continuation may still fail, and the answers must not fail with it.
        await self._record_answers(
            run, {question: plan.results.calls[question] for question in state.questions}
        )

        try:
            async with self._resume_stream(prepared, live_surface=live_surface) as frames:
                segment = await self._run(
                    prepared,
                    # A resume continues the approved call without another user turn.
                    user_prompt=None,
                    said=None,
                    message_history=ModelHistory(
                        ModelMessagesTypeAdapter.validate_python(state.messages),
                        revision=state.guardrail_revision,
                        frontier=state.history_frontier,
                    ),
                    deferred_tool_results=plan.results,
                    on_segment=on_segment,
                    on_run_open=opened,
                    check_model_request=check_model_request,
                    stream=frames.drive if frames is not None else None,
                    traceparent=state.traceparent,
                )
                if await self._settle_unrun_approvals(run, plan.results):
                    await self.db.commit()
                if frames is not None and segment.message_id is not None:
                    await frames.emit(
                        "message_saved",
                        {
                            "conversation_id": str(run.conversation_id),
                            "message_id": str(segment.message_id),
                            "run_id": str(run.id),
                            "run_status": run.status,
                        },
                    )
                return segment
        except asyncio.CancelledError:
            # Cancellation may arrive while the trace opens, before `_run`
            # takes responsibility for terminal accounting and workspace cleanup.
            if run.status == RunStatus.RUNNING.value:
                await self.finish(
                    prepared, status=RunStatus.CANCELLED, paused_state=None, capture_trace=False
                )
                await self.db.commit()
            if await self._settle_unrun_approvals(run, plan.results):
                await self.db.commit()
            raise
        except Exception as exc:
            if await self._settle_unrun_approvals(run, plan.results):
                await self.db.commit()
            # The continuation raised. `_run` has recorded the run terminal and
            # committed before re-raising, so this re-raise carries the failure to
            # the caller rather than swallowing it - but it also carries the
            # recorded status, which the raising path used to throw away. The resume
            # answer is where a web-chat surface learns a delegate's outcome (the
            # continuation ran over HTTP, not the socket the conversation streams);
            # without the status the surface leaves an `awaiting_approval` panel
            # waiting on a decision already spent, and the run cannot be resumed
            # again because it is now terminal (agenticos#262). A build refusal
            # raised *before* `_run` leaves the run parked and is retryable, so it
            # is deliberately outside this `try` - it must keep surfacing as itself.
            # `CancelledError` is a `BaseException` and not caught: over HTTP it
            # means the request itself went away, so there is nobody to hand a
            # status to, and catching it would break the cancellation it signals.
            # The reason too, where the run recorded one: it is our own sentence
            # (`run_failure_summary`), and without it the chat said the run had
            # failed and nothing about why - a provider out of credit read the
            # same as a crash.
            raise RunExecutionError(
                message=(
                    f"{RunExecutionError.message}: {run.error}"
                    if run.error
                    else RunExecutionError.message
                ),
                details={"run_id": str(run.id), "status": run.status},
            ) from exc

    async def _may_stop_parked(self, ctx: Principal, run: AgentRun) -> bool:
        """A decider may stop someone else's run only while its input is visible."""
        if run.user_id == ctx.user_id:
            return True
        return (
            run.status in (RunStatus.AWAITING_APPROVAL.value, RunStatus.CANCELLED.value)
            and PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)
            and not await room_input_hidden(self.db, ctx, run)
        )

    async def can_stop_parked(self, ctx: Principal, run_id: UUID) -> bool:
        """Whether this session may stop a parked run, without exposing its data."""
        if ctx.api_key_id is not None or ctx.user_id is None:
            return False
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        return (
            run is not None
            and run.status in (RunStatus.AWAITING_ANSWER.value, RunStatus.AWAITING_APPROVAL.value)
            and await self._may_stop_parked(ctx, run)
        )

    async def cancel_parked(self, ctx: Principal, run_id: UUID) -> str | None:
        """Stop a parked run without executing its continuation or losing its spend.

        The person who started it may stop it. An approval decider may also stop
        a run waiting on approval. Keys cannot use this console operation.
        The same row lock as resume serializes stopping against a continuation;
        a second stop is idempotent, while a run already resumed is refused.
        """
        if ctx.api_key_id is not None or ctx.user_id is None:
            raise AuthorizationError(
                message="Stop this run from a signed-in session", details={"run_id": run_id}
            )
        run = await agent_run_repo.claim_parked_run(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": run_id})
        if not await self._may_stop_parked(ctx, run):
            raise AuthorizationError(
                message="You do not have permission to stop this run",
                details={"run_id": run_id},
            )
        if run.status == RunStatus.CANCELLED.value:
            return None
        if run.status not in (RunStatus.AWAITING_ANSWER.value, RunStatus.AWAITING_APPROVAL.value):
            raise BadRequestError(
                message="This run is not waiting for a response",
                details={"run_id": run_id, "status": run.status},
            )
        # Read before `_stop_parked` clears the state it lives in. Settled before it
        # too: the audit lock it takes must come last, and a settle never waits.
        destination = chat_destination(run)
        # A run whose chat was already told it could not continue is not told again.
        told = run.chat_notice_sent_at is not None
        if destination is not None:
            await channel_prompt_repo.settle_open(self.db, run_id=run.id, by="stopped")
        result = await self._stop_parked(run, actor_user_id=ctx.subject_id)
        if run.surface == RunSurface.WORKFLOW.value:
            # Wake in a fresh transaction: workflow locks must precede agent locks.
            from app.services.workflow_execution.approval_wake import wake_after_approval_decision

            spawn_after_commit(
                self.db,
                wake_after_approval_decision(run.id, organization_id=run.organization_id),
                name="workflow-agent-stop-wake",
            )
        if destination is not None and not told:
            await queue_notices(
                self.db,
                [
                    ChatNotice(
                        run.organization_id,
                        run.id,
                        destination,
                        notice_for_the_run(run, STOPPED_NOTICE),
                    )
                ],
            )
        return result

    async def stop_parked_for_workflow(
        self,
        run_ids: Sequence[UUID],
        *,
        organization_id: UUID,
        reason: str = "Stopped: its workflow run ended",
    ) -> list[ParkedStop]:
        """Stop the parked runs workflow steps wait on, because that workflow run ended.

        No person and no permission check: the workflow run's own end is the reason.
        A run that is not parked any more - resumed, ended, or gone - is left alone.

        Row work only: the runs are claimed in id order, so two workflow runs ending
        together lock the same rows in the same order, and nothing here takes the
        audit chain lock, which must come after every row lock
        (`app.core.audit.record_audit`). The caller finishes its own row work, then
        passes what this returns to `record_parked_stops`.
        """
        stops: list[ParkedStop] = []
        for run_id in sorted(set(run_ids)):
            run = await agent_run_repo.claim_parked_run(
                self.db, run_id, organization_id=organization_id
            )
            if run is None or run.status not in (
                RunStatus.AWAITING_ANSWER.value,
                RunStatus.AWAITING_APPROVAL.value,
            ):
                continue
            previous_status = await self._close_parked(run, actor_user_id=None, reason=reason)
            stops.append(ParkedStop(run.id, run.organization_id, previous_status))
        return stops

    async def record_parked_stops(self, stops: Sequence[ParkedStop]) -> None:
        """Audit the runs `stop_parked_for_workflow` stopped, after every row lock."""
        for stop in stops:
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=stop.organization_id,
                action="run.cancelled",
                target_type="agent_run",
                target_id=str(stop.run_id),
                details={"previous_status": stop.previous_status, "by": "workflow_run"},
            )

    async def _stop_parked(self, run: AgentRun, *, actor_user_id: UUID) -> str:
        """Stop a parked run on a person's request: close it, then audit who did it."""
        previous_status = await self._close_parked(run, actor_user_id=actor_user_id)
        await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            organization_id=run.organization_id,
            action="run.cancelled",
            target_type="agent_run",
            target_id=str(run.id),
            details={"previous_status": previous_status},
        )
        return STOPPED_TOOL_RESULT

    async def _close_parked(
        self,
        run: AgentRun,
        *,
        actor_user_id: UUID | None,
        reason: str = "Stopped: its workflow run ended",
    ) -> str:
        """Close a parked run the caller has locked and checked, keeping its spend.

        Returns the status it was parked in. Writes no audit entry: see
        `stop_parked_for_workflow`.
        """
        previous_status = run.status
        state = (
            PausedRunState.model_validate(run.paused_state)
            if run.paused_state is not None
            else None
        )
        at = datetime.now(UTC)
        frames = [] if state is None else list(state.delegations)
        for frame in frames:
            frames.extend(frame.delegations)
        calls = [] if state is None else [*state.questions, *state.tool_call_ids.values()]
        calls.extend(frame.tool_call_id for frame in frames)
        await self._cancel_delegations(run, frames, at=at)
        if state is not None and state.plan and run.conversation_id is not None:
            await ConversationService(self.db).keep_plan(run.conversation_id, put_down(state.plan))
        await self.transcript.record(
            run,
            prompt=None,
            answer="",
            settled=dict.fromkeys(calls, STOPPED_TOOL_RESULT),
        )
        await agent_run_repo.expire_pending_approvals(self.db, run_id=run.id, decided_at=at)
        await agent_run_repo.finish_run(
            self.db,
            run=run,
            status=RunStatus.CANCELLED.value,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            cost_usd=run.cost_usd,
            cost_is_partial=run.cost_is_partial,
            ended_at=at,
            error="Stopped by user" if actor_user_id is not None else reason,
            paused_state=None,
        )
        if run.routine_kind == "trigger" and run.routine_origin_id is not None:
            from app.services.routine_delivery import RoutineDeliveryService

            await RoutineDeliveryService(self.db).queue(run, answer="")
        return previous_status

    async def _cancel_delegations(
        self, run: AgentRun, frames: Sequence[DelegationFrame], *, at: datetime
    ) -> None:
        """Attribute the spend already incurred by suspended published delegates.

        Inline specialists bill to their published ancestor. Deleted delegates
        retain their cost on the parent, as in the ordinary terminal write.
        No model is built: provider attribution was not kept in a parked frame.
        """
        named = {frame.agent_id for frame in frames if frame.agent_id is not None}
        if not named:
            return
        present = await agent_repo.existing_ids_locked(
            self.db, named, organization_id=run.organization_id
        )
        for frame in frames:
            if (
                frame.agent_id is None
                or frame.agent_id not in present
                or frame.agent_version_id is None
            ):
                continue
            legacy = "billed_cost_usd" not in frame.model_fields_set
            await agent_run_repo.record_delegated_run(
                self.db,
                run_id=uuid4(),
                organization_id=run.organization_id,
                agent_id=frame.agent_id,
                agent_version_id=frame.agent_version_id,
                parent_run_id=run.id,
                subagent_task_id=frame.task_id,
                user_id=run.user_id,
                initiated_by_publisher_fallback=run.initiated_by_publisher_fallback,
                workflow_started_by_person=run.workflow_started_by_person,
                is_test=run.is_test,
                runs_as_agent=run.runs_as_agent,
                channel_identity_id=run.channel_identity_id,
                conversation_id=run.conversation_id,
                exposure_id=run.exposure_id,
                surface=run.surface,
                model_label=None,
                provider=None,
                secret_id=None,
                status=RunStatus.CANCELLED.value,
                input_tokens=frame.input_tokens if legacy else frame.billed_input_tokens,
                output_tokens=frame.output_tokens if legacy else frame.billed_output_tokens,
                cache_read_tokens=frame.billed_cache_read_tokens,
                cache_write_tokens=frame.billed_cache_write_tokens,
                cost_usd=frame.cost_usd if legacy else frame.billed_cost_usd,
                cost_is_partial=frame.cost_is_partial if legacy else frame.billed_cost_is_partial,
                started_at=frame.started_at or at,
                ended_at=at,
                error="Stopped by user",
            )

    async def answer(
        self,
        ctx: Principal,
        run_id: UUID,
        responses: Mapping[str, list[Any]],
        *,
        on_segment: Callable[[RunSegment], Awaitable[None]] | None = None,
        live_surface: LiveRunSurface | None = None,
    ) -> RunSegment:
        """Answer the questions a run parked on, and continue it (#2064).

        `responses` holds, per parked call, the answers the question card sends - a
        list parallel to the questions, read as leniently as a live card's answers
        are. Only the person the run ran as may answer: the questions were put to
        them, and an answer is words in their mouth. A question left out is
        answered as declined, which the model is told and carries on from.

        Raises:
            NotFoundError: If the run is not in this organization.
            AuthorizationError: If the caller is not the person it asked, or is
                their organization key without `agents:run`.
            BadRequestError: If the run is not waiting for an answer, or an
                answer names a question it did not ask. Workflow-owned runs must
                accept answers through their workflow rather than execute inline.
        """
        run = await self.get_run(ctx, run_id)
        if run.surface == RunSurface.WORKFLOW.value:
            raise BadRequestError(
                message="Answer this run through its workflow",
                details={"run_id": run_id},
            )
        results = self._question_results(
            ctx, run, responses, redacts=await run_redacts_question_secrets(self.db, run)
        )
        return await self.resume(
            ctx, run_id, answers=results, on_segment=on_segment, live_surface=live_surface
        )

    async def accept_answers(
        self,
        ctx: Principal,
        run_id: UUID,
        responses: Mapping[str, list[dict[str, JsonValue]]],
    ) -> AgentRun:
        """Save answers without running a model; the owning workflow queues its continuation.

        The workflow takes its own locks first, then this method claims the agent
        row. An identical retry is idempotent while the continuation is queued;
        accepted answers cannot be replaced, and stale question ids are refused.
        """
        run = await agent_run_repo.claim_parked_run(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": run_id})
        results = self._question_results(
            ctx, run, responses, redacts=await run_redacts_question_secrets(self.db, run)
        )
        state = PausedRunState.model_validate(run.paused_state)
        if state.question_results:
            if state.question_results != results:
                raise BadRequestError(
                    message="These questions already have accepted answers",
                    details={"run_id": run_id},
                )
            return run
        state.question_results = results
        kept = await agent_run_repo.keep_paused_state(
            self.db, run=run, paused_state=state.model_dump(mode="json")
        )
        await self._record_answers(run, results)
        return kept

    async def _settle_unrun_approvals(self, run: AgentRun, results: DeferredToolResults) -> bool:
        """Close the approved calls a continuation ended without running.

        A parked call's step is written `awaiting_approval` and closed by the
        continuation's transcript once the call runs. A continuation that failed,
        was cancelled or stopped before reaching it left the step waiting on a
        decision already made, on a run that can never be resumed again. Once the
        run has ended, each such step is closed as not run. Answers whether any was.
        """
        if run.status in _NOT_ENDED:
            return False
        closed = False
        completed_at = datetime.now(UTC)
        for tool_call_id in results.approvals:
            row = await conversation_repo.get_open_tool_call_in_run(
                self.db, run_id=run.id, tool_call_id=tool_call_id
            )
            if row is None or row.status != RunStatus.AWAITING_APPROVAL.value:
                continue
            await conversation_repo.complete_tool_call(
                self.db,
                db_tool_call=row,
                result=f"Not run: the run ended ({run.status}) before this approved call ran.",
                completed_at=completed_at,
                success=False,
            )
            closed = True
        return closed

    async def _record_answers(self, run: AgentRun, results: Mapping[str, object]) -> None:
        """Close each answered question's stored step with the answer it was given (#3694).

        The step was written open when the run parked, and used to be closed only
        by the continuation's transcript - so a continuation that failed, hit its
        step limit or was never picked up left answers the person had given
        recorded nowhere, and the next turn asked for them again. Written with
        the acceptance instead, it is the person's answer whatever the run does
        next; the transcript's own settle then finds nothing open and skips it.
        """
        completed_at = datetime.now(UTC)
        for tool_call_id, result in results.items():
            row = await conversation_repo.get_open_tool_call_in_run(
                self.db, run_id=run.id, tool_call_id=tool_call_id
            )
            if row is not None:
                await conversation_repo.complete_tool_call(
                    self.db,
                    db_tool_call=row,
                    result=tool_result_text(result),
                    completed_at=completed_at,
                )

    @staticmethod
    def _question_results(
        ctx: Principal,
        run: AgentRun,
        responses: Mapping[str, Sequence[object]],
        *,
        redacts: bool = False,
    ) -> dict[str, dict[str, list[str]] | str]:
        """Validate the answerer's authority and normalize the current question results.

        `redacts` clears secrets from a typed answer, as the run's guardrail asks.
        """
        run_id = run.id
        if run.status != RunStatus.AWAITING_ANSWER.value or run.paused_state is None:
            raise BadRequestError(
                message="This run is not waiting for an answer",
                details={"run_id": str(run_id), "status": run.status},
            )
        if run.user_id != ctx.user_id:
            raise AuthorizationError(message="Only the person it asked can answer this question")
        if ctx.api_key_id is not None and started_by_a_person(run):
            raise AuthorizationError(
                message="A run a person started is answered from a session, not with an API key",
                details={"run_id": str(run_id)},
            )
        if not _key_may_continue(ctx, run):
            raise AuthorizationError(
                message="Answering a run continues it, and this key may not run agents",
                details={"scope": Perm.AGENTS_RUN.value},
            )
        state = PausedRunState.model_validate(run.paused_state)
        unknown = sorted(set(responses) - set(state.questions))
        if unknown:
            raise BadRequestError(
                message="An answer names a question this run did not ask",
                details={"tool_call_ids": unknown},
            )
        asked = {
            tool_call_id: question_request(call)
            for tool_call_id, call in _question_calls(state).items()
        }
        results: dict[str, dict[str, list[str]] | str] = {}
        for tool_call_id in state.questions:
            if tool_call_id not in responses:
                results[tool_call_id] = DECLINED
                continue
            response = answers_to_response(asked[tool_call_id], list(responses[tool_call_id]))
            result = ask_user_result(
                asked[tool_call_id], cleared_response(response) if redacts else response
            )
            # Durable question state holds normalized answers. User-channel
            # notes are outside this API's answer contract.
            results[tool_call_id] = _QUESTION_RESULT.validate_python(
                result.return_value if isinstance(result, ToolReturn) else result
            )
        return results

    async def parked_questions(self, ctx: Principal, run: AgentRun) -> list[ParkedQuestion]:
        """The questions this run is waiting on the caller to answer, right now.

        Only for the person it asked - to anybody else a run waiting on somebody's
        answer has nothing to offer them - and empty for a run not waiting at all.
        """
        if (
            run.status != RunStatus.AWAITING_ANSWER.value
            or run.paused_state is None
            or run.user_id != ctx.user_id
            or not _key_may_continue(ctx, run)
            or await room_input_hidden(self.db, ctx, run)
        ):
            return []
        state = PausedRunState.model_validate(run.paused_state)
        if state.question_results:
            return []
        return [
            ParkedQuestion(
                tool_call_id=tool_call_id,
                questions=[
                    QuestionItem.model_validate(item)
                    for item in wire_questions(question_request(call))
                ],
            )
            for tool_call_id, call in _question_calls(state).items()
        ]

    async def _decisions(
        self, ctx: Principal, *, run: AgentRun, state: PausedRunState
    ) -> tuple[dict[str, ApprovalDecision], _ResumePlan]:
        """The verdicts on this run's parked calls, and where each one has to arrive.

        Two products, because a run's parked calls do not all belong to the same
        agent. The verdicts are flat and keyed by tool call - every approval gate in
        the tree reads the one channel, and a tool call id is unique to the agent
        that made it - while the *replay* is per agent: Pydantic AI refuses a resume
        whose results name a call the replayed response does not contain, so a
        delegate's parked call handed to the parent's replay fails the whole
        continuation. That is what a run parked inside a delegate used to do.

        Raises:
            BadRequestError: If any of them is still pending. Resuming with a
                decision outstanding would drop that call silently.
            AuthorizationError: If an approved platform call that always asks is
                among them and the caller is not the person the run acts for, signed
                in as themselves: the continuation would replay it on that person's
                authority.
        """
        approvals = await agent_run_repo.list_approvals_for_run(
            self.db, run_id=run.id, organization_id=ctx.organization_id
        )
        undecided = [a for a in approvals if a.status == ApprovalStatus.PENDING.value]
        if undecided:
            raise BadRequestError(
                message=f"{len(undecided)} tool call(s) on this run are still awaiting a decision",
                details={"run_id": str(run.id), "pending": [str(a.id) for a in undecided]},
            )

        decided: dict[str, ApprovalDecision] = {}
        approved_args: dict[str, dict[str, Any]] = {}
        for approval in approvals:
            tool_call_id = state.tool_call_ids.get(str(approval.id))
            if tool_call_id is None:
                # Decided during an earlier park of the same run and already
                # replayed. Answering it again would repeat the side effect.
                continue
            if (
                approval.status == ApprovalStatus.APPROVED.value
                and runs_as_its_person(
                    always_asks=approval.always_asks, platform_call=approval.platform_call
                )
                and not answers_for(ctx, run.user_id)
            ):
                raise AuthorizationError(
                    message=(
                        "Only the person this run acts for may continue it past an "
                        "approved platform call"
                    ),
                    details={"run_id": run.id, "approval_id": approval.id},
                )
            decided[tool_call_id] = (
                ApprovalGranted(
                    tool_args=approval.tool_args,
                    decided_by=approval.decided_by_user_id,
                    on_card=True,
                )
                if approval.status == ApprovalStatus.APPROVED.value
                else ApprovalRejected(note=approval.note, on_card=True)
            )
            # "Approved" here means "let this call reach the tool pipeline", not
            # "do it": the gate is the only place allowed to decide that, and it
            # reads the verdict above. Denying here instead would give refusals
            # two sources of truth.
            approved_args[tool_call_id] = approval.tool_args
        plan = _resume_plan(state, approved_args)
        # A delegate numbers its calls separately, so a row is this continuation's
        # only when the same level asked it, named the way the row names its asker.
        asked_by = {frame.task_id: frame.subagent for frame in state.delegations}
        level = {
            call: None if parent is None else asked_by.get(parent, "")
            for call, parent in plan.continuing.items()
        }
        carded = frozenset(
            approval.tool_call_id
            for approval in approvals
            if approval.decided_via == ApprovalDecidedVia.CLICK.value
            and approval.capability_tool_id == "task"
            and approval.tool_call_id in level
            and approval.subagent_name == level[approval.tool_call_id]
        )
        return decided, replace(plan, carded=carded)

    async def _test_connections(
        self, ctx: Principal, *, environment_id: UUID | None
    ) -> _TestConnections:
        """The overrides of the environment this run names.

        None for a run naming no environment: that is the default environment,
        which the environment service refuses overrides on - production keeps
        the connections its spec binds.
        """
        if environment_id is None:
            return _TestConnections()
        rows = await agent_environment_repo.list_connections(
            self.db, environment_ids=[environment_id], organization_id=ctx.organization_id
        )
        return _TestConnections(
            mcp={row.production_id: row.test_id for row in rows if row.kind == ConnectionKind.MCP},
            secrets={
                row.production_id: row.test_id for row in rows if row.kind == ConnectionKind.SECRET
            },
        )

    async def _with_environment_observability(
        self, ctx: Principal, spec: AgentSpec, *, environment_id: UUID | None
    ) -> AgentSpec:
        """The spec, with the environment's tracing choices folded in.

        An environment can point its runs at their own Logfire project - the
        client's production traces in the client's project, dev noise in the
        operator's. The token and service name fall through to the spec's own
        block field by field; the Logfire environment tag is always the
        environment's *name*, never configured separately, so the tag and the
        environment cannot disagree. A run with no token from either source
        stays untraced rather than tagged into nowhere.
        """
        if environment_id is None:
            return spec
        environment = await agent_environment_repo.get(
            self.db, environment_id, organization_id=ctx.organization_id
        )
        if environment is None:
            return spec
        base = spec.observability
        token_secret_id = environment.logfire_token_secret_id or (
            base.token_secret_id if base else None
        )
        if token_secret_id is None:
            return spec
        merged = ObservabilitySpec(
            token_secret_id=token_secret_id,
            service_name=environment.service_name or (base.service_name if base else None),
            # Only the agent's own token has corresponding project slugs.
            organization=base.organization
            if base and environment.logfire_token_secret_id is None
            else None,
            project=base.project if base and environment.logfire_token_secret_id is None else None,
            environment=environment.name,
            content=base.content if base else "full",
        )
        return spec.model_copy(update={"observability": merged})

    async def _routine_budget_spent(self, run: AgentRun) -> RoutineBudgetSpent | None:
        """The refusal for a parked fire whose routine has spent its month, or `None`.

        The month is the one the run started in, as the routine's spend is
        counted, and this run's own spend so far is part of it.
        """
        if run.routine_kind != "trigger" or run.routine_origin_id is None:
            return None
        trigger = await agent_trigger_repo.get(
            self.db, run.routine_origin_id, organization_id=run.organization_id
        )
        if trigger is None or trigger.monthly_budget_usd is None:
            return None
        since, until = budget_window(run.started_at)
        spent = (
            await agent_run_repo.spend_by_trigger_since(
                self.db, trigger_ids=[trigger.id], since=since, until=until
            )
        ).get(trigger.id, Decimal(0))
        if spent < trigger.monthly_budget_usd:
            return None
        return RoutineBudgetSpent(limit_usd=trigger.monthly_budget_usd, spent_usd=spent)

    async def _with_current_budget(
        self, agent: Agent, spec: AgentSpec, *, version_id: UUID | None
    ) -> AgentSpec:
        """`spec` held to the monthly cap of the agent's current published version.

        A pinned version - a routine's, an environment's, a workflow step's, a
        parked run's - decides how the agent behaves, not what it may spend, so a
        limit published since binds every version that runs. An agent never
        published keeps its own spec's cap: a draft under test has nothing else.
        """
        current = agent.current_version_id
        if current is None or current == version_id:
            return spec
        cap = (await agent_repo.published_budget_caps(self.db, version_ids=[current])).get(current)
        budget = None if cap is None else BudgetSpec(monthly_usd=cap)
        if budget == spec.budget:
            return spec
        return spec.model_copy(update={"budget": budget})

    async def _parked_spec(self, ctx: Principal, run: AgentRun) -> tuple[Agent, AgentSpec]:
        """The agent and the exact spec version this run was executing.

        Raises:
            BadRequestError: If the version is gone. A run cannot be continued
                on a guess about what it was running.
        """
        agent = await self.registry.get(ctx, run.agent_id, perm=Perm.AGENTS_RUN)
        await self.registry.refuse_a_switched_off_assistant(agent.id)
        if run.test_spec is not None:
            # A draft under test continues on the copy it started with, not on
            # whatever the draft has become since (#2074).
            return agent, AgentSpec.model_validate(run.test_spec)
        version = (
            None
            if run.agent_version_id is None
            else await agent_repo.get_version(
                self.db, run.agent_version_id, organization_id=ctx.organization_id
            )
        )
        if version is None:
            raise BadRequestError(
                message="The agent version this run was parked on no longer exists",
                details={"run_id": str(run.id)},
            )
        return agent, AgentSpec.model_validate(version.spec)

    @staticmethod
    async def _answer(
        prepared: PreparedRun,
        *,
        user_prompt: str | list[Any] | None,
        message_history: Sequence[ModelMessage] | None,
        deferred_tool_results: DeferredToolResults | None,
        stream: RunStream | None,
    ) -> AgentRunResult[Any]:
        """One turn, streamed if the surface can show one arriving.

        Both halves settle through the same `_run` around this call - the same
        usage, the same budget stop, the same transcript row - so a channel that
        watches an answer being written is metered identically to an HTTP caller
        that waits for it. The alternative was a second copy of the settle path,
        which is how the streaming chat came to bill nothing for a year
        (agenticos#16).

        Deferred results are passed into either execution path, so approving a
        call does not turn a previously streaming conversation into a silent wait.
        """
        if stream is None:
            return await prepared.execute(
                user_prompt,
                message_history=message_history,
                deferred_tool_results=deferred_tool_results,
            )
        async with prepared.iterate(
            user_prompt,
            message_history=message_history,
            deferred_tool_results=deferred_tool_results,
        ) as agent_run:
            await stream(agent_run)
        return _outcome(agent_run)

    async def _run(
        self,
        prepared: PreparedRun,
        *,
        user_prompt: str | list[Any] | None,
        said: str | None,
        attachments: Sequence[ChatFile] = (),
        attachment_context: str | None = None,
        steers: dict[str | None, list[str]] | None = None,
        message_history: Sequence[ModelMessage] | None,
        deferred_tool_results: DeferredToolResults | None,
        stream: RunStream | None = None,
        on_run_open: Callable[[AgentRun], Awaitable[None]] | None = None,
        check_model_request: Callable[[AsyncSession], Awaitable[None]] | None = None,
        on_segment: Callable[[RunSegment], Awaitable[None]] | None = None,
        traceparent: str | None = None,
    ) -> RunSegment:
        """Execute the agent and account for it, however it ends.

        `user_prompt` is what the model is given and `said` is what the person
        wrote, which are not the same string on any surface that assembles one:
        `AttachmentRouter` appends a briefing about each file, and an embedded
        widget prepends the operator's placement note. Recording the assembled
        version put the model's own briefing in the transcript as the user's words.
        `said` is `None` on a resume, where nothing new was said at all.

        The one place a run is executed, so a parked call, a budget stop, a
        cancellation and a crash are all recorded the same way whether the run is
        new or resumed.

        **It is also where the transcript is written, for the same reason.** Every
        surface that does not stream reaches this method, and every one of them
        used to be responsible for recording what the run said: the embedded
        widget, a channel mention, the HTTP API and every resumed run recorded
        nothing at all, so an organization was billed for answers no row
        described. A thing four surfaces have to remember is a thing the fifth
        will not. The streaming chat does not come through here and keeps writing
        its own, because it has events to attach and a socket to answer on.

        **A cancellation is one of those endings, and it needs both halves.**
        `asyncio.CancelledError` is a `BaseException`, so it reaches neither
        handler below on its own: the status stayed at its initial `FAILED` with
        no error text, which sends an operator filtering run history for problems
        through runs that were working correctly and were stopped - exactly what
        `BUDGET_EXCEEDED` was given its own status to avoid. And the commit is not
        optional either. `get_db_session` commits on a clean exit, and a
        propagating `BaseException` is not one, so the terminal write was rolled
        back and the row stayed `RUNNING` for ever - taking the delegation rows
        :meth:`finish` queues with it, which is how a delegate that spent real
        money came to be recorded nowhere. Committing here is what makes the row
        survive; re-raising is what lets whoever cancelled see it happen.

        **And the transaction ends before the model is asked anything.** Each
        half of the opening commit is load-bearing: the run row becomes visible
        to every other session while the run executes, and the pooled connection
        goes back to the pool for the seconds-to-minutes the model takes,
        instead of sitting `idle in transaction` holding a row lock - fifteen
        concurrent runs used to be the entire pool (#12). On a resume it is also
        what makes `mark_running` durable: a crash mid-replay leaves the run
        `running` rather than parked with its approval still marked approved,
        which a second resume would replay - re-sending whatever the approved
        call already sent (#3). `ChatAgentRunner.run`, the one surface not
        routed through here, sets the same boundary.
        """
        from app.services.conversation_tasks import ConversationTaskStopped, task_execution
        from app.services.workflow_execution.agent_stop import run_stoppable

        status = RunStatus.FAILED
        error: str | None = None
        output = ""
        structured: dict[str, Any] | None = None
        paused: PausedRunState | None = None
        partial_reason: PartialReason | None = None
        budget_scope: BudgetScope | None = None
        budget: BudgetExceeded | None = None
        called: list[RecordedToolCall] = []
        settled: dict[str, str] = {}
        settled_apps: dict[str, McpAppRecord] = {}
        history_snapshot: list[dict[str, Any]] | None = None
        message_id: UUID | None = None
        # True once this run reaches a terminal state here rather than unwinding -
        # a completion, a park, or a caught budget/guardrail stop. It is what the
        # terminal write below reads to decide whether a persistence failure
        # should surface or be logged under the exception already propagating out
        # of this run (#235). `sys.exc_info()` cannot answer that: it also reports
        # a caller's handled exception when `execute` is awaited from inside one.
        finished_cleanly = False
        terminal_owned = True
        # The opening commit: the row is visible mid-run and no connection is
        # held across the model call - the docstring carries the whole of it
        # (#12, #3).
        input_edge = input_screen_for(prepared.spec)
        model_content = (
            None if said is None else screened_copy(said, attachment_context, input_edge)
        )
        with run_span(prepared.run.id, prepared.built.agent.instrument, traceparent=traceparent):
            try:
                message_history = await ConversationService(self.db).history_for_provenance(
                    message_history, prepared.history_provenance
                )
                message_history = screen_history(message_history, input_edge)
                prepared.model_context_check = model_context_check(
                    prepared.run.conversation_id, message_history, check_model_request
                )
                if isinstance(message_history, ModelHistory):
                    await check_history_snapshot(
                        self.db, prepared.run.conversation_id, message_history
                    )
                if on_run_open is not None:
                    await on_run_open(prepared.run)
                await self.db.commit()
                await change_feed.publish_run(
                    prepared.run, "created" if deferred_tool_results is None else "updated"
                )
                # Stamped alive while the model works, so a process dying under it
                # is noticed in minutes (`app.services.run_heartbeat`).
                async with (
                    run_heartbeat(prepared.run.id),
                    task_execution(
                        prepared.admitted_as.conversation_task_id,
                        prepared.run.organization_id,
                        prepared.run.id,
                    ),
                ):
                    # Only the agent's own loop is what a workflow stop cancels, so
                    # everything below still settles the run (#4519).
                    result = await run_stoppable(
                        prepared.run.id,
                        partial(
                            self._answer,
                            prepared,
                            user_prompt=user_prompt,
                            message_history=message_history,
                            deferred_tool_results=deferred_tool_results,
                            stream=stream,
                        ),
                    )
                # `new_messages`, not `all_messages`: a resumed run is handed
                # everything up to the park as history, and the wider list would
                # write the first attempt's calls again under the same run.
                if (
                    not isinstance(result.output, DeferredToolRequests)
                    and not prepared.shared_history
                ):
                    # A room or edit-shared chat may expose the visible answer, but
                    # its next author must not inherit this person's private tool data.
                    # Offloaded before it is stored, if the agent asked for it. The
                    # chat runner does the same with the same helper: hooking one of
                    # the two gave the capability to the WebSocket chat and to
                    # nothing else (#55).
                    history_snapshot = bounded_stored_history(
                        await offloaded_history(
                            prepared.built.capabilities,
                            dump_messages(
                                without_standing_instructions(
                                    result.all_messages(), channel_authors=prepared.channel_authors
                                )
                            ),
                        )
                    )
                new_messages = run_messages(result)
                called = tool_calls_in(
                    new_messages,
                    identities=prepared.built.deps.tool_identities,
                    definitions=prepared.built.deps.tool_definitions,
                    scripts=prepared.built.deps.code_continuations.script_calls,
                    omitted_scripts=prepared.built.deps.code_continuations.omitted_script_calls,
                )
                # And what the *inherited* calls returned. On a resume the approved
                # call was made by the previous execution, so only its return is new -
                # `tool_calls_in` has nothing to hang it on and drops it, which left
                # the one call a person reviewed as the one call with no recorded
                # output anywhere (agenticos#506).
                settled = settled_calls_in(new_messages)
                settled_apps = settled_apps_in(new_messages)
                status, output, structured, paused = _classify_output(
                    result,
                    parked=prepared.checkpointed_approvals(),
                    history_revision=message_history.revision
                    if isinstance(message_history, ModelHistory)
                    else None,
                    history_frontier=message_history.frontier
                    if isinstance(message_history, ModelHistory)
                    else None,
                    history_provenance=prepared.history_provenance,
                    live=prepared.stash.live,
                )
                if status is RunStatus.COMPLETED:
                    partial_reason = _partial_reason(result, prepared.stash.live)
                if paused is not None:
                    paused.tool_identities = {
                        call.tool_call_id: ToolIdentity(
                            call.tool_id, call.presentation_kind, call.ui_visibility
                        )
                        for call in called
                    }
                    logger.info(
                        "Run %s parked on %d approval(s)",
                        prepared.run.id,
                        len(paused.tool_call_ids),
                    )
                finished_cleanly = True
            except ChannelTurnStopped as exc:
                if exc.reason == "lease_lost":
                    terminal_owned = False
                    raise asyncio.CancelledError("Channel execution lease lost") from exc
                status = RunStatus.CANCELLED
                error = str(exc)
                finished_cleanly = True
            except ConversationTaskStopped:
                status = RunStatus.CANCELLED
                error = "This background topic is no longer active."
                finished_cleanly = True
            except RunStopped as exc:
                status = RunStatus.CANCELLED
                error = str(exc)
                if exc.abandoned:
                    # What the task left behind may still spend is never booked.
                    prepared.built.ledger.book(_unknown_spend(prepared.built.model_label))
                finished_cleanly = True
            except asyncio.CancelledError as exc:
                # The caller went away, or a delegation this run sits under was
                # stopped. Cancelled is not failed, and the tokens spent up to here
                # were still spent.
                status = RunStatus.CANCELLED
                if isinstance(exc, RunAbandoned):
                    prepared.built.ledger.book(_unknown_spend(prepared.built.model_label))
                logger.info("Run %s cancelled", prepared.run.id)
                raise
            except BudgetExceeded as exc:
                # Not a malfunction - the platform working. Recorded separately so
                # an operator filtering for problems does not wade through it.
                status = RunStatus.BUDGET_EXCEEDED
                error = str(exc)
                budget_scope = exc.scope
                budget = exc
                logger.info("Run %s stopped by budget: %s", prepared.run.id, exc)
                finished_cleanly = True
            except GuardrailBlocked as exc:
                # A refusal, not a malfunction - its own status for the same reason
                # `BUDGET_EXCEEDED` is. The message names the edge and the refusal, not
                # the content that tripped it, so it is safe to store on the row.
                status = RunStatus.GUARDRAIL_BLOCKED
                error = str(exc)
                logger.info("Run %s blocked by a %s guardrail", prepared.run.id, exc.edge)
                finished_cleanly = True
            except ToolLoopStopped as exc:
                # The guard warned the model and it looped again - the platform
                # stopping a run that was spending for nothing, not a malfunction.
                status = RunStatus.LOOP_STOPPED
                error = str(exc)
                logger.info("Run %s stopped for looping: %s", prepared.run.id, exc)
                finished_cleanly = True
            except Exception as exc:
                error = run_failure_summary(exc)
                logger.exception("Agent run %s failed", prepared.run.id)
                raise
            finally:
                # None of this terminal-persistence sequence may replace the
                # exception that ended the run. A `stop` cancels the turn, and any of
                # these writes raising - a serialization failure, a constraint the
                # delegation savepoints did not catch, a connection dropped mid-turn -
                # would otherwise surface as a failed turn instead of a cancelled one
                # (#235); the commit is only the last of them, and `finish`/`record`
                # hit the same connection first. If the run ended cleanly there is
                # nothing else wrong, so a persistence failure does surface. Committed
                # here rather than left to the session context: that exit rolls back
                # on any exception and is skipped entirely by a cancellation, so a run
                # that failed, was stopped or ran out of budget would otherwise vanish
                # from the history somebody opens.
                if not terminal_owned:
                    await self.db.rollback()
                else:
                    try:
                        await self.finish(
                            prepared,
                            status=status,
                            error=error,
                            paused_state=paused,
                            budget_scope=budget_scope,
                            budget=budget,
                            partial_reason=partial_reason,
                        )
                        if prepared.run.status == RunStatus.FAILED.value:
                            status = RunStatus.FAILED
                            paused = None
                        # So a run that failed, parked or was stopped still says what was
                        # asked and what it managed to do.
                        message_id = await self.transcript.record(
                            prepared.run,
                            prompt=said,
                            model_content=model_content,
                            answer=output,
                            attachments=attachments,
                            steers=None if status is RunStatus.GUARDRAIL_BLOCKED else steers,
                            # Replayed after the prompt on every later turn, where the input
                            # edge no longer looks: a refused turn keeps none of it (#2578).
                            attachment_context=(
                                None
                                if status is RunStatus.GUARDRAIL_BLOCKED
                                else attachment_context
                            ),
                            tool_calls=called,
                            settled=settled,
                            settled_apps=settled_apps,
                            scripts=prepared.built.deps.code_continuations.script_calls,
                            omitted_scripts=prepared.built.deps.code_continuations.omitted_script_calls,
                            # So the step the run stopped on reads "awaiting approval" when
                            # the conversation is read back, not as a call that ran (#601).
                            parked=frozenset(paused.tool_call_ids.values())
                            if paused
                            else frozenset(),
                            question_tool_call_ids=paused.questions if paused else (),
                            model_label=prepared.built.model_label,
                            mcp_origins=prepared.mcp_origins,
                            draft_tools=draft_tool_names(prepared.spec),
                            impersonated=prepared.built.deps.impersonated,
                            # A visitor's run is known by its publisher fallback; one
                            # with nobody behind it otherwise had an outsider's input.
                            public_origin=prepared.built.deps.run_person is None
                            and not prepared.run.initiated_by_publisher_fallback,
                            # The last request's own size, for the anchor a replayed history
                            # is measured against - see `build_message_history`.
                            context_used_tokens=prepared.built.context.latest,
                        )
                        polling = prepared.room_poll
                        if message_id is not None and polling is not None and polling.asked:
                            await RoomActivityService(self.db).attach_poll(
                                message_id, polling.asked, asked_by=prepared.run.user_id
                            )
                        # After the rows, because what is stored beside a summary is how
                        # far it reaches: recorded before them it would stop short of this
                        # turn and replay it twice. A channel thread is long-lived and
                        # never rolls over, so without this every message past the window
                        # buys its own summary of a history one turn longer (#49).
                        if prepared.run.conversation_id is not None:
                            conversations = ConversationService(self.db)
                            if history_snapshot is not None and message_id is not None:
                                await conversations.keep_summary(
                                    prepared.run.conversation_id,
                                    history_snapshot,
                                    expected_revision=message_history.revision
                                    if isinstance(message_history, ModelHistory)
                                    else None,
                                    expected_frontier=message_history.frontier
                                    if isinstance(message_history, ModelHistory)
                                    else None,
                                    through_message_id=str(message_id),
                                    provenance=prepared.history_provenance,
                                )
                            # On every turn, not only a summarising one: it is what the
                            # *next* turn needs before it has a response of its own.
                            if prepared.built.context.overhead is not None:
                                await conversations.keep_overhead(
                                    prepared.run.conversation_id, prepared.built.context.overhead
                                )
                            # How far the reminder cadence advanced this turn, so the next
                            # one resumes it. Only when the counter has moved off zero,
                            # which it does exactly when a reminders capability ran this
                            # turn or a previous one recorded it - so an agent that has
                            # none never writes an empty blob, and `keep_reminder_state`
                            # skips a value unchanged since it was seeded.
                            if prepared.built.reminder_state.request_count:
                                await conversations.keep_reminder_state(
                                    prepared.run.conversation_id,
                                    prepared.built.reminder_state.snapshot(),
                                )
                            await self.keep_plan(prepared, status=status)
                        if deferred_tool_results is not None:
                            from app.services.routine_delivery import RoutineDeliveryService

                            await RoutineDeliveryService(self.db).queue(prepared.run, answer=output)

                        # Persist required handback in the same transaction as this segment,
                        # including failures and cancellations. Delivery never replays tools.
                        if on_segment is not None:
                            await on_segment(
                                RunSegment(
                                    output=output,
                                    channel_destination=prepared.channel_destination,
                                    run=prepared.run,
                                    tool_calls=called,
                                    settled=settled,
                                    settled_visibility=_settled_visibility(
                                        settled, prepared.built.deps.tool_identities
                                    ),
                                    structured=structured,
                                    delegations=tuple(prepared.delegations),
                                    generated_files=frozenset(prepared.built.deps.generated_files),
                                    outbound=tuple(prepared.outbound),
                                )
                            )
                        await self.db.commit()
                        await change_feed.publish_run(prepared.run, "updated")
                    except Exception:
                        if finished_cleanly:
                            raise
                        logger.exception(
                            "Could not persist the terminal state of run %s", prepared.run.id
                        )

            return RunSegment(
                output=output,
                channel_destination=prepared.channel_destination,
                run=prepared.run,
                tool_calls=called,
                settled=settled,
                settled_visibility=_settled_visibility(
                    settled, prepared.built.deps.tool_identities
                ),
                structured=structured,
                delegations=tuple(prepared.delegations),
                generated_files=frozenset(prepared.built.deps.generated_files),
                message_id=message_id,
                outbound=tuple(prepared.outbound),
            )

    async def run_chat_askers(
        self, ctx: Principal, run_ids: Sequence[UUID]
    ) -> dict[UUID, ChatAskerRead]:
        """The channel account that asked, without attributing it to the publisher."""
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Insufficient permissions", details={"required": [Perm.RUNS_VIEW.value]}
            )
        found = await agent_run_repo.run_chat_askers(
            self.db, organization_id=ctx.organization_id, run_ids=run_ids
        )
        return {run_id: ChatAskerRead.model_validate(asker) for run_id, asker in found.items()}

    async def list_runs(
        self,
        ctx: Principal,
        *,
        agent_id: UUID | None = None,
        parent_run_id: UUID | None = None,
        include_delegations: bool = False,
        filters: RunFilters | None = None,
        order_by: RunOrder = RunOrder.STARTED_AT,
        descending: bool = True,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[AgentRun], int]:
        """Runs for the organization, newest first, optionally for one agent.

        Scoped to the caller's organization here rather than in the route, so
        run history is read through the same tenant boundary the rest of this
        service enforces - there is no second place a listing could widen.

        Top-level runs only by default: a delegated row and a run somebody
        started are never summed down one column, because a parent's cost
        already contains its children's. `parent_run_id` lists one run's own
        delegations; `include_delegations` keeps them in an agent's own history.

        `filters` is the caller's narrowing, and the tenant clause is applied
        here regardless of it: a filter can only ever shrink what this returns,
        never reach outside the organization.

        `filters.statuses` narrows to a set of outcomes and composes with all
        three. The route validates the words against `RunStatus` before they
        reach here, so an unknown one is refused by name rather than becoming a
        filter that silently matches nothing. It travels *inside* `RunFilters`
        rather than beside it, because `conditions()` is what the page query and
        the count query share - a status clause applied on its own is the one way
        those two could come to describe different rows.
        """
        return await agent_run_repo.list_runs(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            parent_run_id=parent_run_id,
            include_delegations=include_delegations,
            filters=filters,
            order_by=order_by,
            descending=descending,
            skip=skip,
            limit=limit,
        )

    async def background_left_out(
        self,
        ctx: Principal,
        *,
        agent_id: UUID | None = None,
        parent_run_id: UUID | None = None,
        include_delegations: bool = False,
        filters: RunFilters,
    ) -> RunsLeftOut:
        """What a list that leaves platform work out does not show, asked the same way."""
        return await agent_run_repo.background_left_out(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            parent_run_id=parent_run_id,
            include_delegations=include_delegations,
            filters=filters,
        )

    async def down_rated_run_ids(self, ctx: Principal, run_ids: Sequence[UUID]) -> set[UUID]:
        """Which of these runs an assistant answer was rated down on.

        The marker run history draws its 👎 from, computed for a whole page at
        once and again for a single run read - the same answer either way.
        Scoped to the caller's organization, like every read in this service, so
        the marker cannot be a place a listing widens past its tenant boundary.
        """
        return await agent_run_repo.down_rated_run_ids(
            self.db, organization_id=ctx.organization_id, run_ids=run_ids
        )

    async def origins(self, ctx: Principal, run_ids: Sequence[UUID]) -> dict[UUID, RunOriginRead]:
        """Which of these runs a platform agent made, and what each worked on.

        Read under the same `runs:view` the rows are: the names and ids only say
        where the work is, and each of those pages checks its own access.
        """
        found = await agent_run_repo.run_origins(
            self.db, organization_id=ctx.organization_id, run_ids=run_ids
        )
        return {
            run_id: RunOriginRead(
                kind=_ORIGIN_KINDS[origin.kind],
                agent_name=origin.agent_name,
                agent_id=origin.agent_id,
                improvement_id=origin.improvement_id,
                topic_id=origin.topic_id,
                knowledge_base_id=origin.knowledge_base_id,
                dataset_id=origin.dataset_id,
            )
            for run_id, origin in found.items()
        }

    async def previews(
        self, ctx: Principal, run_ids: Sequence[UUID], *, questions: Mapping[UUID, str]
    ) -> dict[UUID, str]:
        """What each of these runs was asked, as a list shows it beside the run.

        `questions` holds what is already known for some of them - an eval case's
        question, for a run that answered or graded one. The rest show the first
        user turn they recorded - the transcript's own text, read under the
        `runs:view` the transcript is. A run that kept no conversation has none,
        except a watch's check: it shows what the watch looks for, to a reader who
        may view its agent's configuration, as the check's own record does.
        The listing is scoped to the organization. A preview of a room message
        also requires current membership, just like its transcript.
        """
        unknown = [run_id for run_id in run_ids if run_id not in questions]
        turns = await conversation_repo.first_user_turns(
            self.db,
            unknown,
            chars=_PREVIEW_CHARS * 4,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
        )
        checks = await watch_repo.checked_for(
            self.db, unknown, organization_id=ctx.organization_id, reader_id=ctx.user_id
        )
        # A workflow's own agent answers to the workflow, which the shared check below
        # does not ask, so its checks stay without words.
        readable = await AuthorizationService(self.db).accessible_ids(
            ctx,
            Action.AGENTS_CONFIGURATION,
            {check.agent for check in checks if check.agent.workflow_id is None},
        )
        looked_for = {
            check.run_id: check.instructions for check in checks if check.agent.id in readable
        }
        return {
            run_id: _preview(text) for run_id, text in {**looked_for, **turns, **questions}.items()
        }

    async def voice_chains(self, ctx: Principal, run_ids: Sequence[UUID]) -> dict[UUID, VoiceChain]:
        """Each listed call, every connection of it summed - Activity's one row per call (#54).

        Nothing to ask for a page with no calls on it. Scoped to the caller's
        organization like every read here.
        """
        if not run_ids:
            return {}
        return await voice_call_repo.chains_for_runs(
            self.db, list(run_ids), organization_id=ctx.organization_id
        )

    async def get_run(self, ctx: Principal, run_id: UUID) -> AgentRun:
        """One run in the caller's organization.

        A run belonging to another organization reads as absent, not forbidden:
        the repository filters on `organization_id`, so a foreign id returns no
        row and this raises the same `NotFoundError` an unknown id would - a
        tenant cannot tell a neighbour's run from one that never existed.
        """
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        return run

    async def neighbor_run_ids(
        self, ctx: Principal, run: AgentRun
    ) -> tuple[UUID | None, UUID | None]:
        """The runs either side of `run` in its conversation, for the detail view.

        Its conversation, not its agent's history - the repository explains why
        the walk stays inside the thread, and inside the run's own level of it.

        Takes the run rather than an id because every caller has already been
        through :meth:`get_run`, whose organization filter is the authorization -
        the row in hand is proof the caller may ask about its neighbours.
        """
        return await agent_run_repo.neighbor_run_ids(self.db, run)

    async def get_run_transcript(
        self,
        ctx: Principal,
        run_id: UUID,
        *,
        skip: int = 0,
        limit: int = 100,
        whole_conversation: bool = False,
        for_model: bool = False,
    ) -> tuple[AgentRun, list[Message | MessageRead], int]:
        """One run, and the turns it produced - authorized, not owned.

        `whole_conversation` widens the read to every turn of the thread the run
        sits in, for a detail view that shows the run *in context* and scrolls to
        it. That includes turns no run wrote - a message a member appended by
        hand carries `run_id: null` and iterating the thread's runs would never
        reach it. The reach is deliberate: those turns were the run's context,
        so a reviewer of the run must be able to read them, and `runs:view` is
        the wider lens that authorizes it - which is exactly why the whole-thread
        read lives on this route and not on the owner-scoped conversation one.
        Only current members read a room transcript, including turns tagged
        with the run. Other reviewers see no messages or counts in either scope.

        Reading a run is the organization's right rather than its starter's: a
        colleague holding `runs:view` reads a run somebody else began, which is
        the whole reason this is a route of its own and not a filter on the
        conversation endpoint. That endpoint stays scoped to the owner, so
        widening *it* to reach a colleague's run would widen who can read the
        private thread the run sits in.

        The two refusals are ordered so that the first cannot be used to defeat
        the second. Existence is resolved against the organization *before* the
        permission is read, so a run in another tenant reads as absent - the same
        `NotFoundError` an id that never existed raises, down to its `details` -
        rather than as forbidden, which would confirm the id to a stranger. Only
        once the run is known to be the caller's organization's does a missing
        `runs:view` become a 403: a refusal that necessarily tells a member the
        run exists, and only ever reaches a member.

        A run with no conversation has no transcript by construction - the runner
        never writes a turn for one (:meth:`TranscriptService.record` returns at
        once when `conversation_id` is `None`) - so its emptiness is reported
        through `run.conversation_id` being `None`, and the message read is
        skipped rather than run to confirm a certainty.

        `for_model` filters guardrail-refused turns before both pagination and
        counting, refreshing stored rows rather than reusing an earlier view.
        The API additionally removes reply excerpts from its model projection;
        the human transcript retains its complete history by default.

        Returns:
            The run, its turns oldest-first with the calls the reader may see
            (:mod:`app.services.tool_visibility`), and the total number of them -
            the last so a paged read still knows the size of the whole.

        Raises:
            NotFoundError: The run is not in the caller's organization - whether
                it belongs to another tenant or to nobody.
            AuthorizationError: The caller's organization holds the run but the
                caller does not hold `runs:view`.
        """
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Insufficient permissions",
                details={"required": [Perm.RUNS_VIEW.value], "run_id": str(run_id)},
            )
        if run.conversation_id is None or await room_input_hidden(self.db, ctx, run):
            return run, [], 0
        if whole_conversation:
            messages = await conversation_repo.get_messages_by_conversation(
                self.db,
                run.conversation_id,
                skip=skip,
                limit=limit,
                include_tool_calls=True,
                for_model=for_model,
                fresh=for_model,
            )
            total = await conversation_repo.count_messages(
                self.db, run.conversation_id, for_model=for_model
            )
        else:
            messages = await conversation_repo.get_messages_by_run(
                self.db,
                run.id,
                skip=skip,
                limit=limit,
                include_tool_calls=True,
                for_model=for_model,
            )
            total = await conversation_repo.count_messages_by_run(
                self.db, run.id, for_model=for_model
            )
        return run, await ConversationService(self.db).shown_calls(messages, ctx), total

    async def get_run_attachment(self, ctx: Principal, run_id: UUID, file_id: UUID) -> ChatFile:
        """One file that arrived with a turn of this run - authorized as the run is.

        `/files/{id}` is scoped to the uploader, which is the wrong scope for a
        run review: reading a run is the organization's right rather than its
        starter's, so a colleague holding `runs:view` sees the attachment cards on
        somebody else's transcript and every preview answered 404. This route
        replaces ownership with the turn, and grants exactly what the transcript
        already grants - the file has to hang on a message of the run's own
        conversation. For a room, even files attached to the run itself
        require current membership.

        The refusals are ordered as they are wherever a run is read: existence is
        resolved against the caller's organization first, so a run in another
        tenant reads as absent rather than as forbidden, and only a run known to
        be this organization's turns a missing `runs:view` into a 403.

        Raises:
            NotFoundError: The run is not in the caller's organization, the run
                has no conversation, or no turn of that conversation carries this
                file. The last is deliberately the same answer as a file that does
                not exist: this route must not confirm one to a caller who cannot
                read the transcript it hangs on.
            AuthorizationError: The caller's organization holds the run but the
                caller does not hold `runs:view`.
        """
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Insufficient permissions",
                details={"required": [Perm.RUNS_VIEW.value], "run_id": str(run_id)},
            )
        if run.conversation_id is None or await room_input_hidden(self.db, ctx, run):
            file = None
        else:
            file = await chat_file_repo.get_in_conversation(
                self.db, file_id, conversation_id=run.conversation_id
            )
        if file is None:
            raise NotFoundError(message="File not found", details={"file_id": str(file_id)})
        return file

    async def get_run_manifest(self, ctx: Principal, run_id: UUID) -> RunManifest:
        """Recorded model input, with configuration visible only to configuration readers.

        Operational readers keep typed request timings, usage and called tool names.
        Prompts, tool schemas, settings and raw model context require the source
        agent's current configuration authority. Unknown future payload fields are
        not copied into the operational projection.

        The two refusals are ordered as they are everywhere a run is read:
        existence is resolved against the caller's organization *first*, so a run
        in another tenant reads as absent rather than as forbidden, and only a
        run known to be this organization's turns a missing `runs:view` into a
        403.

        A run with no manifest raises rather than answering an empty record. The
        two are different facts - "this run never reached a model" and "this
        build recorded nothing" - and a panel drawn from an empty document says
        the agent was given no tools and no prompt, which of the runs somebody
        opens is the most misleading thing it could say.

        An eval answer and a platform agent's run were sent dataset cases, so a
        reader without view access to every dataset gets their record without
        `messages`, `transcript`, `code_runs` and `reviews`, and a platform agent's
        without its prompt too.

        A run in a room the reader is not in, or an eval of a case from that
        room, exposes only the operational projection. That excludes `messages` and `transcript` as well as code, prompts and reviews.

        Raises:
            NotFoundError: The run is not in the caller's organization, or
                nothing was recorded for it.
            AuthorizationError: The caller's organization holds the run but the
                caller does not hold `runs:view`.
        """
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Insufficient permissions",
                details={"required": [Perm.RUNS_VIEW.value], "run_id": str(run_id)},
            )
        manifest = await run_manifest_repo.get_by_run(self.db, run.id, ctx.organization_id)
        if manifest is None:
            raise NotFoundError(
                message="Nothing was recorded for this run", details={"run_id": str(run_id)}
            )
        agent = await agent_repo.get(self.db, run.agent_id, organization_id=ctx.organization_id)
        configuration_allowed = (
            await self.registry.may_view_configuration(ctx, agent)
            if agent is not None
            else ctx.user_id is not None
            and PrincipalService.scope_for(ctx, Perm.AGENTS_CONFIGURATION) is Scope.ALL
        )
        # Prompts, generated code, nested argument previews and review notes can
        # all quote the room. Keep the same allowlist for future manifest fields.
        if not configuration_allowed or await room_input_hidden(self.db, ctx, run):
            return RunManifest(
                id=manifest.id,
                run_id=manifest.run_id,
                organization_id=manifest.organization_id,
                payload={
                    "configuration_redacted": True,
                    "requests": [
                        ManifestRequest.model_validate(request).model_dump(
                            mode="json",
                            include={
                                "index",
                                "started_at",
                                "duration_ms",
                                "model",
                                "message_count",
                                "input_tokens",
                                "output_tokens",
                                "cache_read_tokens",
                                "cache_write_tokens",
                                "tool_calls",
                                "finish_reason",
                                "failed",
                                "cache",
                                "cache_missed_tokens",
                            },
                        )
                        for request in manifest.payload.get("requests", [])
                    ],
                },
                truncated=manifest.truncated,
                created_at=manifest.created_at,
            )
        hidden = await self._case_text(ctx, run)
        if not hidden:
            return manifest
        return RunManifest(
            id=manifest.id,
            run_id=manifest.run_id,
            organization_id=manifest.organization_id,
            payload={**manifest.payload, **hidden},
            truncated=manifest.truncated,
            created_at=manifest.created_at,
        )

    async def _case_text(self, ctx: Principal, run: AgentRun) -> dict[str, Any]:
        """The parts of this run's record sent from datasets, emptied, for a reader who may
        not view every dataset; nothing when the reader may read them.

        An eval answer was sent a case's question; its prompt is the agent's own. The
        judge, the improver and the other platform agents are sent cases and answers,
        and their prompts carry a dataset's name, guidance and knowledge. A run records
        no dataset, so reading any of it needs view access to every dataset.
        """
        sent: dict[str, Any] = {"messages": [], "transcript": [], "code_runs": [], "reviews": []}
        if PrincipalService.scope_for(ctx, Perm.DATASETS_VIEW) is Scope.ALL:
            return {}
        agent = await agent_repo.get(self.db, run.agent_id, organization_id=ctx.organization_id)
        if agent is None or agent.kind != AgentKind.AGENT.value:
            return {**sent, "instructions": None, "system_prompts": []}
        return sent if run.surface == RunSurface.EVAL.value else {}

    async def transcript_ratings(
        self, ctx: Principal, message_ids: list[UUID]
    ) -> dict[UUID, dict[str, Any]]:
        """Per-turn rating detail for a run transcript, batched.

        The run-detail feedback panel reads three things off each turn, and this
        gathers all three in one query each rather than one per message: a
        transcript is read a page at a time, and a per-row lookup would turn a
        page into a page of round trips.

        - `user_rating` is the reading caller's own thumb - `1`, `-1`, or absent.
          Usually absent here: a transcript is read by whoever holds `runs:view`,
          not by whoever the run ran as. A caller with no user behind it at all (a
          service-to-service key) has no own thumb, so that lookup is skipped
          rather than asked with a null id.
        - `rating_count` is how the organization rated the turn, likes and
          dislikes, which is what lets the panel mark a turn nobody-but-me
          objected to.
        - `rating_comment` is the most recent down rating's comment, or absent.
          The panel shows "what people said was wrong", so an up rating's note is
          not it, and when more than one person objected the latest word is shown.
        - `reactions` are the emoji people put on the turn, grouped as the chat
          shows them. They are not ratings and count for nothing in quality
          numbers; Activity shows them beside the thumbs so a reader sees what
          the people in the chat said about the answer. A reader without
          `members:view` gets every count and no other member's name.

        Every id in `message_ids` gets an entry, so a caller can attach the result
        to each turn without a membership test; a turn nobody rated maps to
        empty answers, which is how a plain turn stays indistinguishable from a
        rated one until somebody actually rated it.
        """
        if not message_ids:
            return {}
        user_ratings = (
            await message_rating_repo.get_user_ratings_for_messages(
                self.db, message_ids=message_ids, user_id=ctx.user_id
            )
            if ctx.user_id is not None
            else {}
        )
        counts = await message_rating_repo.get_rating_counts_for_messages(
            self.db, message_ids=message_ids
        )
        comments = await message_rating_repo.get_down_rating_comments_for_messages(
            self.db, message_ids=message_ids
        )
        reactions = await reactions_by_message(
            self.db,
            message_ids,
            ctx.user_id,
            names_others=PrincipalService.holds(ctx, Perm.MEMBERS_VIEW),
        )
        return {
            message_id: {
                "user_rating": user_ratings.get(message_id),
                "rating_count": counts.get(message_id),
                "rating_comment": comments.get(message_id),
                "reactions": reactions.get(message_id, []),
            }
            for message_id in message_ids
        }

    async def transcript_askers(
        self, ctx: Principal, run: AgentRun, messages: Sequence[Message | MessageRead]
    ) -> dict[UUID, dict[str, Any]]:
        """Who asked each question of a transcript, as the run list's "Asked by" names them,
        and who added to an answer while it was written.

        The account that signed the turn, as the chat shows it. A turn that no
        account signed belongs to whoever its run names: the person it ran as, the
        channel account that asked through the publisher, or a visitor. Where the run
        names nobody, or there is none, the channel account on the turn itself does.

        A signed turn carries its `sender` already, so only the unsigned ones that
        can be named get an entry.

        A reader without `members:view` gets no other member's name: a signed turn
        then gets an entry that takes away its `sender`, and the channel account of
        a member with it. An unsigned turn keeps the account without the id of the
        member who linked it. Their own questions keep all of it. The same holds for
        what somebody added to an answer.
        """
        rows = [m for m in messages if isinstance(m, Message)]
        if run.conversation_id is None or not messages:
            return {}
        # An answer with a hidden call is a copy made before anybody was named on it
        # (`ConversationService.shown_calls`), so its names are read from the stored row.
        copied = {m.id for m in messages if not isinstance(m, Message)}
        stored = (
            list((await conversation_repo.messages_by_id(self.db, copied)).values())
            if copied
            else []
        )
        questions = [m for m in rows if m.role == "user"]
        conversations = ConversationService(self.db)
        await conversations.name_senders([*rows, *stored], run.conversation_id)
        await conversations.attach_authors(questions)
        sees_members = PrincipalService.holds(ctx, Perm.MEMBERS_VIEW)
        named: defaultdict[UUID, dict[str, Any]] = defaultdict(dict)
        for m in [*rows, *stored]:
            added = getattr(m, "steered_by", None)
            if added and (m.id in copied or not sees_members):
                named[m.id]["steered_by"] = (
                    added if sees_members else [by.without_members(ctx.user_id) for by in added]
                )
        if not sees_members:
            for m in questions:
                sender = getattr(m, "sender", None)
                account = getattr(m, "author", None)
                if sender is not None and sender.user_id != ctx.user_id:
                    named[m.id] = {"sender": None, "author": None}
                elif account is not None and account.user_id not in (None, ctx.user_id):
                    named[m.id] = {"author": account.model_copy(update={"user_id": None})}
        unsigned = [
            m
            for m in questions
            if getattr(m, "sender", None) is None and not getattr(m, "sender_gone", False)
        ]
        starters = await agent_run_repo.run_starters(
            self.db,
            organization_id=ctx.organization_id,
            run_ids={m.run_id for m in unsigned if m.run_id is not None},
        )
        accounts = await self.run_chat_askers(
            ctx, [run_id for run_id, starter in starters.items() if starter.for_a_visitor]
        )
        people = await conversation_repo.users_by_id(
            self.db,
            {
                starter.user_id
                for starter in starters.values()
                if starter.user_id is not None
                and not starter.for_a_visitor
                and (sees_members or starter.user_id == ctx.user_id)
            },
        )
        authors = await conversation_repo.authors_of(
            self.db, [m.channel_identity_id for m in unsigned if m.channel_identity_id is not None]
        )
        for message in unsigned:
            starter = None if message.run_id is None else starters[message.run_id]
            author = authors.get(message.channel_identity_id)
            if starter is not None and starter.for_a_visitor:
                account = accounts.get(message.run_id)
                named[message.id] |= {"asked_in_chat": account, "asked_by_visitor": account is None}
            elif starter is not None and starter.user_id is not None:
                if starter.user_id in people:
                    named[message.id] |= {"sender": ChatPerson.of(people[starter.user_id])}
            elif author is not None:
                named[message.id] |= {
                    "asked_in_chat": ChatAskerRead(
                        platform=author.platform, name=agent_run_repo.chat_account_name(author)
                    )
                }
        return named

    async def trace_url(self, ctx: Principal, run: AgentRun) -> str | None:
        """Where this run's trace can be read, if anywhere can.

        `None` on three honest paths, and a client renders no link for any of
        them: the run has no trace id (nothing was tracing), no slugs are
        configured, or the agent redirects its traces to a project whose slugs
        nobody told us. All three are configuration facts. The trace id stays on
        the row regardless, because it is useful to anybody with Logfire access
        even with no URL in the product.

        New runs record the chosen exporter alongside the trace ID. An empty
        string means the destination was unknown. Only legacy rows have NULL.
        Avoid guessing past environment settings for those older traces.

        Offered on the detail read only. Resolving it needs the version's stored
        spec, which is a lookup per row, and a list of fifty runs has no use for
        fifty trace links.

        `ctx` is taken rather than derived from the run because the version lookup
        is tenant-scoped and every read in this service goes through the same
        boundary - a spec fetched by id alone would be one place a listing could
        widen.
        """
        if run.organization_id != ctx.organization_id or run.logfire_trace_id is None:
            return None
        if run.logfire_project_url is not None:
            if not run.logfire_project_url:
                return None
            return f"{run.logfire_project_url}?q=trace_id%3D%27{run.logfire_trace_id}%27"
        if run.environment_id is not None:
            return None
        organization, project = settings.LOGFIRE_ORGANIZATION, settings.LOGFIRE_PROJECT
        observability = _observability_of(run.test_spec) if run.test_spec is not None else None
        if run.agent_version_id is not None:
            version = await agent_repo.get_version(
                self.db, run.agent_version_id, organization_id=ctx.organization_id
            )
            if version is None:
                return None
            observability = _observability_of(version.spec)
        if observability is not None and observability.token_secret_id is not None:
            organization, project = observability.organization, observability.project
        if not organization or not project:
            return None
        return (
            f"{settings.LOGFIRE_BASE_URL.rstrip('/')}/{organization}/{project}"
            f"?q=trace_id%3D%27{run.logfire_trace_id}%27"
        )

    async def window_spend(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None,
        group_id: UUID | None = None,
    ) -> OrganizationSpend:
        """Use UTC month boundaries for charges retained after run deletion.

        One group's spend is what its people's runs cost and nothing more: indexing,
        direct workflow charges and deleted runs name nobody.
        """
        if group_id is not None:
            agents = await self.spend_by_agent(ctx, since=since, until=until, group_id=group_id)
            return OrganizationSpend(sum_usd(row.cost_usd for row in agents), retained=Decimal(0))
        return await organization_spend_breakdown(
            self.db,
            ctx.organization_id,
            since.astimezone(UTC) if since.tzinfo else since.replace(tzinfo=UTC),
            until=until,
        )

    async def monthly_spend(self, ctx: Principal, *, agent_id: UUID | None = None) -> Decimal:
        """Spend so far this calendar month, for the org or one agent.

        One entry point, two genuinely different sums - and the two behaving
        alike is the bug, not the simplification.

        The organization's number includes what ingestion spent on embeddings,
        because that is money too and the organization's cap is a cap on the
        bill, not on one kind of line item. It **excludes the runs a delegation
        opened**: every run has one spend ledger, so a delegate's tokens are
        already inside the parent run's cost, and counting the child row as well
        would bill the organization twice for one request.

        The agent's number is the mirror image. It carries no ingestion -
        indexing a shared knowledge base is nobody's agent's spend - and it
        *does* count the runs it was delegated into, because those rows are the
        only record of what that agent cost. An agent used as a delegate
        accumulates against its own monthly cap that way; the cap does not stop a
        run mid-delegation (inside a delegation the parent's caps bind) but it is
        what makes "the researcher agent cost $40 this month" answerable and what
        a budget alert on that agent fires on.
        """
        if agent_id is not None:
            return await agent_run_repo.sum_cost_since(
                self.db,
                organization_id=ctx.organization_id,
                since=month_start(),
                agent_id=agent_id,
                include_delegations=True,
            )
        return await organization_monthly_spend(self.db, ctx.organization_id)

    async def spend_by_provider(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None = None,
        group_id: UUID | None = None,
    ) -> list[tuple[str | None, Decimal, int]]:
        """What each model provider was paid over a window.

        Every run contributes its **own** spend, its delegations' share taken
        back out, so a delegate on a second vendor appears under that vendor
        rather than under the one its parent happened to use. The rows still sum
        to the bill.

        The window is passed in rather than derived from a day count, so this and
        the per-agent rows beside it always describe the same runs. Two figures
        on one screen over two windows is the defect #198 is about, one panel
        further down.
        """
        return await agent_run_repo.spend_by_provider(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            group_id=group_id,
        )

    async def cache_collapses(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None = None,
        group_id: UUID | None = None,
    ) -> list[tuple[UUID, str, str, str | None, int, int, int, int, bool, int | None]]:
        """Prompt-cache busts and expiries per agent and model, over the Spend tab's window."""
        return await agent_run_repo.cache_collapses(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            group_id=group_id,
        )

    async def spend_by_day(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None = None,
        group_id: UUID | None = None,
    ) -> list[tuple[date, Decimal, int]]:
        """What the organization spent each day of a window, own spend per run.

        Over the same window as the splits beside it, so the bars and the
        breakdowns describe the same runs.
        """
        return await agent_run_repo.spend_by_day(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            group_id=group_id,
        )

    async def spend_by_key(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None = None,
        group_id: UUID | None = None,
    ) -> list[tuple[UUID | None, str | None, Decimal, int]]:
        """What each stored key was spent through over a window.

        Own spend per run, as :meth:`spend_by_provider` - a delegate running on a
        different stored key is the same question about the same money.
        """
        return await agent_run_repo.spend_by_key(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            group_id=group_id,
        )

    async def spend_by_platform_work(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None = None,
        group_id: UUID | None = None,
    ) -> list[tuple[PlatformWorkKind, Decimal, int, int]]:
        """What each kind of platform work cost over a window, its runs and how many had no price."""
        return await agent_run_repo.spend_by_platform_work(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            group_id=group_id,
        )

    async def spend_by_agent(
        self,
        ctx: Principal,
        *,
        since: datetime,
        until: datetime | None = None,
        group_id: UUID | None = None,
    ) -> list[AgentSpendRow]:
        """One row per agent for the Spend tab - the window, the month, the cap.

        The month-to-date figure is always the calendar month regardless of the
        window asked for, because that is the period a cap is a cap on. A tile
        comparing a rolling seven days against a monthly ceiling would read as
        20% used on the day the cap was actually reached.
        """
        return await agent_run_repo.spend_by_agent(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            # A cap holds everybody's runs, so one group's month measures nothing.
            month_since=month_start() if group_id is None else None,
            group_id=group_id,
        )


def _on_line(
    bindings: Sequence[SkillBindingSpec], bodies: Mapping[UUID, SkillBody], *, own: bool = False
) -> dict[UUID, SkillBody]:
    """The bodies a reader with these bindings is served: those of the line it follows.

    `own` is the run's agent itself, which a body measuring its move off a pin reaches.
    """
    return {
        skill_id: body
        for skill_id, body in bodies.items()
        if _reads_line(bindings, skill_id, body.fork_id)
        or (own and body.over_pin and _pinned(bindings, skill_id))
    }


def _reads_line(bindings: Sequence[SkillBindingSpec], skill_id: UUID, fork_id: UUID | None) -> bool:
    """Whether a reader with these bindings follows the line of `skill_id` named by
    `fork_id` - main's newest when `None`. A reader pinned to a main version follows none."""
    binding = next((item for item in bindings if item.skill_id == skill_id), None)
    if binding is None:
        return fork_id is None
    return binding.version is None and binding.fork_id == fork_id


def _pinned(bindings: Sequence[SkillBindingSpec], skill_id: UUID) -> bool:
    return any(item.skill_id == skill_id and item.version is not None for item in bindings)
