"""boxd machines on the connection's own key, isolated, and never replaced silently."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import boxd
import pytest
from pydantic import SecretStr
from pydantic_ai.workspaces import Workspace, WorkspaceRef, WorkspaceUnavailableError
from pydantic_ai_harness.boxd_sandbox import _backend as harness_backend
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.sandbox import _boxd as module
from app.agents.capabilities.sandbox._recording import RecordingWorkspace
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.sandbox_connection import SandboxConnection
from app.services.sandbox_connection import ResolvedConnection
from app.services.sandbox_workspace import OpenWorkspace, SandboxWorkspaceService, _owned_transport

pytestmark = pytest.mark.anyio


class _Client:
    """An `AsyncBoxd` stand-in that records the key it was opened with."""

    opened: list[_Client] = []
    lookup: AsyncMock = AsyncMock()

    def __init__(self, *, api_key: str) -> None:
        self.api_key = api_key
        self.close = AsyncMock()
        self.machines = SimpleNamespace(
            create=AsyncMock(
                side_effect=lambda name, **kwargs: SimpleNamespace(id="m-1", name=name, **kwargs)
            ),
            get=_Client.lookup,
            delete=AsyncMock(),
            exec=AsyncMock(),
        )
        _Client.opened.append(self)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> type[_Client]:
    _Client.opened = []
    _Client.lookup = AsyncMock()
    monkeypatch.setattr(module.boxd, "AsyncBoxd", _Client)
    return _Client


def provider(snapshot: str | None = None) -> module.BoxdWorkspace:
    return module.BoxdWorkspace(api_key=SecretStr("tenant-key"), snapshot=snapshot)


def _running() -> SimpleNamespace:
    return SimpleNamespace(
        id="m-1",
        name="agenticos-1",
        status="running",
        networking=SimpleNamespace(isolated=True, networks=[]),
    )


@pytest.fixture
def no_environment_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any client the harness would open itself, from the environment or the host."""
    monkeypatch.setenv("BOXD_API_KEY", "process-key")
    monkeypatch.setenv("BOXD_VM_ID", "host-machine")

    def refuse() -> None:
        raise AssertionError("the harness opened a client from the process environment")

    monkeypatch.setattr(harness_backend, "_new_client", refuse)


def attached() -> module.OrgBoxdBackend:
    return provider().backend(WorkspaceRef(provider="boxd", id="m-1"))


@pytest.mark.security
@pytest.mark.usefixtures("no_environment_client")
async def test_the_backend_opens_its_client_with_the_connections_key(
    client: type[_Client],
) -> None:
    client.lookup = AsyncMock(return_value=_running())
    backend = attached()

    assert await backend._acquire() == (client.opened[0], "m-1")
    assert await backend._acquire() == (client.opened[0], "m-1")

    [opened] = client.opened
    assert opened.api_key == "tenant-key"


@pytest.mark.usefixtures("no_environment_client")
async def test_closing_releases_the_client_and_the_next_operation_opens_a_new_one(
    client: type[_Client],
) -> None:
    client.lookup = AsyncMock(return_value=_running())
    backend = attached()
    await backend._acquire()
    await backend.aclose()
    await backend._acquire()

    first, second = client.opened
    first.close.assert_awaited_once()
    assert second.api_key == "tenant-key"
    second.close.assert_not_awaited()


@pytest.mark.security
@pytest.mark.usefixtures("no_environment_client")
async def test_an_operation_after_a_close_detached_the_client_keeps_the_key(
    client: type[_Client],
) -> None:
    # `aclose` detaches the client while another operation may already be
    # waiting for the harness's lock; that operation must not find none.
    client.lookup = AsyncMock(return_value=_running())
    backend = attached()
    await backend._acquire()
    backend._detach_client()

    opened, _ = await backend._acquire()

    assert opened is client.opened[-1]
    assert opened.api_key == "tenant-key"


async def test_closing_a_backend_that_never_ran_opens_no_client(client: type[_Client]) -> None:
    await provider().backend(None).aclose()
    assert client.opened == []


@pytest.mark.security
async def test_a_new_machine_is_isolated_named_for_this_platform_and_on_the_snapshot(
    client: type[_Client],
) -> None:
    backend = provider(snapshot="data-tools").backend(None)
    ref = await backend._create(backend._client)
    [opened] = client.opened

    assert ref == WorkspaceRef(provider="boxd", id="m-1")
    [call] = opened.machines.create.await_args_list
    assert call.args[0].startswith("agenticos-")
    assert call.kwargs["isolated"] is True
    assert call.kwargs["from_snapshot"] == "data-tools"


async def test_a_retried_create_reuses_its_name(client: type[_Client]) -> None:
    # A create whose reply was lost is found by this name rather than made twice.
    backend = provider().backend(None)
    await backend._create(backend._client)
    await backend._create(backend._client)
    [opened] = client.opened
    first, second = opened.machines.create.await_args_list
    assert first.args[0] == second.args[0]
    assert provider().backend(None)._create_name != backend._create_name


@pytest.mark.usefixtures("no_environment_client")
async def test_a_refused_key_names_the_connection(client: type[_Client]) -> None:
    client.lookup = AsyncMock(side_effect=boxd.AuthenticationError("bad key"))
    with pytest.raises(WorkspaceUnavailableError) as raised:
        await attached()._acquire()
    assert str(raised.value) == module.REFUSED_KEY
    assert "BOXD_API_KEY" not in str(raised.value)


@pytest.mark.usefixtures("no_environment_client")
async def test_any_other_unavailable_workspace_passes_through(client: type[_Client]) -> None:
    client.lookup = AsyncMock(side_effect=boxd.NotFoundError("gone"))
    with pytest.raises(WorkspaceUnavailableError, match="was not found"):
        await attached()._acquire()


async def test_a_refused_key_on_destroy_names_the_connection(client: type[_Client]) -> None:
    client.lookup = AsyncMock(side_effect=boxd.AuthenticationError("bad key"))
    with pytest.raises(WorkspaceUnavailableError, match="sandbox connection's key"):
        await provider().destroy(WorkspaceRef(provider="boxd", id="m-1"))
    [opened] = client.opened
    opened.close.assert_awaited_once()


@pytest.mark.security
def test_the_key_is_required_and_never_printed() -> None:
    assert "tenant-key" not in repr(provider())
    with pytest.raises(ValueError, match="own API key"):
        module.BoxdWorkspace(api_key=SecretStr(" "))


def _machine(*, isolated: bool) -> SimpleNamespace:
    return SimpleNamespace(
        id="m-1", name="agenticos-1", networking=SimpleNamespace(isolated=isolated)
    )


@pytest.mark.security
async def test_destroy_deletes_an_isolated_machine_on_the_connections_key(
    client: type[_Client],
) -> None:
    client.lookup = AsyncMock(return_value=_machine(isolated=True))
    await provider().destroy(WorkspaceRef(provider="boxd", id="m-1"))
    [opened] = client.opened
    assert opened.api_key == "tenant-key"
    opened.machines.delete.assert_awaited_once_with("m-1")
    opened.close.assert_awaited_once()


@pytest.mark.security
async def test_destroy_refuses_a_machine_that_is_not_isolated(client: type[_Client]) -> None:
    # A tampered ref must not delete one of the organization's other machines.
    client.lookup = AsyncMock(return_value=_machine(isolated=False))
    with pytest.raises(ValueError, match="not isolated"):
        await provider().destroy(WorkspaceRef(provider="boxd", id="m-1"))
    [opened] = client.opened
    opened.machines.delete.assert_not_awaited()
    opened.close.assert_awaited_once()


async def test_destroying_a_machine_already_gone_returns_quietly(client: type[_Client]) -> None:
    client.lookup = AsyncMock(side_effect=boxd.NotFoundError("gone"))
    await provider().destroy(WorkspaceRef(provider="boxd", id="m-1"))
    [opened] = client.opened
    opened.machines.delete.assert_not_awaited()
    opened.close.assert_awaited_once()


@pytest.mark.parametrize("runtime", [None, "agent-snapshot"])
def test_a_boxd_connection_supplies_its_own_key_and_snapshot(runtime: str | None) -> None:
    row = SandboxConnection(
        id=uuid4(), kind="boxd", base_url=None, default_runtime="org-snapshot", name="boxd"
    )
    sandbox = SandboxWorkspaceService._service_capability(
        ResolvedConnection(row=row, token="tenant-key"), "scope", runtime=runtime
    )
    assert isinstance(sandbox, module.BoxdWorkspace)
    assert sandbox.api_key.get_secret_value() == "tenant-key"
    assert sandbox.snapshot == (runtime or "org-snapshot")
    assert sandbox.provider == "boxd"


def test_every_turn_on_a_boxd_machine_closes_its_client() -> None:
    # Each opened workspace holds a gRPC channel; left open, every turn leaks one.
    backend = provider().backend(None)
    assert _owned_transport(backend) == backend.aclose


@pytest.mark.parametrize("stored", [None, "m-1"])
async def test_a_lost_machine_keeps_its_ref_and_is_not_deleted(stored: str | None) -> None:
    # A machine keeps its disk until it is deleted; a failed turn must not
    # replace the workspace's files with an empty machine on the next one.
    db = MagicMock(spec=AsyncSession)
    row = MagicMock(spec=AgentWorkspace, session_id=stored)
    db.get = AsyncMock(return_value=row)
    service = SandboxWorkspaceService(db)
    ref = WorkspaceRef(provider="boxd", id="m-1")
    sandbox = provider()
    recorder = RecordingWorkspace(
        Workspace(sandbox.backend(ref)),
        db=db,
        organization_id=uuid4(),
        session_key="own",
        agent_id=None,
    )
    recorder.lost = True
    opened = OpenWorkspace(
        workspace=recorder,
        kind="service",
        scope="conversation",
        scope_key="own",
        row_id=uuid4(),
        sandbox=sandbox,
    )
    with (
        patch(
            "app.services.sandbox_workspace.workspace_repo.record_session", AsyncMock()
        ) as record,
        patch.object(module.BoxdWorkspace, "destroy", AsyncMock()) as destroy,
    ):
        assert await service._settle_session(opened)
    destroy.assert_not_awaited()
    if stored is None:
        record.assert_awaited_once_with(db, workspace=row, session_id="m-1")
    else:
        record.assert_not_awaited()


@pytest.mark.parametrize("setup_fails", [False, True])
async def test_live_fixture_deletes_its_machine_even_if_setup_or_the_test_fails(
    setup_fails: bool,
) -> None:
    from tests.test_org_boxd_live import _machine

    ref = WorkspaceRef(provider="boxd", id="fixture-machine")
    backend = MagicMock(ref=ref, run=AsyncMock(), aclose=AsyncMock())
    provider = MagicMock(backend=MagicMock(return_value=backend), destroy=AsyncMock())
    if setup_fails:
        backend.run.side_effect = RuntimeError("setup failed after creation")
    with pytest.raises(RuntimeError):
        async with _machine(provider):
            raise RuntimeError("test failed")
    provider.destroy.assert_awaited_once_with(ref)
    backend.aclose.assert_awaited_once()


async def test_live_fixture_cleanup_is_shielded_from_test_cancellation() -> None:
    import anyio

    from tests.test_org_boxd_live import _machine

    ref = WorkspaceRef(provider="boxd", id="fixture-machine")
    backend = MagicMock(ref=ref, run=AsyncMock(), aclose=AsyncMock())
    provider = MagicMock(backend=MagicMock(return_value=backend), destroy=AsyncMock())
    with anyio.CancelScope() as scope:
        async with _machine(provider):
            scope.cancel()
            await anyio.lowlevel.checkpoint()
    provider.destroy.assert_awaited_once_with(ref)
    backend.aclose.assert_awaited_once()
