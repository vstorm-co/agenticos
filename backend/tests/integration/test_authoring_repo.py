"""The authoring assistant's tables and evidence reads against Postgres.

What only a database shows:

- the evidence the assistant may read never includes an eval run, a Builder
  test, a delegate's run or the platform's own work, and comes
  rated-down-with-a-comment first;
- the runs that used a skill are found by its recorded use, a delegate's too;
- an agent holds at most one open batch, whatever two writers attempt;
- a hunk decision is a compare-and-set: only one of two decisions lands;
- and nothing is read across organizations.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.authoring import AuthoringStatus, BatchStatus, HunkStatus, SpecProposalBatch
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.message_rating import MessageRating
from app.db.models.organization import Organization
from app.db.models.skill import Skill
from app.db.models.skill_version import SkillVersionSource
from app.db.models.user import User
from app.repositories import authoring_repo, skill_usage_repo, skill_version_repo
from app.schemas.skill_usage import SkillUseRecord

pytestmark = pytest.mark.anyio

_LONG_AGO = datetime.now(UTC) - timedelta(days=30)
_DAYS_AGO = datetime.now(UTC) - timedelta(days=5)


async def _org(db: AsyncSession) -> tuple[Organization, User]:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
    db.add(user)
    await db.flush()
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
    )
    db.add(org)
    await db.flush()
    return org, user


async def _agent(db: AsyncSession, org: Organization, user: User) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        owner_user_id=user.id,
        visibility="org",
        slug=f"clerk-{uuid.uuid4().hex[:8]}",
        name="Clerk",
        status="draft",
        draft_spec={"name": "Clerk"},
    )
    db.add(agent)
    await db.flush()
    return agent


async def _run(
    db: AsyncSession,
    org: Organization,
    agent: Agent,
    user: User,
    *,
    rating: int | None = None,
    comment: str | None = None,
    surface: RunSurface = RunSurface.WEB,
    status: str = "completed",
    is_test: bool = False,
    parent: AgentRun | None = None,
    started_at: datetime | None = None,
    tool: tuple[str, dict[str, str]] | None = None,
) -> AgentRun:
    conversation = Conversation(id=uuid.uuid4(), organization_id=org.id, user_id=user.id)
    db.add(conversation)
    await db.flush()
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        user_id=user.id,
        conversation_id=conversation.id,
        surface=surface.value,
        status=status,
        is_test=is_test,
        parent_run_id=None if parent is None else parent.id,
        started_at=started_at or datetime.now(UTC),
    )
    db.add(run)
    await db.flush()
    answer = Message(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
        role="assistant",
        content="An answer",
        agent_id=agent.id,
        run_id=run.id,
    )
    db.add(answer)
    await db.flush()
    if rating is not None:
        db.add(MessageRating(message_id=answer.id, user_id=user.id, rating=rating, comment=comment))
    if tool is not None:
        db.add(
            ToolCall(
                message_id=answer.id,
                tool_call_id=uuid.uuid4().hex,
                tool_name=tool[0],
                args=tool[1],
                started_at=datetime.now(UTC),
            )
        )
    await db.flush()
    return run


async def _skill(db: AsyncSession, org: Organization, name: str) -> Skill:
    skill = Skill(
        id=uuid.uuid4(),
        organization_id=org.id,
        name=name,
        description=f"About {name}",
        content=f"# {name}",
        visibility="org",
    )
    db.add(skill)
    await db.flush()
    return skill


async def _version(db: AsyncSession, skill: Skill, number: int) -> uuid.UUID:
    version = await skill_version_repo.create_version(
        db,
        organization_id=skill.organization_id,
        skill_id=skill.id,
        fork_id=None,
        number=number,
        description=skill.description,
        content=skill.content,
        resources={},
        source=SkillVersionSource.EDIT,
        restored_from_id=None,
        proposal_id=None,
        library_fingerprint=None,
        created_by_user_id=None,
    )
    return version.id


async def _use(
    db: AsyncSession,
    run: AgentRun,
    skill: Skill,
    *,
    agent: Agent | None = None,
    loaded: bool = True,
    workspace_reads: int = 0,
    version: uuid.UUID | None = None,
) -> None:
    await skill_usage_repo.record_uses(
        db,
        [
            SkillUseRecord(
                agent_id=run.agent_id if agent is None else agent.id,
                skill_id=skill.id,
                skill_version_id=version,
                loaded=loaded,
                workspace_reads=workspace_reads,
            )
        ],
        organization_id=run.organization_id,
        run_id=run.id,
        started_at=run.started_at or datetime.now(UTC),
    )


class TestEvidence:
    async def test_eval_runs_tests_delegates_and_platform_work_are_never_evidence(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        kept = await _run(db, org, agent, user, rating=-1)
        await _run(db, org, agent, user, rating=-1, surface=RunSurface.EVAL)
        await _run(db, org, agent, user, rating=-1, is_test=True)
        await _run(db, org, agent, user, rating=-1, parent=kept)
        for surface in (RunSurface.FOLLOW_UPS, RunSurface.PROACTIVE):
            await _run(db, org, agent, user, status="failed", surface=surface)

        rows = await authoring_repo.evidence_runs(
            db, organization_id=org.id, agent_id=agent.id, since=_LONG_AGO, limit=10
        )

        assert [row.run.id for row in rows] == [kept.id]

    async def test_a_commented_down_rating_comes_first_and_an_unrated_success_not_at_all(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        liked = await _run(db, org, agent, user, rating=1)
        failed = await _run(db, org, agent, user, status="failed")
        disliked = await _run(db, org, agent, user, rating=-1)
        explained = await _run(db, org, agent, user, rating=-1, comment="Wrong refund window")
        await _run(db, org, agent, user)

        rows = await authoring_repo.evidence_runs(
            db, organization_id=org.id, agent_id=agent.id, since=_LONG_AGO, limit=10
        )

        assert [row.run.id for row in rows] == [explained.id, disliked.id, failed.id, liked.id]
        assert rows[0].comments == ["Wrong refund window"]
        assert [row.rating for row in rows] == [-1, -1, 0, 1]

    async def test_evidence_is_bounded_by_window_count_and_organization(self, db: AsyncSession):
        org, user = await _org(db)
        other, other_user = await _org(db)
        agent = await _agent(db, org, user)
        foreign = await _agent(db, other, other_user)
        recent = await _run(db, org, agent, user, rating=-1)
        await _run(
            db, org, agent, user, rating=-1, started_at=datetime.now(UTC) - timedelta(days=60)
        )
        await _run(db, other, foreign, other_user, rating=-1)

        rows = await authoring_repo.evidence_runs(
            db, organization_id=org.id, since=_LONG_AGO, limit=10
        )
        limited = await authoring_repo.evidence_runs(
            db, organization_id=org.id, agent_id=agent.id, since=_LONG_AGO, limit=1
        )

        assert [row.run.id for row in rows] == [recent.id]
        assert [row.run.id for row in limited] == [recent.id]

    async def test_the_runs_that_used_a_skill_are_found_by_its_recorded_use(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        delegate = await _agent(db, org, user)
        refunds = await _skill(db, org, "refunds")
        shipping = await _skill(db, org, "shipping")
        v2 = await _version(db, refunds, 2)
        loaded = await _run(db, org, agent, user, rating=-1, started_at=_DAYS_AGO)
        await _use(db, loaded, refunds)
        # Newer runs that used the skill rank below the rated-down one rather
        # than crowding it out of the limit.
        for _ in range(3):
            await _use(db, await _run(db, org, agent, user, rating=1), refunds)
        await _use(db, await _run(db, org, agent, user, rating=-1), shipping)
        await _use(
            db, await _run(db, org, agent, user, rating=-1, surface=RunSurface.EVAL), refunds
        )
        delegated = await _run(db, org, agent, user, status="failed")
        await _use(db, delegated, refunds, agent=delegate, version=v2)
        probable = await _run(
            db, org, agent, user, rating=-1, started_at=_DAYS_AGO + timedelta(days=1)
        )
        await _use(db, probable, refunds, loaded=False, workspace_reads=1)

        first = await authoring_repo.evidence_runs(
            db, organization_id=org.id, skill_id=refunds.id, since=_LONG_AGO, limit=1
        )
        every = await authoring_repo.evidence_runs(
            db, organization_id=org.id, skill_id=refunds.id, since=_LONG_AGO, limit=10
        )
        of_v2 = await authoring_repo.evidence_runs(
            db,
            organization_id=org.id,
            skill_id=refunds.id,
            skill_versions=[v2],
            since=_LONG_AGO,
            limit=10,
        )

        assert [row.run.id for row in first] == [probable.id]
        assert {row.run.id for row in every} >= {loaded.id, delegated.id, probable.id}
        assert len(every) == 6
        assert [row.run.id for row in of_v2] == [delegated.id]

    async def test_a_run_a_hidden_delegate_used_the_skill_in_does_not_take_a_place(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        hidden = await _agent(db, org, user)
        skill = await _skill(db, org, "refunds")
        seen = await _run(db, org, agent, user, rating=-1, started_at=_DAYS_AGO)
        await _use(db, seen, skill)
        # Ranked first, and used by an agent the reader may not see.
        unseen = await _run(db, org, agent, user, rating=-1, comment="Wrong")
        await _use(db, unseen, skill)
        await _use(db, unseen, skill, agent=hidden)

        rows = await authoring_repo.evidence_runs(
            db,
            organization_id=org.id,
            skill_id=skill.id,
            skill_agent_ids=[agent.id],
            since=_LONG_AGO,
            limit=1,
        )

        assert [row.run.id for row in rows] == [seen.id]


class TestProposals:
    async def _batch(self, db: AsyncSession, org: Organization, agent: Agent):
        return await authoring_repo.create_batch(
            db,
            organization_id=org.id,
            agent_id=agent.id,
            request_id=None,
            source_started_at=datetime.now(UTC),
            expected_effect="Answers name the 30-day window",
            evidence_conversation_ids=[],
        )

    async def test_an_agent_holds_one_open_batch(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        first = await self._batch(db, org, agent)

        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await self._batch(db, org, agent)

        await authoring_repo.close_batch(db, batch=first, status=BatchStatus.SUPERSEDED)
        second = await self._batch(db, org, agent)
        open_batch = await authoring_repo.get_open_batch(
            db, organization_id=org.id, agent_id=agent.id, lock=True
        )
        latest = await authoring_repo.latest_batch(db, organization_id=org.id, agent_id=agent.id)

        assert open_batch is not None and open_batch.id == second.id
        assert latest is not None and latest.id == second.id
        assert first.closed_at is not None

    async def test_checks_started_together_all_land_on_the_batch(self, db: AsyncSession):
        """Two checks each read the batch before either wrote; both runs stay listed,
        because the append happens in the database rather than from a list read earlier."""
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        batch = await self._batch(db, org, agent)
        first, second = uuid.uuid4(), uuid.uuid4()
        await db.execute(
            update(SpecProposalBatch)
            .where(SpecProposalBatch.id == batch.id)
            .values(check_eval_run_ids=[first])
            .execution_options(synchronize_session=False)
        )
        assert batch.check_eval_run_ids == []

        stored = await authoring_repo.append_check_run(
            db, organization_id=org.id, batch=batch, run_id=second
        )

        assert stored.check_eval_run_ids == [first, second]

    async def test_a_hunk_is_decided_once(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        batch = await self._batch(db, org, agent)
        (hunk,) = await authoring_repo.add_hunks(
            db,
            organization_id=org.id,
            batch_id=batch.id,
            hunks=[{"kind": "instructions", "origin": "improve", "new_text": "Cite the policy."}],
        )

        accepted = await authoring_repo.decide_hunk(
            db,
            organization_id=org.id,
            hunk_id=hunk.id,
            expected=HunkStatus.PENDING,
            status=HunkStatus.ACCEPTED,
            decided_by=user.id,
            values={"accepted_text": "Cite the policy."},
        )
        late = await authoring_repo.decide_hunk(
            db,
            organization_id=org.id,
            hunk_id=hunk.id,
            expected=HunkStatus.PENDING,
            status=HunkStatus.DISMISSED,
            decided_by=user.id,
        )
        undone = await authoring_repo.decide_hunk(
            db,
            organization_id=org.id,
            hunk_id=hunk.id,
            expected=HunkStatus.ACCEPTED,
            status=HunkStatus.PENDING,
            decided_by=user.id,
        )

        assert accepted is not None and accepted.accepted_text == "Cite the policy."
        assert late is None
        assert (
            undone is not None and undone.decided_at is None and undone.decided_by_user_id is None
        )

    async def test_dismissals_count_until_a_publish_closes_on_them_and_only_a_persons(
        self, db: AsyncSession
    ):
        """A publish that left the open batch open closes on nothing in it; a dismissal
        after the newest version counts wherever it was made; a change a check left out
        is no person's dismissal."""
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        hour_ago = datetime.now(UTC) - timedelta(hours=1)
        replaced = await self._batch(db, org, agent)
        before, after = await authoring_repo.add_hunks(
            db,
            organization_id=org.id,
            batch_id=replaced.id,
            hunks=[
                {"kind": "instructions", "origin": "improve", "new_text": text}
                for text in ("Before.", "After.")
            ],
        )
        await authoring_repo.close_batch(db, batch=replaced, status=BatchStatus.SUPERSEDED)
        current = await self._batch(db, org, agent)
        held, checked = await authoring_repo.add_hunks(
            db,
            organization_id=org.id,
            batch_id=current.id,
            hunks=[
                {"kind": "instructions", "origin": "improve", "new_text": text}
                for text in ("Held.", "Checked.")
            ],
        )
        for hunk in (before, after, held):
            await authoring_repo.decide_hunk(
                db,
                organization_id=org.id,
                hunk_id=hunk.id,
                expected=HunkStatus.PENDING,
                status=HunkStatus.DISMISSED,
                decided_by=user.id,
            )
        checked.status = HunkStatus.DISMISSED.value
        replaced.created_at = current.created_at = hour_ago
        before.decided_at = held.decided_at = hour_ago + timedelta(minutes=10)
        db.add(
            AgentVersion(
                agent_id=agent.id,
                organization_id=org.id,
                version=1,
                spec={"name": "Clerk"},
                created_at=hour_ago + timedelta(minutes=30),
            )
        )
        await db.flush()

        dismissed = await authoring_repo.dismissed_since_publish(
            db, organization_id=org.id, agent_id=agent.id
        )

        assert {hunk.new_text for hunk in dismissed} == {"After.", "Held."}

    async def test_hunks_append_in_order_and_count_while_pending(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        batch = await self._batch(db, org, agent)
        await authoring_repo.add_hunks(
            db,
            organization_id=org.id,
            batch_id=batch.id,
            hunks=[{"kind": "instructions", "origin": "improve"}],
        )
        await authoring_repo.add_hunks(
            db,
            organization_id=org.id,
            batch_id=batch.id,
            hunks=[
                {
                    "kind": "tool_override",
                    "origin": "verify",
                    "capability_id": "knowledge",
                    "tool_id": "search_knowledge",
                }
            ],
        )

        hunks = await authoring_repo.list_hunks(db, organization_id=org.id, batch_id=batch.id)
        counts = await authoring_repo.pending_counts(
            db, organization_id=org.id, agent_ids=[agent.id]
        )

        assert [hunk.position for hunk in hunks] == [0, 1]
        assert counts == {agent.id: {"instructions": 1, "tool_override": 1}}
        assert await authoring_repo.pending_counts(db, organization_id=org.id, agent_ids=[]) == {}

    async def test_nothing_is_read_across_organizations(self, db: AsyncSession):
        org, user = await _org(db)
        other, _ = await _org(db)
        agent = await _agent(db, org, user)
        batch = await self._batch(db, org, agent)
        (hunk,) = await authoring_repo.add_hunks(
            db,
            organization_id=org.id,
            batch_id=batch.id,
            hunks=[{"kind": "instructions", "origin": "improve"}],
        )
        request = await authoring_repo.create_request(
            db,
            organization_id=org.id,
            kind="improve",
            target="agent",
            agent_id=agent.id,
            skill_id=None,
            created_by_user_id=user.id,
            estimate_usd=Decimal("0.05"),
            window_days=30,
        )

        locked = await authoring_repo.get_batch(db, batch.id, organization_id=org.id, lock=True)
        unlocked = await authoring_repo.get_open_batch(
            db, organization_id=org.id, agent_id=agent.id
        )

        assert locked is not None and unlocked is not None and locked.id == unlocked.id
        assert await authoring_repo.get_batch(db, batch.id, organization_id=other.id) is None
        assert await authoring_repo.get_hunk(db, hunk.id, organization_id=other.id) is None
        assert await authoring_repo.get_request(db, request.id, organization_id=other.id) is None
        assert (
            await authoring_repo.list_hunks(db, organization_id=other.id, batch_id=batch.id) == []
        )
        assert (
            await authoring_repo.decide_hunk(
                db,
                organization_id=other.id,
                hunk_id=hunk.id,
                expected=HunkStatus.PENDING,
                status=HunkStatus.ACCEPTED,
                decided_by=None,
            )
            is None
        )

    async def test_requests_are_listed_newest_first_per_target(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        request = await authoring_repo.create_request(
            db,
            organization_id=org.id,
            kind="improve",
            target="agent",
            agent_id=agent.id,
            skill_id=None,
            created_by_user_id=user.id,
            estimate_usd=Decimal("0.05"),
            window_days=30,
        )
        await authoring_repo.update_request(
            db, request=request, values={"status": AuthoringStatus.RUNNING.value}
        )
        batch = await self._batch(db, org, agent)
        await authoring_repo.update_batch(db, batch=batch, values={"expected_effect": "x"})

        for_agent = await authoring_repo.list_requests(
            db, organization_id=org.id, agent_id=agent.id
        )
        for_skill = await authoring_repo.list_requests(
            db, organization_id=org.id, skill_id=uuid.uuid4()
        )

        assert [row.id for row in for_agent] == [request.id]
        assert for_agent[0].status == "running"
        assert for_skill == []
        assert batch.expected_effect == "x"

    async def test_an_unfinished_request_is_failed_once_and_only_in_its_organization(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        other, _ = await _org(db)
        agent = await _agent(db, org, user)
        request = await authoring_repo.create_request(
            db,
            organization_id=org.id,
            kind="improve",
            target="agent",
            agent_id=agent.id,
            skill_id=None,
            created_by_user_id=user.id,
            estimate_usd=Decimal("0.05"),
            window_days=30,
        )
        now = datetime.now(UTC)

        elsewhere = await authoring_repo.fail_unfinished(
            db,
            request.id,
            organization_id=other.id,
            error="Stopped.",
            error_code="stalled",
            now=now,
        )
        failed = await authoring_repo.fail_unfinished(
            db, request.id, organization_id=org.id, error="Stopped.", error_code="stalled", now=now
        )
        again = await authoring_repo.fail_unfinished(
            db, request.id, organization_id=org.id, error="Later.", error_code="withdrawn", now=now
        )
        await db.refresh(request)

        assert (elsewhere, failed, again) == (False, True, False)
        assert (request.status, request.error, request.error_code, request.finished_at) == (
            AuthoringStatus.FAILED.value,
            "Stopped.",
            "stalled",
            now,
        )
