from app.services.authz import Principal

"""The evals characterization matrix, `docs/plans/authz/m0/matrices/evals.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the rows the
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.
A case pinned `suspicious` asserts today's behaviour as well: the finding it
names is what is expected to change it, in a separate PR, together with the case.

No case reaches a model or the network: the model profile is resolved from a
stand-in, an eval run is planned and never queued, and a queued job is run with
its model-calling step replaced.
"""

import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import RunStatus, RunSurface
from app.db.models.case_generation import CaseOrigin, CaseProposal
from app.db.models.context import ContextFile
from app.db.models.context_proposal import ContextProposal
from app.db.models.dataset import Dataset, DatasetVersion
from app.db.models.eval_run import EvalRun
from app.db.models.improvement import ImprovementRun
from app.db.models.key_coverage_report import KeyCoverageReport
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.skill import Skill
from app.db.models.skill_check import CheckMode, CheckSource, CheckStatus, SearchSource, SkillCheck
from app.db.models.skill_proposal import ProposalStatus, SkillProposal
from app.repositories import (
    agent_environment_repo,
    agent_run_repo,
    authoring_repo,
    case_generation_repo,
    context_proposal_repo,
    conversation_repo,
    improvement_repo,
    oauth_repo,
    skill_check_repo,
    skill_improvement_repo,
)
from app.schemas.api_key import ApiKeyCreate
from app.schemas.dataset import DatasetCaseCreate, DatasetCreate
from app.schemas.eval_run import EvalRunRequest
from app.schemas.eval_suite import EvalSuiteCreate, EvalSuiteThreshold
from app.schemas.improvement import ImprovementRead, ImprovementStopRead
from app.schemas.notification import CriterionSources
from app.schemas.scoring import CaseVerdict, JudgeCreate
from app.schemas.skill_check import SkillTestSetStart
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import AgentRunnerService
from app.services.api_key import ApiKeyService
from app.services.authoring import AuthoringService
from app.services.authoring_evidence import EvidenceService
from app.services.authoring_worker import AuthoringRun, AuthoringWorker
from app.services.context_proposal import ContextProposalService
from app.services.dataset import DatasetService
from app.services.eval_run import EvalRunService
from app.services.eval_run_worker import EvalRunWorker
from app.services.eval_suite import EvalSuiteService
from app.services.improvement_pipeline import ImprovementPipelineService
from app.services.key_coverage import KeyCoverageService
from app.services.knowledge_gaps import KnowledgeGapService
from app.services.model_profile import ModelProfileService
from app.services.notification_center import NotificationCenterService
from app.services.scoring import ScoringService
from app.services.skill_check import SkillCheckService
from app.services.skill_improvement import SkillImprovementService
from app.services.skills import SkillService
from app.services.system_agent_runner import SystemAgentRunner
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome
from tests.integration.test_eval_suites import Model

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ORG, PRIVATE = Visibility.ORG, Visibility.PRIVATE

MATRIX = authz_matrix.load("evals")
SETUPS, case = authz_matrix.registry()

_NO_LONGER_RUNS = "Whoever started this eval may no longer run its agent or its dataset."


@pytest.fixture(autouse=True)
def _no_model():
    """No real model: a profile resolves to a label, and the improver's model check passes."""
    with (
        patch.object(SystemAgentRunner, "_require_model", new=AsyncMock()),
        patch.object(
            ModelProfileService,
            "resolve",
            new=AsyncMock(
                return_value=SimpleNamespace(
                    label="gpt-test",
                    model="gpt-test",
                    provider="openai",
                    credential=SimpleNamespace(
                        custom_pricing=None, exchange_rates={"USD": Decimal(1)}
                    ),
                )
            ),
        ),
        patch.object(AgentRegistryService, "validate_spec", new=AsyncMock()),
    ):
        yield


async def _dataset(w: World, owner: str = "P-OWNER", *, cases: int = 2) -> Dataset:
    """An org-visible dataset `owner` owns, with `cases` questions each checked for "30 days"."""
    ctx = await w.setup_ctx(owner)
    service = DatasetService(w.db)
    read = await service.create(
        ctx, DatasetCreate(name=f"refunds-{uuid.uuid4().hex[:6]}", visibility="org")
    )
    for index in range(cases):
        await service.add_case(
            ctx,
            read.id,
            DatasetCaseCreate(
                input=f"Question {index}", checks=[{"type": "contains", "value": "30 days"}]
            ),
        )
    stored = await w.db.get(Dataset, read.id)
    assert stored is not None
    return stored


async def _proposals(w: World, dataset: Dataset, *origins: CaseOrigin) -> None:
    """One drafted case waiting on `dataset` for each origin."""
    agent = await w.agent("P-OWNER", ORG)
    for origin in origins:
        generation = await case_generation_repo.create_generation(
            w.db,
            organization_id=w.org_a.id,
            dataset_id=dataset.id,
            agent_id=agent.id,
            requested_by_user_id=None,
            sources=[origin.value],
            requested_count=1,
        )
        await case_generation_repo.add_proposals(
            w.db,
            [
                CaseProposal(
                    id=uuid.uuid4(),
                    organization_id=w.org_a.id,
                    generation_id=generation.id,
                    dataset_id=dataset.id,
                    position=0,
                    origin=origin.value,
                    input=f"A drafted question from {origin.value}",
                    reference_answer="An answer.",
                )
            ],
        )


# R-096 AuthoringService._require_runs_view


async def _authoring_read(w: World, principal: str, agent_id: uuid.UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AuthoringService(w.db).for_agent(ctx, agent_id))


@case("M-EVL-001")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _authoring_read(w, "P-MEMBER", agent.id)


@case("M-EVL-002")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _authoring_read(w, "P-BUILDER", agent.id)


# R-107 EvalRunService._require_runs_view


async def _runs_of_agent(w: World, principal: str, agent_id: uuid.UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: EvalRunService(w.db).list_for_agent(ctx, agent_id))


@case("M-EVL-003")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _runs_of_agent(w, "P-MEMBER", agent.id)


@case("M-EVL-004")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    return await _runs_of_agent(w, "P-OPERATOR", agent.id)


# R-109 EvalSuiteService._require_runs_view


@case("M-EVL-005")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    ctx = await w.ctx("P-VIEWER")
    return await outcome(lambda: EvalSuiteService(w.db).list_for_agent(ctx, agent.id))


@case("M-EVL-006")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: EvalSuiteService(w.db).list_for_agent(ctx, agent.id))


# R-106 EvalRunService.plan runs:view floor


async def _plan(w: World, principal: str) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    dataset = await _dataset(w)
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: EvalRunService(w.db).plan(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    )


@case("M-EVL-007")
async def _(w: World) -> Outcome:
    return await _plan(w, "P-MEMBER")


@case("M-EVL-008")
async def _(w: World) -> Outcome:
    return await _plan(w, "P-OPERATOR")


# R-097 AuthoringService.waiting


async def _waiting(w: World, principal: str) -> Outcome:
    """Whether the dashboard counts a proposed new skill for `principal`."""
    agent = await w.agent("P-OWNER", ORG)
    request = await authoring_repo.create_request(
        w.db,
        organization_id=w.org_a.id,
        kind="improve",
        target="agent",
        agent_id=agent.id,
        skill_id=None,
        created_by_user_id=w.user("P-OWNER").id,
        estimate_usd=Decimal(0),
        window_days=30,
    )
    w.db.add(
        SkillProposal(
            organization_id=w.org_a.id,
            skill_id=None,
            agent_id=agent.id,
            authoring_request_id=request.id,
            name="returns",
            description="How returns work",
            content="Returns take 30 days.",
            status=ProposalStatus.PENDING.value,
        )
    )
    await w.db.flush()
    ctx = await w.ctx(principal)

    async def waiting() -> object:
        read = await AuthoringService(w.db).waiting(ctx)
        return read if read.skills else FILTERED_OUT

    return await outcome(waiting)


@case("M-EVL-009")
async def _(w: World) -> Outcome:
    return await _waiting(w, "P-VIEWER")


@case("M-EVL-010")
async def _(w: World) -> Outcome:
    return await _waiting(w, "P-BUILDER")


# R-099 EvidenceService.for_improvement


async def _session(
    w: World, *, agent_owner: str = "P-BUILDER", creator: str = "P-BUILDER"
) -> ImprovementRun:
    """A queued improvement session of an org-visible agent `agent_owner` owns, started by `creator`.

    Written as `ImprovementPipelineService.start` writes it, without the estimate and the
    evidence read that start pays for; the dataset is the organization-visible one P-OWNER owns.
    """
    agent = await w.agent(agent_owner, ORG)
    dataset = await _dataset(w)
    return await improvement_repo.create_run(
        w.db,
        organization_id=w.org_a.id,
        agent_id=agent.id,
        created_by_user_id=w.user(creator).id,
        created_by_api_key_id=None,
        base_version_id=agent.current_version_id,
        base_draft_hash="0" * 64,
        dataset_id=dataset.id,
        dataset_version=1,
        holdout_share=Decimal("0.5"),
        suite_id=None,
        suite_hash=None,
        scoring_hash="0" * 64,
        window_days=30,
        estimate_usd=Decimal(1),
        budget_usd=Decimal(5),
        max_iterations=1,
    )


async def _evidence(w: World, principal: str) -> Outcome:
    session = await _session(w)
    ctx = await w.ctx(principal)
    return await outcome(lambda: EvidenceService(w.db).for_improvement(ctx, session.id))


@case("M-EVL-011")
async def _(w: World) -> Outcome:
    return await _evidence(w, "P-MEMBER")


@case("M-EVL-012")
async def _(w: World) -> Outcome:
    return await _evidence(w, "P-BUILDER")


# R-101 AuthoringRun.execute, reached by the worker


def _sessions(w: World) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
    @asynccontextmanager
    async def session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    return session


async def _queued_authoring(w: World, *, demote: bool) -> Outcome:
    """The worker's run of an Improve P-BUILDER started, after their role is `demote`d or not."""
    agent = await w.agent("P-BUILDER", ORG)
    request = await authoring_repo.create_request(
        w.db,
        organization_id=w.org_a.id,
        kind="improve",
        target="agent",
        agent_id=agent.id,
        skill_id=None,
        created_by_user_id=w.user("P-BUILDER").id,
        estimate_usd=Decimal(0),
        window_days=30,
    )
    if demote:
        await w.set_role("P-BUILDER", OrgRoleName.VIEWER)
    w.acted_as.add("P-DEMOTED-MIDRUN" if demote else "P-BUILDER")
    with patch.object(AuthoringRun, "_improve_agent", new=AsyncMock()):
        await AuthoringWorker(request.id, w.org_a.id, sessions=_sessions(w)).run()
    stored = await authoring_repo.get_request(w.db, request.id, organization_id=w.org_a.id)
    assert stored is not None
    await w.db.refresh(stored)
    if stored.status == "failed":
        assert stored.error_code == "no_runs_view", stored.error_code
        return "authorization_error"
    # The improve step is replaced, so nothing finishes the request it was handed.
    assert stored.status == "running", stored.status
    return "allowed"


@case("M-EVL-013")
async def _(w: World) -> Outcome:
    return await _queued_authoring(w, demote=True)


@case("M-EVL-014")
async def _(w: World) -> Outcome:
    return await _queued_authoring(w, demote=False)


# R-108 EvalRunWorker._may_still_run


async def _queued_eval(w: World, *, demote: bool) -> Outcome:
    """The worker's run of an eval P-BUILDER started, after their role is `demote`d to Member or not.

    A Member still holds agents:run and datasets:run on the org-visible rows, so the
    runs:view the rebuilt context lost is the only condition `_may_still_run` can refuse on.
    """
    agent = await w.agent("P-OWNER", ORG)
    dataset = await _dataset(w)
    ctx = await w.setup_ctx("P-BUILDER")
    run = await EvalRunService(w.db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    if demote:
        await w.set_role("P-BUILDER", OrgRoleName.MEMBER)
    w.acted_as.add("P-DEMOTED-MIDRUN" if demote else "P-BUILDER")
    model = Model(w.db)

    async def execute(runner: AgentRunnerService, *args: Any, **kwargs: Any) -> Any:
        return await model.execute(runner, *args, **kwargs)

    with (
        patch.object(AgentRunnerService, "execute", new=execute),
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 1),
    ):
        await EvalRunWorker(run.id, w.org_a.id, sessions=_sessions(w), sleep=AsyncMock()).run()
    stored = await w.db.get(EvalRun, run.id)
    assert stored is not None
    await w.db.refresh(stored)
    if stored.status == "failed":
        assert stored.error == _NO_LONGER_RUNS, stored.error
        return "authorization_error"
    assert stored.status == "completed", stored.status
    return "allowed"


@case("M-EVL-015")
async def _(w: World) -> Outcome:
    return await _queued_eval(w, demote=True)


@case("M-EVL-016")
async def _(w: World) -> Outcome:
    return await _queued_eval(w, demote=False)


async def _queued_eval_by_key(w: World) -> Outcome:
    """The worker's run of an eval P-BUILDER started through their own full-access key.

    The run records the key, so the worker rebuilds its context through PrincipalService.for_job's
    key branch (context_for_key), not the starter's membership.
    """
    agent = await w.agent("P-OWNER", ORG)
    dataset = await _dataset(w)
    builder = await w.setup_ctx("P-BUILDER")
    keys = ApiKeyService(w.db)
    presets = {preset.id: preset.scopes for preset in keys.scope_catalog(builder).presets}
    created = await keys.create(
        builder, ApiKeyCreate(name="P-KEY-BUILDER-FULL", scopes=presets["full_access"])
    )
    ctx = await w.authenticate_key(created.key, as_principal="P-KEY-BUILDER-FULL")
    run = await EvalRunService(w.db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    admitted = await w.db.get(EvalRun, run.id)
    assert admitted is not None and admitted.created_by_api_key_id == created.id
    model = Model(w.db)

    async def execute(runner: AgentRunnerService, *args: Any, **kwargs: Any) -> Any:
        return await model.execute(runner, *args, **kwargs)

    with (
        patch.object(AgentRunnerService, "execute", new=execute),
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 1),
    ):
        await EvalRunWorker(run.id, w.org_a.id, sessions=_sessions(w), sleep=AsyncMock()).run()
    stored = await w.db.get(EvalRun, run.id)
    assert stored is not None
    await w.db.refresh(stored)
    assert stored.status == "completed", (stored.status, stored.error)
    return "allowed"


@case("M-EVL-067")
async def _(w: World) -> Outcome:
    return await _queued_eval_by_key(w)


# R-110 EvalSuiteService._editable, reached through POST /agents/{id}/eval-suites


async def _save_suite(w: World, who: str) -> Outcome:
    """P-BUILDER's own agent and an org-visible dataset: whoever saves holds every other condition."""
    agent = await w.agent("P-BUILDER", ORG)
    dataset = await _dataset(w)
    path = f"/agents/{agent.id}/eval-suites"
    body = {
        "name": f"nightly-{uuid.uuid4().hex[:6]}",
        "dataset_id": str(dataset.id),
        "threshold": {"min_pass_rate": 0.8},
    }
    if who == "P-KEY-INTERNAL":
        raw = await w.run_key("P-BUILDER")
        return await outcome(lambda: w.present(who, raw, "POST", path, json=body))
    if who == "P-IMPERSONATED":
        token = await w.impersonate(target="P-BUILDER")
        return await outcome(lambda: w.present(who, token, "POST", path, json=body))
    return await outcome(lambda: w.call(who, "POST", path, json=body))


@case("M-EVL-017")
async def _(w: World) -> Outcome:
    return await _save_suite(w, "P-BUILDER")


@case("M-EVL-018")
async def _(w: World) -> Outcome:
    return await _save_suite(w, "P-KEY-INTERNAL")


@case("M-EVL-019")
async def _(w: World) -> Outcome:
    return await _save_suite(w, "P-IMPERSONATED")


# R-418 PromotionGateService.may_override, reached through PATCH /agents/{id}/environments/{id}


async def _guard(w: World, who: str) -> Outcome:
    """Guard a staging environment of an agent `who`'s person owns with a suite P-ADMIN saved."""
    person = {"P-BUILDER": "P-BUILDER"}.get(who, "P-ADMIN")
    agent = await w.agent(person, ORG)
    dataset = await _dataset(w)
    admin = await w.setup_ctx("P-ADMIN")
    suite = await EvalSuiteService(w.db).create(
        admin,
        agent.id,
        EvalSuiteCreate(
            name=f"nightly-{uuid.uuid4().hex[:6]}",
            dataset_id=dataset.id,
            threshold=EvalSuiteThreshold(min_pass_rate=0.8),
        ),
    )
    version_id = agent.current_version_id
    assert version_id is not None
    environment = await agent_environment_repo.create(
        w.db,
        organization_id=w.org_a.id,
        agent_id=agent.id,
        name="staging",
        version_id=version_id,
        created_by_user_id=w.user(person).id,
    )
    path = f"/agents/{agent.id}/environments/{environment.id}"
    body = {"guard_suite_ids": [str(suite.id)]}
    if who == "P-KEY-INTERNAL":
        raw = await w.run_key("P-ADMIN")
        return await outcome(lambda: w.present(who, raw, "PATCH", path, json=body))
    if who == "P-IMPERSONATED":
        token = await w.impersonate(target="P-ADMIN")
        return await outcome(lambda: w.present(who, token, "PATCH", path, json=body))
    return await outcome(lambda: w.call(who, "PATCH", path, json=body))


@case("M-EVL-020")
async def _(w: World) -> Outcome:
    return await _guard(w, "P-ADMIN")


@case("M-EVL-021")
async def _(w: World) -> Outcome:
    return await _guard(w, "P-BUILDER")


@case("M-EVL-022")
async def _(w: World) -> Outcome:
    return await _guard(w, "P-KEY-INTERNAL")


@case("M-EVL-023")
async def _(w: World) -> Outcome:
    return await _guard(w, "P-IMPERSONATED")


# R-311 criterion_source_access, reached through the notification inbox


async def _criterion_notice(w: World, principal: str) -> Outcome:
    """Whether the inbox shows `principal` a finished improvement that names a dataset's criteria."""
    dataset = await _dataset(w)
    sources = CriterionSources(dataset_id=dataset.id, skill_ids=[]).model_dump(mode="json")
    user_id = w.user(principal).id

    def notice(summary: str, context: dict[str, Any]) -> Notification:
        return Notification(
            id=uuid.uuid4(),
            organization_id=w.org_a.id,
            recipient_user_id=user_id,
            event_type=NotificationEventType.IMPROVEMENT_FINISHED.value,
            occurrence_id=str(uuid.uuid4()),
            summary=summary,
            render_context=context,
            in_app_visible=True,
        )

    graded = notice(
        "Private rubric improved", {"criteria": [{"name": "r"}], "criterion_sources": sources}
    )
    coarse = notice("Improve finished", {})
    w.db.add_all([graded, coarse])
    await w.db.flush()
    ctx = await w.ctx(principal)

    async def inbox() -> object:
        rows, _, _ = await NotificationCenterService(w.db).list_inbox(ctx, after=None, limit=20)
        listed = {row.id for row in rows}
        assert coarse.id in listed, "the inbox left out its control row"
        return rows if graded.id in listed else FILTERED_OUT

    return await outcome(inbox)


@case("M-EVL-024")
async def _(w: World) -> Outcome:
    return await _criterion_notice(w, "P-MEMBER")


@case("M-EVL-025")
async def _(w: World) -> Outcome:
    return await _criterion_notice(w, "P-BUILDER")


# R-312 proposals_hidden_from


async def _pending_proposals(w: World, principal: str) -> Outcome:
    """Whether the proposals drafted from chats count on a dataset `principal` owns.

    The proposal drafted from the agent's instructions is the control: it counts for everyone.
    """
    dataset = await _dataset(w, principal)
    await _proposals(w, dataset, CaseOrigin.CONVERSATION, CaseOrigin.AGENT)
    ctx = await w.ctx(principal)

    async def read() -> object:
        answer = await DatasetService(w.db).read(ctx, dataset.id)
        assert answer.pending_proposals >= 1, (
            "the proposal from the agent's instructions is missing"
        )
        return answer if answer.pending_proposals == 2 else FILTERED_OUT

    return await outcome(read)


@case("M-EVL-026")
async def _(w: World) -> Outcome:
    return await _pending_proposals(w, "P-MEMBER")


@case("M-EVL-027")
async def _(w: World) -> Outcome:
    return await _pending_proposals(w, "P-BUILDER")


# R-313 _run_needs


async def _run_needs(w: World, principal: str, needs: list[str]) -> Outcome:
    dataset = await _dataset(w)
    ctx = await w.ctx(principal)

    async def read() -> object:
        answer = await DatasetService(w.db).read(ctx, dataset.id)
        assert answer.run_needs == needs, answer.run_needs
        return answer

    return await outcome(read)


@case("M-EVL-028")
async def _(w: World) -> Outcome:
    return await _run_needs(w, "P-MEMBER", ["runs:view"])


@case("M-EVL-029")
async def _(w: World) -> Outcome:
    return await _run_needs(w, "P-BUILDER", [])


# R-406 DatasetService.list_readable narrowed to what the caller may edit


async def _editable_listing(w: World, principal: str) -> Outcome:
    """Whether the editable listing shows P-OWNER's org-visible dataset, against `principal`'s own."""
    theirs = await _dataset(w, "P-OWNER")
    control = await _dataset(w, principal)
    ctx = await w.ctx(principal)

    async def listing() -> object:
        answer = await DatasetService(w.db).list_readable(ctx, editable=True, limit=100)
        listed = {item.id for item in answer.items}
        assert control.id in listed, "the listing left out its control row"
        return answer if theirs.id in listed else FILTERED_OUT

    return await outcome(listing)


@case("M-EVL-030")
async def _(w: World) -> Outcome:
    return await _editable_listing(w, "P-MEMBER")


@case("M-EVL-031")
async def _(w: World) -> Outcome:
    return await _editable_listing(w, "P-BUILDER")


# R-337 ScoringService.create_judge and R-224 SkillCheckService.create_test_set:
# the viewer's EDIT grant lets them past the row check, so only the second permission is left.


@case("M-EVL-032")
async def _(w: World) -> Outcome:
    dataset = await _dataset(w)
    await w.grant("dataset", dataset.id, "P-VIEWER", GrantLevel.EDIT)
    ctx = await w.ctx("P-VIEWER")
    return await outcome(
        lambda: ScoringService(w.db).create_judge(ctx, dataset.id, JudgeCreate(name="Refund judge"))
    )


@case("M-EVL-033")
async def _(w: World) -> Outcome:
    dataset = await _dataset(w)
    await w.grant("dataset", dataset.id, "P-BUILDER", GrantLevel.EDIT)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(
        lambda: ScoringService(w.db).create_judge(ctx, dataset.id, JudgeCreate(name="Refund judge"))
    )


async def _skill(w: World, owner: str = "P-OWNER") -> Skill:
    ctx = await w.setup_ctx(owner)
    return await SkillService(w.db).create(
        ctx,
        name=f"refunds-{uuid.uuid4().hex[:6]}",
        description="How refunds work.",
        content="v1 text",
        visibility=ORG,
    )


async def _test_set(w: World, principal: str) -> Outcome:
    skill = await _skill(w)
    await w.grant("skill", skill.id, principal, GrantLevel.EDIT)
    ctx = await w.ctx(principal)
    answer = await outcome(
        lambda: SkillCheckService(w.db).create_test_set(ctx, skill.id, SkillTestSetStart())
    )
    if answer == "authorization_error":
        # Later steps refuse the same caller too, but only after the dataset exists: the
        # explicit datasets:edit check is what leaves nothing behind.
        made = await w.db.scalar(select(Dataset.id).where(Dataset.skill_id == skill.id))
        assert made is None, "the refusal came after the test questions were created"
    return answer


@case("M-EVL-034")
async def _(w: World) -> Outcome:
    return await _test_set(w, "P-VIEWER")


@case("M-EVL-035")
async def _(w: World) -> Outcome:
    return await _test_set(w, "P-BUILDER")


# R-319 and R-322, a session read by someone who may or may not hold runs:view / edit the agent


async def _read_session(
    w: World, principal: str, *, agent_owner: str
) -> tuple[ImprovementRead | None, Outcome]:
    session = await _session(w, agent_owner=agent_owner, creator="P-BUILDER")
    ctx = await w.ctx(principal)
    read: list[ImprovementRead] = []

    async def go() -> object:
        read.append(await ImprovementPipelineService(w.db).read(ctx, session.agent_id, session.id))
        return read[0]

    answer = await outcome(go)
    return (read[0] if read else None), answer


@case("M-EVL-036")
async def _(w: World) -> Outcome:
    return (await _read_session(w, "P-MEMBER", agent_owner="P-MEMBER"))[1]


@case("M-EVL-037")
async def _(w: World) -> Outcome:
    return (await _read_session(w, "P-BUILDER", agent_owner="P-BUILDER"))[1]


@case("M-EVL-038")
async def _(w: World) -> Outcome:
    read, answer = await _read_session(w, "P-BUILDER", agent_owner="P-BUILDER")
    assert read is not None and read.can_restart
    return answer


@case("M-EVL-039")
async def _(w: World) -> Outcome:
    read, answer = await _read_session(w, "P-OPERATOR", agent_owner="P-OPERATOR")
    assert read is not None and not read.can_restart
    return answer


# R-320 ImprovementPipelineService.cancel


async def _cancel(
    w: World, principal: str, *, creator: str, agent_owner: str = "P-BUILDER"
) -> Outcome:
    session = await _session(w, agent_owner=agent_owner, creator=creator)
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: ImprovementPipelineService(w.db).cancel(ctx, session.agent_id, session.id)
    )


@case("M-EVL-040")
async def _(w: World) -> Outcome:
    return await _cancel(w, "P-BUILDER", creator="P-OWNER")


@case("M-EVL-041")
async def _(w: World) -> Outcome:
    return await _cancel(w, "P-ADMIN", creator="P-BUILDER")


@case("M-EVL-042")
async def _(w: World) -> Outcome:
    return await _cancel(w, "P-BUILDER", creator="P-BUILDER")


@case("M-EVL-043")
async def _(w: World) -> Outcome:
    session = await _session(w, agent_owner="P-MEMBER", creator="P-MEMBER")
    ctx = await w.ctx("P-MEMBER")

    async def cancel() -> object:
        stopped = await ImprovementPipelineService(w.db).cancel(ctx, session.agent_id, session.id)
        assert isinstance(stopped, ImprovementStopRead), (
            "a caller without runs:view reads more than the status"
        )
        return stopped

    return await outcome(cancel)


# R-223 SkillImprovementService.cancel


async def _skill_session(w: World, principal: str, *, creator: str) -> Outcome:
    skill = await _skill(w)
    assert skill.latest_version_id is not None
    session = await skill_improvement_repo.create_run(
        w.db,
        organization_id=w.org_a.id,
        skill_id=skill.id,
        fork_id=None,
        base_version_id=skill.latest_version_id,
        created_by_user_id=w.user(creator).id,
        created_by_api_key_id=None,
        window_days=30,
        max_iterations=1,
        estimate_usd=Decimal(1),
        budget_usd=Decimal(5),
        seed=None,
    )
    await skill_improvement_repo.create_iteration(
        w.db, organization_id=w.org_a.id, run_id=session.id, number=1, note=None
    )
    ctx = await w.ctx(principal)
    return await outcome(lambda: SkillImprovementService(w.db).cancel(ctx, skill.id, session.id))


@case("M-EVL-044")
async def _(w: World) -> Outcome:
    return await _skill_session(w, "P-BUILDER", creator="P-OWNER")


@case("M-EVL-045")
async def _(w: World) -> Outcome:
    return await _skill_session(w, "P-ADMIN", creator="P-OWNER")


@case("M-EVL-046")
async def _(w: World) -> Outcome:
    return await _skill_session(w, "P-BUILDER", creator="P-BUILDER")


# R-410 ScoringService._answer_access, reached through a person's verdict on an eval run's answer


async def _eval_verdict(w: World, principal: str) -> Outcome:
    """`principal` decides on the score an eval run gave, over a dataset they own.

    The answering agent is P-OWNER's org-visible one, which every principal here may
    view, so runs:view is the one condition a caller can fail.
    """
    owner = await w.setup_ctx("P-OWNER")
    ctx_setup = await w.setup_ctx(principal)
    datasets = DatasetService(w.db)
    dataset = await datasets.create(
        ctx_setup, DatasetCreate(name=f"refunds-{uuid.uuid4().hex[:6]}", visibility="org")
    )
    added = await datasets.add_case(
        ctx_setup,
        dataset.id,
        DatasetCaseCreate(input="Question", checks=[{"type": "contains", "value": "30 days"}]),
    )
    row = await w.db.get(Dataset, dataset.id)
    assert row is not None
    agent = await w.agent("P-OWNER", ORG)
    conversation = await conversation_repo.create_conversation(
        w.db, organization_id=w.org_a.id, user_id=owner.user_id
    )
    started = datetime.now(UTC) - timedelta(seconds=3)
    run = await agent_run_repo.create_run(
        w.db,
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=owner.user_id,
        conversation_id=conversation.id,
        surface=RunSurface.EVAL.value,
        model_label="gpt-test",
        started_at=started,
    )
    run = await agent_run_repo.finish_run(
        w.db,
        run=run,
        status=RunStatus.COMPLETED.value,
        input_tokens=10,
        output_tokens=5,
        cost_usd=Decimal("0.001"),
        cost_is_partial=False,
        ended_at=started + timedelta(seconds=1),
    )
    await conversation_repo.create_message(
        w.db,
        conversation_id=conversation.id,
        role="assistant",
        content="You have 30 days.",
        agent_id=agent.id,
        run_id=run.id,
    )
    version = await w.db.scalar(
        select(DatasetVersion)
        .where(DatasetVersion.dataset_id == dataset.id)
        .order_by(DatasetVersion.number.desc())
    )
    assert version is not None
    eval_run = EvalRun(
        organization_id=w.org_a.id,
        agent_id=agent.id,
        dataset_id=dataset.id,
        dataset_version_id=version.id,
        status="completed",
        purpose="manual",
        scoring={},
        scoring_hash="",
        estimate_usd=Decimal(0),
    )
    w.db.add(eval_run)
    await w.db.flush()
    scoring = ScoringService(w.db)
    score = await scoring.score_case(
        owner,
        dataset=row,
        case=await datasets.case_at(owner, row, added.case_id),
        answer=await scoring.answer_of(owner, run.id),
        enqueue_review=False,
        eval_run_id=eval_run.id,
    )
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: ScoringService(w.db).set_verdict(
            ctx, dataset.id, score.id, CaseVerdict(passed=True)
        )
    )


@case("M-EVL-047")
async def _(w: World) -> Outcome:
    return await _eval_verdict(w, "P-MEMBER")


@case("M-EVL-048")
async def _(w: World) -> Outcome:
    return await _eval_verdict(w, "P-BUILDER")


# R-212 ContextProposalService._get and R-335 proposal_reach.reached


async def _context_proposal(w: World, *agents: Agent) -> ContextProposal:
    """A pending change to an org-visible context file, which every one of `agents` serves."""
    file = ContextFile(
        organization_id=w.org_a.id,
        owner_user_id=w.user("P-OWNER").id,
        visibility="org",
        name=f"returns-{uuid.uuid4().hex[:6]}",
        description="Returns",
        content="Returns take 90 days.",
        mode="inject",
    )
    w.db.add(file)
    await w.db.flush()
    for agent in agents:
        version = await w.db.get(AgentVersion, agent.current_version_id)
        assert version is not None
        version.spec = {**version.spec, "context_ids": [str(file.id)]}
        await agent_environment_repo.create(
            w.db,
            organization_id=w.org_a.id,
            agent_id=agent.id,
            name="production",
            version_id=version.id,
            is_default=True,
            created_by_user_id=agent.owner_user_id,
        )
    return await context_proposal_repo.create(
        w.db,
        organization_id=w.org_a.id,
        context_id=file.id,
        values={
            "base_updated_at": file.updated_at,
            "content": "Returns take 30 days.",
            "description": "Returns",
            "rationale": "Rated down answers say 30 days.",
            "expected_effect": "Answers say 30 days.",
        },
    )


async def _read_proposal(w: World, principal: str) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    proposal = await _context_proposal(w, agent)
    ctx = await w.ctx(principal)
    return await outcome(lambda: ContextProposalService(w.db).read(ctx, proposal.id))


@case("M-EVL-049")
async def _(w: World) -> Outcome:
    return await _read_proposal(w, "P-MEMBER")


@case("M-EVL-050")
async def _(w: World) -> Outcome:
    return await _read_proposal(w, "P-BUILDER")


async def _reach(w: World, principal: str) -> Outcome:
    """Whether the proposal's reach names P-OWNER's agent for `principal`, against an agent of theirs."""
    theirs = await w.agent(principal, ORG)
    others = await w.agent("P-OWNER", ORG)
    proposal = await _context_proposal(w, theirs, others)
    ctx = await w.ctx(principal)

    async def read() -> object:
        answer = await ContextProposalService(w.db).read(ctx, proposal.id)
        named = {item.id for item in answer.reaches}
        assert theirs.id in named, "the reach left out the reader's own agent"
        return answer if others.id in named else FILTERED_OUT

    return await outcome(read)


@case("M-EVL-051")
async def _(w: World) -> Outcome:
    return await _reach(w, "P-OPERATOR")


@case("M-EVL-052")
async def _(w: World) -> Outcome:
    return await _reach(w, "P-BUILDER")


# R-230 knowledge gaps and R-231 their model-backed work


async def _knowledge_base(w: World, owner: str) -> KnowledgeBase:
    kb = KnowledgeBase(
        organization_id=w.org_a.id,
        owner_user_id=w.user(owner).id,
        name=f"faq-{uuid.uuid4().hex[:6]}",
        scope="org",
        collection_name=f"kb_faq_{uuid.uuid4().hex[:8]}",
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        embedding_provider="openrouter",
        visibility="org",
    )
    w.db.add(kb)
    await w.db.flush()
    return kb


async def _gaps(w: World, principal: str) -> Outcome:
    kb = await _knowledge_base(w, "P-OWNER")
    ctx = await w.ctx(principal)
    return await outcome(lambda: KnowledgeGapService(w.db).list_for_knowledge_base(ctx, kb.id))


@case("M-EVL-053")
async def _(w: World) -> Outcome:
    return await _gaps(w, "P-MEMBER")


@case("M-EVL-054")
async def _(w: World) -> Outcome:
    return await _gaps(w, "P-BUILDER")


async def _classify(w: World, who: str) -> Outcome:
    """Check P-BUILDER's own knowledge base; the classifier's readiness is replaced, no model runs."""
    kb = await _knowledge_base(w, "P-BUILDER")
    path = f"/knowledge-gaps/collections/{kb.id}/classify"
    with patch.object(SystemAgentRunner, "require_runnable", new=AsyncMock()):
        if who == "P-IMPERSONATED":
            token = await w.impersonate(target="P-BUILDER")
            return await outcome(lambda: w.present(who, token, "POST", path))
        return await outcome(lambda: w.call(who, "POST", path))


@case("M-EVL-055")
async def _(w: World) -> Outcome:
    return await _classify(w, "P-BUILDER")


@case("M-EVL-056")
async def _(w: World) -> Outcome:
    return await _classify(w, "P-IMPERSONATED")


# R-323 KeyCoverageService._read


async def _coverage(w: World, principal: str) -> Outcome:
    """Whether a coverage report shows `principal` a key that no readable case of the dataset names.

    The key of a case in the dataset is the control: every reader of the dataset sees it.
    """
    dataset = await _dataset(w, cases=0)
    owner = await w.setup_ctx("P-OWNER")
    await DatasetService(w.db).add_case(
        owner,
        dataset.id,
        DatasetCaseCreate(
            input="Write the invoice",
            checks=[{"type": "keys", "keys": [{"key": "Invoice number", "value": "INV-7731"}]}],
        ),
    )
    agent = await w.agent(principal, PRIVATE)
    await w.db.refresh(dataset)
    w.db.add(
        KeyCoverageReport(
            organization_id=w.org_a.id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            dataset_id=dataset.id,
            dataset_version=dataset.latest_version,
            status="ready",
            items=[
                {"key": "Invoice number", "verdict": "covered", "sources": [], "why": None},
                {"key": "Total", "verdict": "not_covered", "sources": [], "why": None},
            ],
        )
    )
    await w.db.flush()
    ctx = await w.ctx(principal)

    async def read() -> object:
        answer = await KeyCoverageService(w.db).get(ctx, dataset.id, agent.id)
        shown = {item.key for item in answer.items}
        assert "Invoice number" in shown, "the report left out its control item"
        return answer if "Total" in shown else FILTERED_OUT

    return await outcome(read)


@case("M-EVL-057")
async def _(w: World) -> Outcome:
    return await _coverage(w, "P-MEMBER")


@case("M-EVL-058")
async def _(w: World) -> Outcome:
    return await _coverage(w, "P-BUILDER")


# R-321 ImprovementPipelineService._read: who acted is named only for a reader of the member directory


async def _oauth_token(w: World, scopes: list[Perm]) -> str:
    """An OAuth access token for P-BUILDER holding exactly `scopes` (the MCP surface)."""
    client = await oauth_repo.create_client(
        w.db, client_id=f"client-{uuid.uuid4().hex[:6]}", info={"client_name": "Claude"}
    )
    grant = await oauth_repo.create_grant(
        w.db,
        client_id=client.client_id,
        user_id=w.user("P-BUILDER").id,
        organization_id=w.org_a.id,
        scopes=[scope.value for scope in scopes],
    )
    return await ApiKeyService(w.db).issue_for_grant(
        grant_id=grant.id,
        organization_id=w.org_a.id,
        user_id=w.user("P-BUILDER").id,
        client_name="Claude",
        scopes=[scope.value for scope in scopes],
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


async def _timeline(w: World, scopes: list[Perm]) -> Outcome:
    """Whether the session timeline names the person who stopped it, read through an OAuth access token.

    The token (the MCP surface, admitted on this assistant route) holds exactly `scopes`
    of P-BUILDER's permissions, so members:view is the one thing that differs.
    """
    session = await _session(w)
    builder = await w.setup_ctx("P-BUILDER")
    await ImprovementPipelineService(w.db).cancel(builder, session.agent_id, session.id)
    raw = await _oauth_token(w, scopes)

    async def read() -> object:
        response = await w.present(
            "P-KEY-OAUTH-SCOPED", raw, "GET", f"/improvements/{session.id}", org=None
        )
        assert response.is_success, response.text
        stopped = [e for e in response.json()["timeline"] if e["actor_user_id"] is not None]
        assert stopped, "the timeline holds no event with an actor"
        return response if all(e["actor_name"] for e in stopped) else FILTERED_OUT

    return await outcome(read)


_SESSION_READER = [Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION, Perm.RUNS_VIEW]


@case("M-EVL-059")
async def _(w: World) -> Outcome:
    return await _timeline(w, _SESSION_READER)


@case("M-EVL-060")
async def _(w: World) -> Outcome:
    return await _timeline(w, [*_SESSION_READER, Perm.MEMBERS_VIEW])


# R-222 SkillImprovementService._without_eval_answers: eval answers need datasets:view at scope ALL


async def _skill_evidence(w: World, scopes: list[Perm]) -> Outcome:
    """Whether a skill session's evidence quotes an eval answer, read through an OAuth token.

    The session's analysis report quotes two runs of an org-visible agent, one chat answer
    and one eval answer. The token (admitted on this assistant route) holds exactly `scopes`,
    so datasets:view is the one thing that differs between the cases.
    """
    skill = await _skill(w)
    assert skill.latest_version_id is not None
    session = await skill_improvement_repo.create_run(
        w.db,
        organization_id=w.org_a.id,
        skill_id=skill.id,
        fork_id=None,
        base_version_id=skill.latest_version_id,
        created_by_user_id=w.user("P-BUILDER").id,
        created_by_api_key_id=None,
        window_days=30,
        max_iterations=1,
        estimate_usd=Decimal(1),
        budget_usd=Decimal(5),
        seed=None,
    )
    agent = await w.agent("P-OWNER", ORG)
    runs = {}
    for surface in (RunSurface.WEB, RunSurface.EVAL):
        runs[surface] = await agent_run_repo.create_run(
            w.db,
            organization_id=w.org_a.id,
            agent_id=agent.id,
            agent_version_id=None,
            user_id=w.user("P-OWNER").id,
            conversation_id=None,
            surface=surface.value,
            model_label="gpt-test",
            started_at=datetime.now(UTC),
        )
    request = await authoring_repo.create_request(
        w.db,
        organization_id=w.org_a.id,
        kind="improve",
        target="skill",
        agent_id=None,
        skill_id=skill.id,
        created_by_user_id=w.user("P-BUILDER").id,
        estimate_usd=Decimal(0),
        window_days=30,
        skill_improvement_run_id=session.id,
    )
    request.report = {
        "problems": [
            {
                "cause": "skill",
                "title": "Refund window",
                "summary": "The answer misstates the window.",
                "run_ids": [str(run.id) for run in runs.values()],
                "evidence": [
                    {"run_id": str(runs[RunSurface.WEB].id), "quote": "chat answer"},
                    {"run_id": str(runs[RunSurface.EVAL].id), "quote": "eval answer"},
                ],
            }
        ]
    }
    session.analysis_request_id = request.id
    await w.db.flush()
    path = f"/skills/{skill.id}/improvements/{session.id}/evidence"
    token = await _oauth_token(w, scopes)
    control = await _oauth_token(w, [*_SKILL_EVIDENCE_READER, Perm.DATASETS_VIEW])

    async def quoted(raw: str) -> list[str]:
        response = await w.present("P-KEY-OAUTH-SCOPED", raw, "GET", path, org=None)
        assert response.is_success, response.text
        return [e["quote"] for p in response.json()["problems"] for e in p["examples"]]

    async def read() -> object:
        assert "eval answer" in await quoted(control), (
            "the eval answer is not shown to a dataset reader"
        )
        shown = await quoted(token)
        assert "chat answer" in shown, "the chat answer was filtered with the eval answer"
        return shown if "eval answer" in shown else FILTERED_OUT

    return await outcome(read)


_SKILL_EVIDENCE_READER = [Perm.AGENTS_VIEW, Perm.SKILLS_VIEW, Perm.RUNS_VIEW]


@case("M-EVL-061")
async def _(w: World) -> Outcome:
    return await _skill_evidence(w, _SKILL_EVIDENCE_READER)


@case("M-EVL-062")
async def _(w: World) -> Outcome:
    return await _skill_evidence(w, [*_SKILL_EVIDENCE_READER, Perm.DATASETS_VIEW])


# R-243 may_read_text: a skill search's text is read with every gate of starting the search

_SEARCH_READER = [
    Perm.RUNS_VIEW,
    Perm.SKILLS_VIEW,
    Perm.SKILLS_EDIT,
    Perm.AGENTS_VIEW,
    Perm.AGENTS_RUN,
    Perm.DATASETS_VIEW,
    Perm.DATASETS_RUN,
]


async def _skill_check(
    w: World, skill: Skill, content: str, source: SearchSource | None
) -> SkillCheck:
    assert skill.latest_version_id is not None
    return await skill_check_repo.create(
        w.db,
        organization_id=w.org_a.id,
        check=SkillCheck(
            skill_id=skill.id,
            base_version_id=skill.latest_version_id,
            candidate_description="How refunds work.",
            candidate_content=content,
            candidate_hash="c" * 64,
            description_changed=False,
            mode=CheckMode.QUICK.value,
            source=CheckSource.SESSION.value,
            search_source=source,
            status=CheckStatus.RUNNING.value,
            expected_usd=Decimal(0),
            at_most_usd=Decimal(0),
        ),
    )


async def _search_text(w: World, ctx: Principal) -> Outcome:
    """Whether `ctx` reads the text a skill search wrote into a check, against a text it may always read."""
    skill = await _skill(w)
    agent = await w.agent("P-OWNER", ORG)
    dataset = await _dataset(w)
    source = SearchSource(agent_id=str(agent.id), dataset_id=str(dataset.id))
    searched = await _skill_check(w, skill, "written from the dataset", source)
    plain = await _skill_check(w, skill, "written by a person", None)

    async def read() -> object:
        service = SkillCheckService(w.db)
        control = await service.read(ctx, skill.id, plain.id)
        assert control.candidate.content == "written by a person" and not control.text_hidden
        shown = await service.read(ctx, skill.id, searched.id)
        assert shown.text_hidden == (shown.candidate.content == "")
        return shown if not shown.text_hidden else FILTERED_OUT

    return await outcome(read)


async def _narrow_search_reader(w: World, *scopes: Perm) -> Principal:
    """The context of a key P-ADMIN issues for `scopes`, as the key authenticates."""
    keys = ApiKeyService(w.db)
    created = await keys.create(
        await w.setup_ctx("P-ADMIN"), ApiKeyCreate(name="search-reader", scopes=list(scopes))
    )
    w.acted_as.add("P-KEY-NARROW")
    return (await keys.authenticate(created.key)).context


@case("M-EVL-063")
async def _(w: World) -> Outcome:
    return await _search_text(w, await w.ctx("P-OPERATOR"))


@case("M-EVL-064")
async def _(w: World) -> Outcome:
    return await _search_text(w, await w.ctx("P-BUILDER"))


@case("M-EVL-065")
async def _(w: World) -> Outcome:
    scopes = [perm for perm in _SEARCH_READER if perm is not Perm.AGENTS_RUN]
    return await _search_text(w, await _narrow_search_reader(w, *scopes))


@case("M-EVL-066")
async def _(w: World) -> Outcome:
    scopes = [perm for perm in _SEARCH_READER if perm is not Perm.DATASETS_RUN]
    return await _search_text(w, await _narrow_search_reader(w, *scopes))


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_evals_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in evals.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
