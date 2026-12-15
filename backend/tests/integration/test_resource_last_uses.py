"""The daily copy of each resource's last use, against a real database.

What a mock cannot show: that each statement finds the latest use of its kind and
who made it, that test, eval and Improve runs count for nothing, that a pass picks
up everything since the last successful one, that retention copies before it
deletes, and that a deleted person leaves no name behind.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelSession
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.knowledge_gap import KnowledgeSearch
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_last_use import TRACKING_STARTED, ResourceLastUse, UsageAggregation
from app.db.models.routine_delivery import RoutineDelivery
from app.db.models.skill import Skill
from app.db.models.suggestion import Suggestion
from app.db.models.user import User
from app.db.models.watch import Watch
from app.repositories import agent_run_repo, resource_last_use_repo, skill_usage_repo
from app.repositories import conversation as conversation_repo
from app.schemas.skill_usage import SkillUseRecord
from app.services.retention import RetentionService
from app.services.usage import AGGREGATION_MARGIN, UsageService

pytestmark = pytest.mark.anyio

NOW = datetime.now(UTC).replace(microsecond=0)


async def _tenant(db: AsyncSession) -> tuple[Organization, User, Agent]:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner"))
    agent = Agent(
        organization_id=org.id,
        name="Helper",
        created_by_user_id=user.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(agent_id=agent.id, organization_id=org.id, version=1, spec={})
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return org, user, agent


async def _run(
    db: AsyncSession,
    org: Organization,
    agent: Agent,
    user: User | None,
    *,
    at: datetime,
    surface: RunSurface = RunSurface.WEB,
    conversation_id: uuid.UUID | None = None,
    **fields: object,
) -> AgentRun:
    run = await agent_run_repo.create_run(
        db,
        organization_id=org.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=None if user is None else user.id,
        conversation_id=conversation_id,
        surface=surface.value,
        model_label="m",
        started_at=at,
    )
    run.status = RunStatus.COMPLETED.value
    for name, value in fields.items():
        setattr(run, name, value)
    await db.flush()
    return run


async def _row(db: AsyncSession, kind: str, resource_id: uuid.UUID) -> ResourceLastUse | None:
    return await db.scalar(
        select(ResourceLastUse).where(
            ResourceLastUse.resource_type == kind, ResourceLastUse.resource_id == resource_id
        )
    )


def _not_uses() -> list[dict[str, object]]:
    """The ways a run exercises an agent without anybody relying on it.

    Every isolated run - an eval, an Improve candidate, a system agent grading - is
    started with the eval surface.
    """
    return [
        {"is_test": True},
        {"surface": RunSurface.EVAL},
        {"surface": RunSurface.FOLLOW_UPS},
        {"surface": RunSurface.PROACTIVE},
    ]


class TestEachKindOfUse:
    async def test_an_agent_is_used_by_its_latest_real_run_and_who_started_it(
        self, db: AsyncSession
    ):
        org, user, agent = await _tenant(db)
        await _run(db, org, agent, user, at=NOW - timedelta(days=3))
        await _run(db, org, agent, user, at=NOW - timedelta(days=1))
        for fields in _not_uses():
            await _run(db, org, agent, user, at=NOW - timedelta(hours=1), **fields)  # type: ignore[arg-type]

        await UsageService(db).aggregate(now=NOW)

        row = await _row(db, "agent", agent.id)
        assert row is not None
        assert row.last_used_at == NOW - timedelta(days=1)
        assert row.last_used_by_user_id == user.id

    async def test_a_watchs_check_is_a_use_while_other_proactive_work_is_not(
        self, db: AsyncSession
    ):
        org, user, agent = await _tenant(db)
        await _run(
            db,
            org,
            agent,
            user,
            at=NOW - timedelta(days=1),
            surface=RunSurface.PROACTIVE,
            routine_kind="watch",
            routine_origin_id=uuid.uuid4(),
            routine_policy={},
        )
        await _run(db, org, agent, user, at=NOW - timedelta(hours=1), surface=RunSurface.PROACTIVE)

        await UsageService(db).aggregate(now=NOW)

        row = await _row(db, "agent", agent.id)
        assert row is not None
        assert row.last_used_at == NOW - timedelta(days=1)

    async def test_a_skill_is_used_when_loaded_or_read_and_not_by_a_test(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        skill = Skill(organization_id=org.id, name="Tone", description="How to write")
        idle = Skill(organization_id=org.id, name="Idle", description="Only projected")
        db.add_all([skill, idle])
        await db.flush()
        real = await _run(db, org, agent, user, at=NOW - timedelta(days=2))
        tested = await _run(db, org, agent, user, at=NOW - timedelta(hours=1), is_test=True)
        for run, records in (
            (
                real,
                [
                    SkillUseRecord(agent_id=agent.id, skill_id=skill.id, loaded=True),
                    SkillUseRecord(agent_id=agent.id, skill_id=idle.id, projected=True),
                ],
            ),
            (tested, [SkillUseRecord(agent_id=agent.id, skill_id=skill.id, loaded=True)]),
        ):
            await skill_usage_repo.record_uses(
                db, records, organization_id=org.id, run_id=run.id, started_at=run.started_at
            )

        await UsageService(db).aggregate(now=NOW)

        row = await _row(db, "skill", skill.id)
        assert row is not None and row.last_used_at == NOW - timedelta(days=2)
        assert await _row(db, "skill", idle.id) is None

    async def test_a_knowledge_base_is_used_by_a_search_and_not_by_an_eval(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        bases = [
            KnowledgeBase(
                name=name,
                scope=KBScope.ORG.value,
                collection_name=f"kb_{uuid.uuid4().hex[:10]}",
                embedding_model="text-embedding-3-small",
                embedding_dim=1536,
                embedding_provider="openrouter",
                organization_id=org.id,
                visibility="org",
            )
            for name in ("Handbook", "Policies")
        ]
        db.add_all(bases)
        await db.flush()
        base, other = (kb.id for kb in bases)
        real = await _run(db, org, agent, user, at=NOW - timedelta(days=2))
        evaluated = await _run(
            db, org, agent, user, at=NOW - timedelta(hours=1), surface=RunSurface.EVAL
        )
        for run, bases, created in (
            (real, [base, other], real.started_at),
            (evaluated, [base], NOW),
        ):
            db.add(
                KnowledgeSearch(
                    organization_id=org.id,
                    run_id=run.id,
                    agent_id=agent.id,
                    knowledge_base_ids=bases,
                    query="refund policy",
                    result_count=1,
                    created_at=created,
                )
            )
        await db.flush()

        await resource_last_use_repo.aggregate(
            db, since=datetime(1970, 1, 1, tzinfo=UTC), until=NOW
        )

        for searched in (base, other):
            row = await _row(db, "knowledge_base", searched)
            assert row is not None and row.last_used_at == NOW - timedelta(days=2)
            assert row.last_used_by_user_id == user.id

    async def test_an_mcp_connection_is_used_by_a_call_and_not_by_an_improve_candidate(
        self, db: AsyncSession
    ):
        org, user, agent = await _tenant(db)
        connection = McpConnection(
            scope="org",
            organization_id=org.id,
            name=f"conn-{uuid.uuid4().hex[:8]}",
            url="https://mcp.example.com/sse",
            secret_key_version=1,
        )
        db.add(connection)
        await db.flush()
        conversation = await conversation_repo.create_conversation(
            db, organization_id=org.id, user_id=user.id
        )
        real = await _run(db, org, agent, user, at=NOW - timedelta(days=2))
        candidate = await _run(
            db, org, agent, user, at=NOW - timedelta(hours=1), surface=RunSurface.EVAL
        )
        for run, called_at in ((real, NOW - timedelta(days=2)), (candidate, NOW)):
            message = await conversation_repo.create_message(
                db, conversation_id=conversation.id, role="assistant", content="", run_id=run.id
            )
            await conversation_repo.create_tool_call(
                db,
                message_id=message.id,
                tool_call_id=uuid.uuid4().hex,
                tool_name="search_issues",
                args={},
                started_at=called_at,
                mcp_connection_id=connection.id,
            )

        await UsageService(db).aggregate(now=NOW + timedelta(seconds=1))

        row = await _row(db, "mcp_connection", connection.id)
        assert row is not None and row.last_used_at == NOW - timedelta(days=2)
        assert row.last_used_by_user_id == user.id

    async def test_a_bot_is_used_by_a_message_in_any_of_its_chats(self, db: AsyncSession):
        org, _, _ = await _tenant(db)
        bot = ChannelBot(organization_id=org.id, platform="slack", name="Bot", token_encrypted="x")
        identity = ChannelIdentity(platform="slack", platform_user_id=f"U{uuid.uuid4().hex[:8]}")
        db.add_all([bot, identity])
        await db.flush()
        for days in (5, 2):
            db.add(
                ChannelSession(
                    bot_id=bot.id,
                    identity_id=identity.id,
                    platform_chat_id=uuid.uuid4().hex,
                    last_message_at=NOW - timedelta(days=days),
                )
            )
        await db.flush()

        await UsageService(db).aggregate(now=NOW)

        row = await _row(db, "channel_bot", bot.id)
        assert row is not None and row.last_used_at == NOW - timedelta(days=2)
        assert row.last_used_by_user_id is None

    async def test_a_routine_is_read_when_its_run_log_or_a_delivered_answer_is_opened(
        self, db: AsyncSession
    ):
        org, user, agent = await _tenant(db)
        logged, delivered = (
            AgentTrigger(
                organization_id=org.id,
                agent_id=agent.id,
                created_by_user_id=user.id,
                schedule_kind="interval",
                interval_seconds=3600,
                prompt="report",
                next_fire_at=NOW,
            )
            for _ in range(2)
        )
        db.add_all([logged, delivered])
        await db.flush()
        log = await conversation_repo.create_conversation(db, organization_id=org.id, user_id=None)
        chat = await conversation_repo.create_conversation(
            db, organization_id=org.id, user_id=user.id
        )
        await db.flush()
        run = await _run(
            db,
            org,
            agent,
            user,
            at=NOW - timedelta(days=3),
            surface=RunSurface.SCHEDULE,
            conversation_id=log.id,
            trigger_id=logged.id,
            routine_origin_id=logged.id,
            routine_kind="trigger",
        )
        message = await conversation_repo.create_message(
            db, conversation_id=log.id, role="assistant", content="Report", run_id=run.id
        )
        message.created_at = NOW - timedelta(days=3)
        answer_run = await _run(db, org, agent, user, at=NOW - timedelta(days=3))
        db.add(
            RoutineDelivery(
                run_id=answer_run.id,
                organization_id=org.id,
                owner_user_id=user.id,
                trigger_id=delivered.id,
                answer="Report",
                status="delivered",
                conversation_id=chat.id,
                created_at=NOW - timedelta(days=2),
            )
        )
        db.add_all(
            [
                ConversationLastRead(
                    user_id=user.id, conversation_id=log.id, read_at=NOW - timedelta(days=1)
                ),
                ConversationLastRead(
                    user_id=user.id, conversation_id=chat.id, read_at=NOW - timedelta(minutes=5)
                ),
            ]
        )
        await db.flush()

        await UsageService(db).aggregate(now=NOW)

        read_log = await _row(db, "routine", logged.id)
        read_chat = await _row(db, "routine", delivered.id)
        assert read_log is not None and read_log.last_used_at == NOW - timedelta(days=1)
        assert read_chat is not None and read_chat.last_used_at == NOW - timedelta(minutes=5)
        assert read_log.last_used_by_user_id == user.id

    async def test_a_watch_is_read_when_its_finding_is_decided(self, db: AsyncSession):
        org, user, _ = await _tenant(db)
        connection = McpConnection(
            scope="user",
            user_id=user.id,
            organization_id=org.id,
            name=f"conn-{uuid.uuid4().hex[:8]}",
            url="https://mcp.example.com/sse",
            secret_key_version=1,
        )
        db.add(connection)
        await db.flush()
        watch = Watch(
            organization_id=org.id,
            user_id=user.id,
            connection_id=connection.id,
            title="Reviews",
            instructions="Waiting on me",
            exclusions=[],
            interval_minutes=60,
            next_run_at=NOW,
        )
        db.add(watch)
        await db.flush()
        db.add_all(
            [
                Suggestion(
                    organization_id=org.id,
                    user_id=user.id,
                    kind="finding",
                    title="PR waiting",
                    payload={},
                    dedupe_key=uuid.uuid4().hex,
                    status=status,
                    decided_at=decided,
                    watch_id=watch.id,
                )
                for status, decided in (
                    ("accepted", NOW - timedelta(days=4)),
                    ("dismissed", NOW - timedelta(days=1)),
                    ("open", None),
                )
            ]
        )
        await db.flush()

        await UsageService(db).aggregate(now=NOW)

        row = await _row(db, "watch", watch.id)
        assert row is not None and row.last_used_at == NOW - timedelta(days=1)


class TestOrphanedHistory:
    async def test_a_run_naming_a_missing_organization_or_agent_is_skipped(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        ghost_org, ghost_agent = uuid.uuid4(), uuid.uuid4()
        await db.execute(text("SET LOCAL session_replication_role = replica"))
        for organization_id, agent_id in ((ghost_org, agent.id), (org.id, ghost_agent)):
            await db.execute(
                text(
                    "INSERT INTO agent_runs (id, organization_id, agent_id, user_id, status, "
                    "surface, modality, started_at, input_tokens, output_tokens, "
                    "cache_read_tokens, cache_write_tokens, cost_usd, cost_is_partial, "
                    "tool_args_repaired, is_test) VALUES (:id, :org, :agent, :user, "
                    "'completed', 'web', 'text', :at, 0, 0, 0, 0, 0, false, 0, false)"
                ),
                {
                    "id": uuid.uuid4(),
                    "org": organization_id,
                    "agent": agent_id,
                    "user": user.id,
                    "at": NOW - timedelta(days=1),
                },
            )
        await db.execute(text("SET LOCAL session_replication_role = origin"))

        await UsageService(db).aggregate(now=NOW)

        rows = await db.scalars(
            select(ResourceLastUse).where(ResourceLastUse.resource_id.in_([agent.id, ghost_agent]))
        )
        assert list(rows) == []


class TestWhatIsNotAUse:
    async def test_a_skill_used_after_a_long_park_is_dated_by_the_run_ending(
        self, db: AsyncSession
    ):
        org, user, agent = await _tenant(db)
        skill = Skill(organization_id=org.id, name="Tone", description="How to write")
        db.add(skill)
        await db.flush()
        run = await _run(
            db, org, agent, user, at=NOW - timedelta(days=10), ended_at=NOW - timedelta(hours=1)
        )
        service = UsageService(db)
        await service.aggregate(now=NOW - timedelta(days=2))
        await skill_usage_repo.record_uses(
            db,
            [SkillUseRecord(agent_id=agent.id, skill_id=skill.id, loaded=True)],
            organization_id=org.id,
            run_id=run.id,
            started_at=run.started_at,
        )

        await service.aggregate(now=NOW)

        row = await _row(db, "skill", skill.id)
        assert row is not None and row.last_used_at == NOW - timedelta(hours=1)

    async def test_a_tool_call_whose_run_is_gone_is_not_counted(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        connection = McpConnection(
            scope="org",
            organization_id=org.id,
            name=f"conn-{uuid.uuid4().hex[:8]}",
            url="https://mcp.example.com/sse",
            secret_key_version=1,
        )
        db.add(connection)
        await db.flush()
        conversation = await conversation_repo.create_conversation(
            db, organization_id=org.id, user_id=user.id
        )
        message = await conversation_repo.create_message(
            db, conversation_id=conversation.id, role="assistant", content=""
        )
        await conversation_repo.create_tool_call(
            db,
            message_id=message.id,
            tool_call_id=uuid.uuid4().hex,
            tool_name="search_issues",
            args={},
            started_at=NOW - timedelta(days=1),
            mcp_connection_id=connection.id,
        )

        await UsageService(db).aggregate(now=NOW)

        assert await _row(db, "mcp_connection", connection.id) is None

    async def test_a_chat_opened_before_the_answer_arrived_is_not_a_read(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        routine = AgentTrigger(
            organization_id=org.id,
            agent_id=agent.id,
            created_by_user_id=user.id,
            schedule_kind="interval",
            interval_seconds=3600,
            prompt="report",
            next_fire_at=NOW,
        )
        db.add(routine)
        await db.flush()
        chat = await conversation_repo.create_conversation(
            db, organization_id=org.id, user_id=user.id
        )
        answer_run = await _run(db, org, agent, user, at=NOW - timedelta(days=3))
        db.add(
            RoutineDelivery(
                run_id=answer_run.id,
                organization_id=org.id,
                owner_user_id=user.id,
                trigger_id=routine.id,
                answer="Report",
                status="delivered",
                conversation_id=chat.id,
                created_at=NOW - timedelta(days=3),
                updated_at=NOW - timedelta(hours=1),
            )
        )
        db.add(
            ConversationLastRead(
                user_id=user.id, conversation_id=chat.id, read_at=NOW - timedelta(days=2)
            )
        )
        await db.flush()

        await UsageService(db).aggregate(now=NOW)

        assert await _row(db, "routine", routine.id) is None


class TestThePass:
    async def test_a_later_pass_moves_a_use_forward_and_never_back(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        await _run(db, org, agent, user, at=NOW - timedelta(days=2))
        service = UsageService(db)
        first = await service.aggregate(now=NOW - timedelta(days=1))
        await _run(db, org, agent, user, at=NOW - timedelta(hours=2))
        await service.aggregate(now=NOW)
        again = await service.aggregate(now=NOW)

        row = await _row(db, "agent", agent.id)
        assert first.through == NOW - timedelta(days=1)
        assert row is not None and row.last_used_at == NOW - timedelta(hours=2)
        assert again.written["agent"] == 0
        assert await service.as_of() == NOW

    async def test_days_without_a_pass_lose_nothing(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        service = UsageService(db)
        await service.aggregate(now=NOW - timedelta(days=10))
        await _run(db, org, agent, user, at=NOW - timedelta(days=8))

        await service.aggregate(now=NOW)

        row = await _row(db, "agent", agent.id)
        assert row is not None and row.last_used_at == NOW - timedelta(days=8)

    async def test_a_use_written_late_is_still_inside_the_margin(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        service = UsageService(db)
        await service.aggregate(now=NOW - timedelta(hours=1))
        # Dated before the watermark, committed after it: a long run's transcript.
        await _run(db, org, agent, user, at=NOW - AGGREGATION_MARGIN + timedelta(minutes=5))

        await service.aggregate(now=NOW)

        assert await _row(db, "agent", agent.id) is not None

    async def test_rows_whose_resource_is_gone_are_pruned(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        await _run(db, org, agent, user, at=NOW - timedelta(days=1))
        service = UsageService(db)
        await service.aggregate(now=NOW)
        await db.execute(delete(AgentRun).where(AgentRun.agent_id == agent.id))
        await db.execute(delete(Agent).where(Agent.id == agent.id))

        result = await service.aggregate(now=NOW)

        assert result.pruned == 1
        assert await _row(db, "agent", agent.id) is None


class TestReadingIt:
    async def test_a_resource_reads_its_use_or_the_baseline_and_only_in_its_organization(
        self, db: AsyncSession
    ):
        org, user, used = await _tenant(db)
        idle = Agent(
            organization_id=org.id,
            name="Idle",
            created_by_user_id=user.id,
            slug=f"i-{uuid.uuid4().hex[:6]}",
        )
        db.add(idle)
        await db.flush()
        await _run(db, org, used, user, at=NOW - timedelta(days=1))
        other, _, foreign = await _tenant(db)
        service = UsageService(db)
        await service.aggregate(now=NOW)

        uses = await service.last_uses(org.id, "agent", [used.id, idle.id, foreign.id])

        assert set(uses) == {used.id, idle.id}
        assert uses[used.id].unused_since == NOW - timedelta(days=1)
        assert uses[used.id].last_used_by_user_id == user.id
        assert uses[idle.id].last_used_at is None
        assert uses[idle.id].unused_since == idle.created_at
        assert await service.last_uses(other.id, "agent", [used.id]) == {}
        assert await service.last_uses(org.id, "agent", []) == {}

    async def test_a_resource_older_than_tracking_counts_from_when_tracking_began(
        self, db: AsyncSession
    ):
        org, _, agent = await _tenant(db)
        db.add(
            ResourceLastUse(
                organization_id=org.id,
                resource_type="agent",
                resource_id=agent.id,
                tracked_since=agent.created_at + timedelta(days=30),
            )
        )
        await db.flush()

        uses = await UsageService(db).last_uses(org.id, "agent", [agent.id])

        assert uses[agent.id].unused_since == agent.created_at + timedelta(days=30)

    async def test_a_personal_connection_is_read_under_the_organization_it_was_used_in(
        self, db: AsyncSession
    ):
        org, user, _ = await _tenant(db)
        connection = McpConnection(
            scope="user",
            user_id=user.id,
            organization_id=None,
            name=f"conn-{uuid.uuid4().hex[:8]}",
            url="https://mcp.example.com/sse",
            secret_key_version=1,
        )
        db.add(connection)
        await db.flush()
        row = ResourceLastUse(
            organization_id=org.id,
            resource_type="mcp_connection",
            resource_id=connection.id,
            last_used_at=NOW - timedelta(days=2),
            last_used_by_user_id=user.id,
        )
        db.add(row)
        await db.flush()

        uses = await UsageService(db).last_uses(org.id, "mcp_connection", [connection.id])

        assert uses[connection.id].last_used_at == NOW - timedelta(days=2)
        assert "mcp_connection" in repr(row)
        assert "through=" in repr(UsageAggregation(name=TRACKING_STARTED, aggregated_through=NOW))

    async def test_a_resource_with_no_row_counts_from_when_tracking_began(self, db: AsyncSession):
        org, _, agent = await _tenant(db)
        started = agent.created_at + timedelta(days=30)
        await db.execute(delete(UsageAggregation).where(UsageAggregation.name == TRACKING_STARTED))
        db.add(UsageAggregation(name=TRACKING_STARTED, aggregated_through=started))
        await db.flush()

        uses = await UsageService(db).last_uses(org.id, "agent", [agent.id])

        assert uses[agent.id].unused_since == started

    async def test_deleting_the_person_leaves_the_use_and_not_their_name(self, db: AsyncSession):
        org, user, agent = await _tenant(db)
        member = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
        db.add(member)
        await db.flush()
        await _run(db, org, agent, member, at=NOW - timedelta(days=1))
        await UsageService(db).aggregate(now=NOW)
        agent_id, member_id = agent.id, member.id

        await db.execute(delete(User).where(User.id == member_id))
        db.expire_all()

        row = await _row(db, "agent", agent_id)
        assert row is not None and row.last_used_at == NOW - timedelta(days=1)
        assert row.last_used_by_user_id is None


async def test_retention_copies_a_use_before_it_deletes_the_run(db: AsyncSession):
    org, user, agent = await _tenant(db)
    service = UsageService(db)
    await service.aggregate(now=NOW - timedelta(days=40))
    run = await _run(db, org, agent, user, at=NOW - timedelta(days=35))
    run_id = run.id
    org.retention_days = {"runs": 30}
    await db.flush()

    await RetentionService(db).sweep(now=NOW)

    assert await db.get(AgentRun, run_id) is None
    row = await _row(db, "agent", agent.id)
    assert row is not None and row.last_used_at == NOW - timedelta(days=35)
