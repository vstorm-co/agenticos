"""What a voice call's tools may still do, re-read for as long as the call lasts.

A realtime session is shown its tools once, when it connects, and no provider
can be told through Pydantic AI's public API that one was taken away. So the
narrowing is enforced where the tool runs: every call to a tool re-reads, in
its own transaction, what a call starting now would be allowed - the caller's
access to the agent, the version the call answers for, and each MCP server the
call reaches: an organization connection, the caller's own account on a personal
binding, and the platform's own server - and compares it with what the call
connected with. A change only ever narrows: a tool switched off since is refused,
a tool gated since asks a person, and nothing switched on since is offered before
the next call.
"""

import hashlib
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import get as get_capability
from app.agents.capabilities.approval import tool_needs_approval
from app.agents.mcp import (
    NEEDS_APPROVAL,
    PLATFORM_MCP_PREFIX,
    PLATFORM_TOOL,
    McpSourceIdentity,
    McpToolOrigin,
    fitted_tool_name,
    needs_approval,
    tool_origin,
)
from app.agents.mcp import tool_prefix as prefix_of
from app.agents.spec import (
    AgentSpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.agents.voice import ToolAuthority, ToolVerdict
from app.core.exceptions import AppException
from app.core.permissions import AuthContext
from app.core.platform_tool_policy import DEFAULT_APPROVAL_FREE, UNGATED
from app.repositories import mcp_connection_repo
from app.services import mcp_policy
from app.services.agent_registry import AgentRegistryService
from app.services.integrations import PRODUCTS, AccountSelection
from app.services.mcp_catalog import binding_name
from app.services.text_to_speech_settings import TextToSpeechSettingsService
from app.services.voice.transcript import SessionFactory

if TYPE_CHECKING:
    from app.db.models.mcp_connection import McpConnection
    from app.services.agent_runner import PreparedRun

logger = logging.getLogger(__name__)

Reauthorize = Callable[[AsyncSession], Awaitable[AuthContext | None]]

WITHDRAWN_NOTE = (
    "These tools were withdrawn during this call and can no longer be used: {names}. "
    "Do not offer them or try them again; if the person asks for what they did, say plainly "
    "that it cannot be done on this call."
)
"""What a call's model is told, unprompted, once a heartbeat finds tools withdrawn."""


@dataclass(frozen=True)
class _ConnectionState:
    """The parts of an MCP connection whose change ends what a call may reach through it."""

    url: str
    authorization_generation: UUID
    allowed_tools: frozenset[str] | None


@dataclass(frozen=True)
class _LiveAccount:
    catalog_key: str
    allowed_tools: frozenset[str] | None
    """The binding's allowlist and the account's own, intersected; `None` when neither narrows."""


@dataclass(frozen=True)
class _CapabilityAccess:
    secret_id: UUID | None
    native: AccountSelection | None

    def offers(self, tool_id: str) -> bool:
        return self.native is None or tool_id not in self.native.disabled_tools


@dataclass(frozen=True)
class _Standing:
    """What a call starting now would be allowed, as far as it narrows this call."""

    capabilities: Mapping[str, _CapabilityAccess]
    approval_required: frozenset[tuple[str, str]]
    bindings: Mapping[UUID, OrgMcpServerRef]
    connections: frozenset[UUID]
    """The connected organization connections still bound and unchanged."""
    personal: Mapping[str, PersonalMcpServerRef]
    """The personal bindings still published and allowed, by catalog key."""
    accounts: Mapping[UUID, _LiveAccount]
    """The caller's accounts the call has used and may still use."""
    platform: PlatformMcpServerRef | None


_Ref = OrgMcpServerRef | PersonalMcpServerRef | PlatformMcpServerRef


def _capability_access(spec: AgentSpec) -> dict[str, _CapabilityAccess]:
    access: dict[str, _CapabilityAccess] = {}
    for binding in spec.capabilities:
        if not binding.enabled:
            continue
        native = None
        if binding.id in PRODUCTS:
            native = get_capability(binding.id).validate_config(binding.config)
            assert isinstance(native, AccountSelection)
        access[binding.id] = _CapabilityAccess(binding.secret_id, native)
    return access


def _organization_accounts(selection: AccountSelection) -> frozenset[UUID]:
    ids = set(selection.connection_ids)
    if selection.connection_id is not None:
        ids.add(selection.connection_id)
    return frozenset(ids)


def _keeps_accounts(before: AccountSelection, now: AccountSelection) -> bool:
    """The live tool still holds the old selection, including every account it could name."""
    if before.account != now.account:
        return False
    if before.account == "personal":
        return not now.account_name or before.account_name == now.account_name
    return _organization_accounts(before) <= _organization_accounts(now)


def _org_bindings(spec: AgentSpec) -> dict[UUID, OrgMcpServerRef]:
    return {ref.connection_id: ref for ref in spec.mcp_servers if isinstance(ref, OrgMcpServerRef)}


def _personal_bindings(spec: AgentSpec) -> dict[str, PersonalMcpServerRef]:
    return {
        ref.catalog_key: ref for ref in spec.mcp_servers if isinstance(ref, PersonalMcpServerRef)
    }


def _platform_binding(spec: AgentSpec) -> PlatformMcpServerRef | None:
    return next((ref for ref in spec.mcp_servers if isinstance(ref, PlatformMcpServerRef)), None)


def _asks(
    tool_def: ToolDefinition, ref: _Ref, tool: str | None, *, default_allow: bool = False
) -> bool:
    """Whether `ref` makes a call to this one tool wait for a person."""
    policy = ref.approval
    if isinstance(ref, PlatformMcpServerRef):
        policy = "all" if ref.approval == "all" else "writes"
    own = "default" if tool is None else ref.tool_approval.get(tool, "default")
    return needs_approval(tool_def, policy, own, default_allow=default_allow)


def _gated(
    tool_def: ToolDefinition,
    before: _Ref,
    now: _Ref,
    tool: str | None,
    *,
    default_allow: bool = False,
) -> ToolVerdict:
    """`ask` where the binding now gates this tool and did not when the call connected."""
    if (tool_def.metadata or {}).get(NEEDS_APPROVAL) is True:
        return "allowed"
    tightened = _asks(tool_def, now, tool, default_allow=default_allow) and not _asks(
        tool_def, before, tool, default_allow=default_allow
    )
    return "ask" if tightened else "allowed"


def _allows(allowed: list[str] | frozenset[str] | None, tool: str) -> bool:
    return allowed is None or tool in allowed


def _platform_name(exposed: str, *named: Iterable[str]) -> str | None:
    """The platform tool among `named` that the model calls `exposed`, its name fitted."""
    return next(
        (
            tool
            for group in named
            for tool in group
            if fitted_tool_name(f"{PLATFORM_MCP_PREFIX}_{tool}") == exposed
        ),
        None,
    )


def _state(connection: McpConnection) -> _ConnectionState:
    return _ConnectionState(
        url=connection.url,
        authorization_generation=connection.authorization_generation,
        allowed_tools=(
            None if connection.allowed_tools is None else frozenset(connection.allowed_tools)
        ),
    )


def _narrowed(before: _ConnectionState, now: _ConnectionState) -> bool:
    """Whether a connection changed in a way a call that connected through it must not outlive."""
    if now.url != before.url or now.authorization_generation != before.authorization_generation:
        return True
    if now.allowed_tools is None:
        return False
    return before.allowed_tools is None or not before.allowed_tools <= now.allowed_tools


class CallToolAuthority:
    """One voice call's tool authority: what it connected with, re-checked on every tool call.

    Built before the call's agent, which holds it through `VoiceOptions`, then
    given the prepared run (`attach`) and the caller's re-authorization
    (`watch`). Until both arrive every tool is refused: nothing should call a
    tool before the call is live.

    Attributes:
        organization_id: The call's organization; a row from another one never counts.
    """

    def __init__(
        self,
        *,
        sessions: SessionFactory,
        organization_id: UUID,
        pinned_version_id: UUID | None = None,
    ) -> None:
        self.organization_id = organization_id
        self._sessions = sessions
        self._pinned_version_id = pinned_version_id
        self._prepared: PreparedRun | None = None
        self._reauthorize: Reauthorize | None = None
        self._capabilities: dict[str, _CapabilityAccess] = {}
        self._approval_required: frozenset[str] = frozenset()
        self._bindings: dict[UUID, OrgMcpServerRef] = {}
        self._connections: dict[UUID, _ConnectionState] = {}
        self._personal: dict[str, PersonalMcpServerRef] = {}
        self._accounts: dict[UUID, McpSourceIdentity] = {}
        self._platform: PlatformMcpServerRef | None = None
        self._capability_tools: dict[str, tuple[str, str]] = {}
        self._announced: set[str] = set()

    async def attach(self, db: AsyncSession, prepared: PreparedRun) -> None:
        """Record what the call connected with: the prepared run's spec and its connections as they are."""
        self._prepared = prepared
        spec = prepared.spec
        self._capabilities = _capability_access(spec)
        self._approval_required = prepared.built.approval_required_tools
        self._bindings = _org_bindings(spec)
        self._personal = _personal_bindings(spec)
        self._platform = _platform_binding(spec)
        self._capability_tools = {
            tool.name: (binding.id, tool.id)
            for binding in spec.capabilities
            if binding.enabled
            for tool in get_capability(binding.id).effective_tools(binding.tool_overrides)
            if self._capabilities[binding.id].offers(tool.id)
        }
        for connection_id in self._bindings:
            connection = await mcp_connection_repo.get_by_id(db, connection_id)
            if connection is not None and connection.organization_id == self.organization_id:
                self._connections[connection_id] = _state(connection)

    def watch(self, reauthorize: Reauthorize) -> None:
        """Re-authorize the caller with this on every check, as the call's heartbeat does."""
        self._reauthorize = reauthorize

    async def verdict(self, call: ToolCallPart, tool_def: ToolDefinition) -> ToolVerdict:
        """Whether this call to a tool may run, from rows read now.

        Never remembered between asks: a provider may reuse a call id, and each
        hook that asks does so as the tool is about to go further.
        """
        origin = tool_origin(tool_def)
        organization = {} if self._prepared is None else self._prepared.mcp_origins
        if origin is not None and tool_def.name not in organization:
            # A personal account is only known once its tools are listed, and the
            # identity stamped on them is the one the call connected with.
            self._accounts.setdefault(origin.connection_id, origin.identity)
        if self._reauthorize is None:
            decided: ToolVerdict = "withdrawn"
        else:
            async with self._sessions() as db:
                standing = await self._standing(db, await self._reauthorize(db))
            decided = self._judge(standing, tool_def)
        if decided != "allowed":
            logger.info(
                "voice_tool_narrowed",
                extra={"tool": tool_def.name, "verdict": decided, "call": call.tool_call_id},
            )
        return decided

    async def caller_verdict(self) -> ToolVerdict:
        """`withdrawn` once the caller may no longer use the call at all, else `allowed`."""
        if self._reauthorize is None:
            return "withdrawn"
        async with self._sessions() as db:
            return "allowed" if await self._reauthorize(db) is not None else "withdrawn"

    def for_delegate(self) -> ToolAuthority:
        """The authority for another agent the call delegates to: the caller's access alone.

        A delegate runs its own spec, so this call's capabilities and bindings say
        nothing about which of its tools may run.
        """
        return _CallerAccess(self)

    async def newly_withdrawn(self, db: AsyncSession, ctx: AuthContext) -> list[str]:
        """The call's tools withdrawn since the last time this was asked, for a note to the model.

        Named by what was switched off: a capability, a connection, a server. A tool a
        republished binding's allow-list dropped is not named here, because the note is
        built from tool names and the allow-list holds the server's own; calling it is
        refused all the same.
        """
        standing = await self._standing(db, ctx)
        origins = {} if self._prepared is None else self._prepared.mcp_origins
        if standing is None:
            found = {*origins, *self._capability_tools}
        else:
            found = {
                name
                for name, (capability_id, _) in self._capability_tools.items()
                if self._withdrawn(standing, capability_id, name)
            }
            found.update(
                name
                for name, origin in origins.items()
                if origin in self._bindings and origin not in standing.connections
            )
        found.update(self._withdrawn_servers(standing))
        withdrawn = sorted(found - self._announced)
        self._announced.update(withdrawn)
        return withdrawn

    def _withdrawn_servers(self, standing: _Standing | None) -> set[str]:
        """Personal and platform servers withdrawn whole, named by their tools' prefix."""
        personal = {} if standing is None else standing.personal
        accounts = {} if standing is None else standing.accounts
        found = {
            f"{prefix_of(binding_name(key))}_*" for key in self._personal if key not in personal
        }
        found.update(
            f"{identity.tool_prefix}_*"
            for account, identity in self._accounts.items()
            if account not in accounts and identity.tool_prefix is not None
        )
        if self._platform is not None and (standing is None or standing.platform is None):
            found.add(f"{PLATFORM_MCP_PREFIX}_*")
        return found

    async def _standing(self, db: AsyncSession, ctx: AuthContext | None) -> _Standing | None:
        """What a call starting now would be allowed, or `None` when it would not start at all."""
        if ctx is None or self._prepared is None:
            return None
        registry = AgentRegistryService(db)
        agent_id = self._prepared.agent.id
        try:
            if self._pinned_version_id is not None:
                _, spec, _ = await registry.get_pinned_spec(ctx, agent_id, self._pinned_version_id)
            else:
                _, spec, _ = await registry.get_runnable_spec(
                    ctx, agent_id, environment_id=self._prepared.run.environment_id
                )
            # PreparedRun has already resolved inherited speech credentials.
            spec, _ = await TextToSpeechSettingsService(db).resolve_spec(self.organization_id, spec)
            capabilities = _capability_access(spec)
            required = frozenset(
                (binding.id, tool.id)
                for binding in spec.capabilities
                if binding.enabled
                for tool in get_capability(binding.id).effective_tools(binding.tool_overrides)
                if tool_needs_approval(tool=tool, binding=binding)
            )
        except AppException:
            return None
        bindings = _org_bindings(spec)
        connections: set[UUID] = set()
        for connection_id, before in self._connections.items():
            if connection_id not in bindings:
                continue
            connection = await mcp_connection_repo.get_by_id(db, connection_id, fresh=True)
            if (
                connection is not None
                and connection.organization_id == self.organization_id
                and connection.purpose == "mcp"
                and connection.is_enabled
                and not _narrowed(before, _state(connection))
                and await mcp_policy.connection_allowed(db, connection, self.organization_id)
            ):
                connections.add(connection_id)
        personal = {
            key: ref
            for key, ref in _personal_bindings(spec).items()
            if await mcp_policy.allowed(db, self.organization_id, key=key)
        }
        return _Standing(
            capabilities=capabilities,
            approval_required=required,
            bindings=bindings,
            connections=frozenset(connections),
            personal=personal,
            accounts=await self._live_accounts(db, ctx, personal),
            platform=_platform_binding(spec),
        )

    async def _live_accounts(
        self, db: AsyncSession, ctx: AuthContext, personal: Mapping[str, PersonalMcpServerRef]
    ) -> dict[UUID, _LiveAccount]:
        """The caller's accounts still theirs, unchanged and bound, with what each still allows."""
        live: dict[UUID, _LiveAccount] = {}
        for account_id, identity in self._accounts.items():
            account = await mcp_connection_repo.get_by_id(db, account_id, fresh=True)
            if (
                account is None
                or account.purpose != "mcp"
                or account.scope != "user"
                or not account.is_enabled
                or account.user_id != ctx.user_id
                or account.catalog_key is None
                or account.catalog_key not in personal
                or hashlib.sha256(account.url.encode()).hexdigest() != identity.endpoint_hash
                or account.authorization_generation != identity.authorization_generation
                or not await mcp_policy.connection_allowed(db, account, self.organization_id)
            ):
                continue
            key = account.catalog_key
            allowed = [
                frozenset(tools)
                for tools in (personal[key].allowed_tools, account.allowed_tools)
                if tools is not None
            ]
            live[account_id] = _LiveAccount(
                catalog_key=key,
                allowed_tools=frozenset.intersection(*allowed) if allowed else None,
            )
        return live

    def _withdrawn(self, standing: _Standing, capability_id: str, name: str) -> bool:
        before = self._capabilities.get(capability_id)
        if before is None:
            # Framework tools can have no binding. Native integrations require one.
            return capability_id in PRODUCTS
        now = standing.capabilities.get(capability_id)
        if now is None or now.secret_id != before.secret_id:
            return True
        if before.native is None:
            return False
        identity = self._capability_tools.get(name)
        return (
            identity is None
            or identity[0] != capability_id
            or not now.offers(identity[1])
            or now.native is None
            or not _keeps_accounts(before.native, now.native)
        )

    def _judge(self, standing: _Standing | None, tool_def: ToolDefinition) -> ToolVerdict:
        if standing is None:
            return "withdrawn"
        name, capability_id = tool_def.name, tool_def.capability_id
        if capability_id is not None:
            if self._withdrawn(standing, capability_id, name):
                return "withdrawn"
            # The live call and its approval gate still use the name at connect.
            # A republished spec can give the same tool a different name.
            identity = self._capability_tools.get(name)
            if identity in standing.approval_required and name not in self._approval_required:
                return "ask"
            return "allowed"
        source = tool_origin(tool_def)
        origin = None if self._prepared is None else self._prepared.mcp_origins.get(name)
        if origin is not None and origin in self._bindings:
            tool = None if source is None else source.tool_id
            if origin not in standing.connections:
                return "withdrawn"
            now = standing.bindings[origin]
            if now.allowed_tools is not None and tool not in now.allowed_tools:
                return "withdrawn"
            return _gated(tool_def, self._bindings[origin], now, tool)
        if source is not None and source.connection_id in self._accounts:
            return self._judge_personal(standing, tool_def, source)
        if (tool_def.metadata or {}).get(PLATFORM_TOOL) is True and self._platform is not None:
            return self._judge_platform(standing, tool_def, self._platform)
        return "allowed"

    def _judge_personal(
        self, standing: _Standing, tool_def: ToolDefinition, source: McpToolOrigin
    ) -> ToolVerdict:
        account = standing.accounts.get(source.connection_id)
        if account is None or not _allows(account.allowed_tools, source.tool_id):
            return "withdrawn"
        before = self._personal.get(account.catalog_key)
        if before is None:
            return "withdrawn"
        return _gated(tool_def, before, standing.personal[account.catalog_key], source.tool_id)

    @staticmethod
    def _judge_platform(
        standing: _Standing, tool_def: ToolDefinition, before: PlatformMcpServerRef
    ) -> ToolVerdict:
        now = standing.platform
        if now is None:
            return "withdrawn"
        if (
            now.allowed_tools is not None
            and _platform_name(tool_def.name, now.allowed_tools) is None
        ):
            return "withdrawn"
        tool = _platform_name(
            tool_def.name, before.tool_approval, now.tool_approval, DEFAULT_APPROVAL_FREE, UNGATED
        )
        if tool in UNGATED:
            return "allowed"
        return _gated(tool_def, before, now, tool, default_allow=tool in DEFAULT_APPROVAL_FREE)


class _CallerAccess:
    """A call's authority as a delegate's tools see it: whether the caller may go on at all."""

    def __init__(self, call: CallToolAuthority) -> None:
        self._call = call

    async def verdict(self, call: ToolCallPart, tool_def: ToolDefinition) -> ToolVerdict:
        return await self._call.caller_verdict()

    def for_delegate(self) -> ToolAuthority:
        return self
