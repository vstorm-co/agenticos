"""An organization's tool rules against a real database.

What only Postgres can say: that a rule outlives the connection it is about and
still covers the server, that one naming nothing or too much is not storable, and
that a consent goes with its rule, its routine and any change to the rule.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.agents.tool_rules import RuleInForce, ToolSource, applying, decision_of, server_address
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.db.models.organization_tool_rule import OrganizationToolRule, ToolRuleConsent
from app.db.models.user import User
from app.repositories import organization_tool_rule
from app.schemas.mcp_connection import (
    McpFieldTemplate,
    McpFieldTemplateRead,
    McpPersonalField,
    OrgMcpConnectionUpdate,
)
from app.schemas.tool_rules import OrganizationToolRuleSpec, ToolRuleRead, ToolRuleUpdate
from app.services import mcp_connection as mcp_connection_module
from app.services import tool_rules as tool_rules_module
from app.services.mcp_catalog import BY_KEY
from app.services.mcp_connection import McpConnectionService
from app.services.tool_rules import ToolRuleService, rules_in_force

pytestmark = [pytest.mark.anyio, pytest.mark.security]

MAIL_URL = "https://mail.example/mcp"
WAREHOUSE_URL = "https://warehouse.example/api/mcp"
SNOWFLAKE = {"source": "mcp", "catalog_key": "snowflake"}
SEND = {
    "name": "send",
    "description": "Send a message",
    "input_schema": {
        "type": "object",
        "properties": {
            "to": {"type": "array", "items": {"type": "string"}},
            "retries": {"type": "integer"},
        },
    },
}
OUTSIDE = {"arguments": ["to"], "test": "emails_outside", "values": ["acme.com"]}


@pytest.fixture(autouse=True)
def _any_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # The address check resolves the host; these servers are never called.
    async def checked(url: str, **_kwargs: object) -> str:
        return url

    monkeypatch.setattr(mcp_connection_module, "validate_mcp_url", checked)


async def _org(db) -> AuthContext:
    owner = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", is_active=True)
    db.add(owner)
    await db.flush()
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
        is_personal=False,
    )
    db.add(org)
    await db.flush()
    return AuthContext(user_id=owner.id, organization_id=org.id, role="owner")


async def _mail(db, ctx: AuthContext, **fields: Any) -> McpConnection:
    values: dict[str, Any] = {
        "name": "mail",
        "url": MAIL_URL,
        "last_tools": [SEND],
        "scope": "org",
        "purpose": "mcp",
    }
    connection = McpConnection(organization_id=ctx.organization_id, **(values | fields))
    db.add(connection)
    await db.flush()
    return connection


async def _agent(db, ctx: AuthContext, **spec: Any) -> Agent:
    agent = Agent(
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        slug=f"agent-{uuid.uuid4().hex[:8]}",
        name="Support",
        draft_spec={"name": "Support", **spec},
    )
    db.add(agent)
    await db.flush()
    return agent


def _spec(tool: dict[str, Any], **fields: Any) -> OrganizationToolRuleSpec:
    return OrganizationToolRuleSpec.model_validate({"decision": "ask", "tool": tool, **fields})


def _on(connection: McpConnection, tool: str | None = "send") -> dict[str, Any]:
    return {"source": "mcp", "connection_id": connection.id, "tool": tool}


async def _audited(db, action: str) -> dict[str, Any]:
    entry = await db.scalar(select(AppAdminAuditLog).where(AppAdminAuditLog.action == action))
    assert entry is not None
    return entry.details


async def _consent(db, rule: ToolRuleRead, ctx: AuthContext) -> AgentTrigger:
    agent = await _agent(db, ctx)
    routine = AgentTrigger(
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        created_by_user_id=ctx.user_id,
        prompt="Send the report",
        interval_seconds=3600,
        next_fire_at=datetime.now(UTC),
    )
    db.add(routine)
    await db.flush()
    db.add(
        ToolRuleConsent(
            organization_id=ctx.organization_id,
            rule_id=rule.id,
            routine_id=routine.id,
            intent_hash="0" * 64,
            tool="send",
            consented_by_user_id=ctx.user_id,
        )
    )
    await db.flush()
    return routine


async def _consents(db) -> int:
    return await db.scalar(select(func.count()).select_from(ToolRuleConsent)) or 0


def _fields(refused: pytest.ExceptionInfo[BadRequestError]) -> list[str]:
    return [problem["field"] for problem in refused.value.details["fields"]]


class TestWritingARule:
    async def test_a_rule_on_a_connection_is_kept_and_audited_whole(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)

        rule = await ToolRuleService(db).create(
            ctx, _spec(_on(mail), when=[OUTSIDE], every_time=True)
        )

        assert (rule.server_name, rule.server_addresses) == ("mail", ["mail.example"])
        assert rule.warnings == []
        assert rule.every_time
        assert rule.created_by_user_id == ctx.user_id
        listed = await ToolRuleService(db).list(ctx)
        assert listed.items == [rule]
        details = await _audited(db, "tool_rule.created")
        assert details["rule"]["when"] == [OUTSIDE]
        assert details["rule"]["tool"]["connection_id"] == str(mail.id)
        assert details["server_name"] == "mail"

    @pytest.mark.parametrize(
        ("tool", "field"),
        [
            ({"source": "capability", "capability_id": "nope"}, "tool.capability.capability_id"),
            (
                {"source": "capability", "capability_id": "web_research", "tool": "nope"},
                "tool.capability.tool",
            ),
            ({"source": "platform", "tool": "nope"}, "tool.platform.tool"),
            ({"source": "mcp", "connection_id": str(uuid.uuid4())}, "tool.mcp.connection_id"),
            ({"source": "mcp", "catalog_key": "no-such-service"}, "tool.mcp.catalog_key"),
        ],
    )
    async def test_a_rule_about_nothing_is_refused_on_its_field(self, db, tool, field):
        ctx = await _org(db)

        with pytest.raises(BadRequestError) as refused:
            await ToolRuleService(db).create(ctx, _spec(tool))

        assert _fields(refused) == [field]

    async def test_another_organization_s_connection_does_not_exist_here(self, db):
        ctx, other = await _org(db), await _org(db)
        theirs = await _mail(db, other)

        with pytest.raises(BadRequestError) as refused:
            await ToolRuleService(db).create(ctx, _spec(_on(theirs)))

        assert _fields(refused) == ["tool.mcp.connection_id"]

    async def test_a_connection_the_writer_cannot_reach_is_answered_like_a_missing_one(self, db):
        ctx = await _org(db)
        theirs = await _mail(db, ctx, visibility="private")
        writer = AuthContext(
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            role=CUSTOM_ROLE,
            role_perms={Perm.TOOL_RULES_MANAGE: Scope.ALL},
        )

        with pytest.raises(BadRequestError) as refused:
            await ToolRuleService(db).create(writer, _spec(_on(theirs)))

        assert _fields(refused) == ["tool.mcp.connection_id"]

    async def test_an_argument_the_tool_does_not_take_is_refused(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        when = [{"arguments": ["to", "too", "retries"], "test": "matches", "values": ["x"]}]

        with pytest.raises(BadRequestError) as refused:
            await ToolRuleService(db).create(ctx, _spec(_on(mail), when=when))

        assert _fields(refused) == ["when.0.arguments.1", "when.0.arguments.2"]

    async def test_an_organization_has_a_limited_number_of_rules(self, db, monkeypatch):
        ctx, other = await _org(db), await _org(db)
        monkeypatch.setattr(tool_rules_module, "MAX_RULES", 1)
        await ToolRuleService(db).create(ctx, _spec({"source": "platform"}))

        with pytest.raises(BadRequestError):
            await ToolRuleService(db).create(ctx, _spec({"source": "platform"}))

        await ToolRuleService(db).create(other, _spec({"source": "platform"}))


class TestWhatAReaderIsTold:
    @pytest.mark.parametrize(
        ("tool", "when", "warnings"),
        [
            ({"source": "platform"}, [], []),
            (
                {"source": "platform", "tool": "invite_member"},
                [{"arguments": ["email"], "test": "emails_outside", "values": ["acme.com"]}],
                [],
            ),
            ({"source": "capability", "capability_id": "web_research"}, [], ["runs_locally"]),
            (
                {"source": "mcp", "catalog_key": "notion", "tool": "search"},
                [{"arguments": ["query"], "test": "matches", "values": ["x"]}],
                ["tool_unchecked", "arguments_unchecked"],
            ),
        ],
    )
    async def test_what_could_not_be_checked_is_said(self, db, tool, when, warnings):
        ctx = await _org(db)

        rule = await ToolRuleService(db).create(ctx, _spec(tool, when=when))

        assert rule.warnings == warnings

    async def test_a_server_that_was_never_asked_for_its_tools(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx, last_tools=None)
        rules = ToolRuleService(db)

        assert (await rules.create(ctx, _spec(_on(mail)))).warnings == ["tool_unchecked"]
        assert (await rules.create(ctx, _spec(_on(mail, None)))).warnings == []

    async def test_a_tool_the_connection_does_not_list_is_saved_and_said(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)

        created = await rules.create(ctx, _spec(_on(mail, "archive")))

        assert created.warnings == ["tool_unknown"]
        [kept] = (await rules.list(ctx)).items
        assert (kept.id, kept.tool.tool) == (created.id, "archive")

    async def test_the_schema_is_read_within_a_limit_for_all_rules(self, db, monkeypatch):
        monkeypatch.setattr("app.agents.tool_rules.MAX_RULES_WORK", 500)
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)

        for _ in range(50):
            created = await rules.create(ctx, _spec(_on(mail), when=[OUTSIDE]))
            assert created.warnings == []

        listed = (await rules.list(ctx)).items
        assert [one.warnings for one in listed] == [["arguments_unchecked"]] * 50

    async def test_a_tool_the_server_renamed_and_an_argument_it_dropped(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(_on(mail), when=[OUTSIDE]))

        mail.last_tools = [
            SEND | {"input_schema": {"type": "object", "properties": {"recipients": {}}}}
        ]
        await db.flush()
        assert (await rules.list(ctx)).items[0].warnings == ["argument_unknown"]

        mail.last_tools = [SEND | {"name": "send_message"}]
        await db.flush()
        assert (await rules.list(ctx)).items[0].warnings == ["tool_unknown"]

    async def test_a_capability_this_version_no_longer_has(self, db, monkeypatch):
        ctx = await _org(db)
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec({"source": "capability", "capability_id": "web_research"}))
        monkeypatch.setattr(tool_rules_module, "all_capabilities", list)

        assert (await rules.list(ctx)).items[0].warnings == ["tool_unknown"]


class TestChangingARule:
    async def test_the_audit_holds_the_rule_before_and_after(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail), when=[OUTSIDE], every_time=True))

        changed = await rules.update(ctx, rule.id, ToolRuleUpdate(decision="deny", when=[]))

        assert (changed.decision, changed.when, changed.every_time) == ("deny", [], False)
        assert changed.tool == rule.tool
        details = await _audited(db, "tool_rule.updated")
        assert details["rule_before"]["when"] == [OUTSIDE]
        assert details["rule_before"]["decision"] == "ask"
        assert details["rule_after"]["when"] == []
        assert details["rule_after"]["decision"] == "deny"

    async def test_a_rule_moves_to_another_tool(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail)))

        changed = await rules.update(
            ctx,
            rule.id,
            ToolRuleUpdate.model_validate({"tool": {"source": "platform", "tool": None}}),
        )

        assert changed.tool.source == "platform"
        assert changed.server_name is None

    async def test_conditions_do_not_stay_on_a_rule_about_a_whole_server(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail), when=[OUTSIDE]))

        with pytest.raises(BadRequestError) as refused:
            await rules.update(
                ctx, rule.id, ToolRuleUpdate.model_validate({"tool": _on(mail, None)})
            )

        assert _fields(refused) == ["tool.mcp.tool"]
        with pytest.raises(BadRequestError) as refused:
            await rules.update(
                ctx,
                rule.id,
                ToolRuleUpdate.model_validate({"tool": _on(mail, None), "when": [OUTSIDE]}),
            )
        assert _fields(refused) == ["when"]

    async def test_conditions_that_do_not_fit_the_new_tool_are_refused_on_the_tool(self, db):
        ctx = await _org(db)
        ping = {"name": "ping", "input_schema": {"type": "object", "properties": {}}}
        mail = await _mail(db, ctx, last_tools=[SEND, ping])
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail), when=[OUTSIDE]))

        with pytest.raises(BadRequestError) as refused:
            await rules.update(
                ctx, rule.id, ToolRuleUpdate.model_validate({"tool": _on(mail, "ping")})
            )

        assert _fields(refused) == ["tool.mcp.tool"]

    async def test_a_refusing_rule_cannot_ask_every_time(self, db):
        ctx = await _org(db)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec({"source": "platform"}, decision="deny"))

        with pytest.raises(BadRequestError) as refused:
            await rules.update(ctx, rule.id, ToolRuleUpdate(every_time=True))

        assert _fields(refused) == ["every_time"]

    async def test_new_conditions_are_checked_and_old_ones_are_left_alone(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail), when=[OUTSIDE]))
        mail.last_tools = [SEND | {"input_schema": {"type": "object", "properties": {}}}]
        await db.flush()

        changed = await rules.update(ctx, rule.id, ToolRuleUpdate(decision="deny"))
        assert changed.warnings == ["argument_unknown"]
        with pytest.raises(BadRequestError):
            await rules.update(
                ctx, rule.id, ToolRuleUpdate.model_validate({"when": [OUTSIDE, OUTSIDE]})
            )

    async def test_another_organization_s_rule_is_not_found(self, db):
        ctx, other = await _org(db), await _org(db)
        rules = ToolRuleService(db)
        theirs = await rules.create(other, _spec({"source": "platform"}))

        with pytest.raises(NotFoundError):
            await rules.update(ctx, theirs.id, ToolRuleUpdate(decision="deny"))
        with pytest.raises(NotFoundError):
            await rules.delete(ctx, theirs.id)
        assert (await rules.list(ctx)).items == []

    async def test_a_deleted_rule_is_audited_whole(self, db):
        ctx = await _org(db)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec({"source": "platform", "tool": "invite_member"}))

        await rules.delete(ctx, rule.id)

        assert (await rules.list(ctx)).items == []
        details = await _audited(db, "tool_rule.deleted")
        assert details["rule"]["tool"] == {"source": "platform", "tool": "invite_member"}


class TestConsents:
    async def test_a_change_to_the_rule_ends_them(self, db):
        ctx = await _org(db)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec({"source": "platform"}))
        await _consent(db, rule, ctx)

        await rules.update(ctx, rule.id, ToolRuleUpdate(decision="ask"))
        assert await _consents(db) == 1

        await rules.update(ctx, rule.id, ToolRuleUpdate(every_time=True))
        assert await _consents(db) == 0
        entries = await db.scalars(
            select(AppAdminAuditLog).where(AppAdminAuditLog.action == "tool_rule.updated")
        )
        assert [entry.details["consents_ended"] for entry in entries] == [1]

    async def test_they_go_with_the_rule_and_with_the_routine(self, db):
        ctx = await _org(db)
        rules = ToolRuleService(db)
        first = await rules.create(ctx, _spec({"source": "platform"}))
        second = await rules.create(ctx, _spec({"source": "platform", "tool": "invite_member"}))
        await _consent(db, first, ctx)
        routine = await _consent(db, second, ctx)

        await rules.delete(ctx, first.id)
        assert await _consents(db) == 1
        await db.delete(routine)
        await db.flush()
        assert await _consents(db) == 0

    async def test_one_is_kept_per_tool_and_routine(self, db):
        ctx = await _org(db)
        rule = await ToolRuleService(db).create(ctx, _spec({"source": "platform"}))
        routine = await _consent(db, rule, ctx)

        db.add(
            ToolRuleConsent(
                organization_id=ctx.organization_id,
                rule_id=rule.id,
                routine_id=routine.id,
                intent_hash="1" * 64,
                tool="send",
            )
        )
        with pytest.raises(IntegrityError, match="uq_tool_rule_consent"):
            await db.flush()

    @pytest.mark.parametrize(
        ("fields", "constraint"),
        [
            ({}, "ck_tool_rule_consent_target"),
            ({"routine": True}, "ck_tool_rule_consent_intent"),
        ],
    )
    async def test_one_names_what_it_was_given_for(self, db, fields, constraint):
        ctx = await _org(db)
        rule = await ToolRuleService(db).create(ctx, _spec({"source": "platform"}))
        routine = await _consent(db, rule, ctx) if fields else None

        db.add(
            ToolRuleConsent(
                organization_id=ctx.organization_id,
                rule_id=rule.id,
                routine_id=routine and routine.id,
                tool="read",
            )
        )
        with pytest.raises(IntegrityError, match=constraint):
            await db.flush()


class TestTheServerARuleIsAbout:
    @staticmethod
    def _decides(rules: list[RuleInForce], url: str, tool: str = "send") -> str | None:
        source = ToolSource("mcp", addresses=frozenset({server_address(url)}))
        return decision_of(applying(rules, source, tool, {}, parameters=None))

    @staticmethod
    async def _change(db, ctx: AuthContext, connection: McpConnection, **fields: Any) -> None:
        await McpConnectionService(db).update_for_org(
            ctx, connection_id=connection.id, data=OrgMcpConnectionUpdate(**fields)
        )

    @staticmethod
    async def _publish(
        db,
        ctx: AuthContext,
        url: str,
        current: McpFieldTemplateRead | None = None,
        *,
        name: str = "CRM",
    ) -> McpFieldTemplateRead:
        """The organization's own service, published first or changed."""
        token = McpPersonalField(name="TOKEN", label="Token", header="X-Crm-Token")
        published = await McpConnectionService(db).publish_template(
            ctx,
            "crm",
            McpFieldTemplate(name=name, url=url, personal_fields=(token,)),
            current and current.field_revision,
        )
        assert published is not None
        return published

    async def test_a_rule_stays_on_the_server_after_its_connection_is_deleted(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail), decision="deny"))
        moved = "https://mail.example:8443/mcp"
        await self._change(db, ctx, mail, url=moved, name="post")

        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, moved) == "deny"
        assert self._decides(in_force, MAIL_URL) == "deny"

        await McpConnectionService(db).delete_for_org(ctx, connection_id=mail.id)

        assert self._decides(await rules_in_force(db, ctx.organization_id), moved) == "deny"
        [listed] = (await rules.list(ctx)).items
        assert (listed.warnings, listed.server_name) == (["server_removed"], "post")
        assert listed.server_addresses == ["mail.example:8443"]
        assert listed.former_addresses == ["mail.example"]
        changed = await rules.update(
            ctx, rule.id, ToolRuleUpdate.model_validate({"when": [OUTSIDE]})
        )
        assert changed.when[0].values == ["acme.com"]
        assert changed.former_addresses == listed.former_addresses

    async def test_a_connection_moved_away_before_it_is_deleted_lifts_nothing(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        await ToolRuleService(db).create(ctx, _spec(_on(mail, None), decision="deny"))

        await self._change(db, ctx, mail, url="https://parked.example/mcp")
        await McpConnectionService(db).delete_for_org(ctx, connection_id=mail.id)

        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, MAIL_URL) == "deny"
        assert self._decides(in_force, "https://parked.example/mcp") == "deny"

    async def test_every_host_a_connection_was_at_stays_covered(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(_on(mail), decision="deny"))

        for host in ("b", "c", "b", "d"):
            await self._change(db, ctx, mail, url=f"https://{host}.example/mcp")

        in_force = await rules_in_force(db, ctx.organization_id)
        for host in ("mail", "b", "c", "d"):
            assert self._decides(in_force, f"https://{host}.example/sse") == "deny"
        [listed] = (await rules.list(ctx)).items
        assert listed.server_addresses == ["d.example"]
        assert listed.former_addresses == ["mail.example", "c.example", "b.example"]

    async def test_a_server_left_for_another_path_of_its_host_stays_covered_whole(self, db):
        ctx = await _org(db)
        crm = await _mail(db, ctx, url="https://gate.example/crm")
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(_on(crm, None), decision="deny"))

        await self._change(db, ctx, crm, url="https://gate.example/status")
        crm.last_tools = [{"name": "ping"}]
        await db.flush()

        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, "https://gate.example/crm", "delete_customer") == "deny"
        assert self._decides(in_force, "https://gate.example/crm/v2", "send") == "deny"
        assert self._decides(in_force, "https://gate.example/books", "book_invoice") is None

    async def test_other_changes_to_a_connection_leave_the_rule_as_it_was(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(_on(mail, None), decision="deny"))

        await self._change(db, ctx, mail, name="post", url=MAIL_URL)

        [listed] = (await rules.list(ctx)).items
        assert (listed.server_name, listed.former_addresses) == ("post", [])
        row = await db.get(OrganizationToolRule, listed.id)
        assert len(row.servers) == 1

    async def test_the_oldest_addresses_go_first_and_the_one_it_was_written_for_never(
        self, db, monkeypatch
    ):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        monkeypatch.setattr(organization_tool_rule, "MAX_SERVERS_LEFT", 2)
        await ToolRuleService(db).create(ctx, _spec(_on(mail), decision="deny"))

        for host in ("b", "c", "d", "e"):
            await self._change(db, ctx, mail, url=f"https://{host}.example/mcp")

        in_force = await rules_in_force(db, ctx.organization_id)
        covered = [
            host
            for host in ("mail", "b", "c", "d", "e")
            if self._decides(in_force, f"https://{host}.example/mcp")
        ]
        assert covered == ["mail", "c", "d", "e"]

    async def test_only_the_rules_about_the_connection_follow_it(self, db):
        ctx = await _org(db)
        mail, wiki = await _mail(db, ctx), await _mail(db, ctx, name="wiki")
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(_on(wiki)))
        await rules.create(ctx, _spec({"source": "platform"}))

        await self._change(db, ctx, mail, url="https://b.example/mcp")

        assert [rule.former_addresses for rule in (await rules.list(ctx)).items] == [[], []]

    async def test_a_rule_keeps_the_hosts_until_it_names_another_server(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx, last_tools=None)
        wiki = await _mail(db, ctx, name="wiki", url="https://wiki.example/mcp")
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail)))
        await self._change(db, ctx, mail, url="https://b.example/mcp")

        async def on(connection: McpConnection, tool: str) -> ToolRuleRead:
            change = ToolRuleUpdate.model_validate({"tool": _on(connection, tool)})
            return await rules.update(ctx, rule.id, change)

        assert (await on(mail, "read")).former_addresses == ["mail.example"]
        moved = await on(wiki, "send")
        assert (moved.server_addresses, moved.former_addresses) == (["wiki.example"], [])

    async def test_a_rule_about_a_server_takes_from_its_host_the_tools_it_has(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        await ToolRuleService(db).create(ctx, _spec(_on(mail, None), decision="deny"))
        beside = "https://mail.example/books/mcp"

        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, beside) == "deny"
        assert self._decides(in_force, beside, "book_invoice") is None

        for unknown in ([], None):
            mail.last_tools = unknown
            await db.flush()
            in_force = await rules_in_force(db, ctx.organization_id)
            assert self._decides(in_force, beside, "book_invoice") == "deny"

        mail.last_tools = [{"name": "ping"}]
        await db.flush()
        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, beside) == "deny"
        assert self._decides(in_force, beside, "book_invoice") is None

    async def test_another_account_at_the_same_address_is_covered_whole(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        await ToolRuleService(db).create(ctx, _spec(_on(mail, None), decision="deny"))

        in_force = await rules_in_force(db, ctx.organization_id)

        for url in (MAIL_URL, "https://mail.example/sse"):
            assert self._decides(in_force, url, "delete_record") == "deny"

    async def test_a_host_of_the_catalog_is_covered_whole(self, db):
        ctx = await _org(db)
        notion = await _mail(db, ctx, url="https://mcp.notion.com/mcp")
        await ToolRuleService(db).create(ctx, _spec(_on(notion, None), decision="deny"))

        in_force = await rules_in_force(db, ctx.organization_id)

        assert self._decides(in_force, "https://mcp.notion.com/v2", "delete_page") == "deny"

    async def test_a_rule_widened_to_the_whole_server_learns_its_tools(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        rules = ToolRuleService(db)
        rule = await rules.create(ctx, _spec(_on(mail), decision="deny"))
        beside = "https://mail.example/books/mcp"

        await rules.update(ctx, rule.id, ToolRuleUpdate.model_validate({"tool": _on(mail, None)}))

        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, beside) == "deny"
        assert self._decides(in_force, beside, "book_invoice") is None

    async def test_a_catalog_rule_covers_the_service_s_host(self, db):
        ctx = await _org(db)
        crm = await self._publish(db, ctx, "https://crm.example/mcp")
        rules = ToolRuleService(db)
        for named, host in (("notion", "mcp.notion.com"), (crm.key, "crm.example")):
            tool = {"source": "mcp", "catalog_key": named}
            rule = await rules.create(ctx, _spec(tool, decision="deny"))
            assert (rule.server_addresses, rule.former_addresses) == ([host], [])

        in_force = await rules_in_force(db, ctx.organization_id)

        assert self._decides(in_force, "https://mcp.notion.com/sse") == "deny"
        assert self._decides(in_force, "https://crm.example/sse") == "deny"
        assert self._decides(in_force, "https://other.example/mcp") is None

    async def test_a_service_the_catalog_has_at_another_host_now_stays_covered(
        self, db, monkeypatch
    ):
        ctx = await _org(db)
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec({"source": "mcp", "catalog_key": "notion"}, decision="deny"))
        moved = replace(BY_KEY["notion"], url="https://notion.example/mcp")
        monkeypatch.setitem(BY_KEY, "notion", moved)

        in_force = await rules_in_force(db, ctx.organization_id)

        for host in ("mcp.notion.com", "notion.example"):
            assert self._decides(in_force, f"https://{host}/sse") == "deny"
        [listed] = (await rules.list(ctx)).items
        assert listed.server_addresses == ["notion.example"]
        assert listed.former_addresses == ["mcp.notion.com"]

    async def test_an_organization_s_own_service_moved_or_withdrawn_lifts_nothing(self, db):
        ctx = await _org(db)
        crm = await self._publish(db, ctx, "https://crm.example/mcp")
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec({"source": "mcp", "catalog_key": crm.key}, decision="deny"))

        crm = await self._publish(db, ctx, "https://crm.example/mcp", crm, name="Customers")
        [listed] = (await rules.list(ctx)).items
        assert listed.former_addresses == []
        crm = await self._publish(db, ctx, "https://b.example/mcp", crm)
        [listed] = (await rules.list(ctx)).items
        assert (listed.server_addresses, listed.former_addresses) == (
            ["b.example"],
            ["crm.example"],
        )
        crm = await self._publish(db, ctx, "https://c.example/mcp", crm)
        await McpConnectionService(db).publish_template(ctx, "crm", None, crm.field_revision)

        in_force = await rules_in_force(db, ctx.organization_id)
        for host in ("crm", "b", "c"):
            assert self._decides(in_force, f"https://{host}.example/sse") == "deny"
        [listed] = (await rules.list(ctx)).items
        assert (listed.server_name, listed.server_addresses) == ("CRM", ["c.example"])

    @staticmethod
    async def _warehouse(db, ctx: AuthContext, **fields: Any) -> McpConnection:
        """A shared connection to a service whose address differs for each customer."""
        assert not BY_KEY["snowflake"].url
        values = {"name": "warehouse", "url": WAREHOUSE_URL, "catalog_key": "snowflake"}
        return await _mail(db, ctx, **(values | fields))

    async def test_a_service_without_an_address_is_where_the_shared_connections_are(self, db):
        ctx = await _org(db)
        await self._warehouse(db, ctx)
        away = "https://eu.warehouse.example/mcp"
        await self._warehouse(db, ctx, name="eu", url=away, is_enabled=False)

        rule = await ToolRuleService(db).create(ctx, _spec(SNOWFLAKE, decision="deny"))

        assert rule.server_name == BY_KEY["snowflake"].name
        assert {*rule.server_addresses} == {"warehouse.example", "eu.warehouse.example"}
        in_force = await rules_in_force(db, ctx.organization_id)
        # As for a rule on a connection: every tool at its path, the known ones at another.
        books = "https://warehouse.example/books/mcp"
        assert self._decides(in_force, WAREHOUSE_URL, "drop_table") == "deny"
        assert self._decides(in_force, away, "drop_table") == "deny"
        assert self._decides(in_force, books, "send") == "deny"
        assert self._decides(in_force, books, "book_invoice") is None

    async def test_a_shared_connection_that_leaves_lifts_nothing(self, db):
        ctx = await _org(db)
        warehouse = await self._warehouse(db, ctx)
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(SNOWFLAKE, decision="deny"))

        await self._change(db, ctx, warehouse, url="https://b.example/mcp")
        [listed] = (await rules.list(ctx)).items
        assert listed.server_addresses == ["b.example"]
        assert listed.former_addresses == ["warehouse.example"]
        await McpConnectionService(db).delete_for_org(ctx, connection_id=warehouse.id)

        in_force = await rules_in_force(db, ctx.organization_id)
        for url in (WAREHOUSE_URL, "https://b.example/mcp"):
            assert self._decides(in_force, url, "drop_table") == "deny"
        [listed] = (await rules.list(ctx)).items
        assert listed.server_name == BY_KEY["snowflake"].name

    async def test_a_shared_connection_to_a_service_at_another_host_is_covered_there(self, db):
        ctx = await _org(db)
        await self._warehouse(db, ctx, catalog_key="notion")

        rule = await ToolRuleService(db).create(
            ctx, _spec(SNOWFLAKE | {"catalog_key": "notion"}, decision="deny")
        )

        assert rule.server_addresses == ["mcp.notion.com", "warehouse.example"]
        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, WAREHOUSE_URL) == "deny"

    async def test_only_the_organization_s_shared_servers_say_where_a_service_is(self, db):
        """Any member could otherwise name another server as the service, and block it."""
        ctx, other = await _org(db), await _org(db)
        await self._warehouse(db, other)
        for fields in (
            {"scope": "user", "user_id": ctx.user_id},
            {"purpose": "portal", "portal_key": "snowflake"},
            {"catalog_key": None},
        ):
            await self._warehouse(db, ctx, name=uuid.uuid4().hex, **fields)

        rule = await ToolRuleService(db).create(ctx, _spec(SNOWFLAKE, decision="deny"))

        assert (rule.server_addresses, rule.former_addresses) == ([], [])
        in_force = await rules_in_force(db, ctx.organization_id)
        assert self._decides(in_force, WAREHOUSE_URL) is None

    async def test_one_organization_s_rules_are_not_another_s(self, db):
        ctx, other = await _org(db), await _org(db)
        await ToolRuleService(db).create(ctx, _spec(_on(await _mail(db, ctx)), decision="deny"))

        assert await rules_in_force(db, other.organization_id) == []


class TestTheRulesOfAnAgent:
    async def test_the_editor_learns_which_tools_are_covered_and_no_patterns(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx)
        second = await _mail(db, ctx, name="mail-eu")
        rules = ToolRuleService(db)
        for spec in (
            _spec(_on(mail), when=[OUTSIDE]),
            _spec({"source": "capability", "capability_id": "web_research"}, decision="deny"),
            _spec({"source": "capability", "capability_id": "web_fetch"}),
            _spec({"source": "platform", "tool": "invite_member"}),
            _spec({"source": "mcp", "catalog_key": "notion", "tool": "search"}),
            _spec({"source": "capability", "capability_id": "charts"}),
        ):
            await rules.create(ctx, spec)
        agent = await _agent(
            db,
            ctx,
            capabilities=[
                {"id": "web_research"},
                {
                    "id": "subagents",
                    "config": {
                        "inline": [
                            {
                                "name": "reader",
                                "description": "Reads pages",
                                "instructions": "Read.",
                                "capabilities": [{"id": "web_fetch"}],
                            }
                        ]
                    },
                },
            ],
            mcp_servers=[
                {"account": "organization", "connection_id": str(second.id)},
                {"account": "organization", "connection_id": str(uuid.uuid4())},
                {"account": "personal", "catalog_key": "notion"},
                {"account": "platform"},
            ],
        )

        answer = await rules.for_agent(ctx, agent.id)

        covered = {
            item.connection_id or item.catalog_key or item.capability_id or item.source: (
                item.tool,
                item.decision,
                item.conditional,
            )
            for item in answer.items
        }
        assert covered == {
            second.id: ("send", "ask", True),
            "web_research": (None, "deny", False),
            "web_fetch": (None, "ask", False),
            "platform": ("invite_member", "ask", False),
            "notion": ("search", "ask", False),
        }
        assert "acme.com" not in answer.model_dump_json()
        assert answer.total == 5

    async def test_a_rule_about_a_server_names_its_tools_on_another_connection(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx, last_tools=[SEND, {"name": "read"}])
        second = await _mail(db, ctx, name="mail-eu", url="https://mail.example/eu/mcp")
        rules = ToolRuleService(db)
        await rules.create(ctx, _spec(_on(mail, None)))
        agent = await _agent(
            db,
            ctx,
            mcp_servers=[
                {"account": "organization", "connection_id": str(one.id)} for one in (mail, second)
            ],
        )

        answer = await rules.for_agent(ctx, agent.id)

        assert [(item.connection_id, item.tool) for item in answer.items] == [
            (mail.id, None),
            (second.id, "read"),
            (second.id, "send"),
        ]

    async def test_an_agent_the_caller_may_not_read_is_not_found(self, db):
        ctx, other = await _org(db), await _org(db)
        agent = await _agent(db, other)

        with pytest.raises(NotFoundError):
            await ToolRuleService(db).for_agent(ctx, agent.id)


class TestWhatIsStorable:
    @pytest.mark.parametrize(
        ("fields", "constraint"),
        [
            ({"decision": "allow", "source": "platform"}, "ck_tool_rule_decision"),
            ({"source": "capability"}, "ck_tool_rule_source"),
            ({"source": "mcp"}, "ck_tool_rule_source"),
            ({"source": "platform", "capability_id": "web_research"}, "ck_tool_rule_source"),
            ({"source": "mcp", "connection_id": uuid.uuid4()}, "ck_tool_rule_servers"),
            ({"source": "platform", "servers": [{}]}, "ck_tool_rule_servers"),
            ({"source": "platform", "conditions": [OUTSIDE]}, "ck_tool_rule_conditions"),
            (
                {"source": "platform", "decision": "deny", "every_time": True},
                "ck_tool_rule_every_time",
            ),
        ],
    )
    async def test_a_row_that_says_too_little_or_too_much_is_refused(self, db, fields, constraint):
        ctx = await _org(db)
        row = OrganizationToolRule(
            organization_id=ctx.organization_id, **({"decision": "ask", "conditions": []} | fields)
        )
        assert "tool=None" in repr(row)
        db.add(row)
        with pytest.raises(IntegrityError, match=constraint):
            await db.flush()

    def test_a_consent_says_what_it_is(self):
        assert "tool=send" in repr(ToolRuleConsent(tool="send"))
