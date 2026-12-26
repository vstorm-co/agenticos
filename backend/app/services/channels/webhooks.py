"""Where each platform should send a bot's inbound traffic.

One table, because the address was built by string formatting at two call sites
and neither matched the routes the application actually serves. Both produced
`/api/v1/channels/{platform}/{bot_id}/webhook`; `/channels` carries the
management endpoints, and the receivers are mounted one level up. Telegram
accepted the registration and POSTed into a 404 forever - a bot that answers
nothing, with nothing in any log to say why - and Mattermost, whose adapter can
only log the URL for an operator to paste into its System Console, logged a 404
for somebody to paste.

The paths are not uniform, which is the other half of why formatting them was
wrong: Slack's receiver is its Events API endpoint and ends in `/events`, not
`/webhook`. A single f-string cannot be right for all three.

`tests/test_channel_webhook_urls.py` asserts every path here resolves against
`app.routes`, and that every registered platform has an entry - so moving a
receiver breaks a test rather than a deployment.
"""

import hashlib
import hmac
from uuid import UUID

from app.core.config import settings

# Keyed on `ChannelBot.platform`. The value is the route as mounted, with the
# same `{bot_id}` placeholder the route declares.
INBOUND_PATHS: dict[str, str] = {
    "telegram": "/api/v1/telegram/{bot_id}/webhook",
    "slack": "/api/v1/slack/{bot_id}/events",
    "mattermost": "/api/v1/mattermost/{bot_id}/webhook",
    "teams": "/api/v1/teams/{bot_id}/messages",
    "google_chat": "/api/v1/google-chat/{bot_id}/events",
    "feishu": "/api/v1/feishu/{bot_id}/events",
    "sms": "/api/v1/sms/{bot_id}/webhook",
    "email": "/api/v1/email/{bot_id}/inbound",
    "imessage": "/api/v1/imessage/{bot_id}/webhook",
    "whatsapp": "/api/v1/whatsapp/{bot_id}/webhook",
    "zalo": "/api/v1/zalo/{bot_id}/webhook",
}


STREAM_ONLY: frozenset[str] = frozenset({"discord", "matrix"})
"""Platforms reached only over a connection the deployment holds, never a webhook.

Discord delivers messages, commands and button presses over the bot's Gateway
connection, so a Discord bot has no inbound address and no webhook mode. A
Matrix homeserver has no outgoing webhook either; the bot reads its `/sync`.
"""


SECRET_MINTED_BY_US: frozenset[str] = frozenset({"telegram", "imessage", "zalo"})
"""Platforms we hand a webhook secret to, rather than being handed one.

`setWebhook` takes the secret as a parameter, so for Telegram the deployment
generates it and the platform learns it at registration. Slack and Mattermost
have no such call - a Mattermost outgoing webhook is created in its own System
Console and *it* generates the token, which the operator then pastes here.

Minting one for those was not a harmless default: it produced a bot that looked
configured while comparing Mattermost's token against a locally generated random
string the operator had no way to overwrite, so the webhook path could never
authenticate and refused every call.
"""


SEND_HEALTH_PLATFORMS: frozenset[str] = frozenset({"whatsapp"})
"""Webhook platforms whose console row still shows a connection state.

A webhook bot holds no socket, so a "down" beside one would be a design reported
as a fault (#1351). For these platforms "down" means something else - the platform
refused a send, which is a real fault an operator can fix (WhatsApp: an expired or
revoked access token). The adapter records it on a refusal and clears it on the
next good send; the entry lapses after `connection_state.TTL_SECONDS` of silence.
"""


CODE_CONFIRMED_PLATFORMS: frozenset[str] = frozenset({"whatsapp"})
"""Platforms whose chat-account link is confirmed twice: in the browser, then in the chat.

A phone number is shared, forwarded and recycled, so a signed-in click alone must
not bind a chat to a member. Confirming in the browser issues a short code that
only the chat itself can send back (`ChannelLinkService.confirm` and
`complete_with_code`). It lives here, not in `channel_link.py`, because
`schemas/channel_bot.py` already imports this module and `channel_link.py`
imports the schemas.
"""


def inbound_webhook_url(platform: str, bot_id: UUID) -> str:
    """The public address this deployment receives `platform` traffic on.

    Built from `PUBLIC_BASE_URL` - the deployment's one public address, the same
    one embeds and OAuth callbacks are built from. A second setting for the same
    URL is how two of them drift apart.

    Raises:
        KeyError: If the platform has no receiver. A caller asking for one is
            asking where to send traffic that nothing would answer, and an
            invented URL is worse than a refusal: it is registered with the
            platform and fails silently from then on.
    """
    if platform not in INBOUND_PATHS:
        raise KeyError(f"No inbound webhook route for platform '{platform}'")
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{INBOUND_PATHS[platform].format(bot_id=bot_id)}"


MATTERMOST_ACTIONS_PATH = "/api/v1/mattermost/{bot_id}/actions"
"""Where a Mattermost server posts a press on one of the bot's buttons."""


def inbound_actions_url(bot_id: str) -> str:
    """The public URL a Mattermost button calls back when pressed (#2068)."""
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{MATTERMOST_ACTIONS_PATH.format(bot_id=bot_id)}"


MATTERMOST_DIALOGS_PATH = "/api/v1/mattermost/{bot_id}/dialogs"
"""Where a Mattermost server posts a submitted dialog - "what was wrong?" (#2084)."""


def inbound_dialogs_url(bot_id: str) -> str:
    """The URL a Mattermost dialog of this bot posts its answers to."""
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{MATTERMOST_DIALOGS_PATH.format(bot_id=bot_id)}"


MATTERMOST_COMMANDS_PATH = "/api/v1/mattermost/{bot_id}/commands"
"""Where a Mattermost server posts the bot's `/agent` slash command (#2084)."""


def inbound_command_url(bot_id: str) -> str:
    """The URL to paste as the `/agent` slash command's request URL in Mattermost."""
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{MATTERMOST_COMMANDS_PATH.format(bot_id=bot_id)}"


def sign_press(bot_id: str, value: str) -> str:
    """This deployment's signature over a button's value, for a platform that signs nothing.

    Mattermost posts a press with whatever context the button was given and no
    signature of its own, so the button carries ours: a press is honoured only
    if it names a value this deployment put on a button of this bot.
    """
    return hmac.new(
        settings.SECRET_KEY.encode(), f"{bot_id}:{value}".encode(), hashlib.sha256
    ).hexdigest()
