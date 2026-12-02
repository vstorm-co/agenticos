"""`AskUser` from pydantic-ai-harness, answered by whichever surface is running the agent."""

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from pydantic_ai.tools import RunContext
from pydantic_ai.toolsets import AgentToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai_harness.ask_user import (
    AskUser,
    AskUserAnsweredEvent,
    AskUserRequest,
    AskUserRequestedEvent,
    AskUserResponse,
    AskUserResult,
    AskUserToolset,
    ask_user_result,
)
from pydantic_ai_harness.ask_user._types import Questions

from app.agents.ask_user import cleared_response
from app.agents.deps import AgentDeps, QuestionsCallback

_channel: ContextVar[QuestionsCallback | None] = ContextVar("ask_user_channel", default=None)
"""The surface's question channel, for the length of one `ask_user_question` call.

The harness hands its answerer the questions and nothing else, while the channel
belongs to the run - so the call sets it here, from `ctx.deps`, around itself."""


async def through_the_surface(request: AskUserRequest) -> AskUserResponse:
    """Put the questions to the person on the surface running the agent.

    A surface with nobody to ask answers as a decline, which the model is told and
    carries on from - it must not decide on its own that nobody minds.
    """
    channel = _channel.get()
    if channel is None:
        return AskUserResponse(cancelled=True)
    return await channel(request)


class SurfaceQuestions(AskUserToolset[AgentDeps]):
    """The harness's `ask_user_question`, with the run's channel bound around each call."""

    async def ask_user_question(
        self, ctx: RunContext[AgentDeps], questions: Questions
    ) -> AskUserResult:
        """Ask the user one or more multiple-choice questions and wait for the answers.

        Use when the task is ambiguous and the workspace cannot answer it.
        Offer concrete options; the user may also provide a custom answer.

        Args:
            ctx: The running agent and its surface.
            questions: Related questions with unique headers and concrete options.
        """
        # The surface may park a run using CallDeferred. Answer inside the tool,
        # before the harness's external-event handler takes ownership of the wait.
        request = AskUserRequest(questions=tuple(questions))
        await ctx.emit(AskUserRequestedEvent(request=request))
        try:
            response = await through_the_surface(request)
        except Exception:
            await ctx.emit(
                AskUserAnsweredEvent(
                    request_id=request.id,
                    response=AskUserResponse(cancelled=True),
                    failed=True,
                )
            )
            raise
        if ctx.deps.redacts_question_secrets:
            response = cleared_response(response)
        await ctx.emit(AskUserAnsweredEvent(request_id=request.id, response=response))
        return ask_user_result(request, response)

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, Any],
        ctx: RunContext[AgentDeps],
        tool: ToolsetTool[AgentDeps],
    ) -> Any:
        token = _channel.set(ctx.deps.ask_questions)
        try:
            return await super().call_tool(name, tool_args, ctx, tool)
        finally:
            _channel.reset(token)


@dataclass(kw_only=True)
class AskTheUser(AskUser[AgentDeps]):
    """Ask the person running the agent one or more multiple-choice questions."""

    def get_toolset(self) -> AgentToolset[AgentDeps]:
        return SurfaceQuestions()


__all__ = ["AskTheUser", "SurfaceQuestions", "through_the_surface"]
