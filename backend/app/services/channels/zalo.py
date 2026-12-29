"""Zalo through the official Zalo Bot Platform (https://bot.zapps.me/docs/).

Webhook only: Zalo offers `getUpdates` for local trials and says production bots should
use a webhook. A bot cannot edit what it sent and has no buttons, so an answer arrives
whole and a prompt is answered with a number.

One-to-one chats only. Zalo marks group chats as beta, so a group message is ignored.
"""

import logging
import mimetypes
import secrets
from datetime import UTC, datetime
from posixpath import basename
from typing import Literal
from urllib.parse import unquote, urljoin, urlsplit

import httpx
import httpx2
import logfire
from pydantic import BaseModel, Field, JsonValue, SecretStr, ValidationError

from app.core.config import settings
from app.core.exceptions import ExternalServiceError
from app.core.pinned_http import PinnedAsyncClient
from app.core.sanitize import UrlRefusedError
from app.services.channels import sms_prompts
from app.services.channels.attachments import UNTYPED, routed_type
from app.services.channels.base import (
    ChannelAdapter,
    IncomingAttachment,
    IncomingMessage,
    IncomingPress,
    OutgoingAttachment,
    OutgoingMessage,
    PromptMessage,
)
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.whatsapp_format import split_message
from app.services.channels.zalo_format import MAX_TEXT_UNITS, to_messages

logger = logging.getLogger(__name__)

PLATFORM = "zalo"
API_URL = "https://bot-api.zaloplatforms.com"
SECRET_HEADER = "x-bot-api-secret-token"
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_REDIRECTS = 3
PHOTO_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
FILE_EXTENSIONS = frozenset(
    [
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "odt",
        "ods",
        "odp",
        "rtf",
        "txt",
        "csv",
        "zip",
        "rar",
        "7z",
        "gz",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "mp3",
        "m4a",
        "aac",
        "wav",
        "mp4",
        "mov",
    ]
)
"""What `sendFile` accepts, by the name's extension."""

_TOKEN = "agenticos_zalo_token"

_REFUSALS: dict[int, str] = {
    401: "Zalo refused the bot token. Copy the current token from Zalo Bot Creator.",
    422: "Zalo does not allow this bot to message this chat.",
    423: "Zalo refused the message because of its wording.",
    429: "The Zalo bot has used up its monthly message quota.",
}


class ZaloApiError(ExternalServiceError):
    """The Bot API refused a call; `zalo_code` is Zalo's own error code."""

    def __init__(self, code: int | None) -> None:
        self.zalo_code = code
        super().__init__(
            message=_REFUSALS.get(code or 0, "Zalo refused the request or is unavailable."),
            details={"zalo_code": code},
        )


class _Answer(BaseModel):
    ok: bool
    result: JsonValue = None
    error_code: int | None = None


class _Verification(BaseModel):
    ok: bool
    outcome: str = Field(default="unknown", max_length=100)


class _WebhookResult(BaseModel):
    verification: _Verification | None = None


class _Sender(BaseModel):
    id: str = Field(min_length=1, max_length=255)
    display_name: str | None = None
    is_bot: bool = False


class _Chat(BaseModel):
    id: str = Field(min_length=1, max_length=255, pattern=r"^[^:\s]+$")
    chat_type: str


class _Message(BaseModel):
    message_id: str = Field(min_length=1, max_length=255)
    date: int | None = None
    sender: _Sender = Field(alias="from")
    chat: _Chat
    text: str = ""
    caption: str = ""
    photo_url: str | None = None
    voice_url: str | None = None
    file_url: str | None = None
    file_name: str | None = None
    file_size: int = Field(default=0, ge=0)
    link_url: str | None = None


class _Event(BaseModel):
    event_name: str
    message: _Message


class _TokenTransport(httpx.AsyncBaseTransport):
    """Puts the token in the path at the wire only.

    The Bot API takes its token in the URL, which `httpx` logs on every request, traces
    record and errors quote. The client therefore keeps a URL without it.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        token = request.extensions.pop(_TOKEN).get_secret_value()
        wire = httpx.Request(
            request.method,
            request.url.copy_with(path=f"/bot{token}{request.url.path}"),
            headers=request.headers,
            stream=request.stream,
            extensions=request.extensions.copy(),
        )
        try:
            # The transport is instrumented too, and its span would carry the token's URL.
            with logfire.suppress_instrumentation():
                return await self._inner.handle_async_request(wire)
        finally:
            wire.url = request.url

    async def aclose(self) -> None:
        await self._inner.aclose()


def _name_from(url: str, fallback: str) -> str:
    name = basename(unquote(urlsplit(url).path))
    return name[-255:] if "." in name else fallback


def _attachments(message: _Message) -> list[IncomingAttachment]:
    found: list[IncomingAttachment] = []
    if message.photo_url:
        name = _name_from(message.photo_url, "photo.jpg")
        kind = mimetypes.guess_type(name)[0] or ""
        found.append(
            IncomingAttachment(
                filename=name,
                mime_type=kind if kind.startswith("image/") else "image/jpeg",
                size=0,
                handle=message.photo_url,
            )
        )
    if message.voice_url:
        name = _name_from(message.voice_url, "voice.aac")
        kind = routed_type(None, name, recording=True)
        found.append(
            IncomingAttachment(
                filename=name,
                mime_type=kind if kind.startswith("audio/") else "audio/aac",
                size=0,
                handle=message.voice_url,
            )
        )
    if message.file_url:
        name = basename((message.file_name or "").replace("\\", "/")).replace("\x00", "")
        name = name[-255:] or _name_from(message.file_url, "file")
        found.append(
            IncomingAttachment(
                filename=name,
                mime_type=routed_type(mimetypes.guess_type(name)[0] or UNTYPED, name),
                size=message.file_size,
                handle=message.file_url,
            )
        )
    return found


class ZaloAdapter(ChannelAdapter):
    """The shared channel contract over the Zalo Bot API."""

    platform = PLATFORM

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        file_transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=API_URL,
            transport=_TokenTransport(transport or httpx.AsyncHTTPTransport()),
            timeout=30.0,
        )
        self._file_transport = file_transport

    async def aclose(self) -> None:
        await self._http.aclose()

    async def start_polling(self, bot_id: str, bot_token: str) -> None:
        raise ChannelNotConfigured(message="A Zalo bot is reached through its webhook")

    async def stop_polling(self, bot_id: str) -> None:
        return

    async def _call(
        self,
        token: str,
        method: str,
        body: dict[str, JsonValue] | None = None,
        *,
        form: dict[str, str] | None = None,
        file: tuple[str, OutgoingAttachment] | None = None,
    ) -> JsonValue:
        """One Bot API call. Never retried: a repeated send is a second message."""
        files = None
        if file is not None:
            field, item = file
            files = {field: (item.filename, item.content, item.mime_type)}
        try:
            response = await self._http.post(
                f"/{method}",
                json=body,
                data=form,
                files=files,
                extensions={_TOKEN: SecretStr(token)},
            )
            answer = _Answer.model_validate_json(response.content)
        except httpx.HTTPError, ValidationError:
            raise ZaloApiError(None) from None
        if not answer.ok:
            raise ZaloApiError(answer.error_code)
        return answer.result

    async def begin_reply(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Show the bot typing, then answer in one message: Zalo cannot edit a sent one."""
        await self._call(
            bot_token, "sendChatAction", {"chat_id": msg.platform_chat_id, "action": "typing"}
        )
        return None

    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> None:
        files = list(msg.attachments)
        if msg.image_png is not None:
            files.insert(0, OutgoingAttachment(msg.image_filename, msg.image_png, "image/png"))
        # Checked before anything is sent, so a refusal never leaves half an answer behind.
        uploads = [(self._upload_as(item), item) for item in files]
        for text in to_messages(msg.text):
            await self._call(
                bot_token,
                "sendMessage",
                {"chat_id": msg.platform_chat_id, "text": text, "parse_mode": "markdown"},
            )
        for (method, field), item in uploads:
            await self._call(
                bot_token, method, form={"chat_id": msg.platform_chat_id}, file=(field, item)
            )

    @staticmethod
    def _upload_as(item: OutgoingAttachment) -> tuple[str, Literal["photo", "file"]]:
        if item.mime_type in PHOTO_TYPES and 0 < len(item.content) <= MAX_PHOTO_BYTES:
            return "sendPhoto", "photo"
        extension = item.filename.rpartition(".")[2].lower()
        if extension not in FILE_EXTENSIONS or not 0 < len(item.content) <= MAX_FILE_BYTES:
            raise ExternalServiceError(
                message="Zalo accepts common documents, archives, images, audio and video up to 50 MB",
                details={"extension": extension[:20]},
            )
        return "sendFile", "file"

    async def _send_plain(self, token: str, chat_id: str, text: str) -> None:
        for piece in split_message(text, MAX_TEXT_UNITS):
            await self._call(token, "sendMessage", {"chat_id": chat_id, "text": piece})

    async def send_prompt(self, bot_token: str, prompt: PromptMessage) -> None:
        """Offer the choices as numbers.

        Sent without `parse_mode`: Zalo turns `3. Approve` into a list item and may number
        it itself, and the number a person reads must be the one that decides.
        """
        start = await sms_prompts.reserve(
            prompt.bot_id, prompt.platform_chat_id, len(prompt.choices), platform=PLATFORM
        )
        lines = [
            f"{number} - {choice.label}" for number, choice in enumerate(prompt.choices, start)
        ]
        await self._send_plain(
            bot_token,
            prompt.platform_chat_id,
            "\n".join(
                [prompt.text, "", *lines, "", "Trả lời bằng số. / Reply with just the number."]
            ),
        )
        await sms_prompts.remember(
            prompt.bot_id,
            prompt.platform_chat_id,
            [choice.value for choice in prompt.choices],
            start=start,
            platform=PLATFORM,
        )

    async def settle_prompt(self, bot_token: str, press: IncomingPress, text: str) -> None:
        await sms_prompts.settle(
            press.bot_id, press.platform_chat_id, press.value, platform=PLATFORM
        )
        await self._send_plain(bot_token, press.platform_chat_id, text)

    async def download_attachment(
        self, bot_token: str, attachment: IncomingAttachment, *, max_bytes: int | None = None
    ) -> bytes:
        """Fetch a file from the address Zalo gave, never from a private network."""
        limit = settings.CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024
        if max_bytes is not None:
            limit = min(limit, max_bytes)
        url = attachment.handle
        try:
            async with PinnedAsyncClient(
                timeout=httpx2.Timeout(30.0), transport=self._file_transport
            ) as client:
                for _hop in range(MAX_REDIRECTS + 1):
                    if urlsplit(url).scheme != "https":
                        break
                    async with client.stream("GET", url) as response:
                        if response.is_redirect:
                            url = urljoin(url, response.headers.get("location", ""))
                            continue
                        response.raise_for_status()
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > limit:
                                raise ExternalServiceError(
                                    message="The Zalo attachment exceeds the upload limit"
                                )
                        return bytes(content)
        except httpx2.HTTPError, UrlRefusedError:
            logger.info("zalo_attachment_unavailable")
        raise ExternalServiceError(message="The Zalo attachment is unavailable")

    async def is_channel_member(
        self, bot_token: str, channel_id: str, platform_user_id: str, *, api_base_url: str | None
    ) -> bool:
        """A one-to-one chat carries its person's own id."""
        return channel_id == platform_user_id

    async def register_webhook(self, bot_token: str, url: str, secret: str | None) -> bool:
        if secret is None:
            raise ChannelNotConfigured(message="The Zalo webhook needs its vault-sealed secret")
        result = await self._call(bot_token, "setWebhook", {"url": url, "secret_token": secret})
        verification = _WebhookResult.model_validate(result or {}).verification
        if verification is not None and not verification.ok:
            raise ExternalServiceError(
                message=(
                    f"Zalo saved the webhook but could not reach it ({verification.outcome}). "
                    "Check that a firewall or CDN is not blocking Zalo's requests, then register again."
                ),
                details={"outcome": verification.outcome},
            )
        return True

    async def delete_webhook(self, bot_token: str) -> bool:
        await self._call(bot_token, "deleteWebhook")
        return True

    def verify_webhook_signature(
        self, headers: dict[str, str], secret: str, body: str | None = None
    ) -> bool:
        return secrets.compare_digest(headers.get(SECRET_HEADER, "").encode(), secret.encode())

    def parse_incoming(
        self, raw_payload: dict[str, JsonValue], bot_id: str
    ) -> IncomingMessage | None:
        try:
            event = _Event.model_validate(raw_payload)
        except ValidationError:
            # Zalo's own reachability test is an authenticated request with no message.
            logger.info("zalo_event_without_message", extra={"bot_id": bot_id})
            return None
        message = event.message
        if message.sender.is_bot or message.chat.chat_type != "PRIVATE":
            return None
        text = message.text or message.caption
        if message.link_url and message.link_url not in text:
            text = f"{text}\n{message.link_url}".strip()
        attachments = _attachments(message)
        if not text.strip() and not attachments:
            logger.info(
                "zalo_event_unsupported", extra={"bot_id": bot_id, "event": event.event_name[:64]}
            )
            return None
        return IncomingMessage(
            platform=PLATFORM,
            bot_id=bot_id,
            platform_user_id=message.sender.id,
            platform_chat_id=message.chat.id,
            chat_type="private",
            text=text,
            platform_display_name=message.sender.display_name,
            message_id=message.message_id,
            sent_at=datetime.fromtimestamp(message.date / 1000, UTC) if message.date else None,
            addressed=True,
            attachments=attachments,
        )
