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

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.audit import current_impersonator, set_impersonator
from app.core.exceptions import AuthorizationError
from app.core.permissions import AuthContext, Perm
from app.core.security import verify_token
from app.db.models.agent import Agent, AgentKind, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.authoring import (
    HunkKind,
    SpecProposalBatch,
    SpecProposalHunk,
)
from app.db.models.conversation import Conversation
from app.db.models.resource_grant import GrantLevel, Visibility
from app.repositories import deployment_settings_repo
from app.schemas.agent_trigger import TriggerCreate
from app.schemas.api_key import ApiKeyCreate
from app.schemas.authoring import HunkDecision
from app.services.access import TABLE, agent_context, publisher_context
from app.services.agent_chat import ChatAgentRunner
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import AgentRunnerService, build_agent
from app.services.agent_test_set import AgentTestSetService
from app.services.agent_trigger import AgentTriggerService
from app.services.api_key import ApiKeyService
from app.services.assistant import AssistantService
from app.services.authoring import AuthoringService
from app.services.impersonation import ImpersonationService
from app.services.rag.vectorstore import BaseVectorStore
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    Outcome,
    World,
    outcome,
    session_context,
)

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


async def _clone(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRegistryService(w.db).clone(ctx, agent_id))


async def _ceiling(w: World, principal: str) -> Outcome:
    """Whether the agent count reaches `principal`, against the limit that always does.

    The organization has a limit of five and holds one agent; `held` is the count
    the rule withholds, `limit` and `at_limit` stay for everyone.
    """
    await deployment_settings_repo.upsert(w.db, update_data={"max_agents_per_organization": 5})
    await w.agent("P-OWNER", ORG)
    ctx = await w.ctx(principal)

    async def forecast() -> object:
        ceiling = await AgentRegistryService(w.db).ceiling(ctx)
        assert (ceiling.limit, ceiling.at_limit) == (5, False), "the limit is for every caller"
        return FILTERED_OUT if ceiling.held is None else ceiling

    return await outcome(forecast)


async def _own_trigger(w: World, creator: str, agent_id: UUID) -> AgentTrigger:
    """A routine `creator` made on the agent, acting as them (the consent publish may withdraw)."""
    ctx = await w.setup_ctx(creator)
    trigger = await AgentTriggerService(w.db).create(
        ctx,
        agent_id,
        TriggerCreate(prompt="Summarise the week", interval_seconds=3600, runs_as_creator=True),
    )
    assert trigger.runs_as_creator is True
    return trigger


async def _consent_after(
    w: World, trigger: AgentTrigger, act: Callable[[], Awaitable[object]]
) -> Outcome:
    """Do `act` (a publish), then whether the routine still acts as its creator.

    `allowed` is a consent that survived it, `filtered_out` one it withdrew.
    """

    async def acted() -> object:
        await act()
        await w.db.refresh(trigger)
        return FILTERED_OUT if not trigger.runs_as_creator else trigger

    return await outcome(acted)


@case("M-AGT-044")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.EDIT)
    return await _clone(w, "P-VIEWER", agent.id)


@case("M-AGT-045")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _clone(w, "P-MEMBER", agent.id)


@case("M-AGT-046")
async def _(w: World) -> Outcome:
    return await _ceiling(w, "P-BUILDER")


@case("M-AGT-047")
async def _(w: World) -> Outcome:
    return await _ceiling(w, "P-MEMBER")


@case("M-AGT-048")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", ORG)
    trigger = await _own_trigger(w, "P-BUILDER", agent.id)
    ctx = await w.ctx("P-BUILDER")
    return await _consent_after(
        w, trigger, lambda: AgentRegistryService(w.db).publish(ctx, agent.id)
    )


@case("M-AGT-049")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    kept = await _own_trigger(w, "P-OWNER", agent.id)
    theirs = await _own_trigger(w, "P-MEMBER", agent.id)
    ctx = await w.ctx("P-OWNER")
    answer = await _consent_after(
        w, theirs, lambda: AgentRegistryService(w.db).publish(ctx, agent.id)
    )
    # The publisher's own routine, on the same agent and the same publish, keeps it.
    await w.db.refresh(kept)
    assert kept.runs_as_creator is True
    return answer


@case("M-AGT-050")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", ORG)
    trigger = await _own_trigger(w, "P-BUILDER", agent.id)
    # No personal:consent, as a key is issued without it unless asked for.
    created = await ApiKeyService(w.db).create(
        await w.setup_ctx("P-BUILDER"),
        ApiKeyCreate(
            name="publisher",
            scopes=[Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION, Perm.AGENTS_PUBLISH],
        ),
    )

    async def publish() -> object:
        response = await w.present(
            "P-KEY-BUILDER", created.key, "POST", f"/agents/{agent.id}/publish", json={}, org=None
        )
        assert response.is_success, response.text
        return response

    return await _consent_after(w, trigger, publish)


async def _granted_member_routine(w: World) -> tuple[UUID, AgentTrigger]:
    """An org agent P-MEMBER may publish through an edit grant, with P-MEMBER's own routine on it."""
    agent = await w.agent("P-OWNER", ORG)
    await w.grant(AGENT, agent.id, "P-MEMBER", GrantLevel.EDIT)
    return agent.id, await _own_trigger(w, "P-MEMBER", agent.id)


@case("M-AGT-067")
async def _(w: World) -> Outcome:
    agent_id, trigger = await _granted_member_routine(w)
    ctx = await w.ctx("P-MEMBER")
    return await _consent_after(
        w, trigger, lambda: AgentRegistryService(w.db).publish(ctx, agent_id)
    )


async def _impersonated_ctx(w: World) -> AuthContext:
    """P-IMPERSONATED's context, with the impersonation bound as a request binds it.

    The token's verification sets `current_impersonator()` for the rest of the
    task, as `get_current_user` does for a request; the context itself is the
    target's session context over their rows. The case ends it with `set_impersonator(None)`.
    """
    token = await w.impersonate()
    payload = verify_token(token)
    assert payload is not None
    member = w.users["P-MEMBER"]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(member.id))
    w.acted_as.add("P-IMPERSONATED")
    assert current_impersonator() is not None
    return await session_context(w.db, member, w.org_a)


@case("M-AGT-051")
async def _(w: World) -> Outcome:
    agent_id, trigger = await _granted_member_routine(w)
    ctx = await _impersonated_ctx(w)
    try:
        return await _consent_after(
            w, trigger, lambda: AgentRegistryService(w.db).publish(ctx, agent_id)
        )
    finally:
        set_impersonator(None)


async def _conversation_environment(w: World, ctx: AuthContext, agent_id: UUID) -> Outcome:
    """Prepare a web run in P-MEMBER's private conversation; whether it gets a browser and desktop.

    As far as `AgentRunnerService.prepare`, which assembles the agent and opens
    its row without calling a model; `build_agent` is only watched.
    """
    conversation = Conversation(
        id=uuid4(), user_id=w.users["P-MEMBER"].id, organization_id=w.org_a.id, title="Chat"
    )
    w.db.add(conversation)
    await w.db.flush()

    async def prepared() -> object:
        with patch("app.services.agent_runner.build_agent", wraps=build_agent) as build:
            await AgentRunnerService(w.db).prepare(
                ctx, agent_id, surface=RunSurface.WEB, conversation_id=conversation.id
            )
        resources = build.call_args_list[0].kwargs["resources"]
        has = {"conversation_browser", "conversation_desktop"} <= set(resources)
        return resources if has else FILTERED_OUT

    return await outcome(prepared)


@case("M-AGT-052")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _conversation_environment(w, await w.ctx("P-MEMBER"), agent.id)


@case("M-AGT-053")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    ctx = await _impersonated_ctx(w)
    try:
        return await _conversation_environment(w, ctx, agent.id)
    finally:
        set_impersonator(None)


async def _test_set_estimate(w: World, principal: str, agent_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    service = AgentTestSetService(w.db, vector_store=MagicMock(spec=BaseVectorStore))
    return await outcome(lambda: service.estimate_bootstrap(ctx, agent_id))


@case("M-AGT-054")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _test_set_estimate(w, "P-VIEWER", agent.id)


@case("M-AGT-055")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _test_set_estimate(w, "P-MEMBER", agent.id)


@case("M-AGT-056")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    ctx = await w.ctx("P-VIEWER")
    service = AgentTestSetService(w.db, vector_store=MagicMock(spec=BaseVectorStore))
    return await outcome(lambda: service.bootstrap_for_agent(ctx, agent.id))


async def _approval_count(w: World, principal: str) -> Outcome:
    """The pending approvals the bubble counts for `principal`, with one waiting in the organization."""
    await w.parked("P-MEMBER", "ordinary")
    ctx = await w.ctx(principal)

    async def counted() -> object:
        signals = await AssistantService(w.db).signals(ctx)
        return signals if signals.pending_approvals else FILTERED_OUT

    return await outcome(counted)


async def _failed_run(w: World, principal: str) -> Outcome:
    """Whether `principal`'s own recent failed run is reported to them."""
    agent = await w.agent("P-OWNER", ORG)
    w.db.add(
        AgentRun(
            id=uuid4(),
            organization_id=w.org_a.id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            user_id=w.users[principal].id,
            status=RunStatus.FAILED.value,
            surface=RunSurface.WEB.value,
            started_at=datetime.now(UTC),
        )
    )
    await w.db.flush()
    ctx = await w.ctx(principal)

    async def reported() -> object:
        signals = await AssistantService(w.db).signals(ctx)
        return signals if signals.failed_run_id is not None else FILTERED_OUT

    return await outcome(reported)


async def _has_agents(w: World, principal: str, *, visible: bool) -> Outcome:
    if visible:
        await w.agent("P-OWNER", ORG)
    else:
        await w.agent("P-OWNER", PRIVATE)
    ctx = await w.ctx(principal)

    async def said() -> object:
        signals = await AssistantService(w.db).signals(ctx)
        return signals if signals.has_agents else FILTERED_OUT

    return await outcome(said)


@case("M-AGT-057")
async def _(w: World) -> Outcome:
    return await _approval_count(w, "P-OPERATOR")


@case("M-AGT-058")
async def _(w: World) -> Outcome:
    return await _approval_count(w, "P-MEMBER")


@case("M-AGT-059")
async def _(w: World) -> Outcome:
    return await _failed_run(w, "P-OPERATOR")


@case("M-AGT-060")
async def _(w: World) -> Outcome:
    return await _failed_run(w, "P-VIEWER")


@case("M-AGT-061")
async def _(w: World) -> Outcome:
    return await _has_agents(w, "P-VIEWER", visible=True)


@case("M-AGT-062")
async def _(w: World) -> Outcome:
    return await _has_agents(w, "P-VIEWER", visible=False)


async def _refresh_assistant(w: World, principal: str) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AssistantService(w.db).refresh(ctx, dry_run=True))


@case("M-AGT-063")
async def _(w: World) -> Outcome:
    return await _refresh_assistant(w, "P-ADMIN")


@case("M-AGT-064")
async def _(w: World) -> Outcome:
    return await _refresh_assistant(w, "P-BUILDER")


async def _accept_new_skill(w: World, owner: str, principal: str, *, grant: bool) -> Outcome:
    """`principal` accepts a suggestion to create a skill on `owner`'s agent."""
    agent = await w.agent(owner, PRIVATE)
    if grant:
        await w.grant(AGENT, agent.id, principal, GrantLevel.EDIT)
    batch = SpecProposalBatch(
        organization_id=w.org_a.id, agent_id=agent.id, source_started_at=datetime.now(UTC)
    )
    w.db.add(batch)
    await w.db.flush()
    hunk = SpecProposalHunk(
        organization_id=w.org_a.id,
        batch_id=batch.id,
        position=0,
        kind=HunkKind.CREATE_SKILL.value,
        origin="improve",
        new_value={
            "name": f"refund-policy-{uuid4().hex[:6]}",
            "description": "How refunds are answered",
            "content": "Refund within 30 days.",
        },
    )
    w.db.add(hunk)
    await w.db.flush()
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AuthoringService(w.db).decide(ctx, agent.id, hunk.id, HunkDecision(action="accept"))
    )


@case("M-AGT-065")
async def _(w: World) -> Outcome:
    return await _accept_new_skill(w, "P-OWNER", "P-OPERATOR", grant=True)


@case("M-AGT-066")
async def _(w: World) -> Outcome:
    return await _accept_new_skill(w, "P-BUILDER", "P-BUILDER", grant=False)


class _StoppedBeforeModel(Exception):
    """Raised in place of the first step after assembly, so a resume never reaches a model."""


_NO_DELEGATED_PERSONAL_MCP = "This run cannot use delegated personal MCP"


async def _resume_with_personal_key(w: World, ctx: AuthContext) -> Outcome:
    """Resume P-MEMBER's parked API run, which was admitted with a delegated personal MCP key.

    The stored key id goes back into `_assemble` as it is; the refusal under test comes
    before the key is looked up, so no committed key row is needed. A resume that gets
    past assembly is stopped before its model call, and counts as allowed; any other
    refusal fails the case.
    """
    agent = await w.agent("P-MEMBER", PRIVATE)
    run = AgentRun(
        id=uuid4(),
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=w.users["P-MEMBER"].id,
        status=RunStatus.AWAITING_APPROVAL.value,
        surface=RunSurface.API.value,
        started_at=datetime.now(UTC),
        paused_state={
            "messages": [],
            "tool_call_ids": {},
            "admitted_as": {"personal_mcp_key_id": str(uuid4()), "acts_for_sender": True},
        },
    )
    w.db.add(run)
    await w.db.flush()

    async def resume() -> object:
        with patch.object(
            AgentRunnerService, "_routine_budget_spent", side_effect=_StoppedBeforeModel
        ):
            try:
                await AgentRunnerService(w.db).resume(ctx, run.id)
            except AuthorizationError as exc:
                assert exc.message == _NO_DELEGATED_PERSONAL_MCP, "refused for another reason"
                raise
            except _StoppedBeforeModel:
                return None
        raise AssertionError("the resume ran past the point where a model is called")

    return await outcome(resume)


@case("M-AGT-068")
async def _(w: World) -> Outcome:
    ctx = await _impersonated_ctx(w)
    try:
        return await _resume_with_personal_key(w, ctx)
    finally:
        set_impersonator(None)


@case("M-AGT-069")
async def _(w: World) -> Outcome:
    return await _resume_with_personal_key(w, await w.ctx("P-MEMBER"))


async def _pinning_caller(w: World, delegate: Agent) -> Agent:
    """An org-visible published agent whose live version pins `delegate`, as a caller the publish dialog lists."""
    caller = await w.agent("P-OWNER", ORG)
    assert delegate.current_version_id is not None and caller.current_version_id is not None
    version = await w.db.get(AgentVersion, caller.current_version_id)
    assert version is not None
    version.spec = {
        **version.spec,
        "subagents": [
            {"agent_id": str(delegate.id), "agent_version_id": str(delegate.current_version_id)}
        ],
    }
    await w.db.flush()
    return caller


async def _republishable(w: World, principal: str) -> Outcome:
    """Whether the publish dialog lets `principal` republish the assistant, a caller of the delegate.

    An ordinary caller of the same delegate is the control: the dialog must offer it, so a
    dialog that offered nothing cannot pass as having dropped the assistant.
    """
    delegate = await w.agent("P-OWNER", ORG)
    ordinary = await _pinning_caller(w, delegate)
    assistant = await _pinning_caller(w, delegate)
    await w.make_assistant(assistant)
    ctx = await w.ctx(principal)

    async def callers() -> object:
        listed = await AgentRegistryService(w.db).callers(ctx, delegate.id)
        offered = {item.agent_id: item.can_publish for item in listed.items}
        assert offered[ordinary.id], "the dialog did not offer its control caller"
        return listed if offered[assistant.id] else FILTERED_OUT

    return await outcome(callers)


@case("M-AGT-070")
async def _(w: World) -> Outcome:
    return await _republishable(w, "P-BUILDER")


@case("M-AGT-071")
async def _(w: World) -> Outcome:
    return await _republishable(w, "P-ADMIN")


async def _own_agent(w: World) -> tuple[Agent, AuthContext]:
    """A published agent and the context of a run that is that agent itself."""
    agent = await w.agent("P-OWNER", ORG)
    w.acted_as.add("P-AGENT-PRINCIPAL")
    return agent, agent_context(organization_id=w.org_a.id, agent_id=agent.id)


@case("M-AGT-072")
async def _(w: World) -> Outcome:
    agent, ctx = await _own_agent(w)
    return await outcome(lambda: AgentRegistryService(w.db).get_runnable_spec(ctx, agent.id))


@case("M-AGT-073")
async def _(w: World) -> Outcome:
    agent, ctx = await _own_agent(w)
    return await outcome(
        lambda: AgentRegistryService(w.db).set_metadata(
            ctx, agent.id, categories=["support"], tags=[]
        )
    )


@case("M-AGT-074")
async def _(w: World) -> Outcome:
    _, ctx = await _own_agent(w)
    other = await w.agent("P-OWNER", ORG)
    return await outcome(lambda: AgentRegistryService(w.db).get_runnable_spec(ctx, other.id))


@case("M-AGT-075")
async def _(w: World) -> Outcome:
    other = await w.agent("P-OWNER", ORG)
    w.acted_as.add("P-AGENT-PRINCIPAL")
    ctx = agent_context(
        organization_id=w.org_a.id,
        agent_id=uuid4(),
        grants=[(TABLE, other.id, GrantLevel.EDIT)],
    )
    return await outcome(lambda: AgentRegistryService(w.db).get_runnable_spec(ctx, other.id))


async def _delegates(w: World, principal: str, ctx: AuthContext, delegate: Agent) -> Outcome:
    """Whether the catalog a context may delegate to offers `delegate`, against a control.

    The control is the same catalog read for a signed-in builder, who is offered the
    delegate, so an empty answer for the context under test cannot be a catalog that
    is empty for everyone.
    """
    control = await AgentRegistryService(w.db).accessible_delegates(
        await w.setup_ctx("P-BUILDER"), exclude=frozenset()
    )
    assert delegate.id in {ref.agent_id for ref in control}, "the control catalog lost its agent"
    w.acted_as.add(principal)
    offered = await AgentRegistryService(w.db).accessible_delegates(ctx, exclude=frozenset())
    return "allowed" if delegate.id in {ref.agent_id for ref in offered} else "filtered_out"


@case("M-AGT-076")
async def _(w: World) -> Outcome:
    delegate = await w.agent("P-OWNER", ORG)
    return await _delegates(w, "P-BUILDER", await w.setup_ctx("P-BUILDER"), delegate)


@case("M-AGT-077")
async def _(w: World) -> Outcome:
    delegate = await w.agent("P-OWNER", ORG)
    stand_in = await publisher_context(
        w.db, organization_id=w.org_a.id, publisher_user_id=w.users["P-BUILDER"].id
    )
    return await _delegates(w, "P-PUBLISHER", stand_in, delegate)


@case("M-AGT-078")
async def _(w: World) -> Outcome:
    delegate = await w.agent("P-OWNER", ORG)
    fired = replace(
        await w.setup_ctx("P-BUILDER"), subject_is_publisher_fallback=True, routine_id=uuid4()
    )
    return await _delegates(w, "P-ROUTINE-CREATOR", fired, delegate)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_agents_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in agents.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
