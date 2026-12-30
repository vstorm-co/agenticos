"""The organization's tool rules, as one run holds its tool calls against them.

One :class:`OrganizationRules` serves a whole run - its agent, every delegate and a
voice call's text twin - so they all see the same rules. The rules that count are
those in force when a call executes, not those of the moment the run began: a call
reads them again once the last read is older than `FRESH_SECONDS`, and a run that
waited for a person reads them again before it does what the person allowed.

A read that fails keeps the rules read last. Letting calls through instead would turn
a slow database into a way around a rule, and refusing them would stop every agent.

A **standing consent** answers a rule in advance for one tool of one routine or one
workflow version. It is read together with the rules, so taking one back reaches a
run already going. It releases the rule's own question alone: what else asks about the
call - the agent, the connection, the routine's creator - is for the gate to weigh.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from time import monotonic

from pydantic_ai.tools import ToolDefinition

from app.agents.approval import ApprovalRequest
from app.agents.capabilities._registry import LOAD_CAPABILITY, READ_SKILL
from app.agents.mcp import RULE_TARGET
from app.agents.tool_rules import (
    JsonSchema,
    RuleInForce,
    RuleTarget,
    StandingConsent,
    ToolRuleDecision,
    ToolSource,
    applying,
    decision_of,
)

logger = logging.getLogger(__name__)

FRESH_SECONDS = 10.0
"""How old the rules may be when a call is held against them."""

AFTER_A_DECISION_SECONDS = 1.0
"""How old they may be once somebody has answered, which may have taken days."""

READ_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class Ruling:
    """What the rules say about one call.

    `consent` is set for an `ask` that every rule behind it was answered in advance.
    """

    decision: ToolRuleDecision
    consent: StandingConsent | None = None


@dataclass(frozen=True)
class RuleBook:
    """An organization's rules, and the standing consents of the work being done."""

    rules: Sequence[RuleInForce] = ()
    consents: Sequence[StandingConsent] = ()

    def ruling(
        self,
        target: RuleTarget,
        args: Mapping[str, object] | None,
        *,
        parameters: JsonSchema | None,
    ) -> Ruling | None:
        """What applies to one call, or `None` when no rule does. See `applying`."""
        applied = applying(self.rules, *target, args, parameters=parameters)
        decision = decision_of(applied)
        if decision is None:
            return None
        if decision == "deny":
            return Ruling("deny")
        consents = [self.consent_to(rule, target) for rule in applied]
        return Ruling("ask", consent=None if None in consents else consents[0])

    def consent_to(self, rule: RuleInForce, target: RuleTarget) -> StandingConsent | None:
        """The consent that lets this tool run under this rule."""
        return next(
            (
                consent
                for consent in self.consents
                if consent.rule_id == rule.rule_id
                and consent.tool == target.tool
                and consent.is_for(target.source.account)
            ),
            None,
        )


def rule_target(tool_def: ToolDefinition, tool_ids: Mapping[str, str]) -> RuleTarget | None:
    """The tool behind a definition, as a rule names it; `None` when no rule can name it.

    `tool_ids` gives a capability's tools their stable ids, by the names the model calls.
    """
    if tool_def.capability_id is not None:
        return RuleTarget(
            ToolSource("capability", capability_id=tool_def.capability_id),
            tool_ids.get(tool_def.name, tool_def.name),
        )
    stamped = (tool_def.metadata or {}).get(RULE_TARGET)
    if isinstance(stamped, RuleTarget):
        return stamped
    if tool_def.name == READ_SKILL:
        # Pydantic AI's own loader, which carries no capability id.
        return RuleTarget(ToolSource("capability", capability_id="skills"), LOAD_CAPABILITY)
    return None


class OrganizationRules:
    """The rules one run is under, read again as it goes.

    Args:
        book: The rules as the run was built. A run whose rules cannot be read is not
            built at all.
        read: Reads them again, on a session of its own.
        refused: Records a call a rule stopped with nobody asked.
    """

    def __init__(
        self,
        book: RuleBook,
        *,
        read: Callable[[], Awaitable[RuleBook]],
        refused: Callable[[ApprovalRequest], None],
    ) -> None:
        self.refused = refused
        self._book = book
        self._read = read
        self._read_at = monotonic()
        self._lock = asyncio.Lock()

    async def ruling(
        self,
        tool_def: ToolDefinition,
        tool_ids: Mapping[str, str],
        args: Mapping[str, object] | None,
        *,
        max_age: float = FRESH_SECONDS,
    ) -> Ruling | None:
        """What the rules say about a call now. `args` are its JSON values, if it has any."""
        target = rule_target(tool_def, tool_ids)
        if target is None:
            return None
        book = await self._current(max_age)
        return book.ruling(target, args, parameters=tool_def.parameters_json_schema)

    def covers(self, target: RuleTarget | None) -> bool:
        """Whether some rule is about this tool, for some arguments at least."""
        return target is not None and any(rule.covers(*target) for rule in self._book.rules)

    async def _current(self, max_age: float) -> RuleBook:
        if self._fresh(max_age):
            return self._book
        async with self._lock:
            if not self._fresh(max_age):
                began = monotonic()
                try:
                    async with asyncio.timeout(READ_TIMEOUT_SECONDS):
                        self._book = await self._read()
                except Exception:
                    logger.exception("Could not read the tool rules again; keeping the last ones")
                self._read_at = began
        return self._book

    def _fresh(self, max_age: float) -> bool:
        return monotonic() - self._read_at < max_age
