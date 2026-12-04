"""Packing earlier turns' large tool results, at the moment it costs the cache nothing.

A tool result stays in a conversation's history, so every request of every later
turn sends it again. `pack` replaces a large one, in the copy of the history a
request carries, with a short placeholder: a handle, its size and an excerpt of
its first and last lines. The model reads the rest back through
`read_tool_result`. The history itself, the transcript and the stored checkpoint
keep the whole result.

**When.** Every model asks for prompt caching, and a cached prefix is billed at a
fraction of the input price. Replacing a result moves the prefix from that point
on, so the next request writes the whole tail again at a premium. Done while the
cache is warm that rewrite costs more than the placeholder saves for many turns;
done after the cache has expired, the request writes its prefix anyway and the
saving is free. So a result is packed only once it lies before the latest *cold*
boundary between turns: two runs of the conversation separated by a gap longer
than the provider keeps its cache. A run's own results are never packed, because
there is no boundary inside a run.

**Deterministic.** Which results are packed, the handle and the placeholder are
functions of the history alone, so every request of a turn, and every later turn,
sends the same bytes and the new prefix is cached in turn.

The frontier is its own function so that packing within a run - which needs its
own rule for when a rewrite pays - can supply another without touching
:func:`pack_history`.
"""

import hashlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolReturnPart,
    is_multi_modal_content,
)
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai_harness.tool_output_limits import (
    GREP_TOOL_RESULT_KIND,
    READ_TOOL_NAME,
    READ_TOOL_RESULT_KIND,
)

from app.agents.manifest import PACKED_CHARS

logger = logging.getLogger(__name__)

PACK_PREFIX = "pack/"
"""How a packed result's handle starts, so it never collides with a spill's path."""

EXCERPT_CHARS = 500
"""Characters of whole lines kept from each end of a packed result."""

UNKNOWN_RETENTION = timedelta(hours=1)
"""How long a cache is assumed to live when neither the settings nor the provider say.

Long on purpose: taking a warm cache for a cold one buys the rewrite packing exists
to avoid, while taking a cold one for warm only leaves a result unpacked a while
longer."""

_PAGING_KINDS = frozenset({READ_TOOL_RESULT_KIND.id, GREP_TOOL_RESULT_KIND.id})
"""Results of reading a result back. Packing them would page a pack into another one."""


@dataclass(frozen=True)
class PackedHistory:
    """A request's messages with results packed, and the text behind each new handle."""

    messages: list[ModelMessage]
    handles: dict[str, str]


def cache_retention(model: Model, settings: ModelSettings | None) -> timedelta:
    """How long the provider keeps this request's cached prefix after it was last used."""
    requested = model.resolve_cache_retention(settings)
    if requested is not None:
        return requested
    try:
        default = model.profile.get("default_cache_retention")
    except NotImplementedError:
        # A fallback model resolves its profile per request, so it has none here.
        default = None
    return default or UNKNOWN_RETENTION


def pack_frontier(messages: Sequence[ModelMessage], *, retention: timedelta) -> int:
    """The index of the first message after the latest cold boundary between turns, or 0.

    A boundary is where one message's `run_id` gives way to another's. It is cold
    when the next run's first message was sent longer than `retention` after the
    previous run's last response. A missing `run_id` or timestamp never makes a
    boundary cold: history replayed from a transcript carries neither, and an
    unprovable gap is treated as one the cache survived.
    """
    frontier = 0
    last_response: ModelResponse | None = None
    previous_run: str | None = None
    for index, message in enumerate(messages):
        run = message.run_id
        if (
            run is not None
            and previous_run is not None
            and run != previous_run
            and last_response is not None
            and last_response.run_id == previous_run
            and message.timestamp is not None
            and message.timestamp - last_response.timestamp > retention
        ):
            frontier = index
        if isinstance(message, ModelResponse):
            last_response = message
        previous_run = run
    return frontier


def packable_text(part: ToolReturnPart, render: Callable[[object], str]) -> str | None:
    """The text a result would be read back as, or `None` when it must reach the model as is.

    A failed call, a typed part, a result that pages a pack, and anything carrying
    a file stay whole: the first is what the model recovers from, the second has a
    shape some reader depends on, and the last cannot be read back as text.
    """
    if type(part) is not ToolReturnPart or part.outcome != "success":
        return None
    if part.tool_kind in _PAGING_KINDS:
        return None
    content = part.content
    if isinstance(content, str):
        return content
    items = content if isinstance(content, list) else [content]
    if any(is_multi_modal_content(item) for item in items):
        return None
    return render(content)


def handle_for(part: ToolReturnPart, text: str) -> str:
    """A handle that names this result and nothing else, the same on every request."""
    digest = hashlib.sha256("\0".join((part.tool_name, part.tool_call_id, text)).encode())
    return PACK_PREFIX + digest.hexdigest()[:24]


def placeholder(handle: str, text: str, reader: str = READ_TOOL_NAME) -> str:
    """What the model is sent instead of a packed result: where it is, and its two ends.

    Meant for a text longer than both excerpts together, which `pack_threshold`'s
    floor guarantees; a shorter one would show its lines at both ends.
    """
    head = _whole_lines(text.splitlines(keepends=True), EXCERPT_CHARS)
    tail = _whole_lines(text.splitlines(keepends=True)[::-1], EXCERPT_CHARS, reverse=True)
    omitted = len(text) - len(head) - len(tail)
    return (
        f"[Packed: this result, from an earlier turn, is {len(text):,} characters. Its first "
        f'and last lines are below. Call {reader} with handle "{handle}" to read the '
        "rest: narrow with pattern, page with offset and limit.]\n"
        f"{head.removesuffix(chr(10))}\n"
        f"[... {omitted:,} characters omitted ...]\n"
        f"{tail}"
    )


def _whole_lines(lines: list[str], budget: int, *, reverse: bool = False) -> str:
    """As many whole lines from the start of `lines` as fit, or a clipped first one."""
    kept: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) > budget:
            break
        kept.append(line)
        used += len(line)
    if not kept and lines:
        first = lines[0]
        kept = [first[-budget:] if reverse else first[:budget]]
    return "".join(kept[::-1] if reverse else kept)


def pack_history(
    messages: Sequence[ModelMessage],
    *,
    frontier: int,
    threshold: int,
    render: Callable[[object], str],
    reader: str = READ_TOOL_NAME,
) -> PackedHistory:
    """Replace each result before `frontier` longer than `threshold` with its placeholder.

    Messages and parts are copied with `dataclasses.replace`, never changed in
    place, so the run's history keeps every result whole. Each placeholder part
    carries the characters it saved in its metadata, which the run manifest
    records per request.
    """
    packed: list[ModelMessage] = list(messages)
    handles: dict[str, str] = {}
    for index in range(frontier):
        message = messages[index]
        if not isinstance(message, ModelRequest):
            continue
        parts = list(message.parts)
        changed = False
        for position, part in enumerate(parts):
            if not isinstance(part, ToolReturnPart):
                continue
            try:
                text = packable_text(part, render)
            except TypeError, ValueError:
                # A result that cannot be rendered as text goes out whole: packing
                # is a saving, and losing a result to save tokens is not one.
                logger.warning("Could not pack the result of %s", part.tool_name, exc_info=True)
                continue
            if text is None or len(text) <= threshold:
                continue
            handle = handle_for(part, text)
            shorter = placeholder(handle, text, reader)
            metadata = part.metadata if isinstance(part.metadata, dict) else {}
            parts[position] = replace(
                part,
                content=shorter,
                metadata={**metadata, PACKED_CHARS: len(text) - len(shorter)},
            )
            handles[handle] = text
            changed = True
        if changed:
            packed[index] = replace(message, parts=parts)
    return PackedHistory(packed, handles)
