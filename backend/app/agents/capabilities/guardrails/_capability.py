"""Input, output and tool-result guardrails - a check that can stop a run.

The edges, the detectors and the guard vocabulary all come from
`pydantic-ai-harness`; what this module adds is the two things a platform has to
add to a library that expects hand-written Python guards.

**Config, not callables.** An agent here is *data* - a spec with a config blob,
never code - so a client cannot hand us a `guard=my_function`. The config selects
and parameterises the ready-made detectors instead: three toggles and a keyword
list per edge, assembled into one detector chain per edge by :func:`_edge_detector`.

**A block is an outcome, not a graceful answer.** The harness makes a `block`
verdict graceful - an input block substitutes a refusal response and the run
*completes* with it as the answer, a tool block replaces the result and the model
carries on. For governance that is exactly wrong: a refusal should be a visible run
outcome an operator can filter for, not a completed answer that reads like any
other. So the detector chain *raises* :class:`GuardrailBlocked` on a block instead
of returning one, and the runner maps that to `RunStatus.GUARDRAIL_BLOCKED` the way
it maps `BudgetExceeded`. Redaction (`replace`) keeps its harness semantics: a
detector that scrubs a key and lets the run finish is the whole point.

The raise escapes `agent.run()` cleanly from every edge - `wrap_model_request`
(input), `after_output_process` (output) and `after_tool_execute` (tool result) all
propagate a guard's exception rather than converting it, which is what makes one
`GuardrailBlocked` type serve all three.

**The output edge also screens the stream.** The harness's `OutputGuardrail` reads
the finished answer, and every surface here streams it first - the web chat sends
each delta to the socket and a channel bot edits its reply as the text arrives - so
a redacted key was on screen, and in the stored turn, before the redaction ran
(agenticos#1900). :class:`ScreenedStream` holds each text and reasoning part back
from whoever consumes the stream until the part is complete, and releases it
through the same detector the output guardrail runs.

**The input edge reads a picture's words, not its bytes.** The harness renders a
prompt with an attached picture as the list's `repr`, bytes included, and cannot
write a redaction back over it. :class:`ScreenedPrompt` screens such a prompt's
text parts instead, one by one, and leaves the rest of it as it was (#2566).
"""

import codecs
import logging
import re
from collections.abc import AsyncIterable, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, cast

from pydantic import BaseModel, Field, field_validator
from pydantic.json_schema import SkipJsonSchema
from pydantic_ai.capabilities import AbstractCapability, CombinedCapability, WrapModelRequestHandler
from pydantic_ai.messages import (
    AgentStreamEvent,
    BinaryContent,
    FileUrl,
    ModelMessage,
    ModelResponse,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    TextContent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
    UserContent,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import RunContext
from pydantic_ai_harness._background_completion import get_background_completion
from pydantic_ai_harness.guardrails import (
    GuardrailResult,
    InputGuardrail,
    OutputGuardrail,
    ToolGuardrail,
)

# Private, and on purpose: `ScreenedPrompt` must find the prompt - and the copies of
# it an outer capability sent - exactly as the guardrail it extends does.
from pydantic_ai_harness.guardrails._capability import _find_prompt_part, _history_prompt_parts
from pydantic_ai_harness.guardrails._shared import trace_redaction
from pydantic_ai_harness.guardrails.detectors import (
    blocked_keywords,
    for_text,
    for_tool_result_text,
    redact_personal_data,
)

from app.agents.capabilities.budget import RefusedAfterAnswer
from app.core.phone import (
    DEFAULT_PHONE_REGIONS,
    MAX_PHONE_REGIONS,
    MAX_PHONE_REGIONS_CHARS,
    parse_phone_regions,
    phone_text_error,
    redact_phone_numbers,
)
from app.core.redaction import redact_secrets

logger = logging.getLogger(__name__)

TextDetector = Callable[[str], GuardrailResult]
"""A detector reads text and returns a verdict. The harness's own signature."""

_KEYWORD_SPLIT = re.compile(r"[,\n]")
"""Blocked keywords arrive as one string, comma- or newline-separated.

A string rather than a `list[str]` because the Builder's generated form renders
only scalar and enum fields - a list arrives as a text box either way, so it is
one honestly rather than a control that looks structured and is not.
"""

WITHHELD_REASONING = "[reasoning withheld by the output guardrail]"
"""What a reasoning part the output check refused shows in its place."""

_BOUNDARY_CHARS = 1_000
"""How much of the text already released is screened again with the next part, at least.

A key or a blocked keyword split across two parts - text written before a tool
call and text after it - is harmless in each. Screened with the tail of what came
before, the part that completes it is redacted or blocked. Far longer than any
value the detectors match, and short enough to add little to each screen.
"""

_BLOCK_MESSAGE = {
    "input": "This request was blocked by an input guardrail.",
    "output": "This response was blocked by an output guardrail.",
    "tool_result": "A tool result was blocked by a guardrail.",
    "tool_args": "A tool call was blocked by a guardrail.",
}
"""What the run row records on a block. Names the edge and the refusal, never the
content that tripped it - the row is read by every member who can see the run, and
the matched term (an org's own configured keyword) belongs in the log beside it."""


class GuardrailBlocked(RefusedAfterAnswer):
    """A guardrail refused a run at one of its edges.

    A plain exception, not an `AppException`, for the reason `BudgetExceeded` is:
    the runner catches it and maps it to its own `RunStatus`, and a trip is the
    platform working rather than a malfunction. The message is safe to store on the
    run - it names the edge and the refusal, never the offending text.
    """

    def __init__(self, *, edge: str, message: str) -> None:
        self.edge = edge
        super().__init__(message)


class GuardrailsConfig(BaseModel):
    """Which checks run on which edge.

    Flat booleans and one delimited string per edge, so the Builder can render the
    whole form. Every edge field defaults off, but a question is cleared of secrets
    whatever this says: `redact_secrets_in` is accepted and not read. `phone_regions`
    is the one field with a value by default, and it only changes what a PII
    redaction reads.

    Three edges are the ones the harness's text detectors have adapters for - the
    prompt (a `str`), the output (via `for_text`) and a tool result (via
    `for_tool_result_text`). The fourth, tool *arguments*, is a structured mapping
    with no harness adapter, so :class:`ScreenedToolArgs` screens each string in it
    (agenticos#2000). An edge of its own rather than part of the output check: what
    an agent passes a tool is not its answer, and redacting it changes what the
    tool does - an e-mail sent with a placeholder where the key was.
    """

    # Accepted so a stored spec keeps loading, and no longer read: secrets are
    # redacted from every question, so the Builder no longer offers the switch.
    redact_secrets_in: SkipJsonSchema[bool] = Field(
        title="Hide secrets in the question",
        default=False,
        description="Redact API keys and tokens from the user's prompt",
    )
    redact_pii_in: bool = Field(
        title="Hide personal data in the question",
        default=False,
        description="Redact emails, phone numbers, IBANs, cards and SSNs from the prompt",
    )
    blocked_keywords_in: str = Field(
        title="Blocked words in the question",
        default="",
        description="Block the run if the prompt contains any of these terms (comma or newline separated)",
    )
    redact_secrets_out: bool = Field(
        title="Hide secrets in the answer",
        default=False,
        description="Redact API keys and tokens from the agent's answer",
    )
    redact_pii_out: bool = Field(
        title="Hide personal data in the answer",
        default=False,
        description="Redact emails, phone numbers, IBANs, cards and SSNs from the answer",
    )
    blocked_keywords_out: str = Field(
        title="Blocked words in the answer",
        default="",
        description="Block the run if the answer contains any of these terms (comma or newline separated)",
    )
    redact_secrets_tool: bool = Field(
        title="Hide secrets in tool results",
        default=False,
        description="Redact API keys and tokens from tool results before the model reads them",
    )
    redact_pii_tool: bool = Field(
        title="Hide personal data in tool results",
        default=False,
        description="Redact emails, phone numbers, IBANs, cards and SSNs from tool results",
    )
    blocked_keywords_tool: str = Field(
        title="Blocked words in tool results",
        default="",
        description="Block the run if a tool result contains any of these terms (comma or newline separated)",
    )
    redact_secrets_args: bool = Field(
        title="Hide secrets in tool arguments",
        default=False,
        description="Redact API keys and tokens from the arguments the agent passes a tool",
    )
    redact_pii_args: bool = Field(
        title="Hide personal data in tool arguments",
        default=False,
        description="Redact emails, phone numbers, IBANs, cards and SSNs from tool arguments",
    )
    blocked_keywords_args: str = Field(
        title="Blocked words in tool arguments",
        default="",
        description="Block the run if a tool's arguments contain any of these terms (comma or newline separated)",
    )
    phone_regions: str = Field(
        title="Phone number countries",
        default=DEFAULT_PHONE_REGIONS,
        description=(
            "Countries whose national phone formats PII redaction reads, as two-letter codes "
            f"(comma or newline separated), at most {MAX_PHONE_REGIONS} regions "
            f"and {MAX_PHONE_REGIONS_CHARS} characters. "
            "A number written with + is redacted whatever is listed"
        ),
        json_schema_extra={"x-advanced": True},
    )

    @field_validator("phone_regions")
    @classmethod
    def _known_regions(cls, raw: str) -> str:
        """Reject unknown regions at publish rather than on every agent run."""
        parse_phone_regions(raw)
        return raw


def _keywords(raw: str) -> list[str]:
    """The terms in a delimited keyword string, blanks dropped."""
    return [term.strip() for term in _KEYWORD_SPLIT.split(raw) if term.strip()]


def refuse_long_text(regions: tuple[str, ...]) -> TextDetector:
    """Check raw length before other redactors; check digits after they run."""

    def detect(text: str) -> GuardrailResult:
        error = phone_text_error(text, regions, check_digits=False)
        return GuardrailResult.block(error) if error else GuardrailResult.allow()

    return detect


def phone_numbers(regions: tuple[str, ...]) -> TextDetector:
    """Adapt phone matching and scan limits to the harness verdicts."""

    def detect(text: str) -> GuardrailResult:
        if error := phone_text_error(text, regions):
            return GuardrailResult.block(error)
        redacted, found = redact_phone_numbers(text, regions)
        return GuardrailResult.replace(redacted) if found else GuardrailResult.allow()

    return detect


def _edge_detector(
    *,
    redact_secrets_on: bool,
    redact_pii_on: bool,
    phone_regions: tuple[str, ...],
    keywords: list[str],
    edge: str,
) -> TextDetector | None:
    """One text detector for an edge: redact first, then block.

    Redactors run in order and thread their cleaned text forward, so a key scrubbed
    by the first is invisible to the keyword check after it. A redactor that returns
    `block` - the phone detector, for a text too long to read - ends the
    run there, as a keyword block does. The keyword check runs last, on
    already-redacted text, and *raises* :class:`GuardrailBlocked` rather than
    returning a `block` verdict - that is what turns a block into a run outcome
    instead of a graceful answer.

    Returns `None` when nothing is configured for the edge, so the caller attaches
    no guardrail there rather than an inert one.
    """
    redactors = _redactors(
        redact_secrets_on=redact_secrets_on,
        redact_pii_on=redact_pii_on,
        phone_regions=phone_regions,
    )
    keyword_detector = blocked_keywords(keywords) if keywords else None
    if not redactors and keyword_detector is None:
        return None
    return _chain(redactors, keyword_detector, edge=edge)


def _redactors(
    *, redact_secrets_on: bool, redact_pii_on: bool, phone_regions: tuple[str, ...]
) -> list[TextDetector]:
    redactors: list[TextDetector] = []
    if redact_pii_on:
        # The phone detector refuses a text this long, so it is refused before any
        # redactor scans it: the harness patterns alone took some 30 s on a prompt
        # the size of a request body.
        redactors.append(refuse_long_text(phone_regions))
    if redact_secrets_on:
        redactors.append(redact_secrets)
    if redact_pii_on:
        # After the harness patterns, so a card or an SSN is already a placeholder
        # and cannot be read as a national phone number.
        redactors.extend((redact_personal_data, phone_numbers(phone_regions)))
    return redactors


def _chain(
    redactors: list[TextDetector], keyword_detector: TextDetector | None, *, edge: str
) -> TextDetector:
    def detect(text: str) -> GuardrailResult:
        cleaned = text
        replaced = False
        for redactor in redactors:
            verdict = redactor(cleaned)
            if verdict.action == "block":
                # A redactor that could not read the text. Passing it on would
                # pass on whatever it failed to redact.
                logger.info("A redactor refused text at the %s edge: %s", edge, verdict.message)
                raise GuardrailBlocked(
                    edge=edge, message=f"{_BLOCK_MESSAGE[edge]} {verdict.message}"
                )
            if verdict.action == "replace":
                # A redactor's replacement is always the cleaned string.
                cleaned = str(verdict.replacement)
                replaced = True
        if keyword_detector is not None and keyword_detector(cleaned).action == "block":
            logger.info("Guardrail blocked a run at the %s edge", edge)
            raise GuardrailBlocked(edge=edge, message=_BLOCK_MESSAGE[edge])
        return GuardrailResult.replace(cleaned) if replaced else GuardrailResult.allow()

    return detect


@dataclass
class ScreenedStream(AbstractCapability[object]):
    """Release the answer to a streaming consumer only once the output check has read it.

    Text and reasoning parts are held back whole: their start and delta events are
    dropped, and when a part ends it is released as one start event carrying the
    screened content, followed by its end event carrying the same. Screening a
    complete part is what makes this safe - a key split across two deltas is
    whole by the time the detector reads it - and it covers text the harness
    guardrail never reads at all: what the model writes before calling a tool is
    not the run's output, but a streaming surface shows it and stores it.

    A blocked keyword in a text part raises :class:`GuardrailBlocked` out of the
    stream before any of that part has been released, so the run ends as
    `GUARDRAIL_BLOCKED` with none of the blocked text shown or written down. A
    refused reasoning part is replaced by `WITHHELD_REASONING` instead: reasoning
    routinely restates the question, and ending a run whose answer is clean over
    a word the model only thought would refuse ordinary questions.

    The cost falls only on an agent that configured an output check: its answer
    arrives a part at a time rather than token by token. The run's own messages
    and output are untouched - the library applies this hook to the consumer's
    view only - so the final answer is still redacted by the output guardrail.
    """

    screen: TextDetector
    fits: Callable[[str], bool] | None = None
    """Whether a text is within the screen's size limit, when it has one.

    The phone detector refuses a text past its character or digit ceiling. The
    released tail is context, not the part, so it must not push a part that is
    within the ceiling past it: such a part is screened alone, and its boundary
    with the tail on a window of its own."""
    tail_chars: int = _BOUNDARY_CHARS
    """How much released text is kept to screen with the next part: at least
    `_BOUNDARY_CHARS`, and longer when a blocked keyword is, so a keyword split
    across two parts is never cut off at its start."""

    _released: str = field(default="", init=False, repr=False)
    """The raw tail of what this run has released, text and reasoning in order.

    One tail for both, because a surface shows and stores them in order, so a
    key begun in reasoning and finished in the answer is one key on screen. Held
    on the instance because the stream hook runs once per node, and a part that
    completes a value is usually in the response after the tool call."""

    async def for_run(self, ctx: RunContext[object]) -> ScreenedStream:
        """A fresh instance per run, so one run's released tail never meets another's."""
        return ScreenedStream(screen=self.screen, fits=self.fits, tail_chars=self.tail_chars)

    async def wrap_run_event_stream(
        self,
        ctx: RunContext[object],
        *,
        stream: AsyncIterable[AgentStreamEvent],
    ) -> AsyncIterable[AgentStreamEvent]:
        """Drop text and reasoning as they stream, and release each part screened."""
        # The start events held back, by part index: released with the screened
        # part so `previous_part_kind` survives.
        held: dict[int, PartStartEvent] = {}
        async for event in stream:
            match event:
                case PartStartEvent(part=TextPart() | ThinkingPart()):
                    held[event.index] = event
                case PartDeltaEvent(delta=TextPartDelta() | ThinkingPartDelta()):
                    pass
                case PartEndEvent(part=TextPart() | ThinkingPart() as part):
                    before = self._released
                    content = self._screened(part, before)
                    # A withheld part is not shown, so nothing can complete it.
                    withheld = content is None
                    tail = "" if withheld else before + part.content
                    self._released = tail[-self.tail_chars :]
                    content = WITHHELD_REASONING if content is None else content
                    screened = replace(part, content=content)
                    yield replace(held.pop(event.index), part=screened)
                    yield replace(event, part=screened)
                case _:
                    yield event

    def _screened(self, part: TextPart | ThinkingPart, before: str) -> str | None:
        """The part's content as a consumer may see it, or `None` for a withheld
        reasoning part; a blocked text part raises.

        Screened after `before`, the raw tail already released, and released only
        while the screen of `before` stays exactly what was shown: what follows it
        is then this part's own text, screened. When this part changes how the
        tail screens - a key begun there and finished here, or a match there that
        this part breaks - the value crosses the boundary, and half of it is
        already on screen: the text part blocks, a reasoning part is withheld. A
        keyword only the two parts spell together blocks the same way.

        A part too long to screen with its tail under `fits` is screened alone,
        after its start is screened with the tail on a window that fits.
        """
        try:
            shown = self._cleaned(before)
            if self.fits is None or self.fits(before + part.content):
                both = self._cleaned(before + part.content)
                crossed = not both.startswith(shown)
                released = both[len(shown) :]
            else:
                window = self._cleaned(before + part.content[: self.tail_chars])
                crossed = not window.startswith(shown)
                released = self._cleaned(part.content)
        except GuardrailBlocked:
            if isinstance(part, TextPart):
                raise
            return None
        if not crossed:
            return released
        if isinstance(part, TextPart):
            raise GuardrailBlocked(edge="output", message=_BLOCK_MESSAGE["output"])
        return None

    def _cleaned(self, text: str) -> str:
        verdict = self.screen(text)
        # A detector here only allows or replaces; a block has raised.
        return str(verdict.replacement) if verdict.action == "replace" else text


# A tag's attributes, quote-aware: a `>` inside a quoted value does not end the tag.
_ATTRIBUTES = r"""(?:\s+[^\s"'<>/=]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'<>=`]+))?)*\s*/?"""
# A tag is a name followed by attributes, whitespace, `/` or `>` - so `<jan@acme.com>`
# and `<https://…>`, a markdown autolink, are text a person reads, not a tag.
_MARKUP_PIECE = re.compile(
    rf"""
    (?P<comment><!--.*?-->)
    |(?P<cdata><!\[CDATA\[(?P<cdata_text>.*?)\]\]>)
    |(?P<script>(?P<script_open><script{_ATTRIBUTES}>)(?P<script_body>.*?)(?P<script_close></script\s*>))
    |(?P<style><style{_ATTRIBUTES}>.*?</style\s*>)
    |(?P<tag><(?:[A-Za-z][A-Za-z0-9-]*{_ATTRIBUTES}|/[A-Za-z][A-Za-z0-9-]*\s*|![A-Za-z][^<>]*|\?[A-Za-z][^<>]*\?)>)
    """,
    re.DOTALL | re.IGNORECASE | re.VERBOSE,
)
_READABLE_ATTRIBUTE = re.compile(
    r"""(?<![\w-])((?:alt|title|aria-label|aria-description|label|placeholder|value|href|src)\s*=\s*)"""
    r"""(?:(["'])(.*?)\2|([^\s"'<>=`]+))""",
    re.DOTALL | re.IGNORECASE,
)
_SCRIPT_STRING = re.compile(
    r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`""", re.DOTALL
)


def _screened_template(inner: str, cleaned: Callable[[str], str]) -> str:
    """A template literal's text screened around its `${…}` expressions, which stay code.

    An expression whose braces never close is not code a page can run, so the rest
    of the literal is screened as text rather than passed through.
    """
    pieces: list[str] = []
    start = index = 0
    while (index := inner.find("${", index)) != -1:
        depth, end = 0, index + 1
        while end < len(inner):
            depth += {"{": 1, "}": -1}.get(inner[end], 0)
            if depth == 0:
                break
            end += 1
        if depth:
            break
        pieces.append(cleaned(inner[start:index]) + inner[index : end + 1])
        start = index = end + 1
    pieces.append(cleaned(inner[start:]))
    return "".join(pieces)


def _screened_markup(text: str, screen: TextDetector) -> str:
    """A drawing's or page's source with the words in it screened, the rest as written.

    The detectors read numbers and separators, which is what a path, a viewBox or
    a style rule is made of. So one pass over the value screens the text outside
    tags (all of it, including before the first tag and around a `<` that opens
    none), CDATA text, the readable attributes of a tag (`alt`, `title`,
    `aria-label`, `aria-description`, `label`, `placeholder`, `value`, `href`,
    `src`, quoted or not, except an inline image or base64 `data:` URI) and the string literals of a
    script, including a template literal's text around its `${…}` expressions, and
    leaves tags, comments, style blocks and script code byte for byte. A value
    with no tag is one piece of text.
    """

    def cleaned(piece: str) -> str:
        if not piece:
            return piece
        verdict = screen(piece)
        return str(verdict.replacement) if verdict.action == "replace" else piece

    def attribute(match: re.Match[str]) -> str:
        value = match.group(4) if match.group(2) is None else match.group(3)
        # An inline image or a base64 payload is encoded content, not words, and its
        # numbers read as personal data; a `data:text/...` URI is text and is screened.
        lowered = value.lstrip().lower()
        if lowered.startswith("data:image/") or (
            lowered.startswith("data:") and ";base64," in lowered.split(",", 1)[0] + ","
        ):
            return match.group(0)
        if match.group(2) is None:
            return match.group(1) + cleaned(value)
        return match.group(1) + match.group(2) + cleaned(value) + match.group(2)

    def tag(piece: str) -> str:
        return _READABLE_ATTRIBUTE.sub(attribute, piece)

    def literal(match: re.Match[str]) -> str:
        quoted = match.group(0)
        inner = quoted[1:-1]
        if quoted[0] == "`":
            return "`" + _screened_template(inner, cleaned) + "`"
        return quoted[0] + cleaned(inner) + quoted[-1]

    pieces: list[str] = []
    end = 0
    for match in _MARKUP_PIECE.finditer(text):
        pieces.append(cleaned(text[end : match.start()]))
        end = match.end()
        if match["cdata"] is not None:
            whole, inner = match["cdata"], match["cdata_text"]
            pieces.append("<![CDATA[" + cleaned(inner) + whole[len("<![CDATA[") + len(inner) :])
        elif match["script"] is not None:
            body = _SCRIPT_STRING.sub(literal, match["script_body"])
            pieces.append(tag(match["script_open"]) + body + match["script_close"])
        elif match["tag"] is not None:
            pieces.append(tag(match["tag"]))
        else:
            pieces.append(match[0])
    pieces.append(cleaned(text[end:]))
    return "".join(pieces)


def _screened_value(
    value: object,
    screen: TextDetector,
    *,
    markup: frozenset[str] = frozenset(),
    skip: frozenset[str] = frozenset(),
    key: str = "",
) -> object:
    """A JSON value with every string in it as the screen leaves it; a block raises.

    Each string on its own: a value split across two fields is not one a model
    writes, and joining them would hand the tool a field it never had. Keys are
    the tool's schema, not the agent's words, and are left alone. A field named in
    `skip` is an identifier or a path, not words, and is left as written with
    everything under it; one named in `markup` is screened as markup.
    """
    if key in skip:
        return value
    if isinstance(value, str):
        if key in markup:
            return _screened_markup(value, screen)
        verdict = screen(value)
        return str(verdict.replacement) if verdict.action == "replace" else value
    if isinstance(value, list):
        return [_screened_value(item, screen, markup=markup, skip=skip, key=key) for item in value]
    if isinstance(value, dict):
        return {
            name: _screened_value(item, screen, markup=markup, skip=skip, key=name)
            for name, item in value.items()
        }
    return value


def _screened_call(
    part: ToolCallPart,
    screen: TextDetector,
    *,
    markup: frozenset[str] = frozenset(),
    skip: frozenset[str] = frozenset(),
) -> ToolCallPart:
    """The call with its arguments screened, or the same call when nothing changed.

    Arguments that are not valid JSON are screened as the string they are and stay
    one, so the repair step that runs later still sees what it can fix.
    """
    try:
        args = part.args_as_dict(raise_if_invalid=True)
    except ValueError, AssertionError:
        verdict = screen(str(part.args))
        return replace(part, args=str(verdict.replacement)) if verdict.action == "replace" else part
    screened: dict[str, Any] = {
        name: _screened_value(value, screen, markup=markup, skip=skip, key=name)
        for name, value in args.items()
    }
    return part if screened == args else replace(part, args=screened)


@dataclass
class ScreenedToolArgs(AbstractCapability[object]):
    """Screen what the agent passes each tool, before anything acts on it (agenticos#2000).

    The response is screened as it arrives from the model, so the run's history,
    the tool, the stored transcript and every later request hold the screened
    arguments - one rewrite rather than one per reader. A blocked keyword raises
    :class:`GuardrailBlocked` before any tool runs.

    A streaming surface shows a call's arguments as they are written, so the
    call's start and deltas are held back until the part is complete and then
    released, screened, as one start event and its end - the treatment
    :class:`ScreenedStream` gives the answer's text.

    `tools` narrows this to the calls of the named tools; `None` screens every
    call. `markup` names fields holding HTML, SVG or similar source, screened by
    their words only, and `skip` fields that are identifiers or paths. A name
    can grow while it streams, so a call is held from its start while the name so far could still end as a listed one, and is told apart by
    its final name when the part ends.
    """

    screen: TextDetector
    tools: frozenset[str] | None = None
    markup: frozenset[str] = frozenset()
    skip: frozenset[str] = frozenset()

    def _screen_call(self, part: ToolCallPart) -> ToolCallPart:
        return _screened_call(part, self.screen, markup=self.markup, skip=self.skip)

    def _listed(self, name: str) -> bool:
        return self.tools is None or name in self.tools

    def _could_be_listed(self, name: str) -> bool:
        return self.tools is None or any(listed.startswith(name) for listed in self.tools)

    async def after_model_request(
        self,
        ctx: RunContext[object],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        """The response with every tool call's arguments screened."""
        try:
            parts = [
                self._screen_call(part)
                if isinstance(part, ToolCallPart) and self._listed(part.tool_name)
                else part
                for part in response.parts
            ]
        except GuardrailBlocked as blocked:
            # Billed already: the budget guard records it on the way out.
            blocked.response = response
            raise
        return response if parts == response.parts else replace(response, parts=parts)

    async def wrap_run_event_stream(
        self,
        ctx: RunContext[object],
        *,
        stream: AsyncIterable[AgentStreamEvent],
    ) -> AsyncIterable[AgentStreamEvent]:
        """Hold each tool call until it is whole, and release it screened."""
        held: dict[int, list[AgentStreamEvent]] = {}
        async for event in stream:
            match event:
                case PartStartEvent(part=ToolCallPart() as part) if self._could_be_listed(
                    part.tool_name
                ):
                    held[event.index] = [event]
                case PartDeltaEvent(delta=ToolCallPartDelta()) if event.index in held:
                    held[event.index].append(event)
                case PartEndEvent(part=ToolCallPart() as part) if event.index in held:
                    events = held.pop(event.index)
                    if not self._listed(part.tool_name):
                        for released in events:
                            yield released
                        yield event
                        continue
                    try:
                        screened = self._screen_call(part)
                    except GuardrailBlocked:
                        # Withheld, not raised: the response is still streaming
                        # and its cost is not known yet. `after_model_request`
                        # refuses it once whole, carrying what it cost.
                        continue
                    yield replace(cast(PartStartEvent, events[0]), part=screened)
                    yield replace(event, part=screened)
                case _:
                    yield event


type PromptContent = str | Sequence[UserContent]


@dataclass
class ScreenedPrompt(InputGuardrail[object]):
    """The harness's input guardrail, reading a multimodal prompt part by part (#2566).

    The harness hands its guard such a prompt as the list's `repr`, a picture's
    bytes included, and cannot write a redaction back over it. Here each text part
    (a string or a `TextContent`, and a `text/*` or JSON `BinaryContent` decoded
    as the UTF-8 a model is sent) is screened on its own and a redaction written
    back over that part. A file that declares another character set, is not valid
    in the one it declares, or cannot hold its redaction blocks. Size limits count the
    whole prompt's text and links - every prompt part of a resumed request
    together. A URL is
    screened too, but cannot be rewritten without breaking it, so a redaction
    there blocks. A picture, audio, video or cache marker is not read. A
    plain-text prompt, and a parallel guard, take the harness's path unchanged.
    """

    async def wrap_model_request(
        self,
        ctx: RunContext[object],
        *,
        request_context: ModelRequestContext,
        handler: WrapModelRequestHandler,
    ) -> ModelResponse:
        """Screen a multimodal prompt before the first model request."""
        if ctx.run_step > 1:
            return await handler(request_context)
        parts, original = _find_prompt_part(ctx, request_context.messages)
        targets = [*parts, *([] if original is None else [original])]
        resumed = ctx.prompt is not None and _history_prompt_parts(ctx) > 1
        if resumed:
            # A run resumed from a request: its prompt is every prompt part there.
            targets = _resumed_prompt_parts(ctx.messages)
            sent = {id(part) for message in request_context.messages for part in message.parts}
            if any(id(target) not in sent for target in targets):
                # Sent as a copy, which cannot be told apart from the parts here:
                # the harness screens the whole of it and refuses a redaction.
                targets = []
        if self.parallel or not any(_is_multimodal(target.content) for target in targets):
            return await super().wrap_model_request(
                ctx, request_context=request_context, handler=handler
            )
        # The whole prompt first, so a size limit counts all of its text rather
        # than each part afresh: a resumed request's parts together, and each copy
        # of any other prompt on its own. The rewrites come from the parts below.
        indexes = [range(len(targets))] if resumed else [[i] for i in range(len(targets))]
        wholes: list[tuple[Sequence[int], str]] = []
        checked: list[list[str]] = []
        for prompt in indexes:
            texts = [text for i in prompt for text in _screened_texts(targets[i].content)]
            if len(texts) > 1 and texts not in checked:
                checked.append(texts)
                wholes.append((prompt, await self._cleaned(ctx, "\n".join(texts))))
        # Every part screened before any is rewritten, so a block rewrites nothing;
        # a copy with the original's content is screened once.
        screened: list[PromptContent | None] = []
        for index, target in enumerate(targets):
            twin = next((i for i in range(index) if targets[i].content == target.content), None)
            screened.append(
                screened[twin] if twin is not None else await self._screened(ctx, target.content)
            )
        for prompt, cleaned in wholes:
            parts = [
                text for i in prompt for text in _screened_texts(screened[i] or targets[i].content)
            ]
            if "\n".join(parts) != cleaned:
                # A match only the whole prompt shows, such as a key split across
                # two parts, has no part to be written back over.
                logger.info("Guardrail blocked a run at the input edge: a redaction across parts")
                raise GuardrailBlocked(edge="input", message=_BLOCK_MESSAGE["input"])
        traced: list[PromptContent] = []
        for target, content in zip(targets, screened, strict=True):
            if content is None:
                continue
            target.content = content
            if content not in traced:
                traced.append(content)
                # The text alone: a picture's bytes are no redaction to record.
                trace_redaction(ctx, direction="input", replacement=_text_of(content))
        return await handler(request_context)

    async def _screened(
        self, ctx: RunContext[object], content: PromptContent
    ) -> PromptContent | None:
        """`content` with each text part as the guard leaves it, or `None` when unchanged.

        Plain text is screened whole: a copy the model is sent need not have the
        shape of the history's original.
        """
        if isinstance(content, str):
            cleaned = await self._cleaned(ctx, content)
            return None if cleaned == content else cleaned
        result: list[UserContent] = []
        changed = False
        for item in content:
            screened = await self._screened_part(ctx, item)
            changed = changed or screened is not item
            result.append(screened)
        return result if changed else None

    async def _screened_part(self, ctx: RunContext[object], item: UserContent) -> UserContent:
        """One part of a prompt as the model may read it; the same object when unchanged."""
        if isinstance(item, str):
            cleaned = await self._cleaned(ctx, item)
            return item if cleaned == item else cleaned
        if isinstance(item, TextContent):
            cleaned = await self._cleaned(ctx, item.content)
            # StructuredContent also carries a native value; retaining that value
            # would let a structured-input model read past the redaction.
            return item if cleaned == item.content else TextContent(cleaned, metadata=item.metadata)
        if isinstance(item, BinaryContent) and (text := _text(item)) is not None:
            cleaned = await self._cleaned(ctx, text)
            return (
                item
                if cleaned == text
                else BinaryContent(
                    data=_encoded(cleaned, item),
                    media_type=item.media_type,
                    identifier=item.identifier,
                    vendor_metadata=item.vendor_metadata,
                )
            )
        if isinstance(item, FileUrl) and await self._cleaned(ctx, item.url) != item.url:
            logger.info("Guardrail blocked a run at the input edge: a redaction in a URL")
            raise GuardrailBlocked(edge="input", message=_BLOCK_MESSAGE["input"])
        return item

    async def _cleaned(self, ctx: RunContext[object], text: str) -> str:
        """`text` as the guard chain leaves it; a block, a retry and an approval raise."""
        verdict, _ = await self._screen(ctx, text)
        return text if verdict.action == "allow" else str(verdict.replacement)


def _is_multimodal(content: PromptContent) -> bool:
    """A prompt of several parts - not plain text, and not a background task's result."""
    return not isinstance(content, str) and get_background_completion(content) is None


_TEXT_TYPES = frozenset(
    {
        "application/json",
        "application/xml",
        "application/yaml",
        "application/x-yaml",
        "application/toml",
        "application/javascript",
        "application/x-ndjson",
        "application/sql",
        "application/graphql",
        "application/x-sh",
    }
)
"""Media types outside `text/*` whose bytes are text a model reads as written."""


def _is_text(media_type: str) -> bool:
    """Whether an inline file is text a person could have written a key into."""
    kind = media_type.split(";", 1)[0].strip().lower()
    return (
        kind.startswith("text/") or kind in _TEXT_TYPES or kind.endswith(("+json", "+xml", "+yaml"))
    )


def _text(item: UserContent) -> str | None:
    """The text a prompt part carries, or `None` for a part that is not text."""
    if isinstance(item, str):
        return item
    if isinstance(item, TextContent):
        return item.content
    if isinstance(item, BinaryContent) and _is_text(item.media_type):
        try:
            return item.data.decode(_charset(item.media_type))
        except UnicodeError as error:
            raise _unreadable() from error
    return None


def _encoded(text: str, item: BinaryContent) -> bytes:
    """A redacted inline file's text, in the character set the file declares."""
    try:
        return text.encode(_charset(item.media_type))
    except UnicodeError as error:
        raise _unreadable() from error


_MODEL_CHARSETS = frozenset({"utf-8", "ascii"})
"""The character sets an inline file is screened in: the ones a model reads it in.

Model adapters send an inline text file's bytes decoded as UTF-8 whatever its
media type declares, so a file in any other set would be screened as text the
model is never sent - a key in UTF-16 reads as no key at all.
"""


def _charset(media_type: str) -> str:
    """The character set a text file declares, UTF-8 when none; one a model does not read blocks."""
    declared = "utf-8"
    for parameter in media_type.split(";")[1:]:
        name, _, value = parameter.partition("=")
        if name.strip().lower() == "charset" and (value := value.strip().strip('"')):
            declared = value
    try:
        charset = codecs.lookup(declared).name
    except LookupError as error:
        raise _unreadable() from error
    if charset not in _MODEL_CHARSETS:
        raise _unreadable()
    return charset


def _unreadable() -> GuardrailBlocked:
    """The refusal of an inline text file the guard cannot read as the model does."""
    logger.info("Guardrail blocked a run at the input edge: an unreadable inline text file")
    return GuardrailBlocked(
        edge="input",
        message=f"{_BLOCK_MESSAGE['input']} An attached text file is not valid UTF-8 "
        "text, or declares a character set other than UTF-8.",
    )


def _texts(content: PromptContent) -> list[str]:
    """The text parts of a prompt, in order."""
    if isinstance(content, str):
        return [content]
    return [text for item in content if (text := _text(item)) is not None]


def _screened_texts(content: PromptContent) -> list[str]:
    """Everything of a prompt the guard screens, in order: its text and its links."""
    if isinstance(content, str):
        return [content]
    texts: list[str] = []
    for item in content:
        if isinstance(item, FileUrl):
            texts.append(item.url)
        elif (text := _text(item)) is not None:
            texts.append(text)
    return texts


def _text_of(content: PromptContent) -> str:
    """The text parts of a screened prompt, joined, for the redaction's trace span."""
    return "\n".join(_texts(content))


def _resumed_prompt_parts(messages: Sequence[ModelMessage]) -> list[UserPromptPart]:
    """Every prompt part of the latest request in the run's history that has one."""
    # The caller has counted more than one, so there is such a request.
    return next(
        found
        for message in reversed(messages)
        if (found := [part for part in message.parts if isinstance(part, UserPromptPart)])
    )


def input_screen(config: GuardrailsConfig | None = None) -> TextDetector:
    """The input edge's detector, for words that reach the model past the first message.

    What a person adds while the agent works is appended from the second request
    on, where the harness's input guardrail no longer looks - so the steer is
    screened with the same detector before it is appended. Every question is
    cleared of secrets, so there is always one: with no guardrail, `config` is
    `None` and that is all it does.
    """
    config = config or GuardrailsConfig()
    keywords = _keywords(config.blocked_keywords_in)
    return _chain(
        _redactors(
            redact_secrets_on=True,
            redact_pii_on=config.redact_pii_in,
            phone_regions=parse_phone_regions(config.phone_regions),
        ),
        blocked_keywords(keywords) if keywords else None,
        edge="input",
    )


def output_screen(config: GuardrailsConfig) -> ScreenedStream | None:
    """The stream screen this configuration's output check runs, or `None` without one.

    One builder for the agent's own stream and for its delegates' (agenticos#2000):
    a delegate's text streams to the same reader as the agent's, so the agent's
    output check holds it to the same rule.
    """
    phone_regions = parse_phone_regions(config.phone_regions)
    keywords = _keywords(config.blocked_keywords_out)
    detector = _edge_detector(
        redact_secrets_on=config.redact_secrets_out,
        redact_pii_on=config.redact_pii_out,
        phone_regions=phone_regions,
        keywords=keywords,
        edge="output",
    )
    if detector is None:
        return None
    return ScreenedStream(
        screen=detector,
        fits=(
            (lambda text: phone_text_error(text, phone_regions) is None)
            if config.redact_pii_out
            else None
        ),
        tail_chars=max([_BOUNDARY_CHARS, *(len(term) for term in keywords)]),
    )


def tool_args_screen(config: GuardrailsConfig) -> TextDetector | None:
    """Screen structured arguments, including native structured helper outputs."""
    return _edge_detector(
        redact_secrets_on=config.redact_secrets_args,
        redact_pii_on=config.redact_pii_args,
        phone_regions=parse_phone_regions(config.phone_regions),
        keywords=_keywords(config.blocked_keywords_args),
        edge="tool_args",
    )


ANSWER_MARKUP_FIELDS = frozenset({"content", "new"})
"""Fields of an answer tool that hold a drawing's or page's source."""

ANSWER_SKIPPED_FIELDS = frozenset({"source", "path", "visual_id", "bindings", "actions", "old"})
"""Fields of an answer tool that name something rather than say it."""


def secrets_screen() -> ScreenedPrompt:
    """The input edge of an agent with no guardrail: its questions cleared of secrets."""
    return ScreenedPrompt(guard=input_screen())


def build_guardrails(
    config: GuardrailsConfig, *, answer_tools: frozenset[str] = frozenset()
) -> CombinedCapability[object]:
    """The harness capabilities this configuration asks for, combined into one.

    One capability per configured edge, wrapped in a `CombinedCapability` so a
    single binding attaches all of them. The output edge brings a second,
    :class:`ScreenedStream`, sharing its detector: the guardrail screens the answer
    the run ends with and the stream screen what a surface shows while it is
    written, and neither is safe without the other. `answer_tools` names the tools
    whose arguments are what the person is shown, such as a draft or a drawing: with the
    output edge on, a call to one is screened by the same detector as the text.
    The input edge is always there: a question is cleared of secrets whatever else
    is configured.
    """
    edges: list[AbstractCapability[object]] = [ScreenedPrompt(guard=input_screen(config))]
    phone_regions = parse_phone_regions(config.phone_regions)

    stream = output_screen(config)
    if stream is not None:
        edges.append(OutputGuardrail(guard=for_text(stream.screen, on_other="allow")))
        edges.append(stream)
        if answer_tools:
            edges.append(
                ScreenedToolArgs(
                    screen=stream.screen,
                    tools=answer_tools,
                    markup=ANSWER_MARKUP_FIELDS,
                    skip=ANSWER_SKIPPED_FIELDS,
                )
            )

    tool_detector = _edge_detector(
        redact_secrets_on=config.redact_secrets_tool,
        redact_pii_on=config.redact_pii_tool,
        phone_regions=phone_regions,
        keywords=_keywords(config.blocked_keywords_tool),
        edge="tool_result",
    )
    if tool_detector is not None:
        edges.append(
            ToolGuardrail(result_guard=for_tool_result_text(tool_detector, on_other="allow"))
        )

    args_detector = tool_args_screen(config)
    if args_detector is not None:
        edges.append(ScreenedToolArgs(screen=args_detector))

    return CombinedCapability(capabilities=edges)


@dataclass(frozen=True)
class TranscriptScreens:
    """The input and output detectors, for a voice call's transcripts (#54).

    A call has no model request for the input and output edges to wrap - audio
    goes straight to the provider - so the same detectors read the transcripts
    instead: the caller's words as the input edge, the agent's as the output
    edge. What is spoken cannot be unsaid; a block interrupts the agent and is
    recorded, and the saved text is the screened text. The tool-result edge is
    unchanged: `ToolGuardrail` runs in a session, so a tool result is still
    blocked strictly before the model sees it.
    """

    caller: TextDetector | None
    agent: TextDetector | None


def transcript_screens(config: GuardrailsConfig) -> TranscriptScreens:
    """The input edge as the caller's screen and the output edge as the agent's."""
    phone_regions = parse_phone_regions(config.phone_regions)
    return TranscriptScreens(
        caller=_edge_detector(
            redact_secrets_on=True,
            redact_pii_on=config.redact_pii_in,
            phone_regions=phone_regions,
            keywords=_keywords(config.blocked_keywords_in),
            edge="input",
        ),
        agent=_edge_detector(
            redact_secrets_on=config.redact_secrets_out,
            redact_pii_on=config.redact_pii_out,
            phone_regions=phone_regions,
            keywords=_keywords(config.blocked_keywords_out),
            edge="output",
        ),
    )
