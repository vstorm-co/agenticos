"""A public App action belongs to a reviewed version, a link and one receipt."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import JsonValue

from app.core.exceptions import AppException, BadRequestError, NotFoundError, RateLimitError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.workflow import Workflow, WorkflowVersion
from app.db.models.workflow_file import WorkflowFile
from app.db.models.workflow_run import WorkflowRun
from app.schemas.artifact import ArtifactPublicLinkUpdate, PublicExecution, VisitorReceipt
from app.services import public_app as p
from app.services.artifact import ArtifactService
from app.services.workflow_execution.staged_files import Upload
from app.workflows.contracts.io import FileRef

pytestmark = pytest.mark.anyio
KEY = "k" * 32


@pytest.fixture
def page(monkeypatch: pytest.MonkeyPatch):
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.OWNER)
    artifact = Artifact(
        id=uuid4(),
        owner_user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        public_key=KEY,
        title="Report",
        embed_origins=["https://site.test"],
    )
    flow = Workflow(
        id=uuid4(),
        name="Publish",
        current_version_id=uuid4(),
        live_trigger="trigger.manual",
        status="published",
    )
    version = ArtifactVersion(
        id=uuid4(),
        number=2,
        artifact_id=artifact.id,
        bindings=[],
        actions=[
            {"agent_id": str(uuid4()), "label": "Agent"},
            {"workflow_id": str(flow.id), "label": "Generate"},
        ],
    )
    current = WorkflowVersion(
        id=flow.current_version_id,
        workflow_id=flow.id,
        version=3,
        graph={
            "entry_node_id": "input",
            "nodes": [
                {
                    "id": "input",
                    "definition_id": "trigger.manual",
                    "config": {
                        "fields": [
                            {"name": "doc", "type": "file"},
                            {"name": "note", "type": "text"},
                        ]
                    },
                }
            ],
        },
    )
    for target, value in [
        ("artifact_repo.get_by_public_key", artifact),
        ("artifact_repo.lock", artifact),
        ("artifact_repo.count_public_view", None),
        ("public_version", version),
        ("owner_membership_id", uuid4()),
        ("member_context", ctx),
        ("artifact_actions.runnable", flow),
        ("resolve_access", True),
        ("workflow_repo.get_version", current),
        (
            "rate_limit.consume_with_local_floor",
            p.rate_limit.Decision(allowed=True, retry_after_seconds=0),
        ),
        ("record_audit", None),
    ]:
        monkeypatch.setattr("app.services.public_app." + target, AsyncMock(return_value=value))
    grant = PublicExecution(
        app_version_id=version.id,
        workflow_id=flow.id,
        workflow_version_id=current.id,
        results=True,
        max_files=1,
        suffixes=["pdf"],
    )
    return ctx, artifact, version, flow, grant


async def test_exact_owner_and_reviewed_versions(page, monkeypatch):
    ctx, artifact, version, flow, grant = page
    db = MagicMock()
    with pytest.raises(BadRequestError):
        await p.authorize(
            db,
            AuthContext(
                user_id=uuid4(), organization_id=ctx.organization_id, role=OrgRoleName.OWNER
            ),
            artifact,
            grant,
        )
    with pytest.raises(BadRequestError):
        await p.authorize(db, ctx, artifact, grant.model_copy(update={"suffixes": ["exe"]}))
    approved = await p.authorize(db, ctx, artifact, grant)
    artifact.public_execution = approved.model_dump(mode="json")
    assert (await p.granted(db, KEY)).action.fields == {"doc": "file", "note": "text"}
    assert await p.resolve(db, artifact, ArtifactVersion(id=uuid4())) is None
    monkeypatch.setattr(p, "resolve_access", AsyncMock(return_value=False))
    assert await p.resolve(db, artifact, version) is None
    monkeypatch.setattr(p, "resolve_access", AsyncMock(return_value=True))
    flow.id = uuid4()
    assert await p.resolve(db, artifact, version) is None
    monkeypatch.setattr(p, "member_context", AsyncMock(return_value=None))
    assert await p.resolve(db, artifact, version) is None
    artifact.public_password_hash = "updated"
    assert await p.resolve(db, artifact, version) is None
    artifact.public_key = None
    with pytest.raises(NotFoundError):
        await p.granted(db, KEY)


async def test_only_admitted_uploads_and_one_visitors_final_outputs(page, monkeypatch):
    ctx, artifact, version, flow, grant = page
    db = MagicMock()
    approved = await p.authorize(db, ctx, artifact, grant)
    artifact.public_execution = approved.model_dump(mode="json")
    source = WorkflowFile(
        id=uuid4(),
        filename="report.txt",
        byte_size=6,
        content_type="text/plain",
        workflow_run_id=uuid4(),
        storage_path="private",
    )
    ref = FileRef(file_id=source.id, byte_size=6, content_type=source.content_type).model_dump(
        mode="json"
    )
    run = WorkflowRun(
        id=source.workflow_run_id,
        organization_id=ctx.organization_id,
        workflow_version_id=flow.current_version_id,
        source_artifact_id=artifact.id,
        public_origin=True,
        status="running",
        output={"text": "done", "structured": {"answer": 42, "attachment": ref}},
    )
    admit = AsyncMock(return_value=run)
    monkeypatch.setattr(p.WorkflowExecutionService, "start", admit)
    lookup = AsyncMock(return_value=run)
    monkeypatch.setattr(p.run_repo, "get_run", lookup)
    updated = AsyncMock()
    monkeypatch.setattr(p.run_repo, "update_run", updated)
    file = Upload(field="doc", filename="brief.pdf", data=b"%PDF-1.6")
    refused: list[tuple[dict[str, JsonValue], list[Upload]]] = [
        ({"bad": "value"}, []),
        ({"doc": str(source.id)}, []),
        ({"note": ref}, []),
        ({}, [file, file]),
        ({}, [Upload("doc", "x.exe", b"")]),
        ({}, [Upload("doc", "x.pdf", b"x" * 6000000)]),
    ]
    for payload, uploads in refused:
        with pytest.raises(BadRequestError):
            await p.start(db, KEY, approved.generation, payload, uploads)
    with pytest.raises(NotFoundError):
        await p.start(db, KEY, uuid4(), {}, [])
    admit.assert_not_called()
    ticket = await p.start(db, KEY, approved.generation, {"note": "hello"}, [file])
    assert admit.await_args_list[-1].kwargs["public_origin"] is True
    assert admit.await_args_list[-1].kwargs["uploads"] == [file]
    assert ticket.receipt not in str(updated.await_args)
    run.visitor_digest = updated.await_args_list[-1].kwargs["update_data"]["visitor_digest"]
    run.visitor_hours = 24
    assert (await p.state(db, KEY, ticket)).output_text is None
    with pytest.raises(NotFoundError):
        await p.state(db, KEY, VisitorReceipt(run_id=run.id, receipt="x" * 43))
    run.status = "succeeded"
    monkeypatch.setattr(
        p.file_repo, "list_for_run", AsyncMock(return_value=[source, WorkflowFile(id=uuid4())])
    )
    result = await p.state(db, KEY, ticket)
    assert result.finished and result.output_structured == {"answer": 42}
    assert [f.name for f in result.files] == ["report.txt"]
    assert not p.deliverables(run, grant.model_copy(update={"results": False}))
    monkeypatch.setattr(p.file_repo, "get", AsyncMock(return_value=source))
    storage = AsyncMock()
    storage.load.return_value = b"report"
    monkeypatch.setattr(p, "get_file_storage", lambda: storage)
    assert await p.download(db, KEY, ticket, source.id) == b"report"
    storage.load.side_effect = FileNotFoundError()
    with pytest.raises(NotFoundError):
        await p.download(db, KEY, ticket, source.id)
    source.workflow_run_id = uuid4()
    with pytest.raises(NotFoundError):
        await p.download(db, KEY, ticket, source.id)
    with pytest.raises(NotFoundError):
        await p.download(db, KEY, ticket, uuid4())
    run.ended_at = datetime.now(UTC) - timedelta(days=2)
    with pytest.raises(NotFoundError):
        await p.state(db, KEY, ticket)
    lookup.return_value = None
    with pytest.raises(NotFoundError):
        await p.start(db, KEY, approved.generation, {}, [])
    run.workflow_version_id = uuid4()
    with pytest.raises(NotFoundError):
        await p.start(db, KEY, approved.generation, {}, [])
    admit.side_effect = BadRequestError(message="internal detail")
    with pytest.raises(BadRequestError, match="could not start"):
        await p.start(db, KEY, approved.generation, {}, [])
    admit.side_effect = AppException()
    with pytest.raises(AppException):
        await p.start(db, KEY, approved.generation, {}, [])
    monkeypatch.setattr(
        p.rate_limit,
        "consume_with_local_floor",
        AsyncMock(return_value=p.rate_limit.Decision(allowed=False, retry_after_seconds=10)),
    )
    with pytest.raises(RateLimitError):
        await p.start(db, KEY, approved.generation, {}, [])
    artifact.public_execution = None
    with pytest.raises(NotFoundError):
        await p.state(db, KEY, ticket)


async def test_enable_embed_and_revoke(page, monkeypatch):
    ctx, artifact, version, flow, grant = page
    db = MagicMock()
    service = ArtifactService(db)
    monkeypatch.setattr(service, "get", AsyncMock(return_value=artifact))
    monkeypatch.setattr(service, "_detail", AsyncMock())
    monkeypatch.setattr(service, "_public", AsyncMock(return_value=(artifact, version)))
    monkeypatch.setattr(service, "_public_data_owner", AsyncMock(return_value=None))
    monkeypatch.setattr("app.services.artifact.record_audit", AsyncMock())
    update = AsyncMock(return_value=artifact)
    monkeypatch.setattr(p.artifact_repo, "update", update)
    with pytest.raises(BadRequestError):
        await service.update_public_link(
            ctx,
            artifact.id,
            ArtifactPublicLinkUpdate(execution=grant, password="example-new-password"),
        )
    await service.update_public_link(ctx, artifact.id, ArtifactPublicLinkUpdate(execution=grant))
    artifact.public_execution = update.await_args_list[-1].kwargs["update_data"]["public_execution"]
    version.media_type = "text/html"
    version.size_bytes = 24
    version.created_at = datetime.now(UTC)
    version.consent_state = "not_needed"
    embedded = await service.embed(KEY)
    token = embedded.document.split(b"/artifact-content/")[1].split(b'"')[0].decode()
    monkeypatch.setattr(
        p.artifact_repo, "get_version_with_artifact", AsyncMock(return_value=(version, artifact))
    )
    monkeypatch.setattr(
        "app.services.artifact._load_version",
        AsyncMock(return_value=b"<html><body>Demo</body></html>"),
    )
    rendered = await service.content(token)
    assert b'"actions": true' in rendered.document
    monkeypatch.setattr(
        "app.services.artifact.organization_repo.get_by_id",
        AsyncMock(return_value=MagicMock(public_agenticos_attribution=False)),
    )
    interactive_url = (await service.public_view(KEY)).interactive_url
    assert interactive_url and interactive_url.endswith(KEY)
    stale = grant.model_copy(update={"workflow_version_id": uuid4()})
    artifact.public_execution = {
        **artifact.public_execution,
        "workflow_version_id": str(stale.workflow_version_id),
    }
    assert await p.resolve(db, artifact, version) is None
    with pytest.raises(NotFoundError):
        await p.granted(db, KEY)
    assert b"publicTask" in embedded.document
    assert "connect-src 'self'" in embedded.policy
    assert b"allow-same-origin" not in embedded.document
    await service.update_public_link(ctx, artifact.id, ArtifactPublicLinkUpdate(execution=None))
    assert update.await_args_list[-1].kwargs["update_data"]["public_execution"] is None
    await service.update_public_link(
        ctx, artifact.id, ArtifactPublicLinkUpdate(expires_at=datetime.now(UTC) + timedelta(days=1))
    )
    assert update.await_args_list[-1].kwargs["update_data"]["public_execution"] is None
    monkeypatch.setattr(p.artifact_repo, "lock", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError):
        await service.update_public_link(ctx, artifact.id, ArtifactPublicLinkUpdate(execution=None))


async def test_guest_endpoints(monkeypatch):
    from io import BytesIO

    from fastapi import UploadFile

    from app.api.routes.v1 import artifacts as routes

    db = MagicMock()
    generation = uuid4()
    receipt = VisitorReceipt(run_id=uuid4(), receipt="A" * 43)
    start = AsyncMock(return_value=receipt)
    monkeypatch.setattr(p, "start", start)
    file = UploadFile(filename="example.pdf", file=BytesIO(b"example"))
    assert await routes.start_public_app_task(KEY, db, generation, "{}", ["doc"], [file]) == receipt
    assert start.await_args_list[-1].args[-1][0].data == b"example"
    with pytest.raises(BadRequestError):
        await routes.start_public_app_task(KEY, db, generation, "{}", [], [file])
    with pytest.raises(BadRequestError):
        await routes.start_public_app_task(KEY, db, generation, "null", [], [])
    monkeypatch.setattr(file, "read", AsyncMock(return_value=b"0" * (25 * 1024 * 1024 + 1)))
    with pytest.raises(BadRequestError):
        await routes.start_public_app_task(KEY, db, generation, "{}", ["doc"], [file])
    monkeypatch.setattr(p, "state", AsyncMock(return_value="pending"))
    assert await routes.public_app_task_state(KEY, receipt, db) == "pending"
    monkeypatch.setattr(p, "download", AsyncMock(return_value=b"output"))
    response = await routes.public_app_task_file(KEY, uuid4(), receipt, db)
    assert response.body == b"output"
    assert response.headers["Cache-Control"] == "no-store"
    await file.close()
