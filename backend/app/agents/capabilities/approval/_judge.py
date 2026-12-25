"""The tool-call judge: a second model that may refuse a tool call before the approval gate.

Harness's `ToolCallJudge` asks a second model a yes/no question about each call and
blocks it on `yes`, but it runs innermost - after the approval gate has already
parked the call - and on `no` it lets the call through. The platform keeps only
the half that takes away:

- **Before the gate, and only ever a refusal.** `yes` refuses the call: it never
  runs, the model reads a fixed refusal that repeats neither the arguments nor the
  answer, and the approval channel records a `rejected` row decided by the judge.
  `no`, `unsure`, a failure and a budget cap all hand the call to the gate as
  without a judge, so a gated call still waits for a person and an ungated one
  runs as it always did, but for a call the judge could not see whole (below). A refused call its author made private is refused without
  the row.
- **Never a decision twice.** A call a resume replays with a person's decision is
  not judged again, nor is a delegation the resume continues, nor the replay of a
  call released inside the run, such as by the approval reviewer.
- **Only calls that act.** A tool that only reads, a tool that is itself a question
  to the person, and a tool outside the spec's list are never judged.
- **Governed like any model call.** The question goes through
  :func:`~app.agents.capabilities._ambient.run_ambient_agent`: checked against the
  caps before it is made and booked on the run.
- **No credential in its prompt.** The call and the conversation reach its model
  with every credential :mod:`app.core.redaction` finds replaced; the call itself
  runs with its own arguments.
- **A call it could not see whole goes to a person.** The arguments come from the
  agent's model, so an injection can shape the telling part like a credential and
  hide it from the judge. A call whose arguments were redacted is still refused on
  `yes`; on anything else the gate asks a person about it, even for a tool the spec
  left ungated.

Its instructions and prompt are Harness's, so a judge measured with Harness asks the
same question here.
"""

import logging
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any

from pydantic_ai.capabilities import AbstractCapability, WrapToolExecuteHandler
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext, ToolDefinition
from pydantic_ai_harness._judge import JudgeAnswer, tool_call_prompt
from pydantic_ai_harness.compaction._shared import HARNESS_HISTORY_NOTE
from pydantic_ai_harness.tool_call_judge._capability import _JUDGE_INSTRUCTIONS
from pydantic_core import PydanticSerializationError, to_jsonable_python

from app.agents.approval import ApprovalRequest, JudgedCalls, left_to_a_person
from app.agents.capabilities._ambient import AmbientCallSkipped, run_ambient_agent
from app.agents.deps import AgentDeps
from app.agents.durable_code import active_code
from app.agents.isolation import ToolClass, classify
from app.agents.mcp import ACCOUNT, PLATFORM_TOOL
from app.core.redaction import scrubbed

logger = logging.getLogger(__name__)

CONVERSATION_WINDOW = 4_000
"""How many tokens of the conversation the judge reads, when it reads any."""


def judged_refusal(tool_name: str) -> str:
    """What the model reads for a call the judge refused.

    Names no argument and no answer: the refusal goes back into a conversation the
    judge was protecting, and the judge's reasons are not the model's to argue with.
    """
    return (
        f"'{tool_name}' was not performed: the agent's tool-call judge refused it. "
        "This is final - do not call it again. Continue without it, and tell the user "
        "what you were about to do and that it was refused."
    )


def _private(deps: AgentDeps, tool_call_id: str) -> bool:
    """Whether the people using the agent see nothing of the call.

    Such a refusal is left out of the approvals history: anyone who decides
    approvals reads it, and only whoever may view the agent's configuration may see
    a private call. Nobody was asked about it, so no card ever named it either.
    """
    identity = deps.tool_identities.get(tool_call_id)
    return identity is not None and identity.ui_visibility == "private"


@dataclass
class PreGateJudge(AbstractCapability[AgentDeps]):
    """Answer the spec's question about each judged call before the gate, and refuse the `yes`es.

    Attributes:
        name: What the approvals queue names as the decider of each call it refuses.
        model: The model it asks, built from the spec's profile.
        model_settings: That profile's settings.
        question: The yes/no question; `yes` refuses the call.
        tools: The tool names, as the model calls them, whose calls it judges, or
            `None` for every tool that does more than read.
        include_conversation: Show the model the conversation as well as the call.
        known_tools: What each registry tool of the spec is, by the name the model
            calls it, for telling a read from an act.
        asking_tool_names: Tools that are themselves a question to the person.
        tool_ids: Effective tool name to its capability's stable tool id, for the row.
    """

    name: str
    model: Model
    model_settings: ModelSettings | None
    question: str
    tools: frozenset[str] | None = None
    include_conversation: bool = False
    known_tools: Mapping[str, ToolClass] | None = None
    asking_tool_names: frozenset[str] = frozenset()
    tool_ids: Mapping[str, str] | None = None

    def judges(self, tool_def: ToolDefinition) -> bool:
        """Whether a call to this tool is put to the judge at all."""
        if tool_def.name in self.asking_tool_names:
            return False
        if self.tools is not None:
            return tool_def.name in self.tools
        return not classify(tool_def, self.known_tools or {}).read_only

    async def wrap_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        """Refuse the call on `yes`; hand every other outcome to the gate unchanged."""
        if not self.judges(tool_def):
            return await handler(args)
        try:
            asked = to_jsonable_python(args)
        except PydanticSerializationError, UnicodeDecodeError:
            logger.warning(
                "Tool-call judge %s cannot show %s on run %s to its model; leaving it to the gate",
                self.name,
                tool_def.name,
                ctx.deps.run_id,
            )
            return await handler(args)
        request = self._request(call, tool_def, asked)
        channel = ctx.deps.request_approval
        recorder = channel if isinstance(channel, JudgedCalls) else None
        # Worked out before the decision is looked up: the replay of a call left to a
        # person has to reach the gate as one again, or a rejection would never be read.
        shown = self._prompt(ctx, call, asked, include_conversation=False)
        asks = left_to_a_person(call.tool_call_id) if scrubbed(shown) != shown else nullcontext()
        if (recorder is not None and recorder.already_decided(request)) or await self._answer(
            ctx, call, asked
        ) != "yes":
            with asks:
                return await handler(args)
        logger.info(
            "Tool-call judge %s refused %s (call %s) on run %s",
            self.name,
            tool_def.name,
            call.tool_call_id,
            ctx.deps.run_id,
        )
        if recorder is not None and not _private(ctx.deps, call.tool_call_id):
            recorder.record_judged_refusal(request, judge=self.name)
        if active_code.get() == call.tool_call_id:
            raise RuntimeError("The tool-call judge refused the call")
        return judged_refusal(tool_def.name)

    def _request(
        self, call: ToolCallPart, tool_def: ToolDefinition, asked: dict[str, Any]
    ) -> ApprovalRequest:
        owned = tool_def.capability_id is not None
        metadata = tool_def.metadata or {}
        return ApprovalRequest(
            capability_id=tool_def.capability_id,
            tool_name=tool_def.name,
            tool_call_id=call.tool_call_id,
            tool_args=asked,
            account=None if owned else metadata.get(ACCOUNT),
            capability_tool_id=(self.tool_ids or {}).get(tool_def.name) if owned else None,
            platform_call=not owned and metadata.get(PLATFORM_TOOL) is True,
        )

    @staticmethod
    def _prompt(
        ctx: RunContext[AgentDeps],
        call: ToolCallPart,
        args: dict[str, Any],
        *,
        include_conversation: bool,
    ) -> str:
        return tool_call_prompt(
            ctx.messages,
            call.tool_name,
            args,
            include_conversation=include_conversation,
            conversation_window=CONVERSATION_WINDOW,
        )

    async def _answer(
        self, ctx: RunContext[AgentDeps], call: ToolCallPart, args: dict[str, Any]
    ) -> JudgeAnswer | None:
        """The model's answer about `call`; `None` when it was not asked or could not answer."""
        prompt = scrubbed(
            self._prompt(ctx, call, args, include_conversation=self.include_conversation)
        )
        instructions = _JUDGE_INSTRUCTIONS.format(
            question=self.question,
            transcript_format=f"\n\n{HARNESS_HISTORY_NOTE}" if self.include_conversation else "",
        )
        try:
            return await run_ambient_agent(
                ctx,
                output_type=JudgeAnswer,
                user_prompt=prompt,
                instructions=instructions,
                model=self.model,
                model_settings=self.model_settings,
            )
        except AmbientCallSkipped:
            logger.info("Tool-call judge %s skipped a call: the run is at a budget cap", self.name)
            return None
        except Exception:
            # A judge that cannot answer leaves the call to the gate, never fails the run.
            logger.exception("Tool-call judge %s could not judge a call", self.name)
            return None
