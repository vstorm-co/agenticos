"""The approvals characterization matrix, `docs/plans/authz/m0/matrices/approvals.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only parks a call on a
real run and asks one public entry point, and `authz_matrix.check` compares what
happened with the YAML. A case pinned `suspicious` asserts today's behaviour.

A parked call here is the row `ApprovalService.request` writes for a web run in
`awaiting_approval`, as the runner leaves it: a platform call that always asks
(`agenticos_publish_agent`, `agenticos_change_deployment`) or an ordinary gated
tool (`send_email`). Deciding one writes the decision and its audit entry and
queues the workflow wake-up for after a commit that never comes, so no case
continues a run, reaches a model or leaves the process.

Principals with no shared fixture are built the way production builds them:
P-IMPERSONATED is an impersonation `ImpersonationService.start` opened, presented
as its token; P-KEY-INTERNAL is the credential `ApiKeyService.issue_for_run` mints
for the run's person, presented as a bearer key.
"""

import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

import httpx
import pytest

from app.core.config import settings
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface, ToolApproval
from app.db.models.resource_grant import Visibility
from app.services.api_key import ApiKeyService
from app.services.approvals import ApprovalService
from app.services.impersonation import ImpersonationService
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    Outcome,
    World,
    outcome,
    session_context,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

MATRIX = authz_matrix.load("approvals")
SETUPS, case = authz_matrix.registry()

PUBLISH = "agenticos_publish_agent"
DEPLOYMENT = "agenticos_change_deployment"
EMAIL = "send_email"

Kind = Literal["platform", "deployment", "ordinary"]


async def _parked(w: World, person: str, kind: Kind) -> ToolApproval:
    """A pending call on a web run `person` started in org A, as the runner parks it.

    `platform` and `deployment` are platform calls that always ask, as the platform
    binding marks them; `ordinary` is a gated tool of no special kind.
    """
    organization = w.org_a
    agent = await w.agent(person, Visibility.PRIVATE)
    approval_id = uuid.uuid4()
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=organization.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=w.users[person].id,
        status=RunStatus.AWAITING_APPROVAL.value,
        surface=RunSurface.WEB.value,
        started_at=datetime.now(UTC),
        paused_state={"tool_call_ids": {str(approval_id): f"call-{approval_id.hex[:8]}"}},
    )
    w.db.add(run)
    await w.db.flush()
    tool_id = {"platform": PUBLISH, "deployment": DEPLOYMENT, "ordinary": EMAIL}[kind]
    tool_args = {"to": "customer@example.com"} if kind == "ordinary" else {"agent_id": "x"}
    return await ApprovalService(w.db).request(
        approval_id=approval_id,
        organization_id=organization.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id=tool_id,
        tool_args=tool_args,
        always_asks=kind != "ordinary",
        platform_call=kind != "ordinary",
    )


async def _decide(w: World, principal: str, approval: ToolApproval, *, approved: bool) -> Outcome:
    """`principal`'s session in their own organization decides the call."""
    ctx = await w.ctx(principal)
    return await outcome(lambda: ApprovalService(w.db).decide(ctx, approval.id, approved=approved))


async def _decide_over_http(
    w: World, principal: str, approval: ToolApproval, *, approved: bool
) -> Outcome:
    """`principal` decides the call through `POST /approvals/{id}`, naming org A."""
    body = {"approved": approved}
    return await outcome(lambda: w.call(principal, "POST", f"/approvals/{approval.id}", json=body))


async def _present(
    w: World,
    principal: str,
    token: str,
    method: str,
    path: str,
    *,
    json: object | None = None,
    org: bool,
) -> httpx.Response:
    """One request through the real app with a credential `World` does not hold.

    Run in a task of its own, so the impersonation and key context the auth
    dependency sets stays with that request instead of leaking into the test.
    """
    w.acted_as.add(principal)
    headers = {"Authorization": f"Bearer {token}"}
    if org:
        headers["X-Organization-Id"] = str(w.org_a.id)

    async def request() -> httpx.Response:
        async with w._http() as http:
            return await http.request(
                method, f"{settings.API_V1_STR}{path}", headers=headers, json=json
            )

    return await asyncio.create_task(request())


async def _impersonation_token(w: World) -> str:
    """P-APP-ADMIN-NON-MEMBER's impersonation of P-MEMBER, as the admin console opens it."""
    started = await ImpersonationService(w.db).start(
        admin=w.users["P-APP-ADMIN-NON-MEMBER"],
        target_id=w.users["P-MEMBER"].id,
        ip_address=None,
        user_agent=None,
    )
    return started.access_token


async def _internal_key(w: World, approval: ToolApproval) -> str:
    """The credential a run lends its platform tools, minted for P-MEMBER's run."""
    person = await session_context(w.db, w.users["P-MEMBER"], w.org_a)
    key = await ApiKeyService(w.db).issue_for_run(
        person, agent_id=approval.agent_id, run_id=approval.run_id
    )
    assert key is not None
    return key


async def _listed(w: World, principal: str, approval: ToolApproval) -> Outcome:
    """Whether `principal`'s approval queue holds `approval`."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        rows, _ = await ApprovalService(w.db).list_approvals(ctx)
        return rows if approval.id in {row.id for row in rows} else FILTERED_OUT

    return await outcome(listing)


def _listed_in(response: httpx.Response, approval: ToolApproval) -> object:
    if not response.is_success:
        return response
    ids = {item["id"] for item in response.json()["items"]}
    return response if str(approval.id) in ids else FILTERED_OUT


@case("M-APPR-001")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-MEMBER", approval, approved=True)


@case("M-APPR-002")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-MEMBER", approval, approved=False)


@case("M-APPR-003")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide_over_http(w, "P-KEY-FULL", approval, approved=True)


@case("M-APPR-004")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide_over_http(w, "P-KEY-FULL", approval, approved=False)


@case("M-APPR-005")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-OWNER", approval, approved=True)


@case("M-APPR-006")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-OWNER", approval, approved=False)


@case("M-APPR-007")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    token = await _impersonation_token(w)
    body = {"approved": True}
    return await outcome(
        lambda: _present(
            w, "P-IMPERSONATED", token, "POST", f"/approvals/{approval.id}", json=body, org=True
        )
    )


@case("M-APPR-008")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    token = await _impersonation_token(w)
    body = {"approved": False}
    return await outcome(
        lambda: _present(
            w, "P-IMPERSONATED", token, "POST", f"/approvals/{approval.id}", json=body, org=True
        )
    )


@case("M-APPR-009")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-OPERATOR", approval, approved=True)


@case("M-APPR-010")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-OPERATOR", approval, approved=False)


@case("M-APPR-011")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-012")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=False)


@case("M-APPR-013")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _decide(w, "P-VIEWER", approval, approved=False)


@case("M-APPR-014")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    key = await _internal_key(w, approval)
    body = {"approved": True}
    return await outcome(
        lambda: _present(
            w, "P-KEY-INTERNAL", key, "POST", f"/approvals/{approval.id}", json=body, org=False
        )
    )


@case("M-APPR-015")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-OWNER", "platform")
    return await _decide(w, "P-OWNER", approval, approved=True)


@case("M-APPR-016")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide(w, "P-MEMBER", approval, approved=True)


@case("M-APPR-017")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide(w, "P-OPERATOR", approval, approved=True)


@case("M-APPR-018")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide(w, "P-ADMIN", approval, approved=True)


@case("M-APPR-019")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide(w, "P-BUILDER", approval, approved=True)


@case("M-APPR-020")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-021")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide(w, "P-OTHER-ORG-OWNER", approval, approved=True)


@case("M-APPR-022")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-OTHER-ORG-OWNER", approval, approved=True)


@case("M-APPR-023")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-NON-MEMBER", approval, approved=True)


@case("M-APPR-024")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-APP-ADMIN-NON-MEMBER", approval, approved=True)


@case("M-APPR-025")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-DEACTIVATED", approval, approved=False)


@case("M-APPR-026")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-KEY-READONLY", approval, approved=False)


@case("M-APPR-027")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-APP-ADMIN-MEMBER", "deployment")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-028")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-OWNER", "deployment")
    return await _decide(w, "P-OWNER", approval, approved=True)


@case("M-APPR-029")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-OWNER", "deployment")
    return await _decide(w, "P-OWNER", approval, approved=False)


@case("M-APPR-030")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "deployment")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-031")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _listed(w, "P-MEMBER", approval)


@case("M-APPR-032")
async def _(w: World) -> Outcome:
    # The control: their own platform call, which the same listing does show.
    control = await _parked(w, "P-MEMBER", "platform")
    approval = await _parked(w, "P-MEMBER", "ordinary")
    ctx = await w.ctx("P-MEMBER")
    rows, _ = await ApprovalService(w.db).list_approvals(ctx)
    listed = {row.id for row in rows}
    assert control.id in listed, "the listing left out its control row"
    return "allowed" if approval.id in listed else "filtered_out"


@case("M-APPR-033")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    ctx = await w.ctx("P-OPERATOR")
    rows, _ = await ApprovalService(w.db).list_approvals(ctx)
    row = next((row for row in rows if row.id == approval.id), None)
    if row is None:
        return "filtered_out"
    # The queue shows the call to a decider without offering Approve (M-APPR-009 refuses it).
    assert row.may_approve is False
    return "allowed"


@case("M-APPR-034")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    return await _listed(w, "P-VIEWER", approval)


@case("M-APPR-035")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")

    async def listing() -> object:
        return _listed_in(await w.call("P-KEY-FULL", "GET", "/approvals"), approval)

    return await outcome(listing)


@case("M-APPR-036")
async def _(w: World) -> Outcome:
    approval = await _parked(w, "P-MEMBER", "platform")
    token = await _impersonation_token(w)

    async def listing() -> object:
        response = await _present(w, "P-IMPERSONATED", token, "GET", "/approvals", org=True)
        return _listed_in(response, approval)

    return await outcome(listing)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_approvals_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in approvals.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
