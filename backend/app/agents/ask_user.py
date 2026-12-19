"""Asking the person who is sitting there.

An agent can pause a run to put questions to the user and resume with their
answers. The console saves the agent's own questions as a paused run before
showing the card; delegates can also ask through a live surface callback.
This module shares the question schema and answer rendering between surfaces.

The `ask_user` capability supplies the harness tool. The surface decides how
the person answers it; without a question channel the agent is told they
declined. `AgentDeps.ask_user` is the separate, optional callback for a
delegate's live question.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field
from pydantic_ai.exceptions import CallDeferred
from pydantic_ai.messages import ToolCallPart
from pydantic_ai_harness.ask_user import (
    DECLINED,
    AskUserAnswer,
    AskUserRequest,
    AskUserResponse,
)
from pydantic_ai_harness.ask_user import TOOL_NAME as ASK_USER_TOOL
from subagents_pydantic_ai import current_subagent_state

from app.core.redaction import scrubbed

if TYPE_CHECKING:
    # The model imports agent modules; the type alone is needed here.
    from app.db.models.conversation import ToolCall

MAX_QUESTIONS = 10
QUESTION_DEFERRED_KIND = "ask_user"


class QuestionChoice(BaseModel):
    """One answer a question offers."""

    label: str = Field(description="What the person picks, in a few words.")
    description: str | None = Field(
        default=None, description="What picking it means, shown under the label."
    )


class QuestionItem(BaseModel):
    """One question to put to the user, as the console's question card draws it.

    The same shape for a delegate's one free-text question (`ask_parent`) and for
    the `ask_user` capability's batch of multiple-choice ones (#2064), so the
    surface keeps a single card and a single frame for both.
    """

    question: str = Field(description="The question text.")
    header: str | None = Field(
        default=None, description="A short label for the question, shown as a chip."
    )
    options: list[QuestionChoice] = Field(
        default_factory=list,
        description="Optional suggested answers, shown as choices.",
    )
    multi_select: bool = Field(default=False, description="Whether several options may be picked.")
    allow_custom: bool = Field(
        default=True,
        description="Whether the user may type a free-form answer instead of picking an option.",
    )


def wire_questions(request: AskUserRequest) -> list[dict[str, Any]]:
    """The `ask_user` capability's questions, as the surface's question frame carries them."""
    return [
        QuestionItem(
            question=question.question,
            header=question.header,
            options=[
                QuestionChoice(label=option.label, description=option.description)
                for option in question.options
            ],
            multi_select=question.multi_select,
        ).model_dump()
        for question in request.questions
    ]


def _custom(text: Any) -> str:
    """Typed text, kept to what the harness accepts: printable, newlines allowed."""
    return "".join(char for char in str(text) if char.isprintable() or char == "\n").strip()


def answers_to_response(request: AskUserRequest, answers: list[Any]) -> AskUserResponse:
    """The surface's answers - a list parallel to the questions - as the harness reads them.

    The client is untrusted, so nothing it sends can fail the run: a label the
    question did not offer is dropped, a second pick on a single-select question
    is ignored, and a question left without a usable answer reads "(skipped)".
    Every question skipped is the person declining, which the model is told.
    Picks sent with typed text become one typed answer, the labels first, because
    the harness takes either picks or text for a question, never both.
    """
    picked: list[AskUserAnswer] = []
    answered = False
    for index, question in enumerate(request.questions):
        raw = answers[index] if index < len(answers) else None
        entry = raw if isinstance(raw, dict) else {}
        offered = [option.label for option in question.options]
        selected = entry.get("selected")
        labels = [
            label
            for label in dict.fromkeys(selected if isinstance(selected, list) else [])
            if label in offered
        ]
        if not question.multi_select:
            labels = labels[:1]
        text = entry.get("answer")
        typed = "" if entry.get("skipped") or text is None else _custom(text)
        if typed:
            if labels:
                typed = f"{', '.join(labels)}: {typed}"
            picked.append(AskUserAnswer(header=question.header, custom_answer=typed))
            answered = True
        elif labels:
            picked.append(AskUserAnswer(header=question.header, selected=tuple(labels)))
            answered = True
        else:
            picked.append(AskUserAnswer(header=question.header, custom_answer="(skipped)"))
    if not answered:
        return AskUserResponse(cancelled=True)
    return AskUserResponse(answers=tuple(picked))


def cleared_response(response: AskUserResponse) -> AskUserResponse:
    """`response` with every credential in a typed answer replaced by its placeholder."""
    return replace(
        response,
        answers=tuple(
            answer
            if answer.custom_answer is None
            else replace(answer, custom_answer=scrubbed(answer.custom_answer))
            for answer in response.answers
        ),
    )


def clearing(
    ask: Callable[[str, list[str]], Awaitable[str]],
) -> Callable[[str, list[str]], Awaitable[str]]:
    """`ask`, its typed answer returned with every credential replaced by its placeholder."""

    async def ask_cleared(question: str, options: list[str]) -> str:
        return scrubbed(await ask(question, options))

    return ask_cleared


def asking_delegate() -> str | None:
    """The delegate whose `ask_parent` is running, or `None` for the main agent.

    `ask_parent` hands the surface the question and nothing else, so a stored
    question could say that one was asked and not who asked it - and a specialist
    asking reads differently in a transcript from the agent the person is talking
    to asking (#1042). The library binds the delegation's state for the duration
    of the delegation, so it is bound in the call this is made from and unbound
    again the moment the delegation returns.

    **Call it where the question is put, not where its answer arrives.** The
    answer comes back on the socket's receive loop, which is a different task
    with no delegation bound, and this would answer `None` for every question.
    """
    state = current_subagent_state()
    return state.name if state is not None else None


def render_answer(answer: dict[str, Any] | None) -> str:
    """One collected answer, as the model should read it.

    A missing or malformed entry is "(no answer)" rather than an error: the surface
    returns a list parallel to the questions, and a delegate that asked one question
    reads one answer whether or not the person typed anything.
    """
    if not isinstance(answer, dict):
        return "(no answer)"
    if answer.get("skipped"):
        return "(skipped)"
    selected = answer.get("selected")
    text = answer.get("answer")
    typed = "" if text is None else str(text).strip()
    if isinstance(selected, list) and selected:
        labels = ", ".join(str(label) for label in selected)
        return f"{labels}: {typed}" if typed else labels
    return typed or "(no answer)"


def format_answers(questions: list[dict[str, Any]], answers: list[dict[str, Any]]) -> str:
    """Render the collected answers as a readable Q/A transcript for the model."""
    lines: list[str] = []
    for i, q in enumerate(questions):
        a = answers[i] if i < len(answers) else None
        lines.append(f"Q: {q.get('question', '')}\nA: {render_answer(a)}")
    return "\n\n".join(lines)


def question_request(call: ToolCallPart) -> AskUserRequest:
    """Read a call already identified as a question, retaining its exposed name.

    Tool overrides may rename `ask_user_question`. The harness parser accepts
    only its canonical name, so normalize a copy after the parked question ids
    have identified this call; unrelated calls must not use this parser.
    """
    return AskUserRequest.from_tool_call(replace(call, tool_name=ASK_USER_TOOL))


def parked_status(tool_name: str, *, awaiting_answer: bool = False) -> str:
    """What a stored step reads while its run waits on a person (#2064).

    `awaiting_answer` identifies renamed question tools from their parked call
    ids. The canonical tool name remains a fallback for older callers. Other
    parked calls wait on approvals.
    """
    return (
        "awaiting_answer" if awaiting_answer or tool_name == ASK_USER_TOOL else "awaiting_approval"
    )


async def park_the_question(request: AskUserRequest) -> AskUserResponse:
    """The question channel of a surface that answers later: the run parks on it.

    For a chat, where the question is put as buttons once the turn has ended and
    a press continues the run (#2064). Raising `CallDeferred` from inside the
    tool is what ends the run waiting on this call. Its metadata identifies a
    question even when an agent's tool override changed its exposed name.
    """
    raise CallDeferred(metadata={"kind": QUESTION_DEFERRED_KIND})


@dataclass(frozen=True)
class QuestionExchange:
    """One native question as it was put, and what the person answered.

    `answers` is empty when the person declined the whole card - the model was
    told so, and a later turn has to know that too, or it asks again.
    """

    question: str
    answers: tuple[str, ...]


def native_question_exchanges(call: ToolCall) -> list[QuestionExchange]:
    """The questions a completed native `ask_user_question` call put, with their answers.

    Identity is server-owned (`tool_id`), never the exposed name, so a renamed
    question still counts and a remote MCP tool called `ask_user_question` - or a
    draft presentation - never does: its text is a tool's, not a person's.
    Anything that does not parse as the harness's own result is no exchange.
    """
    if (
        call.tool_id != ASK_USER_TOOL
        or call.presentation_kind is not None
        or call.mcp_connection_id is not None
        or call.status != "completed"
        or not call.result
    ):
        return []
    questions = call.args.get("questions") if isinstance(call.args, dict) else None
    if not isinstance(questions, list):
        return []
    asked = [
        (question["header"], question["question"])
        for question in questions
        if isinstance(question, dict)
        and isinstance(question.get("header"), str)
        and isinstance(question.get("question"), str)
    ]
    if call.result == DECLINED:
        return [QuestionExchange(question=text, answers=()) for _, text in asked]
    try:
        answers = json.loads(call.result)
    except json.JSONDecodeError:
        return []
    if not isinstance(answers, dict):
        return []
    exchanges: list[QuestionExchange] = []
    for header, text in asked:
        values = answers.get(header)
        if isinstance(values, list):
            exchanges.append(
                QuestionExchange(
                    question=text,
                    answers=tuple(value for value in values if isinstance(value, str)),
                )
            )
    return exchanges


def replayed_exchange(exchange: QuestionExchange) -> str:
    """One answered question as a later turn's history reads it."""
    answer = ", ".join(value.strip() for value in exchange.answers if value.strip())
    return f"Question: {exchange.question}\nAnswer: {answer or '(declined)'}"
