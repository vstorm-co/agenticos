"""The route contract for the standing consents of a workflow's draft and versions.

The services are stubbed: under test is the wire shape. Who may give a consent, and what
is listed, is `tests/integration/test_workflow_rule_consents.py`.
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
    RuleConsentRead,
    RuleConsentRequested,
    RuledWorkflowStep,
    WorkflowRuleConsents,
    WorkflowRuledTool,
)

pytestmark = pytest.mark.anyio

CTX = AuthContext(organization_id=uuid4(), user_id=uuid4(), role="admin")
WORKFLOW, VERSION = uuid4(), uuid4()
BASE = f"{settings.API_V1_STR}/workflows/{WORKFLOW}"
CONSENTS = f"{BASE}/versions/{VERSION}/rule-consents"
TOKEN = "c" * 64
LISTED = WorkflowRuleConsents(
    items=[
        WorkflowRuledTool(
            rule_id=uuid4(),
            decision="ask",
            every_time=False,
            conditional=False,
            source="mcp",
            connection_id=uuid4(),
            tool="send",
            name="send",
            consent=RuleConsentRead(
                id=uuid4(), consented_by_user_id=None, created_at=datetime.now(UTC), in_force=True
            ),
            steps=[RuledWorkflowStep(node_id=uuid4(), name="Answer", asks_anyway=True)],
        )
    ],
    total=1,
    review_token=TOKEN,
    can_consent=True,
    follows_published_agent=False,
)


@pytest.fixture
async def consents() -> AsyncIterator[MagicMock]:
    consents = MagicMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_workflow_rule_consent_service] = lambda: consents
    yield consents
    app.dependency_overrides.clear()


@pytest.fixture
async def client(consents: MagicMock) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_the_list_and_what_is_given_answer_alike(
    client: AsyncClient, consents: MagicMock
) -> None:
    consents.review = AsyncMock(return_value=LISTED)
    consents.give = AsyncMock(return_value=LISTED)
    [item] = LISTED.items
    target = {
        "rule_id": str(item.rule_id),
        "tool": item.tool,
        "connection_id": str(item.connection_id),
    }

    read = await client.get(CONSENTS)
    given = await client.post(CONSENTS, json={"review_token": TOKEN, "tools": [target]})

    assert read.status_code == given.status_code == 200
    assert read.json() == given.json() == LISTED.model_dump(mode="json")
    consents.review.assert_awaited_once_with(CTX, WORKFLOW, VERSION)
    sent = consents.give.await_args.args
    assert sent[:3] == (CTX, WORKFLOW, VERSION)
    assert sent[3].tools[0].model_dump(mode="json") == target


async def test_one_is_taken_back_by_its_id(client: AsyncClient, consents: MagicMock) -> None:
    consents.revoke = AsyncMock()
    consent_id = uuid4()

    response = await client.delete(f"{CONSENTS}/{consent_id}")

    assert (response.status_code, response.content) == (204, b"")
    consents.revoke.assert_awaited_once_with(CTX, WORKFLOW, VERSION, consent_id)


async def test_the_draft_lists_what_its_publish_may_consent_to(client: AsyncClient) -> None:
    registry = MagicMock()
    registry.draft_rule_consents = AsyncMock(return_value=LISTED)
    app.dependency_overrides[deps.get_workflow_registry_service] = lambda: registry

    response = await client.get(f"{BASE}/rule-consents")

    assert response.status_code == 200
    assert response.json() == LISTED.model_dump(mode="json")
    registry.draft_rule_consents.assert_awaited_once_with(CTX, WORKFLOW)


async def test_somebody_else_is_asked_for_a_consent(client: AsyncClient) -> None:
    requests = MagicMock()
    requests.for_workflow = AsyncMock(
        return_value=RuleConsentRequested(asked=2, already_asked=False)
    )
    app.dependency_overrides[deps.get_rule_consent_request_service] = lambda: requests

    response = await client.post(f"{CONSENTS}/request")

    assert (response.status_code, response.json()) == (200, {"asked": 2, "already_asked": False})
    requests.for_workflow.assert_awaited_once_with(CTX, WORKFLOW, VERSION)
