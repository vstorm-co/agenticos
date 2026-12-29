"""The idempotency race in `ApiRunService.queue`, with the queue mocked (#2219).

`tests/integration/test_api_run_requests.py` loses the race for real against the
unique index; the lines after the lost insert are pinned here as well, because
the coverage tracer does not always record lines after an `await` in an
`except` reached through a real database error.
"""

import uuid
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.messages import ModelRequest, UserPromptPart
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.test import TestModel
from sqlalchemy.exc import IntegrityError

from app.agents.capabilities.guardrails import GuardrailBlocked, GuardrailsConfig, input_screen
from app.agents.deps import AgentDeps
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.agents.steering import Steering, SteeringInbox
from app.core.exceptions import AuthenticationError, NotFoundError
from app.schemas.agent import AgentRunRequest
from app.services import api_runs
from app.services.api_runs import ApiRunService, digest
from app.services.authz.types import Credential, Execution, Principal
from app.worker.jobs import RUN_AGENT, CommentReply, RunAgent

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "case",
    [
        "lease_lost",
        "no_correction",
        "revoked_key",
        "changed_role",
        "version_changed",
        "run_gone",
        "lost_access",
        "blocked",
        "redacted",
    ],
)
async def test_only_a_screened_and_authorized_correction_is_consumed(
    monkeypatch, case: str
) -> None:
    db = MagicMock()
    started = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="admin",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    parent = RunAgent(
        agent_id=uuid.uuid4(),
        organization_id=started.organization_id,
        user_id=started.subject_id,
        api_key_id=None,
        conversation_id=uuid.uuid4(),
        environment_id=None,
        prompt="go",
        file_ids=[],
        digest="original",
        execution_token=uuid.uuid4(),
    )
    text = "salary" if case == "blocked" else "use key sk-ant-api03-" + "x" * 90
    correction = parent.model_copy(update={"prompt": text, "steer_target": parent.execution_token})
    row = SimpleNamespace(id=uuid.uuid4(), payload=RUN_AGENT.dump(correction))

    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(api_runs, "get_db_context", session)
    monkeypatch.setattr(
        api_runs.background_job_repo,
        "lock_api_steering_target",
        AsyncMock(return_value=case != "lease_lost"),
    )
    pending = AsyncMock(return_value=[] if case == "no_correction" else [row])
    monkeypatch.setattr(api_runs.background_job_repo, "queued_api_steers", pending)
    finish = AsyncMock()
    monkeypatch.setattr(api_runs.background_job_repo, "finish_run_addition", finish)
    context = AsyncMock(
        side_effect=AuthenticationError(message="revoked") if case == "revoked_key" else None,
        return_value=replace(started, active_member_role="viewer")
        if case == "changed_role"
        else started,
    )
    monkeypatch.setattr(ApiRunService, "_context", context)
    version_id = uuid.uuid4()
    monkeypatch.setattr(
        api_runs.AgentRegistryService,
        "get_runnable_spec",
        AsyncMock(return_value=(None, None, version_id)),
    )
    run = SimpleNamespace(
        agent_version_id=uuid.uuid4() if case == "version_changed" else version_id
    )
    monkeypatch.setattr(
        api_runs.agent_run_repo,
        "get_run",
        AsyncMock(return_value=None if case == "run_gone" else run),
    )
    monkeypatch.setattr(
        api_runs.ConversationService,
        "check_api_conversation",
        AsyncMock(
            side_effect=NotFoundError(message="no access") if case == "lost_access" else None
        ),
    )
    inbox = SteeringInbox(
        poll=partial(ApiRunService._steering, parent, started),
        transcript={},
        screen=input_screen(GuardrailsConfig(blocked_keywords_in="salary", redact_secrets_in=True)),
    )
    deps = AgentDeps(run_id=uuid.uuid4(), steering=inbox)
    messages = [ModelRequest(parts=[UserPromptPart(content="go")])]
    ctx = MagicMock(deps=deps, messages=messages.copy())
    request = ModelRequestContext(
        model=TestModel(),
        messages=messages,
        model_settings=None,
        model_request_parameters=ModelRequestParameters(),
    )
    if case == "blocked":
        with pytest.raises(GuardrailBlocked):
            await Steering().before_model_request(ctx, request)
        finish.assert_not_awaited()
        ctx.enqueue.assert_not_called()
        assert inbox.transcript == {}
    elif case == "redacted":
        assert await Steering().before_model_request(ctx, request) is request
        (enqueued,), _ = ctx.enqueue.call_args
        assert "Added by the person" in enqueued
        assert text not in enqueued and ctx.messages == messages
        assert inbox.transcript and text not in str(inbox.transcript)
        finish.assert_awaited_once_with(db, job_id=row.id, run_id=deps.run_id)
    else:
        assert await Steering().before_model_request(ctx, request) is request
        finish.assert_not_awaited()
    if case in {"lease_lost", "no_correction"}:
        context.assert_not_awaited()


async def test_an_insert_that_lost_the_race_answers_the_winners_request() -> None:
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    agent_id = uuid.uuid4()
    request = AgentRunRequest(prompt="summarise the week")
    conversation_id = uuid.uuid4()
    winner = MagicMock(
        id=uuid.uuid4(),
        kind=RUN_AGENT.kind,
        status="queued",
        created_at=datetime.now(UTC),
        finished_at=None,
        result=None,
        last_error=None,
        payload=RUN_AGENT.dump(
            RunAgent(
                agent_id=agent_id,
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                api_key_id=None,
                prompt=request.prompt,
                conversation_id=conversation_id,
                environment_id=None,
                file_ids=[],
                digest=digest(agent_id, request),
            )
        ),
    )

    @asynccontextmanager
    async def savepoint():
        yield

    db = MagicMock(begin_nested=savepoint)
    with (
        patch(
            "app.services.api_runs.ConversationService.for_api_run",
            new=AsyncMock(return_value=(conversation_id, None)),
        ),
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch(
            "app.services.api_runs.AgentRegistryService.get_runnable_spec",
            new=AsyncMock(return_value=(None, AgentSpec(name="Ops"), None)),
        ),
        patch(
            "app.services.api_runs.enqueue",
            new=AsyncMock(side_effect=IntegrityError("INSERT", {}, Exception("duplicate key"))),
        ),
        patch(
            "app.services.api_runs.background_job_repo.get_by_idempotency_key",
            new=AsyncMock(side_effect=[None, winner]),
        ),
    ):
        answer = await ApiRunService(db).queue(ctx, agent_id, request, idempotency_key="order-7")
    assert (answer.id, answer.status, answer.conversation_id) == (
        winner.id,
        "queued",
        conversation_id,
    )


@pytest.mark.security
@pytest.mark.parametrize(("redacts", "cleared"), [(True, True), (False, False)])
async def test_the_queued_prompt_and_its_conversation_are_kept_as_the_guardrail_says(
    redacts: bool, cleared: bool
) -> None:
    key = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    spec = AgentSpec(
        name="Ops",
        capabilities=[
            CapabilityBindingSpec(id="guardrails", config={"redact_secrets_in": redacts})
        ],
    )

    @asynccontextmanager
    async def savepoint():
        yield

    db = MagicMock(begin_nested=savepoint, refresh=AsyncMock())
    with (
        patch(
            "app.services.api_runs.ConversationService.for_api_run",
            new=AsyncMock(return_value=(uuid.uuid4(), None)),
        ) as opened,
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch(
            "app.services.api_runs.AgentRegistryService.get_runnable_spec",
            new=AsyncMock(return_value=(None, spec, None)),
        ),
        patch("app.services.api_runs.enqueue", new=AsyncMock(return_value=uuid.uuid4())) as queued,
        patch("app.services.api_runs.background_job_repo.get", new=AsyncMock()),
        patch.object(ApiRunService, "read_request"),
    ):
        await ApiRunService(db).queue(
            ctx, uuid.uuid4(), AgentRunRequest(prompt=f"deploy with {key}"), idempotency_key=None
        )
    kept = (queued.await_args.args[2].prompt, opened.await_args.kwargs["prompt"])
    assert all((key not in prompt) is cleared for prompt in kept)


def test_ordinary_requests_keep_the_pre_steering_fingerprint() -> None:
    agent_id = uuid.UUID(int=1)
    request = AgentRunRequest(prompt="summarise the week")
    assert (
        digest(agent_id, request)
        == "a955d9dd2225745844a1103825300592fc123ddb9bfe235540943fdac4ab77d2"
    )


def test_explicit_executor_participates_in_idempotency_identity() -> None:
    agent_id = uuid.uuid4()
    ordinary = AgentRunRequest(prompt="make a report")
    own = ordinary.model_copy(update={"project_execution_target": "agent"})
    project = ordinary.model_copy(update={"project_execution_target": "project"})
    assert len({digest(agent_id, request) for request in (ordinary, own, project)}) == 3
    assert "project_execution_target" not in ordinary.model_dump(mode="json")


@pytest.mark.security
@pytest.mark.parametrize(
    ("asked_in_a_thread", "drafting", "quoted"),
    [(True, False, True), (False, True, True), (False, False, False)],
)
async def test_a_run_asked_in_a_record_thread_quotes_others(
    asked_in_a_thread: bool, drafting: bool, quoted: bool
) -> None:
    """The prompt of an agent asked from a record comment quotes the thread (#3959),
    which members with less access may have written, as one drafting into a record
    quotes its document: the run holds its writes."""
    run = MagicMock(cost_usd=None, input_tokens=0, output_tokens=0)
    service = ApiRunService(MagicMock())
    job = MagicMock(
        conversation_id=None,
        file_ids=[],
        execution_token=None,
        parks_questions=False,
        quotes_others=drafting,
        app_task_id=None,
        reply=CommentReply(table_id=uuid.uuid4(), record_id=uuid.uuid4(), thread_id=uuid.uuid4())
        if asked_in_a_thread
        else None,
    )
    runner = MagicMock(
        execute=AsyncMock(return_value=("Answer", run)),
        parked_calls=AsyncMock(return_value=[]),
    )
    with (
        patch.object(service, "_context", new=AsyncMock(return_value=MagicMock())),
        patch("app.services.api_runs.ConversationService") as conversations,
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch("app.services.api_runs.AgentRunnerService", return_value=runner),
        patch("app.services.api_runs.AgentRunResult"),
    ):
        conversations.return_value.for_api_run = AsyncMock(return_value=(None, []))
        await service.run(job)

    assert runner.execute.await_args.kwargs["quotes_others"] is quoted


async def test_an_app_s_run_is_queued_as_the_app_s_and_parks_its_questions() -> None:
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    artifact_id, task_id, submission_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    @asynccontextmanager
    async def savepoint():
        yield

    db = MagicMock(begin_nested=savepoint, refresh=AsyncMock())
    with (
        patch(
            "app.services.api_runs.ConversationService.for_api_run",
            new=AsyncMock(return_value=(uuid.uuid4(), None)),
        ),
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch(
            "app.services.api_runs.AgentRegistryService.get_runnable_spec",
            new=AsyncMock(return_value=(None, AgentSpec(name="Ops"), None)),
        ),
        patch("app.services.api_runs.enqueue", new=AsyncMock(return_value=uuid.uuid4())) as queued,
        patch("app.services.api_runs.background_job_repo.get", new=AsyncMock()),
        patch.object(ApiRunService, "read_request"),
    ):
        await ApiRunService(db).queue(
            ctx,
            uuid.uuid4(),
            AgentRunRequest(prompt="Check"),
            idempotency_key=None,
            app=api_runs.AppRunOrigin(
                artifact_id=artifact_id, task_id=task_id, submission_id=submission_id
            ),
        )
    payload = queued.await_args.args[2]
    assert (
        payload.artifact_id,
        payload.app_task_id,
        payload.app_submission_id,
        payload.parks_questions,
    ) == (artifact_id, task_id, submission_id, True)
    # An ordinary API run's stored job keeps its earlier shape.
    plain = payload.model_copy(
        update={
            "artifact_id": None,
            "app_task_id": None,
            "app_submission_id": None,
            "parks_questions": False,
        }
    )
    assert {
        "artifact_id",
        "app_task_id",
        "app_submission_id",
        "parks_questions",
        "quotes_others",
    }.isdisjoint(plain.model_dump())
    assert payload.model_copy(update={"quotes_others": True}).model_dump()["quotes_others"] is True


@pytest.mark.parametrize("task", [True, False])
async def test_the_worker_parks_an_app_run_s_questions_and_settles_its_task(task: bool) -> None:
    organization_id, task_id, submission_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    job = RunAgent(
        agent_id=uuid.uuid4(),
        organization_id=organization_id,
        user_id=uuid.uuid4(),
        api_key_id=None,
        prompt="Check",
        conversation_id=uuid.uuid4(),
        environment_id=None,
        file_ids=[],
        digest="d",
        artifact_id=uuid.uuid4(),
        app_task_id=task_id if task else None,
        app_submission_id=submission_id if task else None,
        parks_questions=True,
    )
    ctx = Principal(
        user_id=job.user_id,
        organization_id=organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    run = SimpleNamespace(
        id=uuid.uuid4(),
        status="awaiting_answer",
        cost_usd=0,
        cost_is_partial=False,
        partial_reason=None,
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )
    with (
        patch.object(ApiRunService, "_context", new=AsyncMock(return_value=ctx)),
        patch(
            "app.services.api_runs.ConversationService.for_api_run",
            new=AsyncMock(return_value=(job.conversation_id, None)),
        ),
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch(
            "app.services.api_runs.AgentRunnerService.execute",
            new=AsyncMock(return_value=("", run)),
        ) as execute,
        patch(
            "app.services.api_runs.AgentRunnerService.parked_calls", new=AsyncMock(return_value=[])
        ),
        patch(
            "app.services.api_runs.AgentRunnerService.parked_questions",
            new=AsyncMock(return_value=[]),
        ) as parked,
        patch("app.services.app_agent_actions.settle_task", new=AsyncMock()) as settle,
    ):
        result = await ApiRunService(MagicMock()).run(job)
    assert execute.await_args.kwargs["parks_questions"] is True
    parked.assert_awaited_once()
    assert result.status == "awaiting_answer"
    if task:
        assert settle.await_args.args[1:] == (
            organization_id,
            task_id,
            "awaiting_answer",
            submission_id,
        )
    else:
        settle.assert_not_awaited()


@pytest.mark.parametrize("answer", [{"answer": "Two days", "sources": ["F1"]}, None])
async def test_the_worker_returns_the_structured_answer_as_the_synchronous_call_does(
    answer: dict | None,
) -> None:
    """An agent with an `output_schema` answers an asynchronous request with an object too."""
    job = RunAgent(
        agent_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        api_key_id=uuid.uuid4(),
        prompt="How long does it take?",
        conversation_id=uuid.uuid4(),
        environment_id=None,
        file_ids=[],
        digest="d",
    )
    ctx = Principal(
        user_id=job.user_id,
        organization_id=job.organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    run = SimpleNamespace(
        id=uuid.uuid4(),
        status="completed",
        cost_usd=0,
        cost_is_partial=False,
        partial_reason=None,
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )

    async def execute(*_args, structured=None, **_kwargs):
        if answer is not None:
            structured.append(answer)
        return ("```json\n{}\n```", run)

    with (
        patch.object(ApiRunService, "_context", new=AsyncMock(return_value=ctx)),
        patch(
            "app.services.api_runs.ConversationService.for_api_run",
            new=AsyncMock(return_value=(job.conversation_id, None)),
        ),
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch(
            "app.services.api_runs.AgentRunnerService.execute", new=AsyncMock(side_effect=execute)
        ),
        patch(
            "app.services.api_runs.AgentRunnerService.parked_calls", new=AsyncMock(return_value=[])
        ),
    ):
        result = await ApiRunService(MagicMock()).run(job)
    assert result.structured == answer
    assert result.status == "completed"


@pytest.mark.parametrize("task", [True, False])
async def test_an_app_run_the_queue_gave_up_on_fails_its_task(task: bool) -> None:
    """Refused before its run existed - its agent archived since - the task said
    `queued` with nobody polling it (Codex on #3991)."""
    from app.worker.handlers import settle_ended
    from app.worker.tasks import run_tasks

    task_id, submission_id = uuid.uuid4(), uuid.uuid4()
    job = RunAgent(
        agent_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        api_key_id=None,
        prompt="Check",
        conversation_id=uuid.uuid4(),
        environment_id=None,
        file_ids=[],
        digest="d",
        app_task_id=task_id if task else None,
        app_submission_id=submission_id if task else None,
    )
    db = MagicMock()

    @asynccontextmanager
    async def worker_db():
        yield db

    with (
        patch.object(run_tasks, "get_worker_db_context", worker_db),
        patch.object(run_tasks, "settle_task", new=AsyncMock()) as settle,
    ):
        await settle_ended(RUN_AGENT.kind, RUN_AGENT.dump(job), "NotFoundError: Agent not found")

    if task:
        settle.assert_awaited_once_with(db, job.organization_id, task_id, "failed", submission_id)
    else:
        settle.assert_not_awaited()


async def test_a_queued_run_keeps_the_impersonation_it_was_asked_under(monkeypatch) -> None:
    """The worker runs outside the request, so a run an administrator queued while
    impersonating the member is stored and run as impersonated, as the synchronous
    call is: it sends no member assertion (#4267)."""
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    @asynccontextmanager
    async def savepoint():
        yield

    db = MagicMock(begin_nested=savepoint, refresh=AsyncMock())
    monkeypatch.setattr(api_runs, "current_impersonator", lambda: uuid.uuid4())
    with (
        patch(
            "app.services.api_runs.ConversationService.for_api_run",
            new=AsyncMock(return_value=(uuid.uuid4(), None)),
        ),
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch(
            "app.services.api_runs.AgentRegistryService.get_runnable_spec",
            new=AsyncMock(return_value=(None, AgentSpec(name="Ops"), None)),
        ),
        patch("app.services.api_runs.enqueue", new=AsyncMock(return_value=uuid.uuid4())) as queued,
        patch("app.services.api_runs.background_job_repo.get", new=AsyncMock()),
        patch.object(ApiRunService, "read_request"),
    ):
        await ApiRunService(db).queue(
            ctx, uuid.uuid4(), AgentRunRequest(prompt="Check"), idempotency_key=None
        )
    payload = queued.await_args.args[2]
    assert payload.impersonated is True
    assert RUN_AGENT.load(RUN_AGENT.dump(payload)).impersonated is True

    run = MagicMock(cost_usd=None, input_tokens=0, output_tokens=0)
    runner = MagicMock(
        execute=AsyncMock(return_value=("Answer", run)), parked_calls=AsyncMock(return_value=[])
    )
    job = MagicMock(
        conversation_id=None,
        file_ids=[],
        execution_token=None,
        parks_questions=False,
        quotes_others=False,
        impersonated=True,
        app_task_id=None,
        reply=None,
    )
    with (
        patch.object(ApiRunService, "_context", new=AsyncMock(return_value=MagicMock())),
        patch("app.services.api_runs.ConversationService") as conversations,
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch("app.services.api_runs.AgentRunnerService", return_value=runner),
        patch("app.services.api_runs.AgentRunResult"),
    ):
        conversations.return_value.for_api_run = AsyncMock(return_value=(None, []))
        await ApiRunService(MagicMock()).run(job)
    assert runner.execute.await_args.kwargs["impersonated"] is True
