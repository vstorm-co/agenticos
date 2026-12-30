"""Asking somebody who decides approvals to let a tool run without asking.

A routine's creator, or whoever edits a workflow, sees which of its tools wait for a
person and may not be the one who can change that. A request is a notice to those who can,
with a link to the list, and an entry in the audit log. Nothing is stored that anybody has
to close: whoever opens the list sees it as it is then, and consents there.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal, NamedTuple
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import AuthorizationError, BadRequestError, RateLimitError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent
from app.db.models.workflow import Workflow
from app.repositories import agent_repo, member_repo, user_repo
from app.repositories import workflow as workflow_repo
from app.schemas.tool_rules import RuleConsentRequested
from app.services import rate_limit
from app.services.access import AGENT, WORKFLOW, resolve_access
from app.services.authz import PrincipalService
from app.services.notifications import NotificationService
from app.services.rule_consent_reviews import RuleReview, waivers_allowed
from app.services.tool_rule_consents import RoutineRuleConsentService
from app.services.workflow_rule_consents import WorkflowRuleConsentService


class _Asked(NamedTuple):
    """The routine or the workflow version a consent is asked for.

    Attributes:
        opened_through: What a person has to be able to open to see its list.
        path: Where the list is.
        audited: What names it in the audit log, beside `opened_through`.
    """

    kind: Literal["routine", "workflow"]
    id: UUID
    name: str
    opened_through: Agent | Workflow
    path: str
    audited: Mapping[str, str]


class RuleConsentRequestService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def for_routine(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID
    ) -> RuleConsentRequested:
        """Ask for a consent to the tools of a routine that a rule asks about.

        Raises:
            NotFoundError: The caller may not see the routine's list.
            AuthorizationError: The caller is not a person signed in to the console.
            BadRequestError: There is nothing to ask for, or nobody to ask. `reason` says why.
            RateLimitError: The caller asked too often in the last hour.
        """
        trigger, review = await RoutineRuleConsentService(self.db).reviewed(
            ctx, agent_id, trigger_id
        )
        if trigger.one_shot:
            raise _refused("one_shot", "Nobody but you can open a one-time routine.")
        agent = await agent_repo.get(self.db, trigger.agent_id, organization_id=ctx.organization_id)
        assert agent is not None  # the list was just read through it
        return await self._ask(
            ctx,
            review,
            _Asked(
                "routine",
                trigger.id,
                trigger.name or agent.name,
                agent,
                f"/routines?routine={trigger.id}",
                {"trigger_id": str(trigger.id)},
            ),
        )

    async def for_workflow(
        self, ctx: AuthContext, workflow_id: UUID, version_id: UUID
    ) -> RuleConsentRequested:
        """Ask for a consent to the tools of a published version that a rule asks about.

        Raises:
            NotFoundError: The caller may not see the workflow, or it has no such version.
            AuthorizationError: The caller may not see the version's list, or is not a person
                signed in to the console.
            BadRequestError: There is nothing to ask for, or nobody to ask. `reason` says why.
            RateLimitError: The caller asked too often in the last hour.
        """
        version, review = await WorkflowRuleConsentService(self.db).reviewed(
            ctx, workflow_id, version_id
        )
        workflow = await workflow_repo.get(
            self.db, workflow_id, organization_id=ctx.organization_id
        )
        assert workflow is not None  # the list was just read through it
        return await self._ask(
            ctx,
            review,
            _Asked(
                "workflow",
                version.id,
                workflow.name,
                workflow,
                f"/workflows/{workflow.id}?rules={version.id}",
                {"version_id": str(version.id)},
            ),
        )

    async def _ask(
        self, ctx: AuthContext, review: RuleReview, asked: _Asked
    ) -> RuleConsentRequested:
        if review.blocked == "console":
            raise AuthorizationError(
                message="Only a person signed in to the console can ask for a consent"
            )
        if review.blocked is None:
            raise _refused("can_consent", "You can let these tools run yourself.")
        if not await waivers_allowed(self.db, ctx.organization_id):
            raise _refused(
                "organization", "The organization lets nobody answer an approval in advance."
            )
        tools = dict.fromkeys(
            item.name
            for item, offered in review.rows
            if offered is not None
            and item.decision == "ask"
            and not item.every_time
            and (item.consent is None or not item.consent.in_force)
        )
        if not tools:
            raise _refused("nothing_to_ask", "No tool here can be let run without asking.")
        await self._admit(ctx)
        people = await self._who_may_consent(ctx, asked.opened_through)
        if not people:
            raise _refused("nobody", "Nobody else who decides approvals can open this.")
        requester = await user_repo.get_by_id(self.db, ctx.subject_id)
        assert requester is not None  # signed in
        resource: Literal["agent", "workflow"] = "agent" if asked.kind == "routine" else "workflow"
        told = await NotificationService(self.db).rule_consent_requested(
            organization_id=ctx.organization_id,
            recipients=people,
            requester_name=requester.full_name or requester.email,
            tools=[*tools],
            kind=asked.kind,
            name=asked.name,
            resource_kind=resource,
            resource_id=asked.opened_through.id,
            path=asked.path,
            # The same list is asked about once a day, whoever asks.
            occurrence=f"{asked.id}:{datetime.now(UTC).date()}:{review.token}",
        )
        if told:
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="tool_rule.consent_requested",
                target_type=resource,
                target_id=str(asked.opened_through.id),
                details={**asked.audited, "tools": [*tools], "asked": told},
            )
        return RuleConsentRequested(asked=told, already_asked=told == 0)

    async def _admit(self, ctx: AuthContext) -> None:
        decision = await rate_limit.consume_with_local_floor(
            surface="rule_consent_request",
            caller=f"org:{ctx.organization_id}:user:{ctx.subject_id}",
            limit=rate_limit.artifact_share_request_limit(),
        )
        if not decision.allowed:
            raise RateLimitError(
                message="Too many requests in the last hour. Wait and try again.",
                details={"retry_after_seconds": decision.retry_after_seconds},
            )

    async def _who_may_consent(
        self, ctx: AuthContext, opened_through: Agent | Workflow
    ) -> list[UUID]:
        """The members who decide approvals and can open the list."""
        perm, resource_type = (
            (Perm.AGENTS_VIEW, AGENT)
            if isinstance(opened_through, Agent)
            else (Perm.WORKFLOWS_VIEW, WORKFLOW)
        )
        found: list[UUID] = []
        for user_id in await member_repo.list_member_ids_holding(
            self.db,
            organization_id=ctx.organization_id,
            perm=Perm.APPROVALS_DECIDE,
            with_app_admins=True,
        ):
            person = await PrincipalService(self.db).for_member(
                organization_id=ctx.organization_id, user_id=user_id
            )
            if (
                person is not None
                and PrincipalService.holds(person, Perm.APPROVALS_DECIDE)
                and await resolve_access(
                    self.db, person, opened_through, perm, resource_type=resource_type
                )
            ):
                found.append(user_id)
        return found


def _refused(reason: str, message: str) -> BadRequestError:
    return BadRequestError(message=message, details={"reason": reason})
