"""What the form of a tool rule is given to choose from."""

import time
import uuid
from dataclasses import replace
from typing import Any

import pytest

from app.agents.tool_rules import (
    ToolRuleCondition,
    argument_problems,
    arguments_unchecked,
    tool_arguments,
)
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.db.models.mcp_connection import McpConnection
from app.db.models.resource_grant import ResourceGrant
from app.schemas.mcp_connection import McpFieldTemplate, McpPersonalField
from app.schemas.tool_rules import RuleToolSource
from app.services.capability_contracts import tool_contracts
from app.services.mcp_catalog import BY_KEY
from app.services.mcp_connection import McpConnectionService
from app.services.tool_rule_choices import ToolRuleChoiceService
from app.services.tool_rules import ToolRuleService, platform_tools
from tests.integration.test_tool_rule_reach import _counted
from tests.integration.test_tool_rules import _any_url as _any_url
from tests.integration.test_tool_rules import _mail, _org, _spec

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _writer(ctx: AuthContext) -> AuthContext:
    """Somebody who may write rules and nothing else."""
    return replace(ctx, role=CUSTOM_ROLE, role_perms={Perm.TOOL_RULES_MANAGE: Scope.ALL})


async def _offered(db, ctx: AuthContext) -> list[RuleToolSource]:
    return (await ToolRuleChoiceService(db).list(ctx)).items


async def _connections(db, ctx: AuthContext) -> list[str | None]:
    return [item.name for item in await _offered(db, ctx) if item.connection_id is not None]


class TestConnections:
    async def test_its_tools_and_what_a_condition_can_compare(self, db):
        ctx = await _org(db)
        mail = await _mail(db, ctx, catalog_key="gmail")

        [item] = [one for one in await _offered(db, _writer(ctx)) if one.connection_id == mail.id]

        assert item.model_dump() == {
            "source": "mcp",
            "capability_id": None,
            "connection_id": mail.id,
            "catalog_key": "gmail",
            "name": "mail",
            "server_address": "mail.example",
            "tools": [
                {
                    "tool": "send",
                    "description": "Send a message",
                    "arguments": [{"name": "to", "type": "text", "values": []}],
                    "arguments_incomplete": False,
                }
            ],
        }

    async def test_nothing_of_the_address_but_the_host(self, db):
        ctx = await _org(db)
        await _mail(db, ctx, url="https://mail.example:8443/k-51f0/mcp?key=s3cr3t")

        [item] = [one for one in await _offered(db, ctx) if one.connection_id is not None]

        assert item.server_address == "mail.example:8443"
        assert not any(part in item.model_dump_json() for part in ("k-51f0", "s3cr3t"))

    async def test_one_that_was_never_tested_has_no_known_tools(self, db):
        ctx = await _org(db)
        await _mail(db, ctx, last_tools=None)
        await _mail(db, ctx, name="empty", last_tools=[])

        found = {item.name: item.tools for item in await _offered(db, ctx) if item.connection_id}

        assert found == {"mail": None, "empty": []}

    async def test_a_tool_that_describes_little(self, db):
        ctx = await _org(db)
        described = {
            "name": "find",
            "description": "\n Find a file.\n\n Slow.",
            "input_schema": None,
        }
        await _mail(db, ctx, last_tools=[described, {"name": "ping"}])

        [item] = [one for one in await _offered(db, ctx) if one.connection_id is not None]

        assert item.tools is not None
        assert [(tool.tool, tool.description) for tool in item.tools] == [
            ("find", "Find a file."),
            ("ping", ""),
        ]
        assert all(tool.arguments == [] and tool.arguments_incomplete for tool in item.tools)

    async def test_only_what_the_organization_shares_with_the_caller(self, db):
        ctx, other = await _org(db), await _org(db)
        await _mail(db, ctx, name="everybody")
        restricted = await _mail(db, ctx, name="restricted", visibility="private")
        own = McpConnection(
            name="own", url="https://own.example/mcp", scope="user", user_id=ctx.user_id
        )
        db.add(own)
        await _mail(db, ctx, name="grant", purpose="portal", portal_key="github")
        await _mail(db, other, name="elsewhere")

        assert await _connections(db, ctx) == ["everybody", "restricted"]
        writer = replace(_writer(ctx), user_id=other.user_id)
        assert await _connections(db, writer) == ["everybody"]
        assert "own" not in [item.name for item in await _offered(db, ctx)]

        db.add(
            ResourceGrant(
                organization_id=ctx.organization_id,
                subject_user_id=other.user_id,
                resource_type="mcp_connection",
                resource_id=restricted.id,
                level="use",
            )
        )
        await db.flush()
        assert await _connections(db, writer) == ["everybody", "restricted"]

    @pytest.mark.parametrize(
        ("shape", "values"),
        [
            ({"anyOf": [{}] * 2_000}, []),
            ({"enum": [f"v{number:04}" for number in range(1_300)]}, None),
        ],
        ids=["variants", "values"],
    )
    async def test_a_server_cannot_make_the_list_slow_or_long(self, db, shape, values):
        ctx = await _org(db)
        before = len((await ToolRuleChoiceService(db).list(ctx)).model_dump_json())
        fields = {f"f{number}": {"$ref": "#/$defs/E"} for number in range(330)}
        schema = {"type": "object", "properties": fields, "$defs": {"E": shape}}
        tools = [{"name": f"t{number}", "input_schema": schema} for number in range(20)]
        await _mail(db, ctx, name="long", last_tools=tools)
        await _mail(db, ctx)
        started = time.perf_counter()

        listed = await ToolRuleChoiceService(db).list(ctx)

        assert time.perf_counter() - started < 2
        assert len(listed.model_dump_json()) - before < 100_000
        found = {item.name: item.tools or [] for item in listed.items if item.connection_id}
        assert len(found["long"]) == 20
        for tool in found["long"]:
            assert tool.arguments
            assert tool.arguments_incomplete
            assert all(argument.values == values for argument in tool.arguments)
        [send] = found["mail"]
        assert [argument.name for argument in send.arguments] == ["to"]
        assert not send.arguments_incomplete

    async def test_the_limit_is_for_the_tools_of_all_connections(self, db, monkeypatch):
        monkeypatch.setattr("app.services.tool_rule_choices.MAX_CONNECTIONS_WORK", 100)
        ctx = await _org(db)

        async def known() -> list[bool]:
            return [
                bool(tool.arguments) and not tool.arguments_incomplete
                for item in await _offered(db, ctx)
                if item.connection_id
                for tool in item.tools or []
            ]

        await _mail(db, ctx)
        assert await known() == [True]
        for number in range(24):
            await _mail(db, ctx, name=f"mail-{number}")
        assert await known() == [False] * 25

        assert any(
            tool.arguments
            for item in await _offered(db, ctx)
            if item.source != "mcp"
            for tool in item.tools or []
        )

    async def test_twelve_cost_as_many_queries_as_two(self, db):
        ctx = await _org(db)
        writer = _writer(ctx)
        for number in range(2):
            await _mail(db, ctx, name=f"mail-{number}", visibility="private")
        with _counted(db) as few:
            await _offered(db, writer)
        for number in range(10):
            await _mail(db, ctx, name=f"more-{number}", visibility="private")
        with _counted(db) as many:
            await _offered(db, writer)

        assert few
        assert len(many) == len(few)


class TestTheRest:
    async def test_the_services_of_the_catalog_and_the_organization_s_own(self, db):
        ctx, other = await _org(db), await _org(db)
        token = McpPersonalField(name="TOKEN", label="Token", header="X-Crm-Token")
        template = McpFieldTemplate(
            name="CRM", url="https://crm.example/k-51f0/mcp", personal_fields=(token,)
        )
        crm = await McpConnectionService(db).publish_template(ctx, "crm", template, None)
        assert crm is not None

        found = {item.catalog_key: item for item in await _offered(db, ctx) if item.catalog_key}

        assert found.keys() == BY_KEY.keys() | {crm.key}
        assert (found[crm.key].name, found[crm.key].server_address) == ("CRM", "crm.example")
        assert "k-51f0" not in found[crm.key].model_dump_json()
        assert found["snowflake"].server_address is None
        assert all(item.tools is None for item in found.values())
        assert crm.key not in [item.catalog_key for item in await _offered(db, other)]

    async def test_the_tools_of_capabilities_and_of_the_platform(self, db):
        items = await _offered(db, await _org(db))

        research = next(item for item in items if item.capability_id == "web_research")
        assert (research.source, research.name) == ("capability", "Web search")
        assert all(item.tools for item in items if item.source == "capability")
        [platform] = [item for item in items if item.source == "platform"]
        assert (platform.name, platform.server_address) == (None, None)
        invite = next(tool for tool in platform.tools or [] if tool.tool == "invite_member")
        assert invite.description
        assert "email" in [argument.name for argument in invite.arguments]

    async def test_a_tool_whose_arguments_nothing_describes(self, db, monkeypatch):
        async def none() -> dict[str, Any]:
            return {}

        monkeypatch.setattr("app.services.tool_rule_choices.tool_contracts", none)

        items = await _offered(db, await _org(db))

        research = next(item for item in items if item.capability_id == "web_research")
        assert research.tools
        assert all(tool.description and tool.arguments == [] for tool in research.tools)
        assert all(tool.arguments_incomplete for tool in research.tools)

    async def test_a_rule_can_name_every_source_and_its_tools(self, db):
        ctx = await _org(db)
        await _mail(db, ctx)
        rules = ToolRuleService(db)

        for item in await _offered(db, _writer(ctx)):
            named = {"connection_id": item.connection_id} if item.connection_id else {}
            if item.capability_id:
                named = {"capability_id": item.capability_id}
            elif item.catalog_key and not item.connection_id:
                named = {"catalog_key": item.catalog_key}
            selector = {"source": item.source, **named}
            for tool in [None, *(item.tools or [])[:1]]:
                await rules.created(ctx, _spec(selector | {"tool": tool and tool.tool}))


async def test_every_argument_of_a_real_tool_can_be_compared() -> None:
    contracts = [one for found in (await tool_contracts()).values() for one in found.values()]
    seen = 0
    for contract in (*contracts, *platform_tools().values()):
        listed = tool_arguments(contract.parameters)
        assert listed == tool_arguments(contract.parameters, 1_000_000)
        for argument in listed.listed:
            is_text = argument.kind == "text"
            name = argument.path if is_text else f"{argument.path}.{uuid.uuid4().hex}"
            when = [ToolRuleCondition(arguments=[name], test="matches", values=["x"])]
            assert argument_problems(when, contract.parameters) == []
            assert arguments_unchecked(when, contract.parameters) is not is_text
            seen += 1
    assert seen > 500
