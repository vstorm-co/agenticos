"""A session reads pinned, still-readable evidence without another model call."""

from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import Perm
from app.db.models.conversation import Message
from app.db.models.knowledge_gap import KnowledgeGapClassification
from app.repositories import knowledge_gap_repo
from app.services.improvement_pipeline import ImprovementPipelineService
from tests.integration.test_authoring import _clerk, _rated
from tests.integration.test_authoring import _environment as _environment
from tests.integration.test_improvement_pipeline import _started
from tests.integration.test_knowledge_gaps import _knowledge_base

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("_environment")]


@pytest.fixture(autouse=True)
def _serial_worker():
    def dropped(_db, coro, *, name):
        coro.close()

    with (
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 1),
        patch("app.services.notifications.spawn_after_commit", side_effect=dropped),
        patch("app.services.eval_suite.spawn_after_commit", side_effect=dropped),
    ):
        yield


async def test_evidence_uses_frozen_sources_and_redacts_credentials_in_every_text_field(db):
    ctx, agent, dataset, session = await _started(db)
    service = ImprovementPipelineService(db)
    original = await service.evidence(ctx, agent.id, run_id=session.id)
    assert len(original.items) == 1 and original.items[0].branch == "unknown"
    item = original.items[0]
    late = await _rated(db, ctx, agent, comment="A later problem")
    assert late.id not in {
        item.run_id for item in (await service.evidence(ctx, agent.id, run_id=session.id)).items
    }
    secret = "ghp_" + "k" * 36
    answer = await db.scalar(
        select(Message).where(Message.run_id == item.run_id, Message.role == "assistant")
    )
    answer.content = (
        f"Your credential: {secret}, postgres://app:Kanar3kDsn@db/app and "
        "https://x.test/feed?api_key=Kanar3kQuery&page=2"
    )
    await db.flush()
    preview = await service.evidence(ctx, agent.id, dataset_id=dataset.id)
    assert len(preview.items) == 2
    assert secret not in preview.model_dump_json()
    assert "Kanar3k" not in preview.model_dump_json()
    assert "[redacted:" in preview.model_dump_json()
    with pytest.raises(NotFoundError):
        await service.evidence(ctx, agent.id, run_id=uuid4())
    no_runs = replace(
        ctx, key_scopes=frozenset({Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION, Perm.DATASETS_RUN})
    )
    with pytest.raises(AuthorizationError, match="runs:view"):
        await service.evidence(no_runs, agent.id, run_id=session.id)
    from tests.integration.test_authoring import _owner

    outsider = await _owner(db)
    with pytest.raises(NotFoundError):
        await service.evidence(outsider, agent.id, run_id=session.id)
    assert (
        await knowledge_gap_repo.answers_for_runs(
            db, organization_id=outsider.organization_id, run_ids=[item.run_id]
        )
        == {}
    )
    assert (
        await knowledge_gap_repo.answers_for_runs(
            db, organization_id=ctx.organization_id, run_ids=[]
        )
        == {}
    )


@pytest.mark.parametrize(
    "signal,branch",
    [("answer", "missing_knowledge"), ("refused", "not_a_problem"), ("none", "agent")],
)
async def test_recorded_causes_are_shown_only_for_current_readable_bases(db, signal, branch):
    ctx, agent, _, session = await _started(db)
    kb = await _knowledge_base(db, ctx)
    agent.draft_spec = {**agent.draft_spec, "collection_ids": [str(kb.id)]}
    evidence = await ImprovementPipelineService(db).evidence(ctx, agent.id, run_id=session.id)
    message = await db.scalar(
        select(Message).where(
            Message.run_id == evidence.items[0].run_id, Message.role == "assistant"
        )
    )
    db.add(
        KnowledgeGapClassification(
            message_id=message.id,
            knowledge_base_id=kb.id,
            organization_id=ctx.organization_id,
            signal=signal,
            reason="Verified from the source",
        )
    )
    await db.flush()
    service = ImprovementPipelineService(db)
    item = (await service.evidence(ctx, agent.id, run_id=session.id)).items[0]
    assert item.branch == branch and item.reason == "Verified from the source"
    limited = replace(
        ctx,
        key_scopes=frozenset(
            {
                Perm.AGENTS_VIEW,
                Perm.AGENTS_CONFIGURATION,
                Perm.RUNS_VIEW,
                Perm.DATASETS_RUN,
                Perm.DATASETS_VIEW,
            }
        ),
    )
    hidden = (await service.evidence(limited, agent.id, run_id=session.id)).items[0]
    assert hidden.branch == "unknown" and hidden.reason is None


async def test_training_preview_preserves_the_run_reader_boundary(db):
    from app.core.permissions import OrgRoleName
    from app.db.models.dataset import Dataset, DatasetCase
    from app.schemas.dataset import DatasetCaseFromMessage, DatasetCaseUpdate, DatasetCreate
    from app.services.authoring_evidence import EvidenceService
    from app.services.dataset import DatasetService
    from app.services.eval_suite import EvalSuiteService
    from tests.integration.test_datasets import _rated_down_turn
    from tests.integration.test_eval_suites import (
        Model,
        _agent,
        _finish_runs,
        _member,
        _owner,
        _suite_data,
    )

    owner = await _owner(db)
    curator = await _member(db, owner, OrgRoleName.OWNER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="private training example"))
    _, answer = await _rated_down_turn(db, owner)
    case = await service.add_from_message(
        owner, dataset.id, DatasetCaseFromMessage(message_id=answer.id)
    )
    await service.update_case(
        owner,
        dataset.id,
        case.case_id,
        DatasetCaseUpdate(checks=[{"type": "contains", "value": "30 days"}]),
    )
    rows = list(await db.scalars(select(DatasetCase).where(DatasetCase.case_id == case.case_id)))
    for row in rows:
        row.improvement_partition = "train"
    agent, _ = await _agent(db, owner)
    stored = await db.get(Dataset, dataset.id)
    suite = await EvalSuiteService(db).create(owner, agent.id, _suite_data(stored))
    await EvalSuiteService(db).run_now(owner, agent.id, suite.id)
    await _finish_runs(db, Model(db, answer=lambda _: "90 days"))
    own, _ = await EvidenceService(db)._train(
        owner, agent.id, window_days=30, dataset_id=dataset.id
    )
    assert len(own) == 1 and own[0].prompt == case.input
    before_the_check, _ = await EvidenceService(db)._train(
        owner, agent.id, window_days=30, dataset_id=dataset.id, at=stored.created_at
    )
    assert before_the_check == []
    preview = await ImprovementPipelineService(db).evidence(
        curator, agent.id, dataset_id=dataset.id
    )
    assert preview.training_failures == 1 and preview.items[0].question == case.input
    assert preview.items[0].comments == []
    assert [(grade.scorer, grade.status) for grade in preview.items[0].grades] == [
        ("check", "fail")
    ]
    limited = replace(
        curator,
        key_scopes=frozenset(
            {Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION, Perm.DATASETS_RUN, Perm.DATASETS_VIEW}
        ),
    )
    with pytest.raises(AuthorizationError, match="runs:view"):
        await ImprovementPipelineService(db).evidence(limited, agent.id, dataset_id=dataset.id)

    # Even a reader with runs:view needs membership for a training example from a room.
    from app.db.models.conversation import Conversation
    from app.db.models.conversation_member import ConversationMember

    room = Conversation(
        organization_id=owner.organization_id, kind="room", visibility="private", title="Support"
    )
    db.add(room)
    await db.flush()
    for row in rows:
        row.from_room = True
        row.source_conversation_id = room.id
    db.add(
        ConversationMember(
            organization_id=owner.organization_id, user_id=owner.user_id, conversation_id=room.id
        )
    )
    await db.flush()
    visible, _ = await EvidenceService(db)._train(
        owner, agent.id, window_days=30, dataset_id=dataset.id
    )
    assert len(visible) == 1 and visible[0].source_room_ids == (room.id,)
    hidden, _ = await EvidenceService(db)._train(
        curator, agent.id, window_days=30, dataset_id=dataset.id
    )
    assert hidden == []


async def test_a_sessions_examples_are_read_only_for_the_agent_it_improves(db):
    from tests.integration.test_eval_suites import _agent

    ctx, agent, _, session = await _started(db)
    service = ImprovementPipelineService(db)
    [item] = (await service.evidence(ctx, agent.id, run_id=session.id)).items
    assert item.branch == "unknown"
    other, _ = await _agent(db, ctx)
    with pytest.raises(NotFoundError, match="session not found"):
        await service.evidence(ctx, other.id, run_id=session.id)


async def test_a_knowledge_document_set_aside_stays_aside_for_the_session(db):
    from app.db.models.knowledge_gap import KnowledgeGapTopic
    from app.schemas.improvement import TopicDeferral

    ctx, agent, _, session = await _started(db)
    kb = await _knowledge_base(db, ctx)
    topic = KnowledgeGapTopic(
        organization_id=ctx.organization_id,
        knowledge_base_id=kb.id,
        centroid=[0.1],
        embedding_model="m",
    )
    db.add(topic)
    await db.flush()
    service = ImprovementPipelineService(db)
    later = await service.defer_topic(
        ctx, agent.id, session.id, topic.id, TopicDeferral(later=True)
    )
    again = await service.defer_topic(
        ctx, agent.id, session.id, topic.id, TopicDeferral(later=True)
    )
    assert later.deferred_topic_ids == again.deferred_topic_ids == [topic.id]
    back = await service.defer_topic(
        ctx, agent.id, session.id, topic.id, TopicDeferral(later=False)
    )
    assert back.deferred_topic_ids == []
    with pytest.raises(NotFoundError, match="topic not found"):
        await service.defer_topic(ctx, agent.id, session.id, uuid4(), TopicDeferral(later=True))


@pytest.mark.security
async def test_another_organizations_session_is_not_read_by_its_id(db):
    """The Architect reads a session by its id alone; the id of another organization's
    session reads as missing."""
    mine, _, _, _ = await _started(db)
    _, _, _, theirs = await _started(db)

    with pytest.raises(NotFoundError, match="session not found"):
        await ImprovementPipelineService(db).read_session(mine, theirs.id)


@pytest.mark.security
async def test_another_organizations_topic_is_not_set_aside_for_a_session(db):
    from app.db.models.knowledge_gap import KnowledgeGapTopic
    from app.schemas.improvement import TopicDeferral

    ctx, agent, _, session = await _started(db)
    other, _, _, _ = await _started(db)
    kb = await _knowledge_base(db, other)
    topic = KnowledgeGapTopic(
        organization_id=other.organization_id,
        knowledge_base_id=kb.id,
        centroid=[0.1],
        embedding_model="m",
    )
    db.add(topic)
    await db.flush()
    service = ImprovementPipelineService(db)

    with pytest.raises(NotFoundError, match="topic not found"):
        await service.defer_topic(ctx, agent.id, session.id, topic.id, TopicDeferral(later=True))

    assert (await service.read(ctx, agent.id, session.id)).deferred_topic_ids == []


async def test_each_example_names_the_skills_its_run_used(db):
    from app.db.models.skill import Skill
    from app.repositories import skill_usage_repo
    from app.schemas.skill_usage import SkillUseRecord

    ctx, agent, _dataset, session = await _started(db)
    delegate = await _clerk(db, ctx)
    service = ImprovementPipelineService(db)
    [item] = (await service.evidence(ctx, agent.id, run_id=session.id)).items
    assert item.skills == []
    skills = [
        Skill(
            id=uuid4(),
            organization_id=ctx.organization_id,
            name=name,
            description=name,
            content=f"How {name} works",
            visibility="org",
        )
        for name in ("shipping", "refunds", "delegated")
    ]
    db.add_all(skills)
    await db.flush()
    await skill_usage_repo.record_uses(
        db,
        [SkillUseRecord(agent_id=agent.id, skill_id=skill.id, loaded=True) for skill in skills[:2]]
        # A delegate's use is the delegate's, not this agent's.
        + [SkillUseRecord(agent_id=delegate.id, skill_id=skills[2].id, loaded=True)],
        organization_id=ctx.organization_id,
        run_id=item.run_id,
        started_at=datetime.now(UTC),
    )

    [item] = (await service.evidence(ctx, agent.id, run_id=session.id)).items

    assert [skill.name for skill in item.skills] == ["refunds", "shipping"]
    no_skills = replace(
        ctx,
        key_scopes=frozenset(
            {
                Perm.AGENTS_VIEW,
                Perm.AGENTS_CONFIGURATION,
                Perm.RUNS_VIEW,
                Perm.DATASETS_VIEW,
                Perm.DATASETS_RUN,
            }
        ),
    )
    [item] = (await service.evidence(no_skills, agent.id, run_id=session.id)).items
    assert item.skills == []
    assert (
        await skill_usage_repo.skills_in_runs(
            db, organization_id=ctx.organization_id, agent_id=agent.id, run_ids=[]
        )
        == {}
    )
