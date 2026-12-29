"""The report, block and AI-consent routes: who reaches them, and what they answer."""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.content_report import (
    AiProcessingRead,
    AiProvider,
    ContentReportFiled,
    ContentReportRead,
    MemberBlockRead,
)
from app.schemas.conversation import ChatPerson
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

_V1 = settings.API_V1_STR
_ID = uuid.UUID("38000000-0000-4000-8000-000000000001")
_NOW = datetime.now(UTC)


def _report() -> ContentReportRead:
    return ContentReportRead(
        id=_ID,
        reason="offensive",
        note=None,
        status="open",
        message_role="assistant",
        excerpt="Rude",
        message_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        reporter=ChatPerson(user_id=uuid.uuid4(), name="Ana"),
        blocked_author=False,
        created_at=_NOW,
    )


async def _call(
    role: str, method: str, path: str, *, json: dict | None = None
) -> tuple[int, dict | None, AsyncMock]:
    service = AsyncMock()
    service.report_message.return_value = ContentReportFiled(id=_ID, blocked_author=True)
    service.list_reports.return_value = ([_report()], 1)
    service.dismiss.return_value = _report()
    service.remove_content.return_value = _report()
    service.list_blocks.return_value = [
        MemberBlockRead(user_id=_ID, name="Wanda", email="w@example.com", blocked_at=_NOW)
    ]
    service.unblock.return_value = None
    consent = AiProcessingRead(
        consented_at=_NOW, providers=[AiProvider(name="OpenRouter", models=["a/b"])]
    )
    service.ai_processing.return_value = consent
    service.consent_to_ai_processing.return_value = consent
    app.dependency_overrides[deps.get_content_report_service] = lambda: service
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            answer = await http.request(method, f"{_V1}{path}", json=json)
    finally:
        app.dependency_overrides.clear()
    return answer.status_code, answer.json() if answer.content else None, service


_MODERATION = [
    ("GET", "/content-reports"),
    ("POST", f"/content-reports/{_ID}/dismiss"),
    ("POST", f"/content-reports/{_ID}/remove-content"),
]


@pytest.mark.security
@pytest.mark.parametrize(("method", "path"), _MODERATION)
async def test_a_member_is_refused_on_the_moderation_routes(method: str, path: str) -> None:
    status, _, service = await _call(OrgRoleName.MEMBER, method, path)

    assert status == 403
    for call in (service.list_reports, service.dismiss, service.remove_content):
        call.assert_not_awaited()


async def test_an_admin_lists_dismisses_and_removes() -> None:
    status, body, service = await _call(
        OrgRoleName.ADMIN, "GET", "/content-reports?status=dismissed&limit=5"
    )
    assert status == 200 and body is not None
    assert body["total"] == 1 and body["items"][0]["excerpt"] == "Rude"
    assert service.list_reports.await_args.args[1:] == ("dismissed", 0, 5)

    status, body, service = await _call(
        OrgRoleName.ADMIN, "POST", f"/content-reports/{_ID}/dismiss"
    )
    assert status == 200 and service.dismiss.await_args.args[1] == _ID

    status, body, service = await _call(
        OrgRoleName.ADMIN, "POST", f"/content-reports/{_ID}/remove-content"
    )
    assert status == 200 and service.remove_content.await_args.args[1] == _ID


async def test_an_unknown_status_is_refused() -> None:
    status, _, service = await _call(OrgRoleName.ADMIN, "GET", "/content-reports?status=lost")

    assert status == 422
    service.list_reports.assert_not_awaited()


async def test_a_member_reports_a_message() -> None:
    conversation, message = uuid.uuid4(), uuid.uuid4()

    status, body, service = await _call(
        OrgRoleName.MEMBER,
        "POST",
        f"/conversations/{conversation}/messages/{message}/report",
        json={"reason": "harassment", "note": "Again", "block_author": True},
    )

    assert status == 201 and body == {"id": str(_ID), "blocked_author": True}
    _, called_conversation, called_message, data = service.report_message.await_args.args
    assert (called_conversation, called_message) == (conversation, message)
    assert (data.reason, data.note, data.block_author) == ("harassment", "Again", True)


async def test_a_report_with_an_unknown_reason_or_a_long_note_is_refused() -> None:
    path = f"/conversations/{uuid.uuid4()}/messages/{uuid.uuid4()}/report"
    for json in ({"reason": "boring"}, {"reason": "other", "note": "x" * 1001}):
        status, _, service = await _call(OrgRoleName.MEMBER, "POST", path, json=json)
        assert status == 422
        service.report_message.assert_not_awaited()


async def test_a_member_lists_and_lifts_their_blocks() -> None:
    status, body, _ = await _call(OrgRoleName.MEMBER, "GET", "/users/me/blocks")
    assert status == 200 and body is not None
    assert body["items"][0]["name"] == "Wanda"

    status, body, service = await _call(OrgRoleName.MEMBER, "DELETE", f"/users/me/blocks/{_ID}")
    assert status == 204 and body is None
    assert service.unblock.await_args.args[1] == _ID


async def test_a_member_reads_and_gives_consent_to_ai_processing() -> None:
    status, body, _ = await _call(OrgRoleName.MEMBER, "GET", "/users/me/ai-processing")
    assert status == 200 and body is not None
    assert body["providers"] == [{"name": "OpenRouter", "models": ["a/b"]}]

    status, _, service = await _call(OrgRoleName.MEMBER, "POST", "/users/me/ai-processing/consent")
    assert status == 200
    service.consent_to_ai_processing.assert_awaited_once()
