"""Authenticate an encrypted delivery before admitting any channel work."""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

import httpx

from app.db.models.channel_bot import ChannelBot
from app.db.session import get_db_context
from app.services.channel_bot import (
    ChannelBotService,
    unseal_bot_token,
    unseal_feishu_secrets,
    unseal_webhook_secret,
)
from app.services.channels.base import read_press
from app.services.channels.feishu import feishu_adapter
from app.services.channels.feishu_auth import (
    FeishuApiError,
    FeishuAuthError,
    FeishuCredentials,
    FeishuSubscriptionError,
    FeishuWebhookError,
    WebhookRefusal,
    decrypt_payload,
    verify_signature,
    verify_token,
)
from app.services.channels.feishu_cards import queue_card_press
from app.services.channels.feishu_protocol import (
    EVENT_CARD_ACTION,
    EVENT_MESSAGE,
    Challenge,
    Envelope,
    FeishuProtocolError,
    read_card_callback,
    read_envelope,
    read_message,
)
from app.services.channels.next_steps import read_next

logger = logging.getLogger(__name__)


class FeishuUnavailable(Exception):
    """Feishu should redeliver rather than assume admission."""


class NotFeishuBot(Exception):
    """The targeted bot does not accept this transport."""


@dataclass(frozen=True, repr=False)
class VerifiedEvent:
    bot: ChannelBot
    envelope: Envelope


async def authenticate(
    service: ChannelBotService,
    bot_id: UUID,
    raw: bytes,
    headers: Mapping[str, str],
) -> VerifiedEvent | Challenge | None:
    """Authenticate either subscription before deciding whether it can admit work."""
    bot = await service.find_active(bot_id)
    if bot is None:
        return None
    if (
        bot.platform != "feishu"
        or not bot.webhook_mode
        or not bot.feishu_region
        or not bot.feishu_app_id
        or not bot.feishu_tenant_key
    ):
        raise NotFeishuBot
    try:
        return _verify_webhook(bot, raw, headers)
    except FeishuAuthError as exc:
        reason = exc.reason if isinstance(exc, FeishuWebhookError) else "authentication_failed"
        logger.warning("feishu_event_refused", extra={"bot_id": str(bot.id), "reason": reason})
        raise


def _verify_webhook(
    bot: ChannelBot, raw: bytes, headers: Mapping[str, str]
) -> VerifiedEvent | Challenge:
    key = unseal_webhook_secret(bot)
    if not key:
        raise FeishuWebhookError(WebhookRefusal.MISSING_ENCRYPT_KEY)
    signed = "x-lark-signature" in headers
    if signed:
        verify_signature(headers, raw, encrypt_key=key)
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise FeishuProtocolError("invalid request") from exc
    if not isinstance(body, dict):
        raise FeishuProtocolError("invalid request")
    plaintext = decrypt_payload(body.get("encrypt"), key)
    secrets = unseal_feishu_secrets(bot)
    # An unsigned address check can be identified only inside the encrypted body.
    envelope = read_envelope(plaintext, challenge_only=not signed)
    if secrets.verification_token is None:
        raise FeishuWebhookError(WebhookRefusal.MISSING_VERIFICATION_TOKEN)
    verify_token(envelope.token, secrets.verification_token.get_secret_value())
    if isinstance(envelope, Challenge):
        return envelope
    if envelope.app_id != bot.feishu_app_id or envelope.tenant_key != bot.feishu_tenant_key:
        raise FeishuWebhookError(WebhookRefusal.SUBSCRIPTION_MISMATCH)

    return VerifiedEvent(bot, envelope)


async def receive_socket(bot_id: UUID, credentials: FeishuCredentials, payload: bytes) -> None:
    """Only the outbound authenticated socket calls this, never an HTTP request."""
    envelope = read_envelope(payload.decode(), socket=True)
    if isinstance(envelope, Challenge):
        raise FeishuProtocolError("no address check on a socket")
    async with get_db_context() as db:
        service = ChannelBotService(db)
        bot = await service.find_active(bot_id)
        if bot is None or bot.platform != "feishu" or bot.webhook_mode:
            raise FeishuSubscriptionError("inactive_subscription")
        if bot.feishu_region != credentials.region:
            raise FeishuSubscriptionError("edition_mismatch")
        if bot.feishu_app_id != credentials.app_id or envelope.app_id != bot.feishu_app_id:
            raise FeishuSubscriptionError("app_mismatch")
        if (
            credentials.cache_scope
            != f"{bot.organization_id}:{bot.id}:{bot.authorization_generation}"
        ):
            raise FeishuSubscriptionError("stale_generation")
        if envelope.tenant_key != bot.feishu_tenant_key:
            raise FeishuSubscriptionError("tenant_mismatch")
        await admit(service, VerifiedEvent(bot, envelope))


async def admit(service: ChannelBotService, verified: VerifiedEvent) -> None:
    """Only a verified business event can reach the durable channel queue."""
    bot, envelope = verified.bot, verified.envelope
    bot_id = bot.id
    adapter = feishu_adapter()
    try:
        if envelope.event_type == EVENT_MESSAGE:
            message = read_message(envelope)
            if message is None:
                return
            bot_open_id = ""
            if message.chat_type != "p2p":
                if not message.mentions:
                    return
                try:
                    bot_open_id = await adapter.bot_open_id(unseal_bot_token(bot))
                except (FeishuApiError, httpx.HTTPError) as exc:
                    raise FeishuUnavailable from exc
            incoming = adapter.parse_message(
                message,
                bot_id=str(bot_id),
                organization_id=bot.organization_id,
                region=bot.feishu_region or "",
                bot_open_id=bot_open_id,
            )
            if incoming is not None:
                await service.queue_message(bot, incoming)
        elif envelope.event_type == EVENT_CARD_ACTION:
            press = adapter.parse_press(
                read_card_callback(envelope),
                bot_id=str(bot_id),
                organization_id=bot.organization_id,
                region=bot.feishu_region or "",
            )
            if press is not None:
                parsed = read_press(press.value) or read_next(press.value)
                if parsed is not None:
                    await queue_card_press(service.db, bot, press, parsed[0])
    except FeishuProtocolError:
        logger.warning("feishu_event_unreadable", extra={"bot_id": str(bot_id)})
