"""One turn, as frames, for every socket that shows an answer arriving.

There were two of these. The dashboard's chat iterated the agent's graph and sent
nine kinds of frame; the embedded widget awaited the whole answer and sent one -
so a hosted page showed a lump of text after thirty seconds of nothing, and it
showed it for that reason rather than because a public socket cannot carry more.
Two loops over one transport is two protocols, and the second one always loses:
it was the surface that forgot `message_history`, and it would have been the
surface that forgot the next thing too.

So the loop lives here and the surfaces differ only in **where a frame goes**.
`FrameSink` is that difference: the dashboard sends every frame to the member who
is watching, and a public surface passes one that drops what its operator has not
agreed to show. Filtering at the sink rather than in a renderer is the whole
point of that shape - `show_thinking: false` has to mean the reasoning never left
the server, because hidden in CSS it is an agent's reasoning sitting in a
stranger's devtools.

What is *not* here is anything a surface owns: persistence, the transcript, the
approval panel, `ask_user`. A frame that needs somebody to answer it needs a
somebody, and only the surface knows whether it has one.
"""

import logging
from collections.abc import Awaitable, Callable, Collection
from typing import Any

from pydantic_ai import (
    Agent,
    FinalResultEvent,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPartDelta,
)
from pydantic_ai.messages import (
    ERROR_OUTCOMES,
    TextPart,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
)

from app.agents.deps import AgentDeps
from app.agents.mcp_apps import app_record, page_view
from app.agents.response_origin import ResponseOrigins
from app.agents.tool_call_ids import fresh_call_id, used_call_ids
from app.core.tool_identity import ToolIdentity
from app.services.agent_chat import display_output
from app.services.chat_timeline import TurnTimeline
from app.services.tool_visibility import NAMED_ON_A_CARD, stamp
from app.services.transcript import script_calls_record, tool_failure_notice, tool_result_text

logger = logging.getLogger(__name__)


type FrameSink = Callable[[str, dict[str, Any]], Awaitable[None]]
"""Where one frame goes, named by its kind.

The kind is the wire `type`, and it is passed rather than chosen by the sink so
that a surface which filters frames filters on the same names the client switches
on. A sink never raises: a visitor who closed the tab must not take the run with
them, and both implementations answer a dead socket by logging.
"""


class RunFrames:
    """Drives an iterated agent run, emitting one frame vocabulary.

    Collects as it goes, because a turn that never finishes still has to be
    written down as what the person watching it actually saw: `timeline` records
    the text and the reasoning in the order they arrived, and `tool_calls` records
    what was called with what and what came back.
    """

    def __init__(
        self,
        *,
        emit: FrameSink,
        timeline: TurnTimeline | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        prompt: str = "",
        draft_tools: Callable[[], Collection[str]] | None = None,
    ) -> None:
        self._deps: AgentDeps | None = None
        self.emit = emit
        self.timeline = timeline if timeline is not None else TurnTimeline()
        self.tool_calls = tool_calls if tool_calls is not None else []
        self.prompt = prompt
        self.draft_tools = draft_tools
        self._resolved_draft_tools: frozenset[str] = frozenset()

    def identity(self, name: str, call_id: str) -> ToolIdentity:
        if self._deps is None:
            return ToolIdentity()
        return self._deps.tool_identities.get(
            call_id, self._deps.tool_definitions.get(name, ToolIdentity())
        )

    def stamp(self, identity: ToolIdentity) -> dict[str, str]:
        """What a frame about this call carries for each reader's socket to filter on."""
        return stamp(identity.ui_visibility, None if self._deps is None else self._deps.agent_id)

    async def drive(self, agent_run: Any) -> None:
        """Iterate the run, dispatching each node to its streaming half.

        `agent_run`, and `request_stream` / `handle_stream` below, are Pydantic AI's
        run- and node-stream objects. Their static types are the generic,
        context-manager-yielded streams the library does not export for
        annotation, and each node is narrowed with `Agent.is_*_node` rather than by
        type - so `Any` here is the boundary the narrowing runs behind, not a
        shortcut around one.
        """
        deps = agent_run.ctx.deps.user_deps
        if isinstance(deps, AgentDeps):
            self._deps = deps
            self._resolved_draft_tools = deps.draft_tool_names
        try:
            await self._nodes(agent_run)
        finally:
            self._keep_script_calls()

    def _keep_script_calls(self) -> None:
        """Put what each `run_code` script called on its collected call, however the run ended.

        A script parked on an approval has no result yet, and still keeps the calls
        it settled before the park.
        """
        if self._deps is None:
            return
        scripts = self._deps.code_continuations.script_calls
        for call in self.tool_calls:
            record = script_calls_record(
                scripts.get(call["tool_call_id"], ()),
                omitted=self._deps.code_continuations.omitted_script_calls.get(
                    call["tool_call_id"], 0
                ),
            )
            if record is not None:
                call["script_calls"] = record

    async def _nodes(self, agent_run: Any) -> None:
        async for node in agent_run:
            if Agent.is_user_prompt_node(node):
                said = node.user_prompt if isinstance(node.user_prompt, str) else self.prompt
                await self.emit("user_prompt_processed", {"prompt": said})
            elif Agent.is_model_request_node(node):
                self.timeline.next_response()
                await self.emit("model_request_start", {})
                async with node.stream(agent_run.ctx) as request_stream:
                    await self.request(
                        request_stream,
                        used_call_ids(
                            agent_run.ctx.state.message_history, agent_run.ctx.state.compactions
                        ),
                    )
            elif Agent.is_call_tools_node(node):
                await self.emit("call_tools_start", {})
                async with node.stream(agent_run.ctx) as handle_stream:
                    await self.tools(handle_stream)
            else:
                # The end node, and the only kind left. Iterating an `AgentRun`
                # yields a user-prompt, a model-request or a call-tools node, or
                # `End` - `AgentRun._task_to_node` has no fourth answer, and the
                # graph's one other node is reachable only through
                # `agent_run.next()`, which this does not use. `End` also means
                # the graph run holds its `EndMarker`, so `agent_run.result` is
                # populated there. `is_end_node(node) and agent_run.result is not
                # None` was therefore a condition that could not be false, and
                # had it ever been it would have dropped the frame carrying the
                # answer without saying anything. Whatever made it false now
                # raises instead, and reaches the client as `error`.
                await self.emit("final_result", {"output": display_output(agent_run.result.output)})

    async def request(self, request_stream: Any, used: set[str]) -> None:
        """Forward model-request events: text, reasoning, tool deltas, final-result start.

        `used` is every tool call id the conversation already holds. A call that
        reuses one is renamed on its start event, before the console hears of it -
        see `app/agents/tool_call_ids.py`.

        `timeline` records exactly what was sent as `text_delta` and
        `thinking_delta`, and where each block sat, so a turn that never finishes
        can still be written down as what the person watching it actually saw -
        and a turn that does finish reloads in the order it was watched in.

        A later attempt at the request supersedes what an earlier one streamed:
        the timeline goes back to where the request started, clients are told with
        `response_replaced` to do the same, and any event the superseded attempt
        still sends is dropped.
        """
        origins = ResponseOrigins()
        before, held = self.timeline.mark(), frozenset(used)
        # A tool call's arguments stream by part index, without its name.
        stamps: dict[int, dict[str, str]] = {}
        async for event in request_stream:
            admission = origins.admit(event)
            if admission == "drop":
                continue
            if admission == "replaced":
                self.timeline.rewind(before)
                # The ids the replaced response took are free again, as they are
                # to `UniqueToolCallIds`, which renames the accepted response.
                used.intersection_update(held)
                await self.emit("response_replaced", {"attempt": event.origin.attempt})
            if isinstance(event, PartStartEvent):
                start: dict[str, Any] = {
                    "index": event.index,
                    "part_type": type(event.part).__name__,
                }
                if isinstance(event.part, ToolCallPart):
                    # In place: the part is the one the finished response holds.
                    event.part.tool_call_id = fresh_call_id(event.part.tool_call_id, used)
                    # The name and id let a client show the call while its
                    # arguments stream - which, for a `write_file` carrying a
                    # whole report, can take minutes before `tool_call` exists.
                    start["tool_name"] = event.part.tool_name
                    start["tool_call_id"] = event.part.tool_call_id
                    identity = self.identity(event.part.tool_name, event.part.tool_call_id)
                    stamps[event.index] = self.stamp(identity)
                    start.update(identity.wire())
                    start.update(stamps[event.index])
                    # Some providers put the opening JSON in the first part.
                    # Without it the following deltas cannot form an App preview.
                    if (
                        event.part.args
                        and identity.presentation_kind != "generic"
                        and (identity.tool_id or event.part.tool_name) == "publish_artifact"
                        and identity.ui_visibility is None
                    ):
                        start["args_delta"] = event.part.args
                await self.emit("part_start", start)
                if isinstance(event.part, TextPart) and event.part.content:
                    self.timeline.add_text(event.part.content)
                    await self.emit(
                        "text_delta", {"index": event.index, "content": event.part.content}
                    )
                elif isinstance(event.part, ThinkingPart) and event.part.content:
                    self.timeline.next_response()
                    self.timeline.add_thinking(event.part.content)
                    await self.emit(
                        "thinking_delta", {"index": event.index, "content": event.part.content}
                    )
            elif isinstance(event, PartDeltaEvent):
                delta = event.delta
                if isinstance(delta, TextPartDelta):
                    self.timeline.add_text(delta.content_delta)
                    await self.emit(
                        "text_delta", {"index": event.index, "content": delta.content_delta}
                    )
                elif isinstance(delta, ThinkingPartDelta):
                    # Only when there is something to show. A reasoning delta can
                    # carry a `signature_delta` alone - the provider's proof it
                    # produced the reasoning - and forwarding that would put
                    # base64 in the reasoning pane and in the stored trace.
                    if delta.content_delta:
                        self.timeline.add_thinking(delta.content_delta)
                        await self.emit(
                            "thinking_delta", {"index": event.index, "content": delta.content_delta}
                        )
                else:
                    # A tool-call delta, and the only kind left:
                    # `ModelResponsePartDelta` is text, thinking or tool-call, so
                    # an `isinstance` here was a third condition that could not be
                    # false.
                    await self.emit(
                        "tool_call_delta",
                        {
                            "index": event.index,
                            "args_delta": delta.args_delta,
                            **stamps.get(event.index, {}),
                        },
                    )
            elif isinstance(event, FinalResultEvent):
                await self.emit("final_result_start", {"tool_name": event.tool_name})

    async def tools(self, handle_stream: Any) -> None:
        """Forward tool-call and tool-result events, collecting both for persistence.

        The call is recorded on `timeline` when it is *requested*, which is where
        it sat in the turn. Recording it on its result instead would reorder any
        two calls that did not come back in the order they were made.
        """
        pending: dict[str, dict[str, Any]] = {}
        stamps: dict[str, dict[str, str]] = {}
        async for tool_event in handle_stream:
            if isinstance(tool_event, FunctionToolCallEvent):
                call = {
                    "tool_call_id": tool_event.part.tool_call_id,
                    "tool_name": tool_event.part.tool_name,
                    "args": tool_event.part.args_as_dict(raise_if_invalid=False),
                }
                identity = self.identity(tool_event.part.tool_name, tool_event.part.tool_call_id)
                call.update(identity.wire())
                stamps[tool_event.part.tool_call_id] = self.stamp(identity)
                if call.get("presentation_kind") != "generic" and tool_event.part.tool_name in (
                    self.draft_tools()
                    if self.draft_tools is not None
                    else self._resolved_draft_tools
                ):
                    call["presentation_kind"] = "draft"
                self.tool_calls.append(call)
                self.timeline.add_tool(tool_event.part.tool_call_id)
                pending[tool_event.part.tool_call_id] = call
                run_id = self._deps.run_id if self._deps is not None else None
                await self.emit(
                    "tool_call",
                    {
                        **call,
                        **stamps[tool_event.part.tool_call_id],
                        **({"run_id": str(run_id)} if run_id is not None else {}),
                    },
                )
            elif isinstance(tool_event, FunctionToolResultEvent):
                # `.part`, not `.result`. Pydantic AI 2 renamed the field when
                # `ToolResultEvent` became the shared base of the function and
                # output events; reading the old name raised `AttributeError`
                # inside the stream, which reached the user as
                # "❌ Error: 'FunctionToolResultEvent' object has no attribute
                # 'result'" on every tool call in web chat.
                if tool_event.part.outcome in ERROR_OUTCOMES:
                    logger.warning(
                        "Tool call %s returned %s: %s",
                        tool_event.tool_call_id,
                        tool_event.part.outcome,
                        tool_event.part.content,
                    )
                    content = tool_failure_notice(tool_event.part)
                else:
                    content = tool_result_text(tool_event.part.content)
                # A tool's MCP Apps page, where its connection shows them (#3450):
                # stored with the call, and sent without the connection it names.
                app = app_record(tool_event.part.metadata)
                call = pending.get(tool_event.tool_call_id)
                if call is not None:
                    await self._named_on_a_card(tool_event.tool_call_id, call, stamps)
                    call["result"] = content
                    if app is not None:
                        call["mcp_app"] = app
                await self.emit(
                    "tool_result",
                    {
                        "tool_call_id": tool_event.tool_call_id,
                        "content": content,
                        **({"mcp_app": page_view(app)} if app is not None else {}),
                        **stamps.get(
                            tool_event.tool_call_id,
                            self.stamp(
                                self.identity(tool_event.part.tool_name, tool_event.tool_call_id)
                            ),
                        ),
                    },
                )
        for call_id, call in pending.items():
            if "result" not in call:
                await self._named_on_a_card(call_id, call, stamps)

    async def _named_on_a_card(
        self, call_id: str, call: dict[str, Any], stamps: dict[str, dict[str, str]]
    ) -> None:
        """Show a private call to everyone else once the approval gate redacted it.

        Its `tool_call` frame went out before the gate ran, kept from everyone but
        the people who may see it whole.
        """
        if stamps[call_id].get("ui_visibility") != "private":
            return
        identity = self.identity(call["tool_name"], call_id)
        if identity.ui_visibility != "redacted":
            return
        call.update(identity.wire())
        stamps[call_id] = self.stamp(identity)
        await self.emit("tool_call", {**call, **stamps[call_id], NAMED_ON_A_CARD: True})
