"""The MCP Apps page of a tool call, and what it relays (#3450)."""

import ipaddress
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field, JsonValue

from app.schemas.base import BaseSchema


class McpAppRead(BaseSchema):
    """A call's page as the console draws it: where it is, and what it was called with."""

    resource_uri: str = Field(description="The page's `ui://` address on its server.")
    tool_name: str = Field(
        description="The tool's original server name, before agent prefixing or fitting."
    )
    tool_input_schema: dict[str, Any] = Field(
        description="The actual server tool's JSON input schema."
    )
    tool_input: dict[str, Any] = Field(description="The arguments the model called the tool with.")
    result: dict[str, Any] = Field(
        description="The server's `CallToolResult` in MCP wire form, as the page receives it."
    )


class McpAppFrameRead(BaseSchema):
    url: str = Field(description="A signed address of the page, valid for a few minutes.")
    bridge_nonce: str = Field(
        description="The document-bound bridge bootstrap nonce.", min_length=43, max_length=43
    )


class McpAppToolCall(BaseSchema):
    """A page's `tools/call`, relayed to its server."""

    model_config = ConfigDict(str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=128, description="The tool, by the server's name.")
    arguments: dict[str, JsonValue] = Field(default_factory=dict)
    approval_id: UUID | None = Field(
        default=None, description="The exact one-use page action approval"
    )


class McpAppApprovalRead(BaseSchema):
    """A page's own pending decision, without exposing another person's actions."""

    status: str
    can_decide: bool


class McpAppResourceRead(BaseSchema):
    """A page's `resources/read` of one of its server's `ui://` resources."""

    uri: str = Field(min_length=1, max_length=2048)


def app_domain_origin(value: str) -> str:
    """An exact public HTTPS origin, never a CSP expression or a path."""
    if len(value) > 255 or any(char.isspace() for char in value):
        raise ValueError("Use an exact HTTPS origin without whitespace")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Use an exact HTTPS origin") from exc
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or "?" in value
        or "#" in value
        or parsed.fragment
        or "*" in value
        or any(char in value for char in ";\\'\"")
        or hostname == "localhost"
        or hostname.endswith((".localhost", ".local", ".internal"))
        or ("." not in hostname and ":" not in hostname)
    ):
        raise ValueError("Use an exact public HTTPS origin without credentials, path or wildcard")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            host = hostname.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ValueError("Use a valid HTTPS hostname") from exc
        if host.rsplit(".", 1)[-1].isdigit() or any(
            not part
            or len(part) > 63
            or part.startswith("-")
            or part.endswith("-")
            or not part.replace("-", "").isalnum()
            for part in host.split(".")
        ):
            raise ValueError("Use a valid HTTPS hostname") from None
    else:
        if not address.is_global:
            raise ValueError("Private and local addresses cannot be app domains")
        host = f"[{address}]" if address.version == 6 else str(address)
    return f"https://{host}" + (f":{port}" if port is not None and port != 443 else "")


McpAppDomain = Annotated[str, AfterValidator(app_domain_origin)]
"""A separately approved origin, intersected with a page's declared CSP."""
