"""Capture trusted tool definitions before names leave the runtime."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Final
from uuid import UUID

from pydantic_ai.capabilities import AbstractCapability, WrapToolExecuteHandler
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import RunContext, ToolDefinition, ToolUIVisibility

from app.agents.approval import ApprovalMode
from app.agents.capabilities import REGISTRY, load_builtins
from app.agents.capabilities import get as capability_def
from app.agents.capabilities._registry import FRAMEWORK_TOOL_NAMES
from app.agents.deps import AgentDeps
from app.agents.mcp import NEEDS_APPROVAL, PLATFORM_TOOL, tool_origin
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.exceptions import AuthorizationError
from app.core.tool_identity import GENERIC_TOOL, ToolIdentity


def spec_visibilities(spec: AgentSpec) -> dict[str, ToolUIVisibility]:
    """Each enabled tool the spec hides, by the name its model calls it."""
    return binding_visibilities(spec.capabilities)


def binding_visibilities(bindings: Iterable[CapabilityBindingSpec]) -> dict[str, ToolUIVisibility]:
    """Each enabled tool these bindings hide, by the name its model calls it."""
    hidden: dict[str, ToolUIVisibility] = {}
    for binding in bindings:
        if not binding.enabled:
            continue
        for tool in capability_def(binding.id).effective_tools(binding.tool_overrides):
            override = binding.tool_overrides.get(tool.id)
            if override is not None and override.ui_visibility in ("redacted", "private"):
                hidden[tool.name] = override.ui_visibility
    return hidden


ASK_ALL_NEEDS_CONFIGURATION: Final = "ASK_ALL_NEEDS_CONFIGURATION"
"""The `code` of the refusal :func:`ask_all_refused` raises."""

ASK_ALL_OWNER_LOST_ACCESS: Final = (
    "Still waiting: the person who turned on asking about every tool may no longer "
    "view this agent's configuration, so the decided calls cannot continue."
)
"""What a parked run's `error` holds once its continuation was refused that way."""


def hides_tools(bindings: Iterable[CapabilityBindingSpec]) -> bool:
    """Whether these bindings make any enabled tool private to the people using the agent.

    A published version may still name a capability this deployment no longer has;
    it hides nothing, and the run refuses to build without it.
    """
    load_builtins()
    known = [binding for binding in bindings if binding.id in REGISTRY]
    return "private" in binding_visibilities(known).values()


def ask_all_refused(agent_id: UUID | None) -> AuthorizationError:
    """Refuse to ask about every tool for a person the agent hides calls from.

    Every call on such a conversation waits on a card that names it, so asking
    about every tool would show its hidden calls to everyone reading it. Only
    somebody who already sees them whole may.
    """
    return AuthorizationError(
        message=(
            "Only somebody who may view this agent's configuration can ask about every "
            "tool, because the agent hides some of its tool calls."
        ),
        details={
            "code": ASK_ALL_NEEDS_CONFIGURATION,
            "approval_mode": ApprovalMode.ASK_ALL.value,
            "agent_id": agent_id,
        },
    )


@dataclass
class CaptureToolIdentity(AbstractCapability[AgentDeps]):
    """Persist registry ids only for platform-owned tool definitions.

    MCP metadata is stamped by our adapter, outside the server's annotations.
    It takes precedence over names, including names matching a built-in tool.
    """

    registered: dict[str, str]
    visibilities: dict[str, ToolUIVisibility] = field(default_factory=dict)
    """Model-facing tool name -> the visibility its binding sets."""
    asked_every_call: Callable[[ToolDefinition], bool] | None = None
    """Whether every call to a tool is put on an approval card, for a run that asks
    about every tool; `None` where a call may run without one."""
    may_see_hidden: bool = True
    """Whether the person the run asks may see the agent's hidden calls whole. A run
    that asks about every tool for somebody who may not is refused at the first
    private tool it would put on a card, before any model call."""

    @classmethod
    def for_spec(
        cls,
        spec: AgentSpec,
        *,
        asked_every_call: Callable[[ToolDefinition], bool] | None = None,
        may_see_hidden: bool = True,
    ) -> CaptureToolIdentity:
        return cls(
            registered={
                tool.name: tool.id
                for binding in spec.capabilities
                if binding.enabled
                for tool in capability_def(binding.id).effective_tools(binding.tool_overrides)
                if tool.name not in FRAMEWORK_TOOL_NAMES
            },
            visibilities=spec_visibilities(spec),
            asked_every_call=asked_every_call,
            may_see_hidden=may_see_hidden,
        )

    def identity(self, tool: ToolDefinition) -> ToolIdentity:
        return replace(self._kind(tool), ui_visibility=self.visibility(tool))

    def visibility(self, tool: ToolDefinition) -> ToolUIVisibility | None:
        """What people see of this tool's calls; `None` is public.

        An output or external tool is always public, and a private tool the model
        cannot run without an approval is shown redacted, as Pydantic AI's own
        adapters do: the person asked to decide has to see the call. A call the
        approval gate parks is redacted when it parks, not here.
        """
        if tool.kind in ("output", "external"):
            return None
        visibility = self.visibilities.get(tool.name, tool.ui_visibility)
        if visibility == "private" and (tool.kind == "unapproved" or self._asked_about(tool)):
            return "redacted"
        return None if visibility == "public" else visibility

    def _asked_about(self, tool: ToolDefinition) -> bool:
        return self.asked_every_call is not None and self.asked_every_call(tool)

    def _shown_by_asking(self, tool: ToolDefinition) -> bool:
        """Whether only asking about every tool would show this private tool's calls."""
        return (
            tool.kind not in ("output", "external", "unapproved")
            and self.visibilities.get(tool.name, tool.ui_visibility) == "private"
            and self._asked_about(tool)
        )

    def _kind(self, tool: ToolDefinition) -> ToolIdentity:
        if (tool.metadata or {}).get(PLATFORM_TOOL) is True:
            return ToolIdentity(presentation_kind="platform")
        if tool_origin(tool) is not None or NEEDS_APPROVAL in (tool.metadata or {}):
            return GENERIC_TOOL
        if tool.capability_id is not None:
            stable = self.registered.get(tool.name)
            return ToolIdentity(stable, "draft" if stable == "write_draft" else None)
        if tool.name in FRAMEWORK_TOOL_NAMES or tool.tool_kind is not None:
            return ToolIdentity()
        return GENERIC_TOOL

    async def prepare_tools(
        self, ctx: RunContext[AgentDeps], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        if not self.may_see_hidden and any(self._shown_by_asking(tool) for tool in tool_defs):
            raise ask_all_refused(ctx.deps.agent_id)
        ctx.deps.tool_definitions.update({tool.name: self.identity(tool) for tool in tool_defs})
        return tool_defs

    async def wrap_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        ctx.deps.tool_identities[call.tool_call_id] = self.identity(tool_def)
        return await handler(args)
