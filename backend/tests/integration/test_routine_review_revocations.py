"""A running routine cannot keep authority after its reviewed work or trust changes."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.routine_sources import RoutineSourcesRequired, RoutineTrustRefused
from tests.integration.test_routine_access import (
    World,
    allow_trust,
    call,
    capture,
    sandbox,
    save,
)
from tests.integration.test_routine_access import (
    world as world,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_a_running_trusting_routine_stops_when_the_organization_withdraws_trust(
    db: AsyncSession, world: World
) -> None:
    await allow_trust(db, world)
    await save(db, world, mode="trust_agent")
    authority = await capture(db, world)
    assert not (await authority.action_policy(world.agent.id, world.spec, call("execute"))).required

    await allow_trust(db, world, False)

    with pytest.raises(RoutineTrustRefused):
        await authority.action_policy(world.agent.id, world.spec, call("execute"))


@pytest.mark.parametrize("trusting", [False, True])
async def test_a_running_routine_cannot_use_its_review_for_a_changed_prompt(
    db: AsyncSession, world: World, trusting: bool
) -> None:
    if trusting:
        await allow_trust(db, world)
        await save(db, world, mode="trust_agent")
    else:
        await save(db, world, sandbox("execute", "allow"))
    authority = await capture(db, world)
    await authority.action_policy(world.agent.id, world.spec, call("execute"))

    world.trigger.prompt = "Different work that nobody reviewed"
    await db.flush()

    with pytest.raises(RoutineSourcesRequired):
        await authority.action_policy(world.agent.id, world.spec, call("execute"))


async def test_migrated_parked_authority_cannot_restore_a_newer_tool_restriction(
    db: AsyncSession, world: World
) -> None:
    from app.services.routine_sources import read_policy
    from tests.test_routine_access_migration import MIGRATION

    legacy = read_policy(world.trigger.approved_sources).model_dump(
        mode="json", exclude={"tools", "delegates", "grandfathered", "intent_hash", "platform"}
    )
    legacy["mode"] = "restricted"
    parked = MIGRATION._review(legacy, "agent", [], [])
    current = MIGRATION._review(legacy, "agent", [], [sandbox("execute", "off")])
    assert parked["id"] == current["id"]
    world.trigger.approved_sources = parked
    await db.flush()
    authority = await capture(db, world)
    assert not (await authority.action_policy(world.agent.id, world.spec, call("execute"))).required

    # Upgrade converts the stored trigger and its older parked snapshot independently.
    world.trigger.approved_sources = current
    await db.flush()

    with pytest.raises(RoutineSourcesRequired):
        await authority.action_policy(world.agent.id, world.spec, call("execute"))


@pytest.mark.parametrize("delegates,root_setting", [("ask", "allow"), ("allow", "off")])
async def test_inline_factory_uses_delegate_policy_even_when_it_shares_the_root_agent_id(
    db: AsyncSession, world: World, delegates: str, root_setting: str
) -> None:
    from app.agents.capabilities.approval import ApprovalGate
    from app.agents.factory import build_agent
    from app.agents.spec import AgentSpec, CapabilityBindingSpec
    from tests.integration.test_routine_access import delegating
    from tests.test_agent_spec_and_factory import _model_spec

    await delegating(db, world)
    await save(db, world, sandbox("execute", root_setting), delegates=delegates)
    authority = await capture(db, world)
    inline = AgentSpec(name="Inline helper", capabilities=[CapabilityBindingSpec(id="sandbox")])
    built = build_agent(
        inline,
        _model_spec(),
        organization_id=world.ctx.organization_id,
        agent_id=world.agent.id,
        resources={"routine_behavior_namespace": "root:inline:Inline helper"},
        routine_action_check=authority.action_policy,
    )
    attached: list[object] = []
    built.agent.root_capability.apply(attached.append)
    gate = next(one for one in attached if isinstance(one, ApprovalGate))
    assert gate.routine_policy is not None

    decision = await gate.routine_policy(call("execute"))

    assert decision.required
    assert decision.consented_by == (world.ctx.user_id if delegates == "allow" else None)


@pytest.mark.parametrize("enabled", [False, True])
async def test_inline_only_delegates_are_offered_and_keep_their_reviewed_policy(
    db: AsyncSession, world: World, enabled: bool
) -> None:
    from app.agents.spec import CapabilityBindingSpec, SpecialistSpec
    from app.services.routine_access import RoutineAccessService
    from tests.integration.test_routine_access import access, publish

    inline = SpecialistSpec(
        name="Helper",
        description="Run reviewed sandbox work",
        instructions="Use only the reviewed sandbox tool",
        capabilities=[CapabilityBindingSpec(id="sandbox")],
    )
    await publish(
        db,
        world,
        world.spec.model_copy(
            update={
                "capabilities": [
                    *world.spec.capabilities,
                    CapabilityBindingSpec(
                        id="subagents",
                        enabled=enabled,
                        config={"inline": [inline.model_dump(mode="json")]},
                    ),
                ]
            }
        ),
    )
    assert not world.spec.served_subagents
    world.trigger.approved_sources = (
        await RoutineAccessService(db).initial(world.ctx, world.trigger)
    ).model_dump(mode="json")
    await db.flush()

    assert (await access(db, world)).has_delegates is enabled
    saved = await save(db, world, delegates="allow")
    assert saved.delegates == ("allow" if enabled else "ask")
    if enabled:
        authority = await capture(db, world)
        specialist = inline.to_agent_spec(fallback_model_profile_id=world.spec.model_profile_id)
        decision = await authority.action_policy(
            world.agent.id, specialist, call("execute"), namespace="root:inline:Helper"
        )
        assert decision.required
        assert decision.consented_by == world.ctx.user_id


async def test_an_admission_refresh_cannot_overwrite_a_review_committed_after_its_read(
    db: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

    from app.agents.spec import CapabilityBindingSpec
    from app.core.permissions import AuthContext
    from app.db.models.agent_trigger import AgentTrigger
    from app.repositories import agent_trigger_repo
    from app.schemas.routine_access import RoutineAccessUpdate
    from app.services.routine_access import RoutineAccessService
    from app.services.routine_sources import Admission, RoutineSourceService, read_policy
    from tests.integration.test_routine_access import publish

    original = world.spec
    await publish(
        db,
        world,
        original.model_copy(
            update={"capabilities": [*original.capabilities, CapabilityBindingSpec(id="web_fetch")]}
        ),
    )
    world.trigger.approved_sources = (
        await RoutineAccessService(db).initial(world.ctx, world.trigger)
    ).model_dump(mode="json")
    await db.flush()
    # Removing a reviewed source is admitted and refreshes the current snapshot.
    await publish(db, world, original)
    await db.commit()
    assert isinstance(db.bind, AsyncEngine)
    sessions = async_sessionmaker(db.bind, expire_on_commit=False)
    computed, resume = asyncio.Event(), asyncio.Event()
    current = RoutineSourceService.current
    async with sessions() as reader, sessions() as writer:
        trigger = await agent_trigger_repo.get(
            reader, world.trigger.id, organization_id=world.ctx.organization_id
        )
        assert trigger is not None
        previous_id = read_policy(trigger.approved_sources).id

        async def paused_current(
            service: RoutineSourceService,
            ctx: AuthContext,
            target: AgentTrigger,
            *,
            expected_id: UUID | None,
        ) -> Admission:
            admission = await current(service, ctx, target, expected_id=expected_id)
            if service.db is reader:
                computed.set()
                assert admission.refreshed
                await resume.wait()
            return admission

        monkeypatch.setattr(RoutineSourceService, "current", paused_current)

        async def refresh() -> bool:
            try:
                await RoutineSourceService(reader).require_current(
                    world.ctx, trigger, expected_id=previous_id
                )
                await reader.commit()
                return False
            except RoutineSourcesRequired:
                await reader.rollback()
                return True

        pending = asyncio.create_task(refresh())
        try:
            await asyncio.wait_for(computed.wait(), timeout=10)
            if pending.done():
                await pending
            target = await agent_trigger_repo.get(
                writer, world.trigger.id, organization_id=world.ctx.organization_id
            )
            assert target is not None
            service = RoutineAccessService(writer)
            review = await service.review(world.ctx, target)
            saved = await service.replace(
                world.ctx,
                target,
                RoutineAccessUpdate.model_validate(
                    {"review_token": review.review_token, "tools": [sandbox("execute", "off")]}
                ),
            )
            expected_id = read_policy(target.approved_sources).id
            assert saved.current
            await writer.commit()
        finally:
            resume.set()
            blocked = await asyncio.wait_for(pending, timeout=10)
    await db.refresh(world.trigger)
    assert read_policy(world.trigger.approved_sources).id == expected_id
    assert blocked


async def test_two_fires_refreshing_the_same_review_are_both_admitted(
    db: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event burst, or Run now beside a schedule: the loser re-admits, not refused."""
    import asyncio
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

    from app.agents.spec import CapabilityBindingSpec
    from app.core.permissions import AuthContext
    from app.db.models.agent_trigger import AgentTrigger
    from app.repositories import agent_trigger_repo
    from app.services.routine_access import RoutineAccessService
    from app.services.routine_sources import Admission, RoutineSourceService, read_policy
    from tests.integration.test_routine_access import publish

    original = world.spec
    await publish(
        db,
        world,
        original.model_copy(
            update={"capabilities": [*original.capabilities, CapabilityBindingSpec(id="web_fetch")]}
        ),
    )
    world.trigger.approved_sources = (
        await RoutineAccessService(db).initial(world.ctx, world.trigger)
    ).model_dump(mode="json")
    await db.flush()
    # Removing a reviewed source is admitted and refreshes the current snapshot.
    await publish(db, world, original)
    await db.commit()
    reviewed_id = read_policy(world.trigger.approved_sources).id
    assert isinstance(db.bind, AsyncEngine)
    sessions = async_sessionmaker(db.bind, expire_on_commit=False)
    computed, resume = asyncio.Event(), asyncio.Event()
    current = RoutineSourceService.current
    async with sessions() as slow, sessions() as fast:

        async def paused_current(
            service: RoutineSourceService,
            ctx: AuthContext,
            target: AgentTrigger,
            *,
            expected_id: UUID | None,
        ) -> Admission:
            admission = await current(service, ctx, target, expected_id=expected_id)
            if service.db is slow and not computed.is_set():
                computed.set()
                assert admission.refreshed
                await resume.wait()
            return admission

        monkeypatch.setattr(RoutineSourceService, "current", paused_current)

        async def fire(session: AsyncSession) -> UUID:
            trigger = await agent_trigger_repo.get(
                session, world.trigger.id, organization_id=world.ctx.organization_id
            )
            assert trigger is not None
            admitted = await RoutineSourceService(session).require_current(
                world.ctx, trigger, expected_id=reviewed_id
            )
            await session.commit()
            return admitted.id

        first = asyncio.create_task(fire(slow))
        try:
            await asyncio.wait_for(computed.wait(), timeout=10)
            assert await fire(fast) == reviewed_id
        finally:
            resume.set()
        assert await asyncio.wait_for(first, timeout=10) == reviewed_id
    await db.refresh(world.trigger)
    assert read_policy(world.trigger.approved_sources).id == reviewed_id
