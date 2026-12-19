"""What a run actually handed its model, recorded from the wire.

A run row says what an agent cost and how it ended. A transcript says what was
asked and what came back. Neither answers the question an operator asks third
and asks hardest: **what did the model actually get** - which system prompt,
which tools, described how, under which settings, and how many times was it
asked before it answered.

That is not derivable after the fact. The spec is versioned, but the prompt the
model saw is the spec's instructions plus the platform's own, plus whatever a
channel binding appended, plus the skills that were bound, plus a system
reminder that fires every N requests; and the tool schemas are assembled from
the capability registry, the MCP servers the organization connected and whatever
tool search decided to reveal. Reconstructing all of that from the stored spec is
a second implementation of the builder, and a second implementation is a thing
that disagrees.

So it is recorded rather than reconstructed. :class:`RecordingModel` wraps the
model the agent was built with - the same trick `MeteredModel` uses to book a
sub-agent's spend - and writes down each request as it passes: the instructions,
the tool definitions exactly as the provider was handed them, the settings, and
what came back. What is stored is therefore what was sent, and cannot drift from
it.

**Nothing here reads a secret, and one thing here actively drops them.**
`ModelSettings` carries `extra_headers` and `extra_body`, which is where a
provider-specific credential rides; :func:`_settings` keeps the documented
scalars and discards the rest, so the manifest cannot become the second place a
key is written down.
"""

import json
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    ModelResponse,
    SystemPromptPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models import (
    Model,
    ModelRequestContext,
    ModelRequestParameters,
    StreamedResponse,
    ToolVisibility,
)
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext

from app.agents.channel_reference import (
    recorded_channel_messages,
    rendered_only_in,
    without_channel_context,
)
from app.agents.ephemeral_media import dump_messages
from app.agents.model_context import check_model_context

# What a model setting may be, when it is written down. Everything else on
# `ModelSettings` - `extra_headers`, `extra_body` - is provider passthrough, and
# passthrough is exactly where a credential travels.
_RECORDED_SETTINGS = frozenset(
    {
        "frequency_penalty",
        "logit_bias",
        "max_tokens",
        "parallel_tool_calls",
        "presence_penalty",
        "seed",
        "service_tier",
        "stop_sequences",
        "temperature",
        "thinking",
        "timeout",
        "tool_choice",
        "top_k",
        "top_p",
    }
)


PACKED_CHARS = "agenticos_packed_chars"
"""The `ToolReturnPart.metadata` key a capability sets on a result it shortened for one request.

Its value is how many characters that request no longer carries. Metadata is not
sent to the model, so the mark costs nothing on the wire and lets the recorder
say what each request was spared without knowing who did it."""


def packed_tokens(messages: list[ModelMessage]) -> int:
    """Estimated tokens the capabilities took out of this request, at four characters each."""
    chars = sum(
        part.metadata[PACKED_CHARS]
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
        and isinstance(part.metadata, dict)
        and isinstance(part.metadata.get(PACKED_CHARS), int)
    )
    return chars // 4


@dataclass(slots=True)
class RecordedTool:
    """One tool as the provider was told about it.

    The description is the half nobody can see anywhere else and the half that
    decides behaviour: an agent that never calls a tool it has is usually an
    agent whose tool describes itself badly, and until this was recorded the only
    way to read that sentence was to run the agent again with a debugger
    attached.
    """

    name: str
    description: str | None
    parameters_json_schema: dict[str, Any]
    #: `output` for the tool that carries a structured answer, `function` otherwise.
    kind: str
    visibility: ToolVisibility | None = None


@dataclass(frozen=True, slots=True)
class RecordedAttempt:
    """An earlier attempt at a request, which a fallback or a retry moved on from."""

    model: str
    provider: str | None
    #: `error` when it raised, `rejected` when a hook refused its response.
    outcome: str
    #: The exception class, never its message, as for `RecordedRequest.failed`.
    error: str | None
    duration_ms: int


MAX_RECORDED_ATTEMPTS = 10
"""How many failed attempts one request's manifest entry keeps."""


@dataclass(slots=True)
class RecordedRequest:
    """One model request, and what it cost in time.

    A run is one row with one duration, and a run that took forty seconds is
    either one slow request or nine quick ones with eight tool calls between
    them. Those are opposite problems and the run row cannot tell them apart.
    """

    index: int
    started_at: datetime
    duration_ms: int
    model: str | None
    #: How much history the request carried - the size the run is really paying for.
    message_count: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    #: What the model asked to call next. Empty on the request that answered.
    tool_calls: list[str]
    finish_reason: str | None
    #: The exception class, where the request raised. Never its message: a
    #: provider SDK puts the failing URL, and therefore a key, in that string.
    failed: str | None = None
    #: Written to the provider's cache - priced above the input rate (#2170).
    cache_write_tokens: int = 0
    #: `bust` when this request's cached prefix collapsed while the provider
    #: should still have held it, `expired` when its retention had passed - see
    #: `app/agents/cache_watch.py` (#2109).
    cache: str | None = None
    #: Of the prefix earlier requests cached, the tokens this one did not read back.
    cache_missed_tokens: int = 0
    tool_counts: dict[ToolVisibility, int] | None = None
    visible_tool_names: list[str] | None = None
    #: Estimated tokens a capability took out of this request's tool results.
    packed_tokens: int = 0
    #: The run's request step this answered, where the agent said which.
    step: int | None = None
    attempt: int = 1
    #: A later attempt at the same step replaced this response.
    replaced: bool = False
    #: `complete`, `incomplete` (the stream ended before the provider's final
    #: event), `suspended` or `interrupted`; `None` for a request that raised.
    state: str | None = None
    #: What a fallback or a retry tried before this response, in order.
    failed_attempts: list[RecordedAttempt] = field(default_factory=list)


@dataclass
class RecordedToolSearch:
    """Discovery policy selected for this execution, without provider credentials."""

    strategy: str
    max_results: int
    defer_capabilities: bool
    defer_mcp_servers: bool
    exclude_capabilities: tuple[str, ...]
    exclude_mcp_servers: tuple[str, ...]
    exclude_tools: tuple[str, ...]


@dataclass
class RunRecorder:
    """Everything one run handed a model, gathered as it happened.

    Built per run and held on :class:`~app.agents.factory.BuiltAgent`, so the
    surface that persists a run is the surface that has it. Empty for a run that
    never reached a model - refused by a budget before its first request - which
    is a true statement about that run rather than a gap.
    """

    last_response: ModelResponse | None = field(default=None, repr=False)
    instructions: str | None = None
    system_prompts: list[str] = field(default_factory=list)
    tools: list[RecordedTool] = field(default_factory=list)
    tool_counts: dict[ToolVisibility, int] | None = None
    visible_tool_names: list[str] | None = None
    tool_search: RecordedToolSearch | None = None
    settings: dict[str, Any] = field(default_factory=dict)
    requests: list[RecordedRequest] = field(default_factory=list)
    #: The last request's messages, dumped. The whole of what the model saw at
    #: the end of the run - retries, tool returns and reminders included, which
    #: the conversation transcript deliberately does not show.
    messages: list[dict[str, Any]] = field(default_factory=list)
    #: Each correction a run reviewer sent, with its name and after which request
    #: (#2106) - what steered the run, and who.
    reviews: list[dict[str, Any]] = field(default_factory=list)
    #: Each `run_code` script code mode ran, and every tool call it made (#2107) -
    #: one `run_code` step otherwise hides all of them.
    code_runs: list[dict[str, Any]] = field(default_factory=list)
    #: Keywords of a stored answer schema the run could not enforce; never an answer value.
    relaxed_output_schema: list[dict[str, str]] = field(default_factory=list)
    #: Each source sent below operator authority and its level; never its text.
    instruction_sources: list[dict[str, str]] = field(default_factory=list)
    _packed_tokens: int = field(default=0, repr=False)
    _attempt: tuple[int, int] | None = field(default=None, repr=False)

    def attempting(self, step: int, attempt: int) -> None:
        """Say which request step and attempt the next request is, as `RequestAttempts` learns it."""
        self._attempt = (step, attempt)

    def _append(self, request: RecordedRequest) -> None:
        """Record `request`, attributed to the step and attempt it was announced as."""
        if self._attempt is not None:
            request.step, request.attempt = self._attempt
            self._attempt = None
            if request.attempt > 1:
                for earlier in self.requests:
                    if earlier.step == request.step and earlier.failed is None:
                        earlier.replaced = True
        self.requests.append(request)

    def observe_request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        parameters: ModelRequestParameters,
        *,
        withheld: Sequence[ModelRequestPart] = (),
    ) -> None:
        """Take down what is about to be sent, without `withheld`.

        The prompt and the tools are overwritten rather than appended: they are
        properties of the agent, not of one request, and a run whose tool set
        changes mid-way - tool search revealing a deferred server - should read
        as what the model ended up with. What each request *cost* is appended,
        because that is per request and is the whole of the waterfall.
        """
        self.last_response = None
        self.instructions = _instructions(messages) or self.instructions
        self.system_prompts = _system_prompts(messages) or self.system_prompts
        self.tools = _tools(parameters)
        self.tool_counts = (
            {
                visibility: sum(tool.visibility == visibility for tool in self.tools)
                for visibility in ("visible", "deferred", "withheld", "via_history")
            }
            if parameters.tool_visibility is not None
            else None
        )
        self.visible_tool_names = (
            [tool.name for tool in self.tools if tool.visibility == "visible"]
            if self.tool_counts is not None
            else None
        )
        self.settings = _settings(model_settings)
        self.messages = dump_messages(recorded_channel_messages(messages, withheld))
        self._packed_tokens = packed_tokens(messages)

    def observe_response(
        self, response: ModelResponse, *, started: datetime, elapsed_ms: int, messages: int
    ) -> None:
        """Take down what came back, and how long it took."""
        self.last_response = response
        usage = response.usage
        self._append(
            RecordedRequest(
                index=len(self.requests),
                started_at=started,
                duration_ms=elapsed_ms,
                model=response.model_name,
                message_count=messages,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens,
                tool_calls=[
                    part.tool_name for part in response.parts if isinstance(part, ToolCallPart)
                ],
                finish_reason=response.finish_reason,
                tool_counts=None if self.tool_counts is None else dict(self.tool_counts),
                visible_tool_names=None
                if self.visible_tool_names is None
                else list(self.visible_tool_names),
                packed_tokens=self._packed_tokens,
                state=response.state,
                failed_attempts=[
                    RecordedAttempt(
                        model=attempt.model_name,
                        provider=attempt.provider_name,
                        outcome=attempt.outcome,
                        error=None if attempt.error is None else attempt.error.partition(":")[0],
                        duration_ms=int(attempt.duration.total_seconds() * 1000),
                    )
                    for attempt in (response.failed_attempts or [])[:MAX_RECORDED_ATTEMPTS]
                ],
            )
        )

    def observe_failure(
        self,
        exc: BaseException,
        *,
        started: datetime,
        elapsed_ms: int,
        messages: int,
        model: str | None = None,
    ) -> None:
        """Take down a request that never came back.

        Recorded because it is the request an operator is looking for. A run that
        failed after four successful requests and one that failed on its first
        are the same red row otherwise.
        """
        self._append(
            RecordedRequest(
                index=len(self.requests),
                started_at=started,
                duration_ms=elapsed_ms,
                model=model,
                message_count=messages,
                input_tokens=0,
                output_tokens=0,
                cache_read_tokens=0,
                cache_write_tokens=0,
                tool_calls=[],
                finish_reason=None,
                failed=type(exc).__name__,
                tool_counts=None if self.tool_counts is None else dict(self.tool_counts),
                visible_tool_names=None
                if self.visible_tool_names is None
                else list(self.visible_tool_names),
                packed_tokens=self._packed_tokens,
            )
        )


@dataclass
class RequestAttempts(AbstractCapability[Any]):
    """Tells the recorder which request step and attempt each model request is.

    The model sees only the messages it is sent. Which step of the run they
    answer, and whether a fallback or a retry already tried it, is the agent's to
    say, in the hook that runs before every attempt.
    """

    recorder: RunRecorder

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        self.recorder.attempting(ctx.run_step, request_context.attempt)
        return request_context

    def get_wrapper_model(self, model: Model) -> Model:
        """Record every attempt, on whichever model a fallback moved it to."""
        return RecordingModel(model, self.recorder)


class RecordingModel(WrapperModel):
    """The agent's model, writing down what passes through it.

    Wrapping the model rather than reading the agent is what makes this
    trustworthy: `ModelRequestParameters.function_tools` is the list the provider
    is handed, after every `prepare` hook, after tool search has hidden what it
    hides, and after the output tool has been added. Anything assembled from the
    spec instead would be a good guess.

    `perf_counter` measures the interval and a wall clock stamps it: one is
    monotonic and the only honest way to time a request, the other is what a
    reader compares against the run's own start time.
    """

    def __init__(self, wrapped: Model, recorder: RunRecorder) -> None:
        super().__init__(wrapped)
        self.recorder = recorder
        self._withheld: list[ModelRequestPart] = []

    def prepare_messages(
        self,
        messages: list[ModelMessage],
        model_request_parameters: ModelRequestParameters | None = None,
    ) -> list[ModelMessage]:
        """Prepare `messages`, noting what the channel context block rendered as.

        The block is found by its instruction delta, never by its text, so nothing a
        member writes is mistaken for it; the record leaves out its rendering.
        """
        prepared = super().prepare_messages(messages, model_request_parameters)
        without = without_channel_context(messages)
        self._withheld = (
            []
            if without is messages
            else rendered_only_in(
                prepared, super().prepare_messages(without, model_request_parameters)
            )
        )
        return prepared

    def _observe_request(
        self,
        messages: list[ModelMessage],
        settings: ModelSettings | None,
        parameters: ModelRequestParameters,
    ) -> None:
        # Visibility is resolved in the provider's public preparation step,
        # after capabilities prepare the authorized catalog. Observe a prepared
        # copy; pass the original inputs to the provider so its request mapping
        # runs normally, without reapplying prepared instruction/cache blocks.
        withheld, self._withheld = self._withheld, []
        try:
            _, prepared = self.wrapped.prepare_request(settings, parameters)
        except Exception:
            self.recorder.observe_request(messages, settings, parameters, withheld=withheld)
            raise
        self.recorder.observe_request(messages, settings, prepared, withheld=withheld)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        await check_model_context()
        started, clock = datetime.now(UTC), time.perf_counter()
        try:
            self._observe_request(messages, model_settings, model_request_parameters)
            response = await self.wrapped.request(
                messages, model_settings, model_request_parameters
            )
        except Exception as exc:
            self.recorder.observe_failure(
                exc,
                started=started,
                elapsed_ms=_since(clock),
                messages=len(messages),
                model=self.model_name,
            )
            raise
        self.recorder.observe_response(
            response, started=started, elapsed_ms=_since(clock), messages=len(messages)
        )
        return response

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        await check_model_context()
        started, clock = datetime.now(UTC), time.perf_counter()
        # Both halves inside the guard, because both can raise and each leaves the
        # same hole: a manifest carrying the prompt and no entry for the request
        # that failed, on the one surface written to say which request failed. The
        # streaming path is where a provider refusal usually surfaces - opening the
        # response is one exception, consuming it another.
        try:
            self._observe_request(messages, model_settings, model_request_parameters)
            async with self.wrapped.request_stream(
                messages, model_settings, model_request_parameters, run_context
            ) as stream:
                yield stream
                # After the block, because a streamed response is only complete once
                # the caller has consumed it: read before that, the usage is zero and
                # the finish reason is not yet known.
                self.recorder.observe_response(
                    stream.get(), started=started, elapsed_ms=_since(clock), messages=len(messages)
                )
        except Exception as exc:
            self.recorder.observe_failure(
                exc,
                started=started,
                elapsed_ms=_since(clock),
                messages=len(messages),
                model=self.model_name,
            )
            raise


def _since(clock: float) -> int:
    """Milliseconds since a `perf_counter` mark."""
    return int((time.perf_counter() - clock) * 1000)


def _instructions(messages: list[ModelMessage]) -> str | None:
    """The instructions on the last request, which is where they are carried."""
    for message in reversed(messages):
        if isinstance(message, ModelRequest) and message.instructions:
            return message.instructions
    return None


def _system_prompts(messages: list[ModelMessage]) -> list[str]:
    """Whatever was sent as a system part, in order.

    Separate from the instructions because they are separate on the wire: an
    agent built with `system_prompt=` sends one of these, and a capability that
    injects a reminder sends another. A reader comparing what the spec says with
    what the model was told needs both halves.
    """
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, SystemPromptPart)
    ]


def _tools(parameters: ModelRequestParameters) -> list[RecordedTool]:
    """Every tool the provider was told about, function tools and output alike."""
    return [
        RecordedTool(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=dict(tool.parameters_json_schema),
            kind=kind,
            visibility=(
                parameters.visibility_of(tool.name)
                if parameters.tool_visibility is not None
                else None
            ),
        )
        for kind, tools in (
            ("function", parameters.function_tools),
            ("output", parameters.output_tools),
        )
        for tool in tools
    ] + [
        RecordedTool(
            name=tool.unique_id,
            description=None,
            parameters_json_schema={},
            kind="native",
            visibility="visible" if parameters.tool_visibility is not None else None,
        )
        for tool in parameters.native_tools
    ]


def _settings(model_settings: ModelSettings | None) -> dict[str, Any]:
    """The settings that were sent, minus anything that could carry a key."""
    if model_settings is None:
        return {}
    return {key: value for key, value in model_settings.items() if key in _RECORDED_SETTINGS}


def as_payload(recorder: RunRecorder) -> dict[str, Any]:
    """The recording, as one JSON document for a row and a response.

    Assembled here rather than by the caller so the stored shape has one
    definition. `ToolDefinition` and `RecordedRequest` are dataclasses of scalars
    and plain containers, which `jsonable_encoder` would reach through `vars()`
    anyway; doing it explicitly is what keeps a field somebody adds to the
    dataclass from silently appearing on the wire.
    """
    return {
        "instructions": recorder.instructions,
        "system_prompts": list(recorder.system_prompts),
        "tools": [
            {
                "name": tool.name,
                "description": tool.description,
                "parameters_json_schema": tool.parameters_json_schema,
                "kind": tool.kind,
                **({"visibility": tool.visibility} if tool.visibility is not None else {}),
            }
            for tool in recorder.tools
        ],
        "settings": dict(recorder.settings),
        **(
            {"tool_search": asdict(recorder.tool_search)}
            if recorder.tool_search is not None
            else {}
        ),
        "requests": [
            {
                "index": request.index,
                "started_at": request.started_at.isoformat(),
                "duration_ms": request.duration_ms,
                "model": request.model,
                "message_count": request.message_count,
                "input_tokens": request.input_tokens,
                "output_tokens": request.output_tokens,
                "cache_read_tokens": request.cache_read_tokens,
                "cache_write_tokens": request.cache_write_tokens,
                "tool_calls": list(request.tool_calls),
                "finish_reason": request.finish_reason,
                "failed": request.failed,
                "cache": request.cache,
                "cache_missed_tokens": request.cache_missed_tokens,
                "packed_tokens": request.packed_tokens,
                "step": request.step,
                "attempt": request.attempt,
                "replaced": request.replaced,
                "state": request.state,
                "failed_attempts": [asdict(attempt) for attempt in request.failed_attempts],
                **(
                    {
                        "tool_counts": dict(request.tool_counts),
                        "visible_tool_names": request.visible_tool_names,
                    }
                    if request.tool_counts is not None
                    else {}
                ),
            }
            for request in recorder.requests
        ],
        "messages": recorder.messages,
        "reviews": list(recorder.reviews),
        "code_runs": list(recorder.code_runs),
        "relaxed_output_schema": list(recorder.relaxed_output_schema),
        "instruction_sources": list(recorder.instruction_sources),
    }


MAX_RECORDED_REVIEWS = 50
"""How many run-reviewer corrections a run's manifest keeps, so it stays within
its size ceiling (#2106)."""

RECORDED_SCRIPTS = 30
"""How many code-mode scripts one run's manifest keeps, so it stays within its
size ceiling (#2107)."""


def carried_over(previous: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """This segment's payload with what earlier segments of the run recorded and it cannot.

    A parked run is recorded twice - at the park, and when the resumed run ends -
    and the second recording replaces the first. Most of a payload describes the
    whole run either way: the requests and messages a resumed run replays. What
    happened only in the segment being replaced does not - a run reviewer's
    corrections, and the scripts code mode ran, whose calls may have changed
    things - so those are carried over in front of this segment's own.
    """
    earlier_reviews = previous.get("reviews") or []
    earlier_scripts = previous.get("code_runs") or []
    if not earlier_reviews and not earlier_scripts:
        return payload
    reviews = [*earlier_reviews, *payload.get("reviews", [])]
    scripts = list(earlier_scripts)
    for script in payload.get("code_runs", []):
        existing = next(
            (
                i
                for i, previous_script in enumerate(scripts)
                if previous_script.get("tool_call_id") == script.get("tool_call_id")
                and script.get("tool_call_id")
            ),
            None,
        )
        if existing is None:
            scripts.append(script)
        else:
            scripts[existing] = script
    return {
        **payload,
        "reviews": reviews[:MAX_RECORDED_REVIEWS],
        "code_runs": scripts[:RECORDED_SCRIPTS],
    }


#: How large a stored manifest may be, as JSON bytes.
#:
#: A run of a hundred steps carrying a long context ends with a message list of
#: megabytes, and a manifest is written for every run in the deployment. The
#: ceiling is what keeps an observability record from costing more storage than
#: the product it observes; what it drops, it says it dropped.
MAX_PAYLOAD_BYTES = 512_000


def fit(payload: dict[str, Any], limit: int = MAX_PAYLOAD_BYTES) -> tuple[dict[str, Any], bool]:
    """The payload, trimmed to fit, and whether anything was cut.

    Trimmed in the order things are worth keeping, and **measured after each
    stage** - a ceiling that is not re-checked is not a ceiling. The messages go
    first: they are the largest by far, and the transcript beside them already
    says what was asked and answered. Code mode's scripts lose their calls'
    arguments next, keeping which tools each called and how. The tool schemas go
    after that, leaving each
    tool's name and description - the half that explains behaviour and the half
    readable nowhere else. Then the descriptions themselves, and last the
    instructions, each cut to a length rather than dropped: an agent whose
    instructions are a hundred thousand words, or an MCP server describing one
    tool in a manual, is what makes those the oversized part once the messages and
    the schemas are gone, and neither is bounded anywhere. What survives whatever
    happens is the settings and the request waterfall.

    Every cut says it cut: the caller stores the flag beside the row and the run
    drawer reads it, so a manifest that lost its second half never reads as an
    agent that was given nothing.
    """
    if _size(payload) <= limit:
        return payload, False
    trimmed = {**payload, "messages": []}
    if "transcript" in trimmed:
        trimmed["transcript"] = []
    if _size(trimmed) <= limit:
        return trimmed, True
    # Counts survive even when a long run's repeated visible-name lists do not.
    trimmed = {
        **trimmed,
        "requests": [
            {**request, "visible_tool_names": None} if "visible_tool_names" in request else request
            for request in trimmed.get("requests", [])
        ],
    }
    if _size(trimmed) <= limit:
        return trimmed, True
    # Then each script's calls lose their arguments and its code is clipped: what
    # it called and how each call went is the audit, and thirty scripts of a
    # hundred calls each would otherwise be bigger than the ceiling on their own.
    trimmed = {**trimmed, "code_runs": [_bare(script) for script in trimmed.get("code_runs", [])]}
    if _size(trimmed) <= limit:
        return trimmed, True
    trimmed = {
        **trimmed,
        "tools": [{**tool, "parameters_json_schema": {}} for tool in trimmed.get("tools", [])],
    }
    if _size(trimmed) <= limit:
        return trimmed, True
    trimmed = {
        **trimmed,
        "tools": [
            {**tool, "description": _clipped(tool.get("description"), _TEXT_CLIP)}
            for tool in trimmed.get("tools", [])
        ],
    }
    if _size(trimmed) <= limit:
        return trimmed, True
    return {
        **trimmed,
        "instructions": _clipped(trimmed.get("instructions"), _TEXT_CLIP),
        "system_prompts": [
            _clipped(prompt, _TEXT_CLIP) for prompt in trimmed.get("system_prompts", [])
        ],
    }, True


#: How much of one piece of prose survives the last two trimming stages.
#:
#: Enough to recognise a prompt or a tool description by - which is what a reader
#: of a trimmed manifest is doing - and small enough that a thousand tools cannot
#: add up past the ceiling on their own.
_TEXT_CLIP = 400


def _bare(script: dict[str, Any]) -> dict[str, Any]:
    """A recorded `run_code` script as the audit needs it: its calls without their arguments.

    `args` stays, emptied: the read schema requires it, and a run trimmed this far
    is exactly the one somebody opens to see what its scripts called.
    """
    return {
        **script,
        "code": _clipped(script.get("code"), _TEXT_CLIP),
        "calls": [
            {
                "tool": call.get("tool"),
                "args": "",
                "status": call.get("status"),
                **({"reason": call["reason"]} if call.get("reason") else {}),
            }
            for call in script.get("calls", [])
        ],
    }


def _clipped(text: Any, limit: int) -> Any:
    """`text` cut to `limit` characters, saying that it was. Anything else, whole.

    Total rather than typed on `str`, because it runs over a payload that has been
    through JSON: `instructions` is `str | None`, and a description may be either.
    """
    if not isinstance(text, str) or len(text) <= limit:
        return text
    return f"{text[:limit]}… [truncated]"


def _size(payload: dict[str, Any]) -> int:
    """How many bytes this document is, as it will be stored."""
    return len(json.dumps(payload, default=str).encode())
