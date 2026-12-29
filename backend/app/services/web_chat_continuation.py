"""Continue a parked web chat run on the server after its last call is decided.

The browser used to continue such a run itself, with `POST /runs/{id}/resume`,
and the whole continuation ran inside that request: every later model call, tool
and delegation. A proxy in front of the API that ends slow requests (Cloudflare
answers 524 after 100 seconds) cut the browser off while the run went on with no
socket that could stop it, its delegations uncommitted and unreadable until it
ended, and the conversation's workspace held against the person's next message.

So the decision queues this instead, as a `continue-web-chat` job in the
decision's own transaction: a worker that dies before the run moves on leaves the
job to run again, where a task spawned after the commit would die with it. It
takes ids, opens a session of its own and continues the run as the person who
decided. `AgentRunnerService.resume` publishes a web run's progress to the
conversation's room, so the tab that decided, and any other one open on the
conversation, follows it as a live turn.
"""

import contextlib
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.failures import ASK_ALL_OWNER_LOST_CONFIGURATION
from app.agents.tool_identity import ASK_ALL_NEEDS_CONFIGURATION
from app.core.audit import set_impersonator
from app.core.exceptions import AuthorizationError, RunExecutionError
from app.core.permissions import Perm
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus
from app.db.session import get_db_context
from app.repositories import agent_repo, agent_run_repo
from app.services import chat_room
from app.services.agent_runner import AgentRunnerService, RunSegment
from app.services.approvals import holds_approved_own_call, past_own_platform_call
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.notifications import NotificationService
from app.worker.jobs import NOTIFY_WEB_CHAT_COMPLETION, NotifyWebChatCompletion

logger = logging.getLogger(__name__)

_STILL_WAITING = frozenset(
    {
        RunStatus.RUNNING.value,
        RunStatus.AWAITING_APPROVAL.value,
        RunStatus.AWAITING_ANSWER.value,
    }
)


def _waits_on_decision(run: AgentRun | None, approval_id: UUID) -> bool:
    """Whether the run still waits on approval, and that approval is part of why.

    A run resumed by hand meanwhile, or parked again on other calls, is not this
    continuation's to take.
    """
    if run is None or run.status != RunStatus.AWAITING_APPROVAL.value:
        return False
    state = run.paused_state
    return isinstance(state, dict) and str(approval_id) in state.get("tool_call_ids", {})


async def continue_in_web_chat(
    *,
    organization_id: UUID,
    run_id: UUID,
    decider_user_id: UUID,
    impersonator_id: UUID | None,
    approval_id: UUID,
) -> None:
    """Continue the run as the person who decided it.

    `approval_id` is the decision that queued this. Silent when the run has moved
    on: resumed by somebody else, or waiting on another call now. A refusal leaves
    the run parked, where the chat offers to continue it by hand.

    Raises what it did not expect, so the job's second attempt continues the run:
    the session rolls back, the run is still parked on this decision, and the
    attempt claims it again. A run the runner ended is not raised; it is recorded.
    """
    # A job carries no ambient impersonator, so the continuation names it again.
    set_impersonator(impersonator_id)
    async with get_db_context() as db:
        await _attempt(
            db,
            organization_id=organization_id,
            run_id=run_id,
            decider_user_id=decider_user_id,
            approval_id=approval_id,
        )


async def _attempt(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_id: UUID,
    decider_user_id: UUID,
    approval_id: UUID,
) -> None:
    run = await agent_run_repo.get_run(db, run_id, organization_id=organization_id)
    if not _waits_on_decision(run, approval_id):
        logger.info("web_chat_continuation_moved_on run_id=%s", run_id)
        return
    assert run is not None
    if run.user_id is not None and await holds_approved_own_call(db, run):
        # The person approved that call as themselves; whoever decided the rest of the
        # batch last continues it as them, or the replay would refuse it.
        set_impersonator(None)
        decider_user_id = run.user_id
    principal = await PrincipalService(db).for_continuation(
        organization_id=organization_id, user_id=decider_user_id
    )
    decider = principal
    if decider is None or (
        not PrincipalService.holds(decider, Perm.APPROVALS_DECIDE)
        and not await past_own_platform_call(db, decider, run)
    ):
        logger.info("web_chat_continuation_refused run_id=%s", run_id)
        return
    claimed = await agent_run_repo.claim_parked_run(db, run_id, organization_id=organization_id)
    if not _waits_on_decision(claimed, approval_id):
        logger.info("web_chat_continuation_moved_on run_id=%s", run_id)
        return
    pending = await agent_run_repo.list_approvals_for_run(
        db, run_id=run_id, organization_id=organization_id
    )
    if any(approval.status == ApprovalStatus.PENDING.value for approval in pending):
        return

    async def queue_notification(segment: RunSegment) -> None:
        finished = segment.run
        if finished.conversation_id is None or finished.status in _STILL_WAITING:
            return
        if finished.user_id in await chat_room.present(str(finished.conversation_id)):
            return
        # The job commits with the terminal run. Retrying delivery never resumes
        # the model or tools a second time.
        await enqueue(
            db,
            NOTIFY_WEB_CHAT_COMPLETION,
            NotifyWebChatCompletion(organization_id=organization_id, run_id=run_id),
            organization_id=organization_id,
            idempotency_key=f"web-chat-completion:{run_id}",
        )

    try:
        # A failed run is recorded terminal and committed already; the chat reads it there.
        with contextlib.suppress(RunExecutionError):
            await AgentRunnerService(db).resume(decider, run_id, on_segment=queue_notification)
    except AuthorizationError as refused:
        # Its owner may no longer ask about every tool; a retry would be refused alike.
        if (refused.details or {}).get("code") != ASK_ALL_NEEDS_CONFIGURATION:
            raise
        assert claimed is not None
        await agent_run_repo.note_still_waiting(
            db, run=claimed, reason=ASK_ALL_OWNER_LOST_CONFIGURATION
        )
        logger.info("web_chat_continuation_refused run_id=%s", run_id)


async def tell_chat_starter(db: AsyncSession, *, organization_id: UUID, run_id: UUID) -> None:
    """Deliver a queued terminal notification, with worker retries on write failure."""
    run = await agent_run_repo.get_run(db, run_id, organization_id=organization_id)
    if run is None or run.conversation_id is None or run.status in _STILL_WAITING:
        return
    agent = await agent_repo.get(db, run.agent_id, organization_id=organization_id)
    if agent is None:
        return
    await NotificationService(db).answered_while_away(
        run,
        agent=agent,
        conversation_id=run.conversation_id,
        use_savepoint=False,
        error=None
        if run.status == RunStatus.COMPLETED.value
        else run.error or f"The run ended {run.status}",
    )
