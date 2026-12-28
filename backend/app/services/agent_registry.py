"""Agent registry service - create, edit, publish, roll back.

The lifecycle this enforces is the whole reason agents are two tables:

    edit draft -> validate -> publish (freeze a version) -> run that version

Validation happens at publish, never at run time. An agent that references a
deleted collection or an ungranted scope is refused while someone is looking at
a form and can fix it, rather than at 3am in a customer conversation.

Rolling back publishes a *new* version copied from an old one. The alternative -
moving a pointer backwards - would make run history lie about what was live.
"""

import contextlib
import logging
import re
from base64 import b64encode
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

import yaml
from pydantic import BaseModel, ValidationError
from pydantic_ai_harness.compaction import resolve_context_window
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import prompt_variables
from app.agents.capabilities import (
    TOOL_NAME_PATTERN,
    CapabilityDef,
    all_capabilities,
)
from app.agents.capabilities import get as get_capability
from app.agents.capabilities._generated import MEDIA_TOOL_NAMES
from app.agents.capabilities.approval import ungateable_tool_problems
from app.agents.capabilities.browser_use import (
    WebBrowserConfig,
    connection_problems,
    validate_cdp_url,
)
from app.agents.capabilities.browser_use._route import check_address
from app.agents.capabilities.channel_tools import CHANNEL_TOOLS_CAPABILITY_ID
from app.agents.capabilities.coding_agent import CODING_AGENT_ID, CodingAgentConfig
from app.agents.capabilities.completion_check import CompletionCheckConfig
from app.agents.capabilities.computer_use import (
    COMPUTER_USE_ID,
    ComputerUseConfig,
    validate_daemon_url,
)
from app.agents.capabilities.context import ContextBody
from app.agents.capabilities.follow_ups import FollowUpsConfig
from app.agents.capabilities.mirage import MirageConfig, OrganizationAccount
from app.agents.capabilities.mirage import backend as mirage_backend
from app.agents.capabilities.sandbox import SandboxConfig
from app.agents.capabilities.skills import SkillBody
from app.agents.capabilities.subagents import SubagentsConfig
from app.agents.mcp import PLATFORM_MCP_PREFIX, prefix_collisions
from app.agents.model_resolver import is_decision_api, lacks_key
from app.agents.output_schema import output_schema_problems
from app.agents.spec import (
    SPEC_VERSION,
    AgentSpec,
    BudgetSpec,
    CapabilityBindingSpec,
    McpServerRef,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
    SkillBindingSpec,
    SpecialistSpec,
    SpeechToTextSpec,
    SubagentRef,
    VoiceSpec,
)
from app.agents.system_agents import (
    SpecPart,
    incomplete_parts,
    refuse_system_agent,
    unusable_parts,
)
from app.agents.tool_identity import hides_tools
from app.agents.tool_names import PLATFORM_TOOL_NAMES, taken_tool_names
from app.core.audit import hold_housekeeping_then_audit, record_audit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.field_errors import field_problems, refused_field
from app.core.permissions import AuthContext, Perm, Scope
from app.core.secret_kinds import NOT_STORED_FOR_ADDRESS, SecretKind, may_send
from app.db.locks import LockScope, hold_subject, hold_subject_shared
from app.db.models.agent import Agent, AgentKind, AgentStatus, AgentVersion
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.authoring import BatchStatus
from app.db.models.credential import ModelProfile
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.service_connection import ServiceConnection
from app.db.models.skill import Skill
from app.repositories import (
    agent_environment_repo,
    agent_exposure_repo,
    agent_repo,
    agent_trigger_repo,
    authoring_repo,
    context_repo,
    credential_repo,
    external_agent_repo,
    knowledge_base_repo,
    mcp_connection_repo,
    organization_assistant_repo,
    organization_secret_repo,
    promotion_gate_repo,
    resource_grant_repo,
    sandbox_connection_repo,
    skill_repo,
    skill_version_repo,
    user_repo,
    virtual_table_repo,
)
from app.repositories import group as group_repo
from app.repositories import workflow as workflow_repo
from app.schemas.agent import (
    MAX_CATEGORIES,
    MAX_TAGS,
    AgentCaller,
    AgentCallerList,
    AgentCard,
    AgentCeiling,
    AgentDetail,
    AgentDraftRevision,
    AgentPublished,
    AgentRead,
    AgentTemplateCatalog,
    AgentTemplateRead,
    AgentVersionRead,
    ArchivedConnectionRef,
    CallerUpdated,
    CapabilityEnabled,
    DelegationTree,
    DelegationTreeNode,
    LocalCodingAgent,
    PublishedCodingAgent,
    PublishedModel,
    TemplateIndustryRead,
    TemplateInstallResult,
    agent_draft_revision,
    normalize_labels_query,
)
from app.schemas.context import ContextFileCreate
from app.schemas.skill import SkillCreate
from app.schemas.telephony import PhoneCallsConfig
from app.services import (
    agent_templates,
    authoring_fields,
    mcp_catalog,
    mcp_policy,
    provider_keys,
    realtime_models,
    skill_library,
    speech_to_text,
)
from app.services.access import (
    AGENT,
    COLLECTION,
    CONTEXT,
    MCP_CONNECTION,
    SECRET,
    SKILL,
    TABLE,
    WORKFLOW,
    accessible_ids,
    resolve_access,
    visible_resource_ids,
)
from app.services.agent_defaults import ARCHITECT
from app.services.authz import PrincipalService
from app.services.channels.base import ROOM_HANDLES
from app.services.channels.public_line import refuse_unbounded_bindings, served_versions
from app.services.deployment_settings import DeploymentSettingsService
from app.services.file_storage import (
    IMAGE_MIME_TYPES,
    MAX_AVATAR_SIZE,
    avatar_filename,
    get_file_storage,
)
from app.services.ingestion_config import IngestionConfigService
from app.services.mcp_connection import presented_tool_names
from app.services.member_directory import visible_member_emails
from app.services.mirage_mounts import address_fields, default_address, hosts_of
from app.services.model_outputs import model_outputs, not_chat_refusal
from app.services.model_profile import (
    MAX_FALLBACK_DEPTH,
    choosable_for_others,
    is_sign_in,
    sign_in_person,
    usable_for_agents,
)
from app.services.monetary import MonetaryService
from app.services.notifications import NotificationService
from app.services.openai_codex import organization_codex_sign_in
from app.services.personal_model_key import personal_profile_problem
from app.services.personal_model_policy import (
    PERSONAL_MODEL_LIMITS,
    personal_delegate_problem,
    personal_model_problems,
    require_organization_model,
)
from app.services.resource_usage import groups_sharing
from app.services.sandbox_connection import SandboxConnectionService
from app.services.sandbox_runtimes import DESKTOP_RUNTIME
from app.services.sandbox_workspace import sandbox_config
from app.services.sharing import SharingService
from app.services.skills import SkillService
from app.services.speech_to_text_settings import SpeechToTextSettingsService

logger = logging.getLogger(__name__)

_SLUG_ALLOWED = re.compile(r"[^a-z0-9-]+")
_SLUG_TRIM = re.compile(r"-{2,}")

# Scopes an organization grants by default. Real per-org scope management is a
# later concern; hardcoding the safe set here keeps the check honest in the
# meantime rather than disabling it and forgetting.
#
# `agents:delegate` is granted like the rest, because it is not the gate on who
# may be delegated to - that is `agents:run`, checked per delegate below, on the
# publisher, against the row. What the scope answers is a different question a
# permission cannot: whether this *deployment* allows agents to call agents at
# all. Removing it here turns delegation off everywhere in one edit, which is
# what an operator who does not want fan-out billing or nested runs needs, and
# every spec that delegates then says so at publish instead of at 3am.
#
# `conversations:read` is the same kind of lever for `conversation_search`: it is
# the one switch that stops agents reading past conversations across the whole
# deployment, for somewhere that considers a transcript too sensitive to be
# searchable however narrowly the corpus is scoped.
DEFAULT_GRANTED_SCOPES = frozenset(
    {
        "knowledge:read",
        "projects:read",
        "projects:write",
        "conversations:read",
        "web:read",
        "web:fetch",
        "web:browse",
        "code:execute",
        "sandbox:execute",
        "agents:delegate",
        "tables:read",
        "tables:write",
        "workflows:run",
        "computer:use",
    }
)

# The registry id of the delegation capability. Held here rather than imported
# for the same reason `SANDBOX_CAPABILITY_ID` is: publish validation reads a
# binding out of a spec, and an id is part of the spec format.
DELEGATION_CAPABILITY_ID = "subagents"

NO_MODEL = "No model selected - pick one under Build > Model before publishing"
"""Publish's refusal of a spec with no `model_profile_id`.

Marked on the field as well, so the console can take its reader to the Model
section rather than leave them to find it (#2483).
"""

# How many pinned versions the cycle walk will follow before it stops and says
# so. The visited set already makes the walk terminate on a graph that loops;
# this bounds what it *costs*, because the number of pins is not bounded by the
# spec and publish holds a transaction open while every one of them is read.
_MAX_DELEGATION_NODES = 200

# How far the clone naming loop counts before it lets the collision be reported.
_MAX_COPIES = 50

# `AgentSpec.name` is bounded, and a copy of a copy grows. Truncating the base
# rather than the suffix keeps "(copy 3)" readable - it is the part that says
# which one this is.
_NAME_LIMIT = 128


@dataclass(frozen=True)
class PublishedCandidate:
    """A published version to run, whichever version an environment pins."""

    version_id: UUID
    skill_bodies: Mapping[UUID, SkillBody] = field(default_factory=dict)
    context_bodies: Mapping[UUID, ContextBody] = field(default_factory=dict)
    """Proposed skill bodies served in place of the stored ones, by skill id."""

    instructions: str | None = None
    """Dataset-owned pipeline instructions; the published identity remains auditable."""


@dataclass(frozen=True)
class UnpublishedCandidate:
    """A spec nobody published - a draft, or one with proposals applied.

    Frozen by whoever holds it, so every case of an eval runs the same content
    however the draft moves meanwhile.
    """

    spec: AgentSpec
    skill_bodies: Mapping[UUID, SkillBody] = field(default_factory=dict)
    context_bodies: Mapping[UUID, ContextBody] = field(default_factory=dict)
    """Proposed skill bodies served in place of the stored ones, by skill id."""


type Candidate = PublishedCandidate | UnpublishedCandidate


def _copy_name(base: str, attempt: int) -> str:
    """What the nth copy of `base` is called."""
    suffix = " (copy)" if attempt == 1 else f" (copy {attempt})"
    return f"{base[: _NAME_LIMIT - len(suffix)].rstrip()}{suffix}"


async def _sandbox_problems(db: AsyncSession, ctx: AuthContext, spec: AgentSpec) -> list[str]:
    """Workspace configurations this organization cannot honour.

    Every one of these fails at run time otherwise, and by then the author is not
    looking at a form - they are looking at a conversation where an agent stopped
    answering. Each is also something the spec cannot know on its own: which
    hosts this organization has registered, and what a backend without containers
    does with a container's runtime.

    What is deliberately *not* refused here is `session_scope="user"` on an agent
    that might be reached without one. Publishing cannot know which surfaces an
    agent will be exposed to, and a web-only agent with a per-user workspace is a
    perfectly good configuration - as is one whose Slack binding overrides the
    scope to `channel`. The run refuses instead, by name, when it turns out there
    is nobody to attribute the workspace to.
    """
    config = sandbox_config(spec)
    if config is None:
        return []

    problems: list[str] = []
    if config.backend == "local":
        if config.connection_id is not None or config.runtime is not None:
            problems.append(
                "A local computer has no sandbox connection or container runtime. Clear both fields."
            )
        if config.session_scope != "conversation":
            problems.append(
                "Local computer access is personal to a conversation. Choose conversation scope."
            )
        return problems
    if config.backend == "state":
        if config.runtime is not None:
            problems.append(
                "The 'state' workspace runs no container, so it has no runtime to "
                "choose. Clear the runtime, or put this agent on a sandbox connection."
            )
        if config.connection_id is not None:
            problems.append(
                "The 'state' workspace is stored by the platform, so it does not run "
                "on a sandbox connection. Clear the connection, or switch the backend."
            )
        return problems

    connection = await _sandbox_connection(db, ctx, config)
    if connection is None and config.connection_id is not None:
        problems.append(
            "The sandbox connection this agent names does not exist in this "
            "organization. Pick one that does, or leave it unset to use the default."
        )
    elif connection is None:
        problems.append(
            "This organization has registered no sandbox connection, so an agent "
            "cannot be given a container-backed workspace. Register one, or use "
            "the 'state' workspace, which needs nothing."
        )

    if connection is not None and connection.secret_id is None:
        problems.append(
            f"The sandbox connection '{connection.name}' has no credential, so no "
            "sandbox can be opened on it. Attach its key in the vault."
        )
    return problems


async def _sandbox_connection(
    db: AsyncSession, ctx: AuthContext, config: SandboxConfig
) -> SandboxConnection | None:
    """The connection a container-backed workspace would open on, if there is one."""
    if config.connection_id is not None:
        return await sandbox_connection_repo.get(
            db, config.connection_id, organization_id=ctx.organization_id
        )
    # The deployment's own sandbox service, set up here when it runs one and
    # nobody has opened the Sandboxes page yet - the same row a run would set up.
    return await SandboxConnectionService(db).ensure_local_connection(ctx.organization_id)


def _coding_agent_problems(spec: AgentSpec) -> list[str]:
    """A coding agent with nowhere to run its harness.

    A server-side harness needs a container-backed sandbox with the shell on.
    A harness on this computer uses the paired desktop's approved folder instead,
    so it has no server workspace dependency. Publish catches a missing server
    shell before a task can answer "no shell here".
    """
    binding = next(
        (
            binding
            for binding in spec.capabilities
            if binding.id == CODING_AGENT_ID and binding.enabled
        ),
        None,
    )
    if binding is None:
        return []
    try:
        coding = CodingAgentConfig.model_validate(binding.config)
    except ValidationError:
        # The capability validation reports the invalid field separately.
        return []
    if coding.runs_on == "this_computer":
        return []
    config = sandbox_config(spec)
    if coding.runs_on == "personal_sandbox" and (config is None or config.backend != "service"):
        return [
            "Personal cloud coding requires a server sandbox connection for isolated task containers."
        ]
    if config is None or config.backend not in {"service", "local"} or not config.include_execute:
        return [
            "The coding agent runs in the agent's sandbox, so it needs the Sandbox "
            "capability on a sandbox connection with shell commands allowed."
        ]
    return []


async def _computer_use_sandbox_problems(
    db: AsyncSession, ctx: AuthContext, spec: AgentSpec
) -> list[str]:
    """A desktop in the sandbox, on an agent with no desktop sandbox to put it in.

    The desktop's clicks and screenshots are commands run in the agent's
    workspace, the coding agent's arrangement, so it needs a container-backed
    one. The shell tool is not required: the desktop runs its commands itself.
    A configuration that does not validate is left to the binding's own check,
    which names the field.

    And the container has to be the `desktop` runtime, read the way a run reads
    it: the spec's, else the connection's default. A sandbox where neither names
    one is refused too, rather than assumed to be on the host's default: the
    shipped default is `workbench`, which has no display, and a host with an
    allowlist of its own is not something publish can see. A connection this organization does not
    have is `_sandbox_problems`'s to name.
    """
    desktops: list[str] = []
    for binding in spec.capabilities:
        if binding.id == COMPUTER_USE_ID and binding.enabled:
            try:
                desktops.append(ComputerUseConfig.model_validate(binding.config).desktop)
            except ValidationError:
                continue
    if "sandbox" not in desktops:
        return []
    config = sandbox_config(spec)
    if config is None or config.backend != "service":
        return [
            "Computer use's desktop runs in the agent's sandbox, so it needs the "
            "Sandbox capability on a sandbox connection, on the 'desktop' runtime."
        ]
    connection = await _sandbox_connection(db, ctx, config)
    if connection is None:
        return []
    if connection.kind == "daytona":
        return [
            f"Computer use's desktop needs the '{DESKTOP_RUNTIME}' runtime, and the Daytona "
            f"connection '{connection.name}' runs no runtime of ours. Put the "
            "sandbox on a sandbox service connection."
        ]
    if connection.kind == "boxd":
        # A boxd connection's runtime names a snapshot, so a `desktop` one would
        # be a snapshot of that name rather than the desktop this capability drives.
        return [
            f"Computer use's desktop needs the '{DESKTOP_RUNTIME}' runtime, and the boxd "
            f"connection '{connection.name}' runs no runtime of ours. Put the "
            "sandbox on a sandbox service connection."
        ]
    runtime = config.runtime or connection.default_runtime
    # On E2B the runtime is a template name, and E2B's own desktop template is
    # called `desktop` too - with the same programs the sandbox desktop drives.
    if runtime != DESKTOP_RUNTIME:
        chosen = f"the '{runtime}' runtime" if runtime else "whichever runtime its host defaults to"
        return [
            f"Computer use's desktop needs the sandbox's '{DESKTOP_RUNTIME}' runtime, "
            f"and this agent's sandbox would run on {chosen}. Set the Sandbox "
            f"capability's runtime to '{DESKTOP_RUNTIME}'."
        ]
    return []


def _inheriting(spec: AgentSpec, shared: list[CapabilityBindingSpec]) -> AgentSpec:
    """A delegate's spec with the bindings its parent shares and it does not bind.

    What the runtime runs it on (`agent_runner._with_shared`), so a dependency
    between capabilities is checked against what the delegate will hold, not
    only against what its own spec says.
    """
    own = {binding.id for binding in spec.capabilities}
    inherited = [binding for binding in shared if binding.id not in own]
    return spec.model_copy(update={"capabilities": [*spec.capabilities, *inherited]})


_READ_PERMS = frozenset({Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION, Perm.AGENTS_RUN})
"""What `get` may be asked for on the assistant, or a system agent, by anyone who reaches it."""


def _may_change_system_agent(ctx: AuthContext, agent: Agent) -> bool:
    """Whether the caller may change this agent as far as being a system agent goes.

    A system agent grades, drafts or proposes for everyone who uses what it
    serves, so changing one is an organization setting, whoever owns the row: a
    Builder reaches the seeded ones through their organization-wide visibility.
    """
    return agent.kind == AgentKind.AGENT.value or PrincipalService.holds(ctx, Perm.ORG_SETTINGS)


def _refuse_system_agent_change(agent: Agent) -> None:
    """Refuse changing a system agent without `org:settings`.

    Raises:
        AuthorizationError: The agent is a system agent.
    """
    if agent.kind != AgentKind.AGENT.value:
        raise AuthorizationError(
            message=(
                f"'{agent.name}' is a system agent the platform runs for the whole "
                "organization - only an administrator can change it"
            ),
            details={"agent_id": agent.id, "kind": agent.kind, "reason": "system_agent_admin_only"},
        )


def _refuse_system_parts(parts: Sequence[SpecPart]) -> None:
    """Refuse a system agent's spec that holds what the platform never lets it use.

    Raises:
        BadRequestError: In `validate_spec`'s shape - every part as a line and as a field.
    """
    if parts:
        raise BadRequestError(
            message="A system agent cannot hold this",
            details={
                "reason": "system_agent_parts",
                "problems": [part.message for part in parts],
                "fields": [{"field": part.field, "message": part.message} for part in parts],
            },
        )


async def _browser_problems(config: BaseModel | None, *, has_secret: bool) -> list[str]:
    """A `cdp_url` the operator has not vetted, or a proxy or hosted browser that cannot be used.

    The `cdp_url` is an exact match against `BROWSER_CDP_ALLOWED_HOSTS`;
    `validate_cdp_url` says why the allowlist is the control there rather than the
    SSRF guard. A proxy or hosted browser is an address on the open internet, so
    it gets the SSRF guard - off the event loop, since it resolves DNS. Every
    binding passes through here - a spec's own and each inline specialist's - so
    a specialist cannot smuggle one past.
    """
    if not isinstance(config, WebBrowserConfig):
        return []
    try:
        validate_cdp_url(config)
    except ValueError as exc:
        return [f"The web browser's endpoint cannot be used: {exc}."]
    problems = connection_problems(config, has_secret=has_secret)
    if problems:
        return problems
    try:
        if config.connection == "proxy":
            await check_address(config.proxy_url, kind="proxy")
        elif config.connection == "hosted":
            await check_address(config.hosted_url, kind="hosted")
    except ValueError as exc:
        return [f"The browser's {config.connection} address cannot be used: {exc}"]
    return []


def _computer_use_problems(config: BaseModel | None) -> list[str]:
    """A daemon desktop this deployment's operator has not vetted, or none at all.

    The same exact-match allowlist as the browser's `cdp_url`, against
    `COMPUTER_DAEMON_ALLOWED_HOSTS`; the sandbox's desktop has no URL to check.
    """
    if not isinstance(config, ComputerUseConfig):
        return []
    try:
        validate_daemon_url(config)
    except ValueError as exc:
        return [f"Computer use's desktop cannot be used: {exc}."]
    return []


def _variable_problems(spec: AgentSpec) -> _SpecProblems:
    """Variables the instructions cannot fill, and custom ones that cannot be defined (#2065).

    Refused here rather than left as literal braces for a run to send the model:
    `{{custmer_name}}` reaching a customer is the typo nobody sees until then.
    """
    problems = _SpecProblems()
    refuse = problems.refuse

    for name in prompt_variables.unknown_variables(spec):
        refuse("instructions", f"The instructions use {{{{{name}}}}}, which is not a variable")
    seen: set[str] = set()
    for index, variable in enumerate(spec.variables):
        if variable.name in prompt_variables.RESERVED_NAMES:
            refuse(
                f"variables.{index}.name",
                f"'{variable.name}' is a system variable and cannot be redefined",
            )
        elif variable.name in seen:
            refuse(f"variables.{index}.name", f"'{variable.name}' is defined twice")
        seen.add(variable.name)
    if spec.time_zone not in (
        prompt_variables.SYSTEM_TIME_ZONE,
        prompt_variables.PERSON_TIME_ZONE,
    ) and not prompt_variables.is_time_zone(spec.time_zone):
        refuse("time_zone", f"'{spec.time_zone}' is not a time zone")
    return problems


def _output_schema_problems(spec: AgentSpec) -> _SpecProblems:
    """An answer format the answer validator cannot take.

    Refused here and never when loading a spec: a version stored before this
    rule runs with the unsupported keyword relaxed (`runnable_output_schema`).
    """
    problems = _SpecProblems()
    if spec.output_schema is not None:
        for problem in output_schema_problems(spec.output_schema):
            problems.refuse("output_schema", problem)
    return problems


def _run_limit_problems(bindings: Sequence[CapabilityBindingSpec]) -> _SpecProblems:
    """A per-tool budget naming an id none of the agent's capabilities offers.

    Refused at publish: at run time it would match nothing, and the tool the
    author meant to cap would run without a cap and without anyone being told.
    """
    problems = _SpecProblems()
    known = {definition.id: definition for definition in all_capabilities()}
    offered = {
        tool.id
        for binding in bindings
        if binding.enabled and binding.id in known
        for tool in known[binding.id].tools
    }
    for binding in bindings:
        if binding.id != "run_limits" or not binding.enabled:
            continue
        for tool_id in sorted(set(binding.config.get("per_tool") or {}) - offered):
            problems.refuse(
                "capabilities.run_limits.config.per_tool",
                f"Capability 'run_limits' sets a budget for '{tool_id}', which no tool of this agent has",
            )
    return problems


def _verification_problems(bindings: Sequence[CapabilityBindingSpec]) -> _SpecProblems:
    """Require verification on an agent with no shell to test in.

    It watches the commands the agent runs in its sandbox, so it needs the sandbox
    capability on a backend that has a shell, with shell commands allowed - the
    coding agent's own condition. Without one nothing is ever edited or tested
    and the capability would read as a safeguard that does nothing.
    """
    problems = _SpecProblems()
    if not any(b.id == "require_verification" and b.enabled for b in bindings):
        return problems
    sandbox = next((b for b in bindings if b.id == "sandbox" and b.enabled), None)
    try:
        config = None if sandbox is None else SandboxConfig.model_validate(sandbox.config)
    except ValidationError:
        # The sandbox binding's own validation reports its invalid field.
        return problems
    if config is None or config.backend not in {"service", "local"} or not config.include_execute:
        problems.refuse(
            "capabilities.require_verification",
            "Capability 'require_verification' checks the commands the agent runs in its "
            "sandbox, so it needs the Sandbox capability on a sandbox connection with shell "
            "commands allowed",
        )
    return problems


def _completion_check_problems(config: CompletionCheckConfig) -> _SpecProblems:
    """A completion check with no judge, or a judge with nothing to check against.

    Required here and not in the config's own validation, so a draft can be saved
    half-filled. The judge's model and effort are the author's to choose: a model
    picked for them would be one somebody else's change can swap, and a judge at
    its default effort has refused correct answers.
    """
    problems = _SpecProblems()
    base = "capabilities.completion_check.config"
    if config.goal and not config.criteria.strip():
        problems.refuse(
            f"{base}.criteria",
            "Capability 'completion_check': say what a finished answer must have (the criteria)",
        )
    if config.goal and config.model_profile_id is None:
        problems.refuse(
            f"{base}.model_profile_id",
            "Capability 'completion_check': pick the judge model that checks the answer",
        )
    if config.goal and config.effort is None:
        problems.refuse(
            f"{base}.effort",
            "Capability 'completion_check': choose how hard the judge reasons (its effort)",
        )
    return problems


def _rename_clash_problems(spec: AgentSpec) -> list[str]:
    """Each rename onto a tool name another of the agent's capabilities offers (#2890).

    `_tool_override_problems` sees one binding at a time, so a rename onto a name
    another binding's capability already has publishes, and every turn then
    aborts on the duplicate. Renames only, as there: which names the registry's
    capabilities declare is the registry's to keep apart. A capability the
    registry does not hold is refused on its own and left out here. The channel
    tools count although no published spec binds them: a channel adds them per
    run (`agent_runner._with_channel_tools`), and a rename onto one of their names
    aborts every turn there.
    """
    known = {definition.id: definition for definition in all_capabilities()}
    offered: dict[str, set[str]] = {
        CHANNEL_TOOLS_CAPABILITY_ID: {
            tool.name for tool in known[CHANNEL_TOOLS_CAPABILITY_ID].tools
        }
    }
    for binding in spec.capabilities:
        definition = known.get(binding.id)
        if definition is not None and binding.enabled:
            names = {tool.name for tool in definition.effective_tools(binding.tool_overrides)}
            offered.setdefault(binding.id, set()).update(names)
    problems: list[str] = []
    for binding in spec.capabilities:
        if binding.id not in offered:
            continue
        for override in binding.tool_overrides.values():
            holders = sorted(
                other
                for other, names in offered.items()
                if other != binding.id and override.name in names
            )
            problems.extend(
                f"Capability '{binding.id}' renames a tool to {override.name}, which "
                f"capability '{holder}' also offers - two tools of that name abort the turn"
                for holder in holders
            )
    return problems


def _tool_override_problems(binding: CapabilityBindingSpec, definition: CapabilityDef) -> list[str]:
    """Everything wrong with how a binding renames its capability's tools.

    All three failures are silent at run time if they are not caught here. An
    override keyed on a tool that does not exist changes nothing and says
    nothing. A name the model cannot emit is a tool it can never call. And two
    tools sharing a name is a `UserError` from deep inside the toolset, raised
    mid-conversation rather than while somebody is looking at a form.
    """
    problems: list[str] = []

    unknown = sorted(set(binding.tool_overrides) - definition.tool_ids)
    if unknown:
        problems.append(
            f"Capability '{binding.id}' has no tool named {', '.join(unknown)} to rename"
        )

    uncallable = sorted(
        override.name
        for override in binding.tool_overrides.values()
        if override.name is not None and not TOOL_NAME_PATTERN.fullmatch(override.name)
    )
    if uncallable:
        problems.append(
            f"Capability '{binding.id}' renames a tool to "
            f"{', '.join(repr(name) for name in uncallable)}, which a model cannot call: "
            "use letters, digits, underscores and dashes"
        )

    counts = Counter(tool.name for tool in definition.effective_tools(binding.tool_overrides))
    clashing = sorted(name for name, count in counts.items() if count > 1)
    if clashing:
        problems.append(
            f"Capability '{binding.id}' would offer two tools called {', '.join(clashing)}"
        )

    # The count above only sees this capability's own tools, and the framework
    # adds its own beside them: a run with any deferred capability carries
    # `load_capability`, nearly every agent `request_capability`, so a *rename*
    # onto one of those is a duplicate Pydantic AI refuses mid-turn rather than a
    # collision this loop can see (#2890). Renames only - `skills` declares
    # `load_capability` itself, because that call is where an approval on opening
    # a skill has to sit.
    taken = sorted(
        {override.name for override in binding.tool_overrides.values() if override.name is not None}
        & PLATFORM_TOOL_NAMES
    )
    if taken:
        problems.append(
            f"Capability '{binding.id}' renames a tool to {', '.join(taken)}, which the "
            "framework provides itself - two tools of that name abort the turn"
        )

    # The platform's prefix marks its own tools, on every card and wherever who may
    # approve a call is decided, so no capability's tool may wear it.
    platform = sorted(
        override.name
        for override in binding.tool_overrides.values()
        if override.name is not None and override.name.startswith(f"{PLATFORM_MCP_PREFIX}_")
    )
    if platform:
        problems.append(
            f"Capability '{binding.id}' renames a tool to {', '.join(platform)}: names starting "
            f"with {PLATFORM_MCP_PREFIX}_ belong to this platform's own tools"
        )

    # A media tool's name is read as that tool's everywhere a step is shown, so
    # another tool may not take it. Its own tool keeping it is no rename at all.
    impostors = sorted(
        override.name
        for tool_id, override in binding.tool_overrides.items()
        if override.name in MEDIA_TOOL_NAMES and override.name != tool_id
    )
    if impostors:
        problems.append(
            f"Capability '{binding.id}' renames a tool to {', '.join(impostors)}, the name "
            "of the tool that stores generated media - only that tool may carry it"
        )

    return problems


# What a publish refusal can offer to fix in one click, in `details.fixes`.
USE_STATE_WORKSPACE = "use_state_workspace"
STOP_SHARING_UNBOUND = "stop_sharing_unbound"


@dataclass
class _SpecProblems:
    """Everything wrong with a spec: a line to read, and where to put it.

    `messages` is the list the Builder shows and has always been the whole of
    the answer. `fields` is the same refusal aimed at an input, in the shape
    `frontend/src/lib/api-error.ts` marks one from - because a capability's
    configuration is a *form*, and "Capability 'knowledge': Invalid
    configuration for capability 'knowledge'" leaves the reader to work out
    which of its boxes is wrong.

    Both, never one. `validate_spec` reports every problem at once and most of
    them are broken references with no input to mark, so a field problem adds a
    line as well: the message is what a form that does not render that field
    still has to show (#882).
    """

    messages: list[str] = field(default_factory=list)
    fields: list[dict[str, str]] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    """The codes of the fixes a click can apply to this spec to clear some of it."""

    @classmethod
    def at(cls, field_name: str, message: str) -> _SpecProblems:
        """One problem with an input to mark, said as a line too."""
        return cls([message], [{"field": field_name, "message": message}])

    def add(self, messages: Sequence[str], *, fix: str | None = None) -> None:
        """Problems with nothing to mark - a broken reference, a missing model -
        and the fix that clears them, when one does."""
        self.messages.extend(messages)
        if messages and fix is not None and fix not in self.fixes:
            self.fixes.append(fix)

    def refuse(self, field_name: str, message: str) -> None:
        """A problem with an input to mark: the line, and the same line on the field."""
        self.messages.append(message)
        self.fields.append({"field": field_name, "message": message})

    def merge(self, other: _SpecProblems) -> None:
        self.messages.extend(other.messages)
        self.fields.extend(other.fields)
        self.fixes.extend(code for code in other.fixes if code not in self.fixes)

    def within_specialist(self, name: str) -> _SpecProblems:
        """The same problems, said about a specialist defined inside this agent.

        Both halves are scoped, or a mistake in a specialist's copy of
        `knowledge` would mark the parent's own `knowledge` card - the Builder
        renders one form per specialist and they configure the same
        capabilities.
        """
        return _SpecProblems(
            [f"Specialist '{name}': {message}" for message in self.messages],
            [
                {**problem, "field": f"specialists.{name}.{problem['field']}"}
                for problem in self.fields
            ],
        )


@dataclass(frozen=True)
class _PinnedDelegate:
    """A delegate pin that resolved: which agent, which version, and its spec.

    The spec is the frozen one the pin names, so following it is following what a
    published parent will actually call. Its `name` is prose - it names the
    delegate in a refusal a person reads. What the *model* addresses the delegate
    by is the agent row's `slug`, which is not here because the walk below reads
    versions rather than rows.
    """

    agent_id: UUID
    version_id: UUID
    version: int
    spec: AgentSpec


@dataclass
class _TreeWalk:
    """Shared state for one delegation-tree walk.

    The caches are what make a diamond cheap - a delegate two parents pin is
    read and access-checked once - and `capped` is how the walk tells the
    response it stopped at :data:`_MAX_DELEGATION_NODES` rather than at the
    bottom of the graph.
    """

    rows: dict[UUID, Agent | None] = field(default_factory=dict)
    pins: dict[tuple[UUID, UUID], _PinnedDelegate | None] = field(default_factory=dict)
    count: int = 0
    capped: bool = False


@dataclass(frozen=True)
class _ResolvedPins:
    """What the pin check found, for the three callers that each need one part."""

    delegates: list[_PinnedDelegate]
    """The pins that resolved, for the cycle walk to follow."""
    handles: list[str]
    """Each resolved delegate's `Agent.slug` - what the model addresses it by."""
    problems: list[str]


@dataclass(frozen=True)
class _DelegationStep:
    """One delegate the cycle walk has reached, and how it got there."""

    delegate: _PinnedDelegate
    chain: tuple[str, ...]
    """The names from the agent being published down to this delegate's caller."""
    ancestors: frozenset[UUID]
    """Which agents are already in that chain - reaching one again is the cycle."""


def _with_starter_instructions(spec: AgentSpec) -> AgentSpec:
    """A spec with no instructions, given the starter agent's.

    An agent with no instructions still answers - as whatever the underlying
    model is by default, which is a different product on every provider and
    changes when the model is upgraded - so a new one opens with the starter's
    prompt rather than an empty box. Applied at creation rather than as a field
    default, because a spec imported with an empty prompt means an empty prompt.
    """
    template = agent_templates.get(agent_templates.STARTER_TEMPLATE)
    if template is None:  # pragma: no cover - the template ships with the image
        return spec
    return spec.model_copy(update={"instructions": template.instructions})


def _without_unselectable(spec: AgentSpec) -> AgentSpec:
    """The spec with any capability a spec may not bind taken out of it.

    `channel_tools` is chosen per bound bot rather than on the agent, so the
    Toolbox does not offer it and nothing in the product can add it. What the
    product *can* do is send it back: a browser holding a draft loaded before
    the capability moved re-posts the whole spec on the next save, and the
    binding returns.

    Dropped on write rather than refused at publish, and the difference is a
    dead end. A refusal names a switch the Builder does not show, so there is no
    way to act on it - the binding cannot be removed from the only screen that
    edits capabilities. Stripping it here means a stale tab heals itself the
    next time anybody saves.

    Not a fallback papering over a bug: the binding does nothing at run time
    either way, because the run assembles its own from the exposure that
    admitted it. Logged rather than silent, because a YAML import that named one
    has lost something it asked for.
    """
    # Membership rather than a lookup per binding, because `get_capability`
    # raises on an id it does not know - and a draft naming a capability that
    # does not exist has to stay saveable. That one is publish's to refuse;
    # this function only removes what exists and may not be bound.
    unselectable = {definition.id for definition in all_capabilities() if not definition.selectable}
    kept = [binding for binding in spec.capabilities if binding.id not in unselectable]
    if len(kept) == len(spec.capabilities):
        return spec
    dropped = sorted({binding.id for binding in spec.capabilities} & unselectable)
    logger.info("spec_dropped_unselectable_capabilities", extra={"capabilities": dropped})
    return spec.model_copy(update={"capabilities": kept})


def delegation_binding(spec: AgentSpec) -> CapabilityBindingSpec | None:
    """This agent's delegation binding, if it has one that is switched on.

    Read out of the spec rather than passed in, the same way `sandbox_config` is,
    so publish validation and the runtime find the specialists, the depth cap and
    the shared capabilities in one place instead of two that agree until they do
    not.

    A *disabled* binding is not delegation: the capability is not built, so
    nothing reads the pins or the specialists it carries - and treating it as
    enabled here would refuse a spec over a specialist that can never run.
    """
    for binding in spec.capabilities:
        if binding.id == DELEGATION_CAPABILITY_ID and binding.enabled:
            return binding
    return None


def bound_skill_ids(spec: AgentSpec) -> set[UUID]:
    """Every skill a spec binds, its inline specialists' included."""
    config = _subagents_config(spec)
    inline = [] if config is None else config.inline
    return set(spec.skill_ids).union(*(specialist.skill_ids for specialist in inline))


def _pin_of(spec: AgentSpec, delegate_id: UUID) -> UUID | None:
    """The version `spec` pins `delegate_id` at, or None when it does not pin it."""
    return next(
        (ref.agent_version_id for ref in spec.subagents if ref.agent_id == delegate_id), None
    )


def _repinned(spec: AgentSpec, delegate_id: UUID, version_id: UUID) -> AgentSpec:
    """`spec` with its pin on `delegate_id`, if any, moved to `version_id`."""
    return spec.model_copy(
        update={
            "subagents": [
                ref.model_copy(update={"agent_version_id": version_id})
                if ref.agent_id == delegate_id
                else ref
                for ref in spec.subagents
            ]
        }
    )


def _subagents_config(spec: AgentSpec) -> SubagentsConfig | None:
    """The delegation policy this spec runs under, or None when it cannot delegate.

    None covers both a binding that is absent or switched off and one whose
    config does not parse: a policy nobody can read delegates nothing, and the
    parse failure itself is `_binding_problems`' report to make, not this
    reader's to repeat.
    """
    binding = delegation_binding(spec)
    if binding is None:
        return None
    try:
        return SubagentsConfig.model_validate(binding.config)
    except ValidationError:
        return None


@dataclass(frozen=True)
class _ModelRef:
    """One place a spec names a model it runs on, as a form addresses it."""

    field: str
    """The input's path - `model_profile_id`, `reviewers.0.model_profile_id`."""
    says: str
    """Who names it, in front of a refusal - empty for the agent's own model."""
    profile_id: UUID
    pinned: bool = False
    """Named inside a pinned delegate's frozen version, which this publisher cannot
    edit - so the remedy is another pin, not another model."""


def _binding_model_refs(bindings: Sequence[CapabilityBindingSpec]) -> list[_ModelRef]:
    """The models enabled capabilities run their own calls on: a browse's steps, follow-ups.

    Only an enabled binding: the runner resolves neither model for one that is
    switched off (`_browser_step_profile`, `follow_ups.model_profile`), and the
    sign-in check refuses only what a run can spend. The field is the config's,
    addressed the way `_config_problems` addresses one, so the capability's form
    marks it.
    """
    refs: list[_ModelRef] = []
    for binding in bindings:
        if not binding.enabled:
            continue
        try:
            config = get_capability(binding.id).validate_config(binding.config)
        except BadRequestError:
            # Reported by `_binding_problems`; a config that does not parse
            # names no model anybody could run.
            continue
        if isinstance(config, CompletionCheckConfig):
            name, profile_id = "model_profile_id", config.model_profile_id
        elif isinstance(config, WebBrowserConfig):
            name, profile_id = "step_model_profile_id", config.step_model_profile_id
        elif isinstance(config, FollowUpsConfig):
            name, profile_id = "model_profile_id", config.model_profile_id
        else:
            continue
        if profile_id is not None:
            refs.append(
                _ModelRef(
                    f"capabilities.{binding.id}.config.{name}",
                    f"Capability '{binding.id}': ",
                    profile_id,
                )
            )
    return refs


def _model_refs(spec: AgentSpec, *, include_inline: bool = True) -> list[_ModelRef]:
    """Every model a run of this spec can be handed to, and the input that names it.

    Not `validate_spec`'s walk, on purpose: that one asks whether each named
    profile *exists* and can run, wherever it is named; this one asks only about
    the models a run reaches, because it is held to the runtime's spend rule -
    and it also runs on its own when a version is promoted. So: the agent's
    model, each reviewer's, the models its enabled capabilities run steps on,
    and each inline specialist's own model, prefixed the way
    `_SpecProblems.within_specialist` prefixes a specialist's fields. A
    specialist's browse and follow-ups capabilities run on no model of their
    own - the runner hands neither to a delegated run. `include_inline=False`
    lets the pinned walk judge ordinary models before applying its depth bound
    separately to inline specialists.
    """
    refs: list[_ModelRef] = []
    if spec.model_profile_id is not None:
        refs.append(_ModelRef("model_profile_id", "", spec.model_profile_id))
    for index, reviewer in enumerate(spec.reviewers):
        if reviewer.model_profile_id is not None:
            refs.append(
                _ModelRef(
                    f"reviewers.{index}.model_profile_id",
                    f"Reviewer '{reviewer.name}': ",
                    reviewer.model_profile_id,
                )
            )
    judge = spec.tool_call_judge
    if judge is not None and judge.model_profile_id is not None:
        refs.append(
            _ModelRef(
                "tool_call_judge.model_profile_id",
                f"Tool-call judge '{judge.name}': ",
                judge.model_profile_id,
            )
        )
    approver = spec.approval_reviewer
    if approver is not None and approver.model_profile_id is not None:
        refs.append(
            _ModelRef(
                "approval_reviewer.model_profile_id",
                f"Approval reviewer '{approver.name}': ",
                approver.model_profile_id,
            )
        )
    refs.extend(_binding_model_refs(spec.capabilities))
    config = _subagents_config(spec)
    for specialist in config.inline if include_inline and config is not None else ():
        if specialist.model_profile_id is not None:
            refs.append(
                _ModelRef(
                    f"specialists.{specialist.name}.model_profile_id",
                    f"Specialist '{specialist.name}': ",
                    specialist.model_profile_id,
                )
            )
    return refs


def models_a_run_reaches(spec: AgentSpec) -> frozenset[UUID]:
    """The profiles this spec names for a run to reach - those `_model_refs` walks.

    The models publish held the publisher to (#2546), so the ones its author
    chose. A dynamic specialist may run on a ChatGPT sign-in only when it is one
    of these (`AgentRunnerService._model_catalog`).
    """
    return frozenset(ref.profile_id for ref in _model_refs(spec))


def _share_problems(spec: AgentSpec, config: SubagentsConfig) -> list[str]:
    """Everything wrong with what this agent shares with its delegates.

    A delegate runs on its own spec plus whatever the parent explicitly hands
    it, so this list is the parent lending what it holds. Naming a capability it
    is not bound to lends nothing - it is a line of configuration that reads as
    a decision and does nothing, which is the failure mode nobody notices. A
    binding that is switched off is not held either: the parent does not build
    it, so there is nothing for the delegate to receive.

    Delegation itself is refused, and it is the one id an "is it held" check
    could never catch: an agent that shares anything holds the delegation
    binding by definition. Sharing it copies the parent's binding onto a
    delegate that binds none, and every field the runtime then reads comes from
    the *parent* - its inline specialists, its `allow_dynamic`, its `max_fanout`
    and `max_depth`, and this share list again one level down. That is a
    delegate answering with a policy its own author never wrote and no reviewer
    of its spec can see. Whether a delegate may delegate is its own spec's
    answer, bounded by the parent's `max_depth`.
    """
    problems: list[str] = []
    held = {binding.id for binding in spec.capabilities if binding.enabled}
    unbound = sorted(set(config.share_with_delegates) - held)
    if unbound:
        problems.append(
            "Delegation shares capabilities this agent is not bound to: "
            f"{', '.join(unbound)}. Bind them here first, or drop them from the list."
        )
    if DELEGATION_CAPABILITY_ID in config.share_with_delegates:
        problems.append(
            f"Delegation cannot share '{DELEGATION_CAPABILITY_ID}' with its delegates: a "
            "delegate would inherit this agent's specialists, its depth and fan-out "
            "caps and this list, none of which its own author wrote. Whether a delegate "
            "may delegate is a question its own spec answers."
        )
    return problems


def _config_problems(capability_id: str, refusal: BadRequestError) -> _SpecProblems:
    """A capability's refused configuration, as a line *and* as its inputs.

    `validate_config` names each field that broke a rule, and publish validation
    used to keep only `refusal.message` - so `default_top_k: 999` reached the
    Builder as "Capability 'knowledge': Invalid configuration for capability
    'knowledge'" and no box was ever marked. Draft saving does not validate a
    config schema at all, which makes this the path a Builder submission
    actually takes (found reviewing #892).

    The path is qualified by the capability because the form is per capability
    and two of them can hold a field of the same name; `SchemaForm` keys its
    errors by the bare field, and `capabilityConfigErrors` in
    `frontend/src/lib/agent-spec.ts` is what takes one apart again.
    """
    fields = refusal.details.get("fields", []) if refusal.details else []
    return _SpecProblems(
        [f"Capability '{capability_id}': {refusal.message}"],
        [
            {**problem, "field": f"capabilities.{capability_id}.{problem['field']}"}
            for problem in fields
        ],
    )


def _collision_problems(names: Sequence[str]) -> list[str]:
    """Delegates the parent's model cannot tell apart.

    A delegate is addressed by one name, so two of them sharing it leaves the
    model no way to say which it meant and the second silently shadows the first.
    :class:`AgentSpec` already refuses the same agent pinned twice; this is the
    other half, where two *different* delegates are called the same thing.

    A published delegate arrives here as its agent row's `slug` - the handle
    :func:`slugify` generates once at creation and the row then owns. Never as
    something re-derived from a spec name: `save_draft` updates the name and not
    the slug, so the two disagree the moment an agent is renamed, and only one of
    them is what the delegation is wired to. It also has to be the slug because
    `uq_agent_org_slug` is what makes handles unique inside an organization -
    comparing derived names would both refuse collisions the database would never
    have permitted and pass real ones whose names happen to reduce alike.

    Which means two *published* delegates cannot collide at all; the constraint
    has already refused that. What can, and what this check is really for, is an
    inline specialist - whose `name` is unconstrained - taking a delegate's
    handle or another specialist's.
    """
    counts = Counter(names)
    clashing = sorted(name for name, count in counts.items() if count > 1)
    if not clashing:
        return []
    return [
        f"More than one delegate is called {', '.join(repr(name) for name in clashing)}, "
        "so the model has no way to say which it means"
    ]


def slugify(name: str) -> str:
    """A URL- and mention-safe handle derived from a name.

    Used in agent URLs and as the `@handle` on chat platforms, so it must stay
    stable and unambiguous - which is why it is generated once at creation and
    then owned by the row, not recomputed when the name changes.

    An agent named "Channel" or "Everyone" gets a suffix rather than the bare
    handle. Those address the *room* on every chat platform, so `parse_mention`
    refuses them before they can reach an agent - and a handle nothing can ever
    say is worse than an ugly one, because nothing about the agent would look
    wrong.
    """
    slug = _SLUG_ALLOWED.sub("-", name.strip().lower())
    slug = _SLUG_TRIM.sub("-", slug).strip("-")
    slug = slug[:64] or "agent"
    return f"{slug}-agent" if slug in ROOM_HANDLES else slug


def _bindings(spec: AgentSpec) -> set[tuple[str, UUID]]:
    """The skills and organization MCP connections a version binds, its specialists' included."""
    from app.services.eval_suite import bound_ids

    skills = {("skill", skill_id) for skill_id in bound_ids(spec, "skill")}
    connections = {
        ("mcp_connection", ref.connection_id)
        for ref in spec.mcp_servers
        if isinstance(ref, OrgMcpServerRef)
    }
    return skills | connections


def _window_of(profile: ModelProfile | None) -> int | None:
    """The context window this profile's model accepts, or `None`.

    The profile's recorded number first: it is what the provider's own listing
    published when somebody added the model, and it beats the pricing registry -
    which records 1,000,000 for `anthropic:claude-sonnet-4-5` against a real
    200,000, wrong in the direction that lets a run reach the ceiling.

    The registry is the fallback for a profile older than that column. Nothing is
    invented past it: a conservative default here would be drawn as a percentage,
    and a share against a window nobody could resolve is a guess presented as a
    measurement.
    """
    if profile is None:
        return None
    if profile.context_length is not None:
        return profile.context_length
    return resolve_context_window(f"{profile.provider}:{profile.model}")


def _answers_with_setup(agent: Agent, *, is_assistant: bool, published_with_model: bool) -> bool:
    """Whether a chat turn to this agent gets the setup reply until a model is chosen.

    The listing's mirror of `ShippedAgentService.setup_candidate`, so an empty
    chat can say so before the first message: the shipped starter, or the
    enabled Architect, before its first publication - and the starter published
    without a model, which every turn has to bring its own to.
    """
    key = (agent.shipped_template or {}).get("key")
    starter = key == agent_templates.STARTER_TEMPLATE
    if agent.status == AgentStatus.DRAFT.value and agent.current_version_id is None:
        return starter or (key == ARCHITECT and is_assistant)
    return (
        starter
        and agent.status == AgentStatus.PUBLISHED.value
        and agent.current_version_id is not None
        and not published_with_model
    )


def _published_models(
    profile_ids: dict[UUID, UUID], profiles: dict[UUID, ModelProfile]
) -> dict[UUID, PublishedModel]:
    """The model each published version runs on, by version id.

    A version whose profile has been deleted is absent rather than a null entry:
    the frozen spec still names an id, but nothing can say what it was, and a
    picker prefilled from a gap would name a model the profile no longer is.
    """
    return {
        version_id: PublishedModel(
            profile_id=profile.id,
            provider=profile.provider,
            model=profile.model,
            label=profile.label,
        )
        for version_id, profile_id in profile_ids.items()
        if (profile := profiles.get(profile_id)) is not None
    }


def _local_coding_agent(binding: PublishedCodingAgent | None) -> LocalCodingAgent | None:
    """The coding agent a version runs in the person's own folder, where it does."""
    if binding is None or binding.runs_on != "this_computer":
        return None
    return LocalCodingAgent(harness=binding.harness, access=binding.access)


def _personal_coding_harness(
    binding: PublishedCodingAgent | None,
) -> Literal["claude_code", "codex"] | None:
    """The default harness for a version that offers personal cloud coding."""
    if binding is None or binding.runs_on != "personal_sandbox":
        return None
    return binding.harness


def _yaml_refusal(exc: yaml.YAMLError) -> str:
    """Where the document stopped parsing, without quoting any of it.

    `str()` on a marked YAML error includes the offending source line, and the
    document is somebody's spec - instructions, a `secret_id`, whatever they
    were editing when it broke. So the position is reported and the text is not:
    it is already in front of the person who wrote it
    (`.claude/rules/exceptions-security.md`). A `ReaderError` - a control
    character in the file - carries a byte offset and no mark, which is why the
    line is optional rather than assumed.

    In the sentence rather than beside it: the position used to be `details`
    keys of its own, which nothing has ever read (#891), and a line number is
    only worth reporting to the reader who has the document open.
    """
    refusal = "This spec is not valid YAML"
    mark = getattr(exc, "problem_mark", None)
    if mark is None:
        return refusal
    return f"{refusal} - line {mark.line + 1}, column {mark.column + 1}"


def _parse_spec_yaml(text: str) -> AgentSpec:
    """Read a spec written or edited outside the Builder.

    Every field rule in `AgentSpec` exists to explain what is wrong with a spec,
    and none of those explanations used to reach the person who wrote one: a
    pydantic `ValidationError` is a `ValueError` but not a
    `RequestValidationError`, so nothing between the parse and the ASGI boundary
    mapped it and a typo answered 500 with a traceback in the log, as though the
    platform had broken rather than the file (#873). Bad input is this path's
    ordinary case - somebody is editing YAML by hand and iterating.

    Raises:
        BadRequestError: If the document does not parse, is not a mapping, or
            breaks a field rule - carrying the field path a form can mark, and
            no copy of what was submitted. All three answer in the one shape,
            `details["fields"]`: a field rule below `yaml`, and a document that
            never parsed against `yaml` itself, since the editor it was typed
            into is the only input there is to blame.
    """
    try:
        return AgentSpec.from_yaml(text)
    except ValidationError as exc:
        raise BadRequestError(
            message="This spec does not match the agent spec format",
            details={"fields": field_problems(exc.errors(), root="yaml")},
        ) from exc
    except yaml.YAMLError as exc:
        raise refused_field("yaml", _yaml_refusal(exc)) from exc
    except ValueError as exc:
        raise refused_field("yaml", str(exc)) from exc


_WORKFLOW_PERMS: dict[Perm, Perm] = {
    Perm.AGENTS_VIEW: Perm.WORKFLOWS_VIEW,
    Perm.AGENTS_CONFIGURATION: Perm.WORKFLOWS_VIEW,
    Perm.AGENTS_RUN: Perm.WORKFLOWS_RUN,
}
"""What reaching a workflow step's own agent asks of its workflow; any other
permission is a change, which only the step makes."""


def _platform_tool_approval_problems(ref: PlatformMcpServerRef) -> list[str]:
    """A per-tool approval the platform cannot honour as written.

    A name its server does not offer is the same silence as a capability's
    mistyped `tool_approval`: the tool the author meant to gate, or to let run,
    behaves as the binding's default and nobody is told. A `never` on a tool that
    always asks would be dropped at run time just as silently, unless the tool is
    one a conversation with the person may release (`WAIVABLE`).
    """
    # Imported here: the platform's tools reach workflow execution, whose node
    # handlers import this module back.
    from app.services.platform_mcp import agent_platform_tool_catalog

    catalog = agent_platform_tool_catalog()
    offered = {tool.name for tool in catalog}
    always = {tool.name for tool in catalog if tool.always_asks and not tool.waivable}
    problems: list[str] = []
    if unknown := sorted(set(ref.tool_approval) - offered):
        problems.append(
            f"This platform's server has no tool named {', '.join(unknown)} to set approval for"
        )
    if released := sorted(
        name for name, mode in ref.tool_approval.items() if mode == "never" and name in always
    ):
        problems.append(
            f"{', '.join(released)} always asks the person the agent runs for, "
            "so it cannot run freely"
        )
    return problems


class AgentRegistryService:
    """Manage an organization's agents."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        perm: Perm = Perm.AGENTS_CONFIGURATION,
        for_update: bool = False,
    ) -> Agent:
        """Fetch an agent the caller may reach, or report it as missing.

        A permission failure is reported as "not found" so agent ids cannot be
        probed by someone who merely belongs to the organization.
        """
        agent = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        if agent is None:
            raise NotFoundError(message="Agent not found", details={"agent_id": str(agent_id)})
        if agent.workflow_id is not None:
            allowed = await self._workflow_allows(ctx, agent, agent.workflow_id, perm)
        elif perm is Perm.AGENTS_CONFIGURATION:
            allowed = await self.may_view_configuration(ctx, agent)
        else:
            allowed = await resolve_access(self.db, ctx, agent, perm, resource_type=AGENT)
        if not allowed:
            raise NotFoundError(message="Agent not found", details={"agent_id": str(agent_id)})
        if for_update:
            agent = await agent_repo.get(
                self.db, agent_id, organization_id=ctx.organization_id, for_update=True
            )
            if agent is None or not await resolve_access(
                self.db, ctx, agent, perm, resource_type=AGENT
            ):
                raise NotFoundError(message="Agent not found", details={"agent_id": str(agent_id)})
        if perm not in _READ_PERMS and not PrincipalService.holds(ctx, Perm.ORG_SETTINGS):
            await self._refuse_the_assistant(agent)
            _refuse_system_agent_change(agent)
        return agent

    async def _workflow_allows(
        self, ctx: AuthContext, agent: Agent, workflow_id: UUID, perm: Perm
    ) -> bool:
        """Whether the caller may do `perm` to an agent a workflow step configures.

        The workflow owns it, so the workflow's access decides: seeing the agent
        is seeing the workflow, and running it is running the workflow. Changing
        it is refused here whoever asks - its spec is the step's, edited in the
        workflow and versioned with it, and an edit made anywhere else would be
        overwritten by the next run of the step.
        """
        workflow_perm = _WORKFLOW_PERMS.get(perm)
        if workflow_perm is None:
            raise BadRequestError(
                message="This agent is configured in its workflow step",
                details={
                    "agent_id": str(agent.id),
                    "workflow_id": str(agent.workflow_id),
                    "reason": "workflow_agent",
                },
            )
        workflow = await workflow_repo.get(
            self.db, workflow_id, organization_id=ctx.organization_id
        )
        return workflow is not None and await resolve_access(
            self.db, ctx, workflow, workflow_perm, resource_type=WORKFLOW
        )

    async def _refuse_the_assistant(self, agent: Agent) -> None:
        """Refuse changing the organization's assistant without `org:settings`.

        It is installed as an ordinary organization-wide agent, so a Builder's
        `agents:edit` reaches it through the generic routes - and everybody who
        opens the corner widget runs it with their own authority. Its spec is
        changed in the Builder, behind the gate `/assistant` has.

        Raises:
            AuthorizationError: The agent is the organization's assistant.
        """
        if await organization_assistant_repo.for_agent(self.db, agent.id) is not None:
            raise AuthorizationError(
                message="Only an administrator can change the AI Architect",
                details={"agent_id": agent.id, "reason": "architect_admin_only"},
            )

    async def publication_access(self, ctx: AuthContext, agent_id: UUID) -> tuple[Agent, bool]:
        """Resolve publication visibility and whether the caller can read settings.

        Configuration-only keys retain access. Discovery follows the public card's
        archive rule and never grants access to the settings behind a channel.
        """
        try:
            return await self.get(ctx, agent_id, perm=Perm.AGENTS_CONFIGURATION), True
        except NotFoundError:
            agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_VIEW)
            if agent.status == AgentStatus.ARCHIVED.value:
                raise
            return agent, False

    async def may_view_configuration(self, ctx: AuthContext, agent: Agent) -> bool:
        """Configuration authority is independent of permission to chat."""
        if agent.workflow_id is not None:
            return await self._workflow_allows(
                ctx, agent, agent.workflow_id, Perm.AGENTS_CONFIGURATION
            )
        return await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_CONFIGURATION, resource_type=AGENT
        )

    async def archived_connections(
        self, ctx: AuthContext, agent_id: UUID
    ) -> list[ArchivedConnectionRef]:
        """The archived organization MCP connections the agent's draft binds, in binding order.

        Open to whoever may read the agent's configuration, so a member who may not
        list the organization's archived connections still learns which of this
        agent's are skipped - and nothing about connections it does not bind.
        """
        agent = await self.get(ctx, agent_id)
        spec = AgentSpec.model_validate(agent.draft_spec)
        ids = [ref.connection_id for ref in spec.mcp_servers if isinstance(ref, OrgMcpServerRef)]
        rows = await mcp_connection_repo.get_org_scoped_by_ids(
            self.db, connection_ids=ids, organization_id=ctx.organization_id
        )
        return [
            ArchivedConnectionRef(id=row.id, name=row.name, archived_at=row.archived_at)
            for connection_id in ids
            if (row := rows.get(connection_id)) is not None and row.archived_at is not None
        ]

    async def may_see_hidden_calls(self, ctx: AuthContext, agent_id: UUID | None) -> bool:
        """Whether this reader sees the calls the agent's author hid, whole.

        The same authority that shows a run's full messages in its manifest. An
        agent that is gone, or in another organization, shows them to nobody.
        """
        if agent_id is None:
            return False
        agent = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        return agent is not None and await self.may_view_configuration(ctx, agent)

    async def card(self, ctx: AuthContext, agent_id: UUID) -> AgentCard:
        """A discoverable agent's public card; archived agents need configuration access."""
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_VIEW)
        if agent.status == AgentStatus.ARCHIVED.value and not await self.may_view_configuration(
            ctx, agent
        ):
            raise NotFoundError(message="Agent not found", details={"agent_id": str(agent_id)})
        starters = await agent_repo.published_starters(
            self.db, version_ids=[agent.current_version_id] if agent.current_version_id else []
        )
        version = (
            await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if agent.current_version_id is not None
            else None
        )
        return AgentCard(
            id=agent.id,
            slug=agent.slug,
            name=agent.name,
            description=agent.description,
            status=agent.status,
            kind=AgentKind(agent.kind),
            current_version_id=agent.current_version_id,
            current_version=version.version if version is not None else None,
            has_avatar=agent.has_avatar,
            avatar_color=agent.avatar_color,
            categories=agent.categories,
            tags=agent.tags,
            can_run=await self.may_run(ctx, agent),
            can_edit=await self.may_edit(ctx, agent),
            can_publish=await self.may_publish(ctx, agent),
            can_view_configuration=await self.may_view_configuration(ctx, agent),
            hides_tool_calls=await self._hides_tool_calls(agent),
            starters=starters.get(agent.current_version_id, []) if agent.current_version_id else [],
        )

    async def _hides_tool_calls(self, agent: Agent) -> bool:
        if agent.current_version_id is None:
            return False
        bindings = await agent_repo.published_bindings(
            self.db, version_ids=[agent.current_version_id]
        )
        return hides_tools(bindings.get(agent.current_version_id, []))

    async def may_run(self, ctx: AuthContext, agent: Agent) -> bool:
        """Whether this caller may run this agent - the floor to create a trigger on it.

        The per-resource counterpart to the `can_run` the listing fills in batch:
        the detail route reads it for one agent it already loaded. It resolves the
        run access the same way, through `resolve_access`, so a Viewer holding an
        explicit run grant reads true here where the role-level check would refuse
        them. The access call stays in the service rather than the route, which is
        the layering every other per-resource decision here already follows.
        """
        return await resolve_access(self.db, ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT)

    async def _may_change_assistant(self, ctx: AuthContext, agent: Agent) -> bool:
        """Whether the caller may change the org assistant (needs `org:settings`).

        Same rule as `_refuse_the_assistant` on write paths (F-211): affordances
        must not offer edit/publish the API then refuses.
        """
        if PrincipalService.holds(ctx, Perm.ORG_SETTINGS):
            return True
        return await organization_assistant_repo.for_agent(self.db, agent.id) is None

    async def may_edit(self, ctx: AuthContext, agent: Agent) -> bool:
        """Whether this caller may edit this agent - `may_run`'s counterpart for edit."""
        return (
            _may_change_system_agent(ctx, agent)
            and await self._may_change_assistant(ctx, agent)
            and await resolve_access(self.db, ctx, agent, Perm.AGENTS_EDIT, resource_type=AGENT)
        )

    async def may_publish(self, ctx: AuthContext, agent: Agent) -> bool:
        """Whether this caller may publish this agent - `may_run`'s counterpart for publish."""
        return (
            _may_change_system_agent(ctx, agent)
            and await self._may_change_assistant(ctx, agent)
            and await resolve_access(self.db, ctx, agent, Perm.AGENTS_PUBLISH, resource_type=AGENT)
        )

    async def detail_for(self, ctx: AuthContext, agent: Agent) -> AgentDetail:
        """Add the caller's effective permissions to an already-authorized agent response."""
        # ShippedAgentService composes this registry, so resolve it after module loading.
        from app.services.shipped_agents import ShippedAgentService

        can_edit = await self.may_edit(ctx, agent)
        can_publish = await self.may_publish(ctx, agent)
        return AgentDetail.model_validate(agent).model_copy(
            update={
                "can_run": await self.may_run(ctx, agent),
                "can_view_configuration": await self.may_view_configuration(ctx, agent),
                "hides_tool_calls": await self._hides_tool_calls(agent),
                "can_edit": can_edit,
                "can_publish": can_publish,
                "can_review_shipped_update": (
                    ShippedAgentService.reviewable(agent) and can_edit and can_publish
                ),
            }
        )

    async def _visible_scope(
        self, ctx: AuthContext, *, shared_with_me: bool
    ) -> tuple[Scope, list[UUID]]:
        """The caller's view scope and the grants needed for the selected listing."""
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_VIEW
        )
        if shared is not None:
            return PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW), shared
        if not shared_with_me:
            return Scope.ALL, []
        # A role that reaches everything never looks its grants up - but
        # "shared with me" is a question about grants and visibility, not
        # reach, and without them a Builder's answer would degenerate into
        # "the whole organization minus mine".
        grant_ids = await resource_grant_repo.list_shared_ids(
            self.db,
            organization_id=ctx.organization_id,
            subject_user_id=ctx.subject_id,
            resource_type=AGENT.key,
            minimum_level=GrantLevel.USE_ONLY,
        )
        return Scope.ALL, grant_ids

    async def any_visible(self, ctx: AuthContext) -> bool:
        """Whether the caller sees at least one agent: the listing's own scope, one row of it."""
        view_scope, grant_ids = await self._visible_scope(ctx, shared_with_me=False)
        agents, _total = await agent_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=view_scope,
            shared_ids=grant_ids,
            limit=1,
        )
        return bool(agents)

    async def accessible_delegates(
        self, ctx: AuthContext, *, exclude: frozenset[UUID]
    ) -> list[SubagentRef]:
        """Current published pins for a caller-opted-in delegation catalog.

        A person's own agents to run, or a routine author's: a fired routine
        offers what its creator may run now, and nothing for a publisher
        standing in for a visitor.
        """
        if not ctx.runs_for_member:
            return []
        grants = await visible_resource_ids(self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_RUN)
        cursor: UUID | None = None
        refs: list[SubagentRef] = []
        while True:
            page = await agent_repo.delegation_candidates(
                self.db,
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                view_scope=PrincipalService.scope_for(ctx, Perm.AGENTS_RUN),
                shared_ids=grants or [],
                after=cursor,
            )
            if not page:
                return refs
            for agent in page:
                if (
                    agent.id not in exclude
                    and agent.current_version_id is not None
                    and await self.may_run(ctx, agent)
                ):
                    refs.append(
                        SubagentRef(agent_id=agent.id, agent_version_id=agent.current_version_id)
                    )
            cursor = page[-1].id

    async def list_labels(
        self,
        ctx: AuthContext,
        *,
        shared_with_me: bool = False,
        include_archived: bool = False,
        kind: AgentKind = AgentKind.AGENT,
    ) -> tuple[list[str], list[str]]:
        """The categories and tags the listing can be filtered to, for the caller.

        Scoped exactly like `list_agents` and unaffected by its filter and paging.
        """
        view_scope, grant_ids = await self._visible_scope(ctx, shared_with_me=shared_with_me)
        archive_ids = (
            await visible_resource_ids(
                self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_CONFIGURATION
            )
            if include_archived
            else None
        )
        return await agent_repo.list_visible_labels(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=view_scope,
            shared_ids=grant_ids,
            shared_with_me=shared_with_me,
            include_archived=include_archived,
            archive_shared_ids=archive_ids,
            archive_owner=PrincipalService.scope_for(ctx, Perm.AGENTS_CONFIGURATION) >= Scope.OWN,
            kind=kind,
        )

    async def list_agents(
        self,
        ctx: AuthContext,
        *,
        shared_with_me: bool = False,
        include_archived: bool = False,
        kind: AgentKind = AgentKind.AGENT,
        categories: Sequence[str] = (),
        tags: Sequence[str] = (),
        project_id: UUID | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[AgentRead], int]:
        """Agents visible to the caller under their role scope and grants.

        `shared_with_me` narrows to what was deliberately shared with them -
        org-visible or explicitly granted, and not their own. One `kind` is
        listed at a time: the agents people use, or the judges.

        `categories`/`tags` are the raw discovery-filter query params. They are
        folded once here with the tolerant query normalizer (over-length items
        dropped, capped per facet, never raising) and threaded to `list_visible`,
        which overlaps them against the row - a narrowing on top of the isolation
        the query already enforces.

        A facet where every supplied value was invalid (too long, once folded)
        normalizes to `None`, not `[]`: it must not fall back to "no predicate"
        and broaden into an unfiltered listing, so that case returns empty here
        rather than reaching `list_visible` at all.
        """
        norm_categories = normalize_labels_query(list(categories), max_items=MAX_CATEGORIES)
        norm_tags = normalize_labels_query(list(tags), max_items=MAX_TAGS)
        if norm_categories is None or norm_tags is None:
            return [], 0
        view_scope, grant_ids = await self._visible_scope(ctx, shared_with_me=shared_with_me)
        archive_ids = (
            await visible_resource_ids(
                self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_CONFIGURATION
            )
            if include_archived
            else None
        )
        member_ids = None
        if project_id is not None:
            from app.db.models.project_resource import ProjectResourceKind
            from app.services.project_resources import ProjectResourceService

            member_ids = await ProjectResourceService(self.db).member_ids(
                ctx, project_id, ProjectResourceKind.AGENT
            )
        agents, total = await agent_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=view_scope,
            shared_ids=grant_ids,
            shared_with_me=shared_with_me,
            include_archived=include_archived,
            archive_shared_ids=archive_ids,
            archive_owner=PrincipalService.scope_for(ctx, Perm.AGENTS_CONFIGURATION) >= Scope.OWN,
            kind=kind,
            categories=norm_categories,
            tags=norm_tags,
            **({"only_ids": member_ids} if project_id is not None else {}),
            skip=skip,
            limit=limit,
        )
        # How far each agent reaches, one grouped query per question rather than
        # one per row: the gallery card says "shared with 3" and "on Slack", and
        # twenty cards must not mean forty queries.
        agent_ids = [agent.id for agent in agents]
        shared_counts = await resource_grant_repo.count_for_resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=AGENT.key,
            resource_ids=agent_ids,
        )
        surfaces = await agent_exposure_repo.active_surfaces_for_agents(
            self.db, organization_id=ctx.organization_id, agent_ids=agent_ids
        )
        version_ids = [agent.current_version_id for agent in agents if agent.current_version_id]
        budget_caps = await agent_repo.published_budget_caps(self.db, version_ids=version_ids)
        starters = await agent_repo.published_starters(self.db, version_ids=version_ids)
        hidden_starters = await agent_repo.published_hidden_starters(
            self.db, version_ids=version_ids
        )
        starter_icons = await agent_repo.published_starter_icons(self.db, version_ids=version_ids)
        starter_titles = await agent_repo.published_starter_titles(self.db, version_ids=version_ids)
        published_capabilities = await agent_repo.published_capabilities(
            self.db, version_ids=version_ids
        )
        bindings = await agent_repo.published_bindings(self.db, version_ids=version_ids)
        coding_agents = await agent_repo.published_coding_agents(self.db, version_ids=version_ids)
        local_workspaces = await agent_repo.published_local_workspaces(
            self.db, version_ids=version_ids
        )
        personal_model_keys = await agent_repo.published_personal_model_keys(
            self.db, version_ids=version_ids
        )
        profile_ids = await agent_repo.published_model_profiles(self.db, version_ids=version_ids)
        profiles = (
            await credential_repo.get_profiles_by_ids(
                self.db, list(set(profile_ids.values())), organization_id=ctx.organization_id
            )
            if profile_ids
            else {}
        )
        compaction_windows = await agent_repo.published_compaction_windows(
            self.db, version_ids=version_ids
        )
        windows = {
            version_id: _window_of(profiles.get(profile_id))
            for version_id, profile_id in profile_ids.items()
        } | compaction_windows
        published_models = _published_models(profile_ids, profiles)
        # Which of these the caller may run, in one grant query for the page - the
        # floor for offering "new trigger" on a card. A grant widens it per row, so
        # a Viewer shared run on one agent sees the control there and nowhere else.
        configurable = await accessible_ids(
            self.db, ctx, agents, Perm.AGENTS_CONFIGURATION, resource_type=AGENT
        )
        runnable = await accessible_ids(self.db, ctx, agents, Perm.AGENTS_RUN, resource_type=AGENT)
        changeable = [agent for agent in agents if _may_change_system_agent(ctx, agent)]
        editable = await accessible_ids(
            self.db, ctx, changeable, Perm.AGENTS_EDIT, resource_type=AGENT
        )
        publishable = await accessible_ids(
            self.db, ctx, changeable, Perm.AGENTS_PUBLISH, resource_type=AGENT
        )
        groups = await groups_sharing(
            self.db, ctx, resource_type=AGENT, resource_ids=[agent.id for agent in agents]
        )
        departments = await groups_sharing(
            self.db,
            ctx,
            resource_type=AGENT,
            resource_ids=[key for key, names in groups.items() if names],
            member_only=True,
        )
        assistant = (
            await organization_assistant_repo.get(self.db, ctx.organization_id)
            if any(
                agent.shipped_template and agent.shipped_template.get("key") == ARCHITECT
                for agent in agents
            )
            or not PrincipalService.holds(ctx, Perm.ORG_SETTINGS)
            else None
        )
        if assistant is not None and not PrincipalService.holds(ctx, Perm.ORG_SETTINGS):
            # F-211: listing affordances match the assistant refusal on get.
            editable.discard(assistant.agent_id)
            publishable.discard(assistant.agent_id)
        rows = [
            AgentRead(
                id=agent.id,
                slug=agent.slug,
                name=agent.name,
                description=agent.description,
                status=agent.status,
                visibility=agent.visibility,
                owner_user_id=agent.owner_user_id,
                current_version_id=agent.current_version_id,
                system_key=agent.system_key,
                kind=AgentKind(agent.kind),
                has_avatar=agent.has_avatar,
                avatar_color=agent.avatar_color,
                categories=agent.categories,
                tags=agent.tags,
                can_run=agent.id in runnable,
                can_view_configuration=agent.id in configurable,
                hides_tool_calls=hides_tools(bindings.get(agent.current_version_id, []))
                if agent.current_version_id
                else False,
                can_edit=agent.id in editable,
                can_publish=agent.id in publishable,
                is_starter=bool(
                    agent.shipped_template
                    and agent.shipped_template.get("key") == agent_templates.STARTER_TEMPLATE
                ),
                setup_required=_answers_with_setup(
                    agent,
                    is_assistant=assistant is not None
                    and assistant.enabled
                    and assistant.agent_id == agent.id,
                    published_with_model=agent.current_version_id in profile_ids,
                ),
                shared_user_count=shared_counts.get(agent.id, 0) if agent.id in configurable else 0,
                my_departments=departments.get(agent.id, []),
                shared_groups=groups[agent.id] if agent.id in configurable else [],
                channels=surfaces.get(agent.id, []) if agent.id in configurable else [],
                budget_monthly_usd=(
                    budget_caps.get(agent.current_version_id)
                    if agent.current_version_id and agent.id in configurable
                    else None
                ),
                context_window_tokens=(
                    windows.get(agent.current_version_id) if agent.current_version_id else None
                ),
                compaction_window_override=(
                    compaction_windows.get(agent.current_version_id)
                    if agent.current_version_id
                    else None
                ),
                published_capabilities=[
                    capability
                    for capability in published_capabilities.get(agent.current_version_id, [])
                    if agent.id in configurable
                    or capability
                    in {"sandbox", "browser_use", "computer_use", "subagents", "visuals"}
                ]
                if agent.current_version_id
                else [],
                local_coding_agent=_local_coding_agent(
                    coding_agents.get(agent.current_version_id)
                    if agent.current_version_id
                    else None
                ),
                personal_coding_harness=_personal_coding_harness(
                    coding_agents.get(agent.current_version_id)
                    if agent.current_version_id
                    else None
                ),
                local_workspace=agent.current_version_id in local_workspaces,
                personal_model_key=agent.current_version_id in personal_model_keys,
                published_model=(
                    published_models.get(agent.current_version_id)
                    if agent.current_version_id and agent.id in configurable
                    else None
                ),
                starters=(
                    starters.get(agent.current_version_id, []) if agent.current_version_id else []
                ),
                show_starters=agent.current_version_id not in hidden_starters,
                starter_titles=(
                    starter_titles.get(agent.current_version_id, {})
                    if agent.current_version_id
                    else {}
                ),
                starter_icons=(
                    starter_icons.get(agent.current_version_id, {})
                    if agent.current_version_id
                    else {}
                ),
                created_at=agent.created_at,
                updated_at=agent.updated_at,
            )
            for agent in agents
        ]
        return rows, total

    async def _installed_name(self, template: agent_templates.AgentTemplate) -> str:
        """The name a template installs under: the deployment's own for the starter.

        The starter is the organization's general assistant, so it carries the name
        an operator gave this deployment rather than the product's. Every other
        template keeps the name it ships with.
        """
        if template.key != agent_templates.STARTER_TEMPLATE:
            return template.name
        return await DeploymentSettingsService(self.db).app_name_or(template.name)

    async def templates(self, ctx: AuthContext) -> AgentTemplateCatalog:
        """The shipped agent templates, with what this organization already has.

        `installed` is a slug match, because the slug is what an install would
        collide on - two agents cannot share one, since a slug is how an agent is
        mentioned in a channel. The starter is listed under the name it installs
        with, and keeps the template's own slug whatever that name is.
        """
        taken = await agent_repo.list_slugs(self.db, organization_id=ctx.organization_id)
        names = {
            template.key: await self._installed_name(template)
            for industry in agent_templates.catalog()
            for template in industry.templates
        }
        return AgentTemplateCatalog(
            industries=[
                TemplateIndustryRead(
                    id=industry.id,
                    templates=[
                        AgentTemplateRead(
                            key=template.key,
                            name=names[template.key],
                            slug=slugify(template.name),
                            avatar_url=(
                                "data:image/png;base64,"
                                + b64encode(template.avatar.read_bytes()).decode("ascii")
                                if template.avatar is not None
                                else None
                            ),
                            description=template.description,
                            capabilities=[binding["id"] for binding in template.capabilities],
                            skills=list(template.skills),
                            mcp=list(template.mcp),
                            attach=list(template.attach),
                            budget_usd=template.budget_usd,
                            installed=slugify(template.name) in taken,
                        )
                        for template in industry.templates
                    ],
                )
                for industry in agent_templates.catalog()
            ]
        )

    async def template_skills(
        self,
        ctx: AuthContext,
        template: agent_templates.AgentTemplate,
        *,
        install_missing: bool = True,
    ) -> list[Skill]:
        """The skills a template expects, installed where missing and readable by `ctx`.

        Shared by a template install and the AI Architect's own install (#2069), so
        both bind exactly the skills a person installing the template would get.
        """
        # A bundled skill is seeded into every organization when it is created,
        # so there is nothing to install - only a row to find by its name.
        # Everything else is a gallery key and is installed first.
        bundled = {
            key: entry.name
            for key in template.skills
            if (entry := skill_library.get(key)) is not None
        }
        gallery_keys = [key for key in template.skills if key not in bundled]
        if gallery_keys and install_missing:
            await SkillService(self.db).install_gallery(ctx, gallery_keys)

        wanted = sorted(
            {
                *bundled.values(),
                *(
                    entry.name
                    for gallery_key in gallery_keys
                    if (entry := skill_library.gallery_get(gallery_key)) is not None
                ),
            }
        )
        # Only rows the installer may read: a copy its owner made private since
        # it was seeded would otherwise be bound, reported as installed, and then
        # refused at publish as a skill that does not exist - the check publish
        # makes, made here first.
        skills: list[Skill] = []
        keys_by_name = {name: key for key, name in bundled.items()}
        for name in wanted:
            row = await skill_repo.get_by_name(self.db, name, organization_id=ctx.organization_id)
            if row is None or not await resolve_access(
                self.db, ctx, row, Perm.SKILLS_VIEW, resource_type=SKILL
            ):
                continue
            entry = skill_library.get(keys_by_name[name]) if name in keys_by_name else None
            if entry is not None and not await SkillService(self.db).trusted_template_copy(
                row, entry
            ):
                raise BadRequestError(
                    message="A skill has the same name as a bundled skill but no trusted installation receipt. An administrator must review or refresh it before using this template.",
                    details={"skill_id": str(row.id)},
                )
            skills.append(row)
        return skills

    async def _from_the_starter(self, ctx: AuthContext, spec: AgentSpec) -> AgentSpec:
        """A new agent made what the starter agent is, for the console's New agent (#2301).

        It starts as the organization's own AgenticOS agent does: its
        instructions, which lead with the agent's own `{{agent_name}}`, and
        whatever of its common capabilities, skills, platform tools, starters, budget
        and unattended approval the caller left empty. Computer use, browser and coding remain explicit choices
        outside the shipped AgenticOS. The author then edits the first paragraph and
        switches off what this agent should not do. Asked for rather than implied
        by an empty spec: an integration creating a bare agent over the API is
        not asking for a sandbox, the platform's tools and a budget.
        """
        template = agent_templates.get(agent_templates.STARTER_TEMPLATE)
        if template is None:  # pragma: no cover - the template ships with the image
            return spec
        update: dict[str, Any] = {
            "instructions": spec.instructions
            if spec.instructions.strip()
            else template.instructions
        }
        if not spec.capabilities:
            update["capabilities"] = list(
                agent_templates.starter_capabilities(
                    container_workspace=await SandboxConnectionService(self.db).can_provide(
                        ctx.organization_id
                    )
                ).values()
            )
        if not spec.mcp_servers:
            update["mcp_servers"] = list(template.mcp_servers)
        if not spec.skill_ids:
            from app.services.shipped_agents import ShippedAgentService

            await ShippedAgentService(self.db).ensure_skills(ctx.organization_id)
            update["skill_ids"] = [row.id for row in await self.template_skills(ctx, template)]
        if spec.show_starters and not spec.starters:
            update["starters"] = list(template.starters)
        if spec.budget is None and template.budget_usd is not None:
            update["budget"] = {"monthly_usd": template.budget_usd}
        if "unattended_approval" not in spec.model_fields_set:
            update["unattended_approval"] = template.unattended_approval
        return AgentSpec.model_validate({**spec.model_dump(), **update})

    async def install_template(
        self, ctx: AuthContext, key: str, *, visibility: Visibility = Visibility.ORG
    ) -> TemplateInstallResult:
        """Create a draft agent from a shipped template, with its skills.

        Visible to the organization, as an agent from the create form is. The
        reason `create` defaults to private - a copy must not publish somebody's
        private instructions to the tenant - does not reach a template: its
        instructions ship with the product. Installed private, every template
        agent had to be found and re-shared by hand before a colleague could see it.

        A **draft**, deliberately. The template cannot name a model - this
        platform has no organization-wide default, because a model an agent did
        not choose is one somebody else's change can swap underneath it - and it
        cannot name a knowledge collection it has never seen. Publishing an agent
        missing either would produce answers from nowhere, confidently. `create`
        does start it on the organization's model when there is only one.

        The skills it expects are installed first, from the gallery, and skipped
        where the organization already has them. A bundled skill is bound where
        the organization still has it, and left out where somebody deleted it. Its MCP suggestions are returned
        rather than bound: a connection needs somebody to authorise it.

        Raises:
            NotFoundError: If no such template ships with this deployment.
            AlreadyExistsError: If the slug is taken - which is what installing
                the same template twice would do, and the second agent would be
                indistinguishable from the first in a channel.
        """
        template = agent_templates.get(key)
        if template is None:
            raise NotFoundError(message="No such agent template", details={"key": key})

        rows = await self.template_skills(ctx, template)

        spec = AgentSpec(
            name=await self._installed_name(template),
            description=template.description,
            instructions=template.instructions,
            capabilities=agent_templates.for_this_deployment(
                template.capabilities,
                container_workspace=await SandboxConnectionService(self.db).can_provide(
                    ctx.organization_id
                ),
            ),
            mcp_servers=list(template.mcp_servers),
            skill_ids=[row.id for row in rows],
            budget=(
                BudgetSpec(monthly_usd=template.budget_usd)
                if template.budget_usd is not None
                else None
            ),
            unattended_approval=template.unattended_approval,
            starters=list(template.starters),
        )
        agent = await self.create(ctx, spec, visibility=visibility, slug=slugify(template.name))
        if key in ("general/agenticos", "general/platform-assistant"):
            from app.services.agent_defaults import baseline

            await agent_repo.update(
                self.db,
                agent=agent,
                update_data={
                    "shipped_template": baseline(key, AgentSpec.model_validate(agent.draft_spec)),
                },
            )
        if template.avatar is not None:
            image = template.avatar.read_bytes()
            self._validate_avatar(image, "image/png")
            agent = await self._write_avatar(agent, file_data=image, content_type="image/png")
        return TemplateInstallResult(
            agent_id=agent.id,
            slug=agent.slug,
            name=agent.name,
            skills_installed=sorted(row.name for row in rows),
            attach=list(template.attach),
            suggested_mcp=list(template.mcp),
        )

    async def create(
        self,
        ctx: AuthContext,
        spec: AgentSpec,
        *,
        # The least-exposing value, deliberately. `org` is what a person picks in
        # the create form, and `AgentCreate.visibility` carries that choice to the
        # route - so the default here only ever reaches the callers that make an
        # agent without anybody choosing: a clone and a promoted specialist.
        # Defaulting those to `org` published a copy of a private agent to the
        # whole tenant, which is what a colleague then read the instructions out
        # of. A template install passes `org` itself: its instructions ship with
        # the product.
        visibility: Visibility = Visibility.PRIVATE,
        categories: list[str] | None = None,
        tags: list[str] | None = None,
        group_ids: list[UUID] | None = None,
        user_ids: list[UUID] | None = None,
        from_starter: bool = False,
        choose_model: bool = True,
        pipeline_kind: AgentKind | None = None,
        preserve_monetary_terms: bool = False,
        slug: str | None = None,
    ) -> Agent:
        """Create an agent in draft.

        Visible to the organization unless the caller says otherwise. An agent is
        a thing a company builds, and one nobody else can see is the exception -
        it used to be the rule, so every agent was made invisible and then shared
        by hand, which meant the second person to look for it was told it did not
        exist. A draft cannot run and cannot be reached by an exposure either
        way, so what this decides is who can find it, not what it can do.

        A spec that names no model starts on the organization's only model, when
        it has exactly one an agent can run on (`_only_model`, #2483), so the
        first publish does not stop at Model. With none or several it stays empty.
        `choose_model=False` leaves it empty for a caller that picks the model
        itself: the organization assistant, which reads a model in its draft as
        one somebody chose for it.

        `slug` is the handle when it should not follow the name: a template
        installed under the deployment's own name keeps the handle it ships
        with, which is what fixed lookups of the starter find it by.

        Raises:
            AlreadyExistsError: If the derived slug is taken. Slugs are how agents are
                mentioned in Slack, so silently disambiguating one would route
                messages to the wrong agent.
            BadRequestError: If the organization already holds as many agents as
                the deployment allows. Null is no ceiling, which is what a
                deployment that has never set one has - see
                `DeploymentSettings.max_agents_per_organization`.
        """
        if pipeline_kind is None:
            await self._refuse_past_the_ceiling(ctx)
        elif pipeline_kind == AgentKind.AGENT:
            raise ValueError("A pipeline identity must have a helper kind")
        spec = await MonetaryService(self.db).agent_budget(
            ctx.organization_id, spec, preserve_terms=preserve_monetary_terms
        )
        if from_starter:
            spec = await self._from_the_starter(ctx, spec)
        elif not spec.instructions.strip():
            spec = _with_starter_instructions(spec)
        spec = _without_unselectable(spec)
        if choose_model and spec.model_profile_id is None:
            spec = spec.model_copy(update={"model_profile_id": await self._only_model(ctx)})

        slug = slug or slugify(spec.name)
        if await agent_repo.get_by_slug(self.db, slug, organization_id=ctx.organization_id):
            raise AlreadyExistsError(
                message=(
                    f"The handle @{slug} is already taken. It is derived from the name and "
                    "is what an @mention resolves to, so it has to be unique and cannot be "
                    "changed later - give this agent a name that produces a different handle."
                ),
                # The handle, not the input that produced it: a conflict is a
                # fact about a row, and which of its own fields derived the
                # taken value is the form's to say - `submitFailure`'s
                # `identifiedBy`, in `frontend/src/lib/api-error.ts` (#891).
                details={"slug": slug},
            )

        # As a draft save does: a delete of a skill this agent binds either finishes first
        # or waits for this agent and then sees it.
        await skill_repo.hold(self.db, bound_skill_ids(spec), organization_id=ctx.organization_id)
        agent = await agent_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            slug=slug,
            name=spec.name,
            description=spec.description,
            draft_spec=spec.model_dump(mode="json"),
            owner_user_id=ctx.user_id,
            created_by_user_id=ctx.user_id,
            visibility=visibility.value,
            categories=categories or [],
            tags=tags or [],
        )
        if pipeline_kind is not None:
            agent = await agent_repo.update(
                self.db, agent=agent, update_data={"kind": pipeline_kind.value}
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.created",
            target_type="agent",
            target_id=str(agent.id),
            details={"slug": slug, "name": spec.name},
        )
        if group_ids or user_ids:
            await SharingService(self.db).restrict_to(
                ctx,
                agent,
                resource_type=AGENT,
                level=GrantLevel.USE_ONLY,
                group_ids=group_ids or [],
                user_ids=user_ids or [],
            )
        return agent

    async def _only_model(self, ctx: AuthContext) -> UUID | None:
        """The model a new agent starts on, when the organization has only one (#2483).

        Only one: with two, which of them an agent runs on is a choice about cost
        and quality that belongs to its author, so the draft stays empty and
        publish asks for it. One means a profile `usable_for_agents` - a chat
        model with a key, or a self-hosted one saved to run without one (#2478) -
        that publish would also accept as it stands, fallback chain included, so
        the agent publishes without anybody opening Model. Never one a run on
        which can reach a ChatGPT sign-in, as the model or a fallback
        (`choosable_for_others`, #2545): that is one person's subscription, not
        the organization's to hand out. It still counts towards "only one",
        because it is a model the author could deliberately pick.

        Written into the draft, not resolved at run time: there is still no
        organization-wide default, and the agent's own history says which model
        it was published on.
        """
        # Before the read rather than at the insert, where `agent_repo.create`
        # takes it too: a profile deleted in between would be written into the
        # draft as a dangling id (#2478).
        await hold_subject_shared(self.db, LockScope.MODEL_PROFILE_REFERENCES, ctx.organization_id)
        # Counted after publish's own check, so a broken profile beside a good
        # one does not make two. A sign-in is counted without it: it is a model
        # the author could pick, and whose it is to spend is decided at run time.
        profiles = await credential_repo.list_profiles(self.db, organization_id=ctx.organization_id)
        candidates = [
            profile
            for profile in profiles
            if usable_for_agents(profile)
            and (is_sign_in(profile) or not await self.model_profile_problems(ctx, profile.id))
        ]
        if len(candidates) != 1:
            return None
        (only,) = candidates
        if not choosable_for_others(only, {p.id: p for p in profiles}):
            return None
        return only.id

    async def clone(self, ctx: AuthContext, agent_id: UUID, *, name: str | None = None) -> Agent:
        """Copy an agent's draft into a new agent, in draft.

        What is copied is the draft spec and nothing else. The copy starts with
        no versions, no grants and no exposures, owned by whoever cloned it -
        because every one of those is a statement about *that* agent that nobody
        has made about this one. Inheriting the shares alone would hand a copy
        to an audience who never saw it published.

        Cloning creates, so it needs the role that may create. A grant on the
        source widens what its holder may do *to the source*; it has never meant
        they may add agents to the organization, and reading this as edit-on-a-row
        would let a Viewer with one shared agent fill the registry.

        Raises:
            AuthorizationError: If the caller's role may not create agents.
            AlreadyExistsError: If the derived handle is taken.
        """
        source = await self.get(ctx, agent_id)
        if not PrincipalService.holds(ctx, Perm.AGENTS_CREATE):
            raise AuthorizationError(
                message="Cloning an agent creates one, which your role does not allow"
            )

        spec = AgentSpec.model_validate(
            {**source.draft_spec, "name": name or await self._free_copy_name(ctx, source.name)}
        )
        clone = await self.create(ctx, spec, preserve_monetary_terms=True)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.cloned",
            target_type="agent",
            target_id=str(clone.id),
            details={"source_agent_id": str(source.id), "source_slug": source.slug},
        )
        return clone

    async def promote_specialist(
        self,
        ctx: AuthContext,
        specialist: SpecialistSpec,
        *,
        fallback_model_profile_id: UUID | None,
    ) -> Agent:
        """Turn a specialist into a draft agent, owned by whoever promoted it.

        The only honest way to keep a specialist. A delegate is published and an
        inline specialist lives in its parent, but a dynamic one - written by a model
        mid-run - is persisted nowhere, deliberately, because keeping a specialist
        means publishing an agent and that is a person's action. Without this the
        workaround is retyping instructions out of a chat log, which produces an
        agent whose provenance nobody can see; this is the exit that keeps
        "nothing is persisted" a design rather than an obstacle.

        It creates a draft and stops there - `SpecialistSpec.to_agent_spec` reaching
        a `create` rather than the `build_agent` a delegation uses. It does not
        publish, does not pin the new agent as a delegate of any parent, and does not
        touch the specialist it came from: each of those is a separate decision the
        author makes next, with the normal validation in front of it.

        Creating needs the role that may create, so the route gates on
        `AGENTS_EDIT` exactly as `create` does - a specialist a model invented inside
        someone else's run does not become the promoter's agent for free, and does
        not become anyone's without that permission. The draft is owned by
        `ctx.user_id`, because `create` is.
        """
        spec = specialist.to_agent_spec(fallback_model_profile_id=fallback_model_profile_id)
        agent = await self.create(ctx, spec)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.promoted_from_specialist",
            target_type="agent",
            target_id=str(agent.id),
            details={"slug": agent.slug, "specialist": specialist.name},
        )
        return agent

    async def _free_copy_name(self, ctx: AuthContext, base: str) -> str:
        """A "(copy)" name whose handle nobody has taken yet.

        Cloning twice is ordinary, and the second one has no name field to
        correct - the name is derived, so refusing it with "pick another name"
        would be asking for something the caller was never offered. Numbering
        stops at :data:`_MAX_COPIES`, after which `create` raises and says the
        handle is taken, which by then is the honest answer.
        """
        for attempt in range(1, _MAX_COPIES + 1):
            candidate = _copy_name(base, attempt)
            taken = await agent_repo.get_by_slug(
                self.db, slugify(candidate), organization_id=ctx.organization_id
            )
            if taken is None:
                return candidate
        return _copy_name(base, _MAX_COPIES)

    async def draft_revision(self, ctx: AuthContext, agent_id: UUID) -> AgentDraftRevision:
        """Expose a base token without requiring read authority or returning draft content."""
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        return AgentDraftRevision(
            draft_revision=agent_draft_revision(AgentSpec.model_validate(agent.draft_spec))
        )

    async def save_draft(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        spec: AgentSpec,
        *,
        expected_revision: str | None = None,
    ) -> Agent:
        """Store an edited spec without making it live.

        Deliberately does not validate references: half-finished configuration
        must be saveable, or the Builder becomes a form you cannot leave.
        Validation is publish's job. A system agent's draft is the exception in
        one respect: what it may never use is refused here, since no amount of
        finishing would make it publishable; what it still lacks - instructions,
        room for its answer - waits for publish like any other gap.

        Raises:
            BadRequestError: A system agent's spec holds what it may never use.
            ConflictError: The client's base draft changed. Nothing is written.

        External draft replacements require expected_revision at the route.
        Server-side commands already owning the current draft may omit it.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        if expected_revision is not None:
            self._check_draft_revision(
                AgentSpec.model_validate(agent.draft_spec), expected_revision
            )
        spec = await MonetaryService(self.db).agent_budget(
            ctx.organization_id, spec, previous=AgentSpec.model_validate(agent.draft_spec)
        )
        spec = _without_unselectable(spec)
        await skill_repo.hold(self.db, bound_skill_ids(spec), organization_id=ctx.organization_id)
        if agent.kind != AgentKind.AGENT.value:
            _refuse_system_parts(unusable_parts(spec))
        return await agent_repo.update(
            self.db,
            agent=agent,
            update_data={
                "draft_spec": spec.model_dump(mode="json"),
                "name": spec.name,
                "description": spec.description,
            },
        )

    @staticmethod
    def _check_draft_revision(current: AgentSpec, expected_revision: str) -> None:
        if expected_revision != agent_draft_revision(current):
            raise ConflictError(
                message="The draft changed elsewhere. Reload the latest draft before saving.",
                details={"reason": "draft_changed"},
            )

    async def discard_draft(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        expected_revision: str,
        expected_version_id: UUID,
    ) -> Agent:
        """Replace only the draft with the latest published spec the editor confirmed.

        Hold the same lock as save and publish, and check both revisions before
        writing. Publication and environment pointers are not changed.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        # Unlike a save's response, the returned draft contains a spec the caller
        # did not supply. An edit-only API key must not use this as a read.
        if not await self.may_view_configuration(ctx, agent):
            raise NotFoundError(message="Agent not found", details={"agent_id": str(agent_id)})
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message="An archived agent's draft cannot be discarded",
                details={"agent_id": agent.id},
            )
        current = AgentSpec.model_validate(agent.draft_spec)
        self._check_draft_revision(current, expected_revision)
        latest = await agent_repo.newest_version(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        if latest is None:
            raise BadRequestError(
                message="This agent has no published version to return to",
                details={"agent_id": agent.id},
            )
        if latest.id != expected_version_id:
            raise ConflictError(
                message="The latest published version changed. Review it before discarding.",
                details={"reason": "published_version_changed"},
            )
        published = AgentSpec.model_validate(latest.spec)
        if agent_draft_revision(current) == agent_draft_revision(published):
            return agent
        await skill_repo.hold(
            self.db, bound_skill_ids(published), organization_id=ctx.organization_id
        )
        updated = await agent_repo.update(
            self.db,
            agent=agent,
            update_data={
                "draft_spec": latest.spec,
                "name": published.name,
                "description": published.description,
            },
        )
        batch = await authoring_repo.get_open_batch(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id, lock=True
        )
        if batch is not None:
            await authoring_repo.close_batch(self.db, batch=batch, status=BatchStatus.SUPERSEDED)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.draft_discarded",
            target_type="agent",
            target_id=str(agent.id),
            details={"version": latest.version},
        )
        return updated

    async def import_spec(
        self, ctx: AuthContext, agent_id: UUID, text: str, *, expected_revision: str | None = None
    ) -> Agent:
        """Replace the draft with a spec exported into a client's own repository.

        The parse happens before the agent is read. What it refuses depends only
        on the document the caller sent, so putting it first leaks nothing about
        which agents exist and answers somebody iterating on a file without
        opening a transaction against a row they were never going to write.

        Raises:
            BadRequestError: If the document does not parse, is not a mapping, or
                breaks a field rule.
        """
        return await self.save_draft(
            ctx, agent_id, _parse_spec_yaml(text), expected_revision=expected_revision
        )

    async def _attachment_reader_problems(
        self, ctx: AuthContext, connection_id: UUID, *, agent_id: UUID | None
    ) -> _SpecProblems:
        """The document parser an agent reads its attachments with, refused while publishing.

        Refused here rather than at the first upload, which would otherwise fail a
        person's file with a reason only the agent's author can fix.
        """
        try:
            connection = await IngestionConfigService(self.db).document_parser_service(
                ctx.organization_id, connection_id, name_field=False
            )
        except BadRequestError as refused:
            return _SpecProblems.at("attachment_reader.connection_id", refused.message)
        refusal = await self.keyed_reader_refusal(ctx, agent_id, connection)
        if refusal is not None:
            return _SpecProblems.at("attachment_reader.connection_id", refusal)
        return _SpecProblems()

    async def keyed_reader_refusal(
        self, ctx: AuthContext, agent_id: UUID | None, connection: ServiceConnection
    ) -> str | None:
        """Why `ctx` may not name this parser connection as the agent's reader, if not.

        A connection that carries a key is named only with `connections:view`, as a
        collection names one (Codex on #3991): the reads use its key. One the agent's
        published version already reads with stays usable by whoever edits it.
        """
        if PrincipalService.holds(ctx, Perm.CONNECTIONS_VIEW) or connection.secret_id is None:
            return None
        if connection.id == await self._published_reader(ctx, agent_id):
            return None
        return "Naming a keyed document parser connection requires connections:view"

    async def _published_reader(self, ctx: AuthContext, agent_id: UUID | None) -> UUID | None:
        """The parser connection the agent's published version reads attachments with."""
        if agent_id is None:
            return None
        agent = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        if agent is None or agent.current_version_id is None:
            return None
        version = await agent_repo.get_version(
            self.db, agent.current_version_id, organization_id=ctx.organization_id
        )
        if version is None:
            return None
        reader = AgentSpec.model_validate(version.spec).attachment_reader
        return None if reader is None else reader.connection_id

    async def validate_spec(
        self,
        ctx: AuthContext,
        spec: AgentSpec,
        *,
        agent_id: UUID | None = None,
        decision_model: bool = False,
    ) -> None:
        """Check every reference a spec makes, and report all problems at once.

        Reporting all of them matters: fixing a form one error per round trip is
        the difference between a Builder people use and one they avoid.

        `agent_id` is which agent this spec belongs to, and it is what makes a
        delegation cycle visible: `A -> B -> A` is created by the publish that
        adds the pin, so the walk has to know that the spec in hand is A's - B's
        stored version says nothing about a pin that does not exist yet. All
        three callers pass it - both publish paths and the draft check - so every
        one of them reports a cycle that closes on the agent in hand. Omitted, the
        walk still finds a loop that closes anywhere *below* this agent, because
        that one is visible in the delegates' own stored specs; only a cycle
        through the root goes unseen. That is the whole of what the default costs.

        Args:
            ctx: Who is publishing. Every reference is checked against *their*
                access, not the organization's, so binding a collection or a key
                cannot lend out something the publisher cannot read themselves.
            spec: The spec to check. Its inline specialists are walked with the
                same helpers as the spec itself.
            agent_id: The agent this spec belongs to, when there is one.

        Raises:
            BadRequestError: With a `problems` list naming each broken
                reference, and a `fields` list for those a form can mark. A
                capability's configuration is the one part of a spec rendered as
                a generated form, so its refusals name the input rather than
                only the capability (#882). And a `fixes` list, when a click can
                clear some of them, each a code:
                `use_state_workspace` turns the workspace into the files-only one,
                which needs no sandbox connection; `stop_sharing_unbound` removes
                from `share_with_delegates` what this agent cannot share - an id
                it does not hold, and delegation itself. A client ignores a code
                it does not know.
        """
        await skill_repo.hold(self.db, bound_skill_ids(spec), organization_id=ctx.organization_id)
        problems = _SpecProblems()
        if spec.model_credential_mode == "personal":
            problems.add(personal_model_problems(spec))
            if agent_id is not None:
                from app.repositories import agent_embed_repo

                exposures = await agent_exposure_repo.list_for_agent(
                    self.db, agent_id=agent_id, organization_id=ctx.organization_id
                )
                embeds = await agent_embed_repo.list_for_agent(
                    self.db, agent_id=agent_id, organization_id=ctx.organization_id
                )
                triggers = await agent_trigger_repo.list_for_agent(
                    self.db, agent_id=agent_id, organization_id=ctx.organization_id
                )
                if any(row.is_active for row in [*exposures, *embeds, *triggers]):
                    problems.merge(_SpecProblems.at("model_credential_mode", PERSONAL_MODEL_LIMITS))
        for kind in ("budget", "approvals", "usage"):
            alert = getattr(spec.notifications, kind)
            if not alert.group_ids:
                continue
            names = await group_repo.get_names(
                self.db, organization_id=ctx.organization_id, group_ids=alert.group_ids
            )
            for index, group_id in enumerate(alert.group_ids):
                if group_id not in names:
                    problems.merge(
                        _SpecProblems.at(
                            f"notifications.{kind}.group_ids.{index}",
                            "This group is not in the organization",
                        )
                    )

        if spec.attachment_reader is not None and spec.attachment_reader.connection_id is not None:
            problems.merge(
                await self._attachment_reader_problems(
                    ctx, spec.attachment_reader.connection_id, agent_id=agent_id
                )
            )

        for binding in spec.capabilities:
            problems.merge(await self._binding_problems(ctx, binding))
        problems.add(_rename_clash_problems(spec))
        problems.merge(_run_limit_problems(spec.capabilities))
        problems.merge(_verification_problems(spec.capabilities))

        # A model, named. There is no organization-wide default to fall back
        # on: a model an agent did not choose is one somebody else's change can
        # swap underneath it, and "why did this get more expensive" then has no
        # answer in the agent's own history. A new agent is written onto the
        # organization's only model when it has one (`_only_model`), which is
        # still a named model in the spec.
        if spec.model_profile_id is None:
            problems.merge(_SpecProblems.at("model_profile_id", NO_MODEL))
        else:
            problems.add(
                await self.model_profile_problems(
                    ctx,
                    spec.model_profile_id,
                    decision=decision_model,
                    personal=spec.model_credential_mode == "personal",
                )
            )
        # And each reviewer's, refused here rather than when a run first reaches
        # its cadence and finds nothing to review with.
        for reviewer in spec.reviewers:
            if reviewer.model_profile_id is None:
                problems.add([f"Reviewer '{reviewer.name}': pick the model it reviews with"])
            else:
                problems.add(await self.model_profile_problems(ctx, reviewer.model_profile_id))
            if not reviewer.instructions.strip():
                problems.add([f"Reviewer '{reviewer.name}': say what it looks for"])
        judge = spec.tool_call_judge
        if judge is not None:
            label = f"Tool-call judge '{judge.name}'"
            if judge.model_profile_id is None:
                problems.add([f"{label}: pick the model it judges with"])
            else:
                problems.add(await self.model_profile_problems(ctx, judge.model_profile_id))
            if not judge.question.strip():
                problems.add([f"{label}: ask the question a call must answer yes to be refused"])
            if judge.tools is not None and not judge.tools:
                problems.add([f"{label}: list the tools it judges, or judge every tool"])
        approver = spec.approval_reviewer
        if approver is not None:
            label = f"Approval reviewer '{approver.name}'"
            if approver.model_profile_id is None:
                problems.add([f"{label}: pick the model it reviews with"])
            else:
                problems.add(await self.model_profile_problems(ctx, approver.model_profile_id))
            if not approver.question.strip():
                problems.add([f"{label}: ask the question a call must answer no to"])
            if not approver.tools:
                problems.add([f"{label}: list the tools whose calls it may approve"])

        problems.add(await self._collection_problems(ctx, spec.collection_ids))
        problems.add(
            await self._table_problems(ctx, [grant.table_id for grant in spec.table_bindings])
        )
        problems.add(await self.skill_problems(ctx, spec.skill_ids, spec.skill_bindings))
        problems.add(await self._context_problems(ctx, spec.context_ids))

        problems.add(await self._mcp_problems(ctx, spec.mcp_servers, taken=taken_tool_names(spec)))
        problems.add(await self._observability_problems(ctx, spec))
        problems.add(await self._speech_to_text_problems(ctx, spec.speech_to_text))
        problems.add(await self._voice_problems(ctx, spec.voice))
        problems.merge(_variable_problems(spec))
        problems.merge(_output_schema_problems(spec))

        problems.add(await _sandbox_problems(self.db, ctx, spec), fix=USE_STATE_WORKSPACE)
        problems.add(_coding_agent_problems(spec))
        problems.add(await _computer_use_sandbox_problems(self.db, ctx, spec))
        problems.merge(await self._delegation_problems(ctx, spec, agent_id=agent_id))
        owner = (
            None
            if agent_id is None
            else await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        )
        if (
            owner is not None
            and spec.model_credential_mode == "personal"
            and (owner.kind != AgentKind.AGENT.value or owner.a2a_enabled)
        ):
            problems.merge(_SpecProblems.at("model_credential_mode", PERSONAL_MODEL_LIMITS))
        if owner is not None and owner.kind != AgentKind.AGENT.value:
            for part in [
                *unusable_parts(spec),
                *incomplete_parts(spec, owner.kind),
                *await self._narrowly_shared(ctx, spec),
            ]:
                problems.messages.append(part.message)
                problems.fields.append({"field": part.field, "message": part.message})
        problems.merge(await self._sign_in_problems(ctx, spec))

        if problems.messages:
            # `fields` only when there is one: an empty list is a claim that
            # nothing here can be marked, which a reader would have to tell
            # apart from a refusal that never names a field at all.
            details: dict[str, Any] = {"reason": "does_not_publish", "problems": problems.messages}
            if problems.fields:
                details["fields"] = problems.fields
            if problems.fixes:
                details["fixes"] = problems.fixes
            raise BadRequestError(message="This agent cannot be published yet", details=details)

    async def _narrowly_shared(self, ctx: AuthContext, spec: AgentSpec) -> list[SpecPart]:
        """A system agent's context files and skills not shared with the whole organization.

        What it reads can reach whoever reads what it answers - a dataset's
        readers, a knowledge base's editors - so it reads only what they all may.
        """
        contexts = await context_repo.get_many(
            self.db, list(spec.context_ids), organization_id=ctx.organization_id
        )
        skills = await skill_repo.get_many(
            self.db, list(spec.skill_ids), organization_id=ctx.organization_id
        )
        return [
            SpecPart(
                field,
                f"'{row.name}' is not shared with the whole organization, and a system agent "
                "reads only what everyone who reads its answers may",
            )
            for field, rows in (("context_ids", contexts), ("skill_ids", skills))
            for row in rows.values()
            if row.visibility != Visibility.ORG.value
        ]

    async def reference_problems(
        self, ctx: AuthContext, spec: AgentSpec, *, path: str, op: str
    ) -> list[str]:
        """What a proposed change to `path` adds that the caller may not grant.

        `spec` is the draft with the change already made. Only what the change
        adds is asked about - a capability, its new configuration, a collection,
        a context file, a model, the tools an MCP binding now reaches - with the
        same checks `validate_spec` makes at publish, so a proposal never widens
        access beyond the person accepting it. Removing, narrowing and rewording
        grant nothing and are never refused here.
        """
        address = authoring_fields.parse(path)
        if address is None or op == "remove":
            return []
        pattern = address.pattern
        if pattern in ("capabilities", "capabilities/{capability}/config"):
            # An added binding is appended; a reconfigured one keeps its id.
            bindings = (
                spec.capabilities[-1:]
                if pattern == "capabilities"
                else [binding for binding in spec.capabilities if binding.id == address.capability]
            )
            problems = _SpecProblems()
            for binding in bindings:
                problems.merge(await self._binding_problems(ctx, binding))
            return problems.messages
        if pattern == "collection_ids":
            return await self._collection_problems(ctx, spec.collection_ids[-1:])
        if pattern == "context_ids":
            return await self._context_problems(ctx, spec.context_ids[-1:])
        if pattern == "model_profile_id" and spec.model_profile_id is not None:
            return await self.model_profile_problems(ctx, spec.model_profile_id)
        if pattern == "mcp_servers/{server}/allowed_tools":
            return await self._mcp_problems(ctx, spec.mcp_servers, taken=taken_tool_names(spec))
        return []

    async def _binding_problems(
        self, ctx: AuthContext, binding: CapabilityBindingSpec
    ) -> _SpecProblems:
        """Everything wrong with one capability binding.

        One binding rather than a spec's list, because a specialist defined
        inside an agent has bindings too and they are the same bindings - same
        registry, same scopes, same secrets. Two loops that had to be kept in
        step would drift, and the half that drifted would be the one nobody
        thought of as an agent.
        """
        problems = _SpecProblems()
        inherited_speech = (
            binding.enabled
            and binding.id == "text_to_speech"
            and binding.config.get("use_organization_defaults") is True
        )
        try:
            definition = get_capability(binding.id)
        except BadRequestError:
            problems.add([f"Unknown capability: {binding.id}"])
            return problems

        missing_scopes = definition.scopes - DEFAULT_GRANTED_SCOPES
        if missing_scopes:
            problems.add(
                [
                    f"Capability '{binding.id}' needs scopes not granted here: "
                    f"{', '.join(sorted(missing_scopes))}"
                ]
            )
        try:
            from app.services.text_to_speech_settings import TextToSpeechSettingsService

            binding = await TextToSpeechSettingsService(self.db).resolve_binding(
                ctx.organization_id, binding
            )
            config = definition.validate_config(binding.config)
        except BadRequestError as exc:
            problems.merge(_config_problems(binding.id, exc))
        else:
            from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService

            if (
                binding.enabled
                and binding.id in PRODUCTS
                and isinstance(config, AccountSelection)
                and config.account == "organization"
            ):
                try:
                    product = PRODUCTS[binding.id]
                    accounts = await IntegrationService(self.db).binding_accounts(
                        product, config, ctx
                    )
                    for account in accounts:
                        for operation in product.operations:
                            if f"{product.id}_{operation.id}" not in config.disabled_tools:
                                IntegrationService.check_operation_scopes(
                                    account, product, operation
                                )
                except (AuthorizationError, BadRequestError, NotFoundError) as exc:
                    problems.merge(
                        _SpecProblems.at(
                            f"capabilities.{binding.id}.config.connection_id", exc.message
                        )
                    )
            problems.add(await _browser_problems(config, has_secret=binding.secret_id is not None))
            problems.add(_computer_use_problems(config))
            if isinstance(config, WebBrowserConfig) and config.step_model_profile_id is not None:
                problems.add(await self.model_profile_problems(ctx, config.step_model_profile_id))
            if isinstance(config, FollowUpsConfig) and config.model_profile_id is not None:
                problems.add(await self.model_profile_problems(ctx, config.model_profile_id))
            if isinstance(config, CompletionCheckConfig) and binding.enabled:
                problems.merge(_completion_check_problems(config))
                if config.goal and config.model_profile_id is not None:
                    problems.add(await self.model_profile_problems(ctx, config.model_profile_id))
            if isinstance(config, PhoneCallsConfig):
                from app.services.telephony.policy import PhonePolicyService

                try:
                    await PhonePolicyService(self.db).load_endpoint(
                        config.endpoint_id, organization_id=ctx.organization_id
                    )
                except (AuthorizationError, BadRequestError, NotFoundError) as exc:
                    problems.merge(
                        _SpecProblems.at("capabilities.phone_calls.config.endpoint_id", exc.message)
                    )
            problems.add(ungateable_tool_problems(binding, definition, config))
            if isinstance(config, MirageConfig):
                problems.add(await self._mirage_problems(ctx, config))
        # A tool_approval key that matches nothing is the dangerous kind of
        # typo: it is not an error at run time, it is silence - the tool the
        # author meant to gate runs unapproved and nobody is told.
        unknown_tools = sorted(set(binding.tool_approval) - definition.tool_ids)
        if unknown_tools:
            problems.add(
                [
                    f"Capability '{binding.id}' has no tool named "
                    f"{', '.join(unknown_tools)} to set approval for"
                ]
            )
        problems.add(_tool_override_problems(binding, definition))
        if not inherited_speech:
            problems.add(await self._secret_problems(ctx, binding, definition))
        return problems

    async def _mirage_problems(self, ctx: AuthContext, config: MirageConfig) -> list[str]:
        """What a virtual terminal's folders point at that this publisher cannot lend.

        The config itself validated already - known services, the right credential
        fields - so this is the part only the database can answer: each secret is
        this organization's and the publisher may use it, each organization account
        is still connected, each typed host is one the operator allowed. A host held
        inside a secret (a Postgres DSN) cannot be read here; the run checks it.
        """
        problems: list[str] = []
        allowed = {host.lower() for host in settings.MIRAGE_ALLOWED_HOSTS}
        for mount in config.mounts:
            info = mirage_backend(mount.backend)
            if info is None:
                continue
            for credential, secret_id in mount.secrets.items():
                secret = await organization_secret_repo.get(
                    self.db, secret_id, organization_id=ctx.organization_id
                )
                if secret is None or not await resolve_access(
                    self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
                ):
                    problems.append(
                        f"{mount.path} points at a secret this organization does not have: "
                        f"{secret_id}"
                    )
                    continue
                expected = (
                    SecretKind.ENTRA_APP if info.credential == "microsoft" else SecretKind.API_KEY
                )
                if secret.kind != expected.value:
                    problems.append(
                        f"{mount.path} needs a {expected.value} secret for {credential}, but "
                        f"'{secret.name}' holds a {secret.kind}"
                    )
                elif secret.purpose not in (*info.secret_purposes, "custom"):
                    problems.append(
                        f"{mount.path} needs a {' or '.join(info.secret_purposes)} secret for "
                        f"{credential}, but '{secret.name}' is for {secret.purpose}"
                    )
            if isinstance(mount.account, OrganizationAccount):
                account = await mcp_connection_repo.get_account(
                    self.db, mount.account.connection_id
                )
                if account is None or account.organization_id != ctx.organization_id:
                    problems.append(
                        f"{mount.path} reads an account the organization has not connected"
                    )
            for address in address_fields(info, mount.options):
                value = mount.options.get(address) or default_address(info, address)
                if isinstance(value, str) and (
                    not (hosts := hosts_of(value)) or not set(hosts) <= allowed
                ):
                    problems.append(
                        f"{mount.path}: {address} names a host this deployment does not allow; "
                        "an operator adds it to MIRAGE_ALLOWED_HOSTS"
                    )
        return problems

    async def model_profile_problems(
        self, ctx: AuthContext, profile_id: UUID, *, decision: bool = False, personal: bool = False
    ) -> list[str]:
        """Whether a named model profile is still this organization's to run on.

        And whether it is a model anything can run *on*: a profile can name a
        text-to-speech or embedding model, and an agent on it fails on its first
        turn (#2487). Refused only where the catalogs know what the model is - an
        unknown model is allowed. Its fallbacks too: a provider failure hands the
        run to the next one in the chain, and a speech model there turns an outage
        into a run that fails anyway. The same for a profile with no key, the model
        itself (#2478) and its fallbacks: a run skips such a fallback, so the
        chain it was meant to be is shorter than it reads.
        """
        profile = await credential_repo.get_profile(
            self.db, profile_id, organization_id=ctx.organization_id
        )
        if profile is None:
            return ["The selected model profile no longer exists"]
        if personal:
            problem = personal_profile_problem(profile)
            return [] if problem is None else [problem]
        if is_decision_api(profile.provider, profile.api) and not decision:
            return ["The selected profile serves decisions, not conversation. Pick a chat model."]
        outputs = model_outputs(profile.provider, profile.model, base_url=profile.base_url)
        if not outputs.chat:
            return [not_chat_refusal(profile.label, profile.model, outputs)]
        if lacks_key(
            profile.provider,
            secret_id=profile.secret_id,
            base_url=profile.base_url,
            runs_without_key=profile.runs_without_key,
        ):
            # Its key was deleted from the vault, which leaves the profile in
            # place with nothing to authenticate with (#2478). Every run on it
            # would fail; say so here, while the author is looking.
            return [
                f"Model '{profile.label}' has no key - its key was deleted or never set. "
                "Choose a key for it in the model panel"
            ]
        problems: list[str] = []
        fallback_ids = [UUID(pid) for pid in profile.fallback_profile_ids[:MAX_FALLBACK_DEPTH]]
        if is_decision_api(profile.provider, profile.api) and fallback_ids:
            return ["Decision models require an explicit model without automatic fallbacks"]
        fallbacks = await credential_repo.get_profiles_by_ids(
            self.db, fallback_ids, organization_id=ctx.organization_id
        )
        # In the chain's order. One that no longer exists is skipped at run
        # time, not refused here.
        for fallback in (fallbacks[pid] for pid in fallback_ids if pid in fallbacks):
            if is_decision_api(fallback.provider, fallback.api):
                problems.append(
                    f"Fallback model '{fallback.label}' serves decisions, not conversation"
                )
                continue
            found = model_outputs(fallback.provider, fallback.model, base_url=fallback.base_url)
            if not found.chat:
                problems.append(
                    f"Model '{profile.label}' falls back to '{fallback.label}' "
                    f"({fallback.model}), which is {found.kind}, not a chat model - "
                    "remove it from the fallbacks"
                )
            elif lacks_key(
                fallback.provider,
                secret_id=fallback.secret_id,
                base_url=fallback.base_url,
                runs_without_key=fallback.runs_without_key,
            ):
                # A run would skip it, so an outage the chain exists for would
                # find nothing to fall back on - said here rather than then.
                problems.append(
                    f"Model '{profile.label}' falls back to '{fallback.label}', which has "
                    "no key - give it a key or remove it from the fallbacks"
                )
        return problems

    async def _sign_in_problems(self, ctx: AuthContext, spec: AgentSpec) -> _SpecProblems:
        """Models the spec runs on through a ChatGPT sign-in the publisher may not use (#2546).

        A sign-in is one person's subscription, and a run reaches it only for
        somebody who may see it in the vault (`ModelProfileService.resolve`). That
        guard decides who *spends* it; this one decides who may *point an agent
        at it*, with the same predicate - `secrets:view` on the secret, by role
        scope or by grant - so a builder cannot publish on a colleague's private
        sign-in for its owner and the admins to spend. The sign-in's owner, an
        admin, or somebody it was shared with may.

        Keyed on the secret's kind, as the runtime is, not on the profile's
        provider; and on the first `MAX_FALLBACK_DEPTH` fallbacks, the ones a run
        can reach. Phrased without the secret's name: the publisher cannot see it.

        The models of the delegates the spec pins are judged too
        (`_pinned_model_refs`): a run resolves them for its own caller, so a pin
        reaches a sign-in as surely as naming it does. And a context with no
        person behind it may use only an ownerless organization-wide Codex
        secret, just as at model resolution.
        """
        refs = [
            *(_model_refs(spec) if spec.model_credential_mode != "personal" else []),
            *await self._pinned_model_refs(ctx, spec),
        ]
        if not refs:
            return _SpecProblems()
        org = ctx.organization_id
        profiles = await credential_repo.get_profiles_by_ids(
            self.db, list({ref.profile_id for ref in refs}), organization_id=org
        )
        chains = {
            profile.id: [UUID(pid) for pid in profile.fallback_profile_ids[:MAX_FALLBACK_DEPTH]]
            for profile in profiles.values()
        }
        missing = {pid for chain in chains.values() for pid in chain} - profiles.keys()
        profiles.update(
            await credential_repo.get_profiles_by_ids(self.db, list(missing), organization_id=org)
        )
        secrets = await organization_secret_repo.get_many(
            self.db,
            list({p.secret_id for p in profiles.values() if p.secret_id is not None}),
            organization_id=org,
        )
        person = sign_in_person(ctx)
        out_of_reach = {
            secret.id
            for secret in secrets.values()
            if secret.kind == SecretKind.OPENAI_CODEX.value
            and not organization_codex_sign_in(secret, org)
            and (
                person is None
                or not await resolve_access(
                    self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
                )
            )
        }
        problems = _SpecProblems()
        if not out_of_reach:
            return problems
        who = "you" if person is not None else "an API key"
        ask = ", or ask its owner to share the sign-in with you" if person is not None else ""
        for ref in refs:
            # A profile that is gone is `model_profile_problems`' to report.
            profile = profiles.get(ref.profile_id)
            if profile is None:
                continue
            if profile.secret_id in out_of_reach:
                instead = "pin another delegate or version" if ref.pinned else "pick another model"
                problems.refuse(
                    ref.field,
                    f"{ref.says}Model '{profile.label}' runs on somebody's own ChatGPT "
                    f"sign-in, which {who} cannot use - {instead}{ask}",
                )
            for fallback_id in chains[profile.id]:
                fallback = profiles.get(fallback_id)
                if fallback is not None and fallback.secret_id in out_of_reach:
                    instead = (
                        "pin another delegate or version"
                        if ref.pinned
                        else "remove it from the fallbacks"
                    )
                    problems.refuse(
                        ref.field,
                        f"{ref.says}Model '{profile.label}' falls back to "
                        f"'{fallback.label}', which runs on somebody's own ChatGPT sign-in "
                        f"{who} cannot use - {instead}{ask}",
                    )
        return problems

    async def require_organization_spec(self, ctx: AuthContext, spec: AgentSpec) -> None:
        """Non-interactive surfaces cannot reach any personal model in a pinned tree."""
        require_organization_model(spec)
        if problems := await self.personal_delegation_problems(ctx, spec):
            raise BadRequestError(
                message="Personal model delegates require a personal web chat",
                details={"problems": problems},
                code="PERSONAL_MODEL_SURFACE",
            )

    async def personal_delegation_problems(self, ctx: AuthContext, spec: AgentSpec) -> list[str]:
        """Refuse personal spending outside the root chat's explicitly chosen model.

        Follow frozen pins only while the runtime can reach them. The same check
        protects publish, promotion and admission of older published versions.
        """
        problems: list[str] = []
        stack = [(spec, 0)]
        visited: set[tuple[UUID, int]] = set()
        while stack:
            parent, left = stack.pop()
            config = _subagents_config(parent)
            if config is None:
                continue
            for specialist in config.inline:
                inline = AgentSpec(
                    name=specialist.name,
                    model_profile_id=specialist.model_profile_id or parent.model_profile_id,
                    model_credential_mode=parent.model_credential_mode,
                )
                if problem := personal_delegate_problem(spec, inline):
                    problems.append(f"Specialist '{specialist.name}': {problem}")
            for ref in parent.subagents:
                node = (ref.agent_version_id, left)
                if node in visited:
                    continue
                if len(visited) >= _MAX_DELEGATION_NODES:
                    return [
                        *problems,
                        "Too many pinned delegates to validate personal model consent",
                    ]
                visited.add(node)
                pinned = await self._resolve_pin(ctx, ref)
                if pinned is None:
                    continue
                if problem := personal_delegate_problem(spec, pinned.spec):
                    problems.append(f"Delegate '{pinned.spec.name}': {problem}")
                remaining = (
                    config.max_depth - 1 if parent is spec else min(left - 1, config.max_depth - 1)
                )
                if remaining > 0:
                    stack.append((pinned.spec, remaining))
        return problems

    async def _pinned_model_refs(self, ctx: AuthContext, spec: AgentSpec) -> list[_ModelRef]:
        """The models a run of this spec reaches through the delegates it pins (#2546).

        The runner resolves a pinned delegate's model for the run's own caller
        (`AgentRunnerService._resolve_delegate`), so pinning a version on
        somebody's sign-in reaches it for the owner's and the admins' runs as
        surely as naming it does - including a version published before
        publish judged sign-ins. Each pin is addressed by the input that names
        it, `subagents.N.agent_version_id`, for whatever it reaches below.

        Walked the way the runner walks the tree, from the frozen version each
        pin names: a delegate's own model, reviewers and enabled capability models
        always; and while the depth left
        allows it to delegate (`min(left - 1, its own max_depth - 1)`, as the
        runner computes it), its inline specialists' models, the delegates it
        pins in turn, and - when it may invent specialists - every model its own
        spec names, which is what its catalog may offer (`models_a_run_reaches`).
        A pin that does not resolve is the pin check's to report. Bounded by
        `_MAX_DELEGATION_NODES` like the cycle walk, which refuses a tree past
        that bound on its own.
        """
        config = _subagents_config(spec)
        if config is None or not spec.subagents:
            return []
        stack: list[tuple[str, tuple[str, ...], _PinnedDelegate, int]] = []
        for index, ref in enumerate(spec.subagents):
            pinned = await self._resolve_pin(ctx, ref)
            if pinned is not None:
                field = f"subagents.{index}.agent_version_id"
                stack.append((field, (pinned.spec.name,), pinned, config.max_depth - 1))
        refs: list[_ModelRef] = []
        seen: set[tuple[str, str, UUID]] = set()
        visited: set[tuple[str, UUID, int]] = set()
        while stack and len(visited) < _MAX_DELEGATION_NODES:
            field, chain, pinned, left = stack.pop()
            node = (field, pinned.version_id, left)
            if node in visited:
                continue
            visited.add(node)
            delegate = pinned.spec
            personal = delegate.model_credential_mode == "personal"
            reached: list[UUID | None] = (
                []
                if personal
                else [ref.profile_id for ref in _model_refs(delegate, include_inline=False)]
            )
            nested = _subagents_config(delegate)
            if nested is not None and left > 0:
                below = min(left - 1, nested.max_depth - 1)
                if not personal:
                    reached.extend(specialist.model_profile_id for specialist in nested.inline)
                if nested.allow_dynamic and not personal:
                    reached.extend(models_a_run_reaches(delegate))
                for ref in delegate.subagents:
                    deeper = await self._resolve_pin(ctx, ref)
                    if deeper is not None:
                        stack.append((field, (*chain, deeper.spec.name), deeper, below))
            says = f"Delegate '{' -> '.join(chain)}': "
            for profile_id in reached:
                if profile_id is not None and (field, says, profile_id) not in seen:
                    seen.add((field, says, profile_id))
                    refs.append(_ModelRef(field, says, profile_id, pinned=True))
        return refs

    async def refuse_borrowed_sign_ins(self, ctx: AuthContext, version: AgentVersion) -> None:
        """Refuse to put a version in front of people on a sign-in the caller cannot use.

        Promotion's half of `_sign_in_problems`: moving an environment onto a
        version is choosing what its runs spend, so it is judged by the promoter's
        access exactly as publishing the version was judged by the publisher's.
        Only this check - a promotion is not a publish, and other references that
        drifted since are the runtime's to refuse.

        Raises:
            BadRequestError: With a `problems` list, one per model on such a sign-in.
        """
        spec = AgentSpec.model_validate(version.spec)
        if spec.model_credential_mode == "personal":
            await self.get(ctx, version.agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
            await self.validate_spec(ctx, spec, agent_id=version.agent_id)
            return
        if personal_problems := await self.personal_delegation_problems(ctx, spec):
            raise BadRequestError(
                message="This version delegates to a personal model without the chat owner's consent",
                details={"problems": personal_problems, "version_id": version.id},
                code="PERSONAL_MODEL_CONSENT",
            )
        problems = await self._sign_in_problems(ctx, spec)
        if problems.messages:
            raise BadRequestError(
                message=(
                    f"Version {version.version} runs on somebody's own ChatGPT sign-in, "
                    "which you cannot use"
                ),
                details={"problems": problems.messages, "version_id": version.id},
            )

    async def refuse_archived_forks(self, ctx: AuthContext, version: AgentVersion) -> None:
        """Refuse to put a version in front of people that reads a skill fork archived since.

        An archived fork takes no fixes, and archiving one is refused only while an
        agent's draft or a served version reads it; an older version of the agent
        may still name it. Promoting that version is refused here rather than
        quietly reading main instead: the person promoting decides where it goes.

        Raises:
            BadRequestError: With the forks, when the version reads an archived one.
        """
        spec = AgentSpec.model_validate(version.spec)
        config = _subagents_config(spec)
        bindings = [*spec.skill_bindings]
        bindings += [
            b for specialist in (config.inline if config else []) for b in specialist.skill_bindings
        ]
        # Held, not only read: an archive or a delete in progress finishes first and is seen
        # here, and one started now waits for this version to be served and then sees it.
        await skill_repo.hold(self.db, bound_skill_ids(spec), organization_id=ctx.organization_id)
        forks = await skill_version_repo.hold_forks(
            self.db,
            {binding.fork_id for binding in bindings if binding.fork_id is not None},
            organization_id=ctx.organization_id,
        )
        archived = sorted(fork.name for fork in forks.values() if fork.archived_at is not None)
        if archived:
            raise BadRequestError(
                message=(
                    f"Version {version.version} reads the archived skill fork "
                    f"{', '.join(repr(name) for name in archived)}. Move it to another "
                    "version and promote the version that publishes."
                ),
                details={"forks": archived, "version_id": version.id},
            )

    async def _collection_problems(
        self, ctx: AuthContext, collection_ids: Sequence[UUID]
    ) -> list[str]:
        """Knowledge collections the publisher cannot lend out.

        An agent searches its bound collections for everyone who can run it, so
        binding one shares what is in it - the publisher has to be able to reach
        it themselves. "Not found" covers both that and a missing id on purpose:
        a refusal that reads differently would map the organization's private
        collections one guess at a time.
        """
        if not collection_ids:
            return []
        found = await knowledge_base_repo.get_by_ids(self.db, collection_ids)
        problems: list[str] = []
        for collection_id in collection_ids:
            collection = found.get(collection_id)
            reachable = collection is not None and await resolve_access(
                self.db, ctx, collection, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION
            )
            if not reachable:
                problems.append(f"Collection not found: {collection_id}")
        return problems

    async def _table_problems(self, ctx: AuthContext, table_ids: Sequence[UUID]) -> list[str]:
        """Validate tables lent through app bindings against the publisher's access.

        Missing, cross-organization and inaccessible tables have the same refusal
        to avoid disclosing another person's private table identifiers. These grants
        do not restore the withdrawn table tools or offer platform MCP to a public line.
        """
        problems: list[str] = []
        for table_id in table_ids:
            table = await virtual_table_repo.get_table(
                self.db, table_id, organization_id=ctx.organization_id
            )
            reachable = table is not None and await resolve_access(
                self.db, ctx, table, Perm.TABLES_VIEW, resource_type=TABLE
            )
            if not reachable:
                problems.append(f"Table not found: {table_id}")
        return problems

    async def skill_problems(
        self,
        ctx: AuthContext,
        skill_ids: Sequence[UUID],
        bindings: Sequence[SkillBindingSpec] = (),
    ) -> list[str]:
        """Skills the publisher cannot lend out, and versions or forks that do not exist.

        A binding names a version of that skill's main line by its number, or a fork
        of that skill that is not archived; anything else - another skill's fork,
        another organization's, one archived since - is "not found" the same way.

        The same rule as a collection, for the same reason: a bound skill is read
        by every run of the agent, so binding one shares it - its body, and the
        resource files beside it. A skill is written know-how, and a private one
        is private deliberately, so the publisher has to be able to reach it
        themselves. `SKILLS_VIEW` through :func:`resolve_access`, which means an
        explicit grant counts and a member who was shared one skill can bind it
        without being promoted.

        "Not found" covers a missing id, another organization's id, and a row this
        publisher may not read, deliberately indistinguishably: skills are bound
        by UUID from the API and from a hand-edited draft, not only picked from a
        list, so a refusal that read differently would map the organization's
        private skills one guess at a time.

        One query for the whole list rather than one per id, because a run resolves
        them the same way and publish holds a transaction open.
        """
        if not skill_ids:
            return []
        found = await skill_repo.get_many(
            self.db, list(skill_ids), organization_id=ctx.organization_id
        )
        problems: list[str] = []
        lent: set[UUID] = set()
        registered = {definition.id for definition in all_capabilities()}
        for skill_id in skill_ids:
            skill = found.get(skill_id)
            reachable = skill is not None and await resolve_access(
                self.db, ctx, skill, Perm.SKILLS_VIEW, resource_type=SKILL
            )
            if not reachable:
                problems.append(f"Skill not found: {skill_id}")
                continue
            lent.add(skill_id)
            # Each skill is a deferred capability now, filed under its own name,
            # and the platform's capabilities are filed under theirs - in one
            # namespace. A skill called `planning` on an agent that also has the
            # `planning` capability is a duplicate id Pydantic AI refuses before
            # the first token, so the agent would publish and never run.
            if skill is not None and skill.name in registered:
                problems.append(
                    f"Skill '{skill.name}' has the name of a capability this platform "
                    "offers, and each skill is a capability now - rename the skill"
                )
        for binding in bindings:
            skill = found.get(binding.skill_id)
            if skill is None or skill.id not in lent:
                continue
            if binding.version is not None:
                versions = await skill_version_repo.get_by_numbers(
                    self.db,
                    organization_id=ctx.organization_id,
                    skill_id=skill.id,
                    fork_id=None,
                    numbers=[binding.version],
                )
                if binding.version not in versions:
                    problems.append(f"Skill '{skill.name}' has no version {binding.version}")
            else:
                assert binding.fork_id is not None, "a binding names a version or a fork"
                fork = (
                    await skill_version_repo.hold_forks(
                        self.db, [binding.fork_id], organization_id=ctx.organization_id
                    )
                ).get(binding.fork_id)
                if fork is None or fork.skill_id != skill.id or fork.archived_at is not None:
                    problems.append(f"Skill fork not found: {binding.fork_id}")
        return problems

    async def _mcp_problems(
        self, ctx: AuthContext, refs: Sequence[McpServerRef], *, taken: Mapping[str, str]
    ) -> list[str]:
        """Every way a set of MCP bindings can be unpublishable.

        An organization binding must name one of the organization's own
        connections - never a member's, because a published agent's reach
        cannot depend on whose session runs it. A personal binding must name a
        catalog service, once, under a prefix no organization binding of the
        same agent already uses: two servers under one prefix make Pydantic AI
        raise on the duplicate tool names and abort every turn. All of it asked
        here, where somebody can still change the binding, rather than at run
        time where the only options are to guess or to quietly drop a server.

        A prefix keeps one server's tools apart from another's, not from the
        agent's other tools: `taken`, from :func:`taken_tool_names`, holds a
        capability's tools and the platform's own. So each organization
        connection's tools, as its last check listed them, must not land on one
        of those (#2890). A member's own account is not known here, and the run
        leaves out a server that clashes.
        """
        problems: list[str] = []
        # Each connection once, however often it is bound: binding one twice is
        # refused as a prefix collision below already.
        presented: dict[str, list[tuple[str, str]]] = {}
        # What each binding would call its tools by, as the toolset builder derives
        # it - `notion-` and `notion` are one prefix. Paired with a label so the
        # same `prefix_collisions` the run uses catches a clash here, where somebody
        # can still fix it, rather than a server being dropped mid-turn (#1442).
        prefixed: list[tuple[str, str]] = []
        found = await mcp_connection_repo.get_org_scoped_by_ids(
            self.db,
            connection_ids=[ref.connection_id for ref in refs if isinstance(ref, OrgMcpServerRef)],
            organization_id=ctx.organization_id,
        )
        for ref in refs:
            if isinstance(ref, PlatformMcpServerRef):
                prefixed.append((PLATFORM_MCP_PREFIX, "this platform's own server"))
                problems.extend(_platform_tool_approval_problems(ref))
                continue
            if isinstance(ref, PersonalMcpServerRef):
                if not await mcp_policy.allowed(self.db, ctx.organization_id, key=ref.catalog_key):
                    problems.append(mcp_policy.DENIED)
                    continue
                owner = mcp_catalog.template_owner(ref.catalog_key)
                known = (
                    owner == ctx.organization_id
                    and any(
                        entry.key == ref.catalog_key
                        for entry in await mcp_catalog.organization_entries(self.db, owner)
                    )
                    if owner
                    else mcp_catalog.get_entry(ref.catalog_key) is not None
                )
                if not known:
                    problems.append(
                        f"No MCP catalog entry is called {ref.catalog_key!r}. A binding to each "
                        "person's own account names a catalog service, so their connections can "
                        "be matched to it."
                    )
                    continue
                prefixed.append(
                    (
                        mcp_catalog.binding_name(ref.catalog_key),
                        f"each person's own {ref.catalog_key}",
                    )
                )
                continue
            connection = found.get(ref.connection_id)
            if (
                connection is not None
                and connection.visibility != Visibility.ORG.value
                and not await resolve_access(
                    self.db, ctx, connection, Perm.MCP_MANAGE, resource_type=MCP_CONNECTION
                )
            ):
                # Narrowed to groups the publisher is not in (#2072): binding it
                # would lend a department's server out, which is the publisher's
                # to do only once it is shared with them. Worded as a missing one,
                # so a guessed id maps nothing.
                problems.append(f"MCP server not found: {ref.connection_id}")
                continue
            if connection is None:
                # Says which of the two ways it can fail applies, because the
                # likely one - a personal connection picked in the Builder - is
                # not a missing row and "not found" would send the person
                # looking for something that is right in front of them.
                problems.append(
                    f"MCP server {ref.connection_id} is not shared with this organization. "
                    "An organization binding can only use connections the organization owns, "
                    "never a member's personal one - bind the service to each person's own "
                    "account instead if that is what you want."
                )
                continue
            if not await mcp_policy.connection_allowed(self.db, connection, ctx.organization_id):
                problems.append(mcp_policy.DENIED)
                continue
            prefixed.append((connection.name, f"the connection {connection.name!r}"))
            presented.setdefault(
                connection.name, presented_tool_names(connection, ref.allowed_tools)
            )
        for prefix, holders in prefix_collisions(prefixed).items():
            problems.append(
                f"Two bindings would present their tools under the prefix {prefix!r}: "
                f"{' and '.join(holders)}. The model would see every tool twice, which "
                "aborts the turn - bind one of them, or rename the connection."
            )
        problems.extend(
            f"The connection {name!r} presents its tool {tool!r} as {model_name!r}, the "
            f"name of a tool {taken[model_name]} already gives this agent. Two tools of one "
            "name abort the turn, so the server would be left out of every run - rename "
            "the connection, or narrow its tools."
            for name, tools in presented.items()
            for tool, model_name in tools
            if model_name in taken
        )
        return problems

    async def _context_problems(self, ctx: AuthContext, context_ids: Sequence[UUID]) -> list[str]:
        """Context files the publisher cannot lend out.

        The same rule as a skill, for the same reason: a bound context file
        reaches every run of the agent - injected into its instructions or read
        through the capability's tool - so binding one shares its body. The
        publisher has to be able to reach it themselves. `CONTEXT_VIEW` through
        :func:`resolve_access`, so an explicit grant counts.

        "Not found" covers a missing id, another organization's id, and a row this
        publisher may not read, deliberately indistinguishably: files are bound by
        UUID from the API and from a hand-edited draft, so a refusal that read
        differently would map the organization's private context one guess at a
        time. One query for the whole list, because a run resolves them the same
        way and publish holds a transaction open.
        """
        if not context_ids:
            return []
        found = await context_repo.get_many(
            self.db, list(context_ids), organization_id=ctx.organization_id
        )
        problems: list[str] = []
        for context_id in context_ids:
            file = found.get(context_id)
            reachable = file is not None and await resolve_access(
                self.db, ctx, file, Perm.CONTEXT_VIEW, resource_type=CONTEXT
            )
            if not reachable:
                problems.append(f"Context file not found: {context_id}")
        return problems

    async def _secret_problems(
        self,
        ctx: AuthContext,
        binding: CapabilityBindingSpec,
        definition: CapabilityDef,
    ) -> list[str]:
        """Everything wrong with the secret a binding points at.

        Four ways to get this wrong and each one fails at run time otherwise,
        somewhere far from the form: no reference where the capability needs
        one, a reference to a secret that is gone or belongs to another
        organization, a secret of the wrong shape, and a reference where nothing
        consumes it - which reads as configured but does nothing, and is the
        only one of the four a person would never notice.
        """
        requirement = definition.secret
        if requirement is None:
            if binding.secret_id is not None:
                return [
                    f"Capability '{binding.id}' does not use a secret, so the one selected "
                    "here would be stored and never read"
                ]
            return []
        # Whether *this configuration* authenticates. Web search takes a key for
        # Tavily and none for DuckDuckGo, and the same predicate answers here and
        # at build time - two answers would mean an agent that publishes and then
        # refuses to run.
        try:
            config = definition.validate_config(binding.config)
        except BadRequestError:
            # Already reported by the caller as a config problem; nothing here
            # can be said about a secret for a configuration that does not parse.
            return []
        if not definition.needs_secret(config) and binding.secret_id is None:
            return []
        if binding.secret_id is None:
            return [
                f"Capability '{binding.id}' needs a {requirement.kind.value} secret "
                f"({requirement.description}) and none is selected"
            ]
        secret = await organization_secret_repo.get(
            self.db, binding.secret_id, organization_id=ctx.organization_id
        )
        if secret is None:
            return [
                f"Capability '{binding.id}' points at a secret this organization does not "
                f"have: {binding.secret_id}"
            ]
        # An agent runs its bindings for everyone who can run the agent, so
        # binding a key is lending it. Whoever does the lending has to be able to
        # reach the key themselves - the picker only ever offers what they can
        # see, but the API took an id, and an id is guessable in a way a list is
        # not. Phrased as "does not have" for the same reason `_get` answers 404:
        # a refusal that differs from a miss is a way to enumerate the vault.
        if not await resolve_access(self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET):
            return [
                f"Capability '{binding.id}' points at a secret this organization does not "
                f"have: {binding.secret_id}"
            ]
        if not requirement.accepts(secret.kind):
            return [
                f"Capability '{binding.id}' needs a {requirement.kind.value} secret, but "
                f"'{secret.name}' holds a {secret.kind}"
            ]
        # A sign-in is accepted for the coding agent only because Codex runs on
        # one; switched to Claude Code, it would refuse every task at run time.
        # Ahead of the purpose check, whose refusal would name the purpose rather
        # than say what a sign-in is.
        if (
            isinstance(config, CodingAgentConfig)
            and secret.kind == SecretKind.OPENAI_CODEX.value
            and config.harness != "codex"
        ):
            return [
                f"'{secret.name}' is a ChatGPT sign-in, which only Codex runs on - pick an "
                "Anthropic key or Claude subscription token for Claude Code"
            ]
        # Kind is not enough: an OpenAI key bound to a Google binding is the same
        # `api_key`, and would be sent in Google's auth header at every call. A
        # `custom` key - every key stored before purposes existed, and any for a
        # service the deployment does not name - is the author's word, as in the
        # Builder's picker (#2258, #2485).
        purposes = requirement.purposes_for(config)
        if purposes is not None and secret.purpose not in (*purposes, "custom"):
            return [
                f"Capability '{binding.id}' is set to use {' or '.join(purposes)}, but "
                f"'{secret.name}' is a key for {secret.purpose}"
            ]
        # An address in the config is typed by whoever edits the agent, and seeing
        # a key is not reading it: the key goes only where it was stored to go.
        if any(not may_send(secret.endpoints, url) for url in requirement.addresses(config)):
            return [
                f"Capability '{binding.id}' sends '{secret.name}' to an address the key is "
                f"not stored for. {NOT_STORED_FOR_ADDRESS}"
            ]
        return []

    async def _observability_problems(self, ctx: AuthContext, spec: AgentSpec) -> list[str]:
        """Whether the token an agent redirects its traces with is publishable.

        `factory._instrument` says publishing is where a missing tracing secret
        is refused because a run is far too late: an unusable token there logs
        `agent_logfire_token_unavailable` and the agent runs untraced. So the
        token reference gets the same existence and tenant checks a capability's
        secret does, plus the `logfire` purpose gate `_check_logfire_secret`
        already applies on the environment path - a Tavily or OpenAI key passes
        a kind-only check (all three are `api_key`) and is then handed to Logfire
        as its token, exposing the credential to the wrong service. The purpose
        subsumes the kind: `_check_purpose` refuses a `logfire` secret that is
        not an `api_key` at creation. Miss and refusal read alike, so an id
        cannot enumerate the vault.
        """
        observability = spec.observability
        if observability is None or observability.token_secret_id is None:
            return []
        secret = await organization_secret_repo.get(
            self.db, observability.token_secret_id, organization_id=ctx.organization_id
        )
        if secret is None or not await resolve_access(
            self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
        ):
            return [
                "The tracing token points at a secret this organization does not have: "
                f"{observability.token_secret_id}"
            ]
        if secret.purpose != "logfire":
            return [
                "The tracing token must be a Logfire key, but "
                f"'{secret.name}' is for {secret.purpose}"
            ]
        return []

    async def _speech_to_text_problems(
        self, ctx: AuthContext, override: SpeechToTextSpec | None
    ) -> list[str]:
        """Everything wrong with an agent's speech-to-text override.

        Here rather than on `SpeechToTextSpec` itself, because the Builder saves a
        draft on every change and a half-chosen pair - a provider picked, its model
        or its key not yet - is a draft somebody is in the middle of, not a
        mistake. Published, it is one: a provider with no model reads as
        configured and transcribes nothing, a model outside the catalog is
        refused by the provider while the person who sent the recording waits,
        and a pair with no key has nothing to pay with. All are caught while
        somebody is looking at the form, the same as every other reference a
        spec makes.

        The key follows the lending rule every key in a spec does - the
        publisher must be able to view it - plus the kind and purpose checks
        (`SpeechToTextSettingsService.key_problem`).
        """
        if override is None:
            return []
        problems: list[str] = []
        provider, model, secret_id = override.provider, override.model, override.secret_id
        if (provider is None) != (model is None):
            problems.append(
                "Speech to text needs a provider and a model together - choose both, or "
                "inherit the organization's"
            )
        elif provider is not None and model is not None:
            if not speech_to_text.is_offered(provider, model):
                problems.append(
                    f"Speech to text: '{model}' is not a transcription model this deployment "
                    f"offers for {provider}"
                )
            elif secret_id is None:
                problems.append(f"Speech to text: choose a key for {provider} to transcribe with")
            else:
                problem = await SpeechToTextSettingsService(self.db).key_problem(
                    secret_id, organization_id=ctx.organization_id, provider=provider, ctx=ctx
                )
                if problem is not None:
                    problems.append(f"Speech to text: {problem}")
        elif secret_id is not None:
            problems.append(
                "Speech to text: a key goes with a provider and a model - choose those, "
                "or clear the key to inherit the organization's"
            )
        if override.language is not None and override.language not in speech_to_text.LANGUAGES:
            problems.append(
                f"Speech to text: '{override.language}' is not a language transcription accepts"
            )
        return problems

    async def _voice_problems(self, ctx: AuthContext, voice: VoiceSpec | None) -> list[str]:
        """Everything wrong with an agent's Voice conversations section (#54).

        Refused at publish so a broken voice section is a red field, never a
        call that fails while somebody is talking: the pair is in the realtime
        catalog, the voice is one of the model's, the key passes the shared
        check (`provider_keys.key_problem`) with the kind its provider needs, and
        the language is one calls accept. The longest call's 50-minute ceiling is
        the field's own bound.
        """
        if voice is None:
            return []
        if voice.provider is None:
            return ["Voice: choose a provider and a model, or remove the voice section"]
        provider = realtime_models.by_provider(voice.provider)
        if provider is None:
            return [f"Voice: {voice.provider} cannot hold voice conversations on this deployment"]
        problems: list[str] = []
        catalog_model = voice.base_model if provider.deployment else voice.model
        if catalog_model is None:
            return [f"Voice: choose a model for {voice.provider}"]
        entry = realtime_models.offered(voice.provider, catalog_model)
        if entry is None:
            return [
                f"Voice: '{catalog_model}' is not a realtime model this deployment offers for {voice.provider}"
            ]
        if provider.deployment and not voice.deployment:
            problems.append(f"Voice: name the Azure deployment that runs {catalog_model}")
        if voice.voice is not None and voice.voice not in entry.voices:
            problems.append(f"Voice: {catalog_model} has no voice called '{voice.voice}'")
        if voice.secret_id is None:
            problems.append(f"Voice: choose a key for {voice.provider} to hold calls with")
        else:
            problem = await provider_keys.key_problem(
                self.db,
                voice.secret_id,
                organization_id=ctx.organization_id,
                provider=voice.provider,
                kind=provider.secret_kind,
                feature="voice conversations",
                ctx=ctx,
            )
            if problem is not None:
                problems.append(f"Voice: {problem}")
        if voice.language is not None and voice.language not in speech_to_text.LANGUAGES:
            problems.append(f"Voice: '{voice.language}' is not a language code calls accept")
        return problems

    async def _delegation_problems(
        self, ctx: AuthContext, spec: AgentSpec, *, agent_id: UUID | None
    ) -> _SpecProblems:
        """Everything wrong with what this agent delegates to.

        Three things, checked together because they interact: the specialists
        defined inline, the pins to published agents, and the policy governing
        both. The parent's model addresses a specialist and a delegate the same
        way - by name - so a collision between the two kinds is invisible to
        either half checked alone.

        `max_depth` and `max_fanout` are deliberately absent: they are bounded by
        the config model, and a second check here would be a second place to edit
        when a bound moves - the kind of duplication that ends with the two
        disagreeing and the looser one winning.
        """
        binding = delegation_binding(spec)
        if binding is None:
            if spec.subagents or spec.external_agents:
                # A pin nothing reads: the capability is what turns these into
                # tools, so without it they are configuration that reads as a
                # decision and has no effect - and the author who wired up three
                # delegates is the last person who would notice.
                return _SpecProblems(
                    [
                        "This agent names delegates, but its delegation capability is not "
                        "enabled - nothing would ever call them. Enable it, or remove them."
                    ]
                )
            return _SpecProblems()
        try:
            config = SubagentsConfig.model_validate(binding.config)
        except ValidationError:
            # `_binding_problems` has already reported the configuration itself.
            # A policy that does not parse says nothing further about the
            # specialists it would have carried, and guessing at half of one
            # would report problems against a shape nobody wrote.
            return _SpecProblems()

        problems = _SpecProblems()
        names: list[str] = []
        # What the runtime lends each specialist, chosen the way it chooses them.
        share = set(config.share_with_delegates) - {DELEGATION_CAPABILITY_ID}
        shared = [
            binding for binding in spec.capabilities if binding.enabled and binding.id in share
        ]
        for specialist in config.inline:
            names.append(specialist.name)
            problems.merge(
                await self._specialist_problems(
                    ctx,
                    specialist,
                    shared=shared,
                    personal=spec.model_credential_mode == "personal",
                )
            )
        problems.add(_share_problems(spec, config), fix=STOP_SHARING_UNBOUND)

        problems.add(await self.personal_delegation_problems(ctx, spec))
        pins = await self._resolve_pins(ctx, spec.subagents)
        problems.add(pins.problems)
        # A pinned version passed this check at its own publish, on its own
        # bindings; what it is lent here can still leave it a desktop and no
        # desktop sandbox, and the fix is in this agent's share list.
        for delegate in pins.delegates:
            problems.add(personal_model_problems(_inheriting(delegate.spec, shared)))
            if await _computer_use_sandbox_problems(
                self.db, ctx, _inheriting(delegate.spec, shared)
            ):
                problems.add(
                    [
                        f"Delegate '{delegate.spec.name}' would be lent computer use's "
                        "desktop in the sandbox but no desktop sandbox to run it in. "
                        "Share a 'sandbox' on the 'desktop' runtime with delegates "
                        "too, or stop sharing 'computer_use'."
                    ]
                )
            # What it is lent can clash with its own tools' names too (#2890).
            # Only that half: its own clashes are its author's, refused at its
            # own publish, and a parent cannot fix them.
            own = set(_rename_clash_problems(delegate.spec))
            problems.add(
                [
                    f"Delegate '{delegate.spec.name}', with what this agent shares: {problem}"
                    for problem in _rename_clash_problems(_inheriting(delegate.spec, shared))
                    if problem not in own
                ]
            )
        # A delegate's handle is its row's slug; a specialist's is the name as
        # typed, which is already constrained to what a tool argument can carry.
        # Both are what the runtime hands the model, which is the only namespace
        # a collision can happen in.
        names.extend(pins.handles)
        remote = await self._external_agent_problems(ctx, spec)
        problems.add(remote[0])
        names.extend(remote[1])
        problems.add(_collision_problems(names))
        problems.add(
            await self._cycle_problems(ctx, pins.delegates, agent_id=agent_id, root_name=spec.name)
        )
        return problems

    async def _external_agent_problems(
        self, ctx: AuthContext, spec: AgentSpec
    ) -> tuple[list[str], list[str]]:
        """Remote agents named that this organization has not registered, and the
        handles of those it has - which share the namespace delegates are called in."""
        ids = [ref.external_agent_id for ref in spec.external_agents]
        found = await external_agent_repo.get_many(
            self.db, ids, organization_id=ctx.organization_id
        )
        problems = [
            f"Remote agent {ref_id} is not registered in this organization."
            for ref_id in ids
            if ref_id not in found
        ]
        # Its key is lent to every run, as a capability's is, so the publisher
        # must reach it - `_secret_problems` gives the reason, and a registration
        # is made by anybody who may edit agents, with a key of their own.
        for ref_id in ids:
            registered = found.get(ref_id)
            if registered is None or registered.secret_id is None:
                continue
            secret = await organization_secret_repo.get(
                self.db, registered.secret_id, organization_id=ctx.organization_id
            )
            if secret is None or not await resolve_access(
                self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
            ):
                problems.append(
                    f"Remote agent '{registered.slug}' sends a key you cannot use; "
                    "ask whoever registered it to share the key, or register it with your own."
                )
        return problems, [found[ref_id].slug for ref_id in ids if ref_id in found]

    async def _specialist_problems(
        self,
        ctx: AuthContext,
        specialist: SpecialistSpec,
        *,
        shared: list[CapabilityBindingSpec],
        personal: bool = False,
    ) -> _SpecProblems:
        """Everything wrong with a specialist defined inside this agent.

        The same checks the parent's own bindings and collections get, through the
        same helpers rather than a copy of them. A specialist is a typed subset of
        an agent, and a second validator for it would be a second set of rules to
        keep in step - which is how a specialist becomes the quiet route to a
        capability the organization never granted, a key the publisher cannot
        read, or a collection or a skill nobody shared with them. It is the
        tempting place to smuggle exactly those in, precisely because nobody
        thinks of it as an agent.

        Every problem carries the specialist's name. A Builder form has one input
        per specialist and cannot point at the right one otherwise. `shared` is
        the parent's bindings the specialist inherits, which is where a desktop
        in the sandbox finds one when the specialist binds none itself.
        """
        problems = _SpecProblems()
        for binding in specialist.capabilities:
            problems.merge(await self._binding_problems(ctx, binding))
        problems.merge(_run_limit_problems(specialist.capabilities))
        problems.merge(_verification_problems(specialist.capabilities))
        problems.add(await self._collection_problems(ctx, specialist.collection_ids))
        problems.add(
            await self.skill_problems(ctx, specialist.skill_ids, specialist.skill_bindings)
        )
        problems.add(await self._context_problems(ctx, specialist.context_ids))
        # A specialist naming no profile runs on the parent's, which publish has
        # already checked - so only a profile it *did* name is a reference that
        # can be broken, or borrowed from another organization.
        if specialist.model_profile_id is not None:
            problems.add(
                await self.model_profile_problems(
                    ctx, specialist.model_profile_id, personal=personal
                )
            )
        # Its instructions are filled the way the parent's are, so a typo in a
        # variable is refused here too rather than sent to the model as braces.
        as_agent = specialist.to_agent_spec(fallback_model_profile_id=None)
        if personal:
            as_agent = _inheriting(as_agent, shared).model_copy(
                update={"model_credential_mode": "personal"}
            )
            problems.add(personal_model_problems(as_agent))
        problems.merge(_variable_problems(as_agent))
        problems.merge(_output_schema_problems(as_agent))
        problems.add(
            await _computer_use_sandbox_problems(self.db, ctx, _inheriting(as_agent, shared))
        )
        # Its own renames and what it inherits run in one agent, as the parent's do.
        problems.add(_rename_clash_problems(_inheriting(as_agent, shared)))
        return problems.within_specialist(specialist.name)

    async def _resolve_pins(self, ctx: AuthContext, refs: Sequence[SubagentRef]) -> _ResolvedPins:
        """Every way a pin to a published delegate can be wrong.

        A delegate runs inside this agent's run, for everyone who can run this
        agent, so pinning one lends it out exactly as binding a collection does -
        and the publisher has to be able to run it themselves. "Agent not found"
        therefore covers a missing row, another organization's row, and a row
        this publisher may not run, deliberately indistinguishably: a refusal
        that read differently would map the organization's private agents one
        guess at a time.

        The version is checked to belong to that agent as well as to exist. A
        version id from another agent is a cross-tenant read wearing a
        valid-looking UUID, and an existence check alone would happily run it.

        The handle each resolved pin comes back with is the agent row's `slug`,
        which is in hand because the row had to be read for the check above. It is
        read rather than derived for the reason :func:`_collision_problems`
        explains: the row owns the handle, and a name is not it.

        Returns:
            The pins that resolved, their handles, and the problems.
        """
        delegates: list[_PinnedDelegate] = []
        handles: list[str] = []
        problems: list[str] = []
        found = await agent_repo.get_many(
            self.db, [ref.agent_id for ref in refs], organization_id=ctx.organization_id
        )
        for ref in refs:
            delegate = found.get(ref.agent_id)
            if delegate is None or not await resolve_access(
                self.db, ctx, delegate, Perm.AGENTS_RUN, resource_type=AGENT
            ):
                problems.append(f"Agent not found: {ref.agent_id}")
                continue
            if delegate.status == AgentStatus.ARCHIVED.value:
                problems.append(
                    f"Agent '{delegate.name}' is archived, so nothing can delegate to it"
                )
                continue
            if delegate.kind != AgentKind.AGENT.value:
                problems.append(
                    f"Agent '{delegate.name}' is a {delegate.kind}, so nothing can delegate to it"
                )
                continue
            resolved = await self._resolve_pin(ctx, ref)
            if resolved is None:
                problems.append(
                    f"Agent '{delegate.name}' has no published version "
                    f"{ref.agent_version_id} to pin"
                )
                continue
            delegates.append(resolved)
            handles.append(delegate.slug)
        return _ResolvedPins(delegates=delegates, handles=handles, problems=problems)

    async def _resolve_pin(self, ctx: AuthContext, ref: SubagentRef) -> _PinnedDelegate | None:
        """The version a pin names, if it exists and belongs to the agent named.

        Answers `None` rather than raising, so the same lookup serves the pin
        check - which reports it - and the walk into an already published
        delegate, which does not. A stored pin whose version was deleted fails
        *that* agent's run, loudly, naming it; refusing this publish for it would
        block a parent on a problem only the delegate's author can fix, in a spec
        this publisher may not even be able to see.
        """
        version = await agent_repo.get_version(
            self.db, ref.agent_version_id, organization_id=ctx.organization_id
        )
        if version is None or version.agent_id != ref.agent_id:
            return None
        return _PinnedDelegate(
            agent_id=ref.agent_id,
            version_id=version.id,
            version=version.version,
            spec=AgentSpec.model_validate(version.spec),
        )

    async def _cycle_problems(
        self,
        ctx: AuthContext,
        pinned: Sequence[_PinnedDelegate],
        *,
        agent_id: UUID | None,
        root_name: str,
    ) -> list[str]:
        """Delegation chains that come back to an agent already in them.

        `max_depth` bounds how deep one delegation goes, not whether the graph
        loops, so a cycle is not a bounded waste - it is a run that spends the
        parent's budget delegating to itself until something else stops it. And it
        is created by the publish that closes it, which is why the walk needs to
        know whose spec this is: `A -> B -> A` cannot be seen from B's stored
        version, because the pin that closes the loop is the one being added.

        The chain is named because "there is a cycle" is unactionable; what the
        person needs to know is which pin to remove.

        Each pin is followed to the *version it names*, never to the delegate's
        current draft: what a published parent will actually call is frozen, so a
        loop somebody has since edited out of a draft is still a loop here.

        Bounded twice. Nothing is expanded twice, so a cycle already sitting in
        stored data terminates the walk rather than hanging publish. And after
        :data:`_MAX_DELEGATION_NODES` versions it stops and says so, because the
        number of pins is not bounded by the spec and every one of them is a read
        inside publish's transaction.
        """
        problems: list[str] = []
        stack = [
            _DelegationStep(
                delegate=delegate,
                chain=(root_name,),
                # The agent being published is the first ancestor, when it is
                # known. Nothing is when a draft is checked outside a publish.
                ancestors=frozenset() if agent_id is None else frozenset({agent_id}),
            )
            for delegate in pinned
        ]
        expanded: set[tuple[UUID, UUID]] = set()
        while stack:
            step = stack.pop()
            chain = (*step.chain, step.delegate.spec.name)
            if step.delegate.agent_id in step.ancestors:
                problems.append(f"Delegation comes back to where it started: {' -> '.join(chain)}")
                continue
            node = (step.delegate.agent_id, step.delegate.version_id)
            if node in expanded:
                continue
            if len(expanded) >= _MAX_DELEGATION_NODES:
                problems.append(
                    f"This agent reaches more than {_MAX_DELEGATION_NODES} pinned delegate "
                    "versions, which is more than publish can check. Delegate to fewer agents."
                )
                break
            expanded.add(node)
            ancestors = step.ancestors | {step.delegate.agent_id}
            for ref in step.delegate.spec.subagents:
                deeper = await self._resolve_pin(ctx, ref)
                if deeper is not None:
                    stack.append(_DelegationStep(delegate=deeper, chain=chain, ancestors=ancestors))
        return problems

    async def publish_starter_for_model(
        self, ctx: AuthContext, agent_id: UUID, model_profile_id: UUID
    ) -> bool:
        """Bootstrap only the installed starter's canonical, model-independent version.

        The selected model is validated for this signed-in caller but is never
        written into the shared version. Manual draft edits are left untouched.
        Generic draft publication still requires a named model and publish access.
        """
        from app.agents.model_resolver import get_provider
        from app.services.agent_defaults import STARTER
        from app.services.model_profile import ModelProfileService
        from app.services.personal_model_key import personal_connection_owner
        from app.services.shipped_agents import ShippedAgentService
        from app.services.subscription_accounts import SubscriptionAccountService

        personal_connection_owner(ctx)
        await organization_assistant_repo.lock_for_install(self.db, ctx.organization_id)
        starter = await agent_repo.get_shipped_starter(self.db, organization_id=ctx.organization_id)
        if starter is None or starter.id != agent_id:
            return False
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_RUN, for_update=True)
        if (
            agent.status == AgentStatus.ARCHIVED.value
            or agent.shipped_template is None
            or agent.shipped_template.get("key") != STARTER
        ):
            return False
        published = None
        if agent.current_version_id is not None:
            version = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if version is None:
                raise NotFoundError(message="The shipped agent's published version is missing")
            published = AgentSpec.model_validate(version.spec)
            if published.model_profile_id is not None:
                return False
        elif agent.status != AgentStatus.DRAFT.value:
            return False
        canonical = (
            published
            if published is not None
            else await ShippedAgentService(self.db).canonical_starter_spec(ctx)
        )
        effective = canonical.model_copy(update={"model_profile_id": model_profile_id})
        await self.validate_spec(ctx, effective, agent_id=agent.id)
        resolved = await ModelProfileService(self.db).resolve(ctx, profile_id=model_profile_id)
        if get_provider(
            resolved.provider
        ).personal_gateway and resolved.model not in await SubscriptionAccountService(
            self.db
        ).models(ctx):
            raise BadRequestError(
                message="Choose a model available on your own connected subscription account"
            )
        if published is None:
            await self._freeze(
                ctx,
                agent,
                canonical,
                note="Bootstrap model-independent AgenticOS",
                draft=AgentSpec.model_validate(agent.draft_spec),
                notify_evals=False,
            )
        return True

    async def publish(
        self, ctx: AuthContext, agent_id: UUID, *, note: str | None = None
    ) -> AgentVersion:
        """Validate and freeze one locked draft; saves and promotions wait for its commit.

        The agent lock also serializes MAX(version)+1 allocation with rollback.
        A save waiting behind this publication retains its newer draft afterwards.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
        spec = AgentSpec.model_validate(agent.draft_spec)
        await self.validate_spec(ctx, spec, agent_id=agent.id)
        version = await self._freeze(ctx, agent, spec, note=note, draft=spec)
        # The authoring assistant's suggestions were for the draft just frozen:
        # their decisions are final now, and Undo would edit a published version.
        batch = await authoring_repo.get_open_batch(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id, lock=True
        )
        if batch is not None:
            await authoring_repo.close_batch(self.db, batch=batch, status=BatchStatus.PUBLISHED)
        return version

    async def publish_spec(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        spec: AgentSpec,
        *,
        draft: AgentSpec,
        note: str | None = None,
    ) -> AgentVersion:
        """Publish a spec that is not the draft, and leave `draft` as the agent's draft.

        For a change made to what is published rather than to what is being edited:
        the published spec with one thing changed goes live, and the draft takes the
        same change and keeps the rest of its unfinished edits. Its open authoring
        suggestions stay open, because the draft they were made for was not frozen.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
        previous_draft = AgentSpec.model_validate(agent.draft_spec)
        previous_published: AgentSpec | None = None
        if agent.current_version_id is not None:
            published = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if published is None:
                raise NotFoundError(message="The agent's published version is missing")
            previous_published = AgentSpec.model_validate(published.spec)
        spec = await MonetaryService(self.db).agent_budget(
            ctx.organization_id, spec, previous=previous_published, preserve_terms=True
        )
        draft = await MonetaryService(self.db).agent_budget(
            ctx.organization_id, draft, previous=previous_draft
        )
        await self.validate_spec(ctx, spec, agent_id=agent.id)
        return await self._freeze(ctx, agent, spec, note=note, draft=draft)

    async def callers(self, ctx: AuthContext, agent_id: UUID) -> AgentCallerList:
        """Published agents pinning this agent, with pins visible to configuration readers.

        What the publish dialog offers to move along with a publish. A caller the
        person may not inspect is counted in `hidden` and never named.
        """
        agent = await self.get(ctx, agent_id)
        pairs = await agent_repo.pinning_callers(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        rows = [caller for caller, _ in pairs]
        visible = await self._visible_callers(ctx, rows)
        publishable = await self._publishable_callers(
            ctx, [caller for caller in rows if caller.id in visible]
        )
        pins = {
            caller.id: _pin_of(AgentSpec.model_validate(published.spec), agent.id)
            for caller, published in pairs
            if caller.id in visible
        }
        numbers = await agent_repo.get_versions_by_ids(
            self.db,
            [pin for pin in pins.values() if pin is not None],
            organization_id=ctx.organization_id,
        )
        items = []
        for caller, _ in pairs:
            if caller.id not in visible:
                continue
            pin = pins[caller.id]
            pinned = numbers.get(pin) if pin is not None else None
            items.append(
                AgentCaller(
                    agent_id=caller.id,
                    name=caller.name,
                    pinned_version=pinned.version if pinned is not None else None,
                    stale=pin != agent.current_version_id,
                    can_publish=caller.id in publishable,
                )
            )
        return AgentCallerList(items=items, hidden=len(pairs) - len(items))

    async def delegators_of(self, ctx: AuthContext, agent: Agent) -> tuple[list[Agent], int]:
        """Live agents a run of which may delegate to `agent`, and how many more are unseen.

        A parent counts when its current version or any of its environments' pinned
        versions delegates to it, since a run targeting that environment loads that
        version. A parent the caller may not inspect is only counted.
        """
        rows = await agent_repo.delegating_agents(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        visible = await self._visible_callers(ctx, rows)
        return [row for row in rows if row.id in visible], len(rows) - len(visible)

    async def _visible_callers(self, ctx: AuthContext, callers: Sequence[Agent]) -> set[UUID]:
        visible = await accessible_ids(
            self.db,
            ctx,
            [caller for caller in callers if caller.workflow_id is None],
            Perm.AGENTS_CONFIGURATION,
            resource_type=AGENT,
        )
        # A workflow step's agent inherits the workflow's visibility.
        workflow_ids = {caller.workflow_id for caller in callers if caller.workflow_id is not None}
        if workflow_ids:
            workflows = await workflow_repo.get_by_ids(
                self.db, list(workflow_ids), organization_id=ctx.organization_id
            )
            visible_workflows = await accessible_ids(
                self.db, ctx, workflows, Perm.WORKFLOWS_VIEW, resource_type=WORKFLOW
            )
            visible.update(
                caller.id for caller in callers if caller.workflow_id in visible_workflows
            )
        return visible

    async def _publishable_callers(self, ctx: AuthContext, callers: Sequence[Agent]) -> set[UUID]:
        publishable = await accessible_ids(
            self.db,
            ctx,
            [
                caller
                for caller in callers
                if caller.workflow_id is None and _may_change_system_agent(ctx, caller)
            ],
            Perm.AGENTS_PUBLISH,
            resource_type=AGENT,
        )
        if publishable and not PrincipalService.holds(ctx, Perm.ORG_SETTINGS):
            assistant = await organization_assistant_repo.get(self.db, ctx.organization_id)
            if assistant is not None:
                publishable.discard(assistant.agent_id)
        return publishable

    async def publish_with_callers(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        note: str | None,
        update_callers: Sequence[UUID],
    ) -> AgentPublished:
        """Publish the draft, then republish each named caller pinned to the new version.

        One transaction: a caller that may not be republished, or whose spec
        refuses with the new pin, refuses the whole publish, this agent's
        version included. Pinning stays a decision - the person names every
        caller that moves - but it is one decision instead of one per caller.
        """
        wanted = sorted(set(update_callers))
        if not wanted:
            version = await self.publish(ctx, agent_id, note=note)
            return AgentPublished.model_validate(version)

        delegate = await self.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH)
        candidates = await agent_repo.get_many(self.db, wanted, organization_id=ctx.organization_id)
        # Refuse unknown or unauthorized callers before locking any agent.
        await self._check_caller_pins(
            ctx, delegate, wanted, [candidates[row_id] for row_id in wanted if row_id in candidates]
        )

        # Include the target in the order: two published agents can pin
        # each other's older versions, and both can be published at once.
        locked: list[Agent] = []
        for row_id in sorted({agent_id, *wanted}):
            row = await agent_repo.get(
                self.db, row_id, organization_id=ctx.organization_id, for_update=True
            )
            if row is not None and row_id != agent_id:
                locked.append(row)
        # The locked reads refresh rows that a concurrent publish may have changed.
        published = await self._check_caller_pins(ctx, delegate, wanted, locked)
        version = await self.publish(ctx, agent_id, note=note)
        updated = await self._move_callers(ctx, delegate, version, locked, published)
        return AgentPublished.model_validate(version).model_copy(
            update={"callers_updated": updated}
        )

    async def _check_caller_pins(
        self,
        ctx: AuthContext,
        delegate: Agent,
        wanted: Sequence[UUID],
        candidates: Sequence[Agent],
    ) -> dict[UUID, AgentSpec]:
        """Return the requested pins, refusing anything the publisher cannot move."""
        visible = await self._visible_callers(ctx, candidates)
        published: dict[UUID, AgentSpec] = {}
        for row in candidates:
            if row.id not in visible or row.status == AgentStatus.ARCHIVED.value:
                continue
            if row.current_version_id is None:
                continue
            current = await agent_repo.get_version(
                self.db, row.current_version_id, organization_id=ctx.organization_id
            )
            if current is None:
                continue
            spec = AgentSpec.model_validate(current.spec)
            if _pin_of(spec, delegate.id) is not None:
                published[row.id] = spec
        unknown = [caller_id for caller_id in wanted if caller_id not in published]
        if unknown:
            raise refused_field(
                "update_callers",
                f"Not an agent that delegates to '{delegate.name}': "
                + ", ".join(str(caller_id) for caller_id in unknown),
                agent_ids=unknown,
            )
        callers = [row for row in candidates if row.id in published]
        publishable = await self._publishable_callers(ctx, callers)
        blocked = [row for row in callers if row.id not in publishable]
        if blocked:
            raise AuthorizationError(
                message="You may not republish "
                + ", ".join(f"'{row.name}'" for row in blocked)
                + f", so they cannot move onto the next version of '{delegate.name}'",
                details={"agent_ids": [row.id for row in blocked]},
            )
        return published

    async def _move_callers(
        self,
        ctx: AuthContext,
        delegate: Agent,
        version: AgentVersion,
        callers: Sequence[Agent],
        published: Mapping[UUID, AgentSpec],
    ) -> list[CallerUpdated]:
        """Republish each caller with its pin on the delegate moved to `version`."""
        updated: list[CallerUpdated] = []
        for row in callers:
            draft = AgentSpec.model_validate(row.draft_spec)
            try:
                frozen = await self.publish_spec(
                    ctx,
                    row.id,
                    _repinned(published[row.id], delegate.id, version.id),
                    draft=_repinned(draft, delegate.id, version.id),
                    note=f"Moved {delegate.name} to version {version.version}",
                )
            except BadRequestError as exc:
                raise BadRequestError(
                    message=(
                        f"'{row.name}' does not publish with '{delegate.name}' version "
                        f"{version.version}: {exc.message}"
                    ),
                    details={
                        "agent_id": row.id,
                        "problems": (exc.details or {}).get("problems", []),
                    },
                ) from exc
            updated.append(CallerUpdated(agent_id=row.id, name=row.name, version=frozen.version))
        return updated

    async def _freeze(
        self,
        ctx: AuthContext,
        agent: Agent,
        spec: AgentSpec,
        *,
        note: str | None,
        draft: AgentSpec,
        notify_evals: bool = True,
    ) -> AgentVersion:
        """Freeze a validated spec as the agent's next version, and move what follows it."""
        # Publish is where the spec is confirmed against this deployment's own
        # registry and models, so the frozen copy carries this deployment's spec
        # version - not whatever an imported draft claimed. Otherwise the number
        # is write-only: a `spec_version: 3` YAML publishes carrying constructs
        # this code understands and stays labelled 3.
        spec.spec_version = SPEC_VERSION
        draft.spec_version = SPEC_VERSION
        frozen = spec.model_dump(mode="json")
        # A publish ends with housekeeping, which locks before the audit chain.
        await hold_housekeeping_then_audit(
            self.db,
            organizations=[agent.organization_id],
            audit_organization_id=ctx.organization_id,
        )

        number = await agent_repo.next_version_number(self.db, agent_id=agent.id)
        version = await agent_repo.create_version(
            self.db,
            agent_id=agent.id,
            organization_id=ctx.organization_id,
            version=number,
            spec=frozen,
            note=note,
            published_by_user_id=ctx.user_id,
        )
        # The draft takes the stamped copy too: left at the number it was saved
        # with, a draft that is exactly what was just published reads as
        # "differs from" it, and stays that way until somebody edits it.
        await agent_repo.update(
            self.db,
            agent=agent,
            update_data={
                "status": AgentStatus.PUBLISHED.value,
                "draft_spec": frozen if draft is spec else draft.model_dump(mode="json"),
            },
        )
        # `current_version_id` is the default environment's pointer, so the step
        # that moves environments is the step that moves it - see below.
        served_before = await served_versions(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id
        )
        previous = agent.current_version_id
        replaced = await self._bound_by_followers(agent)
        headed = await self._move_environments_that_follow(ctx, agent=agent, version=version)
        await refuse_unbounded_bindings(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            served_before=served_before,
        )
        await self.withdraw_creator_consent(ctx, agent, environment_ids=headed)
        from app.services.housekeeping import HousekeepingService

        housekeeping = HousekeepingService(self.db)
        await housekeeping.reconsider(
            agent.organization_id,
            resource_type="agent",
            resource_id=agent.id,
            actor_user_id=ctx.subject_id,
            change=lambda: housekeeping.served_change(
                agent, served_before=previous, what="published"
            ),
        )
        await housekeeping.freed(
            agent.organization_id, resources=sorted(replaced - _bindings(spec))
        )
        if notify_evals:
            from app.services.eval_suite import EvalSuiteService

            await EvalSuiteService(self.db).version_published(ctx, agent=agent, version=version)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.published",
            target_type="agent",
            target_id=str(agent.id),
            details={"version": number, "note": note},
        )
        await self._audit_shared_workspace(ctx, agent=agent, spec=spec, version=number)
        return version

    async def _audit_shared_workspace(
        self, ctx: AuthContext, *, agent: Agent, spec: AgentSpec, version: int
    ) -> None:
        """Record that this agent's workspace is now shared between people.

        `session_scope="agent"` means any user of the agent reads what another
        user wrote. It ships without a permission of its own, so the audit entry
        is what makes the decision answerable afterwards: a member who opens a
        chat and finds a file they never created can be told when the sharing
        started and who chose it, instead of being left to conclude that
        something leaked.
        """
        config = sandbox_config(spec)
        if config is None or config.session_scope != "agent":
            return
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.workspace_shared",
            target_type="agent",
            target_id=str(agent.id),
            details={
                "version": version,
                "session_scope": config.session_scope,
                "backend": config.backend,
            },
        )

    async def _bound_by_followers(self, agent: Agent) -> set[tuple[str, UUID]]:
        """The skills and MCP connections the versions a publish is about to replace bind."""
        environments = await agent_environment_repo.following_latest(
            self.db, agent_id=agent.id, organization_id=agent.organization_id
        )
        versions = await agent_repo.get_versions_by_ids(
            self.db,
            sorted({environment.version_id for environment in environments}),
            organization_id=agent.organization_id,
        )
        bound: set[tuple[str, UUID]] = set()
        for version in versions.values():
            try:
                bound |= _bindings(AgentSpec.model_validate(version.spec))
            except ValidationError:
                # The nightly pass still judges whatever an unreadable old version bound.
                continue
        return bound

    async def withdraw_creator_consent(
        self, ctx: AuthContext, agent: Agent, *, environment_ids: Collection[UUID]
    ) -> None:
        """Switch "run as me" off on the triggers somebody else made, as the code they run changes.

        A creator who let a trigger act as them agreed to what the agent did then.
        A new version put in front of their trigger by somebody else - a publish
        an environment follows, a promotion, a rollback - could read their mailbox
        with their connections, so their consent does not carry over to it; their
        own publishes keep it (#2027) - in person, which includes a key or MCP
        token they issued. By an administrator impersonating them, or an agent's
        run credential, it is somebody else's publish: the rule
        `agent_trigger._acts_as_themselves` sets for granting the consent holds
        for keeping it.

        Only the triggers in `environment_ids` - the environments the new version
        reaches - lose it (#3290). A trigger elsewhere goes on running the version
        its creator agreed to, and withdrawing there stopped it for nothing:
        the flag is part of its source scope, so the routine waited for its
        owner's review. An explicitly pinned routine keeps its immutable spec, so
        it keeps its consent too.
        """
        if not environment_ids:
            return
        from app.services.personal_policy import consenting_for

        default = await agent_environment_repo.get_default_for_agent(self.db, agent_id=agent.id)
        in_person = consenting_for(ctx)
        withdrawn = await agent_trigger_repo.withdraw_creator_consent(
            self.db,
            agent_id=agent.id,
            kept_for=ctx.user_id if in_person else None,
            environment_ids=list(environment_ids),
            include_unscoped=default is not None and default.id in environment_ids,
        )
        if withdrawn:
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="agent_trigger.creator_consent_withdrawn",
                target_type="agent",
                target_id=str(agent.id),
                details={"triggers": withdrawn},
            )

    async def _move_environments_that_follow(
        self, ctx: AuthContext, *, agent: Agent, version: AgentVersion
    ) -> set[UUID]:
        """Repoint the environments that asked to follow publishes, and no others.

        Returns the environments `version` is headed for: the ones moved now, and
        the guarded followers `PromotionGateService.follow` moves once their guards
        pass. Withdrawing creator consent reads it, and does so now for both -
        moving onto the version later withdraws none.

        **Publishing mints a version; putting it somewhere is a separate
        decision.** This used to repoint the default whatever it was, so
        "publish" and "deploy to production" were one click with nothing on
        screen saying so - an author fixing a prompt changed what the live Slack
        bot answered with, in the same action.

        An environment in `tracks_latest` mode is the exception it asked to be:
        a `dev` somebody is iterating in follows every publish, which is the
        whole reason that mode exists.

        The **first** publish is different, and has to be: an agent with no
        environment has nowhere to run at all, so it gets its `production`
        default here, on the version that just appeared - and **following
        publishes**. With one environment there is nothing to promote between,
        and pinning it made every change a publish and then a promotion before it
        could be tried. Somebody who adds a `dev` or a `staging` pins
        `production`, and from then on a publish leaves it where it is.

        `Agent.current_version_id` mirrors the default environment, which is what
        a surface naming no environment resolves through - so it moves when that
        environment moves, and a publish that moves nothing moves it neither.
        """
        default = await agent_environment_repo.get_default_for_agent(self.db, agent_id=agent.id)
        if default is None:
            default = await agent_environment_repo.create(
                self.db,
                organization_id=ctx.organization_id,
                agent_id=agent.id,
                name="production",
                version_id=version.id,
                is_default=True,
                tracks_latest=True,
                created_by_user_id=ctx.user_id,
            )
            headed = {default.id}
        elif agent.kind != AgentKind.AGENT.value:
            # A system agent runs on its default environment alone, so a publish
            # always moves it, pinned or not.
            default = await agent_environment_repo.update(
                self.db,
                environment=default,
                update_data={"version_id": version.id, "tracks_latest": True},
            )
            headed = {default.id}
        else:
            following = await agent_environment_repo.following_latest(
                self.db, agent_id=agent.id, organization_id=ctx.organization_id
            )
            # One that names guards waits for them to pass on the new version -
            # `PromotionGateService.follow` moves it then.
            guarded = await promotion_gate_repo.guards_for(
                self.db,
                [environment.id for environment in following],
                organization_id=ctx.organization_id,
            )
            headed = {environment.id for environment in following}
            for environment in following:
                if environment.id in guarded:
                    continue
                await agent_environment_repo.update(
                    self.db, environment=environment, update_data={"version_id": version.id}
                )
                if environment.id == default.id:
                    default = environment
        await agent_repo.update(
            self.db, agent=agent, update_data={"current_version_id": default.version_id}
        )
        return headed

    async def rollback(
        self, ctx: AuthContext, agent_id: UUID, *, to_version_id: UUID
    ) -> AgentVersion:
        """Republish an earlier spec as a new version.

        History stays linear: the timeline shows that a rollback happened rather
        than pretending the bad version never existed.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
        source = await agent_repo.get_version(
            self.db, to_version_id, organization_id=ctx.organization_id
        )
        if source is None or source.agent_id != agent.id:
            raise NotFoundError(
                message="Version not found", details={"version_id": str(to_version_id)}
            )

        spec = AgentSpec.model_validate(source.spec)
        await self.validate_spec(ctx, spec, agent_id=agent.id)

        number = await agent_repo.next_version_number(self.db, agent_id=agent.id)
        version = await agent_repo.create_version(
            self.db,
            agent_id=agent.id,
            organization_id=ctx.organization_id,
            version=number,
            spec=source.spec,
            note=f"Rollback to v{source.version}",
            published_by_user_id=ctx.user_id,
        )
        await agent_repo.update(
            self.db,
            agent=agent,
            update_data={
                "status": AgentStatus.PUBLISHED.value,
                "draft_spec": source.spec,
            },
        )
        # A rollback is a publish of an older spec, so it lands the same way: the
        # version exists, and what serves it is a promotion. Putting the old
        # version back in front of people directly is one click on the history
        # row - promote - rather than two here.
        served_before = await served_versions(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id
        )
        previous = agent.current_version_id
        headed = await self._move_environments_that_follow(ctx, agent=agent, version=version)
        from app.services.eval_suite import EvalSuiteService

        # A rollback is a publish: the suites a publish runs - a guarded
        # follower's guards among them - run on the version it minted.
        await EvalSuiteService(self.db).version_published(ctx, agent=agent, version=version)
        await refuse_unbounded_bindings(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            served_before=served_before,
        )
        await self.withdraw_creator_consent(ctx, agent, environment_ids=headed)
        from app.services.housekeeping import HousekeepingService

        housekeeping = HousekeepingService(self.db)
        await housekeeping.reconsider(
            agent.organization_id,
            resource_type="agent",
            resource_id=agent.id,
            actor_user_id=ctx.subject_id,
            change=lambda: housekeeping.served_change(
                agent, served_before=previous, what="published"
            ),
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.rolled_back",
            target_type="agent",
            target_id=str(agent.id),
            details={"from_version": source.version, "new_version": number},
        )
        return version

    async def archive(self, ctx: AuthContext, agent_id: UUID) -> Agent:
        """Retire an agent, keeping its history and its runs.

        What people mean by "delete an agent" is almost always this: stop it,
        keep the trail. Real deletion is a separate, deliberate act.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        await self._refuse_retiring_system_agent(ctx, agent, action="archived")
        if await organization_assistant_repo.for_agent(self.db, agent.id) is not None:
            # Archived, it would still read as ready in the corner and refuse every
            # run; switching it off is the way to retire it.
            raise BadRequestError(
                message="Switch the AI Architect off in Settings instead of archiving it",
                details={"agent_id": agent.id},
            )
        updated = await agent_repo.update(
            self.db,
            agent=agent,
            update_data={
                "status": AgentStatus.ARCHIVED.value,
                "archived_at": agent.archived_at or datetime.now(UTC),
            },
        )
        from app.services.agent_archive import AgentArchiveService

        await hold_housekeeping_then_audit(
            self.db, organizations=[ctx.organization_id], audit_organization_id=ctx.organization_id
        )
        stopped = await AgentArchiveService(self.db).cascade(ctx, updated)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.archived",
            target_type="agent",
            target_id=str(agent.id),
            details={"name": agent.name, **({"stopped": stopped} if stopped else {})},
        )
        from app.services.housekeeping import HousekeepingService

        await HousekeepingService(self.db).reconsider(
            ctx.organization_id,
            resource_type="agent",
            resource_id=agent.id,
            actor_user_id=ctx.subject_id,
            change=None,
        )
        return updated

    async def _refuse_retiring_system_agent(
        self, ctx: AuthContext, agent: Agent, *, action: str
    ) -> None:
        """Refuse archiving or deleting a system agent something still runs on.

        The organization's default of a kind is what every dataset, knowledge base
        and session that picked none falls back to, so it is never retired; one
        the organization made is, once nothing names it or is busy with it.

        Raises:
            BadRequestError: The agent is a default, or is still in use.
        """
        if agent.kind == AgentKind.AGENT.value:
            return
        if agent.system_key is not None:
            raise BadRequestError(
                message=(
                    f"'{agent.name}' is the organization's default {agent.kind}, which "
                    f"everything that picked no other runs on, so it cannot be {action}. "
                    "Change its instructions or model instead."
                ),
                details={"agent_id": agent.id, "system_key": agent.system_key},
            )
        uses = await agent_repo.system_agent_uses(
            self.db, agent.id, organization_id=ctx.organization_id
        )
        if uses:
            raise BadRequestError(
                message=(
                    f"'{agent.name}' is still used by {', '.join(uses)}. Pick another "
                    f"{agent.kind} there, or let it finish, before it is {action}."
                ),
                details={"agent_id": agent.id, "uses": uses},
            )

    async def unarchive(self, ctx: AuthContext, agent_id: UUID) -> Agent:
        """Bring a retired agent back.

        It returns to what it was, which is decided by whether it has a version
        to run - not by remembering the status it had. Reviving something as
        published when its version was since deleted would be claiming it can
        run, and the run would be the thing that found out.

        Raises:
            BadRequestError: If the agent is not archived. Silently succeeding
                would make "restore" look like it did something.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        if agent.status != AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message=f"Agent '{agent.name}' is not archived",
                details={"agent_id": str(agent.id), "status": agent.status},
            )
        # Restoring is a transition into the counted state, since the ceiling counts
        # live agents only: without this an organization at its limit archives one,
        # creates a replacement and restores what it archived.
        await self._refuse_past_the_ceiling(ctx)
        restored = (
            AgentStatus.PUBLISHED.value
            if agent.current_version_id is not None
            else AgentStatus.DRAFT.value
        )
        updated = await agent_repo.update(
            self.db, agent=agent, update_data={"status": restored, "archived_at": None}
        )
        from app.services.agent_archive import AgentArchiveService

        await AgentArchiveService(self.db).restore(ctx, updated)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.unarchived",
            target_type="agent",
            target_id=str(agent.id),
            details={"name": agent.name, "status": restored},
        )
        return updated

    async def set_avatar(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        file_data: bytes,
        content_type: str | None,
    ) -> Agent:
        """Replace an agent's picture.

        Raises:
            BadRequestError: If the file is not an image this platform accepts,
                or is over the size limit.
        """
        mime = self._validate_avatar(file_data, content_type)
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        return await self._write_avatar(agent, file_data=file_data, content_type=mime)

    @staticmethod
    def _validate_avatar(file_data: bytes, content_type: str | None) -> str:
        if content_type not in IMAGE_MIME_TYPES:
            raise BadRequestError(message="Only JPEG, PNG, WebP, and GIF images are allowed")
        if len(file_data) > MAX_AVATAR_SIZE:
            raise BadRequestError(message="Avatar image too large. Maximum 2MB.")

        return content_type

    async def _write_avatar(self, agent: Agent, *, file_data: bytes, content_type: str) -> Agent:
        """The caller created this agent or has checked edit access to it."""
        storage = get_file_storage()
        if agent.avatar_url:
            # A replaced picture is not worth failing an upload over, and the
            # old file is unreachable the moment the row stops pointing at it.
            with contextlib.suppress(Exception):
                await storage.delete(agent.avatar_url)
        # Stored under a suffix from the validated type, not the caller's
        # filename, so a valid image is renderable whatever it was named (#702).
        path = await storage.save(
            f"avatars/agents/{agent.id}", avatar_filename(content_type), file_data
        )
        return await agent_repo.update(self.db, agent=agent, update_data={"avatar_url": path})

    async def set_avatar_color(
        self, ctx: AuthContext, agent_id: UUID, *, color: int | None
    ) -> Agent:
        """Choose the agent's default-avatar colour, or null to reset to auto.

        A column like the picture, not the spec: editing it takes the same
        access check (`AGENTS_EDIT` on this agent) but does not touch a version.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        return await agent_repo.update(self.db, agent=agent, update_data={"avatar_color": color})

    async def set_metadata(
        self, ctx: AuthContext, agent_id: UUID, *, categories: list[str], tags: list[str]
    ) -> Agent:
        """Set the agent's discovery categories and tags, or clear them with [].

        Record metadata like the avatar, not the spec: editing takes the same
        per-resource access check (`AGENTS_EDIT`, grant-aware through `self.get`,
        so a Viewer holding an explicit edit grant may retag that one agent) but
        touches no version. The lists arrive already folded by the schema
        validator, so this only persists them.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        return await agent_repo.update(
            self.db, agent=agent, update_data={"categories": categories, "tags": tags}
        )

    async def set_a2a(self, ctx: AuthContext, agent_id: UUID, *, enabled: bool) -> Agent:
        """Serve this agent over A2A, or stop (#2092).

        A publishing decision rather than an edit: turning it on makes the agent's
        name and description readable by anybody who has the card's address, and
        reachable by every key and OAuth grant of the organization allowed to run
        it. So it takes `AGENTS_PUBLISH`, grant-aware through `self.get`, and an
        agent with no published version cannot be served - it has nothing to run.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
        if enabled:
            refuse_system_agent(agent, action="serving over A2A")
            await self.require_organization_spec(ctx, AgentSpec.model_validate(agent.draft_spec))
            if agent.current_version_id is not None:
                version = await agent_repo.get_version(
                    self.db, agent.current_version_id, organization_id=ctx.organization_id
                )
                if version is None:
                    raise NotFoundError(message="Agent version not found")
                await self.require_organization_spec(ctx, AgentSpec.model_validate(version.spec))
        if enabled and agent.current_version_id is None:
            raise BadRequestError(
                message="Publish the agent before serving it over A2A",
                details={"agent_id": agent.id},
            )
        updated = await agent_repo.update(
            self.db, agent=agent, update_data={"a2a_enabled": enabled}
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.a2a_served" if enabled else "agent.a2a_withdrawn",
            target_type="agent",
            target_id=str(agent.id),
        )
        return updated

    async def avatar_path(self, ctx: AuthContext, agent_id: UUID) -> str:
        """The storage path of the agent's picture, for the route that streams it.

        The path the storage backend wrote, not a path on this host: an object
        store has no second kind, and the route hands this to the one place that
        knows how to turn either into a response (#1423).

        Reading the picture goes through the same access check as reading the
        agent: an avatar is not public just because it is an image, and an
        unguarded path would say which agent ids exist.

        Raises:
            NotFoundError: If the agent has no avatar, or the stored file is
                gone - indistinguishable to a caller, and deliberately so.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_VIEW)
        if agent.status == AgentStatus.ARCHIVED.value and not await self.may_view_configuration(
            ctx, agent
        ):
            raise NotFoundError(message="Agent not found", details={"agent_id": str(agent_id)})
        if not agent.avatar_url or not await get_file_storage().exists(agent.avatar_url):
            raise NotFoundError(
                message="This agent has no avatar", details={"agent_id": str(agent_id)}
            )
        return agent.avatar_url

    async def delete(self, ctx: AuthContext, agent_id: UUID, *, draft_only: bool = False) -> None:
        """Permanently remove an agent, its versions and its shares.

        `draft_only` is the undo of a draft made by mistake: the agent must be the
        caller's and never published, read from the row locked for this
        transaction - a publish committed since the caller looked is seen, and
        one starting now waits for the delete.

        Raises:
            BadRequestError: `draft_only`, and the agent is somebody else's or was
                published.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        await self._refuse_retiring_system_agent(ctx, agent, action="deleted")
        if draft_only and (
            agent.owner_user_id != ctx.subject_id or agent.current_version_id is not None
        ):
            raise BadRequestError(
                message="Only a never-published draft you created can be undone",
                details={"agent_id": agent.id},
            )
        # The agent's triggers go with it by CASCADE, which would silently discard
        # the provider webhook ids their auto-registered hooks are removable by -
        # so the provider side is swept first, best-effort. Imported locally:
        # the trigger service imports this module at module scope.
        from app.services.agent_trigger import AgentTriggerService
        from app.services.sandbox_workspace import SandboxWorkspaceService
        from app.services.tasks import TaskService

        await agent_repo.fence_deletion(self.db, agent.id, organization_id=ctx.organization_id)
        await TaskService(self.db).require_no_agent_execution(ctx, agent.id)
        await TaskService(self.db).purge_scope(
            "agent", agent.id, organization_id=ctx.organization_id
        )
        await AgentTriggerService(self.db).deregister_agent_webhooks(ctx, agent.id)
        # The grant table is generic and has no foreign key to the agent, so
        # nothing cascades on its behalf.
        await resource_grant_repo.delete_for_resource(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=AGENT.key,
            resource_id=agent.id,
        )
        await SandboxWorkspaceService(self.db).purge_personal_coding(
            organization_id=ctx.organization_id, agent_id=agent.id
        )
        await promotion_gate_repo.delete_agent_guards(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        name = agent.name
        await agent_repo.delete(self.db, agent)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.deleted",
            target_type="agent",
            target_id=str(agent_id),
            details={"name": name},
        )

    async def get_version(self, ctx: AuthContext, agent_id: UUID, version_id: UUID) -> AgentVersion:
        """One published version of one agent.

        Checked against the agent rather than the version alone: a version id is
        reachable only through the agent that owns it, so an agent somebody may
        not see does not leak its history through a second endpoint.

        Raises:
            NotFoundError: If the version does not exist or belongs to another
                agent - indistinguishable, deliberately.
        """
        agent = await self.get(ctx, agent_id)
        version = await agent_repo.get_version(
            self.db, version_id, organization_id=ctx.organization_id
        )
        if version is None or version.agent_id != agent.id:
            raise NotFoundError(
                message="Version not found", details={"version_id": str(version_id)}
            )
        return version

    async def list_versions(
        self, ctx: AuthContext, agent_id: UUID, *, skip: int = 0, limit: int = 25
    ) -> tuple[list[AgentVersionRead], int]:
        """One page of the timeline, with who published each entry, and the total.

        A caller with directory access also gets publisher and override addresses.
        The version and promotion history remain visible without that permission.

        The total is counted rather than taken from the page. It used to be the
        page's own length against a listing capped at fifty, so an agent
        published sixty times reported fifty versions and the ten oldest could
        not be reached at all - including whichever one an environment was still
        pinned to.
        """
        agent = await self.get(ctx, agent_id)
        versions = await agent_repo.list_versions(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id, skip=skip, limit=limit
        )
        total = await agent_repo.count_versions(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        emails = await visible_member_emails(
            self.db,
            ctx,
            user_ids=[v.published_by_user_id for v in versions if v.published_by_user_id],
        )
        from app.services.promotion_gate import PromotionGateService

        overrides = await PromotionGateService(self.db).overrides(
            ctx, [version.id for version in versions]
        )
        return [
            AgentVersionRead(
                id=version.id,
                version=version.version,
                note=version.note,
                published_by_user_id=version.published_by_user_id,
                published_by_email=emails.get(version.published_by_user_id)
                if version.published_by_user_id
                else None,
                created_at=version.created_at,
                overrides=overrides.get(version.id, []),
            )
            for version in versions
        ], total

    async def delegation_tree(self, ctx: AuthContext, agent_id: UUID) -> DelegationTree:
        """The delegation tree under this agent's draft, in one response (#276).

        The map used to walk this one hop at a time - a delegate's page, then its
        delegate's page - so the whole tree was N requests and N permission
        checks spread over N clicks. This is the server-side answer: one walk,
        the same pin resolution publish uses, bounded the same two ways the
        cycle check is (nothing past :data:`_MAX_DELEGATION_NODES` reads, and a
        pin that returns to its own branch is named as a cycle rather than
        followed).

        Depth is the *runtime* bound, not the roster's. A delegate gets the
        lower of its own `max_depth` and what this branch has left, exactly as
        `subagent_runtime` hands it down, so the tree shows what a run from this
        root can actually reach and marks the rest `truncated` rather than
        drawing levels that would never execute.

        Each delegate is access-checked against the *caller*, not the publisher:
        a pin to an agent this caller may not see comes back `restricted`, with
        no name and no children, indistinguishable from a pin to an agent that
        does not exist - the same no-probing rule `_resolve_pins` applies at
        publish. A delegate somebody has since archived comes back `archived`
        and unexpanded, because a run that reaches that hop is refused.
        """
        agent = await self.get(ctx, agent_id)
        spec = AgentSpec.model_validate(agent.draft_spec)
        config = _subagents_config(spec)
        walk = _TreeWalk()
        nodes = await self._tree_level(
            ctx,
            spec,
            budget=config.max_depth if config else 0,
            ancestors=frozenset({agent.id}),
            walk=walk,
        )
        return DelegationTree(truncated=walk.capped, nodes=nodes)

    async def _tree_level(
        self,
        ctx: AuthContext,
        spec: AgentSpec,
        *,
        budget: int,
        ancestors: frozenset[UUID],
        walk: _TreeWalk,
    ) -> list[DelegationTreeNode]:
        """One spec's roster as tree nodes: its pins, then its inline specialists."""
        nodes: list[DelegationTreeNode] = []
        for index, ref in enumerate(spec.subagents):
            if walk.count >= _MAX_DELEGATION_NODES:
                walk.capped = True
                break
            nodes.append(
                await self._tree_delegate(
                    ctx, ref, index=index, budget=budget, ancestors=ancestors, walk=walk
                )
            )
        config = _subagents_config(spec)
        for index, specialist in enumerate(config.inline if config else []):
            nodes.append(
                DelegationTreeNode(
                    key=f"specialist:{index}",
                    kind="specialist",
                    status="ok",
                    name=specialist.name,
                    mode=specialist.preferred_mode,
                )
            )
        return nodes

    async def _tree_delegate(
        self,
        ctx: AuthContext,
        ref: SubagentRef,
        *,
        index: int,
        budget: int,
        ancestors: frozenset[UUID],
        walk: _TreeWalk,
    ) -> DelegationTreeNode:
        """One pin as a tree node, expanded only as far as a run could follow it."""
        walk.count += 1
        key = f"delegate:{ref.agent_id}:{index}"
        row = await self._tree_row(ctx, ref.agent_id, walk)
        if row is None:
            return DelegationTreeNode(
                key=key,
                kind="delegate",
                status="restricted",
                agent_id=ref.agent_id,
                mode=ref.preferred_mode,
            )
        if ref.agent_id in ancestors:
            return DelegationTreeNode(
                key=key,
                kind="delegate",
                status="cycle",
                agent_id=ref.agent_id,
                name=row.name,
                mode=ref.preferred_mode,
            )
        # Ordered as `_resolve_delegate` orders its refusals: a run refuses the
        # loop before it has looked at the delegate at all, so a pin that is both
        # a cycle and archived reads as the cycle here too.
        if row.status == AgentStatus.ARCHIVED.value:
            return DelegationTreeNode(
                key=key,
                kind="delegate",
                status="archived",
                agent_id=ref.agent_id,
                name=row.name,
                mode=ref.preferred_mode,
            )
        pinned = await self._tree_pin(ctx, ref, walk)
        if pinned is None:
            return DelegationTreeNode(
                key=key,
                kind="delegate",
                status="unpinned",
                agent_id=ref.agent_id,
                name=row.name,
                mode=ref.preferred_mode,
            )
        config = _subagents_config(pinned.spec)
        roster = len(pinned.spec.subagents) + len(config.inline if config else [])
        remaining = min(budget - 1, config.max_depth) if config else 0
        children: list[DelegationTreeNode] = []
        truncated = False
        if roster:
            if remaining >= 1:
                children = await self._tree_level(
                    ctx,
                    pinned.spec,
                    budget=remaining,
                    ancestors=ancestors | {ref.agent_id},
                    walk=walk,
                )
            else:
                truncated = True
        return DelegationTreeNode(
            key=key,
            kind="delegate",
            status="ok",
            agent_id=ref.agent_id,
            name=row.name,
            mode=ref.preferred_mode,
            pinned_version=pinned.version,
            stale=row.current_version_id != pinned.version_id,
            truncated=truncated,
            children=children,
        )

    async def _tree_row(self, ctx: AuthContext, agent_id: UUID, walk: _TreeWalk) -> Agent | None:
        """The delegate's row, when this caller may see it - cached per walk.

        A row the caller may not view is answered as absent, so the two are
        indistinguishable downstream by construction, not by discipline.
        """
        if agent_id not in walk.rows:
            row = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
            if row is not None and not await self.may_view_configuration(ctx, row):
                row = None
            walk.rows[agent_id] = row
        return walk.rows[agent_id]

    async def _tree_pin(
        self, ctx: AuthContext, ref: SubagentRef, walk: _TreeWalk
    ) -> _PinnedDelegate | None:
        """`_resolve_pin`, cached per walk so a diamond costs one version read."""
        cache_key = (ref.agent_id, ref.agent_version_id)
        if cache_key not in walk.pins:
            walk.pins[cache_key] = await self._resolve_pin(ctx, ref)
        return walk.pins[cache_key]

    async def ceiling(self, ctx: AuthContext) -> AgentCeiling:
        """The organization's agent limit, and whether a create would be refused for it.

        Counted as `_refuse_past_the_ceiling` counts, but without its lock - a
        forecast; the refusal stays the guarantee. The route gates this on
        `agents:edit`: a caller with no create has nothing to forecast.

        The count is of every agent in the organization, so `held` goes only to
        a caller whose `agents:view` already reaches all of them. Given to a
        Member, who sees their own and what was shared, it minus their listing's
        `total` would be how many agents are hidden from them, and polling it
        would show when somebody else creates one. They get `at_limit` alone,
        which a refused create would tell them anyway: at the limit the count is
        the limit.
        """
        limit = (await DeploymentSettingsService(self.db).limits()).agents_per_organization
        if limit is None:
            return AgentCeiling(limit=None, held=None, at_limit=False)
        held = await agent_repo.count_for_organization(self.db, organization_id=ctx.organization_id)
        sees_every_agent = PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW) is Scope.ALL
        return AgentCeiling(
            limit=limit, held=held if sees_every_agent else None, at_limit=held >= limit
        )

    async def _refuse_past_the_ceiling(self, ctx: AuthContext) -> None:
        """Refuse a transition that would put this organization over the limit.

        Archived agents are not counted: archiving is how an agent is retired,
        and a ceiling a retired agent went on occupying would make the only way
        back under it a delete - which takes the version history and the run
        attribution with it.

        Which is exactly why **`unarchive` calls this too**. Counting only the live
        rows means restoring one is a transition *into* the counted state, and a
        ceiling enforced on creates alone is one an organization walks past by
        archiving an agent, creating a replacement and restoring what it archived.

        The lock is what makes the count mean anything: read and acted on without
        one, two creates both pass it and both insert, so the ceiling is exceeded
        deterministically by clicking twice - and no constraint can say "at most
        five rows like this". Taken only where a limit exists, and released by the
        transaction whichever way it ends.
        """
        limit = (await DeploymentSettingsService(self.db).limits()).agents_per_organization
        if limit is None:
            return
        await hold_subject(self.db, LockScope.AGENTS_PER_ORGANIZATION, ctx.organization_id)
        held = await agent_repo.count_for_organization(self.db, organization_id=ctx.organization_id)
        if held >= limit:
            raise BadRequestError(
                message=(
                    f"This deployment allows {limit} agents per organization, and this one "
                    f"has {held}. Ask an administrator to raise the limit, or archive an "
                    "agent you no longer run."
                ),
                details={"limit": limit, "held": held},
            )

    async def get_pinned_spec(
        self, ctx: AuthContext, agent_id: UUID, version_id: UUID
    ) -> tuple[Agent, AgentSpec, UUID]:
        """The spec of one named published version, for a caller that pins it.

        A workflow's `agent.run` step names the version it was built against, and
        runs that version whatever is published since - which is why it cannot use
        `get_runnable_spec`, whose answer follows the default environment. Delegation
        pins a version the same way. The agent must still be one this caller may run
        and not archived, and the version must be this agent's.

        Raises:
            NotFoundError: The agent or the version is not reachable, or the version
                belongs to another agent.
            BadRequestError: The agent is archived.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message=f"Agent '{agent.name}' is archived", details={"agent_id": str(agent.id)}
            )
        version = await agent_repo.get_version(
            self.db, version_id, organization_id=ctx.organization_id
        )
        if version is None or version.agent_id != agent.id:
            raise NotFoundError(
                message="Agent version not found", details={"version_id": str(version_id)}
            )
        return agent, AgentSpec.model_validate(version.spec), version.id

    async def with_assistant_guidance(self, agent: Agent, spec: AgentSpec) -> AgentSpec:
        """Add the current guidance files only to the registered Architect's runtime copy.

        Existing installations keep their customized stored specs. Other agents
        and external MCP clients keep their own workflow, even with platform tools.
        """
        platform = next(
            (ref for ref in spec.mcp_servers if isinstance(ref, PlatformMcpServerRef)), None
        )
        if platform is None:
            return spec
        required = {"list_projects", "get_project", "create_project"}
        assistant = await organization_assistant_repo.for_agent(self.db, agent.id)
        if assistant is None or assistant.organization_id != agent.organization_id:
            return spec
        guidance = (
            (agent_templates.TEMPLATES_ROOT / "general/platform-assistant/PROJECTS.md")
            .read_text()
            .strip()
        )
        project_tools_available = platform.allowed_tools is None or required.issubset(
            platform.allowed_tools
        )
        additions = (
            [guidance] if project_tools_available and guidance not in spec.instructions else []
        )
        workflow_tools = {"list_workflow_nodes", "create_workflow_draft", "list_virtual_tables"}
        if platform.allowed_tools is None or workflow_tools.issubset(platform.allowed_tools):
            workflow_guidance = (
                (agent_templates.TEMPLATES_ROOT / "general/platform-assistant/WORKFLOWS.md")
                .read_text()
                .strip()
            )
            if workflow_guidance not in spec.instructions:
                additions.append(workflow_guidance)
        if (
            platform.allowed_tools is None
            or "list_housekeeping_suggestions" in platform.allowed_tools
        ):
            housekeeping_guidance = (
                (agent_templates.TEMPLATES_ROOT / "general/platform-assistant/HOUSEKEEPING.md")
                .read_text()
                .strip()
            )
            if housekeeping_guidance not in spec.instructions:
                additions.append(housekeeping_guidance)
        instructions = spec.instructions
        if platform.allowed_tools is None or workflow_tools.issubset(platform.allowed_tools):
            instructions = re.sub(
                r"- Workflows and tables are not something you can reach yet; say so rather than\s+guessing\.\n?",
                "",
                instructions,
            )
        if not additions and instructions == spec.instructions:
            return spec
        return spec.model_copy(update={"instructions": "\n\n".join([instructions, *additions])})

    async def refuse_a_switched_off_assistant(self, agent_id: UUID) -> None:
        """Refuse running - or continuing a run of - an assistant somebody switched off (#2063).

        The organization's AI Architect is otherwise an ordinary agent: who may
        run it is `agents:run`, as for any other.

        Raises:
            BadRequestError: The assistant has been switched off.
        """
        assistant = await organization_assistant_repo.for_agent(self.db, agent_id)
        if assistant is not None and not assistant.enabled:
            raise BadRequestError(
                message="The assistant is switched off in this organization",
                details={"agent_id": str(agent_id)},
            )

    async def get_draft_spec(self, ctx: AuthContext, agent_id: UUID) -> tuple[Agent, AgentSpec]:
        """The draft as it stands, for the Builder's test panel to run (#2074).

        Whoever may edit the agent may try what they are editing - nothing is
        published, and the run is recorded as a test. The draft is checked the
        way a publish checks it, so a test refuses what a publish would, with the
        same list of problems, rather than failing halfway through a turn.

        Raises:
            NotFoundError: If the caller may not edit this agent.
            BadRequestError: If it is archived, or the draft would not publish.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message=f"Agent '{agent.name}' is archived", details={"agent_id": str(agent.id)}
            )
        spec = AgentSpec.model_validate(agent.draft_spec)
        await self.validate_spec(ctx, spec, agent_id=agent.id)
        return agent, spec

    async def enable_capability(
        self, ctx: AuthContext, agent_id: UUID, capability_id: str
    ) -> CapabilityEnabled:
        """Switch a capability on from the card an agent showed for it (#2301).

        Bound as the starter agent binds it, where it does, so it arrives
        configured as the Toolbox would recommend. Checked the way a publish
        checks it before anything is written, so a capability that needs a key
        nobody stored is refused with the reason and the draft is left alone.
        Published only when the draft was exactly the published version and the
        caller may publish: a draft holding somebody's unfinished edits is not
        made live as a side effect of a click in a chat.

        Raises:
            NotFoundError: If the caller may not edit this agent.
            BadRequestError: If no agent may bind such a capability, or the
                agent would not publish with it.
        """
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        definition = get_capability(capability_id)
        if not definition.selectable:
            raise refused_field(
                "capability_id", f"{definition.name} is not something an agent can be given"
            )
        draft = AgentSpec.model_validate(agent.draft_spec)
        unchanged = await self._is_published_as_is(agent)
        recommended = agent_templates.starter_capabilities(
            container_workspace=await SandboxConnectionService(self.db).can_provide(
                ctx.organization_id
            )
        ).get(capability_id, {"id": capability_id})
        # A binding switched off keeps its place and its config; only a missing one is added.
        if any(binding.id == capability_id for binding in draft.capabilities):
            bindings = [
                binding.model_copy(update={"enabled": True})
                if binding.id == capability_id
                else binding
                for binding in draft.capabilities
            ]
        else:
            bindings = [*draft.capabilities, CapabilityBindingSpec.model_validate(recommended)]
        spec = draft.model_copy(update={"capabilities": bindings})
        await self.validate_spec(ctx, spec, agent_id=agent.id)
        await self.save_draft(ctx, agent.id, spec)
        may_publish = await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_PUBLISH, resource_type=AGENT
        )
        if not (unchanged and may_publish):
            return CapabilityEnabled(published=False)
        await self.publish(ctx, agent.id, note=f"Switched on {definition.name}")
        return CapabilityEnabled(published=True)

    async def _is_published_as_is(self, agent: Agent) -> bool:
        """Whether the draft is exactly the version that runs - nothing unpublished in it."""
        if agent.current_version_id is None:
            return False
        version = await agent_repo.get_version(
            self.db, agent.current_version_id, organization_id=agent.organization_id
        )
        return version is not None and version.spec == agent.draft_spec

    async def ask_for_capability(
        self, ctx: AuthContext, agent_id: UUID, capability_id: str, *, reason: str
    ) -> None:
        """Ask an agent's owner to switch a capability on, from its card (#2301).

        Anyone who may talk to the agent may ask; the owner decides. The ask is
        the person's own words beside the capability's name, and the owner is
        told once however often it is clicked.

        Raises:
            AuthorizationError: If no person is signed in to be named as asking.
            NotFoundError: If the caller may not run this agent.
            BadRequestError: If no agent may bind such a capability.
        """
        if ctx.user_id is None:
            raise AuthorizationError(
                message="Only a signed-in person can ask an agent's owner",
                details={"agent_id": agent_id},
            )
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        definition = get_capability(capability_id)
        if not definition.selectable:
            raise refused_field(
                "capability_id", f"{definition.name} is not something an agent can be given"
            )
        requester = await user_repo.get_by_id(self.db, ctx.user_id)
        name = (requester.full_name or requester.email) if requester is not None else "Somebody"
        await NotificationService(self.db).capability_requested(
            agent=agent,
            capability_name=definition.name,
            capability_id=definition.id,
            reason=reason,
            requester_id=ctx.user_id,
            requester_name=name,
        )

    async def get_runnable_spec(
        self, ctx: AuthContext, agent_id: UUID, *, environment_id: UUID | None = None
    ) -> tuple[Agent, AgentSpec, UUID]:
        """The published spec for a run, and the version id it was resolved to.

        Which version answers is the environment's decision: an explicit
        `environment_id` (a dev bot, an env-pinned surface) resolves to the
        version that environment pins; nothing named resolves to
        `current_version_id`, which publish keeps in sync with the default
        environment. The resolved id is returned so the run row records the
        version that actually answered, not the default of the moment.

        Raises:
            BadRequestError: If the agent has never been published or is
                archived - running a draft would mean running something nobody
                approved.
            NotFoundError: If the named environment is not this agent's.
        """
        agent = await self._runnable(ctx, agent_id)
        if agent.current_version_id is None:
            raise BadRequestError(
                message=f"Agent '{agent.name}' has not been published yet",
                details={"agent_id": str(agent.id)},
            )

        version_id = agent.current_version_id
        if environment_id is not None:
            version_id = (await self._environment_of(ctx, agent, environment_id)).version_id

        version = await agent_repo.get_version(
            self.db, version_id, organization_id=ctx.organization_id
        )
        if version is None:
            raise BadRequestError(
                message=f"Agent '{agent.name}' points at a missing version",
                details={"agent_id": str(agent.id)},
            )
        return agent, AgentSpec.model_validate(version.spec), version.id

    async def get_candidate_spec(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        candidate: Candidate,
        *,
        environment_id: UUID | None = None,
        decision_model: bool = False,
    ) -> tuple[Agent, AgentSpec, UUID | None]:
        """The spec an eval runs in place of the one an environment pins.

        A published candidate resolves to its frozen spec and keeps its version
        id, so the run is attributed to the version that answered. An unpublished
        one - a draft, or a draft with proposals applied - is checked against the
        caller's own access first: it skipped `validate_spec` when it was saved,
        and everything downstream of a run trusts that a binding it is handed was
        already authorized at publish. It is attributed to no version.

        `environment_id` only has to belong to the agent; it supplies the run's
        connections and tracing, never its spec.

        Raises:
            BadRequestError: If the agent is archived, the version is not this
                agent's, or the unpublished spec does not validate for the caller.
            NotFoundError: If the agent or the environment cannot be reached.
        """
        agent = await self._runnable(ctx, agent_id)
        if environment_id is not None:
            await self._environment_of(ctx, agent, environment_id)
        if isinstance(candidate, UnpublishedCandidate):
            virtual_contexts = {
                key: body
                for key, body in candidate.context_bodies.items()
                if body.name is not None and key in candidate.spec.context_ids
            }
            for body in virtual_contexts.values():
                ContextFileCreate.model_validate(
                    {
                        "name": body.name,
                        "description": body.description,
                        "content": body.content,
                    }
                )
            virtual = {
                key: body
                for key, body in candidate.skill_bodies.items()
                if body.name is not None and key in candidate.spec.skill_ids
            }
            for body in virtual.values():
                SkillCreate.model_validate(
                    {"name": body.name, "description": body.description, "content": body.content}
                )
            validation = candidate.spec.model_copy(
                update={
                    "skill_ids": [key for key in candidate.spec.skill_ids if key not in virtual],
                    "context_ids": [
                        key for key in candidate.spec.context_ids if key not in virtual_contexts
                    ],
                }
            )
            await self.validate_spec(
                ctx, validation, agent_id=agent.id, decision_model=decision_model
            )
            if virtual_contexts:
                stored_contexts = await context_repo.get_many(
                    self.db, validation.context_ids, organization_id=ctx.organization_id
                )
                context_names = [file.name for file in stored_contexts.values()] + [
                    body.name for body in virtual_contexts.values()
                ]
                if len(context_names) != len(set(context_names)):
                    raise BadRequestError(
                        message="Projected context files must have distinct names"
                    )
            if virtual:
                stored = await skill_repo.get_many(
                    self.db, validation.skill_ids, organization_id=ctx.organization_id
                )
                names = [skill.name for skill in stored.values()] + [
                    body.name for body in virtual.values()
                ]
                if len(names) != len(set(names)):
                    raise BadRequestError(message="Projected skills must have distinct names")
            return agent, candidate.spec, None
        version = await agent_repo.get_version(
            self.db, candidate.version_id, organization_id=ctx.organization_id
        )
        if version is None or version.agent_id != agent.id:
            raise BadRequestError(
                message=f"That version is not one of agent '{agent.name}'s",
                details={"agent_id": agent.id, "version_id": candidate.version_id},
            )
        spec = AgentSpec.model_validate(version.spec)
        if candidate.instructions is not None:
            spec = spec.model_copy(update={"instructions": candidate.instructions})
        return agent, spec, version.id

    async def _runnable(self, ctx: AuthContext, agent_id: UUID) -> Agent:
        agent = await self.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        await self.refuse_a_switched_off_assistant(agent.id)
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message=f"Agent '{agent.name}' is archived", details={"agent_id": str(agent.id)}
            )
        return agent

    async def _environment_of(
        self, ctx: AuthContext, agent: Agent, environment_id: UUID
    ) -> AgentEnvironment:
        environment = await agent_environment_repo.get(
            self.db, environment_id, organization_id=ctx.organization_id
        )
        if environment is None or environment.agent_id != agent.id:
            raise NotFoundError(
                message="Environment not found",
                details={"environment_id": str(environment_id)},
            )
        return environment
