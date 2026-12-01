"""A page's network rights require both its declaration and connection approval."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from pydantic_ai.mcp import MCPError, Resource

from app.core.config import settings
from app.core.exceptions import ExternalServiceError
from app.core.security import create_mcp_app_view_token
from app.schemas.mcp_app import app_domain_origin
from app.schemas.mcp_connection import McpConnectionUpdate, OrgMcpConnectionUpdate
from app.services.mcp_app_policy import page_policy
from tests.test_mcp_app_service import world as world

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def declared(**csp: object) -> dict[str, object]:
    return {"contents": [{"_meta": {"ui": {"csp": csp}}}]}


@pytest.mark.parametrize("schema", [McpConnectionUpdate, OrgMcpConnectionUpdate])
def test_domains_are_explicitly_opted_in_per_connection(
    schema: type[McpConnectionUpdate] | type[OrgMcpConnectionUpdate],
) -> None:
    assert schema().mcp_app_domains is None
    assert schema(mcp_app_domains=[]).mcp_app_domains == []
    assert schema(mcp_app_domains=["https://VIEWER.diagrams.net:443/"]).mcp_app_domains == [
        "https://viewer.diagrams.net"
    ]
    with pytest.raises(ValidationError):
        schema(mcp_app_domains=["https://example.com"] * 33)


@pytest.mark.parametrize(
    "value",
    [
        "http://assets.example.com",
        "https://*.example.com",
        "https://user:pass@example.com",
        "https://example.com/script.js",
        "https://example.com?secret=1",
        "https://example.com?",
        "https://example.com#x",
        "https://example.com#",
        "https://example.com;script-src",
        "https://example.com\\evil",
        "https://localhost",
        "https://app.localhost",
        "https://router.local",
        "https://app.internal",
        "https://127.0.0.1",
        "https://10.1.2.3",
        "https://[::1]",
        "https://2130706433",
        "https://127.000.0.1",
        "https://0x7f.0.0.1",
        "https://bad_.example",
        "https://-bad.example",
        "https://bad-.example",
        "https://example.com:wrong",
        "https://example.com:99999",
        "https://[invalid]",
        "https://example.com\n",
        "https://example.com/'unsafe-inline'",
        "https://.example.com",
        "https://" + "a" * 256 + ".example",
        "https://\ud800.example",
    ],
)
def test_a_domain_is_not_a_csp_expression_or_local_address(value: str) -> None:
    with pytest.raises(ValueError):
        app_domain_origin(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://cdn.example.com", "https://cdn.example.com"),
        ("https://cdn.example.com:8443", "https://cdn.example.com:8443"),
        ("https://8.8.8.8", "https://8.8.8.8"),
        ("https://[2001:4860:4860::8888]", "https://[2001:4860:4860::8888]"),
        ("https://bücher.example", "https://xn--bcher-kva.example"),
    ],
)
def test_https_origins_have_one_canonical_representation(value: str, expected: str) -> None:
    assert app_domain_origin(value) == expected


def test_drawio_viewer_script_needs_both_declared_and_approved_origin() -> None:
    viewer = "https://viewer.diagrams.net"
    request = declared(resourceDomains=[viewer, "https://fonts.googleapis.com"])
    assert viewer not in page_policy(request, [])
    assert viewer not in page_policy({}, [viewer])
    allowed = page_policy(request, [viewer])
    assert "script-src 'unsafe-inline' 'unsafe-eval' data: blob: " + viewer in allowed
    assert "font-src data: " + viewer in allowed
    assert "https://fonts.googleapis.com" not in allowed
    assert "connect-src 'none'" in allowed
    assert "frame-src 'none'" in allowed
    assert "base-uri 'none'" in allowed
    assert "form-action 'none'" in allowed
    assert "allow-same-origin" not in allowed
    assert "allow-modals" not in allowed


def test_network_connections_are_distinct_from_resource_loading() -> None:
    approved = ["https://viewer.diagrams.net", "https://api.example.com"]
    policy = page_policy(
        declared(resourceDomains=[approved[0]], connectDomains=[approved[1]]), approved
    )
    directives = dict(item.split(" ", 1) for item in policy.split("; "))
    assert directives["connect-src"] == approved[1]
    assert approved[1] not in directives["script-src"]
    assert approved[0] in directives["script-src"]


def test_console_api_and_content_origins_cannot_be_granted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://console.example.com/")
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://api.example.com/api/v2")
    monkeypatch.setattr(settings, "ARTIFACT_ORIGIN", "https://content.example.com/")
    origins = [
        "https://console.example.com",
        "https://api.example.com",
        "https://content.example.com",
    ]
    policy = page_policy(declared(resourceDomains=origins, connectDomains=origins), origins)
    assert "script-src 'unsafe-inline' 'unsafe-eval' data: blob:;" in policy
    assert "connect-src 'none'" in policy


@pytest.mark.parametrize(
    "read",
    [
        {},
        {"contents": []},
        {"contents": [None]},
        {"contents": [{"_meta": 1}]},
        {
            "contents": [
                {"_meta": {"ui": {"csp": {"resourceDomains": "https://viewer.diagrams.net"}}}}
            ]
        },
    ],
)
def test_missing_or_malformed_metadata_grants_no_origin(read: dict[str, object]) -> None:
    assert "https://viewer.diagrams.net" not in page_policy(read, ["https://viewer.diagrams.net"])


def test_malformed_and_undeclared_domain_entries_cannot_inject_a_directive() -> None:
    policy = page_policy(
        declared(
            resourceDomains=[
                1,
                None,
                "https://*.diagrams.net",
                "https://viewer.diagrams.net/evil",
                "https://VIEWER.diagrams.net:443",
                "https://viewer.diagrams.net",
            ],
            connectDomains=["https://evil.example"],
        ),
        ["https://viewer.diagrams.net"],
    )
    assert policy.count("https://viewer.diagrams.net") == 5
    assert "https://evil.example" not in policy
    assert "connect-src 'none'" in policy


async def test_resource_listing_is_used_when_content_has_no_ui_metadata(world: MagicMock) -> None:
    world.connection.mcp_app_domains = ["https://viewer.diagrams.net"]
    world.server.list_resources = AsyncMock(
        return_value=[
            Resource(
                uri="ui://charts/viewer.html",
                name="drawio",
                metadata={"ui": {"csp": {"resourceDomains": ["https://viewer.diagrams.net"]}}},
            )
        ]
    )
    token = create_mcp_app_view_token(
        world.call.id,
        user_id=world.ctx.user_id,
        organization_id=world.ctx.organization_id,
        bridge_nonce="n" * 43,
        expires_in=timedelta(minutes=5),
    )
    page = await world.service.page(token)
    assert "https://viewer.diagrams.net" in page.policy
    world.server.list_resources.assert_awaited_once()


async def test_explicit_empty_content_ui_never_inherits_listing_rights(world: MagicMock) -> None:
    world.connection.mcp_app_domains = ["https://viewer.diagrams.net"]
    world.server.page["contents"][0]["_meta"] = {"ui": {}}
    world.server.list_resources = AsyncMock()
    token = create_mcp_app_view_token(
        world.call.id,
        user_id=world.ctx.user_id,
        organization_id=world.ctx.organization_id,
        bridge_nonce="n" * 43,
        expires_in=timedelta(minutes=5),
    )
    page = await world.service.page(token)
    assert "https://viewer.diagrams.net" not in page.policy
    world.server.list_resources.assert_not_awaited()


@pytest.mark.parametrize("code", [-32601, -32000])
async def test_listing_method_not_found_keeps_a_self_contained_page_but_other_errors_fail(
    world: MagicMock, code: int
) -> None:
    world.connection.mcp_app_domains = ["https://viewer.diagrams.net"]
    world.server.list_resources = AsyncMock(side_effect=MCPError("not available", code=code))
    token = create_mcp_app_view_token(
        world.call.id,
        user_id=world.ctx.user_id,
        organization_id=world.ctx.organization_id,
        bridge_nonce="n" * 43,
        expires_in=timedelta(minutes=5),
    )
    if code == -32601:
        page = await world.service.page(token)
        assert "https://viewer.diagrams.net" not in page.policy
    else:
        with pytest.raises(ExternalServiceError):
            await world.service.page(token)


async def test_missing_listing_resource_grants_nothing(world: MagicMock) -> None:
    world.connection.mcp_app_domains = ["https://viewer.diagrams.net"]
    world.server.list_resources = AsyncMock(return_value=[])
    token = create_mcp_app_view_token(
        world.call.id,
        user_id=world.ctx.user_id,
        organization_id=world.ctx.organization_id,
        bridge_nonce="n" * 43,
        expires_in=timedelta(minutes=5),
    )
    page = await world.service.page(token)
    assert "https://viewer.diagrams.net" not in page.policy
