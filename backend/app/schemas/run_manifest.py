"""What a run handed its model, on the way out.

Every field defaults to its empty answer, and that is deliberate rather than
lax. The payload is stored as it was recorded, so a row written by an older
build carries whatever that build knew how to record - and a schema that
*required* a field added later would refuse to validate exactly the old runs
somebody is looking back at, which in FastAPI is a 500 on the whole response
rather than a gap in one panel.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.schemas.base import BaseSchema


class ManifestTool(BaseSchema):
    """One tool as the provider was told about it.

    Attributes:
        name: What the model calls it, after any per-agent renaming.
        description: The sentence the model decides on. Nowhere else readable,
            and the usual explanation for a tool an agent never calls.
        parameters_json_schema: The argument schema, verbatim.
        kind: `function`, or `output` for the tool carrying a structured answer.
    """

    name: str
    description: str | None = None
    parameters_json_schema: dict[str, Any] = Field(default_factory=dict)
    kind: str = "function"
    visibility: Literal["visible", "deferred", "withheld", "via_history"] | None = Field(
        default=None,
        description="Provider-resolved state on the last request; null on older recordings",
    )


class ManifestToolCounts(BaseSchema):
    """Provider-resolved visibility counts for one request, including native and output tools."""

    visible: int = Field(ge=0)
    deferred: int = Field(ge=0)
    withheld: int = Field(ge=0)
    via_history: int = Field(ge=0)


class ManifestToolSearch(BaseSchema):
    """The discovery policy captured when the agent was built."""

    strategy: str
    max_results: int
    defer_capabilities: bool
    defer_mcp_servers: bool
    exclude_capabilities: list[str] = Field(default_factory=list)
    exclude_mcp_servers: list[str] = Field(default_factory=list)
    exclude_tools: list[str] = Field(default_factory=list)


class ManifestAttempt(BaseSchema):
    """An earlier attempt at a request that a fallback or a retry moved on from.

    Attributes:
        error: The exception class, where the attempt raised. Never its message,
            for the reason `ManifestRequest.failed` gives.
    """

    model: str
    provider: str | None = None
    outcome: Literal["error", "rejected"]
    error: str | None = None
    duration_ms: int = 0


class ManifestRequest(BaseSchema):
    """One model request the run made, and what it cost in time.

    A run is one row with one duration, and forty seconds is either one slow
    request or nine quick ones with eight tool calls between them - opposite
    problems the run row cannot tell apart.

    Attributes:
        failed: The exception class, where the request raised. Never its message:
            a provider SDK puts the failing URL, and therefore a key, in that
            string.
    """

    index: int
    started_at: datetime | None = None
    duration_ms: int = 0
    model: str | None = None
    message_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    tool_calls: list[str] = Field(default_factory=list)
    finish_reason: str | None = None
    failed: str | None = None
    cache: Literal["bust", "expired"] | None = Field(
        default=None,
        description=(
            "`bust` when this request's cached prompt prefix collapsed while the provider "
            "should still have held it - the prefix moved; `expired` when its retention "
            "window had passed. Null when the cache held, or was not in play"
        ),
    )
    cache_missed_tokens: int = Field(
        default=0,
        description=(
            "Of the prefix earlier requests cached, how many tokens this request did not "
            "read back. A miss, not a bill: a compaction that shrank the request misses "
            "tokens it never sent again"
        ),
    )
    packed_tokens: int = Field(
        default=0,
        description=(
            "Estimated tokens, at four characters each, that tool output limits' pack "
            "action took out of this request's tool results"
        ),
    )
    tool_counts: ManifestToolCounts | None = None
    visible_tool_names: list[str] | None = Field(
        default=None, description="Visible names in provider order; null when unrecorded or trimmed"
    )
    step: int | None = Field(
        default=None, description="The run's request step this answered; null on older recordings"
    )
    attempt: int = Field(default=1, ge=1, description="Which attempt at that step, from 1")
    replaced: bool = Field(
        default=False, description="A later attempt at the same step replaced this response"
    )
    state: Literal["complete", "incomplete", "suspended", "interrupted"] | None = Field(
        default=None,
        description=(
            "`incomplete` when the stream ended before the provider's final event, "
            "`suspended` when the provider paused the turn for a continuation request, "
            "`interrupted` when it was cut off. Null for a request that raised, and "
            "on older recordings"
        ),
    )
    failed_attempts: list[ManifestAttempt] = Field(
        default_factory=list,
        description="What a fallback or a retry tried before this response, in order",
    )


class ManifestReview(BaseSchema):
    """One correction a run reviewer sent while the run went (#2106).

    Attributes:
        reviewer: The reviewer's name, as the spec gives it - what the run's model
            was told the correction came from.
        after_request: The model request the review read up to.
        steer: The correction, as the run's model received it.
    """

    reviewer: str
    after_request: int
    steer: str


class ManifestCodeCall(BaseSchema):
    """One tool call a `run_code` script made.

    Attributes:
        tool: The tool it called.
        args: Its arguments, as JSON, cut to a preview.
        status: Whether the call returned, failed or is waiting for approval - or, in
            an isolated run, was held, answered from a recording or not in it.
        reason: Why a `held` call was not run: `writes`, `external` or
            `needs_approval`.
        tool_call_id: Stable nested-call identity, absent in older manifests.
    """

    tool: str
    args: str
    status: Literal["returned", "failed", "awaiting_approval", "held", "replayed", "divergent"]
    reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    tool_call_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ManifestCodeRun(BaseSchema):
    """One script code mode ran, and the calls it made (#2107).

    Attributes:
        tool_call_id: The `run_code` call it was, in the transcript.
        code: The script, as the model wrote it.
        calls: The tool calls the script made, in the order they started - the
            first hundred.
        omitted_calls: How many more it made beyond those listed.
    """

    tool_call_id: str
    code: str
    calls: list[ManifestCodeCall] = Field(default_factory=list)
    omitted_calls: int = 0


class ManifestInstructionSource(BaseSchema):
    """A source of the run's instructions that reached the model below operator authority.

    The agent's published instructions are the operator speaking. Text a member,
    the person or a third party wrote is sent below that, so it can never outrank
    them; this names each such source and its level, and never its text.

    Attributes:
        kind: What the source is: `project`, `person`, `local_instructions`,
            `folder_instructions`, `repository_instructions`, `skills`,
            `skill_catalog`, `context_files`, `mcp_server`, `delegates`,
            `channel_context`, `account_labels`, `integration_accounts` or
            `specialist_instructions`.
        authority: The level it was sent at: `user`, followed as the user's
            request, or `none`, read as information.
        name: Which one, where a run can have several of a kind: the MCP server's
            name, or the product an integration's accounts belong to.
    """

    kind: Literal[
        "project",
        "person",
        "local_instructions",
        "folder_instructions",
        "repository_instructions",
        "skills",
        "skill_catalog",
        "context_files",
        "mcp_server",
        "delegates",
        "channel_context",
        "account_labels",
        "integration_accounts",
        "specialist_instructions",
    ]
    authority: Literal["user", "none"]
    name: str | None = None


class ManifestRelaxedKeyword(BaseSchema):
    """A keyword of the agent's answer schema this run could not enforce.

    The version was published before publishing refused schemas the answer
    validator cannot take, so the run dropped that keyword and validated the
    rest. Republishing with a supported schema enforces it again.

    Attributes:
        path: JSON Pointer to the schema node the keyword was on; empty for the root.
        keyword: The keyword that went unchecked.
        note: The same, as a sentence for the agent's author.
    """

    path: str
    keyword: str
    note: str


class RunManifestRead(BaseSchema):
    """The whole record, as `GET /runs/{run_id}/manifest` answers it.

    Attributes:
        instructions: The system prompt as composed and sent - the spec's text
            plus the platform's, a channel binding's, the bound skills' and
            whatever else the builder added. What the model was told, rather than
            what the spec says.
        system_prompts: Anything sent as a system part, which is separate from
            the instructions on the wire.
        tools: Every tool the provider was told about, in the order it was told.
        settings: Temperature and its neighbours, as sent. Provider passthrough -
            `extra_headers`, `extra_body` - is never recorded: it is where a
            credential rides.
        requests: One entry per model request, in order. The waterfall.
        messages: The last request's messages, dumped - the whole of what the
            model saw at the end of the run, retries and tool returns included,
            excluding request-only channel reference parts with personal
            transport metadata. Channel author references remain opaque.
        relaxed_output_schema: Keywords of the answer schema the run could not
            enforce, on a version published before they were refused.
        instruction_sources: The sources sent below operator authority, with
            their level and without their text.
        truncated: Whether the record was trimmed to fit its size ceiling. A
            reader must be able to tell a run that sent little from a record that
            was cut.
    """

    configuration_redacted: bool = False
    run_id: UUID
    recorded_at: datetime
    instructions: str | None = None
    system_prompts: list[str] = Field(default_factory=list)
    tools: list[ManifestTool] = Field(default_factory=list)
    tool_search: ManifestToolSearch | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    requests: list[ManifestRequest] = Field(default_factory=list)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    transcript: list[dict[str, JsonValue]] = Field(
        default_factory=list,
        description="Standalone proactive exchanges, including the final structured response",
    )
    reviews: list[ManifestReview] = Field(default_factory=list)
    code_runs: list[ManifestCodeRun] = Field(default_factory=list)
    relaxed_output_schema: list[ManifestRelaxedKeyword] = Field(default_factory=list)
    instruction_sources: list[ManifestInstructionSource] = Field(default_factory=list)
    truncated: bool = False
