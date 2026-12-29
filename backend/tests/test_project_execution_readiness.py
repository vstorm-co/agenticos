"""Readiness cannot become a resource, spec or infrastructure disclosure oracle."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.agents.capabilities.sandbox import SandboxConfig
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.services import project_execution_readiness as module
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.project_execution_readiness import ProjectExecutionReadinessService
from app.services.sandbox_connection import SandboxConnectionService
from tests.test_project_filesystem_sandbox_contract import resolved

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def readiness(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    project = SimpleNamespace(id=uuid4())
    agent = SimpleNamespace(id=uuid4())
    config = SandboxConfig(backend="service")
    services = SimpleNamespace(
        project=SimpleNamespace(get=AsyncMock(return_value=project)),
        registry=SimpleNamespace(
            get_runnable_spec=AsyncMock(return_value=(agent, object(), uuid4()))
        ),
        conversations=SimpleNamespace(
            get_conversation=AsyncMock(return_value=SimpleNamespace(project_id=project.id))
        ),
        connections=SimpleNamespace(
            resolve=AsyncMock(return_value=resolved()),
            project_filesystem_status=AsyncMock(return_value="ready"),
        ),
        workspaces=SimpleNamespace(retained_project_mount_available=AsyncMock(return_value=True)),
        access=AsyncMock(return_value=True),
    )
    monkeypatch.setattr(module, "ProjectService", lambda _: services.project)
    monkeypatch.setattr(module, "AgentRegistryService", lambda _: services.registry)
    monkeypatch.setattr(module, "ConversationService", lambda _: services.conversations)
    monkeypatch.setattr(module, "SandboxConnectionService", lambda _: services.connections)
    monkeypatch.setattr(module, "SandboxWorkspaceService", lambda _: services.workspaces)
    monkeypatch.setattr(module, "_authorized", services.access)
    monkeypatch.setattr(module, "sandbox_config", lambda _: config)
    return SimpleNamespace(
        ctx=ctx,
        project=project,
        agent=agent,
        config=config,
        services=services,
        service=ProjectExecutionReadinessService(MagicMock()),
    )


async def test_use_grant_is_required_before_agent_or_provider_diagnostics(
    readiness: SimpleNamespace,
) -> None:
    readiness.services.access.return_value = False
    with pytest.raises(AuthorizationError):
        await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    assert readiness.services.access.await_args.args[3] == Perm.PROJECTS_USE
    readiness.services.registry.get_runnable_spec.assert_not_awaited()
    readiness.services.connections.resolve.assert_not_awaited()


@pytest.mark.parametrize("denied", ["project", "agent"])
async def test_invisible_resources_do_not_reach_provider(
    readiness: SimpleNamespace, denied: str
) -> None:
    call = (
        readiness.services.project.get
        if denied == "project"
        else readiness.services.registry.get_runnable_spec
    )
    call.side_effect = NotFoundError(message="Not found", details={})
    with pytest.raises(NotFoundError):
        await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    readiness.services.connections.resolve.assert_not_awaited()


@pytest.mark.parametrize("wrong", ["project", "member"])
async def test_conversation_identity_is_checked_before_spec_or_provider(
    readiness: SimpleNamespace, wrong: str
) -> None:
    ctx = readiness.ctx
    if wrong == "project":
        readiness.services.conversations.get_conversation.return_value.project_id = uuid4()
    else:
        ctx = replace(ctx, user_id=None)
    with pytest.raises(NotFoundError):
        await readiness.service.check(
            ctx, readiness.project.id, readiness.agent.id, conversation_id=uuid4()
        )
    readiness.services.registry.get_runnable_spec.assert_not_awaited()
    readiness.services.connections.resolve.assert_not_awaited()


@pytest.mark.parametrize(
    "backend,scope,status",
    [
        ("state", "conversation", "files_only"),
        ("local", "conversation", "files_only"),
        ("service", "agent", "private_workspace_required"),
        ("service", "channel", "private_workspace_required"),
        ("service", "user", "private_workspace_required"),
    ],
)
async def test_unsupported_configuration_is_explicit_without_provisioning(
    readiness: SimpleNamespace, backend: str, scope: str, status: str
) -> None:
    readiness.config.backend = backend
    readiness.config.session_scope = scope
    result = await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    assert result.status == status
    readiness.services.connections.resolve.assert_not_awaited()


async def test_agent_without_sandbox_is_files_only(
    readiness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "sandbox_config", lambda _: None)
    result = await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    assert result.status == "files_only"
    readiness.services.connections.resolve.assert_not_awaited()


@pytest.mark.parametrize(
    "status", ["ready", "transport_unchecked", "mounts_disabled", "gateway_unavailable"]
)
async def test_readiness_is_a_safe_observation_not_a_mount_or_lease(
    readiness: SimpleNamespace, status: str
) -> None:
    readiness.services.connections.project_filesystem_status.return_value = status
    conversation_id = uuid4()
    result = await readiness.service.check(
        readiness.ctx, readiness.project.id, readiness.agent.id, conversation_id=conversation_id
    )
    assert result.model_dump() == {"status": status, "result_directory": "PROJECT_DIR"}
    readiness.services.connections.resolve.assert_awaited_once_with(
        readiness.ctx, None, ensure_default=False
    )
    assert (
        readiness.services.conversations.get_conversation.await_args.kwargs["ctx"] is readiness.ctx
    )
    if status in ("ready", "transport_unchecked"):
        identity = readiness.services.workspaces.retained_project_mount_available.await_args.args[0]
        assert (
            identity.conversation_id == conversation_id
            and identity.organization_id == readiness.ctx.organization_id
        )


async def test_legacy_retained_workspace_requires_a_new_conversation(
    readiness: SimpleNamespace,
) -> None:
    readiness.services.workspaces.retained_project_mount_available.return_value = False
    result = await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    assert result.status == "new_conversation_required"


@pytest.mark.parametrize(
    "error",
    [
        BadRequestError(message="secret URL /operator/ca.pem", details={}),
        NotFoundError(message="private connection", details={}),
    ],
)
async def test_provider_errors_are_sanitized_for_use_only_members(
    readiness: SimpleNamespace, error: Exception
) -> None:
    readiness.services.connections.resolve.side_effect = error
    result = await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    assert result.model_dump() == {
        "status": "connection_unavailable",
        "result_directory": "PROJECT_DIR",
    }
    assert "secret" not in result.model_dump_json()


@pytest.mark.parametrize(
    "policy,diagnostic,status",
    [
        ({}, None, "mounts_disabled"),
        ({"filesystem_mounts": True, "filesystem_mount_path": "/other"}, None, "mounts_disabled"),
        (
            {"filesystem_mounts": True, "filesystem_mount_path": "/project"},
            None,
            "transport_unchecked",
        ),
        (
            {
                "filesystem_mounts": True,
                "filesystem_mount_path": "/project",
                "filesystem_readiness": True,
            },
            {"configured": True, "gateway_transport_ready": True},
            "ready",
        ),
        (
            {
                "filesystem_mounts": True,
                "filesystem_mount_path": "/project",
                "filesystem_readiness": True,
            },
            {"configured": True, "gateway_transport_ready": False},
            "gateway_unavailable",
        ),
        (
            {
                "filesystem_mounts": True,
                "filesystem_mount_path": "/project",
                "filesystem_readiness": True,
            },
            {"configured": False, "gateway_transport_ready": True},
            "gateway_unavailable",
        ),
    ],
)
async def test_additive_daemon_contract_preserves_old_public_root_hosts(
    monkeypatch: pytest.MonkeyPatch,
    policy: dict[str, object],
    diagnostic: dict[str, object] | None,
    status: str,
) -> None:
    service = SandboxConnectionService(MagicMock())
    read = AsyncMock(side_effect=[policy, diagnostic])
    monkeypatch.setattr(service, "_read", read)
    assert await service.project_filesystem_status(resolved()) == status
    assert read.await_count == (1 if diagnostic is None else 2)
    if diagnostic is not None:
        assert read.await_args.args[1] == "/filesystem-readiness"


@pytest.mark.parametrize("kind", ["daytona", "e2b", "opensandbox"])
async def test_unsupported_provider_never_claims_live_files(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    service = SandboxConnectionService(MagicMock())
    read = AsyncMock()
    monkeypatch.setattr(service, "_read", read)
    assert await service.project_filesystem_status(resolved(kind)) == "docker_required"
    read.assert_not_awaited()


@pytest.mark.parametrize(
    "existing,bound,available", [(False, False, True), (True, True, True), (True, False, False)]
)
async def test_retained_mount_observation_never_retrofits_a_live_session(
    monkeypatch: pytest.MonkeyPatch, existing: bool, bound: bool, available: bool
) -> None:
    from app.agents.capabilities.sandbox._identity import WorkspaceIdentity
    from app.services import sandbox_workspace as workspaces

    host = resolved()
    identity = WorkspaceIdentity(
        organization_id=uuid4(),
        agent_id=uuid4(),
        run_id=None,
        conversation_id=uuid4(),
        user_id=str(uuid4()),
    )
    config = SandboxConfig(backend="service")
    row = SimpleNamespace(session_id="existing") if existing else None
    lookup = AsyncMock(return_value=row)
    binding = AsyncMock(return_value=object() if bound else None)
    monkeypatch.setattr(workspaces.workspace_repo, "get_by_key", lookup)
    monkeypatch.setattr(workspaces.filesystem_binding_repo, "binding_for_session", binding)
    assert (
        await workspaces.SandboxWorkspaceService(MagicMock()).retained_project_mount_available(
            identity, config, host
        )
        is available
    )
    assert lookup.await_args.kwargs["organization_id"] == identity.organization_id
    if existing:
        assert binding.await_args.kwargs["session_name"] == lookup.await_args.kwargs["scope_key"]
        assert binding.await_args.kwargs["connection_id"] == host.row.id
    else:
        binding.assert_not_awaited()


@pytest.mark.parametrize("scope,conversation", [("run", True), ("conversation", False)])
async def test_new_execution_identity_does_not_need_a_retained_session_lookup(
    monkeypatch: pytest.MonkeyPatch, scope: str, conversation: bool
) -> None:
    from app.agents.capabilities.sandbox._identity import WorkspaceIdentity
    from app.services import sandbox_workspace as workspaces

    identity = WorkspaceIdentity(
        organization_id=uuid4(),
        agent_id=uuid4(),
        run_id=uuid4(),
        conversation_id=uuid4() if conversation else None,
    )
    config = SandboxConfig(backend="service")
    config.session_scope = scope
    lookup = AsyncMock()
    monkeypatch.setattr(workspaces.workspace_repo, "get_by_key", lookup)
    assert await workspaces.SandboxWorkspaceService(MagicMock()).retained_project_mount_available(
        identity, config, resolved()
    )
    lookup.assert_not_awaited()


async def test_route_delegates_authority_and_returns_only_readiness(
    readiness: SimpleNamespace,
) -> None:
    from app.api.routes.v1.projects import project_execution_readiness
    from app.schemas.project import ProjectExecutionReadiness

    service = SimpleNamespace(
        check=AsyncMock(return_value=ProjectExecutionReadiness(status="ready"))
    )
    conversation_id = uuid4()
    response = await project_execution_readiness(
        readiness.project.id, readiness.agent.id, service, readiness.ctx, conversation_id
    )
    assert response.model_dump() == {"status": "ready", "result_directory": "PROJECT_DIR"}
    service.check.assert_awaited_once_with(
        readiness.ctx, readiness.project.id, readiness.agent.id, conversation_id=conversation_id
    )


async def test_file_only_sandbox_does_not_claim_command_readiness(
    readiness: SimpleNamespace,
) -> None:
    readiness.config.include_execute = False
    result = await readiness.service.check(readiness.ctx, readiness.project.id, readiness.agent.id)
    assert result.status == "files_only"
    readiness.services.connections.resolve.assert_not_awaited()
    readiness.services.connections.project_filesystem_status.assert_not_awaited()
