"""Declaring, offering, restoring and starting an App's agent action, without a database (#3898).

The workflow half of each of these runs on real rows in
`tests/integration/test_artifact_actions.py`; these pin what an agent adds: it is one of
the publishing agent's subagents the person may run, it is offered with a prompt and
files, a restore re-reads it, and the page's start and read reach the agent path.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, NotFoundError, RateLimitError
from app.db.models.agent import Agent
from app.db.models.app_task import AppTask, AppTaskEvent
from app.db.models.artifact import Artifact, ArtifactVersion
from app.schemas.artifact import (
    ActionRequest,
    ArtifactAction,
    ArtifactActionRun,
    ArtifactActionRunCreate,
    ArtifactActionRunStarted,
)
from app.services import app_agent_actions, artifact_actions
from app.services.app_task import AppTaskService
from app.services.artifact import ArtifactService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=ORG,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _agent(name: str = "Reviewer") -> Agent:
    return Agent(id=uuid.uuid4(), organization_id=ORG, name=name, slug=name.lower())


async def _check(requested: list[ActionRequest], agents: dict[uuid.UUID, Agent]):
    with (
        patch.object(artifact_actions, "_bound", AsyncMock(return_value={})),
        patch.object(app_agent_actions, "bound_agents", AsyncMock(return_value=agents)) as bound,
    ):
        checked = await artifact_actions.check_actions(
            MagicMock(),
            organization_id=ORG,
            requested=requested,
            person=_ctx(),
            allowed=[],
            allowed_agents=list(agents),
        )
    return checked, bound


async def test_a_subagent_is_declared_by_name_and_disclosed_as_an_agent():
    reviewer = _agent()
    checked, _bound = await _check(
        [ActionRequest(agent="Reviewer", label="Review it")], {reviewer.id: reviewer}
    )
    assert checked.problems == []
    assert checked.actions == [ArtifactAction(agent_id=reviewer.id, label="Review it")]
    disclosed = checked.disclosures[0]
    assert (disclosed.agent, disclosed.workflow, disclosed.label) == (
        "Reviewer",
        None,
        "Review it",
    )
    assert disclosed.model_dump() == {"agent": "Reviewer", "label": "Review it"}


async def test_an_agent_declared_twice_or_not_a_subagent_is_refused():
    reviewer = _agent()
    twice, _ = await _check(
        [ActionRequest(agent=reviewer.id), ActionRequest(agent="Reviewer")],
        {reviewer.id: reviewer},
    )
    assert twice.problems == ["Agent 'Reviewer' is declared twice."] and twice.actions == []
    stranger, _ = await _check([ActionRequest(agent="Writer")], {reviewer.id: reviewer})
    assert "not one of this agent's subagents" in stranger.problems[0]


async def test_only_workflows_declared_reads_no_agents():
    _checked, bound = await _check([ActionRequest(workflow="Refund")], {})
    bound.assert_not_awaited()


async def _reresolve(action: ArtifactAction, allowed: list[uuid.UUID], runnable: list[Agent]):
    with (
        patch.object(artifact_actions, "_bound", AsyncMock(return_value={})),
        patch.object(
            app_agent_actions,
            "bound_agents",
            AsyncMock(return_value={agent.id: agent for agent in runnable}),
        ) as bound,
    ):
        problems = await artifact_actions.reresolve_actions(
            MagicMock(),
            [action],
            organization_id=ORG,
            person=_ctx(),
            allowed=[],
            allowed_agents=allowed,
        )
    return problems, bound


async def test_a_restored_agent_action_stands_while_it_is_a_runnable_subagent():
    reviewer = _agent()
    action = ArtifactAction(agent_id=reviewer.id, label="Review")
    assert (await _reresolve(action, [reviewer.id], [reviewer]))[0] == []
    gone, _ = await _reresolve(action, [reviewer.id], [])
    assert "no longer a subagent" in gone[0]
    dropped, bound = await _reresolve(action, [], [])
    assert "no longer a subagent" in dropped[0]
    assert bound.await_args.args[1] == []


async def test_the_viewer_is_offered_only_the_agents_they_may_run():
    reviewer, hidden = _agent(), _agent("Hidden")
    version = ArtifactVersion(
        id=uuid.uuid4(),
        actions=[
            {"agent_id": str(reviewer.id), "label": "Review"},
            {"agent_id": str(hidden.id), "label": "Hide"},
        ],
    )
    with patch.object(
        app_agent_actions,
        "runnable_agent",
        AsyncMock(
            side_effect=lambda _db, _ctx, agent_id: reviewer if agent_id == reviewer.id else None
        ),
    ):
        shown = await artifact_actions.viewer_actions(MagicMock(), _ctx(), version)
    assert [(view.kind, view.agent_id, view.label) for view in shown] == [
        ("agent", reviewer.id, "Review")
    ]


async def test_only_a_member_acting_as_themselves_starts_an_action():
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    with pytest.raises(AuthorizationError):
        await artifact_actions.require_member(
            MagicMock(),
            Principal(
                user_id=None,
                organization_id=ORG,
                active_member_role="member",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            ),
            page,
        )
    with (
        patch.object(artifact_actions.member_repo, "get_active", AsyncMock(return_value=None)),
        pytest.raises(AuthorizationError),
    ):
        await artifact_actions.require_member(MagicMock(), _ctx(), page)
    with patch.object(artifact_actions.member_repo, "get_active", AsyncMock(return_value=object())):
        await artifact_actions.require_member(MagicMock(), _ctx(), page)


async def test_a_page_past_its_allowance_is_refused():
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    refused = SimpleNamespace(allowed=False, retry_after_seconds=12)
    with (
        patch.object(
            artifact_actions.rate_limit,
            "consume_with_local_floor",
            AsyncMock(return_value=refused),
        ),
        pytest.raises(RateLimitError) as limited,
    ):
        await artifact_actions.admit(_ctx(), page)
    assert limited.value.details == {"retry_after_seconds": 12}


# The task and the service ---------------------------------------------------------------


def _event(kind: str, details: dict[str, str]) -> AppTaskEvent:
    return AppTaskEvent(kind=kind, details=details, created_at=datetime.now(UTC))


async def test_an_agent_action_runs_for_a_task_of_this_app_only():
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    mine = AppTask(id=uuid.uuid4(), artifact_id=page.id)
    other = AppTask(id=uuid.uuid4(), artifact_id=uuid.uuid4())
    service = AppTaskService(MagicMock())
    with patch.object(service, "_task", AsyncMock(return_value=(mine, None))):
        assert await service.for_agent_action(_ctx(), mine.id, page) is mine
    with (
        patch.object(service, "_task", AsyncMock(return_value=(other, None))),
        pytest.raises(NotFoundError),
    ):
        await service.for_agent_action(_ctx(), other.id, page)


def _served(version: ArtifactVersion | None) -> SimpleNamespace:
    return SimpleNamespace(version=version)


@pytest.mark.parametrize("with_task", [True, False])
async def test_the_page_starts_its_agent_action_on_the_served_version(with_task: bool):
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    version, agent_id, task = (
        ArtifactVersion(id=uuid.uuid4()),
        uuid.uuid4(),
        AppTask(id=uuid.uuid4()),
    )
    started = ArtifactActionRunStarted(run_id=uuid.uuid4(), status="queued")
    service = ArtifactService(MagicMock())
    data = ArtifactActionRunCreate(
        input={"prompt": "Go"}, task_id=task.id if with_task else None, idempotency_key="k"
    )
    with (
        patch.object(service, "get", AsyncMock(return_value=page)),
        patch.object(service, "_served", AsyncMock(return_value=_served(version))),
        patch.object(AppTaskService, "for_agent_action", AsyncMock(return_value=task)) as for_task,
        patch.object(app_agent_actions, "start", AsyncMock(return_value=started)) as start,
    ):
        assert (
            await service.start_agent_action(_ctx(), page.id, version.id, agent_id, data) is started
        )
    assert start.await_args.args[2:6] == (page, version, agent_id, {"prompt": "Go"})
    assert start.await_args.kwargs == {
        "task": task if with_task else None,
        "idempotency_key": "k",
    }
    assert for_task.await_count == (1 if with_task else 0)


async def test_an_agent_action_on_a_version_not_served_is_not_found():
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    service = ArtifactService(MagicMock())
    with (
        patch.object(service, "get", AsyncMock(return_value=page)),
        patch.object(service, "_served", AsyncMock(return_value=_served(None))),
        pytest.raises(NotFoundError, match="not the one being served"),
    ):
        await service.start_agent_action(
            _ctx(), page.id, uuid.uuid4(), uuid.uuid4(), ArtifactActionRunCreate()
        )


async def test_the_page_reads_its_agent_run_through_the_agent_path():
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    state = ArtifactActionRun(status="running", finished=False, paused=False, run_path=None)
    service = ArtifactService(MagicMock())
    request_id = uuid.uuid4()
    with (
        patch.object(service, "get", AsyncMock(return_value=page)),
        patch.object(app_agent_actions, "state", AsyncMock(return_value=state)) as read,
    ):
        assert await service.agent_action_run(_ctx(), page.id, request_id) is state
    assert read.await_args.args[2:] == (page, request_id)


async def test_a_restore_re_reads_its_agent_actions_against_the_agent_s_subagents():
    page = Artifact(id=uuid.uuid4(), organization_id=ORG)
    reviewer = uuid.uuid4()
    spec = AgentSpec(
        name="Desk", subagents=[{"agent_id": reviewer, "agent_version_id": uuid.uuid4()}]
    )
    service = ArtifactService(MagicMock())
    stored = [ArtifactAction(agent_id=reviewer, label="Review")]
    with (
        patch.object(service, "_publishing_spec", AsyncMock(return_value=spec)),
        patch.object(
            artifact_actions, "reresolve_actions", AsyncMock(return_value=[])
        ) as reresolve,
    ):
        await service._recheck_actions(_ctx(), page, stored)
    assert reresolve.await_args.kwargs["allowed_agents"] == {reviewer}
    with (
        patch.object(service, "_publishing_spec", AsyncMock(return_value=None)),
        pytest.raises(AuthorizationError, match="workflows or agents"),
    ):
        await service._recheck_actions(_ctx(), page, stored)


async def test_a_task_whose_agent_ran_last_follows_that_run_not_its_workflow_runs():
    """Answered in its conversation, the agent's run finishes without the App open, and
    the task still follows it (Codex on #3991)."""
    task = AppTask(id=uuid.uuid4(), status="waiting_for_answers")
    finished = SimpleNamespace(status="failed")
    db = MagicMock(flush=AsyncMock())
    service = AppTaskService(db)
    assert (await service._synced(task, [finished], agent_status="completed")).status == (
        "completed"
    )
    db.flush.assert_awaited_once()
    assert (await service._synced(task, [], agent_status=None)).status == "completed"
