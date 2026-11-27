"""Dropbox's token endpoint: the refresh path, and what its refusals may say."""

import logging

import httpx
import pytest
from pydantic import SecretStr

from app.core.exceptions import ExternalServiceError
from app.services.dropbox_oauth import (
    TOKEN_URL,
    AccessToken,
    DropboxOAuth,
    DropboxTokenRefused,
    DropboxUnavailable,
)
from tests.dropbox_fake import (
    APP_KEY,
    APP_SECRET,
    REFRESH_TOKEN,
    DropboxAccount,
    invalid_client,
    invalid_grant,
    server_error,
    throttled,
)

pytestmark = pytest.mark.anyio


def _oauth(account: DropboxAccount) -> DropboxOAuth:
    return DropboxOAuth(httpx.MockTransport(account.handler))


async def _refresh(oauth: DropboxOAuth, *, token: str = REFRESH_TOKEN) -> AccessToken:
    return await oauth.refresh(APP_KEY, SecretStr(APP_SECRET), SecretStr(token))


async def test_a_refresh_token_is_exchanged_for_an_access_token() -> None:
    account = DropboxAccount()
    oauth = _oauth(account)

    token = await _refresh(oauth)
    await oauth.aclose()

    assert token.value.get_secret_value().startswith("sl.")
    assert len(token.value.get_secret_value()) == 1501
    assert token.expires_in == 14400
    request = account.requests[0]
    assert str(request.url) == TOKEN_URL
    assert request.content.decode().count("grant_type=refresh_token") == 1
    assert "authorization" not in request.headers


@pytest.mark.security
async def test_the_access_token_never_shows_in_a_repr() -> None:
    token = await _refresh(_oauth(DropboxAccount()))

    assert token.value.get_secret_value() not in repr(token)


@pytest.mark.security
@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (invalid_grant(), "invalid_grant"),
        (invalid_client(), "invalid_client"),
        (httpx.Response(401, json={"error": "invalid_client"}), "invalid_client"),
        (httpx.Response(400, json={"error": "Not A Code: prose"}), "HTTP 400"),
        (httpx.Response(400, json={"error": 5}), "HTTP 400"),
        (httpx.Response(400, json=["not", "an", "object"]), "HTTP 400"),
        (httpx.Response(400, text="Error in call to API function"), "HTTP 400"),
    ],
)
async def test_a_refusal_is_a_tag_and_never_dropbox_prose(
    answer: httpx.Response, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", answer)

    with caplog.at_level(logging.WARNING), pytest.raises(DropboxTokenRefused) as caught:
        await _refresh(_oauth(account))

    assert caught.value.code == code
    assert str(caught.value) == code
    assert "req-0123456789abcdef" in caplog.text
    assert REFRESH_TOKEN not in caplog.text + str(caught.value)
    assert APP_SECRET not in caplog.text + str(caught.value)


@pytest.mark.security
async def test_the_fake_refuses_a_revoked_refresh_token_and_a_wrong_secret() -> None:
    account = DropboxAccount()

    with pytest.raises(DropboxTokenRefused) as revoked:
        await _refresh(_oauth(account), token="revoked-" + REFRESH_TOKEN)
    with pytest.raises(DropboxTokenRefused) as wrong:
        await _oauth(account).refresh(APP_KEY, SecretStr("wrong"), SecretStr(REFRESH_TOKEN))

    assert (revoked.value.code, wrong.value.code) == ("invalid_grant", "invalid_client")


@pytest.mark.parametrize(
    ("answer", "retry_after"),
    [
        (throttled(7), 7.0),
        (throttled(None, header=False), None),
        (httpx.Response(429, headers={"retry-after": "Wed, 21 Oct"}), None),
        (server_error(500), None),
        (server_error(502), None),
        (server_error(503), None),
        (server_error(504), None),
    ],
)
async def test_throttling_and_server_errors_are_unavailable_with_the_wait_asked_for(
    answer: httpx.Response, retry_after: float | None
) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", answer)

    with pytest.raises(DropboxUnavailable) as caught:
        await _refresh(_oauth(account))

    assert caught.value.retry_after == retry_after


async def test_a_transport_error_is_unavailable_and_keeps_its_text_out() -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.ConnectError("https://internal.example/secret"))

    with pytest.raises(DropboxUnavailable) as caught:
        await _refresh(_oauth(account))

    assert "internal.example" not in str(caught.value)
    assert caught.value.__suppress_context__


async def test_any_other_status_names_only_the_number() -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.Response(418, text="teapot sl.secret"))

    with pytest.raises(ExternalServiceError) as caught:
        await _refresh(_oauth(account))

    assert caught.value.message == "Dropbox answered HTTP 418 when the app signed in."


@pytest.mark.security
@pytest.mark.parametrize(
    "body",
    [
        {"access_token": 5, "expires_in": "soon"},
        {"token_type": "bearer"},
        "not an object",
    ],
)
async def test_an_answer_with_no_usable_token_is_refused_without_quoting_it(body: object) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.Response(200, json=body))

    with pytest.raises(ExternalServiceError) as caught:
        await _refresh(_oauth(account))

    assert caught.value.message == "Dropbox answered the sign-in with no usable token."
    assert caught.value.__suppress_context__
    assert "bearer" not in repr(caught.value)
