"""An App running an existing agent, without a database (#3898).

`tests/integration/test_app_agent_actions.py` runs the path on real rows. These pin the
decisions: which agents a page may name, what an agent action takes, the one
conversation per task and whose it is, how a task's files become attachments, and how
the run request, its run, its questions and its presented files read to the page.
"""

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.app_task import AppTask, AppTaskStatus
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.background_job import BackgroundJob
from app.schemas.agent import AgentRunResult, ParkedQuestion, RunRequestRead
from app.schemas.artifact import ActionRequest, ArtifactAction
from app.schemas.presented_file import PresentedFile, PresentedFileOrigin, PresentedFileResult
from app.services import app_agent_actions as actions
from app.services import artifact_actions
from app.services.authz.types import Credential, Execution, Principal
from app.worker.jobs import RUN_AGENT, RunAgent

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()
PERSON = uuid.uuid4()


def _ctx(user_id: uuid.UUID | None = PERSON) -> Principal:
    return Principal(
        user_id=user_id,
        organization_id=ORG,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _agent(name: str = "Reviewer", slug: str = "reviewer") -> Agent:
    return Agent(id=uuid.uuid4(), organization_id=ORG, name=name, slug=slug)


def _artifact() -> Artifact:
    return Artifact(id=uuid.uuid4(), organization_id=ORG)


def _version(*agent_ids: uuid.UUID) -> ArtifactVersion:
    return ArtifactVersion(
        id=uuid.uuid4(),
        number=3,
        actions=[{"agent_id": str(agent_id), "label": "Review"} for agent_id in agent_ids],
    )


def _task(conversation_id: uuid.UUID | None = None) -> AppTask:
    return AppTask(
        id=uuid.uuid4(),
        organization_id=ORG,
        artifact_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        folder="Contracts",
        title="March invoices",
        status="draft",
        revision=2,
        conversation_id=conversation_id,
    )


def _db() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    return db


# Which agents, and how one is named ---------------------------------------------------


def test_the_agents_a_page_may_run_are_the_publishing_agent_s_subagents():
    first, second = uuid.uuid4(), uuid.uuid4()
    spec = AgentSpec(
        name="Desk",
        subagents=[
            {"agent_id": first, "agent_version_id": uuid.uuid4()},
            {"agent_id": second, "agent_version_id": uuid.uuid4()},
        ],
    )
    assert actions.subagent_ids(spec) == {first, second}


@pytest.mark.parametrize(
    ("run_status", "task_status"),
    [
        ("running", AppTaskStatus.RUNNING),
        ("awaiting_answer", AppTaskStatus.WAITING_FOR_ANSWERS),
        ("awaiting_approval", AppTaskStatus.WAITING_FOR_ANSWERS),
        ("completed", AppTaskStatus.COMPLETED),
        ("cancelled", AppTaskStatus.CANCELLED),
        ("budget_exceeded", AppTaskStatus.FAILED),
        ("guardrail_blocked", AppTaskStatus.FAILED),
    ],
)
def test_a_task_follows_its_agent_run(run_status: str, task_status: AppTaskStatus):
    assert actions.task_status_of(run_status) is task_status


async def test_an_agent_is_runnable_only_as_the_registry_says():
    agent = _agent()
    with patch(
        "app.services.agent_registry.AgentRegistryService.get_runnable_spec",
        AsyncMock(return_value=(agent, MagicMock(), uuid.uuid4())),
    ):
        assert await actions.runnable_agent(_db(), _ctx(), agent.id) is agent
    for refusal in (
        NotFoundError(message="gone"),
        AuthorizationError(message="not yours"),
        BadRequestError(message="archived"),
    ):
        with patch(
            "app.services.agent_registry.AgentRegistryService.get_runnable_spec",
            AsyncMock(side_effect=refusal),
        ):
            assert await actions.runnable_agent(_db(), _ctx(), agent.id) is None


async def test_bound_agents_leave_out_the_ones_the_person_may_not_run():
    mine, theirs = _agent(), _agent("Other", "other")
    with patch.object(
        actions,
        "runnable_agent",
        AsyncMock(side_effect=lambda _db, _ctx, agent_id: mine if agent_id == mine.id else None),
    ):
        assert await actions.bound_agents(_db(), [mine.id, theirs.id], _ctx()) == {mine.id: mine}


def test_an_agent_is_found_by_id_name_or_slug_and_refused_otherwise():
    reviewer, writer = _agent(), _agent("Writer", "writer")
    bound = {reviewer.id: reviewer, writer.id: writer}
    assert actions.find_agent(bound, reviewer.id) is reviewer
    assert actions.find_agent(bound, "Writer") is writer
    assert actions.find_agent(bound, "reviewer") is reviewer
    assert actions.find_agent(bound, str(writer.id)) is writer
    unknown = actions.find_agent(bound, uuid.uuid4())
    assert isinstance(unknown, str) and "not one of this agent's subagents" in unknown
    assert "not one of" in str(actions.find_agent(bound, "Nobody"))
    twin = _agent("Writer", "writer-2")
    ambiguous = actions.find_agent({**bound, twin.id: twin}, "Writer")
    assert isinstance(ambiguous, str) and "Several subagents" in ambiguous


def test_an_agent_action_asks_for_a_prompt_and_files():
    agent = _agent()
    view = actions.view_of(agent, "Review it")
    assert (view.kind, view.agent_id, view.workflow_id, view.name, view.label) == (
        "agent",
        agent.id,
        None,
        "Reviewer",
        "Review it",
    )
    assert [(f.name, f.type, f.required) for f in view.fields] == [
        ("prompt", "text", True),
        ("files", "files", False),
    ]


def test_a_declaration_names_one_workflow_or_one_agent():
    assert ActionRequest(agent="Reviewer").agent == "Reviewer"
    for wrong in ({}, {"workflow": "Refund", "agent": "Reviewer"}):
        with pytest.raises(ValueError, match="either a workflow or an agent"):
            ActionRequest.model_validate(wrong)
    with pytest.raises(ValueError, match="either a workflow or an agent"):
        ArtifactAction(label="Both", workflow_id=uuid.uuid4(), agent_id=uuid.uuid4())
    agent_id = uuid.uuid4()
    assert artifact_actions.stored([ArtifactAction(agent_id=agent_id, label="Review")]) == [
        {"agent_id": str(agent_id), "label": "Review"}
    ]


# What an agent action takes -----------------------------------------------------------


@pytest.mark.parametrize(
    ("run_input", "field"),
    [
        ({"prompt": "Go", "order": "7"}, "order"),
        ({}, "prompt"),
        ({"prompt": "   "}, "prompt"),
        ({"prompt": 3}, "prompt"),
        ({"prompt": "x" * 500_001}, "prompt"),
        ({"prompt": "Go", "files": "one"}, "files"),
        ({"prompt": "Go", "files": [1]}, "files"),
        ({"prompt": "Go", "files": ["a", "a"]}, "files"),
        ({"prompt": "Go", "files": [str(n) for n in range(21)]}, "files"),
    ],
)
def test_an_agent_action_refuses_anything_but_a_prompt_and_files(
    run_input: dict[str, Any], field: str
):
    with pytest.raises(BadRequestError) as refused:
        actions._input(run_input, _task())
    assert refused.value.details == {"field": field}


def test_files_need_a_task_and_a_prompt_alone_does_not():
    with pytest.raises(BadRequestError, match="open one first"):
        actions._input({"prompt": "Go", "files": ["a"]}, None)
    assert actions._input({"prompt": "Go", "files": None}, None) == ("Go", [])
    assert actions._input({"prompt": "Go", "files": ["a", "b"]}, _task()) == ("Go", ["a", "b"])


# One conversation per task ------------------------------------------------------------


async def test_a_run_with_no_task_opens_its_own_conversation():
    assert await actions._conversation(_db(), _ctx(), None) is None


async def test_the_first_run_of_a_task_opens_its_conversation_in_its_project():
    task, db = _task(), _db()
    opened = SimpleNamespace(id=uuid.uuid4())
    with patch.object(
        actions.conversation_repo, "create_conversation", AsyncMock(return_value=opened)
    ) as create:
        assert await actions._conversation(db, _ctx(), task) == opened.id
    assert task.conversation_id == opened.id
    assert create.await_args.kwargs == {
        "organization_id": ORG,
        "user_id": PERSON,
        "title": "March invoices",
        "origin": "api",
        "project_id": task.project_id,
    }


async def test_later_runs_continue_the_task_s_conversation_as_its_opener_only():
    task = _task(uuid.uuid4())
    kept = SimpleNamespace(id=task.conversation_id, organization_id=ORG, user_id=PERSON)
    with patch.object(
        actions.conversation_repo, "get_conversation_by_id", AsyncMock(return_value=kept)
    ):
        assert await actions._conversation(_db(), _ctx(), task) == task.conversation_id
        with pytest.raises(AuthorizationError, match="only they can continue it"):
            await actions._conversation(_db(), _ctx(uuid.uuid4()), task)


@pytest.mark.parametrize("found", [None, "other organization"])
async def test_a_gone_conversation_is_opened_again(found: str | None):
    task = _task(uuid.uuid4())
    elsewhere = SimpleNamespace(id=task.conversation_id, organization_id=uuid.uuid4())
    opened = SimpleNamespace(id=uuid.uuid4())
    with (
        patch.object(
            actions.conversation_repo,
            "get_conversation_by_id",
            AsyncMock(return_value=None if found is None else elsewhere),
        ),
        patch.object(
            actions.conversation_repo, "create_conversation", AsyncMock(return_value=opened)
        ),
    ):
        assert await actions._conversation(_db(), _ctx(), task) == opened.id


# A task's files become the person's attachments ---------------------------------------


def _input_row(
    field: str | None = "files", path: str | None = "app-tasks/t/a", size: int = 5
) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        field=field,
        storage_path=path,
        filename="ledger.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        byte_size=size,
    )


async def test_each_named_input_is_uploaded_as_the_agent_reads_attachments():
    task, row, agent_id = _task(), _input_row(), uuid.uuid4()
    storage = SimpleNamespace(load=AsyncMock(return_value=b"bytes"))
    chat_file = SimpleNamespace(id=uuid.uuid4())
    with (
        patch.object(actions.task_repo, "active_inputs", AsyncMock(return_value=[row])),
        patch.object(actions, "get_file_storage", return_value=storage),
        patch(
            "app.services.file_upload.FileUploadService.upload_for",
            AsyncMock(return_value=chat_file),
        ) as upload,
    ):
        attached = await actions._attachments(_db(), _ctx(), task, [str(row.id)], agent_id)
    assert attached == [(chat_file.id, "ledger.xlsx")]
    assert upload.await_args.kwargs == {
        "user_id": PERSON,
        "file_data": b"bytes",
        "filename": "ledger.xlsx",
        "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "agent_id": agent_id,
    }


@pytest.mark.parametrize(
    ("row", "named", "message"),
    [
        (None, "missing", "not one of the task's inputs"),
        ("other field", None, "not one of the task's inputs"),
        ("no copy", None, "no longer kept"),
        ("too large", None, "too large"),
    ],
)
async def test_a_file_that_is_not_a_kept_input_for_files_is_refused(
    row: str | None, named: str | None, message: str
):
    found = _input_row(
        field="contract" if row == "other field" else "files",
        path=None if row == "no copy" else "app-tasks/t/a",
        size=10**10 if row == "too large" else 5,
    )
    with (
        patch.object(actions.task_repo, "active_inputs", AsyncMock(return_value=[found])),
        pytest.raises(BadRequestError, match=message),
    ):
        await actions._attachments(_db(), _ctx(), _task(), [named or str(found.id)], uuid.uuid4())


async def test_no_file_is_copied_until_every_named_one_may_be_attached():
    """Codex on #3991: a refusal part-way left the earlier copies stored with no row."""
    kept, too_large = _input_row(), _input_row(size=10**10)
    with (
        patch.object(actions.task_repo, "active_inputs", AsyncMock(return_value=[kept, too_large])),
        patch("app.services.file_upload.FileUploadService.upload_for", AsyncMock()) as upload,
        pytest.raises(BadRequestError),
    ):
        await actions._attachments(
            _db(), _ctx(), _task(), [str(kept.id), str(too_large.id)], uuid.uuid4()
        )
    upload.assert_not_awaited()


async def test_the_copies_made_before_a_refused_one_are_removed():
    first, second = _input_row(), _input_row()
    copied = SimpleNamespace(id=uuid.uuid4(), storage_path="u/1/ledger.xlsx")
    storage = SimpleNamespace(load=AsyncMock(return_value=b"bytes"))
    with (
        patch.object(actions.task_repo, "active_inputs", AsyncMock(return_value=[first, second])),
        patch.object(actions, "get_file_storage", return_value=storage),
        patch(
            "app.services.file_upload.FileUploadService.upload_for",
            AsyncMock(side_effect=[copied, BadRequestError(message="Not a spreadsheet")]),
        ),
        patch.object(actions, "delete_files_best_effort", AsyncMock()) as removed,
        pytest.raises(BadRequestError, match="Not a spreadsheet"),
    ):
        await actions._attachments(
            _db(), _ctx(), _task(), [str(first.id), str(second.id)], uuid.uuid4()
        )
    removed.assert_awaited_once_with(["u/1/ledger.xlsx"])


# Starting one -------------------------------------------------------------------------


def _queued(conversation_id: uuid.UUID | None = None) -> RunRequestRead:
    return RunRequestRead(
        id=uuid.uuid4(),
        status="queued",
        conversation_id=conversation_id or uuid.uuid4(),
        created_at=datetime.now(UTC),
    )


async def test_an_undeclared_or_unrunnable_agent_is_not_found_alike():
    agent_id = uuid.uuid4()
    with patch.object(artifact_actions, "require_member", AsyncMock()):
        with pytest.raises(NotFoundError) as undeclared:
            await actions.start(
                _db(),
                _ctx(),
                _artifact(),
                _version(uuid.uuid4()),
                agent_id,
                {"prompt": "Go"},
                task=None,
                idempotency_key=None,
            )
        with (
            patch.object(actions, "runnable_agent", AsyncMock(return_value=None)),
            pytest.raises(NotFoundError) as unrunnable,
        ):
            await actions.start(
                _db(),
                _ctx(),
                _artifact(),
                _version(agent_id),
                agent_id,
                {"prompt": "Go"},
                task=None,
                idempotency_key=None,
            )
    assert undeclared.value.message == unrunnable.value.message == artifact_actions.NOT_FOUND


async def test_a_run_without_a_task_is_queued_to_park_its_questions_and_audited():
    agent, artifact = _agent(), _artifact()
    queued = _queued()
    with (
        patch.object(artifact_actions, "require_member", AsyncMock()),
        patch.object(artifact_actions, "admit", AsyncMock()) as admit,
        patch.object(actions, "runnable_agent", AsyncMock(return_value=agent)),
        patch("app.services.api_runs.ApiRunService.queue", AsyncMock(return_value=queued)) as queue,
        patch.object(actions, "record_audit", AsyncMock()) as audit,
    ):
        started = await actions.start(
            _db(),
            _ctx(),
            artifact,
            _version(agent.id),
            agent.id,
            {"prompt": "Check the totals"},
            task=None,
            idempotency_key=None,
        )
    assert (started.run_id, started.status) == (queued.id, "queued")
    admit.assert_awaited_once()
    _ctx_arg, agent_id, request = queue.await_args.args
    assert (agent_id, request.prompt, request.conversation_id, request.file_ids) == (
        agent.id,
        "Check the totals",
        None,
        [],
    )
    assert queue.await_args.kwargs["idempotency_key"] is None
    origin = queue.await_args.kwargs["app"]
    assert (origin.artifact_id, origin.task_id) == (artifact.id, None)
    details = audit.await_args.kwargs["details"]
    assert details["agent_id"] == str(agent.id)
    assert details["run_request_id"] == str(queued.id)
    assert "app_task_id" not in details and "prompt" not in details


async def test_a_task_s_run_carries_its_files_and_conversation_and_records_the_submission():
    agent, artifact, task = _agent(), _artifact(), _task()
    conversation_id, chat_file = uuid.uuid4(), uuid.uuid4()
    queued = _queued(conversation_id)
    with (
        patch.object(artifact_actions, "require_member", AsyncMock()),
        patch.object(artifact_actions, "admit", AsyncMock()),
        patch.object(actions, "runnable_agent", AsyncMock(return_value=agent)),
        patch.object(actions, "_conversation", AsyncMock(return_value=conversation_id)),
        patch.object(actions, "_attachments", AsyncMock(return_value=[(chat_file, "ledger.xlsx")])),
        patch("app.services.api_runs.ApiRunService.replayed", AsyncMock(return_value=None)),
        patch("app.services.api_runs.ApiRunService.queue", AsyncMock(return_value=queued)) as queue,
        patch.object(actions.task_repo, "add_event", AsyncMock()) as event,
        patch.object(actions.task_repo, "touch", AsyncMock()) as touch,
        patch.object(actions, "record_audit", AsyncMock()) as audit,
    ):
        await actions.start(
            _db(),
            _ctx(),
            artifact,
            _version(agent.id),
            agent.id,
            {"prompt": "Check", "files": ["one"]},
            task=task,
            idempotency_key="k1",
        )
    request = queue.await_args.args[2]
    assert (request.conversation_id, request.file_ids) == (conversation_id, [chat_file])
    assert queue.await_args.kwargs["idempotency_key"] == f"app:{artifact.id}:{task.id}:k1"
    assert queue.await_args.kwargs["app"].task_id == task.id
    recorded = event.await_args.kwargs
    assert (recorded["kind"], recorded["workflow_run_id"], recorded["idempotency_key"]) == (
        "submitted",
        None,
        "k1",
    )
    submission = queue.await_args.kwargs["app"].submission_id
    assert recorded["details"] == {
        "agent_id": str(agent.id),
        "run_request_id": str(queued.id),
        "submission_id": str(submission),
        "files": ["ledger.xlsx"],
    }
    assert touch.await_args.kwargs["status"] == "queued"
    assert audit.await_args.kwargs["details"]["app_task_id"] == str(task.id)
    assert queue.await_args.kwargs["fingerprint"] == actions._fingerprint(
        agent.id, "Check", ["one"]
    )


async def test_a_retried_task_action_is_answered_before_its_files_are_copied_again():
    """Each attempt copies the task's files afresh, so a retry is recognised by the
    files the person named rather than by the copies (Codex on #3991)."""
    agent, artifact, task = _agent(), _artifact(), _task()
    earlier = _queued()
    replayed = AsyncMock(return_value=earlier)
    with (
        patch.object(artifact_actions, "require_member", AsyncMock()),
        patch.object(artifact_actions, "admit", AsyncMock()) as admit,
        patch.object(actions, "runnable_agent", AsyncMock(return_value=agent)),
        patch.object(actions, "_attachments", AsyncMock()) as attachments,
        patch("app.services.api_runs.ApiRunService.replayed", replayed),
        patch("app.services.api_runs.ApiRunService.queue", AsyncMock()) as queue,
        patch.object(actions.task_repo, "add_event", AsyncMock()) as event,
    ):
        started = await actions.start(
            _db(),
            _ctx(),
            artifact,
            _version(agent.id),
            agent.id,
            {"prompt": "Check", "files": ["one"]},
            task=task,
            idempotency_key="k1",
        )

    assert (started.run_id, started.status) == (earlier.id, "queued")
    assert replayed.await_args.args[1:] == (
        f"app:{artifact.id}:{task.id}:k1",
        actions._fingerprint(agent.id, "Check", ["one"]),
    )
    admit.assert_not_awaited()
    attachments.assert_not_awaited()
    queue.assert_not_awaited()
    event.assert_not_awaited()


def test_an_action_s_fingerprint_is_its_agent_prompt_and_named_files():
    agent_id = uuid.uuid4()
    same = actions._fingerprint(agent_id, "Check", ["one"])
    assert same == actions._fingerprint(agent_id, "Check", ["one"])
    assert same != actions._fingerprint(agent_id, "Check", ["two"])
    assert same != actions._fingerprint(agent_id, "Check again", ["one"])


# How it stands ------------------------------------------------------------------------


def _job(
    artifact: Artifact,
    *,
    status: str = "queued",
    result: dict[str, Any] | None = None,
    **changes: Any,
) -> BackgroundJob:
    payload = RunAgent(
        agent_id=uuid.uuid4(),
        organization_id=ORG,
        user_id=PERSON,
        api_key_id=None,
        prompt="Check",
        conversation_id=uuid.uuid4(),
        environment_id=None,
        file_ids=[],
        digest="d",
        artifact_id=artifact.id,
        app_task_id=uuid.uuid4(),
        app_submission_id=uuid.uuid4(),
        parks_questions=True,
    ).model_copy(update=changes)
    return BackgroundJob(
        id=uuid.uuid4(),
        kind=RUN_AGENT.kind,
        organization_id=ORG,
        payload=payload.model_dump(mode="json"),
        status=status,
        result=result,
        last_error="Provider refused\nTraceback ..." if status == "dead" else None,
        created_at=datetime.now(UTC),
    )


def _result(run_id: uuid.UUID) -> dict[str, Any]:
    return AgentRunResult(
        run_id=run_id,
        conversation_id=uuid.uuid4(),
        output="old",
        status="completed",
        input_tokens=1,
        output_tokens=1,
    ).model_dump(mode="json")


async def test_a_run_request_of_another_page_person_kind_or_organization_is_not_found():
    artifact = _artifact()
    cases = [
        None,
        BackgroundJob(
            id=uuid.uuid4(), kind="collect_app_task_run", organization_id=ORG, payload={}
        ),
        _job(artifact, artifact_id=uuid.uuid4()),
        _job(artifact, user_id=uuid.uuid4()),
    ]
    foreign = _job(artifact)
    foreign.organization_id = uuid.uuid4()
    cases.append(foreign)
    for job in cases:
        with (
            patch.object(actions.background_job_repo, "get", AsyncMock(return_value=job)),
            pytest.raises(NotFoundError, match="Run not found"),
        ):
            await actions.state(_db(), _ctx(), artifact, uuid.uuid4())


@pytest.mark.parametrize(
    ("job_status", "status", "finished", "error"),
    [
        ("queued", "queued", False, None),
        ("running", "running", False, None),
        ("dead", "failed", True, "Provider refused"),
        ("cancelled", "cancelled", True, None),
    ],
)
async def test_a_run_not_yet_started_reads_as_its_request(
    job_status: str, status: str, finished: bool, error: str | None
):
    artifact = _artifact()
    job = _job(artifact, status=job_status)
    with (
        patch.object(actions.background_job_repo, "get", AsyncMock(return_value=job)),
        patch.object(actions, "settle_task", AsyncMock()) as settle,
    ):
        read = await actions.state(_db(), _ctx(), artifact, job.id)
    assert (read.status, read.finished, read.paused, read.error_message) == (
        status,
        finished,
        False,
        error,
    )
    payload = RUN_AGENT.load(job.payload)
    assert (read.task_id, read.conversation_id) == (payload.app_task_id, payload.conversation_id)
    assert settle.await_args.args[2:] == (payload.app_task_id, status, payload.app_submission_id)


async def test_a_finished_request_whose_run_is_gone_reads_as_failed():
    artifact = _artifact()
    job = _job(artifact, status="succeeded", result=_result(uuid.uuid4()))
    with (
        patch.object(actions.background_job_repo, "get", AsyncMock(return_value=job)),
        patch.object(actions.agent_run_repo, "get_run", AsyncMock(return_value=None)),
        patch.object(actions, "settle_task", AsyncMock()),
    ):
        read = await actions.state(_db(), _ctx(), artifact, job.id)
    assert (read.status, read.finished) == ("failed", True)


def _run(status: str, error: str | None = None) -> AgentRun:
    return AgentRun(id=uuid.uuid4(), organization_id=ORG, status=status, error=error)


async def _read_run(run: AgentRun, questions: list[ParkedQuestion]) -> Any:
    artifact = _artifact()
    job = _job(artifact, status="succeeded", result=_result(run.id))
    files = [
        PresentedFile(
            origin=PresentedFileOrigin(kind="project", project_id=uuid.uuid4()),
            path="results/summary.pdf",
            name="summary.pdf",
        )
    ]
    with (
        patch.object(actions.background_job_repo, "get", AsyncMock(return_value=job)),
        patch.object(actions.agent_run_repo, "get_run", AsyncMock(return_value=run)),
        patch.object(actions, "_questions", AsyncMock(return_value=questions)),
        patch.object(actions, "presented", AsyncMock(return_value=files)),
        patch.object(actions.task_repo, "last_answer_of_run", AsyncMock(return_value="Done")),
        patch.object(actions, "settle_task", AsyncMock()) as settle,
    ):
        read = await actions.state(_db(), _ctx(), artifact, job.id)
    assert settle.await_args.args[3:] == (run.status, RUN_AGENT.load(job.payload).app_submission_id)
    assert read.results == files and read.agent_run_id == run.id
    return read


async def test_a_run_waiting_on_its_person_is_paused_with_its_questions():
    question = ParkedQuestion.model_validate(
        {"tool_call_id": "c1", "questions": [{"question": "Which quarter?"}]}
    )
    read = await _read_run(_run("awaiting_answer"), [question])
    assert (read.status, read.finished, read.paused, read.questions) == (
        "awaiting_answer",
        False,
        True,
        [question],
    )
    assert read.error_message is None
    assert read.run_path == f"/chat?id={read.conversation_id}"


async def test_an_ended_run_reads_its_answer_and_a_failed_one_its_first_error_line():
    done = await _read_run(_run("completed"), [])
    assert (done.finished, done.paused, done.output_text, done.error_message) == (
        True,
        False,
        "Done",
        None,
    )
    failed = await _read_run(_run("failed", "Budget gone\nTraceback"), [])
    assert done.run_path is None
    assert (failed.finished, failed.error_message) == (True, "Budget gone")


async def test_questions_are_the_runner_s_parked_questions():
    run, ctx = _run("awaiting_answer"), _ctx()
    with patch(
        "app.services.agent_runner.AgentRunnerService.parked_questions",
        AsyncMock(return_value=[]),
    ) as parked:
        assert await actions._questions(_db(), ctx, run) == []
    assert parked.await_args.args == (ctx, run)


async def test_presented_files_are_read_once_each_and_refusals_skipped():
    file = PresentedFile(
        origin=PresentedFileOrigin(kind="agent", workspace_id=uuid.uuid4()),
        path="out/report.xlsx",
        name="report.xlsx",
        size=10,
    )
    answer = PresentedFileResult(presented_file=file, note="Shown").model_dump_json()
    with patch.object(
        actions.task_repo,
        "presented_by_run",
        AsyncMock(return_value=[answer, "That path is a folder.", json.dumps({}), answer]),
    ):
        assert await actions.presented(_db(), uuid.uuid4()) == [file]


async def test_a_task_s_status_is_settled_only_when_it_changes():
    db = _db()
    submission = uuid.uuid4()
    await actions.settle_task(db, ORG, None, "completed", submission)
    await actions.settle_task(db, ORG, uuid.uuid4(), "completed", None)
    with patch.object(actions.task_repo, "get", AsyncMock(return_value=None)):
        await actions.settle_task(db, ORG, uuid.uuid4(), "completed", submission)
    task = _task()
    with (
        patch.object(actions.task_repo, "get", AsyncMock(return_value=task)),
        patch.object(
            actions.task_repo, "latest_submission_id", AsyncMock(return_value=str(submission))
        ),
    ):
        await actions.settle_task(db, ORG, task.id, "queued", submission)
        assert task.status == "queued"
        await actions.settle_task(db, ORG, task.id, "queued", submission)
        await actions.settle_task(db, ORG, task.id, "awaiting_answer", submission)
    assert task.status == "waiting_for_answers"
    assert db.flush.await_count == 2


async def test_an_older_run_of_the_task_does_not_set_its_status():
    """A page still polling an earlier run, or the worker ending one, must not undo
    the status the task's newer submission gave it (Codex on #3991)."""
    db = _db()
    task = _task()
    task.status = "queued"
    with (
        patch.object(actions.task_repo, "get", AsyncMock(return_value=task)),
        patch.object(
            actions.task_repo, "latest_submission_id", AsyncMock(return_value=str(uuid.uuid4()))
        ),
    ):
        await actions.settle_task(db, ORG, task.id, "awaiting_answer", uuid.uuid4())
    assert task.status == "queued"
    db.flush.assert_not_awaited()
