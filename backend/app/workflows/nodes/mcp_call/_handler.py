"""`mcp.call`: call one tool on one of the organization's MCP servers.

The step names a connection and a tool, and its arguments are bound from earlier
steps. The connection must be the organization's own - never a member's, for the
reason a published agent may not bind one: a workflow's reach cannot depend on
whose account happens to start it - and enabled when the step runs. Its headers
come from the vault exactly as an agent's toolset gets them.

A tool that changes something can wait for a person first. `approval` decides
which: `writes` (the default) asks before every tool the server does not mark
read-only, `all` before any, `none` never. Asking writes a `workflow_approvals`
request keyed by the step's `NodeRun` - the one `human.approval` writes, so the
same inbox, decision and wake apply - and the step calls the tool once the
request is approved, or fails with `MCP_CALL_REJECTED`. A server's read-only mark
is its own claim; `all` is for a server that is not trusted to make it.

MCP has no idempotency key of its own, so a tool that takes one as an argument is
named by `idempotency_key_argument`: the step sends its stable operation key there
(over any bound value), and a retry the server recognises is safe. What a failure
means for a retry is decided by what could have reached the server. One before the
tool was called (connect, initialize, list) sent nothing and is a retryable failure.
One after it, for a keyed call or a tool the server marks read-only, is retryable
too. One after an unkeyed call to any other tool may have acted, so the step ends
`Uncertain` and waits for a person instead of repeating it.
"""

import asyncio
import base64
import binascii
import json
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote, quote_plus
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.mcp import carries_base_exception, mcp_session, probe_error_message
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, Perm, role_has
from app.db.models.mcp_connection import McpConnection
from app.db.models.workflow_approval import WorkflowApprovalStatus
from app.db.session import get_worker_db_context
from app.repositories import member as member_repo
from app.repositories import workflow_approval as approval_repo
from app.services.mcp_connection import McpConnectionService, resolve_auth_headers
from app.services.workflow_execution import context
from app.services.workflow_execution.approval_audience import check_groups
from app.workflows.contracts.definition import RetryGuarantee
from app.workflows.contracts.results import (
    Completed,
    Failed,
    NodeResult,
    Uncertain,
    Waiting,
    WorkflowError,
)
from app.workflows.nodes._approvals import notify_approvers

if TYPE_CHECKING:
    from mcp.types import CallToolResult

MAX_TEXT = 100_000
"""The most of a tool's text answer a step keeps - a page, not a dump."""

MAX_STRUCTURED_BYTES = 1_048_576
"""The most a tool's structured answer may take as JSON. The answer is stored with the
step's attempt, so a larger one fails the step instead of being kept."""


class McpCallConfig(BaseModel):
    """Which server, which tool, and when a person approves the call first."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    connection_id: UUID = Field(
        title="Server",
        json_schema_extra={"x-resource": "mcp_connection"},
        description="One of the organization's MCP servers.",
    )
    tool: str = Field(
        min_length=1,
        max_length=200,
        json_schema_extra={"x-mcp-tool": "connection_id"},
        description="The tool to call, as the server names it.",
    )
    idempotency_key_argument: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z_][A-Za-z0-9_.-]*$",
        title="Idempotency key argument",
        description="Send this step's stable operation key as this tool argument, when the "
        "tool declares it, so a retry the server recognises is safe.",
    )
    approval: Literal["writes", "all", "none"] = Field(
        default="writes",
        title="Ask for approval",
        description="Before a tool the server does not mark read-only, before every call, "
        "or never.",
        json_schema_extra={
            "x-enum-labels": {
                "writes": "Before a tool that can change something",
                "all": "Before every call",
                "none": "Never",
            }
        },
    )
    approvers: tuple[UUID, ...] = Field(
        default=(),
        max_length=50,
        json_schema_extra={"x-resource": "member"},
        title="Approvers",
        description="Who may approve the call. Anyone who decides approvals when empty.",
    )
    approver_groups: tuple[UUID, ...] = Field(
        default=(),
        max_length=100,
        json_schema_extra={"x-resource": "group"},
        title="Approver groups",
        description="Any current member with approval permission may decide. Empty or deleted groups do not grant access.",
    )

    timeout_seconds: int = Field(
        default=60, ge=1, le=300, description="How long the tool may take to answer."
    )
    on_tool_error: Literal["fail", "complete"] = Field(
        default="fail",
        title="When the tool answers with an error",
        description="Whether an error the tool answers with fails the step or is its output.",
        json_schema_extra={
            "x-enum-labels": {"fail": "Fail the step", "complete": "Hand the error on"}
        },
    )


class McpCallInput(BaseModel):
    """The tool's arguments, bound from an earlier step."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    arguments: dict[str, Any] | None = Field(
        default=None, description="An object matching the tool's own input schema."
    )


class McpCallOutput(BaseModel):
    """What the tool answered."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(description="The answer's text, every text part joined")
    structured: dict[str, Any] | None = Field(
        default=None, description="The answer as data, when the tool returns some"
    )
    is_error: bool = Field(description="Whether the tool answered with an error")


def retry_guarantee_for(config: BaseModel | None) -> RetryGuarantee:
    """`idempotent` for a step that sends its key to the tool."""
    if isinstance(config, McpCallConfig) and config.idempotency_key_argument is not None:
        return "idempotent"
    return "at_least_once"


def _takes_text(schema: dict[str, Any], argument: str) -> bool:
    """Whether a tool's input schema declares `argument` as a property that can be text."""
    properties = schema.get("properties")
    declared = properties.get(argument) if isinstance(properties, dict) else None
    if not isinstance(declared, dict):
        return False
    kind = declared.get("type")
    return kind is None or kind == "string" or (isinstance(kind, list) and "string" in kind)


def _recorded(connection: McpConnection, tool: str) -> dict[str, Any] | None:
    """The tool as the connection's last test recorded it, if it did."""
    return next((t for t in connection.last_tools or [] if t.get("name") == tool), None)


def _may_have_acted(*, called: bool, keyed: bool, read_only: bool) -> bool:
    """Whether a failure left it unknown if the tool acted: it was called, with no key
    for the server to recognise a repeat by, and it is not known to leave things alone."""
    return called and not keyed and not read_only


async def _connection(
    db: AsyncSession, ctx: AuthContext, connection_id: UUID
) -> McpConnection | None:
    try:
        return await McpConnectionService(db).get_org_connection(
            ctx, connection_id, for_binding=True
        )
    except NotFoundError:
        return None


async def check_resources(
    db: AsyncSession, ctx: AuthContext, config: BaseModel
) -> list[tuple[str, str]]:
    """Refuse a server that is not the organization's own, and a tool it did not offer."""
    if not isinstance(config, McpCallConfig):
        return []
    problems: list[tuple[str, str]] = []
    connection = await _connection(db, ctx, config.connection_id)
    if connection is None:
        problems.append(("connection_id", "This is not one of the organization's MCP servers"))
    elif connection.archived_at is not None:
        problems.append(("connection_id", "This MCP server is archived"))
    elif not connection.is_enabled:
        problems.append(("connection_id", "This MCP server is turned off"))
    elif connection.allowed_tools is not None and config.tool not in connection.allowed_tools:
        problems.append(("tool", "This tool is not allowed on this MCP connection"))
    elif connection.last_tools is not None and config.tool not in {
        tool.get("name") for tool in connection.last_tools
    }:
        problems.append(("tool", "The server did not offer this tool when it was last tested"))
    if connection is not None and config.idempotency_key_argument is not None:
        recorded = _recorded(connection, config.tool)
        schema = None if recorded is None else recorded.get("input_schema")
        if isinstance(schema, dict) and not _takes_text(schema, config.idempotency_key_argument):
            problems.append(
                ("idempotency_key_argument", "The tool does not take this argument as text")
            )
    problems.extend(await _approver_problems(db, ctx, config))
    return problems


async def _approver_problems(
    db: AsyncSession, ctx: AuthContext, config: McpCallConfig
) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    for index, user_id in enumerate(config.approvers):
        member = await member_repo.get_active(
            db, organization_id=ctx.organization_id, user_id=user_id
        )
        if member is None:
            problems.append(
                (f"approvers.{index}", "This person is not a member of the organization")
            )
        elif not role_has(member.role, Perm.APPROVALS_DECIDE, member.role_perms):
            problems.append(
                (f"approvers.{index}", "This person cannot decide approvals in the organization")
            )
    problems.extend(
        await check_groups(
            db, organization_id=ctx.organization_id, group_ids=config.approver_groups
        )
    )
    return problems


def _failed(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    effect_not_started: bool = False,
    **details: str,
) -> Failed:
    return Failed(
        error=WorkflowError(code=code, message=message, details=dict(details), retryable=retryable),
        effect_not_started=effect_not_started,
    )


def _credential_forms(headers: dict[str, str]) -> tuple[str, ...]:
    forms: set[str] = set()
    for value in headers.values():
        if not value:
            continue
        forms.add(value)
        scheme, _, credential = value.partition(" ")
        if scheme.lower() in {"bearer", "basic"} and credential:
            forms.add(credential)
            if scheme.lower() == "basic":
                try:
                    decoded = base64.b64decode(credential, validate=True).decode()
                except binascii.Error, UnicodeDecodeError:
                    continue
                forms.add(decoded)
                password = decoded.partition(":")[2]
                if password:
                    forms.add(password)
    forms |= {quote(value, safe="") for value in forms} | {
        quote_plus(value, safe="") for value in forms
    }
    return tuple(sorted(forms, key=len, reverse=True))


def _scrub_text(text: str, forms: tuple[str, ...]) -> str:
    for value in forms:
        text = text.replace(value, "[redacted]")
    return text


def _scrub_data(value: JsonValue, forms: tuple[str, ...]) -> JsonValue:
    if isinstance(value, str):
        return _scrub_text(value, forms)
    if isinstance(value, list):
        return [_scrub_data(item, forms) for item in value]
    if isinstance(value, dict):
        return {_scrub_text(key, forms): _scrub_data(item, forms) for key, item in value.items()}
    return value


def _answer(result: CallToolResult, forms: tuple[str, ...] = ()) -> McpCallOutput | Failed:
    """A `CallToolResult` as the step's output: its text parts, its data, its error flag.

    Text is joined only up to `MAX_TEXT`, so a server's gigabyte of parts costs no more
    than the page kept. Data past `MAX_STRUCTURED_BYTES` fails the step with
    `MCP_RESULT_TOO_LARGE`.
    """
    from mcp.types import TextContent

    pieces: list[str] = []
    size = 0
    for part in result.content:
        if size >= MAX_TEXT:
            break
        if isinstance(part, TextContent):
            # Look beyond the display boundary before truncating, so a token
            # crossing it cannot leave an almost-complete credential behind.
            lookahead = max((len(value) for value in forms), default=0)
            pieces.append(_scrub_text(part.text[: MAX_TEXT + lookahead], forms)[:MAX_TEXT])
            size += len(pieces[-1]) + 2
    structured = result.structured_content
    if isinstance(structured, dict) and (
        len(json.dumps(structured, default=str)) > MAX_STRUCTURED_BYTES
    ):
        return _failed(
            "MCP_RESULT_TOO_LARGE",
            f"The tool's structured answer is larger than {MAX_STRUCTURED_BYTES} bytes",
            limit_bytes=str(MAX_STRUCTURED_BYTES),
        )
    try:
        scrubbed = _scrub_data(TypeAdapter(JsonValue).validate_python(structured), forms)
    except ValidationError:
        return _failed("MCP_RESULT_INVALID", "The tool's structured answer is not JSON")
    return McpCallOutput(
        text=_scrub_text("\n\n".join(pieces)[:MAX_TEXT], forms),
        structured=scrubbed if isinstance(scrubbed, dict) else None,
        is_error=bool(result.is_error),
    )


async def _call(
    config: McpCallConfig,
    url: str,
    headers: dict[str, str],
    arguments: dict[str, Any] | None,
    *,
    ask_first: bool,
    recorded_read_only: bool,
) -> McpCallOutput | Literal["ask"] | Failed | Uncertain:
    """Call the tool - or, when `ask_first` and the server does not mark it
    read-only, report `"ask"` without calling it.

    A step with a key argument lists the tools first too, to check the tool declares it.
    The step's key goes in after any approval, so a request for one never shows it.
    """
    from mcp.types import CallToolResult

    key_argument = config.idempotency_key_argument
    read_only = recorded_read_only
    called = False
    try:
        async with (
            asyncio.timeout(config.timeout_seconds),
            mcp_session(url, headers, timeout=config.timeout_seconds) as session,
        ):
            if ask_first or key_argument is not None:
                listed = await session.list_tools()
                tool = next((tool for tool in listed.tools if tool.name == config.tool), None)
                if tool is None:
                    return _failed(
                        "MCP_TOOL_NOT_FOUND",
                        "The server does not offer this tool",
                        effect_not_started=True,
                        tool=config.tool,
                    )
                read_only = tool.annotations is not None and bool(tool.annotations.read_only_hint)
                if key_argument is not None and not _takes_text(tool.input_schema, key_argument):
                    return _failed(
                        "MCP_IDEMPOTENCY_ARGUMENT_UNDECLARED",
                        "The tool does not take the idempotency key argument as text",
                        effect_not_started=True,
                        tool=config.tool,
                        argument=key_argument,
                    )
                if ask_first and not read_only:
                    return "ask"
            sent = dict(arguments or {})
            if key_argument is not None:
                sent[key_argument] = context.current().idempotency_key
            called = True
            result = await session.call_tool(config.tool, sent)
    except (Exception, BaseExceptionGroup) as exc:
        if carries_base_exception(exc):
            raise
        if _may_have_acted(called=called, keyed=key_argument is not None, read_only=read_only):
            return Uncertain(
                detail="The tool was called and no answer came back; it may have acted"
            )
        return _failed(
            "MCP_CALL_FAILED",
            probe_error_message(exc, timeout=config.timeout_seconds),
            retryable=True,
            effect_not_started=not called,
            tool=config.tool,
        )
    if not isinstance(result, CallToolResult):
        return _failed(
            "MCP_CALL_FAILED",
            "The server asked for more before answering, which a workflow cannot give",
            tool=config.tool,
        )
    return _answer(result, _credential_forms(headers))


async def _ask(
    db: AsyncSession, config: McpCallConfig, server: str, arguments: dict[str, Any] | None
) -> Failed | None:
    current = context.current()
    if await _approver_problems(db, current.auth, config):
        return _failed(
            "APPROVER_UNAVAILABLE",
            "A named approver can no longer decide approvals",
            effect_not_started=True,
        )
    if current.workflow_id is None:  # pragma: no cover - every dispatch carries its workflow
        raise RuntimeError("A workflow step dispatched with no workflow")
    title = f"Call {config.tool} on {server}?"[:200]
    await approval_repo.create(
        db,
        organization_id=current.organization_id,
        workflow_id=current.workflow_id,
        workflow_run_id=current.workflow_run_id,
        node_run_id=current.node_run_id,
        title=title,
        details=json.dumps(arguments or {}, indent=2, default=str)[:4000],
        approver_user_ids=list(config.approvers),
        approver_group_ids=list(config.approver_groups),
        expires_at=None,
    )
    await notify_approvers(
        db, title=title, approvers=config.approvers, approver_groups=config.approver_groups
    )
    return None


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    """Call the tool, ask before calling it, or act on the answer to asking."""
    if not isinstance(config, McpCallConfig):
        return _failed(
            "MCP_CALL_NOT_CONFIGURED", "This step names no server or tool", effect_not_started=True
        )
    arguments = node_input.arguments if isinstance(node_input, McpCallInput) else None
    current = context.current()
    pre_call_approval = Waiting(
        reason="approval", resume_token=str(current.node_run_id), effect_not_started=True
    )
    async with get_worker_db_context() as db:
        connection = await _connection(db, current.auth, config.connection_id)
        if connection is None or not connection.usable:
            return _failed(
                "MCP_SERVER_UNAVAILABLE",
                "The MCP server is gone or turned off",
                effect_not_started=True,
                connection_id=str(config.connection_id),
            )
        if connection.allowed_tools is not None and config.tool not in connection.allowed_tools:
            return _failed(
                "MCP_TOOL_NOT_ALLOWED",
                "This tool is not allowed on this MCP connection",
                effect_not_started=True,
                tool=config.tool,
            )
        headers = await resolve_auth_headers(connection)
        if headers is None:
            return _failed(
                "MCP_SERVER_UNAUTHORIZED",
                "The MCP server needs to be authorized again",
                effect_not_started=True,
                connection_id=str(config.connection_id),
            )
        # Read now: the session closes before the call, and the row with it.
        url, server = connection.url, connection.label or connection.name
        recorded = _recorded(connection, config.tool)
        recorded_read_only = recorded is not None and bool(recorded.get("read_only"))
        approval = await approval_repo.get_for_node_run_for_update(db, current.node_run_id)
        if approval is not None and approval.status == WorkflowApprovalStatus.PENDING.value:
            return pre_call_approval
        if approval is not None and approval.status != WorkflowApprovalStatus.APPROVED.value:
            return _failed(
                "MCP_CALL_REJECTED",
                "The call was not approved",
                tool=config.tool,
                effect_not_started=True,
            )
        if approval is None and config.approval == "all":
            refused = await _ask(db, config, server, arguments)
            if refused is not None:
                return refused
            return pre_call_approval
    answer = await _call(
        config,
        url,
        headers,
        arguments,
        ask_first=approval is None and config.approval == "writes",
        # A "writes" approval exists because the live listing said "write"; the
        # resume does not list again, so a recorded read-only mark must not undo that.
        recorded_read_only=recorded_read_only
        and not (approval is not None and config.approval == "writes"),
    )
    if answer == "ask":
        async with get_worker_db_context() as db:
            refused = await _ask(db, config, server, arguments)
            if refused is not None:
                return refused
        return pre_call_approval
    if isinstance(answer, Failed | Uncertain):
        return answer
    if answer.is_error and config.on_tool_error == "fail":
        return _failed("MCP_TOOL_ERROR", answer.text[:500] or "The tool answered with an error")
    return Completed[McpCallOutput](output=answer)
