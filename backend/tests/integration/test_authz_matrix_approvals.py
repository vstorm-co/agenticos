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

import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.agents.approval import ApprovalRequest
from app.agents.runtime_questions import RuntimeAnswer, RuntimeQuestionResponse
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent_run import AgentRun, ToolApproval
from app.db.models.conversation import Conversation
from app.schemas.api_key import ApiKeyCreate
from app.services import runtime_tool_approvals
from app.services.agent_runner import ApprovalChannel
from app.services.api_key import ApiKeyService
from app.services.approvals import ApprovalService
from app.services.outcome import OutcomeService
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


async def _live(
    w: World, principal: str, approval: ToolApproval, *, platform: bool, card_sent: bool = True
) -> Outcome:
    """`principal` answers a call a desktop run forwards while its RPC stays open.

    `decide_live` opens its own sessions; here they are the world's, so the rows the
    case wrote are the ones it reads. The member answers "No", so nothing runs.

    A member `_decider` refuses must not get the card at all: `card_sent=False` asserts
    that, since `ApprovalService.decide` would refuse the "No" later with the same
    permission and hide a `_decider` that let them through.
    """
    shown: list[object] = []
    user = w.as_user(principal)
    channel = ApprovalChannel(
        organization_id=w.org_a.id, agent_id=approval.agent_id, run_id=approval.run_id
    )
    request = ApprovalRequest(
        capability_id="platform" if platform else "email",
        tool_name="agenticos_publish_agent" if platform else "send_email",
        tool_call_id=f"native-{uuid.uuid4().hex[:8]}",
        tool_args={"agent_id": "x"} if platform else {"to": "customer@example.com"},
        always_asks=platform,
        platform_call=platform,
    )

    @asynccontextmanager
    async def sessions() -> AsyncGenerator[object]:
        yield w.db

    async def answer_no(card: object) -> RuntimeQuestionResponse:
        shown.append(card)
        return RuntimeQuestionResponse(answers=[RuntimeAnswer(selected=["No"])])

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runtime_tool_approvals, "get_db_context", sessions)
        result = await outcome(lambda: channel.live(request, user_id=user.id, questions=answer_no))
    assert bool(shown) is card_sent, "the card was sent to a member the rule refuses"
    return result


async def _remembering_run(w: World, person: str) -> ToolApproval:
    """A pending ordinary call on `person`'s web chat run, which has a conversation."""
    approval = await w.parked(person, "ordinary")
    run = await w.db.get(AgentRun, approval.run_id)
    assert run is not None
    conversation = Conversation(
        id=uuid.uuid4(), organization_id=w.org_a.id, user_id=w.user(person).id
    )
    w.db.add(conversation)
    await w.db.flush()
    run.conversation_id = conversation.id
    await w.db.flush()
    return approval


async def _parked_share_memory(w: World, person: str) -> ToolApproval:
    """A pending `share_memory` call that always asks, on `person`'s private agent's run.

    Its `claim` key quotes the run's memory: the key `private_approval_fields` withholds
    from readers who may not see the run.
    """
    base = await w.parked(person, "ordinary")
    return await ApprovalService(w.db).request(
        approval_id=uuid.uuid4(),
        organization_id=w.org_a.id,
        run_id=base.run_id,
        agent_id=base.agent_id,
        tool_id="share_memory",
        tool_args={"claim": "the customer prefers invoices by post"},
        capability_tool_id="share_memory",
        context={"claim": "the customer prefers invoices by post"},
        always_asks=True,
    )


async def _claim_shown(w: World, principal: str, approval: ToolApproval) -> Outcome:
    """Whether `principal`'s queue shows the call with its private `claim` key."""
    ctx = await w.ctx(principal)
    rows, _ = await ApprovalService(w.db).list_approvals(ctx)
    row = next((row for row in rows if row.id == approval.id), None)
    assert row is not None, "the queue left out the call itself"
    return "filtered_out" if row.content_hidden else "allowed"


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


@case("M-APPR-037")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    return await _live(w, "P-MEMBER", approval, platform=True)


@case("M-APPR-038")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _live(w, "P-MEMBER", approval, platform=False, card_sent=False)


@case("M-APPR-039")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _live(w, "P-OPERATOR", approval, platform=False)


@case("M-APPR-040")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    return await _live(w, "P-APP-ADMIN-NON-MEMBER", approval, platform=False, card_sent=False)


@case("M-APPR-041")
async def _(w: World) -> Outcome:
    approval = await _remembering_run(w, "P-OPERATOR")
    ctx = await w.ctx("P-OPERATOR")
    return await outcome(
        lambda: ApprovalService(w.db).decide(
            ctx, approval.id, approved=True, remember_scope="conversation"
        )
    )


@case("M-APPR-042")
async def _(w: World) -> Outcome:
    approval = await _remembering_run(w, "P-OPERATOR")
    w.org_a.chat_may_waive_approvals = False
    await w.db.flush()
    ctx = await w.ctx("P-OPERATOR")
    return await outcome(
        lambda: ApprovalService(w.db).decide(
            ctx, approval.id, approved=True, remember_scope="conversation"
        )
    )


@case("M-APPR-043")
async def _(w: World) -> Outcome:
    approval = await _remembering_run(w, "P-OPERATOR")
    # The session context was built while they were a member; the service re-reads.
    ctx = await w.ctx("P-OPERATOR")
    await w.remove("P-OPERATOR")
    return await outcome(
        lambda: ApprovalService(w.db).decide(
            ctx, approval.id, approved=True, remember_scope="conversation"
        )
    )


@case("M-APPR-044")
async def _(w: World) -> Outcome:
    approval = await _remembering_run(w, "P-OPERATOR")
    ctx = await w.ctx("P-OPERATOR")
    await w.set_role("P-OPERATOR", OrgRoleName.VIEWER)
    return await outcome(
        lambda: ApprovalService(w.db).decide(
            ctx, approval.id, approved=True, remember_scope="conversation"
        )
    )


async def _inbox_count(w: World, principal: str) -> int | None:
    ctx = await w.ctx(principal)
    return (await OutcomeService(w.db).inbox_items(ctx)).pending_approvals


@case("M-APPR-045")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "ordinary")
    count = await _inbox_count(w, "P-OPERATOR")
    assert approval.id is not None
    return "filtered_out" if not count else "allowed"


@case("M-APPR-046")
async def _(w: World) -> Outcome:
    approval = await w.parked("P-MEMBER", "platform")
    count = await _inbox_count(w, "P-MEMBER")
    # The queue lists this same call to the same person, and only they may approve it.
    ctx = await w.ctx("P-MEMBER")
    rows, _ = await ApprovalService(w.db).list_approvals(ctx)
    assert approval.id in {row.id for row in rows}, "the queue left out its own call"
    return "filtered_out" if count is None else "allowed"


@case("M-APPR-047")
async def _(w: World) -> Outcome:
    approval = await _parked_share_memory(w, "P-MEMBER")
    return await _claim_shown(w, "P-OPERATOR", approval)


@case("M-APPR-048")
async def _(w: World) -> Outcome:
    approval = await _parked_share_memory(w, "P-OPERATOR")
    return await _claim_shown(w, "P-OPERATOR", approval)


@case("M-APPR-049")
async def _(w: World) -> Outcome:
    approval = await _parked_share_memory(w, "P-MEMBER")
    return await _decide(w, "P-OPERATOR", approval, approved=True)


async def _approvals_only_key(w: World) -> AuthContext:
    """The context of a key P-ADMIN issues for `approvals:decide` alone: it decides, but views no run."""
    keys = ApiKeyService(w.db)
    created = await keys.create(
        await w.setup_ctx("P-ADMIN"),
        ApiKeyCreate(name="P-KEY-NARROW", scopes=[Perm.APPROVALS_DECIDE]),
    )
    w.acted_as.add("P-KEY-NARROW")
    return (await keys.authenticate(created.key)).context


@case("M-APPR-050")
async def _(w: World) -> Outcome:
    approval = await _parked_share_memory(w, "P-MEMBER")
    ctx = await _approvals_only_key(w)
    rows, _ = await ApprovalService(w.db).list_approvals(ctx)
    row = next((row for row in rows if row.id == approval.id), None)
    assert row is not None, "the queue left out the call itself"
    return "filtered_out" if row.content_hidden else "allowed"


@case("M-APPR-051")
async def _(w: World) -> Outcome:
    approval = await _parked_share_memory(w, "P-MEMBER")
    ctx = await _approvals_only_key(w)
    return await outcome(lambda: ApprovalService(w.db).decide(ctx, approval.id, approved=True))


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_approvals_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in approvals.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
