"""The workflow registry routes, through the app: the wire contract.

`tests/api/test_platform_routes.py` proves the collection routes are gated
and the per-workflow routes delegate; `tests/test_workflow_registry_service.py`
proves what the service does against a mocked repository. What is left is the
handler itself: status codes, the error envelope a client branches on, and
the shapes `RevisionConflictError`/`GraphValidationError` put on the wire.

The real service runs with the repository stubbed at the database edge, the
same bargain `test_agent_metadata_routes.py` makes for agents.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.db.models.mcp_connection import McpConnection
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.workflow import WorkflowStatus
from app.main import app
from app.schemas.workflow import WorkflowDetail
from app.schemas.workflow_eval import EvalCaseList, EvalCaseRead, EvalRunRead
from app.schemas.workflow_stats import (
    EditRatioBucket,
    WorkflowApprovalStats,
    WorkflowsSummary,
    WorkflowStats,
)
from app.services.authz.types import Credential, Execution, Principal
from app.services.workflow_registry import WorkflowRegistryService
from app.services.workflow_triggers import SwitchedOn
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _no_live_triggers():
    """The session here is a mock with no triggers to read: none of these workflows has one."""
    with patch(
        "app.services.workflow_registry.WorkflowTriggerSync.states",
        new=AsyncMock(return_value={}),
    ):
        yield


_ORGANIZATION_ID = uuid.uuid4()

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]

REGISTRY_PATH = "app.services.workflow_registry"


def _graph() -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        config={"message": "hi"},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


def _workflow(**overrides: object) -> MagicMock:
    workflow = MagicMock()
    workflow.id = uuid.uuid4()
    workflow.organization_id = _ORGANIZATION_ID
    workflow.owner_user_id = uuid.uuid4()
    workflow.visibility = Visibility.PRIVATE.value
    workflow.status = WorkflowStatus.DRAFT.value
    workflow.slug = "import-orders"
    workflow.name = "Import orders"
    workflow.description = None
    workflow.icon = None
    workflow.draft_revision = 0
    workflow.draft_graph = _graph().model_dump(mode="json")
    workflow.current_version_id = None
    workflow.live_trigger = None
    workflow.settings = {}
    workflow.created_at = None
    workflow.updated_at = None
    for field, value in overrides.items():
        setattr(workflow, field, value)
    return workflow


def _db() -> MagicMock:
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    # `record_audit` (via `create`/`publish`) reads the chain head and takes the
    # per-org lock, both through `execute`; answer the head read with an empty
    # chain so the mount does not have to model a real one.
    db.execute = AsyncMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    return db


def _client_for(role: str) -> Iterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_workflow_registry_service] = lambda: WorkflowRegistryService(
        _db()
    )

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


@pytest.fixture
def owner_client() -> Iterator[OpenClient]:
    yield from _client_for(OrgRoleName.OWNER)


@pytest.fixture
def viewer_client() -> Iterator[OpenClient]:
    yield from _client_for(OrgRoleName.VIEWER)


def _url(tail: str = "") -> str:
    return f"{settings.API_V1_STR}/workflows{tail}"


async def test_the_node_catalog_lists_debug_echo(owner_client: OpenClient):
    async with owner_client() as http:
        response = await http.get(_url("/node-catalog"))
    assert response.status_code == 200
    body = response.json()
    assert any(item["id"] == "debug.echo" for item in body["items"])
    assert body["total"] == len(body["items"])


async def test_node_catalog_can_limit_schema_generation_to_selected_types(owner_client: OpenClient):
    async with owner_client() as http:
        full = (await http.get(_url("/node-catalog"))).json()
        brief = (await http.get(_url("/node-catalog"), params={"compact": True})).json()
        selected = (
            await http.get(_url("/node-catalog"), params={"definition_id": "table.record.query"})
        ).json()
    assert [row["id"] for row in brief["items"]] == [row["id"] for row in full["items"]]
    assert all(
        not row["ports"]
        and row["config_schema"] is None
        and row["input_schema"] is None
        and row["output_schema"] is None
        for row in brief["items"]
    )
    assert selected["total"] == 1
    assert selected["items"] == [row for row in full["items"] if row["id"] == "table.record.query"]


async def test_creating_a_workflow_answers_201_with_the_derived_slug(owner_client: OpenClient):
    created = _workflow()
    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.slugs_with_prefix",
            new=AsyncMock(return_value=set()),
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.create", new=AsyncMock(return_value=created)),
    ):
        async with owner_client() as http:
            response = await http.post(_url(), json={"name": "Import orders"})
    assert response.status_code == 201
    assert response.json()["slug"] == "import-orders"


async def test_a_taken_handle_is_numbered_rather_than_refused(owner_client: OpenClient):
    async def _create(db, *, slug, name, **kwargs):
        return _workflow(slug=slug, name=name)

    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.slugs_with_prefix",
            new=AsyncMock(return_value={"import-orders"}),
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.create", new=AsyncMock(side_effect=_create)),
    ):
        async with owner_client() as http:
            response = await http.post(_url(), json={"name": "Import orders"})
    assert response.status_code == 201
    assert response.json()["slug"] == "import-orders-2"
    assert response.json()["name"] == "Import orders 2"


@pytest.mark.security
async def test_creating_without_the_permission_is_a_403(viewer_client: OpenClient):
    async with viewer_client() as http:
        response = await http.post(_url(), json={"name": "Import orders"})
    assert response.status_code == 403


async def test_getting_one_workflow_answers_its_draft_graph(owner_client: OpenClient):
    workflow = _workflow(owner_user_id=uuid.UUID(int=0))
    with patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)):
        async with owner_client() as http:
            response = await http.get(_url(f"/{workflow.id}"))
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(workflow.id)
    assert body["draft_graph"]["entry_node_id"]


@pytest.mark.security
async def test_a_cross_tenant_workflow_is_a_not_found(owner_client: OpenClient):
    with patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)):
        async with owner_client() as http:
            response = await http.get(_url(f"/{uuid.uuid4()}"))
    assert response.status_code == 404


async def test_a_viewer_with_an_edit_grant_can_still_update_the_draft(viewer_client: OpenClient):
    """No role gate on the draft route, so the grant-aware service decides."""
    workflow = _workflow()
    graph = _graph()

    async def _update(db, *, workflow, update_data):
        for field, value in update_data.items():
            setattr(workflow, field, value)
        return workflow

    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
        ),
        patch(
            "app.repositories.resource_grant_repo.get_level",
            new=AsyncMock(return_value=GrantLevel.EDIT),
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(side_effect=_update)),
    ):
        async with viewer_client() as http:
            response = await http.patch(
                _url(f"/{workflow.id}/draft"),
                json={"graph": graph.model_dump(mode="json"), "expected_revision": 0},
            )
    assert response.status_code == 200
    assert response.json()["draft_revision"] == 1


async def test_a_stale_revision_answers_409_naming_both_revisions(owner_client: OpenClient):
    workflow = _workflow(draft_revision=5)
    graph = _graph()
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.patch(
                _url(f"/{workflow.id}/draft"),
                json={"graph": graph.model_dump(mode="json"), "expected_revision": 0},
            )
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "REVISION_CONFLICT"
    assert body["error"]["details"]["expected_revision"] == 0
    assert body["error"]["details"]["current_revision"] == 5


async def test_a_malformed_graph_with_a_stale_revision_still_answers_409(owner_client: OpenClient):
    """`WorkflowDraftUpdate.graph` is a raw dict precisely so FastAPI cannot
    validate its shape while parsing the request, ahead of the revision
    compare-and-set: a malformed graph on a stale write must still answer
    the 409 that write's staleness deserves, not a 422 about the graph it
    was never going to be allowed to save anyway."""
    workflow = _workflow(draft_revision=5)
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.patch(
                _url(f"/{workflow.id}/draft"),
                json={"graph": {}, "expected_revision": 0},
            )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "REVISION_CONFLICT"


async def test_a_malformed_graph_with_a_current_revision_answers_422_from_the_service(
    owner_client: OpenClient,
):
    workflow = _workflow()
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.patch(
                _url(f"/{workflow.id}/draft"),
                json={"graph": {}, "expected_revision": 0},
            )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "GRAPH_INVALID"
    assert body["error"]["details"]["fields"]


async def test_an_archived_workflow_refuses_the_draft_write_with_409(owner_client: OpenClient):
    workflow = _workflow(status=WorkflowStatus.ARCHIVED.value)
    graph = _graph()
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.patch(
                _url(f"/{workflow.id}/draft"),
                json={"graph": graph.model_dump(mode="json"), "expected_revision": 0},
            )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "WORKFLOW_ARCHIVED"


async def test_publishing_an_invalid_graph_answers_422_naming_every_problem(
    owner_client: OpenClient,
):
    # entry_node_id does not name any node in `nodes` - rule 1.
    bad_graph = WorkflowGraph(
        entry_node_id=uuid.uuid4(),
        nodes=(
            NodeInstance(
                id=uuid.uuid4(),
                definition_id="debug.echo",
                definition_version=1,
                config={"message": "hi"},
                layout=NodePosition(x=0, y=0),
            ),
        ),
    )
    workflow = _workflow(draft_graph=bad_graph.model_dump(mode="json"))
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/publish"), json={"expected_revision": 0}
            )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "GRAPH_INVALID"
    assert body["error"]["details"]["fields"]


async def test_publishing_a_valid_graph_answers_201_shaped_version(owner_client: OpenClient):
    workflow = _workflow()
    version = MagicMock()
    version.id = uuid.uuid4()
    version.version = 1
    version.note = "first cut"
    version.published_by_user_id = workflow.owner_user_id
    version.budget_limit = None
    version.created_at = None

    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.next_version_number", new=AsyncMock(return_value=1)),
        patch(f"{REGISTRY_PATH}.workflow_repo.create_version", new=AsyncMock(return_value=version)),
        patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(return_value=workflow)),
        patch(f"{REGISTRY_PATH}.WorkflowTriggerSync") as sync,
    ):
        sync.return_value.switch_on = AsyncMock(
            return_value=SwitchedOn(trigger="core.input", exposure=None, webhook_secret=None)
        )
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/publish"), json={"note": "first cut", "expected_revision": 0}
            )
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 1
    assert body["note"] == "first cut"
    assert body["trigger"] == "core.input"
    assert body["exposure"] is None
    assert body["webhook_secret"] is None


async def test_listing_versions_returns_every_published_version(owner_client: OpenClient):
    workflow = _workflow()
    version = MagicMock()
    version.id = uuid.uuid4()
    version.version = 1
    version.note = None
    version.published_by_user_id = workflow.owner_user_id
    version.budget_limit = None
    version.created_at = None

    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(
            f"{REGISTRY_PATH}.workflow_repo.list_versions", new=AsyncMock(return_value=[version])
        ),
    ):
        async with owner_client() as http:
            response = await http.get(_url(f"/{workflow.id}/versions"))
    assert response.status_code == 200
    assert [item["version"] for item in response.json()["items"]] == [1]
    # The list stays lean - a version's frozen graph is only on the detail route.
    assert "graph" not in response.json()["items"][0]


async def test_getting_one_version_answers_its_frozen_graph(owner_client: OpenClient):
    workflow = _workflow()
    version = MagicMock()
    version.id = uuid.uuid4()
    version.workflow_id = workflow.id
    version.version = 1
    version.note = "cut"
    version.published_by_user_id = workflow.owner_user_id
    version.budget_limit = None
    version.created_at = None
    version.graph = _graph().model_dump(mode="json")

    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
    ):
        async with owner_client() as http:
            response = await http.get(_url(f"/{workflow.id}/versions/{version.id}"))
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 1
    assert body["graph"]["entry_node_id"]


async def test_getting_a_missing_version_is_a_404(owner_client: OpenClient):
    workflow = _workflow()
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=None)),
    ):
        async with owner_client() as http:
            response = await http.get(_url(f"/{workflow.id}/versions/{uuid.uuid4()}"))
    assert response.status_code == 404


@pytest.mark.security
async def test_getting_a_version_of_a_cross_tenant_workflow_is_a_404(owner_client: OpenClient):
    with patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)):
        async with owner_client() as http:
            response = await http.get(_url(f"/{uuid.uuid4()}/versions/{uuid.uuid4()}"))
    assert response.status_code == 404


async def test_listing_workflows_answers_the_paginated_envelope(owner_client: OpenClient):
    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.listing_select", new=MagicMock(return_value=object())
        ),
        patch(
            f"{REGISTRY_PATH}.AuthorizationService.filter_query",
            new=AsyncMock(side_effect=lambda _p, _a, q: q),
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.page_listing", new=AsyncMock(return_value=([], 0))),
        patch(f"{REGISTRY_PATH}.WorkflowTriggerSync.states", new=AsyncMock(return_value={})),
        patch(
            f"{REGISTRY_PATH}.workflow_run_repo.last_run_of_each", new=AsyncMock(return_value={})
        ),
    ):
        async with owner_client() as http:
            response = await http.get(_url())
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


def _version_of(workflow, *, number: int = 1):
    version = MagicMock()
    version.id = uuid.uuid4()
    version.workflow_id = workflow.id
    version.version = number
    version.graph = _graph().model_dump(mode="json")
    return version


async def test_restoring_a_version_answers_the_draft_at_its_new_revision(owner_client: OpenClient):
    workflow = _workflow(draft_revision=2)
    version = _version_of(workflow, number=1)

    async def _update(db, *, workflow, update_data):
        for field, value in update_data.items():
            setattr(workflow, field, value)
        return workflow

    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
        patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(side_effect=_update)),
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/versions/{version.id}/restore"),
                json={"expected_revision": 2},
            )
    assert response.status_code == 200
    body = response.json()
    assert body["draft_revision"] == 3
    assert body["draft_graph"]["entry_node_id"] == version.graph["entry_node_id"]


async def test_restoring_over_a_changed_draft_answers_409(owner_client: OpenClient):
    workflow = _workflow(draft_revision=3)
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/versions/{uuid.uuid4()}/restore"),
                json={"expected_revision": 2},
            )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "REVISION_CONFLICT"
    assert response.json()["error"]["details"]["current_revision"] == 3


async def test_restoring_an_archived_workflow_answers_409(owner_client: OpenClient):
    workflow = _workflow(status=WorkflowStatus.ARCHIVED.value)
    with patch(
        f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/versions/{uuid.uuid4()}/restore"),
                json={"expected_revision": 0},
            )
    assert response.status_code == 409


async def test_restoring_another_workflows_version_is_a_404(owner_client: OpenClient):
    workflow = _workflow()
    foreign = _version_of(_workflow())
    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=foreign)),
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/versions/{foreign.id}/restore"),
                json={"expected_revision": 0},
            )
    assert response.status_code == 404


@pytest.mark.security
async def test_restoring_a_version_of_a_cross_tenant_workflow_is_a_404(owner_client: OpenClient):
    with patch(f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=None)):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{uuid.uuid4()}/versions/{uuid.uuid4()}/restore"),
                json={"expected_revision": 0},
            )
    assert response.status_code == 404


@pytest.mark.security
async def test_a_viewer_without_an_edit_grant_cannot_restore(viewer_client: OpenClient):
    workflow = _workflow()
    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
        ),
        patch(
            "app.repositories.resource_grant_repo.get_level",
            new=AsyncMock(return_value=GrantLevel.READ),
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.update") as update,
    ):
        async with viewer_client() as http:
            response = await http.post(
                _url(f"/{workflow.id}/versions/{uuid.uuid4()}/restore"),
                json={"expected_revision": 0},
            )
    assert response.status_code == 404
    update.assert_not_called()


@pytest.fixture
def stubbed() -> Iterator[tuple[MagicMock, OpenClient]]:
    """The routes over a stand-in service: what they hand it and how they answer."""
    detail = WorkflowDetail(
        id=uuid.uuid4(),
        slug="import-orders",
        name="Import orders",
        status="published",
        visibility="org",
        trigger_active=False,
        draft_revision=1,
        draft_graph=None,
    )
    service = MagicMock()
    for method in ("update", "update_settings", "set_active", "archive", "unarchive"):
        setattr(service, method, AsyncMock(return_value=detail))
    service.delete = AsyncMock(return_value=None)
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role="owner",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_workflow_registry_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield service, open_client
    app.dependency_overrides.clear()


async def test_managing_a_workflow_hands_the_service_each_change(stubbed):
    service, client = stubbed
    workflow_id = uuid.uuid4()
    async with client() as http:
        renamed = await http.patch(_url(f"/{workflow_id}"), json={"name": "Leads", "tags": ["a"]})
        switched = await http.put(_url(f"/{workflow_id}/active"), json={"is_active": True})
        archived = await http.post(_url(f"/{workflow_id}/archive"))
        restored = await http.post(_url(f"/{workflow_id}/unarchive"))
        deleted = await http.delete(_url(f"/{workflow_id}"))
        unknown = await http.patch(_url(f"/{workflow_id}"), json={"slug": "no"})

    assert [r.status_code for r in (renamed, switched, archived, restored)] == [200] * 4
    assert renamed.json()["trigger_active"] is False
    assert deleted.status_code == 204
    assert unknown.status_code == 422
    assert service.update.await_args.args[2].tags == ["a"]
    assert service.set_active.await_args.args[1:] == (workflow_id, True)


async def test_the_settings_are_handed_to_the_service_whole(stubbed):
    service, client = stubbed
    workflow_id = uuid.uuid4()
    async with client() as http:
        saved = await http.put(
            _url(f"/{workflow_id}/settings"),
            json={"timezone": "Europe/Warsaw", "run_retention_days": 30},
        )
        unknown = await http.put(
            _url(f"/{workflow_id}/settings"), json={"error_workflow_run_as": None}
        )
        nowhere = await http.put(_url(f"/{workflow_id}/settings"), json={"timezone": "Nowhere"})

    assert saved.status_code == 200
    assert saved.json()["settings"]["timezone"] == "UTC"
    assert (unknown.status_code, nowhere.status_code) == (422, 422)
    settings = service.update_settings.await_args.args[2]
    assert (settings.timezone, settings.run_retention_days) == ("Europe/Warsaw", 30)


async def test_the_figures_route_reads_the_window_asked_and_refuses_one_out_of_range(
    owner_client: OpenClient,
):
    workflow_id = uuid.uuid4()
    figures = AsyncMock(
        return_value=WorkflowStats(
            days=7,
            since=datetime(2026, 10, 5, tzinfo=UTC),
            runs=0,
            succeeded=0,
            failed=0,
            ended=0,
            cost_usd=0.0,
            cost_is_partial=False,
            month_cost_usd=0.0,
            by_day=[],
            steps=[],
            approvals=WorkflowApprovalStats(
                requests=0,
                pending=0,
                approved_unchanged=0,
                approved_edited=0,
                rejected=0,
                expired=0,
                cancelled=0,
                edit_ratios=[
                    EditRatioBucket(upto=upto, count=0) for upto in (0.0, 0.1, 0.25, 0.5, 1.0)
                ],
                by_day=[],
                steps=[],
            ),
        )
    )
    with patch("app.services.workflow_stats.WorkflowStatsService.stats", new=figures):
        async with owner_client() as http:
            answered = await http.get(_url(f"/{workflow_id}/stats"), params={"days": 7})
            refused = await http.get(_url(f"/{workflow_id}/stats"), params={"days": 0})

    assert answered.status_code == 200 and answered.json()["days"] == 7
    approvals = answered.json()["approvals"]
    assert (approvals["requests"], approvals["acceptance_rate"], approvals["steps"]) == (
        0,
        None,
        [],
    )
    assert [bucket["upto"] for bucket in approvals["edit_ratios"]] == [0.0, 0.1, 0.25, 0.5, 1.0]
    assert figures.await_args.kwargs == {"days": 7}
    assert refused.status_code == 422


async def test_the_summary_route_reads_the_days_asked_and_refuses_a_window_backwards_or_too_long(
    owner_client: OpenClient,
):
    summary = AsyncMock(
        return_value=WorkflowsSummary(
            runs=3, succeeded=2, failed=1, cost_usd=0.5, needs_you=0, workflows=[]
        )
    )
    with patch("app.services.workflow_stats.WorkflowStatsService.summary", new=summary):
        async with owner_client() as http:
            answered = await http.get(
                _url("/summary"), params={"from": "2026-10-01", "to": "2026-10-07"}
            )
            backwards = await http.get(
                _url("/summary"), params={"from": "2026-10-07", "to": "2026-10-01"}
            )
            too_long = await http.get(
                _url("/summary"), params={"from": "2024-01-01", "to": "2026-10-01"}
            )

    assert answered.status_code == 200 and answered.json()["runs"] == 3
    assert summary.await_args.kwargs == {"first": date(2026, 10, 1), "last": date(2026, 10, 7)}
    assert (backwards.status_code, too_long.status_code) == (400, 400)


async def test_the_eval_routes_reach_the_service_with_the_step_and_the_case(
    owner_client: OpenClient,
):
    workflow_id, node_id, eval_id, eval_run_id = (uuid.uuid4() for _ in range(4))
    tried = EvalRunRead(
        id=eval_run_id,
        node_instance_id=node_id,
        results=[],
        passed=0,
        failed=0,
        pending=0,
        cost_usd=0,
    )
    case = {
        "name": "Refund",
        "run_input": {},
        "outputs": {},
        "expectation": {"kind": "equals", "field": "category", "value": "billing"},
    }
    service = "app.services.workflow_evals.WorkflowEvalService"
    with (
        patch(f"{service}.list_cases", new=AsyncMock(return_value=EvalCaseList(items=[]))),
        patch(
            f"{service}.create_case",
            new=AsyncMock(return_value=EvalCaseRead(**case, id=eval_id, node_instance_id=node_id)),
        ) as create,
        patch(f"{service}.delete_case", new=AsyncMock()) as delete,
        patch(f"{service}.try_cases", new=AsyncMock(return_value=tried)),
        patch(f"{service}.get_try", new=AsyncMock(return_value=tried)) as get_try,
    ):
        async with owner_client() as http:
            step = _url(f"/{workflow_id}/steps/{node_id}")
            listed = await http.get(f"{step}/evals")
            created = await http.post(f"{step}/evals", json=case)
            deleted = await http.delete(_url(f"/{workflow_id}/evals/{eval_id}"))
            started = await http.post(f"{step}/eval-runs")
            read = await http.get(_url(f"/{workflow_id}/eval-runs/{eval_run_id}"))

    assert (listed.status_code, created.status_code, deleted.status_code) == (200, 201, 204)
    assert (started.status_code, read.status_code) == (201, 200)
    assert create.await_args.args[1:3] == (workflow_id, node_id)
    assert delete.await_args.args[1:] == (workflow_id, eval_id)
    assert get_try.await_args.args[1:] == (workflow_id, eval_run_id)


async def test_version_history_forwards_a_bounded_cursor_and_returns_the_next_page(owner_client):
    workflow = _workflow()
    versions = [
        MagicMock(
            id=uuid.uuid4(),
            version=number,
            note=None,
            published_by_user_id=workflow.owner_user_id,
            budget_limit=None,
            created_at=None,
        )
        for number in (6, 5)
    ]
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(
            f"{REGISTRY_PATH}.workflow_repo.list_versions", new=AsyncMock(return_value=versions)
        ) as listing,
    ):
        async with owner_client() as http:
            response = await http.get(_url(f"/{workflow.id}/versions?before=7&limit=1"))
    assert response.status_code == 200
    assert [item["version"] for item in response.json()["items"]] == [6]
    assert response.json()["next_before"] == 6
    assert listing.await_args.kwargs["before"] == 7
    assert listing.await_args.kwargs["limit"] == 1


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "before=0"])
async def test_version_history_rejects_out_of_bounds_paging(owner_client, query):
    async with owner_client() as http:
        response = await http.get(_url(f"/{uuid.uuid4()}/versions?{query}"))
    assert response.status_code == 422


# -- the MCP servers a step may bind --------------------------------------------


def _server(**overrides: object) -> McpConnection:
    row = McpConnection()
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "name": "google-workspace",
        "label": "Sales Gmail",
        "catalog_key": "google-workspace",
        "url": "https://secret-host.example/mcp",
        "auth_token": "sealed-token",
        "auth_type": "oauth",
        "granted_scopes": ["gmail.send"],
        "last_error": "boom at secret-host",
        "is_enabled": False,
        "allowed_tools": None,
        "last_tools": [
            {"name": "send_gmail_message", "description": "Send", "input_schema": {"a": 1}}
        ],
        "last_checked_at": datetime(2026, 10, 28, tzinfo=UTC),
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        setattr(row, key, value)
    return row


_USABLE = "app.services.mcp_connection.McpConnectionService.list_usable"
_GRANT = "app.repositories.resource_grant_repo.get_level"


async def test_a_viewer_with_an_edit_grant_lists_the_servers_a_step_may_bind(
    viewer_client: OpenClient,
):
    """No role gate: the grant on this workflow is what lets a Viewer edit it."""
    workflow = _workflow()
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(_GRANT, new=AsyncMock(return_value=GrantLevel.EDIT)),
        patch(_USABLE, new=AsyncMock(return_value=[_server()])),
    ):
        async with viewer_client() as http:
            response = await http.get(_url(f"/{workflow.id}/mcp-connections"))

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    # Disabled servers are listed, and the projection holds nothing a manager alone reads.
    assert item["is_enabled"] is False
    assert item["last_tools"][0]["input_schema"] == {"a": 1}
    assert set(item) == {
        "id",
        "name",
        "label",
        "catalog_key",
        "is_enabled",
        "allowed_tools",
        "last_tools",
        "last_checked_at",
    }
    for leaked in ("secret-host", "sealed-token", "gmail.send", "boom"):
        assert leaked not in response.text


@pytest.mark.security
async def test_a_viewer_without_an_edit_grant_is_not_told_the_servers(viewer_client: OpenClient):
    workflow = _workflow()
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(_GRANT, new=AsyncMock(return_value=GrantLevel.READ)),
        patch(_USABLE, new=AsyncMock(return_value=[_server()])) as listed,
    ):
        async with viewer_client() as http:
            response = await http.get(_url(f"/{workflow.id}/mcp-connections"))

    assert response.status_code == 404
    listed.assert_not_called()


@pytest.mark.security
async def test_another_tenants_workflow_is_a_not_found_for_the_server_list(
    owner_client: OpenClient,
):
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)) as fetched,
        patch(_USABLE, new=AsyncMock(return_value=[_server()])) as listed,
    ):
        async with owner_client() as http:
            response = await http.get(_url(f"/{uuid.uuid4()}/mcp-connections"))

    assert response.status_code == 404
    # The lookup is scoped to the caller's organization, so another tenant's id finds nothing.
    assert fetched.call_args.kwargs["organization_id"] == _ORGANIZATION_ID
    listed.assert_not_called()


async def test_input_schema_discovery_uses_the_published_version_and_is_public(
    viewer_client: OpenClient,
) -> None:
    from app.api.public_api import public_operations

    workflow = _workflow(current_version_id=uuid.uuid4())
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="trigger.manual",
        definition_version=1,
        config={
            "input_schema": {
                "type": "object",
                "required": [" code "],
                "properties": {" code ": {"const": " value ", "pattern": " value "}},
            }
        },
        layout=NodePosition(x=0, y=0),
    )
    graph = WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))
    version = MagicMock(
        id=workflow.current_version_id, workflow_id=workflow.id, graph=graph.model_dump(mode="json")
    )
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
        patch(_GRANT, new=AsyncMock(return_value=GrantLevel.READ)),
    ):
        async with viewer_client() as http:
            response = await http.get(
                _url(f"/{workflow.id}/input-schema"), params={"version_id": str(version.id)}
            )
    assert response.status_code == 200
    assert response.json() == {
        "workflow_id": str(workflow.id),
        "version_id": str(version.id),
        "entries": [
            {
                "entry_node_id": str(entry.id),
                "trigger": entry.definition_id,
                "input_schema": entry.config["input_schema"],
            }
        ],
    }
    assert (
        "get",
        f"{settings.API_V1_STR}/workflows/{{workflow_id}}/input-schema",
    ) in public_operations(app.routes)


@pytest.mark.security
async def test_an_inaccessible_input_contract_is_not_disclosed(viewer_client: OpenClient) -> None:
    with (
        patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=_workflow())),
        patch(_GRANT, new=AsyncMock(return_value=None)),
        patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock()) as fetched,
    ):
        async with viewer_client() as http:
            response = await http.get(_url(f"/{uuid.uuid4()}/input-schema"))
    assert response.status_code == 404
    fetched.assert_not_awaited()


async def test_expression_check_matches_the_workflow_parser(owner_client: OpenClient) -> None:
    async with owner_client() as http:
        good = await http.post(
            _url("/check-expression"), json={"expression": "source[1:].x | sum(@) + 2"}
        )
        assert good.status_code == 200
        assert good.json() == {"error": None}
        bad = await http.post(_url("/check-expression"), json={"expression": "value +"})
        assert bad.status_code == 200
        assert "does not parse" in bad.json()["error"]
