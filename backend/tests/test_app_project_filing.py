"""Automatic filing uses the acting member and one folder per confirmed submission."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import Perm
from app.db.models.app_task import AppTask, AppTaskFile
from app.db.models.artifact import Artifact
from app.db.models.workflow_run import WorkflowRun
from app.schemas.app_task import (
    AppTaskFiling,
    AutomaticAppTaskCreate,
    ProjectFiling,
    ProjectFilingUpdate,
)
from app.schemas.artifact import ArtifactActionField, ArtifactActionView, ArtifactUpdate
from app.services import app_task, artifact
from app.services.app_task import AppTaskService, filing_folder
from app.services.artifact import ArtifactService
from app.services.authz.types import Credential, Execution, Principal
from app.services.project import ProjectService
from app.services.sandbox_workspace import WorkspaceContents


def test_output_is_one_name_and_collisions_are_unique_even_within_one_second() -> None:
    when = datetime(2026, 12, 16, 14, 35, 2, tzinfo=UTC)
    rule = AppTaskFiling(
        project_id=uuid4(), workflow_id=uuid4(), root="Mailings", group_by="product"
    )
    used: set[str] = set()
    for value, expected in [
        ("Product A", "Product A"),
        ("Product A", "Product A/2026-12-16_14-35-02"),
        ("Product A", "Product A/2026-12-16_14-35-02_2"),
        ("Product B", "Product B"),
    ]:
        folder = filing_folder(rule, {"product": value}, used, when)
        assert folder == "Mailings/" + expected
        used.add(folder)
    assert (
        filing_folder(rule.model_copy(update={"group_by": None}), None, set(), when) == "Mailings"
    )
    with pytest.raises(BadRequestError, match="already"):
        filing_folder(
            rule.model_copy(update={"collision": "fail"}), {"product": "Product A"}, used, when
        )
    for output in (
        None,
        {},
        {"product": 2},
        {"product": "."},
        {"product": "../X"},
        {"product": "A/B"},
        {"product": "A\\\\B"},
        {"product": " "},
        {"product": "a" * 145},
    ):
        with pytest.raises(BadRequestError, match="single safe"):
            filing_folder(rule, output, used, when)
    with pytest.raises(ValidationError):
        ProjectFiling(project_id=uuid4(), root="unsafe/../project")


@pytest.mark.anyio
async def test_reservation_survives_partial_delivery_without_recopying_inputs(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Principal(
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
    service = AppTaskService(mock_db_session)
    rule = AppTaskFiling(
        project_id=uuid4(), workflow_id=uuid4(), root="Mailings", group_by="product"
    )
    task = AppTask(
        id=uuid4(),
        organization_id=ctx.organization_id,
        folder=rule.root,
        project_id=rule.project_id,
        filing=rule.model_dump(mode="json"),
    )
    run = WorkflowRun(id=uuid4(), output={"product": "A"})
    get = AsyncMock()
    listing = AsyncMock(return_value=(None, None, WorkspaceContents(entries=[], truncated=True)))
    monkeypatch.setattr(service.projects, "get", get)
    monkeypatch.setattr(service.projects, "files", listing)
    monkeypatch.setattr(app_task.project_repo, "get", AsyncMock())
    monkeypatch.setattr(app_task.task_repo, "reserved_folders", AsyncMock(return_value=set()))
    monkeypatch.setattr(app_task.task_repo, "deliverables_of_run", AsyncMock(return_value=[]))
    monkeypatch.setattr(app_task.task_repo, "touch", AsyncMock())
    events = AsyncMock()
    monkeypatch.setattr(service, "_event", events)
    inputs = [
        AppTaskFile(storage_path="staged", filename="brief.docx"),
        AppTaskFile(storage_path=None, filename="second.docx"),
    ]
    monkeypatch.setattr(app_task.task_repo, "active_inputs", AsyncMock(return_value=inputs))
    storage = SimpleNamespace(load=AsyncMock(return_value=b"input"))
    monkeypatch.setattr(app_task, "get_file_storage", lambda: storage)
    put = AsyncMock(
        side_effect=["Mailings/A/brief.docx", "Mailings/A/second.docx", "Mailings/A/email.zip"]
    )
    monkeypatch.setattr(service.projects, "add_file_beside", put)
    await service._deliver_run(ctx, task, run, [])
    assert (
        events.await_args is not None and "complete Project" in events.await_args.kwargs["reason"]
    )
    put.assert_not_called()
    listing.return_value = (
        None,
        None,
        WorkspaceContents(
            entries=[
                {"name": "demo.pdf", "size": 1, "path": "/Mailings/B/demo.pdf", "is_dir": False}
            ]
        ),
    )
    await service._deliver_run(ctx, task, run, [])
    assert events.await_args.kwargs["reason"] == app_task.NO_LONGER_KEPT
    assert task.folder == "Mailings/A"
    assert inputs[0].project_path == "Mailings/A/brief.docx"
    assert put.await_count == 1
    inputs[1].storage_path = "staged2"
    get.side_effect = AuthorizationError(message="Revoked")
    await service._deliver_run(ctx, task, run, [])
    assert events.await_args.kwargs["reason"] == "Revoked"
    get.side_effect = None
    await service._deliver_run(ctx, task, run, [])
    assert listing.await_count == 2
    assert put.await_count == 2
    get.assert_awaited_with(ctx, rule.project_id, perm=Perm.PROJECTS_USE)
    monkeypatch.setattr(app_task.task_repo, "add_file", AsyncMock())
    await service._deliver(ctx, task, run, uuid4(), "email.zip", "application/zip", b"output")
    put.assert_awaited_with(
        ctx,
        rule.project_id,
        folder="Mailings/A",
        name="email.zip",
        data=b"output",
        reuse_identical=True,
    )
    task.project_id = None
    with pytest.raises(BadRequestError, match="matching Project"):
        await service._file_originals(ctx, task, run)
    with pytest.raises(BadRequestError):
        service._missing_result(task)


@pytest.mark.anyio
async def test_confirmed_task_replays_only_for_same_project_and_action(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Principal(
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
    service = AppTaskService(mock_db_session)
    app = Artifact(id=uuid4())
    data = AutomaticAppTaskCreate(
        workflow_id=uuid4(),
        request_id=uuid4(),
        destination=ProjectFiling(project_id=uuid4(), root="Mailings"),
    )
    project = SimpleNamespace(id=data.destination.project_id)
    monkeypatch.setattr(service, "_acting_member", AsyncMock())
    monkeypatch.setattr(service.projects, "get", AsyncMock(return_value=project))
    monkeypatch.setattr(app_task.project_repo, "get", AsyncMock())
    monkeypatch.setattr(service, "_event", AsyncMock())
    read = AsyncMock()
    monkeypatch.setattr(service, "read", read)
    previous = AsyncMock(return_value=None)
    monkeypatch.setattr(app_task.task_repo, "get", previous)
    create = AsyncMock(return_value=AppTask(id=uuid4(), folder="Mailings"))
    monkeypatch.setattr(app_task.task_repo, "create", create)
    await service.automatic(ctx, app, data, "Generate")
    assert create.await_args is not None
    task = AppTask(
        id=create.await_args.kwargs["task_id"],
        artifact_id=app.id,
        revision=1,
        filing=create.await_args.kwargs["filing"],
    )
    previous.return_value = task
    await service.automatic(ctx, app, data, "Generate")
    read.assert_awaited_with(ctx, task.id)
    create.assert_awaited_once()
    with pytest.raises(ConflictError):
        await service.automatic(
            ctx, app, data.model_copy(update={"workflow_id": uuid4()}), "Generate"
        )
    monkeypatch.setattr(app_task.task_repo, "submitted_revisions", AsyncMock(return_value={1}))
    with pytest.raises(ConflictError):
        await service._revised(ctx, task)
    monkeypatch.setattr(service, "_task", AsyncMock(return_value=(task, project)))
    monkeypatch.setattr(app_task.task_repo, "events", AsyncMock(return_value=[]))
    for workflow, error in ((uuid4(), BadRequestError), (data.workflow_id, ConflictError)):
        with pytest.raises(error):
            await service.submit(
                ctx,
                app,
                artifact.ArtifactVersion(),
                workflow,
                {},
                task_id=task.id,
                idempotency_key=None,
            )


@pytest.mark.anyio
async def test_builder_rules_apply_only_to_runnable_file_workflows(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Principal(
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
    service = ArtifactService(mock_db_session)
    app = Artifact(id=uuid4())
    data = AutomaticAppTaskCreate(
        workflow_id=uuid4(),
        request_id=uuid4(),
        destination=ProjectFiling(project_id=uuid4(), root="Mailings"),
    )
    monkeypatch.setattr(service, "get", AsyncMock(return_value=app))
    monkeypatch.setattr(service, "_detail", AsyncMock())
    served = AsyncMock(return_value=SimpleNamespace(version=None))
    monkeypatch.setattr(service, "_served", served)
    offered = AsyncMock(return_value=[])
    monkeypatch.setattr(artifact.artifact_actions, "viewer_actions", offered)
    monkeypatch.setattr(ProjectService, "get", AsyncMock())
    with pytest.raises(BadRequestError, match="current workflow"):
        await service.automatic_task(ctx, app.id, data)
    offered.assert_not_awaited()

    served.return_value = SimpleNamespace(version=artifact.ArtifactVersion())
    with pytest.raises(BadRequestError, match="current workflow"):
        await service.automatic_task(ctx, app.id, data)
    offered.return_value = [
        ArtifactActionView(
            workflow_id=data.workflow_id,
            name="Run",
            label="Generate",
            fields=[ArtifactActionField(name="brief", type="text", required=True)],
        )
    ]
    with pytest.raises(BadRequestError, match="file input"):
        await service.automatic_task(ctx, app.id, data)
    offered.return_value = [
        ArtifactActionView(
            workflow_id=data.workflow_id,
            name="Run",
            label="Generate",
            fields=[ArtifactActionField(name="brief", type="file", required=True)],
        )
    ]
    with pytest.raises(BadRequestError, match="destination changed"):
        await service.automatic_task(ctx, app.id, data)
    lock = AsyncMock(return_value=None)
    monkeypatch.setattr(artifact.artifact_repo, "lock", lock)
    setting = ArtifactUpdate(
        filing=ProjectFilingUpdate(workflow_id=data.workflow_id, destination=data.destination)
    )
    with pytest.raises(NotFoundError):
        await service.update(ctx, app.id, setting)
    lock.return_value = app
    updated = AsyncMock(return_value=app)
    monkeypatch.setattr(artifact.artifact_repo, "update", updated)
    await service.update(ctx, app.id, setting)
    assert updated.await_args is not None
    app.task_destinations = updated.await_args.kwargs["update_data"]["task_destinations"]
    start = AsyncMock()
    monkeypatch.setattr(AppTaskService, "automatic", start)
    await service.automatic_task(ctx, app.id, data)
    start.assert_awaited_once_with(ctx, app, data, "Run")
    monkeypatch.setattr(artifact.PrincipalService, "for_member", AsyncMock(return_value=ctx))
    monkeypatch.setattr(artifact, "_view", MagicMock(return_value=SimpleNamespace()))
    monkeypatch.setattr(
        ProjectService, "get", AsyncMock(side_effect=NotFoundError(message="missing"))
    )
    assert (await service.view(ctx, app.id, data=True)).actions[0].destination is None
    monkeypatch.setattr(
        ProjectService, "get", AsyncMock(return_value=SimpleNamespace(name="Launches"))
    )
    assert (await service.view(ctx, app.id, data=True)).actions[0].destination == data.destination
    await service.update(
        ctx,
        app.id,
        ArtifactUpdate(filing=ProjectFilingUpdate(workflow_id=data.workflow_id, destination=None)),
    )
    assert updated.await_args.kwargs["update_data"]["task_destinations"] == {}


@pytest.mark.anyio
async def test_worker_commits_one_reservation_before_files_and_retries_with_a_corrected_name(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Principal(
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
    service = AppTaskService(mock_db_session)
    rule = AppTaskFiling(
        project_id=uuid4(), workflow_id=uuid4(), root="Mailings", group_by="product"
    )
    task = AppTask(
        id=uuid4(),
        organization_id=ctx.organization_id,
        folder=rule.root,
        project_id=rule.project_id,
        filing=rule.model_dump(mode="json"),
    )
    run = WorkflowRun(
        id=uuid4(),
        app_task_id=task.id,
        output={},
        status="succeeded",
        execution_principal_user_id=ctx.user_id,
    )
    monkeypatch.setattr(app_task.workflow_run_repo, "get_run", AsyncMock(return_value=run))
    monkeypatch.setattr(app_task.task_repo, "get", AsyncMock(return_value=task))
    monkeypatch.setattr(app_task.task_repo, "runs", AsyncMock(return_value=[run]))
    monkeypatch.setattr(app_task.task_repo, "events", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        app_task.task_repo,
        "delivery_of",
        AsyncMock(return_value=SimpleNamespace(kind="delivery_failed")),
    )
    monkeypatch.setattr(app_task.task_repo, "deliverables_of_run", AsyncMock(return_value=[]))
    monkeypatch.setattr(app_task.task_repo, "active_inputs", AsyncMock(return_value=[]))
    monkeypatch.setattr(app_task.task_repo, "touch", AsyncMock())
    monkeypatch.setattr(app_task.PrincipalService, "for_member", AsyncMock(return_value=ctx))
    monkeypatch.setattr(service, "_task", AsyncMock(return_value=(task, None)))
    monkeypatch.setattr(service, "read", AsyncMock())
    monkeypatch.setattr(service, "_agent_status", AsyncMock())
    monkeypatch.setattr(service, "_synced", AsyncMock())
    monkeypatch.setattr(service, "_event", AsyncMock())
    monkeypatch.setattr(service.projects, "get", AsyncMock())
    monkeypatch.setattr(
        service.projects,
        "files",
        AsyncMock(return_value=(None, None, WorkspaceContents(entries=[]))),
    )
    monkeypatch.setattr(app_task.project_repo, "get", AsyncMock())
    monkeypatch.setattr(mock_db_session, "scalars", AsyncMock(return_value=[]))
    assert await service.collect(ctx.organization_id, run.id, pause_after_reservation=True) == 0
    independent = MagicMock()
    session = independent.return_value
    session.__aenter__.return_value = mock_db_session
    monkeypatch.setattr(app_task, "get_worker_db_context", independent)
    monkeypatch.setattr(app_task, "AppTaskService", lambda db: service)
    monkeypatch.setattr(mock_db_session, "expire", MagicMock())
    with pytest.raises(BadRequestError):
        await service.redeliver(ctx, task.id, run.id, group_name="../outside")
    session.__aexit__.reset_mock()
    deliver = AsyncMock(side_effect=RuntimeError("worker interrupted"))
    monkeypatch.setattr(service, "_deliver_run", deliver)
    with pytest.raises(RuntimeError, match="interrupted"):
        await service.redeliver(ctx, task.id, run.id, group_name="Product A")
    session.__aexit__.assert_awaited_once_with(None, None, None)
    mock_db_session.expire.assert_called_once_with(task)
    deliver.side_effect = None
    await service.redeliver(ctx, task.id, run.id)
    session.__aexit__.assert_awaited_once()
    assert task.folder == "Mailings/Product A"
    with pytest.raises(BadRequestError):
        await service.redeliver(ctx, task.id, run.id, group_name="Redirect")
    task.filing = rule.model_dump(mode="json")
    run.output = {"product": "Product B"}
    assert await service.collect(ctx.organization_id, run.id, pause_after_reservation=True) is None
    assert task.folder == "Mailings/Product B"
