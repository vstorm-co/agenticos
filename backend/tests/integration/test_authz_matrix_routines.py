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

import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import ExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import RunContext, ToolDefinition
from pydantic_ai.usage import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.audience import derive_audience
from app.agents.capabilities import load_builtins
from app.agents.capabilities.memory_files._toolset import _NO_STORE, _READ_ONLY, MemoryToolset
from app.agents.deps import AgentDeps
from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.organization import OrganizationMember
from app.db.models.outcome import Outcome as OutcomeRow
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.suggestion import Suggestion, SuggestionKind
from app.db.models.user import User
from app.repositories import agent_run_repo, agent_trigger_repo, resource_grant_repo
from app.schemas.agent_trigger import TriggerCreate, TriggerUpdate
from app.schemas.api_key import ApiKeyCreate
from app.schemas.event_source import EventSourceCreate
from app.schemas.routine_access import RoutineAccessUpdate
from app.schemas.routine_notifications import RoutineFinding
from app.schemas.routine_tool_keys import RoutineCapabilityToolKey, RoutineCapabilityToolSetting
from app.schemas.table_view import TableViewCreate, TableViewUpdate
from app.schemas.virtual_table import TableCreate
from app.services import memory as memory_store
from app.services import routine_authority as routine_authority_module
from app.services.agent_runner import AgentRunnerService
from app.services.agent_trigger import AgentTriggerService
from app.services.api_key import ApiKeyService
from app.services.event_sources import EventSourceService
from app.services.routine_access import RoutineAccessService
from app.services.routine_authority import RoutineAuthority
from app.services.routine_delivery import RoutineFindingService
from app.services.routine_sources import (
    RoutineSourceService,
    RoutineSourcesRequired,
    read_policy,
)
from app.services.virtual_tables import TableViewService, VirtualTableService
from app.worker.jobs import FireTrigger
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AGENT = "agent"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG

MATRIX = authz_matrix.load("routines")
SETUPS, case = authz_matrix.registry()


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
    ctx = await w.setup_ctx(creator)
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


@dataclass
class _Trace:
    """Where a fire went, read off the two steps that can each end it in a blocked attempt.

    A blocked attempt (`source_review_required`) is written by the queue-time check
    (the routine's current source review is no longer the one that was queued) and
    by the fire's own re-read of that review as the creator (`require_current`).
    The attempt looks the same; this tells them apart.
    """

    creator_context_built: bool = False
    review_checked: bool = False
    review_refusal: str | None = None


@contextmanager
def _traced(trace: _Trace) -> Generator[None]:
    real_review = RoutineSourceService.require_current
    real_context = AgentTriggerService._creator_context

    async def require_current(
        self: RoutineSourceService, ctx: AuthContext, trigger: AgentTrigger, **kwargs: Any
    ) -> Any:
        trace.review_checked = True
        try:
            return await real_review(self, ctx, trigger, **kwargs)
        except (AuthorizationError, NotFoundError, BadRequestError) as refusal:
            trace.review_refusal = type(refusal).__name__
            raise

    async def creator_context(
        self: AgentTriggerService, trigger: AgentTrigger
    ) -> AuthContext | None:
        ctx = await real_context(self, trigger)
        trace.creator_context_built = ctx is not None
        return ctx

    with ExitStack() as stack:
        stack.enter_context(patch.object(RoutineSourceService, "require_current", require_current))
        stack.enter_context(patch.object(AgentTriggerService, "_creator_context", creator_context))
        yield


def _refused_at_the_creators_review(trace: _Trace) -> None:
    """The fire built the creator's context and was refused by re-reading the review as them."""
    assert trace.creator_context_built and trace.review_checked
    # The agent lookup with agents:run inside the review refuses with NotFoundError; any
    # other refusal (a stale policy, an unavailable source) would be another rule's.
    assert trace.review_refusal == "NotFoundError", (
        f"the creator's source review answered {trace.review_refusal}, not the agent lookup's 404"
    )


def _refused_at_queue_time(trace: _Trace) -> None:
    """The queued review no longer matched the routine's: no creator context was ever built."""
    assert not trace.creator_context_built and not trace.review_checked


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
    w: World, principal: str, payload: FireTrigger, trace: _Trace | None = None
) -> tuple[Outcome, _RunReached | None]:
    """The worker's fire of `payload`, as `principal`, stopped where the run would begin.

    `trace`, when given, is filled with where the fire went (see `_Trace`).
    """
    w.acted_as.add(principal)
    try:
        with _stopped_at_run(), _traced(trace if trace is not None else _Trace()):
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


WRITE = RoutineCapabilityToolKey(capability_id="sandbox", tool_id="execute")


async def _consent_routine(
    w: World, creator: str
) -> tuple[AuthContext, Agent, AgentTrigger, AgentSpec]:
    """A routine of `creator`'s on an agent whose spec has a tool that asks first (sandbox execute).

    The organization lets standing consent be given. `creator`'s context is a setup one;
    the case acts as them with `w.acted_as`.
    """
    load_builtins()
    w.org_a.chat_may_waive_approvals = True
    agent = await w.agent("P-OWNER", ORG)
    version = await w.db.get(AgentVersion, agent.current_version_id)
    assert version is not None
    spec = AgentSpec.model_validate({**version.spec, "capabilities": [{"id": "sandbox"}]})
    version.spec = spec.model_dump(mode="json")
    await w.db.flush()
    trigger = await _routine(w, creator, agent)
    return await w.setup_ctx(creator), agent, trigger, spec


async def _give_consent(
    w: World, ctx: AuthContext, trigger: AgentTrigger, *, check_review: bool = False
) -> Outcome:
    """The owner of `trigger` lets the sandbox's execute run without asking, as the console does."""
    service = RoutineAccessService(w.db)
    review = await service.review(ctx, trigger)
    if check_review:
        assert review.can_allow and review.allow_blocked_reason is None
    data = RoutineAccessUpdate(
        review_token=review.review_token,
        tools=[RoutineCapabilityToolSetting(**WRITE.model_dump(), setting="allow")],
    )
    return await _refused_with(
        lambda: service.replace(ctx, trigger, data), "approvals:decide' and the organization"
    )


async def _consent_at_fire(
    w: World, principal: str, agent: Agent, trigger: AgentTrigger, spec: AgentSpec
) -> Outcome:
    """What the run's approval check does with the allow given: waived, or still asks.

    The fire is stopped where the run would begin; the authority the run captures from its
    context answers `action_policy`, on the test's own session. `filtered_out` is the consent
    being left out of the decision: the call asks for approval as if none had been given.
    """
    reached = await _fired_run(w, principal, trigger)
    # The run captures with the version it runs, which a consent is bound to.
    authority = await RoutineAuthority.capture(
        w.db,
        reached.ctx,
        agent_id=agent.id,
        version_id=agent.current_version_id,
        run=None,
    )
    assert authority is not None and authority.tool_settings.get(WRITE) == "allow", (
        "the routine's allow was not captured for the run"
    )

    @asynccontextmanager
    async def same_session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    tool = ToolDefinition(name="execute", capability_id="sandbox")
    with patch.object(routine_authority_module, "get_db_context", same_session):
        decision = await authority.action_policy(agent.id, spec, tool)
    assert decision.required
    waived = decision.consented_by == w.users[principal].id

    async def answer() -> object:
        return "waived" if waived else FILTERED_OUT

    return await outcome(answer)


async def _app_admin_builder(w: World) -> None:
    """P-APP-ADMIN-BUILDER: a Builder in org A (runs agents, holds no approvals:decide) who is a deployment app admin."""
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
        is_app_admin=True,
    )
    w.db.add(user)
    await w.db.flush()
    w.db.add(
        OrganizationMember(
            organization_id=w.org_a.id, user_id=user.id, role=OrgRoleName.BUILDER.value
        )
    )
    await w.db.flush()
    w.users["P-APP-ADMIN-BUILDER"] = user


async def _review_as_key(w: World, principal: str) -> Outcome:
    """The routine's access review, read with P-MEMBER's own key as a request would carry it.

    The key is P-KEY-CONSENT (issued with personal:consent) or P-KEY-FULL (the full_access
    preset, without it); its context is what `ApiKeyService.authenticate` makes of it. The
    review route is console-only (the route gate refuses every key), so the service is asked
    directly: the owner check inside it is what differs between the two keys.
    """
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    if principal == "P-KEY-CONSENT":
        issuer = await w.setup_ctx("P-MEMBER")
        created = await ApiKeyService(w.db).create(
            issuer,
            ApiKeyCreate(
                name="P-KEY-CONSENT",
                scopes=[Perm.PERSONAL_CONSENT, Perm.AGENTS_VIEW, Perm.AGENTS_RUN],
            ),
        )
        key = created.key
    else:
        key = w.keys[principal]
    caller = await ApiKeyService(w.db).authenticate(key)
    w.acted_as.add(principal)
    return await _refused_with(
        lambda: AgentTriggerService(w.db).access(caller.context, agent.id, trigger.id),
        "owner can review its access",
    )


async def _refused_with(call: Callable[[], Awaitable[object]], text: str) -> Outcome:
    """`call`'s outcome; an authorization refusal has to carry `text`, so it is this rule's."""

    async def named() -> object:
        try:
            return await call()
        except AuthorizationError as refusal:
            assert text in refusal.message, f"refused for another reason: {refusal.message}"
            raise

    return await outcome(named)


async def _finding_for(
    w: World, principal: str, creator: str, *, departed: bool = False, org_agent: bool = True
) -> Outcome:
    """A routine finding published for `creator`'s routine, as the worker's delivery does.

    `RoutineFindingService.publish` is the public method that writes the Inbox case and
    decides on the task projection; `publish_for_run` only adds the live-credential
    checks in front of it. The projection is read back from the finding. The Inbox case
    and its chat are the control row: they exist whether or not a task was projected.
    """
    agent = await w.agent("P-OWNER", ORG if org_agent else PRIVATE)
    trigger = await _routine(w, creator, agent)
    person = w.users[creator]
    run = await agent_run_repo.create_run(
        w.db,
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=person.id,
        conversation_id=None,
        surface="schedule",
        model_label="test",
        started_at=datetime.now(UTC),
        trigger_id=trigger.id,
        routine_origin_id=trigger.id,
        routine_kind="trigger",
    )
    if departed:
        await w.remove(creator)
    w.acted_as.add(principal)
    chat_id = await RoutineFindingService(w.db).publish(
        run=run,
        user_id=person.id,
        origin_id=trigger.id,
        origin_kind="trigger",
        item=RoutineFinding(key="mail:1", revision="v1", title="Review draft", content="A draft"),
        notify=False,
    )
    assert chat_id is not None
    case = await w.db.scalar(select(OutcomeRow).where(OutcomeRow.source_conversation_id == chat_id))
    assert case is not None, "the Inbox case is written whether or not a task is projected"
    finding = await w.db.scalar(
        select(Suggestion).where(
            Suggestion.user_id == person.id, Suggestion.kind == SuggestionKind.FINDING.value
        )
    )
    assert finding is not None and finding.payload is not None

    async def projected() -> object:
        return "task" if "task_id" in finding.payload else FILTERED_OUT

    return await outcome(projected)


async def _table_with_views(w: World) -> tuple[UUID, UUID, UUID]:
    """An org-visible table of P-MEMBER's, with a private view and a shared view of theirs."""
    owner = await w.setup_ctx("P-MEMBER")
    table = await VirtualTableService(w.db).create_table(
        owner, TableCreate(name=f"Orders {len(w.keys)}", visibility="org")
    )
    views = TableViewService(w.db)
    private = await views.create_view(
        owner, table.id, TableViewCreate(name="Mine", kind="table", visibility="private")
    )
    shared = await views.create_view(
        owner, table.id, TableViewCreate(name="Everyone", kind="table", visibility="shared")
    )
    return table.id, private.id, shared.id


async def _get_view(w: World, principal: str, table_id: UUID, view_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: TableViewService(w.db).get_view(ctx, table_id, view_id))


async def _delete_view(w: World, principal: str, table_id: UUID, view_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: TableViewService(w.db).delete_view(ctx, table_id, view_id))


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
    ctx = await w.ctx("P-ADMIN")
    # `_human` refuses before the token is read, so any well-formed one will do.
    data = RoutineAccessUpdate(review_token="0" * 64, mode="trust_agent")
    return await _refused_with(
        lambda: AgentTriggerService(w.db).set_access(ctx, agent.id, trigger.id, data),
        "owner can review its access",
    )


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
    trace = _Trace()
    answer, _ = await _fire(w, "P-ROUTINE-CREATOR", payload, trace)
    # The queued review is still the routine's: the fire's own re-read as the creator refused it.
    _refused_at_the_creators_review(trace)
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
    trace = _Trace()
    answer, _ = await _fire(w, "P-ROUTINE-CREATOR", _queued(trigger), trace)
    _refused_at_the_creators_review(trace)
    return answer


@case("M-RTN-037")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-BUILDER", agent)
    payload = _queued(trigger)
    await w.set_role("P-BUILDER", OrgRoleName.VIEWER)
    trace = _Trace()
    answer, _ = await _fire(w, "P-DEMOTED-MIDRUN", payload, trace)
    _refused_at_the_creators_review(trace)
    return answer


@case("M-RTN-038")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-BUILDER", agent)
    authority = await _captured(w, await _fired_run(w, "P-DEMOTED-MIDRUN", trigger))
    # Demoted to a role that still runs the agent: the role changed all the same.
    await w.set_role("P-BUILDER", OrgRoleName.MEMBER)
    return await outcome(lambda: authority.check_in(w.db, agent.id))


@case("M-RTN-039")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    payload = _queued(trigger)
    await w.remove("P-MEMBER")
    trace = _Trace()
    answer, _ = await _fire(w, "P-REMOVED-MIDRUN", payload, trace)
    # Not an authorization decision about the creator: removal cleared the source review, so
    # the queued review no longer matched the routine's and the fire stopped before any context.
    _refused_at_queue_time(trace)
    return answer


@case("M-RTN-040")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    authority = await _captured(w, await _fired_run(w, "P-REMOVED-MIDRUN", trigger))
    await w.remove("P-MEMBER")
    return await outcome(lambda: authority.check_in(w.db, agent.id))


@case("M-RTN-041")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await outcome(
        lambda: w.call("P-KEY-FULL", "POST", f"/agents/{agent.id}/triggers", json=_body(UNSAID))
    )


@case("M-RTN-042")
async def _(w: World) -> Outcome:
    return await _finding_for(w, "P-MEMBER", "P-MEMBER")


@case("M-RTN-043")
async def _(w: World) -> Outcome:
    return await _finding_for(w, "P-OPERATOR", "P-OPERATOR")


@case("M-RTN-044")
async def _(w: World) -> Outcome:
    return await _finding_for(w, "P-APP-ADMIN-MEMBER", "P-APP-ADMIN-MEMBER")


@case("M-RTN-045")
async def _(w: World) -> Outcome:
    return await _finding_for(w, "P-REMOVED-MIDRUN", "P-MEMBER", departed=True)


@case("M-RTN-046")
async def _(w: World) -> Outcome:
    table_id, _, shared_id = await _table_with_views(w)
    return await _delete_view(w, "P-MEMBER", table_id, shared_id)


@case("M-RTN-047")
async def _(w: World) -> Outcome:
    table_id, _, shared_id = await _table_with_views(w)
    return await _delete_view(w, "P-BUILDER", table_id, shared_id)


@case("M-RTN-048")
async def _(w: World) -> Outcome:
    table_id, _, shared_id = await _table_with_views(w)
    return await _delete_view(w, "P-ADMIN", table_id, shared_id)


@case("M-RTN-049")
async def _(w: World) -> Outcome:
    table_id, _, shared_id = await _table_with_views(w)
    return await _delete_view(w, "P-APP-ADMIN-MEMBER", table_id, shared_id)


@case("M-RTN-050")
async def _(w: World) -> Outcome:
    table_id, private_id, _ = await _table_with_views(w)
    return await _get_view(w, "P-MEMBER", table_id, private_id)


@case("M-RTN-051")
async def _(w: World) -> Outcome:
    table_id, private_id, _ = await _table_with_views(w)
    return await _get_view(w, "P-ADMIN", table_id, private_id)


@case("M-RTN-052")
async def _(w: World) -> Outcome:
    table_id, private_id, _ = await _table_with_views(w)
    return await _get_view(w, "P-APP-ADMIN-MEMBER", table_id, private_id)


@case("M-RTN-053")
async def _(w: World) -> Outcome:
    table_id, _, shared_id = await _table_with_views(w)
    return await _get_view(w, "P-VIEWER", table_id, shared_id)


@case("M-RTN-054")
async def _(w: World) -> Outcome:
    table_id, private_id, _ = await _table_with_views(w)
    return await _delete_view(w, "P-ADMIN", table_id, private_id)


@case("M-RTN-055")
async def _(w: World) -> Outcome:
    table_id, private_id, _ = await _table_with_views(w)
    ctx = await w.ctx("P-ADMIN")
    return await outcome(
        lambda: TableViewService(w.db).update_view(
            ctx, table_id, private_id, TableViewUpdate(name="Renamed")
        )
    )


@case("M-RTN-056")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    authority = await _captured(w, await _fired_run(w, "P-ROUTINE-CREATOR", trigger))
    # Deactivated, not removed: the routine stays active, so the routine re-read passes.
    w.users["P-MEMBER"].is_active = False
    await w.db.flush()
    reached: list[str] = []
    real_actor = RoutineAuthority._actor_in

    async def actor_in(self: RoutineAuthority, db: Any, agent_id: UUID) -> None:
        try:
            await real_actor(self, db, agent_id)
        except AuthorizationError:
            reached.append("actor_in")
            raise

    with patch.object(RoutineAuthority, "_actor_in", actor_in):
        answer = await outcome(lambda: authority.check_in(w.db, agent.id))
    assert reached == ["actor_in"], "the refusal did not come from the actor re-check"
    return answer


@case("M-RTN-057")
async def _(w: World) -> Outcome:
    await _app_admin_builder(w)
    ctx, _, trigger, _ = await _consent_routine(w, "P-APP-ADMIN-BUILDER")
    w.acted_as.add("P-APP-ADMIN-BUILDER")
    return await _give_consent(w, ctx, trigger, check_review=True)


@case("M-RTN-058")
async def _(w: World) -> Outcome:
    await _app_admin_builder(w)
    ctx, agent, trigger, spec = await _consent_routine(w, "P-APP-ADMIN-BUILDER")
    assert await _give_consent(w, ctx, trigger) == "allowed"
    return await _consent_at_fire(w, "P-APP-ADMIN-BUILDER", agent, trigger, spec)


@case("M-RTN-059")
async def _(w: World) -> Outcome:
    ctx, _, trigger, _ = await _consent_routine(w, "P-BUILDER")
    w.acted_as.add("P-BUILDER")
    return await _give_consent(w, ctx, trigger)


@case("M-RTN-060")
async def _(w: World) -> Outcome:
    ctx, agent, trigger, spec = await _consent_routine(w, "P-OPERATOR")
    assert await _give_consent(w, ctx, trigger) == "allowed"
    return await _consent_at_fire(w, "P-OPERATOR", agent, trigger, spec)


@case("M-RTN-061")
async def _(w: World) -> Outcome:
    return await _review_as_key(w, "P-KEY-CONSENT")


@case("M-RTN-063")
async def _(w: World) -> Outcome:
    return await _review_as_key(w, "P-KEY-FULL")


async def _routine_authority(
    w: World, trigger: AgentTrigger
) -> tuple[_RunReached, RoutineAuthority]:
    """The fire's context and the authority its run captures, before anything is edited."""
    reached = await _fired_run(w, "P-ROUTINE-CREATOR", trigger)
    return reached, await _captured(w, reached)


async def _refused_for_review(call: Callable[[], Awaitable[object]]) -> Outcome:
    """`call`'s outcome; a refusal has to be the saved review's own (RoutineSourcesRequired)."""

    async def named() -> object:
        try:
            return await call()
        except RoutineSourcesRequired:
            raise
        except AuthorizationError as refusal:
            raise AssertionError(f"refused by another rule: {refusal.message}") from refusal

    return await outcome(named)


async def _check_in_after(w: World, edit: Callable[[AgentTrigger], None]) -> Outcome:
    """A routine's run re-checks its authority after the routine (or its review) was edited."""
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    _, authority = await _routine_authority(w, trigger)
    edit(trigger)
    await w.db.flush()
    return await _refused_for_review(lambda: authority.check_in(w.db, agent.id))


async def _admit_after(
    w: World, edit: Callable[[AgentTrigger], None], *, expected_id: UUID | None = None
) -> Outcome:
    """The fire's admission of the saved review after the routine (or its review) was edited."""
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    reached = await _fired_run(w, "P-ROUTINE-CREATOR", trigger)
    queued = read_policy(trigger.approved_sources).id
    edit(trigger)
    await w.db.flush()
    return await _refused_for_review(
        lambda: RoutineSourceService(w.db).require_current(
            reached.ctx, trigger, expected_id=expected_id or queued
        )
    )


def _rescope(trigger: AgentTrigger) -> None:
    trigger.delivery_mode = "manual"


def _reword(trigger: AgentTrigger) -> None:
    trigger.prompt = "Summarise the quarter and send it to the whole company"


def _reschedule(trigger: AgentTrigger) -> None:
    trigger.interval_seconds = 7200


def _reattribute(trigger: AgentTrigger, other: UUID) -> None:
    trigger.approved_sources = {**(trigger.approved_sources or {}), "consented_by": str(other)}


@case("M-RTN-064")
async def _(w: World) -> Outcome:
    return await _check_in_after(w, _rescope)


@case("M-RTN-065")
async def _(w: World) -> Outcome:
    return await _check_in_after(w, _reschedule)


@case("M-RTN-066")
async def _(w: World) -> Outcome:
    return await _check_in_after(w, _reword)


@case("M-RTN-067")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    # A review saved before intent was recorded: nothing to compare the work with.
    trigger.approved_sources = {**(trigger.approved_sources or {}), "intent_hash": None}
    await w.db.flush()
    _, authority = await _routine_authority(w, trigger)
    _reword(trigger)
    await w.db.flush()
    return await _refused_for_review(lambda: authority.check_in(w.db, agent.id))


@case("M-RTN-068")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    trigger = await _routine(w, "P-MEMBER", agent)
    _, authority = await _routine_authority(w, trigger)
    # A parked run keeps the review it was captured with; one that names another consenter.
    assert authority.source_policy is not None
    other = w.users["P-OWNER"].id
    parked = replace(
        authority,
        source_policy=authority.source_policy.model_copy(update={"consented_by": other}),
    )
    return await _refused_for_review(lambda: parked.check_in(w.db, agent.id))


@case("M-RTN-069")
async def _(w: World) -> Outcome:
    return await _admit_after(w, _rescope)


@case("M-RTN-070")
async def _(w: World) -> Outcome:
    return await _admit_after(w, _reword)


@case("M-RTN-071")
async def _(w: World) -> Outcome:
    other = w.users["P-OWNER"].id
    return await _admit_after(w, lambda trigger: _reattribute(trigger, other))


@case("M-RTN-072")
async def _(w: World) -> Outcome:
    return await _admit_after(w, _reschedule)


@case("M-RTN-073")
async def _(w: World) -> Outcome:
    return await _admit_after(w, _reschedule, expected_id=uuid.uuid4())


@case("M-RTN-074")
async def _(w: World) -> Outcome:
    load_builtins()
    w.org_a.chat_may_waive_approvals = True
    agent = await w.agent("P-ADMIN", ORG)
    version = await w.db.get(AgentVersion, agent.current_version_id)
    assert version is not None
    spec = AgentSpec.model_validate({**version.spec, "capabilities": [{"id": "sandbox"}]})
    version.spec = spec.model_dump(mode="json")
    await w.db.flush()
    ctx = await w.setup_ctx("P-ADMIN")
    sources = [
        (
            await EventSourceService(w.db).create(
                ctx, EventSourceCreate(name=f"Events {name}", visibility="org")
            )
        ).id
        for name in ("A", "B")
    ]
    trigger = await AgentTriggerService(w.db).create(
        ctx,
        agent.id,
        TriggerCreate(prompt="Triage what arrived", trigger_type="event", source_id=sources[0]),
    )
    assert await _give_consent(w, ctx, trigger) == "allowed"

    def allows() -> bool:
        tools = (trigger.approved_sources or {}).get("tools", [])
        return isinstance(tools, list) and any(
            isinstance(tool, dict) and tool.get("setting") == "allow" for tool in tools
        )

    w.acted_as.add("P-ADMIN")
    service = AgentTriggerService(w.db)
    # Choosing the source it already has changes nothing: the control.
    await service.update(ctx, agent.id, trigger.id, TriggerUpdate(source_id=sources[0]))
    assert trigger.is_active and allows(), "re-selecting the same source ended the consent"
    await service.update(ctx, agent.id, trigger.id, TriggerUpdate(source_id=sources[1]))

    async def answer() -> object:
        return FILTERED_OUT if not allows() and not trigger.is_active else "consent kept"

    return await outcome(answer)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_routines_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in routines.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
