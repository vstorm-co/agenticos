"""Remote server policy is a live ceiling independent of personal authentication."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.mcp import McpServerSpec
from app.agents.spec import OrgMcpServerRef, PersonalMcpServerRef
from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError, NotFoundError
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.repositories import mcp_connection_repo, organization_repo
from app.schemas.mcp_connection import (
    McpConnectionCreate,
    McpConnectionUpdate,
    OrgMcpConnectionCreate,
    OrgMcpConnectionUpdate,
)
from app.services import mcp_connection as servers
from app.services import mcp_policy as policy
from app.services.agent_registry import AgentRegistryService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = [pytest.mark.anyio, pytest.mark.security]
NOTION = "https://mcp.notion.com/mcp"
OTHER = "https://example.org/mcp"
DENY = '{"deployment":{"mode":"allow-list","keys":[]}}'
ALLOW = '{"deployment":{"mode":"all","allow_custom":true}}'


@pytest.fixture
def rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "policy.json"
    monkeypatch.setattr(settings, "MCP_SERVER_POLICY_FILE", str(path))
    path.write_text(DENY)
    return path


def actor() -> Principal:
    return Principal(
        organization_id=uuid4(),
        user_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def row(ctx: Principal) -> McpConnection:
    return McpConnection(
        id=uuid4(),
        purpose="mcp",
        scope="org",
        organization_id=ctx.organization_id,
        name="company",
        url=NOTION,
        catalog_key="notion",
        is_enabled=True,
        visibility="org",
        auth_type="none",
        authorization_generation=uuid4(),
    )


async def test_opt_in_and_active_tenant(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    db = MagicMock()
    assert await policy.allowed(db, None, key=None, url=OTHER)
    org = Organization(id=uuid4())
    lookup = AsyncMock(return_value=org)
    monkeypatch.setattr(deps, "get_active_organization", lookup)
    request, user = MagicMock(), MagicMock()
    assert await deps.get_mcp_policy_org(request, user, db, None) is None
    lookup.assert_not_awaited()
    monkeypatch.setattr(settings, "MCP_SERVER_POLICY_FILE", str(tmp_path / "missing"))
    assert await deps.get_mcp_policy_org(request, user, db, org.id) == org.id
    lookup.assert_awaited_once_with(request, user, db, org.id)
    with pytest.raises(AuthorizationError, match="unavailable"):
        await policy.allowed(db, org.id, key="notion")


@pytest.mark.parametrize(
    "data",
    [
        "secret text",
        '{"deployment":{"mode":"available"}}',
        '{"deployment":{"keys":["unknown"]}}',
        '{"deployment":{"allow_custom":"true"}}',
        '{"deployment":{"mode":"all","unsupported":1}}',
        "x" * (1024 * 1024 + 1),
    ],
    ids=["syntax", "discovery", "keys", "strict", "extra", "size"],
)
async def test_bad_replacement_fails_closed(rules: Path, data: str) -> None:
    rules.write_text(data)
    with pytest.raises(AuthorizationError, match="policy") as exc:
        await policy.allowed(MagicMock(), None, key=None, url=OTHER)
    assert "secret text" not in str(exc.value)


async def test_tenant_intersection_pins_and_personal_default(
    rules: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = MagicMock()
    org, permissive, personal, other = uuid4(), uuid4(), uuid4(), uuid4()
    rules.write_text(
        json.dumps(
            {
                "deployment": {
                    "mode": "allow-list",
                    "keys": ["notion", "tenant", "mirrored"],
                    "custom_urls": [OTHER],
                },
                "endpoints": {"tenant": OTHER},
                "organizations": {
                    str(org): {"mode": "allow-list", "keys": ["notion"]},
                    str(permissive): {"mode": "all", "allow_custom": True},
                },
                "personal": {"mode": "allow-list", "keys": []},
            }
        )
    )
    lookup = AsyncMock(return_value=Organization(id=personal, is_personal=True))
    monkeypatch.setattr(organization_repo, "get_by_id", lookup)
    await policy.require_server(db, org, key="notion", url=NOTION)
    assert not await policy.allowed(db, org, key="notion", url=OTHER)
    assert not await policy.allowed(db, org, key="tenant", url=OTHER)
    assert await policy.allowed(db, permissive, key="tenant", url=OTHER)
    assert not await policy.allowed(db, permissive, key="mirrored", url=OTHER)
    assert not await policy.allowed(db, permissive, key="linear")
    assert await policy.allowed(db, permissive, key=None, url=OTHER)
    assert not await policy.allowed(db, permissive, key=None, url=NOTION)
    assert not await policy.allowed(db, org, key=None, url=OTHER)
    lookup.assert_not_awaited()
    assert not await policy.allowed(db, None, key="notion")
    assert not await policy.allowed(db, personal, key="notion")
    lookup.return_value = Organization(id=other, is_personal=False)
    assert await policy.allowed(db, other, key="notion")
    lookup.return_value = None
    assert not await policy.allowed(db, other, key="notion")


async def test_accounts_stay_intact_and_denied_before_discovery(
    rules: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = actor()
    db = MagicMock()
    conn = row(ctx)
    svc = servers.McpConnectionService(db)
    monkeypatch.setattr(svc, "_get_owned", AsyncMock(return_value=conn))
    monkeypatch.setattr(svc, "_get_org", AsyncMock(return_value=conn))
    monkeypatch.setattr(mcp_connection_repo, "get_by_name", AsyncMock(return_value=None))
    checked = AsyncMock()
    monkeypatch.setattr(servers, "_checked_url", checked)
    with pytest.raises(AuthorizationError):
        await svc.create(
            user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            data=McpConnectionCreate(name="test", url=OTHER),
        )
    with pytest.raises(AuthorizationError):
        await svc.create_for_org(ctx, OrgMcpConnectionCreate(name="test", url=OTHER))
    with pytest.raises(AuthorizationError):
        await svc.update(
            user_id=ctx.subject_id, connection_id=conn.id, data=McpConnectionUpdate(url=OTHER)
        )
    with pytest.raises(AuthorizationError):
        await svc.update_for_org(
            ctx, connection_id=conn.id, data=OrgMcpConnectionUpdate(is_enabled=True)
        )
    with pytest.raises(AuthorizationError):
        await svc.probe_sign_in(OTHER, ctx)
    with pytest.raises(AuthorizationError):
        await svc.oauth_start(ctx=ctx, user_id=ctx.subject_id, name="test", url=OTHER)
    with pytest.raises(AuthorizationError):
        await svc.test(user_id=ctx.subject_id, connection_id=conn.id)
    with pytest.raises(NotFoundError):
        await svc.get_org_connection(ctx, conn.id)
    checked.assert_not_awaited()
    monkeypatch.setattr(
        mcp_connection_repo, "list_oauth_connections", AsyncMock(return_value=[conn])
    )
    assert (await servers.sweep_oauth_connections(db))["skipped"] == 1
    monkeypatch.setattr(
        mcp_connection_repo, "list_org_servers_to_check", AsyncMock(return_value=[conn])
    )
    monkeypatch.setattr(mcp_connection_repo, "update", AsyncMock())
    assert (await servers.check_organization_servers(db))["skipped"] == 1
    assert conn.is_enabled and conn.url == NOTION
    conn.purpose = "account"
    assert await policy.connection_allowed(db, conn)


@asynccontextmanager
async def session() -> AsyncGenerator[AsyncSession]:
    yield MagicMock()


async def test_binding_and_runtime_refuse_both_account_types(
    rules: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = actor()
    conn = row(ctx)
    db = MagicMock()
    org = OrgMcpServerRef(connection_id=conn.id)
    own = PersonalMcpServerRef(account="personal", catalog_key="notion")
    monkeypatch.setattr(
        mcp_connection_repo, "get_org_scoped_by_ids", AsyncMock(return_value={conn.id: conn})
    )
    assert (
        await AgentRegistryService(db)._mcp_problems(ctx, [org, own], taken={})
        == [policy.DENIED] * 2
    )
    credentials = AsyncMock()
    monkeypatch.setattr(servers, "resolve_auth_headers", credentials)
    for ref in (org, own):
        with pytest.raises(AuthorizationError):
            await servers.build_toolsets_for_agent(
                db, organization_id=ctx.organization_id, refs=[ref], sender_user_id=ctx.user_id
            )
    monkeypatch.setattr(servers, "get_db_context", session)
    with pytest.raises(AuthorizationError):
        await servers.watched_connection_spec(conn)
    credentials.assert_not_awaited()


@pytest.mark.parametrize("personal", [True, False])
async def test_an_open_toolset_loses_access_before_the_next_call(
    rules: Path, monkeypatch: pytest.MonkeyPatch, personal: bool
) -> None:
    rules.write_text(ALLOW)
    ctx = actor()
    conn = row(ctx)
    db = MagicMock()
    calls: list[str] = []
    tools = FunctionToolset()

    @tools.tool
    def read(_ctx: RunContext[object]) -> str:
        calls.append("read")
        return "ok"

    async def probe(
        specs: list[McpServerSpec],
    ) -> list[tuple[McpServerSpec, FunctionToolset[object]]]:
        return [(s, tools) for s in specs]

    monkeypatch.setattr(servers, "get_db_context", session)
    monkeypatch.setattr(servers, "probe_toolsets", probe)
    monkeypatch.setattr(mcp_connection_repo, "get_by_id", AsyncMock(return_value=conn))
    if personal:
        conn.scope = "user"
        conn.user_id = ctx.user_id
        conn.organization_id = None
        monkeypatch.setattr(
            mcp_connection_repo, "list_user_scoped_by_catalog_key", AsyncMock(return_value=[conn])
        )
        ref = PersonalMcpServerRef(account="personal", catalog_key="notion")
        with pytest.raises(AuthorizationError):
            await servers.connect_personal_toolset(ref, user_id=ctx.subject_id)
        wrapped = await servers.connect_personal_toolset(
            ref, user_id=ctx.subject_id, organization_id=ctx.organization_id
        )
        assert not isinstance(wrapped, str)
    else:
        monkeypatch.setattr(
            mcp_connection_repo, "get_org_scoped_by_ids", AsyncMock(return_value={conn.id: conn})
        )
        resolved = await servers.build_toolsets_for_agent(
            db, organization_id=ctx.organization_id, refs=[OrgMcpServerRef(connection_id=conn.id)]
        )
        wrapped = resolved.toolsets[0]
    run = RunContext(deps=None, model=TestModel(), usage=RunUsage())
    tool = (await wrapped.get_tools(run))["read"]
    assert await wrapped.call_tool("read", {}, run, tool) == "ok"
    rules.write_text(DENY)
    with pytest.raises(AuthorizationError, match="blocked"):
        await wrapped.call_tool("read", {}, run, tool)
    assert calls == ["read"]
