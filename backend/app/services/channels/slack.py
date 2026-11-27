"""Slack channel adapter using slack-sdk.

Supports:
- Events API (webhook mode) - production
- Socket Mode (polling equivalent) - development
- Thread-aware sessions: messages in a Slack thread get their own
  ChannelSession / Conversation (thread_ts folded into platform_chat_id)
- @mention detection in channels
"""

import asyncio
import contextlib
import hashlib
import hmac
import html
import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx
from pydantic import JsonValue
from slack_sdk.errors import SlackApiError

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
from app.core.security import encode_untrusted
from app.services.channels import connection_state
from app.services.channels.attachments import routed_type
from app.services.channels.base import (
    ChannelAdapter,
    ChannelChoice,
    IncomingAttachment,
    IncomingMessage,
    IncomingPress,
    NativeAnswer,
    OutgoingMessage,
    PromptMessage,
    StepDisplay,
    broadcast_mentioned,
    mentionable_text,
    split_thread,
    supervise_stream,
    thread_key,
)
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.notification_send import NotificationRateLimited, retry_after_seconds
from app.services.channels.slack_answer import SlackNativeAnswer, feedback_block

if TYPE_CHECKING:
    from slack_sdk.web.async_client import AsyncWebClient

logger = logging.getLogger(__name__)

_NO_UNFURL: dict[str, Any] = {"unfurl_links": False, "unfurl_media": False}
"""Passed on every message the bot posts.

An answer's links are chosen by whatever the agent read, and an unfurl is Slack's
servers fetching each one as the message lands. Slack takes the flags on
`chat.postMessage` only: an edit, a streamed answer and a file's comment carry
none, and unfurl there as the workspace's settings decide.
"""

_SPOKEN_SUBTYPES = frozenset({"file_share"})
"""Message subtypes that are still somebody talking to the bot.

Slack stamps a `subtype` on a `message` event for two unrelated reasons: the
platform describing the channel - an edit, a deletion, a join, a topic change -
and a person sending something richer than plain text. Refusing every subtype
treats the second as the first, and `file_share` is the one that costs: a message
with a file attached carries it, so **every image and document sent to a Slack bot
was dropped before `_attachments` ever ran** - with the whole attachment path
written, tested and unreachable, and the caption on the file discarded with it.

An allowlist rather than a deny-list of the platform's own subtypes, because the
platform adds subtypes and the ones worth answering are the short list.
`thread_broadcast` is deliberately not here: it is a thread reply *also* posted to
the channel, so it arrives beside the reply itself and answering both would be
answering twice.
"""

_MEMBERSHIP_PAGES = 50
"""How far `is_channel_member` will walk `conversations.members`.

At Slack's 1000 ids per page this covers a fifty-thousand-member channel,
which is a bound on a runaway cursor rather than on any real room.
"""

_FILE_HOSTS = ("slack.com", "slack-files.com")
"""Where Slack serves a file's `url_private`; the bot token is sent nowhere else."""


_BUTTON_LABEL = 75
"""The longest text Slack takes on a button."""


def _button(choice: ChannelChoice, index: int) -> dict[str, Any]:
    """One Block Kit button. `action_id` must be unique within its block."""
    button: dict[str, Any] = {
        "type": "button",
        "action_id": f"aos_{index}",
        "text": {"type": "plain_text", "text": choice.label[:_BUTTON_LABEL]},
        "value": choice.value,
    }
    if choice.style is not None:
        button["style"] = choice.style
    return button


def _slack_file_host(url: str) -> str | None:
    """The host of a Slack file URL, or `None` if it is not one of Slack's over TLS."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return None
    if any(host == root or host.endswith(f".{root}") for root in _FILE_HOSTS):
        return host
    return None


class SlackAdapter(ChannelAdapter):
    """Concrete Slack adapter using slack-sdk."""

    platform: str = "slack"

    def __init__(self) -> None:
        # One client per adapter for the file downloads below, not one per call,
        # so fetching several attachments from one Slack turn reuses the
        # connection rather than handshaking each time (#952). Sends go through
        # the slack-sdk WebClient, which is per bot token, not through this.
        self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        self._socket_tasks: dict[str, asyncio.Task[None]] = {}
        # Each bot is its own Slack app, so Socket Mode connects with that
        # bot's xapp- token. Registered before polling starts, the same way
        # Mattermost's per-bot server address is.
        self._app_tokens: dict[str, str] = {}

    def remember_app_token(self, bot_id: str, app_token: str) -> None:
        """Register the app-level token Socket Mode will connect with."""
        self._app_tokens[bot_id] = app_token

    def prepare_connection(
        self,
        bot_id: str,
        *,
        api_base_url: str | None,
        app_token: str | None,
        approved_guild_ids: tuple[str, ...] = (),
    ) -> None:
        if app_token:
            self.remember_app_token(bot_id, app_token)

    async def aclose(self) -> None:
        await self._http.aclose()

    @staticmethod
    def _web(bot_token: str) -> AsyncWebClient:
        """A Web API client for one bot's token.

        The `slack_sdk` import is deferred to the call rather than the module so a
        deployment that runs no Slack bot does not pay for the SDK at import time,
        which is why every caller builds a client per request rather than holding
        one on the adapter.
        """
        from slack_sdk.web.async_client import AsyncWebClient

        return AsyncWebClient(token=bot_token)

    async def begin_reply(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Post the message that will become the answer, and return its `ts`.

        A Slack message is addressed by the timestamp it was posted at, so that
        is the handle - and in a thread it is *also* what a reply is keyed to,
        which is why the channel and the thread are split apart here the same way
        `send_message` splits them.
        """
        channel, thread_ts = split_thread(msg.platform_chat_id)
        kwargs: dict[str, Any] = {"channel": channel, "text": msg.text, **_NO_UNFURL}
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
            await self._working(bot_token, channel, thread_ts)
        response = await self._web(bot_token).chat_postMessage(**kwargs)
        posted = response.get("ts")
        return str(posted) if posted else None

    async def open_answer(
        self, bot_token: str, incoming: IncomingMessage, *, steps: StepDisplay
    ) -> NativeAnswer | None:
        """Start a streamed reply under the question, for the person who asked (#2084).

        Every Slack answer is in the question's thread, which is what a stream
        has to reply into. `None` when Slack refuses to start one - an older
        workspace, a missing scope - and the router edits a placeholder instead.
        """
        channel, thread_ts = split_thread(incoming.platform_chat_id)
        if not thread_ts:
            return None
        client = self._web(bot_token)
        await self._working(bot_token, channel, thread_ts)
        try:
            response = await client.chat_startStream(
                channel=channel,
                thread_ts=thread_ts,
                recipient_user_id=incoming.platform_user_id or None,
                recipient_team_id=incoming.platform_team_id,
                task_display_mode=steps,
            )
        except Exception:
            logger.warning("Slack would not start a streamed answer", exc_info=True)
            return None
        handle = response.get("ts")
        if not handle:
            return None
        # A plan is headed by what it is for: the question, as the asker put it.
        title = incoming.text.strip().splitlines()[0][:80] if steps == "plan" else None
        return SlackNativeAnswer(client, channel=channel, handle=str(handle), plan_title=title)

    async def offer_feedback(
        self, bot_token: str, msg: OutgoingMessage, handle: str, run_id: str, *, bot_id: str
    ) -> None:
        """Thumbs under an answer that was edited into place rather than streamed."""
        channel, _thread_ts = split_thread(msg.platform_chat_id)
        await self._web(bot_token).chat_update(
            channel=channel,
            ts=handle,
            text=msg.text,
            blocks=[{"type": "markdown", "text": msg.text}, feedback_block(run_id)],
        )

    async def ask_feedback_comment(
        self, bot_token: str, press: IncomingPress, run_id: str, *, bot_id: str
    ) -> None:
        """Open the "what was wrong?" modal for whoever pressed thumbs-down."""
        # Deferred like the other `slack_app` imports here: it imports the router.
        from app.services.channels.slack_app import feedback_comment_view

        if press.trigger_id is None:
            return
        await self._web(bot_token).views_open(
            trigger_id=press.trigger_id, view=feedback_comment_view(run_id)
        )

    async def react_to_message(
        self,
        bot_token: str,
        channel_id: str,
        message_id: str,
        emoji: str,
        *,
        api_base_url: str | None,
    ) -> None:
        # reactions.get verifies that this timestamp belongs to the selected
        # channel, including replies, without guessing a thread root.
        client = self._web(bot_token)
        found = await client.reactions_get(channel=channel_id, timestamp=message_id)
        message = found.get("message") or {}
        if found.get("channel") != channel_id or message.get("ts") != message_id:
            raise ChannelDirectoryUnsupported(
                "The selected message does not belong to this channel"
            )
        try:
            await client.reactions_add(channel=channel_id, timestamp=message_id, name=emoji)
        except SlackApiError as error:
            if error.response.get("error") != "already_reacted":
                raise

    async def acknowledge_message(
        self,
        bot_token: str,
        incoming: IncomingMessage,
        reaction: str,
        *,
        api_base_url: str | None = None,
    ) -> None:
        """React to the question with the bot's chosen emoji (#2084)."""
        if not incoming.message_id:
            return
        channel, _thread_ts = split_thread(incoming.platform_chat_id)
        await self._web(bot_token).reactions_add(
            channel=channel, timestamp=incoming.message_id, name=reaction
        )

    async def _working(self, bot_token: str, channel: str, thread_ts: str) -> None:
        """Say "is thinking…" in Slack's assistant pane while the agent works (#2067).

        Only an assistant thread has that status, and Slack clears it when the
        answer is posted; anywhere else the call is refused, which is the
        ordinary case and not worth a log line beyond debug.
        """
        try:
            await self._web(bot_token).assistant_threads_setStatus(
                channel_id=channel, thread_ts=thread_ts, status="is thinking…"
            )
        except Exception:
            logger.debug("No assistant status for %s:%s", channel, thread_ts, exc_info=True)

    async def update_reply(self, bot_token: str, msg: OutgoingMessage, handle: str) -> None:
        """Rewrite a message already in the channel."""
        channel, _thread_ts = split_thread(msg.platform_chat_id)
        await self._web(bot_token).chat_update(channel=channel, ts=handle, text=msg.text)

    async def welcome(
        self,
        bot_token: str,
        email: str,
        text: str,
        *,
        api_base_url: str | None,
        places: Sequence[str] = (),
    ) -> bool:
        """Find the person by address and greet them in a direct message.

        Needs `users:read.email`, which the manifest asks for; a workspace whose
        app predates that answers `missing_scope`, read here as not found.
        """
        from slack_sdk.errors import SlackApiError

        client = self._web(bot_token)
        try:
            found = await client.users_lookupByEmail(email=email)
        except SlackApiError as exc:
            if exc.response.get("error") in ("users_not_found", "missing_scope"):
                return False
            raise
        opened = await client.conversations_open(users=found["user"]["id"])
        await client.chat_postMessage(channel=opened["channel"]["id"], text=text, **_NO_UNFURL)
        return True

    async def send_notification(
        self, bot_token: str, msg: OutgoingMessage, *, context_url: str | None
    ) -> None:
        """One explicit submission, plain-text blocks and a link to the shared outcome.

        Disable SDK retries: an uncertain request must not become two notices.
        Only a documented HTTP 429 refusal is safe for the durable queue to retry.
        """
        from slack_sdk.errors import SlackApiError
        from slack_sdk.web.async_client import AsyncWebClient

        client = AsyncWebClient(token=bot_token, retry_handlers=[])
        channel, thread = split_thread(msg.platform_chat_id)
        summary = msg.text if len(msg.text) <= 3000 else msg.text[:2999] + "…"
        blocks: list[dict[str, JsonValue]] = [
            {"type": "section", "text": {"type": "plain_text", "text": summary, "emoji": False}}
        ]
        if context_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {
                                "type": "plain_text",
                                "text": "Open in AgenticOS",
                                "emoji": False,
                            },
                            "url": context_url,
                            "action_id": "open_notification",
                        }
                    ],
                }
            )
        fallback = "\n\n".join(part for part in (msg.text, context_url) if part)
        try:
            await client.chat_postMessage(
                channel=channel,
                thread_ts=thread,
                text=html.escape(fallback[:39999], quote=False),
                blocks=blocks,
                parse="none",
                link_names=False,
                **_NO_UNFURL,
            )
        except SlackApiError as exc:
            if exc.response.status_code == 429:
                headers = exc.response.headers or {}
                raise NotificationRateLimited(
                    retry_after_seconds=retry_after_seconds(
                        headers.get("Retry-After", headers.get("retry-after"))
                    )
                ) from exc
            raise

    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        """Send a reply back to Slack via the Web API."""
        client = self._web(bot_token)
        # A disconnect can follow acceptance; an SDK retry could post it twice.
        client.retry_handlers = []

        channel, thread_ts = split_thread(msg.platform_chat_id)

        kwargs: dict[str, Any] = {"channel": channel, "text": msg.text, **_NO_UNFURL}
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        if msg.image_png is not None:
            await client.files_upload_v2(
                channel=channel,
                file=msg.image_png,
                filename=msg.image_filename,
                initial_comment=msg.text,
                thread_ts=kwargs.get("thread_ts"),
            )
            return None

        if msg.attachments:
            # `files_upload_v2` with several files posts them as one message with
            # the text as its comment, which is what a reply about a file should
            # look like - the alternative is an answer and then, separately, some
            # files.
            await client.files_upload_v2(
                channel=channel,
                initial_comment=msg.text,
                thread_ts=kwargs.get("thread_ts"),
                file_uploads=[
                    {
                        "file": attachment.content,
                        "filename": attachment.filename,
                    }
                    for attachment in msg.attachments
                ],
            )
            return None

        response = await client.chat_postMessage(**kwargs)
        native_id = response.get("ts")
        return str(native_id) if native_id else None

    async def send_prompt(self, bot_token: str, prompt: PromptMessage) -> None:
        """An approval or a question as a Block Kit message with a button per choice."""
        channel, thread_ts = split_thread(prompt.platform_chat_id)
        kwargs: dict[str, Any] = {
            "channel": channel,
            "text": prompt.text,
            **_NO_UNFURL,
            "blocks": [
                {"type": "section", "text": {"type": "mrkdwn", "text": prompt.text}},
                {
                    "type": "actions",
                    "elements": [
                        _button(choice, index) for index, choice in enumerate(prompt.choices)
                    ],
                },
            ],
        }
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        await self._web(bot_token).chat_postMessage(**kwargs)

    async def settle_prompt(self, bot_token: str, press: IncomingPress, text: str) -> None:
        """Take the buttons off the pressed message, leaving what was asked and chosen."""
        if press.message_id is None:
            return
        channel, _thread = split_thread(press.platform_chat_id)
        shown = f"{press.prompt_text}\n*{text}*" if press.prompt_text else f"*{text}*"
        await self._web(bot_token).chat_update(
            channel=channel,
            ts=press.message_id,
            text=shown,
            blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": shown}}],
        )

    #
    # `channels:read`, `groups:read` and `channels:history` on the Slack app -
    # scopes an admin grants when they install it. The bot sees what the app was
    # installed with and nothing beyond it, which is the same boundary the other
    # two adapters keep.

    @staticmethod
    def _posted_at(ts: Any) -> datetime | None:
        """A Slack `ts` as a datetime, or `None` when it is not a timestamp.

        Slack's message id *is* its timestamp, seconds since the epoch with a
        sequence number after the point. `None` rather than a raise: this
        decorates a line of history, and a post with an unreadable timestamp is
        still a post somebody wrote.
        """
        try:
            return datetime.fromtimestamp(float(ts), UTC)
        except TypeError, ValueError:
            return None

    async def joined_channels(
        self,
        bot_token: str,
        *,
        api_base_url: str | None,
        query: str,
        limit: int,
        cursor: str | None,
    ) -> ChannelListPage:
        response = await self._web(bot_token).users_conversations(
            types="public_channel,private_channel",
            exclude_archived=True,
            limit=limit,
            cursor=cursor,
        )
        needle = query.casefold()
        channels = tuple(
            ChannelSummary(
                channel_id=str(row["id"]),
                name=str(row.get("name") or row["id"]),
                purpose=str((row.get("purpose") or {}).get("value") or "") or None,
                is_private=bool(row.get("is_private")),
            )
            for row in response.get("channels") or []
            if needle in str(row.get("name", "")).casefold()
            or needle in str((row.get("purpose") or {}).get("value", "")).casefold()
        )
        return ChannelListPage(
            channels, (response.get("response_metadata") or {}).get("next_cursor") or None
        )

    async def require_joined_channel(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None
    ) -> None:
        response = await self._web(bot_token).conversations_info(channel=channel_id)
        channel = response.get("channel") or {}
        if (
            channel.get("id") != channel_id
            or not channel.get("is_member")
            or channel.get("is_archived")
        ):
            raise ChannelDirectoryUnsupported(
                "The bot must be a current member of the selected channel"
            )

    async def require_channel_thread(
        self, bot_token: str, channel_id: str, thread_id: str, *, api_base_url: str | None
    ) -> None:
        response = await self._web(bot_token).conversations_replies(
            channel=channel_id, ts=thread_id, limit=1
        )
        posts = response.get("messages") or []
        if (
            not posts
            or posts[0].get("ts") != thread_id
            or posts[0].get("thread_ts", thread_id) != thread_id
        ):
            raise ChannelDirectoryUnsupported("Choose a root message in the selected channel")

    async def channel_details(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None
    ) -> ChannelDetails:
        """`conversations.info`, with the member count Slack only sends on request."""
        response = await self._web(bot_token).conversations_info(
            channel=channel_id, include_num_members=True
        )
        found: dict[str, Any] = response.get("channel") or {}
        return ChannelDetails(
            channel_id=str(found.get("id") or channel_id),
            name=str(found.get("name") or channel_id),
            purpose=str((found.get("purpose") or {}).get("value") or "") or None,
            topic=str((found.get("topic") or {}).get("value") or "") or None,
            is_private=bool(found.get("is_private")),
            member_count=(None if found.get("num_members") is None else int(found["num_members"])),
        )

    async def channel_members(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None, limit: int
    ) -> list[ChannelMember]:
        """Visible Slack IDs, rendered by Slack as native user mentions.

        Do not fan out to users.info on every channel turn: the context snapshot
        needs membership, not fifty profile requests sharing a rate limit.
        """
        response = await self._web(bot_token).conversations_members(channel=channel_id, limit=limit)
        return [
            ChannelMember(user_id=str(user_id), display_name=f"<@{user_id}>")
            for user_id in (response.get("members") or [])[:limit]
        ]

    async def is_channel_member(
        self, bot_token: str, channel_id: str, platform_user_id: str, *, api_base_url: str | None
    ) -> bool:
        """`conversations.members`, paged until the account is found or the list ends.

        Slack has no per-account membership call for a bot token, so the page
        walk is the question - full pages of ids only, never the `users.info`
        fan-out `channel_members` does, because nobody here needs a name. The
        page cap exists so a pathological cursor cannot loop forever; a channel
        bigger than it answers "not a member", logged, which is the participant
        model's safe default rather than a claim about the room.
        """
        client = self._web(bot_token)
        cursor: str | None = None
        for _ in range(_MEMBERSHIP_PAGES):
            response = await client.conversations_members(
                channel=channel_id, limit=1000, cursor=cursor
            )
            if platform_user_id in {str(found) for found in (response.get("members") or [])}:
                return True
            cursor = str((response.get("response_metadata") or {}).get("next_cursor") or "") or None
            if cursor is None:
                return False
        logger.warning(
            "Slack channel %s exceeded %d membership pages; treating %s as not a member",
            channel_id,
            _MEMBERSHIP_PAGES,
            platform_user_id,
        )
        return False

    async def search_channels(
        self, bot_token: str, channel_id: str, *, api_base_url: str | None, query: str, limit: int
    ) -> list[ChannelSummary]:
        """`conversations.list`, matched here rather than by Slack.

        Slack's `search.messages` needs a *user* token and searches contents,
        which is not what this asks; there is no channel-name search for a bot
        token. So the list comes back and the match happens locally, over the
        name and the purpose - the two fields somebody would have typed into a
        search box.
        """
        response = await self._web(bot_token).conversations_list(
            types="public_channel,private_channel", limit=1000, exclude_archived=True
        )
        needle = query.casefold()
        found: list[ChannelSummary] = []
        for entry in response.get("channels") or []:
            purpose = str((entry.get("purpose") or {}).get("value") or "")
            name = str(entry.get("name") or "")
            if needle not in name.casefold() and needle not in purpose.casefold():
                continue
            found.append(
                ChannelSummary(
                    channel_id=str(entry.get("id")),
                    name=name,
                    purpose=purpose or None,
                    is_private=bool(entry.get("is_private")),
                )
            )
            if len(found) == limit:
                break
        return found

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
        """Native Slack cursors and timestamp bounds; literal filters are local."""
        client = self._web(bot_token)
        if thread_id:
            response = await client.conversations_replies(
                channel=channel_id,
                ts=thread_id,
                limit=limit,
                cursor=filters.cursor,
                oldest=None if filters.after is None else str(filters.after.timestamp()),
                latest=None if filters.before is None else str(filters.before.timestamp()),
            )
        else:
            response = await client.conversations_history(
                channel=channel_id,
                limit=limit,
                cursor=filters.cursor,
                oldest=None if filters.after is None else str(filters.after.timestamp()),
                latest=None if filters.before is None else str(filters.before.timestamp()),
            )
        messages = response.get("messages") or []
        posts = [
            ChannelPost(
                author=str(message.get("user") or message.get("bot_id") or "unknown"),
                author_id=str(message["user"]) if message.get("user") else None,
                text=str(message.get("text") or ""),
                posted_at=self._posted_at(message.get("ts")),
                post_id=str(message["ts"]) if message.get("ts") else None,
            )
            for message in messages
            if message.get("subtype") not in {"channel_join", "channel_leave"}
        ]
        cursor = str((response.get("response_metadata") or {}).get("next_cursor") or "") or None
        return HistoryPage(
            posts=tuple(
                sorted(
                    (post for post in posts if filters.includes(post)),
                    key=lambda post: post.post_id or "",
                )
            ),
            scanned=len(messages),
            cursor=cursor,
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
        """The recent transcript, reversed so the newest is last.

        `conversations.replies` for a thread and `conversations.history` for the
        channel, because on Slack those are two different transcripts and the one
        the agent is in is the thread. Asked for the channel while answering
        inside a thread, "summarise what we decided above" summarised whatever
        else the room had been saying (#1353).

        `replies` returns the thread oldest-first with the parent at the top,
        which is already the order a person reads - the reversal below applies to
        `history`, which comes back newest-first.

        Authors stay as Slack ids. Resolving them would be one `users.info` per
        distinct speaker on top of the history call, and a transcript reads well
        enough with `U01ABC` where a name would go - `list_channel_members` is
        the tool for turning ids into people, and the model can call it when the
        answer actually depends on who spoke.
        """
        client = self._web(bot_token)
        if thread_id:
            replies = await client.conversations_replies(
                channel=channel_id, ts=thread_id, limit=limit
            )
            messages = list(replies.get("messages") or [])
        else:
            response = await client.conversations_history(channel=channel_id, limit=limit)
            messages = list(reversed(response.get("messages") or []))
        return [
            ChannelPost(
                author=str(message.get("user") or message.get("bot_id") or "unknown"),
                text=str(message.get("text") or ""),
                posted_at=self._posted_at(message.get("ts")),
                post_id=str(message.get("ts")) if message.get("ts") else None,
                author_id=(str(message.get("user")) if message.get("user") else None),
            )
            for message in messages
        ]

    async def thread_attachments(
        self,
        bot_token: str,
        channel_id: str,
        *,
        thread_id: str,
        api_base_url: str | None,
        limit: int,
    ) -> list[IncomingAttachment]:
        """The files on a thread's earlier messages, oldest first.

        `conversations.replies` again rather than a shape carried out of
        `channel_history`: that answers the capability's contract, which holds no
        handles, and reading the thread twice on the one turn that opens a
        conversation is cheaper than inverting the layering to avoid it.

        `_attachments` is the same reader the live path uses, because a message in
        a thread's history carries `files` exactly as the event did - so a photo
        posted before the bot arrived is described the same way as one posted to
        it.
        """
        replies = await self._web(bot_token).conversations_replies(
            channel=channel_id, ts=thread_id, limit=limit
        )
        found: list[IncomingAttachment] = []
        for message in replies.get("messages") or []:
            if message.get("bot_id"):
                continue
            found.extend(self._attachments(message))
        return found

    async def start_polling(self, bot_id: str, bot_token: str) -> None:
        """Start Slack Socket Mode (equivalent to polling for dev)."""
        if bot_id in self._socket_tasks and not self._socket_tasks[bot_id].done():
            logger.info("Socket Mode already running for bot %s", bot_id)
            return

        task = asyncio.create_task(
            self._socket_supervisor(bot_id, bot_token),
            name=f"slack_socket_{bot_id}",
        )
        self._socket_tasks[bot_id] = task
        logger.info("Started Slack Socket Mode for bot %s", bot_id)

    async def stop_polling(self, bot_id: str) -> None:
        """Stop Socket Mode for this bot."""
        task = self._socket_tasks.pop(bot_id, None)
        if task and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        logger.info("Stopped Slack Socket Mode for bot %s", bot_id)

    async def _socket_supervisor(self, bot_id: str, bot_token: str) -> None:
        """Socket Mode sessions, reopened under the shared reconnect loop."""
        await supervise_stream(
            bot_id,
            platform="Slack Socket Mode",
            session=lambda: self._run_socket_mode(bot_id, bot_token),
            failing=(
                "The Slack connection keeps failing. Check the app-level token "
                "and that Socket Mode is enabled in the Slack app."
            ),
        )

    async def _run_socket_mode(self, bot_id: str, bot_token: str) -> None:
        """Run one Socket Mode session."""
        try:
            from slack_sdk.socket_mode.aiohttp import SocketModeClient
            from slack_sdk.socket_mode.request import SocketModeRequest
            from slack_sdk.socket_mode.response import SocketModeResponse
        except ImportError as exc:
            # Names the real dependency. It used to name `slack-sdk[socket-mode]`,
            # an extra slack-sdk has never had - the only one is `optional` - so
            # the one instruction this refusal existed to give could not be
            # followed. `aiohttp` is declared in pyproject.toml for this import.
            raise ChannelNotConfigured(
                message=(
                    "Slack Socket Mode needs aiohttp, which this environment does "
                    "not have. Install it, or reinstall the backend's dependencies."
                ),
                details={"bot_id": bot_id},
            ) from exc

        app_token = self._app_tokens.get(bot_id)
        if not app_token:
            raise ChannelNotConfigured(
                message=(
                    "Slack bot has no app-level token - Socket Mode not started. "
                    "Add the xapp- token in the bot's settings."
                ),
                details={"bot_id": bot_id},
            )

        client = SocketModeClient(
            app_token=app_token,
            web_client=self._web(bot_token),
        )

        async def handler(client_: Any, req: SocketModeRequest) -> None:
            if req.type == "events_api":
                # The whole payload, not `payload["event"]`. Slack states which
                # installation an event was delivered for *beside* the event, so
                # unwrapping here threw away the only thing that says whether the
                # bot was named - and every Socket Mode message then looked like a
                # platform that does not report mentions, which the router answers.
                await self._handle_event(req.payload, bot_id)
            elif req.type in ("interactive", "slash_commands"):
                queued = req.type == "slash_commands" or req.payload.get("type") == "message_action"
                if not queued:
                    # Prompt decisions keep their immediate acknowledgement; agent
                    # requests must first commit the same job as their HTTP twin.
                    await client_.send_socket_mode_response(
                        SocketModeResponse(envelope_id=req.envelope_id)
                    )
                await self._handle_interaction(req.type, req.payload, bot_id)
                if not queued:
                    return
            await client_.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))

        client.socket_mode_request_listeners.append(handler)  # type: ignore[arg-type]
        try:
            await client.connect()
            await connection_state.record_up(bot_id)
            # Blocks for the life of the connection, as the bare sleep loop it
            # replaces did - and re-stamps the entry while it waits, so a bot
            # nobody has messaged for fifteen minutes does not read `unknown`
            # (#1351).
            await connection_state.heartbeat(bot_id)
        finally:
            # Both exits leak without this: `stop_polling` cancels the task and
            # `CancelledError` unwinds out of `heartbeat`, and a crash the
            # supervisor catches re-enters this coroutine every 5s - each
            # otherwise orphaning the aiohttp session, the WSS and the
            # registered listener. `close()` disconnects, cancels the client's
            # own background tasks and closes its session; the web client is
            # shared and is not ours to close here.
            await client.close()

    async def register_webhook(self, bot_token: str, url: str, secret: str | None) -> bool:
        """Slack doesn't have a register webhook API - configuration is done
        in the Slack app dashboard. This is a no-op that returns True."""
        logger.info("Slack: webhook URL should be configured in Slack app settings: %s", url)
        return True

    async def delete_webhook(self, bot_token: str) -> bool:
        """Slack doesn't have a delete webhook API. No-op."""
        return True

    def verify_webhook_signature(
        self, headers: dict[str, str], secret: str, body: str | None = None
    ) -> bool:
        """Verify Slack request signature (HMAC-SHA256).

        Slack signs requests with: v0=HMAC-SHA256(signing_secret, "v0:{timestamp}:{body}")
        The raw request body must be passed via the `body` parameter.
        """
        timestamp = headers.get("x-slack-request-timestamp", "")
        signature = headers.get("x-slack-signature", "")
        raw_body = body or ""

        # Reject missing timestamp (required for replay protection)
        if not timestamp or not signature:
            return False

        # Reject requests older than 5 minutes (replay protection)
        try:
            ts = int(timestamp)
        except ValueError:
            return False
        if abs(time.time() - ts) > 300:
            return False

        base_string = f"v0:{timestamp}:{raw_body}"
        computed = (
            "v0="
            + hmac.new(secret.encode(), encode_untrusted(base_string), hashlib.sha256).hexdigest()
        )

        return hmac.compare_digest(computed.encode(), encode_untrusted(signature))

    def parse_incoming(self, raw_payload: dict[str, Any], bot_id: str) -> IncomingMessage | None:
        """Parse a Slack event payload into IncomingMessage.

        Handles `message` events (direct messages and channel messages).
        Ignores bot messages, edits, deletions and joins.
        Thread replies get thread_ts folded into platform_chat_id.
        """
        event: dict[str, Any] = raw_payload.get("event", raw_payload)

        event_type: str = event.get("type", "")
        if event_type != "message" and event_type != "app_mention":
            return None

        subtype = event.get("subtype")
        if event.get("bot_id") or (subtype and subtype not in _SPOKEN_SUBTYPES):
            return None

        attachments = self._attachments(event)
        text: str = event.get("text") or ""
        if not text and not attachments:
            return None

        addressed = self._addressed(raw_payload, event)
        broadcast = broadcast_mentioned(self.platform, text)
        if broadcast and addressed is None:
            addressed = False
        # After `_addressed`, which is what the token is for. The model is the
        # addressee, so being told its own id is noise: `<@U09MQFTBHTV> try again`
        # is a question about a Slack id as far as it can tell, and an answer
        # about one is what it gives. Somebody else's mention stays - "ask
        # <@UADA>" is a fact about the request, not an envelope.
        text = self._without_own_mention(text, raw_payload)

        user_id: str = event.get("user", "")
        channel: str = event.get("channel", "")
        channel_type: str = event.get("channel_type", "channel")
        thread_ts: str | None = event.get("thread_ts")
        message_ts: str | None = event.get("ts")

        # `im` alone. An `mpim` is a direct message with several people in it,
        # which makes it a room: the bot is one of its members, so a message
        # naming nobody names nobody, and the account-linking URL - a bearer
        # credential - must not be posted where the others can read it.
        chat_type = "private" if channel_type == "im" else "group"

        platform_chat_id = thread_key(
            channel,
            thread_id=thread_ts or "",
            message_id=message_ts,
        )

        return IncomingMessage(
            platform="slack",
            bot_id=bot_id,
            platform_user_id=user_id,
            platform_chat_id=platform_chat_id,
            chat_type=chat_type,
            text=text,
            raw=raw_payload,
            platform_username=None,
            platform_display_name=None,
            message_id=message_ts,
            attachments=attachments,
            addressed=addressed,
            broadcast_mention=broadcast,
            # Beside the event under the Events API, on it over the socket.
            platform_team_id=raw_payload.get("team_id") or event.get("team"),
        )

    def _without_own_mention(self, text: str, raw_payload: dict[str, Any]) -> str:
        """The message with the bot's own mention token taken out.

        Slack substitutes `<@U0123>` for a real mention, and that token is the
        envelope rather than the message: the agent *is* the addressee, so being
        handed its own id as content is being asked about a Slack id. It answered
        about one, saying it could see "just the mention" of a message that also
        said `try again`.

        Only the bot's own, and only when the payload says which that is. Somebody
        else's mention is information about the request - "ask <@UADA> about
        billing" - and stripping it would delete the point of the sentence.

        Whitespace is collapsed after the removal so a leading mention does not
        leave the prompt starting with a space, and a mid-sentence one does not
        leave two.
        """
        own = self._own_user_id(raw_payload)
        if not own:
            return text
        return " ".join(text.replace(f"<@{own}>", " ").split())

    @staticmethod
    def _own_user_id(raw_payload: dict[str, Any]) -> str | None:
        """The bot user this event was delivered for, from the payload itself.

        Slack states the installation an event belongs to, which is what makes
        this readable in a synchronous parser: Mattermost has to resolve its own
        account over the API and cache it per session, and there is nothing to
        resolve here. `authorizations` is the current field and `authed_users`
        the one older payloads carry.
        """
        authorizations = raw_payload.get("authorizations")
        if isinstance(authorizations, list):
            for entry in authorizations:
                if isinstance(entry, dict) and entry.get("user_id"):
                    return str(entry["user_id"])
        authed_users = raw_payload.get("authed_users")
        if isinstance(authed_users, list) and authed_users:
            return str(authed_users[0])
        return None

    def _addressed(self, raw_payload: dict[str, Any], event: dict[str, Any]) -> bool | None:
        """Whether this message named the bot, as far as the payload will say.

        Slack delivers what the app subscribed to, and `message.channels` is
        every message in every channel the bot is in - so with that subscription
        an unanswered question is not the same thing as no question, and a bot
        that answered everything talked over the team it was invited to. Reading
        it here rather than dropping the subscription keeps the whole
        conversation arriving, which is what an agent deciding for itself
        whether to answer will need.

        `app_mention` is delivered only when the bot was named, so it needs
        nothing read.

        A `message` event is matched on the bot's own id appearing in the text as
        `<@U0123>`, which is what Slack substitutes for a real mention. On the id
        rather than on a name, for Mattermost's reason: `@ada` is somebody whose
        display name the bot cannot resolve, and a bot called `bot` must not
        answer the word "robot". A handle somebody typed without letting Slack
        resolve it stays plain text and is not a mention here either - the
        platform did not deliver one.

        `None` where the payload never said which installation it was for, which
        the router reads as "the platform did not say" and answers as it did
        before. Going quiet on a payload we cannot read is the worse failure.
        """
        if event.get("type") == "app_mention":
            return True
        own = self._own_user_id(raw_payload)
        if own is None:
            return None
        return f"<@{own}>" in mentionable_text(event.get("text") or "")

    @staticmethod
    def _attachments(event: dict[str, Any]) -> list[IncomingAttachment]:
        """The files on a Slack message, as handles.

        `url_private_download` is carried as the handle rather than the file id: it
        is what the download actually uses, and resolving an id through
        `files.info` at parse time would put an HTTP call in a synchronous parser.
        Slack includes it on the event, so there is nothing to look up.

        A file still being processed has no download URL yet and is skipped. It
        arrives again on `file_shared` when Slack has finished with it; treating a
        missing URL as a failure would report an error for something that is
        merely not ready. This adapter does not subscribe to `file_shared`, so a
        skipped file is logged: a voice clip that is never answered is otherwise
        indistinguishable from a bot that is broken.

        An audio clip recorded in Slack's composer says so twice - `subtype:
        "slack_audio"` and `media_display_type: "audio"` - and either is taken
        as the platform's word that it is a recording, because its `mimetype`
        is not: a clip recorded on a phone can arrive as `video/mp4`, and a
        `video/*` type would send the clip to storage rather than to
        transcription (`routed_type`).
        """
        found: list[IncomingAttachment] = []
        for file in event.get("files") or []:
            if not isinstance(file, dict):
                continue
            recording = (
                file.get("subtype") == "slack_audio" or file.get("media_display_type") == "audio"
            )
            url = file.get("url_private_download") or file.get("url_private")
            if not url:
                logger.info(
                    "Skipped a Slack file with no download URL yet: file=%s recording=%s",
                    file.get("id"),
                    recording,
                )
                continue
            name = file.get("name") or "file"
            duration_ms = file.get("duration_ms")
            found.append(
                IncomingAttachment(
                    filename=name,
                    mime_type=routed_type(
                        file.get("mimetype"),
                        name,
                        extension=file.get("filetype"),
                        recording=recording,
                    ),
                    size=int(file.get("size") or 0),
                    handle=str(url),
                    duration_seconds=(
                        duration_ms / 1000 if isinstance(duration_ms, int | float) else None
                    ),
                )
            )
        return found

    async def download_attachment(self, bot_token: str, attachment: IncomingAttachment) -> bytes:
        """Fetch a Slack file with the bot token.

        Slack's file URLs are private: an unauthenticated GET answers 200 with an
        HTML sign-in page rather than a 401, so a client that did not send the
        token would store that page as the user's spreadsheet. Hence the explicit
        content-type check - the failure mode here is silent corruption, not an
        error.

        The URL comes out of the event payload, and this is the one place a
        payload-supplied address is fetched with the bot token in the header - so
        the host is checked against Slack's own before anything is sent. The
        payload is signed, which makes this a second lock rather than the first;
        a token posted to a host somebody else named is still a token gone.
        """
        host = _slack_file_host(attachment.handle)
        if host is None:
            raise ValueError(
                f"Slack named a file host this bot will not send its token to for "
                f"{attachment.filename}."
            )
        response = await self._http.get(
            attachment.handle, headers={"Authorization": f"Bearer {bot_token}"}
        )
        response.raise_for_status()
        if response.headers.get("content-type", "").startswith("text/html"):
            raise ValueError(
                f"Slack answered with a sign-in page for {attachment.filename}; "
                "the bot token cannot read that file."
            )
        return response.content

    async def _handle_interaction(self, kind: str, payload: dict[str, Any], bot_id: str) -> None:
        """One Socket Mode interaction or slash command, routed like its webhook twin."""
        from app.services.channels.ingress import admit_message
        from app.services.channels.slack_app import (
            parse_command,
            parse_feedback_comment,
            parse_press,
            parse_shortcut,
        )
        from app.worker.background.channel import (
            process_channel_press,
            process_feedback_comment,
        )

        if kind == "slash_commands":
            command = parse_command({key: str(value) for key, value in payload.items()}, bot_id)
            if command is not None:
                await admit_message(command)
            return
        comment = parse_feedback_comment(payload, bot_id)
        if comment is not None:
            await process_feedback_comment(comment)
            return
        press = parse_press(payload, bot_id)
        if press is not None:
            await process_channel_press(press)
            return
        shortcut = parse_shortcut(payload, bot_id)
        if shortcut is not None:
            await admit_message(shortcut)

    async def _handle_event(self, payload: dict[str, Any], bot_id: str) -> None:
        """Route one `events_api` payload, whole.

        The **payload**, not the event inside it. It used to take the event and
        rewrap it as `{"event": event}`, which reads identically for the text and
        the channel and silently drops `authorizations` - the field naming the bot
        user this was delivered for, and so the only way a synchronous parser can
        tell whether the bot was named. Every Socket Mode message therefore
        reached the router with `addressed` unset, which it answers, so the bot
        replied to everything said in a channel it had been invited to.
        """
        from app.services.channels.slack_app import SURFACE_EVENTS
        from app.worker.background.channel import process_slack_surface

        if (payload.get("event") or {}).get("type") in SURFACE_EVENTS:
            await process_slack_surface(payload, bot_id)
            return
        incoming = self.parse_incoming(payload, bot_id)
        if incoming is None:
            return

        from app.services.channels.ingress import admit_message

        await admit_message(incoming)
