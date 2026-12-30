"""The route contract for an organization's tool rules.

The service is stubbed: under test is the wire shape, that a refused field is named
the way the form addresses it, and that organization keys do not reach the part that
is the console's own. What the rules do is `tests/integration/test_tool_rules.py`.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import AuthContext
from app.main import app
from app.schemas.tool_rules import (
    AgentToolRuleList,
    AgentToolRuleRead,
    ReachedTool,
    ReachedWork,
    RuleArgument,
    RuleTool,
    RuleToolSource,
    RuleToolSourceList,
    ToolRuleChange,
    ToolRuleCreate,
    ToolRulePreview,
    ToolRuleRead,
)

pytestmark = pytest.mark.anyio

CTX = AuthContext(organization_id=uuid4(), user_id=uuid4(), role="admin")
RULES = f"{settings.API_V1_STR}/tool-rules"
RULE = {
    "decision": "ask",
    "tool": {"source": "mcp", "connection_id": str(uuid4()), "tool": "send"},
    "when": [{"arguments": ["to"], "test": "emails_outside", "values": ["@Acme.com"]}],
}


@pytest.fixture
async def service() -> AsyncIterator[MagicMock]:
    service = MagicMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_tool_rule_service] = lambda: service
    app.dependency_overrides[deps.get_tool_rule_reach_service] = lambda: service
    app.dependency_overrides[deps.get_tool_rule_choice_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


@pytest.fixture
async def client(service: MagicMock) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_a_rule_comes_back_as_it_will_be_compared(
    client: AsyncClient, service: MagicMock
) -> None:
    async def create(_ctx: AuthContext, data: ToolRuleCreate) -> ToolRuleRead:
        return ToolRuleRead(**dict(data.rule()), id=uuid4(), created_at=datetime.now(UTC))

    service.create = create

    response = await client.post(RULES, json=RULE)

    assert response.status_code == 201
    body = response.json()
    assert body["tool"] == RULE["tool"] | {"catalog_key": None}
    assert body["when"][0]["values"] == ["acme.com"]
    assert (body["every_time"], body["warnings"]) == (False, [])


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"decision": "allow"}, "decision"),
        ({"tool": {"source": "mcp", "tool": "send"}}, "tool.mcp"),
        ({"tool": {"source": "platform"}}, "when"),
        ({"decision": "deny", "every_time": True}, "every_time"),
        (
            {"when": [{"arguments": ["to"], "test": "emails_outside", "values": ["acme"]}]},
            "when.0.values",
        ),
    ],
)
async def test_a_refused_rule_names_the_field(
    client: AsyncClient, change: dict[str, object], field: str
) -> None:
    response = await client.post(RULES, json=RULE | change)

    assert response.status_code == 422
    assert [problem["field"] for problem in response.json()["error"]["details"]["fields"]] == [
        field
    ]


async def test_the_rules_of_an_agent_are_read_from_its_own_address(
    client: AsyncClient, service: MagicMock
) -> None:
    covered = AgentToolRuleRead(
        source="capability",
        capability_id="web_research",
        tool=None,
        decision="deny",
        conditional=False,
    )
    service.for_agent = AsyncMock(return_value=AgentToolRuleList(items=[covered], total=1))
    agent_id = uuid4()

    response = await client.get(f"{settings.API_V1_STR}/agents/{agent_id}/tool-rules")

    assert response.status_code == 200
    assert response.json()["items"] == [covered.model_dump(mode="json")]
    service.for_agent.assert_awaited_once_with(CTX, agent_id)


async def test_what_a_rule_can_name_comes_with_the_arguments(
    client: AsyncClient, service: MagicMock
) -> None:
    argument = RuleArgument(name="priority", type="text", values=["low", "high"])
    zone = RuleArgument(name="zone", type="text", values=None)
    known = RuleToolSource(
        source="mcp",
        connection_id=uuid4(),
        name="mail",
        server_address="mail.example",
        tools=[
            RuleTool(
                tool="send",
                description="Send",
                arguments=[argument, zone],
                arguments_incomplete=True,
            )
        ],
    )
    unknown = RuleToolSource(source="mcp", catalog_key="notion", name="Notion", tools=None)
    service.list = AsyncMock(return_value=RuleToolSourceList(items=[known, unknown], total=2))

    response = await client.get(f"{RULES}/tools")

    assert response.status_code == 200
    first, second = response.json()["items"]
    assert first["tools"][0]["arguments"] == [
        {"name": "priority", "type": "text", "values": ["low", "high"]},
        {"name": "zone", "type": "text", "values": None},
    ]
    assert first["tools"][0]["arguments_incomplete"] is True
    assert (second["catalog_key"], second["tools"]) == ("notion", None)
    service.list.assert_awaited_once_with(CTX)


async def test_a_preview_says_what_the_rule_would_change(
    client: AsyncClient, service: MagicMock
) -> None:
    shown = ToolRulePreview(
        agents=2,
        items=[
            ReachedWork(
                kind="routine",
                id=uuid4(),
                name="Report",
                agent_id=uuid4(),
                agent_name="Reporter",
                review_token="a" * 64,
                suggested=False,
                not_suggested_reason="some_calls_ask_today",
                follows_published_agent=True,
                tools=[ReachedTool(name="send", account_name="mail")],
            )
        ],
        total=1,
        hidden=3,
        can_consent=True,
    )
    service.preview_new = AsyncMock(return_value=shown)
    service.preview_change = AsyncMock(return_value=shown)
    rule_id = uuid4()

    new = await client.post(f"{RULES}/preview", json=RULE)
    changed = await client.post(f"{RULES}/{rule_id}/preview", json={"decision": "deny"})

    assert new.status_code == changed.status_code == 200
    assert new.json() == changed.json() == shown.model_dump(mode="json")
    service.preview_change.assert_awaited_once_with(CTX, rule_id, ToolRuleChange(decision="deny"))


@pytest.mark.parametrize(
    "keep",
    [
        [{"kind": "watch", "id": str(uuid4()), "review_token": "a" * 64}],
        [{"kind": "routine", "id": str(uuid4()), "review_token": "short"}],
        [{"kind": "routine", "id": str(uuid4())}],
    ],
)
async def test_what_goes_on_is_named_as_the_preview_showed_it(
    client: AsyncClient, keep: list[dict[str, str]]
) -> None:
    assert (await client.post(RULES, json=RULE | {"keep": keep})).status_code == 422
    assert (await client.patch(f"{RULES}/{uuid4()}", json={"keep": keep})).status_code == 422
