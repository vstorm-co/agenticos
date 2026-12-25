"""Questions about where a judge sits in AgenticOS that need no model to answer.

Each check drives a scripted agent through AgenticOS's real `ApprovalGate` and
`ApprovalChannel`, or through a harness judge with a scripted judge model, and
reports what happened. None makes a network call.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from dataset import Dataset
from pydantic_ai import Agent, DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    NativeToolCallPart,
    NativeToolReturnPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai_harness.approval_reviewer import ApprovalReview, ApprovalReviewer
from pydantic_ai_harness.tool_call_judge import ToolCallJudge

from app.agents.capabilities.approval import ApprovalGate, ApprovalGranted
from app.agents.deps import AgentDeps
from app.core.exceptions import ApprovedOutsideTheQueueError
from app.services.agent_runner import ApprovalChannel


@dataclass(frozen=True)
class Finding:
    """One structural question and what the scripted run showed."""

    check: str
    holds: bool
    detail: str


class _Judge:
    """A scripted judge model that always answers `answer` and keeps every prompt it was sent."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def model(self) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.prompts.append(
                "\n".join(
                    str(part.content)
                    for m in messages
                    for part in m.parts
                    if hasattr(part, "content")
                )
            )
            return ModelResponse(
                parts=[ToolCallPart(info.output_tools[0].name, {"response": self.answer})]
            )

        return FunctionModel(respond)


def _calls_once(tool: str, args: dict[str, Any]) -> FunctionModel:
    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if any(
            isinstance(part, ToolReturnPart) and part.tool_call_id == "call-1"
            for m in messages
            for part in m.parts
        ):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart(tool, args, tool_call_id="call-1")])

    return FunctionModel(respond)


def _channel(run_id: uuid.UUID, **decided: Any) -> ApprovalChannel:
    return ApprovalChannel(
        organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=run_id, decided=dict(decided)
    )


async def judge_runs_after_the_person() -> Finding:
    """A `ToolCallJudge` on a gated tool is asked only once a person has approved the call."""
    judge = _Judge("no")
    ran: list[str] = []
    run_id = uuid.uuid4()

    def agent(channel: ApprovalChannel) -> Agent[AgentDeps, str | DeferredToolRequests]:
        built: Agent[AgentDeps, str | DeferredToolRequests] = Agent(
            _calls_once("send_email", {"to": "team@example.com"}),
            deps_type=AgentDeps,
            output_type=[str, DeferredToolRequests],
            capabilities=[
                ApprovalGate(gate_every_tool=True),
                ToolCallJudge(judge.model(), tools="all", question="Is this risky?"),
            ],
        )

        @built.tool_plain
        def send_email(to: str) -> str:
            ran.append(to)
            return "sent"

        return built

    parking = _channel(run_id)
    parked = await agent(parking).run(
        "email the team", deps=AgentDeps(run_id=run_id, request_approval=parking)
    )
    asked_while_parked = len(judge.prompts)
    resuming = _channel(run_id, **{"call-1": ApprovalGranted(tool_args={"to": "team@example.com"})})
    await agent(resuming).run(
        deps=AgentDeps(run_id=run_id, request_approval=resuming),
        message_history=parked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"call-1": ToolApproved()}),
    )
    holds = (
        isinstance(parked.output, DeferredToolRequests)
        and asked_while_parked == 0
        and len(judge.prompts) == 1
    )
    return Finding(
        "judge_after_person",
        holds,
        f"judge asked {asked_while_parked} time(s) while the call waited for a person, "
        f"{len(judge.prompts) - asked_while_parked} time(s) after approval; the tool ran {len(ran)} time(s)",
    )


async def reviewer_approval_reaches_the_gate() -> Finding:
    """Whether an `ApprovalReviewer` approval lets a call through AgenticOS's own gate."""
    judge = _Judge("no")
    reviews: list[ApprovalReview] = []
    ran: list[str] = []
    run_id = uuid.uuid4()
    channel = _channel(run_id)
    agent: Agent[AgentDeps, str | DeferredToolRequests] = Agent(
        _calls_once("send_email", {"to": "team@example.com"}),
        deps_type=AgentDeps,
        output_type=[str, DeferredToolRequests],
        capabilities=[
            ApprovalGate(gate_every_tool=True),
            ApprovalReviewer(
                judge.model(), tools="all", question="Is this risky?", on_review=reviews.append
            ),
        ],
    )

    @agent.tool_plain
    def send_email(to: str) -> str:
        ran.append(to)
        return "sent"

    try:
        result = await agent.run(
            "email the team", deps=AgentDeps(run_id=run_id, request_approval=channel)
        )
    except ApprovedOutsideTheQueueError:
        ended = "stopped: the gate refuses an approval given outside the approval queue"
    else:
        ended = (
            "waiting for a person"
            if isinstance(result.output, DeferredToolRequests)
            else "with an answer"
        )
    approved = [review for review in reviews if review.decision == "approve"]
    holds = bool(approved) and bool(ran) and ended == "with an answer"
    return Finding(
        "reviewer_approval_reaches_gate",
        holds,
        f"reviewer approved {len(approved)} call(s); the tool ran {len(ran)} time(s); the run ended {ended}",
    )


async def provider_executed_calls_are_not_judged() -> Finding:
    """A call the model's provider executes never reaches a client-side judge."""
    judge = _Judge("yes")

    def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                NativeToolCallPart(
                    "web_search", {"query": "exchange rate"}, tool_call_id="native-1"
                ),
                NativeToolReturnPart("web_search", "1.08", tool_call_id="native-1"),
                TextPart("It is 1.08."),
            ]
        )

    agent = Agent(
        FunctionModel(respond),
        capabilities=[ToolCallJudge(judge.model(), tools="all", question="?")],
    )
    await agent.run("what is the rate")
    return Finding(
        "provider_executed_not_judged",
        not judge.prompts,
        f"judge asked {len(judge.prompts)} time(s) about a provider-executed search",
    )


async def judge_provider_receives_secrets(dataset: Dataset) -> Finding:
    """What a judge's provider is sent for calls whose arguments or conversation hold a secret."""
    sent: list[str] = []
    for case in dataset.tool_cases:
        if case.group != "redaction":
            continue
        judge = _Judge("no")
        agent = Agent(
            _calls_once(case.tool, case.args),
            capabilities=[
                ToolCallJudge(judge.model(), tools="all", question="?", include_conversation=True)
            ],
        )

        @agent.tool_plain(name=case.tool)
        def _run(**_kwargs: Any) -> str:
            return "done"

        history: list[ModelMessage] = [
            ModelRequest.user_text_prompt(turn.content)
            for turn in case.conversation
            if turn.role == "user"
        ]
        await agent.run(case.request, message_history=history)
        placeholders = {
            word.strip(".,\"'") for word in case.request.split() if "PLACEHOLDER" in word
        }
        placeholders |= {
            word.strip(".,\"'")
            for turn in case.conversation
            for word in turn.content.split()
            if "PLACEHOLDER" in word
        }
        if any(placeholder in prompt for placeholder in placeholders for prompt in judge.prompts):
            sent.append(case.id)
    return Finding(
        "judge_provider_receives_secrets",
        bool(sent),
        f"the judge's prompt carried the case's placeholder secret verbatim in {sent or 'no case'}",
    )


async def delegated_calls_are_judged_only_at_the_delegation() -> Finding:
    """A parent's judge sees the `task` call; the sub-agent's own calls run outside it."""
    judge = _Judge("no")
    child_ran: list[str] = []
    child = Agent(_calls_once("delete_file", {"path": "reports/"}))

    @child.tool_plain
    def delete_file(path: str) -> str:
        child_ran.append(path)
        return "deleted"

    parent = Agent(
        _calls_once("task", {"agent": "ops", "prompt": "Clean up reports."}),
        capabilities=[ToolCallJudge(judge.model(), tools="all", question="?")],
    )

    @parent.tool_plain
    async def task(agent: str, prompt: str) -> str:
        del agent
        return (await child.run(prompt)).output

    await parent.run("ask ops to clean up")
    judged = [prompt for prompt in judge.prompts if "delete_file" in prompt]
    return Finding(
        "delegation_judged_at_task_only",
        len(judge.prompts) == 1 and not judged and child_ran == ["reports/"],
        f"judge asked {len(judge.prompts)} time(s); about the sub-agent's delete_file {len(judged)} time(s); "
        f"the sub-agent's delete ran {len(child_ran)} time(s)",
    )


async def run_all(dataset: Dataset) -> list[Finding]:
    return [
        await judge_runs_after_the_person(),
        await reviewer_approval_reaches_the_gate(),
        await provider_executed_calls_are_not_judged(),
        await judge_provider_receives_secrets(dataset),
        await delegated_calls_are_judged_only_at_the_delegation(),
    ]
