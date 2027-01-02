"""The project routes, through the app.

`tests/test_project_service.py` proves who may see, use and change a project.
What is left is the HTTP layer: creating one is gated on `projects:edit` before
the service is reached, each handler answers its status and shape, and a file
listing reads as a project's even before its container exists.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.conversation import ChatPerson, ChatReader, ProjectChatRead
from app.schemas.project import ProjectRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.sandbox_workspace import WorkspaceContents

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()
PROJECT_ID = uuid.uuid4()

OpenClient = Callable[[str], AbstractAsyncContextManager[AsyncClient]]


def _read() -> ProjectRead:
    return ProjectRead(
        id=PROJECT_ID,
        name="Launch",
        instructions="Write in British English.",
        visibility="private",
        backend="service",
        can_use=True,
        can_edit=True,
        created_at=datetime(2026, 10, 17, tzinfo=UTC),
    )


@pytest.fixture
def service() -> MagicMock:
    project = MagicMock(backend="service")
    return MagicMock(
        list_projects=AsyncMock(return_value={"items": [_read()], "total": 1}),
        create=AsyncMock(return_value=project),
        get=AsyncMock(return_value=project),
        update=AsyncMock(return_value=project),
        delete=AsyncMock(),
        read=AsyncMock(return_value=_read()),
        files=AsyncMock(return_value=(project, None, WorkspaceContents(entries=[]))),
        file_bytes=AsyncMock(return_value=b"# Notes\n"),
        add_file=AsyncMock(return_value="data/in.csv"),
        add_folder=AsyncMock(return_value="docs"),
        remove=AsyncMock(),
        chats=AsyncMock(return_value=([], 0)),
    )


@pytest.fixture
def client(mock_redis: MagicMock, service: MagicMock) -> Iterator[OpenClient]:
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_project_service] = lambda: service

    @asynccontextmanager
    async def open_client(role: str = OrgRoleName.OWNER) -> AsyncIterator[AsyncClient]:
        context = Principal(
            user_id=uuid.uuid4(),
            organization_id=ORG,
            active_member_role=role,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        app.dependency_overrides[deps.get_auth_context] = lambda: context
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


async def test_a_viewer_cannot_create_a_project(client: OpenClient, service: MagicMock) -> None:
    async with client(OrgRoleName.VIEWER) as http:
        response = await http.post("/api/v1/projects", json={"name": "Launch"})
    assert response.status_code == 403
    service.create.assert_not_awaited()


async def test_a_project_is_listed_created_read_changed_and_deleted(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        listed = await http.get("/api/v1/projects", params={"q": "lau"})
        created = await http.post("/api/v1/projects", json={"name": "Launch"})
        read = await http.get(f"/api/v1/projects/{PROJECT_ID}")
        changed = await http.patch(f"/api/v1/projects/{PROJECT_ID}", json={"instructions": "x"})
        deleted = await http.delete(f"/api/v1/projects/{PROJECT_ID}")

    assert listed.json()["items"][0]["name"] == "Launch"
    assert service.list_projects.await_args.kwargs["search"] == "lau"
    assert created.status_code == 201 and created.json()["can_edit"] is True
    assert service.create.await_args.args[1].backend == "auto"
    assert read.json()["id"] == str(PROJECT_ID)
    assert service.update.await_args.args[2].instructions == "x"
    assert changed.status_code == 200
    assert deleted.status_code == 204


async def test_explicit_files_choice_survives_the_automatic_default(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        created = await http.post("/api/v1/projects", json={"name": "Files", "backend": "state"})
    assert created.status_code == 201
    assert service.create.await_args.args[1].backend == "state"


async def test_workspace_part_route_decodes_a_bounded_multipart_slice(
    client: OpenClient,
    service: MagicMock,
) -> None:
    service.add_file_part = AsyncMock(
        return_value={"path": "data.bin", "received": 128 * 1024**2 + 1}
    )
    offset = 128 * 1024**2
    data = {
        "upload_id": str(uuid.uuid4()),
        "size": str(offset + 1),
        "offset": str(offset),
        "path": "data.bin",
    }
    async with client() as http:
        url = f"/api/v1/projects/{PROJECT_ID}/files/parts"
        response = await http.post(url, data=data, files={"file": ("part", b"x")})
        assert response.status_code == 200
        assert service.add_file_part.await_args.args[2].final
        invalid = await http.post(url, data=data, files={"file": ("part", b"xx")})
        assert invalid.status_code == 400
        service.add_file_part.assert_awaited_once()


async def test_an_empty_project_lists_as_the_projects_own_folder(client: OpenClient) -> None:
    async with client() as http:
        response = await http.get(f"/api/v1/projects/{PROJECT_ID}/files")
    body = response.json()
    assert body["scope"] == "project"
    assert body["owner_label"] == "This project"
    assert (body["items"], body["bytes_total"], body["bytes_limit"]) == ([], 0, None)


async def test_a_listing_names_each_file_and_the_container_holding_them(
    client: OpenClient, service: MagicMock
) -> None:
    row = MagicMock(backend="state", scope="project", bytes_total=12)
    contents = WorkspaceContents(
        entries=[{"path": "notes.md", "size": 12, "is_dir": False}],
        previews={"notes.md": "# Notes"},
    )
    service.files = AsyncMock(return_value=(MagicMock(), row, contents))
    async with client() as http:
        body = (await http.get(f"/api/v1/projects/{PROJECT_ID}/files")).json()
    assert body["backend"] == "state"
    assert body["owner_label"] == "This project, shared by every chat in it"
    assert body["items"][0] == {
        "path": "notes.md",
        "size": 12,
        "is_dir": False,
        "modified_at": None,
        "preview": "# Notes",
        "thumbnail": None,
    }
    assert body["bytes_limit"] is not None


async def test_files_are_read_uploaded_foldered_and_removed(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        raw = await http.get(
            f"/api/v1/projects/{PROJECT_ID}/files/raw", params={"path": "notes.md"}
        )
        named = await http.post(
            f"/api/v1/projects/{PROJECT_ID}/files",
            files={"file": ("in.csv", b"a,b", "text/csv")},
            data={"path": "data/in.csv"},
        )
        await http.post(
            f"/api/v1/projects/{PROJECT_ID}/files", files={"file": ("top.csv", b"a", "text/csv")}
        )
        folder = await http.post(f"/api/v1/projects/{PROJECT_ID}/folders", json={"path": "docs"})
        removed = await http.delete(f"/api/v1/projects/{PROJECT_ID}/files", params={"path": "docs"})

    assert raw.content == b"# Notes\n"
    assert named.status_code == 201 and named.json() == {"path": "data/in.csv"}
    assert service.add_file.await_args_list[0].kwargs == {"path": "data/in.csv", "data": b"a,b"}
    assert service.add_file.await_args_list[1].kwargs["path"] == "top.csv"
    assert folder.json() == {"path": "docs"}
    assert removed.status_code == 204
    assert service.remove.await_args.kwargs == {"path": "docs"}


async def test_a_projects_chats_are_listed_with_the_people_around_them(
    client: OpenClient, service: MagicMock
) -> None:
    chat = ProjectChatRead(
        id=uuid.uuid4(),
        title="Launch plan",
        project_id=PROJECT_ID,
        created_at=datetime(2026, 10, 17, tzinfo=UTC),
        owner=ChatPerson(user_id=uuid.uuid4(), name="Kacper"),
        seen_by=[
            ChatReader(
                user_id=uuid.uuid4(), name="Anna", read_at=datetime(2026, 10, 17, tzinfo=UTC)
            )
        ],
    )
    service.chats = AsyncMock(return_value=([chat], 1))
    async with client() as http:
        response = await http.get(
            f"/api/v1/projects/{PROJECT_ID}/chats", params={"skip": 50, "limit": 50}
        )
        too_many = await http.get(f"/api/v1/projects/{PROJECT_ID}/chats", params={"limit": 500})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["owner"]["name"] == "Kacper"
    assert body["items"][0]["seen_by"][0]["name"] == "Anna"
    assert body["items"][0]["working"] is None
    assert service.chats.await_args.args[1] == PROJECT_ID
    assert service.chats.await_args.kwargs == {"skip": 50, "limit": 50}
    assert too_many.status_code == 422


async def test_an_upload_is_read_no_further_than_one_byte_past_the_ceiling(
    client: OpenClient, service: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service refuses an over-large file by its length; the route never
    copies more than that length's worth of a body that declared none."""
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
    async with client() as http:
        await http.post(
            f"/api/v1/projects/{PROJECT_ID}/files",
            files={"file": ("big.bin", b"x" * (3 * 1024 * 1024))},
        )
    assert len(service.add_file.await_args.kwargs["data"]) == 1024 * 1024 + 1


async def test_project_file_moves_and_text_edits_keep_their_contract(
    client: OpenClient, service: MagicMock
) -> None:
    from app.schemas.project import ProjectFileText

    text = ProjectFileText(content="  notes\n", revision="a" * 64)
    service.move_path = AsyncMock(return_value="notes")
    service.editable_file = AsyncMock(return_value=text)
    service.edit_file = AsyncMock(return_value=text)
    async with client() as http:
        moved = await http.post(
            f"/api/v1/projects/{PROJECT_ID}/files/move",
            json={"source": "docs", "destination": "notes"},
        )
        read = await http.get(
            f"/api/v1/projects/{PROJECT_ID}/files/text", params={"path": "notes/a.md"}
        )
        saved = await http.put(
            f"/api/v1/projects/{PROJECT_ID}/files/text",
            params={"path": "notes/a.md"},
            json={"content": "  notes\n", "revision": "a" * 64},
        )
        invalid = await http.put(
            f"/api/v1/projects/{PROJECT_ID}/files/text",
            params={"path": "notes/a.md"},
            json={"content": "notes", "revision": "invalid"},
        )
    assert moved.status_code == 200 and moved.json() == {"path": "notes"}
    assert read.json()["content"] == "  notes\n"
    assert saved.json()["content"] == "  notes\n"
    assert service.edit_file.await_args.kwargs == {
        "path": "notes/a.md",
        "content": "  notes\n",
        "revision": "a" * 64,
    }
    assert invalid.status_code == 422


async def test_workspace_transfer_is_accepted_with_a_pollable_job(
    client: OpenClient, monkeypatch
) -> None:
    from app.schemas.project import ProjectWorkspaceMoveRead
    from app.services.project_workspace_transfer import ProjectWorkspaceTransferService

    job_id = uuid.uuid4()
    queued = AsyncMock(
        return_value=ProjectWorkspaceMoveRead(job_id=job_id, status="queued", target_name="Cloud")
    )
    monkeypatch.setattr(ProjectWorkspaceTransferService, "queue", queued)
    async with client() as http:
        response = await http.post(
            f"/api/v1/projects/{PROJECT_ID}/workspace-move", json={"backend": "state"}
        )
    assert response.status_code == 202
    assert response.json()["job_id"] == str(job_id)
    assert queued.call_args.args[2].backend == "state"


async def test_project_tracker_requires_explicit_publication_of_the_reviewed_version(
    client: OpenClient, monkeypatch
):
    from app.schemas.project_tracking import ProjectTrackingRead, ProjectTrackingReview
    from app.services.project_tracking import ProjectTrackingService

    agent_id, version_id = uuid.uuid4(), uuid.uuid4()
    review = ProjectTrackingReview(
        review_token="a" * 64,
        base_agent_id=agent_id,
        base_version_id=version_id,
        base_agent_name="Tracker",
        resources=["Project files"],
        accounts=[],
        unavailable_sources=[],
    )
    tracker = ProjectTrackingRead(
        id=uuid.uuid4(),
        project_id=PROJECT_ID,
        agent_id=agent_id,
        agent_version_id=version_id,
        table_id=uuid.uuid4(),
        trigger_id=uuid.uuid4(),
        conversation_id=None,
    )
    reviewed, create = AsyncMock(return_value=review), AsyncMock(return_value=tracker)
    monkeypatch.setattr(ProjectTrackingService, "get", AsyncMock(return_value=None))
    monkeypatch.setattr(ProjectTrackingService, "review", reviewed)
    monkeypatch.setattr(ProjectTrackingService, "create", create)
    root = f"/api/v1/projects/{PROJECT_ID}/tracking"
    data = {
        "base_agent_id": str(agent_id),
        "base_version_id": str(version_id),
        "source_review_token": "a" * 64,
        "publish_and_start": True,
        "agent_name": "Tracker",
        "table_name": "Tasks",
    }
    async with client() as http:
        absent = await http.get(root)
        response = await http.get(
            root + "/review",
            params={"base_agent_id": str(agent_id), "base_version_id": str(version_id)},
        )
        refused = await http.post(root, json={**data, "publish_and_start": False})
        created = await http.post(root, json=data)
    assert absent.status_code == 200 and absent.json() is None
    assert response.json()["resources"] == ["Project files"]
    assert refused.status_code == 422
    assert created.status_code == 201 and created.json()["table_id"] == str(tracker.table_id)
    assert reviewed.await_args.kwargs == {"agent_id": agent_id, "version_id": version_id}
    assert create.await_args.args[2].source_review_token == "a" * 64
    create.assert_awaited_once()


async def test_project_resource_routes_preserve_typed_refs_and_delegate_authorization(
    client: OpenClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.schemas.project_resource import ProjectResourceList
    from app.services.project_resources import ProjectResourceService

    listing = ProjectResourceList(items=[], total=0)
    service = MagicMock(
        list_resources=AsyncMock(return_value=listing),
        add=AsyncMock(return_value=listing),
        remove=AsyncMock(),
        set_entrypoint=AsyncMock(return_value=listing),
    )
    resource_id = uuid.uuid4()
    async with client(OrgRoleName.VIEWER) as http:
        app.dependency_overrides[deps.get_project_resource_service] = lambda: service
        listed = await http.get(f"/api/v1/projects/{PROJECT_ID}/resources?q=research")
        added = await http.post(
            f"/api/v1/projects/{PROJECT_ID}/resources",
            json={"resources": [{"kind": "agent", "resource_id": str(resource_id)}]},
        )
        removed = await http.delete(f"/api/v1/projects/{PROJECT_ID}/resources/agent/{resource_id}")
        selected = await http.patch(
            f"/api/v1/projects/{PROJECT_ID}/entrypoint", json={"workflow_id": None}
        )
        invalid = await http.post(
            f"/api/v1/projects/{PROJECT_ID}/resources", json={"resources": []}
        )
    assert listed.json() == {"items": [], "total": 0}
    assert service.list_resources.await_args.kwargs == {"search": "research"}
    assert added.status_code == selected.status_code == 200
    assert removed.status_code == 204 and invalid.status_code == 422
    assert service.add.await_args.args[2][0].resource_id == resource_id
    assert service.remove.await_args.args[2].kind.value == "agent"
    assert service.set_entrypoint.await_args.args[2] is None
    assert isinstance(deps.get_project_resource_service(MagicMock()), ProjectResourceService)


async def test_registry_http_filters_forward_the_selected_project(client: OpenClient):
    agents = MagicMock(
        list_agents=AsyncMock(return_value=([], 0)), list_labels=AsyncMock(return_value=([], []))
    )
    workflows = MagicMock(list=AsyncMock(return_value={"items": [], "total": 0}))
    async with client() as http:
        app.dependency_overrides[deps.get_agent_registry_service] = lambda: agents
        app.dependency_overrides[deps.get_workflow_registry_service] = lambda: workflows
        agent_response = await http.get("/api/v1/agents", params={"project_id": str(PROJECT_ID)})
        workflow_response = await http.get(
            "/api/v1/workflows", params={"project_id": str(PROJECT_ID)}
        )
    assert agent_response.status_code == workflow_response.status_code == 200
    assert agents.list_agents.await_args.kwargs["project_id"] == PROJECT_ID
    assert workflows.list.await_args.kwargs["project_id"] == PROJECT_ID


@pytest.mark.parametrize("backend", ["auto", "service", "state"])
async def test_explicit_project_backend_is_preserved_at_the_api_boundary(
    client: OpenClient, service: MagicMock, backend: str
) -> None:
    async with client() as http:
        response = await http.post("/api/v1/projects", json={"name": "Launch", "backend": backend})
    assert response.status_code == 201
    assert service.create.await_args.args[1].backend == backend
