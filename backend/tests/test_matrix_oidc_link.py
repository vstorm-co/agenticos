"""Linking a Matrix sender by the identity provider's username (#3736).

A homeserver that signs in only through this deployment's own OIDC provider
names each account after the provider's `preferred_username`. While the operator
maps that homeserver in `MATRIX_OIDC_HOMESERVERS`, each sign-in records the
username, and an unlinked sender `@alice:<server>` reaching a bot whose
homeserver URL is the mapped one is linked to the one member `alice` names.
Everything else - another server, a bot pointed at another homeserver, a
password account, a deactivated one, an account its owner unlinked - keeps the
link flow. How a name binds to one account for good is Postgres's answer, in
`tests/integration/test_oidc_username.py`.
"""

import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.api.deps import get_redis
from app.api.routes.v1._oauth_claims import claims_for
from app.core import oauth as oauth_module
from app.core.config import Settings, settings
from app.core.matrix_ids import is_localpart, split_user_id
from app.core.oauth import sign_in_client, username_claim
from app.main import app
from app.repositories import oidc_username_repo
from app.repositories import user as user_repo
from app.services import channel_link, mfa
from app.services.channel_link import ChannelLinkService
from app.services.channels import prompts as prompts_module
from app.services.channels import router as router_module
from app.services.channels.base import IncomingMessage
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.matrix import MatrixAdapter
from app.services.channels.router import ChannelMessageRouter
from app.services.directory import DirectorySyncService
from app.services.user import OAuthAccount, UserService

pytestmark = pytest.mark.anyio

BOT = "bot-1"
HOMESERVER = "https://matrix.example.org"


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
def maps_example(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MATRIX_OIDC_HOMESERVERS", {"example.org": HOMESERVER})


@pytest.fixture
def account_audit(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    audit = AsyncMock()
    monkeypatch.setattr(channel_link, "record_audit", audit)
    return audit


def _adapter() -> MatrixAdapter:
    return MatrixAdapter(transport=httpx.MockTransport(lambda _: httpx.Response(404)))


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
            ("@alice:192.0.2.1", None),
            ("@alice:192.0.2.1:8448", None),
            ("@alice:example.org\n", None),
            ("@alice:example.org/x", None),
            (f"@{'a' * 250}:example.org", None),
        ],
    )
    def test_only_a_current_grammar_user_id_on_a_host_name_splits(
        self, user_id: str, parts: tuple[str, str] | None
    ) -> None:
        assert split_user_id(user_id) == parts

    @pytest.mark.parametrize(
        ("value", "valid"),
        [
            ("ada", True),
            ("a.b-c_d=e/f+g", True),
            ("Ada", False),
            ("ada lovelace", False),
            ("", False),
            ("a" * 256, False),
            ("ada\x00", False),
        ],
    )
    def test_a_localpart_is_the_current_grammar(self, value: str, valid: bool) -> None:
        assert is_localpart(value) is valid


class TestTheSetting:
    def _settings(
        self, homeservers: dict[str, str], issuer: str = "https://id.example"
    ) -> Settings:
        return Settings(MATRIX_OIDC_HOMESERVERS=homeservers, OIDC_ISSUER=issuer)

    def test_server_names_are_case_folded_and_urls_canonical(self) -> None:
        loaded = self._settings({" Example.ORG ": " https://Matrix.example.org/ "})
        assert loaded.MATRIX_OIDC_HOMESERVERS == {"example.org": "https://matrix.example.org"}

    @pytest.mark.parametrize(
        "homeservers",
        [
            {"https://example.org": HOMESERVER},
            {"@alice:example.org": HOMESERVER},
            {"192.0.2.1": HOMESERVER},
            {"example.org": "matrix.example.org"},
            {"example.org": "ftp://matrix.example.org"},
            {"example.org": "https://user:secret@matrix.example.org"},
            {"example.org": "https://matrix.example.org/?x=1"},
            {"example.org": "https://matrix.example.org/#f"},
        ],
    )
    def test_a_name_or_url_that_could_never_match_is_refused(
        self, homeservers: dict[str, str]
    ) -> None:
        """Refused at start-up with the rules the vouch reads the URL by, rather
        than failing every message from that server once it runs."""
        with pytest.raises(ValidationError, match="MATRIX_OIDC_HOMESERVERS"):
            self._settings(homeservers)

    def test_it_needs_the_provider_the_usernames_come_from(self) -> None:
        with pytest.raises(ValidationError, match="OIDC_ISSUER"):
            self._settings({"example.org": HOMESERVER}, issuer="")


class TestTheMatrixVouch:
    async def test_a_sender_reaching_a_bot_on_the_mapped_homeserver_is_vouched(
        self, maps_example: None
    ) -> None:
        vouched = await _adapter().vouched_username(
            _incoming("@alice:example.org"), api_base_url="https://Matrix.example.org/"
        )
        assert vouched == "alice"

    @pytest.mark.security
    async def test_nobody_is_vouched_while_the_setting_is_empty(self) -> None:
        vouched = await _adapter().vouched_username(
            _incoming("@alice:example.org"), api_base_url=HOMESERVER
        )
        assert vouched is None

    @pytest.mark.security
    async def test_a_sender_on_a_server_the_operator_did_not_map_is_not_vouched(
        self, maps_example: None
    ) -> None:
        vouched = await _adapter().vouched_username(
            _incoming("@alice:other.org"), api_base_url=HOMESERVER
        )
        assert vouched is None

    @pytest.mark.security
    async def test_a_bot_pointed_at_another_homeserver_is_not_believed(
        self, maps_example: None
    ) -> None:
        """Whoever manages a bot chooses its homeserver URL, and that homeserver
        answers `/whoami` and `/sync` however it likes. One that calls itself
        `example.org` vouches for nobody unless it is the mapped one."""
        vouched = await _adapter().vouched_username(
            _incoming("@alice:example.org"), api_base_url="https://matrix.attacker.example"
        )
        assert vouched is None

    @pytest.mark.security
    async def test_a_bot_without_a_homeserver_url_vouches_for_nobody(
        self, maps_example: None
    ) -> None:
        vouched = await _adapter().vouched_username(
            _incoming("@alice:example.org"), api_base_url=None
        )
        assert vouched is None

    @pytest.mark.security
    async def test_a_historical_localpart_is_not_vouched(self, maps_example: None) -> None:
        vouched = await _adapter().vouched_username(
            _incoming("@Alice:example.org"), api_base_url=HOMESERVER
        )
        assert vouched is None

    async def test_the_vouch_asks_the_homeserver_nothing(self, maps_example: None) -> None:
        """No request leaves, so no failure of one can escape the router's catch."""
        asked: list[httpx.Request] = []
        adapter = MatrixAdapter(
            transport=httpx.MockTransport(
                lambda request: asked.append(request) or httpx.Response(500)
            )
        )
        await adapter.vouched_username(_incoming("@alice:example.org"), api_base_url=HOMESERVER)
        assert asked == []


class TestTheUsernameClaim:
    @pytest.mark.parametrize(
        ("claims", "username"),
        [
            ({"preferred_username": "ada"}, "ada"),
            ({"preferred_username": " Ada "}, " Ada "),
            ({"preferred_username": ""}, None),
            ({"preferred_username": 7}, None),
            ({}, None),
            (None, None),
        ],
    )
    def test_the_claim_is_taken_as_sent_and_a_missing_one_says_nothing(
        self, maps_example: None, claims: dict[str, Any] | None, username: str | None
    ) -> None:
        assert username_claim(claims) == username

    def test_nothing_is_read_while_matrix_does_not_link_by_it(self) -> None:
        assert username_claim({"preferred_username": "ada"}) is None


class TestTheClaimsSource:
    _ID_TOKEN = {"sub": "s-1", "email": "ada@corp.example", "email_verified": True}

    async def test_a_username_kept_only_at_userinfo_is_fetched_while_matrix_reads_it(
        self, maps_example: None
    ) -> None:
        client = MagicMock(userinfo=AsyncMock(return_value={"preferred_username": "ada"}))
        claims = await claims_for(client, {"userinfo": dict(self._ID_TOKEN)}, provider="oidc")
        assert claims is not None and claims["preferred_username"] == "ada"

    @pytest.mark.parametrize("groups_claim", ["", "groups"])
    async def test_a_google_sign_in_never_asks_userinfo_for_what_only_oidc_is_read_for(
        self, maps_example: None, monkeypatch: pytest.MonkeyPatch, groups_claim: str
    ) -> None:
        """Google names no homeserver account and no directory group, so neither
        claim is worth a round trip there - nor a failed one worth a refusal."""
        monkeypatch.setattr(settings, "OIDC_GROUPS_CLAIM", groups_claim)
        client = MagicMock(userinfo=AsyncMock(side_effect=httpx.ConnectError("down")))
        claims = await claims_for(client, {"userinfo": dict(self._ID_TOKEN)}, provider="google")
        assert claims == self._ID_TOKEN
        client.userinfo.assert_not_awaited()

    async def test_userinfo_is_not_asked_for_a_username_nobody_reads(self) -> None:
        client = MagicMock(userinfo=AsyncMock())
        assert (
            await claims_for(client, {"userinfo": dict(self._ID_TOKEN)}, provider="oidc")
            == self._ID_TOKEN
        )
        client.userinfo.assert_not_awaited()


class TestLinkingByUsername:
    def _links(
        self, monkeypatch: pytest.MonkeyPatch, user: Any, *, mfa_required: bool = False
    ) -> tuple[AsyncMock, AsyncMock, AsyncMock]:
        monkeypatch.setattr(settings, "OIDC_ISSUER", "https://id.example.org/current")
        lookup = AsyncMock(return_value=user)
        link, adopted = AsyncMock(return_value=True), AsyncMock()
        monkeypatch.setattr(channel_link.oidc_username_repo, "holder", lookup)
        monkeypatch.setattr(channel_link.channel_identity_repo, "link_vouched", link)
        monkeypatch.setattr(channel_link.message_rating_repo, "adopt_channel_ratings", adopted)
        monkeypatch.setattr(
            channel_link, "deployment_requires_mfa", AsyncMock(return_value=mfa_required)
        )
        return lookup, link, adopted

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("user", "linked"),
        [
            (
                SimpleNamespace(
                    id=uuid4(),
                    is_active=True,
                    oauth_provider="oidc",
                    oauth_id="https://id.example.org/current#subject",
                    totp_secret=None,
                ),
                True,
            ),
            (
                SimpleNamespace(
                    id=uuid4(), is_active=True, oauth_provider=None, oauth_id=None, totp_secret=None
                ),
                False,
            ),
            (
                SimpleNamespace(
                    id=uuid4(),
                    is_active=True,
                    oauth_provider="google",
                    oauth_id="subject",
                    totp_secret=None,
                ),
                False,
            ),
            (
                SimpleNamespace(
                    id=uuid4(),
                    is_active=False,
                    oauth_provider="oidc",
                    oauth_id="https://id.example.org/current#subject",
                    totp_secret=None,
                ),
                False,
            ),
            (None, False),
        ],
    )
    async def test_only_an_active_account_that_signs_in_through_the_provider_is_linked(
        self,
        monkeypatch: pytest.MonkeyPatch,
        user: SimpleNamespace | None,
        linked: bool,
        account_audit: AsyncMock,
    ) -> None:
        lookup, link, adopted = self._links(monkeypatch, user)

        identity = MagicMock(user_id=None, id=uuid4(), platform="matrix")
        db = MagicMock()
        assert await ChannelLinkService(db).link_vouched_username(identity, "alice") is linked
        assert lookup.await_args_list[0].kwargs == {"username": "alice"}
        if linked:
            # Locked only on the second read, once a link follows.
            assert lookup.await_args.kwargs == {"username": "alice", "lock": True}
        assert link.await_count == adopted.await_count == int(linked)
        if linked:
            assert user is not None
            assert link.await_args.kwargs == {
                "identity": identity,
                "user_id": user.id,
                "vouched_username": "alice",
            }
            account_audit.assert_awaited_once_with(
                db,
                actor_user_id=user.id,
                action="channel.account_linked",
                target_type="channel_identity",
                target_id=str(identity.id),
                details={"platform": "matrix"},
            )
        else:
            account_audit.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize(
        "oauth_id", ["https://id.example.org/previous#subject", "legacy-subject"]
    )
    async def test_a_username_links_only_to_a_holder_from_the_configured_issuer(
        self, monkeypatch: pytest.MonkeyPatch, oauth_id: str
    ) -> None:
        holder = SimpleNamespace(
            id=uuid4(), oauth_id=oauth_id, oauth_provider="oidc", is_active=True, totp_secret=None
        )
        _, link, _ = self._links(monkeypatch, holder)
        assert not await ChannelLinkService(MagicMock()).link_vouched_username(MagicMock(), "alice")
        link.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("totp_secret", "mfa_required", "acr_values"),
        [("sealed", False, ""), (None, True, ""), (None, False, "mfa")],
    )
    async def test_an_account_with_a_second_factor_to_prove_is_left_to_the_link_flow(
        self,
        monkeypatch: pytest.MonkeyPatch,
        totp_secret: str | None,
        mfa_required: bool,
        acr_values: str,
    ) -> None:
        """The manual link is confirmed from a session that passed the factor; the
        homeserver's sign-in never showed it to AgenticOS."""
        monkeypatch.setattr(settings, "OIDC_REQUIRED_ACR_VALUES", acr_values)
        user = SimpleNamespace(
            id=uuid4(),
            is_active=True,
            oauth_provider="oidc",
            oauth_id="https://id.example.org/current#subject",
            totp_secret=totp_secret,
        )
        _, link, _ = self._links(monkeypatch, user, mfa_required=mfa_required)

        identity = MagicMock(user_id=None)
        assert (
            await ChannelLinkService(MagicMock()).link_vouched_username(identity, "alice") is False
        )
        link.assert_not_awaited()

    @pytest.mark.security
    async def test_a_name_contested_between_the_two_reads_links_nobody(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The second read, under the lock, must still find the same holder."""
        user = SimpleNamespace(
            id=uuid4(),
            is_active=True,
            oauth_provider="oidc",
            oauth_id="https://id.example.org/current#subject",
            totp_secret=None,
        )
        lookup, link, _ = self._links(monkeypatch, user)
        lookup.side_effect = [user, None]

        identity = MagicMock(user_id=None)
        assert (
            await ChannelLinkService(MagicMock()).link_vouched_username(identity, "alice") is False
        )
        link.assert_not_awaited()

    async def test_a_sender_another_message_linked_first_is_not_linked_again(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user = SimpleNamespace(
            id=uuid4(),
            is_active=True,
            oauth_provider="oidc",
            oauth_id="https://id.example.org/current#subject",
            totp_secret=None,
        )
        _, link, adopted = self._links(monkeypatch, user)
        link.return_value = False

        identity = MagicMock(user_id=None)
        assert (
            await ChannelLinkService(MagicMock()).link_vouched_username(identity, "alice") is False
        )
        adopted.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("server_url", "everywhere"),
        [(HOMESERVER, True), ("https://matrix.attacker.example", False)],
    )
    async def test_unlinking_declines_the_vouch(
        self,
        monkeypatch: pytest.MonkeyPatch,
        maps_example: None,
        server_url: str,
        everywhere: bool,
        account_audit: AsyncMock,
    ) -> None:
        """Only an unlink made on the mapped homeserver holds under the account's
        other homeserver URLs: any other homeserver can forge the user id."""
        identity = SimpleNamespace(
            id=uuid4(),
            platform="matrix",
            platform_user_id="@alice:example.org",
            server_url=server_url,
        )
        update = AsyncMock()
        monkeypatch.setattr(channel_link.channel_identity_repo, "update", update)
        monkeypatch.setattr(ChannelLinkService, "linked", AsyncMock(return_value=[identity]))

        db, user_id = MagicMock(), uuid4()
        assert await ChannelLinkService(db).unlink(user_id, identity.id) is True
        assert update.await_args.kwargs["update_data"] == {
            "user_id": None,
            "vouch_declined": True,
            "vouch_declined_everywhere": everywhere,
        }
        account_audit.assert_awaited_once_with(
            db,
            actor_user_id=user_id,
            action="channel.account_unlinked",
            target_type="channel_identity",
            target_id=str(identity.id),
            details={"platform": "matrix"},
        )


class TestTheRouter:
    def _route(
        self, monkeypatch: pytest.MonkeyPatch, adapter: Any, *, declined_elsewhere: bool = False
    ) -> tuple[AsyncMock, AsyncMock]:
        by_email = AsyncMock(return_value=True)
        by_username = AsyncMock(return_value=True)
        monkeypatch.setattr(
            router_module.channel_identity_repo,
            "declined_everywhere",
            AsyncMock(return_value=declined_elsewhere),
        )
        monkeypatch.setattr(ChannelLinkService, "vouching_allowed", AsyncMock(return_value=True))
        monkeypatch.setattr(
            mfa.organization_repo,
            "get_by_id",
            AsyncMock(return_value=SimpleNamespace(require_mfa=False)),
        )
        monkeypatch.setattr(router_module, "get_adapter", lambda _platform: adapter)
        monkeypatch.setattr(router_module, "unseal_bot_token", lambda _bot: "tok")
        monkeypatch.setattr(ChannelLinkService, "link_vouched", by_email)
        monkeypatch.setattr(ChannelLinkService, "link_vouched_username", by_username)
        return by_email, by_username

    async def _link(self, bot: Any | None = None) -> None:
        await ChannelMessageRouter()._link_vouched(
            _incoming("@alice:example.org"),
            bot or MagicMock(api_base_url=HOMESERVER),
            MagicMock(),
            MagicMock(id=uuid4(), user_id=uuid4()),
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

    async def test_without_an_address_the_username_links_against_the_bots_own_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value=None),
            vouched_username=AsyncMock(return_value="alice"),
        )
        by_email, by_username = self._route(monkeypatch, adapter)
        await self._link(MagicMock(api_base_url="https://matrix.example.org"))
        by_email.assert_not_awaited()
        assert by_username.await_args.args[1] == "alice"
        assert adapter.vouched_username.await_args.kwargs == {
            "api_base_url": "https://matrix.example.org"
        }

    @pytest.mark.security
    async def test_an_organization_requiring_mfa_never_auto_links_a_matrix_username(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value=None),
            vouched_username=AsyncMock(return_value="alice"),
        )
        by_email, by_username = self._route(monkeypatch, adapter)
        organization = AsyncMock(return_value=SimpleNamespace(require_mfa=True))
        monkeypatch.setattr(mfa.organization_repo, "get_by_id", organization)
        bot = MagicMock(api_base_url=HOMESERVER, organization_id=uuid4())

        await self._link(bot)

        organization.assert_awaited_once()
        assert organization.await_args.args[1] == bot.organization_id
        by_email.assert_not_awaited()
        by_username.assert_not_awaited()

    @pytest.mark.security
    async def test_an_existing_username_vouch_cannot_run_commands_or_start_a_turn_in_an_mfa_org(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.services.channels import observation

        router = ChannelMessageRouter()
        incoming = _incoming("@alice:example.org")
        incoming.bot_id = str(uuid4())
        incoming.text = "/new"
        incoming.addressed = True
        bot = MagicMock(platform="matrix", is_active=True, organization_id=uuid4())
        identity = MagicMock(platform="matrix", vouched_username="alice", user_id=uuid4())
        monkeypatch.setattr(
            mfa.organization_repo,
            "get_by_id",
            AsyncMock(return_value=SimpleNamespace(require_mfa=True)),
        )
        monkeypatch.setattr(
            router_module.channel_bot_repo, "get_for_inbound", AsyncMock(return_value=bot)
        )
        monkeypatch.setattr(observation, "observe", AsyncMock())
        monkeypatch.setattr(router, "_check_access", MagicMock())
        monkeypatch.setattr(router, "_resolve_identity", AsyncMock(return_value=identity))
        monkeypatch.setattr(router, "_admits_unlinked", MagicMock(return_value=True))
        monkeypatch.setattr(router, "_check_rate_limit", AsyncMock())
        command = AsyncMock()
        create_session = AsyncMock()
        reply = AsyncMock()
        monkeypatch.setattr(router, "_handle_command", command)
        monkeypatch.setattr(router, "_resolve_session", create_session)
        monkeypatch.setattr(router, "_refuse_if_named", reply)
        monkeypatch.setattr(router, "_invite_to_link", AsyncMock(return_value="Link your account."))

        await router._route_inner(incoming, MagicMock())

        reply.assert_awaited_once_with(bot, incoming, "Link your account.")
        command.assert_not_awaited()
        create_session.assert_not_awaited()

    @pytest.mark.security
    async def test_an_existing_username_vouch_cannot_continue_a_run_in_an_mfa_org(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        router = ChannelMessageRouter()
        incoming = _incoming("@alice:example.org")
        incoming.bot_id = str(uuid4())
        bot = MagicMock(
            platform="matrix", is_active=True, organization_id=uuid4(), api_base_url=HOMESERVER
        )
        run = MagicMock(
            organization_id=bot.organization_id,
            surface="matrix",
            channel_identity_id=uuid4(),
            conversation_id=uuid4(),
        )
        session = MagicMock(
            is_active=True, conversation_id=run.conversation_id, chat_type=incoming.chat_type
        )
        identity = MagicMock(
            platform="matrix",
            platform_user_id=incoming.platform_user_id,
            server_url=HOMESERVER,
            vouched_username="alice",
            user_id=uuid4(),
        )
        monkeypatch.setattr(
            mfa.organization_repo,
            "get_by_id",
            AsyncMock(return_value=SimpleNamespace(require_mfa=True)),
        )
        monkeypatch.setattr(
            router_module.channel_bot_repo, "get_for_org", AsyncMock(return_value=bot)
        )
        monkeypatch.setattr(
            router_module.channel_session_repo,
            "get_by_bot_and_chat",
            AsyncMock(return_value=session),
        )
        monkeypatch.setattr(
            router_module.channel_identity_repo, "get_by_id", AsyncMock(return_value=identity)
        )
        exposure = AsyncMock()
        monkeypatch.setattr(router_module.agent_exposure_repo, "get_for_bot", exposure)

        assert await router._standing(MagicMock(), run, incoming, strict=True) == "mfa_required"
        exposure.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("username", "mfa_required", "allowed"),
        [
            ("alice", True, False),
            ("alice", False, True),
            (None, True, True),
        ],
    )
    async def test_prompt_actor_admission_distinguishes_a_manual_link_from_a_vouch(
        self,
        monkeypatch: pytest.MonkeyPatch,
        username: str | None,
        mfa_required: bool,
        allowed: bool,
    ) -> None:
        db = MagicMock()
        bot = MagicMock(platform="matrix", organization_id=uuid4(), api_base_url=HOMESERVER)
        identity = MagicMock(
            platform="matrix", vouched_username=username, user_id=uuid4(), id=uuid4()
        )
        monkeypatch.setattr(
            mfa.organization_repo,
            "get_by_id",
            AsyncMock(return_value=SimpleNamespace(require_mfa=mfa_required)),
        )
        monkeypatch.setattr(
            prompts_module.channel_identity_repo,
            "get_by_platform_user",
            AsyncMock(return_value=identity),
        )
        from app.services.authz import principals as principal_mod

        membership = AsyncMock(return_value=SimpleNamespace(role="viewer"))
        monkeypatch.setattr(principal_mod.member_repo, "get_active", membership)
        monkeypatch.setattr(
            principal_mod.user_repo,
            "get_by_id",
            AsyncMock(return_value=SimpleNamespace(is_active=True, is_app_admin=False)),
        )

        actor = await prompts_module.linked_member(db, bot, "matrix", "@alice:example.org")

        assert (actor is not None) is allowed
        if allowed:
            assert actor is not None
            assert actor.user_id == identity.user_id
        else:
            membership.assert_not_awaited()

    async def test_a_link_made_by_a_vouch_is_logged(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value=None),
            vouched_username=AsyncMock(return_value="alice"),
        )
        self._route(monkeypatch, adapter)
        with caplog.at_level(logging.INFO, logger=router_module.logger.name):
            await self._link()
        (record,) = [r for r in caplog.records if r.message == "channel_identity_vouched"]
        assert record.by == "username"
        assert {"bot_id", "organization_id", "identity_id", "user_id"} <= vars(record).keys()

    @pytest.mark.security
    async def test_where_a_second_factor_is_required_the_platform_is_not_asked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The vouch could only be refused, so the platform lookup - on Teams an
        HTTP request per message - is not made at all."""
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value="ada@acme.com"),
            vouched_username=AsyncMock(return_value="alice"),
        )
        by_email, by_username = self._route(monkeypatch, adapter)
        monkeypatch.setattr(ChannelLinkService, "vouching_allowed", AsyncMock(return_value=False))
        await self._link()
        adapter.vouched_email.assert_not_awaited()
        by_email.assert_not_awaited()
        by_username.assert_not_awaited()

    @pytest.mark.security
    async def test_an_account_unlinked_under_another_homeserver_url_is_not_vouched(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A bot moved to a new homeserver URL starts a fresh identity row; the
        owner's unlink made under the old one still holds."""
        adapter = MagicMock(
            vouched_email=AsyncMock(return_value=None),
            vouched_username=AsyncMock(return_value="alice"),
        )
        by_email, by_username = self._route(monkeypatch, adapter, declined_elsewhere=True)
        await self._link()
        by_email.assert_not_awaited()
        by_username.assert_not_awaited()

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

    @pytest.mark.security
    @pytest.mark.parametrize(("declined", "asked"), [(True, 0), (False, 1)])
    async def test_an_account_its_owner_unlinked_is_not_vouched_again(
        self, monkeypatch: pytest.MonkeyPatch, declined: bool, asked: int
    ) -> None:
        """`/unlink`, unlinking in the account settings and revoking everything
        mark the identity declined; the next message must not undo them."""
        identity = MagicMock(user_id=None, vouch_declined=declined)
        monkeypatch.setattr(
            router_module.channel_identity_repo, "get_or_create", AsyncMock(return_value=identity)
        )
        vouched = AsyncMock()
        monkeypatch.setattr(ChannelMessageRouter, "_link_vouched", vouched)

        bot = MagicMock(platform="matrix", api_base_url=HOMESERVER)
        await ChannelMessageRouter()._resolve_identity(
            _incoming("@alice:example.org"), bot, MagicMock()
        )

        assert vouched.await_count == asked


class TestRecordingTheUsername:
    @pytest.mark.security
    @pytest.mark.parametrize("sent", ["a" * 256, "Ada", " ada", "ada\n", "\u212aate"])
    async def test_a_name_that_is_not_a_localpart_as_sent_is_no_name(
        self, monkeypatch: pytest.MonkeyPatch, sent: str
    ) -> None:
        """Not folded into one: the homeserver refuses `Ada` rather than making
        it `@ada`, and the Kelvin sign lower-cases to an ASCII `k`."""
        retire, claim = AsyncMock(), AsyncMock()
        monkeypatch.setattr(oidc_username_repo, "retire_others", retire)
        monkeypatch.setattr(oidc_username_repo, "claim", claim)

        await UserService(MagicMock()).record_oidc_username(SimpleNamespace(id=uuid4()), sent)

        assert retire.await_args.kwargs["keep"] is None
        claim.assert_not_awaited()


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
    "groups": ["Finance"],
}


@pytest.fixture
def oidc_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "OIDC_ISSUER", "https://id.corp.example/realms/staff")
    monkeypatch.setattr(settings, "OIDC_CLIENT_ID", "agenticos")
    monkeypatch.setattr(settings, "OIDC_CLIENT_SECRET", "shh")
    monkeypatch.setattr(oauth_module, "_oidc_client", None)


class TestTheSignIn:
    async def _sign_in(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> tuple[httpx.Response, AsyncMock, SimpleNamespace, list[str]]:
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
        order: list[str] = []
        record = AsyncMock(side_effect=lambda *_: order.append("username"))
        monkeypatch.setattr(UserService, "record_oidc_username", record)
        monkeypatch.setattr(DirectorySyncService, "admits", AsyncMock(return_value=True))
        monkeypatch.setattr(
            DirectorySyncService,
            "apply",
            AsyncMock(side_effect=lambda *_, **__: order.append("groups")),
        )
        response = await client.get(f"{settings.API_V1_STR}/oauth/{provider}/callback")
        return response, record, user, order

    async def test_an_oidc_sign_in_records_the_username_before_the_group_sync(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, oidc_configured: None
    ) -> None:
        """The group sync audits, taking the organization's audit chain; nothing
        may lock this person's rows after it (#1763)."""
        monkeypatch.setattr(settings, "MATRIX_OIDC_HOMESERVERS", {"example.org": HOMESERVER})
        monkeypatch.setattr(settings, "OIDC_GROUPS_CLAIM", "groups")

        response, record, user, order = await self._sign_in(client, monkeypatch, "oidc")

        assert "code" in parse_qs(urlparse(response.headers["location"]).query)
        assert record.await_args.args == (user, "Ada")
        assert order == ["username", "groups"]

    async def test_nothing_is_recorded_while_matrix_does_not_link_by_username(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, oidc_configured: None
    ) -> None:
        response, record, _, _ = await self._sign_in(client, monkeypatch, "oidc")

        assert "code" in parse_qs(urlparse(response.headers["location"]).query)
        record.assert_not_awaited()

    @pytest.mark.security
    async def test_google_never_records_a_username(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only the deployment's own provider names homeserver accounts."""
        monkeypatch.setattr(settings, "MATRIX_OIDC_HOMESERVERS", {"example.org": HOMESERVER})
        response, record, _, _ = await self._sign_in(client, monkeypatch, "google")

        assert "code" in parse_qs(urlparse(response.headers["location"]).query)
        record.assert_not_awaited()
