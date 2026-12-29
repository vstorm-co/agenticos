"""The route contract for the standing consents of one routine.

The service is stubbed: under test is the wire shape. Who may give a consent, and what
ends one, is `tests/integration/test_tool_rule_consents.py`.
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
    RoutineRuleConsents,
    RuleConsentRead,
    RuleConsentRequested,
    RuledTool,
)

pytestmark = pytest.mark.anyio

CTX = AuthContext(organization_id=uuid4(), user_id=uuid4(), role="admin")
AGENT, ROUTINE = uuid4(), uuid4()
CONSENTS = f"{settings.API_V1_STR}/agents/{AGENT}/triggers/{ROUTINE}/rule-consents"
TOKEN = "b" * 64


def _listed() -> RoutineRuleConsents:
    given = RuleConsentRead(
        id=uuid4(), consented_by_user_id=None, created_at=datetime.now(UTC), in_force=True
    )
    item = RuledTool(
        rule_id=uuid4(),
        decision="ask",
        every_time=False,
        conditional=False,
        source="mcp",
        connection_id=uuid4(),
        tool="send",
        name="send",
        consent=given,
    )
    return RoutineRuleConsents(
        items=[item],
        total=1,
        review_token=TOKEN,
        can_consent=True,
        follows_published_agent=True,
    )


@pytest.fixture
async def service() -> AsyncIterator[MagicMock]:
    service = MagicMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_routine_rule_consent_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


@pytest.fixture
async def client(service: MagicMock) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_the_list_and_what_is_given_answer_alike(
    client: AsyncClient, service: MagicMock
) -> None:
    listed = _listed()
    service.review = AsyncMock(return_value=listed)
    service.give = AsyncMock(return_value=listed)
    [item] = listed.items
    target = {
        "rule_id": str(item.rule_id),
        "tool": item.tool,
        "connection_id": str(item.connection_id),
    }

    read = await client.get(CONSENTS)
    given = await client.post(CONSENTS, json={"review_token": TOKEN, "tools": [target]})

    assert read.status_code == given.status_code == 200
    assert read.json() == given.json() == listed.model_dump(mode="json")
    service.review.assert_awaited_once_with(CTX, AGENT, ROUTINE)
    sent = service.give.await_args.args
    assert sent[:3] == (CTX, AGENT, ROUTINE)
    assert sent[3].tools[0].model_dump(mode="json") == target


@pytest.mark.parametrize(
    "body",
    [
        {"review_token": TOKEN, "tools": []},
        {"review_token": "short", "tools": [{"rule_id": str(uuid4()), "tool": "send"}]},
        {"review_token": TOKEN, "tools": [{"rule_id": str(uuid4()), "tool": ""}]},
        {"tools": [{"rule_id": str(uuid4()), "tool": "send"}]},
    ],
)
async def test_a_consent_that_names_nothing_it_was_shown_is_refused(
    client: AsyncClient, body: dict[str, object]
) -> None:
    assert (await client.post(CONSENTS, json=body)).status_code == 422


async def test_one_is_taken_back_by_its_id(client: AsyncClient, service: MagicMock) -> None:
    service.revoke = AsyncMock()
    consent_id = uuid4()

    response = await client.delete(f"{CONSENTS}/{consent_id}")

    assert (response.status_code, response.content) == (204, b"")
    service.revoke.assert_awaited_once_with(CTX, AGENT, ROUTINE, consent_id)


async def test_somebody_else_is_asked_for_a_consent(client: AsyncClient) -> None:
    requests = MagicMock()
    requests.for_routine = AsyncMock(
        return_value=RuleConsentRequested(asked=2, already_asked=False)
    )
    app.dependency_overrides[deps.get_rule_consent_request_service] = lambda: requests

    response = await client.post(f"{CONSENTS}/request")

    assert (response.status_code, response.json()) == (200, {"asked": 2, "already_asked": False})
    requests.for_routine.assert_awaited_once_with(CTX, AGENT, ROUTINE)
