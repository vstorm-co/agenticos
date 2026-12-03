"""Linking a Matrix sender by the identity provider's username (#3736).

A homeserver that signs in only through this deployment's own OIDC provider
names each account after the provider's `preferred_username`. Each sign-in
records that username on the user; an unlinked sender `@alice:<server>`, on a
server the operator named in `MATRIX_OIDC_SERVER_NAMES` and the bot's own, is
linked to the member the provider last named `alice`. Everything else - another
server, a bot elsewhere, a password account, a deactivated one - keeps the link
flow.
"""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient

from app.api.deps import get_redis
from app.core import oauth as oauth_module
from app.core.config import settings
from app.core.oauth import sign_in_client
from app.main import app
from app.repositories import user as user_repo
from app.services import channel_link
from app.services.channel_link import ChannelLinkService
from app.services.channels import router as router_module
from app.services.channels.base import IncomingMessage
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.matrix import MatrixAdapter, _Account
from app.services.channels.matrix_protocol import split_user_id
from app.services.channels.router import ChannelMessageRouter
from app.services.user import OAuthAccount, UserService

pytestmark = pytest.mark.anyio

BOT = "bot-1"


def _incoming(sender: str) -> IncomingMessage:
    return IncomingMessage(
        platform="matrix",
        bot_id=BOT,
        platform_user_id=sender,
        platform_chat_id="room",
        chat_type="group",
        text="hello",
    )


@pytest.fixture
def trusts_example(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MATRIX_OIDC_SERVER_NAMES", ["example.org"])


def _adapter(own: str = "@agent:example.org") -> MatrixAdapter:
    adapter = MatrixAdapter(transport=httpx.MockTransport(lambda _: httpx.Response(404)))
    adapter._accounts[BOT] = _Account(user_id=own, display_name="Agent")
    return adapter


class TestTheMatrixId:
    @pytest.mark.parametrize(
        ("user_id", "parts"),
        [
            ("@alice:example.org", ("alice", "example.org")),
            ("@alice:Example.ORG", ("alice", "example.org")),
            ("@a.b-c_d=e/f+g:example.org:8448", ("a.b-c_d=e/f+g", "example.org:8448")),
            ("@Alice:example.org", None),
            ("alice:example.org", None),
            ("@alice", None),
            ("@:example.org", None),
            ("@alice:[::1]", None),
            ("@alice:example.org/x", None),
        ],
    )
    def test_only_a_current_grammar_user_id_splits(
        self, user_id: str, parts: tuple[str, str] | None
    ) -> None:
        assert split_user_id(user_id) == parts


class TestTheMatrixVouch:
    async def test_a_sender_on_the_named_and_own_server_is_vouched_by_localpart(
        self, trusts_example: None
    ) -> None:
        assert await _adapter().vouched_username("tok", _incoming("@alice:example.org")) == "alice"

    async def test_the_setting_is_case_folded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "MATRIX_OIDC_SERVER_NAMES", [" Example.ORG "])
        assert await _adapter().vouched_username("tok", _incoming("@alice:example.org")) == "alice"

    @pytest.mark.security
    async def test_nobody_is_vouched_while_the_setting_is_empty(self) -> None:
        assert await _adapter().vouched_username("tok", _incoming("@alice:example.org")) is None

    @pytest.mark.security
    async def test_a_sender_on_a_server_the_operator_did_not_name_is_not_vouched(
        self, trusts_example: None
    ) -> None:
        assert await _adapter().vouched_username("tok", _incoming("@alice:other.org")) is None

    @pytest.mark.security
    async def test_a_named_server_seen_through_another_homeserver_is_not_vouched(
        self, trusts_example: None
    ) -> None:
        """The bot's homeserver delivers the event; one the operator did not name
        cannot assert who a sender on the named server is."""
        adapter = _adapter(own="@agent:other.org")
        assert await adapter.vouched_username("tok", _incoming("@alice:example.org")) is None

    @pytest.mark.security
    async def test_the_bot_itself_is_never_vouched(self, trusts_example: None) -> None:
        assert await _adapter().vouched_username("tok", _incoming("@agent:example.org")) is None

    @pytest.mark.security
    async def test_a_historical_localpart_is_not_vouched(self, trusts_example: None) -> None:
        assert await _adapter().vouched_username("tok", _incoming("@Alice:example.org")) is None

    async def test_a_worker_that_never_opened_the_stream_asks_whoami(
        self, trusts_example: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        adapter = MatrixAdapter(transport=httpx.MockTransport(lambda _: httpx.Response(404)))
        homeserver = AsyncMock(return_value="https://matrix.example.org")
        account = AsyncMock(return_value=_Account(user_id="@agent:example.org", display_name=None))
        monkeypatch.setattr(adapter, "_homeserver", homeserver)
        monkeypatch.setattr(adapter, "_account", account)

        assert await adapter.vouched_username("tok", _incoming("@alice:example.org")) == "alice"
        assert account.await_args.args == ("https://matrix.example.org", "tok")


class TestLinkingByUsername:
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("user", "linked"),
        [
            (MagicMock(is_active=True, oauth_provider="oidc"), True),
            (MagicMock(is_active=True, oauth_provider=None), False),
            (MagicMock(is_active=True, oauth_provider="google"), False),
            (MagicMock(is_active=False, oauth_provider="oidc"), False),
            (None, False),
        ],
    )
    async def test_only_an_active_account_that_signs_in_through_the_provider_is_linked(
        self, monkeypatch: pytest.MonkeyPatch, user: MagicMock | None, linked: bool
    ) -> None:
        lookup = AsyncMock(return_value=user)
        update, adopted = AsyncMock(), AsyncMock()
        monkeypatch.setattr(channel_link.user_repo, "get_by_oidc_username", lookup)
        monkeypatch.setattr(channel_link.channel_identity_repo, "update", update)
        monkeypatch.setattr(channel_link.message_rating_repo, "adopt_channel_ratings", adopted)

        identity = MagicMock(user_id=None)
        assert (
            await ChannelLinkService(MagicMock()).link_vouched_username(identity, "Alice") is linked
        )
        assert lookup.await_args.args[1] == "alice"
        assert update.await_count == adopted.await_count == int(linked)
        if linked:
            assert update.await_args.kwargs["update_data"] == {"user_id": user.id}


class TestTheRouter:
    def _route(self, monkeypatch: pytest.MonkeyPatch, adapter: Any) -> tuple[AsyncMock, AsyncMock]:
        by_email, by_username = AsyncMock(), AsyncMock()
        monkeypatch.setattr(router_module, "get_adapter", lambda _platform: adapter)
        monkeypatch.setattr(router_module, "unseal_bot_token", lambda _bot: "tok")
        monkeypatch.setattr(ChannelLinkService, "link_vouched", by_email)
        monkeypatch.setattr(ChannelLinkService, "link_vouched_username", by_username)
        return by_email, by_username

    async def _link(self) -> None:
        await ChannelMessageRouter()._link_vouched(
            _incoming("@alice:example.org"), MagicMock(), MagicMock(), MagicMock()
        )

    async def test_an_address_wins_and_the_username_is_not_asked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value="ada@acme.com"),
            vouched_username=AsyncMock(return_value="alice"),
        )
        by_email, by_username = self._route(monkeypatch, adapter)
        await self._link()
        assert by_email.await_args.args[1] == "ada@acme.com"
        by_username.assert_not_awaited()
        adapter.vouched_username.assert_not_awaited()

    async def test_without_an_address_the_username_links(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value=None),
            vouched_username=AsyncMock(return_value="alice"),
        )
        by_email, by_username = self._route(monkeypatch, adapter)
        await self._link()
        by_email.assert_not_awaited()
        assert by_username.await_args.args[1] == "alice"

    @pytest.mark.parametrize(
        "answer",
        [None, httpx.ConnectError("down"), ChannelNotConfigured(message="no homeserver")],
    )
    async def test_no_username_or_a_failed_lookup_leaves_the_link_flow(
        self, monkeypatch: pytest.MonkeyPatch, answer: Any
    ) -> None:
        asked = (
            AsyncMock(side_effect=answer)
            if isinstance(answer, Exception)
            else AsyncMock(return_value=answer)
        )
        adapter = MagicMock(vouched_email=AsyncMock(return_value=None), vouched_username=asked)
        by_email, by_username = self._route(monkeypatch, adapter)
        await self._link()
        by_email.assert_not_awaited()
        by_username.assert_not_awaited()


class TestRecordingTheUsername:
    async def test_a_new_username_is_folded_and_taken_from_whoever_held_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        release, update = AsyncMock(), AsyncMock()
        monkeypatch.setattr(user_repo, "release_oidc_username", release)
        monkeypatch.setattr(user_repo, "update", update)
        user = SimpleNamespace(id=uuid4(), oidc_username=None)

        await UserService(MagicMock()).record_oidc_username(user, "Alice")

        assert release.await_args.args[1] == "alice"
        assert release.await_args.kwargs == {"keep": user.id}
        assert update.await_args.kwargs["update_data"] == {"oidc_username": "alice"}

    @pytest.mark.security
    async def test_a_claim_the_provider_stopped_sending_is_cleared(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A username the provider no longer vouches for must not keep linking."""
        release, update = AsyncMock(), AsyncMock()
        monkeypatch.setattr(user_repo, "release_oidc_username", release)
        monkeypatch.setattr(user_repo, "update", update)

        await UserService(MagicMock()).record_oidc_username(
            SimpleNamespace(id=uuid4(), oidc_username="alice"), None
        )

        release.assert_not_awaited()
        assert update.await_args.kwargs["update_data"] == {"oidc_username": None}

    @pytest.mark.parametrize("claim", [None, "  ", 7])
    async def test_a_blank_or_non_string_claim_is_none(
        self, monkeypatch: pytest.MonkeyPatch, claim: object
    ) -> None:
        update = AsyncMock()
        monkeypatch.setattr(user_repo, "update", update)
        await UserService(MagicMock()).record_oidc_username(
            SimpleNamespace(id=uuid4(), oidc_username="alice"), claim
        )
        assert update.await_args.kwargs["update_data"] == {"oidc_username": None}

    async def test_an_unchanged_username_writes_nothing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        update = AsyncMock()
        monkeypatch.setattr(user_repo, "update", update)
        await UserService(MagicMock()).record_oidc_username(
            SimpleNamespace(id=uuid4(), oidc_username="alice"), "alice"
        )
        update.assert_not_awaited()


class _FakeRedis:
    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    async def set(self, key: str, value: str, ttl: int | None = None, nx: bool = False) -> bool:
        self._store[key] = value
        return True

    async def getdel(self, key: str) -> str | None:
        return self._store.pop(key, None)


_CLAIMS = {
    "sub": "s-1",
    "email": "ada@corp.example",
    "email_verified": True,
    "preferred_username": "Ada",
}


class TestTheSignIn:
    async def _sign_in(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> tuple[httpx.Response, AsyncMock, SimpleNamespace]:
        app.dependency_overrides[get_redis] = _FakeRedis
        monkeypatch.setattr(
            sign_in_client(provider),
            "authorize_access_token",
            AsyncMock(return_value={"userinfo": dict(_CLAIMS)}),
        )
        user = SimpleNamespace(id=uuid4(), is_active=True, credential_version=0, totp_secret=None)
        monkeypatch.setattr(user_repo, "lock_for_authentication", AsyncMock(return_value=user))
        monkeypatch.setattr(
            UserService,
            "get_or_create_oauth_account",
            AsyncMock(return_value=OAuthAccount(user, False)),
        )
        record = AsyncMock()
        monkeypatch.setattr(UserService, "record_oidc_username", record)
        response = await client.get(f"{settings.API_V1_STR}/oauth/{provider}/callback")
        return response, record, user

    async def test_an_oidc_sign_in_records_the_providers_username(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "OIDC_ISSUER", "https://id.corp.example/realms/staff")
        monkeypatch.setattr(settings, "OIDC_CLIENT_ID", "agenticos")
        monkeypatch.setattr(settings, "OIDC_CLIENT_SECRET", "shh")
        monkeypatch.setattr(oauth_module, "_oidc_client", None)

        response, record, user = await self._sign_in(client, monkeypatch, "oidc")

        assert "code" in parse_qs(urlparse(response.headers["location"]).query)
        assert record.await_args.args == (user, "Ada")

    @pytest.mark.security
    async def test_google_never_records_a_username(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only the deployment's own provider names homeserver accounts."""
        response, record, _ = await self._sign_in(client, monkeypatch, "google")

        assert "code" in parse_qs(urlparse(response.headers["location"]).query)
        record.assert_not_awaited()
