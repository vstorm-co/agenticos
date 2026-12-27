"""A Feishu / Lark bot: which requests it believes, who it says is speaking, how it answers.

An event is the only thing between a stranger and a run on somebody's budget, so
each check has a refusal here: no encryption, a payload that does not decrypt, a
signature that does not match or was made at another time, a Verification Token
that is not the app's, and an event for another app. Both editions are exercised
with the same samples, because the one thing that must differ between them - the
host, and the identity a person gets - is what a refactor would quietly merge.
"""

import asyncio
import base64
import hashlib
import json
import os
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from click.testing import CliRunner
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError

from app.api.routes.v1.feishu_webhook import feishu_events
from app.commands import channel as channel_commands
from app.core.exceptions import BadRequestError
from app.db.models.agent_run import CHANNEL_SURFACES, RunSurface
from app.db.models.channel_bot import ChannelBot
from app.schemas.channel_bot import ChannelBotCreate, ChannelBotUpdate
from app.services.channel_bot import ChannelBotService, seal_bot_token, unseal_bot_token
from app.services.channels import INBOUND_PATHS, _adapters
from app.services.channels.base import (
    PLATFORM_NAMES,
    ChannelChoice,
    IncomingAttachment,
    IncomingPress,
    OutgoingAttachment,
    OutgoingMessage,
    PromptMessage,
)
from app.services.channels.directory import PLATFORM_TOOLS, supported_tools
from app.services.channels.exceptions import ChannelNotConfigured, PartlyDelivered
from app.services.channels.feishu import (
    FeishuAdapter,
    feishu_adapter,
)
from app.services.channels.feishu_auth import (
    REGION_HOSTS,
    FeishuApiError,
    FeishuAuth,
    FeishuAuthError,
    FeishuCredentials,
    FeishuSecrets,
    decrypt_payload,
    room_scope,
    user_key,
    verify_signature,
    verify_token,
)
from app.services.channels.feishu_protocol import (
    MESSAGE_LIMIT_CHARS,
    Challenge,
    Envelope,
    FeishuProtocolError,
    card,
    chunks,
    conversation_key,
    defuse,
    message_body,
    press_value,
    read_card_callback,
    read_envelope,
    read_message,
    read_press,
)
from app.services.channels.mentions import _SURFACES
from app.services.channels.prompts import ChannelPrompts
from app.worker.jobs import ChannelMessage

pytestmark = pytest.mark.anyio

ROUTE = "app.api.routes.v1.feishu_webhook"
ENCRYPT_KEY = "encrypt-key-of-this-app"
VERIFICATION = "verification-token-of-this-app"
SECRET = "app-secret-of-this-app"
ORG = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
BOT_ID = "11111111-1111-1111-1111-111111111111"

INBOUND = "app.services.channels.feishu_inbound"
SCOPE = room_scope(ORG, "cn", "cli_cn_app", "t_cn")
DM = f"fs1~{SCOPE}~p~oc_dm"
GROUP = f"fs1~{SCOPE}~g~oc_group"
CN = FeishuCredentials(
    region="cn", app_id="cli_cn_app", app_secret=SecretStr(SECRET), room_scope=SCOPE
)
INTL = FeishuCredentials(
    region="intl",
    app_id="cli_intl_app",
    app_secret=SecretStr(SECRET),
    room_scope=room_scope(ORG, "intl", "cli_intl_app", "t_intl"),
)


def encrypt(plaintext: str, key: str = ENCRYPT_KEY) -> str:
    """What Feishu sends in `encrypt`: base64 of a random IV and AES-256-CBC of the padded text."""
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext.encode()) + padder.finalize()
    encryptor = Cipher(
        algorithms.AES(hashlib.sha256(key.encode()).digest()), modes.CBC(iv)
    ).encryptor()
    return base64.b64encode(iv + encryptor.update(padded) + encryptor.finalize()).decode()


def sign(body: bytes, *, key: str = ENCRYPT_KEY, at: float | None = None) -> dict[str, str]:
    """The three headers Feishu signs a request with: SHA-256 of timestamp, nonce, Encrypt Key and body."""
    timestamp = str(int(time.time() if at is None else at))
    nonce = "nonce-1"
    digest = hashlib.sha256(timestamp.encode() + nonce.encode() + key.encode() + body).hexdigest()
    return {
        "x-lark-request-timestamp": timestamp,
        "x-lark-request-nonce": nonce,
        "x-lark-signature": digest,
    }


def header(event_type: str, *, app_id: str = "cli_cn_app", tenant: str = "t_cn") -> dict[str, Any]:
    return {
        "event_id": f"ev-{uuid.uuid4().hex[:8]}",
        "event_type": event_type,
        "token": VERIFICATION,
        "app_id": app_id,
        "tenant_key": tenant,
    }


def message_event(
    *,
    app_id: str = "cli_cn_app",
    tenant: str = "t_cn",
    open_id: str = "ou_alice",
    chat_type: str = "group",
    chat_id: str = "oc_group",
    message_id: str = "om_1",
    root_id: str = "",
    kind: str = "text",
    content: dict[str, Any] | None = None,
    mentions: list[dict[str, Any]] | None = None,
    sender_type: str = "user",
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": message_id,
        "chat_id": chat_id,
        "chat_type": chat_type,
        "message_type": kind,
        "content": json.dumps(content if content is not None else {"text": "hello"}),
        "create_time": "1760000000000",
    }
    if root_id:
        message["root_id"] = root_id
    if chat_type != "p2p" or mentions is not None:
        message["mentions"] = (
            mentions if mentions is not None else [{"key": "@_user_0", "id": {"open_id": "ou_bot"}}]
        )
    return {
        "schema": "2.0",
        "header": header("im.message.receive_v1", app_id=app_id, tenant=tenant),
        "event": {
            "sender": {"sender_id": {"open_id": open_id}, "sender_type": sender_type},
            "message": message,
        },
    }


def card_event(
    value: dict[str, str],
    *,
    app_id: str = "cli_cn_app",
    tenant: str = "t_cn",
    open_id: str = "ou_alice",
    chat_id: str = "oc_group",
) -> dict[str, Any]:
    return {
        "schema": "2.0",
        "header": header("card.action.trigger", app_id=app_id, tenant=tenant),
        "event": {
            "operator": {"open_id": open_id},
            "context": {"open_chat_id": chat_id, "open_message_id": "om_card"},
            "action": {"value": value},
        },
    }


class TestTheEnvelope:
    def test_a_payload_is_decrypted_with_the_key_it_was_encrypted_with(self) -> None:
        assert decrypt_payload(encrypt("héllo 飞书"), ENCRYPT_KEY) == "héllo 飞书"

    @pytest.mark.security
    @pytest.mark.parametrize(
        "bad",
        [None, "", 7, "not base64!", base64.b64encode(b"short").decode(), "A" * 44],
    )
    def test_a_payload_that_is_not_an_encrypted_one_is_refused(self, bad: object) -> None:
        with pytest.raises(FeishuAuthError):
            decrypt_payload(bad, ENCRYPT_KEY)

    @pytest.mark.security
    def test_another_key_does_not_decrypt(self) -> None:
        with pytest.raises(FeishuAuthError):
            decrypt_payload(encrypt('{"a": 1}', "another-key"), ENCRYPT_KEY)

    def test_the_address_check_is_read_as_a_challenge(self) -> None:
        text = json.dumps({"type": "url_verification", "token": "t", "challenge": "c"})
        assert read_envelope(text) == Challenge(token="t", challenge="c")

    @pytest.mark.parametrize(
        "text",
        [
            "{",
            "[]",
            json.dumps({"type": "url_verification", "token": "t"}),
            json.dumps({"schema": "1.0"}),
            json.dumps({"schema": "2.0", "header": {"event_type": "x"}}),
        ],
    )
    def test_anything_else_is_not_an_envelope(self, text: str) -> None:
        with pytest.raises(FeishuProtocolError):
            read_envelope(text)

    def test_an_event_is_read_with_its_header(self) -> None:
        envelope = read_envelope(json.dumps(message_event()))
        assert isinstance(envelope, Envelope)
        assert (envelope.event_type, envelope.app_id, envelope.tenant_key) == (
            "im.message.receive_v1",
            "cli_cn_app",
            "t_cn",
        )


class TestSigning:
    BODY = b'{"encrypt":"abc"}'

    def test_a_request_signed_just_now_with_the_key_is_believed(self) -> None:
        verify_signature(sign(self.BODY), self.BODY, encrypt_key=ENCRYPT_KEY)

    @pytest.mark.security
    def test_a_signature_in_milliseconds_is_read_as_such(self) -> None:
        headers = sign(self.BODY)
        timestamp = str(int(time.time() * 1000))
        headers["x-lark-request-timestamp"] = timestamp
        headers["x-lark-signature"] = hashlib.sha256(
            timestamp.encode() + b"nonce-1" + ENCRYPT_KEY.encode() + self.BODY
        ).hexdigest()
        verify_signature(headers, self.BODY, encrypt_key=ENCRYPT_KEY)

    @pytest.mark.security
    def test_a_changed_body_is_refused(self) -> None:
        with pytest.raises(FeishuAuthError, match="does not match"):
            verify_signature(sign(self.BODY), self.BODY + b" ", encrypt_key=ENCRYPT_KEY)

    @pytest.mark.security
    def test_another_key_is_refused(self) -> None:
        with pytest.raises(FeishuAuthError, match="does not match"):
            verify_signature(sign(self.BODY, key="other"), self.BODY, encrypt_key=ENCRYPT_KEY)

    @pytest.mark.security
    @pytest.mark.parametrize("age", [-1000, 1000])
    def test_a_request_signed_at_another_time_is_refused(self, age: int) -> None:
        with pytest.raises(FeishuAuthError, match="another time"):
            verify_signature(
                sign(self.BODY, at=time.time() - age), self.BODY, encrypt_key=ENCRYPT_KEY
            )

    @pytest.mark.security
    @pytest.mark.parametrize(
        "drop", ["x-lark-request-timestamp", "x-lark-request-nonce", "x-lark-signature"]
    )
    def test_a_request_missing_a_header_is_unsigned(self, drop: str) -> None:
        headers = sign(self.BODY)
        del headers[drop]
        with pytest.raises(FeishuAuthError, match="unsigned"):
            verify_signature(headers, self.BODY, encrypt_key=ENCRYPT_KEY)

    @pytest.mark.security
    def test_a_timestamp_that_is_not_a_number_is_refused(self) -> None:
        headers = {**sign(self.BODY), "x-lark-request-timestamp": "yesterday"}
        with pytest.raises(FeishuAuthError, match="timestamp"):
            verify_signature(headers, self.BODY, encrypt_key=ENCRYPT_KEY)

    @pytest.mark.security
    @pytest.mark.parametrize("given", [None, 5, "", "other"])
    def test_only_the_apps_own_verification_token_is_believed(self, given: object) -> None:
        with pytest.raises(FeishuAuthError):
            verify_token(given, VERIFICATION)
        verify_token(VERIFICATION, VERIFICATION)

    def test_the_adapter_checks_a_signature_with_the_key_it_is_handed(self) -> None:
        adapter = FeishuAdapter()
        body = self.BODY.decode()
        assert adapter.verify_webhook_signature(sign(self.BODY), ENCRYPT_KEY, body) is True
        assert adapter.verify_webhook_signature(sign(self.BODY), "other", body) is False
        assert adapter.verify_webhook_signature(sign(self.BODY), ENCRYPT_KEY) is False


class TestCredentials:
    @pytest.mark.security
    def test_the_two_secrets_travel_in_one_envelope_and_a_rotation_keeps_the_other(self) -> None:
        secrets = FeishuSecrets(SecretStr("s1"), SecretStr("v1"))
        again = FeishuSecrets.decode(secrets.encode())
        assert again.verification_token is not None
        assert (
            again.app_secret.get_secret_value(),
            again.verification_token.get_secret_value(),
        ) == (
            "s1",
            "v1",
        )
        rotated = again.with_changes(app_secret="s2")
        assert rotated.verification_token == SecretStr("v1")
        assert rotated.app_secret.get_secret_value() == "s2"
        assert again.with_changes(verification_token="v2").app_secret.get_secret_value() == "s1"

    @pytest.mark.parametrize(
        "text",
        [
            "nope",
            "[]",
            json.dumps({"v": 9, "app_secret": "s", "verification_token": "v"}),
            json.dumps({"v": 1, "app_secret": "", "verification_token": "v"}),
            json.dumps({"v": 1, "app_secret": "s"}),
        ],
    )
    def test_an_envelope_this_build_cannot_read_is_refused(self, text: str) -> None:
        with pytest.raises(ValueError):
            FeishuSecrets.decode(text)

    def test_credentials_name_their_edition_and_its_host(self) -> None:
        assert CN.host == "https://open.feishu.cn"
        assert INTL.host == "https://open.larksuite.com"
        assert FeishuCredentials.decode(INTL.encode()) == INTL
        assert set(REGION_HOSTS) == {"cn", "intl"}

    @pytest.mark.security
    @pytest.mark.parametrize(
        "text",
        [
            "nope",
            json.dumps({"v": 2, "region": "cn", "app_id": "a", "app_secret": "s"}),
            json.dumps({"v": 1, "region": "eu", "app_id": "a", "app_secret": "s"}),
            json.dumps({"v": 1, "region": "cn", "app_id": "", "app_secret": "s"}),
            json.dumps({"v": 1, "region": "cn", "app_id": "a"}),
            json.dumps({"v": 1, "region": "cn", "app_id": "a", "app_secret": "s"}),
        ],
    )
    def test_credentials_never_default_to_an_edition(self, text: str) -> None:
        with pytest.raises(ValueError):
            FeishuCredentials.decode(text)

    @pytest.mark.security
    def test_a_cache_is_kept_apart_by_edition_app_secret_and_generation(self) -> None:
        keys = {
            CN.cache_key(),
            INTL.cache_key(),
            FeishuCredentials("cn", "cli_other", SecretStr(SECRET), SCOPE).cache_key(),
            FeishuCredentials("cn", "cli_cn_app", SecretStr("rotated"), SCOPE).cache_key(),
            FeishuCredentials(
                "cn", "cli_cn_app", SecretStr(SECRET), SCOPE, cache_scope="g2"
            ).cache_key(),
        }
        assert len(keys) == 5

    @pytest.mark.security
    @pytest.mark.parametrize("changed", ["organization_id", "id", "authorization_generation"])
    def test_the_vaulted_credentials_follow_the_row(self, changed: str) -> None:
        row = ChannelBot(
            id=uuid.uuid4(),
            platform="feishu",
            organization_id=uuid.uuid4(),
            authorization_generation=uuid.uuid4(),
            feishu_region="intl",
            feishu_app_id="cli_intl_app",
            feishu_tenant_key="t_intl",
        )

        def credentials() -> FeishuCredentials:
            sealed = seal_bot_token(
                FeishuSecrets(SecretStr(SECRET), SecretStr("v")).encode(),
                organization_id=row.organization_id,
            )
            row.token_encrypted = sealed.ciphertext
            row.secret_key_version = sealed.key_version
            return FeishuCredentials.decode(unseal_bot_token(row))

        before = credentials()
        assert (before.region, before.app_id) == ("intl", "cli_intl_app")
        assert before.app_secret.get_secret_value() == SECRET
        setattr(row, changed, uuid.uuid4())
        assert credentials().cache_key() != before.cache_key()


class _Feishu:
    """A stand-in for both editions' Open API, recording what an adapter asked."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.created = 0
        self.reply_errors: list[int] = []
        self.create_errors: list[int] = []
        self.fail_after: int | None = None
        self.token_calls = 0
        self.first_token_refused = False
        self.image = b"\xff\xd8\xff\xe0" + b"j" * 40

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path.endswith("/tenant_access_token/internal"):
            self.token_calls += 1
            return httpx.Response(
                200,
                json={"code": 0, "tenant_access_token": f"t-{self.token_calls}", "expire": 7200},
            )
        if (
            self.first_token_refused
            and request.headers["authorization"] == "Bearer t-1"
            and not path.endswith("/info")
        ):
            return httpx.Response(200, json={"code": 99991663, "msg": "token expired"})
        if path.endswith("/bot/v3/info"):
            return httpx.Response(200, json={"code": 0, "bot": {"open_id": "ou_bot"}})
        if "/resources/" in path:
            return httpx.Response(200, content=self.image)
        if path.endswith("/im/v1/images"):
            return httpx.Response(200, json={"code": 0, "data": {"image_key": "img_1"}})
        if path.endswith("/im/v1/files"):
            return httpx.Response(200, json={"code": 0, "data": {"file_key": "file_1"}})
        if request.method == "PATCH":
            return httpx.Response(200, json={"code": 0, "data": {}})
        errors = self.reply_errors if path.endswith("/reply") else self.create_errors
        if errors:
            return httpx.Response(400, json={"code": errors.pop(0), "msg": "refused"})
        if self.fail_after is not None and self.created >= self.fail_after:
            return httpx.Response(500)
        self.created += 1
        return httpx.Response(
            200, json={"code": 0, "data": {"message_id": f"om_new{self.created}"}}
        )

    def api(self) -> list[httpx.Request]:
        return [c for c in self.calls if not c.url.path.endswith("/tenant_access_token/internal")]


def _adapter(feishu: _Feishu) -> FeishuAdapter:
    adapter = FeishuAdapter()
    client = httpx.AsyncClient(transport=httpx.MockTransport(feishu))
    adapter._client = client
    adapter.auth = FeishuAuth(client)
    return adapter


def _body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)


def _card_text(request: httpx.Request) -> str:
    content = json.loads(_body(request)["content"])
    return content["body"]["elements"][0]["content"]


class TestWhoIsSpeaking:
    SENDER = {"region": "cn", "app_id": "cli_a", "tenant_key": "t_1", "open_id": "ou_x"}

    @pytest.mark.security
    def test_the_same_open_id_is_another_person_in_another_edition_app_tenant_or_organization(
        self,
    ) -> None:
        original = user_key(organization_id=ORG, **self.SENDER)
        keys = {
            original,
            user_key(organization_id=ORG, **(self.SENDER | {"region": "intl"})),
            user_key(organization_id=ORG, **(self.SENDER | {"app_id": "cli_b"})),
            user_key(organization_id=ORG, **(self.SENDER | {"tenant_key": "t_2"})),
            user_key(organization_id=uuid.uuid4(), **self.SENDER),
        }
        assert len(keys) == 5 and None not in keys
        assert original == f"fs1:{ORG}:cn:cli_a:t_1:ou_x"

    @pytest.mark.security
    def test_same_native_room_and_root_are_disjoint_across_sources(self) -> None:
        scopes = {
            SCOPE,
            room_scope(ORG, "intl", "cli_cn_app", "t_cn"),
            room_scope(ORG, "cn", "cli_other_app", "t_cn"),
            room_scope(ORG, "cn", "cli_cn_app", "other"),
            room_scope(uuid.uuid4(), "cn", "cli_cn_app", "t_cn"),
        }
        rooms = {
            conversation_key(
                scope=scope,
                chat_type=audience,
                chat_id="oc_same",
                root_id="om_root",
                message_id="om_same",
            )
            for scope in scopes
            for audience in ("p2p", "group")
        }
        assert len(rooms) == 10 and None not in rooms

    @pytest.mark.security
    @pytest.mark.parametrize(
        "change",
        [
            {"region": "eu"},
            {"open_id": "ou_x:evil"},
            {"tenant_key": "t/1"},
            {"app_id": ""},
            {"open_id": "x" * 65},
        ],
    )
    def test_an_id_that_could_forge_another_is_refused(self, change: dict[str, str]) -> None:
        assert user_key(organization_id=ORG, **(self.SENDER | change)) is None

    def test_a_direct_chat_is_one_conversation_and_a_group_thread_is_another(self) -> None:
        kwargs = {"chat_id": "oc_g", "message_id": "om_9"}
        assert (
            conversation_key(scope=SCOPE, chat_type="p2p", root_id="", **kwargs)
            == f"fs1~{SCOPE}~p~oc_g"
        )
        assert (
            conversation_key(scope=SCOPE, chat_type="group", root_id="", **kwargs)
            == f"fs1~{SCOPE}~g~oc_g:om_9"
        )
        assert (
            conversation_key(scope=SCOPE, chat_type="group", root_id="om_1", **kwargs)
            == f"fs1~{SCOPE}~g~oc_g:om_1"
        )
        assert (
            conversation_key(scope=SCOPE, chat_type="topic_group", root_id="om_1", **kwargs)
            == f"fs1~{SCOPE}~g~oc_g:om_1"
        )

    @pytest.mark.security
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"chat_id": "oc:g", "message_id": "om_1", "root_id": ""},
            {"chat_id": "oc_g", "message_id": "", "root_id": ""},
            {"chat_id": "oc_g", "message_id": "om_1", "root_id": "om/1"},
        ],
    )
    def test_an_id_with_a_separator_in_it_keys_no_conversation(
        self, kwargs: dict[str, str]
    ) -> None:
        assert conversation_key(scope=SCOPE, chat_type="group", **kwargs) is None


def _received(event: dict[str, Any]) -> Any:
    envelope = read_envelope(json.dumps(event))
    assert isinstance(envelope, Envelope)
    message = read_message(envelope)
    assert message is not None
    return message


def _incoming(event: dict[str, Any], *, region: str = "cn", bot_open_id: str = "ou_bot") -> Any:
    return FeishuAdapter.parse_message(
        _received(event),
        bot_id=BOT_ID,
        organization_id=ORG,
        region=region,
        bot_open_id=bot_open_id,
    )


class TestReadingAMessage:
    def test_a_group_message_naming_the_bot_is_addressed_to_it(self) -> None:
        incoming = _incoming(
            message_event(
                content={"text": "@_user_1 what is due?"},
                mentions=[{"key": "@_user_1", "id": {"open_id": "ou_bot"}, "name": "Helper"}],
            )
        )
        assert incoming is not None
        assert incoming.text == "what is due?"
        assert incoming.addressed is True
        assert incoming.chat_type == "group"
        assert incoming.platform == "feishu"
        assert incoming.platform_chat_id == f"{GROUP}:om_1"
        assert incoming.platform_user_id == f"fs1:{ORG}:cn:cli_cn_app:t_cn:ou_alice"
        assert incoming.message_id == "om_1"
        assert incoming.sent_at is not None
        assert incoming.broadcast_mention is False

    def test_a_group_message_naming_somebody_else_is_overheard(self) -> None:
        incoming = _incoming(
            message_event(
                content={"text": "@_user_1 please look"},
                mentions=[{"key": "@_user_1", "id": {"open_id": "ou_bob"}, "name": "Bob"}],
            )
        )
        assert incoming is None

    def test_an_at_all_is_a_broadcast_and_not_the_bot_being_named(self) -> None:
        incoming = _incoming(
            message_event(
                content={"text": "@_all stand-up"},
                mentions=[{"key": "@_all", "id": {}, "name": "everyone"}],
            )
        )
        assert incoming is None

    def test_a_direct_chat_is_always_to_the_bot_and_is_the_whole_chat(self) -> None:
        incoming = _incoming(message_event(chat_type="p2p", chat_id="oc_dm"), bot_open_id="")
        assert incoming is not None
        assert (incoming.chat_type, incoming.addressed, incoming.platform_chat_id) == (
            "private",
            True,
            DM,
        )

    def test_a_reply_inside_a_thread_stays_in_that_conversation(self) -> None:
        incoming = _incoming(message_event(root_id="om_root", message_id="om_2"))
        assert incoming is not None
        assert incoming.platform_chat_id == f"{GROUP}:om_root"

    @pytest.mark.security
    def test_the_two_editions_never_share_an_identity_for_the_same_event(self) -> None:
        cn = _incoming(message_event(), region="cn")
        intl = _incoming(message_event(), region="intl")
        assert cn is not None
        assert intl is not None
        assert cn.platform_user_id != intl.platform_user_id

    def test_a_message_from_a_bot_is_not_read(self) -> None:
        envelope = read_envelope(json.dumps(message_event(sender_type="app")))
        assert isinstance(envelope, Envelope)
        assert read_message(envelope) is None

    def test_a_message_without_its_ids_is_not_an_event(self) -> None:
        event = message_event()
        del event["event"]["message"]["chat_id"]
        envelope = read_envelope(json.dumps(event))
        assert isinstance(envelope, Envelope)
        with pytest.raises(FeishuProtocolError):
            read_message(envelope)

    def test_text_that_says_nothing_is_not_a_message(self) -> None:
        assert _incoming(message_event(content={"text": "   "})) is None

    def test_a_kind_of_message_the_bot_does_not_read_is_ignored(self) -> None:
        assert _incoming(message_event(kind="sticker", content={"file_key": "x"})) is None

    def test_content_that_is_not_json_is_ignored(self) -> None:
        event = message_event()
        event["event"]["message"]["content"] = "{"
        assert _incoming(event) is None

    def test_a_rich_text_post_is_read_as_text_with_its_links_and_images(self) -> None:
        post = {
            "title": "Notes",
            "content": [
                [
                    {"tag": "text", "text": "see "},
                    {"tag": "a", "text": "doc", "href": "https://example.com/d"},
                ],
                [{"tag": "img", "image_key": "img_v3_abc"}],
                [{"tag": "code_block", "language": "py", "text": "x = 1"}],
            ],
        }
        for content in (post, {"zh_cn": post}):
            incoming = _incoming(message_event(kind="post", content=content))
            assert incoming is not None
            assert incoming.text.splitlines()[:2] == ["Notes", "see doc (https://example.com/d)"]
            assert "```py\nx = 1\n```" in incoming.text
            (image,) = incoming.attachments
            assert image.handle == "om_1/image/img_v3_abc"

    def test_an_image_is_a_handle_whose_format_is_read_from_its_bytes_later(self) -> None:
        incoming = _incoming(message_event(kind="image", content={"image_key": "img_1"}))
        assert incoming is not None
        (image,) = incoming.attachments
        assert (image.filename, image.mime_type, image.handle) == (
            "image",
            "application/octet-stream",
            "om_1/image/img_1",
        )

    def test_a_voice_message_is_routed_as_audio_with_its_length(self) -> None:
        incoming = _incoming(
            message_event(kind="audio", content={"file_key": "file_v3_a", "duration": 4500})
        )
        assert incoming is not None
        (voice,) = incoming.attachments
        assert voice.mime_type.startswith("audio/")
        assert voice.duration_seconds == 4.5

    def test_a_file_keeps_its_name(self) -> None:
        incoming = _incoming(
            message_event(kind="file", content={"file_key": "file_v3_q", "file_name": "q3.pdf"})
        )
        assert incoming is not None
        assert incoming.attachments[0].filename == "q3.pdf"
        assert incoming.attachments[0].handle == "om_1/file/file_v3_q"

    @pytest.mark.security
    def test_a_resource_key_that_could_escape_its_path_is_dropped(self) -> None:
        incoming = _incoming(
            message_event(kind="file", content={"file_key": "../../x", "file_name": "a"})
        )
        assert incoming is None

    def test_message_body_of_a_post_without_a_bot_name_drops_nothing(self) -> None:
        body = message_body(
            _received(message_event(content={"text": "plain"})), bot_open_id="ou_bot"
        )
        assert body == ("plain", [])


class TestTheCard:
    def test_the_markup_a_card_would_act_on_is_made_inert(self) -> None:
        text = 'x <at id=all></at> <AT user_id="1"> <a href="http://e">y</a> a<b and 1 < 2'
        defused = defuse(text)
        assert "<at" not in defused.lower()
        assert "<a " not in defused
        assert "a<b and 1 < 2" in defused

    def test_a_card_is_version_two_and_updatable_with_the_text_defused(self) -> None:
        parsed = json.loads(card("hello <at id=all></at>"))
        assert parsed["schema"] == "2.0"
        assert parsed["config"] == {"update_multi": True}
        assert "<at" not in parsed["body"]["elements"][0]["content"]

    @pytest.mark.security
    def test_a_button_is_signed_for_its_bot_and_conversation(self) -> None:
        parsed = json.loads(
            card(
                "Send it?",
                [
                    ChannelChoice("Approve", "aos:p:0", style="primary"),
                    ChannelChoice("Deny", "aos:p:1", style="danger"),
                    ChannelChoice("Skip", "aos:p:s"),
                    ChannelChoice("Docs", "x", url="https://example.com"),
                ],
                bot_id=BOT_ID,
                chat_key="oc_g:om_1",
            )
        )
        approve, deny, skip, docs = parsed["body"]["elements"][1:]
        assert [b["type"] for b in (approve, deny, skip)] == ["primary", "danger", "default"]
        assert docs["behaviors"] == [{"type": "open_url", "default_url": "https://example.com"}]
        value = approve["behaviors"][0]["value"]
        assert read_press(BOT_ID, value) == ("aos:p:0", "oc_g:om_1")

    @pytest.mark.security
    def test_a_press_nobody_was_offered_is_not_believed(self) -> None:
        value = press_value(BOT_ID, "oc_g:om_1", "aos:p:0")
        other_bot = "22222222-2222-2222-2222-222222222222"
        assert read_press(other_bot, value) is None
        assert read_press(BOT_ID, {**value, "c": "oc_other:om_1"}) is None
        assert read_press(BOT_ID, {**value, "v": "aos:p:1"}) is None
        assert read_press(BOT_ID, {"v": "aos:p:0"}) is None
        assert read_press(BOT_ID, {}) is None

    def test_a_long_answer_is_cut_at_a_line_break(self) -> None:
        text = ("a" * 3000 + "\n") * 3
        pieces = chunks(text)
        assert "".join(pieces) == text
        assert all(len(piece) <= MESSAGE_LIMIT_CHARS for piece in pieces)
        assert pieces[0].endswith("\n")
        assert chunks("short") == ["short"]


class TestAPressOnACard:
    def _press(self, value: dict[str, str], **kwargs: Any) -> IncomingPress | None:
        envelope = read_envelope(json.dumps(card_event(value, **kwargs)))
        assert isinstance(envelope, Envelope)
        return FeishuAdapter.parse_press(
            read_card_callback(envelope), bot_id=BOT_ID, organization_id=ORG, region="cn"
        )

    def test_the_person_who_pressed_is_the_one_the_decision_is_recorded_against(self) -> None:
        press = self._press(press_value(BOT_ID, f"{GROUP}:om_1", "aos:p:0"), open_id="ou_carol")
        assert press is not None
        assert press.platform_user_id == f"fs1:{ORG}:cn:cli_cn_app:t_cn:ou_carol"
        assert (press.platform_chat_id, press.value, press.message_id) == (
            f"{GROUP}:om_1",
            "aos:p:0",
            "om_card",
        )
        assert press.delivery_id is not None

    @pytest.mark.security
    def test_a_signed_value_pressed_in_another_chat_is_not_taken(self) -> None:
        value = press_value(BOT_ID, f"{GROUP}:om_1", "aos:p:0")
        assert self._press(value, chat_id="oc_elsewhere") is None

    @pytest.mark.security
    def test_a_value_the_bot_did_not_draw_is_not_taken(self) -> None:
        assert self._press({"v": "aos:p:0", "c": f"{GROUP}:om_1", "s": "forged"}) is None

    def test_a_callback_naming_no_presser_or_card_is_unreadable(self) -> None:
        event = card_event({})
        del event["event"]["operator"]
        envelope = read_envelope(json.dumps(event))
        assert isinstance(envelope, Envelope)
        with pytest.raises(FeishuProtocolError):
            read_card_callback(envelope)

    def test_a_press_matches_only_the_conversation_its_prompt_was_posted_in(self) -> None:
        press = IncomingPress("feishu", BOT_ID, "u", "oc_g:om_1", "aos:p:0")
        adapter = FeishuAdapter()
        assert adapter.press_matches_chat(press, "oc_g:om_1") is True
        assert adapter.press_matches_chat(press, "oc_g:om_2") is False


class TestAnswering:
    async def test_each_edition_is_called_at_its_own_host(self) -> None:
        for credentials, host in ((CN, "open.feishu.cn"), (INTL, "open.larksuite.com")):
            feishu = _Feishu()
            room = f"fs1~{credentials.room_scope}~p~oc_dm"
            await _adapter(feishu).send_message(credentials.encode(), OutgoingMessage(room, "hi"))
            assert {call.url.host for call in feishu.calls} == {host}

    async def test_a_reply_goes_into_the_thread_of_its_root_message(self) -> None:
        feishu = _Feishu()
        message_id = await _adapter(feishu).send_message(
            CN.encode(), OutgoingMessage(f"{GROUP}:om_root", "**done**")
        )
        (post,) = feishu.api()
        assert message_id == "om_new1"
        assert post.url.path == "/open-apis/im/v1/messages/om_root/reply"
        assert _body(post)["reply_in_thread"] is True
        assert _body(post)["msg_type"] == "interactive"
        assert _card_text(post) == "**done**"
        assert post.headers["authorization"] == "Bearer t-1"

    async def test_a_direct_chat_is_posted_to_the_chat(self) -> None:
        feishu = _Feishu()
        await _adapter(feishu).send_message(CN.encode(), OutgoingMessage(DM, "hi"))
        (post,) = feishu.api()
        assert post.url.path == "/open-apis/im/v1/messages"
        assert post.url.params["receive_id_type"] == "chat_id"
        assert _body(post)["receive_id"] == "oc_dm"

    @pytest.mark.parametrize("code", [230071, 230011, 231003])
    async def test_an_unavailable_thread_never_posts_to_the_room(self, code: int) -> None:
        feishu = _Feishu()
        feishu.reply_errors = [code]
        with pytest.raises(FeishuApiError):
            await _adapter(feishu).send_message(
                CN.encode(), OutgoingMessage(f"{GROUP}:om_root", "hi")
            )
        (reply,) = feishu.api()
        assert reply.url.path.endswith("/om_root/reply")
        assert _body(reply)["reply_in_thread"] is True

    async def test_any_other_refusal_is_raised_with_the_platforms_own_code(self) -> None:
        feishu = _Feishu()
        feishu.reply_errors = [230002]
        with pytest.raises(FeishuApiError) as refused:
            await _adapter(feishu).send_message(CN.encode(), OutgoingMessage(f"{GROUP}:om_r", "hi"))
        assert refused.value.code == 230002

    async def test_an_expired_token_is_replaced_once_and_the_call_made_again(self) -> None:
        feishu = _Feishu()
        feishu.first_token_refused = True
        await _adapter(feishu).send_message(CN.encode(), OutgoingMessage(DM, "hi"))
        assert feishu.token_calls == 2
        assert feishu.api()[-1].headers["authorization"] == "Bearer t-2"

    async def test_the_token_is_minted_once_and_shared(self) -> None:
        feishu = _Feishu()
        adapter = _adapter(feishu)
        await adapter.send_message(CN.encode(), OutgoingMessage(DM, "a"))
        await adapter.send_message(CN.encode(), OutgoingMessage(DM, "b"))
        assert feishu.token_calls == 1

    @pytest.mark.security
    async def test_a_refused_app_secret_is_named_by_code_and_never_by_value(self) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            return httpx.Response(400, json={"code": 10003, "msg": "invalid param"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
        with pytest.raises(FeishuApiError) as refused:
            await FeishuAuth(client).tenant_token(CN)
        assert refused.value.code == 10003
        assert SECRET not in str(refused.value)

    async def test_a_long_reply_is_split_and_a_retry_of_a_piece_is_the_same_message(self) -> None:
        feishu = _Feishu()
        await _adapter(feishu).send_message(
            CN.encode(),
            OutgoingMessage(DM, "x" * (MESSAGE_LIMIT_CHARS + 10), run_id="run-1"),
        )
        first, second = feishu.api()
        assert _body(first)["uuid"] != _body(second)["uuid"]
        again = _Feishu()
        await _adapter(again).send_message(
            CN.encode(),
            OutgoingMessage(DM, "x" * (MESSAGE_LIMIT_CHARS + 10), run_id="run-1"),
        )
        assert _body(again.api()[0])["uuid"] == _body(first)["uuid"]

    async def test_a_reply_with_no_run_is_not_deduplicated(self) -> None:
        feishu = _Feishu()
        await _adapter(feishu).send_message(CN.encode(), OutgoingMessage(DM, "hi"))
        assert "uuid" not in _body(feishu.api()[0])

    async def test_a_reply_that_stops_partway_says_so_rather_than_posting_again(self) -> None:
        feishu = _Feishu()
        feishu.fail_after = 1
        with pytest.raises(PartlyDelivered) as caught:
            await _adapter(feishu).send_message(
                CN.encode(), OutgoingMessage(DM, "x" * (MESSAGE_LIMIT_CHARS * 2))
            )
        assert caught.value.details == {"platform": "feishu", "delivered": 1, "pieces": 2}

    async def test_a_reply_that_never_arrived_raises_as_itself(self) -> None:
        feishu = _Feishu()
        feishu.fail_after = 0
        with pytest.raises(FeishuApiError):
            await _adapter(feishu).send_message(CN.encode(), OutgoingMessage(DM, "hi"))

    async def test_an_unreadable_credential_is_a_bot_that_is_not_configured(self) -> None:
        with pytest.raises(ChannelNotConfigured):
            await _adapter(_Feishu()).send_message("nope", OutgoingMessage(DM, "hi"))

    async def test_a_chart_and_a_file_are_uploaded_then_posted(self) -> None:
        feishu = _Feishu()
        await _adapter(feishu).send_message(
            CN.encode(),
            OutgoingMessage(
                DM,
                "here",
                image_png=b"png",
                attachments=[OutgoingAttachment("report.pdf", b"%PDF", "application/pdf")],
            ),
        )
        paths = [call.url.path.rsplit("/", 1)[-1] for call in feishu.api()]
        assert paths == ["messages", "images", "messages", "files", "messages"]
        image_post, file_post = feishu.api()[2], feishu.api()[4]
        assert (_body(image_post)["msg_type"], json.loads(_body(image_post)["content"])) == (
            "image",
            {"image_key": "img_1"},
        )
        assert (_body(file_post)["msg_type"], json.loads(_body(file_post)["content"])) == (
            "file",
            {"file_key": "file_1"},
        )
        assert b'name="file_type"' in feishu.api()[3].content
        assert b"\r\n\r\npdf\r\n" in feishu.api()[3].content

    @pytest.mark.parametrize("credentials", [CN, INTL], ids=["feishu", "lark"])
    @pytest.mark.parametrize(
        ("filename", "mime_type", "data", "kind", "key"),
        [
            ("diagram.svg", "image/svg+xml", b"<svg/>", "file", "file_1"),
            ("photo.avif", "image/avif", b"avif", "file", "file_1"),
            ("chart.png", "image/png", b"123456", "image", "img_1"),
            ("large.png", "image/png", b"1234567", "file", "file_1"),
        ],
    )
    async def test_only_supported_images_within_the_limit_use_image_upload(
        self,
        credentials: FeishuCredentials,
        filename: str,
        mime_type: str,
        data: bytes,
        kind: str,
        key: str,
    ) -> None:
        feishu = _Feishu()
        room = f"fs1~{credentials.room_scope}~p~oc_dm"
        attachment = OutgoingAttachment(filename, data, mime_type)
        with patch("app.services.channels.feishu.IMAGE_LIMIT_BYTES", 6):
            await _adapter(feishu).send_message(
                credentials.encode(), OutgoingMessage(room, "", attachments=[attachment])
            )
        upload, post = feishu.api()
        assert str(upload.url) == f"{credentials.host}/open-apis/im/v1/{kind}s"
        assert f'name="{kind}"; filename="{filename}"'.encode() in upload.content
        assert f"Content-Type: {mime_type}\r\n\r\n".encode() + data + b"\r\n" in upload.content
        if kind == "file":
            assert b"\r\n\r\nstream\r\n" in upload.content
        assert _body(post)["msg_type"] == kind
        assert json.loads(_body(post)["content"]) == {f"{kind}_key": key}

    async def test_a_file_too_large_to_upload_is_named_in_the_reply(self) -> None:
        feishu = _Feishu()
        with patch("app.services.channels.feishu.FILE_LIMIT_BYTES", 3):
            await _adapter(feishu).send_message(
                CN.encode(),
                OutgoingMessage(DM, "", attachments=[OutgoingAttachment("big.bin", b"1234")]),
            )
        (post,) = feishu.api()
        assert "big.bin" in _card_text(post)

    async def test_an_answer_is_written_into_its_card_and_continued_when_long(self) -> None:
        feishu = _Feishu()
        adapter = _adapter(feishu)
        handle = await adapter.begin_reply(CN.encode(), OutgoingMessage(f"{GROUP}:om_r", ""))
        assert handle == "om_new1"
        assert (
            await adapter.update_reply(
                CN.encode(), OutgoingMessage(f"{GROUP}:om_r", "part"), handle
            )
            is None
        )
        last = await adapter.update_reply(
            CN.encode(),
            OutgoingMessage(f"{GROUP}:om_r", "y" * (MESSAGE_LIMIT_CHARS + 5), final=True),
            handle,
        )
        begin, partial, final, rest = feishu.api()
        assert _card_text(begin) == "…"
        assert partial.method == "PATCH"
        assert partial.url.path == "/open-apis/im/v1/messages/om_new1"
        assert final.method == "PATCH"
        assert rest.url.path.endswith("/om_r/reply")
        assert last == "om_new2"

    async def test_an_unfinished_answer_shows_only_what_one_card_can(self) -> None:
        feishu = _Feishu()
        adapter = _adapter(feishu)
        await adapter.update_reply(
            CN.encode(), OutgoingMessage(DM, "z" * (MESSAGE_LIMIT_CHARS * 2)), "om_1"
        )
        (patch_call,) = feishu.api()
        assert len(_card_text(patch_call)) == MESSAGE_LIMIT_CHARS

    @pytest.mark.parametrize("delivered", [1, 2])
    async def test_a_failed_continuation_does_not_repeat_the_final_edit(
        self, delivered: int
    ) -> None:
        feishu = _Feishu()
        feishu.fail_after = delivered - 1
        adapter = _adapter(feishu)
        with pytest.raises(PartlyDelivered) as caught:
            await adapter.update_reply(
                CN.encode(),
                OutgoingMessage(DM, "y" * (MESSAGE_LIMIT_CHARS * 3), final=True),
                "om_1",
            )
        assert caught.value.details == {
            "platform": "feishu",
            "delivered": delivered,
            "pieces": 3,
        }

    @pytest.mark.security
    async def test_a_handle_that_is_not_a_message_id_is_refused(self) -> None:
        feishu = _Feishu()
        with pytest.raises(ValueError, match="Feishu id"):
            await _adapter(feishu).update_reply(CN.encode(), OutgoingMessage(DM, "x"), "../../x")
        assert feishu.api() == []

    async def test_a_prompt_is_a_card_and_a_press_replaces_it(self) -> None:
        feishu = _Feishu()
        adapter = _adapter(feishu)
        await adapter.send_prompt(
            CN.encode(),
            PromptMessage(
                platform_chat_id=f"{GROUP}:om_r",
                text="Send <it>?",
                choices=[ChannelChoice("Approve", "aos:p:0", style="primary")],
                bot_id=BOT_ID,
            ),
        )
        elements = json.loads(_body(feishu.api()[0])["content"])["body"]["elements"]
        assert read_press(BOT_ID, elements[1]["behaviors"][0]["value"]) == (
            "aos:p:0",
            f"{GROUP}:om_r",
        )
        press = IncomingPress(
            "feishu", BOT_ID, "u", f"{GROUP}:om_r", "aos:p:0", message_id="om_card"
        )
        await adapter.settle_prompt(CN.encode(), press, "Approved")
        settle = feishu.api()[1]
        assert settle.method == "PATCH"
        assert settle.url.path.endswith("/om_card")
        assert len(json.loads(_body(settle)["content"])["body"]["elements"]) == 1

    async def test_a_press_with_no_card_named_changes_nothing(self) -> None:
        feishu = _Feishu()
        await _adapter(feishu).settle_prompt(
            CN.encode(), IncomingPress("feishu", BOT_ID, "u", "oc_g", "aos:p:0"), "Approved"
        )
        assert feishu.calls == []


class TestTheBotsOwnIdentity:
    async def test_it_is_asked_once_an_hour_and_kept_apart_by_app(self) -> None:
        feishu = _Feishu()
        adapter = _adapter(feishu)
        assert await adapter.bot_open_id(CN.encode()) == "ou_bot"
        assert await adapter.bot_open_id(CN.encode()) == "ou_bot"
        await adapter.bot_open_id(INTL.encode())
        info = [call for call in feishu.api() if call.url.path.endswith("/bot/v3/info")]
        assert len(info) == 2

    async def test_an_app_with_no_bot_capability_says_so(self) -> None:
        def no_bot(request: httpx.Request) -> httpx.Response:
            if "tenant_access_token" in request.url.path:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "t", "expire": 60}
                )
            return httpx.Response(200, json={"code": 0, "bot": {}})

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(no_bot))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        with pytest.raises(FeishuApiError, match="bot capability"):
            await adapter.bot_open_id(CN.encode())


class TestFilesSentToTheBot:
    async def test_a_file_is_fetched_through_its_messages_resource(self) -> None:
        feishu = _Feishu()
        feishu.image = b"file-bytes"
        content = await _adapter(feishu).download_attachment(
            CN.encode(), IncomingAttachment("q3.pdf", "application/pdf", 0, "om_1/file/file_v3_q")
        )
        (get,) = feishu.api()
        assert content == b"file-bytes"
        assert get.url.path == "/open-apis/im/v1/messages/om_1/resources/file_v3_q"
        assert get.url.params["type"] == "file"

    @pytest.mark.security
    @pytest.mark.parametrize(
        "handle", ["", "https://evil.example/x", "../secrets", "om_1/file/../../x", "om_1/video/k"]
    )
    async def test_a_handle_this_adapter_did_not_make_is_never_fetched(self, handle: str) -> None:
        feishu = _Feishu()
        with pytest.raises(ValueError):
            await _adapter(feishu).download_attachment(
                CN.encode(), IncomingAttachment("x", "text/plain", 0, handle)
            )
        assert feishu.api() == []

    async def test_a_file_past_the_ceiling_is_abandoned(self) -> None:
        with pytest.raises(ValueError, match="larger than 3 bytes"):
            await _adapter(_Feishu()).download_attachment(
                CN.encode(),
                IncomingAttachment("x", "text/plain", 0, "om_1/file/k"),
                max_bytes=3,
            )

    async def test_the_download_ceiling_is_the_larger_of_what_either_caller_takes(self) -> None:
        feishu = _Feishu()
        with (
            patch("app.services.channels.feishu._download_ceiling", return_value=3),
            pytest.raises(ValueError, match="larger than 3 bytes"),
        ):
            await _adapter(feishu).download_attachment(
                CN.encode(), IncomingAttachment("x", "text/plain", 0, "om_1/file/k")
            )

    async def test_an_image_is_typed_from_its_first_bytes_not_guessed(self) -> None:
        feishu = _Feishu()
        incoming = _incoming(message_event(kind="image", content={"image_key": "img_1"}))
        assert incoming is not None
        (described,) = await _adapter(feishu).describe_attachments(
            CN.encode(), incoming.attachments
        )
        assert (described.mime_type, described.filename) == ("image/jpeg", "image.jpg")

    async def test_an_image_that_cannot_be_typed_stays_an_untyped_file(self) -> None:
        feishu = _Feishu()
        feishu.image = b"not an image at all"
        attachment = IncomingAttachment("image", "application/octet-stream", 0, "om_1/image/img_1")
        assert await _adapter(feishu).describe_attachments(CN.encode(), [attachment]) == [
            attachment
        ]

    async def test_only_untyped_images_are_looked_at(self) -> None:
        feishu = _Feishu()
        files = [
            IncomingAttachment("a.pdf", "application/pdf", 0, "om_1/file/k"),
            IncomingAttachment("image.png", "image/png", 0, "om_1/image/k"),
        ]
        assert await _adapter(feishu).describe_attachments(CN.encode(), files) == files
        assert feishu.api() == []

    async def test_an_image_the_platform_will_not_serve_stays_untyped(self) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            if "tenant_access_token" in request.url.path:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "t", "expire": 60}
                )
            return httpx.Response(403)

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        attachment = IncomingAttachment("image", "application/octet-stream", 0, "om_1/image/img_1")
        assert await adapter.describe_attachments(CN.encode(), [attachment]) == [attachment]


class TestNothingToPoll:
    def test_a_mismatched_registry_entry_is_not_a_feishu_adapter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(_adapters, "feishu", MagicMock())
        with pytest.raises(TypeError, match="not the Feishu adapter"):
            feishu_adapter()

    @pytest.mark.security
    async def test_the_address_is_set_by_hand_and_no_payload_can_make_a_message(self) -> None:
        adapter = FeishuAdapter()
        with pytest.raises(ChannelNotConfigured):
            await adapter.start_polling("b", CN.encode())
        await adapter.stop_polling("b")
        assert await adapter.register_webhook(CN.encode(), "https://x/y", None) is False
        assert await adapter.delete_webhook(CN.encode()) is False
        assert adapter.parse_incoming(message_event(), "bot") is None
        await adapter.aclose()

    def test_a_worker_registers_the_adapter_when_the_api_has_not(self) -> None:

        _adapters.pop("feishu", None)
        assert feishu_adapter() is feishu_adapter()


def _bot(**overrides: Any) -> MagicMock:
    bot = MagicMock(
        id=uuid.UUID(BOT_ID),
        organization_id=ORG,
        platform="feishu",
        feishu_region="cn",
        feishu_app_id="cli_cn_app",
        feishu_tenant_key="t_cn",
        webhook_mode=True,
    )
    for field, value in overrides.items():
        setattr(bot, field, value)
    return bot


async def _stream(raw: bytes) -> AsyncIterator[bytes]:
    yield raw


async def _post(
    plain: dict[str, Any] | None,
    *,
    bot: MagicMock | None = None,
    raw: bytes | None = None,
    headers: Callable[[bytes], dict[str, str]] = sign,
    encrypt_key: str | None = ENCRYPT_KEY,
    verification_token: str | None = VERIFICATION,
    lookup: Any = "ou_bot",
    content_length: str | None = None,
) -> tuple[Any, MagicMock, MagicMock, AsyncMock]:
    bot = _bot() if bot is None else bot
    adapter = FeishuAdapter()
    lookup_id = (
        AsyncMock(side_effect=lookup)
        if isinstance(lookup, Exception)
        else AsyncMock(return_value=lookup)
    )
    if raw is None:
        assert plain is not None
        raw = json.dumps({"encrypt": encrypt(json.dumps(plain))}).encode()
    service = MagicMock(find_active=AsyncMock(return_value=bot), queue_message=AsyncMock())
    request = MagicMock(
        headers={**headers(raw), **({"content-length": content_length} if content_length else {})}
    )
    request.stream = lambda: _stream(raw)
    secrets = FeishuSecrets(
        SecretStr(SECRET), SecretStr(verification_token) if verification_token else None
    )
    with (
        patch.object(adapter, "bot_open_id", lookup_id),
        patch(f"{INBOUND}.feishu_adapter", return_value=adapter),
        patch(f"{INBOUND}.unseal_webhook_secret", return_value=encrypt_key),
        patch(f"{INBOUND}.unseal_feishu_secrets", return_value=secrets),
        patch(f"{INBOUND}.unseal_bot_token", return_value=CN.encode()),
        patch(f"{INBOUND}.queue_card_press") as queued_press,
    ):
        answered = await feishu_events(uuid.UUID(BOT_ID), request, service)
    await adapter.aclose()
    return answered, service, queued_press, lookup_id


class TestTheEndpoint:
    @pytest.mark.security
    async def test_a_webhook_requires_both_stored_and_incoming_tokens(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(message_event(), verification_token=None)
        assert refused.value.status_code == 401
        event = message_event()
        del event["header"]["token"]
        with pytest.raises(FeishuProtocolError):
            read_envelope(json.dumps(event))

    async def test_the_address_check_is_answered_with_its_challenge_alone(self) -> None:
        answered, service, _, _ = await _post(
            {"type": "url_verification", "token": VERIFICATION, "challenge": "abc"},
            headers=lambda _raw: {},
        )
        assert answered == {"challenge": "abc"}
        service.queue_message.assert_not_awaited()

    @pytest.mark.security
    async def test_an_address_check_with_another_token_is_refused(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(
                {"type": "url_verification", "token": "guess", "challenge": "abc"},
                headers=lambda _raw: {},
            )
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_a_body_that_is_not_encrypted_is_refused_however_it_is_signed(self) -> None:
        raw = json.dumps(message_event()).encode()
        with pytest.raises(HTTPException) as refused:
            await _post(None, raw=raw)
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_a_body_encrypted_with_another_key_is_refused(self) -> None:
        raw = json.dumps({"encrypt": encrypt(json.dumps(message_event()), "other")}).encode()
        with pytest.raises(HTTPException) as refused:
            await _post(None, raw=raw)
        assert refused.value.status_code == 401

    @pytest.mark.security
    @pytest.mark.parametrize(
        "headers",
        [
            lambda raw: {},
            lambda raw: sign(raw, key="other"),
            lambda raw: sign(raw, at=time.time() - 3600),
        ],
    )
    async def test_an_event_that_is_not_signed_for_now_with_the_key_is_refused(
        self, headers: Callable[[bytes], dict[str, str]]
    ) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(message_event(), headers=headers)
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_an_event_carrying_another_verification_token_is_refused(self) -> None:
        event = message_event()
        event["header"]["token"] = "another"
        with pytest.raises(HTTPException) as refused:
            await _post(event)
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_an_event_for_another_app_is_refused(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(message_event(app_id="cli_other"))
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_a_bot_with_no_encrypt_key_refuses_everything(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(message_event(), encrypt_key=None)
        assert refused.value.status_code == 401

    @pytest.mark.security
    async def test_a_refusal_leaves_the_reason_but_never_the_payload_out_of_the_logs(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level("WARNING", logger=INBOUND), pytest.raises(HTTPException):
            await _post(message_event(), headers=lambda raw: sign(raw, key="other"))
        [record] = [r for r in caplog.records if r.getMessage() == "feishu_event_refused"]
        assert record.__dict__["reason"] == "signature_mismatch"
        assert record.__dict__["bot_id"] == BOT_ID
        assert ENCRYPT_KEY not in str(record.__dict__)

    async def test_an_unknown_bot_answers_empty(self) -> None:
        service = MagicMock(find_active=AsyncMock(return_value=None))
        request = MagicMock(headers={})
        request.stream = lambda: _stream(b"{}")
        assert await feishu_events(uuid.UUID(BOT_ID), request, service) == {}

    @pytest.mark.security
    @pytest.mark.parametrize("change", [{"platform": "slack"}, {"feishu_region": None}])
    async def test_a_bot_that_is_not_a_configured_feishu_bot_is_refused(
        self, change: dict[str, Any]
    ) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(message_event(), bot=_bot(**change))
        assert refused.value.status_code == 403

    @pytest.mark.security
    async def test_a_body_past_the_limit_is_refused_before_it_is_read(self) -> None:
        with pytest.raises(HTTPException) as refused:
            await _post(None, raw=b"{}", content_length="99999999")
        assert refused.value.status_code == 413

    @pytest.mark.security
    async def test_a_body_that_is_not_json_is_a_bad_request(self) -> None:
        for raw in (b"{", b"[]"):
            with pytest.raises(HTTPException) as refused:
                await _post(None, raw=raw)
            assert refused.value.status_code == 400

    async def test_a_group_message_is_queued_with_the_bots_identity_asked_of_feishu(self) -> None:
        answered, service, _, lookup = await _post(
            message_event(
                content={"text": "@_user_1 hi"},
                mentions=[{"key": "@_user_1", "id": {"open_id": "ou_bot"}, "name": "Helper"}],
            )
        )
        assert answered == {}
        (bot, queued) = service.queue_message.await_args.args
        assert queued.text == "hi"
        assert queued.addressed is True
        assert queued.platform_user_id == f"fs1:{ORG}:cn:cli_cn_app:t_cn:ou_alice"
        lookup.assert_awaited_once()

    async def test_a_direct_message_needs_no_lookup(self) -> None:
        _, service, _, lookup = await _post(message_event(chat_type="p2p", chat_id="oc_dm"))
        service.queue_message.assert_awaited_once()
        lookup.assert_not_awaited()

    @pytest.mark.parametrize(
        "failure", [TimeoutError(), httpx.ConnectError("x"), FeishuApiError(1, "x")]
    )
    async def test_when_the_bots_identity_is_unknown_feishu_is_asked_to_deliver_again(
        self, failure: Exception
    ) -> None:
        with pytest.raises(HTTPException) as retry:
            await _post(message_event(), lookup=failure)
        assert retry.value.status_code == 503

    async def test_a_message_from_a_bot_or_one_with_nothing_to_say_is_not_queued(self) -> None:
        for event in (message_event(sender_type="app"), message_event(content={"text": ""})):
            _, service, _, _ = await _post(event)
            service.queue_message.assert_not_awaited()

    async def test_a_press_is_admitted_before_acknowledgement(self) -> None:
        value = press_value(BOT_ID, f"{GROUP}:om_1", "aos:p:0")
        answered, _, queued_press, _ = await _post(card_event(value))
        assert answered == {}
        assert queued_press.await_args.args[2].message_id == "om_card"

    async def test_a_click_that_is_not_ours_starts_nothing(self) -> None:
        _, _, queued_press, _ = await _post(card_event({"v": "x"}))
        queued_press.assert_not_called()

    async def test_an_authenticated_callback_missing_its_ids_is_acknowledged_not_retried(
        self,
    ) -> None:
        event = card_event({})
        del event["event"]["context"]
        answered, _, queued_press, _ = await _post(event)
        assert answered == {}
        queued_press.assert_not_called()

    async def test_an_event_this_bot_does_not_answer_needs_no_answer(self) -> None:
        event = message_event()
        event["header"]["event_type"] = "im.chat.member.bot.added_v1"
        answered, service, queued_press, _ = await _post(event)
        assert answered == {}
        service.queue_message.assert_not_awaited()
        queued_press.assert_not_called()

    async def test_an_unsupported_envelope_is_not_admitted(self) -> None:
        with pytest.raises(HTTPException) as caught:
            await _post({"schema": "1.0", "x": 1})
        assert caught.value.status_code == 400

    @pytest.mark.security
    async def test_wrong_tenant_messages_and_cards_are_refused(self) -> None:
        for event in (message_event(tenant="other"), card_event({}, tenant="other")):
            with pytest.raises(HTTPException) as caught:
                await _post(event)
            assert caught.value.status_code == 401

    @pytest.mark.security
    async def test_a_failed_signature_never_reaches_decryption(self) -> None:
        with patch(f"{INBOUND}.decrypt_payload") as decrypt, pytest.raises(HTTPException) as caught:
            await _post(message_event(), headers=lambda raw: sign(raw, key="other"))
        assert caught.value.status_code == 401
        decrypt.assert_not_called()

    async def test_group_bystanders_do_not_enter_the_queue(self) -> None:
        for mentions in ([], [{"key": "@_user_1", "id": {"open_id": "ou_other"}}]):
            _, service, _, _ = await _post(
                message_event(mentions=mentions, content={"text": "@sales help"})
            )
            service.queue_message.assert_not_awaited()

    async def test_a_signed_address_check_cannot_admit_work(self) -> None:
        answered, service, queued, _ = await _post(
            {"type": "url_verification", "challenge": "check", "token": VERIFICATION}
        )
        assert answered == {"challenge": "check"}
        service.queue_message.assert_not_awaited()
        queued.assert_not_awaited()

    @pytest.mark.security
    async def test_a_signed_button_with_a_foreign_destination_is_ignored(self) -> None:
        for key, value in (("oc_group:om_1", "aos:p:0"), (f"{GROUP}:om_1", "unexpected")):
            _, _, queued, _ = await _post(card_event(press_value(BOT_ID, key, value)))
            queued.assert_not_awaited()

    def test_topic_identifiers_are_not_reply_anchors(self) -> None:
        event = message_event()
        message = event["event"]["message"]
        message["thread_id"] = "omt_topic"
        assert _incoming(event) is None
        message["root_id"] = "om_first"
        assert _incoming(event).platform_chat_id == f"{GROUP}:om_first"
        assert _incoming(event, region="intl").platform_chat_id != f"{GROUP}:om_first"

    @pytest.mark.security
    async def test_different_tenant_cannot_receive_a_stored_reply(self) -> None:
        for target in (GROUP, "fs1~foreign~p~oc_dm", f"fs1~{INTL.room_scope}~g~oc_group:om_root"):
            feishu = _Feishu()
            with pytest.raises(ValueError):
                await _adapter(feishu).send_message(CN.encode(), OutgoingMessage(target, "hello"))
            assert not feishu.calls


class TestRegisteringABot:
    FIELDS: dict[str, str] = {
        "platform": "feishu",
        "name": "Helper",
        "token": SECRET,
        "feishu_region": "cn",
        "feishu_app_id": "cli_cn_app",
        "feishu_tenant_key": "t_cn",
        "feishu_verification_token": VERIFICATION,
        "webhook_secret": ENCRYPT_KEY,
    }

    @pytest.mark.security
    def test_socket_refuses_webhook_credentials(self) -> None:
        with pytest.raises(ValidationError, match="takes no webhook"):
            ChannelBotCreate.model_validate({**self.FIELDS, "webhook_mode": False})

    def test_legacy_registration_with_hook_credentials_keeps_webhook_mode(self) -> None:
        for region in ("cn", "intl"):
            data = ChannelBotCreate.model_validate({**self.FIELDS, "feishu_region": region})
            assert data.webhook_mode is True
            assert data.feishu_region == region

    @pytest.mark.parametrize(
        "missing",
        [
            "feishu_tenant_key",
            "feishu_region",
            "feishu_app_id",
            "feishu_verification_token",
            "webhook_secret",
        ],
    )
    def test_each_piece_of_the_registration_is_required(self, missing: str) -> None:
        fields = {key: value for key, value in self.FIELDS.items() if key != missing}
        with pytest.raises(ValidationError, match="needs its region"):
            ChannelBotCreate.model_validate(fields)

    def test_an_edition_that_does_not_exist_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            ChannelBotCreate.model_validate({**self.FIELDS, "feishu_region": "eu"})

    @pytest.mark.parametrize(
        ("field", "value", "match"),
        [
            ("webhook_url", "https://other.example", "endpoint displayed"),
            ("api_base_url", "https://other.example", "one address for everybody"),
        ],
    )
    def test_the_address_follows_from_the_edition_and_the_endpoint_is_ours(
        self, field: str, value: str, match: str
    ) -> None:
        with pytest.raises(ValidationError, match=match):
            ChannelBotCreate.model_validate({**self.FIELDS, field: value})

    def test_another_platform_takes_none_of_it(self) -> None:
        with pytest.raises(ValidationError, match="are for a Feishu bot"):
            ChannelBotCreate(platform="telegram", name="t", token="t" * 12, feishu_region="cn")

    @pytest.mark.security
    def test_both_secrets_are_sealed_as_one_envelope(self) -> None:
        sealed = ChannelBotService._feishu_secrets(ChannelBotCreate.model_validate(self.FIELDS))
        secrets = FeishuSecrets.decode(sealed)
        assert secrets.app_secret.get_secret_value() == SECRET
        assert secrets.verification_token == SecretStr(VERIFICATION)

    @pytest.mark.security
    def test_an_app_secret_keeps_the_500_character_limit(self) -> None:
        data = ChannelBotCreate.model_validate({**self.FIELDS, "token": "s" * 501})
        with pytest.raises(BadRequestError):
            ChannelBotService._feishu_secrets(data)

    def _stored(self) -> MagicMock:
        return _bot()

    @pytest.mark.security
    def test_rotating_the_app_secret_keeps_the_verification_token(self) -> None:
        update: dict[str, object] = {"token": "new-secret-123"}
        with patch(
            "app.services.channel_bot.unseal_feishu_secrets",
            return_value=FeishuSecrets(SecretStr("old"), SecretStr("keep-me-123")),
        ):
            ChannelBotService._feishu_update(self._stored(), update)
        assert isinstance(update["token"], str)
        kept = FeishuSecrets.decode(update["token"])
        assert kept.app_secret.get_secret_value() == "new-secret-123"
        assert kept.verification_token == SecretStr("keep-me-123")

    @pytest.mark.security
    def test_rotating_the_verification_token_keeps_the_app_secret(self) -> None:
        update: dict[str, object] = {"feishu_verification_token": SecretStr("new-verify-123")}
        with patch(
            "app.services.channel_bot.unseal_feishu_secrets",
            return_value=FeishuSecrets(SecretStr("keep-secret"), SecretStr("old")),
        ):
            ChannelBotService._feishu_update(self._stored(), update)
        assert "feishu_verification_token" not in update
        assert isinstance(update["token"], str)
        kept = FeishuSecrets.decode(update["token"])
        assert kept.verification_token is not None
        assert (kept.app_secret.get_secret_value(), kept.verification_token.get_secret_value()) == (
            "keep-secret",
            "new-verify-123",
        )

    @pytest.mark.security
    def test_changing_nothing_secret_leaves_the_envelope_alone(self) -> None:
        update: dict[str, object] = {"name": "Renamed", "webhook_mode": None}
        ChannelBotService._feishu_update(self._stored(), update)
        assert update == {"name": "Renamed"}

    @pytest.mark.security
    def test_blank_encrypt_key_cannot_register_a_webhook(self) -> None:
        with pytest.raises(ValidationError):
            ChannelBotCreate.model_validate({**self.FIELDS, "webhook_secret": " " * 10})
        with pytest.raises(ValidationError):
            ChannelBotUpdate(webhook_secret=" " * 10)

    @pytest.mark.parametrize(
        ("fields", "field"),
        [
            ({"webhook_mode": False, "webhook_secret": ENCRYPT_KEY}, "webhook_mode"),
            ({"webhook_secret": None}, "webhook_secret"),
            ({"webhook_url": "https://other.example"}, "webhook_url"),
            ({"api_base_url": "https://other.example"}, "api_base_url"),
        ],
    )
    async def test_update_cannot_override_the_feishu_transport(
        self, fields: dict[str, object], field: str
    ) -> None:
        bot = _bot(webhook_secret_encrypted=None, is_active=True)
        service = ChannelBotService(AsyncMock(), organization_id=bot.organization_id)
        with (
            patch.object(service, "get", new_callable=AsyncMock, return_value=bot),
            pytest.raises(BadRequestError) as refused,
        ):
            await service.update(bot.id, ChannelBotUpdate.model_validate(fields), MagicMock())
        assert refused.value.details is not None
        assert refused.value.details["fields"][0]["field"] == field

    async def test_a_verification_token_on_another_platform_is_refused(self) -> None:
        bot = _bot(platform="telegram")
        service = ChannelBotService(AsyncMock(), organization_id=bot.organization_id)
        with (
            patch.object(service, "get", new_callable=AsyncMock, return_value=bot),
            pytest.raises(BadRequestError) as refused,
        ):
            await service.update(
                bot.id,
                ChannelBotUpdate(feishu_verification_token="verify-123"),
                MagicMock(),
            )
        assert refused.value.details is not None
        assert refused.value.details["fields"][0]["field"] == "feishu_verification_token"


class TestEveryPlaceThatListsPlatforms:
    def test_the_platform_is_known_everywhere_a_run_or_a_bot_is_classified(self) -> None:
        assert INBOUND_PATHS["feishu"] == "/api/v1/feishu/{bot_id}/events"
        assert PLATFORM_NAMES["feishu"] == "Feishu / Lark"
        assert RunSurface.FEISHU in CHANNEL_SURFACES
        assert _SURFACES["feishu"] is RunSurface.FEISHU

    def test_the_tools_offered_are_the_ones_the_adapter_implements(self) -> None:
        assert set(PLATFORM_TOOLS["feishu"]) == supported_tools(FeishuAdapter)
        assert supported_tools(FeishuAdapter) == {"send_channel_file"}

    def test_a_queued_message_may_come_from_feishu(self) -> None:
        message = ChannelMessage.model_validate(
            {
                "receipt_id": uuid.uuid4(),
                "organization_id": ORG,
                "bot_id": uuid.UUID(BOT_ID),
                "authorization_generation": uuid.uuid4(),
                "platform": "feishu",
                "platform_user_id": "u",
                "platform_chat_id": "oc_g:om_1",
                "chat_type": "group",
                "text": "hi",
            }
        )
        assert message.platform == "feishu"


class TestWhatThePlatformDoesNotSay:
    """Edges of the Open API's replies: a body that is not what its documentation says."""

    async def test_a_reply_that_names_no_message_is_a_failure_not_a_blank_id(self) -> None:
        def bare(request: httpx.Request) -> httpx.Response:
            if "tenant_access_token" in request.url.path:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "t", "expire": 60}
                )
            return httpx.Response(200, json={"code": 0})

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(bare))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        with pytest.raises(FeishuApiError, match="did not return the message"):
            await adapter.send_message(CN.encode(), OutgoingMessage(DM, "hi"))

    async def test_an_upload_that_returns_no_key_is_a_failure(self) -> None:
        def bare(request: httpx.Request) -> httpx.Response:
            if "tenant_access_token" in request.url.path:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "t", "expire": 60}
                )
            return httpx.Response(200, json={"code": 0, "data": {}})

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(bare))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        with pytest.raises(FeishuApiError, match="did not return a file_key"):
            await adapter.send_message(
                CN.encode(),
                OutgoingMessage(DM, "", attachments=[OutgoingAttachment("a", b"1")]),
            )

    @pytest.mark.security
    @pytest.mark.parametrize(
        "body", [b"<html>", b"[]", b'{"code": 0}', b'{"code": 5, "msg": "no"}']
    )
    async def test_a_token_reply_that_is_not_a_token_is_a_refusal_without_the_secret(
        self, body: bytes
    ) -> None:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body))
        )
        with pytest.raises(FeishuApiError) as refused:
            await FeishuAuth(client).tenant_token(CN)
        assert SECRET not in str(refused.value)

    @pytest.mark.security
    async def test_a_malformed_vendor_code_never_enters_log_metadata(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        transport = httpx.MockTransport(
            lambda _: httpx.Response(400, json={"code": SECRET, "msg": SECRET})
        )
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(FeishuApiError):
                await FeishuAuth(client).tenant_token(CN)
        assert all(SECRET not in repr(record.__dict__) for record in caplog.records)

    async def test_callers_arriving_together_share_one_token_and_one_identity_lookup(self) -> None:
        feishu = _Feishu()

        async def slowly(request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.01)
            return feishu(request)

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(slowly))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        await asyncio.gather(*(adapter.bot_open_id(CN.encode()) for _ in range(4)))
        await asyncio.gather(*(adapter.auth.tenant_token(INTL) for _ in range(4)))
        assert feishu.token_calls == 2
        assert len([c for c in feishu.api() if c.url.path.endswith("/bot/v3/info")]) == 1

    async def test_a_download_with_a_refused_token_is_made_again_with_a_new_one_once(self) -> None:
        tokens: list[str] = []

        def serve(request: httpx.Request) -> httpx.Response:
            if "tenant_access_token" in request.url.path:
                tokens.append("minted")
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": f"t-{len(tokens)}", "expire": 7200}
                )
            if request.headers["authorization"] == "Bearer t-1":
                return httpx.Response(401)
            return httpx.Response(200, content=b"bytes")

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        got = await adapter.download_attachment(
            CN.encode(), IncomingAttachment("a", "text/plain", 0, "om_1/file/k")
        )
        assert got == b"bytes"
        assert len(tokens) == 2

    async def test_a_download_the_platform_refuses_for_any_other_reason_is_not_retried(
        self,
    ) -> None:
        def serve(request: httpx.Request) -> httpx.Response:
            if "tenant_access_token" in request.url.path:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "t", "expire": 60}
                )
            return httpx.Response(403)

        adapter = FeishuAdapter()
        client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
        adapter._client, adapter.auth = client, FeishuAuth(client)
        with pytest.raises(httpx.HTTPStatusError):
            await adapter.download_attachment(
                CN.encode(), IncomingAttachment("a", "text/plain", 0, "om_1/file/k")
            )

    async def test_a_final_answer_names_the_files_it_could_not_carry(self) -> None:
        feishu = _Feishu()
        with patch("app.services.channels.feishu.FILE_LIMIT_BYTES", 3):
            await _adapter(feishu).update_reply(
                CN.encode(),
                OutgoingMessage(
                    DM, "done", final=True, attachments=[OutgoingAttachment("big", b"12345")]
                ),
                "om_1",
            )
            await _adapter(feishu).update_reply(
                CN.encode(),
                OutgoingMessage(
                    DM, "", final=True, attachments=[OutgoingAttachment("big", b"12345")]
                ),
                "om_1",
            )
        texts = [_card_text(call) for call in feishu.api() if call.method == "PATCH"]
        assert texts[0].startswith("done") and "big" in texts[0]
        assert "big" in texts[1]


class TestPostsAndOddTimestamps:
    def test_a_post_carries_mentions_media_rules_and_untitled_rows(self) -> None:
        post = {
            "content": [
                [
                    {"tag": "at", "user_id": "@_user_1"},
                    {"tag": "text", "text": " look "},
                    {"tag": "a", "text": "same", "href": "same"},
                    {"tag": "text", "text": " "},
                    {"tag": "emotion", "emoji_type": "SMILE"},
                    {"tag": "a", "text": "", "href": "https://example.com"},
                ],
                [{"tag": "media", "file_key": "file_v3_m"}, {"tag": "hr"}],
            ]
        }
        incoming = _incoming(
            message_event(
                kind="post",
                content=post,
                mentions=[
                    {"key": "@_user_1", "id": {"open_id": "ou_bob"}, "name": "Bob"},
                    {"key": "@_user_2", "id": {"open_id": "ou_bot"}},
                ],
            )
        )
        assert incoming is not None
        assert incoming.text.splitlines()[0] == "@Bob look same https://example.com"
        assert "---" in incoming.text
        (media,) = incoming.attachments
        assert media.handle == "om_1/file/file_v3_m"
        assert media.filename == "video.mp4"

    def test_a_video_message_is_a_file_handle(self) -> None:
        incoming = _incoming(
            message_event(kind="media", content={"file_key": "file_v3_v", "file_name": "clip.mp4"})
        )
        assert incoming is not None
        assert incoming.attachments[0].filename == "clip.mp4"

    @pytest.mark.parametrize("stamp", ["soon", "9" * 30, ""])
    def test_a_creation_time_that_is_not_a_time_is_left_unsaid(self, stamp: str) -> None:
        event = message_event()
        event["event"]["message"]["create_time"] = stamp
        assert _incoming(event).sent_at is None

    async def test_a_body_larger_than_its_limit_is_refused_as_it_arrives(self) -> None:
        with patch(f"{ROUTE}.MAX_BODY_BYTES", 5), pytest.raises(HTTPException) as refused:
            await _post(None, raw=b"x" * 50)
        assert refused.value.status_code == 413


class TestRegisteringFromTheCommandLine:
    def _invoke(self, monkeypatch: pytest.MonkeyPatch, *extra: str) -> tuple[Any, AsyncMock]:
        service = AsyncMock()
        service.create.return_value = MagicMock(id=uuid.uuid4())

        @asynccontextmanager
        async def opened(_org: str | None) -> AsyncGenerator[AsyncMock]:
            yield service

        monkeypatch.setattr(channel_commands, "_channel_service", opened)
        result = CliRunner().invoke(
            channel_commands.channel_add_bot,
            ["--platform", "feishu", "--name", "Ops", *extra],
            input=f"{SECRET}\n{ENCRYPT_KEY}\n{VERIFICATION}\n",
        )
        return result, service

    def test_new_cli_bot_defaults_to_websocket(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result, service = self._invoke(
            monkeypatch,
            "--feishu-region",
            "cn",
            "--feishu-app-id",
            "cli_example",
            "--feishu-tenant-key",
            "t_cn",
        )
        assert result.exit_code == 0, result.output
        data = service.create.await_args.args[0]
        assert (
            not data.webhook_mode
            and data.webhook_secret is None
            and data.feishu_verification_token is None
        )
        assert "WebSocket" in result.output and "Encrypt Key" not in result.output
        assert SECRET not in result.output

    def test_a_feishu_bot_is_registered_with_its_app_and_region(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, service = self._invoke(
            monkeypatch,
            "--feishu-transport", "webhook",
            "--feishu-region", "intl",
            "--feishu-app-id", "cli_a1b2c3d4e5",
            "--feishu-tenant-key", "t_intl",
        )  # fmt: skip
        assert result.exit_code == 0, result.output
        data = service.create.await_args.args[0]
        assert (data.feishu_region, data.feishu_app_id, data.webhook_mode) == (
            "intl",
            "cli_a1b2c3d4e5",
            True,
        )
        assert "/feishu/" in result.output
        for secret in (SECRET, VERIFICATION, ENCRYPT_KEY):
            assert secret not in result.output

    @pytest.mark.security
    def test_a_feishu_bot_missing_a_credential_is_refused_without_echoing_any(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, service = self._invoke(monkeypatch, "--feishu-region", "cn")
        assert result.exit_code != 0
        service.create.assert_not_awaited()
        assert SECRET not in result.output

    @pytest.mark.security
    @pytest.mark.parametrize("option", ["--token", "--webhook-secret"])
    def test_no_secrets_in_arguments(self, monkeypatch: pytest.MonkeyPatch, option: str) -> None:
        result, service = self._invoke(monkeypatch, option, SECRET)
        assert result.exit_code == 2
        assert SECRET not in result.output
        service.create.assert_not_awaited()

    @pytest.mark.security
    def test_stdin_preserves_the_next_two_inputs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result, service = self._invoke(
            monkeypatch,
            "--feishu-transport",
            "webhook",
            "--feishu-region",
            "cn",
            "--feishu-app-id",
            "cli_example",
            "--feishu-tenant-key",
            "t_cn",
            "--token-file",
            "-",
        )
        assert result.exit_code == 0, result.output
        data = service.create.await_args.args[0]
        assert data.token == SECRET and data.webhook_secret == ENCRYPT_KEY
        assert data.feishu_verification_token.get_secret_value() == VERIFICATION
        assert not any(value in result.output for value in (SECRET, ENCRYPT_KEY, VERIFICATION))

    @pytest.mark.security
    def test_local_diagnostics_neither_send_nor_print_credentials(self) -> None:
        service = AsyncMock()
        service.get.return_value = _bot(is_active=True, webhook_mode=True)

        @asynccontextmanager
        async def opened(_org: str | None) -> AsyncGenerator[AsyncMock]:
            yield service

        with (
            patch.object(channel_commands, "_channel_service", opened),
            patch.object(
                channel_commands,
                "unseal_feishu_secrets",
                return_value=FeishuSecrets(SecretStr(SECRET), SecretStr(VERIFICATION)),
            ),
            patch.object(channel_commands, "unseal_webhook_secret", return_value=ENCRYPT_KEY),
            patch.object(
                channel_commands, "inbound_webhook_url", return_value="https://example.org/events"
            ),
            patch.object(httpx.AsyncClient, "send") as send,
        ):
            result = CliRunner().invoke(channel_commands.channel_feishu_check, ["--bot-id", BOT_ID])
        assert result.exit_code == 0 and "not live tested" in result.output
        assert "t_cn" in result.output and "https://example.org/events" in result.output
        assert not any(value in result.output for value in (SECRET, ENCRYPT_KEY, VERIFICATION))
        send.assert_not_awaited()


async def test_a_failed_card_edit_does_not_abort_an_already_decided_turn(
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter = FeishuAdapter()
    press = IncomingPress("feishu", BOT_ID, "alice", GROUP, "ok", message_id="om_card")
    with patch.object(adapter, "_call", side_effect=httpx.ReadTimeout(SECRET)):
        await adapter.settle_prompt(CN.encode(), press, "Approved")
    await adapter.aclose()
    assert "feishu_card_update_failed" in caplog.text and SECRET not in caplog.text


@pytest.mark.parametrize(
    "failure", [httpx.ReadTimeout("unknown"), PartlyDelivered(details={"platform": "feishu"})]
)
async def test_resumed_picture_does_not_replay_files_after_uncertain_submission(
    failure: Exception,
) -> None:
    adapter = FeishuAdapter()
    segment = MagicMock(output="Ready", tool_calls=[], run=MagicMock(runs_as_agent=False))
    with (
        patch("app.services.channels.prompts.get_adapter", return_value=adapter),
        patch("app.services.channels.prompts.unseal_bot_token", return_value=CN.encode()),
        patch("app.services.channels.prompts.drawn_picture", return_value=b"image"),
        patch.object(adapter, "send_message", side_effect=failure) as send,
        pytest.raises(type(failure)),
    ):
        await ChannelPrompts(MagicMock())._send_segment(_bot(), "feishu", f"{GROUP}:om_1", segment)
    send.assert_awaited_once()
    await adapter.aclose()
