"""The Dropbox authorization routes, through the app: shapes, statuses and what never comes back."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
from app.core.secret_kinds import SecretKind
from app.main import app
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.dropbox_authorization import (
    AuthorizationResult,
    DropboxAuthorizationService,
    HeldAuthorization,
)
from app.services.dropbox_oauth import PreviousAuthorization

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_SECRET_ID = uuid.uuid4()
_NONCE = "n" * 43
_STATE = "s" * 43
_APP_SECRET = "app-secret-value-123"


def _row() -> MagicMock:
    row = MagicMock()
    row.id = _SECRET_ID
    row.name = "Dropbox"
    row.description = None
    row.kind = SecretKind.DROPBOX_APP.value
    row.hint = "2345"
    row.created_by_user_id = None
    row.created_by_email = None
    row.created_by_avatar_url = None
    row.shared_with = 0
    row.used_by = []
    row.purpose = "dropbox"
    row.visibility = "org"
    row.owner_user_id = None
    row.owner_email = None
    row.created_at = datetime.now(UTC)
    row.updated_at = None
    return row


@pytest.fixture
def service() -> MagicMock:
    stub = MagicMock()
    stub.redirect_uri = DropboxAuthorizationService.redirect_uri
    stub.start_create = AsyncMock(return_value="https://www.dropbox.com/oauth2/authorize?x=1")
    stub.start_reconnect = AsyncMock(return_value="https://www.dropbox.com/oauth2/authorize?y=2")
    stub.complete = AsyncMock(return_value=AuthorizationResult(hold="h" * 43))
    stub.held = AsyncMock(
        return_value=HeldAuthorization(
            name="Dropbox",
            description=None,
            visibility="org",
            app_key="abcdefghij12345",
            hold_id="i" * 22,
            expires_at=datetime.now(UTC),
        )
    )
    stub.create_from_hold = AsyncMock(return_value=_row())
    stub.discard_hold = AsyncMock(return_value=None)
    return stub


@pytest.fixture
def client(service: MagicMock, mock_redis: MagicMock) -> Iterator[Any]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_dropbox_authorization_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _url(tail: str) -> str:
    return f"{settings.API_V1_STR}/secrets{tail}"


def _create_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "browser_nonce": _NONCE,
        "app_key": "abcdefghij12345",
        "app_secret": _APP_SECRET,
        "name": "Dropbox",
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize(
    ("frontend", "accepted"),
    [
        ("https://agenticos.example.com", True),
        ("http://localhost:3000", True),
        ("http://example.com", False),
    ],
)
async def test_the_redirect_address_says_whether_dropbox_takes_it(
    client: Any, monkeypatch: pytest.MonkeyPatch, frontend: str, accepted: bool
) -> None:
    monkeypatch.setattr(settings, "FRONTEND_URL", frontend)
    async with client() as opened:
        response = await opened.get(_url("/dropbox/redirect-uri"))

    assert response.status_code == 200
    assert response.json() == {
        "redirect_uri": f"{frontend}/api/secrets/dropbox/callback",
        "accepted_by_dropbox": accepted,
    }


async def test_starting_a_new_credential_answers_the_address_and_never_the_secret(
    client: Any, service: MagicMock
) -> None:
    async with client() as opened:
        response = await opened.post(
            _url("/dropbox/authorize"), json=_create_body(description="Team", visibility="org")
        )

    assert response.status_code == 200
    assert response.json() == {"authorization_url": "https://www.dropbox.com/oauth2/authorize?x=1"}
    assert _APP_SECRET not in response.text
    kwargs = service.start_create.call_args.kwargs
    assert kwargs["app_secret"].get_secret_value() == _APP_SECRET
    assert kwargs["visibility"].value == "org"


@pytest.mark.parametrize(
    "overrides",
    [
        {"browser_nonce": "short"},
        {"browser_nonce": "!" * 43},
        {"app_key": "not a key!"},
        {"app_secret": "short"},
        {"name": ""},
    ],
)
async def test_a_malformed_start_is_refused_before_the_service(
    client: Any, service: MagicMock, overrides: dict[str, object]
) -> None:
    async with client() as opened:
        response = await opened.post(_url("/dropbox/authorize"), json=_create_body(**overrides))

    assert response.status_code == 422
    assert service.start_create.await_count == 0
    assert _APP_SECRET not in response.text


async def test_authorizing_again_posts_only_the_nonce(client: Any, service: MagicMock) -> None:
    async with client() as opened:
        response = await opened.post(
            _url(f"/{_SECRET_ID}/dropbox/authorize"), json={"browser_nonce": _NONCE}
        )

    assert response.status_code == 200
    assert response.json() == {"authorization_url": "https://www.dropbox.com/oauth2/authorize?y=2"}
    assert service.start_reconnect.call_args.args[1:] == (_SECRET_ID, _NONCE)


async def test_a_callback_for_a_new_credential_answers_the_hold_and_no_credential(
    client: Any, service: MagicMock
) -> None:
    async with client() as opened:
        response = await opened.post(
            _url("/dropbox/callback"),
            json={"state": _STATE, "code": "the-code", "browser_nonce": _NONCE},
        )

    assert response.status_code == 200
    assert response.json() == {
        "credential": None,
        "hold": "h" * 43,
        "previous_authorization": None,
    }
    assert "refresh_token" not in response.text
    assert service.complete.call_args.kwargs == {
        "state": _STATE,
        "code": "the-code",
        "browser_nonce": _NONCE,
    }


async def test_a_renewal_reports_what_became_of_the_earlier_authorization(
    client: Any, service: MagicMock
) -> None:
    service.complete.return_value = AuthorizationResult(
        secret=_row(), previous_authorization=PreviousAuthorization.REVOKING
    )
    async with client() as opened:
        response = await opened.post(
            _url("/dropbox/callback"),
            json={"state": _STATE, "code": "c", "browser_nonce": _NONCE},
        )

    body = response.json()
    assert body["hold"] is None
    assert body["credential"]["kind"] == "dropbox_app"
    assert body["credential"]["hint"] == "2345"
    assert body["previous_authorization"] == "revoking"


async def test_a_refusal_reaches_the_browser_with_its_code_and_no_vendor_text(
    client: Any, service: MagicMock
) -> None:
    service.complete.side_effect = BadRequestError(
        message="Dropbox returned no refresh token. Start again.",
        details={"code": "no_refresh_token"},
    )
    async with client() as opened:
        response = await opened.post(
            _url("/dropbox/callback"),
            json={"state": _STATE, "code": "c", "browser_nonce": _NONCE},
        )

    assert response.status_code == 400
    assert response.json()["error"]["details"]["code"] == "no_refresh_token"


@pytest.mark.parametrize(
    "body",
    [
        {"state": "short", "code": "c", "browser_nonce": _NONCE},
        {"state": _STATE, "code": "", "browser_nonce": _NONCE},
        {"state": _STATE, "code": "c", "browser_nonce": "x"},
        {"state": _STATE, "code": "c" * 513, "browser_nonce": _NONCE},
    ],
)
async def test_a_malformed_callback_never_reaches_the_service(
    client: Any, service: MagicMock, body: dict[str, str]
) -> None:
    async with client() as opened:
        response = await opened.post(_url("/dropbox/callback"), json=body)

    assert response.status_code == 422
    assert service.complete.await_count == 0


async def test_saving_a_hold_answers_the_new_credential_and_never_a_value(
    client: Any, service: MagicMock
) -> None:
    async with client() as opened:
        response = await opened.post(
            _url("/dropbox/held"),
            json={
                "hold": "h" * 43,
                "hold_id": "i" * 22,
                "name": "Team",
                "description": "Folders",
                "visibility": "org",
            },
        )

    assert response.status_code == 201
    assert response.json()["kind"] == "dropbox_app"
    assert "refresh_token" not in response.text
    kwargs = service.create_from_hold.call_args.kwargs
    assert kwargs["handle"] == "h" * 43
    assert kwargs["hold_id"] == "i" * 22
    assert (kwargs["name"], kwargs["description"]) == ("Team", "Folders")
    assert kwargs["visibility"].value == "org"


@pytest.mark.parametrize(
    "body",
    [
        {"hold": "short", "hold_id": "i" * 22, "name": "Team"},
        {"hold": "!" * 43, "hold_id": "i" * 22, "name": "Team"},
        {"hold": "h" * 43, "name": "Team"},
        {"hold": "h" * 43, "hold_id": "short", "name": "Team"},
        {"hold": "h" * 43, "hold_id": "i" * 22, "name": ""},
        {"hold": "h" * 43, "hold_id": "i" * 22, "name": "Team", "description": "d" * 1001},
        {"hold": "h" * 43, "hold_id": "i" * 22, "name": "Team", "visibility": "everyone"},
    ],
)
async def test_a_malformed_save_never_reaches_the_service(
    client: Any, service: MagicMock, body: dict[str, str]
) -> None:
    async with client() as opened:
        response = await opened.post(_url("/dropbox/held"), json=body)

    assert response.status_code == 422
    assert service.create_from_hold.await_count == 0


async def test_discarding_a_hold_answers_no_content(client: Any, service: MagicMock) -> None:
    async with client() as opened:
        response = await opened.post(
            _url("/dropbox/held/discard"), json={"hold": "h" * 43, "hold_id": "x" * 16}
        )
        malformed = await opened.post(_url("/dropbox/held/discard"), json={"hold": "h" * 43})

    assert response.status_code == 204
    service.discard_hold.assert_awaited_once_with(ANY, handle="h" * 43, hold_id="x" * 16)
    assert malformed.status_code == 422


async def test_the_held_form_is_read_back_with_its_reference_and_nothing_secret(
    client: Any, service: MagicMock
) -> None:
    async with client() as opened:
        response = await opened.post(_url("/dropbox/held/read"), json={"hold": "h" * 43})
        malformed = await opened.post(_url("/dropbox/held/read"), json={"hold": "x"})

    assert response.status_code == 200
    body = response.json()
    assert sorted(body) == ["app_key", "description", "expires_at", "hold_id", "name", "visibility"]
    assert body["hold_id"] == "i" * 22
    assert service.held.call_args.kwargs == {"handle": "h" * 43}
    assert malformed.status_code == 422
