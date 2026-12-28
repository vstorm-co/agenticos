"""The housekeeping routes: paths, the one role gate, and that the service gets the caller.

What the service decides - visibility, keeps, snoozes - is tested against a real
database in `tests/integration/test_housekeeping.py`; what is here is the wiring.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import JsonValue

from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.main import app
from app.schemas.housekeeping import (
    HousekeepingEstateItem,
    HousekeepingFindingList,
    HousekeepingHistoryItem,
    HousekeepingHistoryList,
    HousekeepingIdentity,
    HousekeepingItemRead,
    HousekeepingKeepList,
    HousekeepingKeepRead,
    HousekeepingMemberEstate,
    HousekeepingMuteList,
    HousekeepingPlannedActionList,
    HousekeepingPlannedActionRead,
    HousekeepingSnoozeRead,
    HousekeepingSummary,
    HousekeepingWeek,
    HousekeepingWeeklySeries,
    HousekeepingWindDownOutcome,
    HousekeepingWindDownResult,
    ResourceUsageRead,
    resolve_settings,
)

pytestmark = pytest.mark.anyio

ORG = uuid4()
ACTOR = uuid4()
BASE = f"{settings.API_V1_STR}/housekeeping"
SERVICE = "app.services.housekeeping.service.HousekeepingService"
NOW = datetime(2026, 12, 2, tzinfo=UTC)


@asynccontextmanager
async def _client(role: OrgRoleName = OrgRoleName.ADMIN) -> AsyncIterator[AsyncClient]:
    caller = uuid4()
    app.dependency_overrides[deps.get_current_user] = lambda: MagicMock(
        id=caller, is_app_admin=False
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: AuthContext(
        user_id=caller, organization_id=ORG, role=role
    )
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def test_any_member_reads_the_thresholds() -> None:
    with patch(f"{SERVICE}.settings", new=AsyncMock(return_value=resolve_settings(None))):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.get(f"{BASE}/settings")

    assert response.status_code == 200
    assert response.json()["agent"] == {"enabled": True, "days": 60}


async def test_changing_thresholds_needs_org_settings() -> None:
    updated = AsyncMock(return_value=resolve_settings({"agent": {"days": 90}}))
    with patch(f"{SERVICE}.update_settings", new=updated):
        async with _client(OrgRoleName.MEMBER) as client:
            refused = await client.patch(f"{BASE}/settings", json={"agent": {"days": 90}})
        async with _client() as client:
            allowed = await client.patch(f"{BASE}/settings", json={"agent": {"days": 90}})

    assert refused.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json()["agent"]["days"] == 90
    updated.assert_awaited_once()


async def test_a_threshold_out_of_bounds_names_the_field() -> None:
    async with _client() as client:
        response = await client.patch(f"{BASE}/settings", json={"agent": {"days": 3}})

    assert response.status_code == 422
    fields = [problem["field"] for problem in response.json()["error"]["details"]["fields"]]
    assert fields == ["agent.days"]


async def test_the_key_revocation_policy_needs_org_settings_and_its_own_bounds() -> None:
    body: dict[str, JsonValue] = {"key_auto_revoke_policy": {"enabled": True, "days": 120}}
    updated = AsyncMock(return_value=resolve_settings(body))
    with patch(f"{SERVICE}.update_settings", new=updated):
        async with _client() as client:
            allowed = await client.patch(f"{BASE}/settings", json=body)
        async with _client(OrgRoleName.MEMBER) as client:
            refused = await client.patch(f"{BASE}/settings", json=body)
        async with _client() as client:
            too_short = await client.patch(
                f"{BASE}/settings", json={"key_auto_revoke_policy": {"days": 29}}
            )

    assert allowed.status_code == 200
    assert allowed.json()["key_auto_revoke_policy"] == {"enabled": True, "days": 120}
    assert refused.status_code == 403
    assert too_short.status_code == 422
    updated.assert_awaited_once()


async def test_findings_pass_the_filters_and_page_through() -> None:
    listed = AsyncMock(return_value=HousekeepingFindingList(items=[], total=0, as_of=NOW))
    resource_id = uuid4()
    with patch(f"{SERVICE}.findings", new=listed):
        async with _client(OrgRoleName.MEMBER) as client:
            response = await client.get(
                f"{BASE}/findings",
                params={
                    "resource_type": "agent",
                    "resource_id": str(resource_id),
                    "rule": "archived_long",
                    "skip": 5,
                    "limit": 10,
                },
            )

    assert response.status_code == 200
    assert listed.await_args is not None
    assert listed.await_args.kwargs == {
        "resource_type": "agent",
        "resource_id": resource_id,
        "rule": "archived_long",
        "skip": 5,
        "limit": 10,
    }


async def test_an_unknown_resource_type_is_refused_before_the_service() -> None:
    async with _client() as client:
        response = await client.get(f"{BASE}/findings", params={"resource_type": "spaceship"})

    assert response.status_code == 422


async def test_usage_is_not_offered_for_a_type_with_no_recorded_use() -> None:
    async with _client() as client:
        response = await client.get(f"{BASE}/resources/api_key/{uuid4()}/usage")

    assert response.status_code == 422


async def test_planned_pauses_are_listed_for_one_resource_type() -> None:
    action = HousekeepingPlannedActionRead(
        id=uuid4(),
        resource_type="knowledge_base",
        resource_id=uuid4(),
        warned_at=NOW,
        due_at=NOW,
        done_at=None,
        source_ids=[],
    )
    listed = AsyncMock(return_value=HousekeepingPlannedActionList(items=[action]))
    with patch(f"{SERVICE}.planned_actions", new=listed):
        async with _client(OrgRoleName.MEMBER) as client:
            response = await client.get(
                f"{BASE}/planned-actions", params={"resource_type": "knowledge_base"}
            )

    assert response.status_code == 200
    assert response.json()["items"][0]["resource_id"] == str(action.resource_id)
    assert listed.await_args is not None
    assert listed.await_args.kwargs == {"resource_type": "knowledge_base"}


async def test_keeps_are_listed_for_the_type_asked_or_every_type() -> None:
    keep = HousekeepingKeepRead(
        id=uuid4(),
        resource_type="agent",
        resource_id=uuid4(),
        reason="seasonal",
        note=None,
        expires_at=None,
        created_at=NOW,
        decided_by_user_id=None,
        decided_by_name="Olivia Park",
    )
    listed = AsyncMock(return_value=HousekeepingKeepList(items=[keep]))
    with patch(f"{SERVICE}.keeps", new=listed):
        async with _client(OrgRoleName.MEMBER) as client:
            response = await client.get(f"{BASE}/keeps", params={"resource_type": "agent"})
            every = await client.get(f"{BASE}/keeps")
            unknown = await client.get(f"{BASE}/keeps", params={"resource_type": "user"})

    assert (response.status_code, every.status_code) == (200, 200)
    assert response.json()["items"][0]["decided_by_name"] == "Olivia Park"
    assert [call.kwargs for call in listed.await_args_list] == [
        {"resource_type": "agent"},
        {"resource_type": None},
    ]
    assert unknown.status_code == 422


async def test_the_history_is_read_by_any_member_a_page_at_a_time() -> None:
    item = HousekeepingHistoryItem(
        id=uuid4(), at=NOW, kind="paused_by_policy", actor_user_id=None, days=40
    )
    listed = AsyncMock(return_value=HousekeepingHistoryList(items=[item], total=41))
    with patch(f"{SERVICE}.history", new=listed):
        async with _client(OrgRoleName.MEMBER) as client:
            response = await client.get(f"{BASE}/history", params={"skip": 40, "limit": 20})
            own = await client.get(f"{BASE}/history", params={"own": "true"})
            narrowed = await client.get(
                f"{BASE}/history", params={"actor_user_id": str(ACTOR), "resource_type": "routine"}
            )
            one = await client.get(
                f"{BASE}/history", params={"resource_type": "routine", "resource_id": str(ACTOR)}
            )
            too_many = await client.get(f"{BASE}/history", params={"limit": 101})
            unknown_type = await client.get(f"{BASE}/history", params={"resource_type": "user"})

    assert response.status_code == 200
    assert response.json()["total"] == 41
    assert response.json()["items"][0]["kind"] == "paused_by_policy"
    plain = {"actor_user_id": None, "resource_type": None, "resource_id": None}
    page = {"skip": 0, "limit": 50, "own": False}
    assert [call.kwargs for call in listed.await_args_list] == [
        {"skip": 40, "limit": 20, "own": False, **plain},
        {"skip": 0, "limit": 50, "own": True, **plain},
        {**page, "actor_user_id": ACTOR, "resource_type": "routine", "resource_id": None},
        {**page, "actor_user_id": None, "resource_type": "routine", "resource_id": ACTOR},
    ]
    assert (own.status_code, narrowed.status_code, one.status_code) == (200, 200, 200)
    assert (too_many.status_code, unknown_type.status_code) == (422, 422)


async def test_planned_pauses_of_a_watch_are_refused_before_the_service() -> None:
    async with _client() as client:
        response = await client.get(f"{BASE}/planned-actions", params={"resource_type": "watch"})

    assert response.status_code == 422


async def test_the_summary_is_returned_as_the_service_built_it() -> None:
    summary = HousekeepingSummary(items=[], as_of=None, money_visible=False)
    with patch(f"{SERVICE}.summary", new=AsyncMock(return_value=summary)):
        async with _client(OrgRoleName.MEMBER) as client:
            response = await client.get(f"{BASE}/summary")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "as_of": None,
        "money_visible": False,
        "enabled": True,
    }


async def test_the_weekly_series_is_returned_as_the_service_built_it() -> None:
    series = HousekeepingWeeklySeries(
        weeks=[HousekeepingWeek(week_start=NOW.date(), count=2, estimated_monthly_usd=None)],
        money_visible=False,
    )
    with patch(f"{SERVICE}.weekly", new=AsyncMock(return_value=series)):
        async with _client(OrgRoleName.MEMBER) as client:
            response = await client.get(f"{BASE}/summary/weekly")

    assert response.status_code == 200
    assert response.json() == {
        "weeks": [
            {
                "week_start": "2026-12-02",
                "count": 2,
                "estimated_monthly_usd": None,
                "estimated_monthly_reported": None,
            }
        ],
        "money_visible": False,
    }


async def test_a_keep_is_recorded_and_withdrawn() -> None:
    resource_id, keep_id = uuid4(), uuid4()
    keep = HousekeepingKeepRead(
        id=keep_id,
        resource_type="agent",
        resource_id=resource_id,
        reason="seasonal",
        note=None,
        expires_at=None,
        created_at=NOW,
        decided_by_user_id=None,
    )
    revoked = AsyncMock()
    with (
        patch(f"{SERVICE}.record_keep", new=AsyncMock(return_value=keep)),
        patch(f"{SERVICE}.revoke_keep", new=revoked),
    ):
        async with _client(OrgRoleName.MEMBER) as client:
            created = await client.post(
                f"{BASE}/keeps",
                json={
                    "resource_type": "agent",
                    "resource_id": str(resource_id),
                    "reason": "seasonal",
                    "duration": "never",
                },
            )
            removed = await client.delete(f"{BASE}/keeps/{keep_id}")

    assert created.status_code == 201
    assert created.json()["id"] == str(keep_id)
    assert removed.status_code == 204
    assert revoked.await_args is not None
    assert revoked.await_args.args[1] == keep_id


async def test_a_keep_note_over_the_limit_is_refused() -> None:
    async with _client() as client:
        response = await client.post(
            f"{BASE}/keeps",
            json={
                "resource_type": "agent",
                "resource_id": str(uuid4()),
                "reason": "other",
                "note": "x" * 501,
                "duration": "3m",
            },
        )

    assert response.status_code == 422


async def test_a_finding_is_snoozed_and_shown_again() -> None:
    finding_id = uuid4()
    snoozed = AsyncMock(return_value=HousekeepingSnoozeRead(finding_id=finding_id, until=NOW))
    unsnoozed = AsyncMock()
    with (
        patch(f"{SERVICE}.snooze", new=snoozed),
        patch(f"{SERVICE}.unsnooze", new=unsnoozed),
    ):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.post(
                f"{BASE}/findings/{finding_id}/snooze", json={"duration": "1m"}
            )
            removed = await client.delete(f"{BASE}/findings/{finding_id}/snooze")

    assert response.status_code == 200
    assert snoozed.await_args is not None
    assert snoozed.await_args.args[1:] == (finding_id, "1m")
    assert removed.status_code == 204
    unsnoozed.assert_awaited_once()


async def test_a_resource_is_muted_for_the_caller_and_unmuted() -> None:
    resource_id = uuid4()
    muted = AsyncMock()
    unmuted = AsyncMock()
    with (
        patch(f"{SERVICE}.mute", new=muted),
        patch(f"{SERVICE}.unmute", new=unmuted),
    ):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.put(f"{BASE}/resources/routine/{resource_id}/mute")
            removed = await client.delete(f"{BASE}/resources/routine/{resource_id}/mute")
            unknown = await client.put(f"{BASE}/resources/table/{resource_id}/mute")

    assert response.status_code == 204
    assert muted.await_args is not None
    assert muted.await_args.args[1:] == ("routine", resource_id)
    assert removed.status_code == 204
    assert unmuted.await_args is not None
    assert unmuted.await_args.args[1:] == ("routine", resource_id)
    assert unknown.status_code == 422


async def test_a_caller_lists_their_own_never_choices_by_type_or_all() -> None:
    listed = AsyncMock(return_value=HousekeepingMuteList(items=[]))
    with patch(f"{SERVICE}.mutes", new=listed):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.get(f"{BASE}/mutes", params={"resource_type": "skill"})
            every = await client.get(f"{BASE}/mutes")
            unknown = await client.get(f"{BASE}/mutes", params={"resource_type": "user"})

    assert (response.status_code, every.status_code) == (200, 200)
    assert response.json() == {"items": []}
    assert [call.kwargs for call in listed.await_args_list] == [
        {"resource_type": "skill"},
        {"resource_type": None},
    ]
    assert unknown.status_code == 422


async def test_usage_of_a_resource_the_caller_cannot_reach_is_a_404() -> None:
    resource_id = uuid4()
    missing = AsyncMock(
        side_effect=NotFoundError(message="Resource not found", details={"resource_id": "x"})
    )
    with patch(f"{SERVICE}.usage", new=missing):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.get(f"{BASE}/resources/agent/{resource_id}/usage")

    assert response.status_code == 404


async def test_usage_is_returned_for_a_resource_the_caller_reaches() -> None:
    resource_id = uuid4()
    usage = ResourceUsageRead(
        resource_type="routine",
        resource_id=resource_id,
        last_used_at=None,
        last_used_by_user_id=None,
        unused_since=NOW,
        as_of=NOW,
        keep=None,
        cost_30d_usd=None,
        dependants=[],
    )
    with patch(f"{SERVICE}.usage", new=AsyncMock(return_value=usage)):
        async with _client() as client:
            response = await client.get(f"{BASE}/resources/routine/{resource_id}/usage")

    assert response.status_code == 200
    assert UUID(response.json()["resource_id"]) == resource_id


async def test_one_item_is_read_for_any_type_a_finding_can_be_about() -> None:
    resource_id = uuid4()
    item = HousekeepingItemRead(
        resource_type="api_key",
        resource_id=resource_id,
        name="ci",
        identity=HousekeepingIdentity(),
        owner=None,
        parent_id=None,
        created_at=NOW,
        muted=False,
        suggestions=[],
        planned_action=None,
        keep=None,
        activity=None,
        monthly_cost_usd=None,
        monthly_costs=None,
        timeline=[],
        history=[],
        history_total=0,
        usage=None,
    )
    read = AsyncMock(return_value=item)
    with patch(f"{SERVICE}.item", new=read):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.get(f"{BASE}/items/api_key/{resource_id}")
            unknown = await client.get(f"{BASE}/items/user/{resource_id}")

    assert response.status_code == 200
    assert UUID(response.json()["resource_id"]) == resource_id
    assert read.await_args is not None and read.await_args.args[1:] == ("api_key", resource_id)
    assert unknown.status_code == 422


async def test_an_item_the_caller_cannot_reach_is_a_404() -> None:
    missing = AsyncMock(
        side_effect=NotFoundError(message="Resource not found", details={"resource_id": "x"})
    )
    with patch(f"{SERVICE}.item", new=missing):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.get(f"{BASE}/items/agent/{uuid4()}")

    assert response.status_code == 404


async def test_an_inactive_members_estate_is_returned_as_the_service_built_it() -> None:
    membership_id, agent_id = uuid4(), uuid4()
    estate = HousekeepingMemberEstate(
        membership_id=membership_id,
        user_id=uuid4(),
        name="Ada",
        since=NOW,
        inactive_user_ids=[],
        items=[
            HousekeepingEstateItem(
                resource_type="agent",
                resource_id=agent_id,
                name="Support",
                others_use=True,
                actions=["archive"],
            )
        ],
        personal=2,
    )
    read = AsyncMock(return_value=estate)
    with patch(f"{SERVICE}.member_estate", new=read):
        async with _client() as client:
            response = await client.get(f"{BASE}/members/{membership_id}/estate")

    assert response.status_code == 200
    body = response.json()
    assert (body["personal"], UUID(body["items"][0]["resource_id"])) == (2, agent_id)
    assert body["items"][0]["others_use"] is True
    assert read.await_args is not None and read.await_args.args[1] == membership_id


async def test_an_estate_the_caller_may_not_review_is_a_404() -> None:
    missing = AsyncMock(
        side_effect=NotFoundError(message="Resource not found", details={"resource_id": "x"})
    )
    with patch(f"{SERVICE}.member_estate", new=missing):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.get(f"{BASE}/members/{uuid4()}/estate")

    assert response.status_code == 404


async def test_a_wind_down_hands_the_items_to_the_service_and_returns_each_outcome() -> None:
    membership_id, key_id = uuid4(), uuid4()
    outcome = HousekeepingWindDownOutcome(
        resource_type="api_key", resource_id=key_id, action="revoke", done=True, message=None
    )
    wind_down = AsyncMock(return_value=HousekeepingWindDownResult(outcomes=[outcome]))
    with patch(f"{SERVICE}.wind_down", new=wind_down):
        async with _client() as client:
            response = await client.post(
                f"{BASE}/members/{membership_id}/wind-down",
                json={
                    "items": [
                        {"resource_type": "api_key", "resource_id": str(key_id), "action": "revoke"}
                    ]
                },
            )
            unknown = await client.post(
                f"{BASE}/members/{membership_id}/wind-down",
                json={
                    "items": [
                        {"resource_type": "api_key", "resource_id": str(key_id), "action": "delete"}
                    ]
                },
            )

    assert response.status_code == 200
    assert response.json()["outcomes"][0]["done"] is True
    assert wind_down.await_args is not None
    assert wind_down.await_args.args[1] == membership_id
    assert wind_down.await_args.args[2].items[0].resource_id == key_id
    assert unknown.status_code == 422
    wind_down.assert_awaited_once()


async def test_a_transfer_names_its_new_owner_or_is_refused_before_the_service() -> None:
    wind_down = AsyncMock()
    item = {"resource_type": "agent", "resource_id": str(uuid4()), "action": "transfer"}
    with patch(f"{SERVICE}.wind_down", new=wind_down):
        async with _client() as client:
            response = await client.post(
                f"{BASE}/members/{uuid4()}/wind-down", json={"items": [item]}
            )

    assert response.status_code == 422
    wind_down.assert_not_awaited()


async def test_a_wind_down_the_caller_may_not_make_is_a_404() -> None:
    missing = AsyncMock(
        side_effect=NotFoundError(message="Resource not found", details={"resource_id": "x"})
    )
    with patch(f"{SERVICE}.wind_down", new=missing):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.post(
                f"{BASE}/members/{uuid4()}/wind-down",
                json={
                    "items": [
                        {"resource_type": "agent", "resource_id": str(uuid4()), "action": "archive"}
                    ]
                },
            )

    assert response.status_code == 404


async def test_removing_a_reviewed_member_answers_no_content() -> None:
    membership_id = uuid4()
    remove = AsyncMock(return_value=None)
    with patch(f"{SERVICE}.remove_member", new=remove):
        async with _client() as client:
            response = await client.post(f"{BASE}/members/{membership_id}/remove")

    assert response.status_code == 204
    assert remove.await_args is not None and remove.await_args.args[1] == membership_id


async def test_removing_a_member_the_caller_may_not_review_is_a_404() -> None:
    missing = AsyncMock(
        side_effect=NotFoundError(message="Resource not found", details={"resource_id": "x"})
    )
    with patch(f"{SERVICE}.remove_member", new=missing):
        async with _client(OrgRoleName.VIEWER) as client:
            response = await client.post(f"{BASE}/members/{uuid4()}/remove")

    assert response.status_code == 404
