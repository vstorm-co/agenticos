"""Nested pins share a bounded, deduplicated import contract with direct bindings."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.db.models.project import Project
from app.db.models.workflow import Workflow
from app.db.models.workflow_file import WorkflowFile
from app.db.models.workflow_run import WorkflowRun
from app.services import access
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.workflows.contracts.io import Binding, FileRef
from app.workflows.graph import validate as graph_validation
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.validate import file_binding_problems, graph_file_refs

pytestmark = pytest.mark.anyio


def _ref() -> FileRef:
    return FileRef(file_id=uuid.uuid4(), content_type="text/plain", byte_size=1)


def _graph(refs: list[FileRef]) -> WorkflowGraph:
    node = NodeInstance(
        id=uuid.uuid4(),
        definition_id="core.input",
        definition_version=1,
        layout=NodePosition(x=0, y=0),
        pinned_output={"payload": {"nested": [ref.model_dump(mode="json") for ref in refs]}},
    )
    return WorkflowGraph(entry_node_id=node.id, nodes=(node,))


def test_repeated_refs_across_bindings_and_pins_are_imported_once():
    ref = _ref()
    graph = _graph([ref, ref])
    graph = graph.model_copy(
        update={
            "bindings": (
                Binding(target_node_id=graph.entry_node_id, target_field="data", source=ref),
                Binding(target_node_id=graph.entry_node_id, target_field="other", source=ref),
            )
        }
    )
    assert [item.file_id for _field, item in graph_file_refs(graph)] == [ref.file_id]


@pytest.mark.security
async def test_implicit_imports_cannot_exceed_the_binding_allowance_before_database_work(
    monkeypatch,
):
    monkeypatch.setattr(settings, "WORKFLOW_GRAPH_MAX_BINDINGS", 1)
    graph = _graph([_ref(), _ref()])
    db = AsyncMock()
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await file_binding_problems(db, ctx, graph) == [
        ("files", "A graph imports at most 1 unique files")
    ]
    db.execute.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("project_task", [False, True])
async def test_graph_file_authorization_requires_app_task_access(
    monkeypatch: pytest.MonkeyPatch, project_task: bool
) -> None:
    ref = _ref()
    organization_id = uuid.uuid4()
    principal = uuid.uuid4()
    project = Project(
        id=uuid.uuid4(),
        organization_id=organization_id,
        owner_user_id=principal,
        visibility="private",
    )
    run = WorkflowRun(
        id=uuid.uuid4(),
        organization_id=organization_id,
        workflow_id=uuid.uuid4(),
        for_app_task=True,
        project_id=project.id if project_task else None,
        execution_principal_user_id=principal,
    )
    file = WorkflowFile(id=ref.file_id, workflow_run_id=run.id)
    workflow = Workflow(id=run.workflow_id, organization_id=organization_id)
    monkeypatch.setattr(graph_validation.workflow_file_repo, "get", AsyncMock(return_value=file))
    monkeypatch.setattr(graph_validation.workflow_run_repo, "get_run", AsyncMock(return_value=run))
    monkeypatch.setattr(graph_validation.workflow_repo, "get", AsyncMock(return_value=workflow))
    monkeypatch.setattr(
        graph_validation.AuthorizationService,
        "authorize",
        AsyncMock(return_value=SimpleNamespace(allowed=True)),
    )
    monkeypatch.setattr(access.project_repo, "get", AsyncMock(return_value=project))

    async def task_access(_db, ctx, run):
        if not run.for_app_task:
            return True
        if run.project_id is None:
            return ctx.user_id is not None and run.execution_principal_user_id == ctx.user_id
        return ctx.user_id == principal

    monkeypatch.setattr(graph_validation, "can_read_workflow_task", task_access)
    graph = _graph([ref])
    db = AsyncMock()
    reader = Principal(
        user_id=uuid.uuid4(),
        organization_id=organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    owner = Principal(
        user_id=principal,
        organization_id=organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await file_binding_problems(db, reader, graph) == [
        (
            f"nodes.{graph.entry_node_id}.pinned_output",
            "This file does not exist or is not accessible",
        )
    ]
    assert await file_binding_problems(db, owner, graph) == []


def test_switched_off_bindings_and_pins_import_no_files() -> None:
    ref = _ref()
    graph = _graph([ref])
    entry = graph.nodes[0].model_copy(update={"pinned_output": None})
    parked = entry.model_copy(
        update={
            "id": uuid.uuid4(),
            "disabled": True,
            "pinned_output": {"file": ref.model_dump(mode="json")},
        }
    )
    graph = graph.model_copy(
        update={
            "nodes": (entry, parked),
            "bindings": (Binding(target_node_id=parked.id, target_field="data", source=ref),),
        }
    )
    assert list(graph_file_refs(graph)) == []
    active = graph.model_copy(
        update={
            "bindings": (
                *graph.bindings,
                Binding(target_node_id=entry.id, target_field="data", source=ref),
            )
        }
    )
    assert [value.file_id for _field, value in graph_file_refs(active)] == [ref.file_id]
