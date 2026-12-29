"""An organization's tool rules met by the steps of a workflow that call a tool themselves.

Driven through the dispatcher against a real database, with the tool server and the
product's service stood in for: what is proved is whether the call is made, who is asked,
and what the run records.
"""

import uuid
from collections.abc import AsyncIterator, Coroutine, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.agents.tool_rules import server_address
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.group import Group, GroupMember
from app.db.models.mcp_connection import McpConnection
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_tool_rule import ToolRuleConsent
from app.db.models.user import User
from app.db.models.workflow import WorkflowVersion
from app.db.models.workflow_approval import WorkflowApproval, WorkflowApprovalStatus
from app.db.models.workflow_run import (
    DispatchOutbox,
    NodeAttempt,
    NodeRun,
    WorkflowRun,
    WorkflowRunMode,
)
from app.repositories import workflow_approval as approval_repo
from app.schemas.tool_rules import OrganizationToolRuleSpec
from app.services.integrations import IntegrationService
from app.services.tool_rules import ToolRuleService
from app.services.workflow_execution import approvals as approvals_service
from app.services.workflow_execution.approvals import WorkflowApprovalService
from app.services.workflow_execution.facade import WorkflowExecutionService
from app.services.workflow_stats import WorkflowStatsService
from app.workflows.contracts.io import Binding, LiteralValue
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from app.workflows.nodes.mcp_call import _handler as mcp_node
from tests.integration.workflow_run_support import (
    SeededRun,
    drive,
    node_statuses,
    seed_member,
    seed_run,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ARGUMENTS = {"to": "ada@example.com", "text": "Hello"}
SCHEMA = {
    "type": "object",
    "properties": {"to": {"type": "string"}, "text": {"type": "string"}},
    "additionalProperties": False,
}


def _node(definition_id: str, config: dict[str, Any] | None = None) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
    )


def _edge(source: NodeInstance, target: NodeInstance) -> Edge:
    return Edge(
        id=uuid.uuid4(),
        source_node_id=source.id,
        source_port="out",
        target_node_id=target.id,
        target_port="in",
    )


@dataclass
class Workflow:
    """One step that calls a tool, between the input and an echo that shows it went on."""

    seeded: SeededRun
    step: NodeInstance
    after: NodeInstance
    mail: McpConnection
    wakes: list[Coroutine[Any, Any, None]]
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    named: list[AuthContext] = field(default_factory=list)
    """The approvers the step names."""
    fails: int = 0
    """How many calls the server breaks off before it answers one."""

    async def rule(self, decision: str = "ask", tool: Any = None, **fields: Any) -> uuid.UUID:
        about = tool or {"source": "mcp", "connection_id": self.mail.id, "tool": "send"}
        async with self.seeded.factory() as db:
            rule = await ToolRuleService(db).create(
                self.seeded.ctx,
                OrganizationToolRuleSpec.model_validate(
                    {"decision": decision, "tool": about, **fields}
                ),
            )
            await db.commit()
        return rule.id

    async def consent(self, rule_id: uuid.UUID, *, tool: str = "send", mcp: bool = True) -> None:
        """Publish the graph, run that version, and let `tool` run in it without asking."""
        async with self.seeded.factory() as db:
            version = WorkflowVersion(
                workflow_id=self.seeded.run.workflow_id,
                organization_id=self.seeded.org.id,
                version=1,
                graph=self.seeded.graph.model_dump(mode="json"),
                published_by_user_id=self.seeded.principal.id,
            )
            db.add(version)
            await db.flush()
            await db.execute(
                update(WorkflowRun)
                .where(WorkflowRun.id == self.seeded.run.id)
                .values(
                    workflow_version_id=version.id,
                    draft_graph_snapshot=None,
                    mode=WorkflowRunMode.REAL.value,
                )
            )
            await db.execute(
                update(Organization)
                .where(Organization.id == self.seeded.org.id)
                .values(chat_may_waive_approvals=True)
            )
            db.add(
                ToolRuleConsent(
                    organization_id=self.seeded.org.id,
                    rule_id=rule_id,
                    workflow_version_id=version.id,
                    tool=tool,
                    connection_id=self.mail.id if mcp else None,
                    server=asdict(server_address(self.mail.url)) if mcp else None,
                    consented_by_user_id=self.seeded.principal.id,
                )
            )
            await db.commit()

    async def run(self) -> dict[uuid.UUID, str]:
        await drive(self.seeded)
        return await node_statuses(self.seeded)

    async def asked(self) -> WorkflowApproval | None:
        async with self.seeded.factory() as db:
            return (
                await db.execute(
                    select(WorkflowApproval).where(
                        WorkflowApproval.workflow_run_id == self.seeded.run.id
                    )
                )
            ).scalar_one_or_none()

    async def answer(
        self, *, approved: bool, ctx: AuthContext | None = None, note: str | None = None
    ) -> None:
        request = await self.asked()
        assert request is not None
        async with self.seeded.factory() as db:
            await WorkflowApprovalService(db).decide(
                ctx or self.seeded.ctx, request.id, approved=approved, note=note
            )
            await db.commit()
        while self.wakes:
            await self.wakes.pop()

    async def error(self) -> dict[str, Any]:
        async with self.seeded.factory() as db:
            result = await db.scalar(
                select(NodeAttempt.result)
                .join(NodeRun, NodeRun.id == NodeAttempt.node_run_id)
                .where(
                    NodeRun.workflow_run_id == self.seeded.run.id,
                    NodeRun.node_instance_id == self.step.id,
                )
                .order_by(NodeAttempt.attempt_no.desc())
                .limit(1)
            )
        assert result is not None and result["effect_not_started"] is True
        return result["error"]


@pytest.fixture
def wakes(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Coroutine[Any, Any, None]]]:
    """The wakes a decision queues for after its commit, held for the test to run."""
    queued: list[Coroutine[Any, Any, None]] = []

    def hold(_session: object, coro: Coroutine[Any, Any, None], *, name: str) -> None:
        queued.append(coro)

    monkeypatch.setattr(approvals_service, "spawn_after_commit", hold)
    yield queued
    for coro in queued:
        coro.close()


@pytest.fixture
def workflow(engine: AsyncEngine, wakes: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Seeds a run whose step calls `send` on the organization's mail server, or Gmail."""

    async def seed(
        *, native: bool = False, python: bool = False, named: int = 0, **config: Any
    ) -> Workflow:
        member = await seed_member_with_mail(engine)
        principal, org, mail = member
        approvers = await _admins(engine, org, named)
        if approvers:
            config["approvers"] = [str(approver.user_id) for approver in approvers]
        call = {"connection_id": str(mail.id), "tool": "send", "approval": "none", **config}
        if native:
            step = _node("integration.gmail.search_threads", {"account": "personal"})
        elif python:
            step = _node(
                "code.python.actions",
                {
                    "actions": {"send": {"type": "mcp.call", "config": call}},
                    "code": f"send(arguments={ARGUMENTS!r})",
                },
            )
        else:
            step = _node("mcp.call", call)
        entry, after = _node("core.input"), _node("debug.echo", {"message": "went on"})
        seeded = await seed_run(
            engine,
            WorkflowGraph(
                entry_node_id=entry.id,
                nodes=(entry, step, after),
                edges=(_edge(entry, step), _edge(step, after)),
                bindings=()
                if python
                else (
                    Binding(
                        target_node_id=step.id,
                        target_field="query" if native else "arguments",
                        source=LiteralValue(value={"q": "in:inbox"} if native else ARGUMENTS),
                    ),
                ),
            ),
            member=(principal, org),
        )
        state = Workflow(seeded, step, after, mail, wakes, named=approvers)

        class _Session:
            async def list_tools(self) -> ListToolsResult:
                return ListToolsResult(
                    tools=[
                        Tool(
                            name="send",
                            input_schema=SCHEMA,
                            annotations=ToolAnnotations(read_only_hint=False),
                        )
                    ]
                )

            async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
                if state.fails:
                    state.fails -= 1
                    raise TimeoutError
                state.sent.append((name, arguments))
                return CallToolResult(content=[TextContent(type="text", text="Sent")])

        @asynccontextmanager
        async def session(*_args: object, **_options: object) -> AsyncIterator[_Session]:
            yield _Session()

        async def operation(_self: object, *args: str, **kwargs: Any) -> dict[str, Any]:
            state.sent.append(("search_threads", kwargs["query"]))
            return {"threads": []}

        monkeypatch.setattr(mcp_node, "mcp_session", session)
        monkeypatch.setattr(IntegrationService, "run", operation)
        return state

    return seed


async def seed_member_with_mail(
    engine: AsyncEngine,
) -> tuple[User, Organization, McpConnection]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        principal, org = await seed_member(db)
        mail = McpConnection(
            organization_id=org.id,
            scope="org",
            purpose="mcp",
            name="mail",
            url="https://mail.example/mcp",
            is_enabled=True,
            visibility="org",
            last_tools=[{"name": "send", "description": "Send", "input_schema": SCHEMA}],
        )
        db.add(mail)
        await db.commit()
    return principal, org, mail


async def _admins(engine: AsyncEngine, org: Organization, count: int) -> list[AuthContext]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        users = [
            User(email=f"{uuid.uuid4().hex}@example.com", is_active=True) for _ in range(count)
        ]
        db.add_all(users)
        await db.flush()
        db.add_all(
            OrganizationMember(organization_id=org.id, user_id=user.id, role="admin")
            for user in users
        )
        await db.commit()
    return [AuthContext(user_id=user.id, organization_id=org.id, role="admin") for user in users]


GMAIL = {"source": "capability", "capability_id": "gmail", "tool": "gmail_search_threads"}


@pytest.mark.parametrize("native", [False, True], ids=["mcp", "native"])
async def test_a_refused_call_fails_the_step_with_nothing_sent(workflow, native):
    flow = await workflow(native=native)
    await flow.rule("deny", GMAIL if native else None)

    statuses = await flow.run()

    assert statuses[flow.step.id] == "failed" and flow.after.id not in statuses
    error = await flow.error()
    assert error["code"] == "TOOL_DENIED_BY_ORGANIZATION"
    assert error["details"] == {"tool": "gmail_search_threads" if native else "send"}
    assert flow.sent == []
    assert await flow.asked() is None


@pytest.mark.parametrize("native", [False, True], ids=["mcp", "native"])
async def test_a_rule_that_asks_parks_a_step_that_never_asks_until_somebody_approves(
    workflow, native
):
    flow = await workflow(native=native)
    await flow.rule(tool=GMAIL if native else None)

    assert (await flow.run())[flow.step.id] == "waiting"

    request = await flow.asked()
    assert request is not None and request.required_by_org and not request.standing
    assert request.approver_user_ids == [] and request.approver_group_ids == []
    assert ("in:inbox" if native else "ada@example.com") in (request.details or "")
    assert flow.sent == []
    async with flow.seeded.factory() as db:
        told = (await db.execute(select(Notification.recipient_user_id))).scalars().all()
    # Nobody is named, so whoever decides the organization's approvals is told.
    assert flow.seeded.principal.id in told

    await flow.answer(approved=True)
    statuses = await flow.run()

    assert statuses[flow.step.id] == "succeeded" and statuses[flow.after.id] == "succeeded"
    assert flow.sent == [("search_threads", {"q": "in:inbox"}) if native else ("send", ARGUMENTS)]


@pytest.mark.parametrize("native", [False, True], ids=["mcp", "native"])
async def test_a_call_somebody_rejects_is_not_made(workflow, native):
    flow = await workflow(native=native)
    await flow.rule(tool=GMAIL if native else None)
    await flow.run()

    await flow.answer(approved=False)

    assert (await flow.run())[flow.step.id] == "failed"
    assert (await flow.error())["code"] == (
        "INTEGRATION_CALL_REJECTED" if native else "MCP_CALL_REJECTED"
    )
    assert flow.sent == []


async def test_a_rule_written_after_the_approval_still_stops_the_call(workflow):
    flow = await workflow()
    await flow.rule()
    await flow.run()
    await flow.rule("deny")

    await flow.answer(approved=True)

    assert (await flow.run())[flow.step.id] == "failed"
    assert (await flow.error())["code"] == "TOOL_DENIED_BY_ORGANIZATION"
    assert flow.sent == []


async def test_a_condition_reads_the_arguments_that_are_sent(workflow):
    flow = await workflow(idempotency_key_argument="to")
    # The step's key takes the place of the address its author bound to `to`.
    await flow.rule(
        "deny", when=[{"arguments": ["to"], "test": "matches", "values": ["ada@example.com"]}]
    )

    assert (await flow.run())[flow.step.id] == "succeeded"
    assert flow.sent[0][1]["to"] != ARGUMENTS["to"]


@pytest.mark.parametrize("decision", ["deny", "ask"])
async def test_an_action_a_python_step_calls_meets_the_same_rules(workflow, decision):
    flow = await workflow(python=True)
    await flow.rule(decision)

    statuses = await flow.run()

    assert statuses[flow.step.id] == ("waiting" if decision == "ask" else "failed")
    assert flow.sent == []
    if decision == "ask":
        request = await flow.asked()
        assert request is not None and request.required_by_org
        await flow.answer(approved=True)
        assert (await flow.run())[flow.step.id] == "succeeded"
        assert flow.sent == [("send", ARGUMENTS)]


async def test_a_call_no_rule_covers_runs_and_records_no_request(workflow):
    flow = await workflow()
    await flow.rule(when=[{"arguments": ["to"], "test": "matches", "values": ["*@other.example"]}])

    assert (await flow.run())[flow.step.id] == "succeeded"
    assert await flow.asked() is None


class TestConsent:
    @pytest.mark.parametrize("native", [False, True], ids=["mcp", "native"])
    async def test_a_consent_for_the_version_lets_the_call_run_and_records_it(
        self, workflow, native
    ):
        flow = await workflow(native=native)
        rule_id = await flow.rule(tool=GMAIL if native else None)
        await flow.consent(
            rule_id, tool="gmail_search_threads" if native else "send", mcp=not native
        )

        assert (await flow.run())[flow.step.id] == "succeeded"

        assert len(flow.sent) == 1
        record = await flow.asked()
        assert record is not None and record.standing and record.required_by_org
        assert record.status == "approved"
        assert record.decided_by_user_id == flow.seeded.principal.id
        assert ("in:inbox" if native else "ada@example.com") in (record.details or "")

    async def test_the_run_and_the_queue_say_nobody_was_asked(self, workflow):
        flow = await workflow()
        await flow.consent(await flow.rule())
        await flow.run()

        async with flow.seeded.factory() as db:
            nodes = await WorkflowExecutionService(db).node_runs(
                flow.seeded.ctx, flow.seeded.run.id
            )
            decided = await WorkflowApprovalService(db).queue(
                flow.seeded.ctx, statuses=[WorkflowApprovalStatus.APPROVED]
            )
            today = datetime.now(UTC).date()
            stats = await WorkflowStatsService(db).approvals_summary(
                flow.seeded.ctx, first=today - timedelta(days=1), last=today + timedelta(days=1)
            )

        shown = next(node.approval for node in nodes.items if node.node_instance_id == flow.step.id)
        assert shown is not None and shown.standing and shown.required_by_org
        assert [(item.standing, item.required_by_org) for item in decided.items] == [(True, True)]
        assert stats.requests == 0

    async def test_a_draft_run_has_no_consents(self, workflow):
        flow = await workflow()
        rule_id = await flow.rule()
        await flow.consent(rule_id)
        async with flow.seeded.factory() as db:
            await db.execute(
                update(WorkflowRun)
                .where(WorkflowRun.id == flow.seeded.run.id)
                .values(
                    workflow_version_id=None,
                    draft_graph_snapshot=flow.seeded.graph.model_dump(mode="json"),
                )
            )
            await db.commit()

        assert (await flow.run())[flow.step.id] == "waiting"

    async def test_a_consent_does_not_answer_the_steps_own_approval(self, workflow):
        flow = await workflow(approval="writes")
        await flow.consent(await flow.rule())

        assert (await flow.run())[flow.step.id] == "waiting"

        request = await flow.asked()
        assert request is not None and request.status == "pending"
        assert not request.standing and not request.required_by_org
        assert request.decided_by_user_id is None and request.decided_at is None
        await flow.answer(approved=True)
        assert (await flow.run())[flow.step.id] == "succeeded"
        assert len(flow.sent) == 1

    async def test_a_step_that_asks_for_itself_records_no_standing_call(
        self, workflow, monkeypatch
    ):
        recorded = AsyncMock()
        monkeypatch.setattr(approval_repo, "create_standing", recorded)
        flow = await workflow(approval="writes")
        await flow.consent(await flow.rule())

        await flow.run()
        await flow.answer(approved=True)

        assert (await flow.run())[flow.step.id] == "succeeded"
        recorded.assert_not_awaited()

    @pytest.mark.parametrize("revoked", [False, True], ids=["consent-holds", "consent-revoked"])
    async def test_another_attempt_reads_the_consent_again(self, workflow, revoked):
        flow = await workflow(idempotency_key_argument="text")
        await flow.consent(await flow.rule())
        flow.fails = 1
        await flow.run()
        first = await flow.asked()
        assert first is not None and first.standing
        async with flow.seeded.factory() as db:
            if revoked:
                await db.execute(delete(ToolRuleConsent))
            await db.execute(update(DispatchOutbox).values(available_at=func.now()))
            await db.commit()

        statuses = await flow.run()

        # A step has one row: the call it recorded, or the request that row turned into.
        row = await flow.asked()
        assert row is not None and row.id == first.id
        if not revoked:
            assert statuses[flow.step.id] == "succeeded"
            assert row.standing and row.status == "approved"
            return
        assert statuses[flow.step.id] == "waiting"
        assert not row.standing and row.required_by_org and row.status == "pending"
        assert row.decided_by_user_id is None
        await flow.answer(approved=True)
        assert (await flow.run())[flow.step.id] == "succeeded"

    @pytest.mark.parametrize("change", ["revoked", "server", "setting"])
    async def test_a_consent_that_stopped_holding_asks_again(self, workflow, change):
        flow = await workflow()
        await flow.consent(await flow.rule())
        async with flow.seeded.factory() as db:
            if change == "revoked":
                await db.execute(delete(ToolRuleConsent))
            elif change == "server":
                await db.execute(
                    update(McpConnection)
                    .where(McpConnection.id == flow.mail.id)
                    .values(url="https://elsewhere.example/mcp")
                )
            else:
                await db.execute(update(Organization).values(chat_may_waive_approvals=False))
            await db.commit()
        if change == "server":
            # The rule follows the connection; the consent stays with the server it named.
            await flow.rule()

        assert (await flow.run())[flow.step.id] == "waiting"
        assert flow.sent == []


async def _named_who_no_longer_decides(flow: Workflow) -> AuthContext:
    """A plain member the step's request names, from when they still decided approvals."""
    async with flow.seeded.factory() as db:
        member = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        db.add(member)
        await db.flush()
        db.add(
            OrganizationMember(organization_id=flow.seeded.org.id, user_id=member.id, role="member")
        )
        await db.execute(update(WorkflowApproval).values(approver_user_ids=[str(member.id)]))
        await db.commit()
    return AuthContext(user_id=member.id, organization_id=flow.seeded.org.id, role="member")


async def test_a_members_own_request_is_not_theirs_to_answer_when_a_rule_asks(workflow):
    flow = await workflow()
    await flow.rule()
    await flow.run()
    theirs = await _named_who_no_longer_decides(flow)

    async with flow.seeded.factory() as db:
        assert (await WorkflowApprovalService(db).queue(theirs, statuses=[])).total == 0
    with pytest.raises(NotFoundError):
        await flow.answer(approved=True, ctx=theirs)
    assert flow.sent == []


async def _demote(flow: Workflow, person: AuthContext) -> AuthContext:
    async with flow.seeded.factory() as db:
        await db.execute(
            update(OrganizationMember)
            .where(OrganizationMember.user_id == person.user_id)
            .values(role="member")
        )
        await db.commit()
    return replace(person, role="member")


async def _told(flow: Workflow, person: AuthContext) -> int:
    async with flow.seeded.factory() as db:
        return await db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.recipient_user_id == person.user_id,
                Notification.event_type == "workflow_input_requested",
            )
        )


@pytest.mark.parametrize("answered", ["before-the-rule", "after-the-rule"])
async def test_a_rule_written_while_the_step_waits_needs_somebody_who_decides(workflow, answered):
    flow = await workflow(approval="all", named=1)
    await flow.run()
    theirs = await _demote(flow, flow.named[0])
    if answered == "after-the-rule":
        await flow.rule()
    await flow.answer(approved=True, ctx=theirs, note="Fine by me")
    if answered == "before-the-rule":
        await flow.rule()

    assert (await flow.run())[flow.step.id] == "waiting"

    assert flow.sent == []
    request = await flow.asked()
    assert request is not None
    assert (request.status, request.required_by_org) == ("pending", True)
    assert (request.decided_by_user_id, request.decided_at, request.note) == (None, None, None)
    assert request.approver_user_ids == []
    assert await _told(flow, flow.seeded.ctx) == 1
    async with flow.seeded.factory() as db:
        service = WorkflowApprovalService(db)
        assert (await service.queue(theirs, statuses=[])).total == 0
        [shown] = (await service.queue(flow.seeded.ctx, statuses=[], decidable=True)).items
        assert shown.can_decide
    with pytest.raises(NotFoundError):
        await flow.answer(approved=True, ctx=theirs)

    await flow.answer(approved=True)
    assert (await flow.run())[flow.step.id] == "succeeded"
    assert len(flow.sent) == 1


async def test_the_rule_asks_those_named_who_still_decide(workflow):
    flow = await workflow(approval="all", named=2)
    await flow.run()
    theirs = await _demote(flow, flow.named[0])
    await flow.rule()
    await flow.answer(approved=True, ctx=theirs)

    await flow.run()

    request = await flow.asked()
    assert request is not None
    assert request.approver_user_ids == [str(flow.named[1].user_id)]
    assert await _told(flow, flow.named[1]) == 2
    assert await _told(flow, flow.seeded.ctx) == 0


@pytest.mark.parametrize("role", ["admin", "member"])
async def test_the_rule_asks_a_named_group_only_while_somebody_in_it_decides(workflow, role):
    flow = await workflow(approval="all", named=1)
    await flow.run()
    theirs = await _demote(flow, flow.named[0])
    async with flow.seeded.factory() as db:
        lead = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
        group = Group(organization_id=flow.seeded.org.id, name="Reviewers")
        db.add_all([lead, group])
        await db.flush()
        db.add_all(
            [
                OrganizationMember(organization_id=flow.seeded.org.id, user_id=lead.id, role=role),
                GroupMember(group_id=group.id, user_id=lead.id, source="manual"),
            ]
        )
        await db.execute(update(WorkflowApproval).values(approver_group_ids=[str(group.id)]))
        await db.commit()
    await flow.rule()
    await flow.answer(approved=True, ctx=theirs)

    await flow.run()

    request = await flow.asked()
    assert request is not None and request.status == "pending"
    assert request.approver_group_ids == ([str(group.id)] if role == "admin" else [])


async def test_a_rule_written_while_the_step_waits_is_answered_by_who_decides(workflow):
    flow = await workflow(approval="all")
    await flow.run()
    await flow.rule()

    await flow.answer(approved=True)

    assert (await flow.run())[flow.step.id] == "succeeded"
    assert len(flow.sent) == 1


async def test_the_decision_is_audited_as_one_a_rule_needed(workflow):
    flow = await workflow()
    await flow.rule()
    await flow.run()
    await flow.answer(approved=True)

    async with flow.seeded.factory() as db:
        entry = (
            await db.execute(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "workflow_approval.approved"
                )
            )
        ).scalar_one()
    assert entry.details is not None and entry.details["required_by_org"] is True
