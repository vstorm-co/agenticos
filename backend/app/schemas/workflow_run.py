"""Workflow run schemas - the wire shapes `workflow_runs.py` serializes."""

import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.core.config import settings
from app.db.models.workflow_approval import WorkflowApprovalStatus
from app.db.models.workflow_run import (
    NodeAttemptStatus,
    NodeRunStatus,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.schemas.agent import ParkedQuestion
from app.schemas.base import BaseSchema, TimestampSchema
from app.schemas.reply_expectation import ReplyExpectation
from app.workflows.graph.model import pinned_output_fits

MAX_RUN_DEADLINE_SECONDS = 30 * 24 * 3600
"""The longest deadline a run may be started with: thirty days."""


StepChoice = Literal["run_again", "use_error_route", "fail_run", "use_late_result"]


class WorkflowStepResolve(BaseSchema):
    """What to do with a step that needs attention, on the run it is in.

    `run_again` dispatches the step once more, as a new try. `use_error_route` treats the
    step as failed and takes its `error` port (or, inside a loop, the loop's item-error
    policy); a step that does neither is refused. `fail_run` treats the step as failed
    and ends the run, whatever the graph routes. `use_late_result` takes the result the
    step reported after its try was given up on, as the step's output; refused when none
    arrived.
    """

    choice: StepChoice


class WorkflowStepTest(BaseSchema):
    """Test one step of the draft rather than the whole of it.

    The run keeps only the step and the steps leading to it. Each of those with
    an entry in `outputs` - what it handed on in an earlier test run - hands that on
    again instead of running; the rest run, and nothing after the step does.
    With `onward` the steps after it run too: the test continues from the step.
    """

    node_id: UUID
    onward: bool = Field(
        default=False,
        description="Also run every step after this one: the test continues from it.",
    )
    outputs: dict[UUID, dict[str, Any]] = Field(
        default_factory=dict,
        description="Known output of steps before this one, by step id: each at most "
        "the size a step's pinned data may be, and all of them together at most "
        "`WORKFLOW_RUN_MAX_INPUT_BYTES` as JSON",
    )

    @field_validator("outputs")
    @classmethod
    def _outputs_fit(cls, value: dict[UUID, dict[str, Any]]) -> dict[UUID, dict[str, Any]]:
        for output in value.values():
            pinned_output_fits(output)
        known = json.dumps(list(value.values()), separators=(",", ":"), ensure_ascii=False)
        if len(known.encode()) > settings.WORKFLOW_RUN_MAX_INPUT_BYTES:
            raise ValueError(
                f"Known outputs may take at most {settings.WORKFLOW_RUN_MAX_INPUT_BYTES} bytes"
            )
        return value


class WorkflowRunStart(BaseSchema):
    """Start a run of a workflow's current published version.

    `mode` defaults to `real`. `test` is #1787's test-run feature: it snapshots
    the workflow's current *draft* graph rather than resolving a published
    version, which is why `WorkflowExecutionService.start` needs no
    `workflow_version_id` here - it resolves the right graph for either mode
    itself.
    """

    workflow_id: UUID
    entry_node_id: UUID | None = None
    mode: WorkflowRunMode = WorkflowRunMode.REAL
    input: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "What the run starts with, handed to the graph's `core.input` node. At most "
            "`WORKFLOW_RUN_MAX_INPUT_BYTES` as compact JSON; a larger one answers 413."
        ),
    )
    deadline_seconds: int | None = Field(
        default=None,
        ge=1,
        le=MAX_RUN_DEADLINE_SECONDS,
        description=(
            "Seconds from now after which no further node of this run is dispatched; "
            "a node refused for it fails the run with `DEADLINE_EXCEEDED`. A node "
            "already running, or waiting on an approval, is not interrupted."
        ),
    )
    step: WorkflowStepTest | None = Field(
        default=None,
        description="Test only this step of the draft, or continue the draft from it "
        "with `onward`; `test` mode only",
    )
    notify_when_done: bool = Field(
        default=False,
        description="Tell the person the run acts for when it ends, in their "
        "notifications with a link to the run",
    )

    @model_validator(mode="after")
    def _a_step_is_tested_on_the_draft(self) -> WorkflowRunStart:
        if self.step is not None and self.mode is not WorkflowRunMode.TEST:
            raise ValueError("Only a test run can test a single step")
        return self


class WorkflowRunFilters(BaseSchema):
    """What a run history is narrowed to; an unset field narrows nothing."""

    statuses: tuple[WorkflowRunStatus, ...] = ()
    mode: WorkflowRunMode | None = None
    step_test: bool | None = None
    triggered_by: WorkflowRunTrigger | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None


class WorkflowResumed(BaseSchema):
    """What a call to a run's resume link did."""

    run_id: UUID
    resumed: int = Field(description="How many Wait steps waiting for a call it woke")


class WorkflowTestedStep(BaseSchema):
    """The step a step test ran, or a continued run started from, as the run's own
    snapshot names it."""

    node_id: UUID
    label: str | None = Field(default=None, description="The step's name, if it was given one")
    definition_id: str | None = Field(
        default=None, description="The step's node type, for naming an unnamed step"
    )
    continued: bool = Field(
        default=False,
        description="The run went on past this step: it continued a failed test run from "
        "it, so it is a test of the draft rather than a step test",
    )


class WorkflowCausingRun(BaseSchema):
    """The immediate source of this run, when the caller can view it."""

    run_id: UUID
    workflow_id: UUID
    workflow_name: str


class WorkflowRunRead(BaseSchema, TimestampSchema):
    id: UUID
    workflow_id: UUID
    workflow_version_id: UUID | None
    mode: WorkflowRunMode
    status: WorkflowRunStatus
    triggered_by: str
    budget_limit: float | None
    spent_cost: float = Field(description="Total spend, including called workflows")
    own_cost: float = Field(default=0, description="This run's own spend; sum this across runs")
    cost_is_partial: bool
    deadline_at: datetime | None
    paused_reason: str | None
    error: dict[str, Any] | None
    output: dict[str, Any] | None = Field(
        default=None,
        description="What the run answered through its `core.output` node, once it has.",
    )
    root_run_id: UUID
    causation_run_id: UUID | None
    causing_run: WorkflowCausingRun | None = Field(
        default=None,
        description="The run that caused this one and its workflow, when the caller can view it.",
    )
    retry_of_run_id: UUID | None = Field(
        default=None,
        description="The run this one retries; its succeeded steps were not run again.",
    )
    depth: int
    tested_step: WorkflowTestedStep | None = Field(
        default=None,
        description="The step a step test ran; null for a whole-draft test and a real run",
    )
    can_cancel: bool = Field(
        default=False,
        description="On live list rows, whether the caller may cancel: a workflow editor "
        "or the execution principal with permission to run the workflow. Ended list rows "
        "report false. A single-run read uses step-resolution authority, which also "
        "requires edit permission for test runs.",
    )
    started_at: datetime | None
    ended_at: datetime | None


class WorkflowRunList(BaseSchema):
    items: list[WorkflowRunRead]
    total: int


class WorkflowQuestionRead(BaseSchema):
    """The questions one workflow step is waiting on the caller to answer.

    The workflow run identifies the owner, including a synchronously called
    workflow. The node run identifies its step and loop iteration; agent run
    and tool call ids keep an answer attached to the saved conversation.
    """

    workflow_run_id: UUID
    node_run_id: UUID
    agent_run_id: UUID
    questions: list[ParkedQuestion]


class WaitingWorkflowQuestion(BaseSchema):
    """Navigation metadata for one step the caller can answer on its run page."""

    workflow_id: UUID
    workflow_run_id: UUID
    node_run_id: UUID
    workflow_name: str
    node_name: str | None
    asked_at: datetime


class WaitingWorkflowQuestionList(BaseSchema):
    items: list[WaitingWorkflowQuestion]
    total: int


class WorkflowStepDecision(BaseSchema):
    """How a step's request for approval was settled, for the run view to say so."""

    status: WorkflowApprovalStatus
    decided_at: datetime | None = Field(
        default=None,
        description="When a person decided it. Null while pending, and when it expired or was cancelled",
    )
    decided_by_name: str | None = Field(
        default=None,
        description="The decider's name, or their email when they set none. Null when nobody "
        "decided, when the decider's account no longer exists, and for a caller without "
        "`members:view`",
    )
    required_by_org: bool = Field(
        default=False, description="As `WorkflowApprovalRead.required_by_org`."
    )
    standing: bool = Field(default=False, description="As `WorkflowApprovalRead.standing`.")


class WorkflowNodeRunRead(BaseSchema):
    """One execution of a graph step or of an action called from Python.

    `scope_path` is `[]` at the top level and names the loop and index inside a
    `control.foreach` body. For a Python call its final segment holds the bound
    action name and zero-based call index. `error` is the latest failed attempt's typed error, the
    same `WorkflowError` a run's own `error` carries - never a raw exception.
    """

    id: UUID
    node_instance_id: UUID
    scope_path: list[dict[str, Any]]
    status: NodeRunStatus
    waiting_reason: str | None
    attempts: int
    cost: float
    error: dict[str, Any] | None
    output: dict[str, Any] | None = Field(
        default=None,
        description="What the step's last completed try produced - its typed output, as a "
        "later step reads it. Null until one completes",
    )
    last_attempt_status: NodeAttemptStatus | None = Field(
        default=None,
        description="How the step's latest try ended: `uncertain` is a try nobody could "
        "confirm. Null before any try",
    )
    late_output: dict[str, Any] | None = Field(
        default=None,
        description="The output the step reported after its try was given up on, which a "
        "person may use instead of running it again. Null when none arrived",
    )
    started_at: datetime | None
    ended_at: datetime | None
    reply_expectation: ReplyExpectation | None = None
    approval: WorkflowStepDecision | None = Field(
        default=None,
        description="The decision an approval step asked for - who settled it and when. Null "
        "for every other step",
    )
    waiting_agent_run_id: UUID | None = Field(
        default=None,
        description="The agent run an agent step waits on while it is parked on an approval "
        "or a question. Null for every other step and once the step moved on",
    )
    stand_in: Literal["reused", "pinned"] | None = Field(
        default=None,
        description="Set when the step did not run: `reused` handed on the output of the run "
        "this one retries or continues, `pinned` handed on the output pinned on the step in a "
        "test run. "
        "Present from the first read, while the step is still `running`. Null for a step that "
        "ran, and for steps recorded before this field existed",
    )
    agent_run_id: UUID | None = Field(
        default=None,
        description="The agent run the step started, open at `/runs?run=<id>` in the console. "
        "Set on agent and model steps from the first try that linked one, and kept after the "
        "step ended, failed or not. Null for every other step",
    )
    agent_version_number: int | None = Field(
        default=None,
        description="The version number of the agent that answered, as that agent run "
        "recorded it - the version a step that follows the live version resolved to. "
        "Null when the step has no agent run or the run recorded no version",
    )


class WorkflowRunGraph(BaseSchema):
    """The graph a run executes - its published version's, or a test run's draft snapshot."""

    graph: dict[str, Any]


class WorkflowNodeRunList(BaseSchema):
    items: list[WorkflowNodeRunRead]
    total: int


class WorkflowEventRead(BaseSchema):
    """One entry in a run's event stream. Events are append-only, so there is
    no `updated_at` and this is not a `TimestampSchema`."""

    id: UUID
    seq: int
    kind: str
    node_run_id: UUID | None
    payload: dict[str, Any]
    created_at: datetime


class WorkflowEventList(BaseSchema):
    items: list[WorkflowEventRead]
    next_cursor: str | None = Field(
        default=None,
        description=(
            "Pass as `after` on the next call. Unchanged from `after` when nothing newer "
            "exists yet, so a client tailing a live run keeps polling with it; null only "
            "for a run with no events at all when no `after` was given."
        ),
    )


class WorkflowFileRead(BaseSchema):
    """A file a run made, as its run's page lists it."""

    id: UUID
    filename: str | None
    content_type: str
    byte_size: int
    producing_node_run_id: UUID | None
    created_at: datetime


class WorkflowFileList(BaseSchema):
    items: list[WorkflowFileRead]
