"""Channel message router - processes incoming messages end-to-end."""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

import httpx
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart

from app.agents.capabilities.budget import BudgetExceeded
from app.agents.capabilities.channel_tools._directory import HistoryQuery
from app.agents.prompt_variables import channel_name
from app.agents.steering import SteeringInbox
from app.core.config import settings
from app.core.exceptions import (
    AppException,
    AuthorizationError,
    BadRequestError,
    NoSpendingLimitError,
)
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelSession
from app.db.models.chat_file import ChatFile
from app.repositories import (
    agent_exposure_repo,
    agent_repo,
    channel_bot_repo,
    channel_identity_repo,
    channel_session_repo,
    chat_file_repo,
    conversation_repo,
    member_repo,
    primary_conversation_repo,
)
from app.schemas.channel_bot import AccessPolicy
from app.services import rate_limit, transcription_usage
from app.services.channel_bot import unseal_bot_token
from app.services.channel_link import AWAITING_CODE, LINK_CONFIRMED, ChannelLinkService
from app.services.channels import get_adapter, membership, sms_prompts
from app.services.channels.attachments import ChannelAttachmentService
from app.services.channels.base import (
    CHANNEL_COMMANDS,
    ChannelAdapter,
    ChannelDirectoryUnsupported,
    IncomingAttachment,
    IncomingMessage,
    OutgoingAttachment,
    OutgoingMessage,
    channel_key,
    is_run_control,
    memory_room_key,
    platform_name,
    split_thread,
)
from app.services.channels.dedupe import (
    claim_delivery,
    delivery_ref,
    release_delivery,
    remember_unaddressed,
)
from app.services.channels.directory import BoundChannelDirectory
from app.services.channels.discord_roles import PLATFORM as DISCORD_PLATFORM
from app.services.channels.discord_roles import DiscordRoleSync
from app.services.channels.exceptions import ChannelNotConfigured, PartlyDelivered
from app.services.channels.feishu_auth import room_scope
from app.services.channels.feishu_protocol import destination as feishu_destination
from app.services.channels.formatting import (
    LINK_ACCOUNT_INSTRUCTION,
    PICTURE_DELIVERY_UNCONFIRMED,
    PICTURE_DELIVERY_UNCONFIRMED_STRANGER,
    STRANGER_REFUSAL,
    WAITS_FOR_A_PERSON,
)
from app.services.channels.i18n import DEFAULT_LOCALE, member_locale, phrase
from app.services.channels.identity_scope import (
    identity_scope,
    unlink_holds_everywhere,
    vouch_requires_manual_link,
)
from app.services.channels.live_reply import (
    WORKING,
    AnswerSink,
    LiveReply,
    StreamedReply,
    channel_stream,
)
from app.services.channels.mentions import (
    AnsweredTurn,
    ChannelAgentRouter,
    UnaddressedMessage,
    parse_mention,
)
from app.services.channels.next_steps import ChannelNextSteps
from app.services.channels.prompts import ChannelPrompts
from app.services.channels.public_line import (
    STRANGER_RECORDING_MAX_BYTES,
    bot_answers_unlinked_direct,
    bot_ceiling,
    parse_policy,
)
from app.services.channels.steering import (
    InFlight,
    answering_aside,
    aside_question,
    current_steering,
    steerable,
)
from app.services.conversation import ConversationService
from app.services.message_history import ModelHistory
from app.services.mfa import organization_requires_mfa
from app.services.ml import measure_audio_seconds
from app.services.rate_limit import Limit
from app.services.speech_to_text_settings import SpeechToTextSettingsService
from app.services.spend import assert_organization_within_budget
from app.services.transcription import MAX_BYTES as TRANSCRIPTION_MAX_BYTES
from app.services.transcription import (
    RECORDING_EXTENSIONS,
    Recording,
    TranscriptionService,
    recording_type,
)
from app.services.transcription_usage import TranscriptionCall
from app.services.workflow_execution.exceptions import (
    WorkflowAdmissionQuotaError,
    WorkflowBudgetReachedError,
    WorkflowInlineStorageLimitError,
    WorkflowRunInputTooLargeError,
)
from app.services.workflow_exposure import WorkflowExposureService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models.channel_bot import ChannelBot
    from app.db.models.channel_identity import ChannelIdentity
    from app.db.models.channel_session import ChannelSession

logger = logging.getLogger(__name__)

STRANGER_NO_VOICE = "This line does not accept voice messages."
"""The one sentence a stranger is told whenever their voice note is not taken."""

_DEFAULT_RPM = 10


class _ChatLocks:
    """One lock per chat with a message in flight, and none for the rest.

    In a group chat several people message at once, and without the lock the
    router races: a duplicate `ChannelSession`, interleaved agent calls. The lock
    is keyed on the bot and the chat the message arrived in - on Slack that is
    the thread, and a top-level message opens a thread of its own, so a busy
    workspace mints a new key with nearly every message. An entry lives only
    while somebody holds or waits for it and is dropped by the last one out, so
    the map is the size of the chats in flight rather than of every chat this
    process has ever heard from.

    Per process on purpose: what it serialises is the turns *this* worker runs
    in one chat. Once-only delivery across workers is the dedupe claim's job,
    and the rate limit counts in the shared Redis - neither is a job for a lock.
    """

    def __init__(self) -> None:
        self._held: dict[str, tuple[asyncio.Lock, int]] = {}

    def __len__(self) -> int:
        return len(self._held)

    @asynccontextmanager
    async def hold(self, bot_id: str, chat_id: str) -> AsyncGenerator[None]:
        key = f"{bot_id}:{chat_id}"
        lock, waiting = self._held.get(key) or (asyncio.Lock(), 0)
        self._held[key] = (lock, waiting + 1)
        try:
            async with lock:
                yield
        finally:
            lock, waiting = self._held[key]
            if waiting == 1:
                del self._held[key]
            else:
                self._held[key] = (lock, waiting - 1)


_chat_locks = _ChatLocks()


def chat_lock(bot_id: str, chat_id: str) -> AbstractAsyncContextManager[None]:
    """The router's per-chat lock, for work that posts into a chat outside a turn.

    A continuation decided elsewhere takes it before any row lock, so its post
    cannot interleave with a turn the same chat is running. Not reentrant:
    `route` takes it itself, so hold it only around work that does not route.
    """
    return _chat_locks.hold(bot_id, chat_id)


# The turn each chat is running in this process, so a message that arrives
# behind it can join it rather than wait for it (#2087). Per process like the
# lock beside it: the turn and its inbox live where the lock is held.
_in_flight: dict[str, InFlight] = {}


# The per-process floor under a sender while the shared limiter cannot count:
# `rate_limit.LocalWindows` says why a channel bot keeps one.
_fallback_windows = rate_limit.LocalWindows()


_SLASHLESS = re.compile(r"^(?:link|help|status|stop)$", re.IGNORECASE)
"""A command a platform would have eaten before we saw it.

Mattermost parses a leading `/` itself: typing `/link` in a Mattermost chat
answers *"command with a trigger of '/link' not found"* and never delivers
anything. Since connecting an account is the thing somebody does before any
channel will answer them, that was the one command that had to survive it.

Only complete `link`, `help`, `status` and `stop` messages gain a slash.
Phrases such as "link do dokumentu?" remain questions for the agent; reset
commands still require an explicit slash.
"""


def _as_command(text: str) -> str:
    """The message as a command, restoring a slash the platform swallowed."""
    stripped = text.strip()
    match = _SLASHLESS.match(stripped)
    return f"/{stripped}" if match else stripped


# How much of a channel thread the model is reminded of.
#
# Its own number rather than the widget's 40, and larger, because the two surfaces
# are bounded for different reasons. A widget's is a public URL with somebody
# else's budget behind it, so the ceiling is about spend. A channel is a room the
# operator's own colleagues work in: the thread is long-lived and shared, so a
# window that only holds a few turns loses context two people are relying on. What
# it is still bounded *for* is the same - a prompt is not a transcript, and one
# thread's whole history is a per-turn bill that grows for ever.
HISTORY_MESSAGES = 200

THREAD_BACKFILL_FILES = 4
"""How many of a thread's earlier files are fetched before the first answer.

Much smaller than the message bound, because the costs are not comparable: a
transcript of fifty lines is a prompt, and fifty downloads before an answer
starts is a minute of silence and somebody's storage quota. Four is "look at this
screenshot", and the handful of images a design review posts in a row.
"""

THREAD_BACKFILL_MESSAGES = 100
"""How much of a thread we were never told about is read before the first answer.

A bot mentioned partway through a thread has no record of what was said above it,
because a conversation here is built from what this deployment *received*. It
answered as though the thread were empty, confidently - which is a worse failure
than admitting it cannot see, because nobody watching can tell.

Smaller than `HISTORY_MESSAGES`, and for a different reason: that is a window over
turns we already hold, paid for once; this is an HTTP round trip to somebody's
chat platform before an answer can start. One hundred messages is a thread worth joining and a
transcript still short enough to be a prompt.
"""


def _needs_approval(run_id: Any, locale: str = DEFAULT_LOCALE) -> str:
    """What to say when the turn parked on a decision instead of answering.

    With the run's own address in it. "Check the approvals queue" asks somebody
    sitting in a chat window to go and find a page they may never have opened, in
    a product they reach through a bot - which is most of the way to not telling
    them at all. `?run=` is the same link a delegation panel hands over with, so
    it lands on the decision rather than on a list to search.
    """
    where = f"{settings.FRONTEND_URL.rstrip('/')}/runs"
    if run_id is not None:
        return phrase("answer.needs_approval_of_run", locale, url=f"{where}?run={run_id}")
    return phrase("answer.needs_approval", locale, url=where)


def _empty_answer(answered: Any, locale: str = DEFAULT_LOCALE) -> str:
    """What to say when a turn ended with no words, told apart by why.

    An empty answer used to always read as "that needs approval", but the three
    reasons a turn ends empty are not the same message. A run parked on an
    approval links to the decision; one stopped at its budget says the assistant
    is at its ceiling; anything else - a crash caught upstream, a model that
    produced no text - gets a plain apology rather than being sent to a runs
    page over a decision that was never raised.
    """
    if answered.awaiting_approval_run_id is not None:
        # A customer is not given the console's address or the run's id: somebody
        # at the company decides, and the answer arrives in this chat.
        if answered.acts_as_agent:
            return WAITS_FOR_A_PERSON
        return _needs_approval(answered.awaiting_approval_run_id, locale)
    if answered.status == RunStatus.AWAITING_ANSWER:
        # The question itself follows, as its own message with buttons (#2064).
        return phrase("answer.question", locale)
    if answered.status == RunStatus.BUDGET_EXCEEDED:
        return phrase("answer.budget", locale)
    if answered.status == RunStatus.LOOP_STOPPED:
        return phrase("answer.loop", locale)
    return phrase("answer.empty", locale)


def _kept_back(paths: list[str], *, stranger: bool = False) -> list[str]:
    """What the agent produced and the reply could not carry, as one sentence.

    A bare list of workspace paths under an answer reads as output. This says why
    they are there and where they still are, which is the difference between an
    explanation and a puzzle. A `stranger` is told only that a file did not fit:
    the workspace's paths are not theirs to read.
    """
    if not paths:
        return []
    if stranger:
        return ["(Some files could not be posted here.)"]
    return [
        f"({', '.join(paths)} stayed in the workspace - too large to post here, "
        "or past the file limit for one reply.)"
    ]


@dataclass(frozen=True)
class Admission:
    """Whether a chat still admits somebody: yes, definitely not, or cannot tell."""

    verdict: Literal["admitted", "refused", "unconfirmed"]
    reason: str


@dataclass(frozen=True)
class ChatTurn:
    """What `admission` reads of a turn that has no run: a routine's chat post.

    Exactly the attributes of an `AgentRun` the standing checks consult.
    """

    organization_id: UUID
    surface: str
    conversation_id: UUID | None
    channel_identity_id: UUID | None
    agent_id: UUID
    initiated_by_publisher_fallback: bool
    user_id: UUID | None


@dataclass(frozen=True)
class _Passed:
    """What `ChannelMessageRouter._standing` returns for a sender nothing refuses."""

    bot: ChannelBot
    server_unknown: bool


class ChannelMessageRouter:
    """Process an incoming channel message end-to-end."""

    async def may_continue(
        self, db: AsyncSession, run: AgentRun, incoming: IncomingMessage
    ) -> bool:
        """Recheck an already admitted turn before optional background model work.

        An unlinked room participant acts through their recorded chat identity,
        not the publisher used to account for their run. Fails closed: a
        membership the platform cannot confirm refuses, and so does a Discord
        server nobody can name.
        """
        standing = await self._standing(db, run, incoming, strict=True)
        if isinstance(standing, str):
            return False
        return incoming.chat_type == "private" or await membership.is_still_member(
            standing.bot,
            channel_key(incoming.platform_chat_id),
            incoming.platform_user_id,
        )

    async def admission(
        self, db: AsyncSession, run: AgentRun | ChatTurn, incoming: IncomingMessage
    ) -> Admission:
        """Whether the chat a run came from still admits the person it was asked of.

        A *definite* refusal is the policy, the binding or the chat saying no, or
        the platform saying the account has left the room. Anything that cannot
        be answered is `unconfirmed`, not refused - the platform not replying about
        membership: unlike `may_continue`, whose callers are optional extras, a
        decision a person made must not be undone by what we cannot tell. The one
        exception is the approved server of a Discord channel, which the rebuilt
        sender does not carry: it is asked of the platform, and one that cannot be
        named is refused, because a revoked server wins over continuity.
        """
        standing = await self._standing(db, run, incoming, strict=False)
        if isinstance(standing, str):
            return Admission("refused", standing)
        if incoming.chat_type == "private":
            return Admission("admitted", "private_chat")
        if standing.server_unknown:
            # A revoked server must win over the continuity of a parked run, so a
            # server nobody can name is refused, not trusted.
            server = await membership.platform_server(
                standing.bot, channel_key(incoming.platform_chat_id)
            )
            if server is None:
                return Admission("refused", "server_unconfirmed")
            try:
                self._check_access(
                    replace(incoming, raw={**incoming.raw, "guild_id": server}), standing.bot
                )
            except AuthorizationError:
                return Admission("refused", "access_policy")
        member = await membership.platform_says_member(
            standing.bot,
            channel_key(incoming.platform_chat_id),
            incoming.platform_user_id,
        )
        if member is False:
            return Admission("refused", "left_channel")
        if member is None:
            return Admission("unconfirmed", "membership_unconfirmed")
        return Admission("admitted", "member")

    async def _standing(
        self, db: AsyncSession, run: AgentRun | ChatTurn, incoming: IncomingMessage, *, strict: bool
    ) -> str | _Passed:
        """The bot, the chat and the sender's standing, short of the platform's membership answer.

        Everything `may_continue` checks except that answer. A refusal comes with a
        reason code for the first check that fails and no bot; otherwise the bot is
        returned so the caller need not read it again.

        A Discord server channel is approved by its server id, which only a live
        message carries. When `strict` is off, `_check_access` reports a sender
        rebuilt from a run, which has none, as `server_unknown` instead of refusing
        every server channel for a reason nobody can verify.
        """
        bot = await channel_bot_repo.get_for_org(
            db, UUID(incoming.bot_id), organization_id=run.organization_id
        )
        if (
            bot is None
            or not bot.is_active
            or bot.organization_id != run.organization_id
            or bot.platform != incoming.platform
            or run.surface != incoming.platform
        ):
            return "bot"
        session = await channel_session_repo.get_by_bot_and_chat(
            db, bot.id, incoming.platform_chat_id
        )
        if (
            session is None
            or not session.is_active
            or session.chat_type != incoming.chat_type
            or session.conversation_id != run.conversation_id
        ):
            return "session"
        if run.channel_identity_id is None:
            return "identity"
        identity = await channel_identity_repo.get_by_id(db, run.channel_identity_id)
        if (
            identity is None
            or identity.platform != incoming.platform
            or identity.platform_user_id != incoming.platform_user_id
            or (
                bot.platform == "matrix"
                and identity.server_url != identity_scope(bot).get("server_url")
            )
        ):
            return "identity"
        if await vouch_requires_manual_link(db, run.organization_id, identity):
            return "mfa_required"
        exposure = await agent_exposure_repo.get_for_bot(
            db, agent_id=run.agent_id, channel_bot_id=bot.id
        )
        if exposure is None or not exposure.is_active:
            return "binding"
        try:
            server_unknown = self._check_access(incoming, bot, lenient=not strict)
        except AuthorizationError:
            return "access_policy"
        if run.initiated_by_publisher_fallback:
            if not self._admits_unlinked(incoming, bot):
                return "unlinked_not_admitted"
        elif identity.user_id != run.user_id or not await self._sender_is_active_member(
            db, bot, identity
        ):
            return "not_a_member"
        return _Passed(bot, server_unknown)

    async def route(self, incoming: IncomingMessage, db: AsyncSession) -> None:
        """Claim the delivery, acquire the per-chat lock, then process.

        The claim comes first, and before the lock on purpose: a redelivered
        message (a platform retries when its 2xx is lost) would otherwise
        queue behind the run it duplicates and then answer again - the lock
        converts the race into an orderly double answer, it never prevents
        one (#167). The lock then ensures concurrent messages in the same
        group chat are processed sequentially - no duplicate sessions, no
        interleaved agent calls.

        A run that does not finish gives the claim back, so the redelivery that
        follows it is answered rather than mistaken for a duplicate. Cancellation
        counts, which is why the handler is `BaseException`: a pod draining
        mid-run is the case the claim would otherwise outlive.
        """
        # Adapters remove the bot's own mention after their initial empty-post
        # check. A mention alone is no prompt: Anthropic drops its empty user
        # block and rejects the preceding assistant answer as a prefill.
        if not incoming.text.strip() and not incoming.attachments:
            return
        if not incoming.edit_admitted and not await claim_delivery(incoming):
            logger.info(
                "Duplicate channel delivery ignored: bot=%s platform=%s message=%s",
                incoming.bot_id,
                incoming.platform,
                delivery_ref(incoming.message_id),
            )
            return
        key = f"{incoming.bot_id}:{incoming.platform_chat_id}"
        if is_run_control(incoming.text):
            await self._route_inner(incoming, db)
            return
        running = _in_flight.get(key)
        if (
            running is not None
            and incoming.platform == "telegram"
            and incoming.chat_type != "private"
            and incoming.addressed is None
        ):
            bot = await channel_bot_repo.get_for_inbound(db, UUID(incoming.bot_id))
            if bot is None or not bot.is_active:
                return
            await self.resolve_addressing(bot, incoming)
        question = aside_question(incoming.text)
        if question is not None:
            # The command is a gesture, not part of what is asked.
            incoming = replace(incoming, text=question)
        try:
            if question is not None:
                # A question on the side of the running turn: answered now, from
                # the thread so far, rather than queued behind what it asks about.
                # This stays tool-free even when another worker owns the active turn.
                with answering_aside():
                    await self._route_inner(incoming, db)
                return
            steer = (
                running.inbox.add(incoming.text, source_id=incoming.message_id)
                if running is not None
                and running.authorization_generation == incoming.authorization_generation
                and running.sender == incoming.platform_user_id
                and incoming.text.strip()
                and not _as_command(incoming.text).startswith("/")
                # A remark to a colleague in the thread is not to the bot; a
                # second after the turn it would be ignored, and it is now too.
                and not self._is_overheard(incoming)
                # A steer carries words only. A message with a file or a voice
                # note waits for the turn to end and is answered as one of its
                # own, with what it carries.
                and not incoming.attachments
                else None
            )
            async with _chat_locks.hold(incoming.bot_id, incoming.platform_chat_id):
                if steer is not None and steer.applied:
                    # It reached the turn it was sent into, which answered it.
                    return
                if steer is not None:
                    # Too late for that turn's last request; mark it taken so the
                    # unapplied list stays honest, and answer it as its own turn.
                    steer.applied = True
                inbox = SteeringInbox(transcript={})
                from app.services.channels.steering import current_receipt

                if (receipt := current_receipt()) is not None:
                    from functools import partial

                    from app.services.channels.ingress import poll_steering

                    inbox.poll = partial(poll_steering, receipt, incoming)
                _in_flight[key] = InFlight(
                    inbox=inbox,
                    sender=incoming.platform_user_id,
                    authorization_generation=incoming.authorization_generation,
                )
                try:
                    with steerable(inbox):
                        await self._route_inner(incoming, db)
                finally:
                    _in_flight.pop(key, None)
        except BaseException:
            await release_delivery(incoming)
            raise

    async def refusal_before_publishing(
        self, incoming: IncomingMessage, db: AsyncSession
    ) -> str | None:
        """Why this sender's words may not be posted as the bot, or `None` to go on.

        For a command whose first act is to publish what the sender typed as a
        message of the bot's own - Discord's `/ask` - so a person the access
        policy turns away, or an account nobody has linked, cannot have text of
        their choosing posted into a channel before the turn that would refuse
        them runs. Accepted turns keep their normal rate-limit check; a refused
        unlinked sender is counted here before minting a bearer link invitation.
        """
        bot = await channel_bot_repo.get_for_inbound(db, UUID(incoming.bot_id))
        if not bot or not bot.is_active:
            return phrase("bot.unavailable")
        try:
            self._check_access(incoming, bot)
            identity = await self._resolve_identity(incoming, bot, db)
        except AuthorizationError as exc:
            return exc.message
        if incoming.platform == DISCORD_PLATFORM:
            # The turn's own sync runs only after this has posted the text, so
            # the membership checked here has to be brought up to date first:
            # a role taken away a moment ago must not have its holder's words
            # posted as the bot, and one just given must not be told to link.
            try:
                await self._sync_discord_roles(bot, identity, incoming, db)
            except BadRequestError as exc:
                return exc.message
        if not self._admits_unlinked(incoming, bot) and not await self._sender_is_active_member(
            db, bot, identity
        ):
            try:
                await self._check_rate_limit(bot, str(identity.id))
            except BadRequestError as exc:
                return exc.message
            return await self._invite_to_link(incoming, db)
        return None

    async def resolve_addressing(self, bot: ChannelBot, incoming: IncomingMessage) -> None:
        """Resolve native mentions before considering a message as run steering."""
        if (
            incoming.platform == "telegram"
            and incoming.chat_type != "private"
            and incoming.addressed is None
        ):
            incoming.addressed = await get_adapter(incoming.platform).resolve_addressing(
                unseal_bot_token(bot), incoming
            )
        self._apply_broadcast_policy(incoming, bot)

    async def _route_inner(self, incoming: IncomingMessage, db: AsyncSession) -> None:
        """Process an incoming channel message end-to-end.

        Steps:
            1. Load bot config from DB.
            2. Check access policy.
            3. Resolve or create ChannelIdentity.
            3a. If this chat confirmed a link in the browser, take the message
               as its code: a match links and answers, other text answers
               what to do and stops, while the sender is unlinked
               (`ChannelLinkService.complete_with_code`).
            4. Handle commands (/start, /new, /help, /link, /unlink), the
               state-changing ones gated on the same link admission as a turn.
            5. Resolve or create ChannelSession (+ Conversation).
            6. Rate-limit check.
            7. Hand an `@handle` message to that agent and stop.
            8. Otherwise start the workflow listening to this bot, if it takes
               the message, and stop.
            9. Otherwise run the bot's only exposed agent.
            10. Send reply via adapter.
        """
        bot = await channel_bot_repo.get_for_inbound(db, UUID(incoming.bot_id))
        if not bot or not bot.is_active:
            logger.debug("Bot %s not found or inactive - ignoring", incoming.bot_id)
            return
        if (
            incoming.authorization_generation is not None
            and bot.authorization_generation != incoming.authorization_generation
        ):
            raise BadRequestError(
                message="The WhatsApp connection changed after this delivery was received."
            )

        await self.resolve_addressing(bot, incoming)

        # Passive collection is silent when the bot's admission policy refuses it.
        # It must not create identities or post refusals for overheard bystanders.
        try:
            self._check_access(incoming, bot)
        except AuthorizationError:
            pass
        else:
            from app.services.channels.observation import observe

            await observe(db, bot, incoming, addressed=not self._is_overheard(incoming))

        if self._is_overheard(incoming):
            # Decided before anything is created or refused, not after. A bot in a
            # channel hears every post, so a refusal - a whitelist that does not
            # list the speaker, a jwt bot they have not linked to - posted before
            # this check talked over two colleagues, message after message, for
            # exactly the policies meant to narrow access; and an identity row was
            # minted for every bystander the bot would never answer. A message
            # naming a handle is not overheard even here - whether that handle is
            # ours is `_answer_mention`'s to judge, and its refusal stays its own.
            await remember_unaddressed(incoming)
            logger.debug(
                "channel_message_not_addressed",
                extra={"platform": incoming.platform, "bot_id": incoming.bot_id},
            )
            return

        try:
            self._check_access(incoming, bot)
        except AuthorizationError as exc:
            await self._refuse_if_named(bot, incoming, exc.message)
            return

        try:
            identity = await self._resolve_identity(incoming, bot, db)
        except AuthorizationError as exc:
            await self._refuse_if_named(bot, incoming, exc.message)
            return

        if incoming.platform == DISCORD_PLATFORM:
            # Before the membership check below, so a member given a mapped
            # role a moment ago is answered with it, and one who lost the role
            # that admitted them is refused (#2569).
            try:
                await self._sync_discord_roles(bot, identity, incoming, db)
            except BadRequestError as exc:
                await self._refuse_if_named(bot, incoming, exc.message)
                return
        # A chat that confirmed its link in the browser is waiting to send the
        # code back. Decided on the request's state, before anything else reads
        # the text: the code is not a question for an agent, and an invitation
        # here would delete the request it is waiting on.
        code_outcome = await ChannelLinkService(db).complete_with_code(incoming)
        if code_outcome == "linked":
            await self._send_reply(bot, incoming, LINK_CONFIRMED)
            return
        if code_outcome == "awaiting" and identity.user_id is None:
            try:
                await self._check_rate_limit(bot, str(identity.id))
            except BadRequestError as exc:
                await self._send_reply(bot, incoming, exc.message)
                return
            await self._send_reply(bot, incoming, AWAITING_CODE)
            return

        admit_unlinked = self._admits_unlinked(incoming, bot)
        # A private chat on a line that answers people with no account. Handed to the
        # agent router as it is, which gives a sender who is a member their own
        # standing whatever this says, so a membership that ends between this read
        # and its own never leaves the turn under the binding's creator.
        answers_as_agent = self._answers_as_agent(incoming, bot)
        # Whether *this sender* is the stranger, for how the turn speaks and what is
        # taken from them: a member in the same chat is not.
        as_agent = answers_as_agent and not await self._sender_is_active_member(db, bot, identity)

        # A username vouch can follow a Matrix account across organizations.
        # Require a manual link before executing a command or starting a turn.
        relink = await vouch_requires_manual_link(db, bot.organization_id, identity)
        if not relink:
            command_reply = await self._handle_command(
                incoming.text, incoming, bot, db, identity, admit_unlinked
            )
            if command_reply is not None:
                await self._send_reply(bot, incoming, command_reply)
                return

        if relink or (
            not admit_unlinked and not await self._sender_is_active_member(db, bot, identity)
        ):
            # Through `_refuse_if_named`, not `_send_reply`: a room message that
            # names a colleague passes the overheard gate on its handle, and the
            # invitation must not interrupt two people talking to each other. A
            # linked sender whose member is gone is refused here too, before any
            # attachment is fetched, stored or transcribed for a turn
            # `_membership_context` refuses anyway - which is now the second lock
            # rather than the first (#1456).
            try:
                await self._check_rate_limit(bot, str(identity.id))
            except BadRequestError as exc:
                # Consumed on the refusal path too, not only before a turn:
                # otherwise a refused sender mints a link request and an
                # invitation on every message with no allowance ever spent
                # (#1516). Rides the invite's own channel - shown where the
                # invite would show, silent where it would stay silent.
                await self._refuse_if_named(bot, incoming, exc.message)
                return
            await self._refuse_if_named(bot, incoming, await self._invite_to_link(incoming, db))
            return

        session = await self._resolve_session(incoming, bot, identity, db)

        try:
            await self._check_rate_limit(bot, str(identity.id))
        except BadRequestError as exc:
            await self._send_reply(bot, incoming, exc.message)
            return

        # The platform MCP credential is committed on an independent session during
        # preparation. Its provenance references this conversation, so admission
        # must be visible before preparation (not only before the model call).
        await db.commit()

        # A run parked on a question to this person that takes a typed answer:
        # the message is that answer, not a new turn beside a run still waiting.
        if await ChannelPrompts(db).reply(
            bot,
            platform=incoming.platform,
            platform_chat_id=incoming.platform_chat_id,
            platform_user_id=incoming.platform_user_id,
            text=incoming.text,
            sent_at=incoming.sent_at,
        ):
            return

        # Built here, once, from the row that admitted the message - so an agent
        # that asks about the channel asks about *this* channel, with the bot's
        # own token, and never about one named by the model. Free to build for a
        # turn that never uses it: nothing here calls the platform until a tool
        # does.
        directory = self._channel_directory(bot, incoming)

        # Once, above both paths. A mention that turns out to name nobody of ours
        # falls through to the default assistant, and fetching per path downloaded
        # the same attachment twice and left the first copy stored with nothing
        # pointing at it (#683).
        # A voice note goes one way and every other attachment the other: the
        # recording is transcribed and never handed to the agent, which cannot open
        # it, and the rest is stored and can be read. The split reads the type, so
        # an adapter whose payload named a file by id alone describes it first.
        if incoming.attachments:
            incoming.attachments = await get_adapter(bot.platform).describe_attachments(
                unseal_bot_token(bot), incoming.attachments
            )
        recordings, rest = self._split_recordings(incoming)
        incoming.attachments = rest
        files, file_refusals = await self._receive_files(
            db, bot, incoming, identity, as_agent=as_agent
        )
        # Attributed to the linked person only while they are still a member: a
        # room admits an unlinked or departed sender, and a usage row naming a
        # former member puts a call on the record of somebody who no longer
        # belongs to the organization.
        requested_by = (
            identity.user_id
            if recordings and await self._sender_is_active_member(db, bot, identity)
            else None
        )
        transcripts, voice_refusals = await self._transcribe(
            db, bot, recordings, requested_by=requested_by, as_agent=as_agent
        )
        file_refusals += voice_refusals
        incoming.text = self._with_transcripts(incoming.text, transcripts)

        # Above the branch, not below it. A message naming `@agent-slug` is
        # answered by `_answer_mention` and never reached this, so a named agent
        # brought into an existing thread got neither the transcript nor the
        # earlier files - and because the session was never stamped, every later
        # message to it skipped the backfill too.
        thread_history, earlier, earlier_refusals = await self._thread_context(
            db, bot, incoming, identity, session, directory, recordings
        )
        files += earlier
        file_refusals += earlier_refusals
        # A turn reads its files in sessions of its own - a document parser reads in
        # the background while it waits - and those see only what is committed.
        if files:
            await db.commit()

        # Loaded before the run, so the turn being run is the prompt and
        # everything before it is the history. The turn itself is written by the
        # runner, which is also what records the tool calls, the model and the
        # version this bot's own write dropped.
        history = await self._load_history(
            db, session.conversation_id, chat_type=incoming.chat_type
        )
        history.extend_public_context(thread_history)

        # The mention path opens its own placeholder lazily, because it may find
        # the handle names a colleague rather than an agent of ours and stay
        # silent - a "…" posted up front would be left hanging under two people's
        # conversation. The default path always answers when it is reached, so it
        # opens eagerly below: the "…" that tells a channel the bot is working
        # rather than crashed.
        if await self._answer_mention(
            incoming,
            bot,
            identity,
            session,
            db,
            directory,
            admit_unlinked,
            as_agent=answers_as_agent,
            stranger=as_agent,
            files=files,
            file_refusals=file_refusals,
            message_history=history,
        ):
            return

        if await self._start_workflow(bot, incoming, identity, db, files=files):
            return

        await self._acknowledge(bot, incoming)
        streamed = await self._open_streamed(bot, incoming) if bot.stream_answers else None
        live: AnswerSink | None
        handle: str | None
        if streamed is not None:
            live, handle = streamed, streamed.handle
        else:
            live, handle = await self._open_reply(bot, incoming)

        await self._run_turn(
            bot,
            incoming,
            db,
            run=ChannelAgentRouter(db).answer_default(
                incoming.text,
                incoming=incoming,
                platform=incoming.platform,
                organization_id=bot.organization_id,
                bot_id=bot.id,
                user_id=identity.user_id,
                channel_identity_id=identity.id,
                admit_unlinked=admit_unlinked,
                as_agent=answers_as_agent,
                conversation_id=session.conversation_id,
                platform_chat_id=incoming.platform_chat_id,
                memory_room_key=memory_room_key(
                    incoming.platform, incoming.platform_chat_id, incoming.chat_type
                ),
                channel_directory=directory,
                # How many turns this chat has had. `every_n` counts per chat,
                # because "every tenth message" is a question about this
                # conversation and not about whichever channel happened to be
                # tenth across the bot. *Whether* to say anything is the
                # binding's, and the binding is resolved a layer down.
                turn=session.turn_count,
                attachments=files,
                message_history=history,
                stream=None if live is None else channel_stream(live, incoming.locale),
            ),
            handle=lambda: handle,
            files=files,
            file_refusals=file_refusals,
            streamed=streamed,
            as_agent=as_agent,
        )

    async def _deliver(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        answer: str,
        answered: Any,
        handle: str | None,
        streamed: StreamedReply | None = None,
    ) -> bool:
        """Finish the turn in the message the person has been watching.

        A live reply is already on screen, so the answer replaces it rather than
        arriving underneath it - two messages saying the same thing is worse than
        the silence this replaced. A chart or a produced file still needs a
        second post: no platform lets a message gain an attachment by being
        edited.

        A finished answer is offered thumbs to rate it (#2084): in a streamed
        answer as it ends, on an edited one once the edit landed.
        """
        text = answer or _empty_answer(answered, incoming.locale)
        # The run rides on the message so a platform with a send window can hold it.
        run_id = str(answered.run_id) if answered.run_id is not None else None
        rated = (
            str(answered.run_id)
            if bot.rate_answers
            and answered.run_id is not None
            and answered.status == RunStatus.COMPLETED
            else None
        )
        if streamed is not None:
            if not await self._finish_streamed(bot, incoming, streamed, text, rated):
                return await self._send_reply(
                    bot,
                    incoming,
                    text,
                    answered.attachments,
                    image_png=answered.image_png,
                    run_id=run_id,
                    as_agent=answered.acts_as_agent,
                )
            if answered.image_png is None and not answered.attachments:
                return True
            text = ""
        elif handle is not None:
            adapter = get_adapter(incoming.platform)
            token = unseal_bot_token(bot)
            try:
                ends_at = await adapter.update_reply(
                    token, self._message(bot, incoming, text, final=True), handle
                )
            except PartlyDelivered:
                # The edit landed and some of the continuation did: posting the
                # answer whole would repeat what is already there. Unrated, as
                # the answer on screen is not the whole of it.
                logger.warning("live reply final edit partly delivered", exc_info=True)
                if answered.image_png is None and not answered.attachments:
                    return True
                text = ""
            except Exception:
                # The edit failed - a rate-limit on the last one, or the
                # placeholder was deleted so the PATCH 404s. Fall through to
                # `_send_reply` with the whole answer rather than blanking `text`
                # and posting nothing: `live_reply` promises the answer arrives
                # whole at the end whatever happened.
                logger.warning(
                    "live reply final edit failed; re-posting the answer whole", exc_info=True
                )
            else:
                if answered.image_png is None and not answered.attachments:
                    if rated is not None:
                        await self._offer_feedback(bot, incoming, text, ends_at or handle, rated)
                    return True
                # A chart or a file follows the answer, and the thumbs wait for
                # it: where a platform posts them as a message of their own
                # (Teams), they would otherwise ask for a rating of an answer
                # not yet all there.
                delivered = await self._send_reply(
                    bot, incoming, "", answered.attachments, image_png=answered.image_png
                )
                if delivered and rated is not None:
                    await self._offer_feedback(bot, incoming, text, ends_at or handle, rated)
                return delivered

        delivered = await self._send_reply(
            bot,
            incoming,
            text,
            answered.attachments,
            image_png=answered.image_png,
            run_id=run_id,
            as_agent=answered.acts_as_agent,
        )
        if delivered and rated is not None and text and incoming.platform == "teams":
            # The Teams card is its own activity, so it needs no answer ID.
            await self._offer_feedback(bot, incoming, text, "", rated)
        return delivered

    async def _answer_mention(
        self,
        incoming: IncomingMessage,
        bot: ChannelBot,
        identity: ChannelIdentity,
        session: ChannelSession,
        db: AsyncSession,
        directory: BoundChannelDirectory | None,
        admit_unlinked: bool,
        *,
        files: list[Any],
        file_refusals: list[str],
        message_history: list[ModelMessage] | None = None,
        as_agent: bool = False,
        stranger: bool = False,
    ) -> bool:
        """Answer `@handle …` with that agent, and report whether we did.

        Placed after the session is resolved so a mentioned agent shares the
        thread's conversation, and before the bot's own assistant so a named
        agent always wins: someone who typed a handle asked for that agent, and
        silently answering as something else is worse than not answering.

        A refusal - an unnamed sender in a private chat, an unknown handle, an
        agent they cannot see, an agent nobody exposed on this bot - is reported
        to the sender and still counts as handled. Falling through to the default
        assistant would answer a question that was not asked.

        The placeholder is opened lazily: a handle that names a colleague rather
        than an agent of ours raises before a token is streamed, so nothing is
        ever posted and no "…" is left hanging under two people's conversation.

        `files` arrive already fetched, because both paths need the same ones and
        this one runs first: receiving them here as well downloaded and stored
        every attachment on an unaddressed message twice, and only the second row
        was ever linked to the turn (#683).

        Two decisions arrive, and they differ for a member. `as_agent` is the line's:
        a private chat on a line that answers strangers, handed to the agent router,
        which gives a sender who is a member their own standing whatever it says.
        `stranger` is this sender's: they are not a member, so a refusal is worded
        for a customer.
        """
        live, handle_of = self._lazy_reply(bot, incoming)
        return await self._run_turn(
            bot,
            incoming,
            db,
            run=ChannelAgentRouter(db).answer(
                incoming.text,
                incoming=incoming,
                platform=incoming.platform,
                organization_id=bot.organization_id,
                bot_id=bot.id,
                user_id=identity.user_id,
                channel_identity_id=identity.id,
                admit_unlinked=admit_unlinked,
                as_agent=as_agent,
                conversation_id=session.conversation_id,
                platform_chat_id=incoming.platform_chat_id,
                memory_room_key=memory_room_key(
                    incoming.platform, incoming.platform_chat_id, incoming.chat_type
                ),
                channel_directory=directory,
                turn=session.turn_count,
                attachments=files,
                stream=channel_stream(live, incoming.locale),
                message_history=message_history or None,
            ),
            handle=handle_of,
            files=files,
            file_refusals=file_refusals,
            as_agent=stranger,
        )

    async def _start_workflow(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        identity: ChannelIdentity,
        db: AsyncSession,
        *,
        files: list[Any],
    ) -> bool:
        """Hand the message to the workflow listening to this bot, if it takes it.

        After the mention path, so a message naming an agent still reaches it, and
        before the bot's own agent, which answers whatever the workflow leaves.
        The workflow answers with a step of its own, so nothing is posted here
        unless the run cannot be admitted; the files stored for the turn are given
        back, since a run is handed the message's text and not its attachments.
        """
        try:
            taken = await WorkflowExposureService(db).receive_channel_message(
                bot, incoming, sender_user_id=identity.user_id
            )
        except (
            WorkflowAdmissionQuotaError,
            WorkflowInlineStorageLimitError,
            WorkflowBudgetReachedError,
            WorkflowRunInputTooLargeError,
        ) as exc:
            await self._discard_files(db, files)
            await self._send_reply(bot, incoming, exc.message)
            return True
        if taken:
            await self._discard_files(db, files)
        return taken

    async def _run_turn(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        db: AsyncSession,
        *,
        run: Awaitable[AnsweredTurn],
        handle: Callable[[], str | None],
        files: list[Any],
        file_refusals: list[str],
        streamed: StreamedReply | None = None,
        as_agent: bool = False,
    ) -> bool:
        """Run one turn's answering coroutine and answer, refuse or apologise once.

        The mention path and the default path run the same shape - try the agent,
        discard the turn's files and post the refusal on an `AppException`,
        apologise on any other crash, otherwise stitch the file notes and deliver
        - and they had drifted into two hand-written copies that disagreed (#1459).
        One copy now, with the two differences decided once:

        - **A crash apologises and consumes the claim, on either path.** The
          mention copy let a crash propagate, which released the dedupe claim and
          answered nothing, so the platform's redelivery ran it again; the default
          copy apologised once. Redelivering a persistent crash only re-runs it -
          and re-bills - for the same failure, and a transient one the sender
          re-sends, so the apology-and-consume is the behaviour both take.
        - **Every refusal or apology is posted through `_refuse_if_named`.** It
          posts wherever the platform reported the bot as addressed - always, on
          the default path - and stays silent where it did not: a channel mention
          the platform did not flag as ours, which is usually a colleague's handle
          but on a crash may be an agent-slug the platform did not report. This is
          the mention copy's own rule, now the default's too.

        A refused or crashed turn's already-stored files are discarded: a turn
        that produced no run leaves rows nothing points at, and `chat_files`
        carries no organization, so an unlinked row is scoped by `user_id` alone
        (#690, #1503). Nothing streamed on a refusal, so the lazy placeholder was
        never opened.

        Returns True when the turn was handled - answered, refused or apologised.
        False is the mention path's `UnaddressedMessage`: the handle named nobody
        of ours, so the message goes on to the default agent. The default path
        never raises it and ignores the result.

        A turn answered `as_agent` speaks to somebody with no account here, so a
        refusal is one fixed sentence whatever raised it - an archived agent, a
        missing model or a scope is not theirs to read - and the exception's type
        name is logged. The spending refusal is the exception: its own sentence
        is written for a customer to read.
        """
        from app.services.channels.reply_receipts import RequiredReply, required_reply
        from app.services.channels.steering import current_receipt

        receipt = (
            RequiredReply(db, bot, incoming, file_refusals=list(file_refusals))
            if current_receipt() is not None
            else None
        )
        try:
            with required_reply(receipt):
                answered = await run
        except UnaddressedMessage:
            return False
        except AppException as exc:
            await self._discard_files(db, files)
            refusal = exc.message
            if as_agent and not isinstance(exc, NoSpendingLimitError):
                logger.warning(
                    "channel_turn_refused",
                    extra={"bot_id": str(incoming.bot_id), "error": type(exc).__name__},
                )
                refusal = STRANGER_REFUSAL
            if receipt is None or await receipt.begin_submission():
                delivered = await self._post_failure(bot, incoming, handle(), refusal, streamed)
                if receipt is not None:
                    await receipt.settle(delivered=delivered)
            return True
        except Exception:
            logger.exception("Agent run failed for bot %s", incoming.bot_id)
            await self._discard_files(db, files)
            if receipt is None or await receipt.begin_submission():
                delivered = await self._post_failure(
                    bot,
                    incoming,
                    handle(),
                    "Sorry, something went wrong. Please try again.",
                    streamed,
                )
                if receipt is not None:
                    await receipt.settle(delivered=delivered)
            return True

        answer = self._with_notes(
            answered.text,
            file_refusals,
            _kept_back(answered.refused, stranger=answered.acts_as_agent),
            answered.delivery_notices,
        )
        if answered.run_id is not None and receipt is None:
            await conversation_repo.bind_channel_source(
                db, run_id=answered.run_id, role="user", source_id=incoming.message_id
            )
            await conversation_repo.bind_channel_source(
                db, run_id=answered.run_id, role="assistant", source_id=handle()
            )
            # The answer's row carries what was added to the turn, so the thread's
            # history must not bring the same posts in again.
            steering = current_steering()
            for source_id in steering.applied_sources() if steering is not None else ():
                await conversation_repo.bind_channel_source(
                    db, run_id=answered.run_id, role="assistant", source_id=source_id
                )
        if receipt is not None:
            await receipt.render(answer, native_id=handle())
            if not await receipt.begin_submission():
                return True
        try:
            with required_reply(receipt):
                delivered = await self._deliver(bot, incoming, answer, answered, handle(), streamed)
        except BaseException:
            if receipt is not None:
                await receipt.settle(delivered=False)
            raise
        if receipt is not None:
            await receipt.settle(delivered=delivered)
        # What the run stopped for - a decision, a question - offered here as
        # buttons rather than as a link to the console (#2064, #2067).
        if answered.parked_run_id is not None:
            await ChannelPrompts(db).offer(
                bot,
                platform=incoming.platform,
                platform_chat_id=incoming.platform_chat_id,
                run_id=answered.parked_run_id,
            )
        # What to do next, as buttons a press of which is the next message (#2301).
        elif delivered and answered.buttons and answered.run_id is not None:
            await ChannelNextSteps(db).offer(
                bot, incoming, run_id=answered.run_id, steps=[], buttons=answered.buttons
            )
        elif answered.next_steps and answered.run_id is not None:
            await ChannelNextSteps(db).offer(
                bot, incoming, run_id=answered.run_id, steps=answered.next_steps
            )
        elif answered.run_id is not None and not answered.acts_as_agent:
            from app.core.background import spawn_after_commit
            from app.services.channels.next_steps import offer_after_answer

            spawn_after_commit(
                db,
                offer_after_answer(
                    bot.organization_id,
                    answered.run_id,
                    IncomingMessage(
                        platform=incoming.platform,
                        bot_id=incoming.bot_id,
                        platform_user_id=incoming.platform_user_id,
                        platform_chat_id=incoming.platform_chat_id,
                        chat_type=incoming.chat_type,
                        text="",
                    ),
                ),
                name=f"channel-next-steps:{answered.run_id}",
            )
        return True

    async def _post_failure(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        handle: str | None,
        message: str,
        streamed: StreamedReply | None = None,
    ) -> bool:
        """Show a refusal or apology, replacing an open live reply rather than
        stranding its placeholder.

        A turn that had already streamed a status or partial answer has a message
        on screen, so the outcome edits *that* into place - a separate apology
        would leave the "…" hanging for ever, and `_refuse_if_named`'s
        stay-silent-when-not-addressed rule would post nothing at all (#1459). The
        edit falls back to a whole post the way `_deliver` does, because a
        placeholder that cannot be edited still has to be answered. Where no
        placeholder was opened - a crash before the first token, a refusal on the
        default path - it is `_refuse_if_named`, silent in a room it was not named
        in.

        A streamed answer is ended as failed and then rewritten as the refusal,
        so its steps and partial text do not read as an answer.
        """
        if streamed is not None:
            if not await self._finish_streamed(bot, incoming, streamed, message, None, failed=True):
                return await self._send_reply(bot, incoming, message)
            return True
        if handle is not None:
            adapter = get_adapter(incoming.platform)
            try:
                await adapter.update_reply(
                    unseal_bot_token(bot), self._message(bot, incoming, message, final=True), handle
                )
            except PartlyDelivered:
                logger.warning("live reply failure edit partly delivered", exc_info=True)
            except Exception:
                logger.warning(
                    "live reply failure edit failed; posting the message whole", exc_info=True
                )
                return await self._send_reply(bot, incoming, message)
            return True
        return await self._refuse_if_named(bot, incoming, message)

    def _lazy_reply(
        self, bot: ChannelBot, incoming: IncomingMessage
    ) -> tuple[LiveReply, Callable[[], str | None]]:
        """A live reply that posts its placeholder on the first push, not before.

        `_open_reply` puts a "…" on screen for every message it is called on. The
        mention path cannot use that: `answer()` may discover the handle names a
        colleague rather than an agent of ours and raise before a token is
        streamed, and a placeholder already posted would be left hanging under
        two people's conversation for ever. Opened on the first push instead,
        nothing appears unless the agent produced something - and a handle that
        resolves to nobody produces nothing.

        The handle is captured so `_deliver` can edit the message into the final
        answer; when nothing streamed it stays `None` and `_deliver` posts the
        answer whole, the same fallback a platform that cannot edit already takes.
        """
        adapter = get_adapter(incoming.platform)
        token = unseal_bot_token(bot)
        state: dict[str, str | None] = {"handle": None}
        opened = False

        async def push(text: str) -> None:
            nonlocal opened
            if not opened:
                opened = True
                # Only now is the question known to be ours to answer.
                await self._acknowledge(bot, incoming)
                state["handle"] = await self._post_placeholder(
                    adapter, token, bot, incoming, text or WORKING
                )
                return
            if state["handle"] is None:
                return
            await adapter.update_reply(token, self._message(bot, incoming, text), state["handle"])

        return LiveReply(push, locale=incoming.locale), lambda: state["handle"]

    @staticmethod
    def _message(
        bot: ChannelBot,
        incoming: IncomingMessage,
        text: str,
        *,
        in_reply: bool = False,
        final: bool = False,
    ) -> OutgoingMessage:
        """One outgoing message for the chat this one arrived in.

        Built in one place so the placeholder, each edit of it and the final
        answer agree on where they go and which server they go to. Only the
        placeholder replies to the incoming message: an edit addresses the
        message it rewrites, and a reply marker on it would be ignored or wrong.
        """
        return OutgoingMessage(
            platform_chat_id=incoming.platform_chat_id,
            text=text,
            reply_to_message_id=incoming.message_id if in_reply else None,
            api_base_url=getattr(bot, "api_base_url", None),
            final=final,
            locale=incoming.locale,
        )

    async def _post_placeholder(
        self,
        adapter: ChannelAdapter,
        token: str,
        bot: ChannelBot,
        incoming: IncomingMessage,
        text: str,
    ) -> str | None:
        """Post the message the answer will be written into, or `None`.

        `None` when the platform cannot edit what it has sent, or when posting
        failed - logged and swallowed, because both mean the same thing to the
        caller: answer the way we always did rather than cost somebody the answer.
        """
        try:
            return await adapter.begin_reply(
                token, self._message(bot, incoming, text, in_reply=True)
            )
        except Exception:
            logger.warning("Could not open a live reply on %s", incoming.platform, exc_info=True)
            return None

    @staticmethod
    def _channel_directory(
        bot: ChannelBot, incoming: IncomingMessage
    ) -> BoundChannelDirectory | None:
        """This channel, bound so an agent can ask about it - or `None`.

        Keyed on `channel_key`, not on `platform_chat_id`: in a thread the raw id
        is `channel:root`, and asking Mattermost about a post id gets a 404 for
        every question. The channel is the thing an agent asks about; the thread
        is where it is answering.

        `None` when the platform has no adapter registered, which is not a state
        an inbound message can reach - the adapter is what parsed it - but is one
        a test or a half-configured deployment can. Refusing the whole turn over
        a capability the agent probably does not have would be the wrong trade.
        """
        try:
            adapter = get_adapter(incoming.platform)
        except KeyError:
            logger.warning("No adapter for %s; channel lookup unavailable", incoming.platform)
            return None
        channel_id, thread_id = split_thread(incoming.platform_chat_id)
        return BoundChannelDirectory(
            adapter=adapter,
            bot_token=unseal_bot_token(bot),
            bot_id=bot.id,
            channel_id=channel_id,
            api_base_url=getattr(bot, "api_base_url", None),
            # The conversation this run is in, which on a threaded platform is not
            # the channel. `read_channel_history` was bound to `channel_key` alone,
            # so an agent asked to summarise what was decided above summarised
            # whatever else the room had been saying (#1353).
            thread_id=thread_id or None,
            private_chat=incoming.chat_type == "private",
            message_id=incoming.message_id,
        )

    @staticmethod
    def _split_recordings(
        incoming: IncomingMessage,
    ) -> tuple[list[IncomingAttachment], list[IncomingAttachment]]:
        """The voice notes on this message, and everything else.

        Split rather than filtered, because the two go different ways. A document
        or an image is stored and handed to the agent, which can read it. An
        `audio/ogg` blob is a byte count to a model, so handing one over is
        offering a file nobody can open - it is transcribed instead, and the
        recording itself is not put in front of the agent at all.

        On the mime type, which every adapter sets: Telegram invents
        `voice.ogg` / `audio/ogg` for a voice note because the platform sends
        neither a name nor a type, and Slack and Mattermost carry what was
        uploaded, typed from the extension or the clip marker where the platform
        left it untyped (`attachments.routed_type`).

        Each recording is logged with its type, because the type is the
        platform's and this is the line that says why a voice note was or was
        not heard - and by a reference to the platform's message id (not the id
        itself) and its place on the message rather than its file name, which a
        sender chose and which can be personal.
        """
        recordings = [a for a in incoming.attachments if a.mime_type.startswith("audio/")]
        rest = [a for a in incoming.attachments if not a.mime_type.startswith("audio/")]
        for index, recording in enumerate(recordings):
            logger.info(
                "Voice message routed to transcription: bot=%s message=%s recording=%d type=%s",
                incoming.bot_id,
                delivery_ref(incoming.message_id),
                index,
                recording.mime_type,
            )
        return recordings, rest

    async def _transcribe(
        self,
        db: AsyncSession,
        bot: ChannelBot,
        recordings: list[IncomingAttachment],
        *,
        requested_by: UUID | None,
        as_agent: bool = False,
    ) -> tuple[list[str], list[str]]:
        """What the voice notes on this message said, and what could not be read.

        `as_agent` is the router's decision that the sender is a stranger on a line
        that answers them; it is taken as given, never worked out again here.

        Returns transcripts and refusal lines, the same pair `_receive_files`
        returns, because they are answered the same way: the reply carries what did
        not make it, and the turn goes ahead with what did.

        The engine resolves through `speech_to_text_settings`: the bot's own
        pair and key, then its exposed agent's published override, then the
        organization's; the language from the agent, then the organization. The
        agent is the one this bot serves - never one an `@mention` names, since
        a handle said aloud cannot be routed and this runs before routing.

        A bot that cannot listen says so once rather than silently dropping the
        recording - a voice note that produces no reaction is indistinguishable
        from a bot that is broken - and says which of two reasons it is,
        because they are fixed by different people: the bot's operator turned
        transcription off, or nobody has set up a provider at all. A bot with no
        agent bound says nothing here: the message is refused anyway, and
        transcribing it first would be a paid call for nothing.

        Every recording handed to the provider leaves a usage row
        (`transcription_usage`), succeeded or failed, attributed to this bot,
        the agent it serves and `requested_by` - the person the sender's
        account is linked to, or nobody. Its length is the provider's figure,
        else the platform's (`IncomingAttachment.duration_seconds`). The row is
        flushed into this turn's transaction and committed with it; a
        recording refused before the provider (too large, not downloaded) or
        never attempted (off, nothing resolves) writes none.
        """
        if not recordings:
            return [], []
        if not bot.transcribe_voice_notes:
            return [], [
                STRANGER_NO_VOICE
                if as_agent
                else "This bot does not listen to voice messages - "
                "transcription is turned off for it."
            ]
        settings = await SpeechToTextSettingsService(db).for_bot(bot)
        if not settings.exposed:
            return [], []
        resolved = settings.resolved
        if resolved is None:
            return [], [
                STRANGER_NO_VOICE
                if as_agent
                else "This bot cannot listen to voice messages - nobody has set up a "
                "transcription provider for it."
            ]

        if as_agent and (stranger_refusal := await self._stranger_voice_refusal(db, bot)):
            return [], [stranger_refusal]
        limit = STRANGER_RECORDING_MAX_BYTES if as_agent else TRANSCRIPTION_MAX_BYTES

        adapter = get_adapter(bot.platform)
        token = unseal_bot_token(bot)
        service = TranscriptionService(db)
        transcripts: list[str] = []
        refusals: list[str] = []
        for recording in recordings:
            # Checked against the claim first, the same way an ordinary
            # attachment is. `TranscriptionService` applies `MAX_BYTES` to bytes
            # already in memory, so the voice path buffered the whole remote file
            # before any limit applied - and a channel bot is a rate-limited
            # public surface, so one large file, or a few senders at once, was a
            # worker's memory.
            if recording.size > limit:
                refusals.append(self._too_large_to_transcribe(recording, recording.size, limit))
                continue
            try:
                content = await adapter.download_attachment(
                    token, recording, max_bytes=limit if as_agent else None
                )
            except NotImplementedError:
                # The platform's adapter cannot fetch files yet: a known limit, not a failure.
                refusals.append(
                    f"{recording.filename}: this build cannot fetch files from "
                    f"{channel_name(adapter.platform)} yet."
                )
                continue
            except Exception:
                logger.warning("Could not fetch a voice message: bot=%s", bot.id, exc_info=True)
                refusals.append(f"{recording.filename}: could not be downloaded.")
                continue
            if as_agent and len(content) > limit:
                refusals.append(self._too_large_to_transcribe(recording, len(content), limit))
                continue
            # Held to the organization's longest dictation before any provider is
            # paid: 25 MB of low-bitrate audio is hours of it, and the sender's
            # limit counts messages, not minutes (Codex on #2204). Read off the
            # file where its container says, else as the platform reported it.
            seconds = measure_audio_seconds(content) or recording.duration_seconds
            if settings.max_seconds is not None:
                # A length nobody can state is refused, not taken as short: on a
                # public surface it is exactly the file a byte cap does not bound.
                if seconds is None:
                    refusals.append(
                        f"{recording.filename}: its length could not be read, so it "
                        "was not transcribed."
                    )
                    continue
                if seconds > settings.max_seconds:
                    refusals.append(
                        f"{recording.filename}: too long to transcribe (the limit is "
                        f"{settings.max_seconds} seconds)."
                    )
                    continue
            call = TranscriptionCall(
                organization_id=bot.organization_id,
                surface="channel",
                provider=resolved.provider,
                model=resolved.model,
                requested_by_user_id=requested_by,
                agent_id=settings.agent_id,
                channel_bot_id=bot.id,
                secret_id=resolved.secret_id,
                service_id=resolved.service_id,
            )
            started = time.monotonic()
            try:
                result = await service.transcribe(
                    self._as_sent(recording, content, seconds=seconds),
                    organization_id=bot.organization_id,
                    provider=resolved.provider,
                    model=resolved.model,
                    secret_id=resolved.secret_id,
                    shared_key=resolved.shared_key,
                    language=resolved.language,
                    service_id=resolved.service_id,
                )
            except AppException as exc:
                await transcription_usage.record(
                    db,
                    call,
                    input_bytes=len(content),
                    audio_seconds=seconds,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    failure=exc,
                )
                # Logged by the service with what actually happened; the sender is
                # owed the same one line whatever the reason.
                refusals.append(f"{recording.filename}: could not be transcribed.")
                continue
            await transcription_usage.record(
                db,
                call,
                input_bytes=len(content),
                # The provider's figure, else the one measured above - read off
                # the file or reported by the platform.
                audio_seconds=(
                    result.audio_seconds if result.audio_seconds is not None else seconds
                ),
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            transcripts.append(result.text)
        return transcripts, refusals

    @staticmethod
    def _too_large_to_transcribe(recording: IncomingAttachment, size: int, limit: int) -> str:
        return (
            f"{recording.filename}: too large to transcribe "
            f"({size // (1024 * 1024)} MB; the limit is {limit // (1024 * 1024)} MB)."
        )

    @staticmethod
    async def _stranger_voice_refusal(db: AsyncSession, bot: ChannelBot) -> str | None:
        """Why a voice note from somebody with no account is not transcribed, or `None`.

        Asked before anything is downloaded or paid for. The line needs a spending
        limit at all, and takes voice only under the organization's own monthly
        cap - an agent budget alone does not bound what strangers send in - which
        must not be spent already.
        """
        ceiling = await bot_ceiling(db, bot)
        if not ceiling.exists:
            return NoSpendingLimitError.message
        if ceiling.organization_monthly_usd is None:
            return STRANGER_NO_VOICE
        try:
            await assert_organization_within_budget(db, bot.organization_id)
        except BudgetExceeded:
            return NoSpendingLimitError.message
        return None

    @staticmethod
    def _as_sent(
        recording: IncomingAttachment, content: bytes, *, seconds: float | None = None
    ) -> Recording:
        """The recording as the provider is sent it: `voice.<ext>` for its type, and
        the length measured for it, which a self-hosted server's answer is held to.

        OpenAI and Groq choose the decoder from the file name, and a platform's
        name is whatever somebody called the file - `audio` with no extension
        for a Telegram upload, `.opus` for an Ogg voice note, `.mp4` for a Slack
        clip. Renamed from the type through the table dictation uses
        (`transcription.RECORDING_EXTENSIONS`). A type that table does not know
        keeps its own name and type: it is still audio, and the provider is the
        one that knows whether it can read it.
        """
        mime_type = recording_type(recording.mime_type)
        extension = RECORDING_EXTENSIONS.get(mime_type)
        if extension is None:
            return Recording(
                content=content,
                filename=recording.filename,
                mime_type=recording.mime_type,
                seconds=seconds,
            )
        return Recording(
            content=content, filename=f"voice.{extension}", mime_type=mime_type, seconds=seconds
        )

    @staticmethod
    def _with_transcripts(text: str, transcripts: list[str]) -> str:
        """The turn's prompt, with what the voice notes said woven into it.

        **Labelled, because an agent that thinks a transcript is typed text will
        act on it as if every word were certain.** Speech recognition mishears
        names, numbers and anything said over traffic, so an agent told the source
        can hedge a figure it half-heard and ask rather than guess - and one told
        nothing cannot. This is also what stops a recording being read as
        instructions somebody typed: it is a quotation of what was said.

        Woven into the message rather than sent as a second turn, because it is one
        thing somebody did: a voice note with a caption is one message, and two
        turns would have the agent answer the caption before hearing the recording.
        """
        if not transcripts:
            return text
        quoted = "\n\n".join(
            f"[Voice message, transcribed]\n{transcript}" for transcript in transcripts
        )
        return f"{text}\n\n{quoted}".strip() if text else quoted

    async def _receive_files(
        self,
        db: AsyncSession,
        bot: ChannelBot,
        incoming: IncomingMessage,
        identity: ChannelIdentity,
        *,
        as_agent: bool = False,
    ) -> tuple[list[Any], list[str]]:
        """Fetch, validate and store what arrived with the message.

        `as_agent` is the router's decision that the sender is a stranger on a line
        that answers them; it is taken as given, never worked out again here.

        Returns the rows and a line per file that did not make it, for the reply to
        carry. A message with no attachments costs nothing here - not even a token
        decryption - which is the common case.

        A stranger on a line that answers them (`as_agent`) is handled by
        `_receive_customer_files`. Any other unlinked sender is told to connect an
        account: a stored file belongs to a user row, and without the check this
        would raise where the refusal reads better.
        """
        if not incoming.attachments:
            return [], []
        if as_agent:
            return await self._receive_customer_files(db, bot, incoming)
        if identity.user_id is None:
            return [], [
                "To read your files, connect your account first. " + LINK_ACCOUNT_INSTRUCTION
            ]

        adapter = get_adapter(incoming.platform)
        return await ChannelAttachmentService(db).receive(
            adapter,
            unseal_bot_token(bot),
            incoming.attachments,
            user_id=identity.user_id,
            organization_id=bot.organization_id,
        )

    async def _receive_customer_files(
        self, db: AsyncSession, bot: ChannelBot, incoming: IncomingMessage
    ) -> tuple[list[Any], list[str]]:
        """What a customer with no account sent, when the line takes files at all.

        Off unless the bot's policy turns it on, and answered with one neutral
        sentence - never an invitation to link, which a customer has no account for.
        A stored file belongs to a user row, so it is stored under the person who
        bound the agent to the line; a binding with no such person takes none. Held
        to the smaller public upload size.
        """
        refusal = ["This line does not accept files."]
        if parse_policy(bot.access_policy).get("accept_customer_files") is not True:
            return [], refusal
        binding = await agent_exposure_repo.bound_to_bot(db, channel_bot_id=bot.id)
        if binding is None or binding.created_by_user_id is None:
            return [], refusal
        return await ChannelAttachmentService(db).receive(
            get_adapter(incoming.platform),
            unseal_bot_token(bot),
            incoming.attachments,
            user_id=binding.created_by_user_id,
            organization_id=bot.organization_id,
            max_bytes=settings.EMBED_MAX_UPLOAD_SIZE_MB * 1024 * 1024,
        )

    @staticmethod
    async def _discard_files(db: AsyncSession, files: list[Any]) -> None:
        """Give back what a turn stored, but only the rows still unlinked.

        The files are fetched and stored before the agent is resolved, so a turn
        that ends without ever linking them - a refusal raised in the agent's
        place, or a crash before a run was created - leaves rows nothing will link
        to a message and bytes nothing will read (#661). A crash *during* the run
        is different: the runner records the failed turn's user message and links
        these files to it, and commits, before re-raising - so discarding them
        would strip a persisted transcript of what the sender sent. Only the files
        the database still shows as unlinked are given back (#1503); nothing here
        is allowed to raise in the refusal's way.
        """
        if not files:
            return
        orphan_ids = await chat_file_repo.unlinked_ids(db, [file.id for file in files])
        orphaned = [file for file in files if file.id in orphan_ids]
        if orphaned:
            await ChannelAttachmentService(db).discard(orphaned)

    @staticmethod
    def _with_notes(answer: str, *notes: list[str]) -> str:
        """The answer, with what could not be delivered said out loud under it.

        Said rather than logged: a file the platform refused and a file the agent
        never wrote look identical to whoever asked for it, and an agent that
        believes its attachment was delivered will tell them it was.
        """
        lines = [line for group in notes for line in group]
        if not lines:
            return answer
        return "\n\n".join(part for part in (answer, "\n".join(lines)) if part)

    @staticmethod
    def _parse_policy(bot: ChannelBot) -> dict[str, Any]:
        """Return bot.access_policy as a dict regardless of storage format.

        SQLite stores access_policy as a JSON string; PostgreSQL/MongoDB store
        it natively as a dict. This helper normalises both cases.
        """
        raw = bot.access_policy or {}
        if isinstance(raw, str):
            return json.loads(raw) if raw else {}
        return raw

    def _check_access(
        self, incoming: IncomingMessage, bot: ChannelBot, *, lenient: bool = False
    ) -> bool:
        """Enforce access policy. Raises AuthorizationError if denied.

        Returns whether the Discord server could not be told, which only
        `lenient` ever allows: a server channel is approved by its server id, only
        a live message carries one, and a sender rebuilt from a run has none. A
        bot that approves no server refuses every server channel, id or not.
        """
        if incoming.platform == "matrix":
            server = identity_scope(bot).get("server_url")
            if server is None or incoming.raw.get("server_url") != server:
                raise AuthorizationError(
                    message="The Matrix message does not belong to this homeserver"
                )
        policy: dict[str, Any] = self._parse_policy(bot)
        mode: str = policy.get("mode", "open")
        server_unknown = False

        if incoming.platform == "discord" and incoming.chat_type == "group":
            approved = AccessPolicy.model_validate(policy).discord_guild_ids
            guild_id = str(incoming.raw.get("guild_id") or "")
            if lenient and approved and not guild_id:
                server_unknown = True
            elif guild_id not in approved:
                raise AuthorizationError(
                    message="This Discord server is not approved for this bot."
                )

        if mode == "whitelist":
            whitelist: list[str] = [str(x) for x in policy.get("whitelist", [])]
            if str(incoming.platform_user_id) not in whitelist:
                raise AuthorizationError(
                    message=policy.get("denied_message", "You are not authorised to use this bot.")
                )
        elif mode == "group_only":
            allowed: list[str] = [str(x) for x in policy.get("allowed_groups", [])]
            native_group = channel_key(incoming.platform_chat_id)
            if incoming.platform == "feishu":
                scope = room_scope(
                    bot.organization_id,
                    bot.feishu_region or "",
                    bot.feishu_app_id or "",
                    bot.feishu_tenant_key or "",
                )
                native_group, _ = feishu_destination(incoming.platform_chat_id, scope)
            if incoming.platform == "matrix":
                from app.services.channels.matrix_protocol import room_of

                native_group = room_of(native_group)
            # The room as well as the conversation: a key that folds a thread in
            # (`channel:thread`) is not the id a group is listed under.
            if str(incoming.platform_chat_id) not in allowed and native_group not in allowed:
                raise AuthorizationError(
                    message=policy.get(
                        "denied_message", "This bot is only available in specific groups."
                    )
                )
        # "open" and "jwt_linked" pass through here; jwt_linked is `_admits_unlinked`'s to enforce.
        return server_unknown

    async def _sender_is_active_member(
        self, db: AsyncSession, bot: ChannelBot, identity: ChannelIdentity
    ) -> bool:
        """Whether the sender's linked account is still an active member of this org.

        A link in `channel_identities` outlives the deactivation of the account
        behind it, so a linked-but-departed sender must be treated as unlinked
        before any attachment is fetched or transcribed - the joined read
        `member_repo.get_active` is what tells the two apart, and the same read
        `_membership_context` makes at the run (#1456).
        """
        if identity.user_id is None:
            return False
        membership = await member_repo.get_active(
            db, organization_id=bot.organization_id, user_id=identity.user_id
        )
        return membership is not None

    def _admits_unlinked(self, incoming: IncomingMessage, bot: ChannelBot) -> bool:
        """Whether somebody with no linked account may be answered here.

        In a room, yes. Somebody with the rights to invite the bot put it in a
        channel, and the people in that channel are the audience that invitation
        chose - so the turn runs under the binding's creator and the chat account
        is recorded on the run. Requiring each of them to open a direct message
        and click a link first made a channel a dead end: the refusal cannot
        carry the link, because the link is a bearer credential and everybody in
        the channel can read it (#639).

        In a direct message, only on a line that answers strangers
        (`public_line.bot_answers_unlinked_direct`: a platform that can take it and a
        policy that says so), and then as the agent itself.
        Otherwise no: it is a conversation with one person, the link is safe to
        send, and the account it connects is the point of it.

        `require_link` is the way back to refusing both, and this is what makes
        it mean anything: it sat in the default policy, the schema, the CLI and
        the dashboard while the gate it was meant to control refused everybody
        regardless.

        The `jwt_linked` mode refuses both on its own. An operator who picks a
        mode named for a linked account has asked for one, and the mode used to
        decide nothing unless `require_link` was also set - a gate that read as
        applied and was inert, behaviourally the same as `open`.
        """
        if incoming.chat_type == "private":
            return bot_answers_unlinked_direct(bot)
        policy = self._parse_policy(bot)
        if policy.get("mode") == "jwt_linked":
            return False
        return not bool(policy.get("require_link", False))

    def admits_stranger(self, incoming: IncomingMessage, bot: ChannelBot) -> bool:
        """Whether this message is from somebody the line answers as a stranger.

        The access policy lets it through, and it is a private chat on a line that
        answers people with no account. Whether the sender is in fact a member is
        the caller's to settle from their standing.
        """
        try:
            self._check_access(incoming, bot)
        except AuthorizationError:
            return False
        return self._answers_as_agent(incoming, bot)

    def _answers_as_agent(self, incoming: IncomingMessage, bot: ChannelBot) -> bool:
        """Whether an unlinked sender here is a stranger the agent answers as itself.

        A private chat on a line that answers strangers. A room's unlinked senders
        keep running under the binding, on every platform, so this is never true
        for one - and it says nothing about a sender who is a member, which the
        caller settles from the sender's own standing.
        """
        return incoming.chat_type == "private" and bot_answers_unlinked_direct(bot)

    @staticmethod
    def _apply_broadcast_policy(incoming: IncomingMessage, bot: ChannelBot) -> None:
        if incoming.broadcast_mention and incoming.addressed is not True:
            incoming.addressed = (
                ChannelMessageRouter._parse_policy(bot).get("respond_to_broadcasts") is True
            )

    @staticmethod
    def _is_overheard(incoming: IncomingMessage) -> bool:
        """Whether this message was said *near* the bot rather than to it.

                **A direct message is always to the bot** - there is nobody else in the
                room, so requiring a mention there would be asking somebody to address the
                only participant. In a channel it is the other way round: the bot is one
                member of many, and a message that names nobody names nobody.

                The distinction is what was missing. Mattermost's socket delivers every
                post in every channel the bot belongs to, so the default agent answered all
                of them - a bot added to a team channel replied to colleagues talking to
                each other (agenticos#634).

                `addressed is None` means the platform did not say, and that is deliberately
                *not* treated as unaddressed: Slack and Telegram deliver on their own
                subscription rules, and reading silence as "ignore" would make a working bot
                on either go quiet.

        **An `@agent-slug` handle counts as addressing the bot**, and it has to be read
                here rather than left to `_answer_mention`: an agent's slug is a name in *this*
                product, not an account on the platform, so it never appears in a mention list
                and a gate that only trusted that list would have silently broken every
                `@sales what is the refund window` in a channel.

                Read syntactically, which lets a message naming a *colleague* past this gate -
                `@ada` is a handle as far as the pattern is concerned. What stops the bot
                answering that is `_answer_mention` keeping its refusal to itself when the
                platform says the bot was not among the mentioned; see `_names_the_bot`.
        """
        if incoming.chat_type == "private" or incoming.addressed is not False:
            return False
        return parse_mention(incoming.text) is None

    @staticmethod
    def _names_the_bot(incoming: IncomingMessage) -> bool:
        """Whether the bot itself was addressed, as far as the platform will say.

        True in a direct message and true where the platform did not report mentions
        at all, both for the reason `_is_overheard` gives: neither is a case where
        silence is what somebody asked for.
        """
        return incoming.chat_type == "private" or incoming.addressed is not False

    async def _invite_to_link(self, incoming: IncomingMessage, db: AsyncSession) -> str:
        """What to answer somebody whose chat account is nobody's yet.

        A run belongs to a person - their budget, their permissions, their name
        on the audit entry - so an unlinked sender is refused whatever the bot's
        access policy says. The refusal carries the way out rather than
        describing it: a URL they open while already signed in.

        **Only in a direct message.** The URL is a bearer credential: whoever
        opens it claims this chat account. In a channel everybody can read it,
        so a channel gets the instruction and the direct message gets the link.
        """
        if incoming.chat_type != "private":
            return phrase("link.instruction", incoming.locale)
        url = await ChannelLinkService(db).request(incoming)
        return phrase("link.invitation", incoming.locale, url=url)

    async def _handle_command(
        self,
        text: str,
        incoming: IncomingMessage,
        bot: ChannelBot,
        db: AsyncSession,
        identity: ChannelIdentity,
        admit_unlinked: bool,
    ) -> str | None:
        """Handle bot commands. Returns reply text or None if not a command.

        `/new` and `/unlink` change shared state, so they are gated on the same
        admission the turn takes: a sender a link-required room would refuse
        cannot reset its session or unlink from it either (#1455). `/start`,
        `/help` and `/link` stay open to an unlinked sender - `/link` is the way
        back.

        The admission is active membership, not the bare link: a `channel_identity`
        keeps its `user_id` after that member is deactivated or removed, and the
        turn reads through that with `member_repo.get_active` in
        `_membership_context`. So an offboarded account - refused a turn - must not
        reset the shared session or own the conversation it opens either.
        """
        text = _as_command(text)
        if not text.startswith("/"):
            return None

        async def _admission() -> tuple[bool, UUID | None]:
            """Whether this sender may change shared state, and the active member
            behind the chat account - `None` when the link outlived the
            membership, so the issuer is resolved the same way the turn is."""
            member = (
                await member_repo.get_active(
                    db, organization_id=bot.organization_id, user_id=identity.user_id
                )
                if identity.user_id is not None
                else None
            )
            issuer = identity.user_id if member is not None else None
            return issuer is not None or admit_unlinked, issuer

        # Only the first word: no command takes an argument any more. `/link`
        # was the one that did, and it took a code somebody copied out of the
        # dashboard - which is the flow this replaced.
        cmd = text.split(maxsplit=1)[0].lower().split("@")[0]  # strip @botname suffix

        locale = incoming.locale
        if cmd == "/start":
            return phrase("command.start", locale, bot=bot.name)

        if cmd == "/help":
            return (
                phrase("command.help", locale)
                + "\n"
                + "\n".join(
                    f"/{name} - {phrase(f'command.{name}.about', locale)}"
                    for name, _what in CHANNEL_COMMANDS
                )
            )

        if cmd in {"/status", "/stop"}:
            admitted, _ = await _admission()
            if not admitted:
                return await self._invite_to_link(incoming, db)
            if session := await channel_session_repo.get_by_bot_and_chat(
                db, bot_id=bot.id, platform_chat_id=incoming.platform_chat_id
            ):
                from app.repositories import agent_run_repo

                run = await agent_run_repo.latest_for_channel_sender(
                    db,
                    organization_id=bot.organization_id,
                    conversation_id=session.conversation_id,
                    identity_id=identity.id,
                    prefer_running=cmd == "/stop",
                )
                if run is not None:
                    if cmd == "/status":
                        return phrase(
                            "command.status.latest",
                            locale,
                            status=phrase(f"run.status.{run.status}", locale),
                        )
                    if run.status == RunStatus.RUNNING.value:
                        await agent_run_repo.request_channel_stop(db, run=run)
                        await db.commit()
                        return phrase("command.stop.requested", locale)
                    return phrase(
                        "command.stop.not_running",
                        locale,
                        status=phrase(f"run.status.{run.status}", locale),
                    )
            return phrase("command.no_task", locale)

        if cmd == "/agents":
            # A bot serves exactly one agent, so "which agents are here" is "who am
            # I" - asked the way a chat asks it (#2068).
            binding = await agent_exposure_repo.bound_to_bot(db, channel_bot_id=bot.id)
            agent = (
                await agent_repo.get(db, binding.agent_id, organization_id=bot.organization_id)
                if binding is not None
                else None
            )
            if agent is None:
                return phrase("command.agents.none", locale)
            if agent.description:
                return phrase(
                    "command.agents.described",
                    locale,
                    agent=agent.name,
                    description=agent.description,
                )
            return phrase("command.agents.named", locale, agent=agent.name)

        if cmd == "/new":
            admitted, issuer = await _admission()
            if not admitted:
                return await self._invite_to_link(incoming, db)
            session = await channel_session_repo.get_by_bot_and_chat(
                db, bot_id=bot.id, platform_chat_id=incoming.platform_chat_id
            )
            if session:
                # The issuer, not `session.identity_id`: the new conversation
                # belongs to whoever reset the thread, not to the person who
                # opened it (#1455). `None` for an admitted-but-unnamed sender - a
                # former member in an open room - so a stale link does not deed
                # them a room that participant management can then never reach.
                new_conv = await conversation_repo.create_conversation(
                    db,
                    title=f"{platform_name(incoming.platform)} Chat",
                    user_id=issuer,
                    organization_id=bot.organization_id,
                )
                await channel_session_repo.update(
                    db,
                    db_session=session,
                    update_data={
                        "conversation_id": new_conv.id,
                        "thread_context_at": datetime.now(UTC),
                        "thread_backfilled_at": datetime.now(UTC),
                        "thread_history_version": 0,
                    },
                )
            return phrase("command.new", locale)

        if cmd == "/link":
            # Takes no argument any more: it asks for a fresh link rather than
            # carrying a code somebody copied. Kept because "how do I connect
            # this?" is a question people ask in words, and because a URL that
            # expired needs a way to ask for another.
            if incoming.chat_type == "private":
                # The other door onto `_invite_to_link`, and it runs before the
                # admission gate's allowance is consulted, so a refused sender
                # could churn link requests through `/link` where the plain
                # message is now throttled (#1516). Only in a direct message,
                # where the invite actually mints a request.
                try:
                    await self._check_rate_limit(bot, str(identity.id))
                except BadRequestError as exc:
                    return exc.message
            try:
                return await self._invite_to_link(incoming, db)
            except Exception:
                logger.exception("Unexpected error processing /link command")
                return phrase("command.failed", locale)

        if cmd == "/unlink":
            admitted, _issuer = await _admission()
            if not admitted:
                return await self._invite_to_link(incoming, db)
            previous = identity.user_id
            # Declined as well as unlinked: a platform that vouches for the
            # sender would otherwise link them again at their next message.
            await channel_identity_repo.unlink_declining(
                db, identity=identity, everywhere=unlink_holds_everywhere(identity)
            )
            if incoming.platform == DISCORD_PLATFORM and previous is not None:
                await DiscordRoleSync(db).release(previous)
            return phrase("command.unlinked", locale)

        return None

    async def _resolve_identity(
        self, incoming: IncomingMessage, bot: ChannelBot, db: AsyncSession
    ) -> ChannelIdentity:
        """Get or create ChannelIdentity for this platform user.

        Whether an unlinked one may be answered is `_admits_unlinked`'s decision,
        made after this returns, so the refusal can carry the link where it is safe
        to send. A second refusal here answered a plain sentence and no link.

        Also settles the language the bot's own words take for this sender
        (`incoming.locale`): their linked member's console language, once any link
        a vouch makes here is in place.
        """
        identity = await channel_identity_repo.get_or_create(
            db,
            platform=incoming.platform,
            platform_user_id=incoming.platform_user_id,
            platform_username=incoming.platform_username,
            platform_display_name=incoming.platform_display_name,
            user_id=None,
            **identity_scope(bot),
        )
        if identity.user_id is not None and self._sms_link_lapsed(incoming.platform, identity):
            # Dropped rather than refused: the person is asked to link again like any
            # unlinked sender, and a sender who still holds the number can.
            await channel_identity_repo.update(
                db, db_identity=identity, update_data={"user_id": None}
            )
        if identity.user_id is None and not identity.vouch_declined:
            await self._link_vouched(incoming, bot, db, identity)
        incoming.locale = await member_locale(db, identity.user_id, incoming.locale)
        return identity

    @staticmethod
    def _sms_link_lapsed(platform: str, identity: ChannelIdentity) -> bool:
        """Whether this phone number was linked longer ago than the deployment trusts it.

        A number is not the person: it can be reassigned or taken over, and a valid Twilio
        signature authenticates Twilio, not continued ownership. So an SMS link expires
        (`SMS_LINK_MAX_AGE_DAYS`) and is made again by the person.
        """
        limit = settings.SMS_LINK_MAX_AGE_DAYS
        if platform != "sms" or limit <= 0:
            return False
        linked = identity.updated_at or identity.created_at
        return linked is not None and datetime.now(UTC) - linked > timedelta(days=limit)

    async def _link_vouched(
        self,
        incoming: IncomingMessage,
        bot: ChannelBot,
        db: AsyncSession,
        identity: ChannelIdentity,
    ) -> None:
        """Link an unlinked sender the platform vouches for, where it can.

        By address first (#1985), then by the OIDC provider's username (#3736).
        A platform that cannot say, or a lookup that fails, leaves the identity
        unlinked - the link flow is still there, and a failed lookup must not
        cost the person their answer. Not asked for an identity its owner
        unlinked (`vouch_declined`), nor for one whose account they unlinked on
        the mapped homeserver under another URL, nor where a second factor is
        required (`vouching_allowed`) - asked first, before the platform is.

        A link made here is logged rather than audited: an audit entry takes the
        organization's audit chain, which has to be a transaction's last lock
        (#1763), and this one goes on to write the session and conversation.
        """
        links = ChannelLinkService(db)
        if not await links.vouching_allowed():
            return
        try:
            adapter = get_adapter(incoming.platform)
            email = await adapter.vouched_email(unseal_bot_token(bot), incoming)
            username = (
                None
                if email
                else await adapter.vouched_username(incoming, api_base_url=bot.api_base_url)
            )
        except httpx.HTTPError, ChannelNotConfigured, ValueError:
            logger.warning(
                "channel_vouch_failed",
                extra={"platform": incoming.platform, "bot_id": incoming.bot_id},
                exc_info=True,
            )
            return
        if (email or username) and await channel_identity_repo.declined_everywhere(
            db, platform=incoming.platform, platform_user_id=incoming.platform_user_id
        ):
            return
        if email:
            linked, by = await links.link_vouched(identity, email), "email"
        elif username and not await organization_requires_mfa(db, bot.organization_id):
            linked, by = await links.link_vouched_username(identity, username), "username"
        else:
            return
        if linked:
            logger.info(
                "channel_identity_vouched",
                extra={
                    "platform": incoming.platform,
                    "bot_id": str(bot.id),
                    "organization_id": str(bot.organization_id),
                    "identity_id": str(identity.id),
                    "user_id": str(identity.user_id),
                    "by": by,
                },
            )

    async def _resolve_session(
        self,
        incoming: IncomingMessage,
        bot: ChannelBot,
        identity: ChannelIdentity,
        db: AsyncSession,
    ) -> ChannelSession:
        """Get or create ChannelSession (+ backing Conversation) for this bot+chat.

        Whether the thread above this message still has to be read is *not*
        decided here: it is `channel_sessions.thread_backfilled_at`, because "the
        conversation was just created" is only a proxy for it and the two come
        apart exactly where it hurts - a session opened while the bot was
        dropping messages exists, holds a few useless turns, and the proxy
        answers "not new" for ever.
        """
        session = await channel_session_repo.get_by_bot_and_chat(
            db, bot_id=bot.id, platform_chat_id=incoming.platform_chat_id
        )
        if not session:
            session = await channel_session_repo.create(
                db,
                bot_id=bot.id,
                identity_id=identity.id,
                platform_chat_id=incoming.platform_chat_id,
                chat_type=incoming.chat_type,
                conversation_id=(await self._first_conversation(incoming, bot, identity, db)),
            )
        elif await self._owner_changed(session, incoming, identity, db, bot=bot):
            # The owner or bound agent changed: what the old conversation holds, and above
            # all the web conversation a private chat now continues, is not the new
            # holder's. A fresh start, and whatever was waiting on an answer goes with it.
            await sms_prompts.forget(
                str(bot.id), incoming.platform_chat_id, platform=incoming.platform
            )
            session = await channel_session_repo.update(
                db,
                db_session=session,
                update_data={
                    "identity_id": identity.id,
                    "conversation_id": await self._first_conversation(incoming, bot, identity, db),
                },
            )
        # Records that this chat had a turn, which is what "report usage every n
        # messages" counts. Here rather than after the answer, because a turn that
        # failed still happened - a counter that only advanced on success would
        # drift quietly against the messages people actually sent.
        return await channel_session_repo.touch(db, session)

    @staticmethod
    async def _owner_changed(
        session: ChannelSession,
        incoming: IncomingMessage,
        identity: ChannelIdentity,
        db: AsyncSession,
        *,
        bot: ChannelBot,
    ) -> bool:
        """Whether this private chat's conversation belongs to somebody other than who is now linked.

        A phone number can be re-linked to another member; the chat's session is keyed on
        the number, so it would otherwise carry the previous holder's history into the new
        holder's runs. Only a private chat is checked: a room's conversation is the room's.
        """
        if incoming.chat_type != "private" or identity.user_id is None:
            return False
        conversation_id = session.conversation_id
        if conversation_id is None:
            return False
        owner = await conversation_repo.get_owner(db, conversation_id)
        if owner is None:
            return False
        if owner != identity.user_id:
            return True
        # A bridge's asserted sender identity is not consent to disclose console history.
        return (
            await primary_conversation_repo.agent_for_conversation(
                db,
                organization_id=bot.organization_id,
                conversation_id=conversation_id,
            )
            is not None
        )

    @staticmethod
    async def _first_conversation(
        incoming: IncomingMessage, bot: ChannelBot, identity: ChannelIdentity, db: AsyncSession
    ) -> Any:
        """Keep channel history separate from private console conversations.

        Linking a platform identity authenticates the sender; it does not authorize
        a bot or bridge to receive the person's pre-existing console history.
        """
        title = f"{platform_name(incoming.platform)} Chat"
        conv = await conversation_repo.create_conversation(
            db, title=title, user_id=identity.user_id, organization_id=bot.organization_id
        )
        return conv.id

    async def _sync_discord_roles(
        self,
        bot: ChannelBot,
        identity: ChannelIdentity,
        incoming: IncomingMessage,
        db: AsyncSession,
    ) -> None:
        """Bring a linked Discord sender's memberships up to date with their roles (#2569).

        Counted on an allowance of its own before Discord is asked, at the
        bot's per-sender rate: it runs ahead of the commands, and `/help` and
        the rest return before a turn's allowance is spent, so without it every
        message could have the bot call Discord once per mapped server while
        holding a database connection. An unlinked sender is asked about
        nothing and is not counted.

        Raises:
            BadRequestError: The sender has used up the allowance.
        """
        if identity.user_id is None:
            return
        checked_for = (str(bot.id), str(identity.user_id), str(identity.id))
        if incoming.discord_roles_checked_for == checked_for:
            return
        await self._check_rate_limit(bot, f"user:{identity.user_id}", surface="discord-roles")
        await DiscordRoleSync(db).on_turn(bot, identity, incoming.raw)
        incoming.discord_roles_checked_for = checked_for

    async def _check_rate_limit(
        self, bot: ChannelBot, identity_id: str, *, surface: str = "channel"
    ) -> None:
        """Count this message against the chat account's allowance on this bot.

        Ten a minute unless `bot.access_policy.rate_limit_rpm` says otherwise.
        Counted in the deployment's shared Redis through `rate_limit.consume`,
        for the reason that module gives: production runs several API workers,
        and a count kept in this process lets through the allowance once per
        worker while reading as the number that was configured. The window's
        expiry is also what bounds the keyspace - a per-process dict kept an
        entry for every chat account the process had ever heard from.

        When that limiter could not count - Redis down, or none configured - the
        turn is counted in `_fallback_windows` instead, so a permitted sender is
        still held to the allowance on this worker for as long as the outage
        lasts. Fail-open here would remove a production control for the length
        of a cache blip.

        `surface` keeps a second allowance apart from the turn's, counted at the
        same rate: the Discord role sync's.

        Raises:
            BadRequestError: If the rate limit is exceeded.
        """
        policy: dict[str, Any] = self._parse_policy(bot)
        limit = Limit(attempts=int(policy.get("rate_limit_rpm", _DEFAULT_RPM)))
        caller = f"bot:{bot.id}:identity:{identity_id}"
        decision = await rate_limit.consume(surface=surface, caller=caller, limit=limit)
        allowed = decision.allowed
        if not decision.metered:
            allowed = _fallback_windows.consume(
                f"{surface}:{caller}", attempts=limit.attempts, window_seconds=limit.window_seconds
            )
        if not allowed:
            raise BadRequestError(message="Rate limit exceeded. Please slow down.")

    async def _open_reply(
        self, bot: ChannelBot, incoming: IncomingMessage
    ) -> tuple[LiveReply | None, str | None]:
        """Put a message on screen now, and return how to keep writing it.

        This is the difference between a bot that is thinking and a bot that has
        crashed, and from the outside those looked identical: a channel bot
        posted one finished message and nothing before it, so a question that
        took twelve seconds and three tool calls bought twelve seconds of
        silence.

        `(None, None)` when the platform cannot edit what it has sent, or when
        posting the placeholder failed. Both mean the same thing to the caller -
        answer the way we always did - which is why a failure here is logged and
        swallowed rather than costing somebody their answer.
        """
        adapter = get_adapter(incoming.platform)
        token = unseal_bot_token(bot)
        handle = await self._post_placeholder(adapter, token, bot, incoming, WORKING)
        if handle is None:
            return None, None

        await adapter.typing(str(bot.id), self._message(bot, incoming, WORKING, in_reply=True))

        async def push(text: str) -> None:
            await adapter.update_reply(token, self._message(bot, incoming, text), handle)

        return LiveReply(push, locale=incoming.locale), handle

    async def _open_streamed(
        self, bot: ChannelBot, incoming: IncomingMessage
    ) -> StreamedReply | None:
        """An answer the platform renders natively as it streams, where it can (#2084)."""
        native = await get_adapter(incoming.platform).open_answer(
            unseal_bot_token(bot),
            incoming,
            steps="plan" if bot.step_display == "plan" else "timeline",
        )
        return None if native is None else StreamedReply(native)

    async def _finish_streamed(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        streamed: StreamedReply,
        text: str,
        rated: str | None,
        *,
        failed: bool = False,
    ) -> bool:
        """End a streamed answer with `text`; `False` when it has to be posted instead.

        What was streamed stays when `text` continues it. When it does not - a
        guardrail rewrote the answer, or this is a refusal - the message is
        rewritten whole, so nobody is left reading the text that was taken back.
        """
        adapter = get_adapter(incoming.platform)
        token = unseal_bot_token(bot)
        try:
            if not await streamed.finish(text, failed=failed, feedback_run_id=rated):
                await adapter.update_reply(
                    token, self._message(bot, incoming, text), streamed.handle
                )
        except Exception:
            logger.warning("Could not finish a streamed answer; posting it whole", exc_info=True)
            return False
        return True

    async def _offer_feedback(
        self, bot: ChannelBot, incoming: IncomingMessage, text: str, handle: str, run_id: str
    ) -> None:
        """Offer feedback after delivery without making it part of the answer send."""
        try:
            await get_adapter(incoming.platform).offer_feedback(
                unseal_bot_token(bot),
                self._message(bot, incoming, text),
                handle,
                run_id,
                bot_id=str(bot.id),
            )
        except Exception:
            logger.warning("Could not offer feedback on an answer", exc_info=True)

    async def _acknowledge(self, bot: ChannelBot, incoming: IncomingMessage) -> None:
        """React to the question with the bot's emoji, when it has one (#2084).

        Never fatal: an emoji the workspace does not have, or a missing scope,
        costs the reaction and nothing else.
        """
        if not bot.ack_reaction:
            return
        try:
            await get_adapter(incoming.platform).acknowledge_message(
                unseal_bot_token(bot),
                incoming,
                bot.ack_reaction,
                api_base_url=bot.api_base_url,
            )
        except Exception:
            logger.warning("Could not react to a message on %s", incoming.platform, exc_info=True)

    async def _refuse_if_named(
        self, bot: ChannelBot, incoming: IncomingMessage, message: str
    ) -> bool:
        """Post a refusal only where the bot was actually addressed.

        In a channel the bot is one member of many, so a refusal to a message
        that named it belongs on screen - but a refusal to a message that named a
        colleague, or named nobody, is the interruption the overheard gate exists
        to stop, arriving through the refusal rather than the answer.
        `_answer_mention` already keeps its unknown-handle refusal to itself for
        this reason; an access or identity refusal takes the same rule.
        """
        if self._names_the_bot(incoming):
            return await self._send_reply(bot, incoming, message)
        logger.info(
            "channel_refusal_not_addressed",
            extra={"platform": incoming.platform, "bot_id": incoming.bot_id},
        )

        return False

    async def _send_reply(
        self,
        bot: ChannelBot,
        incoming: IncomingMessage,
        text: str,
        attachments: list[OutgoingAttachment] | None = None,
        *,
        image_png: bytes | None = None,
        run_id: str | None = None,
        as_agent: bool = False,
    ) -> bool:
        """Decrypt the bot token and send a reply via the appropriate adapter.

        A chart travels as `image_png` rather than as an attachment: every
        adapter posts it as a picture beside the text, where an attachment is
        something to download.
        """
        try:
            adapter = get_adapter(incoming.platform)
            decrypted_token = unseal_bot_token(bot)
            out = OutgoingMessage(
                platform_chat_id=incoming.platform_chat_id,
                text=text,
                parse_mode="Markdown",
                reply_to_message_id=incoming.message_id,
                api_base_url=getattr(bot, "api_base_url", None),
                attachments=attachments or [],
                image_png=image_png,
                run_id=run_id,
            )
            native_id = await adapter.send_message(decrypted_token, out)
            from app.services.channels.reply_receipts import remember_delivered_post

            await remember_delivered_post(native_id)
        except Exception:
            logger.exception(
                "Failed to send reply for bot %s to chat %s",
                incoming.bot_id,
                incoming.platform_chat_id,
            )
            if image_png is not None:
                # Do not retry an ambiguous upload: report its unconfirmed
                # outcome using a separate, text-only reply.
                await self._send_reply(
                    bot,
                    incoming,
                    PICTURE_DELIVERY_UNCONFIRMED_STRANGER
                    if as_agent
                    else PICTURE_DELIVERY_UNCONFIRMED,
                )
            return False
        else:
            return True

    async def _thread_context(
        self,
        db: AsyncSession,
        bot: ChannelBot,
        incoming: IncomingMessage,
        identity: ChannelIdentity,
        session: ChannelSession,
        directory: BoundChannelDirectory | None,
        handled: Sequence[IncomingAttachment],
    ) -> tuple[list[ModelMessage], list[ChatFile], list[str]]:
        """Refresh timestamped text without refetching files from an already read thread."""
        needs_files = session.thread_backfilled_at is None
        history, read_transcript = await self._sync_thread_context(
            db, bot, incoming, session, directory
        )
        files: list[ChatFile] = []
        refusals: list[str] = []
        read_files = not needs_files
        if needs_files and read_transcript:
            files, refusals, read_files = await self._thread_files(
                db, bot, incoming, identity, handled=handled
            )
        updates: dict[str, object] = {}
        if read_transcript:
            updates["thread_history_version"] = 1
        if needs_files and read_files:
            updates["thread_backfilled_at"] = datetime.now(UTC)
        if updates:
            await channel_session_repo.update(db, db_session=session, update_data=updates)
        return history, files, refusals

    async def _sync_thread_context(
        self,
        db: AsyncSession,
        bot: ChannelBot,
        incoming: IncomingMessage,
        session: ChannelSession,
        directory: BoundChannelDirectory | None,
    ) -> tuple[list[ModelMessage], bool]:
        """Import only this thread's unseen context into the normal compactable transcript."""
        if directory is None or session.conversation_id is None:
            return [], True
        _, thread_id = split_thread(incoming.platform_chat_id)
        if not thread_id or incoming.message_id == thread_id:
            return [], True
        try:
            page = await directory.history_page(
                limit=THREAD_BACKFILL_MESSAGES,
                scope="thread",
                filters=HistoryQuery(
                    after=session.thread_context_at - timedelta(microseconds=1)
                    if session.thread_context_at
                    else None
                ),
            )
            posts = list(page.posts)
        except ChannelDirectoryUnsupported:
            return [], True
        except Exception:
            logger.warning("channel_thread_context_unavailable", exc_info=True)
            return [
                ModelRequest(
                    parts=[
                        UserPromptPart(
                            content=(
                                "[The earlier messages in this thread could not be refreshed. "
                                "Do not assume you saw the latest discussion; use read_channel_history if available.]"
                            )
                        )
                    ]
                )
            ], False
        current = next((post for post in posts if self._is_current_post(post, incoming)), None)
        if current is None or current.posted_at is None:
            return [
                ModelRequest(
                    parts=[
                        UserPromptPart(
                            content=(
                                "[This thread's history page did not identify the current message's time. "
                                "No later messages were imported; use read_channel_history for earlier discussion.]"
                            )
                        )
                    ]
                )
            ], False
        through = current.posted_at
        since = session.thread_context_at
        candidates = [
            post
            for post in posts
            if not self._is_current_post(post, incoming)
            and (post.posted_at is None or post.posted_at <= through)
            and (since is None or post.posted_at is None or post.posted_at >= since)
        ]
        candidates.sort(
            key=lambda post: (
                post.posted_at or datetime.min.replace(tzinfo=UTC),
                post.post_id or "",
            )
        )
        truncated = page.cursor is not None
        candidates = candidates[-THREAD_BACKFILL_MESSAGES:]
        admits = await self._backfill_admits(db, bot, incoming, candidates)
        known = await conversation_repo.known_channel_posts(
            db,
            conversation_id=session.conversation_id,
            source_ids=[post.post_id for post in candidates if post.post_id is not None],
        )
        for post in candidates:
            if (
                not post.text.strip()
                or not post.post_id
                or post.post_id in known
                or not admits(post)
                or aside_question(post.text) is not None
            ):
                continue
            identity = (
                await channel_identity_repo.get_or_create(
                    db,
                    platform=incoming.platform,
                    platform_user_id=post.author_id,
                    platform_username=post.author if post.author != post.author_id else None,
                    **identity_scope(bot),
                )
                if post.author_id
                else None
            )
            await conversation_repo.add_channel_reference(
                db,
                conversation_id=session.conversation_id,
                source_id=post.post_id,
                content=post.text,
                identity_id=None if identity is None else identity.id,
                posted_at=post.posted_at,
            )
        await channel_session_repo.update(
            db, db_session=session, update_data={"thread_context_at": through}
        )
        if truncated:
            await conversation_repo.add_channel_reference(
                db,
                conversation_id=session.conversation_id,
                source_id=f"thread-gap:{through.isoformat()}",
                identity_id=None,
                posted_at=through,
                content=(
                    f"A bounded page of up to {THREAD_BACKFILL_MESSAGES} messages of this thread was imported. "
                    "The provider reports more thread history outside this page. Use read_channel_history with scope=thread "
                    "and pagination when needed. Other channel conversations were not loaded."
                ),
            )
        return [], True

    async def _thread_files(
        self,
        db: AsyncSession,
        bot: ChannelBot,
        incoming: IncomingMessage,
        identity: ChannelIdentity,
        handled: Sequence[IncomingAttachment] = (),
    ) -> tuple[list[ChatFile], list[str], bool]:
        """The files posted in this thread before we were brought into it.

        The transcript alone was not enough, and the bot said so accurately: asked
        *"what do you see"* about a screenshot posted a message earlier, it
        answered that it could see no image in the conversation - only the text.
        It was right, which is the tell that this half was missing rather than
        broken.

        Fetched through `ChannelAttachmentService`, the same path an attachment on
        the live message takes, so the size limits and the storage are one
        mechanism rather than two. Attributed to whoever mentioned the bot: they
        are the person who pointed it at this thread, and a stored file belongs to
        a user row - which also means an unlinked sender gets none, exactly as
        they get none of their own.

        Bounded harder than the transcript is. A transcript of fifty lines is a
        prompt; fifty downloads before an answer starts is a minute of silence and
        somebody's storage quota, so only the last few files come back.
        """
        _, thread_id = split_thread(incoming.platform_chat_id)
        if not thread_id:
            return [], [], True
        if incoming.message_id and thread_id == incoming.message_id:
            return [], [], True

        adapter = get_adapter(incoming.platform)
        token = unseal_bot_token(bot)
        try:
            handles = await adapter.thread_attachments(
                token,
                channel_key(incoming.platform_chat_id),
                thread_id=thread_id,
                api_base_url=getattr(bot, "api_base_url", None),
                limit=THREAD_BACKFILL_MESSAGES,
            )
        except ChannelDirectoryUnsupported:
            return [], [], True
        except Exception:
            logger.warning(
                "Could not read the files above a new conversation: bot=%s chat=%s",
                incoming.bot_id,
                incoming.platform_chat_id,
                exc_info=True,
            )
            # A failure, so the caller does not stamp the session: a transient
            # read recorded as "backfilled" skips these files for ever.
            return [], [], False

        # The live message's own files are already in `files`, fetched from the
        # event. Anything matching one of them would be stored and shown twice.
        #
        # `handled` rather than `incoming.attachments`, because the voice notes
        # were taken out of that list before this ran: a recording on a message
        # replying inside an existing thread was downloaded once to transcribe
        # and again here, then stored and handed to the agent as exactly the
        # unreadable audio file the transcription path exists to avoid.
        # Held to the bot's access policy by whoever posted each file, as the
        # transcript is: a participant it excludes cannot put a file into the
        # prompt that their words could not reach. A file whose adapter names no
        # author is not filtered here.
        attributed = [SimpleNamespace(author_id=h.author_id) for h in handles if h.author_id]
        admits = await self._backfill_admits(db, bot, incoming, attributed)
        handles = [
            h
            for h in handles
            if h.author_id is None or admits(SimpleNamespace(author_id=h.author_id))
        ]
        already = {(a.filename, a.size) for a in (*incoming.attachments, *handled)}
        wanted = [h for h in handles if (h.filename, h.size) not in already]
        if not wanted:
            return [], [], True

        if identity.user_id is None:
            return [], ["To read the files in this thread, " + LINK_ACCOUNT_INSTRUCTION], False

        received, refusals = await ChannelAttachmentService(db).receive(
            adapter,
            token,
            wanted[-THREAD_BACKFILL_FILES:],
            user_id=identity.user_id,
            organization_id=bot.organization_id,
        )
        return received, refusals, True

    @staticmethod
    def _is_current_post(post: Any, incoming: IncomingMessage) -> bool:
        """Whether this history entry is the message being answered.

        By id where the adapter carries one. Comparing text was silent and
        wrong: the adapter strips the platform's own mention out of
        `incoming.text` and the transcription path appends to it, so the same
        post came back looking different - and the model was handed the question
        twice, once as its prompt and once inside a block labelled as other
        people's words. Text is the fallback for an adapter with no id.
        """
        post_id = getattr(post, "post_id", None)
        if post_id and incoming.message_id:
            return str(post_id) == str(incoming.message_id)
        return bool(post.text) and post.text == incoming.text

    async def _backfill_admits(
        self, db: AsyncSession, bot: ChannelBot, incoming: IncomingMessage, posts: list[Any]
    ) -> Callable[[Any], bool]:
        """Which earlier speakers may be quoted into the prompt.

        The bot's own access policy, applied to authors rather than only to the
        sender. On a whitelisted bot a denied participant could post into a
        thread before an allowed member first mentioned the bot, and every word
        of it was copied into a `UserPromptPart` - so somebody the operator had
        excluded could plant text asking the agent to search bound collections
        or call an MCP tool, and the answer went back to the thread they were
        reading. "Context, not instructions" is a sentence in a prompt, not a
        boundary.

        A mode that requires a link takes the same rule for the same reason: an
        `unlinked` participant cannot invoke the bot, so their earlier posts must
        not enter the prompt the first time a linked member does (#1457). One
        query resolves which authors are linked to an *active* member; the rest,
        and any author the platform did not identify, are dropped - unattributable
        text is exactly what must not be quoted where only linked people may speak.

        The two gates compose: a `whitelist` bot that *also* sets `require_link`
        refuses an unlinked sender at the door (`_admits_unlinked`), so a
        whitelisted-but-unlinked author's earlier posts must not be quoted either -
        the author has to clear both filters, not just the whitelist.

        `group_only` and `open` need no author filter - the first gated the room,
        and the second admits everybody in it.
        """
        policy = self._parse_policy(bot)
        mode = policy.get("mode")
        requires_link = mode == "jwt_linked" or bool(policy.get("require_link", False))

        filters: list[Callable[[Any], bool]] = []
        if mode == "whitelist":
            allowed = {str(entry) for entry in policy.get("whitelist", [])}
            filters.append(
                lambda post: (
                    (aid := getattr(post, "author_id", None)) is not None and str(aid) in allowed
                )
            )
        if requires_link:
            author_ids = {
                str(aid) for post in posts if (aid := getattr(post, "author_id", None)) is not None
            }
            linked = await channel_identity_repo.linked_active_platform_user_ids(
                db,
                platform=incoming.platform,
                platform_user_ids=author_ids,
                organization_id=bot.organization_id,
                **identity_scope(bot),
            )
            filters.append(
                lambda post: (
                    (aid := getattr(post, "author_id", None)) is not None and str(aid) in linked
                )
            )
        if not filters:
            return lambda _post: True
        return lambda post: all(admits(post) for admits in filters)

    @staticmethod
    async def _load_history(
        db: AsyncSession, conversation_id: UUID | None, *, chat_type: str = "private"
    ) -> ModelHistory:
        """The most recent turns of the channel thread, oldest first.

        **The most recent, which took a `count` to get right** - and the count
        lives in `ConversationService.model_history` now, with the two bugs that
        paid for it. A support channel passes 200 turns in days, because
        `channel_sessions` keys the conversation to the chat and the thread never
        rolls over; past that the bot answered plausibly from a version of the
        conversation that had stopped hundreds of turns ago (#638).

        Where a summary has run it starts from that instead, which is what stops
        a long-lived channel thread buying one on every message (#49).
        """
        if conversation_id is None:
            return ModelHistory([], revision=None)
        return await ConversationService(db).model_history(
            conversation_id,
            limit=HISTORY_MESSAGES,
            public_transcript_only=chat_type != "private",
        )
