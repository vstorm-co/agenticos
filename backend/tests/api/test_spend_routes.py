"""What `GET /spend` hands over about each agent.

What each figure counts is proven against a real database in
`tests/integration/test_spend_by_agent.py` and `test_platform_work.py`. The route copies
them one by one, and two that changed places would still be a valid answer.
"""

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import PlatformWorkKind
from app.main import app
from app.repositories.agent_run import AgentSpendRow
from app.services.authz.types import Credential, Execution, Principal
from app.services.spend import OrganizationSpend

pytestmark = pytest.mark.anyio


async def test_each_figure_of_an_agent_arrives_under_its_own_name(client: AsyncClient) -> None:
    row = AgentSpendRow(
        agent_id=uuid4(),
        agent_name="Billing clerk",
        agent_slug="billing-clerk",
        agent_has_avatar=True,
        agent_avatar_color=4,
        cost_usd=Decimal("1.50"),
        run_count=40,
        partial_run_count=3,
        background_usd=Decimal("0.25"),
        background_run_count=7,
        background_partial_run_count=1,
        month_to_date_usd=Decimal("2.00"),
        monthly_cap_usd=Decimal("10.0"),
    )
    service = MagicMock(
        spend_by_agent=AsyncMock(return_value=[row]),
        window_spend=AsyncMock(return_value=OrganizationSpend(Decimal("1.50"), Decimal(0))),
        monthly_spend=AsyncMock(return_value=Decimal("2.00")),
        spend_by_provider=AsyncMock(return_value=[]),
        spend_by_key=AsyncMock(return_value=[]),
        spend_by_day=AsyncMock(return_value=[]),
        spend_by_platform_work=AsyncMock(
            return_value=[(PlatformWorkKind.FOLLOW_UPS, Decimal("0.25"), 7, 1)]
        ),
        cache_collapses=AsyncMock(
            return_value=[
                (row.agent_id, "Billing clerk", "billing-clerk", "gpt-4.1", 2, 1, 900, 3, True, 4)
            ]
        ),
    )
    app.dependency_overrides[deps.get_agent_runner_service] = lambda: service
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    answer = await client.get("/api/v1/spend")

    assert answer.status_code == 200, answer.text
    assert answer.json()["by_agent"] == [
        {
            "agent_id": str(row.agent_id),
            "agent_name": "Billing clerk",
            "agent_slug": "billing-clerk",
            "agent_has_avatar": True,
            "agent_avatar_color": 4,
            "model_label": None,
            "cost_usd": "1.50",
            "run_count": 40,
            "partial_run_count": 3,
            "background_usd": "0.25",
            "background_run_count": 7,
            "background_partial_run_count": 1,
            "month_to_date_usd": "2.00",
            "monthly_cap_usd": "10.0",
        }
    ]
    assert answer.json()["by_platform_work"] == [
        {"kind": "follow_ups", "cost_usd": "0.25", "run_count": 7, "partial_run_count": 1}
    ]
    assert answer.json()["cache_by_agent_model"] == [
        {
            "agent_id": str(row.agent_id),
            "agent_name": "Billing clerk",
            "agent_slug": "billing-clerk",
            "agent_has_avatar": True,
            "agent_avatar_color": 4,
            "model_label": "gpt-4.1",
            "busts": 2,
            "expiries": 1,
            "missed_tokens": 900,
            "run_count": 3,
        }
    ]
