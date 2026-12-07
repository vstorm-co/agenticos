"""The agents characterization matrix, `docs/plans/authz/m0/matrices/agents.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the rows the
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.
A case pinned `suspicious` asserts today's behaviour as well: the finding it
names is what is expected to change it, in a separate PR, together with the case.

No case reaches a model. A run is asked as far as `get_runnable_spec`, which is
where every run surface decides `agents:run`, and the web chat socket's check as
far as `ChatAgentRunner.refuse_system_agent`, which it awaits before anything is
written.
"""

from collections.abc import Callable
from uuid import UUID

import pytest

from app.db.models.agent import AgentKind
from app.db.models.resource_grant import GrantLevel, Visibility
from app.services.agent_chat import ChatAgentRunner
from app.services.agent_registry import AgentRegistryService
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AGENT = "agent"
PRIVATE, TEAM, ORG = Visibility.PRIVATE, Visibility.TEAM, Visibility.ORG

MATRIX = authz_matrix.load("agents")
SETUPS, case = authz_matrix.registry()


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


@case("M-AGT-001")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _card(w, "P-MEMBER", agent.id)


@case("M-AGT-002")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _card(w, "P-MEMBER", agent.id)


@case("M-AGT-003")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", TEAM)
    return await _card(w, "P-MEMBER", agent.id)


@case("M-AGT-004")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE_ONLY)
    return await _card(w, "P-VIEWER", agent.id)


@case("M-AGT-005")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _listed(w, "P-MEMBER", agent.id)


@case("M-AGT-006")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT, agent.id, ["P-VIEWER"], GrantLevel.USE_ONLY)
    return await _listed(w, "P-VIEWER", agent.id)


@case("M-AGT-007")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE_ONLY)
    return await _configuration(w, "P-VIEWER", agent.id)


@case("M-AGT-008")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.READ)
    return await _configuration(w, "P-VIEWER", agent.id)


@case("M-AGT-009")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _configuration(w, "P-OPERATOR", agent.id)


@case("M-AGT-010")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _configuration(w, "P-BUILDER", agent.id)


@case("M-AGT-011")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _configuration(w, "P-MEMBER", agent.id)


@case("M-AGT-012")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-013")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-014")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _edit(w, "P-MEMBER", agent.id)


@case("M-AGT-015")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.EDIT)
    return await _edit(w, "P-VIEWER", agent.id)


@case("M-AGT-016")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE)
    return await _edit(w, "P-VIEWER", agent.id)


@case("M-AGT-017")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT, agent.id, ["P-VIEWER"], GrantLevel.EDIT)
    return await _edit(w, "P-VIEWER", agent.id)


@case("M-AGT-018")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _edit(w, "P-ADMIN", agent.id)


@case("M-AGT-019")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE, published=False)
    return await _publish(w, "P-MEMBER", agent.id)


@case("M-AGT-020")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE, published=False)
    await w.grant(AGENT, agent.id, "P-MEMBER", GrantLevel.EDIT)
    return await _publish(w, "P-MEMBER", agent.id)


@case("M-AGT-021")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE, published=False)
    return await _publish(w, "P-BUILDER", agent.id)


@case("M-AGT-022")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE, published=False)
    return await _publish(w, "P-OWNER", agent.id)


@case("M-AGT-023")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE_ONLY)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-024")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.READ)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-025")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.READ)
    await w.group_grant(AGENT, agent.id, ["P-VIEWER"], GrantLevel.USE)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-026")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _run(w, "P-MEMBER", agent.id)


@case("M-AGT-027")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _run(w, "P-VIEWER", agent.id)


@case("M-AGT-028")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _card(w, "P-OTHER-ORG-OWNER", agent.id)


@case("M-AGT-029")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: w.call("P-OTHER-ORG-OWNER", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-030")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: w.call("P-NON-MEMBER", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-031")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _edit(w, "P-APP-ADMIN-MEMBER", agent.id)


@case("M-AGT-032")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-APP-ADMIN-NON-MEMBER", "GET", f"/agents/{agent.id}/card")
    )


@case("M-AGT-033")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: w.call("P-DEACTIVATED", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-034")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    body = {"categories": ["support"], "tags": []}
    return await outcome(
        lambda: w.call("P-KEY-FULL", "PATCH", f"/agents/{agent.id}/metadata", json=body)
    )


@case("M-AGT-035")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    body = {"categories": ["support"], "tags": []}
    return await outcome(
        lambda: w.call("P-KEY-READONLY", "PATCH", f"/agents/{agent.id}/metadata", json=body)
    )


@case("M-AGT-036")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-KEY-READONLY", GrantLevel.EDIT)
    body = {"categories": ["support"], "tags": []}
    return await outcome(
        lambda: w.call("P-KEY-READONLY", "PATCH", f"/agents/{agent.id}/metadata", json=body)
    )


@case("M-AGT-037")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await outcome(lambda: w.call("P-KEY-READONLY", "GET", f"/agents/{agent.id}/card"))


@case("M-AGT-038")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    await w.make_assistant(agent)
    ctx = await w.ctx("P-BUILDER")
    card = await AgentRegistryService(w.db).card(ctx, agent.id)
    # F-211: the card offers what M-AGT-039 and M-AGT-040 then refuse.
    assert (card.can_edit, card.can_publish) == (True, True)
    return "allowed"


@case("M-AGT-039")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    await w.make_assistant(agent)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-040")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG, published=False)
    await w.make_assistant(agent)
    return await _publish(w, "P-BUILDER", agent.id)


@case("M-AGT-041")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG, kind=AgentKind.JUDGE)
    return await _edit(w, "P-BUILDER", agent.id)


@case("M-AGT-042")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _run(w, "P-APP-ADMIN-MEMBER", agent.id)


@case("M-AGT-043")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    user = w.as_user("P-APP-ADMIN-MEMBER")
    return await outcome(
        lambda: ChatAgentRunner(w.db).refuse_system_agent(
            user=user, organization_id=w.org_a.id, agent_id=agent.id
        )
    )


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_agents_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in agents.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
