"""What the people using an agent see of the tools its author hid from them.

A binding's `tool_overrides.<tool id>.ui_visibility` follows Pydantic AI's
`ToolUIVisibility`, and every person-facing surface applies it through this
module, so the rule is stated once:

- `public` (or unset): the call and its result.
- `redacted`: the call with its arguments; the result becomes
  :data:`REDACTED_RESULT`, and nothing derived from the result (an MCP Apps page,
  source links) is sent.
- `private`: nothing at all - no name, no arguments, no result, no step.

A delegation is the call that opened it: what the delegate said and did is that
call's result, hidden as its result is (:func:`view_delegation_frame`).

A private call that waited for an approval or an answer is shown redacted: the
person asked to decide had to see the call. Whoever may view the agent's
configuration (`AgentRegistry.may_view_configuration`) sees every call whole,
stamped with its visibility; that reader already sees the run's full messages in
its manifest. The stored history always keeps the whole result, because the
model has to read what its tools returned.

Every function here is pure: the caller decides who is reading.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Final, Literal, TypedDict, cast

from pydantic_ai.tools import ToolUIVisibility

from app.db.models.conversation import ScriptCallEntry, ScriptCalls
from app.schemas.agent import AgentRunResult
from app.schemas.conversation import ToolCallRead

REDACTED_RESULT: Final = "[REDACTED]"
"""What a redacted call shows in place of its result, as Pydantic AI's adapters send it."""

TOOL_FRAMES: Final = frozenset(
    {
        "part_start",
        "tool_call_delta",
        "tool_call",
        "tool_result",
        "subagent_tool_call",
        "subagent_tool_result",
    }
)
"""The frames that describe one tool call, each stamped with the call's visibility."""

HIDDEN_CALL_FRAMES: Final = TOOL_FRAMES | {"run_answer_result"}
"""Every frame :func:`view_frame` may narrow."""

NAMED_ON_A_CARD: Final = "named_on_a_card"
"""Marks a `tool_call` frame sent again for a private call once its approval card
named it: news only to a reader the first frame was kept from."""

DELEGATION_FRAMES: Final = frozenset(
    {
        "subagent_start",
        "subagent_text_delta",
        "subagent_thinking_delta",
        "subagent_tool_call",
        "subagent_tool_result",
        "subagent_awaiting_approval",
        "subagent_complete",
    }
)
"""The frames of one delegation, each stamped with the visibility of the call that opened it."""

_DELEGATION_WORK: Final = frozenset(
    {
        "subagent_text_delta",
        "subagent_thinking_delta",
        "subagent_tool_call",
        "subagent_tool_result",
    }
)
"""What a delegate did and said: the result of the call that delegated to it."""

_RESULT_DERIVED: Final = ("mcp_app", "sources")
"""What a `tool_result` frame carries that was read out of the result."""

type Shown = Literal["redacted", "private"] | None
"""A visibility as a surface applies it: `None` is public."""


def shown_as(visibility: object, *, deferred: bool = False) -> Shown:
    """The visibility a surface applies, from a stored or streamed stamp.

    Anything that is not `redacted` or `private` - a missing stamp, a row written
    before stamps existed, `public` - is public. A private call that waited on a
    person is shown redacted.
    """
    if visibility == "redacted":
        return "redacted"
    if visibility == "private":
        return "redacted" if deferred else "private"
    return None


def stamp(visibility: ToolUIVisibility | None, agent_id: object) -> dict[str, str]:
    """The keys a tool frame carries so each reader's socket can filter it.

    Nothing for a public call. A hidden one names its agent, which decides who
    may still see it whole.
    """
    shown = shown_as(visibility)
    if shown is None:
        return {}
    return {"ui_visibility": shown, "agent_id": str(agent_id)}


class DelegationStamp(TypedDict, total=False):
    """The keys a delegation's frames carry when the call that opened it is hidden."""

    delegation_visibility: Literal["redacted", "private"]
    delegation_agent_id: str


def delegation_stamp(visibility: ToolUIVisibility | None, agent_id: object) -> DelegationStamp:
    """The keys every frame of a delegation carries when the call that opened it is hidden.

    Kept apart from :func:`stamp`: a delegate's own tool calls carry their own
    visibility, which the delegate's author set, not the delegating agent's.
    """
    shown = shown_as(visibility)
    if shown is None:
        return DelegationStamp()
    return DelegationStamp(delegation_visibility=shown, delegation_agent_id=str(agent_id))


def nested_stamp(enclosing: DelegationStamp, own: DelegationStamp) -> DelegationStamp:
    """The stamp of a delegation opened inside another one.

    Inside a hidden delegation, everything is the enclosing delegate's work,
    including the start of a nested one, so it is private to the enclosing
    delegation's author whatever the nested call's own setting.
    """
    agent_id = enclosing.get("delegation_agent_id")
    if agent_id is None:
        return own
    return DelegationStamp(delegation_visibility="private", delegation_agent_id=agent_id)


def hides_calls(result: AgentRunResult) -> bool:
    """Whether a run result holds a call its agent hides from some readers."""
    return any(step.ui_visibility for step in result.steps) or any(
        call.ui_visibility for call in result.settled
    )


def result_stamp(result: AgentRunResult, agent_id: object) -> dict[str, str]:
    """What a frame carrying this run result needs for each reader's socket to filter it."""
    return {"agent_id": str(agent_id)} if hides_calls(result) else {}


def view_frame(kind: str, payload: object, *, may_see_hidden: bool) -> object | None:
    """One frame as this reader may see it; `None` when they may not see it at all.

    `run_answer_result` carries a continuation's steps, filtered like a run
    result's. A frame of any other kind passes unchanged.
    """
    if not isinstance(payload, dict):
        return payload
    data = cast(dict[str, Any], payload)
    if data.get(NAMED_ON_A_CARD) is True:
        if may_see_hidden:
            return None
        return {key: value for key, value in data.items() if key != NAMED_ON_A_CARD}
    if may_see_hidden:
        return payload
    if kind == "run_answer_result":
        result = data.get("result")
        if not isinstance(result, dict):
            return payload
        return {**data, "result": _view_result_dict(cast(dict[str, Any], result))}
    if kind not in TOOL_FRAMES:
        return payload
    shown = shown_as(data.get("ui_visibility"))
    if shown == "private":
        return None
    if shown == "redacted" and kind == "tool_result":
        return _redacted(data, "content")
    return payload


def view_delegation_frame(kind: str, payload: object, *, may_see_hidden: bool) -> object | None:
    """One delegation frame as this reader may see it; `None` when they may not see it.

    A private delegation shows nothing. A redacted one shows that it started, what
    it was asked and how it ended, but nothing the delegate said or did, nor why
    it failed.
    """
    if may_see_hidden or not isinstance(payload, dict) or kind not in DELEGATION_FRAMES:
        return payload
    data = cast(dict[str, Any], payload)
    shown = shown_as(data.get("delegation_visibility"))
    if shown == "private" or (shown == "redacted" and kind in _DELEGATION_WORK):
        return None
    if shown == "redacted" and kind == "subagent_complete":
        return {key: value for key, value in data.items() if key != "error"}
    return payload


def view_tool_calls(calls: Iterable[ToolCallRead], *, may_see_hidden: bool) -> list[ToolCallRead]:
    """A transcript's stored calls as this reader may see them."""
    if may_see_hidden:
        return list(calls)
    shown: list[ToolCallRead] = []
    for call in calls:
        visibility = shown_as(call.ui_visibility)
        if visibility == "private":
            continue
        if visibility == "redacted":
            call = call.model_copy(
                update={"result": None if call.result is None else REDACTED_RESULT, "mcp_app": None}
            )
        shown.append(call)
    return shown


def view_run_result(result: AgentRunResult, *, may_see_hidden: bool) -> AgentRunResult:
    """A continuation's steps, and what its inherited calls returned, as this reader may see them."""
    if may_see_hidden:
        return result
    return AgentRunResult.model_validate(_view_result_dict(result.model_dump(mode="json")))


def view_script_calls(record: ScriptCalls | None) -> ScriptCalls | None:
    """What a `run_code` script called, for a reader who may not see hidden calls."""
    if record is None:
        return None
    calls: list[ScriptCallEntry] = []
    for entry in record["calls"]:
        shown = shown_as(entry.get("ui_visibility"))
        if shown == "private":
            continue
        calls.append({**entry, "result": REDACTED_RESULT} if shown == "redacted" else entry)
    return {"calls": calls, "omitted": record["omitted"]}


def view_exported_call(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """One tool call of a person's data export; `None` when it is left out.

    The export is the person's own copy of what they were shown, so it is read
    as everyone but the agent's author reads it, whoever downloads it.
    """
    shown = shown_as(row.get("ui_visibility"))
    if shown == "private":
        return None
    exported = dict(row)
    if shown == "redacted" and exported.get("result") is not None:
        exported["result"] = REDACTED_RESULT
    if isinstance(exported.get("script_calls"), dict):
        exported["script_calls"] = view_script_calls(cast(ScriptCalls, exported["script_calls"]))
    return exported


def _view_result_dict(result: dict[str, Any]) -> dict[str, Any]:
    waiting = {
        waits.get("tool_call_id")
        for waits in [*(result.get("parked") or []), *(result.get("questions") or [])]
    }
    steps: list[dict[str, Any]] = []
    for step in result.get("steps") or []:
        shown = shown_as(step.get("ui_visibility"), deferred=step.get("tool_call_id") in waiting)
        if shown == "private":
            continue
        steps.append(_redacted(step, "result") if shown == "redacted" else step)
    settled: list[dict[str, Any]] = []
    for call in result.get("settled") or []:
        shown = shown_as(call.get("ui_visibility"), deferred=True)
        settled.append(_redacted(call, "result") if shown == "redacted" else call)
    return {**result, "steps": steps, "settled": settled}


def _redacted(data: Mapping[str, Any], result_key: str) -> dict[str, Any]:
    shown = {key: value for key, value in data.items() if key not in _RESULT_DERIVED}
    if shown.get(result_key) is not None:
        shown[result_key] = REDACTED_RESULT
    return shown
