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

from collections.abc import Callable

import httpx
import pytest

from app.db.models.agent_run import ToolApproval
from app.services.approvals import ApprovalService
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    Outcome,
    World,
    outcome,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

MATRIX = authz_matrix.load("approvals")
SETUPS, case = authz_matrix.registry()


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
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-MEMBER", approval, approved=True)


@case("M-APPR-002")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-MEMBER", approval, approved=False)


@case("M-APPR-003")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide_over_http(w, "P-KEY-FULL", approval, approved=True)


@case("M-APPR-004")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide_over_http(w, "P-KEY-FULL", approval, approved=False)


@case("M-APPR-005")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-OWNER", approval, approved=True)


@case("M-APPR-006")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-OWNER", approval, approved=False)


@case("M-APPR-007")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    token = await w.impersonate()
    body = {"approved": True}
    return await outcome(
        lambda: w.present("P-IMPERSONATED", token, "POST", f"/approvals/{approval.id}", json=body)
    )


@case("M-APPR-008")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    token = await w.impersonate()
    body = {"approved": False}
    return await outcome(
        lambda: w.present("P-IMPERSONATED", token, "POST", f"/approvals/{approval.id}", json=body)
    )


@case("M-APPR-009")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-OPERATOR", approval, approved=True)


@case("M-APPR-010")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-OPERATOR", approval, approved=False)


@case("M-APPR-011")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-012")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=False)


@case("M-APPR-013")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _decide(w, "P-VIEWER", approval, approved=False)


@case("M-APPR-014")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    key = await w.run_key(agent_id=approval.agent_id, run_id=approval.run_id)
    body = {"approved": True}
    return await outcome(
        lambda: w.present(
            "P-KEY-INTERNAL", key, "POST", f"/approvals/{approval.id}", json=body, org=None
        )
    )


@case("M-APPR-015")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-OWNER", "platform")
    return await _decide(w, "P-OWNER", approval, approved=True)


@case("M-APPR-016")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide(w, "P-MEMBER", approval, approved=True)


@case("M-APPR-017")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide(w, "P-OPERATOR", approval, approved=True)


@case("M-APPR-018")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide(w, "P-ADMIN", approval, approved=True)


@case("M-APPR-019")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide(w, "P-BUILDER", approval, approved=True)


@case("M-APPR-020")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-021")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide(w, "P-OTHER-ORG-OWNER", approval, approved=True)


@case("M-APPR-022")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-OTHER-ORG-OWNER", approval, approved=True)


@case("M-APPR-023")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-NON-MEMBER", approval, approved=True)


@case("M-APPR-024")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-APP-ADMIN-NON-MEMBER", approval, approved=True)


@case("M-APPR-025")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-DEACTIVATED", approval, approved=False)


@case("M-APPR-026")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _decide_over_http(w, "P-KEY-READONLY", approval, approved=False)


@case("M-APPR-027")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-APP-ADMIN-MEMBER", "deployment")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-028")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-OWNER", "deployment")
    return await _decide(w, "P-OWNER", approval, approved=True)


@case("M-APPR-029")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-OWNER", "deployment")
    return await _decide(w, "P-OWNER", approval, approved=False)


@case("M-APPR-030")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "deployment")
    return await _decide(w, "P-APP-ADMIN-MEMBER", approval, approved=True)


@case("M-APPR-031")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _listed(w, "P-MEMBER", approval)


@case("M-APPR-032")
async def _(w: World) -> Outcome:
    # The control: their own platform call, which the same listing does show.
    control = await w.parked("P-MEMBER", "platform")
    approval = await w.parked("P-MEMBER", "ordinary")
    ctx = await w.ctx("P-MEMBER")
    rows, _ = await ApprovalService(w.db).list_approvals(ctx)
    listed = {row.id for row in rows}
    assert control.id in listed, "the listing left out its control row"
    return "allowed" if approval.id in listed else "filtered_out"


@case("M-APPR-033")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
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
    approval = await w.parked("P-MEMBER", "platform")
    return await _listed(w, "P-VIEWER", approval)


@case("M-APPR-035")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")

    async def listing() -> object:
        return _listed_in(await w.call("P-KEY-FULL", "GET", "/approvals"), approval)

    return await outcome(listing)


@case("M-APPR-036")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    token = await w.impersonate()

    async def listing() -> object:
        response = await w.present("P-IMPERSONATED", token, "GET", "/approvals")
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
