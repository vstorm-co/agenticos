"""Running an agent over the API without holding the connection open (#2219).

`POST /agents/{id}/run` answers when the run does, which a run of minutes - a
browse, a long tool chain - turns into a proxy timeout. Sent with
`Prefer: respond-async`, it answers `202` with a request to poll instead, and a
worker runs the agent through the same runner, the same budget and the same
books as the synchronous call.

What is checked when, deliberately: the conversation and the attachments are
checked in the request, so an unknown conversation is a `404` the caller sees at
once rather than a failure it polls for. The caller's authority is checked
again when the run starts - by the worker, from the key's current state - so a
key revoked while its run waited does not run it.

An `Idempotency-Key` makes a retry safe: the same key and the same request answer
the same run request, in any state; the same key with a different request is a
`409`, never a second run. A key is the asker's own: two people in one
organization sending the same key are two requests, so a colleague who guesses
a key can neither read the run it names nor reserve it.
"""

import hashlib
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.deps import AgentDeps
from app.agents.factory import redacts_question_secrets
from app.agents.steering import SteeringInbox
from app.core.audit import current_impersonator
from app.core.exceptions import (
    AlreadyExistsError,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import AuthContext
from app.core.redaction import scrubbed
from app.db.models.agent_run import RunSurface
from app.db.models.background_job import BackgroundJob, JobStatus
from app.db.session import get_db_context
from app.repositories import agent_run_repo
from app.repositories import background_job as background_job_repo
from app.repositories import user as user_repo
from app.schemas.agent import AgentRunRequest, AgentRunResult, RunRequestRead, RunRequestStatus
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import AgentRunnerService
from app.services.api_key import ApiKeyService
from app.services.attachments import load_attached_files
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.conversation import ConversationService
from app.worker.jobs import RUN_AGENT, CommentReply, RunAgent

_STATUS: dict[JobStatus, RunRequestStatus] = {
    "queued": "queued",
    "running": "running",
    "succeeded": "completed",
    "dead": "failed",
    "cancelled": "cancelled",
}


def digest(agent_id: UUID, request: AgentRunRequest) -> str:
    """A request's fingerprint, the same for the same agent and body however it is sent."""
    # Keep idempotent retries of ordinary requests queued before steering was added.
    fields = request.model_dump(mode="json", exclude={"steer"} if not request.steer else set())
    body = {"agent_id": str(agent_id), **fields}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def scoped_key(ctx: AuthContext, idempotency_key: str) -> str:
    """The stored form of a caller's key: theirs alone, and the length of a digest.

    The unique index is per organization, so the asker goes into the stored key
    rather than beside it - a lookup keyed on the organization alone replayed one
    member's finished run, output included, to another who sent the same key.
    Hashed so that a 255-character header plus the asker still fits the column.
    """
    return hashlib.sha256(f"{ctx.subject_id}:{idempotency_key}".encode()).hexdigest()


@dataclass(frozen=True)
class AppRunOrigin:
    """The App and the task an agent action is queued for (#3898)."""

    artifact_id: UUID
    task_id: UUID | None
    submission_id: UUID | None = None
    """The task submission the run is, recorded with it: only the latest sets the
    task's status."""


class ApiRunService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def queue(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        request: AgentRunRequest,
        *,
        idempotency_key: str | None,
        reply: CommentReply | None = None,
        app: AppRunOrigin | None = None,
        fingerprint: str | None = None,
        quotes_others: bool = False,
    ) -> RunRequestRead:
        """Check what can be checked now, queue the run, and answer the request to poll.

        With `reply` the run was asked from that record comment thread, where its
        asker may post its answer. `app` is set by an App's agent action (#3898):
        the run parks on its questions rather than asking nobody, and is recorded
        as the App's and its task's. `fingerprint` replaces the request's own, for
        a caller whose request carries per-attempt copies (`replayed`).
        `quotes_others` says the prompt quotes what other people wrote, as a record
        drafted into does; a comment `reply` always does.

        Raises:
            AlreadyExistsError: `idempotency_key` was used for a different request.
            NotFoundError: The agent or the conversation is unknown or not the
                caller's to run.
            AuthorizationError: The caller may read the agent but not run it.
            BadRequestError: The agent is archived or unpublished, or the
                conversation was not opened over the API.
        """
        fingerprint = fingerprint or digest(agent_id, request)
        stored_key = None if idempotency_key is None else scoped_key(ctx, idempotency_key)
        if idempotency_key is not None:
            replayed = await self.replayed(ctx, idempotency_key, fingerprint)
            if replayed is not None:
                return replayed
        # The agent before anything is queued: a run of an agent the caller may
        # not run, or that is archived or unpublished, is a refusal now rather than
        # a job that sits in the queue until a worker refuses it.
        _, spec, _ = await AgentRegistryService(self.db).get_runnable_spec(
            ctx, agent_id, environment_id=request.environment_id
        )
        # The prompt is kept in the job and names the conversation: cleared first
        # when the agent's guardrail asks, as the run clears it before recording it.
        prompt = scrubbed(request.prompt) if redacts_question_secrets(spec) else request.prompt
        try:
            # The conversation in the same savepoint as the job: a request that
            # loses the race for its key below rolls back the conversation it
            # opened too, rather than leaving an empty chat in the caller's
            # sidebar (Codex, #2248).
            async with self.db.begin_nested():
                conversation_id, _history = await ConversationService(self.db).for_api_run(
                    ctx, request.conversation_id, prompt=prompt
                )
                attached = await load_attached_files(
                    self.db,
                    [str(file_id) for file_id in request.file_ids],
                    user_id=ctx.subject_id,
                )
                payload = RunAgent(
                    agent_id=agent_id,
                    organization_id=ctx.organization_id,
                    user_id=ctx.subject_id,
                    api_key_id=ctx.api_key_id,
                    prompt=prompt,
                    conversation_id=conversation_id,
                    environment_id=request.environment_id,
                    project_execution_target=request.project_execution_target,
                    file_ids=[file.id for file in attached],
                    digest=fingerprint,
                    reply=reply,
                    artifact_id=None if app is None else app.artifact_id,
                    app_task_id=None if app is None else app.task_id,
                    app_submission_id=None if app is None else app.submission_id,
                    parks_questions=app is not None,
                    quotes_others=quotes_others,
                    # The worker runs later, outside this request: keep whether an
                    # administrator asked while impersonating the member (#4267).
                    impersonated=current_impersonator() is not None,
                )
                if request.steer:
                    target = await background_job_repo.api_steering_target(self.db, job=payload)
                    payload = payload.model_copy(update={"steer_target": target})
                # One run of a conversation at a time: a follow-up sent before the
                # previous answer was written would read the history without it,
                # and both would write into the same thread and workspace at once.
                job_id = await enqueue(
                    self.db,
                    RUN_AGENT,
                    payload,
                    organization_id=ctx.organization_id,
                    idempotency_key=stored_key,
                    concurrency_key=f"conversation:{conversation_id}",
                )
        except IntegrityError:
            # Another request with the same key won the race between the lookup
            # above and this insert; answer as its replay.
            assert stored_key is not None
            winner = await background_job_repo.get_by_idempotency_key(
                self.db, organization_id=ctx.organization_id, idempotency_key=stored_key
            )
            assert winner is not None
            return self._replay(winner, fingerprint)
        assert job_id is not None, "a run request carries no dedupe key that could drop it"
        job = await background_job_repo.get(self.db, job_id)
        assert job is not None
        await self.db.refresh(job)
        return self.read_request(job)

    async def get(self, ctx: AuthContext, request_id: UUID) -> RunRequestRead:
        """The caller's own run request, wherever it has got to.

        Somebody else's - another organization's, or another person's in this
        one - answers as missing, so a request id cannot be probed.
        """
        job = await background_job_repo.get(self.db, request_id)
        if job is None or job.kind != RUN_AGENT.kind or job.organization_id != ctx.organization_id:
            raise NotFoundError(message="Run request not found", details={"id": str(request_id)})
        if RUN_AGENT.load(job.payload).user_id != ctx.subject_id:
            raise NotFoundError(message="Run request not found", details={"id": str(request_id)})
        return self.read_request(job)

    async def run(self, job: RunAgent) -> AgentRunResult:
        """What the worker does with a queued request: the synchronous call, made now."""
        ctx = await self._context(job, ApiKeyService(self.db))
        _conversation_id, history = await ConversationService(self.db).for_api_run(
            ctx, job.conversation_id, prompt=job.prompt
        )
        attachments = await load_attached_files(
            self.db, [str(file_id) for file_id in job.file_ids], user_id=ctx.subject_id
        )
        runner = AgentRunnerService(self.db)
        # As the synchronous call does: an agent with an `output_schema`
        # answers with an object, which the request's result carries too.
        structured: list[dict[str, Any]] = []
        output, run = await runner.execute(
            ctx,
            job.agent_id,
            job.prompt,
            surface=RunSurface.API,
            conversation_id=job.conversation_id,
            message_history=history,
            environment_id=job.environment_id,
            project_execution_target=job.project_execution_target,
            attachments=attachments,
            structured=structured,
            reports_failure=True,
            # Asked from a record comment: the prompt quotes the thread, which
            # people with less access than the asker may have written.
            quotes_others=job.quotes_others or job.reply is not None,
            parks_questions=job.parks_questions,
            impersonated=job.impersonated,
            steering=(
                SteeringInbox(poll=partial(self._steering, job, ctx), transcript={})
                if job.execution_token is not None
                else None
            ),
        )
        result = AgentRunResult(
            run_id=run.id,
            conversation_id=job.conversation_id,
            output=output,
            structured=structured[0] if structured else None,
            status=run.status,
            cost_usd=run.cost_usd,
            cost_is_partial=run.cost_is_partial,
            partial_reason=run.partial_reason,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            cache_read_tokens=run.cache_read_tokens,
            cache_write_tokens=run.cache_write_tokens,
            parked=await runner.parked_calls(ctx, run),
            questions=await runner.parked_questions(ctx, run) if job.parks_questions else [],
        )
        if job.app_task_id is not None:
            # Function-local: the App's agent actions queue their runs through this service.
            from app.services.app_agent_actions import settle_task

            await settle_task(
                self.db, job.organization_id, job.app_task_id, run.status, job.app_submission_id
            )
        return result

    @staticmethod
    @asynccontextmanager
    async def _steering(
        job: RunAgent, started_as: AuthContext, deps: AgentDeps
    ) -> AsyncGenerator[list[str]]:
        """Claim corrections for this worker attempt, never across a provider call.

        A correction stays a runnable job unless the model-request hook exits
        successfully with the screened text. After that handoff it is not
        replayed, even if the provider or worker subsequently fails.
        """
        assert deps.run_id is not None, "an API run is persisted before its first model request"
        async with get_db_context() as db:
            pending = await background_job_repo.queued_api_steers(db, job=job)
            if not pending or not await background_job_repo.lock_api_steering_target(db, job=job):
                yield []
                return
            if not await ApiRunService(db)._may_steer(job, started_as, deps.run_id):
                yield []
                return
            yield [RUN_AGENT.load(row.payload).prompt for row in pending]
            for row in pending:
                await background_job_repo.finish_run_addition(db, job_id=row.id, run_id=deps.run_id)

    async def _may_steer(self, job: RunAgent, started_as: AuthContext, run_id: UUID) -> bool:
        # These jobs share the exact starting key and asker. Rebuild their
        # authority once: a revoked grant, or a narrowed key steering a run
        # built with its old tools, must go through ordinary admission.
        try:
            current = await self._context(job, ApiKeyService(self.db))
            if current != started_as:
                return False
            _, _, version_id = await AgentRegistryService(self.db).get_runnable_spec(
                current, job.agent_id, environment_id=job.environment_id
            )
            await ConversationService(self.db).check_api_conversation(current, job.conversation_id)
        except AuthenticationError, AuthorizationError, BadRequestError, NotFoundError:
            return False
        # A republish or promotion may have replaced tools or tightened guardrails.
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=job.organization_id)
        return run is not None and run.agent_version_id == version_id

    async def _context(self, job: RunAgent, keys: ApiKeyService) -> AuthContext:
        """The asker's authority as it stands now, not as it stood when they asked."""
        if job.api_key_id is not None:
            return await keys.context_for_key(job.api_key_id, organization_id=job.organization_id)
        user = await user_repo.get_by_id(self.db, job.user_id)
        ctx = await PrincipalService(self.db).for_deferred_member(
            organization_id=job.organization_id, user_id=job.user_id
        )
        if ctx is None or user is None or not user.is_active:
            raise AuthenticationError(
                message="The person who asked for this run can no longer run it"
            )
        return ctx

    async def replayed(
        self, ctx: AuthContext, idempotency_key: str, fingerprint: str
    ) -> RunRequestRead | None:
        """The request `idempotency_key` already queued for `ctx`, if any.

        Raises:
            AlreadyExistsError: The key was used for a request of another fingerprint.
        """
        existing = await background_job_repo.get_by_idempotency_key(
            self.db,
            organization_id=ctx.organization_id,
            idempotency_key=scoped_key(ctx, idempotency_key),
        )
        return None if existing is None else self._replay(existing, fingerprint)

    def _replay(self, job: BackgroundJob, fingerprint: str) -> RunRequestRead:
        if job.kind != RUN_AGENT.kind or RUN_AGENT.load(job.payload).digest != fingerprint:
            raise AlreadyExistsError(
                message="This Idempotency-Key was already used for a different request",
                details={"id": str(job.id)},
            )
        return self.read_request(job)

    @staticmethod
    def read_request(job: BackgroundJob) -> RunRequestRead:
        """A queued run request as its asker reads it."""
        payload = RUN_AGENT.load(job.payload)
        # An incorporated request did not start another run or produce a second answer.
        result = job.result
        marker = None if result is None else result.get("incorporated_in_run")
        steered_into = UUID(marker) if isinstance(marker, str) else None
        return RunRequestRead(
            id=job.id,
            status="steered" if steered_into is not None else _STATUS[job.status],
            steered_into_run_id=steered_into,
            conversation_id=payload.conversation_id,
            created_at=job.created_at,
            finished_at=job.finished_at,
            error=job.last_error if job.status == "dead" else None,
            result=AgentRunResult.model_validate(result)
            if result is not None and steered_into is None
            else None,
        )
