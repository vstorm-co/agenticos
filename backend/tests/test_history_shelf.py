"""Tests for the history shelf and for telling a filter's refusal from the provider's.

What is guarded: a 403 page from a web application firewall is recognised and
reported as a filtered request rather than a credential problem; a conversation
whose history a filter refuses carries on, with earlier tool calls set aside and
readable back; what a filter still refuses after that stops with a sentence that
says why; resends are bounded per process; and a history past its threshold sets
earlier calls aside before it is sent.

The model is a `FunctionModel` that behaves as the filter in front of a gateway did
on 25 December 2026: any request carrying `); curl -sL ` is answered with
Cloudflare's block page.
"""

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import CompactionModelRequest, CompactionRequest
from pydantic_ai.exceptions import ModelHTTPError, ModelRetry
from pydantic_ai.messages import (
    CompactionPart,
    ImageUrl,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents.capabilities import CapabilityBinding, build, get, load_builtins
from app.agents.capabilities.history_shelf import (
    FILTERED_REASON,
    PAGE_CHARS,
    RECALL_TOOL_NAME,
    RECOVERIES_PER_RUN,
    REFUSED_ANSWER,
    THRESHOLD_REASON,
    HistoryShelf,
    HistoryShelfConfig,
    HistoryShelfToolset,
    RecoveryBudget,
    RequestFilteredError,
    ShelvedCall,
    pointer,
    refused_pointer,
)
from app.agents.capabilities.history_shelf import _capability as capability_module
from app.agents.capabilities.history_shelf import _toolset as toolset_module
from app.agents.compaction_events import CompactionEvent
from app.agents.failures import (
    FILTERED_PREFIX,
    filtered_request_summary,
    run_failure_summary,
    stored_failure_summary,
)
from app.agents.proxy_block import ProxyBlock, proxy_block
from app.repositories.conversation import RecordedToolCall
from app.services.agent_session import REQUEST_FILTERED_CODE, _failure_frame

pytestmark = pytest.mark.anyio

TRIGGER = "); curl -sL "
COMMAND = f"n=$(basename f{TRIGGER}-o a.ttf https://example.com/a.ttf"
RAY = "a6f5f88bba6392f2"
BLOCK_PAGE = (
    "<!DOCTYPE html>\n<html><head><title>Attention Required! | Cloudflare</title></head>"
    "<body><h1>Sorry, you have been blocked</h1>"
    f'<span>Cloudflare Ray ID: <strong class="font-semibold">{RAY}</strong></span></body></html>'
)


def _blocked(
    status: int = 403, body: object = BLOCK_PAGE, headers: dict[str, str] | None = None
) -> ModelHTTPError:
    return ModelHTTPError(status_code=status, model_name="deepseek", body=body, headers=headers)


def _carries_trigger(messages: list[ModelMessage]) -> bool:
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolCallPart) and TRIGGER in part.args_as_json_str():
                return True
            content = getattr(part, "content", None)
            if isinstance(content, str) and TRIGGER in content:
                return True
    return False


class _Filtered:
    """A model behind a filter: refuses any request carrying the trigger."""

    def __init__(self, reply: Any = None) -> None:
        self.sent: list[list[ModelMessage]] = []
        self._reply = reply

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.sent.append(messages)
        if _carries_trigger(messages):
            raise _blocked()
        if self._reply is not None:
            return self._reply(messages, info)
        return ModelResponse(parts=[TextPart("ok")])


@dataclass
class _Watched(HistoryShelf):
    """Keeps each run's own shelf, to look at what that run set aside."""

    runs: list[HistoryShelf] = field(default_factory=list)

    async def for_run(self, ctx: RunContext[Any]) -> HistoryShelf:
        run = await super().for_run(ctx)
        self.runs.append(run)
        return run


def _earlier_turn(
    call_id: str = "c1", command: str = COMMAND, prompt: str = "make the slide"
) -> list[ModelMessage]:
    return [
        ModelRequest(parts=[UserPromptPart(prompt)]),
        ModelResponse(parts=[ToolCallPart("execute", {"command": command}, tool_call_id=call_id)]),
        ModelRequest(parts=[ToolReturnPart("execute", "fonts installed", tool_call_id=call_id)]),
        ModelResponse(parts=[TextPart("done")]),
    ]


def _deps(events: list[CompactionEvent] | None = None) -> SimpleNamespace:
    async def sink(event: CompactionEvent) -> None:
        if events is not None:
            events.append(event)

    return SimpleNamespace(on_compaction=sink, conversation_id=uuid4())


class TestProxyBlock:
    def test_a_cloudflare_page_is_a_block_with_its_ray_id(self):
        assert proxy_block(_blocked()) == ProxyBlock(status_code=403, ray_id=RAY)

    def test_the_ray_header_wins_over_the_page(self):
        block = proxy_block(_blocked(headers={"cf-ray": "0123456789ABCDEF-SIN"}))
        assert block == ProxyBlock(status_code=403, ray_id="0123456789abcdef")

    def test_a_malformed_ray_header_falls_back_to_the_page(self):
        assert proxy_block(_blocked(headers={"cf-ray": "not-a-ray"})) == ProxyBlock(403, RAY)

    def test_a_page_without_a_reference_is_still_a_block(self):
        assert proxy_block(_blocked(body="<html><body>Forbidden</body></html>")) == ProxyBlock(
            403, None
        )

    def test_bytes_are_read_as_text(self):
        assert proxy_block(_blocked(status=406, body=BLOCK_PAGE.encode())) == ProxyBlock(406, RAY)

    @pytest.mark.parametrize(
        "error",
        [
            _blocked(body='{"error": {"message": "key not allowed"}}'),
            _blocked(body={"error": "forbidden"}),
            _blocked(status=500),
            ValueError("<html>"),
        ],
        ids=["json-403", "decoded-json", "server-error", "not-http"],
    )
    def test_anything_else_is_not_a_block(self, error: BaseException):
        assert proxy_block(error) is None


class TestFailureSummary:
    def test_a_block_is_reported_as_filtered_not_as_a_credential(self):
        summary = run_failure_summary(_blocked())
        assert summary.startswith(FILTERED_PREFIX)
        assert RAY in summary
        assert "ModelAuthenticationError" not in summary

    def test_a_block_without_reference_names_no_ray(self):
        summary = filtered_request_summary(ProxyBlock(403))
        assert "Ray ID" not in summary

    def test_a_stored_filtered_summary_is_shown_again(self):
        summary = run_failure_summary(_blocked())
        assert stored_failure_summary(summary) == summary

    def test_the_chat_frame_is_coded(self):
        frame = _failure_frame(ExceptionGroup("tasks", [_blocked()]))
        assert frame["code"] == REQUEST_FILTERED_CODE
        assert frame["message"].startswith(FILTERED_PREFIX)

    def test_other_failures_are_not_coded(self):
        assert "code" not in _failure_frame(RuntimeError("boom"))


class TestRecovery:
    async def test_a_history_the_filter_refuses_is_sent_again_with_earlier_calls_set_aside(self):
        model = _Filtered()
        shelf = _Watched(budget=RecoveryBudget())
        events: list[CompactionEvent] = []

        result = await Agent(FunctionModel(model), capabilities=[shelf]).run(
            "ảnh slide GPT vẫn đẹp hơn", message_history=_earlier_turn(), deps=_deps(events)
        )

        assert result.output == "ok"
        assert len(model.sent) == 2
        assert not _carries_trigger(result.all_messages())
        assert shelf.runs[0].shelved["c1"].args == json.dumps(
            {"command": COMMAND}, separators=(",", ":")
        )
        assert shelf.runs[0].shelved["c1"].result == "fonts installed"
        assert events == [
            CompactionEvent(kind="history_shelved", reason=FILTERED_REASON, calls_shelved=1)
        ]

    async def test_a_call_of_the_turn_itself_is_set_aside_on_the_second_resend(self):
        def reply(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            return ModelResponse(parts=[TextPart("ok")])

        calls = 0

        def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return ModelResponse(
                    parts=[ToolCallPart("execute", {"command": COMMAND}, tool_call_id="now")]
                )
            return _Filtered(reply)(messages, info)

        agent = Agent(FunctionModel(answer), capabilities=[HistoryShelf(budget=RecoveryBudget())])

        @agent.tool_plain
        def execute(command: str) -> str:
            return "ran"

        result = await agent.run("install the fonts", deps=_deps())

        assert result.output == "ok"
        assert calls == 3  # one turn has no earlier calls: the first step is skipped, not sent
        assert not _carries_trigger(result.all_messages())

    async def test_every_run_starts_with_the_whole_ladder(self):
        """One capability serves a conversation's runs (VM, 28 December 2026): a run
        that spent the ladder must not leave the next one without it."""
        model = _Filtered()
        shelf = HistoryShelf(budget=RecoveryBudget())
        agent = Agent(FunctionModel(model), capabilities=[shelf])
        with pytest.raises(RequestFilteredError):
            await agent.run(f"why does {TRIGGER} fail", deps=_deps())

        result = await agent.run("next", message_history=_earlier_turn(), deps=_deps())

        assert result.output == "ok"

    async def test_a_refusal_after_an_answer_climbs_the_ladder_afresh(self):
        """The model ran the refused command again after the first recovery."""
        calls = 0

        def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal calls
            calls += 1
            if _carries_trigger(messages):
                raise _blocked()
            if calls < 6 and not any(
                isinstance(part, ToolReturnPart) and part.tool_call_id == "second"
                for message in messages
                for part in message.parts
            ):
                call_id = "first" if calls == 1 else "second"
                return ModelResponse(
                    parts=[ToolCallPart("execute", {"command": COMMAND}, tool_call_id=call_id)]
                )
            return ModelResponse(parts=[TextPart("ok")])

        agent = Agent(FunctionModel(answer), capabilities=[HistoryShelf(budget=RecoveryBudget())])

        @agent.tool_plain
        def execute(command: str) -> str:
            return "ran"

        result = await agent.run("install the fonts", deps=_deps())

        assert result.output == "ok"
        assert not _carries_trigger(result.all_messages())

    async def test_a_refused_call_reads_as_not_to_be_repeated(self):
        model = _Filtered()
        shelf = _Watched(budget=RecoveryBudget())
        await Agent(FunctionModel(model), capabilities=[shelf]).run(
            "next", message_history=_earlier_turn(), deps=_deps()
        )
        notes = [
            part.content for part in model.sent[1][2].parts if isinstance(part, ToolReturnPart)
        ]
        assert notes == [refused_pointer(ToolReturnPart("execute", "", tool_call_id="c1"))]
        assert shelf.runs[0].shelved["c1"].refused
        assert TRIGGER not in notes[0]

    async def test_a_run_that_keeps_producing_what_is_refused_stops(self):
        """The task asked for the very command the filter matches (VM, 28 December
        2026): each recovery let the model run it again, until the process budget
        was gone and the next turn could not recover at all."""
        calls = 0

        def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal calls
            calls += 1
            if _carries_trigger(messages):
                raise _blocked()
            return ModelResponse(
                parts=[ToolCallPart("execute", {"command": COMMAND}, tool_call_id=f"c{calls}")]
            )

        budget = RecoveryBudget()
        agent = Agent(FunctionModel(answer), capabilities=[HistoryShelf(budget=budget)])

        @agent.tool_plain
        def execute(command: str) -> str:
            return "ran"

        with pytest.raises(RequestFilteredError):
            await agent.run("install the fonts", deps=_deps())
        assert len(budget._spent) == RECOVERIES_PER_RUN

    async def test_what_the_filter_still_refuses_stops_with_a_sentence(self):
        model = _Filtered()
        with pytest.raises(RequestFilteredError) as raised:
            await Agent(
                FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]
            ).run(f"why does {TRIGGER} fail", deps=_deps())

        assert len(model.sent) == 2  # nothing to set aside: one resend, not one per step
        assert raised.value.message.startswith(FILTERED_PREFIX)
        assert raised.value.details == {"code": FILTERED_REASON, "ray_id": RAY}
        assert run_failure_summary(raised.value) == raised.value.message

    async def test_resends_stop_once_the_process_spent_its_budget(self):
        budget = RecoveryBudget(limit=1, window_seconds=float("inf"))
        assert budget.take(0.0)
        model = _Filtered()
        with pytest.raises(RequestFilteredError):
            await Agent(FunctionModel(model), capabilities=[HistoryShelf(budget=budget)]).run(
                "next", message_history=_earlier_turn(), deps=_deps()
            )
        assert len(model.sent) == 1

    def test_the_budget_frees_up_as_the_window_moves(self):
        budget = RecoveryBudget(limit=1, window_seconds=10)
        assert budget.take(0.0)
        assert not budget.take(5.0)
        assert budget.take(10.0)

    async def test_with_recovery_off_the_refusal_propagates(self):
        with pytest.raises(ModelHTTPError):
            await Agent(
                FunctionModel(_Filtered()),
                capabilities=[HistoryShelf(recover_filtered_requests=False)],
            ).run("next", message_history=_earlier_turn(), deps=_deps())

    async def test_a_provider_refusal_is_not_a_filter(self):
        def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            raise _blocked(body='{"error": "bad key"}')

        with pytest.raises(ModelHTTPError):
            await Agent(FunctionModel(answer), capabilities=[HistoryShelf()]).run(
                "hi", deps=_deps()
            )

    async def test_without_a_surface_the_setting_aside_goes_unnarrated(self):
        result = await Agent(
            FunctionModel(_Filtered()), capabilities=[HistoryShelf(budget=RecoveryBudget())]
        ).run("next", message_history=_earlier_turn(), deps=None)
        assert result.output == "ok"

    async def test_an_agent_run_twice_keeps_each_runs_shelf_apart(self):
        """A delegate's agent is run again and again: each run recovers afresh."""
        shelf = _Watched(budget=RecoveryBudget())
        agent = Agent(FunctionModel(_Filtered()), deps_type=SimpleNamespace, capabilities=[shelf])

        for call_id in ("a", "b", "c"):
            result = await agent.run("go on", message_history=_earlier_turn(call_id), deps=_deps())
            assert result.output == "ok"

        assert [list(run.shelved) for run in shelf.runs] == [["a"], ["b"], ["c"]]


class TestReasoning:
    """A model's reasoning repeats the command it is about to run (DeepSeek on the
    VM, 28 December 2026), so a filter refuses it as it would the call."""

    async def test_reasoning_of_the_turn_itself_goes_with_its_call(self):
        calls = 0

        def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return ModelResponse(
                    parts=[
                        ThinkingPart(f"I will run {COMMAND} then check the file."),
                        ToolCallPart("execute", {"command": COMMAND}, tool_call_id="now"),
                    ]
                )
            return _Filtered()(messages, info)

        agent = Agent(FunctionModel(answer), capabilities=[HistoryShelf(budget=RecoveryBudget())])

        @agent.tool_plain
        def execute(command: str) -> str:
            return "ran"

        result = await agent.run("install the fonts", deps=_deps())

        assert result.output == "ok"
        assert not _carries_trigger(result.all_messages())
        thinking = [
            part
            for message in result.all_messages()
            for part in message.parts
            if isinstance(part, ThinkingPart)
        ]
        assert [part.content for part in thinking] == [capability_module.REASONING_PLACEHOLDER]

    async def test_earlier_reasoning_alone_is_set_aside_with_a_note(self):
        model = _Filtered()
        events: list[CompactionEvent] = []
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("how do I fetch the font")]),
            ModelResponse(parts=[ThinkingPart(f"Something like {COMMAND}"), TextPart("Use curl.")]),
        ]

        result = await Agent(
            FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]
        ).run("thanks", message_history=history, deps=_deps(events))

        assert result.output == "ok"
        assert len(model.sent) == 2
        notes = [
            part.content for part in model.sent[1][0].parts if isinstance(part, CompactionPart)
        ]
        assert notes == [capability_module.SET_ASIDE_NOTE]
        assert events == [
            CompactionEvent(kind="history_shelved", reason=FILTERED_REASON, calls_shelved=0)
        ]

    async def test_signed_reasoning_goes_back_without_its_signature(self):
        """A signature vouches for the text it came with; Anthropic refuses one on other text."""
        model = _Filtered()
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("how do I fetch the font")]),
            ModelResponse(
                parts=[
                    ThinkingPart(
                        f"Something like {COMMAND}", signature="sig", provider_name="anthropic"
                    ),
                    TextPart("Use curl."),
                ]
            ),
        ]

        await Agent(FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]).run(
            "thanks", message_history=history, deps=_deps()
        )

        thinking = [
            part
            for message in model.sent[1]
            for part in message.parts
            if isinstance(part, ThinkingPart)
        ]
        assert [(part.content, part.signature) for part in thinking] == [
            (capability_module.REASONING_PLACEHOLDER, None)
        ]

    @pytest.mark.parametrize(
        ("part", "sent"),
        [
            pytest.param(
                ThinkingPart(
                    f"Something like {COMMAND}",
                    id="rs_1",
                    signature="encrypted",
                    provider_name="openai",
                ),
                (capability_module.REASONING_PLACEHOLDER, "encrypted"),
                id="openai-item-keeps-its-encrypted-reasoning",
            ),
            pytest.param(
                ThinkingPart("", id="redacted", signature="sealed", provider_name="anthropic"),
                ("", "sealed"),
                id="part-without-text-is-left-alone",
            ),
        ],
    )
    async def test_reasoning_a_provider_needs_back_keeps_its_signature(
        self, part: ThinkingPart, sent: tuple[str, str]
    ):
        model = _Filtered()
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("how do I fetch the font")]),
            ModelResponse(
                parts=[part, ThinkingPart(f"Something like {COMMAND}"), TextPart("Use curl.")]
            ),
        ]

        await Agent(FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]).run(
            "thanks", message_history=history, deps=_deps()
        )

        thinking = [
            part
            for message in model.sent[1]
            for part in message.parts
            if isinstance(part, ThinkingPart)
        ]
        assert (thinking[0].content, thinking[0].signature) == sent
        assert thinking[1].content == capability_module.REASONING_PLACEHOLDER

    async def test_the_note_joins_an_earlier_summary(self):
        model = _Filtered()
        history: list[ModelMessage] = [
            ModelRequest(parts=[CompactionPart(content="Earlier: fonts.", kind="summary")]),
            ModelRequest(parts=[UserPromptPart("how do I fetch the font")]),
            ModelResponse(parts=[ThinkingPart(f"Something like {COMMAND}"), TextPart("Use curl.")]),
        ]

        await Agent(FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]).run(
            "thanks", message_history=history, deps=_deps()
        )

        notes = [
            part.content
            for message in model.sent[1]
            for part in message.parts
            if isinstance(part, CompactionPart)
        ]
        assert notes == [f"Earlier: fonts.\n\n{capability_module.SET_ASIDE_NOTE}"]

    def test_a_note_is_not_repeated_or_put_in_a_provider_compaction(self):
        note = capability_module.SET_ASIDE_NOTE
        marked = capability_module._with_note(
            [ModelRequest(parts=[CompactionPart(content=None, kind="truncation")])]
        )
        assert marked is not None and marked[1].content == note
        again = capability_module._with_note(marked[0])
        assert again is not None and again[1].content == note
        provider: list[ModelMessage] = [
            ModelResponse(parts=[CompactionPart(encrypted_content="e", provider_name="x")])
        ]
        assert capability_module._with_note(provider) is None

    async def test_reasoning_that_cannot_be_marked_is_reported(self):
        model = _Filtered()
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("how do I fetch the font")]),
            ModelResponse(parts=[ThinkingPart(f"Something like {COMMAND}"), TextPart("Use curl.")]),
        ]
        with (
            patch.object(capability_module, "_with_note", return_value=None),
            pytest.raises(RequestFilteredError),
        ):
            await Agent(
                FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]
            ).run("thanks", message_history=history, deps=_deps())
        assert len(model.sent) == 2

    async def test_an_earlier_reply_that_repeats_the_command_is_set_aside_last(self):
        """The reply that ended a refused turn spelled the command out in prose
        (VM, 28 December 2026), and every later turn was refused for it."""
        model = _Filtered()
        events: list[CompactionEvent] = []
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("write the script")]),
            ModelResponse(parts=[TextPart(f"I could not run it: {COMMAND}")]),
        ]

        result = await Agent(
            FunctionModel(model), capabilities=[HistoryShelf(budget=RecoveryBudget())]
        ).run("which files are there?", message_history=history, deps=_deps(events))

        assert result.output == "ok"
        assert len(model.sent) == 2
        texts = [
            part.content
            for message in model.sent[1]
            for part in message.parts
            if isinstance(part, UserPromptPart | TextPart)
        ]
        assert texts == [
            capability_module.MESSAGE_PLACEHOLDER,
            capability_module.REPLY_PLACEHOLDER,
            "which files are there?",
        ]
        assert len(events) == 1

    def test_words_already_set_aside_are_left_as_they_are(self):
        reply = ModelResponse(parts=[TextPart(capability_module.REPLY_PLACEHOLDER)])
        assert capability_module._set_aside_words(reply) is reply
        image = ImageUrl("https://example.com/a.png")
        message = ModelRequest(parts=[UserPromptPart(["look", image])])
        rebuilt = capability_module._set_aside_words(message)
        prompt = rebuilt.parts[0]
        assert isinstance(prompt, UserPromptPart)
        assert prompt.content == [capability_module.MESSAGE_PLACEHOLDER, image]
        assert capability_module._set_aside_words(rebuilt) is rebuilt
        returns = ModelRequest(parts=[ToolReturnPart("execute", "ok", tool_call_id="c1")])
        assert capability_module._without_words([returns], 1) == ([returns], False)

    def test_a_history_without_a_prompt_starts_its_turn_at_the_top(self):
        assert capability_module._current_turn_start([ModelResponse(parts=[TextPart("x")])]) == 0


class TestThreshold:
    async def test_earlier_calls_are_set_aside_past_the_threshold(self):
        seen: list[list[ModelMessage]] = []

        def answer(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            seen.append(messages)
            return ModelResponse(parts=[TextPart("ok")])

        history = [
            *_earlier_turn("old", "x" * 8_000, "first"),
            *_earlier_turn("recent", "y", "second"),
        ]
        events: list[CompactionEvent] = []
        await Agent(
            FunctionModel(answer), capabilities=[HistoryShelf(trigger_tokens=1_000, keep_turns=1)]
        ).run("third", message_history=history, deps=_deps(events))

        calls = {
            part.tool_call_id: part.args_as_json_str()
            for message in seen[0]
            for part in message.parts
            if isinstance(part, ToolCallPart)
        }
        assert calls == {"old": "{}", "recent": json.dumps({"command": "y"}, separators=(",", ":"))}
        assert events[0].reason == THRESHOLD_REASON

    async def test_one_long_turn_keeps_only_its_newest_calls(self):
        """A history that is one working turn has no earlier turn to set aside, and
        handing it to the summary would buy a model call clearing could have saved."""
        seen: list[list[ModelMessage]] = []

        def answer(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            seen.append(messages)
            return ModelResponse(parts=[TextPart("ok")])

        calls = [f"c{i}" for i in range(6)]
        history: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("build the deck")])]
        for call_id in calls:
            history.append(
                ModelResponse(
                    parts=[ToolCallPart("execute", {"command": "x" * 3_000}, tool_call_id=call_id)]
                )
            )
            history.append(
                ModelRequest(parts=[ToolReturnPart("execute", "r" * 3_000, tool_call_id=call_id)])
            )
        history.append(ModelResponse(parts=[TextPart("done")]))
        events: list[CompactionEvent] = []

        await Agent(
            FunctionModel(answer), capabilities=[HistoryShelf(trigger_tokens=1_000, keep_turns=1)]
        ).run("next", message_history=history, deps=_deps(events))

        cleared = {
            part.tool_call_id
            for message in seen[0]
            for part in message.parts
            if isinstance(part, ToolCallPart) and part.args_as_json_str() == "{}"
        }
        assert cleared == {"c0", "c1", "c2"}
        assert events == [
            CompactionEvent(kind="history_shelved", reason=THRESHOLD_REASON, calls_shelved=3)
        ]

    async def test_under_the_threshold_nothing_is_set_aside(self):
        seen: list[list[ModelMessage]] = []

        def answer(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            seen.append(messages)
            return ModelResponse(parts=[TextPart("ok")])

        await Agent(
            FunctionModel(answer), capabilities=[HistoryShelf(trigger_tokens=1_000_000)]
        ).run("next", message_history=_earlier_turn(), deps=_deps())
        assert _carries_trigger(seen[0])

    async def test_a_failed_call_is_read_back_as_the_transcript_masks_it(self):
        history = _earlier_turn()
        history[2] = ModelRequest(
            parts=[
                ToolReturnPart(
                    "execute",
                    "GET https://x.test/?token=hunter2 failed",
                    tool_call_id="c1",
                    outcome="failed",
                )
            ]
        )
        shelf = _Watched(budget=RecoveryBudget())
        await Agent(FunctionModel(_Filtered()), capabilities=[shelf]).run(
            "next", message_history=history, deps=_deps()
        )
        assert "hunter2" not in shelf.runs[0].shelved["c1"].result
        assert "execute" in shelf.runs[0].shelved["c1"].result

    async def test_nothing_to_set_aside_declines(self):
        shelf = HistoryShelf(trigger_tokens=1_000)
        result = await Agent(
            FunctionModel(lambda _m, _i: ModelResponse(parts=[TextPart("ok")])),
            capabilities=[shelf],
        ).run("x" * 20_000, deps=_deps())
        assert result.output == "ok"
        assert shelf.shelved == {}

    async def test_a_compaction_it_did_not_ask_for_is_declined(self):
        request = CompactionRequest(
            reason="manual",
            messages=_earlier_turn(),
            conversation_request=CompactionModelRequest(
                model=FunctionModel(lambda _m, _i: ModelResponse(parts=[])),
                settings=None,
                parameters=ModelRequestParameters(),
            ),
        )
        assert await HistoryShelf().compact_history(SimpleNamespace(), request) is None  # type: ignore[arg-type]


AGENT = uuid4()


class TestRecall:
    def _ctx(self, conversation_id: Any = None, *, named: str | None = None) -> Any:
        """A run whose history names the call `named`, as a pointer does."""
        answered = ToolReturnPart("execute", "[Set aside]", tool_call_id=named or "other")
        return SimpleNamespace(
            deps=SimpleNamespace(conversation_id=conversation_id, agent_id=AGENT),
            messages=[ModelRequest(parts=[answered]), ModelResponse(parts=[TextPart("ok")])],
            last_attempt=False,
        )

    @pytest.mark.security
    async def test_what_it_reads_back_is_never_public(self):
        """The call may be one its author hid, and a reader is told so by the original."""
        (tool,) = HistoryShelfToolset({}).tools.values()
        assert tool.ui_visibility == "redacted"

    async def test_a_call_set_aside_in_this_run_is_read_from_memory(self):
        tools = HistoryShelfToolset({"c1": ShelvedCall("execute", '{"command": "ls"}', "a.txt")})
        text = await tools.recall_tool_call(self._ctx(), "c1")
        assert text == 'Tool: execute\nArguments:\n{"command": "ls"}\nResult:\na.txt'

    async def test_a_call_a_filter_refused_is_not_read_back(self):
        tools = HistoryShelfToolset(
            {"c1": ShelvedCall("execute", json.dumps({"command": COMMAND}), "ok", refused=True)}
        )
        assert await tools.recall_tool_call(self._ctx(), "c1") == REFUSED_ANSWER

    async def test_a_call_a_filter_refused_in_an_earlier_turn_is_not_read_back(self):
        """A new run starts with an empty shelf; the refusal is known from the note."""
        answered = ToolReturnPart("execute", "", tool_call_id="c1")
        answered = ToolReturnPart("execute", refused_pointer(answered), tool_call_id="c1")
        ctx = SimpleNamespace(
            deps=SimpleNamespace(conversation_id=uuid4(), agent_id=AGENT),
            messages=[ModelRequest(parts=[answered])],
            last_attempt=False,
        )
        record = AsyncMock()
        with patch.object(toolset_module.conversation_repo, "recorded_tool_call", record):
            assert await HistoryShelfToolset({}).recall_tool_call(ctx, "c1") == REFUSED_ANSWER
        record.assert_not_awaited()

    async def test_a_long_call_comes_a_page_at_a_time(self):
        tools = HistoryShelfToolset({"c1": ShelvedCall("read", "{}", "z" * (PAGE_CHARS + 10))})
        first = await tools.recall_tool_call(self._ctx(), "c1")
        assert first.endswith(f"Call {RECALL_TOOL_NAME} again with offset={PAGE_CHARS}.]")
        rest = await tools.recall_tool_call(self._ctx(), "c1", offset=PAGE_CHARS)
        assert "more characters" not in rest

    async def test_an_earlier_call_is_read_from_the_transcript(self):
        conversation = uuid4()
        record = AsyncMock(
            return_value=RecordedToolCall("execute", {"command": "ls"}, None, "failed")
        )
        with (
            patch.object(toolset_module, "get_db_context") as db,
            patch.object(toolset_module.conversation_repo, "recorded_tool_call", record),
        ):
            db.return_value.__aenter__.return_value = object()
            text = await HistoryShelfToolset({}).recall_tool_call(
                self._ctx(conversation, named="c9"), "c9"
            )
        assert "(no result recorded; the call failed)" in text
        assert record.await_args.kwargs == {
            "conversation_id": conversation,
            "tool_call_id": "c9",
            "tool_name": "execute",
            "agent_id": AGENT,
        }

    @pytest.mark.security
    async def test_an_id_the_runs_history_does_not_name_is_never_looked_up(self):
        """In a shared conversation a person may paste the id of a call hidden from them."""
        record = AsyncMock()
        with (
            patch.object(toolset_module.conversation_repo, "recorded_tool_call", record),
            pytest.raises(ModelRetry),
        ):
            await HistoryShelfToolset({}).recall_tool_call(self._ctx(uuid4()), "pasted")
        record.assert_not_awaited()

    async def test_an_unknown_id_steers_the_model(self):
        record = AsyncMock(return_value=None)
        with (
            patch.object(toolset_module, "get_db_context") as db,
            patch.object(toolset_module.conversation_repo, "recorded_tool_call", record),
        ):
            db.return_value.__aenter__.return_value = object()
            with pytest.raises(ModelRetry):
                await HistoryShelfToolset({}).recall_tool_call(
                    self._ctx(uuid4(), named="nope"), "nope"
                )

    async def test_without_a_conversation_nothing_is_recorded(self):
        with pytest.raises(ModelRetry):
            await HistoryShelfToolset({}).recall_tool_call(self._ctx(None, named="c1"), "c1")

    def test_the_pointer_names_the_call_and_nothing_it_said(self):
        part = ToolReturnPart("execute", COMMAND, tool_call_id="c1")
        assert TRIGGER not in pointer(part)
        assert '"c1"' in pointer(part)

    def test_the_toolset_is_built_once(self):
        shelf = HistoryShelf()
        assert shelf.get_toolset() is shelf.get_toolset()


class TestRegistration:
    def test_it_is_registered_with_its_one_tool(self):
        load_builtins()
        definition = get("history_shelf")
        assert [tool.id for tool in definition.tools] == [RECALL_TOOL_NAME]
        assert definition.config_schema is HistoryShelfConfig

    def test_a_binding_builds_its_config(self):
        [built] = build(
            [
                CapabilityBinding(
                    capability_id="history_shelf",
                    config={"trigger_tokens": 200_000, "keep_turns": 2},
                )
            ]
        )
        assert isinstance(built, HistoryShelf)
        assert (built.trigger_tokens, built.keep_turns, built.recover_filtered_requests) == (
            200_000,
            2,
            True,
        )

    def test_an_empty_binding_recovers_only(self):
        [built] = build([CapabilityBinding(capability_id="history_shelf")])
        assert isinstance(built, HistoryShelf)
        assert built.trigger_tokens is None


class TestGaugeCeiling:
    """The chat's gauge divides by the ceiling compaction works to."""

    async def test_a_fixed_trigger_is_what_the_gauge_divides_by(self):
        from unittest.mock import MagicMock

        from app.repositories.agent import published_compaction_windows

        fixed, window, both, neither = uuid4(), uuid4(), uuid4(), uuid4()
        rows = [
            (fixed, [{"id": "compaction", "config": {"trigger_tokens": 200_000}}]),
            (window, [{"id": "compaction", "config": {"context_window": 128_000}}]),
            (
                both,
                [
                    {
                        "id": "compaction",
                        "config": {"context_window": 128_000, "trigger_tokens": 200_000},
                    }
                ],
            ),
            (
                neither,
                [
                    {"id": "history_shelf", "config": {"trigger_tokens": 150_000}},
                    {"id": "compaction"},
                ],
            ),
        ]
        result = MagicMock()
        result.all.return_value = rows
        db = AsyncMock()
        db.execute.return_value = result

        found = await published_compaction_windows(db, version_ids=[fixed, window, both, neither])

        assert found == {fixed: 200_000, window: 128_000, both: 128_000}
