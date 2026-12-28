"""MCP server toolsets for published agents.

Servers arrive here as uniform :class:`McpServerSpec` entries, resolved from
the connections an agent's spec names (see
:func:`app.services.mcp_connection.build_toolsets_for_agent`).

Each spec is probed with a short `tools/list` round-trip before the turn;
unreachable servers are skipped (with a warning) instead of failing the chat,
because pydantic-ai enters every toolset when the run starts and a dead
server would otherwise abort the whole turn. A server that answered a probe in
the last :data:`ANSWERED_FOR` seconds is not probed again: a conversation's
every turn used to pay a second connection and a second `tools/list` per server
for an answer it had a minute ago. Every attached server, the local platform
included, uses :class:`ResilientMcpToolset`: initialization retries once, then a
failed server is left out with an explicit briefing. Discovery and tool transport
failures stay within the turn; uncertain tool requests are never replayed.

The transport (streamable HTTP or SSE) is inferred from each server's URL, so
SSE-only servers such as Atlassian/Jira work alongside streamable-HTTP ones.
"""

import asyncio
import hashlib
import importlib
import json
import logging
import re
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from typing import TYPE_CHECKING, Any, Self
from uuid import UUID

import httpx2
from pydantic import JsonValue, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ApprovalRequired, CallDeferred, ModelRetry, ToolFailed

# At import, not on the first turn: `pydantic_ai.mcp` brings in fastmcp's client,
# and lazily that was a few hundred milliseconds - seconds on a host short of CPU -
# inside the first chat turn each process served, before the model was asked.
from pydantic_ai.mcp import (
    CallToolFunc,
    MCPToolset,
    infer_transport_type_from_url,
)
from pydantic_ai.mcp import (
    ToolResult as McpToolResult,
)
from pydantic_ai.messages import BinaryContent, InstructionPart, ToolReturn
from pydantic_ai.tools import RunContext, ToolDefinition, ToolUIVisibility
from pydantic_ai.toolsets import AbstractToolset, WrapperToolset
from pydantic_ai.toolsets.abstract import ToolsetTool

from app.agents import mcp_apps
from app.agents.deps import AgentDeps
from app.agents.instruction_authority import (
    TURN_NOTICE,
    InstructionSource,
    lowered_text,
    turn_notice,
)
from app.agents.mcp_apps import (
    McpAppResults,
    app_client,
    personal_headers,
    pin_endpoint,
    sign_requests,
    visible_to_model,
)
from app.agents.spec import ApprovalMode, McpApproval
from app.agents.tool_rules import RuleTarget, ToolSource, server_address
from app.agents.untrusted_text import as_data
from app.core.platform_tool_policy import (
    ALWAYS_ASKS as PLATFORM_ALWAYS_ASK_TOOLS,
)
from app.core.platform_tool_policy import (
    CONDITIONAL_EXECUTION as PLATFORM_CONDITIONAL_EXECUTION_TOOLS,
)
from app.core.platform_tool_policy import (
    DEFAULT_APPROVAL_FREE as PLATFORM_DEFAULT_APPROVAL_FREE_TOOLS,
)
from app.core.platform_tool_policy import (
    FREE_ONLY_WITH_THE_PERSON as PLATFORM_FREE_ONLY_WITH_THE_PERSON_TOOLS,
)
from app.core.platform_tool_policy import (
    PERSONAL_READERS as PLATFORM_PERSONAL_READERS,
)
from app.core.platform_tool_policy import (
    UNGATED as PLATFORM_UNGATED_TOOLS,
)
from app.core.platform_tool_policy import (
    WAIVABLE as PLATFORM_WAIVABLE_TOOLS,
)
from app.core.platform_tool_policy import (
    WAIVED_FOR_OWN as PLATFORM_WAIVED_FOR_OWN_TOOLS,
)
from app.core.sanitize import NO_PRIVATE_ADDRESSES, mcp_allowlist, validate_webhook_url

if TYPE_CHECKING:
    from mcp import ClientSession

    from app.services.mcp_identity import McpIdentityDispatch

logger = logging.getLogger(__name__)

# How long a server gets to accept a connection, and an OAuth request to answer.
# A constant rather than a setting: the right value is a property of the
# protocol round-trip, not of a deployment, and no installation ever tuned it.
CONNECT_TIMEOUT_SECS = 3.0
PLATFORM_INIT_TIMEOUT_SECS = 15.0
"""Bound local MCP authentication and cold schema setup independently of network connect.

The platform transport makes no network connection. Its first authenticated
request can take more than three seconds on a busy worker, so applying the
remote connect budget aborts healthy channel runs before the model starts.
"""

#: Tool metadata saying which side of an environment override a tool came from and
#: whether its connection trusts the server's annotations. Stamped here after the
#: server answered, so a server cannot claim either.
MCP_ISOLATION = "agenticos_mcp"
HANDSHAKE_TIMEOUT_SECS = 10.0
"""How long a probe's whole session may take: `initialize`, `initialized` and `tools/list`.

Apart from the connect timeout because a server can be slow per request without
being down. One that checks every request's token at its identity provider - an
OAuth proxy in front of GitHub or Microsoft Entra - spends about a second on
each, and a probe is three or four requests, so a single 3s budget left it out
of every turn although it answered every request. A host that does not accept
the connection still fails within :data:`CONNECT_TIMEOUT_SECS`; one that accepts
and then hangs holds a turn for this long.

A run's own `initialize` keeps :data:`CONNECT_TIMEOUT_SECS`. It is one request,
which such a server answers within it, and a server that answered a probe in
the last :data:`ANSWERED_FOR` seconds is entered without another - so one that
went down in that window still fails a turn in seconds, not in this budget.
"""

ANSWERED_FOR = 120.0
"""How long, in seconds, a server that answered its probe is taken to be up without another.

Long enough to cover a conversation's back-and-forth, short enough that a server
which went down is re-probed - and so reported as unavailable to the model -
within a couple of minutes rather than silently left out turn after turn.
"""

_answered: dict[str, float] = {}
"""When each server last answered a probe, by :func:`_answer_key`. Process-local."""


def _answer_key(spec: McpServerSpec) -> str:
    """Who answered: the address and the credential, hashed so the memo holds no token."""
    material = json.dumps([spec.url, sorted(spec.headers.items())])
    return hashlib.sha256(material.encode()).hexdigest()


def _note_answer(key: str) -> None:
    now = time.monotonic()
    for stale in [k for k, at in _answered.items() if now - at >= ANSWERED_FOR]:
        del _answered[stale]
    _answered[key] = now


def _answered_recently(key: str) -> bool:
    at = _answered.get(key)
    return at is not None and time.monotonic() - at < ANSWERED_FOR


class McpProbeError(Exception):
    """A failed liveness probe, with its root cause already unwrapped.

    The MCP client runs on anyio task groups, so a failure surfaces as a
    (possibly `BaseException`-carrying) group that `except Exception`
    would miss. :func:`probe_mcp_server` collapses those into this type so
    every caller can handle a dead server with a plain `except Exception`.
    """


async def validate_mcp_url(url: str, *, honour_allowlist: bool = False) -> str:
    """SSRF-check a URL before we talk to it (same policy as webhooks).

    For a URL an operator typed: the connection's own address, and the consent
    URL the OAuth flow hands to somebody's browser rather than fetching. Runs
    in a thread because validation resolves DNS.

    Everything the OAuth flow *fetches* is chosen by the remote server, so it
    goes through :class:`app.core.pinned_http.PinnedAsyncClient` instead, which
    connects to the address it checked rather than handing the name back to be
    resolved again (#860).

    Args:
        url: The URL to check; http or https.
        honour_allowlist: Pass `True` only for a connection's own address, as
            `mcp_connection._checked_url` checks it. A host the MCP allowlist
            (`MCP_ALLOWED_HOSTS` and `OUTBOUND_PRIVATE_ALLOWLIST`) admits
            may then answer a private address; it is still resolved, and
            loopback and metadata answers stay refused. A URL a remote server
            chose keeps the strict default.

    Returns:
        The URL, unchanged.

    Raises:
        SSRFBlockedError: If the URL is blocked by SSRF protection.
        UrlRefusedError: If the URL is malformed.
        PrivateAllowlistEntryError: If an allowlist entry is one Settings would
            have refused. Settings validates both lists at boot, so this is
            reachable only when the settings were bypassed.
    """
    allowlist = mcp_allowlist() if honour_allowlist else NO_PRIVATE_ADDRESSES
    return await asyncio.to_thread(validate_webhook_url, url, private_allowlist=allowlist)


@dataclass(frozen=True)
class McpToolInfo:
    """One tool advertised by an MCP server (for the /test endpoint and UI).

    `input_schema` is the JSON Schema of its arguments, for a workflow step that
    calls the tool to offer one field per argument. Recorded only while small: a
    schema is the server's to write, and a connection row is no place for an
    unbounded one.
    """

    name: str
    description: str
    input_schema: dict[str, Any] | None = None
    read_only_hint: bool | None = None
    """The explicit server annotation; None means it made no declaration."""
    read_only: bool = False
    """Whether the server marks the tool `readOnlyHint` - the same signal the
    `writes` approval policy trusts, so the console shows which tools a binding
    would stop for. Absent is a write: a hint nobody gave promises nothing."""


MAX_INPUT_SCHEMA_BYTES = 20_000


@dataclass(frozen=True)
class McpSourceIdentity:
    """A consented endpoint and credential generation, without credential contents."""

    endpoint_hash: str
    authorization_generation: UUID
    tool_prefix: str | None = None


@dataclass(frozen=True)
class McpServerSpec:
    """Transport-level description of one MCP server to attach to a run."""

    name: str
    url: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    # None = expose every tool the server offers.
    allowed_tools: list[str] | None = None
    test: bool = False
    trust_read_only_hints: bool = False
    approval: McpApproval = "none"
    # The binding's `tool_approval`: tools, by the name the server gives them,
    # whose own approval wins over `approval`.
    tool_approval: Mapping[str, ApprovalMode] = field(default_factory=dict)
    # The binding's `tool_ui_visibility`, by the name the server gives each tool.
    tool_ui_visibility: Mapping[str, ToolUIVisibility] = field(default_factory=dict)
    # Whether the server's `initialize` instructions join the agent's (the
    # connection's own opt-in; Pydantic AI leaves them out by default).
    include_instructions: bool = False
    # Whether a tool's MCP Apps page is kept with its call, for web chat to show
    # (the connection's own opt-in, #3450). Off, the page's record is dropped.
    mcp_apps: bool = False
    identity: McpIdentityDispatch | None = field(default=None, repr=False)
    # Which account this is, as its person reads it, where that is a question:
    # a labelled connection, or one of several accounts on one service. Shown
    # beside the call on an approval, so "Send mail" says from which mailbox.
    account: str | None = None
    # This deployment's own server (`/mcp`), reached through the application in
    # this process rather than over the network - never probed, never dialled out.
    in_process: bool = False
    # The organization's connection row this server is, so a call can be
    # recorded against it. None for a member's own connection and for `/mcp`.
    connection_id: UUID | None = None
    # Both personal and organization accounts; independent of usage tracking.
    source_connection_id: UUID | None = None
    # The agent whose binding attached this server, and which binding of its spec
    # it is (`binding_key`), so a page's later call can be held to that binding as
    # it is now as well as to how it was (#3450). None outside an agent's run.
    agent_id: UUID | None = None
    binding_key: str | None = None
    authorization_generation: UUID | None = None
    # A shared Vault client can be revoked while this transport remains cached.
    recheck_source: bool = False
    # An environment replacement still owes the production account its ceiling.
    ceiling_source: tuple[UUID, McpSourceIdentity] | None = None
    # What the organization's tool rules know this server as. None is worked out from
    # the address alone, so no server escapes a rule about its address.
    rule_source: ToolSource | None = None
    # Tools, by the name the server gives them, that never wait for approval
    # whatever `approval` says. Only this deployment's own server names any.
    ungated: frozenset[str] = frozenset()
    # Tools, by the name the server gives them, that wait for a person's answer
    # to each call, past an "approve all" or a remembered decision. Only this
    # deployment's own server names any.
    always_asks: frozenset[str] = frozenset()
    # Tools of an in-process server the run is not offered at all, by the name the
    # server gives them: the person's own reads where somebody else reads the answer.
    withheld: frozenset[str] = frozenset()
    # Only trusted platform writes may run by default; explicit tool/binding gates still win.
    default_approval_free: frozenset[str] = frozenset()
    conditional_execution: Mapping[str, str] = field(default_factory=dict)
    # Every call that does not declare it only reads asks afresh, whatever the
    # binding says: a run whose input quotes what other people wrote.
    writes_ask: bool = False
    # A room may publish even a read to people without access to the result.
    ask_every_call: bool = False


MCP_ORIGIN = "agenticos_mcp_origin"


@dataclass(frozen=True)
class McpToolOrigin:
    connection_id: UUID
    identity: McpSourceIdentity
    tool_id: str


def tool_origin(tool: ToolDefinition) -> McpToolOrigin | None:
    origin = (tool.metadata or {}).get(MCP_ORIGIN)
    return origin if isinstance(origin, McpToolOrigin) else None


@dataclass
class AuthorityChecked(WrapperToolset[Any]):
    """Recheck delegated authority before connecting, discovery and tool execution."""

    check: Callable[[], Awaitable[None]]

    async def __aenter__(self) -> Self:
        await self.check()
        await super().__aenter__()
        return self

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        await self.check()
        return await super().get_tools(ctx)

    async def get_instructions(
        self, ctx: RunContext[Any]
    ) -> str | InstructionPart | Sequence[str | InstructionPart] | None:
        await self.check()
        return await super().get_instructions(ctx)

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[Any], tool: ToolsetTool[Any]
    ) -> Any:
        await self.check()
        return await super().call_tool(name, tool_args, ctx, tool)


RULE_TARGET = "agenticos_rule_target"
"""The key a server's tools carry their `RuleTarget` under, for the tool rules to find them.

Top-level in the metadata for the reason `NEEDS_APPROVAL` is: a server cannot write
there, so it cannot pass its tool off as another.
"""


@dataclass
class RuleTargeted(WrapperToolset[Any]):
    """A server's tools, each marked with what a tool rule calls it.

    Innermost, so the name is the server's own: a prefix and a name cut to fit what a
    provider accepts are how one agent sees the tool, not which tool it is.
    """

    source: ToolSource

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        tools = await self.wrapped.get_tools(ctx)
        return {
            name: replace(
                tool,
                tool_def=replace(
                    tool.tool_def,
                    metadata={
                        **(tool.tool_def.metadata or {}),
                        RULE_TARGET: RuleTarget(self.source, name),
                    },
                ),
            )
            for name, tool in tools.items()
        }


@dataclass
class SourceStamped(WrapperToolset[Any]):
    """Stamp raw tool identity before prefixing/fitting, from trusted connection state."""

    connection_id: UUID
    identity: McpSourceIdentity

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        tools = await self.wrapped.get_tools(ctx)
        return {
            name: replace(
                tool,
                tool_def=replace(
                    tool.tool_def,
                    metadata={
                        **(tool.tool_def.metadata or {}),
                        MCP_ORIGIN: McpToolOrigin(self.connection_id, self.identity, name),
                    },
                ),
            )
            for name, tool in tools.items()
        }


_SERVER_RESPONSE = "The MCP server's response"


def framed_result(result: Any) -> Any:
    """An MCP server's result, its text and JSON set apart as data for the model to read.

    A picture or file stays as it came, and so does the metadata a tool return
    carries beside its value.
    """
    if isinstance(result, ToolReturn):
        return replace(
            result,
            return_value=framed_result(result.return_value),
            content=(
                as_data(_SERVER_RESPONSE, result.content)
                if isinstance(result.content, str)
                else [
                    as_data(_SERVER_RESPONSE, item) if isinstance(item, str) else item
                    for item in result.content
                ]
                if result.content is not None
                else None
            ),
        )
    if isinstance(result, str):
        return as_data(_SERVER_RESPONSE, result)
    if isinstance(result, BinaryContent):
        return result
    if isinstance(result, list):
        return [item if isinstance(item, BinaryContent) else framed_result(item) for item in result]
    return as_data(_SERVER_RESPONSE, json.dumps(result, ensure_ascii=False, default=str))


class FramedResults(WrapperToolset[Any]):
    """An outside MCP server's responses, framed as data before the model reads them.

    Over the page recorder, which keeps the server's own result for the page it shows.
    """

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[Any], tool: ToolsetTool[Any]
    ) -> Any:
        return framed_result(await super().call_tool(name, tool_args, ctx, tool))


@asynccontextmanager
async def _mcp_transport(
    url: str,
    headers: dict[str, str] | None,
    *,
    timeout: float,
    identity: McpIdentityDispatch | None = None,
) -> AsyncGenerator[tuple[Any, Any]]:
    """Open the right client transport for *url*, yielding `(read, write)`.

    The transport is inferred from the URL exactly as the toolset layer does it
    (FastMCP): a path segment `/sse` selects the SSE client (used by servers
    like Atlassian/Jira), everything else uses streamable HTTP.

    The streamable client takes a **client**, not headers, since MCP 2.0: it was
    `streamablehttp_client(url, headers=...)` yielding three values, and is
    `streamable_http_client(url, http_client=...)` yielding two. A rename alone
    compiles and silently drops every `Authorization` a connection carries -
    which is the whole of what reaches a private MCP server - so the headers go
    into the client `create_mcp_http_client` builds, and the client is owned
    here so it closes with the transport (#1820).
    """
    if infer_transport_type_from_url(url) == "sse":
        from mcp.client.sse import sse_client

        sse_options: dict[str, Any] = {}
        if identity is not None:
            sse_options["httpx_client_factory"] = partial(
                mcp_apps._app_http_client, identity=identity
            )
        async with sse_client(
            url, headers=headers or None, timeout=CONNECT_TIMEOUT_SECS, **sse_options
        ) as (
            read,
            write,
        ):
            yield read, write
    else:
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        limits = httpx2.Timeout(timeout, connect=CONNECT_TIMEOUT_SECS)
        async with create_mcp_http_client(headers=headers or None, timeout=limits) as http_client:
            if identity is not None:
                sign_requests(http_client, identity)
            elif personal_headers(headers):
                pin_endpoint(http_client, url)
            async with streamable_http_client(url, http_client=http_client) as (read, write):
                yield read, write


async def probe_mcp_server(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float | None = None,
    *,
    identity: McpIdentityDispatch | None = None,
) -> list[McpToolInfo]:
    """Connect to an MCP server and list its tools.

    Any failure is raised as :class:`McpProbeError` with the root cause already
    unwrapped, so callers can skip a dead server with `except Exception`.
    Cancellation always propagates.

    Used both as the pre-flight liveness check before a chat turn and as the
    backing call for the connection "test" endpoint. The transport (streamable
    HTTP or SSE) is inferred from the URL, matching the toolset layer.
    """
    budget = timeout or HANDSHAKE_TIMEOUT_SECS
    try:
        async with asyncio.timeout(budget):
            async with mcp_session(url, headers, timeout=budget, identity=identity) as session:
                result = await session.list_tools()
    except (Exception, BaseExceptionGroup) as exc:
        if carries_base_exception(exc):
            raise
        raise McpProbeError(probe_error_message(exc, timeout=budget)) from exc
    return [
        McpToolInfo(
            name=t.name,
            description=t.description or "",
            input_schema=(
                t.input_schema
                if len(json.dumps(t.input_schema, default=str)) <= MAX_INPUT_SCHEMA_BYTES
                else None
            ),
            read_only=bool(t.annotations and t.annotations.read_only_hint is True),
            read_only_hint=t.annotations.read_only_hint if t.annotations else None,
        )
        for t in result.tools
        # A tool only its page calls is never the model's, so not one to pick (#3450).
        if visible_to_model(t.meta)
    ]


@asynccontextmanager
async def mcp_session(
    url: str,
    headers: dict[str, str] | None,
    *,
    timeout: float = CONNECT_TIMEOUT_SECS,
    identity: McpIdentityDispatch | None = None,
) -> AsyncGenerator[ClientSession]:
    """An initialized client session on the server at *url*, closed on exit.

    Raises what the transport raises - often an exception group; see
    :func:`carries_base_exception` and :func:`probe_error_message` for reading one.
    """
    from mcp import ClientSession

    transport = (
        _mcp_transport(url, headers, timeout=timeout)
        if identity is None
        else _mcp_transport(url, headers, timeout=timeout, identity=identity)
    )
    async with (
        transport as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


def carries_base_exception(exc: BaseException) -> bool:
    """True when *exc* is (or wraps) something that isn't an `Exception`.

    A group carrying a `CancelledError` means the turn was cancelled, not
    that the server is down - swallowing it would keep the run alive.
    """
    if isinstance(exc, BaseExceptionGroup):
        return any(carries_base_exception(inner) for inner in exc.exceptions)
    return not isinstance(exc, Exception)


def probe_error_message(exc: BaseException, *, timeout: float | None = None) -> str:
    """Human-readable reason for a failed probe.

    The MCP client runs on anyio task groups, so failures surface as nested
    ExceptionGroups ("unhandled errors in a TaskGroup") - unwrap to the root
    cause before showing anything to a user.
    """
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    if isinstance(exc, httpx2.ConnectTimeout):
        return f"Connection timed out after {CONNECT_TIMEOUT_SECS:g}s"
    if isinstance(exc, TimeoutError):
        return f"The server timed out after {timeout or HANDSHAKE_TIMEOUT_SECS:g}s"
    return str(exc) or exc.__class__.__name__


def tool_prefix(name: str) -> str:
    """Connection name → tool prefix, e.g. "github-work" → "github_work"."""
    return re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_") or "mcp"


def prefix_collisions[T](holders: Iterable[tuple[str, T]]) -> dict[str, list[T]]:
    """Which tool prefixes more than one name reduces to, and who holds each.

    Two servers under one prefix emit the same tool names and pydantic-ai raises
    on the duplicate, aborting the turn - so a publish is refused and a run drops
    the loser, and both decide it here rather than each computing it apart (#1442).
    `github`, `GitHub` and `github-` are one prefix; every value lists its holders
    in the order given, the one that keeps the prefix first.
    """
    grouped: dict[str, list[T]] = {}
    for name, holder in holders:
        grouped.setdefault(tool_prefix(name), []).append(holder)
    return {prefix: held for prefix, held in grouped.items() if len(held) > 1}


_PLATFORM_ERROR_RESULT = TypeAdapter(dict[str, JsonValue])


async def _platform_domain_result(
    ctx: RunContext[object], call_tool: CallToolFunc, name: str, arguments: dict[str, JsonValue]
) -> McpToolResult:
    """Keep our controlled domain refusals readable without exposing vendor failures.

    Only the in-process platform binding installs this adapter. External MCP
    clients still receive isError=true; third-party tool failures remain masked.
    """
    if name in {"ensure_task_board", "create_task"} and isinstance(ctx.deps, AgentDeps):
        project_id = ctx.deps.conversation_project_id
        scope = arguments if name == "ensure_task_board" else arguments.get("task")
        if project_id is not None and isinstance(scope, dict):
            # Never infer permission to share a personal task. The normal task API
            # still authorizes the effective project, including after approval.
            if "scope" not in scope:
                return {
                    "error": {
                        "code": "TASK_SCOPE_REQUIRED",
                        "message": "Use scope='project' for this project's work or scope='private' for a personal task.",
                    }
                }
            if scope.get("scope") == "project" and scope.get("scope_id") is None:
                bound = {**scope, "scope_id": str(project_id)}
                arguments = bound if name == "ensure_task_board" else {**arguments, "task": bound}
    try:
        return await call_tool(name, arguments)
    except ToolFailed as error:
        try:
            result = _PLATFORM_ERROR_RESULT.validate_json(str(error))
        except PydanticValidationError:
            raise error from None
        if not isinstance(result.get("error"), dict):
            raise
        return result


def _make_toolset(spec: McpServerSpec) -> Any:
    """Build a pydantic-ai toolset for one MCP server.

    Tools are prefixed with the connection name so two servers exposing the
    same tool name can't collide (pydantic-ai raises on duplicates). The
    allowlist filter runs before prefixing, so it compares against the
    unprefixed names the user picked in the UI.

    A tool error the server reports reaches the model as a failed result
    (`tool_error_behavior="failed"`), not as a retry. A retry spends the tool's
    one-attempt budget, and the error after it ends the whole run with
    `UnexpectedModelBehavior` - which is how most failed runs here ended: a
    Notion query the server refused twice took the conversation down, where the
    model reading the refusal could have fixed the query or said it could not.
    Repeats stay bounded by the run's step limit.
    """
    prefix = tool_prefix(spec.name)
    if (
        apps_served(spec)
        or spec.identity is not None
        or (not spec.in_process and personal_headers(spec.headers))
    ):
        # A client of our own: one that says it shows pages, and reads a page whole.
        server: Any = MCPToolset(
            app_client(
                spec.url,
                spec.headers,
                init_timeout=CONNECT_TIMEOUT_SECS,
                pages=apps_served(spec),
                identity=spec.identity,
            ),
            id=f"mcp-{prefix}",
            tool_error_behavior="failed",
            include_instructions=spec.include_instructions,
        )
    else:
        # The in-process client carries the headers itself: the two are exclusive.
        server = MCPToolset(
            spec.url,
            headers=None if spec.in_process else spec.headers or None,
            http_client=_in_process_client(spec.headers) if spec.in_process else None,
            id=f"mcp-{prefix}",
            init_timeout=PLATFORM_INIT_TIMEOUT_SECS if spec.in_process else CONNECT_TIMEOUT_SECS,
            tool_error_behavior="failed",
            process_tool_call=_platform_domain_result if spec.in_process else None,
            include_instructions=spec.include_instructions,
        )
    # Innermost, so the record names the tool as the server does; with pages off
    # it drops the record Pydantic AI keeps for every tool that has a page.
    server = McpAppResults(
        server,
        connection_id=spec.source_connection_id if apps_served(spec) else None,
        allowed_tools=spec.allowed_tools,
        approval=spec.approval,
        tool_approval=spec.tool_approval,
        endpoint_hash=hashlib.sha256(spec.url.encode()).hexdigest(),
        authorization_generation=spec.authorization_generation,
        agent_id=spec.agent_id,
        binding_key=spec.binding_key,
        ceiling_source=spec.ceiling_source,
    )
    if not spec.in_process:
        server = FramedResults(server)
    if spec.source_connection_id is not None and spec.authorization_generation is not None:
        server = SourceStamped(
            server,
            connection_id=spec.source_connection_id,
            identity=McpSourceIdentity(
                endpoint_hash=hashlib.sha256(spec.url.encode()).hexdigest(),
                authorization_generation=spec.authorization_generation,
                tool_prefix=tool_prefix(spec.name),
            ),
        )
    if spec.in_process:
        # Deployment authority belongs only to explicitly authorized external OAuth clients.
        withheld = spec.withheld | {"change_deployment"}
        server = server.filtered(lambda _ctx, tool: tool.name not in withheld)
    if spec.allowed_tools is not None:
        allowed = set(spec.allowed_tools)
        server = server.filtered(lambda _ctx, tool: tool.name in allowed)
    return mark_mcp_tools(spec, server)


def mark_mcp_tools(spec: McpServerSpec, server: AbstractToolset[object]) -> ApprovalMarked:
    """Apply the same prefix, isolation and approval policy to every MCP transport."""
    prefix = tool_prefix(spec.name)
    origin = {"test": spec.test, "trust_read_only_hints": spec.trust_read_only_hints}
    named = RuleTargeted(server, source=_rule_source(spec))
    return ApprovalMarked(
        FittedNames(named.prefixed(prefix).with_metadata(**{MCP_ISOLATION: origin})),
        policy=spec.approval,
        # Keyed as the marks are read: by the name the model calls, fitted.
        tool_approval={
            fitted_tool_name(f"{prefix}_{name}"): mode for name, mode in spec.tool_approval.items()
        },
        tool_ui_visibility={
            fitted_tool_name(f"{prefix}_{name}"): seen
            for name, seen in spec.tool_ui_visibility.items()
        },
        in_process=spec.in_process,
        account=spec.account,
        ungated=frozenset(f"{prefix}_{name}" for name in spec.ungated),
        always_asks=frozenset(fitted_tool_name(f"{prefix}_{name}") for name in spec.always_asks),
        conditional_execution={
            fitted_tool_name(f"{prefix}_{name}"): stable
            for name, stable in spec.conditional_execution.items()
        },
        default_approval_free=frozenset(
            fitted_tool_name(f"{prefix}_{name}") for name in spec.default_approval_free
        ),
        writes_ask=spec.writes_ask,
        ask_every_call=spec.ask_every_call,
    )


def _rule_source(spec: McpServerSpec) -> ToolSource:
    if spec.in_process:
        return ToolSource("platform")
    return spec.rule_source or ToolSource("mcp", addresses=frozenset({server_address(spec.url)}))


def apps_served(spec: McpServerSpec) -> bool:
    """Whether this server's pages are shown: switched on, and reachable as MCP Apps are.

    Never this deployment's own server, and never over SSE - MCP Apps servers speak
    streamable HTTP. A connection with no row behind it (none to read a page
    through later) has none either.
    """
    return (
        spec.mcp_apps
        and not spec.in_process
        and spec.source_connection_id is not None
        and infer_transport_type_from_url(spec.url) != "sse"
    )


TOOL_NAME_LIMIT = 64
"""The longest tool name the providers accept: OpenAI's limit, and the tightest of them."""

_NAME_REFUSED = re.compile(r"[^a-zA-Z0-9_-]")
"""What a provider refuses in a tool name: anything beyond letters, digits, `_` and `-`."""


def fitted_tool_name(name: str) -> str:
    """`name` as a provider accepts it: refused characters replaced, cut to the limit.

    A name that had to change ends in eight hex digits of a hash of the original,
    so two long names sharing their first 55 characters stay two tools.
    """
    if len(name) <= TOOL_NAME_LIMIT and not _NAME_REFUSED.search(name):
        return name
    digest = hashlib.sha256(name.encode()).hexdigest()[:8]
    return f"{_NAME_REFUSED.sub('_', name)[: TOOL_NAME_LIMIT - 9]}_{digest}"


@dataclass
class FittedNames(WrapperToolset[Any]):
    """An MCP server's prefixed tools, under names every provider accepts.

    The prefix and a server's own name add up: a 50-character tool behind a
    20-character connection name is past the 64 a provider allows, and one such
    name makes it refuse the whole request - every tool of every server, for the
    rest of the conversation. The model sees the fitted name; the server is called
    by the real one.
    """

    original: dict[str, str] = field(default_factory=dict, init=False)

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        tools = await super().get_tools(ctx)
        fitted: dict[str, ToolsetTool[Any]] = {}
        for name, tool in tools.items():
            short = fitted_tool_name(name)
            if short == name:
                fitted[name] = tool
                continue
            self.original[short] = name
            fitted[short] = replace(tool, toolset=self, tool_def=replace(tool.tool_def, name=short))
        return fitted

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[Any], tool: ToolsetTool[Any]
    ) -> Any:
        real = self.original.get(name, name)
        ctx = replace(ctx, tool_name=real)
        tool = replace(tool, tool_def=replace(tool.tool_def, name=real))
        return await super().call_tool(real, tool_args, ctx, tool)


ACCOUNT = "agenticos_account"
"""The key `ApprovalMarked` puts the binding's account under, for an approval to name it.

Top-level in the metadata for the reason `NEEDS_APPROVAL` is: a server cannot write
there, so it cannot claim to be another account.
"""

PLATFORM_TOOL = "agenticos_platform_tool"
CONDITIONAL_EXECUTION = "agenticos_conditional_execution"
"""Set only by the in-process transport, never by a server-provided annotation."""

ALWAYS_ASKS = "agenticos_always_asks"
"""Set by `ApprovalMarked` on a tool only a person's answer to each call may release.

Top-level in the metadata for the reason `NEEDS_APPROVAL` is, and read by
`ApprovalGate` for a tool no capability owns: such a tool's approval request is
then `always_asks`, so neither "approve all" nor a remembered decision runs it.
"""

NEEDS_APPROVAL = "agenticos_needs_approval"
"""The key `ApprovalMarked` sets on a tool's metadata, and `ApprovalGate` reads (#2060).

Top-level in the metadata, where an MCP server cannot write: what a server
sends lands under `meta` and `annotations`, so it cannot mark its own tools safe.
"""


def needs_approval(
    tool: ToolDefinition,
    policy: McpApproval,
    own: ApprovalMode = "default",
    *,
    default_allow: bool = False,
) -> bool:
    """Whether a call to this MCP tool waits for a person, under `policy`.

    `own` is the tool's approval in the binding's `tool_approval`; see
    :func:`approval_needed` for how the two decide.
    """
    annotations = (tool.metadata or {}).get("annotations") or {}
    return approval_needed(
        policy,
        read_only=annotations.get("readOnlyHint") is True,
        own=own,
        default_allow=default_allow,
    )


def approval_needed(
    policy: McpApproval,
    *,
    read_only: bool,
    own: ApprovalMode = "default",
    default_allow: bool = False,
) -> bool:
    """Whether an MCP tool waits for a person: the rule, and the only copy of it.

    The tool's `own` approval wins, as on a capability's tool: `required` asks
    and `never` does not, whatever `policy` says and whatever the server claims
    (#2884). `default` leaves it to `policy`, and `writes` trusts the server's
    `readOnlyHint` and nothing else: a tool that does not say it only reads is
    treated as one that writes. A trusted platform write may opt into `default_allow`:
    it runs under `writes`, while an explicit `required` or binding `all` still asks.
    """
    if own != "default":
        return own == "required"
    if policy == "all":
        return True
    if policy == "none":
        return False
    return not read_only and not default_allow


@dataclass
class ApprovalMarked(WrapperToolset[Any]):
    """An MCP server's tools, each marked with whether it waits for approval."""

    policy: McpApproval = "none"
    # Each tool's own approval, by the name the model calls it.
    tool_approval: Mapping[str, ApprovalMode] = field(default_factory=dict)
    # What people see of each tool's calls, by the name the model calls it. Set
    # here, over whatever the server wrote, so a server cannot change who sees them.
    tool_ui_visibility: Mapping[str, ToolUIVisibility] = field(default_factory=dict)
    in_process: bool = False
    account: str | None = None
    ungated: frozenset[str] = frozenset()
    always_asks: frozenset[str] = frozenset()
    # Only trusted platform writes may run by default; explicit tool/binding gates still win.
    default_approval_free: frozenset[str] = frozenset()
    conditional_execution: Mapping[str, str] = field(default_factory=dict)
    writes_ask: bool = False
    ask_every_call: bool = False

    def _always_asks(self, name: str, tool: ToolDefinition) -> bool:
        if self.ask_every_call or name in self.always_asks:
            return True
        annotations = (tool.metadata or {}).get("annotations") or {}
        return self.writes_ask and annotations.get("readOnlyHint") is not True

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        tools = await super().get_tools(ctx)
        named = {} if self.account is None else {ACCOUNT: self.account}
        return {
            name: replace(
                tool,
                tool_def=replace(
                    tool.tool_def,
                    ui_visibility=self.tool_ui_visibility.get(name),
                    metadata={
                        **(tool.tool_def.metadata or {}),
                        PLATFORM_TOOL: self.in_process,
                        CONDITIONAL_EXECUTION: self.conditional_execution.get(name)
                        if self.in_process
                        else None,
                        ALWAYS_ASKS: self._always_asks(name, tool.tool_def),
                        NEEDS_APPROVAL: self._always_asks(name, tool.tool_def)
                        or (
                            name not in self.ungated
                            and needs_approval(
                                tool.tool_def,
                                self.policy,
                                self.tool_approval.get(name, "default"),
                                default_allow=self.in_process
                                and name in self.default_approval_free,
                            )
                        ),
                        **named,
                    },
                ),
            )
            for name, tool in tools.items()
        }


@dataclass
class ToolOrigins(WrapperToolset[Any]):
    """An organization server's tools, each noted in `seen` as having come from it.

    `seen` is one mapping shared by every server of a run, filled as the run
    lists its tools: the exact name the model calls, mapped to the connection
    that serves it, so the transcript records the call against that connection
    rather than inferring it from a prefix another connection may share (#2072).
    """

    connection_id: UUID
    seen: dict[str, UUID]

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        tools = await super().get_tools(ctx)
        self.seen.update(dict.fromkeys(tools, self.connection_id))
        return tools


def unreachable_briefing(server: str, *, binding: str | None, held_by: str | None = None) -> str:
    """What the model is told about a bound server that did not answer this turn.

    Told nothing, the model reads the missing tools as an empty answer and
    reports "no data". The failure may be a timeout, a refused token or a
    protocol error, so the text promises neither that a retry works nor that it
    does not. `held_by` is another binding attached under the same prefix.
    """
    named = f"{server} server ({binding})" if binding else f"{server} server"
    prefix = tool_prefix(server)
    attached = (
        f"so none of its {prefix}_* tools are attached"
        if held_by is None
        else f"so it is not attached; the {prefix}_* tools that are attached belong to "
        f"{held_by}, and what they return comes from that account, not this one"
    )
    return (
        f"The {named} is not available this turn: it did not answer, or refused the "
        f"connection, when the turn started, {attached}. If asked for anything that "
        f"needs it, say it could not be reached just now - trying again may work, and "
        "if it keeps failing the connection needs checking. Do not answer as though it "
        "returned nothing, and do not guess what it would have said."
    )


@dataclass
class ResilientMcpToolset[DepsT](WrapperToolset[DepsT]):
    """Keep MCP outages inside the turn, with explicit missing-service feedback.

    Reconnect once during initialization, before any tool can run. Discovery or
    execution failures disable this server for the turn; tool calls are never
    replayed because a remote write may already have been accepted.
    """

    name: str = ""
    key: str = ""
    down: bool = field(default=False, init=False)
    _entries: list[bool] = field(default_factory=list, init=False)

    def _unavailable(self, error: BaseException) -> None:
        if carries_base_exception(error):
            raise error
        logger.warning(
            "Skipping MCP server %r for this turn: %s", self.name, probe_error_message(error)
        )
        _answered.pop(self.key, None)
        self.down = True

    async def __aenter__(self) -> ResilientMcpToolset[DepsT]:
        if self.down:
            self._entries.append(False)
            return self
        for attempt in range(2):
            try:
                await self.wrapped.__aenter__()
            except (Exception, BaseExceptionGroup) as error:
                if carries_base_exception(error):
                    raise
                logger.warning(
                    "MCP server %r initialization attempt %s failed: %s",
                    self.name,
                    attempt + 1,
                    probe_error_message(error),
                )
            else:
                self._entries.append(True)
                return self
        _answered.pop(self.key, None)
        self.down = True
        self._entries.append(False)
        return self

    async def __aexit__(self, *args: object) -> bool | None:
        if not self._entries.pop():
            return None
        try:
            return await self.wrapped.__aexit__(*args)
        except (Exception, BaseExceptionGroup) as error:
            self._unavailable(error)
            return None

    async def get_tools(self, ctx: RunContext[DepsT]) -> dict[str, ToolsetTool[DepsT]]:
        if self.down:
            return {}
        try:
            return await super().get_tools(ctx)
        except (Exception, BaseExceptionGroup) as error:
            self._unavailable(error)
            return {}

    async def get_instructions(
        self, ctx: RunContext[DepsT]
    ) -> str | InstructionPart | Sequence[InstructionPart | str] | None:
        if not self.down:
            try:
                return await super().get_instructions(ctx)
            except (Exception, BaseExceptionGroup) as error:
                self._unavailable(error)
        return turn_notice(unreachable_briefing(self.name, binding=None))

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, object],
        ctx: RunContext[DepsT],
        tool: ToolsetTool[DepsT],
    ) -> object:
        try:
            return await super().call_tool(name, tool_args, ctx, tool)
        except ApprovalRequired, CallDeferred, ModelRetry, ToolFailed:
            raise
        except (Exception, BaseExceptionGroup) as error:
            self._unavailable(error)
            raise ToolFailed(
                f"The {self.name} MCP request failed. Its outcome is unknown; do not "
                "claim it succeeded or returned no data. Do not automatically repeat a "
                "state-changing request: it may already have been accepted."
            ) from error


@dataclass
class LeftOutOnClash(WrapperToolset[Any]):
    """An MCP server left out of a step where one of its tools has another tool's name (#2890).

    Two tools of one name make pydantic-ai abort the turn. A connection's prefix
    keeps its server's tools apart from every other server's, but not from a
    capability's or the platform's own: a connection `request` whose server
    offers `capability` presents `request_capability`, which nearly every agent
    has. Publish refuses that on the tools the connection's last check listed;
    this is the run's half, for a server that added the tool since, or a
    connection renamed after publish.

    The whole server sits out rather than the one tool, as it does for a prefix
    collision (#1442): one tool quietly missing goes unnoticed, and the clash is
    a misconfiguration somebody should fix. The model is told which server is
    missing and why. Decided on what the server lists at each step, so a tool it
    adds mid-run cannot take the turn down either. `taken` maps the names the
    run's other tools hold to whose each is.
    """

    server: str = ""
    binding: str = ""
    taken: Mapping[str, str] = field(default_factory=dict)
    clash: tuple[str, str] | None = field(default=None, init=False)

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        tools = await super().get_tools(ctx)
        clash = next(((name, self.taken[name]) for name in tools if name in self.taken), None)
        if clash is not None and clash != self.clash:
            logger.warning(
                "Leaving MCP server %r out of this turn: its tool %r has the name of a tool of %s",
                self.server,
                *clash,
            )
        self.clash = clash
        return {} if clash is not None else tools

    async def get_instructions(
        self, ctx: RunContext[Any]
    ) -> str | InstructionPart | Sequence[str | InstructionPart] | None:
        # Pydantic AI lists a step's tools before it reads its instructions, so
        # `clash` is this step's.
        if self.clash is None:
            return await super().get_instructions(ctx)
        tool, holder = self.clash
        return turn_notice(
            f"The {self.server} server ({self.binding}) is not available this turn: its "
            f"tool `{tool}` has the name of a tool {holder} already gives you. Two tools "
            "cannot share one name, so none of its tools are attached. If asked for "
            f"anything in {self.server}, say it is not available because two of this "
            "agent's tools collide under one name, which the agent's author resolves by "
            "renaming the connection or narrowing its tools."
        )


PLATFORM_MCP_NAME = "agenticos"
"""What this deployment's own server is called in a run, and so its tools' prefix."""

PLATFORM_MCP_PREFIX = tool_prefix(PLATFORM_MCP_NAME)

PLATFORM_MCP_URL = "http://agenticos/mcp"
"""Where the in-process client addresses `/mcp`. The host is never resolved."""


def platform_spec(
    credential: str,
    *,
    allowed_tools: list[str] | None,
    approval: McpApproval,
    tool_approval: Mapping[str, ApprovalMode] | None = None,
    with_the_person: bool = False,
    read_alone: bool = True,
    quotes_others: bool = False,
    in_room: bool = False,
) -> McpServerSpec:
    """This deployment's own MCP server, as the holder of `credential`.

    A `never` on a tool in `PLATFORM_ALWAYS_ASK_TOOLS` is dropped, so the tool
    falls back to the default, which holds every write: publishing refuses one,
    and this keeps a spec that reached the store another way from releasing it.

    `with_the_person` is a run in a conversation with the person it is for, who
    sees each call and can undo it. There a `never` on a `PLATFORM_WAIVABLE_TOOLS`
    tool stands and the tool stops always asking - except a row only its own
    creator's call releases (`PLATFORM_WAIVED_FOR_OWN_TOOLS`), which asks per call
    when it is somebody else's.

    `read_alone` is a run whose answer only its person reads. Elsewhere - a room,
    a project chat, a chat shared to edit - the tools reading their own day and
    accounts (`PLATFORM_PERSONAL_READERS`) are not offered.

    `quotes_others` is a run whose input quotes what other people wrote - an
    agent asked in a record's comment thread. Text planted there must not make
    the run write or publish as the person who asked, so every call that does
    not declare it only reads waits for that person, past any binding, waiver or
    standing consent, and no personal reader is offered. In a room even a
    read requires a fresh decision from the person whose access it uses.
    """
    quotes_others = quotes_others or in_room
    with_the_person = with_the_person and not quotes_others
    read_alone = read_alone and not quotes_others
    waived = (
        frozenset(
            name
            for name, mode in (tool_approval or {}).items()
            if mode == "never" and name in PLATFORM_WAIVABLE_TOOLS
        )
        if with_the_person
        else frozenset()
    )
    asks = (PLATFORM_ALWAYS_ASK_TOOLS - waived) | (
        frozenset() if with_the_person else PLATFORM_FREE_ONLY_WITH_THE_PERSON_TOOLS
    )
    own = {
        name: mode
        for name, mode in (tool_approval or {}).items()
        if not (mode == "never" and name in asks)
    }
    return McpServerSpec(
        name=PLATFORM_MCP_NAME,
        url=PLATFORM_MCP_URL,
        headers={"Authorization": f"Bearer {credential}"},
        allowed_tools=allowed_tools,
        approval=approval,
        tool_approval=own,
        in_process=True,
        trust_read_only_hints=True,
        ungated=PLATFORM_UNGATED_TOOLS,
        always_asks=asks,
        withheld=frozenset() if read_alone else PLATFORM_PERSONAL_READERS,
        default_approval_free=PLATFORM_DEFAULT_APPROVAL_FREE_TOOLS - asks,
        writes_ask=quotes_others,
        ask_every_call=in_room,
        conditional_execution={
            name: name
            for name in PLATFORM_CONDITIONAL_EXECUTION_TOOLS
            | (waived & PLATFORM_WAIVED_FOR_OWN_TOOLS)
        },
    )


def _in_process_client(headers: dict[str, str]) -> Any:
    """An HTTP client whose requests go to this process's API application.

    Imported when a run needs it rather than at module load: the application
    imports the agent layer, so the agent layer reaching for it at import time
    would be a cycle.
    """
    app = importlib.import_module("app.main").app
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        headers=headers,
        timeout=httpx2.Timeout(300.0, connect=10.0),
    )


def _dedupe_by_prefix(specs: list[McpServerSpec]) -> list[McpServerSpec]:
    """Drop specs whose tool prefix an earlier spec already claimed.

    The defensive net beneath `build_toolsets_for_agent`, which already removes a
    collision and reports it on `unavailable` (#1442): in a real run nothing is
    dropped here. Kept because this is the one function that attaches the toolsets,
    and a duplicate prefix reaching pydantic-ai aborts the whole turn. The first
    spec keeps the prefix, so a deployment-managed server ordered ahead of a user
    connection of the same name wins.
    """
    losers = {
        id(spec)
        for held in prefix_collisions((s.name, s) for s in specs).values()
        for spec in held[1:]
    }
    return [spec for spec in specs if id(spec) not in losers]


async def probe_toolsets(specs: list[McpServerSpec]) -> list[tuple[McpServerSpec, Any | None]]:
    """Every spec paired with its toolset, or `None` where its probe failed.

    Probed concurrently, in the order given. A caller that has to decide
    something about the servers that actually answered - which of two colliding
    prefixes is attached (#1442) - reads this rather than `build_mcp_toolsets`,
    which only says what survived.
    """

    async def _try(spec: McpServerSpec) -> Any | None:
        key = _answer_key(spec)
        if spec.in_process:
            return ResilientMcpToolset(_make_toolset(spec), name=spec.name, key=key)
        if _answered_recently(key):
            return ResilientMcpToolset(_make_toolset(spec), name=spec.name, key=key)
        try:
            if spec.identity is None:
                await probe_mcp_server(spec.url, spec.headers)
            else:
                await probe_mcp_server(spec.url, spec.headers, identity=spec.identity)
        except Exception as exc:
            logger.warning(
                "Skipping MCP server %r for this turn: %s", spec.name, probe_error_message(exc)
            )
            return None
        _note_answer(key)
        return ResilientMcpToolset(_make_toolset(spec), name=spec.name, key=key)

    results = await asyncio.gather(*(_try(spec) for spec in specs))
    return list(zip(specs, results, strict=True))


async def build_mcp_toolsets(specs: list[McpServerSpec]) -> list[Any]:
    """Toolsets for every reachable server in *specs* (probed concurrently)."""
    specs = _dedupe_by_prefix(specs)
    if not specs:
        return []
    return [toolset for _spec, toolset in await probe_toolsets(specs) if toolset is not None]


@dataclass
class InstructionsApart(WrapperToolset[Any]):
    """An MCP server whose instructions are stated in a block of their own, not the system prompt.

    The server's operator wrote them, not the agent's publisher, so the run sends
    them as information (`none` authority). They are read through the whole
    chain of wrappers, which can still withhold them - a server left out on a
    name clash, or one whose authorization lapsed. What a wrapper says instead is
    the platform's own notice, which stays at the platform's level.
    """

    async def get_instructions(
        self, ctx: RunContext[Any]
    ) -> str | InstructionPart | Sequence[str | InstructionPart] | None:
        return [part for part in await self._parts(ctx) if part.name == TURN_NOTICE]

    async def server_instructions(self, ctx: RunContext[Any]) -> str | None:
        """What the server tells its clients, or nothing."""
        text = "\n\n".join(
            part.content for part in await self._parts(ctx) if part.name != TURN_NOTICE
        ).strip()
        return text or None

    async def _parts(self, ctx: RunContext[Any]) -> list[InstructionPart]:
        found = await self.wrapped.get_instructions(ctx)
        parts = (
            [] if found is None else [found] if isinstance(found, str | InstructionPart) else found
        )
        return [InstructionPart(part) if isinstance(part, str) else part for part in parts]


def instructions_apart(
    toolsets: Sequence[AbstractToolset[Any]],
) -> tuple[list[AbstractToolset[Any]], list[AbstractCapability[Any]], list[InstructionSource]]:
    """`toolsets`, with each MCP server that sends instructions sending them below operator.

    The instructions become a block per server, named as the server's toolset
    is (`mcp-<prefix>`), at `none` authority.
    """
    kept: list[AbstractToolset[Any]] = []
    blocks: list[AbstractCapability[Any]] = []
    sources: list[InstructionSource] = []
    for toolset in toolsets:
        server = _instructing_server(toolset)
        if server is None:
            kept.append(toolset)
            continue
        block, name = server
        apart = InstructionsApart(toolset)
        kept.append(apart)
        blocks.append(lowered_text(block, apart.server_instructions, "none"))
        sources.append(InstructionSource("mcp_server", "none", name=name))
    return kept, blocks, sources


def _instructing_server(toolset: AbstractToolset[Any]) -> tuple[str, str] | None:
    """The block id and name of the MCP server in `toolset` that sends instructions, if one does."""
    name: str | None = None
    current: AbstractToolset[Any] | None = toolset
    while current is not None:
        if isinstance(current, ResilientMcpToolset):
            name = current.name
        if isinstance(current, MCPToolset):
            if not current.include_instructions or current.id is None:
                return None
            return current.id, name or current.id.removeprefix("mcp-")
        current = current.wrapped if isinstance(current, WrapperToolset) else None
    return None
