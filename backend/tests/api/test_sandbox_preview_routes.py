"""The preview routes hand the service the caller, the sign-in and its second factor."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.exceptions import ConflictError
from app.core.permissions import AuthContext
from app.main import app
from app.schemas.sandbox_preview import (
    SandboxPreviewEntry,
    SandboxPreviewList,
    SandboxPreviewRead,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def caller():
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="member")
    service = AsyncMock()
    now = datetime.now(UTC)
    preview = SandboxPreviewRead(
        id=uuid4(),
        conversation_id=uuid4(),
        title="Todo app",
        port=5173,
        path="/",
        state="ready",
        reason=None,
        expires_at=now,
        created_at=now,
    )
    service.list.return_value = SandboxPreviewList(items=[preview], total=1)
    service.entry.return_value = SandboxPreviewEntry(
        url=f"https://{preview.id.hex}.preview.example.net/__agenticos/enter?token=t",
        expires_at=now,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_sandbox_preview_service] = lambda: service
    try:
        yield ctx, service, preview
    finally:
        app.dependency_overrides.pop(deps.get_auth_context, None)
        app.dependency_overrides.pop(deps.get_sandbox_preview_service, None)


async def test_list_answers_the_conversation_previews_without_sandbox_handles(
    client: AsyncClient, caller
):
    ctx, service, preview = caller
    response = await client.get(f"/api/v1/conversations/{preview.conversation_id}/sandbox-previews")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1 and body["items"][0]["state"] == "ready"
    assert "remote_id" not in response.text and "session_id" not in response.text
    service.list.assert_awaited_once_with(ctx, preview.conversation_id)


async def test_entry_passes_no_sign_in_when_the_request_names_none(client: AsyncClient, caller):
    ctx, service, preview = caller
    base = f"/api/v1/conversations/{preview.conversation_id}/sandbox-previews/{preview.id}"
    response = await client.get(f"{base}/entry")
    assert response.status_code == 200
    assert response.json()["url"].endswith("/__agenticos/enter?token=t")
    service.entry.assert_awaited_once_with(
        ctx, preview.conversation_id, preview.id, session_id=None, mfa_verified=False
    )


async def test_entry_refusal_is_a_conflict_with_the_reason(client: AsyncClient, caller):
    _, service, preview = caller
    service.entry.side_effect = ConflictError(message="The server stopped.")
    base = f"/api/v1/conversations/{preview.conversation_id}/sandbox-previews/{preview.id}"
    response = await client.get(f"{base}/entry")
    assert response.status_code == 409
    assert "The server stopped." in response.text


async def test_close_has_no_body(client: AsyncClient, caller):
    ctx, service, preview = caller
    base = f"/api/v1/conversations/{preview.conversation_id}/sandbox-previews/{preview.id}"
    response = await client.delete(base)
    assert response.status_code == 204 and response.content == b""
    service.close.assert_awaited_once_with(ctx, preview.conversation_id, preview.id)
