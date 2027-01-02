"""The schedule a trigger node accepts, and a chat run's answer (#1792).
The database CHECK says the same things about an exposure's columns; these are
the problems a publish reports on the node instead of an IntegrityError, and
the one branch of a chat answer the end-to-end suite does not reach - a run
with a text answer.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.core.exceptions import AuthorizationError
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.db.models.workflow_run import WorkflowRunStatus
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import delivery
from app.workflows.nodes._triggers import ScheduleTriggerConfig

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "fields",
    [
        {"schedule_kind": "interval", "interval_seconds": None},
        {"schedule_kind": "interval", "interval_seconds": 30},
        {"schedule_kind": "cron"},
        {"schedule_kind": "cron", "cron_expression": "0 0 31 2 *"},
        {"schedule_kind": "cron", "cron_expression": "not cron"},
    ],
    ids=[
        "interval-without-seconds",
        "interval-under-the-floor",
        "cron-without-expression",
        "cron-that-never-fires",
        "cron-that-does-not-parse",
    ],
)
def test_a_schedule_trigger_that_could_never_fire_is_refused(fields):
    with pytest.raises(ValidationError):
        ScheduleTriggerConfig.model_validate(fields)


def test_a_schedule_trigger_defaults_to_hourly():
    config = ScheduleTriggerConfig()
    assert (config.schedule_kind, config.interval_seconds, config.input) == ("interval", 3600, {})
    assert (
        ScheduleTriggerConfig(schedule_kind="cron", cron_expression="0 9 * * 1-5").cron_expression
        == "0 9 * * 1-5"
    )


async def test_a_chat_run_with_a_text_answer_says_it_in_the_message():
    run = MagicMock(
        id=uuid.uuid4(),
        workflow_id=uuid.uuid4(),
        reply_conversation_id=uuid.uuid4(),
        parent_node_run_id=None,
        app_task_id=None,
        status="failed",
        notify_when_done=False,
        output={"text": "Three leads are ready."},
        error={"code": "X", "message": "The last step failed"},
    )
    with (
        patch.object(delivery.conversation_repo, "save_workflow_message", new=AsyncMock()) as write,
        patch.object(delivery.workflow_repo, "get", new=AsyncMock(return_value=None)),
    ):
        await delivery.deliver_result(MagicMock(), run=run)
    kwargs = write.await_args.kwargs
    assert kwargs["content"] == "Three leads are ready."
    card, words = kwargs["parts"]
    assert "workflow_name" not in card
    assert card["error"] == "The last step failed"
    assert words == {"type": "text", "text": "Three leads are ready."}


@pytest.mark.parametrize("name", [None, "Planner"])
async def test_a_chat_run_is_saved_before_it_finishes(name: str | None):
    run = MagicMock(id=uuid.uuid4(), workflow_id=uuid.uuid4(), status=WorkflowRunStatus.RUNNING)
    conversation_id, organization_id = (uuid.uuid4(), uuid.uuid4())
    workflow = None if name is None else MagicMock(name=name)
    if workflow is not None:
        workflow.name = name
    with (
        patch.object(delivery.conversation_repo, "save_workflow_message", new=AsyncMock()) as write,
        patch.object(delivery.workflow_repo, "get", new=AsyncMock(return_value=workflow)),
    ):
        await delivery.deliver_started(
            MagicMock(), run=run, conversation_id=conversation_id, organization_id=organization_id
        )
    assert write.await_args is not None
    kwargs = write.await_args.kwargs
    assert kwargs["conversation_id"] == conversation_id
    assert kwargs["workflow_run_id"] == run.id
    assert kwargs["content"] == ""
    assert kwargs["parts"][0]["status"] == "running"
    assert kwargs["parts"][0].get("workflow_name") == name


async def test_a_runs_files_are_listed_from_what_the_query_answers():
    """The listing's own return, which the end-to-end suites reach only after an await
    the coverage tracer loses."""
    from app.repositories import workflow_file as workflow_file_repo

    row = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = [row]
    db = MagicMock(execute=AsyncMock(return_value=result))
    assert await workflow_file_repo.list_for_run(
        db, workflow_run_id=uuid.uuid4(), organization_id=uuid.uuid4()
    ) == [row]


@pytest.mark.security
def test_shared_mail_requires_organization_scope_at_publish_and_fire() -> None:
    from app.db.models.workflow import WorkflowVersion
    from app.db.models.workflow_exposure import ExposureAdapter, WorkflowExposure
    from app.services.workflow_exposure import WorkflowExposureService
    from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph

    node = NodeInstance(
        id=uuid.uuid4(),
        definition_id="trigger.outlook",
        definition_version=1,
        config={"mailbox": "ops@example.org"},
        layout=NodePosition(x=0, y=0),
    )
    graph = WorkflowGraph(entry_node_id=node.id, nodes=(node,))
    version = WorkflowVersion(id=uuid.uuid4(), graph=graph.model_dump(mode="json"))
    exposure = WorkflowExposure(adapter=ExposureAdapter.OUTLOOK.value, node_instance_id=node.id)
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=((Perm.MCP_MANAGE, Scope.OWN),),
    )
    service = WorkflowExposureService(MagicMock())
    with pytest.raises(AuthorizationError, match="mcp:manage"):
        service._guard_shared_mailbox(ctx, version, node.id)
    assert not service._still_publishable(ctx, exposure, version)
    builder = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName.BUILDER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    service._guard_shared_mailbox(builder, version, node.id)
    assert service._still_publishable(builder, exposure, version)


@pytest.mark.security
@pytest.mark.parametrize("active", [None, False])
async def test_background_authority_refuses_a_user_lost_after_membership_read(monkeypatch, active):
    import importlib
    from types import SimpleNamespace

    module = importlib.import_module("app.services.workflow_exposure")
    from app.services.authz import principals as principal_mod

    monkeypatch.setattr(
        principal_mod.member_repo,
        "get_active",
        AsyncMock(return_value=SimpleNamespace(role="viewer", role_perms=None)),
    )
    user = None if active is None else SimpleNamespace(is_active=False, is_app_admin=True)
    monkeypatch.setattr(module.user_repo, "get_by_id", AsyncMock(return_value=user))
    monkeypatch.setattr(principal_mod.user_repo, "get_by_id", AsyncMock(return_value=user))
    exposure = SimpleNamespace(
        execution_principal_user_id=uuid.uuid4(), organization_id=uuid.uuid4()
    )
    assert await module.WorkflowExposureService(MagicMock())._fire_context(exposure) is None


async def test_archiving_pauses_only_the_registrations_that_are_running(monkeypatch):
    import importlib
    from types import SimpleNamespace

    module = importlib.import_module("app.services.workflow_exposure")
    running = SimpleNamespace(id=uuid.uuid4(), workflow_id=uuid.uuid4(), adapter="webhook")
    running.is_active = True
    paused = SimpleNamespace(id=uuid.uuid4(), workflow_id=running.workflow_id, adapter="schedule")
    paused.is_active = False
    update = AsyncMock()
    audit = AsyncMock()
    monkeypatch.setattr(
        module.workflow_exposure_repo,
        "list_for_workflow",
        AsyncMock(return_value=[paused, running]),
    )
    monkeypatch.setattr(module.workflow_exposure_repo, "update", update)
    monkeypatch.setattr(module, "record_audit", audit)
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    await module.WorkflowExposureService(MagicMock()).pause(
        ctx, SimpleNamespace(id=running.workflow_id)
    )
    assert [call.kwargs["exposure"] for call in update.await_args_list] == [running]
    assert update.await_args.kwargs["update_data"] == {"is_active": False}
    assert [call.kwargs["action"] for call in audit.await_args_list] == ["workflow.exposure_paused"]
