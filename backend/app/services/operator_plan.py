"""Reading an operator plan, and which of its steps a call is (#3904).

A person approves a plan once; the approval stands in for their click on each
covered step, in the same run, called with exactly the arguments the plan showed.
Matching is on the tool and the whole argument object: a step whose target or
any argument differs is not the step that was approved, so it asks again.
"""

import json
from collections.abc import Mapping
from typing import Any, NamedTuple
from uuid import UUID

from pydantic import JsonValue, ValidationError

from app.core.platform_tool_policy import ALWAYS_ASKS, DEFAULT_APPROVAL_FREE, plan_may_cover
from app.schemas.operator_plan import OperatorPlan, OperatorPlanRead, PlanStep, PlanStepRead

PLAN_TOOL = "propose_plan"
PLAN_ARGUMENT = "plan"
"""The one argument `propose_plan` takes, holding the plan itself."""


class PlanGrant(NamedTuple):
    """A call granted by its person's approved plan."""

    person: UUID
    plan_approval_id: UUID


def _covers(step: PlanStep) -> bool:
    return (
        step.tool is not None
        and step.arguments is not None
        and not step.awaits
        and step.tool in ALWAYS_ASKS | DEFAULT_APPROVAL_FREE
        and plan_may_cover(step.tool, step.arguments)
    )


def read_plan(plan: OperatorPlan) -> OperatorPlanRead:
    """The plan as the person sees it: numbered, each step marked covered or asking again."""
    return OperatorPlanRead(
        title=plan.title,
        weekly_cost_usd=plan.weekly_cost_usd,
        steps=[
            PlanStepRead(**step.model_dump(), number=number, covered=_covers(step))
            for number, step in enumerate(plan.steps, start=1)
        ],
    )


UNFINISHED_OUTCOMES = frozenset({"partial", "refused"})
"""What an import answers when some or all of its rows were not written."""


def step_failed(result: object | None) -> bool:
    """Whether a plan step's call did not do what the plan said (#3959 review).

    `None` is a call that raised. A platform refusal is an `error` envelope, an
    import that wrote only some of its rows, or none, says so in `outcome`, and a
    write that goes record by record - a batch, completing a sprint - lists each
    record it left as it was in `failed`, still answering 200.
    """
    if result is None:
        return True
    if not isinstance(result, Mapping):
        return False
    failed = result.get("failed")
    return (
        isinstance(result.get("error"), Mapping)
        or result.get("outcome") in UNFINISHED_OUTCOMES
        or (isinstance(failed, list) and len(failed) > 0)
    )


def _canonical(arguments: Mapping[str, Any]) -> str:
    return json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)


def is_next_step(
    approved_args: Mapping[str, Any],
    *,
    used: int,
    tool: str,
    arguments: Mapping[str, JsonValue],
) -> bool:
    """Whether this call is exactly the approved plan's next covered step.

    `used` is how many of the plan's covered steps already ran. Steps are taken in
    the order the person approved, each once: a later step called before an earlier
    one asks again, so it can never land before the earlier one fails and stops
    the plan (#3959 review). Steps the plan does not cover ask the person anyway
    and are not counted.

    `approved_args` is the plan call's stored arguments, `{"plan": {...}}` as
    `propose_plan` takes them. Ones that no longer parse as a plan cover nothing: a
    consent is read strictly, never repaired.
    """
    try:
        plan = OperatorPlan.model_validate(approved_args.get(PLAN_ARGUMENT))
    except ValidationError:
        return False
    covered = [step for step in plan.steps if _covers(step)]
    if used >= len(covered):
        return False
    step = covered[used]
    return (
        step.tool == tool
        and step.arguments is not None
        and _canonical(step.arguments) == _canonical(arguments)
    )
