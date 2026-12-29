"""Standing consents for one published version of a workflow: listing, giving, revoking."""

import uuid
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import load_builtins
from app.agents.spec import AgentSpec, CapabilityBindingSpec, OrgMcpServerRef, SubagentRef
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.db.models.agent import Agent, AgentVersion
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_tool_rule import ToolRuleConsent
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.schemas.tool_rules import (
    OrganizationToolRuleSpec,
    RuleConsentCreate,
    WorkflowRuleConsents,
    WorkflowRuledTool,
)
from app.schemas.workflow import WorkflowPublish
from app.services.tool_rule_consents import rules_now
from app.services.tool_rules import ToolRuleService
from app.services.workflow_registry import WorkflowRegistryService
from app.services.workflow_rule_consents import WorkflowRuleConsentService
from app.workflows.contracts.io import Binding, LiteralValue
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


GMAIL = {"source": "capability", "capability_id": "gmail", "tool": "gmail_search_threads"}


def _step(definition_id: str, label: str | None = None, **config: Any) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        label=label,
        config=config,
        layout=NodePosition(x=0, y=0),
    )


@dataclass
class World:
    db: AsyncSession
    ctx: AuthContext
    org: Organization
    workflow: Workflow
    mail: McpConnection

    async def rule(self, tool: dict[str, Any] | None = None, **fields: Any) -> uuid.UUID:
        about = tool or {"source": "mcp", "connection_id": self.mail.id, "tool": "send"}
        rule = await ToolRuleService(self.db).create(
            self.ctx,
            OrganizationToolRuleSpec.model_validate({"decision": "ask", "tool": about, **fields}),
        )
        return rule.id

    def send(self, label: str | None = None, **config: Any) -> NodeInstance:
        return _step(
            "mcp.call",
            label,
            **{"connection_id": str(self.mail.id), "tool": "send", "approval": "none", **config},
        )

    async def draft(self, *steps: NodeInstance) -> None:
        """Give the workflow a draft of these steps, one after another."""
        entry = _step("core.input")
        nodes = (entry, *steps)
        graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=nodes,
            edges=tuple(
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=before.id,
                    source_port="out",
                    target_node_id=after.id,
                    target_port="in",
                )
                for before, after in pairwise(nodes)
            ),
            bindings=tuple(
                Binding(
                    target_node_id=step.id,
                    target_field="prompt",
                    source=LiteralValue(value="Write to Ada"),
                )
                for step in steps
                if step.definition_id == "agent.run"
            ),
        )
        self.workflow.draft_graph = graph.model_dump(mode="json")
        self.workflow.draft_revision += 1
        await self.db.flush()

    async def drafted(self, ctx: AuthContext | None = None) -> WorkflowRuleConsents:
        return await WorkflowRegistryService(self.db).draft_rule_consents(
            ctx or self.ctx, self.workflow.id
        )

    async def publish(
        self, consents: RuleConsentCreate | None = None, ctx: AuthContext | None = None
    ) -> uuid.UUID:
        published = await WorkflowRegistryService(self.db).publish(
            ctx or self.ctx,
            self.workflow.id,
            WorkflowPublish(expected_revision=self.workflow.draft_revision, rule_consents=consents),
        )
        return published.id

    async def review(
        self, version_id: uuid.UUID, ctx: AuthContext | None = None
    ) -> WorkflowRuleConsents:
        return await WorkflowRuleConsentService(self.db).review(
            ctx or self.ctx, self.workflow.id, version_id
        )

    async def give(
        self, version_id: uuid.UUID, ctx: AuthContext | None = None
    ) -> WorkflowRuleConsents:
        return await WorkflowRuleConsentService(self.db).give(
            ctx or self.ctx,
            self.workflow.id,
            version_id,
            to(await self.review(version_id, ctx)),
        )

    async def released(self, version_id: uuid.UUID | None) -> set[str]:
        """The tools a run of the version would call without asking."""
        book = await rules_now(self.db, self.org.id, workflow_version_id=version_id)
        return {consent.tool for consent in book.consents}

    async def agent(self, name: str = "Writer", **spec: Any) -> AgentVersion:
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
        return version

    async def member(self, *permissions: Perm) -> AuthContext:
        user = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        self.db.add(user)
        await self.db.flush()
        return AuthContext(
            user_id=user.id,
            organization_id=self.org.id,
            role=CUSTOM_ROLE,
            role_perms=dict.fromkeys(permissions, Scope.ALL),
        )


def to(review: WorkflowRuleConsents, *items: WorkflowRuledTool) -> RuleConsentCreate:
    """A consent to every listed tool, or to these."""
    return RuleConsentCreate.model_validate(
        {
            "review_token": review.review_token,
            "tools": [
                {"rule_id": item.rule_id, "tool": item.tool, "connection_id": item.connection_id}
                for item in items or review.items
            ],
        }
    )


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
    db.add(OrganizationMember(organization_id=org.id, user_id=owner.id, role="owner"))
    mail = McpConnection(
        organization_id=org.id,
        scope="org",
        purpose="mcp",
        name="mail",
        label="Mail",
        url="https://mail.example/mcp",
        is_enabled=True,
        visibility="org",
        last_tools=[
            {"name": "send", "description": "Send"},
            {"name": "read", "description": "Read", "read_only": True},
        ],
    )
    workflow = Workflow(
        organization_id=org.id,
        owner_user_id=owner.id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Replies",
        status=WorkflowStatus.DRAFT.value,
        draft_graph={},
    )
    db.add_all([mail, workflow])
    await db.flush()
    ctx = AuthContext(user_id=owner.id, organization_id=org.id, role="owner")
    return World(db, ctx, org, workflow, mail)


class TestPublishing:
    async def test_a_consent_sent_along_holds_for_the_new_version(self, world: World) -> None:
        rule_id = await world.rule()
        await world.draft(world.send("Answer"))
        listed = await world.drafted()
        [item] = listed.items
        assert (item.rule_id, item.tool, item.connection_id) == (rule_id, "send", world.mail.id)
        assert (item.account_name, item.server_address) == ("Mail (mail)", "mail.example")
        assert [(step.name, step.asks_anyway) for step in item.steps] == [("Answer", False)]
        assert item.consent is None and listed.can_consent

        version_id = await world.publish(to(listed))

        assert await world.released(version_id) == {"send"}
        assert await world.released(None) == set()
        [kept] = (await world.review(version_id)).items
        assert kept.consent is not None and kept.consent.in_force
        assert kept.consent.consented_by_user_id == world.ctx.user_id
        entry = (
            await world.db.scalars(
                select(AppAdminAuditLog).where(AppAdminAuditLog.action == "tool_rule.consent_given")
            )
        ).one()
        assert entry.details is not None
        assert entry.details["workflow_version_id"] == str(version_id)
        assert entry.details["workflow_id"] == str(world.workflow.id)
        assert "trigger_id" not in entry.details

    async def test_the_next_version_needs_its_own(self, world: World) -> None:
        await world.rule()
        await world.draft(world.send())
        first = await world.publish(to(await world.drafted()))

        second = await world.publish()

        assert await world.released(first) == {"send"}
        assert await world.released(second) == set()

    @pytest.mark.parametrize(
        ("case", "field"),
        [
            ("no-permission", "rule_consents"),
            ("api-key", "rule_consents"),
            ("setting-off", "rule_consents"),
            ("rule-changed", "rule_consents.review_token"),
            ("draft-changed", "rule_consents.review_token"),
            ("asks-every-time", "rule_consents.tools"),
        ],
    )
    async def test_a_consent_that_cannot_be_given_publishes_nothing(
        self, world: World, case: str, field: str
    ) -> None:
        rule_id = await world.rule(every_time=case == "asks-every-time")
        await world.draft(world.send())
        consents = to(await world.drafted())
        ctx = world.ctx
        if case == "no-permission":
            ctx = await world.member(Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_EDIT)
        elif case == "api-key":
            ctx = AuthContext(
                user_id=world.ctx.user_id,
                organization_id=world.org.id,
                role="owner",
                api_key_id=uuid.uuid4(),
                key_scopes=frozenset(Perm),
            )
        elif case == "setting-off":
            world.org.chat_may_waive_approvals = False
        elif case == "rule-changed":
            await ToolRuleService(world.db).update(
                world.ctx,
                rule_id,
                OrganizationToolRuleSpec.model_validate(
                    {
                        "decision": "ask",
                        "tool": {"source": "mcp", "connection_id": world.mail.id, "tool": None},
                    }
                ),
            )
        elif case == "draft-changed":
            await world.draft(world.send(), world.send())
        await world.db.commit()

        with pytest.raises(ValidationError) as refused:
            await world.publish(consents, ctx)
        await world.db.rollback()

        assert refused.value.details is not None
        assert [problem["field"] for problem in refused.value.details["fields"]] == [field]
        assert await world.db.scalar(select(func.count()).select_from(WorkflowVersion)) == 0
        assert await world.db.scalar(select(func.count()).select_from(ToolRuleConsent)) == 0

    async def test_publishing_without_consents_leaves_the_tool_asking(self, world: World) -> None:
        await world.rule()
        await world.draft(world.send())

        assert await world.released(await world.publish()) == set()


class TestWhatIsListed:
    @pytest.mark.parametrize(
        ("tool", "approval", "asks"),
        [
            ("send", "none", False),
            ("send", "writes", True),
            ("send", "all", True),
            ("read", "writes", False),
            ("read", "all", True),
        ],
    )
    async def test_a_step_that_asks_for_itself_is_marked(
        self, world: World, tool: str, approval: str, asks: bool
    ) -> None:
        await world.rule({"source": "mcp", "connection_id": world.mail.id, "tool": None})
        await world.draft(world.send(tool=tool, approval=approval))

        [item] = (await world.drafted()).items

        assert item.tool == tool
        assert [step.asks_anyway for step in item.steps] == [asks]

    async def test_one_tool_names_every_step_that_calls_it(self, world: World) -> None:
        await world.rule()
        first, second = world.send("First"), world.send(approval="all")
        await world.draft(first, second)

        [item] = (await world.drafted()).items

        assert [(step.node_id, step.name, step.asks_anyway) for step in item.steps] == [
            (first.id, "First", False),
            (second.id, "Call an MCP tool", True),
        ]

    async def test_a_tool_no_rule_covers_and_a_disabled_step_are_left_out(
        self, world: World
    ) -> None:
        await world.rule()
        off = world.send().model_copy(update={"disabled": True})
        await world.draft(world.send(tool="read"), off)

        assert (await world.drafted()).items == []

    async def test_a_native_step_is_the_agents_tool(self, world: World) -> None:
        await world.rule(GMAIL)
        version_id = await _published(
            world, _step("integration.gmail.search_threads", account="personal")
        )

        [item] = (await world.review(version_id)).items

        assert (item.source, item.capability_id) == ("capability", "gmail")
        assert (item.tool, item.connection_id) == ("gmail_search_threads", None)
        await world.give(version_id)
        assert await world.released(version_id) == {"gmail_search_threads"}

    async def test_a_python_step_counts_with_the_actions_its_code_calls(self, world: World) -> None:
        await world.rule({"source": "mcp", "connection_id": world.mail.id, "tool": None})
        action = {"connection_id": str(world.mail.id), "approval": "none"}
        version_id = await _published(
            world,
            _step(
                "code.python.actions",
                actions={
                    "send_it": {"type": "mcp.call", "config": {**action, "tool": "send"}},
                    "read_it": {"type": "mcp.call", "config": {**action, "tool": "read"}},
                    "flags": {"type": "debug.echo", "config": {"message": "hi"}},
                },
                resolved_tools={
                    "workflow__mcp_call": {"type": "mcp.call", "direct": True},
                },
                code="send_it(arguments={})\nflags()",
            ),
        )

        listed = await world.review(version_id)

        assert [item.tool for item in listed.items] == ["send"]
        assert listed.open_steps == []

    @pytest.mark.parametrize("picks", ["mcp.call", "agent.run"])
    async def test_a_python_step_that_picks_its_tool_as_it_runs_is_named(
        self, world: World, picks: str
    ) -> None:
        await world.rule()
        step = _step(
            "code.python.actions",
            "Script",
            resolved_tools={
                "pick": {"type": picks, "direct": True},
                "gmail": {"type": "integration.gmail.search_threads", "direct": True},
            },
            code="pick(tool='send')\npick(tool='read')\ngmail()",
        )
        version_id = await _published(world, world.send("Answer"), step)

        listed = await world.review(version_id)

        assert [[known.name for known in item.steps] for item in listed.items] == [["Answer"]]
        assert [(known.node_id, known.name) for known in listed.open_steps] == [(step.id, "Script")]

    async def test_a_setting_bound_to_an_earlier_step_does_not_break_the_list(
        self, world: World
    ) -> None:
        await world.rule()
        version_id = await _published(world, _step("http.request"), world.send())

        assert [item.tool for item in (await world.review(version_id)).items] == ["send"]

    async def test_an_agent_step_counts_with_its_delegates(self, world: World) -> None:
        await world.rule()
        helper = await world.agent(
            "Helper", mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id, approval="none")]
        )
        lead = await world.agent(
            "Lead",
            capabilities=[CapabilityBindingSpec(id="subagents")],
            subagents=[SubagentRef(agent_id=helper.agent_id, agent_version_id=helper.id)],
            mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id, approval="all")],
        )
        version_id = await _published(
            world,
            _step(
                "agent.run",
                "Write",
                agent={"agent_id": str(lead.agent_id), "version_id": str(lead.id)},
            ),
        )

        listed = await world.review(version_id)

        [item] = listed.items
        assert item.tool == "send" and not listed.follows_published_agent
        # The lead asks about it, though its helper would not.
        assert [(step.name, step.asks_anyway) for step in item.steps] == [("Write", True)]

    async def test_a_step_that_follows_the_published_agent_says_so(self, world: World) -> None:
        await world.rule()
        writer = await world.agent(
            mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id, approval="none")]
        )
        version_id = await _published(
            world,
            _step("agent.run", agent={"agent_id": str(writer.agent_id), "follow_live": True}),
        )

        listed = await world.review(version_id)

        assert listed.follows_published_agent
        assert [item.tool for item in listed.items] == ["send"]

    async def test_an_agent_configured_in_the_step_counts(self, world: World) -> None:
        await world.rule()
        inline = AgentSpec(
            name="Inline",
            mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id, approval="none")],
        ).model_dump(mode="json")
        version_id = await _published(world, _step("agent.run", inline=inline))

        assert [item.tool for item in (await world.review(version_id)).items] == ["send"]

    @pytest.mark.parametrize("wrong", [{"name": 1}, {"capabilities": [{"id": "gone"}]}])
    async def test_a_step_that_cannot_be_read_leaves_the_others_listed(
        self, world: World, wrong: dict[str, Any]
    ) -> None:
        await world.rule()
        broken = await world.agent(
            mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id, approval="none")]
        )
        broken.spec = broken.spec | wrong
        version_id = await _published(
            world,
            _step("agent.run", agent={"agent_id": str(broken.agent_id), "follow_live": True}),
            _step("integration.gone.step"),
            world.send(),
        )

        [item] = (await world.review(version_id)).items

        assert (item.tool, len(item.steps)) == ("send", 1)

    @pytest.mark.parametrize("gone", ["agent", "connection", "publisher"])
    async def test_what_is_gone_offers_nothing_and_breaks_nothing(
        self, world: World, gone: str
    ) -> None:
        await world.rule()
        writer = await world.agent(
            mcp_servers=[OrgMcpServerRef(connection_id=world.mail.id, approval="none")]
        )
        step = (
            _step("agent.run", agent={"agent_id": str(uuid.uuid4()), "follow_live": True})
            if gone == "agent"
            else world.send()
            if gone == "connection"
            else _step(
                "agent.run",
                agent={"agent_id": str(writer.agent_id), "version_id": str(writer.id)},
            )
        )
        version_id = await _published(world, step, publisher=gone != "publisher")
        if gone == "connection":
            world.mail.is_enabled = False
            await world.db.flush()

        listed = await world.review(version_id)

        # The organization's own connection does not need the publisher.
        assert [item.tool for item in listed.items] == (["send"] if gone == "publisher" else [])


async def _published(world: World, *steps: NodeInstance, publisher: bool = True) -> uuid.UUID:
    """A version of these steps, without what publishing checks of accounts and models."""
    await world.draft(*steps)
    version = WorkflowVersion(
        workflow_id=world.workflow.id,
        organization_id=world.org.id,
        version=1,
        graph=world.workflow.draft_graph,
        published_by_user_id=world.ctx.user_id if publisher else None,
    )
    world.db.add(version)
    await world.db.flush()
    return version.id


class TestAfterwards:
    async def test_somebody_who_may_not_publish_gives_and_takes_back(self, world: World) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish()
        approver = await world.member(Perm.WORKFLOWS_VIEW, Perm.APPROVALS_DECIDE)

        [given] = (await world.give(version_id, approver)).items

        assert given.consent is not None
        assert given.consent.consented_by_user_id == approver.user_id
        assert await world.released(version_id) == {"send"}

        await WorkflowRuleConsentService(world.db).revoke(
            approver, world.workflow.id, version_id, given.consent.id
        )

        assert await world.released(version_id) == set()
        [item] = (await world.review(version_id)).items
        assert item.consent is None

    async def test_giving_twice_keeps_the_first(self, world: World) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish(to(await world.drafted()))
        before = (await world.review(version_id)).items[0].consent

        after = (await world.give(version_id)).items[0].consent

        assert before is not None and after is not None and before.id == after.id

    async def test_a_consent_to_a_tool_that_is_gone_can_be_taken_back(self, world: World) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish(to(await world.drafted()))
        world.mail.is_enabled = False
        await world.db.flush()

        [item] = (await world.review(version_id)).items

        assert not item.offered and item.steps == [] and item.consent is not None

    async def test_a_stale_list_and_a_tool_not_in_it_are_refused(self, world: World) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish()
        listed = await world.review(version_id)
        service = WorkflowRuleConsentService(world.db)

        with pytest.raises(ConflictError):
            await service.give(
                world.ctx,
                world.workflow.id,
                version_id,
                to(listed).model_copy(update={"review_token": "0" * 64}),
            )
        other = listed.items[0].model_copy(update={"tool": "read"})
        with pytest.raises(BadRequestError):
            await service.give(world.ctx, world.workflow.id, version_id, to(listed, other))

    @pytest.mark.parametrize(
        ("permissions", "error"),
        [
            ((), NotFoundError),
            ((Perm.WORKFLOWS_VIEW,), AuthorizationError),
            ((Perm.APPROVALS_DECIDE,), NotFoundError),
        ],
    )
    async def test_who_may_not_read_the_list(
        self, world: World, permissions: tuple[Perm, ...], error: type[Exception]
    ) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish()

        with pytest.raises(error):
            await world.review(version_id, await world.member(*permissions))

    @pytest.mark.parametrize("perm", [Perm.WORKFLOWS_EDIT, Perm.TOOL_RULES_MANAGE])
    async def test_who_reads_it_and_may_not_consent(self, world: World, perm: Perm) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish()
        reader = await world.member(Perm.WORKFLOWS_VIEW, perm)

        listed = await world.review(version_id, reader)

        assert not listed.can_consent and listed.consent_blocked_reason == "permission"
        with pytest.raises(AuthorizationError):
            await world.give(version_id, reader)

    async def test_a_version_is_reached_through_its_own_workflow_and_organization(
        self, world: World
    ) -> None:
        await world.rule()
        await world.draft(world.send())
        version_id = await world.publish()
        other = Workflow(
            organization_id=world.org.id,
            owner_user_id=world.ctx.user_id,
            slug=f"wf-{uuid.uuid4().hex[:8]}",
            name="Other",
            draft_graph={},
        )
        world.db.add(other)
        await world.db.flush()
        service = WorkflowRuleConsentService(world.db)

        with pytest.raises(NotFoundError):
            await service.review(world.ctx, other.id, version_id)
        stranger = AuthContext(
            user_id=world.ctx.user_id, organization_id=uuid.uuid4(), role="owner"
        )
        with pytest.raises(NotFoundError):
            await service.review(stranger, world.workflow.id, version_id)
