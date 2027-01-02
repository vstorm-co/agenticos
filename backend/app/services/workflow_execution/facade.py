"""`WorkflowExecutionService` - start, cancel, read and tail a workflow run.

The public facade routes call. Mirrors `WorkflowRegistryService`'s own split:
authorization and lifecycle checks happen here, against the *workflow* (a
run has no owner/visibility of its own - it inherits its workflow's), before
anything about the run itself is touched.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import JsonValue, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator, record_audit
from app.core.config import settings
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import Perm, Scope
from app.db.locks import LockScope, hold_subject
from app.db.models.app_task import AppTaskEventKind
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_approval import WorkflowApprovalStatus
from app.db.models.workflow_file import WorkflowFile
from app.db.models.workflow_run import (
    NodeAttempt,
    NodeAttemptStatus,
    NodeRun,
    NodeRunStatus,
    ResourceRefKind,
    WorkflowRun,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.repositories import agent_run as agent_run_repo
from app.repositories import app_task as app_task_repo
from app.repositories import resource_grant_repo
from app.repositories import workflow as workflow_repo
from app.repositories import workflow_approval as workflow_approval_repo
from app.repositories import workflow_file as workflow_file_repo
from app.repositories import workflow_log_entry as workflow_log_repo
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.workflow_run import TaskWorkReader
from app.schemas.reply_expectation import ReplyExpectation, ReplyExpectationEdit
from app.schemas.workflow import StoredWorkflowSettings
from app.schemas.workflow_log_entry import (
    LogFilters,
    WorkflowLogDay,
    WorkflowLogEntryList,
    WorkflowLogEntryRead,
    WorkflowLogSummary,
    WorkflowRecentLogEntry,
    WorkflowRecentLogs,
)
from app.schemas.workflow_run import (
    WaitingWorkflowQuestion,
    WaitingWorkflowQuestionList,
    WorkflowCausingRun,
    WorkflowEventList,
    WorkflowEventRead,
    WorkflowFileList,
    WorkflowFileRead,
    WorkflowNodeRunList,
    WorkflowNodeRunRead,
    WorkflowQuestionRead,
    WorkflowRunFilters,
    WorkflowRunGraph,
    WorkflowRunList,
    WorkflowRunRead,
    WorkflowStepDecision,
    WorkflowStepResolve,
    WorkflowStepTest,
    WorkflowTestedStep,
)
from app.services.access import WORKFLOW, can_read_workflow_task
from app.services.authz import (
    Action,
    AuthorizationService,
    Principal,
    PrincipalService,
    WorkflowTarget,
    action_for,
)
from app.services.workflow_execution import (
    admission,
    budget,
    cleanup,
    delivery,
    dispatch_queue,
    dispatcher,
    events,
    input_validation,
    limits,
    script_calls,
)
from app.services.workflow_execution import staged_files as staged_files_module
from app.services.workflow_execution.exceptions import (
    WorkflowArchivedError,
    WorkflowBudgetHeldError,
    WorkflowGraphUnresolvableError,
    WorkflowInlineStorageLimitError,
    WorkflowNotRunnableError,
    WorkflowRunAlreadyTerminalError,
    WorkflowRunInputInvalidError,
    WorkflowRunInputTooLargeError,
    WorkflowRunNotFoundError,
    WorkflowRunNotRetryableError,
    WorkflowStepNotFoundError,
    WorkflowStepNotResolvableError,
    WorkflowStepNotStoppableError,
    WorkflowTriggerMismatchError,
)
from app.services.workflow_execution.run_status import refresh_run_status
from app.services.workflow_execution.staged_files import StagedFile, Upload, UploadedFile
from app.workflows.contracts.payload import json_byte_size
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import WorkflowGraph, jsonb_value_fits
from app.workflows.graph.step import step_subgraph
from app.workflows.graph.validate import (
    derive_scopes,
    file_binding_problems,
    graph_file_refs,
    graph_size_problems,
    graph_table_refs,
    set_aside,
    validate_graph,
)
from app.workflows.nodes.core_input._handler import TriggerInputConfig, input_problems
from app.workflows.python_actions import without_resolved_tools
from app.workflows.triggers import (
    BY_HAND,
    CHAT,
    DECLARES_FIELDS,
    WORKFLOW_CALL,
    entry_graph,
    entry_nodes,
)

logger = logging.getLogger(__name__)

type QuestionResponses = Mapping[str, list[dict[str, JsonValue]]]
type WorkflowQuestions = list[WorkflowQuestionRead]


_STAND_IN: TypeAdapter[Literal["reused", "pinned"] | None] = TypeAdapter(
    Literal["reused", "pinned"] | None
)
"""Checks a stored `node_attempts.stand_in` against the values the read model allows."""


@dataclass(frozen=True)
class Causation:
    """Where a run sits in a chain of runs one started another through.

    A table trigger's run is caused by the run whose step wrote the record, or by
    nothing when a person did. `visited_trigger_ids` is every trigger the chain
    has passed through, this one included, which is what lets a trigger that
    would start itself again - directly or round a loop - be refused.
    `public_origin` is the causing run's stored flag: a run an outsider's chain
    causes has no person behind it either.
    """

    root_run_id: UUID | None
    causation_run_id: UUID | None
    visited_trigger_ids: list[str]
    depth: int
    public_origin: bool = False
    impersonated: bool = False
    """The causing run started under impersonation - the chain it starts did too."""


def causes_public(run: WorkflowRun) -> bool:
    """Whether a run `run` causes is stored public: its own stored flag, or a door
    it came through.

    The door half fails closed across a deploy: a door run admitted by code older
    than the stored flag reads false, and without it its chain would not.
    """
    return run.public_origin or run.triggered_by in dispatcher.PUBLIC_TRIGGERS


def _checked_input(run_input: dict[str, Any] | None) -> dict[str, Any]:
    """`run_input` as a run stores it, refused when it is over the size limit.

    Raises:
        WorkflowRunInputTooLargeError: Over `WORKFLOW_RUN_MAX_INPUT_BYTES` as
            compact JSON.
    """
    payload = run_input or {}
    try:
        jsonb_value_fits(payload)
        size = len(
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise WorkflowRunInputInvalidError(
            problems=[
                {
                    "field": "input",
                    "message": "Use valid JSON without NUL or unpaired surrogates",
                    "type": "json_invalid",
                }
            ]
        ) from exc
    if size > settings.WORKFLOW_RUN_MAX_INPUT_BYTES:
        raise WorkflowRunInputTooLargeError(limit=settings.WORKFLOW_RUN_MAX_INPUT_BYTES, size=size)
    return payload


async def _check_declared_input(graph: WorkflowGraph, payload: dict[str, Any]) -> None:
    """Refuse `payload` when the graph's entry declares a contract it does not fit: a Manual,
    API, Form or Called by a workflow trigger.

    Raises:
        WorkflowRunInputInvalidError: A declared field is missing or of the
            wrong type, or the payload has one that is not declared.
    """
    entry = graph.node_by_id[graph.entry_node_id]
    if entry.definition_id not in DECLARES_FIELDS:
        return
    # The graph passed `validate_graph` - at publish, or just now for a draft -
    # so its config fits.
    # A Form trigger's config also carries its page's presentation settings.
    schema = entry.config.get("input_schema")
    if schema is not None:
        problems = await input_validation.schema_problems(schema, payload)
    else:
        contract = TriggerInputConfig.model_validate({"fields": entry.config.get("fields", [])})
        problems = input_problems(contract, payload)
    if problems:
        raise WorkflowRunInputInvalidError(problems=problems)


# What a retry starts from: a run that ended without finishing its work.
_RETRYABLE = frozenset(
    {
        WorkflowRunStatus.FAILED.value,
        WorkflowRunStatus.CANCELLED.value,
        WorkflowRunStatus.BUDGET_EXCEEDED.value,
    }
)


def _read(
    run: WorkflowRun,
    *,
    can_cancel: bool = False,
    causing_run: WorkflowCausingRun | None = None,
) -> WorkflowRunRead:
    return WorkflowRunRead(
        can_cancel=can_cancel,
        id=run.id,
        workflow_id=run.workflow_id,
        workflow_version_id=run.workflow_version_id,
        mode=run.mode,
        status=run.status,
        triggered_by=run.triggered_by,
        budget_limit=float(run.budget_limit) if run.budget_limit is not None else None,
        spent_cost=float(budget.total_cost(run)),
        own_cost=float(run.spent_cost),
        cost_is_partial=run.cost_is_partial,
        deadline_at=run.deadline_at,
        paused_reason=run.paused_reason,
        error=run.error,
        output=run.output,
        root_run_id=run.root_run_id,
        causation_run_id=run.causation_run_id,
        causing_run=causing_run,
        retry_of_run_id=run.retry_of_run_id,
        depth=run.depth,
        tested_step=_tested_step(run),
        started_at=run.started_at,
        ended_at=run.ended_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _tested_step(run: WorkflowRun) -> WorkflowTestedStep | None:
    """The step a step test ran, named from the run's snapshot, which always holds it."""
    if run.tested_step_node_id is None:
        return None
    node_id = str(run.tested_step_node_id)
    node = next(
        (
            node
            for node in (run.draft_graph_snapshot or {}).get("nodes", [])
            if node.get("id") == node_id
        ),
        {},
    )
    return WorkflowTestedStep(
        node_id=run.tested_step_node_id,
        label=node.get("label"),
        definition_id=node.get("definition_id"),
        continued=run.reused_node_ids is not None,
    )


# The triggers each door a member stands at starts in `real` mode. A version
# whose entry is no trigger starts by hand, as Manual and API do. The unattended
# doors - webhook, schedule, table - run only the version that switched them on.
_DOOR_TRIGGERS: dict[WorkflowRunTrigger, frozenset[str | None]] = {
    WorkflowRunTrigger.API: frozenset({None, *BY_HAND}),
    WorkflowRunTrigger.WEBSOCKET: frozenset({None, *BY_HAND}),
    WorkflowRunTrigger.CHAT: frozenset({CHAT}),
    # An agent's `run_workflow` tool: what a member may start by hand, and what is
    # published to be called, since an agent's call is the same request.
    WorkflowRunTrigger.AGENT: frozenset({None, *BY_HAND, WORKFLOW_CALL}),
    # A page's declared action, started by the member viewing it: only what a person
    # starts by hand. No `None` - a page names a workflow with a trigger.
    WorkflowRunTrigger.APP: frozenset(BY_HAND),
}


class WorkflowExecutionService:
    """Start, cancel, read and tail runs of a workflow."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def start(
        self,
        ctx: Principal,
        workflow_id: UUID,
        *,
        mode: WorkflowRunMode = WorkflowRunMode.REAL,
        triggered_by: WorkflowRunTrigger = WorkflowRunTrigger.API,
        run_input: dict[str, Any] | None = None,
        deadline_seconds: int | None = None,
        reply_conversation_id: UUID | None = None,
        source_message_id: UUID | None = None,
        step: WorkflowStepTest | None = None,
        entry_node_id: UUID | None = None,
        source_artifact_id: UUID | None = None,
        source_version_number: int | None = None,
        impersonated: bool = False,
        project_id: UUID | None = None,
        app_task_id: UUID | None = None,
        staged_files: Sequence[StagedFile] = (),
        uploads: Sequence[Upload] = (),
        public_origin: bool = False,
        notify_when_done: bool = False,
    ) -> WorkflowRunRead:
        """Admit a new run of `workflow_id`'s current published version (or,
        in `test` mode, a snapshot of its current draft).

        `step` narrows a test run to one step of the draft: the snapshot keeps
        the step and what leads to it, with the known outputs pinned
        (`app.workflows.graph.step.step_subgraph`), so nothing after it runs. With
        `step.onward` the steps after it run too, and the run records which steps
        were handed known data.

        `impersonated` says the caller's run started under impersonation, which the run
        stores when the request that started it cannot say so itself (an agent run).

        `run_input` is what `core.input` hands the graph, frozen on the run
        row; it is refused before anything else is checked when it is over
        `WORKFLOW_RUN_MAX_INPUT_BYTES`.

        `deadline_seconds` sets the run's wall-clock deadline from now: a node
        not yet dispatched when it passes is refused and the run fails with
        `DEADLINE_EXCEEDED`. It is checked when a node is dispatched, so a node
        already running, or parked on an approval, is not interrupted by it.

        `reply_conversation_id` is where a chat-started run answers: the
        caller's own conversation, which the chat surface checked belongs to
        them. The run's result is written there when it ends.

        `source_message_id` identifies the turn written by the chat surface. Its
        provenance is retained on retries and called workflows, independently
        of reply delivery. It is never taken from `run_input`.

        `source_artifact_id` and `source_version_number` record the page and the
        version of it a run started from (`triggered_by = app`). `project_id` and
        `app_task_id` the Project and the App task it was submitted for, and
        `staged_files` the task's inputs its `file` fields name: each is copied into
        the run's own files as it is admitted, and a file field naming any other file
        is refused.

        `uploads` are files a person sent for the selected trigger's file fields as
        they start the run: each is checked, its reference put in its field, and it
        becomes one of the run's files as the run is admitted.

        `notify_when_done` tells the person the run acts for when it ends, in their
        notifications with a link to it.

        Raises:
            NotFoundError: The workflow does not exist, or this caller may
                not reach it.
            AuthorizationError: The caller lacks `workflows:run`.
            WorkflowArchivedError: The workflow is archived - `ARCHIVED`
                keeps a workflow's history and its past runs but refuses new
                ones, in both `real` and `test` mode.
            WorkflowNotRunnableError: `real` mode with no published version,
                or `test` mode with no valid, structurally sound draft graph.
            StepNotTestableError: `step` names a step the draft does not have,
                or one inside a loop.
            WorkflowTriggerMismatchError: `real` mode through a door the live
                version's trigger is not - the API or a WebSocket for a workflow
                that starts from anything but Manual or API, the chat for one
                that does not start from a chat message.
            WorkflowRunInputTooLargeError: `run_input` is over
                `WORKFLOW_RUN_MAX_INPUT_BYTES`.
            WorkflowRunInputInvalidError: The selected trigger's fields or JSON
                Schema refuse `run_input`, schema validation exceeds its limit, a
                file field names a file that is not one of `staged_files` or `uploads`,
                an upload names a field that takes no file, or a field is sent more
                files than it takes.
            BadRequestError: An upload is over-large, unsupported or mislabelled.
            WorkflowFileQuotaError: The staged files and uploads would pass a
                stored-bytes ceiling.
            RateLimitError: Every isolated schema-validation slot is busy.
            WorkflowInputValidationUnavailableError: The isolated validator fails
                before it can return a trustworthy answer.
            WorkflowInlineStorageLimitError: Input and snapshot reservations exceed
                the retained-payload allowance; no run is created.
            WorkflowAdmissionQuotaError: Admitting this run would push the
                organization's or the caller's outstanding node work past its
                ceiling; retried once running work drains.
        """
        payload = _checked_input(run_input)
        workflow = await self._authorize(ctx, workflow_id, Perm.WORKFLOWS_RUN)
        if workflow.status == WorkflowStatus.ARCHIVED.value:
            raise WorkflowArchivedError(
                workflow_id=workflow.id, message="This workflow is archived and cannot be run"
            )
        # `test` mode executes the *draft*, not something an editor already
        # reviewed and froze into a version - `workflows:run` alone (as
        # widened by a mere `USE` grant, `_PERM_MIN_GRANT`) would let a
        # caller who can never edit or even necessarily view this workflow
        # trigger unreviewed, unpublished side effects. `publish` requires
        # the same `workflows:edit`; a test run of the thing `publish` would
        # freeze is held to the same bar.
        if mode is WorkflowRunMode.TEST:
            principal = ctx
            decision = await AuthorizationService(self.db).authorize(
                principal,
                Action.WORKFLOWS_EDIT,
                WorkflowTarget(workflow_id=workflow.id, row=workflow),
            )
            if not decision.allowed:
                raise NotFoundError(
                    message="Workflow not found", details={"workflow_id": workflow_id}
                )
        graph, workflow_version_id, draft_snapshot, budget_limit = await self._resolve_start_graph(
            workflow, mode=mode
        )
        candidates = entry_nodes(graph)
        if mode is WorkflowRunMode.REAL:
            allowed = _DOOR_TRIGGERS[triggered_by]
            candidates = [
                node
                for node in candidates
                if node.definition_id in allowed
                or (node.id == graph.entry_node_id and workflow.live_trigger in allowed)
            ]
        if step is not None and entry_node_id is None:
            candidates = [
                node
                for node in candidates
                if step.node_id in entry_graph(graph, node.id).node_by_id
            ]
        selected = next(
            (node for node in candidates if entry_node_id is None or node.id == entry_node_id), None
        )
        if selected is None:
            raise WorkflowTriggerMismatchError(
                workflow_id=workflow.id, trigger=workflow.live_trigger, door=triggered_by.value
            )
        if (
            mode is WorkflowRunMode.TEST
            or len(entry_nodes(graph)) > 1
            or selected.id != graph.entry_node_id
        ):
            graph = entry_graph(graph, selected.id)
        if mode is WorkflowRunMode.TEST:
            # Check all publish-time rules on exactly the graph we will dispatch.
            # Unrelated drafts can still be incomplete. Never validate against
            # caller-supplied output in place of a step's own configuration.
            if step is not None:
                graph, _ = step_subgraph(derive_scopes(graph), step.node_id, {}, onward=step.onward)
            graph = await validate_graph(self.db, ctx, graph)
            if step is None:
                draft_snapshot = graph.model_dump(mode="json")
        reused: frozenset[UUID] = frozenset()
        if step is not None:
            # A resume link names the run that made it, so a new run makes its own.
            known = {
                node_id: output
                for node_id, output in step.outputs.items()
                if (node := graph.node_by_id.get(node_id)) is None
                or not script_calls.produces_resume_link(node)
            }
            graph, reused = step_subgraph(graph, step.node_id, known, onward=step.onward)
            draft_snapshot = graph.model_dump(mode="json")
        if (
            mode is WorkflowRunMode.TEST
            and step is None
            and selected.definition_id == "trigger.schedule"
            and "fired_at" not in payload
        ):
            configured = selected.config.get("input", {})
            payload = {
                "fired_at": datetime.now(UTC).isoformat(),
                "input": {**configured, **payload},
            }
        given: list[StagedFile | UploadedFile] = list(staged_files)
        if uploads:
            payload, uploaded = staged_files_module.place_uploads(graph, payload, uploads)
            given.extend(uploaded)
        await _check_declared_input(graph, payload)
        staged_files_module.check_supplied(graph, payload, given)
        run, _entry = await self._admit(
            ctx,
            workflow,
            graph=graph,
            workflow_version_id=workflow_version_id,
            draft_snapshot=draft_snapshot,
            budget_limit=budget_limit,
            mode=mode,
            triggered_by=triggered_by,
            payload=payload,
            deadline_seconds=deadline_seconds,
            reply_conversation_id=reply_conversation_id,
            source_conversation_id=reply_conversation_id,
            source_message_id=source_message_id,
            public_origin=public_origin,
            source_artifact_id=source_artifact_id,
            source_version_number=source_version_number,
            impersonated=impersonated,
            tested_step_node_id=None if step is None else step.node_id,
            reused_node_ids=(
                sorted(str(node_id) for node_id in reused)
                if step is not None and step.onward
                else None
            ),
            project_id=project_id,
            app_task_id=app_task_id,
        )
        run.notify_when_done = notify_when_done
        await staged_files_module.materialize(self.db, run, given)
        return _read(run)

    async def admit_pinned(
        self,
        ctx: Principal,
        workflow: Workflow,
        version: WorkflowVersion,
        *,
        triggered_by: WorkflowRunTrigger,
        run_input: dict[str, Any],
        causation: Causation | None = None,
        entry_node_id: UUID | None = None,
        source_artifact_id: UUID | None = None,
        source_version_number: int | None = None,
    ) -> tuple[WorkflowRun, UUID]:
        """Admit a run of one pinned version as `ctx` - a webhook's, a schedule's, a
        table trigger's or a failure's fire. `causation` places it in a chain of runs.
        `source_artifact_id` and `source_version_number` record the public page whose
        values a form's run was started with, as `start` records an action's page.

        The exposure layer has already decided `ctx` may run `workflow` and that
        it is not archived; this is the rest of `start`, on the version the
        exposure pinned rather than the workflow's current one. Returns the run
        and its entry node run, whose first dispatch is queued in the caller's own
        transaction: it starts when that commits.

        Raises:
            WorkflowRunInputTooLargeError: `run_input` is over
                `WORKFLOW_RUN_MAX_INPUT_BYTES`.
            WorkflowAdmissionQuotaError: The organization's or the principal's
                outstanding node work would pass its ceiling.
        """
        graph = WorkflowGraph.model_validate(version.graph)
        if entry_node_id is None:
            kind = (
                "trigger.table_record"
                if triggered_by
                in {
                    WorkflowRunTrigger.TABLE_CREATED,
                    WorkflowRunTrigger.TABLE_UPDATED,
                    WorkflowRunTrigger.TABLE_DELETED,
                }
                else f"trigger.{triggered_by.value}"
            )
            entry_node_id = next(
                (node.id for node in entry_nodes(graph) if node.definition_id == kind), None
            )
        if entry_node_id is not None:
            graph = entry_graph(graph, entry_node_id)
        return await self._admit(
            ctx,
            workflow,
            graph=graph,
            workflow_version_id=version.id,
            draft_snapshot=None,
            budget_limit=version.budget_limit,
            mode=WorkflowRunMode.REAL,
            triggered_by=triggered_by,
            payload=_checked_input(run_input),
            deadline_seconds=None,
            reply_conversation_id=None,
            causation=causation,
            source_artifact_id=source_artifact_id,
            source_version_number=source_version_number,
        )

    async def admit_call(
        self,
        ctx: Principal,
        workflow: Workflow,
        version: WorkflowVersion,
        *,
        run_input: dict[str, Any],
        causation: Causation,
        parent_node_run_id: UUID,
        retry_of_run_id: UUID | None = None,
    ) -> WorkflowRun:
        """Admit a run of `version` that a `workflow.run` step calls, as `ctx` - the
        calling run's principal - its first dispatch is queued in the step's own
        transaction. The step is woken when the run ends.

        Raises:
            WorkflowRunInputTooLargeError: `run_input` is over the size limit.
            WorkflowRunInputInvalidError: The called workflow declares fields
                `run_input` does not fit.
            WorkflowAdmissionQuotaError: As `start`.
        """
        graph = WorkflowGraph.model_validate(version.graph)
        call_entry = next(
            (node for node in entry_nodes(graph) if node.definition_id == WORKFLOW_CALL), None
        )
        if call_entry is not None:
            graph = entry_graph(graph, call_entry.id)
        payload = _checked_input(run_input)
        await _check_declared_input(graph, payload)
        await hold_subject(self.db, LockScope.WORKFLOW_FILE_BYTES, ctx.organization_id)
        await hold_subject(self.db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, ctx.organization_id)
        parent_step = await workflow_run_repo.get_node_run_by_id(self.db, parent_node_run_id)
        parent = (
            await workflow_run_repo.get_run_by_id_for_update(self.db, parent_step.workflow_run_id)
            if parent_step is not None
            else None
        )
        if parent is None or parent.organization_id != ctx.organization_id:
            raise WorkflowNotRunnableError(workflow_id=workflow.id)
        if WorkflowRunStatus(parent.status).is_terminal:
            raise WorkflowRunAlreadyTerminalError(run_id=parent.id, status=parent.status)
        available = await budget.unreserved(self.db, parent)
        if available is not None:
            # The calling step's own hold moves onto the called run, so it counts as free
            # to it; a sibling that began in between sees both until the step settles.
            calling = await workflow_run_repo.get_latest_attempt(
                self.db, node_run_id=parent_node_run_id
            )
            if (
                calling is not None
                and calling.status == NodeAttemptStatus.IN_FLIGHT.value
                and calling.reserved_usd is not None
            ):
                available += calling.reserved_usd
            if available <= 0:
                raise WorkflowBudgetHeldError(run_id=parent.id)
        child_budget = version.budget_limit
        if available is not None:
            child_budget = available if child_budget is None else min(available, child_budget)
        run, _entry = await self._admit(
            ctx,
            workflow,
            graph=graph,
            workflow_version_id=version.id,
            draft_snapshot=None,
            budget_limit=child_budget,
            mode=WorkflowRunMode.REAL,
            triggered_by=WorkflowRunTrigger.WORKFLOW_CALL,
            payload=payload,
            deadline_seconds=None,
            reply_conversation_id=None,
            source_conversation_id=parent.source_conversation_id,
            source_message_id=parent.source_message_id,
            has_chat_source=parent.has_chat_source,
            causation=causation,
            parent_node_run_id=parent_node_run_id,
            retry_of_run_id=retry_of_run_id,
            # Work done for a Project stays the Project's, and work done for a task is read
            # as the task is; the task's own runs are the caller's alone.
            project_id=parent.project_id,
            for_app_task=parent.for_app_task,
        )
        await staged_files_module.import_input_files(
            self.db, organization_id=run.organization_id, source_run_id=parent.id, target=run
        )
        if parent.deadline_at is not None and (
            run.deadline_at is None or parent.deadline_at < run.deadline_at
        ):
            run = await workflow_run_repo.update_run(
                self.db, run=run, update_data={"deadline_at": parent.deadline_at}
            )
        return run

    async def _admit(
        self,
        ctx: Principal,
        workflow: Workflow,
        *,
        graph: WorkflowGraph,
        workflow_version_id: UUID | None,
        draft_snapshot: dict[str, Any] | None,
        budget_limit: Decimal | None,
        mode: WorkflowRunMode,
        triggered_by: WorkflowRunTrigger,
        payload: dict[str, Any],
        deadline_seconds: int | None,
        reply_conversation_id: UUID | None,
        source_conversation_id: UUID | None = None,
        source_message_id: UUID | None = None,
        has_chat_source: bool = False,
        causation: Causation | None = None,
        retry_of_run_id: UUID | None = None,
        parent_node_run_id: UUID | None = None,
        public_origin: bool = False,
        impersonated: bool = False,
        source_artifact_id: UUID | None = None,
        source_version_number: int | None = None,
        tested_step_node_id: UUID | None = None,
        reused_node_ids: Sequence[str] | None = None,
        project_id: UUID | None = None,
        app_task_id: UUID | None = None,
        for_app_task: bool = False,
    ) -> tuple[WorkflowRun, UUID]:
        """One admitted run: its row, its references, its entry node and first outbox row.

        Every surface ends here, so a run started from the console, the API, a
        webhook, a schedule or the chat is the same row with the same
        governance - the admission quota, the pinned principal, the frozen input.
        The run is stored public when `public_origin` says so (a retry of a
        public run), when it came through an external door, or when a public
        run caused it.
        """
        principal = ctx
        await hold_subject(self.db, LockScope.WORKFLOW_FILE_BYTES, principal.organization_id)
        await hold_subject(
            self.db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, principal.organization_id
        )
        problems = await file_binding_problems(self.db, principal, graph)
        if problems:
            raise GraphValidationError(problems)
        # Charge this run's node work against the organization's and the caller's
        # outstanding-node-work ceilings before anything is written, so a caller
        # cannot start many wide graphs below the per-minute run limit and grow a
        # backlog on the shared runner that starves other tenants (#1907). A step
        # set aside never runs, so it reserves nothing.
        node_count = len(graph.nodes) - len(set_aside(graph))
        await admission.enforce_admission_quota(
            self.db,
            organization_id=principal.organization_id,
            principal_user_id=principal.subject_id,
            requested_node_count=node_count,
        )

        now = datetime.now(UTC)
        workflow_settings = StoredWorkflowSettings.model_validate(workflow.settings)
        await limits.enforce_workflow_limits(
            self.db,
            organization_id=principal.organization_id,
            workflow_id=workflow.id,
            settings=workflow_settings,
            mode=mode,
            now=now,
        )
        budget_limit = limits.run_budget(budget_limit, workflow_settings)
        if deadline_seconds is None:
            # Nothing that started the run named a deadline: the workflow's own.
            deadline_seconds = workflow_settings.default_deadline_seconds
        deadline_at = (
            now + timedelta(seconds=deadline_seconds) if deadline_seconds is not None else None
        )
        initial_bytes = sum(
            json_byte_size(value, limit=(1 << 63) - 1)
            for value in (payload, draft_snapshot)
            if value is not None
        )
        storage_scope = await admission.inline_storage_scope(
            self.db,
            organization_id=principal.organization_id,
            run_bytes=0,
            requested=initial_bytes,
        )
        if storage_scope is not None:
            raise WorkflowInlineStorageLimitError(
                scope=storage_scope,
                can_fit_when_idle=(
                    storage_scope == "organization"
                    and initial_bytes <= settings.WORKFLOW_ORG_MAX_INLINE_RESULT_BYTES
                ),
            )
        run = await workflow_run_repo.create_run(
            self.db,
            organization_id=principal.organization_id,
            workflow_id=workflow.id,
            workflow_version_id=workflow_version_id,
            draft_graph_snapshot=draft_snapshot,
            entry_node_id=graph.entry_node_id,
            tested_step_node_id=tested_step_node_id,
            reused_node_ids=reused_node_ids,
            mode=mode.value,
            triggered_by=triggered_by.value,
            source_artifact_id=source_artifact_id,
            source_version_number=source_version_number,
            project_id=project_id,
            app_task_id=app_task_id,
            for_app_task=for_app_task or app_task_id is not None,
            public_origin=(
                public_origin
                or principal.api_key_id is not None
                or triggered_by in dispatcher.PUBLIC_TRIGGERS
                or (causation is not None and causation.public_origin)
            ),
            # Asked here, on the request that admits the run: a worker and a spawned
            # task no longer know. A chain keeps it, and so does a retry.
            impersonated=(
                impersonated
                or current_impersonator() is not None
                or (causation is not None and causation.impersonated)
            ),
            execution_principal_user_id=principal.subject_id,
            execution_api_key_id=principal.api_key_id,
            key_scopes=(
                None
                if principal.key_scopes is None
                else sorted(scope.value for scope in principal.key_scopes)
            ),
            budget_limit=budget_limit,
            node_count=node_count,
            deadline_at=deadline_at,
            timezone=workflow_settings.timezone,
            root_run_id=causation.root_run_id if causation else None,
            causation_run_id=causation.causation_run_id if causation else None,
            visited_trigger_ids=causation.visited_trigger_ids if causation else [],
            depth=causation.depth if causation else 0,
            started_at=now,
            run_input=payload,
            inline_result_bytes=initial_bytes,
            reply_conversation_id=reply_conversation_id,
            source_conversation_id=source_conversation_id,
            source_message_id=source_message_id,
            has_chat_source=has_chat_source,
            retry_of_run_id=retry_of_run_id,
            parent_node_run_id=parent_node_run_id,
        )
        await self._record_resource_refs(run, graph)
        entry_node_run = await workflow_run_repo.create_node_run(
            self.db,
            organization_id=run.organization_id,
            workflow_run_id=run.id,
            node_instance_id=graph.entry_node_id,
            scope_path=[],
        )
        # The first dispatch's job commits with the run, so it starts the moment
        # the admitting transaction does.
        await dispatch_queue.queue_dispatch(self.db, run=run, node_run_id=entry_node_run.id)
        run = await workflow_run_repo.update_run(
            self.db, run=run, update_data={"status": WorkflowRunStatus.RUNNING.value}
        )
        await events.append(self.db, run=run, kind=events.EventKind.RUN_STARTED)
        return run, entry_node_run.id

    async def cancel(self, ctx: Principal, run_id: UUID) -> WorkflowRunRead:
        """Stop a run: no further node ever dispatches for it.

        Who may: the person who started the run, while they may still run its
        workflow (`workflows:run`), or anyone who may edit the workflow
        (`workflows:edit`). Holding `workflows:run` alone - a Member on an
        organization-visible workflow, a `use` grant - lets a caller start
        their own runs, not stop a colleague's.

        Closes everything the run had under way (`cleanup.stop_run_work`): every
        dispatch row and queued job, every pending approval request, the agent
        run each parked step waits on, and every live step, which becomes
        `cancelled`. A step whose attempt is executing at that moment settles
        on its own, and nothing follows from its result; one that is running an
        agent has that agent stopped by its worker (`agent_stop`). Every
        unfinished run it called, and every run those called, is cancelled the
        same way (`cleanup.stop_called_runs`).

        Raises:
            WorkflowRunNotFoundError: No such run, or this caller may not see
                it - the same answer either way.
            AuthorizationError: The caller may see the run but not cancel it.
            WorkflowRunAlreadyTerminalError: The run already ended.
        """
        # Authorized on an unlocked, scoped read before any row is locked: a
        # caller who may not see the run must not wait on - or hold - its
        # lock, which would tell a busy run from a missing one by timing.
        run = await workflow_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        workflow = (
            await self._reachable(ctx, run.workflow_id, Perm.WORKFLOWS_VIEW)
            if run is not None
            else None
        )
        if (
            run is None
            or workflow is None
            or (ctx.api_key_id is not None and not run.public_origin)
        ):
            raise WorkflowRunNotFoundError(run_id=run_id)
        if not await self._may_cancel(ctx, run, workflow):
            raise AuthorizationError(
                message="Only the person who started this run, or an editor of its "
                "workflow, may cancel it",
                details={"run_id": run.id},
            )
        # Scoped, not `get_run_by_id_for_update` - that lookup is for the
        # dispatcher and reconciler, which act on ids they already trust.
        run = await workflow_run_repo.get_run_for_update(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if run is None:
            raise WorkflowRunNotFoundError(run_id=run_id)
        if WorkflowRunStatus(run.status).is_terminal:
            raise WorkflowRunAlreadyTerminalError(run_id=run.id, status=run.status)

        ended_at = datetime.now(UTC)
        await cleanup.stop_run_work(self.db, run=run, now=ended_at)
        run = await workflow_run_repo.update_run(
            self.db,
            run=run,
            update_data={
                "status": WorkflowRunStatus.CANCELLED.value,
                "ended_at": ended_at,
                "paused_reason": None,
            },
        )
        await events.append(self.db, run=run, kind=events.EventKind.RUN_CANCELLED)
        await delivery.deliver_result(self.db, run=run)
        await cleanup.stop_called_runs(self.db, run=run, now=ended_at)
        return await self._read_detail(ctx, run, can_cancel=True)

    async def edit_reply_expectation(
        self, ctx: Principal, run_id: UUID, node_run_id: UUID, body: ReplyExpectationEdit
    ) -> ReplyExpectation:
        """Correct or pause a parked expectation under the step-resolution authority.

        Mailbox replacement is never inferred. `review_mailbox` explicitly accepts
        renewed consent on the same selected account; another account needs a new run.
        An executing check must finish before it can be corrected.
        """
        from app.services.mcp_connection import McpConnectionService
        from app.services.reply_expectation import store_expectation

        run, workflow = await self._load_with_workflow(ctx, run_id, Perm.WORKFLOWS_VIEW)
        if not await self._may_resolve(ctx, run, workflow):
            raise AuthorizationError(
                message="Only the run's principal or a workflow editor may correct its reply expectation"
            )
        await hold_subject(self.db, LockScope.WORKFLOW_FILE_BYTES, ctx.organization_id)
        await hold_subject(self.db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, ctx.organization_id)
        locked = await workflow_run_repo.get_run_for_update(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if locked is None:
            raise WorkflowRunNotFoundError(run_id=run_id)
        if WorkflowRunStatus(locked.status).is_terminal:
            raise WorkflowRunAlreadyTerminalError(run_id=locked.id, status=locked.status)
        step = await workflow_run_repo.get_node_run_by_id_for_update(self.db, node_run_id)
        if step is None or step.workflow_run_id != locked.id:
            raise WorkflowStepNotFoundError(node_run_id=node_run_id)
        graph = await dispatcher.resolve_graph(self.db, locked)
        actual = script_calls.configured_step(graph.node_by_id, step)
        if (
            actual is None
            or actual[0] != "flow.await_reply"
            or step.resume_payload is None
            or step.status not in (NodeRunStatus.WAITING.value, NodeRunStatus.NEEDS_ATTENTION.value)
            or body.deadline > step.created_at + timedelta(days=30)
        ):
            raise WorkflowStepNotResolvableError(
                run_id=run_id,
                node_run_id=node_run_id,
                reason="reply_not_parked_or_deadline_too_long",
            )
        expectation = ReplyExpectation.model_validate(step.resume_payload)
        generation = expectation.authorization_generation
        if body.review_mailbox:
            service = McpConnectionService(self.db)
            grant = await service.get_org_portal_grant(
                ctx, "google" if expectation.provider == "google" else "microsoft"
            )
            if grant is None or grant.id != expectation.connection_id or not grant.is_enabled:
                raise NotFoundError(message="The selected mailbox is unavailable")
            generation = grant.authorization_generation
        corrected = ReplyExpectation(
            **body.model_dump(exclude={"review_mailbox"}),
            provider=expectation.provider,
            connection_id=expectation.connection_id,
            authorization_generation=generation,
            mailbox=expectation.mailbox,
        )
        await store_expectation(self.db, run=locked, step=step, expectation=corrected)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="workflow.reply_expectation_updated",
            target_type="workflow_run",
            target_id=str(run_id),
            details={
                "node_run_id": str(node_run_id),
                "paused": corrected.paused,
                "review_mailbox": body.review_mailbox,
            },
        )
        if step.status == NodeRunStatus.WAITING.value:
            await dispatch_queue.wake_now(self.db, run=locked, node_run_id=step.id)
        return corrected

    async def resolve_step(
        self, ctx: Principal, run_id: UUID, node_run_id: UUID, body: WorkflowStepResolve
    ) -> WorkflowRunRead:
        """Decide what becomes of a step that needs attention, on the run it is in.

        Who may: as for `cancel` - the person who started the run, or an editor of its
        workflow - and for a test run, only an editor. Only this step is touched:
        sibling steps, approvals, timers and called runs go on as they were.

        The choices (`WorkflowStepResolve`): `run_again` queues the step for a new try;
        `use_error_route` treats it as failed and takes its error route; `fail_run`
        ends the run with the step marked failed; `use_late_result` takes the result
        the step reported after its try was given up on. The decision is recorded in
        the audit log with the step, the try and the choice - never the step's data.

        Raises:
            WorkflowRunNotFoundError: No such run, or this caller may not see it.
            WorkflowStepNotFoundError: No such step in this run.
            AuthorizationError: The caller may see the run but not resolve its steps.
            WorkflowRunAlreadyTerminalError: The run already ended.
            WorkflowStepNotResolvableError: The step does not need attention (a second
                click finds it already queued), has no error route, or has no late
                result.
        """
        # Authorized on an unlocked, scoped read, as `cancel` does, before any lock.
        run = await workflow_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        workflow = (
            await self._reachable(ctx, run.workflow_id, Perm.WORKFLOWS_VIEW)
            if run is not None
            else None
        )
        if (
            run is None
            or workflow is None
            or (ctx.api_key_id is not None and not run.public_origin)
        ):
            raise WorkflowRunNotFoundError(run_id=run_id)
        if not await self._may_resolve(ctx, run, workflow):
            raise AuthorizationError(
                message="Only the person who started this run, or an editor of its "
                "workflow, may resolve its steps",
                details={"run_id": run.id},
            )
        step = await workflow_run_repo.get_node_run_by_id(self.db, node_run_id)
        if step is None or step.workflow_run_id != run.id:
            raise WorkflowStepNotFoundError(node_run_id=node_run_id)

        # The order every settle takes: the organization locks, the run, then the step.
        await hold_subject(self.db, LockScope.WORKFLOW_FILE_BYTES, ctx.organization_id)
        await hold_subject(self.db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, ctx.organization_id)
        run = await workflow_run_repo.get_run_for_update(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if run is None:
            raise WorkflowRunNotFoundError(run_id=run_id)
        if WorkflowRunStatus(run.status).is_terminal:
            raise WorkflowRunAlreadyTerminalError(run_id=run.id, status=run.status)
        # Read again under the lock: a second click finds the step already queued.
        node_run = await workflow_run_repo.get_node_run_by_id_for_update(self.db, node_run_id)
        if node_run is None or node_run.status != NodeRunStatus.NEEDS_ATTENTION.value:
            raise WorkflowStepNotResolvableError(
                run_id=run.id, node_run_id=node_run_id, reason="not_needing_attention"
            )

        latest = await workflow_run_repo.get_latest_attempt(self.db, node_run_id=node_run.id)
        await dispatcher.resolve_needs_attention(
            self.db,
            run=run,
            node_run=node_run,
            latest=latest,
            choice=body.choice,
            now=datetime.now(UTC),
        )
        run = await refresh_run_status(self.db, run=run)
        # Last, after every row lock: the audit chain's own lock is taken after them.
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=run.organization_id,
            action="workflow_run.step_resolved",
            target_type="workflow_run",
            target_id=str(run.id),
            details={
                "node_run_id": str(node_run.id),
                "node_instance_id": str(node_run.node_instance_id),
                "attempt_no": latest.attempt_no if latest else 0,
                "choice": body.choice,
            },
        )
        return await self._read_detail(ctx, run, can_cancel=True)

    async def stop_step_agent(
        self, ctx: Principal, run_id: UUID, node_run_id: UUID
    ) -> WorkflowRunRead:
        """Ask the worker running this step's agent to stop it. The run itself goes on.

        Who may: as for cancelling the run. Only the request is recorded here; the
        worker acts on it within seconds and settles the step (`agent_stop`): failed
        with `AGENT_STOPPED`, or needing attention when a call that may have acted was
        cut off. Also accepted on a run that has ended, whose step may still have an
        agent under way. Asking twice changes nothing.

        Raises:
            WorkflowRunNotFoundError: No such run, or this caller may not see it.
            AuthorizationError: The caller may see the run but not cancel it.
            WorkflowStepNotFoundError: The step is not one of this run's.
            WorkflowStepNotStoppableError: The step has no agent running.
        """
        run, workflow = await self._load_with_workflow(ctx, run_id, Perm.WORKFLOWS_VIEW)
        if not await self._may_cancel(ctx, run, workflow):
            raise AuthorizationError(
                message="Only the person who started this run, or an editor of its "
                "workflow, may stop its agents",
                details={"run_id": run.id},
            )
        # Run, then step: the order a settle takes, so one is never waited for in reverse.
        locked = await workflow_run_repo.get_run_for_update(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if locked is None:
            raise WorkflowRunNotFoundError(run_id=run_id)
        step = await workflow_run_repo.get_node_run_by_id_for_update(self.db, node_run_id)
        if step is None or step.workflow_run_id != locked.id:
            raise WorkflowStepNotFoundError(node_run_id=node_run_id)
        latest = await workflow_run_repo.get_latest_attempt(self.db, node_run_id=step.id)
        if (
            latest is None
            or latest.status != NodeAttemptStatus.IN_FLIGHT.value
            or latest.agent_run_id is None
        ):
            raise WorkflowStepNotStoppableError(run_id=locked.id, node_run_id=step.id)
        if latest.stop_requested_at is None:
            await workflow_run_repo.request_attempt_stop(
                self.db, attempt=latest, at=datetime.now(UTC)
            )
            await events.append(
                self.db,
                run=locked,
                kind=events.EventKind.NODE_STOP_REQUESTED,
                node_run_id=step.id,
                payload={"attempt_no": latest.attempt_no},
            )
            # Last, after every row lock: the audit chain's own lock is taken after them.
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=locked.organization_id,
                action="workflow_run.agent_stop_requested",
                target_type="workflow_run",
                target_id=str(locked.id),
                details={
                    "node_run_id": str(step.id),
                    "attempt_no": latest.attempt_no,
                    "agent_run_id": str(latest.agent_run_id),
                },
            )
        return await self._read_detail(
            ctx, locked, can_cancel=await self._may_resolve(ctx, locked, workflow)
        )

    async def notify_when_done(self, ctx: Principal, run_id: UUID) -> bool:
        """Tell the caller when their run `run_id` ends; `False` once it has ended.

        For an agent that stops waiting on a run it started: the person it acts for
        hears of the ending instead. Only the run's own principal is marked.
        """
        if ctx.user_id is None:
            return False
        return await workflow_run_repo.notify_principal_when_done(
            self.db, run_id=run_id, organization_id=ctx.organization_id, user_id=ctx.user_id
        )

    async def get(self, ctx: Principal, run_id: UUID) -> WorkflowRunRead:
        run, workflow = await self._load_with_workflow(ctx, run_id, Perm.WORKFLOWS_VIEW)
        return await self._read_detail(
            ctx, run, can_cancel=await self._may_resolve(ctx, run, workflow)
        )

    async def questions(self, ctx: Principal, run_id: UUID) -> WorkflowQuestions:
        """The open questions asked of this run's execution principal."""
        from app.services.workflow_execution import question_tree

        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)

        async def can_answer(current: WorkflowRun) -> bool:
            return await self._reachable(ctx, current.workflow_id, Perm.WORKFLOWS_RUN) is not None

        return await question_tree.read(
            self.db,
            ctx,
            run,
            load=lambda child_id: self._load(ctx, child_id, Perm.WORKFLOWS_VIEW),
            can_answer=can_answer,
        )

    async def list_waiting_questions(
        self, ctx: Principal, *, skip: int, limit: int
    ) -> WaitingWorkflowQuestionList:
        """List the signed-in person's questions without exposing the prompt or model state."""
        from app.workflows._registry import all_node_definitions

        if ctx.user_id is None or ctx.api_key_id is not None or ctx.key_scopes is not None:
            return WaitingWorkflowQuestionList(items=[], total=0)
        user_id = ctx.user_id

        principal = ctx

        async def product_scope(
            perm: Perm, minimum_level: GrantLevel
        ) -> workflow_run_repo.WorkflowScope:
            # RUN/EDIT are product narrowing (answer / test-run), not list-view reach.
            scope = PrincipalService.scope_for(ctx, perm)
            granted: Sequence[UUID] = ()
            if scope is not Scope.ALL:
                granted = await resource_grant_repo.list_shared_ids(
                    self.db,
                    organization_id=ctx.organization_id,
                    subject_user_id=user_id,
                    resource_type=WORKFLOW.key,
                    minimum_level=minimum_level,
                )
            return scope, granted

        view_q = workflow_repo.listing_select(organization_id=ctx.organization_id)
        view_q = await AuthorizationService(self.db).filter_query(
            principal, Action.WORKFLOWS_VIEW, view_q
        )
        view_ids = view_q.with_only_columns(Workflow.id)

        now = datetime.now(UTC)
        rows, total = await workflow_run_repo.waiting_question_steps(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            view_ids=view_ids,
            run=await product_scope(Perm.WORKFLOWS_RUN, GrantLevel.USE),
            edit=await product_scope(Perm.WORKFLOWS_EDIT, GrantLevel.EDIT),
            task_reader=await self._task_reader(ctx),
            now=now,
            asked_since=now - timedelta(hours=settings.QUESTION_EXPIRY_HOURS),
            skip=skip,
            limit=limit,
        )
        if not rows:
            return WaitingWorkflowQuestionList(items=[], total=total)
        names: dict[tuple[str | None, int | None], str] = {
            (definition.id, definition.version): definition.name
            for definition in all_node_definitions()
        }
        return WaitingWorkflowQuestionList(
            items=[
                WaitingWorkflowQuestion(
                    workflow_id=row.workflow_id,
                    workflow_run_id=row.workflow_run_id,
                    node_run_id=row.node_run_id,
                    workflow_name=row.workflow_name,
                    node_name=row.node_label
                    or names.get((row.definition_id, row.definition_version)),
                    asked_at=row.asked_at,
                )
                for row in rows
            ],
            total=total,
        )

    async def answer_questions(
        self,
        ctx: Principal,
        run_id: UUID,
        node_run_id: UUID,
        responses: QuestionResponses,
    ) -> WorkflowRunRead:
        """Record an answer and queue the same agent step, without executing it here.

        Only the signed-in execution principal may answer. The queued continuation
        rechecks workflow authority, its deadline and its remaining budget.
        """
        from app.services.workflow_execution import questions

        run = await self._load(ctx, run_id, Perm.WORKFLOWS_RUN)
        if (
            ctx.user_id is None
            or ctx.api_key_id is not None
            or run.execution_principal_user_id != ctx.user_id
            or run.public_origin
        ):
            raise AuthorizationError(
                message="Only the person this workflow asked may answer",
                details={"run_id": run_id},
            )
        locked = await workflow_run_repo.get_run_for_update(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if locked is None:
            raise WorkflowRunNotFoundError(run_id=run_id)
        if WorkflowRunStatus(locked.status).is_terminal:
            raise WorkflowRunAlreadyTerminalError(run_id=run_id, status=locked.status)
        node = await workflow_run_repo.get_node_run_by_id_for_update(self.db, node_run_id)
        if node is None or node.workflow_run_id != locked.id:
            raise WorkflowStepNotFoundError(node_run_id=node_run_id)
        await questions.accept(self.db, ctx, run=locked, node=node, responses=responses)
        return await self._read_detail(ctx, locked, can_cancel=True)

    async def answer_agent_questions(
        self,
        ctx: Principal,
        agent_run_id: UUID,
        responses: QuestionResponses,
    ) -> WorkflowRunRead | None:
        """Route an existing question card back to its owning workflow, if any."""
        node = await workflow_run_repo.find_node_run_for_agent_run(
            self.db, agent_run_id, organization_id=ctx.organization_id
        )
        if node is None:
            return None
        return await self.answer_questions(ctx, node.workflow_run_id, node.id, responses)

    async def list(
        self,
        ctx: Principal,
        *,
        workflow_id: UUID | None = None,
        filters: WorkflowRunFilters | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> WorkflowRunList:
        """Runs in this caller's organization, optionally narrowed to one workflow
        and by `filters`, newest first.

        If `workflow_id` is given, it is checked the same way `get` checks a
        single run's - a 404 rather than an empty page for a workflow the
        caller cannot reach, so this cannot be used to probe which workflow
        ids exist. Otherwise, narrowed to the workflows this caller may see at
        all - their own, organization-visible ones and those shared with them,
        exactly what `GET /workflows` lists - so a role scoped to what it can
        see does not see every other workflow's run history just because it
        asked for the unfiltered list. For a live row, `can_cancel` follows the
        cancel endpoint: a workflow editor or the execution principal with
        permission to run the workflow. Ended rows report false.
        """
        workflow: Workflow | None = None
        if workflow_id is not None:
            workflow = await self._authorize(ctx, workflow_id, Perm.WORKFLOWS_VIEW)
        q = workflow_run_repo.list_runs_select(
            organization_id=ctx.organization_id,
            workflow_id=workflow_id,
            filters=filters,
            public_only=ctx.api_key_id is not None,
            task_reader=await self._task_reader(ctx),
        )
        # Org keys (no person) keep product filters only — same as the former
        # path that left `visible_to_user_id` unset. Signed-in callers go through
        # `WORKFLOWS_VIEW` reach.
        if workflow_id is None and ctx.user_id is not None:
            q = await AuthorizationService(self.db).filter_query(ctx, Action.WORKFLOWS_VIEW, q)
        items, total = await workflow_run_repo.page_runs(self.db, q, skip=skip, limit=limit)
        causes = await self._causing_runs(ctx, items)
        cancellable = await self._cancellable_run_ids(ctx, items, workflow)
        return WorkflowRunList(
            items=[
                _read(item, can_cancel=item.id in cancellable, causing_run=causes.get(item.id))
                for item in items
            ],
            total=total,
        )

    async def _cancellable_run_ids(
        self, ctx: Principal, items: Sequence[WorkflowRun], workflow: Workflow | None
    ) -> set[UUID]:
        """Apply `_may_cancel`'s rule using one set of access decisions for the page."""
        live = [run for run in items if not WorkflowRunStatus(run.status).is_terminal]
        if not live:
            return set()
        authz = AuthorizationService(self.db)
        if workflow is not None:
            workflows = [workflow]
        else:
            workflows = await workflow_repo.get_by_ids(
                self.db,
                list({run.workflow_id for run in live}),
                organization_id=ctx.organization_id,
            )
            visible = await authz.accessible_ids(ctx, Action.WORKFLOWS_VIEW, workflows)
            workflows = [row for row in workflows if row.id in visible]

        editable = await authz.accessible_ids(ctx, Action.WORKFLOWS_EDIT, workflows)
        started = {
            run.workflow_id for run in live if run.execution_principal_user_id == ctx.user_id
        }
        runnable = await authz.accessible_ids(
            ctx,
            Action.WORKFLOWS_RUN,
            [row for row in workflows if row.id in started and row.id not in editable],
        )
        return {
            run.id
            for run in live
            if run.workflow_id in editable
            or (run.workflow_id in runnable and run.execution_principal_user_id == ctx.user_id)
        }

    async def _task_reader(self, ctx: Principal) -> TaskWorkReader:
        """Which App tasks' runs `ctx` reads, as `can_read_workflow_task` decides one run."""
        if PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return TaskWorkReader(every=True)
        if ctx.user_id is None or ctx.api_key_id is not None:
            return TaskWorkReader()
        principal = ctx
        projects_q = await AuthorizationService(self.db).filter_query(
            principal,
            Action.PROJECTS_VIEW,
            select(Project.id).where(Project.organization_id == ctx.organization_id),
        )
        project_ids = list((await self.db.execute(projects_q)).scalars().all())
        return TaskWorkReader(user_id=ctx.user_id, project_ids=project_ids)

    async def retry(self, ctx: Principal, run_id: UUID) -> WorkflowRunRead:
        """Run again what `run_id` ran - the same version or draft snapshot, the same
        input - reusing completed outputs without repeating their side effects.

        A loop resolves its items again, and a deciding step decides again.
        Resume links are generated for the new run, including calls from Python.

        Raises:
            WorkflowRunNotFoundError: No such run, or this caller may not see it.
            WorkflowRunNotRetryableError: The run did not fail, was not
                cancelled and did not run out of budget.
            AuthorizationError: The caller may see the run but not run its
                workflow - or, for a test run, not edit it - or the run was
                cancelled and the caller is neither the person who started it nor
                an editor of its workflow, so could not have cancelled it.
            WorkflowArchivedError: The workflow is archived.
            WorkflowNotRunnableError: The version the run ran no longer resolves.
            WorkflowAdmissionQuotaError: As `start`.
            NotFoundError: The linked App task is missing or cannot be continued.
        """
        original = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        if original.app_task_id is not None:
            from app.services.app_task import AppTaskService

            # Submitting a task locks the task before taking the file-byte lock.
            await AppTaskService(self.db).require_continuation(ctx, original.app_task_id)
        await hold_subject(self.db, LockScope.WORKFLOW_FILE_BYTES, ctx.organization_id)
        original = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        if original.status not in _RETRYABLE:
            raise WorkflowRunNotRetryableError(run_id=original.id, status=original.status)
        mode = WorkflowRunMode(original.mode)
        workflow = await self._reachable(ctx, original.workflow_id, Perm.WORKFLOWS_RUN)
        if workflow is None:
            raise AuthorizationError(message="You may not retry this run")
        if mode is WorkflowRunMode.TEST:
            principal = ctx
            decision = await AuthorizationService(self.db).authorize(
                principal,
                Action.WORKFLOWS_EDIT,
                WorkflowTarget(workflow_id=workflow.id, row=workflow),
            )
            if not decision.allowed:
                raise AuthorizationError(message="You may not retry this run")
        if original.status == WorkflowRunStatus.CANCELLED.value and not await self._may_cancel(
            ctx, original, workflow
        ):
            raise AuthorizationError(
                message="Only the person who started this run, or an editor of its "
                "workflow, may retry it after it was cancelled",
                details={"run_id": original.id},
            )
        if workflow.status == WorkflowStatus.ARCHIVED.value:
            raise WorkflowArchivedError(
                workflow_id=workflow.id, message="This workflow is archived and cannot be run"
            )
        try:
            graph = await dispatcher.resolve_graph(self.db, original)
        except WorkflowGraphUnresolvableError as exc:
            raise WorkflowNotRunnableError(workflow_id=workflow.id) from exc
        run, _entry = await self._admit(
            ctx,
            workflow,
            graph=graph,
            workflow_version_id=original.workflow_version_id,
            draft_snapshot=original.draft_graph_snapshot,
            budget_limit=original.budget_limit,
            mode=mode,
            triggered_by=WorkflowRunTrigger(original.triggered_by),
            payload=original.input,
            deadline_seconds=None,
            reply_conversation_id=None,
            source_conversation_id=original.source_conversation_id,
            source_message_id=original.source_message_id,
            has_chat_source=original.has_chat_source,
            retry_of_run_id=original.id,
            # A retry is a root of its own, so it keeps the run's flag, not
            # its chain's: a member retrying a public child from the console
            # still runs it with no person.
            public_origin=original.public_origin,
            impersonated=original.impersonated,
            source_artifact_id=original.source_artifact_id,
            source_version_number=original.source_version_number,
            tested_step_node_id=original.tested_step_node_id,
            reused_node_ids=original.reused_node_ids,
            project_id=original.project_id,
            app_task_id=original.app_task_id,
            for_app_task=original.for_app_task,
        )
        # The input names files the original was started with, which are its own.
        await staged_files_module.import_input_files(
            self.db, organization_id=run.organization_id, source_run_id=original.id, target=run
        )
        if original.app_task_id is not None:
            submission = await app_task_repo.submission_for_run(
                self.db,
                organization_id=run.organization_id,
                task_id=original.app_task_id,
                run_id=original.id,
            )
            if submission is not None:
                await app_task_repo.add_event(
                    self.db,
                    organization_id=run.organization_id,
                    task_id=original.app_task_id,
                    actor_user_id=ctx.user_id,
                    kind=AppTaskEventKind.SUBMITTED.value,
                    revision=submission.revision,
                    workflow_run_id=run.id,
                    details={**submission.details, "retry": True},
                )
        return _read(run)

    async def graph(self, ctx: Principal, run_id: UUID) -> WorkflowRunGraph:
        """The graph this run executes, loop scopes derived, as a run view draws it.

        Raises:
            WorkflowRunNotFoundError: No such run, or this caller may not see it.
            WorkflowGraphUnresolvableError: The version no longer resolves.
        """
        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        graph = await dispatcher.resolve_graph(self.db, run)
        return WorkflowRunGraph(graph=without_resolved_tools(graph).model_dump(mode="json"))

    async def node_runs(
        self,
        ctx: Principal,
        run_id: UUID,
        *,
        skip: int = 0,
        limit: int = 200,
        node_run_id: UUID | None = None,
    ) -> WorkflowNodeRunList:
        """Every step of a run, loop iterations included, with its tries, cost and error."""
        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        rows, total = await workflow_run_repo.list_node_runs_page(
            self.db,
            workflow_run_id=run.id,
            organization_id=ctx.organization_id,
            skip=skip,
            limit=limit,
            **({"node_run_id": node_run_id} if node_run_id is not None else {}),
        )
        attempts = await workflow_run_repo.list_attempts_of(
            self.db, node_run_ids=[row.id for row in rows]
        )
        by_run: dict[UUID, list[NodeAttempt]] = {}
        for attempt in attempts:
            by_run.setdefault(attempt.node_run_id, []).append(attempt)
        awaited: set[UUID] = set()
        if any(
            isinstance(row.resume_payload, dict) and row.resume_payload.get("kind") == "mail_reply"
            for row in rows
        ):
            graph = await dispatcher.resolve_graph(self.db, run)
            nodes = graph.node_by_id
            awaited = {
                row.id
                for row in rows
                if (actual := script_calls.configured_step(nodes, row)) is not None
                and actual[0] == "flow.await_reply"
            }
        decisions = {
            decision.node_run_id: decision
            for decision in await workflow_approval_repo.step_decisions(
                self.db,
                organization_id=ctx.organization_id,
                node_run_ids=[row.id for row in rows],
            )
        }
        versions = await agent_run_repo.version_numbers_of(
            self.db,
            organization_id=ctx.organization_id,
            run_ids={
                attempt.agent_run_id for attempt in attempts if attempt.agent_run_id is not None
            },
        )
        items = []
        for row in rows:
            read = node_run_read(row, by_run.get(row.id, []))
            if read.agent_run_id is not None:
                read.agent_version_number = versions.get(read.agent_run_id)
            if row.id in awaited and row.resume_payload is not None:
                read.reply_expectation = ReplyExpectation.model_validate(row.resume_payload)
            decision = decisions.get(row.id)
            if decision is not None:
                read.approval = WorkflowStepDecision(
                    status=WorkflowApprovalStatus(decision.status),
                    decided_at=decision.decided_at,
                    # Who decided names a member: a caller who may not list the
                    # members - a key scoped to workflows - reads the decision alone.
                    decided_by_name=decision.decided_by_name
                    if PrincipalService.holds(ctx, Perm.MEMBERS_VIEW)
                    else None,
                )
            items.append(read)
        return WorkflowNodeRunList(items=items, total=total)

    async def workflow_logs(
        self,
        ctx: Principal,
        workflow_id: UUID,
        *,
        filters: LogFilters,
        skip: int = 0,
        limit: int = 50,
    ) -> WorkflowLogEntryList:
        """A workflow's log, newest first, for a caller who may view the workflow. An
        organization key reads only the lines of runs it may see: the runs list's rule.

        Raises:
            NotFoundError: No such workflow, or this caller may not see it - the
                answer its runs list gives.
        """
        await self._authorize(ctx, workflow_id, Perm.WORKFLOWS_VIEW)
        rows, total = await workflow_log_repo.list_for_workflow(
            self.db,
            organization_id=ctx.organization_id,
            workflow_id=workflow_id,
            filters=filters,
            task_reader=await self._task_reader(ctx),
            public_only=ctx.api_key_id is not None,
            skip=skip,
            limit=limit,
        )
        return WorkflowLogEntryList(
            items=[WorkflowLogEntryRead.model_validate(row) for row in rows], total=total
        )

    async def workflow_log_summary(
        self,
        ctx: Principal,
        workflow_id: UUID,
        *,
        filters: LogFilters,
        days: int,
        tz: str = "UTC",
    ) -> WorkflowLogSummary:
        """A workflow's log counted per day of time zone `tz` (an IANA name) and outcome over
        the last `days` days, today included, for a caller who may view the workflow.
        `filters` narrows it as it narrows the listing, the App task runs the caller may
        not read left out alike; its time window is left to `days`.

        Raises:
            NotFoundError: No such workflow, or this caller may not see it.
        """
        await self._authorize(ctx, workflow_id, Perm.WORKFLOWS_VIEW)
        zone = ZoneInfo(tz)
        today = datetime.now(zone).date()
        first_day = today - timedelta(days=days - 1)
        rows = await workflow_log_repo.count_by_day(
            self.db,
            organization_id=ctx.organization_id,
            workflow_id=workflow_id,
            filters=filters,
            since=datetime.combine(first_day, time.min, tzinfo=zone),
            # Local midnight ending today: a row dated ahead of the clock is outside the window.
            until=datetime.combine(today + timedelta(days=1), time.min, tzinfo=zone),
            tz=tz,
            task_reader=await self._task_reader(ctx),
            public_only=ctx.api_key_id is not None,
        )
        by_day = {
            first_day + timedelta(days=offset): WorkflowLogDay(
                day=first_day + timedelta(days=offset)
            )
            for offset in range(days)
        }
        for row in rows:
            by_day[row.day].counts[row.outcome] = row.lines
        return WorkflowLogSummary(
            days=days, total=sum(row.lines for row in rows), by_day=list(by_day.values())
        )

    async def recent_logs(
        self, ctx: Principal, *, skip: int = 0, limit: int = 20
    ) -> WorkflowRecentLogs:
        """The newest real-run lines across every workflow this caller may view - exactly
        what `GET /workflows` lists - and how many lines each outcome left in the last 24
        hours. An organization key reads only the lines of public-origin runs."""
        principal = ctx
        authz = AuthorizationService(self.db)
        recent_q = await authz.filter_query(
            principal,
            Action.WORKFLOWS_VIEW,
            workflow_log_repo.list_recent_select(
                organization_id=ctx.organization_id,
                task_reader=await self._task_reader(ctx),
                public_only=ctx.api_key_id is not None,
            ),
        )
        rows = await workflow_log_repo.fetch_recent(self.db, recent_q, skip=skip, limit=limit)
        counts_q = await authz.filter_query(
            principal,
            Action.WORKFLOWS_VIEW,
            workflow_log_repo.count_recent_by_outcome_select(
                organization_id=ctx.organization_id,
                since=datetime.now(UTC) - timedelta(hours=24),
                public_only=ctx.api_key_id is not None,
            ),
        )
        counts = await workflow_log_repo.fetch_counts_by_outcome(self.db, counts_q)
        return WorkflowRecentLogs(
            items=[
                WorkflowRecentLogEntry(
                    **WorkflowLogEntryRead.model_validate(entry).model_dump(), workflow_name=name
                )
                for entry, name in rows
            ],
            counts=counts,
        )

    async def run_logs(
        self, ctx: Principal, run_id: UUID, *, skip: int = 0, limit: int = 200
    ) -> WorkflowLogEntryList:
        """The lines a run's steps wrote, oldest first, for a caller who may view the run."""
        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        rows, total = await workflow_log_repo.list_for_run(
            self.db, organization_id=ctx.organization_id, run_id=run.id, skip=skip, limit=limit
        )
        return WorkflowLogEntryList(
            items=[WorkflowLogEntryRead.model_validate(row) for row in rows], total=total
        )

    async def run_files(self, ctx: Principal, run_id: UUID) -> WorkflowFileList:
        """Every file this run made, for a caller who may view the run."""
        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        rows = await workflow_file_repo.list_for_run(
            self.db, workflow_run_id=run.id, organization_id=ctx.organization_id
        )
        return WorkflowFileList(items=[WorkflowFileRead.model_validate(row) for row in rows])

    async def run_file(self, ctx: Principal, run_id: UUID, file_id: UUID) -> WorkflowFile:
        """A file this run made or was started with, for a caller who may view the run.

        An imported App task file still requires access to the task that produced it.

        Raises:
            WorkflowRunNotFoundError: The run is missing or out of reach.
            NotFoundError: The run has no such file - a file of another run, of
                another organization, or none at all, answered alike.
        """
        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        row = await workflow_file_repo.get_for_run(
            self.db, file_id, organization_id=ctx.organization_id, workflow_run_id=run.id
        )
        if row is not None and row.workflow_run_id != run.id:
            producer = await workflow_run_repo.get_run(
                self.db, row.workflow_run_id, organization_id=ctx.organization_id
            )
            # A reference in another run must not widen the source App task's access.
            if producer is None or not await can_read_workflow_task(self.db, ctx, producer):
                row = None
        if row is None:
            raise NotFoundError(message="File not found", details={"file_id": str(file_id)})
        return row

    async def events_since(
        self, ctx: Principal, run_id: UUID, *, after: str | None, limit: int = 100
    ) -> WorkflowEventList:
        """Every event after `after` (a cursor from a previous call, or `None`
        for the whole history), oldest first - backfill and live tailing
        through the same call.
        """
        run = await self._load(ctx, run_id, Perm.WORKFLOWS_VIEW)
        after_seq = events.decode_cursor(after) if after is not None else None
        rows = await workflow_run_repo.list_events_since(
            self.db,
            workflow_run_id=run.id,
            organization_id=ctx.organization_id,
            after_seq=after_seq,
            limit=limit,
        )
        next_cursor = events.encode_cursor(rows[-1].seq) if rows else after
        return WorkflowEventList(
            items=[WorkflowEventRead.model_validate(row) for row in rows], next_cursor=next_cursor
        )

    async def _read_detail(
        self, ctx: Principal, run: WorkflowRun, *, can_cancel: bool
    ) -> WorkflowRunRead:
        causes = await self._causing_runs(ctx, [run])
        return _read(run, can_cancel=can_cancel, causing_run=causes.get(run.id))

    async def _causing_runs(
        self, ctx: Principal, runs: Sequence[WorkflowRun]
    ) -> dict[UUID, WorkflowCausingRun]:
        """Resolve source runs in a batch, under the same permissions as a direct read."""
        source_ids = {
            run.id: source_id for run in runs if (source_id := run.causation_run_id) is not None
        }
        if not source_ids:
            return {}
        workflows = await workflow_run_repo.workflows_for_runs(
            self.db,
            run_ids=set(source_ids.values()),
            organization_id=ctx.organization_id,
            public_only=ctx.api_key_id is not None,
        )
        principal = ctx
        visible = await AuthorizationService(self.db).accessible_ids(
            principal, Action.WORKFLOWS_VIEW, list(workflows.values())
        )
        return {
            run_id: WorkflowCausingRun(
                run_id=source_id, workflow_id=workflow.id, workflow_name=workflow.name
            )
            for run_id, source_id in source_ids.items()
            if (workflow := workflows.get(source_id)) is not None and workflow.id in visible
        }

    async def _reachable(self, ctx: Principal, workflow_id: UUID, perm: Perm) -> Workflow | None:
        """The workflow, if this caller may exercise `perm` on it; else `None`.

        A run's visibility mirrors its workflow's - there is no separate
        grant on a run - so authorizing a run action means resolving access
        to the workflow it belongs to, the same as `WorkflowRegistryService._load`.
        """
        workflow = await workflow_repo.get(
            self.db, workflow_id, organization_id=ctx.organization_id
        )
        action = action_for(WORKFLOW.key, perm)
        if workflow is None or action is None:
            return None
        principal = ctx
        decision = await AuthorizationService(self.db).authorize(
            principal, action, WorkflowTarget(workflow_id=workflow.id, row=workflow)
        )
        return workflow if decision.allowed else None

    async def _authorize(self, ctx: Principal, workflow_id: UUID, perm: Perm) -> Workflow:
        """`_reachable`, for a workflow id the caller supplied themselves."""
        workflow = await self._reachable(ctx, workflow_id, perm)
        if workflow is None:
            raise NotFoundError(message="Workflow not found", details={"workflow_id": workflow_id})
        return workflow

    async def _load(self, ctx: Principal, run_id: UUID, perm: Perm) -> WorkflowRun:
        """The run, if this caller may exercise `perm` on its workflow.

        A missing run and a run whose workflow the caller may not reach get
        the same `WorkflowRunNotFoundError`, naming only the id they asked
        for: telling them apart would confirm the run exists, and naming its
        workflow would hand out the id of a workflow they cannot see.
        """
        run, _workflow = await self._load_with_workflow(ctx, run_id, perm)
        return run

    async def _load_with_workflow(
        self, ctx: Principal, run_id: UUID, perm: Perm
    ) -> tuple[WorkflowRun, Workflow]:
        """`_load`, with the workflow it reached."""
        run = await workflow_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        workflow = (
            await self._reachable(ctx, run.workflow_id, perm)
            if run is not None and (ctx.api_key_id is None or run.public_origin)
            else None
        )
        if run is None or workflow is None or not await can_read_workflow_task(self.db, ctx, run):
            raise WorkflowRunNotFoundError(run_id=run_id)
        return run, workflow

    async def _may_cancel(self, ctx: Principal, run: WorkflowRun, workflow: Workflow) -> bool:
        principal = ctx
        authz = AuthorizationService(self.db)
        target = WorkflowTarget(workflow_id=workflow.id, row=workflow)
        edit = await authz.authorize(principal, Action.WORKFLOWS_EDIT, target)
        if edit.allowed:
            return True
        if run.execution_principal_user_id != ctx.user_id:
            return False
        run_access = await authz.authorize(principal, Action.WORKFLOWS_RUN, target)
        return run_access.allowed

    async def _may_resolve(self, ctx: Principal, run: WorkflowRun, workflow: Workflow) -> bool:
        """Who may cancel, and who may decide a step's fate: as `_may_cancel`, and for a
        test run only an editor."""
        if not await self._may_cancel(ctx, run, workflow):
            return False
        if WorkflowRunMode(run.mode) is not WorkflowRunMode.TEST:
            return True
        principal = ctx
        decision = await AuthorizationService(self.db).authorize(
            principal,
            Action.WORKFLOWS_EDIT,
            WorkflowTarget(workflow_id=workflow.id, row=workflow),
        )
        return decision.allowed

    async def _resolve_start_graph(
        self, workflow: Workflow, *, mode: WorkflowRunMode
    ) -> tuple[WorkflowGraph, UUID | None, dict[str, Any] | None, Decimal | None]:
        if mode is WorkflowRunMode.REAL:
            if workflow.current_version_id is None:
                raise WorkflowNotRunnableError(workflow_id=workflow.id)
            version = await workflow_repo.get_version(
                self.db, workflow.current_version_id, organization_id=workflow.organization_id
            )
            if version is None:
                raise WorkflowNotRunnableError(workflow_id=workflow.id)
            # A published version was already checked by `validate_graph` at
            # publish time and is frozen - re-validating it here would only
            # repeat work `WorkflowRegistryService.publish` already did.
            return (
                WorkflowGraph.model_validate(version.graph),
                version.id,
                None,
                version.budget_limit,
            )

        try:
            graph = WorkflowGraph.model_validate(workflow.draft_graph)
        except PydanticValidationError as exc:
            raise WorkflowNotRunnableError(workflow_id=workflow.id) from exc
        # Apply the global bounds before traversing even one branch of the draft.
        problems = graph_size_problems(graph)
        if problems:
            raise GraphValidationError(problems)
        return graph, None, None, None

    async def _record_resource_refs(self, run: WorkflowRun, graph: WorkflowGraph) -> None:
        """Record file and table bindings after admission rechecks file access."""
        for _field, ref in graph_file_refs(graph):
            await workflow_run_repo.create_resource_ref(
                self.db,
                organization_id=run.organization_id,
                workflow_run_id=run.id,
                kind=ResourceRefKind.FILE.value,
                ref=ref.model_dump(mode="json"),
            )
        for _field, ref in graph_table_refs(graph):
            await workflow_run_repo.create_resource_ref(
                self.db,
                organization_id=run.organization_id,
                workflow_run_id=run.id,
                kind=ResourceRefKind.TABLE.value,
                ref=ref.model_dump(mode="json"),
            )


__all__ = ["Causation", "WorkflowExecutionService", "node_run_read"]


def node_run_read(row: NodeRun, attempts: list[NodeAttempt]) -> WorkflowNodeRunRead:
    """One node run as the API shows it: its latest failure, and what its tries cost."""
    # An attempt with no retry guarantee is the dispatcher's own record - a loop
    # item's element, a loop's collected results - not a try at the step; nor is
    # one that parked, which the wake after it carries on as the same try.
    tries = [
        attempt
        for attempt in attempts
        if attempt.retry_guarantee is not None and (attempt.result or {}).get("status") != "waiting"
    ]
    failed = [attempt for attempt in tries if attempt.status == NodeAttemptStatus.FAILED.value]
    latest_error = failed[-1].result.get("error") if failed and failed[-1].result else None
    completed = [
        attempt.result
        for attempt in attempts
        if attempt.status == NodeAttemptStatus.COMPLETED.value and attempt.result is not None
    ]
    output = completed[-1].get("output") if completed else None
    # A late result is on offer only while the step still waits for a person; once it was
    # used, the dispatcher's own completed record follows the try it came from.
    late = (
        tries[-1].late_result
        if tries and row.status == NodeRunStatus.NEEDS_ATTENTION.value
        else None
    )
    late_output = late.get("output") if late is not None else None
    last = tries[-1] if tries else None
    last_status = NodeAttemptStatus(last.status) if last is not None else None
    if last is not None and any(
        attempt.retry_guarantee is None
        and attempt.attempt_no > last.attempt_no
        and attempt.status == NodeAttemptStatus.COMPLETED.value
        for attempt in attempts
    ):
        last_status = NodeAttemptStatus.COMPLETED
    return WorkflowNodeRunRead(
        id=row.id,
        node_instance_id=row.node_instance_id,
        # Call argument digests protect retry lineage and are internal, not
        # information about a secret or another input to expose to viewers.
        scope_path=[
            {key: value for key, value in scope.items() if key != "arguments_digest"}
            for scope in row.scope_path
        ],
        status=NodeRunStatus(row.status),
        waiting_reason=row.waiting_reason,
        waiting_agent_run_id=row.waiting_agent_run_id
        if row.status == NodeRunStatus.WAITING.value
        else None,
        stand_in=_STAND_IN.validate_python(last.stand_in) if last is not None else None,
        agent_run_id=next(
            (attempt.agent_run_id for attempt in reversed(attempts) if attempt.agent_run_id),
            None,
        ),
        attempts=len(tries),
        cost=float(sum((attempt.cost for attempt in attempts), Decimal(0))),
        error=latest_error,
        output=output if isinstance(output, dict) else None,
        last_attempt_status=last_status,
        stop_requested=last is not None
        and last_status is NodeAttemptStatus.IN_FLIGHT
        and last.stop_requested_at is not None,
        late_output=late_output if isinstance(late_output, dict) else None,
        started_at=row.started_at,
        ended_at=row.ended_at,
    )
