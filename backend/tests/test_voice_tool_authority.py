"""A call's tools only narrow while it lasts, decided afresh each time one is called."""

import hashlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from app.agents.capabilities import ToolOverride, load_builtins
from app.agents.mcp import (
    MCP_ORIGIN,
    NEEDS_APPROVAL,
    PLATFORM_TOOL,
    McpSourceIdentity,
    McpToolOrigin,
    fitted_tool_name,
)
from app.agents.spec import (
    AgentSpec,
    ApprovalMode,
    CapabilityBindingSpec,
    McpServerRef,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.mcp_connection import McpConnection
from app.services.voice.tool_authority import CallToolAuthority

pytestmark = [pytest.mark.anyio, pytest.mark.security]
_M = "app.services.voice.tool_authority"

_ORG = uuid4()
_CTX = AuthContext(user_id=uuid4(), organization_id=_ORG, role="member")
_SERVER = uuid4()
_GENERATION = uuid4()
_MCP_TOOL = "crm_delete_contact"
_ACCOUNT = uuid4()
_OTHER = uuid4()
_SHARED: dict[str, object] = {"account": "organization", "connection_id": str(_ACCOUNT)}
_MULTIPLE: dict[str, object] = {
    "account": "organization",
    "connection_ids": [str(_OTHER), str(_ACCOUNT)],
}
_NOTION_URL = "https://mcp.notion.com/mcp"


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


def _spec(
    *,
    fetch: bool = True,
    fetch_approval: ApprovalMode = "default",
    fetch_name: str | None = None,
    server: McpServerRef | None = None,
    servers: list[McpServerRef] | None = None,
) -> AgentSpec:
    return AgentSpec(
        name="a",
        capabilities=[
            CapabilityBindingSpec(
                id="web_fetch",
                enabled=fetch,
                tool_approval={"web_fetch": fetch_approval},
                tool_overrides={"web_fetch": ToolOverride(name=fetch_name)} if fetch_name else {},
            )
        ],
        mcp_servers=servers if servers is not None else [server] if server is not None else [],
    )


def _binding(**changes: object) -> OrgMcpServerRef:
    return OrgMcpServerRef(connection_id=_SERVER, **changes)


def _connection(**changes: object) -> McpConnection:
    values: dict[str, object] = {
        "organization_id": _ORG,
        "purpose": "mcp",
        "is_enabled": True,
        "url": "https://crm.example.com/mcp",
        "authorization_generation": _GENERATION,
        "allowed_tools": ["delete_contact", "find_contact"],
    }
    return McpConnection(**{**values, **changes})


def _personal(**changes: object) -> PersonalMcpServerRef:
    return PersonalMcpServerRef(**{"account": "personal", "catalog_key": "notion", **changes})


def _platform(**changes: object) -> PlatformMcpServerRef:
    return PlatformMcpServerRef(account="platform", **changes)


def _account(**changes: object) -> McpConnection:
    values: dict[str, object] = {
        "organization_id": None,
        "user_id": _CTX.user_id,
        "scope": "user",
        "catalog_key": "notion",
        "purpose": "mcp",
        "is_enabled": True,
        "url": _NOTION_URL,
        "authorization_generation": _GENERATION,
        "allowed_tools": None,
    }
    return McpConnection(**{**values, **changes})


def _prepared(spec: AgentSpec, *, required: frozenset[str] = frozenset()) -> SimpleNamespace:
    return SimpleNamespace(
        spec=spec,
        agent=SimpleNamespace(id=uuid4()),
        run=SimpleNamespace(environment_id=uuid4()),
        built=SimpleNamespace(approval_required_tools=required),
        mcp_origins={_MCP_TOOL: _SERVER, "crm_find_contact": _SERVER},
    )


@asynccontextmanager
async def _sessions():
    yield MagicMock()


class _World:
    """The rows a call's checks read, changed by a test between the call's connect and its tool call."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, spec: AgentSpec) -> None:
        self.spec = spec
        self.connection: McpConnection | None = _connection()
        self.account: McpConnection | None = _account()
        self.keys_allowed = True
        self.policy_allows = True
        self.ctx: AuthContext | None = _CTX
        self.spec_error: Exception | None = None
        self.runnable = AsyncMock(side_effect=self._runnable)
        self.pinned = AsyncMock(side_effect=self._runnable)
        self.reads = 0
        monkeypatch.setattr(f"{_M}.mcp_connection_repo.get_by_id", self._get_connection)
        monkeypatch.setattr(f"{_M}.AgentRegistryService.get_runnable_spec", self.runnable)
        monkeypatch.setattr(f"{_M}.AgentRegistryService.get_pinned_spec", self.pinned)
        monkeypatch.setattr(
            f"{_M}.mcp_policy.connection_allowed",
            AsyncMock(side_effect=lambda *_a, **_k: self.policy_allows),
        )
        monkeypatch.setattr(
            f"{_M}.mcp_policy.allowed", AsyncMock(side_effect=lambda *_a, **_k: self.keys_allowed)
        )

    async def _get_connection(self, _db: object, connection_id: UUID, *, fresh: bool = False):
        return self.account if connection_id == _ACCOUNT else self.connection

    async def _runnable(self, ctx: AuthContext, agent_id: UUID, *_args: object, **_kwargs: object):
        if self.spec_error is not None:
            raise self.spec_error
        return SimpleNamespace(id=agent_id), self.spec, uuid4()

    async def reauthorize(self, _db: object) -> AuthContext | None:
        self.reads += 1
        return self.ctx


async def _authority(
    world: _World,
    *,
    connected: AgentSpec,
    required: frozenset[str] = frozenset(),
    pinned: UUID | None = None,
    organization_id: UUID = _ORG,
) -> CallToolAuthority:
    authority = CallToolAuthority(
        sessions=_sessions, organization_id=organization_id, pinned_version_id=pinned
    )
    await authority.attach(MagicMock(), _prepared(connected, required=required))
    authority.watch(world.reauthorize)
    return authority


def _fetch(call_id: str = "c1", *, name: str = "web_fetch") -> tuple[ToolCallPart, ToolDefinition]:
    return (
        ToolCallPart(tool_name=name, tool_call_id=call_id),
        ToolDefinition(name=name, capability_id="web_fetch"),
    )


def _marked(*, read_only: bool = False, gated: bool = False) -> dict[str, object]:
    """What a tool's definition carries from its server and from the gate marked at connect."""
    return {"annotations": {"readOnlyHint": read_only}, NEEDS_APPROVAL: gated}


def _mcp(
    call_id: str = "m1", *, tool: str = "delete_contact", read_only: bool = False, gated=False
) -> tuple[ToolCallPart, ToolDefinition]:
    """A tool of the organization CRM connection, stamped as the call connected with it."""
    name = f"crm_{tool}"
    identity = McpSourceIdentity(
        endpoint_hash="h", authorization_generation=_GENERATION, tool_prefix="crm"
    )
    return (
        ToolCallPart(tool_name=name, tool_call_id=call_id),
        ToolDefinition(
            name=name,
            metadata={
                MCP_ORIGIN: McpToolOrigin(_SERVER, identity, tool),
                **_marked(read_only=read_only, gated=gated),
            },
        ),
    )


def _notion(call_id: str = "n1", *, tool: str = "search") -> tuple[ToolCallPart, ToolDefinition]:
    """A tool of the caller's own Notion, stamped as the call connected with it."""
    identity = McpSourceIdentity(
        endpoint_hash=hashlib.sha256(_NOTION_URL.encode()).hexdigest(),
        authorization_generation=_GENERATION,
        tool_prefix="notion",
    )
    return (
        ToolCallPart(tool_name=f"notion_{tool}", tool_call_id=call_id),
        ToolDefinition(
            name=f"notion_{tool}",
            metadata={MCP_ORIGIN: McpToolOrigin(_ACCOUNT, identity, tool)},
        ),
    )


def _platform_tool(call_id: str = "p1", *, tool: str = "list_projects", read_only: bool = True):
    """A tool of the platform's own server, named as the model sees it."""
    name = fitted_tool_name(f"agenticos_{tool}")
    return (
        ToolCallPart(tool_name=name, tool_call_id=call_id),
        ToolDefinition(name=name, metadata={PLATFORM_TOOL: True, **_marked(read_only=read_only)}),
    )


def _gmail(config: dict[str, object], *, name: str = "inbox") -> AgentSpec:
    return AgentSpec(
        name="Mail",
        capabilities=[
            CapabilityBindingSpec(
                id="gmail",
                config=config,
                tool_overrides={"gmail_search_threads": ToolOverride(name=name)},
            )
        ],
    )


def _mail_tool(name: str) -> tuple[ToolCallPart, ToolDefinition]:
    return ToolCallPart(tool_name=name, tool_call_id="mail"), ToolDefinition(
        name=name, capability_id="gmail"
    )


async def test_native_tool_withdrawal_follows_its_id_across_renames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _World(monkeypatch, spec=_gmail(_SHARED))
    authority = await _authority(world, connected=world.spec)
    assert await authority.verdict(*_mail_tool("inbox")) == "allowed"
    world.spec = _gmail(_SHARED, name="find_mail")
    assert await authority.verdict(*_mail_tool("inbox")) == "allowed"
    world.spec = _gmail({**_SHARED, "disabled_tools": ["gmail_search_threads"]}, name="find_mail")
    assert await authority.verdict(*_mail_tool("inbox")) == "withdrawn"
    assert await authority.verdict(*_mail_tool("gmail_list_labels")) == "allowed"
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["inbox"]
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == []


@pytest.mark.parametrize(
    ("connected", "live", "expected"),
    [
        (_SHARED, {"account": "organization", "connection_id": str(_OTHER)}, "withdrawn"),
        (_SHARED, {}, "withdrawn"),
        ({}, _SHARED, "withdrawn"),
        (_MULTIPLE, _SHARED, "withdrawn"),
        (_SHARED, _MULTIPLE, "allowed"),
        (_MULTIPLE, {**_SHARED, "connection_ids": [str(_OTHER)]}, "allowed"),
        ({}, {"account_name": "work"}, "withdrawn"),
        ({"account_name": "work"}, {"account_name": "home"}, "withdrawn"),
        ({"account_name": "work"}, {"account_name": "work"}, "allowed"),
        ({"account_name": "work"}, {}, "allowed"),
    ],
)
async def test_native_tools_keep_only_the_connected_account_scope(
    monkeypatch: pytest.MonkeyPatch,
    connected: dict[str, object],
    live: dict[str, object],
    expected: str,
) -> None:
    world = _World(monkeypatch, spec=_gmail(live))
    authority = await _authority(world, connected=_gmail(connected))
    assert await authority.verdict(*_mail_tool("inbox")) == expected
    assert ("inbox" in await authority.newly_withdrawn(MagicMock(), _CTX)) == (
        expected == "withdrawn"
    )


async def test_a_native_tool_missing_at_connect_is_never_added_to_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _World(monkeypatch, spec=_gmail({}))
    authority = await _authority(
        world, connected=_gmail({"disabled_tools": ["gmail_search_threads"]})
    )
    assert await authority.verdict(*_mail_tool("inbox")) == "withdrawn"
    assert await authority.verdict(*_mail_tool("unrecognized")) == "withdrawn"
    world.spec = _spec()
    assert "inbox" not in await authority.newly_withdrawn(MagicMock(), _CTX)
    world.spec = _gmail(_SHARED)
    without_integration = await _authority(world, connected=_spec())
    assert await without_integration.verdict(*_mail_tool("inbox")) == "withdrawn"


async def test_invalid_native_settings_do_not_authorize_an_existing_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _World(monkeypatch, spec=_gmail({"disabled_tools": ["unknown"]}))
    authority = await _authority(world, connected=_gmail(_SHARED))
    assert await authority.verdict(*_mail_tool("inbox")) == "withdrawn"


async def test_an_inherited_speech_key_is_compared_to_the_current_resolved_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = {
        "provider": "openai",
        "model": "gpt-4o-mini-tts",
        "voice": "coral",
        "secret_id": str(_SERVER),
    }
    settings = "app.services.text_to_speech_settings"
    monkeypatch.setattr(
        f"{settings}.organization_repo.get_by_id",
        AsyncMock(return_value=SimpleNamespace(text_to_speech=defaults)),
    )
    monkeypatch.setattr(f"{settings}.provider_keys.key_problem", AsyncMock(return_value=None))
    world = _World(
        monkeypatch,
        spec=AgentSpec(
            name="Voice",
            capabilities=[
                CapabilityBindingSpec(
                    id="text_to_speech", config={"use_organization_defaults": True}
                )
            ],
        ),
    )
    connected = AgentSpec(
        name="Voice",
        capabilities=[
            CapabilityBindingSpec(id="text_to_speech", secret_id=_SERVER),
        ],
    )
    authority = await _authority(world, connected=connected)
    call = ToolCallPart(tool_name="generate_speech", tool_call_id="speech")
    tool = ToolDefinition(name="generate_speech", capability_id="text_to_speech")
    assert await authority.verdict(call, tool) == "allowed"
    defaults["secret_id"] = str(uuid4())
    assert await authority.verdict(call, tool) == "withdrawn"
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["generate_speech"]


async def test_an_unchanged_call_keeps_every_tool(monkeypatch):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)

    assert await authority.verdict(*_fetch()) == "allowed"
    assert await authority.verdict(*_mcp()) == "allowed"


async def test_a_capability_switched_off_mid_call_is_withdrawn(monkeypatch):
    world = _World(monkeypatch, spec=_spec(fetch=False))
    authority = await _authority(world, connected=_spec())

    assert await authority.verdict(*_fetch()) == "withdrawn"


async def test_a_grant_revoked_mid_call_withdraws_every_tool_at_the_next_call(monkeypatch):
    """The heartbeat ends such a call within its beat; a tool called before then is refused."""
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    world.ctx = None

    assert await authority.verdict(*_fetch()) == "withdrawn"
    assert await authority.verdict(*_mcp()) == "withdrawn"


async def test_an_agent_that_can_no_longer_be_run_withdraws_every_tool(monkeypatch):
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec())
    world.spec_error = BadRequestError(message="Agent 'a' is archived", details={})

    assert await authority.verdict(*_fetch()) == "withdrawn"


async def test_nothing_runs_before_the_call_is_watched():
    authority = CallToolAuthority(sessions=_sessions, organization_id=_ORG)

    assert await authority.verdict(*_fetch()) == "withdrawn"


async def test_a_tool_gated_since_the_call_connected_asks_a_person(monkeypatch):
    world = _World(monkeypatch, spec=_spec(fetch_approval="required"))
    authority = await _authority(world, connected=_spec())

    assert await authority.verdict(*_fetch()) == "ask"


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("default", "required", "ask"),
        ("required", "required", "allowed"),
        ("default", "default", "allowed"),
    ],
)
async def test_approval_follows_a_renamed_tool_during_a_call(
    monkeypatch: pytest.MonkeyPatch, before: ApprovalMode, after: ApprovalMode, expected: str
) -> None:
    world = _World(monkeypatch, spec=_spec(fetch_name="open_url", fetch_approval=after))
    authority = await _authority(
        world,
        connected=_spec(fetch_name="read_page", fetch_approval=before),
        required=frozenset({"read_page"}) if before == "required" else frozenset(),
    )

    assert await authority.verdict(*_fetch(name="read_page")) == expected


async def test_a_gate_already_there_at_connect_is_left_to_the_approval_gate(monkeypatch):
    world = _World(monkeypatch, spec=_spec(fetch_approval="required"))
    authority = await _authority(
        world, connected=_spec(fetch_approval="required"), required=frozenset({"web_fetch"})
    )

    assert await authority.verdict(*_fetch()) == "allowed"


@pytest.mark.parametrize(
    "change",
    [
        {"is_enabled": False},
        {"archived_at": datetime(2026, 12, 1, tzinfo=UTC)},
        {"purpose": "parser"},
        {"organization_id": uuid4()},
        {"url": "https://elsewhere.example.com/mcp"},
        {"authorization_generation": uuid4()},
        {"allowed_tools": ["find_contact"]},
    ],
    ids=[
        "disabled",
        "archived",
        "repurposed",
        "other-org",
        "moved",
        "reauthorized",
        "allowlist-narrowed",
    ],
)
async def test_an_mcp_connection_that_changed_withdraws_its_tools(monkeypatch, change):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    world.connection = _connection(**change)

    assert await authority.verdict(*_mcp()) == "withdrawn"
    assert await authority.verdict(*_fetch()) == "allowed"


async def test_a_widened_allowlist_keeps_the_connections_tools(monkeypatch):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    world.connection = _connection(allowed_tools=None)

    assert await authority.verdict(*_mcp()) == "allowed"


async def test_a_deleted_or_policy_refused_connection_withdraws_its_tools(monkeypatch):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)

    world.policy_allows = False
    assert await authority.verdict(*_mcp("m1")) == "withdrawn"
    world.policy_allows, world.connection = True, None
    assert await authority.verdict(*_mcp("m2")) == "withdrawn"


async def test_an_mcp_server_unbound_mid_call_withdraws_its_tools(monkeypatch):
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec(server=_binding()))

    assert await authority.verdict(*_mcp()) == "withdrawn"


async def test_another_organizations_connection_is_never_trusted(monkeypatch):
    """A connection id from another tenant is not snapshotted, so its tools never count as allowed."""
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    world.connection = _connection(organization_id=uuid4())
    authority = await _authority(world, connected=spec)
    world.connection = _connection()

    assert await authority.verdict(*_mcp()) == "withdrawn"


@pytest.mark.parametrize(
    "now",
    [{"approval": "all"}, {"approval": "none", "tool_approval": {"delete_contact": "required"}}],
    ids=["binding", "per-tool"],
)
async def test_an_mcp_tool_the_binding_now_gates_asks_a_person(monkeypatch, now):
    world = _World(monkeypatch, spec=_spec(server=_binding(**now)))
    authority = await _authority(world, connected=_spec(server=_binding(approval="none")))

    assert await authority.verdict(*_mcp()) == "ask"


async def test_gating_one_mcp_tool_leaves_the_bindings_other_tools_ungated(monkeypatch):
    """A visitor's call refuses whatever asks, so a read the binding never gated stays usable."""
    world = _World(
        monkeypatch, spec=_spec(server=_binding(tool_approval={"delete_contact": "required"}))
    )
    authority = await _authority(world, connected=_spec(server=_binding()))

    assert await authority.verdict(*_mcp(tool="find_contact", read_only=True)) == "allowed"


async def test_a_tool_gated_at_connect_is_left_to_the_approval_gate(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_binding(approval="all")))
    authority = await _authority(world, connected=_spec(server=_binding(approval="none")))

    assert await authority.verdict(*_mcp(gated=True)) == "allowed"


async def test_a_tool_the_republished_binding_no_longer_allows_is_withdrawn(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_binding(allowed_tools=["find_contact"])))
    authority = await _authority(world, connected=_spec(server=_binding()))

    assert await authority.verdict(*_mcp("a")) == "withdrawn"
    assert await authority.verdict(*_mcp("b", tool="find_contact")) == "allowed"


async def test_an_unstamped_tool_under_a_binding_allow_list_is_withdrawn(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_binding(allowed_tools=["delete_contact"])))
    authority = await _authority(world, connected=_spec(server=_binding()))

    call = ToolCallPart(tool_name=_MCP_TOOL)
    assert await authority.verdict(call, ToolDefinition(name=_MCP_TOOL)) == "withdrawn"


async def test_a_tool_no_binding_contributed_is_left_alone(monkeypatch):
    world = _World(monkeypatch, spec=_spec(fetch=False))
    authority = await _authority(world, connected=_spec())

    call = ToolCallPart(tool_name="hand_off", tool_call_id="h1")
    assert await authority.verdict(call, ToolDefinition(name="hand_off")) == "allowed"
    framework = ToolDefinition(name="ask_user", capability_id="ask_user")
    other = ToolCallPart(tool_name="ask_user", tool_call_id="h2")
    assert await authority.verdict(other, framework) == "allowed"


async def test_a_call_whose_agent_can_no_longer_run_names_every_tool(monkeypatch):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    world.spec_error = BadRequestError(message="unpublished")
    authority = await _authority(world, connected=spec)

    assert await authority.newly_withdrawn(MagicMock(), _CTX) == [
        _MCP_TOOL,
        "crm_find_contact",
        "web_fetch",
    ]


async def test_a_reused_call_id_is_decided_afresh(monkeypatch):
    """Providers reuse ids such as `call_0`, so an earlier answer never stands for a later call."""
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec())

    assert await authority.verdict(*_fetch("call_0")) == "allowed"
    world.spec = _spec(fetch=False)
    assert await authority.verdict(*_fetch("call_0")) == "withdrawn"
    assert world.reads == 2


async def test_a_delegate_answers_to_the_callers_access_not_the_calls_spec(monkeypatch):
    """Another agent the call delegates to keeps its own `web_fetch` when the root's is switched
    off, and loses every tool once the caller loses the call."""
    world = _World(monkeypatch, spec=_spec(fetch=False))
    authority = await _authority(world, connected=_spec())
    delegate = authority.for_delegate()

    assert await delegate.verdict(*_fetch()) == "allowed"
    assert delegate.for_delegate() is delegate
    world.ctx = None
    assert await delegate.verdict(*_fetch()) == "withdrawn"


async def test_a_delegate_of_an_unwatched_call_runs_nothing():
    authority = CallToolAuthority(sessions=_sessions, organization_id=_ORG)

    assert await authority.for_delegate().verdict(*_fetch()) == "withdrawn"


async def test_a_pinned_call_narrows_against_its_pinned_version(monkeypatch):
    world = _World(monkeypatch, spec=_spec(fetch=False))
    pinned = uuid4()
    authority = await _authority(world, connected=_spec(), pinned=pinned)

    assert await authority.verdict(*_fetch()) == "withdrawn"
    assert world.pinned.await_args.args[2] == pinned
    world.runnable.assert_not_awaited()


async def test_withdrawn_tools_are_named_to_the_model_once(monkeypatch):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=spec)

    assert await authority.newly_withdrawn(MagicMock(), _CTX) == [_MCP_TOOL, "crm_find_contact"]
    world.spec = _spec(fetch=False)
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["web_fetch"]
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == []


async def test_an_unchanged_personal_or_platform_server_keeps_its_tools(monkeypatch):
    spec = _spec(servers=[_personal(), _platform()])
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)

    assert await authority.verdict(*_notion()) == "allowed"
    assert await authority.verdict(*_platform_tool()) == "allowed"


async def test_a_personal_server_unbound_mid_call_withdraws_its_tools(monkeypatch):
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec(server=_personal()))

    assert await authority.verdict(*_notion()) == "withdrawn"


@pytest.mark.parametrize(
    "change",
    [
        {"is_enabled": False},
        {"archived_at": datetime(2026, 12, 1, tzinfo=UTC)},
        {"authorization_generation": uuid4()},
        {"url": "https://elsewhere.example.com/mcp"},
        {"user_id": uuid4()},
        {"scope": "org"},
        {"purpose": "account"},
        {"catalog_key": "linear"},
    ],
)
async def test_a_personal_account_that_changed_withdraws_its_tools(monkeypatch, change):
    spec = _spec(server=_personal())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    world.account = _account(**change)

    assert await authority.verdict(*_notion()) == "withdrawn"


async def test_a_deleted_or_policy_refused_personal_account_withdraws_its_tools(monkeypatch):
    spec = _spec(server=_personal())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)

    world.account = None
    assert await authority.verdict(*_notion("a")) == "withdrawn"
    world.account = _account()
    world.policy_allows = False
    assert await authority.verdict(*_notion("b")) == "withdrawn"
    world.policy_allows = True
    world.keys_allowed = False
    assert await authority.verdict(*_notion("c")) == "withdrawn"


async def test_an_account_moved_under_a_binding_added_since_is_not_trusted(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_personal(catalog_key="linear")))
    authority = await _authority(world, connected=_spec(server=_personal()))
    world.account = _account(catalog_key="linear")

    assert await authority.verdict(*_notion()) == "withdrawn"


async def test_a_personal_tool_narrowed_out_by_either_allowlist_is_withdrawn(monkeypatch):
    spec = _spec(server=_personal())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)

    world.spec = _spec(server=_personal(allowed_tools=["search", "fetch"]))
    world.account = _account(allowed_tools=["search"])
    assert await authority.verdict(*_notion("a")) == "allowed"
    assert await authority.verdict(*_notion("b", tool="fetch")) == "withdrawn"
    world.spec = _spec(server=_personal(allowed_tools=["fetch"]))
    world.account = _account()
    assert await authority.verdict(*_notion("c")) == "withdrawn"


async def test_a_personal_tool_the_binding_now_gates_asks_a_person(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_personal(approval="all")))
    authority = await _authority(world, connected=_spec(server=_personal(approval="none")))

    assert await authority.verdict(*_notion()) == "ask"


async def test_the_platform_server_unbound_mid_call_withdraws_its_tools(monkeypatch):
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec(server=_platform()))

    assert await authority.verdict(*_platform_tool()) == "withdrawn"


async def test_a_platform_tool_narrowed_out_or_newly_gated_is_withdrawn_or_asks(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_platform(allowed_tools=["list_agents"])))
    authority = await _authority(world, connected=_spec(server=_platform()))

    assert await authority.verdict(*_platform_tool("a")) == "withdrawn"
    assert await authority.verdict(*_platform_tool("b", tool="list_agents")) == "allowed"
    world.spec = _spec(server=_platform(approval="all"))
    assert await authority.verdict(*_platform_tool("c")) == "ask"


async def test_a_platform_tool_free_by_default_stays_free_when_another_tool_is_gated(
    monkeypatch,
):
    world = _World(
        monkeypatch, spec=_spec(server=_platform(tool_approval={"list_agents": "required"}))
    )
    authority = await _authority(world, connected=_spec(server=_platform()))

    free = _platform_tool(tool="add_dataset_case", read_only=False)
    assert await authority.verdict(*free) == "allowed"
    world.spec = _spec(server=_platform(approval="all"))
    assert await authority.verdict(
        *_platform_tool("p2", tool="add_dataset_case", read_only=False)
    ) == ("ask")


async def test_an_ungated_platform_tool_never_asks(monkeypatch):
    world = _World(monkeypatch, spec=_spec(server=_platform(approval="all")))
    authority = await _authority(world, connected=_spec(server=_platform()))

    assert await authority.verdict(*_platform_tool(tool="set_my_language")) == "allowed"


async def test_a_platform_tool_gated_by_its_own_override_asks(monkeypatch):
    long = "export_every_conversation_transcript_of_the_organization_as_archive"
    world = _World(monkeypatch, spec=_spec(server=_platform(tool_approval={long: "required"})))
    authority = await _authority(world, connected=_spec(server=_platform()))

    assert await authority.verdict(*_platform_tool(tool=long)) == "ask"


async def test_a_tool_is_not_taken_for_the_platforms_by_its_name(monkeypatch):
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec(server=_platform()))
    named_alike = ToolDefinition(name="agenticos_list_projects")

    assert await authority.verdict(ToolCallPart(tool_name=named_alike.name), named_alike) == (
        "allowed"
    )


async def test_a_platform_tool_whose_name_was_shortened_keeps_its_allow_list(monkeypatch):
    long = "export_every_conversation_transcript_of_the_organization_as_archive"
    world = _World(monkeypatch, spec=_spec(server=_platform(allowed_tools=[long])))
    authority = await _authority(world, connected=_spec(server=_platform()))
    call, tool_def = _platform_tool(tool=long)
    assert tool_def.name != f"agenticos_{long}"

    assert await authority.verdict(call, tool_def) == "allowed"
    world.spec = _spec(server=_platform(allowed_tools=["list_agents"]))
    assert await authority.verdict(*_platform_tool("p2", tool=long)) == "withdrawn"


async def test_withdrawn_personal_and_platform_servers_are_named_by_prefix(monkeypatch):
    spec = _spec(servers=[_personal(), _platform()])
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    await authority.verdict(*_notion())

    world.account = _account(is_enabled=False)
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["notion_*"]
    world.spec = _spec()
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["agenticos_*"]
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == []


async def test_an_unbound_personal_server_is_named_before_any_of_its_tools_ran(monkeypatch):
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec(server=_personal()))

    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["notion_*"]


async def test_an_organization_tool_stamped_with_its_source_is_not_taken_for_a_personal_one(
    monkeypatch,
):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    identity = McpSourceIdentity(
        endpoint_hash="h", authorization_generation=_GENERATION, tool_prefix="crm"
    )
    stamped = ToolDefinition(
        name=_MCP_TOOL,
        metadata={MCP_ORIGIN: McpToolOrigin(uuid4(), identity, "delete_contact")},
    )

    assert await authority.verdict(ToolCallPart(tool_name=_MCP_TOOL), stamped) == "allowed"
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == []


async def test_a_check_that_cannot_be_made_raises_rather_than_allowing_the_tool(
    monkeypatch,
):
    spec = _spec(server=_binding())
    world = _World(monkeypatch, spec=spec)
    authority = await _authority(world, connected=spec)
    monkeypatch.setattr(
        f"{_M}.mcp_policy.connection_allowed",
        AsyncMock(side_effect=ConnectionError("policy store unreachable")),
    )

    with pytest.raises(ConnectionError):
        await authority.verdict(*_mcp())
