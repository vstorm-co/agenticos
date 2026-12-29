"""The workflow tools: see which workflows this agent may start, start one, read how it went.

A workflow is a process somebody built and published - a lead's follow-up, a
refund, a report. Giving it to an agent as a tool means the agent decides *when*
to run it and with what, while *what it does* stays the reviewed, versioned graph
rather than steps the model improvises.

Every start goes through `WorkflowExecutionService.start` - the request the API
and the console make - as the member the run acts for, so their access, the
input the workflow declares, budgets and admission quotas all hold. The run then
goes on in the workflow worker; `run_workflow` waits for it up to the binding's
`wait_seconds` and otherwise hands back the run's id for `get_workflow_run`, which
waits again the same way (#3726).

Waiting is one call that blocks, not many quick ones: an agent that read "still
running" over and over gave up, and the loop guard read the identical answers as
a loop. While the run works, each answer says how long it has been running, so
honest waiting never repeats itself. A run held for a person - an approval, an
answer, attention - ends the wait at once and carries no elapsed time, so polling
it is still caught as a loop.

An agent running as a workflow's own step starts nothing: a workflow calls
another with a `workflow.run` step, which keeps the chain of calls and its limits.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field, JsonValue
from pydantic_ai import RunContext
from pydantic_ai.toolsets import FunctionToolset
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities._failures import steer
from app.agents.deps import AgentDeps
from app.core.exceptions import AppException
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import WorkflowRunStatus, WorkflowRunTrigger
from app.db.session import get_db_context
from app.repositories import workflow as workflow_repo
from app.schemas.workflow_run import WorkflowRunRead
from app.services import rate_limit
from app.services.authz import (
    Action,
    AuthorizationService,
    Principal,
    PrincipalService,
    WorkflowTarget,
)
from app.services.workflow_execution.facade import WorkflowExecutionService
from app.workflows.contracts.input_schema import MAX_DISCOVERY_BYTES
from app.workflows.nodes.core_input._handler import TriggerInputConfig, effective_input_schema
from app.workflows.triggers import BY_HAND, DECLARES_FIELDS, WORKFLOW_CALL

POLL_SECONDS = 1.0
"""How often a waiting tool looks at the run again."""

LONG_WAIT_MULTIPLE = 10
"""Once a run is this many waits old, the agent is told it may hand back to the person.

It counts the run's age, not this agent's reads: about ten waits, below the loop
guard's default ceiling of twelve identical calls, so a very long run ends with a
hand-back rather than a loop warning."""

_WORKING = frozenset(
    {WorkflowRunStatus.QUEUED, WorkflowRunStatus.RUNNING, WorkflowRunStatus.WAITING_RETRY}
)
"""The statuses worth waiting on. Steps parked on a timer or an event read as running."""

_HELD = {
    WorkflowRunStatus.WAITING_APPROVAL: "It is waiting for someone to approve a step.",
    WorkflowRunStatus.WAITING_FOR_USER: "It is waiting for someone's answer.",
    WorkflowRunStatus.NEEDS_ATTENTION: "It needs someone's attention.",
}
"""The statuses held for a person, which waiting cannot end."""

_STARTABLE = frozenset({*BY_HAND, WORKFLOW_CALL})
"""The live triggers an agent may start: by hand or the API, or published to be called."""

_INPUT_ERRORS = frozenset({"WORKFLOW_RUN_INPUT_INVALID", "WORKFLOW_RUN_INPUT_TOO_LARGE"})


class _Refused(Exception):
    """A start or a read the configuration, the membership or the workflow refuses."""


def _as_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _live_version(workflow: Workflow) -> UUID | None:
    """The version an agent may start, or `None` when it may start none."""
    if workflow.status == WorkflowStatus.ARCHIVED.value:
        return None
    if workflow.live_trigger is not None and not _STARTABLE.intersection(
        workflow.live_triggers or [workflow.live_trigger]
    ):
        return None
    return workflow.current_version_id


async def _inputs(
    db: AsyncSession, workflow: Workflow, version_id: UUID
) -> tuple[list[dict[str, JsonValue]], dict[str, JsonValue]]:
    """The version's effective input contract, alongside its legacy field list."""
    version = await workflow_repo.get_version(
        db, version_id, organization_id=workflow.organization_id
    )
    graph = version.graph if version is not None else {}
    entry = next(
        (
            node
            for node in sorted(
                graph.get("nodes", []),
                key=lambda node: node.get("id") != graph.get("entry_node_id"),
            )
            if node.get("definition_id") in _STARTABLE
        ),
        None,
    )
    if entry is None or entry.get("definition_id") not in DECLARES_FIELDS:
        return [], {"type": "object"}
    raw_config = entry.get("config") or {}
    config = TriggerInputConfig.model_validate(
        {key: raw_config[key] for key in ("fields", "input_schema") if key in raw_config}
    )
    fields: list[dict[str, JsonValue]] = [
        {
            key: field[key]
            for key in ("name", "type", "required", "description", "options")
            if field.get(key) not in (None, [])
        }
        for field in (entry.get("config") or {}).get("fields", [])
    ]
    return fields, effective_input_schema(config)


def _now() -> datetime:
    return datetime.now(UTC)


_TOLD = " The person is told in their notifications when it ends."


def _run(run: WorkflowRunRead, *, wait_seconds: int, told: bool = False) -> str:
    """A run as the model reads it: where it stands, and what it answered or why not.

    A working run says how long it has run, so each read differs from the last; a
    run held for a person says what holds it and nothing that changes. `told` says
    the person hears when it ends, so the model need not stay to watch it.
    """
    shown: dict[str, Any] = {"run_id": str(run.id), "status": run.status.value}
    if run.output is not None:
        shown["output"] = run.output
    if run.error is not None:
        shown["error"] = {key: run.error.get(key) for key in ("code", "message")}
    if run.status in _WORKING:
        since = run.started_at or run.created_at
        # Clamped: the database's clock and this host's may disagree.
        seconds = max(0, int((_now() - since).total_seconds()))
        shown["running_for_seconds"] = seconds
        note = (
            f"Still running after {seconds} seconds, which is normal for a longer "
            "workflow. Call get_workflow_run again to keep waiting; each call waits up "
            f"to {wait_seconds} seconds."
        )
        if seconds >= LONG_WAIT_MULTIPLE * wait_seconds:
            note += (
                " If that is too long for the person, tell them it is still running "
                "and check again later."
            )
        shown["note"] = note + (_TOLD if told else "")
    elif (held := _HELD.get(run.status)) is not None:
        shown["note"] = (
            f"{held} Waiting won't help: tell the person what it is waiting for, and "
            "read it again only when they say it is done."
        ) + (_TOLD if told else "")
    return _as_json(shown)


def build_workflows_toolset(
    *, workflow_ids: tuple[UUID, ...], wait_seconds: int
) -> FunctionToolset[AgentDeps]:
    """The workflow tools for one binding's workflows."""
    toolset: FunctionToolset[AgentDeps] = FunctionToolset()
    allowed = frozenset(workflow_ids)

    async def act[T](
        ctx: RunContext[AgentDeps], work: Callable[[AsyncSession, Principal], Awaitable[T]]
    ) -> T | str:
        """`work`'s result, done as the run's member in a session of its own - or the
        refusal, as the text the model reads."""
        try:
            async with get_db_context() as db:
                principal = await PrincipalService(db).for_agent_tool(
                    ctx.deps.organization_id, ctx.deps.user_id
                )
                auth = principal
                if auth is None:
                    return "Workflows can only be started for a member of an organization."
                return await work(db, auth)
        except _Refused as refused:
            return str(refused)
        except AppException as exc:
            if exc.code in _INPUT_ERRORS:
                return steer(
                    ctx, f"The input does not fit the workflow: {exc.message} {exc.details}"
                )
            return f"Refused ({exc.code}): {exc.message}."

    async def reachable(db: AsyncSession, auth: Principal, workflow_id: UUID) -> Workflow:
        if workflow_id not in allowed:
            raise _Refused("This agent may not start that workflow. Use one from list_workflows.")
        workflow = await workflow_repo.get(db, workflow_id, organization_id=auth.organization_id)
        if workflow is None:
            raise _Refused(
                "That workflow is gone, or the member this agent acts for cannot run it."
            )
        principal = auth
        decision = await AuthorizationService(db).authorize(
            principal,
            Action.WORKFLOWS_RUN,
            WorkflowTarget(workflow_id=workflow.id, row=workflow),
        )
        if not decision.allowed:
            raise _Refused(
                "That workflow is gone, or the member this agent acts for cannot run it."
            )
        return workflow

    async def read(ctx: RunContext[AgentDeps], run_id: UUID) -> WorkflowRunRead | str:
        async def work(db: AsyncSession, auth: Principal) -> WorkflowRunRead:
            run = await WorkflowExecutionService(db).get(auth, run_id)
            await reachable(db, auth, run.workflow_id)
            return run

        return await act(ctx, work)

    async def follow(
        ctx: RunContext[AgentDeps], run: WorkflowRunRead | str
    ) -> WorkflowRunRead | str:
        """Read the run again until it ends, waits on a person, or `wait_seconds` pass.

        Each read is a session of its own: the worker writes the run, and no
        connection is held across the sleep.
        """
        clock = asyncio.get_running_loop()
        deadline = clock.time() + wait_seconds
        while not isinstance(run, str) and run.status in _WORKING and clock.time() < deadline:
            await asyncio.sleep(POLL_SECONDS)
            run = await read(ctx, run.id)
        return run

    async def shown(ctx: RunContext[AgentDeps], run: WorkflowRunRead | str) -> str:
        """The run as the model reads it, its person told of its end if it goes on.

        A run that outlives this wait is marked first, and one that ended meanwhile
        read again: the mark waits on the lock its ending holds, so a run is never
        reported as going on with nobody told of its end.
        """
        if isinstance(run, str) or run.status.is_terminal:
            return plain(run)
        run_id = run.id

        async def mark(db: AsyncSession, auth: Principal) -> bool:
            return await WorkflowExecutionService(db).notify_when_done(auth, run_id)

        if await act(ctx, mark) is True:
            return _run(run, wait_seconds=wait_seconds, told=True)
        return plain(await read(ctx, run_id))

    def plain(run: WorkflowRunRead | str) -> str:
        return run if isinstance(run, str) else _run(run, wait_seconds=wait_seconds)

    @toolset.tool
    async def list_workflows(ctx: RunContext[AgentDeps]) -> str:
        """List the workflows this agent may start, with what each needs as input.

        Use first, to choose a workflow and inspect the input contract it validates.
        Discovery exceeding 32 KiB is refused in full; ask for fewer workflows or
        smaller contracts rather than retrying the same discovery.

        Returns:
            A JSON list of `{id, name, description, version_id, input_schema, input}`,
            where `input_schema` is the effective Draft 2020-12 contract and `input` lists each
            field's `name`, `type`, whether it is `required`, and a choice's
            `options`. A workflow that is not published, archived, starts some other
            way, or that the member this agent acts for cannot run is left out.
            Oversized discovery returns a refusal instead of partial output.
        """

        async def work(db: AsyncSession, auth: Principal) -> str:
            found: list[dict[str, Any]] = []
            for workflow_id in workflow_ids:
                workflow = await workflow_repo.get(
                    db, workflow_id, organization_id=auth.organization_id
                )
                version_id = None if workflow is None else _live_version(workflow)
                if workflow is None or version_id is None:
                    continue
                principal = auth
                decision = await AuthorizationService(db).authorize(
                    principal,
                    Action.WORKFLOWS_RUN,
                    WorkflowTarget(workflow_id=workflow.id, row=workflow),
                )
                if not decision.allowed:
                    continue
                fields, schema = await _inputs(db, workflow, version_id)
                found.append(
                    {
                        "id": str(workflow.id),
                        "name": workflow.name,
                        "description": workflow.description,
                        "version_id": str(version_id),
                        "input_schema": schema,
                        "input": fields,
                    }
                )
            encoded = _as_json(found)
            if len(encoded.encode()) > MAX_DISCOVERY_BYTES:
                raise _Refused(
                    "Workflow discovery exceeds its 32 KiB allowance. Ask for fewer workflows "
                    "or smaller input contracts in this agent's binding. The HTTP input-schema "
                    "endpoint remains available outside the agent's tool context."
                )
            return encoded

        return await act(ctx, work)

    @toolset.tool
    async def run_workflow(
        ctx: RunContext[AgentDeps],
        workflow_id: UUID,
        fields: Annotated[
            dict[str, Any] | None,
            Field(description="The workflow's input fields by name, as list_workflows names them"),
        ] = None,
        wait: Annotated[
            bool,
            Field(description="Wait for the workflow to finish and read its answer. Usually true"),
        ] = True,
    ) -> str:
        """Start one of this agent's workflows, and wait for what it answers.

        Use when a request is exactly what a workflow does - the workflow carries the
        process out, with its own steps, approvals and limits. Call list_workflows
        first for its id and input.

        Args:
            workflow_id: The workflow's id, from list_workflows.
            fields: Its input fields by name.
            wait: Whether to wait for it to finish.

        Returns:
            JSON `{run_id, status}`, with `output` once it succeeded or `error` once
            it failed. A run still going when the wait ends says so; read it again
            with get_workflow_run. A run waiting for a person returns at once.
        """

        async def work(db: AsyncSession, auth: Principal) -> WorkflowRunRead:
            if ctx.deps.run_id is not None:
                run = await db.get(AgentRun, ctx.deps.run_id)
                if run is not None and run.surface == RunSurface.WORKFLOW.value:
                    raise _Refused(
                        "An agent running as a workflow's step starts no workflow; "
                        "a workflow.run step calls one."
                    )
            if ctx.deps.run_person is None:
                raise _Refused("Workflows can only be started by a run acting for a member.")
            workflow = await reachable(db, auth, workflow_id)
            if _live_version(workflow) is None:
                raise _Refused(
                    "That workflow is not published to start by hand, by the API or by a call."
                )
            # The allowance the API and the console spend, under the same key: an
            # agent turn is one more door to the same start.
            decision = await rate_limit.consume(
                surface="workflow_run",
                caller=f"user:{auth.subject_id}",
                limit=rate_limit.run_limit(),
            )
            if not decision.allowed:
                raise _Refused(
                    "Too many workflow runs started in the last minute. "
                    f"Wait {decision.retry_after_seconds} seconds and try again."
                )
            return await WorkflowExecutionService(db).start(
                auth,
                workflow.id,
                triggered_by=WorkflowRunTrigger.AGENT,
                run_input=fields or {},
                impersonated=ctx.deps.impersonated,
            )

        run = await act(ctx, work)
        return await shown(ctx, await follow(ctx, run) if wait else run)

    @toolset.tool
    async def get_workflow_run(ctx: RunContext[AgentDeps], run_id: UUID) -> str:
        """Wait for a workflow run this agent started, and read how it stands.

        Use for a run run_workflow left still going. Each call waits a while for
        the run to finish; calling again keeps waiting.

        Args:
            run_id: The run's id, from run_workflow.

        Returns:
            JSON `{run_id, status}`, with `output` once it succeeded or `error` once
            it failed. A run still going says how long it has run; one waiting for a
            person says what it waits for.
        """
        return await shown(ctx, await follow(ctx, await read(ctx, run_id)))

    return toolset
