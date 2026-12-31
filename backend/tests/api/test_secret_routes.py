"""The secrets API, through the app.

`tests/api/test_platform_routes.py` proves each of these routes is gated on
`connections:manage` and nothing else. What is left is what the routes
actually return - and the one thing that must never appear in any of it.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.core.secret_kinds import SecretKind
from app.main import app
from app.services.authz.types import Credential, Execution, Principal
from app.services.dropbox_oauth import PreviousAuthorization
from app.services.organization_secret import SecretUpdateOutcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORGANIZATION_ID = uuid.uuid4()
_SECRET_ID = uuid.uuid4()


def _row(**overrides: Any) -> MagicMock:
    row = MagicMock()
    row.id = _SECRET_ID
    row.name = "Weather API"
    row.description = "Used by the forecast capability"
    row.kind = SecretKind.API_KEY.value
    row.hint = "4242"
    # Who stored it and what it is holding up. Both are read off the row rather
    # than joined per request, so a route test has to carry them.
    row.created_by_user_id = None
    row.created_by_email = "owner@acme.test"
    row.created_by_avatar_url = None
    row.shared_with = 0
    row.used_by = []
    # What the key is for, and how far it reaches. Both are read off the row,
    # so a route test has to carry them.
    row.purpose = "openai"
    row.visibility = "org"
    row.owner_user_id = None
    row.owner_email = None
    row.created_at = datetime.now(UTC)
    row.updated_at = None
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


@pytest.fixture
def service() -> MagicMock:
    stub = MagicMock()
    stub.list_secrets = AsyncMock(return_value=[_row()])
    stub.create = AsyncMock(return_value=_row())
    stub.update_reporting = AsyncMock(return_value=SecretUpdateOutcome(_row(name="Weather")))
    stub.delete = AsyncMock(return_value=None)
    return stub


@pytest.fixture
def client(service: MagicMock, mock_redis: MagicMock) -> Iterator[Any]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
        custom_role_id=None,
        role_perms=None,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_secret_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _url(tail: str) -> str:
    return f"{settings.API_V1_STR}/secrets{tail}"


class TestListing:
    @pytest.mark.parametrize("permission", [Perm.SECRETS_CREATE, Perm.SECRETS_EDIT])
    async def test_creation_forms_do_not_require_or_grant_listing_stored_secrets(
        self, client, permission: Perm
    ) -> None:
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION_ID,
            active_member_role=CUSTOM_ROLE,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=uuid.uuid4(),
            role_perms=((permission, Scope.ALL),),
        )
        app.dependency_overrides[deps.get_auth_context] = lambda: ctx
        async with client() as opened:
            for path in ("/kinds", "/purposes"):
                response = await opened.get(_url(path))
                assert response.status_code == (200 if permission is Perm.SECRETS_CREATE else 403)
            assert (await opened.get(_url(""))).status_code == 403

    async def test_a_secret_is_identified_by_name_kind_and_hint(self, client) -> None:
        async with client() as opened:
            response = await opened.get(_url(""))

        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["name"] == "Weather API"
        assert body["items"][0]["kind"] == "api_key"
        assert body["items"][0]["hint"] == "4242"

    async def test_the_response_carries_nothing_that_could_be_a_value(self, client) -> None:
        """The listing is the surface a UI reads; the value is not on it."""
        async with client() as opened:
            response = await opened.get(_url(""))

        assert "value" not in response.json()["items"][0]
        assert "sealed_secret" not in response.json()["items"][0]

    async def test_the_kinds_endpoint_ships_a_form_schema_for_each_shape(self, client) -> None:
        """The frontend generates its forms from these rather than from a second list."""
        async with client() as opened:
            response = await opened.get(_url("/kinds"))

        assert response.status_code == 200
        kinds = {entry["kind"] for entry in response.json()["items"]}
        assert kinds == {
            "api_key",
            "webhook_credentials",
            "azure_openai",
            "aws_credentials",
            "gcp_service_account",
            "github_oauth_app",
            "github_app",
            "google_oauth_app",
            "git_token",
            "entra_app",
            "dropbox_app",
            "http_credential",
            "microsoft_oauth_app",
            "slack_oauth_app",
            "mcp_oauth_client",
            "openai_codex",
            "openai_chatgpt",
            "smtp_account",
            "member_assertion_key",
        }
        assert all(entry["json_schema"]["properties"] for entry in response.json()["items"])

        webhook = next(
            entry for entry in response.json()["items"] if entry["kind"] == "webhook_credentials"
        )
        schema = webhook["json_schema"]
        assert set(schema["required"]) == {"username", "password"}
        for field in ("username", "password"):
            assert schema["properties"][field]["writeOnly"] is True
            assert schema["properties"][field]["format"] == "password"


class TestWriting:
    async def test_creating_passes_the_typed_value_through_and_returns_only_a_hint(
        self, client, service
    ) -> None:
        async with client() as opened:
            response = await opened.post(
                _url(""),
                json={
                    "name": "Weather API",
                    "value": {"kind": "api_key", "api_key": "wx-live-abcd4242"},
                },
            )

        assert response.status_code == 201
        assert "wx-live-abcd4242" not in response.text
        assert service.create.call_args.kwargs["value"].kind is SecretKind.API_KEY

    async def test_an_http_credential_can_be_stored_and_rotated(self, client, service) -> None:
        """A workflow's HTTP step authenticates with this kind, so the vault must take it."""
        value = {
            "kind": "http_credential",
            "token": "tok-abcdef-123456",
            "origins": ["https://api.example.com"],
        }
        async with client() as opened:
            created = await opened.post(_url(""), json={"name": "Weather", "value": value})
            rotated = await opened.patch(_url(f"/{_SECRET_ID}"), json={"value": value})

        assert created.status_code == 201
        assert rotated.status_code == 200
        assert "tok-abcdef-123456" not in created.text
        assert service.create.call_args.kwargs["value"].kind is SecretKind.HTTP_CREDENTIAL
        assert service.update_reporting.call_args.kwargs["value"].kind is SecretKind.HTTP_CREDENTIAL

    async def test_a_microsoft_oauth_app_can_be_stored_and_rotated(self, client, service) -> None:
        """The Outlook trigger signs in through this kind, so the vault must take it."""
        value = {
            "kind": "microsoft_oauth_app",
            "tenant_id": "contoso.onmicrosoft.com",
            "client_id": "11111111-2222-3333-4444-555555555555",
            "client_secret": "ms-secret-abcdef-123456",
        }
        async with client() as opened:
            created = await opened.post(_url(""), json={"name": "Outlook", "value": value})
            rotated = await opened.patch(_url(f"/{_SECRET_ID}"), json={"value": value})

        assert created.status_code == 201
        assert rotated.status_code == 200
        assert "ms-secret-abcdef-123456" not in created.text
        assert service.create.call_args.kwargs["value"].kind is SecretKind.MICROSOFT_OAUTH_APP
        assert (
            service.update_reporting.call_args.kwargs["value"].kind
            is SecretKind.MICROSOFT_OAUTH_APP
        )

    async def test_a_value_that_does_not_match_its_kind_is_refused_by_the_schema(
        self, client, service
    ) -> None:
        """The discriminated union is the validation; nothing reaches the service."""
        async with client() as opened:
            response = await opened.post(
                _url(""),
                json={"name": "AWS", "value": {"kind": "aws_credentials", "api_key": "sk"}},
            )

        assert response.status_code == 422
        assert service.create.await_count == 0

    async def test_the_keyless_shape_cannot_be_stored_as_a_secret(self, client) -> None:
        """ "No credential" is a state a provider can be in, not a secret to keep."""
        async with client() as opened:
            response = await opened.post(
                _url(""), json={"name": "Nothing", "value": {"kind": "none"}}
            )

        assert response.status_code == 422

    async def test_patching_forwards_only_what_was_sent(self, client, service) -> None:
        async with client() as opened:
            response = await opened.patch(_url(f"/{_SECRET_ID}"), json={"name": "Weather"})

        assert response.status_code == 200
        assert response.json()["name"] == "Weather"
        assert service.update_reporting.call_args.kwargs == {
            "name": "Weather",
            "description": None,
            "value": None,
            "endpoints": None,
        }

    async def test_a_rotation_reports_what_became_of_the_earlier_authorization(
        self, client, service
    ) -> None:
        service.update_reporting.return_value = SecretUpdateOutcome(
            _row(), PreviousAuthorization.REVOKING
        )
        async with client() as opened:
            response = await opened.patch(_url(f"/{_SECRET_ID}"), json={"name": "Weather"})

        assert response.json()["previous_authorization"] == "revoking"

    async def test_a_patch_with_no_authorization_to_report_says_null(self, client) -> None:
        async with client() as opened:
            response = await opened.patch(_url(f"/{_SECRET_ID}"), json={"name": "Weather"})

        assert response.json()["previous_authorization"] is None

    async def test_deleting_answers_with_no_content(self, client, service) -> None:
        async with client() as opened:
            response = await opened.delete(_url(f"/{_SECRET_ID}"))

        assert response.status_code == 204
        assert service.delete.call_args.args[1] == _SECRET_ID


class TestSigningInWithChatGPT:
    """The one secret stored by finishing a sign-in rather than by posting it."""

    @pytest.fixture
    def codex(self) -> Iterator[MagicMock]:
        stub = MagicMock()
        stub.start_sign_in = AsyncMock(
            return_value="https://auth.openai.com/oauth/authorize?state=s"
        )
        stub.create = AsyncMock(
            return_value=_row(
                kind=SecretKind.OPENAI_CODEX.value, purpose="openai_codex", hint="abcd"
            )
        )
        stub.reconnect = AsyncMock(
            return_value=_row(
                kind=SecretKind.OPENAI_CODEX.value, purpose="openai_codex", hint="abcd"
            )
        )
        app.dependency_overrides[deps.get_openai_codex_service] = lambda: stub
        yield stub

    async def test_starting_answers_with_where_to_send_the_person(self, client, codex) -> None:
        async with client() as opened:
            response = await opened.post(_url("/openai-codex/sign-in"))

        assert response.status_code == 200
        assert response.json() == {
            "authorization_url": "https://auth.openai.com/oauth/authorize?state=s"
        }

    @pytest.mark.security
    async def test_a_sign_in_cannot_be_posted_as_a_value(self, client, service) -> None:
        """Only finishing the flow writes one: posted as a value it would be any
        pair of tokens, bound to nobody's sign-in."""
        value = {
            "kind": "openai_codex",
            "access_token": "a" * 40,
            "refresh_token": "r" * 40,
            "account_id": "acct",
            "expires_at": "2030-01-01T00:00:00Z",
        }
        async with client() as opened:
            created = await opened.post(_url(""), json={"name": "Mine", "value": value})
            rotated = await opened.patch(_url(f"/{uuid.uuid4()}"), json={"value": value})

        assert (created.status_code, rotated.status_code) == (422, 422)
        service.create.assert_not_called()

    async def test_a_viewer_may_start_one_to_reconnect_a_secret_granted_to_them(
        self, client, codex
    ) -> None:
        """Starting stores nothing; the reconnect it ends in checks the grant."""
        app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION_ID,
            active_member_role=OrgRoleName.VIEWER,
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
            custom_role_id=None,
            role_perms=None,
        )
        async with client() as opened:
            response = await opened.post(_url("/openai-codex/sign-in"))

        assert response.status_code == 200

    async def test_finishing_stores_it_private_unless_told_otherwise(self, client, codex) -> None:
        callback = "http://localhost:1455/auth/callback?code=the-code&state=s"
        async with client() as opened:
            response = await opened.post(
                _url("/openai-codex"), json={"name": "My ChatGPT", "callback_url": callback}
            )

        assert response.status_code == 201
        assert response.json()["kind"] == "openai_codex"
        assert "the-code" not in response.text
        assert codex.create.call_args.kwargs == {
            "callback_url": callback,
            "device_state": None,
            "name": "My ChatGPT",
            "description": None,
            "visibility": "private",
        }

    async def test_a_device_code_replaces_the_pasted_address(self, client, codex) -> None:
        from app.services.openai_codex import DeviceSignIn

        codex.start_device_sign_in = AsyncMock(
            return_value=DeviceSignIn("st", "CODE-1", "https://auth.openai.com/codex/device", 5)
        )
        codex.poll_device_sign_in = AsyncMock(return_value=False)
        async with client() as opened:
            started = await opened.post(_url("/openai-codex/device"))
            polled = await opened.post(_url("/openai-codex/device/st"))
            created = await opened.post(
                _url("/openai-codex"), json={"name": "My ChatGPT", "device_state": "st"}
            )
            reconnected = await opened.put(
                _url(f"/{_SECRET_ID}/openai-codex"), json={"device_state": "st"}
            )
            ambiguous = await opened.put(
                _url(f"/{_SECRET_ID}/openai-codex"),
                json={"device_state": "st", "callback_url": "?code=c&state=s"},
            )
        assert started.json()["user_code"] == "CODE-1" and polled.json() == {"authorized": False}
        assert created.status_code == 201
        assert codex.create.call_args.kwargs["device_state"] == "st"
        assert codex.create.call_args.kwargs["callback_url"] is None
        assert reconnected.status_code == 200
        assert codex.reconnect.call_args.kwargs == {"callback_url": None, "device_state": "st"}
        assert ambiguous.status_code == 422

    async def test_reconnecting_signs_in_again_in_place(self, client, codex) -> None:
        async with client() as opened:
            response = await opened.put(
                _url(f"/{_SECRET_ID}/openai-codex"), json={"callback_url": "?code=c&state=s"}
            )

        assert response.status_code == 200
        assert codex.reconnect.call_args.args[1] == _SECRET_ID
        assert codex.reconnect.call_args.kwargs == {
            "callback_url": "?code=c&state=s",
            "device_state": None,
        }

    async def test_an_empty_paste_never_reaches_the_service(self, client, codex) -> None:
        async with client() as opened:
            response = await opened.post(
                _url("/openai-codex"), json={"name": "My ChatGPT", "callback_url": ""}
            )

        assert response.status_code == 422
        assert codex.create.await_count == 0


class TestOfficialChatGPTPlan:
    @pytest.fixture
    def official(self) -> Iterator[MagicMock]:
        from app.services.chatgpt_plan import ConnectedChatGPT

        row = _row(
            kind="openai_chatgpt",
            purpose="openai_chatgpt",
            visibility="private",
            owner_user_id=uuid.uuid4(),
        )
        row.access_token = "never-return-access"
        row.refresh_token = "never-return-refresh"
        stub = MagicMock()
        stub.start_sign_in = AsyncMock(
            return_value="https://auth.openai.com/oauth/authorize?state=official"
        )
        stub.create = AsyncMock(return_value=ConnectedChatGPT(row, False))
        stub.reconnect = AsyncMock(return_value=ConnectedChatGPT(row, True))
        app.dependency_overrides[deps.get_chatgpt_plan_service] = lambda: stub
        yield stub

    async def test_start_is_separate_from_codex_and_complete_reports_declined_plan_consent(
        self, client, official
    ) -> None:
        async with client() as opened:
            response = await opened.post(_url("/openai-chatgpt/sign-in"))
            assert (
                response.status_code == 200 and "official" in response.json()["authorization_url"]
            )
            result = await opened.post(
                _url("/openai-chatgpt"),
                json={
                    "name": "My official plan",
                    "callback_url": "http://127.0.0.1:1455/auth/callback?code=c&state=s",
                },
            )
        assert result.status_code == 201
        assert result.json()["plan_usage_granted"] is False
        assert result.json()["connection"]["kind"] == "openai_chatgpt"
        assert "never-return" not in result.text and "refresh_token" not in result.text
        assert official.create.call_args.kwargs["visibility"].value == "private"

    async def test_reconnect_preserves_the_secret_id_and_returns_only_safe_metadata(
        self, client, official
    ) -> None:
        async with client() as opened:
            result = await opened.put(
                _url(f"/{_SECRET_ID}/openai-chatgpt"),
                json={"callback_url": "http://127.0.0.1:1455/auth/callback?code=c&state=s"},
            )
        assert result.status_code == 200 and result.json()["plan_usage_granted"] is True
        assert result.json()["connection"]["id"] == str(_SECRET_ID)
        assert "never-return" not in result.text
        assert official.reconnect.call_args.args[1] == _SECRET_ID
