"""The agent archive routes hand the path and the body to the service and answer with its result.

Who may read and act is the service's to decide (`agents:edit` through the
registry, then each item's own checks), proven against a database in
`tests/integration/test_agent_archive_cascade.py`.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.routes.v1.agents import (
    agent_archive_impact,
    agent_archive_stops,
    enable_agent_archive_stops,
)
from app.core.permissions import AuthContext, OrgRoleName
from app.schemas.agent_archive import (
    ArchiveImpact,
    ArchiveStopEnable,
    ArchiveStopEnableResult,
    ArchiveStopList,
)

pytestmark = pytest.mark.anyio

_CTX = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.OWNER.value)


async def test_each_route_answers_with_what_the_service_returned() -> None:
    impact = ArchiveImpact(counts={}, items=[], others_watches=0)
    stops = ArchiveStopList(items=[], total=0, others_watches=0)
    enabled = ArchiveStopEnableResult(items=[])
    service = MagicMock(
        impact=AsyncMock(return_value=impact),
        stops=AsyncMock(return_value=stops),
        enable=AsyncMock(return_value=enabled),
    )
    agent_id, body = uuid.uuid4(), ArchiveStopEnable(ids=[uuid.uuid4()])

    assert await agent_archive_impact(agent_id, service, _CTX) is impact
    assert await agent_archive_stops(agent_id, service, _CTX) is stops
    assert await enable_agent_archive_stops(agent_id, body, service, _CTX) is enabled
    service.enable.assert_awaited_once_with(_CTX, agent_id, body)
