"""Decide a native runtime's platform action while its owned RPC stays live."""

import json
from typing import TYPE_CHECKING
from uuid import UUID

import anyio

from app.agents.approval import (
    ApprovalDecision,
    ApprovalGranted,
    ApprovalPending,
    ApprovalRejected,
    ApprovalRequest,
)
from app.agents.runtime_questions import (
    RuntimeChoice,
    RuntimeQuestion,
    RuntimeQuestionRequest,
    RuntimeQuestionsCallback,
)
from app.core.exceptions import AuthorizationError
from app.db.session import get_db_context
from app.repositories import agent_run_repo
from app.services.approvals import ApprovalService, may_decide
from app.services.authz import PrincipalService
from app.services.authz.types import Principal

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.agent_runner import ApprovalChannel


LIVE_APPROVAL_SECONDS = 240
"""How long the live card waits for the member, counted from when the card is sent.

Desktop's platform bridge abandons a forwarded call after 300 seconds; the rest
of that window is left for the approved action itself to run and answer.
"""


async def _decider(
    db: AsyncSession, channel: ApprovalChannel, user_id: UUID, request: ApprovalRequest
) -> Principal:
    """The member deciding this action: same rule as `ApprovalService.decide`."""
    principal = await PrincipalService(db).for_member(
        organization_id=channel.organization_id, user_id=user_id
    )
    ctx = principal
    run = await agent_run_repo.get_run(db, channel.run_id, organization_id=channel.organization_id)
    if ctx is not None and may_decide(
        ctx,
        always_asks=request.always_asks,
        platform_call=request.platform_call,
        person_may_answer=request.own_account
        and await ApprovalService(db).own_accounts_answerable(channel.organization_id),
        person_id=None if run is None else run.user_id,
    ):
        return ctx
    raise AuthorizationError(message="This member may no longer decide tool approvals")


async def decide_live(
    channel: ApprovalChannel,
    request: ApprovalRequest,
    *,
    user_id: UUID,
    questions: RuntimeQuestionsCallback,
) -> ApprovalDecision:
    """Commit the complete action before asking; never park a live native request.

    The initiating member is checked both before the card and when their answer
    is committed. Timeouts and disconnects expire the row and do not authorize
    replay. Standing consent still uses the run channel's ordinary audit path.
    """
    async with get_db_context() as db:
        await _decider(db, channel, user_id, request)
    decision = await channel(request)
    if not isinstance(decision, ApprovalPending):
        return decision
    parked = next(
        entry
        for entry in channel.requested
        if entry.tool_call_id == request.tool_call_id and str(entry.approval_id) in channel.parked
    )
    channel.requested.remove(parked)
    channel.parked.pop(str(parked.approval_id))
    settled = False
    try:
        async with get_db_context() as db:
            service = ApprovalService(db)
            row = await service.request(
                approval_id=parked.approval_id,
                organization_id=channel.organization_id,
                run_id=channel.run_id,
                agent_id=channel.agent_id,
                tool_id=parked.tool_name,
                tool_args=parked.tool_args,
                tool_call_id=parked.tool_call_id,
                capability_tool_id=parked.capability_tool_id,
                context=parked.context,
                account=parked.account,
                subagent_name=parked.subagent,
                subagent_agent_id=parked.subagent_agent_id,
                always_asks=parked.always_asks,
                platform_call=parked.platform_call,
                own_account=parked.own_account,
            )
            ctx = await _decider(db, channel, user_id, request)
            hidden = await service.hidden_fields(ctx, row)
        if hidden:
            return ApprovalRejected("This member cannot review the complete action")
        body = json.dumps(
            {"tool": parked.tool_name, "arguments": parked.tool_args, "context": parked.context},
            ensure_ascii=False,
            indent=2,
        )
        if len(body) > 31000:
            return ApprovalRejected("The complete action cannot fit in a live approval card")
        response = None
        with anyio.move_on_after(LIVE_APPROVAL_SECONDS):
            response = await questions(
                RuntimeQuestionRequest(
                    runtime_name="AgenticOS platform action",
                    questions=[
                        RuntimeQuestion(
                            id=str(parked.approval_id),
                            question="Approve this exact action?\n\n" + body,
                            allow_custom=False,
                            options=[
                                RuntimeChoice(label="Yes", label_key="runtimeYes"),
                                RuntimeChoice(label="No", label_key="runtimeNo"),
                            ],
                        )
                    ],
                )
            )
        if response is None or response.cancelled or len(response.answers) != 1:
            return ApprovalRejected("No live approval was received; the action did not run")
        answer = response.answers[0]
        if answer.skipped or answer.selected not in (["Yes"], ["No"]):
            return ApprovalRejected("No explicit approval was received; the action did not run")
        approved = answer.selected == ["Yes"]
        async with get_db_context() as db:
            ctx = await _decider(db, channel, user_id, request)
            await ApprovalService(db).decide(ctx, parked.approval_id, approved=approved)
        settled = True
        return (
            ApprovalGranted(parked.tool_args)
            if approved
            else ApprovalRejected("The member rejected this action")
        )
    finally:
        if not settled:
            with anyio.CancelScope(shield=True), anyio.fail_after(10):
                async with get_db_context() as db:
                    await ApprovalService(db).expire_now(
                        parked.approval_id,
                        organization_id=channel.organization_id,
                        note="Native runtime live approval ended without an executable decision",
                    )
