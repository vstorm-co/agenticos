"""Domain exceptions for workflow execution."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.core.exceptions import AppException
from app.core.field_errors import named_field_problems


class WorkflowRunNotFoundError(AppException):
    """No run with this id in this organization (404)."""

    message = "Workflow run not found"
    code = "WORKFLOW_RUN_NOT_FOUND"
    status_code = 404

    def __init__(self, *, run_id: UUID) -> None:
        super().__init__(details={"run_id": run_id})


class WorkflowAdmissionQuotaError(AppException):
    """Too much node work is already queued or running to admit another run (429).

    Not the per-minute run limit (`limit_workflow_run`): this bounds the node
    work one organization, and one caller within it, may hold on the shared
    runner at once, so repeated starts below the rate limit cannot grow a
    backlog that starves other tenants (#1907). `scope` names which ceiling was
    hit (`organization` or `principal`), or `workflow` for the workflow's own
    limit on runs under way at once. Retried once running work drains, so it
    is a 429 like the rate limit rather than a permanent refusal.
    """

    message = (
        "Too much workflow work is already in flight. "
        "Wait for running work to finish and try again."
    )
    code = "WORKFLOW_ADMISSION_QUOTA_EXCEEDED"
    status_code = 429

    def __init__(self, *, scope: str, limit: int, outstanding: int, requested: int) -> None:
        self.can_fit_when_idle = requested <= limit
        super().__init__(
            # The workflow's own limit is its editors' setting, and says so.
            message=(
                "This workflow already has as many runs under way as its settings allow. "
                "Try again once one ends."
                if scope == "workflow"
                else None
            ),
            details={
                "scope": scope,
                "limit": limit,
                "outstanding": outstanding,
                "requested": requested,
            },
        )


class WorkflowFileQuotaError(AppException):
    """A step's file would take a run or an organization past its stored-bytes ceiling (413).

    `scope` is `run` or `organization`. Not retried: the same bytes would pass the
    same ceiling again, so the step fails with `FILE_QUOTA_EXCEEDED`.
    """

    message = (
        "Storing this file would pass the workflow file storage limit. "
        "Delete old runs, or set a run retention on the workflows that make files, to free space."
    )
    code = "FILE_QUOTA_EXCEEDED"
    status_code = 413

    def __init__(self, *, scope: str, limit: int, stored: int, requested: int) -> None:
        super().__init__(
            details={"scope": scope, "limit": limit, "stored": stored, "requested": requested}
        )


class WorkflowBudgetReachedError(AppException):
    """The workflow's runs have spent its monthly budget, so no run starts (402).

    Counted over the calendar month in UTC, test runs included. Not retried: the
    refusal lifts when the month turns or the budget is raised, so a surface that
    starts runs on its own skips the start rather than queueing it.
    """

    message = "This workflow's monthly budget is spent. Raise it, or wait for the month to turn."
    code = "WORKFLOW_MONTHLY_BUDGET_REACHED"
    status_code = 402

    def __init__(self, *, budget: Decimal, spent: Decimal) -> None:
        super().__init__(details={"budget_usd": str(budget), "spent_usd": str(spent)})


class WorkflowArchivedError(AppException):
    """A write, or a new run, was attempted on an archived workflow (409)."""

    message = "This workflow is archived and cannot be edited"
    code = "WORKFLOW_ARCHIVED"
    status_code = 409

    def __init__(self, *, workflow_id: UUID, message: str | None = None) -> None:
        super().__init__(message=message, details={"workflow_id": workflow_id})


class WorkflowTriggerMismatchError(AppException):
    """The run was asked for through a door the live version's trigger is not (409).

    A workflow starts from one trigger, and only that trigger's surface starts
    its published version: a workflow that starts from a webhook is not run by
    hand, and one that starts from a chat message is not run from the API. A
    test run of the draft takes any trigger.
    """

    message = "This workflow does not start this way"
    code = "WORKFLOW_TRIGGER_MISMATCH"
    status_code = 409

    def __init__(self, *, workflow_id: UUID, trigger: str | None, door: str) -> None:
        super().__init__(details={"workflow_id": workflow_id, "trigger": trigger, "door": door})


class WorkflowNotRunnableError(AppException):
    """Nothing to run: no published version (`real`) or no draft graph (`test`) (409)."""

    message = "This workflow has no runnable graph"
    code = "WORKFLOW_NOT_RUNNABLE"
    status_code = 409

    def __init__(self, *, workflow_id: UUID) -> None:
        super().__init__(details={"workflow_id": workflow_id})


class WorkflowRunNotRetryableError(AppException):
    """Only a run that failed, was cancelled or ran out of budget is retried (409)."""

    message = "Only a run that failed, was cancelled or ran out of budget can be retried"
    code = "WORKFLOW_RUN_NOT_RETRYABLE"
    status_code = 409

    def __init__(self, *, run_id: UUID, status: str) -> None:
        super().__init__(details={"run_id": run_id, "status": status})


class WorkflowRunAlreadyTerminalError(AppException):
    """The run already ended; there is nothing left to cancel (409)."""

    message = "This run has already ended"
    code = "WORKFLOW_RUN_TERMINAL"
    status_code = 409

    def __init__(self, *, run_id: UUID, status: str) -> None:
        super().__init__(details={"run_id": run_id, "status": status})


class WorkflowStepNotFoundError(AppException):
    """No step with this id in this run (404)."""

    message = "Workflow step not found"
    code = "WORKFLOW_STEP_NOT_FOUND"
    status_code = 404

    def __init__(self, *, node_run_id: UUID) -> None:
        super().__init__(details={"node_run_id": node_run_id})


class WorkflowStepNotResolvableError(AppException):
    """The step cannot be resolved that way now (409).

    `reason` says why: the step is not (or no longer) waiting for a person, it has no
    `error` route to take, or no late result arrived to use.
    """

    message = "This step cannot be resolved that way"
    code = "WORKFLOW_STEP_NOT_RESOLVABLE"
    status_code = 409

    def __init__(
        self,
        *,
        run_id: UUID,
        node_run_id: UUID,
        reason: Literal[
            "not_needing_attention",
            "no_error_route",
            "no_late_result",
            "reply_not_parked_or_deadline_too_long",
        ],
    ) -> None:
        super().__init__(details={"run_id": run_id, "node_run_id": node_run_id, "reason": reason})


class WorkflowStepNotStoppableError(AppException):
    """The step has no agent running now, so there is nothing to stop (409)."""

    message = "This step is not running an agent"
    code = "WORKFLOW_STEP_NOT_STOPPABLE"
    status_code = 409

    def __init__(self, *, run_id: UUID, node_run_id: UUID) -> None:
        super().__init__(details={"run_id": run_id, "node_run_id": node_run_id})


class WorkflowBudgetHeldError(AppException):
    """Every part of the caller's budget that is left is held by steps still running (409).

    Not a refusal that lasts: the holds end when those steps settle, so the calling step
    waits and asks again rather than admitting a called run with nothing to spend.
    """

    message = "The rest of this run's budget is held by steps still running"
    code = "WORKFLOW_BUDGET_HELD"
    status_code = 409

    def __init__(self, *, run_id: UUID) -> None:
        super().__init__(details={"run_id": run_id})


class WorkflowDispatchRefusedError(AppException):
    """A node's dispatch can never succeed, however often it is retried.

    Raised while `dispatcher.begin_attempt` resolves a node's call, and never
    reaches a client: the dispatcher ends the run with `code` as its
    `WorkflowRun.error` code. Retrying would fail identically, and leaving the
    claim in place would have `workflow-reconcile` resubmit it for ever.
    """

    message = "This node can never be dispatched"
    code = "DISPATCH_REFUSED"


class ScriptActionUnavailableError(WorkflowDispatchRefusedError):
    """A configured action no longer passes its resource check at dispatch."""

    message = "The bound action or its resources are not available to this workflow run"
    code = "SCRIPT_ACTION_UNAVAILABLE"


class ScriptRetryUnsafeError(WorkflowDispatchRefusedError):
    """A new run cannot safely repeat or replace an earlier action call."""

    message = "The previous script call changed or its effect was not confirmed. Inspect the earlier run before starting a new one."
    code = "SCRIPT_ACTION_RETRY_UNSAFE"


class WorkflowGraphUnresolvableError(WorkflowDispatchRefusedError):
    """The run's graph, or the node a `NodeRun` names in it, no longer resolves."""

    message = "This run's graph no longer resolves"
    code = "GRAPH_UNRESOLVABLE"

    def __init__(self, *, run_id: UUID) -> None:
        super().__init__(details={"run_id": run_id})


class NodeDefinitionMissingError(WorkflowDispatchRefusedError):
    """The node's pinned `(id, version)` is not registered in this deployment."""

    message = "This node's definition is not registered in this deployment"
    code = "NODE_DEFINITION_MISSING"

    def __init__(self, *, node_id: str, version: int) -> None:
        super().__init__(details={"node_id": node_id, "version": version})


class NodeHandlerMissingError(WorkflowDispatchRefusedError):
    """The node's definition is registered without a handler to call."""

    message = "This node's definition has no handler to run"
    code = "NODE_HANDLER_MISSING"

    def __init__(self, *, node_id: str, version: int) -> None:
        super().__init__(details={"node_id": node_id, "version": version})


class InvalidBindingError(WorkflowDispatchRefusedError):
    """A bound value can never satisfy the target node's config or input schema.

    For a template, `field` and `placeholder` name the placeholder that resolved
    to nothing: the step it reads, by its name, and the path into its output.
    """

    message = "A bound value does not satisfy this node's input schema"
    code = "INVALID_BINDING"

    def __init__(
        self,
        *,
        node_instance_id: UUID,
        field: str | None = None,
        placeholder: str | None = None,
        expression_failed: bool = False,
    ) -> None:
        details: dict[str, object] = {"node_instance_id": node_instance_id}
        message = None
        if placeholder is not None:
            details |= {"field": field, "placeholder": placeholder}
            message = f"The template in {field} has nothing for {placeholder}"
        elif expression_failed:
            details["field"] = field
            message = f"The expression in {field} could not calculate a value"
        super().__init__(message=message, details=details)


class PrincipalRevokedError(WorkflowDispatchRefusedError):
    """The account a run acts as may no longer run its workflow."""

    message = "The account this run acts as can no longer run this workflow"
    code = "PRINCIPAL_REVOKED"

    def __init__(self) -> None:
        super().__init__(details={})


class WorkflowParentStoppedError(WorkflowDispatchRefusedError):
    """A called run cannot continue after an ancestor is cancelled."""

    message = "The calling workflow was cancelled or is no longer available"
    code = "PARENT_RUN_STOPPED"

    def __init__(self, *, run_id: UUID) -> None:
        super().__init__(details={"run_id": run_id})


class WorkflowInputValidationUnavailableError(AppException):
    """The isolated input validator could not return a trustworthy answer (503)."""

    message = "Workflow input validation is unavailable; retry in a moment"
    code = "WORKFLOW_INPUT_VALIDATION_UNAVAILABLE"
    status_code = 503

    def __init__(self, *, reason: Literal["not_started", "failed", "invalid_output"]) -> None:
        super().__init__(details={"reason": reason})


class WorkflowRunInputInvalidError(AppException):
    """The run's input does not fit its trigger's fields or JSON Schema contract (422).

    `details["fields"]` names rejected paths below the request's `input`, or
    `values` for a public form. The legacy `details["problems"]` list retains
    input-relative `{field, message, type}` entries for existing callers.
    """

    message = "The run's input does not fit this workflow's input contract"
    code = "WORKFLOW_RUN_INPUT_INVALID"
    status_code = 422

    def __init__(self, *, problems: list[dict[str, str]], root: str = "input") -> None:
        named = [
            (
                "" if problem["type"] == "json_invalid" else problem["field"],
                problem["message"],
            )
            for problem in problems
        ]
        super().__init__(
            details={"fields": named_field_problems(named, root=root), "problems": problems}
        )


class WorkflowInlineStorageLimitError(AppException):
    """Retained workflow payloads exhaust the run or organization allowance (429)."""

    message = (
        "Workflow storage allowance is exhausted; configure history retention or increase its limit"
    )
    code = "WORKFLOW_INLINE_STORAGE_LIMIT"
    status_code = 429

    def __init__(self, *, scope: str, can_fit_when_idle: bool = False) -> None:
        self.can_fit_when_idle = can_fit_when_idle
        super().__init__(details={"scope": scope})


class WorkflowRunInputTooLargeError(AppException):
    """The payload a run was started with is larger than the deployment allows (413)."""

    message = "The run's input is too large"
    code = "WORKFLOW_RUN_INPUT_TOO_LARGE"
    status_code = 413

    def __init__(self, *, limit: int, size: int) -> None:
        super().__init__(details={"limit_bytes": limit, "size_bytes": size})


class WorkflowNotWaitingError(AppException):
    """Nothing in the run waits for a call to its resume link now (409).

    Before a Wait step waiting for one is reached, after it went on - an earlier
    call woke it, or its time ran out - or once the run has ended. The caller may
    try again later only in the first case, which it can tell from its own flow.
    """

    message = "Nothing in this workflow run is waiting for a call"
    code = "WORKFLOW_NOT_WAITING"
    status_code = 409

    def __init__(self, *, run_id: UUID) -> None:
        super().__init__(details={"run_id": run_id})


class WorkflowWebhookUnansweredError(AppException):
    """A webhook's run ended badly before any step answered its sender (500).

    Only for a graph that answers its deliveries (`webhook.respond`): the sender
    is waiting for that answer, and a run that failed, was cancelled or ran out of
    budget first will never give one. A run that succeeded without reaching the
    step answers `202`, as a delivery to a graph without one does.
    """

    message = "The workflow run ended before it answered this webhook"
    code = "WORKFLOW_WEBHOOK_UNANSWERED"
    status_code = 500

    def __init__(self, *, run_id: UUID, status: str) -> None:
        super().__init__(details={"run_id": run_id, "status": status})
