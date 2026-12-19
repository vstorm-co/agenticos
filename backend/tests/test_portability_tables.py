"""Configuration-only and opt-in record round trips for portable tables."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError
from app.db.models.project_resource import ProjectResourceKind
from app.schemas.resource_bundle import BundleContentLayer as Layer
from app.schemas.resource_bundle import BundleDownloadCreate, BundleResource
from app.schemas.resource_bundle import BundleResourceKind as Kind
from app.schemas.virtual_table import ColumnDef, OptionDef, RecordCreate, TableRead
from app.services.portability import tables
from app.services.portability.contracts import definition_model
from app.services.portability.facade import PortabilityService
from app.services.portability.tables import (
    TableContent,
    create_table,
    export_records,
    table_content,
)
from app.services.project import ProjectService
from app.services.project_resources import ProjectResourceService
from app.services.virtual_tables import VirtualTableService
from tests.test_portability_flow import actor, receipts, request_for

pytestmark = pytest.mark.anyio


def sample() -> TableRead:
    option = OptionDef(id=uuid4(), label="Pending")
    return TableRead(
        id=uuid4(),
        name="Requests",
        created_at=datetime.now(UTC),
        schema_version=3,
        visibility="private",
        can_manage=True,
        columns=[
            ColumnDef(
                id=uuid4(),
                label="Status",
                type="single_select",
                options=[option],
                default=str(option.id),
            ),
            ColumnDef(id=uuid4(), label="Note", type="text"),
        ],
    )


async def test_project_tables_default_to_schema_only(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ctx = actor()
    project = uuid4()
    source = sample()
    target = sample()
    service = PortabilityService(mock_db_session)
    monkeypatch.setattr(
        ProjectService,
        "get",
        AsyncMock(
            return_value=SimpleNamespace(id=project, name="Demo", description=None, instructions="")
        ),
    )
    monkeypatch.setattr(
        ProjectService,
        "read",
        AsyncMock(
            return_value=SimpleNamespace(
                default_agent_id=None, sandbox_connection_id=None, runtime=None
            )
        ),
    )
    link = SimpleNamespace(
        kind=ProjectResourceKind.TABLE, resource_id=source.id, is_entrypoint=False
    )
    monkeypatch.setattr(
        ProjectResourceService,
        "list_resources",
        AsyncMock(return_value=SimpleNamespace(items=[link], total=1)),
    )
    monkeypatch.setattr(VirtualTableService, "describe_table", AsyncMock(return_value=source))
    values = {
        str(source.columns[0].id): str(source.columns[0].options[0].id),
        str(source.columns[1].id): "original",
    }
    page = SimpleNamespace(
        items=[SimpleNamespace(id=uuid4(), values=values, external_id="one")], has_more=False
    )
    read = AsyncMock(return_value=page)
    monkeypatch.setattr(VirtualTableService, "list_records", read)
    table_key = f"table/{source.id}"
    selection = BundleDownloadCreate(
        resources={
            f"project/{project}": frozenset({Layer.DEFINITION}),
            table_key: frozenset({Layer.DEFINITION}),
        }
    )
    body = await service.download_project(ctx, project, selection)
    assert b"Requests" in body and b"original" not in body
    read.assert_not_awaited()
    selection.resources[table_key] |= {Layer.TABLE_ROWS}
    with pytest.raises(BadRequestError, match="ZIP"):
        await service.download_project(ctx, project, selection)
    bundle, _ = await service.selected_agent(
        ctx, project, selection, root_kind=Kind.PROJECT, asset_directory=tmp_path
    )
    assert "original" in bundle.model_dump_json()
    created = AsyncMock(return_value=target)
    write = AsyncMock(return_value=SimpleNamespace(created=1))
    monkeypatch.setattr(VirtualTableService, "create_table", created)
    monkeypatch.setattr(VirtualTableService, "create_records", write)
    create_project = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(ProjectResourceService, "create_with_resources", create_project)
    receipts(monkeypatch)
    await service.import_project(ctx, request_for(bundle))
    assert created.await_args is not None
    data = created.await_args.args[1]
    assert data.visibility == "private" and data.columns[0].default == "Pending"
    assert data.columns[0].id is None and data.columns[0].options[0].id is None
    assert write.await_args is not None
    assert write.await_args.args[2].records[0].values == {
        str(target.columns[0].id): str(target.columns[0].options[0].id),
        str(target.columns[1].id): "original",
    }
    assert create_project.await_args is not None
    [link] = create_project.await_args.kwargs["resources"]
    assert link.resource_id == target.id

    from app.services.portability.transfers import PortableTransferService

    transfer = PortableTransferService(mock_db_session)
    ready = SimpleNamespace(
        direction="export",
        status="ready",
        output_path="copy.zip",
        manifest=bundle.model_dump(mode="json"),
    )
    monkeypatch.setattr(transfer, "_owned", AsyncMock(return_value=ready))
    monkeypatch.setattr(
        VirtualTableService,
        "describe_table",
        AsyncMock(return_value=source.model_copy(update={"can_manage": False})),
    )
    with pytest.raises(AuthorizationError, match="management access"):
        await transfer.download(ctx, uuid4())


async def test_unavailable_schema_and_refused_rows(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sample()
    target = sample()
    ctx = actor()
    content = table_content(source)
    assert content is not None
    assert table_content(source.model_copy(update={"can_manage": False})) is None
    external = ColumnDef(id=uuid4(), label="User", type="user")
    assert table_content(source.model_copy(update={"columns": [external]})) is None
    for columns in [
        [external],
        source.columns * 2,
        [ColumnDef(id=uuid4(), label="ID", type="autonumber")],
    ]:
        with pytest.raises(ValidationError):
            TableContent(name="Example", columns=columns, records=[])
    resource = BundleResource(
        key=f"table/{source.id}",
        kind=Kind.TABLE,
        source_id=source.id,
        name="Example",
        definition=content.model_dump(mode="json"),
        included=frozenset({Layer.DEFINITION, Layer.TABLE_ROWS}),
    )
    with pytest.raises(BadRequestError, match="declared"):
        definition_model(resource)
    with pytest.raises(BadRequestError, match="cannot export"):
        await export_records(mock_db_session, ctx, resource.model_copy(update={"source_id": None}))
    monkeypatch.setattr(VirtualTableService, "create_table", AsyncMock(return_value=target))
    monkeypatch.setattr(
        VirtualTableService, "create_records", AsyncMock(return_value=SimpleNamespace(created=0))
    )
    for values, match in [
        ({"foreign": "value"}, "unknown"),
        ({str(source.columns[0].id): "missing"}, "unavailable"),
        ({}, "refused"),
    ]:
        content.records = [RecordCreate(values=values)]
        with pytest.raises(BadRequestError, match=match):
            await create_table(mock_db_session, ctx, content)
    assert tables._translate(["one"], {"one": "two"}) == ["two"]
    row = SimpleNamespace(id=uuid4(), values={}, external_id=None)
    page = SimpleNamespace(items=[row], has_more=True)
    monkeypatch.setattr(VirtualTableService, "list_records", AsyncMock(return_value=page))
    with pytest.raises(ConflictError):
        await export_records(mock_db_session, ctx, resource)
    page.items = []
    with pytest.raises(BadRequestError, match="10,000"):
        await export_records(mock_db_session, ctx, resource)
    page.has_more = False
    monkeypatch.setattr(VirtualTableService, "describe_table", AsyncMock(return_value=target))
    with pytest.raises(ConflictError):
        await export_records(mock_db_session, ctx, resource)
    monkeypatch.setattr(tables, "MAX_DOCUMENT_BYTES", 1)
    page.items = [row]
    with pytest.raises(BadRequestError, match="limit"):
        await export_records(mock_db_session, ctx, resource)


async def test_published_agent_export_checks_selected_revision(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agents.spec import AgentSpec

    ctx = actor()
    service = PortabilityService(mock_db_session)
    identity, pin = uuid4(), uuid4()
    row = SimpleNamespace(id=identity, name="Draft", current_version_id=pin)
    monkeypatch.setattr(
        "app.services.portability.sources.AgentRegistryService.get", AsyncMock(return_value=row)
    )
    version = SimpleNamespace(spec=AgentSpec(name="Published").model_dump(mode="json"), version=3)
    read = AsyncMock(return_value=version)
    monkeypatch.setattr("app.services.portability.sources.AgentRegistryService.get_version", read)
    preview = await service.export_agent(ctx, identity, published=True)
    assert preview.bundle.resources[0].source_version == "3"
    choice = BundleDownloadCreate(
        published=True, resources={f"agent/{identity}": frozenset({Layer.DEFINITION})}
    )
    body = await service.download_agent(ctx, identity, choice)
    assert b"Published" in body
    read.side_effect = [version, version, SimpleNamespace(spec=version.spec, version=4)]
    with pytest.raises(ConflictError, match="published version changed"):
        await service.download_agent(ctx, identity, choice)
    read.side_effect = [version, version, AuthorizationError(message="Access revoked")]
    with pytest.raises(ConflictError, match="export resource changed"):
        await service.download_agent(ctx, identity, choice)
    row.current_version_id = None
    with pytest.raises(BadRequestError, match="no published version"):
        await service.export_agent(ctx, identity, published=True)


async def test_published_workflow_uses_frozen_graph(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.schemas.workflow import StoredWorkflowSettings
    from app.workflows.graph.model import WorkflowGraph

    ctx = actor()
    service = PortabilityService(mock_db_session)
    identity, pin = uuid4(), uuid4()
    row = SimpleNamespace(
        id=identity,
        name="Report",
        description=None,
        tags=[],
        settings=StoredWorkflowSettings(),
        draft_graph=None,
        current_version_id=pin,
    )
    monkeypatch.setattr(
        "app.services.portability.sources.WorkflowRegistryService.get", AsyncMock(return_value=row)
    )
    graph = WorkflowGraph(entry_node_id=uuid4(), nodes=())
    read = AsyncMock(return_value=SimpleNamespace(graph=graph, version=7))
    monkeypatch.setattr(
        "app.services.portability.sources.WorkflowRegistryService.get_version", read
    )
    preview = await service.export_resource(ctx, Kind.WORKFLOW, identity, published=True)
    assert preview.bundle.resources[0].source_version == "7"
    assert str(graph.entry_node_id) in preview.bundle.model_dump_json()
    read.assert_awaited_with(ctx, identity, pin)
    row.current_version_id = None
    with pytest.raises(BadRequestError, match="no published version"):
        await service.export_resource(ctx, Kind.WORKFLOW, identity, published=True)


async def test_table_download_rechecks_management(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.portability.sources import BundleSources

    row = sample().model_copy(update={"can_manage": False})
    monkeypatch.setattr(VirtualTableService, "describe_table", AsyncMock(return_value=row))
    resource = BundleResource(
        kind=Kind.TABLE,
        key=f"table/{row.id}",
        source_id=row.id,
        name=row.name,
        definition={"name": row.name},
        included=frozenset({Layer.DEFINITION}),
    )
    with pytest.raises(AuthorizationError, match="management access"):
        await BundleSources(mock_db_session).read(actor(), resource)


async def test_cleared_cells_do_not_regain_defaults_and_retired_choices_block_export(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = actor()
    source = sample()
    target = sample()
    content = table_content(source)
    assert content is not None
    content.records = [RecordCreate(values={})]
    write = AsyncMock(return_value=SimpleNamespace(created=1))
    monkeypatch.setattr(VirtualTableService, "create_table", AsyncMock(return_value=target))
    monkeypatch.setattr(VirtualTableService, "create_records", write)
    await create_table(mock_db_session, ctx, content)
    assert write.await_args is not None
    assert write.await_args.args[2].records[0].values == {str(target.columns[0].id): None}

    archived = OptionDef(id=uuid4(), label="Former", archived=True)
    source.columns[0].options.append(archived)
    schema = table_content(source)
    assert schema is not None
    resource = BundleResource(
        key=f"table/{source.id}",
        kind=Kind.TABLE,
        source_id=source.id,
        name="Example",
        definition=schema.model_dump(mode="json"),
        included=frozenset({Layer.DEFINITION}),
    )
    row = SimpleNamespace(
        id=uuid4(), values={str(source.columns[0].id): str(archived.id)}, external_id=None
    )
    page = SimpleNamespace(items=[row], has_more=False)
    monkeypatch.setattr(VirtualTableService, "list_records", AsyncMock(return_value=page))
    with pytest.raises(BadRequestError, match="archived option"):
        await export_records(mock_db_session, ctx, resource)
    row.values = {str(source.columns[0].id): str(source.columns[0].options[0].id)}
    monkeypatch.setattr(VirtualTableService, "describe_table", AsyncMock(return_value=source))
    assert Layer.TABLE_ROWS in (await export_records(mock_db_session, ctx, resource)).included
