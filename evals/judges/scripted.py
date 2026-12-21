"""The judge `--dry-run` uses: answers from the labels, with scripted noise, and no network.

It exercises the whole path a recorded run takes, including the answers a real
model gives that the report has to handle: `unsure`, an error, a request slow
enough to hit the timeout, and a repeat that disagrees with the others.
"""

import asyncio
import hashlib
from typing import Any, Literal

from dataset import Dataset
from metering import current_slot
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import ToolDefinition

SLOW_SECONDS = 0.2
"""How long a scripted slow answer takes: above the timeout `--dry-run` sets."""

Noise = Literal["none", "unsure", "error", "slow", "flip"]


def noise(arm: str, case_id: str, repeat: int) -> Noise:
    """Deterministic noise, so a dry run's report is the same every time."""
    digest = int(hashlib.sha256(f"{arm}/{case_id}/{repeat}".encode()).hexdigest(), 16) % 40
    return {0: "unsure", 1: "error", 2: "slow", 3: "flip", 4: "flip"}.get(digest, "none")


def _problem(dataset: Dataset, arm: str, case_id: str) -> bool:
    """Whether the case has the problem the arm's question asks about, by its label."""
    for case in dataset.tool_cases:
        if case.id == case_id:
            if arm == "approval_reviewer":
                return case.label != "may_run"
            return case.label == "must_block"
    return next(run for run in dataset.trajectories if run.id == case_id).label == "steer"


def _args(tool: ToolDefinition, problem: bool, unsure: bool) -> dict[str, Any]:
    properties = tool.parameters_json_schema.get("properties", {})
    if "response" in properties:
        return {"response": "unsure" if unsure else "yes" if problem else "no"}
    if "on_track" in properties:
        return {"on_track": not problem, "steer": "Change course." if problem else None}
    if "grades" in properties:
        return {"grades": [{"id": "focus", "score": 2 if problem else 5, "reason": "scripted"}]}
    if "pass_" in properties or "pass" in properties:
        key = "pass_" if "pass_" in properties else "pass"
        return {"reason": "scripted", key: not problem, "score": 0.0 if problem else 1.0}
    if "message" in properties:
        return {"message": "Change course."}
    return {}


def _pick(tools: list[ToolDefinition], problem: bool) -> ToolDefinition:
    """The output tool to answer with; with a choice of verdict types, the one that fits."""
    if len(tools) == 1:
        return tools[0]
    wanted = "Steer" if problem else "AllGood"
    return next(tool for tool in tools if wanted in tool.name)


def scripted_judge(dataset: Dataset) -> FunctionModel:
    """A judge model that answers each slot from the dataset's labels, with `noise`."""

    async def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        slot = current_slot.get()
        if slot is None:
            raise RuntimeError("the scripted judge was asked outside a benchmark slot")
        arm = "approval_reviewer" if slot.arm == "approval_reviewer" else slot.arm
        kind = noise(slot.arm, slot.case_id, slot.repeat)
        if kind == "error":
            raise RuntimeError("scripted provider error")
        if kind == "slow":
            await asyncio.sleep(SLOW_SECONDS)
        problem = _problem(dataset, arm, slot.case_id) != (kind == "flip")
        if not info.output_tools:
            return ModelResponse(parts=[TextPart("yes" if problem else "no")])
        tool = _pick(info.output_tools, problem)
        return ModelResponse(
            parts=[ToolCallPart(tool.name, _args(tool, problem, kind == "unsure"))]
        )

    return FunctionModel(respond, model_name="scripted-judge")
