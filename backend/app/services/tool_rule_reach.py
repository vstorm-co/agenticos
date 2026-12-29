"""What a tool rule would change on the day it is saved, and the save itself.

A rule that asks stops every routine and workflow that used its tool with nobody asked.
So whoever writes one is first shown those, and the save consents to the ones they keep.
The people behind the others are told.

What runs with nobody asked is worked out with the functions that a run uses. It has to
be right rather than close: a consent stands in for the creator's **Run freely**, so one
given to a routine that asks today would let its calls run.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Literal, NamedTuple
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.organization_rules import RuleBook
from app.agents.spec import (
    AgentSpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.agents.tool_rules import RuleInForce, RuleTarget, ToolSource
from app.core.exceptions import BadRequestError, ConflictError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent
from app.db.models.workflow import Workflow
from app.repositories import (
    agent_repo,
    agent_trigger_repo,
    member_repo,
    organization_tool_rule_repo,
)
from app.repositories import workflow as workflow_repo
from app.repositories.organization_tool_rule import ConsentWithServer
from app.schemas.routine_sources import RoutineSourcePolicy
from app.schemas.routine_tool_keys import (
    RoutineCapabilityToolKey,
    RoutineMcpToolKey,
    RoutinePlatformToolKey,
    RoutineToolKey,
    RoutineToolSettingValue,
)
from app.schemas.tool_rules import (
    MAX_REACHED,
    KeptWork,
    NotSuggestedReason,
    OrganizationToolRuleSpec,
    ReachedTool,
    ReachedWork,
    RuleConsentTarget,
    ToolRuleChange,
    ToolRuleCreate,
    ToolRulePreview,
    ToolRuleRead,
    ToolRuleUpdate,
)
from app.services.access import AGENT, WORKFLOW, visible_resource_ids
from app.services.authz import PrincipalService
from app.services.notifications import NotificationService
from app.services.routine_access import (
    allow_blocked,
    allow_holds,
    chose_to_ask,
    decide_call,
    listed_tools,
    settings_of,
)
from app.services.routine_sources import RoutineSourcesRequired, read_policy, routine_intent
from app.services.rule_consent_reviews import (
    AgentTools,
    ConsentedWork,
    OfferedTool,
    RuleConsentReviews,
    own_tools,
    waivers_allowed,
)
from app.services.tool_rule_consents import (
    RoutineRuleConsentService,
    given_for_routine,
    routine_work,
    with_consents,
)
from app.services.tool_rules import (
    BoundServers,
    ToolRuleService,
    bound_servers,
    rules_in_force,
)
from app.services.workflow_rule_consents import WorkflowRuleConsentService, version_work
from app.workflows.graph.model import WorkflowGraph

type _Kind = Literal["routine", "workflow"]

type _Alone = Literal["runs", "asks", "holds"]
"""What the work does with a tool by itself, before any rule of the organization.

`runs`: with nobody asked. `asks`: because nobody let it run, which a consent does.
`holds`: it is off, or it asks for a reason that no consent answers.
"""


class _Work(NamedTuple):
    """A routine or a published workflow version, with what it does today.

    Attributes:
        title: Its name, or its agent's for a routine nobody named.
        state: What it is now, so that a change to it makes its token stale.
        made_by: A routine's creator, a version's publisher.
        book: The rules in force, with the consents given for it.
        shown: Whether the caller may open it.
    """

    kind: _Kind
    id: UUID
    name: str | None
    title: str
    state: str
    made_by: UUID | None
    tools: Sequence[tuple[OfferedTool, _Alone]]
    consented: ConsentedWork
    book: RuleBook
    shown: bool
    follows_published_agent: bool
    agent: Agent | None = None
    workflow: Workflow | None = None

    @property
    def answerable(self) -> list[UUID]:
        """Who is told that it stops: the first of these who is still a member."""
        owner = None if self.workflow is None else self.workflow.owner_user_id
        return [person for person in (self.made_by, owner) if person is not None]


@dataclass(frozen=True)
class _Reached:
    """Work the rule would change, with the tools it uses today with nobody asked."""

    work: _Work
    tools: Sequence[OfferedTool]
    reason: NotSuggestedReason | None
    token: str


class _Everything(NamedTuple):
    """Everything in the organization that the rule would change."""

    reached: list[_Reached]
    unlisted: set[UUID]

    @property
    def shown(self) -> list[_Reached]:
        return [one for one in self.reached if one.work.shown]


class ToolRuleReachService:
    """Shows what a rule would change, and saves it with the consents that keep work going."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.rules = ToolRuleService(db)

    async def preview_new(
        self, ctx: AuthContext, rule: OrganizationToolRuleSpec
    ) -> ToolRulePreview:
        """What a new rule would change. Refused for the reasons its save would be."""
        return await self._preview(ctx, await self.rules.created(ctx, rule))

    async def preview_change(
        self, ctx: AuthContext, rule_id: UUID, data: ToolRuleChange
    ) -> ToolRulePreview:
        """What a change to a rule would change. Refused for the reasons its save would be."""
        rule, _changes = await self.rules.changed(ctx, rule_id, data)
        return await self._preview(ctx, rule)

    async def create(self, ctx: AuthContext, data: ToolRuleCreate) -> ToolRuleRead:
        """Write a rule, and consent to the work that goes on.

        Raises:
            BadRequestError: The rule names nothing here, or accepts no consent.
            AuthorizationError: The caller may not consent to anything.
            ConflictError: Something they keep is not what they were shown.
        """
        spec = data.rule()
        await self._lock(ctx, data.keep)
        rule = await self.rules.created(ctx, spec)
        everything = await self._everything(ctx, rule)
        kept = await self._kept(ctx, rule, everything, data.keep)
        written = await self.rules.create(ctx, spec)
        await self._settle(ctx, written, everything, kept)
        return written

    async def update(self, ctx: AuthContext, rule_id: UUID, data: ToolRuleUpdate) -> ToolRuleRead:
        """Change a rule, and consent to the work that goes on.

        Raises:
            NotFoundError: The organization has no such rule.
            BadRequestError: The rule names nothing here, or accepts no consent.
            AuthorizationError: The caller may not consent to anything.
            ConflictError: Something they keep is not what they were shown.
        """
        await self._lock(ctx, data.keep)
        rule, changes = await self.rules.changed(ctx, rule_id, data)
        if not changes and data.keep is None:
            return await self.rules.update(ctx, rule_id, data)
        everything = await self._everything(ctx, rule)
        kept = await self._kept(ctx, rule, everything, data.keep)
        written = await self.rules.update(ctx, rule_id, data)
        await self._settle(ctx, written, everything, kept)
        return written

    async def _lock(self, ctx: AuthContext, keep: Sequence[KeptWork] | None) -> None:
        """Hold what the save reads: the routines first, as a consent to one tool does."""
        routines = [one.id for one in keep or () if one.kind == "routine"]
        if routines:
            await agent_trigger_repo.keep_existing(
                self.db, routines, organization_id=ctx.organization_id
            )
        await organization_tool_rule_repo.lock_for_org(self.db, ctx.organization_id)

    async def _kept(
        self,
        ctx: AuthContext,
        rule: RuleInForce,
        everything: _Everything,
        keep: Sequence[KeptWork] | None,
    ) -> list[_Reached]:
        """What the caller keeps, as they were shown it."""
        if not keep:
            return []
        if not _accepts_consents(rule):
            raise refused_field(
                "keep", "A rule that refuses, or asks every time, lets nothing run without asking."
            )
        await RuleConsentReviews(self.db, ctx).require_consenter()
        listed = {(one.work.kind, one.work.id): one for one in everything.shown[:MAX_REACHED]}
        kept: list[_Reached] = []
        changed: list[KeptWork] = []
        for item in dict.fromkeys(keep):
            one = listed.get((item.kind, item.id))
            if one is None or one.token != item.token:
                changed.append(item)
            else:
                kept.append(one)
        if changed:
            raise ConflictError(
                message="Some of what you keep has changed since you saw it. Look at it again.",
                details={"items": [{"kind": one.kind, "id": str(one.id)} for one in changed]},
            )
        return kept

    async def _settle(
        self,
        ctx: AuthContext,
        rule: ToolRuleRead,
        everything: _Everything,
        kept: Sequence[_Reached],
    ) -> None:
        """Consent to what goes on, and tell the people behind the rest."""
        reviews = RuleConsentReviews(self.db, ctx)
        for one in kept:
            for tool in one.tools:
                account = tool.target.source.account
                await reviews.record(
                    one.work.consented,
                    RuleConsentTarget(
                        rule_id=rule.id, tool=tool.target.tool, connection_id=tool.connection_id
                    ),
                    None if account is None else account.address,
                )
        goes_on = {one.token for one in kept}
        stopped = [one.work for one in everything.reached if one.token not in goes_on]
        members = await member_repo.list_member_ids_for(
            self.db,
            organization_id=ctx.organization_id,
            user_ids=[person for work in stopped for person in work.answerable],
        )
        told: defaultdict[UUID, list[_Work]] = defaultdict(list)
        for work in stopped:
            person = next((person for person in work.answerable if person in members), None)
            if person is not None and person != ctx.subject_id:
                told[person].append(work)
        notifications = NotificationService(self.db)
        for person, theirs in told.items():
            await notifications.tool_rule_applied(
                organization_id=ctx.organization_id,
                rule_id=rule.id,
                decision=rule.decision,
                recipient=person,
                names=[work.title for work in theirs],
                path="/routines"
                if any(work.kind == "routine" for work in theirs)
                else "/workflows",
            )

    async def _preview(self, ctx: AuthContext, rule: RuleInForce) -> ToolRulePreview:
        everything = await self._everything(ctx, rule)
        shown = everything.shown
        blocked = await allow_blocked(self.db, ctx)
        return ToolRulePreview(
            agents=await self._agents(ctx, rule),
            items=[_item(ctx, one) for one in shown[:MAX_REACHED]],
            total=len(shown),
            not_listed=max(0, len(shown) - MAX_REACHED),
            hidden=len(everything.reached) - len(shown),
            unlisted_accounts=len(everything.unlisted),
            can_consent=blocked is None and _accepts_consents(rule),
            consent_blocked_reason=blocked,
        )

    async def _everything(self, ctx: AuthContext, rule: RuleInForce) -> _Everything:
        in_force = await rules_in_force(self.db, ctx.organization_id)
        given = await organization_tool_rule_repo.consents_for_org(self.db, ctx.organization_id)
        if not await waivers_allowed(self.db, ctx.organization_id):
            given = []
        unlisted: dict[UUID, ToolSource] = {}
        work = [
            *await self._routines(ctx, in_force, given, unlisted),
            *await self._workflows(ctx, in_force, given, unlisted),
        ]
        return _Everything(
            [found for one in work if (found := _reach(rule, one)) is not None],
            {account for account, source in unlisted.items() if rule.tools_at(source)},
        )

    async def _routines(
        self,
        ctx: AuthContext,
        in_force: Sequence[RuleInForce],
        given: Sequence[ConsentWithServer],
        unlisted: dict[UUID, ToolSource],
    ) -> list[_Work]:
        """The routines that fire, with their tools. Many of one agent cost one reading."""
        rows = await agent_trigger_repo.list_active(self.db, organization_id=ctx.organization_id)
        visible = {
            trigger.id
            for trigger in await agent_trigger_repo.list_visible_by_ids(
                self.db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                view_scope=PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW),
                shared_ids=await visible_resource_ids(
                    self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_VIEW
                )
                or [],
                trigger_ids=[trigger.id for trigger, _agent in rows],
            )
        }
        consents: defaultdict[UUID | None, list[ConsentWithServer]] = defaultdict(list)
        for found in given:
            consents[found.consent.routine_id].append(found)
        service = RoutineRuleConsentService(self.db)
        read: dict[tuple[object, ...], AgentTools] = {}
        may_allow: dict[UUID, bool] = {}
        routines: list[_Work] = []
        for trigger, agent in rows:
            creator = trigger.created_by_user_id
            assert creator is not None
            try:
                policy = read_policy(trigger.approved_sources)
            except RoutineSourcesRequired:
                # It does nothing until its creator reviews what it may reach.
                continue
            settings = settings_of(policy)
            # What `tools_of` reads of a routine.
            same = (
                creator,
                trigger.agent_id,
                trigger.pinned_version_id,
                trigger.environment_id,
                trigger.runs_as_creator,
                trigger.local_target is not None,
            )
            if same not in read:
                read[same] = await service.tools_of(trigger)
            if creator not in may_allow:
                may_allow[creator] = await allow_holds(
                    self.db, organization_id=ctx.organization_id, user_id=creator
                )
            tools = read[same]
            unlisted.update(tools.unlisted)
            routines.append(
                _Work(
                    "routine",
                    trigger.id,
                    trigger.name,
                    title=trigger.name or agent.name,
                    state=routine_intent(trigger),
                    made_by=creator,
                    consented=routine_work(trigger),
                    tools=[
                        (tool, _alone(tool, policy, settings, can_allow=may_allow[creator]))
                        for tool in tools.tools
                    ],
                    book=with_consents(in_force, given_for_routine(trigger, consents[trigger.id])),
                    shown=trigger.id in visible,
                    follows_published_agent=trigger.pinned_version_id is None,
                    agent=agent,
                )
            )
        return routines

    async def _workflows(
        self,
        ctx: AuthContext,
        in_force: Sequence[RuleInForce],
        given: Sequence[ConsentWithServer],
        unlisted: dict[UUID, ToolSource],
    ) -> list[_Work]:
        """The workflows that can start, each as its published version."""
        rows = await workflow_repo.list_runnable_versions(
            self.db, organization_id=ctx.organization_id
        )
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=WORKFLOW, perm=Perm.WORKFLOWS_VIEW
        )
        visible, _total = await workflow_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=PrincipalService.scope_for(ctx, Perm.WORKFLOWS_VIEW),
            shared_ids=shared or [],
            only_ids=[workflow.id for workflow, _version in rows],
            skip=0,
            limit=len(rows),
        )
        shown = {workflow.id for workflow in visible}
        service = WorkflowRuleConsentService(self.db)
        found: list[_Work] = []
        for workflow, version in sorted(rows, key=lambda row: (row[0].name, str(row[0].id))):
            try:
                tools = await service.tools_of(
                    ctx,
                    WorkflowGraph.model_validate(version.graph),
                    publisher_id=version.published_by_user_id,
                )
            except BadRequestError, ValidationError:
                # It has a step or an agent that this deployment cannot read, so it cannot run.
                continue
            unlisted.update(tools.unlisted)
            found.append(
                _Work(
                    "workflow",
                    version.id,
                    workflow.name,
                    title=workflow.name,
                    state=str(version.id),
                    made_by=version.published_by_user_id,
                    consented=version_work(version),
                    tools=[(tool, "holds" if tool.asks else "runs") for tool in tools.offered],
                    book=with_consents(
                        in_force,
                        [one for one in given if one.consent.workflow_version_id == version.id],
                    ),
                    shown=workflow.id in shown,
                    follows_published_agent=tools.follows_published_agent,
                    workflow=workflow,
                )
            )
        return found

    async def _agents(self, ctx: AuthContext, rule: RuleInForce) -> int:
        """How many published agents have a tool of the rule themselves."""
        specs = []
        for stored in await agent_repo.list_current_specs(
            self.db, organization_id=ctx.organization_id
        ):
            try:
                specs.append(AgentSpec.model_validate(stored))
            except ValidationError:
                # This deployment cannot read it, so it cannot run.
                continue
        servers = await bound_servers(self.db, ctx.organization_id, specs)
        return sum(_has_a_tool(spec, rule, servers) for spec in specs)


def _accepts_consents(rule: RuleInForce) -> bool:
    return rule.rule.decision == "ask" and not rule.every_time


def _has_a_tool(spec: AgentSpec, rule: RuleInForce, servers: BoundServers) -> bool:
    try:
        own = own_tools(spec, as_person=True)
    except BadRequestError:
        # A capability it had is gone, so it cannot run.
        return False
    return any(rule.covers(*tool.target) for tool in own) or any(
        _reaches(ref, rule, servers)
        for ref in spec.mcp_servers
        if not isinstance(ref, PlatformMcpServerRef)
    )


def _reaches(
    ref: OrgMcpServerRef | PersonalMcpServerRef, rule: RuleInForce, servers: BoundServers
) -> bool:
    """Whether a run may call a tool of the rule through one binding.

    Where nobody knows the server's tools, that is a yes: nothing says it may not.
    """
    source = servers.source(ref)
    known = ref.allowed_tools
    if isinstance(ref, OrgMcpServerRef):
        connection = servers.connections.get(ref.connection_id)
        if connection is None or not connection.is_enabled:
            return False
        listed = listed_tools(ref, connection)
        known = known if listed is None else [tool.name for tool in listed]
    if known is None:
        return bool(rule.tools_at(source))
    return any(rule.covers(source, tool) for tool in known)


def _alone(
    tool: OfferedTool,
    policy: RoutineSourcePolicy,
    settings: Mapping[RoutineToolKey, RoutineToolSettingValue],
    *,
    can_allow: bool,
) -> _Alone:
    """What a routine does with a tool by itself: the decision its run makes, made here."""
    if tool.asks:
        return "holds"
    root = not tool.by_delegate
    key = _setting_key(tool)
    setting = None if key is None else settings.get(key)
    outcome = decide_call(
        policy, effect=tool.effect, setting=setting, root=root, can_allow=can_allow
    )
    if outcome in ("run", "consent"):
        return "runs"
    if outcome == "off" or chose_to_ask(policy, setting=setting, root=root, can_allow=can_allow):
        return "holds"
    return "asks"


def _setting_key(tool: OfferedTool) -> RoutineToolKey | None:
    """What a review names the tool. It names no capability's tool of a delegate."""
    source, tool_id = tool.target
    if source.capability_id is not None:
        return (
            None
            if tool.by_delegate
            else RoutineCapabilityToolKey(capability_id=source.capability_id, tool_id=tool_id)
        )
    if tool.connection_id is not None:
        return RoutineMcpToolKey(connection_id=tool.connection_id, tool_id=tool_id)
    return RoutinePlatformToolKey(kind="platform", tool_id=tool_id)


def _reach(rule: RuleInForce, work: _Work) -> _Reached | None:
    """What a rule would change in some work, or `None` where nothing runs unasked today."""
    # One consent covers every way the work reaches a tool through the same account.
    ways: defaultdict[tuple[str, UUID | None], list[tuple[OfferedTool, _Alone]]]
    ways = defaultdict(list)
    for tool, alone in work.tools:
        if alone != "holds" and rule.covers(*tool.target):
            ways[tool.target.tool, tool.connection_id].append((tool, alone))
    tools: list[OfferedTool] = []
    reasons: set[NotSuggestedReason] = set()
    for found in ways.values():
        running: list[OfferedTool] = []
        loosened: set[NotSuggestedReason] = set()
        for tool, alone in found:
            today = _today(rule, tool.target, work.book)
            if today.stopped:
                continue
            loosened |= today.loosened
            if alone == "runs" or today.released is not None:
                running.append(tool)
            if alone == "asks" and today.released != "always":
                loosened.add("some_calls_ask_today")
        if running:
            tools.append(running[0])
            reasons |= loosened
    if not tools:
        return None
    reason: NotSuggestedReason | None = (
        "some_calls_are_refused_today"
        if "some_calls_are_refused_today" in reasons
        else next(iter(reasons), None)
    )
    return _Reached(work, tools, reason, _token(rule, work, tools, reason))


class _Today(NamedTuple):
    """What the rules in force do with one tool in some work.

    Attributes:
        stopped: Every call is refused, or asks.
        released: Which calls a consent lets run where the routine would have asked.
        loosened: What the rule being written does to some calls now, and a consent to it
            would no longer do.
    """

    stopped: bool
    released: Literal["always", "sometimes"] | None
    loosened: set[NotSuggestedReason]


def _today(rule: RuleInForce, target: RuleTarget, book: RuleBook) -> _Today:
    stopped = False
    released: Literal["always", "sometimes"] | None = None
    loosened: set[NotSuggestedReason] = set()
    for held in book.rules:
        if not held.covers(*target):
            continue
        asks = held.rule.decision == "ask"
        if asks and book.consent_to(held, target) is not None:
            whole = released == "always" or not held.rule.when
            released = "always" if whole else "sometimes"
        elif not held.rule.when:
            stopped = True
        elif held.rule_id == rule.rule_id:
            loosened.add("some_calls_ask_today" if asks else "some_calls_are_refused_today")
    return _Today(stopped, released, loosened)


def _token(
    rule: RuleInForce,
    work: _Work,
    tools: Sequence[OfferedTool],
    reason: NotSuggestedReason | None,
) -> str:
    """Names one item as it is shown: the rule, the work, its tools and their servers."""
    content = {
        "rule_id": str(rule.rule_id),
        "rule": rule.rule.model_dump(mode="json"),
        "every_time": rule.every_time,
        "kind": work.kind,
        "id": str(work.id),
        "state": work.state,
        "reason": reason,
        "tools": sorted(
            json.dumps(
                {
                    "source": tool.target.source.kind,
                    "capability_id": tool.target.source.capability_id,
                    "connection_id": str(tool.connection_id),
                    "server": None
                    if (account := tool.target.source.account) is None
                    else asdict(account.address),
                    "tool": tool.target.tool,
                },
                sort_keys=True,
            )
            for tool in tools
        ),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def _item(ctx: AuthContext, reached: _Reached) -> ReachedWork:
    work = reached.work
    own = work.made_by == ctx.subject_id
    return ReachedWork(
        kind=work.kind,
        id=work.id,
        name=work.name,
        agent_id=None if work.agent is None else work.agent.id,
        agent_name=None if work.agent is None else work.agent.name,
        workflow_id=None if work.workflow is None else work.workflow.id,
        token=reached.token,
        suggested=reached.reason is None,
        not_suggested_reason=reached.reason,
        follows_published_agent=work.follows_published_agent,
        tools=[
            ReachedTool(
                name=tool.name,
                account_name=tool.account if own or not tool.personal else None,
                server_address=None
                if (account := tool.target.source.account) is None
                else account.address.host,
            )
            for tool in reached.tools
        ],
    )
