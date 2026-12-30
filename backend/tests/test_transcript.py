"""What a run recorded about itself.

Every surface has always produced an `agent_runs` row. Writing the transcript was
the caller's job, and four callers did not do it: the embedded widget, a channel
mention, the HTTP API and every resumed run recorded nothing, so an organization
was billed for an answer with no row saying what was asked or what came back. The
channel bot's own write recorded two lines of text and dropped the tool calls,
the model and the version.

These tests are about the rows, not about the calls: what a reader of run history
can see afterwards, and - just as much - what is deliberately not written. An
assistant message with neither an answer nor a call under it would read as the
agent replying with silence, and an invented user turn on a resume would put
words in somebody's mouth. A run that answered nothing but *did* something is the
opposite case, and it is written: the calls are what happened.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Literal
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from app.agents.code_checkpoint import ScriptCall
from app.repositories.conversation import Attributed
from app.services import transcript
from app.services.transcript import (
    RecordedToolCall,
    TranscriptService,
    script_calls_record,
    settled_apps_in,
    settled_calls_in,
    tool_calls_in,
)

pytestmark = pytest.mark.anyio


def _run(
    *,
    in_a_conversation: bool = True,
    channel_identity_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    publisher_fallback: bool = False,
) -> MagicMock:
    # `channel_identity_id` is named rather than left to the mock: an attribute
    # nobody set answers with a `MagicMock`, and this one is written to a column.
    return MagicMock(
        id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_version_id=uuid.uuid4(),
        conversation_id=uuid.uuid4() if in_a_conversation else None,
        channel_identity_id=channel_identity_id,
        user_id=user_id,
        initiated_by_publisher_fallback=publisher_fallback,
        partial_reason=None,
    )


@asynccontextmanager
async def _noop_savepoint() -> AsyncIterator[None]:
    yield


def _session() -> AsyncMock:
    """A mocked session whose SAVEPOINT is a no-op.

    `record` wraps its writes in `db.begin_nested()` so a failed transcript write
    rolls back only itself and cannot poison the transaction the run row commits
    in. A unit test mocking the repository boundary still has to satisfy that
    context manager, so it stands in a no-op that yields and rolls nothing back;
    the savepoint's real behaviour - the run surviving a failed transcript - is
    proved against a database in `tests/integration/test_transcript_savepoint.py`.
    """
    db = AsyncMock()
    db.scalar.return_value = None
    db.begin_nested = MagicMock(side_effect=_noop_savepoint)
    return db


def _called(tool_name: str, tool_call_id: str, **args: object) -> ModelResponse:
    return ModelResponse(
        parts=[ToolCallPart(tool_name=tool_name, args=args, tool_call_id=tool_call_id)]
    )


def _returned(tool_name: str, tool_call_id: str, content: str) -> ModelRequest:
    return ModelRequest(
        parts=[ToolReturnPart(tool_name=tool_name, content=content, tool_call_id=tool_call_id)]
    )


class TestReadingToolCallsOffARun:
    def test_a_call_and_what_it_returned_are_one_record(self):
        calls = tool_calls_in(
            [
                _called("send_email", "c1", to="ada@example.com"),
                _returned("send_email", "c1", "sent"),
            ]
        )

        assert calls == [
            RecordedToolCall(
                tool_call_id="c1",
                tool_name="send_email",
                args={"to": "ada@example.com"},
                result="sent",
            )
        ]

    def test_a_calls_mcp_apps_page_is_kept_with_it(self):
        """The record its toolset stamped (#3450), for web chat to draw the page from."""
        record = {
            "resource_uri": "ui://charts/viewer.html",
            "tool_input_schema": {"type": "object"},
            "tool_input": {},
            "result": {"content": [], "isError": False},
            "connection_id": "6f1c1f4e-1111-4c8a-9a54-0d1e1c1f4e11",
            "tool_name": "data_query",
            "allowed_tools": None,
            "approval": "writes",
            "tool_approval": {},
            "endpoint_hash": "0" * 64,
            "authorization_generation": None,
            "agent_id": None,
            "binding_key": None,
            "ceiling_connection_id": None,
            "ceiling_endpoint_hash": None,
            "ceiling_authorization_generation": None,
        }
        returned = ModelRequest(
            parts=[
                ToolReturnPart(
                    tool_name="charts_data_query",
                    content="5 rows",
                    tool_call_id="c1",
                    metadata={"mcp_app": record},
                )
            ]
        )

        [call] = tool_calls_in([_called("charts_data_query", "c1"), returned])

        assert call.mcp_app == record

    def test_a_resumed_calls_page_record_is_read_with_its_result(self):
        """A parked call's return arrives without its call, and so does its page."""
        record = {
            "resource_uri": "ui://charts/viewer.html",
            "tool_input_schema": {"type": "object"},
            "tool_input": {},
            "result": {"content": [], "isError": False},
            "connection_id": "6f1c1f4e-1111-4c8a-9a54-0d1e1c1f4e11",
            "tool_name": "data_query",
            "allowed_tools": None,
            "approval": "all",
            "tool_approval": {},
            "endpoint_hash": "0" * 64,
            "authorization_generation": None,
            "agent_id": None,
            "binding_key": None,
            "ceiling_connection_id": None,
            "ceiling_endpoint_hash": None,
            "ceiling_authorization_generation": None,
        }
        resumed = ModelRequest(
            parts=[
                ToolReturnPart(
                    tool_name="charts_data_query",
                    content="5 rows",
                    tool_call_id="parked",
                    metadata={"mcp_app": record},
                ),
                ToolReturnPart(tool_name="clock", content="noon", tool_call_id="plain"),
            ]
        )
        made_now = [
            _called("charts_data_query", "fresh"),
            _returned("charts_data_query", "fresh", "x"),
        ]

        assert settled_apps_in([resumed, *made_now]) == {"parked": record}

    def test_a_call_the_model_was_told_to_retry_records_a_notice_not_its_text(self, caplog):
        """It happened and it failed, so dropping it would read as "still
        running" for ever - but the retry text is written by whatever raised,
        and `web_search` builds one out of the vendor exception it caught, so
        storing it put the failing endpoint and its query string in a row every
        member who can read the run sees weeks later (#695). The row names the
        tool and the retry; the vendor's text goes to the log beside the write.
        """
        vendor_text = "Tavily search failed: 401 for url 'https://api.tavily.com/search?k=sk-9f2c'"
        with caplog.at_level(logging.WARNING, logger="app.services.transcript"):
            calls = tool_calls_in(
                [
                    _called("web_search", "c1", query="refunds"),
                    ModelRequest(
                        parts=[
                            ToolReturnPart(
                                content=vendor_text,
                                tool_name="web_search",
                                tool_call_id="c1",
                                outcome="retried",
                            )
                        ]
                    ),
                ]
            )

        assert calls[0].result == (
            "The web_search call failed and the model was asked to try again. "
            "The server log has the full error."
        )
        assert vendor_text in caplog.text

    @pytest.mark.parametrize(
        ("outcome", "notice"),
        [
            ("failed", "The lookup call failed. The server log has the full error."),
            (
                "retried",
                "The lookup call failed and the model was asked to try again. The server log has the full error.",
            ),
        ],
    )
    def test_framework_errors_never_store_the_provider_payload(
        self, outcome: Literal["failed", "retried"], notice: str
    ) -> None:
        calls = tool_calls_in(
            [
                _called("lookup", "c1"),
                ModelRequest(
                    parts=[
                        ToolReturnPart(
                            "lookup",
                            {"url": "https://provider.invalid/?key=fixture"},
                            tool_call_id="c1",
                            outcome=outcome,
                        )
                    ]
                ),
            ]
        )
        assert calls[0].result == notice

    @pytest.mark.parametrize("tool_name", ["lookup", None])
    def test_stored_retry_parts_load_without_a_history_migration(
        self, tool_name: str | None
    ) -> None:
        messages = ModelMessagesTypeAdapter.validate_json(
            json.dumps(
                [
                    {
                        "kind": "response",
                        "parts": (
                            [
                                {
                                    "part_kind": "tool-call",
                                    "tool_name": "lookup",
                                    "args": {},
                                    "tool_call_id": "old",
                                }
                            ]
                            if tool_name
                            else [{"part_kind": "text", "content": "invalid output"}]
                        ),
                    },
                    {
                        "kind": "request",
                        "parts": [
                            {
                                "part_kind": "retry-prompt",
                                "tool_name": tool_name,
                                "tool_call_id": "old",
                                "content": "provider error https://provider.invalid/?key=fixture",
                            }
                        ],
                    },
                ]
            )
        )
        part = messages[-1].parts[0]
        if tool_name:
            assert isinstance(part, ToolReturnPart)
            assert part.outcome == "retried"
            assert (
                tool_calls_in(messages)[0].result
                == "The lookup call failed and the model was asked to try again. The server log has the full error."
            )
        else:
            assert isinstance(part, RetryFeedbackPart)
            assert tool_calls_in(messages) == []
        assert settled_calls_in(messages) == {}

    def test_a_return_holding_a_url_is_stored_whole(self):
        """The success case is the tool's own answer, not a vendor's exception -
        trimming it too would eat the results a person opens the run to read."""
        calls = tool_calls_in(
            [
                _called("web_search", "c1", query="refunds"),
                _returned("web_search", "c1", "3 hits, best: https://example.com/refunds"),
            ]
        )

        assert calls[0].result == "3 hits, best: https://example.com/refunds"

    def test_a_structured_return_is_stored_as_json_not_as_a_python_repr(self):
        """`load_capability` answers with a mapping, and the console has to read it.

        `str(dict)` reaches the browser quoted `'like this'`, which is not JSON and
        which no renderer on the other side can parse - so the step that says which
        skill the agent opened would have nothing to open.
        """
        calls = tool_calls_in(
            [
                _called("load_capability", "c1", id="refunds"),
                _returned("load_capability", "c1", {"instructions": "# Skill: refunds"}),
            ]
        )

        assert calls[0].result == '{"instructions": "# Skill: refunds"}'

    def test_a_return_json_cannot_take_is_still_recorded(self):
        """A run must not die over what a person reads about it afterwards."""
        circular: dict[str, object] = {}
        circular["self"] = circular

        calls = tool_calls_in(
            [_called("odd", "c1"), _returned("odd", "c1", circular)]  # type: ignore[arg-type]
        )

        assert calls[0].result is not None

    def test_a_key_json_cannot_write_is_still_recorded(self):
        """`default=` is consulted for a value and never for a key, so a mapping
        keyed by a tuple raised `TypeError` past the fallback - and this helper
        runs in live streaming too, so a tool call that had *succeeded* took the
        stream down with it (#1704 review)."""
        keyed_oddly = {("a", "b"): "value"}

        calls = tool_calls_in(
            [_called("odd", "c1"), _returned("odd", "c1", keyed_oddly)]  # type: ignore[arg-type]
        )

        assert calls[0].result == str(keyed_oddly)

    def test_a_call_that_never_came_back_has_no_result(self):
        """The run parked on it, was stopped, or broke. `None` is not the empty
        string: a client draws "waiting" for one and "returned nothing" for the
        other."""
        calls = tool_calls_in([_called("charge_card", "c1", amount=500)])

        assert (calls[0].tool_name, calls[0].result) == ("charge_card", None)

    def test_several_calls_keep_the_order_they_were_made_in(self):
        calls = tool_calls_in(
            [
                _called("search", "c1", q="refunds"),
                _returned("search", "c1", "3 hits"),
                _called("send_email", "c2", to="ada@example.com"),
                _returned("send_email", "c2", "sent"),
            ]
        )

        assert [call.tool_name for call in calls] == ["search", "send_email"]

    def test_a_conversation_with_no_tool_calls_records_none(self):
        calls = tool_calls_in(
            [
                ModelRequest(parts=[UserPromptPart(content="how many are open?")]),
                ModelResponse(parts=[TextPart(content="two")]),
            ]
        )

        assert calls == []


class TestReadingWhatAnInheritedCallReturned:
    """The half `tool_calls_in` drops, which is the whole of a resume's work.

    An approved call was made by the execution that parked, so a resume produces
    its return and not the call - and a return with nothing to hang it on is
    dropped. That is why the one call somebody deliberately reviewed was the one
    call whose output the transcript did not hold.
    """

    def test_a_return_with_no_call_beside_it_is_what_the_approved_call_produced(self):
        settled = settled_calls_in([_returned("execute", "c1", "6 sheets")])

        assert settled == {"c1": "6 sheets"}

    def test_a_call_made_and_returned_here_is_not_an_inherited_one(self):
        """It is a step of its own, and `tool_calls_in` already has it. Counting
        it twice would settle a row that is not open and draw the call twice."""
        settled = settled_calls_in(
            [_called("execute", "c1", command="ls"), _returned("execute", "c1", "a b c")]
        )

        assert settled == {}

    def test_a_refusal_settles_the_call_with_a_notice_not_its_text(self, caplog):
        """A call the model was told to retry did happen and did fail, so it
        settles the row rather than leaving it "still running" for ever - but
        with the same sentence :func:`tool_calls_in` stores, because the resume
        shape writes to the same column the streaming shape does (#695)."""
        vendor_text = "Client error '401 Unauthorized' for url 'https://api.tavily.com/search'"
        with caplog.at_level(logging.WARNING, logger="app.services.transcript"):
            settled = settled_calls_in(
                [
                    ModelRequest(
                        parts=[
                            ToolReturnPart(
                                content=vendor_text,
                                tool_name="web_search",
                                tool_call_id="c1",
                                outcome="retried",
                            )
                        ]
                    )
                ]
            )

        assert settled == {
            "c1": (
                "The web_search call failed and the model was asked to try again. "
                "The server log has the full error."
            )
        }
        assert vendor_text in caplog.text

    def test_a_settled_retry_is_logged_once_across_both_readers(self, caplog):
        """`agent_runner` reads one run's messages through both functions, so a
        retry that settles an inherited call used to reach the log twice - once
        from `tool_calls_in` collecting a result it then dropped, once from
        here. One failure, one WARNING."""
        vendor_text = "Client error '401 Unauthorized' for url 'https://api.tavily.com/search'"
        messages = [
            ModelRequest(
                parts=[
                    ToolReturnPart(
                        content=vendor_text,
                        tool_name="web_search",
                        tool_call_id="c1",
                        outcome="retried",
                    )
                ]
            )
        ]
        with caplog.at_level(logging.WARNING, logger="app.services.transcript"):
            assert tool_calls_in(messages) == []
            assert "c1" in settled_calls_in(messages)

        assert sum(vendor_text in record.getMessage() for record in caplog.records) == 1


class TestWritingTheTranscript:
    @pytest.mark.parametrize("answer", ["done", ""])
    @pytest.mark.parametrize("visitor", [False, True])
    @pytest.mark.parametrize("account", [None, uuid.uuid4()], ids=["console", "channel"])
    async def test_corrections_stay_between_the_calls_that_surrounded_them(
        self, conversations, answer, visitor, account
    ):
        person = uuid.uuid4()
        # The publisher a visitor's run stands in under wrote none of it.
        steer = {"type": "steer"} | ({} if visitor else {"author_user_id": str(person)})
        await TranscriptService(_session()).record(
            _run(user_id=person, publisher_fallback=visitor, channel_identity_id=account),
            prompt="go",
            answer=answer,
            steers={"earlier-segment": ["urgent"], "one": ["use EUR", "not USD"]},
            tool_calls=[
                RecordedToolCall(tool_call_id=call, tool_name="lookup", args={})
                for call in ("one", "two")
            ],
        )
        saved = conversations.create_message.await_args_list[-1].kwargs
        assert saved["parts"] == [
            {**steer, "text": "urgent"},
            {"type": "tool", "tool_call_id": "one"},
            {**steer, "text": "use EUR"},
            {**steer, "text": "not USD"},
            {"type": "tool", "tool_call_id": "two"},
        ] + ([{"type": "text", "text": answer}] if answer else [])

    @pytest.fixture(autouse=True)
    def steps(self):
        # This class verifies persistence, not a paid post-commit model call.
        with patch("app.services.follow_ups.queue_next_steps") as queued:
            yield queued

    async def test_non_socket_answers_defer_suggestions_after_their_saved_message(
        self, conversations, files, steps
    ):
        db = _session()
        run = _run()
        run.organization_id = uuid.uuid4()
        prompt_id, answer_id = uuid.uuid4(), uuid.uuid4()
        conversations.create_message.side_effect = [
            MagicMock(id=prompt_id),
            MagicMock(id=answer_id),
        ]
        saved_id = await TranscriptService(db).record(
            run, prompt="Question", answer="Answer", impersonated=True, public_origin=True
        )
        assert saved_id == answer_id
        steps.assert_called_once_with(
            db, answer_id, run.organization_id, impersonated=True, public_origin=True
        )

    @pytest.fixture
    def conversations(self):
        """The repository boundary, which is where the assertions belong."""
        with patch("app.services.transcript.conversation_repo") as repo:
            repo.create_message = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
            repo.create_tool_call = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
            repo.complete_tool_call = AsyncMock()
            # What this run's earlier turns already claim of its cost. Zero on an
            # ordinary turn; the subtraction is what stops a resumed run counting
            # its parked half twice.
            repo.attributed_to_run = AsyncMock(return_value=Attributed())
            repo.thread_of_run = AsyncMock(return_value=None)
            yield repo

    @pytest.fixture
    def files(self):
        """The other repository this writes through: what a turn arrived with."""
        with patch("app.services.transcript.chat_file_repo") as repo:
            repo.link_to_message = AsyncMock()
            yield repo

    async def test_a_file_that_arrived_with_a_turn_is_linked_to_it(self, conversations, files):
        """The defect this closes: a file posted in a channel became nothing.

        `AttachmentRouter` appends a briefing about each file to the prompt for the
        *model*, and that briefing was the only trace of the file anywhere - so a
        person reading the thread in `/chat` was shown `co tu widzisz` followed by
        `--- Attached file: … (/uploads/…, 43 KB, image)`. The dashboard's own
        uploads have been rows since they existed.
        """
        attachment = MagicMock(id=uuid.uuid4(), user_id=uuid.uuid4())

        await TranscriptService(_session()).record(
            _run(), prompt="co tu widzisz", answer="A dashboard.", attachments=[attachment]
        )

        linked = files.link_to_message.await_args.kwargs
        asked = conversations.create_message.await_args_list[0].kwargs
        assert linked["file_ids"] == [attachment.id]
        # The repository moves a file only for its own uploader (#706), so the
        # link is issued as the sender the row was stored for.
        assert linked["user_id"] == attachment.user_id
        assert (linked["message_id"], asked["role"]) == (
            conversations.create_message.return_value.id,
            "user",
        ), "the file hangs off the turn that brought it, not off the answer"

    async def test_what_the_files_told_the_model_is_kept_beside_the_turn(
        self, conversations, files
    ):
        """Beside the words, not in them: the transcript shows what the person
        wrote, and the next turn's history replays the rest."""
        await TranscriptService(_session()).record(
            _run(),
            prompt="co tu widzisz",
            answer="A dashboard.",
            attachments=[MagicMock(id=uuid.uuid4(), user_id=uuid.uuid4())],
            attachment_context="\n---\nAttached file: raport.csv",
        )

        asked = conversations.create_message.await_args_list[0].kwargs
        assert (asked["content"], asked["attachment_context"]) == (
            "co tu widzisz",
            "\n---\nAttached file: raport.csv",
        )

    async def test_a_turn_that_waited_on_a_read_moves_the_history_revision(
        self, conversations, files
    ):
        """The read may settle while the model answers, when no message held the
        file yet: this run's checkpoint would keep "still being read" for good
        (Codex on #3991). Another turn's files leave the revision alone."""
        from app.services.attachments import STILL_BEING_READ

        conversations.forget_history_from_message = AsyncMock()
        attachment = MagicMock(id=uuid.uuid4(), user_id=uuid.uuid4())

        await TranscriptService(_session()).record(
            _run(),
            prompt="Read it",
            answer="Not ready yet.",
            attachments=[attachment],
            attachment_context=f"\n---\nAttached file: scan.pdf\n{STILL_BEING_READ}",
        )
        conversations.forget_history_from_message.assert_awaited_once_with(
            ANY, conversations.create_message.return_value.id
        )

        conversations.forget_history_from_message.reset_mock()
        await TranscriptService(_session()).record(
            _run(),
            prompt="Read it",
            answer="Done.",
            attachments=[attachment],
            attachment_context="\n---\nAttached file: scan.pdf\nIts text follows.",
        )
        conversations.forget_history_from_message.assert_not_awaited()

    async def test_a_file_with_no_caption_still_gets_a_turn_to_hang_off(self, conversations, files):
        """Somebody drops an image and says nothing. That is a turn, and its body
        names what arrived: a blank user message reads as somebody sending
        nothing (#704)."""
        attachment = MagicMock(id=uuid.uuid4(), file_type="image", filename="screenshot.png")

        await TranscriptService(_session()).record(
            _run(), prompt="", answer="A dashboard.", attachments=[attachment]
        )

        asked = conversations.create_message.await_args_list[0].kwargs
        assert (asked["role"], asked["content"]) == ("user", "Attached image: screenshot.png")
        assert files.link_to_message.await_args.kwargs["file_ids"] == [attachment.id]

    async def test_a_captionless_turn_names_every_file_it_brought(self, conversations, files):
        image = MagicMock(id=uuid.uuid4(), file_type="image", filename="photo.jpg")
        sheet = MagicMock(id=uuid.uuid4(), file_type="spreadsheet", filename="q3.xlsx")

        await TranscriptService(_session()).record(
            _run(), prompt="", answer="Looked at both.", attachments=[image, sheet]
        )

        asked = conversations.create_message.await_args_list[0].kwargs
        assert asked["content"] == "Attached image: photo.jpg\nAttached file: q3.xlsx"

    async def test_a_caption_is_the_users_words_and_is_never_replaced(self, conversations, files):
        """The naming is for a turn that said nothing; a caption stays verbatim."""
        attachment = MagicMock(id=uuid.uuid4(), file_type="image", filename="photo.jpg")

        await TranscriptService(_session()).record(
            _run(), prompt="co tu widzisz", answer="A dashboard.", attachments=[attachment]
        )

        asked = conversations.create_message.await_args_list[0].kwargs
        assert asked["content"] == "co tu widzisz"

    async def test_a_turn_that_arrived_with_nothing_links_nothing(self, conversations, files):
        """And does not open a savepoint to say so.

        The link rides a SAVEPOINT of its own, which costs a round trip to open
        and release. Almost every turn in a deployment carries no file, so the
        empty list is answered before the savepoint rather than inside it.
        """
        await TranscriptService(_session()).record(_run(), prompt="hello", answer="hi")

        files.link_to_message.assert_not_awaited()

    async def test_both_turns_are_written_against_the_run(self, conversations):
        run = _run()

        await TranscriptService(_session()).record(
            run, prompt="how many are open?", answer="two", model_label="gpt-4.1"
        )

        prompt, answer = (call.kwargs for call in conversations.create_message.await_args_list)
        assert (prompt["role"], prompt["content"], prompt["run_id"]) == (
            "user",
            "how many are open?",
            run.id,
        )
        assert (answer["role"], answer["content"], answer["run_id"]) == ("assistant", "two", run.id)
        assert answer["model_name"] == "gpt-4.1"

    async def test_the_answer_row_carries_why_the_run_is_partial(self, conversations):
        run = _run()
        run.partial_reason = "goal_unmet"

        await TranscriptService(_session()).record(run, prompt="ask", answer="half")

        prompt, answer = (call.kwargs for call in conversations.create_message.await_args_list)
        assert answer["partial_reason"] == "goal_unmet"
        assert prompt.get("partial_reason") is None

    async def test_a_run_that_did_not_complete_leaves_the_answer_row_whole(self, conversations):
        run = _run()
        run.partial_reason = None

        await TranscriptService(_session()).record(run, prompt="ask", answer="stopped")

        assert conversations.create_message.await_args_list[-1].kwargs["partial_reason"] is None

    async def test_a_resumed_turn_records_only_its_own_cache_split(self, conversations):
        """The row is cumulative across a park, so the continuation is written
        with what it added - the cache counts as much as the tokens (#2170)."""
        run = _run()
        run.input_tokens, run.output_tokens, run.cost_usd = 900, 90, Decimal("0.9")
        run.cache_read_tokens, run.cache_write_tokens = 700, 150
        conversations.attributed_to_run = AsyncMock(
            return_value=Attributed(400, 40, Decimal("0.4"), 300, 100)
        )

        await TranscriptService(_session()).record(run, prompt=None, answer="done")

        answer = conversations.create_message.await_args_list[-1].kwargs
        assert (answer["cache_read_tokens"], answer["cache_write_tokens"]) == (400, 50)
        assert answer["input_tokens"] == 500

    async def test_the_answer_records_the_size_of_the_request_it_came_out_of(self, conversations):
        """Not the run's totals beside it: those sum every request of a tool loop,
        and this is the anchor a replayed history is measured against - a
        statement about one request (`agent.build_message_history`)."""
        await TranscriptService(_session()).record(
            _run(), prompt="hello", answer="hi", context_used_tokens=3_843
        )

        answer = conversations.create_message.await_args_list[1].kwargs
        assert answer["context_used_tokens"] == 3_843

    async def test_a_run_that_reached_no_model_records_no_size(self, conversations):
        """An expiry settles a parked run without a model request, and a zero
        there would read as a request that carried nothing."""
        await TranscriptService(_session()).record(_run(), prompt="hello", answer="hi")

        answer = conversations.create_message.await_args_list[1].kwargs
        assert answer["context_used_tokens"] is None

    async def test_a_turn_from_a_channel_records_which_chat_account_wrote_it(self, conversations):
        """A room is one thread with several people in it, so `role="user"` does
        not say who spoke - and whose list the thread appears in is read off this.
        """
        identity_id = uuid.uuid4()
        run = _run(channel_identity_id=identity_id)

        await TranscriptService(_session()).record(run, prompt="hej", answer="czesc")

        prompt, answer = (call.kwargs for call in conversations.create_message.await_args_list)
        assert prompt["channel_identity_id"] == identity_id
        assert "channel_identity_id" not in answer, "the agent has no chat account"

    async def test_a_turn_typed_into_the_dashboard_records_none(self, conversations):
        """Null is the honest value: there is no chat account behind it."""
        await TranscriptService(_session()).record(_run(), prompt="hej", answer="czesc")

        prompt = conversations.create_message.await_args_list[0].kwargs
        assert prompt["channel_identity_id"] is None

    async def test_a_turn_names_whoever_started_the_run_and_only_them(self, conversations):
        """A key's caller typed what their run was asked; a visitor running as the
        publisher did not, and a chat account already says who it was."""
        starter = uuid.uuid4()
        for run, expected in (
            (_run(user_id=starter), starter),
            (_run(user_id=starter, publisher_fallback=True), None),
            (_run(user_id=starter, channel_identity_id=uuid.uuid4()), None),
        ):
            conversations.create_message.reset_mock()
            await TranscriptService(_session()).record(run, prompt="hej", answer="czesc")
            prompt = conversations.create_message.await_args_list[0].kwargs
            assert prompt["author_user_id"] == expected

    async def test_the_answer_is_attributed_to_the_version_that_ran(self, conversations):
        """An agent is rewritten between runs. Attributing last Tuesday's answer
        to the spec it has today would rewrite what it was told to do."""
        run = _run()

        await TranscriptService(_session()).record(run, prompt="hello", answer="hi")

        answer = conversations.create_message.await_args_list[1].kwargs
        assert (answer["agent_id"], answer["agent_version_id"]) == (
            run.agent_id,
            run.agent_version_id,
        )

    async def test_a_tool_call_is_written_with_its_arguments_and_its_result(self, conversations):
        """ "The agent sent an email" is not reviewable; "to whom" is the whole
        question an approver and an auditor are asking."""
        await TranscriptService(_session()).record(
            _run(),
            prompt="email ada",
            answer="done",
            tool_calls=[
                RecordedToolCall(
                    tool_call_id="c1",
                    tool_name="send_email",
                    args={"to": "ada@example.com"},
                    result="sent",
                )
            ],
        )

        written = conversations.create_tool_call.await_args.kwargs
        assert (written["tool_name"], written["args"]) == ("send_email", {"to": "ada@example.com"})
        assert conversations.complete_tool_call.await_args.kwargs["result"] == "sent"

    @pytest.mark.parametrize("tool_name,expected", [("save_reply", "draft"), ("external", None)])
    async def test_only_server_resolved_draft_tools_receive_presentation_provenance(
        self, conversations, tool_name, expected
    ):
        await TranscriptService(_session()).record(
            _run(),
            prompt=None,
            answer="",
            draft_tools={"save_reply"},
            tool_calls=[
                RecordedToolCall(
                    tool_call_id="c1",
                    tool_name=tool_name,
                    args={},
                    result="DRAFTED [agenticos:draft:v1]",
                )
            ],
        )
        assert conversations.create_tool_call.await_args.kwargs["presentation_kind"] == expected

    async def test_a_call_an_organization_server_served_is_stored_against_it(self, conversations):
        """What a server's call log reads (#2072): the connection, not a prefix
        that a member's own connection to the same service shares."""
        linear = uuid.uuid4()
        await TranscriptService(_session()).record(
            _run(),
            prompt="file it",
            answer="filed",
            tool_calls=[
                RecordedToolCall(tool_call_id="c1", tool_name="linear_create", args={}),
                RecordedToolCall(tool_call_id="c2", tool_name="send_email", args={}),
            ],
            mcp_origins={"linear_create": linear},
        )

        assert [
            call.kwargs["mcp_connection_id"]
            for call in conversations.create_tool_call.await_args_list
        ] == [linear, None]

    async def test_a_call_that_never_returned_is_left_open_rather_than_completed(
        self, conversations
    ):
        """Completing it with an empty result would say the tool answered."""
        await TranscriptService(_session()).record(
            _run(),
            prompt="charge it",
            answer="waiting on approval",
            tool_calls=[
                RecordedToolCall(tool_call_id="c1", tool_name="charge_card", args={"amount": 500})
            ],
        )

        conversations.create_tool_call.assert_awaited_once()
        conversations.complete_tool_call.assert_not_awaited()

    @pytest.mark.security
    async def test_a_parked_call_is_written_awaiting_approval_not_running(self, conversations):
        """The parked state lives on `agent_runs` and the `approvals` rows, so the
        transcript row was the one place a reloaded conversation could not see it:
        the one call somebody has to decide about read as a step that ran (#601)."""
        await TranscriptService(_session()).record(
            _run(),
            prompt="email ada",
            answer="",
            tool_calls=[
                RecordedToolCall(
                    tool_call_id="c1", tool_name="search", args={"q": "ada"}, result="1 hit"
                ),
                RecordedToolCall(
                    tool_call_id="c2", tool_name="send_email", args={"to": "ada@example.com"}
                ),
            ],
            parked=frozenset({"c2"}),
        )

        statuses = {
            call.kwargs["tool_call_id"]: call.kwargs["status"]
            for call in conversations.create_tool_call.await_args_list
        }
        assert statuses == {"c1": "running", "c2": "awaiting_approval"}

    async def test_a_renamed_question_is_recorded_waiting_for_an_answer(self, conversations):
        await TranscriptService(_session()).record(
            _run(),
            prompt="choose a region",
            answer="",
            tool_calls=[
                RecordedToolCall(tool_call_id="ask-1", tool_name="clarify", args={}),
                RecordedToolCall(tool_call_id="send-1", tool_name="send_email", args={}),
            ],
            parked={"send-1"},
            question_tool_call_ids={"ask-1"},
        )

        statuses = {
            call.kwargs["tool_call_id"]: call.kwargs["status"]
            for call in conversations.create_tool_call.await_args_list
        }
        assert statuses == {"ask-1": "awaiting_answer", "send-1": "awaiting_approval"}

    async def test_a_call_that_merely_never_returned_is_not_marked_as_waiting(self, conversations):
        """A run that broke or was stopped mid-call also leaves a call with no
        result, and nobody can approve it into finishing - `awaiting_approval` is
        only for the calls the run parked on."""
        await TranscriptService(_session()).record(
            _run(),
            prompt="charge it",
            answer="",
            tool_calls=[
                RecordedToolCall(tool_call_id="c1", tool_name="charge_card", args={"amount": 500})
            ],
        )

        assert conversations.create_tool_call.await_args.kwargs["status"] == "running"

    async def test_a_resumed_run_writes_no_user_turn(self, conversations):
        """It picks up at the tool call it stopped on. There is no new question,
        and inventing one would put words in somebody's mouth."""
        await TranscriptService(_session()).record(_run(), prompt=None, answer="finished")

        assert [call.kwargs["role"] for call in conversations.create_message.await_args_list] == [
            "assistant"
        ]

    async def test_a_run_that_produced_no_answer_and_called_nothing_records_the_question(
        self, conversations
    ):
        """A run refused or stopped before it did anything. An assistant message
        with nothing under it would read as the agent replying with silence - and
        the question is what makes the run interpretable at all."""
        await TranscriptService(_session()).record(_run(), prompt="charge it", answer="")

        assert [call.kwargs["role"] for call in conversations.create_message.await_args_list] == [
            "user"
        ]

    async def test_a_continuation_that_parked_again_still_records_what_it_ran(self, conversations):
        """The shape a resumed run stops in, and the one that used to vanish.

        A continuation runs the approved call, then reaches a second gated one and
        parks: no answer, so nothing was written at all - not the command that ran,
        not what it returned. It ran, it cost money and it changed a workspace, and
        history showed the run going from one approval straight to the next.
        """
        await TranscriptService(_session()).record(
            _run(),
            prompt=None,
            answer="",
            tool_calls=[
                RecordedToolCall(
                    tool_call_id="c1",
                    tool_name="execute",
                    args={"command": "python read.py"},
                    result="6 sheets",
                ),
                RecordedToolCall(
                    tool_call_id="c2", tool_name="execute", args={"command": "python parse.py"}
                ),
            ],
        )

        answer = conversations.create_message.await_args.kwargs
        assert (answer["role"], answer["content"]) == ("assistant", "")
        assert [
            call.kwargs["tool_call_id"] for call in conversations.create_tool_call.await_args_list
        ] == ["c1", "c2"]
        # The one the run is now parked on is left open; the one that ran is not.
        conversations.complete_tool_call.assert_awaited_once()
        assert conversations.complete_tool_call.await_args.kwargs["result"] == "6 sheets"

    async def test_the_approved_call_gets_the_result_it_was_waiting_for(self, conversations):
        """The row the run left open when it parked, closed by the resume that ran
        it. Without this the one call a person reviewed is the one call that opens
        onto nothing, live and after a reload (agenticos#506)."""
        row = MagicMock(id=uuid.uuid4())
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=row)
        run = _run()

        await TranscriptService(_session()).record(
            run, prompt=None, answer="Six sheets.", settled={"c1": "6 sheets"}
        )

        looked_up = conversations.get_open_tool_call_in_run.await_args.kwargs
        assert (looked_up["run_id"], looked_up["tool_call_id"]) == (run.id, "c1")
        completed = conversations.complete_tool_call.await_args.kwargs
        assert (completed["db_tool_call"], completed["result"]) == (row, "6 sheets")

    async def test_an_approved_call_gets_its_mcp_apps_page_with_its_result(self, conversations):
        """The page record arrives with the resume, like the result (#3450)."""
        row = MagicMock(id=uuid.uuid4())
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=row)
        record = {"resource_uri": "ui://charts/viewer.html"}

        await TranscriptService(_session()).record(
            _run(),
            prompt=None,
            answer="Six sheets.",
            settled={"c1": "6 sheets", "c2": "done"},
            settled_apps={"c1": record},  # type: ignore[dict-item]
        )

        by_call = {
            call.kwargs["result"]: call.kwargs["mcp_app"]
            for call in conversations.complete_tool_call.await_args_list
        }
        assert by_call == {"6 sheets": record, "done": None}

    async def test_a_result_for_a_call_nothing_recorded_writes_no_row(self, conversations):
        """A return with no step in the transcript belongs to a call that was
        never written. Inventing a row would put a step in a turn that has no
        other trace of it."""
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=None)

        await TranscriptService(_session()).record(
            _run(), prompt=None, answer="done", settled={"c1": "6 sheets"}
        )

        conversations.complete_tool_call.assert_not_awaited()

    async def test_a_run_with_no_conversation_writes_nothing(self, conversations):
        """The API may run an agent without one. There is nowhere to write a
        turn, and the run row is still the record that it happened."""
        await TranscriptService(_session()).record(
            _run(in_a_conversation=False), prompt="hello", answer="hi"
        )

        conversations.create_message.assert_not_awaited()

    async def test_a_failed_write_does_not_take_the_answer_down_with_it(
        self, conversations, caplog
    ):
        """The answer is already produced and the money already spent. Losing
        either to a failed insert would be the worst possible trade.

        The cause is logged with the traceback rather than as a bare warning: the
        run row surviving is what makes this recoverable, and a swallowed
        exception nobody recorded leaves a reader knowing only that a transcript
        is missing."""
        conversations.create_message = AsyncMock(side_effect=RuntimeError("no connection"))

        await TranscriptService(_session()).record(_run(), prompt="hello", answer="hi")

        assert "transcript_write_failed" in caplog.text
        assert "no connection" in caplog.text
        assert "RuntimeError" in caplog.text

    async def test_a_files_link_that_fails_costs_the_files_and_not_the_turn(
        self, conversations, caplog
    ):
        """The link is the one write here touching rows the conversation does not
        own, so it gets a SAVEPOINT of its own. Sharing the transcript's would
        mean a run that has already spent money losing its answer and its tool
        calls because a file could not be attached to the question."""
        with patch("app.services.transcript.chat_file_repo") as chat_files:
            chat_files.link_to_message = AsyncMock(side_effect=RuntimeError("deadlock detected"))

            await TranscriptService(_session()).record(
                _run(),
                prompt="which row is the outlier?",
                answer="row 12",
                attachments=[MagicMock(id=uuid.uuid4())],
            )

        assert "transcript_file_link_failed" in caplog.text
        roles = [call.kwargs["role"] for call in conversations.create_message.await_args_list]
        assert roles == ["user", "assistant"]


def _made(
    n: int,
    tool: str = "lookup",
    *,
    content: str = "found",
    outcome: Literal["success", "failed"] = "success",
) -> ScriptCall:
    """The `n`th call script `c9` made, as code mode reports it."""
    return ScriptCall(
        call=ToolCallPart(tool, {"q": n}, tool_call_id=f"c9__{n}"),
        returned=ToolReturnPart(tool, content, tool_call_id=f"c9__{n}", outcome=outcome),
    )


class TestWhatAScriptCalled:
    """A code-mode script's calls, kept on its `run_code` row for evals and recordings."""

    def test_each_call_keeps_its_arguments_result_and_outcome_in_order(self, caplog):
        kept = script_calls_record(
            [_made(1), _made(2, "charge", content="https://vendor/err?key=sk-1", outcome="failed")]
        )

        assert kept is not None
        assert kept["omitted"] == 0
        assert [(c["tool_call_id"], c["tool_name"], c["args"]) for c in kept["calls"]] == [
            ("c9__1", "lookup", {"q": 1}),
            ("c9__2", "charge", {"q": 2}),
        ]
        assert [c["outcome"] for c in kept["calls"]] == ["success", "failed"]
        assert kept["calls"][0]["result"] == "found"
        # A failure keeps the notice a direct call's row would, never the vendor's text.
        assert "sk-1" not in kept["calls"][1]["result"]

    def test_a_hidden_call_keeps_its_stamp_for_the_reader_to_apply(self):
        hidden = _made(1)
        hidden.call.ui_visibility = "private"
        public = _made(2)
        public.call.ui_visibility = "public"

        kept = script_calls_record([hidden, public])

        assert kept is not None
        assert [c.get("ui_visibility") for c in kept["calls"]] == ["private", None]

    def test_a_script_that_settled_nothing_keeps_nothing(self):
        assert script_calls_record([]) is None

    def test_calls_past_the_kept_number_are_counted_not_kept(self, monkeypatch):
        monkeypatch.setattr(transcript, "SCRIPT_CALLS_KEPT", 2)

        kept = script_calls_record([_made(n) for n in (1, 2, 3, 4)])

        assert kept is not None
        assert [c["tool_call_id"] for c in kept["calls"]] == ["c9__1", "c9__2"]
        assert kept["omitted"] == 2

    def test_a_call_too_large_to_keep_is_counted_and_so_is_every_call_after_it(self, monkeypatch):
        """The kept calls stay the script's first, so `omitted` marks the rest unknown."""
        monkeypatch.setattr(transcript, "SCRIPT_CALL_BYTES", 400)

        kept = script_calls_record([_made(1), _made(2, content="x" * 500), _made(3)])

        assert kept is not None
        assert [c["tool_call_id"] for c in kept["calls"]] == ["c9__1"]
        assert kept["omitted"] == 2

    def test_a_script_stops_keeping_calls_at_its_total_size(self, monkeypatch):
        """A public visitor can make a script fetch a page a hundred times."""
        monkeypatch.setattr(transcript, "SCRIPT_CALLS_BYTES", 450)

        kept = script_calls_record([_made(n, content="y" * 100) for n in (1, 2, 3, 4)])

        assert kept is not None
        assert [c["tool_call_id"] for c in kept["calls"]] == ["c9__1", "c9__2"]
        assert kept["omitted"] == 2

    def test_a_resumed_script_after_a_cut_keeps_nothing_more(self):
        cut = script_calls_record([_made(1)])
        assert cut is not None
        cut["omitted"] = 1

        kept = script_calls_record([_made(2)], earlier=cut)

        assert kept is not None
        assert ([c["tool_call_id"] for c in kept["calls"]], kept["omitted"]) == (["c9__1"], 2)

    def test_a_resumed_script_adds_only_the_calls_its_row_does_not_hold(self):
        before_the_park = script_calls_record([_made(1)])

        kept = script_calls_record([_made(1), _made(2)], earlier=before_the_park)

        assert kept is not None
        assert [c["tool_call_id"] for c in kept["calls"]] == ["c9__1", "c9__2"]

    def test_the_script_call_is_read_with_what_its_script_called(self):
        calls = tool_calls_in(
            [_called("run_code", "c9", code="await lookup(q=1)"), _returned("run_code", "c9", "1")],
            scripts={"c9": [_made(1)]},
        )

        (script,) = calls
        assert script.script_calls is not None
        assert [c["tool_name"] for c in script.script_calls["calls"]] == ["lookup"]


class TestWritingWhatAScriptCalled:
    @pytest.fixture
    def conversations(self):
        with patch("app.services.transcript.conversation_repo") as repo:
            repo.create_message = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
            repo.create_tool_call = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
            repo.complete_tool_call = AsyncMock()
            repo.record_script_calls = AsyncMock()
            repo.attributed_to_run = AsyncMock(return_value=Attributed())
            repo.thread_of_run = AsyncMock(return_value=None)
            yield repo

    @pytest.fixture(autouse=True)
    def steps(self):
        with patch("app.services.follow_ups.queue_next_steps"):
            yield

    async def test_a_script_row_is_written_with_its_calls(self, conversations):
        kept = script_calls_record([_made(1)])

        await TranscriptService(_session()).record(
            _run(),
            prompt="look it up",
            answer="done",
            tool_calls=[
                RecordedToolCall(
                    tool_call_id="c9",
                    tool_name="run_code",
                    args={"code": "await lookup(q=1)"},
                    result="1",
                    script_calls=kept,
                )
            ],
        )

        assert conversations.create_tool_call.await_args.kwargs["script_calls"] == kept

    async def test_a_resumed_script_adds_its_calls_to_the_row_its_park_left(self, conversations):
        row = MagicMock(id=uuid.uuid4(), script_calls=script_calls_record([_made(1)]))
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=row)

        await TranscriptService(_session()).record(
            _run(),
            prompt=None,
            answer="done",
            settled={"c9": "2"},
            scripts={"c9": [_made(2)]},
        )

        completed = conversations.complete_tool_call.await_args.kwargs
        assert completed["result"] == "2"
        assert [c["tool_call_id"] for c in completed["script_calls"]["calls"]] == [
            "c9__1",
            "c9__2",
        ]

    async def test_a_script_that_parked_again_keeps_what_it_settled_and_stays_open(
        self, conversations
    ):
        row = MagicMock(id=uuid.uuid4(), script_calls=script_calls_record([_made(1)]))
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=row)

        await TranscriptService(_session()).record(
            _run(), prompt=None, answer="", scripts={"c9": [_made(2)]}
        )

        conversations.complete_tool_call.assert_not_awaited()
        kept = conversations.record_script_calls.await_args.kwargs["script_calls"]
        assert [c["tool_call_id"] for c in kept["calls"]] == ["c9__1", "c9__2"]

    @pytest.mark.parametrize("settled", [False, True])
    async def test_replayed_incomplete_coverage_survives_a_resumed_call(
        self, conversations, settled
    ):
        row = MagicMock(id=uuid.uuid4(), script_calls=None)
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=row)
        await TranscriptService(_session()).record(
            _run(),
            prompt=None,
            answer="done" if settled else "",
            settled={"c9": "recorded answer"} if settled else {},
            omitted_scripts={"c9": 3},
        )
        write = conversations.complete_tool_call if settled else conversations.record_script_calls
        assert write.await_args.kwargs["script_calls"] == {"calls": [], "omitted": 3}

    async def test_a_settled_call_with_no_script_leaves_the_rows_calls_alone(self, conversations):
        conversations.get_open_tool_call_in_run = AsyncMock(return_value=MagicMock())

        await TranscriptService(_session()).record(
            _run(), prompt=None, answer="done", settled={"c1": "6 sheets"}
        )

        assert conversations.complete_tool_call.await_args.kwargs["script_calls"] is None
