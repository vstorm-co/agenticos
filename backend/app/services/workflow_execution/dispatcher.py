"""The dispatch tick: claim one outbox row, run one node attempt, advance the graph.

Three transactional phases around one that holds no transaction, each short,
so no database connection is ever held across a handler's own external call:

1. `claim` - the compare-and-swap that decides which worker, if any, owns
   this `NodeRun` right now. Its own transaction.
2. `begin_attempt` - loads the run, the graph and the node, resolves the
   node's config/input, and commits a `NodeAttempt` row `in_flight` *before*
   the handler is ever called. Its own transaction, and the row it writes is
   the one the reconciler needs to exist if the process dies in step 3.
3. The handler runs **outside any transaction** (`app.worker.tasks.
   workflow_tasks` is what actually calls it, between two `get_worker_db_context`
   blocks) - a long-running or hung external call must never hold a pooled
   connection idle. The worker renews the claim's lease meanwhile, each
   renewal a short transaction of its own (`renew_lease`).
4. `settle` - a third transaction: persists the attempt's terminal result,
   transitions the `NodeRun`, books the cost the handler reported, appends a
   `WorkflowEvent`, and - on `Completed` - advances the graph by creating the
   next `NodeRun`(s) and `DispatchOutbox` row(s) with a job for each
   (`dispatch_queue.queue_dispatch`), all in one commit. `DispatchOutbox` is a
   transactional outbox for exactly this reason: "the result is durable" and
   "the next step is scheduled" can never disagree.

Advancing is branch-aware (`_advance`): a node that branches names the port
it left by (`NodeDefinition.routes` - `logic.if`'s `true` or `false`), only
edges leaving that port are followed, and a node every one of whose incoming
edges is dead is recorded `skipped` without an attempt, which propagates the
skip down an untaken branch to the `logic.merge` that rejoins it. A node whose
policy routes its errors leaves by its `error` port when it fails for good, and
by its other ports only when it succeeds.

A `control.foreach` iterates its body one element at a time, each iteration in
its own scope path (`[..., {"loop_node_id", "index"}]`): the loop's handler
freezes the list into its first attempt, the dispatcher writes each iteration's
`loop.item` row already succeeded and advances from it, and the settle that ends
an iteration starts the next - or, after the last, collects every `loop.yield`
into the loop's output and advances the loop itself. Everything is decided under
the run's lock in the settle's own transaction, so a restart resumes at the
iteration that was next and never repeats one that ended.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, TypeGuard
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, JsonValue, RootModel
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import Perm
from app.db.locks import LockScope, hold_subject
from app.db.models.agent_run import RunStatus
from app.db.models.workflow_run import (
    DispatchOutbox,
    DispatchOutboxStatus,
    NodeAttempt,
    NodeAttemptStatus,
    NodeRun,
    NodeRunStatus,
    RetryGuarantee,
    WaitingReason,
    WorkflowRun,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.repositories import agent_run as agent_run_repo
from app.repositories import workflow as workflow_repo
from app.repositories import workflow_approval as workflow_approval_repo
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.workflow_run import StepChoice
from app.services.access import WORKFLOW
from app.services.authz import AuthorizationService, PrincipalService, WorkflowTarget, action_for
from app.services.authz.types import Principal
from app.services.workflow_execution import (
    admission,
    budget,
    channel_buttons,
    cleanup,
    context,
    delivery,
    dispatch_queue,
    events,
    failure,
    questions,
    quick_log,
    script_calls,
)
from app.services.workflow_execution.exceptions import (
    InvalidBindingError,
    NodeDefinitionMissingError,
    NodeHandlerMissingError,
    PrincipalRevokedError,
    ScriptActionUnavailableError,
    WorkflowDispatchRefusedError,
    WorkflowFileQuotaError,
    WorkflowGraphUnresolvableError,
    WorkflowParentStoppedError,
    WorkflowStepNotResolvableError,
)
from app.services.workflow_execution.run_status import refresh_run_status
from app.workflows import _registry
from app.workflows.contracts.definition import NodeDefinition, NodeHandler
from app.workflows.contracts.definition import RetryGuarantee as CallGuarantee
from app.workflows.contracts.io import (
    FileRef,
    LiteralValue,
    NodeOutputRef,
    RunSource,
    TableIORef,
    TemplateValue,
    filter_value_index,
    output_index,
    output_refs,
    target_path,
)
from app.workflows.contracts.payload import PayloadTooLarge, json_byte_size
from app.workflows.contracts.policy import ERROR_PORT, RetryPolicy
from app.workflows.contracts.results import (
    Completed,
    Failed,
    NodeResult,
    Uncertain,
    Waiting,
    WorkflowError,
)
from app.workflows.contracts.script import ScriptActionRequest, ScriptResume
from app.workflows.files import import_output_files
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.joins import JoinVerdict, WireState, evaluate_join
from app.workflows.graph.model import Edge, NodeInstance, WorkflowGraph, jsonb_value_fits
from app.workflows.graph.validate import (
    FOREACH,
    LOOP_ITEM,
    LOOP_YIELD,
    MERGE,
    derive_scopes,
    node_scope_map,
    owner_chain,
    set_aside,
)
from app.workflows.nodes import _expr
from app.workflows.nodes.control_foreach import (
    ForeachConfig,
    ForeachItemError,
    ForeachManifest,
    ForeachOutput,
)
from app.workflows.nodes.http_request import HttpRequestConfig
from app.workflows.nodes.logic_merge._handler import LogicMergeConfig, branch_keys
from app.workflows.nodes.loop_item import LoopItemOutput
from app.workflows.triggers import CHAT, WEBHOOK_RESPOND, entry_graph

if TYPE_CHECKING:
    from app.workflows.python_actions import ActionBinding

logger = logging.getLogger(__name__)

# The `NodeRun` statuses a claimed outbox row may still start an attempt for.
_DISPATCHABLE = frozenset(
    {NodeRunStatus.PENDING.value, NodeRunStatus.RUNNING.value, NodeRunStatus.WAITING.value}
)
# A step that is not done and not stopped: it still has something to do or to be decided.
_LIVE = frozenset(
    {
        NodeRunStatus.PENDING.value,
        NodeRunStatus.RUNNING.value,
        NodeRunStatus.WAITING.value,
        NodeRunStatus.NEEDS_ATTENTION.value,
    }
)
# A node that will not run again and did not end the run: it succeeded, was
# skipped, or failed through its `error` port (or, in a loop, under `collect`).
_SETTLED = frozenset(
    {NodeRunStatus.SUCCEEDED.value, NodeRunStatus.SKIPPED.value, NodeRunStatus.FAILED.value}
)

# The doors through which an outsider supplies a run's input while the run
# executes as the exposure's principal: anyone may post to a webhook, submit a
# form, write in a channel, email an inbox or comment on a watched repository. A
# channel message counts even from a linked sender - the run is the exposure's
# principal, not the sender - so the link gives it no person of its own.
PUBLIC_TRIGGERS = frozenset(
    {
        WorkflowRunTrigger.WEBHOOK,
        WorkflowRunTrigger.FORM,
        WorkflowRunTrigger.CHANNEL_MESSAGE,
        WorkflowRunTrigger.GMAIL,
        WorkflowRunTrigger.OUTLOOK,
        WorkflowRunTrigger.GITHUB,
    }
)

# What a step that answers the run re-states when a retry reuses it instead of running it.
_REPORTS: dict[str, Callable[[dict[str, Any]], None]] = {
    "core.output": context.report_run_output,
    WEBHOOK_RESPOND: context.report_webhook_response,
}

ScopePath = list[dict[str, Any]]


def _chat_source(run: WorkflowRun) -> context.ChatSource | None:
    """Refusal provenance, never an input binding or a reply destination."""
    if not run.has_chat_source and (
        run.source_conversation_id is None or run.source_message_id is None
    ):
        return None
    return context.ChatSource(run.source_conversation_id, run.source_message_id)


def _run_source(run: WorkflowRun) -> RunSource | None:
    """The page the run was started from, from the columns the server wrote at admission."""
    if run.source_artifact_id is None or run.source_version_number is None:
        return None
    return RunSource(page_id=run.source_artifact_id, version=run.source_version_number)


def _loop_of(scope_path: ScopePath) -> UUID | None:
    """The loop whose iteration `scope_path` names - `None` at the top level."""
    return UUID(scope_path[-1]["loop_node_id"]) if scope_path else None


def _source_path(node_id: UUID, scope_path: ScopePath, node_scope: dict[UUID, UUID]) -> ScopePath:
    """Where a binding's source ran, read from inside `scope_path`.

    Publishing only lets a node bind to its own scope or an enclosing one, so the
    source's path is the reader's, cut to the source's depth.
    """
    return scope_path[: len(owner_chain(node_id, node_scope))]


StandIn = Literal["disabled", "reused", "pinned", "failure"]
"""Why a step's handler only hands data on: it is switched off, a retry run reuses what
the step handed on, a test run uses pinned data, or a script forwards a known failure."""


@dataclass(frozen=True, slots=True)
class BegunAttempt:
    """Everything `settle` needs, carried across the handler call."""

    workflow_run_id: UUID
    node_run_id: UUID
    node_instance_id: UUID
    organization_id: UUID
    attempt_id: UUID
    attempt_no: int
    handler_config: BaseModel | None
    handler_input: BaseModel | None
    definition: NodeDefinition
    handler: NodeHandler
    dispatch_context: context.DispatchContext
    timeout_seconds: float | None
    retry_guarantee: CallGuarantee
    dispatch_token: UUID
    """The fencing token this attempt was dispatched under - `claim()`'s own
    `DispatchOutbox.claimed_by`, re-checked by `settle()` before it accepts
    this call's result. Carried across the handler call the same way the rest
    of this dataclass is, so a late settle can tell a reclaimed row from the
    one it actually still owns."""
    stands_in: StandIn | None = None
    """Why the handler is not the step's own, when it is not: `_ResolvedCall.stands_in`."""


@dataclass(frozen=True, slots=True)
class HandlerOutcome:
    """What one handler call produced: its result, and what it reported beside it."""

    result: NodeResult
    waiting_agent_run_id: UUID | None = None
    cost: Decimal = Decimal(0)
    cost_is_partial: bool = False
    run_output: dict[str, Any] | None = None
    webhook_response: dict[str, Any] | None = None


_STOPS_CALLED_RUNS = frozenset({WorkflowRunStatus.CANCELLED, WorkflowRunStatus.BUDGET_EXCEEDED})
"""How a caller ends that ends what it called: a failure leaves a called run to finish."""


async def claim(
    db: AsyncSession, *, node_run_id: UUID, lease_seconds: float | None = None
) -> DispatchOutbox | None:
    """Phase 1: try to own this node's dispatch row.

    Returns `None` when there was nothing claimable - the row was already
    claimed by a live lease, already `done`/`cancelled`, or not yet
    `available_at`. None of those is an error: the caller (`workflow_tasks.
    dispatch_node`) simply stops. The lease defaults to
    `WORKFLOW_DISPATCH_LEASE_SECONDS`, read at call time.
    """
    token = uuid4()
    seconds = settings.WORKFLOW_DISPATCH_LEASE_SECONDS if lease_seconds is None else lease_seconds
    return await workflow_run_repo.claim_outbox(
        db, node_run_id=node_run_id, token=token, lease_seconds=seconds
    )


async def renew_lease(db: AsyncSession, *, node_run_id: UUID, token: UUID) -> bool:
    """Extend the claim made with `token` on `node_run_id` by another full lease.

    Returns `False` once it is no longer that open claim - reclaimed, closed
    or cancelled - and then extends nothing.
    """
    return await workflow_run_repo.renew_lease(
        db,
        node_run_id=node_run_id,
        token=token,
        lease_seconds=settings.WORKFLOW_DISPATCH_LEASE_SECONDS,
    )


async def resolve_graph(db: AsyncSession, run: WorkflowRun) -> WorkflowGraph:
    """The graph this run executes - a published version, or a draft snapshot.

    Raises:
        WorkflowGraphUnresolvableError: The version no longer resolves, or the
            stored graph no longer validates.
    """
    raw: dict[str, Any] | None = run.draft_graph_snapshot
    if run.workflow_version_id is not None:
        version = await workflow_repo.get_version(
            db, run.workflow_version_id, organization_id=run.organization_id
        )
        raw = version.graph if version is not None else None
    if raw is None:
        raise WorkflowGraphUnresolvableError(run_id=run.id)
    try:
        graph = WorkflowGraph.model_validate(raw)
        if run.entry_node_id is not None:
            graph = entry_graph(graph, run.entry_node_id)
        return derive_scopes(graph)
    except (PydanticValidationError, GraphValidationError) as exc:
        raise WorkflowGraphUnresolvableError(run_id=run.id) from exc


async def _principal_context(db: AsyncSession, run: WorkflowRun) -> Principal:
    """The principal a node acts as, resolved and checked again at this dispatch.

    Who acts is `PrincipalService.for_workflow_dispatch`: the principal pinned at
    admission, re-checked against current state on every dispatch, because a parked
    node can wake days later - an account removed from the organization or
    deactivated, or a key revoked, since it started the run must not keep acting
    through it. Whether they may still run this workflow is checked here, the
    admission check repeated - `workflows:run`, and `workflows:edit` as well for a
    `test` run of an unpublished draft.

    Raises:
        PrincipalRevokedError: Any of the above no longer holds.
    """
    principal = await PrincipalService(db).for_workflow_dispatch(run)
    workflow = await workflow_repo.get(db, run.workflow_id, organization_id=run.organization_id)
    if workflow is None:
        raise PrincipalRevokedError()
    authz = AuthorizationService(db)
    required = [Perm.WORKFLOWS_RUN]
    if run.mode == WorkflowRunMode.TEST.value:
        required.append(Perm.WORKFLOWS_EDIT)
    for perm in required:
        action = action_for(WORKFLOW.key, perm)
        if action is None:
            raise PrincipalRevokedError()
        decision = await authz.authorize(
            principal, action, WorkflowTarget(workflow_id=workflow.id, row=workflow)
        )
        if not decision.allowed:
            raise PrincipalRevokedError()
    parent_node_id = run.parent_node_run_id
    visited = {run.id}
    while parent_node_id is not None:
        step = await workflow_run_repo.get_node_run_by_id(db, parent_node_id)
        parent = (
            await workflow_run_repo.get_run(
                db, step.workflow_run_id, organization_id=run.organization_id
            )
            if step is not None
            else None
        )
        if (
            parent is None
            or parent.id in visited
            or WorkflowRunStatus(parent.status) in _STOPS_CALLED_RUNS
        ):
            raise WorkflowParentStoppedError(run_id=run.id)
        ancestor_workflow = await workflow_repo.get(
            db, parent.workflow_id, organization_id=run.organization_id
        )
        ancestor_permissions = [Perm.WORKFLOWS_RUN]
        if parent.mode == WorkflowRunMode.TEST.value:
            ancestor_permissions.append(Perm.WORKFLOWS_EDIT)
        if ancestor_workflow is None:
            raise WorkflowParentStoppedError(run_id=run.id)
        for permission in ancestor_permissions:
            action = action_for(WORKFLOW.key, permission)
            if action is None:
                raise WorkflowParentStoppedError(run_id=run.id)
            decision = await authz.authorize(
                principal,
                action,
                WorkflowTarget(workflow_id=ancestor_workflow.id, row=ancestor_workflow),
            )
            if not decision.allowed:
                raise WorkflowParentStoppedError(run_id=run.id)
        visited.add(parent.id)
        parent_node_id = parent.parent_node_run_id
    return principal


def idempotency_key(
    *, organization_id: UUID, workflow_run_id: UUID, node_instance_id: UUID, scope_path: list[Any]
) -> str:
    """Stable across attempts of the same logical operation, distinct across
    loop iterations - what a node with `retry_guarantee="idempotent"` sends
    as its own call's dedup header.
    """
    scope = json.dumps(scope_path, sort_keys=True, separators=(",", ":"))
    return f"{organization_id}:{workflow_run_id}:{node_instance_id}:{scope}"


def _field_owner(definition: NodeDefinition, field_name: str) -> str | None:
    """Whether `field_name` belongs to the input schema or the config schema.

    Mirrors `app.workflows.graph.validate._field_type`'s own precedence
    (input checked before config) so a binding resolves to the same schema
    at dispatch time that publish-time validation checked it against.
    """
    if definition.input_schema is not None and field_name in definition.input_schema.model_fields:
        return "input"
    if definition.config_schema is not None and field_name in definition.config_schema.model_fields:
        return "config"
    return None


def _read_output(ref: NodeOutputRef, outputs: dict[UUID, dict[str, Any] | None]) -> Any:
    """What `ref` names in the stored result of its node.

    On a node's `error` port it reads the error the node failed with; on any other
    port, the output it completed with. Publishing keeps each to its own path, so
    the other half is simply absent.
    """
    stored = outputs.get(ref.node_id) or {}
    wanted = "failed" if ref.port == ERROR_PORT else "completed"
    value: Any = stored.get("error" if wanted == "failed" else "output")
    if stored.get("status") != wanted:
        value = None
    for part in ref.field_path:
        # A missing row follows the same contract as a missing object field.
        if isinstance(value, (list, tuple)):
            index = output_index(part)
            value = value[index] if index is not None and index < len(value) else None
        else:
            value = value.get(part) if isinstance(value, dict) else None
    return _expr.evaluate(ref.expression, value) if ref.expression is not None else value


def _placeholder_text(value: Any) -> str:
    """A template placeholder's value as text: itself for a string, JSON for anything else."""
    return (
        value
        if isinstance(value, str)
        else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    )


def _resolve_source(
    source: FileRef | TableIORef | NodeOutputRef | LiteralValue,
    outputs: dict[UUID, dict[str, Any] | None],
) -> Any:
    """A binding's value, from the stored result of each source node."""
    if isinstance(source, LiteralValue):
        return source.value
    if isinstance(source, NodeOutputRef):
        return _read_output(source, outputs)
    if isinstance(source, FileRef | TableIORef):
        return source.model_dump(mode="json")
    raise TypeError(f"Unknown binding source: {source!r}")


def _render_template(
    template: TemplateValue,
    outputs: dict[UUID, dict[str, Any] | None],
    *,
    graph: WorkflowGraph,
    node_id: UUID,
    field: str,
) -> str:
    """A template's text, each placeholder replaced by its value.

    Raises:
        InvalidBindingError: A placeholder resolved to nothing.
    """
    text: list[str] = []
    for part in template.parts:
        if isinstance(part, str):
            text.append(part)
            continue
        value = _read_output(part, outputs)
        if value is None:
            source_node = graph.node_by_id[part.node_id]
            raise InvalidBindingError(
                node_instance_id=node_id,
                field=field,
                placeholder=".".join(
                    (source_node.label or source_node.definition_id, *part.field_path)
                ),
            )
        text.append(_placeholder_text(value))
    return "".join(text)


def _resolve_io(
    graph: WorkflowGraph,
    node: NodeInstance,
    definition: NodeDefinition,
    *,
    outputs: dict[UUID, dict[str, Any] | None],
) -> tuple[BaseModel | None, BaseModel | None]:
    """The `(config, input)` a node's handler is called with.

    `node.config` is the base; a binding targeting a config field overrides
    it. Input has no base at all - a node with nothing bound to any input
    field is called with `handler_input=None`, exactly like a graph with no
    bindings at all today (`debug.echo`'s own smoke case).
    """
    config_overrides: dict[str, Any] = {}
    input_values: dict[str, Any] = {}
    for binding in graph.bindings:
        if binding.target_node_id != node.id:
            continue
        try:
            value = (
                _render_template(
                    binding.source,
                    outputs,
                    graph=graph,
                    node_id=node.id,
                    field=binding.target_field,
                )
                if isinstance(binding.source, TemplateValue)
                else _resolve_source(binding.source, outputs)
            )
        except _expr.ExpressionError as exc:
            raise InvalidBindingError(
                node_instance_id=node.id, field=binding.target_field, expression_failed=True
            ) from exc
        row = filter_value_index(definition.id, binding.target_field)
        if row is not None:
            # Copy on write. Different iterations share the saved graph, never their operands.
            filters = config_overrides.get("filters", node.config.get("filters"))
            if (
                value is None
                or not isinstance(filters, list)
                or row >= len(filters)
                or not isinstance(filters[row], dict)
            ):
                raise InvalidBindingError(node_instance_id=node.id, field=binding.target_field)
            updated = list(filters)
            updated[row] = {**filters[row], "value": value}
            config_overrides["filters"] = updated
            continue
        field, key = target_path(binding.target_field)
        # No owner cannot happen for a published graph - rule 9
        # (`_binding_target_field_problems`) already refused it at publish.
        values = {"input": input_values, "config": config_overrides}.get(
            _field_owner(definition, field) or ""
        )
        if values is not None and key is None:
            values[field] = value
        elif values is not None:
            # One key of an open object; publish refused binding it whole as well.
            values.setdefault(field, {})[key] = value

    config_obj = None
    if definition.config_schema is not None:
        config_obj = definition.config_schema.model_validate({**node.config, **config_overrides})
    input_obj = None
    if definition.input_schema is not None and input_values:
        input_obj = definition.input_schema.model_validate(input_values)
    return config_obj, input_obj


async def _completed_outputs(
    db: AsyncSession,
    *,
    workflow_run_id: UUID,
    node_ids: set[UUID],
    scope_path: ScopePath,
    node_scope: dict[UUID, UUID],
) -> dict[UUID, dict[str, Any] | None]:
    """The stored result of each named node, for `NodeOutputRef` binding sources.

    Looked up in the scope each source ran in - the reader's own iteration, or
    an enclosing one (`_source_path`). A skipped source has no stored result and
    reads as `None`, which a publish-valid graph never binds to: rule 4 only lets
    a node bind to what must precede it - what dominates it, and every leg of a
    parallel group before the join waiting for them all - and none of those can
    have been skipped by the time the node runs.
    """
    outputs: dict[UUID, dict[str, Any] | None] = {}
    for node_id in node_ids:
        source_run = await workflow_run_repo.get_node_run_by_identity(
            db,
            workflow_run_id=workflow_run_id,
            node_instance_id=node_id,
            scope_path=_source_path(node_id, scope_path, node_scope),
        )
        if source_run is None:
            outputs[node_id] = None
            continue
        latest = await workflow_run_repo.get_latest_attempt(db, node_run_id=source_run.id)
        outputs[node_id] = latest.result if latest is not None else None
    return outputs


class SkippedStep(BaseModel):
    """What a switched-off step hands on: that it was skipped, and nothing else."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    skipped: Literal[True] = True


async def _skip(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    return Completed[SkippedStep](output=SkippedStep())


class KnownOutput(RootModel[dict[str, Any]]):
    """Data handed on as a step's output without running it: pinned, or reused by a retry."""


def _handing_on(
    data: dict[str, Any], report: Callable[[dict[str, Any]], None] | None = None
) -> NodeHandler:
    """A handler that hands `data` on; `report` re-states it to the run, for a step that
    answers it (Output, Respond to webhook) when a retry reuses the step."""

    async def hand_on(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
        if report is not None:
            report(data)
        return Completed[KnownOutput](output=KnownOutput(data))

    return hand_on


async def _reused_output(
    db: AsyncSession, *, run: WorkflowRun, original_run_id: UUID, node_run: NodeRun
) -> dict[str, Any] | None:
    """What this step handed on in the original run, if it succeeded there.

    Matched by the step and its loop iteration, so a loop run again reuses each
    item's steps that had succeeded.
    """
    original = await workflow_run_repo.get_node_run_by_identity(
        db,
        workflow_run_id=original_run_id,
        node_instance_id=node_run.node_instance_id,
        scope_path=node_run.scope_path,
    )
    if original is None or original.status != NodeRunStatus.SUCCEEDED.value:
        return None
    latest = await workflow_run_repo.get_latest_attempt(db, node_run_id=original.id)
    output = latest.result.get("output") if latest is not None and latest.result else None
    if not isinstance(output, dict):
        raise InvalidBindingError(node_instance_id=node_run.node_instance_id, field="retry_output")
    await import_output_files(
        db,
        organization_id=run.organization_id,
        source_run_id=original_run_id,
        target_run_id=run.id,
        output=output,
        node_instance_id=node_run.node_instance_id,
    )
    return output


@dataclass(frozen=True, slots=True)
class _ResolvedCall:
    """Everything a node's call needs that the run's own rows decide."""

    graph: WorkflowGraph
    node: NodeInstance
    definition: NodeDefinition
    handler: NodeHandler
    config: BaseModel | None
    input: BaseModel | None
    arrived_output: dict[str, Any] | None
    stands_in: StandIn | None = None
    arrived_branches: dict[str, dict[str, Any] | None] | None = None
    script_resume: ScriptResume | None = None

    @classmethod
    def failed(
        cls,
        graph: WorkflowGraph,
        node: NodeInstance,
        definition: NodeDefinition,
        error: WorkflowError,
        *,
        effect_not_started: bool = False,
    ) -> _ResolvedCall:
        """Record and route a failure already known without invoking the action."""

        async def hand_on_error(_config: BaseModel | None, _input: BaseModel | None) -> NodeResult:
            return Failed(error=error, effect_not_started=effect_not_started)

        return cls(graph, node, definition, hand_on_error, None, None, None, stands_in="failure")


def _script_binding(node: NodeInstance, alias: str) -> ActionBinding:
    # Import after the node registry has finished loading its builtins.
    from app.workflows.python_actions import PYTHON_ACTIONS, PythonActionsConfig

    if node.definition_id != PYTHON_ACTIONS:
        raise InvalidBindingError(node_instance_id=node.id, field="actions")
    try:
        binding = PythonActionsConfig.model_validate(node.config).action(alias)
    except ValueError as exc:
        raise InvalidBindingError(node_instance_id=node.id, field="actions") from exc
    if binding is None:
        raise InvalidBindingError(node_instance_id=node.id, field="actions") from KeyError(alias)
    return binding


async def _script_action_call(
    db: AsyncSession,
    run: WorkflowRun,
    child: NodeRun,
    graph: WorkflowGraph,
    node: NodeInstance,
    alias: str,
    auth: Principal,
) -> _ResolvedCall:
    binding = _script_binding(node, alias)
    definition = binding.definition()
    handler = definition.handler
    assert handler is not None  # ActionBinding.definition() only returns callable definitions.
    try:
        request = await script_calls.pending_request(db, run, child)
    except PydanticValidationError as exc:
        raise InvalidBindingError(node_instance_id=node.id, field="action_checkpoint") from exc
    invalid_inputs = False
    try:
        config, values = binding.resolve_call(request.inputs)
    except ValueError:
        # The author/runtime supplies these arguments. Their validation may fail
        # normally, but a revoked grant on the configured action still ends the run.
        config, values = binding.binding_config(), None
        invalid_inputs = True
    if config is not None and definition.resource_check is not None:
        if await definition.resource_check(db, auth, config):
            raise ScriptActionUnavailableError(details={"action": alias})
        if binding.direct and run.workflow_version_id is not None:
            version = await workflow_repo.get_version(
                db, run.workflow_version_id, organization_id=run.organization_id
            )
            publisher_id = version.published_by_user_id if version is not None else None
            if publisher_id != auth.user_id or binding.publisher_key_scopes is not None:
                publisher_principal = (
                    await PrincipalService(db).for_member(
                        organization_id=run.organization_id, user_id=publisher_id
                    )
                    if publisher_id is not None
                    else None
                )
                publisher = (
                    None
                    if publisher_principal is None
                    else replace(publisher_principal, key_scopes=binding.publisher_key_scopes)
                )
                if publisher is None or await definition.resource_check(db, publisher, config):
                    raise ScriptActionUnavailableError(details={"action": alias})
    if invalid_inputs:
        return _ResolvedCall.failed(
            graph,
            node,
            definition,
            WorkflowError(
                code="INVALID_BINDING",
                message="The script call arguments do not match the action's inputs or configuration",
                details={"action": alias},
            ),
            effect_not_started=True,
        )
    # workflow.run owns recovery of its original child. A GET is read-only;
    # a keyed write is not: its deduplication key changes in a new run.
    read_only_http = isinstance(config, HttpRequestConfig) and config.method == "GET"
    unknown_write = (
        definition.effect_kind == "write" and definition.id != "workflow.run" and not read_only_http
    )
    known = await script_calls.retry_output(
        db,
        run,
        child,
        writes=unknown_write,
        reuse_result=definition.id != "flow.resume_link",
        can_recompute=read_only_http or definition.effect_kind == "pure",
    )
    return _ResolvedCall(
        graph,
        node,
        definition,
        handler if known is None else _handing_on(known),
        config,
        values,
        None,
        stands_in=None if known is None else "reused",
    )


async def _resolve_call(
    db: AsyncSession, *, run: WorkflowRun, node_run: NodeRun, auth: Principal
) -> _ResolvedCall:
    """Resolve the node `node_run` names: its graph, definition, handler and bindings.

    Raises:
        WorkflowDispatchRefusedError: A subclass naming what can never resolve.
    """
    graph = await resolve_graph(db, run)
    node = graph.node_by_id.get(node_run.node_instance_id)
    if node is None:
        raise WorkflowGraphUnresolvableError(run_id=run.id)
    alias = script_calls.child_alias(node_run)
    if alias is not None:
        return await _script_action_call(db, run, node_run, graph, node, alias, auth)
    try:
        definition = _registry.get(node.definition_id, node.definition_version)
    except BadRequestError as exc:
        # Removed or renamed in a deploy since the graph was published.
        raise NodeDefinitionMissingError(
            node_id=node.definition_id, version=node.definition_version
        ) from exc
    if node.disabled:
        # Switched off: nothing is resolved or called. What came in along its one
        # live edge is handed on - publishing let a later step read only a field
        # arriving there - and with no one such edge, an empty output.
        arrived = await _AdvanceState(
            db, run=run, graph=graph, scope_path=node_run.scope_path
        ).arrived_output(node.id)
        return _ResolvedCall(
            graph=graph,
            node=node,
            definition=definition,
            handler=_skip if arrived is None else _handing_on(arrived),
            config=None,
            input=None,
            arrived_output=None,
            stands_in="disabled",
        )
    # Known data stands in for the step, which is not called: what it handed on in
    # the run this one retries - so a side effect is not repeated - or, in a test
    # run, what is pinned on it. A step that decides the way always runs: its choice
    # is not data to hand on, and made again on the same data it is the same.
    known: dict[str, Any] | None = None
    stands_in: StandIn | None = None
    if definition.kind != "control":
        if run.retry_of_run_id is not None and not script_calls.produces_resume_link(node):
            known = await _reused_output(
                db, run=run, original_run_id=run.retry_of_run_id, node_run=node_run
            )
            stands_in = "reused"
        if known is None and run.mode == WorkflowRunMode.TEST.value:
            known = node.pinned_output
            stands_in = "reused" if str(node.id) in (run.reused_node_ids or ()) else "pinned"
    if known is not None:
        return _ResolvedCall(
            graph=graph,
            node=node,
            definition=definition,
            handler=_handing_on(known, _REPORTS.get(node.definition_id)),
            config=None,
            input=None,
            arrived_output=None,
            stands_in=stands_in,
        )
    if definition.handler is None:
        raise NodeHandlerMissingError(node_id=node.definition_id, version=node.definition_version)

    referenced_nodes = {
        ref.node_id
        for binding in graph.bindings
        if binding.target_node_id == node.id
        for ref in output_refs(binding.source)
    }
    outputs = await _completed_outputs(
        db,
        workflow_run_id=run.id,
        node_ids=referenced_nodes,
        scope_path=node_run.scope_path,
        node_scope=node_scope_map(graph),
    )
    try:
        config_obj, input_obj = _resolve_io(graph, node, definition, outputs=outputs)
    except PydanticValidationError as exc:
        # `validate_graph`'s rule 9 only confirms a bound field exists; a
        # `FileRef`/`TableIORef` source is never checked against the target
        # field's own type, so this can fail on a published graph too.
        raise InvalidBindingError(node_instance_id=node.id) from exc
    arrived_output: dict[str, Any] | None = None
    arrived_branches: dict[str, dict[str, Any] | None] | None = None
    if definition.kind == "control":
        arrivals = _AdvanceState(db, run=run, graph=graph, scope_path=node_run.scope_path)
        arrived_output = await arrivals.arrived_output(node.id)
        if isinstance(config_obj, LogicMergeConfig) and config_obj.wait_for == "all":
            keys = branch_keys(graph, node)
            arrived_branches = dict.fromkeys(keys.values())
            for edge, carried in await arrivals.arrived_by_wire(node.id):
                arrived_branches[keys[(edge.source_node_id, edge.source_port)]] = carried
    resume = None
    if definition.id == "code.python.actions" and node_run.resume_payload is not None:
        try:
            if "child_error" in node_run.resume_payload:
                error = WorkflowError.model_validate(node_run.resume_payload["child_error"])
                return _ResolvedCall.failed(graph, node, definition, error)
            resume = await script_calls.resume(db, run, node_run)
        except PydanticValidationError as exc:
            raise InvalidBindingError(node_instance_id=node.id, field="action_checkpoint") from exc
    return _ResolvedCall(
        graph=graph,
        node=node,
        definition=definition,
        handler=definition.handler,
        script_resume=resume,
        config=config_obj,
        input=input_obj,
        arrived_output=arrived_output,
        arrived_branches=arrived_branches,
    )


STEP_MARKED_FAILED = "STEP_MARKED_FAILED"
"""The error code of a step a person treated as failed."""


async def _wait_for_budget(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    outbox: DispatchOutbox,
) -> None:
    """Hold a spender back until the steps holding the run's budget have settled.

    The claim is closed and the step's dispatch is queued again; the step stays as it
    was, so the run's status is unchanged. A step parked on a person can hold its share
    for days, so the wait backs off with how long it has lasted - never more than the
    retry schedule's ceiling - and only the first wait of a streak is logged.
    """
    began = await workflow_run_repo.first_event_since(
        db,
        node_run_id=node_run.id,
        kind=events.EventKind.NODE_BUDGET_WAIT,
        after_kind=events.EventKind.NODE_DISPATCHED,
    )
    if began is None:
        await events.append(
            db, run=run, kind=events.EventKind.NODE_BUDGET_WAIT, node_run_id=node_run.id
        )
    waited = (
        0.0
        if began is None
        else (await workflow_run_repo.database_time(db) - began).total_seconds()
    )
    delay = min(
        max(settings.WORKFLOW_RETRY_BACKOFF_BASE_SECONDS, waited),
        settings.WORKFLOW_RETRY_BACKOFF_MAX_SECONDS,
    )
    await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
    await dispatch_queue.queue_dispatch(
        db, run=run, node_run_id=node_run.id, delay=timedelta(seconds=delay)
    )


def _test_chat_key(run: WorkflowRun, graph: WorkflowGraph) -> UUID | None:
    entry = graph.node_by_id.get(graph.entry_node_id)
    if run.mode != WorkflowRunMode.TEST.value or entry is None or entry.definition_id != CHAT:
        return None
    value = run.input.get("conversation_id")
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


async def begin_attempt(
    db: AsyncSession,
    *,
    workflow_run_id: UUID,
    node_run_id: UUID,
    token: UUID,
    claim: context.ClaimState | None = None,
) -> BegunAttempt | None:
    """Phase 2: resolve this node's call and commit its `in_flight` attempt.

    `token` is the fencing token `claim` minted for this worker. It is
    re-checked against the outbox row's *current* `claimed_by` before
    anything else runs: `claimed_by` is minted fresh per claim rather than
    reused (a job id, say) precisely so a worker whose lease
    expired between `claim` and here - and who is not actually dead, only
    slow - can never believe it still owns this dispatch once somebody else
    has reclaimed it. Everything below this point assumes "this worker
    currently owns `node_run_id`'s dispatch"; a token mismatch means that is
    false, and no attempt is created on the strength of a claim that is no
    longer this worker's.

    Returns `None` when no attempt is created:

    - the claim was lost to a reclaim, or its row was closed under this
      worker - nothing is touched, the row is not this worker's;
    - the run is terminal, or the node already settled or was cancelled -
      this claim is closed, and the run is marked succeeded if that leaves it
      finished;
    - the run is past its deadline or over budget, or the call can never be
      made (`WorkflowDispatchRefusedError`, a revoked principal) - the run
      ends with that error;
    - an earlier attempt is still `in_flight` - it is resolved as an orphan
      (`resolve_orphaned_attempt`).

    None of these leaves anything for `settle` to do.
    """
    organization_id = await workflow_run_repo.run_organization_id(db, workflow_run_id)
    if organization_id is not None:
        await hold_subject(db, LockScope.WORKFLOW_FILE_BYTES, organization_id)
        await hold_subject(db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, organization_id)
    run = await workflow_run_repo.get_run_by_id_for_update(db, workflow_run_id)
    node_run = await workflow_run_repo.get_node_run_by_id_for_update(db, node_run_id)
    if run is None or node_run is None:
        logger.error(
            "workflow_dispatch_missing_row",
            extra={"workflow_run_id": str(workflow_run_id), "node_run_id": str(node_run_id)},
        )
        return None
    # Locked, not merely read: a plain read is only true at the instant it
    # runs, and this worker's own token check needs to stay true for the rest
    # of this transaction - through resolving the graph, io and auth context,
    # all before `create_attempt` commits. Holding this row's lock is what
    # makes `claim_outbox`'s reclaiming CAS `UPDATE` (which needs the same
    # row) wait for this transaction to end rather than race it.
    outbox = await workflow_run_repo.get_outbox_for_node_run_for_update(db, node_run_id=node_run_id)

    if outbox is None or outbox.claimed_by != token:
        # Lost the claim between `claim` and here - the row now belongs to
        # whoever's token it currently carries (or to nobody, if it was
        # already closed out from under this worker), so it is not this
        # worker's to touch, let alone close.
        logger.warning(
            "workflow_dispatch_lost_claim",
            extra={"node_run_id": str(node_run_id), "token": str(token)},
        )
        return None
    if outbox.status != DispatchOutboxStatus.CLAIMED.value:
        # The token is still this worker's, but the row was closed under it -
        # the reconciler resolved the attempt it was fencing, or the run was
        # cancelled or failed. A closed row authorizes nothing, and it is
        # not this worker's to reopen or re-close.
        logger.warning(
            "workflow_dispatch_closed_claim",
            extra={"node_run_id": str(node_run_id), "outbox_status": outbox.status},
        )
        return None

    if WorkflowRunStatus(run.status).is_terminal or node_run.status not in _DISPATCHABLE:
        # A node that already settled (succeeded, failed, escalated to
        # `needs_attention`) or was cancelled must never run again, whatever
        # outbox row a racing wake left behind for it. The row is this
        # worker's own claim, so it is closed rather than left for
        # `take_stale_claims_for_resubmission` to resubmit - and closing it
        # may be what leaves the run with nothing live, so the completion
        # check `_advance` makes is made again here. Without it a stray row
        # outliving the last node's settle stranded the run in `running`.
        await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
        if not WorkflowRunStatus(run.status).is_terminal:
            await _succeed_if_finished(db, run=run)
        return None

    now = datetime.now(UTC)
    if budget.past_deadline(run, at=now):
        await _fail_run(
            db,
            run=run,
            node_run=node_run,
            outbox=outbox,
            error=WorkflowError(
                code="DEADLINE_EXCEEDED",
                message="This run's deadline passed before this node could be dispatched",
            ),
        )
        return None
    if budget.over_budget(run):
        # Terminal, not a pause: nothing resumes a run once its cap is spent
        # (raising the cap means publishing a new version and starting again).
        await _end_run_before_dispatch(
            db,
            run=run,
            node_run=node_run,
            outbox=outbox,
            run_status=WorkflowRunStatus.BUDGET_EXCEEDED,
            node_status=NodeRunStatus.CANCELLED,
            event=events.EventKind.RUN_BUDGET_EXCEEDED,
            error=WorkflowError(
                code="BUDGET_EXCEEDED",
                message="This run's budget was spent before this node could be dispatched",
            ),
        )
        return None

    latest = await workflow_run_repo.get_latest_attempt(db, node_run_id=node_run.id)
    if latest is not None and latest.status == NodeAttemptStatus.IN_FLIGHT.value:
        # This claim reclaimed a row whose *previous* claim got past phase 2
        # (an `in_flight` attempt exists) before its process died - never
        # assumed either outcome, resolved the same way `workflow-reconcile`
        # resolves one it finds on its own schedule, not silently retried
        # here as if nothing had been tried yet.
        await resolve_orphaned_attempt(
            db, run=run, node_run=node_run, attempt=latest, outbox=outbox
        )
        return None

    try:
        principal = await _principal_context(db, run)
        call = await _resolve_call(db, run=run, node_run=node_run, auth=principal)
    except WorkflowDispatchRefusedError as exc:
        # Deterministic: every future attempt would fail the same way, before
        # any `NodeAttempt` exists to record it. Left to propagate, the claim
        # would roll back with the transaction and
        # `take_stale_claims_for_resubmission` would resubmit the same row on
        # every reconcile tick, for ever.
        logger.warning(
            "workflow_dispatch_refused",
            extra={"node_run_id": str(node_run.id), "code": exc.code},
        )
        await _fail_run(
            db,
            run=run,
            node_run=node_run,
            outbox=outbox,
            error=WorkflowError(code=exc.code, message=exc.message),
        )
        return None
    node = call.node
    definition = call.definition

    reserved: Decimal | None = None
    handed = budget.remaining(run)
    # A stand-in never calls the spending handler. Collecting the result of a
    # called run likewise needs no reservation: the child already did the work.
    collecting = (
        node_run.waiting_reason == WaitingReason.EXTERNAL_EVENT.value or call.stands_in is not None
    )
    if definition.spends_budget and run.budget_limit is not None and not collecting:
        free = await budget.unreserved(db, run)
        if not free:
            # The cap is not spent (`over_budget` above) but parallel steps hold all
            # that is left. Try again once one of them settles; nothing is handed out.
            await _wait_for_budget(db, run=run, node_run=node_run, outbox=outbox)
            return None
        # A step that calls a workflow reserves like any spender; the hold moves to the
        # called run's own row when it is admitted (`admit_call`).
        reserved = handed = budget.reservation(free, budget.own_cap(call.config))

    attempt_no = (latest.attempt_no if latest else 0) + 1
    key = idempotency_key(
        organization_id=run.organization_id,
        workflow_run_id=run.id,
        node_instance_id=node.id,
        scope_path=node_run.scope_path,
    )
    # Per call, not only per node kind: whether `http.request` may be retried
    # depends on the method and headers this instance was configured with, so a
    # definition may answer from the resolved config. Decided here, before the
    # handler runs, and committed with the `in_flight` row, because it is what
    # the reconciler reads to decide an orphaned attempt it cannot ask about.
    guarantee = definition.retry_guarantee
    if call.stands_in is not None:
        # A stand-in delivers stored data or a known failure without invoking the action.
        guarantee = "idempotent"
    elif definition.retry_guarantee_for is not None:
        guarantee = definition.retry_guarantee_for(call.config)
    attempt = await workflow_run_repo.create_attempt(
        db,
        organization_id=run.organization_id,
        node_run_id=node_run.id,
        attempt_no=attempt_no,
        idempotency_key=key,
        retry_guarantee=guarantee,
        started_at=now,
        reserved_usd=reserved,
        receipt_only=call.stands_in == "reused",
        # `disabled` and `failure` have a presentation of their own.
        stand_in=call.stands_in if call.stands_in in ("reused", "pinned") else None,
        agent_run_id=node_run.waiting_agent_run_id,
    )
    await workflow_run_repo.update_node_run(
        db,
        node_run=node_run,
        update_data={
            "status": NodeRunStatus.RUNNING.value,
            "started_at": node_run.started_at or now,
        },
    )
    # A dispatch resumed after a retry backoff or an approval decision: the run's
    # status follows its live steps, not the step that happens to be running now.
    run = await refresh_run_status(db, run=run)
    await events.append(
        db,
        run=run,
        kind=events.EventKind.NODE_DISPATCHED,
        node_run_id=node_run.id,
        payload={"attempt_no": attempt_no, "node_definition": definition.id},
    )
    # Inline agents are owned by workflow + node. Two aliases on one script
    # must not update the same hidden agent's configuration.
    alias = script_calls.child_alias(node_run)
    owns_agent = definition.id == "agent.run" or definition.category == "model"
    context_id = uuid5(node.id, alias) if alias is not None and owns_agent else node.id
    dispatch_context = context.DispatchContext(
        organization_id=run.organization_id,
        workflow_run_id=run.id,
        node_run_id=node_run.id,
        node_instance_id=context_id,
        attempt_no=attempt_no,
        button_wake=await channel_buttons.resume(db, node_run, latest),
        script_resume=call.script_resume,
        auth=principal,
        resumed_agent_run_id=node_run.waiting_agent_run_id,
        claim=claim if claim is not None else context.ClaimState(),
        workflow_id=run.workflow_id,
        run_input=run.input,
        triggered_by=run.triggered_by,
        timezone=run.timezone,
        budget_remaining=handed,
        arrived_output=call.arrived_output,
        arrived_branches=call.arrived_branches,
        idempotency_key=key,
        # The stored flag covers the whole chain; the trigger covers a door run
        # admitted by code older than the column.
        public_origin=run.public_origin or run.triggered_by in PUBLIC_TRIGGERS,
        source_conversation_id=run.reply_conversation_id,
        chat_source=_chat_source(run),
        test_chat_key=_test_chat_key(run, call.graph),
        nested=bool(node_run.scope_path),
        impersonated=run.impersonated,
        source=_run_source(run),
        resuming_wait=node_run.resume_token is not None,
        previous_effect_not_started=(
            latest is not None and (latest.result or {}).get("effect_not_started") is True
        ),
    )
    return BegunAttempt(
        workflow_run_id=run.id,
        node_run_id=node_run.id,
        node_instance_id=node.id,
        organization_id=run.organization_id,
        attempt_id=attempt.id,
        attempt_no=attempt_no,
        handler_config=call.config,
        handler_input=call.input,
        definition=definition,
        handler=call.handler,
        dispatch_context=dispatch_context,
        timeout_seconds=node.policy.timeout_seconds if node.policy else None,
        retry_guarantee=guarantee,
        dispatch_token=token,
        stands_in=call.stands_in,
    )


async def call_handler(begun: BegunAttempt) -> HandlerOutcome:
    """Phase 3's non-transactional half: run the handler under `dispatching_as`.

    Not called from inside either of `begin_attempt`/`settle`'s sessions -
    `app.worker.tasks.workflow_tasks.dispatch_node` calls this
    between them, so a slow or hung handler never holds a pooled connection.
    """
    scope = context.dispatching_as(begun.dispatch_context)
    result: NodeResult
    try:
        with scope:
            async with asyncio.timeout(begun.timeout_seconds):
                result = await begun.handler(begun.handler_config, begun.handler_input)
    except TimeoutError:
        result = _timed_out(begun)
    except WorkflowFileQuotaError as exc:
        result = Failed(
            error=WorkflowError(
                code=exc.code, message=exc.message, details=exc.details or {}, retryable=False
            )
        )
    except Exception:
        # A handler is meant to return `Failed`, never raise; one that raises
        # anyway settles as a failure here rather than crashing the flow and
        # leaving its attempt `in_flight` for the reconciler to redispatch.
        # The exception's own text goes to the log only: it is not a string
        # this repository controls, and the result is read by every viewer of
        # the workflow.
        logger.exception(
            "workflow_node_handler_raised",
            extra={"node_run_id": str(begun.node_run_id), "node_definition": begun.definition.id},
        )
        result = Failed(
            error=WorkflowError(
                code="HANDLER_ERROR",
                message="The node's handler stopped with an unexpected error",
                retryable=True,
            )
        )
    if scope.agent_stop_unknown is not None and not isinstance(result, Completed):
        result = _agent_stopped(outcome_unknown=scope.agent_stop_unknown)
    return HandlerOutcome(
        result=result,
        waiting_agent_run_id=scope.waiting_agent_run_id,
        cost=scope.cost,
        cost_is_partial=scope.cost_is_partial,
        run_output=scope.run_output,
        webhook_response=scope.webhook_response,
    )


_AGENT_STOPPED = Failed(
    error=WorkflowError(
        code="AGENT_STOPPED",
        message="The agent was stopped before it finished",
        retryable=False,
    )
)
"""How a step whose agent was stopped fails: never tried again by itself."""


def _agent_stopped(*, outcome_unknown: bool) -> NodeResult:
    """What a stopped agent leaves: a confirmed stop, or one nobody can vouch for."""
    if outcome_unknown:
        return Uncertain(
            detail="The agent was stopped while an action was under way; it may have taken effect"
        )
    return _AGENT_STOPPED


def _after_stop_request(outcome: HandlerOutcome) -> HandlerOutcome:
    """An outcome that crossed with a request to stop its agent, held to the request.

    A failure is not tried again, and an agent that parked on a person is stopped
    rather than waited for. What completed did complete, and what is uncertain stays so.
    """
    result = outcome.result
    if isinstance(result, Failed):
        final = Failed(error=result.error.model_copy(update={"retryable": False}))
        return replace(outcome, result=final)
    if isinstance(result, Waiting):
        return replace(outcome, result=_AGENT_STOPPED)
    return outcome


def _timed_out(begun: BegunAttempt) -> NodeResult:
    """A call past its policy's time limit, read by what repeating it could do.

    A step with no external write, or one whose call is idempotent, failed and
    may be tried again. A write that is not may have landed before the limit
    cut it off, so its outcome is unknown - never assumed either way.
    """
    limit = begun.timeout_seconds
    if begun.definition.effect_kind != "write" or begun.retry_guarantee == "idempotent":
        return Failed(
            error=WorkflowError(
                code="NODE_TIMEOUT",
                message=f"The step did not finish within {limit:g} seconds",
                details={"timeout_seconds": limit},
                retryable=True,
            )
        )
    return Uncertain(
        detail=f"The step did not finish within {limit:g} seconds; its write may have landed"
    )


async def _end_node(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    status: NodeRunStatus,
    now: datetime,
    error: WorkflowError | None = None,
) -> None:
    """Move `node_run` to a terminal status for good.

    The one way a node leaves the graph without succeeding: it clears the
    wait it may have been parked on - a woken node that fails must not keep
    pointing at the agent run it waited for - and appends the node's own
    event before whatever the caller does to the run, so a client rebuilding
    node state from the stream sees every node end.
    """
    await script_calls.discard_cursor(db, run, node_run)
    await workflow_run_repo.update_node_run(
        db,
        node_run=node_run,
        update_data={
            "status": status.value,
            "ended_at": now,
            "waiting_reason": None,
            "waiting_agent_run_id": None,
        },
    )
    kind = (
        events.EventKind.NODE_FAILED
        if status is NodeRunStatus.FAILED
        else events.EventKind.NODE_CANCELLED
    )
    await events.append(
        db,
        run=run,
        kind=kind,
        node_run_id=node_run.id,
        payload={"error": error.code} if error is not None else {},
    )


async def _end_run(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    run_status: WorkflowRunStatus,
    node_status: NodeRunStatus | None,
    event: str,
    error: WorkflowError,
    now: datetime,
) -> None:
    """End `run` for good, preserving `node_run` if it already settled.

    Terminal in every column a reader checks: the node, the run's status,
    `ended_at` and `error`, and every outbox row still live for the run, so
    nothing else is claimed for it afterwards (`cleanup.stop_run_work`).
    """
    if node_status is not None:
        await _end_node(db, run=run, node_run=node_run, status=node_status, now=now, error=error)
    # What every other step still had under way - queued and waiting steps, approvals,
    # parked agent runs - is closed, and the loops enclosing a node that ends the run
    # (still `running`) end with it.
    await cleanup.stop_run_work(db, run=run, now=now)
    await workflow_run_repo.update_run(
        db,
        run=run,
        update_data={
            "status": run_status.value,
            "ended_at": now,
            "paused_reason": None,
            "error": error.model_dump(mode="json"),
        },
    )
    await events.append(
        db, run=run, kind=event, node_run_id=node_run.id, payload={"code": error.code}
    )
    await delivery.deliver_result(db, run=run)
    if run_status in _STOPS_CALLED_RUNS:
        await cleanup.stop_called_runs(db, run=run, now=now)
    if run_status is WorkflowRunStatus.FAILED:
        await failure.start_error_workflow(
            db, run=run, step_id=node_run.node_instance_id, error=error
        )


async def _end_run_before_dispatch(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    outbox: DispatchOutbox,
    run_status: WorkflowRunStatus,
    node_status: NodeRunStatus,
    event: str,
    error: WorkflowError,
) -> None:
    """End `run` for good before `node_run` ever got an attempt, closing this claim."""
    await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
    await _end_run(
        db,
        run=run,
        node_run=node_run,
        run_status=run_status,
        node_status=node_status,
        event=event,
        error=error,
        now=datetime.now(UTC),
    )


async def _fail_run(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    outbox: DispatchOutbox,
    error: WorkflowError,
) -> None:
    await _end_run_before_dispatch(
        db,
        run=run,
        node_run=node_run,
        outbox=outbox,
        run_status=WorkflowRunStatus.FAILED,
        node_status=NodeRunStatus.FAILED,
        event=events.EventKind.RUN_FAILED,
        error=error,
    )


async def _close_node_of_ended_run(
    db: AsyncSession, *, run: WorkflowRun, node_run: NodeRun, now: datetime
) -> None:
    """A node still live when its run ended is cancelled; one already ended keeps its status.

    A run failed for its deadline has already marked the node `failed`, and a
    late settle or an orphan resolution must not relabel it `cancelled`.
    """
    if node_run.status in _DISPATCHABLE:
        await _end_node(db, run=run, node_run=node_run, status=NodeRunStatus.CANCELLED, now=now)


async def _close_late_node(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    outcome: HandlerOutcome,
    definition: NodeDefinition,
    stands_in: StandIn | None,
    now: datetime,
) -> None:
    """Close a step whose attempt settled after its run ended or the step was cancelled.

    What the step did is recorded as it happened and nothing follows from it. A step that
    completed is `succeeded` - its effect is real, and a retry of the run reuses it - and
    writes its log line; a loop only froze its list, which closes like any other late
    step. One that parked on a person or an agent run has that wait withdrawn: nobody
    would ever answer it.
    """
    result = outcome.result
    if isinstance(result, Completed) and definition.id != FOREACH:
        await workflow_run_repo.update_node_run(
            db,
            node_run=node_run,
            update_data={
                "status": NodeRunStatus.SUCCEEDED.value,
                "ended_at": now,
                "waiting_reason": None,
                "resume_token": None,
                "waiting_agent_run_id": None,
            },
        )
        await events.append(
            db, run=run, kind=events.EventKind.NODE_COMPLETED, node_run_id=node_run.id
        )
        # A nested call is not its parent's configured quick-log action.
        if script_calls.child_alias(node_run) is not None:
            return
        graph = await _graph_or_none(db, run)
        if graph is not None and stands_in in (None, "pinned"):
            await quick_log.log_completed(
                db,
                run=run,
                graph=graph,
                node_run=node_run,
                definition=definition,
                output=result.output.model_dump(mode="json"),
                is_pinned=stands_in == "pinned",
            )
        return
    if isinstance(result, Waiting) and result.reason in (
        WaitingReason.APPROVAL.value,
        WaitingReason.QUESTION.value,
    ):
        await cleanup.withdraw_late_wait(
            db, run=run, node_run=node_run, waiting_agent_run_id=outcome.waiting_agent_run_id
        )
    await _close_node_of_ended_run(db, run=run, node_run=node_run, now=now)


def _backoff_seconds(step: int, retry: RetryPolicy | None = None) -> float:
    """The wait before the next attempt: the node's own schedule, or the base
    doubled per `step` after the first."""
    if retry is not None:
        return retry.delay_seconds(step)
    seconds = settings.WORKFLOW_RETRY_BACKOFF_BASE_SECONDS * (2 ** (max(step, 1) - 1))
    return min(seconds, settings.WORKFLOW_RETRY_BACKOFF_MAX_SECONDS)


def _retry_policy(graph: WorkflowGraph | None, node_run: NodeRun) -> RetryPolicy | None:
    node = graph.node_by_id.get(node_run.node_instance_id) if graph is not None else None
    return node.policy.retry if node is not None and node.policy is not None else None


def _attempt_ceiling(retry: RetryPolicy | None) -> int:
    return retry.max_attempts if retry is not None else settings.WORKFLOW_RETRY_CEILING


async def _graph_or_none(db: AsyncSession, run: WorkflowRun) -> WorkflowGraph | None:
    """The run's graph, or `None` if it no longer resolves - then a failure
    cannot be routed and ends the run, which is what a dispatch would do too."""
    try:
        return await resolve_graph(db, run)
    except WorkflowGraphUnresolvableError:
        return None


async def resolve_orphaned_attempt(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    attempt: NodeAttempt,
    outbox: DispatchOutbox | None,
) -> None:
    """Resolve one `in_flight` attempt nobody ever settled.

    The central rule this implements: **an interrupted attempt is never
    assumed either outcome.** A linked child that durably parked during this
    attempt proves its wait and can be collected without replay. Otherwise the
    attempt settles `uncertain`, and what happens next is the only place
    `retry_guarantee` matters: `idempotent` means a duplicate call
    is provably harmless, so a fresh attempt is queued automatically;
    anything else (`at_least_once` with no dedup this dispatcher can see, or
    `none`) is never retried automatically and the node lands in
    `needs_attention` for a person to resolve.

    Shared by `begin_attempt` (an outbox row reclaimed by ordinary dispatch,
    whose previous claim already got this far - always a non-terminal run,
    since `begin_attempt` already refused a terminal one before reaching this
    call) and `app.services.workflow_execution.reconciler` (the standalone
    sweep that finds the same shape on its own schedule). The sweep also
    reaches attempts whose outbox row something else closed under them - a
    cancel while the worker was dead, a reclaim that failed the run for its
    deadline or budget - which is how a terminal run arrives here: the
    attempt still settles, and the node, if still live, is cancelled.

    A cost already booked onto the attempt by a late settle is kept.
    """
    now = datetime.now(UTC)
    late_agent_run_id: UUID | None = None
    agent_run_id = attempt.agent_run_id or node_run.waiting_agent_run_id
    if agent_run_id is not None:
        child = await agent_run_repo.claim_parked_run(
            db, agent_run_id, organization_id=run.organization_id
        )
        if child is not None:
            booked = await workflow_run_repo.booked_agent_segments(
                db, node_run_id=node_run.id, agent_run_id=child.id
            )
            missing = max(Decimal(0), child.cost_usd - booked)
            cost = HandlerOutcome(
                result=Uncertain(detail="Collecting the interrupted agent's known spend"),
                cost=missing,
                cost_is_partial=child.cost_is_partial,
            )
            # A cancelled workflow may have cleared the node's waiting link.
            # Its attempt still owns the bill, including a child that ended.
            run = await _book_cost(
                db,
                run=run,
                outcome=cost,
            )
            await _book_attempt_cost(db, attempt=attempt, outcome=cost)
        if (
            child is not None
            and attempt.stop_requested_at is None
            and not WorkflowRunStatus(run.status).is_terminal
            and node_run.status != NodeRunStatus.CANCELLED.value
            and child.status in (RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value)
            and child.ended_at is not None
            and child.ended_at >= attempt.started_at
        ):
            # An inherited checkpoint predating this attempt cannot prove this
            # continuation parked again. A slow builder may still be live.
            reason = "question" if child.status == RunStatus.AWAITING_ANSWER.value else "approval"
            waiting = Waiting(reason=reason, resume_token=str(node_run.id))
            await workflow_run_repo.settle_attempt(
                db,
                attempt=attempt,
                status=NodeAttemptStatus.COMPLETED.value,
                result=waiting.model_dump(mode="json"),
                cost=attempt.cost,
                cost_is_partial=attempt.cost_is_partial or child.cost_is_partial,
                ended_at=now,
            )
            if outbox is not None and outbox.status == DispatchOutboxStatus.CLAIMED.value:
                await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
            await _settle_waiting(
                db,
                run=run,
                node_run=node_run,
                attempt=attempt,
                result=waiting,
                waiting_agent_run_id=child.id,
            )
            await refresh_run_status(db, run=run)
            return
        if child is not None and child.status in (
            RunStatus.AWAITING_APPROVAL.value,
            RunStatus.AWAITING_ANSWER.value,
        ):
            late_agent_run_id = child.id
    await workflow_run_repo.settle_attempt(
        db,
        attempt=attempt,
        status=NodeAttemptStatus.UNCERTAIN.value,
        result=None,
        cost=attempt.cost,
        cost_is_partial=attempt.cost_is_partial,
        ended_at=now,
    )
    # Only a claim still open is closed: a row a cancel or a failure already
    # closed keeps the status that records why.
    if outbox is not None and outbox.status == DispatchOutboxStatus.CLAIMED.value:
        await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
    await events.append(
        db,
        run=run,
        kind=events.EventKind.ATTEMPT_RECLAIMED,
        node_run_id=node_run.id,
        payload={"attempt_no": attempt.attempt_no, "retry_guarantee": attempt.retry_guarantee},
    )
    if (
        WorkflowRunStatus(run.status).is_terminal
        or node_run.status == NodeRunStatus.CANCELLED.value
    ):
        # A run that ended while this attempt was stranded - or a step cancelled on
        # its own - stays as it ended: the attempt still settled honestly above, but
        # there is nothing left to retry or escalate - no fresh outbox row, no
        # `needs_attention` - matching `settle`'s own terminal short-circuit.
        await _close_node_of_ended_run(db, run=run, node_run=node_run, now=now)
        if late_agent_run_id is not None:
            await cleanup.withdraw_late_wait(
                db, run=run, node_run=node_run, waiting_agent_run_id=late_agent_run_id
            )
        return
    await _resolve_orphan_of_live_run(db, run=run, node_run=node_run, attempt=attempt, now=now)
    await refresh_run_status(db, run=run)
    if late_agent_run_id is not None:
        await cleanup.withdraw_late_wait(
            db,
            run=run,
            node_run=node_run,
            waiting_agent_run_id=late_agent_run_id,
            reason="Stopped: its workflow step was interrupted",
        )


async def _resolve_orphan_of_live_run(
    db: AsyncSession, *, run: WorkflowRun, node_run: NodeRun, attempt: NodeAttempt, now: datetime
) -> None:
    """Retry an interrupted attempt that is safe to repeat; otherwise a person decides.

    One whose agent was asked to stop is not repeated: it fails, as the stop would have
    left it.
    """
    if attempt.retry_guarantee == RetryGuarantee.IDEMPOTENT.value:
        if attempt.stop_requested_at is not None:
            await _fail_for_good(
                db,
                run=run,
                graph=await _graph_or_none(db, run),
                node_run=node_run,
                error=_AGENT_STOPPED.error,
                now=now,
            )
            return
        # The same ceiling and backoff a `Failed` result gets: a node whose
        # every attempt dies mid-call (a handler that crashes its worker) must
        # end, not be redispatched on every reconcile tick for ever.
        graph = await _graph_or_none(db, run)
        retry = _retry_policy(graph, node_run)
        failures = await workflow_run_repo.count_failed_attempts(db, node_run_id=node_run.id)
        if failures >= _attempt_ceiling(retry):
            # What this makes ready has its job queued in this transaction.
            await _fail_for_good(
                db,
                run=run,
                graph=graph,
                node_run=node_run,
                error=WorkflowError(
                    code="ATTEMPTS_INTERRUPTED",
                    message=(
                        "This node was interrupted or failed as many times as the retry "
                        "ceiling allows"
                    ),
                    details={"failed_attempts": failures},
                ),
                now=now,
            )
            return
        await dispatch_queue.queue_dispatch(
            db,
            run=run,
            node_run_id=node_run.id,
            delay=timedelta(seconds=_backoff_seconds(failures, retry)),
        )
        return

    await _escalate(
        db,
        run=run,
        node_run=node_run,
        detail="Reclaimed after an interrupted attempt with no safe automatic resolution",
    )


def _still_owns(outbox: DispatchOutbox | None, token: UUID) -> TypeGuard[DispatchOutbox]:
    """Whether `outbox` is still an open claim made with `token`."""
    return (
        outbox is not None
        and outbox.claimed_by == token
        and outbox.status == DispatchOutboxStatus.CLAIMED.value
    )


def _attempt_status(result: NodeResult) -> str:
    """The `NodeAttempt` status each `NodeResult` variant settles to - the
    same on the ordinary path and on the terminal-run short-circuit, so both
    agree on what actually happened to the attempt even when the run itself
    no longer cares."""
    if isinstance(result, Completed | Waiting):
        # A `Waiting` attempt still settles `completed`: it started a real
        # effect and parked, a known and handled pause, not an error.
        return NodeAttemptStatus.COMPLETED.value
    if isinstance(result, Failed):
        return NodeAttemptStatus.FAILED.value
    if isinstance(result, Uncertain):
        return NodeAttemptStatus.UNCERTAIN.value
    raise TypeError(f"Unknown NodeResult variant: {result!r}")  # pragma: no cover - closed union


def _outcome_payloads_fit(payloads: tuple[object, ...]) -> None:
    remaining = settings.WORKFLOW_NODE_MAX_OUTPUT_BYTES
    for payload in payloads:
        if payload is not None:
            remaining -= json_byte_size(payload, limit=remaining)


def _persistable_outcome(outcome: HandlerOutcome) -> tuple[HandlerOutcome, dict[str, JsonValue]]:
    """An invalid output is a terminal, non-retryable failure; incurred fees survive."""
    try:
        # Check repeated model fields before model_dump materializes their copies.
        _outcome_payloads_fit((outcome.result, outcome.run_output, outcome.webhook_response))
        result = outcome.result
        serialized: dict[str, JsonValue] = result.model_dump(mode="json")
        if isinstance(result, ScriptActionRequest):
            # Validate the full private checkpoint but never write it into
            # attempt history or an event. Only the waiting envelope is public.
            jsonb_value_fits(serialized)
            serialized = Waiting(reason=result.reason, resume_token=result.resume_token).model_dump(
                mode="json"
            )
        jsonb_value_fits(serialized)
        jsonb_value_fits(outcome.run_output)
        jsonb_value_fits(outcome.webhook_response)
        _outcome_payloads_fit((serialized, outcome.run_output, outcome.webhook_response))
    except PayloadTooLarge:
        code = "NODE_OUTPUT_TOO_LARGE"
        message = "The node exceeded the inline output byte limit; return file references"
    except ValueError, TypeError, RecursionError:
        code = "INVALID_NODE_OUTPUT"
        message = "The node returned data PostgreSQL JSONB cannot store"
    else:
        return outcome, serialized
    failed = Failed(error=WorkflowError(code=code, message=message, retryable=False))
    safe = replace(
        outcome,
        result=failed,
        run_output=None,
        webhook_response=None,
        waiting_agent_run_id=None,
    )
    return safe, failed.model_dump(mode="json")


def _inline_storage_error(scope: str) -> WorkflowError:
    return WorkflowError(
        code="WORKFLOW_INLINE_RESULT_LIMIT",
        message="The retained inline result allowance is exhausted; use file references or configure history retention",
        details={"scope": scope},
        bypassable=False,
    )


async def _reserve_inline_result(
    db: AsyncSession, run: WorkflowRun, size: int
) -> WorkflowError | None:
    """Reserve under the org lock and run-row lock; sums read counters, never JSONB."""
    scope = await admission.inline_storage_scope(
        db, organization_id=run.organization_id, run_bytes=run.inline_result_bytes, requested=size
    )
    if scope is not None:
        return _inline_storage_error(scope)
    await workflow_run_repo.update_run(
        db, run=run, update_data={"inline_result_bytes": run.inline_result_bytes + size}
    )
    return None


async def _bounded_inline_outcome(
    db: AsyncSession, run: WorkflowRun, outcome: HandlerOutcome, serialized: dict[str, JsonValue]
) -> tuple[HandlerOutcome, dict[str, JsonValue]]:
    # These values already passed the node's JSONB and payload preflight above.
    size = sum(
        json_byte_size(value, limit=(1 << 63) - 1)
        for value in (serialized, outcome.run_output, outcome.webhook_response)
        if value is not None
    )
    if isinstance(outcome.result, Failed):
        size += json_byte_size(serialized["error"], limit=(1 << 63) - 1)
    refusal = await _reserve_inline_result(db, run, size)
    if refusal is None:
        return outcome, serialized
    failed = Failed(error=refusal)
    marker = failed.model_dump(mode="json")
    # A small terminal control record must still be written at a full allowance.
    # It closes the run and cannot route through an error handler to store more.
    await workflow_run_repo.update_run(
        db,
        run=run,
        update_data={
            "inline_result_bytes": run.inline_result_bytes
            + json_byte_size(marker, limit=(1 << 63) - 1)
        },
    )
    return replace(
        outcome, result=failed, run_output=None, webhook_response=None, waiting_agent_run_id=None
    ), marker


async def _reserve_settled_outcome(
    db: AsyncSession,
    run: WorkflowRun,
    node_run: NodeRun,
    begun: BegunAttempt,
    outcome: HandlerOutcome,
    serialized: dict[str, JsonValue],
    *,
    ended: bool = False,
) -> tuple[HandlerOutcome, dict[str, JsonValue]]:
    """Replace, rather than temporarily double-charge, a consumed interpreter cursor."""
    result = outcome.result
    owner = None
    if begun.definition.id == "code.python.actions" and node_run.resume_payload is not None:
        if ended or isinstance(result, (Completed, Failed, ScriptActionRequest)):
            owner = node_run
    elif (
        not ended and isinstance(result, Failed) and script_calls.child_alias(node_run) is not None
    ):
        # A failed child hands an error to its parent, not another value for
        # the VM. Its final failure releases the cursor before retaining either.
        owner = await script_calls.parent_of(db, run, node_run)
    if owner is not None:
        retry_pending = False
        if (
            not ended
            and isinstance(result, Failed)
            and result.error.retryable
            and begun.stands_in != "failure"
            and begun.retry_guarantee != "none"
        ):
            # The current failure counts toward the ceiling at settlement,
            # but its attempt has not yet been recorded as failed.
            policy = _retry_policy(await _graph_or_none(db, run), node_run)
            prior = await workflow_run_repo.count_failed_attempts(db, node_run_id=node_run.id)
            retry_pending = prior + 1 < _attempt_ceiling(policy)
        if not retry_pending:
            await script_calls.discard_cursor(db, run, owner, known_script=True)
    return await _bounded_inline_outcome(db, run, outcome, serialized)


async def settle(
    db: AsyncSession, *, begun: BegunAttempt, outcome: HandlerOutcome
) -> list[tuple[UUID, UUID]]:
    """Phase 4: persist the attempt's terminal outcome and advance the run.

    What the handler reported spending is booked onto the run on every path,
    including the ones that discard its result: the money was spent either
    way, and a cost that only lands on success is a budget with a hole in it.

    Returns the `(workflow_run_id, node_run_id)` of every node this settle
    made ready. Their outbox rows and jobs are already written in this
    transaction, so a worker claims them once it commits.
    """
    await hold_subject(db, LockScope.WORKFLOW_FILE_BYTES, begun.organization_id)
    await hold_subject(db, LockScope.WORKFLOW_INLINE_RESULTS_PER_ORG, begun.organization_id)
    run = await workflow_run_repo.get_run_by_id_for_update(db, begun.workflow_run_id)
    node_run = await workflow_run_repo.get_node_run_by_id_for_update(db, begun.node_run_id)
    attempt = await workflow_run_repo.get_attempt(db, begun.attempt_id)
    if run is None or node_run is None or attempt is None:
        logger.error(
            "workflow_dispatch_settle_missing_row", extra={"attempt_id": str(begun.attempt_id)}
        )
        return []
    ready = await _settle_loaded(
        db, begun=begun, outcome=outcome, run=run, node_run=node_run, attempt=attempt
    )
    # Whatever this settle did to the step, the run reads the most severe of its live steps.
    await refresh_run_status(db, run=run)
    return ready


async def _settle_loaded(
    db: AsyncSession,
    *,
    begun: BegunAttempt,
    outcome: HandlerOutcome,
    run: WorkflowRun,
    node_run: NodeRun,
    attempt: NodeAttempt,
) -> list[tuple[UUID, UUID]]:
    now = datetime.now(UTC)
    if attempt.agent_run_id is not None and attempt.status == NodeAttemptStatus.IN_FLIGHT.value:
        child = await agent_run_repo.get_run(
            db, attempt.agent_run_id, organization_id=run.organization_id
        )
        if child is not None and child.status != RunStatus.RUNNING.value:
            booked = await workflow_run_repo.booked_agent_segments(
                db, node_run_id=node_run.id, agent_run_id=child.id
            )
            # The runner records spend before raising. A handler's failure can
            # omit its cost report; the child's durable bill still owns it.
            # Settled/stale attempts cannot absorb a later continuation's bill.
            cumulative = max(Decimal(0), child.cost_usd - booked + attempt.cost)
            outcome = replace(
                outcome,
                cost=max(outcome.cost, cumulative),
                cost_is_partial=outcome.cost_is_partial or child.cost_is_partial,
            )
    # An outcome describes this handler invocation's cumulative spend. A duplicate
    # delivery adds nothing; a late result can refine what was known of the same try.
    cost_outcome = replace(outcome, cost=max(Decimal(0), outcome.cost - attempt.cost))
    run = await _book_cost(db, run=run, outcome=cost_outcome)
    if begun.definition.id in {
        "decide.yes_no",
        "decide.choose",
        "decide.score",
        "knowledge.search",
    }:
        await workflow_run_repo.record_node_spend(
            db,
            organization_id=run.organization_id,
            attempt_id=attempt.id,
            cost_usd=outcome.cost,
            cost_is_partial=outcome.cost_is_partial,
        )

    # A stale settle: the lease expired while the handler was genuinely still
    # running, `workflow-reconcile` already resolved this same attempt (to
    # `uncertain`, possibly dispatching a fresh one in its place), and only
    # afterward does the original, still-running handler finally return. That
    # verdict must not be silently overwritten by a late result arriving for
    # an attempt that is no longer "current" - `attempt.status` moving off
    # `in_flight` is exactly what says a different settle (or the reconciler)
    # already had the last word on this attempt. Its verdict stands; only
    # the cost it ran up is added to its row and the run's (above).
    if attempt.status != NodeAttemptStatus.IN_FLIGHT.value:
        logger.warning(
            "workflow_dispatch_settle_stale_attempt",
            extra={"attempt_id": str(attempt.id), "attempt_status": attempt.status},
        )
        await _book_attempt_cost(db, attempt=attempt, outcome=cost_outcome)
        await _keep_late_result(db, run=run, node_run=node_run, attempt=attempt, outcome=outcome)
        return []

    outcome, serialized_result = _persistable_outcome(outcome)
    result = outcome.result

    # A run that ended while this handler was running stays as it ended, and so does a
    # step that was cancelled by itself (a loop stopping an iteration): the attempt
    # still settles honestly - what actually happened is worth recording - but with no
    # run-status transition and no `_advance`. Whatever outbox row the step had was
    # closed when the run ended or the step was cancelled, so there is nothing left to
    # dispatch even if this had completed.
    if (
        WorkflowRunStatus(run.status).is_terminal
        or node_run.status == NodeRunStatus.CANCELLED.value
    ):
        outcome, serialized_result = await _reserve_settled_outcome(
            db, run, node_run, begun, outcome, serialized_result, ended=True
        )
        await _record_attempt(
            db, attempt=attempt, outcome=outcome, serialized_result=serialized_result, now=now
        )
        await _close_late_node(
            db,
            run=run,
            node_run=node_run,
            outcome=outcome,
            definition=begun.definition,
            stands_in=begun.stands_in,
            now=now,
        )
        # Only this attempt's own, still-open claim is closed: `cancel()`
        # already marked the row `cancelled`, and that record stays as it is.
        outbox = await workflow_run_repo.get_outbox_for_node_run_for_update(
            db, node_run_id=node_run.id
        )
        if _still_owns(outbox, begun.dispatch_token):
            await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
        return []

    # Locked, not merely read: `begin_attempt`'s own reclaim check needs this
    # same row, and a plain read here would only be true at the instant it
    # runs, not for the rest of this settle.
    outbox = await workflow_run_repo.get_outbox_for_node_run_for_update(db, node_run_id=node_run.id)
    # Fenced against a reclaimed claim: a handler that outlives its lease can
    # have this row reclaimed by another worker's `claim()` before this
    # (stale) call ever reaches here - `attempt.status` is still `in_flight`
    # at that point (nobody has resolved it yet), so the check above does not
    # catch it. Accepting this result anyway would close a row this settle no
    # longer owns and, for a `Completed` result, `_advance` past a node the
    # reclaiming worker's own `begin_attempt` may already be re-running -
    # a duplicate attempt for a node this settle is about to mark succeeded.
    # A row still carrying this token but already closed is the same verdict
    # from the other direction: somebody else had the last word on it.
    if not _still_owns(outbox, begun.dispatch_token):
        logger.warning(
            "workflow_dispatch_settle_lost_claim",
            extra={"node_run_id": str(node_run.id), "attempt_id": str(attempt.id)},
        )
        # The reclaimer resolves this attempt `uncertain` and keeps what is
        # booked on it by then.
        await _book_attempt_cost(db, attempt=attempt, outcome=cost_outcome)
        return []
    withdrawn: UUID | None = None
    if attempt.stop_requested_at is not None:
        withdrawn = outcome.waiting_agent_run_id if isinstance(outcome.result, Waiting) else None
        outcome, serialized_result = _persistable_outcome(_after_stop_request(outcome))
    outcome, serialized_result = await _reserve_settled_outcome(
        db, run, node_run, begun, outcome, serialized_result
    )
    result = outcome.result
    # Closed *before* dispatching to a `_settle_*` handler: `_settle_completed`
    # calls `_advance`, which decides the run is done by checking whether any
    # live outbox row remains - and this node's own row is still `claimed`
    # until this closes it. Checking that after closing it, rather than
    # before, is what makes "no live outbox left" actually mean it.
    await workflow_run_repo.mark_outbox_done(db, outbox=outbox)
    await _record_attempt(
        db, attempt=attempt, outcome=outcome, serialized_result=serialized_result, now=now
    )

    if isinstance(result, Completed):
        if outcome.run_output is not None:
            run = await workflow_run_repo.update_run(
                db, run=run, update_data={"output": outcome.run_output}
            )
        if outcome.webhook_response is not None and run.webhook_response is None:
            run = await workflow_run_repo.update_run(
                db, run=run, update_data={"webhook_response": outcome.webhook_response}
            )
        return await _settle_completed(
            db,
            run=run,
            node_run=node_run,
            definition=begun.definition,
            result=result,
            stands_in=begun.stands_in,
            now=now,
            node_input=_logged_input(begun),
        )
    if isinstance(result, Failed):
        if begun.stands_in == "failure":
            # The child already exhausted its own retries. Preserve its classification
            # for error.handle without starting the parent's retry schedule.
            return await _fail_for_good(
                db,
                run=run,
                graph=await _graph_or_none(db, run),
                node_run=node_run,
                error=result.error,
                now=now,
                node_input=_logged_input(begun),
            )
        ready = await _settle_failed(
            db,
            run=run,
            node_run=node_run,
            attempt=attempt,
            result=result,
            now=now,
            node_input=_logged_input(begun),
        )
        if withdrawn is not None:
            await cleanup.withdraw_late_wait(
                db,
                run=run,
                node_run=node_run,
                waiting_agent_run_id=withdrawn,
                reason="Stopped from its workflow step",
            )
        return ready
    if isinstance(result, ScriptActionRequest):
        return await _park_script(db, run, node_run, result, now)
    if isinstance(result, Waiting):
        await _settle_waiting(
            db,
            run=run,
            node_run=node_run,
            attempt=attempt,
            result=result,
            waiting_agent_run_id=outcome.waiting_agent_run_id,
        )
    elif isinstance(result, Uncertain):
        await _settle_uncertain(db, run=run, node_run=node_run, result=result)
    else:  # pragma: no cover - NodeResult is a closed discriminated union
        raise TypeError(f"Unknown NodeResult variant: {result!r}")
    return []


async def _keep_late_result(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    attempt: NodeAttempt,
    outcome: HandlerOutcome,
) -> None:
    """Keep the result of an attempt that was given up on, for a person to use.

    Only a completed result of a try the reconciler resolved `uncertain`, on a step still
    waiting for a person: that is the one result someone can still choose to take. It is
    checked and bounded like any stored result, and one that is invalid or too large for
    the allowance is dropped with a log line - it never fails the run. The attempt's
    verdict stands; the result is stored beside it, once: a duplicate delivery keeps
    the first and books nothing again.
    """
    if (
        attempt.late_result is not None
        or attempt.status != NodeAttemptStatus.UNCERTAIN.value
        or node_run.status != NodeRunStatus.NEEDS_ATTENTION.value
        or not isinstance(outcome.result, Completed)
    ):
        return
    persistable, serialized = _persistable_outcome(outcome)
    if not isinstance(persistable.result, Completed):
        logger.warning("workflow_late_result_dropped", extra={"attempt_id": str(attempt.id)})
        return
    refusal = await _reserve_inline_result(db, run, json_byte_size(serialized, limit=(1 << 63) - 1))
    if refusal is not None:
        logger.warning("workflow_late_result_dropped", extra={"attempt_id": str(attempt.id)})
        return
    await workflow_run_repo.store_late_result(db, attempt=attempt, late_result=serialized)


async def resolve_needs_attention(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    latest: NodeAttempt | None,
    choice: StepChoice,
    now: datetime,
) -> list[tuple[UUID, UUID]]:
    """Resolve a step waiting for a person, on the run it is in.

    The caller holds the run's and the step's locks, and has checked that the step
    needs attention and that the run is live; `latest` is the step's latest try, if any. Nothing else of the run is touched -
    siblings, approvals, timers and called runs go on as they were.

    - `run_again`: the step is queued for a new try.
    - `use_error_route`: the step fails the way its policy routes a failure - by its
      `error` port, or into its loop's item-error policy.
    - `fail_run`: the step fails and ends the run, however the graph is wired, so an
      error workflow starts.
    - `use_late_result`: the result the step reported after its try was given up on is
      recorded as the output of a try of the dispatcher's own, and the run goes on from
      it.

    Returns the `(workflow_run_id, node_run_id)` of every step this made ready; their
    dispatch rows and jobs are already written in this transaction.

    Raises:
        WorkflowStepNotResolvableError: A concurrent write already queued the step
            (`not_needing_attention`), it has no error route (`no_error_route`) or no
            late result arrived (`no_late_result`).
    """
    # Read before any savepoint: a rolled-back one expires what the session holds.
    run_id, node_run_id = run.id, node_run.id

    def refuse(
        reason: Literal["not_needing_attention", "no_error_route", "no_late_result"],
    ) -> WorkflowStepNotResolvableError:
        return WorkflowStepNotResolvableError(run_id=run_id, node_run_id=node_run_id, reason=reason)

    # A refusal below rolls the request back, event included.
    await events.append(
        db,
        run=run,
        kind=events.EventKind.NODE_RESOLVED,
        node_run_id=node_run.id,
        payload={"choice": choice, "attempt_no": latest.attempt_no if latest else 0},
    )

    if choice == "run_again":
        try:
            async with db.begin_nested():
                await workflow_run_repo.update_node_run(
                    db,
                    node_run=node_run,
                    update_data={
                        "status": NodeRunStatus.PENDING.value,
                        "waiting_reason": None,
                        "waiting_agent_run_id": None,
                    },
                )
                await dispatch_queue.queue_dispatch(db, run=run, node_run_id=node_run_id)
        except IntegrityError as exc:
            raise refuse("not_needing_attention") from exc
        return [(run_id, node_run_id)]

    if choice == "use_late_result":
        if latest is None or latest.late_result is None:
            raise refuse("no_late_result")
        return await _use_late_result(
            db,
            run=run,
            node_run=node_run,
            after_attempt_no=latest.attempt_no,
            late=latest.late_result,
            now=now,
        )

    graph = await _graph_or_none(db, run)
    node = graph.node_by_id.get(node_run.node_instance_id) if graph is not None else None
    routed = choice == "use_error_route"
    scope = (
        node_run.scope_path[:-1]
        if script_calls.child_alias(node_run) is not None
        else node_run.scope_path
    )
    if routed and (node is None or not (node.routes_errors or _loop_of(scope))):
        raise refuse("no_error_route")
    error = WorkflowError(
        code=STEP_MARKED_FAILED,
        message="A person treated this step as failed",
        bypassable=routed,
    )
    if routed and node is not None:
        # A failure that is routed is read back from the step's latest try - by the error
        # handler it leaves to, or the loop collecting it - so the dispatcher records one,
        # as `_use_late_result` does, rather than leaving the uncertain try with no error.
        marker = await workflow_run_repo.create_attempt(
            db,
            organization_id=run.organization_id,
            node_run_id=node_run.id,
            attempt_no=(latest.attempt_no if latest else 0) + 1,
            idempotency_key=idempotency_key(
                organization_id=run.organization_id,
                workflow_run_id=run.id,
                node_instance_id=node.id,
                scope_path=node_run.scope_path,
            ),
            retry_guarantee=None,
            started_at=now,
        )
        await workflow_run_repo.settle_attempt(
            db,
            attempt=marker,
            status=NodeAttemptStatus.FAILED.value,
            result=Failed(error=error).model_dump(mode="json"),
            cost=Decimal(0),
            cost_is_partial=False,
            ended_at=now,
        )
    return await _fail_for_good(db, run=run, graph=graph, node_run=node_run, error=error, now=now)


async def _use_late_result(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    after_attempt_no: int,
    late: dict[str, Any],
    now: datetime,
) -> list[tuple[UUID, UUID]]:
    """Take the result a step reported late as the step's own, and go on from it.

    The inline allowance is not charged again: `_keep_late_result` reserved these
    bytes when it stored the result, and a normal settle counts a result once for the
    attempt row and the output it also writes. Counting here too would charge a person
    for choosing a result the run had already been charged for, and could refuse the
    choice after the fact. The copy left on the resolved attempt is the single extra.
    """
    graph = await resolve_graph(db, run)
    node = graph.node_by_id[node_run.node_instance_id]
    if node.definition_id in _REPORTS:
        # A step that answers the run re-states its answer when it runs; its late result
        # has no handler here to do that, so it is never offered.
        raise WorkflowStepNotResolvableError(
            run_id=run.id, node_run_id=node_run.id, reason="no_late_result"
        )
    alias = script_calls.child_alias(node_run)
    definition = (
        _script_binding(node, alias).definition()
        if alias is not None
        else _registry.get(node.definition_id, node.definition_version)
    )
    # The dispatcher's own record of a try, like a loop's collected results: no handler
    # ran, so it has no retry guarantee and shows as no try of the step.
    own = await workflow_run_repo.create_attempt(
        db,
        organization_id=run.organization_id,
        node_run_id=node_run.id,
        attempt_no=after_attempt_no + 1,
        idempotency_key=idempotency_key(
            organization_id=run.organization_id,
            workflow_run_id=run.id,
            node_instance_id=node.id,
            scope_path=node_run.scope_path,
        ),
        retry_guarantee=None,
        started_at=now,
    )
    await workflow_run_repo.settle_attempt(
        db,
        attempt=own,
        status=NodeAttemptStatus.COMPLETED.value,
        result=late,
        cost=Decimal(0),
        cost_is_partial=False,
        ended_at=now,
    )
    return await _settle_completed(
        db,
        run=run,
        node_run=node_run,
        definition=definition,
        result=Completed[KnownOutput](output=KnownOutput(late["output"])),
        stands_in=None,
        now=now,
    )


async def _book_cost(db: AsyncSession, *, run: WorkflowRun, outcome: HandlerOutcome) -> WorkflowRun:
    """Add what the handler reported spending to the run's total, under its lock."""
    if outcome.cost == 0 and not outcome.cost_is_partial:
        return run
    updated = await workflow_run_repo.update_run(
        db,
        run=run,
        update_data=budget.accumulate(
            run, cost=outcome.cost, cost_is_partial=outcome.cost_is_partial
        ),
    )
    parent_node_id = run.parent_node_run_id
    visited = {run.id}
    while parent_node_id is not None:
        step = await workflow_run_repo.get_node_run_by_id(db, parent_node_id)
        parent = (
            await workflow_run_repo.get_run_by_id_for_update(db, step.workflow_run_id)
            if step is not None
            else None
        )
        if parent is None or parent.id in visited:
            break
        visited.add(parent.id)
        child_cost, capped = budget.saturating_add(parent.child_cost or Decimal(0), outcome.cost)
        await workflow_run_repo.update_run(
            db,
            run=parent,
            update_data={
                "child_cost": child_cost,
                "cost_is_partial": parent.cost_is_partial or outcome.cost_is_partial or capped,
            },
        )
        parent_node_id = parent.parent_node_run_id
    return updated


async def _book_attempt_cost(
    db: AsyncSession, *, attempt: NodeAttempt, outcome: HandlerOutcome
) -> None:
    """Add a discarded result's cost to its attempt row, leaving the verdict alone."""
    if outcome.cost == 0 and not outcome.cost_is_partial:
        return
    cost, capped = budget.saturating_add(attempt.cost, outcome.cost)
    await workflow_run_repo.book_attempt_cost(
        db,
        attempt=attempt,
        cost=cost,
        cost_is_partial=attempt.cost_is_partial or outcome.cost_is_partial or capped,
    )


async def _record_attempt(
    db: AsyncSession,
    *,
    attempt: NodeAttempt,
    outcome: HandlerOutcome,
    serialized_result: dict[str, JsonValue],
    now: datetime,
) -> None:
    """Write the attempt's terminal row: what happened, and what it cost."""
    await workflow_run_repo.settle_attempt(
        db,
        attempt=attempt,
        status=_attempt_status(outcome.result),
        result=serialized_result,
        cost=outcome.cost,
        cost_is_partial=outcome.cost_is_partial,
        ended_at=now,
    )


def _logged_input(begun: BegunAttempt) -> dict[str, Any] | None:
    """What the step was called with, as a Quick Log line may read it."""
    if begun.handler_input is None:
        return None
    return begun.handler_input.model_dump(mode="json")


async def _settle_completed(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    definition: NodeDefinition,
    result: Completed[Any],
    stands_in: StandIn | None,
    now: datetime,
    node_input: dict[str, Any] | None = None,
) -> list[tuple[UUID, UUID]]:
    if definition.id == FOREACH:
        # The loop's handler only froze its list: the loop itself stays
        # `running` until its last iteration ends (`_close_loop`).
        manifest = ForeachManifest.model_validate(result.output.model_dump(mode="json"))
        return await _enter_loop(db, run=run, loop_run=node_run, items=manifest.items)
    await workflow_run_repo.update_node_run(
        db,
        node_run=node_run,
        update_data={
            "status": NodeRunStatus.SUCCEEDED.value,
            "ended_at": now,
            "waiting_reason": None,
            "resume_token": None,
            "waiting_agent_run_id": None,
        },
    )
    await events.append(db, run=run, kind=events.EventKind.NODE_COMPLETED, node_run_id=node_run.id)
    if script_calls.child_alias(node_run) is not None:
        parent = await script_calls.parent_of(db, run, node_run)
        await dispatch_queue.queue_dispatch(db, run=run, node_run_id=parent.id)
        return [(run.id, parent.id)]
    if definition.id == "code.python.actions" and node_run.resume_payload is not None:
        # A late result chosen by an operator did not pass through ordinary settlement.
        await script_calls.discard_cursor(db, run, node_run, known_script=True)
    graph = await _graph_or_none(db, run)
    # A step switched off, or one a retry run reuses, did nothing to log.
    if graph is not None and stands_in in (None, "pinned"):
        await quick_log.log_completed(
            db,
            run=run,
            graph=graph,
            node_run=node_run,
            definition=definition,
            output=result.output.model_dump(mode="json"),
            is_pinned=stands_in == "pinned",
            node_input=node_input,
        )
    return await _advance(
        db,
        run=run,
        completed_node_instance_id=node_run.node_instance_id,
        scope_path=node_run.scope_path,
        graph=graph,
    )


async def _replace_script_state(
    db: AsyncSession,
    run: WorkflowRun,
    parent: NodeRun,
    state: dict[str, JsonValue],
) -> WorkflowError | None:
    """Account only the currently retained private cursor, not every previous VM snapshot."""
    delta = json_byte_size(state, limit=2**63 - 1) - script_calls.cursor_bytes(parent)
    if delta > 0:
        refusal = await _reserve_inline_result(db, run, delta)
        if refusal is not None:
            return refusal
    elif delta < 0:
        await workflow_run_repo.update_run(
            db, run=run, update_data={"inline_result_bytes": run.inline_result_bytes + delta}
        )
    await workflow_run_repo.update_node_run(
        db, node_run=parent, update_data={"resume_payload": state}
    )
    return None


async def _park_script(
    db: AsyncSession,
    run: WorkflowRun,
    parent: NodeRun,
    request: ScriptActionRequest,
    now: datetime,
) -> list[tuple[UUID, UUID]]:
    """Commit the VM state, child row and child's dispatch as one fenced transition."""
    limit = settings.WORKFLOW_RUN_MAX_NODE_RUNS
    if await workflow_run_repo.count_node_runs(db, workflow_run_id=run.id) >= limit:
        error = WorkflowError(
            code="NODE_RUN_LIMIT",
            message=f"This run would take more than {limit} steps",
            bypassable=False,
        )
    else:
        error = await _replace_script_state(db, run, parent, request.model_dump(mode="json"))
    if error is not None:
        await _fail_node_and_run(db, run=run, node_run=parent, error=error, now=now)
        return []
    child = await workflow_run_repo.create_node_run(
        db,
        organization_id=run.organization_id,
        workflow_run_id=run.id,
        node_instance_id=parent.node_instance_id,
        scope_path=script_calls.child_scope(parent, request),
    )
    await workflow_run_repo.update_node_run(
        db,
        node_run=parent,
        update_data={
            "status": NodeRunStatus.WAITING.value,
            "waiting_reason": WaitingReason.EXTERNAL_EVENT.value,
            "resume_token": str(parent.id),
        },
    )
    await events.append(
        db,
        run=run,
        kind=events.EventKind.NODE_WAITING,
        node_run_id=parent.id,
        payload={"reason": request.reason, "action": request.alias, "index": request.index},
    )
    await dispatch_queue.queue_dispatch(db, run=run, node_run_id=child.id)
    return [(run.id, child.id)]


async def _settle_waiting(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    attempt: NodeAttempt,
    result: Waiting,
    waiting_agent_run_id: UUID | None,
) -> None:
    called: WorkflowRun | None = None
    if result.reason == WaitingReason.QUESTION.value and waiting_agent_run_id is None:
        await _escalate(
            db,
            run=run,
            node_run=node_run,
            detail="Node declared a question wait with no agent run to resume it",
        )
        return
    if result.reason == WaitingReason.EXTERNAL_EVENT.value:
        # The one external event a workflow run delivers is the end of a run a
        # `workflow.run` step called (`delivery.wake_caller`). A step waiting on
        # anything else would be stranded for ever; a person looks at
        # `needs_attention`.
        called = await workflow_run_repo.get_run_called_by(db, node_run_id=node_run.id)
        if called is None:
            await _escalate(
                db,
                run=run,
                node_run=node_run,
                detail="Node waited for an external event, which workflow runs cannot deliver yet",
            )
            return
    if (
        result.reason == WaitingReason.APPROVAL.value
        and waiting_agent_run_id is None
        and not await workflow_approval_repo.has_pending(db, node_run.id)
    ):
        # The one invariant that makes an approval wait durable: a handler
        # declaring `Waiting(reason="approval")` must leave something a wake can
        # find it by - the `agent_runs` row it reported through
        # `context.report_waiting_agent_run`, or the pending `workflow_approvals`
        # row a `human.approval` step wrote for this node run. Without either,
        # neither the direct wakes nor `workflow-reconcile`'s backstops have
        # anything to key off to ever find this node again. Parking it as an
        # ordinary `waiting_approval` node would be silently unrecoverable;
        # `needs_attention` at least puts it somewhere a person looks.
        await _escalate(
            db,
            run=run,
            node_run=node_run,
            detail="Node declared an approval wait with no agent run to resume it",
        )
        return

    # `resume_token` is a structural invariant, not something a handler is
    # trusted to have gotten right - it is always this NodeRun's own id.
    await workflow_run_repo.update_node_run(
        db,
        node_run=node_run,
        update_data={
            "status": NodeRunStatus.WAITING.value,
            "waiting_reason": result.reason,
            "resume_token": str(node_run.id),
            "waiting_agent_run_id": waiting_agent_run_id,
        },
    )
    await events.append(
        db,
        run=run,
        kind=events.EventKind.NODE_WAITING,
        node_run_id=node_run.id,
        payload={"reason": result.reason},
    )
    if called is not None:
        # Waiting on a run of its own making: this run goes on running. The
        # called run may have ended before this step parked, when its wake found
        # nothing waiting - so the step is woken now instead of never.
        if WorkflowRunStatus(called.status).is_terminal:
            await dispatch_queue.queue_dispatch(
                db,
                run=run,
                node_run_id=node_run.id,
            )
        return
    if result.reason == WaitingReason.TIMER.value:
        # The step's own clock: its dispatch row comes due when the wait does, so
        # a worker restart loses nothing, and the run goes on running meanwhile.
        await dispatch_queue.queue_dispatch(
            db,
            run=run,
            node_run_id=node_run.id,
            available_at=None
            if isinstance(result, channel_buttons.ButtonWait)
            and await channel_buttons.selection(db, attempt, result) is not None
            else result.resume_at,
        )
        return
    await refresh_run_status(db, run=run)
    if result.reason == WaitingReason.QUESTION.value and waiting_agent_run_id is not None:
        child = await agent_run_repo.get_run(
            db, waiting_agent_run_id, organization_id=run.organization_id
        )
        if child is not None and questions.ready(child):
            # An answer or expiry may have committed before this wait was visible.
            await dispatch_queue.queue_dispatch(db, run=run, node_run_id=node_run.id)
    if result.reason == WaitingReason.RETRY_BACKOFF.value:
        # The wake is the outbox row itself, due once the backoff has passed -
        # the same capped schedule a retryable failure gets, stepped by the
        # attempt number. A wait does not count against the retry ceiling, so
        # only the run's deadline, budget or a cancel bounds how often a
        # handler asks for one.
        await dispatch_queue.queue_dispatch(
            db,
            run=run,
            node_run_id=node_run.id,
            delay=timedelta(seconds=_backoff_seconds(attempt.attempt_no)),
        )


async def _escalate(db: AsyncSession, *, run: WorkflowRun, node_run: NodeRun, detail: str) -> None:
    """Park the node and its run in `needs_attention`, for a person to resolve."""
    await workflow_run_repo.update_node_run(
        db,
        node_run=node_run,
        update_data={
            "status": NodeRunStatus.NEEDS_ATTENTION.value,
            "waiting_reason": None,
            "waiting_agent_run_id": None,
        },
    )
    await events.append(
        db,
        run=run,
        kind=events.EventKind.NODE_UNCERTAIN,
        node_run_id=node_run.id,
        payload={"detail": detail},
    )
    await refresh_run_status(db, run=run)
    await events.append(
        db, run=run, kind=events.EventKind.RUN_NEEDS_ATTENTION, node_run_id=node_run.id
    )


async def _settle_failed(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    attempt: NodeAttempt,
    result: Failed,
    now: datetime,
    node_input: dict[str, Any] | None = None,
) -> list[tuple[UUID, UUID]]:
    """Retry a failure the node's schedule still allows, or fail the node for good.

    Retried only when the call is safe to repeat (`retry_guarantee` not `none`)
    and the node says this failure is worth another try (`retryable`) - a
    validation error or a revision conflict is not, however patient the policy -
    up to the node's own `policy.retry`, or the deployment's schedule without one.
    """
    graph = await _graph_or_none(db, run)
    retry = _retry_policy(graph, node_run)
    retryable = attempt.retry_guarantee != RetryGuarantee.NONE.value and result.error.retryable
    # Counted over failed and interrupted attempts only (this one included,
    # recorded before this runs): a wait is not a failure.
    failures = await workflow_run_repo.count_failed_attempts(db, node_run_id=node_run.id)
    if retryable and failures < _attempt_ceiling(retry):
        await workflow_run_repo.update_node_run(
            db,
            node_run=node_run,
            update_data={
                "status": NodeRunStatus.WAITING.value,
                "waiting_reason": WaitingReason.RETRY_BACKOFF.value,
                # The agent run a resumed attempt consumed is not the next
                # attempt's to resume again.
                "waiting_agent_run_id": None,
            },
        )
        await events.append(
            db,
            run=run,
            kind=events.EventKind.NODE_RETRYING,
            node_run_id=node_run.id,
            payload={
                "attempt_no": attempt.attempt_no,
                "failed_attempts": failures,
                "error": result.error.code,
            },
        )
        await refresh_run_status(db, run=run)
        await dispatch_queue.queue_dispatch(
            db,
            run=run,
            node_run_id=node_run.id,
            delay=timedelta(seconds=_backoff_seconds(failures, retry)),
        )
        return []

    return await _fail_for_good(
        db,
        run=run,
        graph=graph,
        node_run=node_run,
        error=result.error,
        now=now,
        node_input=node_input,
    )


async def _fail_for_good(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    graph: WorkflowGraph | None,
    node_run: NodeRun,
    error: WorkflowError,
    now: datetime,
    node_input: dict[str, Any] | None = None,
) -> list[tuple[UUID, UUID]]:
    """A node that will not run again failed: route it, let its loop absorb it, or end the run.

    In that order. A node whose policy routes its errors leaves by its `error`
    port and the run goes on. Inside a loop, the loop's item-error policy decides:
    `collect` records the failure in that item's place: the iteration's other legs
    run on, what only the failed leg led to is skipped, and the next iteration
    starts once nothing in this one is live. `stop` cancels the iteration's other
    live steps and fails the loop itself with this error - naming the iteration's
    scope path - which is then decided the same way one level up.
    Anything else fails the run. A failure that is not `bypassable` - revoked
    access, a spent budget - ends the run however the graph is wired.
    """
    if script_calls.child_alias(node_run) is not None:
        parent = await script_calls.parent_of(db, run, node_run)
        await _end_node(
            db, run=run, node_run=node_run, status=NodeRunStatus.FAILED, now=now, error=error
        )
        refusal = await _replace_script_state(
            db, run, parent, {"child_error": error.model_dump(mode="json")}
        )
        if refusal is not None:
            await _fail_node_and_run(db, run=run, node_run=parent, now=now, error=refusal)
            return []
        await dispatch_queue.queue_dispatch(db, run=run, node_run_id=parent.id)
        return [(run.id, parent.id)]
    node = graph.node_by_id.get(node_run.node_instance_id) if graph is not None else None
    if graph is not None and node is not None:
        # Only a failure that leaves by the `error` port follows the log's `outputs`.
        routed = error.bypassable and node.routes_errors
        await quick_log.log_failed(
            db,
            run=run,
            graph=graph,
            node_run=node_run,
            error=error,
            routed=routed,
            node_input=node_input,
        )
    if graph is None or node is None or not error.bypassable:
        await _fail_node_and_run(db, run=run, node_run=node_run, error=error, now=now)
        return []
    if node.routes_errors:
        await _end_node(
            db, run=run, node_run=node_run, status=NodeRunStatus.FAILED, now=now, error=error
        )
        return await _advance(
            db,
            run=run,
            completed_node_instance_id=node.id,
            scope_path=node_run.scope_path,
            graph=graph,
        )
    loop_id = _loop_of(node_run.scope_path)
    if loop_id is None:
        await _fail_node_and_run(db, run=run, node_run=node_run, error=error, now=now)
        return []
    await _end_node(
        db, run=run, node_run=node_run, status=NodeRunStatus.FAILED, now=now, error=error
    )
    loop_config = ForeachConfig.model_validate(graph.node_by_id[loop_id].config)
    if loop_config.item_error_policy == "collect":
        # The failure is this item's to report; its other legs carry on to the end of the
        # iteration. What only the failed leg led to is skipped, and the iteration ends
        # once nothing in it is live.
        return await _advance(
            db,
            run=run,
            completed_node_instance_id=node.id,
            scope_path=node_run.scope_path,
            graph=graph,
        )
    # Under `stop` the iteration ends here: whatever else it had under way is stopped
    # before the loop fails, so nothing of it runs on beside a failed loop.
    depth = len(node_run.scope_path)
    siblings = [
        live
        for live in await workflow_run_repo.list_live_node_runs(db, workflow_run_id=run.id)
        if live.scope_path[:depth] == node_run.scope_path
    ]
    await cleanup.stop_node_work(db, run=run, node_runs=siblings, now=now)
    loop_run = await _loop_run(db, run=run, scope_path=node_run.scope_path)
    details = (
        error.details
        if "scope_path" in error.details
        else {**error.details, "scope_path": node_run.scope_path}
    )
    return await _fail_for_good(
        db,
        run=run,
        graph=graph,
        node_run=loop_run,
        error=error.model_copy(update={"details": details}),
        now=now,
    )


async def _fail_node_and_run(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    node_run: NodeRun,
    error: WorkflowError,
    now: datetime,
) -> None:
    """A node that ran and will not run again fails, and takes its run with it."""
    await _end_run(
        db,
        run=run,
        node_run=node_run,
        run_status=WorkflowRunStatus.FAILED,
        node_status=NodeRunStatus.FAILED,
        event=events.EventKind.RUN_FAILED,
        error=error,
        now=now,
    )


async def _settle_uncertain(
    db: AsyncSession, *, run: WorkflowRun, node_run: NodeRun, result: Uncertain
) -> None:
    await _escalate(db, run=run, node_run=node_run, detail=result.detail)


async def _advance(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    completed_node_instance_id: UUID,
    scope_path: ScopePath,
    graph: WorkflowGraph | None = None,
) -> list[tuple[UUID, UUID]]:
    """After a node settles: queue what is now ready, skip what is now
    unreachable, and close out its iteration - or the run - once nothing is left.

    An edge is **live** when its source left through that edge's port: every
    output port but `error` of a node that succeeded, only the one a branching
    node chose (`NodeDefinition.routes`, read off the stored output), and only
    `error` of a node that failed through it. A target is decided once every one
    of its predecessors has settled and is then judged by `evaluate_join` over its
    wires (live, dead, or failed - a source that failed in a loop under `collect`
    without routing its error): it runs when at least one wire is live and none
    failed, and is `skipped` - with no attempt and no outbox row - otherwise. A
    Merge waiting for all that only some legs reached is `incomplete`: its row is
    created and the run fails `JOIN_INCOMPLETE`, since publishing refuses such a
    graph and only an older stored one can reach it. A skip settles too, so it is decided onward the same way, which is how an
    untaken branch is skipped node by node until it reaches the `logic.merge`
    that rejoins the taken one.

    Only targets in the same scope are decided here - within one iteration, or at
    the top level. A loop's body is entered by iteration (`_start_iteration`),
    never by following its `body` edge. Called under the run's lock, so two
    settles of one run never decide the same target at once.

    Returns the `(run, node run)` pairs it queued a job for.
    """
    graph = graph or await resolve_graph(db, run)
    node_scope = node_scope_map(graph)
    level = _loop_of(scope_path)
    decided = _AdvanceState(db, run=run, graph=graph, scope_path=scope_path)
    limit = settings.WORKFLOW_RUN_MAX_NODE_RUNS
    existing: int | None = None
    ready_pairs: list[tuple[UUID, UUID]] = []
    frontier = [completed_node_instance_id]
    while frontier:
        source_id = frontier.pop()
        targets = dict.fromkeys(
            edge.target_node_id
            for edge in graph.edges
            if edge.source_node_id == source_id and node_scope.get(edge.target_node_id) == level
        )
        for target_id in targets:
            if target_id not in graph.node_by_id or await decided.node_run(target_id) is not None:
                continue
            verdict = await decided.verdict(target_id)
            if verdict is None:
                continue
            # Iteration admission checks the body size, but script calls and nested
            # iterations can consume capacity before its remaining rows are created.
            if existing is None:
                existing = await workflow_run_repo.count_node_runs(db, workflow_run_id=run.id)
            if existing >= limit:
                source = await decided.node_run(source_id)
                assert source is not None  # A decided target has all its predecessors.
                await _end_run(
                    db,
                    run=run,
                    node_run=source,
                    run_status=WorkflowRunStatus.FAILED,
                    node_status=None,
                    event=events.EventKind.RUN_FAILED,
                    error=WorkflowError(
                        code="NODE_RUN_LIMIT",
                        message=f"This run would take more than {limit} steps",
                        details={"limit": limit, "node_instance_id": str(target_id)},
                        bypassable=False,
                    ),
                    now=datetime.now(UTC),
                )
                return []
            runs = verdict != "skip"
            node_run = await _create_decided_node_run(
                db, run=run, target_id=target_id, runs=runs, scope_path=scope_path
            )
            if node_run is None:
                continue
            existing += 1
            decided.remember(target_id, node_run)
            if verdict == "incomplete":
                # A Merge waiting for all, reached by only some of its legs. Publishing
                # refuses such a graph; one stored before that rule ends the run, naming
                # the step, rather than running it on part of what it waits for.
                await _fail_node_and_run(
                    db,
                    run=run,
                    node_run=node_run,
                    error=WorkflowError(
                        code="JOIN_INCOMPLETE",
                        message="Only some of the branches that run together reached this step",
                        details={"node_instance_id": str(target_id)},
                        bypassable=False,
                    ),
                    now=datetime.now(UTC),
                )
                return []
            if runs:
                # Its job commits with this transaction, so the next node starts
                # as soon as its predecessor settles.
                await dispatch_queue.queue_dispatch(
                    db,
                    run=run,
                    node_run_id=node_run.id,
                )
                ready_pairs.append((run.id, node_run.id))
            else:
                await events.append(
                    db, run=run, kind=events.EventKind.NODE_SKIPPED, node_run_id=node_run.id
                )
                frontier.append(target_id)
    if scope_path:
        return ready_pairs + await _end_iteration_if_settled(
            db, run=run, graph=graph, scope_path=scope_path
        )
    await _succeed_if_finished(db, run=run, graph=graph)
    return ready_pairs


class _AdvanceState:
    """One `_advance` call's reads of one scope's node rows and their chosen ports.

    Cached for the call, not beyond it: a target reached from several edges,
    or a predecessor shared by several targets, is read once, and a row this
    call just created is known without reading it back.
    """

    def __init__(
        self, db: AsyncSession, *, run: WorkflowRun, graph: WorkflowGraph, scope_path: ScopePath
    ) -> None:
        self._db = db
        self._run = run
        self._graph = graph
        self._scope_path = scope_path
        self._node_runs: dict[UUID, NodeRun | None] = {}
        self._ports: dict[UUID, frozenset[str] | None] = {}

    def remember(self, node_id: UUID, node_run: NodeRun) -> None:
        self._node_runs[node_id] = node_run

    async def node_run(self, node_id: UUID) -> NodeRun | None:
        if node_id not in self._node_runs:
            self._node_runs[node_id] = await workflow_run_repo.get_node_run_by_identity(
                self._db,
                workflow_run_id=self._run.id,
                node_instance_id=node_id,
                scope_path=self._scope_path,
            )
        return self._node_runs[node_id]

    async def verdict(self, target_id: UUID) -> JoinVerdict | None:
        """Whether `target_id` runs, is skipped, or - waiting for all - was reached by
        only some of its legs; `None` while a predecessor is still to settle.

        A step with one incoming wire keeps the plain rule: live runs it, dead skips it.
        """
        wires: list[WireState] = []
        for edge in self._distinct_edges(target_id):
            predecessor = await self.node_run(edge.source_node_id)
            if predecessor is None or predecessor.status not in _SETTLED:
                return None
            wires.append(await self._wire_state(predecessor, edge.source_port))
        node = self._graph.node_by_id[target_id]
        waits_for_all = False
        if node.definition_id == MERGE:
            waits_for_all = node.config.get("wait_for") == "all"
        return evaluate_join(wires, wait_for_all=waits_for_all)

    def _distinct_edges(self, target_id: UUID) -> list[Edge]:
        """One edge per (source, port) into `target_id`."""
        seen: dict[tuple[UUID, str], Edge] = {}
        for edge in self._graph.edges:
            if edge.target_node_id == target_id:
                seen.setdefault((edge.source_node_id, edge.source_port), edge)
        return list(seen.values())

    async def _wire_state(self, predecessor: NodeRun, port: str) -> WireState:
        if await self._leaves_by(predecessor, port):
            return "live"
        source = self._graph.node_by_id[predecessor.node_instance_id]
        # Only reachable in a loop under `collect`: the failure is already the
        # iteration's to report, and its other legs are not handed what it never made.
        if (
            predecessor.status == NodeRunStatus.FAILED.value
            and not source.routes_errors
            and port != ERROR_PORT
        ):
            return "failed"
        return "dead"

    async def arrived_by_wire(self, target_id: UUID) -> list[tuple[Edge, dict[str, Any] | None]]:
        """Each live wire into `target_id` with what its source carried, once settled."""
        arrived: list[tuple[Edge, dict[str, Any] | None]] = []
        for edge in self._distinct_edges(target_id):
            predecessor = await self.node_run(edge.source_node_id)
            if (
                predecessor is not None
                and predecessor.status in _SETTLED
                and await self._leaves_by(predecessor, edge.source_port)
            ):
                arrived.append((edge, await self._carried(predecessor)))
        return arrived

    async def arrived_output(self, target_id: UUID) -> dict[str, Any] | None:
        """What the one live edge `target_id` was reached through carries.

        What a `logic.merge` passes on - of its incoming branches exactly one ran,
        and rule 4 lets it bind to neither - and what an `error.handle` handles:
        the `WorkflowError` of the node that failed through its `error` port.
        `None` when no edge, or more than one, is live.
        """
        arrived: list[dict[str, Any] | None] = []
        for edge in self._graph.edges:
            if edge.target_node_id != target_id:
                continue
            predecessor = await self.node_run(edge.source_node_id)
            if predecessor is None or predecessor.status not in _SETTLED:
                continue
            if await self._leaves_by(predecessor, edge.source_port):
                arrived.append(await self._carried(predecessor))
        return arrived[0] if len(arrived) == 1 else None

    async def _leaves_by(self, node_run: NodeRun, port: str) -> bool:
        """Whether a settled node left through `port`."""
        if node_run.status == NodeRunStatus.FAILED.value:
            return port == ERROR_PORT
        if node_run.status != NodeRunStatus.SUCCEEDED.value:
            return False
        chosen = await self._chosen_ports(node_run)
        return port != ERROR_PORT if chosen is None else port in chosen

    async def _carried(self, node_run: NodeRun) -> dict[str, Any] | None:
        latest = await workflow_run_repo.get_latest_attempt(self._db, node_run_id=node_run.id)
        if latest is None or latest.result is None:
            return None
        key = "error" if node_run.status == NodeRunStatus.FAILED.value else "output"
        return latest.result.get(key)

    async def _chosen_ports(self, node_run: NodeRun) -> frozenset[str] | None:
        """The ports a succeeded node left by, or `None` for all but `error`."""
        node_id = node_run.node_instance_id
        if node_id not in self._ports:
            node = self._graph.node_by_id[node_id]
            definition = _registry.get(node.definition_id, node.definition_version)
            self._ports[node_id] = (
                None
                if definition.routes is None
                else definition.routes(await self._carried(node_run))
            )
        return self._ports[node_id]


async def _create_decided_node_run(
    db: AsyncSession, *, run: WorkflowRun, target_id: UUID, runs: bool, scope_path: ScopePath
) -> NodeRun | None:
    """Create `target_id`'s `NodeRun` in `scope_path`, `pending` or already `skipped`.

    The unique index on `(workflow_run_id, node_instance_id, scope_path)` is
    what finally decides a race to create it; the loser reads its own
    `IntegrityError` back as "already created" inside a savepoint, the shape
    `UserService.confirm_email_change` uses for its own insert race, rather
    than letting it abort the whole settle. `None` means somebody else did.
    """
    try:
        async with db.begin_nested():
            return await workflow_run_repo.create_node_run(
                db,
                organization_id=run.organization_id,
                workflow_run_id=run.id,
                node_instance_id=target_id,
                scope_path=scope_path,
                skipped_at=None if runs else datetime.now(UTC),
            )
    except IntegrityError:
        return None


async def _succeed_if_finished(
    db: AsyncSession, *, run: WorkflowRun, graph: WorkflowGraph | None = None
) -> None:
    """Mark `run` succeeded once every top-level node has settled and nothing is
    left to dispatch.

    A loop body's rows are not counted here: a loop settles only once its last
    iteration has. Nor is a step `set_aside`: nothing reaches it, so it never has
    a row. A node that failed through its `error` port settled too - a failure
    that was not routed ended the run before this is ever asked.

    Called under the run's lock, both when the last node settles and when a
    stray outbox row is closed, so whichever of the two happens last ends
    the run.
    """
    if await workflow_run_repo.has_live_outbox(db, workflow_run_id=run.id):
        return
    graph = graph or await resolve_graph(db, run)
    node_scope = node_scope_map(graph)
    parked = set_aside(graph)
    top_level = sum(
        1 for node in graph.nodes if node.id not in node_scope and node.id not in parked
    )
    statuses = await workflow_run_repo.list_node_run_statuses(db, workflow_run_id=run.id)
    if len(statuses) == top_level and all(status in _SETTLED for status in statuses):
        await _succeed_run(db, run=run)


# Loops


async def _enter_loop(
    db: AsyncSession, *, run: WorkflowRun, loop_run: NodeRun, items: list[Any]
) -> list[tuple[UUID, UUID]]:
    """A loop froze its list: start its first iteration, or finish at once when empty."""
    graph = await resolve_graph(db, run)
    await events.append(
        db,
        run=run,
        kind=events.EventKind.LOOP_STARTED,
        node_run_id=loop_run.id,
        payload={"count": len(items)},
    )
    if not items:
        return await _close_loop(db, run=run, graph=graph, loop_run=loop_run, count=0)
    return await _start_iteration(db, run=run, graph=graph, loop_run=loop_run, index=0, items=items)


async def _start_iteration(
    db: AsyncSession,
    *,
    run: WorkflowRun,
    graph: WorkflowGraph,
    loop_run: NodeRun,
    index: int,
    items: list[Any],
) -> list[tuple[UUID, UUID]]:
    """Write iteration `index`'s `loop.item` already succeeded, and advance from it.

    Refused - failing the loop's run - once the iteration would take the run past
    `WORKFLOW_RUN_MAX_NODE_RUNS`, a ceiling no graph can route around.
    """
    if loop_run.status != NodeRunStatus.RUNNING.value:
        # A loop that already failed or was cancelled never starts another iteration.
        return []
    loop_id = loop_run.node_instance_id
    node_scope = node_scope_map(graph)
    # A step set aside never gets a row, so it takes nothing from the ceiling.
    parked = set_aside(graph)
    body = [
        node_id
        for node_id, owner in node_scope.items()
        if owner == loop_id and node_id not in parked
    ]
    existing = await workflow_run_repo.count_node_runs(db, workflow_run_id=run.id)
    limit = settings.WORKFLOW_RUN_MAX_NODE_RUNS
    if existing + len(body) > limit:
        await _fail_node_and_run(
            db,
            run=run,
            node_run=loop_run,
            error=WorkflowError(
                code="NODE_RUN_LIMIT",
                message=f"This run would take more than {limit} steps",
                details={"limit": limit, "index": index},
                bypassable=False,
            ),
            now=datetime.now(UTC),
        )
        return []
    scope_path = [*loop_run.scope_path, {"loop_node_id": str(loop_id), "index": index}]
    # Publishing proved the body holds exactly one item step; no wire leads to it.
    item_id = next(
        node.id
        for node in graph.nodes
        if node.scope_id == loop_id and node.definition_id == LOOP_ITEM
    )
    item_run = await _create_decided_node_run(
        db, run=run, target_id=item_id, runs=True, scope_path=scope_path
    )
    if item_run is None:  # pragma: no cover - the run's lock serializes every iteration start
        return []
    await events.append(
        db,
        run=run,
        kind=events.EventKind.ITERATION_STARTED,
        node_run_id=loop_run.id,
        payload={"index": index, "count": len(items)},
    )
    if not await _settle_synthetic(
        db,
        run=run,
        node_run=item_run,
        output=LoopItemOutput(item=items[index], index=index, count=len(items)),
    ):
        return []
    return await _advance(
        db, run=run, completed_node_instance_id=item_id, scope_path=scope_path, graph=graph
    )


async def _end_iteration_if_settled(
    db: AsyncSession, *, run: WorkflowRun, graph: WorkflowGraph, scope_path: ScopePath
) -> list[tuple[UUID, UUID]]:
    """End the iteration once no step of it is live.

    Every step still to be decided has a live step before it, so "nothing live" is the
    end however the iteration went: a step skipped, a leg that failed under `collect`
    and left what only it led to unreached.
    """
    rows = await workflow_run_repo.list_node_runs_at(
        db, workflow_run_id=run.id, scope_path=scope_path
    )
    if any(row.status in _LIVE for row in rows):
        return []
    return await _iteration_ended(db, run=run, graph=graph, scope_path=scope_path)


async def _iteration_ended(
    db: AsyncSession, *, run: WorkflowRun, graph: WorkflowGraph, scope_path: ScopePath
) -> list[tuple[UUID, UUID]]:
    """Start the next iteration, or close the loop after its last."""
    loop_run = await _loop_run(db, run=run, scope_path=scope_path)
    if loop_run.status != NodeRunStatus.RUNNING.value:
        # A late settle in a loop that already failed or was cancelled ends nothing.
        return []
    items = await _frozen_items(db, loop_run)
    index = int(scope_path[-1]["index"]) + 1
    if index < len(items):
        return await _start_iteration(
            db, run=run, graph=graph, loop_run=loop_run, index=index, items=items
        )
    return await _close_loop(db, run=run, graph=graph, loop_run=loop_run, count=len(items))


async def _close_loop(
    db: AsyncSession, *, run: WorkflowRun, graph: WorkflowGraph, loop_run: NodeRun, count: int
) -> list[tuple[UUID, UUID]]:
    """Collect every iteration's result in input order, settle the loop, and advance it.

    An iteration's result is what its `loop.yield` handed back - `null` if its
    branch never reached one - and an iteration that failed under `collect` adds
    its error to `errors`. A failure a node routed through its own `error` port
    was handled inside the iteration and is not one of them.
    """
    loop_id = loop_run.node_instance_id
    graph_nodes = graph.node_by_id
    node_scope = node_scope_map(graph)
    body = [node_id for node_id, owner in node_scope.items() if owner == loop_id]
    depth = len(loop_run.scope_path)
    rows = [
        row
        for row in await workflow_run_repo.list_node_runs_of(
            db, workflow_run_id=run.id, node_instance_ids=body
        )
        if row.scope_path[:depth] == loop_run.scope_path and len(row.scope_path) == depth + 1
    ]
    rows = [
        row
        for row in rows
        if (
            graph_nodes[row.node_instance_id].definition_id == LOOP_YIELD
            and row.status == NodeRunStatus.SUCCEEDED.value
        )
        or (
            row.status == NodeRunStatus.FAILED.value
            and not graph_nodes[row.node_instance_id].routes_errors
        )
    ]
    rows = _one_error_per_index(rows)
    # Settlement holds the run lock, so another worker cannot enlarge these
    # terminal results between measuring their bytes and fetching their bodies.
    result_bytes = await workflow_run_repo.latest_attempt_result_bytes(
        db, node_run_ids=[row.id for row in rows]
    )
    # Include the array's null slots and envelope even when no iteration yielded.
    required = result_bytes + 5 * count + 64
    if required > settings.WORKFLOW_FOREACH_MAX_OUTPUT_BYTES:
        return await _fail_for_good(
            db,
            run=run,
            graph=graph,
            node_run=loop_run,
            error=WorkflowError(
                code="FOREACH_OUTPUT_TOO_LARGE",
                message="Collected loop results exceed the output byte limit; yield file references or smaller values",
                details={
                    "limit_bytes": settings.WORKFLOW_FOREACH_MAX_OUTPUT_BYTES,
                    "required_bytes": required,
                },
            ),
            now=datetime.now(UTC),
        )
    attempts = await workflow_run_repo.get_latest_attempts(
        db, node_run_ids=[row.id for row in rows]
    )
    results: list[Any] = [None] * count
    errors: list[ForeachItemError] = []
    for row in rows:
        index = int(row.scope_path[-1]["index"])
        stored = attempts.get(row.id)
        stored_result = stored.result if stored is not None and stored.result else {}
        definition_id = graph_nodes[row.node_instance_id].definition_id
        if definition_id == LOOP_YIELD and row.status == NodeRunStatus.SUCCEEDED.value:
            results[index] = (stored_result.get("output") or {}).get("value")
        else:
            error = WorkflowError.model_validate(stored_result.get("error"))
            errors.append(
                ForeachItemError(
                    index=index, code=error.code, message=error.message, details=error.details
                )
            )
    errors.sort(key=lambda error: error.index)
    if not await _settle_synthetic(
        db,
        run=run,
        node_run=loop_run,
        output=ForeachOutput(results=results, errors=errors, count=count),
    ):
        return []
    loop_node = graph_nodes[loop_id]
    await quick_log.log_completed(
        db,
        run=run,
        graph=graph,
        node_run=loop_run,
        definition=_registry.get(loop_node.definition_id, loop_node.definition_version),
        output=ForeachOutput(results=results, errors=errors, count=count).model_dump(mode="json"),
        is_pinned=False,
    )
    return await _advance(
        db,
        run=run,
        completed_node_instance_id=loop_id,
        scope_path=loop_run.scope_path,
        graph=graph,
    )


def _one_error_per_index(rows: list[NodeRun]) -> list[NodeRun]:
    """Keep, of the legs of one iteration that failed, the one that ended first.

    Several legs of an iteration can fail; the item has one error, and which of them is
    reported must not depend on the order rows were read: ties go by step id.
    """
    kept: dict[int, NodeRun] = {}
    failed = sorted(
        (row for row in rows if row.status == NodeRunStatus.FAILED.value),
        key=lambda row: (row.ended_at or row.created_at, str(row.node_instance_id)),
    )
    for row in failed:
        kept.setdefault(int(row.scope_path[-1]["index"]), row)
    return [
        row
        for row in rows
        if row.status != NodeRunStatus.FAILED.value or kept[int(row.scope_path[-1]["index"])] is row
    ]


async def _loop_run(db: AsyncSession, *, run: WorkflowRun, scope_path: ScopePath) -> NodeRun:
    """The row of the loop whose iteration `scope_path` names."""
    loop_id = _loop_of(scope_path)
    loop_run = (
        await workflow_run_repo.get_node_run_by_identity(
            db, workflow_run_id=run.id, node_instance_id=loop_id, scope_path=scope_path[:-1]
        )
        if loop_id is not None
        else None
    )
    if loop_run is None:  # pragma: no cover - an iteration is only ever started from its loop's row
        raise WorkflowGraphUnresolvableError(run_id=run.id)
    return loop_run


async def _frozen_items(db: AsyncSession, loop_run: NodeRun) -> list[Any]:
    """The list the loop froze into its first attempt - never the source it was bound from."""
    latest = await workflow_run_repo.get_latest_attempt(db, node_run_id=loop_run.id)
    output = (latest.result or {}).get("output") if latest is not None else None
    return ForeachManifest.model_validate(output).items


async def _settle_synthetic(
    db: AsyncSession, *, run: WorkflowRun, node_run: NodeRun, output: BaseModel
) -> bool:
    """Record an output the dispatcher itself produced, as a completed attempt.

    A `loop.item`'s element, a loop's collected results: nothing is called, but
    the value is stored where every binding reads one - the node's latest
    attempt - so a body node resolves `loop.item` and a node after the loop
    resolves its `results` through the ordinary lookup.
    """
    now = datetime.now(UTC)
    latest = await workflow_run_repo.get_latest_attempt(db, node_run_id=node_run.id)
    attempt = await workflow_run_repo.create_attempt(
        db,
        organization_id=run.organization_id,
        node_run_id=node_run.id,
        attempt_no=(latest.attempt_no if latest is not None else 0) + 1,
        idempotency_key=idempotency_key(
            organization_id=run.organization_id,
            workflow_run_id=run.id,
            node_instance_id=node_run.node_instance_id,
            scope_path=node_run.scope_path,
        ),
        # No guarantee, because no call: what marks the attempt as the
        # dispatcher's own record rather than a try at the node's effect.
        retry_guarantee=None,
        started_at=now,
    )
    payload = {"status": "completed", "output": output.model_dump(mode="json")}
    refusal = await _reserve_inline_result(db, run, json_byte_size(payload, limit=(1 << 63) - 1))
    if refusal is not None:
        marker = Failed(error=refusal).model_dump(mode="json")
        await workflow_run_repo.update_run(
            db,
            run=run,
            update_data={
                "inline_result_bytes": run.inline_result_bytes
                + json_byte_size(marker, limit=(1 << 63) - 1)
            },
        )
        await workflow_run_repo.settle_attempt(
            db,
            attempt=attempt,
            status=NodeAttemptStatus.FAILED.value,
            result=marker,
            cost=Decimal(0),
            cost_is_partial=False,
            ended_at=now,
        )
        await _fail_node_and_run(db, run=run, node_run=node_run, error=refusal, now=now)
        return False
    await workflow_run_repo.settle_attempt(
        db,
        attempt=attempt,
        status=NodeAttemptStatus.COMPLETED.value,
        # Dumped from the concrete model: `Completed[BaseModel]` would serialize
        # through the base class and store `{}`.
        result=payload,
        cost=Decimal(0),
        cost_is_partial=False,
        ended_at=now,
    )
    await workflow_run_repo.update_node_run(
        db,
        node_run=node_run,
        update_data={
            "status": NodeRunStatus.SUCCEEDED.value,
            "started_at": node_run.started_at or now,
            "ended_at": now,
        },
    )
    await events.append(db, run=run, kind=events.EventKind.NODE_COMPLETED, node_run_id=node_run.id)

    return True


async def _succeed_run(db: AsyncSession, *, run: WorkflowRun) -> None:
    await workflow_run_repo.update_run(
        db,
        run=run,
        update_data={
            "status": WorkflowRunStatus.SUCCEEDED.value,
            "ended_at": datetime.now(UTC),
            "paused_reason": None,
        },
    )
    await events.append(db, run=run, kind=events.EventKind.RUN_SUCCEEDED)
    await delivery.deliver_result(db, run=run)


__all__ = [
    "BegunAttempt",
    "HandlerOutcome",
    "begin_attempt",
    "call_handler",
    "claim",
    "idempotency_key",
    "renew_lease",
    "resolve_graph",
    "resolve_orphaned_attempt",
    "settle",
]
