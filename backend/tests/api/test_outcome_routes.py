"""The outcome routes, wired (#2575)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.outcome import InboxItems
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

PERSON, ORG, OUTCOME, CHAT, RUN = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()


def _row(status: str = "open") -> SimpleNamespace:
    return SimpleNamespace(
        id=OUTCOME,
        kind="finding",
        summary="Found it",
        context_url="/inbox",
        status=status,
        source_run_id=RUN,
        source_conversation_id=CHAT,
        created_at=datetime.now(UTC),
        settled_at=None,
        settled_via=None,
    )


@asynccontextmanager
async def _client() -> AsyncIterator[AsyncClient]:
    ctx = Principal(
        user_id=PERSON,
        organization_id=ORG,
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def test_a_viewer_lists_their_open_outcomes_for_one_chat() -> None:
    listed = AsyncMock(return_value=[_row()])
    with patch("app.services.outcome.OutcomeService.list_mine", new=listed):
        async with _client() as client:
            response = await client.get(
                f"{settings.API_V1_STR}/outcomes", params={"conversation_id": str(CHAT)}
            )

    assert response.status_code == 200
    (item,) = response.json()["items"]
    assert item["source_run_id"] == str(RUN)
    assert (item["id"], item["status"], item["summary"]) == (str(OUTCOME), "open", "Found it")
    assert listed.await_args.kwargs == {
        "open_only": True,
        "conversation_id": CHAT,
        "limit": 51,
        "skip": 0,
    }


async def test_a_viewer_can_ask_for_one_personal_inbox_item() -> None:
    listed = AsyncMock(return_value=InboxItems(total=0, items=[]))
    with patch("app.services.outcome.OutcomeService.inbox_items", new=listed):
        async with _client() as client:
            response = await client.get(
                f"{settings.API_V1_STR}/outcomes/inbox", params={"item_id": str(OUTCOME)}
            )

    assert response.status_code == 200
    assert response.json() == {
        "total": 0,
        "items": [],
        "pending_approvals": None,
        "scope": "personal_inbox_cards",
    }
    assert listed.await_args.args[0].user_id == PERSON
    assert listed.await_args.kwargs == {"item_id": OUTCOME}


async def test_a_viewer_settles_their_own_outcome_and_says_where() -> None:
    settled = AsyncMock(return_value=_row("resolved"))
    with patch("app.services.outcome.OutcomeService.settle", new=settled):
        async with _client() as client:
            response = await client.post(
                f"{settings.API_V1_STR}/outcomes/{OUTCOME}/settle",
                json={"action": "resolve", "via": "chat"},
            )

    assert response.status_code == 200 and response.json()["status"] == "resolved"
    assert settled.await_args.args[1:3] == (OUTCOME, "resolve")
    assert settled.await_args.kwargs == {"via": "chat"}


@pytest.mark.parametrize(
    ("failure", "code"),
    [(NotFoundError(message="Outcome not found"), 404), (ConflictError(message="closed"), 409)],
)
async def test_somebody_elses_or_a_closed_outcome_is_refused(failure: Exception, code: int) -> None:
    with patch("app.services.outcome.OutcomeService.settle", new=AsyncMock(side_effect=failure)):
        async with _client() as client:
            response = await client.post(
                f"{settings.API_V1_STR}/outcomes/{OUTCOME}/settle", json={"action": "mute"}
            )

    assert response.status_code == code


async def test_an_unknown_action_is_a_validation_error() -> None:
    async with _client() as client:
        response = await client.post(
            f"{settings.API_V1_STR}/outcomes/{OUTCOME}/settle", json={"action": "delete"}
        )

    assert response.status_code == 422


async def test_outcome_pages_report_a_real_continuation_and_forward_the_offset() -> None:
    listed = AsyncMock(return_value=[_row(), _row()])
    with patch("app.services.outcome.OutcomeService.list_mine", new=listed):
        async with _client() as client:
            response = await client.get(
                f"{settings.API_V1_STR}/outcomes", params={"limit": 1, "skip": 4}
            )
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert response.json()["next_skip"] == 5
    assert listed.await_args.kwargs["skip"] == 4 and listed.await_args.kwargs["limit"] == 2
