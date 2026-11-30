"""Dropbox's token endpoint: the refresh path, and what its refusals may say."""

import asyncio
import base64
import hashlib
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.core.exceptions import ExternalServiceError
from app.core.secret_kinds import DropboxAppSecret
from app.services.dropbox_oauth import (
    REVOKE_URL,
    TOKEN_URL,
    AccessToken,
    DropboxOAuth,
    DropboxTokenRefused,
    DropboxUnavailable,
    Grant,
    PreviousAuthorization,
    retire_authorization,
)
from tests.dropbox_fake import (
    ACCOUNT_ID,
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


# -- revoke -----------------------------------------------------------------------


async def _signed_in(account: DropboxAccount) -> SecretStr:
    return (await _refresh(_oauth(account))).value


async def test_a_revoke_sends_the_access_token_as_a_bearer_and_no_body() -> None:
    account = DropboxAccount()
    token = await _signed_in(account)

    await _oauth(account).revoke(token)

    request = account.requests[-1]
    assert str(request.url) == REVOKE_URL
    assert request.headers["authorization"] == f"Bearer {token.get_secret_value()}"
    assert request.content == b""
    assert account.lineage_revoked


@pytest.mark.security
async def test_a_revoked_access_token_is_refused_with_the_tag_and_no_prose(
    caplog: pytest.LogCaptureFixture,
) -> None:
    account = DropboxAccount()

    with caplog.at_level(logging.WARNING), pytest.raises(DropboxTokenRefused) as caught:
        await _oauth(account).revoke(SecretStr("sl.not-a-token"))

    assert caught.value.code == "invalid_access_token"
    assert "sl.not-a-token" not in caplog.text + str(caught.value)
    assert "req-0123456789abcdef" in caplog.text


@pytest.mark.parametrize(
    "answer", [throttled(3), server_error(500), httpx.ConnectError("https://internal.example")]
)
async def test_a_revoke_that_cannot_be_answered_is_unavailable(
    answer: httpx.Response | Exception,
) -> None:
    account = DropboxAccount()
    account.queue("auth/token/revoke", answer)

    with pytest.raises(DropboxUnavailable):
        await _oauth(account).revoke(SecretStr("sl.x"))


async def test_a_revoke_answered_with_another_status_names_only_the_number() -> None:
    account = DropboxAccount()
    account.queue("auth/token/revoke", httpx.Response(418, text="teapot sl.secret"))

    with pytest.raises(ExternalServiceError) as caught:
        await _oauth(account).revoke(SecretStr("sl.x"))

    assert caught.value.message == "Dropbox answered HTTP 418 when an authorization was revoked."
    assert "sl.secret" not in repr(caught.value)


# -- retire_authorization ---------------------------------------------------------


def _app(token: str = REFRESH_TOKEN) -> DropboxAppSecret:
    return DropboxAppSecret(
        app_key=APP_KEY, app_secret=SecretStr(APP_SECRET), refresh_token=SecretStr(token)
    )


async def _retire(
    account: DropboxAccount,
    *,
    previous: DropboxAppSecret | None = None,
    shared: bool = False,
) -> PreviousAuthorization:
    return await retire_authorization(_oauth(account), previous or _app(), shared=shared)


def _revoke_calls(account: DropboxAccount) -> int:
    return sum(1 for request in account.requests if request.url.path.endswith("token/revoke"))


async def test_the_earlier_lineage_is_revoked() -> None:
    account = DropboxAccount()

    assert await _retire(account) is PreviousAuthorization.REVOKED
    assert _revoke_calls(account) == 1


async def test_a_deleted_credential_is_revoked() -> None:
    account = DropboxAccount()

    assert await _retire(account) is PreviousAuthorization.REVOKED
    assert account.tokens_issued == 1


async def test_an_already_revoked_refresh_token_counts_as_revoked_with_no_revoke_call() -> None:
    account = DropboxAccount()

    assert await _retire(account, previous=_app("revoked-" + REFRESH_TOKEN)) is (
        PreviousAuthorization.REVOKED
    )
    assert _revoke_calls(account) == 0


@pytest.mark.parametrize(
    "answer", [invalid_client(), throttled(), server_error(), httpx.ConnectError("x")]
)
async def test_a_refresh_dropbox_cannot_honour_leaves_it_not_revoked(
    answer: httpx.Response | Exception,
) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", answer)

    assert await _retire(account) is PreviousAuthorization.NOT_REVOKED
    assert _revoke_calls(account) == 0


async def test_an_unexpected_refresh_answer_leaves_it_not_revoked() -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.Response(418))

    assert await _retire(account) is PreviousAuthorization.NOT_REVOKED


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(401, json={"error": {".tag": "invalid_access_token"}}),
        server_error(),
        httpx.ConnectError("x"),
    ],
)
async def test_a_revoke_dropbox_refuses_leaves_it_not_revoked(
    answer: httpx.Response | Exception,
) -> None:
    account = DropboxAccount()
    account.queue("auth/token/revoke", answer)

    assert await _retire(account) is PreviousAuthorization.NOT_REVOKED


async def test_a_token_another_credential_holds_is_kept_with_no_request_at_all() -> None:
    account = DropboxAccount()

    assert await _retire(account, shared=True) is PreviousAuthorization.KEPT
    assert account.requests == []


async def test_the_fifteen_second_bound_leaves_it_not_revoked(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("app.services.dropbox_oauth.RETIRE_TIMEOUT_SECONDS", 0.01)

    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        raise AssertionError

    oauth = DropboxOAuth(httpx.MockTransport(never))
    with caplog.at_level(logging.WARNING):
        outcome = await retire_authorization(oauth, _app(), shared=False)

    assert outcome is PreviousAuthorization.NOT_REVOKED
    assert REFRESH_TOKEN not in caplog.text


@pytest.mark.security
async def test_no_token_reaches_a_log_whatever_the_outcome(
    caplog: pytest.LogCaptureFixture,
) -> None:
    account = DropboxAccount()
    account.queue("auth/token/revoke", server_error())

    with caplog.at_level(logging.DEBUG):
        await _retire(account, previous=_app("another-" + REFRESH_TOKEN))

    assert REFRESH_TOKEN not in caplog.text
    assert APP_SECRET not in caplog.text
    assert "sl." not in caplog.text


async def test_a_programming_error_is_not_swallowed() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        await retire_authorization(DropboxOAuth(httpx.MockTransport(broken)), _app(), shared=False)


# -- exchange_code ----------------------------------------------------------------


def _challenge(verifier: str) -> str:
    return (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )


async def _exchange(
    account: DropboxAccount, *, code: str = "c0de", verifier: str = "v" * 64
) -> Grant:
    return await _oauth(account).exchange_code(
        app_key=APP_KEY,
        app_secret=SecretStr(APP_SECRET),
        code=code,
        code_verifier=verifier,
        redirect_uri="https://console.example/api/secrets/dropbox/callback",
    )


async def test_a_code_is_exchanged_for_a_refresh_token_and_the_account() -> None:
    account = DropboxAccount()
    account.issue_code("c0de", _challenge("v" * 64))

    grant = await _exchange(account)

    assert grant.refresh_token is not None
    assert grant.refresh_token.get_secret_value().startswith("issued-refresh-")
    assert grant.account_id == ACCOUNT_ID
    assert len(ACCOUNT_ID) == len("dbid:") + 40
    form = account.requests[0].content.decode()
    assert "code_verifier=" in form
    assert "client_secret=" in form
    assert "redirect_uri=https%3A%2F%2Fconsole.example" in form
    assert "access_token" not in repr(grant)


@pytest.mark.security
async def test_a_used_code_or_a_wrong_verifier_is_invalid_grant() -> None:
    account = DropboxAccount()
    account.issue_code("c0de", _challenge("v" * 64))

    with pytest.raises(DropboxTokenRefused) as wrong:
        await _exchange(account, verifier="w" * 64)
    with pytest.raises(DropboxTokenRefused) as reused:
        await _exchange(account)

    assert (wrong.value.code, reused.value.code) == ("invalid_grant", "invalid_grant")


@pytest.mark.security
async def test_a_wrong_app_secret_is_invalid_client() -> None:
    account = DropboxAccount(app_secret="another-secret-value")
    account.issue_code("c0de", _challenge("v" * 64))

    with pytest.raises(DropboxTokenRefused) as refused:
        await _exchange(account)

    assert refused.value.code == "invalid_client"


async def test_an_answer_with_no_refresh_token_is_a_grant_without_one() -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.Response(200, json={"access_token": "sl.x"}))

    grant = await _exchange(account)

    assert grant == Grant(refresh_token=None, account_id=None)


@pytest.mark.security
@pytest.mark.parametrize(
    "body",
    [{"refresh_token": 5}, {"account_id": "not-an-id"}, "not an object"],
)
async def test_an_answer_that_is_not_a_grant_is_refused_without_quoting_it(body: object) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.Response(200, json=body))

    with pytest.raises(ExternalServiceError) as caught:
        await _exchange(account)

    assert caught.value.message == "Dropbox answered the authorization with no usable grant."
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("answer", [throttled(), server_error(), httpx.ConnectError("x")])
async def test_an_exchange_that_cannot_be_answered_is_unavailable(
    answer: httpx.Response | Exception,
) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", answer)

    with pytest.raises(DropboxUnavailable):
        await _exchange(account)


async def test_an_exchange_answered_with_another_status_names_only_the_number() -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", httpx.Response(418, text="teapot"))

    with pytest.raises(ExternalServiceError) as caught:
        await _exchange(account)

    assert caught.value.message == "Dropbox answered HTTP 418 when the authorization was finished."
