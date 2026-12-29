"""Standing consents to an organization's tool rules, given for one routine.

A consent is the only way a call the organization asks about runs with nobody there. So
what counts here is who may give one, that it is for what they were shown and nothing
wider, and that everything it was given for ends it.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import load_builtins
from app.agents.capabilities._registry import ToolOverride
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
    SubagentRef,
)
from app.agents.tool_rules import RuleTarget, ServerAccount, ToolSource, server_address
from app.core.audit import set_impersonator
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_environment import (
    AgentEnvironment,
    AgentEnvironmentConnection,
    ConnectionKind,
)
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_tool_rule import ToolRuleConsent
from app.db.models.user import User
from app.schemas.mcp_connection import McpConnectionUpdate, OrgMcpConnectionUpdate
from app.schemas.routine_access import RoutineAccessUpdate
from app.schemas.routine_sources import RoutineSourcePolicy
from app.schemas.tool_rules import (
    OrganizationToolRuleSpec,
    RoutineRuleConsents,
    RuleConsentCreate,
    RuledTool,
    ToolRuleUpdate,
)
from app.services import mcp_connection as mcp_connection_module
from app.services import tool_rule_consents
from app.services.agent_trigger import AgentTriggerService
from app.services.mcp_connection import McpConnectionService, rule_source
from app.services.routine_sources import RoutineSourceService, read_policy
from app.services.tool_rule_consents import RoutineRuleConsentService, read_rules, rules_now
from app.services.tool_rules import ToolRuleService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


@pytest.fixture(autouse=True)
def _any_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # The address check resolves the host; these servers are never called.
    async def checked(url: str, **_kwargs: object) -> str:
        return url

    monkeypatch.setattr(mcp_connection_module, "validate_mcp_url", checked)


SEND = {"name": "send", "description": "Send"}


@dataclass
class World:
    db: AsyncSession
    ctx: AuthContext
    org: Organization
    agent: Agent
    trigger: AgentTrigger
    mail: McpConnection

    async def rule(self, tool: dict[str, Any] | None = None, **fields: Any) -> uuid.UUID:
        about = tool or {"source": "mcp", "connection_id": self.mail.id, "tool": "send"}
        rule = await ToolRuleService(self.db).create(
            self.ctx,
            OrganizationToolRuleSpec.model_validate({"decision": "ask", "tool": about, **fields}),
        )
        return rule.id

    async def review(self, ctx: AuthContext | None = None) -> RoutineRuleConsents:
        return await RoutineRuleConsentService(self.db).review(
            ctx or self.ctx, self.agent.id, self.trigger.id
        )

    async def give(
        self, *tools: RuledTool, ctx: AuthContext | None = None, token: str | None = None
    ) -> RoutineRuleConsents:
        review = await self.review(ctx)
        return await RoutineRuleConsentService(self.db).give(
            ctx or self.ctx,
            self.agent.id,
            self.trigger.id,
            RuleConsentCreate.model_validate(
                {
                    "review_token": token or review.review_token,
                    "tools": [
                        {
                            "rule_id": item.rule_id,
                            "tool": item.tool,
                            "connection_id": item.connection_id,
                        }
                        for item in tools or review.items
                    ],
                }
            ),
        )

    async def released(self, tool: str = "send", *, source: ToolSource | None = None) -> bool:
        """Whether a run of the routine would call the tool without asking."""
        book = await rules_now(self.db, self.org.id, trigger_id=self.trigger.id)
        target = RuleTarget(source or rule_source(self.mail), tool)
        ruling = book.ruling(target, {}, parameters=None)
        assert ruling is not None
        return ruling.consent is not None

    async def change(self, **fields: Any) -> None:
        """Change the connection as whoever manages it would, and list its tools again."""
        await McpConnectionService(self.db).update_for_org(
            self.ctx, connection_id=self.mail.id, data=OrgMcpConnectionUpdate(**fields)
        )
        self.mail.last_tools = [SEND]
        await self.db.flush()

    async def own_account(self, **fields: Any) -> McpConnection:
        """An account of the creator's own on GitHub, which the routine's agent uses."""
        account = _connection(
            **{
                "scope": "user",
                "user_id": self.ctx.user_id,
                "name": "GitHub",
                "catalog_key": "github",
                "url": "https://github.example/mcp",
                "last_tools": [SEND],
                **fields,
            }
        )
        self.db.add(account)
        self.trigger.runs_as_creator = True
        await self.publish(
            mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="github")]
        )
        return account

    async def reviewed(self, mode: str = "reviewed") -> None:
        """Have the creator review what the routine may reach, as it is now."""
        self.org.routines_may_trust_agent = True
        await self.db.flush()
        triggers = AgentTriggerService(self.db)
        at = (self.ctx, self.agent.id, self.trigger.id)
        token = (await triggers.access(*at)).review_token
        await triggers.set_access(
            *at,
            RoutineAccessUpdate.model_validate({"review_token": token, "mode": mode, "tools": []}),
        )

    async def admitted(self) -> RoutineSourcePolicy:
        """What a run of the routine that starts now may reach."""
        reviewed = read_policy(self.trigger.approved_sources).id
        return await RoutineSourceService(self.db).require_current(
            self.ctx, self.trigger, expected_id=reviewed
        )

    async def publish(self, **spec: Any) -> AgentVersion:
        version = AgentVersion(
            agent_id=self.agent.id,
            organization_id=self.org.id,
            version=await self.db.scalar(
                select(AgentVersion.version)
                .where(AgentVersion.agent_id == self.agent.id)
                .order_by(AgentVersion.version.desc())
            )
            + 1,
            spec=AgentSpec(name="Reporter", **spec).model_dump(mode="json"),
        )
        self.db.add(version)
        await self.db.flush()
        self.agent.current_version_id = version.id
        await self.db.flush()
        return version

    async def helper(self, **spec: Any) -> SubagentRef:
        """A published agent to delegate to."""
        agent = Agent(
            organization_id=self.org.id,
            owner_user_id=self.ctx.user_id,
            name="Helper",
            slug=f"helper-{uuid.uuid4().hex[:8]}",
            status="published",
        )
        self.db.add(agent)
        await self.db.flush()
        version = AgentVersion(
            agent_id=agent.id,
            organization_id=self.org.id,
            version=1,
            spec=AgentSpec(name="Helper", **spec).model_dump(mode="json"),
        )
        self.db.add(version)
        await self.db.flush()
        return SubagentRef(agent_id=agent.id, agent_version_id=version.id)

    async def member(self, *permissions: Perm) -> AuthContext:
        """Somebody else in the organization, who may see its agents and hold these."""
        user = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        self.db.add(user)
        await self.db.flush()
        return AuthContext(
            user_id=user.id,
            organization_id=self.org.id,
            role=CUSTOM_ROLE,
            role_perms=dict.fromkeys((Perm.AGENTS_VIEW, *permissions), Scope.ALL),
        )


def _connection(**fields: Any) -> McpConnection:
    values: dict[str, Any] = {
        "scope": "org",
        "purpose": "mcp",
        "name": "mail",
        "url": "https://mail.example/mcp",
        "is_enabled": True,
        "last_tools": [
            {"name": "send", "description": "Send"},
            {"name": "read", "description": "Read", "read_only": True},
        ],
    }
    return McpConnection(**values | fields)


@pytest.fixture
async def world(db: AsyncSession) -> World:
    owner = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
    db.add(owner)
    await db.flush()
    org = Organization(
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
        chat_may_waive_approvals=True,
    )
    db.add(org)
    await db.flush()
    mail = _connection(organization_id=org.id)
    agent = Agent(
        organization_id=org.id,
        owner_user_id=owner.id,
        name="Reporter",
        slug=f"reporter-{uuid.uuid4().hex[:8]}",
        status="published",
    )
    db.add_all([OrganizationMember(organization_id=org.id, user_id=owner.id, role="owner")])
    db.add_all([mail, agent])
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id,
        organization_id=org.id,
        version=1,
        spec=AgentSpec(
            name="Reporter", mcp_servers=[OrgMcpServerRef(connection_id=mail.id)]
        ).model_dump(mode="json"),
    )
    trigger = AgentTrigger(
        organization_id=org.id,
        agent_id=agent.id,
        created_by_user_id=owner.id,
        prompt="Send the report",
        interval_seconds=3600,
        next_fire_at=datetime.now(UTC),
    )
    db.add_all([version, trigger])
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    ctx = AuthContext(user_id=owner.id, organization_id=org.id, role="owner")
    return World(db, ctx, org, agent, trigger, mail)


async def _audited(db: AsyncSession, action: str) -> list[dict[str, Any]]:
    rows = await db.scalars(select(AppAdminAuditLog).where(AppAdminAuditLog.action == action))
    return [row.details for row in rows]


class TestWhatTheListShows:
    async def test_only_the_tools_a_rule_covers(self, world: World) -> None:
        rule_id = await world.rule()

        review = await world.review()

        [item] = review.items
        assert (item.rule_id, item.tool, item.connection_id) == (rule_id, "send", world.mail.id)
        assert (item.source, item.name, item.account_name) == ("mcp", "send", "mail")
        assert (item.decision, item.every_time, item.conditional) == ("ask", False, False)
        assert item.offered and item.consent is None
        assert review.can_consent and review.follows_published_agent
        assert (review.total, review.unlisted_accounts) == (1, 0)

    async def test_a_rule_that_reads_the_arguments_says_so_and_no_more(self, world: World) -> None:
        await world.rule(
            when=[{"arguments": ["to"], "test": "emails_outside", "values": ["acme.com"]}]
        )

        [item] = (await world.review()).items

        assert item.conditional
        assert "acme.com" not in item.model_dump_json()

    async def test_a_capabilitys_tool_has_its_stable_id_and_the_name_the_agent_uses(
        self, world: World
    ) -> None:
        await world.publish(
            capabilities=[
                CapabilityBindingSpec(
                    id="web_research",
                    config={"method": "native"},
                    tool_overrides={"web_search": ToolOverride(name="look_up")},
                ),
                CapabilityBindingSpec(id="sandbox", enabled=False),
            ]
        )
        await world.rule({"source": "capability", "capability_id": "web_research", "tool": None})
        await world.rule({"source": "capability", "capability_id": "sandbox", "tool": None})

        shown = {
            (item.capability_id, item.tool, item.name) for item in (await world.review()).items
        }

        # The provider runs this one itself until a rule covers it.
        assert ("web_research", "web_search", "look_up") in shown
        assert {capability for capability, _, _ in shown} == {"web_research"}

    async def test_delegates_and_specialists_are_part_of_the_routine(self, world: World) -> None:
        ref = await world.helper(mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id)])
        gone = SubagentRef(agent_id=uuid.uuid4(), agent_version_id=uuid.uuid4())
        specialist = {
            "name": "searcher",
            "description": "Searches",
            "instructions": "Search.",
            "capabilities": [{"id": "web_research"}],
        }
        await world.publish(
            capabilities=[CapabilityBindingSpec(id="subagents", config={"inline": [specialist]})],
            subagents=[ref, gone],
        )
        await world.rule()
        await world.rule(
            {"source": "capability", "capability_id": "web_research", "tool": "web_search"}
        )

        assert {item.tool for item in (await world.review()).items} == {"send", "web_search"}

    async def test_a_delegate_two_others_share_is_listed_once(self, world: World) -> None:
        mailer = await world.helper(mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id)])
        delegating: dict[str, Any] = {
            "capabilities": [CapabilityBindingSpec(id="subagents")],
            "subagents": [mailer],
        }
        between = [await world.helper(**delegating), await world.helper(**delegating)]
        await world.publish(**delegating | {"subagents": between})
        await world.rule()

        assert (await world.review()).total == 1

    async def test_platform_tools_count_when_the_routine_runs_as_its_creator(
        self, world: World
    ) -> None:
        await world.publish(
            mcp_servers=[PlatformMcpServerRef(account="platform", allowed_tools=["list_projects"])]
        )
        await world.rule({"source": "platform", "tool": "list_projects"})
        assert (await world.review()).items == []

        world.trigger.runs_as_creator = True
        await world.db.flush()

        [item] = (await world.review()).items
        assert (item.source, item.tool, item.connection_id) == ("platform", "list_projects", None)

    async def test_somebody_elses_personal_account_is_not_named(self, world: World) -> None:
        await world.own_account(label="jan@acme.com")
        await world.reviewed()
        await world.rule({"source": "mcp", "catalog_key": "github", "tool": "send"})

        [mine] = (await world.review()).items
        [theirs] = (await world.review(await world.member(Perm.APPROVALS_DECIDE))).items

        assert mine.account_name is not None and "jan@acme.com" in mine.account_name
        assert theirs.account_name is None

    async def test_the_creators_own_account_as_far_as_they_reviewed_it(self, world: World) -> None:
        for tool in ("send", "delete"):
            await world.rule({"source": "mcp", "catalog_key": "github", "tool": tool})
        own = await world.own_account(last_tools=[SEND])
        assert (await world.review()).items == []

        await world.reviewed("trust_agent")
        own.last_tools = [SEND, {"name": "delete", "description": "Delete"}]
        await world.db.flush()

        assert (await world.admitted()).mcp_sources[own.id].tool_ids == ("send",)
        assert [item.tool for item in (await world.review()).items] == ["send"]

    async def test_an_account_connected_after_the_review(self, world: World) -> None:
        await world.rule({"source": "mcp", "catalog_key": "github", "tool": "send"})
        own = await world.own_account(is_default=True)
        await world.reviewed("trust_agent")
        for name, tools in (("Second", [SEND]), ("Never checked", None)):
            world.db.add(
                _connection(
                    scope="user",
                    user_id=world.ctx.user_id,
                    name=name,
                    catalog_key="github",
                    url="https://github.example/mcp",
                    last_tools=tools,
                )
            )
        await world.db.flush()

        assert [*(await world.admitted()).mcp_sources] == [own.id]
        review = await world.review()
        assert [item.connection_id for item in review.items] == [own.id]
        assert review.unlisted_accounts == 0

    @pytest.mark.parametrize("signed_in_as", ["the-same", "somebody-else"])
    async def test_an_account_signed_in_again(self, world: World, signed_in_as: str) -> None:
        await world.rule({"source": "mcp", "catalog_key": "github", "tool": "send"})
        own = await world.own_account(account_email="jan@acme.com")
        await world.reviewed("trust_agent")
        own.authorization_generation = uuid.uuid4()
        if signed_in_as == "somebody-else":
            own.account_email = "ewa@acme.com"
        await world.db.flush()

        reached = [*(await world.admitted()).mcp_sources]
        assert reached == ([own.id] if signed_in_as == "the-same" else [])
        assert [item.connection_id for item in (await world.review()).items] == reached

    async def test_an_account_switched_off_for_a_while(self, world: World) -> None:
        await world.rule({"source": "mcp", "catalog_key": "github", "tool": "send"})
        own = await world.own_account()
        await world.reviewed("trust_agent")
        for switched_on in (False, True):
            own.is_enabled = switched_on
            await world.db.flush()

            # Admitting a run records what it reached, so the list is read first.
            assert len((await world.review()).items) == switched_on
            assert [*(await world.admitted()).mcp_sources] == ([own.id] if switched_on else [])

    async def test_a_reviewed_account_whose_tools_nobody_knows_now(self, world: World) -> None:
        own = await world.own_account()
        await world.reviewed()
        own.last_tools = None
        await world.db.flush()

        assert (await world.review()).unlisted_accounts == 1

    async def test_an_account_never_checked_is_counted(self, world: World) -> None:
        world.mail.last_tools = None
        await world.db.flush()
        await world.rule()

        review = await world.review()

        assert (review.items, review.unlisted_accounts) == ([], 1)

    @pytest.mark.parametrize("account", ["deleted", "left-the-organization"])
    async def test_a_routine_whose_creator_left_reaches_nothing(
        self, world: World, account: str
    ) -> None:
        await world.rule()
        await world.give()
        reader = await world.member(Perm.APPROVALS_DECIDE)
        if account == "deleted":
            world.trigger.created_by_user_id = None
        else:
            await world.db.execute(
                delete(OrganizationMember).where(
                    OrganizationMember.user_id == world.trigger.created_by_user_id
                )
            )
        await world.db.flush()

        [left] = (await world.review(reader)).items

        assert (left.offered, left.name) == (False, "send")

    async def test_an_agent_with_nothing_published_reaches_nothing(self, world: World) -> None:
        await world.rule()
        world.agent.current_version_id = None
        await world.db.flush()

        assert (await world.review()).items == []


class TestWhoMaySeeAndGive:
    @pytest.mark.parametrize("permission", [Perm.APPROVALS_DECIDE, Perm.TOOL_RULES_MANAGE])
    async def test_whoever_decides_approvals_or_writes_the_rules_reads_it(
        self, world: World, permission: Perm
    ) -> None:
        await world.rule()

        review = await world.review(await world.member(permission))

        assert review.total == 1
        assert review.can_consent is (permission is Perm.APPROVALS_DECIDE)

    async def test_a_member_who_may_only_see_the_agent_finds_no_routine(self, world: World) -> None:
        with pytest.raises(NotFoundError):
            await world.review(await world.member())

    async def test_a_personal_reminder_is_its_creators_alone(self, world: World) -> None:
        world.trigger.one_shot = True
        await world.db.flush()

        with pytest.raises(NotFoundError):
            await world.review(await world.member(Perm.APPROVALS_DECIDE))
        assert (await world.review()).items == []

    async def test_another_organization_finds_nothing(self, world: World) -> None:
        stranger = replace(await world.member(Perm.APPROVALS_DECIDE), organization_id=uuid.uuid4())

        with pytest.raises(NotFoundError):
            await world.review(stranger)

    async def test_a_routine_of_another_agent_is_not_found(self, world: World) -> None:
        other = Agent(
            organization_id=world.org.id,
            owner_user_id=world.ctx.user_id,
            name="Other",
            slug=f"other-{uuid.uuid4().hex[:8]}",
        )
        world.db.add(other)
        await world.db.flush()

        with pytest.raises(NotFoundError):
            await RoutineRuleConsentService(world.db).review(world.ctx, other.id, world.trigger.id)

    async def test_the_creator_may_not_give_one_without_deciding_approvals(
        self, world: World
    ) -> None:
        await world.rule()
        [item] = (await world.review()).items
        creator = await world.member()
        world.trigger.created_by_user_id = creator.user_id
        world.db.add(
            OrganizationMember(organization_id=world.org.id, user_id=creator.user_id, role="viewer")
        )
        await world.db.flush()

        assert (await world.review(creator)).consent_blocked_reason == "permission"
        with pytest.raises(AuthorizationError):
            await world.give(item, ctx=creator)

    @pytest.mark.parametrize(
        "not_in_person",
        [
            {"api_key_id": uuid.uuid4()},
            {"routine_id": uuid.uuid4()},
            {"fired_as_creator": "schedule"},
            {"subject_is_publisher_fallback": True},
        ],
        ids=["api-key", "routine", "acting-routine", "agent"],
    )
    async def test_only_a_person_in_the_console_gives_one(
        self, world: World, not_in_person: dict[str, Any]
    ) -> None:
        await world.rule()
        caller = replace(world.ctx, **not_in_person)

        assert (await world.review(caller)).consent_blocked_reason == "console"
        with pytest.raises(AuthorizationError):
            await world.give(ctx=caller)

    async def test_an_administrator_acting_as_somebody_cannot(self, world: World) -> None:
        await world.rule()
        set_impersonator(uuid.uuid4())
        try:
            with pytest.raises(AuthorizationError):
                await world.give()
        finally:
            set_impersonator(None)

    async def test_an_organization_that_lets_nobody_waive_accepts_none(self, world: World) -> None:
        await world.rule()
        world.org.chat_may_waive_approvals = False
        await world.db.flush()

        assert (await world.review()).consent_blocked_reason == "organization"
        with pytest.raises(AuthorizationError):
            await world.give()


class TestGiving:
    async def test_the_named_tool_runs_in_this_routine_and_no_other(self, world: World) -> None:
        rule_id = await world.rule()
        assert not await world.released()

        [item] = (await world.give()).items

        assert item.consent is not None and item.consent.in_force
        assert item.consent.consented_by_user_id == world.ctx.user_id
        assert await world.released()
        elsewhere = await rules_now(world.db, world.org.id)
        ruling = elsewhere.ruling(RuleTarget(rule_source(world.mail), "send"), {}, parameters=None)
        assert ruling is not None and ruling.consent is None
        [entry] = await _audited(world.db, "tool_rule.consent_given")
        assert entry["trigger_id"] == str(world.trigger.id)
        assert (entry["tool"], entry["connection_id"]) == ("send", str(world.mail.id))
        assert entry["consent_id"] == str(item.consent.id)
        assert rule_id == item.rule_id

    async def test_a_rule_over_a_whole_server_is_answered_tool_by_tool(self, world: World) -> None:
        await world.rule({"source": "mcp", "connection_id": world.mail.id, "tool": None})
        [send] = [item for item in (await world.review()).items if item.tool == "send"]

        await world.give(send)

        assert await world.released("send")
        assert not await world.released("read")

    async def test_giving_it_twice_changes_nothing(self, world: World) -> None:
        await world.rule()
        [first] = (await world.give()).items
        [again] = (await world.give()).items

        assert first.consent == again.consent
        assert len(await _audited(world.db, "tool_rule.consent_given")) == 1

    @pytest.mark.parametrize("fields", [{"decision": "deny"}, {"every_time": True}])
    async def test_a_rule_that_refuses_or_asks_every_time_accepts_none(
        self, world: World, fields: dict[str, Any]
    ) -> None:
        await world.rule(**fields)

        with pytest.raises(BadRequestError) as refused:
            await world.give()

        assert refused.value.details == {"tools": ["send"]}
        assert (await world.db.scalars(select(ToolRuleConsent))).all() == []

    async def test_a_tool_that_is_not_listed_is_refused(self, world: World) -> None:
        await world.rule()
        [item] = (await world.review()).items

        with pytest.raises(BadRequestError):
            await world.give(item.model_copy(update={"tool": "read"}))

    async def test_a_rule_changed_since_it_was_read_is_not_consented_to(self, world: World) -> None:
        rule_id = await world.rule()
        read = await world.review()
        await ToolRuleService(world.db).update(
            world.ctx,
            rule_id,
            ToolRuleUpdate.model_validate(
                {"when": [{"arguments": ["to"], "test": "matches", "values": ["*@acme.com"]}]}
            ),
        )

        with pytest.raises(ConflictError):
            await world.give(*read.items, token=read.review_token)


class TestWhatEndsOne:
    async def test_taking_it_back(self, world: World) -> None:
        await world.rule()
        [item] = (await world.give()).items
        assert item.consent is not None
        service = RoutineRuleConsentService(world.db)

        await service.revoke(world.ctx, world.agent.id, world.trigger.id, item.consent.id)

        assert not await world.released()
        [entry] = await _audited(world.db, "tool_rule.consent_revoked")
        assert entry["consent_id"] == str(item.consent.id)
        with pytest.raises(NotFoundError):
            await service.revoke(world.ctx, world.agent.id, world.trigger.id, item.consent.id)

    async def test_the_routine_doing_something_else(self, world: World) -> None:
        await world.rule()
        await world.give()
        world.trigger.prompt = "Send the report to everybody"
        await world.db.flush()

        assert not await world.released()
        [stale] = (await world.review()).items
        assert stale.consent is not None and not stale.consent.in_force

        [renewed] = (await world.give()).items
        assert renewed.consent is not None and renewed.consent.in_force
        assert renewed.consent.id != stale.consent.id
        assert await world.released()

    async def test_a_title_or_a_cadence_does_not(self, world: World) -> None:
        await world.rule()
        await world.give()
        world.trigger.name = "Weekly report"
        world.trigger.interval_seconds = 7200
        await world.db.flush()

        assert await world.released()

    async def test_a_new_version_does_not_unless_the_routine_pins_its_own(
        self, world: World
    ) -> None:
        await world.rule()
        await world.give()

        await world.publish(
            instructions="New.", mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id)]
        )
        assert await world.released()

        world.trigger.pinned_version_id = world.agent.current_version_id
        await world.db.flush()
        assert not await world.released()
        assert (await world.review()).follows_published_agent is False

    async def test_the_organization_no_longer_letting_anybody_waive(self, world: World) -> None:
        await world.rule()
        await world.give()
        world.org.chat_may_waive_approvals = False
        await world.db.flush()

        assert not await world.released()
        [item] = (await world.review()).items
        assert item.consent is not None and not item.consent.in_force

    async def test_the_account_of_whoever_gave_it_does_not(self, world: World) -> None:
        await world.rule()
        giver = await world.member(Perm.APPROVALS_DECIDE)
        await world.give(ctx=giver)
        await world.db.delete(await world.db.get_one(User, giver.user_id))
        await world.db.flush()
        [consent] = await world.db.scalars(
            select(ToolRuleConsent).execution_options(populate_existing=True)
        )

        assert consent.consented_by_user_id is None
        assert await world.released()

    async def test_the_connection_leading_to_another_server(self, world: World) -> None:
        await world.rule()
        given = await world.give()

        await world.change(url="https://elsewhere.example/mcp")

        assert not await world.released()
        moved = await world.review()
        [item] = moved.items
        assert item.consent is not None and not item.consent.in_force
        assert (item.offered, item.server_address) == (True, "elsewhere.example")
        assert moved.review_token != given.review_token
        with pytest.raises(ConflictError):
            await world.give(*given.items, token=given.review_token)

        [renewed] = (await world.give()).items
        assert renewed.consent is not None and renewed.consent.id != item.consent.id
        assert await world.released()
        hosts = [
            entry["server_address"] for entry in await _audited(world.db, "tool_rule.consent_given")
        ]
        assert sorted(hosts) == ["elsewhere.example", "mail.example"]

    async def test_a_move_in_a_routine_that_trusts_its_agent(self, world: World) -> None:
        """Its access follows the connection to the new server with nobody reviewing it."""
        await world.reviewed("trust_agent")
        await world.rule()
        await world.give()
        assert await world.released()

        await world.change(url="https://elsewhere.example/mcp")

        assert world.mail.id in (await world.admitted()).mcp_sources
        assert not await world.released()

    async def test_another_path_of_an_ordinary_host_is_another_server(self, world: World) -> None:
        await world.rule()
        await world.give()

        await world.change(url="https://mail.example/books/mcp")

        assert not await world.released()

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ("https://mail.example/mcp", "https://mail.example/sse"),
            ("https://mcp.notion.com/mcp", "https://mcp.notion.com/v2/mcp"),
        ],
        ids=["another-way-in", "a-host-of-the-catalog"],
    )
    async def test_a_new_url_of_the_same_server_does_not(
        self, world: World, before: str, after: str
    ) -> None:
        world.mail.url = before
        await world.db.flush()
        await world.rule()
        await world.give()

        await world.change(url=after)

        assert await world.released()
        [item] = (await world.review()).items
        assert item.consent is not None and item.consent.in_force

    async def test_a_run_that_still_calls_the_other_server_has_none(self, world: World) -> None:
        """A connection pointed away for as long as it takes to start a run, and back."""
        await world.rule()
        await world.give()
        away = "https://elsewhere.example/mcp"
        started = replace(
            rule_source(world.mail),
            addresses=frozenset({server_address(away)}),
            account=ServerAccount(world.mail.id, server_address(away)),
        )

        assert await world.released()
        assert not await world.released(source=started)

    async def test_the_creators_own_account_leading_to_another_server(self, world: World) -> None:
        own = await world.own_account()
        await world.reviewed()
        await world.rule({"source": "mcp", "catalog_key": "github", "tool": "send"})
        await world.give()
        assert await world.released(source=rule_source(own))

        assert world.ctx.user_id is not None
        await McpConnectionService(world.db).update(
            user_id=world.ctx.user_id,
            connection_id=own.id,
            data=McpConnectionUpdate(url="https://elsewhere.example/mcp"),
        )

        assert not await world.released(source=rule_source(own))
        # Nobody has listed the new server's tools yet.
        [item] = (await world.review()).items
        assert (item.offered, item.server_address) == (False, "github.example")
        assert item.consent is not None and not item.consent.in_force

    async def test_new_credentials_for_the_same_server_do_not_and_are_on_record(
        self, world: World
    ) -> None:
        await world.rule()
        await world.give()

        await world.change(auth_token="another-accounts-token")

        assert await world.released()
        [entry] = await _audited(world.db, "mcp_connection.updated")
        assert entry == {"fields": ["auth_token"]}

    async def test_a_deleted_connection(self, world: World) -> None:
        await world.rule()
        await world.give()
        await McpConnectionService(world.db).delete_for_org(world.ctx, connection_id=world.mail.id)

        [left] = (await world.review()).items

        assert left.consent is not None and not left.consent.in_force
        assert not left.offered

    async def test_one_for_an_agent_that_cannot_be_read_stays_to_be_taken_back(
        self, world: World
    ) -> None:
        await world.rule()
        await world.give()
        version = await world.db.get(AgentVersion, world.agent.current_version_id)
        assert version is not None
        version.spec = {"name": 1}
        await world.db.flush()

        [left] = (await world.review()).items

        assert not left.offered and left.consent is not None

    async def test_one_for_a_tool_the_agent_lost_stays_to_be_taken_back(self, world: World) -> None:
        await world.rule()
        await world.give()
        await world.publish()

        [left] = (await world.review()).items

        assert (left.offered, left.tool, left.source) == (False, "send", "mcp")
        assert left.consent is not None
        with pytest.raises(BadRequestError):
            await world.give()


class TestATestConnection:
    """An environment calls a test server in place of the one the agent's spec names."""

    @staticmethod
    async def _environment(world: World, test: McpConnection | None) -> None:
        environment = AgentEnvironment(
            organization_id=world.org.id,
            agent_id=world.agent.id,
            name="Staging",
            version_id=world.agent.current_version_id,
        )
        world.db.add(environment)
        if test is not None:
            world.db.add(test)
        await world.db.flush()
        world.db.add(
            AgentEnvironmentConnection(
                organization_id=world.org.id,
                environment_id=environment.id,
                kind=ConnectionKind.MCP,
                production_id=world.mail.id,
                test_connection_id=None if test is None else test.id,
            )
        )
        world.trigger.environment_id = environment.id
        await world.db.flush()

    async def test_the_consent_is_for_the_server_the_run_calls(self, world: World) -> None:
        world.mail.allowed_tools = ["send"]
        test = _connection(
            organization_id=world.org.id, name="mail test", url="https://test.example/mcp"
        )
        await self._environment(world, test)
        await world.rule({"source": "mcp", "connection_id": world.mail.id, "tool": None})

        [item] = (await world.give()).items

        assert (item.tool, item.connection_id) == ("send", test.id)
        assert (item.account_name, item.server_address) == ("mail test", "test.example")
        assert await world.released(source=rule_source(test, stands_in_for=world.mail))
        assert not await world.released()

    @pytest.mark.parametrize("enabled", [None, False], ids=["gone", "switched-off"])
    async def test_a_server_the_run_goes_without_has_no_tools(
        self, world: World, enabled: bool | None
    ) -> None:
        test = (
            None
            if enabled is None
            else _connection(organization_id=world.org.id, name="mail test", is_enabled=enabled)
        )
        await self._environment(world, test)
        await world.rule()

        review = await world.review()

        assert (review.items, review.unlisted_accounts) == ([], 0)


async def test_a_run_reads_them_on_a_session_of_its_own(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.rule()
    await world.give()

    @asynccontextmanager
    async def own() -> AsyncIterator[AsyncSession]:
        yield world.db

    monkeypatch.setattr(tool_rule_consents, "get_db_context", own)
    target = RuleTarget(rule_source(world.mail), "send")

    ruling = (await read_rules(world.org.id, trigger_id=world.trigger.id)).ruling(
        target, {}, parameters=None
    )

    assert ruling is not None and ruling.consent is not None
    assert ruling.consent.given_by == world.ctx.user_id


async def test_a_routine_deleted_meanwhile_leaves_the_rules_without_consents(world: World) -> None:
    await world.rule()

    book = await rules_now(world.db, world.org.id, trigger_id=uuid.uuid4())

    ruling = book.ruling(RuleTarget(rule_source(world.mail), "send"), {}, parameters=None)
    assert ruling is not None and ruling.consent is None


async def test_a_consent_does_not_reach_another_account_of_the_same_service(world: World) -> None:
    await world.rule({"source": "mcp", "catalog_key": "github", "tool": "send"})
    world.mail.catalog_key = "github"
    await world.db.flush()
    await world.give()
    book = await rules_now(world.db, world.org.id, trigger_id=world.trigger.id)
    account = rule_source(world.mail).account
    assert account is not None
    other = ToolSource(
        "mcp", account=replace(account, connection_id=uuid.uuid4()), catalog_key="github"
    )

    assert await world.released()
    ruling = book.ruling(RuleTarget(other, "send"), {}, parameters=None)
    assert ruling is not None and ruling.consent is None
