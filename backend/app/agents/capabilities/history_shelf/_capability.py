"""Setting earlier tool calls aside: when a network filter refuses the history, or when it grows too big.

**Why calls.** In an agent's history the bulk, and the risk, is what its tools were
given and gave back: scripts, shell commands, file contents, query results. A web
application firewall in front of a model gateway matches exactly that kind of text
("`); curl -sL `" in a command run three turns ago was enough), and it only reads
the first part of a body - so a conversation works for hours and then refuses
every request once the history's cut point slides an old command into that part.
Starting a new conversation fixed it, which is not an answer a customer should get.

**What is done.** A call is set aside the way `ClearToolResults` clears one, with
its inputs too: its arguments become `{}` and its result one line naming the call.
The pairing stays valid, the note carries no text of the original, and the
original stays readable through `recall_tool_call` - from memory for a call set
aside in this run, from the transcript for an earlier one. Nothing is summarised,
so nothing costs a model request.

**When.**

- A request a filter refused (`app.agents.proxy_block`): the request is sent again
  on the same step, which the model never sees. First with every call and every
  reasoning part of earlier turns set aside, then with all of them set aside, and
  last with the messages and replies of earlier turns set aside too. A model's
  reasoning repeats the command it is about to run, so it goes with the calls. A
  step that would send the same history again is skipped. A refusal after the last
  step means what is left - the instructions, the latest message, the current
  turn's own words - is what the filter matches, and the run stops with a sentence
  saying so. Because the set-aside history is what the run stores, the next turn
  starts from it and is not refused for the same content again.
- A history past `trigger_tokens`: every call older than the last `keep_turns`
  completed turns is set aside before the request is sent. A summary, if the
  `compaction` capability is bound, comes after, and only when this was not enough.

**Not done.** Content is never disguised to get past a filter: a filter is somebody
else's security control. What it refuses is simply not sent.
"""

import logging
import time
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability, CompactionRequest, CompactionResult
from pydantic_ai.exceptions import RetryModelRequest
from pydantic_ai.messages import (
    ERROR_OUTCOMES,
    CompactionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ModelResponsePart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.toolsets import AbstractToolset
from pydantic_ai_harness.compaction import ClearToolResults, estimate_context_tokens

# Private to the harness: `pydantic_ai_harness.compaction` does not export these yet,
# so a harness release can move or rename them. Check this import on every upgrade,
# and switch to the public module once it exports them.
from pydantic_ai_harness.compaction._handler import (
    handler_result,
    latest_compaction,
    split_standing_prompt,
    with_part,
)

from app.agents.capabilities.history_shelf._toolset import (
    RECALL_TOOL_NAME,
    HistoryShelfToolset,
    ShelvedCall,
    refused_pointer,
)
from app.agents.compaction_events import CompactionEvent
from app.agents.failures import filtered_request_summary
from app.agents.proxy_block import ProxyBlock, proxy_block
from app.core.exceptions import AppException
from app.services.transcript import tool_failure_notice

__all__ = [
    "FILTERED_REASON",
    "RECOVERIES_PER_RUN",
    "RECOVERIES_PER_WINDOW",
    "RECOVERY_WINDOW_SECONDS",
    "SHELF_HANDLER",
    "THRESHOLD_REASON",
    "HistoryShelf",
    "RecoveryBudget",
    "RequestFilteredError",
    "pointer",
    "refused_pointer",
]

logger = logging.getLogger(__name__)

SHELF_HANDLER = "history_shelf"
FILTERED_REASON = "request_filtered"
THRESHOLD_REASON = "threshold"

RECOVERIES_PER_RUN: Final = 6
"""At most this many filtered requests one run sends again.

A model that keeps producing what the filter matches - the task asks for exactly
that command - would otherwise spend the whole process's budget on one turn."""

RECOVERIES_PER_WINDOW: Final = 20
RECOVERY_WINDOW_SECONDS: Final = 300.0
"""At most this many filtered requests are sent again per process in the window.

A filter that keeps matching is also a filter keeping score, and some block the
caller's address after enough hits. Past the budget a refusal is reported at once,
the way it was before this capability, until the window moves on."""


def pointer(part: ToolReturnPart) -> str:
    """What a set-aside call's result reads as: which call it was, never what it said.

    Deterministic, so every later request sends the same bytes and is cached in
    turn. Free of the original on purpose: the note goes through the same filter.
    """
    return (
        f"[Set aside: the arguments and result of this {part.tool_name} call are not "
        f'shown. Call {RECALL_TOOL_NAME} with call_id "{part.tool_call_id}" if you need them.]'
    )


REASONING_PLACEHOLDER: Final = "[Set aside: this reasoning is not shown.]"
"""What a set-aside reasoning part reads as. The part stays, so a provider that
expects reasoning back next to a tool call still gets one."""

REPLY_PLACEHOLDER: Final = (
    "[Set aside: this earlier reply is not shown. A network filter in front of the model "
    "provider refused a request carrying it or a message next to it.]"
)
"""What an earlier turn's reply reads as once the last step of the ladder set it aside."""

MESSAGE_PLACEHOLDER: Final = (
    "[Set aside: this earlier message is not shown. A network filter in front of the model "
    "provider refused a request carrying it or a message next to it.]"
)
"""What an earlier turn's message reads as once the last step of the ladder set it aside."""

SET_ASIDE_NOTE: Final = "Parts of the earlier conversation were set aside; they are not shown."
"""The note marking a history whose only change is reasoning or words set aside."""


class RequestFilteredError(AppException):
    """A filter refused the request after every earlier call was set aside."""

    code = "REQUEST_FILTERED"
    status_code = 502

    def __init__(self, block: ProxyBlock) -> None:
        super().__init__(
            message=filtered_request_summary(block),
            details={"code": FILTERED_REASON, "ray_id": block.ray_id},
        )


@dataclass
class RecoveryBudget:
    """How many filtered requests this process may still send again, in a sliding window."""

    limit: int = RECOVERIES_PER_WINDOW
    window_seconds: float = RECOVERY_WINDOW_SECONDS
    _spent: deque[float] = field(default_factory=deque)

    def take(self, now: float) -> bool:
        """Spend one resend at `now`, or answer `False` when the window has none left."""
        while self._spent and now - self._spent[0] >= self.window_seconds:
            self._spent.popleft()
        if len(self._spent) >= self.limit:
            return False
        self._spent.append(now)
        return True


_BUDGET = RecoveryBudget()


@dataclass(frozen=True)
class _Shelving:
    """One setting-aside a request asked for: why, and how much of the history it spares."""

    reason: str
    keep_turns: int | None = None
    keep_pairs: int = 0
    reasoning: bool = False
    """Whether reasoning goes too: that of earlier turns with `keep_turns=0`, else all of it."""
    words: bool = False
    """Whether earlier turns' messages and replies go too; the latest message always stays."""


_LADDER: Final = (
    _Shelving(FILTERED_REASON, keep_turns=0, reasoning=True),
    _Shelving(FILTERED_REASON, keep_pairs=0, reasoning=True),
    _Shelving(FILTERED_REASON, keep_pairs=0, reasoning=True, words=True),
)
"""What each resend of a refused request sets aside: earlier turns' calls and reasoning, then all."""

RECENT_CALLS_KEPT: Final = 3
"""Calls a threshold keeps whole when keeping whole turns sets nothing aside.

One long working turn - a slide deck built over forty tool calls - is a whole
history in itself, and keeping the latest turn whole would leave nothing to set
aside, handing every threshold to the summary that costs a model call. The
recent calls are what the next step reads; the rest stay a pointer away."""


@dataclass
class HistoryShelf(AbstractCapability[Any]):
    """Sets earlier tool calls aside, readable back by id, so a history stays sendable and small.

    ```python
    from pydantic_ai import Agent
    from app.agents.capabilities.history_shelf import HistoryShelf

    agent = Agent('openai:gpt-5', capabilities=[HistoryShelf(trigger_tokens=200_000)])
    ```
    """

    recover_filtered_requests: bool = True
    trigger_tokens: int | None = None
    keep_turns: int = 1
    budget: RecoveryBudget = field(default_factory=lambda: _BUDGET, repr=False)

    _resends: int = field(default=0, init=False, repr=False)
    _run_resends: int = field(default=0, init=False, repr=False)
    _pending: _Shelving | None = field(default=None, init=False, repr=False)
    _shelved: dict[str, ShelvedCall] = field(default_factory=dict, init=False, repr=False)
    _toolset: AbstractToolset[Any] | None = field(
        default=None, init=False, repr=False, compare=False
    )

    async def for_run(self, ctx: RunContext[Any]) -> HistoryShelf:
        """A shelf of its own for each run: an agent run twice, as a delegate is, must
        not spend another run's resends or read back its calls."""
        return replace(self)

    def get_toolset(self) -> AbstractToolset[Any]:
        """`recall_tool_call`, reading this run's set-aside calls first."""
        if self._toolset is None:
            self._toolset = HistoryShelfToolset(self._shelved)
        return self._toolset

    @property
    def shelved(self) -> Mapping[str, ShelvedCall]:
        """The calls this run set aside, by id, as they were."""
        return self._shelved

    async def after_model_request(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        """An answered request ends a refusal: a later one in the run climbs the ladder afresh."""
        self._resends = 0
        return response

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Ask for the setting-aside a refusal or the history's size calls for."""
        if self._pending is None and self.trigger_tokens is not None:
            size = estimate_context_tokens(
                ctx.messages, model_request_parameters=request_context.model_request_parameters
            )
            if size > self.trigger_tokens:
                self._pending = _Shelving(THRESHOLD_REASON, keep_turns=self.keep_turns)
        if self._pending is not None:
            ctx.request_compaction(reason=self._pending.reason, capability=self)
        return request_context

    async def compact_history(
        self, ctx: RunContext[Any], request: CompactionRequest
    ) -> CompactionResult | None:
        """Set aside what the pending request asked for, or decline when none is pending."""
        pending, self._pending = self._pending, None
        if pending is None:
            return None
        before = _calls(request.messages)
        result = await _shelve(ctx, request, pending)
        while result is None and pending.reason == FILTERED_REASON and self._resends < len(_LADDER):
            # Sending the same history again would be refused again: take the next step now.
            pending = _LADDER[self._resends]
            self._resends += 1
            result = await _shelve(ctx, request, pending)
        if result is None and pending.reason == THRESHOLD_REASON:
            # The latest turn holds every call there is: keep its newest instead.
            result = await _shelve(
                ctx, request, _Shelving(THRESHOLD_REASON, keep_pairs=RECENT_CALLS_KEPT)
            )
        if result is None:
            return None
        after = _calls(result.messages)
        refused = pending.reason == FILTERED_REASON
        shelved = {
            call_id: replace(call, refused=refused)
            for call_id, call in before.items()
            if after.get(call_id) != call
        }
        self._shelved.update(shelved)
        await _tell(ctx, pending.reason, len(shelved))
        return result

    async def on_model_request_error(
        self, ctx: RunContext[Any], *, request_context: ModelRequestContext, error: Exception
    ) -> ModelResponse:
        """Send a filtered request again with less of the history, or stop with a sentence that says why."""
        block = proxy_block(error)
        if block is None or not self.recover_filtered_requests:
            raise error
        conversation = getattr(ctx.deps, "conversation_id", None)
        if self._resends >= len(_LADDER):
            logger.warning(
                "Request still filtered with every tool call set aside",
                extra={"conversation_id": str(conversation), "ray_id": block.ray_id},
            )
            raise RequestFilteredError(block) from error
        if self._run_resends >= RECOVERIES_PER_RUN:
            logger.warning(
                "Request still filtered after this run's resends; reporting the refusal",
                extra={"conversation_id": str(conversation), "ray_id": block.ray_id},
            )
            raise RequestFilteredError(block) from error
        if not self.budget.take(time.monotonic()):
            logger.error(
                "Filtered-request resends exhausted for this process; reporting the refusal",
                extra={"conversation_id": str(conversation), "ray_id": block.ray_id},
            )
            raise RequestFilteredError(block) from error
        self._pending = _LADDER[self._resends]
        self._resends += 1
        self._run_resends += 1
        logger.warning(
            "Request filtered in front of the model provider; sending it again with tool calls set aside",
            extra={
                "conversation_id": str(conversation),
                "ray_id": block.ray_id,
                "attempt": self._resends,
            },
        )
        raise RetryModelRequest()


async def _shelve(
    ctx: RunContext[Any], request: CompactionRequest, shelving: _Shelving
) -> CompactionResult | None:
    """The history with what `shelving` asks set aside, or `None` when that changes nothing."""
    result = await _clear(ctx, request, shelving)
    if not shelving.reasoning:
        return result
    messages = result.messages if result is not None else request.messages
    start = _current_turn_start(messages) if shelving.keep_turns == 0 else len(messages)
    stripped, changed = _without_reasoning(messages, start)
    if shelving.words:
        stripped, said = _without_words(stripped, _current_turn_start(stripped))
        changed = changed or said
    if not changed:
        return result
    if result is not None:
        return handler_result(
            result.handler,
            request,
            stripped,
            result.part,
            usage=result.usage,
            metadata=result.metadata,
        )
    marked = _with_note(stripped)
    if marked is None:
        return None
    compacted, part = marked
    return handler_result(SHELF_HANDLER, request, compacted, part)


def _current_turn_start(messages: Sequence[ModelMessage]) -> int:
    """The index of the request holding the latest user prompt: where the current turn starts."""
    for index in reversed(range(len(messages))):
        message = messages[index]
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            return index
    return 0


def _without_reasoning(
    messages: Sequence[ModelMessage], end: int
) -> tuple[list[ModelMessage], bool]:
    """`messages` with the reasoning of every response before `end` set aside, and whether any was."""
    out: list[ModelMessage] = []
    changed = False
    for index, message in enumerate(messages):
        if index < end and isinstance(message, ModelResponse):
            parts = [
                _set_aside_reasoning(part)
                if isinstance(part, ThinkingPart)
                and part.content
                and part.content != REASONING_PLACEHOLDER
                else part
                for part in message.parts
            ]
            if any(new is not old for new, old in zip(parts, message.parts, strict=True)):
                changed = True
                message = replace(message, parts=parts)
        out.append(message)
    return out, changed


def _set_aside_reasoning(part: ThinkingPart) -> ThinkingPart:
    """`part` with a placeholder for its text.

    A signature vouches for the text it came with, so it goes too. An OpenAI
    reasoning item is the exception: its signature is the encrypted reasoning
    itself, apart from the summary replaced here, and OpenAI refuses the item
    without it.
    """
    encrypted = (part.id or "").startswith("rs_")
    return replace(
        part, content=REASONING_PLACEHOLDER, signature=part.signature if encrypted else None
    )


def _without_words(messages: Sequence[ModelMessage], end: int) -> tuple[list[ModelMessage], bool]:
    """`messages` with the text of every message and reply before `end` set aside, and whether any was.

    A model's reply can repeat the command the filter matches in prose, and a
    message can carry it as the person wrote it; either left in makes every later
    turn of the conversation refused. The person still sees both in the transcript.
    """
    out: list[ModelMessage] = []
    changed = False
    for index, message in enumerate(messages):
        if index < end:
            rebuilt = _set_aside_words(message)
            if rebuilt is not message:
                changed = True
                message = rebuilt
        out.append(message)
    return out, changed


def _set_aside_words(message: ModelMessage) -> ModelMessage:
    """`message` with its text replaced by a placeholder, or `message` itself when it has none left."""
    if isinstance(message, ModelResponse):
        parts: list[Any] = [
            replace(part, content=REPLY_PLACEHOLDER)
            if isinstance(part, TextPart) and part.content != REPLY_PLACEHOLDER
            else part
            for part in message.parts
        ]
    else:
        parts = [
            replace(part, content=_placeholder_content(part.content))
            if isinstance(part, UserPromptPart)
            and _placeholder_content(part.content) != part.content
            else part
            for part in message.parts
        ]
    if all(new is old for new, old in zip(parts, message.parts, strict=True)):
        return message
    return replace(message, parts=parts)


def _placeholder_content(content: Any) -> Any:
    """A message's content with its text set aside and anything else, an image say, kept."""
    if isinstance(content, str):
        return MESSAGE_PLACEHOLDER
    return [MESSAGE_PLACEHOLDER if isinstance(item, str) else item for item in content]


def _with_note(
    messages: list[ModelMessage],
) -> tuple[list[ModelMessage], CompactionPart] | None:
    """`messages` marked as compacted by a note, which takes the latest compaction's place if any."""
    latest = latest_compaction(messages)
    if latest is None:
        part = CompactionPart(content=SET_ASIDE_NOTE, kind="truncation")
        standing, rest = split_standing_prompt(messages)
        return [with_part(standing, part), *rest], part
    index, previous = latest
    holder = messages[index]
    if not isinstance(holder, ModelRequest):
        return None  # a provider's compaction: nothing of ours can go in its place
    text = previous.content or ""
    if not text.endswith(SET_ASIDE_NOTE):
        text = f"{text}\n\n{SET_ASIDE_NOTE}" if text else SET_ASIDE_NOTE
    part = CompactionPart(content=text, kind=previous.kind, metadata=previous.metadata)
    rebuilt = replace(holder, parts=[part if p is previous else p for p in holder.parts])
    return [*messages[:index], rebuilt, *messages[index + 1 :]], part


async def _clear(
    ctx: RunContext[Any], request: CompactionRequest, shelving: _Shelving
) -> CompactionResult | None:
    """The history with what `shelving` spares kept and every other call set aside."""
    clearing: ClearToolResults[Any] = ClearToolResults(
        keep_turns=shelving.keep_turns,
        keep_pairs=shelving.keep_pairs
        if shelving.keep_turns is None
        else ClearToolResults.keep_pairs,
        clear_tool_inputs=True,
        placeholder=refused_pointer if shelving.reason == FILTERED_REASON else pointer,
    )
    return await clearing.compact_history(ctx, request)


def _calls(messages: Sequence[ModelMessage]) -> dict[str, ShelvedCall]:
    """Every tool call in `messages` with its arguments and result, by id."""
    args: dict[str, tuple[str, str]] = {}
    for message in messages:
        if isinstance(message, ModelResponse):
            for part in _tool_calls(message.parts):
                args[part.tool_call_id] = (part.tool_name, part.args_as_json_str())
    calls: dict[str, ShelvedCall] = {}
    for message in messages:
        if not isinstance(message, ModelRequest):
            continue
        for request_part in message.parts:
            if isinstance(request_part, ToolReturnPart) and request_part.tool_call_id in args:
                name, arguments = args[request_part.tool_call_id]
                calls[request_part.tool_call_id] = ShelvedCall(
                    tool_name=name, args=arguments, result=_result(request_part)
                )
    return calls


def _result(part: ToolReturnPart) -> str:
    """The result to read back. A failure is masked as the transcript masks it: the
    vendor's text may carry a credential, and would come back here as a success."""
    return (
        tool_failure_notice(part) if part.outcome in ERROR_OUTCOMES else part.model_response_str()
    )


def _tool_calls(parts: Sequence[ModelResponsePart]) -> list[ToolCallPart]:
    return [part for part in parts if isinstance(part, ToolCallPart)]


async def _tell(ctx: RunContext[Any], reason: str, count: int) -> None:
    """Say on the surface showing the run that calls were set aside, and why."""
    sink = getattr(ctx.deps, "on_compaction", None)
    if sink is not None:
        await sink(CompactionEvent(kind="history_shelved", reason=reason, calls_shelved=count))
