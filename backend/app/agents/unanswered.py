"""Deny, inside the run, what is left waiting on a person nobody is.

Two kinds of run have declared that nobody will answer them: an unattended run of
an agent whose spec says `unattended_approval: continue`, and an isolated eval.
Their own gates refuse a gated call before it can park - the approval channel's
`nobody_waits` and the isolation guard - and the question tool is not offered on
either. What can still reach the end of a step deferred is a deferral raised
somewhere else: an MCP server, a library tool, a delegate. Left alone, it ends the
run parked, waiting for a decision nobody is expected to make.

:class:`NobodyAnswers` is Harness's `DenyUnanswered`, run innermost, answering what
is left in the words those gates use, so a reader of the run sees one reason
however the call was refused. It denies a call waiting for an approval and answers
a Harness `ask_user` question. Any other deferral is a call the system completes
later - an external tool, a job waiting on a callback, a delegate still working -
and stays deferred.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Self

from pydantic_ai.tools import (
    DeferredToolApprovalResult,
    DeferredToolRequests,
    DeferredToolResults,
    RunContext,
    ToolDenied,
)
from pydantic_ai_harness.deny_unanswered import DenyUnanswered

from app.agents.approval import (
    NOBODY_ANSWERS,
    NOBODY_ANSWERS_IN_AN_EVAL,
    NOBODY_IN_AN_EVAL,
    NOBODY_WAITS,
    refusal,
)
from app.agents.deps import AgentDeps


@dataclass(kw_only=True)
class NobodyAnswers(DenyUnanswered[AgentDeps]):
    """Denies an approval and answers a question that no person will see.

    Every level of a delegation tree counts through the same channel, so a refusal
    three levels down is counted on the run somebody started.

    Attributes:
        reason: Why nobody can approve, in the words of `refusal`, so a denied
            call reads exactly like one the run's own gate refused.
        held_back: Counts each denied approval on the run's row, as the approval
            channel counts the calls it refuses. `None` for an eval, whose runs
            leave nobody anything to do by hand.
    """

    reason: str
    held_back: Callable[[], None] | None = None

    @classmethod
    def for_unattended(cls, *, held_back: Callable[[], None]) -> Self:
        """For an unattended run whose agent carries on rather than waits."""
        return cls(reason=NOBODY_WAITS, question_message=NOBODY_ANSWERS, held_back=held_back)

    @classmethod
    def for_eval(cls) -> Self:
        """For an isolated eval, which never has anybody to ask."""
        return cls(reason=NOBODY_IN_AN_EVAL, question_message=NOBODY_ANSWERS_IN_AN_EVAL)

    async def handle_deferred_tool_calls(
        self, ctx: RunContext[AgentDeps], *, requests: DeferredToolRequests
    ) -> DeferredToolResults | None:
        """Deny each held approval by name, and answer Harness's own questions."""
        results = await super().handle_deferred_tool_calls(ctx, requests=requests)
        if results is None:
            return None
        names = {part.tool_call_id: part.tool_name for part in requests.approvals}
        denied: dict[str, bool | DeferredToolApprovalResult] = {
            tool_call_id: ToolDenied(refusal(names[tool_call_id], self.reason))
            for tool_call_id in results.approvals
        }
        if self.held_back is not None:
            for _ in denied:
                self.held_back()
        return DeferredToolResults(approvals=denied, calls=results.calls)
