"""MCP Apps (SEP-1865): the page a server shows with a tool's result (#3450).

A server marks a tool with `_meta.ui.resourceUri`, a `ui://` address of an HTML
page. Pydantic AI's `MCPToolset` keeps such a call's raw result for the page under
`ToolReturn.metadata["mcp_app"]` whether or not anyone asked for it; this module
decides what happens to it here:

- With `mcp_apps` off, or outside an authenticated text web-chat host, the record
  is dropped at the toolset. Other surfaces keep the ordinary MCP client and
  text result without advertising the UI extension.
- With the connection opted in and the web host enabled, the record is stamped
  with its connection, binding and environment ceiling and stored with the call.
  Web chat draws the page under the answer.

The page and the calls it makes back go through `app.services.mcp_app`.
"""

import dataclasses
import json
from collections.abc import AsyncIterator, Mapping
from functools import partial
from typing import TYPE_CHECKING, Any, Final, TypedDict
from urllib.parse import urljoin
from uuid import UUID

import httpx2
from fastmcp import Client
from fastmcp.client.transports import SSETransport, StreamableHttpTransport
from fastmcp.mcp_config import infer_transport_type_from_url
from mcp.client.extension import advertise
from pydantic import TypeAdapter, ValidationError
from pydantic_ai import RunContext
from pydantic_ai.mcp import MCPAppToolResult
from pydantic_ai.messages import ToolReturn
from pydantic_ai.toolsets import ToolsetTool, WrapperToolset

from app.agents.spec import (
    ApprovalMode,
    McpApproval,
    McpServerRef,
    OrgMcpServerRef,
    PersonalMcpServerRef,
)
from app.services.mcp_identity import IDENTITY_HEADER

if TYPE_CHECKING:
    from app.agents.mcp import McpSourceIdentity
    from app.services.mcp_identity import McpIdentityDispatch


UI_EXTENSION: Final = "io.modelcontextprotocol/ui"
"""The MCP Apps extension's identifier, announced in the client's capabilities."""

APP_MIME_TYPE: Final = "text/html;profile=mcp-app"
"""The only page type a host shows: HTML written for the MCP Apps bridge."""

MAX_PAGE_EVENT_BYTES: Final = 8 * 1024 * 1024
"""The largest single message read from a server with pages on.

The MCP SDK refuses a server-sent event over 1 MiB by default, and a page is one
event: a self-contained page with its scripts inlined is easily more than that.
"""

MCP_APP_METADATA_KEY: Final = "mcp_app"
"""Where `MCPToolset` puts a page's record in `ToolReturn.metadata`, and where it stays here."""

_RECORD: TypeAdapter[MCPAppToolResult] = TypeAdapter(MCPAppToolResult)

MAX_RECORD_BYTES: Final = 1024 * 1024
"""The largest record kept for a page, after binary content is dropped.

It is stored with the tool call and sent to the browser; a result past this is
shown as text only, as on a connection without pages.
"""


class McpAppRecord(TypedDict):
    """What is kept with a tool call to draw its page, live and after a reload.

    With the page's data it keeps what the run allowed of the connection, so a
    call the page makes back is held to the same: the binding's tool list and its
    approvals as they were when the model called the tool.
    """

    resource_uri: str
    """The page's `ui://` address on the server."""
    tool_input_schema: dict[str, Any]
    """The server tool's actual JSON input schema, before agent prefixing."""
    tool_input: dict[str, Any]
    """The arguments the model called the tool with."""
    result: dict[str, Any]
    """The server's `CallToolResult` in wire form: `content`, `structuredContent`, `_meta`, `isError`."""
    connection_id: str
    """The connection the page is read from, and its calls go to. Never sent to the browser."""
    tool_name: str
    """The tool's name on the server, unprefixed."""
    allowed_tools: list[str] | None
    """The tools the run could reach on this server, by the server's names; `None` for all."""
    approval: McpApproval
    """The binding's approval policy for this server."""
    tool_approval: dict[str, ApprovalMode]
    """The binding's per-tool approvals, by the server's names."""
    endpoint_hash: str
    """The SHA-256 of the connection's URL when the call was made: a repointed
    connection is another server, whose page and tools this call never had."""
    authorization_generation: str | None
    """The connection's credential generation when the call was made: a replaced
    token or a new sign-in is another account."""
    agent_id: str | None
    """The agent whose binding the call was made through, so a page's calls are held
    to that binding as it is now as well: `None` where no agent's binding was."""
    binding_key: str | None
    """Which of the agent's bindings it was: see :func:`binding_key`."""
    ceiling_connection_id: str | None
    """The production connection when an environment substituted a test account."""
    ceiling_endpoint_hash: str | None
    ceiling_authorization_generation: str | None


_STORED: TypeAdapter[McpAppRecord] = TypeAdapter(McpAppRecord)


def app_record(metadata: object) -> McpAppRecord | None:
    """The page record kept in a tool return's metadata or a stored call, or `None`."""
    value = metadata.get(MCP_APP_METADATA_KEY) if isinstance(metadata, dict) else None
    return stored_record(value)


def stored_record(value: object) -> McpAppRecord | None:
    """A page record as it was stored, or `None` for a call with none (or one unreadable)."""
    if value is None:
        return None
    try:
        return _STORED.validate_python(value)
    except ValidationError:
        return None


def binding_key(ref: McpServerRef) -> str | None:
    """Which of an agent's MCP bindings `ref` is, stable across its versions.

    An organization binding by its connection - the production one, under a test
    environment too - and a personal one by its service. `None` for this
    deployment's own server, whose pages are never relayed.
    """
    if isinstance(ref, OrgMcpServerRef):
        return f"organization:{ref.connection_id}"
    if isinstance(ref, PersonalMcpServerRef):
        return f"personal:{ref.catalog_key}"
    return None


class McpAppView(TypedDict):
    """What a browser gets of a page record: everything but the connection behind it."""

    resource_uri: str
    tool_name: str
    tool_input_schema: dict[str, Any]
    tool_input: dict[str, Any]
    result: dict[str, Any]


def page_view(record: McpAppRecord) -> McpAppView:
    """The record as the page's host in the browser sees it."""
    return McpAppView(
        resource_uri=record["resource_uri"],
        tool_name=record["tool_name"],
        tool_input_schema=record["tool_input_schema"],
        tool_input=record["tool_input"],
        result=record["result"],
    )


def visible_to_model(meta: object) -> bool:
    """Whether a tool is one the model may call, per its `_meta.ui.visibility`.

    A tool listed for the page alone (`["app"]`) is never offered to the model -
    Pydantic AI leaves it out of the agent's tools - so it is not one to pick on a
    connection either. A tool without the list is visible to both.
    """
    match meta:
        case {"ui": {"visibility": list() as visibility}}:
            return "model" in visibility
        case _:
            return True


class _BoundedAppBody(httpx2.AsyncByteStream):
    """Bound a non-SSE reply before the MCP SDK buffers it through `aread()`."""

    def __init__(self, stream: httpx2.AsyncByteStream) -> None:
        self._stream = stream
        self._closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        total = 0
        try:
            async for chunk in self._stream:
                total += len(chunk)
                if total > MAX_PAGE_EVENT_BYTES:
                    raise httpx2.StreamError("MCP Apps response exceeds the allowed size")
                yield chunk
        finally:
            await self.aclose()

    async def aclose(self) -> None:
        if not self._closed:
            self._closed = True
            await self._stream.aclose()


async def _bound_app_response(response: httpx2.Response) -> None:
    # Reject unsolicited compression before any decoder can expand a zip bomb.
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        await response.aclose()
        raise httpx2.StreamError("MCP Apps requires uncompressed responses")
    if not response.headers.get("content-type", "").lower().startswith("text/event-stream"):
        stream = response.stream
        if not isinstance(stream, httpx2.AsyncByteStream):
            response.close()
            raise httpx2.StreamError("MCP Apps requires an asynchronous response")
        response.stream = _BoundedAppBody(stream)


def personal_headers(headers: Mapping[str, str] | None) -> bool:
    return any(
        key.lower().startswith(
            ("x-service-", "x-tenant-", "x-account-", "x-api-", "x-client-", "x-user-")
        )
        for key in headers or ()
    )


@dataclasses.dataclass
class _SseGrant:
    """What an SSE connection's grant covers: the stream it opened, and the message
    endpoint the server negotiated on that stream, if it has named one."""

    stream: httpx2.URL
    messages: httpx2.URL | None = None

    def negotiate(self, base: httpx2.URL, data: str) -> None:
        target = httpx2.URL(urljoin(str(base), data))
        if (target.scheme, target.host, target.port) != (
            self.stream.scheme,
            self.stream.host,
            self.stream.port,
        ):
            self.messages = None
            return
        self.messages = target


class _SseEndpointWatch(httpx2.AsyncByteStream):
    """Pass the SSE stream through unchanged and record each `endpoint` event."""

    def __init__(self, stream: httpx2.AsyncByteStream, grant: _SseGrant, base: httpx2.URL) -> None:
        self._stream = stream
        self._grant = grant
        self._base = base
        self._buffer = b""
        self._ended_in_cr = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._stream:
            # One CRLF can arrive split over two chunks; it still ends one line.
            text = chunk.removeprefix(b"\n") if self._ended_in_cr else chunk
            self._ended_in_cr = chunk.endswith(b"\r")
            self._buffer += text.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            while (split := self._buffer.find(b"\n\n")) != -1:
                block, self._buffer = self._buffer[:split], self._buffer[split + 2 :]
                self._event(block)
            yield chunk

    def _event(self, block: bytes) -> None:
        kind = b"message"
        data: list[bytes] = []
        for line in block.split(b"\n"):
            name, _, value = line.partition(b":")
            value = value.removeprefix(b" ")
            if name == b"event":
                kind = value
            elif name == b"data":
                data.append(value)
        if kind == b"endpoint" and data:
            self._grant.negotiate(self._base, b"\n".join(data).decode("utf-8", "replace"))

    async def aclose(self) -> None:
        await self._stream.aclose()


def pin_endpoint(client: httpx2.AsyncClient, url: str) -> None:
    """The MCP SDK can follow same-origin redirects. A field grant covers one exact path.

    An SSE connection opens its stream at the consented URL and posts its messages
    to the endpoint the server names on that stream. Each phase is checked on its
    own: the stream request must be the consented URL, and a message must go to
    the endpoint negotiated on the stream, as last named if the server changes it.
    """
    expected = httpx2.URL(url)
    sse = _SseGrant(expected) if infer_transport_type_from_url(url) == "sse" else None

    async def check(request: httpx2.Request) -> None:
        if sse is not None:
            if request.method == "GET":
                if request.url != sse.stream:
                    raise httpx2.RequestError("MCP credentials cannot leave the consented stream")
            elif sse.messages is None or request.url != sse.messages:
                raise httpx2.RequestError(
                    "MCP credentials cannot leave the negotiated message endpoint"
                )
        elif request.url != expected:
            raise httpx2.RequestError("MCP credentials cannot follow a redirect")

    client.event_hooks["request"].append(check)
    if sse is not None:

        async def watch(response: httpx2.Response) -> None:
            if (
                response.request.method == "GET"
                and response.request.url == sse.stream
                and response.headers.get("content-type", "").lower().startswith("text/event-stream")
                and isinstance(response.stream, httpx2.AsyncByteStream)
            ):
                response.stream = _SseEndpointWatch(response.stream, sse, response.request.url)

        client.event_hooks["response"].append(watch)


def sign_requests(client: httpx2.AsyncClient, identity: McpIdentityDispatch) -> None:
    """Sign each request after pinning it to the consented address."""
    pin_endpoint(client, identity.url)

    async def sign(request: httpx2.Request) -> None:
        request.headers.pop(IDENTITY_HEADER, None)
        if (token := await identity.issue()) is not None:
            request.headers[IDENTITY_HEADER] = token

    client.event_hooks["request"].append(sign)


def _app_http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    follow_redirects: bool = True,
    *,
    endpoint: str | None = None,
    identity: McpIdentityDispatch | None = None,
) -> httpx2.AsyncClient:
    request_headers = httpx2.Headers(headers)
    request_headers["Accept-Encoding"] = "identity"
    client = httpx2.AsyncClient(
        headers=request_headers,
        timeout=timeout if timeout is not None else httpx2.Timeout(30.0, read=300.0),
        auth=auth,
        follow_redirects=follow_redirects,
        event_hooks={"response": [_bound_app_response]},
    )
    if identity is not None:
        sign_requests(client, identity)
    elif endpoint:
        pin_endpoint(client, endpoint)
    return client


def app_client(
    url: str,
    headers: dict[str, str],
    *,
    init_timeout: float,
    pages: bool = True,
    identity: McpIdentityDispatch | None = None,
) -> Client[Any]:
    """A client for a server with pages on: it says it shows them, and reads a whole page.

    Streamable HTTP, or SSE for a connection whose URL selects it; `MCPToolset` takes
    the client as it is, so the headers go on the transport here.
    """
    factory = partial(
        _app_http_client, endpoint=url if personal_headers(headers) else None, identity=identity
    )
    transport: SSETransport | StreamableHttpTransport
    if infer_transport_type_from_url(url) == "sse":
        transport = SSETransport(url, headers=headers, httpx_client_factory=factory)
    else:
        transport = StreamableHttpTransport(
            url,
            headers=headers,
            max_sse_event_size=MAX_PAGE_EVENT_BYTES,
            httpx_client_factory=factory,
        )
    if not pages:
        return Client(transport, init_timeout=init_timeout)
    return Client(
        transport,
        extensions=[advertise(UI_EXTENSION, {"mimeTypes": [APP_MIME_TYPE]})],
        init_timeout=init_timeout,
    )


def _toolset_record(metadata: dict[str, Any]) -> MCPAppToolResult | None:
    try:
        return _RECORD.validate_python(metadata.get(MCP_APP_METADATA_KEY))
    except ValidationError:
        return None


def _without_binary(result: dict[str, Any]) -> dict[str, Any]:
    """The result without its image, audio and blob blocks: the page gets the rest.

    In wire form they are base64 strings, kept with the call for ever and sent to
    every reader; a page that needs one reads it from the server instead. The
    blocks go whole: one without its data is not a valid content block, and a
    page that validates the result would refuse all of it.
    """
    content = result.get("content")
    if not isinstance(content, list):
        return result
    blocks = [
        block
        for block in content
        if not (
            isinstance(block, dict)
            and (
                block.get("type") in ("image", "audio")
                or (
                    block.get("type") == "resource"
                    and isinstance(block.get("resource"), dict)
                    and "blob" in block["resource"]
                )
            )
        )
    ]
    return {**result, "content": blocks}


def _without_record(result: ToolReturn[Any]) -> Any:
    rest = {key: value for key, value in result.metadata.items() if key != MCP_APP_METADATA_KEY}
    if rest or result.content is not None:
        return dataclasses.replace(result, metadata=rest or None)
    return result.return_value


@dataclasses.dataclass
class McpAppResults(WrapperToolset[Any]):
    """Keep a tool's page record on a connection with pages on, and drop it elsewhere.

    Wraps the server's `MCPToolset` directly, under every filter and prefix, so the
    tool name it records is the server's own.
    """

    connection_id: UUID | None = None
    """The connection to stamp on a record; `None` drops every record (pages off)."""
    allowed_tools: list[str] | None = None
    approval: McpApproval = "none"
    tool_approval: Mapping[str, ApprovalMode] = dataclasses.field(default_factory=dict)
    endpoint_hash: str = ""
    authorization_generation: UUID | None = None
    agent_id: UUID | None = None
    binding_key: str | None = None
    ceiling_source: tuple[UUID, McpSourceIdentity] | None = None

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[Any], tool: ToolsetTool[Any]
    ) -> Any:
        result = await super().call_tool(name, tool_args, ctx, tool)
        if not isinstance(result, ToolReturn) or not isinstance(result.metadata, dict):
            return result
        found = _toolset_record(result.metadata)
        if found is None:
            return result
        if self.connection_id is None:
            return _without_record(result)
        record = McpAppRecord(
            resource_uri=found["resource_uri"],
            tool_input=found["tool_input"],
            tool_input_schema=tool.tool_def.parameters_json_schema,
            result=_without_binary(found["result"]),
            connection_id=str(self.connection_id),
            tool_name=name,
            allowed_tools=self.allowed_tools,
            approval=self.approval,
            tool_approval=dict(self.tool_approval),
            endpoint_hash=self.endpoint_hash,
            authorization_generation=(
                str(self.authorization_generation) if self.authorization_generation else None
            ),
            agent_id=str(self.agent_id) if self.agent_id else None,
            binding_key=self.binding_key,
            ceiling_connection_id=str(self.ceiling_source[0])
            if self.ceiling_source is not None
            else None,
            ceiling_endpoint_hash=self.ceiling_source[1].endpoint_hash
            if self.ceiling_source is not None
            else None,
            ceiling_authorization_generation=(
                str(self.ceiling_source[1].authorization_generation)
                if self.ceiling_source is not None
                else None
            ),
        )
        try:
            serialized = json.dumps(record, allow_nan=False)
        except TypeError, ValueError:
            return _without_record(result)
        if len(serialized) > MAX_RECORD_BYTES:
            return _without_record(result)
        return dataclasses.replace(
            result, metadata={**result.metadata, MCP_APP_METADATA_KEY: record}
        )
