"""Meetings: the capability's configuration, what its tools report, and the console's API (#2093)."""

from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from app.db.models.meeting import (
    AttachmentKind,
    AutoJoin,
    CalendarJoinStatus,
    Meeting,
    MeetingAssistantSettings,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
)
from app.schemas.base import BaseSchema


class GoogleMeetConfig(BaseModel):
    """How an agent's notetaker shows up in a Google Meet or Microsoft Teams call and how long it stays."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    guest_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        title="Guest name",
        description="The name the bot asks to join with, which everyone in the call sees. Empty, it joins under the agent's own name.",
    )
    max_duration_minutes: int = Field(
        default=120,
        ge=5,
        le=1440,
        title="Longest stay (minutes)",
        description="The bot leaves after this long even if the call goes on. The deployment's own limit applies when it is lower.",
    )
    lobby_timeout_seconds: int = Field(
        default=300,
        ge=30,
        le=3600,
        title="Waiting-room timeout (seconds)",
        description="How long the bot waits for the host to let it in before it gives up.",
    )
    caption_language: str | None = Field(
        default=None,
        max_length=64,
        title="Caption language",
        description="Google Meet only: the spoken language as Meet's caption settings name it, such as Polish or German. Empty keeps Meet's default, English. Teams captions keep the meeting's own spoken language.",
    )
    record_audio: bool = Field(
        default=True,
        title="Record audio for transcription",
        description="Keep the call's audio for a few days to transcribe it with the organization's speech to text: live when the call shows no captions, and once more after it ends. Off, the transcript is the live captions only.",
    )
    answer_in_chat: bool = Field(
        default=True,
        title="Answer questions in the call's chat",
        description="Anyone in the call can mention the bot in the chat to ask the agent something, and the bot writes its answer there. The answer is a full run of the agent as the member who sent the bot, charged to them, with the agent's tools and approval rules: a step that needs approval waits for that member. Anyone in the call can ask, so turn this off for an agent whose tools reach what the call should not hear.",
    )
    show_avatar: bool = Field(
        default=True,
        title="Show the agent's avatar",
        description="The bot's camera shows the agent's animated avatar and what the bot is doing: waiting to be let in, listening, thinking or answering in the chat. Off, its camera stays off.",
    )


class MeetingRead(BaseSchema):
    """One capture as a tool reports it: no sandbox, run or member identifiers."""

    id: UUID
    platform: str
    url: str
    status: str
    guest_name: str
    captions_on: bool
    chat_notice_sent: bool | None
    joined_as_account: bool | None
    caption_language: str | None
    caption_language_applied: bool
    transcript_lines: int
    records_audio: bool
    answers_chat: bool
    shows_avatar: bool
    final_status: str | None
    current_version: int
    leave_reason: str | None
    error: str | None
    created_at: datetime
    joined_at: datetime | None
    last_caption_at: datetime | None
    stop_requested_at: datetime | None
    ended_at: datetime | None


class MeetingItem(BaseSchema):
    """One meeting in a list."""

    id: UUID
    title: str | None
    platform: str
    status: str
    project_id: UUID | None
    series_id: UUID | None
    transcript_lines: int
    created_at: datetime
    joined_at: datetime | None
    ended_at: datetime | None
    owned: bool = Field(
        default=False, description="The reader sent the bot, so they may correct and share it."
    )

    @classmethod
    def of(cls, meeting: Meeting, *, reader: UUID | None, lines: int) -> Self:
        """`lines` is how many lines the version read holds, not the live count."""
        return cls.model_validate(meeting).model_copy(
            update={"owned": meeting.user_id == reader, "transcript_lines": lines}
        )


class MeetingList(BaseSchema):
    items: list[MeetingItem]
    total: int


class MeetingKept(BaseModel):
    """Which parts of a meeting hold something now, whatever was deleted before."""

    audio: bool = Field(description="Recorded minutes are kept.")
    transcript: bool = Field(description="A transcript version or the call's chat holds a line.")
    summary: bool = Field(description="A summary was written or is being written.")
    records: bool = Field(description="Participants or attachments are kept.")


class MeetingFileRemovalRead(BaseModel):
    """Removing a meeting's recorded audio from file storage, after its rows were deleted."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    meeting_id: UUID = Field(description="The meeting's id; a deleted one no longer opens.")
    whole: bool = Field(description="The whole meeting was deleted, not only its recording.")
    meeting_created_at: datetime = Field(description="When the bot was sent to the call.")
    status: Literal["removing", "done", "failed"] = Field(
        description=(
            "`removing` until storage confirms the files are gone, `done` then; `failed` "
            "when every attempt failed: the files stay stored until it is tried again."
        )
    )
    error: str | None = Field(description="Why the last attempt failed.")
    created_at: datetime = Field(description="When the deletion was asked for.")
    finished_at: datetime | None = Field(description="When the files were removed.")


class PreparedItem(BaseModel):
    """An action item the series' next meeting follows up, as the task board has it now."""

    candidate_id: UUID
    title: str = Field(description="The task's title on the board; a suggestion's as heard.")
    heard_title: str = Field(description="What the summary heard.")
    assignee_name: str | None = Field(description="Who took it on, as the call said.")
    status: str | None = Field(description="The task's status on the board; none for a suggestion.")
    due_at: datetime | None = Field(description="When the board has it due.")
    heard_due_on: date | None = Field(description="The day the call promised.")
    task_table_id: UUID | None = Field(description="The board's table, to open the task on.")
    changed: list[Literal["title", "assignee", "due"]] = Field(
        description="What people changed on the board since the item was added."
    )


class PreparationSource(BaseModel):
    """The meeting the series' next meeting follows up: its latest one with a summary."""

    meeting_id: UUID
    title: str | None
    platform: str
    created_at: datetime
    summary_number: int
    revision: int = Field(description="Send it back to take the meeting out of the series.")
    by_person: bool = Field(description="The summary read is a person's edit.")
    owned: bool = Field(description="The reader sent it, so may take it out of the series.")


class MeetingPreparation(BaseModel):
    """What the series' next meeting starts from: decisions, open tasks, and what changed."""

    source: PreparationSource | None = Field(
        description="None when the meeting has no series, or no meeting of it the reader "
        "may read has a summary."
    )
    decisions: list[str]
    open: list[PreparedItem] = Field(description="Still open on the task board.")
    closed: list[PreparedItem] = Field(
        description="Done or cancelled on the board since: no longer followed up."
    )
    suggested: list[PreparedItem] = Field(description="Suggested, and nobody took them up.")


class ComparedSummary(BaseModel):
    """One side of a comparison: which summary, and what it was written from."""

    model_config = ConfigDict(from_attributes=True)

    number: int
    origin: str
    preset: str | None
    transcript_version: int | None = Field(description="The transcript version it was written from")
    based_on: int | None = Field(description="The summary an edit was copied from")
    created_at: datetime


class ComparedLine(BaseModel):
    """A transcript line one version words differently from the other, or has alone."""

    before_seq: int | None
    before_speaker: str | None
    before_text: str | None
    after_seq: int | None
    after_speaker: str | None
    after_text: str | None


class TranscriptComparison(BaseModel):
    """How the transcript the compared summary was written from differs from the read one's."""

    before_version: int
    before_origin: str = Field(description="`live`, `final` (from the recording) or `edit`")
    after_version: int
    after_origin: str
    lines: list[ComparedLine]
    more: int = Field(description="Changed lines past those listed")


class ComparedDecision(BaseModel):
    """A decision one summary has and the other does not."""

    text: str
    change: Literal["added", "removed"]
    line: int | None = Field(description="The transcript line it was agreed in")
    version: int | None = Field(description="The transcript version that line is in")


class ComparedTaskSide(BaseModel):
    """An action item as one summary heard it."""

    title: str
    assignee_name: str | None
    due_on: date | None
    line: int | None = Field(description="The transcript line it was said in")
    version: int | None = Field(description="The transcript version that line is in")


class ComparedBoardTask(BaseModel):
    """The board task an item is, as the board has it now."""

    title: str
    status: str
    due_at: datetime | None
    task_table_id: UUID


class ComparedTask(BaseModel):
    """An action item the two summaries hear differently, or only one of them hears."""

    change: Literal["added", "removed", "changed"]
    before: ComparedTaskSide | None
    after: ComparedTaskSide | None
    changed: list[Literal["title", "assignee", "due"]]
    on_board: ComparedBoardTask | None = Field(
        description="The board task the item is: choosing either summary leaves it as the "
        "board has it, with what people changed there"
    )


class SummaryComparison(BaseModel):
    """What reading another summary instead of the one read would change."""

    read: ComparedSummary
    other: ComparedSummary
    transcript: TranscriptComparison | None = Field(
        description="None when both were written from the same transcript version"
    )
    decisions: list[ComparedDecision]
    kept_decisions: int
    tasks: list[ComparedTask]
    same_tasks: int = Field(description="Items both hear alike")


class MeetingDetail(MeetingRead):
    """One meeting with what its page shows beside the bot's state."""

    title: str | None
    project_id: UUID | None
    series_id: UUID | None
    revision: int = Field(description="Send it back as `expected_revision` with a correction.")
    current_summary: int | None = Field(description="The summary read; none until one is ready.")
    final_error: str | None = Field(
        description="Why transcribing the recording failed, when `final_status` is `failed`."
    )
    audio_segments: int = Field(description="How many recorded minutes are kept.")
    audio_gap_ms: int = Field(
        description=(
            "How long nothing was recorded between the first recorded minute and the last: "
            "what was said then is in no transcript written from the recording."
        )
    )
    audio_deleted_at: datetime | None = Field(
        description="When the recorded audio was deleted, by its owner or because it expired."
    )
    transcript_erased_at: datetime | None = Field(
        description="When the owner deleted the transcript and the call's chat."
    )
    summary_erased_at: datetime | None = Field(
        description="When the owner deleted the summaries and their action items."
    )
    records_erased_at: datetime | None = Field(
        description="When the owner deleted the participants, attachments and title edits."
    )
    owned: bool = Field(
        default=False, description="The reader sent the bot, so they may correct and share it."
    )
    processing: bool = Field(
        description=(
            "The pass over the recording or a summary is still being written after the call: "
            "read the meeting again for the transcript and summary it leads to."
        ),
    )
    kept: MeetingKept = Field(
        description=(
            "What the meeting holds now. A part deleted once can be made again, a summary "
            "asked for or a person added, and deleted again; the `*_erased_at` fields say "
            "only when it was last deleted."
        )
    )
    file_removal: MeetingFileRemovalRead | None = Field(
        default=None,
        description=(
            "For its owner, removing the deleted recording's files: the latest removal, "
            "while it runs or failed, and for a day after it finished."
        ),
    )

    @classmethod
    def of(
        cls,
        meeting: Meeting,
        *,
        reader: UUID | None,
        processing: bool,
        kept: MeetingKept,
        lines: int,
        file_removal: MeetingFileRemovalRead | None = None,
    ) -> Self:
        """`lines` is how many lines the version read holds, not the live count."""
        given = {"owned", "processing", "kept", "transcript_lines", "file_removal"}
        return cls.model_validate(
            {name: getattr(meeting, name) for name in cls.model_fields.keys() - given}
            | {
                "owned": meeting.user_id == reader,
                "processing": processing,
                "kept": kept,
                "transcript_lines": lines,
                "file_removal": file_removal,
            }
        )


class MeetingSend(BaseModel):
    """A bot sent from the console to the meeting at `url`."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2048, description="A Google Meet or Teams link")
    agent_id: UUID | None = Field(
        default=None, description="The agent whose bot joins; none is the AgenticOS agent"
    )
    project_id: UUID | None = Field(
        default=None,
        description="The project the meeting goes to; none is the one its series remembers",
    )
    request_key: UUID = Field(description="The same key returns the meeting it made")


class MeetingAskRead(BaseModel):
    """The private chat a member opened about a meeting, and the agent to answer in it."""

    conversation_id: UUID
    agent_id: UUID | None = Field(
        default=None, description="The agent whose bot was in the call, where one was."
    )


class MeetingErase(BaseModel):
    """Which parts of a meeting to delete for good; the meeting itself stays (#2093 Q17).

    Each part goes alone: deleting the audio keeps the text made from it, and the
    summary can outlive the transcript it was written from. Tasks already added to a
    task board stay there. `DELETE /meetings/{id}` deletes everything.
    """

    model_config = ConfigDict(extra="forbid")

    audio: bool = Field(default=False, description="The recorded audio.")
    transcript: bool = Field(
        default=False,
        description="Every transcript version, the call's chat and the edits made to them.",
    )
    summary: bool = Field(
        default=False,
        description="Every summary, its action items and decisions it kept in memory.",
    )
    records: bool = Field(
        default=False,
        description="Participants and speaker names, attachments, and title or project edits.",
    )

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not (self.audio or self.transcript or self.summary or self.records):
            raise ValueError("Choose at least one part of the meeting to delete")
        return self


class MeetingUpdate(BaseModel):
    """A correction to the meeting itself; only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    title: str | None = Field(default=None, max_length=200)
    project_id: UUID | None = None
    remember_project_for_series: bool = Field(
        default=False,
        description="Put the series' later meetings in this project too.",
    )
    current_version: int | None = Field(default=None, ge=1)
    current_summary: int | None = Field(
        default=None, ge=1, description="Read this summary; it must be ready."
    )
    leave_series: bool = Field(
        default=False,
        description="Take the meeting out of its series for good: its later meetings no longer "
        "read it as the previous one, and it never joins a series again.",
    )


class ReadinessCheck(BaseModel):
    """One thing a bot sent now depends on, and how it stands."""

    key: Literal["sandbox", "workers", "capacity", "agent", "speech_to_text", "join"]
    status: Literal["ok", "warning", "blocked"] = Field(
        description="`blocked`: a send is refused; `warning`: it is sent, and something "
        "it would do will not happen"
    )
    code: str = Field(
        description="What stands: `sandbox` - `ready`, `browser_disabled`, `no_host`, "
        "`not_sandboxd`; `workers` - `running`, `none`; `capacity` - `free`, "
        "`organization_full`, `deployment_full`; `agent` - `answers`, `transcribes_only`, "
        "`not_published`, `invalid_settings`; `speech_to_text` - `ready`, `none`, "
        "`not_recording`; `join` - `guest`, `guest_with_google_sign_in`, `teams_guest`"
    )
    limit: int | None = Field(default=None, description="The limit a full `capacity` reached")


class MeetingReadiness(BaseModel):
    """Whether a bot sent from the console now would join, and what it would do there."""

    ready: bool = Field(description="No check is `blocked`")
    checks: list[ReadinessCheck]


class TranscriptVersionRead(BaseSchema):
    number: int
    origin: str
    status: str
    provider: str | None
    model: str | None
    lines: int
    error: str | None
    based_on: int | None
    created_at: datetime


class TranscriptLineRead(BaseSchema):
    seq: int
    source: str
    speaker: str = Field(
        description="The speaker as the line names it; empty where none was named."
    )
    name: str = Field(
        description="Who the speaker is, as corrected; the speaker where nobody renamed it."
    )
    text: str
    spoken_at: datetime

    @classmethod
    def of(cls, line: MeetingTranscriptLine, *, name: str) -> Self:
        return cls(
            seq=line.seq,
            source=line.source,
            speaker=line.speaker,
            name=name,
            text=line.text,
            spoken_at=line.spoken_at,
        )


class TranscriptRead(BaseSchema):
    version: int
    revision: int
    lines: list[TranscriptLineRead]


class LineCorrection(BaseModel):
    """A corrected line of the version read; a version that is not an edit is copied first."""

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    speaker: str | None = Field(default=None, max_length=200)


class ParticipantRead(BaseSchema):
    id: UUID
    name: str
    speaker: str | None
    email: str | None
    user_id: UUID | None = Field(
        description="The member whose e-mail this is; never matched by name."
    )
    source: str = Field(
        description="captions, manual or calendar; a calendar invitee with no speaker is only "
        "known to have been invited"
    )


class SpeakerMapping(BaseModel):
    """Who a speaker in the transcript is."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_revision: int = Field(ge=0)
    speaker: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None


class ParticipantCreate(BaseModel):
    """Someone who was in the call, added by their e-mail."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    email: EmailStr


class ShareCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID


class MeetingShareRead(BaseSchema):
    user_id: UUID
    email: str
    full_name: str | None
    created_at: datetime


class ShareProposalRead(BaseSchema):
    """A member recognized among the participants by e-mail who cannot read the meeting yet."""

    user_id: UUID
    email: str
    full_name: str | None
    names: list[str] = Field(description="The participant names they were recognized under.")


class AttachmentCreate(BaseModel):
    """An agenda note, an uploaded file (`/files/upload`), or an earlier meeting."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: AttachmentKind
    title: str = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, min_length=1, max_length=50000)
    chat_file_id: UUID | None = None
    linked_meeting_id: UUID | None = None

    @model_validator(mode="after")
    def _one_target(self) -> AttachmentCreate:
        given = {
            AttachmentKind.NOTE: self.note is not None,
            AttachmentKind.FILE: self.chat_file_id is not None,
            AttachmentKind.MEETING: self.linked_meeting_id is not None,
        }
        if not given[self.kind] or sum(given.values()) != 1:
            raise ValueError(
                "Give exactly the field the kind needs: `note`, `chat_file_id` or `linked_meeting_id`"
            )
        return self


class ChatMessageRead(BaseSchema):
    """A message written in the call's chat while the bot was in it, with its reply when it asked the bot."""

    seq: int
    sender: str | None = Field(description="Who wrote it, as the call's page named them")
    text: str
    said_at: datetime
    answer_status: str | None = Field(
        description="`queued`, `running`, `answered`, `failed` or `skipped` for a question to the bot"
    )
    reply: str | None
    reply_sent: bool | None = Field(description="Whether the bot could write the reply in the chat")
    run_id: UUID | None = Field(description="The agent's run that answered it, in Activity")


class AttachmentRead(BaseSchema):
    id: UUID
    kind: str
    title: str
    note: str | None
    chat_file_id: UUID | None
    linked_meeting_id: UUID | None
    created_at: datetime


class CorrectionRead(BaseSchema):
    revision: int
    kind: str
    target: str | None
    before: dict[str, object] | None
    after: dict[str, object] | None
    user_id: UUID | None
    created_at: datetime


PresetName = Literal["general", "project", "sales"]
Decision = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SummaryDeliveryRead(BaseModel):
    """How delivering the first summary to one place went, its last attempt."""

    effect: Literal["tasks", "conversation", "notification", "memory"]
    status: Literal["delivered", "failed", "skipped"]
    detail: str | None = Field(
        description="Why it failed; for `skipped`, `nothing_to_add`, `conversation_unavailable`, "
        "`other_project` or `no_memory`"
    )
    at: datetime


class SummaryVersionRead(BaseSchema):
    number: int
    origin: str = Field(description="`assistant`, or `edit` for a person's edit of one")
    status: str = Field(description="`queued`, `running`, `ready` or `failed`")
    preset: str | None
    transcript_version: int | None = Field(description="The transcript version it was written from")
    based_on: int | None = Field(description="The summary an edit was copied from")
    run_id: UUID | None = Field(description="The meeting assistant's run, in Activity")
    held: str | None = Field(
        description="Why it added no task and posted nothing on its own: `transcript_incomplete` "
        "when transcribing the recording failed, `changed` when the meeting changed while it "
        "was written"
    )
    error: str | None
    created_by_user_id: UUID | None = Field(
        description="Who asked for it or edited it; none for the automatic first summary"
    )
    deliveries: list[SummaryDeliveryRead] = Field(
        default_factory=list,
        description="Where the first summary went on its own, one per place its settings named",
    )
    created_at: datetime


class TaskCandidateRead(BaseSchema):
    id: UUID
    title: str
    details: str
    assignee_name: str | None = Field(description="Who took it on, as the transcript names them")
    assignee_user_id: UUID | None = Field(
        description="Their account, only when they are a participant matched by e-mail"
    )
    due_on: date | None = Field(description="The day it was promised for")
    line_seq: int | None = Field(description="The transcript line it was said in")
    clear: bool = Field(description="The assistant was sure it was agreed and has an owner")
    state: str = Field(description="`proposed`, `added` or `dismissed`")
    task_id: UUID | None = Field(description="The task it became, while that task exists")
    task_table_id: UUID | None = Field(
        description="The table of the task board it was written to, to open it there"
    )


class SummaryRead(SummaryVersionRead):
    body: str
    decisions: list[str]
    proposed_project_id: UUID | None = Field(
        description="The project the assistant thinks the meeting belongs to, for its owner to accept"
    )
    tasks: list[TaskCandidateRead] = Field(default_factory=list)

    @classmethod
    def of(cls, summary: MeetingSummary, tasks: list[MeetingTaskCandidate]) -> Self:
        return cls.model_validate(summary).model_copy(
            update={"tasks": [TaskCandidateRead.model_validate(task) for task in tasks]}
        )


class SummaryEdit(BaseModel):
    """A person's edit of the summary read."""

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    body: str = Field(min_length=1, max_length=20_000)
    decisions: list[Decision] | None = Field(
        default=None, max_length=50, description="The decisions; left as they are when not sent"
    )


class SummaryRedelivery(BaseModel):
    """Try one failed delivery of a summary again."""

    model_config = ConfigDict(extra="forbid")

    effect: Literal["tasks", "conversation", "notification", "memory"]


class SummaryRequest(BaseModel):
    """Ask the assistant for another summary of the transcript read."""

    model_config = ConfigDict(extra="forbid")

    preset: PresetName | None = Field(
        default=None, description="Summarize this way instead of as the settings say"
    )


class TasksAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_ids: list[UUID] = Field(min_length=1, max_length=50)


class CandidateDecision(BaseModel):
    """Dismiss an action item, propose it again, or correct it before it is added.

    Only the fields sent change; `assignee_name` sent empty clears the owner.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    state: Literal["proposed", "dismissed"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=160)
    assignee_name: str | None = Field(default=None, max_length=200)
    due_on: date | None = None


class _AssistantFields(BaseModel):
    """One scope's settings; a field left unset takes the wider scope's."""

    preset: PresetName | None = None
    instructions: str | None = Field(default=None, max_length=4000)
    auto_add_tasks: bool | None = Field(
        default=None, description="Add the action items the assistant is sure of to a task board"
    )
    post_to_conversation: bool | None = Field(
        default=None, description="Post the summary in the chat that sent the bot"
    )
    notify: bool | None = Field(default=None, description="Notify the member who sent the bot")
    remember_decisions: bool | None = Field(
        default=None, description="Keep the decisions in the project's or the agent's memory"
    )


class AssistantSettingsWrite(_AssistantFields):
    model_config = ConfigDict(extra="forbid")


class AssistantSettingsRead(_AssistantFields):
    model_config = ConfigDict(from_attributes=True)


class EffectiveAssistantSettings(BaseSchema):
    """What applies to a meeting, its scopes merged."""

    preset: str
    instructions: list[str] = Field(description="Every scope's, wider first")
    auto_add_tasks: bool
    post_to_conversation: bool
    notify: bool
    remember_decisions: bool
    sources: dict[str, Literal["meeting", "series", "project", "default"]] = Field(
        description="Where each single-valued field's value comes from: the meeting's own "
        "settings, its series', its project's, or the default"
    )


class MeetingAssistantRead(BaseSchema):
    own: AssistantSettingsRead = Field(description="This meeting's own settings")
    effective: EffectiveAssistantSettings

    @classmethod
    def of(
        cls, own: MeetingAssistantSettings | None, effective: EffectiveAssistantSettings
    ) -> Self:
        return cls(
            own=AssistantSettingsRead()
            if own is None
            else AssistantSettingsRead.model_validate(own),
            effective=effective,
        )


type SeriesKey = Annotated[str, StringConstraints(min_length=1, max_length=600)]


class CalendarSettingsWrite(BaseModel):
    """Which calls on the member's calendar get a bot without being sent one."""

    model_config = ConfigDict(extra="forbid")

    auto_join: AutoJoin = Field(
        description="`off`, `all`, `not_one_on_one` (every call with three or more people) or "
        "`selected` (only the series in `series_keys`)"
    )
    agent_id: UUID | None = Field(
        default=None,
        description="The agent whose bot joins; none is the organization's AgenticOS agent",
    )
    series_keys: list[SeriesKey] | None = Field(
        default=None,
        max_length=200,
        description="The series a `selected` rule sends a bot to, as upcoming meetings name "
        "them; left as they are when not sent",
    )


class SeriesFollow(BaseModel):
    """Follow one series with a `selected` rule, or stop, leaving the others as they are."""

    model_config = ConfigDict(extra="forbid")

    series_key: SeriesKey
    follow: bool


class CalendarSettingsRead(BaseSchema):
    auto_join: AutoJoin
    agent_id: UUID | None
    series_keys: list[str]
    synced_at: datetime | None = Field(description="When the calendars were last read for the rule")
    sync_error: str | None = Field(description="Why the last read of a calendar failed")


class CalendarEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_key: str = Field(min_length=1, max_length=600)


class CalendarJoinRead(BaseSchema):
    """A bot due for one calendar occurrence, or kept from it."""

    id: UUID
    event_key: str
    title: str | None
    url: str
    starts_at: datetime
    ends_at: datetime
    source: str = Field(description="`manual` when the member sent it, `rule` when their rule did")
    status: CalendarJoinStatus
    meeting_id: UUID | None = Field(description="The meeting the bot made, once it was sent")
    error: str | None


class UpcomingMeetingRead(BaseModel):
    """A call on the member's calendar, and whether a bot goes to it."""

    event_key: str = Field(description="Names the occurrence when sending or skipping its bot")
    series_key: str | None = Field(description="The recurring event it belongs to, if any")
    title: str | None
    platform: str
    url: str
    starts_at: datetime
    ends_at: datetime
    attendees: list[str] = Field(description="The invitees' e-mail addresses")
    one_on_one: bool
    declined: bool = Field(
        description="The member declined it: no rule sends a bot, one sent by hand still goes"
    )
    cancelled: bool = Field(description="Its organizer cancelled it, so no bot goes to it")
    rule_sends_bot: bool = Field(description="Whether the member's rule sends a bot to it")
    join: CalendarJoinRead | None


class UpcomingMeetingList(BaseModel):
    items: list[UpcomingMeetingRead]
    calendars: int = Field(description="How many connected calendars were read")
    errors: list[str] = Field(description="Why a connected calendar could not be read")
    incomplete: int = Field(
        description="How many calendars held more calls than one read takes: the list may miss some"
    )
    settings: CalendarSettingsRead | None
