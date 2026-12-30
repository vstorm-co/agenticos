"""What a watch's checks leave in the run history, and the agents watches keep in use."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.agent import STARTER_SLUG, Agent
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.organization import Organization
from app.db.models.outcome import Outcome
from app.db.models.watch import Watch
from app.repositories import agent_run_repo
from app.repositories.agent_run import RunFilters
from app.schemas.routine_notifications import RoutineFinding
from app.services.agent_runner import AgentRunnerService
from app.services.proactive._watch import WatchLook
from app.services.routine_delivery import RoutineFindingService
from app.services.stats import StatsService
from tests.integration.test_routine_incidents import World, make_watch
from tests.integration.test_routine_incidents import world as world

pytestmark = pytest.mark.anyio


async def _check(
    db: AsyncSession, world: World, watch: Watch, *, revision: str | None = None
) -> AgentRun:
    """One look through a source that holds `revision` of an item, or nothing to report."""
    ran: list[AgentRun] = []

    async def read(
        _runner: AgentRunnerService, ctx: AuthContext, agent_id: uuid.UUID, *_: object, **asked
    ) -> tuple[str, AgentRun]:
        run = await agent_run_repo.create_run(
            db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            agent_version_id=world.version.id,
            user_id=ctx.user_id,
            conversation_id=None,
            surface=asked["surface"].value,
            model_label="test",
            started_at=datetime.now(UTC),
            routine_kind=ctx.routine_kind or "",
            routine_origin_id=ctx.routine_id,
        )
        if revision is not None:
            await RoutineFindingService(db).publish(
                run=run,
                user_id=world.user.id,
                origin_id=watch.id,
                origin_kind="watch",
                item=RoutineFinding(
                    key="pull/7", revision=revision, title="Review", content="Waits for you"
                ),
            )
        run.status, run.ended_at = RunStatus.COMPLETED.value, datetime.now(UTC)
        await db.flush()
        asked["watch_receipt"].completed_calls = 1
        asked["watch_receipt"].check = AsyncMock()
        ran.append(run)
        return "Checked.", run

    with patch.object(AgentRunnerService, "execute", new=read):
        await WatchLook(db).look(watch.id)
    (run,) = ran
    return run


async def test_a_check_stays_listed_for_what_it_found_whatever_a_later_one_makes_of_it(
    db: AsyncSession, world: World
) -> None:
    """The finding moves to the check that updates it, and the one that made it did find it."""
    watch = await make_watch(db, world)
    found = await _check(db, world, watch, revision="1")
    updated = await _check(db, world, watch, revision="2")
    unchanged = await _check(db, world, watch, revision="2")
    empty = await _check(db, world, watch)

    listed = {
        shown: {
            run.id
            for run in (
                await agent_run_repo.list_runs(
                    db,
                    organization_id=world.org.id,
                    filters=RunFilters(include_background=shown),
                    limit=10,
                )
            )[0]
        }
        for shown in (True, False)
    }

    assert await db.scalar(select(Outcome.source_run_id)) == updated.id
    assert listed == {
        True: {run.id for run in (found, updated, unchanged, empty)},
        False: {found.id, updated.id},
    }


async def _agent(db: AsyncSession, org: Organization, world: World, slug: str) -> Agent:
    agent = Agent(organization_id=org.id, owner_user_id=world.user.id, name=slug, slug=slug)
    db.add(agent)
    await db.flush()
    return agent


async def test_agents_somebody_watches_with_and_the_starter_are_on_duty(
    db: AsyncSession, world: World
) -> None:
    elsewhere = Organization(
        name="Globex", slug=f"globex-{uuid.uuid4()}", created_by_user_id=world.user.id
    )
    db.add(elsewhere)
    await db.flush()
    starter, until_tomorrow, ended, paused, deleted, _unwatched = [
        await _agent(db, world.org, world, slug)
        for slug in (STARTER_SLUG, "until-tomorrow", "ended", "paused", "deleted", "unwatched")
    ]
    foreign = await _agent(db, elsewhere, world, STARTER_SLUG)
    watch, now = await make_watch(db, world), datetime.now(UTC)
    for agent, fields in (
        (world.agent, {}),
        (until_tomorrow, {"ends_at": now + timedelta(days=1)}),
        (ended, {"ends_at": now - timedelta(days=1)}),
        (paused, {"is_active": False}),
        (deleted, {"agent_id": None}),
        (foreign, {}),
    ):
        db.add(
            Watch(
                organization_id=agent.organization_id,
                user_id=world.user.id,
                connection_id=watch.connection_id,
                approved_sources=watch.approved_sources,
                title="Reviews",
                instructions="Look for reviews",
                interval_minutes=60,
                next_run_at=now,
                **{"agent_id": agent.id, **fields},
            )
        )
    await db.flush()

    everybody = await StatsService(db).usage(world.ctx)
    mine = await StatsService(db).usage(world.ctx, scope="own")
    world.org.proactive_watches_enabled = False
    await db.flush()
    switched_off = await StatsService(db).usage(world.ctx)

    assert everybody.agents_on_duty == sorted([world.agent.id, starter.id, until_tomorrow.id])
    assert mine.agents_on_duty is None
    assert switched_off.agents_on_duty == [starter.id]
