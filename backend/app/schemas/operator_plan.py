"""The plan an agent shows before several platform writes, approved once (#3904)."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, JsonValue, model_validator

MAX_PLAN_STEPS = 12
MAX_AWAITED = 8


class PlanStep(BaseModel):
    """One object the plan creates, changes, reuses or removes.

    A write names its tool and the arguments it will call it with; one whose ids
    come from an earlier step lists those in `awaits` and gives the rest. A reuse
    writes nothing and names no tool (#3959 review): a step said to create a table
    is done only once a call created it.
    """

    kind: str = Field(min_length=1, max_length=40, description="Table, view, agent, routine, app…")
    name: str = Field(min_length=1, max_length=120)
    operation: Literal["new", "change", "reuse", "remove"]
    summary: str = Field(default="", max_length=300, description="One line of what it will be.")
    tool: str | None = Field(
        default=None,
        max_length=128,
        description=(
            "The platform tool the step calls, without a prefix. Required for a new, "
            "changed or removed object; left out for a reuse, which calls nothing."
        ),
    )
    arguments: dict[str, JsonValue] | None = Field(
        default=None,
        description=(
            "The exact arguments the step will call `tool` with, required with a tool. "
            "Leave out those named in `awaits`."
        ),
    )
    awaits: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list,
        max_length=MAX_AWAITED,
        description=(
            "Arguments known only once an earlier step has run, such as the id of a "
            "table it creates. A step that awaits any asks again when it runs."
        ),
    )

    @model_validator(mode="after")
    def _names_its_call(self) -> Self:
        if self.operation == "reuse":
            if self.tool is not None or self.arguments is not None or self.awaits:
                raise ValueError("a reuse calls nothing: leave out tool, arguments and awaits")
            return self
        if self.tool is None or self.arguments is None:
            raise ValueError(f"a {self.operation} step names its tool and its arguments")
        given = set(self.awaits) & set(self.arguments)
        if given:
            raise ValueError(f"awaited arguments are not given yet: {', '.join(sorted(given))}")
        return self


class OperatorPlan(BaseModel):
    """What the person approves: the steps, and what the approval covers."""

    title: str = Field(min_length=1, max_length=120)
    steps: list[PlanStep] = Field(min_length=1, max_length=MAX_PLAN_STEPS)
    weekly_cost_usd: float | None = Field(
        default=None,
        ge=0,
        description="About what it costs to run each week once set up; 0 when nothing it "
        "sets up runs by itself. Leave it out when it cannot be priced, never 0.",
    )


class PlanStepRead(PlanStep):
    number: int
    covered: bool
    """Whether approving the plan lets this step run without asking again."""


class OperatorPlanRead(BaseModel):
    title: str
    steps: list[PlanStepRead]
    weekly_cost_usd: float | None
