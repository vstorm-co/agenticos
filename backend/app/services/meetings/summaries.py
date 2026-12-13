"""The meeting assistant: a summary of a settled transcript, its decisions and action items (#2093).

Once a meeting's transcript stops changing - its bot has left and the pass over
its audio, if any, has ended - :func:`queue_summary` queues the assistant, and
:func:`summarize` runs it. The assistant is a system agent
(`MEETING_ASSISTANT`): it runs as the meeting's owner, on the organization's
model and budget, and its run is in Activity.

It reads only what it is given: the transcript read, the people in the call,
the meeting's attachments, and for a series the previous meeting's summary and
action items. It answers with a summary, the decisions taken, the action items
it heard - each with the line it was said in - and, for a meeting in no project,
the project that plainly fits among those its owner works in. An action item's
owner is linked to an account only through a participant matched by e-mail.

The first summary is delivered where its settings say: the conversation that
sent the bot, a notification to the owner, the project's or the agent's memory,
and clear action items straight to a task board. How each went is kept on the
summary, and its owner can try one that failed again, alone. A summary somebody
asked for again is a version to review on the meeting page, and is delivered
nowhere.

A summary written while a person's edit is the one read waits beside it, as a
final transcript pass does beside corrected lines.
"""

import logging
from bisect import bisect_right
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, tzinfo
from itertools import accumulate
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import anyio
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.system_agents import MEETING_ASSISTANT
from app.core.exceptions import AppException, AuthorizationError, ConflictError, NotFoundError
from app.core.memory_keys import person_owner_key, project_owner_key
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_run import AgentRun
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    AssistantPreset,
    CandidateState,
    DeliveryEffect,
    DeliverySkip,
    DeliveryStatus,
    FinalPassStatus,
    Meeting,
    MeetingAssistantSettings,
    MeetingChatMessage,
    MeetingParticipant,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
    ParticipantSource,
    SummaryHold,
    SummaryOrigin,
    SummaryStatus,
    TranscriptOrigin,
)
from app.db.models.user import User
from app.db.session import get_worker_db_context
from app.repositories import conversation_repo, meeting_repo, member_repo, project_repo
from app.repositories.meeting import SettingsScope
from app.repositories.memory_claim import ClaimScope
from app.schemas.task import TaskCreate, TaskRead
from app.services.access import PROJECT, resolve_access, visible_resource_ids
from app.services.background_jobs import enqueue
from app.services.notification_center import absolute_context_url
from app.worker.jobs import SUMMARIZE_MEETING, SummarizeMeeting

logger = logging.getLogger(__name__)

type SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]

TRANSCRIPT_CHARS = 400_000
"""The most transcript one summary reads; a longer one loses its middle, and the prompt says so."""

TRANSCRIPT_HEAD = 3
"""A cut transcript keeps its first third and its last two thirds: decisions come at the end."""

ATTACHMENT_CHARS = 20_000
"""The most of one attachment the assistant reads."""

CONTEXT_CHARS = 100_000
"""The most of the call's chat, the previous meeting and the attachments one summary reads."""

# A chat about a meeting carries its transcript in every turn's history, so less of it.
ASK_TRANSCRIPT_CHARS = 120_000

_IN_CALL = frozenset(status.value for status in ACTIVE_MEETING_STATUSES)

PROJECTS_OFFERED = 50
"""The most projects offered for a meeting in none."""

OWNER_GONE_ERROR = "The member who sent the bot is no longer in the organization."
CANCELLED_ERROR = "The summary was stopped by its worker before it finished."
LOST_ERROR = "The summary's job ended before the assistant answered."

PRESET_GUIDANCE: dict[AssistantPreset, str] = {
    AssistantPreset.GENERAL: (
        "Summarize the topics discussed, in the order they came up, and what came of each."
    ),
    AssistantPreset.PROJECT: (
        "This is a project meeting. Report the progress since the last meeting, the "
        "blockers and risks raised, the decisions, and who owns each next step and by when."
    ),
    AssistantPreset.SALES: (
        "This is a sales conversation. Record the customer's situation and needs, their "
        "objections and how they were answered, budget, timeline and who decides, the "
        "alternatives they mentioned, and the next step agreed with its date."
    ),
}


@dataclass(frozen=True)
class AssistantSettings:
    """How the assistant works for one meeting, its scopes merged."""

    preset: AssistantPreset
    # Wider first: a project's standing guidance, then the series', then the meeting's.
    instructions: tuple[str, ...]
    auto_add_tasks: bool
    post_to_conversation: bool
    notify: bool
    remember_decisions: bool


DEFAULT_SETTINGS = AssistantSettings(
    preset=AssistantPreset.GENERAL,
    instructions=(),
    auto_add_tasks=False,
    post_to_conversation=True,
    notify=True,
    remember_decisions=False,
)


class HeardTask(BaseModel):
    """An action item someone took on in the meeting."""

    title: str = Field(min_length=1, max_length=160, description="What is to be done, briefly")
    details: str = Field(default="", max_length=2000, description="What was said about it")
    owner: str | None = Field(
        default=None,
        max_length=200,
        description="Who took it on, exactly as the transcript names them",
    )
    due: date | None = Field(default=None, description="The date it was promised for")
    line: int | None = Field(
        default=None, ge=0, description="The number of the line it was said in"
    )
    clear: bool = Field(default=False, description="Whether it was plainly agreed and has an owner")
    on_board: int | None = Field(
        default=None,
        ge=1,
        description=(
            "The number of the item already on the task board this is, only when it is "
            "plainly the same action; a similar title alone does not make it one"
        ),
    )


class HeardDecision(BaseModel):
    """Something the people agreed."""

    text: str = Field(min_length=1, max_length=500, description="What was agreed")
    line: int | None = Field(
        default=None, ge=0, description="The number of the line it was agreed in"
    )


class MeetingRecord(BaseModel):
    """The assistant's answer: the record of one meeting."""

    title: str | None = Field(
        default=None, max_length=200, description="A short title, only when the meeting has none"
    )
    summary: str = Field(min_length=1, max_length=20_000, description="The summary, in Markdown")
    decisions: list[HeardDecision] = Field(
        default_factory=list, max_length=50, description="What the people agreed"
    )
    tasks: list[HeardTask] = Field(default_factory=list, max_length=50)
    project: UUID | None = Field(
        default=None, description="The id of one of the projects offered, when one plainly fits"
    )


type _Sources = tuple[UUID | None, int, int, tuple[UUID, ...]]
"""What a summary was written from: the project, revision, transcript version and attachments."""


@dataclass(frozen=True)
class _Material:
    prompt: str
    # The lines the prompt shows: an action item cites one of them or none.
    lines: frozenset[int]
    # Case-folded participant name -> the one account matched by e-mail under it.
    accounts: dict[str, UUID]
    projects: frozenset[UUID]
    settings: AssistantSettings
    sources: _Sources
    # The meeting's items already on a task board, numbered from 1 in the prompt.
    on_board: tuple[MeetingTaskCandidate, ...]


async def _sources(db: AsyncSession, meeting: Meeting) -> _Sources:
    attachments = await meeting_repo.list_attachments(db, meeting.id)
    return (
        meeting.project_id,
        meeting.revision,
        meeting.current_version,
        tuple(sorted(attachment.id for attachment in attachments)),
    )


type SettingsSource = Literal["meeting", "series", "project", "default"]


async def settings_rows(
    db: AsyncSession, meeting: Meeting
) -> list[tuple[SettingsSource, MeetingAssistantSettings]]:
    """The settings set for the meeting, its series and its project, narrowest first."""
    rows: list[tuple[SettingsSource, MeetingAssistantSettings]] = []
    scopes: tuple[tuple[SettingsSource, SettingsScope, UUID | None], ...] = (
        ("meeting", "meeting_id", meeting.id),
        ("series", "series_id", meeting.series_id),
        ("project", "project_id", meeting.project_id),
    )
    for source, scope, scope_id in scopes:
        if scope_id is None:
            continue
        row = await meeting_repo.get_settings(db, scope, scope_id)
        if row is not None:
            rows.append((source, row))
    return rows


async def resolve_settings(db: AsyncSession, meeting: Meeting) -> AssistantSettings:
    """The meeting's settings: its own, then its series', then its project's, then the defaults."""
    return merge_settings([row for _, row in await settings_rows(db, meeting)])


def merge_settings(rows: Sequence[MeetingAssistantSettings]) -> AssistantSettings:
    """`rows` merged field by field, the narrowest first, over the defaults."""

    def first[T](values: Sequence[T | None], default: T) -> T:
        return next((value for value in values if value is not None), default)

    return AssistantSettings(
        preset=AssistantPreset(first([row.preset for row in rows], DEFAULT_SETTINGS.preset.value)),
        instructions=tuple(
            row.instructions.strip()
            for row in reversed(rows)
            if row.instructions is not None and row.instructions.strip()
        ),
        auto_add_tasks=first([row.auto_add_tasks for row in rows], DEFAULT_SETTINGS.auto_add_tasks),
        post_to_conversation=first(
            [row.post_to_conversation for row in rows], DEFAULT_SETTINGS.post_to_conversation
        ),
        notify=first([row.notify for row in rows], DEFAULT_SETTINGS.notify),
        remember_decisions=first(
            [row.remember_decisions for row in rows], DEFAULT_SETTINGS.remember_decisions
        ),
    )


def summary_job_key(meeting_id: UUID, number: int) -> str:
    return f"meeting-summary:{meeting_id}:{number}"


async def queue_summary(
    db: AsyncSession,
    meeting: Meeting,
    *,
    created_by: UUID | None,
    preset: AssistantPreset | None = None,
) -> MeetingSummary | None:
    """Queue the meeting's next summary, of the transcript read; none when it holds no line.

    The caller holds the meeting's row and has checked the transcript settled.
    `created_by` is the person who asked; none for the automatic first summary,
    which a summary its owner erased never gets: only one they ask for again.
    """
    if created_by is None and meeting.summary_erased_at is not None:
        return None
    if not await meeting_repo.has_lines(db, meeting.id, version=meeting.current_version):
        return None
    chosen = preset or (await resolve_settings(db, meeting)).preset
    summary = await meeting_repo.add_summary(
        db,
        meeting,
        origin=SummaryOrigin.ASSISTANT,
        status=SummaryStatus.QUEUED,
        preset=chosen.value,
        transcript_version=meeting.current_version,
        created_by_user_id=created_by,
    )
    await enqueue(
        db,
        SUMMARIZE_MEETING,
        SummarizeMeeting(
            organization_id=meeting.organization_id, meeting_id=meeting.id, number=summary.number
        ),
        organization_id=meeting.organization_id,
        dedupe_key=summary_job_key(meeting.id, summary.number),
    )
    return summary


async def owner_context(db: AsyncSession, meeting: Meeting) -> AuthContext | None:
    membership = await member_repo.get_active(
        db, organization_id=meeting.organization_id, user_id=meeting.user_id
    )
    if membership is None:
        return None
    return AuthContext(
        user_id=meeting.user_id, organization_id=meeting.organization_id, role=membership.role
    )


def participant_accounts(participants: Sequence[MeetingParticipant]) -> dict[str, UUID]:
    """Case-folded participant name -> the one account matched by e-mail under it."""
    matched: dict[str, set[UUID]] = {}
    for participant in participants:
        if participant.user_id is not None:
            matched.setdefault(participant.name.casefold(), set()).add(participant.user_id)
    # A name two accounts share names neither of them.
    return {name: next(iter(ids)) for name, ids in matched.items() if len(ids) == 1}


def _people(participants: Sequence[MeetingParticipant]) -> str:
    """Who was in the call, apart from who was only invited: an invitation proves no one came."""
    present = dict.fromkeys(p.name for p in participants if not _only_invited(p))
    absent = dict.fromkeys(
        p.name for p in participants if _only_invited(p) and p.name not in present
    )
    people = "People in the call: " + (", ".join(present) or "not known")
    if absent:
        people += "\nInvited, not known to have come: " + ", ".join(absent)
    return people


def _only_invited(participant: MeetingParticipant) -> bool:
    return participant.speaker is None and participant.source == ParticipantSource.CALENDAR.value


async def _usable_projects(
    db: AsyncSession, ctx: AuthContext, user_id: UUID
) -> list[tuple[UUID, str, str]]:
    """The projects the owner may put a meeting in, as (id, name, description)."""
    shared = await visible_resource_ids(db, ctx, resource_type=PROJECT, perm=Perm.PROJECTS_VIEW)
    ids = await project_repo.visible_ids(
        db,
        organization_id=ctx.organization_id,
        user_id=user_id,
        see_all=shared is None,
        shared_ids=[] if shared is None else shared,
    )
    usable: list[tuple[UUID, str, str]] = []
    for project in await project_repo.get_many(db, ids, organization_id=ctx.organization_id):
        if len(usable) == PROJECTS_OFFERED:
            break
        if await resolve_access(db, ctx, project, Perm.PROJECTS_USE, resource_type=PROJECT):
            usable.append((project.id, project.name, project.description or ""))
    return usable


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "\n[... cut here: it is longer]"


def _fit(rendered: Sequence[tuple[int, str]], limit: int) -> tuple[str, frozenset[int]]:
    """The transcript within `limit`, and the lines it shows: its start and its end when longer."""
    sizes = list(accumulate(len(text) + 1 for _, text in rendered))
    if not sizes or sizes[-1] <= limit:
        return "\n".join(text for _, text in rendered), frozenset(seq for seq, _ in rendered)
    head = bisect_right(sizes, limit // TRANSCRIPT_HEAD)
    used = sizes[head - 1] if head else 0
    back = list(accumulate(len(text) + 1 for _, text in reversed(rendered[head:])))
    tail = len(rendered) - bisect_right(back, limit - used)
    shown = [*rendered[:head], *rendered[tail:]]
    kept = [text for _, text in shown]
    text = "\n".join([*kept[:head], f"[... {tail - head} lines cut here ...]", *kept[head:]])
    return text, frozenset(seq for seq, _ in shown)


def _speaker(names: dict[str, str], line: MeetingTranscriptLine) -> str:
    return names.get(line.speaker, line.speaker) or "Unknown"


async def _material(
    db: AsyncSession, ctx: AuthContext, meeting: Meeting, summary: MeetingSummary
) -> _Material:
    settings = await resolve_settings(db, meeting)
    preset = AssistantPreset(summary.preset or settings.preset.value)
    version = summary.transcript_version or meeting.current_version
    names = await meeting_repo.speaker_names(db, meeting.id)
    lines = await meeting_repo.list_lines(db, meeting.id, version=version)
    transcript, shown = _fit(
        [(line.seq, f"[{line.seq}] {_speaker(names, line)}: {line.text}") for line in lines],
        TRANSCRIPT_CHARS,
    )
    participants = await meeting_repo.list_participants(db, meeting.id)
    accounts = participant_accounts(participants)
    parts = [
        f"## How to summarize\n\n{PRESET_GUIDANCE[preset]}",
        *(f"## Instructions from the meeting's owner\n\n{text}" for text in settings.instructions),
        f"## The meeting\n\nTitle: {meeting.title or '(none yet)'}\n"
        f"Held: {meeting.created_at:%Y-%m-%d}\n{_people(participants)}",
    ]
    context = [*await _previous(db, ctx, meeting), *await _attachments(db, ctx, meeting)]
    projects: list[tuple[UUID, str, str]] = []
    if meeting.project_id is None:
        projects = await _usable_projects(db, ctx, meeting.user_id)
        if projects:
            parts.append(
                "## Projects the owner works in\n\nThe meeting is in none. Name the one it "
                "plainly belongs to by its id, or none.\n\n"
                + "\n".join(
                    f"- {pid}: {name}. {description}" for pid, name, description in projects
                )
            )
    chat = await meeting_repo.list_chat(db, meeting.id)
    if chat:
        context.insert(
            0,
            "## The call's chat\n\nWhat people wrote while the bot was in the call, and its replies.\n\n"
            + _cut(_chat_text(chat, meeting.guest_name), ATTACHMENT_CHARS),
        )
    # The call's chat, the previous meeting and the attachments share one budget, in that order.
    left = CONTEXT_CHARS
    for part in context:
        if len(part) > left:
            parts.append("## Left out\n\nMore attachments than one summary reads.")
            break
        parts.append(part)
        left -= len(part)
    on_board = tuple(await meeting_repo.items_on_board(db, meeting.id))
    if on_board:
        parts.append(
            "## Already on the task board\n\nAn earlier summary of this meeting added these. "
            "When an action item you hear is one of them, give its number as `on_board`, "
            "so it is not added twice; leave it out when unsure.\n\n"
            + "\n".join(
                f"{number}. {_named(item.title, item.assignee_name)}"
                for number, item in enumerate(on_board, start=1)
            )
        )
    heard = await meeting_repo.get_version(db, meeting.id, version)
    from_recording = heard is not None and heard.origin == TranscriptOrigin.FINAL.value
    if from_recording and meeting.audio_gap_ms:
        parts.append(
            f"## Gaps in the recording\n\nFor about {_minutes(meeting.audio_gap_ms)} of the call "
            "nothing was recorded, so what was said then is not in the transcript. Do not "
            "present the summary as complete."
        )
    parts.append(
        "## Transcript\n\nEach line is `[number] speaker: what they said`.\n\n" + transcript
    )
    return _Material(
        prompt="\n\n".join(parts),
        lines=shown,
        accounts=accounts,
        projects=frozenset(pid for pid, _, _ in projects),
        settings=settings,
        sources=await _sources(db, meeting),
        on_board=on_board,
    )


def _minutes(ms: int) -> str:
    whole = max(1, round(ms / 60_000))
    return "1 minute" if whole == 1 else f"{whole} minutes"


def _chat_text(chat: Sequence[MeetingChatMessage], bot: str) -> str:
    lines: list[str] = []
    for message in chat:
        lines.append(f"{message.sender or 'Someone'}: {message.text}")
        if message.reply_sent:
            lines.append(f"{bot}: {message.reply}")
    return "\n".join(lines)


async def _attachments(db: AsyncSession, ctx: AuthContext, meeting: Meeting) -> list[str]:
    from app.services.meetings.records import MeetingRecordService

    parts: list[str] = []
    for attachment in await meeting_repo.list_attachments(db, meeting.id):
        if attachment.chat_file_id is not None:
            file = await meeting_repo.own_chat_file(
                db,
                attachment.chat_file_id,
                organization_id=meeting.organization_id,
                user_id=meeting.user_id,
            )
            text = "" if file is None else file.parsed_content or ""
        elif attachment.linked_meeting_id is not None:
            # A meeting attached earlier and no longer readable by its owner is left out.
            try:
                linked = await MeetingRecordService(db).readable(ctx, attachment.linked_meeting_id)
            except NotFoundError:
                continue
            text = await _summary_text(db, linked)
        else:
            text = attachment.note or ""
        if text.strip():
            parts.append(f"## Attachment: {attachment.title}\n\n{_cut(text, ATTACHMENT_CHARS)}")
    return parts


async def _summary_text(db: AsyncSession, meeting: Meeting) -> str:
    summary = (
        None
        if meeting.current_summary is None
        else await meeting_repo.get_summary(db, meeting.id, meeting.current_summary)
    )
    if summary is None:
        return ""
    decisions = "".join(f"\n- {decision}" for decision in summary.decisions)
    return summary.body + (f"\n\nDecisions:{decisions}" if decisions else "")


@dataclass(frozen=True, slots=True)
class AskMaterial:
    text: str
    """The summary, the call's chat and the transcript, for the agent."""
    scope: str
    """One sentence for the member: when this was taken and how much of the transcript it holds."""


async def ask_material(db: AsyncSession, meeting: Meeting) -> AskMaterial:
    """What a chat opened from a meeting tells its agent: summary, the call's chat, transcript.

    A long transcript keeps its start and its end, so what was said last can be asked about.
    """
    names = await meeting_repo.speaker_names(db, meeting.id)
    lines = await meeting_repo.list_lines(db, meeting.id, version=meeting.current_version)
    transcript, shown = _fit(
        [
            (
                line.seq,
                f"[{line.spoken_at:%H:%M:%S}] "
                f"{names.get(line.speaker, line.speaker) or 'Unknown'}: {line.text}",
            )
            for line in lines
        ],
        ASK_TRANSCRIPT_CHARS,
    )
    cut = len(lines) - len(shown)
    scope = (
        f"The meeting as recorded at {datetime.now(UTC):%H:%M} UTC: transcript version "
        f"{meeting.current_version}, "
        + (f"{len(shown)} of {len(lines)} lines, the middle cut" if cut else f"{len(lines)} lines")
        + ("; the call was still going." if meeting.status in _IN_CALL else ".")
    )
    parts = [f"Title: {meeting.title or '(none)'}\nHeld: {meeting.created_at:%Y-%m-%d}\n{scope}"]
    summary = await _summary_text(db, meeting)
    if summary:
        parts.append(f"## Summary\n\n{summary}")
    chat = await meeting_repo.list_chat(db, meeting.id)
    if chat:
        parts.append(
            "## The call's chat\n\n" + _cut(_chat_text(chat, meeting.guest_name), ATTACHMENT_CHARS)
        )
    parts.append(
        "## Transcript (UTC)\n\n" + (transcript or "None: nothing was captured, or it was deleted.")
    )
    return AskMaterial(text="\n\n".join(parts), scope=scope)


async def _previous(db: AsyncSession, ctx: AuthContext, meeting: Meeting) -> list[str]:
    found = await follow_up(db, ctx, await meeting_repo.previous_in_series(db, meeting))
    if found is None:
        return []
    committed = [_named(entry.task.title, entry.item.assignee_name) for entry in found.open]
    suggested = [_named(item.title, item.assignee_name) for item in found.suggested]
    text = _with_follow_ups(await _summary_text(db, found.meeting), committed, suggested)
    return [
        f"## The previous meeting of this series ({found.meeting.created_at:%Y-%m-%d})\n\n{text}"
    ]


def _with_follow_ups(text: str, committed: list[str], suggested: list[str]) -> str:
    """The previous meeting's summary followed by what it left open."""
    agreed = "".join(f"\n- {item}" for item in committed)
    ignored = "".join(f"\n- {item}" for item in suggested)
    return (
        text
        + (
            f"\n\nWhat it agreed and is still open on the task board:{agreed}"
            "\n\nSay which of them came up again."
            if committed
            else ""
        )
        + (f"\n\nWhat it suggested that nobody took up:{ignored}" if suggested else "")
    )


type BoardChange = Literal["title", "assignee", "due"]


@dataclass(frozen=True)
class OnBoard:
    """An action item added to a task board, read from its task as the board has it now."""

    item: MeetingTaskCandidate
    task: TaskRead
    changed: tuple[BoardChange, ...]
    """What people changed on the board since the item was added."""


@dataclass(frozen=True)
class FollowUp:
    """What a series' next meeting follows up from the meeting before it."""

    meeting: Meeting
    summary: MeetingSummary
    open: list[OnBoard]
    closed: list[OnBoard]
    """Done or cancelled on the board since: no longer followed up."""
    suggested: list[MeetingTaskCandidate]
    """Proposed and never added nor dismissed."""


async def follow_up(
    db: AsyncSession, ctx: AuthContext, previous: Meeting | None
) -> FollowUp | None:
    """What a meeting's summary the reader can see left for the next meeting of its series.

    An added item is read from its task as the board has it now: one deleted, or on a
    board the reader can no longer see, is not followed up.
    """
    from app.services.tasks import TaskService

    summary = (
        None
        if previous is None or previous.current_summary is None
        else await meeting_repo.get_summary(db, previous.id, previous.current_summary)
    )
    if previous is None or summary is None:
        return None
    # An edit keeps the action items of the summary it was copied from.
    items = await meeting_repo.open_candidates(
        db, previous.id, summary_number=summary.based_on or summary.number
    )
    owner = await db.get(User, previous.user_id)
    zone = _zone(owner.time_zone if owner else None)
    tasks = TaskService(db)
    found = FollowUp(meeting=previous, summary=summary, open=[], closed=[], suggested=[])
    for item in items:
        if item.state == CandidateState.PROPOSED.value:
            found.suggested.append(item)
            continue
        if item.task_id is None:
            continue
        try:
            task = await tasks.get(ctx, item.task_id)
        except NotFoundError:
            continue
        entry = OnBoard(
            item=item, task=task, changed=_changed(item, task, owner=previous.user_id, zone=zone)
        )
        (found.closed if task.status in _CLOSED_TASK else found.open).append(entry)
    return found


def _changed(
    item: MeetingTaskCandidate, task: TaskRead, *, owner: UUID, zone: tzinfo
) -> tuple[BoardChange, ...]:
    """What the board's task says differently from the item it was added as.

    A task was given the person the call named on a project's board, and otherwise
    went to the owner, as a board gives every task nobody was named for.
    """
    named = item.assignee_user_id if task.scope == "project" else None
    due = None if task.due_at is None else task.due_at.astimezone(zone).date()
    changes: list[BoardChange] = []
    if task.title != item.title:
        changes.append("title")
    if task.assignee_user_id != (named or owner):
        changes.append("assignee")
    if due != item.due_on:
        changes.append("due")
    return tuple(changes)


_CLOSED_TASK = frozenset({"done", "cancelled"})


def _named(title: str, assignee: str | None) -> str:
    return f"{title} ({assignee})" if assignee else title


async def summarize(
    payload: SummarizeMeeting, *, sessions: SessionFactory = get_worker_db_context
) -> None:
    """Run the assistant on a queued summary and record what it answered."""
    async with sessions() as db:
        meeting = await meeting_repo.lock(db, payload.meeting_id)
        if meeting is None or meeting.organization_id != payload.organization_id:
            return
        summary = await meeting_repo.get_summary(db, meeting.id, payload.number)
        if summary is None or summary.status != SummaryStatus.QUEUED.value:
            return
        ctx = await owner_context(db, meeting)
        if ctx is None:
            summary.status = SummaryStatus.FAILED.value
            summary.error = OWNER_GONE_ERROR
            return
        material = await _material(db, ctx, meeting, summary)
        summary.status = SummaryStatus.RUNNING.value
        summary_id = summary.id
    try:
        record, failure = await _run(ctx, material.prompt, summary_id, sessions)
    except anyio.get_cancelled_exc_class():
        with anyio.CancelScope(shield=True):
            await _end(payload, sessions, CANCELLED_ERROR)
        raise
    async with sessions() as db:
        meeting = await meeting_repo.lock(db, payload.meeting_id)
        summary = await meeting_repo.get_summary(db, payload.meeting_id, payload.number)
        if meeting is None or summary is None or summary.status != SummaryStatus.RUNNING.value:
            return
        if record is None:
            summary.status = SummaryStatus.FAILED.value
            summary.error = failure
            return
        summary.held = await _hold(db, meeting, material)
        candidates = await _record(db, meeting, summary, record, material)
        if summary.created_by_user_id is None:
            await _deliver(db, ctx, meeting, summary, candidates, material.settings)


async def _hold(db: AsyncSession, meeting: Meeting, material: _Material) -> str | None:
    """Why the summary may do nothing on its own, read once the assistant answered.

    The material was read in an earlier transaction: a project, settings or sources
    changed since make the answer one for its owner to review, as does a transcript
    the recording's transcription never completed, when the agent records the call.
    """
    if await _sources(db, meeting) != material.sources or (
        await resolve_settings(db, meeting) != material.settings
    ):
        return SummaryHold.CHANGED.value
    if meeting.records_audio and meeting.final_status in (
        FinalPassStatus.FAILED.value,
        FinalPassStatus.UNAVAILABLE.value,
    ):
        return SummaryHold.TRANSCRIPT_INCOMPLETE.value
    return None


async def _run(
    ctx: AuthContext, prompt: str, summary_id: UUID, sessions: SessionFactory
) -> tuple[MeetingRecord | None, str | None]:
    """The assistant's answer, or why there is none; the run is linked to the summary either way."""
    # The agent runtime imports the user service, which imports this package.
    from app.services.system_agent_runner import SystemAgentRunner

    async with sessions() as db:

        async def opened(run: AgentRun) -> None:
            if run.parent_run_id is None:
                await meeting_repo.set_summary_run(db, summary_id, run.id)

        try:
            result = await SystemAgentRunner(db).run(
                ctx,
                key=MEETING_ASSISTANT.key,
                prompt=prompt,
                output_type=MeetingRecord,
                on_run_open=opened,
            )
        except AppException as exc:
            return None, exc.message[:2000]
        return result.output, None


async def _end(payload: SummarizeMeeting, sessions: SessionFactory, error: str) -> None:
    async with sessions() as db:
        summary = await meeting_repo.get_summary(db, payload.meeting_id, payload.number)
        if summary is not None and summary.status in (
            SummaryStatus.QUEUED.value,
            SummaryStatus.RUNNING.value,
        ):
            summary.status = SummaryStatus.FAILED.value
            summary.error = error


async def settle_lost_summary(
    payload: SummarizeMeeting, reason: str, *, sessions: SessionFactory = get_worker_db_context
) -> None:
    """Fail a summary whose job ended for good without the assistant ending it."""
    del reason
    await _end(payload, sessions, LOST_ERROR)


async def _record(
    db: AsyncSession,
    meeting: Meeting,
    summary: MeetingSummary,
    record: MeetingRecord,
    material: _Material,
) -> list[MeetingTaskCandidate]:
    summary.status = SummaryStatus.READY.value
    summary.body = record.summary
    summary.decisions = [decision.text for decision in record.decisions]
    summary.decision_lines = [
        decision.line if decision.line in material.lines else None for decision in record.decisions
    ]
    if meeting.project_id is None and record.project in material.projects:
        summary.proposed_project_id = record.project
    if meeting.title is None and record.title:
        meeting.title = record.title.strip() or None
    current = (
        None
        if meeting.current_summary is None
        else await meeting_repo.get_summary(db, meeting.id, meeting.current_summary)
    )
    # Only the first summary is read on its own; a later one waits for its owner to choose it.
    if current is None:
        meeting.current_summary = summary.number
        meeting.revision += 1
    candidates: list[MeetingTaskCandidate] = []
    linked: set[int] = set()
    for task in record.tasks:
        candidate = MeetingTaskCandidate(
            meeting_id=meeting.id,
            summary_number=summary.number,
            title=task.title,
            details=task.details,
            assignee_name=task.owner,
            assignee_user_id=(
                None if task.owner is None else material.accounts.get(task.owner.casefold())
            ),
            due_on=task.due,
            line_seq=task.line if task.line in material.lines else None,
            clear=task.clear,
            state=CandidateState.PROPOSED.value,
        )
        # The same action as a task already on the board is that task, once.
        if (
            task.on_board is not None
            and task.on_board <= len(material.on_board)
            and task.on_board not in linked
        ):
            linked.add(task.on_board)
            earlier = material.on_board[task.on_board - 1]
            candidate.state = CandidateState.ADDED.value
            candidate.task_id = earlier.task_id
            candidate.task_table_id = earlier.task_table_id
            candidate.decided_by_user_id = earlier.decided_by_user_id
        candidates.append(candidate)
    return await meeting_repo.add_candidates(db, candidates)


def _zone(name: str | None) -> tzinfo:
    """The owner's time zone, or UTC when they set none or one this host does not know."""
    try:
        return ZoneInfo(name) if name else UTC
    except ZoneInfoNotFoundError, ValueError:
        return UTC


def _due_at(day: date | None, zone: tzinfo) -> datetime | None:
    """A board's due moment for a promised day: its noon in the owner's time zone, which
    reads as the same day for anyone within eleven hours of them."""
    return None if day is None else datetime.combine(day, time(12), zone)


def meeting_path(meeting_id: UUID, *, version: int | None = None, line: int | None = None) -> str:
    """The meeting's page; with a line, opened on that line of the transcript version it is
    in, since a line's number means nothing in another version."""
    found = {"version": version, "line": line} if line is not None else {}
    query = urlencode({key: value for key, value in found.items() if value is not None})
    return f"/meetings/{meeting_id}" + (f"?{query}" if query else "")


def _task_description(
    meeting: Meeting, candidate: MeetingTaskCandidate, *, version: int | None, assigned: bool
) -> str:
    """The item's details and where it came from, naming its assignee where the task cannot."""
    source = f"From the meeting “{meeting.title or 'Untitled meeting'}”"
    if candidate.assignee_name and not assigned:
        source += f", taken on by {candidate.assignee_name}"
    link = absolute_context_url(meeting_path(meeting.id, version=version, line=candidate.line_seq))
    return "\n\n".join(part for part in (candidate.details, f"{source}: {link}") if part)


async def add_tasks(
    db: AsyncSession,
    ctx: AuthContext,
    meeting: Meeting,
    candidates: Sequence[MeetingTaskCandidate],
) -> None:
    """Write action items to the meeting's task board: its project's, or the owner's own.

    An item already added is left as it is. On a private board every task is the
    owner's, so its assignee is named in the description instead.

    Raises:
        AppException: The board refused a task; those before it were added.
    """
    from app.services.tasks import TaskService

    scope, scope_id = ("project", meeting.project_id) if meeting.project_id else ("private", None)
    tasks = TaskService(db)
    owner = await db.get(User, meeting.user_id)
    zone = _zone(owner.time_zone if owner else None)
    # An item's line is a line of the transcript its summary was written from.
    versions = {
        summary.number: summary.transcript_version
        for summary in await meeting_repo.list_summaries(db, meeting.id)
    }
    for candidate in candidates:
        if candidate.state == CandidateState.ADDED.value:
            continue
        # A private board gives every task to the owner: anyone else is named instead.
        assignee = candidate.assignee_user_id
        assigned = assignee is not None and (scope == "project" or assignee == meeting.user_id)
        task = await tasks.create(
            ctx,
            TaskCreate(
                title=candidate.title,
                description=_task_description(
                    meeting,
                    candidate,
                    version=versions.get(candidate.summary_number),
                    assigned=assigned,
                )[:9000],
                due_at=_due_at(candidate.due_on, zone),
                assignee_user_id=candidate.assignee_user_id if scope == "project" else None,
                scope=scope,
                scope_id=scope_id,
                external_id=f"meeting-task:{candidate.id}",
            ),
        )
        candidate.state = CandidateState.ADDED.value
        candidate.task_id = task.id
        candidate.task_table_id = task.table_id
        candidate.decided_by_user_id = ctx.user_id
    await db.flush()


def _settled(meeting: Meeting, candidate: MeetingTaskCandidate) -> bool:
    """Whether an action item may go to a board unasked: agreed, owned by an account, cited.

    A private board gives every task to the meeting's owner, so there only theirs.
    """
    if not candidate.clear or candidate.assignee_user_id is None or candidate.line_seq is None:
        return False
    return meeting.project_id is not None or candidate.assignee_user_id == meeting.user_id


type _Outcome = tuple[DeliveryStatus, str | None]
type _Delivery = Callable[[], Awaitable[_Outcome]]


def _noted(summary: MeetingSummary, effect: DeliveryEffect, outcome: _Outcome) -> None:
    """Record how delivering one effect went, in place of how it went before."""
    status, detail = outcome
    entry: dict[str, object] = {
        "effect": effect.value,
        "status": status.value,
        "detail": detail,
        "at": datetime.now(UTC).isoformat(),
    }
    earlier = [row for row in summary.deliveries if row.get("effect") != effect.value]
    order = list(DeliveryEffect)
    summary.deliveries = sorted(
        [*earlier, entry], key=lambda row: order.index(DeliveryEffect(str(row["effect"])))
    )


async def _attempt(
    db: AsyncSession, summary: MeetingSummary, effect: DeliveryEffect, deliver: _Delivery
) -> None:
    """Deliver one effect in a savepoint and record it; a refusal there spoils no other."""
    try:
        async with db.begin_nested():
            outcome = await deliver()
    except AppException as exc:
        logger.warning(
            "meeting_summary_not_delivered",
            extra={"summary_id": str(summary.id), "effect": effect.value, "reason": exc.message},
        )
        outcome = (DeliveryStatus.FAILED, exc.message[:500])
    _noted(summary, effect, outcome)


async def _add_settled(
    db: AsyncSession,
    ctx: AuthContext,
    meeting: Meeting,
    candidates: Sequence[MeetingTaskCandidate],
) -> _Outcome:
    """Add the settled items still proposed, each on its own; failed if the board refused one."""
    settled = [
        candidate
        for candidate in candidates
        if candidate.state == CandidateState.PROPOSED.value and _settled(meeting, candidate)
    ]
    if not settled:
        return DeliveryStatus.SKIPPED, DeliverySkip.NOTHING_TO_ADD.value
    refusal: str | None = None
    for candidate in settled:
        try:
            async with db.begin_nested():
                await add_tasks(db, ctx, meeting, [candidate])
        except AppException as exc:
            logger.warning(
                "meeting_task_not_added",
                extra={"meeting_id": str(meeting.id), "reason": exc.message},
            )
            refusal = refusal or exc.message[:500]
    return (DeliveryStatus.DELIVERED, None) if refusal is None else (DeliveryStatus.FAILED, refusal)


def _deliveries(
    db: AsyncSession,
    ctx: AuthContext,
    meeting: Meeting,
    summary: MeetingSummary,
    candidates: Sequence[MeetingTaskCandidate],
) -> dict[DeliveryEffect, _Delivery]:
    """Each effect's delivery, to run on its own: first time round or once more."""
    from app.services.notifications import NotificationService

    async def tasks() -> _Outcome:
        return await _add_settled(db, ctx, meeting, candidates)

    async def conversation() -> _Outcome:
        return await _post(db, ctx, meeting, summary)

    async def notification() -> _Outcome:
        await NotificationService(db).meeting_summary_ready(
            organization_id=meeting.organization_id,
            user_id=meeting.user_id,
            meeting_id=meeting.id,
            number=summary.number,
            title=meeting.title or "Untitled meeting",
            body=summary.body,
        )
        return DeliveryStatus.DELIVERED, None

    async def memory() -> _Outcome:
        return await _remember(db, ctx, meeting, summary)

    return {
        DeliveryEffect.TASKS: tasks,
        DeliveryEffect.CONVERSATION: conversation,
        DeliveryEffect.NOTIFICATION: notification,
        DeliveryEffect.MEMORY: memory,
    }


async def _deliver(
    db: AsyncSession,
    ctx: AuthContext,
    meeting: Meeting,
    summary: MeetingSummary,
    candidates: list[MeetingTaskCandidate],
    settings: AssistantSettings,
) -> None:
    """Deliver the first summary where the settings say, and record how each went.

    A held summary only tells its owner it is ready.
    """
    held = summary.held is not None
    wanted = {
        DeliveryEffect.TASKS: settings.auto_add_tasks and not held,
        DeliveryEffect.CONVERSATION: (
            settings.post_to_conversation and not held and meeting.conversation_id is not None
        ),
        DeliveryEffect.NOTIFICATION: settings.notify,
        DeliveryEffect.MEMORY: settings.remember_decisions and not held and bool(summary.decisions),
    }
    for effect, deliver in _deliveries(db, ctx, meeting, summary, candidates).items():
        if wanted[effect]:
            await _attempt(db, summary, effect, deliver)


async def redeliver(
    db: AsyncSession,
    ctx: AuthContext,
    meeting: Meeting,
    summary: MeetingSummary,
    effect: DeliveryEffect,
) -> None:
    """Deliver once more the one effect that failed: no new summary, nothing else sent again.

    Raises:
        ConflictError: That effect was not delivered and refused.
    """
    last = next((row for row in summary.deliveries if row.get("effect") == effect.value), None)
    if last is None or last.get("status") != DeliveryStatus.FAILED.value:
        raise ConflictError(
            message="Only a delivery that failed can be tried again",
            details={"effect": effect.value, "status": None if last is None else last["status"]},
        )
    candidates = await meeting_repo.list_candidates(db, meeting.id, summary_number=summary.number)
    await _attempt(db, summary, effect, _deliveries(db, ctx, meeting, summary, candidates)[effect])
    await db.flush()


def _message(meeting: Meeting, summary: MeetingSummary) -> str:
    decisions = "".join(f"\n- {decision}" for decision in summary.decisions)
    link = absolute_context_url(meeting_path(meeting.id))
    return (
        f"**Summary of {meeting.title or 'the meeting'}**\n\n{summary.body}"
        + (f"\n\n**Decisions**{decisions}" if decisions else "")
        + f"\n\n[Open the meeting]({link})"
    )


async def _post(
    db: AsyncSession, ctx: AuthContext, meeting: Meeting, summary: MeetingSummary
) -> _Outcome:
    """Post the summary in the conversation that sent the bot, while it is still the owner's to write.

    Not in a chat of another project than the meeting's: everyone in that project
    reads it, and the meeting is not theirs to read.
    """
    from app.services.change_feed import announce_conversation
    from app.services.conversation import ConversationService

    target = meeting.conversation_id
    if target is None:
        return DeliveryStatus.SKIPPED, DeliverySkip.CONVERSATION_UNAVAILABLE.value
    try:
        conversation = await ConversationService(db).get_conversation(
            target,
            organization_id=meeting.organization_id,
            user_id=meeting.user_id,
            for_write=True,
            turn=True,
            include_favourite=False,
            ctx=ctx,
        )
    except NotFoundError, AuthorizationError:
        return DeliveryStatus.SKIPPED, DeliverySkip.CONVERSATION_UNAVAILABLE.value
    if conversation.is_archived:
        return DeliveryStatus.SKIPPED, DeliverySkip.CONVERSATION_UNAVAILABLE.value
    if conversation.project_id != meeting.project_id:
        return DeliveryStatus.SKIPPED, DeliverySkip.OTHER_PROJECT.value
    await conversation_repo.create_message(
        db,
        conversation_id=target,
        role="assistant",
        content=_message(meeting, summary),
        agent_id=meeting.agent_id,
    )
    announce_conversation(
        db,
        organization_id=meeting.organization_id,
        conversation_id=target,
        actor_user_id=meeting.user_id,
    )
    return DeliveryStatus.DELIVERED, None


async def _remember(
    db: AsyncSession, ctx: AuthContext, meeting: Meeting, summary: MeetingSummary
) -> _Outcome:
    """Keep the decisions in the project's memory, or in the sending agent's memory of its owner.

    A project's memory is everyone's in it, so it takes them only from an owner
    who may edit the project, as an agent's own writes there need.
    """
    from app.services.memory import claims

    if meeting.project_id is not None:
        project = await project_repo.get(
            db, meeting.project_id, organization_id=meeting.organization_id
        )
        if project is None or not await resolve_access(
            db, ctx, project, Perm.PROJECTS_EDIT, resource_type=PROJECT
        ):
            return DeliveryStatus.SKIPPED, DeliverySkip.NO_MEMORY.value
        scope = ClaimScope(project_owner_key(meeting.project_id), None)
    elif meeting.agent_id is not None:
        scope = ClaimScope(person_owner_key(meeting.user_id), meeting.agent_id)
    else:
        return DeliveryStatus.SKIPPED, DeliverySkip.NO_MEMORY.value
    held = f"{meeting.title or 'A meeting'} ({meeting.created_at:%Y-%m-%d})"
    for decision in summary.decisions:
        await claims.remember(
            db,
            organization_id=meeting.organization_id,
            scope=scope,
            statement=f"{held}: {decision}",
            kind="decision",
            origin="agent",
            author_user_id=meeting.user_id,
            conversation_id=meeting.conversation_id,
            run_id=summary.run_id,
        )
    return DeliveryStatus.DELIVERED, None
