"""Feishu / Lark payloads, read into types and written from them.

Everything here is a pure function of a payload and needs neither the network nor
a database: which fields an event carries, who is speaking and in which
conversation, what a message says, and what a card looks like. The adapter
(`feishu`) adds the HTTP calls and `feishu_inbound` the order of checks.

**Who is speaking.** An `open_id` is unique per *app*, not per person: two apps
give one person two ids, and two tenants may reuse a value. The channel layer keys
an identity on `(platform, platform_user_id)` alone, so the id it is given has to
carry the rest. `feishu_auth.user_key` writes the organization, the edition, the app and the
tenant in front of the `open_id`, all from the trusted bot row and the signed
event, and a message and a button press are written the same way.

Room keys retain the immutable source and the audience. A thread is addressed
by its root message, never by a topic's thread_id. Refuse a reply whose root
cannot be recovered rather than sending it to the whole room.
"""

import hmac
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from app.services.channels.attachments import UNTYPED, routed_type
from app.services.channels.base import (
    ChannelChoice,
    IncomingAttachment,
    split_thread,
    thread_key,
)
from app.services.channels.feishu_auth import FeishuWebhookError, WebhookRefusal, valid_id
from app.services.channels.webhooks import sign_press

EVENT_MESSAGE: Final = "im.message.receive_v1"
EVENT_CARD_ACTION: Final = "card.action.trigger"

MESSAGE_LIMIT_CHARS: Final = 4000
"""How much text one card carries. A card body is at most 30 KB; 4,000 characters
leave room for three-byte characters and the escaping JSON adds."""

_RESOURCE_KEY: Final = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_HANDLE: Final = re.compile(r"^(om_[A-Za-z0-9_.-]{1,64})/(image|file)/([A-Za-z0-9_.-]{1,128})$")
_MENTION_KEY: Final = re.compile(r"@_(?:user_\d+|all)")

# Markup a card's markdown element acts on: an `<at>` notifies somebody, and a model
# that was talked into writing `<at id=all></at>` must not be able to notify a whole
# group. Defused by replacing the bracket, which leaves the words readable.
_ACTIVE_TAG: Final = re.compile(
    r"<(?=\s*/?\s*(?:at|person|persons|avatar|a|font|text_tag|number_tag|local_datetime|link|emoji)\b)",
    re.IGNORECASE,
)

PRESS_PARAMETER_VALUE: Final = "v"
PRESS_PARAMETER_CHAT: Final = "c"
PRESS_PARAMETER_SIGNATURE: Final = "s"

_FILE_TYPES: Final = {
    "opus": "opus",
    "mp4": "mp4",
    "pdf": "pdf",
    "doc": "doc",
    "docx": "doc",
    "xls": "xls",
    "xlsx": "xls",
    "ppt": "ppt",
    "pptx": "ppt",
}


class FeishuProtocolError(ValueError):
    """A payload that is not the shape Feishu documents. The message names what is wrong."""


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[object]:
    return value if isinstance(value, list) else []


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


@dataclass(frozen=True)
class Challenge:
    """The address check: answer with `challenge` once `token` is the app's."""

    token: str
    challenge: str


@dataclass(frozen=True)
class Envelope:
    """One event or callback of schema 2.0, before any of it is trusted for what it says."""

    event_type: str
    event_id: str
    token: str
    app_id: str
    tenant_key: str
    event: Mapping[str, object]


def read_envelope(
    plaintext: str, *, challenge_only: bool = False, socket: bool = False
) -> Challenge | Envelope:
    """Read a decrypted body as an address check or a schema 2.0 envelope.

    Raises:
        FeishuProtocolError: If it is neither, or lacks the fields every envelope has.
    """
    try:
        data = json.loads(plaintext)
    except ValueError as exc:
        raise FeishuProtocolError("not JSON") from exc
    body = _mapping(data)
    if body.get("type") == "url_verification":
        token, challenge = _text(body.get("token")), _text(body.get("challenge"))
        if not token or not challenge:
            raise FeishuProtocolError("an address check without a token or challenge")
        return Challenge(token=token, challenge=challenge)
    if challenge_only:
        raise FeishuWebhookError(WebhookRefusal.UNSIGNED_EVENT)
    if body.get("schema") != "2.0":
        raise FeishuProtocolError("not a schema 2.0 event")
    header = _mapping(body.get("header"))
    fields = {
        name: _text(header.get(name)) for name in ("event_type", "event_id", "app_id", "tenant_key")
    }
    if not all(fields.values()) or not _RESOURCE_KEY.fullmatch(fields["event_id"]):
        raise FeishuProtocolError("an event header without its type, id, token, app or tenant")
    token = _text(header.get("token"))
    if not socket and not token:
        raise FeishuProtocolError("a webhook without its token")
    return Envelope(event=_mapping(body.get("event")), token=token, **fields)


def conversation_key(
    *,
    scope: str,
    chat_type: str,
    chat_id: str,
    root_id: str,
    message_id: str,
    thread_id: str = "",
    parent_id: str = "",
) -> str | None:
    if not valid_id(chat_id) or not valid_id(message_id) or (root_id and not valid_id(root_id)):
        return None
    if chat_type == "p2p":
        return f"fs1~{scope}~p~{chat_id}"
    if chat_type not in ("group", "topic_group") or ((parent_id or thread_id) and not root_id):
        return None
    return thread_key(f"fs1~{scope}~g~{chat_id}", thread_id=root_id, message_id=message_id)


def destination(chat_key: str, scope: str) -> tuple[str, str]:
    """Resolve a stored destination only for its own application and audience."""
    room, root = split_thread(chat_key)
    prefix = f"fs1~{scope}~{'g' if root else 'p'}~"
    native = room.removeprefix(prefix)
    if (
        not scope
        or not room.startswith(prefix)
        or not valid_id(native)
        or (root and not valid_id(root))
    ):
        raise ValueError("Not a destination of this Feishu bot")
    return native, root


@dataclass(frozen=True)
class Mention:
    """Somebody an event's `mentions` names; `key` is the placeholder used in the text."""

    key: str
    open_id: str
    name: str


@dataclass(frozen=True)
class ReceivedMessage:
    """An `im.message.receive_v1` event, trusted only as far as it was signed."""

    event_id: str
    app_id: str
    tenant_key: str
    sender_open_id: str
    message_id: str
    root_id: str
    thread_id: str
    parent_id: str
    chat_id: str
    chat_type: str
    message_type: str
    content: str
    mentions: tuple[Mention, ...]
    created_at: datetime | None


def _millis(value: object) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(str(value)) / 1000, UTC)
    except ValueError, OverflowError, OSError:
        return None


def read_message(envelope: Envelope) -> ReceivedMessage | None:
    """The message an envelope carries, or `None` for a sender that is not a person.

    Raises:
        FeishuProtocolError: If a message event lacks the ids a reply needs.
    """
    event = envelope.event
    sender = _mapping(event.get("sender"))
    if sender.get("sender_type") != "user":
        return None
    message = _mapping(event.get("message"))
    open_id = _text(_mapping(sender.get("sender_id")).get("open_id"))
    message_id, chat_id = _text(message.get("message_id")), _text(message.get("chat_id"))
    if not open_id or not message_id or not chat_id:
        raise FeishuProtocolError("a message without its sender, id or chat")
    mentions = tuple(
        Mention(
            key=_text(item.get("key")),
            open_id=_text(_mapping(item.get("id")).get("open_id")),
            name=_text(item.get("name")),
        )
        for item in (_mapping(raw) for raw in _sequence(message.get("mentions")))
    )
    return ReceivedMessage(
        event_id=envelope.event_id,
        app_id=envelope.app_id,
        tenant_key=envelope.tenant_key,
        sender_open_id=open_id,
        message_id=message_id,
        root_id=_text(message.get("root_id")),
        thread_id=_text(message.get("thread_id")),
        parent_id=_text(message.get("parent_id")),
        chat_id=chat_id,
        chat_type=_text(message.get("chat_type")),
        message_type=_text(message.get("message_type")),
        content=_text(message.get("content")),
        mentions=mentions,
        created_at=_millis(message.get("create_time")),
    )


@dataclass(frozen=True)
class CardCallback:
    """A `card.action.trigger` callback: who pressed which button on which card."""

    event_id: str
    app_id: str
    tenant_key: str
    operator_open_id: str
    chat_id: str
    message_id: str
    value: Mapping[str, object]


def read_card_callback(envelope: Envelope) -> CardCallback:
    """The press an envelope carries.

    Raises:
        FeishuProtocolError: If it names no presser, card or chat.
    """
    event = envelope.event
    operator = _mapping(event.get("operator"))
    context = _mapping(event.get("context"))
    action = _mapping(event.get("action"))
    open_id = _text(operator.get("open_id"))
    chat_id, message_id = _text(context.get("open_chat_id")), _text(context.get("open_message_id"))
    if not open_id or not chat_id or not message_id:
        raise FeishuProtocolError("a callback without its presser, chat or card")
    return CardCallback(
        event_id=envelope.event_id,
        app_id=envelope.app_id,
        tenant_key=envelope.tenant_key,
        operator_open_id=open_id,
        chat_id=chat_id,
        message_id=message_id,
        value=_mapping(action.get("value")),
    )


def addressed_to(message: ReceivedMessage, bot_open_id: str) -> bool:
    """Whether the message names the bot itself, by the platform's id for it, never its name."""
    return any(mention.open_id == bot_open_id for mention in message.mentions)


def broadcast_in(message: ReceivedMessage) -> bool:
    """Whether the message mentions everybody in the chat (`@_all`)."""
    return any(mention.key == "@_all" for mention in message.mentions)


def _plain(message: ReceivedMessage, text: str, bot_open_id: str) -> str:
    """The text with its mention placeholders written as people: the bot's own is dropped."""
    names = {
        mention.key: ("" if mention.open_id == bot_open_id else f"@{mention.name}")
        for mention in message.mentions
    }
    names["@_all"] = "@all"
    return _MENTION_KEY.sub(lambda found: names.get(found.group(0), found.group(0)), text)


def _post_text(
    message: ReceivedMessage, content: Mapping[str, object], bot_open_id: str
) -> tuple[str, list[tuple[str, str, str]]]:
    """A rich-text post as text, with the images and media in it as `(kind, key, name)`."""
    if "content" not in content:
        content = next((_mapping(v) for v in content.values() if _mapping(v)), {})
    lines: list[str] = []
    resources: list[tuple[str, str, str]] = []
    if title := _text(content.get("title")):
        lines.append(title)
    for row in _sequence(content.get("content")):
        parts: list[str] = []
        for raw in _sequence(row):
            element = _mapping(raw)
            tag = element.get("tag")
            if tag == "text":
                parts.append(_text(element.get("text")))
            elif tag == "a":
                label, href = _text(element.get("text")), _text(element.get("href"))
                parts.append(
                    f"{label} ({href})" if label and href and href != label else label or href
                )
            elif tag == "at":
                parts.append(_plain(message, _text(element.get("user_id")), bot_open_id))
            elif tag == "img":
                resources.append(("image", _text(element.get("image_key")), "image"))
            elif tag == "media":
                resources.append(("file", _text(element.get("file_key")), "video.mp4"))
            elif tag == "code_block":
                parts.append(
                    f"\n```{_text(element.get('language'))}\n{_text(element.get('text'))}\n```\n"
                )
            elif tag == "hr":
                parts.append("\n---\n")
        lines.append("".join(parts))
    return "\n".join(lines), resources


def message_body(
    message: ReceivedMessage, *, bot_open_id: str
) -> tuple[str, list[IncomingAttachment]] | None:
    """What a message says and carries, or `None` for a kind of message the bot does not read.

    Text and rich text are read as text; an image, a file, a voice message and a
    video are handles to fetch with a second request, never bytes. Stickers, cards,
    shared chats and the rest say nothing a model could answer.
    """
    try:
        content = _mapping(json.loads(message.content))
    except ValueError:
        return None
    kind = message.message_type
    text = ""
    # `(resource type, key, filename, duration in seconds)`
    found: list[tuple[str, str, str, float | None]] = []
    if kind == "text":
        text = _plain(message, _text(content.get("text")), bot_open_id)
    elif kind == "post":
        text, resources = _post_text(message, content, bot_open_id)
        found = [(rtype, key, name, None) for rtype, key, name in resources]
    elif kind == "image":
        found = [("image", _text(content.get("image_key")), "image", None)]
    elif kind == "file":
        found = [
            (
                "file",
                _text(content.get("file_key")),
                _text(content.get("file_name")) or "file",
                None,
            )
        ]
    elif kind == "audio":
        seconds = content.get("duration")
        found = [
            (
                "file",
                _text(content.get("file_key")),
                "voice.opus",
                seconds / 1000 if isinstance(seconds, int | float) else None,
            )
        ]
    elif kind == "media":
        found = [
            (
                "file",
                _text(content.get("file_key")),
                _text(content.get("file_name")) or "video.mp4",
                None,
            )
        ]
    else:
        return None
    attachments = [
        IncomingAttachment(
            filename=name,
            # An image's format is not on the event; the adapter reads it from the
            # file's first bytes (`describe_attachments`) rather than guessing.
            mime_type=UNTYPED
            if rtype == "image"
            else routed_type(None, name, recording=kind == "audio"),
            size=0,
            handle=f"{message.message_id}/{rtype}/{key}",
            duration_seconds=duration,
        )
        for rtype, key, name, duration in found
        if _RESOURCE_KEY.fullmatch(key)
    ]
    return text.strip(), attachments


def read_handle(handle: str) -> tuple[str, str, str]:
    """`(message id, resource type, resource key)` from an attachment handle.

    Raises:
        ValueError: For a handle this adapter did not make.
    """
    found = _HANDLE.fullmatch(handle)
    if found is None:
        raise ValueError("Not a Feishu attachment")
    return found.group(1), found.group(2), found.group(3)


def is_image_handle(handle: str) -> bool:
    """Whether a handle names an image resource rather than a file."""
    found = _HANDLE.fullmatch(handle)
    return found is not None and found.group(2) == "image"


def feishu_file_type(filename: str) -> str:
    """The `file_type` the upload API wants for a name; `stream` for any other file."""
    suffix = filename.rpartition(".")[2].lower() if "." in filename else ""
    return _FILE_TYPES.get(suffix, "stream")


def chunks(text: str, limit: int = MESSAGE_LIMIT_CHARS) -> list[str]:
    """The text in pieces a card takes, each cut at a line break where one is near."""
    pieces: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = limit
        newline = rest.rfind("\n", 0, cut)
        if newline > cut // 2:
            cut = newline + 1
        pieces.append(rest[:cut])
        rest = rest[cut:]
    pieces.append(rest)
    return pieces


def defuse(text: str) -> str:
    """The text with the markup a card would act on made inert."""
    return _ACTIVE_TAG.sub("\uff1c", text)


def press_value(bot_id: str, chat_key: str, value: str) -> dict[str, str]:
    """What a card button sends back: its value, the conversation it was drawn for, our signature.

    Feishu signs the callback, so a press is a real person's click; the signature
    says the button is one this deployment drew for *this* bot and conversation,
    so a press cannot name a destination nobody offered.
    """
    return {
        PRESS_PARAMETER_VALUE: value,
        PRESS_PARAMETER_CHAT: chat_key,
        PRESS_PARAMETER_SIGNATURE: sign_press(bot_id, _signed(chat_key, value)),
    }


def _signed(chat_key: str, value: str) -> str:
    return f"feishu:{chat_key}:{value}"


def read_press(bot_id: str, action_value: Mapping[str, object]) -> tuple[str, str] | None:
    """`(value, conversation)` of a button this bot drew, or `None` for any other value."""
    value = _text(action_value.get(PRESS_PARAMETER_VALUE))
    chat_key = _text(action_value.get(PRESS_PARAMETER_CHAT))
    signature = _text(action_value.get(PRESS_PARAMETER_SIGNATURE))
    if not value or not chat_key or not signature:
        return None
    expected = sign_press(bot_id, _signed(chat_key, value))
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        return None
    return value, chat_key


def card(
    text: str, choices: Sequence[ChannelChoice] = (), *, bot_id: str = "", chat_key: str = ""
) -> str:
    """A shared card, as the JSON string the API takes: markdown, then a button per choice.

    Version 2.0, whose markdown element draws headings, lists, code and links, and
    which Feishu updates in place for every reader (`update_multi`).
    """
    elements: list[dict[str, object]] = [{"tag": "markdown", "content": defuse(text) or " "}]
    for choice in choices:
        behavior: dict[str, object] = (
            {"type": "open_url", "default_url": choice.url}
            if choice.url
            else {"type": "callback", "value": press_value(bot_id, chat_key, choice.value)}
        )
        button: dict[str, object] = {
            "tag": "button",
            "text": {"tag": "plain_text", "content": choice.label[:80]},
            "type": {"primary": "primary", "danger": "danger"}.get(choice.style or "", "default"),
            "behaviors": [behavior],
        }
        elements.append(button)
    return json.dumps(
        {
            "schema": "2.0",
            "config": {"update_multi": True},
            "body": {"elements": elements},
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
