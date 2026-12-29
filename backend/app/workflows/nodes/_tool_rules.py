"""Hold the call a step is about to make against the organization's tool rules.

An agent's calls meet the rules at its approval gate; a step that calls a tool itself
meets them here. A rule that refuses fails the step with `TOOL_DENIED_BY_ORGANIZATION`
before anything is sent, also after somebody approved the call. A rule that asks needs a
person: the one who approves the step's request, or one who consented in advance for the
workflow's published version. The rules are read on every attempt, right before the call.
"""

import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tool_rules import JsonSchema, RuleTarget, StandingConsent
from app.db.models.workflow_approval import WorkflowApprovalStatus
from app.repositories import workflow_approval as approval_repo
from app.services.tool_rule_consents import rules_now
from app.services.workflow_execution import context
from app.workflows.contracts.results import Failed, Waiting, WorkflowError
from app.workflows.nodes._approvals import notify_approvers

DENIED = "TOOL_DENIED_BY_ORGANIZATION"

MAX_SHOWN = 4000
"""The most of a call's arguments, as JSON, that its request shows."""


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
        return json.dumps(dict(self.shown), indent=2, default=str)[:MAX_SHOWN]


@dataclass(frozen=True)
class Cleared:
    """The call may be made. `by_person` says somebody approved this very request."""

    by_person: bool


async def clear(
    db: AsyncSession,
    call: StepCall,
    *,
    ask: Callable[[bool], Awaitable[Failed | Waiting]],
    step_asks: bool = False,
) -> Cleared | Failed | Waiting:
    """Whether the call may be made now, after asking for a person where one is needed.

    Commit `db` before making the call: a consent that lets it run is recorded there.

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
    if approval is not None and not approval.standing:
        return Cleared(by_person=True)
    ruled = ruling is not None and ruling.consent is None
    if ruled or step_asks:
        return await ask(ruled)
    if ruling is not None and ruling.consent is not None and approval is None:
        await _record(db, call, ruling.consent)
    return Cleared(by_person=False)


async def request(
    db: AsyncSession,
    call: StepCall,
    *,
    required_by_org: bool,
    approvers: tuple[UUID, ...] = (),
    approver_groups: tuple[UUID, ...] = (),
) -> Waiting:
    """Ask a person about the call, and tell whoever may answer.

    A step has one request. One recorded under a consent that no longer holds becomes the
    question it had answered.
    """
    current = context.current()
    recorded = await approval_repo.get_for_node_run_for_update(db, current.node_run_id)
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
        db, title=call.title, approvers=approvers, approver_groups=approver_groups
    )
    return waiting()


def waiting() -> Waiting:
    """The step waits for the decision on its request, with nothing sent."""
    return Waiting(
        reason="approval",
        resume_token=str(context.current().node_run_id),
        effect_not_started=True,
    )


async def _record(db: AsyncSession, call: StepCall, consent: StandingConsent) -> None:
    current = context.current()
    await approval_repo.create_standing(
        db,
        organization_id=current.organization_id,
        workflow_id=_workflow_id(),
        workflow_run_id=current.workflow_run_id,
        node_run_id=current.node_run_id,
        title=call.title,
        details=call.details,
        consented_by_user_id=consent.given_by,
        at=datetime.now(UTC),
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
