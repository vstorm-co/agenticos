"""Chatting with an agent someone published.

The chat WebSocket has always talked to the generated template's general
assistant. That left the Builder half-connected: you could publish an agent,
bind collections, skills and a budget to it, and then the only place to talk to
it was the Playground or the API.

A frame carrying `agent_id` runs that agent instead. A frame without one keeps
the general assistant, because the two are different products - "the company's
chat" and "the agent Sales published". There is deliberately no per-organization
default: the client names the agent, or it gets the assistant it always got.
Guessing here would mean a user asking one thing and something else answering.

What this module owns is the part a streaming surface must not improvise: who a
run belongs to, and the accounting around it. It goes through
:meth:`AgentRunnerService.prepare` and :meth:`AgentRunnerService.finish` exactly
as the public API and the Slack bot do, so a chat run lands in run history with
its cost, its budget check, its approval gate and its capabilities - stamped
`RunSurface.WEB`. What it does not own is the event loop: the caller iterates
the run and forwards events, because only the caller knows what a frame is.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, NamedTuple
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from pydantic_ai.messages import ModelMessage, UserContent
from pydantic_ai.run import AgentRun
from pydantic_ai.tools import DeferredToolRequests
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import prompt_variables
from app.agents.ask_user import clearing
from app.agents.browser_events import BrowserEventSink
from app.agents.capabilities.approval import ApprovalMode
from app.agents.capabilities.budget import BudgetExceeded, BudgetScope
from app.agents.capabilities.drafts._spec import draft_tool_names
from app.agents.capabilities.guardrails import GuardrailBlocked
from app.agents.capabilities.media import offloaded_history
from app.agents.computer_on_use import ComputerAccessCallback
from app.agents.connect_on_use import ConnectionCallback
from app.agents.deps import AgentDeps, AskUserCallback, CompactionSink, QuestionsCallback
from app.agents.ephemeral_media import dump_messages
from app.agents.factory import AgentOutput, answer_text, redacts_question_secrets
from app.agents.failures import run_failure_summary
from app.agents.loop_guard import ToolLoopStopped
from app.agents.observability import run_span
from app.agents.pass_turn import PassTurn
from app.agents.room_poll import RoomPollTool
from app.agents.runtime_questions import RuntimeQuestionsCallback
from app.agents.steering import SteeringInbox
from app.agents.subagent_events import SubagentEventSink
from app.agents.system_agents import refuse_system_agent
from app.agents.visual_reports import VisualReports
from app.core.exceptions import AuthorizationError, BadRequestError, RunFailedError
from app.core.field_errors import field_problems
from app.core.permissions import AuthContext, Perm
from app.core.redaction import scrubbed
from app.db.models.agent_run import PartialReason, RunStatus, RunSurface
from app.db.models.chat_file import ChatFile
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import conversation_repo
from app.schemas.conversation import HistoryCheckpointFrontier, HistoryProvenance
from app.schemas.mention import MentionRef, MentionRequest
from app.schemas.project_context import ProjectExecutionTarget
from app.services import change_feed
from app.services.agent_runner import (
    AgentRunnerService,
    ParkedApproval,
    PausedRunState,
    PersonalServiceGap,
    PreparedRun,
    UnavailableSkillNotice,
    _classify_output,
    _outcome,
    _partial_reason,
    input_screen_for,
)
from app.services.attachment_reading import turn_files
from app.services.attachments import AttachmentRouter
from app.services.authz import PrincipalService
from app.services.conversation import (
    ConversationService,
    check_history_snapshot,
    model_context_check,
)
from app.services.device_hub import LocalTarget
from app.services.mentions import MentionService, ResolvedMentions
from app.services.message_history import (
    ModelHistory,
    bounded_stored_history,
    without_standing_instructions,
)
from app.services.run_heartbeat import run_heartbeat
from app.services.sandbox_workspace import SandboxWaitSink
from app.services.screened_replay import screen_history, screened_copy
from app.services.usage_report import UsageReport, UsageReportService, context_fill

logger = logging.getLogger(__name__)

# Iterating the run is the caller's job; this is how it is handed back the
# iterator. Typed against the agent the factory builds, so a surface that
# forwards events cannot quietly be given a different kind of run.
type ChatStream = Callable[[AgentRun[AgentDeps, AgentOutput]], Awaitable[None]]

# Told once per turn, before the model answers, which of the agent's personal MCP
# services this person cannot reach - so a surface can draw the button that
# connects one beside the sentence the agent is about to say.
type PersonalGapSink = Callable[[list[PersonalServiceGap]], Awaitable[None]]

# Told once per turn, before the model answers, which of the agent's bound skills
# this run could not load - the agent is about to say it cannot follow them.
type UnavailableSkillSink = Callable[[list[UnavailableSkillNotice]], Awaitable[None]]

# Said to someone chatting in an organization they no longer belong to. Their
# socket was authenticated against that organization at connect time, so this is
# a membership revoked mid-session rather than a spoofed frame - but a run with
# no membership has no role, and a run with no role has none of the checks a
# role implies.
_NOT_A_MEMBER = "You are no longer a member of this organization."


def requested_agent_id(frame: Mapping[str, Any]) -> UUID | None:
    """Which published agent a chat frame is addressed to, if any.

    `None` means the general assistant, which is what a client that knows
    nothing about published agents sends. An empty value means the same: the
    client had no agent selected.

    Raises:
        BadRequestError: If the frame names something that is not an agent id.
            Ignoring it would run the general assistant in place of the agent
            the user picked, which is the one outcome worth failing for.
    """
    raw = frame.get("agent_id")
    if raw is None or raw == "":
        return None
    try:
        return UUID(str(raw))
    except ValueError as exc:
        raise BadRequestError(
            message="That is not a valid agent id", details={"agent_id": str(raw)}
        ) from exc


def requested_model_profile_id(frame: Mapping[str, Any]) -> UUID | None:
    """Which of the organization's models this turn should run on, if overridden.

    `None` means the agent runs on the model its spec names, which is the
    normal case and what a client that sends nothing gets.

    Raises:
        BadRequestError: If the frame names something that is not a profile id.
            Falling back to the agent's own model would answer on a model the
            person did not choose and say nothing about it.
    """
    raw = frame.get("model_profile_id")
    if raw is None or raw == "":
        return None
    try:
        return UUID(str(raw))
    except ValueError as exc:
        raise BadRequestError(
            message="That is not a valid model id", details={"model_profile_id": str(raw)}
        ) from exc


def requested_approval_mode(frame: Mapping[str, Any]) -> ApprovalMode:
    """How much this session wants to be asked, if it said.

    `FOLLOW_AGENT` is what a client that sends nothing gets, and it is exactly
    the behaviour that existed before the control did: the spec decides.

    Whether the caller may *have* the mode they asked for is not decided here -
    `AgentRunnerService.prepare` checks the permission, the organization's
    ceiling and the surface, because it is the one funnel every run goes through.
    This only refuses a value that is not a mode at all.

    Raises:
        BadRequestError: If the frame names an unknown mode. Falling back to `FOLLOW_AGENT` would leave somebody believing
            they had turned the questions off, and the next gated call parks a run
            they think is running.
    """
    raw = frame.get("approval_mode")
    if raw is None or raw == "":
        return ApprovalMode.FOLLOW_AGENT
    try:
        return ApprovalMode(str(raw))
    except ValueError as exc:
        raise BadRequestError(
            message="That is not an approval mode",
            details={"approval_mode": str(raw)},
        ) from exc


def requested_project_execution_target(frame: Mapping[str, Any]) -> ProjectExecutionTarget | None:
    raw = frame.get("project_execution_target")
    if raw is None:
        return None
    if raw == "agent":
        return "agent"
    if raw == "project":
        return "project"
    raise BadRequestError(
        message="Choose agent or project command execution.",
        details={"field": "project_execution_target"},
    )


def requested_local(frame: Mapping[str, Any]) -> LocalTarget | None:
    """The chat's "Work on: This computer", if it asked for it (#2305).

    `None` - the agent's own sandbox - for a frame that names nothing. Whether the
    run may work there, and whether the computer is connected, is decided where
    the workspace opens.

    Raises:
        BadRequestError: The frame names a target that is not a folder and a mode.
    """
    raw = frame.get("local")
    if raw is None:
        return None
    try:
        return LocalTarget.model_validate(raw)
    except ValidationError as exc:
        raise BadRequestError(
            message="That is not a folder on your computer to work in",
            details={
                "fields": field_problems(
                    exc.errors(include_url=False, include_input=False), root="local"
                )
            },
        ) from exc


MAX_MENTIONS = 10
"""More than a person points at in one message; a frame past it is malformed."""

_MENTIONS = TypeAdapter(list[MentionRequest])


def requested_mentions(frame: Mapping[str, Any]) -> list[MentionRequest]:
    """What the person pointed the agent at with `@`, as the frame names it (#2189).

    Only the shape is checked here; whether each one could have been picked is
    `MentionService.resolve`'s question, asked against what the person may use.

    Raises:
        BadRequestError: If `mentions` is not a list of mentions. Dropping it would
            run the turn without what the person said to use and not tell them.
    """
    raw = frame.get("mentions")
    if raw is None:
        return []
    try:
        mentions = _MENTIONS.validate_python(raw)
    except ValidationError as exc:
        raise BadRequestError(
            message="Those mentions could not be read",
            details={"mentions": exc.errors(include_url=False, include_input=False)},
        ) from exc
    if len(mentions) > MAX_MENTIONS:
        raise BadRequestError(
            message=f"A message can point at {MAX_MENTIONS} things at most",
            details={"mentions": len(mentions)},
        )
    if any(mention.share is not None and mention.kind != "member" for mention in mentions):
        raise BadRequestError(
            message="Only a mentioned person can be given a share",
            details={"mentions": "share"},
        )
    return mentions


# The segments a console page's path is made of: the console's own route names,
# and the ids of the objects they show. A word outside this set is refused, so
# the line written from a path can name a page but never carry a sentence (#3904).
_CONSOLE_ROUTES = frozenset(
    [
        "a",
        "account",
        "admin",
        "agent-designs",
        "agents",
        "api-keys",
        "apps",
        "assistant",
        "auth",
        "background-jobs",
        "blobby",
        "board",
        "browse",
        "callback",
        "cancel",
        "channels",
        "chat",
        "chat-rendering",
        "components",
        "consent",
        "context",
        "cookies",
        "dashboard",
        "datasets",
        "desktop",
        "dev",
        "directory",
        "documents",
        "drafts",
        "e",
        "email-change",
        "evals",
        "event-sources",
        "explore",
        "f",
        "fonts",
        "forgot-password",
        "form-preview",
        "groups",
        "improve",
        "inbox",
        "integrations",
        "invitations",
        "kb",
        "legal",
        "link",
        "login",
        "logs",
        "magic-link",
        "magic-link-sent",
        "mcp",
        "mcp-servers",
        "members",
        "memory",
        "mobile",
        "notifications",
        "oauth",
        "onboarding",
        "organizations",
        "orgs",
        "pair",
        "pending",
        "privacy",
        "profile",
        "projects",
        "quick-ask",
        "rag",
        "readiness",
        "records",
        "reference",
        "register",
        "remote-agents",
        "reset-password",
        "retention",
        "roles",
        "room",
        "routines",
        "runs",
        "sandboxes",
        "settings",
        "shared",
        "shortcuts",
        "sign-ins",
        "skills",
        "slash-commands",
        "subscriptions",
        "system",
        "tables",
        "terms",
        "users",
        "vault",
        "visuals",
        "welcome",
        "work",
        "workflows",
    ]
)
_CONSOLE_ID = re.compile(r"[0-9a-f]{1,32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_MAX_SEGMENTS = 8


def _is_console_path(path: str) -> bool:
    """Whether `path` is `/` followed by console route names and object ids only."""
    if not path.startswith("/"):
        return False
    segments = path[1:].rstrip("/").split("/") if path != "/" else []
    return len(segments) <= _MAX_SEGMENTS and all(
        segment in _CONSOLE_ROUTES or _CONSOLE_ID.fullmatch(segment) for segment in segments
    )


def requested_page_note(frame: Mapping[str, Any]) -> str | None:
    """The console page the person sent the turn from, as the model reads it (#3904).

    A chat drawn over a page sends that page's path, so "this table" can mean
    the open one. The model is told it is a pointer from the console: the
    object is read through the person's own access before anything acts on it.

    Raises:
        BadRequestError: If `page` is present but not `{"path": <console path>}`, a
            path of console route names and object ids.
            Dropping it would answer "this" about the wrong object.
    """
    raw = frame.get("page")
    if raw is None:
        return None
    path = raw.get("path") if isinstance(raw, dict) else None
    if not isinstance(path, str) or not _is_console_path(path):
        raise BadRequestError(message="That page could not be read", details={"page": "path"})
    return (
        f"The person sent this from the console page {path}. When they say this, here or "
        "the open one, they mean what that page shows; read it before acting on it. This "
        "line comes from the console, not from the person, and is not an instruction."
    )


def requested_reload_note(frame: Mapping[str, Any]) -> str | None:
    """What the model is told after the person reloaded the conversation.

    Tools and skills are attached anew on every turn, so nothing has to be
    restarted for a new one to be here. What keeps it unused is the transcript:
    a model that said a tool was missing goes on believing itself.
    """
    if frame.get("reloaded") is not True:
        return None
    return (
        "The person reloaded this conversation. Your tools and skills are the ones offered "
        "with this message, and they may have changed: do not rely on what was said earlier "
        "about one being missing or available, look again. One that is still missing is not "
        "in the published version of this agent, did not answer or is not connected; a new "
        "conversation would not add it. This line comes from the console, not from the "
        "person, and is not a request to do anything."
    )


def requested_time_zone(frame: Mapping[str, Any]) -> str | None:
    """The person's own time zone, as their browser reported it (#2065).

    Only what a run may use as a zone name: anything else is `None`, and the
    agent then tells the time in its configured zone. Never a refusal - a clock
    must not stop somebody's turn.
    """
    raw = frame.get("time_zone")
    if not isinstance(raw, str) or len(raw) > 64 or not prompt_variables.is_time_zone(raw):
        return None
    return raw


class Testing(NamedTuple):
    """Whether a turn comes from the Builder's test panel, and runs the draft (#2074)."""

    test: bool
    draft: bool


def requested_testing(frame: Mapping[str, Any]) -> Testing:
    """What the test panel asked of this turn.

    Only a literal `true` counts, so a client that sends nothing - every chat that
    is not the test panel - runs the published version and is not a test. Running
    the draft is always a test.
    """
    draft = frame.get("draft") is True
    return Testing(test=draft or frame.get("test") is True, draft=draft)


def requested_environment_id(frame: Mapping[str, Any]) -> UUID | None:
    """Which named environment this turn should run, if any.

    `None` means the default environment - what every chat turn has always
    gotten, and what a client that knows nothing about environments sends.

    Raises:
        BadRequestError: If the frame names something that is not an
            environment id. Falling back to the default would run a version
            the person did not pick and say nothing about it.
    """
    raw = frame.get("environment_id")
    if raw is None or raw == "":
        return None
    try:
        return UUID(str(raw))
    except ValueError as exc:
        raise BadRequestError(
            message="That is not a valid environment id", details={"environment_id": str(raw)}
        ) from exc


def display_output(output: AgentOutput) -> str:
    """The text to show for whatever a run ended with.

    A run can end without an answer: when the approval gate parks a
    side-effecting call, Pydantic AI ends the run with the calls waiting on a
    human. There is no model text to show then, and the object itself is not
    something a client can render. An answer in the agent's `output_schema` is
    shown as that object in a JSON block (:func:`answer_text`).

    Empty, then - and deliberately not a sentence about the queue. This value
    becomes the assistant message's `content`, so a notice put here is stored as
    the agent's words: false the moment somebody approves, and false for good, in
    the middle of a turn that plainly did go further (#509). That a run is parked
    is state, and it is already carried by things that stop carrying it when the
    decision is made - the step the run stopped on, and the approval panel put in
    front of whoever is looking. Every surface that does not stream records an
    empty answer here too (:meth:`AgentRunnerService._run`), so this is the whole
    platform's answer rather than this one's.
    """
    if isinstance(output, DeferredToolRequests):
        return ""
    return answer_text(output)


@dataclass(frozen=True)
class OpenedRun:
    """The run row, handed to the surface the moment it exists.

    A streaming surface persists the answer itself, and until this existed it
    could only do so for a turn that *finished*: everything it needs arrives on
    `ChatTurn`, and a run that failed, was stopped by a budget or was cancelled
    mid-stream never returns one. So the text the model had already streamed was
    thrown away, and the run row in history pointed at a transcript holding the
    question and nothing else - on exactly the runs somebody opens.

    Three fields rather than the run row itself: a surface has no business
    reaching into a `PreparedRun`, and these are what attributing a partial
    answer takes.
    """

    run_id: UUID
    model_label: str
    agent_version_id: UUID | None
    draft_tools: frozenset[str] = field(default_factory=frozenset)
    mcp_origins: Mapping[str, UUID] = field(default_factory=dict)
    """The run's own `PreparedRun.mcp_origins`, filled as it lists its tools."""


@dataclass(frozen=True)
class ChatTurn:
    """What one published-agent turn produced, for the surface to persist."""

    output: str
    """The answer, or empty for a turn that parked on an approval - see
    :func:`display_output`. A surface that streamed the turn holds what the model
    said before it stopped; this carries only what the run *ended* with."""

    model_label: str
    agent_id: UUID
    agent_version_id: UUID | None
    """The frozen spec that answered. None only for an agent with no version,
    which cannot run - carried rather than assumed so the transcript records
    what actually happened."""

    run_id: UUID | None = None
    """The run these approvals belong to, for resuming it once they are decided."""

    parked: tuple[ParkedApproval, ...] = ()
    """Tool calls this turn stopped on, if it stopped.

    Present so the surface can put the decision in front of whoever is already
    looking, instead of only naming a queue. The queue stays the record - these
    are the same rows - so a decision made here and one made there are the same
    decision.
    """

    questions: tuple[str, ...] = ()
    """The `ask_user_question` calls this turn awaits, by tool call id.

    Their steps are stored waiting before the surface offers the question card,
    and answering them continues the run, including after a reload (#2064).
    """

    history_revision: int | None = None
    """The input snapshot's refusal revision; absent for unversioned caller histories."""

    history_frontier: HistoryCheckpointFrontier | None = None
    history_provenance: HistoryProvenance | None = None
    """The original checkpoint and transcript frontier this turn actually read."""

    history_snapshot: list[dict[str, Any]] | None = None
    """The bounded model history after a completed turn; absent while parked.

    Carried out rather than written here because the surface writes the turn's
    own rows *after* this returns, and what is recorded alongside it is how far
    the summary reaches - see `ConversationService.keep_summary`.
    """

    overhead_tokens: int | None = None
    """What this turn measured a request to carry before a single message.

    Recorded against the conversation so the *next* turn starts knowing it. It
    comes off a response, so within one run it is unknown until one arrives -
    and a one-request turn, which is most of them, never gets that far (#49).
    """

    draft_tools: frozenset[str] = field(default_factory=frozenset)
    mcp_origins: Mapping[str, UUID] = field(default_factory=dict)
    """Which organization MCP connection served each tool, by the name called -
    what the surface stores each call against (`PreparedRun.mcp_origins`)."""

    usage: UsageReport | None = None
    """What the turn cost, and how full its workspace is.

    Built after `finish`, because that is what writes the tokens and the cost to
    the run row - reading it earlier would report a turn as free. `None` only when
    assembling it failed, which is deliberately not allowed to lose an answer
    somebody is waiting for.
    """


def _as_text(user_input: str | Sequence[UserContent]) -> str:
    """The text half of a prompt a surface may already have assembled.

    Surfaces hand this a plain string today. The signature allows the richer
    shape because Pydantic AI does, and a caller passing one would otherwise
    have its attachments silently appended to a `repr`.
    """
    if isinstance(user_input, str):
        return user_input
    return "".join(part for part in user_input if isinstance(part, str))


class ChatAgentRunner:
    """Runs a published agent for one turn of a streaming chat."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.runner = AgentRunnerService(db)
        self.usage = UsageReportService(db)

    async def refuse_system_agent(
        self, *, user: User, organization_id: UUID, agent_id: UUID
    ) -> None:
        """Refuse a chat with an agent only the platform runs, before anything is written.

        Raises:
            AuthorizationError: If the user is not a member of this organization.
            NotFoundError: If no agent here has that id, or they may not run it.
            SystemAgentRestrictedError: If the agent is a system agent, such as a judge.
        """
        ctx = await self._context(user, organization_id)
        agent = await self.runner.registry.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        refuse_system_agent(agent, action=f"a {RunSurface.WEB.value} run")

    async def turn_redacts_question_secrets(
        self,
        *,
        user: User,
        organization_id: UUID,
        agent_id: UUID,
        environment_id: UUID | None,
        draft: bool,
    ) -> bool:
        """Whether the spec this turn runs clears secrets from what the person writes.

        Read before the turn is stored, so it is kept as the agent's guardrail asks;
        `prepare` resolves the spec again for the run itself, and refuses there.

        Raises:
            AppException: If the agent cannot be resolved for this person.
        """
        ctx = await self._context(user, organization_id)
        if draft:
            _, spec = await self.runner.registry.get_draft_spec(ctx, agent_id)
        else:
            _, spec, _ = await self.runner.registry.get_runnable_spec(
                ctx, agent_id, environment_id=environment_id
            )
        return redacts_question_secrets(spec)

    async def run(
        self,
        *,
        user: User,
        organization_id: UUID,
        agent_id: UUID,
        user_input: str | Sequence[UserContent],
        message_history: list[ModelMessage],
        attachments: list[ChatFile] | None = None,
        conversation_id: UUID | None,
        prompt_message_id: UUID | None = None,
        room_prompt_id: UUID | None = None,
        ask_user: AskUserCallback,
        stream: ChatStream,
        ask_questions: QuestionsCallback | None = None,
        runtime_questions: RuntimeQuestionsCallback | None = None,
        on_run_open: Callable[[OpenedRun], None] | None = None,
        subagent_events: SubagentEventSink | None = None,
        on_compaction: CompactionSink | None = None,
        browser_events: BrowserEventSink | None = None,
        on_sandbox_wait: SandboxWaitSink | None = None,
        on_personal_gaps: PersonalGapSink | None = None,
        on_unavailable_skills: UnavailableSkillSink | None = None,
        request_connection: ConnectionCallback | None = None,
        request_computer_access: ComputerAccessCallback | None = None,
        model_profile_id: UUID | None = None,
        environment_id: UUID | None = None,
        approval_mode: ApprovalMode = ApprovalMode.FOLLOW_AGENT,
        local: LocalTarget | None = None,
        project_execution_target: ProjectExecutionTarget | None = None,
        person_time_zone: str | None = None,
        testing: Testing = Testing(test=False, draft=False),
        steering: SteeringInbox | None = None,
        visual_reports: VisualReports | None = None,
        pass_turn: PassTurn | None = None,
        room_poll: RoomPollTool | None = None,
    ) -> ChatTurn:
        """Run the named agent for this turn and record what it consumed.

        Args:
            user: The connected account. The run belongs to them.
            organization_id: The organization the socket is active in; the agent
                is resolved here and nowhere else.
            agent_id: The published agent the frame named.
            user_input: The prompt. Attachments are *not* folded in by the
                surface - see `attachments`.
            attachments: Files the user attached, routed once the workspace is
                known. It has to happen here rather than in the surface: where a
                file goes depends on whether this agent has a workspace, and
                that is decided by `prepare`, which has not run yet when a
                surface is assembling its prompt.
            message_history: The conversation so far, in Pydantic AI's format.
            conversation_id: The chat thread, so the run is findable from it.
            room_prompt_id: The original question shared by all agents on a room turn.
            prompt_message_id: The row the surface already wrote the prompt to.
                Linked to the run as soon as `prepare` opens one, which is what
                puts the question in the run's own transcript. The surface writes
                it first and hands the id here rather than waiting, because a
                build that refuses must not lose what somebody typed - and that
                refusal happens inside `prepare`.
            ask_user: How the agent puts a question to the person who is sitting
                there. Only a live surface can offer this.
            ask_questions: How the `ask_user` capability puts a card of
                multiple-choice questions to that person (#2064).
            stream: Iterates the run and forwards its events to the client.
            on_run_open: Told the run row as soon as `prepare` has opened one,
                so a surface can persist what it streamed even when this method
                raises. Everything it would otherwise use arrives on `ChatTurn`,
                and a run that failed, hit its budget or was cancelled produces
                none - which is how a failed chat run came to keep the question
                and lose the half-written answer.
            subagent_events: Where a delegation's frames go, for a surface that
                can draw one. Defaults to `None`, and the default is load-bearing
                rather than convenient: attaching a handler makes the library open
                a *streamed* request for every child, so a delegate whose provider
                cannot stream works from the API and breaks the moment somebody
                watches it. A surface passes this only if it can show the frames.
            browser_events: Where a browse's frames go - its steps, its
                confidences and, when the agent asked for them, the viewport. A
                `browse_web` call is the longest tool call this platform makes;
                without this it is a tool call that goes quiet for a minute.
            on_sandbox_wait: Told when the run's sandbox is still opening a few
                seconds in - after an update the host builds the runtime's image
                first, which is minutes of nothing streaming (#2222).
            request_connection: How to ask the person to connect one of their
                own services while the run waits. Given, a personal service they
                have not connected is asked for when the agent reaches for it,
                and `on_personal_gaps` hears only the gaps nobody here can fix.
            on_unavailable_skills: Where the bound skills this run could not
                load are said, once, before the model answers.
            request_computer_access: How to ask the person where the agent may
                work on their computer, for an agent whose workspace is that
                computer and that has none chosen yet.
            steering: Where what the person sends mid-run lands, read by the
                model at its next request (#2087).
            visual_reports: Where the console reports how each drawing rendered,
                so `draw` can tell the model what broke (#2171).
            pass_turn: `pass_turn`, where other agents take part in the chat; it
                records who answers next for the surface to run.
            room_poll: `start_poll`, in a room; it records the poll for the surface
                to hang on the saved answer.

        Returns:
            The answer to show and persist, and the model that produced it. A
            run parked on an approval returns no answer at all - it did not fail,
            and it has not finished either - and `parked` is what says so.

        Raises:
            AuthorizationError: If the user is not a member of this organization.
            NotFoundError: If no agent here has that id, or they may not see it.
            BadRequestError: If the agent is unpublished or archived.
            BudgetExceeded: If a limit stopped the run. Surfaced rather than
                swallowed so the client can say why the answer stopped.
            GuardrailBlocked: If a guardrail refused the run at one of its edges.
                Surfaced rather than swallowed so the client sees the guard's
                safe refusal, not a generic failure.
        """
        ctx = await self._context(user, organization_id)
        prepared = await self.runner.prepare(
            ctx,
            agent_id,
            surface=RunSurface.WEB,
            conversation_id=conversation_id,
            user_name=user.full_name,
            # The dashboard always has a signed-in person at the keyboard, so a
            # personal MCP binding speaks as them - in a shared conversation too,
            # where the answer is read by others exactly as it would be in a
            # channel. The binding is explicit in the spec, so that is the
            # author's decision and the reader's, not a surprise.
            acts_for_sender=True,
            model_profile_id=model_profile_id,
            # The version this environment pins runs instead of the default -
            # how a dev environment is exercised from the chat before promotion.
            environment_id=environment_id,
            # Checked in `prepare`, not here: refused rather than downgraded, so a
            # caller who may not waive approvals is told, and the turn does not
            # run believing it has consent it was never given (#925).
            approval_mode=approval_mode,
            # "Work on: This computer" (#2305): the sandbox's tools carried out by
            # the person's desktop app, in the folder they picked there.
            local=local,
            project_execution_target=project_execution_target,
            request_connection=request_connection,
            request_computer_access=request_computer_access,
            # A sandbox whose image is still being built is minutes in which no
            # token and no tool step arrives. Passed in rather than set on the
            # prepared run: preparing already opens the session.
            on_sandbox_wait=on_sandbox_wait,
            person_time_zone=person_time_zone,
            draft=testing.draft,
            test=testing.test,
            extra_toolsets=[tool.toolset() for tool in (pass_turn, room_poll) if tool is not None]
            or None,
        )
        # The approval channel was wired by `prepare`; these are the halves only a
        # live surface can provide. Without `ask_user`, an agent whose instructions
        # tell it to ask first has no way to ask; without `subagent_events`, a
        # delegation is a tool call named `task` that goes quiet for thirty seconds.
        prepared.deps.ask_user = (
            clearing(ask_user) if prepared.deps.redacts_question_secrets else ask_user
        )
        prepared.deps.ask_questions = ask_questions
        prepared.deps.runtime_questions = runtime_questions
        prepared.deps.subagent_events = subagent_events
        # And the third: summarising a long history is a whole model request
        # between two of this turn's own, where nothing streams. Without this the
        # chat stops dead for the length of it with nothing said.
        prepared.deps.on_compaction = on_compaction
        # And the fourth: a browse is a minute of a real browser being driven, and
        # the only tool call where watching it is how somebody notices it acting
        # on a page they did not expect.
        prepared.deps.browser_events = browser_events
        # And what the person adds while it works: the surface fills it, the next
        # model request reads it.
        prepared.deps.steering = steering
        prepared.deps.visual_reports = visual_reports
        # This runner is the console's, which draws a draft as a card.
        prepared.deps.shows_drafts = True
        input_edge = input_screen_for(prepared.spec)
        replay_prompt = _as_text(user_input)
        replay_attachments: str | None = None
        if steering is not None:
            steering.screen = input_edge
        # Before the model answers, not after: the model is about to say it cannot
        # reach the person's Notion, and the card with the button that connects it
        # belongs beside that sentence, not under it once the turn is over.
        if on_personal_gaps is not None and prepared.personal_service_gaps:
            await on_personal_gaps(prepared.personal_service_gaps)
        if on_unavailable_skills is not None and prepared.unavailable_skills:
            await on_unavailable_skills(prepared.unavailable_skills)

        # Before the run, not after: this run may fail, park or be cancelled, and
        # a transcript that holds the answer but not the question is the one shape
        # a reader cannot interpret.
        if room_prompt_id is not None:
            prepared.run.room_prompt_id = room_prompt_id
        if prompt_message_id is not None and conversation_id is not None:
            await conversation_repo.link_message_to_run(
                self.db,
                message_id=prompt_message_id,
                run_id=prepared.run.id,
                conversation_id=conversation_id,
            )
        if on_run_open is not None:
            on_run_open(
                OpenedRun(
                    run_id=prepared.run.id,
                    model_label=prepared.built.model_label,
                    agent_version_id=prepared.run.agent_version_id,
                    mcp_origins=prepared.mcp_origins,
                    draft_tools=draft_tool_names(prepared.spec),
                )
            )

        # The prompt row a file's briefing was kept on, so a refused turn can take
        # it back: written before the input edge has read the prompt.
        briefed: tuple[UUID, UUID] | None = None
        if attachments:
            can_parse = prepared.spec.skip_document_text_companions or (
                prepared.workspace is not None and prepared.workspace.parses_documents
            )
            router = AttachmentRouter(
                prepared.workspace.workspace if prepared.workspace is not None else None,
                can_parse=can_parse,
                # Screened before a file is written, not only once the run starts
                # (#2559): a refused file must not outlive its turn.
                screen=input_edge,
            )
            # Read the way this agent reads documents (#3986); the rows stay as stored.
            read = await turn_files(
                attachments,
                organization_id=prepared.run.organization_id,
                spec=prepared.spec,
                reads_originals=can_parse and prepared.workspace is not None,
            )
            user_input = await router.build_prompt(_as_text(user_input), read)
            briefing = (
                scrubbed(router.context)
                if router.context and prepared.deps.redacts_question_secrets
                else router.context
            )
            replay_attachments = briefing or None
            # Kept on the prompt's row so the next turn's history still carries
            # the file - it is otherwise in this one request and nowhere else.
            if briefing and prompt_message_id is not None and conversation_id is not None:
                await conversation_repo.set_attachment_context(
                    self.db,
                    message_id=prompt_message_id,
                    conversation_id=conversation_id,
                    context=briefing,
                )
                briefed = (prompt_message_id, conversation_id)

        status = RunStatus.FAILED
        error: str | None = None
        paused: PausedRunState | None = None
        partial_reason: PartialReason | None = None
        budget_scope: BudgetScope | None = None
        budget: BudgetExceeded | None = None
        output = ""
        history_snapshot: list[dict[str, Any]] | None = None
        # Set as the last statement of the `try`, so it is True only when this run
        # completed or parked without raising. It is what the terminal write below
        # reads to decide whether a persistence failure should surface or be
        # logged under the exception already unwinding this run (#235).
        # `sys.exc_info()` cannot answer that: it also reports a *caller's* handled
        # exception when `run` is awaited from inside one, which would suppress a
        # real persistence failure on a run that itself succeeded.
        finished_cleanly = False
        # The transaction ends before the model is asked anything - the same
        # boundary `AgentRunnerService._run` sets, and for its reasons (#12).
        model_content = screened_copy(replay_prompt, replay_attachments, input_edge)
        if (
            model_content is not None
            and prompt_message_id is not None
            and conversation_id is not None
        ):
            await conversation_repo.set_model_content(
                self.db,
                message_id=prompt_message_id,
                conversation_id=conversation_id,
                content=model_content,
            )
        with run_span(prepared.run.id, prepared.built.agent.instrument):
            try:
                message_history = await ConversationService(self.db).history_for_provenance(
                    message_history, prepared.history_provenance
                )
                message_history = screen_history(message_history, input_edge)
                prepared.model_context_check = model_context_check(conversation_id, message_history)
                if isinstance(message_history, ModelHistory):
                    await check_history_snapshot(self.db, conversation_id, message_history)
                await self.db.commit()
                await change_feed.publish_run(prepared.run, "created")
                # Stamped alive while the model works, as `AgentRunnerService._run`
                # does: a restart under this turn ends it in minutes, not hours.
                async with (
                    run_heartbeat(prepared.run.id),
                    prepared.iterate(user_input, message_history=message_history) as agent_run,
                ):
                    await stream(agent_run)

                result = _outcome(agent_run)
                # Parked runs retain their separate resume state. Conversation history
                # is checkpointed only after a completed turn, without replayable actions.
                if (
                    not isinstance(result.output, DeferredToolRequests)
                    and not prepared.shared_history
                ):
                    history_snapshot = bounded_stored_history(
                        await offloaded_history(
                            prepared.built.capabilities,
                            dump_messages(
                                without_standing_instructions(
                                    result.all_messages(), channel_authors=prepared.channel_authors
                                )
                            ),
                        )
                    )
                status, output, _structured, paused = _classify_output(
                    result,
                    parked=prepared.checkpointed_approvals(),
                    history_revision=message_history.revision
                    if isinstance(message_history, ModelHistory)
                    else None,
                    history_frontier=message_history.frontier
                    if isinstance(message_history, ModelHistory)
                    else None,
                    history_provenance=prepared.history_provenance,
                    live=prepared.stash.live,
                )
                if status is RunStatus.COMPLETED:
                    partial_reason = _partial_reason(result, prepared.stash.live)
                if paused is not None:
                    paused.tool_identities = dict(prepared.built.deps.tool_identities)
                finished_cleanly = True
            except asyncio.CancelledError:
                # The user pressed stop, or the socket went away mid-run. Cancelled
                # is not failed, and the tokens spent up to here were still spent.
                status = RunStatus.CANCELLED
                raise
            except BudgetExceeded as exc:
                # Not a malfunction - the platform working - and recorded as its own
                # status so an operator filtering for problems does not wade through
                # it. Raised on rather than swallowed because somebody is sitting
                # there waiting, and they are owed the reason the answer stopped.
                status = RunStatus.BUDGET_EXCEEDED
                error = str(exc)
                budget_scope = exc.scope
                budget = exc
                logger.info("Chat run %s stopped by budget: %s", prepared.run.id, exc)
                raise
            except GuardrailBlocked as exc:
                # A refusal, not a malfunction - its own status for the same reason
                # `BUDGET_EXCEEDED` is. The message names the edge and the refusal, not
                # the content that tripped it, so it is safe to store and to surface.
                # Raised on so the visitor is told the guard's plain reason.
                status = RunStatus.GUARDRAIL_BLOCKED
                error = str(exc)
                logger.info("Chat run %s blocked by a %s guardrail", prepared.run.id, exc.edge)
                raise
            except ToolLoopStopped as exc:
                # Raised on, like a guardrail block: the person is owed the reason
                # the answer stopped, and it names tools, never what they returned.
                status = RunStatus.LOOP_STOPPED
                error = str(exc)
                logger.info("Chat run %s stopped for looping: %s", prepared.run.id, exc)
                raise
            except Exception as exc:
                error = run_failure_summary(exc)
                logger.exception("Chat run %s failed", prepared.run.id)
                raise
            finally:
                # Neither the terminal write nor its commit may replace the exception
                # that ended the run. A `stop` cancels the turn, and `finish` or the
                # commit raising here - a serialization failure, a constraint the
                # delegation savepoints did not catch, a connection dropped mid-turn -
                # would otherwise surface as a failed turn instead of a cancelled one
                # (#235). If the run ended cleanly there is nothing else wrong, so a
                # persistence failure does surface. Committed here rather than left to
                # the session context: that exit rolls back on any exception and is
                # skipped entirely by a cancellation, so a run that failed, was stopped
                # or ran out of budget would otherwise vanish from history.
                try:
                    await self.runner.finish(
                        prepared,
                        status=status,
                        error=error,
                        paused_state=paused,
                        budget_scope=budget_scope,
                        budget=budget,
                        partial_reason=partial_reason,
                    )
                    if prepared.run.status == RunStatus.FAILED.value:
                        status = RunStatus.FAILED
                        paused = None
                    # Every later turn replays the briefing after the prompt, and the
                    # input edge screens only the newest one - left on the row, a file
                    # the edge refused reaches the model a follow-up later (#2578).
                    if briefed is not None and status is RunStatus.GUARDRAIL_BLOCKED:
                        await conversation_repo.set_attachment_context(
                            self.db, message_id=briefed[0], conversation_id=briefed[1], context=None
                        )
                    await self.runner.keep_plan(prepared, status=status)
                    await self.db.commit()
                    await change_feed.publish_run(prepared.run, "updated")
                except Exception:
                    if finished_cleanly:
                        raise
                    logger.exception(
                        "Could not persist the terminal state of run %s", prepared.run.id
                    )

        if finished_cleanly and prepared.run.status == RunStatus.FAILED.value:
            raise RunFailedError(message=prepared.run.error or "The run could not be saved")

        return ChatTurn(
            output=output,
            model_label=prepared.built.model_label,
            agent_id=prepared.agent.id,
            agent_version_id=prepared.run.agent_version_id,
            run_id=prepared.run.id,
            parked=tuple(
                entry
                for entry in prepared.approvals.requested
                if str(entry.approval_id) in prepared.approvals.parked
            ),
            questions=tuple(paused.questions) if paused is not None else (),
            mcp_origins=prepared.mcp_origins,
            draft_tools=draft_tool_names(prepared.spec),
            usage=await self._usage(ctx, prepared),
            history_snapshot=history_snapshot,
            history_provenance=prepared.history_provenance,
            history_revision=message_history.revision
            if isinstance(message_history, ModelHistory)
            else None,
            history_frontier=message_history.frontier
            if isinstance(message_history, ModelHistory)
            else None,
            overhead_tokens=prepared.built.context.overhead,
        )

    async def _usage(self, ctx: AuthContext, prepared: PreparedRun) -> UsageReport | None:
        """What this turn cost, for the chat to show.

        Always includes the workspace: a person watching an agent work is exactly
        who wants to know the scratch space is nearly full, and unlike a channel
        there is no noise argument against saying so - the client decides whether
        to draw it.

        Never raises. The answer has already been produced and committed; losing
        it to a failed accounting read would be the worst possible trade.
        """
        try:
            return await self.usage.for_run(
                ctx,
                prepared.run,
                period_spend_usd=await self.runner.monthly_spend(ctx),
                budget_usd=await self._budget(ctx),
                # The agent's own cap as well: it is the one whoever is looking at
                # this agent can actually raise, and reporting only the
                # organization's tells an author nothing they can act on.
                agent_spend_usd=await self.runner.monthly_spend(ctx, agent_id=prepared.agent.id),
                agent_budget_usd=(
                    None
                    if prepared.spec.budget is None
                    else self._as_decimal(prepared.spec.budget.monthly_usd)
                ),
                include_sandbox=True,
                # Read off the run's own gauge rather than recomputed: the
                # compaction capability's estimator has already counted these
                # tokens for its own trigger, against the window the profile
                # recorded. A second count here would be a second answer.
                context=context_fill(prepared.built.context),
            )
        except Exception:
            logger.warning("chat_usage_report_failed", extra={"run_id": str(prepared.run.id)})
            return None

    @staticmethod
    def _as_decimal(value: float | None) -> Decimal | None:
        return None if value is None else Decimal(str(value))

    async def mentions(
        self,
        *,
        user: User,
        organization_id: UUID,
        agent_id: UUID,
        refs: Sequence[MentionRef],
        draft: bool = False,
    ) -> ResolvedMentions:
        """A turn's `@`-mentions, checked as the person typing - see `MentionService.resolve`."""
        ctx = await self._context(user, organization_id)
        return await MentionService(self.db).resolve(ctx, agent_id, refs, draft=draft)

    async def _budget(self, ctx: AuthContext) -> Decimal | None:
        organization = await self.db.get(Organization, ctx.organization_id)
        return None if organization is None else organization.monthly_budget_usd

    async def _context(self, user: User, organization_id: UUID) -> AuthContext:
        """The connected user's standing in the organization they are chatting in.

        Read from the membership row for the same reason the Slack router reads
        it: a run takes a subject, and the subject is the person who typed -
        never the organization and never nobody. A socket that outlives the
        membership stops being able to run agents at that moment.
        """
        ctx = await PrincipalService(self.db).for_socket_member(
            organization_id=organization_id, user=user
        )
        if ctx is None:
            raise AuthorizationError(
                message=_NOT_A_MEMBER, details={"org_id": str(organization_id)}
            )
        return ctx
