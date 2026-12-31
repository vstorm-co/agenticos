"""Approvals and questions in a chat, as buttons (#2064, #2067, #2068).

A run started from a chat can stop for a person: a gated tool call waits for a
decision, or the agent asks an `ask_user` question. Before this, the chat was
told to go to the console. Now the chat is offered the choices where it is - a
message per approval with Approve and Reject, a message per question with its
options - and a press decides or answers, continues the run, and posts what it
said in the same chat.

**A press is a request from somebody, and is held to everything a request is.**
It names a stored prompt and a choice and nothing else, so it cannot be forged
into deciding something it was not offered for; the presser is resolved through
their linked account and acts with their own permissions - `approvals:decide` to
decide, and only the person a question was put to may answer it. An unlinked
presser is told to link, like an unlinked sender.
"""

import html
import logging
import re
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from functools import cache
from uuid import UUID

from pydantic_ai.messages import ModelMessagesTypeAdapter, ToolCallPart
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import all_capabilities
from app.agents.mcp import PLATFORM_MCP_PREFIX, tool_prefix
from app.core.background import spawn_after_commit
from app.core.config import PRODUCT_NAME
from app.core.exceptions import AppException, AuthorizationError
from app.core.permissions import AuthContext, Perm
from app.core.tool_identity import ToolIdentity
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_prompt import APPROVAL, FOLLOW_UP, QUESTION, ChannelPrompt
from app.repositories import (
    agent_run_repo,
    channel_bot_repo,
    channel_identity_repo,
    channel_prompt_repo,
    conversation_repo,
)
from app.services.agent_runner import AgentRunnerService, PausedRunState, RunSegment
from app.services.approvals import ApprovalService, may_decide
from app.services.authz import PrincipalService
from app.services.authz.types import Execution
from app.services.background_jobs import enqueue
from app.services.channel_bot import unseal_bot_token
from app.services.channels import get_adapter
from app.services.channels.base import (
    ChannelAdapter,
    ChannelChoice,
    IncomingPress,
    OutgoingMessage,
    PromptMessage,
    press_value,
    read_press,
)
from app.services.channels.feishu_cards import send_with_receipt
from app.services.channels.formatting import (
    LINK_ACCOUNT_INSTRUCTION,
    PICTURE_DELIVERY_UNCONFIRMED,
    PICTURE_DELIVERY_UNCONFIRMED_STRANGER,
    WAITS_FOR_A_PERSON,
)
from app.services.channels.handback import for_the_run, notice_key
from app.services.channels.identity_scope import identity_scope, vouch_requires_manual_link
from app.services.channels.ingress import conversation_queue, queue_message
from app.services.channels.live_reply import with_preview_links
from app.services.channels.mentions import drawn_picture
from app.services.channels.next_steps import (
    ChannelNextSteps,
    buttons_of,
    offer_after_resume,
    read_next,
)
from app.services.deployment_settings import DeploymentSettingsService
from app.services.mcp_catalog import CATALOG
from app.services.tool_visibility import shown_as
from app.services.transcript import RecordedToolCall
from app.worker.jobs import PROCESS_CHANNEL_PRESS, ChannelPress

logger = logging.getLogger(__name__)

APPROVE = "Approve"
REJECT = "Reject"
SKIP = "Skip"
DONE = "Done"
LINK_FIRST = LINK_ACCOUNT_INSTRUCTION
NOT_YOURS = "Only somebody who may approve tool calls can decide this one."
NOT_ASKED = "This question was asked of somebody else."
TYPE_IT = "Or reply here with your own answer."
NOBODY = UUID(int=0)
_SUMMARY_SHOWN = 200
"""How much of a gated call's telling argument the approval message quotes."""

_TELLING = (
    "command",
    "cmd",
    "query",
    "q",
    "url",
    "path",
    "file_path",
    "title",
    "subject",
    "name",
    "to",
    "text",
    "content",
    "message",
    "prompt",
    "task",
)
"""The arguments that say what a call is about, most telling first - the console's list."""

_DESTINATIONS = (
    "to",
    "cc",
    "bcc",
    "recipient",
    "recipients",
    "email",
    "channel",
    "channel_id",
    "chat_id",
    "owner",
    "repo",
    "repository",
    "url",
    "start_url",
    "host",
    "path",
    "file_path",
    "account",
)
"""The arguments that say where a call sends or writes - the console's list."""

_WRAPPERS = ("task", "record", "data", "draft", "payload", "values")
"""The objects a call's subject is wrapped in, whose destinations are said as well - the
console's list."""

_DESTINATION_SHOWN = 200
"""How much of one value the approval message quotes: its start and its end, since the end
of an address is where it goes."""

_TAIL_SHOWN = 79
"""How much of a cut value's end the approval message keeps."""

_PROMPT_SHOWN = 2800
"""The longest approval message, below Slack's 3,000-character section and Telegram's
4,096-character message, so the buttons always arrive."""

_WRITTEN_OUT = frozenset("`<>")
"""What could end a code span or start a chat app's link, besides invisible characters."""


async def linked_member(
    db: AsyncSession, bot: ChannelBot, platform: str, platform_user_id: str
) -> AuthContext | None:
    """A chat user, as a member acting with their own role, or `None` if unlinked."""
    identity = await channel_identity_repo.get_by_platform_user(
        db, platform, platform_user_id, **identity_scope(bot)
    )
    if (
        identity is None
        or identity.user_id is None
        or await vouch_requires_manual_link(db, bot.organization_id, identity)
    ):
        return None
    # Linked chat approval: channel execution, never the app admin bypass (F-646).
    member = await PrincipalService(db).for_member(
        organization_id=bot.organization_id, user_id=identity.user_id
    )
    if member is None:
        return None
    return replace(
        member,
        channel_identity_id=identity.id,
        execution=Execution.CHANNEL.value,
    )


@cache
def _builtin_tools() -> frozenset[str]:
    """Every tool a capability of this deployment declares, by its stable id."""
    return frozenset(tool.id for definition in all_capabilities() for tool in definition.tools)


def call_action(tool_name: str, *, product: str = PRODUCT_NAME) -> str:
    """What a gated call does, in words: "write memory", "search in Notion".

    A tool none of our capabilities declares came from an MCP server, which
    prefixes its tools with the service's key - and often repeats itself:
    Notion's search is `notion_notion-search`. The service is named once.
    """
    if tool_name not in _builtin_tools():
        service, _, action = tool_name.partition("_")
        words = [w for w in re.split(r"[-_]+", action) if w and w.lower() != service.lower()]
        if service and words:
            return f"{' '.join(words)} in {_service_name(service, product=product)}"
    return tool_name.replace("_", " ")


def _service_name(prefix: str, *, product: str) -> str:
    """A server's name as people write it: the product's own, a catalog entry's, else the prefix."""
    if prefix == PLATFORM_MCP_PREFIX:
        return product
    named = next((entry.name for entry in CATALOG if tool_prefix(entry.key) == prefix), None)
    return named or prefix.capitalize()


def _literal(text: str) -> str:
    """`text` as every chat app shows it character for character: a code span, its lines
    joined, with invisible characters and what could end the span or start a link written
    out as `\\u{XXXX}`.

    Past `_DESTINATION_SHOWN` characters the span keeps the start and the end with an
    ellipsis between, and says the rest is in the console.
    """
    shown = "".join(
        " "
        if char in "\n\r\t"
        else f"\\u{{{ord(char):04X}}}"
        if char in _WRITTEN_OUT or unicodedata.category(char) in ("Cc", "Cf")
        else char
        for char in text
    )
    if len(shown) <= _DESTINATION_SHOWN:
        return f"`{shown}`"
    head = _outside_escape(shown, _DESTINATION_SHOWN - _TAIL_SHOWN - 1, backward=True)
    tail = _outside_escape(shown, len(shown) - _TAIL_SHOWN, backward=False)
    return f"`{shown[:head]}…{shown[tail:]}` (cut, full value in the console)"


def _outside_escape(shown: str, at: int, *, backward: bool) -> int:
    """`at`, moved off any `\\u{XXXX}` it would split: before it, or past it."""
    opened = shown.rfind("\\u{", 0, at + 2)
    closed = shown.find("}", opened) if opened != -1 else -1
    if opened == -1 or closed < at:
        return at
    return opened if backward else closed + 1


def call_destinations(args: dict[str, object]) -> list[tuple[str, str]]:
    """Each argument that says where a call goes, as `(name, value)`, in a fixed order.

    Top-level arguments first, then those inside a wrapping object (`payload.to`).
    """
    scopes: list[tuple[str, dict[str, object]]] = [("", args)]
    scopes += [
        (f"{wrapper}.", nested)
        for wrapper in _WRAPPERS
        if isinstance(nested := args.get(wrapper), dict)
    ]
    found: list[tuple[str, str]] = []
    for prefix, scope in scopes:
        for key in _DESTINATIONS:
            value = scope.get(key)
            items = value if isinstance(value, list) else [value]
            shown = [
                str(item).strip()
                for item in items
                if (isinstance(item, str) and item.strip())
                or (isinstance(item, int | float) and not isinstance(item, bool))
            ]
            if len(shown) > 1:
                found.append((f"{prefix}{key} ({len(shown)} items)", ", ".join(shown)))
            elif shown:
                found.append((f"{prefix}{key}", shown[0]))
    return found


def call_summary(args: dict[str, object]) -> str | None:
    """The one argument that says what the call is about - its first line, cut short.

    The agent's own `reason` for asking is never it: that is the agent's claim, not
    what the call does.
    """
    strings = [
        (key, value)
        for key, value in args.items()
        if key != "reason" and isinstance(value, str) and value.strip()
    ]
    if not strings:
        return None
    by_key = dict(strings)
    telling = next((by_key[key] for key in _TELLING if key in by_key), strings[0][1])
    line = telling.strip().splitlines()[0].strip()
    return line if len(line) <= _SUMMARY_SHOWN else f"{line[: _SUMMARY_SHOWN - 1]}…"


def approval_text(
    tool_name: str,
    args: dict[str, object],
    account: str | None = None,
    *,
    product: str = PRODUCT_NAME,
    context: Mapping[str, str] | None = None,
) -> str:
    """The approval message: what the agent wants to do, what about and where it goes.

    The agent is the one speaking in the chat, so it asks in its own voice. Where the
    call sends or writes - a recipient, a channel, a repository, an address - is
    always said, since the subject alone does not say it; the rest of the arguments
    stay in the console. Which account it acts as is said where the call names one.
    Every value the model chose is shown as literal text, so no chat app turns it
    into a link or formatting. `context` is what the tool said about its own call: the
    file it sends and the address its settings fix, which no argument names.
    """
    if tool_name == "slack_post_message":
        body = args.get("body")
        details: list[str] = []
        if isinstance(body, dict):
            for key, label in (("channel", "To"), ("text", "Message"), ("thread_ts", "Thread")):
                value = body.get(key)
                if isinstance(value, str) and value.strip():
                    preview = value.strip()
                    if len(preview) > _SUMMARY_SHOWN:
                        preview = f"{preview[: _SUMMARY_SHOWN - 1]}…"
                    details.append(f"{label}: {html.escape(preview, quote=False)}")
        acting = f" as *{account}*" if account else ""
        about = "\n" + "\n".join(details) if details else " See the call details in the console."
        return f"I need your approval to *post a Slack message*{acting}.{about}"
    known = context or {}
    summary = known.get("file") or call_summary(args)
    about = f": {_literal(summary)}" if summary else "."
    acting = f" as {_literal(account)}" if account else ""
    asked = f"I need your approval to *{call_action(tool_name, product=product)}*{acting}{about}"
    where = [(key, value) for key, value in call_destinations(args) if value != summary]
    if destination := known.get("destination"):
        where.insert(0, ("url", destination))
    said: list[str] = []
    for key, value in where:
        part = f"{key.replace('_', ' ')} {_literal(value)}"
        if len(asked) + len(", ".join([*said, part])) + 60 > _PROMPT_SHOWN:
            break
        said.append(part)
    left = len(where) - len(said)
    if left:
        said.append(f"{left} more in the console")
    return f"{asked}\nWhere it goes: {', '.join(said)}" if said else asked


def _parked_calls(run: AgentRun) -> list[str]:
    """The `ask_user` calls a run is parked on, in the order it asked them."""
    return PausedRunState.model_validate(run.paused_state).questions


def _selected(prompt: ChannelPrompt) -> list[str]:
    """The choices a multi-select question has collected so far."""
    selected = (prompt.answer or {}).get("selected")
    return [str(label) for label in selected] if isinstance(selected, list) else []


def _sayer(
    adapter: ChannelAdapter, token: str, bot: ChannelBot, platform_chat_id: str
) -> Callable[[str], Awaitable[None]]:
    """A plain message to the chat a prompt was offered in."""

    async def say(text: str) -> None:
        await adapter.send_message(
            token,
            OutgoingMessage(
                platform_chat_id=platform_chat_id, text=text, api_base_url=bot.api_base_url
            ),
        )

    return say


def _picked_so_far(picked: list[str]) -> str:
    if not picked:
        return f"Nothing picked yet. Choose one or more, then press {DONE}."
    return f"Picked: {', '.join(picked)}. Press {DONE} when that is all."


class ChannelPrompts:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.runner = AgentRunnerService(db)

    async def offer(
        self,
        bot: ChannelBot,
        *,
        platform: str,
        platform_chat_id: str,
        run_id: UUID,
        resend: bool = False,
    ) -> bool:
        """Put what the run is waiting on in front of the chat, one message each.

        Idempotent: what the run waits on has at most one row each, so offering it
        again creates none. A row still open is sent again only with `resend`, for a
        caller that knows the first message never arrived (a platform that held it);
        otherwise it is left as it is.

        Never raises; `False` when something could not be offered. The answer the
        turn produced is already posted, and a prompt that could not be sent leaves
        the run where the console and the approvals queue still reach it.
        """
        try:
            await self._offer(
                bot,
                platform=platform,
                platform_chat_id=platform_chat_id,
                run_id=run_id,
                resend=resend,
            )
        except Exception:
            logger.exception("Could not offer run %s's prompts on %s", run_id, platform)
            return False
        return True

    async def _offer(
        self, bot: ChannelBot, *, platform: str, platform_chat_id: str, run_id: UUID, resend: bool
    ) -> None:
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=bot.organization_id)
        if run is None:
            return
        # Whose questions they are: the questions are read back for the person
        # the run asked, and the approvals for the organization. A run nobody
        # is named on has no questions anybody here can answer.
        reader = PrincipalService(self.db).for_channel_prompt_reader(
            organization_id=bot.organization_id,
            user_id=run.user_id or NOBODY,
        )
        adapter = get_adapter(platform)
        token = unseal_bot_token(bot)
        # A call is answered once all its rows are, so a second set of rows for the
        # same approval or question would leave the run waiting on answers nobody can give.
        existing = await channel_prompt_repo.for_run(self.db, run_id=run.id, bot_id=bot.id)
        approvals = {row.approval_id: row for row in existing if row.kind == APPROVAL}
        questions = {
            (row.tool_call_id, row.question_index): row for row in existing if row.kind == QUESTION
        }
        # A run acting as its agent is decided by a person at the company, in the
        # console: the customer is offered no choice and no description of the call.
        calls = [] if run.runs_as_agent else await self.runner.parked_calls(reader, run)
        # Read only when there is a call to describe: a held run asks the settings nothing.
        product = (
            await DeploymentSettingsService(self.db).app_name_or(PRODUCT_NAME)
            if calls
            else PRODUCT_NAME
        )
        for call in calls:
            prompt = approvals.get(call.id)
            if prompt is None:
                prompt = await channel_prompt_repo.create(
                    self.db,
                    organization_id=bot.organization_id,
                    bot_id=bot.id,
                    run_id=run.id,
                    platform_chat_id=platform_chat_id,
                    kind=APPROVAL,
                    approval_id=call.id,
                    choices=[APPROVE, REJECT],
                )
            elif prompt.answered_at is not None or not resend:
                continue
            await send_with_receipt(
                self.db,
                bot,
                prompt,
                adapter,
                token,
                self._message(
                    bot,
                    prompt,
                    approval_text(
                        call.tool_name,
                        call.tool_args,
                        call.account,
                        product=product,
                        context=call.context,
                    ),
                    skippable=False,
                ),
            )
        for parked in await self.runner.parked_questions(reader, run):
            offered: list[ChannelPrompt] = []
            try:
                for index, question in enumerate(parked.questions):
                    prompt = questions.get((parked.tool_call_id, index))
                    if prompt is None:
                        prompt = await channel_prompt_repo.create(
                            self.db,
                            organization_id=bot.organization_id,
                            bot_id=bot.id,
                            run_id=run.id,
                            platform_chat_id=platform_chat_id,
                            kind=QUESTION,
                            tool_call_id=parked.tool_call_id,
                            question_index=index,
                            choices=[option.label for option in question.options],
                            multi_select=question.multi_select,
                            # A question with no options can only be answered in words.
                            allow_custom=question.allow_custom or not question.options,
                        )
                    elif prompt.answered_at is not None or not resend:
                        continue
                    offered.append(prompt)
                    heading = f"*{question.header}* - " if question.header else ""
                    typed = f"\n{TYPE_IT}" if prompt.allow_custom else ""
                    await send_with_receipt(
                        self.db,
                        bot,
                        prompt,
                        adapter,
                        token,
                        self._message(
                            bot, prompt, f"{heading}{question.question}{typed}", skippable=True
                        ),
                    )
            except Exception:
                # A call is answered once all its rows are, so a row the chat never
                # saw would hold it forever. None of them stay: the console still
                # reaches the question.
                await channel_prompt_repo.delete(self.db, offered)
                raise

    @staticmethod
    def _message(
        bot: ChannelBot, prompt: ChannelPrompt, text: str, *, skippable: bool
    ) -> PromptMessage:
        styles = {APPROVE: "primary", REJECT: "danger"} if prompt.kind == APPROVAL else {}
        choices = [
            ChannelChoice(
                label=label, value=press_value(prompt.id.hex, index), style=styles.get(label)
            )
            for index, label in enumerate(prompt.choices)
        ]
        if prompt.multi_select:
            done = press_value(prompt.id.hex, len(prompt.choices))
            choices.append(ChannelChoice(label=DONE, value=done, style="primary"))
        if skippable:
            choices.append(ChannelChoice(label=SKIP, value=press_value(prompt.id.hex, None)))
        return PromptMessage(
            platform_chat_id=prompt.platform_chat_id,
            text=text,
            choices=choices,
            bot_id=str(bot.id),
            api_base_url=bot.api_base_url,
            run_id=str(prompt.run_id),  # a platform with a send window can hold the run
        )

    async def press(self, press: IncomingPress, *, in_chat_queue: bool = False) -> None:
        """Acknowledge a press, and queue the decision or answer it makes.

        Deciding or answering continues the run, so it waits in the chat's own
        queue behind a turn already running there, and a message sent while the
        run continues waits behind it instead of meeting its workspace (#3934).
        A press that arrived inside a delivery already running in that queue
        (`in_chat_queue`), such as a numbered answer typed as a message, continues
        at once: queuing it again would put it behind messages sent after it.
        A pick on a multi-select question continues nothing and is taken at once.
        """
        parsed = read_press(press.value)
        if parsed is None:
            return
        prompt_id, choice = parsed
        try:
            prompt_uuid = UUID(hex=prompt_id)
        except ValueError:
            return
        bot = await channel_bot_repo.get_for_inbound(self.db, UUID(press.bot_id))
        if bot is None or not bot.is_active:
            return
        prompt = await channel_prompt_repo.claim(self.db, prompt_uuid, bot_id=bot.id)
        # Next steps are pressed through their own value (`next_steps.py`); one
        # named here is a value nobody was offered.
        if prompt is None or prompt.kind == FOLLOW_UP:
            return
        adapter = get_adapter(press.platform)
        if not adapter.press_matches_chat(press, prompt.platform_chat_id):
            logger.warning("channel_press_from_another_chat", extra={"bot_id": str(bot.id)})
            return
        token = unseal_bot_token(bot)
        await adapter.acknowledge(token, press)
        if prompt.answered_at is not None:
            return
        say = _sayer(adapter, token, bot, prompt.platform_chat_id)
        ctx = await linked_member(self.db, bot, press.platform, press.platform_user_id)
        if ctx is None:
            await say(LINK_FIRST)
            return
        if prompt.multi_select and choice is not None and choice < len(prompt.choices):
            try:
                picked = await self._toggle(ctx, prompt, choice)
            except AppException as exc:
                await self._close_if_decided_elsewhere(ctx, prompt)
                await say(exc.message)
                return
            if adapter.buttons_outlive_a_press:
                await say(_picked_so_far(picked))
            else:
                await adapter.send_prompt(
                    token,
                    self._message(bot, prompt, _picked_so_far(picked), skippable=True),
                )
            return
        if in_chat_queue:
            await self._take_press(bot, prompt, press, choice, ctx=ctx, token=token)
            return
        await enqueue(
            self.db,
            PROCESS_CHANNEL_PRESS,
            ChannelPress(
                organization_id=bot.organization_id,
                bot_id=bot.id,
                authorization_generation=bot.authorization_generation,
                prompt_id=prompt.id,
                platform=press.platform,
                platform_user_id=press.platform_user_id,
                server_url=identity_scope(bot).get("server_url", ""),
                platform_chat_id=press.platform_chat_id,
                value=press.value,
                platform_username=press.platform_username,
                message_id=press.message_id,
                prompt_text=press.prompt_text,
                delivery_id=press.delivery_id,
                locale=press.locale,
            ),
            organization_id=bot.organization_id,
            concurrency_key=conversation_queue(bot.id, prompt.platform_chat_id),
            # One waiting press per person and prompt: pressing again while it
            # waits adds nothing, so repeated presses cannot pile up in the chat.
            dedupe_key=f"channel-press:{prompt.id}:{press.platform_user_id}",
            dedupe_active=True,
        )

    async def continue_press(self, job: ChannelPress) -> None:
        """Decide or answer what a queued press was offered for, and continue the run.

        Everything is read again: the prompt may have been answered, the presser
        unlinked or the bot reconnected while the press waited in the queue.
        """
        step = read_next(job.value) if job.platform == "feishu" else None
        parsed = step or read_press(job.value)
        if parsed is None:
            return
        _prompt_id, choice = parsed
        bot = await channel_bot_repo.get_for_inbound(self.db, job.bot_id)
        if (
            bot is None
            or not bot.is_active
            or bot.organization_id != job.organization_id
            or bot.authorization_generation != job.authorization_generation
        ):
            return
        prompt = await channel_prompt_repo.claim(self.db, job.prompt_id, bot_id=bot.id)
        if prompt is None or prompt.answered_at is not None:
            return
        press = IncomingPress(
            platform=job.platform,
            bot_id=str(job.bot_id),
            platform_user_id=job.platform_user_id,
            platform_chat_id=job.platform_chat_id,
            value=job.value,
            platform_username=job.platform_username,
            message_id=job.message_id,
            prompt_text=job.prompt_text,
            delivery_id=job.delivery_id,
            locale=job.locale,
        )
        if job.platform == "feishu":
            if bot.platform != "feishu" or not job.message_id or not job.delivery_id:
                return
            current = await channel_prompt_repo.current_card(
                self.db,
                organization_id=bot.organization_id,
                bot_id=bot.id,
                generation=bot.authorization_generation,
                message_id=job.message_id,
                lock=True,
            )
            if (
                current is None
                or current.id != prompt.id
                or current.id.hex != _prompt_id
                or current.platform_chat_id != job.platform_chat_id
                or not await channel_prompt_repo.consume_card_event(
                    self.db, prompt=current, event_id=job.delivery_id
                )
            ):
                return
            if step is not None:
                if (
                    await linked_member(self.db, bot, press.platform, press.platform_user_id)
                    is None
                ):
                    return
                incoming = await ChannelNextSteps(self.db).take(press)
                if incoming is not None:
                    await queue_message(self.db, bot, incoming)
            else:
                await self.press(press, in_chat_queue=True)
            return
        adapter = get_adapter(press.platform)
        if press.platform == "mattermost":
            # A worker's adapter has not seen this bot: settling patches the post
            # on the bot's own server, which only a prepared adapter knows.
            adapter.prepare_connection(str(bot.id), api_base_url=bot.api_base_url, app_token=None)
        token = unseal_bot_token(bot)
        ctx = await linked_member(self.db, bot, press.platform, press.platform_user_id)
        if ctx is None:
            await _sayer(adapter, token, bot, prompt.platform_chat_id)(LINK_FIRST)
            return
        await self._take_press(bot, prompt, press, choice, ctx=ctx, token=token)

    async def _take_press(
        self,
        bot: ChannelBot,
        prompt: ChannelPrompt,
        press: IncomingPress,
        choice: int | None,
        *,
        ctx: AuthContext,
        token: str,
    ) -> None:
        """Settle the prompt by the press, take its buttons off, and continue the run."""
        adapter = get_adapter(press.platform)
        try:
            segment = await self._settle(ctx, prompt, choice)
        except AppException as exc:
            await self._close_if_decided_elsewhere(ctx, prompt)
            await _sayer(adapter, token, bot, prompt.platform_chat_id)(exc.message)
            return
        await adapter.settle_prompt(token, press, self._chosen(prompt))
        if segment is not None:
            await self.deliver(
                bot,
                platform=press.platform,
                platform_chat_id=prompt.platform_chat_id,
                segment=segment,
            )

    async def reply(
        self,
        bot: ChannelBot,
        *,
        platform: str,
        platform_chat_id: str,
        platform_user_id: str,
        text: str,
        sent_at: datetime | None = None,
    ) -> bool:
        """Answer, with a message, the question this chat put to its sender.

        A question that takes an answer in the person's own words is offered with
        its buttons and a line saying they may type instead; this is the typing.
        The oldest such question for them in the chat takes the message whole.
        `False` when there is none, and the message is a turn like any other.
        A question offered after `sent_at` is not one: the message was typed before it.
        """
        ctx = await linked_member(self.db, bot, platform, platform_user_id)
        if ctx is None or ctx.user_id is None or not text.strip():
            return False
        prompt = await channel_prompt_repo.claim_typed(
            self.db,
            bot_id=bot.id,
            platform_chat_id=platform_chat_id,
            user_id=ctx.user_id,
            sent_before=sent_at,
        )
        if prompt is None:
            return False
        adapter = get_adapter(platform)
        token = unseal_bot_token(bot)

        async def say(said: str) -> None:
            await adapter.send_message(
                token,
                OutgoingMessage(
                    platform_chat_id=platform_chat_id,
                    text=said,
                    api_base_url=bot.api_base_url,
                ),
            )

        try:
            segment = await self._settle(ctx, prompt, None, typed=text.strip())
        except AppException as exc:
            await self._close_if_decided_elsewhere(ctx, prompt)
            await say(exc.message)
            return True
        if segment is None:
            # The call has more questions still open; this one is taken.
            await say(self._chosen(prompt))
            return True
        await self.deliver(
            bot, platform=platform, platform_chat_id=platform_chat_id, segment=segment
        )
        return True

    async def deliver(
        self,
        bot: ChannelBot,
        *,
        platform: str,
        platform_chat_id: str,
        segment: RunSegment,
    ) -> bool:
        """Post a continued run's answer, then what it is waiting on, then its next steps.

        The one order every continuation uses, whoever continued the run: a press
        in the chat, or a decision made somewhere else.
        """
        delivered = await self._send_segment(bot, platform, platform_chat_id, segment)
        await self.offer(
            bot, platform=platform, platform_chat_id=platform_chat_id, run_id=segment.run.id
        )
        self._follow_ups(bot, segment, platform_chat_id)
        return delivered

    async def _send_segment(
        self,
        bot: ChannelBot,
        platform: str,
        platform_chat_id: str,
        segment: RunSegment,
    ) -> bool:
        """A resumed answer carries its new picture just like the initial turn."""
        notices: list[str] = []
        picture = await drawn_picture(
            segment.tool_calls,
            organization_id=bot.organization_id,
            conversation_id=segment.run.conversation_id,
            notices=notices,
            generated_files=segment.generated_files,
            stranger=segment.run.runs_as_agent,
        )
        adapter = get_adapter(platform)
        token = unseal_bot_token(bot)
        # The console's stop sentence is not an answer: a platform that must hold it
        # holds the sentence, not the run's previous answer.
        is_stop_notice = (
            segment.run.status == RunStatus.CANCELLED.value and picture is None and not notices
        )
        said = for_the_run(segment.run, segment.output)
        message = OutgoingMessage(
            platform_chat_id=platform_chat_id,
            text="\n\n".join(
                [
                    await with_preview_links(
                        said or self._empty_segment(segment.run),
                        segment.run.id,
                        segment.tool_calls,
                    ),
                    *notices,
                ]
            ),
            image_png=picture,
            attachments=list(segment.outbound),
            api_base_url=bot.api_base_url,
            run_id=str(segment.run.id),  # kept by the `replace` below
            notice=notice_key(said) if is_stop_notice else None,
            reply_to_message_id=None
            if segment.channel_destination is None
            else segment.channel_destination.message_id,
        )
        try:
            native_id = await adapter.send_message(token, message)
        except Exception:
            # A Feishu card and its attachments are separate sends. Even when
            # the image failed, the text and other files may already be visible.
            if picture is None or platform == "feishu":
                raise
            logger.exception("Could not confirm resumed channel picture delivery: bot=%s", bot.id)
            await adapter.send_message(
                token,
                replace(
                    message,
                    text=(
                        PICTURE_DELIVERY_UNCONFIRMED_STRANGER
                        if segment.run.runs_as_agent
                        else PICTURE_DELIVERY_UNCONFIRMED
                    ),
                    image_png=None,
                ),
            )

        else:
            if isinstance(native_id, str):
                await conversation_repo.bind_channel_source(
                    self.db, run_id=segment.run.id, role="assistant", source_id=native_id
                )
            return True
        return False

    @staticmethod
    def _empty_segment(run: AgentRun) -> str:
        """What a continuation with no words says: a customer's run that parked again says who decides."""
        if run.runs_as_agent and run.status == RunStatus.AWAITING_APPROVAL.value:
            return WAITS_FOR_A_PERSON
        return "Done."

    def _follow_ups(self, bot: ChannelBot, segment: RunSegment, platform_chat_id: str) -> None:
        run = segment.run
        if (
            run.status != RunStatus.COMPLETED.value
            or run.channel_identity_id is None
            or run.runs_as_agent
        ):
            return
        spawn_after_commit(
            self.db,
            offer_after_resume(
                bot.organization_id,
                run.id,
                bot.id,
                platform_chat_id,
                buttons=buttons_of(segment.tool_calls),
            ),
            name=f"channel-next-steps:{run.id}",
        )

    async def _settle(
        self,
        ctx: AuthContext,
        prompt: ChannelPrompt,
        choice: int | None,
        *,
        typed: str | None = None,
    ) -> RunSegment | None:
        """Record the press and continue the run - or neither, when the run refuses.

        The decision (or answer) and the prompt's answered mark are written before
        the run is resumed. A resume refused before it starts - a model profile or
        a key gone missing meanwhile - would otherwise commit them anyway, leave
        the run parked and every later press ignored, with no way to
        try again. A savepoint takes them back. Once the resume has committed its
        own work the savepoint is gone with it, and what it wrote stands.
        """
        # The run's row, held for the rest of the transaction: two presses on two
        # questions (or two approvals) of one run each lock only their own prompt,
        # and both could read the other as unanswered and neither continue the
        # run. Held, the second waits and then sees the first's answer.
        parked = await agent_run_repo.claim_parked_run(
            self.db, prompt.run_id, organization_id=ctx.organization_id
        )
        previous_calls = self.inherited_calls(parked)
        savepoint = await self.db.begin_nested()
        try:
            segment = await (
                self._decide(ctx, prompt, choice)
                if prompt.kind == APPROVAL
                else self._answer(ctx, prompt, choice, typed)
            )
        except AppException:
            if savepoint.is_active:
                await savepoint.rollback()
            raise
        if savepoint.is_active:
            await savepoint.commit()
        if segment is not None:
            segment = self.with_inherited(segment, previous_calls)
        return segment

    async def _close_if_decided_elsewhere(self, ctx: AuthContext, prompt: ChannelPrompt) -> None:
        """Mark the prompt answered when its request was settled outside this press.

        `settle_open` skips a row a press holds, so a console decision that lands
        meanwhile leaves this one open for ever. The approval's or the run's own
        state says whether that happened; a refusal for any other reason (not
        yours, link first) finds both still waiting and leaves the buttons alone.
        """
        if prompt.kind == APPROVAL:
            if prompt.approval_id is None:  # pragma: no cover - the table's check constraint
                return
            approval = await agent_run_repo.get_approval(
                self.db, prompt.approval_id, organization_id=ctx.organization_id
            )
            if approval is None or approval.status == ApprovalStatus.PENDING.value:
                return
            by = "decided"
        else:
            run = await agent_run_repo.get_run(
                self.db, prompt.run_id, organization_id=ctx.organization_id
            )
            if run is None or run.status == RunStatus.AWAITING_ANSWER.value:
                return
            by = "answered"
        await channel_prompt_repo.answer(self.db, prompt=prompt, value={"settled": by})

    @staticmethod
    def inherited_calls(run: AgentRun | None) -> list[RecordedToolCall]:
        """The calls a parked run is waiting on, named from its paused transcript.

        Each keeps how its author hid it; one a person was asked about shows redacted.
        """
        if run is None or run.paused_state is None:
            return []
        state = PausedRunState.model_validate(run.paused_state)
        pending_ids = set(state.tool_call_ids.values()) | set(state.questions)
        return [
            RecordedToolCall(
                tool_call_id=part.tool_call_id,
                tool_name=part.tool_name,
                tool_id=state.tool_identities.get(part.tool_call_id, ToolIdentity()).tool_id,
                presentation_kind=state.tool_identities.get(
                    part.tool_call_id, ToolIdentity()
                ).presentation_kind,
                args=part.args_as_dict(raise_if_invalid=False),
                ui_visibility=shown_as(
                    state.tool_identities.get(part.tool_call_id, ToolIdentity()).ui_visibility,
                    deferred=True,
                ),
            )
            for message in ModelMessagesTypeAdapter.validate_python(state.messages)
            for part in message.parts
            if isinstance(part, ToolCallPart) and part.tool_call_id in pending_ids
        ]

    @staticmethod
    def with_inherited(segment: RunSegment, inherited: Sequence[RecordedToolCall]) -> RunSegment:
        """Put the return of each call the run inherited ahead of what it did next.

        A return from an approved call has no new ToolCallPart: its trusted name
        comes from the paused transcript, not from the result body.
        """
        completed = [
            replace(call, result=segment.settled[call.tool_call_id])
            for call in inherited
            if call.tool_call_id in segment.settled
        ]
        if completed:
            return replace(segment, tool_calls=[*completed, *segment.tool_calls])
        return segment

    async def _decide(
        self, ctx: AuthContext, prompt: ChannelPrompt, choice: int | None
    ) -> RunSegment | None:
        """Record the decision; continue the run once nothing else is pending."""
        if prompt.approval_id is None:  # pragma: no cover - the table's check constraint
            return None
        if not await self._may_decide(ctx, prompt.approval_id, prompt.run_id):
            raise AuthorizationError(message=NOT_YOURS)
        approved = choice == 0
        await ApprovalService(self.db).decide(ctx, prompt.approval_id, approved=approved)
        await channel_prompt_repo.answer(self.db, prompt=prompt, value={"approved": approved})
        approvals = await agent_run_repo.list_approvals_for_run(
            self.db, run_id=prompt.run_id, organization_id=ctx.organization_id
        )
        if any(approval.status == ApprovalStatus.PENDING.value for approval in approvals):
            return None
        return await self.runner.resume(ctx, prompt.run_id)

    async def _may_decide(self, ctx: AuthContext, approval_id: UUID, run_id: UUID) -> bool:
        """`approvals:decide`, or the run's own person pressing on a call theirs to answer."""
        if PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE):
            return True
        approval = await agent_run_repo.get_approval(
            self.db, approval_id, organization_id=ctx.organization_id
        )
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        return (
            approval is not None
            and run is not None
            and may_decide(
                ctx,
                always_asks=approval.always_asks,
                platform_call=approval.platform_call,
                person_may_answer=approval.person_may_answer,
                person_id=run.user_id,
            )
        )

    async def _answer(
        self, ctx: AuthContext, prompt: ChannelPrompt, choice: int | None, typed: str | None
    ) -> RunSegment | None:
        """Record the pick, or the typed answer; answer the call once every one of its questions is.

        Raises:
            AuthorizationError: The presser is not the person the run asked -
                refused before anything is written, so a colleague's press in a
                shared channel leaves the question for its person.
        """
        await self._require_asked(ctx, prompt)
        if prompt.tool_call_id is None:  # pragma: no cover - the table's check constraint
            return None
        so_far = _selected(prompt)
        if typed is not None:
            picked: dict[str, object] = {"answer": typed}
        elif prompt.multi_select and choice == len(prompt.choices):
            picked = {"selected": so_far} if so_far else {"skipped": True}
        elif choice is not None and choice < len(prompt.choices):
            picked = {"selected": [prompt.choices[choice]]}
        else:
            picked = {"skipped": True}
        await channel_prompt_repo.answer(self.db, prompt=prompt, value=picked)
        # Every call the run is parked on, not only this one's: a turn can ask
        # through several `ask_user` calls, and one left out is answered as
        # declined - the run went on before the person reached the others.
        run = await agent_run_repo.get_run(
            self.db, prompt.run_id, organization_id=ctx.organization_id
        )
        parked = [] if run is None or run.paused_state is None else _parked_calls(run)
        responses: dict[str, list[object]] = {}
        for tool_call_id in parked:
            asked = await channel_prompt_repo.for_call(
                self.db, run_id=prompt.run_id, tool_call_id=tool_call_id
            )
            if any(row.answer is None for row in asked):
                return None
            if asked:
                responses[tool_call_id] = [row.answer or {} for row in asked]
        return await self.runner.answer(ctx, prompt.run_id, responses)

    async def _require_asked(self, ctx: AuthContext, prompt: ChannelPrompt) -> None:
        """Refuse anybody but the person the run asked, before anything is written."""
        run = await agent_run_repo.get_run(
            self.db, prompt.run_id, organization_id=ctx.organization_id
        )
        if run is None or run.user_id != ctx.user_id:
            raise AuthorizationError(message=NOT_ASKED)

    async def _toggle(self, ctx: AuthContext, prompt: ChannelPrompt, choice: int) -> list[str]:
        """Add or remove one choice of a multi-select question; it stays open."""
        await self._require_asked(ctx, prompt)
        label = prompt.choices[choice]
        so_far = _selected(prompt)
        picked = [c for c in so_far if c != label] if label in so_far else [*so_far, label]
        await channel_prompt_repo.pick(self.db, prompt=prompt, selected=picked)
        return picked

    @staticmethod
    def _chosen(prompt: ChannelPrompt) -> str:
        """What the pressed message reads once its buttons are gone."""
        answer = prompt.answer or {}
        if prompt.kind == APPROVAL:
            return "Approved." if answer.get("approved") else "Rejected."
        typed = answer.get("answer")
        if isinstance(typed, str) and typed:
            return f"Answered: {typed}"
        selected = answer.get("selected")
        if not isinstance(selected, list) or not selected:
            return "Skipped."
        return f"Answered: {', '.join(str(label) for label in selected)}"
