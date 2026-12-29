"""Holding a gated tool call until a human says yes.

The gate wraps *tool execution* rather than living inside a tool, for the same
reason the budget guard wraps model requests: enforcement that a tool has to
remember to call is enforcement that a new tool will forget. Wrapping means a
tool the spec gates is held whether or not its author thought about approval.
Which tools those are is the spec's decision, read by `_policy`: a capability
marked side-effecting is not gated for being so.

The rules the rest of the design follows from:

*The approved arguments are what runs.* A decision is granted against the
arguments a person read. On the replay the gate executes those, not whatever the
model proposes the second time round, so the model cannot change its mind
between asking and acting.

*No channel means no.* An agent running somewhere nobody can be asked - a
schedule, a webhook - refuses the call and says so. Proceeding unattended is the
exact failure the approval queue exists to prevent.

*A refusal is an answer, not a crash.* Both a rejection and a missing channel
come back to the model as tool output, so it can tell the user what did not
happen instead of the run dying with a stack trace.

*The organization's rules come first.* A call one refuses stops here, before the
agent's own policy and before any consent, and again after a person said yes, on the
arguments that would run. A call one asks about waits for a person whatever was
allowed in advance, unless a standing consent answers that rule for this work.

*Only the queue releases a call.* A call runs on a decision the run's approval
channel recorded, never on `ctx.tool_call_approved`, which a resume sets for a
rejected call too. A capability that approves deferred calls during the run
records its decision in the channel first, as the voice call's bridge does; a
call one approved any other way stops the run with
`ApprovedOutsideTheQueueError`, because that is a composition fault rather than
an answer the model could act on.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

from pydantic import ValidationError
from pydantic_ai import AgentRunResult, ApprovalRequired, ModelRetry, RunContext
from pydantic_ai.capabilities import (
    AbstractCapability,
    CombinedCapability,
    WrapperCapability,
    WrapRunHandler,
    WrapToolExecuteHandler,
)
from pydantic_ai.exceptions import ToolFailed
from pydantic_ai.messages import (
    CapabilityLoadDeltaPart,
    LoadCapabilityReturnPart,
    ModelRequest,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.tools import ToolDefinition
from pydantic_core import PydanticSerializationError, to_jsonable_python

from app.agents.approval import (
    ApprovalPending,
    ApprovalRejected,
    ApprovalRequest,
    PlanSteps,
    approved_by_a_person,
    needs_a_person,
    refusal,
    rule_asks_now,
    rule_refusal,
)
from app.agents.audience import acting_decider
from app.agents.capabilities._registry import (
    FRAMEWORK_TOOL_NAMES,
    LOAD_CAPABILITY,
    READ_SKILL,
    AlwaysAsksWhen,
    BoundDescriber,
)
from app.agents.capabilities.approval._refused import kept_private, refused_call
from app.agents.code_checkpoint import CodeApprovalPause
from app.agents.deps import AgentDeps
from app.agents.durable_code import active_code, script_cannot_wait
from app.agents.mcp import (
    ACCOUNT,
    ALWAYS_ASKS,
    CONDITIONAL_EXECUTION,
    NEEDS_APPROVAL,
    PLATFORM_TOOL,
)
from app.agents.organization_rules import (
    AFTER_A_DECISION_SECONDS,
    FRESH_SECONDS,
    OrganizationRules,
    Ruling,
    rule_target,
)
from app.agents.platform_describers import platform_describer
from app.agents.routine_actions import RoutineToolDecision, RoutineToolPolicy
from app.agents.tool_rules import RuleTarget, ToolSource
from app.core.exceptions import AuthorizationError

logger = logging.getLogger(__name__)

# How long a describer may take before the call is parked without its context.
# Its queries are a few primary-key reads; a database slow enough to miss this is
# one the approval must not wait on.
DESCRIBE_TIMEOUT_SECONDS = 5.0

_OPEN_A_SKILL = RuleTarget(ToolSource("capability", capability_id="skills"), LOAD_CAPABILITY)


@dataclass
class ApprovalGate(AbstractCapability[AgentDeps]):
    """Stops a tool that needs a human from running before one has answered.

    Gating is per *tool*. A capability is the unit you switch on - "this agent
    may work with files" - but it is not the unit you approve: writing a file
    and reading one are two decisions, and a queue that asks about both is a
    queue people learn to click through. Which names land here is resolved once
    from the spec, in :func:`app.agents.capabilities.approval.tool_needs_approval`.

    Tools that no capability owns - an MCP server's - are not gated by name,
    even if one happens to share a name with a gated tool. Their approval is a
    property of the binding: `ApprovalMarked` marks each one from the binding's
    policy and the server's read-only hint, and the mark is what is read here.

    `gate_every_tool` is the one thing that overrides both of those, and it comes
    from a person rather than from a spec: `ApprovalMode.ASK_ALL` on a chat
    session asks about everything the agent can reach, MCP tools included (#925).
    It only ever tightens - a tool the spec gated stays gated - so it needs no
    permission and no ceiling, and it is the honest answer to "I do not trust this
    agent yet". Guessing is not the risk in that direction: being asked about a
    read is a nuisance, where not being asked about a write is the failure the
    queue exists for.
    """

    routine_policy: RoutineToolPolicy | None = None
    required_tool_names: frozenset[str] = frozenset()
    gate_every_tool: bool = False
    # Tools that are themselves a question to the person there - `connect_account`
    # acts on nothing and only waits for them. Gated, even under `ASK_ALL`, they
    # would ask them to approve being asked, and a parked call resumes where
    # nobody can be asked. Named by the factory for the tools it attached, never
    # read off tool metadata, which an MCP server writes.
    asking_tool_names: frozenset[str] = frozenset()
    # Tools whose every call waits for a person's answer to it, from
    # `always_asking_tools`: nothing decided in advance may stand in for one.
    always_asking_tool_names: frozenset[str] = frozenset()
    # Tools that decide per call whether it always asks, from `always_asking_checks`.
    always_asking_checks: Mapping[str, AlwaysAsksWhen] = field(default_factory=dict)
    # Effective tool name to the capability's describer for it, resolved from the
    # spec by `approval_describers` - a renamed tool keeps its describer.
    describers: Mapping[str, BoundDescriber] = field(default_factory=dict)
    # Effective tool name to the stable id its capability declares it under, from
    # `approval_tool_ids`, so the request names the tool the way a surface words it.
    tool_ids: Mapping[str, str] = field(default_factory=dict)
    # Asked per call whether a tool the spec left ungated needs a person now, for a
    # voice call that re-reads the published version it answers for while it lasts.
    escalated: Callable[[ToolCallPart, ToolDefinition], Awaitable[bool]] | None = None
    # The organization's rules about single tools, shared by every agent of the run.
    rules: OrganizationRules | None = None

    async def wrap_run(
        self, ctx: RunContext[AgentDeps], *, handler: WrapRunHandler
    ) -> AgentRunResult[object]:
        """A remembered load cannot replace a fresh approval of skill instructions.

        Gated loads deliberately require approval each turn. Ungated loads retain
        progressive disclosure; the current registry still limits what is available.
        """
        if (
            self.gate_every_tool
            or bool({LOAD_CAPABILITY, READ_SKILL} & self.required_tool_names)
            or (self.rules is not None and self.rules.covers(_OPEN_A_SKILL))
        ):
            kept = []
            for message in ctx.messages:
                if isinstance(message, ModelRequest):
                    parts = [
                        ToolReturnPart(
                            tool_name=part.tool_name,
                            tool_call_id=part.tool_call_id,
                            content="This capability was loaded in an earlier turn. Load it again for fresh approval.",
                            timestamp=part.timestamp,
                        )
                        if isinstance(part, LoadCapabilityReturnPart)
                        else part
                        for part in message.parts
                        if not isinstance(part, CapabilityLoadDeltaPart)
                    ]
                    if parts:
                        kept.append(replace(message, parts=parts))
                else:
                    kept.append(message)
            ctx.messages[:] = kept
        return await handler()

    @staticmethod
    async def _describe(
        ctx: RunContext[AgentDeps],
        tool_def: ToolDefinition,
        describe: BoundDescriber,
        args: dict[str, Any],
    ) -> dict[str, str] | None:
        """The call's ids as names for the person deciding, or `None`.

        Never raises: a description is a courtesy on the card, and a failure here
        must not stop the call from being asked about - a call nobody can be asked
        about is refused, which would make a broken lookup a broken tool.
        """
        try:
            async with asyncio.timeout(DESCRIBE_TIMEOUT_SECONDS):
                described = await describe(ctx.deps, args)
        except Exception:
            logger.warning(
                "Could not describe %s for approval on run %s; parking it without context",
                tool_def.name,
                ctx.deps.run_id,
                exc_info=True,
            )
            return None
        return described or None

    async def _always_asks(
        self, ctx: RunContext[AgentDeps], tool_def: ToolDefinition, args: dict[str, Any]
    ) -> bool:
        """Whether only a person's answer to this call may let it run.

        A check that fails or answers late is a yes: what it guards is a call
        that must not run on consent given in advance.
        """
        if tool_def.capability_id is None:
            from app.agents.platform_approval import always_asks

            metadata = tool_def.metadata or {}
            if metadata.get(ALWAYS_ASKS) is True:
                return True
            condition = metadata.get(CONDITIONAL_EXECUTION)
            if metadata.get(PLATFORM_TOOL) is not True or not isinstance(condition, str):
                return False
            check = partial(always_asks, condition)
        else:
            if tool_def.name in self.always_asking_tool_names:
                return True
            check = self.always_asking_checks.get(tool_def.name)
        if check is None:
            return False
        try:
            async with asyncio.timeout(DESCRIBE_TIMEOUT_SECONDS):
                return await check(ctx.deps, args)
        except Exception:
            logger.warning(
                "Could not decide whether %s on run %s always asks; asking",
                tool_def.name,
                ctx.deps.run_id,
                exc_info=True,
            )
            return True

    def gates(self, tool_def: ToolDefinition) -> bool:
        """Whether a call to this tool waits for a person's decision."""
        # A capability id is what tells this deployment's tool from an MCP
        # server's, whose approval is a different question - except for the
        # framework's own, which carries no capability id and is still ours to
        # gate: `load_capability` is how a skill is opened, so a spec that asked
        # for approval before a skill is loaded has nowhere else to put it
        # (#1704 review).
        # An MCP server's tool carries its binding's verdict, set by
        # `ApprovalMarked` from the binding's policy and the server's read-only
        # hint (#2060) - only for a tool no capability owns, so a capability's
        # tool cannot be released by metadata.
        return tool_def.name not in self.asking_tool_names and (
            self.gate_every_tool or self._spec_gates(tool_def)
        )

    def _spec_gates(self, tool_def: ToolDefinition) -> bool:
        """Whether the agent's own tool policy gates this tool, whatever a session asks."""
        capability_id = tool_def.capability_id
        marked = capability_id is None and (tool_def.metadata or {}).get(NEEDS_APPROVAL) is True
        return marked or (
            tool_def.name in self.required_tool_names
            and (capability_id is not None or tool_def.name in FRAMEWORK_TOOL_NAMES)
        )

    async def ruling(
        self, tool_def: ToolDefinition, args: dict[str, Any], *, max_age: float = FRESH_SECONDS
    ) -> Ruling | None:
        """What the organization's rules say about this call, or `None` when none applies."""
        if self.rules is None:
            return None
        try:
            asked = to_jsonable_python(args)
        except PydanticSerializationError, UnicodeDecodeError:
            asked = None
        return await self.rules.ruling(tool_def, self.tool_ids, asked, max_age=max_age)

    def ruled(self, tool_def: ToolDefinition) -> bool:
        """Whether an organization's rule is about this tool, for some arguments at least."""
        return self.rules is not None and self.rules.covers(rule_target(tool_def, self.tool_ids))

    def _refused_by_rule(
        self,
        rules: OrganizationRules,
        ctx: RunContext[AgentDeps],
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> str:
        """Record the refusal in the approvals history and answer the model."""
        logger.info(
            "The organization's rules refused %s (call %s) on run %s",
            tool_def.name,
            call.tool_call_id,
            ctx.deps.run_id,
        )
        self._record_stopped(rules, ctx, call, tool_def, args, asks=False)
        if active_code.get() == call.tool_call_id:
            raise RuntimeError("The organization's rules do not allow this tool call")
        return rule_refusal(tool_def.name)

    def _record_stopped(
        self,
        rules: OrganizationRules,
        ctx: RunContext[AgentDeps],
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        *,
        asks: bool,
    ) -> None:
        """Keep a call that a rule stopped with nobody asked; `asks` when it began to ask.

        Recorded on the run rather than through the channel the agent was given: a
        background delegate and a live card have none that keeps a record.
        """
        if not kept_private(ctx.deps, call.tool_call_id):
            try:
                asked = to_jsonable_python(args)
            except PydanticSerializationError, UnicodeDecodeError:
                asked = {}
            stopped = refused_call(call, tool_def, asked, self.tool_ids)
            rules.refused(replace(stopped, required_by_org=asks))

    async def _unasked(
        self,
        ctx: RunContext[AgentDeps],
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        """Run a call nobody is asked about; a platform call an approved plan lists
        next still takes its place in the plan, and settles it (#3959 review)."""
        channel = ctx.deps.request_approval
        if (
            not isinstance(channel, PlanSteps)
            or tool_def.capability_id is not None
            or (tool_def.metadata or {}).get(PLATFORM_TOOL) is not True
        ):
            return await handler(args)
        try:
            asked = to_jsonable_python(args)
        except PydanticSerializationError, UnicodeDecodeError:
            return await handler(args)
        settle = await channel.ran_unasked(
            ApprovalRequest(
                capability_id=None,
                tool_name=tool_def.name,
                tool_call_id=call.tool_call_id,
                tool_args=asked,
                platform_call=True,
            )
        )
        if settle is None:
            return await handler(args)
        try:
            result = await handler(args)
        except BaseException:
            settle(None)
            raise
        settle(result)
        return result

    async def wrap_tool_execute(
        self,
        ctx: RunContext[AgentDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: WrapToolExecuteHandler,
    ) -> Any:
        """Ask before executing, and execute only what was asked about."""
        rules = self.rules
        ruling = await self.ruling(tool_def, args)
        if rules is not None and ruling is not None and ruling.decision == "deny":
            return self._refused_by_rule(rules, ctx, call, tool_def, args)
        capability_id = tool_def.capability_id
        # A call the judge could not see whole needs a person who sees it now, so no
        # remembered consent may answer for one.
        always_asks = await self._always_asks(ctx, tool_def, args) or needs_a_person(
            call.tool_call_id
        )
        continuation = active_code.get() == call.tool_call_id and (
            ctx.deps.code_continuations.requires_approval(call.tool_call_id)
        )
        gated = (
            always_asks
            or self.gates(tool_def)
            or continuation
            or (self.escalated is not None and await self.escalated(call, tool_def))
        )
        try:
            routine = (
                RoutineToolDecision()
                if self.routine_policy is None
                else await self.routine_policy(tool_def)
            )
        except AuthorizationError as error:
            if active_code.get() == call.tool_call_id:
                raise RuntimeError("The tool call is not authorized") from error
            return refusal(tool_def.name, error.message)
        if tool_def.name in self.asking_tool_names:
            return await handler(args)
        if not gated and not routine.required and ruling is None:
            return await self._unasked(ctx, call, tool_def, args, handler)
        required_by_org = ruling is not None and ruling.consent is None
        # A routine exception never weakens an explicit spec/connection gate, nor a rule.
        consented_by = None if gated or required_by_org else routine.consented_by
        # A consent to a rule answers that rule. It does for the routine what its creator's
        # "Run freely" would, so only a gate of the agent's or a chosen "Ask first" still asks.
        rule_consent = None if ruling is None or gated or routine.asks_by_choice else ruling.consent
        ask = ctx.deps.request_approval
        if ask is None:
            logger.warning(
                "Tool %s needs approval but run %s has no approval channel",
                tool_def.name,
                ctx.deps.run_id,
            )
            if active_code.get() == call.tool_call_id:
                raise RuntimeError("This surface cannot ask anyone to approve the tool call")
            return refusal(tool_def.name, "this surface cannot ask anyone to approve it")

        if required_by_org and script_cannot_wait():
            # Asked, the call would be recorded as waiting with no run left to resume it.
            raise RuntimeError(
                "This tool call needs a person's approval, which a running script cannot wait "
                "for. Call the tool outside the script"
            )

        # As JSON, which is how the queue stores them and a person reads them: a tool
        # taking a `UUID` - every table write - otherwise failed to be
        # asked about at all.
        try:
            asked = to_jsonable_python(args)
        except (PydanticSerializationError, UnicodeDecodeError) as error:
            logger.warning(
                "Tool %s in run %s has arguments that cannot be frozen for approval (%s)",
                tool_def.name,
                ctx.deps.run_id,
                type(error).__name__,
            )
            if active_code.get() == call.tool_call_id:
                raise RuntimeError(
                    "The tool call's arguments cannot be shown to a person for approval"
                ) from error
            return refusal(tool_def.name, "its arguments cannot be shown to a person for approval")
        # Only a capability's own tool is named or described, so an MCP tool sharing
        # a name with one under `ASK_ALL` is never handed a describer written for
        # another tool. The platform's own tools are described only when the platform
        # binding marked them so - a connection may be named after the platform too.
        owned = capability_id is not None
        if owned:
            describer = self.describers.get(tool_def.name)
        elif (tool_def.metadata or {}).get(PLATFORM_TOOL) is True:
            describer = platform_describer(tool_def.name)
        else:
            describer = None
        decision = await ask(
            ApprovalRequest(
                capability_id=capability_id,
                routine_consented_by=consented_by,
                always_asks=always_asks,
                required_by_org=required_by_org,
                rule_consent=rule_consent,
                gated_by_spec_alone=(
                    not (
                        always_asks
                        or continuation
                        or self.gate_every_tool
                        or routine.required
                        or required_by_org
                    )
                    and self._spec_gates(tool_def)
                ),
                tool_name=tool_def.name,
                tool_call_id=call.tool_call_id,
                tool_args=asked,
                # Only an MCP tool's, for the reason `marked` is: no capability
                # tool can be given an account by metadata.
                account=(tool_def.metadata or {}).get(ACCOUNT) if capability_id is None else None,
                capability_tool_id=self.tool_ids.get(tool_def.name) if owned else None,
                platform_call=not owned and (tool_def.metadata or {}).get(PLATFORM_TOOL) is True,
                approved_in_run=_deferred_call_approvers(ctx) if ctx.tool_call_approved else None,
                # Handed over unawaited: the channel runs it only for a call it is
                # about to record, never for one a resumed run already decided.
                describe=(
                    None
                    if describer is None
                    else partial(self._describe, ctx, tool_def, describer, args)
                ),
            )
        )
        if isinstance(decision, ApprovalPending) or decision.on_card:
            _named_on_a_card(ctx.deps, call.tool_call_id)
        if isinstance(decision, ApprovalPending):
            # Ends the run with the parked call recorded against it, rather than
            # holding a coroutine open for however long a person takes.
            if active_code.get() == call.tool_call_id:
                raise CodeApprovalPause()
            raise ApprovalRequired()
        if isinstance(decision, ApprovalRejected):
            if active_code.get() == call.tool_call_id:
                reason = "The tool call was not approved"
                raise RuntimeError(f"{reason}: {decision.note}" if decision.note else reason)
            return refusal(tool_def.name, decision.note or "a reviewer rejected it")
        if rules is not None:
            # The rules may have changed while somebody was deciding, and they are held
            # against what would run now.
            ruling = await self.ruling(
                tool_def, decision.tool_args, max_age=AFTER_A_DECISION_SECONDS
            )
            if ruling is not None and ruling.decision == "deny":
                decision.call_off()
                return self._refused_by_rule(rules, ctx, call, tool_def, decision.tool_args)
            asks = ruling is not None and ruling.consent is None
            if asks and not (required_by_org or decision.by_person):
                # Granted in advance, before the organization asked for a person's answer.
                decision.call_off()
                self._record_stopped(rules, ctx, call, tool_def, decision.tool_args, asks=True)
                if active_code.get() == call.tool_call_id:
                    raise RuntimeError(
                        "The organization's rules now need a person's approval for this tool "
                        "call. Call it again to ask for it"
                    )
                return rule_asks_now(tool_def.name)
        # The arguments approved are what runs. When they are this call's own, run
        # them as the tool validated them, so an id is a `UUID` again and not its text.
        # Any others are JSON from the row, so they are validated as a model call would
        # be before they run: raw JSON never reaches a tool.
        approved = decision.tool_args
        if approved != asked:
            stale = "the approved arguments are no longer valid; call it again"
            manager = ctx.tool_manager
            validated = None
            if manager is not None:
                try:
                    validated = await manager.validate_tool_call(
                        replace(call, args=approved),
                        approved=ctx.tool_call_approved,
                        metadata=ctx.tool_call_metadata,
                        wrap_validation_errors=False,
                    )
                except ValidationError, ModelRetry, ToolFailed:
                    validated = None
            if (
                validated is None
                or validated.deferral is not None
                or validated.validated_args is None
            ):
                if decision.on_result is not None:
                    decision.on_result(None)
                if active_code.get() == call.tool_call_id:
                    raise RuntimeError("The approved arguments are no longer valid")
                return refusal(tool_def.name, stale)
            args = validated.validated_args
        # Only an agent run acts as the person who approved, and only for this call.
        decider = decision.decided_by if ctx.deps.acts_as_agent else None
        answered = (
            approved_by_a_person(call.tool_call_id, args) if decision.by_person else nullcontext()
        )
        with acting_decider(call.tool_call_id, decider), answered:
            if decision.on_result is None:
                return await handler(args)
            try:
                result = await handler(args)
            except BaseException:
                decision.on_result(None)
                raise
            decision.on_result(result)
            return result


def _deferred_call_approvers(ctx: RunContext[AgentDeps]) -> tuple[str, ...]:
    """The run's capabilities that can approve a deferred call, by class name, to name in a refusal.

    Empty when the run carries no capability tree, as inside a durable activity.
    """
    generic = {
        AbstractCapability.handle_deferred_tool_calls,
        CombinedCapability.handle_deferred_tool_calls,
        WrapperCapability.handle_deferred_tool_calls,
    }
    found: list[str] = []
    if ctx.root_capability is not None:
        ctx.root_capability.apply(
            lambda capability: (
                found.append(type(capability).__name__)
                if type(capability).handle_deferred_tool_calls not in generic
                else None
            )
        )
    return tuple(dict.fromkeys(found))


def _named_on_a_card(deps: AgentDeps, tool_call_id: str) -> None:
    """Show a private call redacted once its approval card names it to the person asked.

    Only a call that parks, or that a person decided on its card, was named: one a
    remembered approval, an approved plan or a check that did not ask let through
    stays private.
    """
    identity = deps.tool_identities.get(tool_call_id)
    if identity is not None and identity.ui_visibility == "private":
        deps.tool_identities[tool_call_id] = replace(identity, ui_visibility="redacted")
