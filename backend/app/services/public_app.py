"""An explicitly reviewed public App action. Uploads exist only when a run starts."""

import hashlib
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import AppException, BadRequestError, NotFoundError, RateLimitError
from app.core.field_errors import refused_field
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus, WorkflowRunTrigger
from app.repositories import (
    artifact as artifact_repo,
)
from app.repositories import (
    workflow as workflow_repo,
)
from app.repositories import (
    workflow_file as file_repo,
)
from app.repositories import (
    workflow_run as run_repo,
)
from app.schemas.app_task import AppTaskDeliverable
from app.schemas.artifact import (
    ArtifactActionRun,
    PublicExecution,
    PublicWorkflowChoice,
    VisitorReceipt,
)
from app.services import artifact_actions, rate_limit
from app.services.access import WORKFLOW
from app.services.authz import AuthorizationService
from app.services.authz.list_reach import action_and_target
from app.services.artifact_consent import as_themselves, owner_membership_id
from app.services.artifact_public_data import public_version
from app.services.authz import PrincipalService
from app.services.file_storage import get_file_storage
from app.services.workflow_execution import WorkflowExecutionService
from app.services.workflow_execution.staged_files import ALLOWED_SUFFIXES, Upload
from app.workflows.contracts.io import file_refs
from app.workflows.triggers import BY_HAND

MISSING = "This public task is unavailable."


class Grant(PublicExecution):
    membership_id: UUID
    generation: UUID


@dataclass(frozen=True)
class Action:
    choice: PublicWorkflowChoice
    fields: dict[str, str]
    schema_input: bool


async def available(db: AsyncSession, ctx: Principal, version: ArtifactVersion) -> list[Action]:
    """The owner must still be able to publish and run the exact workflow."""
    actions: list[Action] = []
    for declaration in artifact_actions.actions_of(version.actions):
        if declaration.workflow_id is None:
            continue
        workflow = await artifact_actions.runnable(db, ctx, declaration.workflow_id)
        if (
            workflow is None
            or workflow.current_version_id is None
            or not (
                await AuthorizationService(db).authorize(
                    ctx, *action_and_target(WORKFLOW.key, workflow, Perm.WORKFLOWS_EDIT)
                )
            ).allowed
        ):
            continue
        current = await workflow_repo.get_version(
            db, workflow.current_version_id, organization_id=ctx.organization_id
        )
        if current is None or current.workflow_id != workflow.id:
            continue
        # Match the Manual/API entry selected for the APP door. The workflow
        # service validates a JSON Schema contract against the complete value.
        graph = current.graph
        primary = graph.get("entry_node_id")
        nodes = sorted(graph.get("nodes", []), key=lambda node: node["id"] != primary)
        entry = next(
            (
                node
                for node in nodes
                if node["definition_id"] in BY_HAND
                or (node["id"] == primary and workflow.live_trigger in BY_HAND)
            ),
            None,
        )
        if entry is None:
            continue
        selected = {**graph, "entry_node_id": entry["id"]}
        actions.append(
            Action(
                PublicWorkflowChoice(
                    app_version_id=version.id,
                    workflow_id=workflow.id,
                    workflow_version_id=current.id,
                    label=declaration.label,
                    name=workflow.name,
                    version=current.version,
                ),
                {field.name: field.type for field in artifact_actions.fields_of(selected)},
                (entry.get("config") or {}).get("input_schema") is not None,
            )
        )
    return actions


def matches(choice: PublicWorkflowChoice, grant: PublicExecution) -> bool:
    return (
        choice.app_version_id == grant.app_version_id
        and choice.workflow_id == grant.workflow_id
        and choice.workflow_version_id == grant.workflow_version_id
    )


async def choices(
    db: AsyncSession, ctx: Principal, artifact: Artifact
) -> list[PublicWorkflowChoice]:
    if (
        not as_themselves(ctx)
        or ctx.user_id != artifact.owner_user_id
        or not artifact.public_key
        or artifact.public_password_hash
    ):
        return []
    version = await public_version(db, artifact)
    return [action.choice for action in await available(db, ctx, version)] if version else []


async def authorize(
    db: AsyncSession, ctx: Principal, artifact: Artifact, request: PublicExecution
) -> Grant:
    membership_id = await owner_membership_id(db, artifact)
    options = await choices(db, ctx, artifact)
    if not membership_id or not any(matches(option, request) for option in options):
        raise refused_field(
            "execution", "Only the App owner can enable a current workflow they may edit and run."
        )
    if request.max_files and (
        not request.suffixes or not set(request.suffixes).issubset(ALLOWED_SUFFIXES)
    ):
        raise refused_field("execution", "List the allowed document or image extensions.")
    return Grant(**request.model_dump(), membership_id=membership_id, generation=uuid4())


@dataclass(frozen=True)
class VisitorAction:
    artifact: Artifact
    version: ArtifactVersion
    actor: Principal
    grant: Grant
    action: Action

    def digest(self, receipt: str) -> str:
        return hashlib.sha256(f"{self.grant.generation}:{receipt}".encode()).hexdigest()


async def resolve(
    db: AsyncSession, artifact: Artifact, version: ArtifactVersion
) -> VisitorAction | None:
    if not artifact.public_execution or artifact.public_password_hash or not artifact.owner_user_id:
        return None
    grant = Grant.model_validate(artifact.public_execution)
    if grant.app_version_id != version.id or grant.membership_id != await owner_membership_id(
        db, artifact
    ):
        return None
    actor = await PrincipalService(db).for_deferred_member(
        organization_id=artifact.organization_id, user_id=artifact.owner_user_id
    )
    if actor is not None:
        for action in await available(db, actor, version):
            if matches(action.choice, grant):
                return VisitorAction(artifact, version, actor, grant, action)
    return None


async def granted(db: AsyncSession, key: str, *, lock: bool = False) -> VisitorAction:
    artifact = await artifact_repo.get_by_public_key(db, key)
    if artifact is not None and lock:
        artifact = await artifact_repo.lock(db, artifact.id)
    if (
        artifact is None
        or artifact.public_key != key
        or artifact.archived_at is not None
        or not artifact.public_execution
        or (
            artifact.public_expires_at is not None
            and artifact.public_expires_at <= datetime.now(UTC)
        )
    ):
        raise NotFoundError(message=MISSING)
    version = await public_version(db, artifact)
    active = await resolve(db, artifact, version) if version is not None else None
    if active is None:
        raise NotFoundError(message=MISSING)
    return active


def validate_submission(
    active: VisitorAction, payload: dict[str, JsonValue], uploads: Sequence[Upload]
) -> None:
    grant = active.grant
    fields = active.action.fields
    if (
        (
            not active.action.schema_input
            and any(fields.get(name) in {None, "file", "files"} for name in payload)
        )
        or next(file_refs(payload), None) is not None
        or len(uploads) > grant.max_files
        or sum(len(u.data) for u in uploads) > grant.max_mb * 1024 * 1024
        or any(
            fields.get(u.field) not in {"file", "files"}
            or (u.filename or "").rpartition(".")[2].lower() not in grant.suffixes
            for u in uploads
        )
    ):
        raise BadRequestError(message="Check the inputs and file limits for this App.")


async def admit(db: AsyncSession, key: str, generation: UUID) -> Grant:
    """Charge the reviewed App before request parsing. Recheck under lock at execution."""
    active = await granted(db, key)
    grant = active.grant
    if grant.generation != generation:
        raise NotFoundError(message=MISSING)
    decision = await rate_limit.consume_with_local_floor(
        surface="artifact_action",
        caller=f"public:{active.artifact.id}",
        limit=rate_limit.Limit(attempts=grant.runs_per_minute),
    )
    if not decision.allowed:
        raise RateLimitError(message="This App is busy. Try again in a minute.")
    return grant


async def start(
    db: AsyncSession,
    key: str,
    generation: UUID,
    payload: dict[str, JsonValue],
    uploads: Sequence[Upload],
) -> VisitorReceipt:
    active = await granted(db, key, lock=True)
    grant = active.grant
    if grant.generation != generation:
        raise NotFoundError(message=MISSING)
    validate_submission(active, payload, uploads)
    try:
        started = await WorkflowExecutionService(db).start(
            active.actor,
            grant.workflow_id,
            triggered_by=WorkflowRunTrigger.APP,
            public_origin=True,
            run_input=payload,
            uploads=uploads,
            source_artifact_id=active.artifact.id,
            source_version_number=active.version.number,
        )
    except AppException as exc:
        # A graph refusal can name an internal resource. Never forward its details.
        if exc.status_code >= 500:
            raise
        raise BadRequestError(message="The App could not start with these inputs.") from exc
    if started.workflow_version_id != grant.workflow_version_id:
        raise NotFoundError(message=MISSING)
    run = await run_repo.get_run(db, started.id, organization_id=active.actor.organization_id)
    if run is None:
        raise NotFoundError(message=MISSING)
    receipt = VisitorReceipt(run_id=started.id, receipt=secrets.token_urlsafe(32))
    await run_repo.update_run(
        db,
        run=run,
        update_data={
            "visitor_digest": active.digest(receipt.receipt),
            "visitor_hours": grant.retention_hours,
        },
    )
    await record_audit(
        db,
        actor_user_id=None,
        organization_id=active.actor.organization_id,
        action="artifact.public_action_started",
        target_type="artifact",
        target_id=str(active.artifact.id),
        details={
            "version": active.version.number,
            "workflow_id": str(grant.workflow_id),
            "run_id": str(run.id),
        },
    )
    return receipt


async def task(
    db: AsyncSession, key: str, receipt: VisitorReceipt
) -> tuple[WorkflowRun, PublicExecution]:
    active = await granted(db, key)
    run = await run_repo.get_run(db, receipt.run_id, organization_id=active.actor.organization_id)
    if (
        run is None
        or run.source_artifact_id != active.artifact.id
        or not run.public_origin
        or not run.visitor_digest
        or not run.visitor_hours
        or not secrets.compare_digest(run.visitor_digest, active.digest(receipt.receipt))
        or (
            run.ended_at is not None
            and run.ended_at + timedelta(hours=run.visitor_hours) <= datetime.now(UTC)
        )
    ):
        raise NotFoundError(message=MISSING)
    return run, active.grant


def deliverables(run: WorkflowRun, grant: PublicExecution) -> set[UUID]:
    if not grant.results or run.status != WorkflowRunStatus.SUCCEEDED:
        return set()
    return {ref.file_id for ref in file_refs(run.output)}


async def state(db: AsyncSession, key: str, receipt: VisitorReceipt) -> ArtifactActionRun:
    run, grant = await task(db, key, receipt)
    status = WorkflowRunStatus(run.status)
    output = run.output if status == WorkflowRunStatus.SUCCEEDED and run.output else {}
    ids = deliverables(run, grant)
    files = []
    for file_id in sorted(ids):
        row = await file_repo.get_for_run(
            db, file_id, organization_id=run.organization_id, workflow_run_id=run.id
        )
        if row is not None:
            files.append(row)
    structured = output.get("structured")
    return ArtifactActionRun(
        status=run.status,
        finished=status.is_terminal,
        paused=status
        in {
            WorkflowRunStatus.WAITING_APPROVAL,
            WorkflowRunStatus.WAITING_FOR_USER,
            WorkflowRunStatus.NEEDS_ATTENTION,
        },
        run_path=None,
        output_text=output.get("text") if isinstance(output.get("text"), str) else None,
        output_structured=artifact_actions.without_files(structured)
        if isinstance(structured, dict) and structured.get("kind") != "file"
        else None,
        files=[
            AppTaskDeliverable(
                id=f.id, name=f.filename or "result", content_type=f.content_type, size=f.byte_size
            )
            for f in files
        ],
    )


async def download(db: AsyncSession, key: str, receipt: VisitorReceipt, file_id: UUID) -> bytes:
    run, grant = await task(db, key, receipt)
    if file_id not in deliverables(run, grant):
        raise NotFoundError(message=MISSING)
    row = await file_repo.get_for_run(
        db, file_id, organization_id=run.organization_id, workflow_run_id=run.id
    )
    if row is None:
        raise NotFoundError(message=MISSING)
    try:
        return await get_file_storage().load(row.storage_path)
    except FileNotFoundError as exc:
        raise NotFoundError(message=MISSING) from exc
