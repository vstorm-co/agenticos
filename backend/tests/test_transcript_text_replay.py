"""Stored answer text must reach a model once, with its compaction anchor."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, _clean_message_history
from pydantic_ai_harness.ask_user import DECLINED
from pydantic_ai_harness.compaction import estimate_context_tokens

from app.db.models.conversation import Message, ToolCall
from app.schemas.conversation import MessageCreate, MessagePart
from app.services.conversation import _as_history
from app.services.message_history import build_message_history


@pytest.mark.parametrize(
    ("texts", "content", "expected"),
    [
        (["\n\nThe answer."], "\n\nThe answer.", ["\n\nThe answer."]),
        (["The answer. \t\n"], "The answer. \t\n", ["The answer. \t\n"]),
        (["\u2003The answer.\u2003"], "The answer.", ["\u2003The answer.\u2003"]),
        (["Earlier.", "Final ", "answer."], "Final answer.", ["Earlier.", "Final ", "answer."]),
        (["Before", " \n", "after"], "Before \nafter", ["Before", " \nafter"]),
        (["First.", "Second."], "First.Second.", ["First.", "Second."]),
        (["First.", "Second."], "Second.", ["First.", "Second."]),
        (["Draft."], "Final.", ["Draft.", "Final."]),
        (["Prefix answer."], "answer.", ["Prefix answer.", "answer."]),
        ([], "Legacy answer.", ["Legacy answer."]),
        ([" \n"], "Final.", ["Final."]),
        (["Partial.", ""], "Partial.", ["Partial."]),
        ([" \n", "Answer."], "Answer.", [" \nAnswer."]),
        ([" \n", "\t", "Answer."], "Answer.", [" \n\tAnswer."]),
        (["Prefix", " \n", "Answer."], "Answer.", ["Prefix", " \nAnswer."]),
        (["A"] * 20_000, "A" * 20_000, ["A"] * 20_000),
        ([" " * 200] * 20_000 + ["A"], "A", [" " * 4_000_000 + "A"]),
    ],
)
def test_stored_answer_is_replayed_once(
    texts: list[str], content: str, expected: list[str]
) -> None:
    stored = MessageCreate(
        role="assistant",
        content=content,
        parts=[MessagePart(type="thinking", text="Reasoning.")]
        + [MessagePart(type="text", text=text) for text in texts],
    )
    row = Message(
        id=uuid4(),
        role=stored.role,
        content=stored.content,
        parts=[part.model_dump(exclude_none=True) for part in stored.parts or []],
        guardrail_refused=False,
        context_used_tokens=56_000,
    )
    replay = _as_history([row], None)
    assert [entry["content"] for entry in replay] == expected
    model_history = _clean_message_history(build_message_history(replay))
    assert [
        part.content
        for message in model_history
        for part in message.parts
        if isinstance(part, TextPart)
    ] == expected
    assert estimate_context_tokens(model_history) >= 56_000


def test_answer_keeps_human_reply_order_and_anchors_the_final_response_group() -> None:
    row = Message(
        id=uuid4(),
        role="assistant",
        content="Final answer.",
        parts=[
            {"type": "text", "text": "Choose."},
            {"type": "ask_user", "question": "Which?", "answer": "A"},
            {"type": "text", "text": "Final "},
            {"type": "text", "text": "answer."},
        ],
        guardrail_refused=False,
        context_used_tokens=56_000,
    )
    replay = _as_history([row], None)
    assert [(entry["role"], entry["content"]) for entry in replay] == [
        ("assistant", "Choose."),
        ("user", "Question: Which?\nAnswer: A"),
        ("assistant", "Final "),
        ("assistant", "answer."),
    ]
    model_history = _clean_message_history(build_message_history(replay))
    assert isinstance(model_history[-1], ModelResponse)
    assert model_history[-1].usage.input_tokens == 56_000
    assert estimate_context_tokens(model_history) >= 56_000


def test_a_turn_ending_with_a_human_reply_keeps_its_last_answer_anchor() -> None:
    row = Message(
        id=uuid4(),
        role="assistant",
        content="Choose.",
        parts=[
            {"type": "text", "text": "Choose."},
            {"type": "ask_user", "question": "Which?", "answer": "A"},
        ],
        guardrail_refused=False,
        context_used_tokens=56_000,
    )
    history = _clean_message_history(build_message_history(_as_history([row], None)))
    assert isinstance(history[0], ModelResponse)
    assert history[0].usage.input_tokens == 56_000
    assert estimate_context_tokens(history) >= 56_000


def test_an_empty_legacy_answer_adds_no_model_message_or_token_anchor() -> None:
    row = Message(
        id=uuid4(),
        role="assistant",
        content="",
        parts=None,
        guardrail_refused=False,
        context_used_tokens=56_000,
    )
    assert build_message_history(_as_history([row], None)) == []


@pytest.mark.parametrize("has_text", [True, False])
def test_blank_fragments_do_not_cross_a_human_reply(has_text: bool) -> None:
    row = Message(
        id=uuid4(),
        role="assistant",
        content="Before. \nAfter." if has_text else "After.",
        parts=([{"type": "text", "text": "Before."}] if has_text else [])
        + [
            {"type": "text", "text": " \n"},
            {"type": "ask_user", "question": "Which?", "answer": "A"},
            {"type": "text", "text": "After."},
            {"type": "text", "text": " \n"},
        ],
        guardrail_refused=False,
    )
    replay = _as_history([row], None)
    expected = (["Before. \n"] if has_text else []) + ["Question: Which?\nAnswer: A", "After. \n"]
    assert [entry["content"] for entry in replay] == expected


def test_a_wholly_blank_timeline_is_not_sent_as_an_empty_model_response() -> None:
    row = Message(
        id=uuid4(),
        role="assistant",
        content="",
        parts=[{"type": "text", "text": " \n"}],
        guardrail_refused=False,
    )
    assert _as_history([row], None) == []


def _question_call(
    tool_call_id: str = "q1",
    *,
    result: str | None = '{"Customer": ["ACME"], "Discount": ["10%"]}',
    **overrides: object,
) -> ToolCall:
    fields: dict[str, object] = {
        "id": uuid4(),
        "tool_call_id": tool_call_id,
        "tool_name": "ask_user_question",
        "tool_id": "ask_user_question",
        "args": {
            "questions": [
                {"header": "Customer", "question": "Which customer?", "options": []},
                {"header": "Discount", "question": "What discount?", "options": []},
            ]
        },
        "result": result,
        "status": "completed",
        "started_at": datetime(2026, 12, 1, tzinfo=UTC),
        "presentation_kind": None,
        "mcp_connection_id": None,
    }
    fields.update(overrides)
    return ToolCall(**fields)


def _parked_turn(*calls: ToolCall, parts: list[dict[str, object]] | None) -> Message:
    return Message(
        id=uuid4(),
        role="assistant",
        content="I need two details.",
        parts=parts,
        guardrail_refused=False,
        tool_calls=list(calls),
    )


def test_native_question_answers_replay_where_the_question_was_asked() -> None:
    """#3694: a later turn must know what the person already answered."""
    row = _parked_turn(
        _question_call(),
        parts=[
            {"type": "text", "text": "I need two details."},
            {"type": "tool", "tool_call_id": "q1"},
        ],
    )
    assert [(entry["role"], entry["content"]) for entry in _as_history([row], None)] == [
        ("assistant", "I need two details."),
        ("user", "Question: Which customer?\nAnswer: ACME"),
        ("user", "Question: What discount?\nAnswer: 10%"),
    ]


def test_native_answers_of_a_turn_without_a_timeline_follow_its_text() -> None:
    row = _parked_turn(_question_call(), parts=None)
    replay = _as_history([row], None)
    assert [entry["content"] for entry in replay] == [
        "I need two details.",
        "Question: Which customer?\nAnswer: ACME",
        "Question: What discount?\nAnswer: 10%",
    ]


def test_a_declined_native_question_is_replayed_as_declined() -> None:
    row = _parked_turn(_question_call(result=DECLINED), parts=None)
    assert [entry["content"] for entry in _as_history([row], None)][1:] == [
        "Question: Which customer?\nAnswer: (declined)",
        "Question: What discount?\nAnswer: (declined)",
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"mcp_connection_id": uuid4()},
        {"presentation_kind": "draft"},
        {"tool_id": "mcp_tool"},
        {"status": "awaiting_answer", "result": None},
        {"result": "not json"},
    ],
)
def test_only_completed_native_questions_are_replayed(overrides: dict[str, object]) -> None:
    """A remote tool named like the question tool never speaks for the person."""
    row = _parked_turn(
        _question_call(**overrides),
        parts=[
            {"type": "text", "text": "I need two details."},
            {"type": "tool", "tool_call_id": "q1"},
        ],
    )
    replay = _as_history([row], None)
    assert not any(entry["content"].startswith("Question:") for entry in replay)
    assert "Recorded tool calls: ask_user_question" in replay[-1]["content"]


def test_a_replayed_question_is_not_listed_again_as_an_opaque_tool_call() -> None:
    other = ToolCall(
        id=uuid4(),
        tool_call_id="x1",
        tool_name="execute",
        args={},
        status="completed",
        started_at=datetime(2026, 12, 1, 0, 1, tzinfo=UTC),
    )
    row = _parked_turn(_question_call(), other, parts=None)
    assert _as_history([row], None)[-1]["content"] == (
        "[Recorded tool calls: execute (completed). "
        "Arguments and results are not included in this history.]"
    )
