"""GitHub sign-in preserves verified identities and the existing admission path."""

from collections.abc import Callable
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.core import oauth as oauth_module
from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.core.oauth import identity_key, redirect_uri_for, sign_in_client
from app.db.models.user import User
from app.repositories import user_repo
from app.services.sign_in_identity import github_claims
from app.services.user import OAuthAccount, UserService

pytestmark = pytest.mark.anyio


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "signin-client")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", SecretStr("signin-secret"))
    monkeypatch.setattr(oauth_module, "_github_client", None)


@pytest.fixture
def oauth_account(monkeypatch: pytest.MonkeyPatch) -> OAuthAccount:
    user = User(id=uuid4(), email="primary@example.com", is_active=True, credential_version=0)
    monkeypatch.setattr(user_repo, "lock_for_authentication", AsyncMock(return_value=user))
    return OAuthAccount(user=user, is_new_user=False)


def _github_http(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> None:
    real_client = httpx.AsyncClient

    def client(**kwargs: object) -> httpx.AsyncClient:
        assert kwargs["follow_redirects"] is False
        assert kwargs["timeout"] == 10
        assert kwargs["headers"] == {
            "Authorization": "Bearer test-token",
            "Accept": "application/vnd.github+json",
        }
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client)


async def test_login_uses_pkce_and_a_browser_bound_state(
    configured: None, client: httpx.AsyncClient
) -> None:
    response = await client.get(f"{settings.API_V1_STR}/oauth/github/login")
    assert response.status_code == 302
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) == 43
    assert query["state"][0]
    assert query["redirect_uri"] == [redirect_uri_for("github")]
    assert query["scope"] == ["user:email"]


@pytest.mark.security
async def test_unconfigured_github_refuses_login(
    configured: None, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", SecretStr(""))
    assert (await client.get(f"{settings.API_V1_STR}/oauth/github/login")).status_code == 404


@pytest.mark.security
@pytest.mark.parametrize("operation", ["login", "callback"])
async def test_branded_microsoft_sign_in_is_unavailable(
    operation: str, client: httpx.AsyncClient
) -> None:
    response = await client.get(f"{settings.API_V1_STR}/oauth/microsoft/{operation}")
    assert response.status_code == 404


def test_github_client_is_rebuilt_when_credentials_rotate(
    configured: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = sign_in_client("github")
    assert sign_in_client("github") is first
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", SecretStr("rotated"))
    assert sign_in_client("github") is not first


@pytest.mark.parametrize("token", [None, "", 123])
async def test_missing_github_token_refuses_identity(token: object) -> None:
    assert await github_claims(token) is None


async def test_github_uses_numeric_id_and_verified_primary_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user":
            return httpx.Response(
                200, json={"id": 123, "login": "mutable-name", "email": "other@example.com"}
            )
        assert request.url.path == "/user/emails"
        return httpx.Response(
            200,
            json=[
                {"email": "secondary@example.com", "primary": False, "verified": True},
                {"email": "primary@example.com", "primary": True, "verified": True},
            ],
        )

    _github_http(monkeypatch, handler)
    assert await github_claims("test-token") == {
        "sub": "123",
        "email": "primary@example.com",
        "email_verified": True,
        "name": None,
    }


@pytest.mark.security
@pytest.mark.parametrize("primary,verified", [(False, True), (True, False)])
async def test_github_refuses_unverified_or_secondary_email(
    primary: bool, verified: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        data = (
            {"id": 123}
            if request.url.path == "/user"
            else [{"email": "primary@example.com", "primary": primary, "verified": verified}]
        )
        return httpx.Response(200, json=data)

    _github_http(monkeypatch, handler)
    assert await github_claims("test-token") is None


@pytest.mark.parametrize("failure", ["redirect", "denied", "bad-profile", "bad-emails", "timeout"])
async def test_github_provider_failures_are_explicit(
    failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            raise httpx.ReadTimeout("provider timed out")
        if failure in {"redirect", "denied"}:
            return httpx.Response(
                302 if failure == "redirect" else 401, headers={"Location": "https://other.example"}
            )
        if request.url.path == "/user":
            return httpx.Response(
                200, json={"id": True} if failure == "bad-profile" else {"id": 123}
            )
        return httpx.Response(200, content=b"not-json")

    _github_http(monkeypatch, handler)
    with pytest.raises(AuthenticationError, match="GitHub could not verify"):
        await github_claims("test-token")


async def test_callback_issues_only_a_local_exchange_code(
    configured: None,
    oauth_account: OAuthAccount,
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sign_in_client("github"),
        "authorize_access_token",
        AsyncMock(return_value={"access_token": "test-token"}),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"id": 123}
            if request.url.path == "/user"
            else [{"email": "primary@example.com", "primary": True, "verified": True}],
        )

    _github_http(monkeypatch, handler)
    created = AsyncMock(return_value=oauth_account)
    monkeypatch.setattr(UserService, "get_or_create_oauth_account", created)
    response = await client.get(f"{settings.API_V1_STR}/oauth/github/callback")
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert response.status_code == 307
    assert set(query) == {"code"}
    assert created.await_args.kwargs["provider"] == "github"
    assert created.await_args.kwargs["provider_id"] == identity_key("github", "123") == "123"


@pytest.mark.security
async def test_callback_without_browser_state_cannot_create_an_account(
    configured: None, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = AsyncMock()
    monkeypatch.setattr(UserService, "get_or_create_oauth_account", created)
    response = await client.get(
        f"{settings.API_V1_STR}/oauth/github/callback?code=intercepted&state=other"
    )
    assert "error=" in response.headers["location"]
    created.assert_not_awaited()
