"""Project selections, import remapping and workspace file isolation."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agents.spec import AgentSpec
from app.core.exceptions import BadRequestError
from app.core.permissions import Perm
from app.db.models.project_resource import ProjectResourceKind
from app.schemas.resource_bundle import BundleContentLayer as Layer
from app.schemas.resource_bundle import BundleDownloadCreate, BundleImportChoice
from app.schemas.resource_bundle import BundleResourceKind as Kind
from app.schemas.workflow import WorkflowSettings
from app.services.file_storage import LocalFileStorage
from app.services.portability import transfers
from app.services.portability.content import ProjectContent
from app.services.portability.contracts import require_project_root
from app.services.portability.facade import PortabilityService
from app.services.portability.file_bundle import hydrate_text
from app.services.portability.projects import check_files, create_project, export_files
from app.services.portability.snapshots import agent_snapshot
from app.services.portability.transfers import _read_zip, _write_zip
from app.services.project import ProjectService
from app.services.project_resources import ProjectResourceService
from app.worker.jobs import PortableTransferPayload
from tests.test_portability_flow import actor, receipts, request_for
from tests.test_portability_transfers import _row

pytestmark = pytest.mark.anyio


async def test_import_without_resources_creates_only_the_project(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = uuid4()
    create = AsyncMock(return_value=SimpleNamespace(id=project_id))
    add = AsyncMock()
    entry = AsyncMock()
    monkeypatch.setattr(ProjectService, "create", create)
    monkeypatch.setattr(ProjectResourceService, "add", add)
    monkeypatch.setattr(ProjectResourceService, "set_entrypoint", entry)
    identity = await create_project(
        mock_db_session, actor(), ProjectContent(name="Empty"), new_default=False
    )
    assert identity == project_id
    add.assert_not_awaited()
    entry.assert_not_awaited()


async def test_project_zip_rebinds_links_and_keeps_drafts_inactive(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ctx = actor()
    project, agent, workflow, app = uuid4(), uuid4(), uuid4(), uuid4()
    source = SimpleNamespace(
        id=project,
        name="Demo",
        description=None,
        instructions="Check carefully",
        secret="DO NOT COPY",
    )
    sandbox, destination_sandbox = uuid4(), uuid4()
    lookup = AsyncMock(return_value=SimpleNamespace(id=sandbox, name="Source sandbox"))
    monkeypatch.setattr("app.services.portability.sources.SandboxConnectionService.get", lookup)
    get = AsyncMock(return_value=source)
    monkeypatch.setattr(ProjectService, "get", get)
    monkeypatch.setattr(
        ProjectService,
        "read",
        AsyncMock(
            return_value=SimpleNamespace(
                default_agent_id=agent, sandbox_connection_id=sandbox, runtime="python"
            )
        ),
    )
    links = [
        SimpleNamespace(resource_id=uid, kind=kind, is_entrypoint=uid == workflow)
        for uid, kind in (
            (agent, ProjectResourceKind.AGENT),
            (workflow, ProjectResourceKind.WORKFLOW),
            (app, ProjectResourceKind.APP),
        )
    ]
    listing = AsyncMock(return_value=SimpleNamespace(items=links, total=len(links)))
    monkeypatch.setattr(ProjectResourceService, "list_resources", listing)
    monkeypatch.setattr(
        "app.services.portability.sources.AgentRegistryService.get",
        AsyncMock(return_value=SimpleNamespace(id=agent, name="Demo", draft_spec={"name": "Demo"})),
    )
    monkeypatch.setattr(
        "app.services.portability.sources.WorkflowRegistryService.get",
        AsyncMock(
            return_value=SimpleNamespace(
                id=workflow,
                name="Steps",
                description=None,
                draft_graph=None,
                tags=[],
                settings=WorkflowSettings(),
            )
        ),
    )
    monkeypatch.setattr(
        "app.services.portability.sources.ArtifactService.get",
        AsyncMock(return_value=SimpleNamespace(id=app, title="Portal")),
    )
    monkeypatch.setattr("app.services.portability.sources.export_app", AsyncMock(return_value=None))
    service = PortabilityService(mock_db_session)
    root = f"project/{project}"
    options = BundleDownloadCreate(
        resources={
            root: frozenset({Layer.DEFINITION, Layer.PROJECT_FILES}),
            f"agent/{agent}": frozenset({Layer.DEFINITION}),
        }
    )
    body = b"binary\x00file"
    read = AsyncMock(return_value=body)
    monkeypatch.setattr(ProjectService, "file_bytes", read)
    contents = SimpleNamespace(
        entries=[
            {"path": "/docs", "is_dir": True},
            {"path": "/docs/empty/", "is_dir": True},
            {"path": "/docs/input.bin", "is_dir": False},
        ],
        unreadable_reason=None,
        truncated=False,
    )
    monkeypatch.setattr(ProjectService, "files", AsyncMock(return_value=(None, None, contents)))
    bundle, staged = await service.selected_agent(
        ctx,
        project,
        options,
        root_kind=Kind.PROJECT,
        asset_directory=tmp_path,
        project_paths=("docs/input.bin", "docs/empty/", "docs/"),
    )
    get.assert_awaited_with(ctx, project, perm=Perm.PROJECTS_EDIT)
    read.assert_awaited_once_with(ctx, project, path="docs/input.bin")
    assert "DO NOT COPY" not in bundle.model_dump_json()
    assert len(bundle.resources) == 5 and bundle.agenticos_version
    exported = next(item for item in bundle.resources if item.key == root)
    assert exported.definition is not None
    assert exported.definition["source_runtime"] == "python"
    restricted = replace(ctx, key_scopes=frozenset({Perm.PROJECTS_EDIT}))
    scoped = await service.sources.read(restricted, exported)
    assert scoped.definition is not None
    assert "sandbox_connection_id" not in scoped.definition
    assert "source_runtime" not in scoped.definition
    sandbox_key = f"sandbox_connection/{sandbox}"
    assert any(ref.target == sandbox_key for ref in exported.references)
    assert next(item for item in bundle.resources if item.key == sandbox_key).definition is None
    assert len(bundle.assets) == 3
    assert {a.name for a in bundle.assets if a.is_directory} == {"docs", "docs/empty"}
    original = next(a for a in bundle.assets if not a.is_directory)
    assert "is_directory" not in original.model_dump()
    invalid = original.model_copy(update={"is_directory": True})
    with pytest.raises(ValidationError, match="directory markers"):
        type(bundle).model_validate({**bundle.model_dump(), "assets": [invalid]})
    with pytest.raises(BadRequestError, match="cannot contain"):
        check_files((original, original.model_copy(update={"name": "docs"})), 100)
    assert hydrate_text(bundle, staged).resources == bundle.resources
    path = tmp_path / "test.zip"
    _write_zip(path, bundle, staged)
    folder = tmp_path / "output"
    folder.mkdir()
    target, files = _read_zip(path, folder)
    assert target == bundle
    require_project_root(target)
    with pytest.raises(BadRequestError, match="ZIP"):
        await service.download_project(ctx, project, options)
    inline = await service.download_project(
        ctx, project, BundleDownloadCreate(resources={root: frozenset({Layer.DEFINITION})})
    )
    preview = await service.preview_project(ctx, inline.decode())
    assert preview.bundle.roots == (root,)
    request = request_for(target)
    lookup.return_value = SimpleNamespace(id=destination_sandbox, name="Destination sandbox")
    request.choices[sandbox_key] = BundleImportChoice(
        action="reuse", destination_id=destination_sandbox
    )
    new_project, new_agent, new_workflow = uuid4(), uuid4(), uuid4()
    request.choices[f"workflow/{workflow}"] = BundleImportChoice(
        action="reuse", destination_id=new_workflow
    )
    monkeypatch.setattr(
        "app.services.portability.sources.WorkflowRegistryService.get",
        AsyncMock(return_value=SimpleNamespace(id=new_workflow, name="Destination")),
    )
    receipts(monkeypatch)
    monkeypatch.setattr(
        "app.services.portability.facade.AgentRegistryService.create",
        AsyncMock(return_value=SimpleNamespace(id=new_agent)),
    )
    created = SimpleNamespace(id=new_project, default_agent_id=None)
    create = AsyncMock(return_value=created)
    add = AsyncMock()
    entry = AsyncMock()
    monkeypatch.setattr(ProjectService, "create", create)
    monkeypatch.setattr(ProjectResourceService, "add", add)
    monkeypatch.setattr(ProjectResourceService, "set_entrypoint", entry)
    attach = AsyncMock()
    receipt = await service.import_project(
        ctx, request.model_copy(update={"bundle": target.model_copy(update={"assets": ()})})
    )
    assert receipt.roots[root] == new_project
    assert receipt.reused[sandbox_key] == destination_sandbox
    assert created.default_agent_id == new_agent
    assert create.await_args is not None
    data = create.await_args.args[1]
    assert (
        data.backend == "state"
        and data.sandbox_connection_id is None
        and data.visibility == "private"
        and data.instructions == "Check carefully"
    )
    entry.assert_awaited_once_with(ctx, new_project, new_workflow)
    assert add.await_args is not None
    assert {item.resource_id for item in add.await_args.args[2]} == {new_agent, new_workflow}
    assert receipt.skipped == (f"app/{app}",)
    create_folder = AsyncMock()
    monkeypatch.setattr(ProjectService, "add_folder", create_folder)
    monkeypatch.setattr(ProjectService, "add_file", attach)
    row = _row(ctx)
    row.phase = "apply"
    row.source_path = "project.zip"
    row.source_bytes = path.stat().st_size
    row.source_sha256 = sha256(path.read_bytes()).hexdigest()
    row.choices = request.model_dump(mode="json")["choices"]
    storage = LocalFileStorage(tmp_path / "storage")
    assert row.source_path is not None
    await storage.save_at(row.source_path, path.read_bytes())
    transfer = transfers.PortableTransferService(mock_db_session, storage=storage)
    monkeypatch.setattr(transfers.operations, "get_for_worker", AsyncMock(return_value=row))
    monkeypatch.setattr(transfers.operations, "save", AsyncMock())
    monkeypatch.setattr(transfer, "context", AsyncMock(return_value=ctx))
    monkeypatch.setattr(transfer, "_fence", AsyncMock())
    await transfer.run(
        PortableTransferPayload(
            operation_id=row.id, organization_id=ctx.organization_id, revision=row.revision
        ),
        attempt=1,
    )
    assert row.status == "ready"
    attach.assert_awaited_once_with(ctx, new_project, path="docs/input.bin", data=body)
    assert [call.kwargs["path"] for call in create_folder.await_args_list] == ["docs", "docs/empty"]
    for unavailable in ("missing/", "docs/input.bin/"):
        with pytest.raises(BadRequestError, match="complete project listing"):
            await export_files(
                mock_db_session, ctx, target.resources[0], (unavailable,), folder, budget=100
            )
    contents.truncated = True
    with pytest.raises(BadRequestError, match="complete project listing"):
        await export_files(
            mock_db_session, ctx, target.resources[0], ("docs/",), folder, budget=100
        )
    with pytest.raises(BadRequestError, match="500 linked"):
        listing.return_value = SimpleNamespace(total=500)
        await service.export_resource(ctx, Kind.PROJECT, project)
    with pytest.raises(BadRequestError, match="project root"):
        require_project_root(agent_snapshot(AgentSpec(name="No project"), source_id=agent))
    for paths in ((), (".env",), ("a/../b",), ("same", "same"), ("docs/", "docs")):
        with pytest.raises(BadRequestError):
            await export_files(mock_db_session, ctx, target.resources[0], paths, folder, budget=100)
    with pytest.raises(BadRequestError, match="transfer limits"):
        await export_files(mock_db_session, ctx, target.resources[0], ("file",), folder, budget=1)
    with pytest.raises(BadRequestError, match="transfer limit"):
        check_files(target.assets, 1)
    with pytest.raises(BadRequestError, match="500 files"):
        check_files(target.assets * 501, 10000)


async def test_project_entrypoint_must_be_linked_and_cannot_be_an_app_root(
    mock_db_session: AsyncMock,
) -> None:
    with pytest.raises(ValidationError, match="main workflow must be linked"):
        ProjectContent(name="Demo", main_workflow_id=uuid4(), workflows=(uuid4(),))
    with pytest.raises(BadRequestError, match="root"):
        await PortabilityService(mock_db_session).export_resource(actor(), Kind.APP, uuid4())
