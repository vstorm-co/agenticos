"""What members do with meetings in the console (#2093).

A meeting is its owner's record - the member who sent the bot - and only they
correct, share or annotate it. Others read it through a share the owner gave them
or through the project it was put in, as they read that project's chats.

Every correction names the `revision` it was made on and is refused when the
meeting moved on since, so two tabs, or two people, never overwrite each other
unseen; each is kept in `meeting_corrections` with what it changed.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.untrusted_text import as_data
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.conversation import Conversation
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    AttachmentKind,
    CorrectionKind,
    FinalPassStatus,
    Meeting,
    MeetingAttachment,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingParticipant,
    MeetingShare,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
    ParticipantSource,
    SummaryStatus,
    TranscriptOrigin,
)
from app.db.models.user import User
from app.repositories import conversation_repo, meeting_repo, project_repo
from app.schemas.meeting import (
    AttachmentCreate,
    LineCorrection,
    MeetingDetail,
    MeetingFileRemovalRead,
    MeetingItem,
    MeetingKept,
    MeetingUpdate,
    ParticipantCreate,
    SpeakerMapping,
)
from app.services.access import PROJECT, resolve_access, visible_resource_ids
from app.services.meetings import transcripts
from app.services.meetings.removals import FINISHED_KEPT
from app.services.meetings.service import member_of

HISTORY_LIMIT = 200

_BUSY = (FinalPassStatus.QUEUED.value, FinalPassStatus.RUNNING.value)


def _missing(meeting_id: UUID) -> NotFoundError:
    return NotFoundError(message="No such meeting", details={"meeting_id": meeting_id})


async def transcript_settled(db: AsyncSession, meeting: Meeting) -> None:
    """Refuse a correction while the bot, the final pass or a live minute may still write it.

    Raises:
        ConflictError: The bot is in the call, the pass over its audio has not ended,
            or a minute the captions missed is still being transcribed into it.
    """
    if (
        meeting.status in ACTIVE_MEETING_STATUSES
        or meeting.final_status in _BUSY
        or await meeting_repo.live_segments_unsettled(db, meeting.id)
    ):
        raise ConflictError(
            message="The transcript is still being written; correct it once the bot has left and its final pass has ended",
            details={"status": meeting.status, "final_status": meeting.final_status},
        )


class MeetingRecordService:
    """Reading, correcting, sharing and annotating meetings, as the console does."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _visible_projects(self, ctx: AuthContext, user_id: UUID) -> list[UUID]:
        if not ctx.role:
            return []
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=PROJECT, perm=Perm.PROJECTS_VIEW
        )
        return await project_repo.visible_ids(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            see_all=shared is None,
            shared_ids=[] if shared is None else shared,
        )

    async def list_meetings(
        self,
        ctx: AuthContext,
        *,
        owned_only: bool,
        project_id: UUID | None,
        series_id: UUID | None,
        skip: int,
        limit: int,
    ) -> tuple[list[Meeting], int]:
        """The meetings the member may read, newest first."""
        user_id = member_of(ctx)
        return await meeting_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            project_ids=[] if owned_only else await self._visible_projects(ctx, user_id),
            owned_only=owned_only,
            project_id=project_id,
            series_id=series_id,
            skip=skip,
            limit=limit,
        )

    async def readable(self, ctx: AuthContext, meeting_id: UUID) -> Meeting:
        """A meeting the member owns, was shared, or sees through its project.

        Raises:
            NotFoundError: There is no such meeting they may read.
        """
        user_id = member_of(ctx)
        meeting = await meeting_repo.get(self.db, meeting_id, organization_id=ctx.organization_id)
        if meeting is None:
            raise _missing(meeting_id)
        if meeting.user_id == user_id or await meeting_repo.is_shared_with(
            self.db, meeting.id, user_id
        ):
            return meeting
        if meeting.project_id is not None:
            project = await project_repo.get(
                self.db, meeting.project_id, organization_id=ctx.organization_id
            )
            if project is not None and await resolve_access(
                self.db, ctx, project, Perm.PROJECTS_VIEW, resource_type=PROJECT
            ):
                return meeting
        raise _missing(meeting_id)

    async def ask(self, ctx: AuthContext, meeting_id: UUID) -> tuple[Conversation, Meeting]:
        """Open the member's private chat about a meeting they may read.

        The chat starts with the member's turn naming the meeting, and the meeting's
        summary, call chat and transcript reach the agent with that turn, fenced as data:
        anyone in the call could have said something that reads as an instruction. The
        turn says when they were taken and how much of the transcript they hold; they
        are not updated, so asking again opens a new chat with what is recorded now.

        Raises:
            NotFoundError: There is no such meeting they may read.
        """
        from app.services.meetings.summaries import ask_material

        meeting = await self.readable(ctx, meeting_id)
        user_id = member_of(ctx)
        title = meeting.title or "Untitled meeting"
        material = await ask_material(self.db, meeting)
        conversation = await conversation_repo.create_conversation(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            title=f"About: {title}"[:255],
        )
        await conversation_repo.create_message(
            self.db,
            conversation_id=conversation.id,
            role="user",
            content=(
                f"I have questions about the meeting “{title}” of {meeting.created_at:%Y-%m-%d}."
                f"\n\n{material.scope}"
            ),
            attachment_context="\n\n"
            + as_data("The meeting, as the platform recorded it:", material.text),
            author_user_id=user_id,
        )
        return conversation, meeting

    async def detail(self, ctx: AuthContext, meeting: Meeting) -> MeetingDetail:
        """The meeting as its page reads it, the same after a change as on a read."""
        transcript, summary, records = await meeting_repo.kept_parts(self.db, meeting.id)
        kept = MeetingKept(
            audio=meeting.audio_segments > 0 and meeting.audio_deleted_at is None,
            transcript=transcript,
            summary=summary,
            records=records,
        )
        lines = await meeting_repo.lines_read(self.db, [meeting])
        removal = (
            await meeting_repo.latest_file_removal(
                self.db,
                meeting.id,
                user_id=meeting.user_id,
                finished_after=datetime.now(UTC) - FINISHED_KEPT,
            )
            if ctx.user_id == meeting.user_id
            else None
        )
        return MeetingDetail.of(
            meeting,
            reader=ctx.user_id,
            processing=await self.processing(meeting),
            kept=kept,
            lines=lines.get(meeting.id, 0),
            file_removal=None
            if removal is None
            else MeetingFileRemovalRead.model_validate(removal),
        )

    async def listed(self, ctx: AuthContext, meetings: Sequence[Meeting]) -> list[MeetingItem]:
        """The meetings as a list shows them, each with the line count of the version it reads."""
        lines = await meeting_repo.lines_read(self.db, meetings)
        return [
            MeetingItem.of(meeting, reader=ctx.user_id, lines=lines.get(meeting.id, 0))
            for meeting in meetings
        ]

    async def processing(self, meeting: Meeting) -> bool:
        """Whether the pass over the audio, a live minute, or a summary is still being written."""
        return (
            meeting.final_status in _BUSY
            or await meeting_repo.live_segments_unsettled(self.db, meeting.id)
            or await meeting_repo.summary_in_progress(self.db, meeting.id)
        )

    async def transcribe_again(self, ctx: AuthContext, meeting_id: UUID) -> Meeting:
        """Transcribe the recording again after the pass over it failed or could not run.

        Raises:
            NotFoundError: They may not read the meeting.
            AuthorizationError: It is not theirs.
            ConflictError: No recording is left, or the pass did not fail.
        """
        meeting = await self.owned(ctx, meeting_id)
        await transcripts.transcribe_again(self.db, meeting)
        return meeting

    async def owned(self, ctx: AuthContext, meeting_id: UUID) -> Meeting:
        """The member's own meeting, locked.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: They read it but did not send its bot.
        """
        return await self.own(ctx, meeting_id, None)

    async def own(
        self, ctx: AuthContext, meeting_id: UUID, expected_revision: int | None
    ) -> Meeting:
        """The member's own meeting, locked; at `expected_revision` when one is given.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: They read it but did not send its bot.
            ConflictError: It was corrected since `expected_revision`.
        """
        meeting = await self.readable(ctx, meeting_id)
        if meeting.user_id != ctx.user_id:
            raise AuthorizationError(
                message="Only the member who sent the bot can change this meeting",
                details={"meeting_id": meeting_id},
            )
        locked = await meeting_repo.lock(self.db, meeting.id)
        if locked is None:
            raise _missing(meeting_id)
        if expected_revision is not None and locked.revision != expected_revision:
            raise ConflictError(
                message="The meeting was changed since you opened it; reload it and try again",
                details={"revision": locked.revision, "expected_revision": expected_revision},
            )
        return locked

    async def update(self, ctx: AuthContext, meeting_id: UUID, data: MeetingUpdate) -> Meeting:
        """Correct the meeting's title, project, the transcript version or summary read, or
        take it out of its series.

        Raises:
            NotFoundError: They may not read it, or the project is not one they see.
            AuthorizationError: It is not theirs, or the project is not one they may work in.
            ConflictError: It moved on since `expected_revision`, or the version cannot be read yet.
            BadRequestError: No such transcript version, or no such ready summary.
        """
        meeting = await self.own(ctx, meeting_id, data.expected_revision)
        user_id = member_of(ctx)
        sent = data.model_fields_set
        title = data.title or None
        if "title" in sent and title != meeting.title:
            await meeting_repo.add_correction(
                self.db,
                meeting,
                user_id=user_id,
                kind=CorrectionKind.TITLE,
                target=None,
                before={"title": meeting.title},
                after={"title": title},
            )
            meeting.title = title
        if "project_id" in sent:
            await self._move(
                ctx, meeting, data.project_id, remember=data.remember_project_for_series
            )
        if data.current_version is not None and data.current_version != meeting.current_version:
            await transcript_settled(self.db, meeting)
            version = await meeting_repo.get_version(self.db, meeting.id, data.current_version)
            if version is None or version.status != "ready":
                raise BadRequestError(
                    message="That transcript version is not one that can be read",
                    details={"version": data.current_version},
                )
            await meeting_repo.add_correction(
                self.db,
                meeting,
                user_id=user_id,
                kind=CorrectionKind.VERSION,
                target=None,
                before={"version": meeting.current_version},
                after={"version": version.number},
            )
            meeting.current_version = version.number
        if data.current_summary is not None and data.current_summary != meeting.current_summary:
            summary = await meeting_repo.get_summary(self.db, meeting.id, data.current_summary)
            if summary is None or summary.status != SummaryStatus.READY.value:
                raise BadRequestError(
                    message="That summary is not one that can be read",
                    details={"summary": data.current_summary},
                )
            await meeting_repo.add_correction(
                self.db,
                meeting,
                user_id=user_id,
                kind=CorrectionKind.SUMMARY_VERSION,
                target=None,
                before={"summary": meeting.current_summary},
                after={"summary": summary.number},
            )
            meeting.current_summary = summary.number
        if data.leave_series and meeting.series_id is not None:
            await meeting_repo.add_correction(
                self.db,
                meeting,
                user_id=user_id,
                kind=CorrectionKind.SERIES,
                target=str(meeting.series_id),
                before=None,
                after=None,
            )
            meeting.series_id = None
            meeting.series_left = True
        await self.db.flush()
        return meeting

    async def _move(
        self, ctx: AuthContext, meeting: Meeting, project_id: UUID | None, *, remember: bool
    ) -> None:
        if project_id is not None:
            project = await project_repo.get(
                self.db, project_id, organization_id=ctx.organization_id
            )
            if project is None or not await resolve_access(
                self.db, ctx, project, Perm.PROJECTS_VIEW, resource_type=PROJECT
            ):
                raise NotFoundError(message="Project not found", details={"project_id": project_id})
            if not await resolve_access(
                self.db, ctx, project, Perm.PROJECTS_USE, resource_type=PROJECT
            ):
                raise AuthorizationError(
                    message="You can see this project but not work in it, so a meeting cannot go there",
                    details={"project_id": project_id},
                )
        if project_id != meeting.project_id:
            await meeting_repo.add_correction(
                self.db,
                meeting,
                user_id=member_of(ctx),
                kind=CorrectionKind.PROJECT,
                target=None,
                before={"project_id": str(meeting.project_id) if meeting.project_id else None},
                after={"project_id": str(project_id) if project_id else None},
            )
            meeting.project_id = project_id
        if remember and meeting.series_id is not None:
            await meeting_repo.remember_series_project(self.db, meeting.series_id, project_id)

    async def versions(self, meeting: Meeting) -> list[MeetingTranscriptVersion]:
        return await meeting_repo.list_versions(self.db, meeting.id)

    async def transcript(
        self, meeting: Meeting, *, version: int | None, after: int | None = None
    ) -> tuple[int, list[MeetingTranscriptLine], dict[str, str]]:
        """A version's lines - the one read when none is named - and the corrected speaker names.

        With `after`, only the lines added since line `after`, for a reader following a
        transcript still being written.

        Raises:
            NotFoundError: No such version.
        """
        number = meeting.current_version if version is None else version
        if (
            version is not None
            and await meeting_repo.get_version(self.db, meeting.id, number) is None
        ):
            raise NotFoundError(message="No such transcript version", details={"version": version})
        lines = await meeting_repo.list_lines(self.db, meeting.id, version=number, after=after)
        return number, lines, await meeting_repo.speaker_names(self.db, meeting.id)

    async def correct_line(
        self, ctx: AuthContext, meeting_id: UUID, seq: int, data: LineCorrection
    ) -> tuple[MeetingTranscriptLine, str]:
        """Correct a line of the version read, copying it into an edit version first if it is not one.

        Returns the line with its speaker's name as corrected.

        Raises:
            NotFoundError: They may not read it, or the version has no such line.
            AuthorizationError: It is not theirs.
            ConflictError: It moved on since `expected_revision`, or the transcript is still being written.
        """
        meeting = await self.own(ctx, meeting_id, data.expected_revision)
        await transcript_settled(self.db, meeting)
        user_id = member_of(ctx)
        line = await meeting_repo.get_line(
            self.db, meeting.id, version=meeting.current_version, seq=seq
        )
        if line is None:
            raise NotFoundError(message="No such transcript line", details={"seq": seq})
        text = line.text if data.text is None else data.text
        speaker = line.speaker if data.speaker is None else data.speaker
        if (text, speaker) != (line.text, line.speaker):
            line = await self._correct(meeting, line, text=text, speaker=speaker, user_id=user_id)
        names = await meeting_repo.speaker_names(self.db, meeting.id)
        return line, names.get(line.speaker, line.speaker)

    async def _correct(
        self,
        meeting: Meeting,
        line: MeetingTranscriptLine,
        *,
        text: str,
        speaker: str,
        user_id: UUID,
    ) -> MeetingTranscriptLine:
        seq = line.seq
        before = {"text": line.text, "speaker": line.speaker}
        version = await meeting_repo.current_version_of(self.db, meeting)
        if version.origin != TranscriptOrigin.EDIT.value:
            # Every pass stays as it was made: corrections go to a copy, which is then the one read.
            copy = await meeting_repo.copy_version(self.db, meeting, version, user_id=user_id)
            meeting.current_version = copy.number
            line = await meeting_repo.line_of(self.db, meeting.id, version=copy.number, seq=seq)
        line.text, line.speaker = text, speaker
        if (
            speaker
            and await meeting_repo.participant_for_speaker(self.db, meeting.id, speaker) is None
        ):
            await meeting_repo.add_participant(
                self.db,
                meeting.id,
                name=speaker,
                speaker=speaker,
                email=None,
                user_id=None,
                source=ParticipantSource.MANUAL,
            )
        await meeting_repo.add_correction(
            self.db,
            meeting,
            user_id=user_id,
            kind=CorrectionKind.LINE,
            target=f"{meeting.current_version}:{seq}",
            before=before,
            after={"text": text, "speaker": speaker},
        )
        return line

    async def participants(self, meeting: Meeting) -> list[MeetingParticipant]:
        return await meeting_repo.list_participants(self.db, meeting.id)

    async def map_speaker(
        self, ctx: AuthContext, meeting_id: UUID, data: SpeakerMapping
    ) -> MeetingParticipant:
        """Say who a speaker is: a name, and the e-mail that makes them a member if one has it.

        Someone already listed by that e-mail without a speaker, such as an invitee,
        becomes that speaker rather than a second entry.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: It is not theirs.
            ConflictError: It moved on since `expected_revision`.
        """
        meeting = await self.own(ctx, meeting_id, data.expected_revision)
        email = str(data.email).lower() if data.email is not None else None
        user_id = (
            await meeting_repo.member_by_email(
                self.db, organization_id=meeting.organization_id, email=email
            )
            if email is not None
            else None
        )
        participant = await meeting_repo.participant_for_speaker(self.db, meeting.id, data.speaker)
        before = (
            None if participant is None else {"name": participant.name, "email": participant.email}
        )
        known = await meeting_repo.list_participants(self.db, meeting.id) if email else []
        invited = next((p for p in known if p.email == email and p.speaker is None), None)
        if invited is not None:
            # Someone already known by that e-mail - invited, or added - is who spoke:
            # one person, now heard, never two rows.
            if participant is not None:
                await meeting_repo.delete_participant(self.db, participant)
            invited.speaker = data.speaker
            participant = invited
        if participant is None:
            participant = await meeting_repo.add_participant(
                self.db,
                meeting.id,
                name=data.name,
                speaker=data.speaker,
                email=email,
                user_id=user_id,
                source=ParticipantSource.MANUAL,
            )
        else:
            participant.name, participant.email, participant.user_id = data.name, email, user_id
        await meeting_repo.add_correction(
            self.db,
            meeting,
            user_id=member_of(ctx),
            kind=CorrectionKind.SPEAKER,
            target=data.speaker,
            before=before,
            after={"name": data.name, "email": email},
        )
        await self.db.flush()
        return participant

    async def add_participant(
        self, ctx: AuthContext, meeting_id: UUID, data: ParticipantCreate
    ) -> MeetingParticipant:
        """Add someone who was in the call by their e-mail.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: It is not theirs.
            ConflictError: Someone with that e-mail is already a participant.
        """
        meeting = await self.own(ctx, meeting_id, None)
        email = str(data.email).lower()
        if any(p.email == email for p in await meeting_repo.list_participants(self.db, meeting.id)):
            raise ConflictError(
                message="Someone with that e-mail is already in this meeting",
                details={"email": email},
            )
        return await meeting_repo.add_participant(
            self.db,
            meeting.id,
            name=data.name,
            speaker=None,
            email=email,
            user_id=await meeting_repo.member_by_email(
                self.db, organization_id=meeting.organization_id, email=email
            ),
            source=ParticipantSource.MANUAL,
        )

    async def remove_participant(
        self, ctx: AuthContext, meeting_id: UUID, participant_id: UUID
    ) -> None:
        """Take someone off the meeting's participants.

        Raises:
        NotFoundError: They may not read it, or it has no such participant.
        AuthorizationError: It is not theirs.
        """
        meeting = await self.own(ctx, meeting_id, None)
        participant = await meeting_repo.get_participant(self.db, meeting.id, participant_id)
        if participant is None:
            raise NotFoundError(
                message="No such participant", details={"participant_id": participant_id}
            )
        await meeting_repo.delete_participant(self.db, participant)

    async def history(self, meeting: Meeting) -> list[MeetingCorrection]:
        """The newest corrections first."""
        return await meeting_repo.list_corrections(self.db, meeting.id, limit=HISTORY_LIMIT)

    async def shares(self, ctx: AuthContext, meeting_id: UUID) -> list[tuple[MeetingShare, User]]:
        """Who the member's meeting is shared with.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: It is not theirs.
        """
        meeting = await self.own(ctx, meeting_id, None)
        return await meeting_repo.list_shares(self.db, meeting.id)

    async def share(self, ctx: AuthContext, meeting_id: UUID, user_id: UUID) -> None:
        """Let a member of the organization read the meeting.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: It is not theirs.
            BadRequestError: That person is not an active member here, or is its owner.
        """
        meeting = await self.own(ctx, meeting_id, None)
        if user_id == meeting.user_id or not await meeting_repo.is_member(
            self.db, organization_id=meeting.organization_id, user_id=user_id
        ):
            raise BadRequestError(
                message="A meeting can be shared only with another active member of this organization",
                details={"user_id": user_id},
            )
        await meeting_repo.add_share(
            self.db, meeting.id, user_id=user_id, shared_by=meeting.user_id
        )

    async def unshare(self, ctx: AuthContext, meeting_id: UUID, user_id: UUID) -> None:
        """Stop sharing the meeting with a member.

        Raises:
        NotFoundError: They may not read it, or it is not shared with that person.
        AuthorizationError: It is not theirs.
        """
        meeting = await self.own(ctx, meeting_id, None)
        if not await meeting_repo.delete_share(self.db, meeting.id, user_id):
            raise NotFoundError(
                message="This meeting is not shared with that person", details={"user_id": user_id}
            )

    async def share_proposal(
        self, ctx: AuthContext, meeting_id: UUID
    ) -> list[tuple[User, list[str]]]:
        """Members recognized among the participants by e-mail who cannot read it yet.

        Raises:
            NotFoundError: They may not read it.
            AuthorizationError: It is not theirs.
        """
        meeting = await self.own(ctx, meeting_id, None)
        return await meeting_repo.share_proposal(self.db, meeting)

    async def attachments(self, meeting: Meeting) -> list[MeetingAttachment]:
        return await meeting_repo.list_attachments(self.db, meeting.id)

    async def chat(self, meeting: Meeting, *, after: int | None = None) -> list[MeetingChatMessage]:
        """The call's chat; with `after`, only the messages from message `after` on."""
        return await meeting_repo.list_chat(self.db, meeting.id, after=after)

    async def attach(
        self, ctx: AuthContext, meeting_id: UUID, data: AttachmentCreate
    ) -> MeetingAttachment:
        """Give the meeting context: a note, one of the member's uploads, or a meeting they may read.

        Raises:
            NotFoundError: They may not read it, or the earlier meeting.
            AuthorizationError: It is not theirs.
            BadRequestError: The upload is not theirs, or the meeting would be its own attachment.
        """
        meeting = await self.own(ctx, meeting_id, None)
        user_id = member_of(ctx)
        if data.chat_file_id is not None and (
            await meeting_repo.own_chat_file(
                self.db,
                data.chat_file_id,
                organization_id=meeting.organization_id,
                user_id=user_id,
            )
            is None
        ):
            raise BadRequestError(
                message="That is not a file you uploaded here",
                details={"chat_file_id": data.chat_file_id},
            )
        if data.linked_meeting_id is not None:
            if data.linked_meeting_id == meeting.id:
                raise BadRequestError(message="A meeting cannot be its own attachment")
            await self.readable(ctx, data.linked_meeting_id)
        return await meeting_repo.add_attachment(
            self.db,
            meeting.id,
            kind=data.kind,
            title=data.title,
            note=data.note if data.kind is AttachmentKind.NOTE else None,
            chat_file_id=data.chat_file_id,
            linked_meeting_id=data.linked_meeting_id,
            added_by=user_id,
        )

    async def detach(self, ctx: AuthContext, meeting_id: UUID, attachment_id: UUID) -> None:
        """Take an attachment off the meeting.

        Raises:
        NotFoundError: They may not read it, or it has no such attachment.
        AuthorizationError: It is not theirs.
        """
        meeting = await self.own(ctx, meeting_id, None)
        if not await meeting_repo.delete_attachment(self.db, meeting.id, attachment_id):
            raise NotFoundError(
                message="No such attachment", details={"attachment_id": attachment_id}
            )
