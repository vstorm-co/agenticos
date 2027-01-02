"""The platform's MCP server, driven by a real MCP client against a real database (#2058).

Every tool is a public API call made with the caller's own token, so what is
asserted here is the join: the MCP handshake admits a key, the tools reach the
API as that key, and the key's narrowing and revocation hold through it.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx2
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.permissions import Perm
from app.db.models.agent import Agent
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.main import app
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService
from app.services.authz.types import Credential, Execution, Principal
from app.services.platform_mcp import serve_platform_mcp


def _run_context() -> RunContext[None]:
    """A real one: from Pydantic AI 2.57 a prefixed toolset copies the context it
    is handed with `dataclasses.replace`, which a `MagicMock` is not."""
    return RunContext(deps=None, model=TestModel(), usage=RunUsage())


pytestmark = pytest.mark.anyio


async def test_context_and_skill_resources_are_saved_and_bound_through_mcp(
    db: AsyncSession, served: None
) -> None:
    key, _org = await _owner_key(
        db,
        Perm.CONTEXT_VIEW,
        Perm.CONTEXT_EDIT,
        Perm.CONTEXT_CREATE,
        Perm.SKILLS_VIEW,
        Perm.SKILLS_EDIT,
        Perm.SKILLS_CREATE,
        Perm.AGENTS_VIEW,
        Perm.AGENTS_CONFIGURATION,
        Perm.AGENTS_EDIT,
        Perm.AGENTS_CREATE,
    )
    async with _connected(key) as session:
        context = _content(
            await session.call_tool(
                "create_context_file",
                {
                    "context": {
                        "name": "supplier-conventions",
                        "content": "Business days exclude weekends.",
                        "mode": "link",
                        "visibility": "private",
                    }
                },
            )
        )
        context_id = context["id"]
        listed = _content(await session.call_tool("list_context_files", {"q": "supplier"}))
        assert [row["id"] for row in listed["items"]] == [context_id]
        edited = _content(
            await session.call_tool(
                "update_context_file",
                {
                    "context_id": context_id,
                    "changes": {"description": "Working-day definitions"},
                },
            )
        )
        assert edited["content"] == context["content"] and edited["mode"] == "link"
        assert (
            _content(
                await session.call_tool("read_context_file_content", {"context_id": context_id})
            )["content"]
            == context["content"]
        )
        skill = _content(
            await session.call_tool(
                "create_skill",
                {
                    "name": "supplier-brief",
                    "description": "Prepare a supplier brief.",
                    "content": "Read the status table and flag missing evidence.",
                },
            )
        )
        resource = await session.call_tool(
            "add_skill_resource",
            {
                "skill_id": skill["id"],
                "resource": {"name": "report.md", "content": "# Blockers\n\n# Next actions"},
            },
        )
        assert not resource.is_error
        updated = _content(
            await session.call_tool(
                "update_skill",
                {
                    "skill_id": skill["id"],
                    "changes": {"content": "Read report.md for the output shape."},
                },
            )
        )
        assert updated["description"] == skill["description"]
        saved = _content(await session.call_tool("get_skill", {"skill_id": skill["id"]}))
        assert [row["name"] for row in saved["resources"]] == ["report.md"]
        agent = _content(
            await session.call_tool(
                "create_agent_draft",
                {
                    "name": "Supplier assistant",
                    "instructions": "Prepare evidence-backed briefs.",
                    "context_ids": [context_id],
                    "skill_ids": [skill["id"]],
                },
            )
        )
        assert agent.get("id") is not None
        saved_agent = _content(await session.call_tool("get_agent", {"agent_id": agent["id"]}))
        assert saved_agent["draft_spec"]["context_ids"] == [context_id]
        changed = _content(
            await session.call_tool(
                "update_agent_draft",
                {
                    "agent_id": agent["id"],
                    "description": "Supplier operations",
                },
            )
        )
        assert changed.get("id") == agent["id"]
        saved_agent = _content(await session.call_tool("get_agent", {"agent_id": agent["id"]}))
        assert saved_agent["draft_spec"]["context_ids"] == [context_id]

    other, _other_org = await _owner_key(db, Perm.CONTEXT_VIEW, Perm.SKILLS_VIEW)
    async with _connected(other) as session:
        assert (
            await session.call_tool("read_context_file_content", {"context_id": context_id})
        ).is_error
        assert (await session.call_tool("get_skill", {"skill_id": skill["id"]})).is_error
        assert (
            await session.call_tool("create_context_file", {"context": {"name": "refused"}})
        ).is_error


@pytest.fixture
async def served(db: AsyncSession) -> AsyncIterator[None]:

    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    app.dependency_overrides[deps.get_db_session] = session
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with serve_platform_mcp(app, app.state):
        yield
    app.dependency_overrides.clear()


async def _owner_key(db: AsyncSession, *scopes: Perm) -> tuple[str, Organization]:
    owner = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(owner)
    await db.flush()
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=owner.id, role="owner"))
    await db.flush()
    ctx = Principal(
        user_id=owner.id,
        organization_id=organization.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    created = await ApiKeyService(db).create(ctx, ApiKeyCreate(name="mcp", scopes=list(scopes)))
    # The token verifier opens a session of its own, so the key has to be visible
    # outside this test's transaction.
    await db.commit()
    return created.key, organization


@asynccontextmanager
async def _connected(key: str) -> AsyncIterator[ClientSession]:
    http = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {key}"},
    )
    async with (
        http,
        streamable_http_client("http://test/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


def _content(result: Any) -> dict[str, Any]:
    return json.loads(result.content[0].text)


async def test_a_key_lists_the_tools_and_creates_an_agent_draft(
    db: AsyncSession, served: None
) -> None:
    key, organization = await _owner_key(db, Perm.AGENTS_VIEW, Perm.AGENTS_EDIT, Perm.AGENTS_CREATE)

    async with _connected(key) as session:
        tools = {tool.name for tool in (await session.list_tools()).tools}
        me = _content(await session.call_tool("whoami", {}))
        created = await session.call_tool(
            "create_agent_draft", {"name": "Refunds", "instructions": "Answer refund questions."}
        )

    assert {"whoami", "create_agent_draft", "invite_member", "search_knowledge"} <= tools
    assert me["organization_id"] == str(organization.id)
    assert not created.is_error
    agents = (
        await db.execute(select(Agent).where(Agent.organization_id == organization.id))
    ).scalars()
    assert [agent.name for agent in agents] == ["Refunds"]


@pytest.mark.security
async def test_a_tool_the_key_was_not_issued_for_is_refused_with_the_reason(
    db: AsyncSession, served: None
) -> None:
    key, _organization = await _owner_key(db, Perm.AGENTS_VIEW)

    async with _connected(key) as session:
        refused = await session.call_tool(
            "create_agent_draft", {"name": "Refunds", "instructions": "Answer refund questions."}
        )

    assert refused.is_error
    assert "403" in refused.content[0].text


@pytest.mark.security
async def test_no_key_and_a_wrong_key_get_no_session(served: None) -> None:
    for headers in ({}, {"Authorization": "Bearer aos_00000000nothing"}):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test"
        ) as http:
            response = await http.post(
                "/mcp",
                headers={**headers, "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
        assert response.status_code == 401
        assert "resource_metadata" in response.headers["www-authenticate"]


async def test_the_server_answers_503_when_it_is_not_running() -> None:
    app.state.platform_mcp = None
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as http:
        response = await http.post("/mcp", json={})

    assert response.status_code == 503


async def test_an_agent_bound_to_the_platform_reaches_it_in_process_as_the_asker(
    db: AsyncSession, served: None
) -> None:
    """The AI Architect's binding: the real MCP protocol to this deployment's own
    `/mcp`, with no network, preserving draft defaults and consequential gates."""
    from pydantic_ai import Agent as PydanticAgent
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    from app.agents.mcp import NEEDS_APPROVAL
    from app.agents.spec import PlatformMcpServerRef
    from app.services.mcp_connection import build_toolsets_for_agent

    key, organization = await _owner_key(db, Perm.AGENTS_VIEW, Perm.AGENTS_EDIT, Perm.AGENTS_CREATE)
    resolved = await build_toolsets_for_agent(
        db,
        organization_id=organization.id,
        refs=[PlatformMcpServerRef(account="platform", approval="writes")],
        platform_credential=key,
    )
    [toolset] = resolved.toolsets

    def asks_whoami(messages: list[Any], _info: Any) -> ModelResponse:
        returned = [
            part
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, ToolReturnPart)
        ]
        if not returned:
            return ModelResponse(parts=[ToolCallPart("agenticos_whoami", {}, tool_call_id="w")])
        return ModelResponse(parts=[TextPart(json.dumps(returned[0].content))])

    agent = PydanticAgent(FunctionModel(asks_whoami), toolsets=[toolset])
    async with agent:
        result = await agent.run("who am I?")
        tools = await toolset.get_tools(_run_context())

    assert tools["agenticos_create_project"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert tools["agenticos_list_projects"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert tools["agenticos_get_project"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert str(organization.id) in result.output
    assert tools["agenticos_whoami"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert tools["agenticos_create_agent_draft"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert tools["agenticos_update_agent_draft"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert tools["agenticos_publish_agent"].tool_def.metadata[NEEDS_APPROVAL] is True
    assert (
        tools["agenticos_import_project_files_into_knowledge_base"].tool_def.metadata[
            NEEDS_APPROVAL
        ]
        is True
    )
    assert tools["agenticos_import_project_csv_batch"].tool_def.metadata[NEEDS_APPROVAL] is True
    assert tools["agenticos_run_agent"].tool_def.metadata[NEEDS_APPROVAL] is True
    assert tools["agenticos_list_sandbox_connections"].tool_def.metadata[NEEDS_APPROVAL] is False
    assert tools["agenticos_list_org_connections"].tool_def.metadata[NEEDS_APPROVAL] is False


@pytest.mark.security
async def test_a_platform_binding_asking_no_approval_still_holds_its_writes(
    db: AsyncSession, served: None
) -> None:
    """Review on #2062: a Builder's agent with `approval: none` ran an Admin's
    invite_member with no card - the credential is the asker's own authority."""
    from pydantic_ai import Agent as PydanticAgent
    from pydantic_ai.messages import ModelResponse
    from pydantic_ai.models.function import FunctionModel

    from app.agents.mcp import NEEDS_APPROVAL
    from app.agents.spec import PlatformMcpServerRef
    from app.services.mcp_connection import build_toolsets_for_agent

    key, organization = await _owner_key(db, Perm.AGENTS_VIEW, Perm.MEMBERS_MANAGE)
    resolved = await build_toolsets_for_agent(
        db,
        organization_id=organization.id,
        refs=[PlatformMcpServerRef(account="platform", approval="none")],
        platform_credential=key,
    )
    [toolset] = resolved.toolsets
    # Opened the way a run opens it - through the agent - as the test above does.
    agent = PydanticAgent(FunctionModel(lambda _m, _i: ModelResponse(parts=[])), toolsets=[toolset])
    async with agent:
        tools = await toolset.get_tools(_run_context())

    assert tools["agenticos_invite_member"].tool_def.metadata[NEEDS_APPROVAL] is True
    assert tools["agenticos_whoami"].tool_def.metadata[NEEDS_APPROVAL] is False


async def test_nobody_to_act_as_leaves_the_platform_out(db: AsyncSession) -> None:
    from app.agents.spec import PlatformMcpServerRef
    from app.services.mcp_connection import build_toolsets_for_agent

    resolved = await build_toolsets_for_agent(
        db,
        organization_id=uuid.uuid4(),
        refs=[PlatformMcpServerRef(account="platform", approval="writes")],
        platform_credential=None,
    )

    assert resolved.toolsets == []


@pytest.mark.parametrize(
    ("policy", "decision", "drafts_after"),
    [("default", "not_needed", 1)]
    + [
        (policy, decision, count)
        for policy in ("all", "required")
        for decision, count in (("pending", 0), ("rejected", 0), ("granted", 1))
    ],
)
@pytest.mark.security
async def test_draft_creation_honors_default_free_and_explicit_confirmation(
    db: AsyncSession, served: None, policy: str, decision: str, drafts_after: int
) -> None:
    """Drafts run by default; explicit all/required still park, refuse or audit the write."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from pydantic_ai import Agent as PydanticAgent
    from pydantic_ai import DeferredToolRequests
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    from app.agents.approval import ApprovalGranted, ApprovalPending, ApprovalRejected
    from app.agents.capabilities.approval import ApprovalGate
    from app.agents.spec import PlatformMcpServerRef
    from app.db.models.audit_log import AppAdminAuditLog as AuditLog
    from app.services.mcp_connection import build_toolsets_for_agent

    key, organization = await _owner_key(db, Perm.AGENTS_VIEW, Perm.AGENTS_EDIT, Perm.AGENTS_CREATE)
    resolved = await build_toolsets_for_agent(
        db,
        organization_id=organization.id,
        refs=[
            PlatformMcpServerRef(
                account="platform",
                approval="all" if policy == "all" else "writes",
                tool_approval={"create_agent_draft": "required"} if policy == "required" else {},
            )
        ],
        platform_credential=key,
    )
    [toolset] = resolved.toolsets
    proposed = {"name": "Refund helper", "instructions": "Answer refund questions."}

    def proposes_a_draft(messages: list[Any], _info: Any) -> ModelResponse:
        if any(
            isinstance(part, ToolReturnPart)
            for message in messages
            for part in getattr(message, "parts", [])
        ):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(
            parts=[ToolCallPart("agenticos_create_agent_draft", proposed, tool_call_id="d")]
        )

    answer = {
        "not_needed": ApprovalPending(),
        "pending": ApprovalPending(),
        "rejected": ApprovalRejected(note="not now"),
        "granted": ApprovalGranted(tool_args=proposed),
    }[decision]
    ask = AsyncMock(return_value=answer)
    deps = SimpleNamespace(
        request_approval=ask, run_id=uuid.uuid4(), acts_as_agent=False, tool_identities={}
    )
    agent = PydanticAgent(
        FunctionModel(proposes_a_draft),
        toolsets=[toolset],
        capabilities=[ApprovalGate()],
        output_type=[str, DeferredToolRequests],
    )

    async with agent:
        result = await agent.run("make me a refund helper", deps=deps)

    # Waiting ends the run with the call parked for the approval card, nothing run.
    parked = result.output.approvals if isinstance(result.output, DeferredToolRequests) else []
    assert [call.tool_name for call in parked] == (
        ["agenticos_create_agent_draft"] if decision == "pending" else []
    )

    if policy == "default":
        ask.assert_not_awaited()
    else:
        [request] = [call.args[0] for call in ask.await_args_list]
        assert request.tool_name == "agenticos_create_agent_draft"
        assert request.tool_args == proposed
    drafts = (
        (await db.execute(select(Agent).where(Agent.organization_id == organization.id)))
        .scalars()
        .all()
    )
    assert len(drafts) == drafts_after
    audited = (
        (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.organization_id == organization.id,
                    AuditLog.action == "agent.created",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(audited) == drafts_after


async def test_configured_draft_round_trips_through_mcp_and_the_public_api(
    db: AsyncSession, served: None
) -> None:
    key, _organization = await _owner_key(
        db, Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION, Perm.AGENTS_EDIT, Perm.AGENTS_CREATE
    )
    async with _connected(key) as session:
        created = await session.call_tool(
            "create_agent_draft",
            {
                "name": "Developer",
                "instructions": "Run tests.",
                "capabilities": [
                    {"id": "sandbox", "config": {"backend": "service", "include_execute": True}}
                ],
                "mcp_servers": [{"account": "personal", "catalog_key": "github"}],
            },
        )
        assert not created.is_error
        agent_id = _content(created)["id"]
        updated = await session.call_tool(
            "update_agent_draft",
            {
                "agent_id": agent_id,
                "add_capabilities": [
                    {
                        "id": "sandbox",
                        "config": {
                            "backend": "service",
                            "include_execute": True,
                            "runtime": "python",
                        },
                        "approval": "required",
                    }
                ],
            },
        )
        assert not updated.is_error
        read = await session.call_tool("get_agent", {"agent_id": agent_id})
    spec = _content(read)["draft_spec"]
    sandbox = next(binding for binding in spec["capabilities"] if binding["id"] == "sandbox")
    assert sandbox["config"] == {"backend": "service", "include_execute": True, "runtime": "python"}
    assert sandbox["approval"] == "required"
    assert spec["mcp_servers"][0]["catalog_key"] == "github"


@pytest.mark.security
@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("list_sandbox_connections", {}),
        ("list_sandbox_runtimes", {}),
        ("get_sandbox_policy", {"connection_id": "00000000-0000-4000-8000-000000000001"}),
        ("list_org_connections", {}),
    ],
)
async def test_connection_discovery_cannot_exceed_the_callers_scopes(
    db: AsyncSession, served: None, tool: str, arguments: dict[str, str]
) -> None:
    key, _organization = await _owner_key(db, Perm.AGENTS_VIEW)
    async with _connected(key) as session:
        refused = await session.call_tool(tool, arguments)
    assert refused.is_error
    assert "403" in refused.content[0].text


@pytest.mark.security
async def test_sandbox_discovery_is_scoped_to_the_callers_organization(
    db: AsyncSession, served: None
) -> None:
    from app.db.models.sandbox_connection import SandboxConnection

    key, organization = await _owner_key(db, Perm.CONNECTIONS_VIEW, Perm.MCP_MANAGE)
    _other_key, other = await _owner_key(db, Perm.CONNECTIONS_VIEW)
    foreign = SandboxConnection(
        organization_id=other.id, name="Other", kind="docker", is_default=True
    )
    db.add_all(
        [
            SandboxConnection(
                organization_id=organization.id, name="Mine", kind="docker", is_default=True
            ),
            foreign,
        ]
    )
    await db.commit()
    async with _connected(key) as session:
        listed = await session.call_tool("list_sandbox_connections", {})
        runtimes = await session.call_tool("list_sandbox_runtimes", {})
        org_connections = await session.call_tool("list_org_connections", {})
        policy = await session.call_tool("get_sandbox_policy", {"connection_id": str(foreign.id)})
    assert not listed.is_error and not runtimes.is_error
    assert [item["name"] for item in _content(listed)["items"]] == ["Mine"]
    assert _content(runtimes)["total"] > 0

    assert not org_connections.is_error
    assert _content(org_connections)["items"] == []
    assert policy.is_error and "400" in policy.content[0].text
    assert "no longer exists" in policy.content[0].text


def test_connection_discovery_does_not_publish_connection_writes() -> None:
    from app.api.public_api import public_operations

    public = public_operations(app.routes)
    prefix = "/api/v1"
    for path in (
        "/sandbox-connections",
        "/sandbox-connections/runtimes",
        "/sandbox-connections/{connection_id}/policy",
        "/mcp-connections",
    ):
        assert ("get", prefix + path) in public
    for path in (
        "/sandbox-connections",
        "/sandbox-connections/local/credential",
        "/sandbox-connections/{connection_id}",
        "/mcp-connections",
        "/mcp-connections/{connection_id}",
    ):
        for method in ("post", "patch", "delete"):
            assert (method, prefix + path) not in public


async def test_project_csv_to_table_over_mcp_keeps_bodies_out_of_tool_results(
    db: AsyncSession, served: None
) -> None:
    key, _ = await _owner_key(
        db,
        Perm.PROJECTS_VIEW,
        Perm.PROJECTS_USE,
        Perm.PROJECTS_EDIT,
        Perm.PROJECTS_CREATE,
        Perm.TABLES_CREATE,
        Perm.TABLES_VIEW,
        Perm.TABLES_EDIT,
    )
    async with _connected(key) as session:
        created = await session.call_tool("create_project", {"name": "Support", "backend": "state"})
        assert not created.is_error, created
        source = {"project_id": _content(created)["id"], "path": "inbox/export.csv"}
        written = await session.call_tool(
            "write_project_file",
            {**source, "content": '\ufeffId;Body\r\n42;"Synthetic; private\nmessage"\r\n'},
        )
        assert not written.is_error, written
        table = await session.call_tool(
            "create_virtual_table",
            {"name": "Inbox", "columns": [{"label": "Body", "type": "text"}]},
        )
        assert not table.is_error, table
        target = _content(table)
        csv = {**source, "delimiter": ";"}
        inspected = await session.call_tool("inspect_project_csv", csv)
        assert not inspected.is_error, inspected
        assert _content(inspected)["untrusted"] == {"columns": ["Id", "Body"]}
        assert "Synthetic" not in str(inspected)
        batch = {
            **csv,
            "sha256": _content(inspected)["sha256"],
            "table_id": target["id"],
            "mapping": ["external_id", target["columns"][0]["id"]],
        }
        result = await session.call_tool("import_project_csv_batch", batch)
        assert not result.is_error, result
        assert _content(result)["created"] == 1
        assert "Synthetic" not in str(result)
        replay = await session.call_tool("import_project_csv_batch", batch)
        assert not replay.is_error, replay
        assert _content(replay)["created"] == 0
        assert _content(replay)["failed"] == [{"record": 1, "code": "ALREADY_EXISTS"}]
    other, _ = await _owner_key(db, Perm.PROJECTS_VIEW)
    async with _connected(other) as session:
        assert (await session.call_tool("inspect_project_csv", csv)).is_error


async def test_projects_round_trip_through_mcp(db: AsyncSession, served: None) -> None:
    key, _organization = await _owner_key(
        db, Perm.PROJECTS_VIEW, Perm.PROJECTS_EDIT, Perm.PROJECTS_CREATE
    )
    async with _connected(key) as session:
        created = await session.call_tool(
            "create_project",
            {"name": "Research wiki", "instructions": "Read index.md; cite sources."},
        )
        assert not created.is_error
        project = _content(created)
        loaded = _content(await session.call_tool("get_project", {"project_id": project["id"]}))
        listing = _content(await session.call_tool("list_projects", {"q": "Research"}))

    assert project["visibility"] == "private"
    assert loaded["instructions"] == "Read index.md; cite sources."
    assert loaded["backend"] == "state"
    assert [item["id"] for item in listing["items"]] == [project["id"]]
    assert "instructions" not in listing["items"][0]


@pytest.mark.security
async def test_project_tools_keep_key_scopes_and_tenant_isolation(
    db: AsyncSession, served: None
) -> None:
    key, _organization = await _owner_key(
        db, Perm.PROJECTS_VIEW, Perm.PROJECTS_EDIT, Perm.PROJECTS_CREATE
    )
    async with _connected(key) as session:
        project = _content(await session.call_tool("create_project", {"name": "Private wiki"}))
    other_key, _other = await _owner_key(db, Perm.PROJECTS_VIEW)
    async with _connected(other_key) as session:
        refused = await session.call_tool("create_project", {"name": "Not allowed"})
        hidden = await session.call_tool("get_project", {"project_id": project["id"]})
        listing = _content(await session.call_tool("list_projects", {}))

    assert refused.is_error
    assert "403" in refused.content[0].text
    assert hidden.is_error and "404" in hidden.content[0].text
    assert listing["items"] == []


async def test_preparation_and_structural_check_are_one_write_and_one_read(
    db: AsyncSession, served: None
):
    key, _organization = await _owner_key(
        db,
        Perm.WORKFLOWS_CREATE,
        Perm.WORKFLOWS_EDIT,
        Perm.WORKFLOWS_VIEW,
        Perm.TABLES_CREATE,
        Perm.TABLES_EDIT,
        Perm.TABLES_VIEW,
    )
    node = str(uuid.uuid4())
    async with _connected(key) as session:
        prepared = _content(
            await session.call_tool(
                "prepare_workflow_draft",
                {
                    "preparation": {
                        "name": "Reviewed skeleton",
                        "graph": {
                            "entry_node_id": node,
                            "nodes": [
                                {
                                    "id": node,
                                    "definition_id": "trigger.manual",
                                    "definition_version": 1,
                                    "config": {},
                                    "layout": {"x": 0, "y": 0},
                                }
                            ],
                        },
                        "table_placeholder_id": str(uuid.uuid4()),
                        "table": {
                            "name": "Leads",
                            "columns": [{"label": "Contact ID", "type": "text", "nullable": False}],
                        },
                    }
                },
            )
        )
        assert "error" not in prepared
        checked = _content(
            await session.call_tool(
                "check_workflow_draft", {"workflow_id": prepared["workflow"]["id"]}
            )
        )
        assert checked["graph_valid"] is True
        assert checked["requires_live_test"] is False
        assert checked["integration_verified"] is False
        assert checked["execution_performed"] is False
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert tools["check_workflow_draft"].annotations.read_only_hint is True
        assert tools["prepare_workflow_draft"].annotations.read_only_hint is False


async def test_architect_keeps_platform_domain_errors_readable(db: AsyncSession, served: None):
    from contextlib import AsyncExitStack

    from app.agents.mcp import build_mcp_toolsets, platform_spec

    key, _organization = await _owner_key(db, Perm.AGENTS_VIEW)
    toolsets = await build_mcp_toolsets([platform_spec(key, allowed_tools=None, approval="writes")])
    async with AsyncExitStack() as stack:
        toolset = await stack.enter_async_context(toolsets[0])
        ctx = _run_context()
        tools = await toolset.get_tools(ctx)
        result = await toolset.call_tool(
            "agenticos_list_workflow_nodes", {}, ctx, tools["agenticos_list_workflow_nodes"]
        )
    assert result["error"]["status"] == 403
    assert result["error"]["code"] == "AUTHORIZATION_ERROR"


async def test_watch_chat_tools_preserve_private_consent_and_source_conversation(
    db: AsyncSession,
    served: None,
) -> None:
    from unittest.mock import AsyncMock, patch

    from app.agents.spec import AgentSpec, PersonalMcpServerRef
    from app.db.models.conversation import Conversation
    from app.db.models.mcp_connection import McpConnection
    from app.db.models.watch import Watch
    from app.services.watches import WatchService

    key, organization = await _owner_key(
        db, Perm.AGENTS_RUN, Perm.AGENTS_VIEW, Perm.PERSONAL_CONSENT
    )
    organization.proactive_watches_enabled = True
    agent = Agent(
        organization_id=organization.id,
        owner_user_id=organization.created_by_user_id,
        name="Monitor",
        slug=f"monitor-{uuid.uuid4()}",
    )
    connection = McpConnection(
        user_id=organization.created_by_user_id,
        scope="user",
        purpose="mcp",
        name="GitHub",
        catalog_key="github",
        url="https://github.example/mcp",
        is_enabled=True,
    )
    db.add_all([agent, connection])
    await db.flush()
    conversation = Conversation(
        organization_id=organization.id, user_id=organization.created_by_user_id
    )
    db.add(conversation)
    await db.flush()
    ctx = Principal(
        user_id=organization.created_by_user_id,
        organization_id=organization.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    private_key = await ApiKeyService(db).issue_for_run(
        ctx, agent_id=agent.id, conversation_id=conversation.id
    )
    assert private_key is not None
    ordinary_key = await ApiKeyService(db).create(
        ctx,
        ApiKeyCreate(
            name="ordinary",
            scopes=[Perm.AGENTS_RUN.value, Perm.AGENTS_VIEW.value, Perm.RUNS_VIEW.value],
        ),
    )
    await db.commit()
    args = {
        "agent_id": str(agent.id),
        "connection_id": str(connection.id),
        "title": "Reviews",
        "instructions": "Reviews waiting on me",
        "every_minutes": 60,
    }
    async with _connected(key) as session:
        listed = await session.call_tool("list_watches", {})
        assert not listed.is_error and _content(listed)["total"] == 0
    with patch.object(
        WatchService,
        "_selected_spec",
        new=AsyncMock(
            return_value=AgentSpec(
                name="Monitor",
                mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="github")],
            )
        ),
    ):
        async with _connected(ordinary_key.key) as session:
            refused = await session.call_tool("create_watch", args)
        assert refused.is_error
        async with _connected(key) as session:
            own_key_watch = await session.call_tool("create_watch", {**args, "title": "My key"})
        assert not own_key_watch.is_error, own_key_watch
        own_saved = await db.get(Watch, uuid.UUID(_content(own_key_watch)["id"]))
        assert own_saved is not None and own_saved.source_conversation_id is not None
        own_source = await db.get(Conversation, own_saved.source_conversation_id)
        assert own_source is not None and own_source.id != conversation.id
        assert own_source.user_id == organization.created_by_user_id
        assert own_source.organization_id == organization.id
        async with _connected(private_key) as session:
            created = await session.call_tool("create_watch", args)
    assert not created.is_error, created
    saved = await db.get(Watch, uuid.UUID(_content(created)["id"]))
    assert saved is not None
    assert saved.agent_id == agent.id and saved.source_conversation_id == conversation.id
    assert saved.approved_sources["connection_id"] == str(connection.id)


async def test_private_chat_mcp_lists_and_resolves_only_its_own_inbox_cases(
    db: AsyncSession, served: None
):
    from app.db.models.agent import Agent
    from app.db.models.conversation import Conversation
    from app.db.models.outcome import Outcome
    from app.db.models.suggestion import Suggestion
    from app.services.api_key import ApiKeyService
    from app.services.authz.types import Principal

    ordinary_key, organization = await _owner_key(db, Perm.AGENTS_RUN)
    owner = organization.created_by_user_id
    agent = Agent(
        organization_id=organization.id,
        owner_user_id=owner,
        name="Assistant",
        slug=f"assistant-{uuid.uuid4()}",
    )
    chats = [Conversation(organization_id=organization.id, user_id=owner) for _ in range(2)]
    db.add_all([agent, *chats])
    await db.flush()
    cases = [
        Outcome(
            organization_id=organization.id,
            user_id=owner,
            kind="finding",
            dedupe_key=f"draft-{uuid.uuid4()}",
            summary="Draft awaiting review",
            source_conversation_id=chat.id,
        )
        for chat in chats
    ]
    db.add_all(cases)
    await db.flush()
    finding = Suggestion(
        organization_id=organization.id,
        user_id=owner,
        kind="finding",
        title="Draft",
        dedupe_key=f"source-{uuid.uuid4()}",
        outcome_id=cases[0].id,
        payload={
            "source_item_id": "mail-thread",
            "revision": "mail-1",
            "url": "https://mail.example/thread",
        },
    )
    db.add(finding)
    await db.flush()
    ctx = Principal(
        user_id=owner,
        organization_id=organization.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    private_key = await ApiKeyService(db).issue_for_run(
        ctx, agent_id=agent.id, conversation_id=chats[0].id
    )
    assert private_key is not None
    group = Conversation(organization_id=organization.id, user_id=None)
    db.add(group)
    await db.flush()
    group_key = await ApiKeyService(db).issue_for_run(
        ctx, agent_id=agent.id, conversation_id=group.id
    )
    assert group_key is not None
    await db.commit()
    async with _connected(group_key) as session:
        refused = await session.call_tool("list_inbox_cases", {})
        assert refused.is_error
    async with _connected(ordinary_key) as session:
        refused = await session.call_tool("list_inbox_cases", {})
        assert refused.is_error
    async with _connected(private_key) as session:
        listed = await session.call_tool("list_inbox_cases", {})
        assert not listed.is_error
        assert [item["id"] for item in _content(listed)["items"]] == [str(cases[0].id)]
        assert _content(listed)["items"][0]["source"] == {
            "item_id": "mail-thread",
            "revision": "mail-1",
            "url": "https://mail.example/thread",
        }
        other_chat = await session.call_tool(
            "list_inbox_cases", {"conversation_id": str(chats[1].id)}
        )
        assert other_chat.is_error
        other_case = await session.call_tool(
            "settle_inbox_case", {"outcome_id": str(cases[1].id), "action": "resolve"}
        )
        assert other_case.is_error
        settled = await session.call_tool(
            "settle_inbox_case", {"outcome_id": str(cases[0].id), "action": "resolve"}
        )
        assert not settled.is_error and _content(settled)["status"] == "resolved"
    await db.refresh(cases[0])
    await db.refresh(cases[1])
    assert cases[0].settled_via == "chat"
    assert cases[1].status == "open"


async def test_tasks_mcp_reuses_scope_tables_and_updates_the_same_record(
    db: AsyncSession, served: None
):
    key, organization = await _owner_key(db, Perm.TABLES_VIEW, Perm.TABLES_EDIT, Perm.TABLES_CREATE)
    await db.commit()
    async with _connected(key) as session:
        first = await session.call_tool(
            "create_task",
            {"task": {"title": "Prepare the monthly summary", "external_id": "monthly-summary"}},
        )
        assert not first.is_error, first
        task = _content(first)
        replay = await session.call_tool(
            "create_task",
            {"task": {"title": "Prepare the monthly summary", "external_id": "monthly-summary"}},
        )
        assert not replay.is_error and _content(replay)["id"] == task["id"]
        boards = await session.call_tool("list_task_boards", {})
        assert not boards.is_error and len(_content(boards)["items"]) == 1
        listed = await session.call_tool("list_tasks", {"table_id": task["table_id"]})
        assert not listed.is_error and _content(listed)["items"][0]["id"] == task["id"]
        fields = {
            name: task[name]
            for name in (
                "title",
                "description",
                "assignee_user_id",
                "assignee_agent_id",
                "start_at",
                "due_at",
            )
        }
        updated = await session.call_tool(
            "update_task",
            {
                "task_id": task["id"],
                "task": {**fields, "status": "done", "expected_revision": task["revision"]},
            },
        )
        assert not updated.is_error and _content(updated)["status"] == "done"
        stale = await session.call_tool(
            "update_task",
            {
                "task_id": task["id"],
                "task": {**fields, "status": "cancelled", "expected_revision": task["revision"]},
            },
        )
        assert stale.is_error and "409" in str(stale.content)
        foreign_scope = await session.call_tool(
            "ensure_task_board", {"scope": "private", "scope_id": str(uuid.uuid4())}
        )
        assert foreign_scope.is_error


@pytest.mark.security
async def test_mcp_never_reads_refused_turns_quotes_or_conversation_titles(
    db: AsyncSession, served: None
) -> None:
    from app.db.models.conversation import Conversation, Message

    key, org = await _owner_key(db, Perm.RUNS_VIEW)
    chat = Conversation(
        id=uuid.uuid4(),
        user_id=org.created_by_user_id,
        organization_id=org.id,
        title="XYZZY classified",
    )
    clean = Conversation(
        id=uuid.uuid4(), user_id=org.created_by_user_id, organization_id=org.id, title="Safe chat"
    )
    db.add_all([chat, clean])
    await db.flush()
    refused = Message(
        id=uuid.uuid4(),
        conversation_id=chat.id,
        role="user",
        content="XYZZY refused",
        guardrail_refused=True,
    )
    db.add(refused)
    await db.flush()
    approved = Message(
        id=uuid.uuid4(),
        conversation_id=chat.id,
        role="user",
        content="approved request",
        reply_to_message_id=refused.id,
    )
    db.add(approved)
    await db.commit()
    from app.agents.spec import AgentSpec, CapabilityBindingSpec
    from app.services.mentions import MentionService

    offers = await MentionService(db)._conversations(
        Principal(
            user_id=org.created_by_user_id,
            organization_id=org.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        AgentSpec(
            name="Reader",
            model_profile_id=uuid.uuid4(),
            capabilities=[CapabilityBindingSpec(id="conversation_search")],
        ),
    )
    assert [offer.id for offer in offers] == [str(clean.id)]
    assert "XYZZY" not in str(offers)
    async with _connected(key) as session:
        listing = _content(await session.call_tool("list_conversations", {}))
        assert listing["total"] == 1
        assert [item["id"] for item in listing["items"]] == [str(clean.id)]
        transcript = _content(
            await session.call_tool("read_conversation", {"conversation_id": str(chat.id)})
        )
        assert transcript["total"] == 1
        assert [item["untrusted"]["content"] for item in transcript["items"]] == [
            "approved request"
        ]
        assert transcript["items"][0]["reply_to"] is None
        assert "XYZZY" not in json.dumps([listing, transcript])
        empty = _content(
            await session.call_tool("read_conversation", {"conversation_id": str(clean.id)})
        )
        assert empty["items"] == [] and empty["total"] == 0
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {key}"},
    ) as client:
        original = await client.get(f"/api/v1/conversations/{chat.id}/transcript")
        assert original.status_code == 200
        assert "XYZZY refused" in original.text


@pytest.mark.security
async def test_connection_discovery_is_compact_and_targeted_contracts_remain_tenant_scoped(
    db: AsyncSession, served: None
) -> None:
    from app.db.models.mcp_connection import McpConnection

    key, organization = await _owner_key(db, Perm.MCP_MANAGE, Perm.AGENTS_VIEW)
    _foreign_key, foreign_org = await _owner_key(db, Perm.MCP_MANAGE)
    connection = McpConnection(
        scope="org",
        purpose="mcp",
        organization_id=organization.id,
        created_by_user_id=organization.created_by_user_id,
        name="crm",
        url="https://crm.example/mcp",
        is_enabled=True,
        last_tools=[
            {
                "name": f"lookup_{i}",
                "description": "Read a record",
                "read_only_hint": True,
                "input_schema": {"type": "object", "description": "x" * 5000},
            }
            for i in range(190)
        ],
    )
    foreign = McpConnection(
        scope="org",
        purpose="mcp",
        organization_id=foreign_org.id,
        created_by_user_id=foreign_org.created_by_user_id,
        name="foreign",
        url="https://private.example/mcp",
        is_enabled=True,
    )
    db.add_all([connection, foreign])
    await db.commit()
    async with _connected(key) as session:
        listing = await session.call_tool("list_org_connections", {})
        assert not listing.is_error, listing
        page = _content(listing)
        assert len(json.dumps(page)) < 2000
        assert page["total"] == 1 and page["items"][0]["tool_count"] == 190
        tools = await session.call_tool(
            "list_mcp_connection_tools",
            {
                "connection_id": str(connection.id),
                "q": "lookup_189",
            },
        )
        assert not tools.is_error, tools
        assert _content(tools)["items"][0]["read_only_hint"] is True
        detail = await session.call_tool(
            "get_mcp_connection_tool",
            {
                "connection_id": str(connection.id),
                "tool_name": "lookup_189",
            },
        )
        assert not detail.is_error, detail
        assert _content(detail)["tool"]["input_schema"]["description"] == "x" * 5000
        refused = await session.call_tool(
            "get_mcp_connection_tool",
            {
                "connection_id": str(foreign.id),
                "tool_name": "lookup_0",
            },
        )
        assert refused.is_error and "private.example" not in str(refused)
        capabilities = _content(await session.call_tool("list_capabilities", {"q": "clock"}))
        assert capabilities["total"] >= 1
        assert "config_schema" not in capabilities["items"][0]
        contract = await session.call_tool("get_capability", {"capability_id": "clock"})
        assert not contract.is_error, contract
        assert isinstance(_content(contract)["config_schema"], dict)


async def test_platform_initialization_outliving_remote_connect_deadline_still_lists_tools(
    db: AsyncSession,
    served: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agents.mcp import CONNECT_TIMEOUT_SECS
    from app.agents.spec import PlatformMcpServerRef
    from app.services.mcp_connection import build_toolsets_for_agent
    from app.services.platform_mcp._oauth import PlatformAccessToken, PlatformOAuthProvider

    key, organization = await _owner_key(db, Perm.AGENTS_VIEW)
    original = PlatformOAuthProvider.load_access_token
    first = True

    async def cold_auth(self: PlatformOAuthProvider, token: str) -> PlatformAccessToken | None:
        nonlocal first
        if first:
            first = False
            await asyncio.sleep(CONNECT_TIMEOUT_SECS + 0.1)
        return await original(self, token)

    monkeypatch.setattr(PlatformOAuthProvider, "load_access_token", cold_auth)
    resolved = await build_toolsets_for_agent(
        db,
        organization_id=organization.id,
        refs=[PlatformMcpServerRef(account="platform", approval="writes")],
        platform_credential=key,
    )
    [toolset] = resolved.toolsets
    async with toolset:
        tools = await toolset.get_tools(_run_context())
    assert "agenticos_whoami" in tools
    assert not first


async def _oauth_owner_key(
    db: AsyncSession, *scopes: Perm, deployment_admin: bool = False
) -> tuple[str, Organization]:
    from datetime import UTC, datetime, timedelta

    from app.db.models.oauth import OAuthClient, OAuthGrant

    _plain, org = await _owner_key(db, *scopes)
    issued_scopes = [scope.value for scope in scopes]
    if deployment_admin:
        from app.core.permissions import DEPLOYMENT_ADMIN_SCOPE

        owner = await db.get(User, org.created_by_user_id)
        assert owner is not None
        owner.is_app_admin = True
        issued_scopes.append(DEPLOYMENT_ADMIN_SCOPE)
    client_id = uuid.uuid4().hex
    db.add(OAuthClient(client_id=client_id, info={"client_name": "Lifecycle test"}))
    await db.flush()
    grant = OAuthGrant(
        client_id=client_id,
        user_id=org.created_by_user_id,
        organization_id=org.id,
        scopes=issued_scopes,
    )
    db.add(grant)
    await db.flush()
    token = await ApiKeyService(db).issue_for_grant(
        grant_id=grant.id,
        organization_id=org.id,
        user_id=org.created_by_user_id,
        client_name="Lifecycle test",
        scopes=issued_scopes,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    await db.commit()
    return token, org


@pytest.mark.security
async def test_oauth_can_create_and_read_a_dataset_through_mcp(
    db: AsyncSession, served: None
) -> None:
    key, org = await _oauth_owner_key(
        db, Perm.DATASETS_VIEW, Perm.DATASETS_EDIT, Perm.DATASETS_CREATE
    )
    async with _connected(key) as session:
        context = _content(await session.call_tool("get_platform_context", {}))
        assert context["authentication"] == "mcp"
        assert context["organization_id"] == str(org.id)
        assert context["granted_scopes"] == ["datasets:create", "datasets:edit", "datasets:view"]
        assert context["mcp_contract_version"] == 2
        created = _content(
            await session.call_tool(
                "create_dataset", {"dataset": {"name": "MCP test", "visibility": "private"}}
            )
        )
        case = await session.call_tool(
            "add_dataset_case",
            {
                "dataset_id": created["id"],
                "case": {"input": "Refund?", "checks": [{"type": "contains", "value": "14"}]},
            },
        )
        assert not case.is_error
        cases = _content(
            await session.call_tool("list_dataset_cases", {"dataset_id": created["id"]})
        )
        assert cases["total"] == 1 and "input" not in cases["items"][0]
        assert cases["items"][0]["input_preview"] == "Refund?"
        body = _content(
            await session.call_tool(
                "read_dataset_case_field",
                {
                    "dataset_id": created["id"],
                    "case_id": cases["items"][0]["case_id"],
                    "field": "input",
                },
            )
        )
        assert body["content"] == "Refund?"
    other, _ = await _oauth_owner_key(
        db, Perm.DATASETS_VIEW, Perm.DATASETS_EDIT, Perm.DATASETS_CREATE
    )
    async with _connected(other) as session:
        assert (await session.call_tool("get_dataset", {"dataset_id": created["id"]})).is_error
        assert (
            await session.call_tool(
                "add_dataset_case",
                {
                    "dataset_id": created["id"],
                    "case": {"input": "Other?", "reference_answer": "No"},
                },
            )
        ).is_error


@pytest.mark.security
async def test_an_ordinary_key_cannot_use_new_assistant_routes(
    db: AsyncSession, served: None
) -> None:
    key, _ = await _owner_key(
        db,
        Perm.DATASETS_VIEW,
        Perm.DATASETS_EDIT,
        Perm.DATASETS_CREATE,
        Perm.SECRETS_VIEW,
        Perm.CONNECTIONS_MANAGE,
    )
    async with _connected(key) as session:
        for name, arguments in [
            ("create_dataset", {"dataset": {"name": "Refused"}}),
            ("list_secret_references", {}),
            ("list_model_providers", {}),
        ]:
            result = await session.call_tool(name, arguments)
            assert result.is_error and "API keys are not accepted" in result.content[0].text


@pytest.mark.security
async def test_vault_reference_discovery_never_returns_a_hint_or_foreign_key(
    db: AsyncSession, served: None
) -> None:
    from pydantic import SecretStr

    from app.core.secret_kinds import ApiKeySecret
    from app.services.organization_secret import OrganizationSecretService

    key, org = await _oauth_owner_key(db, Perm.SECRETS_VIEW)
    _other, other_org = await _oauth_owner_key(db, Perm.SECRETS_VIEW)
    for current in [org, other_org]:
        ctx = Principal(
            user_id=current.created_by_user_id,
            organization_id=current.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        await OrganizationSecretService(db).create(
            ctx,
            name="Provider key",
            purpose="anthropic",
            value=ApiKeySecret(api_key=SecretStr("test-never-expose-hint9876")),
        )
    await db.commit()
    async with _connected(key) as session:
        result = _content(await session.call_tool("list_secret_references", {}))
    assert result["total"] == 1
    assert set(result["items"][0]) == {"id", "name", "kind", "purpose"}
    assert "9876" not in json.dumps(result)


@pytest.mark.security
async def test_oauth_scope_narrowing_still_refuses_dataset_creation(
    db: AsyncSession, served: None
) -> None:
    key, _ = await _oauth_owner_key(db, Perm.DATASETS_VIEW)
    async with _connected(key) as session:
        result = await session.call_tool("create_dataset", {"dataset": {"name": "Refused"}})
    assert result.is_error and "403" in result.content[0].text


async def test_mcp_can_pin_staging_promote_and_roll_back_without_republishing(
    db: AsyncSession, served: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock

    from app.services import model_profile

    monkeypatch.setattr(
        model_profile, "validate_endpoint_url", AsyncMock(return_value="https://model.example/v1")
    )
    key, _ = await _oauth_owner_key(
        db,
        Perm.AGENTS_VIEW,
        Perm.AGENTS_CONFIGURATION,
        Perm.AGENTS_EDIT,
        Perm.AGENTS_CREATE,
        Perm.AGENTS_PUBLISH,
        Perm.MODELS_MANAGE,
    )
    async with _connected(key) as session:
        profile = _content(
            await session.call_tool(
                "create_model_profile",
                {
                    "profile": {
                        "label": "Local test model",
                        "provider": "ollama",
                        "model": "test",
                        "base_url": "https://model.example/v1",
                    }
                },
            )
        )
        assert "error" not in profile
        agent = _content(
            await session.call_tool(
                "create_agent_draft",
                {
                    "name": "Versioned",
                    "instructions": "First policy",
                    "model_profile_id": profile["id"],
                },
            )
        )
        published = _content(await session.call_tool("publish_agent", {"agent_id": agent["id"]}))
        assert "error" not in published
        versions = _content(
            await session.call_tool("list_agent_versions", {"agent_id": agent["id"]})
        )
        first = versions["items"][0]["id"]
        environments = _content(
            await session.call_tool("list_agent_environments", {"agent_id": agent["id"]})
        )
        production = environments["items"][0]["id"]
        pinned = await session.call_tool(
            "update_agent_environment",
            {
                "agent_id": agent["id"],
                "environment_id": production,
                "changes": {"tracks_latest": False},
            },
        )
        assert not pinned.is_error
        staging = _content(
            await session.call_tool(
                "create_agent_environment",
                {"agent_id": agent["id"], "environment": {"name": "staging", "version_id": first}},
            )
        )
        await session.call_tool(
            "update_agent_draft", {"agent_id": agent["id"], "instructions": "Second policy"}
        )
        assert not (await session.call_tool("publish_agent", {"agent_id": agent["id"]})).is_error
        versions = _content(
            await session.call_tool("list_agent_versions", {"agent_id": agent["id"]})
        )
        second = versions["items"][0]["id"]
        frozen = _content(
            await session.call_tool(
                "get_agent_version", {"agent_id": agent["id"], "version_id": first}
            )
        )
        assert frozen["spec"]["instructions"] == "First policy"
        environments = _content(
            await session.call_tool("list_agent_environments", {"agent_id": agent["id"]})
        )
        assert (
            next(item for item in environments["items"] if item["id"] == production)["version_id"]
            == first
        )
        assert not (
            await session.call_tool(
                "update_agent_environment",
                {
                    "agent_id": agent["id"],
                    "environment_id": staging["id"],
                    "changes": {"version_id": second},
                },
            )
        ).is_error
        gate = _content(
            await session.call_tool(
                "get_promotion_gate",
                {"agent_id": agent["id"], "environment_id": production, "version_id": second},
            )
        )
        assert gate["passing"] is True
        for target in [second, first]:
            result = _content(
                await session.call_tool(
                    "update_agent_environment",
                    {
                        "agent_id": agent["id"],
                        "environment_id": production,
                        "changes": {"version_id": target},
                    },
                )
            )
            assert result["version_id"] == target


async def test_solution_plan_install_and_retry_cross_the_real_mcp_boundary(
    db: AsyncSession, served: None
) -> None:
    key, _ = await _oauth_owner_key(
        db,
        Perm.AGENTS_VIEW,
        Perm.AGENTS_EDIT,
        Perm.AGENTS_CREATE,
        Perm.CONTEXT_EDIT,
        Perm.CONTEXT_CREATE,
        Perm.CONTEXT_VIEW,
    )
    manifest = {
        "name": "trial",
        "contexts": [
            {"key": "policy", "data": {"name": "Trial policy", "content": "Use verified sources."}}
        ],
    }
    async with _connected(key) as session:
        plan = _content(await session.call_tool("plan_solution", {"manifest": manifest}))
        assert plan["publishes"] is False and plan["executes"] is False
        arguments = {
            "installation": {
                "installation_key": "trial",
                "manifest": manifest,
                "expected_manifest_hash": plan["manifest_hash"],
            }
        }
        first = _content(await session.call_tool("install_solution", arguments))
        again = _content(await session.call_tool("install_solution", arguments))
        assert again["replayed"] and first["resources"] == again["resources"]
        context = _content(
            await session.call_tool(
                "read_context_file_content", {"context_id": first["resources"]["policy"]["id"]}
            )
        )
        assert context["content"] == "Use verified sources."


@pytest.mark.security
async def test_large_dataset_cases_have_receipts_windowed_fields_and_live_read_authorization(
    db: AsyncSession, served: None
) -> None:
    key, _org = await _oauth_owner_key(
        db, Perm.DATASETS_EDIT, Perm.DATASETS_CREATE, Perm.DATASETS_VIEW
    )
    async with _connected(key) as session:
        dataset = _content(
            await session.call_tool("create_dataset", {"dataset": {"name": "Large regression"}})
        )
        result = await session.call_tool(
            "add_dataset_case",
            {
                "dataset_id": dataset["id"],
                "case": {
                    "input": "x" * 32000,
                    "reference_answer": "y" * 32000,
                    "counter_example": "z" * 32000,
                },
            },
        )
        assert not result.is_error
        receipt = _content(result)
        assert "input" not in receipt and receipt["case_id"]
        page = _content(
            await session.call_tool("list_dataset_cases", {"dataset_id": dataset["id"], "limit": 1})
        )
        assert page["total"] == 1 and "input" not in page["items"][0]
        args = {
            "dataset_id": dataset["id"],
            "case_id": receipt["case_id"],
            "field": "input",
            "chars": 1000,
        }
        first = _content(await session.call_tool("read_dataset_case_field", args))
        assert first["content"] == "x" * 1000 and first["next_offset"] == 1000
        second = _content(
            await session.call_tool(
                "read_dataset_case_field",
                {**args, "offset": 1000, "expected_hash": first["value_hash"]},
            )
        )
        assert second["content"] == "x" * 1000
        full = await session.call_tool(
            "get_dataset_case", {"dataset_id": dataset["id"], "case_id": receipt["case_id"]}
        )
        assert _content(full)["read_tool"] == "read_platform_details"
        fragment = _content(
            await session.call_tool(
                "read_platform_details",
                {
                    "continuation": _content(full)["continuation"],
                    "pointer": "/reference_answer",
                    "chars": 1000,
                },
            )
        )
        assert fragment["content"] == "y" * 1000
        denied_write = await session.call_tool(
            "read_platform_details", {"tool_name": "add_dataset_case", "arguments": {}}
        )
        assert denied_write.is_error
    foreign, _ = await _oauth_owner_key(db, Perm.DATASETS_VIEW)
    no_scope, _ = await _oauth_owner_key(db, Perm.AGENTS_VIEW)
    for token in (foreign, no_scope):
        async with _connected(token) as session:
            denied = await session.call_tool(
                "read_platform_details",
                {
                    "continuation": _content(full)["continuation"],
                    "pointer": "/input",
                },
            )
            assert denied.is_error


async def test_mcp_installs_a_prepared_review_without_resending_its_manifest(
    db: AsyncSession, served: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.clients.redis import RedisClient

    key, _ = await _oauth_owner_key(
        db,
        Perm.AGENTS_EDIT,
        Perm.AGENTS_CREATE,
        Perm.AGENTS_VIEW,
        Perm.CONTEXT_EDIT,
        Perm.CONTEXT_CREATE,
        Perm.CONTEXT_VIEW,
    )
    cache = MagicMock(spec=RedisClient)
    stored: dict[str, str] = {}

    async def set_value(key: str, value: str, ttl: int | None = None, nx: bool = False) -> bool:
        stored[key] = value
        return True

    cache.set = AsyncMock(side_effect=set_value)
    cache.get = AsyncMock(side_effect=stored.get)
    monkeypatch.setitem(app.dependency_overrides, deps.get_redis, lambda: cache)
    manifest = {
        "name": "reviewed-install",
        "contexts": [
            {"key": "policy", "data": {"name": "Reviewed policy", "content": "policy" * 10000}}
        ],
    }
    async with _connected(key) as session:
        reviewed = _content(await session.call_tool("prepare_solution", {"manifest": manifest}))
        args = {
            "installation": {
                "plan_id": reviewed["plan_id"],
                "installation_key": "reviewed-install",
                "expected_manifest_hash": reviewed["manifest_hash"],
            }
        }
        installed = _content(await session.call_tool("install_solution", args))
        assert not installed["replayed"] and "policy" in installed["resources"]
        replay = _content(await session.call_tool("install_solution", args))
        assert replay["replayed"] and replay["resources"] == installed["resources"]
        history = _content(
            await session.call_tool(
                "get_solution_installation", {"installation_key": "reviewed-install"}
            )
        )
        assert history["resources"] == installed["resources"]


@pytest.mark.security
async def test_mcp_preferences_persist_only_for_the_caller(db: AsyncSession, served: None) -> None:
    key, org = await _owner_key(db, Perm.AGENTS_RUN)
    other_key, other_org = await _owner_key(db, Perm.AGENTS_RUN)
    narrow_key, _ = await _owner_key(db, Perm.AGENTS_VIEW)
    async with _connected(key) as session:
        assert _content(await session.call_tool("get_my_preferences", {})) == {
            "theme": None,
            "look": None,
            "locale": None,
        }
        updated = _content(
            await session.call_tool(
                "set_my_preferences", {"theme": "dark", "look": "glass", "locale": "pl"}
            )
        )
        assert updated == {"theme": "dark", "look": "glass", "locale": "pl"}
        updated = _content(await session.call_tool("set_my_preferences", {"theme": "system"}))
        assert updated == {"theme": "system", "look": "glass", "locale": "pl"}
        assert (await session.call_tool("set_my_preferences", {"look": "unavailable"})).is_error
    async with _connected(other_key) as session:
        assert _content(await session.call_tool("get_my_preferences", {})) == {
            "theme": None,
            "look": None,
            "locale": None,
        }
    async with _connected(narrow_key) as session:
        assert (await session.call_tool("set_my_preferences", {"theme": "light"})).is_error
        assert (await session.call_tool("get_my_preferences", {})).is_error
    await db.refresh(org)
    user = await db.get(User, org.created_by_user_id)
    other = await db.get(User, other_org.created_by_user_id)
    assert user is not None and (user.theme, user.look, user.locale) == ("system", "glass", "pl")
    assert other is not None and other.theme is None and other.look is None


@pytest.mark.security
async def test_mcp_administration_keeps_global_and_organization_authority_separate(
    db: AsyncSession, served: None
) -> None:
    org_key, org = await _oauth_owner_key(db, Perm.ORG_SETTINGS)
    global_key, _ = await _oauth_owner_key(db, Perm.ORG_SETTINGS, deployment_admin=True)
    foreign_key, foreign_org = await _oauth_owner_key(db, Perm.ORG_SETTINGS)
    async with _connected(org_key) as session:
        changed = _content(
            await session.call_tool(
                "change_organization",
                {
                    "action_id": "organization.settings.update",
                    "parameters": {"org_id": str(org.id)},
                    "changes": {"name": "Managed through MCP"},
                },
            )
        )
        assert changed["result"]["name"] == "Managed through MCP"
        await db.commit()
        global_refused = await session.call_tool(
            "change_deployment",
            {"action_id": "deployment.settings.update", "changes": {"app_name": "Must not change"}},
        )
        assert global_refused.is_error
        budget_refused = await session.call_tool(
            "change_organization",
            {
                "action_id": "organization.settings.update",
                "parameters": {"org_id": str(org.id)},
                "changes": {"monthly_budget_usd": "1"},
            },
        )
        assert budget_refused.is_error
        foreign_refused = await session.call_tool(
            "change_organization",
            {
                "action_id": "organization.settings.update",
                "parameters": {"org_id": str(foreign_org.id)},
                "changes": {"name": "Must not cross tenants"},
            },
        )
        assert foreign_refused.is_error
    async with _connected(global_key) as session:
        context = _content(await session.call_tool("get_platform_context", {}))
        assert context["deployment_admin"] and "deployment:admin" in context["granted_scopes"]
        changed = _content(
            await session.call_tool(
                "change_deployment",
                {
                    "action_id": "deployment.settings.update",
                    "changes": {"app_name": "MCP-managed installation"},
                },
            )
        )
        assert changed["result"]["app_name"] == "MCP-managed installation"
        await db.commit()
        settings = _content(
            await session.call_tool(
                "read_administration", {"action_id": "deployment.settings.read"}
            )
        )
        assert settings["app_name"] == "MCP-managed installation"
    async with _connected(foreign_key) as session:
        assert (
            await session.call_tool(
                "read_administration", {"action_id": "deployment.settings.read"}
            )
        ).is_error
    await db.refresh(foreign_org)
    assert foreign_org.name == "Acme"


@pytest.mark.security
async def test_mcp_configuration_reads_do_not_install_assistants_or_system_profiles(
    db: AsyncSession, served: None
) -> None:
    from sqlalchemy import func

    from app.db.models.organization_assistant import OrganizationAssistant
    from app.db.models.system_agent_profile import SystemAgentProfile

    key, org = await _oauth_owner_key(db, Perm.ORG_SETTINGS, Perm.BUDGETS_MANAGE)
    async with _connected(key) as session:
        before_agents = await db.scalar(
            select(func.count()).select_from(Agent).where(Agent.organization_id == org.id)
        )
        configuration = _content(
            await session.call_tool(
                "read_administration", {"action_id": "organization.assistant.read"}
            )
        )
        assert configuration["installed"] is False
        roles = _content(
            await session.call_tool(
                "read_administration", {"action_id": "organization.system_agents.read"}
            )
        )
        assert roles["total"] == 2
        assert await db.get(OrganizationAssistant, org.id) is None
        assert (
            await db.scalar(
                select(func.count())
                .select_from(SystemAgentProfile)
                .where(SystemAgentProfile.organization_id == org.id)
            )
            == 0
        )
        assert (
            await db.scalar(
                select(func.count()).select_from(Agent).where(Agent.organization_id == org.id)
            )
            == before_agents
        )
        saved = _content(
            await session.call_tool(
                "change_organization",
                {
                    "action_id": "organization.system_agents.update",
                    "parameters": {"role": "memory_maintenance"},
                    "changes": {"enabled": False, "monthly_budget_usd": "2"},
                },
            )
        )
        assert saved["result"]["enabled"] is False
        await db.commit()
        assert (
            await db.scalar(
                select(func.count())
                .select_from(SystemAgentProfile)
                .where(SystemAgentProfile.organization_id == org.id)
            )
            == 1
        )


@pytest.mark.security
async def test_global_mcp_can_reopen_maintenance_without_opening_ordinary_operations(
    db: AsyncSession, served: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import maintenance

    global_key, _ = await _oauth_owner_key(db, Perm.ORG_SETTINGS, deployment_admin=True)
    org_key, org = await _oauth_owner_key(db, Perm.ORG_SETTINGS)
    monkeypatch.setattr(maintenance, "_verdict", AsyncMock(return_value=(True, "Maintenance")))
    async with _connected(global_key) as session:
        changed = _content(
            await session.call_tool(
                "change_deployment",
                {"action_id": "deployment.settings.update", "changes": {"maintenance_mode": False}},
            )
        )
        assert changed["result"]["maintenance_mode"] is False
        await db.commit()
    async with _connected(org_key) as session:
        refused = await session.call_tool(
            "change_organization",
            {
                "action_id": "organization.settings.update",
                "parameters": {"org_id": str(org.id)},
                "changes": {"name": "Still blocked"},
            },
        )
        assert refused.is_error
    await db.refresh(org)
    assert org.name == "Acme"


@pytest.mark.security
async def test_an_agent_schedules_itself_without_naming_itself_and_a_key_cannot(
    db: AsyncSession, served: None
) -> None:
    from app.agents.spec import AgentSpec
    from app.db.models.agent import AgentVersion
    from app.db.models.agent_trigger import AgentTrigger

    key, organization = await _owner_key(db, Perm.AGENTS_RUN, Perm.AGENTS_VIEW)
    agent = Agent(
        organization_id=organization.id,
        owner_user_id=organization.created_by_user_id,
        name="Reporter",
        slug=f"reporter-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name="Reporter").model_dump(mode="json"),
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=organization.id,
        version=1,
        spec=AgentSpec(name="Reporter").model_dump(mode="json"),
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    ctx = Principal(
        user_id=organization.created_by_user_id,
        organization_id=organization.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    run_key = await ApiKeyService(db).issue_for_run(ctx, agent_id=agent.id)
    assert run_key is not None
    await db.commit()
    args = {"prompt": "Report", "every_minutes": 60, "runs_as_me": False}

    async with _connected(key) as session:
        refused = await session.call_tool("create_routine", args)
    assert refused.is_error and "agent_id" in str(refused.content)
    assert (await db.execute(select(AgentTrigger))).scalars().all() == []

    async with _connected(run_key) as session:
        created = await session.call_tool("create_routine", args)
    assert not created.is_error, created
    [saved] = (await db.execute(select(AgentTrigger))).scalars().all()
    assert saved.agent_id == agent.id


async def test_scope_free_routine_reporter_publishes_only_for_its_live_run(
    db: AsyncSession, served: None
) -> None:
    from datetime import UTC, datetime

    from app.repositories import agent_run_repo
    from tests.integration.test_routine_sources import world

    ctx, trigger, _, _ = await world(db)
    run = await agent_run_repo.create_run(
        db,
        organization_id=ctx.organization_id,
        agent_id=trigger.agent_id,
        agent_version_id=trigger.pinned_version_id,
        user_id=ctx.user_id,
        conversation_id=None,
        surface="schedule",
        model_label="test",
        started_at=datetime.now(UTC),
        routine_origin_id=trigger.id,
        routine_policy={
            "acts_as_creator": True,
            "approved_sources": trigger.approved_sources,
        },
    )
    run.status = "running"
    key = await ApiKeyService(db).issue_for_run(ctx, run_id=run.id, reporting_only=True)
    assert key is not None
    await db.commit()
    finding = {
        "finding": {
            "key": "thread-1",
            "revision": "message-1",
            "title": "Review needed",
            "content": "Evidence and a complete draft.",
        }
    }
    async with _connected(key) as session:
        published = await session.call_tool("publish_inbox_finding", finding)
        assert not published.is_error
        assert _content(published)["status"] == "published"
        assert (
            _content(await session.call_tool("publish_inbox_finding", finding))["status"]
            == "unchanged_or_muted"
        )
        assert (await session.call_tool("create_agent_draft", {"name": "Not permitted"})).is_error
        assert (await session.call_tool("list_inbox_items", {})).is_error
        trigger.is_active = False
        await db.commit()
        assert (await session.call_tool("publish_inbox_finding", finding)).is_error
