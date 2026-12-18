"""What a voice call's tools may still do, re-read for as long as the call lasts.

A realtime session is shown its tools once, when it connects, and no provider
can be told through Pydantic AI's public API that one was taken away. So the
narrowing is enforced where the tool runs: every call to a tool re-reads, in
its own transaction, what a call starting now would be allowed - the caller's
access to the agent, the version the call answers for, and each organization
MCP connection the call reaches - and compares it with what the call connected
with. A change only ever narrows: a tool switched off since is refused, a tool
gated since asks a person, and nothing switched on since is offered before the
next call.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import get as get_capability
from app.agents.capabilities.approval import approval_required_tools
from app.agents.spec import AgentSpec, OrgMcpServerRef
from app.agents.voice import ToolVerdict
from app.core.exceptions import AppException
from app.core.permissions import AuthContext
from app.repositories import mcp_connection_repo
from app.services import mcp_policy
from app.services.agent_registry import AgentRegistryService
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
class _Standing:
    """What a call starting now would be allowed, as far as it narrows this call."""

    capabilities: frozenset[str]
    approval_required: frozenset[str]
    bindings: Mapping[UUID, OrgMcpServerRef]
    connections: frozenset[UUID]
    """The connected organization connections still bound and unchanged."""


def _enabled(spec: AgentSpec) -> frozenset[str]:
    return frozenset(binding.id for binding in spec.capabilities if binding.enabled)


def _org_bindings(spec: AgentSpec) -> dict[UUID, OrgMcpServerRef]:
    return {ref.connection_id: ref for ref in spec.mcp_servers if isinstance(ref, OrgMcpServerRef)}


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
        self._capabilities: frozenset[str] = frozenset()
        self._approval_required: frozenset[str] = frozenset()
        self._bindings: dict[UUID, OrgMcpServerRef] = {}
        self._connections: dict[UUID, _ConnectionState] = {}
        self._capability_tools: dict[str, str] = {}
        self._decided: dict[str, ToolVerdict] = {}
        self._announced: set[str] = set()

    async def attach(self, db: AsyncSession, prepared: PreparedRun) -> None:
        """Record what the call connected with: the prepared run's spec and its connections as they are."""
        self._prepared = prepared
        spec = prepared.spec
        self._capabilities = _enabled(spec)
        self._approval_required = prepared.built.approval_required_tools
        self._bindings = _org_bindings(spec)
        self._capability_tools = {
            tool.name: binding.id
            for binding in spec.capabilities
            if binding.enabled
            for tool in get_capability(binding.id).effective_tools(binding.tool_overrides)
        }
        for connection_id in self._bindings:
            connection = await mcp_connection_repo.get_by_id(db, connection_id)
            if connection is not None and connection.organization_id == self.organization_id:
                self._connections[connection_id] = _state(connection)

    def watch(self, reauthorize: Reauthorize) -> None:
        """Re-authorize the caller with this on every check, as the call's heartbeat does."""
        self._reauthorize = reauthorize

    async def verdict(self, call: ToolCallPart, tool_def: ToolDefinition) -> ToolVerdict:
        """Whether this call to a tool may run, decided once per call from fresh rows."""
        if (known := self._decided.get(call.tool_call_id)) is not None:
            return known
        if self._reauthorize is None:
            decided: ToolVerdict = "withdrawn"
        else:
            async with self._sessions() as db:
                standing = await self._standing(db, await self._reauthorize(db))
            decided = self._judge(standing, tool_def.name, tool_def.capability_id)
        if decided != "allowed":
            logger.info(
                "voice_tool_narrowed",
                extra={"tool": tool_def.name, "verdict": decided},
            )
        self._decided[call.tool_call_id] = decided
        return decided

    async def newly_withdrawn(self, db: AsyncSession, ctx: AuthContext) -> list[str]:
        """The call's tools withdrawn since the last time this was asked, for a note to the model."""
        standing = await self._standing(db, ctx)
        origins = {} if self._prepared is None else self._prepared.mcp_origins
        tools = {**dict.fromkeys(origins), **self._capability_tools}
        withdrawn = sorted(
            name
            for name, capability_id in tools.items()
            if name not in self._announced
            and self._judge(standing, name, capability_id) == "withdrawn"
        )
        self._announced.update(withdrawn)
        return withdrawn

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
            required = approval_required_tools(spec)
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
        return _Standing(
            capabilities=_enabled(spec),
            approval_required=required,
            bindings=bindings,
            connections=frozenset(connections),
        )

    def _judge(
        self, standing: _Standing | None, name: str, capability_id: str | None
    ) -> ToolVerdict:
        if standing is None:
            return "withdrawn"
        if capability_id is not None:
            if capability_id in self._capabilities and capability_id not in standing.capabilities:
                return "withdrawn"
            if name in standing.approval_required and name not in self._approval_required:
                return "ask"
            return "allowed"
        origin = None if self._prepared is None else self._prepared.mcp_origins.get(name)
        if origin is None or origin not in self._bindings:
            return "allowed"
        if origin not in standing.connections:
            return "withdrawn"
        before, now = self._bindings[origin], standing.bindings[origin]
        if (now.approval, now.tool_approval) != (before.approval, before.tool_approval):
            return "ask"
        return "allowed"
