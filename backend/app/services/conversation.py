"""Conversations, their messages and the tool calls inside them.

Everything here is tenant-scoped through one door: `get_conversation` takes the
active organization and every other method routes through it. A repository
function that reads a conversation without a tenant exists (`get_conversation_by_id`,
which says so in its own docstring) and must not be called from anywhere a
member's request reaches.
"""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from itertools import groupby
from typing import Any, Literal
from uuid import UUID

from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from pydantic import JsonValue, TypeAdapter, ValidationError
from pydantic_ai.messages import (
    CapabilityLoadDeltaPart,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ToolAvailabilityDeltaPart,
)
from pydantic_ai_harness.media import externalize_media, restore_media
from sqlalchemy import inspect
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.ask_user import native_question_exchanges, parked_status, replayed_exchange
from app.agents.capabilities.guardrails import GuardrailBlocked
from app.agents.capabilities.media import prefix_for, restore_stored_media
from app.agents.capabilities.media._store import (
    BoundedOrganizationMediaStore,
    MalformedMediaMarkerError,
    MediaReadLimitError,
)
from app.agents.ephemeral_media import dump_messages
from app.agents.failures import REAPED_ERROR, still_waiting_reason, stored_failure_summary
from app.agents.model_context import ModelContextCheck
from app.agents.steering import STEER_PREFIX, from_the_room
from app.agents.untrusted_text import as_data
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import BadRequestError, ConcurrentChangeError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.db.locks import LOCK_NOT_AVAILABLE, lock_wait_within
from app.db.models.agent_run import RunStatus
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message, ScriptCalls, ToolCall
from app.db.models.user import User
from app.db.session import get_db_context
from app.db.updates import writable
from app.repositories import (
    agent_repo,
    agent_run_repo,
    agent_trigger_repo,
    chat_file_repo,
    conversation_member_repo,
    conversation_repo,
    conversation_share_repo,
    member_repo,
    message_rating_repo,
    personal_data_repo,
    project_repo,
    room_repo,
    user_repo,
)
from app.repositories import organization as organization_repo
from app.schemas.conversation import (
    QUOTED_EXCERPT_MAX_CHARS,
    ChatPerson,
    ChatReader,
    ConversationAgent,
    ConversationCost,
    ConversationCreate,
    ConversationForkOrigin,
    ConversationReadWithMessages,
    ConversationUpdate,
    HistoryCheckpoint,
    HistoryCheckpointFrontier,
    HistoryProvenance,
    HistorySource,
    MessageAuthor,
    MessageCreate,
    MessageRead,
    MessageReplyRef,
    SteerSender,
    ToolCallComplete,
    ToolCallCreate,
    ToolCallRead,
    UnreadChats,
    WaitingChatQuestion,
    WaitingChatQuestionList,
    WorkStatusFilter,
)
from app.schemas.conversation_share import AdminConversationList, AdminConversationRead
from app.services import chat_room, live_turn
from app.services.access import AGENT, PROJECT, accessible_ids, resolve_access, visible_resource_ids
from app.services.authz import PrincipalService
from app.services.channels import membership as channel_membership
from app.services.file_limits import check_chat_files
from app.services.file_storage import delete_files_best_effort, delete_prefix_best_effort
from app.services.generated_media import GeneratedMediaService
from app.services.message_history import (
    REFUSED_TURN,
    HistoryMessage,
    ModelHistory,
    bounded_model_history,
    bounded_stored_history,
    build_message_history,
    without_standing_instructions,
    without_stored_standing_instructions,
)
from app.services.reaction_groups import reactions_by_message
from app.services.room import quoted_reply, thread_root
from app.services.tool_visibility import view_tool_calls

logger = logging.getLogger(__name__)

API_HISTORY_MESSAGES = 200
"""How much of a conversation an API run sends the model: what a channel thread
sends, with the same summary taking over beyond it."""


# Fields whose change files a chat rather than happening in it: writing only these
# leaves the chat's last activity, and so its place in the list, where it was.
_NOT_ACTIVITY = frozenset({"work_status"})

_UNFINISHED_RUN = frozenset(
    {RunStatus.RUNNING, RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER}
)
"""Run states a history cannot be forked in: still writing, or parked on a person."""


def _api_title(prompt: str) -> str:
    """A conversation opened over the API is named for what it was first asked."""
    first = " ".join(prompt.split())
    return first if len(first) <= 80 else f"{first[:79]}…"


def _file_uuids(file_ids: Sequence[str]) -> tuple[list[UUID], list[str]]:
    """Parse client-sent file ids, naming the ones that are not UUIDs at all.

    `str()` first, because the socket payload is untyped JSON: a number or a
    null in the list must land in `malformed`, not raise a `TypeError` past
    the refusal written for it.
    """
    ids: list[UUID] = []
    malformed: list[str] = []
    for fid in file_ids:
        try:
            ids.append(UUID(str(fid)))
        except ValueError:
            malformed.append(str(fid))
    return ids, malformed


def _replays_content(texts: Sequence[str], content: str) -> bool:
    """Match a final response (possibly several parts) or an unfinished turn.

    Content is stripped by MessageCreate; streamed parts retain whitespace.
    Compare only at part boundaries so a new answer that is merely a substring
    of an earlier part is still replayed.
    """
    expected = content.strip()
    joined = "".join(texts).rstrip()
    if not joined.endswith(expected):
        return False
    start = len(joined) - len(expected)
    # A suffix may start with whitespace, but must start at a part boundary.
    earliest = len(joined[:start].rstrip())
    offset = 0
    for text in texts:
        if earliest <= offset <= start:
            return True
        offset += len(text)
    return False


def _preserve_blank_text(ordered: list[HistoryMessage]) -> list[HistoryMessage]:
    """Attach blank fragments to neighboring text without crossing human turns.

    A blank model response is rejected by some providers. Buffer its fragments
    and join once so highly fragmented stored timelines remain linear to replay.
    """
    result: list[HistoryMessage] = []
    blanks: list[str] = []
    for entry in ordered:
        if entry["role"] == "assistant" and not entry["content"].strip():
            blanks.append(entry["content"])
            continue
        if blanks:
            if entry["role"] == "assistant":
                entry["content"] = "".join(blanks) + entry["content"]
            elif result and result[-1]["role"] == "assistant":
                result[-1]["content"] += "".join(blanks)
            blanks.clear()
        result.append(entry)
    if blanks and result and result[-1]["role"] == "assistant":
        result[-1]["content"] += "".join(blanks)
    return result


def _anchor_replayed_answer(ordered: list[HistoryMessage], used: int | None) -> None:
    """Keep usage on the response that survives adjacent-response normalization."""
    anchor: HistoryMessage | None = None
    for entry in reversed(ordered):
        if entry["role"] != "assistant":
            if anchor is not None:
                break
            continue
        if entry["content"].strip():
            entry.pop("context_used_tokens", None)
            anchor = entry
    if anchor is not None:
        anchor["context_used_tokens"] = used


_HISTORY_TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,100}")
_HISTORY_TOOL_STATUSES = frozenset(
    {
        "pending",
        "running",
        "completed",
        "failed",
        "cancelled",
        "awaiting_approval",
        "awaiting_answer",
    }
)


def _answered_questions(row: Message) -> dict[str, list[str]]:
    """The person's answers to this turn's native questions, by tool call id (#3694).

    Replayed as the person's own words, like a legacy `ask_user` part: they are
    what a human typed or picked, visible on the card to everyone in the chat.
    Without them the next turn asked the same questionnaire again.
    """
    if row.role != "assistant" or row.guardrail_refused or not row.tool_calls:
        return {}
    answered: dict[str, list[str]] = {}
    for call in sorted(row.tool_calls, key=lambda call: (call.started_at, call.tool_call_id)):
        exchanges = native_question_exchanges(call)
        if exchanges:
            answered[call.tool_call_id] = [replayed_exchange(exchange) for exchange in exchanges]
    return answered


def _tool_history_note(
    row: Message, replayed: Collection[str] = (), *, include_details: bool = False
) -> str:
    """Record tool calls from the transcript.

    `replayed` names calls whose human exchange the history already carries.
    """
    if row.role != "assistant" or row.guardrail_refused or not row.tool_calls:
        return ""
    parts = row.parts or []
    positions = {
        call_id: position
        for position, part in enumerate(parts)
        if part.get("type") == "tool" and isinstance(call_id := part.get("tool_call_id"), str)
    }
    ordered = sorted(
        row.tool_calls,
        key=lambda call: (
            positions.get(call.tool_call_id, len(parts)),
            call.started_at,
            call.tool_call_id,
        ),
    )
    visible = [
        call
        for call in ordered
        if _HISTORY_TOOL_NAME.fullmatch(call.tool_name) and call.tool_call_id not in replayed
    ]
    if include_details and visible:
        records = [
            {
                "tool": call.tool_name,
                "status": call.status,
                "arguments": call.args,
                "result": call.result,
            }
            for call in visible
        ]
        return f"Recorded tool calls from the conversation transcript:\n{json.dumps(records, ensure_ascii=False)}"
    calls = (
        (call.tool_name, call.status if call.status in _HISTORY_TOOL_STATUSES else "unknown")
        for call in visible
    )
    runs = []
    for (name, status), group in groupby(calls):
        count = sum(1 for _ in group)
        runs.append(f"{name} ({count} calls, {status})" if count > 1 else f"{name} ({status})")
    if not runs:
        return ""
    listing = ", ".join(runs)
    return (
        f"[Recorded tool calls: {listing}. Arguments and results are not included in this history.]"
    )


def _steer_said(part: Mapping[str, object], text: str) -> str:
    """What a person added mid-turn, as the model read it when it arrived."""
    name = part.get("author_name")
    return f"{STEER_PREFIX}\n\n{from_the_room(name, text) if isinstance(name, str) else text}"


def _human_inputs(row: Message) -> list[str]:
    """What the person said inside an assistant turn - steers and answers - in order."""
    if row.guardrail_refused:
        return []
    answered = _answered_questions(row)
    said: list[str] = []
    for part in row.parts or []:
        kind = part.get("type")
        if kind == "steer" and isinstance(text := part.get("text"), str):
            said.append(_steer_said(part, text))
        elif (
            kind == "ask_user"
            and isinstance(question := part.get("question"), str)
            and isinstance(answer := part.get("answer"), str)
            and answer.strip()
        ):
            said.append(f"Question: {question}\nAnswer: {answer}")
        elif (
            kind == "tool"
            and isinstance(call_id := part.get("tool_call_id"), str)
            and call_id in answered
        ):
            said.extend(answered.pop(call_id))
    said.extend(text for lines in answered.values() for text in lines)
    return said


def _is_setup_reply(row: Message) -> bool:
    """Whether the platform wrote this row because the agent had no model yet.

    No model said it, and the question it answered is asked again once there is
    one, so replaying it would open the thread with words the agent never spoke.
    """
    return row.role == "assistant" and any(
        part.get("type") == "model_setup" for part in row.parts or []
    )


def _as_history(
    rows: Sequence[Message],
    exclude_message_id: UUID | None,
    spoken: dict[UUID, str] | None = None,
    voices: dict[UUID, str] | None = None,
    late: dict[UUID, str] | None = None,
    *,
    include_tool_details: bool = False,
) -> list[HistoryMessage]:
    """Transcript rows as the replayer wants them, minus the turn being answered.

    A prompt that carried files is replayed with what they added for the model,
    so a follow-up about the file reaches a model that knows it is there. A
    person's turn reads as `spoken` says where it says anything - who said it
    and what it answers - see `ConversationService._spoken`. A prompt of a turn
    a guardrail stopped reads as `REFUSED_TURN`, with nothing its files added
    (#2578). Another agent's answer reads as `voices` gives it - see
    `ConversationService._voices`. A prompt whose
    files a parser read after its turn carries that text too, as `late` gives it -
    see `ConversationService._read_since`.
    """
    spoken = spoken or {}
    voices = voices or {}
    late = late or {}
    history: list[HistoryMessage] = []
    for row in rows:
        if row.id == exclude_message_id or _is_setup_reply(row):
            continue
        if (voice := voices.get(row.id)) is not None:
            # What the person told that agent stays attributed to the person.
            history.extend({"role": "user", "content": text} for text in _human_inputs(row))
            history.append({"role": "user", "content": voice})
            continue
        # Rebuild the assistant's spoken sequence around human answers, instead
        # of moving every answer before the text that originally asked for it.
        ordered: list[HistoryMessage] = []
        texts: list[str] = []
        answered = _answered_questions(row)
        replayed = set(answered)
        if not row.guardrail_refused:
            for part in row.parts or []:
                kind = part.get("type")
                if (
                    row.role == "assistant"
                    and kind == "text"
                    and isinstance(text := part.get("text"), str)
                ):
                    texts.append(text)
                    ordered.append({"role": "assistant", "content": text})
                elif kind == "steer" and isinstance(text := part.get("text"), str):
                    ordered.append({"role": "user", "content": _steer_said(part, text)})
                elif (
                    row.role == "assistant"
                    and kind == "ask_user"
                    and isinstance(question := part.get("question"), str)
                    and isinstance(answer := part.get("answer"), str)
                    and answer.strip()
                ):
                    ordered.append(
                        {"role": "user", "content": f"Question: {question}\nAnswer: {answer}"}
                    )
                elif (
                    kind == "tool"
                    and isinstance(call_id := part.get("tool_call_id"), str)
                    and call_id in answered
                ):
                    ordered.extend(
                        {"role": "user", "content": text} for text in answered.pop(call_id)
                    )
        ordered = _preserve_blank_text(ordered)
        evidence = _tool_history_note(row, replayed, include_details=include_tool_details)
        # A row with no timeline - written by a channel or the API - puts its
        # answers after what the agent said, which is where it asked them.
        unplaced: list[HistoryMessage] = [
            {"role": "user", "content": text} for lines in answered.values() for text in lines
        ]
        if _replays_content(texts, row.content):
            _anchor_replayed_answer(ordered, row.context_used_tokens)
            ordered.extend(unplaced)
            if evidence:
                ordered.append({"role": "assistant", "content": evidence})
            history.extend(ordered)
            continue
        ordered.append(
            {
                "role": row.role,
                "content": (
                    REFUSED_TURN
                    if row.role == "user" and row.guardrail_refused
                    else spoken.get(
                        row.id, row.model_content if row.model_content is not None else row.content
                    )
                    + ((row.attachment_context or "") if row.model_content is None else "")
                    + late.get(row.id, "")
                ),
                # The size of the request this answer came out of: the anchor the
                # compaction estimator measures against, in place of counting
                # characters - see `agent.build_message_history`.
                "context_used_tokens": row.context_used_tokens,
                **(
                    {"channel_identity_id": row.channel_identity_id}
                    if row.channel_identity_id is not None
                    else {}
                ),
            }
        )
        _anchor_replayed_answer(ordered, row.context_used_tokens)
        ordered.extend(unplaced)
        if evidence:
            ordered.append({"role": "assistant", "content": evidence})
        history.extend(ordered)
    return history


async def check_history_snapshot(
    db: AsyncSession, conversation_id: UUID | None, history: ModelHistory
) -> None:
    """Refuse a superseded snapshot before replaying tools or calling a model."""
    if conversation_id is None:
        current_history = history.revision is None
    else:
        revision = await conversation_repo.get_guardrail_revision(db, conversation_id)
        expected = history.revision if history.revision is not None else 0
        current_history = revision is not None and revision == expected
    if not current_history:
        raise GuardrailBlocked(
            edge="input",
            message="This run's conversation history is no longer valid. Start a new turn.",
        )


def model_context_check(
    conversation_id: UUID | None,
    history: Sequence[ModelMessage] | None,
    source_check: Callable[[AsyncSession], Awaitable[None]] | None = None,
) -> ModelContextCheck | None:
    """Check trusted context in a fresh transaction before each provider request."""
    snapshot = history if isinstance(history, ModelHistory) else None
    if snapshot is None and source_check is None:
        return None

    async def check() -> None:
        async with get_db_context() as db:
            if snapshot is not None:
                await check_history_snapshot(db, conversation_id, snapshot)
            if source_check is not None:
                await source_check(db)

    return check


MAX_FORK_MESSAGES = 2_000
MAX_FORK_TOOL_CALLS = 10_000
MAX_FORK_BYTES = 20 * 1024 * 1024
FORK_ROW_RESERVATION_BYTES = 1024
FORK_CONVERSATION_RESERVATION_BYTES = 4096
MAX_MEMBER_FORK_BYTES = 100 * 1024 * 1024
MAX_ORGANIZATION_FORK_BYTES = 1024 * 1024 * 1024
MAX_FORK_MEDIA_READS = 100
FORK_MEDIA_TIMEOUT = 10
_STORED_MESSAGES = TypeAdapter(list[dict[str, JsonValue]])
# The stored marker format `pydantic_ai_harness.media.externalize_media` writes.
# Spelled out here because these keys are data at rest, not the library's API.
_MEDIA_MARKER = "__harness_external_media__"
_TEXT_MARKER = "__harness_external_text__"
_MEDIA_REFERENCE = "__harness_external_uri__"
_LITERAL_PAYLOAD = "__harness_external_literal__"
_MARKER_FORMAT = "__harness_external_marker_format__"
_LITERAL_FORMAT_PREFIX = "literal-v"
_TEXT_CONTENT_KINDS = ("text-content", "structured-content")


def _is_restorable_media_marker(node: dict[str, object]) -> bool:
    if node[_MEDIA_MARKER] is not True:
        return False
    # Markers older than `_MEDIA_REFERENCE` hold the blob reference in `uri`.
    reference = node[_MEDIA_REFERENCE] if _MEDIA_REFERENCE in node else node.get("uri")
    if not isinstance(reference, str):
        return False
    if node.get("kind") == "binary":
        return "data" not in node
    has_text_discriminator = (
        isinstance(node.get("part_kind"), str) or node.get("kind") in _TEXT_CONTENT_KINDS
    )
    return node.get(_TEXT_MARKER) is True and has_text_discriminator and "content" not in node


def _require_restorable_media_markers(node: object) -> None:
    """Refuse a history carrying a media marker `restore_media` would not re-inline.

    Since Harness 0.77, `restore_media` reads a dict as a marker only when it has
    a marker's shape and passes anything else through as caller data, so a
    damaged marker no longer raises. A fork must not copy an unresolved
    reference into a conversation that looks complete, so the shape is checked
    here instead of relying on the library to refuse it. Caller data the writer
    escaped into a literal wrapper may carry the marker key; only what is nested
    inside it is checked.

    Raises:
        MalformedMediaMarkerError: a dict carries the marker key but is not a
            marker the library restores. The message names no stored content.
    """
    if isinstance(node, list):
        for item in node:
            _require_restorable_media_markers(item)
        return
    if not isinstance(node, dict):
        return
    payload = node.get(_LITERAL_PAYLOAD)
    stamp = node.get(_MARKER_FORMAT)
    if (
        node.keys() == {_LITERAL_PAYLOAD, _MARKER_FORMAT}
        and isinstance(payload, dict)
        and isinstance(stamp, str)
        and stamp.startswith(_LITERAL_FORMAT_PREFIX)
    ):
        _require_restorable_media_markers(list(payload.values()))
        return
    if _MEDIA_MARKER in node and not _is_restorable_media_marker(node):
        raise MalformedMediaMarkerError("Media marker cannot be restored")
    _require_restorable_media_markers(list(node.values()))


class ConversationService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def model_history(
        self,
        conversation_id: UUID,
        *,
        limit: int,
        exclude_message_id: UUID | None = None,
        public_transcript_only: bool = False,
        answering_agent_id: UUID | None = None,
        include_transcript_tools: bool = False,
        thread_root_id: UUID | None = None,
    ) -> ModelHistory:
        """The thread as the model should read it, summary included.

        A completed turn's structured checkpoint is followed by transcript rows
        written since its frontier. Older conversations without a checkpoint
        still use the recent transcript window. Rooms, project chats and current
        or former edit-shared chats replay the visible transcript because a
        checkpoint may contain data outside the transcript. Console chat can
        also replay the tool calls and results already displayed in that transcript.
        Both paths retain the refusal fence; private checkpoints have a hard
        message and byte ceiling.

        `exclude_message_id` is the turn being answered. The prompt is written
        before the run so a refusal cannot lose it, so it is a row by the time
        this reads - and left in, the model is asked the same question twice.

        `answering_agent_id` is the agent about to answer. In a chat several
        agents take part in, what the others said reads as theirs, by name, rather
        than as this agent's own earlier answers - see `_voices`.

        `thread_root_id` is the first message of the room's thread the turn is
        asked in. A turn starts from one line: the room's own messages, or a
        thread and the room before it (#3902); the rest is a `read_room` away.
        Ignored outside a room.
        """
        conversation = await conversation_repo.get_conversation_by_id(
            self.db, conversation_id, include_summary=True, fresh=True
        )
        revision = None if conversation is None else conversation.guardrail_revision
        summary = None if conversation is None else conversation.summary_messages
        if (
            conversation is None
            or summary is None
            or isinstance(summary, list)
            or conversation.summary_ordinal is None
            or public_transcript_only
            or await self._has_shared_history(conversation)
        ):
            return await self._from_transcript(
                conversation_id,
                limit,
                exclude_message_id,
                conversation,
                answering_agent_id,
                include_tools=include_transcript_tools and not public_transcript_only,
                thread_root_id=thread_root_id,
            )
        try:
            checkpoint = HistoryCheckpoint.model_validate(summary)
            summary = checkpoint.messages
            since = await conversation_repo.get_messages_after(
                self.db, conversation_id, ordinal=conversation.summary_ordinal, limit=limit
            )
            spoken = await self._spoken(since, conversation)
            voices = await self._voices(since, conversation, answering_agent_id)
            late = await self._read_since(since)
            tail = await self._restore_capability_loads(
                build_message_history(_as_history(since, exclude_message_id, spoken, voices, late)),
                [row for row in since if row.id not in voices],
                exclude_message_id,
            )
            # Bound stored references, not their expanded bytes. Restoring a valid
            # multi-megabyte image before this storage limit would drop its exchange.
            summary = bounded_stored_history(
                without_stored_standing_instructions([*summary, *dump_messages(tail)])
            )
            if conversation.organization_id is not None:
                summary = await restore_stored_media(
                    summary,
                    organization_id=conversation.organization_id,
                    conversation_id=conversation_id,
                )
            replayed = without_standing_instructions(
                ModelMessagesTypeAdapter.validate_python(summary)
            )
        except ValidationError:
            # A shape `pydantic-ai` no longer reads. The blob is written by the
            # library and read back turns later, so a version this deployment
            # upgraded through is exactly where the two disagree - and raising
            # here would make the thread unanswerable for ever rather than for
            # one turn, on every message anybody sent it. The transcript is
            # still whole; the cost is one summary, bought again.
            logger.exception(
                "conversation_summary_unreadable", extra={"conversation_id": str(conversation_id)}
            )
            return await self._from_transcript(
                conversation_id,
                limit,
                exclude_message_id,
                conversation,
                answering_agent_id,
                include_tools=include_transcript_tools,
            )
        return ModelHistory(
            replayed,
            revision=revision,
            provenance=checkpoint.provenance,
            source=HistorySource(
                conversation_id=conversation_id,
                limit=limit,
                exclude_message_id=exclude_message_id,
                answering_agent_id=answering_agent_id,
            ),
            frontier=HistoryCheckpointFrontier(
                summary_ordinal=conversation.summary_ordinal,
                message_ordinal=max(
                    (row.ordinal for row in since), default=conversation.summary_ordinal
                ),
            ),
        )

    async def history_for_provenance[History: Sequence[ModelMessage] | None](
        self,
        history: History,
        provenance: HistoryProvenance | None,
    ) -> History | ModelHistory:
        """Use private tool evidence only with the agent and destinations that produced it."""
        if (
            not isinstance(history, ModelHistory)
            or history.source is None
            or history.provenance == provenance
        ):
            return history
        visible = await self.model_history(
            history.source.conversation_id,
            limit=history.source.limit,
            exclude_message_id=history.source.exclude_message_id,
            public_transcript_only=True,
            answering_agent_id=history.source.answering_agent_id,
        )
        visible.extend_public_context(history.public_context)
        return visible

    async def _has_shared_history(self, conversation: Conversation) -> bool:
        """A shared participant may replay visible turns, never another person's hidden tools."""
        if getattr(conversation, "kind", "chat") == "room":
            return True
        if conversation.project_id is not None or await conversation_share_repo.has_edit_share(
            self.db, conversation.id, organization_id=conversation.organization_id
        ):
            return True
        if await conversation_repo.has_shared_channel_history(
            self.db, conversation_id=conversation.id
        ):
            return True
        return conversation.user_id is not None and await conversation_repo.has_non_owner_author(
            self.db, conversation_id=conversation.id, owner_user_id=conversation.user_id
        )

    async def _read_since(self, rows: Sequence[Message]) -> dict[UUID, str]:
        """For each prompt whose briefing said a file was still being read, the text a
        parser has read since. Only those prompts are looked up."""
        # Function-local: `attachments` reaches this module through `file_upload`.
        from app.services.attachments import STILL_BEING_READ, read_since_its_turn

        waited = {
            row.id: row.attachment_context
            for row in rows
            if row.role == "user"
            and row.model_content is None
            and row.attachment_context is not None
            and STILL_BEING_READ in row.attachment_context
        }
        read: dict[UUID, list[ChatFile]] = {}
        for chat_file in await chat_file_repo.settled_since_sent(self.db, waited):
            message_id = chat_file.message_id
            if message_id is not None and message_id in waited:
                read.setdefault(message_id, []).append(chat_file)
        return {
            message_id: read_since_its_turn(waited[message_id], files)
            for message_id, files in read.items()
        }

    async def _from_transcript(
        self,
        conversation_id: UUID,
        limit: int,
        exclude_message_id: UUID | None,
        conversation: Conversation | None,
        answering_agent_id: UUID | None = None,
        *,
        include_tools: bool = False,
        thread_root_id: UUID | None = None,
    ) -> ModelHistory:
        """The recent window, which is what every surface read before #49.

        In a room, the window of the line the turn is asked in - see `model_history`.
        """
        rows = (
            await conversation_repo.get_recent_room_messages(
                self.db, conversation_id, thread_root_id=thread_root_id, limit=limit
            )
            if getattr(conversation, "kind", "chat") == "room"
            else await conversation_repo.get_recent_messages(self.db, conversation_id, limit=limit)
        )
        spoken = await self._spoken(rows, conversation)
        voices = await self._voices(
            rows, conversation, answering_agent_id, include_tool_details=include_tools
        )
        late = await self._read_since(rows)
        history: list[ModelMessage] = list(
            build_message_history(
                _as_history(
                    rows,
                    exclude_message_id,
                    spoken,
                    voices,
                    late,
                    include_tool_details=include_tools,
                )
            )
        )
        if include_tools:
            # A completed call proves the tool was available. The SDK resolves
            # these names against the tool definitions and permissions of this run.
            used = dict.fromkeys(
                call.tool_name
                for row in rows
                if row.role == "assistant"
                and row.id != exclude_message_id
                and row.id not in voices
                and not row.guardrail_refused
                for call in row.tool_calls
                if call.status == "completed" and _HISTORY_TOOL_NAME.fullmatch(call.tool_name)
            )
            if used:
                history.append(
                    ModelRequest(parts=[ToolAvailabilityDeltaPart(tools_added=list(used))])
                )
        return ModelHistory(
            bounded_model_history(
                await self._restore_capability_loads(
                    history, [row for row in rows if row.id not in voices], exclude_message_id
                )
            ),
            revision=None if conversation is None else conversation.guardrail_revision,
            frontier=None
            if conversation is None
            else HistoryCheckpointFrontier(
                summary_ordinal=conversation.summary_ordinal,
                message_ordinal=max((row.ordinal for row in rows), default=0),
            ),
        )

    async def _restore_capability_loads(
        self, history: list[ModelMessage], rows: Sequence[Message], exclude_message_id: UUID | None
    ) -> list[ModelMessage]:
        """Keep successful on-demand loads across turns without replaying tool dumps.

        The public delta records availability, not old instructions. Pydantic AI
        intersects it with the current capability registry and resolves current
        instructions, so an unbound skill cannot regain tools from old history.
        Fresh table records and other mutable data must still be read afresh.
        """
        calls = await conversation_repo.capability_loads_in_messages(
            self.db,
            {row.id for row in rows if row.id != exclude_message_id and not row.guardrail_refused},
        )
        loaded: dict[str, None] = {}
        for call in calls:
            capability_id = call.args.get("id")
            if not isinstance(capability_id, str) or call.result is None:
                continue
            try:
                returned = json.loads(call.result)
            except ValueError, TypeError:
                continue
            if isinstance(returned, dict) and returned.get("message") in (
                f"Capability {capability_id!r} loaded. Its instructions, if any, follow.",
                f"Skill {capability_id!r} loaded. Its instructions, if any, follow.",
            ):
                loaded[capability_id] = None
        if loaded:
            history.append(
                ModelRequest(
                    parts=[
                        CapabilityLoadDeltaPart(
                            loaded=list(loaded), tool_call_id="agenticos:restored-loads"
                        )
                    ]
                )
            )
        return history

    async def find_conversation(self, conversation_id: UUID) -> Conversation | None:
        """A conversation by id with no access check, for a caller that already holds it.

        The chat socket's own thread: it resolved and checked the thread when the
        thread was opened, and needs the row again only to read how a turn reads.
        """
        return await conversation_repo.get_conversation_by_id(self.db, conversation_id)

    async def model_text(self, message: Message, conversation: Conversation) -> str:
        """How one person's turn reads to the model - see :meth:`_spoken`.

        Led by the reactions people put on the chat's last answer, so an agent
        hears that its answer drew a 😕 the way somebody in the room would see it.
        """
        text = (await self._spoken([message], conversation)).get(message.id, _said(message))
        reacted = await self._reactions_heard(message, in_room=conversation.kind == "room")
        return f"{reacted}\n\n{text}" if reacted else text

    async def _reactions_heard(self, message: Message, *, in_room: bool) -> str | None:
        """The reactions on the answer before this turn, as data, or `None`.

        Each emoji with how many added it and who. The emoji come from a closed
        set, but a name is free text any reader of the chat chose, and it rides
        in this person's own turn: fenced as data and said to come from the
        console, it reads as who reacted, never as something this person wrote
        or asks (Codex on #3959).
        """
        answer = await conversation_repo.last_answer_before(
            self.db,
            message.conversation_id,
            message.ordinal,
            in_room=in_room,
            root_id=message.reply_to_message_id if in_room else None,
        )
        if answer is None:
            return None
        groups = (await reactions_by_message(self.db, [answer.id], None)).get(answer.id)
        if not groups:
            return None
        said = "\n".join(
            f"{group.emoji} {group.count} {json.dumps(group.people, ensure_ascii=False)}"
            for group in groups
        )
        return as_data(
            "Reactions to the last answer in this chat: each emoji, how many added it and "
            "who. Added by people in the console, not written by the person whose turn follows",
            said,
        )

    async def _voices(
        self,
        rows: Sequence[Message],
        conversation: Conversation | None,
        answering_agent_id: UUID | None,
        *,
        include_tool_details: bool = False,
    ) -> dict[UUID, str]:
        """Other agents' answers, as the agent about to answer reads them.

        Several agents may take part in one chat. Replayed as the model's own
        turns, another agent's answer is something this agent believes it said,
        and it answers for the wrong one. So each reads as a turn in the room
        labelled with its author's name. Any tool history shown with that turn
        is transcript evidence.
        """
        if answering_agent_id is None or conversation is None:
            return {}
        others = [
            row
            for row in rows
            if row.role == "assistant"
            and row.agent_id is not None
            and row.agent_id != answering_agent_id
        ]
        if not others:
            return {}
        agents = await agent_repo.get_many(
            self.db,
            list({row.agent_id for row in others if row.agent_id is not None}),
            organization_id=conversation.organization_id,
        )
        voices: dict[UUID, str] = {}
        for row in others:
            agent = agents.get(row.agent_id) if row.agent_id is not None else None
            name = agent.name if agent is not None else "Another agent"
            said = _said(row)
            # Keep tool-only rows in this map so they cannot restore tool
            # availability for a different agent.
            voice = f"[{name}, another agent in this chat, said:]\n{said}" if said.strip() else ""
            evidence = (
                _tool_history_note(row, _answered_questions(row), include_details=True)
                if include_tool_details
                else ""
            )
            if evidence:
                voice = (
                    f"{voice}\n\n{evidence}"
                    if voice
                    else f"[{name}, another agent in this chat, recorded tool calls:]\n{evidence}"
                )
            voices[row.id] = voice
        return voices

    async def _spoken(
        self, rows: Sequence[Message], conversation: Conversation | None
    ) -> dict[UUID, str]:
        """How each person's turn reads to the model, where that is more than its text.

        In a project's chat several people talk to the agent at once, so each
        turn says who said it; and a turn that replies to an earlier message
        quotes it, so "yes, do that" reaches the model with what it says yes to.
        One query for the quoted messages outside the window, one for the names.

        A room reply quotes another reply or a selected passage of the thread's
        first message. The thread's first message already stands above the reply
        in the window the model is given (`get_recent_room_messages`).
        """
        owner = conversation.user_id if conversation is not None else None
        in_room = getattr(conversation, "kind", "chat") == "room"
        answers = {
            row.id: target
            for row in rows
            if row.role == "user"
            and (
                target := (
                    row.quoted_message_id
                    or (row.reply_to_message_id if row.quoted_excerpt else None)
                    if in_room
                    else row.reply_to_message_id
                )
            )
            is not None
        }
        label_authors = getattr(conversation, "project_id", None) is not None or any(
            row.role == "user" and row.author_user_id is not None and row.author_user_id != owner
            for row in rows
        )
        turns = [
            row
            for row in rows
            if row.role == "user" and (row.id in answers or (label_authors and row.author_user_id))
        ]
        if not turns:
            return {}
        quoted = {row.id: row for row in rows}
        quoted |= await conversation_repo.messages_by_id(
            self.db,
            {target for target in answers.values() if target not in quoted},
        )
        people = await conversation_repo.users_by_id(
            self.db,
            {
                author
                for row in turns
                for author in (
                    row.author_user_id,
                    getattr(quoted.get(answers[row.id]), "author_user_id", None)
                    if row.id in answers
                    else None,
                )
                if author is not None
            },
        )
        spoken: dict[UUID, str] = {}
        for row in turns:
            text = _said(row)
            answered = quoted.get(answers[row.id]) if row.id in answers else None
            if answered is not None:
                if answered.room_removed:
                    # Older screened copies may already contain the withdrawn quote.
                    if row.model_content is not None:
                        text = REFUSED_TURN
                else:
                    excerpt = _quoted_for_model(row, answered)
                    stored = _stored_passage(row, answered.id)
                    if row.model_content is not None:
                        # A saved projection already screened the complete prompt, quote included.
                        if stored and excerpt != stored:
                            text = REFUSED_TURN
                    elif not row.guardrail_refused:
                        quote = as_data(f"In reply to {_whose(answered, people)}", excerpt)
                        text = f"{quote}\n\n{text}"
            author = (
                people.get(row.author_user_id) if label_authors and row.author_user_id else None
            )
            if author is not None:
                text = f"{ChatPerson.of(author).name}: {text}"
            spoken[row.id] = text
        return spoken

    async def keep_overhead(self, conversation_id: UUID, tokens: int) -> None:
        """Record what a turn measured its instructions and tool schemas at.

        Written only when it moved, because it moves only when the agent does -
        a tool bound, a prompt rewritten - and an UPDATE per turn to store the
        number that was already there is a write nobody reads differently.

        The next run starts from it. Measured from a response, it is otherwise
        unknown until one arrives, so a one-request turn - most of them - could
        never tell a window with no room for a summary from one that works (#49).
        """
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if conversation is None or conversation.overhead_tokens == tokens:
            return
        await conversation_repo.set_overhead(self.db, db_conversation=conversation, tokens=tokens)

    async def keep_reminder_state(self, conversation_id: UUID, state: dict[str, Any]) -> None:
        """Record how far this conversation's system-reminders cadence has advanced.

        Written only when it moved, for the reason :meth:`keep_overhead` is: a
        turn that fired no reminder leaves the counters where they were, and an
        UPDATE per turn to store the number already there is a write nobody reads
        differently. The next run seeds from it, so a reminder set to fire every
        N requests keeps counting across turns rather than resetting each one.
        """
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if conversation is None or conversation.reminder_state == state:
            return
        await conversation_repo.set_reminder_state(
            self.db, db_conversation=conversation, state=state
        )

    async def keep_plan(self, conversation_id: UUID, items: list[dict[str, Any]]) -> None:
        """Record the checklist the run left this conversation with.

        Written only when it moved, for the reason :meth:`keep_overhead` is - and
        an empty list is treated as no plan, which is what makes this safe to call
        for every run: an agent that binds no planning capability dumps `[]` every
        turn, and `[]` against a column that is null is not a change.

        The next run seeds its store from this, so a plan written in one turn is
        still there in the next. It used to be a run's alone, and a chat message
        is a run: the agent denied a plan it had written two messages earlier
        (#1077).
        """
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if conversation is None or (conversation.plan_items or []) == items:
            return
        await conversation_repo.set_plan(self.db, db_conversation=conversation, items=items)

    async def keep_summary(
        self,
        conversation_id: UUID,
        messages: list[dict[str, Any]],
        *,
        expected_revision: int | None,
        expected_frontier: HistoryCheckpointFrontier | None = None,
        through_message_id: str | None = None,
        provenance: HistoryProvenance | None = None,
    ) -> None:
        """Checkpoint a completed turn, using the existing summary storage columns.

        Called once a turn's rows are written, so the ordinal it records covers
        the answer as well as the question - which is what stops the next turn
        replaying the summary *and* the turn already inside it. `expected_revision`
        comes from the history read before the model call; absent or superseded
        provenance cannot replace the cache with potentially refused text.
        The original checkpoint and transcript frontier travel with that snapshot;
        a concurrent completion leaves its visible rows replayable instead of
        letting a later answer silently cover evidence it never read.
        """
        if provenance is None:
            return
        if expected_revision is None:
            logger.info(
                "conversation_summary_unversioned", extra={"conversation_id": str(conversation_id)}
            )
            return
        if expected_frontier is None:
            logger.info(
                "conversation_summary_without_frontier",
                extra={"conversation_id": str(conversation_id)},
            )
            return
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if conversation is None:
            return
        through = None
        if through_message_id is not None:
            through = await conversation_repo.get_fork_point(self.db, UUID(through_message_id))
            if through is None or through.conversation_id != conversation_id:
                return
            ordinal = through.ordinal
        else:
            # Older internal callers save compacted histories without a row id.
            ordinal = await conversation_repo.last_ordinal(self.db, conversation_id)
        checkpoint = HistoryCheckpoint(version=1, provenance=provenance, messages=[])
        overhead = len(json.dumps(checkpoint.model_dump(mode="json"), ensure_ascii=False).encode())
        checkpoint.messages = bounded_stored_history(
            _STORED_MESSAGES.validate_python(messages), overhead_bytes=overhead
        )
        stored = await conversation_repo.set_summary(
            self.db,
            db_conversation=conversation,
            messages=checkpoint.model_dump(mode="json"),
            ordinal=ordinal,
            expected_revision=expected_revision,
            expected_frontier=expected_frontier,
            through_message=through,
        )

        if not stored:
            logger.info(
                "conversation_summary_superseded", extra={"conversation_id": str(conversation_id)}
            )

    async def readable(self, ctx: AuthContext, conversation_ids: Iterable[UUID]) -> set[UUID]:
        """Which of these conversations the caller may read the text of.

        All of them with `runs:view`, the lens that reads any run in its context.
        Otherwise those the caller may open - their own, shared with them, or in a
        project they belong to - each asked once. A conversation that no longer
        exists has nobody left to authorize it, and is not readable.
        """
        wanted = set(conversation_ids)
        if PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return wanted
        if ctx.user_id is None:
            return set()
        readable: set[UUID] = set()
        for conversation_id in wanted:
            try:
                await self.get_conversation(
                    conversation_id,
                    organization_id=ctx.organization_id,
                    user_id=ctx.subject_id,
                    ctx=ctx,
                    include_favourite=False,
                )
            except NotFoundError:
                continue
            readable.add(conversation_id)
        return readable

    async def get_conversation(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        include_messages: bool = False,
        user_id: UUID | None = None,
        for_write: bool = False,
        turn: bool = False,
        include_favourite: bool = True,
        ctx: AuthContext | None = None,
    ) -> Conversation:
        """One conversation, checked against the tenant first and the reader second.

        A row belonging to another organization is reported as missing rather
        than forbidden: "you may not read this" tells somebody in another tenant
        that the id exists.

        `for_write` picks which of the two questions is asked. Reading and
        writing stopped being one question when participation became a way in:
        see `_may_read` and `_may_write`. `turn` narrows the write to adding a
        person's turn, the one write a project's members share.

        `include_favourite` is on by default so that a route cannot forget it -
        that is the whole of #1254, and the flag reached two responses out of
        eight while each route had to remember. It is turned **off** by the
        callers that use this only to authorize and then discard the row:
        `GET /conversations/{id}/messages` resolves it through `transcript`, which
        serializes no star. The same flag carries the fork's origin (#2762) and
        the reader's share permission, which are the reader's as much as the
        star is.
        """
        conversation = await conversation_repo.get_conversation_by_id(
            self.db, conversation_id, include_messages=include_messages
        )
        if not conversation:
            raise NotFoundError(
                message="Conversation not found",
                details={"conversation_id": str(conversation_id)},
            )
        if conversation.organization_id is not None and str(conversation.organization_id) != str(
            organization_id
        ):
            raise NotFoundError(
                message="Conversation not found",
                details={"conversation_id": str(conversation_id)},
            )
        if user_id is not None:
            allowed = (
                await self._may_write(conversation, user_id, turn=turn, ctx=ctx)
                if for_write
                else await self._may_read(conversation, user_id, ctx=ctx)
            )
            if not allowed:
                raise NotFoundError(
                    message="Conversation not found",
                    details={"conversation_id": str(conversation_id)},
                )
        if include_messages and user_id is not None and conversation.messages:
            message_ids = [m.id for m in conversation.messages]
            user_ratings = await message_rating_repo.get_user_ratings_for_messages(
                self.db, message_ids=message_ids, user_id=user_id
            )
            rating_counts = await message_rating_repo.get_rating_counts_for_messages(
                self.db, message_ids=message_ids
            )
            reactions = await reactions_by_message(self.db, message_ids, user_id)
            for msg in conversation.messages:
                msg.user_rating = user_ratings.get(msg.id)  # ty: ignore[missing-attribute]
                msg.rating_count = rating_counts.get(msg.id)  # ty: ignore[missing-attribute]
                msg.reactions = reactions.get(msg.id, [])  # ty: ignore[missing-attribute]
        if include_messages and conversation.messages:
            await self.attach_authors(conversation.messages)
            await self._attach_senders(conversation.messages, conversation)
            await self._attach_replies(conversation.messages)
            if getattr(conversation, "kind", "chat") == "room" and user_id is not None:
                await self._apply_room_hides(conversation.messages, user_id)
        # Here rather than at each route, because this is the one read every
        # reader-scoped one goes through - `update`, `archive` and `set_favourite`
        # all return the object it hands back. Only two responses carried the flag
        # before, so `GET /conversations/{id}` and the PATCH answered `false` to a
        # caller who really had starred the thread (#1254). Skipped entirely for a
        # call with no reader: an internal read pays no query, and a star belongs
        # to nobody in particular there.
        if include_favourite:
            await self._attach_favourites([conversation], user_id=user_id)
            await self._attach_fork_origins([conversation], user_id=user_id)
            await self._attach_share_permission(conversation, user_id=user_id)
            if conversation.origin == "routine" and user_id is not None:
                conversation.can_fork_routine_log = await self._owns_routine_log(
                    conversation, user_id
                )
        return conversation

    async def get_metadata(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID,
        ctx: AuthContext,
    ) -> Conversation:
        """Read authorized metadata, including agents recovered from legacy runs."""
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            ctx=ctx,
        )
        await self.attach_agents([conversation])
        return conversation

    async def visible_conversation_ids(self, ctx: AuthContext, ids: set[UUID]) -> set[UUID]:
        """Resolve a notification batch without one database read per direct share."""
        if not ids or ctx.user_id is None or ctx.organization_id is None:
            return set()
        rows = await conversation_repo.read_candidates(
            self.db, organization_id=ctx.organization_id, ids=ids
        )
        shares = await conversation_share_repo.share_permissions(
            self.db, user_id=ctx.user_id, conversation_ids=[row.id for row in rows]
        )
        projects = (
            set(await self.visible_project_ids(ctx.user_id, ctx.organization_id, reader=ctx))
            if any(row.project_id is not None for row in rows)
            else set()
        )
        room_ids = [row.id for row in rows if row.kind == "room"]
        rooms = (
            await conversation_member_repo.roles_of(
                self.db, user_id=ctx.user_id, conversation_ids=room_ids
            )
            if room_ids and await organization_repo.rooms_enabled(self.db, ctx.organization_id)
            else {}
        )
        visible: set[UUID] = set()
        remaining: list[Conversation] = []
        for row in rows:
            if row.kind == "room":
                if row.id in rooms:
                    visible.add(row.id)
                continue
            if row.origin == "workflow" or await conversation_member_repo.outside_quoted_rooms(
                self.db, row, ctx.user_id
            ):
                continue
            if row.project_id is not None:
                if row.project_id in projects:
                    visible.add(row.id)
            elif row.user_id == ctx.user_id or row.id in shares:
                visible.add(row.id)
            else:
                remaining.append(row)
        channels = (
            await conversation_repo.channel_thread_ids(self.db, [row.id for row in remaining])
            if remaining
            else set()
        )
        ownerless = [row.id for row in remaining if row.user_id is None]
        triggers = (
            await conversation_repo.trigger_log_ids(self.db, ownerless) if ownerless else set()
        )
        for row in remaining:
            if (
                row.id in channels
                and await channel_membership.confirms_participation(
                    self.db, conversation_id=row.id, user_id=ctx.user_id
                )
            ) or (row.id in triggers and await self._may_read_trigger_log(row, ctx)):
                visible.add(row.id)
        return visible

    async def _attach_share_permission(
        self, conversation: Conversation, *, user_id: UUID | None
    ) -> None:
        """Say what a reader's share of somebody else's conversation lets them do.

        So a console that opened it by link or from a notification - a thread
        its own listing does not hold - can tell a reader from a writer before a
        message is refused. Null for the owner and for anyone reading it
        another way.
        """
        permission = None
        if (
            user_id is not None
            and conversation.user_id != user_id
            and conversation.project_id is None
        ):
            share = await conversation_share_repo.get_share(self.db, conversation.id, user_id)
            permission = share.permission if share is not None else None
        conversation.share_permission = permission  # ty: ignore[missing-attribute]

    async def _may_read(
        self, conversation: Conversation, user_id: UUID, *, ctx: AuthContext | None = None
    ) -> bool:
        """Whether this reader may open this conversation.

        Four ways in. The owner, whoever it was explicitly shared with, and - for
        a thread that came out of a room - a participant the platform confirms is
        *still in the channel*, the same set `_reachable_by` puts the thread in
        front of in the list. Having spoken is not enough on its own: participation
        that stopped at the `messages` table outlived the access the platform
        grants, so somebody removed from the channel kept reading everything said
        after they left (#641). `channels.membership` is the check, and it fails
        closed.

        The fourth is a trigger's run-log: it has no owner (a schedule runs with
        nobody at the keyboard) and is never shared, so the three above all refuse
        it and clicking a schedule in the sidebar opened nothing. Its access
        defers to the trigger's agent instead, which is where a trigger's
        private/org visibility already lives - a trigger is operational state on
        the agent, not a resource shared on its own. That way in needs the caller's
        `ctx` to resolve the grant, so a read with none (a channel or an export)
        does not get it.

        **A project's chat is read through the project alone** - by its
        starter as much as anybody. Ownership answered first, so a member who
        lost the project kept reading the chats they had started in it, and
        through them its files; the project as it stands decides, for everyone.

        **A room is read by its members alone** (#3902), open or private, and
        before any other way in: it has no owner, share or project to consult,
        and an open room is one anybody may join, not one anybody may read.

        A chat holding a room's text - a task made from its message - is read by
        those of its readers still in that room, its owner included.
        """
        if getattr(conversation, "kind", "chat") == "room":
            return await self._in_room(conversation, user_id)
        if await conversation_member_repo.outside_quoted_rooms(self.db, conversation, user_id):
            return False
        if conversation.origin == "workflow":
            return False
        if getattr(conversation, "project_id", None) is not None:
            return await self._project_allows(conversation, user_id, ctx, Perm.PROJECTS_VIEW)
        if conversation.origin == "routine":
            return await self._may_read_trigger_log(conversation, ctx)
        owner = getattr(conversation, "user_id", None)
        if owner is not None and str(owner) == str(user_id):
            return True
        if await conversation_share_repo.get_share(self.db, conversation.id, user_id):
            return True
        if await channel_membership.confirms_participation(
            self.db, conversation_id=conversation.id, user_id=user_id
        ):
            return True
        return await self._may_read_trigger_log(conversation, ctx)

    async def _in_room(self, conversation: Conversation, user_id: UUID) -> bool:
        """Whether this person is a member of an enabled room."""
        return (
            await organization_repo.rooms_enabled(self.db, conversation.organization_id)
            and await conversation_member_repo.get(
                self.db, conversation_id=conversation.id, user_id=user_id
            )
            is not None
        )

    async def _member_ctx(
        self, organization_id: UUID, user_id: UUID, *, live: bool = False
    ) -> AuthContext | None:
        """The context a member acts with in an organization; `None` for a non-member.

        A deactivated account keeps its membership row, so the read checks the account
        too: a run acting for someone deactivated mid-conversation reads no one else's
        project chats.

        `live` is for signed-in surfaces (the chat socket): account-admin fact and
        `execution=socket` so `app_admin_bypass` stays eligible. Agent tools such
        as `conversation_search` pass `live=False` (Q7): no person is acting, so
        :meth:`PrincipalService.for_tool_member` forces the admin fact off.
        """
        principals = PrincipalService(self.db)
        if live:
            user = await user_repo.get_by_id(self.db, user_id)
            if user is None:
                return None
            return await principals.for_socket_member(organization_id=organization_id, user=user)
        return await principals.for_tool_member(organization_id=organization_id, user_id=user_id)

    async def visible_project_ids(
        self, user_id: UUID, organization_id: UUID, *, reader: AuthContext | None = None
    ) -> list[UUID]:
        """The projects whose chats this person reads, their own chats there included.

        A project's chats are its members', so `/chat` lists them with the
        reader's own, grouped under the project - not only the ones the reader
        has typed in, which left a new member looking at a project whose chats
        were nowhere in their list. Decided on the projects as they stand, so
        losing a project takes its chats out of the list with it (#641).

        `reader` is the request's own context for this person, when the caller
        has one, and saves reading the membership again. Without a role it is
        not a member's, so it reaches no project.
        """
        ctx = reader if reader is not None else await self._member_ctx(organization_id, user_id)
        if ctx is None or not ctx.role:
            return []
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=PROJECT, perm=Perm.PROJECTS_VIEW
        )
        return await project_repo.visible_ids(
            self.db,
            organization_id=organization_id,
            user_id=user_id,
            view_scope=PrincipalService.scope_for(ctx, Perm.PROJECTS_VIEW),
            shared_ids=[] if shared is None else shared,
        )

    async def readers_among(
        self, conversation: Conversation, user_ids: Sequence[UUID]
    ) -> set[UUID]:
        """Which of these people may open this conversation, each asked as themselves."""
        return {user_id for user_id in user_ids if await self._may_read(conversation, user_id)}

    async def project_readers_among(
        self, *, organization_id: UUID, project_id: UUID, caller_id: UUID, user_ids: Sequence[UUID]
    ) -> set[UUID]:
        """Which people may open chats in a project the caller can see."""
        if not await self._project_permits(
            project_id, organization_id, caller_id, None, Perm.PROJECTS_VIEW
        ):
            raise NotFoundError(message="Project not found", details={"project_id": project_id})
        return {
            user_id
            for user_id in user_ids
            if await self._project_permits(
                project_id, organization_id, user_id, None, Perm.PROJECTS_VIEW
            )
        }

    async def _project_allows(
        self, conversation: Conversation, user_id: UUID, ctx: AuthContext | None, perm: Perm
    ) -> bool:
        """Whether the project this chat is in lets this person `perm` it.

        A project's chats are the project's: whoever may see it reads them, and
        whoever may work in it continues them. Decided on the project as it
        stands, so a member who loses the project loses its chats with it.

        A caller with no `ctx` - the chat socket, which resolves a thread before
        it builds one - is given their membership's, as a project chat started
        from that socket is.
        """
        project_id = getattr(conversation, "project_id", None)
        if project_id is None or conversation.organization_id is None:
            return False
        return await self._project_permits(
            project_id, conversation.organization_id, user_id, ctx, perm
        )

    async def _project_permits(
        self,
        project_id: UUID,
        organization_id: UUID,
        user_id: UUID,
        ctx: AuthContext | None,
        perm: Perm,
    ) -> bool:
        # The chat socket calls with no ctx; live surfaces carry is_app_admin.
        ctx = ctx or await self._member_ctx(organization_id, user_id, live=True)
        if ctx is None:
            return False
        project = await project_repo.get(self.db, project_id, organization_id=organization_id)
        return project is not None and await resolve_access(
            self.db, ctx, project, perm, resource_type=PROJECT
        )

    async def _may_read_trigger_log(
        self, conversation: Conversation, ctx: AuthContext | None
    ) -> bool:
        """Whether this conversation is a trigger's run-log the caller may see.

        A trigger's run-log is the transcript of runs the agent made under its
        creator's authority, so it is gated exactly as a run transcript is: the
        caller must hold `runs:view` *and* be able to view the trigger's agent.
        Without the `runs:view` floor a Viewer holding only `agents:view` (or a
        per-agent READ grant) could pull a trigger's `conversation_id` off the
        listing and read the whole run-log of an agent they may see but not use -
        messages and tool calls produced with the creator's run authority - which
        the ordinary run path (`agent_runner`, `runs:view`) refuses.

        The per-agent `resolve_access` stays on top of that floor, so a private
        agent's log is still confined to the people who can see the agent and an
        org-visible one is open to the organization. The agent is loaded
        tenant-scoped to the conversation's own organization, so a run-log never
        resolves against an agent in another tenant.
        """
        if ctx is None or not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return False
        trigger = await agent_trigger_repo.get_by_conversation_id(self.db, conversation.id)
        if trigger is None:
            return False
        agent = await agent_repo.get(
            self.db, trigger.agent_id, organization_id=conversation.organization_id
        )
        if agent is None:
            return False
        return await resolve_access(self.db, ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT)

    async def _owns_routine_log(self, conversation: Conversation, user_id: UUID) -> bool:
        if conversation.origin != "routine":
            return False
        trigger = await agent_trigger_repo.get_by_conversation_id(self.db, conversation.id)
        return (
            trigger is not None
            and trigger.organization_id == conversation.organization_id
            and trigger.created_by_user_id == user_id
        )

    async def _may_write(
        self,
        conversation: Conversation,
        user_id: UUID,
        *,
        turn: bool = False,
        ctx: AuthContext | None = None,
    ) -> bool:
        """Whether this reader may change or delete this conversation.

        Deliberately *not* `_may_read`, and this is the whole reason the two
        exist. Every mutating method here authorizes by resolving the row -
        renaming, archiving, deleting, appending a turn - so widening the read to
        a room's participants widened those too: a Viewer who said one thing in a
        channel could delete the room's transcript, or append a
        `role: "assistant"` turn that everybody reads in `/chat` and the model is
        handed back as its own words on the next turn. Speaking in a room is a
        claim on being shown the thread, never a claim on a row somebody owns.

        A thread with no owner recorded - a room where nobody has linked an
        account - is writable by its participants, the same set `_may_read`
        admits (#701). It used to be writable by the whole organization, which is
        what it was before participation existed: any member could delete a
        transcript the list showed them nothing of, or append a
        `role: "assistant"` turn to it. There is no owner to defer to, so the
        people who were in the room are who tidies it up; participation carries
        the write only while there is nobody it would be taken from.

        **A share carries the write only at `edit`.** Any share at all used to,
        so the two levels the sharing dialog offers meant the same thing: a
        conversation shared to *view* could be renamed, archived, deleted, or
        given a `role: "assistant"` turn that everybody reads in `/chat` and the
        model is handed back as its own words. The level is stated to whoever
        grants it, so it has to be the level that is enforced (#931).

        A project's chat is the project's here as on read: a turn needs the
        right to work in the project, whoever started the chat, and renaming,
        archiving or deleting it stays its starter's while the project is still
        theirs to see. An ownerless automation log can instead be managed by
        someone who may edit the project.
        """
        if conversation.origin in ("workflow", "routine"):
            return False
        if getattr(conversation, "kind", "chat") == "room":
            # A member asking an agent adds a turn, the one write a room's members
            # share (#3902), while it is not archived. Everything else is nobody's
            # through these routes: a room is renamed, archived and deleted through
            # `RoomService`, which knows its owners and its name's uniqueness.
            if not turn:
                return False
            # A removal or archive may have committed since the initial read.
            # Hold the same lock as a plain post through prompt and agent reservation.
            await room_repo.lock(
                self.db, conversation.id, organization_id=conversation.organization_id
            )
            return (
                not conversation.is_archived
                and await organization_repo.rooms_enabled(self.db, conversation.organization_id)
                and await conversation_member_repo.current(
                    self.db, conversation_id=conversation.id, user_id=user_id
                )
                is not None
            )
        if await conversation_member_repo.outside_quoted_rooms(self.db, conversation, user_id):
            return False

        owner = getattr(conversation, "user_id", None)
        if getattr(conversation, "project_id", None) is not None:
            if turn:
                return await self._project_allows(conversation, user_id, ctx, Perm.PROJECTS_USE)
            if owner is None:
                return await self._project_allows(conversation, user_id, ctx, Perm.PROJECTS_EDIT)
            return str(owner) == str(user_id) and await self._project_allows(
                conversation, user_id, ctx, Perm.PROJECTS_VIEW
            )
        if owner is not None and str(owner) == str(user_id):
            return True
        share = await conversation_share_repo.get_share(self.db, conversation.id, user_id)
        if share is not None and share.permission == "edit":
            return True
        if owner is None:
            return await channel_membership.confirms_participation(
                self.db, conversation_id=conversation.id, user_id=user_id
            )
        return False

    async def attach_authors(self, messages: Sequence[Message]) -> None:
        """Put a name on each turn that came from a chat account.

        Outside the ratings on purpose: ratings are *this reader's*, so they are
        only fetched when there is a reader, while who wrote a turn is a property
        of the turn. A channel thread read with no `user_id` - an admin view, an
        export - would otherwise render a room full of anonymous "hej".

        `author` is the account, and `sender` the member behind it where one is
        known. Accounts are shared by every organization of a deployment, so
        `author.user_id` is left out unless that person is an active member of this
        one. For a caller that has authorized the read itself; the messages are one
        conversation's.
        """
        account_ids = [m.channel_identity_id for m in messages if m.channel_identity_id]
        if not account_ids:
            return
        accounts = await conversation_repo.authors_of(self.db, account_ids)
        posts = [
            (msg, account)
            for msg in messages
            if msg.channel_identity_id is not None
            and (account := accounts.get(msg.channel_identity_id)) is not None
        ]
        if not posts:
            return
        conversation = await conversation_repo.get_conversation_by_id(
            self.db, posts[0][0].conversation_id
        )
        linked: Collection[UUID] = ()
        members: dict[UUID, User] = {}
        if conversation is not None:
            linked = await member_repo.get_active_ids(
                self.db,
                organization_id=conversation.organization_id,
                user_ids=[account.user_id for _, account in posts if account.user_id is not None],
            )
            members = await self._members_behind(
                posts, organization_id=conversation.organization_id, linked=linked
            )
        for msg, account in posts:
            msg.author = _account_as_author(account, linked)  # ty: ignore[missing-attribute]
            member = members.get(msg.id)
            if member is not None:
                msg.sender = ChatPerson.of(member)  # ty: ignore[missing-attribute]

    async def _members_behind(
        self,
        posts: Sequence[tuple[Message, ChannelIdentity]],
        *,
        organization_id: UUID,
        linked: Collection[UUID],
    ) -> dict[UUID, User]:
        """The member who wrote each channel post, keyed by message; absent where unknown.

        A post that a run answered belongs to the member the run ran as, and to
        nobody where it ran as its publisher or as the agent: the account was not
        linked then. A post without a run goes by the account's link, where it is to
        one of `linked`, the active members of this organization.
        """
        starters = await agent_run_repo.run_starters(
            self.db,
            organization_id=organization_id,
            run_ids={msg.run_id for msg, _ in posts if msg.run_id is not None},
        )
        behind: dict[UUID, UUID] = {}
        for msg, account in posts:
            if msg.run_id is None:
                if account.user_id is not None and account.user_id in linked:
                    behind[msg.id] = account.user_id
                continue
            starter = starters.get(msg.run_id)
            if starter is not None and starter.user_id and not starter.for_a_visitor:
                behind[msg.id] = starter.user_id
        people = await conversation_repo.users_by_id(self.db, set(behind.values()))
        return {message_id: people[user_id] for message_id, user_id in behind.items()}

    async def _attach_decisions(
        self, messages: Sequence[Message], *, organization_id: UUID
    ) -> None:
        """Put on each gated call the approval that let it run, and how it was given.

        A plan's receipt says which writes ran under the plan's one approval from
        these, never from the tool's name (#3959 review). One query for the page.
        """
        calls = [
            (msg.run_id, call)
            for msg in messages
            if msg.run_id is not None
            for call in msg.tool_calls
        ]
        if not calls:
            return
        decisions = await conversation_repo.call_decisions(
            self.db,
            organization_id=organization_id,
            run_ids={run_id for run_id, _ in calls},
            tool_call_ids={call.tool_call_id for _, call in calls},
        )
        for run_id, call in calls:
            decision = decisions.get((run_id, call.tool_call_id))
            if decision is not None:
                call.approval_id = decision.approval_id  # ty: ignore[missing-attribute]
                call.decided_via = decision.decided_via  # ty: ignore[missing-attribute]
                call.plan_approval_id = decision.plan_approval_id  # ty: ignore[missing-attribute]

    async def _attach_senders(
        self, messages: Sequence[Message], conversation: Conversation
    ) -> None:
        """Put the person on each turn somebody signed in typed.

        A project's chat is continued by whoever works in it, so its user turns
        are several people's; one query for the page, none when nobody is named.

        A project chat's console turn naming nobody is one whose writer's
        account has since gone - every earlier one was given its owner by
        `0141_message_author_user.py` - and says so, rather than reading as the reader's own
        "You" or as whoever started the thread. A room's turns are all
        somebody's and none is an owner's (#3902), so the same holds there.
        """
        several_people = (
            getattr(conversation, "project_id", None) is not None
            or getattr(conversation, "kind", "chat") == "room"
        )
        await self._attach_steer_senders(messages, conversation, several_people=several_people)
        authored = []
        for msg in messages:
            author_id = getattr(msg, "author_user_id", None)
            if author_id is not None:
                authored.append((msg, author_id))
            elif several_people and _a_persons_turn(msg):
                msg.sender_gone = True  # ty: ignore[missing-attribute]
        if not authored:
            return
        people = await conversation_repo.users_by_id(self.db, {a for _, a in authored})
        for msg, author_id in authored:
            author = people.get(author_id)
            if author is None:
                msg.sender_gone = True  # ty: ignore[missing-attribute]
            else:
                msg.sender = ChatPerson.of(author)  # ty: ignore[missing-attribute]

    async def _attach_steer_senders(
        self, messages: Sequence[Message], conversation: Conversation, *, several_people: bool
    ) -> None:
        """Put on each answer who wrote every addition it took, in the order of its `steer` parts.

        One stored without its writer was the asker's: only they could add to a turn
        outside a room. The run says who that is, and in a copied chat, which has no
        runs, the question before the answer does. A chat several people share, or one
        forked from a room, does not say whose it was, so there it stays unnamed. A run
        from a channel does say: the chat account that asked is the only one that can
        add to it.
        """
        answers: list[tuple[Message, list[object], UUID | None]] = []
        questioner: UUID | None = None
        for msg in messages:
            if msg.role == "user":
                questioner = getattr(msg, "author_user_id", None)
            stored = [
                part.get("author_user_id")
                for part in getattr(msg, "parts", None) or []
                if part.get("type") == "steer"
            ]
            if stored:
                answers.append((msg, stored, questioner))
        if not answers:
            return
        askers = await agent_run_repo.run_starters(
            self.db,
            organization_id=conversation.organization_id,
            run_ids={msg.run_id for msg, stored, _ in answers if msg.run_id and None in stored},
        )
        accounts = await conversation_repo.authors_of(
            self.db, [a.channel_identity_id for a in askers.values() if a.channel_identity_id]
        )
        linked = await member_repo.get_active_ids(
            self.db,
            organization_id=conversation.organization_id,
            user_ids=[one.user_id for one in accounts.values() if one.user_id is not None],
        )
        only_the_asker = not several_people and not getattr(conversation, "source_room_ids", None)

        def writer(msg: Message, stored: object, questioner: UUID | None) -> UUID | None:
            if stored is not None:
                return UUID(str(stored))
            if not only_the_asker:
                return None
            if msg.run_id is None:
                return questioner
            asker = askers.get(msg.run_id)
            return None if asker is None or asker.for_a_visitor else asker.user_id

        def unnamed(msg: Message, stored: object) -> SteerSender:
            if stored is not None:
                return SteerSender(sender_gone=True)
            asker = askers.get(msg.run_id) if msg.run_id else None
            account = (
                accounts.get(asker.channel_identity_id)
                if asker is not None and asker.channel_identity_id is not None
                else None
            )
            return SteerSender(
                author=None if account is None else _account_as_author(account, linked)
            )

        written = [
            (msg, [(writer(msg, one, questioner), one) for one in stored])
            for msg, stored, questioner in answers
        ]
        people = await conversation_repo.users_by_id(
            self.db, {who for _, entries in written for who, _ in entries if who is not None}
        )
        for msg, entries in written:
            named = []
            for who, stored in entries:
                person = None if who is None else people.get(who)
                named.append(
                    unnamed(msg, stored)
                    if person is None
                    else SteerSender(sender=ChatPerson.of(person))
                )
            msg.steered_by = named  # ty: ignore[missing-attribute]

    async def name_senders(self, messages: Sequence[Message], conversation_id: UUID) -> None:
        """Put the person on each turn, for a caller that has authorized the read itself."""
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        if conversation is not None:
            await self._attach_senders(messages, conversation)

    async def thread_quote(self, conversation_id: UUID, run_id: UUID) -> MessageReplyRef | None:
        """Resolve a parked run's thread even when it predates the client's history page."""
        root = await conversation_repo.thread_of_run(self.db, run_id)
        if root is None:
            return None
        message = await conversation_repo.get_message_by_id(self.db, root)
        if message is None or message.conversation_id != conversation_id:
            return None
        author_id = message.author_user_id
        author = (
            (await conversation_repo.users_by_id(self.db, {author_id})).get(author_id)
            if author_id
            else None
        )
        return _quote(message, author)

    async def reply_quoted(self, message: Message) -> MessageReplyRef | None:
        """The quote one turn carries of the message it answers, or `None`."""
        await self._attach_replies([message])
        return getattr(message, "reply_to", None)

    async def _apply_room_hides(self, messages: Sequence[Message], user_id: UUID) -> None:
        ids = {message.id for message in messages}
        for message in messages:
            ids.update(
                target
                for target in (message.reply_to_message_id, message.quoted_message_id)
                if target
            )
        hidden = await room_repo.hidden_ids(self.db, ids, user_id)
        for message in messages:
            message.room_hidden = message.id in hidden
            quote = getattr(message, "reply_to", None)
            while isinstance(quote, MessageReplyRef):
                if quote.message_id in hidden:
                    quote.excerpt = ""
                quote = quote.quoted

    async def _attach_replies(self, messages: Sequence[Message]) -> None:
        """Quote, on each turn that replied to one, the message it answers.

        In a room's thread that is the thread's head, with the reply it answers
        inside the thread, if it is one of those, quoted within.

        One query for those outside the page, one for their writers' names, and
        what a channel post's author takes where one is quoted.
        """
        replies = [
            (msg, target)
            for msg in messages
            for target in (
                getattr(msg, "reply_to_message_id", None),
                getattr(msg, "quoted_message_id", None),
            )
            if target is not None
        ]
        if not replies:
            return
        found = {msg.id: msg for msg in messages}
        found |= await conversation_repo.messages_by_id(
            self.db, {target for _, target in replies if target not in found}
        )
        people = await conversation_repo.users_by_id(
            self.db,
            {
                author
                for _, target in replies
                if (author := getattr(found.get(target), "author_user_id", None)) is not None
            },
        )
        await self.attach_authors(
            [
                answered
                for target in {target for _, target in replies}
                if (answered := found.get(target)) is not None
                and getattr(answered, "channel_identity_id", None) is not None
            ]
        )
        for msg, target in replies:
            answered = found.get(target)
            if answered is None:
                continue
            author = people.get(answered.author_user_id) if answered.author_user_id else None
            quote = _quote(answered, author, excerpt=_stored_passage(msg, target))
            thread = getattr(msg, "reply_to", None)
            if target == getattr(msg, "quoted_message_id", None):
                if isinstance(thread, MessageReplyRef):
                    thread.quoted = quote
                continue
            msg.reply_to = quote  # ty: ignore[missing-attribute]

    async def list_project_chats(
        self,
        project_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID | None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[Conversation], int]:
        """Every chat in a project, whoever started it, with the people around it.

        Unscoped by reader: the caller has already decided they may see the
        project, and a project's chats are its members'. Each row carries what
        the caller's own list does - agents, running, unread - plus whose it is,
        who has had it open and whose run is at work in it.
        """
        items = await conversation_repo.get_conversations_by_user(
            self.db,
            user_id=None,
            organization_id=organization_id,
            skip=skip,
            limit=limit,
            project_id=project_id,
        )
        total = await conversation_repo.count_conversations(
            self.db, user_id=None, organization_id=organization_id, project_id=project_id
        )
        await self.attach_agents(items)
        await self._attach_running(items)
        await self._attach_unread(items, user_id=user_id)
        await self._attach_people(items)
        return items, total

    async def _attach_people(self, conversations: Sequence[Conversation]) -> None:
        ids = [conversation.id for conversation in conversations]
        readers = await conversation_repo.readers_of(self.db, ids)
        working = await conversation_repo.running_users(self.db, ids)
        here = await chat_room.present_in([str(conversation_id) for conversation_id in ids])
        people = await conversation_repo.users_by_id(
            self.db,
            {c.user_id for c in conversations if c.user_id is not None}
            | set(working.values())
            | {person for room in here.values() for person in room},
        )
        for conversation in conversations:
            owner = people.get(conversation.user_id) if conversation.user_id else None
            worker = people.get(working[conversation.id]) if conversation.id in working else None
            conversation.owner = ChatPerson.of(owner) if owner else None  # ty: ignore[missing-attribute]
            conversation.working = ChatPerson.of(worker) if worker else None  # ty: ignore[missing-attribute]
            # Somebody whose account went between the heartbeat and this read
            # is simply not drawn.
            conversation.here = [  # ty: ignore[missing-attribute]
                ChatPerson.of(people[person])
                for person in here.get(str(conversation.id), [])
                if person in people
            ]
            conversation.seen_by = [  # ty: ignore[missing-attribute]
                ChatReader(**ChatPerson.of(user).model_dump(), read_at=read_at)
                for user, read_at in readers.get(conversation.id, [])
            ]

    async def unread_chats(self, ctx: AuthContext) -> UnreadChats:
        """How many of the caller's own chats hold an answer they have not seen."""
        return UnreadChats(
            count=await conversation_repo.count_unread_chats(
                self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
            )
        )

    async def list_waiting_questions(
        self, ctx: AuthContext, *, skip: int, limit: int
    ) -> WaitingChatQuestionList:
        """Read only what waits on this member, with no run-history or approval grant."""
        user_id = ctx.subject_id
        readable = await self.visible_project_ids(user_id, ctx.organization_id, reader=ctx)
        projects = await project_repo.get_many(
            self.db, readable, organization_id=ctx.organization_id
        )
        usable = await accessible_ids(
            self.db, ctx, projects, Perm.PROJECTS_USE, resource_type=PROJECT
        )
        participant_ids = await channel_membership.confirmed_participant_threads(
            self.db, user_id=user_id, organization_id=ctx.organization_id
        )
        expiry = timedelta(hours=settings.QUESTION_EXPIRY_HOURS)
        rows, total = await conversation_repo.waiting_chat_questions(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            usable_project_ids=usable,
            participant_ids=participant_ids,
            asked_since=datetime.now(UTC) - expiry,
            skip=skip,
            limit=limit,
        )
        return WaitingChatQuestionList(
            items=[
                WaitingChatQuestion(
                    run_id=run_id,
                    conversation_id=conversation_id,
                    conversation_title=title,
                    agent_id=agent_id,
                    agent_name=agent,
                    expires_at=asked_at + expiry,
                )
                for run_id, conversation_id, title, agent_id, agent, asked_at in rows
            ],
            total=total,
        )

    async def list_conversations(
        self,
        user_id: UUID | None = None,
        *,
        organization_id: UUID,
        skip: int = 0,
        limit: int = 50,
        search: str | None = None,
        agent_id: UUID | None = None,
        include_archived: bool = False,
        archived_only: bool = False,
        sort_by: str = "updated_at",
        sort_dir: str = "desc",
        favourites_first: bool = True,
        hide_api: bool = False,
        hide_channels: bool = False,
        project_id: UUID | None = None,
        reader: AuthContext | None = None,
        for_model: bool = False,
        project_scope: Literal["include", "only", "exclude"] = "include",
        work_status: WorkStatusFilter | None = None,
    ) -> tuple[list[Conversation], int]:
        """One page of the organization's conversations, each naming who answered.

        The total is counted with the same narrowing as the page, so a caller
        rendering "showing 30 of N" is describing the list it was handed rather
        than the deployment.

        A user's page includes the channel threads they participate in, and the
        participation set is vetted here - against the platform's current
        membership, through `channels.membership` - before the repository sees
        it, so the query never widens on who merely spoke (#641).

        `hide_channels` leaves every thread a bot answers in out of the list, so
        the participation set it would widen by is not asked of the platform.
        """
        participant_ids: set[UUID] = (
            await channel_membership.confirmed_participant_threads(
                self.db, user_id=user_id, organization_id=organization_id
            )
            if user_id is not None and not hide_channels
            else set()
        )
        project_ids = (
            await self.visible_project_ids(user_id, organization_id, reader=reader)
            if user_id is not None and project_scope != "exclude"
            else []
        )
        routine_access = None
        if user_id is not None and reader is not None and not for_model:
            ctx = reader
            if (
                ctx.user_id == user_id
                and ctx.organization_id == organization_id
                and PrincipalService.holds(ctx, Perm.RUNS_VIEW)
            ):
                grants = await visible_resource_ids(
                    self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_VIEW
                )
                routine_access = conversation_repo.RoutineLogAccess(
                    scope=PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW),
                    shared_agent_ids=frozenset(grants or ()),
                )
        items = await conversation_repo.get_conversations_by_user(
            self.db,
            user_id=user_id,
            organization_id=organization_id,
            skip=skip,
            limit=limit,
            search=search,
            agent_id=agent_id,
            include_archived=include_archived,
            archived_only=archived_only,
            sort_by=sort_by,
            sort_dir=sort_dir,
            # Flat recency opts out before paging; a client-side reorder would
            # still leave new chats behind old favourites on later pages.
            # Only where the list is the active one. A star survives archiving -
            # the thread is still one somebody cares about - but the band is the
            # active list's, and a band inside the archive would be a second
            # place to look for what archiving just moved (#929).
            #
            # `include_archived` is excluded for a second reason: that listing is
            # the mixed one `ChatContainer` uses to find the conversation somebody
            # has open, and enough old archived favourites at the top of it would
            # push the selected row off the first page.
            favourites_first_for=(
                None
                if not favourites_first or archived_only or include_archived or user_id is None
                else user_id
            ),
            participant_conversation_ids=participant_ids,
            visible_project_ids=project_ids,
            routine_access=routine_access,
            hide_api=hide_api,
            hide_channels=hide_channels,
            project_id=project_id,
            for_model=for_model,
            project_scope=project_scope,
            work_status=work_status,
        )
        total = await conversation_repo.count_conversations(
            self.db,
            user_id=user_id,
            organization_id=organization_id,
            search=search,
            agent_id=agent_id,
            include_archived=include_archived,
            archived_only=archived_only,
            participant_conversation_ids=participant_ids,
            visible_project_ids=project_ids,
            routine_access=routine_access,
            hide_api=hide_api,
            hide_channels=hide_channels,
            project_id=project_id,
            for_model=for_model,
            project_scope=project_scope,
            work_status=work_status,
        )
        await self.attach_agents(items)
        await self._attach_favourites(items, user_id=user_id)
        await self._attach_fork_origins(items, user_id=user_id)
        await self._attach_running(items)
        await self._attach_unread(items, user_id=user_id)
        return items, total

    async def attach_listing_state(
        self, conversations: Sequence[Conversation], *, user_id: UUID
    ) -> None:
        """What a sidebar row shows beyond the row: its agents, a run at work, an unseen answer.

        For a listing assembled elsewhere - the conversations shared with the
        reader - so its rows read the way the reader's own list does.
        """
        await self.attach_agents(conversations)
        await self._attach_running(conversations)
        await self._attach_unread(conversations, user_id=user_id)

    async def _attach_unread(
        self, conversations: Sequence[Conversation], *, user_id: UUID | None
    ) -> None:
        """Say, per row, whether it holds an answer this reader has not seen. One
        query for the page, and none for a listing with no reader - the admin one,
        where being read belongs to nobody in particular."""
        if not conversations:
            return
        unread = (
            set()
            if user_id is None
            else await conversation_repo.unread_ids(
                self.db,
                user_id=user_id,
                conversation_ids=[conversation.id for conversation in conversations],
            )
        )
        for conversation in conversations:
            conversation.unread = conversation.id in unread  # ty: ignore[missing-attribute]

    async def mark_read(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID,
        ctx: AuthContext | None = None,
        through: Collection[UUID] = (),
    ) -> None:
        """Record that this reader has the conversation open, so it is not unread.

        Checked as a read, as a favourite is: somebody a conversation was shared
        with reads it exactly as its owner does.
        """
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=ctx,
        )
        read_at = await conversation_repo.mark_read(
            self.db, user_id=user_id, conversation_id=conversation.id, through=through
        )
        if conversation.kind != "room":
            return
        reader = (await conversation_repo.users_by_id(self.db, [user_id])).get(user_id)
        if reader is not None:
            seen = ChatReader(**ChatPerson.of(reader).model_dump(), read_at=read_at)
            spawn_after_commit(
                self.db,
                chat_room.read(str(conversation.id), seen.model_dump(mode="json")),
                name="room-read",
            )

    async def _attach_running(self, conversations: Sequence[Conversation]) -> None:
        """Say, per row, since when a run has been at work in it, so a list can
        show the thread is busy. Set on the ORM object for the reason
        `attach_agents` is, and one query for the page."""
        if not conversations:
            return
        activity = await conversation_repo.running_activity(
            self.db, [conversation.id for conversation in conversations]
        )
        for conversation in conversations:
            current = activity.get(conversation.id)
            conversation.running_since = current.since if current else None  # ty: ignore[missing-attribute]
            conversation.running_run_ids = current.run_ids if current else []  # ty: ignore[missing-attribute]

    async def attach_agents(self, conversations: Sequence[Conversation]) -> None:
        """Name the agents that answered, on each row of a page.

        Set on the ORM object rather than returned alongside it, because the
        route serializes the row straight through the read schema. One query for
        the whole page - see the repository function it calls.

        A conversation can have several: the chat's picker can be changed
        mid-thread, and a transcript relabelled to whoever answered last would
        be a lie about every turn above it.
        """
        if not conversations:
            return
        by_conversation = await conversation_repo.agents_in_conversations(
            self.db, [conversation.id for conversation in conversations]
        )
        coding = await conversation_repo.coding_agents_in_conversations(
            self.db, [conversation.id for conversation in conversations]
        )
        for conversation in conversations:
            conversation.coding_agents = coding.get(conversation.id, [])  # ty: ignore[missing-attribute]
            conversation.agents = [  # ty: ignore[missing-attribute]
                ConversationAgent(
                    id=agent.id,
                    slug=agent.slug,
                    name=agent.name,
                    has_avatar=agent.has_avatar,
                    avatar_color=agent.avatar_color,
                )
                for agent in by_conversation.get(conversation.id, [])
            ]

    async def _attach_favourites(
        self, conversations: Sequence[Conversation], *, user_id: UUID | None
    ) -> None:
        """Say, per row, whether this reader has starred it.

        Set on the ORM object for the reason `attach_agents` is: the route
        serializes the row straight through the read schema. One query for the
        page, and none at all for a listing with no reader - the admin one,
        where a star belongs to nobody in particular and the column would be a
        different person's every request.
        """
        if not conversations:
            return
        starred = (
            set()
            if user_id is None
            else await conversation_repo.favourite_ids(
                self.db,
                user_id=user_id,
                conversation_ids=[conversation.id for conversation in conversations],
            )
        )
        for conversation in conversations:
            conversation.is_favourite = conversation.id in starred  # ty: ignore[missing-attribute]

    async def set_favourite(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID,
        favourite: bool,
        ctx: AuthContext | None = None,
    ) -> Conversation:
        """Star or unstar a conversation for one reader.

        Checked as a **read**, not a write: a star says where a thread sits in
        the starrer's own sidebar and changes nothing about the thread, so
        somebody a conversation was shared with may favourite it exactly as its
        owner may. `for_write` here would refuse the reader the feature is for.

        `ctx` travels for the same reason it does on every other read: without
        it `_may_read_trigger_log` answers false, and a trigger's run-log the
        caller may read through `runs:view` is one they could not star.
        """
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=ctx,
        )
        await conversation_repo.set_favourite(
            self.db, user_id=user_id, conversation_id=conversation.id, favourite=favourite
        )
        await self.attach_agents([conversation])
        conversation.is_favourite = favourite  # ty: ignore[missing-attribute]
        return conversation

    async def admin_list_with_users(
        self,
        *,
        skip: int = 0,
        limit: int = 50,
        search: str | None = None,
        user_id: UUID | None = None,
        agent_id: UUID | None = None,
        include_archived: bool = False,
        archived_only: bool = False,
        sort_by: str = "updated_at",
        sort_dir: str = "desc",
    ) -> AdminConversationList:
        rows, total = await conversation_repo.admin_list_with_users(
            self.db,
            skip=skip,
            limit=limit,
            search=search,
            user_id=user_id,
            agent_id=agent_id,
            include_archived=include_archived,
            archived_only=archived_only,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        by_conversation = await conversation_repo.agents_in_conversations(
            self.db, [conv.id for conv, _count, _email in rows]
        )
        coding = await conversation_repo.coding_agents_in_conversations(
            self.db, [conv.id for conv, _count, _email in rows]
        )
        items = [
            AdminConversationRead(
                id=conv.id,
                user_id=conv.user_id,
                title=conv.title,
                is_archived=conv.is_archived,
                message_count=msg_count,
                user_email=email,
                coding_agents=coding.get(conv.id, []),
                agents=[
                    ConversationAgent(
                        id=agent.id,
                        slug=agent.slug,
                        name=agent.name,
                        has_avatar=agent.has_avatar,
                        avatar_color=agent.avatar_color,
                    )
                    for agent in by_conversation.get(conv.id, [])
                ],
                created_at=conv.created_at,
                updated_at=conv.updated_at,
            )
            for conv, msg_count, email in rows
        ]
        return AdminConversationList(items=items, total=total)

    async def for_api_run(
        self,
        ctx: AuthContext,
        conversation_id: UUID | None,
        *,
        prompt: str,
    ) -> tuple[UUID, list[ModelMessage] | None]:
        """The conversation an API run files under, and what the model reads of it.

        A run that names none opens one for the key's issuer, labelled as opened
        over the API, so the next call can continue it and a workspace scoped to
        the conversation has one to be scoped to (#2122). A run that names one
        must name the caller's own, opened over the API, and the model reads its
        history the way a channel thread's is read - the recent window, or the
        summary and what came after it.

        Over the API only: a key that may run agents was never given the person's
        chats, and continuing one would hand their history to the model - and so
        to whoever holds the key - and write the key's run into a thread they
        were having in the console or a channel.

        Raises:
            NotFoundError: If the named conversation is unknown or not the caller's.
            BadRequestError: If it was not opened over the API.
        """
        if conversation_id is None:
            opened = await conversation_repo.create_conversation(
                self.db,
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                title=_api_title(prompt),
                origin="api",
            )
            return opened.id, None
        await self.check_api_conversation(ctx, conversation_id)
        return conversation_id, await self.model_history(
            conversation_id, limit=API_HISTORY_MESSAGES
        )

    async def check_api_conversation(self, ctx: AuthContext, conversation_id: UUID) -> None:
        """Authorize an API turn without reading the conversation's model history."""
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            for_write=True,
            include_favourite=False,
        )
        if conversation.origin != "api":
            raise refused_field(
                "conversation_id",
                "Only a conversation opened over the API can be continued over the API",
            )

    async def create_conversation(
        self,
        data: ConversationCreate,
    ) -> Conversation:
        """Create a new conversation."""
        if data.organization_id is None:
            raise BadRequestError(message="A conversation must belong to an organization")
        return await conversation_repo.create_conversation(
            self.db,
            organization_id=data.organization_id,
            user_id=data.user_id,
            title=data.title,
            project_id=data.project_id,
        )

    async def fork(
        self,
        conversation_id: UUID,
        *,
        message_id: UUID,
        organization_id: UUID,
        user_id: UUID,
        ctx: AuthContext,
    ) -> Conversation:
        """A new chat for the owner, holding this one's history up to one of its answers (#2762).

        The owner may fork their own chat, and a routine creator may fork its
        shared read-only history. A reader holding only a share, view or edit,
        cannot fork, and is told the conversation does not exist, as every other
        refusal here does. The fork stays in the source's project, so an owner
        who may no longer start chats there is refused rather than handed the
        project's history outside it.

        The answer must be an assistant turn of this conversation, and no run
        that wrote the history up to it may still be writing or waiting on a
        person: a parked call copied into the fork would wait there for ever,
        since no run in the fork can settle it.

        Raises:
            NotFoundError: If the conversation is unknown, not the caller's, or
                the message is not one of its answers.
            BadRequestError: If a run in the copied history has not finished, or
                the prefix exceeds 2,000 messages, 10,000 tool calls or 20 MiB.
            ConcurrentChangeError: If the source is busy; no partial fork remains.
        """
        source = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=ctx,
        )
        if source.user_id != user_id and not await self._owns_routine_log(source, user_id):
            raise NotFoundError(
                message="Conversation not found",
                details={"conversation_id": conversation_id},
            )
        answer = await conversation_repo.get_fork_point(self.db, message_id)
        if answer is None or answer.conversation_id != source.id or answer.role != "assistant":
            raise NotFoundError(
                message="Message not found",
                details={"conversation_id": conversation_id, "message_id": message_id},
            )
        try:
            async with lock_wait_within(self.db, wait_ms=1_000):
                return await self._fork_locked(source, answer, user_id=user_id, ctx=ctx)
        except DBAPIError as failed:
            if getattr(failed.orig, "sqlstate", None) not in {LOCK_NOT_AVAILABLE, "40P01"}:
                raise
            raise ConcurrentChangeError(
                message="This conversation is being updated. Try forking it again.",
                details={"conversation_id": conversation_id},
            ) from failed

    async def _fork_locked(
        self, source: Conversation, answer: Message, *, user_id: UUID, ctx: AuthContext
    ) -> Conversation:
        """Authorize and copy the current locked prefix within one bounded transaction."""
        counts = await conversation_repo.lock_fork_history(
            self.db,
            source=source,
            through=answer,
            message_limit=MAX_FORK_MESSAGES,
            tool_call_limit=MAX_FORK_TOOL_CALLS,
        )
        if counts is None:
            raise NotFoundError(message="Message not found", details={"message_id": answer.id})
        if source.project_id is not None:
            # Imported here: the project service builds on this one.
            from app.services.project import ProjectService

            await ProjectService(self.db).check_can_start(ctx, source.project_id)
        if counts.messages > MAX_FORK_MESSAGES or counts.tool_calls > MAX_FORK_TOOL_CALLS:
            raise BadRequestError(
                message="This conversation is too large to fork",
                details={
                    "max_messages": MAX_FORK_MESSAGES,
                    "max_tool_calls": MAX_FORK_TOOL_CALLS,
                },
            )
        runs = await conversation_repo.run_ids_through(
            self.db, conversation_id=source.id, ordinal=answer.ordinal
        )
        unfinished = sorted(
            outcome.status
            for outcome in (await conversation_repo.run_outcomes(self.db, runs)).values()
            if outcome.status in _UNFINISHED_RUN
        )
        if unfinished:
            raise BadRequestError(
                message="A run in this history is still being written or waits on a decision - fork it once it has finished",
                details={"message_id": answer.id, "run_status": unfinished[0]},
            )
        # The row holds the latest checklist, not a version per answer. Carry it
        # only where it cannot reveal later work or replace an earlier plan.
        if source.plan_items is not None and await conversation_repo.has_message_after(
            self.db, source_id=source.id, ordinal=answer.ordinal
        ):
            raise BadRequestError(
                message="Fork the latest answer to preserve this conversation's checklist",
                details={"conversation_id": source.id, "message_id": answer.id},
            )
        if await conversation_repo.has_fork_visual_images(
            self.db, source_id=source.id, ordinal=answer.ordinal
        ):
            raise BadRequestError(
                message="Fork before drawings with stored images; their image files cannot be copied",
                details={"message_id": answer.id},
            )
        payload_bytes = await conversation_repo.fork_payload_bytes(
            self.db, source_id=source.id, ordinal=answer.ordinal
        )
        if payload_bytes > MAX_FORK_BYTES:
            raise BadRequestError(
                message="This conversation is too large to fork",
                details={"max_bytes": MAX_FORK_BYTES},
            )
        summary, copy_bytes, copy_summary = await self._restore_fork_summary(
            source, answer, payload_bytes=payload_bytes
        )
        copy_bytes += FORK_CONVERSATION_RESERVATION_BYTES + FORK_ROW_RESERVATION_BYTES * (
            counts.messages + counts.tool_calls
        )
        volume = await conversation_repo.retained_fork_volume(
            self.db, organization_id=source.organization_id, user_id=user_id
        )
        if (
            volume.member_bytes + copy_bytes > MAX_MEMBER_FORK_BYTES
            or volume.organization_bytes + copy_bytes > MAX_ORGANIZATION_FORK_BYTES
        ):
            raise BadRequestError(
                message="Fork copy storage limit reached. Delete unused forks before creating another.",
                details={
                    "max_member_bytes": MAX_MEMBER_FORK_BYTES,
                    "max_organization_bytes": MAX_ORGANIZATION_FORK_BYTES,
                },
            )
        fork = await conversation_repo.fork_conversation(
            self.db,
            source=source,
            through=answer,
            owner_user_id=user_id,
            restored_summary=summary,
            copy_bytes=copy_bytes,
            copy_summary=copy_summary,
        )
        # Its owner made it a moment ago: it holds nothing they have not seen.
        await conversation_repo.mark_read(self.db, user_id=user_id, conversation_id=fork.id)
        await self._attach_fork_origins([fork], user_id=user_id)
        return fork

    async def _restore_fork_summary(
        self, source: Conversation, answer: Message, *, payload_bytes: int
    ) -> tuple[dict[str, JsonValue] | None, int, bool]:
        """Inline source media before any insert; a failed restore refuses the copy."""
        summary = await conversation_repo.fork_summary(
            self.db, source_id=source.id, ordinal=answer.ordinal
        )
        if summary is None:
            return None, payload_bytes, False
        if await self._has_shared_history(source):
            # A fork can become private, so it must not preserve a shared source's
            # legacy checkpoint containing another participant's private tool data.
            return None, payload_bytes - summary.stored_bytes, False
        try:
            checkpoint = HistoryCheckpoint.model_validate(summary.messages)
        except ValidationError:
            return None, payload_bytes - summary.stored_bytes, False
        try:
            _require_restorable_media_markers(checkpoint.messages)
            store = BoundedOrganizationMediaStore(
                source.organization_id,
                source.id,
                max_bytes=MAX_FORK_BYTES - payload_bytes + summary.stored_bytes,
                max_reads=MAX_FORK_MEDIA_READS,
            )
            async with asyncio.timeout(FORK_MEDIA_TIMEOUT):
                restored = await restore_media(checkpoint.messages, media_store=store)
                # Escape literal marker-shaped caller data again: replay walks
                # this stored snapshot once more. The unreachable threshold
                # keeps every restored byte inline and never writes a blob.
                restored = _STORED_MESSAGES.validate_python(
                    await externalize_media(
                        restored,
                        media_store=store,
                        threshold_bytes=2**63 - 1,
                    )
                )
            checkpoint.messages = restored
            restored_checkpoint = checkpoint.model_dump(mode="json")
            size = len(json.dumps(restored_checkpoint, ensure_ascii=False).encode("utf-8"))
            if payload_bytes - summary.stored_bytes + size > MAX_FORK_BYTES:
                raise MediaReadLimitError("Restored summary exceeds the copy budget")
            stored_size = await conversation_repo.fork_summary_bytes(self.db, restored_checkpoint)
            if payload_bytes - summary.stored_bytes + stored_size > MAX_FORK_BYTES:
                raise MediaReadLimitError("Stored summary exceeds the copy budget")
        except (ValueError, OSError, TimeoutError) as failed:
            # No clone rows exist yet. Never persist unresolved markers as a
            # successful fork, or log the marker/payload in the public error.
            raise BadRequestError(
                message="This conversation's summary cannot be copied within the fork limits",
                details={"max_bytes": MAX_FORK_BYTES, "max_media_references": MAX_FORK_MEDIA_READS},
            ) from failed
        return restored_checkpoint, payload_bytes - summary.stored_bytes + stored_size, True

    async def _attach_fork_origins(
        self, conversations: Sequence[Conversation], *, user_id: UUID | None
    ) -> None:
        """Say, per row, which conversation it was forked from - to its owner alone.

        Set on the ORM object for the reason `_attach_favourites` is. A reader who
        does not own both the fork and its source gets nothing, so sharing a fork
        does not name the conversation it came from.
        """
        sources = {
            conversation.id: conversation.forked_from_conversation_id
            for conversation in conversations
            if conversation.forked_from_conversation_id is not None
            and user_id is not None
            and conversation.user_id == user_id
        }
        titles = (
            await conversation_repo.owned_titles(
                self.db, owner_id=user_id, conversation_ids=set(sources.values())
            )
            if sources and user_id is not None
            else {}
        )
        for conversation in conversations:
            source_id = sources.get(conversation.id)
            conversation.forked_from = (  # ty: ignore[missing-attribute]
                None
                if source_id is None or source_id not in titles
                else ConversationForkOrigin(
                    conversation_id=source_id,
                    message_id=conversation.forked_from_message_id,
                    title=titles[source_id],
                )
            )

    async def update_conversation(
        self,
        conversation_id: UUID,
        data: ConversationUpdate,
        *,
        organization_id: UUID,
        user_id: UUID | None = None,
    ) -> Conversation:
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            for_write=True,
        )
        update_data = writable(data, over=Conversation)
        return await conversation_repo.update_conversation(
            self.db,
            db_conversation=conversation,
            update_data=update_data,
            # Marking a chat To do or Done files it; nobody did anything in it.
            keep_activity=bool(update_data) and update_data.keys() <= _NOT_ACTIVITY,
        )

    async def archive_conversation(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID | None = None,
    ) -> Conversation:
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            for_write=True,
        )
        return await conversation_repo.archive_conversation(self.db, db_conversation=conversation)

    async def lock_for_deletion(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID,
        ctx: AuthContext,
    ) -> Conversation:
        """Authorize, lock the tenant-scoped parent, then reauthorize before purging children."""
        await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            for_write=True,
            include_favourite=False,
            ctx=ctx,
        )
        locked = await conversation_repo.lock_for_deletion(
            self.db, conversation_id=conversation_id, organization_id=organization_id
        )
        if locked is None:
            raise NotFoundError(
                message="Conversation not found", details={"conversation_id": str(conversation_id)}
            )
        return await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            for_write=True,
            include_favourite=False,
            ctx=ctx,
        )

    async def delete_conversation(
        self,
        conversation_id: UUID,
        *,
        organization_id: UUID,
        user_id: UUID | None = None,
        ctx: AuthContext | None = None,
    ) -> bool:
        """Delete one thread, its turns, and the files that arrived with them.

        `user_id` is what makes this self-service: a person deletes their own
        chat history without an administrator, and the ownership check is inside
        `get_conversation` rather than at the route, so every caller gets it
        (FA-015).

        **The attachments' bytes are unlinked, and they were not.**
        `chat_files.message_id` is `ON DELETE CASCADE` from `messages`, which
        cascades from `conversations` - so deleting a thread removed every row
        that named a file and left the file itself on disk: personal data kept
        after somebody asked for it to be deleted, and reachable by nothing
        (#1421). The paths are read before the delete, because afterwards there
        is nothing left to read them from.

        The unlink is handed to `spawn_after_commit` for the reason #1293 gives:
        an unlink before the commit is undone by a rollback as a file already
        gone, leaving a restored row pointing at nothing.
        """
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            for_write=True,
            include_favourite=False,
            ctx=ctx,
        )
        await personal_data_repo.unlink_dataset_cases_from_conversation(
            self.db, conversation_id, organization_id=organization_id
        )
        await self.forget_stored_files(organization_id, [conversation_id])
        await conversation_repo.delete_conversation(self.db, db_conversation=conversation)
        return True

    async def forget_stored_files(
        self, organization_id: UUID, conversation_ids: Sequence[UUID]
    ) -> None:
        """Delete, once the transaction commits, what these threads keep outside the database.

        Their attachments, the media their agents generated, and what the
        `media` capability offloaded out of their compacted history.

        Called before the threads are deleted: the attachments' paths are read
        from rows that cascade away with them - see :meth:`delete_conversation`.
        """
        attachments = [
            path
            for conversation_id in conversation_ids
            for path in await personal_data_repo.attachment_paths_in(self.db, conversation_id)
        ]
        # And the images, speech and video its agents generated (#2310). Their
        # rows go now, in this transaction, with a job queued beside them for
        # the bytes - the rows are their only record, so the unlink must not be
        # lost to a restart the way a spawned task can be.
        await GeneratedMediaService(self.db).forget_conversations(organization_id, conversation_ids)
        if attachments:
            spawn_after_commit(
                self.db,
                delete_files_best_effort(attachments),
                name="delete-conversation-attachments",
            )
        # And whatever the `media` capability offloaded out of a thread's
        # compacted history. Those objects are content-addressed, so nothing
        # records that they are still referenced - the thread's own prefix is
        # their lifetime, and this is where it ends (#55).
        for conversation_id in conversation_ids:
            spawn_after_commit(
                self.db,
                delete_prefix_best_effort(prefix_for(organization_id, conversation_id)),
                name="delete-conversation-media",
            )

    async def get_message(self, message_id: UUID) -> Message:
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if not message:
            raise NotFoundError(
                message="Message not found",
                details={"message_id": str(message_id)},
            )
        return message

    async def transcript(
        self,
        conversation_id: UUID,
        *,
        skip: int = 0,
        limit: int = 100,
        latest: bool = False,
        before: UUID | None = None,
        organization_id: UUID,
        include_tool_calls: bool = False,
        user_id: UUID | None = None,
        ctx: AuthContext | None = None,
        for_model: bool = False,
    ) -> tuple[list[Message | MessageRead], int, ConversationCost | None, bool]:
        """One conversation's messages and its cost, for a reader allowed to see them.

        `organization_id` keeps this out of another tenant's transcript;
        `user_id` keeps it out of a colleague's. Both are needed: the tenant
        check alone still lets any member of the organization read any
        conversation in it, which is not what `GET /conversations/{id}` does
        one route above.

        When `user_id` is given the messages are also enriched with that
        reader's rating - a second job for one argument, and the reason its
        authorizing half was missed for so long.

        The page and the cost share one authorization: on a channel thread each
        `get_conversation` can ask the platform whether the reader is still in
        the room.

        `for_model` omits refused turns before pagination and removes quoted
        reply excerpts and the names chat accounts gave themselves; the console
        keeps its complete transcript.

        The cost is summed over every turn, not over the page asked for, and is
        `None` where nothing in the thread was ever measured. The last field says
        whether the device's offline copy needs Rooms enabled.
        """
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=ctx,
        )
        items = await conversation_repo.get_messages_by_conversation(
            self.db,
            conversation_id,
            skip=skip,
            limit=limit,
            include_tool_calls=include_tool_calls,
            latest=latest,
            before=before,
            for_model=for_model,
            fresh=for_model,
        )
        total = await conversation_repo.count_messages(
            self.db, conversation_id, for_model=for_model
        )
        await self._attach_senders(items, conversation)
        if for_model:
            return (
                await self.shown_calls([_for_a_model(msg) for msg in items], ctx),
                total,
                await self._cost(conversation_id),
                conversation.requires_rooms,
            )
        await self.attach_authors(items)
        await self._attach_replies(items)
        if items and user_id is not None and getattr(conversation, "kind", "chat") == "room":
            await self._apply_room_hides(items, user_id)
        if include_tool_calls:
            await self._attach_decisions(items, organization_id=organization_id)
        outcomes = await conversation_repo.run_outcomes(
            self.db, {msg.run_id for msg in items if msg.run_id is not None}
        )
        cost = await self._cost(conversation_id)
        if user_id is not None and items:
            message_ids = [msg.id for msg in items]
            user_ratings = await message_rating_repo.get_user_ratings_for_messages(
                self.db, message_ids=message_ids, user_id=user_id
            )
            rating_counts = await message_rating_repo.get_rating_counts_for_messages(
                self.db, message_ids=message_ids
            )

            reactions = await reactions_by_message(self.db, message_ids, user_id)

            enriched: list[Message | MessageRead] = []
            for msg in items:
                msg_schema = MessageRead.model_validate(msg)
                msg_schema.user_rating = user_ratings.get(msg.id)
                msg_schema.rating_count = rating_counts.get(msg.id)
                if not msg_schema.room_removed:
                    msg_schema.reactions = reactions.get(msg.id, [])
                # So a turn a run was stopped mid-way through can say so. Without
                # it a cancelled run's half-written answer reads exactly like a
                # complete one, and the reader believes the agent finished.
                outcome = outcomes.get(msg.run_id) if msg.run_id else None
                msg_schema.run_status = outcome.status if outcome else None
                msg_schema.run_error = (
                    stored_failure_summary(outcome.error)
                    if outcome and outcome.status == "failed"
                    else None
                )
                msg_schema.run_waiting_reason = (
                    still_waiting_reason(outcome.status, outcome.error) if outcome else None
                )
                msg_schema.run_duration_ms = outcome.duration_ms if outcome else None
                msg_schema.run_started_at = outcome.started_at if outcome else None
                # The last question may outlive the writer that held its reply.
                # This display-only view never enters history used by a model.
                if (
                    not for_model
                    and msg is items[-1]
                    and msg_schema.role == "user"
                    and msg_schema.run_id is not None
                    and outcome
                    and (outcome.status == "running" or outcome.error == REAPED_ERROR)
                ):
                    msg_schema.run_step_names = await live_turn.recent_steps(
                        conversation_id, msg_schema.run_id
                    )
                enriched.append(msg_schema)
            return await self.shown_calls(enriched, ctx), total, cost, conversation.requires_rooms
        return await self.shown_calls(list(items), ctx), total, cost, conversation.requires_rooms

    async def as_read(
        self, conversation: Conversation, ctx: AuthContext | None
    ) -> ConversationReadWithMessages:
        """A conversation loaded with its messages, each call as this reader may see it."""
        read = ConversationReadWithMessages.model_validate(conversation)
        shown = await self.shown_calls(read.messages, ctx)
        return read.model_copy(
            update={
                "messages": [
                    item if isinstance(item, MessageRead) else MessageRead.model_validate(item)
                    for item in shown
                ]
            }
        )

    async def shown_calls(
        self, items: Sequence[Message | MessageRead], ctx: AuthContext | None
    ) -> list[Message | MessageRead]:
        """Each message's tool calls as this reader may see them (:mod:`app.services.tool_visibility`).

        A message with no hidden call is returned as it was, so the common
        transcript costs no access lookup.
        """
        # The registry imports this module.
        from app.services.agent_registry import AgentRegistryService

        sees: dict[UUID | None, bool] = {}
        shown: list[Message | MessageRead] = []
        for item in items:
            if not any(call.ui_visibility for call in _loaded_calls(item)):
                shown.append(item)
                continue
            if item.agent_id not in sees:
                sees[item.agent_id] = ctx is not None and await AgentRegistryService(
                    self.db
                ).may_see_hidden_calls(ctx, item.agent_id)
            message = item if isinstance(item, MessageRead) else MessageRead.model_validate(item)
            shown.append(
                message.model_copy(
                    update={
                        "tool_calls": view_tool_calls(
                            message.tool_calls, may_see_hidden=sees[item.agent_id]
                        )
                    }
                )
            )
        return shown

    async def _cost(self, conversation_id: UUID) -> ConversationCost | None:
        """The thread's totals. Unscoped: the caller must have authorized the read."""
        totals = await conversation_repo.conversation_cost(self.db, conversation_id)
        if totals is None:
            return None
        input_tokens, output_tokens, cost_usd, cost_is_partial = totals
        return ConversationCost(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            cost_is_partial=cost_is_partial,
        )

    async def add_message(
        self,
        conversation_id: UUID,
        data: MessageCreate,
        *,
        organization_id: UUID,
        user_id: UUID | None = None,
        run_id: UUID | None = None,
        agent_turn: bool = False,
        impersonated: bool = False,
    ) -> Message:
        """Append one message into a conversation in `organization_id`.

        Required, and for the sharper reason: this writes. Without a tenant,
        any signed-in caller could append a turn - including one with
        `role: "assistant"` - to any conversation in the deployment, and it
        would render to its owner as the agent's own words. That is not a
        possibility any more: the tenant is a `UUID` on every read and write
        here, and the sentinel that used to spell "no tenant check, on purpose"
        went with the deployment-wide conversation browser, its only caller.

        `user_id` narrows that to the owner, somebody the conversation was
        shared with or, on a thread with no owner, somebody who spoke in it -
        `_may_write`, not `_may_read`, because a `role: "assistant"`
        turn appended by a room's participant is read as the agent's own words by
        everybody in the thread and by the model on the next turn. It is optional
        because one caller has no user to check: the assistant turn is written by
        the agent, after `persist_user_turn` has already resolved the same
        conversation for the person who asked.

        `run_id` is a keyword rather than a field on `MessageCreate` because
        that schema is bound from a request body. A run id taken from a caller
        would put their words in another organization's run transcript - the
        route scopes the conversation, and a bare id carries nothing to scope.
        Only the runner knows which run produced a turn, and only the runner
        passes this.

        An archived conversation is closed to new messages: archiving is the
        user saying "this thread is finished", and a message appended afterwards
        would silently reopen it.
        """
        conversation = await self.get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            for_write=True,
            turn=data.role == "user",
            include_favourite=False,
        )
        if conversation.is_archived:
            raise BadRequestError(
                message="Conversation is archived",
                details={"conversation_id": str(conversation_id)},
            )
        if (
            user_id is not None
            and not agent_turn
            and getattr(conversation, "kind", "chat") == "room"
        ):
            # Room messages need their own delivery, mention and reply checks.
            # Only the agent runner persists its prompt through this path.
            raise BadRequestError(
                message="Post messages through the room",
                details={"conversation_id": str(conversation_id)},
            )
        if user_id is not None and data.role != "user" and conversation.project_id is not None:
            # A project's chat is read by the whole project, and the model reads
            # it back as its own words: an agent's turn written by a person would
            # be a fabricated answer everybody else trusts. The runs write those,
            # with no person behind the call.
            raise refused_field("role", "In a project's chat, write your own turns only")
        if (
            run_id is None
            and data.parts
            and any(part.file_source is not None for part in data.parts)
        ):
            raise refused_field("parts.file_source", "File origins are recorded by the runner")
        if user_id is not None and any(
            part.author_user_id is not None or part.author_name is not None
            for part in data.parts or []
        ):
            raise refused_field("parts.author_user_id", "The server records who wrote an addition")
        quoted: UUID | None = None
        passage: str | None = None
        if data.reply_to_message_id is not None:
            if data.quoted_excerpt and getattr(conversation, "kind", "chat") == "room":
                # Serialize passage validation and insertion with room withdrawal.
                await room_repo.lock(self.db, conversation.id, organization_id=organization_id)
            answered = await conversation_repo.get_message_by_id(self.db, data.reply_to_message_id)
            if answered is None or answered.conversation_id != conversation.id:
                raise refused_field(
                    "reply_to_message_id", "Reply to a message in this conversation"
                )
            passage = accepted_passage(answered, data.quoted_excerpt)
            if getattr(conversation, "kind", "chat") == "room":
                quoted = quoted_reply(answered)
                data = data.model_copy(update={"reply_to_message_id": thread_root(answered)})
        elif data.quoted_excerpt:
            raise refused_field(
                "quoted_excerpt", "Quote a passage of the message this turn answers"
            )
        message = await conversation_repo.create_message(
            self.db,
            conversation_id=conversation_id,
            role=data.role,
            content=data.content,
            client_message_id=data.client_message_id,
            thinking=data.thinking,
            # JSONB needs JSON-compatible values, including file origin UUIDs.
            # Keep empty fields omitted so stored parts retain their compact shape.
            parts=(
                None
                if data.parts is None
                else [part.model_dump(mode="json", exclude_none=True) for part in data.parts]
            ),
            # Which model wrote a turn is the runner's to say: the nightly look reads
            # it as proof that a prompt whose run is gone reached one (#2746).
            model_name=data.model_name if user_id is None else None,
            tokens_used=data.tokens_used,
            # Every field the schema carries, and the two at the end were being
            # dropped here: `persist_assistant_turn` built them, the model documents
            # why they are per-message, and this call did not forward them - so every
            # assistant row in the database had a null agent and a null version, and
            # a reloaded transcript could not say who said what or under which
            # instructions. A partial forward is the failure mode this shape invites,
            # which is why it is now all of them.
            input_tokens=data.input_tokens,
            output_tokens=data.output_tokens,
            cache_read_tokens=data.cache_read_tokens,
            cache_write_tokens=data.cache_write_tokens,
            cost_usd=data.cost_usd,
            cost_is_partial=data.cost_is_partial,
            # The runner's to say, like the model: a person's own turn carries none.
            partial_reason=data.partial_reason if user_id is None else None,
            context_used_tokens=data.context_used_tokens,
            agent_id=data.agent_id,
            agent_version_id=data.agent_version_id,
            run_id=run_id,
            # Whose words these are: in a project's chat, not always the owner's.
            author_user_id=user_id if data.role == "user" else None,
            reply_to_message_id=data.reply_to_message_id,
            quoted_message_id=quoted,
            quoted_excerpt=passage,
        )

        from app.services.change_feed import announce_conversation

        announce_conversation(
            self.db,
            organization_id=organization_id,
            conversation_id=conversation_id,
            actor_user_id=user_id,
        )

        if data.role == "assistant" and run_id is not None and data.content.strip():
            # Only IDs cross the commit boundary; a failed transcript write must
            # not start a paid suggestion request for an answer nobody can read.
            from app.services.follow_ups import queue_next_steps

            queue_next_steps(self.db, message.id, organization_id, impersonated=impersonated)
        return message

    async def delete_message(self, message_id: UUID) -> bool:
        deleted = await conversation_repo.delete_message(self.db, message_id)
        if not deleted:
            raise NotFoundError(
                message="Message not found",
                details={"message_id": str(message_id)},
            )
        return True

    async def get_tool_call(self, tool_call_id: UUID) -> ToolCall:
        tool_call = await conversation_repo.get_tool_call_by_id(self.db, tool_call_id)
        if not tool_call:
            raise NotFoundError(
                message="Tool call not found",
                details={"tool_call_id": str(tool_call_id)},
            )
        return tool_call

    async def start_tool_call(
        self,
        message_id: UUID,
        data: ToolCallCreate,
        *,
        parked: bool = False,
        awaiting_answer: bool = False,
        mcp_connection_id: UUID | None = None,
        tool_id: str | None = None,
        presentation_kind: Literal["draft", "generic", "platform"] | None = None,
        ui_visibility: str | None = None,
        mcp_app: Mapping[str, Any] | None = None,
        script_calls: ScriptCalls | None = None,
    ) -> ToolCall:
        """Write one tool call under a message.

        `parked` is a keyword rather than a field on `ToolCallCreate` for the
        reason `MessageCreate` carries no `run_id`: the schema is bindable from
        a request body, and whether a call is awaiting a person is the runner's
        fact, not a caller's claim - as is `mcp_connection_id`, the organization
        MCP connection that served the call. `awaiting_answer` distinguishes
        parked questions from approvals without relying on an exposed tool name.
        `mcp_app` is the page record the toolset kept for the call (#3450), the
        runner's too: it names the connection the page is read through.
        `script_calls`, what a `run_code` script called, is the runner's record too.
        """
        await self.get_message(message_id)
        return await conversation_repo.create_tool_call(
            self.db,
            message_id=message_id,
            tool_call_id=data.tool_call_id,
            tool_name=data.tool_name,
            args=data.args,
            started_at=data.started_at or datetime.now(UTC),
            status=parked_status(data.tool_name, awaiting_answer=awaiting_answer)
            if parked
            else "running",
            mcp_connection_id=mcp_connection_id,
            tool_id=tool_id,
            presentation_kind=presentation_kind,
            ui_visibility=ui_visibility,
            mcp_app=mcp_app,
            script_calls=script_calls,
        )

    async def complete_tool_call(
        self,
        tool_call_id: UUID,
        data: ToolCallComplete,
    ) -> ToolCall:
        tool_call = await self.get_tool_call(tool_call_id)
        return await conversation_repo.complete_tool_call(
            self.db,
            db_tool_call=tool_call,
            result=data.result,
            completed_at=data.completed_at or datetime.now(UTC),
            success=data.success,
        )

    async def room_uploads(
        self, file_ids: list[str], *, user_id: UUID, organization_id: UUID
    ) -> list[ChatFile]:
        """Only this member's uploads from this organization may enter a room."""
        if len(file_ids) > 20 or len(set(file_ids)) != len(file_ids):
            raise BadRequestError(message="Select up to 20 distinct attachments")
        files = await self.list_attached_files(file_ids, user_id=user_id)
        if any(
            row.organization_id != organization_id or row.source_embed_id is not None
            for row in files
        ):
            raise NotFoundError(message="Attachment unavailable in this room")
        return files

    async def link_files_to_message(
        self, message_id: UUID, file_ids: list[str], *, user_id: UUID
    ) -> None:
        """Attach `user_id`'s own unlinked files to a message, refusing anything else.

        The ids come off a socket payload, so each must resolve to the caller's
        own *unlinked* row: a foreign id would render another user's filename in
        this conversation and silently pull the file off the message it already
        hangs on (#706). Refused, never narrowed - a turn that quietly dropped an
        attachment would read as an agent ignoring the file it was asked about.
        A file that is not the caller's answers exactly like one that does not
        exist, so an id cannot be probed for whether it is taken. An id that is
        not a UUID at all is refused the same loud way: a `ValueError` here used
        to fall into the caller's infrastructure net and resurface a step later
        as a generic failed turn, after the message had already been persisted.
        """
        ids, malformed = _file_uuids(file_ids)
        if malformed:
            raise BadRequestError(message="Invalid file id", details={"file_ids": malformed})
        if not ids:
            return
        rows = await chat_file_repo.get_many(self.db, ids, user_id=user_id)
        found = {row.id for row in rows}
        missing = sorted(fid for fid in set(ids) if fid not in found)
        if missing:
            raise NotFoundError(message="File not found", details={"file_ids": missing})
        taken = sorted(row.id for row in rows if row.message_id is not None)
        if taken:
            raise BadRequestError(
                message="File is already attached to a message",
                details={"file_ids": taken},
            )
        await check_chat_files(self.db, rows, message_id=message_id)
        linked = await chat_file_repo.link_to_message(
            self.db, message_id=message_id, file_ids=ids, user_id=user_id
        )
        if linked != len(set(ids)):
            # The read above and the UPDATE are two statements, so a concurrent
            # turn naming the same file can take a row between them; the count
            # is what turns that race into the same refusal instead of a message
            # that quietly lost its attachment (#706).
            raise BadRequestError(
                message="File is already attached to a message",
                details={"file_ids": sorted(set(ids))},
            )

    async def list_turn_attachments(
        self, message_id: UUID | None, file_ids: list[str], *, user_id: UUID
    ) -> list[Any]:
        """This turn's attachments: the caller's own files among `file_ids` that
        are linked to this turn's message or still unlinked (#1756).

        The run's own load path, distinct from `list_attached_files`: that one
        validates a *fresh* submission and refuses an already-linked id, which is
        exactly what the turn's files are once `persist_user_turn` has linked them.
        Loaded by id (the primary key) and scoped to the caller (#706). A file a
        best-effort `link_files_to_message` left unlinked is still read, so a
        transient link failure does not silently drop the turn's attachments; a
        file already on a *different* message is skipped - `persist_user_turn`
        refuses to re-link one, so it never reaches here.

        `message_id` is None when `persist_user_turn` swallowed a write failure and
        wrote no prompt row: only the caller's still-unlinked uploads then match, so
        the files still reach the model rather than being dropped (#1654 review).
        """
        ids, _ = _file_uuids(file_ids)
        rows = await chat_file_repo.get_many(self.db, ids, user_id=user_id)
        kept = [row for row in rows if row.message_id in (message_id, None)]
        kept.sort(key=lambda row: row.created_at)
        return kept

    async def list_attached_files(self, file_ids: list[str], *, user_id: UUID) -> list[ChatFile]:
        """The caller's rows behind the ids a client sent; anybody else's resolve to nothing (#706).

        The ids come off an untyped socket payload, so one that is not a UUID is
        refused as validation naming `file_ids` - the same loud refusal
        `link_files_to_message` gives. A bare `UUID()` here raised a `ValueError`
        that the turn handler caught in its infrastructure net and resurfaced a
        step later as a generic failed turn, logged as a server error.
        """
        ids, malformed = _file_uuids(file_ids)
        if malformed:
            raise BadRequestError(message="Invalid file id", details={"file_ids": malformed})
        rows = await chat_file_repo.get_many(self.db, ids, user_id=user_id)
        # Every requested id has to resolve to a row of theirs that nothing has
        # claimed yet. Returning only what matched ran the turn on silently
        # partial input - billed, answered, and missing the document the caller
        # believed it had sent - and an already-linked file was worse: the model
        # received it while `_attach` updated no row, so the new turn could not
        # show the file it had actually used (#936).
        by_id = {row.id: row for row in rows}
        unknown = [str(file_id) for file_id in ids if file_id not in by_id]
        claimed = [str(row.id) for row in rows if row.message_id is not None]
        if unknown or claimed:
            raise BadRequestError(
                message="Those files cannot be attached to this message",
                details={"unknown": unknown, "already_attached": claimed},
            )
        return rows


def _a_persons_turn(message: Message) -> bool:
    """A turn somebody typed in the console - not an answer, not a chat account's."""
    return message.role == "user" and getattr(message, "channel_identity_id", None) is None


def _for_a_model(message: Message) -> MessageRead:
    """A row without the excerpt it quotes or the name a chat account gave itself."""
    read = MessageRead.model_validate(message)
    added = read.steered_by and [by.model_copy(update={"author": None}) for by in read.steered_by]
    return read.model_copy(update={"reply_to": None, "steered_by": added})


def _account_as_author(account: ChannelIdentity, linked: Collection[UUID]) -> MessageAuthor:
    """The chat account as a reader gets it, with its owner's id only for one of `linked`."""
    author = MessageAuthor.model_validate(account)
    return author if account.user_id in linked else author.model_copy(update={"user_id": None})


_EXCERPT_CHARS = 280
"""How much of a replied-to message is quoted to the model and above the reply."""

_REPLY_MARKDOWN = MarkdownIt("commonmark").enable(["strikethrough", "table"]).use(tasklists_plugin)
# The console draws a bare `[N]` as a citation badge showing N. A selection
# across that badge therefore quotes N, not the Markdown marker.
_SHOWN_CITATION = re.compile(r"\[(\d{1,3})\](?![\(:])")
# remark-gfm draws both `~text~` and `~~text~~` as strikethrough. markdown-it's
# strikethrough rule only accepts the doubled marker, so a selected passage from
# the console can lose the single tildes the stored answer still has.
_SHOWN_STRIKE = re.compile(r"~~([^~\n]+?)~~|(?<!~)~([^~\n]+?)~(?!~)")


def _shown_strike(text: str) -> str:
    return _SHOWN_STRIKE.sub(lambda match: match.group(1) or match.group(2) or "", text)


def _quote(answered: Message, author: User | None, excerpt: str | None = None) -> MessageReplyRef:
    if answered.room_removed:
        excerpt = None
    return MessageReplyRef(
        message_id=answered.id,
        role=answered.role,
        excerpt="" if answered.room_removed else excerpt or _excerpt(answered.content),
        passage=excerpt is not None,
        sender=ChatPerson.of(author) if author is not None else getattr(answered, "sender", None),
        author=getattr(answered, "author", None),
        agent_id=answered.agent_id,
    )


def _excerpt(text: str) -> str:
    """A message as one short line: its whitespace folded, its tail cut."""
    flat = " ".join(text.split())
    return flat if len(flat) <= _EXCERPT_CHARS else f"{flat[:_EXCERPT_CHARS]}…"


def _holds(source: str, passage: str) -> bool:
    needle = " ".join(passage.split())
    if len(passage) == QUOTED_EXCERPT_MAX_CHARS and needle.endswith("…"):
        needle = needle[:-1]
    if not needle:
        return False
    folded_source = " ".join(source.split())
    if needle in folded_source:
        return True
    shown_source = " ".join(_SHOWN_CITATION.sub(r"\1", folded_source).split())
    if needle in shown_source:
        return True
    if needle in " ".join(_shown_strike(shown_source).split()):
        return True
    rendered = " ".join(
        "".join(
            " " if child.type in {"softbreak", "hardbreak"} else child.content
            for child in token.children or []
            if child.type in {"text", "code_inline", "softbreak", "hardbreak"}
        )
        if token.type == "inline"
        else token.content
        for token in _REPLY_MARKDOWN.parse(source)
        if token.type in {"inline", "fence", "code_block"}
    )
    folded = " ".join(rendered.split())
    if needle in folded:
        return True
    shown = " ".join(_SHOWN_CITATION.sub(r"\1", folded).split())
    if needle in shown:
        return True
    return needle in " ".join(_shown_strike(shown).split())


def accepted_passage(answered: Message, excerpt: str | None) -> str | None:
    """The passage to keep on the reply, or `None` when the whole message is quoted."""
    if excerpt is None or not excerpt.strip():
        return None
    said = _said(answered)
    if said == REFUSED_TURN or answered.room_removed:
        raise refused_field("quoted_excerpt", "A refused or removed message cannot be quoted")
    if not _holds(said, excerpt):
        raise refused_field("quoted_excerpt", "Quote a passage from the answered message")
    return excerpt


def _stored_passage(message: Message, target: UUID) -> str | None:
    """The passage this reply stored, when `target` is the message it quoted."""
    stored = getattr(message, "quoted_excerpt", None)
    if not isinstance(stored, str) or not stored:
        return None
    quoted = getattr(message, "quoted_message_id", None)
    answered = quoted if quoted is not None else getattr(message, "reply_to_message_id", None)
    return stored if answered == target else None


def _quoted_for_model(reply: Message, answered: Message) -> str:
    """What the model is told was quoted: the stored passage, or the start."""
    said = _said(answered)
    stored = _stored_passage(reply, answered.id)
    if stored and said != REFUSED_TURN and (answered.model_content is None or _holds(said, stored)):
        return stored
    return _excerpt(said)


def _said(message: Message) -> str:
    """What a quoted message says, as the model may be told it: a quote is the
    other way a refused prompt's words would reach it (#2578)."""
    if message.role == "user" and message.guardrail_refused:
        return REFUSED_TURN
    return message.model_content if message.model_content is not None else message.content


def _whose(message: Message, people: dict[UUID, User]) -> str:
    """Who wrote a quoted message, as the model is told it: its own answer is "you"."""
    if message.role == "assistant":
        return "your earlier answer"
    author = people.get(message.author_user_id) if message.author_user_id else None
    return ChatPerson.of(author).name if author is not None else "an earlier message"


def _loaded_calls(item: Message | MessageRead) -> Sequence[ToolCall | ToolCallRead]:
    """The tool calls a transcript item already holds; none when they were not loaded."""
    if isinstance(item, MessageRead):
        return item.tool_calls
    state = inspect(item, raiseerr=False)
    return [] if state is not None and "tool_calls" in state.unloaded else item.tool_calls
