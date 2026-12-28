"""An App travels as source. Only an explicit restore may activate declarations."""

from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.db.models.artifact import Artifact, ArtifactVersion
from app.schemas.artifact import ArtifactActionRunCreate, ArtifactBinding, BindingReach
from app.schemas.resource_bundle import BundleContentLayer, BundleResource, ResourceBundle
from app.schemas.resource_bundle import BundleResourceKind as Kind
from app.schemas.virtual_table import ColumnDef, OptionDef, RecordFilter, RecordSort
from app.services.portability import apps
from app.services.portability.contracts import binding_omissions, references_for, verify_references
from app.services.portability.facade import PortabilityService
from app.services.portability.file_bundle import externalize_text, hydrate_text
from app.services.portability.mapping import rebind_definition
from app.services.portability.sources import BundleSources
from app.services.virtual_tables import TableSource
from tests.test_portability_flow import actor

pytestmark = pytest.mark.anyio
PAGE = "  <!doctype html><html><body>Report</body></html>\n"


def table() -> TableSource:
    col = ColumnDef(
        id=uuid4(),
        label="Status",
        type="single_select",
        options=[OptionDef(id=uuid4(), label="Sent")],
    )
    return TableSource(id=uuid4(), name="Customers", archived=False, columns=[col])


def query(t: TableSource) -> ArtifactBinding:
    col = t.columns[0]
    return ArtifactBinding(
        name="customers",
        table_id=t.id,
        filters=[RecordFilter(column_id=col.id, op="eq", value=str(col.options[0].id))],
        sort=RecordSort(by=str(col.id)),
        limit=10,
        fields={"status": col.id},
        reach=BindingReach(tables={}),
    )


async def test_selected_app_stages_raw_content_and_imports_only_a_private_static_copy(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db = mock_db_session
    ctx = actor()
    app = Artifact(
        id=uuid4(),
        organization_id=ctx.organization_id,
        agent_id=uuid4(),
        name="report",
        title="Review",
        public_key="never-archive-this",
    )
    workflow, step = uuid4(), uuid4()
    form_flow, form_node = uuid4(), uuid4()
    form = {"form_workflow_id": str(form_flow), "node_id": str(form_node)}
    source = table()
    version = ArtifactVersion(
        number=4,
        media_type="text/html",
        sha256=sha256(PAGE.encode()).hexdigest(),
        actions=[{"workflow_id": str(workflow), "label": "Generate"}, form],
        bindings=[
            query(source).model_dump(mode="json"),
            {
                "kind": "workflow_log",
                "name": "lines",
                "workflow_id": str(workflow),
                "lines": 5,
                "node_instance_id": str(step),
            },
        ],
    )
    read = AsyncMock(return_value=app)
    monkeypatch.setattr(apps.artifact.ArtifactService, "get", read)
    get_version = AsyncMock(return_value=version)
    monkeypatch.setattr(apps.artifact_repo, "latest_version", get_version)
    monkeypatch.setattr(apps.artifact, "_load_version", AsyncMock(return_value=PAGE.encode()))
    table_source = AsyncMock(return_value=source)
    monkeypatch.setattr(apps.VirtualTableService, "table_source", table_source)
    resource = BundleResource(key=f"app/{app.id}", kind=Kind.APP, source_id=app.id, name=app.title)
    service = BundleSources(db)
    assert (await service.read(ctx, resource, with_content=False)).definition is None
    get_version.assert_not_called()
    original = await service.read(ctx, resource)
    read.assert_awaited_with(ctx, app.id, perm=Perm.ARTIFACTS_EDIT)
    assert isinstance(original.content, apps.AppContent)
    refs = references_for(original.content)
    assert len(refs) == 5
    assert any(
        ref.path == ("form", "form_workflow_id") and pin.source_id == form_flow for ref, pin in refs
    )
    resource = resource.model_copy(
        update={
            "definition": original.definition,
            "included": frozenset({BundleContentLayer.DEFINITION}),
            "references": tuple(ref for ref, _ in refs),
        }
    )
    deps = {
        ref.target: BundleResource(
            key=ref.target, kind=pin.kind, name="linked", source_id=pin.source_id
        )
        for ref, pin in refs
    }
    bundle = ResourceBundle(roots=(resource.key,), resources=(resource, *deps.values()))
    verify_references(bundle)
    zipped, paths = externalize_text(bundle, tmp_path)
    assert zipped.assets[0].layer == BundleContentLayer.APP_ASSETS
    assert paths[version.sha256].read_bytes() == PAGE.encode()
    assert "never-archive-this" not in zipped.model_dump_json()
    assert str(source.columns[0].id) not in zipped.model_dump_json()
    verify_references(zipped)
    loaded = hydrate_text(zipped, paths).resources[0]
    target = table()
    table_source.return_value = target
    author, flow, mapped_form = uuid4(), uuid4(), uuid4()
    omitted = rebind_definition(
        loaded,
        {
            f"workflow/{workflow}": None,
            f"workflow/{form_flow}": None,
            f"agent/{app.agent_id}": author,
            f"table/{source.id}": None,
        },
        omit=binding_omissions(loaded),
    )
    skipped = apps.AppContent.model_validate(omitted.definition)
    assert skipped.actions == skipped.tables == skipped.logs == []
    assert skipped.agent_id == author
    assert skipped.form is None
    assert "form" not in skipped.model_dump(mode="json")
    mapped = rebind_definition(
        loaded,
        {
            f"workflow/{workflow}": flow,
            f"workflow/{form_flow}": mapped_form,
            f"agent/{app.agent_id}": author,
            f"table/{source.id}": target.id,
        },
    )
    check = AsyncMock()
    monkeypatch.setattr(apps.AgentRegistryService, "get", check)
    copy = Artifact(id=uuid4(), organization_id=ctx.organization_id)
    create = AsyncMock(return_value=copy)
    write = AsyncMock()
    monkeypatch.setattr(apps.artifact_repo, "create", create)
    monkeypatch.setattr(apps.artifact_repo, "create_version", write)
    monkeypatch.setattr(apps, "record_audit", AsyncMock())
    storage = MagicMock(save_at=AsyncMock())
    monkeypatch.setattr(apps, "get_file_storage", lambda: storage)
    assert await PortabilityService(db)._create(ctx, Kind.APP, mapped.definition) == copy.id
    check.assert_awaited_once_with(ctx, author, perm=Perm.AGENTS_EDIT)
    created = create.await_args_list[0].kwargs
    assert created["agent_id"] == author and created["owner_user_id"] == ctx.subject_id
    assert created["name"] != app.name and "public_key" not in created
    assert storage.save_at.await_args_list[0].args[1] == PAGE.encode()
    old, current = [call.kwargs for call in write.await_args_list]
    assert old["actions"][0]["workflow_id"] == str(flow)
    assert old["actions"][1] == {"form_workflow_id": str(mapped_form), "node_id": str(form_node)}
    bound, log = old["bindings"]
    assert log["workflow_id"] == str(flow)
    assert log["node_instance_id"] == str(step)
    assert bound["fields"]["status"] == str(target.columns[0].id) == bound["sort"]["by"]
    assert bound["filters"][0]["value"] == str(target.columns[0].options[0].id)
    assert current["actions"] == current["bindings"] == []
    app_service = apps.artifact.ArtifactService(db)
    read.return_value = copy
    static = ArtifactVersion(id=uuid4(), number=current["number"], actions=current["actions"])
    monkeypatch.setattr(app_service, "_served", AsyncMock(return_value=MagicMock(version=static)))
    with pytest.raises(NotFoundError):
        await app_service.start_action(ctx, copy.id, uuid4(), flow, ArtifactActionRunCreate())

    with pytest.raises(ValidationError):
        apps.AppContent.model_validate({**mapped.definition, "source": "tampered"})
    with pytest.raises(ValidationError):
        apps.AppContent.model_validate({**mapped.definition, "media_type": "text/markdown"})
    with pytest.raises(ValidationError):
        apps.AppContent.model_validate({**mapped.definition, "logs": original.content.logs * 2})
    with pytest.raises(ValidationError):
        apps.LogQuery(workflow_id=flow, name="test")
    placeholder = apps.AppContent.model_validate(zipped.resources[0].definition)
    with pytest.raises(BadRequestError):
        await apps.create_app(db, ctx, placeholder)
    form_only = original.content.model_copy(update={"actions": [], "tables": [], "logs": []})
    with pytest.raises(ValidationError, match="Only HTML"):
        apps.AppContent.model_validate({**form_only.model_dump(), "media_type": "text/markdown"})
    write.reset_mock()
    await apps.create_app(db, ctx, form_only)
    assert [call.kwargs["actions"] for call in write.await_args_list] == [[form], []]
    monkeypatch.setattr(apps.settings, "ARTIFACT_MAX_VERSIONS", 1)
    with pytest.raises(BadRequestError):
        await apps.create_app(db, ctx, original.content)
    write.reset_mock()
    await apps.create_app(db, ctx, skipped)
    write.assert_awaited_once()
    table_source.return_value = source
    version.actions = []
    legacy = await apps.export_app(db, ctx, app)
    assert legacy is not None and "form" not in legacy.model_dump(mode="json")
    version.actions = [form, form]
    assert await apps.export_app(db, ctx, app) is None
    version.actions = []
    source.columns[0].archived = True
    stale = await service.read(ctx, resource)
    assert not stale.copyable and stale.definition is None
    source.columns[0].archived = False
    source.columns[0].options[0].archived = True
    source.columns[0].options.append(OptionDef(id=uuid4(), label="Sent"))
    assert await apps.export_app(db, ctx, app) is None
    source.columns[0].options.pop()
    source.columns[0].options[0].archived = False
    version.bindings[1]["run"] = "abcd"
    assert await apps.export_app(db, ctx, app) is None
    get_version.return_value = None
    assert await apps.export_app(db, ctx, app) is None


async def test_refuse_missing_mismatched_and_unreadable_columns(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = table()
    binding = query(t)
    empty = RecordFilter(column_id=t.columns[0].id, op="is_null", value=True)
    by_empty = binding.model_copy(update={"filters": [empty]})
    assert apps.TableQuery.from_query(by_empty, t).filters[0].value is True
    portable = apps.TableQuery.from_query(binding, t)
    binding.sort = RecordSort()
    assert apps.TableQuery.from_query(binding, t).sort.by == "created_at"
    monkeypatch.setattr(apps.VirtualTableService, "table_source", AsyncMock(return_value=t))
    with pytest.raises(BadRequestError):
        await portable.model_copy(update={"limit": 1000000}).resolve(mock_db_session, actor())
    t.columns[0].type = "text"
    with pytest.raises(BadRequestError):
        await portable.resolve(mock_db_session, actor())
    t.columns.clear()
    with pytest.raises(BadRequestError):
        apps.TableQuery.from_query(binding, t)
