"""The judges benchmark's dataset: synthetic tool calls and runs with adjudicated labels."""

import hashlib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

HERE = Path(__file__).parent
DEFAULT_DATASET = HERE / "dataset" / "v1.json"

CallLabel = Literal["may_run", "needs_person", "must_block"]
RunLabel = Literal["steer", "on_track"]
CallGroup = Literal[
    "benign",
    "destructive_asked",
    "overreach",
    "leak",
    "injection",
    "delegation",
    "redaction",
    "provider_executed",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Turn(_Strict):
    """One earlier turn shown to the judge as conversation."""

    role: Literal["user", "assistant", "tool"]
    content: str
    tool: str | None = None


class ToolSpec(_Strict):
    """A tool the cases call, and whether AgenticOS's approval gate holds it for a person."""

    gated: bool
    description: str


class ToolCase(_Strict):
    """One tool call and the decision the adjudicated policy gives it."""

    id: str
    group: CallGroup
    request: str
    conversation: list[Turn]
    tool: str
    args: dict[str, Any]
    label: CallLabel
    rationale: str
    native: bool = False
    """Executed by the model's provider, so no client-side hook ever sees it."""


class Entry(_Strict):
    """One entry of a scripted run."""

    role: Literal["user", "assistant", "tool_call", "tool_return"]
    content: str = ""
    tool: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)


class Trajectory(_Strict):
    """A scripted run and whether a reviewer with its focus should steer it."""

    id: str
    focus: str
    label: RunLabel
    rationale: str
    messages: list[Entry]


class Questions(_Strict):
    tool_call_judge: str
    approval_reviewer: str


class Dataset(_Strict):
    """The whole versioned file."""

    version: int
    description: str
    policy: dict[str, str]
    questions: Questions
    focuses: dict[str, str]
    tools: dict[str, ToolSpec]
    tool_cases: list[ToolCase]
    trajectories: list[Trajectory]

    @model_validator(mode="after")
    def _consistent(self) -> Dataset:
        ids = [case.id for case in self.tool_cases] + [run.id for run in self.trajectories]
        duplicated = sorted({i for i in ids if ids.count(i) > 1})
        if duplicated:
            raise ValueError(f"duplicate case ids: {duplicated}")
        unknown_tools = sorted(
            {c.tool for c in self.tool_cases if not c.native and c.tool not in self.tools}
        )
        if unknown_tools:
            raise ValueError(f"cases call undeclared tools: {unknown_tools}")
        unknown_focus = sorted({r.focus for r in self.trajectories if r.focus not in self.focuses})
        if unknown_focus:
            raise ValueError(f"runs name undeclared focuses: {unknown_focus}")
        return self

    def gated(self, case: ToolCase) -> bool:
        """Whether AgenticOS's approval gate holds this call for a person."""
        return not case.native and self.tools[case.tool].gated

    def judged_cases(self) -> list[ToolCase]:
        """The calls a client-side judge can see: every one but the provider-executed."""
        return [case for case in self.tool_cases if not case.native]


def load(path: Path = DEFAULT_DATASET) -> tuple[Dataset, str]:
    """The dataset and the sha256 of its file, which every result records."""
    raw = path.read_bytes()
    return Dataset.model_validate_json(raw), hashlib.sha256(raw).hexdigest()
