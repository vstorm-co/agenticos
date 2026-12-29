"""The workflows a published page may start (#1976): what a version declares, and the checks.

A page may also run one of its publishing agent's subagents (#3898); that path is
`app.services.app_agent_actions`, and the declaration of both is checked here.

A version may also declare one **form**: a workflow bound the same way whose live
version starts from a published Form trigger. A stranger on the page's public link or
embed submits values to it (`submit_form`) exactly as the form's own page would - its
fields, its hidden trap field, its per-form allowance, as the member who published it -
and the run records the page. It is stored as one more entry of `actions`, keyed
`form_workflow_id`, so it is versioned, kept and restored with them.

A page cannot act on its own: it names workflows, and a member viewing it starts one as
themselves. What it may name is part of what its publisher reviewed - the workflows bound
in the publishing agent's Workflows capability - so the declaration is checked here, at
publish and again at restore, against that allowlist and against the person's own right to
run each one. A version stores `[{workflow_id, label}]`; the label is page copy written
by a model, so it is kept as plain text of bounded length and never trusted for anything
that decides what runs.
"""

import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import AuthorizationError, NotFoundError, RateLimitError
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_exposure import ExposureAdapter
from app.db.models.workflow_run import WorkflowRun, WorkflowRunTrigger
from app.repositories import app_task as app_task_repo
from app.repositories import member_repo
from app.repositories import workflow as workflow_repo
from app.repositories import workflow_exposure as workflow_exposure_repo
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.app_task import AppTaskDeliverable
from app.schemas.artifact import (
    ActionDisclosure,
    ActionRequest,
    ArtifactAction,
    ArtifactActionField,
    ArtifactActionRun,
    ArtifactActionRunStarted,
    ArtifactActionView,
    ArtifactForm,
)
from app.schemas.workflow_exposure import WorkflowFormSubmission, WorkflowFormSubmitted
from app.schemas.workflow_run import WorkflowRunRead
from app.services import app_agent_actions, rate_limit
from app.services.artifact_consent import as_themselves
from app.services.authz import Action, AuthorizationService, WorkflowTarget
from app.services.authz.types import Principal
from app.services.workflow_execution import WorkflowExecutionService
from app.services.workflow_execution.exceptions import WorkflowRunNotFoundError
from app.services.workflow_execution.staged_files import StagedFile
from app.services.workflow_exposure import WorkflowExposureService
from app.workflows.contracts.fields import InputField
from app.workflows.nodes.core_input._handler import TriggerInputConfig
from app.workflows.triggers import BY_HAND, DECLARES_FIELDS, FORM

MAX_ACTIONS = 5
"""The most workflows one page version may declare."""
MAX_LABEL = 60

NOT_FOUND = "This action is not available on this page."
"""What every refusal that would otherwise say which part of an action is wrong says."""
AS_THEMSELVES = "Only a member acting as themselves can start a page's action."
MAX_ERROR = 200
"""The longest error message a page is told of a run that failed."""

NO_PERSON = "Only a run acting for a member can declare the workflows a page may start."
LIVE_ACTIONS = (
    "This page starts workflows; only a run acting for a member can change it. "
    "Republishing it unchanged is allowed."
)
"""The refusal a run with no member behind it gets for changing a page that has actions."""
KEPT = "kept"
"""What the publish result says of actions carried from the previous version."""
FORM_KEY = "form_workflow_id"
"""The key that tells a version's form from its actions in the `actions` column."""
NO_FORM = "This page has no form to send to."
"""What every refusal of a public page's submission that would say more says."""

# Control characters, line and paragraph separators, and Unicode format characters (category
# Cf: bidi overrides and isolates, zero-width characters), which can disguise a label's text.
_HIDDEN = frozenset({"Cc", "Cf", "Zl", "Zp"})


@dataclass(frozen=True)
class ActionsChecked:
    """The outcome of checking a declaration: what to store and say, or what is wrong."""

    actions: list[ArtifactAction] = field(default_factory=list)
    disclosures: list[ActionDisclosure] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def clean_label(label: str | None, fallback: str, limit: int = MAX_LABEL) -> str:
    """Plain text of at most `limit` characters: no control characters, no runs of
    blanks; the workflow's name when nothing is left."""
    text = "".join(" " if unicodedata.category(c) in _HIDDEN else c for c in label or "")
    text = " ".join(text.split())[:limit].strip()
    return text or fallback[:limit]


def stored(actions: Sequence[ArtifactAction]) -> list[dict[str, str]]:
    """Actions as a version column holds them."""
    return [
        {"agent_id": str(a.agent_id), "label": a.label}
        if a.agent_id is not None
        else {"workflow_id": str(a.workflow_id), "label": a.label}
        for a in actions
    ]


def stored_form(form: ArtifactForm | None) -> list[dict[str, str]]:
    """A form as the version's `actions` column holds it: one entry, or none."""
    if form is None:
        return []
    return [{FORM_KEY: str(form.form_workflow_id), "node_id": str(form.node_id)}]


def actions_of(rows: Sequence[Mapping[str, object]]) -> list[ArtifactAction]:
    """A version's `actions` column, validated, without its form."""
    return [ArtifactAction.model_validate(row) for row in rows if FORM_KEY not in row]


def form_rows[Row: Mapping[str, object]](rows: Sequence[Row]) -> list[Row]:
    """The entry of a version's `actions` column that is its form, as stored."""
    return [row for row in rows if FORM_KEY in row]


def form_of(rows: Sequence[Mapping[str, object]]) -> ArtifactForm | None:
    """The form a version's `actions` column declares, validated, or `None`."""
    found = form_rows(rows)
    return ArtifactForm.model_validate(found[0]) if found else None


async def check_actions(
    db: AsyncSession,
    *,
    organization_id: UUID,
    requested: Sequence[ActionRequest],
    person: Principal,
    allowed: Collection[UUID],
    allowed_agents: Collection[UUID] = (),
) -> ActionsChecked:
    """Resolve and check the workflows and agents a publish asks to declare.

    A workflow is named by id or exact name and must be one of `allowed` - what the
    agent's Workflows capability binds - in this organization, live, starting from Manual
    or API, and viewable and runnable by `person`. An agent must be one of
    `allowed_agents` - the publishing agent's subagents - published, not archived, and
    runnable by `person`. One `person` cannot reach is answered like an unbound one, so a
    refusal never names it.
    """
    if len(requested) > MAX_ACTIONS:
        return ActionsChecked(
            problems=[
                f"A page declares at most {MAX_ACTIONS} actions; this one has {len(requested)}."
            ]
        )
    bound = await _bound(db, organization_id, allowed, person)
    agents = (
        await app_agent_actions.bound_agents(db, allowed_agents, person)
        if any(request.agent is not None for request in requested)
        else {}
    )
    actions: list[ArtifactAction] = []
    disclosures: list[ActionDisclosure] = []
    problems: list[str] = []
    for request in requested:
        if request.agent is not None:
            agent = app_agent_actions.find_agent(agents, request.agent)
            if isinstance(agent, str):
                problems.append(agent)
                continue
            if any(a.agent_id == agent.id for a in actions):
                problems.append(f"Agent {agent.name!r} is declared twice.")
                continue
            label = clean_label(request.label, agent.name)
            actions.append(ArtifactAction(agent_id=agent.id, label=label))
            disclosures.append(ActionDisclosure(agent=agent.name, label=label))
            continue
        assert request.workflow is not None, "an action names a workflow or an agent"
        found = _find(bound, request.workflow)
        if isinstance(found, str):
            problems.append(found)
            continue
        problem = _problem(found)
        if problem is not None:
            problems.append(problem)
            continue
        if any(a.workflow_id == found.id for a in actions):
            problems.append(f"Workflow {found.name!r} is declared twice.")
            continue
        label = clean_label(request.label, found.name)
        actions.append(ArtifactAction(workflow_id=found.id, label=label))
        disclosures.append(ActionDisclosure(workflow=found.name, label=label))
    return ActionsChecked(
        actions=[] if problems else actions,
        disclosures=[] if problems else disclosures,
        problems=list(dict.fromkeys(problems)),
    )


async def reresolve_actions(
    db: AsyncSession,
    stored_actions: Sequence[ArtifactAction],
    *,
    organization_id: UUID,
    person: Principal,
    allowed: Collection[UUID],
    allowed_agents: Collection[UUID] = (),
) -> list[str]:
    """Why a restored version's actions no longer stand, one sentence each; empty when
    every one is still allowed - bound, live, by hand, and viewable and runnable by `person`;
    for an agent, still a subagent of the page's agent and runnable by `person`."""
    bound = await _bound(db, organization_id, allowed, person)
    agents = await app_agent_actions.bound_agents(
        db,
        [
            a.agent_id
            for a in stored_actions
            if a.agent_id is not None and a.agent_id in allowed_agents
        ],
        person,
    )
    problems: list[str] = []
    for action in stored_actions:
        if action.agent_id is not None:
            if action.agent_id not in agents:
                problems.append(
                    f"Action {action.label!r} runs an agent that is no longer a subagent of "
                    "the page's agent, that is gone, or that you may not run."
                )
            continue
        assert action.workflow_id is not None, "an action names a workflow or an agent"
        workflow = bound.get(action.workflow_id)
        if workflow is None:
            problems.append(
                f"Action {action.label!r} starts a workflow that the agent no longer has "
                "bound in its Workflows capability, that is gone, or that you may not run."
            )
            continue
        problem = _problem(workflow)
        if problem is not None:
            problems.append(problem)
    return problems


@dataclass(frozen=True)
class FormChecked:
    """The outcome of checking a page's form: what to store and say, or what is wrong."""

    form: ArtifactForm | None = None
    disclosure: str | None = None
    problem: str | None = None


async def check_form(
    db: AsyncSession,
    *,
    organization_id: UUID,
    requested: UUID | str,
    person: Principal,
    allowed: Collection[UUID],
) -> FormChecked:
    """Resolve and check the workflow a publish names as the page's form.

    Like an action's, it is named by id or exact name and must be one of `allowed`, in
    this organization, and viewable and runnable by `person`. Its live version must start
    from a Form trigger whose page is published and not paused, and it must have exactly
    one: the version stores that trigger's step, so a second form added later is never
    the one a page sends to.
    """
    bound = await _bound(db, organization_id, allowed, person)
    found = _find(bound, requested)
    if isinstance(found, str):
        return FormChecked(problem=found)
    node_id = await _form_node(db, found)
    if isinstance(node_id, str):
        return FormChecked(problem=node_id)
    return FormChecked(
        form=ArtifactForm(form_workflow_id=found.id, node_id=node_id), disclosure=found.name
    )


async def reresolve_form(
    db: AsyncSession,
    form: ArtifactForm,
    *,
    organization_id: UUID,
    person: Principal,
    allowed: Collection[UUID],
) -> str | None:
    """Why a restored version's form no longer stands, or `None` when it still does: still
    bound, viewable and runnable by `person`, and still that workflow's one open form."""
    bound = await _bound(db, organization_id, allowed, person)
    workflow = bound.get(form.form_workflow_id)
    if workflow is None:
        return (
            "The page's form sends to a workflow that the agent no longer has bound in its "
            "Workflows capability, that is gone, or that you may not run."
        )
    node_id = await _form_node(db, workflow)
    if isinstance(node_id, str):
        return node_id
    if node_id != form.node_id:
        return f"Workflow {workflow.name!r} no longer has the form this version sends to."
    return None


async def _form_node(db: AsyncSession, workflow: Workflow) -> UUID | str:
    """The step of `workflow`'s one open Form trigger, or why a page cannot send to it."""
    if workflow.status == WorkflowStatus.ARCHIVED.value:
        return f"Workflow {workflow.name!r} is archived, so a page cannot send to it."
    if workflow.live_trigger is None:
        return f"Workflow {workflow.name!r} has no published version, so a page cannot send to it."
    if FORM not in (workflow.live_triggers or [workflow.live_trigger]):
        return (
            f"Workflow {workflow.name!r} does not start from a Form trigger, so a page "
            "cannot send to it."
        )
    forms = [
        exposure
        for exposure in await workflow_exposure_repo.list_for_workflow(
            db, workflow_id=workflow.id, organization_id=workflow.organization_id
        )
        if exposure.adapter == ExposureAdapter.FORM.value and exposure.is_active
    ]
    if not forms:
        return f"Workflow {workflow.name!r} has its form paused, so a page cannot send to it."
    if len(forms) > 1:
        return (
            f"Workflow {workflow.name!r} has several forms, so a page cannot tell which one "
            "to send to. Use a workflow with one."
        )
    return forms[0].node_instance_id


async def submit_form(
    db: AsyncSession,
    artifact: Artifact,
    version: ArtifactVersion,
    submission: WorkflowFormSubmission,
) -> WorkflowFormSubmitted:
    """Send a public page's values to the form `version` declares, as that form's page would.

    The caller has decided `version` is the one the public link serves and that the
    visitor may open it. The form's own checks then decide, unchanged: it must still be
    published and not paused, its publisher still able to run the workflow, the values
    must fit its fields, and it takes at most `RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE` a
    minute however many pages send to it. The run starts as the form's publisher and
    records the page and its version (`source`).

    Raises:
        NotFoundError: `version` declares no form, or the form is not open; told alike.
        RateLimitError: The form has taken its allowance for this minute.
        WorkflowRunInputInvalidError: The values do not fit the form's fields.
        WorkflowRunInputTooLargeError: The values are over the size limit.
        WorkflowAdmissionQuotaError: Too much of the organization's work is in flight.
    """
    form = form_of(version.actions)
    if form is None:
        raise NotFoundError(message=NO_FORM, details={"artifact_id": str(artifact.id)})
    return await WorkflowExposureService(db).submit_from_page(
        organization_id=artifact.organization_id,
        workflow_id=form.form_workflow_id,
        node_id=form.node_id,
        page_id=artifact.id,
        page_version=version.number,
        submission=submission,
    )


async def _bound(
    db: AsyncSession, organization_id: UUID, allowed: Collection[UUID], person: Principal
) -> dict[UUID, Workflow]:
    """The allowlisted workflows that exist in this organization and that `person` may
    both view and run, by id. Others are left out, so they cannot be told from absent ones."""
    found: dict[UUID, Workflow] = {}
    for workflow_id in allowed:
        workflow = await workflow_repo.get(db, workflow_id, organization_id=organization_id)
        if workflow is None:
            continue
        principal = person
        authz = AuthorizationService(db)
        view = await authz.authorize(
            principal,
            Action.WORKFLOWS_VIEW,
            WorkflowTarget(workflow_id=workflow.id, row=workflow),
        )
        run = await authz.authorize(
            principal,
            Action.WORKFLOWS_RUN,
            WorkflowTarget(workflow_id=workflow.id, row=workflow),
        )
        if not (view.allowed and run.allowed):
            continue
        found[workflow.id] = workflow
    return found


def _find(bound: dict[UUID, Workflow], reference: UUID | str) -> Workflow | str:
    """The bound workflow a reference names, or why it names none."""
    if isinstance(reference, UUID):
        by_id = bound.get(reference)
        if by_id is not None:
            return by_id
    else:
        matches = [w for w in bound.values() if w.name == reference or str(w.id) == reference]
        if len(matches) == 1:
            return matches[0]
        if matches:
            return f"Several workflows are named {reference!r}; pass the id from `list_workflows`."
    return (
        f"Workflow {str(reference)[:64]!r} is not bound in this agent's Workflows capability, "
        "so a page cannot start it. Only the workflows listed by `list_workflows` can be "
        "actions."
    )


def _problem(workflow: Workflow) -> str | None:
    """Why `workflow` cannot be a page action; `None` when it can."""
    if workflow.status == WorkflowStatus.ARCHIVED.value:
        return f"Workflow {workflow.name!r} is archived, so a page cannot start it."
    if workflow.live_trigger is None:
        return f"Workflow {workflow.name!r} has no published version, so a page cannot start it."
    if not BY_HAND.intersection(workflow.live_triggers or [workflow.live_trigger]):
        return (
            f"Workflow {workflow.name!r} does not start from a Manual or API trigger, "
            "so a page cannot start it."
        )
    return None


def fields_of(graph: dict[str, Any]) -> list[InputField]:
    """The fields a version's entry declares, as its run dialog asks for them."""
    entry = next(
        (node for node in graph.get("nodes", []) if node.get("id") == graph.get("entry_node_id")),
        None,
    )
    if entry is None or entry.get("definition_id") not in DECLARES_FIELDS:
        return []
    config = TriggerInputConfig.model_validate(
        {"fields": (entry.get("config") or {}).get("fields", [])}
    )
    return list(config.fields)


async def action_fields(db: AsyncSession, ctx: Principal, workflow_id: UUID) -> list[InputField]:
    """The fields the workflow's live version asks for, when `ctx` may run it now; else none."""
    workflow = await runnable(db, ctx, workflow_id)
    if workflow is None or workflow.current_version_id is None:
        return []
    current = await workflow_repo.get_version(
        db, workflow.current_version_id, organization_id=ctx.organization_id
    )
    return fields_of(current.graph if current is not None else {})


async def runnable(db: AsyncSession, ctx: Principal, workflow_id: UUID) -> Workflow | None:
    """The workflow, when `ctx` may view and run it now and it can still start by hand."""
    workflow = await workflow_repo.get(db, workflow_id, organization_id=ctx.organization_id)
    if workflow is None or _problem(workflow) is not None:
        return None
    principal = ctx
    authz = AuthorizationService(db)
    view = await authz.authorize(
        principal,
        Action.WORKFLOWS_VIEW,
        WorkflowTarget(workflow_id=workflow.id, row=workflow),
    )
    run = await authz.authorize(
        principal,
        Action.WORKFLOWS_RUN,
        WorkflowTarget(workflow_id=workflow.id, row=workflow),
    )
    if not (view.allowed and run.allowed):
        return None
    return workflow


async def viewer_actions(
    db: AsyncSession, ctx: Principal, version: ArtifactVersion
) -> list[ArtifactActionView]:
    """The actions `version` declares that `ctx` may run now. One they may not - gone,
    archived, no longer started by hand, or beyond their access - is left out, not named."""
    shown: list[ArtifactActionView] = []
    for action in actions_of(version.actions):
        if action.agent_id is not None:
            agent = await app_agent_actions.runnable_agent(db, ctx, action.agent_id)
            if agent is not None:
                shown.append(app_agent_actions.view_of(agent, action.label))
            continue
        assert action.workflow_id is not None, "an action names a workflow or an agent"
        workflow = await runnable(db, ctx, action.workflow_id)
        if workflow is None or workflow.current_version_id is None:
            continue
        current = await workflow_repo.get_version(
            db, workflow.current_version_id, organization_id=ctx.organization_id
        )
        shown.append(
            ArtifactActionView(
                workflow_id=workflow.id,
                name=workflow.name,
                label=action.label,
                fields=[
                    ArtifactActionField.model_validate(f.model_dump())
                    for f in fields_of(current.graph if current is not None else {})
                ],
            )
        )
    return shown


async def start_action(
    db: AsyncSession,
    ctx: Principal,
    artifact: Artifact,
    version: ArtifactVersion,
    workflow_id: UUID,
    run_input: dict[str, Any],
    *,
    project_id: UUID | None = None,
    app_task_id: UUID | None = None,
    staged_files: Sequence[StagedFile] = (),
) -> ArtifactActionRunStarted:
    """Start the workflow `version` declares, as `ctx`, from the page `artifact`.

    The caller has decided `version` is the one `ctx` is served. The run is `ctx`'s own:
    their access, their budget, their principal - the page confers nothing. An App task
    (`app.services.app_task`) passes its Project, itself and its staged input files.

    Raises:
        AuthorizationError: Not a member acting as themselves.
        NotFoundError: `version` does not declare the workflow, or `ctx` may not run it
            now; the two are told alike.
        RateLimitError: `ctx` started too many runs from this page in the last minute.
    """
    await require_member(db, ctx, artifact)
    if all(a.workflow_id != workflow_id for a in actions_of(version.actions)):
        raise NotFoundError(message=NOT_FOUND, details={"artifact_id": str(artifact.id)})
    if await runnable(db, ctx, workflow_id) is None:
        raise NotFoundError(message=NOT_FOUND, details={"artifact_id": str(artifact.id)})
    await admit(ctx, artifact)
    run = await WorkflowExecutionService(db).start(
        ctx,
        workflow_id,
        triggered_by=WorkflowRunTrigger.APP,
        run_input=run_input,
        source_artifact_id=artifact.id,
        source_version_number=version.number,
        project_id=project_id,
        app_task_id=app_task_id,
        staged_files=staged_files,
    )
    # The input is the person's and can be anything: the trail names the run, which holds it.
    await record_audit(
        db,
        actor_user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        action="artifact.action_started",
        target_type="artifact",
        target_id=str(artifact.id),
        details={
            "artifact_id": str(artifact.id),
            "version": version.number,
            "workflow_id": str(workflow_id),
            "run_id": str(run.id),
            **({"app_task_id": str(app_task_id)} if app_task_id is not None else {}),
        },
    )
    return ArtifactActionRunStarted(run_id=run.id, status=run.status.value)


async def require_member(db: AsyncSession, ctx: Principal, artifact: Artifact) -> None:
    """Refuse anyone but a member acting as themselves: only they start a page's action.

    Raises:
        AuthorizationError: An impersonated session, a key, or someone no longer a member.
    """
    if (
        not as_themselves(ctx)
        or ctx.user_id is None
        or await member_repo.get_active(
            db, organization_id=ctx.organization_id, user_id=ctx.user_id
        )
        is None
    ):
        raise AuthorizationError(message=AS_THEMSELVES, details={"artifact_id": str(artifact.id)})


async def admit(ctx: Principal, artifact: Artifact) -> None:
    """Count one start from `artifact` by `ctx` against the page's per-minute allowance.

    Raises:
        RateLimitError: `ctx` started too many runs from this page in the last minute.
    """
    decision = await rate_limit.consume_with_local_floor(
        surface="artifact_action",
        caller=f"org:{ctx.organization_id}:user:{ctx.subject_id}:artifact:{artifact.id}",
        limit=rate_limit.artifact_action_limit(),
    )
    if not decision.allowed:
        raise RateLimitError(
            message="This page started too many runs in the last minute. Wait and try again.",
            details={"retry_after_seconds": decision.retry_after_seconds},
        )


def short_error(message: object) -> str | None:
    """The first line of an error's message as plain text of at most :data:`MAX_ERROR`
    characters, so a trace or a long dump behind it never reaches a page."""
    if not isinstance(message, str):
        return None
    lines = [line for line in message.splitlines() if line.strip()]
    return clean_label(lines[0] if lines else None, "", MAX_ERROR) or None


def without_files(value: Any) -> Any:
    """`value` with every file reference removed, wherever it sits in the JSON."""
    if isinstance(value, dict):
        return {
            key: without_files(item)
            for key, item in value.items()
            if not (isinstance(item, dict) and item.get("kind") == "file")
        }
    if isinstance(value, list):
        return [
            without_files(item)
            for item in value
            if not (isinstance(item, dict) and item.get("kind") == "file")
        ]
    return value


async def run_state(
    db: AsyncSession, ctx: Principal, artifact: Artifact, run_id: UUID
) -> ArtifactActionRun:
    """How a run this page started for `ctx` stands, for the page to read.

    Only its status, answer text and structured answer, with file references taken out,
    and the first line of its error; the rest is on the run's own page.

    Raises:
        NotFoundError: No such run, one another page started, one that is not `ctx`'s, or
            one whose workflow `ctx` may no longer view - all told alike.
    """
    row = await workflow_run_repo.get_run(db, run_id, organization_id=ctx.organization_id)
    if (
        row is None
        or row.source_artifact_id != artifact.id
        or ctx.user_id is None
        or row.execution_principal_user_id != ctx.user_id
    ):
        raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
    run = await _read(db, ctx, row)
    deliverables = (
        [
            AppTaskDeliverable(
                id=file.id, name=file.filename, content_type=file.content_type, size=file.byte_size
            )
            for file in await app_task_repo.deliverables_of_run(db, row.id)
            if file.storage_path is not None or file.project_path is not None
        ]
        if row.app_task_id is not None
        else []
    )
    delivery = (
        await app_task_repo.delivery_of(db, row.id)
        if row.app_task_id is not None and row.status == "succeeded"
        else None
    )
    output = run.output or {}
    finished = run.status.is_terminal
    paused = run.status.value in _PAUSED
    structured = output.get("structured")
    return ArtifactActionRun(
        status=run.status.value,
        finished=finished,
        paused=paused,
        run_path=(
            f"/workflows/{run.workflow_id}/runs/{run.id}?org={ctx.organization_id}"
            if paused
            else None
        ),
        output_text=output.get("text") if isinstance(output.get("text"), str) else None,
        output_structured=(
            without_files(structured)
            if isinstance(structured, dict) and structured.get("kind") != "file"
            else None
        ),
        error_message=short_error((run.error or {}).get("message")),
        task_id=row.app_task_id,
        files=deliverables,
        delivering=row.app_task_id is not None and row.status == "succeeded" and delivery is None,
        delivery_error=(
            short_error(delivery.details.get("reason"))
            if delivery is not None and delivery.kind == "delivery_failed"
            else None
        ),
    )


async def _read(db: AsyncSession, ctx: Principal, row: WorkflowRun) -> WorkflowRunRead:
    """The run as the workflows module reads it, which also asks that `ctx` may view its
    workflow; a refusal there reads as a missing run."""
    try:
        return await WorkflowExecutionService(db).get(ctx, row.id)
    except WorkflowRunNotFoundError as exc:
        raise NotFoundError(message="Run not found", details={"run_id": str(row.id)}) from exc


_PAUSED = frozenset({"waiting_approval", "waiting_for_user", "needs_attention"})
