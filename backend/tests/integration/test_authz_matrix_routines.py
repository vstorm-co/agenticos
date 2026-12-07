"""The routines characterization matrix, `docs/plans/authz/m0/matrices/routines.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the rows the
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.

A routine is made the way the console makes it: `AgentTriggerService.create` with
its creator's session context, built by the request dependencies themselves. The
creator is the owner of the row, not the actor, so it is not recorded in
`acted_as`; the actor is whoever then manages it, or the fire itself.

A fire (P-ROUTINE-CREATOR, P-DEMOTED-MIDRUN, P-REMOVED-MIDRUN) goes through the
worker's own entry point, `AgentTriggerService.fire_job`, with the payload
`queue_fire` would have written. It is stopped where the run would begin:
`AgentRunnerService.execute` is replaced by a stop that keeps the context the fire
built and raises past every handler, so no run, model or network is reached. A
fire has no caller to answer, so how it ended is read back and named in the
matrix's words:

- it reached the run, with the creator's context: `allowed`;
- it disabled the routine because the creator is no longer an active member
  (`creator_not_active`): `principal_revoked`;
- it disabled the routine because the creator may no longer run the agent
  (`creator_cannot_run_agent`), or recorded a blocked attempt at source review:
  `authorization_error`.

What the run then does with that context is asked of the public pieces the run
itself calls with it: `RoutineAuthority.capture` and `check_in` (the per-tool
re-check of a routine run), and the memory tool `write_memory`, given the
audience `derive_audience` makes of the fire's context exactly as the runner
does. A memory tool refuses with a sentence rather than an exception; its
read-only and no-store refusals are a `tool_error`.
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RunUsage
from sqlalchemy import select

from app.agents.audience import derive_audience
from app.agents.capabilities.memory_files._toolset import _NO_STORE, _READ_ONLY, MemoryToolset
from app.agents.deps import AgentDeps
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.resource_grant import GrantLevel, Visibility
from app.repositories import agent_trigger_repo, resource_grant_repo
from app.schemas.agent_trigger import TriggerCreate, TriggerUpdate
from app.services import memory as memory_store
from app.services.agent_runner import AgentRunnerService
from app.services.agent_trigger import AgentTriggerService
from app.services.member import MemberService
from app.services.routine_authority import RoutineAuthority
from app.services.routine_sources import read_policy
from app.worker.jobs import FireTrigger
from tests.integration import authz_matrix
from tests.integration.authz_world import Outcome, World, outcome, session_context

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AGENT = "agent"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG

MATRIX = authz_matrix.load("routines")
SETUPS, case = authz_matrix.registry()


async def _creator_ctx(w: World, creator: str) -> AuthContext:
    """`creator`'s console session in org A, for making a row; not recorded as an actor."""
    return await session_context(w.db, w.users[creator], w.org_a)


async def _routine(
    w: World,
    creator: str,
    agent: Agent,
    *,
    runs_as_creator: bool = False,
    event: bool = False,
) -> AgentTrigger:
    """A routine `creator` made on `agent` through the console's create, as they would."""
    if event:
        data = TriggerCreate(
            prompt="Triage what arrived",
            trigger_type="event",
            event_source="webhook",
            event_secret="s" * 24,
            runs_as_creator=runs_as_creator,
        )
    else:
        data = TriggerCreate(
            prompt="Summarise the week", interval_seconds=3600, runs_as_creator=runs_as_creator
        )
    ctx = await _creator_ctx(w, creator)
    return await AgentTriggerService(w.db).create(ctx, agent.id, data)


def _queued(trigger: AgentTrigger) -> FireTrigger:
    """The payload `queue_fire` writes for this routine as it stands now."""
    return FireTrigger(
        trigger_id=trigger.id, source_policy_id=read_policy(trigger.approved_sources).id
    )


@dataclass
class _RunReached(BaseException):
    """The fire got as far as the run; carries what it would have run with.

    A `BaseException`, so the fire's blanket `except Exception` recovery, which
    rolls the session back, never sees it.
    """

    ctx: AuthContext
    agent_id: UUID
    options: dict[str, Any]


@contextmanager
def _stopped_at_run() -> Generator[None]:
    async def execute(
        self: AgentRunnerService, ctx: AuthContext, agent_id: UUID, prompt: str, **options: Any
    ) -> None:
        raise _RunReached(ctx, agent_id, options)

    with patch.object(AgentRunnerService, "execute", execute):
        yield


# How a fire ended, in the matrix's words; anything else fails the case.
_ENDINGS: dict[str, Outcome] = {
    "disabled:creator_not_active": "principal_revoked",
    "disabled:creator_cannot_run_agent": "authorization_error",
    "blocked:source_review_required": "authorization_error",
}


async def _ending(w: World, trigger_id: UUID, attempt_id: UUID | None) -> str:
    if attempt_id is not None:
        attempts, _ = await agent_trigger_repo.list_attempts(
            w.db, trigger_id=trigger_id, organization_id=w.org_a.id, skip=0, limit=100
        )
        attempt = next(a for a in attempts if a.id == attempt_id)
        return f"{attempt.status}:{attempt.reason}"
    disabled = await w.db.scalars(
        select(AppAdminAuditLog).where(
            AppAdminAuditLog.action == "agent.trigger_disabled",
            AppAdminAuditLog.organization_id == w.org_a.id,
        )
    )
    reasons = [
        (entry.details or {}).get("reason")
        for entry in disabled
        if (entry.details or {}).get("trigger_id") == str(trigger_id)
    ]
    assert len(reasons) == 1, f"the fire neither ran, disabled nor blocked the routine: {reasons}"
    return f"disabled:{reasons[0]}"


async def _fire(
    w: World, principal: str, payload: FireTrigger
) -> tuple[Outcome, _RunReached | None]:
    """The worker's fire of `payload`, as `principal`, stopped where the run would begin."""
    w.acted_as.add(principal)
    try:
        with _stopped_at_run():
            result = await AgentTriggerService(w.db).fire_job(payload)
    except _RunReached as reached:
        return "allowed", reached
    ending = await _ending(w, payload.trigger_id, result.attempt_id)
    answer = _ENDINGS.get(ending)
    assert answer is not None, f"a fire that ended {ending!r} is no matrix answer"
    return answer, None


async def _fired_run(w: World, principal: str, trigger: AgentTrigger) -> _RunReached:
    """What the run of a fire that must reach it would run with."""
    answer, reached = await _fire(w, principal, _queued(trigger))
    assert answer == "allowed" and reached is not None, f"the fire did not reach the run: {answer}"
    return reached


async def _write_memory(reached: _RunReached) -> Outcome:
    """The memory tool's write, in the audience the runner derives from the fire's context.

    The store itself is replaced: the decision is taken before it, and a real
    write would open its own session that cannot see this test's rows.
    """
    ctx = reached.ctx
    audience = derive_audience(
        user_id=ctx.user_id,
        subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
        fired_as_creator=ctx.fired_as_creator,
        room_key=reached.options.get("memory_room_key"),
        via_api_key=ctx.api_key_id is not None,
    )
    deps = AgentDeps(
        organization_id=ctx.organization_id, agent_id=reached.agent_id, audience=audience
    )
    run = RunContext(deps=deps, model=TestModel(), usage=RunUsage(), retry=0, max_retries=1)
    with patch.object(memory_store, "write_file", AsyncMock(return_value=True)):
        answer = await MemoryToolset().write_memory(run, "standup", "Moved to Tuesdays")
    if answer in (_READ_ONLY, _NO_STORE):
        return "tool_error"
    assert answer.startswith("Saved note"), f"write_memory answered neither way: {answer}"
    return "allowed"


async def _captured(w: World, reached: _RunReached) -> RoutineAuthority:
    """The routine authority the run captures from the fire's context before its first tool."""
    authority = await RoutineAuthority.capture(
        w.db, reached.ctx, agent_id=reached.agent_id, run=None
    )
    assert authority is not None
    return authority


async def _create(w: World, principal: str, agent_id: UUID, data: TriggerCreate) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentTriggerService(w.db).create(ctx, agent_id, data))


async def _update(w: World, principal: str, trigger: AgentTrigger, data: TriggerUpdate) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AgentTriggerService(w.db).update(ctx, trigger.agent_id, trigger.id, data)
    )


async def _delete(w: World, principal: str, trigger: AgentTrigger) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AgentTriggerService(w.db).delete(ctx, trigger.agent_id, trigger.id)
    )


SCHEDULE = TriggerCreate(prompt="Summarise the week", interval_seconds=3600, runs_as_creator=False)
AS_ME = TriggerCreate(prompt="Summarise the week", interval_seconds=3600, runs_as_creator=True)
# `runs_as_creator` left out: the schema defaults it to true.
UNSAID = TriggerCreate(prompt="Summarise the week", interval_seconds=3600)
REWORD = TriggerUpdate(prompt="Summarise the month")


def _body(data: TriggerCreate) -> dict[str, object]:
    return data.model_dump(mode="json", exclude_unset=True)


@case("M-RTN-001")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _create(w, "P-MEMBER", agent.id, SCHEDULE)


@case("M-RTN-002")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _create(w, "P-VIEWER", agent.id, SCHEDULE)


@case("M-RTN-003")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _create(w, "P-MEMBER", agent.id, SCHEDULE)


@case("M-RTN-004")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.USE)
    return await _create(w, "P-VIEWER", agent.id, SCHEDULE)


@case("M-RTN-005")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _create(w, "P-MEMBER", agent.id, AS_ME)


@case("M-RTN-006")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-KEY-FULL", "POST", f"/agents/{agent.id}/triggers", json=_body(AS_ME))
    )


@case("M-RTN-007")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-KEY-FULL", "POST", f"/agents/{agent.id}/triggers", json=_body(SCHEDULE))
    )


@case("M-RTN-008")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call(
            "P-KEY-READONLY", "POST", f"/agents/{agent.id}/triggers", json=_body(SCHEDULE)
        )
    )


@case("M-RTN-009")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _create(w, "P-OTHER-ORG-OWNER", agent.id, SCHEDULE)


@case("M-RTN-010")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-NON-MEMBER", "POST", f"/agents/{agent.id}/triggers", json=_body(SCHEDULE))
    )


@case("M-RTN-011")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call(
            "P-APP-ADMIN-NON-MEMBER", "POST", f"/agents/{agent.id}/triggers", json=_body(SCHEDULE)
        )
    )


@case("M-RTN-012")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call(
            "P-DEACTIVATED", "POST", f"/agents/{agent.id}/triggers", json=_body(SCHEDULE)
        )
    )


@case("M-RTN-013")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    return await _create(w, "P-APP-ADMIN-MEMBER", agent.id, SCHEDULE)


@case("M-RTN-014")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _update(w, "P-MEMBER", trigger, REWORD)


@case("M-RTN-015")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-OPERATOR", agent)
    return await _update(w, "P-MEMBER", trigger, REWORD)


@case("M-RTN-016")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent, runs_as_creator=True)
    answer = await _update(w, "P-ADMIN", trigger, REWORD)
    # Rewording a routine that acts as its creator ends its acting as them.
    assert trigger.runs_as_creator is False
    return answer


@case("M-RTN-017")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _update(w, "P-ADMIN", trigger, TriggerUpdate(runs_as_creator=True))


@case("M-RTN-018")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _update(w, "P-ADMIN", trigger, TriggerUpdate(action_mode="agent"))


@case("M-RTN-019")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _update(w, "P-BUILDER", trigger, REWORD)


@case("M-RTN-020")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-MEMBER", GrantLevel.USE)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _update(w, "P-APP-ADMIN-MEMBER", trigger, REWORD)


@case("M-RTN-021")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await outcome(
        lambda: w.call(
            "P-KEY-READONLY",
            "PATCH",
            f"/agents/{agent.id}/triggers/{trigger.id}",
            json={"prompt": "Summarise the month"},
        )
    )


@case("M-RTN-022")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-MEMBER", GrantLevel.USE)
    trigger = await _routine(w, "P-MEMBER", agent)
    await resource_grant_repo.revoke(
        w.db,
        organization_id=w.org_a.id,
        subject_user_id=w.users["P-MEMBER"].id,
        resource_type=AGENT,
        resource_id=agent.id,
    )
    return await _update(w, "P-MEMBER", trigger, REWORD)


@case("M-RTN-023")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _delete(w, "P-MEMBER", trigger)


@case("M-RTN-024")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _delete(w, "P-OPERATOR", trigger)


@case("M-RTN-025")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _delete(w, "P-OWNER", trigger)


@case("M-RTN-026")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _delete(w, "P-OTHER-ORG-OWNER", trigger)


@case("M-RTN-027")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-BUILDER", agent)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: AgentTriggerService(w.db).run_now(ctx, agent.id, trigger.id))


@case("M-RTN-028")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    answer, reached = await _fire(w, "P-ROUTINE-CREATOR", _queued(trigger))
    if reached is not None:
        ctx = reached.ctx
        # The creator's current role, as a stand-in that reaches no personal store.
        assert ctx.user_id == w.users["P-MEMBER"].id
        assert (ctx.role, ctx.is_app_admin) == (OrgRoleName.MEMBER, False)
        assert (ctx.subject_is_publisher_fallback, ctx.fired_as_creator) == (True, None)
        assert ctx.routine_id == trigger.id
    return answer


@case("M-RTN-029")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent, runs_as_creator=True)
    answer, reached = await _fire(w, "P-ROUTINE-CREATOR", _queued(trigger))
    if reached is not None:
        ctx = reached.ctx
        assert ctx.user_id == w.users["P-MEMBER"].id
        assert (ctx.subject_is_publisher_fallback, ctx.fired_as_creator) == (False, "schedule")
        assert reached.options["acts_for_sender"] is True
    return answer


@case("M-RTN-030")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent, runs_as_creator=True, event=True)
    payload = _queued(trigger).model_copy(update={"event_context": "Issue #7 was opened"})
    answer, reached = await _fire(w, "P-ROUTINE-CREATOR", payload)
    if reached is not None:
        assert reached.ctx.fired_as_creator == "event"
        assert reached.options["public_origin"] is True
    return answer


@case("M-RTN-031")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent, runs_as_creator=True, event=True)
    payload = _queued(trigger).model_copy(update={"event_context": "Issue #7 was opened"})
    answer, reached = await _fire(w, "P-ROUTINE-CREATOR", payload)
    assert answer == "allowed" and reached is not None
    return await _write_memory(reached)


@case("M-RTN-032")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent, runs_as_creator=True)
    return await _write_memory(await _fired_run(w, "P-ROUTINE-CREATOR", trigger))


@case("M-RTN-033")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    return await _write_memory(await _fired_run(w, "P-ROUTINE-CREATOR", trigger))


@case("M-RTN-034")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-MEMBER", GrantLevel.USE)
    trigger = await _routine(w, "P-MEMBER", agent)
    payload = _queued(trigger)
    await resource_grant_repo.revoke(
        w.db,
        organization_id=w.org_a.id,
        subject_user_id=w.users["P-MEMBER"].id,
        resource_type=AGENT,
        resource_id=agent.id,
    )
    answer, _ = await _fire(w, "P-ROUTINE-CREATOR", payload)
    return answer


@case("M-RTN-035")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    payload = _queued(trigger)
    w.users["P-MEMBER"].is_active = False
    await w.db.flush()
    answer, _ = await _fire(w, "P-ROUTINE-CREATOR", payload)
    return answer


@case("M-RTN-036")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    trigger = await _routine(w, "P-APP-ADMIN-MEMBER", agent)
    answer, _ = await _fire(w, "P-ROUTINE-CREATOR", _queued(trigger))
    return answer


@case("M-RTN-037")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-BUILDER", agent)
    payload = _queued(trigger)
    await MemberService(w.db).change_role(
        w.org_a.id, w.users["P-BUILDER"].id, OrgRoleName.VIEWER.value, w.users["P-OWNER"].id
    )
    answer, _ = await _fire(w, "P-DEMOTED-MIDRUN", payload)
    return answer


@case("M-RTN-038")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-BUILDER", agent)
    authority = await _captured(w, await _fired_run(w, "P-DEMOTED-MIDRUN", trigger))
    # Demoted to a role that still runs the agent: the role changed all the same.
    await MemberService(w.db).change_role(
        w.org_a.id, w.users["P-BUILDER"].id, OrgRoleName.MEMBER.value, w.users["P-OWNER"].id
    )
    return await outcome(lambda: authority.check_in(w.db, agent.id))


@case("M-RTN-039")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    payload = _queued(trigger)
    await MemberService(w.db).remove(w.org_a.id, w.users["P-MEMBER"].id, w.users["P-OWNER"].id)
    answer, _ = await _fire(w, "P-REMOVED-MIDRUN", payload)
    return answer


@case("M-RTN-040")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    authority = await _captured(w, await _fired_run(w, "P-REMOVED-MIDRUN", trigger))
    await MemberService(w.db).remove(w.org_a.id, w.users["P-MEMBER"].id, w.users["P-OWNER"].id)
    return await outcome(lambda: authority.check_in(w.db, agent.id))


@case("M-RTN-041")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-KEY-FULL", "POST", f"/agents/{agent.id}/triggers", json=_body(UNSAID))
    )


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_routines_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in routines.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
