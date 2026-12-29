"""One-use page actions decided by the existing tool-approval queue.

The original agent run is provenance only. Deciding a page action never resumes
that run, and consuming its decision commits before the server can receive a
write. A lost response requires reconciliation, never an automatic replay.
"""

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_run import ApprovalStatus, ToolApproval
from app.db.models.conversation import ToolCall
from app.db.session import get_db_context
from app.repositories import agent_run_repo
from app.repositories import conversation as conversation_repo
from app.schemas.mcp_app import McpAppApprovalRead
from app.services.approvals import ApprovalService
from app.services.authz import PrincipalService

APP_APPROVAL_LIFETIME = timedelta(hours=settings.APPROVAL_EXPIRY_HOURS)


async def approval_status(
    db: AsyncSession, ctx: AuthContext, *, call_id: UUID, approval_id: UUID
) -> McpAppApprovalRead:
    approval = await agent_run_repo.get_approval(
        db, approval_id, organization_id=ctx.organization_id
    )
    if (
        approval is None
        or approval.mcp_app_tool_call_id != call_id
        or approval.mcp_app_requester_id != ctx.user_id
    ):
        raise NotFoundError(message="Page action approval not found")
    status = approval.status
    if approval.created_at + APP_APPROVAL_LIFETIME <= datetime.now(UTC):
        status = ApprovalStatus.EXPIRED.value
    current = (
        await PrincipalService(db).for_continuation(
            organization_id=ctx.organization_id, user_id=ctx.user_id
        )
        if ctx.user_id is not None
        else None
    )
    return McpAppApprovalRead(
        status=status,
        can_decide=current is not None and PrincipalService.holds(current, Perm.APPROVALS_DECIDE),
    )


async def authorize_app_action(
    ctx: AuthContext,
    *,
    call: ToolCall,
    agent_id: str | None,
    name: str,
    arguments: dict[str, JsonValue],
    required: bool,
    approval_id: UUID | None,
    account: str | None = None,
    required_by_org: bool = False,
) -> None:
    """Park an exact action or durably consume its single approved execution.

    A supplied approval is validated even if policy was later loosened. It is
    bound to the requester, source row, name and canonical JSON arguments. The
    approving member must still hold decision authority when execution starts.
    """
    _canonical(arguments)
    if approval_id is None and not required:
        return
    if ctx.user_id is None:
        raise AuthorizationError(message="A page action needs a signed-in member")
    pending: ToolApproval | None = None
    async with get_db_context() as db:
        if approval_id is None:
            message = await conversation_repo.get_message_by_id(db, call.message_id)
            run = (
                await agent_run_repo.get_run(
                    db, message.run_id, organization_id=ctx.organization_id
                )
                if message is not None and message.run_id is not None
                else None
            )
            if run is None:
                raise AuthorizationError(message="This page action has no source run to approve")
            pending = await ApprovalService(db).request(
                approval_id=uuid4(),
                organization_id=ctx.organization_id,
                run_id=run.id,
                agent_id=UUID(agent_id) if agent_id is not None else run.agent_id,
                tool_id=name,
                tool_args=arguments,
                account=account,
                mcp_app_tool_call_id=call.id,
                mcp_app_requester_id=ctx.user_id,
                required_by_org=required_by_org,
            )
            await record_audit(
                db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="mcp_connection.app_tool_approval_requested",
                target_type="tool_approval",
                target_id=str(pending.id),
                details={"tool": name, "tool_call_id": str(call.id)},
            )
        else:
            approval = await agent_run_repo.get_approval(
                db, approval_id, organization_id=ctx.organization_id, for_update=True
            )
            if (
                approval is None
                or approval.mcp_app_tool_call_id != call.id
                or approval.mcp_app_requester_id != ctx.user_id
                or approval.tool_id != name
                or _canonical(approval.tool_args) != _canonical(arguments)
            ):
                raise AuthorizationError(message="This approval does not match the page action")
            if approval.mcp_app_consumed_at is not None:
                raise ConflictError(
                    message="This approval has already been used; check the action's result before starting another"
                )
            if approval.created_at + APP_APPROVAL_LIFETIME <= datetime.now(UTC):
                raise AuthorizationError(message="This page action approval expired")
            if (
                approval.status != ApprovalStatus.APPROVED.value
                or approval.decided_by_user_id is None
            ):
                raise AuthorizationError(message="This page action has not been approved")
            decider = await PrincipalService(db).for_continuation(
                organization_id=ctx.organization_id, user_id=approval.decided_by_user_id
            )
            if decider is None or not PrincipalService.holds(decider, Perm.APPROVALS_DECIDE):
                raise AuthorizationError(
                    message="The member who approved this action may no longer decide approvals"
                )
            await agent_run_repo.consume_mcp_app_approval(
                db, approval=approval, at=datetime.now(UTC)
            )
            await record_audit(
                db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="mcp_connection.app_tool_approval_consumed",
                target_type="tool_approval",
                target_id=str(approval.id),
                details={"tool": name, "tool_call_id": str(call.id)},
            )
    if pending is not None:
        raise ConflictError(
            message="This page action is waiting for approval",
            details={
                "approval_required": True,
                "approval_id": str(pending.id),
                "can_decide": PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE),
                "account": account,
            },
        )


def _canonical(arguments: dict[str, JsonValue]) -> str:
    try:
        return json.dumps(
            arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except ValueError as exc:
        raise BadRequestError(
            message="Page action arguments must contain finite JSON values"
        ) from exc
