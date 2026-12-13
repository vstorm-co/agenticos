"""Comparing another summary of a meeting with the one read, before choosing it (#2093).

A summary written again, or a person's edit, can hear the meeting differently. This
sets the two side by side: the transcript lines the versions they were written from
word differently, the decisions one has and the other lacks with the line each was
agreed in, and the action items whose title, assignee or due day changed. An item
already on a task board stays there as the board has it whichever summary is read,
so the comparison shows the board's task beside it.
"""

from collections.abc import Sequence
from uuid import UUID
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.meeting import (
    CandidateState,
    Meeting,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
)
from app.repositories import meeting_repo
from app.schemas.meeting import (
    ComparedBoardTask,
    ComparedDecision,
    ComparedLine,
    ComparedSummary,
    ComparedTask,
    ComparedTaskSide,
    SummaryComparison,
    TranscriptComparison,
)

type Difference = Literal["title", "assignee", "due"]

LINES_SHOWN = 200
"""Changed transcript lines listed; a transcript written again from the recording can
differ on nearly every line, and the count past these is said instead."""


async def compare(
    db: AsyncSession,
    ctx: AuthContext,
    meeting: Meeting,
    read: tuple[MeetingSummary, Sequence[MeetingTaskCandidate]],
    other: tuple[MeetingSummary, Sequence[MeetingTaskCandidate]],
) -> SummaryComparison:
    """What reading `other` instead of `read` would change, as `ctx` may see it."""
    before, before_items = read
    after, after_items = other
    decisions, kept = _decisions(before, after)
    tasks, same = await _tasks(db, ctx, before, before_items, after, after_items)
    return SummaryComparison(
        read=ComparedSummary.model_validate(before),
        other=ComparedSummary.model_validate(after),
        transcript=await _transcript(db, meeting, before, after),
        decisions=decisions,
        kept_decisions=kept,
        tasks=tasks,
        same_tasks=same,
    )


async def _transcript(
    db: AsyncSession, meeting: Meeting, before: MeetingSummary, after: MeetingSummary
) -> TranscriptComparison | None:
    if before.transcript_version == after.transcript_version:
        return None
    # A version erased with the transcript, or never recorded, has nothing to set beside.
    versions = {
        version.number: version for version in await meeting_repo.list_versions(db, meeting.id)
    }
    old = None if before.transcript_version is None else versions.get(before.transcript_version)
    new = None if after.transcript_version is None else versions.get(after.transcript_version)
    if old is None or new is None:
        return None
    names = await meeting_repo.speaker_names(db, meeting.id)
    old_lines = await meeting_repo.list_lines(db, meeting.id, version=old.number)
    new_lines = await meeting_repo.list_lines(db, meeting.id, version=new.number)
    changed = _changed_lines(old_lines, new_lines, names)
    return TranscriptComparison(
        before_version=old.number,
        before_origin=old.origin,
        after_version=new.number,
        after_origin=new.origin,
        lines=changed[:LINES_SHOWN],
        more=max(0, len(changed) - LINES_SHOWN),
    )


def _changed_lines(
    old: Sequence[MeetingTranscriptLine],
    new: Sequence[MeetingTranscriptLine],
    names: dict[str, str],
) -> list[ComparedLine]:
    """The lines one version words differently, has alone, or gives another speaker."""

    def key(line: MeetingTranscriptLine) -> tuple[str, str]:
        return line.speaker, line.text

    matcher = SequenceMatcher(None, [key(line) for line in old], [key(line) for line in new])
    changed: list[ComparedLine] = []
    for op, old_from, old_to, new_from, new_to in matcher.get_opcodes():
        if op == "equal":
            continue
        for was, now in zip_longest(old[old_from:old_to], new[new_from:new_to]):
            changed.append(
                ComparedLine(
                    before_seq=None if was is None else was.seq,
                    before_speaker=None if was is None else names.get(was.speaker, was.speaker),
                    before_text=None if was is None else was.text,
                    after_seq=None if now is None else now.seq,
                    after_speaker=None if now is None else names.get(now.speaker, now.speaker),
                    after_text=None if now is None else now.text,
                )
            )
    return changed


def _decisions(before: MeetingSummary, after: MeetingSummary) -> tuple[list[ComparedDecision], int]:
    """The decisions one summary has and the other lacks, and how many both have."""

    def heard(summary: MeetingSummary) -> dict[str, int | None]:
        lines = summary.decision_lines
        return {
            text: lines[index] if index < len(lines) else None
            for index, text in enumerate(summary.decisions)
        }

    old, new = heard(before), heard(after)
    changes = [
        ComparedDecision(text=text, change="removed", line=line, version=before.transcript_version)
        for text, line in old.items()
        if text not in new
    ] + [
        ComparedDecision(text=text, change="added", line=line, version=after.transcript_version)
        for text, line in new.items()
        if text not in old
    ]
    return changes, sum(1 for text in new if text in old)


async def _tasks(
    db: AsyncSession,
    ctx: AuthContext,
    before: MeetingSummary,
    before_items: Sequence[MeetingTaskCandidate],
    after: MeetingSummary,
    after_items: Sequence[MeetingTaskCandidate],
) -> tuple[list[ComparedTask], int]:
    """The items the two hear differently or alone, and how many they hear alike.

    An item is the same in both when it is the same board task, or else has the same
    title; a dismissed one is left out, as neither summary would follow it up.
    """
    dismissed = CandidateState.DISMISSED.value
    old = [item for item in before_items if item.state != dismissed]
    new = [item for item in after_items if item.state != dismissed]
    pairs: list[tuple[MeetingTaskCandidate | None, MeetingTaskCandidate | None]] = []
    for match in (_same_task, _same_title):
        for was in list(old):
            now = next((item for item in new if match(was, item)), None)
            if now is not None:
                pairs.append((was, now))
                old.remove(was)
                new.remove(now)
    pairs += [(was, None) for was in old] + [(None, now) for now in new]

    changes: list[ComparedTask] = []
    same = 0
    for was, now in pairs:
        changed = [] if was is None or now is None else _differences(was, now)
        if was is not None and now is not None and not changed:
            same += 1
            continue
        task_id = next(
            (item.task_id for item in (now, was) if item is not None and item.task_id), None
        )
        board = None if task_id is None else await _board(db, ctx, task_id)
        changes.append(
            ComparedTask(
                change="removed" if now is None else "added" if was is None else "changed",
                before=None if was is None else _side(was, before),
                after=None if now is None else _side(now, after),
                changed=changed,
                on_board=board,
            )
        )
    return changes, same


async def _board(db: AsyncSession, ctx: AuthContext, task_id: UUID) -> ComparedBoardTask | None:
    """The board task as the board has it now; none once deleted or out of the reader's sight."""
    from app.services.tasks import TaskService

    try:
        task = await TaskService(db).get(ctx, task_id)
    except NotFoundError:
        return None
    return ComparedBoardTask(
        title=task.title, status=task.status, due_at=task.due_at, task_table_id=task.table_id
    )


def _same_task(was: MeetingTaskCandidate, now: MeetingTaskCandidate) -> bool:
    return was.task_id is not None and was.task_id == now.task_id


def _same_title(was: MeetingTaskCandidate, now: MeetingTaskCandidate) -> bool:
    return was.title.casefold() == now.title.casefold()


def _differences(was: MeetingTaskCandidate, now: MeetingTaskCandidate) -> list[Difference]:
    changed: list[Difference] = []
    if was.title != now.title:
        changed.append("title")
    if (was.assignee_name or "").casefold() != (now.assignee_name or "").casefold():
        changed.append("assignee")
    if was.due_on != now.due_on:
        changed.append("due")
    return changed


def _side(item: MeetingTaskCandidate, summary: MeetingSummary) -> ComparedTaskSide:
    return ComparedTaskSide(
        title=item.title,
        assignee_name=item.assignee_name,
        due_on=item.due_on,
        line=item.line_seq,
        version=None if item.line_seq is None else summary.transcript_version,
    )
