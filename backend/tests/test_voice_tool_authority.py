"""A call's tools only narrow while it lasts, decided afresh each time one is called."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from app.agents.capabilities import load_builtins
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    OrgMcpServerRef,
    PlatformMcpServerRef,
)
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.services.voice.tool_authority import CallToolAuthority

pytestmark = [pytest.mark.anyio, pytest.mark.security]
_M = "app.services.voice.tool_authority"

_ORG = uuid4()
_CTX = AuthContext(user_id=uuid4(), organization_id=_ORG, role="member")
_SERVER = uuid4()
_GENERATION = uuid4()
_MCP_TOOL = "crm_delete_contact"


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


def _spec(
    *,
    fetch: bool = True,
    fetch_approval: str = "default",
    server: OrgMcpServerRef | None = None,
) -> AgentSpec:
    return AgentSpec(
        name="a",
        capabilities=[
            CapabilityBindingSpec(
                id="web_fetch", enabled=fetch, tool_approval={"web_fetch": fetch_approval}
            )
        ],
        mcp_servers=[server] if server is not None else [],
    )


def _binding(**changes: object) -> OrgMcpServerRef:
    return OrgMcpServerRef(connection_id=_SERVER, **changes)


def _connection(**changes: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "organization_id": _ORG,
        "purpose": "mcp",
        "is_enabled": True,
        "url": "https://crm.example.com/mcp",
        "authorization_generation": _GENERATION,
        "allowed_tools": ["delete_contact", "find_contact"],
    }
    return SimpleNamespace(**{**values, **changes})


def _prepared(spec: AgentSpec, *, required: frozenset[str] = frozenset()) -> SimpleNamespace:
    return SimpleNamespace(
        spec=spec,
        agent=SimpleNamespace(id=uuid4()),
        run=SimpleNamespace(environment_id=uuid4()),
        built=SimpleNamespace(approval_required_tools=required),
        mcp_origins={_MCP_TOOL: _SERVER},
    )


@asynccontextmanager
async def _sessions():
    yield MagicMock()


class _World:
    """The rows a call's checks read, changed by a test between the call's connect and its tool call."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, spec: AgentSpec) -> None:
        self.spec = spec
        self.connection: SimpleNamespace | None = _connection()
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

    async def _get_connection(self, _db: object, _id: UUID, *, fresh: bool = False):
        return self.connection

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


def _fetch(call_id: str = "c1") -> tuple[ToolCallPart, ToolDefinition]:
    return (
        ToolCallPart(tool_name="web_fetch", tool_call_id=call_id),
        ToolDefinition(name="web_fetch", capability_id="web_fetch"),
    )


def _mcp(call_id: str = "m1") -> tuple[ToolCallPart, ToolDefinition]:
    return (
        ToolCallPart(tool_name=_MCP_TOOL, tool_call_id=call_id),
        ToolDefinition(name=_MCP_TOOL),
    )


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
        {"purpose": "parser"},
        {"organization_id": uuid4()},
        {"url": "https://elsewhere.example.com/mcp"},
        {"authorization_generation": uuid4()},
        {"allowed_tools": ["find_contact"]},
    ],
    ids=["disabled", "repurposed", "other-org", "moved", "reauthorized", "allowlist-narrowed"],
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
    [{"approval": "all"}, {"tool_approval": {"delete_contact": "required"}}],
    ids=["binding", "per-tool"],
)
async def test_an_mcp_binding_whose_approval_changed_asks_a_person(monkeypatch, now):
    world = _World(monkeypatch, spec=_spec(server=_binding(**now)))
    authority = await _authority(world, connected=_spec(server=_binding()))

    assert await authority.verdict(*_mcp()) == "ask"


async def test_a_tool_no_binding_contributed_is_left_alone(monkeypatch):
    world = _World(monkeypatch, spec=_spec(fetch=False))
    authority = await _authority(world, connected=_spec())

    call = ToolCallPart(tool_name="hand_off", tool_call_id="h1")
    assert await authority.verdict(call, ToolDefinition(name="hand_off")) == "allowed"
    framework = ToolDefinition(name="ask_user", capability_id="ask_user")
    other = ToolCallPart(tool_name="ask_user", tool_call_id="h2")
    assert await authority.verdict(other, framework) == "allowed"


async def test_one_tool_call_is_decided_once(monkeypatch):
    """Refusing it and gating it read the same decision, not two reads seconds apart."""
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=_spec())

    await authority.verdict(*_fetch("c1"))
    world.spec = _spec(fetch=False)
    assert await authority.verdict(*_fetch("c1")) == "allowed"
    assert await authority.verdict(*_fetch("c2")) == "withdrawn"
    assert world.reads == 2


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

    assert await authority.newly_withdrawn(MagicMock(), _CTX) == [_MCP_TOOL]
    world.spec = _spec(fetch=False)
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == ["web_fetch"]
    assert await authority.newly_withdrawn(MagicMock(), _CTX) == []


async def test_a_platform_or_personal_servers_tool_stays_as_it_was_at_connect(monkeypatch):
    """Only organization connections are re-checked: a tool with no organization origin
    keeps running when its server is unbound, as the call connected with it."""
    connected = _spec().model_copy(
        update={"mcp_servers": [PlatformMcpServerRef(account="platform")]}
    )
    world = _World(monkeypatch, spec=_spec())
    authority = await _authority(world, connected=connected)

    call = ToolCallPart(tool_name="list_projects", tool_call_id="p1")
    assert await authority.verdict(call, ToolDefinition(name="list_projects")) == "allowed"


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
