"""Frozen Python calls retain validation, publisher authority and callback ownership."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.db.models.virtual_table import VirtualTable
from app.db.models.workflow import WorkflowVersion
from app.db.models.workflow_run import NodeRun, WorkflowRun
from app.repositories import member_repo, user_repo, virtual_table_repo
from app.repositories import task as task_repo
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.virtual_tables.facade import VirtualTableService
from app.services.workflow_execution import dispatcher, resume, script_calls
from app.services.workflow_execution.exceptions import (
    InvalidBindingError,
    ScriptActionUnavailableError,
)
from app.workflows.contracts.script import ScriptActionRequest
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph
from app.workflows.nodes.table_record_get import TableRecordGetConfig, TableRecordGetInput
from app.workflows.python_actions import ActionBinding

pytestmark = pytest.mark.anyio


def test_a_corrupt_saved_action_is_refused_as_an_invalid_binding() -> None:
    node = NodeInstance(
        id=uuid4(),
        definition_id="code.python.actions",
        definition_version=1,
        layout=NodePosition(x=0, y=0),
        config={
            "code": "lookup()",
            "actions": {"lookup": {"type": "table.record.get", "config": {}}},
        },
    )
    with pytest.raises(InvalidBindingError) as refused:
        dispatcher._script_binding(node, "lookup")
    assert refused.value.code == "INVALID_BINDING"
    assert refused.value.details is not None
    assert refused.value.details["node_instance_id"] == node.id
    assert isinstance(refused.value.__cause__, ValidationError)


@pytest.mark.security
async def test_an_action_scope_on_a_non_script_cannot_receive_a_resume_callback(
    mock_db_session: AsyncSession,
) -> None:
    node = NodeInstance(
        id=uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        layout=NodePosition(x=0, y=0),
        config={"actions": {"wait": {"type": "flow.wait", "config": {"until_called": True}}}},
    )
    run = WorkflowRun(id=uuid4(), organization_id=uuid4())
    child = NodeRun(
        id=uuid4(),
        workflow_run_id=run.id,
        node_instance_id=node.id,
        scope_path=[{"action": "wait"}],
        resume_payload=None,
    )
    assert script_calls.configured_step({node.id: node}, child) is None
    assert not await resume._accepts_callback(mock_db_session, run, {node.id: node}, child)


@pytest.mark.security
@pytest.mark.parametrize(
    ("publisher_is_runner", "publisher_scopes", "permitted"),
    [
        (True, None, True),
        (False, None, True),
        (True, frozenset({Perm.TABLES_VIEW}), True),
        (True, frozenset({Perm.WORKFLOWS_EDIT}), False),
        (False, frozenset({Perm.WORKFLOWS_EDIT}), False),
    ],
)
async def test_direct_table_calls_keep_the_publishers_resource_authority(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncSession,
    publisher_is_runner: bool,
    publisher_scopes: frozenset[Perm] | None,
    permitted: bool,
) -> None:
    organization_id, runner_id, table_id = (uuid4(), uuid4(), uuid4())
    publisher_id = runner_id if publisher_is_runner else uuid4()
    runner = Principal(
        user_id=runner_id,
        organization_id=organization_id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    binding = ActionBinding(
        type="table.record.get", direct=True, publisher_key_scopes=publisher_scopes
    )
    node = NodeInstance(
        id=uuid4(),
        definition_id="code.python.actions",
        definition_version=1,
        layout=NodePosition(x=0, y=0),
        config={
            "code": "lookup(table=args['table'], external_id='ticket-42')",
            "resolved_tools": {"lookup": binding.model_dump(mode="json")},
        },
    )
    graph = WorkflowGraph(entry_node_id=node.id, nodes=(node,))
    run = WorkflowRun(id=uuid4(), organization_id=organization_id, workflow_version_id=uuid4())
    parent = NodeRun(id=uuid4(), workflow_run_id=run.id, node_instance_id=node.id, scope_path=[])
    request = ScriptActionRequest(
        index=0,
        alias="lookup",
        inputs={
            "table": {"table_id": str(table_id), "schema_version": 1},
            "external_id": "ticket-42",
        },
        checkpoint="private-checkpoint",
        stdout="",
        resume_token=str(parent.id),
    )
    parent.resume_payload = request.model_dump(mode="json")
    child = NodeRun(
        id=uuid4(),
        workflow_run_id=run.id,
        node_instance_id=node.id,
        scope_path=script_calls.child_scope(parent, request),
    )
    monkeypatch.setattr(
        script_calls.repo, "get_node_run_by_identity", AsyncMock(return_value=parent)
    )
    monkeypatch.setattr(
        virtual_table_repo,
        "get_table",
        AsyncMock(
            return_value=VirtualTable(
                id=table_id, organization_id=organization_id, schema_version=1
            )
        ),
    )
    monkeypatch.setattr(task_repo, "for_table", AsyncMock(return_value=None))
    monkeypatch.setattr(
        dispatcher.workflow_repo,
        "get_version",
        AsyncMock(
            return_value=WorkflowVersion(
                id=run.workflow_version_id, published_by_user_id=publisher_id
            )
        ),
    )
    membership = AsyncMock(
        return_value=OrganizationMember(
            user_id=publisher_id, organization_id=organization_id, role="owner"
        )
    )
    monkeypatch.setattr(member_repo, "get_active", membership)
    monkeypatch.setattr(
        user_repo,
        "get_by_id",
        AsyncMock(return_value=User(id=publisher_id, is_active=True, is_app_admin=False)),
    )
    external_read = AsyncMock()
    monkeypatch.setattr(VirtualTableService, "get_record_by_external_id", external_read)
    if permitted:
        call = await dispatcher._script_action_call(
            mock_db_session, run, child, graph, node, "lookup", runner
        )
        assert isinstance(call.config, TableRecordGetConfig)
        assert call.config.table.table_id == table_id
        assert isinstance(call.input, TableRecordGetInput)
        assert call.input.external_id == "ticket-42"
        assert call.stands_in is None
    else:
        with pytest.raises(ScriptActionUnavailableError):
            await dispatcher._script_action_call(
                mock_db_session, run, child, graph, node, "lookup", runner
            )
    external_read.assert_not_awaited()
    if publisher_is_runner and publisher_scopes is None:
        membership.assert_not_awaited()
    else:
        membership.assert_awaited_once_with(
            mock_db_session, organization_id=organization_id, user_id=publisher_id
        )
