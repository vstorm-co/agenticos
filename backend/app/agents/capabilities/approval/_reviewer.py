"""The approval reviewer: a second model that may approve some gated calls inside the run.

Harness's `ApprovalReviewer` asks a second model a yes/no risk question about each
call waiting for approval and approves it through pydantic-ai when the answer is
`no`. The platform cannot take that approval as it is: the gate releases a call
only on a decision its approval channel recorded, so a call approved that way is
refused (`ApprovedOutsideTheQueueError`). This capability asks the same question
and decides through the channel instead, as the voice call's bridge does:

- **Only through the channel.** `ReviewedRelease.release_reviewed` takes the call
  off the parked set, records it to be written `approved` with this reviewer as
  decider, and hands the gate the parked arguments. The answer to pydantic-ai is a
  bare `ToolApproved()`, so nothing the reviewer says can change what runs.
- **Never a person's call.** A tool that always asks for a person is never sent to
  the model, and the channel refuses to release one even if asked. Nor is a tool
  outside the spec's list.
- **Governed like any model call.** The question goes through
  :func:`~app.agents.capabilities._ambient.run_ambient_agent`: checked against the
  caps before it is made and booked on the run. A review refused for budget, a
  failure, `yes` and `unsure` all leave the call for a person, exactly as without
  a reviewer. It never denies a call.
- **It approves only what it saw.** A call whose arguments hold anything
  :mod:`app.core.redaction` would replace is never sent to the model: the
  arguments come from the agent's model, so redacting them could hide from the
  reviewer exactly the part a release would run. Such a call waits for a person.
  With `include_conversation` the conversation reaches the model with each
  credential replaced.

Its prompt is Harness's, so a reviewer measured with Harness (#3580) asks the same
question here.
"""

import logging
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel
from pydantic_ai.capabilities import (
    AbstractCapability,
    CapabilityOrdering,
    HandleDeferredToolCalls,
)
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import (
    DeferredToolApprovalResult,
    DeferredToolRequests,
    DeferredToolResults,
    RunContext,
    ToolApproved,
)
from pydantic_ai_harness._judge import tool_call_prompt
from pydantic_ai_harness.approval_reviewer._capability import (
    _CONSEQUENCE_ASK,
    _REVIEWER_INSTRUCTIONS,
)
from pydantic_ai_harness.compaction._shared import HARNESS_HISTORY_NOTE
from pydantic_ai_harness.permissions._capability import person_only_request

from app.agents.approval import ReviewedRelease
from app.agents.capabilities._ambient import AmbientCallSkipped, run_ambient_agent
from app.agents.deps import AgentDeps
from app.core.redaction import scrubbed

logger = logging.getLogger(__name__)

CONVERSATION_WINDOW = 4_000
"""How many tokens of the conversation the reviewer reads, when it reads any."""


Answer = Literal["yes", "no", "unsure"]


class ReviewAnswer(BaseModel):
    """The reviewer's answer to its risk question about one call."""

    answer: Answer


@dataclass
class ChannelApprovalReviewer(AbstractCapability[AgentDeps]):
    """Answer the spec's risk question about listed calls, and release the `no`s through the channel.

    Attributes:
        name: What the approvals queue names as the decider of each call it approves.
        model: The model it asks, built from the spec's profile.
        model_settings: That profile's settings.
        question: The yes/no risk question; `no` approves the call.
        tools: The tool names, as the model calls them, whose calls it may approve.
        include_conversation: Show the model the conversation as well as the call.
    """

    name: str
    model: Model
    model_settings: ModelSettings | None
    question: str
    tools: frozenset[str]
    include_conversation: bool = False

    def get_ordering(self) -> CapabilityOrdering:
        """Decide before a `HandleDeferredToolCalls` handler hands the calls to a person."""
        return CapabilityOrdering(wraps=[HandleDeferredToolCalls])

    async def handle_deferred_tool_calls(
        self,
        ctx: RunContext[AgentDeps],
        *,
        requests: DeferredToolRequests,
    ) -> DeferredToolResults | None:
        """Approve the calls it may decide and the model clears; leave the rest unresolved."""
        channel = ctx.deps.request_approval
        if not isinstance(channel, ReviewedRelease):
            return None
        approved: dict[str, bool | DeferredToolApprovalResult] = {}
        for call in requests.approvals:
            if call.tool_name not in self.tools or person_only_request(
                requests.metadata.get(call.tool_call_id)
            ):
                continue
            args = channel.reviewable(call.tool_call_id)
            if args is None:
                continue
            if await self._answer(ctx, call, args) == "no" and channel.release_reviewed(
                call.tool_call_id, reviewer=self.name
            ):
                approved[call.tool_call_id] = ToolApproved()
        return DeferredToolResults(approvals=approved) if approved else None

    async def _answer(
        self, ctx: RunContext[AgentDeps], call: ToolCallPart, args: dict[str, Any]
    ) -> Answer | None:
        """The model's answer about `call` with the arguments it parked with, which are
        the ones a release runs; `None` when it was not asked or could not answer."""
        shown = tool_call_prompt(
            ctx.messages,
            call.tool_name,
            args,
            include_conversation=False,
            conversation_window=CONVERSATION_WINDOW,
        )
        if scrubbed(shown) != shown:
            logger.info(
                "Approval reviewer %s left %s to a person: its arguments hold a credential",
                self.name,
                call.tool_name,
            )
            return None
        prompt = scrubbed(
            tool_call_prompt(
                ctx.messages,
                call.tool_name,
                args,
                include_conversation=self.include_conversation,
                conversation_window=CONVERSATION_WINDOW,
            )
        )
        instructions = _REVIEWER_INSTRUCTIONS.format(
            question=self.question,
            consequence=_CONSEQUENCE_ASK,
            transcript_format=f"\n\n{HARNESS_HISTORY_NOTE}" if self.include_conversation else "",
        )
        try:
            review = await run_ambient_agent(
                ctx,
                output_type=ReviewAnswer,
                user_prompt=prompt,
                instructions=instructions,
                model=self.model,
                model_settings=self.model_settings,
            )
        except AmbientCallSkipped:
            logger.info(
                "Approval reviewer %s skipped a call: the run is at a budget cap", self.name
            )
            return None
        except Exception:
            # A reviewer that cannot answer leaves the call for a person, never fails the run.
            logger.exception("Approval reviewer %s could not review a call", self.name)
            return None
        return review.answer
