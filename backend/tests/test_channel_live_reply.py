"""An answer a chat can watch being written (#514).

A channel bot posted one finished message and nothing before it, so a question
that took twelve seconds and three tool calls bought twelve seconds of silence -
indistinguishable from a bot that had crashed. The silence was longest exactly
when the most was happening, because a tool call produces no text at all while
it runs.

What is asserted here is the part that is the same on every platform: what the
message says at each moment, and how often it is rewritten. How a given platform
posts and edits is its adapter's business.
"""

import contextlib
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.test import TestModel

from app.agents.capabilities import CapabilityBinding, build
from app.agents.compaction_events import CompactionEvent
from app.agents.deps import AgentDeps
from app.core.tool_identity import ToolIdentity
from app.services.agent_runner import AgentRunnerService
from app.services.channels.live_reply import (
    EDIT_INTERVAL,
    WORKING,
    LiveReply,
    StreamedReply,
    channel_stream,
    doing,
)


@contextlib.asynccontextmanager
async def _yielding(value: object) -> AsyncIterator[object]:
    """`prepared.iterate` as an async context manager, without a real agent."""
    yield value


pytestmark = pytest.mark.anyio


class _Clock:
    """A hand-wound clock, so the throttle is tested rather than waited for."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += seconds


def _reply() -> tuple[LiveReply, AsyncMock, _Clock]:
    push = AsyncMock()
    clock = _Clock()
    return LiveReply(push, now=clock), push, clock


class TestWhatTheMessageSays:
    async def test_a_tool_says_what_it_is_doing_at_once(self):
        """This is the message that breaks the silence - a status arriving a
        second late has missed most of the point."""
        reply, push, _clock = _reply()

        await reply.working_on(doing("web_search"))

        push.assert_awaited_once_with("Searching the web…")

    async def test_the_message_opens_as_an_ellipsis_and_nothing_more(self):
        """A sentence claims more than "your question arrived": it reads as the
        answer starting, and has to be deleted a second later when the real one
        does. Every chat client already reads three dots this way."""
        reply, push, _clock = _reply()

        await reply.add("")

        assert push.await_args is None or push.await_args.args[0] == WORKING

    async def test_a_tool_nobody_wrote_a_sentence_for_falls_back(self):
        """A person watching a chat should not have to learn that
        `mcp_github_list_pull_requests` is a thing this product has - but by then
        something is happening, so it says so rather than showing the ellipsis."""
        assert doing("mcp_github_list_pull_requests") == "Working on it…"

    async def test_text_replaces_the_status_once_there_is_any(self):
        """A status line under an answer that has started arriving is noise."""
        reply, push, clock = _reply()
        await reply.working_on("Searching the web…")

        clock.tick(EDIT_INTERVAL)
        await reply.add("Here is ")

        assert push.await_args.args[0] == "Here is "

    async def test_a_status_does_not_overwrite_an_answer_in_progress(self):
        """A second tool call after the model has started writing must not wipe
        out what somebody is already reading."""
        reply, push, clock = _reply()
        clock.tick(EDIT_INTERVAL)
        await reply.add("Here is ")
        push.reset_mock()

        await reply.working_on("Drawing a chart…")

        push.assert_not_awaited()

    async def test_the_whole_answer_is_kept_not_just_the_last_fragment(self):
        reply, _push, clock = _reply()
        await reply.add("Here ")
        clock.tick(EDIT_INTERVAL)
        await reply.add("we go")

        assert reply.text == "Here we go"


class TestHowOftenItIsRewritten:
    async def test_fragments_inside_one_interval_cost_one_edit(self):
        """Editing per token is hundreds of writes a second against somebody
        else's self-hosted server, and all three platforms rate-limit."""
        reply, push, clock = _reply()
        clock.tick(EDIT_INTERVAL)

        for word in ("a ", "b ", "c ", "d "):
            await reply.add(word)

        push.assert_awaited_once_with("a ")

    async def test_the_next_interval_pushes_again(self):
        reply, push, clock = _reply()
        clock.tick(EDIT_INTERVAL)
        await reply.add("a ")
        clock.tick(EDIT_INTERVAL)
        await reply.add("b")

        assert push.await_count == 2
        assert push.await_args.args[0] == "a b"

    async def test_unchanged_text_is_not_rewritten(self):
        """A model that pauses mid-sentence should not cost a write per second
        saying the same thing."""
        reply, push, clock = _reply()
        await reply.working_on("Searching the web…")
        clock.tick(EDIT_INTERVAL * 5)
        await reply.working_on("Searching the web…")

        push.assert_awaited_once()

    async def test_a_failed_edit_costs_that_frame_and_nothing_else(self):
        """The answer is sent whole at the end whatever happened here, so a
        platform that rate-limited us mid-answer must not also lose it."""
        push = AsyncMock(side_effect=RuntimeError("429"))
        clock = _Clock()
        reply = LiveReply(push, now=clock)

        await reply.working_on("Searching the web…")
        clock.tick(EDIT_INTERVAL)
        await reply.add("and here is the answer")

        assert reply.text == "and here is the answer"


class TestWhichHalfOfTheRunnerIsUsed:
    """One settle path, two ways of getting an answer into it.

    Both go through `_run`, so a channel that watches an answer being written is
    metered exactly like an HTTP caller that waits for it. A second copy of the
    settle path is how the streaming chat came to bill nothing for a year
    (agenticos#16).
    """

    async def _answer(self, *, stream, deferred=None):
        prepared = MagicMock()
        prepared.execute = AsyncMock(return_value="waited for")

        agent_run = MagicMock()
        agent_run.result = "streamed"
        prepared.iterate = MagicMock(return_value=_yielding(agent_run))

        result = await AgentRunnerService._answer(
            prepared,
            user_prompt="hi",
            message_history=None,
            deferred_tool_results=deferred,
            stream=stream,
        )
        return result, prepared

    async def test_a_surface_that_cannot_stream_waits_for_the_answer(self):
        result, prepared = await self._answer(stream=None)

        assert result == "waited for"
        prepared.iterate.assert_not_called()

    async def test_a_stream_drives_the_graph_instead(self):
        driven = AsyncMock()

        result, prepared = await self._answer(stream=driven)

        assert result == "streamed"
        prepared.execute.assert_not_awaited()
        driven.assert_awaited_once()

    async def test_a_resumed_run_streams_the_graph_with_its_decisions(self):
        deferred = object()
        result, prepared = await self._answer(stream=AsyncMock(), deferred=deferred)
        assert result == "streamed"
        prepared.execute.assert_not_awaited()
        assert prepared.iterate.call_args.kwargs["deferred_tool_results"] is deferred


class TestTheFinalEditNeverLosesTheAnswer:
    """`live_reply` promises the answer arrives whole at the end whatever
    happened. `_deliver` edits the watched placeholder into the final answer; a
    failed edit must fall through to a fresh post with the whole answer, not
    blank it and post an empty message under a `…` that never resolves.
    """

    @staticmethod
    def _answered(**overrides: object) -> MagicMock:
        answered = MagicMock()
        answered.awaiting_approval_run_id = overrides.get("awaiting_approval_run_id")
        answered.image_png = overrides.get("image_png")
        answered.attachments = overrides.get("attachments", [])
        return answered

    @staticmethod
    def _router() -> tuple[object, AsyncMock]:
        from app.services.channels.router import ChannelMessageRouter

        router = ChannelMessageRouter()
        router._send_reply = AsyncMock()  # type: ignore[method-assign]
        return router, router._send_reply

    async def test_a_failed_final_edit_reposts_the_whole_answer(self):
        router, send_reply = self._router()
        adapter = MagicMock(update_reply=AsyncMock(side_effect=RuntimeError("rate limited")))
        incoming = MagicMock(platform="mattermost", platform_chat_id="c1")

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            await router._deliver(
                MagicMock(api_base_url=None), incoming, "the whole answer", self._answered(), "h1"
            )

        send_reply.assert_awaited_once()
        assert send_reply.await_args.args[2] == "the whole answer"

    async def test_telegram_saying_the_message_is_not_modified_does_not_repost(self, monkeypatch):
        """The streamed text already equals the answer, so Telegram refuses the
        identical edit with a 400. The answer is on screen; posting it again doubles it."""
        import contextlib

        from aiogram.exceptions import TelegramBadRequest

        from app.services.channels.telegram import TelegramAdapter

        bot = MagicMock()
        bot.edit_message_text = AsyncMock(
            side_effect=TelegramBadRequest(
                MagicMock(), "Bad Request: message is not modified: specified new message content"
            )
        )

        @contextlib.asynccontextmanager
        async def fake_bot(token: str, **_: Any):
            yield bot

        monkeypatch.setattr(TelegramAdapter, "_bot", staticmethod(fake_bot))
        router, send_reply = self._router()
        incoming = MagicMock(platform="telegram", platform_chat_id="42")

        with (
            patch("app.services.channels.router.get_adapter", return_value=TelegramAdapter()),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            await router._deliver(
                MagicMock(api_base_url=None), incoming, "the whole answer", self._answered(), "5"
            )

        bot.edit_message_text.assert_awaited_once()
        send_reply.assert_not_awaited()

    async def test_a_successful_edit_with_no_extra_posts_nothing_further(self):
        router, send_reply = self._router()
        adapter = MagicMock(update_reply=AsyncMock())
        incoming = MagicMock(platform="mattermost", platform_chat_id="c1")

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            await router._deliver(
                MagicMock(api_base_url=None), incoming, "answered", self._answered(), "h1"
            )

        send_reply.assert_not_awaited()

    async def test_an_answer_partly_delivered_by_the_final_edit_is_not_posted_again(self):
        from app.services.channels.exceptions import PartlyDelivered

        router, send_reply = self._router()
        partly = PartlyDelivered(
            message="x", details={"platform": "telegram", "delivered": 2, "pieces": 3}
        )
        adapter = MagicMock(update_reply=AsyncMock(side_effect=partly))
        incoming = MagicMock(platform="telegram", platform_chat_id="42")

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            await router._deliver(
                MagicMock(api_base_url=None), incoming, "long answer", self._answered(), "h1"
            )
            await router._post_failure(MagicMock(api_base_url=None), incoming, "h1", "Sorry")

        send_reply.assert_not_awaited()

    async def test_the_thumbs_go_under_the_message_that_ends_a_split_answer(self):
        router, _ = self._router()
        adapter = MagicMock(update_reply=AsyncMock(return_value="h9"), offer_feedback=AsyncMock())
        incoming = MagicMock(platform="telegram", platform_chat_id="42")
        answered = self._answered()
        answered.run_id = "run-1"
        answered.status = "completed"

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            await router._deliver(
                MagicMock(api_base_url=None, rate_answers=True),
                incoming,
                "long answer",
                answered,
                "h1",
            )

        assert adapter.offer_feedback.await_args.args[2] == "h9"

    async def test_only_the_final_edit_is_marked_final(self):
        """The final edit carries the whole answer and may be formatted; an edit
        mid-stream holds half-written Markdown and must not be."""
        router, _ = self._router()
        adapter = MagicMock(
            begin_reply=AsyncMock(return_value="h1"), update_reply=AsyncMock(), typing=AsyncMock()
        )
        bot = MagicMock(api_base_url=None)
        incoming = MagicMock(platform="telegram", platform_chat_id="42")

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            live, handle = await router._open_reply(bot, incoming)
            assert live is not None and handle is not None
            await live.add("**half")
            await router._deliver(bot, incoming, "**whole**", self._answered(), handle)
            await router._post_failure(bot, incoming, handle, "Sorry, that failed.")

        finals = [call.args[1].final for call in adapter.update_reply.await_args_list]
        assert finals == [False, True, True]


class TestTheMentionPlaceholderOpensOnlyIfSomethingIsSaid:
    """A handle that names a colleague, not an agent of ours, raises before a
    token is streamed. The eager placeholder used to be posted before that was
    known, so the bot left a "…" hanging under two people's conversation
    (agenticos#634). Opened lazily, the first push is what posts it, and a run
    that streams nothing posts nothing.
    """

    @staticmethod
    def _router() -> object:
        from app.services.channels.router import ChannelMessageRouter

        return ChannelMessageRouter()

    async def test_a_reply_that_never_pushes_opens_no_placeholder(self):
        adapter = MagicMock(begin_reply=AsyncMock(return_value="h1"), update_reply=AsyncMock())

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            _live, handle_of = self._router()._lazy_reply(
                MagicMock(api_base_url=None),
                MagicMock(platform="mattermost", platform_chat_id="c1"),
            )

        adapter.begin_reply.assert_not_awaited()
        assert handle_of() is None

    async def test_the_first_push_posts_the_placeholder_and_captures_the_handle(self):
        adapter = MagicMock(begin_reply=AsyncMock(return_value="h1"), update_reply=AsyncMock())

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            live, handle_of = self._router()._lazy_reply(
                MagicMock(api_base_url=None),
                MagicMock(platform="mattermost", platform_chat_id="c1"),
            )
            await live.add("the answer as it arrives")

        adapter.begin_reply.assert_awaited_once()
        assert handle_of() == "h1"


class TestAnEmptyAnswerTellsItsReasonsApart:
    """An empty turn is not always a parked approval. Budget and a bare empty
    answer must not be told "that needs approval", which points at a decision
    that was never raised."""

    @staticmethod
    def _answered(
        *, run_id: object = None, status: object, acts_as_agent: bool = False
    ) -> MagicMock:
        answered = MagicMock()
        answered.awaiting_approval_run_id = run_id
        answered.status = status
        answered.acts_as_agent = acts_as_agent
        return answered

    def test_a_parked_run_links_to_the_decision(self):
        from app.db.models.agent_run import RunStatus
        from app.services.channels.router import _empty_answer

        message = _empty_answer(self._answered(run_id="run-9", status=RunStatus.AWAITING_APPROVAL))

        assert "needs approval" in message
        assert "run-9" in message

    @pytest.mark.security
    def test_a_parked_agent_run_says_a_person_decides(self, monkeypatch):
        from app.core.config import settings
        from app.db.models.agent_run import RunStatus
        from app.services.channels.formatting import WAITS_FOR_A_PERSON
        from app.services.channels.router import _empty_answer

        monkeypatch.setattr(settings, "FRONTEND_URL", "https://console.example.test")
        message = _empty_answer(
            self._answered(run_id="run-9", status=RunStatus.AWAITING_APPROVAL, acts_as_agent=True)
        )

        assert message == WAITS_FOR_A_PERSON
        assert "run-9" not in message
        assert "console.example.test" not in message
        assert "runs?run=" not in message

    def test_a_budget_stop_says_the_ceiling_was_hit_not_approval(self):
        from app.db.models.agent_run import RunStatus
        from app.services.channels.router import _empty_answer

        message = _empty_answer(self._answered(status=RunStatus.BUDGET_EXCEEDED))

        assert "usage limit" in message
        assert "approval" not in message

    def test_a_run_stopped_for_looping_says_so(self):
        from app.db.models.agent_run import RunStatus
        from app.services.channels.router import _empty_answer

        message = _empty_answer(self._answered(status=RunStatus.LOOP_STOPPED))

        assert "kept repeating" in message

    def test_a_run_waiting_on_an_answer_says_a_question_follows(self):
        """The question itself follows as its own message with buttons (#2064)."""
        from app.db.models.agent_run import RunStatus
        from app.services.channels.router import _empty_answer

        message = _empty_answer(self._answered(status=RunStatus.AWAITING_ANSWER))

        assert "question" in message and "approval" not in message

    def test_an_answer_empty_for_any_other_reason_does_not_claim_approval(self):
        from app.db.models.agent_run import RunStatus
        from app.services.channels.router import _empty_answer

        for status in (RunStatus.FAILED, RunStatus.COMPLETED):
            message = _empty_answer(self._answered(status=status))
            assert "approval" not in message
            assert "usage limit" not in message


class TestTheReplySpeaksTheSendersLanguage:
    """The router hands the sender's language to what the channel shows while the
    agent works. Without it every status falls back to English and every test that
    builds a `LiveReply` by hand still passes."""

    async def test_a_mention_reply_says_its_statuses_in_the_senders_language(self):
        from app.services.channels.base import AnswerStep
        from app.services.channels.router import ChannelMessageRouter

        adapter = MagicMock(begin_reply=AsyncMock(return_value="h1"), update_reply=AsyncMock())
        incoming = MagicMock(platform="mattermost", platform_chat_id="c1", locale="fr")

        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
        ):
            live, _handle_of = ChannelMessageRouter()._lazy_reply(
                MagicMock(api_base_url=None), incoming
            )
            await live.step(AnswerStep("c1", "Je cherche sur le web…", "in_progress"))
            await live.step(AnswerStep("c1", "Je cherche sur le web…", "complete"))

        edited = adapter.update_reply.await_args.args[1]
        assert edited.text == "Je prépare la réponse…"
        assert edited.locale == "fr"

    async def test_a_tool_call_is_named_in_the_senders_language(self):
        sink = MagicMock(step=AsyncMock(), add=AsyncMock())
        node = MagicMock()
        stream = MagicMock()

        async def _events() -> Any:
            yield FunctionToolCallEvent(
                part=ToolCallPart(tool_name="web_search", args="{}", tool_call_id="c1")
            )

        stream.__aenter__ = AsyncMock(return_value=_events())
        stream.__aexit__ = AsyncMock(return_value=False)
        node.stream = MagicMock(return_value=stream)

        async def _nodes() -> AsyncIterator[object]:
            yield node

        agent_run = MagicMock()
        agent_run.ctx = SimpleNamespace(deps=SimpleNamespace(user_deps=AgentDeps()))
        agent_run.__aiter__ = lambda _self: _nodes()

        with (
            patch.object(Agent, "is_model_request_node", return_value=False),
            patch.object(Agent, "is_call_tools_node", return_value=True),
        ):
            await channel_stream(sink, "fr")(agent_run)

        assert sink.step.await_args.args[0].title == "Je cherche sur le web…"


@pytest.mark.security
async def test_a_channel_never_shows_a_hidden_call_or_what_its_result_named():
    """The channel's members are not the agent's configurers, so each sees the redacted view."""
    sink = MagicMock(step=AsyncMock(), add=AsyncMock())
    found = {"results": [{"url": "https://example.com/a", "title": "A"}]}
    deps = AgentDeps()
    deps.tool_definitions["look_up_account"] = ToolIdentity(ui_visibility="private")
    deps.tool_definitions["web_search"] = ToolIdentity(ui_visibility="redacted")
    deps.tool_identities["approved"] = ToolIdentity(ui_visibility="private")

    def called(name: str, call_id: str) -> FunctionToolCallEvent:
        return FunctionToolCallEvent(part=ToolCallPart(name, {}, tool_call_id=call_id))

    def returned(name: str, call_id: str) -> FunctionToolResultEvent:
        return FunctionToolResultEvent(part=ToolReturnPart(name, found, tool_call_id=call_id))

    async def _events() -> Any:
        for event in (
            called("look_up_account", "private"),
            returned("look_up_account", "private"),
            called("web_search", "redacted"),
            returned("web_search", "redacted"),
            returned("pay", "approved"),
        ):
            yield event

    stream = MagicMock()
    stream.__aenter__ = AsyncMock(return_value=_events())
    stream.__aexit__ = AsyncMock(return_value=False)
    node = MagicMock()
    node.stream = MagicMock(return_value=stream)

    async def _nodes() -> AsyncIterator[object]:
        yield node

    agent_run = MagicMock()
    agent_run.ctx = SimpleNamespace(deps=SimpleNamespace(user_deps=deps))
    agent_run.__aiter__ = lambda _self: _nodes()
    with (
        patch.object(Agent, "is_model_request_node", return_value=False),
        patch.object(Agent, "is_call_tools_node", return_value=True),
    ):
        await channel_stream(sink, "en")(agent_run)

    steps = [call.args[0] for call in sink.step.await_args_list]
    assert [(step.id, step.status, step.sources) for step in steps] == [
        ("redacted", "in_progress", ()),
        ("redacted", "complete", ()),
        ("approved", "complete", ()),
    ]


class TestTheEventsTheStreamActuallyReads:
    """The consuming half, which had no test - and that is why the reply looked
    broken in every channel for as long as it did.

    Watching one, the answer appeared a sentence in, grew, and then jumped as the
    beginning arrived with the finished text. The cause was `channel_stream`
    listening to `PartDeltaEvent` alone: `PartStartEvent` carries the *first*
    chunk of a text part's content and no delta repeats it, so the streamed
    message was the answer minus its opening until the final send replaced the
    whole thing.

    Every test above this one drives `LiveReply` directly, which is correct and
    was never the broken half.
    """

    @staticmethod
    def _model_node(*events: object) -> Any:
        """A model-request node whose stream yields these events."""

        async def _events() -> Any:
            for event in events:
                yield event

        stream = MagicMock()
        stream.__aenter__ = AsyncMock(return_value=_events())
        stream.__aexit__ = AsyncMock(return_value=False)
        node = MagicMock()
        node.stream = MagicMock(return_value=stream)
        return node

    async def _driven(self, *events: object) -> LiveReply:
        reply, _push, _clock = _reply()
        node = self._model_node(*events)

        async def _nodes() -> AsyncIterator[object]:
            yield node

        agent_run = MagicMock()
        agent_run.ctx = SimpleNamespace(deps=SimpleNamespace(user_deps=AgentDeps()))
        agent_run.__aiter__ = lambda _self: _nodes()

        with (
            patch.object(Agent, "is_model_request_node", return_value=True),
            patch.object(Agent, "is_call_tools_node", return_value=False),
        ):
            await channel_stream(reply)(agent_run)
        return reply

    async def test_the_first_chunk_arrives_with_the_part_that_starts(self):
        """The defect, stated as the thing somebody saw: without this the reply
        opens mid-sentence."""
        reply = await self._driven(
            PartStartEvent(index=0, part=TextPart(content="Dzień ")),
            PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="dobry, ")),
            PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="w czym pomóc?")),
        )

        assert reply.text == "Dzień dobry, w czym pomóc?"

    async def test_a_second_text_part_contributes_its_own_first_chunk(self):
        """A model that says something, calls a tool and speaks again emits two
        text parts, and the second one opens the same way the first did."""
        reply = await self._driven(
            PartStartEvent(index=0, part=TextPart(content="Sprawdzam")),
            PartStartEvent(index=1, part=TextPart(content=" - gotowe.")),
        )

        assert reply.text == "Sprawdzam - gotowe."

    async def test_a_tool_call_starting_is_not_the_answer(self):
        """The same event fires for a tool call, and its arguments are not text
        somebody should read in a chat."""
        reply = await self._driven(
            PartStartEvent(index=0, part=ToolCallPart(tool_name="web_search", args="{}")),
            PartDeltaEvent(index=1, delta=TextPartDelta(content_delta="Znalazłem.")),
        )

        assert reply.text == "Znalazłem."

    async def test_thinking_is_not_the_answer_either(self):
        """A model that exposes its reasoning emits it as its own part kind, and a
        chat window is not where that belongs."""
        reply = await self._driven(
            PartStartEvent(index=0, part=ThinkingPart(content="the user wants...")),
            PartStartEvent(index=1, part=TextPart(content="Tak.")),
        )

        assert reply.text == "Tak."


class TestAScreenedAnswerInTheChat:
    """An agent with an output check, edited into a channel reply (#1900).

    The reply is rewritten about once a second while the answer arrives, and the
    output guardrail only read the finished answer - so the unredacted text was
    posted, and edited away a moment later. Every edit reads the stream screen's
    release now.
    """

    @pytest.mark.security
    async def test_no_edit_of_the_reply_shows_a_redacted_secret(self):
        secret = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"

        async def stream(_messages: Any, _info: Any) -> AsyncIterator[str]:
            yield "Here it is: sk-ant-api03-ABC"
            yield "DEFGHIJKLMNOPQR."

        agent = Agent(
            FunctionModel(stream_function=stream),
            capabilities=build(
                [CapabilityBinding(capability_id="guardrails", config={"redact_secrets_out": True})]
            ),
        )
        reply, push, clock = _reply()
        # Every chunk a second apart, so the throttle would push each one.
        push.side_effect = lambda _text: clock.tick(EDIT_INTERVAL)
        clock.tick(EDIT_INTERVAL)

        async with agent.iter("what is my key?") as agent_run:
            await channel_stream(reply)(agent_run)

        assert push.await_args_list
        assert all(secret not in call.args[0] for call in push.await_args_list)
        assert reply.text == "Here it is: [redacted:anthropic_key]."


class TestAParkedTurnOffersItsChoices:
    """A turn that stopped for somebody puts the choices in the chat (#2064, #2067)."""

    async def _run(
        self,
        parked_run_id: object,
        next_steps: list[str] | None = None,
        buttons: list[object] | None = None,
    ) -> tuple[AsyncMock, AsyncMock]:
        from app.services.channels.router import ChannelMessageRouter

        router = ChannelMessageRouter()
        answered = MagicMock(
            text="",
            refused=[],
            parked_run_id=parked_run_id,
            run_id="run-1",
            next_steps=next_steps or [],
            buttons=buttons or [],
            acts_as_agent=False,
        )
        offer = AsyncMock()
        offer_steps = AsyncMock()

        async def turn() -> object:
            return answered

        with (
            patch.object(router, "_deliver", new=AsyncMock()),
            patch("app.services.channels.router.ChannelPrompts") as prompts,
            patch("app.services.channels.router.ChannelNextSteps") as next_steps_service,
        ):
            prompts.return_value.offer = offer
            next_steps_service.return_value.offer = offer_steps
            handled = await router._run_turn(
                MagicMock(),
                MagicMock(platform="slack", platform_chat_id="C1:1.0", message_id=None),
                MagicMock(),
                run=turn(),
                handle=lambda: None,
                files=[],
                file_refusals=[],
            )
        assert handled is True
        return offer, offer_steps

    async def test_a_parked_run_is_offered_where_it_was_asked(self):
        offer, _ = await self._run("run-1")

        assert offer.await_args.kwargs == {
            "platform": "slack",
            "platform_chat_id": "C1:1.0",
            "run_id": "run-1",
        }

    async def test_explicit_buttons_replace_automatic_steps(self):
        from app.agents.capabilities.follow_ups._buttons import MessageButton

        buttons = [MessageButton(label="Open", url="https://example.org")]
        _, offer = await self._run(None, ["Other"], buttons)
        assert offer.await_args.kwargs["buttons"] == buttons
        assert offer.await_count == 1

    async def test_a_finished_run_offers_nothing(self):
        offer, offer_steps = await self._run(None)

        offer.assert_not_awaited()
        offer_steps.assert_not_awaited()

    async def test_a_finished_run_offers_the_next_steps_it_suggested(self):
        """Buttons in the chat, a press of which is the next message (#2301)."""
        offer, offer_steps = await self._run(None, ["Make it a table"])

        offer.assert_not_awaited()
        assert offer_steps.await_args.kwargs == {"run_id": "run-1", "steps": ["Make it a table"]}

    async def test_a_parked_run_offers_its_choices_rather_than_next_steps(self):
        _, offer_steps = await self._run("run-1", ["Make it a table"])

        offer_steps.assert_not_awaited()


async def test_a_long_tool_keeps_real_progress_visible_after_a_progress_sentence():
    from app.services.channels.base import AnswerStep

    reply, push, clock = _reply()
    await reply.add("I am checking the evidence.")
    await reply.step(AnswerStep("one", "Reading a web page…", "in_progress"))
    assert (
        "I am checking" in push.await_args.args[0]
        and "Reading a web page" in push.await_args.args[0]
    )
    clock.tick(65)
    await reply.pulse()
    assert "1m 5s" in push.await_args.args[0] and "0 steps finished" in push.await_args.args[0]
    await reply.step(AnswerStep("one", "Reading a web page…", "complete"))
    assert push.await_args.args[0] == "I am checking the evidence."
    assert reply.text == "I am checking the evidence."


async def test_progress_counts_unique_steps_and_retains_parallel_work():
    from app.services.channels.base import AnswerStep

    reply, push, clock = _reply()
    await reply.pulse()
    push.assert_not_awaited()
    await reply.step(AnswerStep("one", "First", "in_progress"))
    await reply.step(AnswerStep("two", "Second", "in_progress"))
    await reply.step(AnswerStep("two", "Second", "complete"))
    assert push.await_args.args[0] == "First"
    await reply.step(AnswerStep("two", "Second", "complete"))
    clock.tick(20)
    await reply.pulse()
    assert "1 steps finished" in push.await_args.args[0]


class TestARefusalBeforeAnAgentRun:
    """What a stranger is told when the turn is refused: one sentence, no cause."""

    @staticmethod
    async def _refused(exc: Exception, *, as_agent: bool) -> AsyncMock:
        from app.services.channels.router import ChannelMessageRouter

        router = ChannelMessageRouter()

        async def turn() -> object:
            raise exc

        post = AsyncMock()
        with (
            patch.object(router, "_post_failure", new=post),
            patch.object(router, "_discard_files", new=AsyncMock()),
        ):
            handled = await router._run_turn(
                MagicMock(),
                MagicMock(platform="whatsapp", platform_chat_id="US.1", bot_id="bot-7"),
                MagicMock(),
                run=turn(),
                handle=lambda: None,
                files=[],
                file_refusals=[],
                as_agent=as_agent,
            )
        assert handled is True
        return post

    @pytest.mark.security
    async def test_a_refusal_before_an_agent_run_is_neutral(self, caplog):
        from app.core.exceptions import BadRequestError
        from app.services.channels.formatting import STRANGER_REFUSAL

        with caplog.at_level("WARNING"):
            post = await self._refused(BadRequestError("Agent 'X' is archived"), as_agent=True)

        assert post.await_args.args[3] == STRANGER_REFUSAL
        record = next(r for r in caplog.records if r.getMessage() == "channel_turn_refused")
        assert record.error == "BadRequestError"
        assert record.bot_id == "bot-7"
        assert "archived" not in str(record.__dict__)

    @pytest.mark.security
    async def test_the_spending_refusal_keeps_its_own_message(self):
        from app.core.exceptions import NoSpendingLimitError

        post = await self._refused(NoSpendingLimitError(), as_agent=True)

        assert post.await_args.args[3] == NoSpendingLimitError.message

    async def test_a_member_turn_still_posts_the_refusal_message(self):
        from app.core.exceptions import BadRequestError

        post = await self._refused(BadRequestError("Agent 'X' is archived"), as_agent=False)

        assert post.await_args.args[3] == "Agent 'X' is archived"


class TestTheNextStepWriter:
    @staticmethod
    async def _finish(*, acts_as_agent: bool) -> MagicMock:
        from app.services.channels.router import ChannelMessageRouter

        router = ChannelMessageRouter()
        answered = MagicMock(
            text="done",
            refused=[],
            parked_run_id=None,
            run_id="run-1",
            next_steps=[],
            buttons=[],
            acts_as_agent=acts_as_agent,
        )

        async def turn() -> object:
            return answered

        with (
            patch.object(router, "_deliver", new=AsyncMock()),
            patch(
                "app.services.channels.router.conversation_repo.bind_channel_source",
                new=AsyncMock(),
            ),
            patch("app.core.background.spawn_after_commit") as spawn,
            patch("app.services.channels.next_steps.offer_after_answer", new=MagicMock()),
        ):
            await router._run_turn(
                MagicMock(),
                MagicMock(platform="whatsapp", platform_chat_id="US.1"),
                MagicMock(),
                run=turn(),
                handle=lambda: None,
                files=[],
                file_refusals=[],
            )
        return spawn

    async def test_an_agent_run_starts_no_next_step_writer(self):
        (await self._finish(acts_as_agent=True)).assert_not_called()

    async def test_a_member_run_still_starts_it(self):
        (await self._finish(acts_as_agent=False)).assert_called_once()


class TestWhatWasKeptBack:
    @pytest.mark.security
    def test_a_stranger_is_told_no_workspace_path(self):
        from app.services.channels.router import _kept_back

        [note] = _kept_back(["reports/q3.xlsx"], stranger=True)

        assert "q3" not in note and "workspace" not in note
        assert "large" not in note

    def test_a_member_is_told_which_files_stayed(self):
        from app.services.channels.router import _kept_back

        [note] = _kept_back(["reports/q3.xlsx"])

        assert "reports/q3.xlsx" in note

    def test_nothing_kept_back_says_nothing(self):
        from app.services.channels.router import _kept_back

        assert _kept_back([], stranger=True) == []


class TestWhatReachesTheChatOfAnAgentTurn:
    """The stranger flag is passed where the reply is built, not only chosen there."""

    @staticmethod
    async def _posted(*, acts_as_agent: bool, streamed: bool) -> list[str]:
        from app.services.channels.mentions import AnsweredTurn
        from app.services.channels.router import ChannelMessageRouter

        router = ChannelMessageRouter()
        answered = AnsweredTurn(
            text="Ready",
            refused=["reports/q3.xlsx"],
            image_png=b"png",
            acts_as_agent=acts_as_agent,
        )

        async def turn() -> AnsweredTurn:
            return answered

        adapter = MagicMock(send_message=AsyncMock(side_effect=[OSError("upload failed"), None]))
        incoming = MagicMock(platform="whatsapp", platform_chat_id="c", message_id=None)
        with (
            patch("app.services.channels.router.get_adapter", return_value=adapter),
            patch("app.services.channels.router.unseal_bot_token", return_value="tok"),
            patch.object(router, "_finish_streamed", new=AsyncMock(return_value=False)),
        ):
            await router._run_turn(
                MagicMock(rate_answers=False),
                incoming,
                MagicMock(),
                run=turn(),
                handle=lambda: None,
                files=[],
                file_refusals=[],
                streamed=MagicMock() if streamed else None,
            )
        return [call.args[1].text for call in adapter.send_message.await_args_list]

    @pytest.mark.security
    @pytest.mark.parametrize("streamed", [True, False])
    async def test_an_agent_turn_with_a_refused_file_and_a_failed_picture_names_nothing_internal(
        self, streamed: bool
    ):
        texts = await self._posted(acts_as_agent=True, streamed=streamed)

        joined = "\n".join(texts)
        assert "q3" not in joined and "workspace" not in joined
        assert "AgenticOS" not in joined

    @pytest.mark.parametrize("streamed", [True, False])
    async def test_a_member_turn_still_hears_the_files_and_the_conversation(self, streamed: bool):
        joined = "\n".join(await self._posted(acts_as_agent=False, streamed=streamed))

        assert "reports/q3.xlsx" in joined
        assert "AgenticOS conversation" in joined


@pytest.mark.anyio
@pytest.mark.parametrize("native", [False, True])
async def test_summary_steps_follow_the_run_and_preserve_the_observer(native: bool) -> None:
    observer = AsyncMock() if native else None
    deps = AgentDeps(run_id=uuid4(), organization_id=uuid4(), on_compaction=observer)
    push = AsyncMock()
    platform = AsyncMock()
    reply = StreamedReply(platform) if native else LiveReply(push, locale="pl")
    events = [
        CompactionEvent(kind="compaction_impossible"),
        CompactionEvent(kind="compaction_started", messages_before=62),
        CompactionEvent(kind="compaction_finished", messages_before=62, messages_after=21),
        CompactionEvent(kind="compaction_started", messages_before=43),
        CompactionEvent(kind="compaction_finished", messages_before=43),
    ]
    agent = Agent(TestModel(), deps_type=AgentDeps)

    @agent.tool
    async def simulate_summary(ctx: RunContext[AgentDeps]) -> str:
        assert ctx.deps.on_compaction is not None
        await reply.add("Partial answer")
        for event in events:
            await ctx.deps.on_compaction(event)
        return "Done"

    async with agent.iter("Continue", deps=deps) as run:
        await channel_stream(reply, "pl")(run)

    assert deps.on_compaction is observer
    if observer is not None:
        assert [call.args[0] for call in observer.await_args_list] == events
    assert "Podsumowuję" not in reply.text
    if native:
        steps = [
            call.args[0]
            for call in platform.step.await_args_list
            if call.args[0].id.startswith("summary:")
        ]
        assert [step.status for step in steps] == [
            "in_progress",
            "complete",
            "in_progress",
            "error",
        ]
        assert steps[0].id == steps[1].id != steps[2].id == steps[3].id
        assert "limitu kontekstu" in steps[0].title
        assert "Nie udało" in steps[3].title
    else:
        edits = [call.args[0] for call in push.await_args_list]
        assert sum("Partial answer\n\nPodsumowuję" in edit for edit in edits) == 2
        assert "Podsumowuję" not in edits[-1]
