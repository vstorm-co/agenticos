"""Operational eval history stays available without exposing agent configuration."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent import Agent, AgentKind, AgentStatus
from app.db.models.eval_run import EvalRun
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.workflow import Workflow
from app.repositories import agent_repo, eval_run_repo, resource_grant_repo
from app.repositories import workflow as workflow_repo
from app.schemas.eval_run import EvalRunRead
from app.services import agent_registry
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.eval_run import EvalRunService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def caller() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OPERATOR,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.fixture
def agent(caller: Principal) -> Agent:
    return Agent(
        id=uuid4(),
        organization_id=caller.organization_id,
        owner_user_id=uuid4(),
        name="Shared agent",
        slug="shared-agent",
        visibility=Visibility.ORG,
        kind=AgentKind.AGENT,
        status=AgentStatus.PUBLISHED,
        draft_spec={"name": "Shared agent", "instructions": "Private instructions"},
    )


@pytest.fixture
def run(caller: Principal, agent: Agent) -> EvalRun:
    return EvalRun(
        id=uuid4(),
        organization_id=caller.organization_id,
        agent_id=agent.id,
        dataset_id=uuid4(),
        created_by_user_id=caller.user_id,
        proposal_check=None,
    )


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch, agent: Agent, run: EvalRun) -> EvalRunService:
    monkeypatch.setattr(agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    monkeypatch.setattr(eval_run_repo, "get", AsyncMock(return_value=run))
    result = EvalRunService(MagicMock())
    monkeypatch.setattr(result.datasets, "get", AsyncMock(return_value=MagicMock()))
    return result


async def test_chat_only_operator_can_read_their_eval_history(
    caller: Principal,
    agent: Agent,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    assert await service.registry.may_run(caller, agent)
    assert not await service.registry.may_view_configuration(caller, agent)
    assert await service._readable(caller, run.id) is run
    with pytest.raises(NotFoundError):
        await service.registry.get(caller, agent.id)


async def test_eval_history_still_requires_runs_view(
    caller: Principal,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    key = Principal(
        user_id=caller.user_id,
        organization_id=caller.organization_id,
        active_member_role=OrgRoleName.OPERATOR,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.AGENTS_VIEW, Perm.AGENTS_RUN}),
        deployment_admin_granted=False,
        api_key_id=uuid4(),
    )
    with pytest.raises(AuthorizationError):
        await service._readable(key, run.id)


async def test_eval_history_still_requires_agent_discovery(
    caller: Principal,
    agent: Agent,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    key = Principal(
        user_id=caller.user_id,
        organization_id=caller.organization_id,
        active_member_role=OrgRoleName.OPERATOR,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.RUNS_VIEW, Perm.AGENTS_RUN}),
        deployment_admin_granted=False,
        api_key_id=uuid4(),
    )
    with pytest.raises(NotFoundError):
        await service._readable(key, run.id)


async def test_eval_history_still_requires_dataset_access(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    monkeypatch.setattr(
        service.datasets,
        "get",
        AsyncMock(side_effect=NotFoundError(message="Dataset missing")),
    )
    with pytest.raises(NotFoundError):
        await service._readable(caller, run.id)


@pytest.fixture
def read(run: EvalRun) -> EvalRunRead:
    return EvalRunRead.model_validate(
        {
            "id": run.id,
            "agent_id": run.agent_id,
            "dataset_id": run.dataset_id,
            "dataset_name": "Questions",
            "dataset_version": 1,
            "environment_id": None,
            "status": "running",
            "purpose": "manual",
            "paired": False,
            "from_recordings": False,
            "live_reads": False,
            "reruns": 0,
            "estimate_usd": "0",
            "rerun_ceiling_usd": "0",
            "expected_usd": "0",
            "cost_usd": "0",
            "cost_is_partial": False,
            "attempts_done": 0,
            "attempts_total": 0,
            "cases": 0,
            "first_done": 0,
            "first_total": 0,
            "outcome": None,
            "routed_to_review": 0,
            "routed_replacing": 0,
            "error": None,
            "created_by_user_id": run.created_by_user_id,
            "created_at": datetime.now(UTC),
            "started_at": None,
            "ended_at": None,
            "arms": [
                {
                    "id": uuid4(),
                    "role": "candidate",
                    "position": 0,
                    "source": "draft",
                    "agent_version_id": None,
                    "version_number": None,
                    "model_profile_id": None,
                    "model_label": "Model",
                    "reused_from_arm_id": None,
                    "spec_hash": "recorded",
                    "by_tag": {},
                    "summary": {
                        "cases": 0,
                        "passed": 0,
                        "failed": 0,
                        "incomplete": 0,
                        "ungraded": 0,
                        "pass_rate": None,
                        "first_pass_rate": None,
                        "cost_usd": "0",
                        "cost_per_pass_usd": None,
                        "avg_tokens": None,
                        "p50_ms": None,
                        "p95_ms": None,
                    },
                }
            ],
        }
    )


async def test_operational_draft_run_read_does_not_inspect_current_private_draft(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    agent: Agent,
    run: EvalRun,
    service: EvalRunService,
    read: EvalRunRead,
) -> None:
    agent.draft_spec = {"not": "a valid spec"}
    monkeypatch.setattr(service, "_reads", AsyncMock(return_value=[read]))
    assert (await service.get(caller, run.id)).draft_changed is None


async def test_chat_only_creator_can_cancel_their_eval(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    run: EvalRun,
    service: EvalRunService,
    read: EvalRunRead,
) -> None:
    cancel = AsyncMock(return_value=False)
    monkeypatch.setattr(eval_run_repo, "cancel_live", cancel)
    monkeypatch.setattr(service, "_reads", AsyncMock(return_value=[read]))
    assert await service.cancel(caller, run.id) is read
    cancel.assert_awaited_once()


async def test_chat_only_caller_cannot_cancel_another_persons_eval(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    run.created_by_user_id = uuid4()
    cancel = AsyncMock()
    monkeypatch.setattr(eval_run_repo, "cancel_live", cancel)
    with pytest.raises(AuthorizationError):
        await service.cancel(caller, run.id)
    cancel.assert_not_awaited()


async def test_chat_only_caller_can_list_history_but_cannot_filter_by_current_draft(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    agent: Agent,
    service: EvalRunService,
) -> None:
    monkeypatch.setattr(eval_run_repo, "referenced_ids", AsyncMock(return_value=(set(), set())))
    monkeypatch.setattr(eval_run_repo, "datasets", AsyncMock(return_value={}))
    monkeypatch.setattr(eval_run_repo, "list_for_agent", AsyncMock(return_value=([], 0)))
    monkeypatch.setattr(service, "_reads", AsyncMock(return_value=[]))
    assert (await service.list_for_agent(caller, agent.id)).total == 0
    with pytest.raises(NotFoundError):
        await service.list_for_agent(caller, agent.id, draft="current")


@pytest.mark.parametrize("level", [GrantLevel.READ, GrantLevel.USE])
async def test_workflow_read_grant_preserves_inline_agent_configuration_access(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    agent: Agent,
    service: EvalRunService,
    level: GrantLevel,
) -> None:
    viewer = Principal(
        user_id=caller.user_id,
        organization_id=caller.organization_id,
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    workflow = Workflow(
        id=uuid4(),
        organization_id=caller.organization_id,
        owner_user_id=uuid4(),
        visibility=Visibility.PRIVATE,
    )
    agent.workflow_id = workflow.id
    monkeypatch.setattr(workflow_repo, "get", AsyncMock(return_value=workflow))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=level))
    assert await service.registry.may_view_configuration(viewer, agent)
    assert await service.registry.get(viewer, agent.id) is agent


async def test_edit_scoped_key_can_cancel_without_configuration_scope(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    run: EvalRun,
    service: EvalRunService,
    read: EvalRunRead,
) -> None:
    from app.repositories import organization_assistant as organization_assistant_repo

    key = Principal(
        user_id=caller.user_id,
        organization_id=caller.organization_id,
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.RUNS_VIEW, Perm.AGENTS_VIEW, Perm.AGENTS_EDIT}),
        deployment_admin_granted=False,
        api_key_id=uuid4(),
    )
    run.created_by_user_id = uuid4()
    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    cancel = AsyncMock(return_value=False)
    monkeypatch.setattr(eval_run_repo, "cancel_live", cancel)
    monkeypatch.setattr(service, "_reads", AsyncMock(return_value=[read]))
    assert await service.cancel(key, run.id) is read
    cancel.assert_awaited_once()


async def test_chat_only_history_reader_cannot_read_an_arm_spec(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    from app.db.models.eval_run import EvalRunArm

    arm = EvalRunArm(id=uuid4(), eval_run_id=run.id, spec={"instructions": "Private"})
    monkeypatch.setattr(eval_run_repo, "list_arms", AsyncMock(return_value=[arm]))
    with pytest.raises(AuthorizationError):
        await service.arm_spec(caller, run.id, arm.id)


async def test_archived_agent_keeps_operational_eval_history_but_not_public_discovery(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    agent: Agent,
    run: EvalRun,
    service: EvalRunService,
) -> None:
    agent.status = AgentStatus.ARCHIVED
    agent.avatar_url = "private/avatar.png"
    from app.repositories import organization_assistant_repo

    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    storage = MagicMock()
    storage.exists = AsyncMock(return_value=True)
    monkeypatch.setattr(agent_registry, "get_file_storage", lambda: storage)
    assert await service._readable(caller, run.id) is run
    with pytest.raises(NotFoundError):
        await service.registry.card(caller, agent.id)
    with pytest.raises(NotFoundError):
        await service.registry.avatar_path(caller, agent.id)


async def test_configuration_reader_can_still_discover_an_archived_agent(
    monkeypatch: pytest.MonkeyPatch,
    caller: Principal,
    agent: Agent,
    service: EvalRunService,
) -> None:
    agent.status = AgentStatus.ARCHIVED
    agent.owner_user_id = caller.user_id
    agent.avatar_url = "private/avatar.png"
    agent.categories, agent.tags = [], []
    monkeypatch.setattr(
        "app.services.agent_registry.organization_assistant_repo.for_agent",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(agent_repo, "published_starters", AsyncMock(return_value={}))
    from app.repositories import organization_assistant_repo

    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    storage = MagicMock()
    storage.exists = AsyncMock(return_value=True)
    monkeypatch.setattr(agent_registry, "get_file_storage", lambda: storage)
    assert (await service.registry.card(caller, agent.id)).can_view_configuration
    assert await service.registry.avatar_path(caller, agent.id) == agent.avatar_url
