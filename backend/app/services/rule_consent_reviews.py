"""An organization's rules over the tools of one piece of work, and the consents given for it.

A routine and a published workflow version may both let a tool that a rule asks about run
without asking. They differ in which tools they have and in who may read the list. How a
rule meets a tool, what the caller is shown, and what a consent takes is the same, and here.
"""

import contextlib
import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import NamedTuple
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import get as capability
from app.agents.capabilities.approval import tool_needs_approval
from app.agents.mcp import approval_needed
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    OrgMcpServerRef,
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
from app.core.permissions import AuthContext
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_tool_rule import ToolRuleConsent
from app.repositories import agent_repo, organization_repo, organization_tool_rule_repo
from app.repositories.organization_tool_rule import ConsentWithServer
from app.schemas.routine_sources import RoutineSourceAccount
from app.schemas.routine_tool_keys import AllowBlockedReason
from app.schemas.tool_rules import (
    RuleConsentCreate,
    RuleConsentRead,
    RuleConsentTarget,
    RuledTool,
)
from app.services.agent_registry import inline_specialists
from app.services.mcp_connection import reviewed_personal_sources, rule_source
from app.services.routine_access import (
    INBOX_FINDING,
    RoutineAccessService,
    account_name,
    allow_blocked,
    listed_tools,
    platform_tool_options,
    routine_effect,
)
from app.services.routine_sources import MAX_DELEGATE_VERSIONS, source_account
from app.services.tool_rules import catalog_hosts, rules_in_force


async def waivers_allowed(db: AsyncSession, organization_id: UUID) -> bool:
    """Whether the organization lets anybody answer an approval in advance."""
    organization = await organization_repo.get_by_id(db, organization_id)
    return organization is not None and organization.chat_may_waive_approvals


def standing(row: ToolRuleConsent) -> StandingConsent:
    """A stored consent, as a call is compared with it."""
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


@dataclass(frozen=True)
class ConsentedWork:
    """The one routine, or the one published workflow version, consents are given for.

    Attributes:
        audited: What names it in an audit entry.
        intent_hash: What a routine did when the consent was given. A workflow version
            never changes, so it has none.
    """

    audited: Mapping[str, str]
    routine_id: UUID | None = None
    workflow_version_id: UUID | None = None
    intent_hash: str | None = None


@dataclass(frozen=True)
class OfferedTool:
    """One tool the work has, and how to name it to a reader.

    Attributes:
        asks: What offers the tool asks a person about it itself, whatever the rules say.
        effect: Whether a call changes something. `None` when nobody knows.
        by_delegate: Another agent than the root one has it.
    """

    target: RuleTarget
    name: str
    account: str | None = None
    personal: bool = False
    asks: bool = False
    effect: bool | None = None
    by_delegate: bool = False

    @property
    def connection_id(self) -> UUID | None:
        account = self.target.source.account
        return None if account is None else account.connection_id


class AgentTools(NamedTuple):
    """The tools an agent and its delegates reach.

    Attributes:
        unlisted: The accounts whose tools nobody knows.
        personal: The person's own accounts among those reached.
    """

    tools: list[OfferedTool]
    unlisted: dict[UUID, ToolSource]
    personal: dict[UUID, RoutineSourceAccount]


async def agent_tools(
    db: AsyncSession,
    owner: AuthContext,
    root: AgentSpec,
    *,
    as_person: bool,
    stand_ins: Mapping[UUID, McpConnection | None] | None = None,
    local: bool = False,
) -> AgentTools:
    """Every tool a run of `root` as `owner` can reach, its delegates' included.

    With what the model provider would run itself: a rule keeps such a tool here. A
    delegate that this deployment cannot read is left out. That does not say that the run
    fails: it loads its delegates only as deep as the agent's `max_depth`.

    Args:
        as_person: The run acts as `owner`: it has their own accounts and the platform's
            tools.
        stand_ins: What the run calls instead of a connection. `None` where the
            replacement is gone, so the run goes without it.
        local: The run works on a person's own computer.

    Raises:
        BadRequestError: This deployment does not have a capability of `root`.
    """
    found: dict[OfferedTool, None] = {}
    unlisted: dict[UUID, ToolSource] = {}
    personal: dict[UUID, RoutineSourceAccount] = {}
    replaced = stand_ins or {}

    for spec in await _agents_reached(db, root, owner.organization_id):
        by_delegate = spec is not root
        try:
            own = own_tools(spec, as_person=as_person, by_delegate=by_delegate, local=local)
        except BadRequestError:
            if by_delegate:
                continue
            raise
        found.update(dict.fromkeys(own))
        accounts = await RoutineAccessService(db).accounts(owner, spec, as_creator=as_person)
        personal.update(_personal(accounts))
        for ref, bound in accounts:
            connection = replaced.get(bound.id, bound)
            if connection is None:
                continue
            source = rule_source(connection, stands_in_for=bound)
            listed = listed_tools(ref, connection)
            if listed is None:
                unlisted[connection.id] = source
                continue
            for item in listed:
                if bound.allowed_tools is not None and item.name not in bound.allowed_tools:
                    continue
                tool = OfferedTool(
                    RuleTarget(source, item.name),
                    item.name,
                    account=account_name(connection),
                    personal=isinstance(ref, PersonalMcpServerRef),
                    asks=approval_needed(
                        ref.approval,
                        read_only=item.read_only,
                        own=ref.tool_approval.get(item.name, "default"),
                    ),
                    effect=not item.read_only,
                    by_delegate=by_delegate,
                )
                found[tool] = None
    return AgentTools([*found], unlisted, personal)


def _personal(
    accounts: Iterable[tuple[OrgMcpServerRef | PersonalMcpServerRef, McpConnection]],
) -> dict[UUID, RoutineSourceAccount]:
    """The person's own accounts, each as a routine's review records it."""
    services: defaultdict[str, dict[UUID, McpConnection]] = defaultdict(dict)
    for ref, connection in accounts:
        if isinstance(ref, PersonalMcpServerRef):
            services[ref.catalog_key][connection.id] = connection
    found: dict[UUID, RoutineSourceAccount] = {}
    for catalog_key, held in services.items():
        for key, identity in reviewed_personal_sources(catalog_key, [*held.values()]).items():
            found[key] = source_account(held[key], identity, personal=True)
    return found


class RuleReview(NamedTuple):
    """What the caller is shown.

    Attributes:
        rows: Each tool a rule covers with where it came from, or `None` for a consent to
            a tool the work does not have now.
        token: Names exactly this list, so that nobody consents to one they did not see.
        blocked: Why the caller may not consent to anything.
        servers: The server of each connection in the list.
    """

    rows: list[tuple[RuledTool, OfferedTool | None]]
    token: str
    blocked: AllowBlockedReason | None
    servers: Mapping[UUID | None, ServerAddress]


class RuleConsentReviews:
    """Shows one person the rules over some work's tools, and gives and revokes consents."""

    def __init__(self, db: AsyncSession, ctx: AuthContext) -> None:
        self.db = db
        self.ctx = ctx

    async def review(
        self,
        offered: Iterable[OfferedTool],
        given: Iterable[ConsentWithServer],
        *,
        state: str,
        intent_hash: str | None = None,
        shows_account: Callable[[OfferedTool], bool] = lambda tool: not tool.personal,
    ) -> RuleReview:
        """The tools a rule covers, each with its consent.

        Args:
            given: Every consent recorded for the work.
            state: What the work is now, so that a change to it makes the token stale.
            intent_hash: What `ConsentedWork.intent_hash` would be now.
        """
        rules = await rules_in_force(self.db, self.ctx.organization_id)
        waivers = await waivers_allowed(self.db, self.ctx.organization_id)
        consents = {_key_of(found.consent): found for found in given}
        first: dict[tuple[RuleTarget, UUID | None], OfferedTool] = {}
        for tool in offered:
            first.setdefault((tool.target, tool.connection_id), tool)
        tools = [*first.values()]

        def read(rule: RuleInForce, found: ConsentWithServer | None) -> RuleConsentRead | None:
            if found is None:
                return None
            row = found.consent
            return RuleConsentRead(
                id=row.id,
                consented_by_user_id=row.consented_by_user_id,
                created_at=row.created_at,
                in_force=(
                    waivers
                    and row.intent_hash == intent_hash
                    and not rule.every_time
                    and _at_its_server(found)
                ),
            )

        rows: list[tuple[RuledTool, OfferedTool | None]] = [
            (
                _ruled(
                    rule,
                    tool,
                    consent=read(
                        rule, consents.pop((rule_id, tool.target.tool, tool.connection_id), None)
                    ),
                    show_account=shows_account(tool),
                ),
                tool,
            )
            for rule in rules
            if (rule_id := rule.rule_id) is not None
            for tool in tools
            if rule.covers(*tool.target)
        ]
        by_id = {rule.rule_id: rule for rule in rules}
        rows.extend(
            (_gone(rule, found.consent, consent=read(rule, found)), None)
            for found in consents.values()
            if (rule := by_id.get(found.consent.rule_id)) is not None
        )
        servers: dict[UUID | None, ServerAddress] = {
            account.connection_id: account.address
            for tool in tools
            if (account := tool.target.source.account) is not None
        }
        return RuleReview(
            rows,
            _token(state, [item for item, _tool in rows], by_id, servers),
            await allow_blocked(self.db, self.ctx),
            servers,
        )

    async def require_consenter(self) -> None:
        """Refuse a caller who may not answer an approval in advance.

        Raises:
            AuthorizationError: They are not a person in the console who decides approvals,
                or the organization lets nobody do it.
        """
        blocked = await allow_blocked(self.db, self.ctx)
        if blocked is not None:
            raise AuthorizationError(
                message=(
                    "Letting a tool run without asking needs 'approvals:decide' and the "
                    "organization's standing consent setting"
                ),
                details={"reason": blocked},
            )

    async def give(
        self,
        work: ConsentedWork,
        review: RuleReview,
        given: Iterable[ConsentWithServer],
        data: RuleConsentCreate,
    ) -> None:
        """Record a consent for each named tool, out of the list as it stands under the lock.

        Raises:
            ConflictError: The list is not the one the caller saw.
            BadRequestError: A tool is not in the list, or its rule asks every time or refuses.
        """
        if data.review_token != review.token:
            raise ConflictError(
                message=(
                    "The organization's rules, what this does or its tools changed. "
                    "Review them again."
                )
            )
        listed = {_target_of(item): item for item, tool in review.rows if tool is not None}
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
        stored = {_key_of(found.consent): found for found in given}
        for target in dict.fromkeys(data.tools):
            before = stored.get((target.rule_id, target.tool, target.connection_id))
            if before is not None:
                if before.consent.intent_hash == work.intent_hash and _at_its_server(before):
                    continue
                await organization_tool_rule_repo.delete_consent(self.db, before.consent)
            await self.record(work, target, review.servers.get(target.connection_id))

    async def record(
        self, work: ConsentedWork, target: RuleConsentTarget, server: ServerAddress | None
    ) -> None:
        """Write down that the caller lets one tool of the work run under one rule.

        Whoever calls this has checked that they may, and that there is none yet.
        """
        consent = await organization_tool_rule_repo.create_consent(
            self.db,
            organization_id=self.ctx.organization_id,
            rule_id=target.rule_id,
            routine_id=work.routine_id,
            workflow_version_id=work.workflow_version_id,
            intent_hash=work.intent_hash,
            tool=target.tool,
            connection_id=target.connection_id,
            server=None if server is None else asdict(server),
            consented_by_user_id=self.ctx.subject_id,
        )
        await self._audit(work, consent, "tool_rule.consent_given")

    async def revoke(
        self, work: ConsentedWork, given: Iterable[ConsentWithServer], consent_id: UUID
    ) -> None:
        """Take a consent back. Work already going asks again within seconds.

        Raises:
            NotFoundError: No such consent was given for this work.
        """
        consent = next((row for row, _url in given if row.id == consent_id), None)
        if consent is None:
            raise NotFoundError(message="Consent not found", details={"consent_id": consent_id})
        await self._audit(work, consent, "tool_rule.consent_revoked")
        await organization_tool_rule_repo.delete_consent(self.db, consent)

    async def _audit(self, work: ConsentedWork, consent: ToolRuleConsent, action: str) -> None:
        await record_audit(
            self.db,
            actor_user_id=self.ctx.subject_id,
            organization_id=self.ctx.organization_id,
            action=action,
            target_type="tool_rule",
            target_id=str(consent.rule_id),
            details={
                "consent_id": str(consent.id),
                **work.audited,
                "tool": consent.tool,
                "connection_id": None
                if consent.connection_id is None
                else str(consent.connection_id),
                "server_address": _host(standing(consent).account),
            },
        )


type _ConsentKey = tuple[UUID, str, UUID | None]


def _key_of(row: ToolRuleConsent) -> _ConsentKey:
    return row.rule_id, row.tool, row.connection_id


def _at_its_server(found: ConsentWithServer) -> bool:
    """Whether the consent's connection still leads to the server it was given for."""
    row, url = found
    return standing(row).is_for(
        None
        if row.connection_id is None or url is None
        else ServerAccount(row.connection_id, server_address(url))
    )


def _host(account: ServerAccount | None) -> str | None:
    return None if account is None else account.address.host


def _target_of(item: RuledTool) -> RuleConsentTarget:
    return RuleConsentTarget(rule_id=item.rule_id, tool=item.tool, connection_id=item.connection_id)


async def _agents_reached(
    db: AsyncSession, root: AgentSpec, organization_id: UUID
) -> list[AgentSpec]:
    """The root agent and every delegate version below it that can be read, each once."""
    reached = [root]
    seen: set[UUID] = set()
    for spec in reached:
        for delegate in spec.served_subagents:
            if delegate.agent_version_id in seen or len(seen) >= MAX_DELEGATE_VERSIONS:
                continue
            seen.add(delegate.agent_version_id)
            version = await agent_repo.get_version(
                db, delegate.agent_version_id, organization_id=organization_id
            )
            if version is None:
                continue
            with contextlib.suppress(ValidationError):
                reached.append(AgentSpec.model_validate(version.spec))
    return reached


def own_tools(
    spec: AgentSpec, *, as_person: bool, by_delegate: bool = False, local: bool = False
) -> list[OfferedTool]:
    """What an agent has without an account: its capabilities' tools and the platform's.

    Args:
        as_person: The run acts as a person, so it has the platform's tools.
        local: The run works on a person's own computer.
    """
    tools = _capability_tools(spec, by_delegate=by_delegate, local=local)
    return [*tools, *_platform_tools(spec, by_delegate=by_delegate)] if as_person else tools


def _capability_tools(spec: AgentSpec, *, by_delegate: bool, local: bool) -> list[OfferedTool]:
    bindings: Iterable[tuple[CapabilityBindingSpec, bool]] = (
        *((binding, by_delegate) for binding in spec.capabilities),
        *(
            (binding, True)
            for specialist in inline_specialists(spec)
            for binding in specialist.capabilities
        ),
    )
    return [
        OfferedTool(
            RuleTarget(ToolSource("capability", capability_id=binding.id), tool.id),
            tool.name,
            asks=tool_needs_approval(tool=tool, binding=binding),
            effect=routine_effect(definition, tool, local=local),
            by_delegate=delegated,
        )
        for binding, delegated in bindings
        if binding.enabled
        for definition in (capability(binding.id),)
        for tool in definition.effective_tools(binding.tool_overrides)
    ]


def _platform_tools(spec: AgentSpec, *, by_delegate: bool) -> list[OfferedTool]:
    ref = next((ref for ref in spec.mcp_servers if isinstance(ref, PlatformMcpServerRef)), None)
    if ref is None:
        return []
    # Imported here: the platform's tools load the agent runtime.
    from app.services.platform_mcp import agent_platform_tool_catalog

    asking = {
        option.tool_id
        for option in platform_tool_options(spec, as_creator=True)
        if option.agent == "ask"
    }
    return [
        OfferedTool(
            RuleTarget(ToolSource("platform"), tool.name),
            tool.name,
            asks=tool.name in asking,
            effect=tool.writes and tool.name != INBOX_FINDING,
            by_delegate=by_delegate,
        )
        for tool in agent_platform_tool_catalog()
        if ref.allowed_tools is None or tool.name in ref.allowed_tools
    ]


def _ruled(
    rule: RuleInForce,
    tool: OfferedTool,
    *,
    consent: RuleConsentRead | None,
    show_account: bool,
) -> RuledTool:
    assert rule.rule_id is not None
    return RuledTool(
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


def _gone(rule: RuleInForce, row: ToolRuleConsent, *, consent: RuleConsentRead | None) -> RuledTool:
    """A consent to a tool the work does not have now, listed so that it can be taken back."""
    selector = rule.rule.tool
    return RuledTool(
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
        server_address=_host(standing(row).account),
        offered=False,
        consent=consent,
    )


def _token(
    state: str,
    items: list[RuledTool],
    rules: Mapping[UUID | None, RuleInForce],
    servers: Mapping[UUID | None, ServerAddress],
) -> str:
    """What the caller was shown: the work, its tools, their servers and the rules as written."""
    content = {
        "state": state,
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
