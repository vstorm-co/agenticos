"""The plan an agent shows before several platform writes, approved once (#3904)."""

from typing import Literal

from pydantic import BaseModel, Field, JsonValue

MAX_PLAN_STEPS = 12


class PlanStep(BaseModel):
    """One object the plan creates, changes, reuses or removes."""

    kind: str = Field(min_length=1, max_length=40, description="Table, view, agent, routine, app…")
    name: str = Field(min_length=1, max_length=120)
    operation: Literal["new", "change", "reuse", "remove"]
    summary: str = Field(default="", max_length=300, description="One line of what it will be.")
    tool: str | None = Field(
        default=None,
        max_length=128,
        description="The platform tool the step calls, without a prefix; none for a reuse.",
    )
    arguments: dict[str, JsonValue] | None = Field(
        default=None,
        description=(
            "The exact arguments the step will call `tool` with. Leave out when one is "
            "unknown until an earlier step runs; that step then asks when it runs."
        ),
    )


class OperatorPlan(BaseModel):
    """What the person approves: the steps, and what the approval covers."""

    title: str = Field(min_length=1, max_length=120)
    steps: list[PlanStep] = Field(min_length=1, max_length=MAX_PLAN_STEPS)
    weekly_cost_usd: float | None = Field(
        default=None, ge=0, description="About what it costs to run each week once set up."
    )


class PlanStepRead(PlanStep):
    number: int
    covered: bool
    """Whether approving the plan lets this step run without asking again."""


class OperatorPlanRead(BaseModel):
    title: str
    steps: list[PlanStepRead]
    weekly_cost_usd: float | None
