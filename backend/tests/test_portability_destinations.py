"""Destination pickers use scoped catalogs and keep published-version ownership explicit."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.schemas.resource_bundle import BundleDestinationQuery, BundleResourceKind
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution
from app.services.portability.destinations import BundleDestinations
from app.services.portability.facade import PortabilityService

pytestmark = pytest.mark.anyio


def actor() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.mark.parametrize(
    "kind,path,shape",
    [
        ("app", "ArtifactService.list_readable", "items"),
        ("context", "ContextService.list_context", "page"),
        ("skill", "SkillService.list_skills", "page"),
        ("agent", "AgentRegistryService.list_agents", "page"),
        ("agent_version", "AgentRegistryService.list_versions", "page"),
        ("skill_version", "SkillVersionService.list_versions", "items"),
        ("skill_fork", "SkillVersionService.list_forks", "items"),
        ("model_profile", "ModelProfileService.list_profiles", "list"),
        ("mcp_connection", "McpConnectionService.list_for_org", "page"),
        ("connected_account", "McpConnectionService.list_accounts", "list"),
        ("secret", "OrganizationSecretService.list_secrets", "list"),
        ("knowledge_base", "KnowledgeBaseService.list_accessible", "list"),
        ("local_service", "ServiceConnectionService.list_visible", "list"),
        ("sandbox_connection", "SandboxConnectionService.list_connections", "list"),
    ],
)
async def test_names_are_listed_under_destination_authority_without_loading_definitions(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, kind: str, path: str, shape: str
) -> None:
    row = SimpleNamespace(
        id=uuid4(),
        name="Policy",
        title="Policy",
        label="Provider",
        version=2,
        number=3,
        sealed_value="NEVER RETURN THIS",
    )
    result = (
        ([row], 1)
        if shape == "page"
        else SimpleNamespace(items=[row], total=1)
        if shape == "items"
        else [row]
    )
    listing = AsyncMock(return_value=result)
    monkeypatch.setattr(f"app.services.portability.destinations.{path}", listing)
    ctx = actor()
    query = BundleDestinationQuery(kind=BundleResourceKind(kind), parent_id=uuid4())
    data = await BundleDestinations(mock_db_session).list(ctx, query)
    assert data.total == 1 and data.items[0].id == row.id
    assert data.items[0].name == (
        "v2"
        if kind == "agent_version"
        else "v3"
        if kind == "skill_version"
        else "Provider"
        if kind in ("model_profile", "mcp_connection", "connected_account")
        else "Policy"
    )
    assert "NEVER RETURN THIS" not in data.model_dump_json()
    assert listing.await_args is not None
    assert listing.await_args.args[0] == ctx
    if kind == "connected_account":
        assert listing.await_args.kwargs == {"for_organization": True, "provider": None}
    if kind in ("agent_version", "skill_version", "skill_fork"):
        assert listing.await_args.args[1] == query.parent_id


async def test_catalog_search_sort_and_paging_never_promote_uploaded_names(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [SimpleNamespace(id=uuid4(), name=name) for name in ("Zulu key", "Alpha key", "Other")]
    monkeypatch.setattr(
        "app.services.portability.destinations.OrganizationSecretService.list_secrets",
        AsyncMock(return_value=rows),
    )
    service = BundleDestinations(mock_db_session)
    result = await service.list(
        actor(),
        BundleDestinationQuery(kind=BundleResourceKind.SECRET, search="KEY", skip=1, limit=1),
    )
    assert result.total == 2
    assert [item.name for item in result.items] == ["Zulu key"]


@pytest.mark.parametrize(
    "kind,method",
    [
        (BundleResourceKind.MCP_CONNECTION, "list_for_org"),
        (BundleResourceKind.CONNECTED_ACCOUNT, "list_accounts"),
    ],
)
async def test_unlabelled_connections_keep_their_authorized_name(
    mock_db_session: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    kind: BundleResourceKind,
    method: str,
) -> None:
    rows = [SimpleNamespace(id=uuid4(), name="work", label=None)]
    monkeypatch.setattr(
        f"app.services.portability.destinations.McpConnectionService.{method}",
        AsyncMock(return_value=(rows, 1) if kind == BundleResourceKind.MCP_CONNECTION else rows),
    )
    result = await BundleDestinations(mock_db_session).list(
        actor(), BundleDestinationQuery(kind=kind)
    )
    assert result.items[0].name == "work"


@pytest.mark.parametrize("kind", ["agent_version", "skill_version", "skill_fork"])
async def test_version_picker_requires_a_destination_parent(
    mock_db_session: AsyncMock, kind: str
) -> None:
    with pytest.raises(BadRequestError, match="existing destination owner"):
        await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=BundleResourceKind(kind))
        )


@pytest.mark.parametrize("kind", ["agent", "agent_version", "skill_version"])
async def test_unavailable_name_filter_is_not_silently_ignored(
    mock_db_session: AsyncMock, kind: str
) -> None:
    with pytest.raises(BadRequestError, match="without a name filter"):
        await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=BundleResourceKind(kind), search="something")
        )


@pytest.mark.parametrize(
    "kind", ["model_profile", "mcp_connection", "connected_account", "sandbox_connection"]
)
@pytest.mark.security
async def test_catalog_permission_refusal_precedes_the_lookup(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(PrincipalService, "holds", staticmethod(lambda ctx, perm, **kwargs: False))
    with pytest.raises(AuthorizationError):
        await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=BundleResourceKind(kind))
        )
    mock_db_session.execute.assert_not_awaited()


@pytest.mark.security
async def test_revocation_or_cross_tenant_failure_is_not_presented_as_an_empty_picker(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.services.portability.destinations.ContextService.list_context",
        AsyncMock(side_effect=NotFoundError(message="Not found")),
    )
    with pytest.raises(NotFoundError):
        await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=BundleResourceKind.CONTEXT)
        )
    with pytest.raises(BadRequestError, match="owning editor"):
        await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=BundleResourceKind.CHANNEL_BOT)
        )


async def test_facade_forwards_only_current_authority_and_typed_query(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = AsyncMock(return_value=SimpleNamespace(items=[], total=0))
    monkeypatch.setattr(BundleDestinations, "list", listing)
    ctx, query = actor(), BundleDestinationQuery(kind=BundleResourceKind.CONTEXT)
    await PortabilityService(mock_db_session).destinations(ctx, query)
    listing.assert_awaited_once_with(ctx, query)


async def test_workflow_and_table_choices_use_their_access_checked_listings(
    mock_db_session: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identity = uuid4()
    result = SimpleNamespace(items=[SimpleNamespace(id=identity, name="Allowed")], total=1)
    monkeypatch.setattr(
        "app.services.portability.destinations.WorkflowRegistryService.list",
        AsyncMock(return_value=result),
    )
    monkeypatch.setattr(
        "app.services.portability.destinations.VirtualTableService.list_tables",
        AsyncMock(return_value=result),
    )
    for kind in (BundleResourceKind.WORKFLOW, BundleResourceKind.TABLE):
        listed = await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=kind)
        )
        assert listed.items[0].id == identity and listed.total == 1
    with pytest.raises(BadRequestError, match="without a name filter"):
        await BundleDestinations(mock_db_session).list(
            actor(), BundleDestinationQuery(kind=BundleResourceKind.WORKFLOW, search="x")
        )
