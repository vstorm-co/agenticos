"""Zalo Bot webhook receiver."""

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.deps import ChannelBotSvc
from app.services.channel_bot import unseal_webhook_secret
from app.services.channels import get_adapter

router = APIRouter()


@router.post("/{bot_id}/webhook", status_code=200, response_model=None)
async def zalo_webhook(bot_id: UUID, request: Request, bot_service: ChannelBotSvc) -> Any:
    """Queue one authenticated Zalo event; the answer is sent through the Bot API later.

    The secret is checked before the body is read. An authenticated request that carries
    no message is still answered 200: Zalo sends one to test the address.
    """
    bot = await bot_service.find_active(bot_id)
    if bot is None:
        # 200 on purpose, as the Telegram route answers: a 404 would tell a stranger
        # which bot addresses exist. Do not turn this into an error status.
        return Response(status_code=200)
    adapter = get_adapter("zalo")
    secret = unseal_webhook_secret(bot) if bot.platform == "zalo" else None
    if secret is None or not adapter.verify_webhook_signature(dict(request.headers), secret):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    try:
        payload = json.loads(await request.body())
    except ValueError:
        return Response(status_code=200)
    incoming = adapter.parse_incoming(payload, str(bot_id))
    if incoming is not None:
        await bot_service.queue_message(bot, incoming)
    return Response(status_code=200)
