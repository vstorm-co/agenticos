"""What a public surface puts on the wire, and what its operator can stop.

The embed speaks the dashboard's frame vocabulary since #634 - one loop, one set
of names - so a hosted page streams an answer as it arrives rather than showing a
lump of text after thirty seconds. What differs is not the loop but the *sink*:
`EmbedSession._emit` drops every kind the operator has not agreed to show.

**These tests assert the frame is absent, not invisible.** That is the whole
reason the filter is at emission: `show_thinking: false` enforced in CSS is an
agent's reasoning sitting in a stranger's devtools, and a page is exactly where a
stranger has one open. So every assertion here is about what reached
`websocket.send_json`.

One frame is refused whatever the settings, and it is a leak rather than a
preference: `user_prompt_processed` carries the prompt *as assembled*, which on
this surface is the operator's placement note and the supplied block above what
the visitor typed.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import FunctionToolCallEvent, FunctionToolResultEvent, PartStartEvent
from pydantic_ai.messages import TextPart, ThinkingPart, ToolCallPart, ToolReturnPart

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.agent_run import RunStatus
from app.services.agent_embed import AgentEmbedService, EmbedDenied
from app.services.attachment_reading import AttachmentReader, AttachmentReadingService
from app.services.embed_session import (
    EmbedSession,
    _attached_ids,
    _no_answer,
    source_names,
    visible_frames,
)
from app.services.file_upload import FileUploadService
from app.services.run_stream import RunFrames

pytestmark = pytest.mark.anyio

MODULE = "app.services.embed_session"


def _embed(*, kind: str = "page", **config: Any) -> MagicMock:
    return MagicMock(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        owner_user_id=uuid.uuid4(),
        name="Support",
        kind=kind,
        config={"kind": kind, **config},
    )


def _session(embed: MagicMock) -> EmbedSession:
    @asynccontextmanager
    async def sessions() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    websocket = MagicMock()
    websocket.send_json = AsyncMock()
    return EmbedSession(sessions=sessions, embed=embed, visitor=None, websocket=websocket)


def _sent(session: EmbedSession) -> list[tuple[str, dict[str, Any]]]:
    return [
        (call.args[0]["type"], call.args[0]["data"])
        for call in session.websocket.send_json.await_args_list
    ]


def _kinds(session: EmbedSession) -> list[str]:
    return [kind for kind, _payload in _sent(session)]


async def _stream(session: EmbedSession, *events: Any) -> None:
    """Drive the shared request loop into this session's sink."""

    async def _events() -> AsyncIterator[Any]:
        for event in events:
            yield event

    await RunFrames(emit=session._emit).request(_events(), set())


async def _tools(session: EmbedSession, *events: Any) -> None:
    async def _events() -> AsyncIterator[Any]:
        for event in events:
            yield event

    await RunFrames(emit=session._emit).tools(_events())


def _called() -> FunctionToolCallEvent:
    return FunctionToolCallEvent(
        part=ToolCallPart(tool_name="search_kb", args={"q": "refunds"}, tool_call_id="c1")
    )


def _returned() -> FunctionToolResultEvent:
    return FunctionToolResultEvent(
        ToolReturnPart(tool_name="search_kb", content="30 days", tool_call_id="c1")
    )


class TestAnAnswerArrivesAsItIsWritten:
    async def test_the_words_reach_the_visitor_a_delta_at_a_time(self) -> None:
        """The page showed one lump of text because the session awaited the whole
        answer, not because a public socket cannot carry more."""
        session = _session(_embed())

        await _stream(session, PartStartEvent(index=0, part=TextPart(content="Thirty ")))

        assert _sent(session) == [
            ("part_start", {"index": 0, "part_type": "TextPart"}),
            ("text_delta", {"index": 0, "content": "Thirty "}),
        ]

    @pytest.mark.parametrize("kind", ["page", "widget", "socket"])
    async def test_a_replaced_response_is_taken_back_on_every_embed(self, kind: str) -> None:
        """It carries no content, only that what was streamed no longer stands."""
        session = _session(_embed(kind=kind))

        await session._emit("response_replaced", {"attempt": 2})

        assert _sent(session) == [("response_replaced", {"attempt": 2})]


class TestTheReasoningIsNeverSentUnlessItWasAgreedTo:
    async def test_a_page_that_shows_no_thinking_sends_no_thinking_frame(self) -> None:
        session = _session(_embed(show_thinking=False))

        await _stream(session, PartStartEvent(index=0, part=ThinkingPart(content="Deciding.")))

        assert "thinking_delta" not in _kinds(session)
        assert "Deciding." not in str(_sent(session)), "not hidden - not sent"

    async def test_a_page_that_shows_it_sends_it(self) -> None:
        session = _session(_embed(show_thinking=True))

        await _stream(session, PartStartEvent(index=0, part=ThinkingPart(content="Deciding.")))

        assert ("thinking_delta", {"index": 0, "content": "Deciding."}) in _sent(session)

    async def test_thinking_is_off_by_default(self) -> None:
        assert "thinking_delta" not in visible_frames(_embed())

    async def test_the_frame_that_opens_a_turn_does_not_announce_it_either(self) -> None:
        """`part_start` is in `_ALWAYS`, because a client switching on the dashboard's
        vocabulary needs the frame that opens a turn - but its payload names the
        *kind* of part. So a page showing no reasoning still sent
        `{"part_type": "ThinkingPart"}`: no content, and a narration of the fact that
        the agent reasoned, on the surface whose contract is that it did not leave.
        """
        session = _session(_embed(show_thinking=False))

        await _stream(session, PartStartEvent(index=0, part=ThinkingPart(content="Deciding.")))

        assert _kinds(session) == []

    async def test_a_hidden_step_is_not_announced_by_its_part_either(self) -> None:
        session = _session(_embed(show_tool_steps=False))

        await _stream(
            session,
            PartStartEvent(index=0, part=ToolCallPart(tool_name="search_kb", tool_call_id="c1")),
        )

        assert _kinds(session) == []

    async def test_the_answers_own_part_is_always_announced(self) -> None:
        """The narrowing is about what the operator hid, not about the answer - and a
        part type nothing governs, including one a future runtime adds, is announced
        rather than silently dropped."""
        session = _session(_embed(show_thinking=False, show_tool_steps=False))

        await _stream(session, PartStartEvent(index=0, part=TextPart(content="Thirty days")))

        assert _kinds(session) == ["part_start", "text_delta"]


class TestWhatTheAgentIsDoing:
    async def test_a_page_that_shows_steps_names_the_tool(self) -> None:
        """On by default: the alternative is a page that goes quiet for thirty
        seconds, which reads as broken."""
        session = _session(_embed())

        await _tools(session, _called())

        assert ("tool_call", {"tool_call_id": "c1", "tool_name": "search_kb"}) in _sent(session)

    async def test_a_page_that_shows_none_sends_no_step_frame(self) -> None:
        session = _session(_embed(show_tool_steps=False))

        await _tools(session, _called(), _returned())

        assert _kinds(session) == []

    async def test_a_step_carries_no_arguments_until_the_detail_is_shown(self) -> None:
        """The narration and the detail are different claims about what a stranger
        may read, and an argument list is where something internal turns up."""
        session = _session(_embed(show_tool_steps=True, show_tool_results=False))

        await _tools(session, _called(), _returned())

        assert _kinds(session) == ["tool_call"]
        assert "args" not in _sent(session)[0][1]
        assert "refunds" not in str(_sent(session))

    async def test_the_detail_arrives_when_it_is_shown(self) -> None:
        session = _session(_embed(show_tool_steps=True, show_tool_results=True))

        await _tools(session, _called(), _returned())

        step, result = _sent(session)
        assert step[0] == "tool_call"
        assert step[1]["args"] == {"q": "refunds"}
        assert result == ("tool_result", {"tool_call_id": "c1", "content": "30 days"})

    async def test_the_detail_cannot_be_shown_without_the_step_it_opens(self) -> None:
        """There is nothing for it to open, so `show_tool_results` alone is not a
        way to publish a tool's output with no context around it."""
        shown = visible_frames(_embed(show_tool_steps=False, show_tool_results=True))

        assert "tool_result" not in shown
        assert "tool_call" not in shown


def _searched() -> FunctionToolResultEvent:
    return FunctionToolResultEvent(
        ToolReturnPart(
            tool_name="search_documents",
            content=(
                "Search results (cite inline using [1], [2], etc.):\n\n"
                "[1] Source: refunds.pdf, page 2, chunk 3 [policies] (score: 0.912)\n"
                "Refunds are accepted within 30 days.\n\n"
                "[2] Source: Pricing 2026.docx (score: 0.800)\nPlans start at ten euros.\n\n"
                "[3] Source: refunds.pdf, page 4 (score: 0.700)\nExcept sale items."
            ),
            tool_call_id="c1",
        )
    )


class TestTheDocumentsAnAnswerDrewOn:
    """A widget may name its sources - and only name them (#2006)."""

    async def test_a_widget_that_shows_sources_is_sent_their_names_once_each(self) -> None:
        session = _session(_embed(kind="widget", show_sources=True))

        await _tools(session, _called(), _searched())

        assert ("sources", {"names": ["refunds.pdf", "Pricing 2026.docx"]}) in _sent(session)

    @pytest.mark.security
    async def test_the_passages_themselves_never_leave(self) -> None:
        """The names are a smaller claim than the text: a widget naming its sources
        has not been allowed to quote them, and the result frame stays withheld."""
        session = _session(_embed(kind="widget", show_sources=True))

        await _tools(session, _called(), _searched())

        assert "tool_result" not in _kinds(session)
        assert "30 days" not in str(_sent(session))

    async def test_sources_are_off_by_default_and_elsewhere(self) -> None:
        for embed in (_embed(kind="widget"), _embed(), _embed(kind="socket")):
            session = _session(embed)

            await _tools(session, _called(), _searched())

            assert "sources" not in _kinds(session)

    async def test_a_result_that_names_no_document_sends_nothing(self) -> None:
        session = _session(_embed(kind="widget", show_sources=True))

        await _tools(session, _called(), _returned())

        assert "sources" not in _kinds(session)

    def test_only_a_string_is_read(self) -> None:
        assert source_names({"content": "[1] Source: a.pdf (score: 1)"}) == []


class TestTheAssembledPromptIsNeverEchoed:
    async def test_the_frame_that_carries_it_is_refused_outright(self) -> None:
        """`user_prompt_processed` holds the prompt the *model* was given: the
        operator's placement note and the supplied block above the visitor's own
        words. The dashboard sends it to a member of the organization that wrote
        both; there is no setting that makes it right here.
        """
        for embed in (_embed(show_thinking=True, show_tool_results=True), _embed(kind="widget")):
            assert "user_prompt_processed" not in visible_frames(embed)

    async def test_even_a_page_that_shows_everything_refuses_it(self) -> None:
        session = _session(_embed(show_thinking=True, show_tool_steps=True, show_tool_results=True))

        await session._emit("user_prompt_processed", {"prompt": "[Context for this placement: …]"})

        assert _kinds(session) == []


class TestASurfaceWithNoSwitchesGetsTheSafeOnes:
    async def test_a_widget_and_a_socket_read_the_page_defaults(self) -> None:
        """Neither kind carries the three switches, and the defaults are read off
        `PageConfig` rather than repeated - a second copy of "off by default" is a
        copy that can disagree with the one somebody sees in the Builder."""
        for kind in ("widget", "socket"):
            shown = visible_frames(_embed(kind=kind))
            assert "thinking_delta" not in shown
            assert "tool_result" not in shown
            assert "tool_call" in shown
            assert "text_delta" in shown


class TestAReaderThatStopsReading:
    """A bound per frame is not a bound on the turn.

    The reader end of #39's pool exhaustion: a client whose write buffer never
    drains held the per-turn session and the open provider stream for as long as it
    liked. A timeout per `send_json` turned "for ever" into
    `frames * SEND_TIMEOUT_SECONDS`, which for an answer arriving in two hundred
    deltas is an hour and a half - slower, not bounded. So the first stall ends the
    connection instead of being retried on the next frame.
    """

    @staticmethod
    def _stalling() -> EmbedSession:
        session = _session(_embed())

        async def never_drains(_frame: dict[str, Any]) -> None:
            await asyncio.sleep(3600)

        session.websocket.send_json = AsyncMock(side_effect=never_drains)
        session.websocket.close = AsyncMock()
        return session

    async def test_one_stall_costs_the_bound_once_however_many_frames_follow(self) -> None:
        session = self._stalling()

        with patch(f"{MODULE}.SEND_TIMEOUT_SECONDS", 0.01):
            for _ in range(50):
                await session._emit("text_delta", {"content": "hi"})

        assert session.websocket.send_json.await_count == 1, (
            "the 49 frames after the stall were not each given the full bound"
        )

    async def test_the_socket_is_closed_rather_than_written_to_with_a_hole_in_it(self) -> None:
        """`wait_for` cancels `send_json` mid-write, so what follows is not a stream
        a client can trust: frames go missing with no `error` to explain them, and a
        dropped `final_result` leaves a truncated answer on screen while the
        transcript and the operator's bill hold the whole one."""
        session = self._stalling()

        with patch(f"{MODULE}.SEND_TIMEOUT_SECONDS", 0.01):
            await session._emit("text_delta", {"content": "hi"})

        session.websocket.close.assert_awaited_once_with(code=1011)

    async def test_a_closed_tab_is_not_a_stall_and_does_not_end_the_turn(self) -> None:
        """The other half of the old `except Exception`. A send that raises at once
        is a visitor who left; every later frame is still attempted, because there
        is no stall to latch and `_run`'s own `finally` is what records the cost."""
        session = _session(_embed())
        session.websocket.send_json = AsyncMock(side_effect=RuntimeError("socket is closed"))

        await session._emit("text_delta", {"content": "one"})
        await session._emit("text_delta", {"content": "two"})

        assert session.websocket.send_json.await_count == 2
        assert session._stalled is False


class TestWhatATurnCostStaysWithTheOperator:
    async def test_the_terminal_frame_carries_no_usage(self) -> None:
        """The dashboard's `complete` reports the turn's tokens and cost. A visitor
        is not the one paying and is not shown the bill."""
        session = _session(_embed())

        await session._emit("complete", {})

        assert _sent(session) == [("complete", {})]


class TestATurnThatProducedNoWords:
    def test_a_parked_run_says_a_person_has_to_decide_and_offers_no_link(self) -> None:
        """A channel links to `/runs?run=…` because the reader is a member who can
        open it. Here they are a stranger holding a link, and a URL into somebody's
        console is not an answer to them."""
        message = _no_answer(MagicMock(status=RunStatus.AWAITING_APPROVAL.value))

        assert "approve" in message
        assert "http" not in message

    def test_a_run_stopped_by_its_budget_says_so(self) -> None:
        message = _no_answer(MagicMock(status=RunStatus.BUDGET_EXCEEDED.value))

        assert message == "This assistant has reached its usage limit."

    def test_anything_else_apologises_rather_than_naming_a_queue(self) -> None:
        """Sending somebody to a decision that was never raised is worse than
        saying nothing useful."""
        message = _no_answer(MagicMock(status=RunStatus.FAILED.value))

        assert "approve" not in message


class TestAFileFromAStranger:
    """The only thing on this surface that stores something, so the only one whose
    refusals are worth pinning individually."""

    async def test_a_page_that_was_not_asked_to_take_files_refuses(self) -> None:
        embed = _embed(allow_files=False)

        with pytest.raises(EmbedDenied):
            await AgentEmbedService(MagicMock()).accept_upload(
                embed, data=b"x", filename="a.txt", content_type="text/plain"
            )

    async def test_a_page_whose_publisher_is_gone_refuses_too(self) -> None:
        """`chat_files.user_id` is `NOT NULL` and a visitor has nobody to be, so the
        row is attributed to whoever published the page - the same person the run is
        attributed to. With no owner there is nothing to attribute it to, and
        storing it against nobody is not one of the options.
        """
        embed = _embed(allow_files=True)
        embed.owner_user_id = None

        with pytest.raises(EmbedDenied):
            await AgentEmbedService(MagicMock()).accept_upload(
                embed, data=b"x", filename="a.txt", content_type="text/plain"
            )

    async def test_a_file_past_this_surfaces_own_cap_is_refused_by_size(self) -> None:
        """Smaller than a member's, and said plainly: this refusal is about what
        they sent rather than about the operator's configuration."""
        embed = _embed(allow_files=True)
        oversized = b"x" * (settings.EMBED_MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1)

        with pytest.raises(BadRequestError) as refused:
            await AgentEmbedService(MagicMock()).accept_upload(
                embed, data=oversized, filename="a.txt", content_type="text/plain"
            )

        assert refused.value.details is not None
        assert refused.value.details["limit_mb"] == settings.EMBED_MAX_UPLOAD_SIZE_MB

    async def test_an_accepted_file_belongs_to_whoever_published_the_page(self) -> None:
        """And it is read the way the page's agent reads, as its turn will read it:
        an upload commits on its own (Codex on #3991)."""
        embed = _embed(allow_files=True)
        stored = MagicMock(id=uuid.uuid4(), filename="a.txt")
        ctx = MagicMock()
        reader = AttachmentReader.builtin()

        with (
            patch(
                "app.services.agent_embed.PrincipalService.for_public_surface",
                new=AsyncMock(return_value=ctx),
            ) as publisher,
            patch(
                "app.services.agent_embed.chat_file_repo.pending_page_uploads",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch.object(
                AttachmentReadingService, "reader_for", new=AsyncMock(return_value=reader)
            ) as reader_for,
            patch.object(
                FileUploadService, "upload", new=AsyncMock(return_value=stored)
            ) as uploaded,
        ):
            answer = await AgentEmbedService(MagicMock()).accept_upload(
                embed, data=b"hello", filename="a.txt", content_type="text/plain"
            )

        assert answer is stored
        assert answer.source_embed_id == embed.id
        assert publisher.await_args is not None
        assert reader_for.await_args is not None
        assert uploaded.await_args is not None
        assert publisher.await_args.kwargs["publisher_user_id"] == embed.owner_user_id
        assert reader_for.await_args.args == (ctx, embed.agent_id)
        assert uploaded.await_args.kwargs["user_id"] == embed.owner_user_id
        assert uploaded.await_args.kwargs["reader"] is reader

    @pytest.mark.parametrize("usage", [None, (0, 100 * 1024**2), (100, 1)])
    async def test_stale_or_full_pages_refuse_before_storage(self, usage) -> None:
        embed = _embed(allow_files=True)
        with (
            patch("app.services.agent_embed.PrincipalService.for_public_surface", new=AsyncMock()),
            patch.object(AttachmentReadingService, "reader_for", new=AsyncMock()),
            patch(
                "app.services.agent_embed.chat_file_repo.pending_page_uploads",
                new=AsyncMock(return_value=usage),
            ),
            patch.object(FileUploadService, "upload", new=AsyncMock()) as upload,
            pytest.raises(EmbedDenied if usage is None else BadRequestError),
        ):
            await AgentEmbedService(MagicMock()).accept_upload(
                embed, data=b"x", filename="a.txt", content_type="text/plain"
            )
        upload.assert_not_awaited()

    async def test_a_page_whose_agent_its_publisher_cannot_run_takes_no_file(self) -> None:
        embed = _embed(allow_files=True)

        with (
            patch(
                "app.services.agent_embed.PrincipalService.for_public_surface",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch.object(
                AttachmentReadingService,
                "reader_for",
                new=AsyncMock(side_effect=NotFoundError(message="Agent not found")),
            ),
            patch.object(FileUploadService, "upload", new=AsyncMock()) as uploaded,
            pytest.raises(EmbedDenied),
        ):
            await AgentEmbedService(MagicMock()).accept_upload(
                embed, data=b"hello", filename="a.txt", content_type="text/plain"
            )
        uploaded.assert_not_awaited()


class TestWhichFilesAFrameMayAttach:
    async def test_oversized_invalid_attachment_lists_are_rejected_without_parsing_or_logging(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        session = _session(_embed(allow_files=True))
        with (
            caplog.at_level(logging.INFO, logger=MODULE),
            patch(f"{MODULE}._attached_ids", wraps=_attached_ids) as parse,
        ):
            await session.handle({"type": "message", "file_ids": ["invalid"] * 10_000})
        parse.assert_not_called()
        assert _kinds(session) == ["error"]
        assert "3 files" in _sent(session)[0][1]["message"]
        assert not [record for record in caplog.records if record.name == MODULE]

    def test_the_id_parser_bounds_oversized_lists_without_logging(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.INFO, logger=MODULE):
            assert _attached_ids(["invalid"] * 10_000) == []
        assert not [record for record in caplog.records if record.name == MODULE]

    async def test_malformed_empty_messages_consume_the_connection_allowance(self) -> None:
        session = _session(_embed(allow_files=True))
        session.embed.rate_limit_per_minute = 1
        await session.handle({"type": "message", "file_ids": ["invalid"] * 10_000})
        await session.handle({"type": "message", "file_ids": ["invalid"]})
        assert _sent(session)[-1][1]["message"] == "You are sending messages too quickly."

    @pytest.mark.parametrize("visitor", ["anonymous", "signed-in-visitor"])
    async def test_malformed_frames_do_not_spend_another_connections_visitor_allowance(
        self, visitor: str
    ) -> None:
        embed = _embed(allow_files=True)
        embed.rate_limit_per_minute = 1
        noisy, legitimate = _session(embed), _session(embed)
        noisy.visitor = legitimate.visitor = visitor
        await noisy.handle({"type": "message", "file_ids": ["invalid"] * 10_000})
        with patch.object(EmbedSession, "_turn_frames", AsyncMock(return_value=None)) as turn:
            await legitimate.handle({"type": "message", "text": "hello"})
        turn.assert_awaited_once()
        assert _kinds(legitimate) == ["complete"]

    async def test_valid_messages_still_share_the_visitor_allowance_across_connections(
        self,
    ) -> None:
        embed = _embed(allow_files=True)
        embed.rate_limit_per_minute = 1
        first, second = _session(embed), _session(embed)
        with patch.object(EmbedSession, "_turn_frames", AsyncMock(return_value=None)) as turn:
            await first.handle({"type": "message", "text": "hello"})
            await second.handle({"type": "message", "text": "hello"})
        turn.assert_awaited_once()
        assert _sent(second)[-1][1]["message"] == "You are sending messages too quickly."

    def test_invalid_ids_produce_one_log_without_rendering_untrusted_values(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.INFO, logger=MODULE):
            assert _attached_ids(["invalid", {"secret": "untrusted"}, "x" * 100_000]) == []
        records = [record for record in caplog.records if record.name == MODULE]
        assert len(records) == 1
        assert records[0].__dict__["rejected_count"] == 3
        assert "untrusted" not in caplog.text

    async def test_valid_file_ids_reach_the_turn_in_order_without_rejection_logs(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        session = _session(_embed(allow_files=True))
        ids = [uuid.uuid4(), uuid.uuid4()]
        with (
            caplog.at_level(logging.INFO, logger=MODULE),
            patch.object(EmbedSession, "_turn_frames", AsyncMock(return_value=None)) as turn,
        ):
            await session.handle(
                {"type": "message", "text": "look", "file_ids": [str(ids[0]), ids[1].hex]}
            )
        turn.assert_awaited_once_with("look", ids)
        assert _kinds(session) == ["complete"]
        assert not [record for record in caplog.records if record.name == MODULE]

    async def test_a_frame_naming_more_than_the_cap_is_refused_whole(self) -> None:
        session = _session(_embed(allow_files=True))

        await session.handle(
            {"type": "message", "text": "look", "file_ids": [str(uuid.uuid4()) for _ in range(4)]}
        )

        assert _kinds(session) == ["error"]
        assert "3 files" in _sent(session)[0][1]["message"]

    async def test_a_value_that_is_not_an_id_is_dropped_rather_than_refused(self) -> None:
        """Losing an attachment beats losing the question that came with it."""
        assert _attached_ids(["not-a-uuid"]) == []
        assert _attached_ids("nonsense") == []

    async def test_a_row_belonging_to_somebody_else_is_not_attached(self) -> None:
        """Two conditions, and between them they stop a frame from attaching a file
        it was never handed: the row is the page owner's - which since #706 is the
        repository read's own WHERE, so a stranger's row never comes back to be
        filtered - and it hangs off no message yet."""
        session = _session(_embed(allow_files=True))
        mine = MagicMock(
            id=uuid.uuid4(),
            user_id=session.embed.owner_user_id,
            message_id=None,
            source_embed_id=session.embed.id,
            organization_id=session.embed.organization_id,
        )
        already_sent = MagicMock(
            id=uuid.uuid4(), user_id=session.embed.owner_user_id, message_id=uuid.uuid4()
        )
        asked = [mine.id, uuid.uuid4(), already_sent.id]

        with patch(
            "app.services.embed_session.chat_file_repo.get_many",
            new=AsyncMock(return_value=[mine, already_sent]),
        ) as read:
            usable = await session._files(MagicMock(), asked)

        assert usable == [mine]
        assert read.await_args is not None
        assert read.await_args.kwargs["user_id"] == session.embed.owner_user_id

    async def test_a_frame_that_names_nothing_reads_no_rows(self) -> None:
        session = _session(_embed())

        with patch("app.services.embed_session.chat_file_repo.get_many", new=AsyncMock()) as read:
            assert await session._files(MagicMock(), []) == []

        read.assert_not_awaited()

    async def test_a_page_whose_publisher_is_gone_owns_no_rows_to_attach(self) -> None:
        """`owner_user_id` is `SET NULL` when the publisher's account is deleted,
        and the read is scoped to the owner (#706) - so there is nobody to read
        as, and every id the frame names drops."""
        session = _session(_embed(allow_files=True))
        session.embed.owner_user_id = None

        with patch("app.services.embed_session.chat_file_repo.get_many", new=AsyncMock()) as read:
            assert await session._files(MagicMock(), [uuid.uuid4()]) == []

        read.assert_not_awaited()


class TestWhatAVisitorsFrameCannotChoose:
    """The dashboard's inbound frame names the agent, the model and the
    environment. A public one names none of them, and this is what says so.

    A frame that could choose a model is a visitor choosing one on the operator's
    bill; one that could choose an agent is a visitor talking to something nobody
    published on this key. Both are pinned by construction - the run reads
    `self.embed.agent_id` and passes no override - so what could regress is a
    later hand adding a field "for parity" with the dashboard.
    """

    async def test_a_frame_naming_an_agent_a_model_and_an_environment_changes_nothing(
        self,
    ) -> None:
        session = _session(_embed())
        answered = AsyncMock(return_value=("hi", MagicMock(status=RunStatus.COMPLETED.value)))

        with patch.object(EmbedSession, "_answer", new=answered):
            await session.handle(
                {
                    "type": "message",
                    "text": "hello",
                    "agent_id": str(uuid.uuid4()),
                    "model_profile_id": str(uuid.uuid4()),
                    "environment_id": str(uuid.uuid4()),
                }
            )

        assert answered.await_args is not None
        assert answered.await_args.args == ("hello", [])


@pytest.mark.parametrize("tool_name,expected", [("save_reply", "draft"), ("external", None)])
async def test_streamed_draft_identity_comes_from_the_server_binding(
    tool_name: str, expected: str | None
) -> None:
    frames: list[dict[str, object]] = []

    async def emit(kind: str, payload: dict[str, object]) -> None:
        if kind == "tool_call":
            frames.append(payload)

    async def events() -> AsyncIterator[FunctionToolCallEvent]:
        yield FunctionToolCallEvent(ToolCallPart(tool_name=tool_name, args={}, tool_call_id="c1"))

    await RunFrames(emit=emit, draft_tools=lambda: {"save_reply"}).tools(events())
    assert len(frames) == 1 and frames[0].get("presentation_kind") == expected


@pytest.mark.parametrize("native", [True, False])
async def test_shared_stream_resolves_draft_identity_from_the_running_agent(native: bool) -> None:
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel

    from app.agents.deps import AgentDeps

    async def save_reply() -> str:
        return "Stored reply"

    emitted: list[dict[str, object]] = []

    async def emit(kind: str, payload: dict[str, object]) -> None:
        if kind == "tool_call":
            emitted.append(payload)

    agent = Agent(TestModel(), deps_type=AgentDeps, tools=[save_reply])
    deps = AgentDeps(draft_tool_names=frozenset({"save_reply"}) if native else frozenset())
    async with agent.iter("Write a reply", deps=deps) as run:
        await RunFrames(emit=emit).drive(run)
    assert len(emitted) == 1
    assert emitted[0].get("presentation_kind") == ("draft" if native else None)
