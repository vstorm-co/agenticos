"""`PlanCoordinator`: one live run's plan grants, one step of a plan at a time (#3904).

The approval gate's own tests (`tests/test_operator_plan.py`) cover it through the
gate; these pin the contract the gate relies on.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.agents.capabilities.approval import ApprovalRequest
from app.services.operator_plan import PlanGrant
from app.services.plan_coordinator import PlanCoordinator

pytestmark = pytest.mark.anyio


def _request() -> ApprovalRequest:
    return ApprovalRequest(
        capability_id=None,
        tool_name="agenticos_create_routine",
        tool_call_id="call-1",
        tool_args={},
        platform_call=True,
        always_asks=True,
    )


async def test_a_call_that_is_not_eligible_is_recorded_without_asking_the_plan() -> None:
    consent = AsyncMock()
    record = MagicMock()

    granted = await PlanCoordinator(consent).admit(
        _request(), eligible=False, uses=lambda _plan: 0, record=record
    )

    assert granted is None
    consent.assert_not_awaited()
    record.assert_called_once_with(None)


async def test_a_grant_is_recorded_once_and_its_uses_are_what_the_plan_counts() -> None:
    grant = PlanGrant(uuid.uuid4(), uuid.uuid4())
    consent = AsyncMock(return_value=grant)
    record = MagicMock()
    uses = MagicMock(return_value=0)

    granted = await PlanCoordinator(consent).admit(
        _request(), eligible=True, uses=uses, record=record
    )

    assert granted == grant
    record.assert_called_once_with(grant)
    assert consent.await_args.args[1] is uses


async def test_settling_a_step_twice_or_one_never_granted_changes_nothing() -> None:
    grant = PlanGrant(uuid.uuid4(), uuid.uuid4())
    coordinator = PlanCoordinator(AsyncMock(return_value=grant))
    await coordinator.admit(_request(), eligible=True, uses=lambda _plan: 0, record=MagicMock())

    coordinator.settled(grant.plan_approval_id, {"done": True})
    coordinator.settled(grant.plan_approval_id, {"done": True})
    coordinator.settled(uuid.uuid4(), None)

    again = await coordinator.admit(
        _request(), eligible=True, uses=lambda _plan: 0, record=MagicMock()
    )
    assert again == grant
