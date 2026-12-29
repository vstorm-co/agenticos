from app.services.authz import Principal

"""The workflows characterization matrix, `docs/plans/authz/m0/matrices/workflows.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the rows the
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.
A case pinned `suspicious` asserts today's behaviour as well: the finding it
names is what is expected to change it, in a separate PR, together with the case.

No case reaches a model or the network: every workflow is a chain of Echo steps
(`debug.echo`). A dispatch case drives the worker's phases in-process -
`dispatcher.claim`, `begin_attempt`, `call_handler`, `settle` - on the test's own
session, and stops at the `begin_attempt` of the step it asks about, which is
where the starter is checked again.

Two refusals are translated here rather than in `authz_world.outcome`, which does
not know them: `WorkflowRunNotFoundError` (a 404 that is no `NotFoundError`) is
`not_found`, and a dispatch that ended the run with `PRINCIPAL_REVOKED` (raised
inside `begin_attempt` as `PrincipalRevokedError` and recorded on the run, not
propagated) is `principal_revoked`.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Literal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from app.core.exceptions import NotFoundError
from app.core.permissions import DEPLOYMENT_ADMIN_SCOPE, OrgRoleName, Perm
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.organization import OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import (
    NodeRun,
    NodeRunStatus,
    WaitingReason,
    WorkflowRun,
    WorkflowRunMode,
)
from app.repositories import oauth_repo
from app.repositories import workflow_approval as approval_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.workflow import WorkflowPublish, WorkflowUpdate
from app.schemas.workflow_approval import WorkflowApprovalStatus
from app.services.api_key import ApiKeyService
from app.services.workflow_execution import WorkflowExecutionService, dispatcher
from app.services.workflow_execution.approvals import WorkflowApprovalService
from app.services.workflow_execution.exceptions import WorkflowRunNotFoundError
from app.services.workflow_registry import WorkflowRegistryService
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, listed, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

WORKFLOW = "workflow"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG

MATRIX = authz_matrix.load("workflows")
SETUPS, case = authz_matrix.registry()


def _echo_chain(length: int) -> WorkflowGraph:
    nodes = tuple(
        NodeInstance(
            id=uuid.uuid4(),
            definition_id="debug.echo",
            definition_version=1,
            config={"message": "hi"},
            layout=NodePosition(x=index * 100, y=0),
        )
        for index in range(length)
    )
    edges = tuple(
        Edge(
            id=uuid.uuid4(),
            source_node_id=source.id,
            source_port="out",
            target_node_id=target.id,
            target_port="in",
        )
        for source, target in pairwise(nodes)
    )
    return WorkflowGraph(entry_node_id=nodes[0].id, nodes=nodes, edges=edges)


async def _workflow(
    w: World,
    owner: str | User,
    visibility: Visibility,
    *,
    published: bool = True,
    steps: int = 1,
) -> Workflow:
    """A workflow of Echo steps `owner` owns in org A; published means version 1 is live."""
    user = owner if isinstance(owner, User) else w.user(owner)
    graph = _echo_chain(steps).model_dump(mode="json")
    row = Workflow(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=user.id,
        created_by_user_id=user.id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name=f"Echo {uuid.uuid4().hex[:6]}",
        status=(WorkflowStatus.PUBLISHED if published else WorkflowStatus.DRAFT).value,
        visibility=visibility.value,
        draft_graph=graph,
    )
    w.db.add(row)
    await w.db.flush()
    if published:
        version = WorkflowVersion(
            id=uuid.uuid4(),
            workflow_id=row.id,
            organization_id=w.org_a.id,
            version=1,
            graph=graph,
            published_by_user_id=user.id,
        )
        w.db.add(version)
        await w.db.flush()
        row.current_version_id = version.id
        await w.db.flush()
    return row


async def _run_started_by(w: World, principal: str, workflow: Workflow) -> UUID:
    """A real run of `workflow`, admitted for `principal`, who is not the case's actor."""
    ctx = await w.setup_ctx(principal)
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    return run.id


async def _midrun_principal(w: World, principal: str, role: OrgRoleName) -> None:
    """The person behind a P-*-MIDRUN principal: a fresh org A account."""
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    w.db.add(user)
    await w.db.flush()
    w.db.add(OrganizationMember(organization_id=w.org_a.id, user_id=user.id, role=role.value))
    await w.db.flush()
    w.users[principal] = user


async def _midrun_context(w: World, principal: str) -> Principal:
    """The mid-run principal's session context, from the console's own dependencies."""
    w.acted_as.add(principal)
    return await w.setup_ctx(principal)


async def _ask(call: Callable[[], Awaitable[object]]) -> Outcome:
    """`outcome`, with a run that is out of reach answering `not_found`."""

    async def translated() -> object:
        try:
            return await call()
        except WorkflowRunNotFoundError as exc:
            raise NotFoundError(message=exc.message, details=exc.details) from exc

    return await outcome(translated)


async def _ask_http(call: Callable[[], Awaitable[httpx.Response]]) -> Outcome:
    """`outcome` over HTTP, with the run routes' own 404 (`WORKFLOW_RUN_NOT_FOUND`)."""
    response = await call()
    if response.status_code == 404 and response.json()["error"]["code"] == (
        WorkflowRunNotFoundError.code
    ):
        return "not_found"
    return await outcome(lambda: _returned(response))


async def _returned(response: httpx.Response) -> httpx.Response:
    return response


async def _entry_node_run(w: World, run_id: UUID) -> UUID:
    row = await w.db.scalar(select(NodeRun.id).where(NodeRun.workflow_run_id == run_id))
    assert row is not None
    return row


async def _begin(w: World, run_id: UUID, node_run_id: UUID) -> dispatcher.BegunAttempt | None:
    """A worker's phases 1 and 2 for one step: claim its dispatch, then begin it."""
    claimed = await dispatcher.claim(w.db, node_run_id=node_run_id)
    assert claimed is not None and claimed.claimed_by is not None
    return await dispatcher.begin_attempt(
        w.db, workflow_run_id=run_id, node_run_id=node_run_id, token=claimed.claimed_by
    )


async def _run_one_step(w: World, run_id: UUID, node_run_id: UUID) -> UUID:
    """Dispatch one Echo step to the end; return the step it made ready."""
    begun = await _begin(w, run_id, node_run_id)
    assert begun is not None, "the step before the one asked about did not start"
    ready = await dispatcher.settle(w.db, begun=begun, outcome=await dispatcher.call_handler(begun))
    assert len(ready) == 1
    return ready[0][1]


async def _dispatched(w: World, run_id: UUID, node_run_id: UUID) -> Outcome:
    """Whether the step's dispatch began as the run's principal, in the matrix's words.

    A begun attempt is `allowed`; a dispatch that ended the run with
    `PRINCIPAL_REVOKED` is `principal_revoked`. Anything else that stopped it did
    not reach the check this asks about.
    """
    begun = await _begin(w, run_id, node_run_id)
    if begun is not None:
        return "allowed"
    run = await w.db.get(WorkflowRun, run_id)
    assert run is not None
    await w.db.refresh(run)
    assert run.error is not None and run.error["code"] == "PRINCIPAL_REVOKED", run.error
    return "principal_revoked"


async def _get(w: World, principal: str, workflow_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: WorkflowRegistryService(w.db).get(ctx, workflow_id))


async def _listed(w: World, principal: str, workflow_id: UUID) -> Outcome:
    """Whether the listing shows `workflow_id`, against a control it must show.

    The control is an org-visible workflow of `principal`'s own, so a listing that
    answered with nothing at all cannot pass as having filtered the row out.
    """
    ctx = await w.ctx(principal)
    control = await _workflow(w, principal, ORG)

    async def fetch() -> tuple[object, list[UUID]]:
        page = await WorkflowRegistryService(w.db).list(ctx, limit=100)
        return page, [item.id for item in page.items]

    return await listed(fetch, workflow_id, control.id)


async def _rename(w: World, principal: str, workflow_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: WorkflowRegistryService(w.db).update(
            ctx, workflow_id, WorkflowUpdate(name="Renamed")
        )
    )


async def _publish(w: World, principal: str, workflow: Workflow) -> Outcome:
    ctx = await w.ctx(principal)
    data = WorkflowPublish(expected_revision=workflow.draft_revision)
    return await outcome(lambda: WorkflowRegistryService(w.db).publish(ctx, workflow.id, data))


async def _start(
    w: World,
    principal: str,
    workflow_id: UUID,
    mode: WorkflowRunMode = WorkflowRunMode.REAL,
) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: WorkflowExecutionService(w.db).start(ctx, workflow_id, mode=mode))


async def _cancel(w: World, principal: str, run_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await _ask(lambda: WorkflowExecutionService(w.db).cancel(ctx, run_id))


async def _http(
    w: World,
    principal: str,
    method: Literal["GET", "PATCH", "POST"],
    path: str,
    json: object | None = None,
) -> Outcome:
    return await _ask_http(lambda: w.call(principal, method, path, json=json))


@case("M-WF-001")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _get(w, "P-MEMBER", workflow.id)


@case("M-WF-002")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    return await _get(w, "P-MEMBER", workflow.id)


@case("M-WF-003")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.READ)
    return await _get(w, "P-VIEWER", workflow.id)


@case("M-WF-004")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    return await _listed(w, "P-MEMBER", workflow.id)


@case("M-WF-005")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _rename(w, "P-BUILDER", workflow.id)


@case("M-WF-006")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    return await _rename(w, "P-BUILDER", workflow.id)


@case("M-WF-007")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _rename(w, "P-MEMBER", workflow.id)


@case("M-WF-008")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE)
    return await _rename(w, "P-MEMBER", workflow.id)


@case("M-WF-009")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.EDIT)
    return await _rename(w, "P-VIEWER", workflow.id)


@case("M-WF-010")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.USE)
    return await _rename(w, "P-VIEWER", workflow.id)


@case("M-WF-011")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE, published=False)
    return await _publish(w, "P-MEMBER", workflow)


@case("M-WF-012")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE, published=False)
    await w.grant(WORKFLOW, workflow.id, "P-MEMBER", GrantLevel.EDIT)
    return await _publish(w, "P-MEMBER", workflow)


@case("M-WF-013")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG, published=False)
    return await _publish(w, "P-OPERATOR", workflow)


@case("M-WF-014")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _start(w, "P-MEMBER", workflow.id)


@case("M-WF-015")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _start(w, "P-VIEWER", workflow.id)


@case("M-WF-016")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.USE)
    return await _start(w, "P-VIEWER", workflow.id)


@case("M-WF-017")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.READ)
    return await _start(w, "P-VIEWER", workflow.id)


@case("M-WF-018")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.USE)
    return await _start(w, "P-VIEWER", workflow.id, WorkflowRunMode.TEST)


@case("M-WF-019")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _start(w, "P-OPERATOR", workflow.id, WorkflowRunMode.TEST)


@case("M-WF-020")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    return await _start(w, "P-MEMBER", workflow.id)


@case("M-WF-021")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    run_id = await _run_started_by(w, "P-OWNER", workflow)
    return await _cancel(w, "P-MEMBER", run_id)


@case("M-WF-022")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    ctx = await w.ctx("P-MEMBER")
    service = WorkflowExecutionService(w.db)
    run = await service.start(ctx, workflow.id)
    return await _ask(lambda: service.cancel(ctx, run.id))


@case("M-WF-023")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    run_id = await _run_started_by(w, "P-MEMBER", workflow)
    return await _cancel(w, "P-BUILDER", run_id)


@case("M-WF-024")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    run_id = await _run_started_by(w, "P-MEMBER", workflow)
    return await _cancel(w, "P-OPERATOR", run_id)


@case("M-WF-025")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.READ)
    run_id = await _run_started_by(w, "P-OWNER", workflow)
    return await _cancel(w, "P-VIEWER", run_id)


@case("M-WF-026")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    await w.grant(WORKFLOW, workflow.id, "P-VIEWER", GrantLevel.USE)
    ctx = await w.ctx("P-VIEWER")
    service = WorkflowExecutionService(w.db)
    run = await service.start(ctx, workflow.id)
    return await _ask(lambda: service.cancel(ctx, run.id))


@case("M-WF-027")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    run_id = await _run_started_by(w, "P-OWNER", workflow)
    return await _cancel(w, "P-MEMBER", run_id)


@case("M-WF-028")
async def _(w: World) -> Outcome:
    await _midrun_principal(w, "P-DEMOTED-MIDRUN", OrgRoleName.BUILDER)
    workflow = await _workflow(w, "P-OWNER", ORG, steps=2)
    ctx = await _midrun_context(w, "P-DEMOTED-MIDRUN")
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    second = await _run_one_step(w, run.id, await _entry_node_run(w, run.id))
    await w.set_role("P-DEMOTED-MIDRUN", OrgRoleName.VIEWER)
    return await _dispatched(w, run.id, second)


@case("M-WF-029")
async def _(w: World) -> Outcome:
    await _midrun_principal(w, "P-REMOVED-MIDRUN", OrgRoleName.MEMBER)
    workflow = await _workflow(w, "P-OWNER", ORG, steps=2)
    ctx = await _midrun_context(w, "P-REMOVED-MIDRUN")
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    second = await _run_one_step(w, run.id, await _entry_node_run(w, run.id))
    await w.remove("P-REMOVED-MIDRUN")
    return await _dispatched(w, run.id, second)


@case("M-WF-065")
async def _(w: World) -> Outcome:
    await _midrun_principal(w, "P-DEACTIVATED-MIDRUN", OrgRoleName.MEMBER)
    workflow = await _workflow(w, "P-OWNER", ORG, steps=2)
    ctx = await _midrun_context(w, "P-DEACTIVATED-MIDRUN")
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    second = await _run_one_step(w, run.id, await _entry_node_run(w, run.id))
    await w.deactivate("P-DEACTIVATED-MIDRUN")
    return await _dispatched(w, run.id, second)


@case("M-WF-030")
async def _(w: World) -> Outcome:
    await _midrun_principal(w, "P-DEMOTED-MIDRUN", OrgRoleName.BUILDER)
    workflow = await _workflow(w, "P-OWNER", ORG)
    service = WorkflowExecutionService(w.db)
    run = await service.start(await _midrun_context(w, "P-DEMOTED-MIDRUN"), workflow.id)
    await w.set_role("P-DEMOTED-MIDRUN", OrgRoleName.VIEWER)
    # The console's next request is a new one: its context is built again, as a viewer.
    ctx = await _midrun_context(w, "P-DEMOTED-MIDRUN")
    return await _ask(lambda: service.cancel(ctx, run.id))


@case("M-WF-031")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    return await _dispatched(w, run.id, await _entry_node_run(w, run.id))


async def _deployment_admin_token(w: World, *scopes: Perm) -> str:
    """An OAuth access token for P-APP-ADMIN-MEMBER whose grant carries deployment:admin."""
    granted = [DEPLOYMENT_ADMIN_SCOPE, *(scope.value for scope in scopes)]
    admin = w.users["P-APP-ADMIN-MEMBER"]
    client = await oauth_repo.create_client(
        w.db, client_id=f"client-{uuid.uuid4().hex[:6]}", info={"client_name": "Claude"}
    )
    grant = await oauth_repo.create_grant(
        w.db,
        client_id=client.client_id,
        user_id=admin.id,
        organization_id=w.org_a.id,
        scopes=granted,
    )
    return await ApiKeyService(w.db).issue_for_grant(
        grant_id=grant.id,
        organization_id=w.org_a.id,
        user_id=admin.id,
        client_name="Claude",
        scopes=granted,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


@case("M-WF-064")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    raw = await _deployment_admin_token(w, Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_RUN)
    ctx = await w.authenticate_key(raw, as_principal="P-KEY-DEPLOYMENT-ADMIN")
    assert ctx.account_is_app_admin and ctx.api_key_id is not None
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    return await _dispatched(w, run.id, await _entry_node_run(w, run.id))


@case("M-WF-032")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    return await _rename(w, "P-APP-ADMIN-MEMBER", workflow.id)


@case("M-WF-033")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _get(w, "P-OTHER-ORG-OWNER", workflow.id)


@case("M-WF-034")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    run_id = await _run_started_by(w, "P-OWNER", workflow)
    return await _cancel(w, "P-OTHER-ORG-OWNER", run_id)


@case("M-WF-035")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _http(w, "P-NON-MEMBER", "GET", f"/workflows/{workflow.id}")


@case("M-WF-036")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _http(w, "P-APP-ADMIN-NON-MEMBER", "GET", f"/workflows/{workflow.id}")


@case("M-WF-037")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _http(w, "P-DEACTIVATED", "GET", f"/workflows/{workflow.id}")


@case("M-WF-038")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE)
    return await _http(
        w, "P-KEY-FULL", "PATCH", f"/workflows/{workflow.id}", json={"name": "Renamed"}
    )


@case("M-WF-039")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE)
    return await _http(w, "P-KEY-READONLY", "GET", f"/workflows/{workflow.id}")


@case("M-WF-040")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE)
    return await _http(
        w, "P-KEY-READONLY", "POST", "/workflow-runs", json={"workflow_id": str(workflow.id)}
    )


@case("M-WF-041")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE)
    run_id = await _run_started_by(w, "P-MEMBER", workflow)
    return await _http(w, "P-KEY-FULL", "POST", f"/workflow-runs/{run_id}/cancel")


@case("M-WF-042")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-MEMBER", PRIVATE)
    started = await w.call(
        "P-KEY-FULL", "POST", "/workflow-runs", json={"workflow_id": str(workflow.id)}
    )
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]
    return await _http(w, "P-KEY-FULL", "POST", f"/workflow-runs/{run_id}/cancel")


async def _approval(
    w: World, workflow: Workflow, *, approvers: tuple[str, ...] = (), groups: tuple[UUID, ...] = ()
) -> UUID:
    """A pending request of a real run of `workflow`, naming `approvers` and `groups`."""
    run_id = await _run_started_by(w, "P-OWNER", workflow)
    row = await approval_repo.create(
        w.db,
        organization_id=w.org_a.id,
        workflow_id=workflow.id,
        workflow_run_id=run_id,
        node_run_id=await _entry_node_run(w, run_id),
        title="Send it?",
        details=None,
        approver_user_ids=[w.user(principal).id for principal in approvers],
        approver_group_ids=list(groups),
        expires_at=None,
    )
    return row.id


async def _decide(w: World, principal: str, approval_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: WorkflowApprovalService(w.db).decide(ctx, approval_id, approved=True)
    )


async def _decide_http(
    w: World, principal: str, approval_id: UUID, *, token: str | None = None
) -> Outcome:
    body = {"approved": True}
    path = f"/workflow-approvals/{approval_id}"
    if token is None:
        return await outcome(lambda: w.call(principal, "POST", path, json=body))
    return await outcome(lambda: w.present(principal, token, "POST", path, json=body))


async def _consent_key_context(w: World) -> Principal:
    """The context of a key P-MEMBER issued with personal:consent, as the key authenticates.

    The approvals routes turn every key away before the service runs, so a key reaches
    the service's own rule only through its context, handed to the service directly.
    """
    keys = ApiKeyService(w.db)
    created = await keys.create(
        await w.setup_ctx("P-MEMBER"), ApiKeyCreate(name="consent", scopes=[Perm.PERSONAL_CONSENT])
    )
    w.acted_as.add("P-KEY-CONSENT")
    return (await keys.authenticate(created.key)).context


async def _queued(w: World, principal: str, approval_id: UUID, control: UUID) -> Outcome:
    """Whether the queue shows `approval_id` to `principal`, against a control it must show."""
    ctx = await w.ctx(principal)

    async def queue() -> object:
        page = await WorkflowApprovalService(w.db).queue(
            ctx, statuses=[WorkflowApprovalStatus.PENDING], limit=100
        )
        shown = {item.id for item in page.items}
        assert control in shown, "the queue left out its control request"
        return page if approval_id in shown else FILTERED_OUT

    return await outcome(queue)


async def _task_run(
    w: World, workflow: Workflow, started_by: str, *, project: Project | None = None
) -> UUID:
    """A run `started_by` started, now work done for an App task (of `project`, if given)."""
    run_id = await _run_started_by(w, started_by, workflow)
    run = await w.db.get(WorkflowRun, run_id)
    assert run is not None
    run.for_app_task = True
    run.project_id = None if project is None else project.id
    await w.db.flush()
    return run_id


async def _read_run(w: World, principal: str, run_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await _ask(lambda: WorkflowExecutionService(w.db).get(ctx, run_id))


async def _run_listed(w: World, principal: str, run_id: UUID, control: UUID) -> Outcome:
    """Whether the run listing shows `run_id` to `principal`, against a control it must show."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        page = await WorkflowExecutionService(w.db).list(ctx, limit=100)
        listed = {item.id for item in page.items}
        assert control in listed, "the listing left out its control run"
        return page if run_id in listed else FILTERED_OUT

    return await outcome(listing)


@case("M-WF-043")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _decide(w, "P-MEMBER", await _approval(w, workflow, approvers=("P-MEMBER",)))


@case("M-WF-044")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _decide(w, "P-MEMBER", await _approval(w, workflow, approvers=("P-OWNER",)))


@case("M-WF-045")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _decide(w, "P-OPERATOR", await _approval(w, workflow, approvers=("P-OWNER",)))


@case("M-WF-046")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _decide(w, "P-OPERATOR", await _approval(w, workflow))


@case("M-WF-047")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    group = await w.group_grant(WORKFLOW, workflow.id, ["P-OPERATOR"], GrantLevel.USE)
    return await _decide(w, "P-OPERATOR", await _approval(w, workflow, groups=(group.id,)))


@case("M-WF-048")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    hidden = await _approval(w, workflow, approvers=("P-OWNER",))
    named = await _approval(w, workflow, approvers=("P-MEMBER",))
    return await _queued(w, "P-MEMBER", hidden, named)


@case("M-WF-049")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    approval_id = await _approval(w, workflow, approvers=("P-MEMBER",))
    ctx = await _consent_key_context(w)
    return await outcome(
        lambda: WorkflowApprovalService(w.db).decide(ctx, approval_id, approved=True)
    )


@case("M-WF-050")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    approval_id = await _approval(w, workflow, approvers=("P-MEMBER",))
    return await _decide_http(w, "P-IMPERSONATED", approval_id, token=await w.impersonate())


@case("M-WF-051")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    approval_id = await _approval(w, workflow, approvers=("P-MEMBER",))
    return await _decide_http(w, "P-MEMBER", approval_id)


@case("M-WF-052")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _read_run(w, "P-MEMBER", await _task_run(w, workflow, "P-OWNER"))


@case("M-WF-053")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _read_run(w, "P-MEMBER", await _task_run(w, workflow, "P-MEMBER"))


@case("M-WF-054")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    return await _read_run(w, "P-OPERATOR", await _task_run(w, workflow, "P-OWNER"))


@case("M-WF-055")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    project = await w.project("P-OWNER", PRIVATE)
    return await _read_run(w, "P-MEMBER", await _task_run(w, workflow, "P-OWNER", project=project))


@case("M-WF-056")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    project = await w.project("P-OWNER", ORG)
    return await _read_run(w, "P-MEMBER", await _task_run(w, workflow, "P-OWNER", project=project))


@case("M-WF-057")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    hidden = await _task_run(w, workflow, "P-OWNER")
    own = await _task_run(w, workflow, "P-MEMBER")
    return await _run_listed(w, "P-MEMBER", hidden, own)


@case("M-WF-058")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    shown = await _task_run(w, workflow, "P-OWNER")
    own = await _task_run(w, workflow, "P-OPERATOR")
    return await _run_listed(w, "P-OPERATOR", shown, own)


@case("M-WF-059")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", ORG)
    project = await w.project("P-OWNER", PRIVATE)
    hidden = await _task_run(w, workflow, "P-OWNER", project=project)
    own = await _task_run(w, workflow, "P-MEMBER")
    return await _run_listed(w, "P-MEMBER", hidden, own)


@case("M-WF-060")
async def _(w: World) -> Outcome:
    ctx = await _consent_key_context(w)
    return await outcome(
        lambda: WorkflowApprovalService(w.db).queue(
            ctx, statuses=[WorkflowApprovalStatus.PENDING], limit=100
        )
    )


async def _waiting_question(
    w: World, workflow: Workflow, asked_of: str, *, mode: WorkflowRunMode = WorkflowRunMode.REAL
) -> UUID:
    """A run of `workflow` whose agent step asked `asked_of` a question, as the inbox reads it."""
    run_id = await _run_started_by(w, "P-OWNER", workflow)
    person = w.user(asked_of).id
    run = await w.db.get(WorkflowRun, run_id)
    assert run is not None
    run.execution_principal_user_id = person
    run.mode = mode.value
    agent = await w.agent("P-OWNER", ORG)
    asked = AgentRun(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=person,
        status=RunStatus.AWAITING_ANSWER.value,
        surface=RunSurface.WORKFLOW.value,
        ended_at=datetime.now(UTC),
        paused_state={
            "questions": ["ask-1"],
            "messages": [{"parts": [{"part_kind": "tool-call", "tool_call_id": "ask-1"}]}],
        },
    )
    w.db.add(asked)
    await w.db.flush()
    node_run = await w.db.get(NodeRun, await _entry_node_run(w, run_id))
    assert node_run is not None
    node_run.status = NodeRunStatus.WAITING.value
    node_run.waiting_reason = WaitingReason.QUESTION.value
    node_run.waiting_agent_run_id = asked.id
    await w.db.flush()
    return run_id


async def _questions_listed(
    w: World, ctx: Principal, hidden: UUID, control: UUID, *, control_ctx: Principal
) -> Outcome:
    """Whether the inbox shows `hidden`, against a control that `control_ctx` sees listed."""
    seen = await WorkflowExecutionService(w.db).list_waiting_questions(
        control_ctx, skip=0, limit=100
    )
    assert control in {item.workflow_run_id for item in seen.items}, (
        "the inbox left out its control"
    )

    async def inbox() -> object:
        page = await WorkflowExecutionService(w.db).list_waiting_questions(ctx, skip=0, limit=100)
        return page if hidden in {item.workflow_run_id for item in page.items} else FILTERED_OUT

    return await outcome(inbox)


@case("M-WF-061")
async def _(w: World) -> Outcome:
    own = await _workflow(w, "P-OWNER", ORG)
    private = await _workflow(w, "P-OWNER", PRIVATE)
    control = await _waiting_question(w, own, "P-MEMBER")
    hidden = await _waiting_question(w, private, "P-MEMBER")
    ctx = await w.ctx("P-MEMBER")
    return await _questions_listed(w, ctx, hidden, control, control_ctx=ctx)


@case("M-WF-062")
async def _(w: World) -> Outcome:
    own = await _workflow(w, "P-OWNER", ORG)
    asked = await _waiting_question(w, own, "P-MEMBER")
    session = await w.setup_ctx("P-MEMBER")
    seen = await WorkflowExecutionService(w.db).list_waiting_questions(session, skip=0, limit=100)
    assert asked in {item.workflow_run_id for item in seen.items}, "the inbox left out its control"

    keys = ApiKeyService(w.db)
    scopes = [Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_RUN, Perm.WORKFLOWS_EDIT]
    created = await keys.create(session, ApiKeyCreate(name="questions", scopes=scopes))
    w.acted_as.add("P-KEY-FULL")
    key = (await keys.authenticate(created.key)).context
    return await outcome(lambda: _listed_to(w, key, asked))


async def _listed_to(w: World, ctx: Principal, run_id: UUID) -> object:
    page = await WorkflowExecutionService(w.db).list_waiting_questions(ctx, skip=0, limit=100)
    return page if run_id in {item.workflow_run_id for item in page.items} else FILTERED_OUT


@case("M-WF-063")
async def _(w: World) -> Outcome:
    own = await _workflow(w, "P-OWNER", ORG)
    control = await _waiting_question(w, own, "P-MEMBER")
    hidden = await _waiting_question(w, own, "P-MEMBER", mode=WorkflowRunMode.TEST)
    ctx = await w.ctx("P-MEMBER")
    return await _questions_listed(w, ctx, hidden, control, control_ctx=ctx)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_workflows_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in workflows.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
