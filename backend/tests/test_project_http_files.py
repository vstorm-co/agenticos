"""HTTP files follow the selected project's live access and storage limits."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace
from pydantic_ai_backends.workspaces import SandboxdWorkspace

from app.core.exceptions import AuthorizationError, BadRequestError, ExternalServiceError
from app.repositories import deployment_settings_repo
from app.services import project
from app.services.agent_runner import AgentRunnerService
from app.services.channels.attachments import workspace_snapshot
from app.services.file_limits import MIB
from app.services.sandbox_workspace import WorkspaceFlushFailure
from app.services.workspace_upload import WorkspaceChunk, WorkspacePart
from tests.test_run_project_workspace import setup as setup

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def selected(setup: SimpleNamespace, tmp_path: Path) -> SimpleNamespace:
    current = setup.guard.return_value
    current.backend = "service"
    opened = setup.service.open_project.return_value
    opened.workspace = Workspace(LocalWorkspaceBackend(tmp_path))
    opened.sandbox = MagicMock(spec=SandboxdWorkspace)
    await setup.selector.select(current.id)
    return setup


async def test_http_files_require_the_selected_project(selected: SimpleNamespace) -> None:
    port = selected.selector
    with pytest.raises(AuthorizationError):
        await port.save_http_chunk(uuid4(), None)
    with pytest.raises(AuthorizationError):
        await port.http_output(uuid4(), "result.pdf", BytesIO())
    port.granted_scopes = frozenset({"projects:read"})
    with pytest.raises(AuthorizationError):
        await port.save_http_chunk(port.project_id, None)
    selected.service.open_project.assert_not_awaited()


async def test_download_rechecks_project_after_preflight(selected: SimpleNamespace) -> None:
    current = selected.guard.return_value
    await selected.selector.save_http_chunk(current.id, None)
    chunk = WorkspaceChunk(uuid4(), "incoming/file.pdf", 3, 0, b"pdf")
    current.backend = "state"
    with pytest.raises(BadRequestError):
        await selected.selector.save_http_chunk(current.id, chunk)
    current.backend = "service"
    current.workspace_generation = uuid4()
    with pytest.raises(BadRequestError):
        await selected.selector.save_http_chunk(current.id, chunk)
    selected.service.open_project.assert_not_awaited()


async def test_download_obeys_project_quota(
    selected: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = selected.guard.return_value
    monkeypatch.setattr(project, "SandboxWorkspaceService", lambda _: selected.service)
    monkeypatch.setattr(project.ProjectService, "get", AsyncMock(return_value=current))
    touched = AsyncMock()
    monkeypatch.setattr(project.ProjectService, "_touched", touched)
    limit = AsyncMock(return_value=1)
    monkeypatch.setattr(deployment_settings_repo, "file_limit_mb", limit)
    with (tmp_path / "existing.bin").open("wb") as stream:
        stream.truncate(MIB)
    chunk = WorkspaceChunk(uuid4(), "incoming/file.pdf", 3, 0, b"pdf")
    with pytest.raises(BadRequestError, match="limit"):
        await selected.selector.save_http_chunk(current.id, chunk)
    assert not (tmp_path / chunk.path).exists()
    touched.assert_not_awaited()
    limit.return_value = 2
    await selected.selector.save_http_chunk(current.id, chunk)
    assert (tmp_path / chunk.path).read_bytes() == chunk.data
    touched.assert_awaited_once()


async def test_upload_reads_a_bounded_regular_output(
    selected: SimpleNamespace, tmp_path: Path
) -> None:
    port = selected.selector
    outputs = tmp_path / "outputs"
    outputs.mkdir()
    (tmp_path / "other.pdf").write_bytes(b"private")
    with pytest.raises(BadRequestError):
        await port.http_output(port.project_id, "../other.pdf", BytesIO())
    sheet = outputs / "sheet.pdf"
    sheet.write_bytes(b"\x00\xff\r\n")
    target = BytesIO()
    assert (
        await port.http_output(port.project_id, sheet.name, target)
        == sha256(sheet.read_bytes()).hexdigest()
    )
    assert target.read() == sheet.read_bytes()
    (outputs / "alias.pdf").symlink_to(sheet)
    with pytest.raises(BadRequestError):
        await port.http_output(port.project_id, "alias.pdf", BytesIO())
    with sheet.open("wb") as stream:
        stream.truncate(8 * MIB + 1)
    assert (
        await port.http_output(port.project_id, sheet.name, BytesIO())
        == sha256(sheet.read_bytes()).hexdigest()
    )


@pytest.mark.parametrize("paused", [True, False])
async def test_cleanup_only_removes_this_runs_downloads(
    selected: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, paused: bool
) -> None:
    current = selected.guard.return_value
    monkeypatch.setattr(project, "SandboxWorkspaceService", lambda _: selected.service)
    monkeypatch.setattr(project.ProjectService, "get", AsyncMock(return_value=current))
    monkeypatch.setattr(project.ProjectService, "_touched", AsyncMock())
    monkeypatch.setattr(deployment_settings_repo, "file_limit_mb", AsyncMock(return_value=10))
    port = selected.selector
    (tmp_path / "temporary").mkdir()
    other = tmp_path / "temporary" / "other"
    other.write_bytes(b"retained")
    workspace = selected.service.open_project.return_value.workspace
    before = await workspace_snapshot(workspace)
    assert before is not None
    scratch = "temporary/first.pdf"
    kept = "uploads/second.pdf"
    for name in (scratch, kept):
        await port.save_http_chunk(
            current.id, WorkspaceChunk(uuid4(), name, 3, 0, b"abc", http_slot=1)
        )
    (tmp_path / "report.txt").write_text("generated report")
    prepared = SimpleNamespace(
        automatic_outbound=True,
        project_workspace=port,
        workspace=SimpleNamespace(workspace=workspace, scope="project"),
        workspace_at_start=before,
        outbound=[],
        outbound_refused=[],
    )
    await AgentRunnerService._collect_outbound(prepared)
    assert [attachment.filename for attachment in prepared.outbound] == ["report.txt"]
    assert not prepared.outbound_refused
    assert {scratch, "./" + scratch, await workspace.resolve(scratch)} <= port.imported_paths[
        "project"
    ]
    assert (tmp_path / scratch).exists()
    await port.close_agent(keep_spills=paused)
    assert not (tmp_path / scratch).exists()
    assert other.read_bytes() == b"retained"
    assert (tmp_path / kept).read_bytes() == b"abc"


async def test_batch_uses_distinct_staging_slots_without_weakening_browser_guard(
    selected: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import workspace_upload

    monkeypatch.setattr(workspace_upload, "PART_BYTES", 4)
    workspace = selected.service.open_project.return_value.workspace

    async def put(slot: int, offset: int) -> None:
        chunk = WorkspaceChunk(
            ids[slot], f"temporary/{slot}.pdf", 8, offset, b"abcd", http_slot=slot
        )
        await workspace_upload.write_workspace_part(
            workspace, selected.ctx, binding="project", target=chunk.path, part=chunk
        )

    ids = [uuid4() for _ in range(5)]
    for offset in (0, 4):
        for slot in range(4):
            await put(slot, offset)
    assert all((tmp_path / "temporary" / f"{n}.pdf").read_bytes() == b"abcdabcd" for n in range(4))
    with pytest.raises(BadRequestError, match="slot"):
        await put(4, 0)


async def test_cleanup_skips_replaced_workspace(selected: SimpleNamespace) -> None:
    current = selected.guard.return_value
    selected.selector._http_scratch[(current.id, uuid4())] = {"temporary/test"}
    await selected.selector.close_agent(keep_spills=False)
    selected.service.open_project.assert_not_awaited()


async def test_empty_and_hardlinked_outputs_are_refused(
    selected: SimpleNamespace, tmp_path: Path
) -> None:
    folder = tmp_path / "outputs"
    folder.mkdir()
    empty = folder / "empty"
    empty.touch()
    port = selected.selector
    with pytest.raises(BadRequestError, match="non-empty"):
        await port.http_output(port.project_id, "empty", BytesIO())
    empty.write_bytes(b"data")
    (folder / "link").hardlink_to(empty)
    with pytest.raises(BadRequestError, match="Could not read"):
        await port.http_output(port.project_id, "link", BytesIO())


async def test_an_oversized_output_is_refused_before_it_is_read(
    selected: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "outputs"
    folder.mkdir()
    with (folder / "sparse.bin").open("wb") as stream:
        stream.truncate(100 * MIB + 1)
    read = AsyncMock()
    monkeypatch.setattr(Workspace, "read_bytes", read)
    port = selected.selector
    with pytest.raises(BadRequestError, match="100 MB"):
        await port.http_output(port.project_id, "sparse.bin", BytesIO())
    read.assert_not_awaited()


async def test_short_output_chunk_is_never_sent(
    selected: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.workspace_http import snapshot_output

    folder = tmp_path / "outputs"
    folder.mkdir()
    (folder / "result").write_bytes(b"three")
    workspace = selected.service.open_project.return_value.workspace
    monkeypatch.setattr(Workspace, "read_bytes", AsyncMock(return_value=b"x"))
    with pytest.raises(BadRequestError, match="Incomplete"):
        await snapshot_output(workspace, "result", BytesIO())
    assert not list((tmp_path / ".agenticos/uploads").iterdir())


async def test_cleanup_refuses_replaced_directory(
    selected: SimpleNamespace, tmp_path: Path
) -> None:
    from app.services.workspace_http import remove_downloads

    workspace = selected.service.open_project.return_value.workspace
    folder = tmp_path / "temporary" / "test"
    folder.mkdir(parents=True)
    keep = folder / "another"
    keep.write_bytes(b"project")
    with pytest.raises(BadRequestError, match="clean up"):
        await remove_downloads(workspace, {"temporary/test"})
    assert keep.read_bytes() == b"project"


async def test_independent_downloads_share_capacity_and_release_cancelled_parts(
    selected: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import workspace_upload

    monkeypatch.setattr(workspace_upload, "PART_BYTES", 4)
    workspace = selected.service.open_project.return_value.workspace
    ids = [uuid4() for _ in range(5)]

    async def part(index: int, offset: int = 0, *, cancel: bool = False) -> None:
        # Independent runs all start with worker zero.
        chunk = WorkspaceChunk(
            ids[index],
            f"temporary/{index}.pdf",
            8,
            offset,
            b"" if cancel else b"abcd",
            cancel=cancel,
            http_slot=0,
        )
        await workspace_upload.write_workspace_part(
            workspace, selected.ctx, binding="project", target=chunk.path, part=chunk
        )

    for index in range(4):
        await part(index)
    with pytest.raises(BadRequestError, match="Could not save"):
        await part(4)
    await part(1, cancel=True)
    await part(4)
    for index in (4, 0, 3, 2):
        await part(index, 4)
        assert (tmp_path / "temporary" / f"{index}.pdf").read_bytes() == b"abcdabcd"
    assert not (tmp_path / "temporary/1.pdf").exists()
    assert not list((tmp_path / ".agenticos/uploads").iterdir())


async def test_cleanup_reports_lost_access_after_cleaning_the_next_project(
    selected: SimpleNamespace, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    port = selected.selector
    current = selected.guard.return_value
    lost = (uuid4(), uuid4())
    port._http_scratch[lost] = {"temporary/unreachable.pdf"}
    port._http_scratch[(current.id, current.workspace_generation)] = {"temporary/second.pdf"}
    second = tmp_path / "temporary/second.pdf"
    second.parent.mkdir()
    second.write_bytes(b"pdf")
    selected.guard.side_effect = [AuthorizationError(message="Access revoked", details={}), current]
    await port.close_agent(keep_spills=False)
    assert "Temporary HTTP downloads were left behind" in caplog.text
    assert "Access revoked" in caplog.text
    assert not second.exists()
    assert list(port._http_scratch) == [lost]


def test_browser_cannot_use_the_small_http_chunk_path() -> None:
    with pytest.raises(BadRequestError, match="Invalid file size"):
        WorkspacePart(uuid4(), "input.pdf", 3, 0, b"pdf")


async def test_a_failed_cleanup_is_logged_and_does_not_fail_the_run(
    selected: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    port = selected.selector
    current = selected.guard.return_value
    key = (current.id, current.workspace_generation)
    port._http_scratch[key] = {"temporary/download.pdf"}
    error = ExternalServiceError(message="Cleanup failed to persist", details={})
    selected.service.close.return_value = WorkspaceFlushFailure(error=error)
    await port.close_agent(keep_spills=False)
    assert "Temporary HTTP downloads were left behind" in caplog.text
    assert "Cleanup failed to persist" in caplog.text
    assert key in port._http_scratch
