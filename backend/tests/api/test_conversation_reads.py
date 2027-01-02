"""Marking a conversation read, through the app.

The mark is the **reader's**, as a favourite is: a row per `(user_id,
conversation_id)`, authorized as a read. What is pinned here is the wiring - the
service call, its caller and tenant, and that a thread the caller cannot see is
missing.
"""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import (
    get_active_organization,
    get_auth_context,
    get_chat_cost_visibility_service,
    get_conversation_service,
    get_current_user,
    get_db_session,
)
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.conversation import MessageList
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

CONVERSATION_ID = uuid4()
ENDPOINT = f"{settings.API_V1_STR}/conversations/{CONVERSATION_ID}/read"


class _User:
    def __init__(self) -> None:
        self.id = uuid4()
        self.email = "kacper@example.com"
        self.is_app_admin = False
        self.is_active = True
        self.created_at = datetime.now(UTC)


class _Organization:
    def __init__(self) -> None:
        self.id = uuid4()


class _VisibleTranscriptCosts:
    """Reader-scope tests leave disclosure policy to its service contract tests."""

    async def transcript(self, _ctx: Principal, data: MessageList) -> MessageList:
        return data


@pytest.fixture
async def service() -> AsyncGenerator[AsyncMock]:
    caller = _User()
    app.dependency_overrides[get_current_user] = lambda: caller
    organization = _Organization()
    app.dependency_overrides[get_active_organization] = lambda: organization
    app.dependency_overrides[get_auth_context] = lambda: Principal(
        user_id=caller.id,
        organization_id=organization.id,
        active_member_role=str(OrgRoleName.MEMBER),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()
    app.dependency_overrides[get_chat_cost_visibility_service] = _VisibleTranscriptCosts
    conversations = AsyncMock()
    app.dependency_overrides[get_conversation_service] = lambda: conversations
    yield conversations
    app.dependency_overrides.clear()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_marking_read_carries_the_caller_and_answers_no_content(service: AsyncMock) -> None:
    service.mark_read = AsyncMock(return_value=None)

    async with _client() as client:
        response = await client.post(ENDPOINT, json={"through": [str(CONVERSATION_ID)]})

    assert response.status_code == 204
    assert service.mark_read.await_args.kwargs["through"] == [CONVERSATION_ID]
    kwargs = service.mark_read.await_args.kwargs
    assert kwargs["user_id"] is not None
    assert kwargs["organization_id"] is not None
    assert kwargs["ctx"] is not None
    assert service.mark_read.await_args.args[0] == CONVERSATION_ID


async def test_a_thread_the_caller_cannot_see_is_missing(service: AsyncMock) -> None:
    service.mark_read = AsyncMock(side_effect=NotFoundError(message="Conversation not found"))

    async with _client() as client:
        response = await client.post(ENDPOINT)

    assert response.status_code == 404


async def test_latest_messages_carry_the_cursor_and_the_same_reader_scope(
    service: AsyncMock,
) -> None:
    before = uuid4()
    service.transcript = AsyncMock(return_value=([], 102, None, False))
    async with _client() as client:
        response = await client.get(
            f"{settings.API_V1_STR}/conversations/{CONVERSATION_ID}/messages",
            params={"latest": "true", "limit": 101, "before": str(before)},
        )
    assert response.status_code == 200
    assert response.json()["total"] == 102
    arguments = service.transcript.await_args.kwargs
    assert arguments["latest"] is True
    assert arguments["before"] == before
    assert arguments["limit"] == 101
    assert arguments["organization_id"] is not None
    assert arguments["user_id"] is not None


async def test_metadata_excludes_history_and_carries_the_reader_scope(service: AsyncMock) -> None:
    project_id = uuid4()
    service.get_metadata.return_value = {
        "id": CONVERSATION_ID,
        "title": "Long conversation",
        "project_id": project_id,
        "created_at": datetime.now(UTC),
        "updated_at": None,
    }
    async with _client() as client:
        response = await client.get(
            f"{settings.API_V1_STR}/conversations/{CONVERSATION_ID}/metadata"
        )
    assert response.status_code == 200
    assert response.json()["project_id"] == str(project_id)
    assert "messages" not in response.json()
    assert "summary_messages" not in response.json()
    arguments = service.get_metadata.await_args.kwargs
    assert arguments["user_id"] is not None
    assert arguments["organization_id"] is not None
    assert arguments["ctx"] is not None


async def test_metadata_is_missing_when_the_reader_cannot_access_it(service: AsyncMock) -> None:
    service.get_metadata.side_effect = NotFoundError(message="Conversation not found")
    async with _client() as client:
        response = await client.get(
            f"{settings.API_V1_STR}/conversations/{CONVERSATION_ID}/metadata"
        )
    assert response.status_code == 404
