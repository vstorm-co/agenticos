"""Standing consents to an organization's tool rules: reading them for a run, giving, revoking.

A rule that asks would stop a routine on every run, because nobody is there to answer.
So somebody who decides approvals may answer it in advance: one rule, one concrete
tool of one account, one routine. The consent is the organization's rather than the
giver's, so it outlives their account, and it stops holding by itself once the
routine's work changes - `routine_intent` - or the organization stops letting anybody
waive approvals. A change to the rule deletes it.

What a run holds its calls against is :func:`rules_now`. It is read again while the run
goes on, so a consent taken back stops within seconds.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.approval import StandingConsent
from app.agents.capabilities import get as capability
from app.agents.organization_rules import RuleBook
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.agents.tool_rules import CapabilityToolSelector, RuleInForce, RuleTarget, ToolSource
from app.core.audit import record_audit
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.organization_tool_rule import ToolRuleConsent
from app.db.session import get_db_context
from app.repositories import (
    agent_repo,
    agent_trigger_repo,
    organization_repo,
    organization_tool_rule_repo,
)
from app.schemas.tool_rules import (
    RoutineRuleConsentCreate,
    RoutineRuleConsentRead,
    RoutineRuleConsents,
    RoutineRuleConsentTarget,
    RoutineRuledTool,
)
from app.services.agent_registry import AgentRegistryService, inline_specialists
from app.services.authz import PrincipalService
from app.services.mcp_connection import rule_source
from app.services.platform_mcp import agent_platform_tool_catalog
from app.services.routine_access import (
    RoutineAccessService,
    account_name,
    allow_blocked,
    listed_tools,
)
from app.services.routine_sources import MAX_DELEGATE_VERSIONS, routine_intent
from app.services.tool_rules import rules_in_force


async def rules_now(
    db: AsyncSession, organization_id: UUID, *, trigger_id: UUID | None = None
) -> RuleBook:
    """The organization's rules, and the consents that hold for a run of this routine."""
    rules = await rules_in_force(db, organization_id)
    consentable = {
        rule.rule_id for rule in rules if rule.rule.decision == "ask" and not rule.every_time
    }
    if trigger_id is None or not consentable:
        return RuleBook(rules)
    trigger = await agent_trigger_repo.get(db, trigger_id, organization_id=organization_id)
    if trigger is None or not await _waivers_allowed(db, organization_id):
        return RuleBook(rules)
    intent = routine_intent(trigger)
    return RuleBook(
        rules,
        [
            StandingConsent(
                rule_id=row.rule_id,
                tool=row.tool,
                connection_id=row.connection_id,
                given_by=row.consented_by_user_id,
            )
            for row in await organization_tool_rule_repo.routine_consents(db, trigger.id)
            if row.rule_id in consentable and row.intent_hash == intent
        ],
    )


async def read_rules(organization_id: UUID, trigger_id: UUID | None) -> RuleBook:
    """`rules_now` on a session of its own, for a run whose session must not be awaited."""
    async with get_db_context() as db:
        return await rules_now(db, organization_id, trigger_id=trigger_id)


async def _waivers_allowed(db: AsyncSession, organization_id: UUID) -> bool:
    organization = await organization_repo.get_by_id(db, organization_id)
    return organization is not None and organization.chat_may_waive_approvals


@dataclass(frozen=True)
class _Offered:
    """One tool the routine's agents have, and how to name it to a reader."""

    target: RuleTarget
    name: str
    connection_id: UUID | None = None
    account: str | None = None
    personal: bool = False


type _ConsentKey = tuple[UUID, str, UUID | None]


class RoutineRuleConsentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.agents = AgentRegistryService(db)
        self.access = RoutineAccessService(db)

    async def review(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID
    ) -> RoutineRuleConsents:
        """The routine's tools that a rule covers, delegates' included, with their consents."""
        return await self._reviewed(ctx, await self._routine(ctx, agent_id, trigger_id))

    async def give(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, data: RoutineRuleConsentCreate
    ) -> RoutineRuleConsents:
        """Let the named tools run in this routine without asking, as the caller saw them listed.

        Raises:
            AuthorizationError: The caller may not waive approvals here.
            ConflictError: The rules, the routine or its tools changed since they were read.
            BadRequestError: A tool is not in the list, or its rule asks every time or refuses.
        """
        await self._routine(ctx, agent_id, trigger_id)
        blocked = await allow_blocked(self.db, ctx)
        if blocked is not None:
            raise AuthorizationError(
                message=(
                    "Letting a tool run without asking needs 'approvals:decide' and the "
                    "organization's standing consent setting"
                ),
                details={"reason": blocked},
            )
        trigger = await self._routine(ctx, agent_id, trigger_id, for_update=True)
        await organization_tool_rule_repo.lock_for_org(self.db, ctx.organization_id)
        review = await self._reviewed(ctx, trigger)
        if data.review_token != review.review_token:
            raise ConflictError(
                message="The organization's rules, this routine or its tools changed. Review them again."
            )
        listed = {_target_of(item): item for item in review.items if item.offered}
        refused = [
            target.tool
            for target in data.tools
            if (item := listed.get(target)) is None or item.decision != "ask" or item.every_time
        ]
        if refused:
            raise BadRequestError(
                message="Only a listed tool whose rule accepts a standing consent can run without asking",
                details={"tools": refused},
            )
        stored = {
            _key_of(row): row
            for row in await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
        }
        for target in dict.fromkeys(data.tools):
            before = stored.get((target.rule_id, target.tool, target.connection_id))
            if before is not None:
                if before.intent_hash == routine_intent(trigger):
                    continue
                await organization_tool_rule_repo.delete_consent(self.db, before)
            given = await organization_tool_rule_repo.create_routine_consent(
                self.db,
                organization_id=ctx.organization_id,
                rule_id=target.rule_id,
                routine_id=trigger.id,
                intent_hash=routine_intent(trigger),
                tool=target.tool,
                connection_id=target.connection_id,
                consented_by_user_id=ctx.subject_id,
            )
            await self._audit(ctx, trigger, given, "tool_rule.consent_given")
        return await self._reviewed(ctx, trigger)

    async def revoke(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, consent_id: UUID
    ) -> None:
        """Take a consent back. A run already going asks again within seconds."""
        trigger = await self._routine(ctx, agent_id, trigger_id)
        consent = next(
            (
                row
                for row in await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
                if row.id == consent_id
            ),
            None,
        )
        if consent is None:
            raise NotFoundError(message="Consent not found", details={"consent_id": consent_id})
        await self._audit(ctx, trigger, consent, "tool_rule.consent_revoked")
        await organization_tool_rule_repo.delete_consent(self.db, consent)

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

    async def _reviewed(self, ctx: AuthContext, trigger: AgentTrigger) -> RoutineRuleConsents:
        rules = await rules_in_force(self.db, ctx.organization_id)
        offered, unlisted = await self._offered(trigger)
        blocked = await allow_blocked(self.db, ctx)
        consents = {
            _key_of(row): row
            for row in await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
        }
        waivers = await _waivers_allowed(self.db, ctx.organization_id)
        intent = routine_intent(trigger)

        def read(rule: RuleInForce, row: ToolRuleConsent | None) -> RoutineRuleConsentRead | None:
            if row is None:
                return None
            return RoutineRuleConsentRead(
                id=row.id,
                consented_by_user_id=row.consented_by_user_id,
                created_at=row.created_at,
                in_force=waivers and row.intent_hash == intent and not rule.every_time,
            )

        own = trigger.created_by_user_id == ctx.subject_id
        items = [
            _ruled(
                rule,
                tool,
                consent=read(
                    rule, consents.pop((rule_id, tool.target.tool, tool.connection_id), None)
                ),
                show_account=own or not tool.personal,
            )
            for rule in rules
            if (rule_id := rule.rule_id) is not None
            for tool in offered
            if rule.covers(*tool.target)
        ]
        by_id = {rule.rule_id: rule for rule in rules}
        items.extend(
            _gone(rule, row, consent=read(rule, row))
            for row in consents.values()
            if (rule := by_id.get(row.rule_id)) is not None
        )
        return RoutineRuleConsents(
            items=items,
            total=len(items),
            review_token=_token(intent, items, by_id),
            can_consent=blocked is None,
            consent_blocked_reason=blocked,
            follows_published_agent=trigger.pinned_version_id is None,
            unlisted_accounts=unlisted,
        )

    async def _offered(self, trigger: AgentTrigger) -> tuple[list[_Offered], int]:
        """Every tool a run of the routine can reach, as its creator, and the accounts unlisted.

        With what the model provider would run itself: a rule keeps such a tool here. A
        routine whose agent or creator is gone reaches nothing.
        """
        owner = (
            None
            if trigger.created_by_user_id is None
            else await PrincipalService(self.db).for_deferred_member(
                organization_id=trigger.organization_id, user_id=trigger.created_by_user_id
            )
        )
        if owner is None:
            return [], 0
        try:
            root = await self.access.version_spec(owner, trigger)
        except NotFoundError, BadRequestError:
            return [], 0
        tools: dict[tuple[RuleTarget, UUID | None], _Offered] = {}
        unlisted: set[UUID] = set()
        for spec in await self._agents_reached(root, trigger.organization_id):
            for tool in _capability_tools(spec):
                tools.setdefault((tool.target, None), tool)
            if trigger.runs_as_creator:
                for tool in _platform_tools(spec):
                    tools.setdefault((tool.target, None), tool)
            for ref, connection in await self.access.accounts(
                owner, spec, as_creator=trigger.runs_as_creator
            ):
                listed = listed_tools(ref, connection)
                if listed is None:
                    unlisted.add(connection.id)
                    continue
                source = rule_source(connection)
                for tool in listed:
                    target = RuleTarget(source, tool.name)
                    tools.setdefault(
                        (target, connection.id),
                        _Offered(
                            target,
                            tool.name,
                            connection_id=connection.id,
                            account=account_name(connection),
                            personal=isinstance(ref, PersonalMcpServerRef),
                        ),
                    )
        return [*tools.values()], len(unlisted)

    async def _agents_reached(self, root: AgentSpec, organization_id: UUID) -> list[AgentSpec]:
        """The root agent and every delegate version below it, each once."""
        reached = [root]
        seen: set[UUID] = set()
        for spec in reached:
            for delegate in spec.served_subagents:
                if delegate.agent_version_id in seen or len(seen) >= MAX_DELEGATE_VERSIONS:
                    continue
                seen.add(delegate.agent_version_id)
                version = await agent_repo.get_version(
                    self.db, delegate.agent_version_id, organization_id=organization_id
                )
                if version is not None:
                    reached.append(AgentSpec.model_validate(version.spec))
        return reached

    async def _audit(
        self, ctx: AuthContext, trigger: AgentTrigger, consent: ToolRuleConsent, action: str
    ) -> None:
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=action,
            target_type="tool_rule",
            target_id=str(consent.rule_id),
            details={
                "consent_id": str(consent.id),
                "trigger_id": str(trigger.id),
                "agent_id": str(trigger.agent_id),
                "tool": consent.tool,
                "connection_id": None
                if consent.connection_id is None
                else str(consent.connection_id),
            },
        )


def _key_of(row: ToolRuleConsent) -> _ConsentKey:
    return row.rule_id, row.tool, row.connection_id


def _target_of(item: RoutineRuledTool) -> RoutineRuleConsentTarget:
    return RoutineRuleConsentTarget(
        rule_id=item.rule_id, tool=item.tool, connection_id=item.connection_id
    )


def _capability_tools(spec: AgentSpec) -> list[_Offered]:
    bindings: Iterable[CapabilityBindingSpec] = (
        *spec.capabilities,
        *(
            binding
            for specialist in inline_specialists(spec)
            for binding in specialist.capabilities
        ),
    )
    return [
        _Offered(RuleTarget(ToolSource("capability", capability_id=binding.id), tool.id), tool.name)
        for binding in bindings
        if binding.enabled
        for tool in capability(binding.id).effective_tools(binding.tool_overrides)
    ]


def _platform_tools(spec: AgentSpec) -> list[_Offered]:
    ref = next((ref for ref in spec.mcp_servers if isinstance(ref, PlatformMcpServerRef)), None)
    if ref is None:
        return []
    return [
        _Offered(RuleTarget(ToolSource("platform"), tool.name), tool.name)
        for tool in agent_platform_tool_catalog()
        if ref.allowed_tools is None or tool.name in ref.allowed_tools
    ]


def _ruled(
    rule: RuleInForce,
    tool: _Offered,
    *,
    consent: RoutineRuleConsentRead | None,
    show_account: bool,
) -> RoutineRuledTool:
    assert rule.rule_id is not None
    return RoutineRuledTool(
        rule_id=rule.rule_id,
        decision=rule.rule.decision,
        every_time=rule.every_time,
        conditional=bool(rule.rule.when),
        source=tool.target.source.kind,
        capability_id=tool.target.source.capability_id,
        connection_id=tool.connection_id,
        tool=tool.target.tool,
        name=tool.name,
        account_name=tool.account if show_account else None,
        consent=consent,
    )


def _gone(
    rule: RuleInForce, row: ToolRuleConsent, *, consent: RoutineRuleConsentRead | None
) -> RoutineRuledTool:
    """A consent to a tool the routine does not have now, listed so that it can be taken back."""
    selector = rule.rule.tool
    return RoutineRuledTool(
        rule_id=row.rule_id,
        decision=rule.rule.decision,
        every_time=rule.every_time,
        conditional=bool(rule.rule.when),
        source=selector.source,
        capability_id=(
            selector.capability_id if isinstance(selector, CapabilityToolSelector) else None
        ),
        connection_id=row.connection_id,
        tool=row.tool,
        name=row.tool,
        offered=False,
        consent=consent,
    )


def _token(
    intent: str, items: list[RoutineRuledTool], rules: Mapping[UUID | None, RuleInForce]
) -> str:
    """What the caller was shown: the routine's work, its tools and the rules as written."""
    content = {
        "intent": intent,
        "tools": sorted(
            json.dumps(
                {
                    "rule_id": str(item.rule_id),
                    "rule": rules[item.rule_id].rule.model_dump(mode="json"),
                    "connection_id": str(item.connection_id),
                    "tool": item.tool,
                },
                sort_keys=True,
            )
            for item in items
            if item.offered
        ),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
