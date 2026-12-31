"""Exercise the actual container assembly script with disposable, synthetic data."""

from contextlib import asynccontextmanager
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import UploadFile
from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace
from pydantic_ai_backends.workspaces import SandboxdWorkspace
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.v1 import conversations, projects
from app.api.routes.v1._workspace_bytes import read_workspace_part
from app.core.exceptions import BadRequestError, ExternalServiceError
from app.repositories import chat_file_repo, deployment_settings_repo
from app.services import workspace_upload as module
from app.services.authz.types import Credential, Execution, Principal
from app.services.project import ProjectService
from app.services.sandbox_workspace import SandboxWorkspaceService, WorkspaceFlushFailure
from app.services.workspace_upload import WorkspacePart, write_workspace_part

pytestmark = pytest.mark.anyio
GIB = 1024**3


@pytest.fixture
def actor():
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


@pytest.fixture
def part(monkeypatch):
    monkeypatch.setattr(module, "DIRECT_BYTES", 4)
    monkeypatch.setattr(module, "PART_BYTES", 4)
    transfer = uuid4()

    def make(offset=0, data=b"abcd", name="data/file.csv", cancel=False):
        return WorkspacePart(transfer, name, 9, offset, data, cancel)

    return make


@pytest.mark.parametrize(
    ("size", "offset", "length"),
    [
        (100 * 1024**2, 0, 1),
        (3 * GIB, 1, 1),
        (3 * GIB, -1, 1),
        (3 * GIB, 3 * GIB, 1),
        (3 * GIB, 0, 2),
        (3 * GIB, 0, 8 * 1024**2 + 1),
        (2**53, 0, 1),
    ],
)
def test_invalid_parts(size, offset, length):
    with pytest.raises(BadRequestError):
        WorkspacePart(uuid4(), "data", size, offset, b"a" * length)


async def test_exact_three_gib_request_never_reads_more_than_one_part():
    source = BytesIO(b"a" * (module.PART_BYTES + 32))
    with pytest.raises(BadRequestError):
        await read_workspace_part(uuid4(), "data", 3 * GIB, 0, UploadFile(source), False)
    assert source.tell() == module.PART_BYTES + 1
    source.seek(0)
    part = await read_workspace_part(
        uuid4(),
        "data",
        3 * GIB,
        3 * GIB - module.PART_BYTES,
        UploadFile(BytesIO(b"a" * module.PART_BYTES)),
        False,
    )
    assert part.final and part.check_quota


async def test_sparse_three_gib_final_chunk(tmp_path, actor):
    """Large offsets must not allocate the preceding three GiB in the API."""
    workspace = Workspace(LocalWorkspaceBackend(tmp_path))
    upload_id = uuid4()
    size = 3 * GIB
    chunk = b"x" * module.PART_BYTES

    async def put(offset):
        part = WorkspacePart(upload_id, "file.bin", size, offset, chunk)
        return await write_workspace_part(
            workspace, actor, binding="project", target=part.path, part=part
        )

    await put(0)
    (staged,) = (tmp_path / ".agenticos/uploads").iterdir()
    with staged.open("r+b") as output:
        output.truncate(size - module.PART_BYTES)
    final = await put(size - module.PART_BYTES)
    assert final.received == size
    assert (tmp_path / final.path).stat().st_size == size
    with (tmp_path / final.path).open("rb") as stream:
        assert stream.read(8) == b"x" * 8
        stream.seek(-8, 2)
        assert stream.read(8) == b"x" * 8


async def test_only_complete_files_visible_and_replays_do_not_append_twice(tmp_path, actor, part):
    workspace = Workspace(LocalWorkspaceBackend(tmp_path))

    async def put(piece, ctx=actor):
        return await write_workspace_part(
            workspace, ctx, binding="project", target=piece.path, part=piece
        )

    assert (await put(part())).received == 4
    assert (await put(part())).received == 4
    other = Principal(
        user_id=uuid4(),
        organization_id=actor.organization_id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    for item, caller in [
        (part(4, b"efgh"), other),
        (part(4, b"efgh"), replace(actor, api_key_id=uuid4())),
        (part(8, b"i"), actor),
        (part(0, b"xxxx"), actor),
    ]:
        with pytest.raises(BadRequestError):
            await put(item, caller)
    assert not (tmp_path / "data/file.csv").exists()
    assert (await put(part(4, b"efgh"))).received == 8
    assert (await put(part(8, b"i"))).received == 9
    with pytest.raises(BadRequestError):
        await put(part())
    assert (tmp_path / "data/file.csv").read_bytes() == b"abcdefghi"
    assert not list((tmp_path / ".agenticos/uploads").iterdir())


async def test_abort_only_removes_matching_staging_and_linked_parents_refuse(tmp_path, actor, part):
    workspace = Workspace(LocalWorkspaceBackend(tmp_path))

    async def put(piece):
        return await write_workspace_part(
            workspace, actor, binding="x", target=piece.path, part=piece
        )

    await put(part())
    assert (await put(part(4, b"", cancel=True))).received == 0
    assert not list((tmp_path / ".agenticos/uploads").iterdir())
    (tmp_path / "alias").symlink_to(tmp_path / "data", target_is_directory=True)
    with pytest.raises(BadRequestError):
        await put(part(name="alias/input.csv"))
    assert not (tmp_path / "data/input.csv").exists()


async def test_project_authority_limits_and_publication(tmp_path, actor, part, monkeypatch):
    db = MagicMock(spec=AsyncSession)
    service = ProjectService(db)
    project = SimpleNamespace(id=uuid4(), workspace_generation=uuid4(), backend="state")
    service.get = AsyncMock(return_value=project)
    service._touched = AsyncMock()
    opened = SimpleNamespace(sandbox=None, workspace=Workspace(LocalWorkspaceBackend(tmp_path)))
    service.workspaces.open_project = AsyncMock(return_value=opened)
    service.workspaces.close = AsyncMock(return_value=None)

    async def put(piece):
        return await projects.upload_project_part(project.id, service, actor, piece)

    with pytest.raises(BadRequestError):
        await put(part())
    service.workspaces.open_project.assert_not_called()
    project.backend = "service"
    with pytest.raises(BadRequestError):
        await put(part())
    opened.sandbox = MagicMock(spec=SandboxdWorkspace)
    limit = AsyncMock(return_value=1)
    monkeypatch.setattr(deployment_settings_repo, "file_limit_mb", limit)
    await put(part())
    await put(part(4, b"efgh"))
    service._touched.assert_not_awaited()
    (tmp_path / "another").write_bytes(b"x" * 1024**2)
    with pytest.raises(BadRequestError, match="limit"):
        await put(part(8, b"i"))
    assert not (tmp_path / "data/file.csv").exists()
    limit.return_value = None
    assert (await put(part(8, b"i"))).path == "data/file.csv"
    service._touched.assert_awaited_once()
    service.workspaces.close.return_value = WorkspaceFlushFailure(
        error=ExternalServiceError(message="close failure")
    )
    with pytest.raises(ExternalServiceError):
        await put(part(0, b"", cancel=True))


async def test_chat_uses_own_session_and_counts_against_ordinary_attachments(
    tmp_path, actor, part, monkeypatch
):
    db = MagicMock(spec=AsyncSession)
    service = SandboxWorkspaceService(db)
    chat_id = uuid4()
    chat = SimpleNamespace(container_upload_bytes=0)
    row = SimpleNamespace(
        id=uuid4(),
        backend="service",
        scope="conversation",
        connection_id=uuid4(),
        session_id="s",
        project_id=None,
    )
    service._conversation_workspace = AsyncMock(return_value=None)

    async def put(piece):
        return await conversations.upload_chat_part(chat_id, service, actor, piece)

    with pytest.raises(BadRequestError):
        await put(part())
    service._conversation_workspace.return_value = row
    row.scope = "project"
    with pytest.raises(BadRequestError):
        await put(part())
    row.scope = "conversation"

    @asynccontextmanager
    async def recorded(ctx, conversation_id, ref):
        assert ctx == actor and conversation_id == chat_id
        assert ref.provider == f"sandboxd:{row.connection_id}" and ref.id == row.session_id
        yield Workspace(LocalWorkspaceBackend(tmp_path))

    service.open_recorded = recorded
    monkeypatch.setattr(chat_file_repo, "lock_upload", AsyncMock(return_value=chat))
    limit = AsyncMock(return_value=1)
    monkeypatch.setattr(deployment_settings_repo, "file_limit_mb", limit)
    db.scalar.return_value = 1024**2 - 8
    with pytest.raises(BadRequestError, match="limit"):
        await put(part())
    db.scalar.return_value = 1024**2 - 9
    assert (await put(part())).received == 4
    assert (await put(part(4, b"efgh"))).received == 8
    assert chat.container_upload_bytes == 0
    limit.return_value = None
    saved = await put(part(8, b"i"))
    assert saved.path.startswith("uploads/") and saved.path.count("/") == 1
    assert (tmp_path / saved.path).read_bytes() == b"abcdefghi"
    assert chat.container_upload_bytes == 9
