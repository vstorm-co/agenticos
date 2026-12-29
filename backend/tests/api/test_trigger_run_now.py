"""What "run now" answers, through the mounted app.

The status code is the contract this route changed, and this is the only place it
can be observed: the handler is called directly in
`tests/test_agent_trigger_routes.py`, where a `202` declared on the decorator is
invisible. It says the fire was accepted, not that it finished - the run starts
once the request's transaction commits (#658).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.main import app
from app.schemas.agent_trigger import TriggerRead
from app.services.agent_trigger import AgentTriggerService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

_AGENT_ID = uuid4()
_PREVIOUS_RUN_ID = uuid4()


@asynccontextmanager
async def _client(service: MagicMock | AgentTriggerService) -> AsyncIterator[AsyncClient]:
    context = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_agent_trigger_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _trigger(trigger_id: UUID) -> TriggerRead:
    return TriggerRead(
        id=trigger_id,
        agent_id=_AGENT_ID,
        is_active=True,
        trigger_type="schedule",
        schedule_kind="interval",
        interval_seconds=300,
        prompt="summarise the day",
        next_fire_at=datetime(2026, 1, 1, tzinfo=UTC),
        last_run_id=_PREVIOUS_RUN_ID,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


async def test_running_now_is_accepted_rather_than_answered_with_the_finished_run():
    trigger_id = uuid4()
    activation_id = uuid4()
    service = MagicMock(
        run_now=AsyncMock(
            return_value=MagicMock(
                trigger=_trigger(trigger_id),
                activation_id=activation_id,
                job_id=None,
            )
        )
    )
    async with _client(service) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/triggers/{trigger_id}/run", json={}
        )
    assert response.status_code == 202
    assert response.json()["activation_id"] == str(activation_id)


@pytest.mark.security
async def test_inline_preview_resolves_sample_only_after_agent_access():
    service = AgentTriggerService(AsyncMock())
    service.agents = MagicMock(get=AsyncMock())
    route = f"/api/v1/agents/{_AGENT_ID}/triggers/preview-event-prompt"
    payload = {"prompt": 'Summarize {{ ["status "] }}.', "sample": {"status ": " ready "}}
    async with _client(service) as client:
        response = await client.post(route, json=payload)
        invalid = await client.post(route, json={**payload, "prompt": "{{ issue.title() }}"})
        oversized = await client.post(route, json={**payload, "sample": {"too_big": "x" * 64000}})
        service.agents.get.side_effect = NotFoundError(message="Agent not found")
        denied = await client.post(route, json=payload)
    assert response.status_code == 200
    assert response.json()["rendered_prompt"].endswith(
        'Summarize <event_content>" ready "</event_content>.'
    )
    assert invalid.status_code == oversized.status_code == 422
    assert denied.status_code == 404
    assert service.agents.get.await_args.args[1] == _AGENT_ID
    assert service.agents.get.await_args.kwargs["perm"] == Perm.AGENTS_RUN
    service.db.add.assert_not_called()
    service.db.commit.assert_not_awaited()


async def test_the_access_review_keeps_its_path_and_review_token():
    from app.schemas.routine_access import RoutineAccessReview, RoutineCapabilityToolOption

    trigger_id, version_id = uuid4(), uuid4()
    review = RoutineAccessReview(
        mode="reviewed",
        current=True,
        review_token="b" * 64,
        version_id=version_id,
        sources=[],
        tools=[
            RoutineCapabilityToolOption(
                capability_id="sandbox",
                capability_name="Sandbox",
                tool_id="execute",
                name="execute",
                effect=True,
                agent="free",
                setting="allow",
            )
        ],
        has_delegates=False,
        delegates="ask",
        can_allow=True,
        can_trust=False,
        trust_blocked_reason="organization",
    )
    service = MagicMock(
        access=AsyncMock(return_value=review), set_access=AsyncMock(return_value=review)
    )
    root = f"/api/v1/agents/{_AGENT_ID}/triggers/{trigger_id}"
    allow = {"capability_id": "sandbox", "tool_id": "execute", "setting": "allow"}
    async with _client(service) as client:
        listed = await client.get(root + "/access")
        saved = await client.put(
            root + "/access",
            json={"review_token": "b" * 64, "mode": "trust_agent", "tools": [allow]},
        )
        invalid = await client.put(root + "/access", json={"review_token": "invalid"})
        removed_mode = await client.put(
            root + "/access", json={"review_token": "b" * 64, "mode": "follow_agent"}
        )
        unknown_value = await client.put(
            root + "/access",
            json={"review_token": "b" * 64, "tools": [{**allow, "setting": "free"}]},
        )
        stray_field = await client.put(
            root + "/access", json={"review_token": "b" * 64, "action_mode": "agent"}
        )
        removed = [
            (await client.get(root + path)).status_code
            for path in ("/sources", "/action-consents", "/tools")
        ]
    assert listed.status_code == saved.status_code == 200
    assert listed.json()["version_id"] == str(version_id)
    assert listed.json()["tools"][0]["setting"] == "allow"
    assert listed.json()["trust_blocked_reason"] == "organization"
    assert service.access.await_args.args[1:3] == (_AGENT_ID, trigger_id)
    assert service.set_access.await_args.args[1:3] == (_AGENT_ID, trigger_id)
    sent = service.set_access.await_args.args[3]
    assert (sent.review_token, sent.mode, sent.delegates) == ("b" * 64, "trust_agent", "ask")
    assert sent.tools[0].setting == "allow"
    assert (
        invalid.status_code
        == removed_mode.status_code
        == unknown_value.status_code
        == stray_field.status_code
        == 422
    )
    assert service.set_access.await_count == 1
    assert removed == [404, 404, 404]


async def test_attempt_history_is_typed_bounded_and_delegates_resource_access():
    from app.schemas.agent_trigger import TriggerAttemptList, TriggerAttemptRead

    trigger_id, attempt_id = uuid4(), uuid4()
    page = TriggerAttemptList(
        items=[
            TriggerAttemptRead(
                id=attempt_id,
                activation_id=uuid4(),
                status="blocked",
                stage="source_review",
                reason="platform_identity_required",
                occurred_at=datetime(2026, 11, 12, tzinfo=UTC),
            )
        ],
        total=1,
    )
    service = MagicMock(attempts=AsyncMock(return_value=page))
    root = f"/api/v1/agents/{_AGENT_ID}/triggers/{trigger_id}/attempts"
    async with _client(service) as client:
        response = await client.get(root + "?skip=10&limit=10")
        refused = await client.get(root + "?limit=101")
    assert response.status_code == 200
    assert response.json()["items"][0]["id"] == str(attempt_id)
    assert response.json()["items"][0]["reason"] == "platform_identity_required"
    assert refused.status_code == 422
    service.attempts.assert_awaited_once()
    assert service.attempts.await_args.args[1:] == (_AGENT_ID, trigger_id)
    assert service.attempts.await_args.kwargs == {"skip": 10, "limit": 10}


async def test_readiness_reads_every_routine_of_a_screen_at_once() -> None:
    from app.schemas.routine_readiness import RoutineBlocker, TriggerReadiness

    trigger_id, run_id = uuid4(), uuid4()
    service = MagicMock(
        readiness=AsyncMock(
            return_value=[
                TriggerReadiness(
                    trigger_id=trigger_id,
                    blockers=[
                        RoutineBlocker(code="awaiting_approval", severity="blocked", run_id=run_id)
                    ],
                )
            ]
        )
    )
    async with _client(service) as client:
        response = await client.post(
            "/api/v1/triggers/readiness", json={"trigger_ids": [str(trigger_id)]}
        )
        empty = await client.post("/api/v1/triggers/readiness", json={"trigger_ids": []})
        too_many = await client.post(
            "/api/v1/triggers/readiness", json={"trigger_ids": [str(uuid4()) for _ in range(101)]}
        )
    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "trigger_id": str(trigger_id),
            "blockers": [
                {
                    "code": "awaiting_approval",
                    "severity": "blocked",
                    "run_id": str(run_id),
                    "count": None,
                }
            ],
        }
    ]
    assert service.readiness.await_args.args[1] == [trigger_id]
    assert (empty.status_code, too_many.status_code) == (422, 422)
    service.readiness.assert_awaited_once()


async def test_activation_status_delegates_the_exact_receipt() -> None:
    from app.schemas.agent_trigger import TriggerActivationRead

    trigger_id, activation_id, job_id = uuid4(), uuid4(), uuid4()
    service = MagicMock(
        activation_status=AsyncMock(return_value=TriggerActivationRead(state="not_started"))
    )
    async with _client(service) as client:
        response = await client.get(
            f"/api/v1/agents/{_AGENT_ID}/triggers/{trigger_id}/activations/{activation_id}",
            params={"job_id": str(job_id)},
        )
    assert response.status_code == 200
    assert response.json() == {"state": "not_started"}
    assert service.activation_status.await_args.args[1:] == (
        _AGENT_ID,
        trigger_id,
        activation_id,
        job_id,
    )


async def test_filtered_event_endpoint_returns_only_the_typed_snapshot() -> None:
    from app.schemas.agent_trigger import GithubFilteredEvent, TriggerFilteredEventRead

    trigger_id = uuid4()
    service = MagicMock(
        filtered_event=AsyncMock(
            return_value=TriggerFilteredEventRead(
                last_event=GithubFilteredEvent(
                    received_at=datetime(2026, 11, 17, tzinfo=UTC),
                    reason="author",
                    authors="members",
                )
            )
        )
    )
    async with _client(service) as client:
        response = await client.get(
            f"/api/v1/agents/{_AGENT_ID}/triggers/{trigger_id}/filtered-event"
        )
    assert response.status_code == 200
    assert response.json() == {
        "last_event": {
            "received_at": "2026-11-17T00:00:00+00:00",
            "reason": "author",
            "authors": "members",
        }
    }
    assert service.filtered_event.await_args.args[1:] == (_AGENT_ID, trigger_id)


@pytest.mark.security
async def test_filtered_event_endpoint_preserves_the_owner_access_refusal() -> None:
    from app.core.exceptions import NotFoundError

    service = MagicMock(
        filtered_event=AsyncMock(side_effect=NotFoundError(message="Trigger not found"))
    )
    async with _client(service) as client:
        response = await client.get(f"/api/v1/agents/{_AGENT_ID}/triggers/{uuid4()}/filtered-event")
    assert response.status_code == 404
    assert "last_event" not in response.json()
