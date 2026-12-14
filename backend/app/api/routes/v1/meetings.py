"""Meetings in the console: read them, correct them, share them, give them context, and
work with their summaries and action items, and send bots to the calls on the
reader's calendars (#2093).

Console-only for now: the routes are not part of the public API. A meeting is its
owner's record, so everything that changes one is refused to anyone else, and
everything that reads one is open to whoever it is shared with or whose project
holds it.
"""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    Auth,
    CurrentUser,
    MeetingAccountSvc,
    MeetingAssistantSvc,
    MeetingCalendarSvc,
    MeetingFileRemovalSvc,
    MeetingReadinessSvc,
    MeetingRecordSvc,
    MeetingSvc,
    require,
)
from app.core.permissions import Perm
from app.schemas.browser_sign_in import SignInSessionRead
from app.schemas.meeting import (
    AssistantSettingsRead,
    AssistantSettingsWrite,
    AttachmentCreate,
    AttachmentRead,
    CalendarEventRequest,
    CalendarJoinRead,
    CalendarSettingsRead,
    CalendarSettingsWrite,
    CandidateDecision,
    ChatMessageRead,
    CorrectionRead,
    LineCorrection,
    MeetingAskRead,
    MeetingAssistantRead,
    MeetingDetail,
    MeetingErase,
    MeetingFileRemovalRead,
    MeetingGoogleAccountRead,
    MeetingList,
    MeetingReadiness,
    MeetingSend,
    MeetingShareRead,
    MeetingUpdate,
    ParticipantCreate,
    ParticipantRead,
    SeriesFollow,
    ShareCreate,
    ShareProposalRead,
    SpeakerMapping,
    SummaryComparison,
    SummaryEdit,
    SummaryRead,
    SummaryRedelivery,
    SummaryVersionRead,
    TaskCandidateRead,
    TasksAdd,
    TranscriptLineRead,
    TranscriptRead,
    TranscriptVersionRead,
    UpcomingMeetingList,
)

router = APIRouter()


@router.get("", response_model=MeetingList)
async def list_meetings(
    service: MeetingRecordSvc,
    ctx: Auth,
    owned: bool = Query(default=False, description="Only the meetings the reader sent a bot to."),
    project_id: UUID | None = None,
    series_id: UUID | None = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> Any:
    """The meetings the reader may read, newest first: their own, shared with them, or in a project they see."""
    items, total = await service.list_meetings(
        ctx,
        owned_only=owned,
        project_id=project_id,
        series_id=series_id,
        skip=skip,
        limit=limit,
    )
    return MeetingList(items=await service.listed(ctx, items), total=total)


@router.post("", response_model=MeetingDetail, status_code=status.HTTP_201_CREATED)
async def send_bot(
    data: MeetingSend, service: MeetingSvc, records: MeetingRecordSvc, ctx: Auth
) -> Any:
    """Send a bot to the meeting at a link, as the agent picked or the AgenticOS agent."""
    meeting = await service.send(
        ctx,
        url=data.url,
        agent_id=data.agent_id,
        request_key=data.request_key,
        join_as=data.join_as,
        project_id=data.project_id,
        instructions=data.instructions,
    )
    return await records.detail(ctx, meeting)


@router.get(
    "/google-account",
    response_model=MeetingGoogleAccountRead,
    dependencies=[Depends(require(Perm.ORG_SETTINGS))],
)
async def google_account(service: MeetingAccountSvc, ctx: Auth) -> Any:
    """Check whether this organization has a dedicated Google Meet account."""
    return await service.status(ctx)


@router.post(
    "/google-account/sign-in",
    response_model=SignInSessionRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.ORG_SETTINGS))],
)
async def connect_google_account(service: MeetingAccountSvc, ctx: Auth, user: CurrentUser) -> Any:
    """Start a private sign-in for the organization's meeting bot. Confirm it on Meet."""
    return await service.connect(ctx, holder=user.full_name or user.email)


@router.delete(
    "/google-account/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require(Perm.ORG_SETTINGS))],
)
async def disconnect_google_account(account_id: UUID, service: MeetingAccountSvc, ctx: Auth) -> Any:
    """Forget this Google Meet login. Already admitted bots continue until they leave."""
    await service.disconnect(ctx, account_id)


@router.get("/file-removals", response_model=list[MeetingFileRemovalRead])
async def list_file_removals(service: MeetingFileRemovalSvc, ctx: Auth) -> Any:
    """The caller's removals of deleted recordings' files that have not finished, newest first."""
    return await service.unfinished(ctx)


@router.get("/file-removals/{removal_id}", response_model=MeetingFileRemovalRead)
async def get_file_removal(removal_id: UUID, service: MeetingFileRemovalSvc, ctx: Auth) -> Any:
    """One of the caller's removals: whether a deleted recording's files are gone yet."""
    return await service.get(ctx, removal_id)


@router.post("/file-removals/{removal_id}/retry", response_model=MeetingFileRemovalRead)
async def retry_file_removal(removal_id: UUID, service: MeetingFileRemovalSvc, ctx: Auth) -> Any:
    """Try a failed removal again. 409 unless it failed."""
    return await service.retry(ctx, removal_id)


@router.get("/readiness", response_model=MeetingReadiness)
async def meeting_readiness(
    service: MeetingReadinessSvc,
    ctx: Auth,
    agent_id: UUID | None = Query(
        default=None, description="The agent to send as; the AgenticOS agent without one."
    ),
    platform: Literal["google_meet", "teams"] | None = Query(
        default=None, description="The call's platform, when the link is known."
    ),
) -> Any:
    """Whether a bot sent now would join, and what it would do there: the sandbox, a worker for
    the meeting pool, the limits, the agent, speech to text and how it joins."""
    return await service.check(ctx, agent_id=agent_id, platform=platform)


@router.get("/calendar", response_model=UpcomingMeetingList)
async def upcoming_meetings(
    service: MeetingCalendarSvc,
    ctx: Auth,
    days: int = Query(default=7, ge=1, le=14),
) -> Any:
    """The calls on the reader's connected calendars in the coming days, and the bot due for each."""
    return await service.upcoming(ctx, days=days)


@router.get("/calendar/settings", response_model=CalendarSettingsRead)
async def get_calendar_settings(service: MeetingCalendarSvc, ctx: Auth) -> Any:
    """Which of the reader's calls get a bot without being sent one."""
    return await service.settings(ctx)


@router.put("/calendar/settings", response_model=CalendarSettingsRead)
async def set_calendar_settings(
    data: CalendarSettingsWrite, service: MeetingCalendarSvc, ctx: Auth
) -> Any:
    """Set the reader's auto-join rule and the agent whose bot joins."""
    return await service.update_settings(ctx, data)


@router.post("/calendar/series", response_model=CalendarSettingsRead)
async def follow_calendar_series(data: SeriesFollow, service: MeetingCalendarSvc, ctx: Auth) -> Any:
    """Follow one series with the reader's `selected` rule, or stop; the others stay."""
    return await service.follow_series(ctx, data)


@router.post("/calendar/send", response_model=CalendarJoinRead)
async def send_to_calendar_call(
    data: CalendarEventRequest, service: MeetingCalendarSvc, ctx: Auth
) -> Any:
    """Send a bot to one call on the reader's calendar; one under way is sent at once."""
    return await service.send(ctx, data.event_key)


@router.post("/calendar/skip", response_model=CalendarJoinRead)
async def skip_calendar_call(
    data: CalendarEventRequest, service: MeetingCalendarSvc, ctx: Auth
) -> Any:
    """Keep the bot from one call on the reader's calendar, whatever their rule says."""
    return await service.skip(ctx, data.event_key)


@router.get("/{meeting_id}", response_model=MeetingDetail)
async def get_meeting(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """One meeting the reader may read, and whether its transcript or summary is still coming."""
    return await service.detail(ctx, await service.readable(ctx, meeting_id))


@router.patch("/{meeting_id}", response_model=MeetingDetail)
async def update_meeting(
    meeting_id: UUID, data: MeetingUpdate, service: MeetingRecordSvc, ctx: Auth
) -> Any:
    """Correct the title, the project, or which transcript version or summary is read. Owner only.

    Refused with 409 when the meeting was corrected since `expected_revision`.
    """
    return await service.detail(ctx, await service.update(ctx, meeting_id, data))


@router.post("/{meeting_id}/transcribe", response_model=MeetingDetail)
async def transcribe_meeting_again(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """Transcribe the recording again after it failed or could not run. Owner only.

    Refused with 409 once the recording is deleted or past its retention. The pass
    writes a new transcript version; ask for another summary of it once it is ready.
    """
    return await service.detail(ctx, await service.transcribe_again(ctx, meeting_id))


@router.post("/{meeting_id}/leave", response_model=MeetingDetail)
async def leave_meeting(
    meeting_id: UUID, service: MeetingRecordSvc, meetings: MeetingSvc, ctx: Auth
) -> Any:
    """Call the bot out of the call. Owner only; it leaves within seconds."""
    meeting = await service.owned(ctx, meeting_id)
    return await service.detail(ctx, await meetings.leave(meeting))


@router.delete(
    "/{meeting_id}", status_code=status.HTTP_202_ACCEPTED, response_model=MeetingFileRemovalRead
)
async def delete_meeting(
    meeting_id: UUID, service: MeetingRecordSvc, meetings: MeetingSvc, ctx: Auth
) -> Any:
    """Delete the meeting and everything kept about it for good. Owner only, bot gone.

    The rows go now; the recorded audio's files go after, and the removal returned
    says when they have. Tasks already added to a task board stay there.
    """
    return await meetings.delete(await service.owned(ctx, meeting_id))


@router.post("/{meeting_id}/erase", response_model=MeetingDetail)
async def erase_meeting(
    meeting_id: UUID, data: MeetingErase, service: MeetingRecordSvc, meetings: MeetingSvc, ctx: Auth
) -> Any:
    """Delete some parts of the meeting for good and keep the rest. Owner only, bot gone.

    The audio, the transcript with the call's chat, the summaries with their action
    items, and the derived records (participants, attachments) go separately.
    """
    meeting = await meetings.erase(await service.owned(ctx, meeting_id), data)
    return await service.detail(ctx, meeting)


@router.post(
    "/{meeting_id}/ask", response_model=MeetingAskRead, status_code=status.HTTP_201_CREATED
)
async def ask_about_meeting(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """Open a private chat about the meeting, its summary and transcript given to the agent."""
    conversation, meeting = await service.ask(ctx, meeting_id)
    return MeetingAskRead(conversation_id=conversation.id, agent_id=meeting.agent_id)


@router.get("/{meeting_id}/versions", response_model=list[TranscriptVersionRead])
async def list_versions(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """Every transcript version: the live one, passes over the audio, and corrected copies."""
    return await service.versions(await service.readable(ctx, meeting_id))


@router.get("/{meeting_id}/transcript", response_model=TranscriptRead)
async def get_transcript(
    meeting_id: UUID,
    service: MeetingRecordSvc,
    ctx: Auth,
    version: int | None = Query(default=None, ge=1, description="The version read when omitted."),
    after: int | None = Query(
        default=None,
        ge=0,
        description="Only the lines added after this `seq`. Lines are added out of the order "
        "they were said in, so merge them by `spoken_at`, then `seq`; read the whole version "
        "again when `version` or `revision` differs from what was read.",
    ),
) -> Any:
    """A transcript version's lines, each with its speaker's name as corrected."""
    meeting = await service.readable(ctx, meeting_id)
    number, lines, names = await service.transcript(meeting, version=version, after=after)
    return TranscriptRead(
        version=number,
        revision=meeting.revision,
        lines=[
            TranscriptLineRead.of(line, name=names.get(line.speaker, line.speaker))
            for line in lines
        ],
    )


@router.patch("/{meeting_id}/transcript/{seq}", response_model=TranscriptLineRead)
async def correct_line(
    meeting_id: UUID, seq: int, data: LineCorrection, service: MeetingRecordSvc, ctx: Auth
) -> Any:
    """Correct one line of the version read. Owner only.

    A version that is not a corrected copy is copied first, and the copy becomes the
    one read; the original stays as it was made. Refused with 409 while the transcript
    is still being written or when the meeting moved on since `expected_revision`.
    """
    line, name = await service.correct_line(ctx, meeting_id, seq, data)
    return TranscriptLineRead.of(line, name=name)


@router.get("/{meeting_id}/participants", response_model=list[ParticipantRead])
async def list_participants(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """The people known for the call: speakers the captions named, people added by e-mail,
    and the calendar's invitees, who are only invited until they are heard (`source`)."""
    return await service.participants(await service.readable(ctx, meeting_id))


@router.post(
    "/{meeting_id}/participants",
    response_model=ParticipantRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_participant(
    meeting_id: UUID, data: ParticipantCreate, service: MeetingRecordSvc, ctx: Auth
) -> Any:
    """Add someone who was in the call by their e-mail. Owner only."""
    return await service.add_participant(ctx, meeting_id, data)


@router.delete(
    "/{meeting_id}/participants/{participant_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def remove_participant(
    meeting_id: UUID, participant_id: UUID, service: MeetingRecordSvc, ctx: Auth
) -> None:
    """Take someone off the participants. Owner only."""
    await service.remove_participant(ctx, meeting_id, participant_id)


@router.put("/{meeting_id}/speakers", response_model=ParticipantRead)
async def map_speaker(
    meeting_id: UUID, data: SpeakerMapping, service: MeetingRecordSvc, ctx: Auth
) -> Any:
    """Say who a speaker is. Owner only.

    An e-mail links the speaker to the member whose account has it; a name alone
    never does.
    """
    return await service.map_speaker(ctx, meeting_id, data)


@router.get("/{meeting_id}/history", response_model=list[CorrectionRead])
async def list_history(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """The meeting's corrections, newest first."""
    return await service.history(await service.readable(ctx, meeting_id))


@router.get("/{meeting_id}/shares", response_model=list[MeetingShareRead])
async def list_shares(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """Who the meeting is shared with. Owner only."""
    return [
        MeetingShareRead(
            user_id=user.id, email=user.email, full_name=user.full_name, created_at=share.created_at
        )
        for share, user in await service.shares(ctx, meeting_id)
    ]


@router.post("/{meeting_id}/shares", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def share_meeting(
    meeting_id: UUID, data: ShareCreate, service: MeetingRecordSvc, ctx: Auth
) -> None:
    """Let another member of the organization read the meeting. Owner only."""
    await service.share(ctx, meeting_id, data.user_id)


@router.delete(
    "/{meeting_id}/shares/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def unshare_meeting(
    meeting_id: UUID, user_id: UUID, service: MeetingRecordSvc, ctx: Auth
) -> None:
    """Stop sharing the meeting with a member. Owner only."""
    await service.unshare(ctx, meeting_id, user_id)


@router.get("/{meeting_id}/share-proposal", response_model=list[ShareProposalRead])
async def share_proposal(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """Members recognized among the participants by e-mail who cannot read the meeting yet. Owner only."""
    return [
        ShareProposalRead(user_id=user.id, email=user.email, full_name=user.full_name, names=names)
        for user, names in await service.share_proposal(ctx, meeting_id)
    ]


@router.get("/{meeting_id}/attachments", response_model=list[AttachmentRead])
async def list_attachments(meeting_id: UUID, service: MeetingRecordSvc, ctx: Auth) -> Any:
    """The meeting's context: notes, uploaded files and earlier meetings."""
    return await service.attachments(await service.readable(ctx, meeting_id))


@router.get("/{meeting_id}/chat", response_model=list[ChatMessageRead])
async def list_chat(
    meeting_id: UUID,
    service: MeetingRecordSvc,
    ctx: Auth,
    after: int | None = Query(
        default=None,
        ge=0,
        description="Only the messages after this `seq`. A message's answer and reply change "
        "until they are posted, so start after the last message that has settled.",
    ),
) -> Any:
    """What was written in the call's chat while the bot was in it, and the bot's replies."""
    return await service.chat(await service.readable(ctx, meeting_id), after=after)


@router.post(
    "/{meeting_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def attach(
    meeting_id: UUID, data: AttachmentCreate, service: MeetingRecordSvc, ctx: Auth
) -> Any:
    """Give the meeting context. Owner only; a file is one they uploaded through `/files/upload`."""
    return await service.attach(ctx, meeting_id, data)


@router.delete(
    "/{meeting_id}/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def detach(
    meeting_id: UUID, attachment_id: UUID, service: MeetingRecordSvc, ctx: Auth
) -> None:
    """Take an attachment off the meeting. Owner only."""
    await service.detach(ctx, meeting_id, attachment_id)


@router.get("/series/{series_id}/assistant", response_model=AssistantSettingsRead | None)
async def get_series_assistant(series_id: UUID, service: MeetingAssistantSvc, ctx: Auth) -> Any:
    """How the assistant works for one of the reader's own series; null when it takes the defaults."""
    return await service.series_settings(ctx, series_id)


@router.put("/series/{series_id}/assistant", response_model=AssistantSettingsRead)
async def put_series_assistant(
    series_id: UUID, data: AssistantSettingsWrite, service: MeetingAssistantSvc, ctx: Auth
) -> Any:
    """Replace how the assistant works for one of the reader's own series."""
    return await service.put_series_settings(ctx, series_id, data)


@router.get("/projects/{project_id}/assistant", response_model=AssistantSettingsRead | None)
async def get_project_assistant(project_id: UUID, service: MeetingAssistantSvc, ctx: Auth) -> Any:
    """How the assistant works for a project's meetings; null when it takes the defaults."""
    return await service.project_settings(ctx, project_id)


@router.put("/projects/{project_id}/assistant", response_model=AssistantSettingsRead)
async def put_project_assistant(
    project_id: UUID, data: AssistantSettingsWrite, service: MeetingAssistantSvc, ctx: Auth
) -> Any:
    """Replace how the assistant works for a project's meetings. Needs `projects:edit` on it."""
    return await service.put_project_settings(ctx, project_id, data)


@router.get("/{meeting_id}/summaries", response_model=list[SummaryVersionRead])
async def list_summaries(
    meeting_id: UUID, records: MeetingRecordSvc, service: MeetingAssistantSvc, ctx: Auth
) -> Any:
    """Every summary of the meeting, oldest first: the assistant's and people's edits."""
    return await service.summaries(await records.readable(ctx, meeting_id))


@router.get("/{meeting_id}/summary", response_model=SummaryRead)
async def get_summary(
    meeting_id: UUID,
    records: MeetingRecordSvc,
    service: MeetingAssistantSvc,
    ctx: Auth,
    number: int | None = Query(
        default=None, ge=1, description="Another summary than the one read."
    ),
) -> Any:
    """A summary with its decisions and action items; 404 until one is read. The summary
    read also carries what the series' previous meeting left open, as the board has it now."""
    meeting = await records.readable(ctx, meeting_id)
    summary, tasks = await service.summary(meeting, number=number)
    since_last = await service.since_last(ctx, meeting) if number is None else None
    return SummaryRead.of(summary, tasks, since_last)


@router.get("/{meeting_id}/summaries/{number}/comparison", response_model=SummaryComparison)
async def compare_summary(
    meeting_id: UUID,
    number: int,
    records: MeetingRecordSvc,
    service: MeetingAssistantSvc,
    ctx: Auth,
) -> Any:
    """What reading summary `number` instead of the one read would change: the transcript
    lines the versions they were written from word differently, the decisions one has and
    the other lacks with the line each was agreed in, and the action items heard differently,
    with the board task an item already is. 404 until a summary is read; 409 unless
    `number` is another summary, ready to read."""
    return await service.comparison(ctx, await records.readable(ctx, meeting_id), number)


@router.patch("/{meeting_id}/summary", response_model=SummaryRead)
async def edit_summary(
    meeting_id: UUID, data: SummaryEdit, service: MeetingAssistantSvc, ctx: Auth
) -> Any:
    """Edit the summary read; the first edit copies it into a version of the owner's own. Owner only.

    Refused with 409 when the meeting was corrected since `expected_revision`.
    """
    summary, tasks = await service.edit(ctx, meeting_id, data)
    return SummaryRead.of(summary, tasks)


@router.post(
    "/{meeting_id}/summaries",
    response_model=SummaryVersionRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_summary(meeting_id: UUID, service: MeetingAssistantSvc, ctx: Auth) -> Any:
    """Ask the assistant for another summary, a version to review beside the one read. Owner only."""
    return await service.resummarize(ctx, meeting_id)


@router.post("/{meeting_id}/summaries/{number}/redeliver", response_model=SummaryRead)
async def redeliver_summary(
    meeting_id: UUID,
    number: int,
    data: SummaryRedelivery,
    service: MeetingAssistantSvc,
    ctx: Auth,
) -> Any:
    """Deliver once more the one place a summary's delivery failed, without a new summary
    and without sending the others again; 409 unless that delivery failed. Owner only."""
    summary, tasks = await service.redeliver(ctx, meeting_id, number, data)
    return SummaryRead.of(summary, tasks)


@router.post("/{meeting_id}/tasks", response_model=list[TaskCandidateRead])
async def add_tasks(
    meeting_id: UUID, data: TasksAdd, service: MeetingAssistantSvc, ctx: Auth
) -> Any:
    """Add action items to the meeting's project's task board, or the owner's own. Owner only."""
    return await service.add_tasks(ctx, meeting_id, data)


@router.patch("/{meeting_id}/tasks/{candidate_id}", response_model=TaskCandidateRead)
async def decide_task(
    meeting_id: UUID,
    candidate_id: UUID,
    data: CandidateDecision,
    service: MeetingAssistantSvc,
    ctx: Auth,
) -> Any:
    """Dismiss an action item, or propose a dismissed one again. Owner only."""
    return await service.decide(ctx, meeting_id, candidate_id, data)


@router.get("/{meeting_id}/assistant", response_model=MeetingAssistantRead)
async def get_meeting_assistant(meeting_id: UUID, service: MeetingAssistantSvc, ctx: Auth) -> Any:
    """The meeting's own assistant settings, and what applies once its series and project are merged in."""
    own, effective = await service.meeting_settings(ctx, meeting_id)
    return MeetingAssistantRead.of(own, effective)


@router.put("/{meeting_id}/assistant", response_model=MeetingAssistantRead)
async def put_meeting_assistant(
    meeting_id: UUID, data: AssistantSettingsWrite, service: MeetingAssistantSvc, ctx: Auth
) -> Any:
    """Replace the meeting's own assistant settings; they apply to its next summary. Owner only."""
    own, effective = await service.put_meeting_settings(ctx, meeting_id, data)
    return MeetingAssistantRead.of(own, effective)
