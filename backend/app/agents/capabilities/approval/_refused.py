"""A call refused before anybody was asked, as the approvals history keeps it."""

from collections.abc import Mapping
from typing import Any

from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from app.agents.approval import ApprovalRequest
from app.agents.deps import AgentDeps
from app.agents.mcp import ACCOUNT, PLATFORM_TOOL


def kept_private(deps: AgentDeps, tool_call_id: str) -> bool:
    """Whether the people using the agent see nothing of the call.

    Such a refusal is left out of the approvals history: anyone who decides
    approvals reads it, and only whoever may view the agent's configuration may see
    a private call. Nobody was asked about it, so no card ever named it either.
    """
    identity = deps.tool_identities.get(tool_call_id)
    return identity is not None and identity.ui_visibility == "private"


def refused_call(
    call: ToolCallPart,
    tool_def: ToolDefinition,
    args: dict[str, Any],
    tool_ids: Mapping[str, str],
) -> ApprovalRequest:
    """A call nobody was asked about, as the approvals history records its refusal."""
    owned = tool_def.capability_id is not None
    metadata = tool_def.metadata or {}
    return ApprovalRequest(
        capability_id=tool_def.capability_id,
        tool_name=tool_def.name,
        tool_call_id=call.tool_call_id,
        tool_args=args,
        account=None if owned else metadata.get(ACCOUNT),
        capability_tool_id=tool_ids.get(tool_def.name) if owned else None,
        platform_call=not owned and metadata.get(PLATFORM_TOOL) is True,
    )
