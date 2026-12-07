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
from itertools import pairwise
from typing import Literal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import NodeRun, WorkflowRun, WorkflowRunMode
from app.schemas.workflow import WorkflowPublish, WorkflowUpdate
from app.services.member import MemberService
from app.services.workflow_execution import WorkflowExecutionService, dispatcher
from app.services.workflow_execution.exceptions import WorkflowRunNotFoundError
from app.services.workflow_registry import WorkflowRegistryService
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    SEATS,
    Outcome,
    World,
    outcome,
    session_context,
)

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


async def _setup_context(w: World, principal: str) -> AuthContext:
    """A context for building rows as someone who is not the case's actor; not recorded."""
    seat = SEATS[principal]
    assert seat.org is not None
    return await session_context(w.db, w.users[principal], w.org(seat.org))


async def _run_started_by(w: World, principal: str, workflow: Workflow) -> UUID:
    """A real run of `workflow`, admitted for `principal`, who is not the case's actor."""
    ctx = await _setup_context(w, principal)
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    return run.id


async def _midrun_principal(w: World, principal: str, role: OrgRoleName) -> User:
    """The person behind P-DEMOTED-MIDRUN or P-REMOVED-MIDRUN: a fresh org A account."""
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
    return user


async def _midrun_context(w: World, principal: str) -> AuthContext:
    """The mid-run principal's session context, from the console's own dependencies."""
    w.acted_as.add(principal)
    return await session_context(w.db, w.users[principal], w.org_a)


async def _demote(w: World, user: User, role: OrgRoleName) -> None:
    """The org A owner changes `user`'s role, through the members service."""
    await MemberService(w.db).change_role(
        w.org_a.id, user.id, role.value, requester_id=w.users["P-OWNER"].id
    )


async def _remove(w: World, user: User) -> None:
    """The org A owner removes `user` from the organization, through the members service."""
    await MemberService(w.db).remove(w.org_a.id, user.id, requester_id=w.users["P-OWNER"].id)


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

    async def listing() -> object:
        page = await WorkflowRegistryService(w.db).list(ctx, limit=100)
        listed = {item.id for item in page.items}
        assert control.id in listed, "the listing left out its control row"
        return page if workflow_id in listed else FILTERED_OUT

    return await outcome(listing)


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
    user = await _midrun_principal(w, "P-DEMOTED-MIDRUN", OrgRoleName.BUILDER)
    workflow = await _workflow(w, "P-OWNER", ORG, steps=2)
    ctx = await _midrun_context(w, "P-DEMOTED-MIDRUN")
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    second = await _run_one_step(w, run.id, await _entry_node_run(w, run.id))
    await _demote(w, user, OrgRoleName.VIEWER)
    return await _dispatched(w, run.id, second)


@case("M-WF-029")
async def _(w: World) -> Outcome:
    user = await _midrun_principal(w, "P-REMOVED-MIDRUN", OrgRoleName.MEMBER)
    workflow = await _workflow(w, "P-OWNER", ORG, steps=2)
    ctx = await _midrun_context(w, "P-REMOVED-MIDRUN")
    run = await WorkflowExecutionService(w.db).start(ctx, workflow.id)
    second = await _run_one_step(w, run.id, await _entry_node_run(w, run.id))
    await _remove(w, user)
    return await _dispatched(w, run.id, second)


@case("M-WF-030")
async def _(w: World) -> Outcome:
    user = await _midrun_principal(w, "P-DEMOTED-MIDRUN", OrgRoleName.BUILDER)
    workflow = await _workflow(w, "P-OWNER", ORG)
    service = WorkflowExecutionService(w.db)
    run = await service.start(await _midrun_context(w, "P-DEMOTED-MIDRUN"), workflow.id)
    await _demote(w, user, OrgRoleName.VIEWER)
    # The console's next request is a new one: its context is built again, as a viewer.
    ctx = await _midrun_context(w, "P-DEMOTED-MIDRUN")
    return await _ask(lambda: service.cancel(ctx, run.id))


@case("M-WF-031")
async def _(w: World) -> Outcome:
    workflow = await _workflow(w, "P-OWNER", PRIVATE)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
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


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_workflows_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in workflows.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
