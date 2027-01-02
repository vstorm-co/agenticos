"""Schemas for run history, approvals and the cost dashboard."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import AliasPath, Field, model_validator

from app.agents.failures import still_waiting_reason
from app.db.models.agent_run import PartialReason, PlatformWorkKind
from app.schemas.base import BaseSchema
from app.schemas.conversation import MessageRead
from app.schemas.eval_run import EvalCaseLinkRead
from app.schemas.run_outcome import RunOutcomeRead


class VoiceChainRead(BaseSchema):
    """One call as Activity shows it: every connection of it, summed (#54)."""

    connections: int = Field(
        description="How many connections the call took: 1, plus one per reconnect"
    )
    seconds: int
    cost_usd: Decimal


class RunOriginRead(BaseSchema):
    """Which platform agent a run was, and where its work is read."""

    kind: Literal[
        "grader", "improve", "knowledge_gaps", "test_questions", "key_drafts", "key_coverage"
    ] = Field(
        description=(
            "The judge grading eval cases, the assistant proposing changes, the "
            "knowledge-gap classifier or drafter, the case generator, the key extractor, "
            "or the source coverage agent"
        )
    )
    agent_name: str = Field(description="The platform agent's own name")
    agent_id: UUID | None = Field(
        default=None, description="The agent an assistant request was about"
    )
    improvement_id: UUID | None = Field(default=None, description="The Improve session it was in")
    topic_id: UUID | None = Field(default=None, description="The knowledge-gap topic it drafted")
    knowledge_base_id: UUID | None = Field(
        default=None, description="The knowledge base whose gaps it read or drafted"
    )
    dataset_id: UUID | None = Field(
        default=None,
        description="The dataset it wrote cases, drafted keys or judged key coverage for",
    )


class RunSkillUseRead(BaseSchema):
    """A skill a run opened or read, at the version it was served."""

    skill_id: UUID
    name: str
    version: int | None = Field(
        default=None, description="The version's number on its line; null where none is known"
    )
    fork: str | None = Field(default=None, description="The fork that version is on; null on main")
    loaded: bool = Field(description="The run opened it, rather than only reading one of its files")


class AgentRunRead(BaseSchema):
    """One execution, as run history lists it."""

    id: UUID
    routine_activation_id: UUID | None = Field(
        default=None,
        validation_alias=AliasPath("routine_policy", "activation_id"),
        description="Specific trigger fire that created this run; null for legacy and non-trigger runs.",
    )
    agent_id: UUID
    agent_version_id: UUID | None = None
    user_id: UUID | None = None
    trigger_id: UUID | None = Field(
        default=None, description="The routine (schedule or event trigger) that fired this run"
    )
    initiated_by_publisher_fallback: bool | None = Field(
        default=None,
        description="True when user_id is the publisher's authority, not the person who asked; null if unavailable",
    )
    asked_in_chat: ChatAskerRead | None = Field(
        default=None,
        description=(
            "The unverified channel account that asked, when the run used publisher "
            "authority or ran as its agent"
        ),
    )
    surface: str
    surface_name: str = Field(
        description=(
            "What the console calls the run where it shows its surface: the surface itself, "
            "or on `proactive` what the run was. `watch_check` is a look through somebody's "
            "watch, `channel_reply` the agent's own message in a channel it watches, and "
            "`platform_work` what the platform did on its own to look after people"
        )
    )
    found_nothing: bool = Field(
        description=(
            "Whether this was a watch's check that read its source, answered in full and had "
            "nothing for anybody. Such a check counts as platform work. False on every other "
            "run, and on a check from before this was recorded"
        )
    )
    system_role: str | None = Field(
        default=None,
        description=(
            "The platform role that did this run when no agent's instructions ran - "
            "`daily_briefing` or `memory_maintenance` (#2575). The run is recorded under the "
            "starter agent so it has a row, a cost and a trace; this says whose work it was"
        ),
    )
    is_test: bool = Field(
        default=False,
        description=(
            "Started from the Builder's test panel, or by trying a workflow step on its cases"
        ),
    )
    status: str
    model_label: str | None = None
    provider: str | None = Field(
        default=None,
        description=(
            "The vendor this run's model actually ran at, as the provider "
            "catalog spells it - what run history keys a brand mark on. Null "
            "for runs recorded before it was tracked. `model_label` names the "
            "profile; this names the vendor, which a repointed profile can "
            "change under the same label"
        ),
    )
    input_tokens: int = Field(
        description=(
            "Prompt tokens, cache reads and writes included - Pydantic AI's convention. "
            "The two cache fields say how many of them were priced at the cache rates"
        )
    )
    output_tokens: int
    cache_read_tokens: int = Field(
        default=0,
        description=(
            "Of `input_tokens`, those served from the provider's cache, priced at a "
            "fraction of the input rate. With `cache_write_tokens`, what reconciles a "
            "run with the provider's console. Like `cost_usd`, a parent's figure "
            "includes its delegations' requests; their own rows divide the same tokens "
            "by agent"
        ),
    )
    cache_write_tokens: int = Field(
        default=0,
        description="Of `input_tokens`, those written to the provider's cache, priced above it",
    )
    cost_usd: Decimal
    cost_is_partial: bool = Field(
        description="True when a model in this run had no price - the cost is a floor"
    )
    partial_reason: PartialReason | None = Field(
        default=None,
        description=(
            "Set on a completed run whose answer is only part of what was asked: "
            "`request_limit` or `tool_calls_limit` when it wrapped up at a limit, "
            "`goal_unmet` when its goal was not reached, `unverified` when a required "
            "check did not run. When several apply, the first listed wins. Null when "
            "the answer is whole, and always null on a run that did not complete"
        ),
    )
    tool_args_repaired: int = Field(
        default=0,
        description=(
            "Tool calls whose arguments arrived as malformed JSON - a trailing comma, "
            "single quotes, an object cut short - and were repaired before validation "
            "rather than retried. Each one is a model request saved; a model that "
            "needs many is one to reconsider"
        ),
    )
    logfire_trace_id: str | None = Field(
        default=None,
        description=(
            "The trace this run executed inside, as Logfire spells it. Useful to "
            "anybody with Logfire access on its own; `logfire_url` is the link, "
            "when there is somewhere to link to. Null when nothing was tracing - "
            "a deployment with no `LOGFIRE_TOKEN`"
        ),
    )
    logfire_url: str | None = Field(
        default=None,
        description=(
            "Link to this run's Logfire project, on the single-run read only. Null "
            "when the project or trace ID is unknown."
        ),
    )
    prev_run_id: UUID | None = Field(
        default=None,
        description=(
            "The run before this one in its own conversation, by start time - "
            "how a run detail walks to its neighbours. Steps over what the platform "
            "does on its own, unless that waits for a person's decision. Sent on "
            "the single-run read only, like `logfire_url`; null at the history's "
            "edge, and on a run that never started or ran with no conversation"
        ),
    )
    next_run_id: UUID | None = Field(
        default=None,
        description="The run after this one in its own conversation. See `prev_run_id`",
    )
    preview: str | None = Field(
        default=None,
        description=(
            "What the run was asked, as one line: its first user turn, or the eval "
            "case's question for a run that answered or graded one. A watch's check "
            "says what it looks for, to a reader who may view its agent's "
            "configuration. Sent on the listing; null for any other run that kept no "
            "conversation"
        ),
    )
    eval_case: EvalCaseLinkRead | None = Field(
        default=None,
        description=(
            "The eval run and case this run answered - or graded, on the judge's "
            "single-run read - when the caller may see the dataset; such a run keeps "
            "no conversation, and its answer and grade are read on the eval run"
        ),
    )
    skills_used: list[RunSkillUseRead] = Field(
        default_factory=list,
        description=(
            "The skills the run opened or read, among those the caller may see. Sent on "
            "the single-run read only"
        ),
    )
    outcomes: list[RunOutcomeRead] = Field(
        default_factory=list,
        description=(
            "What came of the run, as reported after it ended, the latest observed first. "
            "Sent on the single-run read only"
        ),
    )
    origin: RunOriginRead | None = Field(
        default=None,
        description=(
            "For a platform agent's run - the judge, the assistant, the knowledge-gap "
            "and case helpers - which one and what it worked on. Null for the "
            "organization's own agents"
        ),
    )
    continues_in_chat: bool = Field(
        default=False,
        description=(
            "Whether the run is parked on a chat platform with its chat recorded and "
            "the caller is a person, so that its continuation is posted to that chat "
            "and a client should not resume it itself. Never true for an API key"
        ),
    )
    error: str | None = Field(
        default=None, description="Why the run failed or ended early. Null for a run still waiting"
    )
    waiting_reason: str | None = Field(
        default=None,
        description=(
            "Why a run waiting for approval did not continue once its calls were decided, "
            "as a code: `ask_all_owner_lost_configuration`. A plain string, so a value "
            "added later never breaks an older reader"
        ),
    )
    undelivered_reason: str | None = Field(
        default=None,
        description=(
            "Why the run's answer did not reach the person, when it did not: "
            "`window_no_template` (a WhatsApp customer's 24-hour window had closed and the "
            "bot has no late-answer template) or `window_template_failed` (the template "
            "could not be sent). A plain string, so a value added later never breaks an "
            "older reader. Null once delivered, and for every run delivered at once"
        ),
    )
    conversation_id: UUID | None = Field(
        default=None,
        description=(
            "The thread the run ran inside, or null when nothing conversational "
            "started it - an API call, a resumed run. What the run table's "
            "open-chat link names; without it on the wire the frontend once "
            "built /chat?id=undefined from the absence"
        ),
    )
    down_rated: bool = Field(
        default=False,
        description=(
            "Whether an assistant answer this run produced was rated down by "
            "anybody - the 👎 run history draws on the row, and the same fact "
            "the `rated=down` filter selects on. A rating hangs off a message "
            "and a message names its run, so a run older than that stamping "
            "reads false. Set by the run reads; false on any other surface, "
            "which does not compute it."
        ),
    )
    modality: Literal["text", "voice"] = Field(
        default="text", description="`voice` for a call, `text` for everything typed (#54)"
    )
    voice_chain: VoiceChainRead | None = Field(
        default=None,
        description=(
            "For a voice run on the run list: every connection of the call, summed. "
            "Null for text runs and on other reads"
        ),
    )
    started_at: datetime | None = None
    ended_at: datetime | None = None
    parent_run_id: UUID | None = Field(
        default=None,
        description=(
            "The run this one was delegated from, or null for a run somebody "
            "started. Sent because otherwise nothing outside the database can "
            "tell a delegated run from a top-level one, and the two must not be "
            "read the same way: a parent's cost already contains its children's, "
            "so a surface that sums a page of rows double-counts every delegation."
        ),
    )
    subagent_task_id: str | None = Field(
        default=None,
        description=(
            "Which delegation produced this run, matching the task id the "
            "streamed `subagent_*` frames carry - so a delegation panel in a "
            "chat and a row in run history can be shown to be the same thing. "
            "Null whenever `parent_run_id` is, because a handle with no "
            "delegation left to reach is worse than no handle."
        ),
    )

    @model_validator(mode="after")
    def _a_waiting_reason_is_not_a_failure(self) -> AgentRunRead:
        """Move the code a parked run keeps in `agent_runs.error` out of `error`."""
        reason = still_waiting_reason(self.status, self.error)
        if reason is not None:
            self.waiting_reason = reason
            self.error = None
        return self

    @model_validator(mode="after")
    def _no_delegation_handle_without_a_delegation(self) -> AgentRunRead:
        """Withhold the task id of a delegation that no longer has a parent.

        `agent_runs.parent_run_id` is `ON DELETE SET NULL`, which is the right
        arithmetic - deleting the parent removes the row that contained this
        cost, so the orphan *should* start counting toward the organization's
        bill - but the database nulls one column and leaves the other, so the
        row becomes a top-level run still carrying a delegation handle. The
        transcript that handle named went with the parent.

        Dropped here rather than in the database, and rather than in each
        reader. A trigger would be the only way to null the second column: the
        parent is usually deleted by a cascade from its agent, with no
        application code in the transaction to do it - and a trigger on every
        insert into the hottest table in the schema is a permanent cost for a
        case that happens when somebody deletes an agent. Every surface reads
        this schema, so nulling it once here is the same guarantee for a tenth
        of the weight. The stored value stays wrong and unread.
        """
        if self.parent_run_id is None:
            self.subagent_task_id = None
        return self


class RunsLeftOutRead(BaseSchema):
    """How many runs a list does not show, and what they cost."""

    run_count: int
    cost_usd: Decimal
    partial_run_count: int = Field(
        description=(
            "How many of those runs could not be fully priced. Above zero, `cost_usd` is a floor"
        )
    )


class AgentRunList(BaseSchema):
    items: list[AgentRunRead]
    total: int
    background_left_out: RunsLeftOutRead | None = Field(
        default=None,
        description=(
            "What `include_background=false` leaves out under the same filters. "
            "Null when the list was not asked to leave it out"
        ),
    )


class RunTranscriptMessage(MessageRead):
    """A transcript turn, carrying the ratings people left on it.

    The base is the same row `GET /conversations/{id}/messages` returns; the run
    detail view needs three things more, so the answers people rated down and the
    words they left can be read where the dashboard's quality number is explained.
    All three default to their empty answer, so a turn nobody rated serializes
    exactly as a plain message does - the fields are additive, and a client that
    ignores them sees the message it always did.

    Attributes:
        user_rating: The reading caller's own thumb on this turn - `1`, `-1`, or
            null. Usually null: a transcript is read by whoever holds `runs:view`,
            not by whoever the run ran as.
        rating_count: How the organization rated it, `{"likes": n, "dislikes": n}`,
            or null when nobody has. The same shape the rating repository counts in.
        rating_comment: The most recent down rating's comment, or null. An up
            rating's note is not it - the panel shows what people said was wrong.
        sender: The member who asked. A reader without `members:view` gets it on
            their own questions only, and null on everybody else's.
        asked_in_chat: The unverified channel account that asked, as the run list
            names it. Null when a member asked.
        asked_by_visitor: Whether somebody who is not signed in asked, on a surface
            that ran as its publisher and knows no account for them.
    """

    user_rating: int | None = None
    rating_count: dict[str, int] | None = None
    rating_comment: str | None = None
    asked_in_chat: ChatAskerRead | None = None
    asked_by_visitor: bool = False


class RunTranscript(BaseSchema):
    """One run's turns, in the order they happened, as the run detail view reads them.

    The messages are the same rows `GET /conversations/{id}/messages` returns -
    under `scope=run` narrowed to the one run by `messages.run_id`, under
    `scope=conversation` the whole thread, turns nobody's run wrote included -
    and reached under a different authorization: reading a run is the
    organization's right, not its owner's, so a colleague holding `runs:view`
    reads a run somebody else started - which the conversation route
    deliberately refuses.

    Attributes:
        run_id: The run that was asked about. Under `scope=conversation` the
            items are the whole thread, so this is the anchor of the read rather
            than the author of every turn - each item carries its own `run_id`,
            null for a turn no run wrote.
        conversation_id: The thread the run ran inside, or `None` when it ran
            with no conversation - an API call that passed no `conversation_id`.
            A null here is the answer "this run has no transcript", which a client
            must tell apart from an empty `items` for a run that *had* a thread and
            simply produced nothing: the runner never writes a turn for a run with
            no conversation, so an empty list under a null id is a certainty rather
            than a coincidence, and reads as "there is nothing to show" rather than
            "it did nothing".
        items: The run's messages, oldest first.
        total: How many turns the run produced, so a paged read still knows the
            size of what it is paging through.
    """

    run_id: UUID
    conversation_id: UUID | None = Field(
        default=None,
        description=(
            "The conversation this run ran inside, or null when it ran with none - "
            "which is how a client says 'this run has no transcript' rather than "
            "drawing an empty list that reads as 'it did nothing'."
        ),
    )
    items: list[RunTranscriptMessage]
    total: int


class ChatAskerRead(BaseSchema):
    """The chat account that asked, for a run that ran as the binding's publisher.

    Unverified: the name is what the account's owner typed on the platform.
    """

    platform: str
    name: str = Field(
        description="The display name, else the handle with an `@`, else the platform's user id"
    )
    bot_name: str | None = Field(
        default=None,
        description="The bot the chat reached the agent through; null once its binding is gone",
    )
    handle: str | None = Field(
        default=None,
        description="The account's handle, or a WhatsApp customer's masked number",
    )


class ApprovalRead(BaseSchema):
    """A parked tool call awaiting a decision."""

    id: UUID
    run_id: UUID
    agent_id: UUID
    agent_name: str | None = Field(
        default=None,
        description=(
            "Whose run this is, as something readable. A UUID names nothing to an "
            "approver, and a queue of tool ids with no agent beside them is one "
            "people approve blind. Absent on the row a decision returns, which "
            "carries the approval itself rather than the queue's projection of it"
        ),
    )
    mcp_app_tool_call_id: UUID | None = Field(
        default=None,
        description="Stored MCP Apps call this approval releases; its source run must not be resumed.",
    )
    mcp_app_requester_id: UUID | None = Field(
        default=None, description="The member who requested this exact page action."
    )
    mcp_app_consumed_at: datetime | None = Field(
        default=None,
        description="When this one-use page approval was claimed before dispatch; a missing answer never authorizes replay.",
    )
    tool_id: str
    tool_args: dict[str, Any]
    capability_tool_id: str | None = Field(
        default=None,
        description=(
            "The stable id the capability declares the tool under. `tool_id` is the "
            "name the model called, which a binding may have renamed; a client that "
            "words the call by tool looks it up by this. Null for a tool no "
            "capability owns, such as an MCP server's"
        ),
    )
    context: dict[str, str] | None = Field(
        default=None,
        description=(
            "The ids in `tool_args` as names the run's person may see, e.g. "
            '`{"view": "Closed tickets", "table": "Support"}`, for a sentence above '
            "the arguments. Null when the tool has no describer or describing it "
            "failed; the arguments are what runs either way"
        ),
    )
    triggered_by_user_id: UUID | None = Field(
        default=None,
        description=(
            "Who initiated the action: the run's user for a model call, or the "
            "stored requester for an MCP Apps action. Null when no member "
            "initiated it or that member has since been deleted"
        ),
    )
    triggered_by_email: str | None = Field(
        default=None, description="That person, for a queue somebody has to read"
    )
    asked_in_chat: ChatAskerRead | None = Field(
        default=None,
        description=(
            "The chat account that asked, when the run is a chat message from an "
            "unlinked person and so ran as the binding's publisher or as the agent "
            "itself. Then `triggered_by_user_id` and `triggered_by_email` are null: no "
            "member triggered it. The account is unverified"
        ),
    )
    decided_by_email: str | None = Field(
        default=None,
        description=(
            "Who decided, for the record view. The decided list is an "
            "accountability trail and a bare UUID is not one"
        ),
    )
    account: str | None = Field(
        default=None,
        description=(
            "Which account of an MCP service the call acts as, where its binding "
            "names one - the mailbox a Send mail would send from"
        ),
    )
    subagent_name: str | None = Field(
        default=None,
        description=(
            "Which delegate is asking, when the call came from inside a delegation. "
            "Null means the agent whose run this is asked directly - `agent_id` "
            "answers whose run, never who is acting. A queue that shows a tool name "
            "with no actor is a queue people approve blind"
        ),
    )
    subagent_agent_id: UUID | None = Field(
        default=None,
        description=(
            "That delegate's own agent, for a link to it. Null for an inline "
            "specialist, which is defined inside its parent's spec and has no agent "
            "of its own"
        ),
    )
    status: str
    decided_by_user_id: UUID | None = None
    decided_at: datetime | None = None
    decided_via: str = Field(
        default="click",
        description=(
            "How it was decided, which is not the same question as what was "
            "decided. `click` is somebody reading the arguments and pressing a "
            "button; `standing` is a conversation that had waived approvals in "
            "advance, by the account `decided_by_user_id` names; `plan` is that "
            "person's click on a plan listing this exact call; `reviewer` is the "
            "agent's approval reviewer, a second model, named by "
            "`decided_by_reviewer`, with no person deciding. All are `approved`, "
            "and the record is only a record if it says which. `judge` is the "
            "agent's tool-call judge, a second model named by `decided_by_judge`, "
            "refusing the call before anybody was asked; it is always `rejected`"
        ),
    )
    decided_by_judge: str | None = Field(
        default=None,
        description="The tool-call judge that refused the call, when `decided_via` is `judge`.",
    )
    decided_by_reviewer: str | None = Field(
        default=None,
        description="The approval reviewer that approved the call, when `decided_via` is `reviewer`.",
    )
    plan_approval_id: UUID | None = Field(
        default=None,
        description="The plan approval this call ran under, when `decided_via` is `plan`.",
    )
    note: str | None = None
    created_at: datetime | None = None
    continues_in_chat: bool = Field(
        default=False,
        description=(
            "Whether the run is parked on a chat platform with its chat recorded and "
            "the caller is a person, so that its continuation is posted to that chat "
            "and a client should not resume it itself. Never true for an API key"
        ),
    )
    content_hidden: bool = Field(
        default=False,
        description=(
            "Whether what the call quotes from its run - the fact `share_memory` would "
            "share, say - was left out of `tool_args` and `context`, because the caller "
            "may not see that run. The audience and the tool still show"
        ),
    )
    always_asks: bool = Field(
        default=False,
        description=(
            "Whether only a person's answer to this call could let it run - `share_memory`, "
            "or a correction of a shared fact. With `content_hidden`, the caller may "
            "reject the call but not approve it"
        ),
    )
    platform_call: bool = Field(
        default=False,
        description=(
            "Whether the call is one of the platform's own tools, as the platform binding "
            "marked it when it parked - never read from its name"
        ),
    )
    may_approve: bool = Field(
        default=False,
        description=(
            "Whether an approval from the caller would be accepted. False for a call "
            "whose content is hidden from them, and for a platform call that always "
            "asks on somebody else's run: only that run's person may approve it, and "
            "the caller may still reject it"
        ),
    )
    approvable_by: Literal["approvers", "person", "person_or_approvers"] | None = Field(
        default=None,
        description=(
            "Who may approve the call: holders of `approvals:decide`, only the person "
            "the run acts for, or either. Null on the row a decision returns"
        ),
    )
    expires_at: datetime | None = Field(
        default=None,
        description=(
            "When the call is refused if nobody has decided it; its run then ends. Null "
            "for a decided call and for one a voice call is asking, which ends with the call"
        ),
    )


class ApprovalList(BaseSchema):
    items: list[ApprovalRead]
    total: int


class ApprovalDecision(BaseSchema):
    remember_scope: Literal["conversation", "agent"] | None = None
    approved: bool
    note: str | None = Field(default=None, max_length=500)


class CostByAgent(BaseSchema):
    """One agent's line on the Spend tab.

    Three cost figures with three different names, which is the rule this page
    follows throughout: a number needing a different denominator needs a
    different word, never the same word with different arithmetic.
    """

    agent_id: UUID
    agent_slug: str = Field(
        default="",
        description=(
            "The handle, which is what the generated face beside this row is drawn "
            "from - so the spend table draws the same picture every other surface "
            "does. Empty where the breakdown names no agent."
        ),
    )
    agent_name: str | None = Field(
        default=None,
        description=(
            "The agent's name. Absent from the usage email's breakdown, which "
            "groups by agent *and model* and carries `model_label` instead"
        ),
    )
    agent_has_avatar: bool = Field(
        default=False,
        description="Whether `GET /agents/{id}/avatar` answers with a picture of the agent's own",
    )
    agent_avatar_color: int | None = Field(
        default=None,
        description="The colour slot, 1-10, chosen for the generated face. Null is automatic",
    )
    model_label: str | None = Field(
        default=None,
        description=(
            "The model, on the email's per-model rows only. Null on the Spend "
            "tab, which is one row per agent - listing a model label where a "
            "reader expects an agent is what this row's `agent_name` fixed"
        ),
    )
    cost_usd: Decimal = Field(
        description=(
            "What this agent's runs in the window cost, platform work included. "
            "Top-level runs only, so the rows add up to the bill"
        )
    )
    run_count: int
    partial_run_count: int = Field(
        default=0,
        description=(
            "How many of those runs could not be fully priced - some model in "
            "the run had no price, its delegates' included, because a tree "
            "shares one ledger. The cost is a floor by exactly that many runs, "
            "and '3 of 40 runs could not be priced' is the difference between a "
            "figure a reader can act on and one they have to take on trust. It "
            "can exceed `run_count`: an unpriced tree that straddles the start "
            "of the window counts on the agent its delegate ran as, whose "
            "top-level runs the delegation is not among, because the parent's "
            "row is outside the window (agenticos#620)"
        ),
    )
    background_usd: Decimal = Field(
        description=(
            "The part of `cost_usd` that was platform work: what the platform did "
            "on its own for people, such as preparing nightly suggestions or "
            "proposing follow-up questions, and a watch's checks that found nothing. It is "
            "inside `cost_usd`, never on top of it"
        )
    )
    background_run_count: int = Field(description="The part of `run_count` that was platform work")
    background_partial_run_count: int = Field(
        description="The part of `partial_run_count` that was platform work"
    )
    month_to_date_usd: Decimal | None = Field(
        default=None,
        description=(
            "This agent's own calendar month, delegated runs and platform work "
            "**included** - that is the spend its cap is a cap on, and a "
            "delegate's rows are the only record of what it itself did. It does "
            "not sum to the organization's month and must not be drawn as if it did. "
            "Null when the answer is about one group"
        ),
    )
    monthly_cap_usd: Decimal | None = Field(
        default=None,
        description=(
            "The cap in the published spec, or null for an agent that sets "
            "none and when the answer is about one group, whose part of the "
            "month it does not hold. Always the calendar month, whatever window the tab is "
            "showing: a rolling seven days measured against a monthly ceiling "
            "reads as 20% used on the day the cap was actually reached"
        ),
    )


class CostByProvider(BaseSchema):
    """One model provider's share of the bill.

    `provider` is null for runs recorded before this was tracked. Rendered as
    "not recorded" rather than folded into another provider, because a total
    that quietly attributes spend to the wrong vendor is worse than one that
    admits a gap.
    """

    provider: str | None
    cost_usd: Decimal
    run_count: int


class CostByKey(BaseSchema):
    """One stored key's share of the bill.

    `label` is null when the key has since been deleted. The spend still
    happened, so the row stays.
    """

    secret_id: UUID | None
    label: str | None
    cost_usd: Decimal
    run_count: int


class CostByPlatformWork(BaseSchema):
    """One kind of platform work's share of the bill."""

    kind: PlatformWorkKind = Field(
        description=(
            "What the platform did. `watch_check` is a watch's checks that found nothing, "
            "and `other` the runs that no job put its name on"
        )
    )
    cost_usd: Decimal
    run_count: int
    partial_run_count: int = Field(
        description="How many of those runs had no full price, which makes the cost a floor"
    )


class CacheByAgentModel(BaseSchema):
    """Prompt-cache collapses for one agent on one model over the window (#2109).

    A *bust* is a cached prefix that moved while the provider should still have
    held it - tools reordered, a timestamp in the instructions; an *expiry* is one
    whose retention had passed. `missed_tokens` is the cached prefix that was not
    read back - a measure of the miss, not of tokens billed again, since a
    compaction can also shrink the prompt the cache held. Only pairs with at
    least one of either are listed.
    """

    agent_id: UUID
    agent_slug: str
    agent_name: str
    model_label: str | None
    busts: int
    expiries: int
    missed_tokens: int = Field(
        description="Tokens earlier requests had cached that these requests did not read back"
    )
    run_count: int = Field(description="Runs with at least one bust or expiry")
    agent_has_avatar: bool = Field(
        default=False,
        description="Whether `GET /agents/{id}/avatar` answers with a picture of the agent's own",
    )
    agent_avatar_color: int | None = Field(
        default=None,
        description="The colour slot, 1-10, chosen for the generated face. Null is automatic",
    )


class CostByDay(BaseSchema):
    """One day's spend, for the bars over the window."""

    day: date
    cost_usd: Decimal
    run_count: int


class CostSummary(BaseSchema):
    """What the cost dashboard renders."""

    period_days: int | None = Field(
        default=None,
        description=(
            "The rolling window, when one was asked for that way. Null for an "
            "explicit `from`/`to` range, which is not a number of days"
        ),
    )
    from_date: datetime | None = Field(
        default=None, description="Start of the window these figures cover"
    )
    to_date: datetime | None = Field(default=None, description="End of it, or null for 'up to now'")
    window_cost_usd: Decimal = Field(
        description="Organization spend in the selected window, including ingestion, direct workflow charges and retained costs from deleted runs. "
        "With `group_id`, what the runs of that group's people cost, which is what `by_agent` adds up to."
    )
    window_retained_usd: Decimal = Field(
        description="Part of window_cost_usd retained by month after run deletion. "
        "A partial month includes all retained charges for that month and can overstate the total."
    )
    month_to_date_usd: Decimal | None = Field(
        description="The organization's calendar month, whatever the window. Null with `group_id`"
    )
    partial_run_count: int = Field(
        default=0,
        description=(
            "Top-level runs in the window whose cost is a floor because some "
            "model in the run had no price - the run's own or any it delegated "
            "to, which share one spend ledger. How much of everything below is "
            "a fact: an unpriced delegate is in its parent's ledger too, so a "
            "floor under `by_provider` or `by_key` is marked here even though "
            "neither is measured here. It counts *trees* rather than the rows "
            "those two sum, so one parent with three unpriced delegates reads "
            "1, and it measures `by_agent`, which counts the same rows. A tree "
            "that straddles the start of the window - the delegate's row inside "
            "it, its parent's before it - is counted through the delegate's "
            "agent, once per straddling tree, because the parent row that would "
            "otherwise carry the mark is outside every window here while the "
            "delegate's own spend is inside both splits (agenticos#620)"
        ),
    )
    by_agent: list[CostByAgent]
    by_provider: list[CostByProvider]
    by_key: list[CostByKey]
    by_platform_work: list[CostByPlatformWork] = Field(
        description=(
            "What platform work was made of, the dearest first. The rows add up to "
            "`background_usd` and `background_run_count` of `by_agent`"
        )
    )
    by_day: list[CostByDay] = Field(
        default_factory=list,
        description="Spend per UTC day over the window; a day with no runs has no entry",
    )
    cache_by_agent_model: list[CacheByAgentModel] = Field(
        default_factory=list,
        description=(
            "Prompt-cache busts and expiries per agent and model over the window, most "
            "busts first; empty when every cache held"
        ),
    )


class ToolConsentRead(BaseSchema):
    """A person's revocable remembered approval, without the call's arguments."""

    agent_name: str
    id: UUID
    agent_id: UUID
    tool_id: str
    account: str | None
    remember_scope: Literal["conversation", "agent"]
