"""Google Chat event endpoint.

The Chat app's HTTP endpoint URL is this route. Every event is believed only
after its Google ID token is: signed by a key Google publishes, issued by
Google to Chat's own service account, unexpired, and for *this* endpoint
(`google_chat_auth`). Anything that fails is a 401 before a field of the body
is used.

Chat waits thirty seconds for a synchronous answer and a run takes longer, so
every event is answered at once with an empty body and the reply is posted
through the Chat API afterwards, as on every other platform. A press on a card
is the same: acknowledged now, decided in the background, and the card
replaced with what was chosen when it lands.
"""

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import ChannelBotSvc
from app.core.background import spawn
from app.services.channels.google_chat import google_chat_adapter
from app.services.channels.google_chat_auth import REFUSALS, GoogleChatAuthError
from app.services.channels.webhooks import inbound_webhook_url
from app.worker.background.channel import process_channel_press

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/{bot_id}/events", status_code=200, response_model=None)
async def google_chat_events(bot_id: UUID, request: Request, bot_service: ChannelBotSvc) -> Any:
    """Receive one interaction event from Google Chat."""
    bot = await bot_service.find_active(bot_id)
    if bot is None:
        # An unknown or disabled bot is nothing Chat can fix by retrying, and a
        # prober learns only that the route exists.
        return {}
    if bot.platform != "google_chat":
        raise HTTPException(status_code=403, detail="Not a Google Chat bot")

    adapter = google_chat_adapter()
    try:
        await adapter.auth.verify(
            request.headers.get("authorization"),
            audience=inbound_webhook_url("google_chat", bot_id),
        )
    except GoogleChatAuthError as refused:
        # The reason only when it is one of the fixed sentences: what failed to
        # verify came from the caller, so nothing of it reaches the log by accident.
        reason = str(refused)
        why = reason if reason in REFUSALS else "unrecognised"
        logger.warning("google_chat_event_refused", extra={"bot_id": str(bot_id), "why": why})
        raise HTTPException(status_code=401, detail="Unauthorized") from None

    event: dict[str, Any] = await request.json()
    kind = event.get("type")
    if kind == "MESSAGE":
        incoming = adapter.parse_incoming(event, str(bot_id))
        if incoming is not None:
            await bot_service.queue_message(bot, incoming)
        return {}

    if kind == "CARD_CLICKED":
        press = adapter.parse_press(event, str(bot_id))
        if press is not None:
            spawn(process_channel_press(press), name=f"google_chat_press:{bot_id}")
        return {}

    # `ADDED_TO_SPACE` and `REMOVED_FROM_SPACE`: nothing to record - a space is
    # addressed by its name alone, which every later event carries.
    return {}
