"""What members do with a meeting's summaries, action items and assistant settings (#2093).

Readers of a meeting read its summaries and action items; only its owner edits a
summary, asks for another one, chooses the one read, adds action items to a task
board or dismisses them, and tries again a delivery of the first summary that
failed. An edit names the meeting's `revision`, is kept in its corrections, and
goes to a version of its own: the first edit copies the summary read, later ones
change that copy, as transcript corrections do.

The assistant's settings are kept per meeting by its owner, per series by the
member whose series it is, and per project by those who may edit the project.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.meeting import (
    AssistantPreset,
    CandidateState,
    CorrectionKind,
    DeliveryEffect,
    Meeting,
    MeetingAssistantSettings,
    MeetingSummary,
    MeetingTaskCandidate,
    SummaryOrigin,
    SummaryStatus,
)
from app.repositories import meeting_repo, project_repo
from app.repositories.meeting import SettingsScope
from app.schemas.meeting import (
    AssistantSettingsWrite,
    CandidateDecision,
    EffectiveAssistantSettings,
    MeetingPreparation,
    PreparationSource,
    PreparedItem,
    SummaryComparison,
    SummaryEdit,
    SummaryRedelivery,
    SummaryRequest,
    TasksAdd,
)
from app.services.access import PROJECT, resolve_access
from app.services.meetings.comparison import compare
from app.services.meetings.records import MeetingRecordService, transcript_settled
from app.services.meetings.service import member_of
from app.services.meetings.summaries import (
    OnBoard,
    SettingsSource,
    add_tasks,
    follow_up,
    merge_settings,
    participant_accounts,
    queue_summary,
    redeliver,
    settings_rows,
)

# The settings one scope's value decides, unlike instructions, which add up.
_SINGLE_FIELDS = (
    "preset",
    "auto_add_tasks",
    "post_to_conversation",
    "notify",
    "remember_decisions",
)


def _on_board(entry: OnBoard) -> PreparedItem:
    return PreparedItem(
        candidate_id=entry.item.id,
        title=entry.task.title,
        heard_title=entry.item.title,
        assignee_name=entry.item.assignee_name,
        status=entry.task.status,
        due_at=entry.task.due_at,
        heard_due_on=entry.item.due_on,
        task_table_id=entry.task.table_id,
        changed=list(entry.changed),
    )


def _no_summary(number: int | None) -> NotFoundError:
    return NotFoundError(message="No such summary", details={"number": number})


class MeetingAssistantService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.records = MeetingRecordService(db)

    async def summaries(self, meeting: Meeting) -> list[MeetingSummary]:
        return await meeting_repo.list_summaries(self.db, meeting.id)

    async def summary(
        self, meeting: Meeting, *, number: int | None
    ) -> tuple[MeetingSummary, list[MeetingTaskCandidate]]:
        """A summary - the one read when none is named - with its action items.

        An edit's action items are those of the summary it was copied from.

        Raises:
            NotFoundError: No such summary, or none is read yet.
        """
        wanted = meeting.current_summary if number is None else number
        summary = (
            None if wanted is None else await meeting_repo.get_summary(self.db, meeting.id, wanted)
        )
        if summary is None:
            raise _no_summary(number)
        candidates = await meeting_repo.list_candidates(
            self.db, meeting.id, summary_number=summary.based_on or summary.number
        )
        return summary, candidates

    async def comparison(
        self, ctx: AuthContext, meeting: Meeting, number: int
    ) -> SummaryComparison:
        """What reading summary `number` instead of the one read would change.

        Raises:
            NotFoundError: No such summary, or none is read yet.
            ConflictError: It is the summary read, or not ready to read.
        """
        read = await self.summary(meeting, number=None)
        other = await self.summary(meeting, number=number)
        if other[0].number == read[0].number or other[0].status != SummaryStatus.READY.value:
            raise ConflictError(
                message="Compare another summary, ready to read, with the one read",
                details={"number": number, "status": other[0].status},
            )
        return await compare(self.db, ctx, meeting, read, other)

    async def edit(
        self, ctx: AuthContext, meeting_id: UUID, data: SummaryEdit
    ) -> tuple[MeetingSummary, list[MeetingTaskCandidate]]:
        """Edit the summary read, in a version of the owner's own.

        Raises:
            NotFoundError: They may not read the meeting, or it has no summary read.
            AuthorizationError: It is not theirs.
            ConflictError: It moved on since `expected_revision`.
        """
        meeting = await self.records.own(ctx, meeting_id, data.expected_revision)
        current, _ = await self.summary(meeting, number=None)
        user_id = member_of(ctx)
        before = {"body": current.body, "decisions": list(current.decisions)}
        decisions = current.decisions if data.decisions is None else data.decisions
        after = {"body": data.body, "decisions": list(decisions)}
        if before != after:
            edit = current
            if current.origin != SummaryOrigin.EDIT.value:
                edit = await meeting_repo.add_summary(
                    self.db,
                    meeting,
                    origin=SummaryOrigin.EDIT,
                    status=SummaryStatus.READY,
                    preset=current.preset,
                    transcript_version=current.transcript_version,
                    created_by_user_id=user_id,
                    based_on=current,
                )
            edit.body = data.body
            # A decision kept as it was keeps the line it was agreed in; a written one has none.
            heard = dict(zip(current.decisions, current.decision_lines, strict=False))
            edit.decisions = list(decisions)
            edit.decision_lines = [heard.get(decision) for decision in decisions]
            await meeting_repo.add_correction(
                self.db,
                meeting,
                user_id=user_id,
                kind=CorrectionKind.SUMMARY,
                target=str(edit.number),
                before=before,
                after=after,
            )
            meeting.current_summary = edit.number
            await self.db.flush()
        return await self.summary(meeting, number=None)

    async def resummarize(
        self, ctx: AuthContext, meeting_id: UUID, data: SummaryRequest
    ) -> MeetingSummary:
        """Queue another summary of the transcript read, as a version to review.

        Raises:
            NotFoundError: They may not read the meeting.
            AuthorizationError: It is not theirs.
            ConflictError: The transcript is still being written, or a summary already is.
            BadRequestError: The transcript read holds no line to summarize.
        """
        meeting = await self.records.owned(ctx, meeting_id)
        await transcript_settled(self.db, meeting)
        if await meeting_repo.summary_in_progress(self.db, meeting.id):
            raise ConflictError(
                message="A summary of this meeting is already being written",
                details={"meeting_id": meeting_id},
            )
        summary = await queue_summary(
            self.db,
            meeting,
            created_by=member_of(ctx),
            preset=None if data.preset is None else AssistantPreset(data.preset),
        )
        if summary is None:
            raise BadRequestError(
                message="The transcript read holds nothing to summarize",
                details={"version": meeting.current_version},
            )
        return summary

    async def redeliver(
        self, ctx: AuthContext, meeting_id: UUID, number: int, data: SummaryRedelivery
    ) -> tuple[MeetingSummary, list[MeetingTaskCandidate]]:
        """Deliver once more the one effect of a summary that failed, and nothing else.

        Raises:
            NotFoundError: They may not read the meeting, or it has no such summary.
            AuthorizationError: It is not theirs.
            ConflictError: That effect of the summary did not fail.
        """
        meeting = await self.records.owned(ctx, meeting_id)
        summary = await meeting_repo.get_summary(self.db, meeting.id, number)
        if summary is None:
            raise _no_summary(number)
        await redeliver(self.db, ctx, meeting, summary, DeliveryEffect(data.effect))
        return await self.summary(meeting, number=number)

    async def add_tasks(
        self, ctx: AuthContext, meeting_id: UUID, data: TasksAdd
    ) -> list[MeetingTaskCandidate]:
        """Add action items to the meeting's task board: its project's, or the owner's own.

        Raises:
            NotFoundError: They may not read the meeting, or an item is not one of its.
            AuthorizationError: It is not theirs.
        """
        meeting = await self.records.owned(ctx, meeting_id)
        candidates = await meeting_repo.get_candidates(self.db, meeting.id, data.candidate_ids)
        missing = set(data.candidate_ids) - {candidate.id for candidate in candidates}
        if missing:
            raise NotFoundError(
                message="No such action item in this meeting",
                details={"candidate_ids": sorted(str(item) for item in missing)},
            )
        await add_tasks(self.db, ctx, meeting, candidates)
        return candidates

    async def decide(
        self, ctx: AuthContext, meeting_id: UUID, candidate_id: UUID, data: CandidateDecision
    ) -> MeetingTaskCandidate:
        """Dismiss an action item, propose a dismissed one again, or correct its title,
        owner or due day before it is added.

        A corrected owner is linked to an account only as the assistant's are: a
        participant matched by e-mail under that name.

        Raises:
            NotFoundError: They may not read the meeting, or it has no such item.
            AuthorizationError: It is not theirs.
            ConflictError: The item is already a task.
        """
        meeting = await self.records.owned(ctx, meeting_id)
        found = await meeting_repo.get_candidates(self.db, meeting.id, [candidate_id])
        if not found:
            raise NotFoundError(
                message="No such action item in this meeting",
                details={"candidate_id": candidate_id},
            )
        candidate = found[0]
        if candidate.state == CandidateState.ADDED.value:
            raise ConflictError(
                message="This action item is already a task; change it on its task board",
                details={"task_id": candidate.task_id},
            )
        sent = data.model_fields_set
        if data.state is not None:
            candidate.state = data.state
        if data.title is not None:
            candidate.title = data.title
        if "assignee_name" in sent:
            name = data.assignee_name or None
            accounts = participant_accounts(
                await meeting_repo.list_participants(self.db, meeting.id)
            )
            candidate.assignee_name = name
            candidate.assignee_user_id = accounts.get(name.casefold()) if name else None
        if "due_on" in sent:
            candidate.due_on = data.due_on
        candidate.decided_by_user_id = member_of(ctx)
        await self.db.flush()
        return candidate

    async def preparation(self, ctx: AuthContext, meeting: Meeting) -> MeetingPreparation:
        """What the next meeting of this one's series starts from, as the reader may see it.

        It is what the assistant is given for that meeting: the series' latest meeting
        with a summary, its decisions, and its action items read from the task board.
        """
        latest = await meeting_repo.previous_in_series(self.db, meeting, before_it=False)
        if latest is not None and latest.id != meeting.id:
            try:
                latest = await self.records.readable(ctx, latest.id)
            except NotFoundError:
                latest = None
        found = await follow_up(self.db, ctx, latest)
        if found is None:
            return MeetingPreparation(source=None, decisions=[], open=[], closed=[], suggested=[])
        return MeetingPreparation(
            source=PreparationSource(
                meeting_id=found.meeting.id,
                title=found.meeting.title,
                platform=found.meeting.platform,
                created_at=found.meeting.created_at,
                summary_number=found.summary.number,
                revision=found.meeting.revision,
                by_person=found.summary.origin == SummaryOrigin.EDIT,
                owned=found.meeting.user_id == ctx.user_id,
            ),
            decisions=list(found.summary.decisions),
            open=[_on_board(entry) for entry in found.open],
            closed=[_on_board(entry) for entry in found.closed],
            suggested=[
                PreparedItem(
                    candidate_id=item.id,
                    title=item.title,
                    heard_title=item.title,
                    assignee_name=item.assignee_name,
                    status=None,
                    due_at=None,
                    heard_due_on=item.due_on,
                    task_table_id=None,
                    changed=[],
                )
                for item in found.suggested
            ],
        )

    async def meeting_settings(
        self, ctx: AuthContext, meeting_id: UUID
    ) -> tuple[MeetingAssistantSettings | None, EffectiveAssistantSettings]:
        """The meeting's own settings, and what applies once its scopes are merged.

        Raises:
            NotFoundError: They may not read the meeting.
        """
        meeting = await self.records.readable(ctx, meeting_id)
        rows = await settings_rows(self.db, meeting)
        own = next((row for source, row in rows if source == "meeting"), None)
        resolved = merge_settings([row for _, row in rows])
        sources: dict[str, SettingsSource] = {
            field: next(
                (source for source, row in rows if getattr(row, field) is not None), "default"
            )
            for field in _SINGLE_FIELDS
        }
        return own, EffectiveAssistantSettings(
            preset=resolved.preset.value,
            instructions=list(resolved.instructions),
            auto_add_tasks=resolved.auto_add_tasks,
            post_to_conversation=resolved.post_to_conversation,
            notify=resolved.notify,
            remember_decisions=resolved.remember_decisions,
            sources=sources,
        )

    async def put_meeting_settings(
        self, ctx: AuthContext, meeting_id: UUID, data: AssistantSettingsWrite
    ) -> tuple[MeetingAssistantSettings | None, EffectiveAssistantSettings]:
        """Replace the meeting's own settings.

        Raises:
            NotFoundError: They may not read the meeting.
            AuthorizationError: It is not theirs.
        """
        meeting = await self.records.owned(ctx, meeting_id)
        await self._put(ctx, "meeting_id", meeting.id, data)
        return await self.meeting_settings(ctx, meeting_id)

    async def _series(self, ctx: AuthContext, series_id: UUID) -> UUID:
        series = await meeting_repo.get_series(
            self.db, series_id, organization_id=ctx.organization_id
        )
        if series is None or series.user_id != member_of(ctx):
            raise NotFoundError(message="No such series", details={"series_id": series_id})
        return series.id

    async def series_settings(
        self, ctx: AuthContext, series_id: UUID
    ) -> MeetingAssistantSettings | None:
        """A series' settings; a series is its member's own.

        Raises:
            NotFoundError: It is not a series of theirs.
        """
        return await meeting_repo.get_settings(
            self.db, "series_id", await self._series(ctx, series_id)
        )

    async def put_series_settings(
        self, ctx: AuthContext, series_id: UUID, data: AssistantSettingsWrite
    ) -> MeetingAssistantSettings:
        """Replace a series' settings.

        Raises:
            NotFoundError: It is not a series of theirs.
        """
        return await self._put(ctx, "series_id", await self._series(ctx, series_id), data)

    async def _project(self, ctx: AuthContext, project_id: UUID, perm: Perm) -> UUID:
        project = await project_repo.get(self.db, project_id, organization_id=ctx.organization_id)
        if project is None or not await resolve_access(
            self.db, ctx, project, Perm.PROJECTS_VIEW, resource_type=PROJECT
        ):
            raise NotFoundError(message="Project not found", details={"project_id": project_id})
        if not await resolve_access(self.db, ctx, project, perm, resource_type=PROJECT):
            raise AuthorizationError(
                message="Only those who may edit the project change how its meetings are summarized",
                details={"project_id": project_id},
            )
        return project.id

    async def project_settings(
        self, ctx: AuthContext, project_id: UUID
    ) -> MeetingAssistantSettings | None:
        """A project's settings, read by anyone who sees the project.

        Raises:
            NotFoundError: They may not see the project.
        """
        return await meeting_repo.get_settings(
            self.db, "project_id", await self._project(ctx, project_id, Perm.PROJECTS_VIEW)
        )

    async def put_project_settings(
        self, ctx: AuthContext, project_id: UUID, data: AssistantSettingsWrite
    ) -> MeetingAssistantSettings:
        """Replace a project's settings.

        Raises:
            NotFoundError: They may not see the project.
            AuthorizationError: They may not edit it.
        """
        scope_id = await self._project(ctx, project_id, Perm.PROJECTS_EDIT)
        return await self._put(ctx, "project_id", scope_id, data)

    async def _put(
        self, ctx: AuthContext, scope: SettingsScope, scope_id: UUID, data: AssistantSettingsWrite
    ) -> MeetingAssistantSettings:
        values = data.model_dump()
        values["instructions"] = (data.instructions or "").strip() or None
        return await meeting_repo.put_settings(
            self.db,
            scope,
            scope_id,
            organization_id=ctx.organization_id,
            values=values,
            updated_by_user_id=member_of(ctx),
        )
