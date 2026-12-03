"""What a run's limits have counted, in a form that outlives the run.

A run that parks on an approval is continued by a fresh agent, and every count
the limits keep - tool calls per tool, the loop detector's window - starts again
from nothing unless the park carried it. Plain data only: this is stored in the
parked run's state.
"""

from pydantic import BaseModel, ConfigDict, Field


class ToolBudgetCounts(BaseModel):
    """The calls a run's tool budgets have counted, by the name the model called."""

    model_config = ConfigDict(frozen=True)

    calls: dict[str, int] = Field(default_factory=dict)
    ran: dict[str, str] = Field(default_factory=dict)
