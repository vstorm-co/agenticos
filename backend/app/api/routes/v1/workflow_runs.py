"""Workflow run routes - start, cancel, read, list, and tail events.

`POST /workflow-runs` names an existing workflow in its body rather than a
path segment, but the authorization shape is the same as a per-resource
route: `WorkflowExecutionService` resolves access to that one workflow and
reports a refusal as "not found", so no `require(...)` gate belongs here -
see the `permissions-rbac` skill. `GET /workflow-runs` is the one true
collection route (it can list across every workflow the caller may see) and
carries the collection gate to match.

`resume_router` is the one door here with no sign-in: a run's resume link,
which a Resume link step hands on, is its own credential.
"""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from fastapi.exceptions import RequestValidationError
from pydantic import StringConstraints
from pydantic import ValidationError as SchemaError

from app.api.deps import (
    Auth,
    WorkflowExecutionSvc,
    WorkflowResumeSvc,
    limit_workflow_run,
    require,
)
from app.api.public_api import INTERNAL, PUBLIC
from app.api.routes.v1._stored_bytes import stored_file_response
from app.core.config import settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.field_errors import field_details
from app.core.permissions import Perm
from app.db.models.workflow_run import WorkflowRunMode, WorkflowRunStatus, WorkflowRunTrigger
from app.schemas.agent import QuestionAnswers
from app.schemas.reply_expectation import ReplyExpectation, ReplyExpectationEdit
from app.schemas.workflow_log_entry import (
    LOG_SUMMARY_DAYS,
    LogFilters,
    WorkflowLogEntryList,
    WorkflowLogSummary,
    WorkflowRecentLogs,
    is_run_filter,
    is_time_zone,
)
from app.schemas.workflow_run import (
    WaitingWorkflowQuestionList,
    WorkflowEventList,
    WorkflowFileList,
    WorkflowNodeRunList,
    WorkflowQuestionRead,
    WorkflowResumed,
    WorkflowRunFilters,
    WorkflowRunGraph,
    WorkflowRunList,
    WorkflowRunRead,
    WorkflowRunStart,
    WorkflowStepResolve,
)
from app.services.workflow_execution.exceptions import WorkflowFileQuotaError
from app.services.workflow_execution.resume import read_workflow_body, require_resume_token
from app.services.workflow_execution.staged_files import Upload

router = APIRouter(dependencies=[PUBLIC])
resume_router = APIRouter()
OutcomeFilter = Annotated[
    list[Annotated[str, StringConstraints(max_length=256)]] | None,
    Query(
        max_length=20,
        description="Only lines that left by this outcome - a port, or `error`. Repeat it to "
        "match any of several. A value listing ports joined by a comma and a space, as a line "
        "that left by several shows them, counts as those ports.",
    ),
]
"""The listing's and the summary's outcome filter: any of the ports given."""

logs_router = APIRouter(dependencies=[PUBLIC])
org_logs_router = APIRouter(dependencies=[PUBLIC])


@router.post(
    "",
    response_model=WorkflowRunRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_workflow_run)],
)
async def start_workflow_run(
    data: WorkflowRunStart, service: WorkflowExecutionSvc, ctx: Auth
) -> Any:
    """Start a run of `data.workflow_id`'s current published version (or, in
    `test` mode, a snapshot of its current draft graph).

    With `step`, a test run keeps only that step and the steps leading to it,
    and the known outputs it names stand in for those steps; a step inside a
    loop, or one the draft does not have, answers 409 `STEP_NOT_TESTABLE`.

    The selected trigger's input contract is checked before admission. Invalid
    input or a validation resource limit answers 422 `WORKFLOW_RUN_INPUT_INVALID`
    with field paths. Busy schema validators answer 429; an unavailable validator
    answers 503 `WORKFLOW_INPUT_VALIDATION_UNAVAILABLE`. These refusals create no run.

    Rate-limited per caller like `POST /agents/{id}/run`; over the allowance
    answers 429 with `Retry-After`."""
    return await service.start(
        ctx,
        data.workflow_id,
        mode=data.mode,
        run_input=data.input,
        deadline_seconds=data.deadline_seconds,
        step=data.step,
        entry_node_id=data.entry_node_id,
        notify_when_done=data.notify_when_done,
    )


@router.post(
    "/with-files",
    response_model=WorkflowRunRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_workflow_run)],
)
async def start_workflow_run_with_files(
    service: WorkflowExecutionSvc,
    ctx: Auth,
    start: str = Form(
        description="The run to start, as `POST /workflow-runs` takes it, as a JSON string"
    ),
    files: list[UploadFile] = File(description="The files, each for one file field"),
    fields: list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]] = Form(
        description="The file field each file is for, in the order of `files`"
    ),
) -> Any:
    """Start a run with files uploaded for the trigger's `file` and `files` fields.

    Each file becomes one of the run's own files, kept as long as the run's files
    are, and its reference is put in its field: a `file` field takes one, a `files`
    field up to 20, in the order sent. A file field must not hold a reference written
    into `start.input`. Files are documents, spreadsheets, text and images of up to
    `MAX_UPLOAD_SIZE_MB` each; together at most `WORKFLOW_RUN_MAX_FILE_BYTES` (413
    `FILE_QUOTA_EXCEEDED`). A file for a field that takes none, or more files than a
    field takes, is 422 `WORKFLOW_RUN_INPUT_INVALID`; otherwise as `POST /workflow-runs`."""
    try:
        data = WorkflowRunStart.model_validate_json(start)
    except SchemaError as exc:
        problems = [
            {**problem, "loc": ("body", "start", *problem["loc"])}
            for problem in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
        raise RequestValidationError(problems) from exc
    if len(fields) != len(files):
        message = "Name one file field for each file"
        raise ValidationError(message=message, details=field_details("fields", message))
    per_file = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1
    uploads: list[Upload] = []
    total = 0
    for field, file in zip(fields, files, strict=True):
        content = await file.read(per_file)
        total += len(content)
        if total > settings.WORKFLOW_RUN_MAX_FILE_BYTES:
            raise WorkflowFileQuotaError(
                scope="run", limit=settings.WORKFLOW_RUN_MAX_FILE_BYTES, stored=0, requested=total
            )
        uploads.append(Upload(field=field, filename=file.filename, data=content))
    return await service.start(
        ctx,
        data.workflow_id,
        mode=data.mode,
        run_input=data.input,
        deadline_seconds=data.deadline_seconds,
        step=data.step,
        entry_node_id=data.entry_node_id,
        uploads=uploads,
        notify_when_done=data.notify_when_done,
    )


@router.get(
    "", response_model=WorkflowRunList, dependencies=[Depends(require(Perm.WORKFLOWS_VIEW))]
)
async def list_workflow_runs(
    service: WorkflowExecutionSvc,
    ctx: Auth,
    workflow_id: UUID | None = Query(default=None),
    run_status: list[WorkflowRunStatus] | None = Query(
        default=None, alias="status", description="Only runs in one of these states"
    ),
    mode: WorkflowRunMode | None = Query(default=None),
    step_test: bool | None = Query(
        default=None,
        description="Only step tests when true; leave them out when false",
    ),
    triggered_by: WorkflowRunTrigger | None = Query(default=None),
    created_after: datetime | None = Query(default=None, description="Started at or after"),
    created_before: datetime | None = Query(default=None, description="Started before"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Runs this caller may see, newest first - across every workflow they can view,
    or narrowed to one with `workflow_id` - filtered by state, mode, what started
    them, when, and whether a test ran one step."""
    filters = WorkflowRunFilters(
        statuses=tuple(run_status or ()),
        mode=mode,
        step_test=step_test,
        triggered_by=triggered_by,
        created_after=created_after,
        created_before=created_before,
    )
    return await service.list(ctx, workflow_id=workflow_id, filters=filters, skip=skip, limit=limit)


@router.get(
    "/waiting-questions", response_model=WaitingWorkflowQuestionList, openapi_extra=INTERNAL
)
async def list_waiting_workflow_questions(
    service: WorkflowExecutionSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> Any:
    """Find unanswered workflow questions the signed-in person can still answer."""
    return await service.list_waiting_questions(ctx, skip=skip, limit=limit)


@router.get("/{run_id}", response_model=WorkflowRunRead)
async def get_workflow_run(run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth) -> Any:
    """One run's current state."""
    return await service.get(ctx, run_id)


@router.get("/{run_id}/questions", response_model=list[WorkflowQuestionRead])
async def get_workflow_questions(run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth) -> Any:
    """The agent questions this workflow is waiting on you to answer.

    Only questions put to the caller are returned. Reloading the chat or run
    view reads the same saved questions without starting another execution.
    Questions from active, synchronously called workflows are included when
    the caller may view them. Answer using each entry's owning workflow run id.
    Cards are offered only while the caller may still run that workflow,
    including access granted by a per-workflow use grant.
    """
    return await service.questions(ctx, run_id)


@router.post("/{run_id}/nodes/{node_run_id}/answers", response_model=WorkflowRunRead)
async def answer_workflow_questions(
    run_id: UUID,
    node_run_id: UUID,
    data: QuestionAnswers,
    service: WorkflowExecutionSvc,
    ctx: Auth,
) -> Any:
    """Save answers and queue the waiting step to continue its agent conversation.

    Only the person asked may answer. Tool call ids bind the answers to the
    current questions; a stale answer cannot answer a later question. The
    workflow worker continues the same agent run under its current budget and
    authority checks. This request makes no model call.
    """
    return await service.answer_questions(ctx, run_id, node_run_id, data.responses)


@router.post("/{run_id}/cancel", response_model=WorkflowRunRead)
async def cancel_workflow_run(run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth) -> Any:
    """Stop a run: no further node ever dispatches for it."""
    return await service.cancel(ctx, run_id)


@router.post(
    "/{run_id}/retry",
    response_model=WorkflowRunRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_workflow_run)],
)
async def retry_workflow_run(run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth) -> Any:
    """Run again what a failed, cancelled or over-budget run ran, from where it
    stopped: each step that succeeded there hands on its output instead of running
    again. A run that did not end that way answers 409 `WORKFLOW_RUN_NOT_RETRYABLE`.

    A run that is still live with a step that needs attention is not retried: resolve
    the step in place with `POST /workflow-runs/{id}/steps/{node_run_id}/rerun`.

    Rate-limited like starting a run."""
    return await service.retry(ctx, run_id)


@router.post("/{run_id}/steps/{node_run_id}/rerun", response_model=WorkflowRunRead)
async def resolve_workflow_run_step(
    run_id: UUID,
    node_run_id: UUID,
    body: WorkflowStepResolve,
    service: WorkflowExecutionSvc,
    ctx: Auth,
) -> Any:
    """Decide what becomes of a step that needs attention, on the run it is in.

    Who may: as for cancelling - the person who started the run, or an editor of its
    workflow - and for a test run, only an editor. An API key reaches only runs of public
    origin; any other run answers 404.

    `choice` is one of `run_again` (queue the step for a new try), `use_error_route`
    (treat it as failed and take its error route, or its loop's item-error policy),
    `fail_run` (end the run with the step marked failed) or `use_late_result` (take the
    result it reported after its try was given up on). Only this step is touched.

    Answers 409 `WORKFLOW_RUN_TERMINAL` for a run that ended and 409
    `WORKFLOW_STEP_NOT_RESOLVABLE` when the step does not need attention (a second
    click), has no error route, or has no late result; 404 `WORKFLOW_STEP_NOT_FOUND`
    for a step of another run."""
    return await service.resolve_step(ctx, run_id, node_run_id, body)


@router.post("/{run_id}/steps/{node_run_id}/stop", response_model=WorkflowRunRead)
async def stop_workflow_run_step_agent(
    run_id: UUID, node_run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth
) -> Any:
    """Stop the agent a step is running, and let the rest of the run go on.

    Who may: as for cancelling - the person who started the run, or an editor of its
    workflow. An API key reaches only runs of public origin; any other run answers 404.

    The answer says the stop was asked for, not that it happened: the step reads
    `stop_requested` until the worker running the agent has cancelled its model and tool
    calls and recorded what they cost. The step then fails with `AGENT_STOPPED` and takes
    its error route, or - when a call that may have changed something was cut off - needs
    attention. Neither is tried again by itself. Asking again changes nothing. Cancelling
    the run stops its agents the same way.

    Answers 409 `WORKFLOW_STEP_NOT_STOPPABLE` when the step is not running an agent and 404
    `WORKFLOW_STEP_NOT_FOUND` for a step of another run."""
    return await service.stop_step_agent(ctx, run_id, node_run_id)


@router.put("/{run_id}/steps/{node_run_id}/reply-expectation", response_model=ReplyExpectation)
async def edit_workflow_reply_expectation(
    run_id: UUID,
    node_run_id: UUID,
    body: ReplyExpectationEdit,
    service: WorkflowExecutionSvc,
    ctx: Auth,
) -> Any:
    """Correct or pause a parked mail reply expectation.

    Uses step-resolution authority: the run's principal or a workflow editor,
    and only an editor for test runs. An executing check answers 409. The
    selected mailbox cannot change; `review_mailbox` explicitly accepts its
    renewed consent. A step needing attention still needs an explicit rerun.
    """
    return await service.edit_reply_expectation(ctx, run_id, node_run_id, body)


@router.get("/{run_id}/graph", response_model=WorkflowRunGraph)
async def get_workflow_run_graph(run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth) -> Any:
    """The graph this run executes - its version's, or a test run's draft snapshot."""
    return await service.graph(ctx, run_id)


@router.get("/{run_id}/nodes", response_model=WorkflowNodeRunList)
async def list_workflow_run_nodes(
    run_id: UUID,
    service: WorkflowExecutionSvc,
    ctx: Auth,
    node_run_id: Annotated[
        UUID | None, Query(description="Only this actual node-run instance, within this run")
    ] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
) -> Any:
    """Every step of this run, loop iterations included: its status, tries, cost
    and the error it last failed with."""
    return await service.node_runs(
        ctx,
        run_id,
        skip=skip,
        limit=limit,
        **({"node_run_id": node_run_id} if node_run_id is not None else {}),
    )


@router.get("/{run_id}/logs", response_model=WorkflowLogEntryList)
async def list_workflow_run_logs(
    run_id: UUID,
    service: WorkflowExecutionSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
) -> Any:
    """The lines this run's steps wrote with a Quick Log, oldest first: in the order of their
    `seq`, the position each took in the log as it was written. Page with `skip` and `limit`
    (at most 500). Needs the `workflows:view` scope on a key, which reads only the runs the
    key reads only public-origin runs, including runs started by keys; any other run answers 404."""
    return await service.run_logs(ctx, run_id, skip=skip, limit=limit)


@router.get("/{run_id}/files", response_model=WorkflowFileList)
async def list_workflow_run_files(run_id: UUID, service: WorkflowExecutionSvc, ctx: Auth) -> Any:
    """Every file the run made, oldest first."""
    return await service.run_files(ctx, run_id)


@router.get("/{run_id}/files/{file_id}", response_model=None)
async def download_workflow_run_file(
    run_id: UUID, file_id: UUID, service: WorkflowExecutionSvc, ctx: Auth
) -> Any:
    """A file the run made or was started with, as a download.

    Always an attachment, never rendered inline: a file a workflow fetched is
    whatever a far side sent, so it is not served as a page of this origin."""
    row = await service.run_file(ctx, run_id, file_id)
    response = await stored_file_response(
        row.storage_path,
        media_type=row.content_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        attachment_name=row.filename or f"{row.id}",
    )
    if response is None:
        raise NotFoundError(message="File not found", details={"file_id": str(file_id)})
    return response


@router.get("/{run_id}/events", response_model=WorkflowEventList)
async def list_workflow_run_events(
    run_id: UUID,
    service: WorkflowExecutionSvc,
    ctx: Auth,
    after: str | None = Query(
        default=None, description="A cursor from a previous call's `next_cursor`"
    ),
    limit: int = Query(100, ge=1, le=500),
) -> Any:
    """This run's event stream, from `after` onward - backfill and live
    tailing through the same call."""
    return await service.events_since(ctx, run_id, after=after, limit=limit)


@resume_router.post(
    "/{run_id}/{token}", response_model=WorkflowResumed, status_code=status.HTTP_202_ACCEPTED
)
async def resume_workflow_run(
    run_id: UUID, token: str, request: Request, service: WorkflowResumeSvc
) -> Any:
    """Wake the run's Wait steps waiting for a call, each taking the JSON object sent,
    or `{}` for no body, as its `body`. No sign-in: the link is the credential, and
    one that is not the run's answers `404` as if there were no run."""
    require_resume_token(run_id, token)
    return await service.resume(run_id, token, body=await read_workflow_body(request.stream()))


@logs_router.get("/{workflow_id}/logs", response_model=WorkflowLogEntryList)
async def list_workflow_logs(
    workflow_id: UUID,
    service: WorkflowExecutionSvc,
    ctx: Auth,
    node_instance_id: UUID | None = Query(default=None, description="Only this step's lines"),
    outcome: OutcomeFilter = None,
    from_: datetime | None = Query(default=None, alias="from", description="Written at or after"),
    to: datetime | None = Query(default=None, description="Written before"),
    q: str | None = Query(default=None, max_length=200, description="Text in the message"),
    include_test: bool = Query(default=False, description="Lines written by test runs as well"),
    run: str | None = Query(
        default=None,
        description="Only this run's lines: a run id, the 4 or more characters it starts with, or `last` for the newest run that wrote a line",
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """A workflow's log, newest first (`created_at`, then `seq`): the lines its steps' Quick
    Logs wrote, narrowed by step, outcome, run, time window and text. Test runs are left out
    unless `include_test` asks for them. `run=last` narrows to the newest run that wrote a
    line (test runs counted only with `include_test`, public-origin runs only for a key). Page with `skip` and `limit` (at most 100); `total`
    counts every matching line. `from` and `to` are ISO 8601 timestamps, `from` inclusive and
    `to` exclusive. Gated like the workflow's runs: a key needs the `workflows:view` scope
    and reads only the lines of public-origin runs, including runs started by keys; a workflow the caller cannot view, or one of
    another organization, answers 404."""
    if run is not None and not is_run_filter(run, allow_last=True):
        message = "A run id, its first 4 or more characters, or last"
        raise ValidationError(message=message, details=field_details("run", message))
    filters = LogFilters(
        node_instance_id=node_instance_id,
        outcome=outcome,
        created_from=from_,
        created_to=to,
        query=q,
        include_test=include_test,
        run=run,
    )
    return await service.workflow_logs(ctx, workflow_id, filters=filters, skip=skip, limit=limit)


@logs_router.get("/{workflow_id}/logs/summary", response_model=WorkflowLogSummary)
async def get_workflow_log_summary(
    workflow_id: UUID,
    service: WorkflowExecutionSvc,
    ctx: Auth,
    days: int = Query(30, description="How many days back, today included: 7, 30 or 90"),
    tz: str = Query(
        default="UTC",
        max_length=64,
        description="The IANA time zone whose days are counted, such as `Europe/Warsaw`",
    ),
    node_instance_id: UUID | None = Query(default=None, description="Only this step's lines"),
    outcome: OutcomeFilter = None,
    q: str | None = Query(default=None, max_length=200, description="Text in the message"),
    include_test: bool = Query(default=False, description="Lines written by test runs as well"),
    run: str | None = Query(
        default=None,
        description="Only this run's lines: a run id, the 4 or more characters it starts with, or `last` for the newest run that wrote a line",
    ),
) -> Any:
    """A workflow's log counted per day and outcome, for a dashboard: the last `days` days
    (7, 30 or 90), today included. Days are those of the IANA time zone `tz` (UTC by default),
    and every day of the window is present, oldest first, with no entry for an outcome that
    left no line that day. It takes the listing's filters, `outcome` repeated included, all but
    its time window, which `days` sets. Test runs are left out unless `include_test` asks for them. Gated like the
    listing."""
    if days not in LOG_SUMMARY_DAYS:
        message = "One of 7, 30 or 90"
        raise ValidationError(message=message, details=field_details("days", message))
    if not is_time_zone(tz):
        message = "An IANA time zone name, such as Europe/Warsaw"
        raise ValidationError(message=message, details=field_details("tz", message))
    if run is not None and not is_run_filter(run, allow_last=True):
        message = "A run id, its first 4 or more characters, or last"
        raise ValidationError(message=message, details=field_details("run", message))
    filters = LogFilters(
        node_instance_id=node_instance_id,
        outcome=outcome,
        query=q,
        include_test=include_test,
        run=run,
    )
    return await service.workflow_log_summary(ctx, workflow_id, filters=filters, days=days, tz=tz)


@org_logs_router.get(
    "",
    response_model=WorkflowRecentLogs,
    dependencies=[Depends(require(Perm.WORKFLOWS_VIEW))],
)
async def list_recent_workflow_logs(
    service: WorkflowExecutionSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> Any:
    """The newest lines across every workflow this caller may view, newest first, each with its
    workflow's name, plus how many lines each outcome left in the last 24 hours. Test runs are
    never included. Page with `skip` and `limit` (at most 100); there is no total. A key needs
    the `workflows:view` scope and reads only the lines of public-origin runs, including runs
    started by keys."""
    return await service.recent_logs(ctx, skip=skip, limit=limit)
