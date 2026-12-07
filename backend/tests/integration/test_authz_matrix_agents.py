"""The agents characterization matrix, `docs/plans/authz/m0/matrices/agents.yaml`, against real rows.

One test per case, the pytest id being the case's ID. Each case builds the rows it
needs on top of the shared world, then asks one public entry point as one
principal, and asserts what that entry point does **today** in the matrix's words.
A case pinned `suspicious` asserts today's behaviour as well: the finding it
names is what is expected to change it, in a separate PR, together with the case.

No case reaches a model. A run is asked as far as `get_runnable_spec`, which is
where every run surface decides `agents:run`, and the web chat socket's check as
far as `ChatAgentRunner.refuse_system_agent`, which it awaits before anything is
written.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import pytest

from app.db.models.agent import AgentKind
from app.db.models.resource_grant import GrantLevel, Visibility
from app.services.agent_chat import ChatAgentRunner
from app.services.agent_registry import AgentRegistryService
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AGENT = "agent"
PRIVATE, TEAM, ORG = Visibility.PRIVATE, Visibility.TEAM, Visibility.ORG


@dataclass(frozen=True)
class Case:
    id: str
    principal: str
    expected: Outcome
    run: Callable[[World], Awaitable[Outcome]]


CASES: list[Case] = []


def case(
    case_id: str, principal: str, expected: Outcome
) -> Callable[[Callable[[World], Awaitable[Outcome]]], None]:
    def register(run: Callable[[World], Awaitable[Outcome]]) -> None:
        CASES.append(Case(case_id, principal, expected, run))

    return register


async def _card(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRegistryService(w.db).card(ctx, agent_id))


async def _listed(w: World, principal: str, agent_id: UUID) -> Outcome:
    """Whether the listing shows `agent_id`, against a control it must show.

    The control is an org-visible agent of `principal`'s own, so a listing that
    answered with nothing at all cannot pass as having filtered the row out.
    """
    ctx = await w.ctx(principal)
    control = await w.agent(principal, ORG)

    async def listing() -> object:
        items, _ = await AgentRegistryService(w.db).list_agents(ctx, limit=100)
        listed = {item.id for item in items}
        assert control.id in listed, "the listing left out its control row"
        return items if agent_id in listed else FILTERED_OUT

    return await outcome(listing)


async def _configuration(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRegistryService(w.db).list_versions(ctx, agent_id))


async def _edit(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AgentRegistryService(w.db).set_metadata(
            ctx, agent_id, categories=["support"], tags=[]
        )
    )


async def _publish(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRegistryService(w.db).publish(ctx, agent_id))


async def _run(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRegistryService(w.db).get_runnable_spec(ctx, agent_id))


@case("M-AGT-001", "P-MEMBER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _card(w, "P-MEMBER", agent.id)


@case("M-AGT-002", "P-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _card(w, "P-MEMBER", agent.id)


@case("M-AGT-003", "P-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", TEAM)
    return await _card(w, "P-MEMBER", agent.id)


@case("M-AGT-004", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE_ONLY)
    return await _card(w, "P-VIEWER", agent.id)


@case("M-AGT-005", "P-MEMBER", "filtered_out")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _listed(w, "P-MEMBER", agent.id)


@case("M-AGT-006", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT, agent.id, ["P-VIEWER"], GrantLevel.USE_ONLY)
    return await _listed(w, "P-VIEWER", agent.id)


@case("M-AGT-007", "P-VIEWER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE_ONLY)
    return await _configuration(w, "P-VIEWER", agent.id)


@case("M-AGT-008", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.READ)
    return await _configuration(w, "P-VIEWER", agent.id)


@case("M-AGT-009", "P-OPERATOR", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _configuration(w, "P-OPERATOR", agent.id)


@case("M-AGT-010", "P-BUILDER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _configuration(w, "P-BUILDER", agent.id)


@case("M-AGT-011", "P-MEMBER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _configuration(w, "P-MEMBER", agent.id)


@case("M-AGT-012", "P-BUILDER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-013", "P-BUILDER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-014", "P-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _edit(w, "P-MEMBER", agent.id)


@case("M-AGT-015", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.EDIT)
    return await _edit(w, "P-VIEWER", agent.id)


@case("M-AGT-016", "P-VIEWER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE)
    return await _edit(w, "P-VIEWER", agent.id)


@case("M-AGT-017", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT, agent.id, ["P-VIEWER"], GrantLevel.EDIT)
    return await _edit(w, "P-VIEWER", agent.id)


@case("M-AGT-018", "P-ADMIN", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _edit(w, "P-ADMIN", agent.id)


@case("M-AGT-019", "P-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE, published=False)
    return await _publish(w, "P-MEMBER", agent.id)


@case("M-AGT-020", "P-MEMBER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE, published=False)
    await w.grant(AGENT, agent.id, "P-MEMBER", GrantLevel.EDIT)
    return await _publish(w, "P-MEMBER", agent.id)


@case("M-AGT-021", "P-BUILDER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE, published=False)
    return await _publish(w, "P-BUILDER", agent.id)


@case("M-AGT-022", "P-OWNER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE, published=False)
    return await _publish(w, "P-OWNER", agent.id)


@case("M-AGT-023", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE_ONLY)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-024", "P-VIEWER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.READ)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-025", "P-VIEWER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.READ)
    await w.group_grant(AGENT, agent.id, ["P-VIEWER"], GrantLevel.USE)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-026", "P-MEMBER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _run(w, "P-MEMBER", agent.id)


@case("M-AGT-027", "P-VIEWER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-028", "P-OTHER-ORG-OWNER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _card(w, "P-OTHER-ORG-OWNER", agent.id)


@case("M-AGT-029", "P-OTHER-ORG-OWNER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: w.call("P-OTHER-ORG-OWNER", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-030", "P-NON-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: w.call("P-NON-MEMBER", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-031", "P-APP-ADMIN-MEMBER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _edit(w, "P-APP-ADMIN-MEMBER", agent.id)


@case("M-AGT-032", "P-APP-ADMIN-NON-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-APP-ADMIN-NON-MEMBER", "GET", f"/agents/{agent.id}/card")
    )


@case("M-AGT-033", "P-DEACTIVATED", "principal_revoked")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: w.call("P-DEACTIVATED", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-034", "P-KEY-FULL", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    body = {"categories": ["support"], "tags": []}
    return await outcome(
        lambda: w.call("P-KEY-FULL", "PATCH", f"/agents/{agent.id}/metadata", json=body)
    )


@case("M-AGT-035", "P-KEY-READONLY", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    body = {"categories": ["support"], "tags": []}
    return await outcome(
        lambda: w.call("P-KEY-READONLY", "PATCH", f"/agents/{agent.id}/metadata", json=body)
    )


@case("M-AGT-036", "P-KEY-READONLY", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-KEY-READONLY", GrantLevel.EDIT)
    body = {"categories": ["support"], "tags": []}
    return await outcome(
        lambda: w.call("P-KEY-READONLY", "PATCH", f"/agents/{agent.id}/metadata", json=body)
    )


@case("M-AGT-037", "P-KEY-READONLY", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await outcome(lambda: w.call("P-KEY-READONLY", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-038", "P-BUILDER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    await w.make_assistant(agent)
    ctx = await w.ctx("P-BUILDER")
    card = await AgentRegistryService(w.db).card(ctx, agent.id)
    # F-211: the card offers what M-AGT-039 and M-AGT-040 then refuse.
    assert (card.can_edit, card.can_publish) == (True, True)
    return "allowed"


@case("M-AGT-039", "P-BUILDER", "authorization_error")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    await w.make_assistant(agent)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-040", "P-BUILDER", "authorization_error")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG, published=False)
    await w.make_assistant(agent)
    return await _publish(w, "P-BUILDER", agent.id)


@case("M-AGT-041", "P-BUILDER", "authorization_error")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG, kind=AgentKind.JUDGE)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-042", "P-APP-ADMIN-MEMBER", "allowed")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _run(w, "P-APP-ADMIN-MEMBER", agent.id)


@case("M-AGT-043", "P-APP-ADMIN-MEMBER", "not_found")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    user = w.user("P-APP-ADMIN-MEMBER")
    return await outcome(
        lambda: ChatAgentRunner(w.db).refuse_system_agent(
            user=user, organization_id=w.org_a.id, agent_id=agent.id
        )
    )


@pytest.mark.parametrize("matrix_case", CASES, ids=[c.id for c in CASES])
async def test_agents_matrix(authz_world: World, matrix_case: Case) -> None:
    assert await matrix_case.run(authz_world) == matrix_case.expected
