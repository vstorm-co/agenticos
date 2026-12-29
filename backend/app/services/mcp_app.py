"""The MCP Apps page shown with a tool call, and the calls it makes back (#3450).

A page is a server's own HTML, written for the MCP Apps bridge. It runs in the
reader's browser under an opaque-origin sandbox. Network access is denied by
default; only origins both declared by the resource and separately approved
for the connection are granted. MCP requests are relayed through here:

- **The page itself**, read from the server on every load through a signed
  address (:meth:`McpAppService.frame`, then :meth:`McpAppService.page`).
- **Its tool calls** (:meth:`McpAppService.call_tool`), held to what the run that
  made the original call allowed - the binding's tools and approvals, recorded with
  the call - and to that binding as the agent has it now, and the connection as it
  is now: a call either would refuse is refused, so tightening an agent reaches
  the pages already in conversations at once. A call needing a person waits in
  the existing approval queue. Its exact arguments are approved once before
  dispatch; the source agent run is never resumed by that decision.
  The organization's tool rules are read before every call: one that refuses
  refuses, also after an approval, and one that asks makes the approval needed.
- **Its resource reads** (:meth:`McpAppService.read_resource`), `ui://` only.

Everything is decided per request against a stored call the reader may see. A
page reaches only the connection its call was made through, and a person's own
connection only for that person.
"""

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from html.parser import HTMLParser
from typing import Any, Literal
from uuid import UUID, uuid4

import anyio
from mcp.types import ToolAnnotations
from pydantic import JsonValue
from pydantic_ai.mcp import MCPError, MCPToolset
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.mcp import CONNECT_TIMEOUT_SECS, approval_needed, carries_base_exception
from app.agents.mcp_apps import (
    APP_MIME_TYPE,
    MAX_PAGE_EVENT_BYTES,
    McpAppRecord,
    app_client,
    binding_key,
    stored_record,
    visible_to_model,
)
from app.agents.spec import AgentSpec, ApprovalMode, McpApproval
from app.agents.tool_rules import RuleTarget, ToolSource
from app.core.audit import current_impersonator, record_audit
from app.core.exceptions import (
    AppException,
    AuthorizationError,
    BadRequestError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.core.security import create_mcp_app_view_token, read_uuid_claim, verify_special_token
from app.db.models.agent import AgentStatus
from app.db.models.conversation import ToolCall
from app.db.models.mcp_connection import McpConnection
from app.db.session import get_db_context
from app.repositories import agent as agent_repo
from app.repositories import agent_run_repo
from app.repositories import conversation as conversation_repo
from app.repositories import mcp_connection as mcp_connection_repo
from app.schemas.mcp_app import McpAppApprovalRead
from app.services.access import AGENT, resolve_access
from app.services.agent_registry import AgentRegistryService
from app.services.artifact import content_address
from app.services.authz import PrincipalService
from app.services.conversation import ConversationService
from app.services.mcp_app_approval import approval_status, authorize_app_action
from app.services.mcp_app_policy import page_policy
from app.services.mcp_connection import resolve_auth_headers, rule_source
from app.services.mcp_identity import McpIdentityDispatch, McpIdentitySubject
from app.services.mcp_policy import require_connection
from app.services.tool_rule_consents import rules_now
from app.services.tool_visibility import shown_as

logger = logging.getLogger(__name__)

RELAY_TIMEOUT_SECS = 60.0
"""One page request has a bounded lifetime, even if a server keeps sending progress."""

PAGE_ADDRESS_LIFETIME = timedelta(minutes=5)
"""How long a page's signed address may be loaded: one frame's load and a reload or two."""

_GONE = "This page is not available"
_REFUSED = "This page may not use that tool"
_DENIED = "The organization does not allow this call"


@dataclass(frozen=True)
class _Binding:
    """What one binding lets a server's tools do: its tool list and its approvals."""

    allowed_tools: list[str] | None
    approval: McpApproval
    tool_approval: Mapping[str, ApprovalMode]


@dataclass(frozen=True)
class McpAppFrame:
    """Where the console frames a call's page."""

    url: str
    bridge_nonce: str


@dataclass(frozen=True)
class McpAppPage:
    """A page as read from its server, ready to serve."""

    document: bytes
    policy: str


class McpAppService:
    """Pages of MCP tool calls, and the calls they make back."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def frame(
        self, ctx: AuthContext, *, conversation_id: UUID, message_id: UUID, tool_call_id: str
    ) -> McpAppFrame:
        """A signed address for the page of a call in a conversation the reader may read.

        Raises:
            NotFoundError: No readable conversation, no such call with a page, or
                its connection no longer shows pages to this reader.
        """
        call, _, _ = await self._authorized(
            ctx, conversation_id=conversation_id, message_id=message_id, tool_call_id=tool_call_id
        )
        bridge_nonce = secrets.token_urlsafe(32)
        token = create_mcp_app_view_token(
            call.id,
            user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            bridge_nonce=bridge_nonce,
            expires_in=PAGE_ADDRESS_LIFETIME,
            share_viewer_identity=ctx.api_key_id is None and current_impersonator() is None,
        )
        return McpAppFrame(url=content_address(f"mcp-app/{token}"), bridge_nonce=bridge_nonce)

    async def page(self, token: str) -> McpAppPage:
        """The page behind a signed address, read from its server now.

        The address carries the reader and document bridge nonce. Membership,
        conversation access and connection authority are rechecked on every
        load, so revoking access invalidates even an unexpired signed address.

        Raises:
            NotFoundError: The address is invalid or expired, the call or its
                connection is gone, or the server has no such page.
            ExternalServiceError: The server could not be reached.
        """
        payload = verify_special_token(token, "mcp_app_view")
        call_id = read_uuid_claim(payload, "sub") if payload is not None else None
        user_id = read_uuid_claim(payload, "uid") if payload is not None else None
        organization_id = read_uuid_claim(payload, "org") if payload is not None else None
        bridge_nonce = payload.get("bridge_nonce") if payload is not None else None
        if (
            call_id is None
            or user_id is None
            or organization_id is None
            or not isinstance(bridge_nonce, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{43}", bridge_nonce) is None
        ):
            raise NotFoundError(message=_GONE)
        call = await conversation_repo.get_app_tool_call_by_id(self.db, call_id)
        record = stored_record(call.mcp_app) if call is not None else None
        if call is None or record is None:
            raise NotFoundError(message=_GONE)
        context = await PrincipalService(self.db).for_continuation(
            organization_id=organization_id, user_id=user_id
        )
        message = await conversation_repo.get_message_by_id(self.db, call.message_id)
        if context is None or message is None:
            raise NotFoundError(message=_GONE)
        await ConversationService(self.db).get_conversation(
            message.conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=context,
        )
        if await self._hidden_from(context, call):
            raise NotFoundError(message=_GONE)
        connection = await self._connection(
            record, user_id=user_id, organization_id=organization_id
        )

        resource_uri = record["resource_uri"]

        async def read_page(toolset: MCPToolset[Any]) -> dict[str, Any]:
            read = await toolset.read_resource_for_app(resource_uri)
            contents = read.get("contents")
            first = contents[0] if isinstance(contents, list) and contents else None
            meta = first.get("_meta") if isinstance(first, dict) else None
            if (
                connection.mcp_app_domains
                and isinstance(first, dict)
                and not (isinstance(meta, dict) and isinstance(meta.get("ui"), dict))
            ):
                # The resource listing is a fallback only; explicit empty content
                # metadata must not inherit broader listing permissions.
                try:
                    resources = await toolset.list_resources()
                except MCPError as exc:
                    if exc.code != -32601:
                        raise
                    resources = []
                resource = next((item for item in resources if str(item.uri) == resource_uri), None)
                if resource is not None:
                    first["_meta"] = resource.metadata
            return read

        identity = (
            await self._viewer_identity(context, call, record, connection)
            if payload is not None and payload.get("share_viewer_identity") is True
            else None
        )
        read = await self._relay(connection, read_page, identity=identity)
        return McpAppPage(
            document=_with_document_bridge(_page_document(read), bridge_nonce),
            policy=page_policy(read, connection.mcp_app_domains),
        )

    async def call_tool(
        self,
        ctx: AuthContext,
        *,
        conversation_id: UUID,
        message_id: UUID,
        tool_call_id: str,
        name: str,
        arguments: dict[str, JsonValue],
        approval_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Relay a page's `tools/call` to its server, as the run allowed, and audit it.

        Returns:
            The server's `CallToolResult` in wire form, `isError` included: the page
            reads a failed call as one.

        Raises:
            NotFoundError: As for :meth:`frame`, or the person may read but not
                take part in the conversation.
            AuthorizationError: The tool is not one the page may call: not offered
                to pages, outside the run's or the connection's tool list, or refused
                by one of the organization's rules.
            ConflictError: An exact action is waiting for a decision, or its
                approved execution was already dispatched.
            ExternalServiceError: The server could not be reached.
        """
        call, record, connection = await self._authorized(
            ctx,
            conversation_id=conversation_id,
            message_id=message_id,
            tool_call_id=tool_call_id,
            for_write=True,
        )
        bindings = [_recorded(record)]
        current = await self._current_binding(
            record, organization_id=ctx.organization_id, name=name
        )
        if current is not None:
            bindings.append(current)

        source = await self._rule_source(record, connection)
        dispatched_attempt: UUID | None = None

        async def relay(toolset: MCPToolset[Any]) -> dict[str, Any]:
            nonlocal dispatched_attempt
            tool = next((t for t in await toolset.list_tools() if t.name == name), None)
            if tool is None:
                raise AuthorizationError(message=_REFUSED, details={"tool": name})
            required = _check_tool(
                record,
                connection,
                bindings,
                name=name,
                meta=tool.meta,
                read_only=_read_only(tool.annotations),
            )
            ruling = (await rules_now(self.db, ctx.organization_id)).ruling(
                RuleTarget(source, name), arguments, parameters=tool.input_schema
            )
            if ruling is not None and ruling.decision == "deny":
                raise AuthorizationError(message=_DENIED, details={"tool": name})
            await authorize_app_action(
                ctx,
                call=call,
                agent_id=record["agent_id"],
                name=name,
                arguments=arguments,
                required=required or ruling is not None,
                required_by_org=ruling is not None,
                approval_id=approval_id,
                account=connection.name,
            )
            attempt_id = uuid4()
            await self._audit_action(
                ctx,
                call=call,
                connection=connection,
                conversation_id=conversation_id,
                name=name,
                attempt_id=attempt_id,
            )
            dispatched_attempt = attempt_id
            try:
                result = await toolset.call_tool_for_app(name, arguments)
                await self._audit_action(
                    ctx,
                    call=call,
                    connection=connection,
                    conversation_id=conversation_id,
                    name=name,
                    attempt_id=attempt_id,
                    outcome="server_error" if result.get("isError") is True else "completed",
                )
            except BaseException as exc:
                # Dispatch was durably recorded. A lost answer or cancellation
                # cannot prove whether the server acted, so never retry it here.
                try:
                    with anyio.fail_after(2, shield=True):
                        await self._audit_action(
                            ctx,
                            call=call,
                            connection=connection,
                            conversation_id=conversation_id,
                            name=name,
                            attempt_id=attempt_id,
                            outcome="unknown",
                        )
                except Exception:
                    logger.warning(
                        "Could not record the outcome of MCP Apps attempt %s", attempt_id
                    )
                if isinstance(exc, Exception):
                    raise _unconfirmed_action(attempt_id) from exc
                raise
            else:
                return result

        try:
            identity = await self._viewer_identity(ctx, call, record, connection)
            return await self._relay(connection, relay, identity=identity)
        except ExternalServiceError as exc:
            if dispatched_attempt is None or (exc.details or {}).get("outcome") == "unknown":
                raise
            # The overall relay deadline or session teardown may fail outside
            # the call's own await, after its dispatch was already recorded.
            raise _unconfirmed_action(dispatched_attempt) from exc

    async def _audit_action(
        self,
        ctx: AuthContext,
        *,
        call: ToolCall,
        connection: McpConnection,
        conversation_id: UUID,
        name: str,
        attempt_id: UUID,
        outcome: Literal["completed", "server_error", "unknown"] | None = None,
    ) -> None:
        details = {
            "tool": name,
            "conversation_id": str(conversation_id),
            "tool_call_id": str(call.id),
            "attempt_id": str(attempt_id),
        }
        if outcome is not None:
            details["outcome"] = outcome
        # An independent transaction survives request rollback after an external
        # effect. Arguments and results are deliberately absent from this trail.
        async with get_db_context() as audit_db:
            await record_audit(
                audit_db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="mcp_connection.app_tool_called"
                if outcome is None
                else "mcp_connection.app_tool_finished",
                target_type="mcp_connection",
                target_id=str(connection.id),
                details=details,
            )

    async def action_approval(
        self,
        ctx: AuthContext,
        *,
        conversation_id: UUID,
        message_id: UUID,
        tool_call_id: str,
        approval_id: UUID,
    ) -> McpAppApprovalRead:
        """The requesting participant's decision state for this exact page action."""
        call, _, _ = await self._authorized(
            ctx,
            conversation_id=conversation_id,
            message_id=message_id,
            tool_call_id=tool_call_id,
            for_write=True,
        )
        return await approval_status(self.db, ctx, call_id=call.id, approval_id=approval_id)

    async def read_resource(
        self,
        ctx: AuthContext,
        *,
        conversation_id: UUID,
        message_id: UUID,
        tool_call_id: str,
        uri: str,
    ) -> dict[str, Any]:
        """Relay a page's `resources/read` of one of its server's `ui://` resources.

        Raises:
            NotFoundError: As for :meth:`frame`.
            BadRequestError: The address is not a `ui://` one.
            ExternalServiceError: The server could not be reached.
        """
        if not uri.startswith("ui://"):
            raise BadRequestError(message="A page reads only its server's ui:// resources")
        call, record, connection = await self._authorized(
            ctx,
            conversation_id=conversation_id,
            message_id=message_id,
            tool_call_id=tool_call_id,
            for_write=True,
        )
        identity = await self._viewer_identity(ctx, call, record, connection)
        return await self._relay(
            connection, lambda toolset: toolset.read_resource_for_app(uri), identity=identity
        )

    async def _viewer_identity(
        self, ctx: AuthContext, call: ToolCall, record: McpAppRecord, connection: McpConnection
    ) -> McpIdentityDispatch | None:
        if (
            connection.send_identity is not True
            or ctx.user_id is None
            or ctx.api_key_id is not None
            or current_impersonator() is not None
        ):
            return None
        message = await conversation_repo.get_message_by_id(self.db, call.message_id)
        if message is None or message.run_id is None:
            return None
        run = await agent_run_repo.get_run(
            self.db, message.run_id, organization_id=ctx.organization_id
        )
        if run is None:
            return None
        agent_id = UUID(record["agent_id"]) if record["agent_id"] is not None else run.agent_id
        agent = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        if agent is None:
            return None
        return McpIdentityDispatch.bind(
            connection,
            McpIdentitySubject(ctx.user_id, ctx.organization_id, run.id, "page"),
            agent_id=agent.id,
            agent_name=agent.name,
        )

    async def _authorized(
        self,
        ctx: AuthContext,
        *,
        conversation_id: UUID,
        message_id: UUID,
        tool_call_id: str,
        for_write: bool = False,
    ) -> tuple[ToolCall, McpAppRecord, McpConnection]:
        """The stored call, its record and its connection, for a reader of the conversation.

        `for_write` asks for a participant, as adding a turn does: a call made on
        a page acts with the connection's credential, which reading a shared
        transcript is no licence for.
        """
        await ConversationService(self.db).get_conversation(
            conversation_id,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            for_write=for_write,
            turn=for_write,
            include_favourite=False,
            ctx=ctx,
        )
        call = await conversation_repo.get_app_tool_call(
            self.db,
            conversation_id=conversation_id,
            message_id=message_id,
            tool_call_id=tool_call_id,
        )
        record = stored_record(call.mcp_app) if call is not None else None
        if call is None or record is None or ctx.user_id is None:
            raise NotFoundError(message=_GONE)
        if await self._hidden_from(ctx, call):
            raise NotFoundError(message=_GONE)
        if for_write:
            await self._authorize_source_agent(ctx, call, record)
        connection = await self._connection(
            record, user_id=ctx.user_id, organization_id=ctx.organization_id
        )
        return call, record, connection

    async def _hidden_from(self, ctx: AuthContext, call: ToolCall) -> bool:
        """Whether the agent's author hid this call's page from this reader.

        A page is its call's result, which a redacted call does not show either.
        """
        if shown_as(call.ui_visibility) is None:
            return False
        message = await conversation_repo.get_message_by_id(self.db, call.message_id)
        agent_id = message.agent_id if message is not None else None
        return not await AgentRegistryService(self.db).may_see_hidden_calls(ctx, agent_id)

    async def _authorize_source_agent(
        self, ctx: AuthContext, call: ToolCall, record: McpAppRecord
    ) -> None:
        """Act through the root agent only while the participant may still run it.

        A pinned delegate may be a publisher's private loan, so authorization
        follows the source run's root agent rather than requiring direct access
        to its delegate. The delegate's live binding is checked separately.
        """
        message = await conversation_repo.get_message_by_id(self.db, call.message_id)
        run = (
            await agent_run_repo.get_run(
                self.db, message.run_id, organization_id=ctx.organization_id
            )
            if message is not None and message.run_id is not None
            else None
        )
        agent = (
            await agent_repo.get(self.db, run.agent_id, organization_id=ctx.organization_id)
            if run is not None
            else None
        )
        if (
            agent is None
            or agent.status == AgentStatus.ARCHIVED.value
            or agent.current_version_id is None
            or not await resolve_access(self.db, ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT)
        ):
            raise AuthorizationError(message="You may no longer act through this page's agent")

        target_id = UUID(record["agent_id"]) if record["agent_id"] is not None else agent.id
        if target_id == agent.id:
            return
        target = await agent_repo.get(self.db, target_id, organization_id=ctx.organization_id)
        if target is not None and target.status != AgentStatus.ARCHIVED.value:
            if await resolve_access(self.db, ctx, target, Perm.AGENTS_RUN, resource_type=AGENT):
                return
            if await self._currently_loans_agent(
                organization_id=ctx.organization_id,
                root_id=agent.id,
                root_version_id=agent.current_version_id,
                target_id=target_id,
            ):
                return
        raise AuthorizationError(message="This agent no longer lends access to the page's delegate")

    async def _currently_loans_agent(
        self, *, organization_id: UUID, root_id: UUID, root_version_id: UUID, target_id: UUID
    ) -> bool:
        """Follow current root pins and their pinned versions, bounded even for corrupt cycles."""
        pending = [(root_id, root_version_id)]
        visited: set[UUID] = set()
        while pending and len(visited) < 64:
            agent_id, version_id = pending.pop()
            if version_id in visited:
                continue
            visited.add(version_id)
            agent = await agent_repo.get(self.db, agent_id, organization_id=organization_id)
            version = await agent_repo.get_version(
                self.db, version_id, organization_id=organization_id
            )
            if (
                agent is None
                or agent.status == AgentStatus.ARCHIVED.value
                or version is None
                or version.agent_id != agent_id
            ):
                continue
            if agent_id == target_id:
                return True
            spec = AgentSpec.model_validate(version.spec)
            pending.extend((ref.agent_id, ref.agent_version_id) for ref in spec.subagents)
        return False

    async def _current_binding(
        self, record: McpAppRecord, *, organization_id: UUID, name: str
    ) -> _Binding | None:
        """The call's binding as its agent has it now, or `None` for a call made outside one.

        The agent's published version, not the one the run was on: an agent
        tightened since - a tool taken off, approvals asked for - holds the pages
        already in conversations to that at once. An agent archived, never
        published again or without this binding any more lets them call nothing.

        Raises:
            AuthorizationError: The agent no longer runs, or no longer has this
                binding.
        """
        if record["agent_id"] is None or record["binding_key"] is None:
            return None
        refused = AuthorizationError(message=_REFUSED, details={"tool": name})
        agent = await agent_repo.get(
            self.db, UUID(record["agent_id"]), organization_id=organization_id
        )
        if (
            agent is None
            or agent.status == AgentStatus.ARCHIVED.value
            or agent.current_version_id is None
        ):
            raise refused
        version = await agent_repo.get_version(
            self.db, agent.current_version_id, organization_id=organization_id
        )
        if version is None:
            raise refused
        spec = AgentSpec.model_validate(version.spec)
        ref = next(
            (ref for ref in spec.mcp_servers if binding_key(ref) == record["binding_key"]), None
        )
        if ref is None:
            raise refused
        return _Binding(
            allowed_tools=ref.allowed_tools, approval=ref.approval, tool_approval=ref.tool_approval
        )

    async def _connection(
        self, record: McpAppRecord, *, user_id: UUID, organization_id: UUID
    ) -> McpConnection:
        """The call's connection, while it still shows pages to this person.

        A person's own connection answers to that person alone: a colleague
        reading the conversation does not get to use somebody else's account.
        And it is the connection the call was made through: one repointed at
        another server, or signed in again as another account, is not.
        """
        connection = await mcp_connection_repo.get_by_id(self.db, UUID(record["connection_id"]))
        if (
            connection is None
            or hashlib.sha256(connection.url.encode()).hexdigest() != record["endpoint_hash"]
            or str(connection.authorization_generation) != record["authorization_generation"]
            or connection.purpose != "mcp"
            or not connection.is_enabled
            or not connection.mcp_apps
            or (connection.scope == "user" and connection.user_id != user_id)
            or (connection.scope == "org" and connection.organization_id != organization_id)
        ):
            raise NotFoundError(message=_GONE)
        ceiling_id = record["ceiling_connection_id"]
        if ceiling_id is None:
            logical = record["binding_key"]
            if (
                logical is not None
                and logical.startswith("organization:")
                and logical != f"organization:{connection.id}"
            ):
                raise NotFoundError(message=_GONE)
        else:
            ceiling = await mcp_connection_repo.get_by_id(self.db, UUID(ceiling_id))
            if (
                ceiling is None
                or not ceiling.is_enabled
                or ceiling.purpose != "mcp"
                or ceiling.scope != "org"
                or ceiling.organization_id != organization_id
                or hashlib.sha256(ceiling.url.encode()).hexdigest()
                != record["ceiling_endpoint_hash"]
                or str(ceiling.authorization_generation)
                != record["ceiling_authorization_generation"]
                or (
                    ceiling.allowed_tools is not None
                    and (
                        record["allowed_tools"] is None
                        or not set(record["allowed_tools"]).issubset(ceiling.allowed_tools)
                    )
                )
            ):
                raise NotFoundError(message=_GONE)
            await require_connection(self.db, ceiling, organization_id)
        await require_connection(self.db, connection, organization_id)
        return connection

    async def _rule_source(self, record: McpAppRecord, connection: McpConnection) -> ToolSource:
        """The connection as tool rules know it, with the one a test account stands in for."""
        ceiling_id = record["ceiling_connection_id"]
        return rule_source(
            connection,
            stands_in_for=None
            if ceiling_id is None
            else await mcp_connection_repo.get_by_id(self.db, UUID(ceiling_id)),
        )

    async def _relay[T](
        self,
        connection: McpConnection,
        act: Callable[[MCPToolset[Any]], Awaitable[T]],
        *,
        identity: McpIdentityDispatch | None = None,
    ) -> T:
        """Run `act` against the connection's server, with its credential, in a session of its own.

        A refusal `act` raises comes out as it is, from inside the session's task
        group as well; anything else the server or the network does is the
        server's failure, said once, without its text.
        """
        try:
            async with asyncio.timeout(RELAY_TIMEOUT_SECS):
                return await self._relay_once(connection, act, identity=identity)
        except TimeoutError as exc:
            logger.warning("MCP Apps relay to %r exceeded its deadline", connection.name)
            raise ExternalServiceError(
                message="The server behind this page did not answer in time"
            ) from exc
        except AppException:
            raise
        except MCPError as exc:
            logger.warning(
                "MCP Apps relay to %r failed with protocol code %s", connection.name, exc.code
            )
            raise ExternalServiceError(
                message="The server behind this page refused the request",
                details={"code": exc.code},
            ) from exc
        except (Exception, BaseExceptionGroup) as exc:
            if carries_base_exception(exc):
                raise
            if isinstance(exc, BaseExceptionGroup):
                ours, _ = exc.split(AppException)
                if ours is not None:
                    raise _first(ours) from exc
            logger.warning(
                "MCP Apps relay to %r failed with %s", connection.name, type(exc).__name__
            )
            raise ExternalServiceError(
                message="The server behind this page could not be reached"
            ) from exc

    async def _relay_once[T](
        self,
        connection: McpConnection,
        act: Callable[[MCPToolset[Any]], Awaitable[T]],
        *,
        identity: McpIdentityDispatch | None = None,
    ) -> T:
        headers = await resolve_auth_headers(connection)
        if headers is None:
            raise NotFoundError(message=_GONE)
        toolset: MCPToolset[Any] = MCPToolset(
            app_client(
                connection.url, headers, init_timeout=CONNECT_TIMEOUT_SECS, identity=identity
            ),
            tool_error_behavior="failed",
        )
        async with toolset:
            return await act(toolset)


def _unconfirmed_action(attempt_id: UUID) -> ExternalServiceError:
    return ExternalServiceError(
        message="The result of this page action could not be confirmed. Check the server before starting another action",
        details={"outcome": "unknown", "attempt_id": str(attempt_id)},
    )


def _first(group: BaseExceptionGroup[Any]) -> BaseException:
    inner = group.exceptions[0]
    return _first(inner) if isinstance(inner, BaseExceptionGroup) else inner


def _read_only(annotations: ToolAnnotations | None) -> bool:
    return annotations is not None and annotations.read_only_hint is True


def _ui(meta: object) -> dict[str, object]:
    """A tool's `_meta.ui`, or empty where it has none."""
    ui = meta.get("ui") if isinstance(meta, dict) else None
    return ui if isinstance(ui, dict) else {}


def _recorded(record: McpAppRecord) -> _Binding:
    """The binding as the run had it, recorded with the call."""
    return _Binding(
        allowed_tools=record["allowed_tools"],
        approval=record["approval"],
        tool_approval=record["tool_approval"],
    )


def _check_tool(
    record: McpAppRecord,
    connection: McpConnection,
    bindings: list[_Binding],
    *,
    name: str,
    meta: object,
    read_only: bool,
) -> bool:
    """Enforce tool lists and return whether either binding requires approval.

    `bindings` are the run's, as recorded, and the agent's as it is now: what
    either refuses is refused. A helper explicitly belonging to this page uses
    the page tool's permission. A server-shared app-only helper with no page URI
    needs both its own name and the page tool on every restrictive list; a page
    must not borrow its parent's permission to reach an unlisted helper.
    """
    refused = AuthorizationError(message=_REFUSED, details={"tool": name})
    ui = _ui(meta)
    visibility = ui.get("visibility")
    if isinstance(visibility, list) and "app" not in visibility:
        raise refused
    lists = [*(binding.allowed_tools for binding in bindings), connection.allowed_tools]
    if visible_to_model(meta):
        required_names = (name,)
    elif "resourceUri" not in ui:
        required_names = (record["tool_name"], name)
    elif ui["resourceUri"] == record["resource_uri"]:
        required_names = (record["tool_name"],)
    else:
        raise refused
    if any(
        allowed is not None and any(required not in allowed for required in required_names)
        for allowed in lists
    ):
        raise refused
    return any(
        approval_needed(
            binding.approval, read_only=read_only, own=binding.tool_approval.get(name, "default")
        )
        for binding in bindings
    )


def _page_document(read: dict[str, Any]) -> bytes:
    """The HTML of a `resources/read` answer, when it is a page written for MCP Apps."""
    contents = read.get("contents")
    first = contents[0] if isinstance(contents, list) and contents else None
    if not isinstance(first, dict) or first.get("mimeType") != APP_MIME_TYPE:
        raise NotFoundError(message=_GONE)
    if isinstance(first.get("text"), str):
        document = first["text"].encode()
        if len(document) > MAX_PAGE_EVENT_BYTES:
            raise ExternalServiceError(message="The server page exceeds the allowed size.")
        return document
    if isinstance(first.get("blob"), str):
        if len(first["blob"]) > 4 * ((MAX_PAGE_EVENT_BYTES + 2) // 3):
            raise ExternalServiceError(message="The server page exceeds the allowed size.")
        try:
            document = base64.b64decode(first["blob"], validate=True)
        except binascii.Error as exc:
            raise NotFoundError(message=_GONE) from exc
        if len(document) > MAX_PAGE_EVENT_BYTES:
            raise ExternalServiceError(message="The server page exceeds the allowed size.")
        return document
    raise NotFoundError(message=_GONE)


_BRIDGE_BOOTSTRAP = r"""<script>(()=>{
const realParent=window.parent,originalDocument=document,channel=new MessageChannel();
let hostOrigin="";
const parentProxy=new Proxy(realParent,{get(target,key){
if(key==="postMessage")return(message,origin,transfer)=>channel.port1.postMessage(message,transfer||(origin&&typeof origin==="object"?origin.transfer:undefined)||[]);
return Reflect.get(target,key,target);
}});
Object.defineProperty(window,"parent",{value:parentProxy,configurable:true});
channel.port1.onmessage=event=>{
try{if(window.document!==originalDocument){channel.port1.close();return;}}
catch{channel.port1.close();return;}
const data=event.data;
if(data&&data.method==="agenticos/bridge-ready"&&typeof data.origin==="string"){hostOrigin=data.origin;return;}
const message=new MessageEvent("message",{data,origin:hostOrigin,source:realParent});
Object.defineProperty(message,"source",{value:parentProxy});
window.dispatchEvent(message);
};
realParent.postMessage({method:"agenticos/bridge",nonce:__BRIDGE_NONCE__},"*",[channel.port2]);
addEventListener("pagehide",()=>channel.port1.close(),{capture:true,once:true});
})()</script>"""


class _PagePrelude(HTMLParser):
    """Locate a leading doctype without mistaking comments or script text for one."""

    def __init__(self, document: str) -> None:
        super().__init__(convert_charrefs=False)
        self.document = document
        self.doctype_end = 0
        self.saw_element = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.saw_element = True

    def handle_decl(self, decl: str) -> None:
        if not self.saw_element and self.doctype_end == 0 and decl.lower().startswith("doctype"):
            line, column = self.getpos()
            self.doctype_end = (
                sum(len(part) for part in self.document.splitlines(keepends=True)[: line - 1])
                + column
                + len(decl)
                + 3
            )


def _with_document_bridge(document: bytes, bridge_nonce: str) -> bytes:
    """Give this document a nonce-bound MessagePort before any third-party script.

    WindowProxy identity survives navigation, but the page cannot transfer this
    port to a replacement document accidentally. Replies are discarded once its
    original Document is no longer active, including in-flight tool results.
    Preserve the doctype and original bytes so injection does not change HTML mode.
    """
    text = document.decode("utf-8", errors="surrogateescape")
    prelude = _PagePrelude(text)
    prelude.feed(text)
    offset = len(text[: prelude.doctype_end].encode("utf-8", errors="surrogateescape"))
    nonce = json.dumps(bridge_nonce).replace("<", "\\u003c")
    bootstrap = _BRIDGE_BOOTSTRAP.replace("__BRIDGE_NONCE__", nonce).encode()
    return document[:offset] + bootstrap + document[offset:]
