"""Standing consents to an organization's tool rules: reading them for a run, giving, revoking.

A rule that asks would stop a routine on every run, because nobody is there to answer.
So somebody who decides approvals may answer it in advance: one rule, one concrete
tool of one account, one routine. The consent is the organization's rather than the
giver's, so it outlives their account, and it stops holding by itself once the
routine's work changes - `routine_intent` - its connection leads to another server, or the
organization stops letting anybody waive approvals. A change to the rule deletes it.

What a run holds its calls against is :func:`rules_now`. It is read again while the run
goes on, so a consent taken back stops within seconds.
"""

from collections.abc import Iterable, Sequence
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.organization_rules import RuleBook
from app.agents.tool_rules import RuleInForce
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_environment import ConnectionKind
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.mcp_connection import McpConnection
from app.db.session import get_db_context
from app.repositories import (
    agent_environment_repo,
    agent_trigger_repo,
    mcp_connection_repo,
    organization_tool_rule_repo,
)
from app.repositories.organization_tool_rule import ConsentWithServer
from app.schemas.routine_sources import RoutineSourcePolicy
from app.schemas.tool_rules import RoutineRuleConsents, RuleConsentCreate
from app.services.agent_registry import AgentRegistryService
from app.services.authz import PrincipalService
from app.services.routine_access import RoutineAccessService
from app.services.routine_sources import (
    RoutineSourcesRequired,
    read_policy,
    reviewed_tools,
    routine_intent,
)
from app.services.rule_consent_reviews import (
    AgentTools,
    ConsentedWork,
    RuleConsentReviews,
    RuleReview,
    agent_tools,
    standing,
    waivers_allowed,
)
from app.services.tool_rules import rules_in_force


def within_review(reached: AgentTools, policy: RoutineSourcePolicy | None) -> AgentTools:
    """What is left of these without the creator's own accounts and tools nobody reviewed.

    A run goes without them, or does not start until the creator reviews them.
    """
    approved = None if policy is None else policy.approved_ceiling or policy
    covered = {
        key: tools
        for key, account in reached.personal.items()
        if approved is not None and (tools := reviewed_tools(approved, key, account)) is not None
    }
    left_out = reached.personal.keys() - covered.keys()
    return reached._replace(
        tools=[
            tool
            for tool in reached.tools
            if tool.connection_id not in reached.personal
            or tool.target.tool in covered.get(tool.connection_id, ())
        ],
        unlisted={key: source for key, source in reached.unlisted.items() if key not in left_out},
    )


async def rules_now(
    db: AsyncSession,
    organization_id: UUID,
    *,
    trigger_id: UUID | None = None,
    workflow_version_id: UUID | None = None,
) -> RuleBook:
    """The organization's rules, and the consents that hold for the work being done.

    Args:
        trigger_id: The routine a run was started by.
        workflow_version_id: The published workflow version a step belongs to.
    """
    rules = await rules_in_force(db, organization_id)
    if not _consentable(rules) or (trigger_id is None and workflow_version_id is None):
        return RuleBook(rules)
    if not await waivers_allowed(db, organization_id):
        return RuleBook(rules)
    given: list[ConsentWithServer] = []
    if trigger_id is not None:
        trigger = await agent_trigger_repo.get(db, trigger_id, organization_id=organization_id)
        if trigger is not None:
            given = await organization_tool_rule_repo.routine_consents(db, trigger.id)
            given = given_for_routine(trigger, given)
    if workflow_version_id is not None:
        given += await organization_tool_rule_repo.workflow_consents(
            db, workflow_version_id, organization_id=organization_id
        )
    return with_consents(rules, given)


def _consentable(rules: Sequence[RuleInForce]) -> set[UUID | None]:
    return {rule.rule_id for rule in rules if rule.rule.decision == "ask" and not rule.every_time}


def given_for_routine(
    trigger: AgentTrigger, given: Iterable[ConsentWithServer]
) -> list[ConsentWithServer]:
    """The consents given for what the routine does now."""
    intent = routine_intent(trigger)
    return [found for found in given if found.consent.intent_hash == intent]


def with_consents(rules: Sequence[RuleInForce], given: Iterable[ConsentWithServer]) -> RuleBook:
    """The rules, with the consents to those that accept one."""
    consentable = _consentable(rules)
    return RuleBook(
        rules, [standing(found.consent) for found in given if found.consent.rule_id in consentable]
    )


async def read_rules(
    organization_id: UUID,
    *,
    trigger_id: UUID | None = None,
    workflow_version_id: UUID | None = None,
) -> RuleBook:
    """`rules_now` on a session of its own, for a run whose session must not be awaited."""
    async with get_db_context() as db:
        return await rules_now(
            db, organization_id, trigger_id=trigger_id, workflow_version_id=workflow_version_id
        )


class RoutineRuleConsentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.agents = AgentRegistryService(db)
        self.access = RoutineAccessService(db)

    async def review(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID
    ) -> RoutineRuleConsents:
        """The routine's tools that a rule covers, delegates' included, with their consents."""
        return (await self._reviewed(ctx, await self._routine(ctx, agent_id, trigger_id)))[0]

    async def reviewed(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID
    ) -> tuple[AgentTrigger, RuleReview]:
        """The routine and its list, for whoever asks somebody else to consent."""
        trigger = await self._routine(ctx, agent_id, trigger_id)
        return trigger, (await self._reviewed(ctx, trigger))[1]

    async def give(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, data: RuleConsentCreate
    ) -> RoutineRuleConsents:
        """Let the named tools run in this routine without asking, as the caller saw them listed.

        Raises:
            AuthorizationError: The caller may not waive approvals here.
            ConflictError: The rules, the routine, its tools or their servers changed since
                they were read.
            BadRequestError: A tool is not in the list, or its rule asks every time or refuses.
        """
        await self._routine(ctx, agent_id, trigger_id)
        reviews = RuleConsentReviews(self.db, ctx)
        await reviews.require_consenter()
        trigger = await self._routine(ctx, agent_id, trigger_id, for_update=True)
        await organization_tool_rule_repo.lock_for_org(self.db, ctx.organization_id)
        _shown, review = await self._reviewed(ctx, trigger)
        given = await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
        await reviews.give(routine_work(trigger), review, given, data)
        return (await self._reviewed(ctx, trigger))[0]

    async def revoke(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, consent_id: UUID
    ) -> None:
        """Take a consent back. A run already going asks again within seconds."""
        trigger = await self._routine(ctx, agent_id, trigger_id)
        given = await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
        await RuleConsentReviews(self.db, ctx).revoke(routine_work(trigger), given, consent_id)

    async def _routine(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, *, for_update: bool = False
    ) -> AgentTrigger:
        """The routine, for its creator and for whoever decides approvals or writes the rules.

        A one-shot routine is a person's own reminder: only its creator is told it exists.
        """
        agent = await self.agents.get(ctx, agent_id, perm=Perm.AGENTS_VIEW)
        trigger = await agent_trigger_repo.get(
            self.db, trigger_id, organization_id=ctx.organization_id, for_update=for_update
        )
        own = trigger is not None and trigger.created_by_user_id == ctx.subject_id
        if (
            trigger is None
            or trigger.agent_id != agent.id
            or not (
                own
                or (
                    trigger.one_shot is not True
                    and (
                        PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)
                        or PrincipalService.holds(ctx, Perm.TOOL_RULES_MANAGE)
                    )
                )
            )
        ):
            raise NotFoundError(message="Trigger not found", details={"trigger_id": trigger_id})
        return trigger

    async def _reviewed(
        self, ctx: AuthContext, trigger: AgentTrigger
    ) -> tuple[RoutineRuleConsents, RuleReview]:
        try:
            policy = read_policy(trigger.approved_sources)
        except RoutineSourcesRequired:
            policy = None
        offered = within_review(await self.tools_of(trigger), policy)
        intent = routine_intent(trigger)
        own = trigger.created_by_user_id == ctx.subject_id
        review = await RuleConsentReviews(self.db, ctx).review(
            offered.tools,
            await organization_tool_rule_repo.routine_consents(self.db, trigger.id),
            state=intent,
            intent_hash=intent,
            shows_account=lambda tool: own or not tool.personal,
        )
        return RoutineRuleConsents(
            items=[item for item, _tool in review.rows],
            total=len(review.rows),
            review_token=review.token,
            can_consent=review.blocked is None,
            consent_blocked_reason=review.blocked,
            follows_published_agent=trigger.pinned_version_id is None,
            unlisted_accounts=len(offered.unlisted),
        ), review

    async def tools_of(self, trigger: AgentTrigger) -> AgentTools:
        """Every tool the routine's agent can reach as its creator, reviewed or not.

        :func:`within_review` leaves what a run of it has. A routine that cannot run
        reaches nothing: its creator is gone, or its agent is gone or is one that this
        deployment cannot read.
        """
        nothing = AgentTools([], {}, {})
        if trigger.created_by_user_id is None:
            return nothing
        owner = await PrincipalService(self.db).for_deferred_member(
            organization_id=trigger.organization_id, user_id=trigger.created_by_user_id
        )
        if owner is None:
            return nothing
        try:
            return await agent_tools(
                self.db,
                owner,
                await self.access.version_spec(owner, trigger),
                as_person=trigger.runs_as_creator,
                stand_ins=await self._test_connections(trigger),
                local=trigger.local_target is not None,
            )
        except NotFoundError, BadRequestError, ValidationError:
            return nothing

    async def _test_connections(self, trigger: AgentTrigger) -> dict[UUID, McpConnection | None]:
        """What the routine's environment calls instead of a production connection.

        `None` where the test connection is gone or switched off: a run goes without it.
        """
        if trigger.environment_id is None:
            return {}
        replaced = {
            row.production_id: row.test_id
            for row in await agent_environment_repo.list_connections(
                self.db,
                environment_ids=[trigger.environment_id],
                organization_id=trigger.organization_id,
            )
            if row.kind == ConnectionKind.MCP
        }
        found = await mcp_connection_repo.get_org_scoped_by_ids(
            self.db,
            connection_ids=[test_id for test_id in replaced.values() if test_id is not None],
            organization_id=trigger.organization_id,
        )
        enabled = {test.id: test for test in found.values() if test.is_enabled}
        return {
            production_id: None if test_id is None else enabled.get(test_id)
            for production_id, test_id in replaced.items()
        }


def routine_work(trigger: AgentTrigger) -> ConsentedWork:
    return ConsentedWork(
        audited={"trigger_id": str(trigger.id), "agent_id": str(trigger.agent_id)},
        routine_id=trigger.id,
        intent_hash=routine_intent(trigger),
    )
