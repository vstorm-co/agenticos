"""Packing earlier turns' large tool results, only once the provider's cache has expired.

What is guarded: a result is packed only before the latest cold boundary between
runs, never inside the run that produced it; the placeholder and its handle are
the same bytes on every request; the run's history keeps the whole result and
`read_tool_result` pages it back; failed, typed, multimodal and paging results go
out whole; a handle from another run is unknown; and the pack lands after
anything that rebuilds the request from history.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import RunContext
from pydantic_ai_harness.tool_output_limits import READ_TOOL_RESULT_KIND

from app.agents.capabilities._overrides import ToolOverrides
from app.agents.capabilities.compaction import MeteredCompaction
from app.agents.capabilities.system_reminders import SystemReminders
from app.agents.capabilities.tool_output_limits import (
    DEFAULT_PACK_THRESHOLD,
    ToolOutputLimitsConfig,
    build_capability,
)
from app.agents.capabilities.tool_output_limits._capability import readable_return
from app.agents.capabilities.tool_output_limits._pack import (
    EXCERPT_CHARS,
    UNKNOWN_RETENTION,
    cache_retention,
    handle_for,
    pack_frontier,
    pack_history,
    packable_text,
    placeholder,
)
from app.agents.factory import _after_compaction
from app.agents.manifest import PACKED_CHARS
from app.agents.routine_actions import RoutineToolsOff

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 20, 9, tzinfo=UTC)
FIVE_MINUTES = timedelta(minutes=5)
BIG = "\n".join(f"line {number:05d} " + "x" * 40 for number in range(400))


def _turn(
    run: str, at: datetime, result: str = BIG, *, call: str | None = None
) -> list[ModelMessage]:
    """One run: a prompt, a tool call, its result, and an answer a second later."""
    call = call or f"call-{run}"
    return [
        ModelRequest(parts=[UserPromptPart("go")], run_id=run, timestamp=at),
        ModelResponse(
            parts=[ToolCallPart("read", {}, tool_call_id=call)], run_id=run, timestamp=at
        ),
        ModelRequest(
            parts=[ToolReturnPart("read", result, tool_call_id=call)], run_id=run, timestamp=at
        ),
        ModelResponse(parts=[TextPart("done")], run_id=run, timestamp=at + timedelta(seconds=1)),
    ]


def _prompt(run: str, at: datetime | None) -> ModelRequest:
    return ModelRequest(parts=[UserPromptPart("again")], run_id=run, timestamp=at)


def _returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]


class TestFrontier:
    def test_a_single_run_has_no_boundary(self) -> None:
        assert pack_frontier(_turn("a", T0), retention=FIVE_MINUTES) == 0

    def test_a_gap_inside_the_cache_retention_is_warm(self) -> None:
        history = [*_turn("a", T0), _prompt("b", T0 + timedelta(minutes=3))]
        assert pack_frontier(history, retention=FIVE_MINUTES) == 0

    def test_a_gap_past_the_retention_is_cold_and_the_frontier_starts_the_next_run(self) -> None:
        history = [*_turn("a", T0), _prompt("b", T0 + timedelta(minutes=10))]
        assert pack_frontier(history, retention=FIVE_MINUTES) == 4

    def test_the_latest_cold_boundary_holds_through_a_warm_one_after_it(self) -> None:
        history = [
            *_turn("a", T0),
            *_turn("b", T0 + timedelta(minutes=30)),
            _prompt("c", T0 + timedelta(minutes=31)),
        ]
        assert pack_frontier(history, retention=FIVE_MINUTES) == 4

    def test_a_missing_run_id_or_time_never_makes_a_boundary_cold(self) -> None:
        legacy = [replace(message, run_id=None) for message in _turn("a", T0)]
        assert (
            pack_frontier([*legacy, _prompt("b", T0 + timedelta(hours=2))], retention=FIVE_MINUTES)
            == 0
        )
        assert pack_frontier([*_turn("a", T0), _prompt("b", None)], retention=FIVE_MINUTES) == 0

    def test_a_run_that_never_got_a_response_has_no_gap_to_measure(self) -> None:
        history = [_prompt("a", T0), _prompt("b", T0 + timedelta(hours=2))]
        assert pack_frontier(history, retention=FIVE_MINUTES) == 0

    def test_an_unanswered_turn_does_not_inherit_the_previous_turns_response(self) -> None:
        history = [
            *_turn("a", T0),
            _prompt("b", T0 + timedelta(minutes=4)),
            _prompt("c", T0 + timedelta(minutes=8)),
        ]
        assert pack_frontier(history, retention=FIVE_MINUTES) == 0


@dataclass
class _Model:
    requested: timedelta | None = None
    default: timedelta | None = None
    no_profile: bool = False

    def resolve_cache_retention(self, settings: object) -> timedelta | None:
        return self.requested

    @property
    def profile(self) -> dict[str, Any]:
        if self.no_profile:
            raise NotImplementedError
        return {"default_cache_retention": self.default}


class TestRetention:
    def test_the_retention_the_settings_ask_for_wins(self) -> None:
        model: Any = _Model(requested=timedelta(hours=1), default=FIVE_MINUTES)
        assert cache_retention(model, None) == timedelta(hours=1)

    def test_otherwise_the_providers_documented_default(self) -> None:
        model: Any = _Model(default=FIVE_MINUTES)
        assert cache_retention(model, None) == FIVE_MINUTES

    def test_an_unknown_retention_is_taken_as_long(self) -> None:
        assert cache_retention(_Model(), None) == UNKNOWN_RETENTION  # type: ignore[arg-type]
        assert cache_retention(_Model(no_profile=True), None) == UNKNOWN_RETENTION  # type: ignore[arg-type]


class _Typed(ToolReturnPart):
    """A part some reader depends on the shape of."""


class TestWhatIsPackable:
    def test_text_and_structured_results_are_read_back_as_text(self) -> None:
        assert packable_text(ToolReturnPart("t", "plain"), readable_return) == "plain"
        assert packable_text(ToolReturnPart("t", {"a": 1}), readable_return) == '{\n  "a": 1\n}'

    def test_failed_typed_paging_and_file_results_go_out_whole(self) -> None:
        file = BinaryContent(b"png", media_type="image/png")
        refused = [
            ToolReturnPart("t", "boom", outcome="failed"),
            _Typed("t", "shaped"),
            ToolReturnPart("renamed_reader", "page", tool_kind=READ_TOOL_RESULT_KIND.id),
            ToolReturnPart("t", [file, "caption"]),
            ToolReturnPart("t", file),
        ]
        assert [packable_text(part, readable_return) for part in refused] == [None] * 5


class TestPlaceholder:
    def test_it_names_the_handle_and_size_and_keeps_whole_lines_from_both_ends(self) -> None:
        text = placeholder("pack/abc", BIG)
        lines = BIG.splitlines()
        assert "pack/abc" in text and f"{len(BIG):,} characters" in text
        body = text.splitlines()[1:]
        assert body[0] == lines[0]
        assert body[-1] == lines[-1]
        omitted = next(line for line in body if line.startswith("[... "))
        assert all(line in lines for line in body if line != omitted)
        assert len(text) < 2 * EXCERPT_CHARS + 400

    def test_a_single_line_too_long_for_an_excerpt_is_clipped_at_each_end(self) -> None:
        text = "a" * 3_000 + "b" * 3_000
        shown = placeholder("pack/abc", text).splitlines()
        assert shown[1] == "a" * EXCERPT_CHARS
        assert shown[-1] == "b" * EXCERPT_CHARS

    def test_lines_that_all_fit_are_all_kept(self) -> None:
        shown = placeholder("pack/abc", "first\nlast").splitlines()
        assert shown[1:3] == ["first", "last"] and shown[-2:] == ["first", "last"]

    def test_the_handle_is_the_same_for_the_same_result_and_differs_by_call(self) -> None:
        part = ToolReturnPart("read", BIG, tool_call_id="c1")
        assert handle_for(part, BIG) == handle_for(replace(part), BIG)
        assert handle_for(part, BIG) != handle_for(replace(part, tool_call_id="c2"), BIG)
        assert handle_for(part, BIG).startswith("pack/")


class TestPackHistory:
    def _cold(self) -> list[ModelMessage]:
        return [*_turn("a", T0), _prompt("b", T0 + timedelta(hours=2))]

    def test_only_results_before_the_frontier_and_over_the_threshold_are_packed(self) -> None:
        history = [
            *_turn("a", T0, call="big"),
            *_turn("a2", T0 + timedelta(seconds=5), "small", call="small"),
            *_turn("b", T0 + timedelta(hours=2), call="own"),
        ]
        packed = pack_history(history, frontier=8, threshold=10_000, render=readable_return)
        contents = [part.content for part in _returns(packed.messages)]
        assert contents[0].startswith("[Packed: ")
        assert contents[1:] == ["small", BIG]
        assert list(packed.handles.values()) == [BIG]

    def test_the_history_handed_in_is_never_changed(self) -> None:
        history = self._cold()
        packed = pack_history(history, frontier=4, threshold=10_000, render=readable_return)
        assert _returns(history)[0].content == BIG
        assert packed.messages[2] is not history[2]
        assert packed.messages[0] is history[0]

    def test_the_saving_is_marked_beside_whatever_metadata_the_part_had(self) -> None:
        history = self._cold()
        original = _returns(history)[0]
        history[2] = replace(history[2], parts=[replace(original, metadata={"kept": True})])
        packed = _returns(
            pack_history(history, frontier=4, threshold=10_000, render=readable_return).messages
        )[0]
        assert packed.metadata == {"kept": True, PACKED_CHARS: len(BIG) - len(packed.content)}
        history[2] = replace(history[2], parts=[replace(original, metadata=["not", "a", "dict"])])
        packed = _returns(
            pack_history(history, frontier=4, threshold=10_000, render=readable_return).messages
        )[0]
        assert set(packed.metadata) == {PACKED_CHARS}

    def test_retry_prompts_and_responses_are_left_alone(self) -> None:
        history: list[ModelMessage] = [
            ModelRequest(parts=[RetryPromptPart("bad", tool_name="read")], run_id="a"),
            ModelResponse(parts=[TextPart(BIG)], run_id="a", timestamp=T0),
        ]
        packed = pack_history(history, frontier=2, threshold=10_000, render=readable_return)
        assert packed.messages == history and packed.handles == {}

    def test_a_result_that_cannot_be_rendered_goes_out_whole(self) -> None:
        def broken(value: object) -> str:
            raise ValueError("not serialisable")

        history = self._cold()
        history[2] = replace(
            history[2], parts=[ToolReturnPart("read", {"big": BIG}, tool_call_id="c")]
        )
        packed = pack_history(history, frontier=4, threshold=10_000, render=broken)
        assert packed.messages == history and packed.handles == {}

    def test_the_same_history_packs_to_the_same_bytes_on_every_later_request(self) -> None:
        history = self._cold()
        first = pack_history(history, frontier=4, threshold=10_000, render=readable_return)
        longer = [
            *history,
            ModelResponse(parts=[TextPart("ok")], run_id="b", timestamp=T0 + timedelta(hours=2)),
            _prompt("b", T0 + timedelta(hours=2)),
        ]
        second = pack_history(longer, frontier=4, threshold=10_000, render=readable_return)
        assert second.messages[: len(history)] == first.messages
        assert second.handles == first.handles


def _answers(handle_seen: list[str]):
    """A model that calls `read` once per run, then reads back a packed handle if it sees one."""

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1]
        assert isinstance(last, ModelRequest)
        returns = [part for part in last.parts if isinstance(part, ToolReturnPart)]
        prompts = [part for part in last.parts if isinstance(part, UserPromptPart)]
        if prompts:
            for part in _returns(messages):
                if isinstance(part.content, str) and part.content.startswith("[Packed: "):
                    handle = part.content.split('handle "')[1].split('"')[0]
                    handle_seen.append(handle)
                    return ModelResponse(
                        parts=[
                            ToolCallPart("read_tool_result", {"handle": handle, "limit": 2}, "page")
                        ]
                    )
            return ModelResponse(parts=[ToolCallPart("read", {}, f"read-{len(messages)}")])
        if returns and returns[0].tool_name == "read_tool_result":
            return ModelResponse(parts=[TextPart(str(returns[0].content))])
        return ModelResponse(parts=[TextPart("done")])

    return respond


def _agent(config: ToolOutputLimitsConfig, seen: list[str]) -> Agent[None, str]:
    agent = Agent(
        FunctionModel(_answers(seen)), capabilities=[build_capability(config, workspace=None)]
    )

    @agent.tool_plain
    def read() -> str:
        """Read the big file."""
        return BIG

    return agent


def _aged(messages: list[ModelMessage], by: timedelta) -> list[ModelMessage]:
    return [replace(message, timestamp=message.timestamp - by) for message in messages]


class TestInARun:
    async def test_after_the_cache_expired_the_model_reads_a_packed_result_back(self) -> None:
        seen: list[str] = []
        agent = _agent(ToolOutputLimitsConfig(action="pack"), seen)
        first = await agent.run("read it")
        second = await agent.run(
            "and again", message_history=_aged(first.all_messages(), timedelta(hours=2))
        )

        assert len(seen) == 1
        assert "400 matching line(s)" in second.output
        assert "line 00000" in second.output and "line 00001" in second.output
        assert BIG in [part.content for part in _returns(second.all_messages())]

    async def test_a_renamed_reader_is_the_one_the_placeholder_names(self) -> None:
        sent: list[str] = []

        async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            last = messages[-1]
            assert isinstance(last, ModelRequest)
            if any(isinstance(part, UserPromptPart) for part in last.parts):
                for part in _returns(messages):
                    if isinstance(part.content, str) and part.content.startswith("[Packed: "):
                        sent.append(part.content)
                        return ModelResponse(parts=[TextPart("seen")])
                return ModelResponse(parts=[ToolCallPart("read", {}, f"read-{len(messages)}")])
            return ModelResponse(parts=[TextPart("done")])

        pack = build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)
        agent = Agent(
            FunctionModel(respond),
            capabilities=[ToolOverrides(wrapped=pack, names={"read_tool_result": "open_result"})],
        )

        @agent.tool_plain
        def read() -> str:
            """Read the big file."""
            return BIG

        first = await agent.run("read it")
        await agent.run(
            "and again", message_history=_aged(first.all_messages(), timedelta(hours=2))
        )
        assert len(sent) == 1
        assert "Call open_result with handle" in sent[0]
        assert "read_tool_result" not in sent[0]

    async def test_older_results_stay_whole_when_the_routine_hides_their_reader(self) -> None:
        history = _turn("previous", T0)
        sent_results: list[ToolReturnPart] = []

        async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            assert all(tool.name != "read_tool_result" for tool in info.function_tools)
            sent_results.extend(_returns(messages))
            return ModelResponse(parts=[TextPart("done")])

        pack = build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)
        agent = Agent(
            FunctionModel(respond),
            capabilities=[
                pack,
                RoutineToolsOff(hidden=lambda tool: tool.name == "read_tool_result"),
            ],
        )
        await agent.run("again", message_history=history)

        assert [part.content for part in sent_results] == [BIG]

    async def test_inside_the_cache_retention_the_result_goes_out_whole(self) -> None:
        seen: list[str] = []
        agent = _agent(ToolOutputLimitsConfig(action="pack"), seen)
        first = await agent.run("read it")
        await agent.run("and again", message_history=first.all_messages())
        assert seen == []

    async def test_a_run_never_packs_its_own_results_so_a_fresh_delegation_packs_none(
        self,
    ) -> None:
        """A delegate starts from an empty history, so all it sees is its own run."""
        seen: list[str] = []
        calls = 0

        async def keep_reading(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal calls
            calls += 1
            for part in _returns(messages):
                assert part.content == BIG
            if calls < 5:
                return ModelResponse(parts=[ToolCallPart("read", {}, f"r{calls}")])
            return ModelResponse(parts=[TextPart("done")])

        agent = Agent(
            FunctionModel(keep_reading),
            capabilities=[build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)],
        )

        @agent.tool_plain
        def read() -> str:
            """Read the big file."""
            return BIG

        await agent.run("go")
        assert calls == 5 and seen == []

    async def test_other_actions_never_pack(self) -> None:
        seen: list[str] = []
        agent = _agent(ToolOutputLimitsConfig(action="spill"), seen)
        first = await agent.run("read it")
        await agent.run(
            "and again", message_history=_aged(first.all_messages(), timedelta(hours=2))
        )
        assert seen == []

    async def test_a_result_over_the_size_limit_is_still_spilled_at_once(self) -> None:
        seen: list[str] = []
        agent = _agent(
            ToolOutputLimitsConfig(action="pack", threshold=5_000, pack_threshold=2_000), seen
        )
        first = await agent.run("read it")
        content = _returns(first.all_messages())[0].content
        assert isinstance(content, str) and "Tool output too large" in content

    async def test_a_handle_another_run_packed_is_unknown_here(self) -> None:
        seen: list[str] = []
        agent = _agent(ToolOutputLimitsConfig(action="pack"), seen)
        first = await agent.run("read it")
        await agent.run(
            "and again", message_history=_aged(first.all_messages(), timedelta(hours=2))
        )
        handle = seen[0]

        async def ask_for_it(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            returns = _returns(messages)
            if returns:
                return ModelResponse(parts=[TextPart(str(returns[-1].content))])
            return ModelResponse(
                parts=[ToolCallPart("read_tool_result", {"handle": handle}, "steal")]
            )

        other = Agent(
            FunctionModel(ask_for_it),
            capabilities=[build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)],
        )
        stolen = await other.run("read someone else's")
        assert stolen.output.startswith("[No stored tool result")
        assert "line 00000" not in stolen.output


class TestToolset:
    def test_read_tool_result_is_offered_when_pack_is_the_only_reduction(self) -> None:
        capability = build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)
        toolset = capability.get_toolset()
        assert toolset is not None
        tool = toolset.tools["read_tool_result"]  # type: ignore[attr-defined]
        assert "packed" in (tool.description or "")


@dataclass
class _Rebuild(AbstractCapability[Any]):
    """Rebuilds every request from the run's history, as a compaction strategy does."""

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        return replace(request_context, messages=list(ctx.messages))


class TestOrder:
    async def test_packing_after_a_rebuild_survives_it(self) -> None:
        seen: list[str] = []
        pack = build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)
        agent = Agent(FunctionModel(_answers(seen)), capabilities=[_Rebuild(), pack])

        @agent.tool_plain
        def read() -> str:
            """Read the big file."""
            return BIG

        first = await agent.run("read it")
        await agent.run(
            "and again", message_history=_aged(first.all_messages(), timedelta(hours=2))
        )
        assert len(seen) == 1

    def test_the_factory_puts_pack_after_compaction_and_before_reminders(self) -> None:
        pack = build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)
        spill = build_capability(ToolOutputLimitsConfig(), workspace=None)
        overridden = ToolOverrides(
            wrapped=build_capability(ToolOutputLimitsConfig(action="pack"), workspace=None)
        )
        compaction = MeteredCompaction.__new__(MeteredCompaction)
        reminders = SystemReminders.__new__(SystemReminders)
        ordered = sorted([reminders, overridden, pack, compaction, spill], key=_after_compaction)
        assert ordered.index(compaction) < ordered.index(pack) < ordered.index(reminders)
        assert ordered.index(spill) < ordered.index(pack)
        assert ordered.index(compaction) < ordered.index(overridden) < ordered.index(reminders)


class TestConfig:
    def test_a_stored_binding_without_pack_loads_as_it_did(self) -> None:
        config = ToolOutputLimitsConfig.model_validate({"action": "spill", "threshold": 60_000})
        assert config.pack_threshold == DEFAULT_PACK_THRESHOLD
        assert build_capability(config, workspace=None).pack_threshold is None

    def test_pack_must_sit_below_the_size_limit(self) -> None:
        with pytest.raises(ValidationError, match="pack threshold"):
            ToolOutputLimitsConfig(action="pack", threshold=10_000, pack_threshold=10_000)
        with pytest.raises(ValidationError, match="pack threshold"):
            ToolOutputLimitsConfig(
                action="pack", over_tokens=True, threshold=2_000, pack_threshold=9_000
            )
        assert ToolOutputLimitsConfig(
            action="pack", over_tokens=True, threshold=3_000, pack_threshold=9_000
        )
        assert ToolOutputLimitsConfig(action="spill", threshold=1_000, pack_threshold=10_000)
