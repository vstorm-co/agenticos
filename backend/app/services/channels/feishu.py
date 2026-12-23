"""Feishu (飞书) and Lark, as a self-built app over WebSocket or webhooks and the Open API.

A bot is one self-built app in one edition. Feishu (`cn`) and Lark (`intl`) run the
same API on different hosts and never share an app, so the bot row names the
edition and every call goes to its host (`feishu_auth`). In webhook mode the app is configured
with this deployment's `/api/v1/feishu/{bot_id}/events` as both its event
subscription and its card callback address. The inbound service verifies signed
events, checks the configured identity and queues work before acknowledgement.
An address challenge needs only decryption and a matching Verification Token.

A group answer always targets its stored root message. A missing root or
an unsupported thread is a failed delivery, not permission to post elsewhere.

**Answers are cards**, version 2.0, because only a card renders the markdown a
model writes - headings, lists, code - and only a card is edited in place, which
is how an answer streams. A card carrying `update_multi` is updated for every
reader at once.

**What it cannot do.** Reading history, reactions and the other optional
capabilities are not part of this adapter; a capability the platform does not
answer says so by the base class's refusal rather than a stub here.
"""

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from collections.abc import Mapping
from dataclasses import replace
from typing import Final
from uuid import UUID

import httpx

from app.core.background import spawn
from app.core.config import settings
from app.services.channels import get_adapter, register_adapter
from app.services.channels.attachments import UNTYPED
from app.services.channels.base import (
    ChannelAdapter,
    IncomingAttachment,
    IncomingMessage,
    IncomingPress,
    OutgoingAttachment,
    OutgoingMessage,
    PromptMessage,
    supervise_stream,
)
from app.services.channels.exceptions import ChannelNotConfigured, PartlyDelivered
from app.services.channels.feishu_auth import (
    BOT_IDENTITY_TTL_SECONDS,
    FeishuApiError,
    FeishuAuth,
    FeishuAuthError,
    FeishuCredentials,
    room_scope,
    user_key,
    valid_id,
    verify_signature,
)
from app.services.channels.feishu_protocol import (
    CardCallback,
    ReceivedMessage,
    addressed_to,
    broadcast_in,
    card,
    chunks,
    conversation_key,
    destination,
    feishu_file_type,
    is_image_handle,
    message_body,
    read_handle,
    read_press,
)
from app.services.channels.feishu_socket import Receiver, session
from app.services.file_storage import sniff_image_header
from app.services.transcription import MAX_BYTES as TRANSCRIPTION_MAX_BYTES

logger = logging.getLogger(__name__)

IMAGE_LIMIT_BYTES: Final = 10 * 1024 * 1024
FILE_LIMIT_BYTES: Final = 30 * 1024 * 1024
"""What the upload APIs take. A larger file is named in the reply instead."""

# The message image endpoint accepts only these formats, not every image/* file.
_UPLOAD_IMAGE_TYPES: Final = {
    "image/bmp",
    "image/gif",
    "image/heic",
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/tiff",
    "image/vnd.microsoft.icon",
    "image/webp",
    "image/x-icon",
}

_SNIFF_BYTES: Final = 16
_IMAGE_SUFFIXES: Final = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}


def _download_ceiling() -> int:
    """The most a fetched attachment may hold: the larger of what either caller takes."""
    return max(settings.CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024, TRANSCRIPTION_MAX_BYTES)


def _json_object(response: httpx.Response) -> Mapping[str, object]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _path_id(value: str) -> str:
    if not valid_id(value):
        raise ValueError("Not a Feishu id")
    return value


def _unattached(names: list[str]) -> str:
    """The line that stands in for files Feishu will not take as they are."""
    return f"_Not delivered here (too large for Feishu): {', '.join(names)}_"


def _message_id(body: Mapping[str, object]) -> str:
    data = body.get("data")
    found = data.get("message_id") if isinstance(data, dict) else None
    if not isinstance(found, str) or not valid_id(found):
        raise FeishuApiError(-1, "the platform did not return the message it created")
    return found


class FeishuAdapter(ChannelAdapter):
    """Feishu and Lark, over HTTP. Every bot it serves answers as its own app."""

    platform = "feishu"

    def __init__(self, *, receive: Receiver | None = None) -> None:
        self._receive = receive
        self._socket_tasks: dict[str, asyncio.Task[None]] = {}
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20.0))
        self.auth = FeishuAuth(self._client)
        self._identities: dict[str, tuple[str, float]] = {}
        self._identity_lock = asyncio.Lock()

    async def aclose(self) -> None:
        for bot_id in list(self._socket_tasks):
            await self.stop_polling(bot_id)
        await self._client.aclose()

    @staticmethod
    def _credentials(bot_token: str) -> FeishuCredentials:
        try:
            return FeishuCredentials.decode(bot_token)
        except ValueError as exc:
            raise ChannelNotConfigured(message=str(exc)) from exc

    async def _call(
        self,
        credentials: FeishuCredentials,
        method: str,
        path: str,
        *,
        json_body: Mapping[str, object] | None = None,
        params: Mapping[str, str] | None = None,
        form: Mapping[str, str] | None = None,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
    ) -> Mapping[str, object]:
        """One Open API call as the app, with a fresh token tried once if the platform refused it.

        Raises:
            FeishuApiError: For a refusal, with the platform's own code.
            httpx.HTTPError: If the platform cannot be reached.
        """
        try:
            return await self._once(
                credentials,
                method,
                path,
                json_body=json_body,
                params=params,
                form=form,
                files=files,
            )
        except FeishuApiError as exc:
            if not exc.credentials_refused:
                raise
            self.auth.forget(credentials)
        return await self._once(
            credentials, method, path, json_body=json_body, params=params, form=form, files=files
        )

    async def _once(
        self,
        credentials: FeishuCredentials,
        method: str,
        path: str,
        *,
        json_body: Mapping[str, object] | None,
        params: Mapping[str, str] | None,
        form: Mapping[str, str] | None,
        files: Mapping[str, tuple[str, bytes, str]] | None,
    ) -> Mapping[str, object]:
        token = await self.auth.tenant_token(credentials)
        response = await self._client.request(
            method,
            f"{credentials.host}/open-apis{path}",
            json=json_body,
            params=params,
            data=form,
            files=files,
            headers={"Authorization": f"Bearer {token}"},
        )
        body = _json_object(response)
        code = body.get("code")
        if response.is_success and code == 0:
            return body
        raise FeishuApiError(
            code if isinstance(code, int) else -1,
            "the platform refused the request",
        )

    async def _create(
        self,
        credentials: FeishuCredentials,
        chat_key: str,
        msg_type: str,
        content: str,
        *,
        dedupe: str | None = None,
    ) -> str:
        """Post one message into the conversation `chat_key` names; its message id.

        In a thread it is a reply to the root, in the thread where the group opens
        them. `dedupe` is Feishu's own one-hour idempotency key, so a delivery that
        is retried does not post a piece twice.
        """
        chat_id, root = destination(chat_key, credentials.room_scope)
        body: dict[str, object] = {"msg_type": msg_type, "content": content}
        if dedupe:
            body["uuid"] = dedupe
        if root:
            return _message_id(
                await self._call(
                    credentials,
                    "POST",
                    f"/im/v1/messages/{root}/reply",
                    json_body={**body, "reply_in_thread": True},
                )
            )
        return _message_id(
            await self._call(
                credentials,
                "POST",
                "/im/v1/messages",
                params={"receive_id_type": "chat_id"},
                json_body={**body, "receive_id": _path_id(chat_id)},
            )
        )

    @staticmethod
    def _dedupe(msg: OutgoingMessage, label: str, content: str) -> str | None:
        """A key that makes a retried piece of one run's reply the same message, or `None`."""
        if not msg.run_id:
            return None
        digest = hashlib.sha256(
            f"{msg.run_id}|{msg.platform_chat_id}|{label}|{content}".encode()
        ).hexdigest()
        return digest[:48]

    async def _upload(
        self, credentials: FeishuCredentials, attachment: OutgoingAttachment
    ) -> tuple[str, str]:
        """Upload one file; `(message type, content)` to send it with."""
        data = attachment.content
        name = attachment.filename
        if attachment.mime_type in _UPLOAD_IMAGE_TYPES and len(data) <= IMAGE_LIMIT_BYTES:
            body = await self._call(
                credentials,
                "POST",
                "/im/v1/images",
                form={"image_type": "message"},
                files={"image": (name, data, attachment.mime_type)},
            )
            key = _data_field(body, "image_key")
            return "image", json.dumps({"image_key": key})
        body = await self._call(
            credentials,
            "POST",
            "/im/v1/files",
            form={"file_type": feishu_file_type(name), "file_name": name},
            files={"file": (name, data, attachment.mime_type)},
        )
        key = _data_field(body, "file_key")
        return "file", json.dumps({"file_key": key})

    @staticmethod
    def _files_of(msg: OutgoingMessage) -> tuple[list[OutgoingAttachment], list[str]]:
        """The files to upload, and the names of those too large to."""
        files = list(msg.attachments)
        if msg.image_png is not None:
            files.insert(
                0,
                OutgoingAttachment(msg.image_filename, msg.image_png, mime_type="image/png"),
            )
        sendable: list[OutgoingAttachment] = []
        refused: list[str] = []
        for file in files:
            # An image over the image limit still goes, as a file.
            if not file.content or len(file.content) > FILE_LIMIT_BYTES:
                refused.append(file.filename)
            else:
                sendable.append(file)
        return sendable, refused

    async def _post_rest(
        self,
        credentials: FeishuCredentials,
        msg: OutgoingMessage,
        texts: list[str],
        files: list[OutgoingAttachment],
        *,
        delivered: int,
        total: int,
    ) -> str | None:
        """Post the pieces after the first, then the files; the id of the last that arrived.

        Raises:
            PartlyDelivered: If a piece fails after any piece - the one already
                delivered included - arrived. Sending it all again would repeat them.
        """
        last: str | None = None
        try:
            for index, text in enumerate(texts):
                content = card(text)
                last = await self._create(
                    credentials,
                    msg.platform_chat_id,
                    "interactive",
                    content,
                    dedupe=self._dedupe(msg, f"text{index}", content),
                )
                delivered += 1
            for index, file in enumerate(files):
                msg_type, content = await self._upload(credentials, file)
                last = await self._create(
                    credentials,
                    msg.platform_chat_id,
                    msg_type,
                    content,
                    dedupe=self._dedupe(msg, f"file{index}", content),
                )
                delivered += 1
        except (httpx.HTTPError, FeishuApiError, ValueError) as exc:
            if delivered == 0:
                raise
            logger.warning(
                "feishu_reply_partly_delivered",
                extra={"delivered": delivered, "pieces": total},
                exc_info=exc,
            )
            raise PartlyDelivered(
                details={"platform": self.platform, "delivered": delivered, "pieces": total}
            ) from exc
        return last

    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Post an answer as cards of the size Feishu takes, then its files.

        Raises:
            PartlyDelivered: If a later piece fails after an earlier one arrived.
        """
        credentials = self._credentials(bot_token)
        destination(msg.platform_chat_id, credentials.room_scope)
        files, refused = self._files_of(msg)
        text = msg.text
        if refused:
            text = f"{text}\n\n{_unattached(refused)}" if text else _unattached(refused)
        texts = chunks(text) if text else []
        return await self._post_rest(
            credentials, msg, texts, files, delivered=0, total=len(texts) + len(files)
        )

    async def begin_reply(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Post the card an answer is written into, and return its message id."""
        credentials = self._credentials(bot_token)
        content = card(msg.text or "…")
        return await self._create(
            credentials,
            msg.platform_chat_id,
            "interactive",
            content,
            dedupe=self._dedupe(msg, "begin", ""),
        )

    async def update_reply(self, bot_token: str, msg: OutgoingMessage, handle: str) -> str | None:
        """Rewrite the card; a final answer too long for it continues in new ones, then its files."""
        credentials = self._credentials(bot_token)
        destination(msg.platform_chat_id, credentials.room_scope)
        files, refused = self._files_of(msg) if msg.final else ([], [])
        text = msg.text
        if refused:
            text = f"{text}\n\n{_unattached(refused)}" if text else _unattached(refused)
        texts = chunks(text) if msg.final else chunks(text)[:1]
        await self._call(
            credentials,
            "PATCH",
            f"/im/v1/messages/{_path_id(handle)}",
            json_body={"content": card(texts[0])},
        )
        if not msg.final or (len(texts) == 1 and not files):
            return None
        # The final edit has arrived: a later failure is a part-delivery, not a retry.
        return await self._post_rest(
            credentials,
            msg,
            texts[1:],
            files,
            delivered=1,
            total=len(texts) + len(files),
        )

    async def send_prompt(self, bot_token: str, prompt: PromptMessage) -> None:
        """An approval or a question as a card, a button per choice."""
        await self.send_card(bot_token, prompt)

    async def send_card(self, bot_token: str, prompt: PromptMessage) -> str:
        """Return the native id to the service that records the card receipt."""
        credentials = self._credentials(bot_token)
        return await self._create(
            credentials,
            prompt.platform_chat_id,
            "interactive",
            card(
                prompt.text,
                prompt.choices,
                bot_id=prompt.bot_id,
                chat_key=prompt.platform_chat_id,
            ),
        )

    def press_matches_chat(self, press: IncomingPress, platform_chat_id: str) -> bool:
        """Whether the press names the conversation its prompt was posted in.

        The press carries the conversation the button was drawn for, under our own
        signature, so this is an equality and not a guess from a thread id.
        """
        return press.platform_chat_id == platform_chat_id

    async def settle_prompt(self, bot_token: str, press: IncomingPress, text: str) -> None:
        """Replace the card that was pressed with what was chosen."""
        if not press.message_id:
            return
        credentials = self._credentials(bot_token)
        try:
            await self._call(
                credentials,
                "PATCH",
                f"/im/v1/messages/{_path_id(press.message_id)}",
                json_body={"content": card(text)},
            )
        except FeishuApiError, httpx.HTTPError:
            # The decision is already made. A stale button is fenced by the prompt
            # row and must not prevent the resumed answer from being delivered.
            logger.warning("feishu_card_update_failed", extra={"bot_id": press.bot_id})

    async def bot_open_id(self, bot_token: str) -> str:
        """The app's own `open_id`, which is how a mention of the bot is told from any other.

        Cached for an hour, keyed on the credentials so a rotated secret or another
        app never reads another's answer.

        Raises:
            FeishuApiError: If the platform refuses the app.
            httpx.HTTPError: If it cannot be reached.
        """
        credentials = self._credentials(bot_token)
        key = credentials.cache_key()
        cached = self._identities.get(key)
        if cached is not None and cached[1] > time.monotonic():
            return cached[0]
        async with self._identity_lock:
            cached = self._identities.get(key)
            if cached is not None and cached[1] > time.monotonic():
                return cached[0]
            body = await self._call(credentials, "GET", "/bot/v3/info")
            bot = body.get("bot")
            open_id = bot.get("open_id") if isinstance(bot, dict) else None
            if not isinstance(open_id, str) or not open_id:
                raise FeishuApiError(-1, "the app has no bot capability enabled")
            now = time.monotonic()
            self._identities = {k: v for k, v in self._identities.items() if v[1] > now}
            self._identities[key] = (open_id, now + BOT_IDENTITY_TTL_SECONDS)
            return open_id

    async def _stream(
        self, credentials: FeishuCredentials, handle: str, *, limit: int, stop_after: int | None
    ) -> bytes:
        """The bytes of an attachment, at most `limit`, or only its first `stop_after`.

        A token the platform refuses is replaced once, as for any other call.
        """
        try:
            return await self._fetch(credentials, handle, limit=limit, stop_after=stop_after)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 401:
                raise
            self.auth.forget(credentials)
        return await self._fetch(credentials, handle, limit=limit, stop_after=stop_after)

    async def _fetch(
        self, credentials: FeishuCredentials, handle: str, *, limit: int, stop_after: int | None
    ) -> bytes:
        message_id, kind, key = read_handle(handle)
        token = await self.auth.tenant_token(credentials)
        received = bytearray()
        async with self._client.stream(
            "GET",
            f"{credentials.host}/open-apis/im/v1/messages/{message_id}/resources/{key}",
            params={"type": kind},
            headers={"Authorization": f"Bearer {token}"},
        ) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                received.extend(chunk)
                if stop_after is not None and len(received) >= stop_after:
                    return bytes(received[:stop_after])
                if len(received) > limit:
                    raise ValueError(f"A Feishu attachment is larger than {limit} bytes")
        return bytes(received)

    async def download_attachment(
        self, bot_token: str, attachment: IncomingAttachment, *, max_bytes: int | None = None
    ) -> bytes:
        """Fetch what somebody sent the bot, through the message's own resource.

        Raises:
            ValueError: For a handle this adapter did not make, or a body past the ceiling.
        """
        credentials = self._credentials(bot_token)
        ceiling = _download_ceiling()
        if max_bytes is not None:
            ceiling = min(ceiling, max_bytes)
        return await self._stream(credentials, attachment.handle, limit=ceiling, stop_after=None)

    async def describe_attachments(
        self, bot_token: str, attachments: list[IncomingAttachment]
    ) -> list[IncomingAttachment]:
        """Type each image from its first bytes: the event names no format, and a guess is refused.

        An image that cannot be read stays untyped, which stores it as a file rather
        than failing the message.
        """
        credentials = self._credentials(bot_token)
        described: list[IncomingAttachment] = []
        for attachment in attachments:
            if attachment.mime_type != UNTYPED or not is_image_handle(attachment.handle):
                described.append(attachment)
                continue
            try:
                header = await self._stream(
                    credentials, attachment.handle, limit=_SNIFF_BYTES, stop_after=_SNIFF_BYTES
                )
            except httpx.HTTPError, ValueError:
                logger.warning("feishu_image_not_typed", exc_info=True)
                described.append(attachment)
                continue
            media_type = sniff_image_header(header)
            if media_type is None:
                described.append(attachment)
                continue
            described.append(
                replace(
                    attachment,
                    mime_type=media_type,
                    filename=f"image.{_IMAGE_SUFFIXES[media_type]}",
                )
            )
        return described

    async def start_polling(self, bot_id: str, bot_token: str) -> None:
        """Only the API owns streams; the job worker uses a send-only adapter."""
        receive = self._receive
        if receive is None:
            raise ChannelNotConfigured(message="Feishu event intake is not running in this process")
        existing = self._socket_tasks.get(bot_id)
        if existing is not None and not existing.done():
            return
        credentials = self._credentials(bot_token)
        self._socket_tasks[bot_id] = spawn(
            supervise_stream(
                bot_id,
                platform="Feishu / Lark",
                session=lambda: session(self._client, UUID(bot_id), credentials, receive),
                failing="Check outbound HTTPS and WebSocket access to Feishu / Lark.",
            ),
            name=f"feishu_socket:{bot_id}",
        )

    async def stop_polling(self, bot_id: str) -> None:
        task = self._socket_tasks.pop(bot_id, None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def register_webhook(self, bot_token: str, url: str, secret: str | None) -> bool:
        """The address is set in the app's developer console, not through an API.

        Logged so an operator has the address to paste for both the event
        subscription and the card callback.
        """
        logger.info("Feishu: set the app's event and card callback request URL to %s", url)
        return False

    async def delete_webhook(self, bot_token: str) -> bool:
        return False

    def verify_webhook_signature(
        self, headers: dict[str, str], secret: str, body: str | None = None
    ) -> bool:
        """Whether the request is signed with this Encrypt Key and was signed just now.

        The route also decrypts and checks the Verification Token, which need the
        bot's other secret, so this is only the signature half.
        """
        if body is None:
            return False
        try:
            verify_signature(
                {name.lower(): value for name, value in headers.items()},
                body.encode(),
                encrypt_key=secret,
            )
        except FeishuAuthError:
            return False
        return True

    def parse_incoming(self, raw_payload: dict[str, object], bot_id: str) -> IncomingMessage | None:
        """Never: an event needs the bot's organization, edition and identity, which a payload lacks.

        The route calls `parse_message` with them, taken from the bot's row.
        """
        return None

    @staticmethod
    def parse_message(
        received: ReceivedMessage,
        *,
        bot_id: str,
        organization_id: UUID,
        region: str,
        bot_open_id: str,
    ) -> IncomingMessage | None:
        """A person's message as the router's, or `None` for one it must not act on.

        Who sent it, and which conversation it belongs to, are built from the bot's
        own organization and edition and the event's own app and tenant - the same
        `open_id` in another app or tenant is another person.
        """
        sender = user_key(
            organization_id=organization_id,
            region=region,
            app_id=received.app_id,
            tenant_key=received.tenant_key,
            open_id=received.sender_open_id,
        )
        private = received.chat_type == "p2p"
        if not private and (not bot_open_id or not addressed_to(received, bot_open_id)):
            return None
        chat = conversation_key(
            scope=room_scope(organization_id, region, received.app_id, received.tenant_key),
            thread_id=received.thread_id,
            parent_id=received.parent_id,
            chat_type=received.chat_type,
            chat_id=received.chat_id,
            root_id=received.root_id,
            message_id=received.message_id,
        )
        body = message_body(received, bot_open_id=bot_open_id)
        if sender is None or chat is None or body is None:
            return None
        text, attachments = body
        if not text and not attachments:
            return None
        return IncomingMessage(
            platform=FeishuAdapter.platform,
            bot_id=bot_id,
            platform_user_id=sender,
            platform_chat_id=chat,
            chat_type="private" if private else "group",
            text=text,
            message_id=received.message_id,
            sent_at=received.created_at,
            broadcast_mention=broadcast_in(received),
            addressed=True,
            attachments=attachments,
        )

    @staticmethod
    def parse_press(
        callback: CardCallback, *, bot_id: str, organization_id: UUID, region: str
    ) -> IncomingPress | None:
        """A press on a card this bot drew, or `None` for a value nobody was offered.

        The presser is the person Feishu says clicked, so the decision is recorded
        against them. The conversation is the one our signature covers, and it must
        be the chat the click came from.
        """
        pressed = read_press(bot_id, callback.value)
        presser = user_key(
            organization_id=organization_id,
            region=region,
            app_id=callback.app_id,
            tenant_key=callback.tenant_key,
            open_id=callback.operator_open_id,
        )
        if pressed is None or presser is None or not valid_id(callback.message_id):
            return None
        value, chat_key = pressed
        try:
            native_chat, _ = destination(
                chat_key, room_scope(organization_id, region, callback.app_id, callback.tenant_key)
            )
        except ValueError:
            return None
        if native_chat != callback.chat_id:
            return None
        return IncomingPress(
            platform=FeishuAdapter.platform,
            bot_id=bot_id,
            platform_user_id=presser,
            platform_chat_id=chat_key,
            value=value,
            message_id=callback.message_id,
            delivery_id=callback.event_id,
        )


def _data_field(body: Mapping[str, object], name: str) -> str:
    data = body.get("data")
    found = data.get(name) if isinstance(data, dict) else None
    if not isinstance(found, str) or not found:
        raise FeishuApiError(-1, f"the platform did not return a {name}")
    return found


def feishu_adapter() -> FeishuAdapter:
    """The registered adapter, or one registered now - a worker posting a routine's answer.

    The API registers it at startup; the job worker never does, and a routine
    fired there still has to reach Feishu.
    """
    try:
        adapter = get_adapter(FeishuAdapter.platform)
    except KeyError:
        adapter = FeishuAdapter()
        register_adapter(adapter)
    if not isinstance(adapter, FeishuAdapter):
        raise TypeError("The adapter registered for Feishu is not the Feishu adapter")
    return adapter
