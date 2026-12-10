"""The agents an App may run (#3898): which ones, starting one, and how its run stands.

A page's action may name an existing agent instead of a workflow. What it may name is
what its publisher reviewed: the publishing agent's own subagents - the agents it may
already delegate to - each one the person may run. The person who confirms the run is
who it runs as: their access, budget, approvals and credentials. The page holds no key.

An agent action takes what an agent takes: the person's `prompt`, and `files`. Files
are an App task's inputs (`app.services.app_task`), each copied into the person's own
chat attachments, so the agent reads them as it reads any attachment - with the reader
it uses (#3986). The run is queued as an asynchronous API run is
(`app.services.api_runs`) and parks on its questions instead of asking nobody: the
page shows them, and the person's answers go to `POST /runs/{id}/answers`, as any
parked question's do, continuing the same run.

One conversation per task: the task's first agent run opens it, in the task's Project
when it has one, and every later run of that task continues it, so the agent reads
what was asked and answered before. It is its opener's: another member continuing the
task is refused rather than handed someone else's history. A run with no task opens
a conversation of its own.

Results are the existing files the run presented (`present_file`). The console opens
or downloads them through their origin's own routes, which check the reader's access;
the page is told only their names, and nothing is copied or made again.
"""

import hashlib
import json
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.audit import record_audit
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.app_task import AppTask, AppTaskEventKind, AppTaskFile, AppTaskStatus
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.chat_file import ChatFile
from app.repositories import agent_run_repo
from app.repositories import app_task as task_repo
from app.repositories import background_job as background_job_repo
from app.repositories import conversation as conversation_repo
from app.schemas.agent import MAX_RUN_PROMPT_CHARS, AgentRunRequest, ParkedQuestion
from app.schemas.artifact import (
    ArtifactActionField,
    ArtifactActionRun,
    ArtifactActionRunStarted,
    ArtifactActionView,
)
from app.schemas.presented_file import PresentedFile, PresentedFileResult
from app.services import artifact_actions
from app.services.file_storage import delete_files_best_effort, get_file_storage
from app.worker.jobs import RUN_AGENT

SUBAGENT_IDS_RESOURCE = "subagent_ids"
"""The build resource naming the agents a page the agent publishes may run."""

PROMPT = "prompt"
FILES = "files"
MAX_FILES = 20
"""The most files one agent run takes, as a workflow's `files` field does."""

AGENT_FIELDS = (
    ArtifactActionField(
        name=PROMPT,
        label="Request",
        type="text",
        required=True,
        description="What the agent is asked to do",
    ),
    ArtifactActionField(
        name=FILES,
        label="Files",
        type="files",
        required=False,
        description="The task's files, sent to the agent as attachments",
    ),
)
"""What every agent action asks for: the agent's own input is a prompt and files."""

NOT_OPENER = (
    "This task's agent conversation belongs to the member who started it, so only they "
    "can continue it."
)

# An agent run that still needs a person, and one that has ended.
_PAUSED = frozenset({RunStatus.AWAITING_ANSWER.value, RunStatus.AWAITING_APPROVAL.value})
_GOING = frozenset({RunStatus.RUNNING.value, *_PAUSED})

_TASK_STATUS: dict[str, AppTaskStatus] = {
    RunStatus.RUNNING.value: AppTaskStatus.RUNNING,
    RunStatus.AWAITING_ANSWER.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    RunStatus.AWAITING_APPROVAL.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    RunStatus.COMPLETED.value: AppTaskStatus.COMPLETED,
    RunStatus.CANCELLED.value: AppTaskStatus.CANCELLED,
}
"""A task's status as its agent run's says; any other ended run failed the task."""


def subagent_ids(spec: AgentSpec) -> frozenset[UUID]:
    """The agents `spec` may delegate to: the agents a page it publishes may run."""
    return frozenset(ref.agent_id for ref in spec.subagents)


def task_status_of(run_status: str) -> AppTaskStatus:
    """The task status an agent run's status gives its task."""
    return _TASK_STATUS.get(run_status, AppTaskStatus.FAILED)


async def runnable_agent(db: AsyncSession, ctx: AuthContext, agent_id: UUID) -> Agent | None:
    """The agent, when `ctx` may run it now: in their organization, theirs to run,
    published and not archived. `None` otherwise, never saying which."""
    # Function-local, as are the run and upload services below: `app.services.artifact`
    # imports this module, and the registry reaches it back through the capabilities.
    from app.services.agent_registry import AgentRegistryService

    try:
        agent, _spec, _version = await AgentRegistryService(db).get_runnable_spec(ctx, agent_id)
    except NotFoundError, AuthorizationError, BadRequestError:
        return None
    return agent


async def bound_agents(
    db: AsyncSession, allowed: Collection[UUID], person: AuthContext
) -> dict[UUID, Agent]:
    """The allowlisted agents `person` may run now, by id. Others are left out, so they
    cannot be told from absent ones."""
    found: dict[UUID, Agent] = {}
    for agent_id in allowed:
        agent = await runnable_agent(db, person, agent_id)
        if agent is not None:
            found[agent.id] = agent
    return found


def find_agent(bound: dict[UUID, Agent], reference: UUID | str) -> Agent | str:
    """The bound agent a reference names - by id, exact name or slug - or why it names none."""
    if isinstance(reference, UUID):
        by_id = bound.get(reference)
        if by_id is not None:
            return by_id
    else:
        matches = [
            agent
            for agent in bound.values()
            if reference in (agent.name, agent.slug, str(agent.id))
        ]
        if len(matches) == 1:
            return matches[0]
        if matches:
            return f"Several subagents are named {reference!r}; pass the agent's id."
    return (
        f"Agent {str(reference)[:64]!r} is not one of this agent's subagents, or the person "
        "you act for may not run it, so a page cannot run it. Only your subagents can be "
        "actions."
    )


def view_of(agent: Agent, label: str) -> ArtifactActionView:
    """An agent action as the console offers it: the agent's name and its two fields."""
    return ArtifactActionView(
        kind="agent", agent_id=agent.id, name=agent.name, label=label, fields=list(AGENT_FIELDS)
    )


async def start(
    db: AsyncSession,
    ctx: AuthContext,
    artifact: Artifact,
    version: ArtifactVersion,
    agent_id: UUID,
    run_input: dict[str, Any],
    *,
    task: AppTask | None,
    idempotency_key: str | None,
) -> ArtifactActionRunStarted:
    """Queue a run of the agent `version` declares, as `ctx`, from the page `artifact`.

    The caller has decided `version` is the one `ctx` is served and, for a `task`, that
    `ctx` may continue it. Answers the run request to read the run's state by.

    Raises:
        AuthorizationError: Not a member acting as themselves, or a task whose
            conversation another member opened.
        NotFoundError: `version` does not declare the agent, or `ctx` may not run it
            now; the two are told alike.
        BadRequestError: The input is not a prompt and the task's files, or names a
            file that is not one of the task's current inputs, or whose copy is gone.
        RateLimitError: `ctx` started too many runs from this page in the last minute.
    """
    from app.services.api_runs import ApiRunService, AppRunOrigin

    await artifact_actions.require_member(db, ctx, artifact)
    declared = artifact_actions.actions_of(version.actions)
    if all(a.agent_id != agent_id for a in declared):
        raise NotFoundError(
            message=artifact_actions.NOT_FOUND, details={"artifact_id": str(artifact.id)}
        )
    if await runnable_agent(db, ctx, agent_id) is None:
        raise NotFoundError(
            message=artifact_actions.NOT_FOUND, details={"artifact_id": str(artifact.id)}
        )
    prompt, file_ids = _input(run_input, task)
    runs = ApiRunService(db)
    key = (
        None
        if idempotency_key is None
        else f"app:{artifact.id}:{task.id if task else '-'}:{idempotency_key}"
    )
    # Over the task's own file ids: the run is handed fresh copies of them each attempt,
    # so a retry is recognised before any copy is made.
    fingerprint = _fingerprint(agent_id, prompt, file_ids)
    if key is not None and (replayed := await runs.replayed(ctx, key, fingerprint)) is not None:
        return ArtifactActionRunStarted(run_id=replayed.id, status=replayed.status)
    await artifact_actions.admit(ctx, artifact)
    conversation_id = await _conversation(db, ctx, task)
    attached = await _attachments(db, ctx, task, file_ids, agent_id) if task is not None else []
    submission_id = uuid4()
    queued = await runs.queue(
        ctx,
        agent_id,
        AgentRunRequest(
            prompt=prompt,
            conversation_id=conversation_id,
            file_ids=[file_id for file_id, _name in attached],
        ),
        idempotency_key=key,
        app=AppRunOrigin(
            artifact_id=artifact.id,
            task_id=None if task is None else task.id,
            submission_id=submission_id,
        ),
        fingerprint=fingerprint,
    )
    if task is not None:
        await task_repo.add_event(
            db,
            organization_id=task.organization_id,
            task_id=task.id,
            actor_user_id=ctx.user_id,
            kind=AppTaskEventKind.SUBMITTED.value,
            revision=task.revision,
            workflow_run_id=None,
            idempotency_key=idempotency_key,
            details={
                "agent_id": str(agent_id),
                "run_request_id": str(queued.id),
                "submission_id": str(submission_id),
                "files": [name for _file_id, name in attached],
            },
        )
        await task_repo.touch(db, task, now=datetime.now(UTC), status=AppTaskStatus.QUEUED.value)
    # The prompt and files are the person's: the trail names the run request, which holds them.
    await record_audit(
        db,
        actor_user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        action="artifact.action_started",
        target_type="artifact",
        target_id=str(artifact.id),
        details={
            "artifact_id": str(artifact.id),
            "version": version.number,
            "agent_id": str(agent_id),
            "run_request_id": str(queued.id),
            **({"app_task_id": str(task.id)} if task is not None else {}),
        },
    )
    return ArtifactActionRunStarted(run_id=queued.id, status=queued.status)


def _fingerprint(agent_id: UUID, prompt: str, file_ids: list[str]) -> str:
    """An agent action's request as the person sent it, the same on every retry."""
    body = {"agent_id": str(agent_id), "prompt": prompt, "files": file_ids}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _input(run_input: dict[str, Any], task: AppTask | None) -> tuple[str, list[str]]:
    """The prompt and the task input ids an agent action was given, checked."""
    unknown = set(run_input) - {PROMPT, FILES}
    if unknown:
        field = sorted(unknown)[0]
        raise _invalid(field, "An agent action takes a prompt and files only")
    prompt = run_input.get(PROMPT)
    if not isinstance(prompt, str) or not prompt.strip():
        raise _invalid(PROMPT, "Say what the agent is asked to do")
    if len(prompt) > MAX_RUN_PROMPT_CHARS:
        raise _invalid(PROMPT, "The request is too long")
    files = run_input.get(FILES) or []
    if (
        not isinstance(files, list)
        or not all(isinstance(item, str) for item in files)
        or len(files) > MAX_FILES
        or len(set(files)) != len(files)
    ):
        raise _invalid(FILES, f"Name at most {MAX_FILES} of the task's files by id, once each")
    if files and task is None:
        raise _invalid(FILES, "Files are sent from an App task; open one first")
    return prompt, files


def _invalid(field: str, message: str) -> BadRequestError:
    return BadRequestError(message=message, details={"field": field})


async def _conversation(db: AsyncSession, ctx: AuthContext, task: AppTask | None) -> UUID | None:
    """The conversation this run continues: the task's, opened on its first run in the
    task's Project; `None` for a run with no task, which opens its own."""
    if task is None:
        return None
    if task.conversation_id is not None:
        conversation = await conversation_repo.get_conversation_by_id(db, task.conversation_id)
        if conversation is not None and conversation.organization_id == ctx.organization_id:
            if conversation.user_id != ctx.user_id:
                raise AuthorizationError(message=NOT_OPENER, details={"task_id": str(task.id)})
            return conversation.id
    opened = await conversation_repo.create_conversation(
        db,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        title=task.title,
        origin="api",
        project_id=task.project_id,
    )
    task.conversation_id = opened.id
    await db.flush()
    return opened.id


async def _attachments(
    db: AsyncSession, ctx: AuthContext, task: AppTask, file_ids: list[str], agent_id: UUID
) -> list[tuple[UUID, str]]:
    """Each named task input as the person's own chat attachment, read as the agent reads.

    A copy per run, as a workflow run gets its own copy: the task's input stays the
    task's, and the attachment is the conversation's.
    """
    from app.services.file_upload import FileUploadService

    inputs = {str(row.id): row for row in await task_repo.active_inputs(db, task.id)}
    uploads = FileUploadService(db)
    rows: list[tuple[AppTaskFile, str]] = []
    # Every file is checked before any is copied: a refusal part-way left the
    # copies already stored with no row to find them by (Codex on #3991).
    for file_id in file_ids:
        row = inputs.get(file_id)
        if row is None or row.field != FILES:
            raise _invalid(FILES, "This file is not one of the task's inputs for it")
        if row.storage_path is None:
            raise _invalid(FILES, "This file is no longer kept by the task; add it again")
        allowed, refusal = uploads.validate_upload(row.content_type, row.byte_size, row.filename)
        if not allowed:
            raise _invalid(FILES, refusal or "This file cannot be attached to a chat")
        rows.append((row, row.storage_path))
    assert ctx.user_id is not None, "require_member has checked a person"
    storage = get_file_storage()
    copies: list[ChatFile] = []
    try:
        for row, storage_path in rows:
            copies.append(
                await uploads.upload_for(
                    ctx,
                    user_id=ctx.user_id,
                    file_data=await storage.load(storage_path),
                    filename=row.filename,
                    content_type=row.content_type,
                    agent_id=agent_id,
                )
            )
    except Exception:
        # The rows roll back with the request; the bytes would not.
        await delete_files_best_effort([copy.storage_path for copy in copies])
        raise
    return [(copy.id, row.filename) for copy, (row, _path) in zip(copies, rows, strict=True)]


async def state(
    db: AsyncSession, ctx: AuthContext, artifact: Artifact, request_id: UUID
) -> ArtifactActionRun:
    """How an agent run this page queued for `ctx` stands, for the page to read.

    Its status, its latest answer, the questions it waits on, the files it presented
    and a short error. A task's status follows it.

    Raises:
        NotFoundError: No such run request, or one another page or person asked for.
    """
    from app.services.api_runs import ApiRunService

    job = await background_job_repo.get(db, request_id)
    if job is None or job.kind != RUN_AGENT.kind or job.organization_id != ctx.organization_id:
        raise NotFoundError(message="Run not found", details={"run_id": str(request_id)})
    payload = RUN_AGENT.load(job.payload)
    if payload.artifact_id != artifact.id or payload.user_id != ctx.subject_id:
        raise NotFoundError(message="Run not found", details={"run_id": str(request_id)})
    request = ApiRunService.read_request(job)
    run = (
        await agent_run_repo.get_run(db, request.result.run_id, organization_id=ctx.organization_id)
        if request.result is not None
        else None
    )
    if run is None:
        status = "failed" if request.status == "completed" else request.status
        finished = status not in {"queued", "running"}
        await settle_task(
            db, ctx.organization_id, payload.app_task_id, status, payload.app_submission_id
        )
        return ArtifactActionRun(
            status=status,
            finished=finished,
            paused=False,
            error_message=artifact_actions.short_error(request.error) if finished else None,
            task_id=payload.app_task_id,
            conversation_id=payload.conversation_id,
            run_path=None,
        )
    questions = await _questions(db, ctx, run)
    await settle_task(
        db, ctx.organization_id, payload.app_task_id, run.status, payload.app_submission_id
    )
    return ArtifactActionRun(
        status=run.status,
        finished=run.status not in _GOING,
        paused=run.status in _PAUSED,
        output_text=await task_repo.last_answer_of_run(db, run.id),
        error_message=artifact_actions.short_error(run.error)
        if run.status not in _GOING and run.status != RunStatus.COMPLETED.value
        else None,
        questions=questions,
        agent_run_id=run.id,
        results=await presented(db, run.id),
        task_id=payload.app_task_id,
        conversation_id=payload.conversation_id,
        # A run waiting on its person is answered, or approved, in its conversation.
        run_path=f"/chat?id={payload.conversation_id}" if run.status in _PAUSED else None,
    )


async def _questions(db: AsyncSession, ctx: AuthContext, run: AgentRun) -> list[ParkedQuestion]:
    # Function-local: the runner reaches the App services through the capabilities.
    from app.services.agent_runner import AgentRunnerService

    return list(await AgentRunnerService(db).parked_questions(ctx, run))


async def presented(db: AsyncSession, run_id: UUID) -> list[PresentedFile]:
    """The files an agent run presented, each once, in the order it presented them."""
    found: dict[tuple[str, str], PresentedFile] = {}
    for result in await task_repo.presented_by_run(db, run_id):
        try:
            file = PresentedFileResult.model_validate_json(result).presented_file
        except ValidationError:
            # A refusal the tool answered in words, not a file.
            continue
        found[(file.origin.model_dump_json(), file.path)] = file
    return list(found.values())


async def settle_task(
    db: AsyncSession,
    organization_id: UUID,
    task_id: UUID | None,
    status: str,
    submission_id: UUID | None,
) -> None:
    """Record an agent run's status - or its request's `queued` - on its App task, when
    there is one, it is still there and the run is still its latest submission.

    An older run of the task, polled by a page still showing it or ended by the worker,
    must not set the status the newer run gave the task.
    """
    if task_id is None or submission_id is None:
        return
    task = await task_repo.get(db, task_id, organization_id=organization_id)
    if task is None or await task_repo.latest_submission_id(db, task_id) != str(submission_id):
        return
    settled = (AppTaskStatus.QUEUED if status == "queued" else task_status_of(status)).value
    if task.status != settled:
        task.status = settled
        await db.flush()
