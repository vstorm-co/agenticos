"""Read-only source tools with evidence that a watch actually read its account."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import JsonValue, TypeAdapter
from pydantic_ai import RunContext
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import WrapperToolset
from pydantic_ai.toolsets.abstract import ToolsetTool

from app.agents.mcp import NEEDS_APPROVAL, PLATFORM_TOOL, needs_approval
from app.agents.routine_authority import RoutineCheck
from app.core.exceptions import AuthorizationError, BadRequestError

REPORTING_TOOL = "agenticos_publish_inbox_finding"

type ReportedItem = tuple[str, str] | None
"""The source item and revision a report is about; None when its arguments do not say."""


@dataclass
class WatchReadReceipt:
    integration_cursor: dict[str, JsonValue] | None = None
    completed_calls: int = 0
    check: RoutineCheck | None = None
    failed_requests: set[str] = field(default_factory=set)
    failed_reports: set[str] = field(default_factory=set)
    answered_reports: set[ReportedItem] = field(default_factory=set)
    activation_at: datetime | None = None

    def lost(self, reported: set[ReportedItem]) -> bool:
        """Whether something reported was never answered, not even when tried again.

        A report that does not say what it is about counts only when none was answered:
        the model has usually corrected it since.
        """
        unanswered = reported - self.answered_reports
        return bool(unanswered - {None} if self.answered_reports else unanswered)


_ARGUMENTS = TypeAdapter(dict[str, JsonValue])


@dataclass
class WatchSourceTools[DepsT](WrapperToolset[DepsT]):
    receipt: WatchReadReceipt

    async def get_tools(self, ctx: RunContext[DepsT]) -> dict[str, ToolsetTool[DepsT]]:
        tools = await self.wrapped.get_tools(ctx)
        readable = {
            name: tool
            for name, tool in tools.items()
            if _reporter(tool.tool_def)
            or (
                not needs_approval(tool.tool_def, "writes")
                # A read its binding asks before is left out: a watch checks with
                # nobody there to answer (#2884).
                and (tool.tool_def.metadata or {}).get(NEEDS_APPROVAL) is not True
            )
        }
        if not readable:
            raise BadRequestError(message="The watched source has no available read-only tools.")
        return readable

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, object],
        ctx: RunContext[DepsT],
        tool: ToolsetTool[DepsT],
    ) -> object:
        if _reporter(tool.tool_def):
            if self.receipt.completed_calls == 0 or self.receipt.failed_requests:
                raise BadRequestError(
                    message="Read the watched source successfully before reporting a finding."
                )
            request = hashlib.sha256(
                json.dumps(_ARGUMENTS.validate_python(tool_args), sort_keys=True).encode()
            ).hexdigest()
            try:
                result = await self.wrapped.call_tool(name, tool_args, ctx, tool)
            except Exception:
                self.receipt.failed_reports.add(request)
                raise
            self.receipt.failed_reports.discard(request)
            if not _refused(result):
                self.receipt.answered_reports.add(reported_item(tool_args))
            return result
        if needs_approval(tool.tool_def, "writes"):
            raise AuthorizationError(message="A watch cannot mutate its source.")
        arguments = _ARGUMENTS.validate_python(tool_args)
        request = hashlib.sha256(
            (name + json.dumps(arguments, sort_keys=True)).encode()
        ).hexdigest()
        try:
            result = await self.wrapped.call_tool(name, tool_args, ctx, tool)
        except Exception:
            self.receipt.failed_requests.add(request)
            raise
        self.receipt.failed_requests.discard(request)
        self.receipt.completed_calls += 1
        return result


def reported_item(arguments: dict[str, object]) -> ReportedItem:
    finding = arguments.get("finding")
    if not isinstance(finding, dict):
        return None
    key, revision = finding.get("key"), finding.get("revision")
    if not isinstance(key, str) or not isinstance(revision, str):
        return None
    return key.strip(), revision.strip()


def _refused(result: object) -> bool:
    """Whether the platform answered a report with its readable refusal, storing nothing."""
    return isinstance(result, dict) and isinstance(result.get("error"), dict)


def _reporter(tool: ToolDefinition) -> bool:
    return tool.name == REPORTING_TOOL and (tool.metadata or {}).get(PLATFORM_TOOL) is True
