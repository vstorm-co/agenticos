"""The ledger as a run reaches it, against Postgres (#2090).

`_runtime` opens its own session per call; here that session is the test's, so what
is checked is the authorization and the queries rather than the plumbing.
"""

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import organization_owner_key, person_owner_key, project_owner_key
from app.core.permissions import Perm
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.user import User
from app.repositories import memory_claim as claim_repo
from app.repositories.memory_claim import ClaimScope
from app.services.memory import _runtime as runtime

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _world(db: AsyncSession, *, role: str = "owner"):
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Ada")
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
    agent = Agent(
        organization_id=org.id,
        name="Finance",
        created_by_user_id=user.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
    )
    project = Project(organization_id=org.id, owner_user_id=user.id, name="Launch")
    db.add_all([agent, project])
    await db.flush()
    conversation = Conversation(
        organization_id=org.id, user_id=user.id, project_id=project.id, title="x"
    )
    db.add(conversation)
    await db.flush()
    return user, org, agent, project, conversation


@pytest.fixture(autouse=True)
def _own_session(monkeypatch: pytest.MonkeyPatch, db: AsyncSession) -> None:
    @asynccontextmanager
    async def reuse():
        yield db

    monkeypatch.setattr(runtime, "get_db_context", reuse)
    monkeypatch.setattr(runtime, "person_still_exists", _yes)


async def _yes(*_args, **_kwargs) -> bool:
    return True


async def _run(db: AsyncSession, org, agent, user, *, key_scopes: list[str] | None = None):
    run = AgentRun(
        organization_id=org.id,
        agent_id=agent.id,
        started_at=datetime.now(UTC),
        user_id=user.id,
        key_scopes=key_scopes,
    )
    db.add(run)
    await db.flush()
    return run


async def _remember(org, scope, statement, user, conversation=None, subject="topic"):
    return await runtime.remember(
        organization_id=org.id,
        scope=scope,
        statement=statement,
        subject=subject,
        kind="fact",
        author_user_id=user.id,
        conversation_id=conversation.id if conversation else None,
        run_id=None,
        effective_from=None,
    )


async def test_a_conversation_knows_its_project(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)

    assert await runtime.project_of(conversation.id) == project.id
    assert await runtime.project_of(None) is None


async def test_a_person_gone_means_nothing_is_written(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, org, agent, *_ = await _world(db)
    monkeypatch.setattr(runtime, "person_still_exists", _no)

    saved = await _remember(org, ClaimScope(person_owner_key(user.id), None), "x", user)

    assert saved is None


async def _no(*_args, **_kwargs) -> bool:
    return False


async def test_a_person_gone_means_nothing_is_corrected(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, org, agent, *_ = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Prefers tea", user)
    assert saved is not None
    monkeypatch.setattr(runtime, "person_still_exists", _no)

    fixed = await runtime.correct(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[mine],
        statement="Prefers coffee",
        author_user_id=user.id,
        effective_from=None,
        run_id=None,
        conversation_id=None,
        agent_id=agent.id,
    )

    assert fixed is None
    assert (
        await runtime.claim_for_approval(
            organization_id=org.id, claim_id=saved[0].id, scopes=[mine]
        )
    ) is not None


async def test_a_profile_is_bounded_text_and_a_scope_with_nothing_is_empty(
    db: AsyncSession,
) -> None:
    user, org, agent, *_ = await _world(db)
    key = person_owner_key(user.id)
    scopes = [ClaimScope(key, None), ClaimScope(key, agent.id)]
    assert await runtime.profile_block(organization_id=org.id, scopes=scopes) == ""

    await runtime.remember(
        organization_id=org.id,
        scope=ClaimScope(key, None),
        statement="Prefers short answers",
        subject="style",
        kind="preference",
        author_user_id=user.id,
        conversation_id=None,
        run_id=None,
        effective_from=datetime(2026, 11, 1, tzinfo=UTC),
    )

    text = await runtime.profile_block(organization_id=org.id, scopes=scopes)
    assert text == (
        "Included here: 0 facts, 1 preferences, 0 decisions. Use recall for more.\n"
        "- [preference] Prefers short answers (since 2026-11-01)"
    )


async def test_recall_and_correct_stay_inside_the_scopes_given(db: AsyncSession) -> None:
    user, org, agent, *_ = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    theirs = ClaimScope(person_owner_key(uuid.uuid4()), agent.id)
    saved = await _remember(org, mine, "The Acme renewal is due in March", user, subject="acme")
    foreign = await _remember(org, theirs, "Acme is leaving", user, subject="acme")
    assert saved is not None and foreign is not None

    found = await runtime.recall(organization_id=org.id, scopes=[mine], query="acme due")
    assert [claim.statement for claim in found] == ["The Acme renewal is due in March"]

    refused = await runtime.correct(
        organization_id=org.id,
        claim_id=foreign[0].id,
        scopes=[mine],
        statement="Acme stays",
        author_user_id=user.id,
        effective_from=None,
        run_id=None,
        conversation_id=None,
        agent_id=None,
    )
    fixed = await runtime.correct(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[mine],
        statement="The Acme renewal is due in April",
        author_user_id=user.id,
        effective_from=None,
        run_id=None,
        conversation_id=None,
        agent_id=None,
    )
    assert refused is None
    assert fixed is not None and fixed.origin == "agent"


async def test_an_owner_shares_to_the_project_and_the_organization(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    to_project = await runtime.share(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[mine],
        to="project",
        run_person=user.id,
        run_id=None,
        conversation_id=conversation.id,
    )
    to_org = await runtime.share(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[mine],
        to="organization",
        run_person=user.id,
        run_id=None,
        conversation_id=conversation.id,
    )

    assert to_project is not None and to_project.scope == "project"
    assert to_org is not None and to_org.scope == "org"
    shared = await claim_repo.list_in_scopes(
        db,
        organization_id=org.id,
        scopes=[
            ClaimScope(project_owner_key(project.id), None),
            ClaimScope(organization_owner_key(org.id), None),
        ],
    )
    assert len(shared) == 2 and all(c.derived_from == [str(saved[0].id)] for c in shared)


async def test_nobody_behind_the_run_means_nothing_is_shared(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    with pytest.raises(runtime.ShareRefused, match="Nobody"):
        await runtime.share(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[mine],
            to="organization",
            run_person=None,
            run_id=None,
            conversation_id=conversation.id,
        )


async def test_a_viewer_may_not_widen_anything_to_the_organization(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db, role="viewer")
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    with pytest.raises(runtime.ShareRefused, match="context:edit"):
        await runtime.share(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[mine],
            to="organization",
            run_person=user.id,
            run_id=None,
            conversation_id=conversation.id,
        )


async def test_a_conversation_outside_a_project_cannot_share_to_one(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    conversation.project_id = None
    await db.flush()
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    with pytest.raises(runtime.ShareRefused, match="not in a project"):
        await runtime.share(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[mine],
            to="project",
            run_person=user.id,
            run_id=None,
            conversation_id=conversation.id,
        )


async def test_a_claim_outside_the_readable_scopes_is_not_shared(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    other = ClaimScope(person_owner_key(uuid.uuid4()), agent.id)
    saved = await _remember(org, other, "Secret", user, conversation, subject="secret")
    assert saved is not None

    shared = await runtime.share(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[mine],
        to="organization",
        run_person=user.id,
        run_id=None,
        conversation_id=conversation.id,
    )

    assert shared is None


async def test_somebody_who_may_not_edit_the_project_cannot_share_into_it(
    db: AsyncSession,
) -> None:
    user, org, agent, project, conversation = await _world(db, role="viewer")
    stranger = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Bo")
    db.add(stranger)
    await db.flush()
    project.owner_user_id = stranger.id
    await db.flush()
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    with pytest.raises(runtime.ShareRefused, match="may not edit this project"):
        await runtime.share(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[mine],
            to="project",
            run_person=user.id,
            run_id=None,
            conversation_id=conversation.id,
        )


@pytest.mark.parametrize("role", ["viewer", "member", "builder"])
async def test_reading_an_organization_claim_is_not_authority_to_rewrite_it(
    db: AsyncSession,
    role: str,
) -> None:
    user, org, agent, project, conversation = await _world(db, role=role)
    wide = ClaimScope(organization_owner_key(org.id), None)
    saved = await _remember(org, wide, "Office closes at six", user, subject="office")
    assert saved is not None

    with pytest.raises(runtime.ShareRefused, match="context:edit"):
        await runtime.correct(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[wide],
            statement="Office closes at five",
            author_user_id=user.id,
            effective_from=None,
            run_id=None,
            conversation_id=None,
            agent_id=None,
        )


async def test_an_owner_may_rewrite_what_the_organization_and_the_project_read(
    db: AsyncSession,
) -> None:
    user, org, agent, project, conversation = await _world(db)
    for scope in (
        ClaimScope(organization_owner_key(org.id), None),
        ClaimScope(project_owner_key(project.id), None),
    ):
        saved = await _remember(org, scope, "Launch is March", user, subject="launch")
        assert saved is not None

        fixed = await runtime.correct(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[scope],
            statement="Launch is April",
            author_user_id=user.id,
            effective_from=None,
            run_id=None,
            conversation_id=None,
            agent_id=None,
        )

        assert fixed is not None and fixed.statement == "Launch is April"


async def test_a_project_the_person_may_not_edit_or_that_is_gone_cannot_be_rewritten(
    db: AsyncSession,
) -> None:
    user, org, agent, project, conversation = await _world(db, role="viewer")
    stranger = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Bo")
    db.add(stranger)
    await db.flush()
    project.owner_user_id = stranger.id
    await db.flush()
    wide = ClaimScope(project_owner_key(project.id), None)
    saved = await _remember(org, wide, "Launch is March", user, subject="launch")
    assert saved is not None
    kwargs = {
        "organization_id": org.id,
        "claim_id": saved[0].id,
        "scopes": [wide],
        "statement": "x",
        "author_user_id": user.id,
        "effective_from": None,
        "run_id": None,
        "conversation_id": None,
        "agent_id": None,
    }

    with pytest.raises(runtime.ShareRefused, match="may not edit this project"):
        await runtime.correct(**kwargs)
    await db.delete(project)
    await db.flush()
    with pytest.raises(runtime.ShareRefused, match="not in a project"):
        await runtime.correct(**kwargs)


async def test_nobody_behind_the_run_may_rewrite_a_wide_claim(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    wide = ClaimScope(organization_owner_key(org.id), None)
    saved = await _remember(org, wide, "Office closes at six", user, subject="office")
    assert saved is not None

    with pytest.raises(runtime.ShareRefused, match="Nobody"):
        await runtime.correct(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[wide],
            statement="x",
            author_user_id=uuid.uuid4(),
            effective_from=None,
            run_id=None,
            conversation_id=None,
            agent_id=None,
        )


async def test_an_id_from_an_earlier_recall_cannot_correct_or_share_what_is_no_longer_live(
    db: AsyncSession,
) -> None:
    user, org, agent, project, conversation = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None
    stale_id = saved[0].id
    await runtime.correct(
        organization_id=org.id,
        claim_id=stale_id,
        scopes=[mine],
        statement="Launch is 5 March",
        author_user_id=user.id,
        effective_from=None,
        run_id=None,
        conversation_id=None,
        agent_id=None,
    )

    again = await runtime.correct(
        organization_id=org.id,
        claim_id=stale_id,
        scopes=[mine],
        statement="Launch is 9 March",
        author_user_id=user.id,
        effective_from=None,
        run_id=None,
        conversation_id=None,
        agent_id=None,
    )
    shared = await runtime.share(
        organization_id=org.id,
        claim_id=stale_id,
        scopes=[mine],
        to="organization",
        run_person=user.id,
        run_id=None,
        conversation_id=conversation.id,
    )

    assert again is None and shared is None
    live = await claim_repo.list_in_scopes(db, organization_id=org.id, scopes=[mine])
    assert [claim.statement for claim in live] == ["Launch is 5 March"]


async def test_sharing_to_the_same_scope_cannot_create_self_ancestry(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    wide = ClaimScope(organization_owner_key(org.id), None)
    saved = await _remember(org, wide, "Office closes at six", user, subject="office")
    assert saved is not None
    with pytest.raises(runtime.ShareRefused, match="already"):
        await runtime.share(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[wide],
            to="organization",
            run_person=user.id,
            run_id=None,
            conversation_id=conversation.id,
        )
    row = await claim_repo.get(db, organization_id=org.id, claim_id=saved[0].id)
    assert row is not None and row.derived_from == []


async def test_an_expired_claim_cannot_replace_or_republish_its_successor(db: AsyncSession) -> None:
    from datetime import timedelta

    user, org, agent, project, conversation = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Anna handles invoices", user)
    assert saved is not None
    row = await claim_repo.get(db, organization_id=org.id, claim_id=saved[0].id)
    assert row is not None
    row.effective_to = datetime.now(UTC) - timedelta(days=1)
    await db.flush()
    assert (
        await runtime.correct(
            organization_id=org.id,
            claim_id=row.id,
            scopes=[mine],
            statement="Piotr handles invoices",
            author_user_id=user.id,
            effective_from=None,
            run_id=None,
            conversation_id=None,
            agent_id=None,
        )
        is None
    )
    assert (
        await runtime.share(
            organization_id=org.id,
            claim_id=row.id,
            scopes=[mine],
            to="organization",
            run_person=user.id,
            run_id=None,
            conversation_id=conversation.id,
        )
        is None
    )


@pytest.mark.parametrize("operation", ["correct", "share"])
async def test_a_claim_conflict_after_admission_is_reported_to_the_agent(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    from unittest.mock import AsyncMock

    from app.core.exceptions import ConflictError

    user, org, agent, _, conversation = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Private fact", user)
    assert saved is not None
    monkeypatch.setattr(
        runtime._claims, operation, AsyncMock(side_effect=ConflictError(message="Claim changed"))
    )
    with pytest.raises(runtime.ShareRefused, match="Claim changed"):
        if operation == "correct":
            await runtime.correct(
                organization_id=org.id,
                claim_id=saved[0].id,
                scopes=[mine],
                statement="Correction",
                author_user_id=user.id,
                effective_from=None,
                run_id=None,
                conversation_id=None,
                agent_id=None,
            )
        else:
            await runtime.share(
                organization_id=org.id,
                claim_id=saved[0].id,
                scopes=[mine],
                to="organization",
                run_person=user.id,
                run_id=None,
                conversation_id=conversation.id,
            )


async def test_a_project_chat_recalls_the_projects_claims_and_none_of_the_persons(
    db: AsyncSession,
) -> None:
    from pydantic_ai import RunContext
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.usage import RunUsage

    from app.agents.audience import RunAudience
    from app.agents.capabilities.memory_files._toolset import MemoryToolset
    from app.agents.deps import AgentDeps

    user, org, agent, project, conversation = await _world(db)
    personal = ClaimScope(person_owner_key(user.id), None)
    shared = ClaimScope(project_owner_key(project.id), None)
    assert await _remember(org, personal, "Ada is on sick leave until Friday", user)
    assert await _remember(org, shared, "The launch slips to Friday", user, subject="launch")
    deps = AgentDeps(
        organization_id=org.id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        run_person=user.id,
        run_id=None,
        audience=RunAudience(user_id=user.id, shared_transcript=True),
    )
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage(), retry=0, max_retries=1)

    found = await MemoryToolset().recall(ctx, "Friday")

    assert "The launch slips to Friday" in found
    assert "sick leave" not in found


async def test_an_approval_card_reads_only_a_live_claim_the_run_may_read(db: AsyncSession) -> None:
    user, org, agent, *_ = await _world(db)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    theirs = ClaimScope(person_owner_key(uuid.uuid4()), agent.id)
    saved = await _remember(org, mine, "The Acme renewal is due in March", user, subject="acme")
    foreign = await _remember(org, theirs, "Acme is leaving", user, subject="acme")
    assert saved is not None and foreign is not None

    read = await runtime.claim_for_approval(
        organization_id=org.id, claim_id=saved[0].id, scopes=[mine]
    )
    assert read is not None and read.statement == "The Acme renewal is due in March"
    assert (
        await runtime.claim_for_approval(
            organization_id=org.id, claim_id=foreign[0].id, scopes=[mine]
        )
        is None
    )

    await runtime.correct(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[mine],
        statement="The Acme renewal is due in April",
        author_user_id=user.id,
        effective_from=None,
        run_id=None,
        conversation_id=None,
        agent_id=None,
    )
    assert (
        await runtime.claim_for_approval(
            organization_id=org.id, claim_id=saved[0].id, scopes=[mine]
        )
        is None
    )


async def test_a_correction_from_a_run_names_the_run_and_is_audited(db: AsyncSession) -> None:
    from sqlalchemy import select

    from app.db.models.audit_log import AppAdminAuditLog
    from app.db.models.memory_claim import MemoryClaim

    user, org, agent, project, conversation = await _world(db)
    wide = ClaimScope(organization_owner_key(org.id), None)
    saved = await _remember(org, wide, "Office closes at six", user, subject="office")
    assert saved is not None
    run_id = (await _run(db, org, agent, user)).id

    fixed = await runtime.correct(
        organization_id=org.id,
        claim_id=saved[0].id,
        scopes=[wide],
        statement="Office closes at five",
        author_user_id=user.id,
        effective_from=None,
        run_id=run_id,
        conversation_id=conversation.id,
        agent_id=agent.id,
    )

    assert fixed is not None and fixed.origin == "agent" and fixed.status == "current"
    stored = await db.get(MemoryClaim, fixed.id)
    assert stored is not None
    assert stored.source_run_id == run_id
    assert stored.source_conversation_id == conversation.id
    assert stored.supersedes_id == saved[0].id
    old = await db.get(MemoryClaim, saved[0].id)
    assert old is not None and old.status == "superseded"
    [entry] = (
        await db.scalars(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.organization_id == org.id,
                AppAdminAuditLog.action == "memory.claim.corrected",
            )
        )
    ).all()
    assert entry.actor_user_id == user.id
    assert entry.target_id == str(saved[0].id)
    assert entry.details == {
        "replacement": str(fixed.id),
        "scope": "org",
        "run_id": str(run_id),
        "agent_id": str(agent.id),
    }
    assert "Office" not in str(entry.details)


async def test_a_key_started_run_is_held_to_its_keys_scopes_not_the_owners_role(
    db: AsyncSession,
) -> None:
    """An owner's role holds context:edit; a key issued without it may not use it (#3893)."""
    user, org, agent, project, conversation = await _world(db)
    keyed = await _run(db, org, agent, user, key_scopes=[Perm.AGENTS_RUN.value])
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    wide = ClaimScope(organization_owner_key(org.id), None)
    private = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    public = await _remember(org, wide, "Office closes at six", user, subject="office")
    assert private is not None and public is not None

    with pytest.raises(runtime.ShareRefused, match="context:edit"):
        await runtime.correct(
            organization_id=org.id,
            claim_id=public[0].id,
            scopes=[wide],
            statement="Office closes at five",
            author_user_id=user.id,
            effective_from=None,
            run_id=keyed.id,
            conversation_id=None,
            agent_id=agent.id,
        )
    with pytest.raises(runtime.ShareRefused, match="context:edit"):
        await runtime.share(
            organization_id=org.id,
            claim_id=private[0].id,
            scopes=[mine],
            to="organization",
            run_person=user.id,
            run_id=keyed.id,
            conversation_id=conversation.id,
        )
    with pytest.raises(runtime.ShareRefused, match="may not edit this project"):
        await runtime.share(
            organization_id=org.id,
            claim_id=private[0].id,
            scopes=[mine],
            to="project",
            run_person=user.id,
            run_id=keyed.id,
            conversation_id=conversation.id,
        )
    [unchanged] = await claim_repo.list_in_scopes(
        db,
        organization_id=org.id,
        scopes=[wide, ClaimScope(project_owner_key(project.id), None)],
    )
    assert unchanged.id == public[0].id and unchanged.status == "current"


async def test_a_key_issued_for_the_permission_may_still_write_wide(db: AsyncSession) -> None:
    user, org, agent, project, conversation = await _world(db)
    keyed = await _run(
        db,
        org,
        agent,
        user,
        key_scopes=[Perm.CONTEXT_EDIT.value, Perm.PROJECTS_EDIT.value, "no:such-scope"],
    )
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    for to, scope in (("organization", "org"), ("project", "project")):
        shared = await runtime.share(
            organization_id=org.id,
            claim_id=saved[0].id,
            scopes=[mine],
            to=to,
            run_person=user.id,
            run_id=keyed.id,
            conversation_id=conversation.id,
        )
        assert shared is not None and shared.scope == scope


async def test_a_run_not_on_record_here_changes_nothing_wide(db: AsyncSession) -> None:
    """A run whose key we cannot read is one whose key we cannot honour."""
    user, org, agent, project, conversation = await _world(db)
    other_user, other_org, other_agent, *_ = await _world(db)
    elsewhere = await _run(db, other_org, other_agent, other_user)
    mine = ClaimScope(person_owner_key(user.id), agent.id)
    saved = await _remember(org, mine, "Launch is 3 March", user, conversation, subject="launch")
    assert saved is not None

    for run_id in (uuid.uuid4(), elsewhere.id):
        with pytest.raises(runtime.ShareRefused, match="not on record"):
            await runtime.share(
                organization_id=org.id,
                claim_id=saved[0].id,
                scopes=[mine],
                to="organization",
                run_person=user.id,
                run_id=run_id,
                conversation_id=conversation.id,
            )
