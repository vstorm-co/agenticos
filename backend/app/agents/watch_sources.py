"""Read-only source tools with evidence that a watch actually read its account."""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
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


@dataclass
class WatchReadReceipt:
    integration_cursor: dict[str, JsonValue] | None = None
    completed_calls: int = 0
    check: RoutineCheck | None = None
    failed_requests: set[str] = field(default_factory=set)
    failed_reports: set[str] = field(default_factory=set)
    answered_reports: set[tuple[str | None, str | None]] = field(default_factory=set)
    """Reports the platform took, each as its tool call id and its finding's key."""
    activation_at: datetime | None = None

    def lost_report(self, attempts: Iterable[tuple[str, Mapping[str, object]]]) -> bool:
        """Whether a finding the run tried to report was never taken.

        `attempts` are the run's reporting calls in order, as tool call id and
        arguments, including those refused before they reached the platform. The
        last attempt at each finding decides, so a retry that got through settles
        the failures before it, and one that failed is not hidden by an earlier
        success. An attempt that names no finding cannot be matched to its retry
        and counts as lost: the source is then read once more.
        """
        last = {_finding_key(args): call_id for call_id, args in attempts}
        return any((call_id, key) not in self.answered_reports for key, call_id in last.items())

    def lost_finding(self, attempts: Sequence[tuple[str, Mapping[str, object]]]) -> bool:
        """Whether to tell the watch's owner that a finding is missing.

        `lost_report`, except for an attempt that names no finding: it counts only
        when the platform took none, as the run has usually corrected it since.
        """
        named = [(call_id, args) for call_id, args in attempts if _finding_key(args) is not None]
        return self.lost_report(named if self.answered_reports else attempts)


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
            attempt = (ctx.tool_call_id, _finding_key(tool_args))
            self.receipt.answered_reports.discard(attempt)
            try:
                result = await self.wrapped.call_tool(name, tool_args, ctx, tool)
            except Exception:
                self.receipt.failed_reports.add(request)
                raise
            self.receipt.failed_reports.discard(request)
            if not _refused(result):
                self.receipt.answered_reports.add(attempt)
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


def _finding_key(args: Mapping[str, object]) -> str | None:
    """The stable source item id a report carries, or None when it names none."""
    finding = args.get("finding")
    key = finding.get("key") if isinstance(finding, dict) else None
    return key.strip() if isinstance(key, str) else None


def _refused(result: object) -> bool:
    """Whether the platform answered a report with its readable refusal, storing nothing."""
    return isinstance(result, dict) and isinstance(result.get("error"), dict)


def _reporter(tool: ToolDefinition) -> bool:
    return tool.name == REPORTING_TOOL and (tool.metadata or {}).get(PLATFORM_TOOL) is True
