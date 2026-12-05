"""Google Chat, as a Chat app over HTTP and the Chat REST API.

A bot is a Chat app in a Google Cloud project, configured with an HTTP endpoint
- this deployment's `/api/v1/google-chat/{bot_id}/events` - and a service
account the app answers as. Google posts every interaction event to the
endpoint; the route checks Google's ID token (`google_chat_auth`) before
anything here reads a field, and the answer is posted afterwards through the
Chat API, because a run takes longer than the thirty seconds Chat waits for a
synchronous reply.

**What the channel layer calls a conversation.** A space is `spaces/<id>` and a
thread `spaces/<id>/threads/<id>`. The channel layer reads a colon as
"chat, then thread", so a conversation is known by the bare space id, and a
thread of a threaded space by `<space id>:<thread id>`. A direct message or an
unthreaded space is one conversation, as Telegram's chats are: Chat gives every
message a thread name there too, and keying on it would start a fresh
conversation at every message.

**Who is speaking** is the sender's Chat user id - the number in
`users/<id>`, which is the same in every space.

**What it cannot do.** The Chat API lets an app upload a file only with a
person's credentials, never its own, so a generated file or chart is named in
the text rather than attached. Reactions likewise need user credentials, so
there is no acknowledgement reaction.
"""

import html
import logging
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.services.channels.base import (
    ChannelAdapter,
    ChannelChoice,
    IncomingAttachment,
    IncomingMessage,
    IncomingPress,
    OutgoingMessage,
    PromptMessage,
    split_thread,
    thread_key,
)
from app.services.channels.exceptions import ChannelNotConfigured, PartlyDelivered
from app.services.channels.google_chat_auth import GoogleChatAuth, GoogleChatCredentials
from app.services.transcription import MAX_BYTES as TRANSCRIPTION_MAX_BYTES

logger = logging.getLogger(__name__)

API_BASE = "https://chat.googleapis.com/v1"

MESSAGE_LIMIT_CHARS = 4000
"""How much text one message carries. Chat refuses a message text over 4,096
characters; the rest is headroom for a cut at a line break."""

PRESS_FUNCTION = "aos"
"""The action function every button the bot draws names."""

PRESS_PARAMETER = "value"


def space_id(space_name: str) -> str:
    """`AAAA` from `spaces/AAAA`, or `""` for a name that is not a space's."""
    prefix, _, rest = space_name.partition("/")
    if prefix != "spaces" or not rest or "/" in rest or ":" in rest:
        return ""
    return rest


def _thread_id(thread_name: str, space: str) -> str:
    """`BBBB` from `spaces/AAAA/threads/BBBB`, when it is a thread of `space`."""
    prefix = f"spaces/{space}/threads/"
    if not thread_name.startswith(prefix):
        return ""
    rest = thread_name.removeprefix(prefix)
    return "" if not rest or "/" in rest or ":" in rest else rest


def _threaded(space: dict[str, Any]) -> bool:
    """Whether a space keeps a conversation per thread, rather than one for the space."""
    if space.get("spaceType") == "DIRECT_MESSAGE" or space.get("type") == "DM":
        return False
    return space.get("spaceThreadingState") == "THREADED_MESSAGES"


def chat_id_of(event: dict[str, Any]) -> str | None:
    """`platform_chat_id` for an event: the space id, and its thread where threads are conversations."""
    space = event.get("space") or {}
    sid = space_id(str(space.get("name") or ""))
    if not sid:
        return None
    if not _threaded(space):
        return sid
    message = event.get("message") or {}
    thread = _thread_id(str((message.get("thread") or {}).get("name") or ""), sid)
    return thread_key(sid, thread_id=thread, message_id=None)


def _private(space: dict[str, Any]) -> bool:
    return space.get("spaceType") == "DIRECT_MESSAGE" or space.get("type") == "DM"


def _user_id(user: dict[str, Any]) -> str:
    prefix, _, rest = str(user.get("name") or "").partition("/")
    return rest if prefix == "users" and rest else ""


def _chunks(text: str) -> list[str]:
    """The text in pieces Chat will take, each cut at a line break where one is near."""
    pieces: list[str] = []
    rest = text
    while len(rest) > MESSAGE_LIMIT_CHARS:
        cut = MESSAGE_LIMIT_CHARS
        newline = rest.rfind("\n", 0, cut)
        if newline > cut // 2:
            cut = newline + 1
        pieces.append(rest[:cut])
        rest = rest[cut:]
    pieces.append(rest)
    return pieces


def _download_ceiling() -> int:
    """The most a fetched attachment may hold: the larger of what either caller takes."""
    return max(settings.CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024, TRANSCRIPTION_MAX_BYTES)


def _unattached(names: Sequence[str]) -> str:
    """The line that stands in for files Chat will not take from an app."""
    listed = ", ".join(names)
    return f"_Files are not delivered in Google Chat; open this conversation in the console for: {listed}_"


def _card(text: str, choices: list[ChannelChoice]) -> list[dict[str, Any]]:
    """A card with the text and a button per choice, as `cardsV2`."""
    buttons: list[dict[str, Any]] = []
    for choice in choices:
        button: dict[str, Any] = {
            "text": choice.label[:80],
            "onClick": {
                "action": {
                    "function": PRESS_FUNCTION,
                    "parameters": [{"key": PRESS_PARAMETER, "value": choice.value}],
                }
            },
        }
        if choice.style == "primary":
            button["type"] = "FILLED"
        elif choice.style == "danger":
            button["type"] = "OUTLINED"
        buttons.append(button)
    return [
        {
            "cardId": "aos-prompt",
            "card": {
                "sections": [
                    {
                        "widgets": [
                            # A card's text is HTML-ish: what the model wrote is escaped
                            # so a `<` in it is a character, not markup.
                            {"textParagraph": {"text": html.escape(text).replace("\n", "<br>")}},
                            {"buttonList": {"buttons": buttons}},
                        ]
                    }
                ]
            },
        }
    ]


class GoogleChatAdapter(ChannelAdapter):
    """Google Chat, over HTTP. Every bot it serves answers as its own service account."""

    platform = "google_chat"

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20.0))
        self.auth = GoogleChatAuth(self._client)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _headers(self, bot_token: str) -> dict[str, str]:
        try:
            credentials = GoogleChatCredentials.decode(bot_token)
        except ValueError as exc:
            raise ChannelNotConfigured(message=str(exc)) from exc
        return {"Authorization": f"Bearer {await self.auth.access_token(credentials)}"}

    async def _create(
        self, bot_token: str, platform_chat_id: str, body: dict[str, Any]
    ) -> str | None:
        """Post one message into the space, in the thread the chat id names; its resource name."""
        space, thread = split_thread(platform_chat_id)
        params: dict[str, str] = {}
        if thread:
            body = {**body, "thread": {"name": f"spaces/{space}/threads/{thread}"}}
            params["messageReplyOption"] = "REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD"
        response = await self._client.post(
            f"{API_BASE}/spaces/{quote(space, safe='')}/messages",
            params=params,
            json=body,
            headers=await self._headers(bot_token),
        )
        response.raise_for_status()
        name = response.json().get("name")
        return str(name) if name else None

    async def _patch(
        self, bot_token: str, message_name: str, body: dict[str, Any], mask: str
    ) -> None:
        if not message_name.startswith("spaces/"):
            raise ValueError("Not a Google Chat message name")
        response = await self._client.patch(
            f"{API_BASE}/{quote(message_name, safe='/.')}",
            params={"updateMask": mask},
            json=body,
            headers=await self._headers(bot_token),
        )
        response.raise_for_status()

    @staticmethod
    def _with_unattached(msg: OutgoingMessage) -> str:
        names = [attachment.filename for attachment in msg.attachments]
        if msg.image_png is not None:
            names.insert(0, msg.image_filename)
        if not names:
            return msg.text
        notice = _unattached(names)
        return f"{msg.text}\n\n{notice}" if msg.text else notice

    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Post an answer in pieces Chat takes; files are named, since an app cannot upload them.

        Raises:
            PartlyDelivered: If a later piece fails after an earlier one arrived.
        """
        pieces = _chunks(self._with_unattached(msg))
        last: str | None = None
        for index, piece in enumerate(pieces):
            try:
                last = await self._create(bot_token, msg.platform_chat_id, {"text": piece})
            except httpx.HTTPError as exc:
                if index == 0:
                    raise
                logger.warning(
                    "google_chat_reply_partly_delivered",
                    extra={"delivered": index, "pieces": len(pieces)},
                    exc_info=exc,
                )
                raise PartlyDelivered(
                    details={"platform": self.platform, "delivered": index, "pieces": len(pieces)}
                ) from exc
        return last

    async def begin_reply(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Post the placeholder an answer is written into, and return its message name."""
        return await self._create(bot_token, msg.platform_chat_id, {"text": msg.text or "…"})

    async def update_reply(self, bot_token: str, msg: OutgoingMessage, handle: str) -> str | None:
        """Rewrite the placeholder; a final answer too long for it continues in new messages."""
        pieces = _chunks(self._with_unattached(msg) if msg.final else msg.text)
        await self._patch(bot_token, handle, {"text": pieces[0]}, "text")
        if not msg.final or len(pieces) == 1:
            return None
        last: str | None = None
        for piece in pieces[1:]:
            last = await self._create(bot_token, msg.platform_chat_id, {"text": piece})
        return last

    async def send_prompt(self, bot_token: str, prompt: PromptMessage) -> None:
        """An approval or a question as a card, a button per choice."""
        await self._create(
            bot_token,
            prompt.platform_chat_id,
            {"text": "", "cardsV2": _card(prompt.text, prompt.choices)},
        )

    async def settle_prompt(self, bot_token: str, press: IncomingPress, text: str) -> None:
        """Replace the card that was pressed with what was chosen."""
        if not press.message_id:
            return
        await self._patch(
            bot_token, press.message_id, {"text": text, "cardsV2": []}, "text,cardsV2"
        )

    async def vouched_email(self, bot_token: str, incoming: IncomingMessage) -> str | None:
        """The sender's Google address - when this deployment signs people in with Google.

        The address is in the event Google signed, so it is the account the
        person is signed in to Chat with. It identifies a member only where the
        deployment's own sign-in is that same Google account: Google OAuth, or
        an OIDC issuer that is Google. Anywhere else it is just text, and the
        link flow decides.
        """
        if incoming.platform != self.platform:
            return None
        issuer = settings.OIDC_ISSUER.rstrip("/").lower()
        if not (settings.GOOGLE_CLIENT_ID or issuer == "https://accounts.google.com"):
            return None
        email = incoming.platform_username
        return email.lower() if email and "@" in email else None

    async def download_attachment(self, bot_token: str, attachment: IncomingAttachment) -> bytes:
        """Fetch a file somebody uploaded into a message to the bot.

        Raises:
            ValueError: For a handle that is not a Chat attachment resource, or a
                body past the ceiling.
        """
        if not attachment.handle or "://" in attachment.handle or ".." in attachment.handle:
            raise ValueError("Not a Google Chat attachment")
        ceiling = _download_ceiling()
        received = bytearray()
        async with self._client.stream(
            "GET",
            f"{API_BASE}/media/{quote(attachment.handle, safe='/')}",
            params={"alt": "media"},
            headers=await self._headers(bot_token),
        ) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                received.extend(chunk)
                if len(received) > ceiling:
                    raise ValueError(
                        f"A Google Chat attachment is larger than {ceiling // (1024 * 1024)} MB"
                    )
        return bytes(received)

    async def start_polling(self, bot_id: str, bot_token: str) -> None:
        """Google Chat has nothing to poll: it posts every event to the app's endpoint."""

    async def stop_polling(self, bot_id: str) -> None:
        """Nothing was started."""

    async def register_webhook(self, bot_token: str, url: str, secret: str | None) -> bool:
        """The endpoint is set in the Chat API's configuration, not through an API.

        Logged so an operator has the address to paste.
        """
        logger.info("Google Chat: set the Chat app's HTTP endpoint URL to %s", url)
        return False

    async def delete_webhook(self, bot_token: str) -> bool:
        return False

    def verify_webhook_signature(
        self, headers: dict[str, str], secret: str, body: str | None = None
    ) -> bool:
        """Never: a Chat event is verified by Google's token, which needs the network.

        The route calls `auth.verify` instead. Answering False here means no
        caller that reaches for the shared-secret check can believe a Chat
        request by mistake.
        """
        return False

    def parse_incoming(self, raw_payload: dict[str, Any], bot_id: str) -> IncomingMessage | None:
        """A MESSAGE event as the router's message, or None for anything else."""
        if raw_payload.get("type") != "MESSAGE":
            return None
        message = raw_payload.get("message") or {}
        sender = message.get("sender") or raw_payload.get("user") or {}
        if sender.get("type") == "BOT":
            return None
        user_id = _user_id(sender)
        chat_id = chat_id_of(raw_payload)
        if chat_id is None or not user_id:
            return None
        space = raw_payload.get("space") or {}
        # `argumentText` is the message without the app's own mention, which is
        # how a space addresses the app; a direct message has none to strip.
        text = str(message.get("argumentText") or message.get("text") or "").strip()
        attachments = self._attachments(message)
        if not text and not attachments:
            return None
        email = sender.get("email") if sender.get("type") == "HUMAN" else None
        name = sender.get("displayName")
        return IncomingMessage(
            platform=self.platform,
            bot_id=bot_id,
            platform_user_id=user_id,
            platform_chat_id=chat_id,
            chat_type="private" if _private(space) else "group",
            text=text,
            raw=raw_payload,
            platform_username=str(email) if email else (str(name) if name else None),
            platform_display_name=str(name) if name else None,
            message_id=str(message["name"]) if message.get("name") else None,
            # Chat sends an app a message in a space only when it is mentioned or
            # its slash command is used; what arrives was meant for it.
            addressed=None,
            attachments=attachments,
        )

    @staticmethod
    def _attachments(message: dict[str, Any]) -> list[IncomingAttachment]:
        files: list[IncomingAttachment] = []
        for attachment in message.get("attachment") or []:
            resource = (attachment.get("attachmentDataRef") or {}).get("resourceName")
            if attachment.get("source") != "UPLOADED_CONTENT" or not resource:
                # A Drive file is shared by link and readable only with the
                # person's own Drive access, which the app does not have.
                continue
            files.append(
                IncomingAttachment(
                    filename=str(attachment.get("contentName") or "file"),
                    mime_type=str(attachment.get("contentType") or "application/octet-stream"),
                    size=0,
                    handle=str(resource),
                )
            )
        return files

    def parse_press(self, event: dict[str, Any], bot_id: str) -> IncomingPress | None:
        """A press on one of the bot's cards, or None for any other click.

        Who pressed comes from the event Google signed, so the decision is
        recorded against them - not against whoever asked the question.
        """
        if event.get("type") != "CARD_CLICKED":
            return None
        action = event.get("action") or {}
        common = event.get("common") or {}
        function = action.get("actionMethodName") or common.get("invokedFunction")
        value: object = None
        for parameter in action.get("parameters") or []:
            if parameter.get("key") == PRESS_PARAMETER:
                value = parameter.get("value")
        if value is None:
            value = (common.get("parameters") or {}).get(PRESS_PARAMETER)
        user = event.get("user") or {}
        user_id = _user_id(user)
        chat_id = chat_id_of(event)
        if (
            function != PRESS_FUNCTION
            or not isinstance(value, str)
            or chat_id is None
            or not user_id
        ):
            return None
        message = event.get("message") or {}
        return IncomingPress(
            platform=self.platform,
            bot_id=bot_id,
            platform_user_id=user_id,
            platform_chat_id=chat_id,
            value=value,
            platform_username=user.get("email") or user.get("displayName"),
            message_id=str(message["name"]) if message.get("name") else None,
        )


def google_chat_adapter() -> GoogleChatAdapter:
    """The registered adapter, or one registered now - a worker posting a routine's answer.

    The API registers it at startup; the job worker never does, and a routine
    fired there still has to reach Google Chat.
    """
    from app.services.channels import get_adapter, register_adapter

    try:
        adapter = get_adapter(GoogleChatAdapter.platform)
    except KeyError:
        adapter = GoogleChatAdapter()
        register_adapter(adapter)
    if not isinstance(adapter, GoogleChatAdapter):  # pragma: no cover - registered by platform
        raise TypeError("The adapter registered for Google Chat is not the Google Chat adapter")
    return adapter
