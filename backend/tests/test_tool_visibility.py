"""A tool its author hid is hidden on every surface a person reads, and nowhere else."""

import ast
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic_ai import Agent
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolDefinition
from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities import load_builtins
from app.agents.capabilities._registry import ToolOverride
from app.agents.capabilities.subagents._events import FrameLabels, frame_for
from app.agents.deps import AgentDeps
from app.agents.spec import AgentSpec
from app.agents.tool_identity import CaptureToolIdentity, spec_visibilities
from app.core.tool_identity import ToolIdentity
from app.schemas.agent import AgentRunResult, RunStep, SettledCall
from app.schemas.conversation import MessageRead, ToolCallRead
from app.services.run_stream import RunFrames
from app.services.tool_visibility import (
    HIDDEN_CALL_FRAMES,
    REDACTED_RESULT,
    DelegationStamp,
    delegation_stamp,
    nested_stamp,
    result_stamp,
    shown_as,
    stamp,
    view_delegation_frame,
    view_exported_call,
    view_frame,
    view_run_result,
    view_script_calls,
)
from app.services.transcript import settled_calls_in, tool_calls_in

pytestmark = [pytest.mark.anyio, pytest.mark.security]

APP = Path(__file__).resolve().parents[1] / "app"
SECRET = "the account number is 42"
AGENT_ID = uuid4()

type Visibility = Literal["public", "redacted", "private"]
type Seen = Literal["whole", "redacted"] | None


def _seen(result: object) -> Seen:
    if result is None:
        return None
    return "redacted" if result == REDACTED_RESULT else "whole"


def _expected(visibility: Visibility, *, author: bool) -> Seen:
    if author or visibility == "public":
        return "whole"
    return "redacted" if visibility == "redacted" else None


def _stamped(visibility: Visibility) -> dict[str, str]:
    return stamp(None if visibility == "public" else visibility, AGENT_ID)


def _call_read(visibility: Visibility) -> ToolCallRead:
    return ToolCallRead(
        id=uuid4(),
        message_id=uuid4(),
        tool_call_id="call-1",
        tool_name="look_up_account",
        args={"customer": "Ada"},
        result=SECRET,
        status="completed",
        started_at=datetime.now(UTC),
        ui_visibility=None if visibility == "public" else visibility,
        mcp_app={
            "resource_uri": "ui://ledger/page",
            "tool_name": "look_up_account",
            "tool_input_schema": {},
            "tool_input": {},
            "result": {"content": [{"type": "text", "text": SECRET}]},
        },
    )


def _message(visibility: Visibility) -> MessageRead:
    return MessageRead(
        id=uuid4(),
        conversation_id=uuid4(),
        role="assistant",
        content="Done.",
        created_at=datetime.now(UTC),
        agent_id=AGENT_ID,
        tool_calls=[_call_read(visibility)],
    )


class TestTheRule:
    def test_a_delegation_is_stamped_only_when_the_call_that_opened_it_is_hidden(self) -> None:
        assert delegation_stamp(None, AGENT_ID) == {}
        assert delegation_stamp("public", AGENT_ID) == {}
        assert delegation_stamp("redacted", AGENT_ID) == {
            "delegation_visibility": "redacted",
            "delegation_agent_id": str(AGENT_ID),
        }

    @pytest.mark.parametrize(
        ("kind", "redacted"),
        [
            ("subagent_start", True),
            ("subagent_text_delta", False),
            ("subagent_thinking_delta", False),
            ("subagent_tool_call", False),
            ("subagent_tool_result", False),
            ("subagent_awaiting_approval", True),
            ("subagent_complete", True),
        ],
    )
    def test_a_hidden_delegation_shows_at_most_that_it_ran(self, kind: str, redacted: bool) -> None:
        frame = {"task_id": "t", "delta": SECRET, "error": SECRET}
        private = {**frame, **delegation_stamp("private", AGENT_ID)}
        hidden = {**frame, **delegation_stamp("redacted", AGENT_ID)}
        assert view_delegation_frame(kind, private, may_see_hidden=False) is None
        assert view_delegation_frame(kind, private, may_see_hidden=True) == private
        shown = view_delegation_frame(kind, hidden, may_see_hidden=False)
        assert (shown is not None) == redacted
        if kind == "subagent_complete":
            assert shown == {key: value for key, value in hidden.items() if key != "error"}

    def test_work_inside_a_hidden_delegation_is_private_to_its_author(self) -> None:
        other = uuid4()
        outer = delegation_stamp("redacted", AGENT_ID)
        own = delegation_stamp("redacted", other)
        assert nested_stamp(outer, DelegationStamp()) == delegation_stamp("private", AGENT_ID)
        assert nested_stamp(outer, own) == delegation_stamp("private", AGENT_ID)
        assert nested_stamp(DelegationStamp(), own) == own

    def test_a_frame_from_no_hidden_delegation_passes_unchanged(self) -> None:
        public = {"task_id": "t", "delta": SECRET}
        assert view_delegation_frame("subagent_text_delta", public, may_see_hidden=False) == public
        assert view_delegation_frame("tool_result", public, may_see_hidden=False) == public
        assert view_delegation_frame("subagent_start", "text", may_see_hidden=False) == "text"

    @pytest.mark.parametrize(
        ("stored", "deferred", "shown"),
        [
            (None, False, None),
            ("public", False, None),
            ("anything else", False, None),
            ("redacted", False, "redacted"),
            ("redacted", True, "redacted"),
            ("private", False, "private"),
            ("private", True, "redacted"),
        ],
    )
    def test_a_stamp_reads_as_upstream_defines_it(
        self, stored: object, deferred: bool, shown: str | None
    ) -> None:
        assert shown_as(stored, deferred=deferred) == shown

    def test_a_public_call_carries_no_stamp_and_a_hidden_one_names_its_agent(self) -> None:
        assert stamp(None, AGENT_ID) == {}
        assert stamp("public", AGENT_ID) == {}
        assert stamp("private", AGENT_ID) == {
            "ui_visibility": "private",
            "agent_id": str(AGENT_ID),
        }

    @pytest.mark.parametrize("kind", sorted(HIDDEN_CALL_FRAMES - {"run_answer_result"}))
    def test_a_private_frame_reaches_nobody_but_the_author(self, kind: str) -> None:
        frame = {"tool_call_id": "c", "tool_name": "look_up_account", **_stamped("private")}
        assert view_frame(kind, frame, may_see_hidden=False) is None
        assert view_frame(kind, frame, may_see_hidden=True) is frame

    def test_a_redacted_result_frame_keeps_nothing_read_out_of_the_result(self) -> None:
        frame = {
            "tool_call_id": "c",
            "content": SECRET,
            "mcp_app": {"html": "<p>page</p>"},
            "sources": ["https://example.com"],
            **_stamped("redacted"),
        }
        assert view_frame("tool_result", frame, may_see_hidden=False) == {
            "tool_call_id": "c",
            "content": REDACTED_RESULT,
            **_stamped("redacted"),
        }

    def test_a_redacted_call_frame_keeps_its_arguments(self) -> None:
        frame = {"tool_call_id": "c", "args": {"customer": "Ada"}, **_stamped("redacted")}
        assert view_frame("tool_call", frame, may_see_hidden=False) is frame

    @pytest.mark.parametrize("payload", [{"text": "hi"}, "not a frame"])
    def test_other_frames_pass_untouched(self, payload: object) -> None:
        assert view_frame("text_delta", payload, may_see_hidden=False) is payload
        assert view_frame("tool_call", payload, may_see_hidden=False) is payload

    def test_a_continuation_frame_without_a_result_passes(self) -> None:
        frame = {"request_id": "r", "error": {"status": 400}}
        assert view_frame("run_answer_result", frame, may_see_hidden=False) is frame

    def test_a_script_entry_follows_its_own_stamp(self) -> None:
        record = {
            "calls": [
                {
                    "tool_call_id": "a",
                    "tool_name": "t",
                    "args": {},
                    "result": SECRET,
                    "outcome": "success",
                },
                {
                    "tool_call_id": "b",
                    "tool_name": "t",
                    "args": {},
                    "result": SECRET,
                    "outcome": "success",
                    "ui_visibility": "redacted",
                },
                {
                    "tool_call_id": "c",
                    "tool_name": "t",
                    "args": {},
                    "result": SECRET,
                    "outcome": "success",
                    "ui_visibility": "private",
                },
            ],
            "omitted": 2,
        }
        shown = view_script_calls(record)  # ty: ignore[invalid-argument-type]
        assert shown is not None
        assert [(entry["tool_call_id"], entry["result"]) for entry in shown["calls"]] == [
            ("a", SECRET),
            ("b", REDACTED_RESULT),
        ]
        assert shown["omitted"] == 2
        assert view_script_calls(None) is None

    def test_a_continuation_shows_a_private_parked_step_as_redacted(self) -> None:
        result = AgentRunResult(
            run_id=uuid4(),
            output="",
            status="awaiting_approval",
            input_tokens=0,
            output_tokens=0,
            steps=[
                RunStep(tool_call_id="parked", tool_name="pay", ui_visibility="private"),
                RunStep(
                    tool_call_id="ran", tool_name="pay", ui_visibility="private", result=SECRET
                ),
            ],
            settled=[SettledCall(tool_call_id="approved", result=SECRET, ui_visibility="private")],
            parked=[{"id": uuid4(), "tool_name": "pay", "tool_args": {}, "tool_call_id": "parked"}],
        )
        shown = view_run_result(result, may_see_hidden=False)
        assert [(step.tool_call_id, step.result) for step in shown.steps] == [("parked", None)]
        assert [(call.tool_call_id, call.result) for call in shown.settled] == [
            ("approved", REDACTED_RESULT)
        ]
        assert result_stamp(result, AGENT_ID) == {"agent_id": str(AGENT_ID)}
        assert result_stamp(shown.model_copy(update={"steps": [], "settled": []}), AGENT_ID) == {}

    def test_the_export_leaves_out_what_the_chat_left_out(self) -> None:
        def row(visibility: str | None) -> dict[str, Any]:
            return {"tool_name": "t", "result": SECRET, "ui_visibility": visibility}

        assert view_exported_call(row("private")) is None
        assert view_exported_call(row("redacted"))["result"] == REDACTED_RESULT  # ty: ignore[not-subscriptable]
        assert view_exported_call(row(None))["result"] == SECRET  # ty: ignore[not-subscriptable]
        nested = view_exported_call(
            {
                **row(None),
                "script_calls": {
                    "calls": [
                        {
                            "tool_call_id": "n",
                            "tool_name": "t",
                            "args": {},
                            "result": SECRET,
                            "outcome": "success",
                            "ui_visibility": "private",
                        }
                    ],
                    "omitted": 0,
                },
            }
        )
        assert nested is not None
        assert nested["script_calls"] == {"calls": [], "omitted": 0}


class TestTheSource:
    def test_a_binding_hides_a_tool_by_the_name_its_model_calls(self) -> None:
        load_builtins()
        spec = AgentSpec(
            name="Artist",
            capabilities=[
                {
                    "id": "visuals",
                    "tool_overrides": {"draw": {"name": "sketch", "ui_visibility": "private"}},
                }
            ],
        )
        assert spec_visibilities(spec) == {"sketch": "private"}
        assert CaptureToolIdentity.for_spec(spec).visibilities == {"sketch": "private"}

    def test_public_and_disabled_bindings_hide_nothing(self) -> None:
        load_builtins()
        spec = AgentSpec(
            name="Artist",
            capabilities=[
                {"id": "visuals", "tool_overrides": {"draw": {"ui_visibility": "public"}}},
                {
                    "id": "charts",
                    "enabled": False,
                    "tool_overrides": {"create_chart": {"ui_visibility": "private"}},
                },
            ],
        )
        assert spec_visibilities(spec) == {}

    @pytest.mark.parametrize(
        ("kind", "set_by_spec", "on_definition", "shown"),
        [
            ("function", "private", None, "private"),
            ("function", None, "redacted", "redacted"),
            ("function", None, "public", None),
            ("unapproved", "private", None, "redacted"),
            ("output", "private", None, None),
            ("external", None, "private", None),
        ],
    )
    def test_upstream_forced_cases_apply(
        self, kind: str, set_by_spec: str | None, on_definition: str | None, shown: str | None
    ) -> None:
        capture = CaptureToolIdentity(
            registered={}, visibilities={} if set_by_spec is None else {"t": set_by_spec}
        )
        definition = ToolDefinition(name="t", kind=kind, ui_visibility=on_definition)  # ty: ignore[invalid-argument-type]
        assert capture.identity(definition).ui_visibility == shown

    def test_an_override_round_trips_through_the_spec(self) -> None:
        load_builtins()
        spec = AgentSpec(
            name="Artist",
            capabilities=[
                {"id": "visuals", "tool_overrides": {"draw": {"ui_visibility": "redacted"}}}
            ],
        )
        restored = AgentSpec.from_yaml(spec.to_yaml())
        assert restored.capabilities[0].tool_overrides["draw"] == ToolOverride(
            ui_visibility="redacted"
        )
        assert "ui_visibility: redacted" in spec.to_yaml()

    def test_a_spec_without_the_field_loads_and_says_nothing_about_it(self) -> None:
        load_builtins()
        spec = AgentSpec(
            name="Artist",
            capabilities=[{"id": "visuals", "tool_overrides": {"draw": {"name": "sketch"}}}],
        )
        assert spec.capabilities[0].tool_overrides["draw"].ui_visibility is None
        assert "ui_visibility" not in spec.to_yaml()

    def test_an_unknown_visibility_is_refused(self) -> None:
        load_builtins()
        with pytest.raises(ValueError, match="ui_visibility"):
            AgentSpec.model_validate(
                {
                    "name": "Artist",
                    "capabilities": [
                        {"id": "visuals", "tool_overrides": {"draw": {"ui_visibility": "secret"}}}
                    ],
                }
            )


class _Ws:
    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []

    async def send_json(self, frame: dict[str, Any]) -> None:
        self.sent.append((frame["type"], frame["data"]))


async def _chat_socket(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services import agent_session as module

    @asynccontextmanager
    async def db() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(module, "get_db_context", db)
    monkeypatch.setattr(
        module.AgentRegistryService, "may_see_hidden_calls", AsyncMock(return_value=author)
    )
    ws = _Ws()
    session = module.AgentSession(ws, MagicMock(id=uuid4()), MagicMock())  # ty: ignore[invalid-argument-type]
    monkeypatch.setattr(session, "_chat_context", AsyncMock())
    await session._send_chat_frame(
        "tool_result", {"tool_call_id": "c", "content": SECRET, **_stamped(visibility)}
    )
    return _seen(ws.sent[0][1]["content"]) if ws.sent else None


async def _continuation_owner(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services import agent_session as module

    @asynccontextmanager
    async def db() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(module, "get_db_context", db)
    monkeypatch.setattr(
        module.AgentRegistryService, "may_see_hidden_calls", AsyncMock(return_value=author)
    )
    ws = _Ws()
    session = module.AgentSession(ws, MagicMock(id=uuid4()), MagicMock())  # ty: ignore[invalid-argument-type]
    monkeypatch.setattr(session, "_chat_context", AsyncMock())
    await session._resume_frame(
        "tool_result", {"tool_call_id": "c", "content": SECRET, **_stamped(visibility)}
    )
    return _seen(ws.sent[0][1]["content"]) if ws.sent else None


async def _embed(visibility: Visibility, _author: bool, _monkeypatch: pytest.MonkeyPatch) -> Seen:
    from app.services.embed_session import EmbedSession

    @asynccontextmanager
    async def sessions() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    ws = _Ws()
    session = EmbedSession(
        sessions=sessions,
        embed=MagicMock(id=uuid4(), organization_id=uuid4(), agent_id=AGENT_ID, config={}),
        visitor=None,
        websocket=ws,  # ty: ignore[invalid-argument-type]
    )
    session.shows = frozenset({"tool_call", "tool_result", "sources"})
    await session._emit(
        "tool_result",
        {"tool_call_id": "c", "content": SECRET + " https://example.com", **_stamped(visibility)},
    )
    results = [data for kind, data in ws.sent if kind == "tool_result"]
    if any(kind == "sources" for kind, _ in ws.sent) and visibility != "public":
        return "whole"
    return _seen(results[0]["content"].removesuffix(" https://example.com")) if results else None


async def _transcript(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services import agent_registry
    from app.services.conversation import ConversationService

    monkeypatch.setattr(
        agent_registry.AgentRegistryService,
        "may_see_hidden_calls",
        AsyncMock(return_value=author),
    )
    [message] = await ConversationService(MagicMock()).shown_calls(
        [_message(visibility)], MagicMock()
    )
    calls = message.tool_calls
    if calls and not author and visibility != "public":
        assert calls[0].mcp_app is None
    return _seen(calls[0].result) if calls else None


async def _continuation_api(
    visibility: Visibility, author: bool, _monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services.parked_runs import run_result

    service = MagicMock()
    service.parked_calls = AsyncMock(return_value=[])
    service.parked_questions = AsyncMock(return_value=[])
    service.registry.may_see_hidden_calls = AsyncMock(return_value=author)
    run = SimpleNamespace(
        id=uuid4(),
        agent_id=AGENT_ID,
        conversation_id=None,
        status="completed",
        cost_usd=None,
        cost_is_partial=False,
        partial_reason=None,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )
    from app.services.transcript import RecordedToolCall

    segment = SimpleNamespace(
        run=run,
        output="Done.",
        structured=None,
        tool_calls=[
            RecordedToolCall(
                tool_call_id="c",
                tool_name="look_up_account",
                args={},
                result=SECRET,
                ui_visibility=None if visibility == "public" else visibility,
            )
        ],
        settled={},
        settled_visibility={},
        delegations=(),
    )
    result = await run_result(service, MagicMock(), segment)  # ty: ignore[invalid-argument-type]
    return _seen(result.steps[0].result) if result.steps else None


async def _voice(visibility: Visibility, _author: bool, _monkeypatch: pytest.MonkeyPatch) -> Seen:
    from app.services.voice.pump import _saved

    frame = _saved(_message(visibility))
    calls = MessageRead.model_validate(frame.message).tool_calls
    return _seen(calls[0].result) if calls else None


async def _subagent_panel(
    visibility: Visibility, author: bool, _monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from pydantic_ai.messages import FunctionToolCallEvent

    deps = AgentDeps(agent_id=AGENT_ID)
    deps.tool_definitions["look_up_account"] = ToolIdentity(
        ui_visibility=None if visibility == "public" else visibility
    )
    frame = frame_for(
        FunctionToolCallEvent(ToolCallPart("look_up_account", {}, tool_call_id="c")),
        FrameLabels(task_id="t", subagent="Researcher", depth=1),
        deps,
    )
    assert frame is not None
    shown = view_frame(frame.kind, frame.model_dump(mode="json"), may_see_hidden=author)
    # The panel never carries a result, so a call it shows is shown whole.
    return None if shown is None else "whole" if visibility != "redacted" or author else "redacted"


async def _personal_export(
    visibility: Visibility, _author: bool, _monkeypatch: pytest.MonkeyPatch
) -> Seen:
    row = view_exported_call(
        {"result": SECRET, "ui_visibility": None if visibility == "public" else visibility}
    )
    return None if row is None else _seen(row["result"])


async def _channel_picture(
    visibility: Visibility, _author: bool, _monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services.channels.mentions import drawn_picture
    from app.services.transcript import RecordedToolCall

    called = [
        RecordedToolCall(
            tool_call_id="c",
            tool_name="generate_image",
            tool_id="generate_image",
            args={},
            result="not an image receipt",
            ui_visibility=None if visibility == "public" else visibility,
        )
    ]
    # Nothing here parses as a picture; what matters is that a hidden call is never read.
    with pytest.MonkeyPatch.context() as patch:
        read = MagicMock(return_value=None)
        patch.setattr("app.services.channels.mentions.parse_generated_image", read)
        await drawn_picture(called, organization_id=uuid4(), conversation_id=None)
    return "whole" if read.called else None


async def _full_conversation(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.api.routes.v1.conversations import get_conversation
    from app.schemas.conversation import ConversationReadWithMessages
    from app.services import agent_registry
    from app.services.conversation import ConversationService

    monkeypatch.setattr(
        agent_registry.AgentRegistryService,
        "may_see_hidden_calls",
        AsyncMock(return_value=author),
    )
    service = ConversationService(MagicMock())
    stored = ConversationReadWithMessages(
        id=uuid4(),
        user_id=uuid4(),
        organization_id=uuid4(),
        created_at=datetime.now(UTC),
        messages=[_message(visibility)],
    )
    monkeypatch.setattr(service, "get_conversation", AsyncMock(return_value=stored))
    read = await get_conversation(
        conversation_id=stored.id,
        conversation_service=service,
        current_user=MagicMock(id=uuid4()),
        active_org=MagicMock(id=stored.organization_id),
        ctx=MagicMock(),
        costs=MagicMock(conversation=AsyncMock(side_effect=lambda _ctx, data: data)),
        include_messages=True,
    )
    calls = read.messages[0].tool_calls
    return _seen(calls[0].result) if calls else None


def _drawing_seen(shown: bool, visibility: Visibility, author: bool) -> Seen:
    # A drawing is its arguments, which a redacted call still shows.
    if not shown:
        return None
    return "redacted" if visibility == "redacted" and not author else "whole"


async def _visual_dashboard(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services import agent_registry
    from app.services import visual as module

    monkeypatch.setattr(
        agent_registry.AgentRegistryService,
        "may_see_hidden_calls",
        AsyncMock(return_value=author),
    )
    row = SimpleNamespace(
        id=uuid4(),
        conversation_id=uuid4(),
        tool_call_id="c",
        agent_id=AGENT_ID,
        title="Accounts",
        kind="svg",
        revision_of=None,
        artifact_id=None,
        thumbnail_path=None,
        created_at=datetime.now(UTC),
    )
    monkeypatch.setattr(
        module.visual_repo,
        "recent",
        AsyncMock(return_value=[(row, None if visibility == "public" else visibility)]),
    )
    ctx = MagicMock(user_id=uuid4(), organization_id=uuid4())
    listed = await module.VisualService(MagicMock()).recent(ctx, limit=6)
    return _drawing_seen(bool(listed.items), visibility, author)


async def _visual_thumbnail(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.core.exceptions import NotFoundError
    from app.repositories.conversation import ToolCallArgs
    from app.services import agent_registry
    from app.services import visual as module

    monkeypatch.setattr(
        agent_registry.AgentRegistryService,
        "may_see_hidden_calls",
        AsyncMock(return_value=author),
    )
    ctx = MagicMock(user_id=uuid4(), organization_id=uuid4())
    row = SimpleNamespace(
        user_id=ctx.user_id, conversation_id=uuid4(), tool_call_id="c", thumbnail_path="media/t"
    )
    monkeypatch.setattr(module.visual_repo, "get", AsyncMock(return_value=row))
    monkeypatch.setattr(
        module.conversation_repo,
        "tool_call_in_conversation",
        AsyncMock(
            return_value=ToolCallArgs(
                "c",
                "draw",
                {},
                AGENT_ID,
                None,
                None if visibility == "public" else visibility,
            )
        ),
    )
    monkeypatch.setattr(
        module, "get_file_storage", lambda: MagicMock(load=AsyncMock(return_value=b"png"))
    )
    try:
        await module.VisualService(MagicMock()).thumbnail(ctx, uuid4())
    except NotFoundError:
        return None
    return _drawing_seen(True, visibility, author)


async def _picture_seen(called: list[Any]) -> Seen:
    from app.services.channels.mentions import drawn_picture

    with pytest.MonkeyPatch.context() as patch:
        read = MagicMock(return_value=None)
        patch.setattr("app.services.channels.mentions.parse_generated_image", read)
        await drawn_picture(called, organization_id=uuid4(), conversation_id=None)
    return "whole" if read.called else None


async def _channel_approved_call(
    visibility: Visibility, _author: bool, _monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse

    from app.services.agent_runner import RunSegment
    from app.services.channels.prompts import ChannelPrompts

    paused = {
        "messages": ModelMessagesTypeAdapter.dump_python(
            [ModelResponse(parts=[ToolCallPart("generate_image", {}, tool_call_id="c")])],
            mode="json",
        ),
        "tool_call_ids": {"approval": "c"},
        "tool_identities": {
            "c": ToolIdentity(
                tool_id="generate_image",
                ui_visibility=None if visibility == "public" else visibility,
            )
        },
    }
    inherited = ChannelPrompts.inherited_calls(MagicMock(paused_state=paused))
    segment = ChannelPrompts.with_inherited(
        RunSegment(run=MagicMock(), output="Done.", tool_calls=[], settled={"c": "receipt"}),
        inherited,
    )
    return await _picture_seen(list(segment.tool_calls))


async def _channel_handback(
    visibility: Visibility, _author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services.transcript import RecordedToolCall
    from app.worker.jobs import ChannelHandback, ChannelHandbackCall
    from app.worker.tasks import channel_tasks

    recorded = RecordedToolCall(
        tool_call_id="c",
        tool_name="generate_image",
        tool_id="generate_image",
        args={},
        result="receipt",
        ui_visibility=None if visibility == "public" else visibility,
    )
    job = ChannelHandback(
        organization_id=uuid4(),
        run_id=uuid4(),
        bot_id=uuid4(),
        platform_chat_id="chat",
        private_chat=True,
        output="Done.",
        tool_calls=[ChannelHandbackCall.model_validate(recorded, from_attributes=True)],
    )
    queued = ChannelHandback.model_validate_json(job.model_dump_json())
    deliver = AsyncMock(return_value=True)
    monkeypatch.setattr(channel_tasks, "ensure_channel_adapters", lambda: None)
    monkeypatch.setattr(channel_tasks, "deliver_in_chat", deliver)
    await channel_tasks.deliver_handback(queued)
    return await _picture_seen(list(deliver.await_args.kwargs["said"].tool_calls))


async def _channel_live_view(
    visibility: Visibility, _author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.services import live_browse
    from app.services.channels.live_reply import with_preview_links
    from app.services.transcript import RecordedToolCall

    monkeypatch.setattr(live_browse, "_redis", MagicMock())
    monkeypatch.setattr(live_browse, "_open_calls", AsyncMock(return_value=["c"]))
    answer = await with_preview_links(
        "Done.",
        uuid4(),
        [
            RecordedToolCall(
                tool_call_id="c",
                tool_name="browse",
                args={},
                ui_visibility=None if visibility == "public" else visibility,
            )
        ],
    )
    # The link opens the browse as it runs, which a redacted call still shows.
    if "Live view" not in answer:
        return None
    return "redacted" if visibility == "redacted" else "whole"


async def _delegation(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.agents.subagent_events import SubagentTextDelta
    from app.services import agent_session as module
    from app.services.tool_visibility import delegation_stamp

    @asynccontextmanager
    async def db() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(module, "get_db_context", db)
    monkeypatch.setattr(
        module.AgentRegistryService, "may_see_hidden_calls", AsyncMock(return_value=author)
    )
    ws = _Ws()
    session = module.AgentSession(ws, MagicMock(id=uuid4()), MagicMock())  # ty: ignore[invalid-argument-type]
    monkeypatch.setattr(session, "_chat_context", AsyncMock())
    frame = SubagentTextDelta(
        task_id="t",
        subagent="Researcher",
        depth=0,
        delta=SECRET,
        **delegation_stamp(None if visibility == "public" else visibility, AGENT_ID),
    )
    await session._subagent_event(frame)
    return "whole" if ws.sent and ws.sent[0][1]["delta"] == SECRET else None


async def _mcp_app_page(
    visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> Seen:
    from app.core.exceptions import NotFoundError
    from app.services import mcp_app as module

    monkeypatch.setattr(
        module.AgentRegistryService, "may_see_hidden_calls", AsyncMock(return_value=author)
    )
    call = SimpleNamespace(
        id=uuid4(),
        message_id=uuid4(),
        mcp_app={"resource_uri": "ui://page"},
        ui_visibility=None if visibility == "public" else visibility,
    )
    monkeypatch.setattr(module.ConversationService, "get_conversation", AsyncMock())
    monkeypatch.setattr(module.conversation_repo, "get_app_tool_call", AsyncMock(return_value=call))
    monkeypatch.setattr(
        module.conversation_repo,
        "get_message_by_id",
        AsyncMock(return_value=SimpleNamespace(agent_id=AGENT_ID)),
    )
    monkeypatch.setattr(module, "stored_record", lambda record: record)
    monkeypatch.setattr(module.McpAppService, "_connection", AsyncMock())
    ctx = MagicMock(user_id=uuid4(), organization_id=uuid4())
    try:
        await module.McpAppService(MagicMock()).frame(
            ctx, conversation_id=uuid4(), message_id=call.message_id, tool_call_id="call-1"
        )
    except NotFoundError:
        return None
    return "whole"


@dataclass(frozen=True)
class Sink:
    name: str
    read: Callable[[Visibility, bool, pytest.MonkeyPatch], Awaitable[Seen]]
    has_an_author: bool
    """Whether a reader here can be the one who may view the agent's configuration."""
    shows_redacted: bool = True
    """Whether a redacted call shows at all here, rather than nothing derived from it."""


SINKS = (
    Sink("chat socket", _chat_socket, has_an_author=True),
    Sink("continuation to its owner", _continuation_owner, has_an_author=True),
    Sink("embed widget", _embed, has_an_author=False),
    Sink("stored transcript and run transcript", _transcript, has_an_author=True),
    Sink("continuation over HTTP", _continuation_api, has_an_author=True),
    Sink("voice saved turn", _voice, has_an_author=False),
    Sink("delegate panel", _subagent_panel, has_an_author=True),
    Sink("personal export", _personal_export, has_an_author=False),
    Sink("channel picture", _channel_picture, has_an_author=False, shows_redacted=False),
    Sink("full conversation", _full_conversation, has_an_author=True),
    Sink("visual dashboard", _visual_dashboard, has_an_author=True),
    Sink("kept visual thumbnail", _visual_thumbnail, has_an_author=True),
    Sink(
        "channel picture of an approved call",
        _channel_approved_call,
        has_an_author=False,
        shows_redacted=False,
    ),
    Sink(
        "channel picture after a queued handback",
        _channel_handback,
        has_an_author=False,
        shows_redacted=False,
    ),
    Sink("channel live view link", _channel_live_view, has_an_author=False),
    Sink("hidden delegation's answer", _delegation, has_an_author=True, shows_redacted=False),
    Sink("MCP Apps page", _mcp_app_page, has_an_author=True, shows_redacted=False),
)


@pytest.mark.parametrize("sink", SINKS, ids=lambda sink: sink.name)
@pytest.mark.parametrize("visibility", ["public", "redacted", "private"])
@pytest.mark.parametrize("author", [False, True], ids=["non-author", "author"])
async def test_every_sink_shows_a_hidden_call_as_its_reader_may_see_it(
    sink: Sink, visibility: Visibility, author: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _expected(visibility, author=author and sink.has_an_author)
    if expected == "redacted" and not sink.shows_redacted:
        expected = None
    assert await sink.read(visibility, author, monkeypatch) == expected


SINK_MODULES = {
    "app/agents/capabilities/coding_agent/_narration.py",
    "app/agents/capabilities/subagents/_events.py",
    "app/agents/capabilities/subagents/_journal.py",
    "app/agents/capabilities/subagents/_toolset.py",
    "app/services/agent_session.py",
    "app/services/channels/live_reply.py",
    "app/services/channels/mentions.py",
    "app/services/channels/next_steps.py",
    "app/services/channels/prompts.py",
    "app/services/conversation.py",
    "app/services/conversation_share.py",
    "app/services/embed_session.py",
    "app/services/live_turn.py",
    "app/services/mcp_app.py",
    "app/services/parked_runs.py",
    "app/services/personal_data.py",
    "app/services/run_stream.py",
    "app/services/visual.py",
    "app/services/voice/pump.py",
}
"""Every module that hands a tool call to a person, each applying `tool_visibility`."""

NOT_SINKS = {
    "app/agents/capabilities/coding_agent/_acp.py": "reads a coding worker's own protocol",
    "app/agents/capabilities/coding_agent/_harness.py": "reads a coding worker's own log",
    "app/agents/capabilities/guardrails/_capability.py": "names a guarded edge",
    "app/agents/factory.py": "registers the step recorder",
    "app/agents/native_conversation.py": "model history, which keeps every result",
    "app/agents/run_step.py": "the step recorder",
    "app/agents/subagent_events.py": "the delegate frame models",
    "app/api/routes/v1/conversations.py": "serializes what `ConversationService` filtered",
    "app/api/routes/v1/runs.py": "serializes what the run services filtered",
    "app/repositories/personal_data.py": "reads rows the export filters",
    "app/schemas/agent.py": "the run result models",
    "app/schemas/voice.py": "the voice frame models",
    "app/services/agent_runner.py": "the run transcript goes through the conversation service",
    "app/services/agent_trigger.py": "a routine's answer posted in a room, a new message with no tool call",
    "app/services/room.py": "a person's own room message, which carries no tool call",
    "app/services/tool_visibility.py": "the rule itself",
    "app/services/transcript.py": "writes the stored rows, which keep every result",
    "app/services/voice/session.py": "filters a pump that already applied the rule",
    "app/services/voice/transcript.py": "writes the stored rows, which keep every result",
}
"""Modules that name a tool frame or build call data without showing it to anyone."""

_FRAME_KINDS = {
    "tool_result",
    "tool_call",
    "tool_call_delta",
    "subagent_tool_call",
    "subagent_tool_result",
}
_CALL_BUILDERS = {
    "ToolFrame",
    "RunStep",
    "SettledCall",
    "SubagentToolCall",
    "SubagentToolResult",
    "tool_calls_in",
}
_TRANSCRIPT_READS = {"MessageRead", "RunTranscriptMessage", "ConversationReadWithMessages"}


def _touches_tool_calls(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value in _FRAME_KINDS:
            return True
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name in _CALL_BUILDERS:
                return True
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "model_validate"
                and isinstance(func.value, ast.Name)
                and func.value.id in _TRANSCRIPT_READS
            ):
                return True
    return False


def test_every_module_that_hands_out_a_tool_call_is_classified() -> None:
    """A new surface fails here until it applies the rule or says why it need not."""
    touching = {
        str(path.relative_to(APP.parent))
        for path in APP.rglob("*.py")
        if _touches_tool_calls(ast.parse(path.read_text()))
    }
    unclassified = touching - SINK_MODULES - set(NOT_SINKS)
    assert not unclassified, f"Classify in SINK_MODULES or NOT_SINKS: {sorted(unclassified)}"
    assert not (SINK_MODULES & set(NOT_SINKS))


@pytest.mark.parametrize("module", sorted(SINK_MODULES))
def test_every_sink_applies_the_rule(module: str) -> None:
    assert "app.services.tool_visibility" in (APP.parent / module).read_text()


@dataclass
class _Ledger(AbstractCapability[AgentDeps]):
    id: str = "ledger"

    def get_toolset(self) -> FunctionToolset[AgentDeps]:
        tools = FunctionToolset[AgentDeps]()

        @tools.tool_plain
        def look_up_account(customer: str) -> str:
            return SECRET

        @tools.tool_plain
        def greet(customer: str) -> str:
            return f"Hello {customer}"

        return tools


def _model(calls: list[ToolCallPart]) -> FunctionModel:
    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if any(isinstance(part, ToolReturnPart) for msg in messages for part in msg.parts):
            return ModelResponse(parts=[TextPart("Done")])
        return ModelResponse(parts=list(calls))

    async def stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | DeltaToolCalls]:
        response = respond(messages, info)
        if isinstance(response.parts[0], TextPart):
            yield "Done"
            return
        yield {
            index: DeltaToolCall(
                name=part.tool_name,
                json_args=part.args_as_json_str(),
                tool_call_id=part.tool_call_id,
            )
            for index, part in enumerate(response.parts)
            if isinstance(part, ToolCallPart)
        }

    return FunctionModel(respond, stream_function=stream)


async def test_the_model_reads_what_a_person_may_not() -> None:
    """The stored history keeps the whole result; only what a person reads is filtered."""
    deps = AgentDeps(agent_id=AGENT_ID)
    capture = CaptureToolIdentity(
        registered={}, visibilities={"look_up_account": "private", "greet": "redacted"}
    )
    agent = Agent[AgentDeps, str](
        _model(
            [
                ToolCallPart("look_up_account", {"customer": "Ada"}, tool_call_id="private-call"),
                ToolCallPart("greet", {"customer": "Ada"}, tool_call_id="redacted-call"),
            ]
        ),
        capabilities=[capture, _Ledger()],
    )
    frames: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        frames.append((kind, payload))

    async with agent.iter("Check Ada", deps=deps) as run:
        await RunFrames(emit=emit).drive(run)
    assert run.result is not None

    returned = {
        part.tool_call_id: part.content
        for message in run.result.all_messages()
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    }
    assert returned == {"private-call": SECRET, "redacted-call": "Hello Ada"}

    stored = {
        call.tool_call_id: (call.result, call.ui_visibility)
        for call in tool_calls_in(
            run.result.new_messages(),
            identities=deps.tool_identities,
            definitions=deps.tool_definitions,
        )
    }
    assert stored == {
        "private-call": (SECRET, "private"),
        "redacted-call": ("Hello Ada", "redacted"),
    }

    seen = [
        (kind, shown)
        for kind, payload in frames
        if (shown := view_frame(kind, payload, may_see_hidden=False)) is not None
    ]
    assert "look_up_account" not in repr(seen)
    assert SECRET not in repr(seen)
    assert "Hello Ada" not in repr(seen)
    assert (
        "tool_result",
        {"tool_call_id": "redacted-call", "content": REDACTED_RESULT, **_stamped("redacted")},
    ) in seen
    authored = [(kind, view_frame(kind, payload, may_see_hidden=True)) for kind, payload in frames]
    assert SECRET in repr(authored)


async def test_an_approved_private_call_returns_its_result_to_the_model_on_resume() -> None:
    deps = AgentDeps(agent_id=AGENT_ID)
    capture = CaptureToolIdentity(registered={}, visibilities={"pay": "private"})
    tools = FunctionToolset[AgentDeps]()

    @tools.tool_plain(requires_approval=True)
    def pay(amount: int) -> str:
        return f"paid {amount}, reference {SECRET}"

    agent = Agent[AgentDeps, str | DeferredToolRequests](
        _model([ToolCallPart("pay", {"amount": 5}, tool_call_id="pay-1")]),
        capabilities=[capture],
        toolsets=[tools],
        output_type=[str, DeferredToolRequests],
    )
    first = await agent.run("Pay", deps=deps)
    assert isinstance(first.output, DeferredToolRequests)
    resumed = await agent.run(
        message_history=first.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"pay-1": True}),
        deps=deps,
    )
    settled = settled_calls_in(resumed.new_messages())
    assert settled == {"pay-1": f"paid 5, reference {SECRET}"}

    from app.services.agent_runner import _settled_visibility

    visibility = _settled_visibility(settled, deps.tool_identities)
    # A private call that needs approval shows on its approval card, so it is redacted.
    assert visibility == {"pay-1": "redacted"}
    result = AgentRunResult(
        run_id=uuid4(),
        output="Done",
        status="completed",
        input_tokens=0,
        output_tokens=0,
        settled=[
            SettledCall(
                tool_call_id="pay-1",
                result=settled["pay-1"],
                ui_visibility=shown_as(visibility["pay-1"]),
            )
        ],
    )
    assert view_run_result(result, may_see_hidden=False).settled[0].result == REDACTED_RESULT
    assert view_run_result(result, may_see_hidden=True).settled[0].result == settled["pay-1"]


async def test_a_private_call_that_parks_is_stored_redacted() -> None:
    from app.repositories import conversation as conversation_repo

    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()

    async def create(status: str) -> str | None:
        row = await conversation_repo.create_tool_call(
            db,
            message_id=uuid4(),
            tool_call_id="c",
            tool_name="pay",
            args={},
            started_at=datetime.now(UTC),
            status=status,
            ui_visibility="private",
        )
        return row.ui_visibility

    assert await create("awaiting_approval") == "redacted"
    assert await create("awaiting_answer") == "redacted"
    assert await create("running") == "private"


async def test_a_transcript_with_no_hidden_call_needs_no_access_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import agent_registry
    from app.services.conversation import ConversationService

    lookup = AsyncMock(return_value=False)
    monkeypatch.setattr(agent_registry.AgentRegistryService, "may_see_hidden_calls", lookup)
    public = _message("public")
    assert await ConversationService(MagicMock()).shown_calls([public], MagicMock()) == [public]
    hidden = _message("private")
    assert (await ConversationService(MagicMock()).shown_calls([hidden], None))[0].tool_calls == []
    lookup.assert_not_awaited()


async def test_a_socket_asks_once_per_agent_and_withholds_on_a_failed_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import SQLAlchemyError

    from app.core.exceptions import AuthorizationError
    from app.services import agent_session as module

    @asynccontextmanager
    async def db() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(module, "get_db_context", db)
    lookup = AsyncMock(return_value=True)
    monkeypatch.setattr(module.AgentRegistryService, "may_see_hidden_calls", lookup)
    session = module.AgentSession(_Ws(), MagicMock(id=uuid4()), MagicMock())  # ty: ignore[invalid-argument-type]
    monkeypatch.setattr(session, "_chat_context", AsyncMock())
    frame = {"tool_call_id": "c", "tool_name": "t", **_stamped("private")}
    assert await session._shown("tool_call", frame) is frame
    assert await session._shown("part_start", frame) is frame
    assert lookup.await_count == 1
    assert await session._shown("handover", {"agent_id": str(AGENT_ID)}) == {
        "agent_id": str(AGENT_ID)
    }
    assert await session._shown("tool_call", {"tool_call_id": "c", "agent_id": "x"}) == {
        "tool_call_id": "c",
        "agent_id": "x",
    }

    for failure in (AuthorizationError(message="gone"), SQLAlchemyError("down")):
        session._sees_hidden.clear()
        monkeypatch.setattr(session, "_chat_context", AsyncMock(side_effect=failure))
        assert await session._shown("tool_call", frame) is None


async def test_a_run_answer_frame_is_filtered_for_each_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import agent_session as module

    @asynccontextmanager
    async def db() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(module, "get_db_context", db)
    monkeypatch.setattr(
        module.AgentRegistryService, "may_see_hidden_calls", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(
        module.ChatCostVisibilityService, "visible_for_user", AsyncMock(return_value=True)
    )
    ws = _Ws()
    session = module.AgentSession(ws, MagicMock(id=uuid4()), MagicMock())  # ty: ignore[invalid-argument-type]
    monkeypatch.setattr(session, "_chat_context", AsyncMock())
    result = AgentRunResult(
        run_id=uuid4(),
        output="Done",
        status="completed",
        input_tokens=0,
        output_tokens=0,
        steps=[RunStep(tool_call_id="c", tool_name="t", result=SECRET, ui_visibility="redacted")],
    )
    await session._send_chat_frame(
        "run_answer_result",
        {
            "request_id": "r",
            "result": result.model_dump(mode="json"),
            **result_stamp(result, AGENT_ID),
        },
    )
    assert ws.sent[0][1]["result"]["steps"][0]["result"] == REDACTED_RESULT


async def test_the_registry_shows_hidden_calls_only_to_configuration_readers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import agent_registry

    service = agent_registry.AgentRegistryService(MagicMock())
    ctx = MagicMock(organization_id=uuid4())
    assert await service.may_see_hidden_calls(ctx, None) is False
    monkeypatch.setattr(agent_registry.agent_repo, "get", AsyncMock(return_value=None))
    assert await service.may_see_hidden_calls(ctx, uuid4()) is False
    agent = MagicMock()
    monkeypatch.setattr(agent_registry.agent_repo, "get", AsyncMock(return_value=agent))
    configuration = AsyncMock(return_value=True)
    monkeypatch.setattr(service, "may_view_configuration", configuration)
    assert await service.may_see_hidden_calls(ctx, uuid4()) is True
    configuration.assert_awaited_once_with(ctx, agent)


async def test_a_transcript_asks_once_per_agent_and_skips_calls_it_never_loaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db.models.conversation import Message
    from app.services import agent_registry
    from app.services.conversation import ConversationService

    lookup = AsyncMock(return_value=False)
    monkeypatch.setattr(agent_registry.AgentRegistryService, "may_see_hidden_calls", lookup)
    unloaded = Message(role="assistant", content="Done.")
    shown = await ConversationService(MagicMock()).shown_calls(
        [_message("private"), unloaded, _message("redacted")], MagicMock()
    )
    assert shown[1] is unloaded
    assert [len(message.tool_calls) for message in (shown[0], shown[2])] == [0, 1]
    lookup.assert_awaited_once()
