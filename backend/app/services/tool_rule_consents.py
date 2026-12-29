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

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import NamedTuple
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import get as capability
from app.agents.organization_rules import RuleBook
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.agents.tool_rules import (
    CapabilityToolSelector,
    RuleInForce,
    RuleTarget,
    ServerAccount,
    ServerAddress,
    StandingConsent,
    ToolSource,
    server_address,
)
from app.core.audit import record_audit
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_environment import ConnectionKind
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_tool_rule import ToolRuleConsent
from app.db.session import get_db_context
from app.repositories import (
    agent_environment_repo,
    agent_repo,
    agent_trigger_repo,
    mcp_connection_repo,
    organization_repo,
    organization_tool_rule_repo,
)
from app.repositories.organization_tool_rule import ConsentWithServer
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
from app.services.tool_rules import catalog_hosts, rules_in_force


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
    consentable = {
        rule.rule_id for rule in rules if rule.rule.decision == "ask" and not rule.every_time
    }
    if not consentable or (trigger_id is None and workflow_version_id is None):
        return RuleBook(rules)
    if not await _waivers_allowed(db, organization_id):
        return RuleBook(rules)
    given: list[ConsentWithServer] = []
    if trigger_id is not None:
        trigger = await agent_trigger_repo.get(db, trigger_id, organization_id=organization_id)
        if trigger is not None:
            intent = routine_intent(trigger)
            given = [
                found
                for found in await organization_tool_rule_repo.routine_consents(db, trigger.id)
                if found.consent.intent_hash == intent
            ]
    if workflow_version_id is not None:
        given += await organization_tool_rule_repo.workflow_consents(
            db, workflow_version_id, organization_id=organization_id
        )
    return RuleBook(
        rules, [_standing(found.consent) for found in given if found.consent.rule_id in consentable]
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


async def _waivers_allowed(db: AsyncSession, organization_id: UUID) -> bool:
    organization = await organization_repo.get_by_id(db, organization_id)
    return organization is not None and organization.chat_may_waive_approvals


def _standing(row: ToolRuleConsent) -> StandingConsent:
    account = (
        None
        if row.connection_id is None or row.server is None
        else ServerAccount(row.connection_id, ServerAddress(**row.server))
    )
    return StandingConsent(
        rule_id=row.rule_id,
        tool=row.tool,
        account=account,
        whole_host=account is not None and account.address.host in catalog_hosts(),
        given_by=row.consented_by_user_id,
    )


def _at_its_server(found: ConsentWithServer) -> bool:
    """Whether the consent's connection still leads to the server it was given for."""
    row, url = found
    return _standing(row).is_for(
        None
        if row.connection_id is None or url is None
        else ServerAccount(row.connection_id, server_address(url))
    )


@dataclass(frozen=True)
class _Offered:
    """One tool the routine's agents have, and how to name it to a reader."""

    target: RuleTarget
    name: str
    account: str | None = None
    personal: bool = False

    @property
    def connection_id(self) -> UUID | None:
        account = self.target.source.account
        return None if account is None else account.connection_id


type _ConsentKey = tuple[UUID, str, UUID | None]


class _Review(NamedTuple):
    """What the caller reads, and the server of each connection in it."""

    read: RoutineRuleConsents
    servers: Mapping[UUID | None, ServerAddress]


class RoutineRuleConsentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.agents = AgentRegistryService(db)
        self.access = RoutineAccessService(db)

    async def review(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID
    ) -> RoutineRuleConsents:
        """The routine's tools that a rule covers, delegates' included, with their consents."""
        return (await self._reviewed(ctx, await self._routine(ctx, agent_id, trigger_id))).read

    async def give(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, data: RoutineRuleConsentCreate
    ) -> RoutineRuleConsents:
        """Let the named tools run in this routine without asking, as the caller saw them listed.

        Raises:
            AuthorizationError: The caller may not waive approvals here.
            ConflictError: The rules, the routine, its tools or their servers changed since
                they were read.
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
        review, servers = await self._reviewed(ctx, trigger)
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
            _key_of(found.consent): found
            for found in await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
        }
        for target in dict.fromkeys(data.tools):
            before = stored.get((target.rule_id, target.tool, target.connection_id))
            if before is not None:
                if before.consent.intent_hash == routine_intent(trigger) and _at_its_server(before):
                    continue
                await organization_tool_rule_repo.delete_consent(self.db, before.consent)
            server = servers.get(target.connection_id)
            given = await organization_tool_rule_repo.create_routine_consent(
                self.db,
                organization_id=ctx.organization_id,
                rule_id=target.rule_id,
                routine_id=trigger.id,
                intent_hash=routine_intent(trigger),
                tool=target.tool,
                connection_id=target.connection_id,
                server=None if server is None else asdict(server),
                consented_by_user_id=ctx.subject_id,
            )
            await self._audit(ctx, trigger, given, "tool_rule.consent_given")
        return (await self._reviewed(ctx, trigger)).read

    async def revoke(
        self, ctx: AuthContext, agent_id: UUID, trigger_id: UUID, consent_id: UUID
    ) -> None:
        """Take a consent back. A run already going asks again within seconds."""
        trigger = await self._routine(ctx, agent_id, trigger_id)
        consent = next(
            (
                row
                for row, _url in await organization_tool_rule_repo.routine_consents(
                    self.db, trigger.id
                )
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

    async def _reviewed(self, ctx: AuthContext, trigger: AgentTrigger) -> _Review:
        rules = await rules_in_force(self.db, ctx.organization_id)
        offered, unlisted = await self._offered(trigger)
        blocked = await allow_blocked(self.db, ctx)
        consents = {
            _key_of(found.consent): found
            for found in await organization_tool_rule_repo.routine_consents(self.db, trigger.id)
        }
        waivers = await _waivers_allowed(self.db, ctx.organization_id)
        intent = routine_intent(trigger)

        def read(
            rule: RuleInForce, found: ConsentWithServer | None
        ) -> RoutineRuleConsentRead | None:
            if found is None:
                return None
            row = found.consent
            return RoutineRuleConsentRead(
                id=row.id,
                consented_by_user_id=row.consented_by_user_id,
                created_at=row.created_at,
                in_force=(
                    waivers
                    and row.intent_hash == intent
                    and not rule.every_time
                    and _at_its_server(found)
                ),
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
            _gone(rule, found.consent, consent=read(rule, found))
            for found in consents.values()
            if (rule := by_id.get(found.consent.rule_id)) is not None
        )
        servers: dict[UUID | None, ServerAddress] = {
            account.connection_id: account.address
            for tool in offered
            if (account := tool.target.source.account) is not None
        }
        return _Review(
            RoutineRuleConsents(
                items=items,
                total=len(items),
                review_token=_token(intent, items, by_id, servers),
                can_consent=blocked is None,
                consent_blocked_reason=blocked,
                follows_published_agent=trigger.pinned_version_id is None,
                unlisted_accounts=unlisted,
            ),
            servers,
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
        tests = await self._test_connections(trigger)
        for spec in await self._agents_reached(root, trigger.organization_id):
            for tool in _capability_tools(spec):
                tools.setdefault((tool.target, None), tool)
            if trigger.runs_as_creator:
                for tool in _platform_tools(spec):
                    tools.setdefault((tool.target, None), tool)
            for ref, bound in await self.access.accounts(
                owner, spec, as_creator=trigger.runs_as_creator
            ):
                connection = tests.get(bound.id, bound)
                if connection is None:
                    continue
                listed = listed_tools(ref, connection)
                if listed is None:
                    unlisted.add(connection.id)
                    continue
                source = rule_source(connection, stands_in_for=bound)
                for tool in listed:
                    if bound.allowed_tools is not None and tool.name not in bound.allowed_tools:
                        continue
                    target = RuleTarget(source, tool.name)
                    tools.setdefault(
                        (target, connection.id),
                        _Offered(
                            target,
                            tool.name,
                            account=account_name(connection),
                            personal=isinstance(ref, PersonalMcpServerRef),
                        ),
                    )
        return [*tools.values()], len(unlisted)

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
                "server_address": _host(_standing(consent).account),
            },
        )


def _key_of(row: ToolRuleConsent) -> _ConsentKey:
    return row.rule_id, row.tool, row.connection_id


def _host(account: ServerAccount | None) -> str | None:
    return None if account is None else account.address.host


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
        server_address=_host(tool.target.source.account),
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
        server_address=_host(_standing(row).account),
        offered=False,
        consent=consent,
    )


def _token(
    intent: str,
    items: list[RoutineRuledTool],
    rules: Mapping[UUID | None, RuleInForce],
    servers: Mapping[UUID | None, ServerAddress],
) -> str:
    """What the caller was shown: the routine's work, its tools, their servers and the rules
    as written."""
    content = {
        "intent": intent,
        "tools": sorted(
            json.dumps(
                {
                    "rule_id": str(item.rule_id),
                    "rule": rules[item.rule_id].rule.model_dump(mode="json"),
                    "connection_id": str(item.connection_id),
                    "server": (
                        None
                        if (server := servers.get(item.connection_id)) is None
                        else asdict(server)
                    ),
                    "tool": item.tool,
                },
                sort_keys=True,
            )
            for item in items
            if item.offered
        ),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
