"""What a tool rule would change, as the person who writes it is shown before the save.

The list has to be right rather than close. A consent stands in for the creator's **Run
freely**, so work listed as running that asks today would stop asking once it is kept.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import load_builtins
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
    SubagentRef,
)
from app.agents.tool_rules import RuleTarget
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
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_tool_rule import OrganizationToolRule, ToolRuleConsent
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowVersion
from app.schemas.routine_sources import RoutineSourceAccount, RoutineSourcePolicy
from app.schemas.tool_rules import (
    OrganizationToolRuleSpec,
    ReachedWork,
    RuleConsentCreate,
    ToolRuleChange,
    ToolRuleCreate,
    ToolRulePreview,
    ToolRuleUpdate,
)
from app.services.mcp_connection import reviewed_personal_sources, rule_source
from app.services.routine_sources import source_account
from app.services.tool_rule_consents import RoutineRuleConsentService, rules_now
from app.services.tool_rule_reach import ToolRuleReachService
from app.services.tool_rules import ToolRuleService
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph

pytestmark = [pytest.mark.anyio, pytest.mark.security]

OUTSIDE = [{"arguments": ["to"], "test": "emails_outside", "values": ["acme.com"]}]
READING = {"name": "read", "description": "Read", "read_only": True}
SEND = {"name": "send", "description": "Send"}


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


@dataclass
class World:
    db: AsyncSession
    ctx: AuthContext
    org: Organization
    agent: Agent
    mail: McpConnection

    @property
    def about_mail(self) -> dict[str, Any]:
        return {"source": "mcp", "connection_id": self.mail.id, "tool": "send"}

    def spec(self, tool: dict[str, Any] | None = None, **fields: Any) -> OrganizationToolRuleSpec:
        return OrganizationToolRuleSpec.model_validate(
            {"decision": "ask", "tool": tool or self.about_mail, **fields}
        )

    async def rule(self, tool: dict[str, Any] | None = None, **fields: Any) -> uuid.UUID:
        rule = await ToolRuleService(self.db).create(self.ctx, self.spec(tool, **fields))
        return rule.id

    async def preview(
        self, tool: dict[str, Any] | None = None, ctx: AuthContext | None = None, **fields: Any
    ) -> ToolRulePreview:
        return await ToolRuleReachService(self.db).preview_new(
            ctx or self.ctx, self.spec(tool, **fields)
        )

    async def preview_change(self, rule_id: uuid.UUID, **fields: Any) -> ToolRulePreview:
        return await ToolRuleReachService(self.db).preview_change(
            self.ctx, rule_id, ToolRuleChange(**fields)
        )

    async def save(
        self, *items: ReachedWork, ctx: AuthContext | None = None, **fields: Any
    ) -> uuid.UUID:
        """Write a rule about sending, and keep these items of its preview."""
        spec = {"decision": "ask", "tool": self.about_mail, **fields}
        rule = await ToolRuleReachService(self.db).create(
            ctx or self.ctx, ToolRuleCreate.model_validate({**spec, "keep": _keep(*items)})
        )
        return rule.id

    async def change(self, rule_id: uuid.UUID, *items: ReachedWork, **fields: Any) -> None:
        await ToolRuleReachService(self.db).update(
            self.ctx, rule_id, ToolRuleUpdate.model_validate({**fields, "keep": _keep(*items)})
        )

    async def breaks(self, agent: Agent, how: str) -> None:
        """Leave the agent's published version as this deployment cannot read it."""
        version = await self.db.get(AgentVersion, agent.current_version_id)
        assert version is not None
        wrong: dict[str, Any] = {"name": 1}
        if how == "capability":
            wrong = {"capabilities": [*version.spec["capabilities"], {"id": "gone"}]}
        version.spec = version.spec | wrong
        await self.db.flush()

    async def running(self) -> list[str | None]:
        """What would still send with nobody asked, by name."""
        rows = await self.db.execute(
            select(ToolRuleConsent.routine_id, ToolRuleConsent.workflow_version_id)
        )
        names: list[str | None] = []
        for routine_id, version_id in rows:
            book = await rules_now(
                self.db, self.org.id, trigger_id=routine_id, workflow_version_id=version_id
            )
            ruling = book.ruling(RuleTarget(rule_source(self.mail), "send"), {}, parameters=None)
            if ruling is None or ruling.consent is None:
                continue
            if routine_id is not None:
                trigger = await self.db.get(AgentTrigger, routine_id)
                assert trigger is not None
                names.append(trigger.name)
            else:
                names.append("workflow")
        return sorted(names, key=str)

    async def published(self, name: str = "Reporter", **spec: Any) -> Agent:
        agent = Agent(
            organization_id=self.org.id,
            owner_user_id=self.ctx.user_id,
            name=name,
            slug=f"agent-{uuid.uuid4().hex[:8]}",
            status="published",
        )
        self.db.add(agent)
        await self.db.flush()
        version = AgentVersion(
            agent_id=agent.id,
            organization_id=self.org.id,
            version=1,
            spec=AgentSpec(name=name, **spec).model_dump(mode="json"),
        )
        self.db.add(version)
        await self.db.flush()
        agent.current_version_id = version.id
        await self.db.flush()
        return agent

    async def routine(
        self,
        name: str | None = "Report",
        *,
        send: str | None = "allow",
        policy: dict[str, Any] | None = None,
        agent: Agent | None = None,
        creator: uuid.UUID | None = None,
        **fields: Any,
    ) -> AgentTrigger:
        """A routine whose review lets `send` run, unless it is told otherwise."""
        creator = creator or self.ctx.user_id
        assert creator is not None
        setting = {"connection_id": self.mail.id, "tool_id": "send", "setting": send}
        review = RoutineSourcePolicy.model_validate(
            {
                "id": uuid.uuid4(),
                "consented_by": creator,
                "reviewed_at": datetime.now(UTC),
                "version_id": uuid.uuid4(),
                "scope_hash": "a" * 64,
                "spec_hash": "b" * 64,
                "tools": [] if send is None else [setting],
                **(policy or {}),
            }
        )
        trigger = AgentTrigger(
            **{
                "organization_id": self.org.id,
                "agent_id": (agent or self.agent).id,
                "created_by_user_id": creator,
                "name": name,
                "prompt": "Send the report",
                "interval_seconds": 3600,
                "next_fire_at": datetime.now(UTC),
                "approved_sources": review.model_dump(mode="json"),
                **fields,
            }
        )
        self.db.add(trigger)
        await self.db.flush()
        return trigger

    async def consent(self, trigger: AgentTrigger) -> None:
        """Let everything a rule asks about in the routine run, one routine at a time."""
        service = RoutineRuleConsentService(self.db)
        review = await service.review(self.ctx, trigger.agent_id, trigger.id)
        await service.give(
            self.ctx,
            trigger.agent_id,
            trigger.id,
            RuleConsentCreate.model_validate(
                {
                    "review_token": review.review_token,
                    "tools": [
                        {
                            "rule_id": item.rule_id,
                            "tool": item.tool,
                            "connection_id": item.connection_id,
                        }
                        for item in review.items
                    ],
                }
            ),
        )

    async def workflow(
        self, name: str = "Replies", *, publisher: uuid.UUID | None = None, **config: Any
    ) -> WorkflowVersion:
        """A published workflow with one step, which sends unless `config` says otherwise."""
        entry = _step("core.input")
        step = _step(
            "mcp.call",
            **{"connection_id": str(self.mail.id), "tool": "send", "approval": "none"} | config,
        )
        return await self.workflow_of(
            WorkflowGraph(entry_node_id=entry.id, nodes=(entry, step)).model_dump(mode="json"),
            name,
            publisher=publisher,
        )

    async def workflow_of(
        self, graph: dict[str, Any], name: str = "Replies", *, publisher: uuid.UUID | None = None
    ) -> WorkflowVersion:
        workflow = Workflow(
            organization_id=self.org.id,
            owner_user_id=self.ctx.user_id,
            slug=f"wf-{uuid.uuid4().hex[:8]}",
            name=name,
            status="published",
            draft_graph={},
        )
        self.db.add(workflow)
        await self.db.flush()
        version = WorkflowVersion(
            organization_id=self.org.id,
            workflow_id=workflow.id,
            version=1,
            graph=graph,
            published_by_user_id=publisher or self.ctx.user_id,
        )
        self.db.add(version)
        await self.db.flush()
        workflow.current_version_id = version.id
        await self.db.flush()
        return version

    async def person(self, role: str = "member") -> uuid.UUID:
        user = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        self.db.add(user)
        await self.db.flush()
        self.db.add(OrganizationMember(organization_id=self.org.id, user_id=user.id, role=role))
        await self.db.flush()
        return user.id

    async def holding(self, *permissions: Perm, scope: Scope = Scope.ALL) -> AuthContext:
        return AuthContext(
            user_id=await self.person(),
            organization_id=self.org.id,
            role=CUSTOM_ROLE,
            role_perms=dict.fromkeys(permissions, scope),
        )

    async def connection(self, **fields: Any) -> McpConnection:
        connection = McpConnection(
            **{
                "organization_id": self.org.id,
                "scope": "org",
                "purpose": "mcp",
                "name": f"mail {uuid.uuid4().hex[:4]}",
                "url": "https://mail.example/mcp",
                "is_enabled": True,
                "last_tools": [SEND, READING],
                **fields,
            }
        )
        self.db.add(connection)
        await self.db.flush()
        return connection


def _keep(*items: ReachedWork) -> list[dict[str, Any]]:
    return [{"kind": item.kind, "id": item.id, "review_token": item.review_token} for item in items]


def _reviewed(account: McpConnection, *tools: str) -> dict[uuid.UUID, RoutineSourceAccount]:
    """The creator's own account in a routine's review, with these of its tools."""
    assert account.catalog_key is not None
    [identity] = reviewed_personal_sources(account.catalog_key, [account]).values()
    return {account.id: source_account(account, identity, personal=True, tool_ids=tools)}


def _unasked(connection: McpConnection, **fields: Any) -> OrgMcpServerRef:
    """A binding whose tools an agent calls without asking by itself."""
    return OrgMcpServerRef(connection_id=connection.id, approval="none", **fields)


def _step(definition_id: str, **config: Any) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config,
        layout=NodePosition(x=0, y=0),
    )


@pytest.fixture
async def world(db: AsyncSession) -> AsyncIterator[World]:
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
    db.add(OrganizationMember(organization_id=org.id, user_id=owner.id, role="owner"))
    ctx = AuthContext(user_id=owner.id, organization_id=org.id, role="owner")
    # `agent` and `mail` need the world's own helpers.
    world = World(db, ctx, org, None, None)  # ty: ignore[invalid-argument-type]
    world.mail = await world.connection(name="mail")
    world.agent = await world.published(mcp_servers=[_unasked(world.mail)])
    yield world


@contextmanager
def _counted(db: AsyncSession) -> Iterator[list[str]]:
    """Every statement the session's connection sends."""
    sent: list[str] = []
    engine = db.get_bind().engine

    def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        sent.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield sent
    finally:
        event.remove(engine, "before_cursor_execute", record)


async def _architect(world: World) -> Agent:
    return await world.published(
        mcp_servers=[
            PlatformMcpServerRef(
                account="platform", approval="none", allowed_tools=["create_project"]
            )
        ]
    )


def _names(preview: ToolRulePreview) -> list[str | None]:
    return [item.name for item in preview.items]


class TestRoutines:
    async def test_one_that_sends_with_nobody_asked(self, world: World) -> None:
        trigger = await world.routine()

        preview = await world.preview()

        [item] = preview.items
        assert (item.kind, item.id, item.name) == ("routine", trigger.id, "Report")
        assert (item.agent_id, item.agent_name) == (world.agent.id, "Reporter")
        assert item.workflow_id is None
        assert item.suggested and item.not_suggested_reason is None
        assert item.follows_published_agent
        [tool] = item.tools
        assert (tool.name, tool.account_name, tool.server_address) == (
            "send",
            "mail",
            "mail.example",
        )
        assert (preview.total, preview.hidden, preview.not_listed) == (1, 0, 0)
        assert preview.agents == 1
        assert preview.can_consent and preview.consent_blocked_reason is None

    @pytest.mark.parametrize("send", ["ask", "off", None])
    async def test_one_that_asks_already_is_not_listed(
        self, world: World, send: str | None
    ) -> None:
        await world.routine(send=send)

        assert (await world.preview()).items == []

    async def test_a_tool_that_changes_nothing_runs_without_a_setting(self, world: World) -> None:
        await world.routine(send=None)

        preview = await world.preview(world.about_mail | {"tool": "read"})

        assert _names(preview) == ["Report"]

    async def test_one_that_trusts_its_agent(self, world: World) -> None:
        await world.routine(send=None, policy={"mode": "trust_agent"})

        assert _names(await world.preview()) == ["Report"]

    async def test_an_agent_that_asks_about_the_tool_itself(self, world: World) -> None:
        careful = await world.published(
            mcp_servers=[_unasked(world.mail, tool_approval={"send": "required"})]
        )
        await world.routine(agent=careful)

        assert (await world.preview()).items == []

    async def test_a_creator_who_may_let_nothing_run(self, world: World) -> None:
        await world.routine("Theirs", creator=await world.person("builder"))
        await world.routine("Mine")

        assert _names(await world.preview()) == ["Mine"]

    async def test_only_those_that_fire(self, world: World) -> None:
        await world.routine("Paused", is_active=False)
        await world.routine("Not set up", approved_sources={"pending_review": True})
        gone = await world.published("Archived", mcp_servers=[_unasked(world.mail)])
        await world.routine("Of an archived agent", agent=gone)
        gone.status = "archived"
        await world.db.flush()

        assert (await world.preview()).items == []

    async def test_a_delegate_follows_the_setting_for_delegates(self, world: World) -> None:
        mailer = await world.published("Mailer", mcp_servers=[_unasked(world.mail)])
        assert mailer.current_version_id is not None
        lead = await world.published(
            "Lead",
            capabilities=[CapabilityBindingSpec(id="subagents")],
            subagents=[SubagentRef(agent_id=mailer.id, agent_version_id=mailer.current_version_id)],
        )
        await world.routine("Lets them", agent=lead, send=None, policy={"delegates": "allow"})
        await world.routine("Asks", agent=lead, send=None, policy={"delegates": "ask"})
        await world.routine("Off", agent=lead, send="off", policy={"delegates": "allow"})

        assert _names(await world.preview()) == ["Lets them"]

    async def test_a_capabilitys_tool_by_the_setting_of_the_root_agent(self, world: World) -> None:
        coder = await world.published(capabilities=[CapabilityBindingSpec(id="sandbox")])
        about = {"source": "capability", "capability_id": "sandbox", "tool": "execute"}
        key = {"capability_id": "sandbox", "tool_id": "execute"}
        await world.routine("Runs", agent=coder, policy={"tools": [key | {"setting": "allow"}]})
        await world.routine("Asks", agent=coder, policy={"tools": [key | {"setting": "ask"}]})

        [item] = (await world.preview(about)).items

        assert item.name == "Runs"
        assert [(tool.account_name, tool.server_address) for tool in item.tools] == [(None, None)]

    async def test_a_delegates_capability_is_not_the_routines_to_switch_off(
        self, world: World
    ) -> None:
        coder = await world.published("Coder", capabilities=[CapabilityBindingSpec(id="sandbox")])
        assert coder.current_version_id is not None
        lead = await world.published(
            "Lead",
            capabilities=[CapabilityBindingSpec(id="subagents")],
            subagents=[SubagentRef(agent_id=coder.id, agent_version_id=coder.current_version_id)],
        )
        setting = {"capability_id": "sandbox", "tool_id": "execute", "setting": "off"}
        await world.routine(agent=lead, policy={"tools": [setting], "delegates": "allow"})

        about = {"source": "capability", "capability_id": "sandbox", "tool": "execute"}
        assert _names(await world.preview(about)) == ["Report"]

    @pytest.mark.parametrize("how", ["unreadable", "capability"])
    @pytest.mark.parametrize("whose", ["agent", "delegate"])
    async def test_one_whose_agent_cannot_be_read_does_not_stop_the_rest(
        self, world: World, whose: str, how: str
    ) -> None:
        mailer = await world.published("Mailer", mcp_servers=[_unasked(world.mail)])
        assert mailer.current_version_id is not None
        lead = await world.published(
            "Lead",
            mcp_servers=[_unasked(world.mail)],
            capabilities=[CapabilityBindingSpec(id="subagents")],
            subagents=[SubagentRef(agent_id=mailer.id, agent_version_id=mailer.current_version_id)],
        )
        await world.routine("Broken", agent=lead, policy={"delegates": "allow"})
        await world.routine("Works")
        await world.breaks(lead if whose == "agent" else mailer, how)
        # A run of the lead may never get down to the delegate, so it may still send.
        expected = ["Works"] if whose == "agent" else ["Broken", "Works"]

        preview = await world.preview()
        assert _names(preview) == expected

        await world.save(*preview.items)
        assert await world.running() == expected
        await world.save(decision="deny", when=OUTSIDE)

    async def test_two_of_one_agent_at_different_versions(self, world: World) -> None:
        first = world.agent.current_version_id
        second = AgentVersion(
            agent_id=world.agent.id,
            organization_id=world.org.id,
            version=2,
            spec=AgentSpec(name="Reporter").model_dump(mode="json"),
        )
        world.db.add(second)
        await world.db.flush()
        world.agent.current_version_id = second.id
        await world.routine("Follows the agent")
        await world.routine("Stays at the first", pinned_version_id=first)

        [item] = (await world.preview()).items

        assert item.name == "Stays at the first"
        assert not item.follows_published_agent

    async def test_an_environment_that_goes_without_the_account(self, world: World) -> None:
        staging = AgentEnvironment(
            organization_id=world.org.id,
            agent_id=world.agent.id,
            name="Staging",
            version_id=world.agent.current_version_id,
        )
        world.db.add(staging)
        await world.db.flush()
        world.db.add(
            AgentEnvironmentConnection(
                organization_id=world.org.id,
                environment_id=staging.id,
                kind=ConnectionKind.MCP,
                production_id=world.mail.id,
                test_connection_id=None,
            )
        )
        await world.routine("In production")
        await world.routine("In staging", environment_id=staging.id)

        assert _names(await world.preview()) == ["In production"]

    async def test_a_file_written_on_somebodys_computer_is_asked_about_already(
        self, world: World
    ) -> None:
        coder = await world.published(capabilities=[CapabilityBindingSpec(id="sandbox")])
        await world.routine("In the sandbox", agent=coder)
        await world.routine("On a computer", agent=coder, local_target={"folder": "/work"})

        about = {"source": "capability", "capability_id": "sandbox", "tool": "write_file"}
        assert _names(await world.preview(about)) == ["In the sandbox"]

    async def test_the_platforms_tools_only_as_its_creator(self, world: World) -> None:
        architect = await _architect(world)
        key = {"kind": "platform", "tool_id": "create_project", "setting": "allow"}
        for name, as_creator in (("As its creator", True), ("As nobody", False)):
            await world.routine(
                name, agent=architect, runs_as_creator=as_creator, policy={"tools": [key]}
            )

        preview = await world.preview({"source": "platform", "tool": "create_project"})

        assert _names(preview) == ["As its creator"]

    async def test_a_platform_tool_by_its_own_setting(self, world: World) -> None:
        architect = await _architect(world)
        key = {"kind": "platform", "tool_id": "create_project"}
        for name, setting in (("Runs", "allow"), ("Off", "off")):
            await world.routine(
                name,
                agent=architect,
                runs_as_creator=True,
                policy={"tools": [key | {"setting": setting}]},
            )

        preview = await world.preview({"source": "platform", "tool": "create_project"})

        assert _names(preview) == ["Runs"]
        assert preview.agents == 1

    async def test_fifty_of_one_agent_cost_as_many_queries_as_five(self, world: World) -> None:
        for number in range(5):
            await world.routine(f"Report {number}")
        await world.preview()
        with _counted(world.db) as few:
            assert (await world.preview()).total == 5
        for number in range(45):
            await world.routine(f"Another {number}")
        with _counted(world.db) as many:
            assert (await world.preview()).total == 50

        assert few
        assert len(many) == len(few)


class TestWorkflows:
    async def test_the_published_version(self, world: World) -> None:
        version = await world.workflow()

        [item] = (await world.preview()).items

        assert (item.kind, item.id, item.name) == ("workflow", version.id, "Replies")
        assert item.workflow_id == version.workflow_id
        assert (item.agent_id, item.agent_name) == (None, None)
        assert item.suggested and not item.follows_published_agent

    @pytest.mark.parametrize("approval", ["all", "writes"])
    async def test_a_step_that_asks_by_its_own_setting(self, world: World, approval: str) -> None:
        await world.workflow("Asks", approval=approval)
        await world.workflow("Runs")

        assert _names(await world.preview()) == ["Runs"]

    async def test_one_that_cannot_run_does_not_stop_the_rest(self, world: World) -> None:
        await world.workflow_of({"nodes": "?"}, "Unreadable")
        await world.workflow("Works")

        assert _names(await world.preview()) == ["Works"]

    @pytest.mark.parametrize("broken", ["step", "settings", "agent", "its-capability"])
    async def test_a_step_that_cannot_be_read_does_not_hide_the_others(
        self, world: World, broken: str
    ) -> None:
        """A run makes the calls of the steps before it, and fails when it gets there."""
        reporter = await world.published()
        runs_it = {"agent": {"agent_id": str(reporter.id), "follow_live": True}}
        if broken == "step":
            last = _step("integration.gone.step")
        elif broken == "settings":
            last = _step("agent.run", agent="?")
        else:
            await world.breaks(reporter, "unreadable" if broken == "agent" else "capability")
            last = _step("agent.run", **runs_it)
        entry = _step("core.input")
        send = _step("mcp.call", connection_id=str(world.mail.id), tool="send", approval="none")
        publisher = await world.person("admin")
        await world.workflow_of(
            WorkflowGraph(entry_node_id=entry.id, nodes=(entry, send, last)).model_dump(
                mode="json"
            ),
            "Sends first",
            publisher=publisher,
        )

        assert _names(await world.preview()) == ["Sends first"]

        await world.save()
        told = (await world.db.scalars(select(Notification.recipient_user_id))).all()
        assert told == [publisher]


class TestOtherRules:
    async def test_a_tool_that_another_rule_stops_already(self, world: World) -> None:
        await world.routine()
        await world.rule(decision="deny")

        assert (await world.preview()).items == []

    async def test_a_consent_to_another_rule_keeps_it_listed(self, world: World) -> None:
        trigger = await world.routine()
        await world.rule()
        assert (await world.preview()).items == []
        await world.consent(trigger)

        [item] = (await world.preview()).items

        assert item.suggested

    async def test_a_consent_counts_only_while_the_organization_allows_them(
        self, world: World
    ) -> None:
        trigger = await world.routine(policy={"mode": "trust_agent"})
        await world.rule()
        await world.consent(trigger)
        world.org.chat_may_waive_approvals = False
        await world.db.flush()

        preview = await world.preview()

        assert preview.items == []
        assert (preview.can_consent, preview.consent_blocked_reason) == (False, "organization")

    async def test_a_consent_also_stands_in_for_the_creators_run_freely(self, world: World) -> None:
        trigger = await world.routine(send=None)
        await world.rule()
        await world.consent(trigger)

        [item] = (await world.preview()).items

        assert item.suggested

    @pytest.mark.parametrize("send", ["ask", "off"])
    async def test_a_consent_does_not_undo_what_the_creator_chose(
        self, world: World, send: str
    ) -> None:
        trigger = await world.routine(send=send)
        await world.rule()
        await world.consent(trigger)

        assert (await world.preview()).items == []

    async def test_a_consent_to_some_calls_leaves_the_rest_asking(self, world: World) -> None:
        trigger = await world.routine(send=None)
        await world.rule(when=OUTSIDE)
        await world.consent(trigger)

        [item] = (await world.preview()).items

        assert (item.suggested, item.not_suggested_reason) == (False, "some_calls_ask_today")

    @pytest.mark.parametrize("wider_first", [True, False])
    async def test_consents_to_two_rules_let_every_call_run(
        self, world: World, wider_first: bool
    ) -> None:
        trigger = await world.routine(send=None)
        rules = [await world.rule(), await world.rule(when=OUTSIDE)]
        for age, rule_id in enumerate(rules if wider_first else reversed(rules)):
            rule = await world.db.get(OrganizationToolRule, rule_id)
            assert rule is not None
            rule.created_at = datetime(2026, 1, 1 + age, tzinfo=UTC)
        await world.db.flush()
        await world.consent(trigger)
        await world.rule(world.about_mail | {"tool": "read"}, decision="deny")

        [item] = (await world.preview()).items

        assert item.suggested

    async def test_a_condition_of_another_rule_still_asks_afterwards(self, world: World) -> None:
        await world.routine()
        await world.rule(when=OUTSIDE)

        [item] = (await world.preview()).items

        assert item.suggested


class TestAChange:
    @pytest.mark.parametrize(
        ("decision", "reason"),
        [("ask", "some_calls_ask_today"), ("deny", "some_calls_are_refused_today")],
    )
    async def test_a_stricter_rule_is_not_loosened_by_what_is_offered(
        self, world: World, decision: str, reason: str
    ) -> None:
        await world.routine()
        rule_id = await world.rule(decision=decision, when=OUTSIDE)

        [item] = (await world.preview_change(rule_id, decision="ask", when=[])).items

        assert (item.suggested, item.not_suggested_reason) == (False, reason)

    async def test_calls_refused_today_are_named_before_those_that_ask(self, world: World) -> None:
        trigger = await world.routine(send=None)
        await world.rule(when=OUTSIDE)
        await world.consent(trigger)
        rule_id = await world.rule(decision="deny", when=[OUTSIDE[0] | {"values": ["b.example"]}])

        [item] = (await world.preview_change(rule_id, decision="ask", when=[])).items

        assert item.not_suggested_reason == "some_calls_are_refused_today"

    async def test_what_had_a_consent_is_offered_again(self, world: World) -> None:
        trigger = await world.routine()
        rule_id = await world.rule(when=OUTSIDE)
        await world.consent(trigger)

        [item] = (await world.preview_change(rule_id, when=[])).items

        assert item.suggested

    async def test_a_consent_for_an_earlier_prompt_does_not_count(self, world: World) -> None:
        trigger = await world.routine()
        rule_id = await world.rule()
        await world.consent(trigger)
        trigger.prompt = "Send everything"
        await world.db.flush()

        assert (await world.preview_change(rule_id, decision="deny")).items == []

    async def test_the_rule_stays_as_it_was(self, world: World) -> None:
        rule_id = await world.rule(when=OUTSIDE)

        await world.preview_change(rule_id, decision="deny", when=[])

        [rule] = (await ToolRuleService(world.db).list(world.ctx)).items
        assert (rule.decision, len(rule.when)) == ("ask", 1)

    async def test_another_organizations_rule(self, world: World) -> None:
        with pytest.raises(NotFoundError):
            await world.preview_change(uuid.uuid4(), decision="deny")


class TestWhatTheCallerIsShown:
    async def test_what_they_may_not_open_is_only_counted(self, world: World) -> None:
        await world.routine()
        await world.workflow()

        preview = await world.preview(ctx=await world.holding(Perm.TOOL_RULES_MANAGE))

        assert (preview.items, preview.total, preview.hidden) == ([], 0, 2)
        assert (preview.can_consent, preview.consent_blocked_reason) == (False, "permission")

    async def test_a_one_shot_routine_is_its_creators(self, world: World) -> None:
        member = await world.person("admin")
        await world.routine("Mine", one_shot=True)
        await world.routine("Theirs", one_shot=True, creator=member)

        preview = await world.preview()

        assert (_names(preview), preview.hidden) == (["Mine"], 1)

    async def test_a_personal_account_is_named_to_its_owner_only(self, world: World) -> None:
        member = await world.person("admin")
        personal = await world.published(
            "Personal",
            mcp_servers=[
                PersonalMcpServerRef(account="personal", catalog_key="notion", approval="none")
            ],
        )
        for creator, label in ((world.ctx.user_id, "Mine"), (member, "Theirs")):
            account = await world.connection(
                scope="user",
                user_id=creator,
                organization_id=None,
                catalog_key="notion",
                name="notion",
                label=label,
                url="https://mcp.notion.com/mcp",
            )
            setting = {"connection_id": account.id, "tool_id": "send", "setting": "allow"}
            await world.routine(
                label,
                creator=creator,
                agent=personal,
                runs_as_creator=True,
                policy={"tools": [setting], "mcp_sources": _reviewed(account, "send")},
            )

        preview = await world.preview({"source": "mcp", "catalog_key": "notion", "tool": "send"})

        shown = {item.name: item.tools[0] for item in preview.items}
        assert shown["Mine"].account_name == "Mine (notion)"
        assert shown["Theirs"].account_name is None
        assert shown["Theirs"].server_address == "mcp.notion.com"

    async def test_a_personal_account_as_far_as_each_routine_reviewed_it(
        self, world: World
    ) -> None:
        agent = await world.published(
            mcp_servers=[
                PersonalMcpServerRef(account="personal", catalog_key="notion", approval="none")
            ],
        )
        own = await world.connection(
            scope="user",
            user_id=world.ctx.user_id,
            organization_id=None,
            catalog_key="notion",
            url="https://mcp.notion.com/mcp",
        )
        for name, reviewed in (
            ("Nothing", {}),
            ("Reading", _reviewed(own, "read")),
            ("Both", _reviewed(own, "read", "send")),
        ):
            await world.routine(
                name,
                agent=agent,
                runs_as_creator=True,
                send=None,
                policy={"mode": "trust_agent", "mcp_sources": reviewed},
            )
        about = {"source": "mcp", "catalog_key": "notion", "tool": "send"}

        preview = await world.preview(about)

        assert (_names(preview), preview.hidden) == (["Both"], 0)

    async def test_more_than_one_preview_lists(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("app.services.tool_rule_reach.MAX_REACHED", 1)
        await world.routine("A")
        await world.routine("B")

        preview = await world.preview()

        assert (_names(preview), preview.total, preview.not_listed) == (["A"], 2, 1)

    async def test_accounts_whose_tools_nobody_knows(self, world: World) -> None:
        await world.routine()
        world.mail.last_tools = None
        unrelated = await world.connection(url="https://other.example/mcp", last_tools=None)
        other = await world.published(mcp_servers=[_unasked(unrelated)])
        await world.routine(agent=other)

        preview = await world.preview()

        assert (preview.items, preview.unlisted_accounts) == ([], 1)

    @pytest.mark.parametrize("fields", [{"decision": "deny"}, {"every_time": True}])
    async def test_a_rule_that_accepts_no_consent(
        self, world: World, fields: dict[str, Any]
    ) -> None:
        await world.routine()

        preview = await world.preview(**fields)

        assert _names(preview) == ["Report"]
        assert (preview.can_consent, preview.consent_blocked_reason) == (False, None)

    async def test_a_rule_its_save_would_refuse(self, world: World) -> None:
        with pytest.raises(BadRequestError):
            await world.preview(world.about_mail | {"connection_id": uuid.uuid4()})


class TestSaving:
    async def test_what_is_kept_goes_on_and_the_rest_asks(self, world: World) -> None:
        await world.routine("Kept")
        await world.routine("Left")
        await world.workflow()
        listed = {item.name: item for item in (await world.preview()).items}

        rule_id = await world.save(listed["Kept"], listed["Replies"])

        assert await world.running() == ["Kept", "workflow"]
        rows = await world.db.scalars(
            select(AppAdminAuditLog).where(AppAdminAuditLog.action == "tool_rule.consent_given")
        )
        given = [row for row in rows if row.target_id == str(rule_id)]
        assert {row.actor_user_id for row in given} == {world.ctx.user_id}
        assert {row.details["tool"] for row in given} == {"send"}
        assert len(given) == 2

    async def test_every_tool_of_the_item_and_none_that_was_not_shown(self, world: World) -> None:
        await world.routine()
        everything = {"source": "mcp", "connection_id": world.mail.id, "tool": None}
        [item] = (await world.preview(everything)).items
        assert {tool.name for tool in item.tools} == {"read", "send"}
        await world.save(item, tool=everything)

        rows = await world.db.scalars(select(ToolRuleConsent.tool))
        assert sorted(rows) == ["read", "send"]

    async def test_a_capabilitys_tool_has_no_server(self, world: World) -> None:
        coder = await world.published(capabilities=[CapabilityBindingSpec(id="sandbox")])
        about = {"source": "capability", "capability_id": "sandbox", "tool": "execute"}
        key = {"capability_id": "sandbox", "tool_id": "execute", "setting": "allow"}
        await world.routine(agent=coder, policy={"tools": [key]})
        await world.save(*(await world.preview(about)).items, tool=about)

        [consent] = await world.db.scalars(select(ToolRuleConsent))
        assert (consent.tool, consent.connection_id, consent.server) == ("execute", None, None)

    async def test_a_rule_saved_with_nothing_to_keep(self, world: World) -> None:
        await world.routine()

        await ToolRuleReachService(world.db).create(
            world.ctx, ToolRuleCreate.model_validate(world.spec().model_dump())
        )

        assert await world.running() == []

    async def test_a_change_keeps_only_what_it_names(self, world: World) -> None:
        await world.routine("Kept")
        await world.routine("Left")
        rule_id = await world.save(*(await world.preview()).items)
        assert await world.running() == ["Kept", "Left"]
        [kept, _left] = (await world.preview_change(rule_id, when=OUTSIDE)).items

        await world.change(rule_id, kept, when=OUTSIDE)
        await world.change(
            rule_id, *(await world.preview_change(rule_id, when=[])).items[:1], when=[]
        )

        assert await world.running() == ["Kept"]

    async def test_the_same_rule_with_another_list(self, world: World) -> None:
        await world.routine()
        rule_id = await world.save(*(await world.preview()).items)

        await ToolRuleReachService(world.db).update(world.ctx, rule_id, ToolRuleUpdate())
        assert await world.running() == ["Report"]
        await world.change(rule_id)

        assert await world.running() == []

    @pytest.mark.parametrize("what", ["routine", "review", "server", "rule", "gone"])
    async def test_nothing_is_saved_when_an_item_is_another_now(
        self, world: World, what: str
    ) -> None:
        trigger = await world.routine("Changed")
        await world.routine("Same")
        items = (await world.preview()).items
        fields: dict[str, Any] = {}
        match what:
            case "routine":
                trigger.prompt = "Send everything"
            case "review":
                assert trigger.approved_sources is not None
                trigger.approved_sources = trigger.approved_sources | {"tools": []}
            case "server":
                world.mail.url = "https://mail.example/another"
            case "rule":
                fields = {"when": OUTSIDE}
            case "gone":
                trigger.is_active = False
        await world.db.flush()

        with pytest.raises(ConflictError) as refused:
            await world.save(*items, **fields)

        both = {"kind": "routine", "id": str(items[1].id)}
        expected = [{"kind": "routine", "id": str(trigger.id)}]
        assert refused.value.details == {
            "items": [*expected, both] if what in ("server", "rule") else expected
        }
        assert (await ToolRuleService(world.db).list(world.ctx)).items == []

    async def test_one_created_since_gets_nothing(self, world: World) -> None:
        await world.routine("Shown")
        items = (await world.preview()).items
        await world.routine("Later")

        await world.save(*items)

        assert await world.running() == ["Shown"]

    async def test_what_the_caller_may_not_open(self, world: World) -> None:
        trigger = await world.routine()
        [item] = (await world.preview()).items
        manager = await world.holding(Perm.TOOL_RULES_MANAGE, Perm.APPROVALS_DECIDE)

        with pytest.raises(ConflictError) as refused:
            await world.save(item, ctx=manager)

        assert refused.value.details == {"items": [{"kind": "routine", "id": str(trigger.id)}]}

    @pytest.mark.parametrize("fields", [{"decision": "deny"}, {"every_time": True}])
    async def test_a_rule_that_accepts_no_consent_keeps_nothing(
        self, world: World, fields: dict[str, Any]
    ) -> None:
        await world.routine()
        items = (await world.preview(**fields)).items

        with pytest.raises(BadRequestError) as refused:
            await world.save(*items, **fields)

        assert "keep" in str(refused.value.details)

    async def test_who_may_not_consent(self, world: World) -> None:
        await world.routine()
        items = (await world.preview()).items
        for caller in (
            await world.holding(Perm.TOOL_RULES_MANAGE, Perm.AGENTS_VIEW),
            replace(world.ctx, api_key_id=uuid.uuid4()),
        ):
            with pytest.raises(AuthorizationError):
                await world.save(*items, ctx=caller)
        world.org.chat_may_waive_approvals = False
        await world.db.flush()
        with pytest.raises(AuthorizationError):
            await world.save(*items)


class TestWhoIsTold:
    async def _notices(self, world: World) -> dict[uuid.UUID, Notification]:
        rows = (await world.db.scalars(select(Notification))).all()
        found = {row.recipient_user_id: row for row in rows}
        assert len(found) == len(rows)
        return found

    async def test_one_notice_to_each_person_for_what_stops(self, world: World) -> None:
        ada, eve = await world.person("admin"), await world.person("admin")
        for number in range(6):
            await world.routine(f"Report {number}", creator=ada)
        await world.routine(None, creator=eve)
        await world.routine("Asks already", creator=await world.person("admin"), send="ask")
        await world.routine("Mine")
        await world.workflow("Mails", publisher=ada)

        await world.save(when=OUTSIDE)

        notices = await self._notices(world)
        assert notices.keys() == {ada, eve}
        notice = notices[ada]
        assert notice.event_type == "shared_change_applied"
        assert notice.summary == (
            "A rule of your organization now asks a person before some tool calls. It applies "
            "to: Report 0, Report 1, Report 2, Report 3, Report 4 and 2 more"
        )
        assert notice.context_url is not None and notice.context_url.startswith("/routines")
        assert "acme.com" not in str(notice.render_context)
        assert notices[eve].summary.endswith("It applies to: Reporter")

    async def test_not_about_what_goes_on(self, world: World) -> None:
        ada = await world.person("admin")
        await world.routine("Kept", creator=ada)
        await world.routine("Left", creator=ada)
        [kept, _left] = (await world.preview()).items

        await world.save(kept)

        assert (await self._notices(world))[ada].summary.endswith("It applies to: Left")

    async def test_what_the_caller_may_not_open_is_told_too(self, world: World) -> None:
        await world.routine()
        manager = await world.holding(Perm.TOOL_RULES_MANAGE)

        await world.save(ctx=manager, decision="deny")

        notice = (await self._notices(world))[world.agent.owner_user_id]
        assert "now refuses some tool calls" in notice.summary

    async def test_the_owner_when_the_publisher_has_left(self, world: World) -> None:
        gone = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        world.db.add(gone)
        await world.db.flush()
        await world.workflow("Mails", publisher=gone.id)
        manager = await world.holding(Perm.TOOL_RULES_MANAGE)

        await world.save(ctx=manager)

        [(person, notice)] = (await self._notices(world)).items()
        assert person == world.ctx.user_id
        assert notice.context_url is not None and notice.context_url.startswith("/workflows")

    async def test_nobody_where_nobody_is_left(self, world: World) -> None:
        gone = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        world.db.add(gone)
        await world.db.flush()
        version = await world.workflow("Mails", publisher=gone.id)
        workflow = await world.db.get(Workflow, version.workflow_id)
        assert workflow is not None
        workflow.owner_user_id = None
        await world.db.flush()

        await world.save()

        assert await self._notices(world) == {}

    async def test_nobody_about_a_rule_saved_as_it_was(self, world: World) -> None:
        await world.routine(creator=await world.person("admin"))
        rule_id = await world.rule(when=OUTSIDE)

        await ToolRuleReachService(world.db).update(
            world.ctx, rule_id, ToolRuleUpdate(decision="ask")
        )

        assert await self._notices(world) == {}


class TestTheToken:
    async def _token(self, world: World, **fields: Any) -> str:
        [item] = (await world.preview(**fields)).items
        return item.review_token

    async def test_the_same_list_gives_the_same_token(self, world: World) -> None:
        await world.routine()

        assert await self._token(world) == await self._token(world)

    async def test_what_changes_it(self, world: World) -> None:
        trigger = await world.routine()
        tokens = [await self._token(world), await self._token(world, when=OUTSIDE)]
        tokens.append(await self._token(world, every_time=True))
        trigger.prompt = "Send everything"
        await world.db.flush()
        tokens.append(await self._token(world))
        world.mail.url = "https://elsewhere.example/mcp"
        await world.db.flush()
        tokens.append(await self._token(world))

        assert len(set(tokens)) == len(tokens)


class TestPublishedAgents:
    async def test_how_many_have_a_tool_of_the_rule(self, world: World) -> None:
        await world.published("Second", mcp_servers=[_unasked(world.mail)])
        await world.published("Reads", mcp_servers=[_unasked(world.mail, allowed_tools=["read"])])
        await world.published("Without")
        draft = await world.published("Draft", mcp_servers=[_unasked(world.mail)])
        draft.status = "draft"
        off = await world.connection(is_enabled=False)
        await world.published("Off", mcp_servers=[_unasked(off)])
        unlisted = await world.connection(last_tools=None)
        await world.published("Maybe", mcp_servers=[_unasked(unlisted)])

        assert (await world.preview()).agents == 3

    async def test_a_service_each_person_connects_themselves(self, world: World) -> None:
        about = {"source": "mcp", "catalog_key": "notion", "tool": "send"}
        await world.published(
            "All",
            mcp_servers=[
                PersonalMcpServerRef(account="personal", catalog_key="notion", approval="none")
            ],
        )
        await world.published(
            "Reads",
            mcp_servers=[
                PersonalMcpServerRef(
                    account="personal",
                    catalog_key="notion",
                    approval="none",
                    allowed_tools=["read"],
                )
            ],
        )

        assert (await world.preview(about)).agents == 1

    async def test_agents_this_deployment_cannot_read(self, world: World) -> None:
        for how in ("unreadable", "capability"):
            await world.breaks(await world.published(), how)

        assert (await world.preview()).agents == 1


def test_an_item_never_carries_a_condition() -> None:
    assert not {"when", "arguments", "decision"} & ReachedWork.model_fields.keys()
