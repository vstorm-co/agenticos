"""Hold the call a step is about to make against the organization's tool rules.

An agent's calls meet the rules at its approval gate; a step that calls a tool itself
meets them here. A rule that refuses fails the step with `TOOL_DENIED_BY_ORGANIZATION`
before anything is sent, also after somebody approved the call. A rule that asks needs a
person: the one who approves the step's request, or one who consented in advance for the
workflow's published version. The rules are read on every attempt, right before the call.
"""

import json
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tool_rules import JsonSchema, RuleTarget, StandingConsent
from app.core.permissions import Perm
from app.db.models.workflow_approval import WorkflowApproval, WorkflowApprovalStatus
from app.repositories import member as member_repo
from app.repositories import workflow_approval as approval_repo
from app.services.tool_rule_consents import rules_now
from app.services.workflow_execution import context
from app.services.workflow_execution.approval_audience import group_approvers
from app.workflows.contracts.results import Failed, Waiting, WorkflowError
from app.workflows.nodes._approvals import notify_approvers

DENIED = "TOOL_DENIED_BY_ORGANIZATION"

MAX_SHOWN = 4000
"""The most characters of a call's arguments, as JSON, that its request shows."""


@dataclass(frozen=True)
class StepCall:
    """One call as a person is asked about it, and as the rules read it.

    Attributes:
        target: The tool, as a rule names it.
        title: What the request asks.
        shown: The arguments the request shows.
        sent: The arguments that go to the tool, for the rules to read.
        parameters: The JSON Schema of the tool's arguments, when it is known.
        rejected: The step's error code once a person said no.
    """

    target: RuleTarget
    title: str
    shown: Mapping[str, JsonValue]
    sent: Mapping[str, JsonValue]
    parameters: JsonSchema | None
    rejected: str

    @property
    def details(self) -> str:
        """The arguments for a person to read, saying so when they are not all there."""
        text = json.dumps(dict(self.shown), indent=2, default=str)
        if len(text) <= MAX_SHOWN:
            return text
        return (
            f"{text[:MAX_SHOWN]}\n\n"
            f"[Not complete: the first {MAX_SHOWN:,} of {len(text):,} characters]"
        )


@dataclass(frozen=True)
class Cleared:
    """The call may be made.

    Attributes:
        by_person: Somebody approved this very request.
        consent: The consent it runs under, while no row says so yet - see `record`.
    """

    by_person: bool
    consent: StandingConsent | None = None


async def clear(
    db: AsyncSession,
    call: StepCall,
    *,
    ask: Callable[[bool], Awaitable[Failed | Waiting]],
    step_asks: bool = False,
) -> Cleared | Failed | Waiting:
    """Whether the call may be made now, after asking for a person where one is needed.

    A consent answers the rule and never the step's own question, so a step that asks for
    itself still does: before every call with `step_asks`, or later, by itself, when the
    result is not `by_person`. Before the call is made, hand the result to `record`.

    Args:
        ask: Opens the step's request. It is told whether an organization's rule needs it.
        step_asks: The step itself asks before every call, whatever the rules say.
    """
    current = context.current()
    approval = await approval_repo.get_for_node_run_for_update(db, current.node_run_id)
    if approval is not None and approval.status == WorkflowApprovalStatus.PENDING.value:
        return waiting()
    if approval is not None and approval.status != WorkflowApprovalStatus.APPROVED.value:
        return _refused(call, call.rejected, "The call was not approved")
    book = await rules_now(
        db, current.organization_id, workflow_version_id=current.workflow_version_id
    )
    ruling = book.ruling(call.target, call.sent, parameters=call.parameters)
    if ruling is not None and ruling.decision == "deny":
        return _refused(call, DENIED, "The organization does not allow this call")
    ruled = ruling is not None and ruling.consent is None
    if approval is not None and not approval.standing:
        # Whoever the step names may answer its own request. A rule written since then
        # needs somebody who decides approvals.
        if not ruled or approval.required_by_org:
            return Cleared(by_person=True)
        deciders = await member_repo.list_member_ids_holding(
            db,
            organization_id=approval.organization_id,
            perm=Perm.APPROVALS_DECIDE,
            with_app_admins=True,
        )
        if approval.decided_by_user_id in deciders:
            return Cleared(by_person=True)
        return await _ask_for_the_rule(db, call, approval, deciders)
    if ruled or step_asks:
        return await ask(ruled)
    return Cleared(
        by_person=False,
        consent=ruling.consent if ruling is not None and approval is None else None,
    )


async def record(db: AsyncSession, call: StepCall, cleared: Cleared) -> None:
    """Say which consent the call is about to run under. Commit `db` before the call.

    An approved row that names whoever consented, with nobody asked. A step has one, so
    another attempt under a consent finds it there.
    """
    if cleared.consent is None:
        return
    current = context.current()
    await approval_repo.create_standing(
        db,
        organization_id=current.organization_id,
        workflow_id=_workflow_id(),
        workflow_run_id=current.workflow_run_id,
        node_run_id=current.node_run_id,
        title=call.title,
        details=call.details,
        consented_by_user_id=cleared.consent.given_by,
        at=datetime.now(UTC),
    )


async def request(
    db: AsyncSession,
    call: StepCall,
    *,
    required_by_org: bool,
    approvers: tuple[UUID, ...] = (),
    approver_groups: tuple[UUID, ...] = (),
) -> Waiting:
    """Ask a person about the call, and tell whoever may answer.

    A step has one request. One whose answer no longer holds, a consent's or a person's,
    becomes the question again.
    """
    current = context.current()
    recorded = await approval_repo.get_for_node_run_for_update(db, current.node_run_id)
    answered_at = None if recorded is None or recorded.standing else recorded.decided_at
    if recorded is not None:
        await approval_repo.update(
            db,
            approval=recorded,
            update_data={
                "status": WorkflowApprovalStatus.PENDING.value,
                "standing": False,
                "required_by_org": required_by_org,
                "decided_by_user_id": None,
                "decided_at": None,
                "note": None,
                "approver_user_ids": [str(user_id) for user_id in approvers],
                "approver_group_ids": [str(group_id) for group_id in approver_groups],
            },
        )
    else:
        await approval_repo.create(
            db,
            organization_id=current.organization_id,
            workflow_id=_workflow_id(),
            workflow_run_id=current.workflow_run_id,
            node_run_id=current.node_run_id,
            title=call.title,
            details=call.details,
            approver_user_ids=list(approvers),
            approver_group_ids=list(approver_groups),
            expires_at=None,
            required_by_org=required_by_org,
        )
    await notify_approvers(
        db,
        title=call.title,
        approvers=approvers,
        approver_groups=approver_groups,
        answered_at=answered_at,
    )
    return waiting()


async def _ask_for_the_rule(
    db: AsyncSession, call: StepCall, approval: WorkflowApproval, deciders: Collection[UUID]
) -> Waiting:
    """Ask those the step names who decide approvals, or everybody who does when none do.

    The step's own question has its answer, so only the rule's is left.
    """
    named = (UUID(user_id) for user_id in approval.approver_user_ids)
    groups = [UUID(group_id) for group_id in approval.approver_group_ids]
    reached = await group_approvers(db, organization_id=approval.organization_id, group_ids=groups)
    return await request(
        db,
        call,
        required_by_org=True,
        approvers=tuple(user_id for user_id in named if user_id in deciders),
        approver_groups=tuple(groups) if reached else (),
    )


def waiting() -> Waiting:
    """The step waits for the decision on its request, with nothing sent."""
    return Waiting(
        reason="approval",
        resume_token=str(context.current().node_run_id),
        effect_not_started=True,
    )


def _workflow_id() -> UUID:
    workflow_id = context.current().workflow_id
    if workflow_id is None:  # pragma: no cover - every dispatch carries its workflow
        raise RuntimeError("A workflow step dispatched with no workflow")
    return workflow_id


def _refused(call: StepCall, code: str, message: str) -> Failed:
    return Failed(
        error=WorkflowError(code=code, message=message, details={"tool": call.target.tool}),
        effect_not_started=True,
    )
