"""A queued check reads other people's answers only while its starter may still do so."""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.core.permissions import OrgRoleName
from app.db.models.background_job import BackgroundJob
from app.db.models.knowledge_gap import KnowledgeGapClassification
from app.db.models.resource_grant import GrantLevel
from app.repositories import resource_grant_repo
from app.services.access import COLLECTION
from app.services.knowledge_gaps import KnowledgeGapService
from app.services.system_agent_runner import SystemAgentRunner
from app.worker.jobs import CLASSIFY_GAPS, ClassifyGaps
from app.worker.tasks import knowledge_gap_tasks
from tests.integration.authz_world import World
from tests.integration.test_authoring import _sessions
from tests.integration.test_knowledge_gap_signals import (
    _asked,
    _classifier,
    _classifier_run,
    _request_facts,
)
from tests.integration.test_knowledge_gaps import _agent, _embedding, _knowledge_base, _searched

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.mark.parametrize("change", ["unchanged", "demoted", "removed", "edit_grant_revoked"])
async def test_worker_rechecks_the_starters_authority_after_enqueue(
    authz_world: World, change: str
) -> None:
    w = authz_world
    owner = await w.setup_ctx("P-OWNER")
    kb = await _knowledge_base(w.db, owner)
    agent = await _agent(w.db, owner)
    run, answer = await _asked(w.db, owner, agent, question="Parking?", answer="I don't know.")
    await _searched(w.db, owner, run, kb, query="parking", top_similarity=0.9)

    # This role can read everyone's runs, and the grant lets it edit this KB.
    # The account is also an app admin, which must not confer either right on the job.
    starter = "P-APP-ADMIN-MEMBER"
    await w.set_role(starter, OrgRoleName.OPERATOR)
    await w.grant(COLLECTION.key, kb.id, starter, GrantLevel.EDIT)
    ctx = await w.ctx(starter)
    classifier_run = await _classifier_run(w.db, ctx, agent)
    with patch.object(SystemAgentRunner, "require_runnable", new=AsyncMock()):
        await KnowledgeGapService(w.db).classify(await _request_facts(w.db, ctx), kb.id)
    payloads = await w.db.scalars(
        select(BackgroundJob.payload).where(
            BackgroundJob.organization_id == ctx.organization_id,
            BackgroundJob.kind == CLASSIFY_GAPS.kind,
        )
    )
    job = ClassifyGaps.model_validate(payloads.one())
    assert job.user_id == ctx.subject_id
    [kb_id] = job.knowledge_base_ids
    assert kb_id == kb.id

    if change == "demoted":
        await w.set_role(starter, OrgRoleName.VIEWER)
    elif change == "removed":
        await w.remove(starter)
    elif change == "edit_grant_revoked":
        assert await resource_grant_repo.revoke(
            w.db,
            organization_id=ctx.organization_id,
            subject_user_id=ctx.subject_id,
            resource_type=COLLECTION.key,
            resource_id=kb.id,
        )

    with (
        patch.object(knowledge_gap_tasks, "get_worker_db_context", _sessions(w.db)),
        patch.object(
            knowledge_gap_tasks.change_feed, "publish_knowledge_gaps_grouped", AsyncMock()
        ),
        _embedding(),
        _classifier(classifier_run) as model,
    ):
        misses = await knowledge_gap_tasks._classify(job, kb_id)

    verdict = await w.db.get(KnowledgeGapClassification, (answer.id, kb_id))
    if change == "unchanged":
        from app.services.authz import PrincipalService

        model.assert_awaited_once()
        acting = model.await_args.args[0]
        assert (acting.user_id, acting.active_member_role, acting.execution) == (
            ctx.subject_id,
            OrgRoleName.OPERATOR.value,
            "job",
        )
        # Account-admin may be a fact; deferred execution refuses bypass.
        assert acting.account_is_app_admin is True
        assert PrincipalService.app_admin_bypass_for(acting) is False
        assert misses == 1
        assert verdict is not None and verdict.signal == "answer"
    else:
        model.assert_not_awaited()
        assert misses == 0
        assert verdict is None
