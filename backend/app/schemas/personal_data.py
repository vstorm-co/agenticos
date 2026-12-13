"""What a person's own data looks like on the wire."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.schemas.personal_model_key import PersonalModelGenerationRead, PersonalModelKeyRead
from app.schemas.routine_sources import RoutineSourcePolicy
from app.schemas.telephony import PhoneContactConfig


class ChatGPTRegistrationRead(BaseModel):
    """Owner's public registration metadata, without security intent or grants."""

    model_config = ConfigDict(from_attributes=True)
    organization_id: UUID
    host_id: UUID
    client_id: str | None
    created_at: datetime
    updated_at: datetime | None


class RoutineAnswerExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: UUID
    organization_id: UUID
    trigger_id: UUID
    answer: str
    status: Literal["pending", "delivered", "unavailable", "run_log", "no_answer"]
    conversation_id: UUID | None
    created_at: datetime
    updated_at: datetime | None


class RoutineDeviceWaitExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    trigger_id: UUID
    device_id: UUID
    status: Literal["waiting", "started", "cancelled", "expired", "failed"]
    event_context: str | None
    event_source_id: UUID | None = None
    reason: str | None
    admission_failures: int
    created_at: datetime
    finished_at: datetime | None


class RoutineHealthExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    organization_id: UUID
    trigger_id: UUID | None
    watch_id: UUID | None
    activation_at: datetime
    healthy: bool


class RoutineSourceExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    approved_sources: RoutineSourcePolicy | None


class ProjectTrackingExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    project_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    table_id: UUID
    trigger_id: UUID


class PhoneContactExport(PhoneContactConfig):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID


class PhoneCaseAttemptExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    phone_attempted_at: datetime


class OutcomeExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    kind: str
    dedupe_key: str
    summary: str
    context_url: str | None
    status: str
    source_run_id: UUID | None
    source_conversation_id: UUID | None
    phone_attempted_at: datetime | None
    last_observed_at: datetime | None
    last_recovered_at: datetime | None
    settled_at: datetime | None
    settled_via: str | None
    created_at: datetime
    updated_at: datetime | None


class MeetingTranscriptVersionExport(BaseModel):
    """One pass over the meeting: live, a final pass, or a person's edit of `based_on`."""

    model_config = ConfigDict(from_attributes=True)
    number: int
    origin: str
    status: str
    provider: str | None
    model: str | None
    lines: int
    based_on: int | None
    error: str | None
    created_by_user_id: UUID | None
    created_at: datetime


class MeetingTranscriptLineExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    seq: int
    source: str
    speaker: str
    text: str
    spoken_at: datetime


class MeetingParticipantExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: str
    email: str | None
    speaker: str | None
    user_id: UUID | None
    source: str


class MeetingAttachmentExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: str
    title: str
    note: str | None
    chat_file_id: UUID | None
    linked_meeting_id: UUID | None
    created_at: datetime


class MeetingCorrectionExport(BaseModel):
    """One edit of the meeting's transcript, speakers, title, project or summary, both sides."""

    model_config = ConfigDict(from_attributes=True)
    revision: int
    kind: str
    target: str | None
    before: dict[str, JsonValue] | None
    after: dict[str, JsonValue] | None
    user_id: UUID | None
    created_at: datetime


class MeetingTaskCandidateExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    summary_number: int
    title: str
    details: str
    assignee_name: str | None
    due_on: date | None
    line_seq: int | None
    clear: bool
    state: str
    task_id: UUID | None
    kept_from_summary: int | None = None
    """The earlier summary whose item added `task_id`: this one was heard as the same task."""


class MeetingSummaryExport(BaseModel):
    """One numbered summary; an edit (`origin` edit) is a copy of `based_on`, with its items."""

    model_config = ConfigDict(from_attributes=True)
    number: int
    origin: str
    status: str
    preset: str | None
    transcript_version: int | None
    based_on: int | None
    body: str
    decisions: list[str]
    decision_lines: list[int | None] = Field(
        description="The line of `transcript_version` each decision was agreed in, in order"
    )
    held: str | None
    deliveries: list[dict[str, JsonValue]]
    error: str | None
    created_at: datetime
    tasks: list[MeetingTaskCandidateExport] = Field(default_factory=list)


class MeetingChatMessageExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    seq: int
    sender: str | None
    text: str
    said_at: datetime
    answer_status: str | None
    reply: str | None
    replied_at: datetime | None
    reply_sent: bool | None


class MeetingShareExport(BaseModel):
    """A member the owner let read the meeting."""

    model_config = ConfigDict(from_attributes=True)
    user_id: UUID
    shared_by_user_id: UUID | None
    created_at: datetime


class MeetingCalendarJoinExport(BaseModel):
    """A call read off their calendar, and whether a bot was sent to it."""

    model_config = ConfigDict(from_attributes=True)
    organization_id: UUID
    title: str | None
    platform: str
    url: str
    starts_at: datetime
    ends_at: datetime
    attendees: list[dict[str, str]]
    source: str
    status: str
    meeting_id: UUID | None
    error: str | None


class MeetingCalendarSettingsExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    organization_id: UUID
    auto_join: str
    agent_id: UUID | None
    series_keys: list[str]
    synced_at: datetime | None


class MeetingExport(BaseModel):
    """A visit of their meeting bot, with everything kept about it: everyone's words in the call."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    agent_id: UUID | None
    conversation_id: UUID | None
    run_id: UUID | None
    platform: str
    url: str
    guest_name: str
    signed_in: bool
    caption_language: str | None
    status: str
    joined_as_account: bool | None
    chat_notice_sent: bool | None
    leave_reason: str | None
    error: str | None
    created_at: datetime
    joined_at: datetime | None
    ended_at: datetime | None
    title: str | None
    project_id: UUID | None
    current_version: int
    """The transcript version the meeting reads."""
    current_summary: int | None
    """The summary the meeting reads."""
    revision: int
    """Bumped by each change to what the meeting reads; a correction names the one it made."""
    transcript_versions: list[MeetingTranscriptVersionExport] = Field(default_factory=list)
    transcript: list[MeetingTranscriptLineExport] = Field(default_factory=list)
    """The lines of `current_version` and of each version a summary was written from."""
    participants: list[MeetingParticipantExport] = Field(default_factory=list)
    attachments: list[MeetingAttachmentExport] = Field(default_factory=list)
    corrections: list[MeetingCorrectionExport] = Field(default_factory=list)
    summaries: list[MeetingSummaryExport] = Field(default_factory=list)
    chat: list[MeetingChatMessageExport] = Field(default_factory=list)
    shares: list[MeetingShareExport] = Field(default_factory=list)


class PhoneCallExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    endpoint_id: UUID
    agent_id: UUID | None
    agent_version_id: UUID | None
    source_run_id: UUID | None
    source_conversation_id: UUID | None
    conversation_id: UUID | None
    mode: str
    direction: str
    status: str
    destination: str | None
    report: str | None
    purpose: str
    outcome_id: UUID | None
    importance_reason: str | None
    not_before: datetime | None
    report_language: str
    cap_seconds: int
    end_reason: str | None
    estimated_cost_usd: Decimal
    created_at: datetime
    finished_at: datetime | None


class CodingTaskChangeExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    conversation_id: UUID
    tool_call_id: str | None
    harness: str
    files: list[dict[str, object]]
    omitted: int
    truncated: bool
    created_at: datetime


class ConnectedAccountExport(BaseModel):
    """Personal connection metadata; credentials are deliberately not serializable."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_source_organization_id: UUID | None
    catalog_key: str | None
    account_email: str | None
    granted_scopes: list[str] | None
    last_status: str | None
    authorization_generation: UUID
    is_enabled: bool
    created_at: datetime
    updated_at: datetime | None


class PrivateTaskBoardExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    table_id: UUID
    column_ids: dict[str, str]
    status_ids: dict[str, str]


class PrivateTaskRecordExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    table_id: UUID
    schema_version: int
    values: dict[str, JsonValue]
    revision: int
    created_at: datetime
    updated_at: datetime | None


class PrivateTaskHistoryExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    table_id: UUID
    record_id: UUID
    revision: int
    operation: str
    before: dict[str, JsonValue] | None
    after: dict[str, JsonValue] | None
    created_at: datetime


class PrivateTaskSchemaExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    table_id: UUID
    version: int
    columns: list[dict[str, JsonValue]]


class PersonalDataExport(BaseModel):
    """Everything this deployment holds about one person, as one document.

    A list per table rather than one flat stream, because a reader asking "what
    do you know about me" is asking a question per kind: which threads, which
    opinions, which devices, what an agent wrote down. Each list carries the
    fields named in `PersonalDataService` and no others - adding a column to a
    table must not silently add it to what every person can download.

    **The audit trail is deliberately absent.** An entry naming the person as an
    actor is the organization's record of what was done in it, not the person's
    data to take away - and an entry with its actor removed is worse than one
    naming a deleted account. `docs/security.md` says so in the same breath as
    the inventory.
    """

    private_task_history: list[PrivateTaskHistoryExport] = Field(default_factory=list)
    private_task_schemas: list[PrivateTaskSchemaExport] = Field(default_factory=list)
    private_task_boards: list[PrivateTaskBoardExport] = Field(default_factory=list)
    private_task_records: list[PrivateTaskRecordExport] = Field(default_factory=list)
    connected_accounts: list[ConnectedAccountExport] = Field(default_factory=list)
    coding_task_changes: list[CodingTaskChangeExport] = Field(default_factory=list)
    outcomes: list[OutcomeExport] = Field(default_factory=list)
    phone_contacts: list[PhoneContactExport] = Field(default_factory=list)
    phone_case_attempts: list[PhoneCaseAttemptExport] = Field(default_factory=list)
    phone_calls: list[PhoneCallExport] = Field(default_factory=list)
    meetings: list[MeetingExport] = Field(default_factory=list)
    meeting_calendar_settings: list[MeetingCalendarSettingsExport] = Field(default_factory=list)
    meeting_calendar_joins: list[MeetingCalendarJoinExport] = Field(default_factory=list)
    project_trackers: list[ProjectTrackingExport] = Field(default_factory=list)
    routine_sources: list[RoutineSourceExport] = Field(default_factory=list)
    routine_health: list[RoutineHealthExport] = Field(default_factory=list)
    routine_device_waits: list[RoutineDeviceWaitExport] = Field(
        default_factory=list,
        description="Their durable device activations, including unconsumed event context.",
    )
    routine_deliveries: list[RoutineAnswerExport] = Field(
        default_factory=list,
        description="The person's canonical resumed routine answers and their console handoff status.",
    )
    exported_at: datetime = Field(description="When this document was produced.")
    profile: dict[str, Any] = Field(description="The account itself. Never the password hash.")
    conversations: list[dict[str, Any]] = Field(description="Threads this person started.")
    messages: list[dict[str, Any]] = Field(
        description=(
            "Every turn of those threads, answers included - a transcript with every "
            "second turn removed answers nothing."
        )
    )
    tool_calls: list[dict[str, Any]] = Field(
        description=(
            "What the agents did to answer those turns, with the arguments sent and "
            "what came back - a transcript without them says an agent did something "
            "and not what."
        )
    )
    memberships: list[dict[str, Any]] = Field(
        description="Which organizations they belong to, as what, and since when."
    )
    ratings: list[dict[str, Any]] = Field(description="Answers they marked good or bad.")
    reactions: list[dict[str, Any]] = Field(
        default_factory=list, description="The emoji they put on chat messages."
    )
    run_outcomes: list[dict[str, Any]] = Field(
        default_factory=list, description="Outcomes they reported for runs after the runs ended."
    )
    case_verdicts: list[dict[str, Any]] = Field(
        description="Eval scores they passed or failed by hand, with the note they left."
    )
    scored_answers: list[dict[str, Any]] = Field(
        description="Answers to their runs that an eval score kept, with when it was scored."
    )
    sessions: list[dict[str, Any]] = Field(
        description="Where and when they signed in. Never the credential; the row holds a hash."
    )
    runs: list[dict[str, Any]] = Field(description="Runs they started, and what each cost.")
    knowledge_searches: list[dict[str, Any]] = Field(
        description="What agents searched their knowledge bases for while answering them."
    )
    memory: list[dict[str, Any]] = Field(
        description="What agents have written down about them, in every organization."
    )
    memory_claims: list[dict[str, Any]] = Field(
        description=(
            "The facts, preferences and decisions agents recorded about them, with their "
            "source, validity and status - the superseded, merged and retracted ones too."
        )
    )
    channel_identities: list[dict[str, Any]] = Field(
        description="The Slack, Telegram, Mattermost, Teams, Discord and WhatsApp accounts they linked."
    )
    slash_commands: list[dict[str, Any]] = Field(description="Shortcuts they saved.")
    dashboard_layouts: list[dict[str, Any]] = Field(description="How they arranged their console.")
    notifications: list[dict[str, Any]] = Field(
        description=(
            "Every notification addressed to them, the ones a channel opt-out hid "
            "included - a row hidden from the bell is still a row held about them."
        )
    )
    notification_preferences: list[dict[str, Any]] = Field(
        description="Which events they chose to hear about, per channel."
    )
    notification_routes: list[dict[str, Any]] = Field(
        default_factory=list, description="Their explicit private notification destinations."
    )
    chatgpt_registrations: list[ChatGPTRegistrationRead] = Field(
        default_factory=list,
        description="Official ChatGPT application registration metadata; no grants or security generation.",
    )
    personal_model_keys: list[PersonalModelKeyRead] = Field(
        default_factory=list, description="Personal LLM connection metadata; never API keys."
    )
    personal_model_generations: list[PersonalModelGenerationRead] = Field(
        default_factory=list,
        description="Connection security metadata retained after disconnection; no grant or authorization generation.",
    )
    coding_accounts: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Personal coding account metadata; never credentials or refresh tokens.",
    )
    browser_sign_ins: list[dict[str, Any]] = Field(
        description=(
            "The sites they kept a browser sign-in to, and when it was last used. "
            "Never the sign-in itself, which is their session on that site."
        )
    )
    api_keys: list[dict[str, Any]] = Field(
        description=(
            "The API keys they issued: name, prefix, permissions and dates. "
            "Never the key or its hash."
        )
    )
    personal_work_context: list[dict[str, JsonValue]] = Field(
        default_factory=list,
        description="Private derived work checkpoints whose sources remain readable.",
    )
    suggestions: list[dict[str, Any]] = Field(
        description=(
            "What the platform proposed to them on its own initiative - drawn from "
            "their requests - and what they answered, dismissed ones included. "
            "What a watch found is among them, as kind `finding`."
        ),
    )
    watches: list[dict[str, Any]] = Field(
        description=(
            "What they asked the platform to watch in their own connections: what "
            "to look for and leave out, how often, and when it last looked."
        ),
    )
    oauth_grants: list[dict[str, Any]] = Field(
        description=(
            "The clients they let act as them, with the permissions and dates. "
            "Never a code or token the consent was exchanged for."
        )
    )
    case_proposals: list[dict[str, Any]] = Field(
        description=(
            "Test cases drafted from their conversations and still waiting for a "
            "decision - a paraphrase of what they asked is still about them."
        )
    )


class PersonalDataPurge(BaseModel):
    """What a deletion removed that no cascade would have reached."""

    memory_notes: int = Field(description="Notes agents held about them, across organizations.")
    channel_identities: int = Field(
        description="Platform accounts removed rather than left unlinked."
    )
    workspaces: int = Field(
        description="User-scoped agent workspaces, which no cascade reaches either."
    )
    dataset_cases: int = Field(
        description="Dataset cases taken from their conversations, kept but unlinked from them."
    )
    anonymised_cases: int = Field(
        description="Dataset case revisions whose text, taken from them, was replaced."
    )
    case_copies: int = Field(
        description="Eval attempts and scores of those revisions, cleared of what they recorded."
    )
    search_variants: int = Field(
        default=0,
        description="Improve search variants written over a dataset holding those revisions, "
        "cleared of their text.",
    )
    search_winners: int = Field(
        default=0,
        description="Edits and checked text an Improve search brought over from such a dataset, "
        "cleared of their text.",
    )
    attempt_notes: int = Field(
        default=0,
        description="Notes on the attempts of Improve sessions they started or last continued.",
    )
    history_turns: int = Field(
        description="Cases asked by somebody else whose earlier turns held theirs, now replaced."
    )
    case_notes: int = Field(
        description="Dataset cases that kept their comment on somebody else's answer as a note."
    )
    evidence_quotes: int = Field(
        description="Quotes of them the authoring assistant kept as evidence, removed."
    )
    gap_drafts: int = Field(
        description="Knowledge-gap drafts written from topics holding their searches, discarded."
    )
    knowledge_searches: int = Field(
        description="Knowledge searches made while answering them, including API runs."
    )
    knowledge_gap_reasons: int = Field(
        default=0, description="Classifier reasons about answers to this person, cleared."
    )
    scored_answers: int = Field(
        description="Eval scores of their runs, kept but without the answer they scored."
    )
    case_proposals: int = Field(
        description="Proposed dataset cases drafted from their conversations, deleted undecided.",
    )
    table_authorship: int = Field(
        default=0,
        description="Table records, record changes and comments that named them as the writer "
        "or among the people a comment named, now a former member's.",
    )
