"""Every kind of background job, what it carries and where it runs (#2219).

A service enqueues one of these with `app.services.background_jobs.enqueue`;
a worker runs it with the handler `app/worker/handlers.py` binds to its kind.
The split is deliberate: this module imports Pydantic and nothing else, so a
route that queues an ingestion does not import the parser that will run it.

Attempts follow one rule (decided for #2219): three by default, two for
ingestion - a parse that failed twice will fail a third time, and each try
costs embeddings - and one for a scheduled sweep, whose next tick is its retry.
An attempt is spent at the claim, so a job that kills its worker spends one
too; see `app.db.models.background_job`.
"""

import enum
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class Pool(enum.StrEnum):
    """Which workers run a job. Each pool has its own concurrency, so one cannot starve another."""

    AGENT = "agent"
    """Agent runs: long, waiting on models, cheap in memory."""
    EVAL = "eval"
    """Eval runs: hours over a large dataset, so they never hold a slot an agent run needs."""
    INGEST = "ingest"
    """Parsing and embedding: CPU and memory heavy, each job in a child process."""
    SYSTEM = "system"
    """Sweeps, cleanups and reports: short, and nearly always idle."""
    WORKFLOW = "workflow"
    """Workflow nodes: HTTP, file and sandbox steps, mostly waiting, some holding a large file."""
    MEETING = "meeting"
    """Meeting bots: each holds its slot for the whole call, hours of mostly waiting on a browser."""


class Priority(enum.IntEnum):
    """Within a pool, lower goes first."""

    INTERACTIVE = 0
    SCHEDULED = 1
    BULK = 2


class Payload(BaseModel):
    """What a job carries: identifiers and primitives, never a row or a session."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class WakeTask(Payload):
    organization_id: UUID
    task_id: UUID
    revision: int = Field(ge=1)


class CollectAppTaskRun(Payload):
    """An App task's run that ended: its delivered files go where the task keeps them."""

    organization_id: UUID
    run_id: UUID


class RevertCodingTask(Payload):
    organization_id: UUID
    change_id: UUID
    user_id: UUID
    claim_id: UUID
    api_key_id: UUID | None = None


class ConversationEnvironmentPayload(Payload):
    environment_id: UUID
    organization_id: UUID
    revision: int = Field(ge=1)


class PortableTransferPayload(Payload):
    operation_id: UUID
    organization_id: UUID
    revision: int = Field(ge=1)


class MoveProjectWorkspacePayload(Payload):
    transfer_id: UUID
    project_id: UUID
    organization_id: UUID
    user_id: UUID
    api_key_id: UUID | None = None
    source_backend: Literal["state", "service"]
    source_connection_id: UUID | None
    source_generation: UUID | None
    source_workspace_id: UUID | None
    target_backend: Literal["state", "service"]
    target_connection_id: UUID | None
    target_runtime: str | None
    target_name: str


def project_move_generation(transfer_id: UUID, attempt: int) -> UUID:
    """Isolate each attempt, so a lost worker cannot write into the activated copy."""
    return uuid5(transfer_id, str(attempt))


class ChannelDelivery(Payload):
    organization_id: UUID
    bot_id: UUID
    platform: Literal["sms", "imessage"]
    payload: dict[str, JsonValue]


class WhatsAppDelivery(Payload):
    organization_id: UUID
    bot_id: UUID
    authorization_generation: UUID | None = None
    chat_id: str = Field(max_length=255, repr=False)
    messages_json: str = Field(max_length=4 * 1024 * 1024, repr=False)


class WhatsAppWindowRefusal(Payload):
    organization_id: UUID
    bot_id: UUID
    authorization_generation: UUID | None = None
    chat_id: str = Field(max_length=255, repr=False)
    run_id: UUID
    at: datetime | None = None


class ChannelMessageFile(Payload):
    filename: str
    mime_type: str
    size: int
    handle: str = Field(repr=False)
    handle_key_version: int | None = None
    duration_seconds: float | None = None
    author_id: str | None = None


class ChannelMessage(Payload):
    """An authenticated native event, without webhook credentials or raw provider envelopes."""

    receipt_id: UUID
    organization_id: UUID
    bot_id: UUID
    authorization_generation: UUID
    platform: Literal[
        "slack", "telegram", "mattermost", "teams", "discord", "matrix", "google_chat"
    ]
    platform_user_id: str
    server_url: str = ""
    platform_chat_id: str
    chat_type: Literal["private", "group"]
    text: str
    platform_username: str | None = None
    platform_display_name: str | None = None
    message_id: str | None = None
    broadcast_mention: bool = False
    addressed: bool | None = None
    edit_admitted: bool = False
    interaction_handle: str | None = Field(default=None, repr=False)
    interaction_key_version: int = 1
    platform_team_id: str | None = None
    attachments: list[ChannelMessageFile] = Field(default_factory=list)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class ChannelPress(Payload):
    """A press on an approval or a question, to continue its run in the chat's queue.

    The press as the platform reported it, acknowledged before it was queued. Its
    acknowledgement and form handles are left out: Discord's is the interaction's
    own bearer token, and settling a prompt needs neither. `server_url` is the
    bot's Matrix server, so erasing a person finds their queued presses.
    """

    organization_id: UUID
    bot_id: UUID
    authorization_generation: UUID
    prompt_id: UUID
    platform: str = Field(max_length=32)
    platform_user_id: str = Field(max_length=255)
    server_url: str = ""
    platform_chat_id: str = Field(max_length=512)
    value: str = Field(max_length=256)
    platform_username: str | None = None
    message_id: str | None = None
    prompt_text: str | None = Field(default=None, max_length=8 * 1024, repr=False)
    delivery_id: str | None = None
    locale: str = "en"


class EmailDelivery(Payload):
    organization_id: UUID
    bot_id: UUID
    body: str = Field(max_length=25 * 1024 * 1024)
    attachment_handles: list[str] = Field(default_factory=list, max_length=10)


class AddressProof(Payload):
    user_id: UUID


SecurityEvent = Literal[
    "password_changed",
    "password_reset",
    "api_key_issued",
    "application_approved",
    "device_paired",
    "credentials_revoked",
    "earlier_access_ended",
]
"""Something lasting that changed on an account, which its address is told about."""


class SecurityNotice(Payload):
    user_id: UUID
    event: SecurityEvent


class ChannelHandbackCall(Payload):
    tool_id: str | None = None
    presentation_kind: Literal["draft", "generic", "platform"] | None = None
    tool_call_id: str
    tool_name: str
    args: dict[str, JsonValue]
    result: str | None = None


class ChannelHandbackFile(Payload):
    filename: str
    mime_type: str
    stored_leaf: str


class ChannelHandback(Payload):
    initial_reply_id: UUID | None = None
    submission_started: bool = False
    message_id: str | None = None
    organization_id: UUID
    run_id: UUID
    bot_id: UUID
    platform_chat_id: str
    private_chat: bool
    output: str
    tool_calls: list[ChannelHandbackCall] = Field(default_factory=list)
    generated_files: frozenset[str] = frozenset()
    notice: bool = False
    attachments: list[ChannelHandbackFile] = Field(default_factory=list)


class RoutineChatAnswer(Payload):
    """Ids only: the answer text and the bot token are read when the job runs."""

    organization_id: UUID
    trigger_id: UUID
    run_id: UUID
    conversation_id: UUID
    session_id: UUID
    message_id: UUID


class NoPayload(Payload):
    """For a job whose work is to look at the current state."""


class AnalyzeChannel(Payload):
    organization_id: UUID
    observation_id: UUID
    generation: UUID
    admission_hash: str = Field(min_length=64, max_length=64)
    revision: int = Field(ge=1)
    messages: list[dict[str, JsonValue]] = Field(min_length=1, max_length=20)


class Tick(Payload):
    """A scheduled job: the occurrence it was fired for, the same on every attempt."""

    scheduled_for: datetime


class IngestDocument(Payload):
    rag_document_id: UUID
    collection_name: str
    filepath: str
    source_path: str
    replace: bool
    attempt: int
    """Which dispatch of the document this is (#1598) - not the job's attempt."""
    replace_own_only: bool = False
    """A retry's replace: only what no *other* row tracks, never another upload's copy."""


class ReadChatFile(Payload):
    """Read a chat attachment's text with its organization's (or agent's) document parser.

    `read_by` is the reader the file was set to when this was queued and `read_id` this
    read's own name on the row; a turn that switched the file to another reader, or
    queued another read, meanwhile owns the row, and this read settles nothing.
    """

    file_id: UUID
    organization_id: UUID
    read_by: str
    read_id: UUID


class ParseDocument(Payload):
    """Parse a stored original for a preview: its snapshot, never its vectors.

    `dispatch` is the row's `parse_dispatch` when this job was queued; only this
    job may settle that parse.
    """

    rag_document_id: UUID
    dispatch: UUID
    collection_name: str
    filepath: str
    source_path: str


class SyncCollection(Payload):
    sync_log_id: UUID
    source: str
    collection_name: str
    mode: str
    path: str
    knowledge_base_id: UUID | None


class SyncConnectorSource(Payload):
    source_id: UUID
    sync_log_id: UUID | None


def sync_source_key(source_id: UUID) -> str:
    """What every sync of one source shares: one queued at a time, one running at a time."""
    return f"sync-source:{source_id}"


class DialPhone(Payload):
    call_id: UUID


class RunMeetingBot(Payload):
    organization_id: UUID
    meeting_id: UUID


class TranscribeMeetingAudio(Payload):
    organization_id: UUID
    meeting_id: UUID
    seq: int


class TranscribeMeeting(Payload):
    organization_id: UUID
    meeting_id: UUID


class SummarizeMeeting(Payload):
    organization_id: UUID
    meeting_id: UUID
    number: int


class AnswerMeetingQuestion(Payload):
    organization_id: UUID
    meeting_id: UUID
    message_id: UUID


class RemoveMeetingFiles(Payload):
    organization_id: UUID
    removal_id: UUID


class DispatchSourceEvent(Payload):
    organization_id: UUID
    dispatch_id: UUID


class FireTrigger(Payload):
    trigger_id: UUID
    source_policy_id: UUID | None = None
    activation_id: UUID | None = None
    event_context: str | None = None
    # Older workers reject unknown keys, even JSON null.
    event_source_id: UUID | None = Field(
        default=None, exclude_if=lambda source_id: source_id is None
    )
    event_prompt_key: str | None = Field(default=None, exclude_if=lambda key: key is None)
    claimed_at: datetime | None = None
    """The `fire_in_flight_since` the scheduled claim stamped - its claim ticket."""


class DeliverRoutineAnswer(Payload):
    organization_id: UUID
    run_id: UUID


class NotifyWebChatCompletion(Payload):
    organization_id: UUID
    run_id: UUID


class ConversationTaskJob(Payload):
    task_id: UUID
    organization_id: UUID


class ContinueWebChat(Payload):
    """A web chat run whose last parked call a person decided: continue it as them."""

    organization_id: UUID
    run_id: UUID
    decider_user_id: UUID
    impersonator_id: UUID | None
    approval_id: UUID
    """The decision that queued this, so a run that moved on since is left alone."""


class FillColumn(Payload):
    """Fill the next cells of one column's fill (#3900); the fill row holds its queue."""

    organization_id: UUID
    fill_id: UUID


class ImportTableFile(Payload):
    """Import the next rows of a CSV file into a table; the import row holds where it got."""

    organization_id: UUID
    import_id: UUID


class CommentReply(Payload):
    """Where a run asked from a record comment posts its answer (#3900)."""

    table_id: UUID
    record_id: UUID
    thread_id: UUID


class RunAgent(Payload):
    """An asynchronous `POST /agents/{id}/run`: who asked, and what they sent."""

    agent_id: UUID
    organization_id: UUID
    user_id: UUID
    api_key_id: UUID | None
    """The key that asked, so the worker re-establishes its narrowed context; `None` for a session."""
    prompt: str
    conversation_id: UUID
    environment_id: UUID | None
    file_ids: list[UUID]
    project_execution_target: Literal["agent", "project"] | None = Field(
        default=None, exclude_if=lambda target: target is None
    )
    digest: str
    """The request's fingerprint: an idempotent retry must send the same one."""
    execution_token: UUID | None = Field(default=None, exclude_if=lambda token: token is None)
    """Transient claim metadata, never stored: a worker may steer only its own live attempt."""
    steer_target: UUID | None = Field(default=None, exclude_if=lambda target: target is None)
    """The compatible attempt running when this message arrived. Otherwise a normal turn."""
    reply: CommentReply | None = Field(default=None, exclude_if=lambda reply: reply is None)
    """For a run asked from a record comment: the thread its answer is posted to."""
    app_task_id: UUID | None = Field(default=None, exclude_if=lambda task: task is None)
    """The App task an App's agent action ran for (#3898); its status follows the run."""
    app_submission_id: UUID | None = Field(
        default=None, exclude_if=lambda submission: submission is None
    )
    """The task's submission this run is: only the latest one sets the task's status."""
    artifact_id: UUID | None = Field(default=None, exclude_if=lambda artifact: artifact is None)
    """The App whose agent action asked for this run: the only page that may read it."""
    parks_questions: bool = Field(default=False, exclude_if=lambda parks: not parks)
    """Park on an `ask_user` question for the person to answer later, as an App's run does."""
    quotes_others: bool = Field(default=False, exclude_if=lambda quotes: not quotes)
    """The prompt quotes what other people wrote - a record's document asked to be
    drafted into - so the run reaches nothing personal and every write waits."""


class AdvanceImprovement(Payload):
    """One short, restartable transition; paid work runs in its own child job."""

    run_id: UUID
    organization_id: UUID


class SearchImprovement(Payload):
    """One unit of a search attempt: a round of proposals, or scoring one variant."""

    run_id: UUID
    organization_id: UUID


class SearchSkillImprovement(Payload):
    """One unit of a search over a skill's body: a round of proposals, or scoring one variant."""

    run_id: UUID
    organization_id: UUID


class AdvanceSkillImprovement(Payload):
    """One short, restartable step of a session on a skill line; paid work runs in a child."""

    run_id: UUID
    organization_id: UUID


class AdvanceSkillCheck(Payload):
    """Move a skill check's agents on once their runs have settled."""

    check_id: UUID
    organization_id: UUID


class RunEval(Payload):
    """One eval run, answered, scored and compared case by case."""

    eval_run_id: UUID
    organization_id: UUID


class GenerateCases(Payload):
    """One case generation, drafted by the case generator."""

    generation_id: UUID
    organization_id: UUID


class ExtractCaseKeys(Payload):
    """One case's keys, drafted by the key extractor from its reference answer."""

    draft_id: UUID
    organization_id: UUID


class ReportKeyCoverage(Payload):
    """Which of a dataset's keys an agent's sources cover, judged by the source coverage agent."""

    report_id: UUID
    organization_id: UUID


class RunAuthoring(Payload):
    """One Improve or Verify the authoring assistant was asked for."""

    request_id: UUID
    organization_id: UUID


class ClassifyGaps(Payload):
    """Answers read for the knowledge gaps of these knowledge bases, as the person who asked.

    Without `message_ids`, a knowledge base's newest unread answers, as its
    Knowledge gaps tab asks; with them, and with `eval_run_ids`, those answers
    alone, as an improvement session sorts the answers it found bad.
    """

    organization_id: UUID
    knowledge_base_ids: list[UUID] = Field(max_length=50)
    user_id: UUID
    message_ids: list[UUID] | None = Field(default=None, max_length=500)
    eval_run_ids: list[UUID] | None = Field(default=None, max_length=500)
    """A session's failed training answers from evals, by the run that gave each."""
    improvement_run_id: UUID | None = None


class DraftTopic(Payload):
    """One knowledge gap topic drafted, as the person - or through the key - that asked."""

    organization_id: UUID
    topic_id: UUID
    user_id: UUID | None
    api_key_id: UUID | None = None
    quoted_usd: Decimal | None = Field(default=None, ge=0)
    """The price the person agreed to, rechecked before the drafter runs."""


class DispatchWorkflowNode(Payload):
    """One node attempt of a workflow run, named by the outbox row's node run.

    No organization id: the job row carries it, and the dispatcher takes its scope
    from the run row rather than from a payload.
    """

    workflow_run_id: UUID
    node_run_id: UUID


class DispatchOutcome(Payload):
    """What a dispatch tick did, kept on the job for Admin -> Background jobs."""

    status: Literal["nothing_to_claim", "not_dispatched", "settled"]


class ThinkForPerson(Payload):
    """One person in one organization, for the platform's nightly look at their week (#2301)."""

    organization_id: UUID
    user_id: UUID
    refresh_open: bool = False


class LearnFromCorrection(Payload):
    """A person's edit of one part of an agent's draft, to be read for a writing preference (#3959)."""

    organization_id: UUID
    user_id: UUID
    conversation_id: UUID
    tool_call_id: str = Field(max_length=100)
    version: int = Field(ge=0)
    field: int = Field(ge=0)
    text: str


class ExtractMemory(Payload):
    """One finished chat run, to be read for what a later conversation should remember (#2090)."""

    organization_id: UUID
    run_id: UUID
    audience_user_id: UUID | None = None
    """The runner's admitted person; absent on jobs queued before audience capture existed."""
    audience_room_key: str | None = Field(default=None, max_length=200, pattern=r"^room:[^:]+:.+$")

    @model_validator(mode="after")
    def _room_has_an_admitted_person(self) -> Self:
        if self.audience_room_key is not None and self.audience_user_id is None:
            raise ValueError("Room capture requires the runner's admitted person")
        return self


class DeliverMemoryInbox(Payload):
    """Recheck and deliver one shared memory transition."""

    organization_id: UUID
    claim_id: UUID
    previous_id: UUID
    rule_version: int
    policy_version: int
    revision_at: datetime
    change: Literal["changed", "cancelled", "review"]
    source: Literal["gmail", "webhook", "reviewed"]
    source_event_id: UUID | None = None


class BackfillMemoryObjects(Payload):
    """One bounded step of a backfill requested by an organization owner."""

    organization_id: UUID
    requested_by: UUID
    cutoff: datetime


class LookThroughWatch(Payload):
    """One person's watch over one of their connections, due for a look (#2301)."""

    watch_id: UUID
    scheduled_for: datetime | None = None


class InstallRolePack(Payload):
    """The routines of a role pack, to create for the person who accepted it (#2301)."""

    organization_id: UUID
    user_id: UUID
    pack_id: str


class WelcomeMember(Payload):
    """Somebody who just joined, to greet in the chat apps the organization connected (#2301)."""

    organization_id: UUID
    user_id: UUID


class Restamp(Payload):
    collection: str
    organization_id: UUID
    knowledge_base_id: UUID


class BasePurge(Payload):
    """A deleted knowledge base whose collection's table stays (#2537, #2747)."""

    collection: str
    knowledge_base_id: UUID
    vector_document_ids: list[str] | None = Field(
        default=None, exclude_if=lambda vector_document_ids: vector_document_ids is None
    )
    """Only these documents' chunks, for a base that is kept: a cleared default
    takes uploads again under the same id once its drop commits, so a purge of
    every chunk filed under it would take theirs too (#2560). `None` purges the
    whole base. Left out of the dump when `None`, as `prefixes` is."""
    takes_unfiled: bool = Field(default=False, exclude_if=lambda takes_unfiled: not takes_unfiled)
    """With `vector_document_ids`, also those documents' unfiled chunks of
    `tenant`: the base's unfiled document rows went with it, since no other base
    on the name takes them (#2560). Left out of the dump when off."""
    tenant: UUID | None = Field(default=None, exclude_if=lambda tenant: tenant is None)
    """The base's vector tenant, which an unfiled chunk is matched by - `None`
    for the deployment-wide one."""


class WipeSubscriptionAccounts(Payload):
    """Gateway scopes whose sign-ins go: members who left, organizations deleted.

    Scopes rather than people, because the organization may already be gone."""

    scopes: list[str] = Field(min_length=1)


class RetireDropboxGrant(Payload):
    """A Dropbox grant AgenticOS stopped using, sealed under its organization, to revoke after commit."""

    organization_id: UUID
    sealed: str = Field(repr=False)
    """The whole credential, sealed as the vault row held it. Blanked when the job ends."""
    key_version: int = Field(ge=1)
    reason: Literal["replaced", "deleted", "unclaimed"]
    name: str = Field(max_length=128)
    """The credential's name, or the name typed before authorizing."""
    secret_id: UUID | None = None
    """The vault row; none for an unclaimed hold."""
    member_id: UUID | None = None
    """The hold's owner, only for `unclaimed`: the key of the lock a Save shares."""

    @model_validator(mode="after")
    def _an_unclaimed_grant_belongs_to_a_member_not_a_row(self) -> Self:
        if (self.reason == "unclaimed") != (self.member_id is not None and self.secret_id is None):
            raise ValueError("Only an unclaimed grant names its member, and it names no row")
        return self


class DropboxGrantRetired(Payload):
    """What a retirement found: revoked now or earlier, or kept because a credential holds it."""

    status: Literal["revoked", "kept"]


class DiscardVectorDocument(Payload):
    """Chunks an ingest wrote for a document deleted while it indexed (#2565).

    The tracking row is gone, so this is the only record of them. `tenant` and
    `knowledge_base_id` are the scope the chunks were stamped with."""

    collection: str
    vector_document_id: str
    tenant: UUID | None
    knowledge_base_id: UUID | None


class CleanupExternalState(Payload):
    storage_paths: list[str]
    collections: list[str]
    restamps: list[Restamp]
    # Defaulted, so a job queued by a release before it existed still parses; and
    # left out of the dump when empty, so a worker from that release (whose payload
    # forbids extra fields) still runs every cleanup that carries none. Only an
    # organization purge carries prefixes, and only a current worker runs it.
    prefixes: list[str] = Field(default_factory=list, exclude_if=lambda prefixes: not prefixes)
    """Storage prefixes removed whole - an organization's generated media (#2310)."""
    required_paths: list[str] = Field(
        default_factory=list, exclude_if=lambda required_paths: not required_paths
    )
    """Files whose failed unlink fails the job, so it is retried - generated media
    whose rows went with the delete that queued this (#2310). Defaulted and left
    out of the dump when empty, as `prefixes` is. A previous-release worker
    refuses a job that carries them; a current one runs it."""
    base_purges: list[BasePurge] = Field(
        default_factory=list, exclude_if=lambda base_purges: not base_purges
    )
    """Deleted bases whose chunks go from a table that is kept, because another
    base still holds its name (#2537). Defaulted and left out of the dump when
    empty, as `prefixes` is."""


class SettleLater(Exception):
    """A settler that cannot close what its job left yet - a worker still holds it.

    The worker logs it without a traceback and leaves the end owed, so the
    rescuer's next pass runs the settler again.
    """


@dataclass(frozen=True)
class TaskKind:
    """What a worker needs to know about a claimed job: where it runs, for how long, how often."""

    kind: str
    payload_type: type[Payload]
    pool: Pool
    max_attempts: int
    timeout: timedelta
    priority: Priority
    # Whether an administrator may withdraw a queued job of this kind. Not when a
    # row outside the queue - a document, a sync log - waits in `processing` for
    # the job to settle it: cancelled, nothing ever would.
    cancellable: bool = True
    uncancellable_because: str = (
        "its document or sync would stay in progress with nothing left to finish it. "
        "Pause the kind instead."
    )
    """What the panel says when `cancellable` is false: why, and what to do instead."""
    # Whether a worker that died under a job of this kind counts toward pausing the
    # kind. Not when something else already stops a job that keeps killing its
    # worker, and a crash takes down every job the worker held at once.
    counts_deaths: bool = True
    retry_refusal: str | None = None
    """Why a dead job needs a new domain request instead of queue-level replay."""


@dataclass(frozen=True)
class Task[P: Payload](TaskKind):
    """One kind of job, typed by its payload, as a service enqueues it."""

    payload_type: type[P]

    def dump(self, payload: P) -> dict[str, JsonValue]:
        return payload.model_dump(mode="json")

    def load(self, raw: dict[str, JsonValue]) -> P:
        return self.payload_type.model_validate(raw)


def _sweep(
    kind: str, *, timeout: timedelta = timedelta(minutes=15), max_attempts: int = 1
) -> Task[Tick]:
    return Task(
        kind=kind,
        payload_type=Tick,
        pool=Pool.SYSTEM,
        max_attempts=max_attempts,
        timeout=timeout,
        priority=Priority.SCHEDULED,
    )


INGEST_DOCUMENT = Task(
    kind="ingest-document",
    payload_type=IngestDocument,
    pool=Pool.INGEST,
    max_attempts=2,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
    cancellable=False,
)
# One attempt: a preview is asked for by somebody watching it, and a failed one
# is parsed again from the console rather than behind their back.
PARSE_DOCUMENT = Task(
    kind="parse-document",
    payload_type=ParseDocument,
    pool=Pool.INGEST,
    max_attempts=1,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
    cancellable=False,
)
# Two attempts, as ingestion: a parser that is down may be up for the second, and a
# person is waiting on the file in the composer either way.
READ_CHAT_FILE = Task(
    kind="read-chat-file",
    payload_type=ReadChatFile,
    pool=Pool.INGEST,
    max_attempts=2,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
)
SYNC_COLLECTION = Task(
    kind="sync-collection",
    payload_type=SyncCollection,
    pool=Pool.INGEST,
    max_attempts=2,
    timeout=timedelta(hours=4),
    priority=Priority.BULK,
    cancellable=False,
)
SYNC_SOURCE = Task(
    kind="sync-source",
    payload_type=SyncConnectorSource,
    pool=Pool.INGEST,
    max_attempts=2,
    timeout=timedelta(hours=4),
    priority=Priority.BULK,
    cancellable=False,
)
# One attempt, for the reason `RUN_AGENT` below has one: a fire is an agent run,
# and a worker that died under it may already have paid for its model calls and
# made its tools' side effects. The dead job waits on Admin -> Background jobs,
# where somebody who knows what the run did can retry it.
# One sign-in link to the account's own address. It is minted when the job runs, so a
# link is valid only once the job, not the request that queued it, has committed.
SEND_ADDRESS_PROOF = Task(
    kind="send-address-proof",
    payload_type=AddressProof,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)
SEND_SECURITY_NOTICE = Task(
    kind="send-security-notice",
    payload_type=SecurityNotice,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)
WAKE_TASK = Task(
    kind="wake-task",
    payload_type=WakeTask,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(seconds=60),
    priority=Priority.SCHEDULED,
)
DISPATCH_SOURCE_EVENT = Task(
    kind="dispatch-source-event",
    payload_type=DispatchSourceEvent,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(seconds=60),
    priority=Priority.SCHEDULED,
)
FIRE_TRIGGER = Task(
    kind="fire-trigger",
    payload_type=FireTrigger,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=3),
    priority=Priority.SCHEDULED,
)
DIAL_PHONE = Task(
    kind="dial-phone",
    payload_type=DialPhone,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(seconds=60),
    priority=Priority.INTERACTIVE,
)

END_PHONE = Task(
    kind="end-phone",
    payload_type=DialPhone,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(seconds=60),
    priority=Priority.INTERACTIVE,
)

DELIVER_ROUTINE_ANSWER = Task(
    kind="deliver-routine-answer",
    payload_type=DeliverRoutineAnswer,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)

RUN_CONVERSATION_TASK = Task(
    kind="run-conversation-task",
    payload_type=ConversationTaskJob,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=3),
    priority=Priority.INTERACTIVE,
)
RETURN_CONVERSATION_TASK = Task(
    kind="return-conversation-task",
    payload_type=ConversationTaskJob,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=3),
    priority=Priority.INTERACTIVE,
)

# One attempt: a bot that died mid-call is a gap the member is told about, not a
# second guest asking the host to be let in again.
RUN_MEETING_BOT = Task(
    kind="run-meeting-bot",
    payload_type=RunMeetingBot,
    pool=Pool.MEETING,
    max_attempts=1,
    # The longest stay a deployment may allow, the longest waiting room, and the
    # time to open and end a sandbox browser around them.
    timeout=timedelta(minutes=1440, seconds=3600 + 900),
    priority=Priority.INTERACTIVE,
    retry_refusal="Send a new bot from Meetings; a bot that died is not sent into the call again",
)

# One recorded minute of a call that shows no captions, transcribed while the bot
# is still in it - not on the meeting pool, whose slots the bots in calls hold.
# One attempt: a minute that failed is left to the final pass.
TRANSCRIBE_MEETING_AUDIO = Task(
    kind="transcribe-meeting-audio",
    payload_type=TranscribeMeetingAudio,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.INTERACTIVE,
    retry_refusal="A minute given up on was settled; use Transcribe again on the meeting's page",
)

# The whole recording once more after the call, a minute at a time. One attempt:
# a pass that stops says why on the meeting, and the live transcript stays. On the
# agent pool, waiting on the speech-to-text provider as an agent run waits on a
# model: never on the meeting pool, where hours-long passes would hold every slot
# a bot admitted to a call needs, nor among the short sweeps of the system pool.
TRANSCRIBE_MEETING = Task(
    kind="transcribe-meeting",
    payload_type=TranscribeMeeting,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=4),
    priority=Priority.SCHEDULED,
    retry_refusal="Use Transcribe again on the meeting's page; it checks the recording is still kept",
)

# The meeting assistant's summary of a settled transcript. One attempt, as for
# the other system agents: a run that failed is recorded, and its owner asks for
# another summary rather than paying for a silent second one.
SUMMARIZE_MEETING = Task(
    kind="summarize-meeting",
    payload_type=SummarizeMeeting,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=30),
    priority=Priority.SCHEDULED,
    retry_refusal="Ask for another summary on the meeting's page; a failed one stays as it was",
)

# A question asked of a meeting bot in the call's chat, answered by the agent that
# sent it while the call goes on. One attempt: a second would answer twice, and a
# reply minutes late is worth less than the apology the lost one gets.
ANSWER_MEETING_QUESTION = Task(
    kind="answer-meeting-question",
    payload_type=AnswerMeetingQuestion,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.INTERACTIVE,
    retry_refusal="Ask the bot again in the call; a lost answer was apologized for, not replayed",
)

# A deleted meeting's audio files, removed once the delete commits. Three attempts:
# removing a prefix is idempotent. One that dies is settled `failed` on the
# member's removal row, which they try again from Meetings.
REMOVE_MEETING_FILES = Task(
    kind="remove-meeting-files",
    payload_type=RemoveMeetingFiles,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=30),
    priority=Priority.SCHEDULED,
    retry_refusal="Use Try again on Meetings; a removal given up on says it failed there",
)

# Two attempts where `RUN_AGENT` allows one, because a second attempt cannot run
# the agent twice: the continuation claims the parked run and goes ahead only
# while it still waits on this decision. A worker that died before the run moved
# on leaves it waiting, and the second attempt continues it; one that died after
# leaves it `running`, for the stale-run sweep, and the second attempt does nothing.
# An attempt that fails before the run moved on rolls back, so the same holds.
CONTINUE_WEB_CHAT = Task(
    kind="continue-web-chat",
    payload_type=ContinueWebChat,
    pool=Pool.AGENT,
    max_attempts=2,
    timeout=timedelta(hours=3),
    priority=Priority.INTERACTIVE,
)

NOTIFY_WEB_CHAT_COMPLETION = Task(
    kind="notify-web-chat-completion",
    payload_type=NotifyWebChatCompletion,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)


# A batch of an agent column's cells, one agent run each. Each cell is written and
# taken off the fill's queue in one transaction, so a worker that died mid-batch loses
# no cell and writes none twice; the cell it was on runs again, which may pay for that
# one model call twice. A batch ends after `CELLS_PER_JOB` cells and queues the next.
FILL_COLUMN = Task(
    kind="fill-column",
    payload_type=FillColumn,
    pool=Pool.AGENT,
    max_attempts=3,
    timeout=timedelta(minutes=30),
    priority=Priority.SCHEDULED,
)
# A batch of rows at a time, each in its own transaction with the offset it reached,
# then the next batch queued: a retry re-reads nothing already written.
IMPORT_TABLE_FILE = Task(
    kind="import-table-file",
    payload_type=ImportTableFile,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=10),
    priority=Priority.BULK,
)
SWEEP_TABLE_IMPORTS = Task(
    kind="sweep-table-imports",
    payload_type=Tick,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.BULK,
)
# One attempt: a run a worker died under has already spent, and a second would
# run the agent again - its model calls and its tools' side effects with it. The
# caller reads `failed` and decides; that is what idempotency keys are for.
RUN_AGENT = Task(
    kind="run-agent",
    payload_type=RunAgent,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=3),
    priority=Priority.INTERACTIVE,
)
# One attempt, for `RUN_AGENT`'s reason: the cases a dead worker answered were
# paid for. A job that ends for good - withdrawn, timed out, its worker dead -
# closes its run through the kind's settler, which frees the organization's eval
# slots it held; `REAP_ABANDONED_EVALS` is the ceiling when that settler cannot
# run. A pool of its own, because a run holds its slot for as long as it lasts -
# waiting on the organization's eval slots included - and in a shared pool enough
# of them would leave a person's API run and every trigger fire with no slot at
# all.
RUN_EVAL = Task(
    kind="run-eval",
    retry_refusal="Start a new eval run from Evals; a failed eval has already been settled",
    payload_type=RunEval,
    pool=Pool.EVAL,
    max_attempts=1,
    timeout=timedelta(hours=12),
    priority=Priority.BULK,
)
# One attempt: each improver call is billed. A job that ends for good fails its
# request through the kind's settler, and the request's own staleness check, when
# it is next read, is the ceiling when that settler cannot run.
RUN_AUTHORING = Task(
    kind="run-authoring",
    payload_type=RunAuthoring,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
)
# One attempt each: every classifying and drafting call is billed, and what one
# recorded stays recorded, so a session or a topic reads the job's end.
CLASSIFY_GAPS = Task(
    kind="classify-gaps",
    payload_type=ClassifyGaps,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=10),
    priority=Priority.INTERACTIVE,
)
DRAFT_TOPIC = Task(
    kind="draft-knowledge-gap",
    payload_type=DraftTopic,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=10),
    priority=Priority.INTERACTIVE,
)
# One attempt: the generator's call is billed. A job that ends without the
# handler finishing the generation - its worker killed - fails the generation
# through its settler, so nothing waits on it for ever.
GENERATE_CASES = Task(
    kind="generate-cases",
    payload_type=GenerateCases,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=30),
    priority=Priority.INTERACTIVE,
    cancellable=False,
)
EXTRACT_CASE_KEYS = Task(
    kind="extract-case-keys",
    payload_type=ExtractCaseKeys,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=10),
    priority=Priority.INTERACTIVE,
    cancellable=False,
)
REPORT_KEY_COVERAGE = Task(
    kind="report-key-coverage",
    payload_type=ReportKeyCoverage,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=20),
    priority=Priority.INTERACTIVE,
    cancellable=False,
)
# One attempt, like `RUN_AGENT`: `dispatch_outbox`, not the job, holds a node's
# position, and a second attempt of the same job could only find its claim held.
# Re-running a node is the workflow reconciler's call, made from `node_attempts`.
# A queued job is not withdrawn from the panel: it would only delay the node until
# the poll backstop queues it again - cancel the run instead. Its own pool, so a
# fan-out cannot hold the agent pool's slots, and an agent waiting on a workflow
# cannot wait on a slot of its own pool. A worker's death is not counted toward the
# breaker: one crash ends every node the worker held, and `WORKFLOW_RETRY_CEILING`
# already stops a node that keeps killing its worker.
WORKFLOW_DISPATCH_NODE = Task(
    kind="workflow-dispatch-node",
    payload_type=DispatchWorkflowNode,
    pool=Pool.WORKFLOW,
    max_attempts=1,
    timeout=timedelta(hours=3),
    priority=Priority.SCHEDULED,
    cancellable=False,
    uncancellable_because=(
        "the node would only wait until the poll queues it again. Cancel the workflow run instead."
    ),
    counts_deaths=False,
)
# One attempt: it is a model call booked to the person's proactivity limit, and
# the next night is the retry - nothing a person asked for waits on it.
THINK_FOR_PERSON = Task(
    kind="think-for-person",
    payload_type=ThinkForPerson,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=10),
    priority=Priority.BULK,
)
# One attempt: a model call on the maintenance role's budget for one finished run.
# The conversation is not lost if it fails - the agent can still `remember` - and a
# retry would pay for the same read twice.
EXTRACT_MEMORY = Task(
    kind="extract-memory",
    payload_type=ExtractMemory,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.BULK,
)
# One attempt for the same reason as EXTRACT_MEMORY: a lost lesson costs nothing
# the person cannot teach again, and a retry would pay for the same read twice.
LEARN_FROM_CORRECTION = Task(
    kind="learn-from-correction",
    payload_type=LearnFromCorrection,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.BULK,
)
DELIVER_MEMORY_INBOX = Task(
    kind="deliver-memory-inbox",
    payload_type=DeliverMemoryInbox,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=1),
    priority=Priority.SCHEDULED,
)
SHADOW_MEMORY_INBOX = Task(
    kind="shadow-memory-inbox",
    payload_type=DeliverMemoryInbox,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=3),
    priority=Priority.BULK,
)
BACKFILL_MEMORY_OBJECTS = Task(
    kind="backfill-memory-objects",
    payload_type=BackfillMemoryObjects,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=1),
    priority=Priority.BULK,
)
# One attempt, like the nightly look: a model call on the person's limit, and the
# watch's next look is the retry.
LOOK_THROUGH_WATCH = Task(
    kind="look-through-watch",
    payload_type=LookThroughWatch,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=10),
    priority=Priority.BULK,
)
# One attempt, like the welcome: a direct message sent twice is worse than one
# the next morning's briefing catches up on.
BRIEF_PERSON = Task(
    kind="brief-person",
    payload_type=ThinkForPerson,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.SCHEDULED,
)
# Three: creating a routine is idempotent per pack (a routine already made from
# the same template is not made twice), and the person clicked and is waiting.
INSTALL_ROLE_PACK = Task(
    kind="install-role-pack",
    payload_type=InstallRolePack,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=5),
    priority=Priority.INTERACTIVE,
)
# One: a greeting is best-effort, and a retry would greet the person a second
# time on every platform that had already succeeded. A platform that fails is
# logged and the others still try, inside the one attempt.
WELCOME_MEMBER = Task(
    kind="welcome-member",
    payload_type=WelcomeMember,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.SCHEDULED,
)
CLEANUP_EXTERNAL_STATE = Task(
    kind="cleanup-external-state",
    payload_type=CleanupExternalState,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=30),
    priority=Priority.SCHEDULED,
)
# Three: the delete is idempotent, and the chunks stay searchable until it runs.
DISCARD_VECTOR_DOCUMENT = Task(
    kind="discard-vector-document",
    payload_type=DiscardVectorDocument,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=5),
    priority=Priority.SCHEDULED,
)

WIPE_SUBSCRIPTION_ACCOUNTS = Task(
    kind="wipe-subscription-accounts",
    payload_type=WipeSubscriptionAccounts,
    pool=Pool.SYSTEM,
    max_attempts=5,
    timeout=timedelta(minutes=5),
    priority=Priority.SCHEDULED,
)

# Five attempts, as for the other external cleanup: Dropbox may be down for minutes, and
# the last failure is the admins' notice, so a few retries are worth waiting for.
RETIRE_DROPBOX_GRANT = Task(
    kind="retire-dropbox-grant",
    payload_type=RetireDropboxGrant,
    pool=Pool.SYSTEM,
    max_attempts=5,
    timeout=timedelta(minutes=2),
    priority=Priority.SCHEDULED,
    retry_refusal=(
        "The grant was blanked when this job ended; "
        "revoke it in the Dropbox account, under Connected apps"
    ),
)

ADVANCE_IMPROVEMENT = Task(
    kind="advance-improvement",
    payload_type=AdvanceImprovement,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)
SWEEP_IMPROVEMENTS = _sweep("sweep-improvements")
# One attempt: its answers were paid for. A dead job's variant is scored once more
# when the session next advances, then given up; one unit per organization at a time.
SEARCH_IMPROVEMENT = Task(
    kind="search-improvement",
    payload_type=SearchImprovement,
    pool=Pool.EVAL,
    max_attempts=1,
    timeout=timedelta(minutes=15),
    priority=Priority.BULK,
)
# As an agent's search: one attempt, and one unit per organization across both.
SEARCH_SKILL_IMPROVEMENT = Task(
    kind="search-skill-improvement",
    payload_type=SearchSkillImprovement,
    pool=Pool.EVAL,
    max_attempts=1,
    timeout=timedelta(minutes=15),
    priority=Priority.BULK,
)
ADVANCE_SKILL_IMPROVEMENT = Task(
    kind="advance-skill-improvement",
    payload_type=AdvanceSkillImprovement,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)
SWEEP_SKILL_IMPROVEMENTS = _sweep("sweep-skill-improvements")

ADVANCE_SKILL_CHECK = Task(
    kind="advance-skill-check",
    payload_type=AdvanceSkillCheck,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)
SWEEP_SKILL_CHECKS = _sweep("sweep-skill-checks")

ADVANCE_SKILL_CHECK = Task(
    kind="advance-skill-check",
    payload_type=AdvanceSkillCheck,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)
SWEEP_SKILL_CHECKS = _sweep("sweep-skill-checks")

CHECK_AGENT_TRIGGERS = _sweep("check-agent-triggers")
POLL_PORTAL_GRANTS = _sweep("poll-portal-grants")
DELIVER_NOTIFICATIONS = _sweep("deliver-notifications")
DISPATCH_DUE_SYNCS = _sweep("dispatch-due-syncs")
RETRY_SANDBOX_DESTROYS = _sweep("retry-sandbox-destroys")
SWEEP_SANDBOX_OPERATIONS = _sweep("sweep-sandbox-operations")
SWEEP_MCP_CONNECTIONS = _sweep("sweep-mcp-connections")
SYNC_DISCORD_ROLES = _sweep("sync-discord-roles")
EXPIRE_APPROVALS = _sweep("expire-approvals")
WHATSAPP_NUDGES = _sweep("whatsapp-nudges")
EXPIRE_INVITATIONS = _sweep("expire-invitations")
SWEEP_REFRESH_HISTORY = _sweep("sweep-refresh-history")
EXPIRE_CASE_KEY_DRAFTS = _sweep("expire-case-key-drafts")
REAP_STALE_RUNS = _sweep("reap-stale-runs")
SWEEP_TEARDOWN_RESERVATIONS = _sweep("sweep-teardown-reservations")
SWEEP_RAG_SCRATCH = _sweep("sweep-rag-scratch")
APPLY_RETENTION = _sweep("apply-retention", timeout=timedelta(hours=2))
SWEEP_NOTIFICATIONS = _sweep("sweep-notifications")
SWEEP_BACKGROUND_JOBS = _sweep("sweep-background-jobs")
CONSOLIDATE_MEMORY = _sweep("consolidate-memory", timeout=timedelta(minutes=10))
REAP_VOICE_CALLS = _sweep("reap-voice-calls")
REAP_MEETINGS = _sweep("reap-meetings")
PURGE_MEETING_AUDIO = _sweep("purge-meeting-audio")
SYNC_MEETING_CALENDARS = _sweep("meeting-calendars", timeout=timedelta(minutes=5))
SEND_CALENDAR_BOTS = _sweep("meeting-calendar-bots")
CHECK_EVAL_SUITES = _sweep("check-eval-suites")
REAP_ABANDONED_EVALS = _sweep("reap-abandoned-evals")
GROUP_KNOWLEDGE_GAPS = _sweep("group-knowledge-gaps")
WORKFLOW_DISPATCH_POLL = _sweep("workflow-dispatch-poll", timeout=timedelta(minutes=2))
WORKFLOW_RECONCILE = _sweep("workflow-reconcile", timeout=timedelta(minutes=5))
WORKFLOW_SCHEDULES_CHECK = _sweep("workflow-schedules-check", timeout=timedelta(minutes=5))
WORKFLOW_TABLE_TRIGGERS = _sweep("workflow-table-triggers", timeout=timedelta(minutes=5))
SOURCE_DELIVERY_RETENTION = _sweep("source-delivery-retention", timeout=timedelta(minutes=10))
WORKFLOW_RUN_RETENTION = _sweep("workflow-run-retention", timeout=timedelta(hours=2))
WORKFLOW_LOG_ALERTS = _sweep("workflow-log-alerts", timeout=timedelta(minutes=5))
RECONCILE_CONVERSATION_TASKS = _sweep("reconcile-conversation-tasks", timeout=timedelta(seconds=30))
SWEEP_GENERATED_MEDIA = _sweep("sweep-generated-media")
SEND_DIAGNOSTICS = _sweep("send-diagnostics", timeout=timedelta(seconds=60))
PROACTIVE_SWEEP = _sweep("proactive-sweep")
CHANNEL_OBSERVATION_SWEEP = _sweep("channel-observation-sweep")
ANALYZE_CHANNEL = Task(
    kind="analyze-channel",
    payload_type=AnalyzeChannel,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.SCHEDULED,
    retry_refusal="Wait for new channel messages; automatic replies are not replayed",
)
WATCH_SWEEP = _sweep("watch-sweep")
# Three attempts, unlike the sweeps above: a sweep's next tick is the same work
# again, but the next report is a week or a month away and covers another window,
# so an occurrence lost to a deploy or an outage was never sent. Each occurrence
# is idempotent across attempts (Codex, #2248).
WEEKLY_USAGE_REPORT = _sweep("weekly-usage-report", timeout=timedelta(hours=1), max_attempts=3)
MONTHLY_USAGE_REPORT = _sweep("monthly-usage-report", timeout=timedelta(hours=1), max_attempts=3)

REVERT_CODING_TASK = Task(
    retry_refusal="Retry the revert from its conversation so its files and current access can be checked again",
    kind="revert-coding-task",
    payload_type=RevertCodingTask,
    pool=Pool.AGENT,
    max_attempts=3,
    timeout=timedelta(minutes=3),
    priority=Priority.INTERACTIVE,
)

PROVISION_CONVERSATION_ENVIRONMENT = Task(
    kind="provision-conversation-environment",
    payload_type=ConversationEnvironmentPayload,
    pool=Pool.WORKFLOW,
    max_attempts=1,
    timeout=timedelta(minutes=3),
    priority=Priority.INTERACTIVE,
    retry_refusal="Open the environment again; interrupted provider creation must not be replayed implicitly",
)
CLEANUP_CONVERSATION_ENVIRONMENT = Task(
    kind="cleanup-conversation-environment",
    payload_type=ConversationEnvironmentPayload,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=1),
    priority=Priority.BULK,
)
MAINTAIN_CONVERSATION_ENVIRONMENT = Task(
    kind="maintain-conversation-environment",
    payload_type=ConversationEnvironmentPayload,
    pool=Pool.WORKFLOW,
    max_attempts=1,
    timeout=timedelta(seconds=45),
    priority=Priority.BULK,
)
SWEEP_CONVERSATION_ENVIRONMENTS = Task(
    kind="sweep-conversation-environments",
    payload_type=Tick,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(seconds=30),
    priority=Priority.BULK,
)

PORTABLE_TRANSFER = Task(
    kind="portable-transfer",
    payload_type=PortableTransferPayload,
    pool=Pool.INGEST,
    max_attempts=1,
    timeout=timedelta(minutes=30),
    priority=Priority.INTERACTIVE,
    retry_refusal="Start a new transfer; an expired upload or a reviewed import must not be replayed implicitly",
)

SWEEP_PORTABLE_TRANSFERS = Task(
    kind="sweep-portable-transfers",
    payload_type=Tick,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.BULK,
)

# Writes the run's files to the task's Project folder or its own storage. Retried: a
# run already delivered for is recognised and left alone.
COLLECT_APP_TASK_RUN = Task(
    kind="collect-app-task-run",
    payload_type=CollectAppTaskRun,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=10),
    priority=Priority.INTERACTIVE,
)
EXPIRE_APP_TASK_SCRATCH = Task(
    kind="expire-app-task-scratch",
    payload_type=Tick,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=5),
    priority=Priority.BULK,
)

MOVE_PROJECT_WORKSPACE = Task(
    retry_refusal="Start a new transfer in the project's sandbox settings; retired transfer copies cannot be reused",
    kind="move-project-workspace",
    payload_type=MoveProjectWorkspacePayload,
    pool=Pool.INGEST,
    max_attempts=3,
    timeout=timedelta(minutes=30),
    priority=Priority.INTERACTIVE,
)

PROCESS_CHANNEL_CONTROL = Task(
    kind="process-channel-control",
    payload_type=ChannelMessage,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=1),
    priority=Priority.INTERACTIVE,
    retry_refusal="Send the control command again; the previous request is not replayed",
)

PROCESS_CHANNEL_MESSAGE = Task(
    kind="process-channel-message",
    payload_type=ChannelMessage,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
    retry_refusal="Send a new message after checking the run; an interrupted action may already have executed",
)

# The same queue as the chat's messages: a press that continues a run must not
# run beside a turn of the same conversation (#3934).
PROCESS_CHANNEL_PRESS = Task(
    kind="process-channel-press",
    payload_type=ChannelPress,
    pool=Pool.AGENT,
    max_attempts=1,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
    retry_refusal="Press the button again after checking the run; an approved action may already have executed",
)

PROCESS_CHANNEL_DELIVERY = Task(
    kind="process-channel-delivery",
    payload_type=ChannelDelivery,
    pool=Pool.AGENT,
    max_attempts=3,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
)

PROCESS_EMAIL_DELIVERY = Task(
    kind="process-email-delivery",
    payload_type=EmailDelivery,
    pool=Pool.AGENT,
    max_attempts=3,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
)

PROCESS_WHATSAPP_DELIVERY = Task(
    kind="process-whatsapp-delivery",
    payload_type=WhatsAppDelivery,
    pool=Pool.AGENT,
    max_attempts=3,
    timeout=timedelta(hours=1),
    priority=Priority.INTERACTIVE,
)

PROCESS_WHATSAPP_WINDOW_REFUSAL = Task(
    kind="process-whatsapp-window-refusal",
    payload_type=WhatsAppWindowRefusal,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)

DELIVER_CHANNEL_REPLY = Task(
    kind="deliver-channel-reply",
    payload_type=ChannelHandback,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
    retry_refusal="Check whether the answer arrived before sending the saved response again",
)

DELIVER_CHANNEL_HANDBACK = Task(
    kind="deliver-channel-handback",
    payload_type=ChannelHandback,
    pool=Pool.SYSTEM,
    max_attempts=3,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)

# A chat send has no cross-provider idempotency key. Spend its single attempt
# before execution; an unknown network result must not automatically post twice.
ROUTINE_CHAT_ANSWER = Task(
    kind="routine-chat-answer",
    payload_type=RoutineChatAnswer,
    pool=Pool.SYSTEM,
    max_attempts=1,
    timeout=timedelta(minutes=2),
    priority=Priority.INTERACTIVE,
)

TASKS: dict[str, TaskKind] = {
    task.kind: task
    for task in (
        FILL_COLUMN,
        IMPORT_TABLE_FILE,
        SWEEP_TABLE_IMPORTS,
        SEND_ADDRESS_PROOF,
        SEND_SECURITY_NOTICE,
        PROCESS_CHANNEL_CONTROL,
        PROCESS_CHANNEL_MESSAGE,
        PROCESS_CHANNEL_PRESS,
        PROCESS_CHANNEL_DELIVERY,
        PROCESS_EMAIL_DELIVERY,
        PROCESS_WHATSAPP_DELIVERY,
        PROCESS_WHATSAPP_WINDOW_REFUSAL,
        DELIVER_CHANNEL_REPLY,
        DELIVER_CHANNEL_HANDBACK,
        ROUTINE_CHAT_ANSWER,
        MOVE_PROJECT_WORKSPACE,
        PROVISION_CONVERSATION_ENVIRONMENT,
        CLEANUP_CONVERSATION_ENVIRONMENT,
        MAINTAIN_CONVERSATION_ENVIRONMENT,
        SWEEP_CONVERSATION_ENVIRONMENTS,
        PORTABLE_TRANSFER,
        SWEEP_PORTABLE_TRANSFERS,
        COLLECT_APP_TASK_RUN,
        EXPIRE_APP_TASK_SCRATCH,
        REVERT_CODING_TASK,
        INGEST_DOCUMENT,
        PARSE_DOCUMENT,
        READ_CHAT_FILE,
        SYNC_COLLECTION,
        SYNC_SOURCE,
        FIRE_TRIGGER,
        DISPATCH_SOURCE_EVENT,
        WAKE_TASK,
        DIAL_PHONE,
        RUN_MEETING_BOT,
        TRANSCRIBE_MEETING_AUDIO,
        TRANSCRIBE_MEETING,
        SUMMARIZE_MEETING,
        ANSWER_MEETING_QUESTION,
        REMOVE_MEETING_FILES,
        END_PHONE,
        DELIVER_ROUTINE_ANSWER,
        CONTINUE_WEB_CHAT,
        NOTIFY_WEB_CHAT_COMPLETION,
        RUN_AGENT,
        RUN_EVAL,
        RUN_AUTHORING,
        ADVANCE_IMPROVEMENT,
        SWEEP_IMPROVEMENTS,
        SEARCH_IMPROVEMENT,
        SEARCH_SKILL_IMPROVEMENT,
        ADVANCE_SKILL_IMPROVEMENT,
        SWEEP_SKILL_IMPROVEMENTS,
        ADVANCE_SKILL_CHECK,
        SWEEP_SKILL_CHECKS,
        CLASSIFY_GAPS,
        DRAFT_TOPIC,
        GENERATE_CASES,
        EXTRACT_CASE_KEYS,
        REPORT_KEY_COVERAGE,
        RUN_CONVERSATION_TASK,
        RETURN_CONVERSATION_TASK,
        RECONCILE_CONVERSATION_TASKS,
        WORKFLOW_DISPATCH_NODE,
        THINK_FOR_PERSON,
        EXTRACT_MEMORY,
        LEARN_FROM_CORRECTION,
        DELIVER_MEMORY_INBOX,
        SHADOW_MEMORY_INBOX,
        BACKFILL_MEMORY_OBJECTS,
        LOOK_THROUGH_WATCH,
        BRIEF_PERSON,
        INSTALL_ROLE_PACK,
        WELCOME_MEMBER,
        CLEANUP_EXTERNAL_STATE,
        DISCARD_VECTOR_DOCUMENT,
        WIPE_SUBSCRIPTION_ACCOUNTS,
        RETIRE_DROPBOX_GRANT,
        CHECK_AGENT_TRIGGERS,
        POLL_PORTAL_GRANTS,
        DELIVER_NOTIFICATIONS,
        DISPATCH_DUE_SYNCS,
        RETRY_SANDBOX_DESTROYS,
        SWEEP_SANDBOX_OPERATIONS,
        SWEEP_MCP_CONNECTIONS,
        SYNC_DISCORD_ROLES,
        EXPIRE_APPROVALS,
        WHATSAPP_NUDGES,
        EXPIRE_INVITATIONS,
        SWEEP_REFRESH_HISTORY,
        EXPIRE_CASE_KEY_DRAFTS,
        REAP_STALE_RUNS,
        SWEEP_TEARDOWN_RESERVATIONS,
        SWEEP_RAG_SCRATCH,
        APPLY_RETENTION,
        SWEEP_NOTIFICATIONS,
        SWEEP_BACKGROUND_JOBS,
        CONSOLIDATE_MEMORY,
        REAP_VOICE_CALLS,
        REAP_MEETINGS,
        PURGE_MEETING_AUDIO,
        SYNC_MEETING_CALENDARS,
        SEND_CALENDAR_BOTS,
        CHECK_EVAL_SUITES,
        REAP_ABANDONED_EVALS,
        GROUP_KNOWLEDGE_GAPS,
        WORKFLOW_DISPATCH_POLL,
        WORKFLOW_RECONCILE,
        WORKFLOW_SCHEDULES_CHECK,
        WORKFLOW_TABLE_TRIGGERS,
        WORKFLOW_RUN_RETENTION,
        SOURCE_DELIVERY_RETENTION,
        WORKFLOW_LOG_ALERTS,
        SWEEP_GENERATED_MEDIA,
        SEND_DIAGNOSTICS,
        PROACTIVE_SWEEP,
        CHANNEL_OBSERVATION_SWEEP,
        ANALYZE_CHANNEL,
        WATCH_SWEEP,
        WEEKLY_USAGE_REPORT,
        MONTHLY_USAGE_REPORT,
    )
}
"""Every kind, by name: what a worker looks a claimed job up in."""
