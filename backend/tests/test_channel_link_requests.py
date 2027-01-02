"""Connecting a chat account to the person behind it (#10).

Nothing in the repository ever wrote `channel_identities.link_code`, so `/link`
answered "invalid or expired" to every code that was never generated, every
identity kept `user_id = NULL`, and every channel refused every message with
"Link your account first". No channel answered anything - and it was silent,
because a command that always fails reads as a command somebody typed wrong.

What replaced it runs the other way round: the bot mints a request for the chat
account in front of it and answers with a URL, and whoever opens it confirms
while already signed in. A code typed from one screen into another was the first
attempt, and it died on contact with Mattermost, which parses a leading `/`
itself and never delivered the command carrying it.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AuthorizationError, BadRequestError
from app.schemas.channel_bot import LinkedPlace
from app.services import impersonation as impersonation_service
from app.services.channel_link import REQUEST_TTL, ChannelLinkService
from app.services.channels.base import IncomingMessage
from app.services.channels.router import ChannelMessageRouter, _as_command
from app.services.impersonation import ActiveImpersonation


@pytest.fixture(autouse=True)
def _rebuilt_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Principal rebuilds load the user row; unit tests mock the session."""
    monkeypatch.setattr(
        "app.services.authz.principals.user_repo.get_by_id",
        AsyncMock(
            return_value=SimpleNamespace(
                id=__import__("uuid").uuid4(),
                is_active=True,
                is_app_admin=False,
                email="member@example.com",
            )
        ),
    )


pytestmark = pytest.mark.anyio


def _incoming(chat_type: str = "private") -> IncomingMessage:
    return IncomingMessage(
        platform="mattermost",
        bot_id=str(uuid.uuid4()),
        platform_user_id="u-1",
        platform_chat_id="c-1",
        chat_type=chat_type,
        text="hej",
        raw={},
        platform_username="kacper.wlodarczyk",
        platform_display_name="Kacper",
    )


@pytest.fixture(autouse=True)
def _no_trail(monkeypatch: pytest.MonkeyPatch) -> None:
    """A link and an unlink are audited in the session's transaction, which `_db` has not."""
    monkeypatch.setattr("app.services.channel_link.record_audit", AsyncMock())


def _db() -> MagicMock:
    """A session stand-in whose savepoint is a no-op async context manager."""
    db = MagicMock()
    savepoint = MagicMock()
    savepoint.__aenter__ = AsyncMock(return_value=savepoint)
    savepoint.__aexit__ = AsyncMock(return_value=False)
    db.begin_nested = MagicMock(return_value=savepoint)
    return db


def _request(**overrides) -> MagicMock:
    request = MagicMock()
    request.id = uuid.uuid4()
    request.token = "tok"
    request.platform = "mattermost"
    request.platform_user_id = "u-1"
    request.platform_username = "kacper.wlodarczyk"
    request.platform_display_name = "Kacper"
    request.confirmed_user_id = None
    request.confirm_code = None
    for key, value in overrides.items():
        setattr(request, key, value)
    return request


class TestRequesting:
    async def test_the_url_carries_the_token_and_points_at_the_dashboard(self):
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(return_value=_request(token="abc123")),
            ),
        ):
            url = await ChannelLinkService(_db()).request(_incoming())

        assert url.endswith("/link/abc123")
        assert url.startswith("http")

    async def test_the_chat_account_is_recorded_so_the_page_can_name_it(self):
        """A page that says only "connect your account" asks somebody to trust a
        URL that arrived in a chat."""
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(return_value=_request()),
            ) as create,
        ):
            await ChannelLinkService(_db()).request(_incoming())

        assert create.call_args.kwargs["platform_user_id"] == "u-1"
        assert create.call_args.kwargs["platform_username"] == "kacper.wlodarczyk"

    async def test_asking_again_retires_the_url_that_scrolled_away(self):
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ) as clear,
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(return_value=_request()),
            ),
        ):
            await ChannelLinkService(_db()).request(_incoming())

        assert clear.call_args.kwargs["platform_user_id"] == "u-1"

    async def test_the_token_is_long_enough_not_to_be_guessed(self):
        """It is the whole of the authorisation: whoever opens the URL claims
        that chat account."""
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(return_value=_request()),
            ) as create,
        ):
            await ChannelLinkService(_db()).request(_incoming())

        assert len(create.call_args.kwargs["token"]) >= 32

    async def test_it_expires_in_minutes_rather_than_days(self):
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(return_value=_request()),
            ) as create,
        ):
            await ChannelLinkService(_db()).request(_incoming())

        expires_at = create.call_args.kwargs["expires_at"]
        assert timedelta(0) < expires_at - datetime.now(UTC) <= REQUEST_TTL
        assert timedelta(hours=1) >= REQUEST_TTL

    async def test_a_racing_first_message_answers_with_the_request_that_won(self):
        """Two first messages from one account both delete and both insert; the
        loser hits the unique constraint. It must re-read the survivor and
        answer with a URL, not bubble a 500 that leaves the bot silent."""
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(side_effect=IntegrityError("insert", {}, Exception("conflict"))),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.get_for_identity",
                new=AsyncMock(return_value=_request(token="winner")),
            ),
        ):
            url = await ChannelLinkService(_db()).request(_incoming())

        assert url.endswith("/link/winner")

    async def test_a_conflict_with_no_survivor_propagates(self):
        """If the constraint fired but nothing is there to re-read, the error is
        real and must not be swallowed into a bogus URL."""
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_for_identity",
                new=AsyncMock(),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.create",
                new=AsyncMock(side_effect=IntegrityError("insert", {}, Exception("conflict"))),
            ),
            patch(
                "app.services.channel_link.channel_link_request_repo.get_for_identity",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(IntegrityError),
        ):
            await ChannelLinkService(_db()).request(_incoming())


class TestConfirming:
    async def _confirm(
        self, found: MagicMock | None, resolved: MagicMock | None, *, claimed: bool = True
    ) -> object:
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.get_valid",
                new=AsyncMock(return_value=found),
            ),
            patch(
                "app.services.channel_link.channel_identity_repo.get_or_create",
                new=AsyncMock(return_value=resolved),
            ) as resolved_call,
            patch(
                "app.services.channel_link.channel_identity_repo.update", new=AsyncMock()
            ) as updated,
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_by_id",
                new=AsyncMock(return_value=claimed),
            ) as spent,
            patch(
                "app.services.channel_link.message_rating_repo.adopt_channel_ratings",
                new=AsyncMock(),
            ) as adopted,
        ):
            result = await ChannelLinkService(MagicMock()).confirm("tok", self.user_id)
            if result is not None:
                assert resolved is not None
                adopted.assert_awaited_once_with(ANY, identity_id=resolved.id, user_id=self.user_id)
        self.resolved, self.updated, self.spent = resolved_call, updated, spent
        return result

    def setup_method(self) -> None:
        self.user_id = uuid.uuid4()

    async def test_confirm_resolves_through_the_upsert_not_get_then_create(self):
        """The whole of #1113: the identity is resolved with the same SELECT-first
        `get_or_create` the router uses, so a confirm racing an inbound message
        cannot collide on the identity's unique key and 500."""
        await self._confirm(_request(), MagicMock(user_id=None))
        self.resolved.assert_awaited_once()

    async def test_a_chat_account_linked_to_no_one_gains_its_person(self):
        """The row the upsert returns carries no user_id - a fresh insert the
        router won, or a never-linked one - so linking it is an explicit update."""
        assert await self._confirm(_request(), MagicMock(user_id=None)) is not None
        assert self.updated.call_args.kwargs["update_data"] == {
            "user_id": self.user_id,
            "vouch_declined": False,
            "vouch_declined_everywhere": False,
        }

    async def test_the_row_the_confirm_itself_inserted_is_not_rewritten(self):
        """On the miss, `get_or_create` inserts already carrying this user_id, so
        there is nothing left to update."""
        assert (
            await self._confirm(
                _request(),
                MagicMock(user_id=self.user_id, vouch_declined=False, vouched_username=None),
            )
            is not None
        )
        assert self.resolved.call_args.kwargs["user_id"] == self.user_id
        assert self.updated.call_count == 0

    async def test_linking_it_themselves_lets_a_vouch_follow_the_account_again(self):
        """A person who unlinked an account declined the platform's vouch (#3736);
        linking it again through the link flow is their consent back."""
        declined = MagicMock(user_id=self.user_id, vouch_declined=True)
        assert await self._confirm(_request(), declined) is not None
        assert self.updated.call_args.kwargs["update_data"] == {
            "user_id": self.user_id,
            "vouch_declined": False,
            "vouch_declined_everywhere": False,
        }

    @pytest.mark.security
    async def test_confirming_a_vouched_link_makes_it_the_persons_own(self):
        """Confirmed by the person, the link no longer rests on a username, so a
        second account presenting that name later must not undo it (#3736)."""
        vouched = MagicMock(user_id=self.user_id, vouch_declined=False, vouched_username="ada")
        assert await self._confirm(_request(), vouched) is not None
        assert self.updated.call_args.kwargs["update_data"] == {
            "user_id": self.user_id,
            "vouch_declined": False,
            "vouch_declined_everywhere": False,
        }

    async def test_a_link_is_spent_once(self):
        await self._confirm(_request(), MagicMock(user_id=None))
        assert self.spent.call_count == 1

    async def test_a_token_that_does_not_resolve_links_nothing(self):
        """Unknown and expired answer the same way: the difference is not
        something the person clicking can act on differently."""
        assert await self._confirm(None, MagicMock()) is None
        assert self.resolved.call_count == 0
        assert self.updated.call_count == 0
        assert self.spent.call_count == 0

    async def test_a_second_confirm_of_the_same_token_links_nothing(self):
        """The token is single-use: a confirm whose claim of the request loses the
        race - its DELETE removes no row - must not go on to relink the identity
        and overwrite the winner's link (#1132)."""
        assert await self._confirm(_request(), MagicMock(user_id=None), claimed=False) is None
        assert self.resolved.call_count == 0
        assert self.updated.call_count == 0

    async def test_confirm_is_refused_under_an_impersonation(self):
        """An administrator acting as B must not attach their own chat account to
        B's. Refused before the request is even read, so the token is neither read
        nor spent and nothing is linked (#1438)."""
        with (
            patch(
                "app.services.channel_link.channel_link_request_repo.get_valid",
                new=AsyncMock(),
            ) as read,
            patch(
                "app.services.channel_link.channel_link_request_repo.delete_by_id",
                new=AsyncMock(),
            ) as spent,
        ):
            active = impersonation_service._active.set(
                ActiveImpersonation(
                    session_id=uuid.uuid4(),
                    user_id=uuid.uuid4(),
                    impersonator_id=uuid.uuid4(),
                    expires_at=datetime(2099, 1, 1, tzinfo=UTC),
                )
            )
            try:
                with pytest.raises(AuthorizationError):
                    await ChannelLinkService(MagicMock()).confirm("tok", self.user_id)
            finally:
                impersonation_service._active.reset(active)
        read.assert_not_awaited()
        spent.assert_not_awaited()


class TestWhatTheBotSaysToAStranger:
    async def test_a_direct_message_gets_the_link(self):
        with patch.object(
            ChannelLinkService, "request", new=AsyncMock(return_value="https://app.test/link/abc")
        ):
            reply = await ChannelMessageRouter()._invite_to_link(_incoming(), MagicMock())

        assert "https://app.test/link/abc" in reply

    async def test_a_channel_gets_the_instruction_and_no_link(self):
        """The URL is a bearer credential and a channel is a room full of people.

        Sending it there would let anybody who reads the channel claim the
        sender's chat account.
        """
        with patch.object(
            ChannelLinkService, "request", new=AsyncMock(return_value="https://app.test/link/abc")
        ) as minted:
            reply = await ChannelMessageRouter()._invite_to_link(_incoming("group"), MagicMock())

        assert "https://app.test/link/abc" not in reply
        assert "direct message" in reply.lower()
        assert minted.call_count == 0, "nothing should be minted for a room it cannot be sent to"


class TestWhoIsAskedToLinkAtAll:
    """A room stopped asking (#639).

    The instruction above is what a channel used to get *instead of* an answer,
    for every sender who had never linked - which made a channel a dead end,
    since the refusal cannot carry the link and nothing in the channel could
    change that. It is now reached only by a bot whose policy asks for a link.
    """

    @staticmethod
    def _bot(**policy) -> MagicMock:
        return MagicMock(platform="whatsapp", access_policy=policy or {})

    def test_a_direct_message_is_still_a_conversation_with_a_person(self):
        assert ChannelMessageRouter()._admits_unlinked(_incoming(), self._bot()) is False

    def test_a_channel_answers_somebody_who_never_linked(self):
        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), self._bot()) is True

    def test_a_supergroup_is_a_room_like_any_other(self):
        """Telegram's own name for a large group, and it arrives verbatim."""
        assert ChannelMessageRouter()._admits_unlinked(_incoming("supergroup"), self._bot()) is True

    def test_require_link_is_the_way_back_to_refusing(self):
        bot = self._bot(mode="open", require_link=True)

        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False

    def test_require_link_is_read_from_a_policy_stored_as_a_string(self):
        """SQLite keeps `access_policy` as JSON text, so a setting that decides a
        refusal must not depend on which database answered."""
        bot = MagicMock(access_policy='{"mode":"open","require_link":true}')

        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False

    def test_a_policy_that_says_nothing_admits_the_room(self):
        """The default is the answer here, and the default is `false`."""
        bot = self._bot(mode="open")

        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is True

    def test_jwt_linked_mode_requires_a_link_even_without_require_link(self):
        """A mode named for a linked account is a request for one. It used to
        decide nothing on its own - `mode="jwt_linked", require_link=False` admitted
        a room exactly as `open` did, a gate that read as applied and was inert."""
        bot = self._bot(mode="jwt_linked")

        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False
        assert ChannelMessageRouter()._admits_unlinked(_incoming(), bot) is False

    def test_jwt_linked_is_read_from_a_policy_stored_as_a_string(self):
        bot = MagicMock(access_policy='{"mode":"jwt_linked","require_link":false}')

        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False

    def test_a_direct_message_is_answered_when_the_line_is_public(self):
        bot = self._bot(mode="open", answer_unlinked_direct=True)

        assert ChannelMessageRouter()._admits_unlinked(_incoming(), bot) is True

    @pytest.mark.security
    def test_jwt_linked_wins_over_a_public_line(self):
        bot = self._bot(mode="jwt_linked", answer_unlinked_direct=True)

        assert ChannelMessageRouter()._admits_unlinked(_incoming(), bot) is False
        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False

    @pytest.mark.security
    def test_require_link_wins_over_a_public_line(self):
        bot = self._bot(mode="open", require_link=True, answer_unlinked_direct=True)

        assert ChannelMessageRouter()._admits_unlinked(_incoming(), bot) is False
        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False

    def test_a_policy_stored_before_the_switch_refuses(self):
        bot = self._bot(mode="open", require_link=False)

        assert ChannelMessageRouter()._admits_unlinked(_incoming(), bot) is False

    def test_the_switch_is_read_from_a_policy_stored_as_a_string(self):
        on = MagicMock(
            platform="whatsapp", access_policy='{"mode":"open","answer_unlinked_direct":true}'
        )
        linked = MagicMock(
            platform="whatsapp",
            access_policy='{"mode":"open","require_link":true,"answer_unlinked_direct":true}',
        )

        assert ChannelMessageRouter()._admits_unlinked(_incoming(), on) is True
        assert ChannelMessageRouter()._admits_unlinked(_incoming(), linked) is False

    @pytest.mark.security
    def test_a_room_does_not_answer_as_the_agent(self):
        """The switch is about a private chat. A room keeps admitting its unlinked
        senders under the binding, whatever the switch says."""
        on = self._bot(mode="open", answer_unlinked_direct=True)
        off = self._bot(mode="open")

        assert ChannelMessageRouter()._answers_as_agent(_incoming("group"), on) is False
        assert ChannelMessageRouter()._answers_as_agent(_incoming("supergroup"), on) is False
        assert ChannelMessageRouter()._answers_as_agent(_incoming(), on) is True
        assert ChannelMessageRouter()._answers_as_agent(_incoming(), off) is False

    @pytest.mark.security
    def test_a_room_is_admitted_whether_the_switch_is_on_or_off(self):
        for bot in (
            self._bot(mode="open", answer_unlinked_direct=True),
            self._bot(mode="open"),
        ):
            assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is True

    async def test_identity_resolution_no_longer_refuses_on_its_own(self):
        """The refusal belonged in one place. A second one here, reached only when
        both switches were set, answered a bare sentence where the invite path
        answers with the link in a direct message."""
        with (
            patch(
                "app.services.channels.router.channel_identity_repo.get_or_create",
                new=AsyncMock(return_value=MagicMock(user_id=None, vouch_declined=False)),
            ),
            patch.object(ChannelMessageRouter, "_link_vouched", new=AsyncMock()) as vouched,
        ):
            identity = await ChannelMessageRouter()._resolve_identity(
                _incoming(), self._bot(mode="jwt_linked", require_link=True), MagicMock()
            )

        assert identity.user_id is None
        vouched.assert_awaited_once()

    def test_jwt_linked_with_both_switches_is_refused_at_the_admission_gate(self):
        """The refusal `_resolve_identity` used to carry was reachable only with
        both switches set. Removing it must not have been the only barrier for
        that combination: the admission gate refuses it too, in a room and in a
        direct message, so the invite path is what answers and nothing runs."""
        bot = self._bot(mode="jwt_linked", require_link=True)

        assert ChannelMessageRouter()._admits_unlinked(_incoming("group"), bot) is False
        assert ChannelMessageRouter()._admits_unlinked(_incoming(), bot) is False


class TestWhereTheInvitationIsPosted:
    """A room message that names a colleague passes the overheard gate on its
    handle - `@ada` is a handle as far as the pattern knows - and the bot must
    keep the link invitation to itself there. Sent unconditionally, a
    `jwt_linked` bot interrupted two people talking to each other with "send me
    a direct message". The invitation takes the same addressed-only rule every
    other refusal takes."""

    @staticmethod
    def _incoming(*, addressed: bool | None) -> IncomingMessage:
        message = _incoming("group")
        message.text = "@ada could you look at this?"
        message.addressed = addressed
        return message

    async def _routed(self, incoming: IncomingMessage) -> AsyncMock:
        router = ChannelMessageRouter()
        bot = MagicMock(is_active=True, access_policy={"mode": "jwt_linked"})
        sent = AsyncMock()
        with (
            patch(
                "app.services.channels.router.channel_bot_repo.get_for_inbound",
                new=AsyncMock(return_value=bot),
            ),
            patch.object(ChannelMessageRouter, "_handle_command", new=AsyncMock(return_value=None)),
            patch.object(
                ChannelMessageRouter,
                "_resolve_identity",
                new=AsyncMock(return_value=MagicMock(user_id=None)),
            ),
            patch.object(
                ChannelLinkService, "complete_with_code", new=AsyncMock(return_value="none")
            ),
            patch.object(
                ChannelMessageRouter, "_invite_to_link", new=AsyncMock(return_value="link first")
            ),
            patch.object(ChannelMessageRouter, "_send_reply", new=sent),
        ):
            await router._route_inner(incoming, MagicMock())
        return sent

    async def test_a_colleague_mention_in_a_room_is_not_answered_with_the_invitation(self):
        sent = await self._routed(self._incoming(addressed=False))

        sent.assert_not_awaited()

    async def test_a_message_that_names_the_bot_still_gets_it(self):
        sent = await self._routed(self._incoming(addressed=True))

        sent.assert_awaited_once()
        assert sent.await_args.args[2] == "link first"


class TestARefusedSenderCannotChurnTheInvitation:
    """A sender refused at the admission gate mints a link request and sends an
    invitation on every message. Before #1516 the per-sender allowance was
    consulted only on the path that ran a turn, so a refused sender could churn
    that path as fast as they could type. The allowance is consumed here too:
    the first message still gets its invitation, one past the allowance mints
    nothing."""

    async def _route(self, *, rate_limited: bool) -> tuple[AsyncMock, AsyncMock]:
        router = ChannelMessageRouter()
        bot = MagicMock(is_active=True, access_policy={"mode": "jwt_linked"})
        invite = AsyncMock(return_value="link first")
        sent = AsyncMock()
        check = AsyncMock(
            side_effect=BadRequestError(message="Rate limit exceeded. Please slow down.")
            if rate_limited
            else None
        )
        with (
            patch(
                "app.services.channels.router.channel_bot_repo.get_for_inbound",
                new=AsyncMock(return_value=bot),
            ),
            patch.object(ChannelMessageRouter, "_handle_command", new=AsyncMock(return_value=None)),
            patch.object(
                ChannelMessageRouter,
                "_resolve_identity",
                new=AsyncMock(return_value=MagicMock(user_id=None)),
            ),
            patch.object(
                ChannelLinkService, "complete_with_code", new=AsyncMock(return_value="none")
            ),
            patch.object(ChannelMessageRouter, "_check_rate_limit", new=check),
            patch.object(ChannelMessageRouter, "_invite_to_link", new=invite),
            patch.object(ChannelMessageRouter, "_send_reply", new=sent),
        ):
            await router._route_inner(_incoming(), MagicMock())
        return invite, sent

    async def test_a_first_message_still_gets_its_invitation(self):
        invite, sent = await self._route(rate_limited=False)

        invite.assert_awaited_once()
        assert sent.await_args.args[2] == "link first"

    async def test_a_message_past_the_allowance_mints_no_invitation(self):
        invite, sent = await self._route(rate_limited=True)

        invite.assert_not_awaited()
        assert "slow down" in sent.await_args.args[2]

    async def test_the_link_command_consumes_the_allowance_too(self):
        """`/link` is the other door onto the invite, handled before the
        admission gate consults the allowance - so a refused sender could churn
        link requests through the command where the plain message is throttled.
        It consumes the same per-sender allowance in a direct message."""
        router = ChannelMessageRouter()
        bot = MagicMock(access_policy={})
        invite = AsyncMock(return_value="link first")
        check = AsyncMock(
            side_effect=[None, BadRequestError(message="Rate limit exceeded. Please slow down.")]
        )
        identity = MagicMock(id=uuid.uuid4(), user_id=None)
        with (
            patch.object(ChannelMessageRouter, "_check_rate_limit", new=check),
            patch.object(ChannelMessageRouter, "_invite_to_link", new=invite),
        ):
            first = await router._handle_command("/link", _incoming(), bot, _db(), identity, False)
            second = await router._handle_command("/link", _incoming(), bot, _db(), identity, False)

        assert first == "link first"
        assert invite.await_count == 1
        assert "slow down" in second


class TestASlashAPlatformAte:
    """Mattermost parses a leading `/` itself.

    Typing `/link` there answers "command with a trigger of '/link' not found"
    and never delivers anything - and connecting an account is what somebody does
    before any channel will answer them. Found on a real server a minute after
    the integration first worked.
    """

    def test_the_bare_word_is_read_as_the_command(self):
        assert _as_command("link") == "/link"

    def test_case_and_spacing_do_not_matter(self):
        assert _as_command("  Link  ") == "/Link"

    def test_the_slash_form_still_works_where_the_platform_allows_it(self):
        assert _as_command("/link") == "/link"

    @pytest.mark.parametrize(
        "text",
        ["link do dokumentu?", "can you send me the link please", "linked", "link this"],
    )
    def test_an_ordinary_sentence_is_not_a_command(self, text: str):
        """ "link" is an ordinary word in English and in Polish, so only the whole
        message being that word counts."""
        assert _as_command(text) == text.strip()

    def test_nothing_else_gains_a_bare_form(self):
        """Bare reset commands must not swallow ordinary conversation."""
        assert _as_command("new") == "new"
        assert _as_command("agents") == "agents"

    @pytest.mark.parametrize("command", ["help", "status", "stop"])
    def test_task_controls_and_help_survive_platform_slash_commands(self, command: str):
        assert _as_command(command) == f"/{command}"


class TestWhatSomebodyHasConnected:
    """A link is granted in a chat and spent in a browser, so without a list the
    only record of what was connected is a message that has scrolled away."""

    async def _unlink(self, owned: list, identity_id: uuid.UUID) -> tuple[bool, object]:
        with (
            patch(
                "app.services.channel_link.channel_identity_repo.list_for_user",
                new=AsyncMock(return_value=owned),
            ),
            patch(
                "app.services.channel_link.channel_identity_repo.update", new=AsyncMock()
            ) as updated,
        ):
            done = await ChannelLinkService(MagicMock()).unlink(uuid.uuid4(), identity_id)
        return done, updated

    async def test_unlinking_clears_the_owner_rather_than_deleting_the_row(self):
        """The row carries the chat account's own id, and the sessions and
        conversations hang off it - the person keeps messaging the bot from the
        same account after they disconnect it."""
        identity = MagicMock()
        identity.id = uuid.uuid4()

        done, updated = await self._unlink([identity], identity.id)

        assert done is True
        assert updated.call_args.kwargs["update_data"] == {
            "user_id": None,
            "vouch_declined": True,
            "vouch_declined_everywhere": False,
        }

    async def test_an_identity_that_is_not_theirs_is_not_unlinked(self):
        """Scoped by owner rather than by id alone - an endpoint that unlinks by
        id is one that unlinks somebody else's."""
        identity = MagicMock()
        identity.id = uuid.uuid4()

        done, updated = await self._unlink([identity], uuid.uuid4())

        assert done is False
        assert updated.call_count == 0


class TestWhereAConnectedAccountHasBeenUsed:
    """ "Mattermost" is the whole of what a chat account can say about itself.

    It is keyed on the platform and the account, never on a bot - so on a
    deployment with two Mattermost servers the row does not say which company's
    chat somebody just connected, and the agents it can reach are the reason
    they connected it at all. Both come from the sessions hanging off the
    identity, which are the only record of where the account has been used.
    """

    @staticmethod
    def _bot(*, organization_id=None, name="Acme Support", api_base_url=None) -> MagicMock:
        bot = MagicMock(
            id=uuid.uuid4(),
            organization_id=organization_id or uuid.uuid4(),
            api_base_url=api_base_url,
        )
        bot.name = name
        return bot

    @staticmethod
    def _agent(name: str = "Support", slug: str = "support") -> MagicMock:
        agent = MagicMock(id=uuid.uuid4(), slug=slug, has_avatar=False, avatar_color=4)
        agent.name = name
        return agent

    async def _places(
        self,
        *,
        bots: list,
        exposed: list | None = None,
        member: bool = True,
        may_see: bool = True,
    ) -> dict:
        identity = MagicMock(id=uuid.uuid4())
        with (
            patch(
                "app.services.channel_link.channel_session_repo.bots_by_identity",
                new=AsyncMock(return_value={identity.id: bots}),
            ),
            patch(
                "app.services.authz.principals.user_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_active=True, is_app_admin=False)),
            ),
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=MagicMock(role="owner") if member else None),
            ),
            patch(
                "app.services.channel_link.agent_exposure_repo.list_active_for_bot",
                new=AsyncMock(return_value=exposed or []),
            ),
            patch(
                "app.services.authz.engine.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=may_see)),
            ),
        ):
            found = await ChannelLinkService(MagicMock()).places(uuid.uuid4(), [identity])
        return {"identity_id": identity.id, "places": found.get(identity.id, [])}

    async def test_a_self_hosted_bot_names_the_server_it_lives_on(self):
        answer = await self._places(bots=[self._bot(api_base_url="https://mattermost.acme.com/")])

        (place,) = answer["places"]
        assert (place.bot_name, place.host) == ("Acme Support", "mattermost.acme.com")

    async def test_only_the_hostname_reaches_the_page(self):
        """The configured URL is an operator's: it may carry a port, a path, or
        credentials behind a proxy, and none of that belongs under a name."""
        answer = await self._places(
            bots=[self._bot(api_base_url="https://bot:hunter2@mm.acme.com:8443/chat")]
        )

        assert answer["places"][0].host == "mm.acme.com"

    async def test_a_platform_with_no_server_of_its_own_says_nothing(self):
        """Every Slack bot is on the same SaaS; there the bot's name is the place."""
        answer = await self._places(bots=[self._bot(api_base_url=None)])

        assert answer["places"][0].host is None

    async def test_a_half_typed_address_is_not_rendered_as_one(self):
        answer = await self._places(bots=[self._bot(api_base_url="mattermost.acme.com")])

        assert answer["places"][0].host is None

    async def test_the_agents_that_answer_there_are_named(self):
        agent = self._agent()
        answer = await self._places(bots=[self._bot()], exposed=[(MagicMock(), agent)])

        (found,) = answer["places"][0].agents
        assert (found.id, found.name, found.slug) == (agent.id, "Support", "support")
        assert found.avatar_color == 4

    async def test_an_agent_the_reader_may_not_see_is_not_named(self):
        """Their own profile page must not be an enumeration endpoint for the
        agents somebody was deliberately not given."""
        answer = await self._places(
            bots=[self._bot()], exposed=[(MagicMock(), self._agent())], may_see=False
        )

        assert answer["places"][0].agents == []

    async def test_a_bot_in_an_organization_they_left_is_not_shown_at_all(self):
        """A chat account is not scoped to a tenant. One used at two companies
        must not tell either about the other."""
        answer = await self._places(bots=[self._bot()], member=False)

        assert answer["places"] == []

    async def test_an_account_used_nowhere_has_no_places(self):
        identity = MagicMock(id=uuid.uuid4())
        with patch(
            "app.services.channel_link.channel_session_repo.bots_by_identity",
            new=AsyncMock(return_value={}),
        ):
            found = await ChannelLinkService(MagicMock()).places(uuid.uuid4(), [identity])

        assert found == {}

    async def test_one_membership_lookup_per_organization_not_per_bot(self):
        """A person with six bots in one organization is one query, not six."""
        organization = uuid.uuid4()
        identity = MagicMock(id=uuid.uuid4())
        bots = [self._bot(organization_id=organization, name=f"Bot {n}") for n in range(3)]
        with (
            patch(
                "app.services.channel_link.channel_session_repo.bots_by_identity",
                new=AsyncMock(return_value={identity.id: bots}),
            ),
            patch(
                "app.services.authz.principals.user_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_active=True, is_app_admin=False)),
            ),
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=MagicMock(role="owner")),
            ) as membership,
            patch(
                "app.services.channel_link.agent_exposure_repo.list_active_for_bot",
                new=AsyncMock(return_value=[]),
            ),
        ):
            found = await ChannelLinkService(MagicMock()).places(uuid.uuid4(), [identity])

        assert len(found[identity.id]) == 3
        assert membership.await_count == 1


class TestTheListingRoute:
    """The two halves of a row arrive together or the page shows one of them."""

    async def test_each_row_carries_the_places_resolved_for_it(self):
        from app.api.routes.v1.me_channel_link import list_linked_accounts

        identity = SimpleNamespace(
            id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            platform="mattermost",
            platform_user_id="u-1",
            platform_username="kacper.wlodarczyk",
            platform_display_name="Kacper",
            is_active=True,
            created_at=datetime.now(UTC),
        )
        place = LinkedPlace(bot_id=uuid.uuid4(), bot_name="Acme Support", host="mm.acme.com")
        service = MagicMock()
        service.linked = AsyncMock(return_value=[identity])
        service.places = AsyncMock(return_value={identity.id: [place]})

        listed = await list_linked_accounts(service, MagicMock(id=uuid.uuid4()))

        assert listed.total == 1
        assert listed.items[0].places == [place]

    async def test_the_identities_are_read_once_and_handed_on(self):
        """Two queries for one answer is how a page comes to show a row the
        panel beside it does not have."""
        from app.api.routes.v1.me_channel_link import list_linked_accounts

        service = MagicMock()
        service.linked = AsyncMock(return_value=[])
        service.places = AsyncMock(return_value={})

        await list_linked_accounts(service, MagicMock(id=uuid.uuid4()))

        assert service.linked.await_count == 1
        assert service.places.await_args.args[1] == []


class TestCommandsGateOnLinkAdmission:
    """`/new` and `/unlink` change shared state, so a sender a link-required room
    would refuse cannot run them either; `/start`, `/help` and `/link` stay open
    so an unlinked sender still has a way in (#1455).
    """

    @staticmethod
    async def _run(
        cmd: str,
        *,
        identity: MagicMock,
        admit_unlinked: bool,
        chat_type: str = "group",
        active_member: bool = True,
    ):
        router = ChannelMessageRouter()
        bot = MagicMock(organization_id=uuid.uuid4())
        bot.name = "Support"
        incoming = _incoming(chat_type)
        # The admission reads the link's membership, not the bare link: a linked
        # account whose member was deactivated is `active_member=False`.
        membership = MagicMock() if active_member else None
        with patch(
            "app.services.channels.router.member_repo.get_active",
            AsyncMock(return_value=membership),
        ):
            return await router._handle_command(
                cmd, incoming, bot, MagicMock(), identity, admit_unlinked
            )

    async def test_an_unlinked_sender_cannot_reset_a_room_that_requires_a_link(self):
        with (
            patch(
                "app.services.channels.router.channel_session_repo.get_by_bot_and_chat",
                AsyncMock(),
            ) as get_session,
            patch(
                "app.services.channels.router.channel_session_repo.update", AsyncMock()
            ) as update_session,
        ):
            reply = await self._run("/new", identity=MagicMock(user_id=None), admit_unlinked=False)

        assert "connect your account" in reply.lower()
        get_session.assert_not_awaited()
        update_session.assert_not_awaited()

    async def test_an_unlinked_sender_cannot_unlink_in_a_room_that_requires_a_link(self):
        with patch(
            "app.services.channels.router.channel_identity_repo.update", AsyncMock()
        ) as update_identity:
            reply = await self._run(
                "/unlink", identity=MagicMock(user_id=None), admit_unlinked=False
            )

        assert "connect your account" in reply.lower()
        update_identity.assert_not_awaited()

    async def test_link_help_and_start_still_answer_an_unlinked_sender(self):
        unlinked = MagicMock(user_id=None)
        help_reply = await self._run("/help", identity=unlinked, admit_unlinked=False)
        start_reply = await self._run("/start", identity=unlinked, admit_unlinked=False)
        link_reply = await self._run("/link", identity=unlinked, admit_unlinked=False)

        assert "Available commands" in help_reply
        assert "Welcome" in start_reply
        # /link is the way back, so it answers even the unlinked sender the gate
        # would refuse a state-changing command from.
        assert "connect your account" in link_reply.lower()

    async def test_new_attributes_the_conversation_to_the_issuer(self):
        """An admitted issuer's new conversation is theirs, not the first speaker's."""
        issuer = uuid.uuid4()
        session = MagicMock(identity_id=uuid.uuid4())
        with (
            patch(
                "app.services.channels.router.channel_session_repo.get_by_bot_and_chat",
                AsyncMock(return_value=session),
            ),
            patch(
                "app.services.channels.router.conversation_repo.create_conversation",
                AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_conv,
            patch("app.services.channels.router.channel_session_repo.update", AsyncMock()),
        ):
            reply = await self._run("/new", identity=MagicMock(user_id=issuer), admit_unlinked=True)

        assert "New conversation started" in reply
        assert create_conv.await_args.kwargs["user_id"] == issuer

    async def test_a_linked_member_may_still_reset_the_room(self):
        """The gate refuses only the unadmitted - a linked member's `/new` runs."""
        session = MagicMock(identity_id=uuid.uuid4())
        with (
            patch(
                "app.services.channels.router.channel_session_repo.get_by_bot_and_chat",
                AsyncMock(return_value=session),
            ) as get_session,
            patch(
                "app.services.channels.router.conversation_repo.create_conversation",
                AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.channels.router.channel_session_repo.update", AsyncMock()),
        ):
            reply = await self._run(
                "/new", identity=MagicMock(user_id=uuid.uuid4()), admit_unlinked=False
            )

        assert "New conversation started" in reply
        get_session.assert_awaited_once()

    async def test_a_linked_member_may_unlink_their_own_account(self):
        """The gate refuses only the unadmitted; a linked member's `/unlink` clears
        their link."""
        identity = MagicMock(user_id=uuid.uuid4())
        with patch(
            "app.services.channels.router.channel_identity_repo.update", AsyncMock()
        ) as update_identity:
            reply = await self._run("/unlink", identity=identity, admit_unlinked=False)

        assert "unlinked" in reply.lower()
        assert update_identity.await_args.kwargs["update_data"] == {
            "user_id": None,
            "vouch_declined": True,
            "vouch_declined_everywhere": False,
        }

    async def test_a_deactivated_member_cannot_reset_a_link_required_room(self):
        """The link outlives the membership, so a still-linked but deactivated
        account is refused `/new` exactly as a turn refuses it - admission is the
        active membership, not the bare `user_id` (#1455)."""
        with patch(
            "app.services.channels.router.channel_session_repo.get_by_bot_and_chat",
            AsyncMock(),
        ) as get_session:
            reply = await self._run(
                "/new",
                identity=MagicMock(user_id=uuid.uuid4()),
                admit_unlinked=False,
                active_member=False,
            )

        assert "connect your account" in reply.lower()
        get_session.assert_not_awaited()

    async def test_new_in_an_open_room_does_not_deed_the_room_to_a_former_member(self):
        """An open room admits the sender, but a stale link must not make an
        offboarded account the conversation's owner - the new conversation is
        anonymous, so participant management can still reach it (#1455)."""
        session = MagicMock(identity_id=uuid.uuid4())
        with (
            patch(
                "app.services.channels.router.channel_session_repo.get_by_bot_and_chat",
                AsyncMock(return_value=session),
            ),
            patch(
                "app.services.channels.router.conversation_repo.create_conversation",
                AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create_conv,
            patch("app.services.channels.router.channel_session_repo.update", AsyncMock()),
        ):
            reply = await self._run(
                "/new",
                identity=MagicMock(user_id=uuid.uuid4()),
                admit_unlinked=True,
                active_member=False,
            )

        assert "New conversation started" in reply
        assert create_conv.await_args.kwargs["user_id"] is None


def test_the_page_view_cannot_be_built_without_deciding_whether_to_reveal_the_code():
    """A caller that forgets the choice must fail, not fall open and show the code."""
    from app.schemas.channel_bot import ChannelLinkRequestRead

    with pytest.raises(TypeError, match="reveal_code"):
        ChannelLinkRequestRead.for_user(MagicMock(), uuid.uuid4())  # type: ignore[call-arg]


@pytest.mark.parametrize("platform", [None, "slack"])
async def test_a_matrix_link_requires_a_live_matrix_bot(platform):
    from app.core.exceptions import NotFoundError

    bot = None if platform is None else SimpleNamespace(platform=platform)
    incoming = _incoming()
    incoming.platform = "matrix"
    with (
        patch(
            "app.services.channel_link.channel_bot_repo.get_for_inbound",
            AsyncMock(return_value=bot),
        ),
        pytest.raises(NotFoundError),
    ):
        await ChannelLinkService(_db()).request(incoming)
