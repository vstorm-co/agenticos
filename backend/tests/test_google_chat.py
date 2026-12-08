"""A Google Chat bot: which events it believes, how it reads and answers them, how it is registered.

An event is the only thing between a stranger and a run on somebody's budget,
so each check Google's ID token passes has a refusal here: no header, a
malformed token, a key Google does not publish, a forged signature, a token for
another endpoint, an expired one, another issuer, and a token Google minted for
some account other than Chat's own.
"""

import json
import time
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError

from app.api.routes.v1.google_chat_webhook import google_chat_events
from app.core.exceptions import BadRequestError
from app.db.models.channel_bot import ChannelBot
from app.schemas.channel_bot import ChannelBotCreate, ChannelBotUpdate
from app.services.channel_bot import ChannelBotService, seal_bot_token, unseal_bot_token
from app.services.channels.base import (
    ChannelChoice,
    IncomingAttachment,
    IncomingPress,
    OutgoingAttachment,
    OutgoingMessage,
    PromptMessage,
)
from app.services.channels.exceptions import ChannelNotConfigured, PartlyDelivered
from app.services.channels.google_chat import (
    MESSAGE_LIMIT_CHARS,
    GoogleChatAdapter,
    chat_id_of,
    google_chat_adapter,
    space_id,
)
from app.services.channels.google_chat_auth import (
    CHAT_ISSUER_EMAIL,
    GOOGLE_CERTS_URL,
    MISS_COOLDOWN_SECONDS,
    TOKEN_URL,
    GoogleChatAuth,
    GoogleChatAuthError,
    GoogleChatCredentials,
)

pytestmark = pytest.mark.anyio

AUDIENCE = "https://agents.example.com/api/v1/google-chat/b/events"
ROUTE = "app.api.routes.v1.google_chat_webhook"


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


SIGNER = _key()
STRANGER = _key()


def _pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def _jwk(key: rsa.RSAPrivateKey, kid: str) -> dict[str, Any]:
    return {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), "kid": kid}


def _token(
    *,
    key: rsa.RSAPrivateKey = SIGNER,
    kid: str = "g1",
    iss: str = "https://accounts.google.com",
    aud: str = AUDIENCE,
    exp_in: int = 3600,
    email: str = CHAT_ISSUER_EMAIL,
    verified: bool = True,
) -> str:
    now = int(time.time())
    claims = {
        "iss": iss,
        "aud": aud,
        "exp": now + exp_in,
        "iat": now,
        "email": email,
        "email_verified": verified,
    }
    return jwt.encode(claims, _pem(key), algorithm="RS256", headers={"kid": kid})


# Assembled rather than written out, so the repository's private-key detector
# does not read a PEM header with nothing behind it as a leaked key.
_PEM_LABEL = "PRIVATE" + " KEY"
_NOT_A_KEY = f"-----BEGIN {_PEM_LABEL}-----\nnope\n-----END {_PEM_LABEL}-----"

SERVICE_ACCOUNT = {
    "type": "service_account",
    "project_id": "p",
    "private_key_id": "k1",
    "private_key": _pem(SIGNER),
    "client_email": "bot@p.iam.gserviceaccount.com",
    "client_id": "1",
}
TOKEN = json.dumps(SERVICE_ACCOUNT)


def _auth(calls: list[httpx.Request] | None = None) -> GoogleChatAuth:
    def handle(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if str(request.url) == GOOGLE_CERTS_URL:
            return httpx.Response(200, json={"keys": [_jwk(SIGNER, "g1")]})
        if str(request.url) == TOKEN_URL:
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        return httpx.Response(404)

    return GoogleChatAuth(httpx.AsyncClient(transport=httpx.MockTransport(handle)))


class TestWhichTokensAreBelieved:
    async def test_a_token_chat_minted_for_this_endpoint_is_believed(self) -> None:
        claims = await _auth().verify(f"Bearer {_token()}", audience=AUDIENCE)
        assert claims["email"] == CHAT_ISSUER_EMAIL

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("authorization", "why"),
        [
            (None, "no bearer token"),
            ("Basic x", "no bearer token"),
            ("Bearer not-a-jwt", "a malformed token"),
            (f"Bearer {_token(kid='unknown')}", "a key Google does not publish"),
            (f"Bearer {_token(key=STRANGER)}", "signature does not verify"),
            (f"Bearer {_token(aud='https://elsewhere/')}", "another endpoint"),
            (f"Bearer {_token(iss='https://evil.example')}", "an issuer"),
            (f"Bearer {_token(exp_in=-3600)}", "an expired token"),
            (
                f"Bearer {_token(email='someone@p.iam.gserviceaccount.com')}",
                "not issued to Google Chat",
            ),
            (f"Bearer {_token(verified=False)}", "not issued to Google Chat"),
        ],
    )
    async def test_every_other_token_is_refused_naming_why(
        self, authorization: str | None, why: str
    ) -> None:
        with pytest.raises(GoogleChatAuthError, match=why):
            await _auth().verify(authorization, audience=AUDIENCE)

    @pytest.mark.security
    async def test_a_token_not_signed_with_rs256_is_refused_before_any_key_is_fetched(self) -> None:
        calls: list[httpx.Request] = []
        forged = jwt.encode({"aud": AUDIENCE}, "x" * 32, algorithm="HS256", headers={"kid": "g1"})
        with pytest.raises(GoogleChatAuthError, match="RS256"):
            await _auth(calls).verify(f"Bearer {forged}", audience=AUDIENCE)
        assert calls == []

    @pytest.mark.security
    async def test_unknown_keys_refetch_at_most_once_per_cooldown(self) -> None:
        calls: list[httpx.Request] = []
        auth = _auth(calls)
        await auth.verify(f"Bearer {_token()}", audience=AUDIENCE)
        for kid in ("a", "b", "c"):
            with pytest.raises(GoogleChatAuthError):
                await auth.verify(f"Bearer {_token(kid=kid)}", audience=AUDIENCE)
        assert len(calls) == 1
        auth._keys._fetched_at -= MISS_COOLDOWN_SECONDS + 1
        with pytest.raises(GoogleChatAuthError):
            await auth.verify(f"Bearer {_token(kid='d')}", audience=AUDIENCE)
        assert len(calls) == 2

    async def test_keys_google_will_not_serve_are_a_refusal_not_a_crash(self) -> None:
        auth = GoogleChatAuth(
            httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
        )
        with pytest.raises(GoogleChatAuthError, match="could not be read"):
            await auth.verify(f"Bearer {_token()}", audience=AUDIENCE)


class TestSigningInToAnswer:
    async def test_the_service_account_signs_an_assertion_for_the_chat_bot_scope(self) -> None:
        calls: list[httpx.Request] = []
        auth = _auth(calls)
        credentials = GoogleChatCredentials.decode(TOKEN)

        assert await auth.access_token(credentials) == "at"
        assert await auth.access_token(credentials) == "at"

        assert len(calls) == 1
        form = dict(pair.split("=", 1) for pair in calls[0].content.decode().split("&"))
        assertion = jwt.decode(
            form["assertion"], SIGNER.public_key(), algorithms=["RS256"], audience=TOKEN_URL
        )
        assert assertion["iss"] == SERVICE_ACCOUNT["client_email"]
        assert "sub" not in assertion
        assert assertion["scope"] == "https://www.googleapis.com/auth/chat.bot"
        assert jwt.get_unverified_header(form["assertion"])["kid"] == "k1"

    @pytest.mark.security
    @pytest.mark.parametrize("changed", ["organization_id", "id", "authorization_generation"])
    async def test_cached_tokens_stay_with_the_organization_bot_and_generation(
        self, changed: str
    ) -> None:
        row = ChannelBot(
            id=uuid.uuid4(),
            platform="google_chat",
            organization_id=uuid.uuid4(),
            authorization_generation=uuid.uuid4(),
        )

        def credentials() -> GoogleChatCredentials:
            sealed = seal_bot_token(TOKEN, organization_id=row.organization_id)
            row.token_encrypted = sealed.ciphertext
            row.secret_key_version = sealed.key_version
            return GoogleChatCredentials.decode(unseal_bot_token(row))

        calls: list[httpx.Request] = []
        auth = _auth(calls)
        assert await auth.access_token(credentials()) == "at"
        assert await auth.access_token(credentials()) == "at"
        assert len(calls) == 1

        setattr(row, changed, uuid.uuid4())
        assert await auth.access_token(credentials()) == "at"
        assert len(calls) == 2

    @pytest.mark.security
    async def test_an_invalid_signer_cannot_use_another_keys_cached_token(self) -> None:
        auth = _auth()
        credentials = GoogleChatCredentials.decode(TOKEN)
        assert await auth.access_token(credentials) == "at"

        broken = GoogleChatCredentials(
            credentials.client_email, SecretStr(_NOT_A_KEY), credentials.private_key_id
        )
        with pytest.raises(ValueError, match="cannot sign"):
            await auth.access_token(broken)

    async def test_a_refused_assertion_raises(self) -> None:
        auth = GoogleChatAuth(
            httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(400)))
        )
        with pytest.raises(httpx.HTTPStatusError):
            await auth.access_token(GoogleChatCredentials.decode(TOKEN))

    async def test_a_key_that_cannot_sign_is_named(self) -> None:
        broken = GoogleChatCredentials("bot@p", SecretStr(_NOT_A_KEY))
        with pytest.raises(ValueError, match="cannot sign"):
            await _auth().access_token(broken)


class TestTheServiceAccountKey:
    def test_only_what_signing_needs_is_kept(self) -> None:
        kept = json.loads(GoogleChatCredentials.decode(TOKEN).encode())
        assert set(kept) == {"client_email", "private_key", "private_key_id"}
        assert GoogleChatCredentials.decode(json.dumps(kept)) == GoogleChatCredentials.decode(TOKEN)

    @pytest.mark.parametrize(
        ("token", "why"),
        [
            ("not json", "JSON key"),
            ("[1, 2]", "no client_email"),
            (json.dumps({**SERVICE_ACCOUNT, "type": "authorized_user"}), "not a service account"),
            (json.dumps({"client_email": "a@b"}), "no client_email or private_key"),
            (json.dumps({"client_email": "a@b", "private_key": "abc"}), "not a PEM key"),
        ],
    )
    def test_anything_else_is_refused(self, token: str, why: str) -> None:
        with pytest.raises(ValueError, match=why):
            GoogleChatCredentials.decode(token)


def _event(**overrides: Any) -> dict[str, Any]:
    return {
        "type": "MESSAGE",
        "space": {"name": "spaces/AAA", "spaceType": "DIRECT_MESSAGE"},
        "message": {
            "name": "spaces/AAA/messages/M1.M1",
            "sender": {
                "name": "users/42",
                "displayName": "Ada",
                "email": "Ada@Example.com",
                "type": "HUMAN",
            },
            "text": "hello",
            "argumentText": "hello",
            "thread": {"name": "spaces/AAA/threads/T1"},
        },
        **overrides,
    }


def _space(**fields: Any) -> dict[str, Any]:
    return {"name": "spaces/AAA", "spaceType": "SPACE", **fields}


class TestReadingAnEvent:
    def test_a_direct_message_is_one_private_conversation(self) -> None:
        incoming = GoogleChatAdapter().parse_incoming(_event(), "bot")
        assert incoming is not None
        assert incoming.platform == "google_chat"
        assert incoming.platform_chat_id == "AAA"
        assert incoming.chat_type == "private"
        assert incoming.platform_user_id == "42"
        assert incoming.platform_username is None
        assert incoming.platform_display_name == "Ada"
        assert incoming.message_id == "spaces/AAA/messages/M1.M1"
        assert incoming.addressed is None

    @pytest.mark.parametrize("state", ["THREADED_MESSAGES", "GROUPED_MESSAGES"])
    def test_a_threaded_space_keys_each_thread_and_reads_past_the_mention(self, state: str) -> None:
        event = _event(space=_space(spaceThreadingState=state))
        event["message"]["text"] = "@Helper what changed?"
        event["message"]["argumentText"] = " what changed? "
        incoming = GoogleChatAdapter().parse_incoming(event, "bot")
        assert incoming is not None
        assert incoming.platform_chat_id == "AAA:T1"
        assert incoming.chat_type == "group"
        assert incoming.text == "what changed?"

    def test_an_unthreaded_space_is_one_conversation(self) -> None:
        event = _event(space=_space(spaceThreadingState="UNTHREADED_MESSAGES"))
        assert chat_id_of(event) == "AAA"

    def test_an_event_can_name_its_thread_outside_the_message(self) -> None:
        event = _event(
            space=_space(spaceThreadingState="THREADED_MESSAGES"),
            thread={"name": "spaces/AAA/threads/T2"},
        )
        del event["message"]["thread"]
        assert chat_id_of(event) == "AAA:T2"

    @pytest.mark.parametrize(
        "change",
        [
            {"type": "ADDED_TO_SPACE"},
            {"space": {"name": "rooms/AAA"}},
            {"space": {"name": "spaces/A:B"}},
        ],
    )
    def test_what_is_not_a_message_in_a_space_is_ignored(self, change: dict[str, Any]) -> None:
        assert GoogleChatAdapter().parse_incoming(_event(**change), "bot") is None

    @pytest.mark.parametrize(
        "sender",
        [
            {"name": "users/9", "type": "BOT"},
            {"name": "bots/9", "type": "HUMAN"},
        ],
    )
    def test_an_app_or_an_unnamed_sender_is_not_answered(self, sender: dict[str, Any]) -> None:
        event = _event()
        event["message"]["sender"] = sender
        assert GoogleChatAdapter().parse_incoming(event, "bot") is None

    def test_an_empty_message_is_ignored_but_a_file_alone_is_a_message(self) -> None:
        event = _event()
        event["message"].update(text="", argumentText="")
        assert GoogleChatAdapter().parse_incoming(event, "bot") is None
        event["message"]["attachment"] = [
            {
                "contentName": "q3.pdf",
                "contentType": "application/pdf",
                "source": "UPLOADED_CONTENT",
                "attachmentDataRef": {"resourceName": "res/1"},
            },
            {"contentName": "drive", "source": "DRIVE_FILE", "driveDataRef": {"driveFileId": "d"}},
        ]
        incoming = GoogleChatAdapter().parse_incoming(event, "bot")
        assert incoming is not None
        assert [(file.filename, file.handle) for file in incoming.attachments] == [
            ("q3.pdf", "res/1")
        ]

    def test_a_sender_without_an_address_is_known_by_name(self) -> None:
        event = _event()
        event["message"]["sender"] = {"name": "users/42", "displayName": "Ada"}
        incoming = GoogleChatAdapter().parse_incoming(event, "bot")
        assert incoming is not None
        assert incoming.platform_display_name == "Ada"
        assert incoming.platform_username is None

    @pytest.mark.security
    def test_a_thread_from_another_space_does_not_fall_back_to_the_space(self) -> None:
        event = _event(space=_space(spaceThreadingState="THREADED_MESSAGES"))
        event["message"]["thread"] = {"name": "spaces/OTHER/threads/T1"}
        assert GoogleChatAdapter().parse_incoming(event, "bot") is None

    def test_space_ids_are_read_strictly(self) -> None:
        assert space_id("spaces/AAA") == "AAA"
        assert space_id("spaces/AAA/threads/T") == ""
        assert space_id("users/1") == ""


def _press_event(**overrides: Any) -> dict[str, Any]:
    return {
        "type": "CARD_CLICKED",
        "space": {"name": "spaces/AAA", "spaceType": "DIRECT_MESSAGE"},
        "message": {"name": "spaces/AAA/messages/P1"},
        "user": {"name": "users/42", "email": "ada@example.com"},
        "action": {"actionMethodName": "aos", "parameters": [{"key": "value", "value": "aos:p:0"}]},
        **overrides,
    }


class TestReadingAPress:
    def test_a_press_names_its_presser_its_value_and_its_card(self) -> None:
        press = GoogleChatAdapter().parse_press(_press_event(), "bot")
        assert press == IncomingPress(
            platform="google_chat",
            bot_id="bot",
            platform_user_id="42",
            platform_chat_id="AAA",
            value="aos:p:0",
            message_id="spaces/AAA/messages/P1",
        )

    def test_the_common_event_object_is_read_too(self) -> None:
        event = _press_event(
            action={},
            common={"invokedFunction": "aos", "parameters": {"value": "aos:p:s"}},
        )
        press = GoogleChatAdapter().parse_press(event, "bot")
        assert press is not None
        assert press.value == "aos:p:s"

    @pytest.mark.parametrize(
        "change",
        [
            {"type": "MESSAGE"},
            {"action": {"actionMethodName": "other", "parameters": []}},
            {"action": {"actionMethodName": "aos", "parameters": []}},
            {"user": {}},
            {"space": {}},
        ],
    )
    def test_any_other_click_is_not_a_press(self, change: dict[str, Any]) -> None:
        assert GoogleChatAdapter().parse_press(_press_event(**change), "bot") is None


class _Chat:
    """A Chat API that records what was asked of it."""

    def __init__(self, *, fail_after: int | None = None) -> None:
        self.calls: list[httpx.Request] = []
        self.created = 0
        self.fail_after = fail_after

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if str(request.url) == TOKEN_URL:
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        if request.method == "POST":
            if self.fail_after is not None and self.created >= self.fail_after:
                return httpx.Response(500)
            self.created += 1
            return httpx.Response(200, json={"name": f"spaces/AAA/messages/N{self.created}"})
        if request.method == "GET":
            return httpx.Response(200, content=b"file-bytes")
        return httpx.Response(200, json={})

    def api(self) -> list[httpx.Request]:
        return [call for call in self.calls if str(call.url) != TOKEN_URL]


def _adapter(chat: _Chat) -> GoogleChatAdapter:
    adapter = GoogleChatAdapter()
    client = httpx.AsyncClient(transport=httpx.MockTransport(chat))
    adapter._client = client
    adapter.auth = GoogleChatAuth(client)
    return adapter


class TestAnswering:
    async def test_a_reply_goes_into_its_thread_as_the_service_account(self) -> None:
        chat = _Chat()
        name = await _adapter(chat).send_message(
            TOKEN, OutgoingMessage(platform_chat_id="AAA:T1", text="done")
        )
        (post,) = chat.api()
        assert name == "spaces/AAA/messages/N1"
        assert post.url.path == "/v1/spaces/AAA/messages"
        assert post.url.params["messageReplyOption"] == "REPLY_MESSAGE_OR_FAIL"
        assert json.loads(post.content) == {
            "text": "done",
            "thread": {"name": "spaces/AAA/threads/T1"},
        }
        assert post.headers["authorization"] == "Bearer at"

    async def test_a_long_reply_is_split_and_a_direct_message_has_no_thread(self) -> None:
        chat = _Chat()
        await _adapter(chat).send_message(
            TOKEN, OutgoingMessage(platform_chat_id="AAA", text="x" * (MESSAGE_LIMIT_CHARS + 10))
        )
        posts = chat.api()
        assert len(posts) == 2
        assert "thread" not in json.loads(posts[0].content)
        assert "messageReplyOption" not in posts[0].url.params

    async def test_files_and_charts_are_named_since_an_app_cannot_upload_them(self) -> None:
        chat = _Chat()
        await _adapter(chat).send_message(
            TOKEN,
            OutgoingMessage(
                platform_chat_id="AAA",
                text="",
                image_png=b"png",
                attachments=[OutgoingAttachment("report.csv", b"a,b")],
            ),
        )
        text = json.loads(chat.api()[0].content)["text"]
        assert "chart.png" in text
        assert "report.csv" in text

    async def test_a_reply_that_stops_partway_says_so_rather_than_posting_again(self) -> None:
        chat = _Chat(fail_after=1)
        with pytest.raises(PartlyDelivered):
            await _adapter(chat).send_message(
                TOKEN, OutgoingMessage(platform_chat_id="AAA", text="x" * (MESSAGE_LIMIT_CHARS * 2))
            )

    async def test_a_reply_that_never_arrived_raises_as_itself(self) -> None:
        with pytest.raises(httpx.HTTPStatusError):
            await _adapter(_Chat(fail_after=0)).send_message(
                TOKEN, OutgoingMessage(platform_chat_id="AAA", text="hi")
            )

    async def test_an_unreadable_key_is_a_bot_that_is_not_configured(self) -> None:
        with pytest.raises(ChannelNotConfigured):
            await _adapter(_Chat()).send_message("nope", OutgoingMessage("AAA", "hi"))

    async def test_an_answer_is_written_into_its_placeholder_and_continued_when_long(self) -> None:
        chat = _Chat()
        adapter = _adapter(chat)
        handle = await adapter.begin_reply(TOKEN, OutgoingMessage("AAA", ""))
        assert handle == "spaces/AAA/messages/N1"

        assert await adapter.update_reply(TOKEN, OutgoingMessage("AAA", "part"), handle) is None
        last = await adapter.update_reply(
            TOKEN,
            OutgoingMessage("AAA", "y" * (MESSAGE_LIMIT_CHARS + 5), final=True),
            handle,
        )

        calls = chat.api()
        assert json.loads(calls[0].content) == {"text": "…"}
        assert calls[1].method == "PATCH"
        assert calls[1].url.path == "/v1/spaces/AAA/messages/N1"
        assert calls[1].url.params["updateMask"] == "text"
        assert last == "spaces/AAA/messages/N2"

    @pytest.mark.parametrize("delivered", [1, 2])
    async def test_a_failed_continuation_does_not_repeat_the_final_edit(
        self, delivered: int
    ) -> None:
        chat = _Chat(fail_after=delivered)
        adapter = _adapter(chat)
        handle = await adapter.begin_reply(TOKEN, OutgoingMessage("AAA:T1", "working"))
        assert handle is not None

        with pytest.raises(PartlyDelivered) as caught:
            await adapter.update_reply(
                TOKEN,
                OutgoingMessage("AAA:T1", "y" * (MESSAGE_LIMIT_CHARS * 3), final=True),
                handle,
            )

        assert caught.value.details == {
            "platform": "google_chat",
            "delivered": delivered,
            "pieces": 3,
        }
        assert [request.method for request in chat.api()] == ["POST", "PATCH"] + [
            "POST"
        ] * delivered

    async def test_a_handle_that_is_not_a_message_is_refused(self) -> None:
        with pytest.raises(ValueError, match="message name"):
            await _adapter(_Chat()).update_reply(TOKEN, OutgoingMessage("AAA", "x"), "../x")

    async def test_a_prompt_is_a_card_and_a_press_replaces_it(self) -> None:
        chat = _Chat()
        adapter = _adapter(chat)
        await adapter.send_prompt(
            TOKEN,
            PromptMessage(
                platform_chat_id="AAA",
                text="Send <it>?",
                choices=[
                    ChannelChoice("Approve", "aos:p:0", style="primary"),
                    ChannelChoice("Deny", "aos:p:1", style="danger"),
                    ChannelChoice("Skip", "aos:p:s"),
                ],
            ),
        )
        card = json.loads(chat.api()[0].content)["cardsV2"][0]["card"]
        widgets = card["sections"][0]["widgets"]
        assert widgets[0]["textParagraph"]["text"] == "Send &lt;it&gt;?"
        buttons = widgets[1]["buttonList"]["buttons"]
        assert [button.get("type") for button in buttons] == ["FILLED", "OUTLINED", None]
        assert buttons[0]["onClick"]["action"] == {
            "function": "aos",
            "parameters": [{"key": "value", "value": "aos:p:0"}],
        }

        press = GoogleChatAdapter().parse_press(_press_event(), "bot")
        assert press is not None
        await adapter.settle_prompt(TOKEN, press, "Approved")
        settle = chat.api()[1]
        assert settle.url.params["updateMask"] == "text,cardsV2"
        assert json.loads(settle.content) == {"text": "Approved", "cardsV2": []}

    async def test_a_press_with_no_card_named_changes_nothing(self) -> None:
        chat = _Chat()
        press = IncomingPress("google_chat", "bot", "42", "AAA", "aos:p:0")
        await _adapter(chat).settle_prompt(TOKEN, press, "Approved")
        assert chat.calls == []

    async def test_a_file_is_fetched_from_the_media_api(self) -> None:
        chat = _Chat()
        content = await _adapter(chat).download_attachment(
            TOKEN, IncomingAttachment("q3.pdf", "application/pdf", 0, "res/1")
        )
        assert content == b"file-bytes"
        assert chat.api()[0].url.path == "/v1/media/res/1"

    @pytest.mark.security
    @pytest.mark.parametrize("handle", ["", "https://evil.example/x", "../secrets"])
    async def test_a_handle_that_is_not_a_chat_resource_is_never_fetched(self, handle: str) -> None:
        chat = _Chat()
        with pytest.raises(ValueError):
            await _adapter(chat).download_attachment(
                TOKEN, IncomingAttachment("x", "text/plain", 0, handle)
            )
        assert chat.calls == []

    async def test_a_file_past_the_ceiling_is_abandoned(self) -> None:
        with (
            patch("app.services.channels.google_chat._download_ceiling", return_value=3),
            pytest.raises(ValueError, match="larger than"),
        ):
            await _adapter(_Chat()).download_attachment(
                TOKEN, IncomingAttachment("x", "text/plain", 0, "res/1")
            )

    async def test_the_caller_can_set_a_lower_download_ceiling(self) -> None:
        with pytest.raises(ValueError, match="larger than 3 bytes"):
            await _adapter(_Chat()).download_attachment(
                TOKEN, IncomingAttachment("x", "text/plain", 0, "res/1"), max_bytes=3
            )


class TestNothingToPoll:
    @pytest.mark.security
    async def test_the_endpoint_is_set_by_hand_and_no_shared_secret_is_believed(self) -> None:
        adapter = GoogleChatAdapter()
        await adapter.start_polling("b", TOKEN)
        await adapter.stop_polling("b")
        assert await adapter.register_webhook(TOKEN, AUDIENCE, None) is False
        assert await adapter.delete_webhook(TOKEN) is False
        assert adapter.verify_webhook_signature({}, "secret") is False
        await adapter.aclose()

    def test_a_worker_registers_the_adapter_when_the_api_has_not(self) -> None:
        from app.services.channels import _adapters

        _adapters.pop("google_chat", None)
        assert google_chat_adapter() is google_chat_adapter()


@pytest.mark.security
async def test_profile_email_or_display_name_does_not_auto_link_a_google_chat_sender() -> None:
    event = _event()
    event["message"]["sender"]["displayName"] = "member@example.com"
    event["message"]["sender"]["email"] = "member@example.com"
    adapter = GoogleChatAdapter()
    try:
        incoming = adapter.parse_incoming(event, "bot")
        assert incoming is not None
        with patch("app.services.channels.google_chat.settings") as settings:
            settings.GOOGLE_CLIENT_ID = "cid"
            settings.OIDC_ISSUER = "https://accounts.google.com"
            assert await adapter.vouched_email(TOKEN, incoming) is None
            assert await adapter.vouched_username(incoming, api_base_url=None) is None
    finally:
        await adapter.aclose()


def _bot(**overrides: Any) -> MagicMock:
    bot = MagicMock(id=uuid.uuid4(), organization_id=uuid.uuid4(), platform="google_chat")
    for field, value in overrides.items():
        setattr(bot, field, value)
    return bot


async def _post(
    event: dict[str, Any], *, bot: MagicMock | None, refuse: str | None = None
) -> tuple[Any, MagicMock, MagicMock, AsyncMock]:
    adapter = GoogleChatAdapter()
    service = MagicMock(find_active=AsyncMock(return_value=bot), queue_message=AsyncMock())
    request = MagicMock(headers={"authorization": "Bearer t"})
    request.json = AsyncMock(return_value=event)
    verify = AsyncMock(side_effect=GoogleChatAuthError(refuse) if refuse else None)
    with (
        patch(f"{ROUTE}.google_chat_adapter", return_value=adapter),
        patch.object(adapter.auth, "verify", verify),
        patch(f"{ROUTE}.spawn") as spawn,
    ):
        answered = await google_chat_events(uuid.uuid4(), request, service)
    for call in spawn.call_args_list:
        call.args[0].close()
    await adapter.aclose()
    return answered, service, spawn, verify


class TestTheEndpoint:
    async def test_an_unknown_bot_answers_empty(self) -> None:
        answered, service, spawn, verify = await _post(_event(), bot=None)
        assert answered == {}
        verify.assert_not_awaited()
        service.queue_message.assert_not_awaited()

    @pytest.mark.security
    async def test_a_bot_on_another_platform_is_refused(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(_event(), bot=_bot(platform="slack"))
        assert refused.value.status_code == 403

    @pytest.mark.security
    async def test_a_token_that_does_not_check_out_is_refused_before_the_body_is_read(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(_event(), bot=_bot(), refuse="a token issued for another endpoint")
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_a_refused_bearer_value_is_left_out_of_logs(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level("WARNING", logger=ROUTE), pytest.raises(HTTPException):
            await _post(_event(), bot=_bot(), refuse="unexpected verifier text")
        [record] = [r for r in caplog.records if r.getMessage() == "google_chat_event_refused"]
        assert "unexpected verifier text" not in str(record.__dict__)

    @pytest.mark.security
    async def test_the_token_must_be_for_this_bots_own_endpoint(self) -> None:
        _, _, _, verify = await _post(_event(), bot=_bot())
        assert verify.await_args.kwargs["audience"].endswith("/events")
        assert "/api/v1/google-chat/" in verify.await_args.kwargs["audience"]

    async def test_a_message_is_queued_and_answered_at_once(self) -> None:
        answered, service, _, _ = await _post(_event(), bot=_bot())
        assert answered == {}
        (queued,) = service.queue_message.await_args.args[1:]
        assert queued.text == "hello"

    async def test_an_empty_message_is_not_queued(self) -> None:
        event = _event()
        event["message"].update(text="", argumentText="")
        _, service, _, _ = await _post(event, bot=_bot())
        service.queue_message.assert_not_awaited()

    async def test_a_press_is_decided_in_the_background(self) -> None:
        answered, _, spawn, _ = await _post(_press_event(), bot=_bot())
        assert answered == {}
        assert spawn.call_args.kwargs["name"].startswith("google_chat_press:")

    async def test_a_click_that_is_not_ours_starts_nothing(self) -> None:
        event = _press_event(action={"actionMethodName": "other"})
        _, _, spawn, _ = await _post(event, bot=_bot())
        spawn.assert_not_called()

    async def test_being_added_to_a_space_needs_no_answer(self) -> None:
        answered, service, spawn, _ = await _post({"type": "ADDED_TO_SPACE"}, bot=_bot())
        assert answered == {}
        service.queue_message.assert_not_awaited()
        spawn.assert_not_called()


class TestRegisteringABot:
    def test_a_google_chat_bot_is_a_webhook_bot(self) -> None:
        data = ChannelBotCreate(platform="google_chat", name="Helper", token=TOKEN)
        assert data.webhook_mode is True

    @pytest.mark.security
    def test_a_shared_secret_is_refused_since_google_signs_every_event(self) -> None:
        with pytest.raises(ValidationError, match="takes no webhook secret"):
            ChannelBotCreate(
                platform="google_chat", name="Helper", token=TOKEN, webhook_secret="s" * 16
            )

    def test_the_key_is_sealed_reduced_to_what_signs(self) -> None:
        supplied = json.dumps({**SERVICE_ACCOUNT, "cache_scope": "request-supplied"})
        sealed = ChannelBotService._checked_token("google_chat", supplied)
        assert json.loads(sealed) == json.loads(GoogleChatCredentials.decode(TOKEN).encode())

    def test_a_google_chat_bot_uses_its_generated_endpoint(self) -> None:
        with pytest.raises(ValidationError, match="endpoint displayed in the bot settings"):
            ChannelBotCreate(
                platform="google_chat",
                name="Helper",
                token=TOKEN,
                webhook_url="https://other.example",
            )

    @pytest.mark.parametrize(
        ("fields", "field"),
        [
            ({"webhook_mode": False}, "webhook_mode"),
            ({"webhook_secret": "s" * 16}, "webhook_secret"),
            ({"webhook_url": "https://other.example"}, "webhook_url"),
        ],
    )
    async def test_update_cannot_override_the_google_chat_transport(
        self, fields: dict[str, object], field: str
    ) -> None:
        bot = _bot()
        service = ChannelBotService(AsyncMock(), organization_id=bot.organization_id)
        with (
            patch.object(service, "get", new_callable=AsyncMock, return_value=bot),
            pytest.raises(BadRequestError) as refused,
        ):
            await service.update(bot.id, ChannelBotUpdate.model_validate(fields), MagicMock())
        assert refused.value.details["fields"][0]["field"] == field

    def test_a_token_that_is_not_a_service_account_key_is_refused_on_its_field(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            ChannelBotService._checked_token("google_chat", "not a key at all")
        assert refused.value.details["fields"][0]["field"] == "token"

    def test_every_other_platform_keeps_its_500_character_limit(self) -> None:
        assert ChannelBotService._checked_token("telegram", "t" * 500) == "t" * 500
        with pytest.raises(BadRequestError):
            ChannelBotService._checked_token("telegram", "t" * 501)
