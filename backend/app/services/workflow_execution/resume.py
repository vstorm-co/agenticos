"""A run's resume link: the address a Wait step waiting for a call goes on from (#1947).

Every run has one, derived from its id under the deployment's secret, so a
**Resume link** step can hand it to an earlier message or request and nothing
has to be stored for it. Calling it hands its JSON body to every Wait step of
the run waiting for a call: each takes the body as its output and the run goes
on. The link is the credential - whoever holds it may resume that run - which
is why it is a MAC nobody can derive without the secret, compared in constant
time, and why a wrong one answers as if the run did not exist.
"""

import secrets
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.db.locks import LockScope, hold_subject
from app.db.models.workflow_run import NodeRun, WorkflowRun, WorkflowRunStatus
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.workflow_run import WorkflowResumed
from app.services.workflow_execution import admission, dispatch_queue, script_calls
from app.services.workflow_execution.dispatcher import resolve_graph
from app.services.workflow_execution.exceptions import (
    WorkflowInlineStorageLimitError,
    WorkflowNotWaitingError,
    WorkflowRunInputTooLargeError,
    WorkflowRunNotFoundError,
)
from app.services.workflow_execution.resume_link import resume_token
from app.services.workflow_exposure import parse_webhook_body
from app.workflows.contracts.payload import json_byte_size
from app.workflows.graph.model import NodeInstance, jsonb_value_fits
from app.workflows.nodes.flow_wait._handler import FlowWaitConfig

WAIT = "flow.wait"


async def _accepts_callback(
    db: AsyncSession, run: WorkflowRun, nodes: dict[UUID, NodeInstance], step: NodeRun
) -> bool:
    if step.resume_payload is not None:
        return False
    actual = script_calls.configured_step(nodes, step)
    if actual is None or actual[0] != WAIT:
        return False
    alias = script_calls.child_alias(step)
    if alias is not None:
        from app.workflows.python_actions import PythonActionsConfig

        parent = PythonActionsConfig.model_validate(nodes[step.node_instance_id].config)
        binding = parent.action(alias)
        if binding is not None and binding.direct:
            request = await script_calls.pending_request(db, run, step)
            config, _ = binding.resolve_call(request.inputs)
            return isinstance(config, FlowWaitConfig) and config.until_called
    return FlowWaitConfig.model_validate(actual[1]).until_called


async def read_workflow_body(chunks: AsyncIterator[bytes], *, limit: int | None = None) -> bytes:
    """Read at most one workflow input, including bodies without Content-Length."""
    limit = settings.WORKFLOW_RUN_MAX_INPUT_BYTES if limit is None else limit
    body = bytearray()
    async for chunk in chunks:
        size = len(body) + len(chunk)
        if size > limit:
            raise WorkflowRunInputTooLargeError(limit=limit, size=size)
        body.extend(chunk)
    return bytes(body)


def require_resume_token(run_id: UUID, token: str) -> None:
    """Authenticate the public link before accepting any body bytes."""
    if not token.isascii() or not secrets.compare_digest(token, resume_token(run_id)):
        raise WorkflowRunNotFoundError(run_id=run_id)


class WorkflowResumeService:
    """Resumes a run from its link. No caller identity: the link is the credential."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def resume(self, run_id: UUID, token: str, *, body: bytes) -> WorkflowResumed:
        """Hand `body` to every Wait step of the run waiting for a call, and wake them.

        Raises:
            WorkflowRunNotFoundError: The token is not this run's, or there is no
                such run - one answer for both, so a guess learns nothing.
            BadRequestError: The body is not a JSON object, or holds a value
                PostgreSQL cannot store (a NUL, an unpaired surrogate or a non-finite number).
            WorkflowRunInputTooLargeError: The body is over the run input limit.
            WorkflowInlineStorageLimitError: Storing the Wait payload would exceed
                the retained-payload allowance; no step is woken.
            WorkflowNotWaitingError: The run has ended, or nothing in it waits
                for a call now - one already woken by an earlier call included.
        """
        require_resume_token(run_id, token)
        if len(body) > settings.WORKFLOW_RUN_MAX_INPUT_BYTES:
            raise WorkflowRunInputTooLargeError(
                limit=settings.WORKFLOW_RUN_MAX_INPUT_BYTES, size=len(body)
            )
        payload: dict[str, Any] = parse_webhook_body(body) if body else {}
        try:
            jsonb_value_fits(payload)
        except (ValueError, RecursionError) as exc:
            raise BadRequestError(
                message="The body must be JSON PostgreSQL can store: no NUL characters, "
                "unpaired surrogates or non-finite numbers"
            ) from exc
        organization_id = await workflow_run_repo.run_organization_id(self.db, run_id)
        if organization_id is not None:
            await hold_subject(self.db, LockScope.WORKFLOW_FILE_BYTES, organization_id)
            await hold_subject(self.db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, organization_id)
        run = await workflow_run_repo.get_run_by_id_for_update(self.db, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id=run_id)
        if WorkflowRunStatus(run.status).is_terminal:
            raise WorkflowNotWaitingError(run_id=run_id)
        graph = await resolve_graph(self.db, run)
        nodes = graph.node_by_id
        steps = [
            step
            for step in await workflow_run_repo.list_waiting_timers(self.db, workflow_run_id=run.id)
            if await _accepts_callback(self.db, run, nodes, step)
        ]
        if not steps:
            raise WorkflowNotWaitingError(run_id=run_id)
        await wake_with_payload(self.db, run, steps, payload)
        return WorkflowResumed(run_id=run.id, resumed=len(steps))


async def wake_with_payload(
    db: AsyncSession, run: WorkflowRun, steps: list[NodeRun], payload: dict[str, Any]
) -> None:
    """Reserve and deliver a callback under the caller's quota and run locks."""
    reserved = json_byte_size(payload, limit=(1 << 63) - 1) * len(steps)
    scope = await admission.inline_storage_scope(
        db,
        organization_id=run.organization_id,
        run_bytes=run.inline_result_bytes,
        requested=reserved,
    )
    if scope is not None:
        raise WorkflowInlineStorageLimitError(scope=scope)
    await workflow_run_repo.update_run(
        db,
        run=run,
        update_data={"inline_result_bytes": run.inline_result_bytes + reserved},
    )
    for step in steps:
        await workflow_run_repo.update_node_run(
            db, node_run=step, update_data={"resume_payload": payload}
        )
        # Its dispatch row waits for the step's time limit; brought forward, it
        # is due now, and the step reads what it was sent.
        await dispatch_queue.wake_now(db, run=run, node_run_id=step.id)


__all__ = ["WorkflowResumeService"]
