"""Exercise the public endpoint through the application and its dependency graph."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from app.api.routes.v1.feishu_webhook import ADMISSION_SECONDS, CHALLENGE_SECONDS
from app.services.channel_bot import ChannelBotService
from app.services.channels.feishu_auth import FeishuAuthError, FeishuSecrets
from tests.test_feishu import (
    BOT_ID,
    ENCRYPT_KEY,
    INBOUND,
    SECRET,
    VERIFICATION,
    _bot,
    encrypt,
    message_event,
    sign,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]
PATH = f"/api/v1/feishu/{BOT_ID}/events"


@pytest.mark.parametrize("region", ["cn", "intl"])
async def test_only_verified_business_requests_reach_admission(
    client: AsyncClient, region: str
) -> None:
    bot = _bot(feishu_region=region)
    secrets = FeishuSecrets(SecretStr(SECRET), SecretStr(VERIFICATION))
    challenge = {"type": "url_verification", "challenge": "verify", "token": VERIFICATION}
    with (
        patch.object(ChannelBotService, "find_active", return_value=bot),
        patch.object(ChannelBotService, "queue_message") as queue,
        patch(f"{INBOUND}.unseal_webhook_secret", return_value=ENCRYPT_KEY),
        patch(f"{INBOUND}.unseal_feishu_secrets", return_value=secrets),
    ):
        response = await client.post(PATH, json={"encrypt": encrypt(json.dumps(challenge))})
        assert response.status_code == 200 and response.json() == {"challenge": "verify"}
        for tenant, signed in (("other", True), ("t_cn", False)):
            event = message_event(tenant=tenant, chat_type="p2p")
            body = json.dumps({"encrypt": encrypt(json.dumps(event))}).encode()
            response = await client.post(PATH, content=body, headers=sign(body) if signed else {})
            assert response.status_code == 401
            assert all(value not in response.text for value in (VERIFICATION, ENCRYPT_KEY, SECRET))
        queue.assert_not_awaited()
        response = await client.post(PATH, content=body, headers=sign(body))
        assert response.status_code == 200 and response.json() == {}
        queue.assert_awaited_once()
        call = queue.await_args
        assert call is not None
        assert call.args[1].message_id == "om_1"


async def test_webhook_refusal_never_logs_untrusted_error_text(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    error = FeishuAuthError(f"untrusted\r\n{SECRET}", details={"token": VERIFICATION})
    with (
        caplog.at_level("WARNING", logger=INBOUND),
        patch.object(ChannelBotService, "find_active", return_value=_bot()),
        patch.object(ChannelBotService, "queue_message") as queue,
        patch(f"{INBOUND}.unseal_webhook_secret", return_value=ENCRYPT_KEY),
        patch(f"{INBOUND}.verify_signature", side_effect=error),
    ):
        response = await client.post(
            PATH, content=b"private-body", headers={"x-lark-signature": "private-signature"}
        )
    assert response.status_code == 401
    queue.assert_not_awaited()
    [record] = [r for r in caplog.records if r.getMessage() == "feishu_event_refused"]
    assert record.__dict__["reason"] == "authentication_failed"
    assert record.exc_info is None
    for value in (SECRET, VERIFICATION, ENCRYPT_KEY, "private-body", "private-signature"):
        assert value not in str(record.__dict__) and value not in response.text


@pytest.mark.parametrize("signed", [True, False])
async def test_expired_admission_does_not_acknowledge(client: AsyncClient, signed: bool) -> None:
    async def delayed_lookup(*_args: object) -> None:
        await asyncio.Event().wait()

    assert 0 < CHALLENGE_SECONDS < 1
    with (
        patch("app.api.routes.v1.feishu_webhook.CHALLENGE_SECONDS", 0.01),
        patch.object(ChannelBotService, "find_active", AsyncMock(side_effect=delayed_lookup)),
        patch.object(ChannelBotService, "queue_message") as queue,
    ):
        async with asyncio.timeout(2):
            response = await client.post(PATH, content=b"{}", headers=sign(b"{}") if signed else {})
        assert response.status_code == 503
        queue.assert_not_awaited()


async def test_slow_business_admission_gets_no_success_ack(client: AsyncClient) -> None:
    assert CHALLENGE_SECONDS < ADMISSION_SECONDS < 3
    body = json.dumps({"encrypt": encrypt(json.dumps(message_event(chat_type="p2p")))}).encode()
    cancelled = asyncio.Event()

    async def blocked(*_args: object) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    with (
        patch("app.api.routes.v1.feishu_webhook.ADMISSION_SECONDS", 0.1),
        patch.object(ChannelBotService, "find_active", return_value=_bot()),
        patch.object(ChannelBotService, "queue_message", AsyncMock(side_effect=blocked)),
        patch(f"{INBOUND}.unseal_webhook_secret", return_value=ENCRYPT_KEY),
        patch(
            f"{INBOUND}.unseal_feishu_secrets",
            return_value=FeishuSecrets(SecretStr(SECRET), SecretStr(VERIFICATION)),
        ),
    ):
        async with asyncio.timeout(2):
            response = await client.post(PATH, content=body, headers=sign(body))
    assert response.status_code == 503 and cancelled.is_set()
