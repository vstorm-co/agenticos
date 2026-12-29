import asyncio
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from app.agents.capabilities.channel_tools import (
    ChannelDetails,
    ChannelDirectoryUnsupported,
    ChannelMember,
    ChannelPost,
    ChannelSummary,
)
from app.agents.capabilities.channel_tools._directory import (
    ChannelListPage,
    HistoryPage,
    HistoryQuery,
)
from app.core.memory_keys import room_owner_key
from app.services.channels import connection_state
from app.services.channels.exceptions import ChannelNotConfigured

logger = logging.getLogger(__name__)

# Handles every chat platform reserves for addressing the room, rather than one
# member of it. They match the shape of an agent slug, so `@channel deploying at
# five` parsed as a mention of an agent called `channel` - and because a
# channel-wide mention puts every member including the bot in the platform's own
# mention list, the bot read itself as named and answered "no agent here answers
# to @channel" under every announcement. Here rather than in `mentions`, because
# `agent_registry.slugify` reads the same set and cannot import that module.
ROOM_HANDLES = frozenset({"channel", "all", "here", "everyone"})


_BROADCAST_TEXT = re.compile(r"(?<![\w@])@(?:channel|all|here|everyone)(?![\w.-])", re.I)
_CODE = re.compile(r"```[\s\S]*?```|`[^`]*`")
_SLACK_BROADCAST = re.compile(r"<!(?:channel|group|here|everyone)(?:\|[^>]+)?>")


def mentionable_text(text: str) -> str:
    """Text outside code spans, with Mattermost's full-width mention prefix normalized."""
    return _CODE.sub("", text).replace("\uff20", "@")


def broadcast_mentioned(platform: str, text: str) -> bool:
    """Recognize room mentions outside code; Telegram uses explicit text aliases."""
    plain = mentionable_text(text)
    if platform == "slack":
        return _SLACK_BROADCAST.search(plain) is not None
    if platform in ("mattermost", "telegram"):
        return _BROADCAST_TEXT.search(plain) is not None
    return False


# Surface a conversation is happening on. "web" is the chat UI / API; the
# others are messaging platforms. Extend this when adding new channels.
ChannelType = Literal[
    "web",
    "slack",
    "telegram",
    "mattermost",
    "teams",
    "google_chat",
    "feishu",
    "sms",
    "email",
    "discord",
    "imessage",
    "matrix",
    "whatsapp",
    "zalo",
]

# Default access policy applied to new channel bots.  Imported by models and
# repositories so the literal is defined in exactly one place.
DEFAULT_ACCESS_POLICY: dict[str, Any] = {
    "mode": "open",
    "whitelist": [],
    "allowed_groups": [],
    "require_link": False,
    "respond_to_broadcasts": False,
    "rate_limit_rpm": 10,
    "denied_message": "You are not authorised to use this bot.",
}

# When a bot says what a turn cost, and when it only records it. Here beside the
# access policy for the same reason that one is: the literal is imported by the
# model, the repository and the service, and `app/db/models/**` cannot import a
# service without a cycle.
#
# `near_limit` rather than `off`: a bot that stops answering because an
# organization hit its cap looks broken, and the difference between "broken" and
# "out of budget" is somebody having said so beforehand. Rather than `always`,
# because a footer under every reply in a busy channel is the other way to make a
# warning useless.
DEFAULT_USAGE_REPORTING: dict[str, Any] = {
    "mode": "near_limit",
    "near_limit_percent": 80,
    "every_n": 10,
}


REACTION_EMOJI: dict[str, str] = {
    "thumbsup": "👍",
    "+1": "👍",
    "thumbsdown": "👎",
    "-1": "👎",
    "heart": "❤",
    "laughing": "😆",
    "joy": "😂",
    "smile": "😄",
    "tada": "🎉",
    "fire": "🔥",
    "eyes": "👀",
    "thinking_face": "🤔",
    "clap": "👏",
    "100": "💯",
    "pray": "🙏",
    "ok_hand": "👌",
    "rocket": "🚀",
    "writing_hand": "✍",
    "zap": "⚡",
    "hourglass": "⏳",
}


def channel_key(platform_chat_id: str) -> str:
    """The chat a message arrived in, with any thread stripped.

    Slack folds `thread_ts` into `platform_chat_id` as `channel:thread_ts` and
    Mattermost folds `root_id` in the same way, so the raw id identifies a
    *thread*. Anything scoped to the channel - a workspace shared across its
    threads, an API call about the channel itself - has to key on what is stable
    across them, which is the part before the colon. Every other platform's id
    is already the chat.

    Here rather than in `mentions`, where it started: `channels.membership`
    asks the platform about the channel too and must not drag the agent runtime
    in with the import - and two implementations of "which channel is this" is
    how one of them ends up asking Mattermost about a thread id.
    """
    return split_thread(platform_chat_id)[0]


def memory_room_key(platform: str, platform_chat_id: str, chat_type: str) -> str | None:
    """The memory store of the room a message arrived in, or `None` for a DM.

    Here rather than in `mentions`, and taking three *required* strings, because
    that is the difference between a safe default and an unsafe one. Deciding a
    chat has more than one listener needs the platform's own channel type, which
    stops at the router: the runner sees a `channel_key`, and a Slack direct
    message has one of those exactly like a channel does.

    **Anything that is not explicitly `private` is a room**, including a chat type
    this code has not seen. That is the conservative reading, and the reverse is a
    leak rather than a lost feature: a room run reads nobody's private notes,
    while a group conversation mistaken for a private one reads the speaker's
    own - and splices them into an answer the whole channel sees (#1470).

    Keyed on `channel_key`, not the raw id, so a room remembers across its threads
    rather than starting over in each one.
    """
    if chat_type == "private":
        return None
    return room_owner_key(platform, channel_key(platform_chat_id))


def split_thread(platform_chat_id: str) -> tuple[str, str]:
    """The chat and the thread a message's id folds together.

    Slack packs `channel:thread_ts` into `platform_chat_id` and Mattermost packs
    `channel:root_id` the same way; every other platform's id is the chat with an
    empty thread. `channel_key` keeps the channel half alone; this keeps both, for
    a reply that has to be posted back into the thread it came from. The empty
    string when there is no colon is what an unthreaded reply passes on, which each
    adapter reads as "top of the channel".
    """
    channel, _, thread = platform_chat_id.partition(":")
    return channel, thread


def thread_key(channel_id: str, *, thread_id: str, message_id: str | None) -> str:
    """The id a message's conversation is keyed on, threads included.

    **A thread is a conversation, wherever the thread is.** A message already in
    one keys on it; a message that is not yet in one keys on *itself*, because
    that is where the reply's thread will be rooted. Keyed on the bare channel
    the two would be different conversations, so the agent would answer a
    question and then, one message later in the thread it had just opened, have
    no memory of it - and every unrelated mention in that channel would pile
    into one conversation besides (#1339).

    That now holds in a **direct message** too, where the chat used to be the
    unit. One continuous conversation is the wrong default on a platform with
    threads: a DM never rolls over, so it walks past the context window in days
    and every turn pays for the whole history. Threading makes each question its
    own conversation, which is a per-topic context rather than one that has to
    be trimmed - and the cost is real and worth stating: a new message typed at
    the bottom of a DM starts fresh, so continuing means replying **inside the
    thread**. Conversations from before are not migrated; they stop being
    reached, and nothing in them is lost.

    A platform that identifies no message keys on the chat, which is what
    Telegram's ordinary chats would need - better one conversation per chat than
    one per unidentifiable turn - though Telegram has no threads and does not
    come through here at all.

    This is the only place that decides, and the adapters read the thread back
    out of the id with :func:`split_thread`. Two mechanisms - an id here and a
    `reply_to_message_id` fallback in each adapter - is what let them disagree.
    """
    if thread_id:
        return f"{channel_id}:{thread_id}"
    if not message_id:
        return channel_id
    return f"{channel_id}:{message_id}"


PLATFORM_NAMES: dict[str, str] = {
    "slack": "Slack",
    "telegram": "Telegram",
    "mattermost": "Mattermost",
    "teams": "Microsoft Teams",
    "google_chat": "Google Chat",
    "feishu": "Feishu / Lark",
    "discord": "Discord",
    "matrix": "Matrix",
    "whatsapp": "WhatsApp",
    "zalo": "Zalo",
    "sms": "SMS",
    "imessage": "iMessage",
    "email": "Email",
}
"""A chat platform's name as the product writes it; its key capitalised says "Sms"."""


def platform_name(platform: str) -> str:
    """The platform's own name, or its key capitalised for one this table does not know."""
    return PLATFORM_NAMES.get(platform, platform.capitalize())


@dataclass(frozen=True)
class IncomingAttachment:
    """A file somebody sent a bot, before it has been fetched.

    Metadata and a **handle**, not bytes. Every platform makes the file
    available behind a second authenticated request - Slack needs its private
    download URL fetched with the bot token, Telegram needs `getFile` to turn a
    `file_id` into a path, Mattermost needs `/files/{id}` - so parsing a webhook
    cannot produce the contents, and pretending otherwise would put an HTTP call
    inside a synchronous parser.

    The handle is whatever that platform's adapter needs to fetch it, and is only
    ever read by the adapter that produced it.
    """

    filename: str
    mime_type: str
    size: int
    """What the platform claims, which is what the size check is applied to
    before anything is downloaded. Re-checked against the bytes afterwards,
    because a claim is not a measurement."""

    handle: str
    """Opaque to everything but the adapter that made it."""

    duration_seconds: float | None = None
    """How long a recording is, where the platform says (Slack's `duration_ms`,
    Telegram's `duration`; Mattermost states none).

    Metadata, not a measurement, and absent on most files. Read so that a
    voice note's length can be recorded with its transcription without
    decoding the audio, which nothing in the image can do."""

    author_id: str | None = None
    """Who posted it, as the access policy names them, for a file read out of a
    thread the bot was brought into.

    What lets the router hold a file to the same admission as a message: a
    participant the bot's policy excludes must not get a file into the prompt
    that their words could not reach. `None` where the adapter does not say."""


@dataclass(frozen=True)
class OutgoingAttachment:
    """A file to post back, already in hand."""

    filename: str
    content: bytes
    mime_type: str = "application/octet-stream"


@dataclass
class IncomingMessage:
    """Normalised message from any messaging platform."""

    platform: str
    bot_id: str  # UUID str of the ChannelBot row
    platform_user_id: str
    platform_chat_id: str
    chat_type: str  # "private" | "group" - every adapter normalises to these two
    text: str
    raw: dict[str, Any] = field(default_factory=dict)
    platform_username: str | None = None
    platform_display_name: str | None = None
    message_id: str | None = None
    dedupe_claimed: bool = False
    """Request-only evidence that shared Redis admitted this delivery, not a fail-open path."""

    sent_at: datetime | None = None
    """When the person sent the message, as the platform says; `None` where it does not.

    A message never answers a question that was offered after it was sent (see
    `ChannelPrompts.reply`), so a message that waited behind other work is not
    taken for the answer to a question that did not exist yet.
    """
    broadcast_mention: bool = False
    addressed: bool | None = None
    """Whether this message named the bot, where the platform says.

    `None` means it did not say, and the two are not the same answer: a platform
    that reports mentions lets a bot sit in a busy channel and only speak when
    somebody asks it, while `None` leaves the behaviour a bot had before - answer
    whatever arrives, because what arrives is what that platform chose to deliver.

    Mattermost and Slack both set it, and both for the same reason: each can be
    handed every message in every channel the bot is in - Mattermost's socket
    always is, and a Slack app subscribed to `message.channels` is - so a default
    agent answering all of them is a bot that talks over a team it was invited
    to (agenticos#634 on Mattermost, and the same defect on Slack). Telegram
    delivers on its own subscription rules and leaves this unset.
    """

    platform_team_id: str | None = None
    """The workspace the sender is in, where one platform install spans several.

    Slack under Enterprise Grid: one org-wide app answers every workspace, and a
    streamed answer has to name the asker's own (#2084).
    """

    attachments: list[IncomingAttachment] = field(default_factory=list)
    """Files sent with this message, unfetched.

    A message with attachments and no text is a real message - somebody dropping
    a spreadsheet in with nothing to say about it - so the adapters no longer
    treat empty text as nothing to do. That was the previous behaviour and it
    meant a file sent to a bot was silently dropped and the agent answered about
    a document it never received.
    """

    discord_roles_checked_for: tuple[str, str, str] | None = None
    """Trusted preflight metadata: bot, linked user and identity; never read from raw payloads."""

    edit_admitted: bool = False
    """A durable queue receipt authorized this edit while its ignored-original receipt existed."""

    discord_interaction: tuple[str, str] | None = field(default=None, repr=False)
    """Application and token for a deferred response, encrypted before persistence."""
    locale: str = "en"
    """The language the bot's own words take for this sender (`channels.i18n`). Set by
    the router once it knows who sent it: `ingress` does not carry it through the
    queue, so an adapter that reads a platform language must add it there first."""

    authorization_generation: UUID | None = None
    """Trusted generation recorded when an authenticated WhatsApp delivery was queued."""


@dataclass
class OutgoingMessage:
    """Reply to send back to the platform.

    When `image_png` is set, adapters send it as a photo/file with
    `text` used as the caption; otherwise a plain text message is sent.
    """

    platform_chat_id: str
    text: str
    parse_mode: str | None = None  # "Markdown" | "HTML" | None
    reply_to_message_id: str | None = None
    image_png: bytes | None = None
    image_filename: str = "chart.png"
    final: bool = False
    """The last edit of a reply written in place: the answer is whole and may be formatted."""
    locale: str = "en"
    """The language of the words an adapter adds itself - a rating card's question and buttons."""
    attachments: list[OutgoingAttachment] = field(default_factory=list)
    """Files to post with the reply.

    `image_png` is kept beside this rather than folded into it. A chart is not an
    attachment on any of these platforms - it is a *photo*, rendered inline, which
    is the whole reason `charts` produces one - and every adapter sends it through
    a different call. Collapsing the two would make every chart arrive as a
    downloadable file.
    """
    # Where the platform lives, for the ones that are not a single SaaS host.
    # Slack and Telegram ignore it; a Mattermost bot cannot send without it,
    # because every deployment is somebody's own server.
    api_base_url: str | None = None
    run_id: str | None = None
    """The run this message answers, or the run waiting on this prompt, so a platform that cannot deliver it now can deliver it later (WhatsApp outside its 24-hour window). `None` for anything else, which is sent now or not at all."""
    notice: str | None = None
    """The key of a fixed platform sentence (`handback.NOTICES`) when the text is that sentence and not an answer; a platform with a send window holds the key, never the text, and sends it without callback data."""


CHANNEL_COMMANDS: tuple[tuple[str, str], ...] = (
    ("start", "Say hello"),
    ("agents", "Who answers here, and what it does"),
    ("new", "Start a new conversation"),
    ("status", "Show the state of your latest task in this thread"),
    ("stop", "Stop your active task before its next model request"),
    ("link", "Connect your chat account to your account"),
    ("unlink", "Disconnect your account"),
    ("help", "Show the commands"),
)
"""The commands every channel bot answers, for `/help` and Telegram's command menu."""


PRESS_PREFIX = "aos:"
"""What a button's value starts with, so a press is told from other callbacks."""

FEEDBACK_PREFIX = "aosfb:"
"""What a feedback button's value starts with - a rating, not an answer to a prompt."""


def feedback_value(run_id: str, *, helpful: bool) -> str:
    """The value a thumbs button carries: the run whose answer it rates, and how (#2084)."""
    return f"{FEEDBACK_PREFIX}{run_id}:{'+' if helpful else '-'}"


def read_feedback(value: str) -> tuple[str, bool] | None:
    """The run and the verdict a feedback button's value names, or `None`."""
    if not value.startswith(FEEDBACK_PREFIX):
        return None
    run_id, _, verdict = value.removeprefix(FEEDBACK_PREFIX).partition(":")
    if verdict not in ("+", "-"):
        return None
    return run_id, verdict == "+"


StepStatus = Literal["in_progress", "complete", "error"]
StepDisplay = Literal["timeline", "plan"]


@dataclass(frozen=True)
class StepSource:
    """A page a step read, so the asker can open it from the step."""

    url: str
    title: str


@dataclass(frozen=True)
class AnswerStep:
    """One thing the agent did on the way to an answer: a tool call, by what it does."""

    id: str
    title: str
    status: StepStatus
    sources: tuple[StepSource, ...] = ()


class NativeAnswer(ABC):
    """An answer the platform itself renders while it is written (#2084).

    Slack's AI apps draw streamed text and a timeline of steps - each tool call
    a row going from in progress to done or failed - where the other platforms
    only get a message rewritten once a second. An adapter that has one returns
    it from :meth:`ChannelAdapter.open_answer`; the router writes into it and
    finishes it, and never edits it the way it edits a placeholder.
    """

    handle: str
    """The message, for rewriting it whole when the finished answer differs."""

    @abstractmethod
    async def append(self, text: str) -> None:
        """Add the next fragment of the answer."""

    @abstractmethod
    async def step(self, step: AnswerStep) -> None:
        """Show a step starting, or how it ended."""

    @abstractmethod
    async def finish(self, text: str, *, failed: bool, feedback_run_id: str | None) -> None:
        """End the answer with what is still unsent of it.

        `feedback_run_id` asks for the thumbs that rate it; `None` for a refusal or
        a failure, which have no answer to rate.
        """


def press_value(prompt_id: str, choice: int | None) -> str:
    """The value a button carries: the prompt it answers and which choice, or skip.

    Short on purpose - a Telegram button's `callback_data` holds 64 bytes - and
    naming nothing but the row: what the choice means is read back from it.
    """
    return f"{PRESS_PREFIX}{prompt_id}:{'s' if choice is None else choice}"


def read_press(value: str) -> tuple[str, int | None] | None:
    """The prompt and choice a button's value names, or `None` for anything else."""
    if not value.startswith(PRESS_PREFIX):
        return None
    prompt_id, _, choice = value.removeprefix(PRESS_PREFIX).partition(":")
    if choice == "s":
        return prompt_id, None
    if not choice.isdigit():
        return None
    return prompt_id, int(choice)


@dataclass
class ChannelChoice:
    """One button: what it reads, and the value a press sends back."""

    label: str
    value: str
    style: str | None = None
    """`primary` or `danger` where a platform colours buttons, `None` for neither."""
    url: str | None = None


@dataclass
class PromptMessage:
    """A message with buttons - an approval to decide or a question to answer."""

    platform_chat_id: str
    text: str
    choices: list[ChannelChoice]
    bot_id: str = ""
    """The bot posting it, for a platform whose buttons call back a per-bot URL."""
    api_base_url: str | None = None
    run_id: str | None = None
    """The run this message answers, or the run waiting on this prompt, so a platform that cannot deliver it now can deliver it later (WhatsApp outside its 24-hour window). `None` for anything else, which is sent now or not at all."""


@dataclass
class IncomingPress:
    """Somebody pressed one of the bot's buttons."""

    platform: str
    bot_id: str
    platform_user_id: str
    platform_chat_id: str
    value: str
    platform_username: str | None = None
    message_id: str | None = None
    """The message the button was on, so the answer can replace the buttons."""
    prompt_text: str | None = None
    """What that message said, where the platform hands it back with the press."""
    ack_id: str | None = None
    """What a platform needs told the press arrived - Telegram's callback query id."""
    trigger_id: str | None = None
    """What opens a form in reply to the press - Slack's modal, Mattermost's dialog."""
    delivery_id: str | None = None
    """The platform's id for this press's own delivery, where it may deliver one press twice.

    WhatsApp's tap wamid. `None` where the platform never redelivers a press.
    """
    locale: str = "en"
    """The language of what the press is answered with, once the presser is known."""


@dataclass
class FeedbackComment:
    """What somebody said was wrong with an answer they rated down (#2084)."""

    platform: str
    bot_id: str
    platform_user_id: str
    run_id: str
    text: str


class ChannelAdapter(ABC):
    """One messaging platform, behind the interface the router speaks.

    An adapter is a singleton serving every bot on its platform, so anything
    per bot - a self-hosted server's address, a Slack app's own token - is
    registered against the bot id through :meth:`prepare_connection` before a
    stream opens, never read off a row at send time.

    **HTTP clients, decided once here rather than three times.** REST traffic
    the adapter makes itself goes through one `httpx.AsyncClient` per adapter,
    built in `__init__` and closed in :meth:`aclose`: a streamed turn is dozens
    of calls to one host, and a client per call throws the pool away before it
    is reused, paying a TLS handshake each time (#952). A vendor SDK object is
    the exception and is built per call inside a context manager that closes
    it: aiogram's `Bot` opens a session it leaks unless closed, and slack-sdk's
    `AsyncWebClient` is a thin wrapper that holds nothing worth keeping. So
    Mattermost is one client; Slack is one client for its own downloads and an
    SDK object per send; Telegram is an SDK object per call, closed on the way
    out. What none of them does is build an `httpx.AsyncClient` per message.
    """

    platform: str  # class-level constant e.g. "telegram"

    buttons_outlive_a_press: bool = True
    """Whether a message's buttons can still be pressed after one was.

    Where they can't, a multi-select question is offered again after each pick.
    """

    def prepare_connection(  # noqa: B027
        self,
        bot_id: str,
        *,
        api_base_url: str | None,
        app_token: str | None,
        approved_guild_ids: tuple[str, ...] = (),
    ) -> None:
        """Register what this bot's connection needs before the stream opens.

        The adapter is one object serving every bot, so a per-bot fact - a
        self-hosted server's address, a Slack app's `xapp-` token or Discord's
        approved server IDs - is keyed on
        the bot id here, and a stream opened before this ran would have nowhere
        to connect. A platform that needs neither leaves it alone; the supervisor
        calls it on every adapter the same way, which is what replaced reaching
        for two differently named methods by `getattr`.
        """

    async def resolve_addressing(self, bot_token: str, incoming: IncomingMessage) -> bool | None:
        """Whether this message directly names this bot, resolving identity where needed."""
        return incoming.addressed

    @abstractmethod
    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Send a reply back to the platform."""

    async def send_notification(
        self, bot_token: str, msg: OutgoingMessage, *, context_url: str | None
    ) -> None:
        """Deliver one notice; rich platforms may render its canonical case link."""
        if context_url:
            msg = replace(msg, text=f"{msg.text}\n\n{context_url}")
        await self.send_message(bot_token, msg)

    async def begin_reply(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Post a message that will be rewritten as the answer arrives.

        Returns a handle to pass back to :meth:`update_reply`, or `None` when
        this platform cannot edit what it has sent. `None` is not a failure: the
        caller falls back to posting one finished message, which is what every
        adapter did before this existed.

        Not abstract for that reason - an adapter that cannot stream should not
        have to say so in a stub, and a new one is correct on the day it is
        written.
        """
        return None

    async def update_reply(self, bot_token: str, msg: OutgoingMessage, handle: str) -> str | None:
        """Rewrite the message `handle` names.

        Only ever called with a handle this adapter returned, so an adapter that
        cannot stream never reaches it. Returns the id of the message that now
        ends the reply when that is not `handle` - a final edit too long for one
        message continues in new ones - and `None` otherwise.
        """
        raise NotImplementedError(f"{self.platform} cannot edit a message it has sent")

    async def open_answer(
        self, bot_token: str, incoming: IncomingMessage, *, steps: StepDisplay
    ) -> NativeAnswer | None:
        """Start an answer the platform renders natively, or `None` to edit one instead.

        `steps` is how its tool calls read: a `timeline` of rows, or one `plan`.

        `None` by default, and on a failure to start: the router then answers
        with a placeholder it rewrites, which every platform can show (#2084).
        """
        return None

    async def offer_feedback(  # noqa: B027 - most platforms have no buttons to add
        self, bot_token: str, msg: OutgoingMessage, handle: str, run_id: str, *, bot_id: str
    ) -> None:
        """Put thumbs-up and thumbs-down under a finished answer, where the platform can.

        Silent by default: rating an answer is a nicety, and a platform without
        buttons simply does not offer it.
        """

    async def settle_feedback(  # noqa: B027 - Slack's own thumbs show what was pressed
        self, bot_token: str, press: IncomingPress, helpful: bool
    ) -> None:
        """Say a rating was taken, where the platform's buttons do not show it themselves."""

    async def ask_feedback_comment(  # noqa: B027 - most platforms have no form to open
        self, bot_token: str, press: IncomingPress, run_id: str, *, bot_id: str
    ) -> None:
        """Ask what was wrong with an answer somebody just rated down, in a form."""

    async def react_to_message(
        self,
        bot_token: str,
        channel_id: str,
        message_id: str,
        emoji: str,
        *,
        api_base_url: str | None,
    ) -> None:
        """Apply one real reaction after verifying the target is in the selected channel."""
        raise ChannelDirectoryUnsupported("This platform does not support agent-chosen reactions")

    async def acknowledge_message(  # noqa: B027 - a no-op where the platform has no reactions
        self,
        bot_token: str,
        incoming: IncomingMessage,
        reaction: str,
        *,
        api_base_url: str | None = None,
    ) -> None:
        """React to a question the moment it arrives, so the asker sees it was heard."""

    async def typing(self, bot_id: str, msg: OutgoingMessage) -> None:  # noqa: B027
        """Show that the bot is composing, if the platform has such a thing.

        Keyed on the bot rather than the token because the platforms that offer
        this offer it over a connection the adapter already holds. Silent by
        default and never fatal: a missing typing indicator is a smaller problem
        than the answer it precedes.

        Not abstract, and deliberately a no-op rather than a raise: every caller
        would otherwise have to ask whether the platform has one, and the answer
        "it does not" is the same as "nothing happened".

        The `noqa` is that decision: B027 wants an empty method on an abstract
        base to be abstract, and making it so would force every adapter to write
        the same stub for a feature only some platforms have.
        """

    async def vouched_email(self, bot_token: str, incoming: IncomingMessage) -> str | None:
        """The sender's address, where this deployment signs people in through the same directory.

        `None` by default, which leaves linking to the link flow. A platform whose
        roster comes from the identity provider the deployment's own sign-in uses -
        Teams in the deployment's Entra tenant - can answer, and an unlinked sender
        is then linked to the member who signed in with that address (#1985).
        """
        return None

    async def vouched_username(
        self, incoming: IncomingMessage, *, api_base_url: str | None
    ) -> str | None:
        """The sender's username at this deployment's OIDC provider, if the platform's accounts are its (#3736).

        `None` by default, which leaves linking to the link flow. Asked only
        when `vouched_email` had no answer. `api_base_url` is the bot's own
        server, from its row - never from anything the platform sent.
        """
        return None

    async def welcome(
        self,
        bot_token: str,
        email: str,
        text: str,
        *,
        api_base_url: str | None,
        places: Sequence[str] = (),
    ) -> bool:
        """Greet one person directly, found by their address (#2301).

        `False` by default, and wherever they are not in this workspace or the
        platform cannot start a chat with them. `places` are conversations this
        bot is in, for a platform with no directory to search: Teams finds people
        in their rosters.
        """
        return False

    async def download_attachment(
        self, bot_token: str, attachment: IncomingAttachment, *, max_bytes: int | None = None
    ) -> bytes:
        """Fetch what somebody sent, using this platform's own second request.

        Not abstract: a platform this build cannot fetch files from is better off
        saying so than forcing every adapter to implement a stub. A surface that
        never produces attachments never calls this.

        `max_bytes` narrows the adapter's own size limit for this one fetch; an
        adapter that streams stops there, and the rest ignore it.

        Raises:
            NotImplementedError: If this platform's adapter cannot fetch files.
                Reported to the sender rather than swallowed - a bot that ignores
                an attachment looks like a bot that read it.
        """
        raise NotImplementedError(f"{self.platform} attachments cannot be downloaded yet")

    async def describe_attachments(
        self, bot_token: str, attachments: list[IncomingAttachment]
    ) -> list[IncomingAttachment]:
        """The attachments with what the parser could not know filled in.

        Called by the router before it decides which attachments are voice
        notes, since that decision reads the type. Most platforms put the name,
        size and type on the event, so the default returns the list unchanged.
        An adapter whose payload can carry a bare id - a Mattermost outgoing
        webhook - looks the rest up here, where an HTTP call is allowed and a
        synchronous parser's is not.
        """
        return attachments

    #
    # The implementation half of `app.agents.capabilities.channel_tools`: the
    # capability declares one shape for all three platforms so an agent does not
    # have to know which one it is standing on, and each adapter answers it with
    # its own API. None of them is abstract, and every one raises by default -
    # a platform that has no equivalent says so with a sentence somebody in a
    # chat window can read, rather than every adapter writing four stubs for
    # questions its platform cannot answer.
    #
    # `api_base_url` is here for the same reason it is on `OutgoingMessage`:
    # Mattermost is self-hosted, so there is no address to assume. Slack and
    # Telegram ignore it.

    async def joined_channels(
        self,
        bot_token: str,
        *,
        api_base_url: str | None,
        query: str,
        limit: int,
        cursor: str | None,
    ) -> ChannelListPage:
        """List only joined destinations; unsupported platforms must say so."""
        raise ChannelDirectoryUnsupported("This platform cannot enumerate a bot's joined channels")

    async def require_joined_channel(
        self,
        bot_token: str,
        channel_id: str,
        *,
        api_base_url: str | None,
    ) -> None:
        """Verify current bot membership before an explicit cross-channel operation."""
        raise ChannelDirectoryUnsupported("This platform cannot verify cross-channel access")

    async def require_channel_thread(
        self,
        bot_token: str,
        channel_id: str,
        thread_id: str,
        *,
        api_base_url: str | None,
    ) -> None:
        """Verify a selected root belongs to the selected channel."""
        raise ChannelDirectoryUnsupported("This platform cannot verify the selected thread")

    async def channel_details(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None
    ) -> ChannelDetails:
        """Name, purpose, topic and size of one channel.

        Raises:
            ChannelDirectoryUnsupported: If this platform does not tell a bot.
        """
        raise ChannelDirectoryUnsupported(f"{self.platform} cannot describe a channel to a bot.")

    async def channel_members(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None, limit: int
    ) -> list[ChannelMember]:
        """Who is in one channel, up to `limit`.

        Raises:
            ChannelDirectoryUnsupported: If this platform does not tell a bot.
        """
        raise ChannelDirectoryUnsupported(f"{self.platform} cannot list a channel's members.")

    async def channel_server(self, bot_token: str, channel_id: str) -> str | None:
        """The server a channel belongs to, for a platform that approves access by server.

        `None` by default, and for a channel with no server (a direct message) or
        one the bot can no longer see. Only a platform whose access policy names
        servers answers; a sender rebuilt from a stored run has no server id, and
        this is how admission asks the platform for the current one.
        """
        return None

    async def is_channel_member(
        self, bot_token: str, channel_id: str, platform_user_id: str, *, api_base_url: str | None
    ) -> bool:
        """Whether one platform account is currently in one channel.

        Asked per account rather than read off :meth:`channel_members`, because
        that list cannot carry the answer: on Telegram it is only the
        administrators, and on the other two it stops at `limit` - so an
        ordinary member of a large room would read as absent. This is the
        question `/chat`'s participant model puts to the platform before a
        thread is shown (#641).

        Raises:
            ChannelDirectoryUnsupported: If this platform does not tell a bot.
        """
        raise ChannelDirectoryUnsupported(
            f"{self.platform} cannot say whether an account is in a channel."
        )

    async def search_channels(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None, query: str, limit: int
    ) -> list[ChannelSummary]:
        """Channels matching `query` within the bot's reach.

        `channel_id` is the channel the run is in, not one to search: on
        Mattermost it is what the team to search is resolved from, because a bot
        token has no business enumerating a whole server.

        Raises:
            ChannelDirectoryUnsupported: If this platform has no channel search.
        """
        raise ChannelDirectoryUnsupported(f"{self.platform} has no channel search for a bot.")

    async def channel_history_page(
        self,
        bot_token: str,
        channel_id: str,
        *,
        api_base_url: str | None,
        limit: int,
        thread_id: str | None,
        filters: HistoryQuery,
    ) -> HistoryPage:
        """Read a bounded, filtered page where the platform supports native paging."""
        raise ChannelDirectoryUnsupported(
            f"{self.platform} does not support filtered, paginated history here. "
            "Read recent history without filters instead."
        )

    async def channel_history(
        self,
        bot_token: str,
        channel_id: str,
        *,
        api_base_url: str | None,
        limit: int,
        thread_id: str | None = None,
    ) -> list[ChannelPost]:
        """The last `limit` messages in one conversation, newest last.

        `thread_id` is the conversation the agent is actually in. On a platform
        with threads the channel and the thread are different transcripts, and
        the agent answering inside a thread was being handed the *channel's* -
        so "summarise what we decided above" summarised whatever else the room
        had been saying. An adapter that supports threads reads the thread when
        it is given one; `None` is the channel, which is what a top-level
        message is in.

        Raises:
            ChannelDirectoryUnsupported: If this platform does not let a bot read
                messages it was not sent.
        """
        raise ChannelDirectoryUnsupported(
            f"{self.platform} does not let a bot read a channel's history."
        )

    async def thread_attachments(
        self,
        bot_token: str,
        channel_id: str,
        *,
        thread_id: str,
        api_base_url: str | None,
        limit: int,
    ) -> list[IncomingAttachment]:
        """Files posted in a thread before we were brought into it, as handles.

        Separate from `channel_history` rather than carried on `ChannelPost`,
        because of the layering: `ChannelPost` is the *capability's* contract and
        lives in `app/agents/capabilities/channel_tools`, which this module
        imports from - so a handle, which is transport, cannot hang off it
        without inverting that. One method here answers with the transport type
        and nothing has to move.

        Handles, not bytes, like `IncomingAttachment` everywhere else: fetching
        belongs to `ChannelAttachmentService`, which validates the size and
        stores the row.

        Raises:
            ChannelDirectoryUnsupported: If this platform has no threads, or does
                not let a bot read messages it was not sent.
        """
        raise ChannelDirectoryUnsupported(
            f"{self.platform} does not let a bot read a thread's files."
        )

    @abstractmethod
    async def start_polling(self, bot_id: str, bot_token: str) -> None:
        """Start long-polling loop for this bot (dev mode)."""

    @abstractmethod
    async def stop_polling(self, bot_id: str) -> None:
        """Stop polling for this bot."""

    async def aclose(self) -> None:
        """Release long-lived resources at shutdown.

        A no-op by default; an adapter that holds a reused HTTP client (#952)
        overrides this to close it. Called once, after polling has stopped and
        background work has drained.
        """
        return

    @abstractmethod
    async def register_webhook(self, bot_token: str, url: str, secret: str | None) -> bool:
        """Register webhook URL with the platform. Returns True on success."""

    @abstractmethod
    async def delete_webhook(self, bot_token: str) -> bool:
        """Remove webhook from the platform."""

    @abstractmethod
    def verify_webhook_signature(
        self, headers: dict[str, str], secret: str, body: str | None = None
    ) -> bool:
        """Verify that a webhook request came from the platform.

        Args:
            headers: HTTP request headers.
            secret: The shared secret / signing key for this platform.
            body: Raw request body string. Required by platforms that sign the
                body (e.g. Slack HMAC-SHA256). Optional for platforms that use a
                header-only token (e.g. Telegram).
        """

    @abstractmethod
    def parse_incoming(self, raw_payload: dict[str, Any], bot_id: str) -> IncomingMessage | None:
        """Parse raw platform payload into IncomingMessage. Return None to ignore."""

    async def send_prompt(self, bot_token: str, prompt: PromptMessage) -> None:
        """Post a message with a button per choice.

        This default is for a platform with no buttons: the choices are written
        out under the text, and deciding happens in the console the text points
        at. Slack, Telegram and Mattermost override it.
        """
        listed = "\n".join(f"- {choice.label}" for choice in prompt.choices)
        await self.send_message(
            bot_token,
            OutgoingMessage(
                platform_chat_id=prompt.platform_chat_id,
                text=f"{prompt.text}\n{listed}",
                api_base_url=prompt.api_base_url,
                run_id=prompt.run_id,  # the text list still waits on this run
            ),
        )

    def press_matches_chat(self, press: IncomingPress, platform_chat_id: str) -> bool:
        """Whether a press came from the chat its prompt was posted in, where the platform can say.

        WhatsApp can, because a chat is one customer. Slack and Mattermost thread ids
        make that comparison unsafe, so the default does not compare.
        """
        return True

    async def acknowledge(  # noqa: B027 - most platforms need no acknowledgement
        self, bot_token: str, press: IncomingPress
    ) -> None:
        """Tell the platform the press arrived, before the work it starts.

        Telegram spins the pressed button until it is told; the others answered
        the press with the request's own 200.
        """

    async def settle_prompt(  # noqa: B027 - a no-op where nothing can be edited, as `typing`
        self, bot_token: str, press: IncomingPress, text: str
    ) -> None:
        """Replace the pressed message's buttons with what was chosen.

        Silent where the platform cannot edit a message: the answer that follows
        says what happened anyway.
        """


RECONNECT_FLOOR_SECONDS = 5.0
RECONNECT_CEILING_SECONDS = 60.0


async def supervise_stream(
    bot_id: str,
    *,
    platform: str,
    session: Callable[[], Awaitable[None]],
    failing: str,
) -> None:
    """Run one bot's inbound stream, session after session, until cancelled.

    The one reconnect loop for Telegram long-polling, Slack Socket Mode and the
    Mattermost event stream. Each adapter used to carry its own, and the three
    disagreed: one backed off, two retried every five seconds flat; two knew a
    configuration error from a crash, one retried a rejected bot token for ever,
    a traceback every five seconds. A reconnect fix had to find three loops.

    `session` opens one connection and returns when it ends or raises when it
    fails. A session that ends is reopened after `RECONNECT_FLOOR_SECONDS`; one
    that raises is reopened after a wait that doubles up to
    `RECONNECT_CEILING_SECONDS`, so a server down for an hour is not hammered 720
    times by every bot on it. A clean session resets the wait.

    `ChannelNotConfigured` is not a crash and not something a retry fixes - an
    operator has to add the token or the server URL - so it is recorded once
    and the loop stops. `failing` is what the connection row says while a
    session keeps crashing.

    The wait is outside the `except` on purpose: a session may return without
    ever awaiting (a row not filled in yet), and awaiting a coroutine that never
    suspends does not yield to the event loop. Without the wait this loop spun
    at 100% CPU and nothing else on the process - the health check included -
    was scheduled again. The line logged before each wait names the delay it is
    about to wait, so the doubling happens after it.
    """
    delay = RECONNECT_FLOOR_SECONDS
    while True:
        try:
            await session()
        except asyncio.CancelledError:
            raise
        except ChannelNotConfigured as exc:
            logger.warning("%s not started for bot %s: %s", platform, bot_id, exc.message)
            await connection_state.record_down(bot_id, exc.message)
            return
        except Exception:
            logger.exception("%s failed for bot %s, retrying in %.0fs", platform, bot_id, delay)
            await connection_state.record_down(bot_id, failing)
            wait, delay = delay, min(delay * 2, RECONNECT_CEILING_SECONDS)
        else:
            wait = delay = RECONNECT_FLOOR_SECONDS
        await asyncio.sleep(wait)


def is_run_control(text: str) -> bool:
    """Recognize native command suffixes without treating ordinary prose as control."""
    stripped = text.strip().casefold()
    if stripped in {"status", "stop"}:
        return True
    return stripped.partition(" ")[0].partition("@")[0] in {"/status", "/stop"}
