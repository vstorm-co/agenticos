"""Delegation on Pydantic AI Harness `SubAgents`, piloted for one pinned read-only delegate.

The runner picks this engine only when `HARNESS_SUBAGENTS_PILOT` is on and the run's
sole delegate is a published agent, pinned, read-only and delegated to synchronously
(`SubagentRuntime.engine`). Everything the platform decides about a delegation stays
where it is on the library engine, so the two behave the same to a reader:

* `DelegatingToolset` still opens, accounts for and closes every delegation, so the
  ledger, the child run row and the fan-out ceiling are unchanged.
* `_PilotAgent` runs the delegate on its own deps and workspace through the same
  stand-in the library engine uses, streams its frames through the journal, and
  records the outcome on a task handle the journal settles from.
* `_TaskShaped` offers Harness's delegate tool under the `task` contract that the
  transcript, the approval gate and the console already read.
* `PausedStateStore` keeps the child state Harness saves when the delegate stops for
  a person on the run's `DelegationStash`, so it is written into the paused run and
  read back by the continuation rather than living in one process's memory.

This module is imported only when a run chose the engine.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, TypedDict, cast
from uuid import uuid4

from pydantic import TypeAdapter
from pydantic_ai.agent import AbstractAgent, AgentRunResult, WrapperAgent
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.tools import DeferredToolRequests, RunContext
from pydantic_ai.toolsets import AbstractToolset, AgentToolset, ToolsetTool, WrapperToolset
from pydantic_ai_harness.sub_agents import SubAgent, SubAgents
from subagents_pydantic_ai import TaskHandle, TaskManager, TaskStatus

from app.agents.capabilities.subagents._capability import (
    Delegation,
    _LazyAgent,
    delegation_limits,
)
from app.agents.capabilities.subagents._journal import DelegationJournal
from app.agents.capabilities.subagents._toolset import TASK_TOOL, DelegatingToolset
from app.agents.deps import AgentDeps
from app.agents.spec import DelegationMode
from app.agents.subagent_runtime import ResolvedSubagent, SubagentRuntime
from app.core.exceptions import BadRequestError

HARNESS_STATE_MAX_BYTES = 2 * 1024 * 1024
"""The largest child state one Harness delegation may leave in a paused run.

The state is the delegate's conversation up to the stop, written into the run's
`paused_state` column; a delegate that read far more than this before asking for
approval fails rather than growing that row without bound.
"""

_TASK_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "subagent_type": {
            "type": "string",
            "description": "The specialist to hand the work to, by its name in your instructions.",
        },
        "description": {
            "type": "string",
            "description": (
                "The complete, self-contained instruction for the specialist. It cannot see "
                "this conversation, so include everything it needs."
            ),
        },
    },
    "required": ["subagent_type", "description"],
    "additionalProperties": False,
}


class _TaskArguments(TypedDict):
    subagent_type: str
    description: str


_TASK_ARGUMENTS = TypeAdapter(_TaskArguments)


class PausedStateStore:
    """Pydantic AI Harness's `DeferredStateStore`, kept on the run's delegation stash.

    `take` removes what it returns, as the protocol requires: a stored state continues
    one delegation once.
    """

    def __init__(
        self, states: dict[str, bytes], *, max_bytes: int = HARNESS_STATE_MAX_BYTES
    ) -> None:
        self._states = states
        self._max_bytes = max_bytes

    async def save(self, state_id: str, state: bytes) -> None:
        """Keep a stopped delegate's state until the run is paused.

        Raises:
            BadRequestError: If the state is larger than a paused run may hold.
        """
        if len(state) > self._max_bytes:
            raise BadRequestError(
                message="A delegate stopped with more conversation than a paused run can keep",
                details={"size_bytes": len(state), "limit_bytes": self._max_bytes},
            )
        self._states[state_id] = state

    async def take(self, state_id: str) -> bytes | None:
        """The state saved under `state_id`, removed, or `None` when there is none."""
        return self._states.pop(state_id, None)


@dataclass
class _TaskShaped(WrapperToolset[AgentDeps]):
    """Harness's delegate tool, offered as `task(subagent_type, description)`.

    The tool name is set on `SubAgents`; the arguments are renamed here, because the
    transcript, `isolation` and the console's delegation card read `subagent_type`.
    """

    async def get_tools(self, ctx: RunContext[AgentDeps]) -> dict[str, ToolsetTool[AgentDeps]]:
        """The wrapped tools, with the delegate tool's schema and validator replaced."""
        tools = await super().get_tools(ctx)
        tool = tools.get(TASK_TOOL)
        if tool is None:
            return tools
        return {
            **tools,
            TASK_TOOL: replace(
                tool,
                tool_def=replace(tool.tool_def, parameters_json_schema=_TASK_PARAMETERS),
                args_validator=_TASK_ARGUMENTS.validator,
            ),
        }

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, Any],
        ctx: RunContext[AgentDeps],
        tool: ToolsetTool[AgentDeps],
    ) -> Any:
        """Hand the delegate tool's arguments over under the names Harness takes."""
        if name == TASK_TOOL:
            tool_args = {"agent_name": tool_args["subagent_type"], "task": tool_args["description"]}
        return await self.wrapped.call_tool(name, tool_args, ctx, tool)


class _PilotAgent(WrapperAgent[AgentDeps, Any]):
    """The delegate Harness runs: built late, run as the library engine runs it, and recorded.

    `wrapped` is the delegate's built agent, built the first time anything reads it -
    which Harness does only once a delegation starts. `run` is the one entry point
    Harness calls.
    """

    def __init__(self, delegate: ResolvedSubagent, journal: DelegationJournal) -> None:
        self._delegate = delegate
        self._journal = journal
        self._stand_in = _LazyAgent(delegate, journal, resumes_itself=True)

    @property
    def wrapped(self) -> AbstractAgent[AgentDeps, Any]:
        """The delegate's own agent."""
        return self._stand_in._built()

    async def run(self, user_prompt: Any = None, **kwargs: Any) -> AgentRunResult[Any]:
        """Run one delegation, and leave its outcome where the journal settles it.

        Raises:
            RuntimeError: If no delegation is open, which only a caller outside
                `DelegatingToolset` can cause.
        """
        delegation = self._journal.current()
        if delegation is None:
            raise RuntimeError("A Harness delegation ran outside the delegating toolset")
        handle = TaskHandle(
            task_id=uuid4().hex,
            subagent_name=delegation.name,
            description=delegation.prompt,
            status=TaskStatus.RUNNING,
            started_at=datetime.now(UTC),
        )
        self._journal.tasks.handles[handle.task_id] = handle
        # Harness hands the child the parent's own deps; the platform's delegate gets
        # the clone the library engine gives it, with nothing left to delegate.
        deps = cast(AgentDeps, kwargs["deps"]).clone_for_subagent(0)
        kwargs["deps"] = deps
        kwargs["event_stream_handler"] = self._journal.labelled_stream(
            deps.subagent_events, handle.task_id
        )
        kwargs["usage_limits"] = delegation_limits(self._delegate)
        try:
            result: AgentRunResult[Any] = await self._stand_in.run(user_prompt, **kwargs)
        except UsageLimitExceeded as error:
            handle.finish(
                TaskStatus.FAILED, error=f"usage limit exceeded: {error}", exception=error
            )
            raise
        except Exception as error:
            handle.finish(
                TaskStatus.FAILED, error=f"{type(error).__name__}: {error}", exception=error
            )
            raise
        _record(handle, result)
        return result


def _record(handle: TaskHandle, result: AgentRunResult[Any]) -> None:
    """What a finished or stopped delegate run leaves on its handle for the journal."""
    stopped = isinstance(result.output, DeferredToolRequests)
    if stopped:
        handle.finish(TaskStatus.DEFERRED, error="The delegate is waiting for a person")
        handle.deferred_requests = result.output
    else:
        handle.finish(TaskStatus.COMPLETED, result=str(result.output))
        # Only a finished conversation is kept on the handle: a stopped one lives in the
        # state Harness stored, and the paused run must not carry it twice.
        handle.message_history = result.all_messages_json().decode()
    handle.usage = result.usage
    handle.run_id = result.run_id


@dataclass
class HarnessDelegation(Delegation):
    """`Delegation` over Pydantic AI Harness `SubAgents` instead of the library's capability."""

    def get_toolset(self) -> AgentToolset[AgentDeps] | None:
        """Harness's delegate tool, shaped as `task`, with this platform's accounting around it."""
        if self._delegating is None:
            # `SubAgents` always builds its toolset once it has an agent to offer.
            harness = cast(AbstractToolset[AgentDeps], self.wrapped.get_toolset())
            self._delegating = DelegatingToolset(
                wrapped=_TaskShaped(wrapped=harness), journal=self.journal
            )
        return self._delegating


def build_harness_delegation(
    *,
    runtime: SubagentRuntime,
    mode: DelegationMode,
    max_fanout: int,
    depth: int,
    delegate_without_asking: bool,
) -> HarnessDelegation:
    """The delegation capability for a run the runner put on the Harness engine.

    Args:
        runtime: The run's resolved delegation, holding exactly one delegate.
        mode: The configured mode, which the pilot only takes when it is `sync`.
        max_fanout: How many delegations may run at once.
        depth: How far inside the run's own agent these delegations are.
        delegate_without_asking: Whether the author lets the agent delegate unasked.
    """
    journal = DelegationJournal(
        runtime=runtime, mode=mode, max_fanout=max_fanout, depth=depth, allow_questions=False
    )
    journal.tasks = TaskManager()
    (delegate,) = runtime.subagents
    harness = SubAgents[AgentDeps](
        agents=[
            SubAgent(
                _PilotAgent(delegate, journal),
                name=delegate.name,
                description=delegate.description,
                read_only=True,
                can_ask_questions=False,
            )
        ],
        # The delegate counts its own requests against its own ceiling, which
        # `_PilotAgent` sets, as on the library engine.
        forward_usage=False,
        # A delegate that crashes is reported to the parent's model, as on the library engine.
        contain_errors=True,
        forward_deferred_calls=True,
        deferred_state_store=PausedStateStore(runtime.stash.harness_states),
        tool_name=TASK_TOOL,
        # Harness counts the run offering the tool as level one: 2 offers it here
        # and leaves the delegate nothing to delegate to.
        max_depth=2,
    )
    return HarnessDelegation(
        wrapped=harness, journal=journal, delegate_without_asking=delegate_without_asking
    )
