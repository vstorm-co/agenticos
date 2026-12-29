"""Telling people that a workflow step is waiting on them: an approval or a question.

Both are `workflow_input_requested` notices, delivered on every channel each
recipient keeps on for that kind - the console, email, push or a chat (#3938).
"""

import hashlib
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.db.models.agent_run import AgentRun
from app.db.models.notification import NotificationChannel, NotificationEventType
from app.repositories import agent as agent_repo
from app.repositories import member as member_repo
from app.repositories import workflow as workflow_repo
from app.services.notification_center import NotificationCenterService
from app.services.workflow_execution import context
from app.services.workflow_execution.approval_audience import group_approvers


async def notify_approvers(
    db: AsyncSession,
    *,
    title: str,
    approvers: Sequence[UUID],
    approver_groups: Sequence[UUID] = (),
    answered_at: datetime | None = None,
) -> None:
    """Tell whoever may decide the current step's approval that it waits on them.

    The named approvers and the deciding members of the named groups when the
    step names either. Otherwise anyone in the organization who holds
    `approvals:decide` may decide, app admins among the members included, so
    that is who is told. The row opens the approvals queue, in the organization
    the run belongs to. A run started from a public link is told in the console
    only: anyone holding the link could otherwise send approvers mail, pushes and
    chat messages at the form's rate.

    Args:
        answered_at: When the request had an answer that no longer counts. Whoever was
            told about it then is told again.
    """
    current = context.current()
    if approvers or approver_groups:
        recipients = list(dict.fromkeys(approvers))
        if approver_groups:
            in_groups = await group_approvers(
                db, organization_id=current.organization_id, group_ids=list(approver_groups)
            )
            recipients += sorted(in_groups.difference(recipients), key=str)
    else:
        recipients = await member_repo.list_member_ids_holding(
            db,
            organization_id=current.organization_id,
            perm=Perm.APPROVALS_DECIDE,
            with_app_admins=True,
        )
    if not recipients:
        return
    asked = current.idempotency_key
    if answered_at is not None:
        asked += f":{answered_at.isoformat()}"
    await NotificationCenterService(db).write(
        recipients=recipients,
        event_type=NotificationEventType.WORKFLOW_INPUT_REQUESTED,
        occurrence_id="workflow-approval:" + hashlib.sha256(asked.encode()).hexdigest(),
        summary=f"Approval needed: {title}",
        context_url=f"/runs?tab=approvals&org={current.organization_id}",
        render_context={"approval_title": title},
        organization_id=current.organization_id,
        actor_user_id=current.auth.user_id,
        channels={NotificationChannel.IN_APP} if current.public_origin else None,
    )


async def notify_question(db: AsyncSession, run: AgentRun) -> None:
    """Tell the person an agent step's questions are put to that the workflow waits on them.

    Only the run's execution principal may answer a workflow's question, so
    only they are told: never on a public run, and never for a run with nobody
    behind it. The notice opens the workflow run, where the questions are
    answered. A run that parks again on new questions is told again.
    """
    current = context.current()
    person = current.auth.user_id
    asked = sorted((run.paused_state or {}).get("questions") or [])
    if person is None or current.public_origin or current.workflow_id is None or not asked:
        return
    agent = await agent_repo.get(db, run.agent_id, organization_id=current.organization_id)
    workflow = await workflow_repo.get(
        db, current.workflow_id, organization_id=current.organization_id
    )
    agent_name = agent.name if agent is not None else "An agent"
    workflow_name = workflow.name if workflow is not None else "a workflow"
    await NotificationCenterService(db).write(
        recipients=[person],
        event_type=NotificationEventType.WORKFLOW_INPUT_REQUESTED,
        occurrence_id="workflow-question:"
        + hashlib.sha256(f"{run.id}:{','.join(asked)}".encode()).hexdigest(),
        summary=f"{agent_name} asks you a question in {workflow_name}",
        context_url=f"/workflows/{current.workflow_id}/runs/{current.workflow_run_id}"
        f"?org={current.organization_id}",
        # The console words it in the reader's language only from real names; the
        # English placeholders above stay the summary's own.
        render_context={
            "wording": "workflow_question",
            "agent_name": agent_name,
            "workflow_name": workflow_name,
        }
        if agent is not None and workflow is not None
        else {},
        organization_id=current.organization_id,
        # A notice that cannot be written must not fail the step that asked.
        use_savepoint=True,
    )
